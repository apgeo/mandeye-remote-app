"""Simulated scanner for app development: the real service, fed by a controller that exists only in memory.

The app's own demo mode does the same on the phone. Say `fault` as the survey name to see a failed save.
"""
import json
import os
import tempfile
import time

from .buzzer import FILE
from .sample import LidarSample, Sample
from .service import Service
from .states import STILL_TOTAL_S


class DemoController:
    capabilities = {"version": "demo", "hash": "", "hardware": "simulated"}
    features = ["status-locking", "save-errors", "command-result", "stop-holds", "buzzer-settings"]

    def __init__(self, root):
        self.root = root
        self.state, self.since, self.chunk, self.saved_at = "idle", time.monotonic(), 0, 0.0
        self.last_file = None
        self.beeps = {}
        self.service = None

    async def open(self):
        for name in ("continousScanning_0000", "stopScans_0000"):
            os.makedirs(os.path.join(self.root, name), exist_ok=True)

    async def close(self):
        pass

    def _go(self, state):
        self.state, self.since = state, time.monotonic()

    def _save(self, folder):
        self.last_file = os.path.join(self.root, folder, f"lidar{self.chunk:04d}.laz")
        with open(self.last_file, "wb") as f:
            f.write(bytes(1000))
        self.chunk += 1
        self.saved_at = time.monotonic()

    async def buzzer(self):
        return {"enabled": True, "volume": 100, "interval_s": 0, **self.beeps}

    async def command(self, name):
        if name == "buzzer":
            with open(os.path.join(self.root, FILE)) as f:
                self.beeps = json.load(f)["buzzer"]
            return True
        if name == "stop" and self.state == "recording":
            self._save("continousScanning_0000")
            self._go("saving")
        elif name != "stop" and self.state == "idle":
            self._go("recording" if name == "start" else "still_countdown")
            self.saved_at = time.monotonic()
        else:
            return False
        return True

    async def read(self):
        now = time.monotonic()
        age = now - self.since
        active = self.service.tracker.active if self.service and self.service.tracker else None
        fault = bool(active and active["name"] == "fault")
        if self.state == "recording" and now - self.saved_at >= 5 and not fault:
            self._save("continousScanning_0000")
        elif self.state == "saving" and age > 2:
            self._go("idle")
        elif self.state == "still_countdown" and age > 5:
            self._go("still_recording")
        elif self.state == "still_recording" and age > STILL_TOTAL_S - 5:
            self._save("stopScans_0000")
            self._go("saving")
        s = Sample(state=self.state, data_flowing=True, last_file=self.last_file, last_file_points=500000, last_file_mb=1.8,
                   save_seconds=0.2, decimation=1, buffer_points=100000, save_errors_total=0,
                   save_errors_consecutive=int(fault and age > 10), mem_available_mb=3560, mem_total_mb=4045)
        s.lidars = [LidarSample("SIM0001", "Mid-360L", int(now * 1041), int(now * 200))]
        s.folders = {"continuous": os.path.join(self.root, "continousScanning_0000"),
                     "still": os.path.join(self.root, "stopScans_0000")}
        return s


class DemoService(Service):
    def __init__(self, config):
        config.recordings = tempfile.mkdtemp(prefix="mandeye-demo-")
        config.recordings_must_be_mounted = False
        config.throttled_file = os.devnull + "-none"
        super().__init__(config, DemoController(config.recordings))
        self.controller.service = self

    def info(self):
        return {**super().info(), "demo": True}
