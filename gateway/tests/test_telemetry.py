import asyncio
import builtins
import csv
import os
import pathlib
import tempfile
import threading
import unittest
from unittest import mock

import aiohttp
from aiohttp import web

from made import Recording
from mandeye_gateway import check, notes, telemetry
from mandeye_gateway.config import Config, Telemetry as Settings
from mandeye_gateway.demo import DemoService
from mandeye_gateway.sample import LidarSample, Sample
from mandeye_gateway.server import build, listen
from mandeye_gateway.telemetry import Telemetry
from schema import check as fits

TOKEN = "0123456789abcdef"
NAME = "continousScanning_0000_0000_000000000000_telemetry.csv"


class Lines(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ("usb", "state", "proc"):
            (self.root / name).mkdir()
        self.config = Config(token=TOKEN, recordings=str(self.root / "usb"), switches=str(self.root / "state"), telemetry=Settings(every_s=10))
        self.now, self.survey, self.saved, self.packets = 1000.0, None, None, 0
        self.new()

    def new(self):
        self.t = Telemetry(self.config, str(self.root / "proc"))

    def begin(self, number=0, folder="continousScanning_0000"):
        """As the tracker does"""
        self.started = self.now
        self.survey = {"id": f"{number:012x}", "segments": [{"folder": folder, "first": number, "last": None}], "telemetry": None}
        if self.t.wanted():
            self.survey["telemetry"] = notes.telemetry_path(self.survey, "notes")
        self.saved = None

    async def seconds(self, n, **more):
        for _ in range(n):
            self.now += 1
            self.packets += 1
            busy = self.packets * 10
            (self.root / "proc/stat").write_text(f"cpu  {busy} 0 0 {3 * busy} 0 0 0 0 0 0\n")
            s = Sample(**{"state": "recording" if self.survey else "idle", "writable": True, "free_bytes": 48 * 10 ** 9, "last_file": self.saved, "lidar_time_s": 1.7e9 + self.now, "clock_off_s": 0.0042, "cpu_temp_c": 41.5,
                          "lidars": [LidarSample("B", "Mid-360L", self.packets * 1041, self.packets * 200, [(0x0104, 2)], 48.25), LidarSample("A", "Mid-360L", self.packets * 1040, self.packets * 200)], "under_voltage": False, "lidar_link": True, **more})
            self.t.look(s, self.survey, self.started if self.survey else None, self.now)
            await asyncio.sleep(0)
        await self.written()

    async def written(self):
        while self.t._run and self.t._run.task and not self.t._run.task.done():
            await asyncio.sleep(0.001)

    def rows(self, name=NAME):
        with open(self.root / "usb/notes" / name, newline="") as f:
            return list(csv.DictReader(f))

    async def test_a_line_per_second_in_batches(self):
        self.t.set("always")
        self.begin()
        await self.seconds(9)
        self.assertEqual([], list((self.root / "usb").iterdir()))
        await self.seconds(3)
        self.assertEqual(10, len(self.rows()))
        self.saved = "/media/usb/continousScanning_0000/lidar0000.laz"
        await self.seconds(5)
        self.survey = None
        await self.seconds(1)
        rows = self.rows()
        self.assertEqual(17, len(rows))
        self.assertEqual(["1.0", "2.0"], [r["since_start_s"] for r in rows[:2]])
        self.assertEqual(["0000", "0001"], [rows[0]["file"], rows[-1]["file"]])
        self.assertEqual(("1040", "1041", "200", "48.2", "0104", ""), tuple(rows[5][k] for k in ("lidar1_points_packets", "lidar2_points_packets", "lidar1_motion_packets", "lidar2_temp_c", "lidar2_faults", "lidar1_temp_c")))
        self.assertEqual(("25", "0", "1", "4.2", "48000", ""), tuple(rows[5][k] for k in ("cpu_percent", "low_voltage", "lidar_link", "clocks_apart_ms", "stick_free_mb", "wifi_dbm")))
        self.assertAlmostEqual(1.7e9 + 1006, float(rows[5]["lidar_time_s"]), 3)
        size = (self.root / "usb/notes" / NAME).stat().st_size
        self.assertLess(size / len(rows), 260)
        self.assertNotIn(",A,", (self.root / "usb/notes" / NAME).read_text())  # no serial numbers

    async def test_silence_is_counted(self):
        self.t.set("always")
        self.begin()
        await self.seconds(3, lidars=[LidarSample("A", None, 5, 5)])
        await self.seconds(8, lidars=[LidarSample("A", None, 5, 6)])
        self.assertEqual(("0", "9.0"), (self.rows()[9]["lidar1_points_packets"], self.rows()[9]["lidar1_silent_s"]))

    async def test_only_the_next_recording(self):
        self.t.set("next")
        self.assertEqual("next", self.t.mode)
        await self.seconds(2)
        self.begin()
        await self.seconds(12)
        self.assertEqual(("next", False), (self.t.mode, self.t.wanted()))  # it still counts for this one, but not for another one
        self.assertEqual(["telemetry-now"], os.listdir(self.root / "state"))
        self.survey = None
        await self.seconds(2)
        self.assertEqual(("off", []), (self.t.mode, os.listdir(self.root / "state")))
        self.begin(9)
        await self.seconds(12)
        self.assertEqual([NAME], os.listdir(self.root / "usb/notes"))
        self.assertEqual(12, len(self.rows()))

    async def test_next_chosen_during_a_recording_means_the_following_one(self):
        self.t.set("always")
        self.begin()
        await self.seconds(12)
        self.t.set("off")
        await self.seconds(3)
        self.t.set("next")
        await self.seconds(12)
        self.assertEqual((12, "next", True), (len(self.rows()), self.t.mode, self.t.wanted()))
        for number in (4, 5):  # and chosen again while that one is running
            self.survey = None
            await self.seconds(2)
            self.begin(number)
            await self.seconds(12)
            if number == 4:
                self.t.set("next")
        self.assertEqual(3, len(os.listdir(self.root / "usb/notes")))
        self.survey = None
        await self.seconds(2)
        self.assertEqual("off", self.t.mode)

    async def test_the_same_numbers_on_a_stick_that_was_emptied(self):
        self.t.set("always")
        self.begin()
        await self.seconds(12)
        self.survey = None
        await self.seconds(2)
        self.begin()
        self.survey["id"] = "abcdefabcdef"
        self.survey["telemetry"] = notes.telemetry_path(self.survey, "notes")
        await self.seconds(12)
        self.assertEqual([10, 12], sorted(len(self.rows(name)) for name in os.listdir(self.root / "usb/notes")))

    async def test_a_name_from_the_list_that_is_not_its_own(self):
        for name in ("notes/continousScanning_0000_0007_000000000000_telemetry.csv", "../elsewhere.csv", "continousScanning_0000/imu0000.csv"):
            self.t.set("always")
            self.begin()
            self.survey["telemetry"] = name
            await self.seconds(12)
            self.assertEqual([], [f for f in self.root.rglob("*.csv")])

    async def test_switched_off_and_on_again_during_a_recording(self):
        self.t.set("always")
        self.begin()
        await self.seconds(5)
        self.t.set("off")
        await self.written()
        await self.seconds(30)
        self.assertEqual(5, len(self.rows()))
        self.t.set("always")
        await self.seconds(11)
        self.assertEqual(15, len(self.rows()))
        self.assertEqual("36.0", self.rows()[5]["since_start_s"])

    async def test_the_service_starts_again(self):
        self.t.set("next")
        self.begin()
        await self.seconds(12)
        with open(self.root / "usb/notes" / NAME, "ab") as f:
            f.write(b"2027-01-01T00:0")  # a power cut in the middle of a line
        self.new()
        self.assertEqual("next", self.t.mode)
        await self.seconds(3, state="offline")
        await self.seconds(12)
        rows = [r for r in self.rows() if r["since_start_s"]]
        self.assertEqual(10 + 10, len(rows))
        self.assertEqual(1, (self.root / "usb/notes" / NAME).read_text().count("time_utc"))
        self.assertIsNotNone(check.read_telemetry(self.root / "usb/notes" / NAME))
        self.new()  # and now the recording is over, and another one runs
        self.begin(3)
        await self.seconds(2)
        self.assertEqual(("off", None), (self.t.mode, self.survey["telemetry"]))

    async def test_a_stick_that_hangs_delays_nobody(self):
        go_on = threading.Event()
        self.addCleanup(go_on.set)
        write = self.t._write
        self.t._write = mock.Mock(side_effect=lambda *a: (go_on.wait(20), write(*a))[1])
        self.t.set("always")
        self.begin()
        begun = asyncio.get_running_loop().time()
        with mock.patch.object(self, "written", lambda: asyncio.sleep(0)):
            await self.seconds(1200)
            self.assertLess(asyncio.get_running_loop().time() - begun, 5)
            self.assertEqual(1, self.t._write.call_count)
            self.assertEqual(telemetry.MOST_WAITING, len(self.t._run.rows))
            self.survey = None
            await self.seconds(3)
            self.assertTrue(self.t.writing)  # not yet safe to switch off
        go_on.set()
        await self.written()
        self.assertFalse(self.t.writing)
        self.assertEqual(10 + telemetry.MOST_WAITING, len(self.rows()))

    async def test_a_full_stick_ends_it(self):
        self.t.set("always")
        self.begin()
        await self.seconds(15)
        await self.seconds(30, free_bytes=400 * 10 ** 6)
        self.assertEqual((15, "stick_full", False), (len(self.rows()), self.t.stopped, self.t.state()["writing"]))
        self.survey = None
        await self.seconds(2)
        self.begin(5)
        await self.seconds(2)
        self.assertEqual((None, True), (self.t.stopped, self.t.state()["writing"]))

    async def test_a_stick_that_fails_or_goes(self):
        self.t.set("always")
        self.begin()
        await self.seconds(15)
        with mock.patch.object(telemetry.os, "fsync", side_effect=OSError(5, "gone")):
            await self.seconds(10)
        self.assertEqual("not_written", self.t.stopped)
        await self.seconds(20)
        self.survey = None
        await self.seconds(2)
        self.begin(7)
        await self.seconds(25, writable=False)
        self.assertEqual([NAME], os.listdir(self.root / "usb/notes"))

    async def test_a_link_leads_nowhere(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (self.root / "usb/notes").symlink_to(elsewhere)
        self.t.set("always")
        self.begin()
        await self.seconds(12)
        self.assertEqual(("not_written", []), (self.t.stopped, os.listdir(elsewhere)))

    async def test_only_the_oldest_of_these_files_go(self):
        notes = self.root / "usb/notes"
        notes.mkdir()
        for i, name in enumerate(("continousScanning_0000_0001_telemetry.csv", "continousScanning_0000_0005_telemetry.csv", "stopScans_0000_0002_telemetry.csv", "continousScanning_0000_0001.csv", "my_telemetry.csv", "continousScanning_0000_0001.txt")):
            (notes / name).write_bytes(bytes(400_000))
            os.utime(notes / name, (1000 + i, 1000 + i))
        self.config.telemetry.most_mb = 1
        self.t.set("always")
        self.begin()
        await self.seconds(12)
        self.assertEqual({"continousScanning_0000_0005_telemetry.csv", "stopScans_0000_0002_telemetry.csv", "continousScanning_0000_0001.csv", "my_telemetry.csv", "continousScanning_0000_0001.txt", NAME}, set(os.listdir(notes)))
        self.assertEqual(3, self.t.sizes()[0])
        self.config.telemetry.most_mb = 0.002  # even this one alone is too much
        await self.seconds(12)
        self.assertEqual({"continousScanning_0000_0001.csv", "my_telemetry.csv", "continousScanning_0000_0001.txt", NAME}, set(os.listdir(notes)))
        self.assertEqual("limit", self.t.stopped)

    async def test_forbidden(self):
        self.t.set("always")
        self.config.telemetry.allowed = False
        self.new()
        self.begin()
        await self.seconds(12)
        self.assertEqual(("never", None, []), (self.t.mode, self.survey["telemetry"], os.listdir(self.root / "usb")))
        self.assertEqual("not_allowed", self.t.set("next")[0])

    async def test_what_the_check_takes_from_it(self):
        Recording(1, seconds=30.0).write(self.root / "usb", "stopScans_0000")
        self.t.set("always")
        self.begin(0, "stopScans_0000")
        one = lambda i, **more: {"lidars": [LidarSample("A", "Mid-360L", round(i * 100_000 / 96), i * 200)], **more}  # noqa: E731
        for i in range(35):
            await self.seconds(1, **one(i, under_voltage=i in (7, 8), lidar_link=i != 20))
        survey, self.survey = {**self.survey, "watched": "none", "problems": []}, None
        await self.seconds(1)
        survey["segments"][0]["last"] = 0
        result, _ = check.check(self.root / "usb", survey)
        self.assertEqual([("look", "under_voltage"), ("look", "lidar_no_power")], [(r["level"], r["code"]) for r in result["reasons"]])
        self.assertIn("for 2.0 s, first at 0:00:08", result["reasons"][0]["text"])
        found = check.read_telemetry(self.root / "usb" / survey["telemetry"])
        self.assertAlmostEqual(34, found["points"][0], 3)
        self.assertAlmostEqual(34 * 100_000 / 96, found["points"][1][0], 0)


class Served(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.service = DemoService(Config(token=TOKEN, switches=str(self.folder), telemetry=Settings(every_s=2)))
        await self.service.open()
        self.usb = pathlib.Path(self.service.config.recordings)
        self.runner = web.AppRunner(build(self.service, TOKEN, self.folder))
        await self.runner.setup()
        socket = listen("127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{socket.getsockname()[1]}/v1/"
        await web.SockSite(self.runner, socket).start()
        self.http = aiohttp.ClientSession(headers={"X-Mandeye-Token": TOKEN})

    async def asyncTearDown(self):
        await self.http.close()
        await self.service.close()
        await self.runner.cleanup()

    async def ask(self, method, path, schema, code=200, **more):
        async with self.http.request(method, self.url + path, **more) as r:
            data = await r.json()
            self.assertEqual(r.status, code, data)
            fits(schema if code == 200 else "Error", data)
            return data

    async def test_off_nothing_more_is_read_or_written(self):
        opened, real = [], builtins.open

        def watched(file, mode="r", *args, **kwargs):
            opened.append((str(file), mode))
            return real(file, mode, *args, **kwargs)

        async def record():
            opened.clear()
            await self.ask("POST", "recording/start", "CommandResult")
            await asyncio.sleep(5.5)
            await self.ask("POST", "recording/stop", "CommandResult")
            await asyncio.sleep(4.5)
            return {f for f, _ in opened if f.startswith("/proc")}, sorted(os.listdir(self.usb / "notes")) if (self.usb / "notes").exists() else [], os.listdir(self.folder)

        self.enterContext(mock.patch("builtins.open", watched))
        with mock.patch.object(self.service._statistics, "ask", side_effect=AssertionError):
            self.assertEqual((set(), [], []), await record())
        self.assertEqual("off", (await self.ask("GET", "telemetry", "Telemetry"))["mode"])
        self.assertEqual([None], [x["telemetry"] for x in (await self.ask("GET", "surveys", "SurveyList"))["surveys"]])
        # and the same check sees it when it is on
        state = await self.ask("PUT", "telemetry", "Telemetry", json={"mode": "next"})
        self.assertEqual(("next", False, 0), (state["mode"], state["writing"], state["files"]))
        read, written, switches = await record()
        self.assertEqual(({"/proc/stat"}, 1, []), (read, len(written), switches))
        self.assertTrue(self.service.status()["safe_to_power_off"])
        newest = (await self.ask("GET", "surveys", "SurveyList"))["surveys"][0]
        self.assertEqual("notes/" + written[0], newest["telemetry"])
        self.assertIn(newest["telemetry"], [f["path"] for f in (await self.ask("GET", f"surveys/{newest['id']}/files", "FileList"))["files"]])  # it is copied with the rest
        state = await self.ask("GET", "telemetry", "Telemetry")
        self.assertEqual(("off", 1, True), (state["mode"], state["files"], state["bytes"] > 500))

    async def test_not_safe_to_switch_off_before_it_is_written(self):
        go_on, real = threading.Event(), self.service.telemetry._write
        self.addCleanup(go_on.set)
        await self.ask("PUT", "telemetry", "Telemetry", json={"mode": "always"})
        await self.ask("POST", "recording/start", "CommandResult")
        self.service.telemetry._write = lambda *a: (go_on.wait(20), real(*a))[1]
        await asyncio.sleep(1.5)
        await self.ask("POST", "recording/stop", "CommandResult")
        for _ in range(300):
            await asyncio.sleep(0.02)
            self.assertFalse(self.service.status()["safe_to_power_off"])
        self.assertEqual("idle", self.service.status()["state"])
        go_on.set()
        await asyncio.sleep(2.5)
        self.assertTrue(self.service.status()["safe_to_power_off"])

    async def test_wrong_questions(self):
        for body in ({}, {"mode": "never"}, {"mode": True}, {"mode": ["off"]}):
            self.assertEqual("bad_mode", (await self.ask("PUT", "telemetry", "Telemetry", 400, json=body))["error"])
        self.service.telemetry.settings.allowed = False
        self.assertEqual("not_allowed", (await self.ask("PUT", "telemetry", "Telemetry", 409, json={"mode": "always"}))["error"])
        self.assertEqual("never", (await self.ask("GET", "telemetry", "Telemetry"))["mode"])

    async def test_a_fault_in_it_does_not_reach_the_alerts(self):
        await self.ask("PUT", "telemetry", "Telemetry", json={"mode": "always"})
        with mock.patch.object(self.service.telemetry, "_row", side_effect=RuntimeError("a mistake")):
            self.assertEqual("accepted", (await self.ask("POST", "recording/start", "CommandResult"))["result"])
            await asyncio.sleep(2.5)
            self.assertEqual("recording", (await self.ask("GET", "status", "Status"))["state"])
        self.assertEqual("not_written", (await self.ask("GET", "telemetry", "Telemetry"))["stopped"])
