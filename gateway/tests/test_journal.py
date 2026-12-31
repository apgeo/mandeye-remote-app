"""The scanner's log, with a stand-in for journalctl whose behaviour every test writes down."""
import asyncio
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from unittest import mock

import aiohttp
from aiohttp import web

from mandeye_gateway import journal
from mandeye_gateway.config import Config, Logs
from mandeye_gateway.demo import DemoService
from mandeye_gateway.journal import clean, entry
from mandeye_gateway.lidar_events import events
from mandeye_gateway.server import build, listen
from schema import check

TOKEN = "0123456789abcdef"
START = 1_767_100_000
RECORDER, PHONE = "mandeye_controller.service", "mandeye-gateway.service"
ALL = "a very quiet day"


def line(text, at=0.0, unit=RECORDER, priority=6, **more):
    data = {"__CURSOR": "s=1", "__REALTIME_TIMESTAMP": str(int((START + at) * 1e6)), "MESSAGE": text, "PRIORITY": str(priority), "SYSLOG_IDENTIFIER": "control_program", **more}
    return json.dumps(data | ({"_SYSTEMD_UNIT": unit} if unit else {"_TRANSPORT": "kernel"}))


def entries(*lines):
    return [entry(x) for x in lines]


class Hidden(unittest.TestCase):
    def test_secrets(self):
        secret = "s3cret pass&word=1"
        for text in (f"wpa_passphrase={secret}", f'    "password": "{secret}",', f"psk={secret}", f"PSK: {secret}", f"token = '{secret}'", f"Authorization: Basic {secret}",
                     f"the password is '{secret}' now", f"mandeye://connect?url=http://10.55.0.1:8080&token={secret.replace(' ', '%20')}", "http://10.55.0.1:8080/#token=s3cret",
                     "http://me:s3cret@caster:2101/x", f"wifi.psk={secret}", 'X-Mandeye-Token: s3cret', '{"wpa_password":"a\\"s3cret","x":1}', f"NTRIP_PASSWORD={secret}", "\x1b[1mpass\x00word=s3cret"):
            self.assertNotRegex(clean(text), "s3cret|word=1", text)
        self.assertEqual(clean("got 0123456789abcdef, sorry", [TOKEN]), "got (removed), sorry")
        self.assertEqual(clean("x", [""]), "x")

    def test_secrets_without_a_sign_before_them(self):
        for text in ("wpa_supplicant: using passphrase s3cret word=1", "new password s3cret for mandeye", "Password is s3cret", "password was changed to s3cret", "psk s3cret", "password for-s3cret",
                     "WIFI:T:WPA;S:mandeye-ab12;P:s3cret word=1;;", "qr: WIFI:S:My Net;P:s3cret;T:WPA;H:false;;", r'{\"ssid\":\"x\",\"password\":\"s3cret word=1\"}', r"say {\\\"token\\\": \\\"s3cret\\\"}",
                     r'{\"wpa_passphrase\" : \"s3cret\"}'):
            self.assertNotRegex(clean(text), "s3cret|word=1", text)
        for text in (r'{\"latitude\":48.07038,\"x\":1}', '{"lat":"48.07038"}', r'{\"lon\": \"48.07038\"}'):
            self.assertNotIn("48.07", clean(text), text)
        self.assertEqual(clean("using passphrase s3cret"), "using passphrase (removed)")

    def test_the_time_grows_only_with_the_length(self):
        n = 40_000
        for piece in ("1", "1.", ".1", " ", "\\", '"', "'", "a", "$P", "N,", "://", "[", "=", "lat ", "lat", "password ", "password", "password is ", "WIFI:", "1.12345 ", "eth0 "):
            for head in ("", "lat", "password", "password ", "password=", 'password="', "1.12345", ".1", "N,", "WIFI:S:"):
                text = head + piece * (n // len(piece)) + "!"
                start = time.process_time()
                clean(text)
                self.assertLess(time.process_time() - start, 0.25, (head, piece))  # with twice as many it would be 1 s or much more if it grew with the square

    def test_places(self):
        nmea = "$GNGGA,123519.00,4807.03812,N,01131.00045,E,1,08,0.9,545.4,M,46.9,M,,*47"
        for text in (nmea, f"Invalid line: {nmea}", f"RMC: $GPRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W*6A", f"Invalid line: 9,4807.038{chr(0)}N",
                     *(f"Invalid line: x{nmea[i:]}" for i in range(0, 45, 3)), *(nmea[i:] for i in range(1, 27)), "!AIVDM,1,1,,4807.038", "latitude: 48.07038, longitude: 11.31",
                     '    "latitude": 48.07038,', "lat=48.07 lon=11.31", "at 48.07038, 11.31000", "48.07038 11.31000 545"):
            self.assertNotRegex(clean(text), r"48\.?07|\b07\.038|11\.31|1131", text)
        # pieces, as they come when the line is torn apart by a zero byte
        for piece in ("4807.038,N,01131.000,E", "07.038,N,01131.000,E,1", ",N,01131.000,E,1,08", "01131.000,E,1"):
            self.assertNotRegex(clean(piece), r"07\.038|1131", piece)

    def test_what_stays(self):
        for text in ("State transtion from IDLE to STARTING_SCAN", "macb 1f00100000.ethernet eth0: Link is Up - 100Mbps/Full - flow control off", " **** Adding lidar 47MDL9T0020193 handle 1744939200",
                     "phc2sys[123.456]: /dev/ptp0 sys offset       -12 s2 freq  +47012 delay   1103", "wlan1: AP-STA-POSSIBLE-PSK-MISMATCH 12:34:56:78:9a:bc", "Token missing or wrong.",
                     "Wrote 10.0000 MB in 0.12345 seconds (81.00 MB/s)", "wlan1: STA 12:34:56:78:9a:bc WPA: pairwise key handshake completed (RSN)",
                     'Savig lidar buffer of size 500000 to "/media/usb/continousScanning_0001/lidar0004.laz"', "usb 1-1: New USB device found, idVendor=0bda, idProduct=8812",
                     "password authentication disabled", "Password for pi changed.", "wrong password, try again", "The password is wrong", "password is not set", "WPA: key_mgmt WPA-PSK CCMP", "WiFi: connected", "WIFI: up"):
            self.assertEqual(clean(text), text)

    def test_odd_entries(self):
        self.assertEqual(entry(line([72, 246, 27, 91, 49, 109, 105])).text, "H�i")
        self.assertEqual(entry(line(None)).text, "(a very long entry)")
        self.assertEqual(entry(line(["one", "two"])).text, "one")
        for bad in ("", "{", "[]", "null", "{}", '{"__REALTIME_TIMESTAMP": "x"}', '{"__REALTIME_TIMESTAMP": "1", "PRIORITY": "x"}', "[" * 100_000):
            self.assertIsNone(entry(bad), bad[:20])


class Lidar(unittest.TestCase):
    def test_a_day(self):
        state = lambda a, b, at: line(f"State transtion from {a} to {b}", at)  # noqa: E731
        found, complete = events(entries(
            line("macb 1f00100000.ethernet eth0: Link is Down", 0, None),
            line("macb 1f00100000.ethernet eth0: Link is Up - 100Mbps/Full - flow control off", 3, None),
            line("r8152 2-1:1.0 eth1: Link is Up - 1Gbps/Full", 3, None),
            line("program: /opt/mandeye/control_program 0.82-3 mandeye-direct-cm5.h", 35),
            state("IDLE", "WAIT_FOR_RESOURCES", 36),
            line("LidarInfoChangeCallback Lidar handle: 1 SN: 47MDL9T0020193", 37), line(" **** Adding lidar 47MDL9T0020193 handle 1", 37),
            *(line("Time sync mode is  0 for 47MDL9T0020193", 38 + i) for i in range(60)),
            state("WAIT_FOR_RESOURCES", "IDLE", 100), state("IDLE", "STARTING_SCAN", 110), state("STARTING_SCAN", "SCANNING", 111),
            state("SCANNING", "STOPPING_STAGE_1", 120), state("STOPPING_STAGE_1", "SCANNING", 121),
            line("WARNING alert lidar_fault: The lidar reports a fault. [0113, 0401]", 125, PHONE),
            line("INFO cleared lidar_fault", 130, PHONE), line("INFO cleared storage_low", 131, PHONE), line("INFO listening on 10.55.0.1:8080", 131, PHONE),
            state("SCANNING", "STOPPING", 140), state("STOPPING", "STOPPED", 141),
            state("STOPPED", "STARTING_STOP_SCAN", 150), state("STARTING_STOP_SCAN", "STOP_SCAN_IN_INITIAL_PROGRESS", 151), state("STOPING_STOP_SCAN", "IDLE", 190),
            line("No recording for 300 s, the lidar goes to rest", 500),
            line("Waking the lidar", 600), line("WorkModeCallack, status:0, handle:1, ret_code:0, error_key:0wakey wakey lidar with handle1", 601),
            *(line("Query lidar internal info failed.", 700 + i) for i in range(5)), line("Query lidar internal info failed.", 800),
            line("mandeye_controller.service: Main process exited, code=dumped, status=6/ABRT", 900, SYSLOG_IDENTIFIER="systemd", UNIT=RECORDER),
            line("program: /opt/mandeye/control_program 0.82-3 mandeye-direct-cm5.h", 936), line(" **** Adding lidar 47MDL9T0020193 handle 1", 937),
            state("IDLE", "LIDAR_ERROR", 1000)))
        self.assertTrue(complete)
        self.assertEqual([(e["kind"], e["level"], e["text"], e["times"]) for e in found], [
            ("link", "warning", "Cable: no signal", 1), ("link", "info", "Cable: signal, 100Mbps", 1), ("restart", "info", "The recording program 0.82-3 started", 1),
            ("found", "info", "Found: 47MDL9T0020193", 1), ("clock", "info", "Its clock is not set yet", 60), ("recording", "info", "Recording started", 1),
            ("fault", "warning", "Alert: The lidar reports a fault. [0113, 0401]. Its motion sensor does not work. Its network connection was disturbed", 1),
            ("alert", "info", "Over: The lidar reports a fault.", 1), ("alert", "info", "Over: Less than a few minutes of recording left.", 1), ("recording", "info", "Recording ended", 1),
            ("recording", "info", "Still scan started", 1), ("recording", "info", "Still scan ended", 1), ("rest", "info", "Goes to rest, 300 s without a recording", 1),
            ("rest", "info", "Is woken", 1), ("rest", "info", "Is told to turn", 1), ("silence", "warning", "Does not answer", 5), ("silence", "warning", "Does not answer", 1),
            ("restart", "critical", "The recording program ended by itself (ABRT)", 1), ("restart", "warning", "The recording program 0.82-3 started again", 1),
            ("found", "info", "Found: 47MDL9T0020193", 1), ("silence", "critical", "The recording program gave the lidar up", 1)])
        for e in found:
            check("LidarEvent", e)
        self.assertEqual(found[4]["until"], journal.local(START + 97))

    def test_every_known_line_gets_past_the_quick_look(self):
        from mandeye_gateway.lidar_events import INTERESTING, SIMPLE
        for pattern, *_ in SIMPLE:
            text = pattern.pattern.replace(r"(\d+)", "5").replace(" +", " ").replace("[Ii]", "i")
            self.assertTrue(pattern.search(text) and INTERESTING.search(line(text).encode()), text)

    def test_a_clock_that_was_set_back(self):
        found, _ = events(entries(*(line("Query lidar internal info failed.", at) for at in (1000, 1010, 400, 410, 409.5))))
        self.assertEqual([(e["at"], e["times"]) for e in found], [(journal.local(START + 1000), 2), (journal.local(START + 400), 3)])

    def test_a_long_day(self):
        found, complete = events(entries(*(line(f"eth0: Link is {('Up', 'Down')[i % 2]}", i, None) for i in range(1500))))
        self.assertEqual((len(found), complete, found[-1]["text"]), (1000, False, "Cable: no signal"))


class Asked(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {"PATH": f"{self.folder}:{os.environ['PATH']}"}))
        self.config = Config(token=TOKEN, switches=str(self.folder / "state"))
        (self.folder / "state").mkdir()
        await self.serve()

    async def serve(self):
        self.service = DemoService(self.config)
        await self.service.open()
        self.runner = web.AppRunner(build(self.service, TOKEN, self.folder / "none"))
        await self.runner.setup()
        socket = listen("127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{socket.getsockname()[1]}"
        await web.SockSite(self.runner, socket).start()
        self.http = aiohttp.ClientSession(headers={"X-Mandeye-Token": TOKEN})

    async def stop(self):
        await self.http.close()
        await self.service.close()
        await self.runner.cleanup()

    asyncTearDown = stop

    def journalctl(self, script):
        """What the program does; `out` prints lines, newest first, `args` is what it was called with"""
        file = self.folder / "journalctl"
        file.write_text(f"#!{sys.executable}\nimport os, sys, time\nargs = sys.argv[1:]\n"
                        f"open({str(self.folder / 'calls')!r}, 'a').write(' '.join([str(os.getpid()), str(os.nice(0)), *args]) + '\\n')\n"
                        "def out(*lines):\n    print(*lines, sep='\\n', flush=True)\n" + script)
        file.chmod(0o755)

    def calls(self):
        file = self.folder / "calls"
        return [x.split(" ") for x in file.read_text().splitlines()] if file.exists() else []

    def alive(self):
        return [pid for pid, *_ in self.calls() if os.path.exists(f"/proc/{pid}") and "Z" not in pathlib.Path(f"/proc/{pid}/stat").read_text().split(")")[1][:3]]

    async def ask(self, path, code=200, schema=None, method="GET", headers=None, **kwargs):
        async with self.http.request(method, self.url + path, headers=headers, **kwargs) as r:
            data = await r.json()
            self.assertEqual(r.status, code, data)
        check(schema or ("Error" if code != 200 else "Log"), data)
        return data

    async def test_a_log(self):
        self.journalctl(f"out({line('Error saving laz file', 9)!r}, {line('Invalid line: $GNGGA,1,4807.038,N', 8)!r}, {line('wpa_passphrase=abc', 7)!r}, {line('all is well ' + TOKEN, 6)!r})")
        self.assertIn("logs", (await self.ask("/v1/info", schema="Info"))["can"])
        log = await self.ask("/v1/logs?part=recorder&start=-1")
        self.assertEqual((log["lines"], log["cut"], log["limited"], log["start"]), (4, False, False, -1))
        self.assertEqual([x.split(" ", 2)[2] for x in log["text"].splitlines()], ["control_program: all is well (removed)", "control_program: wpa_passphrase=(removed)",
                                                                                "control_program: Invalid line: (removed)", "control_program: Error saving laz file"])
        log = await self.ask("/v1/logs?part=recorder&level=warnings")
        self.assertEqual(log["lines"], 2)
        (_, nice, *args), (_, _, *now) = self.calls()
        self.assertEqual(nice, "19")
        self.assertIn("--boot=-1", args)
        self.assertIn("--boot=0", now)
        self.assertEqual(args[-4:], [f"_SYSTEMD_UNIT={RECORDER}", "+", "_PID=1", f"UNIT={RECORDER}"])
        self.assertNotIn("-n", args)

    async def test_kernel_and_the_word_error(self):
        self.journalctl(f"out({line('usb 1-1: error -71', 2, None)!r}, {line('Undervoltage detected!', 1, None, 2)!r})")
        self.assertIn("Undervoltage", (await self.ask("/v1/logs?part=kernel&level=warnings"))["text"])
        self.assertEqual(self.calls()[0][-1], "_TRANSPORT=kernel")

    async def test_hostile_questions(self):
        self.journalctl("out()")
        for query in ("", "part=", "part=ssh.service", "part=recorder%00", "part=Recorder", "part=-u&part=recorder", "part=recorder&start=1", "part=recorder&start=-1000", "part=recorder&start=-0",
                      "part=recorder&start=--file=/etc/shadow", "part=recorder&start=0%20-u%20ssh", "part=recorder&start=%D9%A1", "part=recorder&start=-1%0A", "part=recorder&start=1e1", "part=recorder&start=",
                      "part=recorder&level=debug", "part=../recorder", "part=recorder%20ssh"):
            await self.ask("/v1/logs?" + query, 400)
        for query in ("start=all", "start=5", "start=;reboot"):
            await self.ask("/v1/logs/lidar?" + query, 400)
        self.assertEqual(self.calls(), [])

    async def test_no_code(self):
        self.journalctl("out()")
        for headers in ({"X-Mandeye-Token": ""}, {"X-Mandeye-Token": "wrong"}):
            for path in ("/v1/logs?part=recorder", "/v1/logs/starts", "/v1/logs/lidar", "/v1/statistics", "/v1/switches"):
                await self.ask(path, 401, headers=headers)
            await self.ask("/v1/switches", 401, method="PUT", json={"statistics": False}, headers=headers)
        self.assertEqual((self.calls(), self.service.switches.all()), ([], {"statistics": "on", "logs": "on"}))

    async def test_much_too_much(self):
        self.config.logs.most_kb = 50
        self.journalctl(f"i = 0\nwhile True:\n    out(*[{line('%s ' + 'x' * 80)!r}.replace('%s', str(i + k)) for k in range(500)]); i += 500")
        start = time.monotonic()
        log = await self.ask("/v1/logs?part=recorder")
        self.assertLess(time.monotonic() - start, 3)
        self.assertTrue(log["cut"])
        self.assertLessEqual(len(log["text"]), 50_000)
        self.assertRegex(log["text"].splitlines()[-1], "control_program: 0 x")  # the newest
        self.assertEqual(self.alive(), [])
        self.assertEqual(log["lines"], log["text"].count("\n") + 1)
        before = len(os.listdir("/proc/self/fd"))
        for _ in range(4):
            await self.ask("/v1/logs?part=recorder")
        self.assertEqual(len(os.listdir("/proc/self/fd")), before)

    async def test_one_endless_line(self):
        self.enterContext(mock.patch.object(journal, "LIMIT_S", 1.5))
        self.journalctl("while True: sys.stdout.write('x' * 100000)")
        await self.ask("/v1/logs?part=recorder", 503)
        self.assertEqual(self.alive(), [])

    async def test_hanging(self):
        self.enterContext(mock.patch.object(journal, "LIMIT_S", 0.7))
        self.journalctl("time.sleep(60)")
        self.assertEqual((await self.ask("/v1/logs?part=recorder", 503))["error"], "log_silent")
        self.assertEqual(self.alive(), [])
        self.journalctl(f"out({line('newest')!r}); time.sleep(60)")
        log = await self.ask("/v1/logs?part=recorder")
        self.assertEqual((log["lines"], log["cut"]), (1, True))
        self.assertEqual(self.alive(), [])

    async def test_endless_complaints(self):
        self.enterContext(mock.patch.object(journal, "LIMIT_S", 4))
        for first in ("", f"out({line('newest')!r})\n"):
            self.journalctl(f"{first}while True: os.write(2, b'x' * 65536)")
            start = time.monotonic()
            if first:
                self.assertTrue((await self.ask("/v1/logs?part=recorder"))["cut"])
            else:
                self.assertEqual((await self.ask("/v1/logs?part=recorder", 503))["error"], "no_log")
            self.assertLess(time.monotonic() - start, 2)
            self.assertEqual(self.alive(), [])
        self.journalctl("print('No journal files were opened due to insufficient permissions.', file=sys.stderr, flush=True)\nwhile True: os.write(2, b'x' * 65536)")
        self.assertEqual((await self.ask("/v1/logs?part=recorder", 503))["error"], "no_access")

    async def test_one_at_a_time(self):
        self.journalctl(f"time.sleep(1); out({line(ALL)!r})")
        first = asyncio.create_task(self.ask("/v1/logs?part=recorder"))
        await asyncio.sleep(0.4)
        for path in ("/v1/logs?part=kernel", "/v1/logs/starts", "/v1/logs/lidar"):
            self.assertEqual((await self.ask(path, 503))["error"], "busy")
        self.assertIn(ALL, (await first)["text"])
        self.assertEqual(len(self.calls()), 1)
        await self.ask("/v1/logs?part=recorder")

    async def test_phone_goes_away(self):
        self.journalctl("time.sleep(60)")
        with self.assertRaises(asyncio.TimeoutError):
            await self.http.get(self.url + "/v1/logs?part=recorder", timeout=aiohttp.ClientTimeout(total=1))
        self.assertEqual(len(self.calls()), 1)
        await asyncio.sleep(1)
        self.assertEqual(self.alive(), [])
        self.journalctl(f"out({line(ALL)!r})")
        await self.ask("/v1/logs?part=recorder")

    async def test_the_service_is_not_held_up(self):
        self.config.logs.most_kb = 9000
        self.journalctl(f"out(*[{line('State transtion from IDLE to IDLE, nothing')!r}] * 60000)")
        slow, busy = 0, asyncio.create_task(self.ask("/v1/logs?part=recorder"))
        while not busy.done():
            start = time.monotonic()
            await self.ask("/v1/status", schema="Status")
            slow = max(slow, time.monotonic() - start)
            await asyncio.sleep(0.02)
        self.assertEqual((await busy)["lines"], 60000)
        self.assertLess(slow, 1)

    async def test_troubles_have_names(self):
        for said, code, status, name in (
                ("Hint: You are currently not seeing messages from other users and the system.\n      Users in groups 'adm', 'systemd-journal' can see all messages.", 0, 503, "no_access"),
                ("No journal files were opened due to insufficient permissions.", 1, 503, "no_access"), ("No journal files were found.", 0, 503, "no_log"),
                ("Data from the specified boot (-9) is not available: No such boot ID in journal", 1, 404, "no_start"), ("Something else", 1, 503, "no_log")):
            self.journalctl(f"print({said!r}, file=sys.stderr); sys.exit({code})")
            self.assertEqual((await self.ask("/v1/logs?part=recorder", status))["error"], name, said)
        (self.folder / "journalctl").unlink()
        with mock.patch.dict(os.environ, {"PATH": str(self.folder)}):  # no such program at all
            self.assertEqual((await self.ask("/v1/logs?part=recorder", 503))["error"], "no_log")
            self.assertNotIn("logs", (await self.ask("/v1/info", schema="Info"))["can"])

    async def test_starts(self):
        for text in (" -1 4ffbb4a3b2a94c2c8f1b0f8c5e1d2a3b Mon 2026-12-28 09:00:01 UTC—Mon 2026-12-28 10:00:02 UTC\n  0 5ffbb4a3b2a94c2c8f1b0f8c5e1d2a3b Tue 2026-12-29 09:00:01 UTC—Tue 2026-12-29 10:00:02 UTC",
                     "IDX BOOT ID                          FIRST ENTRY                 LAST ENTRY\n -1 4ffbb4a3b2a94c2c8f1b0f8c5e1d2a3b Mon 2026-12-28 09:00:01 UTC Mon 2026-12-28 10:00:02 UTC\n"
                     "  0 5ffbb4a3b2a94c2c8f1b0f8c5e1d2a3b Tue 2026-12-29 09:00:01 UTC Tue 2026-12-29 10:00:02 UTC"):
            self.journalctl(f"out({text!r})")
            self.service.journal._starts = None
            answer = await self.ask("/v1/logs/starts", schema="LogStarts")
            found = answer["starts"]
            self.assertEqual(([s["start"] for s in found], answer["limited"]), ([0, -1], False))
            self.assertEqual((found[1]["first_at"], found[1]["last_at"]), (journal.local(1798448401), journal.local(1798452002)))
            self.assertLess(abs(datetime.fromisoformat(found[0]["last_at"]).timestamp() - time.time()), 3)  # this one goes on
        self.assertEqual(len(self.calls()), 2)
        await self.ask("/v1/recording/start", schema="CommandResult", method="POST")
        answer = await self.ask("/v1/logs/starts", schema="LogStarts")
        self.assertEqual((answer["starts"][1], answer["limited"], len(self.calls())), (found[1], False, 2))  # known already

    async def test_starts_during_a_recording(self):
        self.journalctl("time.sleep(60)")
        busy = asyncio.create_task(self.ask("/v1/logs/starts", schema="LogStarts"))
        await asyncio.sleep(0.5)
        await self.ask("/v1/recording/start", schema="CommandResult", method="POST")  # begins meanwhile
        answer = await asyncio.wait_for(busy, 3)
        self.assertEqual(([s["start"] for s in answer["starts"]], answer["limited"], self.alive()), ([0], True, []))
        booted = float(pathlib.Path("/proc/uptime").read_text().split()[0])
        self.assertLess(abs(time.time() - booted - datetime.fromisoformat(answer["starts"][0]["first_at"]).timestamp()), 3)
        self.assertEqual((await self.ask("/v1/logs/starts", schema="LogStarts"))["limited"], True)
        self.assertEqual(len(self.calls()), 1)

    async def test_lidar_events(self):
        self.journalctl(f"out({line('eth0: Link is Down', 5, None)!r}, {line('nothing')!r}, {line('Waking the lidar', 1)!r})")
        found = await self.ask("/v1/logs/lidar?start=-3", schema="LidarEvents")
        self.assertEqual([e["text"] for e in found["events"]], ["Is woken", "Cable: no signal"])
        self.assertEqual((found["cut"], found["start"]), (False, -3))

    async def test_during_a_recording(self):
        self.journalctl(f"out({line(ALL)!r})")
        await self.ask("/v1/recording/start", schema="CommandResult", method="POST")
        for path, schema in (("/v1/logs?part=recorder", "Log"), ("/v1/logs/lidar", "LidarEvents")):
            self.assertTrue((await self.ask(path, schema=schema))["limited"])
            args = self.calls()[-1]
            self.assertEqual(args[args.index("-n") + 1], "500")

    async def test_a_recording_begins_meanwhile(self):
        self.journalctl("time.sleep(60)")
        busy = asyncio.create_task(self.ask("/v1/logs?part=recorder", 409))
        await asyncio.sleep(0.5)
        await self.ask("/v1/recording/start", schema="CommandResult", method="POST")
        self.assertEqual((await asyncio.wait_for(busy, 3))["error"], "recording")
        self.assertEqual(self.alive(), [])

    async def test_switches(self):
        self.journalctl("out()")
        state = self.folder / "state"
        put = lambda code=200, **body: self.ask("/v1/switches", code, "Switches" if code == 200 else "Error", "PUT", json=body)  # noqa: E731
        for body in ({}, {"logs": "off"}, {"logs": 0}, {"everything": False}, {"statistics": False, "logs": None}):
            await put(400, **body)
        self.assertEqual(list(state.iterdir()), [])
        self.assertEqual(await put(logs=False), {"statistics": "on", "logs": "off"})
        for path in ("/v1/logs?part=recorder", "/v1/logs/starts", "/v1/logs/lidar"):
            self.assertEqual((await self.ask(path, 409))["error"], "switched_off")
        self.assertEqual(self.calls(), [])
        self.assertEqual([(f.name, f.stat().st_size) for f in state.iterdir()], [("logs-off", 0)])
        await self.stop()
        await self.serve()  # another phone, after a restart
        self.assertEqual(await self.ask("/v1/switches", schema="Switches"), {"statistics": "on", "logs": "off"})
        self.assertEqual(await put(logs=True, statistics=True), {"statistics": "on", "logs": "on"})
        self.assertEqual(list(state.iterdir()), [])
        await self.ask("/v1/logs?part=recorder")

    async def test_forbidden_by_the_settings(self):
        self.journalctl("out()")
        await self.stop()
        self.config.logs.allowed = self.config.statistics.allowed = False
        await self.serve()
        for path in ("/v1/logs?part=recorder", "/v1/logs/starts", "/v1/logs/lidar", "/v1/statistics"):
            self.assertEqual((await self.ask(path, 409))["error"], "not_allowed")
        self.assertEqual((await self.ask("/v1/switches", 409, method="PUT", json={"logs": True}))["error"], "not_allowed")
        self.assertEqual((self.calls(), await self.ask("/v1/switches", schema="Switches")), ([], {"statistics": "never", "logs": "never"}))

    async def test_a_switch_that_cannot_be_stored(self):
        (self.folder / "state").rmdir()
        self.assertEqual((await self.ask("/v1/switches", 503, method="PUT", json={"logs": False}))["error"], "not_saved")
        self.assertEqual((await self.ask("/v1/switches", schema="Switches"))["logs"], "off")


class Settings(unittest.TestCase):
    def test_wrong_ones_are_named(self):
        from mandeye_gateway.config import load
        with tempfile.TemporaryDirectory() as folder:
            file = pathlib.Path(folder, "a.toml")
            for text in ('[logs]\nallowed = "no"', "[logs]\nmost_kb = 1", "[statistics]\nallowed = 0", "[statistics]\nevery_s = 1"):
                file.write_text(f'token = "{TOKEN}"\n{text}\n')
                self.assertRaisesRegex(ValueError, "logs|statistics", load, file)
            file.write_text(f'token = "{TOKEN}"\n[statistics]\nallowed = false\n')
            self.assertEqual((load(file).statistics.allowed, load(file).logs), (False, Logs()))

    def test_the_command_on_the_scanner(self):
        """mandeye-remote statistics on|off, also with settings from before this function"""
        from mandeye_gateway.config import load
        source = (pathlib.Path(__file__).parents[2] / "installer/files/mandeye-remote").read_text()
        with tempfile.TemporaryDirectory() as folder:
            for old in (f'token = "{TOKEN}"\n[map]\npoints_most = 200000\n', (pathlib.Path(__file__).parents[1] / "config.toml").read_text().replace('token = ""', f'token = "{TOKEN}"'),
                        f'token = "{TOKEN}"\n[statistics]\n'):
                file, off, script = (pathlib.Path(folder, x) for x in ("a.toml", "statistics-off", "script"))
                file.write_text(old)
                before = load(file)
                script.write_text(source.replace("/etc/mandeye-gateway.toml", str(file)).replace("/var/lib/mandeye-gateway/", f"{folder}/").replace('[ "$(id -u)" = 0 ]', "true").replace("systemctl", "true"))
                script.write_text(script.read_text().replace("/opt/mandeye-gateway", str(pathlib.Path(__file__).parents[1])))
                run = lambda *a: subprocess.run(["sh", script, *a], capture_output=True).returncode  # noqa: E731
                for word, allowed in (("off", False), ("off", False), ("on", True), ("off", False), ("on", True)):
                    off.touch()
                    self.assertEqual((run("statistics", word), load(file).statistics.allowed, load(file).logs.allowed, off.exists()), (0, allowed, True, not allowed))
                self.assertEqual(load(file), before)
                self.assertEqual((run("logs", "off"), load(file).logs.allowed, run("logs", "maybe"), run("logs")), (0, False, 2, 2))
                chosen = [pathlib.Path(folder, "telemetry-" + x) for x in ("always", "next", "now")]
                for x in chosen:
                    x.touch()
                self.assertEqual((run("telemetry", "off"), load(file).telemetry.allowed, any(x.exists() for x in chosen), run("telemetry", "on"), load(file).telemetry.allowed, load(file).logs.allowed), (0, False, False, 0, True, False))

    def test_the_command_and_settings_written_by_hand(self):
        from mandeye_gateway.config import load
        source = (pathlib.Path(__file__).parents[2] / "installer/files/mandeye-remote").read_text().replace("/opt/mandeye-gateway", str(pathlib.Path(__file__).parents[1]))
        with tempfile.TemporaryDirectory() as folder:
            file, off, script = (pathlib.Path(folder, x) for x in ("a.toml", "logs-off", "script"))
            script.write_text(source.replace("/etc/mandeye-gateway.toml", str(file)).replace("/var/lib/mandeye-gateway/", f"{folder}/").replace('[ "$(id -u)" = 0 ]', "true").replace("systemctl", "echo systemctl"))
            run = lambda word: subprocess.run(["sh", script, "logs", word], capture_output=True, text=True)  # noqa: E731
            for text in ("[logs]\n  allowed = true  # mine\n", "[ logs ]\nallowed=true\n", "  [logs]  # mine\n\tallowed   =   true\n[map]\n", "[ logs ]\nmost_kb = 500\n"):
                file.write_text(f'token = "{TOKEN}"\n{text}')
                file.chmod(0o640)
                for word in ("off", "on"):
                    r = run(word)
                    self.assertEqual((r.returncode, load(file).logs.allowed, file.stat().st_mode & 0o777), (0, word == "on", 0o640), (text, r.stderr))
                self.assertEqual("# mine" in text, "# mine" in file.read_text())
            for text in ("logs.allowed = true\n", "logs = { allowed = true }\n", "[logs]\n\"allowed\" = true\n", "[map]\nnonsense\n"):  # right or wrong, but not to be changed by a few patterns
                file.write_text(f'token = "{TOKEN}"\n{text}')
                off.touch()
                before = file.read_text()
                r = run("on" if "nonsense" in text else "off")
                self.assertEqual((r.returncode, file.read_text(), r.stdout, off.exists()), (1, before, "", True), text)
                self.assertIn("Not changed", r.stderr)
            self.assertEqual(sorted(f.name for f in pathlib.Path(folder).iterdir()), ["a.toml", "logs-off", "script"])
