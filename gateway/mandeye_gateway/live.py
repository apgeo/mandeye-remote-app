"""Live points for the phone: listens in on the lidar's network packets. A separate process, on the port after the gateway's.

The recording program is neither asked nor changed: the kernel copies the packets, and when this process or the
phone is too slow, copies are dropped, never the recording's packets. Needs the right CAP_NET_RAW.

GET /v1/live?points_per_second=30000   (header X-Mandeye-Token) answers with an endless sequence of messages,
20 per second, little-endian:
  4s  "MPC1"      I  number of points     Q  time of the newest point in ns, lidar clock
  B   lidar 0, 1  B  0    H  lidar packets missed since the last message
  3h  gravity direction in the lidar's frame, in 1/1000 g; zero if unknown     H  0
  then per point  3h  x, y, z in cm, lidar frame     B  reflectivity     B  0
"""
import argparse
import asyncio
import logging
import socket
import struct
import time

from aiohttp import web

from . import config as configuration
from .server import check_token, listen, TOKEN

POINT_PORT, IMU_PORT = 56301, 56401
PACKET = struct.Struct("<BHHHHBBB12xIQ")  # Livox data header with time stamp
MESSAGE = struct.Struct("<4sIQBBH3hH")
OUT = struct.Struct("<3hBB")
MILLIMETRES, CENTIMETRES = 1, 2
FORMATS = {MILLIMETRES: ("iiiBB", 14), CENTIMETRES: ("hhhBB", 8)}
FRAME_S = 0.05
RATES = (1_000, 200_000)


def _filter():
    """Kernel filter for an IPv4 packet without link header: UDP, not a later fragment, to one of the two ports."""
    import ctypes
    code = [(0x30, 0, 0, 9), (0x15, 0, 7, 17), (0x28, 0, 0, 6), (0x45, 5, 0, 0x1FFF), (0xB1, 0, 0, 0), (0x48, 0, 0, 2),
            (0x15, 1, 0, POINT_PORT), (0x15, 0, 1, IMU_PORT), (0x06, 0, 0, 0xFFFF), (0x06, 0, 0, 0)]
    program = ctypes.create_string_buffer(b"".join(struct.pack("HBBI", *c) for c in code))
    return struct.pack("HL", len(code), ctypes.addressof(program)), program


def capture():
    s = socket.socket(socket.AF_PACKET, socket.SOCK_DGRAM, socket.htons(0x0800))
    options, keep = _filter()
    s.setsockopt(socket.SOL_SOCKET, 26, options)  # SO_ATTACH_FILTER
    del keep
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
    s.setblocking(False)
    return s


class Lidar:
    def __init__(self, index):
        self.index = index
        self.points = []
        self.time = 0
        self.gravity = None
        self.expected = None
        self.missed = 0


class Live:
    """Collects packets while someone watches, and hands every watcher its own thinned frames."""

    def __init__(self):
        self.lidars = {}
        self.watchers = {}
        self.socket = None

    def add(self, queue, rate):
        self.watchers[queue] = rate
        if self.socket is None:
            self.socket = capture()
            asyncio.get_running_loop().add_reader(self.socket, self.read)

    def remove(self, queue):
        self.watchers.pop(queue, None)
        if not self.watchers and self.socket is not None:  # costs nothing while nobody watches
            asyncio.get_running_loop().remove_reader(self.socket)
            self.socket.close()
            self.socket = None
            self.lidars.clear()

    def read(self):
        for _ in range(64):
            try:
                data, address = self.socket.recvfrom(2048)
            except BlockingIOError:
                return
            if address[2] != socket.PACKET_OUTGOING:  # on the loopback interface everything is seen twice
                self.packet(data)

    def packet(self, data):
        start = (data[0] & 15) * 4
        port = data[start + 2] << 8 | data[start + 3]
        source, data = data[12:16], data[start + 8:]
        if len(data) < PACKET.size:
            return
        _, length, _, count, number, _, kind, _, _, when = PACKET.unpack_from(data)
        if length > len(data):
            return
        lidar = self.lidars.get(source)
        if lidar is None:
            if len(self.lidars) >= 2:
                return
            lidar = self.lidars[source] = Lidar(len(self.lidars))
        if port == IMU_PORT:
            if len(data) >= PACKET.size + 24:
                force = struct.unpack_from("<3f", data, PACKET.size + 12)
                if not all(abs(f) < 20 for f in force):  # also false for "not a number"
                    return
                old = lidar.gravity or force
                lidar.gravity = tuple(o + (f - o) * 0.01 for o, f in zip(old, force))  # about half a second
        elif kind in FORMATS and length >= PACKET.size + count * FORMATS[kind][1]:
            lidar.points.append((kind, count, data))
            lidar.time = when
            if lidar.expected not in (None, number) and number != 0:
                lidar.missed += (number - lidar.expected) % 65536
            lidar.expected = (number + 1) % 65536

    async def frames(self):
        """One message per lidar and FRAME_S, for ever."""
        due = time.monotonic()
        while True:
            due = max(due + FRAME_S, time.monotonic())
            await asyncio.sleep(due - time.monotonic())
            for lidar in list(self.lidars.values()):
                packets, lidar.points = lidar.points, []
                total = sum(p[1] for p in packets)
                if not total:
                    continue
                made = {}
                for queue, rate in list(self.watchers.items()):
                    step = max(1, round(total / (rate * FRAME_S)))
                    if step not in made:
                        made[step] = self.message(lidar, packets, step)
                    if queue.full():
                        queue.get_nowait()  # the newest picture is worth more than a complete sequence
                    queue.put_nowait(made[step])
                lidar.missed = 0

    @staticmethod
    def message(lidar, packets, step):
        out, first = [], 0
        for kind, count, data in packets:
            layout, size = FORMATS[kind]
            chosen = range(first, count, step)
            first = (first - count) % step
            divide = 10 if kind == MILLIMETRES else 1
            unpack = struct.Struct("<" + layout).unpack_from
            for i in chosen:
                x, y, z, reflectivity, _ = unpack(data, PACKET.size + i * size)
                if x or y or z:  # zero means nothing was hit
                    x, y, z = x // divide, y // divide, z // divide
                    if -32768 <= x <= 32767 and -32768 <= y <= 32767 and -32768 <= z <= 32767:
                        out.append(OUT.pack(x, y, z, reflectivity, 0))
        gravity = [round(g * 1000) for g in lidar.gravity or (0, 0, 0)]
        return MESSAGE.pack(b"MPC1", len(out), lidar.time, lidar.index, 0, min(lidar.missed, 65535), *gravity, 0) + b"".join(out)


def build(live, token):
    app = web.Application(middlewares=[check_token])
    app[TOKEN] = token
    streams = set()

    async def stream(request):
        try:
            rate = min(RATES[1], max(RATES[0], int(request.query.get("points_per_second", 30_000))))
        except ValueError:
            return web.json_response({"error": "bad_rate", "message": "points_per_second must be a number."}, status=400)
        response = web.StreamResponse(headers={"Content-Type": "application/octet-stream", "Cache-Control": "no-store"})
        await response.prepare(request)
        request.transport.set_write_buffer_limits(high=32 * 1024)  # old pictures must not pile up here
        queue = asyncio.Queue(maxsize=2)
        live.add(queue, rate)
        streams.add(asyncio.current_task())
        try:
            while True:
                await asyncio.wait_for(response.write(await queue.get()), 10)
        except (ConnectionError, asyncio.TimeoutError):
            pass
        finally:
            live.remove(queue)
            streams.discard(asyncio.current_task())
        return response

    async def begin(_):
        app["mandeye_frames"] = asyncio.create_task(live.frames())

    async def end(_):
        for task in [*streams, app["mandeye_frames"]]:
            task.cancel()

    app.on_startup.append(begin)
    app.on_shutdown.append(end)
    app.router.add_get("/v1/live", stream)
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="mandeye_gateway.live", description="Live points for the phone app")
    parser.add_argument("--config", default="/etc/mandeye-gateway.toml")
    config = configuration.load(parser.parse_args().config)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    capture().close()  # fail at once without the right to do this
    web.run_app(build(Live(), config.token), sock=listen(config.listen_address, config.listen_port + 1), access_log=None, print=None)
