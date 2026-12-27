"""Runs the measuring screen of the web page (#measure) on this PC and prints a table. About a minute; run nothing else meanwhile.

usage: measure.py [SCREENSHOT]        needs playwright, and the page built by app/build-web.sh
Without a graphics chip the browser draws in software: the numbers then say nothing about a phone.
"""
import functools
import http.server
import json
import os
import pathlib
import subprocess
import sys
import threading

from playwright.sync_api import sync_playwright

PAGE = pathlib.Path(__file__).parents[2] / "gateway/web"


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def memory(browser):
    """MB of the graphics process and of the page's process"""
    info = browser.new_browser_cdp_session().send("SystemInfo.getProcessInfo")["processInfo"]
    size = lambda kind: sum(int(subprocess.run(["ps", "-o", "rss=", "-p", str(p["id"])], capture_output=True, text=True).stdout or 0) for p in info if p["type"] == kind) // 1024  # noqa: E731
    return size("GPU"), size("renderer")


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=PAGE))
threading.Thread(target=server.serve_forever, daemon=True).start()
with sync_playwright() as play:
    browser = play.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
    page = browser.new_context(viewport={"width": 360, "height": 780}, device_scale_factor=3).new_page()  # like a Galaxy S25
    page.goto(f"http://127.0.0.1:{server.server_port}/#measure")
    page.get_by_test_id("measure").click()
    before, sizes = memory(browser), []
    while not page.get_by_test_id("results").count():
        done = page.get_by_text("Work for one picture").count()
        while len(sizes) <= done:
            sizes.append((0, 0))
        sizes[done] = tuple(map(max, sizes[done], memory(browser)))
        page.wait_for_timeout(300)
    results = json.loads(page.get_by_test_id("results").inner_text())
    if len(sys.argv) > 1:
        page.screenshot(path=sys.argv[1])
    browser.close()
print(f"{results[0]['chip']}, {results[0]['width']} x {results[0]['height']} pixels, load {os.getloadavg()[0]:.0f} on {os.cpu_count()} cores")
print(f"Processes before: graphics {before[0]} MB, page {before[1]} MB. Highest while measuring in the last two columns")
print("| Points | Pictures/s | Slowest 5 % | Work per picture | Point buffers | Page memory | Graphics process | Page process |\n|---|---|---|---|---|---|---|---|")
for r, (graphics, own) in zip(results, sizes):
    print(f"| {r['points'] or 'live view':,} | {r['picturesPerSecond']:.1f} | {r['slowestPerSecond']:.1f} | {r['msPerPicture']:.0f} ms | {r['graphicsMB']:.1f} MB | {r['javascriptMB']:.0f} MB | {graphics} MB | {own} MB |"
          if r["points"] else f"| live view | {r['picturesPerSecond']:.1f} | {r['slowestPerSecond']:.1f} | {r['msPerPicture']:.0f} ms | {r['graphicsMB']:.1f} MB | {r['javascriptMB']:.0f} MB | {graphics} MB | {own} MB |")
