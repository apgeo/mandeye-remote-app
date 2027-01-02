"""Copying recordings to a phone, and switching the scanner off."""
import asyncio
import os
import pathlib
import tempfile
import threading
import time
import unittest
import unittest.mock

import aiohttp
from aiohttp import web
from yarl import URL

from mandeye_gateway.config import Config
from mandeye_gateway.demo import DemoService
from mandeye_gateway.sample import Sample
from mandeye_gateway.server import build, listen
from schema import check

TOKEN = "0123456789abcdef"


class Copy(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.switch = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory())) / "power-off"
        self.service = DemoService(Config(token=TOKEN, power_off_file=str(self.switch)))
        await self.service.open()
        self.root = pathlib.Path(self.service.config.recordings)
        self.folder = self.root / "continousScanning_0007"
        self.folder.mkdir()
        self.big = os.urandom(3_000_000)
        for n in range(3):
            (self.folder / f"lidar{n:04d}.laz").write_bytes(self.big if n == 1 else b"laz")
            (self.folder / f"imu{n:04d}.csv").write_bytes(b"imu")
        (self.folder / "secret.txt").write_text("no number, not of the recording")
        os.symlink("/etc/passwd", self.folder / "status0001.json")
        self.runner = web.AppRunner(build(self.service, TOKEN, self.root / "none"))
        await self.runner.setup()
        socket = listen("127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{socket.getsockname()[1]}"
        await web.SockSite(self.runner, socket).start()
        self.http = aiohttp.ClientSession(headers={"X-Mandeye-Token": TOKEN})
        self.files = "/v1/surveys/continousScanning_0007-0/files"

    async def asyncTearDown(self):
        await self.http.close()
        await self.service.close()
        await self.runner.cleanup()

    async def get(self, path, **headers):
        async with self.http.get(URL(self.url + path, encoded=True), headers=headers) as r:  # as it is, not made shorter
            return r.status, await r.read()

    async def post(self, path, **body):
        async with self.http.post(self.url + path, json=body) as r:
            answer = await r.json()
        check("CommandResult", answer)
        return answer["result"], answer["reason"]

    async def test_list_and_files(self):
        async with self.http.get(self.url + self.files) as r:
            found = await r.json()
        check("FileList", found)
        sizes = {f["path"]: f["bytes"] for f in found["files"]}
        self.assertEqual(sum(sizes.values()), found["bytes"])
        self.assertEqual(sizes["continousScanning_0007/lidar0001.laz"], len(self.big))
        self.assertEqual(sizes["continousScanning_0007/imu0002.csv"], 3)
        self.assertNotIn("continousScanning_0007/secret.txt", sizes)
        path = self.files + "/continousScanning_0007/lidar0001.laz"
        self.assertEqual(await self.get(path), (200, self.big))
        self.assertEqual(await self.get(path, Range="bytes=2999990-"), (206, self.big[-10:]))
        self.assertEqual((await self.get(path, Range="bytes=3000001-"))[0], 416)
        self.assertEqual((await self.get("/v1/surveys/none/files"))[0], 404)
        for bad in ("/continousScanning_0007/secret.txt", "/continousScanning_0007/status0001.json", "/continousScanning_0007/lidar0009.laz", "/continousScanning_0007/%2e%2e%2fx",
                    "/%2e%2e/mandeye_surveys.a.json", "/x"):
            self.assertEqual((await self.get(self.files + bad))[0], 404, bad)
        self.assertEqual((await self.get(path, **{"X-Mandeye-Token": "wrong"}))[0], 401)
        (self.folder / "lidar0001.laz").write_bytes(b"another stick")
        self.assertEqual((await self.get(path))[0], 404)
        self.assertEqual(await self.get(path), (200, b"another stick"))  # the list was read again

    async def test_only_the_files_of_this_survey(self):
        for n in (5, 6):  # the numbers in between are missing, so this is another recording
            (self.folder / f"lidar{n:04d}.laz").write_bytes(b"other")
        self.assertEqual(set(await self.service.files("continousScanning_0007-5")), {f"continousScanning_0007/lidar{n:04d}.laz" for n in (5, 6)})
        self.assertNotIn("continousScanning_0007/lidar0005.laz", await self.service.files("continousScanning_0007-0"))

    async def test_the_recording_comes_first(self):
        self.service.config.copies.most_mb_per_s = 1.0
        path = self.files + "/continousScanning_0007/lidar0001.laz"
        async with self.http.get(self.url + path) as r:
            await r.content.readexactly(100_000)
            self.assertEqual(self.service.copies, 1)
            self.assertEqual(await self.post("/v1/power/off"), ("rejected", "copying"))
            self.assertEqual((await self.post("/v1/recording/start"))[0], "accepted")
            with self.assertRaises(aiohttp.ClientError):
                await asyncio.wait_for(r.content.readexactly(2_900_000), 3)
        await asyncio.sleep(0.1)
        self.assertEqual(self.service.copies, 0)
        self.assertEqual((await self.get(path))[0], 409)
        self.assertEqual(await self.post("/v1/power/off", anyway=True), ("rejected", "not_idle"))
        self.assertFalse(self.switch.exists())

    async def test_not_more_than_allowed_at_once(self):
        self.service.copies = 2
        self.assertEqual((await self.get(self.files + "/continousScanning_0007/imu0000.csv"))[0], 503)
        self.service.copies = 0
        self.service.config.copies.allowed = False
        self.assertEqual((await self.get(self.files + "/continousScanning_0007/imu0000.csv"))[0], 409)
        self.assertEqual(self.service.info()["can"], ["media", "power-off", "way", "statistics", "logs", "check", "telemetry", "map-method", "files", "buzzer"])

    async def test_no_way_out_of_the_stick(self):
        outside = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        (outside / "lidar0000.laz").write_bytes(b"not of the stick")
        os.symlink(outside, self.root / "continousScanning_0008")
        survey = {"id": "s", "marks": [], "notes_files": ["../x", "continousScanning_0008/lidar0000.laz"],
                  "segments": [{"folder": "continousScanning_0008", "first": 0, "last": 5}, {"folder": str(outside), "first": 0, "last": 5}]}
        self.service.tracker.store.surveys.append(survey)
        self.assertEqual(await self.service.files("s"), {})
        self.service._listed = ("s", {"continousScanning_0008/lidar0000.laz": 16})
        self.assertIsNone(await self.service.open_file("s", "continousScanning_0008/lidar0000.laz"))

    async def test_not_while_a_recording_may_go_on_unseen(self):
        path = self.files + "/continousScanning_0007/imu0000.csv"
        self.assertEqual((await self.post("/v1/recording/start"))[0], "accepted")
        real = self.service.controller.read

        async def silent():
            return Sample()

        self.service.controller.read = silent
        await self.service.tick()
        self.assertEqual((self.service.sample.state, (await self.get(path))[0]), ("offline", 409))
        self.service.controller.read = real
        await self.service.tick()
        self.assertEqual((await self.post("/v1/recording/stop"))[0], "accepted")
        for _ in range(60):  # a busy computer takes its time
            await asyncio.sleep(0.25)
            if (status := (await self.get(path))[0]) != 409:
                break
        self.assertEqual(status, 200)

    async def test_a_button_pressed_while_everything_is_written(self):
        def slow(_):
            self.service.controller._go("recording")
            return True

        with unittest.mock.patch("mandeye_gateway.system.flush", slow):
            for anyway in (False, True):
                self.assertEqual(await self.post("/v1/power/off", anyway=anyway), ("rejected", "not_idle"))
                self.service.controller._go("idle")
        self.assertFalse(self.switch.exists())

    async def test_switching_off(self):
        check("Info", self.service.info())
        self.assertEqual(self.service.info()["can"], ["copy", "media", "power-off", "way", "statistics", "logs", "check", "telemetry", "map-method", "files", "buzzer"])

        def root():  # what the unit mandeye-poweroff does
            end = time.monotonic() + 5
            while time.monotonic() < end:
                if self.switch.exists():
                    self.switch.unlink()
                    return
                time.sleep(0.02)

        thread = threading.Thread(target=root)
        thread.start()
        self.assertEqual(await self.post("/v1/power/off"), ("accepted", None))
        thread.join()
        self.assertEqual(await self.post("/v1/recording/start"), ("rejected", "switching_off"))

    async def test_nobody_switches_off(self):
        self.assertEqual(await self.post("/v1/power/off"), ("rejected", "no_reaction"))
        self.assertFalse(self.switch.exists())
        self.service.config.power_off_file = "/nowhere/power-off"
        self.assertEqual(await self.post("/v1/power/off"), ("rejected", "not_possible"))
        self.service.config.power_off_file = ""
        self.assertEqual(self.service.info()["can"], ["copy", "media", "way", "statistics", "logs", "check", "telemetry", "map-method", "files", "buzzer"])
