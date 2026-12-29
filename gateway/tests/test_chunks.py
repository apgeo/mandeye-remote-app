import asyncio
import socket
import struct
import unittest
from unittest import mock

import aiohttp
import numpy as np
from aiohttp import web
from mandeye_gateway import live
from mandeye_gateway.chunks import Chunker, HEAD, SAMPLE, thin
from mandeye_gateway.config import Chunks as Limits
from mandeye_gateway.live import IMU_PORT, POINT_PORT

MS = 1_000_000


def udp(port, kind, number, count, when, body, source=b"\xc0\xa8\x01\x03", interval=0):
    payload = live.PACKET.pack(0, live.PACKET.size + len(body), interval, count, number, 0, kind, 1, 0, when) + body
    return b"\x45" + bytes(11) + source + bytes(4) + struct.pack(">HHHH", 56300, port, 8 + len(payload), 0) + payload


def motion(when, **kw):
    return udp(IMU_PORT, 0, 0, 1, when, struct.pack("<6f", 0.1, 0, 0, 0, 0, 1), **kw)


def points(number, when, place=(1234, -56789, 300), count=10, **kw):
    """`count` points in 1 ms"""
    return udp(POINT_PORT, 1, number, count, when, struct.pack("<iiiBB", *place, 255, 0) * count, interval=9000, **kw)


def second(begin=0, numbers=0):
    """One second as the lidar sends it: motion every 5 ms, a packet of points every ms."""
    for i in range(1000):
        if i % 5 == 0:
            yield motion(begin + i * MS)
        yield points(numbers + i, begin + i * MS, place=(1000 + i, 0, 0))


def read(message):
    h = HEAD.unpack_from(message)
    assert h[0] == b"MLC1" and h[1] == len(message) - 8
    names = ("run", "number", "begin", "samples", "jumped", "missed", "thin", "returns", "empty", "n01", "n02", "n03", "n05", "n1", "_", "points")
    head = dict(zip(names, h[2:]))
    samples = np.frombuffer(message, SAMPLE, head["samples"], HEAD.size)
    p = np.frombuffer(message, "<u8", head["points"], HEAD.size + samples.nbytes).astype(np.int64)
    xyz = np.stack([(p >> s & 0x3FFFF) - 131072 for s in (0, 18, 36)], 1)
    return head, samples, xyz, p >> 54 & 31, p >> 59 & 31


class Making(unittest.TestCase):
    def setUp(self):
        self.out = []
        self.chunker = Chunker(lambda number, message: self.out.append(message), cell=0)

    def feed(self, packets):
        for p in packets:
            self.chunker.packet(p)

    def test_content(self):
        self.feed(second(begin=10**18))
        self.assertEqual(len(self.out), 9)
        for n, m in enumerate(self.out):
            head, samples, xyz, sample, bright = read(m)
            self.assertEqual((head["number"], head["begin"], head["samples"], head["returns"], head["missed"], head["jumped"]),
                             (n, 10**18 + n * 100 * MS, 20, 1000, 0, 0))
            self.assertEqual(list(samples["after"]), [i * 5 * MS for i in range(20)])
            np.testing.assert_allclose(samples["values"][0], [0.1, 0, 0, 0, 0, 1])
            np.testing.assert_array_equal(xyz[:, 0], 1000 + n * 100 + np.repeat(np.arange(100), 10))
            np.testing.assert_array_equal(sample, np.repeat(np.arange(20), 50))
            self.assertEqual(set(bright), {31})

    def test_thinning_takes_points_from_any_time(self):
        self.chunker.cell = 0.5
        self.feed(second())
        head, _, xyz, _, _ = read(self.out[0])
        self.assertEqual((head["thin"], head["points"], head["returns"]), (500, 1, 1000))
        keep = thin(np.repeat(np.arange(100) * 100, 50)[np.random.default_rng(1).permutation(5000)][:, None] * [1, 0, 0], 0.1)
        self.assertEqual(len(keep), 100)
        self.assertGreater(keep.mean(), 1000)
        self.assertEqual(len(thin(np.zeros((0, 3)), 0.1)), 0)

    def test_empty_near_and_centimetre_points(self):
        body = struct.pack("<hhhBB", 5, 0, 0, 0, 0) + bytes(8) + struct.pack("<hhhBB", 25, 0, 0, 0, 0) + struct.pack("<hhhBB", 0, 300, 0, 0, 0)
        self.feed([motion(0), udp(POINT_PORT, 2, 0, 4, MS, body)] + [motion(i * 5 * MS) for i in range(1, 40)])
        head, _, xyz, _, _ = read(self.out[0])
        self.assertEqual((head["returns"], head["empty"], head["n01"], head["n02"], head["n03"], head["n1"]), (4, 1, 1, 1, 2, 2))
        self.assertEqual(xyz.tolist(), [[250, 0, 0], [0, 3000, 0]])

    def test_lost_packets_gap_and_clock(self):
        packets = list(second())
        self.feed(packets[:300] + packets[400:])  # 1200 packets a second, so 83 ms are missing
        self.assertEqual(sum(read(m)[0]["missed"] for m in self.out), 83)
        before = len(self.out)
        self.feed(second(begin=10**18, numbers=1000))
        heads = [read(m)[0] for m in self.out[before:]]
        self.assertEqual([h["jumped"] for h in heads], [1] + [0] * 8)
        self.assertEqual([h["number"] for h in heads], list(range(before, before + 9)))
        self.assertGreaterEqual(heads[0]["begin"], 10**18)

    def test_a_pause_is_not_a_clock_that_jumped(self):
        first = [i * 5 * MS for i in range(60)]  # until 295 ms
        later = lambda begin: [begin + i * 5 * MS for i in range(60)]  # noqa: E731
        cases = {
            "pause": (later(12_000 * MS), later(12_000 * MS), 0),
            "long pause": (later(600_000 * MS), later(600_000 * MS), 0),
            "this service was held up, and what did not fit is lost": (later(300 * MS) + later(25_000 * MS), [30_000 * MS] * 120, 0),
            "clock set forward": (later(12_000 * MS), later(300 * MS), 1),
            "clock set back during a pause": (later(100 * MS), later(12_000 * MS), 1),
        }
        for name, (lidar, here, jumps) in cases.items():
            with self.subTest(name):
                self.setUp()
                for when, now in zip(first + lidar, first + here):
                    self.chunker.packet(motion(when), now + 7 * MS)
                self.assertEqual(sum(read(m)[0]["jumped"] for m in self.out), jumps)

    def test_without_points_and_other_lidar_and_damage(self):
        self.feed([motion(i * 5 * MS) for i in range(60)])
        self.assertEqual([read(m)[0]["returns"] for m in self.out], [0, 0])
        self.feed([points(1, 0)[:60], points(1, 0)[:100], motion(300 * MS)[:50], udp(IMU_PORT, 0, 0, 1, 300 * MS, struct.pack("<6f", *[float("nan")] * 6))])
        self.feed([points(1, 200 * MS + i, source=b"\xc0\xa8\x01\x04") for i in range(50)] + [motion((i + 60) * 5 * MS) for i in range(30)])
        self.assertEqual({read(m)[0]["returns"] for m in self.out}, {0})

    def test_points_without_motion_data_do_not_pile_up(self):
        most = 1300  # packets, one per ms
        self.feed(second())
        for i in range(1000, 11_000):  # the motion data has stopped
            self.chunker.packet(points(i % 65536, i * MS))
            self.assertLessEqual(len(self.chunker.packets), most)
        self.assertGreaterEqual(len(self.chunker.packets), 1000)  # what a late motion sample may still need
        self.feed(second(begin=11_000 * MS, numbers=11_000))
        self.assertEqual(read(self.out[-1])[0]["returns"], 1000)

    def test_points_ahead_of_the_motion_data_do_not_pile_up(self):
        for i in range(10_000):
            if i % 5 == 0:
                self.chunker.packet(motion(i * MS))
            self.chunker.packet(points(i, 3_600_000 * MS + i * MS))
        self.assertLess(len(self.chunker.packets), 1300)
        self.feed([points(10_000, 10**18)] + [points(10_001 + i, 10_000 * MS + i * MS) for i in range(1300)])  # one wrong time
        self.assertLess(max(p[0] for p in self.chunker.packets), 10**18)

    def test_a_hole_in_the_motion_data_ends_the_chunk(self):
        for hole in (600, 2200, 4900):  # ms; the longer ones do not fit into 32 bits
            self.setUp()
            self.feed([motion(i * 5 * MS) for i in range(30)])
            begin = 145 + hole
            self.feed([motion((begin + i * 5) * MS) for i in range(41)])
            heads = [read(m) for m in self.out]
            self.assertEqual([(h["begin"] // MS, h["samples"], h["jumped"]) for h, *_ in heads], [(0, 20, 0), (100, 10, 0), (begin, 20, 0), (begin + 100, 20, 0)][:len(heads)])
            self.assertGreaterEqual(len(heads), 3)
            for _, samples, *_ in heads:
                self.assertEqual(list(samples["after"]), [i * 5 * MS for i in range(len(samples))])
        self.setUp()
        self.feed([motion(i * 400 * MS) for i in range(20)])  # many small holes
        self.assertEqual([read(m)[0]["samples"] for m in self.out], [6, 6, 6])
        self.assertTrue(all((read(m)[1]["after"] >= 0).all() for m in self.out))


class Sending(unittest.TestCase):
    def run_with(self, main, **limits):
        """`main` gets a function that lets a second of lidar data arrive, and one that asks for chunks."""
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
        a.setblocking(False)

        async def everything():
            x = live.Live()

            def read_all():
                try:
                    while True:
                        data = a.recv(2048)
                        for tap in x.taps:
                            tap(data)
                except BlockingIOError:
                    pass
            x.read = read_all
            runner = web.AppRunner(live.build(x, "t" * 16, Limits(**limits)))
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            url = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/v1/chunks"
            seconds = 0

            async def arrive():
                nonlocal seconds
                for i, p in enumerate(second(seconds * 1000 * MS, seconds * 1000)):
                    b.send(p)
                    if i % 50 == 0:
                        await asyncio.sleep(0)
                seconds += 1
                await asyncio.sleep(0.05)

            async with aiohttp.ClientSession(headers={"X-Mandeye-Token": "t" * 16}) as s:
                await main(x, arrive, lambda query="": s.get(url + query))
            await runner.cleanup()
            self.assertIsNone(x.socket)

        with mock.patch.object(live, "capture", lambda: a):
            asyncio.run(asyncio.wait_for(everything(), 30))

    async def take(self, response, count):
        out = []
        while len(out) < count:
            head = await response.content.readexactly(8)
            out.append(head + await response.content.readexactly(struct.unpack("<4sI", head)[1]))
        return out

    def test_a_phone_that_comes_back_gets_the_rest(self):
        async def main(x, arrive, ask):
            self.assertEqual([(await ask(q)).status for q in ("?thin=x", "?thin=2", "?samples=100", "?from=3", "?run=1&from=-1")], [400] * 5)
            self.assertIsNone(x.socket)
            phone = await ask("?thin=0")
            await arrive()
            got = [read(m)[0] for m in await self.take(phone, 9)]
            self.assertEqual([h["number"] for h in got], list(range(9)))
            phone.close()
            await arrive()  # nobody listens
            phone = await ask(f"?thin=0&run={got[0]['run']}&from=9")
            again = [read(m)[0] for m in await self.take(phone, 10)]
            self.assertEqual([h["number"] for h in again], list(range(9, 19)))
            self.assertEqual(again[0]["begin"], 900 * MS)
            other = await ask("?thin=0&run=1&from=500")  # of a scanner that was restarted since
            self.assertEqual(read((await self.take(other, 1))[0])[0]["number"], 0)
        self.run_with(main)

    def test_missing_chunks_are_named_and_memory_is_limited(self):
        async def main(x, arrive, ask):
            phone = await ask("?thin=0")
            await arrive()
            first = read((await self.take(phone, 1))[0])[0]
            phone.close()
            for _ in range(3):
                await arrive()
            phone = await ask(f"?thin=0&run={first['run']}&from=1")
            gone, following = await self.take(phone, 2)
            kind, _, run, a, b = struct.unpack("<4sIIII", gone)
            self.assertEqual((kind, run, a), (b"MLG1", first["run"], 1))
            self.assertEqual(read(following)[0]["number"], b + 1)
            self.assertGreater(b, 20)
        self.run_with(main, keep_mb=0.1)

    def test_collecting_ends(self):
        async def main(x, arrive, ask):
            phone = await ask()
            await arrive()
            self.assertIsNotNone(x.socket)
            phone.close()
            for _ in range(100):
                if x.socket is None:
                    break
                try:
                    await arrive()
                except ConnectionRefusedError:
                    pass  # it ended while the data was arriving
            self.assertIsNone(x.socket)
        self.run_with(main, linger_s=0.05)
