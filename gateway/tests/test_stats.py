import asyncio
import builtins
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import aiohttp
from aiohttp import web

from mandeye_gateway import health, stats
from mandeye_gateway.config import Config
from mandeye_gateway.demo import DemoService
from mandeye_gateway.sample import LidarSample, Sample, parse_status
from mandeye_gateway.server import build, listen
from schema import check

TOKEN = "0123456789abcdef"
SYSTEMCTL = """Id=mandeye_controller.service
NRestarts=2
LoadState=loaded

Id=mandeye-gateway.service
NRestarts=0
LoadState=loaded

Id=mandeye-live.service
NRestarts=0
LoadState=not-found

Id=mandeye_ptp4l-gm-eth0.service
NRestarts=1
LoadState=loaded

Id=mandeye_phc2sys-gm-eth0.service
NRestarts=3
LoadState=loaded
"""
IW = """Station 12:34:56:78:9a:bc (on wlan1)
	tx failed:	7
	signal:  	-47 [-50, -51] dBm
	tx bitrate:	433.3 MBit/s VHT-MCS 9 80MHz short GI VHT-NSS 1
	rx bitrate:	24.0 MBit/s
"""


class Computer:
    """Invented /proc and /sys"""

    def __init__(self, folder):
        self.root = pathlib.Path(folder)
        self.proc, self.sys = self.root / "proc", self.root / "sys"
        self.asked = []

    def write(self, path, text):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)

    def at(self, t):
        """After t seconds: core 0 works half of the time, core 1 not at all"""
        hz = os.sysconf("SC_CLK_TCK")
        self.write("proc/stat", f"cpu  {50 * t} 0 0 {150 * t} 0 0 0 0 0 0\ncpu0 {50 * t} 0 0 {40 * t} {10 * t} 0 0 0 0 0\ncpu1 0 0 0 {100 * t} 0 0 0 0 0 0\nintr 5\n")
        self.write("proc/uptime", f"{1000 + t} 5\n")
        self.write("proc/meminfo", "MemTotal:        4096000 kB\nMemAvailable:    3072000 kB\nSwapTotal: 102400 kB\nSwapFree: 51200 kB\n")
        self.write("proc/self/mountinfo", f"1 0 8:1 / {self.root}/usb rw - vfat /dev/sda1 rw\n")
        self.write("sys/dev/block/8:1/stat", f"1 0 {1000 * t} 0 1 0 {4000 * t} 0 0 {250 * t} 0\n")
        for number, name, share in ((10, "control_program", 0.5), (11, "python3", 0.1), (20, "a (b) c", 0.25), (21, "kworker/0:1", 0), (22, "sshd", 0), (23, "x\x1by", 0), (24, "y", 0), (25, "z", 0), (30, "ptp4l", 0.01), (31, "phc2sys", 0.01)):
            self.write(f"proc/{number}/stat", f"{number} ({name}) S 1 1 1 0 -1 0 0 0 0 0 {int(share * hz * t)} 0 0 0 20 0 1 0 {100 * hz} 1000 {number * 100} 0 0\n")
            self.write(f"proc/{number}/cmdline", "--password=secret")
        for unit, pids, used in (("mandeye_controller", [10], 0.5), ("mandeye-gateway", [11], 0.1), ("mandeye_ptp4l-gm-eth0", [30], 0.01), ("mandeye_phc2sys-gm-eth0", [31], 0.01)):
            self.write(f"sys/fs/cgroup/system.slice/{unit}.service/cgroup.procs", "".join(f"{p}\n" for p in pids))
            self.write(f"sys/fs/cgroup/system.slice/{unit}.service/cpu.stat", f"usage_usec {int(used * t * 1e6)}\nuser_usec 1\n")

    def once(self):
        self.write("sys/devices/system/cpu/cpufreq/policy0/scaling_cur_freq", "1500000\n")
        self.write("sys/devices/system/cpu/cpufreq/policy0/cpuinfo_max_freq", "2400000\n")
        self.write("sys/class/hwmon/hwmon2/fan1_input", "2800\n")
        self.write("sys/class/net/wlan1/phy80211/name", "phy1")
        self.write("proc/net/arp", "IP address HW type Flags HW address Mask Device\n10.55.0.20 0x1 0x2 12:34:56:78:9a:bc * wlan1\n10.55.0.21 0x1 0x2 12:34:56:78:9a:bd * eth0\n10.55.0.22 0x1 0x2 x;reboot * wlan1\n")
        (self.root / "usb").mkdir(exist_ok=True)

    def ask(self, *command):
        self.asked.append(command)
        return {"systemctl": SYSTEMCTL, "iw": IW, "journalctl": "phc2sys[1.2]: /dev/ptp0 sys offset -9 s2 freq +47000 delay 1\nphc2sys[2.2]: /dev/ptp0 sys offset      -12 s2 freq  +47012 delay   1103\n"}[command[0]]


class Numbers(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.computer = Computer(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = Config(token=TOKEN, recordings=f"{self.computer.root}/usb")
        self.now = 100
        self.enterContext(mock.patch.object(stats, "time", mock.Mock(monotonic=lambda: self.now)))
        self.enterContext(mock.patch.object(stats, "FIRST_S", 0))
        self.journal = mock.Mock(reading=False, lock=asyncio.Lock())
        self.statistics = stats.Statistics(self.config, str(self.computer.proc), str(self.computer.sys), self.computer.ask)

    def later(self, seconds):
        self.now += seconds
        self.computer.at(self.now)

    async def test_everything(self):
        self.computer.once()
        self.computer.at(self.now)
        await self.statistics.read()
        self.later(2)
        s = await self.statistics.read("10.55.0.20", self.journal)
        self.assertEqual(s["seconds"], 2)
        self.assertEqual(s["cpu"], {"load": 25, "cores": [50, 0], "mhz": 1500, "most_mhz": 2400, "fan_rpm": 2800})
        self.assertEqual(s["memory"], {"total_mb": 4000, "available_mb": 3000, "swap_used_mb": 50})
        self.assertEqual(s["stick"], {"read_mb_per_s": 0.51, "write_mb_per_s": 2.05, "busy": 25})
        self.assertEqual([(x["name"], x["running"], x["cpu"], x["running_s"], x["restarts"]) for x in s["services"]],
                         [("recorder", True, 50, 1002, 2), ("phone", True, 10, 1002, 0), ("time", True, 2, 1002, 4)])  # the live view is not installed
        self.assertEqual([p["name"] for p in s["processes"]], ["a (b) c", "z", "y", "x?y", "sshd"])
        self.assertEqual(s["processes"][0]["cpu"], 25)
        self.assertNotIn("secret", str(s))
        self.assertEqual(s["wifi"], {"signal_dbm": -47, "send_mbit": 433.3, "receive_mbit": 24, "failed": 7})
        self.assertEqual(s["clock"], {"network_ns": -12, "network_ppb": 47012, "network_steady": True})
        for phone in ("10.55.0.21", "10.55.0.22", "10.55.0.23", "", None):  # by cable, odd, unknown
            self.assertIsNone((await self.statistics.read(phone))["wifi"], phone)
        self.assertEqual(sum(c[0] == "iw" for c in self.computer.asked), 1)

    async def test_what_is_missing_is_not_known(self):
        self.computer.ask = lambda *_: ""
        self.statistics.ask = self.computer.ask
        s = await self.statistics.read("10.55.0.20", self.journal)
        self.assertEqual((s["cpu"], s["memory"]), ({"load": None, "cores": [], "mhz": None, "most_mhz": None, "fan_rpm": None}, {"total_mb": None, "available_mb": None, "swap_used_mb": None}))
        self.assertEqual((s["stick"], s["wifi"], s["clock"], s["processes"]), ({"read_mb_per_s": None, "write_mb_per_s": None, "busy": None}, None, None, []))
        for service in s["services"]:
            self.assertEqual([v for k, v in service.items() if k != "name"], [None] * 5, service)

    async def test_damaged_files(self):
        self.computer.once()
        self.computer.at(self.now)
        for path, text in (("proc/stat", "cpu x y\ncpu0\n\n"), ("proc/20/stat", "20 (x"), ("proc/21/stat", ""), ("proc/uptime", "\n"), ("sys/dev/block/8:1/stat", "1 2"), ("proc/meminfo", "MemTotal: x"),
                           ("sys/fs/cgroup/system.slice/mandeye_controller.service/cgroup.procs", "x\n99999\n"), ("sys/class/hwmon/hwmon2/fan1_input", "x"), ("proc/net/arp", "x")):
            self.computer.write(path, text)
        s = await self.statistics.read("10.55.0.20", self.journal)
        self.assertEqual((s["cpu"]["load"], s["cpu"]["fan_rpm"], s["wifi"], s["stick"]["busy"]), (None, None, None, None))

    async def test_a_process_with_a_used_number_is_another_one(self):
        self.computer.at(self.now)
        await self.statistics.read()
        self.later(2)
        self.computer.write("proc/20/stat", "20 (new) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 999 1000 9000 0 0\n")
        self.assertNotIn("new", [p["name"] for p in (await self.statistics.read())["processes"]])

    async def test_an_old_clock_is_not_shown_as_the_one_of_now(self):
        self.computer.at(self.now)
        self.assertEqual((await self.statistics.read(None, self.journal))["clock"]["network_ns"], -12)
        seen = []
        for _ in range(35):  # somebody has switched the logs off
            self.later(2)
            seen.append((await self.statistics.read(None, None))["clock"])
        self.assertIsNotNone(seen[10])
        self.assertIsNone(seen[-1])

    async def test_a_clock_that_is_just_being_moved_is_not_steady(self):
        for state, steady in enumerate((False, False, True, True)):
            self.statistics.ask = lambda *_, s=state: f"phc2sys[1.2]: /dev/ptp0 sys offset -12 s{s} freq +47000 delay 1"
            self.statistics._clock()
            self.assertEqual(self.statistics._known("clock")["network_steady"], steady, state)

    async def test_switched_off_during_the_measurement(self):
        self.computer.at(self.now)
        for name in ("_look", "_compare", "_clock", "_wifi"):
            real = getattr(self.statistics, name)
            with mock.patch.object(self.statistics, name, lambda *a, real=real: (self.statistics.forget(), real(*a), self.statistics.forget())[1]):
                self.statistics.forget()
                self.assertIn("services", await self.statistics.read("10.55.0.20", self.journal), name)
            self.later(2)
            self.assertIn("services", await self.statistics.read("10.55.0.20", self.journal), name)

    async def test_phones_share_one_look_and_programs_are_rare(self):
        self.computer.once()
        self.computer.at(self.now)
        look = self.statistics._look
        self.statistics._look = mock.Mock(side_effect=look)
        await asyncio.gather(*(self.statistics.read("10.55.0.20", self.journal) for _ in range(5)))
        self.assertEqual(self.statistics._look.call_count, 2)
        for _ in range(10):
            self.later(2)
            await self.statistics.read("10.55.0.20", self.journal)
        self.assertEqual(self.statistics._look.call_count, 12)
        names = [c[0] for c in self.computer.asked]
        self.assertEqual((names.count("systemctl"), names.count("journalctl"), names.count("iw")), (1, 1, 6))

    async def extras(self, said, journal, log="", **values):
        """What is told about the camera service"""
        values = {"LoadState": "loaded", "NRestarts": "125", "ActiveState": "activating", "UnitFileState": "enabled", "ActiveEnterTimestampMonotonic": "0", **values}
        block = "Id=mandeye_libcamera_cam0.service\n" + "\n".join(f"{k}={v}" for k, v in values.items())
        asked = []

        def ask(*command):
            asked.append(command)
            return {"systemctl": SYSTEMCTL + "\n" + block, "journalctl": log}[command[0]]

        self.statistics.ask = ask
        self.statistics.forget()
        self.computer.at(self.now)
        s = await self.statistics.read(None, journal)
        self.assertEqual(s["extras"], said)
        return s, [c[-1] for c in asked if c[0] == "journalctl"]

    async def test_extra_services_that_fail(self):
        fails = {"name": "camera0", "restarts": 125, "reason": None}
        log = "Terminate\npassword: hunter2\n[0:1] ERROR: No cameras were identified on the system.\n"
        s, asked = await self.extras([{**fails, "reason": "no_camera"}], self.journal, log)
        self.assertNotIn("hunter2", str(s))
        self.assertIn("_SYSTEMD_UNIT=mandeye_libcamera_cam0.service", asked)
        await self.extras([fails], self.journal, "password: hunter2")  # another reason: not known, and nothing of the log is told
        _, asked = await self.extras([fails], None, log)  # the logs are switched off
        self.assertEqual(asked, [])
        now = int((1000 + self.now) * 1e6)
        await self.extras([fails], None, ActiveState="active", ActiveEnterTimestampMonotonic=now - 5_000_000)  # it has just begun again
        await self.extras([{**fails, "restarts": 5}], None, NRestarts="5", ActiveState="failed")  # systemd has given up
        for fine in ({"ActiveState": "active", "ActiveEnterTimestampMonotonic": now - 600_000_000}, {"NRestarts": "2"}, {"ActiveState": "inactive"}, {"ActiveState": "failed", "UnitFileState": "disabled"},
                     {"LoadState": "not-found", "NRestarts": "", "ActiveState": "inactive"}):
            _, asked = await self.extras([], self.journal, log, **fine)
            self.assertNotIn("_SYSTEMD_UNIT=mandeye_libcamera_cam0.service", asked, fine)

    async def test_a_service_that_systemd_says_nothing_about_is_not_known(self):
        self.statistics.ask = lambda *_: "Id=mandeye_libcamera_cam0.service\nLoadState=loaded\nNRestarts=0\n"
        self.assertEqual({x["running"] for x in (await self.statistics.read())["services"]}, {None})

    async def test_the_reason_is_looked_up_rarely(self):
        await self.extras([{"name": "camera0", "restarts": 125, "reason": None}], self.journal)
        ask, asked = self.statistics.ask, []
        self.statistics.ask = lambda *c: (asked.append(c[-1]), ask(*c))[1]
        for _ in range(40):
            self.later(2)
            await self.statistics.read(None, self.journal)
        self.assertNotIn("_SYSTEMD_UNIT=mandeye_libcamera_cam0.service", asked)

    async def test_after_a_pause_it_begins_anew(self):
        self.computer.at(self.now)
        await self.statistics.read()
        self.later(600)
        self.assertLess((await self.statistics.read())["seconds"], 1)

    async def test_the_log_is_left_alone_while_somebody_reads_it_or_when_it_is_off(self):
        self.computer.at(self.now)
        await self.statistics.read(None, None)
        self.journal.reading = True
        self.later(2)
        await self.statistics.read(None, self.journal)
        self.assertNotIn("journalctl", [c[0] for c in self.computer.asked])

    def test_lidars(self):
        s = Sample(lidars=[LidarSample("A", "Mid-360L", faults=[(0x0104, 2), (0x0999, 9)]), LidarSample("B", "Mid-360")])
        listed = [{"serial": x.serial, "model": x.model, "point_packets_per_s": 1040.0, "imu_packets_per_s": 199.0, "temp_c": None} for x in s.lidars]
        a, b = stats.lidars(s, listed)
        self.assertEqual((a["points_normal"], a["imu_normal"], b["points_normal"], b["faults"]), (1041, 200, None, None))
        self.assertEqual(a["faults"], [{"id": "0104", "level": "warning", "text": "Its window is dirty or covered"}, {"id": "0999", "level": "unknown", "text": None}])
        self.assertLessEqual(set(health.FAULTS) | {health.DIRTY}, set(health.FAULT_TEXT))

    def test_the_clock_of_a_silent_lidar_is_not_known(self):
        for flowing, expected in ((True, 0.104), (False, None)):
            self.assertEqual(parse_status({"state": "IDLE", "lidar": {"data_flowing": flowing, "LivoxLidarInfo": {"m_time_diff": 0.104}}}).clock_off_s, expected)


class Served(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.service = DemoService(Config(token=TOKEN, switches=str(self.folder)))
        await self.service.open()
        self.runner = web.AppRunner(build(self.service, TOKEN, self.folder))
        await self.runner.setup()
        socket = listen("127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{socket.getsockname()[1]}/v1/"
        await web.SockSite(self.runner, socket).start()
        self.http = aiohttp.ClientSession(headers={"X-Mandeye-Token": TOKEN})

    async def asyncTearDown(self):
        await self.http.close()
        await self.service.close()
        await self.runner.cleanup()

    async def ask(self, code=200):
        async with self.http.get(self.url + "statistics") as r:
            data = await r.json()
            self.assertEqual(r.status, code, data)
            check("Statistics" if code == 200 else "Error", data)
            return data

    async def test_this_computer(self):
        s = await self.ask()
        self.assertGreater(len(s["cpu"]["cores"]), 0)
        self.assertEqual(len(s["processes"]), 5)
        self.assertEqual((s["lidars"][0]["points_normal"], s["wifi"]), (1041, None))

    async def test_nobody_looks_so_nothing_is_read_and_nothing_is_ever_written(self):
        opened, real = [], builtins.open

        def watched(file, mode="r", *args, **kwargs):
            opened.append((str(file), mode))
            return real(file, mode, *args, **kwargs)

        def new():
            """What only the statistics read"""
            found = [f for f, _ in opened if f in ("/proc/stat", "/proc/meminfo", "/proc/self/mountinfo") or f.startswith("/proc/1/")]
            opened.clear()
            return found

        self.enterContext(mock.patch("builtins.open", watched))
        await asyncio.sleep(2.5)
        self.assertEqual(new(), [])
        for _ in range(3):
            await self.ask()
            await asyncio.sleep(1)
        self.assertFalse([f for f, mode in opened if mode != "r"], opened)
        self.assertGreater(len(new()), 6)
        await asyncio.sleep(3)
        self.assertEqual(new(), [])
        self.service._statistics.forget()
        with self.assertRaises(asyncio.TimeoutError):  # a phone that is gone before the answer
            await self.http.get(self.url + "statistics", timeout=aiohttp.ClientTimeout(total=0.2))
        await asyncio.sleep(1.5)
        new()
        await asyncio.sleep(2.5)
        self.assertEqual(new(), [])
        self.assertEqual(list(self.folder.iterdir()), [])
        async with self.http.put(self.url + "switches", json={"statistics": False}) as r:
            self.assertEqual((r.status, (await r.json())["statistics"]), (200, "off"))
        self.assertEqual((await self.ask(409))["error"], "switched_off")
        self.assertEqual(new(), [])

    async def test_switched_off_meanwhile(self):
        busy = asyncio.create_task(self.ask(409))
        await asyncio.sleep(0.4)
        async with self.http.put(self.url + "switches", json={"statistics": False}) as r:
            self.assertEqual(r.status, 200)
        self.assertEqual((await busy)["error"], "switched_off")

    async def test_a_look_that_hangs(self):
        import threading
        go_on = threading.Event()
        self.enterContext(mock.patch.object(stats, "ANSWER_S", 0.3))
        self.service._statistics._look = mock.Mock(side_effect=lambda: go_on.wait(5))
        for _ in range(3):
            self.assertEqual((await self.ask(503))["error"], "busy")
        self.assertEqual(self.service._statistics._look.call_count, 1)
        go_on.set()
