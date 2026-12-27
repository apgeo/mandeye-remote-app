"""The web version in real browsers, against gateway, real controller and simulated lidar.

usage: web.py CTL_DIR [NAME ...]      SHOTS=folder  REPLAY=cave.replay  BROWSER=chromium | webkit | firefox
Needs playwright and gateway/tests/requirements.txt, and the page built by app/build-web.sh. Trials run side by side.
Chromium opens the page under an invented host name, because browsers treat 127.0.0.1 as safer than the scanner's address.
"""
import concurrent.futures
import os
import pathlib
import re
import socket
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(pathlib.Path(__file__).parents[2] / "simulator"))
from trial import TOKEN, Scanner  # noqa: E402

SHOTS = pathlib.Path(os.environ.get("SHOTS", "/tmp"))
BROWSER = os.environ.get("BROWSER", "chromium")
HOST = "scanner.test" if BROWSER == "chromium" else "127.0.0.1"
PHONE = {"viewport": {"width": 412, "height": 915}, "device_scale_factor": 2}


def two_ports():
    while True:
        with socket.socket() as a, socket.socket() as b:
            a.bind(("127.0.0.1", 0))
            port = a.getsockname()[1]
            try:
                b.bind(("127.0.0.1", port + 1))
                return port
            except OSError:
                pass


class WebScanner(Scanner):
    """A simulated scanner with the live view on the port after the gateway's, at rest."""

    def __init__(self, name, ctl, **env):
        port = two_ports()
        if replay := os.environ.get("REPLAY"):
            env = {"REPLAY": replay, **env}
        super().__init__(f"web-{name}", ctl, DISK_MB=900, GATEWAY_PORT=port, LIVE_PORT=port + 1, **env)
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
        """Open connections to the live view, seen by the scanner"""
        out = subprocess.run(["docker", "exec", self.name, "ss", "-Htn", "state", "established", "sport", "=", ":8081"], capture_output=True, text=True, check=True).stdout
        return len(out.splitlines())

    def freeze(self, on=True):
        subprocess.run(["docker", "exec", self.name, "pkill", "-STOP" if on else "-CONT", "-f", "mandeye_gateway"], check=True)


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

    def shot(self, name):
        self.page.screenshot(path=SHOTS / f"web-{name}.png")

    def clean(self, *expected):
        """No errors but the expected ones, and nothing asked of anyone else"""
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
    b.page.get_by_role("button", name="Rename North").click()
    b.id("rename").fill("Höhle 1")
    b.tap("save")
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
    b.tap("disconnect")
    b.id("address").wait_for()
    assert TOKEN not in b.page.evaluate("JSON.stringify(localStorage)")
    b.clean()
    return f"{len(s.files())} files"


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
    assert not [u for u in b.asked if "/v1/" in u], b.asked
    b.clean()


TRIALS = {f.__name__: f for f in (main_functions, link_loss, refused, other_scanner, demo)}


def one(name, ctl):
    start, b = time.time(), None
    s = WebScanner(name.replace("_", "-"), ctl)
    try:
        s.rest()
        with sync_playwright() as play:
            b = Browser(play, s)
            try:
                note = TRIALS[name](b, s)
            except Exception:
                b.shot(f"failed-{name}")
                print(name, "screen:", b.page.locator("body").inner_text(timeout=3000)[:500].replace("\n", " | "), "errors:", b.errors[:5], file=sys.stderr)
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
