"""HTTP interface, as described in api/openapi.yaml, and the web version of the app."""
import asyncio
import hmac
import json
import math
import os
import pathlib
import re
import socket
import time

from aiohttp import ClientPayloadError, web

from . import buzzer as beeps
from .journal import PARTS, Left, Refused
from .media import NAME, Incoming, looks_right
from .telemetry import MODES

IP_FREEBIND = 15  # allows listening before the access point has its address
LENGTHS = {"name": 100, "project": 100, "team": 200, "note": 4000}
MAX_KIND, MAX_TEXT, MAX_TIME = 40, 500, 40
TOKEN = "mandeye_token"
PIECE = 256 * 1024
WEB = pathlib.Path(__file__).parent.parent / "web"  # made by app/build-web.sh


def error(status, code, message):
    return web.json_response({"error": code, "message": message}, status=status)


@web.middleware
async def check_token(request, handler):
    if getattr(request.match_info.handler, "public", False):
        return await handler(request)
    given = request.headers.get("X-Mandeye-Token", "")
    if not hmac.compare_digest(given.encode(), request.app[TOKEN].encode()):
        return error(401, "unauthorized", "Token missing or wrong.")
    try:
        return await handler(request)
    except TimeoutError:
        return error(503, "disk_silent", "The USB stick does not answer.")


async def _body(request):
    if not request.can_read_body:
        return {}
    try:
        data = await request.json()
    except ValueError:
        raise web.HTTPBadRequest(text='{"error": "bad_json", "message": "The request is not valid JSON."}',
                                 content_type="application/json") from None
    # Half a character, such as a cut emoji, is possible in JSON but not in a file.
    return {k: v.encode(errors="replace").decode() if isinstance(v, str) else v for k, v in data.items()} if isinstance(data, dict) else {}


def _text(value, limit):
    return value[:limit] if isinstance(value, str) else None


def _details(body):
    """@return what the body says about the survey, or None if something in it is not acceptable"""
    out = {}
    for field, limit in LENGTHS.items():
        value = body.get(field, "")
        if value is not None and (not isinstance(value, str) or len(value) > limit):
            return None
        if field in body:
            out[field] = (value or "").strip() or None
    return out


def _number(value, low, high):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and low <= value <= high


def _mark(body):
    kind, text, at, place = (body.get(k) for k in ("kind", "text", "at_s", "place"))
    if not isinstance(kind, str) or not 0 < len(kind.strip()) <= MAX_KIND or text is not None and (not isinstance(text, str) or len(text) > MAX_TEXT):
        return None
    if at is not None and not _number(at, 0, 1e7):
        return None
    if place is not None and not (isinstance(place, list) and len(place) == 3 and all(_number(v, -1e5, 1e5) for v in place)):
        return None
    return {"kind": kind.strip(), "text": (text or "").strip() or None, "at_s": at, "place": place, "phone_time": _text(body.get("phone_time"), MAX_TIME)}


def _add_page(app, folder):
    """The files of the web page, each with its own route: nothing else in the file system can be asked for."""

    def add(address, path):
        lasting = "_expo" in path.parts or "assets" in path.parts  # these have a checksum in their names

        async def send(request):
            # The page needs nothing from elsewhere, and the browser is told to refuse it. The live view is one port higher.
            host = re.fullmatch(r"([A-Za-z0-9.-]+)(?::(\d{1,5}))?", request.host)
            live = f" http://{host[1]}:{int(host[2] or 80) + 1}" if host else ""
            return web.FileResponse(path, headers={
                "Cache-Control": "max-age=31536000, immutable" if lasting else "no-cache",
                "Content-Security-Policy": f"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'{live}; "
                                           "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
                "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"})

        send.public = True  # there is nothing secret in it; whatever it asks for needs the token
        app.router.add_get(address, send)

    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.suffix != ".gz":  # aiohttp finds the compressed ones itself
            address = "/" + path.relative_to(folder).as_posix()
            add("/" if address == "/index.html" else address, path)


def build(service, token, page=WEB):
    app = web.Application(middlewares=[check_token], client_max_size=16 * 1024)
    app[TOKEN] = token
    streams = set()

    async def info(_):
        return web.json_response(service.info())

    async def status(_):
        return web.json_response(service.status())

    def command(name):
        async def handler(request):
            body = await _body(request)
            details = _details({k: _text(body.get(k), limit) for k, limit in LENGTHS.items()})  # never refuse a start because of a text
            # shield: a phone that disappears must not leave a half-finished command
            result = await asyncio.shield(service.command(name, details, _text(body.get("phone_time"), MAX_TIME)))
            return web.json_response(result)
        return handler

    async def events(request):
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store"})
        await response.prepare(request)
        queue = asyncio.Queue(maxsize=20)
        queue.put_nowait(("status", service.status()))
        service.listeners.add(queue)
        service.telemetry.phone = request.remote
        streams.add(asyncio.current_task())
        try:
            while True:
                kind, data = await queue.get()
                await asyncio.wait_for(response.write(f"event: {kind}\ndata: {json.dumps(data)}\n\n".encode()), 10)
        except (ConnectionError, asyncio.TimeoutError):
            pass
        finally:
            service.listeners.discard(queue)
            if not service.listeners:
                service.telemetry.phone = None
            streams.discard(asyncio.current_task())
        return response

    async def surveys(_):
        return web.json_response(await service.surveys())

    def changed(survey):
        if survey is None:
            return error(404, "not_found", "There is no such survey.")
        if not service.tracker.store.saved:
            return error(503, "not_saved", "This could not be saved, because the disk cannot be written.")
        return web.json_response(survey)

    async def describe(request):
        body = await _body(request)
        details = _details(body)
        if not details:
            return error(400, "bad_details", "Expected: " + ", ".join(f"{k} (at most {n} characters)" for k, n in LENGTHS.items()))
        expected = [body["expected_name"]] if "expected_name" in body else []
        if not all(name is None or isinstance(name, str) for name in expected):
            return error(400, "bad_details", "The expected name is not a text.")
        survey = await service.describe(request.match_info["id"], details, *[(name or "").strip() or None for name in expected])
        if survey == "renamed":
            return error(409, "renamed", "Somebody else has changed the name of this survey.")
        return changed(survey)

    async def mark(request):
        values = _mark(await _body(request))
        if values is None:
            return error(400, "bad_mark", "The mark is not complete or too long.")
        survey = await service.mark(request.match_info["id"], request.match_info["mark"], values)
        if survey == "full":
            return error(400, "too_many", "This survey has no room for more marks.")
        return changed(survey)

    async def files(request):
        found = await service.files(request.match_info["id"])
        if found is None:
            return error(404, "not_found", "There is no such survey.")
        return web.json_response({"bytes": sum(found.values()), "files": [{"path": p, "bytes": n} for p, n in found.items()]})

    def on_stick(found, what):
        if found == "no_stick":
            return error(503, "no_stick", "The USB stick is missing.")
        return error(404, "not_found", f"There is no such {what}.") if found is None else web.json_response(found)

    async def stick_folder(request):
        begin = request.query.get("from", "0")
        if not re.fullmatch(r"\d{1,7}", begin, re.ASCII):
            return error(400, "bad_from", "from must be a number.")
        return on_stick(await service.stick_folder(request.query.get("path", ""), int(begin)), "folder")

    async def stick_file(request):
        refused = service.copy_refused()
        if refused:
            return error(409, refused[0], "Files can be opened only while nothing is being recorded." if refused[0] == "recording" else refused[1])
        return on_stick(await service.stick_file(request.query.get("path", "")), "file")

    async def file(request):
        refused = service.copy_refused()
        if refused:
            return error(409, *refused)
        limits = service.config.copies
        if service.copies >= limits.at_once:
            return error(503, "busy", "Other files are being copied.")
        service.copies += 1
        source = response = None
        try:
            source = await service.open_file(request.match_info["id"], request.match_info["path"])
            if source is None:
                return error(404, "not_found", "There is no such file any more.")
            size = os.fstat(source.fileno()).st_size
            begin = re.fullmatch(r"bytes=(\d{1,15})-", request.headers.get("Range", ""))
            begin = int(begin[1]) if begin else 0
            if begin > size:
                return error(416, "bad_range", "The file is shorter.")
            response = web.StreamResponse(status=206 if begin else 200, headers={"Content-Type": "application/octet-stream", "Cache-Control": "no-store"})
            response.content_length = size - begin
            if begin:
                response.headers["Content-Range"] = f"bytes {begin}-{size - 1}/{size}"
            await response.prepare(request)
            started, at = time.monotonic(), begin
            while at < size:
                piece = await asyncio.wait_for(asyncio.to_thread(os.pread, source.fileno(), min(PIECE, size - at), at), 20)
                if not piece or service.copy_refused():  # the recording comes first; the phone goes on later from here
                    request.transport.abort()
                    break
                await asyncio.wait_for(response.write(piece), 20)
                at += len(piece)
                if limits.most_mb_per_s > 0:
                    await asyncio.sleep(max(0, (at - begin) / 1e6 / limits.most_mb_per_s - (time.monotonic() - started)))
            return response
        except (ConnectionError, asyncio.TimeoutError):
            if response is None:
                return error(503, "disk_silent", "The USB stick does not answer.")
            if request.transport:
                request.transport.abort()
            return response
        finally:
            service.copies -= 1
            if source:
                source.close()

    async def media(request):
        """One picture or voice note, as it is. Only a complete one counts, and a recording that starts comes first."""
        survey_id, mark_id, name = (request.match_info[k] for k in ("id", "mark", "name"))
        refused = service.media_refused()
        if refused:
            return error(409, *refused)
        size = request.content_length
        if not size or size > service.config.notes.max_media_mb * 1e6:
            return error(400, "bad_size", f"A picture or voice note may have at most {service.config.notes.max_media_mb:g} MB.")
        path = await service.media_place(survey_id, mark_id, name, size)
        if path is None:
            return error(404, "no_mark", "There is no such mark.")
        if path == "full":
            return error(400, "too_many", "This mark has no room for more pictures or voice notes.")
        if path == "no_room":
            return error(503, "no_room", "The USB stick is too full for pictures and voice notes.")
        if path in service.receiving or len(service.receiving) >= service.config.copies.at_once:
            return error(503, "busy", "Other files are just arriving.")
        service.receiving.add(path)
        file = None
        disk = lambda function, *args: asyncio.wait_for(asyncio.to_thread(function, *args), 20)  # noqa: E731
        try:
            piece = await asyncio.wait_for(request.content.readexactly(min(12, size)), 20)
            if not looks_right(name, piece):
                return error(400, "bad_media", "This is not a JPEG picture or an MPEG-4 voice note.")
            file, got = await disk(Incoming, service.config.recordings, path), 0
            while piece:
                await disk(file.write, piece)
                got += len(piece)
                refused = service.media_refused()
                if refused:
                    return error(409, *refused)
                piece = await asyncio.wait_for(request.content.read(PIECE), 20) if got < size else b""
            if got != size:
                return error(503, "cut_off", "It did not arrive completely.")
            await disk(file.finish)
            return changed(await service.attach(survey_id, mark_id, path, size))
        except (asyncio.IncompleteReadError, ClientPayloadError):
            return error(503, "cut_off", "It did not arrive completely.")
        except (OSError, asyncio.TimeoutError):
            return error(503, "not_saved", "This could not be saved, because the disk cannot be written.")
        finally:
            service.receiving.discard(path)
            if file:
                asyncio.get_running_loop().run_in_executor(None, file.drop)  # nobody waits for a stick that hangs

    async def no_media(request):
        return changed(await service.detach(*(request.match_info[k] for k in ("id", "mark", "name"))))

    async def wake(_):
        return web.json_response(await asyncio.shield(service.wake()))

    async def switches(request):
        """Which of these may run on this scanner, for every phone"""
        if request.method == "PUT":
            wanted = {k: v for k, v in (await _body(request)).items() if k in service.switches.allowed}
            if not wanted or not all(isinstance(v, bool) for v in wanted.values()):
                return error(400, "bad_switch", "Expected: true or false for " + " or ".join(service.switches.allowed))
            for name, on in wanted.items():
                try:
                    refused = service.switch(name, on)
                except OSError:
                    return error(503, "not_saved", "It counts now, but could not be stored: after the next start of the scanner it is as before.")
                if refused:
                    return error(409, *refused)
        return web.json_response(service.switches.all())

    async def map_method(request):
        """How the scanner calculates the way and the map, for every phone"""
        if request.method == "PUT":
            method = (await _body(request)).get("method")
            if method not in service.methods.there():
                return error(400, "bad_method", "method must be " + " or ".join(service.methods.there()) + ".")
            try:
                if not service.methods.can_choose():
                    raise OSError
                service.methods.set(method)
            except OSError:
                return error(503, "not_saved", "The scanner could not store it, so nothing has changed.")
        return web.json_response(service.methods.state())

    async def buzzer(request):
        """How the recorder beeps, for every phone"""
        wanted = None
        if request.method == "PUT":
            wanted = beeps.wanted(await _body(request))
            if not wanted:
                return error(400, "bad_buzzer", "Expected: enabled (true or false), volume (1 to 100) or interval_s (0 to 3600).")
        settings, refused = await asyncio.shield(service.buzzer(wanted))
        return error(*refused) if refused else web.json_response(settings)

    async def telemetry(request):
        if request.method == "PUT":
            mode = (await _body(request)).get("mode")
            if mode not in MODES:
                return error(400, "bad_mode", "mode must be off, next or always.")
            try:
                refused = service.telemetry.set(mode)
            except OSError:
                return error(503, "not_saved", "It counts now, but could not be stored: after the next start of the scanner it is as before.")
            if refused:
                return error(409, *refused)
        return web.json_response(await service.telemetry_state())

    async def check(request):
        try:
            return web.json_response(await service.check(request.match_info["id"], request.query.get("again") == "true"))
        except Refused as e:
            return error(e.status, e.code, e.message)

    def switched_off(name):
        state = service.switches.state(name)
        if state == "on":
            return None
        return error(409, "not_allowed" if state == "never" else "switched_off", "This is forbidden in the settings of the scanner itself." if state == "never" else "This is switched off on the scanner.")

    async def statistics(request):
        off = switched_off("statistics")
        if off is not None:  # an answer without text counts as false
            return off
        try:
            found = await service.statistics(request.remote)
            off = switched_off("statistics")  # perhaps meanwhile
            return web.json_response(found) if off is None else off
        except (TimeoutError, asyncio.TimeoutError):
            return error(503, "busy", "The scanner's computer does not answer in time.")

    def log(read):
        async def handler(request):
            off = switched_off("logs")
            if off is not None:
                return off
            start = request.query.get("start", "0")
            if not re.fullmatch(r"0|-[1-9][0-9]{0,2}", start):
                return error(400, "bad_start", "start must be 0 for this start of the scanner, -1 for the one before, and so on.")
            gone = lambda: request.transport is None or request.transport.is_closing()  # noqa: E731
            try:
                return web.json_response(await read(request, int(start), gone))
            except Refused as e:
                return error(e.status, e.code, e.message)
            except Left:
                return error(503, "left", "Nobody waits for this any more.")
        return handler

    async def log_starts(_, __, gone):
        return await service.log_starts(gone)

    async def log_part(request, start, gone):
        part, level = request.query.get("part", ""), request.query.get("level", "all")
        if part not in PARTS or level not in ("all", "warnings"):
            raise Refused(400, "bad_part", f"part must be one of {', '.join(PARTS)}, and level all or warnings.")
        return await service.logs(part, start, level == "warnings", gone)

    async def log_lidar(_, start, gone):
        return await service.lidar_events(start, gone)

    async def power_off(request):
        body = await _body(request)
        return web.json_response(await asyncio.shield(service.power_off(body.get("anyway") is True)))

    async def unmark(request):
        return changed(await service.unmark(request.match_info["id"], request.match_info["mark"]))

    app.router.add_get("/v1/info", info)
    app.router.add_get("/v1/status", status)
    for name in ("start", "stop", "still"):
        app.router.add_post(f"/v1/recording/{name}", command(name))
    app.router.add_post("/v1/power/off", power_off)
    app.router.add_post("/v1/lidar/wake", wake)
    app.router.add_get("/v1/events", events)
    app.router.add_get("/v1/switches", switches)
    app.router.add_put("/v1/switches", switches)
    app.router.add_get("/v1/telemetry", telemetry)
    app.router.add_put("/v1/telemetry", telemetry)
    app.router.add_get("/v1/map-method", map_method)
    app.router.add_put("/v1/map-method", map_method)
    app.router.add_get("/v1/buzzer", buzzer)
    app.router.add_put("/v1/buzzer", buzzer)
    app.router.add_get("/v1/statistics", statistics)
    app.router.add_get("/v1/logs", log(log_part))
    app.router.add_get("/v1/logs/starts", log(log_starts))
    app.router.add_get("/v1/logs/lidar", log(log_lidar))
    app.router.add_get("/v1/stick/folder", stick_folder)
    app.router.add_get("/v1/stick/file", stick_file)
    app.router.add_get("/v1/surveys", surveys)
    app.router.add_put("/v1/surveys/{id}", describe)
    app.router.add_get("/v1/surveys/{id}/check", check)
    app.router.add_get("/v1/surveys/{id}/files", files)
    app.router.add_get("/v1/surveys/{id}/files/{path:[^/]+(?:/[^/]+){1,3}}", file)
    app.router.add_put("/v1/surveys/{id}/marks/{mark:[A-Za-z0-9-]{1,40}}", mark)
    app.router.add_delete("/v1/surveys/{id}/marks/{mark:[A-Za-z0-9-]{1,40}}", unmark)
    one = "/v1/surveys/{id}/marks/{mark:[A-Za-z0-9-]{1,40}}/media/{name:" + NAME.pattern + "}"
    app.router.add_put(one, media)
    app.router.add_delete(one, no_media)
    _add_page(app, page)

    async def close_streams(_):
        for task in streams:
            task.cancel()

    app.on_shutdown.append(close_streams)
    return app


def listen(address, port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.IPPROTO_IP, IP_FREEBIND, 1)
    s.bind((address, port))
    return s
