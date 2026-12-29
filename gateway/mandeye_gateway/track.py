"""Live trajectory and map for the phone: a preview, the recording itself is processed later as always.

Started by mandeye_gateway.live as a child process, which passes on what this one writes to its standard output:
  4s "MPX1"  I 0                     everything so far is void: a new map begins
  4s "MPP1"  I 48   Q time ns, lidar clock   I status   I breaks   3f place in m   4f turn x, y, z, w   f metres walked
                    status: 0 waiting for the lidar, 1 following, 2 poor view, 3 lost, a new part begins
  4s "MPM1"  I 8*n  n points as in live.py, but in the map's frame (z up, origin where the map began)
  4s "MPM2"  I 12+8*n  3i a place in cm, then n points counted from there: what is more than 320 m from the origin
  4s "MPS1"  I 4    I step: the map has become large. From now on it has only the points whose rank() is below 256 >> step,
                    evenly spread; the receiver takes the others out of what it has
Uses RKO-LIO (MIT licence) and numpy.
"""
import math
import os
import select
import struct
import sys
import time

import numpy as np
from rko_lio import rko_lio_pybind as rko  # its Python part would need many more packages

from .live import FORMATS, IMU_PORT, PACKET, capture, split

G = 9.80665
SCAN_NS = 100_000_000
POINTS_PER_SCAN = 3000    # more does not make it better, see research/odometry.py
NEAR, FAR = 0.2, 60.0
GRID = 0.3                # of the map that new scans are compared with
CELL_BITS = 3             # of the points sent to the phone: one for every 8 x 8 x 8 cm
MAX_SHOWN = 4_000_000     # then every second point is given up
REACH, PLACES = 32000, 20000  # cm: how far from its place a point can be, and the distance between two places
GAP_NS = 1_500_000_000    # after a longer time without points the place is a guess
MAX_SPEED = 4.0           # m/s; faster means the calculation has slipped
WAITING, FOLLOWING, POOR, LOST = range(4)
LAYOUT = {kind: np.dtype({"names": ["p"], "formats": [("<i4" if size == 14 else "<i2", 3)], "itemsize": size}) for kind, (_, size) in FORMATS.items()}
TO_METRES = {1: 0.001, 2: 0.01}


def yaw(m):
    return math.atan2(m[1, 0], m[0, 0])


def quaternion(m):
    """x, y, z, w of a rotation matrix"""
    w = math.sqrt(max(0.0, 1 + m[0, 0] + m[1, 1] + m[2, 2])) / 2
    x, y, z = (math.copysign(math.sqrt(max(0.0, 1 + 2 * m[i, i] - np.trace(m))) / 2, d)
               for i, d in enumerate((m[2, 1] - m[1, 2], m[0, 2] - m[2, 0], m[1, 0] - m[0, 1])))
    return x, y, z, w


def rank(cm):
    """0 to 255 for each point (rows of x, y, z in cm), the same for a whole cell. The apps calculate the same: live/tiles.ts, MapTiles.kt"""
    x, y, z = ((cm[:, i].astype(np.int64) >> CELL_BITS).astype(np.uint32) for i in range(3))
    h = x * np.uint32(73856093) ^ y * np.uint32(19349669) ^ z * np.uint32(83492791)
    h = (h ^ h >> np.uint32(15)) * np.uint32(0x2C1B3C6D)
    return (h ^ h >> np.uint32(12)) & np.uint32(255)


def thin(message, step):
    """A message with points, without those that the map no longer has"""
    head = 8 if message[:4] == b"MPM1" else 20
    points = np.frombuffer(message, "<i2", offset=head).reshape(-1, 4)
    place = np.frombuffer(message, "<i4", 3, 8) if head == 20 else 0
    points = points[rank(points[:, :3] + place) < 256 >> step]
    return message[:4] + struct.pack("<I", head - 8 + 8 * len(points)) + message[8:head] + points.tobytes()


class Tracker:
    """Takes scans and motion data, keeps the place. `write` gets the messages."""

    def __init__(self, write, most=MAX_SHOWN):
        self.write = write
        self.most = most
        self.breaks = 0
        self.walked = 0.0
        self.pose = np.eye(4)
        self.end = None
        self.marked = np.zeros(3)
        self.shown = np.zeros(256, int)  # by rank
        self.step = 0
        self.seen = np.zeros(1 << 25, bool)  # 32 MB; a few points in a hundred are wrongly taken as already shown
        self.lost_until = 0
        self.fresh()
        write(b"MPX1" + struct.pack("<I", 0))

    def fresh(self):
        config = rko._LIOConfig()
        for name, value in dict(voxel_size=GRID, max_num_threads=1, min_range=NEAR, max_range=FAR, initialization_phase=True).items():
            setattr(config, name, value)
        self.lio = rko._LIO(config)
        self.offset = None
        self.scans = 0

    def lose(self, now):
        self.breaks += 1
        self.lost_until = now + 4_000_000_000
        self.fresh()

    def scan(self, points, times, motion):
        """One tenth of a second. points in m, times in ns; motion: rows of ns, gyro in rad/s, acceleration in g"""
        end = int(times[-1])
        if self.end is not None and self.scans and (int(times[0]) - self.end > GAP_NS or end < self.end):
            self.lose(end)
        before, self.end = self.end, end
        for row in motion:
            self.lio.add_imu_measurement(row[4:7] * G, row[1:4], int(row[0]))
        distance = np.linalg.norm(points, axis=1)
        good = (distance > NEAR) & (distance < FAR)
        poor = good.sum() < 0.3 * len(good) or good.sum() < 200
        if good.sum() < 50:
            return self.tell(end, POOR)
        try:
            straight = np.asarray(self.lio.register_scan(rko._Vector3sVector(points[good]), rko._VectorInt64(times[good]), int(times[good][0]), end))
        except Exception as e:  # RKO-LIO's own error type: nothing fits
            print("lost:", e, file=sys.stderr)
            self.lose(end)
            return self.tell(end, LOST)
        self.scans += 1
        if self.scans < 3:  # it is still finding out what is up
            return self.tell(end, WAITING)
        here = np.asarray(self.lio.pose())
        if not np.isfinite(here).all():
            self.lose(end)
            return self.tell(end, LOST)
        if self.offset is None:  # a new part begins where the last one ended, looking the same way
            turn = yaw(self.pose) - yaw(here) if self.breaks else -yaw(here)
            c, s = math.cos(turn), math.sin(turn)
            self.offset = np.array([[c, -s, 0, 0], [s, c, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1.0]])
            self.offset[:3, 3] = self.pose[:3, 3] - (self.offset @ here)[:3, 3]
        pose = self.offset @ here
        if before and np.linalg.norm(pose[:3, 3] - self.pose[:3, 3]) > MAX_SPEED * max(0.1, (end - before) / 1e9):
            self.lose(end)
            return self.tell(end, LOST)
        self.pose = pose
        if (step := np.linalg.norm(pose[:3, 3] - self.marked)) > 0.25:  # not the swaying of a scanner at rest
            self.walked += step
            self.marked = pose[:3, 3].copy()
        self.tell(end, LOST if end < self.lost_until else POOR if poor else FOLLOWING)
        self.show(straight @ pose[:3, :3].T + pose[:3, 3])

    def tell(self, when, status):
        m = self.pose
        self.write(b"MPP1" + struct.pack("<IQII8f", 48, when, status, self.breaks, *m[:3, 3], *quaternion(m[:3, :3]), self.walked))

    def show(self, points):
        cm = np.round(points * 100).astype(np.int64)
        ranks = rank(cm)
        kept = ranks < 256 >> self.step
        cm, ranks = cm[kept], ranks[kept]
        cell = cm >> CELL_BITS
        key = (cell[:, 0] * 73856093 ^ cell[:, 1] * 19349669 ^ cell[:, 2] * 83492791) & (len(self.seen) - 1)
        key, first = np.unique(key, return_index=True)
        new = ~self.seen[key]
        self.seen[key[new]] = True
        cm, ranks = cm[first[new]], ranks[first[new]]
        self.shown += np.bincount(ranks, minlength=256)
        near = (np.abs(cm) < REACH).all(axis=1)
        self.send(b"MPM1", b"", cm[near])
        far = cm[~near]
        places = np.round(far / PLACES).astype(np.int64) * PLACES
        for place in np.unique(places, axis=0):
            self.send(b"MPM2", struct.pack("<3i", *place), far[(places == place).all(axis=1)] - place)
        while self.shown[:256 >> self.step].sum() > self.most and self.step < 8:
            self.step += 1
            self.write(b"MPS1" + struct.pack("<II", 4, self.step))

    def send(self, kind, place, cm):
        if len(cm):
            out = np.zeros((len(cm), 4), "<i2")
            out[:, :3], out[:, 3] = cm, 255
            self.write(kind + struct.pack("<I", len(place) + 8 * len(cm)) + place + out.tobytes())


class Packets:
    """Lidar packets in, scans of a tenth of a second out. Uses the first lidar only."""

    def __init__(self, tracker):
        self.tracker = tracker
        self.source = None
        self.begin = None
        self.points, self.motion = [], []

    def add(self, data):
        """True for points"""
        port, source, data = split(data)
        if len(data) < PACKET.size or source != (self.source or source):
            return
        self.source = source
        _, length, interval, count, _, _, kind, _, _, when = PACKET.unpack_from(data)
        if port == IMU_PORT:
            if len(data) >= PACKET.size + 24:
                values = struct.unpack_from("<6f", data, PACKET.size)
                if all(abs(v) < 100 for v in values):
                    self.motion.append((when, *values))
            return
        if kind not in LAYOUT or length > len(data) or length < PACKET.size + count * FORMATS[kind][1] or not count:
            return
        if self.begin is None:
            self.begin = when
        if not 0 <= when - self.begin < SCAN_NS:
            self.finish()
            self.begin = when
        self.points.append((when, interval * 100, kind, count, data))  # interval: from first to last point, in 0.1 us
        return True

    def finish(self):
        packets, self.points = self.points, []
        if not packets:
            return
        clouds = [np.frombuffer(d, LAYOUT[kind], count, PACKET.size)["p"] * TO_METRES[kind] for _, _, kind, count, d in packets]
        times = [when + np.arange(count) * (length // max(1, count - 1)) for when, length, _, count, _ in packets]
        points, times = np.concatenate(clouds), np.concatenate(times).astype(np.int64)
        step = max(1, round(len(points) / POINTS_PER_SCAN))
        points, times = points[::step], times[::step]
        order = np.argsort(times, kind="stable")
        end = times[order[-1]]
        now = [m for m in self.motion if m[0] <= end]
        self.motion = [m for m in self.motion if m[0] > end][-400:]
        self.tracker.scan(points[order], times[order], np.array(now))


def main():
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)  # RKO-LIO prints; only messages may go to the parent
    source = capture()
    packets = Packets(Tracker(out.write, *map(int, sys.argv[1:])))
    parent, last = os.getppid(), time.monotonic()
    while os.getppid() == parent:
        ready = select.select([source], [], [], 0.5)[0]
        for _ in range(200 if ready else 0):
            try:
                data, address = source.recvfrom(2048)
            except BlockingIOError:
                break
            if address[2] != 4:  # PACKET_OUTGOING: seen twice on the loopback interface
                if packets.add(data):
                    last = time.monotonic()
        if time.monotonic() - last > 1:  # no points, although motion data may still come
            packets.tracker.tell(packets.tracker.end or 0, WAITING)
            last = time.monotonic()
        out.flush()


if __name__ == "__main__":
    try:
        main()
    except (BrokenPipeError, KeyboardInterrupt):
        pass
