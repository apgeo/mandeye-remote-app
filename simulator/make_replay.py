"""Prepare a file that livox_sim.py --replay plays through the real Livox driver.

usage: make_replay.py cave OUT.replay [--seconds 60] [--points-per-second 100000]
       make_replay.py recording OUT.replay FOLDER [--first N] [--files N]

cave:       an invented cave passage, walked through at 0.7 m/s; the true path is written to OUT.truth.csv
            (t, x, y, z, qx, qy, qz, qw), so that a calculated trajectory can be compared with it.
recording:  lidar*.laz and imu*.csv of a MANDEYE recording. Such files stay on the owner's machines.

File: records of  <Q time_ns><B kind: 0 motion, 1 points><H bytes>  and the payload of a Livox data packet.
Needs numpy, scipy; for recordings also laspy with lazrs.
"""
import argparse
import csv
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


def cave(out, seconds, rate):
    rng = np.random.default_rng(360)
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


def recording(out, folder, first, count):
    import laspy
    lidar = sorted(folder.rglob("lidar*.laz"))[first:][:count]
    lidar = [f for f in lidar if f.stat().st_size]
    times, clouds = [], []
    for f in lidar:
        las = laspy.read(f)
        p = np.empty(len(las.points), POINT)
        for axis in "xyz":
            p[axis] = np.round(np.asarray(las[axis]) * 1000)
        p["i"], p["tag"] = np.clip(np.asarray(las.intensity), 0, 255), 0
        clouds.append(p)
        times.append((np.asarray(las.gps_time) * 1e9).astype("u8"))
    t, points = np.concatenate(times), np.concatenate(clouds)
    order = np.argsort(t, kind="stable")
    motion = []
    for f in lidar:
        with open(f.with_name(f.name.replace("lidar", "imu").replace(".laz", ".csv"))) as g:
            text = csv.reader(g, delimiter=" ")
            names = {n: i for i, n in enumerate(next(text))}
            use = [names[c] for c in ("timestamp", "gyroX", "gyroY", "gyroZ", "accX", "accY", "accZ")]
            motion += [[float(r[i]) for i in use] for r in text if len(r) >= len(names)]
    motion = np.array(motion)
    motion = motion[np.argsort(motion[:, 0], kind="stable")]
    write(out, t[order], points[order], motion[:, 0].astype("u8"), motion[:, 1:].astype("<f4"))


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
    p.add_argument("kind", choices=("cave", "recording"))
    p.add_argument("out", type=pathlib.Path)
    p.add_argument("folder", type=pathlib.Path, nargs="?")
    p.add_argument("--seconds", type=float, default=60)
    p.add_argument("--points-per-second", type=int, default=100_000)
    p.add_argument("--first", type=int, default=0)
    p.add_argument("--files", type=int, default=24)
    a = p.parse_args()
    if a.kind == "cave":
        cave(a.out, a.seconds, a.points_per_second)
    else:
        recording(a.out, a.folder, a.first, a.files)
