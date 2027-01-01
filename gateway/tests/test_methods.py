"""Which method calculates the map on the scanner: the choice, its interface, and the two programs."""
import asyncio
import os
import pathlib
import stat
import struct
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import aiohttp
from aiohttp import web
from mandeye_gateway import config, live
from mandeye_gateway.chunks import Chunks
from mandeye_gateway.config import Config
from mandeye_gateway.demo import DemoService
from mandeye_gateway.methods import HDMAPPING, Methods, RKO
from mandeye_gateway.server import build, listen
from schema import check
from test_live import points, udp

TOKEN = "t" * 16
WRITE = "import struct,sys,time;w=sys.stdout.buffer.write;pose=lambda n:b'MPP1'+struct.pack('<IQII8f',48,n*10**9,1,0,n,0,0,0,0,0,1,n);"
RKO_SAYS = WRITE + "w(b'MPX1'+bytes(4)+pose(7));sys.stdout.flush();time.sleep(60)"
# one pose for every chunk, with its number
STEP1_SAYS = WRITE + """w(b'MPX1'+bytes(4));sys.stdout.flush()
while h:=sys.stdin.buffer.read(8):
    m=h+sys.stdin.buffer.read(struct.unpack('<4sI',h)[1]);w(pose(100+struct.unpack_from('<I',m,12)[0]));sys.stdout.flush()"""


class Folder(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.program = self.folder / "program"
        self.methods = Methods(str(self.folder), str(self.program))

    def write(self, text, first=f"#!{sys.executable}"):
        self.program.write_text(f"{first}\n{text}\n")
        self.program.chmod(self.program.stat().st_mode | stat.S_IXUSR)


class Choice(Folder):
    def test_hdmapping_is_the_default_and_the_choice_is_kept(self):
        self.write("")
        self.assertEqual(self.methods.state(), {"method": HDMAPPING, "methods": [HDMAPPING, RKO]})
        for method in (RKO, RKO, HDMAPPING, HDMAPPING, RKO):
            self.methods.set(method)
            self.assertEqual(Methods(str(self.folder), str(self.program)).chosen(), method)  # also for the other process

    def test_without_the_program(self):
        self.assertEqual(self.methods.state(), {"method": RKO, "methods": [RKO]})
        self.assertEqual(Methods("", "/no/such").chosen(), RKO)
        self.write("")
        self.assertEqual((Methods("", str(self.program)).chosen(), Methods("", str(self.program)).can_choose()), (HDMAPPING, False))


class Interface(Folder):
    async def serve(self, folder):
        service = DemoService(Config(token=TOKEN, switches=folder, map=config.Map(program=str(self.program))))
        await service.open()
        self.addAsyncCleanup(service.close)
        runner = web.AppRunner(build(service, TOKEN, self.folder))
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        socket = listen("127.0.0.1", 0)
        await web.SockSite(runner, socket).start()
        http = aiohttp.ClientSession(f"http://127.0.0.1:{socket.getsockname()[1]}", headers={"X-Mandeye-Token": TOKEN})
        self.addAsyncCleanup(http.close)

        async def ask(code=200, schema="MapMethod", path="/v1/map-method", method="GET", **more):
            async with http.request(method, path, **more) as r:
                data = await r.json()
                self.assertEqual(r.status, code, data)
                check(schema if code == 200 else "Error", data)
                return data
        return ask

    async def test_choosing(self):
        self.write("")
        ask = await self.serve(str(self.folder))
        self.assertIn("map-method", (await ask(schema="Info", path="/v1/info"))["can"])
        self.assertEqual((await ask())["method"], HDMAPPING)
        self.assertEqual((await ask(method="PUT", json={"method": RKO}))["method"], RKO)
        self.assertEqual(((await ask())["method"], self.methods.chosen()), (RKO, RKO))
        for wrong in ({"method": "slam"}, {}, {"method": None}, {"method": ["rko"]}):
            self.assertEqual((await ask(400, method="PUT", json=wrong))["error"], "bad_method")
        await ask(401, method="PUT", json={"method": HDMAPPING}, headers={"X-Mandeye-Token": "x" * 16})
        self.assertEqual(self.methods.chosen(), RKO)
        with mock.patch("os.unlink", side_effect=OSError):
            self.assertEqual((await ask(503, method="PUT", json={"method": HDMAPPING}))["error"], "not_saved")
        self.assertEqual((await ask())["method"], RKO)
        self.program.unlink()
        self.assertEqual((await ask(400, method="PUT", json={"method": HDMAPPING}))["error"], "bad_method")

    async def test_nothing_to_choose_where_it_cannot_be_kept(self):
        self.write("")
        ask = await self.serve("")
        self.assertNotIn("map-method", (await ask(schema="Info", path="/v1/info"))["can"])
        await ask(503, method="PUT", json={"method": RKO})


class Source:
    """Packets of a lidar that stands still, as live.Live hands them on"""

    def __init__(self):
        self.taps, self.sent = [], 0

    def tap(self, function):
        self.taps.append(function)

    def untap(self, function):
        self.taps.remove(function)

    def send(self, seconds):
        for _ in range(round(seconds * 200)):
            when = self.sent * 5_000_000
            for data in (udp(live.IMU_PORT, 0, 0, 1, struct.pack("<6f", 0, 0, 0, 0, 0, 1)), points(self.sent % 65536)):
                data = bytearray(data)
                struct.pack_into("<Q", data, 28 + 28, when)
                for tap in list(self.taps):
                    tap(bytes(data))
            self.sent += 1


class Programs(Folder):
    def map(self, chunks=None):
        self.source = Source()
        self.chunks = Chunks(self.source, config.Chunks())
        m = live.Map(methods=self.methods, chunks=chunks or (lambda: self.chunks))
        m.command = (sys.executable, "-c", RKO_SAYS)
        self.addAsyncCleanup(m.end)
        return m

    @staticmethod
    async def until(condition):
        async with asyncio.timeout(10):
            while not condition():
                await asyncio.sleep(0.01)

    async def test_hdmapping_gets_the_chunks(self):
        self.write(STEP1_SAYS)
        m = self.map()
        await m.add(asyncio.Queue(), False, True)
        await self.until(lambda: self.source.taps)
        self.source.send(3)
        await self.until(lambda: m.pose)
        self.assertEqual(m.method, HDMAPPING)
        await self.until(lambda: struct.unpack_from("<f", m.pose, 24)[0] >= 100 + self.chunks.chunker.number - 1)
        self.assertGreater(self.chunks.chunker.number, 25)
        child = m.child
        await m.end()
        await asyncio.sleep(0)
        self.assertEqual((self.chunks.wishes, child.returncode is None), ([], False))

    async def test_another_choice_begins_a_new_map_and_every_phone_hears_of_it(self):
        self.write(STEP1_SAYS)
        m = self.map()
        phone = asyncio.Queue()
        await m.add(phone, False, True)
        number, child = m.number, m.child
        await m.look()
        self.assertIs(m.child, child)
        self.methods.set(RKO)
        await m.look()
        self.assertIsNotNone(child.returncode)
        await self.until(lambda: m.pose)
        self.assertEqual((m.method, struct.unpack_from("<f", m.pose, 24)[0]), (RKO, 7))
        self.assertNotEqual(m.number, number)
        got = b"".join(phone.get_nowait() for _ in range(phone.qsize()))
        self.assertIn(b"MPX2" + struct.pack("<III", 8, m.number, 0), got)
        self.assertEqual(self.chunks.wishes, [])
        self.methods.set(HDMAPPING)
        await m.look()
        self.assertEqual((m.method, m.pose), (HDMAPPING, b""))
        await m.end()
        self.methods.set(RKO)
        await m.look()  # nobody wants a map: nothing starts
        self.assertIsNone(m.task)

    async def test_what_cannot_run_is_replaced(self):
        def missing():
            raise ImportError("numpy")
        for what, text, first, chunks in (("fails at once", "sys.exit(3)", f"#!{sys.executable}", None), ("another processor", "", "\x7fELF", None),
                                          ("no such interpreter", "", "#!/no/such/thing", None), ("no numpy", STEP1_SAYS, f"#!{sys.executable}", missing)):
            with self.subTest(what), self.assertLogs(level="WARNING") as said:
                self.write(text, first)
                m = self.map(chunks)
                phone = asyncio.Queue()
                await m.add(phone, False, True)
                await self.until(lambda: m.pose)
                self.assertEqual((m.method, struct.unpack_from("<f", m.pose, 24)[0]), (RKO, 7))
                self.assertIn("RKO-LIO is used", said.output[0])
                child = m.child
                await m.look()  # not tried again and again
                self.assertIs(m.child, child)
                self.assertNotIn(None, [phone.get_nowait() for _ in range(phone.qsize())])
                await m.end()

    async def test_when_it_breaks_off_later_the_phone_begins_again_with_it(self):
        self.write(WRITE + "w(b'MPX1'+bytes(4)+pose(1));sys.stdout.flush()")
        m = self.map()
        phone = asyncio.Queue()
        with self.assertLogs(level="WARNING"):
            await m.add(phone, False, True)
            async with asyncio.timeout(10):
                while await phone.get() is not None:
                    pass
        self.assertEqual((m.method, m.unfit, m.wanted()), (HDMAPPING, False, HDMAPPING))

    async def test_a_map_that_begins_again_by_itself_keeps_nothing_of_the_old_one(self):
        m = live.Map()
        m.command = (sys.executable, "-c", WRITE + "w(pose(1)+b'MPM1'+struct.pack('<I',8)+bytes(8)+b'MPX1'+bytes(4)+pose(2));sys.stdout.flush();time.sleep(60)")
        self.addAsyncCleanup(m.end)
        await m.add(asyncio.Queue(), False, True)
        await self.until(lambda: m.pose and struct.unpack_from("<f", m.pose, 24)[0] == 2)
        self.assertEqual((m.points, len(m.path)), ([], 1))

    async def test_all_get_the_most_points_that_anybody_wants(self):
        chunks = Chunks(Source(), SimpleNamespace(keep_s=10, keep_mb=1, linger_s=100))
        now = lambda: (chunks.chunker.cell, chunks.chunker.samples)  # noqa: E731
        chunks.begin(0.1, 20)
        chunks.begin(0.3, 20)
        self.assertEqual(now(), (0.1, 20))
        chunks.begin(0.05, 20)
        self.assertEqual(now(), (0.05, 20))
        chunks.leave(0.05, 20)
        chunks.leave(0.1, 20)
        self.assertEqual(now(), (0.3, 20))
        chunks.leave(0.3, 20)
        self.assertIsNotNone(chunks.ending)
        chunks.end()

    @unittest.skipUnless(os.environ.get("MANDEYE_ODOMETRY"), "MANDEYE_ODOMETRY is not set to the program of odometry/")
    async def test_the_real_program(self):
        self.methods.program = os.environ["MANDEYE_ODOMETRY"]
        m = self.map()
        await m.add(asyncio.Queue(), False, True)
        await self.until(lambda: m.pose)  # says that it waits, also without a lidar
        self.assertEqual((m.method, len(m.pose), struct.unpack_from("<I", m.pose, 16)[0]), (HDMAPPING, 56, 0))
        self.source.send(3)
        await self.until(lambda: struct.unpack_from("<Q", m.pose, 8)[0] > 2_000_000_000)
        self.assertEqual(m.method, HDMAPPING)


if __name__ == "__main__":
    unittest.main()
