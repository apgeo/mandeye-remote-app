"""Connection to mandeye_controller."""
import asyncio
import json
import time

import aiohttp
import zmq
import zmq.asyncio

from .sample import Sample, parse_status
from .states import app_state

PATHS = {"start": "/trig/start_bag", "stop": "/trig/stop_bag", "still": "/trig/stopscan", "wake": "/trig/wake_lidar", "buzzer": "/trig/reload_buzzer"}


def sound(status):
    return {"enabled": bool(status["buzzer"]), "volume": int(status["buzzer_volume"]), "interval_s": int(status["buzzer_interval_s"])}


class Controller:
    def __init__(self, config):
        self.config = config
        self.capabilities = None  # None: not asked yet; {}: original controller
        self.folders = {}
        self._mode = None
        self._mode_at = 0.0
        self._session = None
        self._zmq_task = None

    async def open(self):
        self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=3))
        self._zmq_task = asyncio.create_task(self._listen())

    async def close(self):
        self._zmq_task.cancel()
        await self._session.close()

    async def _listen(self):
        """State, folders and time, sent once per second by every controller version, under its own lock."""
        socket = zmq.asyncio.Context.instance().socket(zmq.SUB)
        socket.setsockopt(zmq.LINGER, 0)
        socket.setsockopt(zmq.SUBSCRIBE, b"")
        socket.connect(self.config.controller_zmq)
        try:
            while True:
                try:
                    message = json.loads(await socket.recv())
                except ValueError:
                    continue
                if isinstance(message, dict) and "mode" in message:
                    self._mode, self._mode_at = message["mode"], time.monotonic()
                    self.folders = {kind: message[key] for kind, key in
                                    (("continuous", "continousScanDirectory"), ("still", "stopScanDirectory")) if message.get(key)}
        finally:
            socket.close()

    async def _get(self, path):
        async with self._session.get(self.config.controller_url + path) as response:
            return await response.text()

    async def _ask_capabilities(self):
        # The original controller answers unknown paths with its web page, without touching shared data.
        text = await self._get("/json/capabilities")
        try:
            found = json.loads(text)
            self.capabilities = found if isinstance(found, dict) else {}
        except ValueError:
            self.capabilities = {}

    @property
    def features(self):
        return list((self.capabilities or {}).get("features", []))

    @property
    def may_poll(self):
        if self.config.status_polling == "auto":
            return "status-locking" in self.features
        return self.config.status_polling == "always"

    async def read(self) -> Sample:
        try:
            if self.capabilities is None:
                await self._ask_capabilities()
            if self.may_poll:
                sample = parse_status(json.loads(await self._get("/json/status")))
            else:
                fresh = time.monotonic() - self._mode_at < 4
                sample = Sample(state=app_state(self._mode) if fresh else "offline", limited=True)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, AttributeError):
            self.capabilities = None  # another version may have been installed
            sample = Sample()
        if sample.state in ("offline", "starting"):
            self.folders = {}
        sample.folders = dict(self.folders)
        return sample

    async def buzzer(self):
        """What counts now. KeyError, TypeError, ValueError: this recorder does not tell"""
        return sound(json.loads(await self._get("/json/status")))

    async def command(self, name):
        """@return True or False from a controller that tells, None from one that does not"""
        text = await self._get(PATHS[name])
        try:
            return bool(json.loads(text)["accepted"])
        except (ValueError, KeyError, TypeError):
            return None
