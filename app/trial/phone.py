"""The real app on an Android emulator, against gateway, real controller and simulated lidar.

usage: phone.py CTL_DIR APK [NAME ...]        ANDROID_HOME=sdk  ADB=path/to/adb  SERIAL=emulator-5594  SHOTS=folder  REPLAY=cave.replay
Shows what a person would see: it reads the screen and the notifications, and taps buttons by their label.
"""
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).parents[2] / "simulator"))
from trial import TOKEN, Scanner, two_ports  # noqa: E402

ADB = [os.environ.get("ADB", "adb"), "-s", os.environ.get("SERIAL", "emulator-5594")]
APP = "io.github.apgeo.mandeyeremote"
SHOTS = pathlib.Path(os.environ.get("SHOTS", "/tmp"))


def adb(*args, timeout=40):
    return subprocess.run([*ADB, *args], capture_output=True, text=True, timeout=timeout).stdout


def reader():
    """Build ScreenReader for Android, copy it over and start it."""
    sdk, java = pathlib.Path(os.environ["ANDROID_HOME"]), pathlib.Path(__file__).with_name("ScreenReader.java")
    api = max((sdk / "platforms").glob("android-3[0-9]")) / "android.jar"
    d8 = max((sdk / "build-tools").iterdir()) / "d8"
    with tempfile.TemporaryDirectory() as out:
        subprocess.run(["javac", "--release", "11", "-cp", api, "-d", out, java], check=True, capture_output=True)
        subprocess.run([d8, "--lib", api, "--output", f"{out}/reader.jar", f"{out}/ScreenReader.class"], check=True, capture_output=True)
        adb("push", f"{out}/reader.jar", "/data/local/tmp/reader.jar")
    p = subprocess.Popen([*ADB, "shell", "CLASSPATH=/system/framework/uiautomator.jar:/data/local/tmp/reader.jar app_process /system/bin ScreenReader"],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    assert p.stdout.readline().strip() == "ready"
    return p


def screen():
    """Everything visible: (x, y, enabled, id, label, text)"""
    READER.stdin.write("\n")
    out = []
    while (line := READER.stdout.readline().rstrip("\n")) != "end":
        if not line and READER.poll() is not None:
            raise RuntimeError("the screen reader has ended")
        x, y, enabled, name, label, text = line.split("\t")
        out.append((int(x), int(y), enabled == "true", name, label, text))
    return out


def texts():
    return [n[5] for n in screen() if n[5]]


def wait(label, limit=30, gone=False):
    start = time.time()
    while time.time() - start < limit:
        if any(label in t for t in texts()) != gone:
            return round(time.time() - start, 1)
        time.sleep(0.3)
    raise AssertionError(f"{'still' if gone else 'not'} on screen after {limit} s: {label!r}; screen: {texts()}")


def swipe(up=True):
    """Move the page, away from the edges where the system listens"""
    adb("shell", "input", "swipe", "500", *(("1500", "500", "700") if up else ("700", "500", "1500")), "400")


def tap(label):
    for i in range(40):
        if i in (8, 13, 18):  # perhaps it is further down
            swipe()
        if i in (23, 26, 29):
            swipe(up=False)
        now = screen()
        bar = min((n[1] for n in now if n[3].startswith("tab-")), default=1 << 20) - 80
        for x, y, enabled, *names in now:
            if label in names and enabled and (y < bar or names[0].startswith("tab-")):  # not what lies behind the tabs
                adb("shell", "input", "tap", str(x), str(y))
                return
        time.sleep(0.25)
    raise AssertionError(f"cannot tap {label!r}; screen: {texts()}")


def shot(name):
    with open(SHOTS / f"{name}.png", "wb") as f:
        subprocess.run([*ADB, "exec-out", "screencap", "-p"], stdout=f, timeout=40)


def notices():
    """Titles and texts of this app's notifications, with their channel."""
    out = []
    for part in adb("shell", "dumpsys", "notification", "--noredact").split("NotificationRecord(")[1:]:
        if f"pkg={APP}" in part[:200]:
            get = lambda key: (re.search(key + r"=String \((.*?)\)\n", part) or [None, ""])[1]  # noqa: E731
            out.append((re.search(r"channel=(\w+)", part)[1], get("android.title"), get("android.text")))
    return out


def notice(text, limit, gone=False):
    start = time.time()
    while time.time() - start < limit:
        if any(text in t or text in b for _, t, b in notices()) != gone:
            return round(time.time() - start, 1)
        time.sleep(0.5)
    raise AssertionError(f"notification {text!r} {'still there' if gone else 'missing'} after {limit} s: {notices()}")


def awake():
    adb("shell", "locksettings set-disabled true; svc power stayon true; settings put system screen_off_timeout 1800000; input keyevent 224; wm dismiss-keyguard")


def connect(s, expected="Ready"):
    awake()
    url = f"mandeye://connect?url=http://10.0.2.2:{s.url.rsplit(':', 1)[1]}\\&token={TOKEN}"
    adb("shell", "pm", "clear", APP)
    adb("shell", "pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
    adb("shell", f"am start -W -a android.intent.action.VIEW -d '{url.replace(chr(92), '')}' {APP}")
    wait(expected, 60)


def main_functions(s):
    wait("Safe to switch off", 10)
    shot("ready")
    tap("name")
    adb("shell", "input", "text", "North")
    adb("shell", "input", "keyevent", "111")
    tap("Start")
    wait("Recording", 10)
    wait("North", 5)
    time.sleep(8)
    shot("recording")
    tap("Stop")
    wait("Ready", 15)
    tap("Surveys")
    wait("North", 10)
    shot("surveys")
    tap("Scanner")
    tap("Still scan")
    wait("Hold still", 8)
    wait("Do not move", 12)
    wait("Ready", 60)
    assert len(s.files()) >= 3, s.files()


def write(field, text):
    tap(field)
    adb("shell", "input", "text", text.replace(" ", "%s"))
    adb("shell", "input", "keyevent", "111")  # closes the keyboard


def survey_steps(s):
    """Name, marks with and without a link, the app is killed meanwhile, summary, details."""
    assert any(x.startswith(("All checks fine", "Fine, but")) for x in texts()), texts()
    write("name", "North 1")
    tap("Start")
    wait("Recording", 10)
    tap("mark-Junction")
    write("mark-text", "narrow left")
    saved = lambda: s.call("GET", "/v1/surveys")["surveys"][0]  # noqa: E731
    s.until("mark with its text on the scanner", lambda _: [m["text"] for m in saved()["marks"]] == ["narrow left"], 15)
    shot("steps-marks")
    subprocess.run(["docker", "exec", s.name, "pkill", "-STOP", "-f", "mandeye_gateway --config"], check=True)
    wait("Link lost", 25)
    tap("mark-Problem")
    wait("not yet on the scanner", 5)
    adb("shell", "am", "force-stop", APP)  # the phone ends the app before the link is back
    subprocess.run(["docker", "exec", s.name, "pkill", "-CONT", "-f", "mandeye_gateway --config"], check=True)
    assert len(saved()["marks"]) == 1
    adb("shell", "monkey", "-p", APP, "-c", "android.intent.category.LAUNCHER", "1")
    wait("Recording", 40)
    s.until("the other mark after the app was opened again", lambda _: len(saved()["marks"]) == 2, 25)
    tap("Stop")
    wait("North 1 finished", 20)
    wait("All files saved, no problems noticed", 25)
    shot("steps-summary")
    tap("summary-details")
    wait("narrow left", 10)
    shot("steps-details")
    assert len(saved()["notes_files"]) == 2, saved()["notes_files"]
    return "both marks and the notes are on the stick"


def follow(s):
    """The phone calculates the way itself; the summary tells how far it went."""
    tap("Settings")
    tap("where-phone")
    wait("Automatic", 5)
    shot("follow-settings")
    tap("tab-Scanner")
    tap("Start")
    wait("Recording", 10)
    tap("tab-View")
    tap("source")
    t = wait("Following", 40)
    time.sleep(45)
    shot("follow-map")
    walked = max(int(m[1]) for x in texts() if (m := re.search(r"(\d+) m walked", x)))
    assert walked >= 8, walked
    tap("tab-Scanner")
    tap("Stop")
    wait("Tracking", 25)
    shot("follow-summary")
    now = texts()
    way = next(x for x in now if re.fullmatch(r"(about|at least) \d+ m", x))
    assert "not lost" in now, now
    return f"followed after {t} s, {walked} m on the map, in the summary: {way}"


def stopped(s):
    """The phone calculates, locked, and its data stops coming: it says so, and says when it goes on. A lost link is told once only."""
    tap("Settings")
    tap("where-phone")
    wait("Automatic", 5)
    tap("tab-Scanner")
    tap("Start")
    wait("Recording", 10)
    time.sleep(12)
    adb("shell", "input", "keyevent", "223")
    live = lambda signal: subprocess.run(["docker", "exec", "-u", "0", s.name, "pkill", signal, "-f", "mandeye_gateway[.]live"], check=True)  # noqa: E731
    live("-STOP")
    t = notice("The way is not calculated", 40)
    live("-CONT")
    again = notice("it goes on again", 30)
    adb("shell", "input", "keyevent", "224")
    adb("shell", "wm", "dismiss-keyguard")
    shot("stopped-after")
    gateway = lambda signal: subprocess.run(["docker", "exec", s.name, "pkill", signal, "-f", "mandeye_gateway --config"], check=True)  # noqa: E731
    gateway("-STOP")
    live("-STOP")
    wait("Link lost", 25)
    time.sleep(20)
    texts_now = [x for _, _, x in notices()]
    gateway("-CONT")
    live("-CONT")
    wait("Link lost", 25, gone=True)
    assert not any("The way is not calculated" in x for x in texts_now), texts_now
    shot("stopped-link-back")
    time.sleep(4)  # the banners go, and the page moves
    tap("Stop")
    wait("Ready", 20)
    return f"told after {t} s with the phone locked, and {again} s after the data came again"


def link_loss(s):
    """Link lost, app closed and opened again, phone locked: the recording is untouched."""
    tap("Start")
    wait("Recording", 10)
    subprocess.run(["docker", "exec", s.name, "pkill", "-STOP", "-f", "mandeye_gateway"], check=True)
    wait("Link lost", 25)
    wait("The recording continues on the scanner.", 3)
    shot("link-lost")
    adb("shell", "input", "keyevent", "223")  # screen off
    t = notice("No contact with the scanner", 90)
    subprocess.run(["docker", "exec", s.name, "pkill", "-CONT", "-f", "mandeye_gateway"], check=True)
    notice("No contact with the scanner", 25, gone=True)
    adb("shell", "input", "keyevent", "224")
    adb("shell", "wm", "dismiss-keyguard")
    adb("shell", "am", "force-stop", APP)
    adb("shell", "monkey", "-p", APP, "-c", "android.intent.category.LAUNCHER", "1")
    wait("Recording", 40)
    tap("Stop")
    wait("Ready", 20)
    n = [int(f[-8:-4]) for f in s.files()]
    assert n == list(range(len(n))) and len(n) >= 10, n
    return f"notified {t} s after the screen went off; {len(n)} files without a gap"


def locked(s):
    """An alert reaches the locked phone while the app is in the background."""
    tap("Start")
    wait("Recording", 10)
    time.sleep(6)
    adb("shell", "input", "keyevent", "3")
    adb("shell", "input", "keyevent", "223")
    time.sleep(3)
    s.fault("full_disk")
    t = notice("Saving failed", 25)
    assert ("critical", "Scanner: check now") in [(c, title) for c, title, _ in notices()], notices()
    s.fault("full_disk", "off")
    notice("Saving failed", 20, gone=True)
    adb("shell", "input", "keyevent", "224")
    adb("shell", "wm", "dismiss-keyguard")
    return f"notified after {t} s"


ALERTS = {"silent": ("Lidar silent", "No motion data"), "no_imu": ("No motion data",), "full_disk": ("Saving failed",), "slow_disk": ("USB stick too slow",),
          "under_voltage": ("Low voltage",), "throttled": ("Scanner slowed down",), "hot": ("Scanner hot",), "hang": ("Recording program silent",)}


def alerts(s):
    """Every fault shows its own text in the app and disappears again."""
    times = {}
    for fault, expected in ALERTS.items():
        if s.status()["state"] != "recording":
            s.command("start")
            time.sleep(6)
        s.fault(fault)
        times[fault] = max(wait(text, 30) for text in expected)
        if fault == "full_disk":
            shot("alert")
        s.fault(fault, "off")
        if fault == "hot":
            s.run("fault.sh", "hot", "off")
        for text in expected:
            wait(text, 30, gone=True)
    s.fault("crash")
    times["crash"] = wait("Scanner restarted itself", 30)
    return str(times)


def other_tabs(s):
    """A critical alert shows on every tab, leads to the details, and does not spoil the time left."""
    tap("Start")
    wait("Recording", 10)
    time.sleep(12)  # two files, so the rate is measured
    before = s.status()["storage"]["minutes_left"]
    tap("View")
    wait("Tap for details", 2, gone=True)
    s.fault("silent")
    both = "No motion data · Lidar silent", "Lidar silent · No motion data"
    start = time.time()
    while not any(b in texts() for b in both):
        assert time.time() - start < 20, texts()
    t = round(time.time() - start, 1)
    shot("critical-view")
    for tab in ("Surveys", "Settings"):
        tap(tab)
        wait("Tap for details", 5)
    shot("critical-settings")
    time.sleep(12)  # empty files
    after = s.status()["storage"]["minutes_left"]
    assert 0.7 * before < after < 1.3 * before, (before, after)
    tap("critical")
    wait("Check the lidar cable.", 5)
    wait("Tap for details", 2, gone=True)
    s.fault("silent", "off")
    wait("Lidar silent", 20, gone=True)
    tap("View")
    wait("Tap for details", 2, gone=True)
    return f"shown after {t} s; minutes left {before} -> {after} while silent"


def gateway(s, signal):
    subprocess.run(["docker", "exec", s.name, "pkill", f"-{signal}", "-f", "mandeye_gateway --config"], check=True)


def switch_off(s):
    tap("Switch the scanner off")
    wait("somebody must switch it on by hand", 5)
    tap("Switch off now")
    wait("Do not cut the power yet", 15)
    shot("off-waiting")
    wait("Switched off", 40)
    shot("off")
    assert subprocess.run(["docker", "ps", "-q", "-f", f"name={s.name}"], capture_output=True, text=True).stdout == "", "the scanner still runs"
    assert all(channel != "critical" for channel, *_ in notices()), notices()


def two_scanners(s):
    """The second one is added by its code, both stay in the list, and leaving one that records needs a second press."""
    port = two_ports()
    other = Scanner("app-second", sys.argv[1], DISK_MB=2500, GATEWAY_PORT=port)
    other.url = f"http://127.0.0.1:{port}"
    first = s.url.replace("127.0.0.1", "10.0.2.2")
    try:
        other.state("recording", 45)
        adb("shell", f"am start -W -a android.intent.action.VIEW -d 'mandeye://connect?url=http://10.0.2.2:{port}&token={TOKEN}&name=Blue' {APP}")
        wait("Recording", 30)
        tap("Settings")
        wait("Blue, in use", 5)
        shot("two-scanners")
        tap("use-scanner")
        wait("Blue is recording", 5)
        tap("stay")
        adb("shell", f"am start -W -a android.intent.action.VIEW -d 'mandeye://connect?url={first}&token={TOKEN}&name=scanner' {APP}")
        wait("Blue is recording", 10)  # a code from outside the app asks as well
        tap("stay")
        tap("use-scanner")
        tap("leave")
        wait("Ready", 30)
        tap("Settings")
        wait("scanner, in use", 5)
        adb("shell", "am", "force-stop", APP)
        adb("shell", "monkey", "-p", APP, "-c", "android.intent.category.LAUNCHER", "1")
        wait("Ready", 40)
        tap("Settings")
        wait("Blue", 5)
        assert other.status()["state"] == "recording"
    finally:
        subprocess.run(["docker", "rm", "-f", other.name], capture_output=True)


def copy_files(s):
    """At 1 MB per second: the link breaks, a recording comes in between, the app is ended. In the end every byte is there."""
    write("name", "Hall 1")
    tap("Start")
    wait("Recording", 10)
    time.sleep(42)
    tap("Stop")
    wait("Hall 1 finished", 20)
    wait("All files saved, no problems noticed", 25)
    survey = s.call("GET", "/v1/surveys")["surveys"][0]
    tap("summary-details")
    tap("copy-start")
    wait("Copying", 15)
    time.sleep(3)
    shot("copying")
    gateway(s, "STOP")
    wait("Waiting for the link", 45)
    gateway(s, "CONT")
    wait("Copying", 40)
    s.command("start")
    wait("only while nothing is being recorded", 15)
    s.command("stop")
    wait("Copying", 40)
    adb("shell", "am", "force-stop", APP)
    folder = adb("shell", "ls -t /sdcard/Download/MANDEYE").splitlines()[0].strip()
    adb("shell", "monkey", "-p", APP, "-c", "android.intent.category.LAUNCHER", "1")
    wait("Ready", 40)
    tap("Surveys")
    tap("Hall 1, details")
    wait("Stopped at", 10)
    tap("copy-start")
    wait("Copied:", 90)
    shot("copied")

    def sums(text):
        return {line.split(None, 1)[1].removeprefix("./"): line.split()[0] for line in text.splitlines() if line.strip()}

    here = sums(adb("shell", f"cd '/sdcard/Download/MANDEYE/{folder}' && find . -type f -exec sha256sum {{}} +"))
    listed = s.call("GET", f"/v1/surveys/{survey['id']}/files")
    there = sums(subprocess.run(["docker", "exec", "-w", "/data", s.name, "sha256sum", *sorted(f["path"] for f in listed["files"])],
                                capture_output=True, text=True, check=True).stdout)
    assert here == there and len(there) > 10, (len(here), len(there), set(here) ^ set(there))
    adb("shell", f"rm '/sdcard/Download/MANDEYE/{folder}/{min(there)}'")
    tap("Back to the list")
    tap("Hall 1, details")
    wait("not on the phone any more", 10)
    tap("copy-start")
    wait("Copied:", 30)
    tap("copy-remove")
    tap("copy-remove-yes")
    wait("Copied:", 10, gone=True)
    assert folder not in adb("shell", "ls /sdcard/Download/MANDEYE"), "something is left on the phone"
    return f"{len(there)} files, {listed['bytes'] / 1e6:.0f} MB, all equal"


def refused(s):
    adb("shell", "pm", "clear", APP)
    adb("shell", "pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
    url = f"mandeye://connect?url=http://10.0.2.2:{s.url.rsplit(':', 1)[1]}&token=wrong"
    adb("shell", f"am start -W -a android.intent.action.VIEW -d '{url}' {APP}")
    wait("Access refused", 30)


TRIALS = {f.__name__: f for f in (main_functions, survey_steps, follow, stopped, link_loss, locked, alerts, other_tabs, refused, switch_off, two_scanners, copy_files)}

if __name__ == "__main__":
    ctl, apk, names = sys.argv[1], sys.argv[2], sys.argv[3:] or list(TRIALS)
    print(adb("install", "-r", "-g", apk, timeout=180).strip().splitlines()[-1])
    awake()
    READER = reader()
    failed = False
    for name in names:  # one phone, so one after the other
        port, start, more = two_ports(), time.time(), {}
        if name in ("follow", "stopped"):
            more = {"LIVE_PORT": port + 1, "REPLAY": os.environ["REPLAY"]}
        if name == "copy_files":
            more = {"COPY_MB_PER_S": 1.0}
        s = Scanner(f"app-{name.replace('_', '-')}", ctl, DISK_MB=2500, GATEWAY_PORT=port, **more)
        s.url = f"http://127.0.0.1:{port}"
        try:
            s.state("recording", 45)  # this scanner starts by itself when switched on
            time.sleep(1)
            s.command("stop")
            s.state("idle", 20)
            connect(s)
            note = TRIALS[name](s)
            print(f"PASS {name:15} {time.time() - start:4.0f} s  {note or ''}", flush=True)
        except Exception as e:
            failed = True
            shot(f"failed-{name}")
            print(f"FAIL {name}: {type(e).__name__} {e}", flush=True)
        finally:
            subprocess.run(["docker", "rm", "-f", s.name], capture_output=True)
    sys.exit(failed)
