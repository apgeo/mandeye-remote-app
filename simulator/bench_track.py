"""Speed and temperature of the trajectory calculation, on a PC or on a Raspberry Pi, without lidar or network.

usage: PYTHONPATH=gateway:gateway/lib/cp311-aarch64 python3 simulator/bench_track.py FILE.replay [--minutes 30]
FILE.replay comes from make_replay.py. With FILE.truth.csv beside it, the path is compared too. Prints no coordinates.
With --minutes the file is played again and again at the speed of a real recording, to see the temperature.
"""
import argparse
import json
import pathlib
import struct
import time

import numpy as np

from mandeye_gateway.live import IMU_PORT, PACKET, POINT_PORT
from mandeye_gateway.track import Packets, Tracker

HEAD = struct.Struct("<QBH")
THERMAL = pathlib.Path("/sys/class/thermal/thermal_zone0/temp")


def packets(data):
    at = 0
    while at < len(data):
        when, points, size = HEAD.unpack_from(data, at)
        at += HEAD.size
        body, count = data[at:at + size], size // 14 if points else 1
        at += size
        content = PACKET.pack(0, PACKET.size + size, 9500 if points else 0, count, 0, 0, points, 1, 0, when) + body
        yield when, b"\x45" + bytes(11) + b"\1\2\3\4" + bytes(4) + struct.pack(">HHHH", 1, POINT_PORT if points else IMU_PORT, 0, 0) + content


def compare(way, truth):
    t = np.loadtxt(truth, delimiter=",")
    way = way[way[:, 0] <= t[-1, 0]]
    want = t[np.clip(np.searchsorted(t[:, 0], way[:, 0]), 0, len(t) - 1), 1:4]
    a, b = way[:, 1:] - way[:, 1:].mean(0), want - want.mean(0)
    u, _, v = np.linalg.svd(a.T @ b)
    turn = u @ np.diag([1, 1, np.sign(np.linalg.det(u @ v))]) @ v
    error = np.linalg.norm(a @ turn - b, axis=1) * 100
    return {"true_path_m": round(float(np.linalg.norm(np.diff(want[::10], axis=0), axis=1).sum()), 1),
            "error_cm_mean": round(float(error.mean()), 1), "error_cm_max": round(float(error.max()), 1)}


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("file", type=pathlib.Path)
    a.add_argument("--minutes", type=float, default=0)
    o = a.parse_args()
    data, begin, hottest = o.file.read_bytes(), time.monotonic(), 0
    while True:
        out, took = [], []
        feed = Packets(Tracker(out.append))
        scan = feed.tracker.scan

        def timed(*args):
            nonlocal hottest
            start = time.thread_time()
            scan(*args)
            took.append((time.thread_time() - start) * 1000)
            if THERMAL.exists():
                hottest = max(hottest, int(THERMAL.read_text()) / 1000)

        feed.tracker.scan = timed
        played, used = time.monotonic(), time.thread_time()
        for when, packet in packets(data):
            if o.minutes and (wait := played + when / 1e9 - time.monotonic()) > 0.02:
                time.sleep(wait)
            feed.add(packet)
        used, seconds = time.thread_time() - used, when / 1e9
        poses = [struct.unpack_from("<QII8f", m, 8) for m in out if m[:4] == b"MPP1"]
        result = {"seconds": round(seconds), "scans": len(took), "ms_mean": round(np.mean(took), 1), "ms_95": round(float(np.percentile(took, 95)), 1),
                  "ms_max": round(max(took), 1), "core_percent": round(100 * used / seconds, 1), "breaks": poses[-1][2], "walked_m": round(poses[-1][-1], 1),
                  "points_shown": feed.tracker.shown, "mbit_per_s": round(sum(map(len, out)) * 8 / 1e6 / seconds, 2), "hottest_c": hottest or None}
        if (truth := o.file.with_suffix(".truth.csv")).exists():
            result |= compare(np.array([(p[0] / 1e9, *p[3:6]) for p in poses if p[1]]), truth)
        print(json.dumps(result), flush=True)
        if time.monotonic() - begin >= o.minutes * 60:
            break


if __name__ == "__main__":
    main()
