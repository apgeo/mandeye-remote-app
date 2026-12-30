import asyncio
import json
import pathlib
import tempfile
import unittest

import aiohttp
from aiohttp import web

from mandeye_gateway.config import Config
from mandeye_gateway.demo import DemoService
from mandeye_gateway.server import build, listen
from schema import check

TOKEN = "0123456789abcdef"


class Server(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.service = DemoService(Config(token=TOKEN))
        await self.service.open()
        page = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        (page / "_expo").mkdir()
        (page / "index.html").write_text("<title>page</title>")
        (page / "_expo/a.js").write_text("1")
        (page / "_expo/a.js.gz").write_bytes(b"compressed")
        self.runner = web.AppRunner(build(self.service, TOKEN, page))
        await self.runner.setup()
        socket = listen("127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{socket.getsockname()[1]}"
        await web.SockSite(self.runner, socket).start()
        self.http = aiohttp.ClientSession(headers={"X-Mandeye-Token": TOKEN})

    async def asyncTearDown(self):
        await self.http.close()
        await self.service.close()
        await self.runner.cleanup()

    async def call(self, method, path, schema=None, code=200, **kwargs):
        async with self.http.request(method, self.url + path, **kwargs) as r:
            self.assertEqual(r.status, code, await r.text())
            data = await r.json()
        if schema:
            check(schema, data)
        return data

    async def test_token(self):
        for headers in ({"X-Mandeye-Token": "wrong"}, {"X-Mandeye-Token": "é"}, {"X-Mandeye-Token": ""}):
            for path in ("/v1/status", "/v1/events", "/v1/nothing"):
                await self.call("GET", path, "Error", 401, headers=headers)

    async def test_page_needs_no_token_but_everything_else_does(self):
        none = {"X-Mandeye-Token": ""}
        async with self.http.get(self.url + "/", headers=none) as r:
            self.assertEqual((r.status, r.content_type, await r.text()), (200, "text/html", "<title>page</title>"))
            port = int(self.url.rsplit(":", 1)[1])
            self.assertIn(f"connect-src 'self' http://127.0.0.1:{port + 1};", r.headers["Content-Security-Policy"])
            self.assertEqual(r.headers["Cache-Control"], "no-cache")
        async with self.http.get(self.url + "/", headers={**none, "Host": "x; script-src *"}) as r:
            self.assertIn("connect-src 'self';", r.headers["Content-Security-Policy"])
        async with self.http.get(self.url + "/_expo/a.js", headers={**none, "Accept-Encoding": "identity"}) as r:
            self.assertEqual((r.status, await r.text()), (200, "1"))
            self.assertIn("immutable", r.headers["Cache-Control"])
        for path in ("/v1/info", "/v1/surveys", "/_expo/", "/_expo/b.js", "/_expo/a.js.gz", "/_expo/%2e%2e/%2e%2e/etc/passwd", "/index.html/../../etc/passwd", "//v1/status"):
            async with self.http.get(self.url + path, headers=none) as r:
                self.assertEqual(r.status, 401, path)
        async with self.http.post(self.url + "/", headers=none) as r:
            self.assertEqual(r.status, 401)

    async def test_stop_right_after_start(self):
        real, refused = self.service.controller.command, []

        async def refuses_while_starting(name):
            if name == "stop" and len(refused) < 3:
                refused.append(name)
                return self.answer
            return await real(name)

        self.service.controller.command = refuses_while_starting
        for self.answer in (False, None):  # a controller that tells, and one that does not
            refused.clear()
            self.assertEqual((await self.call("POST", "/v1/recording/start", "CommandResult"))["result"], "accepted")
            self.assertEqual((await self.call("POST", "/v1/recording/stop", "CommandResult"))["result"], "accepted")
            self.assertEqual(len(refused), 3)
            await asyncio.sleep(2.5)

    async def test_recording_with_events_and_failure(self):
        await self.call("GET", "/v1/info", "Info")
        events, streaming = [], asyncio.Event()

        async def follow():
            async with self.http.get(self.url + "/v1/events", timeout=aiohttp.ClientTimeout(total=None)) as r:
                kind = None
                async for line in r.content:
                    text = line.decode().strip()
                    if text.startswith("event:"):
                        kind = text[7:]
                    elif text.startswith("data:"):
                        events.append((kind, json.loads(text[6:])))
                        streaming.set()

        task = asyncio.create_task(follow())
        await asyncio.wait_for(streaming.wait(), 3)
        self.assertEqual(events[0][0], "status")
        rejected = await self.call("POST", "/v1/recording/stop", "CommandResult")
        self.assertEqual((rejected["result"], rejected["reason"]), ("rejected", "not_recording"))
        self.assertEqual((await self.call("POST", "/v1/recording/start", "CommandResult", json={"name": "fault"}))["result"], "accepted")
        self.assertEqual((await self.call("POST", "/v1/recording/start", "CommandResult"))["reason"], "not_idle")
        status = await self.call("GET", "/v1/status", "Status")
        self.assertEqual((status["state"], status["recording"]["survey_name"], status["safe_to_power_off"]), ("recording", "fault", False))
        await asyncio.sleep(12.5)
        self.assertEqual((await self.call("GET", "/v1/status", "Status"))["health"], "critical")
        self.assertEqual((await self.call("POST", "/v1/recording/stop", "CommandResult"))["result"], "accepted")
        await asyncio.sleep(4)
        survey, = (await self.call("GET", "/v1/surveys", "SurveyList"))["surveys"]
        renamed = await self.call("PUT", "/v1/surveys/" + survey["id"], "Survey", json={"name": "Höhle 1"})
        self.assertEqual((renamed["name"], renamed["files"]), ("Höhle 1", 1))
        await self.call("PUT", "/v1/surveys/none", "Error", 404, json={"name": "x"})
        details = await self.call("PUT", "/v1/surveys/" + survey["id"], "Survey", json={"project": "P", "note": "n"})
        self.assertEqual((details["name"], details["project"], details["note"]), ("Höhle 1", "P", "n"))
        for given in ({"expected_name": None}, {"expected_name": "Other"}):
            refused = await self.call("PUT", "/v1/surveys/" + survey["id"], "Error", 409, json={"name": "Lake", **given})
            self.assertEqual(refused["error"], "renamed")
        await self.call("PUT", "/v1/surveys/" + survey["id"], "Error", 400, json={"name": "Lake", "expected_name": 5})
        self.assertEqual((await self.call("GET", "/v1/surveys", "SurveyList"))["surveys"][0]["name"], "Höhle 1")
        lake = await self.call("PUT", "/v1/surveys/" + survey["id"], "Survey", json={"name": "Lake", "expected_name": " Höhle 1"})
        self.assertEqual(lake["name"], "Lake")
        cut = await self.call("PUT", "/v1/surveys/" + survey["id"], "Survey", data=b'{"team": "A\\ud83d"}')
        self.assertEqual(cut["team"], "A?")
        mark = f"/v1/surveys/{survey['id']}/marks/"
        marked = await self.call("PUT", mark + "a-1", "Survey", json={"kind": "Station", "at_s": 3, "place": [1, 2, 3]})
        self.assertEqual((marked["marks"][0]["kind"], marked["marks"][0]["folder"]), ("Station", "continousScanning_0000"))
        for bad in ({}, {"kind": " "}, {"kind": "x" * 41}, {"kind": "x", "at_s": -1}, {"kind": "x", "at_s": True}, {"kind": "x", "place": [1, 2]},
                    {"kind": "x", "text": "x" * 501}, {"kind": "x", "place": [1, 2, "3"]}):
            await self.call("PUT", mark + "a-1", "Error", 400, json=bad)
        await self.call("PUT", "/v1/surveys/none/marks/a", "Error", 404, json={"kind": "x"})
        self.assertEqual((await self.call("DELETE", mark + "a-1", "Survey"))["marks"], [])
        for bad in ({"json": {}}, {"json": {"name": 5}}, {"json": {"name": "x" * 101}}, {"data": b"{"}):
            await self.call("PUT", "/v1/surveys/" + survey["id"], "Error", 400, **bad)
        task.cancel()
        self.assertTrue((await self.call("GET", "/v1/status", "Status"))["safe_to_power_off"])
        for kind, data in events:
            check("Status" if kind == "status" else "Alert", data)
        self.assertEqual({d["code"] for k, d in events if k == "alert"}, {"save_failed"})
        self.assertEqual({d["code"] for k, d in events if k == "cleared"}, {"save_failed"})
