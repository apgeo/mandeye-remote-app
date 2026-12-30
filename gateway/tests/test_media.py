"""Pictures and voice notes of the marks: arriving, refused, cut off, removed, and the page that shows them."""
import asyncio
import csv
import os
import pathlib
import re
import tempfile
import unittest
import unittest.mock
from html.parser import HTMLParser
from urllib.parse import unquote

import aiohttp
from aiohttp import web

from mandeye_gateway.config import Config
from mandeye_gateway.demo import DemoService
from mandeye_gateway.server import build, listen
from schema import check

TOKEN = "0123456789abcdef"
PICTURE = b"\xff\xd8\xff\xe0" + os.urandom(1_500_000)
VOICE = b"\0\0\0\x18ftypmp42" + os.urandom(40_000)
FOLDER = "continousScanning_0007"


class Media(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.service = DemoService(Config(token=TOKEN))
        self.notes = self.service.config.notes
        await self.service.open()
        self.root = pathlib.Path(self.service.config.recordings)
        (self.root / FOLDER).mkdir()
        for name in ("lidar0000.laz", "imu0000.csv"):
            (self.root / FOLDER / name).write_bytes(b"x")
        self.runner = web.AppRunner(build(self.service, TOKEN, self.root / "none"))
        await self.runner.setup()
        socket = listen("127.0.0.1", 0)
        self.port = socket.getsockname()[1]
        await web.SockSite(self.runner, socket).start()
        self.http = aiohttp.ClientSession(f"http://127.0.0.1:{self.port}", headers={"X-Mandeye-Token": TOKEN})
        self.survey = f"/v1/surveys/{FOLDER}-0"
        self.mark = self.survey + "/marks/m1"
        self.assertEqual((await self.ask("PUT", self.mark, json={"kind": "Junction", "text": "a <b> & c", "at_s": 1}))[0], 200)

    async def asyncTearDown(self):
        await self.http.close()
        await self.service.close()
        await self.runner.cleanup()

    async def ask(self, method, path, **more):
        async with self.http.request(method, path, **more) as r:
            answer = await r.json()
        if r.status == 200 and "id" in answer:
            check("Survey", answer)
        return r.status, answer

    async def send(self, name, data=PICTURE, mark=None):
        code, answer = await self.ask("PUT", f"{mark or self.mark}/media/{name}", data=data)
        return code, answer.get("error") or [x["name"] for x in answer["marks"][0]["media"]]

    def there(self):
        return sorted(p.relative_to(self.root / "notes").as_posix() for p in (self.root / "notes").rglob("*") if p.is_file())

    async def test_arrive_are_listed_copied_and_shown(self):
        before = sorted(os.listdir(self.root / FOLDER))
        self.assertEqual(await self.send("m1-b.jpg"), (200, ["m1-b.jpg"]))
        self.assertEqual(await self.send("m1-a.m4a", VOICE), (200, ["m1-a.m4a", "m1-b.jpg"]))
        self.assertEqual(await self.send("m1-b.jpg"), (200, ["m1-a.m4a", "m1-b.jpg"]))  # the answer was lost, so once more
        place = f"{FOLDER}_0000/media"
        self.assertEqual((self.root / "notes" / place / "m1-b.jpg").read_bytes(), PICTURE)
        self.assertEqual(self.there(), sorted([f"{FOLDER}_0000.{x}" for x in ("csv", "html", "txt")] + [f"{place}/m1-a.m4a", f"{place}/m1-b.jpg"]))
        self.assertEqual(sorted(os.listdir(self.root / FOLDER)), before)  # HDMapping reads what is there

        async with self.http.get(self.survey + "/files") as r:
            sizes = {f["path"]: f["bytes"] for f in (await r.json())["files"]}
        self.assertEqual(sizes[f"notes/{place}/m1-b.jpg"], len(PICTURE))
        async with self.http.get(f"{self.survey}/files/notes/{place}/m1-a.m4a") as r:
            self.assertEqual((r.status, await r.read()), (200, VOICE))

        page = (self.root / f"notes/{FOLDER}_0000.html").read_text()
        links = []
        reader = HTMLParser()
        reader.handle_starttag = lambda tag, attrs: links.extend(v for k, v in attrs if k in ("src", "href"))
        reader.feed(page)
        self.assertEqual({(self.root / "notes" / unquote(x)).stat().st_size for x in links}, {len(PICTURE), len(VOICE)})
        self.assertIn("a &lt;b&gt; &amp; c", page)
        self.assertNotIn("<b>", page)
        with open(self.root / f"notes/{FOLDER}_0000.csv", newline="") as f:
            self.assertEqual(next(csv.DictReader(f))["media"], f"notes/{place}/m1-a.m4a;notes/{place}/m1-b.jpg")

    async def test_a_changed_mark_keeps_them_and_a_removed_one_does_not(self):
        await self.send("m1-a.jpg")
        await self.send("m1-b.jpg")
        _, survey = await self.ask("PUT", self.mark, json={"kind": "Junction", "text": "other", "at_s": 1})
        self.assertEqual(len(survey["marks"][0]["media"]), 2)
        for _ in range(2):  # the second time there is nothing left to remove
            _, survey = await self.ask("DELETE", self.mark + "/media/m1-a.jpg")
            self.assertEqual([x["name"] for x in survey["marks"][0]["media"]], ["m1-b.jpg"])
        self.assertEqual([p for p in self.there() if "media" in p], [f"{FOLDER}_0000/media/m1-b.jpg"])
        await self.ask("DELETE", self.mark)
        self.assertEqual([p for p in self.there() if "media" in p], [])
        self.assertNotIn("<section>", (self.root / f"notes/{FOLDER}_0000.html").read_text())

    async def test_refused(self):
        self.assertEqual(await self.send("m1-a.jpg", b"GIF89a, not a picture"), (400, "bad_media"))
        self.assertEqual(await self.send("m1-a.m4a", PICTURE), (400, "bad_media"))
        self.assertEqual(await self.send("m1-a.jpg", b"\xff\xd8"), (400, "bad_media"))
        self.assertEqual(await self.send("m1-a.jpg", mark=self.survey + "/marks/none"), (404, "no_mark"))
        self.assertEqual(await self.send("m1-a.jpg", mark="/v1/surveys/none/marks/m1"), (404, "no_mark"))
        for bad in ("a.html", "..%2fa.jpg", "a.jpg.new", "a%00.jpg"):
            async with self.http.put(aiohttp.client.URL(f"{self.mark}/media/{bad}", encoded=True), data=PICTURE) as r:
                self.assertEqual(r.status, 404, bad)
        self.notes.max_media_mb = 1.0
        self.assertEqual(await self.send("m1-a.jpg"), (400, "bad_size"))
        self.notes.max_media_mb, self.notes.max_media = 25.0, 1
        self.assertEqual((await self.send("m1-a.jpg"))[0], 200)
        self.assertEqual(await self.send("m1-b.jpg"), (400, "too_many"))
        self.assertEqual((await self.send("m1-a.jpg"))[0], 200)  # not one more, the same again
        self.notes.media_reserve_mb = 1e9
        self.assertEqual(await self.send("m1-a.jpg"), (503, "no_room"))
        self.notes.media = False
        self.assertEqual(await self.send("m1-a.jpg"), (409, "not_allowed"))
        self.assertNotIn("media", self.service.info()["can"])
        self.assertEqual([p for p in self.there() if "media" in p], [f"{FOLDER}_0000/media/m1-a.jpg"])

    async def half(self, name="m1-a.jpg"):
        """A phone that has sent the first half."""
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(f"PUT {self.mark}/media/{name} HTTP/1.1\r\nHost: x\r\nX-Mandeye-Token: {TOKEN}\r\nContent-Length: {len(PICTURE)}\r\n\r\n".encode() + PICTURE[:700_000])
        await writer.drain()
        for _ in range(100):
            if self.service.receiving:
                break
            await asyncio.sleep(0.02)
        self.assertEqual(len(self.service.receiving), 1)
        return reader, writer

    async def nothing_left(self):
        for _ in range(100):
            if not self.service.receiving and not [p for p in self.there() if "media" in p]:
                return
            await asyncio.sleep(0.02)
        self.fail((self.service.receiving, self.there()))

    async def test_a_lost_link_leaves_nothing_behind(self):
        _, writer = await self.half()
        await self.service.tick()
        self.assertFalse(self.service.status()["safe_to_power_off"])
        self.assertEqual(await self.send("m1-a.jpg"), (503, "busy"))  # the same one twice at once would be mixed up
        self.assertEqual((await self.service.power_off())["reason"], "not_possible" if not self.service._can_power_off() else "copying")
        writer.transport.abort()
        await self.nothing_left()
        self.assertEqual((await self.send("m1-a.jpg"))[0], 200)

    async def test_the_recording_comes_first(self):
        reader, writer = await self.half()
        _, result = await self.ask("POST", "/v1/recording/start")
        self.assertEqual(result["result"], "accepted")
        writer.write(PICTURE[700_000:900_000])
        self.assertRegex((await asyncio.wait_for(reader.readline(), 5)).decode(), "409")
        writer.close()
        await self.nothing_left()
        self.assertEqual(await self.send("m1-a.jpg"), (409, "recording"))
        self.notes.media_while_recording = True
        self.assertEqual((await self.send("m1-a.jpg"))[0], 200)

    async def test_a_mark_removed_meanwhile(self):
        reader, writer = await self.half()
        await self.ask("DELETE", self.mark)
        writer.write(PICTURE[700_000:])
        self.assertRegex((await asyncio.wait_for(reader.readline(), 5)).decode(), "404")
        writer.close()
        await self.nothing_left()

    async def test_no_way_out_of_the_stick(self):
        outside = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        (outside / "x.jpg").write_bytes(b"not of the stick")
        (self.root / f"notes/{FOLDER}_0000").mkdir(parents=True, exist_ok=True)
        os.symlink(outside, self.root / f"notes/{FOLDER}_0000/media")
        self.assertEqual(await self.send("m1-a.jpg"), (503, "not_saved"))
        entry = {"type": "picture", "bytes": 16}
        mark = self.service.tracker.store.surveys[0]["marks"][0]
        mark["media"] = [{**entry, "name": "x.jpg", "path": p} for p in (f"notes/{FOLDER}_0000/media/x.jpg", "../x.jpg", str(outside / "x.jpg"), f"{FOLDER}/lidar0000.laz")]
        self.assertFalse([p for p in await self.service.files(f"{FOLDER}-0") if p.endswith(".jpg")])
        await self.ask("DELETE", self.mark)
        self.assertEqual(os.listdir(outside), ["x.jpg"])
        self.assertTrue((self.root / FOLDER / "lidar0000.laz").exists())

    async def test_a_list_from_elsewhere_does_not_say_where_to_write(self):
        self.service.tracker.store.surveys[0]["marks"][0]["media"] = [{"name": "m1-a.jpg", "type": "picture", "bytes": 1, "path": f"{FOLDER}/lidar0000.laz"}]
        self.assertEqual((await self.send("m1-a.jpg"))[0], 200)
        self.assertEqual((self.root / FOLDER / "lidar0000.laz").read_bytes(), b"x")
        self.assertIn(f"{FOLDER}_0000/media/m1-a.jpg", self.there())

    async def test_removed_while_the_list_cannot_be_written(self):
        await self.send("m1-a.jpg")
        store = self.service.tracker.store
        with unittest.mock.patch("mandeye_gateway.surveys.os.fsync", side_effect=OSError):
            await self.ask("DELETE", self.mark + "/media/m1-a.jpg")
        self.assertFalse(store.saved)
        self.assertIn(f"{FOLDER}_0000/media/m1-a.jpg", self.there())  # the list on the stick still names it
        for _ in range(3):
            await self.service.tick()
        self.assertTrue(store.saved)
        self.assertEqual([p for p in self.there() if "media" in p], [])

    async def test_lists_of_older_versions(self):
        store = self.service.tracker.store
        for m in store.surveys[0]["marks"]:
            del m["media"]
        store.save()
        store.load()
        self.assertEqual((await self.send("m1-a.jpg"))[0], 200)
        self.assertTrue(re.search(r"picture: notes/", (self.root / f"notes/{FOLDER}_0000.txt").read_text()))
