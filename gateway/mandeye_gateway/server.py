"""HTTP interface, as described in api/openapi.yaml, and the web version of the app."""
import asyncio
import hmac
import json
import pathlib
import re
import socket

from aiohttp import web

IP_FREEBIND = 15  # allows listening before the access point has its address
MAX_NAME = 100
TOKEN = "mandeye_token"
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
    return await handler(request)


async def _body(request):
    if not request.can_read_body:
        return {}
    try:
        data = await request.json()
    except ValueError:
        raise web.HTTPBadRequest(text='{"error": "bad_json", "message": "The request is not valid JSON."}',
                                 content_type="application/json") from None
    return data if isinstance(data, dict) else {}


def _text(value, limit):
    return value[:limit] if isinstance(value, str) else None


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
            # shield: a phone that disappears must not leave a half-finished command
            result = await asyncio.shield(service.command(name, _text(body.get("name"), MAX_NAME), _text(body.get("phone_time"), 40)))
            return web.json_response(result)
        return handler

    async def events(request):
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store"})
        await response.prepare(request)
        queue = asyncio.Queue(maxsize=20)
        queue.put_nowait(("status", service.status()))
        service.listeners.add(queue)
        streams.add(asyncio.current_task())
        try:
            while True:
                kind, data = await queue.get()
                await asyncio.wait_for(response.write(f"event: {kind}\ndata: {json.dumps(data)}\n\n".encode()), 10)
        except (ConnectionError, asyncio.TimeoutError):
            pass
        finally:
            service.listeners.discard(queue)
            streams.discard(asyncio.current_task())
        return response

    async def surveys(_):
        return web.json_response(await service.surveys())

    async def rename(request):
        name = (await _body(request)).get("name")
        if not isinstance(name, str) or len(name) > MAX_NAME:
            return error(400, "bad_name", f"The name must be text of at most {MAX_NAME} characters.")
        survey = await service.rename(request.match_info["id"], name)
        if survey is None:
            return error(404, "not_found", "There is no such survey.")
        if not service.tracker.store.saved:
            return error(503, "not_saved", "The name could not be saved, because the disk cannot be written.")
        return web.json_response(survey)

    app.router.add_get("/v1/info", info)
    app.router.add_get("/v1/status", status)
    for name in ("start", "stop", "still"):
        app.router.add_post(f"/v1/recording/{name}", command(name))
    app.router.add_get("/v1/events", events)
    app.router.add_get("/v1/surveys", surveys)
    app.router.add_put("/v1/surveys/{id}", rename)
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
