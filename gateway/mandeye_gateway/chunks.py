"""Thinned points and motion data for a phone that calculates the way itself (odometry/ in this repository).

GET /v1/chunks?thin=0.1&samples=20   (header X-Mandeye-Token) answers with an endless sequence of messages, about ten per
second, little-endian. Each holds `samples` motion samples and the points measured from the first of them up to the first
of the next message, one point per cube of `thin` metres (0: all points). A hole of more than half a second in the motion
data ends a message early, so it may hold fewer samples:
  4s "MLC1"   I size of the rest in bytes
  I  run: another number means that the numbers begin again     I  number of this chunk, consecutive
  Q  time of the first motion sample in ns, lidar clock
  H  motion samples   H  1: the lidar's clock has jumped before this chunk   H  lidar packets missed since the last chunk
  H  thin in mm       I  measurements before thinning    I  of these, without an echo
  5H of these, nearer than 0.1, 0.2, 0.3, 0.5 and 1 m    H  0
  I  number of points
  then per motion sample   i  ns since the first     3f  turning in rad/s     3f  acceleration in g
  then per point, in one Q, from the lowest bit:
     18 bits each for x, y, z in mm plus 131072, lidar frame; 5 bits number of its motion sample; 5 bits brightness

The last chunks are kept ([chunks] in config.toml). After a lost link the phone asks for the rest with &run=RUN&from=NUMBER.
What is no longer there is named first:
  4s "MLG1"   I 12   I run   I first and   I last number of the missing chunks

Collecting starts with the first request and goes on for a while without one. Needs numpy, like track.py. First lidar only.
"""
import asyncio
import collections
import logging
import math
import secrets
import struct
import time

import numpy as np

from .live import CENTIMETRES, FORMATS, IMU_PORT, MILLIMETRES, PACKET, split

HEAD = struct.Struct("<4sIIIQHHHHII5HHI")
SAMPLE = np.dtype([("after", "<i4"), ("values", "<f4", 6)])
LAYOUT = {kind: np.dtype({"names": ["p", "b"], "formats": [("<i4" if size == 14 else "<i2", 3), "u1"], "offsets": [0, size - 2], "itemsize": size})
          for kind, (_, size) in FORMATS.items()}
TO_MM = {MILLIMETRES: 1, CENTIMETRES: 10}
NEAR_MM = (100, 200, 300, 500, 1000)
HALF = 1 << 17
LATEST_NS = 10_000_000   # a point after its motion sample
WAIT_NS = 50_000_000     # for points that are still on their way
JUMP_NS = 5_000_000_000  # the lidar's clock may run ahead of this computer's by so much more than before; a pause does not do that
HOLE_NS = 500_000_000    # in the motion data: ends a chunk, so that nothing is taken as measured during it
LONGEST_NS = 2_000_000_000  # of a chunk; the times in it have 32 bits
KEEP_NS = 1_000_000_000  # points older than this wait for motion data that will not come any more
THIN, SAMPLES = (0.0, 1.0), (5, 32)


def thin(points, cell):
    """Numbers of the points to keep: one of every cube, from any time. Always taking the first one would make the way less exact."""
    n = len(points)
    if cell <= 0 or not n:
        return np.arange(n)
    stride = n * 5 // 8 | 1
    while math.gcd(stride, n) != 1:
        stride += 2
    order = np.arange(n) * stride % n
    c = np.floor(points[order] / (cell * 1000)).astype(np.int64) & 0x1FFFFF
    _, first = np.unique(c[:, 0] << 42 | c[:, 1] << 21 | c[:, 2], return_index=True)
    return np.sort(order[first])


class Chunker:
    """Packets in, messages out. `done` gets number and message."""

    def __init__(self, done, cell=0.1, samples=20):
        self.done = done
        self.cell, self.samples = cell, samples
        self.run = secrets.randbits(32)
        self.number = 0
        self.source = None
        self.motion, self.packets = [], []
        self.newest = self.expected = None
        self.missed = 0
        self.jumped = False
        self.ahead = None  # of this computer's clock, ns; the most seen, because packets can come late but not early

    def packet(self, data, now=None):
        now = time.monotonic_ns() if now is None else now
        port, source, data = split(data)
        if len(data) < PACKET.size or source != (self.source or source):
            return
        _, length, interval, count, number, _, kind, _, _, when = PACKET.unpack_from(data)
        if port == IMU_PORT:
            if len(data) < PACKET.size + 24:
                return
            values = struct.unpack_from("<6f", data, PACKET.size)
            if not all(abs(v) < 100 for v in values):  # also false for "not a number"
                return
            if self.motion and (when <= self.motion[-1][0] or when - now > self.ahead + JUMP_NS):
                self.motion, self.packets, self.newest, self.jumped, self.ahead = [], [], None, True, None
            self.ahead = when - now if self.ahead is None else max(self.ahead, when - now)
            self.motion.append((when, *values))
        elif kind in LAYOUT and count and length <= len(data) and length >= PACKET.size + count * FORMATS[kind][1]:
            if self.expected not in (None, number) and number != 0:
                self.missed += (number - self.expected) % 65536
            self.expected = (number + 1) % 65536
            self.packets.append((when, interval * 100, kind, count, data))
            self.newest = when
            if abs(when - self.packets[0][0]) > KEEP_NS * 5 // 4:  # not with every packet
                self.packets = [p for p in self.packets if abs(when - p[0]) <= KEEP_NS]
        else:
            return
        self.source = source
        while count := self.ready():
            last, following = self.motion[count - 1][0], self.motion[count][0]
            end = following if following - last <= LATEST_NS else last
            if (self.newest or 0) < end and self.motion[-1][0] - end < WAIT_NS:
                return
            self.finish(count, end)

    def ready(self):
        """How many motion samples the next chunk gets, 0 while there are too few."""
        m = self.motion
        if m and m[-1][0] - m[0][0] > HOLE_NS:  # rare, so the rest costs nothing
            for i in range(1, min(len(m), self.samples + 1)):
                if m[i][0] - m[i - 1][0] > HOLE_NS or m[i][0] - m[0][0] > LONGEST_NS:
                    return i
        return self.samples if len(m) > self.samples else 0

    def finish(self, count, end):
        motion, self.motion = np.array(self.motion[:count], dtype=object), self.motion[count:]
        now, self.packets = [p for p in self.packets if p[0] < end], [p for p in self.packets if p[0] + p[1] >= end]
        begin = int(motion[0, 0])
        when = np.array([t - begin for t in motion[:, 0]], np.int64)
        if now:
            raw = [np.frombuffer(d, LAYOUT[kind], count, PACKET.size) for _, _, kind, count, d in now]
            points = np.concatenate([r["p"].astype(np.int64) * TO_MM[p[2]] for r, p in zip(raw, now)])
            bright = np.concatenate([r["b"] for r in raw])
            times = np.concatenate([p[0] - begin + np.arange(p[3]) * (p[1] // max(1, p[3] - 1)) for p in now])
            sample = np.searchsorted(when, times, side="right") - 1
            good = (times >= 0) & (times < end - begin)
            good[good] = times[good] - when[sample[good]] <= LATEST_NS
            points, bright, sample = points[good], bright[good], sample[good]
        else:
            points, bright, sample = np.zeros((0, 3), np.int64), np.zeros(0, "u1"), np.zeros(0, np.int64)
        distance = np.sqrt((points * points).sum(axis=1))
        returns, echo = len(points), distance > 0
        near = [min(65535, int((distance[echo] < limit).sum())) for limit in NEAR_MM]
        good = (distance >= NEAR_MM[0]) & (np.abs(points) < HALF).all(axis=1)
        points, bright, sample = points[good], bright[good], sample[good]
        keep = thin(points, self.cell)
        p = (points[keep] + HALF).astype(np.uint64)
        packed = (p[:, 0] | p[:, 1] << np.uint64(18) | p[:, 2] << np.uint64(36) | sample[keep].astype(np.uint64) << np.uint64(54)
                  | (bright[keep] >> 3).astype(np.uint64) << np.uint64(59))
        samples = np.zeros(len(motion), SAMPLE)
        samples["after"], samples["values"] = when, motion[:, 1:].astype("<f4")
        body = samples.tobytes() + packed.astype("<u8").tobytes()
        head = HEAD.pack(b"MLC1", HEAD.size - 8 + len(body), self.run, self.number, begin, len(motion), self.jumped, min(self.missed, 65535),
                         round(self.cell * 1000), returns, returns - int(echo.sum()), *near, 0, len(keep))
        self.missed, self.jumped = 0, False
        self.number += 1
        self.done(self.number - 1, head + body)


class Chunks:
    """Collects while someone wants it, and keeps the last ones."""

    def __init__(self, live, limits):
        self.live, self.limits = live, limits
        self.kept = collections.deque()  # number, time, message
        self.size = 0
        self.fresh = asyncio.Event()
        self.chunker = self.ending = None
        self.wishes = []  # cell and samples of every reader

    def keep(self, number, message):
        now = time.monotonic()
        self.kept.append((number, now, message))
        self.size += len(message)
        while self.kept and (now - self.kept[0][1] > self.limits.keep_s or self.size > self.limits.keep_mb * 1e6):
            self.size -= len(self.kept.popleft()[2])
        self.fresh.set()
        self.fresh = asyncio.Event()

    def packet(self, data):
        self.chunker.packet(data)

    def begin(self, cell, samples):
        if self.ending:
            self.ending.cancel()
            self.ending = None
        if self.chunker is None:
            self.chunker = Chunker(self.keep)
            self.live.tap(self.packet)
        self.wishes.append((cell, samples))
        self.settle()

    def settle(self):
        """All get the same, from the next chunk on: the most points that anybody wants, for that one may be a phone and another the scanner itself"""
        self.chunker.cell, self.chunker.samples = min(cell for cell, _ in self.wishes), self.wishes[-1][1]

    def leave(self, cell, samples):
        self.wishes.remove((cell, samples))
        if self.wishes and self.chunker:
            self.settle()
        elif self.chunker:
            self.ending = asyncio.get_running_loop().call_later(self.limits.linger_s, self.end)

    def end(self):
        if self.chunker:
            self.live.untap(self.packet)
            logging.info("chunks: %d made", self.chunker.number)
        self.chunker = self.ending = None
        self.kept.clear()
        self.size = 0

    async def messages(self, run=None, first=None):
        """For one phone, for ever. `run` and `first` say where it wants to go on."""
        chunker = self.chunker
        following = chunker.number
        if first is not None:
            oldest = self.kept[0][0] if self.kept else chunker.number
            following = first if run == chunker.run and first <= chunker.number else oldest
        while self.chunker is chunker:
            fresh = self.fresh
            oldest = self.kept[0][0] if self.kept else chunker.number
            if following < oldest:
                yield b"MLG1" + struct.pack("<IIII", 12, chunker.run, following, oldest - 1)
                following = oldest
            elif following < chunker.number:
                message = self.kept[following - oldest][2]
                following += 1
                yield message
            else:
                await fresh.wait()
