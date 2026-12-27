import asyncio
import json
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
        self.runner = web.AppRunner(build(self.service, TOKEN))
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
        renamed = await self.call("PATCH", "/v1/surveys/" + survey["id"], "Survey", json={"name": "Höhle 1"})
        self.assertEqual((renamed["name"], renamed["files"]), ("Höhle 1", 1))
        await self.call("PATCH", "/v1/surveys/none", "Error", 404, json={"name": "x"})
        for bad in ({"json": {}}, {"json": {"name": 5}}, {"json": {"name": "x" * 101}}, {"data": b"{"}):
            await self.call("PATCH", "/v1/surveys/" + survey["id"], "Error", 400, **bad)
        task.cancel()
        self.assertTrue((await self.call("GET", "/v1/status", "Status"))["safe_to_power_off"])
        for kind, data in events:
            check("Status" if kind == "status" else "Alert", data)
        self.assertEqual({d["code"] for k, d in events if k == "alert"}, {"save_failed"})
        self.assertEqual({d["code"] for k, d in events if k == "cleared"}, {"save_failed"})
