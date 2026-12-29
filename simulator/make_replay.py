"""Prepare a file that livox_sim.py --replay plays through the real Livox driver.

usage: make_replay.py cave OUT.replay [--seconds 60] [--points-per-second 100000]
       make_replay.py ring OUT.replay [--seconds 60] [--points-per-second 100000] [--visit N]
       make_replay.py recording OUT.replay FOLDER [--first N] [--files N] [--lidar ID]

cave:       an invented cave passage, walked through at 0.7 m/s; the true path is written to OUT.truth.csv
            (t, x, y, z, qx, qy, qz, qw), so that a calculated trajectory can be compared with it.
ring:       an invented passage of 40 m that comes back to its beginning, one lap with 5 s of rest. Played again and again it
            is a walk in laps without a jump: for the check at a closed loop, and for going on in an earlier map. Another
            --visit has other noise, sways differently, keeps to another side and looks another way: the same cave on another day.
recording:  lidar*.laz and imu*.csv of a MANDEYE recording. Such files stay on the owner's machines. Prints only counts.

File: records of  <Q time_ns><B kind: 0 motion, 1 points><H bytes>  and the payload of a Livox data packet.
Needs numpy, scipy; for recordings also laspy with lazrs.
"""
import argparse
import pathlib
import struct

import numpy as np

PER_PACKET = 96
POINT = np.dtype([("x", "<i4"), ("y", "<i4"), ("z", "<i4"), ("i", "u1"), ("tag", "u1")])
G = 9.81


def centre(x):
    return 3 * np.sin(x / 8), 0.5 * np.sin(x / 5)


def clearance(p, length):
    """Roughly the distance to the wall; negative behind it."""
    x, y, z = p
    cy, cz = centre(x)
    a, r = np.arctan2(z - cz, y - cy), np.hypot(y - cy, z - cz)
    wall = 1.7 + 0.3 * np.sin(1.3 * x) + 0.25 * np.sin(3 * a + x) + 0.1 * np.sin(7 * a - 2.3 * x) + 0.04 * np.sin(23 * a + 9 * x)
    return np.minimum(np.minimum(wall - r, x + 4), length - x)


def path(t):
    """Position and rotation of the scanner: 3 s at rest, then walking with a swaying, slightly tilted scanner."""
    from scipy.spatial.transform import Rotation
    w = np.clip(t - 3, 0, None)
    gain = 1 - np.exp(-(w ** 2) / 2)  # smooth start
    x = 0.7 * (w - np.sqrt(np.pi / 2) * __import__("scipy.special", fromlist=["erf"]).erf(w / np.sqrt(2)))
    cy, cz = centre(x)
    slope = 3 / 8 * np.cos(x / 8)
    p = np.stack([x, cy + 0.05 * gain * np.sin(2 * np.pi * 0.9 * t), cz - 0.2 + 0.03 * gain * np.sin(2 * np.pi * 1.8 * t)])
    yaw = np.arctan(slope) + gain * 0.25 * np.sin(0.7 * t)
    pitch, roll = 0.1 + gain * 0.12 * np.sin(1.1 * t), gain * 0.1 * np.sin(0.8 * t + 1)
    return p, Rotation.from_euler("ZYX", np.stack([yaw, pitch, roll], -1))


RING, REST, RAMP = 40.0, 5.0, 1.5


def ring_clearance(p, _):
    x, y, z = p
    radius = RING / 2 / np.pi
    phi, side = np.arctan2(x, radius - y), radius - np.hypot(x, y - radius)
    up = z - 0.4 * np.sin(3 * phi)
    a, r = np.arctan2(up, side), np.hypot(up, side)
    return 1.7 + 0.3 * np.sin(8 * phi) + 0.25 * np.sin(3 * a + 5 * phi) + 0.1 * np.sin(7 * a - 13 * phi) + 0.04 * np.sin(23 * a + 57 * phi) - r


def ring_path(t, seconds, visit=0):
    from scipy.spatial.transform import Rotation
    walk = seconds - REST
    w = np.clip(t % seconds - REST, 0, walk)
    edge = np.minimum(np.minimum(w, walk - w), RAMP)  # speed and swaying begin and end softly
    gain = 0.5 - 0.5 * np.cos(np.pi * edge / RAMP)
    near = edge / 2 - RAMP / 2 / np.pi * np.sin(np.pi * edge / RAMP)
    gone = np.where(w < RAMP, near, np.where(w > walk - RAMP, walk - RAMP - near, w - RAMP / 2)) / (walk - RAMP)
    phi, radius = 2 * np.pi * gone, RING / 2 / np.pi
    aside, other = 0.35 * np.sin(2.4 * visit), 0.9 + 0.13 * np.cos(2 * visit)
    inside = radius + aside + 0.05 * gain * np.sin(2 * np.pi * other * w)
    p = np.stack([inside * np.sin(phi), radius - inside * np.cos(phi), 0.4 * np.sin(3 * phi) - 0.2 - 0.1 * abs(aside) + 0.03 * gain * np.sin(2 * np.pi * 2 * other * w)])
    yaw = phi + gain * (0.9 * np.sin(2.1 * visit) + 0.25 * np.sin(0.7 * w + visit))
    pitch, roll = 0.1 + gain * 0.12 * np.sin(1.1 * w), gain * 0.1 * np.sin(0.8 * w + 1)
    return p, Rotation.from_euler("ZYX", np.stack([yaw, pitch, roll], -1))


def cave(out, seconds, rate, path=path, clearance=clearance, seed=360):
    rng = np.random.default_rng(seed)
    n = int(seconds * rate) // PER_PACKET * PER_PACKET
    t = np.arange(n) / rate
    length = 0.7 * seconds + 6
    azimuth = 2 * np.pi * 10.07 * t + (np.arange(n) % 4) * np.pi / 2
    elevation = np.radians(22.5 + 29.5 * np.sin(2 * np.pi * 183.3 * t + (np.arange(n) % 4) * 0.4))  # -7 to 52 degrees
    ray = np.stack([np.cos(elevation) * np.cos(azimuth), np.cos(elevation) * np.sin(azimuth), np.sin(elevation)], -1)
    distance = np.empty(n)
    for a in range(0, n, 1_000_000):
        part = slice(a, a + 1_000_000)
        p, r = path(t[part])
        d, far = r.apply(ray[part]).T, np.full(p.shape[1], 0.3)
        for _ in range(60):
            far = np.clip(far + 0.6 * clearance(p + far * d, length), 0.1, 40)
        distance[part] = far
    hit = (ray * (distance + rng.normal(0, 0.015, n))[:, None] * 1000).round().astype("<i4")
    points = np.empty(n, POINT)
    points["x"], points["y"], points["z"] = hit.T
    points["i"], points["tag"] = np.clip(120 / (1 + distance), 1, 255).astype("u1"), 0

    ti, h = np.arange(int(seconds * 200)) / 200, 1e-3
    (before, _), (here, rot), (after, turned) = path(ti - h), path(ti), path(ti + h)
    force = rot.inv().apply(((after - 2 * here + before) / h ** 2).T + [0, 0, G]) / G + rng.normal(0, 0.003, (len(ti), 3))
    gyro = (rot.inv() * turned).as_rotvec() / h + rng.normal(0, 0.003, (len(ti), 3))
    imu = np.hstack([gyro, force]).astype("<f4")
    with open(out.with_suffix(".truth.csv"), "w") as f:
        f.writelines(",".join(f"{v:.6f}" for v in (a, *p, *q)) + "\n" for a, p, q in zip(ti, here.T, rot.as_quat()))
    write(out, (t * 1e9).astype("u8"), points, (ti * 1e9).astype("u8"), imu)


def motion_of(file, lidar):
    """Times in ns, and gyroscope (rad/s) with acceleration (g). Old files have no line with names."""
    with open(file) as f:
        lines = [line.split() for line in f]
    names = ["timestamp", "gyroX", "gyroY", "gyroZ", "accX", "accY", "accZ", "imuId"]
    if lines and not lines[0][0][:1].isdigit():
        names = lines.pop(0)
    use = [names.index(c) for c in ("timestamp", "gyroX", "gyroY", "gyroZ", "accX", "accY", "accZ")]
    which = names.index("imuId") if "imuId" in names else -1
    rows = [r for r in lines if len(r) > max(use) and (which < 0 or len(r) <= which or int(float(r[which])) == lidar)]
    t = np.array([int(float(r[use[0]])) for r in rows], "i8")
    return t, np.array([[float(r[i]) for i in use[1:]] for r in rows], "<f4").reshape(-1, 6)


def packets(t, most):
    """Where packets begin: after a hole in the time, or when one is full."""
    edges = np.concatenate([[0], np.flatnonzero(np.diff(t) > 500_000) + 1, [len(t)]])
    return [int(i) for a, b in zip(edges[:-1], edges[1:]) for i in range(a, b, most)]


def recording(out, folder, first, count, lidar):
    """One file after the other, so that the memory needed does not grow with the recording."""
    import laspy
    files = [f for f in sorted(folder.rglob("lidar*.laz")) if f.stat().st_size][first:][:count]
    held, zero, most, end, numbers = [], None, 0, 0, [0, 0]
    with open(out, "wb") as f:
        def put(records):
            for when, kind, data in records:
                f.write(struct.pack("<QBH", max(0, when - zero), kind, len(data)) + data)
                numbers[kind] += len(data) // (POINT.itemsize if kind else 24)

        for file in files:
            las = laspy.read(file)
            mine = np.asarray(las.user_data) == lidar
            points = np.empty(int(mine.sum()), POINT)
            for axis in "xyz":
                points[axis] = np.round(np.asarray(las[axis])[mine] * 1000)
            points["i"], points["tag"] = np.clip(np.asarray(las.intensity)[mine], 0, 255), 0
            t = np.round(np.asarray(las.gps_time)[mine] * 1e9).astype("i8")
            order = np.argsort(t, kind="stable")
            t, points = t[order], points[order]
            if not most and len(t) > 1:
                # "mandeye-odometry play" takes 10 us from point to point of a packet. For a lidar with another rate the
                # packets are made so small that no point is off by more than a quarter of a millisecond.
                most = int(np.clip(250_000 / max(1, abs(np.median(np.diff(t)) - 10_000)), 8, PER_PACKET))
            begins = packets(t, most or PER_PACKET)
            new = [(int(t[a]), 1, points[a:b].tobytes()) for a, b in zip(begins, [*begins[1:], len(t)])]
            ti, motion = motion_of(file.with_name(file.name.replace("lidar", "imu").replace(".laz", ".csv")), lidar)
            new += [(int(a), 0, m.tobytes()) for a, m in zip(ti, motion)]
            if not new:
                continue
            new.sort(key=lambda r: r[0])
            if zero is None:
                zero = new[0][0]
            if new[0][0] < end - 1_000_000_000:  # the clock was set back
                put(held)
                held = []
            held = sorted(held + new, key=lambda r: r[0])
            end = held[-1][0]
            ready = sum(r[0] <= end - 500_000_000 for r in held)  # the next file may overlap
            put(held[:ready])
            held = held[ready:]
        put(held)
    if zero is None:
        raise SystemExit("nothing found: no lidar*.laz with data of this lidar")
    print(f"{out.name}: {len(files)} files, {(end - zero) / 1e9:.1f} s, {numbers[1] / 1e6:.1f} million points, {numbers[0]} motion records")
    return zero


def write(out, t, points, ti, imu):
    n = len(points) // PER_PACKET
    starts = t[:n * PER_PACKET:PER_PACKET]
    zero = min(starts[0], ti[0])
    records = sorted([(int(a), 1, i) for i, a in enumerate(starts)] + [(int(a), 0, i) for i, a in enumerate(ti)])
    with open(out, "wb") as f:
        for when, kind, i in records:
            data = (points[i * PER_PACKET:(i + 1) * PER_PACKET] if kind else imu[i]).tobytes()
            f.write(struct.pack("<QBH", when - int(zero), kind, len(data)) + data)
    print(f"{out.name}: {(records[-1][0] - zero) / 1e9:.1f} s, {n * PER_PACKET / 1e6:.1f} million points, {len(imu)} motion records")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("kind", choices=("cave", "ring", "recording"))
    p.add_argument("out", type=pathlib.Path)
    p.add_argument("folder", type=pathlib.Path, nargs="?")
    p.add_argument("--seconds", type=float, default=60)
    p.add_argument("--visit", type=int, default=0, help="of the ring")
    p.add_argument("--points-per-second", type=int, default=100_000)
    p.add_argument("--first", type=int, default=0)
    p.add_argument("--files", type=int, default=24)
    p.add_argument("--lidar", type=int, default=0, help="which one, if several were recorded")
    a = p.parse_args()
    if a.kind == "cave":
        cave(a.out, a.seconds, a.points_per_second)
    elif a.kind == "ring":
        cave(a.out, a.seconds, a.points_per_second, lambda t: ring_path(t, a.seconds, a.visit), ring_clearance, 360 + a.visit)
    else:
        recording(a.out, a.folder, a.first, a.files, a.lidar)
