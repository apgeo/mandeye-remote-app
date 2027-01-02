"""The beeps of the recorder: chosen in the app, kept in the recorder's own settings file on the USB stick."""
import json
import os

from .media import Incoming, inside

FILE = "mandeye_config.json"
LIMITS = {"volume": (1, 100), "interval_s": (0, 3600)}
MOST_BYTES = 1_000_000


class Unreadable(Exception):
    """Somebody wrote the file by hand and it has a mistake. It must not be replaced: there may be other settings in it."""


def wanted(body):
    """@return what the request asks for, or None if something in it is not acceptable"""
    out = {k: v for k, v in body.items() if k == "enabled" or k in LIMITS}
    for name, value in out.items():
        if name == "enabled":
            if not isinstance(value, bool):
                return None
        elif not isinstance(value, int) or isinstance(value, bool) or not LIMITS[name][0] <= value <= LIMITS[name][1]:
            return None
    return out or None


def write(root, values):
    """Changes only these values, everything else in the file stays. OSError, Unreadable: nothing has changed"""
    if not inside(root, FILE):
        raise OSError(f"{FILE} leads elsewhere")
    settings = {}
    path = os.path.join(root, FILE)
    if os.path.exists(path):
        with open(path, "rb") as f:
            data = f.read(MOST_BYTES + 1)
        try:
            settings = json.loads(data)
        except ValueError:
            raise Unreadable from None
        if not isinstance(settings, dict) or len(data) > MOST_BYTES:
            raise Unreadable
    before = settings.get("buzzer")
    settings["buzzer"] = {**(before if isinstance(before, dict) else {}), **values}
    file = Incoming(root, FILE)
    try:
        file.write((json.dumps(settings, indent=2, ensure_ascii=False) + "\n").encode())
        file.finish()
    finally:
        file.drop()
    return True
