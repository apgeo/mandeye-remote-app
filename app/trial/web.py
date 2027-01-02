"""The web version in real browsers, against gateway, real controller and simulated lidar.

usage: web.py CTL_DIR [NAME ...]      SHOTS=folder  REPLAY=cave.replay  BROWSER=chromium | webkit | firefox
Needs playwright, pillow and gateway/tests/requirements.txt, and the page built by app/build-web.sh. Trials run side by side.
Chromium opens the page under an invented host name, because browsers treat 127.0.0.1 as safer than the scanner's address.
"""
import concurrent.futures
import io
import json
import os
import pathlib
import re
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request

from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(pathlib.Path(__file__).parents[2] / "simulator"))
from large import LargeMap  # noqa: E402
from trial import TOKEN, Scanner, two_ports  # noqa: E402

SHOTS = pathlib.Path(os.environ.get("SHOTS", "/tmp"))
BROWSER = os.environ.get("BROWSER", "chromium")
HOST = "scanner.test" if BROWSER == "chromium" else "127.0.0.1"
APP = json.loads((pathlib.Path(__file__).parents[1] / "app.json").read_text())["expo"]["version"]
PHONE = {"viewport": {"width": 412, "height": 915}, "device_scale_factor": 2}


class WebScanner(Scanner):
    """A simulated scanner with the live view on the port after the gateway's, at rest."""

    def __init__(self, name, ctl, **env):
        port = two_ports()
        if replay := os.environ.get("REPLAY"):
            env = {"REPLAY": replay, **env}
        super().__init__(f"{BROWSER}-{name}", ctl, **{"DISK_MB": 2500, "GATEWAY_PORT": port, "LIVE_PORT": port + 1, **env})
        self.url = f"http://127.0.0.1:{port}"
        self.page = f"http://{HOST}:{port}/"
        self.live = port + 1

    def rest(self):
        self.state("recording", 45)  # this scanner starts by itself when switched on
        time.sleep(1)
        self.command("stop")
        self.state("idle", 20)
        return self

    def viewers(self):
        """Connections to the live view on which something was sent just now, seen by the scanner. A browser also keeps unused ones."""
        out = subprocess.run(["docker", "exec", self.name, "ss", "-Htni", "state", "established", "sport", "=", ":8081"], capture_output=True, text=True, check=True).stdout
        return sum(int(ms) < 2000 for ms in re.findall(r"lastsnd:(\d+)", out))

    def freeze(self, on=True):
        subprocess.run(["docker", "exec", self.name, "pkill", "-STOP" if on else "-CONT", "-f", "mandeye_gateway --config"], check=True)


    def freeze_live(self, on=True):
        subprocess.run(["docker", "exec", "-u", "0", self.name, "pkill", "-STOP" if on else "-CONT", "-f", "mandeye_gateway[.]live"], check=True)


class Browser:
    """One page, watched for errors and for requests to anywhere but the scanner."""

    def __init__(self, play, scanner, **options):
        args = [f"--host-resolver-rules=MAP {HOST} 127.0.0.1", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
        self.browser = getattr(play, BROWSER).launch(args=args if BROWSER == "chromium" else [])
        self.context = self.browser.new_context(**{**PHONE, **options})
        self.scanner, self.errors, self.asked = scanner, [], []
        self.new()

    def new(self):
        self.page = self.context.new_page()
        self.page.on("console", lambda m: m.type in ("error", "warning") and self.errors.append(m.text))
        self.page.on("pageerror", lambda e: self.errors.append(f"exception: {e}"))
        self.page.on("request", lambda r: self.asked.append(r.url))

    def open(self, fragment=f"#token={TOKEN}"):
        self.page.goto(self.scanner.page + fragment)

    def id(self, name):
        return self.page.get_by_test_id(name)

    def tap(self, name):
        self.id(name).click(timeout=10_000)

    def see(self, text, limit=15, name=None):
        start = time.time()
        (self.id(name) if name else self.page.locator("body")).filter(has_text=text).first.wait_for(timeout=limit * 1000)
        return round(time.time() - start, 1)

    def root(self):
        """Process number of this browser"""
        info = self.browser.new_browser_cdp_session().send("SystemInfo.getProcessInfo")["processInfo"]
        return next(str(p["id"]) for p in info if p["type"] == "browser")

    def shot(self, name):
        self.page.screenshot(path=SHOTS / f"web-{name}.png")

    def clean(self, *expected):
        """No errors but the expected ones, and nothing asked of anyone else"""
        expected += (r"WebGL context was lost",)  # Firefox says so when the page gives the memory back
        errors = [e for e in self.errors if not any(re.search(x, e) for x in expected)]
        assert not errors, errors
        own = (self.scanner.page, f"http://{HOST}:{self.scanner.live}/", "data:")
        assert not [u for u in self.asked if not u.startswith(own)], self.asked
        assert not [u for u in self.asked if TOKEN in u.split("#")[0]], "access code in an address"


GONE = (r"net::ERR_", r"Failed to load resource", r"Access to fetch")


def main_functions(b, s):
    b.open()
    b.see("Safe to switch off", name="safe")
    assert b.page.url == s.page, b.page.url
    assert b.page.evaluate("isSecureContext") is (HOST != "scanner.test")
    assert b.page.title() == "MANDEYE remote", b.page.title()
    b.shot("ready")
    b.id("name").fill("North")
    b.tap("start")
    b.see("Recording", 10, "state")
    b.see("North", 5)
    time.sleep(8)
    b.shot("recording")
    b.tap("stop")
    b.see("Ready", 15, "state")
    b.tap("tab-Surveys")
    b.see("North", 10)
    b.page.get_by_role("button", name="North, details").click()
    b.id("name").fill("Höhle 1")
    b.tap("save")
    b.see("Saved on the scanner", 10)
    b.tap("back")
    b.see("Höhle 1", 10)
    b.shot("surveys")
    assert s.call("GET", "/v1/surveys")["surveys"][0]["name"] == "Höhle 1"
    b.tap("tab-Scanner")
    b.tap("still")
    b.see("Hold still", 8, "state")
    b.see("Do not move", 12, "hint")
    b.see("Ready", 60, "state")
    b.page.reload()  # the connection is remembered
    b.see("Ready", 10, "state")
    b.tap("tab-Settings")
    b.see("Alerts need the Android app", 3, "no-alerts")
    assert not b.id("scan").count() and not b.id("notifications").count()
    b.shot("settings")
    info = s.call("GET", "/v1/info")
    said = b.id("versions").inner_text()
    assert info["features"] and all(x in said for x in (APP, info["gateway_version"], f"{info['controller']['version']} modified, build {info['controller']['hash']}", info["controller"]["hardware"].removesuffix(".h"))), (said, info)
    b.tap("versions-help")
    b.see(f"modified version of mandeye_controller, based on {info['controller']['version']}. It is not made or endorsed by the original project", 3, "versions-about")
    b.id("versions").scroll_into_view_if_needed()
    b.shot("versions")
    b.context.route("https://github.com/**", lambda r: r.fulfill(body="the original project"))
    with b.context.expect_page() as original:
        b.tap("versions-link")
    original.value.wait_for_load_state()
    assert original.value.url == "https://github.com/JanuszBedkowski/mandeye_controller", original.value.url
    original.value.close()
    b.tap("disconnect")
    b.id("address").wait_for()
    assert TOKEN not in b.page.evaluate("JSON.stringify(localStorage)")
    b.clean()
    return f"{len(s.files())} files"


def switch_off(b, s):
    """Asks before, never says that the power may be cut while the scanner still answers, and says it afterwards."""
    b.open()
    b.see("Safe to switch off", 15, "safe")
    b.tap("off")
    b.see("somebody must switch it on by hand", 5)
    b.page.get_by_role("button", name="Leave it on").click()
    b.tap("start")
    b.see("Recording", 10, "state")
    assert not b.id("off").count(), "can be switched off during a recording"
    b.tap("stop")
    b.see("Ready", 15, "state")
    b.tap("off")
    b.tap("off-yes")
    b.see("Do not cut the power yet", 15, "hint")
    b.shot("off-waiting")
    b.see("Switched off", 25, "state")
    b.see("You can cut the power", 2, "hint")
    b.shot("off")
    assert subprocess.run(["docker", "ps", "-q", "-f", f"name={s.name}"], capture_output=True, text=True).stdout == "", "the scanner still runs"


def survey_steps(b, s):
    """Checks, name, marks (also without a link and from the map), picture, summary, details and the notes on the stick."""
    b.open()
    b.see("Safe to switch off", 15, "safe")
    b.see("Lidar: sends points", 10) if b.id("check-lidar").count() else b.tap("checks")
    for check in ("program", "lidar", "motion", "disk", "clock"):
        assert re.search("ready|sends points|arrives|left|right", b.id(f"check-{check}").inner_text()), b.id(f"check-{check}").inner_text()
    b.id("name").fill("Gang 9")
    b.tap("more")
    b.id("project").fill("Höhle")
    b.id("team").fill("Ana, Ben")
    b.tap("tab-Settings")
    b.tap("tab-Scanner")
    assert b.id("name").input_value() == "Gang 9", "what was typed is lost after a look at another tab"
    b.shot("steps-before")
    b.tap("start")
    b.see("Recording", 10, "state")
    time.sleep(8)  # the scanner's map begins with the recording, although nobody looks at it
    b.tap("mark-Junction")
    b.id("mark-text").fill("links eng, 日本")
    b.see("kept", 5, "last-mark")
    assert "without a place" not in b.id("last-mark").inner_text(), b.id("last-mark").inner_text()
    saved = lambda: s.call("GET", "/v1/surveys")["surveys"][0]  # noqa: E731
    s.until("mark with its text on the scanner", lambda _: [m["text"] for m in saved()["marks"]] == ["links eng, 日本"], 8)
    s.freeze()
    b.see("Link lost", 12, "state")
    b.tap("mark-Problem")
    b.see("not yet on the scanner", 5)
    b.see("without a place on the map", 5, "last-mark")
    b.shot("steps-no-link")
    s.freeze(False)
    s.until("the other mark after the link is back", lambda _: len(saved()["marks"]) == 2, 25)
    b.tap("tab-View")
    b.tap("source")
    b.see("Following", 25, "live")
    time.sleep(3)
    white = picture(b)[0]
    away = f"/v1/surveys/{saved()['id']}/marks/of-another-phone"
    s.call("PUT", away, {"kind": "Note", "text": None, "at_s": 5, "phone_time": None, "place": None})
    b.tap("mark")
    b.tap("mark-Station")
    b.see("Station", 5, "said")
    b.see("1 mark is not on this map", 5, "no-place")  # the app hears of it with the answer to its own
    s.call("DELETE", away)
    s.until("places of the marks", lambda _: [(m["kind"], len(m["place"] or [])) for m in saved()["marks"]] == [("Junction", 3), ("Problem", 3), ("Station", 3)], 8)  # the second one was set without a link
    b.tap("take-picture")
    b.see("icture", 8, "said")
    time.sleep(1)
    b.shot("steps-map")
    assert white > 0.02
    b.tap("tab-Scanner")
    b.tap("stop")
    b.see("Gang 9 finished", 15)
    b.see("All files saved, no problems noticed", 25, "summary")
    assert b.id("name").first.input_value() == "Gang 9"
    b.id("note").first.fill("Seil 20 m\nnochmal bei Trockenheit")
    b.shot("steps-summary")
    b.tap("summary-done")
    b.id("summary").wait_for(state="detached", timeout=8000)
    assert b.id("name").input_value() == "Gang 10", b.id("name").input_value()
    b.tap("tab-Surveys")
    b.page.get_by_role("button", name="Gang 9, details").click()
    b.see("links eng, 日本", 5)
    b.id("picture").wait_for(timeout=5000)
    b.shot("steps-details")
    with b.page.expect_download(timeout=8000) as got:
        b.tap("share")
    text = pathlib.Path(got.value.path()).read_text("utf-8")
    assert got.value.suggested_filename == "Gang 9.txt" and all(x in text for x in ("Höhle", "Ana, Ben", "Seil 20 m", "links eng, 日本", "Station")), text
    s.freeze()  # readable without the scanner
    b.tap("tab-Scanner")
    b.see("Link lost", 12, "state")
    b.tap("tab-Surveys")
    b.see("links eng, 日本", 5)
    s.freeze(False)
    survey = saved()
    assert (survey["name"], survey["project"], survey["team"], len(survey["marks"])) == ("Gang 9", "Höhle", "Ana, Ben", 3), survey
    assert len(survey["notes_files"]) == 2, survey["notes_files"]
    for f in survey["notes_files"]:
        inside = subprocess.run(["docker", "exec", s.name, "sh", "-c", f'cat "$(find /data -path "*{f}")"'], capture_output=True, check=True).stdout.decode("utf-8")
        assert "links eng, 日本" in inside and "Station" in inside, (f, inside)
    b.asked = [u for u in b.asked if not u.startswith("blob:")]
    b.clean(*GONE)
    return f"{len(survey['marks'])} marks, notes in {', '.join(survey['notes_files'])}"


def rename(b, s):
    """A new name with the scanner, without it and after a restart, and when somebody else changed it meanwhile."""
    there = lambda: s.call("GET", "/v1/surveys")["surveys"][0]  # noqa: E731

    def away(on=True):
        """The scanner is out of reach, but the page can still be loaded"""
        b.context.route("**/v1/**", lambda r: r.abort()) if on else b.context.unroute("**/v1/**")
        if on:
            b.page.reload()
            b.see("Connecting", 10, "state")
            b.tap("tab-Surveys")

    def give(name):
        b.tap("rename")
        b.id("rename-text").fill("  ")
        assert not b.id("rename-save").is_enabled(), "an empty name can be saved"
        b.id("rename-text").fill(name)
        b.tap("rename-save")
        b.see(name, 5, "title")

    b.open()
    b.see("Safe to switch off", 15, "safe")
    b.tap("start")
    b.see("Recording", 10, "state")
    time.sleep(6)
    b.tap("stop")
    b.see("Ready", 20, "state")
    b.tap("tab-Surveys")
    b.page.get_by_role("button", name="Unnamed survey, details").first.click()  # the other one began with the scanner
    b.id("note").fill("Seil 20 m")  # typed, but not saved yet
    give("Halle 1")
    s.until("name on the scanner", lambda _: there()["name"] == "Halle 1", 8)
    b.id("name-on-scanner").wait_for(state="detached", timeout=5000)
    b.tap("save")
    b.see("Saved on the scanner", 10)
    assert (there()["name"], there()["note"]) == ("Halle 1", "Seil 20 m"), there()
    files = s.files()

    away()
    b.page.get_by_role("button", name="Halle 1, details").click()
    give("Große Halle")
    b.see("On the scanner: Halle 1", 3, "name-on-scanner")
    b.see(there()["segments"][0]["folder"], 3)
    b.see("sent by itself", 3, "rename-waits")
    b.shot("rename-waits")
    away()  # the app is opened again
    b.see("On the scanner: Halle 1", 5)
    b.shot("rename-list")
    b.page.get_by_role("button", name="Große Halle, details").click()
    with b.page.expect_download(timeout=8000) as got:
        b.tap("share")
    assert got.value.suggested_filename.endswith("Halle.txt") and pathlib.Path(got.value.path()).read_text("utf-8").startswith("Große Halle\n"), got.value.suggested_filename
    assert there()["name"] == "Halle 1"
    away(False)
    sent = s.until("the name after the link is back", lambda _: there()["name"] == "Große Halle", 25)
    b.id("name-on-scanner").wait_for(state="detached", timeout=5000)

    for mine in (True, False):
        away()
        b.page.get_by_role("button", name=f"{there()['name']}, details").click()
        give("Meine Halle" if mine else "Noch eine")
        s.call("PUT", f"/v1/surveys/{there()['id']}", {"name": "Ihre Halle"})  # another phone
        away(False)
        b.see("Which one is right?", 25, "rename-asks")
        time.sleep(1)
        assert there()["name"] == "Ihre Halle", "replaced without asking"
        b.shot("rename-asks")
        b.id("note").fill(f"Notiz {mine}")
        b.tap("save")
        b.see("Saved on the scanner, except for the name", 10, "message")
        assert (there()["name"], there()["note"]) == ("Ihre Halle", f"Notiz {mine}"), there()
        b.tap("rename-mine" if mine else "rename-theirs")
        b.id("rename-asks").wait_for(state="detached", timeout=5000)
        kept = "Meine Halle" if mine else "Ihre Halle"
        b.see(kept, 5, "title")
        s.until("the chosen name", lambda _: there()["name"] == kept, 10)
    assert s.files() == files, "files were renamed"
    b.asked = [u for u in b.asked if not u.startswith("blob:")]
    b.clean(*GONE)
    return f"sent {sent} s after the link was back"


def pictures(b, s):
    """A picture of a mark: kept at once, on the stick after the recording, on the page beside the notes, and removed again."""
    photo = io.BytesIO()
    Image.effect_noise((4000, 3000), 60).convert("RGB").save(photo, "JPEG")

    def add():
        with b.page.expect_file_chooser() as chooser:
            b.tap("picture-add")
        chooser.value.set_files({"name": "photo.jpg", "mimeType": "image/jpeg", "buffer": photo.getvalue()})

    marks = lambda: s.call("GET", "/v1/surveys")["surveys"][0]["marks"]  # noqa: E731
    b.open()
    b.see("Safe to switch off", 15, "safe")
    b.id("name").fill("Bilder")
    b.tap("start")
    b.see("Recording", 10, "state")
    b.tap("mark-Junction")
    assert not b.id("voice-add").count(), "a browser cannot record without https"
    add()
    b.id("media-picture").locator("img").wait_for(timeout=15_000)
    b.see("1 only on this phone, sent when nothing is being recorded", 5, "media-unsent")
    b.shot("pictures-recording")
    time.sleep(8)
    assert marks()[0]["media"] == [], marks()
    b.tap("stop")
    sent = s.until("picture on the scanner", lambda _: len(marks()[0]["media"]) == 1, 40)
    b.see("Pictures, voice notes", 15)
    b.shot("pictures-summary")
    path = marks()[0]["media"][0]["path"]
    copy = s.notes(SHOTS)
    page, = copy.rglob("*.html")
    stored = Image.open(next(copy.rglob("*.jpg")))
    stored.load()
    assert stored.size == (2560, 1920), stored.size
    seen = b.context.new_page()
    seen.goto(page.as_uri())
    seen.locator("img").first.wait_for()
    assert seen.evaluate("[...document.images].map(i => i.naturalWidth)") == [2560]
    seen.screenshot(path=SHOTS / "web-pictures-stick.png")
    seen.close()
    b.page.reload()  # pictures are remembered
    b.see("Ready", 15, "state")
    b.tap("tab-Surveys")
    b.page.get_by_role("button", name="Bilder, details").click()
    b.id("media-picture").locator("img").wait_for(timeout=15_000)
    b.tap("mark-line")
    add()
    s.until("second picture", lambda _: len(marks()[0]["media"]) == 2, 30)
    b.shot("pictures-details")
    b.id("media-picture").first.click()
    b.tap("media-remove")
    b.see("Really remove?", 3)
    b.tap("media-remove")
    s.until("one picture removed", lambda _: [m["path"] for m in marks()[0]["media"]] != [path] and len(marks()[0]["media"]) == 1, 40)
    b.tap("mark-remove")
    b.see("Its pictures and voice notes are removed too", 3)
    b.tap("mark-remove")
    s.until("mark removed", lambda _: marks() == [], 20)
    left = subprocess.run(["docker", "exec", s.name, "find", "/data", "-name", "*.jpg*"], capture_output=True, text=True).stdout
    assert left == "", left
    b.clean()
    return f"on the scanner {sent} s after the end"


def link_loss(b, s):
    """The gateway freezes, then it is killed: both are shown as lost, and the recording has no gap."""
    b.open()
    b.see("Ready", 15, "state")
    b.tap("start")
    b.see("Recording", 10, "state")
    s.freeze()
    frozen = b.see("Link lost", 12, "state")
    b.see("The recording continues on the scanner.", 2, "hint")
    assert not b.id("stop").is_enabled()
    b.shot("link-lost")
    s.freeze(False)
    b.see("Recording", 10, "state")
    subprocess.run(["docker", "exec", s.name, "pkill", "-KILL", "-f", "mandeye_gateway --config"], check=True)
    ended = b.see("Link lost", 5, "state")
    b.see("Recording", 15, "state")
    b.page.close()  # the page is closed and opened again
    b.new()
    b.open("")
    b.see("Recording", 10, "state")
    b.tap("stop")
    b.see("Ready", 20, "state")
    n = [int(f[-8:-4]) for f in s.files() if "continous" in f]
    b.clean(*GONE)
    return f"shown {frozen} s after freezing, {ended} s after a crash; {len(n)} files"


def refused(b, s):
    b.open("#token=wrong")
    b.see("Access refused", 10, "state")
    b.see("enter the code in Settings", 2, "hint")
    b.tap("tab-Settings")
    b.id("address").fill("nonsense here")
    b.id("code").fill("x")
    b.tap("connect")
    b.see("Please enter the address", 3, "message")
    b.id("address").fill(s.page.removeprefix("http://").rstrip("/"))
    b.id("code").fill(TOKEN)
    b.tap("connect")
    b.see("Ready", 10, "state")
    b.page.evaluate("location.hash = 'token=wrong'")  # another link is opened in the same tab
    b.see("Access refused", 10, "state")
    assert b.page.url == s.page, b.page.url
    b.tap("tab-Settings")
    b.id("code").fill(f"mandeye://connect?url={s.page.rstrip('/')}&token={TOKEN}&ssid=x&password=y")
    b.id("code").press("Enter")
    b.see("Ready", 10, "state")
    b.clean("401")


def other_scanner(b, s):
    """Another address opens the page of that scanner; 127.0.0.1 stands for the other one here."""
    b.open("")
    b.tap("tab-Settings")
    other = s.page.replace("scanner.test", "127.0.0.1")
    b.id("address").fill(other.removeprefix("http://"))
    b.id("code").fill(TOKEN)
    b.tap("connect")
    b.see("Ready", 10, "state")
    assert b.page.url == other, b.page.url
    b.asked = []
    b.clean()


def demo(b, s):
    b.open("")
    b.see(APP, 5, "versions")
    b.see("shown while one is connected", 2, "versions")
    b.tap("demo")
    b.see("DEMO")
    b.see("Ready", 3, "state")
    b.tap("start")
    b.see("Recording", 3, "state")
    b.tap("tab-View")
    b.see("needs a real scanner", 3)
    b.tap("tab-Scanner")
    b.tap("stop")
    b.see("Ready", 5, "state")
    b.tap("tab-Surveys")
    b.page.get_by_role("button", name="Unnamed survey, details").click()
    b.tap("rename")
    b.id("rename-text").fill("Probe")
    b.tap("rename-save")
    b.see("Probe", 5, "title")
    b.id("name-on-scanner").wait_for(state="detached", timeout=5000)
    b.tap("tab-Settings")
    b.see("made up by this app", 3, "versions")
    b.tap("statistics")
    b.see("1041 of 1041 packets/s", 5)
    b.tap("back")
    b.tap("logs")
    b.tap("log-read")
    b.see("Found: DEMO", 5)
    b.tap("back")
    b.tap("telemetry-always")
    b.see("On the stick: 2 files", 5)
    b.tap("tab-Surveys")
    b.tap("check-recording")
    b.see("Good: complete", 8, "check-verdict")
    b.shot("demo-check")
    assert not [u for u in b.asked if "/v1/" in u], b.asked
    b.clean()


def maintenance(b, s):
    b.open()
    b.see("Safe to switch off", name="safe")
    wait = lambda seconds: b.page.wait_for_timeout(seconds * 1000)  # time.sleep would hold back what the browser reports  # noqa: E731
    questions = lambda: sum(u.endswith("/v1/statistics") for u in b.asked)  # noqa: E731

    def still(seconds=5):
        wait(0.5)  # one may just be on its way
        before = questions()
        wait(seconds)
        return questions() == before

    assert questions() == 0
    s.fault("extras")
    b.tap("tab-Settings")
    b.tap("statistics")
    first = b.see("of 1041 packets/s", 8)
    b.see("Free memory", 1)
    b.see("no camera found · 125 restarts", 5)
    b.page.get_by_text("Extra services that fail").scroll_into_view_if_needed()
    b.shot("statistics-extras")
    before = questions()
    wait(6)
    assert 2 <= questions() - before <= 4, questions() - before
    b.shot("statistics")
    b.id("statistics-off").scroll_into_view_if_needed()
    b.shot("statistics-2")
    # another page in front, or the phone locked
    seen = "v => { Object.defineProperty(document, 'visibilityState', { value: v, configurable: true }); Object.defineProperty(document, 'hidden', { value: v === 'hidden', configurable: true }); document.dispatchEvent(new Event('visibilitychange')); }"
    b.page.evaluate(seen, "hidden")
    assert still(), "asked although nobody can see it"
    b.page.evaluate(seen, "visible")
    before = questions()
    wait(3)
    assert questions() > before, "does not go on"
    b.tap("statistics-off")
    b.see("switched off on this scanner, for every phone", 5)
    assert still(3) and s.call("GET", "/v1/switches") == {"statistics": "off", "logs": "on"}
    b.shot("statistics-off")
    b.tap("statistics-on")
    b.see("of 1041 packets/s", 8)
    s.call("PUT", "/v1/switches", {"statistics": False})  # by another phone
    b.see("switched off on this scanner, for every phone", 8)
    b.tap("statistics-on")
    b.see("of 1041 packets/s", 8)
    b.tap("back")
    assert still(), "asked although the screen is closed"

    b.tap("logs")
    b.see("1 before: ", 5)
    b.tap("log-read")
    b.see("Found: SIM0001", 8, "log-text")
    b.see("Recording ended", 1, "log-text")
    b.shot("lidar-events")
    b.tap("log-recorder")
    b.tap("log-read")
    b.see("State transtion from", 8, "log-text")
    b.shot("log")
    b.tap("start-1")
    b.tap("log-read")
    b.see("Invalid line: (removed)", 8, "log-text")
    with b.page.expect_download() as d:
        b.tap("log-save")
    text = pathlib.Path(d.value.path()).read_text()
    assert "Adding lidar SIM0001" in text and "4807" not in text and d.value.suggested_filename.endswith(".txt"), text
    slow = lambda route: (b.page.wait_for_timeout(1500), route.continue_())  # noqa: E731
    b.page.route("**/v1/logs?*", slow)
    b.tap("log-read")
    b.tap("log-wifi")  # something else is chosen before the answer comes
    b.see("Invalid line: (removed)", 8, "log-text")
    with b.page.expect_download() as d:
        b.tap("log-save")
    assert "log recorder" in d.value.suggested_filename, d.value.suggested_filename
    b.page.unroute("**/v1/logs?*", slow)
    b.tap("log-kernel")
    b.tap("log-warnings")
    b.tap("log-read")
    b.see("Undervoltage detected!", 8, "log-text")
    start = time.time()
    with b.page.expect_download(timeout=60_000) as d:
        b.tap("log-everything")
    took = time.time() - start
    b.see("Saved: ", 5, "logs-message")
    text = pathlib.Path(d.value.path()).read_text()
    for part in ("Report about the scanner", "Points: 10", '"state": "', "status0", "Lidar events, the start before", "Log: Recorder, this start", "Found: SIM0001", "listening on"):
        assert part in text, (part, text[:3000])
    assert TOKEN not in text and "Not available" not in text, [x for x in text.splitlines() if TOKEN in x or "Not available" in x]
    s.record(3)
    b.tap("log-recorder")
    b.tap("log-read")
    b.see("only the newest lines", 8)
    assert len(s.call("GET", "/v1/logs/starts")["starts"]) == 3  # known already
    s.command("stop")
    for fault, words in (("refused", "may not read the scanner's log"), ("hang", "did not come in time")):
        subprocess.run(["docker", "exec", s.name, "sh", "-c", f"echo {fault} > /tmp/fault-journal"], check=True)
        b.tap("log-read")
        b.see(words, 20, "logs-message")
    left = subprocess.run(["docker", "exec", s.name, "pgrep", "-fc", "journalctl --no-pager"], capture_output=True, text=True).stdout.strip()
    assert left == "0", f"{left} still run"
    subprocess.run(["docker", "exec", s.name, "rm", "/tmp/fault-journal"], check=True)
    b.tap("logs-off")
    b.see("Logs are switched off", 5)
    b.shot("logs-off")
    b.tap("logs-on")
    b.id("log-read").wait_for(timeout=5000)
    b.tap("back")
    b.tap("statistics")
    b.see("of 1041 packets/s", 8)
    b.page.route("**/v1/statistics", lambda route: route.fulfill(status=503, json={"error": "busy", "message": "Too busy."}))
    b.see("Too busy. These are the last values.", 8, "statistics-hint")
    b.page.unroute("**/v1/statistics")
    s.freeze()
    b.see("No connection to the scanner", 20, "statistics-hint")
    before = questions()
    wait(4)
    assert questions() == before, "asked without a connection"
    s.freeze(False)
    b.see("of 1041 packets/s", 20)
    b.clean(*GONE)

    old = lambda route: route.fulfill(json={k: v for k, v in s.call("GET", "/v1/info").items() if k != "can"})  # noqa: E731
    b.page.route("**/v1/info", old)
    b.page.reload()
    b.tap("tab-Settings")
    b.see("too old for this", 10, "tools-hint")
    assert b.id("statistics").is_disabled() and b.id("logs").is_disabled()
    b.shot("tools-old")
    return f"first values after {first} s, everything saved in {took:.1f} s, {len(text) // 1000} kB"


def recording_check(b, s):
    """The check of a recording, asked for and by itself, and telemetry for one recording."""
    telemetry = lambda: subprocess.run(["docker", "exec", s.name, "sh", "-c", "cat /data/notes/*_telemetry.csv 2>/dev/null"], capture_output=True, text=True).stdout.splitlines()  # noqa: E731
    b.open()
    b.see("Safe to switch off", name="safe")
    s.record(21)
    try:
        s.call("GET", f"/v1/surveys/{s.call('GET', '/v1/surveys')['surveys'][0]['id']}/check")
        raise AssertionError("checked while recording")
    except urllib.error.HTTPError as e:
        assert e.code == 409, e.code
    b.see("Recording", 10, "state")
    s.command("stop")
    b.tap("check-recording")
    b.see("Good: complete, and the lidar sent everything.", 20, "check-verdict")
    b.id("check-verdict").scroll_into_view_if_needed()
    b.shot("check-good")
    assert not telemetry(), "telemetry although it is off"
    subprocess.run(["docker", "exec", s.name, "sh", "-c", "f=$(ls /data/continousScanning_*/lidar*.laz | tail -2 | head -1); : > $f"], check=True)  # the result was kept, so only a new look finds this
    b.tap("check-again")
    b.see("1 file without points", 20)
    b.see("repeating", 1, "check-verdict")
    b.tap("summary-done")

    b.tap("tab-Settings")
    b.tap("set-check")
    b.tap("telemetry-next")
    b.see("With the next recording only", 5)
    b.id("telemetry-next").scroll_into_view_if_needed()
    b.shot("telemetry")
    b.tap("tab-Scanner")
    s.command("start")
    b.see("Recording", 10, "state")
    b.page.wait_for_timeout(8000)
    s.fault("silent")
    b.page.wait_for_timeout(3000)
    s.fault("silent", "off")
    b.page.wait_for_timeout(9000)
    s.command("stop")
    b.see("repeating", 30, "check-verdict")
    b.see("Points missing: ", 1)
    b.id("check-verdict").scroll_into_view_if_needed()
    b.shot("check-bad")
    b.tap("summary-details")
    b.tap("check-recording") if b.id("check-recording").count() else None
    b.see("repeating", 20, "check-verdict")
    b.see("_telemetry.csv", 5)
    b.shot("check-details")
    lines = telemetry()
    names = lines[0].split(",")
    silent = max(float(x.split(",")[names.index("lidar1_silent_s")] or 0) for x in lines[1:])
    assert 18 <= len(lines) <= 30 and 1 <= silent <= 5, (len(lines), silent, lines[:3])
    assert s.call("GET", "/v1/telemetry")["mode"] == "off"
    b.clean()

    old = lambda route: route.fulfill(json={k: v for k, v in s.call("GET", "/v1/info").items() if k != "can"})  # noqa: E731
    b.page.route("**/v1/info", old)
    b.page.reload()
    b.tap("tab-Settings")
    b.see("too old for this", 10, "tools-hint")
    assert not b.id("telemetry-off").count()
    b.tap("tab-Surveys")
    b.page.get_by_role("button", name="Unnamed survey, details").first.click()
    b.id("rename").wait_for(timeout=5000)
    assert not b.id("check-recording").count()
    return f"{len(lines) - 1} lines of telemetry, silent for up to {silent} s"


def map_method(b, s):
    """The method on the scanner: explained, chosen, asked about during a recording; the map begins again by itself."""
    kept = lambda: s.call("GET", "/v1/map-method")["method"]  # noqa: E731
    b.open()
    b.see("Safe to switch off", name="safe")
    b.tap("tab-Settings")
    b.see("Method on the scanner", 10)
    assert kept() == "hdmapping"
    b.tap("map-about")
    b.see("What this is about", 3, "map-about-text")
    assert "this phone" not in b.id("map-about-text").inner_text(), "speaks of what a browser cannot do"
    b.id("map-about").scroll_into_view_if_needed()
    b.shot("map-about")
    b.tap("map-about")
    assert not b.id("map-about-text").count()

    stream = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{s.live}/v1/map?large=1", headers={"X-Mandeye-Token": TOKEN}), timeout=20)

    def until(kind, limit=15):
        """The next message of this kind that says something: a map with a number, a place that is followed"""
        end = time.time() + limit
        while time.time() < end:
            name, size = struct.unpack("<4sI", stream.read(8))
            body = stream.read(size)
            if name == kind and (kind != b"MPP1" or body[8] in (1, 2)):
                return body
        raise AssertionError(f"no {kind} in {limit} s")

    first = until(b"MPX2")[:4]
    until(b"MPP1")
    b.tap("map-method-rko")
    assert until(b"MPX2")[:4] != first and kept() == "rko"
    until(b"MPP1")
    assert "mandeye_gateway.track" in subprocess.run(["docker", "exec", s.name, "ps", "-eo", "args"], capture_output=True, text=True).stdout

    s.command("start")
    b.tap("tab-Scanner")
    b.see("Recording", 10, "state")
    b.tap("tab-Settings")
    b.tap("map-method-hdmapping")
    b.see("It goes on unchanged", 3)
    b.id("map-method-change").scroll_into_view_if_needed()
    b.shot("map-method-asks")
    b.tap("map-method-keep")
    assert kept() == "rko"
    b.tap("map-method-hdmapping")
    b.tap("map-method-change")
    until(b"MPX2")
    until(b"MPP1")
    assert kept() == "hdmapping"
    assert "mandeye-odometry follow" in subprocess.run(["docker", "exec", s.name, "ps", "-eo", "args"], capture_output=True, text=True).stdout
    b.tap("tab-Scanner")
    b.see("Recording", 3, "state")
    s.command("stop")
    b.see("Ready", 20, "state")
    b.clean()
    b.page.route("**/v1/info", lambda route: route.fulfill(json={**s.call("GET", "/v1/info"), "can": ["statistics"]}))
    b.page.reload()
    b.tap("tab-Settings")
    b.see("It always uses RKO-LIO", 10, "map-method-hint")


def buzzer(b, s):
    """The beeps of the scanner: changed during a recording, which goes on; other settings on the stick stay."""
    kept = lambda: s.call("GET", "/v1/buzzer")  # noqa: E731
    inside = lambda *a: subprocess.run(["docker", "exec", s.name, *a], capture_output=True, text=True, check=True).stdout  # noqa: E731
    inside("sh", "-c", 'echo \'{"lidar_rest_after_s": 0, "buzzer": {"own": 1}}\' > /data/mandeye_config.json')
    b.open()
    b.see("Safe to switch off", name="safe")
    s.command("start")
    b.see("Recording", 10, "state")
    b.tap("tab-Settings")
    b.see("Beeps of the scanner", 10)
    b.see("also when something goes wrong", 5, "buzzer-note")  # MANDEYE_DISABLE_BUZZER in the simulator
    b.tap("buzzer-on")
    b.tap("buzzer-volume-25")
    b.tap("buzzer-every-60")
    b.see("as little as once in 1 min", 5, "buzzer-note")
    assert kept() == {"enabled": True, "volume": 25, "interval_s": 60}, kept()
    b.id("buzzer-note").scroll_into_view_if_needed()
    b.shot("buzzer")
    b.tap("buzzer-off")
    b.see("also when something goes wrong", 5, "buzzer-note")
    assert not b.id("buzzer-volume-25").count() and kept()["enabled"] is False
    b.tap("buzzer-on")
    b.id("buzzer-volume-25").wait_for(timeout=5000)
    assert json.loads(inside("cat", "/data/mandeye_config.json")) == {"lidar_rest_after_s": 0, "buzzer": {"own": 1, "volume": 25, "interval_s": 60, "enabled": True}}
    b.tap("tab-Scanner")
    b.see("Recording", 3, "state")
    s.command("stop")
    b.see("Ready", 20, "state")
    b.clean()
    inside("sh", "-c", "echo '{broken' > /data/mandeye_config.json")
    b.tap("tab-Settings")
    b.tap("buzzer-volume-50")
    b.see("has a mistake", 5, "buzzer-message")
    assert kept()["volume"] == 25 and inside("cat", "/data/mandeye_config.json") == "{broken\n"


def files(b, s):
    """Folders, texts and a picture of the stick; nothing opens during a recording."""
    put = "mkdir -p '/data/notes/Höhle 1/media' /data/many && printf 'Höhle 1\\n' > '/data/notes/Höhle 1.txt' && cd /data/many && touch $(seq -f 'x%04.0f.csv' 1 450)"
    subprocess.run(["docker", "exec", "-u", "0", s.name, "sh", "-c", put], check=True)
    made = io.BytesIO()
    Image.new("RGB", (300, 400), (200, 30, 30)).save(made, "JPEG")
    subprocess.run(["docker", "exec", "-i", "-u", "0", s.name, "sh", "-c", "cat > '/data/notes/Höhle 1/media/a.jpg'"], input=made.getvalue(), check=True)
    b.open()
    b.see("Ready", 15, "state")
    b.tap("tab-Surveys")
    b.tap("files")
    b.see("USB stick", 5, "files-path")
    b.tap("file-notes")
    b.see("USB stick / notes", 5, "files-path")
    b.shot("files")
    b.tap("file-Höhle 1.txt")
    b.see("Höhle 1", 5, "file-text")
    b.shot("file-text")
    b.tap("back")
    b.tap("file-Höhle 1")
    b.tap("file-media")
    b.tap("file-a.jpg")
    b.id("file-picture").wait_for(timeout=5000)
    b.page.wait_for_function("[...document.images].some((i) => i.src.startsWith('data:image/jpeg') && i.naturalWidth === 300)", timeout=5000)
    b.shot("file-picture")
    for _ in range(4):
        b.tap("back")
    b.tap("file-many")
    b.see("200 of 450", 5, "files-more")
    b.tap("files-more")
    b.see("400 of 450", 5, "files-more")
    b.tap("files-more")
    b.id("file-x0450.csv").wait_for(timeout=5000)
    assert not b.id("files-more").count()
    b.tap("back")
    folder = b.page.locator("[data-testid^='file-continousScanning_']").first
    folder.click()
    laz = b.page.locator("[data-testid$='.laz']").first
    laz.wait_for(timeout=5000)
    laz.click(force=True)  # a recording is only listed
    time.sleep(0.5)
    assert not b.id("file-about").count()
    s.command("start")
    s.state("recording", 20)
    b.page.locator("[data-testid$='.csv'], [data-testid$='.json']").first.click()
    b.see("only while nothing is being recorded", 5, "files-message")
    s.command("stop")
    s.state("idle", 20)
    b.tap("back")
    b.tap("back")
    b.id("files").wait_for(timeout=5000)
    b.clean(r"409")


def map_frames(b, s):
    """The map without buttons and on the full screen. What is serious is still seen."""
    b.page.set_viewport_size({"width": 360, "height": 740})
    b.open()
    b.see("Ready", 15, "state")
    b.tap("start")
    b.see("Recording", 15, "state")
    b.tap("tab-View")
    b.tap("source")
    b.see("Following", 30, "live")
    high = lambda: b.page.locator("canvas").bounding_box()["height"]  # noqa: E731
    node = b.page.locator("canvas").element_handle()
    gone = lambda *names: [n for n in names if b.id(n).count()] == []  # noqa: E731
    usual = high()
    b.shot("frame-all")
    b.tap("buttons-off")
    b.id("source").wait_for(state="detached", timeout=3000)
    bare = high()
    assert gone("from", "new", "mark", "measure", "take-picture", "drawn") and b.id("tab-View").is_visible()
    b.shot("frame-bare")
    b.tap("full")
    b.id("tab-View").wait_for(state="detached", timeout=3000)
    time.sleep(0.5)
    full = high()
    assert usual < bare < full and full > 735, (usual, bare, full)
    assert gone("live", "buttons-off", "follow") and b.page.evaluate("!!document.fullscreenElement")
    b.shot("frame-full")
    s.fault("silent")
    b.see("Lidar silent", 15, "critical")
    b.shot("frame-full-critical")
    s.fault("silent", "off")
    b.id("critical").wait_for(state="detached", timeout=20_000)
    s.freeze()
    b.see("Link lost", 15, "live")
    s.freeze(False)
    b.id("live").wait_for(state="detached", timeout=30_000)
    b.tap("full")  # back to where it was
    b.id("tab-View").wait_for(timeout=3000)
    assert gone("source") and not b.page.evaluate("!!document.fullscreenElement")
    b.tap("full")
    b.id("tab-View").wait_for(state="detached", timeout=3000)
    time.sleep(0.5)
    b.page.evaluate("document.exitFullscreen()")  # as with Esc
    b.id("tab-View").wait_for(timeout=3000)
    b.id("source").wait_for(timeout=3000)
    assert abs(high() - usual) < 40 and b.page.evaluate("(x) => x.isConnected", node), (usual, high())  # the same view all the time
    b.tap("measure")
    assert gone("full", "buttons-off")  # the distances need their panel
    b.tap("measure-end")
    b.tap("full")
    s.fault("silent")
    b.tap("critical")
    b.see("Lidar silent", 15)
    b.id("tab-View").wait_for(timeout=3000)
    b.tap("tab-View")
    b.id("source").wait_for(timeout=3000)
    b.clean(*GONE)
    return f"map {usual:.0f}, {bare:.0f} and {full:.0f} of 740 pixels high"


def icon_buttons(b, s):
    """Icons instead of words: smaller, told when held, and a long hold does nothing except on Stop."""
    b.page.set_viewport_size({"width": 360, "height": 740})
    b.open()
    b.see("Ready", 15, "state")
    high = lambda: b.page.locator("canvas").bounding_box()["height"]  # noqa: E731

    def hold(name, seconds):
        box = b.id(name).bounding_box()
        b.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        b.page.mouse.down()
        time.sleep(seconds)
        said = b.id("tip").inner_text() if b.id("tip").count() else None
        if said:
            tip = b.id("tip").bounding_box()
            assert tip["x"] >= 0 and tip["y"] >= 0 and tip["x"] + tip["width"] <= 360, tip
            assert tip["y"] + tip["height"] <= box["y"] or tip["y"] >= box["y"] + box["height"], (tip, box)
        b.shot(f"icon-hold-{name}")
        b.page.mouse.up()
        return said

    def at_map():
        b.tap("tab-View")
        b.tap("source")
        b.see("Following", 30, "live")

    b.tap("start")
    b.see("Recording", 15, "state")
    at_map()
    words = high()
    assert not hold("from", 0.4)  # with words there is nothing to tell
    b.tap("tab-Settings")
    b.tap("set-icons")
    b.see("on", 3, "set-icons")
    b.shot("icon-settings")
    at_map()
    icons = high()
    assert icons > words + 60, (words, icons)
    names = ("source", "from", "new", "mark", "measure", "take-picture")
    boxes = no_overlap(b, *names, "tab-View", "tab-Settings")
    assert all(r["width"] >= 48 and r["height"] >= 48 for r in boxes.values()), boxes
    assert len({r["y"] for n, r in boxes.items() if n in names}) == 1, boxes  # one row
    assert b.id("from").get_attribute("aria-label") == "From above" and not b.id("from").inner_text()
    assert hold("from", 1) == "From above" and b.id("from").get_attribute("aria-label") == "From above"  # only looked at
    b.id("tip").wait_for(state="detached", timeout=3000)
    b.tap("from")
    assert b.id("from").get_attribute("aria-label") == "From behind"
    assert hold("source", 1) == "Show now" and hold("full", 1) == "Map on the full screen" and hold("tab-Settings", 1) == "Settings"
    assert b.id("source").count(), "a tab was opened by looking at it"
    b.tap("measure")
    b.shot("icon-measure")
    b.tap("measure-end")
    b.tap("tab-Scanner")
    b.shot("icon-recording")
    assert hold("stop", 1) == "Stop"  # and it stops
    b.see("Ready", 15, "state")
    b.shot("icon-ready")
    b.tap("tab-Surveys")
    b.shot("icon-surveys")
    b.page.locator("[data-testid^='survey-']").first.click()
    b.id("rename").wait_for(timeout=5000)
    b.shot("icon-details")
    b.page.reload()
    b.see("Ready", 15, "state")
    assert b.id("start").get_attribute("aria-label") == "Start" and not b.id("start").inner_text()  # kept
    b.tap("tab-Settings")
    b.tap("set-icons")
    b.tap("tab-Scanner")
    b.see("Start", 3, "start")
    b.clean()
    return f"map {words:.0f} pixels high with words, {icons:.0f} with icons"


def picture(b):
    """Share of the view that is drawn on, and the number of white pixels (the way)"""
    image = Image.open(io.BytesIO(b.page.locator("canvas").screenshot())).convert("RGB")
    colors = image.getcolors(1 << 24)
    drawn = sum(n for n, c in colors if max(abs(a - b) for a, b in zip(c, (16, 20, 24))) > 6)
    return drawn / (image.width * image.height), sum(n for n, c in colors if min(c) > 250), image.tobytes()


def scanner_sign(b):
    """The orange arrowhead: number of pixels, and its box from the middle of the view in CSS pixels: left, top, right, bottom"""
    image = Image.open(io.BytesIO(b.page.locator("canvas").screenshot())).convert("RGB")
    red, green, blue = image.split()
    mask = ImageChops.multiply(ImageChops.multiply(red.point(lambda v: 255 * (v > 250)), green.point(lambda v: 255 * (117 < v < 128))), blue.point(lambda v: 255 * (v < 6)))
    box = mask.getbbox()
    assert box, "no arrowhead"
    f = b.page.evaluate("devicePixelRatio")
    return mask.histogram()[255], [round(v / f - size / f / 2) for v, size in zip(box, image.size * 2)]


def differ(a, b):
    """Share of the bytes that are clearly different"""
    return sum(abs(x - y) > 24 for x, y in zip(a[::7], b[::7])) / (len(a) / 7)


def at_rest(b):
    """The picture once nothing changes any more"""
    time.sleep(0.4)  # the last picture is repeated after a quarter of a second
    old = picture(b)
    for _ in range(20):
        time.sleep(0.4)
        new = picture(b)
        if new[2] == old[2]:
            return new
        old = new
    raise AssertionError("the picture never comes to rest")


GL = "document.querySelector('canvas').getContext('webgl2')"


def fingers(b, start, end):
    """Two fingers move apart or together"""
    box, cdp = b.page.locator("canvas").bounding_box(), b.context.new_cdp_session(b.page)
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    points = lambda d: [{"x": x - d, "y": y, "id": 1}, {"x": x + d, "y": y, "id": 2}]  # noqa: E731
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": points(start)})
    for i in range(1, 9):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": points(start + (end - start) * i / 8)})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


def live_view(b, s):
    b.open()
    b.see("Ready", 15, "state")
    assert s.viewers() == 0
    b.tap("tab-View")
    b.see("pictures per second", 10, "live")
    time.sleep(2)
    first = picture(b)
    assert first[0] > 0.05, first[0]
    sign, (left, top, right, bottom) = scanner_sign(b)
    assert sign > 800 and top < -12 and 2 < bottom < 20 and abs(left + right) <= 3, (sign, left, top, right, bottom)  # in the middle, points away from the viewer
    assert s.viewers() == 1, s.viewers()
    b.shot("live-behind")
    b.tap("from")
    time.sleep(1)
    assert picture(b)[0] > 0.02
    assert scanner_sign(b)[1][1] < -18, scanner_sign(b)
    b.shot("live-above")
    rate = int(re.search(r"Live, (\d+)", b.id("live").inner_text())[1])
    assert b.page.evaluate(f"{GL}.getError()") == 0
    b.tap("tab-Scanner")
    s.until("view closed", lambda _: s.viewers() == 0, 5)
    b.tap("tab-View")
    b.see("pictures per second", 10, "live")
    s.fault("no_points")
    silent = b.see("The lidar sends no points", 10, "live")
    b.see("Lidar silent", 10, "critical")  # the alert is also seen here, and leads to the details
    b.tap("critical")
    b.see("Check the lidar cable", 5)
    s.fault("no_points", "off")
    b.tap("tab-View")
    b.see("pictures per second", 15, "live")
    b.clean()
    return f"{rate} pictures per second, drawn in software; silence shown after {silent} s"


def map_view(b, s):
    """Map and way, moving the view, a lost graphics memory, a hidden page, a new map."""

    def walked():
        b.see(re.compile(r"\d+ m walked"), 20, "live")  # on a busy computer the way can be lost for a moment
        return int((re.search(r"(\d+) m walked", b.id("live").inner_text()) or [0, -1])[1])

    b.open()
    b.see("Ready", 15, "state")
    b.tap("tab-View")
    b.tap("source")
    b.see("Following", 20, "live")
    s.until("some way", lambda _: walked() >= 8, 40)
    b.shot("map-behind")
    b.tap("from")
    time.sleep(0.5)
    b.shot("map-above")
    b.tap("from")
    # nothing new for a moment, so that pictures can be compared
    s.freeze_live()
    before = at_rest(b)
    assert before[0] > 0.1 and before[1] > 100, before[:2]
    near = scanner_sign(b)
    box = b.page.locator("canvas").bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    moves = {}
    b.page.mouse.move(x, y)
    b.page.mouse.down()
    b.page.mouse.move(x + 60, y, steps=5)
    b.page.mouse.up()
    moves["turned"] = differ(before[2], picture(b)[2])
    b.page.mouse.move(x, y)
    b.page.mouse.down()
    b.page.mouse.move(x - 60, y, steps=5)
    b.page.mouse.up()
    assert (d := differ(before[2], at_rest(b)[2])) < 0.005, f"turned back, {d:.1%} of the picture is different"
    b.page.mouse.wheel(0, 500)
    time.sleep(0.3)
    moves["wheel"] = differ(before[2], picture(b)[2])
    far = scanner_sign(b)
    assert abs(far[0] / near[0] - 1) < 0.1 and max(abs(x - y) for x, y in zip(far[1], near[1])) <= 1, f"the arrowhead is not the same from far away: {near} {far}"
    b.shot("map-far")
    b.page.mouse.wheel(0, -500)
    assert (d := differ(before[2], at_rest(b)[2])) < 0.005, f"zoomed back, {d:.1%} of the picture is different"
    if BROWSER == "chromium":
        fingers(b, 40, 120)
        moves["fingers"] = differ(before[2], picture(b)[2])
        fingers(b, 120, 40)
    assert min(moves.values()) > 0.05, moves
    # the browser takes the graphics memory away and gives it back
    now = at_rest(b)
    b.page.evaluate(f"window.taken = {GL}.getExtension('WEBGL_lose_context'); taken.loseContext()")
    time.sleep(0.5)
    b.page.evaluate("taken.restoreContext()")
    time.sleep(0.7)
    after = at_rest(b)
    assert differ(now[2], after[2]) < 0.005 and after[0] > 0.1, "the picture is not the same after the loss"
    assert scanner_sign(b) == near, "the arrowhead is not the same after the loss"
    assert b.page.evaluate(f"{GL}.getError()") == 0
    s.freeze_live(False)
    b.see("Following", 20, "live")
    # hidden and seen again: the way goes on meanwhile
    way = walked()
    hide = "Object.defineProperty(document, 'visibilityState', {value: '%s', configurable: true}); document.dispatchEvent(new Event('visibilitychange'))"
    b.page.evaluate(hide % "hidden")
    s.until("no viewer while hidden", lambda _: s.viewers() == 0, 6)
    time.sleep(4)
    b.page.evaluate(hide % "visible")
    b.see("Following", 10, "live")
    s.until("the way went on while hidden", lambda _: walked() >= way + 1, 5)  # the old text stands until the first message
    b.tap("new")
    b.see("Following, 0 m", 20, "live")
    b.tap("source")
    b.see("pictures per second", 10, "live")
    b.clean("WebGL: CONTEXT_LOST")
    return ", ".join(f"{k} {v:.0%} of the picture" for k, v in moves.items())


def no_overlap(b, *names):
    """Every one is on the screen as a whole, and none covers another."""
    boxes = {n: b.id(n).bounding_box() for n in names}
    size = b.page.viewport_size
    for n, r in boxes.items():
        assert r["x"] >= 0 and r["y"] >= 0 and r["x"] + r["width"] <= size["width"] + 0.5 and r["y"] + r["height"] <= size["height"] + 0.5, (n, r)
        for other, q in boxes.items():
            apart = r["x"] + r["width"] <= q["x"] + 0.5 or q["x"] + q["width"] <= r["x"] + 0.5 or r["y"] + r["height"] <= q["y"] + 0.5 or q["y"] + q["height"] <= r["y"] + 0.5
            assert n == other or apart, (n, r, other, q)
    return boxes


def metres(b):
    """The large number, or None"""
    found = re.fullmatch(r"(\d+\.\d\d) m", b.id("distance").inner_text())
    return float(found[1]) if found else None


def measuring(b, s):
    """Distances by tapping: only taps set points, walls are found, a lost link keeps them, a new map does not."""
    b.page.set_viewport_size({"width": 360, "height": 740})
    b.open()
    b.see("Ready", 15, "state")
    b.tap("tab-View")
    assert not b.id("measure").count()  # there is nothing to measure in the live view
    b.tap("source")
    b.see("Following", 20, "live")
    b.see(re.compile(r"\b(9|1\d) m walked"), 60, "live")
    b.tap("measure")
    b.see("Tap the first point", 5, "distance")
    time.sleep(0.5)
    box = b.page.locator("canvas").bounding_box()
    at = lambda x, y: (box["x"] + box["width"] * x, box["y"] + box["height"] * y)  # noqa: E731

    def tap(x, y):
        said = b.page.locator("body").inner_text()
        b.page.mouse.click(*at(x, y))
        for _ in range(50):  # something is said about every tap
            time.sleep(0.1)
            if b.page.locator("body").inner_text().split("Walked")[0] != said.split("Walked")[0]:
                return

    # turning, zooming and a long press set nothing
    for x in (0.7, 0.5):
        b.page.mouse.move(*at(1.2 - x, 0.5))
        b.page.mouse.down()
        b.page.mouse.move(*at(x, 0.5), steps=6)
        b.page.mouse.up()
    b.page.mouse.wheel(0, 200)
    b.page.mouse.wheel(0, -200)
    if BROWSER == "chromium":
        fingers(b, 40, 90)
        fingers(b, 90, 40)
    b.page.mouse.move(*at(0.5, 0.5))
    b.page.mouse.down()
    time.sleep(1.2)
    b.page.mouse.up()
    assert b.id("distance").inner_text() == "Tap the first point", b.id("distance").inner_text()
    # the walls beside the scanner
    tap(0.1, 0.5)
    b.see("Tap the next point", 5, "distance")
    assert re.search(r"Walked from the start to here: about \d+ m", b.page.locator("body").inner_text())
    tap(0.9, 0.5)
    first = metres(b)
    assert first and 0.5 < first < 15, first
    text = b.page.locator("body").inner_text()
    flat, up = (float(x.replace("−", "-")) for x in re.search(r"Horizontal (\S+) m, height (\S+) m", text).groups())
    assert abs((flat ** 2 + up ** 2) ** 0.5 - first) < 0.02, (first, flat, up)
    assert "not from north" in text and "not a survey measurement" in text
    no_overlap(b, "live", "distance", "preview", "measure-undo", "measure-clear", "measure-end", "tab-View", "tab-Settings")
    tap(0.5, 0.8)
    second = metres(b)
    total = float(re.search(r"Total of 2 distances: (\S+) m", b.page.locator("body").inner_text())[1])
    assert abs(total - first - second) < 0.02, (first, second, total)
    buttons = no_overlap(b, "live", "distance", "preview", "measure-undo", "measure-clear", "measure-end", "tab-View", "tab-Settings")
    assert min(r["height"] for n, r in buttons.items() if n.startswith("measure-")) >= 48, buttons
    pink = sum(n for n, c in Image.open(io.BytesIO(b.page.locator("canvas").screenshot())).convert("RGB").getcolors(1 << 24) if c[0] > 240 and c[2] > 220 and c[1] < 110)
    assert pink > 200, f"no line in the picture: {pink}"
    b.shot("measuring")
    if "Broken" not in b.id("live").inner_text():  # that line can become longer
        assert b.page.locator("canvas").bounding_box() == box, "the map has moved under the finger"
    b.tap("measure-undo")
    assert metres(b) == first
    # the map grows on, the view stays, and so do the points
    b.see("To the scanner", 30)
    assert metres(b) == first
    b.tap("follow")
    b.id("follow").wait_for(state="detached", timeout=5000)
    hide = "Object.defineProperty(document, 'visibilityState', {value: '%s', configurable: true}); document.dispatchEvent(new Event('visibilitychange'))"
    b.page.evaluate(hide % "hidden")
    time.sleep(1)
    b.page.evaluate(hide % "visible")
    b.see("Following", 15, "live")
    time.sleep(1)
    assert metres(b) == first, "lost with the link, though it is the same map"
    b.tap("measure-clear")
    b.see("Tap the first point", 5, "distance")
    # somebody else begins a new map
    tap(0.1, 0.5)
    b.see("Tap the next point", 5, "distance")
    subprocess.run(["curl", "-s", "-m", "1", "-H", f"X-Mandeye-Token: {TOKEN}", "-o", "/dev/null", f"http://127.0.0.1:{s.live}/v1/map?new=1"])
    b.see("Tap the first point", 20, "distance")
    s.until("the new map in the picture", lambda _: picture(b)[0] > 0.03, 20)
    b.tap("measure-end")
    no_overlap(b, "source", "from", "new", "measure", "live", "tab-View")
    b.shot("map-buttons")
    b.clean(r"ERR_INCOMPLETE_CHUNKED", r"net::ERR")
    return f"{first} m, then {total} m in all"


COUNT = """
const real = WebGL2RenderingContext.prototype.drawArrays;
window.count = {points: 0, calls: 0, pictures: 0};
WebGL2RenderingContext.prototype.drawArrays = function (...a) { count.points += a[2]; count.calls++; return real.apply(this, a); };
const clear = WebGL2RenderingContext.prototype.clear;
WebGL2RenderingContext.prototype.clear = function (...a) { count.pictures++; return clear.apply(this, a); };
"""


def large_map(b, s):
    """Six kilometres at once, more points than are kept: all of it is seen, thinned evenly, and says so."""
    large = LargeMap(s.live, TOKEN, metres=6000)
    try:
        b.page.add_init_script(COUNT)
        b.page.set_viewport_size({"width": 360, "height": 740})
        b.open()
        b.see("Ready", 15, "state")
        b.tap("tab-View")
        start = time.time()
        b.tap("source")
        b.see(re.compile(r"6\d\d\d m walked"), 60, "live")
        loaded = time.time() - start
        b.see("1 of 2 points kept, evenly", 30, "drawn")
        assert picture(b)[0] > 0.03, picture(b)[0]  # walls around the scanner, not only its way
        box = b.page.locator("canvas").bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

        def turning():
            """Points and calls for a picture, and pictures per second, while the view is turned"""
            before, start = b.page.evaluate("({...count})"), time.time()
            b.page.mouse.move(x, y)
            b.page.mouse.down()
            for i in range(60):
                b.page.mouse.move(x + 40 * (i % 2), y)
                time.sleep(0.05)
            b.page.mouse.up()
            took, now = time.time() - start, b.page.evaluate("({...count})")
            n = now["pictures"] - before["pictures"]
            return round((now["points"] - before["points"]) / n), round((now["calls"] - before["calls"]) / n), round(n / took, 1)

        time.sleep(3)
        near = turning()
        b.shot("large-behind")
        b.tap("from")
        for _ in range(30):
            b.page.mouse.move(x, y)
            b.page.mouse.wheel(0, 400)
        time.sleep(2)
        far = turning()
        b.see("% of the points in view drawn", 10, "drawn")
        assert picture(b)[0] > 0.01
        b.shot("large-above")
        assert max(near[0], far[0]) < 1_500_000, (near, far)  # 3.6 million are kept
        # to another place, two kilometres from the scanner, and measure there
        for _ in range(4):
            b.page.mouse.move(x - 60, y)
            b.page.mouse.down(button="right")
            b.page.mouse.move(x + 60, y + 20, steps=4)
            b.page.mouse.up(button="right")
        b.see("To the scanner", 5)
        b.shot("large-shifted")
        b.tap("measure")
        b.tap("follow")
        time.sleep(1)
        for _ in range(30):
            b.page.mouse.move(x, y)
            b.page.mouse.wheel(0, -400)
        time.sleep(1)
        b.page.mouse.wheel(0, 700)
        time.sleep(1)
        b.page.mouse.click(x - 40, y - 60)
        time.sleep(0.5)
        b.page.mouse.click(x + 40, y - 60)
        time.sleep(0.5)
        width = metres(b)
        b.shot("large-measured")
        walked = int(re.search(r"Walked from the start to here: about (\d+) m", b.page.locator("body").inner_text())[1])
        assert width and 0.2 < width < 8 and 5900 < walked < 6300, (width, walked)
        assert b.page.evaluate(f"{GL}.getError()") == 0
        b.clean()
        return f"there after {loaded:.0f} s; points, calls, pictures per second: near {near}, all {far}; {width} m measured"
    finally:
        large.end()


def leaks(b, s):
    """Opened and left 40 times: no connection stays, and the memory does not grow."""
    b.open()
    b.see("Ready", 15, "state")
    b.tap("tab-View")
    b.tap("source")
    b.see("Following", 20, "live")
    time.sleep(8)

    def megabytes():
        """Memory of the graphics process and of all together"""
        time.sleep(1)
        rows = subprocess.run(["ps", "-eo", "pid,ppid,rss,args"], capture_output=True, text=True, check=True).stdout.splitlines()[1:]
        rows = [r.split(None, 3) for r in rows]
        rows = {r[0]: r for r in rows}

        def below(pid):
            return pid in roots or (pid in rows and below(rows[pid][1]))

        roots = {b.root()}
        rows = [r for r in rows.values() if below(r[0])]
        graphics = sum(int(r[2]) for r in rows if "gpu-process" in r[3]) / 1024
        assert graphics > 10, "the graphics process was not found"
        return graphics, sum(int(r[2]) for r in rows) / 1024

    sizes = []
    # clicked by the page itself, because playwright holds on to every element that it has waited for
    click = "async names => { for (const n of names) { document.querySelector(`[data-testid=${n}]`).click(); await new Promise(d => setTimeout(d, 150)); } }"
    for i in range(40):
        b.page.evaluate(click, ["tab-Scanner", "tab-View", *(["source"] if i % 2 else [])])
        time.sleep(0.3)
        if i in (9, 39):
            b.tap("tab-Scanner")
            s.until("no viewer", lambda _: s.viewers() == 0, 6)
            time.sleep(1)
            if BROWSER == "chromium":
                cdp = b.context.new_cdp_session(b.page)
                cdp.send("HeapProfiler.collectGarbage")
                heap = {m["name"]: m["value"] for m in cdp.send("Performance.enable") or cdp.send("Performance.getMetrics")["metrics"]}
                sizes.append((*megabytes(), heap["JSHeapUsedSize"] / 1e6, heap["Nodes"]))
            b.tap("tab-View")
    b.see("pictures per second", 10, "live")
    assert s.viewers() == 1, s.viewers()
    b.clean()  # also no warning about too many WebGL contexts
    if not sizes:
        return "memory not measured in this browser"
    (graphics, _, heap, nodes), (graphics2, _, heap2, nodes2) = sizes
    assert graphics2 < graphics * 1.15 + 20 and heap2 < heap * 1.2 + 2 and nodes2 < nodes + 30, sizes  # 30 times more
    return f"after 10 and 40 times: graphics process {graphics:.0f} and {graphics2:.0f} MB, page {heap:.1f} and {heap2:.1f} MB, {nodes} and {nodes2} nodes"


TRIALS = {f.__name__: f for f in (main_functions, survey_steps, rename, pictures, switch_off, maintenance, link_loss, map_view, measuring, large_map, leaks, live_view, refused, other_scanner, demo, recording_check, map_method, buzzer, files, map_frames, icon_buttons)}


def one(name, ctl):
    start, b = time.time(), None
    s = WebScanner(name.replace("_", "-"), ctl, **({"LIVE_PORT": two_ports()} if name == "large_map" else {}))  # its place is taken by the large map
    try:
        s.rest()
        with sync_playwright() as play:
            b = Browser(play, s)
            try:
                note = TRIALS[name](b, s)
            except Exception:
                b.shot(f"failed-{name}")
                print(name, "screen:", b.page.locator("body").inner_text(timeout=3000)[:500].replace("\n", " | "), "errors:", b.errors[:5], file=sys.stderr)
                log = subprocess.run(["docker", "logs", "--tail", "15", s.name], capture_output=True, text=True)
                print(log.stdout[-1500:], log.stderr[-1500:], file=sys.stderr)
                raise
            finally:
                b.browser.close()
        print(f"PASS {name:15} {time.time() - start:4.0f} s  {note or ''}", flush=True)
        return True
    except Exception as e:
        print(f"FAIL {name}: {type(e).__name__} {str(e)[:600]}", flush=True)
        return False
    finally:
        subprocess.run(["docker", "rm", "-f", s.name], capture_output=True)


if __name__ == "__main__":
    ctl, names = sys.argv[1], sys.argv[2:] or list(TRIALS)
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        sys.exit(not all(list(pool.map(lambda n: one(n, ctl), names))))
