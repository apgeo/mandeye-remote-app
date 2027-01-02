"""Looking at the files on the stick: what is there, nothing beside it, and nothing changed."""
import base64
import os
import pathlib
import tempfile
import unittest

import aiohttp
from aiohttp import web

from mandeye_gateway import stick
from mandeye_gateway.config import Config
from mandeye_gateway.demo import DemoService
from mandeye_gateway.server import build, listen
from schema import check

TOKEN = "0123456789abcdef"
JPEG = b"\xff\xd8\xff\xe0" + bytes(range(256)) * 40


class Stick(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.service = DemoService(Config(token=TOKEN))
        await self.service.open()
        self.root = pathlib.Path(self.service.config.recordings)
        self.outside = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.outside / "secret.txt").write_text("not of the stick")
        (self.root / "notes/Höhle 1/media").mkdir(parents=True)
        (self.root / "notes/Höhle 1/media/a.jpg").write_bytes(JPEG)
        (self.root / "notes/Höhle 1.txt").write_text("Höhle 1\n", encoding="utf-8")
        (self.root / "notes/B.txt").write_text("")
        (self.root / "notes/a.txt").write_text("a")
        (self.root / "lidar.laz").write_bytes(b"LASF\0\0" + bytes(1000))
        self.runner = web.AppRunner(build(self.service, TOKEN, self.root / "none"))
        await self.runner.setup()
        socket = listen("127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{socket.getsockname()[1]}"
        await web.SockSite(self.runner, socket).start()
        self.http = aiohttp.ClientSession(headers={"X-Mandeye-Token": TOKEN})

    async def asyncTearDown(self):
        await self.http.close()
        await self.service.close()
        await self.runner.cleanup()

    async def get(self, what, path="", **more):
        async with self.http.get(f"{self.url}/v1/stick/{what}", params={"path": path, **{k.strip("_"): v for k, v in more.items()}}) as r:
            answer = await r.json()
        if r.status == 200:
            check("StickFolder" if what == "folder" else "StickFile", answer)
        return r.status, answer

    async def names(self, path=""):
        return [(e["name"], e["kind"]) for e in (await self.get("folder", path))[1]["entries"]]

    async def test_folders(self):
        self.assertIn("files", self.service.info()["can"])
        self.assertEqual(await self.names("notes"), [("Höhle 1", "folder"), ("a.txt", "file"), ("B.txt", "file"), ("Höhle 1.txt", "file")])
        status, top = await self.get("folder")
        self.assertEqual((status, top["entries"][0]["name"], top["entries"][-1]["name"]), (200, "continousScanning_0000", "lidar.laz"))
        entry = top["entries"][-1]
        self.assertEqual((entry["bytes"], entry["changed_at"][-1]), (1006, "Z"))
        self.assertEqual(await self.names("notes/Höhle 1/media"), [("a.jpg", "file")])
        self.assertEqual(await self.names("continousScanning_0000"), [])
        for bad in ("nothing", "notes/a.txt"):
            self.assertEqual((await self.get("folder", bad))[0], 404, bad)

    async def test_files(self):
        _, text = await self.get("file", "notes/Höhle 1.txt")
        self.assertEqual((text["kind"], text["text"], text["complete"]), ("text", "Höhle 1\n", True))
        _, empty = await self.get("file", "notes/B.txt")
        self.assertEqual((empty["kind"], empty["text"], empty["bytes"], empty["complete"]), ("text", "", 0, True))
        _, picture = await self.get("file", "notes/Höhle 1/media/a.jpg")
        self.assertEqual((picture["kind"], picture["complete"]), ("picture", True))
        kind, data = picture["picture"].split(",")
        self.assertEqual((kind, base64.b64decode(data)), ("data:image/jpeg;base64", JPEG))
        _, laz = await self.get("file", "lidar.laz")
        self.assertEqual((laz["kind"], laz["text"], laz["picture"], laz["bytes"]), ("other", None, None, 1006))
        for bad in ("", "notes", "nothing.txt"):
            self.assertEqual((await self.get("file", bad))[0], 404, bad)

    async def test_large_ones(self):
        (self.root / "long.csv").write_text("ü" * stick.TEXT, encoding="utf-8")
        _, long = await self.get("file", "long.csv")
        self.assertEqual((set(long["text"]), len(long["text"]), long["complete"]), ({"ü"}, stick.TEXT // 2, False))
        (self.root / "odd.csv").write_bytes(b"x" + "ü".encode() * stick.TEXT)  # the limit cuts a letter in two
        self.assertEqual((await self.get("file", "odd.csv"))[1]["text"][-1], "ü")
        (self.root / "old.txt").write_bytes(b"H\xf6hle")  # not UTF-8
        self.assertEqual((await self.get("file", "old.txt"))[1]["text"], "H\ufffdhle")
        (self.root / "huge.jpg").write_bytes(JPEG)
        os.truncate(self.root / "huge.jpg", stick.PICTURE + 1)
        _, huge = await self.get("file", "huge.jpg")
        self.assertEqual((huge["kind"], huge["picture"], huge["complete"]), ("picture", None, False))

    async def test_many_files(self):
        for n in range(450):
            (self.root / "stopScans_0000" / f"imu{n:04d}.csv").touch()
        seen = []
        while (answer := (await self.get("folder", "stopScans_0000", from_=len(seen)))[1])["entries"]:
            self.assertEqual((answer["count"], answer["from"]), (450, len(seen)))
            self.assertLessEqual(len(answer["entries"]), stick.AT_ONCE)
            seen += [e["name"] for e in answer["entries"]]
        self.assertEqual(seen, [f"imu{n:04d}.csv" for n in range(450)])
        for bad in ("-1", "x", "1.5", "\u0661"):
            self.assertEqual((await self.get("folder", "", from_=bad))[0], 400, bad)

    async def test_no_way_out_of_the_stick(self):
        os.symlink(self.outside, self.root / "out")
        os.symlink(self.outside / "secret.txt", self.root / "out.txt")
        os.symlink(self.root / "notes/a.txt", self.root / "in.txt")
        os.mkfifo(self.root / "pipe")
        kinds = dict(await self.names())
        self.assertEqual([kinds[n] for n in ("out", "out.txt", "in.txt", "pipe")], ["other"] * 4)
        up = "../" * 8
        for bad in ("out", "..", ".", "/", "notes/..", "notes/", "notes//Höhle 1", str(self.outside), str(self.root), up + "etc", "a\0b"):
            self.assertEqual((await self.get("folder", bad))[0], 404, bad)
        for bad in ("out.txt", "in.txt", "out/secret.txt", f"../{self.outside.name}/secret.txt", str(self.outside / "secret.txt"), up + "etc/passwd", "notes/../lidar.laz", "pipe", "a\0b"):
            self.assertEqual((await self.get("file", bad))[0], 404, bad)
        async with self.http.get(f"{self.url}/v1/stick/folder", headers={"X-Mandeye-Token": "wrong"}) as r:
            self.assertEqual(r.status, 401)
        for method in ("PUT", "POST", "DELETE"):
            async with self.http.request(method, f"{self.url}/v1/stick/file", params={"path": "notes/a.txt"}) as r:
                self.assertEqual(r.status, 405)

    async def test_the_recording_comes_first(self):
        async with self.http.post(self.url + "/v1/recording/start", json={}) as r:
            self.assertEqual((await r.json())["result"], "accepted")
        self.assertEqual((await self.get("folder", "notes"))[0], 200)
        status, answer = await self.get("file", "notes/a.txt")
        self.assertEqual((status, answer["error"]), (409, "recording"))

    async def test_switched_off_and_no_stick(self):
        self.service.config.copies.allowed = False
        self.assertEqual((await self.get("file", "notes/a.txt"))[1]["error"], "not_allowed")
        self.service.config.copies.allowed = True
        self.service.config.recordings_must_be_mounted = True  # and it is only a folder
        for what in ("folder", "file"):
            status, answer = await self.get(what, "notes" if what == "folder" else "notes/a.txt")
            self.assertEqual((status, answer["error"]), (503, "no_stick"))
