"""The real app on an Android emulator, against gateway, real controller and simulated lidar.

usage: phone.py CTL_DIR APK [NAME ...]        ANDROID_HOME=sdk  ADB=path/to/adb  SERIAL=emulator-5594  SHOTS=folder  REPLAY=cave.replay (beside it ring.replay)
Needs pillow and av. Shows what a person would see: it reads the screen and the notifications, and taps buttons by their label.
"""
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import time

import av
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).parents[2] / "simulator"))
from large import LargeMap  # noqa: E402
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


def vpn_app():
    """Build and install TrialVpn, a VPN that apps may not go around, as Tailscale is one."""
    sdk, here = pathlib.Path(os.environ["ANDROID_HOME"]), pathlib.Path(__file__).parent
    api = max((sdk / "platforms").glob("android-3[0-9]")) / "android.jar"
    tools = max((sdk / "build-tools").iterdir())
    with tempfile.TemporaryDirectory() as out:
        for c in (["javac", "--release", "11", "-cp", api, "-d", out, here / "TrialVpn.java"],
                  [tools / "aapt2", "link", "-I", api, "--manifest", here / "TrialVpn.xml", "-o", f"{out}/vpn.apk"],
                  ["sh", "-c", f"cd {out} && {tools}/d8 --lib {api} --output . trial/vpn/*.class && zip -q vpn.apk classes.dex"],
                  ["keytool", "-genkeypair", "-keystore", f"{out}/key", "-storepass", "trial1", "-alias", "trial", "-keyalg", "RSA", "-dname", "CN=trial"],
                  [tools / "apksigner", "sign", "--min-sdk-version", "30", "--ks", f"{out}/key", "--ks-pass", "pass:trial1", f"{out}/vpn.apk"]):
            subprocess.run(c, check=True, capture_output=True)
        adb("uninstall", "trial.vpn")
        assert "Success" in adb("install", f"{out}/vpn.apk", timeout=60)
    adb("shell", "appops", "set", "trial.vpn", "ACTIVATE_VPN", "allow")


def screen(fingers=""):
    """Everything visible: (x, y, enabled, id, label, text). fingers: see ScreenReader.java"""
    READER.stdin.write(f"{fingers}\n")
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
    wait("Stop", 10)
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
    info = s.call("GET", "/v1/info")
    tap("Settings")
    down_to("versions-help")
    tap("versions-help")
    swipe()
    wait("not made or endorsed by the original project", 5)
    swipe()
    time.sleep(1)
    shot("versions")
    for said in (json.loads((pathlib.Path(__file__).parents[1] / "app.json").read_text())["expo"]["version"], info["gateway_version"], f"{info['controller']['version']} modified, build {info['controller']['hash']}"):
        assert any(said in x for x in texts()), (said, texts())


def down_to(name):
    """The settings are long."""
    for _ in range(25):
        if any(n[3] == name for n in screen()):
            return
        swipe()
        time.sleep(0.5)
    raise AssertionError(f"{name} was not found further down; screen: {texts()}")


def write(field, text):
    tap(field)
    adb("shell", "input", "text", text.replace(" ", "%s"))
    adb("shell", "input", "keyevent", "111")  # closes the keyboard


def survey_steps(s):
    """Name, marks with and without a link, the app is killed meanwhile, summary, details."""
    assert any(x.startswith(("All checks fine", "Fine, but")) for x in texts()), texts()
    write("name", "North 1")
    tap("Start")
    wait("Stop", 10)
    time.sleep(8)  # the scanner's map begins with the recording, although nobody looks at it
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
    away = f"/v1/surveys/{saved()['id']}/marks/of-another-phone"
    s.call("PUT", away, {"kind": "Note", "text": None, "at_s": 5, "phone_time": None, "place": None})
    adb("shell", "monkey", "-p", APP, "-c", "android.intent.category.LAUNCHER", "1")
    wait("Recording", 40)
    s.until("the other mark after the app was opened again", lambda _: len(saved()["marks"]) == 3, 25)
    s.until("its place, although it was set without a link", lambda _: [(m["kind"], len(m["place"] or [])) for m in saved()["marks"] if m["kind"] != "Note"] == [("Junction", 3), ("Problem", 3)], 25)
    tap("tab-View")
    tap("source")
    wait("Following", 40)
    wait("1 mark is not on this map", 15)
    s.call("DELETE", away)
    shot("steps-map-after")
    tap("tab-Scanner")
    tap("Stop")
    wait("North 1 finished", 20)
    wait("All files saved, no problems noticed", 25)
    shot("steps-summary")
    tap("summary-details")
    wait("narrow left", 10)
    shot("steps-details")
    assert len(saved()["notes_files"]) == 2, saved()["notes_files"]
    return "both marks and the notes are on the stick"


def rename(s):
    """A new name without the scanner survives the end of the app and is sent later. One that was changed on the scanner meanwhile is not replaced without asking."""
    write("name", "Hall 1")
    tap("Start")
    wait("Stop", 10)
    time.sleep(6)
    tap("Stop")
    wait("Hall 1 finished", 25)
    there = lambda: s.call("GET", "/v1/surveys")["surveys"][0]  # noqa: E731
    survey = there()["id"]
    entry = f"survey-{survey}"

    def give(name):
        tap("rename")
        time.sleep(1.5)  # the old name is selected then
        adb("shell", "input", "text", name.replace(" ", "%s"))
        adb("shell", "input", "keyevent", "111")
        tap("rename-save")
        wait(name, 5)

    gateway(s, "STOP")
    wait("Link lost", 25)
    tap("Surveys")
    tap(entry)
    give("Great hall")
    wait("On the scanner: Hall 1", 5)
    shot("rename-waits")
    adb("shell", "am", "force-stop", APP)
    adb("shell", "monkey", "-p", APP, "-c", "android.intent.category.LAUNCHER", "1")
    wait("Surveys", 40)
    tap("Surveys")
    wait("On the scanner: Hall 1", 10)
    tap(entry)
    wait("Great hall", 5)
    gateway(s, "CONT")
    sent = s.until("the name after the link is back", lambda _: there()["name"] == "Great hall", 40)
    wait("On the scanner:", 10, gone=True)
    gateway(s, "STOP")
    tap("tab-Scanner")
    wait("Link lost", 25)
    tap("tab-Surveys")
    give("Mine")
    other = threading.Thread(target=s.call, args=("PUT", f"/v1/surveys/{survey}", {"name": "Theirs"}))  # another phone, whose request waits already when the scanner wakes up
    other.start()
    time.sleep(1)
    gateway(s, "CONT")
    other.join()
    wait("Which one is right?", 40)
    shot("rename-asks")
    assert there()["name"] == "Theirs", there()
    tap("rename-theirs")
    wait("Which one is right?", 5, gone=True)
    wait("Theirs", 5)
    return f"sent {sent} s after the link was back"


def hold(name, ms):
    """Keep a finger on a button."""
    end = time.time() + 10
    while not (found := [(n[0], n[1]) for n in screen() if n[3] == name]):
        assert time.time() < end, f"{name} is not on the screen: {texts()}"
        time.sleep(0.3)
    x, y = found[0]
    adb("shell", "input", "swipe", *map(str, (x, y, x + 3, y + 3, ms)))


def pictures(s):
    """Pictures and voice notes of a mark, also without a link; the app is killed before they are sent."""
    marks = lambda: s.call("GET", "/v1/surveys")["surveys"][0]["marks"]  # noqa: E731
    kinds = lambda: sorted(m["type"] for x in marks() for m in x["media"])  # noqa: E731
    adb("shell", "pm", "grant", APP, "android.permission.CAMERA")
    write("name", "Pictures")
    tap("Start")
    wait("Stop", 10)
    tap("mark-Junction")
    tap("picture-add")
    wait("Take the picture", 15)
    time.sleep(3)  # the camera of the emulator starts slowly
    tap("Light: off")
    wait("Light: on", 5)
    shot("pictures-camera")
    tap("shutter")
    wait("1 only on this phone", 25)
    hold("voice-add", 1200)  # Android asks the first time
    wait("While using the app", 10)
    time.sleep(1.5)  # Android ignores a tap that comes too soon
    tap("While using the app")
    wait("Now hold the button", 10)
    hold("voice-add", 200)
    wait("Too short", 5)
    hold("voice-add", 3000)
    wait("Play voice note, 0:0", 8)
    tap("media-voice")
    wait("Stop playing", 3)
    wait("Play voice note", 8)
    shot("pictures-mark")
    tap("tab-View")
    tap("mark")
    tap("mark-Station")
    wait("Station kept", 10)
    tap("picture-add")
    wait("Take the picture", 15)
    tap("camera-cancel")
    hold("voice-add", 2500)
    wait("Play voice note", 8)
    shot("pictures-view")
    tap("marked-done")
    wait("Play voice note", 5, gone=True)
    tap("tab-Scanner")
    subprocess.run(["docker", "exec", s.name, "pkill", "-STOP", "-f", "mandeye_gateway --config"], check=True)
    wait("Link lost", 25)
    tap("mark-Problem")
    tap("picture-add")
    wait("Take the picture", 15)
    time.sleep(3)
    tap("shutter")
    wait("1 only on this phone", 25)
    adb("shell", "am", "force-stop", APP)
    subprocess.run(["docker", "exec", s.name, "pkill", "-CONT", "-f", "mandeye_gateway --config"], check=True)
    adb("shell", "monkey", "-p", APP, "-c", "android.intent.category.LAUNCHER", "1")
    wait("Recording", 40)
    s.until("all marks", lambda _: len(marks()) == 3, 25)
    assert kinds() == [], "sent during the recording"
    tap("Stop")
    sent = s.until("everything on the scanner", lambda _: kinds() == ["picture", "picture", "voice", "voice"], 60)
    files = s.notes(SHOTS)
    sizes = [Image.open(f).size for f in files.rglob("*.jpg")]
    with av.open(str(next(files.rglob("*.m4a")))) as f:
        voice = sum(x.samples for x in f.decode(audio=0)) / f.streams.audio[0].codec_context.sample_rate
    assert len(sizes) == 2 and all(max(x) <= 2560 and x[1] > x[0] for x in sizes), sizes  # the phone stands upright
    assert 1.5 < voice < 4, voice
    tap("summary-details")
    wait("Back to the list", 15)
    down_to("media-voice")
    wait("Play voice note", 15)
    shot("pictures-details")
    adb("shell", "input", "keyevent", "4")
    return f"on the scanner {sent} s after the end, {sizes}, voice {voice:.1f} s"


def follow(s):
    """The phone calculates the way itself; the summary tells how far it went."""
    tap("Settings")
    down_to("where-phone")
    tap("where-phone")
    swipe()
    wait("Automatic", 5)
    shot("follow-settings")
    down_to("check-weak")
    tap("check-weak")
    wait("How to tell you:", 5)
    shot("follow-message")
    tap("tab-Scanner")
    tap("Start")
    wait("Stop", 10)
    tap("tab-View")
    tap("source")
    t = wait("Following", 40)
    time.sleep(45)
    shot("follow-map")
    walked = max(int(m[1]) for x in texts() if (m := re.search(r"(\d+) m walked", x)))
    assert walked >= 8, walked
    tap("tab-Scanner")
    wait("Mark this place", 10)
    time.sleep(2)
    tap("mark-Junction")
    s.until("a mark with its place in the phone's map", lambda _: [len(m["place"] or []) for m in s.call("GET", "/v1/surveys")["surveys"][0]["marks"]] == [3], 60)  # this phone may be far behind
    shot("follow-mark")
    assert subprocess.run(["docker", "exec", s.name, "pgrep", "-f", "mandeye_gateway.track"], capture_output=True).returncode == 1, "the scanner calculates, too"
    tap("Stop")
    wait("Tracking", 25)
    shot("follow-summary")
    now = texts()
    way = next(x for x in now if re.fullmatch(r"(about|at least) \d+ m", x))
    assert "not lost" in now, now
    return f"followed after {t} s, {walked} m on the map, in the summary: {way}"


def laps(s):
    """In a cave that is a ring the phone notices that it was here before, and the next recording goes on in the map of the first."""
    tap("Settings")
    down_to("where-phone")
    tap("where-phone")
    swipe()
    wait("Automatic", 5)
    tap("tab-Scanner")
    tap("Start")
    wait("Stop", 10)
    tap("tab-View")
    tap("source")
    wait("Following", 40)
    time.sleep(20)
    tap("loop-open")
    tap("loop-check")  # too early: nothing was here before
    wait("No earlier part of the way is near", 20)
    shot("laps-too-early")
    t = noticed("odometry-loop", 110)
    shot("laps-closed")
    time.sleep(12)
    tap("tab-Scanner")
    tap("Stop")
    wait("Ready", 60)
    tap("earlier")
    swipe()  # the list opens below what is on the screen
    kept, until = [], time.time() + 120
    while not kept and time.time() < until:  # the map is kept when all of the data is calculated, and this phone may be far behind
        time.sleep(1)
        kept = [n[3] for n in screen() if n[3].startswith("earlier-") and n[3] != "earlier-late"]
    assert len(kept) == 1, kept
    tap(kept[0])
    wait("goes on in the map of", 5)
    shot("laps-earlier")
    tap("Start")
    wait("Stop", 10)
    tap("tab-View")
    if "Show map" in texts():
        tap("source")
    again = wait("Grey: the earlier map.", 90)
    time.sleep(5)
    shot("laps-grey")
    tap("tab-Scanner")
    tap("Stop")
    wait("Ready", 60)
    return f"loop told {t} s after the first check, earlier map recognised after {again} s"


def noticed(name, limit):
    start = time.time()
    while time.time() - start < limit:
        if any(n[3] == name for n in screen()):
            return round(time.time() - start, 1)
        time.sleep(0.3)
    raise AssertionError(f"no {name} after {limit} s; screen: {texts()}")


def stopped(s):
    """The phone calculates, locked, and its data stops coming: it says so, and says when it goes on. A lost link is told once only."""
    tap("Settings")
    down_to("where-phone")
    tap("where-phone")
    swipe()
    wait("Automatic", 5)
    tap("tab-Scanner")
    tap("Start")
    wait("Stop", 10)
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


def place(name):
    """The middle of what has this id"""
    return next((x, y) for x, y, _, n, _, _ in screen() if n == name)


def distance():
    """What the panel says, and its large number"""
    said = [n[5] for n in screen() if n[5]]
    main = next(n[5] for n in screen() if n[3] == "distance")
    return said, float(main[:-2]) if re.fullmatch(r"\d+\.\d\d m", main) else main


def pixels():
    """Share of the map that is drawn on, and the number of pixels in the colour of a measured line"""
    from PIL import Image
    raw = subprocess.run([*ADB, "exec-out", "screencap", "-p"], capture_output=True, timeout=40).stdout
    colors = Image.open(io.BytesIO(raw)).convert("RGB").crop((0, 350, 1080, 1100)).getcolors(1 << 24)
    drawn = sum(n for n, c in colors if max(abs(a - b) for a, b in zip(c, (16, 20, 24))) > 6)
    return drawn / (1080 * 750), sum(n for n, c in colors if c[0] > 240 and c[2] > 220 and c[1] < 110)


def show_map(walked):
    tap("tab-View")
    tap("source")
    wait("Following", 120)  # a long map has to be loaded before
    start = time.time()
    while not any((m := re.search(r"(\d+) m walked", x)) and int(m[1]) >= walked for x in texts()):
        assert time.time() - start < 90, texts()
        time.sleep(0.5)


def measuring(s):
    """Distances by tapping: only taps set points, walls are found, a pause keeps them."""
    show_map(9)
    tap("measure")
    wait("Tap the first point", 10)
    time.sleep(1)

    def touch(*places):
        """The first place with a wall: in a bend there can be none on one side."""
        for x, y in places:
            adb("shell", "input", "tap", str(x), str(y))
            time.sleep(1.5)
            if distance()[1] != "No point there. Tap on a wall.":
                return

    for _ in range(2):
        adb("shell", "input", "swipe", "400", "700", "700", "700", "300")
        adb("shell", "input", "swipe", "700", "700", "400", "700", "300")
    screen("440 700 640 700 300 700 780 700")
    screen("300 700 780 700 440 700 640 700")
    adb("shell", "input", "swipe", "540", "700", "540", "700", "1200")  # a long press
    time.sleep(1)
    assert distance()[1] == "Tap the first point", distance()
    touch((110, 700), (200, 700), (300, 700))
    said, main = distance()
    assert main == "Tap the next point" and any(re.match(r"Walked from the start to here: about \d+ m", x) for x in said), said
    touch((960, 700), (860, 700), (760, 700), (660, 700))
    said, first = distance()
    assert isinstance(first, float) and 0.5 < first < 15, said
    flat, up = next((float(m[1]), float(m[2].replace("−", "-"))) for x in said if (m := re.match(r"Horizontal (\S+) m, height (\S+) m", x)))
    assert abs((flat ** 2 + up ** 2) ** 0.5 - first) < 0.02, said
    assert any("not from north" in x for x in said) and any("not a survey measurement" in x for x in said), said
    touch((540, 950), (440, 950), (640, 950))
    said, second = distance()
    total = next(float(m[1]) for x in said if (m := re.match(r"Total of 2 distances: (\S+) m", x)))
    assert abs(total - first - second) < 0.02, said
    shot("measuring")
    pink = pixels()[1]
    assert pink > 300, pink
    tap("measure-undo")
    time.sleep(1)
    assert distance()[1] == first
    wait("To the scanner", 40)  # the map grows on, the view stays
    adb("shell", "input", "keyevent", "3")  # another app, and back
    time.sleep(2)
    adb("shell", "monkey", "-p", APP, "-c", "android.intent.category.LAUNCHER", "1")
    wait("Following", 30)
    time.sleep(2)
    assert distance()[1] == first, distance()
    tap("measure-end")
    wait("Keep picture" if s.status()["state"] == "recording" else "New map", 10)
    return f"{first} m, then {total} m in all"


def large_map(s):
    """Six kilometres at once, more points than are kept: all of it is seen, thinned evenly, and says so."""
    large = LargeMap(int(s.url.rsplit(":", 1)[1]) + 1, TOKEN, metres=6000)
    try:
        start = time.time()
        show_map(6000)
        loaded = time.time() - start
        wait("1 of 2 points kept, evenly", 20)
        time.sleep(1)
        shot("large-behind")
        assert pixels()[0] > 0.03, pixels()  # walls around the scanner, not only its way
        tap("from")
        for _ in range(16):  # until all of it is seen
            screen("200 700 880 700 500 700 580 700")
        time.sleep(2)
        share = pixels()[0]
        shot("large-above")
        assert share > 0.01, share
        wait("% of the points in view drawn", 20)
        screen("300 700 500 700 600 800 800 800")  # both to the side: the map is shifted
        wait("To the scanner", 10)
        shot("large-shifted")
        tap("follow")
        wait("To the scanner", 10, gone=True)
        memory = re.search(r"TOTAL PSS:\s+(\d+)", adb("shell", "dumpsys", "meminfo", APP))
        return f"there after {loaded:.0f} s; the app uses {int(memory[1]) // 1024} MB"
    finally:
        large.end()


def link_loss(s):
    """Link lost, app closed and opened again, phone locked: the recording is untouched."""
    tap("Start")
    wait("Stop", 10)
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
    wait("Stop", 10)
    time.sleep(6)
    adb("shell", "input", "keyevent", "3")
    adb("shell", "input", "keyevent", "223")
    time.sleep(3)
    s.fault("full_disk")
    t = notice("Saving failed", 25)
    assert ("alert_critical", "Scanner: check now") in [(c, title) for c, title, _ in notices()], notices()
    s.fault("full_disk", "off")
    notice("Saving failed", 20, gone=True)
    adb("shell", "input", "keyevent", "224")
    adb("shell", "wm", "dismiss-keyguard")
    return f"notified after {t} s"


ALERTS = {"silent": ("Lidar silent", "No motion data"), "no_imu": ("No motion data",), "no_power": ("Lidar without power",), "full_disk": ("Saving failed",), "slow_disk": ("USB stick too slow",),
          "under_voltage": ("Low voltage",), "throttled": ("Scanner slowed down",), "hot": ("Scanner hot",), "hang": ("Recording program silent",),
          "dirty": ("Lidar window dirty",), "lidar_hot": ("Lidar hot (0114)",), "lidar_voltage": ("Lidar: wrong voltage (0116)",), "lidar_damaged": ("Lidar reports a fault (0118)",)}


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


def rest(s):
    """The lidar rests without a recording; a start wakes it, and so does the button of the view"""
    wait("The lidar rests. A start wakes it, which takes about 10 seconds.", 30)
    wait("All checks fine", 5)
    shot("resting")
    tap("View")
    tap("Wake the lidar")
    wait("The lidar is waking up. This takes about 10 seconds.", 5)
    shot("view-waking")
    wait("Live,", 20)
    tap("Scanner")
    wait("The lidar rests.", 40)
    tap("name")
    adb("shell", "input", "text", "Rested")
    adb("shell", "input", "keyevent", "111")
    tap("Start")
    woken = wait("Waking the lidar", 5)
    shot("waking")
    notice("Waking the lidar", 5)
    begun = wait("Stop", 15)
    wait("Rested", 5)
    time.sleep(8)
    assert not s.codes() and s.status()["recording"]["elapsed_s"] < 14, s.status()
    tap("Stop")
    wait("Ready", 15)
    return f"waking shown after {woken} s, recording {begun} s later"


def other_tabs(s):
    """A critical alert shows on every tab, leads to the details, and does not spoil the time left."""
    tap("Start")
    wait("Stop", 10)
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
    assert all(channel != "alert_critical" for channel, *_ in notices()), notices()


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
        wait("Blue is recording", 5, gone=True)  # everything moves up
        adb("shell", f"am start -W -a android.intent.action.VIEW -d 'mandeye://connect?url={first}&token={TOKEN}&name=scanner' {APP}")
        wait("Blue is recording", 10)  # a code from outside the app asks as well
        tap("stay")
        wait("Blue is recording", 5, gone=True)  # everything moves up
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
    wait("Stop", 10)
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


def maintenance(s):
    """Statistics are read only while somebody looks at them; logs are shown and kept on the phone."""
    def reads(seconds=6):
        """How often the service on the scanner reads a file; statistics need hundreds each time"""
        count = lambda: int(re.search(r"syscr: (\d+)", subprocess.run(["docker", "exec", s.name, "sh", "-c", "cat /proc/$(pgrep -f 'mandeye_gateway --config' | head -1)/io"],  # noqa: E731
                                                                      capture_output=True, text=True, check=True).stdout)[1])
        before = count()
        time.sleep(seconds)
        return count() - before

    tap("Settings")
    tap("statistics")
    wait("of 1041 packets/s", 10)
    shot("statistics")
    looking = reads()
    adb("shell", "input", "keyevent", "3")
    time.sleep(3)
    assert APP not in adb("shell", "dumpsys activity activities | grep topResumedActivity"), "the app is still in front"
    behind = reads()
    adb("shell", "monkey", "-p", APP, "-c", "android.intent.category.LAUNCHER", "1")
    wait("of 1041 packets/s", 10)
    assert looking > 5 * behind, (looking, behind)
    down_to("statistics-off")
    tap("statistics-off")
    wait("switched off on this scanner, for every phone", 8)
    assert s.call("GET", "/v1/switches")["statistics"] == "off"
    tap("statistics-on")
    wait("of 1041 packets/s", 10)
    tap("Back to the settings")
    time.sleep(3)
    closed = reads()
    assert looking > 5 * closed, (looking, closed)
    tap("logs")
    wait("1 before: ", 8)
    tap("log-read")
    wait("Found: SIM0001", 10)
    shot("lidar-events")
    before = set(adb("shell", "ls /sdcard/Download/MANDEYE").split("\n"))
    tap("log-save")
    wait("Saved: Download/MANDEYE/", 10)
    tap("log-everything")
    wait(" report ", 60)
    new = sorted(set(adb("shell", "ls /sdcard/Download/MANDEYE").split("\n")) - before)
    assert len(new) == 2 and all(n.strip().endswith(".txt") for n in new), new
    report = max((adb("shell", f"cat '/sdcard/Download/MANDEYE/{n.strip()}'") for n in new), key=len)
    for n in new:
        adb("shell", f"rm '/sdcard/Download/MANDEYE/{n.strip()}'")
    assert "Report about the scanner" in report and "Found: SIM0001" in report and TOKEN not in report, report[:2000]
    return f"{len(report) // 1000} kB saved; files read in 6 s: {looking}, behind another app {behind}, closed {closed}"


def recording_check(s):
    """The check of a recording, asked for and by itself, and telemetry for one recording."""
    s.record(16)
    s.command("stop")
    tap("check-recording")
    good = wait("Good: complete, and the lidar sent everything.", 30)
    shot("check-good")
    tap("summary-done")
    tap("Settings")
    down_to("telemetry-next")
    tap("telemetry-next")
    wait("With the next recording only", 8)
    shot("telemetry")
    down_to("set-check")
    tap("set-check")
    wait("Check after each recording: on", 5)
    tap("Scanner")
    s.command("start")
    time.sleep(8)
    s.fault("silent")
    time.sleep(3)
    s.fault("silent", "off")
    time.sleep(8)
    s.command("stop")
    wait("Bad: consider repeating it.", 30)
    wait("Points missing: ", 2)
    shot("check-bad")
    assert s.call("GET", "/v1/telemetry")["mode"] == "off"
    files = subprocess.run(["docker", "exec", s.name, "sh", "-c", "ls /data/notes"], capture_output=True, text=True, check=True).stdout.split()
    assert sum(f.endswith("_telemetry.csv") for f in files) == 1, files
    down_to("summary-done")
    tap("summary-done")
    tap("Settings")
    down_to("set-check")
    tap("set-check")
    wait("Check after each recording: off", 5)
    return f"checked in {good} s"


def refused(s):
    adb("shell", "pm", "clear", APP)
    adb("shell", "pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
    url = f"mandeye://connect?url=http://10.0.2.2:{s.url.rsplit(':', 1)[1]}&token=wrong"
    adb("shell", f"am start -W -a android.intent.action.VIEW -d '{url}' {APP}")
    wait("Access refused", 30)


def scanner_wifi(s):
    """The code names a WiFi. Switched off: say so, and go on by itself. Already in it: use it, without a window of Android. Refused: ask again."""
    port = s.url.rsplit(":", 1)[1]

    def code(ssid, port):
        adb("shell", f"am start -W -a android.intent.action.VIEW -d 'mandeye://connect?url=http://10.0.2.2:{port}&token={TOKEN}&ssid={ssid}&password=12345678' {APP}")

    def android_asks():
        return "NetworkRequestDialogActivity" in adb("shell", "dumpsys activity activities | grep -i resumed")

    def asked(limit=30):
        start = time.time()
        while not android_asks():
            assert time.time() - start < limit, f"Android did not ask; screen: {texts()}"
            time.sleep(0.5)

    try:
        adb("shell", "pm", "clear", APP)
        adb("shell", "pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
        adb("shell", "am", "force-stop", "com.android.settings")  # its window may still be open for an earlier trial
        adb("shell", "svc", "wifi", "disable")
        time.sleep(3)
        code("AndroidWifi", port)
        wait("WiFi is off", 20)
        shot("wifi-off")
        adb("shell", "svc", "wifi", "enable")
        by_itself = wait("Ready", 40)
        assert not android_asks()
        adb("shell", "svc", "wifi", "disable")  # and once more while connected
        wait("WiFi of this phone is off", 30)
        adb("shell", "svc", "wifi", "enable")
        back = wait("Ready", 40)
        assert not android_asks()
        code("Nowhere", 9)  # nobody answers there
        asked()
        wait("Cancel", 50)  # Android offers it only after a while
        tap("Cancel")
        wait("No scanner WiFi", 30)
        shot("wifi-refused")
        tap("Try again")
        asked()
        wait("Cancel", 50)  # Android offers it only after a while
        tap("Cancel")
        wait("No scanner WiFi", 30)
        code("Nowhere", 9)  # the same code once more also asks again
        asked()
        adb("shell", "am", "force-stop", "com.android.settings")  # the window goes, and nobody tells the app
        adb("shell", "am", "start", "-n", f"{APP}/.MainActivity")
        wait("No scanner WiFi", 110)
    finally:
        adb("shell", "svc", "wifi", "enable")
    return f"connected {by_itself} s after WiFi was on, back after {back} s"


def join(limit):
    """Android's window: choose the WiFi if it does not do so itself."""
    start = time.time()
    while "Ready" not in (seen := texts()):
        assert time.time() - start < limit, f"not joined; screen: {seen}"
        for label in ("AndroidWifi", "Connect"):
            if label in seen and "Cancel" in seen:
                tap(label)
        time.sleep(1)
    return round(time.time() - start)


def forget():
    for line in adb("shell", "cmd", "wifi", "list-networks").splitlines():
        if "AndroidWifi" in line:
            adb("shell", "cmd", "wifi", "forget-network", line.split()[0])


def lost_wifi(s):
    """The scanner's WiFi goes while the phone's stays on: Android is asked again, first for a WiFi that the phone knew, then for one that it joined for the app."""
    port = s.url.rsplit(":", 1)[1]

    try:
        adb("shell", "pm", "clear", APP)
        adb("shell", "pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
        adb("shell", "am", "force-stop", "com.android.settings")
        adb("shell", f"am start -W -a android.intent.action.VIEW -d 'mandeye://connect?url=http://10.0.2.2:{port}&token={TOKEN}&ssid=AndroidWifi' {APP}")
        wait("Ready", 40)
        forget()
        wait("Ready", 30, gone=True)
        shot("wifi-lost")
        wait("Try again", 20)
        known = join(100)  # after a minute
        adb("shell", "svc", "wifi", "disable")
        wait("WiFi of this phone is off", 30)
        adb("shell", "svc", "wifi", "enable")
        joined = join(50)
        adb("shell", "cmd", "wifi", "connect-network", "AndroidWifi", "open")  # now the user joins it in the settings
        time.sleep(3)
        wait("Ready", 40)
        time.sleep(5)
        wait("Ready", 5)
    finally:
        adb("shell", "svc", "wifi", "enable")
        adb("shell", "cmd", "wifi", "connect-network", "AndroidWifi", "open")
    return f"back {known} s after a known WiFi was lost, {joined} s after one joined for the app"


def vpn(s):
    """A VPN that apps may not go around. For its own addresses only: connect all the same. For everything: say so, also while recording, and go on by itself afterwards."""
    def switch(what):
        adb("shell", "am", "force-stop", "trial.vpn")
        if what:
            adb("shell", "am", "start", "-W", "-n", "trial.vpn/.TrialVpn", "--es", "routes", what)
        for _ in range(40):
            if ("type: VPN" in (seen := adb("shell", "dumpsys connectivity | grep NetworkAgentInfo | sed 's/ni{VPN CONNECTED/type: VPN/'"))) == bool(what):
                return
            time.sleep(0.5)
        raise AssertionError(f"VPN not switched: {seen}")

    def no_window():
        assert "NetworkRequestDialogActivity" not in adb("shell", "dumpsys activity activities | grep -i resumed")

    def recorded():
        """A VPN for everything comes and goes during a recording."""
        s.command("start")
        wait("Recording", 30)
        switch("0.0.0.0/0")
        wait("A VPN on this phone may be in the way", 40)
        shot("vpn-recording")
        time.sleep(20)  # longer than the app waits for a lost WiFi
        no_window()
        switch(None)
        back = wait("Link lost", 30, gone=True)
        no_window()
        time.sleep(3)
        s.command("stop")
        wait("Ready", 40)
        return back

    def code():
        adb("shell", "pm", "clear", APP)
        adb("shell", "pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
        adb("shell", f"am start -W -a android.intent.action.VIEW -d 'mandeye://connect?url=http://10.0.2.2:{s.url.rsplit(':', 1)[1]}&token={TOKEN}&ssid=AndroidWifi' {APP}")

    vpn_app()
    try:
        adb("shell", "am", "force-stop", "com.android.settings")
        switch("100.64.0.0/10")
        code()
        some = wait("Ready", 40)
        no_window()
        known = recorded()
        switch("0.0.0.0/0")
        code()
        named = wait("Blocked by a VPN", 40)
        notice("Blocked by a VPN", 10)
        shot("vpn-blocked")
        no_window()
        switch(None)
        back = wait("Ready", 60)
        notice("Ready", 10)
        forget()
        code()
        join(60)
        joined = recorded()  # in a WiFi that Android joined for the app
    finally:
        adb("uninstall", "trial.vpn")
        adb("shell", "cmd", "wifi", "connect-network", "AndroidWifi", "open")
    return f"connected {some} s with a VPN for other addresses; one for all addresses named after {named} s, connected {back} s after it was off, in a recording {known} s, in a WiFi joined for the app {joined} s"


def heard(since):
    """What the app says it played, and what Android's list of players says of it: [(seconds, text)], [(usage, started or not)]"""
    said = [(float(x[1]) - since, x[2].strip()) for x in re.finditer(r"^\s*(\d+\.\d+).*? Sounds\s*: (.*)$", adb("logcat", "-d", "-v", "epoch", "-s", "Sounds:I"), re.M) if float(x[1]) >= since]
    begin = adb("shell", "date", "-d", f"@{int(since)}", "+'%m-%d %H:%M:%S'").strip()
    log = "\n".join(x for x in adb("shell", "dumpsys", "audio").splitlines() if " player piid:" in x and x.strip()[:14] >= begin)
    mine = set(re.findall(rf"new player piid:(\d+) .*?package:{APP} ", log))
    usage = dict(re.findall(r"player piid:(\d+) new AudioAttributes.*?usage=(\w+)", log))
    return said, [usage.get(n) for n in re.findall(r"player piid:(\d+) event:started", log) if n in mine]


def as_root():
    """It ends what adb runs on the phone, so the reader of the screen has to begin again."""
    global READER
    if adb("shell", "id", "-u").strip() != "0":
        adb("root")
        subprocess.run([*ADB, "wait-for-device"], timeout=30)
        READER = reader()


def phone_time():
    return float(adb("shell", "date", "+%s.%N"))


def sounds(s):
    """The phone is on silent and locked. What sounds, how loud, how often; what ends it; and the settings."""
    ring = lambda mode: adb("shell", "cmd", "audio", "set-ringer-mode", mode)  # noqa: E731
    lock = lambda: adb("shell", "input", "keyevent", "223")  # noqa: E731
    plays = lambda said, name: [t for t, x in said if x.startswith(f"plays {name}: ")]  # noqa: E731
    hang_up = lambda: adb("shell", "input", "keyevent", "6")  # noqa: E731
    note = {}

    def until(what, condition, limit=30):
        end = time.time() + limit
        while not condition():
            assert time.time() < end, f"{what} not after {limit} s: {heard(since)[0]}"
            time.sleep(0.3)

    def fault(name, code):
        """Wait until it sounds."""
        nonlocal since
        since = phone_time()
        s.fault(name)
        until(f"sound of {code}", lambda: plays(heard(since)[0], code))

    def well(name, text):
        s.fault(name, "off")
        notice(text, 30, gone=True)
        time.sleep(1)

    try:
        ring("SILENT")
        since = phone_time()
        # Without a recording: once, and with the volume of notifications, so not at all now
        s.fault("no_power")
        notice("The lidar has no power", 40)
        time.sleep(8)
        said, _ = heard(since)
        assert any(x == "not heard: lidar_no_power" for _, x in said) and not plays(said, "lidar_no_power"), said
        assert '"Quiet" -> ' in adb("shell", "dumpsys", "notification", "--noredact")  # for when a recording begins
        well("no_power", "The lidar has no power")

        wait("All checks fine", 30)
        time.sleep(1)  # the buttons move up when the warning goes
        tap("Start")
        wait("Stop", 20)
        time.sleep(6)
        lock()
        time.sleep(2)
        fault("no_imu", "imu_lost")
        time.sleep(26)
        said, players = heard(since)
        times = plays(said, "imu_lost")
        assert all(x.endswith(": two_tones + words, alarm") for _, x in said if x.startswith("plays")), said
        assert len(times) >= 3 and times[-1] - times[0] < 20, said
        assert players == ["USAGE_ALARM"] * 2 * len(times), players
        assert ("alert_critical", "Scanner: check now") in [(c, title) for c, title, _ in notices()], notices()
        assert "state:started" not in "".join(x for x in adb("shell", "dumpsys", "audio").splitlines() if APP in x)
        note["on silent and locked"] = f"{len(times)} times in {times[-1] - times[0]:.0f} s"
        well("no_imu", "no motion data")

        every = lambda: [x for x in heard(since)[0] if x[1].startswith("plays")]  # noqa: E731

        def ended():
            """Nothing of it any more, although the problem goes on; what is new meanwhile may sound. Its 20 seconds must not have passed."""
            time.sleep(0.7)
            count = every()
            assert count[-1][0] < 17, count
            time.sleep(9)
            assert not {x for _, x in count} & {x for _, x in every()[len(count):]}, heard(since)[0]

        # that the screen goes on with the app does not end it, as nobody may have seen it; a touch does. A full disk is several warnings at once
        fault("full_disk", "save_failed")
        before = {x for _, x in every()}
        count = len(every())
        awake()
        wait("Saving failed", 10)
        until("one of them again with the app on the screen", lambda: any(x in before for _, x in every()[count:]), 14)
        wait("Quiet", 1)
        tap("Saving failed")
        wait("Quiet", 3, gone=True)
        ended()
        well("full_disk", "Saving failed")

        # with the app open, by its large button
        fault("silent", "lidar_lost")
        wait("Quiet", 5)
        shot("sounds-quiet")
        tap("quiet")
        wait("Quiet", 3, gone=True)
        ended()
        well("silent", "The lidar sends no data")

        # by the button of the notification, without opening the app
        if s.status()["state"] != "recording":
            s.command("start")
            time.sleep(6)
        adb("shell", "input", "keyevent", "3")
        fault("no_power", "lidar_no_power")
        adb("shell", "cmd", "statusbar", "expand-notifications")
        time.sleep(1)
        shot("sounds-notification")
        tap("Quiet")
        ended()
        notice("The lidar has no power", 2)
        adb("shell", "cmd", "statusbar", "collapse")
        well("no_power", "The lidar has no power")

        # a phone call
        adb("shell", "am", "start", "-a", "android.intent.action.CALL", "-d", "tel:5550100")
        time.sleep(6)
        assert "Actual mode = MODE_IN_CALL" in adb("shell", "dumpsys", "audio")
        since = phone_time()
        s.fault("no_imu")
        notice("no motion data", 30)
        time.sleep(5)
        said, _ = heard(since)
        assert any(x == "vibrates" for _, x in said) and not plays(said, "imu_lost"), said
        hang_up()
        until("sound after the call", lambda: plays(heard(since)[0], "imu_lost"), 15)
        note["call"] = "silent, then told"

        # Android ends the app: what was heard is not told from the beginning
        time.sleep(22)
        as_root()
        since = phone_time()
        adb("shell", f"kill -9 $(pidof {APP})")
        notice("Recording", 60)
        time.sleep(10)
        assert not plays(heard(since)[0], "imu_lost"), heard(since)[0]
        note["app ended by Android"] = "not told again"
        well("no_imu", "no motion data")

        # tapping the notification, which has to open the app anew
        fault("silent", "lidar_lost")
        adb("shell", "cmd", "statusbar", "expand-notifications")
        time.sleep(1)
        tap("The lidar sends no data.")
        wait("Lidar silent", 15)
        ended()
        well("silent", "The lidar sends no data")
    finally:
        ring("NORMAL")
        hang_up()
    return note


def sound_settings(s):
    """Every choice does what it says."""
    since = phone_time()
    last = lambda: next((x for _, x in reversed(heard(since)[0]) if x.startswith(("plays", "not heard"))), "")  # noqa: E731

    def sounds_like(text):
        end = time.time() + 6
        while last() != text:
            assert time.time() < end, f"{text!r} expected: {heard(since)[0]}"
            time.sleep(0.3)

    adb("shell", "pm", "grant", APP, "android.permission.RECORD_AUDIO")
    tap("Settings")
    down_to("sounds")
    tap("sounds")
    wait("Sounds of warnings", 5)
    shot("sounds-screen")
    tap("group-lidar")
    shot("sounds-group")
    tap("try")
    sounds_like("plays try lidar: two_tones + words, alarm")
    tap("sound-trill")
    sounds_like("plays try lidar: trill + words, alarm")
    tap("how-sound")
    tap("try")
    sounds_like("plays try lidar: trill, alarm")
    down_to("message-lidar_dirty")
    tap("message-lidar_dirty")
    wait("The voice says", 5)
    down_to("how-spoken")
    tap("how-spoken")
    down_to("try")
    shot("sounds-message")
    tap("try")
    sounds_like("plays try lidar_dirty: trill + words, notification")
    tap("sound-own")
    down_to("voice-add")
    hold("voice-add", 2500)
    sounds_like("plays try lidar_dirty: own-lidar_dirty + words, notification")
    shot("sounds-own")
    as_root()  # its file goes, and a built-in sound takes its place
    adb("shell", f"rm /data/data/{APP}/files/sounds/own-lidar_dirty")
    time.sleep(2)
    began = phone_time()
    tap("try")
    time.sleep(6)
    said, players = heard(began)
    assert any(x.startswith("cannot play Own(file=own-lidar_dirty") for _, x in said) and players[-2:] == ["USAGE_NOTIFICATION"] * 2, (said, players)
    tap("as-group")
    swipe(up=False)
    wait("Lidar window dirty: as its group", 5)
    for _ in range(4):
        swipe(up=False)
    tap("voice")
    wait("Voice: off", 5)
    tap("on-silent")
    wait("Also on silent: off", 5)
    down_to("group-disk")
    tap("group-disk")
    down_to("try")
    tap("try")
    sounds_like("plays try disk: horn, notification")
    swipe(up=False)
    time.sleep(1)
    tap("sound-phone")
    wait("Pixel Sounds", 10)  # Google's list; other phones have another
    tap("Pixel Sounds")
    wait("Drip", 10)
    tap("Drip")
    time.sleep(1)
    tap("SAVE")
    sounds_like("plays try disk: phone-disk, notification")
    shot("sounds-phone-chosen")
    adb("shell", "am", "force-stop", APP)
    adb("shell", "monkey", "-p", APP, "-c", "android.intent.category.LAUNCHER", "1")
    wait("Settings", 40)
    tap("Settings")
    down_to("sounds")
    tap("sounds")
    wait("Voice: off", 5)
    down_to("sounds-default")
    tap("sounds-default")
    for _ in range(4):
        swipe(up=False)
    wait("Voice: on", 5)
    return "kept over a restart of the app"


def there(*names):
    now = {n[3] for n in screen()}
    return [n in now for n in names]


def until(what, limit=10):
    end = time.time() + limit
    while not what():
        assert time.time() < end, f"{texts()}"
        time.sleep(0.3)


def back():
    adb("shell", "input", "keyevent", "4")


def files(s):
    """Folders, a text and a picture of the stick, and the way back with Android's own key."""
    from PIL import Image
    made = io.BytesIO()
    Image.new("RGB", (300, 400), (200, 30, 30)).save(made, "JPEG")
    subprocess.run(["docker", "exec", "-i", "-u", "0", s.name, "sh", "-c", "mkdir -p /data/notes && printf 'First line\\n' > /data/notes/a.txt && cat > /data/notes/b.jpg"], input=made.getvalue(), check=True)
    tap("Surveys")
    tap("files")
    tap("file-notes")
    wait("USB stick / notes", 5)
    shot("files")
    tap("file-a.txt")
    wait("First line", 5)
    back()
    tap("file-b.jpg")
    wait("b.jpg", 5)
    until(lambda: there("file-picture")[0])
    time.sleep(1)
    raw = subprocess.run([*ADB, "exec-out", "screencap", "-p"], capture_output=True, timeout=40).stdout
    red = sum(n for n, c in Image.open(io.BytesIO(raw)).convert("RGB").getcolors(1 << 24) if c[0] > 180 and c[1] < 60 and c[2] < 60)
    assert red > 200_000, red
    for _ in range(3):  # out of the picture, the folder and the stick
        back()
        time.sleep(0.7)
    until(lambda: there("files")[0])


def map_frames(s):
    """The map without buttons and on the full screen, and the way back with Android's own key."""
    bars = lambda: re.findall(r"type=(statusBars|navigationBars)[^\n]*?visible=(true|false)", adb("shell", "dumpsys", "window", "displays"))  # noqa: E731
    tap("Start")
    wait("Stop", 15)
    show_map(1)
    assert all(there("source", "from", "tab-View", "buttons-off", "full"))
    shot("frame-all")
    tap("buttons-off")
    until(lambda: there("source", "from", "tab-View", "full") == [False, False, True, True])
    shot("frame-bare")
    tap("full")
    time.sleep(1.5)
    if "Got it" in texts():  # Android explains a full screen once
        tap("Got it")
    until(lambda: there("source", "tab-View", "full") == [False, False, True])
    time.sleep(1)
    shot("frame-full")
    hidden = bars()
    s.fault("silent")
    wait("Lidar silent", 20)
    shot("frame-full-critical")
    s.fault("silent", "off")
    wait("Lidar silent", 30, gone=True)
    back()
    until(lambda: there("source", "tab-View") == [False, True])
    back()
    until(lambda: there("source", "tab-View") == [True, True])
    time.sleep(1)
    shown = bars()
    assert hidden and {v for _, v in hidden} == {"false"} and "true" in {v for _, v in shown}, (hidden, shown)
    assert s.status()["state"] == "recording"


def icon_buttons(s):
    """Icons instead of words: told when held, and only a large one works after a long hold."""
    tap("Settings")
    down_to("set-icons")
    time.sleep(1)  # until the page stands still
    tap("set-icons")
    wait("Icons instead of words: on", 5)
    tap("tab-Scanner")
    shot("icon-ready")
    tap("start")
    until(lambda: there("stop")[0], 15)
    shot("icon-recording")
    show_map(1)
    shot("icon-map")
    x, y = map(str, place("source"))
    held = subprocess.Popen([*ADB, "shell", "input", "swipe", x, y, x, y, "4000"])
    wait("Show now", 8)
    shot("icon-tip")
    held.wait()
    time.sleep(1)
    assert there("new", "measure") == [True, True], "it was only looked at"
    tap("source")
    until(lambda: not there("new")[0])
    tap("tab-Scanner")
    hold("stop", 1500)
    s.state("idle", 20)
    adb("shell", "am", "force-stop", APP)
    adb("shell", "monkey", "-p", APP, "-c", "android.intent.category.LAUNCHER", "1")
    until(lambda: there("start")[0], 40)
    assert "Start" not in texts(), texts()  # the setting was kept


def diagnose(s):
    """After a failure: does the scanner answer the PC and the phone, and what does the link say?"""
    dev = [os.environ["ADB"], "-s", os.environ["SERIAL"]]
    port = s.url.rsplit(":", 1)[1]
    for what, c in (("scanner", ["curl", "-s", "-m", "5", "-o", "/dev/null", "-w", "%{http_code} after %{time_total} s", "-H", f"X-Mandeye-Token: {TOKEN}", f"{s.url}/v1/status"]),
                    ("from the phone", dev + ["shell", f"toybox nc -w 3 -z 10.0.2.2 {port}; echo $?"]), ("link", dev + ["logcat", "-d", "-t", "30", "ScannerLink:*", "*:S"])):
        r = subprocess.run(c, capture_output=True, text=True, timeout=30)
        print(f"  {what}: {(r.stdout + r.stderr).strip()[-3000:]}".replace(TOKEN, "TOKEN"), flush=True)


TRIALS = {f.__name__: f for f in (main_functions, survey_steps, rename, pictures, measuring, large_map, follow, laps, stopped, link_loss, locked, alerts, rest, other_tabs, refused, scanner_wifi, lost_wifi, vpn, switch_off, two_scanners, copy_files, maintenance, recording_check, sounds, sound_settings, files, map_frames, icon_buttons)}

if __name__ == "__main__":
    ctl, apk, names = sys.argv[1], sys.argv[2], sys.argv[3:] or list(TRIALS)
    print(adb("install", "-r", "-g", apk, timeout=180).strip().splitlines()[-1])
    awake()
    READER = reader()
    failed = False
    for name in names:  # one phone, so one after the other
        port, start, more = two_ports(), time.time(), {}
        if name in ("follow", "stopped", "measuring", "survey_steps", "pictures", "map_frames", "icon_buttons"):
            more = {"LIVE_PORT": port + 1, "REPLAY": os.environ["REPLAY"]}
        if name == "rest":
            more = {"LIVE_PORT": port + 1, "REST_AFTER_S": 12}
        if name == "alerts":
            more = {"DIRTY_WINDOW_S": 20.0}
        if name == "laps":  # make_replay.py ring
            more = {"LIVE_PORT": port + 1, "REPLAY": str(pathlib.Path(os.environ["REPLAY"]).with_name("ring.replay"))}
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
            diagnose(s)
        finally:
            subprocess.run(["docker", "rm", "-f", s.name], capture_output=True)
    sys.exit(failed)
