"""Live points for the phone: listens in on the lidar's network packets. A separate process, on the port after the gateway's.

The recording program is neither asked nor changed: the kernel copies the packets, and when this process or the
phone is too slow, copies are dropped, never the recording's packets. Needs the right CAP_NET_RAW.

GET /v1/live?points_per_second=30000   (header X-Mandeye-Token) answers with an endless sequence of messages,
20 per second, little-endian:
  4s  "MPC1"      I  number of points     Q  time of the newest point in ns, lidar clock
  B   lidar 0, 1  B  0    H  lidar packets missed since the last message
  3h  gravity direction in the lidar's frame, in 1/1000 g; zero if unknown     H  0
  then per point  3h  x, y, z in cm, lidar frame     B  reflectivity     B  0

GET /v1/map answers with the messages described in track.py, whichever method calculates (methods.py): first the whole map so far, then what is new. The
calculation starts with the first request, survives lost links, and ends KEEP_S after the last one, or IDLE_S when nothing is recorded any more. ?new=1 begins again.
With ?large=1 it begins with  4s "MPX2"  I 8  I number of the map  I points so far  instead of "MPX1", so that a phone that comes
back knows whether it is still the same map, and how much of it is still to come: the newest points come first. And it can have
the messages "MPM2" and "MPS1". Older apps know none of these. ?points=0 leaves the points out: only the way, half a kilobyte per second,
so that the map begins with the recording and the app always knows the place in it.

GET /v1/chunks sends points and motion data without gaps, for a phone that calculates the way itself: see chunks.py.

For a browser this port is another origin than the web page, so it has to be told that the page may read the answers.
"""
import argparse
import asyncio
import logging
import random
import socket
import struct
import sys
import time

from aiohttp import ClientError, ClientSession, ClientTimeout, web

from . import config as configuration
from .methods import HDMAPPING, Methods, RKO
from .server import check_token, listen, TOKEN

POINT_PORT, IMU_PORT = 56301, 56401
PACKET = struct.Struct("<BHHHHBBB12xIQ")  # Livox data header with time stamp
MESSAGE = struct.Struct("<4sIQBBH3hH")
OUT = struct.Struct("<3hBB")
MILLIMETRES, CENTIMETRES = 1, 2
FORMATS = {MILLIMETRES: ("iiiBB", 14), CENTIMETRES: ("hhhBB", 8)}
FRAME_S = 0.05
RATES = (1_000, 200_000)
KEEP_S = 7200  # the phone may be in a pocket for a long time
IDLE_S = 900  # after the recording nobody walks on, but may still want to look at the map
PIECE, PIECE_S = 1 << 18, 10  # bytes written at once and the time for them, because a large map may take a minute
LARGE, BEHIND = 100_000, 24_000_000  # bytes: messages of points that are not joined any more; how far a phone may be behind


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


def split(data):
    """UDP port, sender and content of an IPv4 packet"""
    start = (data[0] & 15) * 4
    return data[start + 2] << 8 | data[start + 3], data[12:16], data[start + 8:]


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
        self.taps = []  # functions that get every packet
        self.socket = None

    def add(self, queue, rate):
        self.watchers[queue] = rate
        self.open()

    def tap(self, function):
        self.taps.append(function)
        self.open()

    def untap(self, function):
        self.taps.remove(function)
        self.close()

    def open(self):
        if self.socket is None:
            self.socket = capture()
            asyncio.get_running_loop().add_reader(self.socket, self.read)

    def remove(self, queue):
        self.watchers.pop(queue, None)
        self.close()

    def close(self):
        if not self.watchers and not self.taps and self.socket is not None:  # costs nothing while nobody watches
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
                if self.watchers:
                    self.packet(data)
                for tap in self.taps:
                    tap(data)

    def packet(self, data):
        port, source, data = split(data)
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


def joined(messages):
    """The same points in fewer messages. Large ones stay as they are: together they may be 32 MB, too much to have twice."""
    bodies = {}
    for m in messages:
        if len(m) >= LARGE:
            continue
        head = 8 if m[:4] == b"MPM1" else 20
        bodies.setdefault((m[:4], m[8:head]), []).append(m[head:])
    return [m for m in messages if len(m) >= LARGE] + [
        kind + struct.pack("<I", len(place) + len(part)) + place + part for (kind, place), found in bodies.items()
        for body in [b"".join(found)] for i in range(0, len(body), 400_000) if (part := body[i:i + 400_000])]


class Backlog(asyncio.Queue):
    """What a phone has still to fetch. Nothing may be left out, so one that falls too far behind is cut off and starts again."""

    def __init__(self):
        super().__init__()
        self.bytes = self.first = 0

    def put_nowait(self, message):
        self.bytes += size(message)
        super().put_nowait(message)

    def get_nowait(self):
        message = super().get_nowait()
        self.bytes -= size(message)
        self.first = max(0, self.first - size(message))
        return message

    def settle(self):
        """What is in it now, the map so far, does not count: a slow WiFi may need minutes for it."""
        self.first = self.bytes

    def too_long(self):
        return self.bytes - self.first > BEHIND


def size(message):
    return len(message or b"") + 100


class Map:
    """Runs the calculation while it is wanted, and remembers what it said for phones that come later or come back."""

    command = (sys.executable, "-m", "mandeye_gateway.track")
    options = ("--heat", "/sys/class/thermal/thermal_zone0/temp", "--set", "loops.on=false")

    def __init__(self, most=configuration.Map.points_most, recording=None, methods=None, chunks=None):
        """@param methods says which one to use, None: always track.py   chunks() gives the chunks.Chunks that HDMapping is fed with"""
        self.most = most
        self.methods, self.chunks = methods, chunks
        self.method, self.unfit = None, False  # unfit: HDMapping's program does not run here
        self.feeding = None
        self.recording = recording  # tells whether something is recorded, None if it is not known
        self.watchers = {}  # queue: whether it knows the messages of large maps, and wants points
        self.child = self.task = self.ending = None
        self.changing = asyncio.Lock()  # two phones, or one that comes back quickly, must not start two
        self.points, self.path, self.pose, self.step, self.join_at = [], [], b"", b"", 600
        self.number = 0

    async def add(self, queue, new, large=False, with_points=True):
        if self.ending:
            self.ending.cancel()
            self.ending = None
        async with self.changing:
            if new:
                await self.end()
            if self.task is None or self.task.done():
                await self.begin()
        if large:
            points = self.points[::-1] if with_points else []  # around the scanner first
            count = sum(len(m) - (8 if m[:4] == b"MPM1" else 20) for m in points) // 8
            begin = b"MPX2" + struct.pack("<III", 8, self.number, count) + self.step
        else:
            points = [m for m in self.points if m[:4] == b"MPM1" and with_points]
            begin = b"MPX1" + bytes(4)
        for message in (begin + b"".join(self.path), *points, self.pose):  # the points are the same for every phone, not a copy
            queue.put_nowait(message)
        self.watchers[queue] = large, with_points

    def wanted(self):
        return RKO if self.methods is None or self.unfit else self.methods.chosen()

    async def begin(self):
        self.forget()
        self.number = random.getrandbits(32)
        for other, (large_too, _) in self.watchers.items():
            if large_too:
                other.put_nowait(b"MPX2" + struct.pack("<III", 8, self.number, 0))
        await self.start(self.wanted())
        self.task = asyncio.create_task(self.read(self.child))

    def forget(self):
        self.points, self.path, self.pose, self.step, self.join_at = [], [], b"", b"", 600

    async def start(self, method):
        self.method = method  # first: what cannot run is not tried again and again
        if method == HDMAPPING:
            try:
                chunks = self.chunks()
                self.child = await asyncio.create_subprocess_exec(self.methods.program, "follow", *self.options, "--set", f"shown.points_most={self.most}",
                                                                  stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=1 << 20)
                self.feeding = asyncio.create_task(self.feed(self.child, chunks))
                return
            except (OSError, ImportError) as e:
                self.give_up(e)
        self.child = await asyncio.create_subprocess_exec(*self.command, str(self.most), stdout=asyncio.subprocess.PIPE, limit=1 << 20)

    def give_up(self, why):
        logging.warning("HDMapping's calculation does not run here (%s), so RKO-LIO is used", why)
        self.method, self.unfit = RKO, True

    @staticmethod
    async def feed(child, chunks):
        wish = 0.1, 20  # as HDMapping's settings in odometry/src/settings.cpp
        chunks.begin(*wish)
        try:
            async for message in chunks.messages():
                child.stdin.write(message)
                await child.stdin.drain()  # when it is too far behind, chunks.py names what it leaves out
        except ConnectionError:
            pass  # it has ended, which read() sees
        finally:
            chunks.leave(*wish)

    async def look(self):
        """Begins a new map when another method was chosen."""
        if self.task and not self.task.done() and self.wanted() != self.method:
            async with self.changing:
                if self.task and not self.task.done() and self.wanted() != self.method:
                    await self.end()
                    await self.begin()

    def remove(self, queue):
        self.watchers.pop(queue, None)
        if not self.watchers and self.task:
            if self.ending:
                self.ending.cancel()
            self.ending = asyncio.create_task(self.end_later())

    async def end_later(self):
        waited = 0
        while waited < KEEP_S:
            await asyncio.sleep(min(IDLE_S, KEEP_S - waited))
            waited += IDLE_S
            if self.recording and await self.recording() is False:
                break
        asyncio.ensure_future(self.end_unwatched())  # not here, because add() may cancel this

    async def end_unwatched(self):
        async with self.changing:  # a phone that comes now waits, and gets a new calculation
            if not self.watchers:
                await self.end()

    async def read(self, child):
        heard = False
        try:
            while True:
                try:
                    head = await child.stdout.readexactly(8)
                except asyncio.IncompleteReadError:
                    if heard or self.method != HDMAPPING:
                        raise
                    self.stop_feeding()
                    self.give_up(f"it ended with {await child.wait()}")
                    await self.start(RKO)
                    child = self.child
                    continue
                heard = True
                message = head + await child.stdout.readexactly(struct.unpack("<4sI", head)[1])
                if head[:4] == b"MPX1":
                    self.forget()
                elif head[:4] in (b"MPM1", b"MPM2"):
                    self.points.append(message)
                    if len(self.points) >= self.join_at:  # many small pieces cost more than one large one
                        self.points = joined(self.points)
                        self.join_at = len(self.points) + 600
                elif head[:4] == b"MPS1":
                    from .spread import thin_all  # needs numpy
                    await asyncio.to_thread(thin_all, self.points, message[8])
                    self.step = message
                elif head[:4] == b"MPP1":
                    if not self.path or abs(struct.unpack_from("<Q", message, 8)[0] - struct.unpack_from("<Q", self.path[-1], 8)[0]) >= 1_000_000_000:
                        self.path.append(message)
                    self.pose = message
                for queue, (large, with_points) in list(self.watchers.items()):
                    if (large or head[:4] not in (b"MPM2", b"MPS1")) and (with_points or head[:4] not in (b"MPM1", b"MPM2")):
                        queue.put_nowait(message)
        except asyncio.IncompleteReadError:
            self.stop_feeding()
            logging.warning("the trajectory calculation has ended")
            for queue in list(self.watchers):
                queue.put_nowait(None)

    def stop_feeding(self):
        if self.feeding:
            self.feeding.cancel()
        self.feeding = None

    async def end(self):
        self.stop_feeding()
        if self.task:
            self.task.cancel()
            if self.child.returncode is None:
                self.child.kill()
            await self.child.wait()
        self.task = None


def asks(url, token):
    """For Map: whether the gateway says that something is recorded."""
    async def recording():
        try:
            async with ClientSession(timeout=ClientTimeout(total=5)) as s, s.get(url + "/v1/status", headers={"X-Mandeye-Token": token}) as answer:
                status = await answer.json()
                return bool(status["recording"]) or status["state"] not in ("idle", "lidar_error", "storage_error")  # its first seconds have no details
        except (ClientError, asyncio.TimeoutError, ValueError, KeyError, TypeError):
            return None
    return recording


def own_page(request):
    """The sender, if it is the gateway's web page: the same host as asked here, one port lower. Otherwise None."""
    host, _, port = request.host.rpartition(":")
    if not port.isdecimal():
        return None
    page = f"http://{host}" + (f":{int(port) - 1}" if port != "81" else "")
    return page if request.headers.get("Origin") == page else None


@web.middleware
async def answer_preflight(request, handler):
    """The browser's question whether the token may be sent. It comes without the token, and gives nothing away."""
    if request.method != "OPTIONS":
        return await handler(request)
    if not own_page(request):
        return web.Response(status=403)
    return web.Response(status=204, headers={"Access-Control-Allow-Headers": "X-Mandeye-Token", "Access-Control-Allow-Methods": "GET",
                                             "Access-Control-Max-Age": "600"})


async def allow_own_page(request, response):
    response.headers["Vary"] = "Origin"
    if page := own_page(request):
        response.headers["Access-Control-Allow-Origin"] = page


LOOK_S = 2


def build(live, token, limits=configuration.Chunks(), most=configuration.Map.points_most, recording=None, methods=None):
    app = web.Application(middlewares=[answer_preflight, check_token])
    app[TOKEN] = token
    app.on_response_prepare.append(allow_own_page)
    streams = set()
    collected = None  # chunks.Chunks, made with the first request because it needs numpy

    def collecting():
        nonlocal collected
        from .chunks import Chunks
        collected = collected or Chunks(live, limits)
        return collected
    tracked = Map(most, recording, methods, collecting)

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

    async def follow(request):
        response = web.StreamResponse(headers={"Content-Type": "application/octet-stream", "Cache-Control": "no-store"})
        await response.prepare(request)
        queue = Backlog()
        streams.add(asyncio.current_task())
        try:
            await tracked.add(queue, request.query.get("new") == "1", request.query.get("large") == "1", request.query.get("points") != "0")
            queue.settle()
            while (message := await queue.get()) is not None and not queue.too_long():
                for i in range(0, len(message), PIECE):
                    await asyncio.wait_for(response.write(message[i:i + PIECE]), PIECE_S)
        except (ConnectionError, asyncio.TimeoutError):
            pass
        finally:
            tracked.remove(queue)
            streams.discard(asyncio.current_task())
        return response

    async def chunks(request):
        try:
            from .chunks import SAMPLES, THIN
        except ImportError:
            return web.json_response({"error": "no_numpy", "message": "The scanner's software is not complete: numpy is missing."}, status=503)
        try:
            q = request.query
            thin, samples = float(q.get("thin", 0.1)), int(q.get("samples", 20))
            run, first = (int(q["run"]), int(q["from"])) if "from" in q else (None, None)
            if not (THIN[0] <= thin <= THIN[1] and SAMPLES[0] <= samples <= SAMPLES[1] and (first or 0) >= 0):
                raise ValueError
        except (ValueError, KeyError):
            return web.json_response({"error": "bad_request", "message": "thin, samples, run and from must be numbers within their limits."}, status=400)
        response = web.StreamResponse(headers={"Content-Type": "application/octet-stream", "Cache-Control": "no-store"})
        await response.prepare(request)
        chunks = collecting()
        chunks.begin(thin, samples)
        streams.add(asyncio.current_task())
        try:
            async for message in chunks.messages(run, first):
                await asyncio.wait_for(response.write(message), 10)
        except (ConnectionError, asyncio.TimeoutError):
            pass
        finally:
            chunks.leave(thin, samples)
            streams.discard(asyncio.current_task())
        return response

    async def look():
        while True:
            await asyncio.sleep(LOOK_S)
            try:
                await tracked.look()
            except OSError:
                logging.exception("the other method cannot start")

    async def begin(_):
        app["mandeye_frames"] = asyncio.create_task(live.frames())
        app["mandeye_look"] = asyncio.create_task(look())

    async def end(_):
        for task in [*streams, app["mandeye_frames"], app["mandeye_look"]]:
            task.cancel()
        await tracked.end()
        if collected:
            collected.end()

    app.on_startup.append(begin)
    app.on_shutdown.append(end)
    app.router.add_get("/v1/live", stream)
    app.router.add_get("/v1/map", follow)
    app.router.add_get("/v1/chunks", chunks)
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="mandeye_gateway.live", description="Live points for the phone app")
    parser.add_argument("--config", default="/etc/mandeye-gateway.toml")
    config = configuration.load(parser.parse_args().config)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    capture().close()  # fail at once without the right to do this
    web.run_app(build(Live(), config.token, config.chunks, config.map.points_most, asks(f"http://{config.listen_address}:{config.listen_port}", config.token),
                      Methods(config.switches, config.map.program)), sock=listen(config.listen_address, config.listen_port + 1), access_log=None, print=None)
