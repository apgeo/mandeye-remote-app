import asyncio
import struct
import sys
import unittest
from unittest import mock

import numpy as np

from mandeye_gateway import live, track
from mandeye_gateway.track import FOLLOWING, LOST, Packets, Tracker
from test_live import udp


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
            self.assertEqual(second.qsize(), 1)
            data, got = second.get_nowait(), []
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
