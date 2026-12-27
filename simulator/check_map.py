"""Follows /v1/map while livox_sim.py replays the invented cave, and compares with its true path.

usage: check_map.py URL CAVE.truth.csv SECONDS     (needs numpy, scipy)
"""
import collections
import struct
import sys
import time
import urllib.request

import numpy as np
from scipy.spatial.transform import Rotation

url, truth, seconds = sys.argv[1], np.loadtxt(sys.argv[2], delimiter=","), float(sys.argv[3])
r = urllib.request.urlopen(urllib.request.Request(url + "/v1/map?new=1", headers={"X-Mandeye-Token": "simulated-scanner"}), timeout=20)
begin, poses, points, size, late = time.time(), [], 0, 0, []
status = collections.Counter()
while time.time() - begin < seconds:
    magic, n = struct.unpack("<4sI", r.read(8))
    body = r.read(n)
    size += 8 + n
    if magic == b"MPM1":
        points += n // 8
    elif magic == b"MPP1":
        p = struct.unpack("<QII8f", body)
        status[("waiting", "following", "poor", "lost")[p[1]]] += 1
        if p[1] in (1, 2):
            poses.append((p[0] / 1e9, *p[3:6]))
            late.append(time.time() - p[0] / 1e9)
        last = p
p = np.array(poses)
best = None
length = truth[-1, 0] + 0.005
for shift in np.arange(0, length, 0.05):  # where in the replay did we begin?
    at = shift + p[:, 0] - p[0, 0]
    if at[-1] > length:
        break
    q = truth[np.clip(np.searchsorted(truth[:, 0], at), 0, len(truth) - 1), 1:4]
    a, b = p[:, 1:] - p[:, 1:].mean(0), q - q.mean(0)
    turn = Rotation.align_vectors(b, a)[0]
    error = np.linalg.norm(turn.apply(a) - b, axis=1)
    if best is None or error.mean() < best[0]:
        best = error.mean(), error.max(), shift, np.degrees(np.arccos(np.clip(turn.as_matrix()[2, 2], -1, 1))), np.linalg.norm(np.diff(q[::10], axis=0), axis=1).sum()
print(dict(status), f"breaks {last[2]}, walked {last[-1]:.1f} m, {points / 1000:.0f} thousand points, {size * 8 / 1e6 / seconds:.2f} Mbit/s, delay {np.median(late) * 1000:.0f} ms")
if best:
    print(f"error mean {best[0] * 100:.1f} cm, max {best[1] * 100:.1f} cm over {best[4]:.1f} m; upright within {best[3]:.1f} degrees")
