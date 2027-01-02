"""The beeps of the recorder: the file on the stick, and the interface."""
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

from mandeye_gateway import buzzer
from mandeye_gateway.controller import sound
from test_server import Server

DEFAULT = {"enabled": True, "volume": 100, "interval_s": 0}


class File(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.file = pathlib.Path(self.root, buzzer.FILE)

    def test_everything_else_stays(self):
        buzzer.write(self.root, {"volume": 30})
        self.assertEqual(json.loads(self.file.read_text()), {"buzzer": {"volume": 30}})
        self.file.write_text('{"lidar_sdk": "LIVOX_SDK2", "buzzer": {"volume": 30, "own": [1]}}')
        buzzer.write(self.root, {"enabled": False})
        self.assertEqual(json.loads(self.file.read_text()), {"lidar_sdk": "LIVOX_SDK2", "buzzer": {"volume": 30, "own": [1], "enabled": False}})
        self.assertEqual(os.listdir(self.root), [buzzer.FILE])

    def test_a_file_with_a_mistake_is_not_replaced(self):
        for text in ('{"lidar_sdk": ', "[1]", "", "\udcff"):
            self.file.write_bytes(text.encode(errors="surrogateescape"))
            with self.assertRaises(buzzer.Unreadable):
                buzzer.write(self.root, {"volume": 30})
            self.assertEqual(self.file.read_bytes(), text.encode(errors="surrogateescape"))

    def test_it_does_not_follow_a_link(self):
        other = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()), "other")
        other.write_text("{}")
        self.file.symlink_to(other)
        with self.assertRaises(OSError):
            buzzer.write(self.root, {"volume": 30})
        self.assertEqual(other.read_text(), "{}")

    def test_a_full_stick_leaves_the_old_file(self):
        self.file.write_text("{}")
        with mock.patch("os.fsync", side_effect=OSError), self.assertRaises(OSError):
            buzzer.write(self.root, {"volume": 30})
        self.assertEqual((self.file.read_text(), os.listdir(self.root)), ("{}", [buzzer.FILE]))

    def test_what_the_recorder_tells(self):
        self.assertEqual(sound({"buzzer": False, "buzzer_volume": 20, "buzzer_interval_s": 5}), {"enabled": False, "volume": 20, "interval_s": 5})
        with self.assertRaises(KeyError):
            sound({"buzzer": True})


class Interface(unittest.IsolatedAsyncioTestCase):
    asyncSetUp, asyncTearDown, call = Server.asyncSetUp, Server.asyncTearDown, Server.call

    async def ask(self, code=200, **body):
        return await self.call("PUT" if body else "GET", "/v1/buzzer", "Buzzer" if code == 200 else "Error", code, **({"json": body} if body else {}))

    async def test_changing(self):
        self.assertIn("buzzer", (await self.call("GET", "/v1/info", "Info"))["can"])
        self.assertEqual(await self.ask(), DEFAULT)
        self.assertEqual(await self.ask(volume=25), {**DEFAULT, "volume": 25})
        self.assertEqual(await self.ask(enabled=False, interval_s=60), {"enabled": False, "volume": 25, "interval_s": 60})
        for wrong in ({"volume": 0}, {"volume": 101}, {"volume": 2.5}, {"volume": True}, {"enabled": 1}, {"enabled": None}, {"interval_s": -1}, {"interval_s": 3601}, {"loud": 1}, {"volume": 20, "enabled": "no"}):
            self.assertEqual((await self.ask(400, **wrong))["error"], "bad_buzzer", wrong)
        self.assertEqual((await self.ask())["volume"], 25)
        await self.call("PUT", "/v1/buzzer", "Error", 401, json={"volume": 30}, headers={"X-Mandeye-Token": "wrong"})

    async def test_what_can_go_wrong(self):
        file = pathlib.Path(self.service.config.recordings, buzzer.FILE)
        file.write_text("{")
        self.assertEqual((await self.ask(409, volume=25))["error"], "bad_file")
        file.unlink()
        with mock.patch("mandeye_gateway.buzzer.Incoming", side_effect=OSError):
            self.assertEqual((await self.ask(503, volume=25))["error"], "not_saved")
        self.assertEqual(await self.ask(), DEFAULT)
        with mock.patch.object(self.service.controller, "command", mock.AsyncMock(return_value=False)):
            self.assertEqual((await self.ask(503, volume=25))["error"], "not_applied")
        with mock.patch.object(self.service.controller, "buzzer", mock.AsyncMock(side_effect=OSError)):
            self.assertEqual((await self.ask(503))["error"], "no_reaction")
        self.service.sample.writable = False
        self.assertEqual((await self.ask(503, volume=25))["error"], "not_saved")

    async def test_an_older_recorder(self):
        self.service.controller.features = ["lidar-rest"]
        self.assertNotIn("buzzer", (await self.call("GET", "/v1/info", "Info"))["can"])
        self.assertEqual((await self.ask(409))["error"], "not_possible")
        self.assertEqual((await self.ask(409, volume=25))["error"], "not_possible")


del Server  # its own tests run in test_server
