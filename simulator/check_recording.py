"""Is a recording complete? For comparing recordings with and without the phone. Prints counts only, no contents.

usage: check_recording.py FOLDER ...      (needs numpy, laspy, lazrs; every folder with lidar*.laz below is one line)
"""
import csv
import json
import pathlib
import sys
from collections import Counter

import laspy
import numpy as np


def gaps(times, limit):
    """Number of jumps longer than `limit` seconds, and their total"""
    d = np.diff(np.sort(times))
    d = d[d > limit]
    return {"count": len(d), "seconds": round(float(d.sum()), 2)}


def check(folder):
    lidar = sorted(folder.glob("lidar*.laz"))
    number = [int("".join(c for c in f.stem if c.isdigit())[-4:]) for f in lidar]
    names = {kind: {f.stem[len(kind):] for f in folder.glob(kind + "*") if f.stat().st_size} for kind in ("lidar", "imu", "status")}
    points, times, broken, motion = [], [], [], []
    for f in lidar:
        if not f.stat().st_size:
            continue
        try:
            las = laspy.read(f)
            t = np.asarray(las.gps_time)
            points.append(len(t))
            times.append(np.unique(np.round(t, 3)))  # to 1 ms
        except Exception:  # whatever is wrong with it, it cannot be read
            broken.append(f)
    for f in sorted(folder.glob("imu*.csv")):
        with open(f) as g:
            rows = csv.reader(g, delimiter=" ")
            next(rows, None)
            motion += [float(r[0]) / 1e9 for r in rows if r and r[0]]
    t = np.concatenate(times) if times else np.zeros(1)
    states = Counter()
    for f in folder.glob("status*.json"):
        try:
            states[json.loads(f.read_text()).get("state", "?")] += 1
        except ValueError:
            states["unreadable"] += 1
    return {"files": len(lidar), "missing_numbers": len(set(range(min(number), max(number) + 1)) - set(number)), "empty": sum(not f.stat().st_size for f in lidar),
            "unreadable": len(broken), "without_motion_file": len(names["lidar"] - names["imu"]), "seconds": round(float(np.ptp(t))),
            "points_per_s": round(sum(points) / max(1, np.ptp(t))), "point_gaps_over_50_ms": gaps(t, 0.05),
            "motion_per_s": round(len(motion) / max(1, np.ptp(motion))) if motion else 0, "motion_gaps_over_50_ms": gaps(np.array(motion), 0.05) if motion else None,
            "states": dict(states)}


for root in map(pathlib.Path, sys.argv[1:]):
    for i, folder in enumerate(sorted({f.parent for f in root.rglob("lidar*.laz")})):
        print(f"{root.name}[{i}]", json.dumps(check(folder)), flush=True)
