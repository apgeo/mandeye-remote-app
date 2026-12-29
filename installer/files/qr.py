"""Prints the link for a browser and the QR code for the app, with qrencode when it is there, and always the text."""
import pathlib
import subprocess
import sys
from urllib.parse import quote

state = pathlib.Path(sys.argv[1])


def read(name):
    path = state / name
    return path.read_text().strip() if path.exists() else ""


def wifi():
    """Name and password: ours, or those of the access point that was there before and is kept."""
    kept = read("kept")
    if not kept:
        return read("ssid"), read("password")
    lines = [line.split("=", 1) for line in pathlib.Path(kept).read_text().splitlines() if "=" in line and line[0] != "#"]
    settings = dict(lines)
    return settings.get("ssid", "").strip(), settings.get("wpa_passphrase", "").strip()


print("Without the app:", f"join the WiFi {wifi()[0]} (password {wifi()[1]}) and" if (state / "wifi").exists() else "", "open this link in a browser:")
print(f"http://{read('address')}:8080/#token={quote(read('token'), safe='')}\n\nFor the app:", flush=True)
text = f"mandeye://connect?url=http://{read('address')}:8080&token={quote(read('token'), safe='')}"
if (state / "wifi").exists():
    ssid, password = (quote(value, safe="") for value in wifi())
    text += f"&ssid={ssid}&password={password}&name={ssid}"
try:
    subprocess.run(["qrencode", "-t", "ANSIUTF8", text], check=True)
except (OSError, subprocess.CalledProcessError):
    pass
print(text)
