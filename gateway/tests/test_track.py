import asyncio
import struct
import sys
import tracemalloc
import unittest
from unittest import mock

import aiohttp
import numpy as np
from aiohttp import web

from mandeye_gateway import live, spread, track
from mandeye_gateway.track import FOLLOWING, LOST, Packets, Tracker
from test_live import udp


RANKS = [0, 228, 0, 50, 21, 17, 29]


def room(n, seed, place=(0, 0, 0)):
    """Points on the walls of an uneven room, seen from `place`."""
    rng = np.random.default_rng(seed)
    ray = rng.normal(size=(n, 3))
    ray /= np.linalg.norm(ray, axis=1)[:, None]
    wall = np.where(ray > 0, [3.0, 2.0, 1.5], [-2.0, -2.5, -1.0]) - place
    return ray * (wall / ray).min(axis=1)[:, None]


class Trajectory(unittest.TestCase):
    def setUp(self):
        self.out = []
        self.tracker = Tracker(self.out.append)
        self.t = 0

    def run_scans(self, count, step=(0, 0, 0), **kw):
        for i in range(count):
            self.t += 100_000_000
            when = self.t + np.arange(3000) * 33_000
            motion = np.array([[self.t + k * 5_000_000, 0, 0, 0, 0, 0, 1] for k in range(20)], float)
            self.place = np.array(step) * i
            self.tracker.scan(room(3000, self.t % 1000003, self.place), when, motion)

    def poses(self):
        return [struct.unpack_from("<QII8f", m, 8) for m in self.out if m[:4] == b"MPP1"]

    def test_moving_scanner_is_followed(self):
        self.run_scans(5)
        self.run_scans(30, step=(0.03, 0, 0))
        last = self.poses()[-1]
        self.assertEqual(last[1:3], (FOLLOWING, 0))
        np.testing.assert_allclose(last[3:6], (0.87, 0, 0), atol=0.05)
        np.testing.assert_allclose(last[6:10], (0, 0, 0, 1), atol=0.03)
        self.assertGreater(sum(len(m) for m in self.out if m[:4] == b"MPM1"), 8 * 2000)

    def test_long_gap_is_reported_and_the_way_goes_on(self):
        self.run_scans(6)
        self.t += 3_000_000_000
        self.run_scans(6)
        self.assertEqual(self.poses()[-1][1:3], (LOST, 1))
        self.run_scans(45)
        self.assertEqual(self.poses()[-1][1:3], (FOLLOWING, 1))
        np.testing.assert_allclose(self.poses()[-1][3:6], (0, 0, 0), atol=0.05)

    def test_nothing_in_view_does_not_end_it(self):
        self.run_scans(4)
        self.t += 100_000_000
        self.tracker.scan(np.zeros((3000, 3)), self.t + np.arange(3000), np.empty((0, 7)))
        self.run_scans(3)
        self.assertIn(self.poses()[-1][1], (FOLLOWING, LOST))

    def points(self):
        """All points sent, in cm"""
        out = []
        for m in self.out:
            if m[:4] in (b"MPM1", b"MPM2"):
                head = 8 if m[:4] == b"MPM1" else 20
                place = struct.unpack_from("<3i", m, 8) if head == 20 else (0, 0, 0)
                out.append(np.frombuffer(m, "<i2", offset=head).reshape(-1, 4)[:, :3] + np.array(place))
        return np.concatenate(out)

    def test_rank_is_that_of_the_apps(self):  # the same numbers in tiles.test.ts and MapTilesTest.kt
        places = [[0, 0, 0], [8, 0, 0], [7, 7, 7], [-1, -1, -1], [100, -250, 30], [31999, -32000, 5], [123456, -98765, 4321]]
        self.assertEqual(spread.rank(np.array(places)).tolist(), RANKS)
        many = spread.rank(np.random.default_rng(1).integers(-30000, 30000, (100_000, 3)))
        self.assertLess(np.abs(np.bincount(many, minlength=256) - 390).max(), 120)

    def test_points_far_from_the_origin_are_sent(self):
        far = np.array([[1.0, 2, 3], [319.99, 0, 0], [320.0, 0, 0], [-2500.5, 1300.25, -40]])
        self.tracker.show(far)
        self.assertEqual([m[:4] for m in self.out[1:]], [b"MPM1", b"MPM2", b"MPM2"])
        self.assertEqual(sorted(self.points().tolist()), sorted(np.round(far * 100).astype(int).tolist()))

    def test_large_map_is_thinned_evenly(self):
        self.tracker = Tracker(self.out.append, most=20_000)
        self.out.clear()
        corridor = np.random.default_rng(2).uniform((0, 0, 0), (900, 2, 2), (300_000, 3))
        for part in np.array_split(corridor[np.argsort(corridor[:, 0])], 60):
            self.tracker.show(part)
        steps = [m[8] for m in self.out if m[:4] == b"MPS1"]
        self.assertEqual(steps, list(range(1, len(steps) + 1)))
        self.assertGreater(len(steps), 1)
        self.out = [spread.thin(m, steps[-1]) for m in self.out if m[:3] == b"MPM"]
        points = self.points()
        self.assertTrue(9_000 < len(points) <= 20_000, len(points))
        per_100_m = np.histogram(points[:, 0], 9, (0, 90_000))[0]
        self.assertLess(per_100_m.max(), 1.3 * per_100_m.min(), per_100_m)

    def test_points_given_up_leave_room_for_new_ones(self):
        """What the map no longer has must not hide other places of the same number in the table"""
        self.tracker = Tracker(self.out.append, most=20_000)
        for part in np.array_split(np.random.default_rng(2).uniform((0, 0, 0), (900, 2, 2), (300_000, 3)), 60):
            self.tracker.show(part)
        self.assertGreater(self.tracker.step, 1)
        self.assertLess(np.count_nonzero(self.tracker.seen), 20_000)

    def test_quaternion_is_that_of_the_matrix(self):
        for axis, angle in (((1, 0, 0), 0.4), ((0, 0, 1), -2.9), ((0.6, 0, 0.8), 1.7)):
            k = np.cross(np.eye(3), np.array(axis))
            m = np.eye(3) + np.sin(angle) * k + (1 - np.cos(angle)) * k @ k
            q, want = np.array(track.quaternion(m)), np.array([*(np.array(axis) * np.sin(angle / 2)), np.cos(angle / 2)])
            self.assertAlmostEqual(abs(q @ want), 1, 6)

    def test_packets_become_scans(self):
        seen = []
        p = Packets(type("T", (), {"scan": lambda self, *a: seen.append(a)})())
        for i in range(250):
            body = struct.pack("<iiiBB", 1000 + i, 2000, -500, 1, 0) * 96
            data = bytearray(udp(live.POINT_PORT, 1, i, 96, body))
            struct.pack_into("<Q", data, 28 + 28, 10_000_000_000 + i * 960_000)
            p.add(bytes(data))
            motion = bytearray(udp(live.IMU_PORT, 0, i, 1, struct.pack("<6f", 0, 0, 0, 0, 0, 1)))
            struct.pack_into("<Q", motion, 28 + 28, 10_000_000_000 + i * 960_000)
            p.add(bytes(motion))
        self.assertEqual(len(seen), 2)
        points, times, motion = seen[0]
        self.assertAlmostEqual(points[0][0], 1.0)
        self.assertTrue((np.diff(times) >= 0).all() and times[-1] - times[0] < 110_000_000)
        self.assertGreater(len(motion), 90)

    def test_phone_that_comes_later_gets_the_whole_map(self):
        pose = lambda n: "b'MPP1'+struct.pack('<IQII8f',48,%d*10**9,1,0,%d,0,0,0,0,0,1,%d)" % (n, n, n)  # noqa: E731
        code = "import sys,struct,time;w=sys.stdout.buffer.write;" + "".join(f"w({pose(n)});w(b'MPM1'+struct.pack('<I',8)+bytes(8));" for n in range(700)) + "sys.stdout.flush();time.sleep(9)"

        async def main():
            m = live.Map()
            m.command = (sys.executable, "-c", code)
            first, second = asyncio.Queue(), asyncio.Queue()
            await m.add(first, False)
            while len(m.path) < 700 or sum(len(x) - 8 for x in m.points) < 5600:
                await asyncio.sleep(0.02)
            m.remove(first)
            await m.add(second, False)
            data, got = b"".join(second.get_nowait() for _ in range(second.qsize())), []
            while data:
                size = 8 + struct.unpack_from("<I", data, 4)[0]
                got.append(data[:size])
                data = data[size:]
            self.assertEqual(got[0][:4], b"MPX1")
            self.assertEqual(sum(g[:4] == b"MPP1" for g in got), 701)
            self.assertEqual(sum(len(g) - 8 for g in got if g[:4] == b"MPM1"), 5600)
            child = m.child
            await asyncio.gather(*(m.add(asyncio.Queue(), False) for _ in range(3)))
            self.assertIs(m.child, child)
            await m.end()
            self.assertIsNotNone(child.returncode)

        asyncio.run(asyncio.wait_for(main(), 20))

    def test_only_a_phone_that_knows_large_maps_is_told_about_them(self):
        near = b"MPM1" + struct.pack("<I", 800) + np.arange(400, dtype="<i2").tobytes()
        far = b"MPM2" + struct.pack("<I3i", 812, 40000, 0, 0) + np.arange(400, dtype="<i2").tobytes()
        code = f"import sys,time;w=sys.stdout.buffer.write;w({near!r}+{far!r}+b'MPS1'+bytes([4,0,0,0,1,0,0,0])+{near!r});sys.stdout.flush();time.sleep(9)"

        def kinds(queue, told=None):
            out = []
            while not queue.empty():
                data = queue.get_nowait()
                while data:
                    size = 8 + struct.unpack_from("<I", data, 4)[0]
                    if told is not None and data[:4] == b"MPX2":
                        told.append(struct.unpack_from("<I", data, 12)[0])
                    out.append((data[:4].decode(), size))
                    data = data[size:]
            return out

        async def main():
            m = live.Map()
            m.command = (sys.executable, "-c", code)
            old, new, late, way = asyncio.Queue(), asyncio.Queue(), asyncio.Queue(), asyncio.Queue()
            await m.add(way, False, True, False)
            await m.add(old, False)
            await m.add(new, False, True)
            number = m.number
            while not m.step or old.qsize() < 3:
                await asyncio.sleep(0.02)
            await m.add(late, False, True)
            self.assertEqual(kinds(way), [("MPX2", 16), ("MPS1", 12)])
            self.assertEqual(kinds(old), [("MPX1", 8), ("MPM1", 808), ("MPM1", 808)])
            self.assertEqual(kinds(new), [("MPX2", 16), ("MPM1", 808), ("MPM2", 820), ("MPS1", 12), ("MPM1", 808)])
            told = []
            got = kinds(late, told)
            self.assertEqual([k for k, _ in got], ["MPX2", "MPS1", "MPM1", "MPM2", "MPM1"])
            self.assertEqual(got[2][1], 808)  # the newest first
            self.assertLess(got[4][1], 700)  # about half of the first ones are gone
            self.assertEqual(told, [(got[2][1] + got[3][1] + got[4][1] - 8 - 20 - 8) // 8])
            self.assertEqual(m.number, number)
            await m.add(asyncio.Queue(), True, True)
            self.assertNotEqual(m.number, number)
            self.assertEqual(kinds(late)[0], ("MPX2", 16))  # the others hear of it too
            self.assertNotIn("MPX2", [k for k, _ in kinds(old)])
            await m.end()

        asyncio.run(asyncio.wait_for(main(), 20))

    def test_a_large_map_is_not_copied_for_every_phone_nor_when_it_is_thinned(self):
        async def main():
            m = live.Map()
            m.command = (sys.executable, "-c", "import time;time.sleep(9)")
            await m.add(live.Backlog(), False, True)
            rng = np.random.default_rng(3)
            for _ in range(80):  # 32 MB
                points = np.zeros((50_000, 4), "<i2")
                points[:, :3] = rng.integers(-30000, 30000, (50_000, 3))
                m.points.append(b"MPM1" + struct.pack("<I", 400_000) + points.tobytes())
            del points
            tracemalloc.start()
            phones = [live.Backlog() for _ in range(3)]
            for phone in phones:
                await m.add(phone, False, True)
            opened = tracemalloc.get_traced_memory()[1]
            tracemalloc.reset_peak()
            del phones, phone
            for other in [q for q in m.watchers]:
                m.remove(other)
            m.child.kill()
            reader = asyncio.StreamReader()
            reader.feed_data(b"MPS1" + struct.pack("<II", 4, 1))
            reader.feed_eof()
            await m.read(mock.Mock(stdout=reader))
            thinned = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            size = sum(map(len, m.points))
            self.assertTrue(15e6 < size < 17e6, size)
            self.assertLess(opened, 2e6)
            self.assertLess(thinned, size + 8e6)
            await m.end()

        with self.assertLogs(level="WARNING"):
            asyncio.run(asyncio.wait_for(main(), 20))

    def test_what_is_new_while_the_map_is_loaded_does_not_cut_the_phone_off(self):
        """Only what a phone has not fetched since then counts, and by its size"""
        queue = live.Backlog()
        for _ in range(10):
            queue.put_nowait(bytes(8_000_000))
        queue.settle()
        for _ in range(9000):  # a quarter of an hour
            queue.put_nowait(bytes(56))
        self.assertFalse(queue.too_long())
        for _ in range(10):
            queue.get_nowait()
        self.assertFalse(queue.too_long())
        while not queue.too_long():
            queue.put_nowait(bytes(1_000_000))
        self.assertLess(queue.qsize(), 9100)

    def test_slow_phone_gets_all_of_a_large_map(self):
        """The time limit is for a piece: the whole map takes several times as long here."""
        code = "import sys,time;m=b'MPM1'+(400000).to_bytes(4,'little')+bytes(400000);[sys.stdout.buffer.write(m) for _ in range(80)];sys.stdout.flush();time.sleep(9)"

        async def main():
            runner = web.AppRunner(live.build(live.Live(), "t" * 16))
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            url = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/v1/map"
            async with aiohttp.ClientSession(headers={"X-Mandeye-Token": "t" * 16}) as s:
                async with s.get(url) as first:
                    await first.content.readexactly(8 + 80 * 400_008)
                async with s.get(url) as slow:
                    for _ in range(80):
                        await slow.content.readexactly(400_000)
                        await asyncio.sleep(0.03)
                    await slow.content.readexactly(8 + 80 * 8)
                    with self.assertRaises(asyncio.TimeoutError):  # it was not cut off, there is just nothing new
                        await asyncio.wait_for(slow.content.readany(), 0.5)
            await runner.cleanup()

        with mock.patch.object(live, "PIECE_S", 0.6), mock.patch.object(live.Map, "command", (sys.executable, "-c", code)):
            asyncio.run(asyncio.wait_for(main(), 40))

    def test_ends_soon_after_the_recording(self):
        async def main():
            said, ended = [None, True, False], []

            async def recording():
                return said.pop(0)

            async def end():
                ended.append(len(said))
            m = live.Map(recording=recording)
            m.task, m.end = True, end
            m.remove(None)
            await asyncio.sleep(0.02)
            self.assertEqual(ended, [])
            await asyncio.sleep(0.4)
            self.assertEqual(ended, [0])  # not before the answer "no"
            said[:] = [None] * 9
            m.remove(None)
            await asyncio.sleep(0.6)
            self.assertEqual(ended, [0, 5])  # KEEP_S, whatever is known

        with mock.patch.object(live, "IDLE_S", 0.05), mock.patch.object(live, "KEEP_S", 0.2):
            asyncio.run(asyncio.wait_for(main(), 10))

    def test_a_phone_that_comes_while_the_calculation_ends_gets_a_new_one(self):
        async def main():
            m = live.Map()
            m.command = (sys.executable, "-c", "import sys, time; sys.stdout.buffer.write(b'MPP1' + (48).to_bytes(4, 'little') + bytes(48)); sys.stdout.flush(); time.sleep(60)")
            await m.add(asyncio.Queue(), False)
            first = m.child
            m.watchers.clear()
            ending = asyncio.ensure_future(m.end_unwatched())
            await asyncio.sleep(0)  # it has begun, but the old one is still there
            queue = asyncio.Queue()
            await m.add(queue, False)
            await ending
            self.assertIsNot(m.child, first)
            self.assertIsNone(m.child.returncode)
            while (await queue.get())[:4] != b"MPP1":
                pass
            await m.end()
        asyncio.run(asyncio.wait_for(main(), 20))

    def test_asks_the_gateway_whether_something_is_recorded(self):
        async def main():
            now = {}
            app = web.Application()

            async def status(request):
                return web.json_response(now, status=200 if request.headers["X-Mandeye-Token"] == "t" else 401)
            app.router.add_get("/v1/status", status)
            runner = web.AppRunner(app)
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            recording = live.asks("http://127.0.0.1:%d" % site._server.sockets[0].getsockname()[1], "t")
            got = []
            for answer in ({"state": "recording", "recording": {"kind": "continuous"}}, {"state": "idle", "recording": None}, {"state": "offline", "recording": None}, {}):
                now = answer
                got.append(await recording())
            self.assertEqual(got, [True, False, True, None])
            await runner.cleanup()
            self.assertIsNone(await recording())
        asyncio.run(main())

    def test_phones_that_come_together_share_one_calculation(self):
        async def main():
            m, started = live.Map(), []
            m.command = (sys.executable, "-c", "import time; time.sleep(9)")
            real = asyncio.create_subprocess_exec

            async def count(*a, **k):
                started.append(1)
                await asyncio.sleep(0.05)
                return await real(*a, **k)

            with mock.patch.object(asyncio, "create_subprocess_exec", count):
                await asyncio.gather(*(m.add(asyncio.Queue(), False) for _ in range(3)))
            self.assertEqual(len(started), 1)
            await m.end()

        asyncio.run(asyncio.wait_for(main(), 20))
