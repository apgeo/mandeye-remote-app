"""What setup.sh and `mandeye-remote back` ask the recorder and the service.
usage: updater.py fits | state [SECONDS] | stop | answers VERSION | recorder HASH"""
import asyncio
import importlib
import json
import os
import pkgutil
import socket
import sys
import time
import types
import urllib.request

SETTINGS = "/etc/mandeye-gateway.toml"
DEFAULTS = types.SimpleNamespace(controller_url="http://127.0.0.1:8003", controller_zmq="tcp://127.0.0.1:5556", status_polling="auto")


def settings():
    from mandeye_gateway.config import load
    return load(SETTINGS) if os.path.exists(SETTINGS) else DEFAULTS


def fits():
    """Does this version run with the Python and the settings of this scanner?"""
    import mandeye_gateway
    for module in pkgutil.iter_modules(mandeye_gateway.__path__):
        if module.name != "__main__":
            importlib.import_module("mandeye_gateway." + module.name)
    settings()


async def ask_recorder(stop, seconds):
    """Prints the state as the app names it. With stop: ends a recording first and waits until it is saved.
    Controller knows how each version may be asked: a request for its status can crash the original while it records."""
    from mandeye_gateway.controller import Controller
    from mandeye_gateway.states import is_busy
    controller = Controller(settings())
    await controller.open()
    try:
        end, asked, saving = time.monotonic() + seconds, 0.0, False
        while True:
            state = (await controller.read()).state
            saving = saving or state == "saving"
            if state == "recording" and saving:
                break  # saved, and the original with a start by itself has already begun the next one
            if state != "offline" and not (stop and is_busy(state)) or time.monotonic() > end:
                break
            if stop and state == "recording" and time.monotonic() - asked > 5:
                asked = time.monotonic()
                await controller.command("stop")
            await asyncio.sleep(0.3)
        print("saved" if stop and (saving and state == "recording" or not is_busy(state) and state != "offline") else state)
    finally:
        await controller.close()


def answers(version):
    """0: the service answers with this version. 3: its address is not there, because the WiFi adapter is missing or its network not up yet"""
    config = settings()
    try:
        with socket.socket() as s:
            s.bind((config.listen_address, 0))
    except OSError:
        return 3
    request = urllib.request.Request(f"http://{config.listen_address}:{config.listen_port}/v1/info", headers={"X-Mandeye-Token": config.token})
    end = time.monotonic() + 60
    while time.monotonic() < end:
        try:
            if json.load(urllib.request.urlopen(request, timeout=10))["gateway_version"] == version:
                return 0
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(1)
    return 1


def recorder(build):
    end = time.monotonic() + 150  # its service waits 35 s before it begins
    while time.monotonic() < end:
        try:
            if json.load(urllib.request.urlopen(settings().controller_url + "/json/capabilities", timeout=3))["hash"] == build:
                return 0
        except (OSError, ValueError, KeyError, TypeError):
            pass
        time.sleep(1)
    return 1


if __name__ == "__main__":
    what, *more = sys.argv[1:]
    if what == "fits":
        fits()
    elif what in ("state", "stop"):
        asyncio.run(ask_recorder(what == "stop", float(more[0]) if more else 180 if what == "stop" else 6))
    else:
        sys.exit({"answers": answers, "recorder": recorder}[what](*more))
