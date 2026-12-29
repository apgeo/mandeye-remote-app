"""The real live view process with a very large invented map, instead of a scanner. Needs gateway/tests/requirements.txt."""
import os
import pathlib
import subprocess
import sys
import time
import urllib.request

ROOT = pathlib.Path(__file__).parents[2]
CODE = """
import sys
import socket
from aiohttp import web
from mandeye_gateway import live
quiet = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)  # for the live view there is nothing to see
quiet[0].setblocking(False)
live.capture = lambda: quiet[0].dup()
live.Map.command = (sys.executable, {program!r})
web.run_app(live.build(live.Live(), {token!r}, most={most}), host="127.0.0.1", port={port}, access_log=None, print=None)
"""


class LargeMap:
    """Serves /v1/map on this port of 127.0.0.1 until end()."""

    def __init__(self, port, token, metres=2800, most=4_000_000):
        code = CODE.format(program=str(ROOT / "simulator/large_map.py"), token=token, most=most, port=port)
        env = {**os.environ, "PYTHONPATH": str(ROOT / "gateway"), "METRES": str(metres)}
        self.port, self.token = port, token
        self.process = subprocess.Popen([sys.executable, "-c", code], env=env)
        self.fetch()

    def fetch(self):
        """Begins the calculation, and waits until the long way is there: then it grows by one message at a time."""
        for _ in range(100):
            try:
                request = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/map?large=1", headers={"X-Mandeye-Token": self.token})
                with urllib.request.urlopen(request, timeout=60) as r:
                    total, got = 0, 0
                    while total < 1 << 20 or got > 1 << 17:  # in half a second
                        got, start = 0, time.time()
                        while time.time() - start < 0.5:
                            got += len(r.read1(1 << 16))
                        total += got
                return
            except OSError:
                time.sleep(0.2)
        raise RuntimeError("the live view process does not answer")

    def end(self):
        self.process.terminate()
        self.process.wait()
