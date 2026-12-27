"""Exercise the simulated scanner over HTTP, as the app does, and check the files it writes.

usage: check_http.py URL DATA_DIR SCAN_SECONDS
"""
import json, pathlib, sys, time, urllib.request
base, data, seconds = sys.argv[1], pathlib.Path(sys.argv[2]), float(sys.argv[3])
get = lambda p: urllib.request.urlopen(base + p, timeout=5).read()
status = lambda: json.loads(get("/json/status"))
def wait(state, limit):
    t = time.time(); s = None
    while time.time() - t < limit:
        try:
            s = status()
            if s["state"] == state: return s, time.time() - t
        except OSError: pass
        time.sleep(.2)
    sys.exit(f"FAIL: no {state} within {limit} s, last {s and s['state']}")
s, t = wait("IDLE", 90); print(f"IDLE after {t:.1f} s, lidar {json.dumps(s['lidar'].get('LivoxLidarInfo') or s['lidar'])[:160]}")
get("/trig/stop_bag"); assert status()["state"] == "IDLE"; print("stop while idle: HTTP 200, ignored")
get("/trig/start_bag"); s, t = wait("SCANNING", 5); c0, t0 = s["lidar"].get("counters"), time.time(); print(f"SCANNING after {t:.1f} s")
time.sleep(seconds); s = status()
if c0: print("rates while scanning:", {k: round((s["lidar"]["counters"][k] - v) / (time.time() - t0)) for k, v in c0.items()}, "messages/s; m_elapsed_s =", s["lidar"]["LivoxLidarInfo"]["m_elapsed_s"])
get("/trig/stop_bag"); s, t = wait("IDLE", 30); print(f"IDLE {t:.1f} s after stop; last file {s['lastLazStatus']}")
files = sorted(data.glob("continousScanning_*/*")); laz = [f for f in files if f.suffix == ".laz"]
points = sum(json.loads(f.read_text())["lastLazStatus"]["points_count"] for f in files if f.name.startswith("status"))
assert laz and all(f.stat().st_size > 300 for f in laz) and points > 0, "FAIL: no usable LAZ files"
print(f"PASS: {len(laz)} LAZ files, {points} points, {sum(f.stat().st_size for f in files)/1e6:.1f} MB in {len(files)} files")
