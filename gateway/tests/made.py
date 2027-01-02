"""Recordings as the recorder writes them, with whatever fault is wanted. Nothing in them is from a real one."""
import json
import os
import struct

RATE = 100_000 / 96
BEGIN = 1_700_000_000.0  # when the lidar's clock says that it began


def laz(points, whole=True):
    head = bytearray(227)
    head[:4] = b"LASF"
    struct.pack_into("<II", head, 96, 227, 0)
    struct.pack_into("<I", head, 107, points)
    return bytes(head) + (struct.pack("<q", 227 + 8 + 50) + bytes(50) + struct.pack("<II", 0, 1) if whole else struct.pack("<q", -1) + bytes(30))


class Recording:
    """Change .files before write(). Each file: its number, points, seconds, motion [(lidar's time, scanner's time)], and the status"""

    def __init__(self, files=12, seconds=5.0, model=41, ppm=44, first=0, state="SCANNING", rate=RATE):
        self.files = []
        t, points, motion = 0.0, 10_000, 1_900
        for i in range(files):
            times = [(BEGIN + t + 0.005 * k, BEGIN + (t + 0.005 * k) * (1 + ppm / 1e6) + 0.003) for k in range(round(seconds * 200))]
            t += seconds
            points, motion = points + round(seconds * rate), motion + len(times)
            number = first + i
            self.files.append({"number": number, "points": round(seconds * rate) * 96, "whole": True, "motion": times, "missing": (), "status": {
                "version": "0.82", "state": state, "cpu_temp_c": 41.0, "mem_available_mb": 3560, "mem_total_mb": 4045, "gnss": {"nmea": "not to be read"},
                "lidar": {"is_synced": True, "data_flowing": True, "counters": {"lidar": points, "imu": motion},
                          "multi": {"LivoxLidarInfo": [{"dev_type": model, "sn": "SIM0001"}], "lidar": [points], "imu": [motion], "timestamps": [round((BEGIN + t) * 1e9)]},
                          "LivoxLidarInfo": {"dev_type": model, "timestamp": round((BEGIN + t) * 1e9), "m_sessionStart": BEGIN * 1e9, "m_time_diff": 0.003 + t * ppm / 1e6}},
                "lastLazStatus": {"filename": f"/media/usb/x/lidar{number:04d}.laz", "points_count": round(seconds * rate) * 96, "save_duration_sec2": 0.16, "decimation_step": 1}}})
        self.files[-1]["status"]["state"] = "STOPPING"

    def later(self, file, seconds=0.0, points=0, motion=0):
        """From this file on: the lidar's clock is so much ahead, and so many packets more were counted (negative: fewer)"""
        for f in self.files[file:]:
            lidar = f["status"]["lidar"]
            for key, by in (("lidar", points), ("imu", motion)):
                lidar["counters"][key] += by
                lidar["multi"][key][0] += by
            lidar["LivoxLidarInfo"]["timestamp"] += round(seconds * 1e9)
            lidar["multi"]["timestamps"][0] += round(seconds * 1e9)

    def silence(self, file, seconds):
        """The lidar pauses in the middle of a file, and all after it comes later"""
        half = len(self.files[file]["motion"]) // 2
        for i, f in enumerate(self.files[file:]):
            f["motion"] = [(a + seconds, b + seconds) if i or k >= half else (a, b) for k, (a, b) in enumerate(f["motion"])]
        self.later(file, seconds)

    def write(self, root, folder="continousScanning_0000"):
        place = os.path.join(root, folder)
        os.makedirs(place, exist_ok=True)
        for f in self.files:
            n = f["number"]
            for name, data in ((f"lidar{n:04d}.laz", laz(f["points"], f["whole"])), (f"lidar{n:04d}.sn", b"0 SIM0001\n"), (f"status{n:04d}.json", json.dumps(f["status"], indent=4).encode()),
                               (f"imu{n:04d}.csv", ("timestamp gyroX gyroY gyroZ accX accY accZ imuId timestampUnix\n" + "".join(
                                   f"{round(a * 1e9)} 0 0 0 0 0 1 {f.get('id', 0)} {round(b * 1000)}\n" for a, b in f["motion"])).encode())):
                if name.split(str(n).zfill(4))[0] + os.path.splitext(name)[1] not in f["missing"]:
                    with open(os.path.join(place, name), "wb") as out:
                        out.write(data)
        return place
