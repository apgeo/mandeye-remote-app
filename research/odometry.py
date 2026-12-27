"""Compares odometry programs under the MIT licence on files from simulator/make_replay.py.

usage: odometry.py FILE.replay [--program rko|kiss] [--voxel 0.3] [--near 0.4] [--keep 1.0] [--gap START:SECONDS] [--gap-imu]

Prints one line of JSON: processor time per scan of 0.1 s (one thread), and error against FILE.truth.csv if there is one. Without the truth:
length of the path, and `blur`, the median thickness of the walls in the resulting map (smaller is better).
Prints no coordinates, so it can be used on recordings that must stay on the owner's machines.
Needs numpy, scipy, rko_lio, kiss-icp.
"""
import argparse
import json
import pathlib
import struct
import time

import numpy as np

G = 9.80665


def load(path, keep, gap, gap_imu, near=0.4):
    """Scans of 0.1 s: (end_ns, points in m, times in ns), and motion records (ns, gyro, acceleration)."""
    data, at, head = path.read_bytes(), 0, struct.Struct("<QBH")
    times, clouds, imu = [], [], []
    while at < len(data):
        when, kind, size = head.unpack_from(data, at)
        at += head.size
        if kind:
            times.append(when)
            clouds.append(np.frombuffer(data, [("p", "<i4", 3), ("r", "u1", 2)], size // 14, at)["p"])
        else:
            imu.append((when, *struct.unpack_from("<6f", data, at)))
        at += size
    points, start = np.array(clouds), np.array(times, "i8")
    step = np.median(np.diff(start)) / points.shape[1]
    when = (start[:, None] + (np.arange(points.shape[1]) * step)[None]).astype("i8").ravel()
    points = points.reshape(-1, 3) / 1000
    distance = np.linalg.norm(points, axis=1)
    ok = (distance > near) & (distance < 60)  # not the person carrying the scanner
    if keep < 1:
        ok &= np.random.default_rng(1).random(len(ok)) < keep
    if gap:
        ok &= (when < gap[0] * 1e9) | (when >= (gap[0] + gap[1]) * 1e9)
    points, when, imu = points[ok], when[ok], np.array(imu)
    if gap and gap_imu:
        imu = imu[(imu[:, 0] < gap[0] * 1e9) | (imu[:, 0] >= (gap[0] + gap[1]) * 1e9)]
    scan = when // 100_000_000
    cuts = np.flatnonzero(np.diff(scan)) + 1
    return [(int(t[-1]), p, t) for p, t in zip(np.split(points, cuts), np.split(when, cuts))], imu


def rko(scans, imu, voxel):
    from rko_lio.config import LIOConfig
    from rko_lio.lio import LIO
    lio = LIO(LIOConfig(voxel_size=voxel, max_num_threads=1, min_range=0.1, max_range=60, deskew=True))
    i = 0
    for end, p, t in scans:
        begin = time.thread_time()
        while i < len(imu) and imu[i, 0] <= end:
            lio.add_imu_measurement(imu[i, 4:7] * G, imu[i, 1:4], int(imu[i, 0]))
            i += 1
        if i:
            lio.register_scan(p, t)
        yield time.thread_time() - begin, np.array(lio.pose())


def kiss(scans, imu, voxel):
    from kiss_icp.config import KISSConfig
    from kiss_icp.kiss_icp import KissICP
    config = KISSConfig()
    config.mapping.voxel_size, config.data.max_range, config.data.min_range = voxel, 60, 0.1
    config.registration.max_num_threads = 1
    k = KissICP(config)
    for _, p, t in scans:
        begin = time.thread_time()
        k.register_frame(p, (t - t[0]) / max(1, t[-1] - t[0]))
        yield time.thread_time() - begin, k.last_pose.copy()


def blur(scans, poses):
    """Median thickness in cm of the walls: smallest extent of the neighbourhood of map points."""
    from scipy.spatial import cKDTree
    rng, world, when = np.random.default_rng(2), [], []
    for i, ((_, p, _), pose) in enumerate(zip(scans, poses)):
        p = p[rng.random(len(p)) < 0.03]  # taken as rigid during 0.1 s; the same for every program
        world.append(p @ pose[:3, :3].T + pose[:3, 3])
        when.append(np.full(len(p), i))
    world = np.concatenate(world)
    if not np.isfinite(world).all():
        return None
    tree = cKDTree(world)
    thick = []
    for near in tree.query_ball_point(world[rng.choice(len(world), 3000)], 0.25):
        if len(near) >= 20:
            thick.append(np.sqrt(max(0, np.linalg.eigvalsh(np.cov(world[near].T))[0])))
    return round(float(np.median(thick)) * 100, 2) if thick else None


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("file", type=pathlib.Path)
    a.add_argument("--program", choices=("rko", "kiss"), default="rko")
    a.add_argument("--voxel", type=float, default=0.3)
    a.add_argument("--keep", type=float, default=1.0)
    a.add_argument("--near", type=float, default=0.4, help="ignore points closer than this, in m")
    a.add_argument("--gap")
    a.add_argument("--gap-imu", action="store_true", help="motion data is missing in the gap too, as on a phone that lost the link")
    o = a.parse_args()
    scans, imu = load(o.file, o.keep, tuple(map(float, o.gap.split(":"))) if o.gap else None, o.gap_imu, o.near)
    took, poses = zip(*{"rko": rko, "kiss": kiss}[o.program](scans, imu, o.voxel))
    took, place = np.array(took) * 1000, np.array([p[:3, 3] for p in poses])
    out = {"program": o.program, "voxel": o.voxel, "near": o.near, "keep": o.keep, "gap": o.gap and o.gap + (" motion too" if o.gap_imu else ""), "seconds": round((scans[-1][0] - scans[0][0]) / 1e9, 1),
           "ms_mean": round(took.mean(), 1), "ms_95": round(np.percentile(took, 95), 1), "ms_max": round(took.max(), 1), "too_late": int((took > 100).sum()),
           "path_m": round(float(np.linalg.norm(np.diff(place[::10], axis=0), axis=1).sum()), 1)}
    truth = o.file.with_suffix(".truth.csv")
    if truth.exists():
        from scipy.spatial.transform import Rotation
        t = np.loadtxt(truth, delimiter=",")
        at = np.clip(np.searchsorted(t[:, 0], [s[0] / 1e9 for s in scans]), 0, len(t) - 1)
        turn = Rotation.align_vectors(t[at, 1:4] - t[at, 1:4].mean(0), place - place.mean(0))[0]  # free choice of the coordinate system
        error = np.linalg.norm(turn.apply(place - place.mean(0)) + t[at, 1:4].mean(0) - t[at, 1:4], axis=1)
        out |= {"true_path_m": round(float(np.linalg.norm(np.diff(t[at[::10], 1:4], axis=0), axis=1).sum()), 1),
                "error_cm_mean": round(error.mean() * 100, 1), "error_cm_max": round(error.max() * 100, 1)}
    out["blur_cm"] = blur(scans, poses)
    print(json.dumps(out), flush=True)


if __name__ == "__main__":
    main()
