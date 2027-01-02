"""Real controller, real gateway, simulated lidar: every fault must raise its alert, and no other, in time.

usage: trial.py CTL_DIR [NAME ...]     CTL_DIR: run-gcc-integration-... from build-controller.sh
Every trial has its own container; four run at a time.  TRIAL=other names for the containers, when somebody else runs trials here
"""
import concurrent.futures
import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = pathlib.Path(__file__).parent
TOKEN = "simulated-scanner"
sys.path.insert(0, str(HERE.parent / "gateway/tests"))
from schema import check  # noqa: E402


def two_ports():
    """Two free ports in a row, as gateway and live view need them"""
    while True:
        with socket.socket() as a, socket.socket() as b:
            a.bind(("127.0.0.1", 0))
            port = a.getsockname()[1]
            try:
                b.bind(("127.0.0.1", port + 1))
                return port
            except OSError:
                pass


class Scanner:
    def __init__(self, name, ctl, **env):
        self.name = f"mandeye-{os.environ.get('TRIAL', 'trial')}-{name}"
        ports = []
        for _ in range(2):
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                ports.append(s.getsockname()[1])
        self.controller, self.url = (f"http://127.0.0.1:{p}" for p in ports)
        self.run("run.sh", CTL=ctl, NAME=self.name, PORT=ports[0], **{"GATEWAY_PORT": ports[1], "DISK_MB": 900, **env})

    def run(self, script, *args, **env):
        subprocess.run([HERE / script, *args], check=True, capture_output=True, env={**os.environ, "NAME": self.name, **{k: str(v) for k, v in env.items()}})

    def fault(self, name, on="on"):
        self.run("fault.sh", name, on)

    def call(self, method, path, body=None):
        request = urllib.request.Request(self.url + path, method=method, headers={"X-Mandeye-Token": TOKEN, "Content-Type": "application/json"},
                                         data=json.dumps(body).encode() if body is not None else None)
        with urllib.request.urlopen(request, timeout=15) as r:
            return json.load(r)

    def status(self):
        status = self.call("GET", "/v1/status")
        check("Status", status)
        return status

    def codes(self):
        return {a["code"] for a in self.status()["alerts"]}

    def until(self, what, condition, limit):
        start, last = time.time(), None
        while time.time() - start < limit:
            try:
                last = self.status()
                if condition(last):
                    return round(time.time() - start, 1)
            except OSError:
                pass
            time.sleep(0.3)
        raise AssertionError(f"not within {limit} s: {what}; last: {last and (last['state'], [a['code'] for a in last['alerts']])}")

    def state(self, state, limit=60):
        return self.until(state, lambda s: s["state"] == state, limit)

    def command(self, action, result="accepted", **body):
        answer = self.call("POST", f"/v1/recording/{action}", body)
        check("CommandResult", answer)
        assert answer["result"] == result, answer
        return answer

    def alert(self, code, limit, on=True):
        return self.until(f"{code} {'on' if on else 'off'}", lambda s: (code in {a["code"] for a in s["alerts"]}) == on, limit)

    def record(self, seconds=11, **body):
        self.command("start", **body)
        time.sleep(seconds)
        assert self.codes() == set(), self.codes()

    def files(self):
        found = subprocess.run(["docker", "exec", self.name, "sh", "-c", "find /data -name '*.laz' -size +0"], capture_output=True, text=True).stdout
        return sorted(found.split())

    def notes(self, folder):
        """A copy of the notes folder of the stick"""
        out = pathlib.Path(tempfile.mkdtemp(prefix=f"{self.name}-", dir=folder))
        packed = subprocess.run(["docker", "exec", self.name, "tar", "-C", "/data", "-c", "notes"], check=True, capture_output=True).stdout
        subprocess.run(["tar", "-C", out, "-x"], input=packed, check=True)
        return out


def normal(s):
    assert s.status()["safe_to_power_off"] in (True, False)
    s.command("stop", "rejected")
    s.record(12, name="First")
    r = s.status()["recording"]
    assert r["files"] >= 1 and 10 < r["elapsed_s"] < 16 and r["survey_name"] == "First", r
    s.command("start", "rejected")
    s.command("stop")
    s.state("idle", 15)
    s.until("safe to switch off", lambda x: x["safe_to_power_off"], 5)
    survey, = s.call("GET", "/v1/surveys")["surveys"]
    check("Survey", survey)
    assert survey["files"] == len(s.files()) and not survey["interrupted"], (survey, s.files())
    s.command("still")
    s.state("still_recording", 8)
    s.state("idle", 45)
    surveys = s.call("GET", "/v1/surveys")["surveys"]
    assert [x["kind"] for x in surveys] == ["still", "continuous"] and surveys[0]["files"] == 1, surveys
    assert s.codes() == set(), s.codes()
    return f"{len(s.files())} files"


def lidar_fault(fault, *expected):
    def trial(s):
        s.record()
        s.fault(fault)
        times = [s.alert(code, 8) for code in expected]
        assert s.codes() == set(expected), s.codes()
        s.fault(fault, "off")
        for code in expected:
            s.alert(code, 8, on=False)
        return f"raised after {max(times)} s"
    return trial


def second_lidar(s):
    s.record()
    assert len(s.status()["lidars"]) == 2
    s.fault("silent2")
    s.alert("lidar_lost", 8)
    lost = {(a["code"], a["lidar"]) for a in s.status()["alerts"] if a["code"] == "lidar_lost"}
    assert lost == {("lidar_lost", "SIM0002")}, lost


def full_disk(s):
    s.record()
    s.fault("full_disk")
    t = s.alert("save_failed", 12)
    s.alert("storage_very_low", 5)
    s.alert("no_new_file", 25)
    s.fault("full_disk", "off")
    s.alert("save_failed", 12, on=False)
    s.alert("no_new_file", 12, on=False)
    s.command("stop")
    return f"raised after {t} s"


def slow_disk(s):
    s.record()
    s.fault("slow_disk")
    return f"raised after {s.alert('storage_slow', 60)} s"


def crash(s):
    s.record(name="Crossed a crash")
    s.fault("crash")
    t = s.alert("controller_restarted", 20)
    assert {a["severity"] for a in s.status()["alerts"] if a["code"] == "controller_restarted"} == {"critical"}
    s.state("idle", 60)
    s.until("survey closed", lambda _: not s.call("GET", "/v1/surveys")["surveys"][0]["active"], 10)
    survey, = s.call("GET", "/v1/surveys")["surveys"]
    assert survey["interrupted"] and survey["files"] == len(s.files()), survey
    return f"raised after {t} s"


def hang(s):
    s.record()
    s.fault("hang")
    t = s.alert("controller_offline", 15)
    s.fault("hang", "off")
    s.alert("controller_offline", 10, on=False)
    s.state("recording", 10)
    return f"raised after {t} s"


def power(s):
    for fault in ("under_voltage", "throttled", "hot"):
        s.fault(fault)
        s.alert(fault, 5)
        s.fault(fault, "off")
        s.run("fault.sh", "hot", "off")
        s.alert(fault, 5, on=False)


def stop_holds(s):
    s.command("stop")
    s.state("idle", 15)
    for _ in range(12):
        assert s.status()["state"] == "idle", s.status()
        time.sleep(1)
    s.command("start")


def cm5_crash(s):
    time.sleep(8)
    s.fault("crash")
    s.alert("controller_restarted", 20)
    s.state("recording", 90)
    time.sleep(7)
    survey, = s.call("GET", "/v1/surveys")["surveys"]
    assert len(survey["segments"]) == 2 and survey["interrupted"] and survey["active"], survey


def original(s):
    """Original controller: only its state is known, and the full status is never asked for."""
    assert s.status()["limited"] and s.codes() == {"limited_status"}
    s.command("start", name="Limited")
    time.sleep(7)
    s.command("stop")
    s.state("idle", 15)
    survey, = s.call("GET", "/v1/surveys")["surveys"]
    assert survey["name"] == "Limited" and survey["files"] == len(s.files()), survey


def weak_battery(s):
    """The computer starts, the lidar does not"""
    t = s.alert("lidar_no_power", 60)
    assert s.codes() == {"lidar_no_power"} and s.status()["state"] == "starting", s.status()
    s.fault("no_link", "off")
    s.alert("lidar_no_power", 8, on=False)
    return f"raised after {t} s"


def rests(s, limit=12):
    return s.until("the lidar rests", lambda x: x["lidar_rest"] == "resting", limit)


def no_alert_ever(s):
    log = subprocess.run(["docker", "logs", s.name], capture_output=True, text=True)
    assert " alert " not in log.stdout + log.stderr, log.stderr[-800:]


def rest(s):
    """The lidar rests without a recording. A start wakes it, and the recording begins with its data"""
    assert s.call("GET", "/v1/info")["lidar_rest_after_s"] == 5
    rests(s)
    time.sleep(6)
    assert s.codes() == set() and s.status()["safe_to_power_off"], s.status()
    began = time.time()
    assert s.command("start", name="After a rest")["state"] == "waking"
    s.command("stop", "rejected")
    assert s.status()["recording"] is None
    s.state("recording", 14)
    took = time.time() - began
    assert 7 < took < 12, took
    time.sleep(11)
    r = s.status()["recording"]
    assert r["survey_name"] == "After a rest" and r["files"] >= 2 and 10 < r["elapsed_s"] < 14 and r["points"] > 7e5, r
    s.command("stop")
    s.state("idle", 15)
    rests(s)
    no_alert_ever(s)
    return f"woke in {took:.0f} s"


def rest_still(s):
    rests(s)
    assert s.command("still")["state"] == "waking"
    s.state("still_countdown", 14)
    s.state("still_recording", 8)
    s.state("idle", 45)
    rests(s)
    no_alert_ever(s)


def rest_wake(s):
    """Woken without a recording, it rests again later. A silent lidar does not count as a resting one"""
    rests(s)
    time.sleep(1)
    assert s.call("POST", "/v1/lidar/wake")["result"] == "accepted"
    s.until("waking", lambda x: x["lidar_rest"] == "waking" and x["state"] == "idle", 2)
    s.until("awake", lambda x: x["lidar_rest"] is None and x["lidars"][0]["points_ok"], 12)
    rests(s)
    no_alert_ever(s)
    s.call("POST", "/v1/lidar/wake")
    s.until("awake", lambda x: x["lidar_rest"] is None and x["lidars"][0]["points_ok"], 14)
    rests(s)
    s.call("POST", "/v1/lidar/wake")
    s.until("waking", lambda x: x["lidar_rest"] == "waking", 2)
    assert s.command("start")["state"] == "waking"  # and not a recording without data
    s.state("recording", 12)
    time.sleep(6)
    r = s.status()
    assert r["recording"]["points"] > 3e5 and not r["alerts"], r
    s.fault("silent")
    s.alert("lidar_lost", 8)
    s.command("stop")
    s.state("idle", 15)
    time.sleep(9)
    assert s.status()["lidar_rest"] is None and "lidar_lost" in s.codes(), s.status()


def no_wake(s):
    """The recording begins anyway, and the alert tells"""
    rests(s)
    s.fault("no_wake")
    began = time.time()
    s.command("start")
    s.state("recording", 25)
    took = time.time() - began
    assert 18 < took < 24 and s.codes() <= {"lidar_lost", "imu_lost"}, (took, s.codes())
    s.alert("lidar_lost", 8)
    s.fault("no_wake", "off")
    s.alert("lidar_lost", 15, on=False)  # the recorder goes on trying
    return f"recording after {took:.0f} s"


def rest_no_power(s):
    rests(s)
    s.fault("no_link")
    return f"raised after {s.alert('lidar_no_power', 30)} s"


def reports(s):
    """What the lidar reports itself. A clean window is reported as dirty now and then"""
    s.record()
    assert s.status()["lidars"][0]["temp_c"] == 41.5 and s.status()["lidar_rest"] is None
    for fault, code, severity, detail in (("lidar_hot", "lidar_hot", "critical", "0114"), ("lidar_voltage", "lidar_voltage", "critical", "0116"), ("lidar_damaged", "lidar_fault", "critical", "0118")):
        s.fault(fault)
        s.alert(code, 8)
        alert, = s.status()["alerts"]
        assert (alert["code"], alert["severity"], alert["detail"]) == (code, severity, detail), alert
        s.fault(fault, "off")
        s.alert(code, 15, on=False)


def dirty(s):
    s.fault("dirty_little")
    time.sleep(25)
    assert s.codes() == set(), s.codes()
    s.fault("dirty")
    t = s.alert("lidar_dirty", 45)
    s.fault("dirty_little")
    s.alert("lidar_dirty", 45, on=False)
    return f"dirty after {t} s"


# name: (what to do, controller, settings, state to wait for)
RPI5, CM5 = "mandeye-standard-rpi5", "mandeye-direct-cm5"
def checks(*faults):
    """What the check of a recording says after each of these faults, with telemetry"""
    def trial(s):
        s.call("PUT", "/v1/telemetry", {"mode": "always"})
        said = {}
        for fault in ("none", *faults):
            s.command("start")
            time.sleep(12)
            if fault != "none":
                s.fault(fault)
                time.sleep(4 if fault.startswith("no_") else 12)
                if fault != "crash":
                    s.fault(fault, "off")
            time.sleep(8)
            if s.status()["state"] == "recording":
                s.command("stop")
            s.state("idle", 60)
            s.until("survey closed", lambda _: not s.call("GET", "/v1/surveys")["surveys"][0]["active"], 10)
            survey = s.call("GET", "/v1/surveys")["surveys"][0]
            start = time.time()
            while (answer := s.call("GET", f"/v1/surveys/{survey['id']}/check"))["state"] != "done":
                assert time.time() - start < 20, answer
                time.sleep(0.3)
            check("RecordingCheck", answer)
            said[fault] = answer["verdict"], {r["code"] for r in answer["reasons"]}
            print(fault, answer["verdict"], [r["text"] for r in answer["reasons"]], answer["values"], flush=True)
        for fault, (verdict, code) in {"none": ("good", None), "no_points": ("bad", "points_missing"), "no_imu": ("bad", "motion_missing"), "full_disk": ("bad", None), "slow_disk": ("good", "save_slow")}.items():
            if fault in said:
                assert said[fault][0] == verdict and (code is None or code in said[fault][1]), (fault, said[fault])
        return ", ".join(f"{fault}: {verdict}" for fault, (verdict, _) in said.items())
    return trial


TRIALS = {
    "normal": (normal, RPI5, {}, "idle"),
    "silent": (lidar_fault("silent", "lidar_lost", "imu_lost"), RPI5, {}, "idle"),
    "no_power": (lidar_fault("no_power", "lidar_no_power"), RPI5, {}, "idle"),
    "weak_battery": (weak_battery, CM5, {"LIDARS": 0, "LIDAR_LINK": 0}, "starting"),
    "no_points": (lidar_fault("no_points", "lidar_lost"), RPI5, {}, "idle"),
    "no_imu": (lidar_fault("no_imu", "imu_lost"), RPI5, {}, "idle"),
    "second_lidar": (second_lidar, RPI5, {"LIDARS": 2, "DISK_MB": 2500}, "idle"),
    "full_disk": (full_disk, RPI5, {}, "idle"),
    "slow_disk": (slow_disk, RPI5, {}, "idle"),
    "crash": (crash, RPI5, {}, "idle"),
    "hang": (hang, RPI5, {}, "idle"),
    "power": (power, RPI5, {}, "idle"),
    "stop_holds": (stop_holds, CM5, {}, "recording"),
    "cm5_crash": (cm5_crash, CM5, {}, "recording"),
    "rest": (rest, RPI5, {"REST_AFTER_S": 5}, "idle"),
    "rest_still": (rest_still, RPI5, {"REST_AFTER_S": 5}, "idle"),
    "rest_wake": (rest_wake, RPI5, {"REST_AFTER_S": 5}, "idle"),
    "no_wake": (no_wake, RPI5, {"REST_AFTER_S": 5}, "idle"),
    "rest_no_power": (rest_no_power, RPI5, {"REST_AFTER_S": 5}, "idle"),
    "reports": (reports, RPI5, {}, "idle"),
    "dirty": (dirty, RPI5, {"DIRTY_WINDOW_S": 20.0}, "idle"),
    "checks": (checks("no_points", "no_imu", "slow_disk", "full_disk", "crash"), RPI5, {"DISK_MB": 2500}, "idle"),
    "original_checks": (checks("no_points", "full_disk"), "main-" + RPI5, {"DISK_MB": 2500}, "idle"),
    "original": (original, "main-" + RPI5, {}, "idle"),
}


def one(name, builds):
    trial, profile, env, state = TRIALS[name]
    ctl = builds / (f"run-gcc-{profile}" if profile.startswith("main") else f"run-gcc-integration-{profile}")
    s, start = None, time.time()
    try:
        s = Scanner(name, ctl, **env)
        s.state(state, 45)
        note = trial(s)
        return True, f"PASS {name:13} {time.time() - start:4.0f} s  {note or ''}"
    except Exception as e:  # one failing trial must not end the others
        log = subprocess.run(["sh", "-c", f"docker logs {s.name} 2>&1 | grep -E 'alert|cleared|ERROR|Error|Trace|State trans|File|ended' | tail -25"], capture_output=True, text=True) if s else None
        return False, f"FAIL {name}: {type(e).__name__} {e}\n{(log.stdout + log.stderr)[-1500:] if log else ''}"
    finally:
        if s:
            subprocess.run(["docker", "rm", "-f", s.name], capture_output=True)


if __name__ == "__main__":
    builds, names = pathlib.Path(sys.argv[1]).resolve(), sys.argv[2:] or list(TRIALS)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        results = []
        for future in concurrent.futures.as_completed([pool.submit(one, n, builds) for n in names]):
            results.append(future.result())
            print(results[-1][1], flush=True)
    sys.exit(0 if all(ok for ok, _ in results) else 1)
