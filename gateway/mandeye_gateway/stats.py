"""What the scanner's computer is doing, for a screen of the app that somebody is looking at.

Nothing runs here by itself: every request reads once, and compares with the request before. Without requests nothing is read, and
nothing is ever written. What cannot be read is None. Only names of processes are given, never their command lines.
"""
import asyncio
import glob
import os
import re
import subprocess
import time

from .health import FAULT_TEXT
from .journal import PARTS, QUIET, TIME_SERVICE

KEEP_S = 10.0  # an older look tells nothing about now
FIRST_S = 1.0  # between the two looks for the first answer
AGAIN_S = 1.0  # several phones share one look
RARELY_S = 30.0  # what needs a program of its own
WIFI_S = 4.0
ANSWER_S = 6.0
OTHERS = 5
SECTOR = 512  # in /sys, whatever the disk has
SERVICES = {"recorder": PARTS["recorder"], "phone": PARTS["phone"], "live": PARTS["live"], "time": TIME_SERVICE}
# Programs that a scanner may have beside the recorder, for hardware that is often not there. With what their logs say then: only the word before
# it is told, never the log, because one of them prints a password into it.
EXTRAS = {
    "gnss": ("mandeye_extra_gnss.service", {"no_device": "Failed to open port"}),
    "camera0": ("mandeye_libcamera_cam0.service", {"no_camera": "No cameras were identified"}),
    "camera1": ("mandeye_libcamera_cam1.service", {"no_camera": "No cameras were identified"}),
    "picamera": ("mandeye_picamera.service", {}),
    "picamera-ftp": ("mandeye_picamera_ftp.service", {}),
    "thermal": ("mandeye_lepton.service", {"no_device": "No Raspberry Pi Pico found"}),
    "murata": ("mandeye_murata_uart_driver.service", {"no_device": "Failed to open /dev/"}),
    "display": ("mandeye_oled_status.service", {}),
    "fake-pps": ("mandeye_fake_pps.service", {}),
    "slave-pps": ("mandeye_slave_pps.service", {"no_device": "PPS open:"}),
}
FAILING = 3  # so many restarts by itself, and not
STEADY_S = 120.0  # running for so long since
REASON_S = 300.0
EXPECTED = {"Mid-360L": (1041, 200)}  # packets per second, points and motion; measured
LEVELS = {1: "info", 2: "warning", 3: "error", 4: "fatal"}
OFFSET = re.compile(r"offset\s+(-?\d+)\s+s(\d)\s+freq\s+([-+]?\d+)")


def _text(path):
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except (OSError, ValueError):
        return ""


def _int(text):
    try:
        return int(text)
    except (ValueError, TypeError):
        return None


def _seconds(uptime):
    try:
        return float(uptime.split()[0])
    except (IndexError, ValueError):
        return None


def _ask(*command):
    """@return what a small program says, or nothing"""
    try:
        return subprocess.run([*QUIET, *command], capture_output=True, text=True, errors="replace", timeout=2, stdin=subprocess.DEVNULL,
                              env={"PATH": os.environ.get("PATH", os.defpath) + ":/usr/sbin", "LC_ALL": "C"}).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _share(new, old, seconds, most=None):
    """Percent of the time between two counters of seconds; None if one is missing"""
    if new is None or old is None or seconds <= 0 or new < old:
        return None
    share = round(100 * (new - old) / seconds, 1)
    return share if most is None else min(share, most)


def cores(proc):
    """@return {"cpu", "cpu0", ...: (seconds at work, all seconds)}"""
    found = {}
    for line in _text(f"{proc}/stat").splitlines():
        name, *values = line.split() or [""]
        if name.startswith("cpu") and len(values) >= 5:
            times = [_int(v) or 0 for v in values[:8]]
            found[name] = sum(times) - times[3] - times[4], sum(times)  # without idle and waiting for a disk
    return found


class Statistics:
    def __init__(self, config, proc="/proc", sys="/sys", ask=_ask):
        self.config, self.proc, self.sys, self.ask = config, proc, sys, ask
        self._lock = asyncio.Lock()
        self._task = None
        self._hz, self._page = os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")
        self.forget()

    def forget(self):
        self._last = self._answer = None
        self._rare = {}  # key -> (when, value)

    async def read(self, phone=None, journal=None):
        """@param phone its address, for the WiFi. journal: whose lock allows to look into the log, or None  @return data, without the lidar"""
        async with self._lock:
            now, last, answer = time.monotonic(), self._last, self._answer  # forget() may come at any time
            if answer is None or now - last["at"] >= AGAIN_S:
                if last is None or now - last["at"] > KEEP_S:
                    last = await self._aside(self._look)
                    await asyncio.sleep(FIRST_S)
                before, last = last, await self._aside(self._look)
                answer = await self._aside(self._compare, before, last)
                self._last, self._answer = last, answer
                if journal and not journal.reading and self._old("clock", RARELY_S):
                    async with journal.lock:
                        await self._aside(self._clock)
                for name in [e["name"] for e in answer["extras"]] if journal and not journal.reading else ():
                    if self._old(("reason", name), REASON_S):
                        async with journal.lock:
                            await self._aside(self._why, name)
            extras = [{**e, "reason": self._known(("reason", e["name"]))} for e in answer["extras"]]
            return {**answer, "extras": extras, "wifi": await self._aside(self._wifi, phone), "clock": None if self._old("clock", 2 * RARELY_S) else self._known("clock")}

    async def _aside(self, function, *args):
        """In a thread, and never two: one that hangs must not become many."""
        if self._task and not self._task.done():
            raise TimeoutError
        self._task = asyncio.ensure_future(asyncio.to_thread(function, *args))
        return await asyncio.wait_for(asyncio.shield(self._task), ANSWER_S)

    def _old(self, key, seconds):
        kept = self._rare.get(key)
        return kept is None or time.monotonic() - kept[0] >= seconds

    def _known(self, key):
        return self._rare.get(key, (0, {} if key == "units" else None))[1]

    def _keep(self, key, value):
        self._rare[key] = time.monotonic(), value

    # --- one look ---------------------------------------------------------------------------------------------------

    def _look(self):
        look = {"cores": cores(self.proc), "disk": self._disk(), "processes": self._processes(), "services": {}, "at": time.monotonic()}
        for name, units in SERVICES.items():
            for unit in units:
                folder = f"{self.sys}/fs/cgroup/system.slice/{unit}"
                pids = [int(p) for p in _text(folder + "/cgroup.procs").split() if p.isdigit()]
                used = re.search(r"^usage_usec (\d+)", _text(folder + "/cpu.stat"), re.M)
                look["services"][unit] = (int(used[1]) / 1e6 if used else None, pids)
        return look

    def _processes(self):
        """@return {(number, start): (name, seconds of processor, bytes)}"""
        found = {}
        try:
            numbers = [n for n in os.listdir(self.proc) if n.isdigit()]
        except OSError:
            return found
        for n in numbers:
            text = _text(f"{self.proc}/{n}/stat")
            name, end = text.find("("), text.rfind(")")  # the name may have both in it
            values = text[end + 1:].split()
            if 0 < name < end and len(values) >= 22:
                used, start, pages = (int(values[11]) + int(values[12])) / self._hz, int(values[19]) / self._hz, int(values[21])
                found[int(n), start] = "".join(c if c.isprintable() else "?" for c in text[name + 1:end])[:32], used, pages * self._page
        return found

    def _disk(self):
        """Counters of the disk with the recordings: (bytes read, bytes written, seconds busy)"""
        place, device = os.path.realpath(self.config.recordings), None
        for line in _text(f"{self.proc}/self/mountinfo").splitlines():
            values = line.split(" ")
            if len(values) > 4 and values[4].replace("\\040", " ") == place:
                device = values[2]
        values = _text(f"{self.sys}/dev/block/{device}/stat").split() if device else []
        return (int(values[2]) * SECTOR, int(values[6]) * SECTOR, int(values[9]) / 1000) if len(values) >= 10 else None

    # --- two of them ------------------------------------------------------------------------------------------------

    def _compare(self, old, new):
        seconds = new["at"] - old["at"]
        shares = {name: _share(busy, old["cores"][name][0], total - old["cores"][name][1], 100) for name, (busy, total) in new["cores"].items() if name in old["cores"]}
        memory = {m[1]: int(m[2]) // 1024 for m in re.finditer(r"^(\w+): +(\d+) kB", _text(f"{self.proc}/meminfo"), re.M)}
        swap = memory.get("SwapTotal"), memory.get("SwapFree")
        disk = [_share(b, a, seconds) for a, b in zip(old["disk"], new["disk"])] if old["disk"] and new["disk"] else [None] * 3
        services, own = self._services(old, new, seconds)
        others = [{"name": name, "cpu": _share(used, old["processes"][key][1], seconds), "memory_mb": round(size / 1e6, 1)}
                  for key, (name, used, size) in new["processes"].items() if key in old["processes"] and key[0] not in own]
        others.sort(key=lambda p: (-(p["cpu"] or 0), -p["memory_mb"]))
        return {
            "seconds": round(seconds, 1),
            "cpu": {"load": shares.get("cpu"), "cores": [share for name, share in shares.items() if name != "cpu"], **self._speed(), "fan_rpm": self._fan()},
            "memory": {"total_mb": memory.get("MemTotal"), "available_mb": memory.get("MemAvailable"), "swap_used_mb": swap[0] - swap[1] if None not in swap else None},
            "stick": {"read_mb_per_s": disk[0] and round(disk[0] / 1e8, 2), "write_mb_per_s": disk[1] and round(disk[1] / 1e8, 2), "busy": disk[2] and min(100, disk[2])},
            "internal": self._internal(), "services": services, "extras": self._extras(), "processes": others[:OTHERS]}

    def _services(self, old, new, seconds):
        if self._old("units", RARELY_S):
            self._keep("units", self._units())
        restarts, own, out = {u: None if v.get("LoadState") == "not-found" else _int(v.get("NRestarts")) or 0 for u, v in self._known("units").items()}, set(), []
        since_start = _seconds(_text(f"{self.proc}/uptime")) or 0
        processes = {number: (start, size) for (number, start), (_, _, size) in new["processes"].items()}
        for name, units in SERVICES.items():
            there = [u for u in units if restarts.get(u, 0) is not None] if restarts else list(units)
            if not there:
                continue  # not on this scanner
            pids = [p for u in there for p in new["services"][u][1] if p in processes]
            own.update(pids)
            shares = [_share(new["services"][u][0], old["services"][u][0], seconds) for u in there]
            counts = [restarts.get(u) for u in there]
            out.append({"name": name, "running": all(new["services"][u][1] for u in there) if pids or all(u in restarts for u in there) else None,
                        "cpu": round(sum(shares), 1) if None not in shares else None, "memory_mb": round(sum(processes[p][1] for p in pids) / 1e6, 1) if pids else None,
                        "running_s": round(since_start - min(processes[p][0] for p in pids)) if pids and since_start else None,
                        "restarts": sum(counts) if None not in counts else None})
        return out, own

    def _units(self):
        """@return {unit: what systemd says about it}; empty when it says nothing"""
        found = {}
        wanted = [x for name in ("Id", "LoadState", "NRestarts", "ActiveState", "UnitFileState", "ActiveEnterTimestampMonotonic") for x in ("-p", name)]
        units = [u for units in SERVICES.values() for u in units] + [unit for unit, _ in EXTRAS.values()]
        for block in self.ask("systemctl", "show", "--no-pager", *wanted, *units).split("\n\n"):
            values = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
            if "Id" in values:
                found[values["Id"]] = values
        return found

    def _extras(self):
        """@return those that end again and again, or that systemd has given up"""
        up, out = _seconds(_text(f"{self.proc}/uptime")), []
        for name, (unit, _) in EXTRAS.items():
            values = self._known("units").get(unit, {})
            restarts, began = _int(values.get("NRestarts")) or 0, _int(values.get("ActiveEnterTimestampMonotonic"))
            steady = values.get("ActiveState") == "active" and None not in (up, began) and up - began / 1e6 >= STEADY_S
            given_up = values.get("ActiveState") == "failed" and values.get("UnitFileState") == "enabled"
            if given_up or (restarts >= FAILING and not steady and values.get("ActiveState") in ("active", "activating")):
                out.append({"name": name, "restarts": restarts})
        return out

    def _why(self, name):
        unit, reasons = EXTRAS[name]
        said = self.ask("journalctl", "--no-pager", "--boot=0", "-n", "100", "-o", "cat", f"_SYSTEMD_UNIT={unit}") if reasons else ""
        self._keep(("reason", name), next((reason for reason, text in reasons.items() if text in said), None))

    def _speed(self):
        now, most = ([_int(_text(p)) for p in glob.glob(f"{self.sys}/devices/system/cpu/cpufreq/policy*/{name}")] for name in ("scaling_cur_freq", "cpuinfo_max_freq"))
        return {"mhz": max((v for v in now if v), default=0) // 1000 or None, "most_mhz": max((v for v in most if v), default=0) // 1000 or None}

    def _fan(self):
        speeds = [_int(_text(p)) for p in glob.glob(f"{self.sys}/class/hwmon/hwmon*/fan*_input")]
        return max((s for s in speeds if s is not None), default=None)

    @staticmethod
    def _internal():
        try:
            disk = os.statvfs("/")
            return {"free_bytes": disk.f_bavail * disk.f_frsize, "total_bytes": disk.f_blocks * disk.f_frsize}
        except OSError:
            return {"free_bytes": None, "total_bytes": None}

    # --- with other programs ----------------------------------------------------------------------------------------

    def _wifi(self, phone):
        """How the access point hears the phone that asks. None: it does not come over WiFi, or the adapter does not tell."""
        key = "wifi", phone
        if phone and self._old(key, WIFI_S):
            self._rare = {k: v for k, v in self._rare.items() if k[0] != "wifi" or time.monotonic() - v[0] < 60}  # phones that are gone
            self._keep(key, self.station(phone))
        return self._known(key)

    def station(self, phone):
        for line in _text(f"{self.proc}/net/arp").splitlines()[1:]:
            values = line.split()
            if len(values) == 6 and values[0] == phone and re.fullmatch(r"[0-9a-f:]{17}", values[3]) and re.fullmatch(r"[\w.-]{1,15}", values[5]) \
                    and not values[5].startswith("-") and os.path.exists(f"{self.sys}/class/net/{values[5]}/phy80211"):
                text = self.ask("iw", "dev", values[5], "station", "get", values[3])
                get = lambda pattern: (re.search(pattern, text) or [None, None])[1]  # noqa: E731
                signal, send, receive = _int(get(r"signal:\s*(-?\d+)")), get(r"tx bitrate:\s*([\d.]+) MBit/s"), get(r"rx bitrate:\s*([\d.]+) MBit/s")
                if signal is not None or send or receive:
                    return {"signal_dbm": signal, "send_mbit": send and float(send), "receive_mbit": receive and float(receive), "failed": _int(get(r"tx failed:\s*(\d+)"))}
        return None

    def _clock(self):
        """Between the scanner's clock and that of its network port, by which the lidar sets its own. s0: not set yet, s1: just being moved, s2 and s3: held"""
        found = OFFSET.findall(self.ask("journalctl", "--no-pager", "--boot=0", "--since=-60s", "-n", "3", "-o", "cat", f"_SYSTEMD_UNIT={TIME_SERVICE[1]}"))
        offset, state, rate = found[-1] if found else (None, None, None)
        self._keep("clock", {"network_ns": int(offset), "network_ppb": int(rate), "network_steady": state in "23"} if found else None)


def lidars(sample, listed):
    """@param listed from Monitor.lidar_list  @return the lidars as the recorder sees them, against what is normal for them"""
    out = []
    for known, lidar in zip(sample.lidars, listed):
        points, motion = EXPECTED.get(lidar["model"], (None, None))
        out.append({"serial": lidar["serial"], "model": lidar["model"], "points_per_s": lidar["point_packets_per_s"], "points_normal": points,
                    "imu_per_s": lidar["imu_packets_per_s"], "imu_normal": motion, "temp_c": lidar["temp_c"],
                    "faults": None if known.faults is None else [{"id": f"{number:04X}", "level": LEVELS.get(level, "unknown"), "text": FAULT_TEXT.get(number)} for number, level in known.faults]})
    return out
