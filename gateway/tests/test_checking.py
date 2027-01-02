import asyncio
import json
import os
import shutil
import sys
import tempfile
import unittest
import unittest.mock

import aiohttp
from aiohttp import web

from made import Recording
from mandeye_gateway import checking
from mandeye_gateway.config import Config
from mandeye_gateway.demo import DemoService
from mandeye_gateway.server import build, listen
from schema import check as fits

TOKEN = "0123456789abcdef"
SLOW = (sys.executable, "-c", "import sys, time; sys.stdin.read(); print('{\"share\": 0.25}', flush=True); time.sleep(60)")


class Served(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.service = DemoService(Config(token=TOKEN))
        await self.service.open()
        self.usb = self.service.config.recordings
        self.addCleanup(shutil.rmtree, self.usb, True)
        Recording(30).write(self.usb, "continousScanning_0007")
        bad = Recording(30)
        bad.silence(11, 6)
        bad.write(self.usb, "continousScanning_0008")
        self.runner = web.AppRunner(build(self.service, TOKEN))
        await self.runner.setup()
        socket = listen("127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{socket.getsockname()[1]}/v1/"
        await web.SockSite(self.runner, socket).start()
        self.http = aiohttp.ClientSession(headers={"X-Mandeye-Token": TOKEN})

    async def asyncTearDown(self):
        await self.http.close()
        await self.service.close()
        await self.runner.cleanup()

    async def ask(self, survey, code=200, **params):
        async with self.http.get(f"{self.url}surveys/{survey}/check", params=params) as r:
            data = await r.json()
            self.assertEqual(r.status, code, data)
            fits("RecordingCheck" if code == 200 else "Error", data)
            return data

    async def result(self, survey):
        for _ in range(200):
            found = await self.ask(survey)
            if found["state"] == "done":
                return found
            await asyncio.sleep(0.05)
        self.fail("it does not end")

    async def record(self, on):
        async with self.http.post(self.url + ("recording/start" if on else "recording/stop")) as r:
            self.assertEqual("accepted", (await r.json())["result"])

    async def test_good_and_bad(self):
        before = sorted(os.walk(self.usb))
        self.assertEqual("good", (await self.result("continousScanning_0007-0"))["verdict"])
        found = await self.result("continousScanning_0008-0")
        self.assertEqual(("bad", "points_missing", 11), (found["verdict"], found["reasons"][0]["code"], found["reasons"][0]["file"]))
        self.assertEqual(before, sorted(os.walk(self.usb)))  # nothing is written
        self.service.checking._command = ("false",)
        self.assertEqual("good", (await self.ask("continousScanning_0007-0"))["verdict"])  # not calculated again
        self.assertEqual("not_found", (await self.ask("continousScanning_0009-0", 404))["error"])

    async def test_not_while_recording(self):
        await self.record(True)
        self.assertEqual("recording", (await self.ask("continousScanning_0007-0", 409))["error"])
        self.assertIsNone(self.service.checking._job)

    async def test_a_recording_that_begins_ends_it(self):
        self.service.checking._command = SLOW
        await self.ask("continousScanning_0007-0")
        await asyncio.sleep(0.5)
        self.assertEqual(0.25, (await self.ask("continousScanning_0007-0"))["share"])
        self.assertEqual("busy", (await self.ask("continousScanning_0008-0", 503))["error"])
        job = self.service.checking._job
        await self.record(True)
        await asyncio.wait_for(job.task, 1.5)
        self.assertEqual("recording", (await self.ask("continousScanning_0007-0", 409))["error"])
        await self.record(False)
        while self.service._may_record():
            await asyncio.sleep(0.1)
        self.assertEqual("running", (await self.ask("continousScanning_0007-0"))["state"])  # it is over, so nothing is refused any more

    async def test_not_while_the_scanner_starts(self):
        self.service.controller.state = "starting"
        await self.service.tick()
        self.assertEqual("recording", (await self.ask("continousScanning_0007-0", 409))["error"])

    async def test_a_problem_that_is_noticed_later(self):
        """It is still the same check, but the result is one with this problem"""
        survey = {**self.service.tracker.one("continousScanning_0007-0")}
        with unittest.mock.patch.object(self.service.tracker, "one", lambda _: survey):
            await self.ask("x")
            survey["problems"] = [{"code": "under_voltage", "severity": "warning", "lidar": None, "at_s": 1.0, "lasted_s": 2.0}]
            self.assertIn("under_voltage", [r["code"] for r in (await self.result("x"))["reasons"]])

    async def test_again(self):
        await self.result("continousScanning_0007-0")
        os.truncate(os.path.join(self.usb, "continousScanning_0007", "lidar0003.laz"), 0)
        self.assertEqual("good", (await self.result("continousScanning_0007-0"))["verdict"])
        self.assertEqual("running", (await self.ask("continousScanning_0007-0", again="true"))["state"])
        self.assertEqual("bad", (await self.result("continousScanning_0007-0"))["verdict"])

    async def test_what_the_stick_did_not_give_is_not_kept(self):
        count = os.path.join(self.usb, "count")
        self.service.checking._command = (sys.executable, "-c", f"import json, sys; sys.stdin.read(); open({count!r}, 'a').write('x'); print(json.dumps({{'result': {{'verdict': 'look', 'text': '', 'reasons': [], 'values': {{}}}}, 'keep': False}}))")
        for times in (1, 2):
            self.assertEqual("look", (await self.result("continousScanning_0007-0"))["verdict"])
            self.assertEqual(times, os.path.getsize(count))

    async def test_another_stick(self):
        self.service.tracker.store._device = lambda: 4711
        self.service.tracker.store.device = 4711
        await self.ask("continousScanning_0007-0")
        await asyncio.wait_for(self.service.checking._job.task, 10)
        self.assertIn("USB stick", (await self.ask("continousScanning_0007-0", 503))["message"])

    async def test_too_much_for_the_memory(self):
        with open(os.path.join(self.usb, "continousScanning_0007", "imu0003.csv"), "wb") as f:
            f.truncate(400_000_000)
        await self.ask("continousScanning_0007-0")
        await asyncio.wait_for(self.service.checking._job.task, 20)
        self.assertEqual("failed", (await self.ask("continousScanning_0007-0", 503))["error"])
        self.assertEqual("bad", (await self.result("continousScanning_0008-0"))["verdict"])

    async def test_nobody_waits_any_more(self):
        self.enterContext(unittest.mock.patch.object(checking, "LEFT_S", 1.0))
        self.service.checking._command = SLOW
        await self.ask("continousScanning_0007-0")
        await asyncio.wait_for(self.service.checking._job.task, 3)

    async def test_it_fails(self):
        for command in (("false",), ("/no/such/program",), (sys.executable, "-c", "print('nonsense')")):
            self.service.checking._command = command
            await self.ask("continousScanning_0007-0")
            await asyncio.wait_for(self.service.checking._job.task, 5)
            self.assertEqual("failed", (await self.ask("continousScanning_0007-0", 503))["error"])
        self.service.checking._command = checking.Checking(None)._command
        self.assertEqual("good", (await self.result("continousScanning_0007-0"))["verdict"])  # and then it may be tried again

    async def test_it_has_the_lowest_priority(self):
        self.service.checking._command = (*checking.QUIET, sys.executable, "-c", "import json, os, sys; sys.stdin.read(); print(json.dumps({'result': {'verdict': 'good', 'text': str(os.nice(0)), 'reasons': [], 'values': {}}, 'keep': True}))")
        self.assertEqual("19", (await self.result("continousScanning_0007-0"))["text"])
        json.dumps(self.service.info())
