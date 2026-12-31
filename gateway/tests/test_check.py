import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from made import RATE, Recording
from mandeye_gateway import check
from schema import check as fits

FOLDER = "continousScanning_0000"


class Verdicts(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())

    def judge(self, recording, watched="full", problems=(), telemetry=None, kind=FOLDER, write=True, **limits):
        if write:
            recording.write(self.root, kind)
        numbers = [f["number"] for f in recording.files]
        survey = {"segments": [{"folder": kind, "first": numbers[0], "last": numbers[-1]}], "watched": watched, "problems": list(problems), "telemetry": telemetry}
        self.result, self.files = check.check(self.root, survey, check.Limits(**limits))
        fits("RecordingCheck", {"state": "done", "share": 1, **self.result})
        return self.result["verdict"], [(r["level"], r["code"]) for r in self.result["reasons"]]

    def reason(self, code):
        return next(r for r in self.result["reasons"] if r["code"] == code)

    # --- nothing wrong ------------------------------------------------------------------------------------------------

    def test_a_good_recording_is_good_and_nothing_more_is_said(self):
        self.assertEqual(("good", []), self.judge(Recording(100)))
        values = self.result["values"]
        self.assertEqual((100, 100.0, 100.0, 3560), (values["files"], values["points_percent"], values["motion_percent"], values["memory_mb"]))
        self.assertAlmostEqual(500, values["duration_s"], 1)
        self.assertAlmostEqual(44, values["clocks_ppm"], 1)

    def test_what_real_ones_have_is_not_a_fault(self):
        r = Recording(100, state="SCANNING")
        r.files[-1]["status"]["state"] = "SCANNING"  # the power was cut
        for i, f in enumerate(r.files):
            f["status"]["lidar"]["LivoxLidarInfo"]["m_time_diff"] += 0.003 * (i % 2)
            f["status"]["lastLazStatus"]["save_duration_sec2"] = 2.5 if i % 7 == 3 else 0.2
        r.files[40]["motion"][500] = (r.files[40]["motion"][500][0] - 4.294967296, r.files[40]["motion"][500][1])
        self.assertEqual(("good", [("note", "not_stopped"), ("note", "wrong_times"), ("unknown", "not_watched")]), self.judge(r, "none"))
        self.assertEqual((200.0, 40), (self.reason("wrong_times")["at_s"], self.reason("wrong_times")["file"]))

    def test_wrong_time_of_the_first_and_of_the_last_reading_of_a_file(self):
        r = Recording(5)
        r.files[2]["motion"][0] = (r.files[2]["motion"][0][0] - 4.294967296, r.files[2]["motion"][0][1])
        r.files[3]["motion"][-1] = (r.files[3]["motion"][-1][0] - 4.294967296, r.files[3]["motion"][-1][1])
        verdict, reasons = self.judge(r)
        self.assertEqual(("good", [("note", "wrong_times")]), (verdict, reasons))

    def test_a_power_cut_while_saving(self):
        for number, (missing, whole) in enumerate(((("imu.csv", "status.json", "lidar.sn"), False), (("imu.csv", "status.json", "lidar.sn"), True), (("status.json", "lidar.sn"), True))):
            with self.subTest(number):
                r = Recording(8, state="SCANNING")
                r.files[-1].update(missing=missing, whole=whole)
                self.assertEqual(("good", [("note", "not_stopped")]), self.judge(r, kind=f"continousScanning_{number:04d}"))
                self.assertEqual(7, self.result["values"]["files"])

    # --- files --------------------------------------------------------------------------------------------------------

    def test_files_missing_empty_or_cut_in_the_middle(self):
        r = Recording(20)
        r.files[5]["missing"] = r.files[6]["missing"] = ("lidar.laz", "imu.csv", "status.json", "lidar.sn")
        r.files[9]["whole"] = False
        r.files[12]["points"] = r.files[12]["status"]["lastLazStatus"]["points_count"] = 0
        r.write(self.root)
        with open(os.path.join(self.root, FOLDER, "lidar0014.laz"), "wb"):
            pass
        verdict, reasons = self.judge(r, write=False)
        self.assertEqual("bad", verdict)
        self.assertLessEqual({("bad", "files_missing"), ("bad", "files_damaged"), ("bad", "files_empty"), ("bad", "motion_missing")}, set(reasons))
        self.assertIn("2 files", self.reason("files_missing")["text"])
        self.assertEqual((5, 25.0), (self.reason("files_missing")["file"], self.reason("files_missing")["at_s"]))
        self.assertEqual(9, self.reason("files_damaged")["file"])
        self.assertIn("2 files", self.reason("files_empty")["text"])
        self.assertAlmostEqual(80, self.result["values"]["points_percent"], delta=2)  # 4 of 20 have none

    def test_no_motion_data(self):
        r = Recording(12)
        r.files[3]["missing"] = ("imu.csv",)
        self.assertIn(("bad", "motion_files_missing"), self.judge(r)[1])
        r = Recording(12)
        for f in r.files:
            f["motion"] = []
        verdict, reasons = self.judge(r, kind="continousScanning_0001")
        self.assertEqual(("bad", True), (verdict, ("bad", "motion_files_missing") in reasons))
        os.mkdir(os.path.join(self.root, "continousScanning_0001", check.OTHER_MOTION))  # a scanner with a sensor of its own for that
        self.assertEqual(("unknown", [("unknown", "rate")]), self.judge(r, kind="continousScanning_0001", write=False))

    def test_motion_data_cut_by_a_full_disk(self):
        r = Recording(12)
        r.files[4]["motion"] = r.files[4]["motion"][:600]
        verdict, reasons = self.judge(r)
        self.assertEqual(("bad", [("bad", "motion_missing")]), (verdict, reasons))
        self.assertIn("2.0 s", self.reason("motion_missing")["text"])

    def test_nothing_there(self):
        self.assertEqual(("bad", [("bad", "nothing")]), self.judge(Recording(3), write=False))

    # --- what the lidar sent -------------------------------------------------------------------------------------------

    def test_the_lidar_paused(self):
        for seconds, verdict in ((0.05, "good"), (0.3, "look"), (4.0, "bad"), (30.0, "bad")):
            with self.subTest(seconds):
                r = Recording(12)
                r.silence(6, seconds)
                found = self.judge(r, kind=f"continousScanning_{round(seconds * 100):04d}")
                self.assertEqual(verdict, found[0])
                self.assertEqual([] if verdict == "good" else [(verdict, "points_missing"), (verdict, "motion_missing")], found[1])
                if seconds == 4.0:
                    self.assertIn("4.0 s in 1 file. At 0:00:30, file 0006.", self.reason("points_missing")["text"])

    def test_points_lost_on_the_way(self):
        r = Recording(12)
        r.later(6, points=-round(0.5 * RATE))
        self.assertEqual(("look", [("look", "points_missing")]), self.judge(r))

    def test_half_of_the_points_all_the_time(self):
        self.assertEqual("bad", self.judge(Recording(12, rate=RATE / 2))[0])  # of a lidar that was measured
        verdict, reasons = self.judge(Recording(12, model=10), kind="continousScanning_0001")  # of one that was not
        self.assertEqual(("unknown", [("unknown", "rate")]), (verdict, reasons))
        self.assertEqual("good", self.judge(Recording(12, model=9, rate=2 * RATE), kind="continousScanning_0002")[0])
        self.assertEqual("unknown", self.judge(Recording(12, model=9, rate=1.5 * RATE), kind="continousScanning_0003")[0])

    def test_no_packet_at_all_in_some_files(self):
        r = Recording(12)
        for f in r.files[8:]:  # it never came back
            f["motion"], f["points"] = [], 0
            f["status"]["lastLazStatus"]["points_count"] = 0
            f["status"]["lidar"] = {**r.files[7]["status"]["lidar"], "data_flowing": False}
        verdict, reasons = self.judge(r)
        self.assertEqual("bad", verdict)
        self.assertIn(("bad", "points_missing"), reasons)
        self.assertNotIn(("bad", "motion_files_missing"), reasons)
        self.assertIn("nothing came in 4 files", self.reason("points_missing")["text"])

    def test_hardly_any_points(self):
        r = Recording(12)
        for f in r.files[3:5]:
            f["points"] = f["status"]["lastLazStatus"]["points_count"] = 900
        self.assertEqual(("look", [("look", "few_points")]), self.judge(r))

    # --- clocks -------------------------------------------------------------------------------------------------------

    def test_the_lidars_clock_jumps(self):
        for number, (by, verdict) in enumerate(((0.3, "look"), (-0.3, "look"), (7.0, "bad"), (-20.0, "bad"))):
            with self.subTest(by):
                r = Recording(12)
                for f in r.files[6:]:
                    f["motion"] = [(a + by, b) for a, b in f["motion"]]
                    f["status"]["lidar"]["LivoxLidarInfo"]["m_time_diff"] = abs(f["status"]["lidar"]["LivoxLidarInfo"]["m_time_diff"] - by)
                r.later(6, by)
                self.assertEqual((verdict, [(verdict, "lidar_clock_jumped")]), self.judge(r, kind=f"continousScanning_{number:04d}"))
                self.assertEqual(6, self.reason("lidar_clock_jumped")["file"])

    def test_somebody_sets_the_scanners_clock(self):
        r = Recording(140)
        for f in r.files[70:]:
            f["motion"] = [(a, b + 7200) for a, b in f["motion"]]
            f["status"]["lidar"]["LivoxLidarInfo"]["m_time_diff"] += 7200
        self.assertEqual(("good", [("note", "scanner_clock_moved")]), self.judge(r))
        self.assertAlmostEqual(44, self.result["values"]["clocks_ppm"], 0)

    def test_the_scanners_clock_is_set_in_the_middle_of_a_file(self):
        r = Recording(12)
        r.files[6]["motion"] = [(a, b + 7200 * (k > 400)) for k, (a, b) in enumerate(r.files[6]["motion"])]
        self.assertNotEqual("bad", self.judge(r)[0])

    def test_clocks_drift_apart(self):
        self.assertEqual(("look", [("look", "clock_drift")]), self.judge(Recording(100, ppm=500)))
        self.assertEqual("good", self.judge(Recording(100, ppm=-60), kind="continousScanning_0001")[0])

    def test_not_synchronised(self):
        def of(which):
            r = Recording(12)
            for f in r.files[which]:
                f["status"]["lidar"]["is_synced"] = False
            return r
        self.assertEqual(("good", [("note", "not_synced")]), self.judge(of(slice(None))))
        self.assertEqual(("look", [("look", "not_synced")]), self.judge(of(slice(4, 8)), kind="continousScanning_0001"))
        r = of(slice(None))
        for f in r.files:
            multi = f["status"]["lidar"]["multi"]
            for key in ("lidar", "imu", "timestamps"):
                multi[key] *= 2
        self.assertIn(("bad", "not_synced"), self.judge(r, kind="continousScanning_0002")[1])

    # --- saving -------------------------------------------------------------------------------------------------------

    def test_saving(self):
        r = Recording(12)
        r.files[3]["status"]["lastLazStatus"]["save_duration_sec2"] = 6.0
        self.assertEqual(("good", [("note", "save_slow")]), self.judge(r))
        r.files[3]["status"]["lastLazStatus"]["decimation_step"] = 3
        self.assertEqual(("look", [("look", "points_thinned")]), self.judge(r))

    def test_failed_saves_of_every_version(self):
        r = Recording(12)  # 0.82 does not say so, but it still names the file before
        r.files[5]["status"]["lastLazStatus"] = r.files[4]["status"]["lastLazStatus"]
        self.assertEqual(("bad", [("bad", "save_failed")]), self.judge(r))
        r = Recording(12)
        for i, f in enumerate(r.files):
            f["status"]["saveErrors"] = {"total": 2 + (i >= 5), "consecutive": 0}
        self.assertEqual(("bad", [("bad", "save_failed")]), self.judge(r, kind="continousScanning_0001"))
        for f in r.files:
            f["status"]["saveErrors"] = {"total": 2, "consecutive": 0}  # of an earlier recording
        self.assertEqual("good", self.judge(r, kind="continousScanning_0002")[0])

    # --- the computer and the lidar itself ----------------------------------------------------------------------------

    def test_conditions_that_did_not_harm_are_only_mentioned(self):
        r = Recording(12)
        r.files[3]["status"].update(cpu_temp_c=84.0, mem_available_mb=120)
        self.assertEqual(("good", [("note", "hot"), ("note", "memory_low")]), self.judge(r))

    def test_what_the_lidar_reports(self):
        r = Recording(24)
        for i, f in enumerate(r.files):
            f["status"]["lidar"]["multi"]["LivoxLidarInfo"][0]["fault_codes"] = [0x0104 << 16 | 2] * (i % 2) + [0x0113 << 16 | 4] * (i == 7) + [0x0201 << 16 | 2, 0x0402 << 16 | 3]
        self.assertEqual(("look", [("look", "lidar_dirty"), ("look", "lidar_fault")]), self.judge(r))
        self.assertIn("motion sensor", self.reason("lidar_fault")["text"])

    def test_what_the_service_saw(self):
        problem = lambda code, severity="warning": {"code": code, "severity": severity, "lidar": None, "at_s": 12.0, "lasted_s": 4.0}  # noqa: E731
        self.assertEqual(("look", [("look", "under_voltage")]), self.judge(Recording(), problems=[problem("under_voltage")]))
        self.assertIn("0:00:12, for 4.0 s: The scanner's supply voltage is too low.", self.reason("under_voltage")["text"])
        self.assertEqual("bad", self.judge(Recording(), problems=[problem("save_failed", "critical")])[0])
        self.assertEqual(("good", []), self.judge(Recording(), problems=[problem("storage_low"), problem("storage_very_low", "critical")]))
        self.assertEqual("look", self.judge(Recording(), problems=[problem("of_a_newer_version", "critical")])[0])
        r = Recording()
        r.silence(6, 4)
        self.assertNotIn(("look", "lidar_lost"), self.judge(r, problems=[problem("lidar_lost", "critical")])[1])  # said already, and better

    # --- what is not known is not good ---------------------------------------------------------------------------------

    def test_without_status_files(self):
        r = Recording()
        for f in r.files:
            f["missing"] = ("status.json",)
        verdict, reasons = self.judge(r)
        self.assertEqual("unknown", verdict)
        self.assertIn(("unknown", "status"), reasons)

    def test_status_files_of_another_maker_or_damaged(self):
        for number, status in enumerate(({"lidar": {"OusterClient": {}}, "state": "SCANNING"}, {"lidar": None}, [1], {"lidar": {"multi": {"lidar": "x", "imu": [True]}, "LivoxLidarInfo": {"timestamp": "NULL"}}})):
            with self.subTest(number):
                r = Recording()
                for f in r.files:
                    f["status"] = status
                self.assertEqual("unknown", self.judge(r, kind=f"continousScanning_{number:04d}")[0])

    def test_a_single_damaged_status_is_bridged_by_the_motion_data(self):
        r = Recording(20)
        r.files[7]["status"] = "half a fi"
        self.assertEqual("good", self.judge(r)[0])

    def test_a_still_scan(self):
        r = Recording(1, seconds=30.0)
        r.files[0]["status"]["state"] = "STOPING_STOP_SCAN"
        self.assertEqual(("good", []), self.judge(r, kind="stopScans_0000"))
        r.files[0]["points"] = r.files[0]["status"]["lastLazStatus"]["points_count"] = 1_500_000  # no echo from half of them, or lost? Only one file, so nobody can tell
        self.assertEqual(("unknown", [("unknown", "rate")]), self.judge(r, kind="stopScans_0001"))

    def test_two_lidars(self):
        r = Recording(12)
        for i, f in enumerate(r.files):
            f["status"]["lidar"]["multi"]["LivoxLidarInfo"] = [{"dev_type": 41, "point_packets": round((i + 1) * 5 * RATE), "imu_packets": (i + 1) * 1000},
                                                               {"dev_type": 41, "point_packets": round((i + 1) * 5 * RATE) - (300 if i > 5 else 0), "imu_packets": (i + 1) * 1000}]
        self.assertEqual(("look", [("look", "points_missing")]), self.judge(r))

    # --- parts --------------------------------------------------------------------------------------------------------

    def test_the_recorder_started_again(self):
        Recording(6).write(self.root)
        second = Recording(6)
        for f in second.files:
            f["motion"] = [(a + 60, b + 60) for a, b in f["motion"]]
        second.write(self.root, "continousScanning_0001")
        survey = {"segments": [{"folder": FOLDER, "first": 0, "last": 5}, {"folder": "continousScanning_0001", "first": 0, "last": 5}], "watched": "full", "problems": []}
        result, _ = check.check(self.root, survey)
        self.assertEqual(("look", ["parts"]), (result["verdict"], [r["code"] for r in result["reasons"]]))

    def test_stop_while_a_file_is_being_written(self):
        """That file says so in its status already, and then comes the last one"""
        r = Recording(6)
        r.files[-2]["status"]["state"] = "STOPPING"
        self.assertEqual(("good", []), self.judge(r))

    def test_two_recordings_in_one_folder(self):
        Recording(6).write(self.root)
        second = Recording(6, first=6)
        for f in second.files:
            f["motion"] = [(a + 600, b + 600) for a, b in f["motion"]]
        second.later(0, 600, points=900_000, motion=200_000)
        second.write(self.root)
        r = Recording(12)
        self.assertEqual(("good", [("note", "several")]), self.judge(r, write=False))


class Program(unittest.TestCase):
    def run_it(self, *args):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["check", *args]), contextlib.redirect_stdout(io.TextIOWrapper(raw := io.BytesIO(), encoding="utf-8")) as out, self.assertRaises(SystemExit) as end:
            check.main()
        out.flush()
        return end.exception.code, raw.getvalue().decode()

    def test_a_folder_a_stick_and_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            place = Recording().write(root)
            code, text = self.run_it(place, "--files")
            self.assertEqual(0, code)
            self.assertIn("Good", text)
            self.assertIn("Not known: Low voltage", text)
            self.assertEqual(12, sum(" 0.160" in line for line in text.splitlines()))
            r = Recording()
            r.silence(3, 9)
            r.write(root, "continousScanning_0001")
            before = {p: os.stat(os.path.join(root, p)).st_mtime_ns for p in os.listdir(root)}
            code, text = self.run_it(root, "--json", "--files")
            self.assertEqual((3, ["bad", "good"]), (code, sorted(json.loads(line)["verdict"] for line in text.splitlines())))
            self.assertEqual(before, {p: os.stat(os.path.join(root, p)).st_mtime_ns for p in os.listdir(root)})
        with tempfile.TemporaryDirectory() as empty:
            self.assertIn("no recording", self.run_it(empty)[0])
