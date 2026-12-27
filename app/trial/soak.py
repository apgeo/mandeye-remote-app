"""Long recording with and without the app: files, points and memory.

usage: soak.py CTL_DIR APK MINUTES DATA_DIR      ANDROID_HOME, ADB as for phone.py; emulators 5594 and 5596
Four scanners at the same time: 100,000 and 200,000 points/s, each once with the app and once without gateway and app.
"""
import json
import os
import pathlib
import struct
import subprocess
import sys
import time
import urllib.request

import phone
from phone import Scanner


def laz_points(path):
    head = path.open("rb").read(375)
    return struct.unpack_from("<Q", head, 247)[0] if head[25] >= 4 else struct.unpack_from("<I", head, 107)[0]


def memory(container):
    """Resident memory in MB of controller and gateway."""
    out = subprocess.run(["docker", "exec", container, "ps", "-eo", "rss=,args="], capture_output=True, text=True).stdout
    find = lambda what: round(sum(int(l.split()[0]) for l in out.splitlines() if what in l and "sh -c" not in l and "start.sh" not in l) / 1024)  # noqa: E731
    return find("control_program"), find("mandeye_gateway")


def app_memory(serial):
    out = subprocess.run([phone.ADB[0], "-s", serial, "shell", "dumpsys", "meminfo", phone.APP], capture_output=True, text=True).stdout
    line = next((l for l in out.splitlines() if "TOTAL PSS:" in l), "")
    return round(int(line.split()[2]) / 1024) if line else 0


def result(folder, rate):
    files = sorted(f for f in folder.rglob("lidar*.laz"))
    runs, bad = {}, 0
    for f in files:
        bad += f.stat().st_size == 0
        runs.setdefault(f.parent, []).append((int(f.stem[-4:]), laz_points(f) if f.stat().st_size else 0))
    run = max(runs.values(), key=len)
    numbers = [n for n, _ in run]
    middle = [p for _, p in run[1:-1]]
    return {"folders": len(runs), "files": len(run), "missing": len(set(range(numbers[0], numbers[-1] + 1)) - set(numbers)), "empty": bad,
            "points_million": round(sum(p for _, p in run) / 1e6, 2), "smallest_file": min(middle), "largest_file": max(middle)}


def main():
    ctl, apk, minutes, data = sys.argv[1], sys.argv[2], float(sys.argv[3]), pathlib.Path(sys.argv[4])
    runs = {}
    for rate, serial in ((100000, "emulator-5594"), (200000, "emulator-5596")):
        phone.ADB[2] = serial
        phone.adb("install", "-r", "-g", apk, timeout=180)
        for app in (True, False):
            name = f"soak-{rate // 1000}k-{'app' if app else 'alone'}"
            folder = data / name
            folder.mkdir(parents=True)
            s = Scanner(name, ctl, DISK_MB="", DATA=folder, POINTS_PER_SECOND=rate, **({} if app else {"GATEWAY_PORT": ""}))
            runs[name] = {"scanner": s, "rate": rate, "serial": serial if app else None, "folder": folder}
            if app:  # connected during the recording that the scanner begins by itself
                phone.READER = phone.reader()
                s.state("recording", 60)
                phone.connect(s, "Recording")
                phone.READER.kill()
                if rate == 200000:
                    phone.adb("shell", "input", "keyevent", "223")  # one phone stays lit, one is locked
    end, samples = time.time() + minutes * 60, []
    while time.time() < end:
        for name, r in runs.items():
            samples.append([round(time.time()), name, *memory(r["scanner"].name), app_memory(r["serial"]) if r["serial"] else 0])
        (data / "samples.json").write_text(json.dumps(samples))
        time.sleep(max(0, min(60, minutes * 6, end - time.time())))
    failed = False
    for name, r in runs.items():
        urllib.request.urlopen(r["scanner"].controller + "/trig/stop_bag", timeout=15).read()
    time.sleep(12)
    for name, r in runs.items():
        out = result(r["folder"], r["rate"])
        mine = [s for s in samples if s[1] == name]
        half = mine[len(mine) // 2:]
        out["memory_mb"] = {part: [mine[0][i], half[0][i], half[-1][i], max(s[i] for s in mine)] for part, i in (("controller", 2), ("gateway", 3), ("app", 4))}
        out["alerts"] = subprocess.run(f"docker logs mandeye-trial-{name} 2>&1 | grep -c 'alert '", shell=True, capture_output=True, text=True).stdout.strip()
        failed |= out["missing"] > 0 or out["empty"] > 0 or out["folders"] != 1
        print(name, json.dumps(out), flush=True)
        subprocess.run(["docker", "rm", "-f", r["scanner"].name], capture_output=True)
    print("memory_mb: start, half-way, end, highest")
    sys.exit(failed)


if __name__ == "__main__":
    main()
