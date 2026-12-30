import os
import tempfile
import unittest
from unittest import mock

from mandeye_gateway import system
from mandeye_gateway.config import Limits
from mandeye_gateway.health import MESSAGES, Monitor, Rest, _Faults
from mandeye_gateway.sample import LidarSample, Sample, parse_status

GB = 10**9


class Run:
    """Plays a scanner second by second; `change` alters what is seen."""

    def __init__(self):
        self.m, self.t, self.file, self.packets = Monitor(Limits()), 0.0, 0, 0
        self.seen, self.lidars, self.frozen = set(), 1, set()
        self.rest, self.faults = Rest(self.m.limits), None  # faults: what every lidar reports at a time

    def step(self, seconds, state="recording", files=True, **change):
        for _ in range(seconds):
            self.t += 1
            self.packets += 1000
            if state == "recording" and files and self.t % 5 == 0:
                self.file += 1
            s = Sample(state=state, data_flowing=True, last_file=f"f{self.file}" if self.file else None, last_file_points=500000,
                       last_file_mb=1.8, save_seconds=0.2, decimation=1, buffer_points=200000, save_errors_consecutive=0,
                       writable=True, free_bytes=50 * GB, total_bytes=64 * GB, cpu_temp_c=40.0, under_voltage=False, throttled=False)
            s.lidars = [LidarSample(f"L{i}", None, None if state == "starting" else
                                    self.frozen_or(f"p{i}"), self.frozen_or(f"i{i}")) for i in range(self.lidars)]
            for lidar in s.lidars:
                lidar.faults = self.faults(self.t) if self.faults else None
            for key, value in change.items():
                setattr(s, key, value)
            self.rest.look(s, self.t)
            raised, _ = self.m.update(s, self.t)
            self.seen |= {a["code"] for a in raised}
            self.last = s
        return self

    def frozen_or(self, key):
        return 7 if key in self.frozen else self.packets

    @property
    def now(self):
        return {a["code"] for a in self.m.alert_list(self.t)}


class Health(unittest.TestCase):
    covered = set()

    def expect(self, run, *codes):
        Health.covered |= set(codes)
        self.assertEqual(run.now, set(codes))

    def test_healthy_run_raises_nothing(self):
        r = Run().step(3, "starting").step(5, "idle").step(600).step(3, "saving").step(5, "idle")
        r.step(5, "still_countdown").step(30, "still_recording").step(2, "saving").step(100, "idle")
        self.assertEqual(r.seen, set())
        self.assertEqual(r.m.health(r.last, r.t), "ok")

    def test_save_failed(self):
        r = Run().step(20).step(6, files=False, save_errors_consecutive=1)
        self.expect(r, "save_failed")
        self.assertEqual(r.m.health(r.last, r.t), "critical")
        self.expect(r.step(5))

    def test_no_new_file(self):
        r = Run().step(20).step(13, files=False)
        self.expect(r)
        self.expect(r.step(3, files=False), "no_new_file")

    def test_lidar_without_power(self):
        """Seen with a weak battery: the computer ran and reported no low voltage, the lidar did not, and nothing said so"""
        self.expect(Run().step(18, "starting", lidar_link=False))
        r = Run().step(22, "starting", lidar_link=False)
        self.expect(r, "lidar_no_power")
        self.expect(r.step(5, "starting", lidar_link=True))  # waits for the lidar's clock from now on
        self.expect(r.step(5, "idle", lidar_link=True))
        for state in ("idle", "recording"):  # the battery gets weak later
            r = Run().step(10, state, lidar_link=True)
            r.frozen = {"p0", "i0"}
            self.expect(r.step(5, state, lidar_link=False), "lidar_no_power")
            r.frozen = set()
            self.expect(r.step(2, state, lidar_link=True))
        self.expect(Run().step(60, "idle", lidar_link=False))  # the lidar works, so it is not at this port

    def test_lidar_that_starts_again_and_again(self):
        r = Run()
        for i in range(3):
            self.expect(r.step(8, "starting", lidar_link=True))
            r.step(4, "starting", lidar_link=False)
        self.expect(r, "lidar_no_power")
        self.expect(r.step(10, "starting", lidar_link=True), "lidar_no_power")
        self.expect(r.step(5, "idle", lidar_link=True))
        r = Run()
        for i in range(3):  # no more than one loss in two minutes, as when somebody plugs it in anew
            self.expect(r.step(70, "idle", lidar_link=True).step(5, "idle", lidar_link=False))

    def test_lidar_not_found_at_the_start(self):
        self.expect(Run().step(170, "starting", lidar_link=True))
        self.expect(Run().step(185, "starting", lidar_link=True), "lidar_not_found")
        self.expect(Run().step(185, "starting"), "lidar_not_found")  # an original controller, or no way to see the link
        self.expect(Run().step(185, "starting", writable=False), "storage_missing")  # that is what it waits for

    def test_a_resting_lidar_is_no_fault(self):
        asleep = {"resting": True, "data_flowing": False}
        r = Run().step(10, "idle", resting=False)
        r.frozen = {"p0", "i0"}
        self.expect(r.step(100, "idle", **asleep))
        self.assertEqual(r.last.lidar_rest, "resting")
        self.assertIsNone(r.m.lidar_list(r.last, r.t)[0]["points_ok"])
        r.step(1, begins=True, **asleep)  # a start: still at rest, then waking, then recording
        self.assertEqual(r.last.state, "waking")
        r.step(19, begins=True, files=False, resting=False, data_flowing=False)
        self.assertEqual((r.last.state, r.now), ("waking", set()))
        r.frozen = set()
        self.expect(r.step(5, files=False, resting=False).step(60, resting=False))  # the time without a file counts from the recording
        self.assertEqual((r.last.state, r.last.lidar_rest, r.seen), ("recording", None, set()))

    def test_a_lidar_that_does_not_wake_up(self):
        for state in ("idle", "recording"):
            r = Run().step(10, "idle", resting=True, data_flowing=False)
            r.frozen = {"p0", "i0"}
            if state == "recording":
                r.step(20, begins=True, resting=False, data_flowing=False)
            else:  # woken without a recording
                r.step(24, state, resting=False, data_flowing=False)
            self.expect(r)
            self.expect(r.step(10, state, files=False, resting=False, data_flowing=False), "lidar_lost", "imu_lost")

    def test_a_silent_lidar_at_the_start_of_a_recording_without_rest(self):
        r = Run().step(5, "idle")
        r.step(1, begins=True, data_flowing=False)  # a controller that cannot let it rest
        self.assertEqual(r.last.state, "recording")

    def test_a_resting_lidar_loses_its_power(self):
        r = Run().step(10, "idle", lidar_link=True, resting=False).step(10, "idle", lidar_link=True, resting=True, data_flowing=False)
        self.expect(r.step(15, "idle", lidar_link=False, resting=True, data_flowing=False))
        self.expect(r.step(10, "idle", lidar_link=False, resting=True, data_flowing=False), "lidar_no_power")
        self.expect(Run().step(60, "idle", lidar_link=False, resting=True, data_flowing=False))  # it is not at this port

    def test_dirty_window_comes_and_goes_in_the_reports(self):
        r = Run()
        r.faults = lambda t: [(0x0104, 2)] if t % 4 == 0 else []  # as with a clean window
        self.expect(r.step(600))
        r.faults = lambda t: [(0x0104, 2)] if t % 2 else []
        self.expect(r.step(150), "lidar_dirty")
        r.seen.clear()
        self.expect(r.step(600), "lidar_dirty")
        self.assertEqual(r.seen, set())  # raised only once
        r.faults = lambda t: [(0x0104, 2)] if t % 4 == 0 else []
        self.expect(r.step(150))
        r.faults = lambda t: [(0x0104, 1)]  # only for information
        self.expect(r.step(150))

    def test_a_start_after_a_slow_save_and_a_rest(self):
        r = Run().step(20).step(2, "saving", last_file="last", save_seconds=6.0)
        r.step(20, "idle", last_file="last", save_seconds=6.0, resting=True, data_flowing=False)
        self.expect(r.step(8, begins=True, files=False, last_file="last", save_seconds=6.0, resting=False, data_flowing=False))

    def test_service_started_while_the_lidar_wakes(self):
        r = Run()
        r.frozen = {"p0", "i0"}
        self.expect(r.step(8, "idle", resting=False, data_flowing=False))
        r.frozen = set()
        self.expect(r.step(10, "idle", resting=False))
        r.frozen = {"p0", "i0"}
        self.expect(r.step(5, "idle", resting=False, data_flowing=False), "lidar_lost", "imu_lost")

    def test_a_fault_that_gets_worse_is_told_again(self):
        r = Run()
        r.faults = lambda t: [(0x0102, 2)]
        self.expect(r.step(5), "lidar_hot")
        r.seen.clear()
        r.faults = lambda t: [(0x0103, 3)]
        r.step(3)
        self.assertEqual((r.seen, r.m.alert_list(r.t)[0]["severity"]), ({"lidar_hot"}, "critical"))
        r.seen.clear()
        r.step(20)
        self.assertEqual(r.seen, set())

    def test_reports_with_gaps(self):
        r = Run().step(5)
        r.faults = lambda t: [(0x0118, 3)]
        r.step(5)
        r.seen.clear()
        r.faults = lambda t: None if t % 5 == 0 else [(0x0118, 3)]  # the lidar did not answer in time
        self.expect(r.step(30), "lidar_fault")
        self.assertEqual(r.seen, set())
        one = _Faults()
        for tick in range(4):  # a command looks at the same report again and again
            one.add(10 + 0.2 * tick, [(0x0118, 3)], False, Limits())
        self.assertEqual(one.alerts(), {})

    def test_dirty_window_after_a_short_rest(self):
        r = Run()
        r.faults = lambda t: [(0x0104, 2)] if t % 4 == 0 else []
        r.step(100, "idle", resting=False).step(80, "idle", resting=True, data_flowing=False)
        r.faults = lambda t: [(0x0104, 2)]
        self.expect(r.step(5, "idle", resting=False))

    def test_faults_the_lidar_reports(self):
        for reported, code, severity, detail in (
                ([(0x0102, 2)], "lidar_hot", "warning", "0102"), ([(0x0114, 3)], "lidar_hot", "critical", "0114"), ([(0x0116, 4)], "lidar_voltage", "critical", "0116"),
                ([(0x0118, 3), (0x0210, 2)], "lidar_fault", "critical", "0118, 0210"), ([(0x021C, 2)], "lidar_fault", "warning", "021C")):
            r = Run().step(10)
            r.faults = lambda t: reported
            self.expect(r.step(1))  # once is not enough
            self.expect(r.step(2), code)
            alert, = r.m.alert_list(r.t)
            self.assertEqual((alert["severity"], alert["detail"], alert["lidar"]), (severity, detail, None))
            r.faults = lambda t: []
            self.expect(r.step(5), code)
            self.expect(r.step(6))
        r = Run()
        r.faults = lambda t: [(0x0201, 2), (0x0402, 2), (0x0118, 1)]
        self.expect(r.step(60))

    def test_original_controller_does_not_tell_its_files(self):
        self.expect(Run().step(5, "idle", limited=True, last_file=None).step(60, limited=True, last_file=None), "limited_status")

    def test_no_first_file(self):
        self.expect(Run().step(5, "idle").step(17, files=False), "no_new_file")

    def test_lidar_silent_while_idle_and_recording(self):
        for state in ("idle", "recording"):
            r = Run().step(10, state)
            r.frozen = {"p0", "i0"}
            self.expect(r.step(5, state), "lidar_lost", "imu_lost")

    def test_second_lidar_is_named(self):
        r = Run()
        r.lidars = 2
        r.step(10)
        r.frozen = {"p1"}
        r.step(5)
        self.assertEqual([(a["code"], a["lidar"]) for a in r.m.alert_list(r.t)], [("lidar_lost", "L1")])

    def test_lidar_without_counters(self):
        self.expect(Run().step(5, lidars=[], data_flowing=False), "lidar_lost")
        self.expect(Run().step(5, "lidar_error", lidars=[]), "lidar_lost")

    def test_storage(self):
        self.expect(Run().step(20, free_bytes=int(0.3 * GB)), "storage_low")
        self.expect(Run().step(20, free_bytes=int(0.05 * GB)), "storage_very_low")
        self.expect(Run().step(5, "idle", writable=False, free_bytes=None), "storage_missing")
        self.expect(Run().step(5, "storage_error"), "storage_missing")

    def test_minutes_left_ignores_files_of_a_silent_lidar(self):
        r = Run().step(100)
        before = r.m.minutes_left(r.last)
        r.step(5, last_file_points=370000, last_file_mb=1.3).step(60, last_file_points=0, last_file_mb=0.0002)
        self.assertEqual(r.m.minutes_left(r.last), before)
        r.step(60)
        self.assertEqual(r.m.minutes_left(r.last), before)
        r.step(60, last_file_points=200000, last_file_mb=0.72)  # really fewer points: the time left grows
        self.assertAlmostEqual(r.m.minutes_left(r.last), before * 2.5, delta=1)

    def test_minutes_left_uses_the_measured_rate(self):
        r = Run().step(30)
        self.assertAlmostEqual(r.m.minutes_left(r.last), 50 * GB / 1048576 / (1.25 * 1.8 / 5) / 60, delta=1)

    def test_a_still_scan_does_not_change_the_rate(self):
        r = Run().step(31).step(3, "saving").step(5, "idle")
        before = r.m.minutes_left(r.last)
        r.step(35, "still_recording").step(3, "saving", last_file="still", last_file_mb=12.0)
        r.step(3, "idle", last_file="still", last_file_mb=12.0)
        self.assertEqual(r.m.minutes_left(r.last), before)

    def test_slow_disk(self):
        self.expect(Run().step(20, save_seconds=6.0), "storage_slow")
        self.expect(Run().step(20).step(2, buffer_points=1500000), "storage_slow")

    def test_a_slow_save_is_not_told_again_in_the_next_recording(self):
        r = Run().step(20).step(1, "saving", last_file="last", save_seconds=6.0)
        self.expect(r, "storage_slow")
        self.expect(r.step(5, "idle", last_file="last", save_seconds=6.0).step(3, last_file="last", save_seconds=6.0))

    def test_points_thinned_out(self):
        self.expect(Run().step(20, decimation=2), "points_thinned")
        still = {"last_file": "still", "decimation": 3}
        r = Run().step(5, "idle").step(35, "still_recording").step(2, "saving")
        self.expect(r.step(2, "idle", **still), "points_thinned")  # the file is known only after the end
        r.m.command_accepted()
        self.expect(r.step(4, files=False, **still))
        self.expect(Run().step(5, "idle", **still))  # from before this service was started

    def test_power_and_heat(self):
        self.expect(Run().step(2, "idle", under_voltage=True), "under_voltage")
        r = Run().step(5, "idle", voltage_was_low=False).step(1, "idle", voltage_was_low=True)  # a short dip
        self.expect(r, "under_voltage")
        self.expect(r.step(301, "idle", voltage_was_low=True))  # the computer tells it until it is switched off
        self.expect(Run().step(2, "idle", throttled=True), "throttled")
        self.expect(Run().step(2, "idle", cpu_temp_c=85.0), "hot")

    def test_offline_and_restart_during_recording(self):
        r = Run().step(20)
        self.expect(r.step(4, "offline", lidars=[], data_flowing=None))
        self.expect(r.step(3, "offline", lidars=[], data_flowing=None), "controller_offline")
        r.step(3, "starting")
        self.expect(r, "controller_restarted")
        self.assertEqual(r.m.alert_list(r.t)[0]["severity"], "critical")
        r.m.command_accepted()
        self.expect(r.step(5))

    def test_restart_while_idle_is_a_warning(self):
        r = Run().step(5, "idle").step(3, "starting")
        self.assertEqual([a["severity"] for a in r.m.alert_list(r.t)], ["warning"])
        self.expect(r.step(301, "idle"))

    def test_first_start_is_not_a_restart(self):
        self.expect(Run().step(3, "offline", lidars=[]).step(5, "starting").step(5, "idle"))

    def test_error_during_recording(self):
        self.expect(Run().step(20).step(3, "storage_error"), "stopped_unexpectedly", "storage_missing")

    def test_limited(self):
        self.expect(Run().step(3, "idle", limited=True, lidars=[], data_flowing=None), "limited_status")

    @classmethod
    def tearDownClass(cls):
        missing = set(MESSAGES) - cls.covered
        assert not missing, f"alerts without a check: {missing}"


class Parse(unittest.TestCase):
    def test_two_lidars_and_missing_parts(self):
        info = [{"sn": "A", "dev_type": 41, "point_packets": 5, "imu_packets": 6}, {"sn": "B", "dev_type": 9}]
        s = parse_status({"state": "SCANNING", "lidar": {"multi": {"LivoxLidarInfo": info, "lidar": [1, 2], "imu": [3, 4]}}})
        self.assertEqual([(x.serial, x.model, x.points, x.imu) for x in s.lidars], [("A", "Mid-360L", 5, 6), ("B", "Mid-360", None, None)])
        self.assertEqual((s.resting, s.begins, s.lidars[0].faults), (None, False, None))
        info = [{"sn": "A", "dev_type": 41, "fault_codes": [0x01040002, "x", None, True, -1], "core_temp_c": 49.95}, {"sn": "B", "fault_codes": "x", "core_temp_c": []}]
        s = parse_status({"state": "STARTING_SCAN", "lidar": {"resting": True, "multi": {"LivoxLidarInfo": info}}})
        self.assertEqual((s.resting, s.begins, s.lidars[0].faults, s.lidars[0].temp_c), (True, True, [(0x0104, 2)], 49.95))
        self.assertEqual((s.lidars[1].faults, s.lidars[1].temp_c), (None, None))
        for odd in ({}, {"state": 5}, {"state": "NEW_STATE"}, {"state": "IDLE", "lidar": None}, {"state": "IDLE", "lidar": [1]},
                    {"state": "IDLE", "lidar": {"multi": {"LivoxLidarInfo": [None]}}, "lastLazStatus": "x"}):
            parse_status(odd)
        self.assertEqual(parse_status({"state": "NEW_STATE"}).state, "offline")


class Stick(unittest.TestCase):
    def test_a_link_to_the_place_where_the_stick_is_mounted(self):
        # usbmount: /media/usb is a link to /media/usb0
        with tempfile.TemporaryDirectory() as folder:
            os.mkdir(os.path.join(folder, "usb0"))
            os.symlink("usb0", os.path.join(folder, "usb"))
            path, real = os.path.join(folder, "usb"), os.path.realpath(os.path.join(folder, "usb0"))
            self.assertFalse(system.disk(path, True)[0])  # no stick: a folder on the SD card
            with mock.patch("os.path.ismount", lambda p: p == real):
                self.assertTrue(system.disk(path, True)[0])
