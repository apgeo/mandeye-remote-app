import csv
import os
import pathlib
import tempfile
import unittest

from mandeye_gateway.config import Notes
from mandeye_gateway.sample import Sample
from mandeye_gateway.surveys import SLOTS, Store, Tracker
from schema import check


class Disk(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root, self.time, self.n, self.run = pathlib.Path(self.dir.name), 1_800_000_000.0, 0, -1
        self.restart_controller()
        self.new_gateway()

    def new_gateway(self):
        self.t = Tracker(Store(str(self.root)), lambda: self.time, Notes())

    def restart_controller(self):
        self.run, self.n = self.run + 1, 0
        self.folders = {"continuous": str(self.root / f"continousScanning_{self.run:04d}"), "still": str(self.root / f"stopScans_{self.run:04d}")}
        for f in self.folders.values():
            os.makedirs(f, exist_ok=True)

    def save(self, kind="continuous"):
        (pathlib.Path(self.folders[kind]) / f"lidar{self.n:04d}.laz").write_bytes(bytes(100))
        (pathlib.Path(self.folders[kind]) / f"imu{self.n:04d}.csv").write_bytes(bytes(10))
        self.n += 1

    def see(self, *states, seconds=1):
        for state in states:
            for _ in range(seconds):
                self.time += 1
                self.t.update(Sample(state=state, folders={} if state in ("offline", "starting") else self.folders), self.time)

    def record(self, files=3, end=True):
        self.see("recording")
        for _ in range(files):
            self.save()
            self.see("recording", seconds=5)
        if end:
            self.see("saving")
            self.save()
            self.see("idle")

    def list(self):
        result = self.t.list(True)
        check("SurveyList", result)
        return result["surveys"]

    def segments(self, survey):
        return [(s["folder"][-4:], s["first"], s["last"]) for s in survey["segments"]]

    def mark(self, survey, name="m1", at=7.0, **more):
        return self.t.mark(survey, name, {"kind": "Junction", "text": None, "at_s": at, "place": None, "phone_time": None, **more})

    def test_marks_find_their_file_and_can_be_sent_twice(self):
        self.see("idle")
        self.see("recording")
        for _ in range(3):
            self.see("recording", seconds=5)
            self.save()
            path = pathlib.Path(self.folders["continuous"]) / f"lidar{self.n - 1:04d}.laz"
            os.utime(path, (self.time, self.time))
        survey = self.list()[0]["id"]
        for name, at in (("late", 14.0), ("early", 2.0), ("now", 17.0), ("late", 14.0)):
            check("Survey", self.mark(survey, name, at))
        self.assertEqual([(m["id"], m["file"]) for m in self.list()[0]["marks"]], [("early", 0), ("late", 2), ("now", 3)])
        self.t.unmark(survey, "early")
        self.new_gateway()
        self.assertEqual([m["id"] for m in self.list()[0]["marks"]], ["late", "now"])
        self.assertIsNone(self.mark("nothing"))
        self.t.settings.max_marks = 2
        self.assertEqual(self.mark(survey, "more"), "full")
        self.assertEqual(self.mark(survey, "now", text="changed", at=17.0)["marks"][1]["text"], "changed")

    def test_notes_are_written_beside_the_recording_never_inside(self):
        self.see("idle")
        self.t.expect({"name": "Gang ä/1", "project": "Cave", "team": None, "note": "wet; low"}, None, self.time)
        self.record(end=False)
        before = {f: sorted(os.listdir(f)) for f in self.folders.values()}
        survey = self.list()[0]["id"]
        self.mark(survey, text="left, \"down\"", place=[1.0, 2.0, -3.5])
        self.assertFalse((self.root / "notes").exists())  # only after the recording
        self.assertEqual({f: sorted(os.listdir(f)) for f in self.folders.values()}, before)
        self.see("idle")
        text = (self.root / "notes/continousScanning_0000_0000.txt").read_text()
        for part in ("Gang ä/1", "Cave", "wet; low", "Junction: left"):
            self.assertIn(part, text)
        with open(self.root / "notes/continousScanning_0000_0000.csv", newline="") as f:
            row = next(csv.DictReader(f))
        self.assertEqual((row["text"], row["z_m"], row["at_s"]), ('left, "down"', "-3.5", "7.0"))
        self.t.describe(survey, {"note": None, "name": "Other"})
        self.assertNotIn("wet", (self.root / "notes/continousScanning_0000_0000.txt").read_text())
        self.assertEqual(len(self.list()[0]["notes_files"]), 2)
        self.record()  # nothing noted: no file
        self.assertEqual(len(os.listdir(self.root / "notes")), 2)

    def alert(self, code, since=0.0):
        return {"code": code, "severity": "critical", "lidar": None, "since_s": since}

    def test_problems_are_written_down_with_time_and_length(self):
        self.see("idle")
        self.see("recording", seconds=5)
        self.t.watch([self.alert("controller_restarted", 60), self.alert("hot", 60)], self.time)  # the first is about an earlier one
        self.see("recording", seconds=5)
        self.t.watch([self.alert("lidar_lost")], self.time)
        self.see("recording", seconds=20)
        self.t.watch([self.alert("lidar_lost", 20)], self.time)
        self.save()
        self.see("idle")
        self.t.watch([self.alert("lidar_lost", 21), self.alert("stopped_unexpectedly")], self.time)
        self.t.watch([self.alert("lidar_lost", 21), self.alert("stopped_unexpectedly")], self.time)
        found = [(p["code"], p["at_s"], p["lasted_s"]) for p in self.list()[0]["problems"]]
        self.assertEqual(found, [("hot", 0.0, 9.0), ("lidar_lost", 9.0, 21.0), ("stopped_unexpectedly", 30.0, 0.0)])

    def test_what_happens_after_the_end_is_not_a_problem_of_the_recording(self):
        self.see("idle")
        self.record()
        self.see("idle", seconds=2)
        self.t.watch([self.alert("storage_missing")], self.time)
        self.assertEqual(self.list()[0]["problems"], [])

    def test_power_cut_and_start_on_the_next_day(self):
        self.see("idle")
        self.record(end=False)
        for n in range(self.n):
            path = pathlib.Path(self.folders["continuous"]) / f"lidar{n:04d}.laz"
            os.utime(path, (self.time, self.time))
        self.time += 86400
        self.new_gateway()
        self.restart_controller()
        self.see("idle")
        self.t.watch([self.alert("under_voltage")], self.time)
        survey = self.list()[0]
        self.assertLess(survey["duration_s"], 20)
        self.assertEqual((survey["interrupted"], survey["problems"], survey["watched"]), (True, [], "full"))

    def test_text_that_cannot_be_written_harms_nothing(self):
        self.see("idle")
        self.record()
        survey = self.list()[0]["id"]
        self.t.describe(survey, {"name": "good"})
        for _ in range(3):
            self.t.describe(survey, {"name": "half \ud83d"})
            self.assertFalse(self.t.store.saved)
        self.new_gateway()
        self.assertEqual(self.list()[0]["name"], "good")

    def test_removed_marks_leave_the_table(self):
        self.see("idle")
        self.record()
        survey = self.list()[0]["id"]
        self.mark(survey, text="wrong")
        self.t.unmark(survey, "m1")
        self.assertNotIn("wrong", (self.root / "notes/continousScanning_0000_0000.csv").read_text())

    def test_empty_and_missing_files_are_counted(self):
        self.see("idle")
        self.record()
        folder = pathlib.Path(self.folders["continuous"])
        (folder / "lidar0001.laz").unlink()
        (folder / "lidar0002.laz").write_bytes(b"")
        survey = self.list()[0]
        self.assertEqual((survey["files"], survey["empty_files"], survey["missing_files"]), (3, 1, 1))

    def test_list_of_an_older_version(self):
        self.see("idle")
        self.record()
        for s in self.t.store.surveys:
            for key in ("project", "team", "note", "marks", "problems", "notes_files", "watched"):
                del s[key]
        self.t.store.save()
        self.new_gateway()
        self.assertEqual(self.list()[0]["marks"], [])

    def test_three_recordings_in_a_row(self):
        self.see("idle")
        self.record()
        self.t.expect({"name": "Second"}, "2026-12-27T08:00:00Z", self.time)
        self.record()
        self.see("still_countdown", "still_recording", "saving")
        self.save("still")
        self.see("idle")
        self.record()
        c, still, b, a = self.list()
        self.assertEqual([self.segments(x) for x in (a, b, still, c)],
                         [[("0000", 0, 3)], [("0000", 4, 7)], [("0000", 8, 8)], [("0000", 9, 12)]])
        self.assertEqual([x["name"] for x in (a, b, still, c)], [None, "Second", None, None])
        self.assertEqual((still["kind"], b["files"], b["bytes"], b["phone_started_at"]), ("still", 4, 440, "2026-12-27T08:00:00Z"))
        self.assertFalse(any(x["interrupted"] or x["active"] for x in (a, b, still, c)))

    def test_controller_restarts_during_a_recording(self):
        for idle_seen in (0, 1, 2):
            with self.subTest(idle_seen=idle_seen):
                self.record(end=False)
                self.see("offline", seconds=20)
                self.restart_controller()
                self.see("starting", seconds=3)
                self.see("idle", seconds=idle_seen)
                self.record()
                s = self.list()[0]
                self.assertEqual([x[1:] for x in self.segments(s)][-1], (0, 3))
                self.assertEqual((len(s["segments"]), s["interrupted"]), (2, True))
                self.restart_controller()

    def test_restarted_controller_stays_idle(self):
        self.record(end=False)
        self.see("offline", seconds=5)
        self.restart_controller()
        self.see("starting")
        self.see("idle", seconds=5)
        s, = self.list()
        self.assertEqual((self.segments(s), s["interrupted"], s["active"]), ([("0000", 0, 2)], True, False))

    def test_short_hang_is_no_interruption(self):
        self.record(end=False)
        self.see("offline", seconds=8)
        self.record()
        s, = self.list()
        self.assertEqual((self.segments(s), s["interrupted"]), ([("0000", 0, 6)], False))

    def test_gateway_restarts(self):
        self.record(end=False)
        self.new_gateway()
        self.record()
        s, = self.list()
        self.assertEqual((self.segments(s), s["interrupted"]), ([("0000", 0, 6)], False))

    def test_power_cut(self):
        self.record(end=False)
        self.restart_controller()
        self.new_gateway()
        self.see("starting", "idle")
        self.record()
        b, a = self.list()
        self.assertEqual((self.segments(a), a["interrupted"], self.segments(b)), ([("0000", 0, 2)], True, [("0001", 0, 3)]))

    def test_older_recordings_and_renaming(self):
        for n in (0, 1, 2, 5, 6):
            self.n = n
            self.save()
        before = {p: p.read_bytes() for p in self.root.rglob("lidar*")}
        found = self.list()
        self.assertEqual(sorted(self.segments(s)[0][1:] for s in found), [(0, 2), (5, 6)])
        check("Survey", self.t.describe(found[0]["id"], {"name": "Old one"}))
        self.assertIsNone(self.t.describe("nothing", {"name": "x"}))
        self.new_gateway()
        self.assertEqual(sorted(s["name"] or "" for s in self.list()), ["", "Old one"])
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("lidar*")})

    def test_a_name_is_replaced_only_if_it_is_the_expected_one(self):
        self.record()
        survey = self.list()[0]["id"]
        self.assertEqual(self.t.describe(survey, {"name": "A"}, None)["name"], "A")  # it had none
        for expected in (None, "B"):
            before = (self.root / SLOTS[0]).read_bytes(), (self.root / SLOTS[1]).read_bytes()
            self.assertEqual(self.t.describe(survey, {"name": "C", "note": "n"}, expected), "renamed")
            self.assertEqual(((self.root / SLOTS[0]).read_bytes(), (self.root / SLOTS[1]).read_bytes()), before)
            self.assertEqual((self.list()[0]["name"], self.list()[0]["note"]), ("A", None))
        self.assertEqual(self.t.describe(survey, {"name": "C"}, "A")["name"], "C")
        self.assertEqual(self.t.describe(survey, {"name": "C"}, "A")["name"], "C")  # sent again, because the answer was lost
        self.assertEqual(self.t.describe(survey, {"note": "n"}, "A"), "renamed")
        self.assertEqual(self.t.describe(survey, {"name": "D"})["name"], "D")  # an older app
        self.assertIsNone(self.t.describe("nothing", {"name": "x"}, None))

    def test_one_damaged_list_file(self):
        for damage in (b"", b'{"sequence": 99', b"\0" * 500):
            for slot in SLOTS:
                with self.subTest(slot=slot, damage=damage[:5]):
                    self.record()
                    self.t.describe(self.list()[0]["id"], {"name": "kept"})
                    self.t.describe(self.list()[0]["id"], {"name": "kept"})
                    (self.root / slot).write_bytes(damage)
                    self.new_gateway()
                    self.assertEqual(self.list()[0]["name"], "kept")

    def test_missing_disk(self):
        self.t = Tracker(Store("/nonexistent/disk"), lambda: self.time, Notes())
        self.folders = {}
        self.see("idle", "recording", "saving", "idle")
        result = self.t.list(False)
        check("SurveyList", result)
        self.assertEqual((result["available"], result["writable"], result["surveys"]), (False, False, []))

    @unittest.skipIf(os.getuid() == 0, "root can write everywhere")
    def test_read_only_disk(self):
        self.record()
        os.chmod(self.root, 0o500)
        for slot in SLOTS:
            if (self.root / slot).exists():
                os.chmod(self.root / slot, 0o400)
        self.t.describe(self.list()[0]["id"], {"name": "memory only"})
        self.assertFalse(self.t.list(True)["writable"])
        os.chmod(self.root, 0o700)
        for slot in SLOTS:
            if (self.root / slot).exists():
                os.chmod(self.root / slot, 0o600)
        self.see("idle")
        self.new_gateway()
        self.assertEqual(self.list()[0]["name"], "memory only")
