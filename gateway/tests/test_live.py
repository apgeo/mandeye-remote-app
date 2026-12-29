import asyncio
import socket
import struct
import unittest
from unittest import mock

import aiohttp
from aiohttp import web
from mandeye_gateway import live
from mandeye_gateway.live import FORMATS, IMU_PORT, MESSAGE, OUT, POINT_PORT, Live


def udp(port, kind, number, count, body, source=b"\xc0\xa8\x01\x03"):
    payload = live.PACKET.pack(0, live.PACKET.size + len(body), 0, count, number, 0, kind, 1, 0, 123456789) + body
    return b"\x45" + bytes(11) + source + bytes(4) + struct.pack(">HHHH", 56300, port, 8 + len(payload), 0) + payload


def points(number, count=96, **kw):
    return udp(POINT_PORT, 1, number, count, struct.pack("<iiiBB", 1000, -2000, 300, 37, 0) * count, **kw)


def frame(lidar, step=1):
    m = Live.message(lidar, lidar.points, step)
    return MESSAGE.unpack_from(m), [OUT.unpack_from(m, i) for i in range(MESSAGE.size, len(m), OUT.size)]


class LiveView(unittest.TestCase):
    def test_message_with_gravity_and_missed_packets(self):
        x = Live()
        for n in (5, 6, 9):
            x.packet(points(n))
        x.packet(udp(IMU_PORT, 0, 0, 1, struct.pack("<6f", 0, 0, 0, 0.1, 0, 0.995)))
        lidar, = x.lidars.values()
        head, out = frame(lidar)
        assert head == (b"MPC1", 288, 123456789, 0, 0, 2, 100, 0, 995, 0)
        assert set(out) == {(100, -200, 30, 37, 0)}

    def test_thinning_is_even_across_packets(self):
        x = Live()
        for n in range(20):
            x.packet(points(n))
        for step in (1, 3, 5, 100, 1000):
            head, out = frame(*x.lidars.values(), step)
            assert head[1] == len(out) == len(range(0, 20 * 96, step))

    def test_centimetre_points_and_empty_points(self):
        x = Live()
        x.packet(udp(POINT_PORT, 2, 0, 2, struct.pack("<hhhBB", 10, -20, 30, 5, 0) + bytes(FORMATS[2][1])))
        assert frame(*x.lidars.values())[1] == [(10, -20, 30, 5, 0)]

    def test_damaged_packets_are_ignored(self):
        x = Live()
        x.packet(points(1)[:60])
        x.packet(points(1)[:200])
        x.packet(udp(POINT_PORT, 1, 1, 96, bytes(100)))
        x.packet(udp(POINT_PORT, 7, 1, 96, bytes(1344)))
        x.packet(udp(IMU_PORT, 0, 0, 1, bytes(4)))
        x.packet(udp(IMU_PORT, 0, 0, 1, struct.pack("<6f", *[float("nan")] * 6)))
        for lidar in x.lidars.values():
            assert lidar.points == []
            x.packet(points(2))
            assert frame(lidar)[0][6:9] == (0, 0, 0)

    async def browser(self, s, url):
        """Only the gateway's own page, one port lower on the same host, may read the answers."""
        port = int(url.split(":")[2].split("/")[0])
        ask = {"Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "x-mandeye-token"}
        page = f"http://127.0.0.1:{port - 1}"
        r = await s.options(url, headers={"Origin": page, **ask})
        assert (r.status, r.headers["Access-Control-Allow-Origin"], r.headers["Access-Control-Allow-Headers"]) == (204, page, "X-Mandeye-Token")
        assert (await s.get(url, headers={"Origin": page})).headers["Access-Control-Allow-Origin"] == page  # also with an error, so that it can be read
        for other in ("http://example.org", f"http://127.0.0.1:{port}", f"http://127.0.0.1:{port - 1}.example.org", f"https://127.0.0.1:{port - 1}", "null"):
            r = await s.options(url, headers={"Origin": other, **ask})
            assert r.status == 403 and "Access-Control-Allow-Origin" not in r.headers, other
            assert "Access-Control-Allow-Origin" not in (await s.get(url, headers={"Origin": other})).headers, other

    def test_stream_token_and_slow_watcher(self):
        """A phone that reads nothing holds two messages at most and disturbs no one; without watchers the socket is closed."""
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
        a.setblocking(False)

        async def main():
            x = Live()
            x.read = lambda: x.packet(a.recv(2048))
            runner = web.AppRunner(live.build(x, "t" * 16))
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            url = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/v1/live?points_per_second="
            async with aiohttp.ClientSession() as s:
                assert (await s.get(url + "5000")).status == 401
                await self.browser(s, url)
                s.headers["X-Mandeye-Token"] = "t" * 16
                assert (await s.get(url + "x")).status == 400
                slow, fast = await s.get(url + "200000"), await s.get(url + "1000")
                for n in range(30):
                    b.send(points(n))
                    await asyncio.sleep(0.01)
                head = MESSAGE.unpack(await fast.content.readexactly(MESSAGE.size))
                assert head[0] == b"MPC1" and head[1] > 0
                assert all(q.qsize() <= 2 for q in x.watchers) and len(x.watchers) == 2
                slow.close()
                fast.close()
                for _ in range(100):
                    b.send(points(1)) if x.socket else None
                    await asyncio.sleep(0.02)
                    if not x.watchers:
                        break
                assert x.socket is None
            await runner.cleanup()

        with mock.patch.object(live, "capture", lambda: a):
            asyncio.run(asyncio.wait_for(main(), 20))
