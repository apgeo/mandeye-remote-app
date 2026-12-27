import os
import pathlib
import tempfile
import unittest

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
        self.t = Tracker(Store(str(self.root)), lambda: self.time)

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

    def test_three_recordings_in_a_row(self):
        self.see("idle")
        self.record()
        self.t.expect("Second", "2026-12-27T08:00:00Z", self.time)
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
        check("Survey", self.t.rename(found[0]["id"], " Old one "))
        self.assertIsNone(self.t.rename("nothing", "x"))
        self.new_gateway()
        self.assertEqual(sorted(s["name"] or "" for s in self.list()), ["", "Old one"])
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("lidar*")})

    def test_one_damaged_list_file(self):
        for damage in (b"", b'{"sequence": 99', b"\0" * 500):
            for slot in SLOTS:
                with self.subTest(slot=slot, damage=damage[:5]):
                    self.record()
                    self.t.rename(self.list()[0]["id"], "kept")
                    self.t.rename(self.list()[0]["id"], "kept")
                    (self.root / slot).write_bytes(damage)
                    self.new_gateway()
                    self.assertEqual(self.list()[0]["name"], "kept")

    def test_missing_disk(self):
        self.t = Tracker(Store("/nonexistent/disk"), lambda: self.time)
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
        self.t.rename(self.list()[0]["id"], "memory only")
        self.assertFalse(self.t.list(True)["writable"])
        os.chmod(self.root, 0o700)
        for slot in SLOTS:
            if (self.root / slot).exists():
                os.chmod(self.root / slot, 0o600)
        self.see("idle")
        self.new_gateway()
        self.assertEqual(self.list()[0]["name"], "memory only")
