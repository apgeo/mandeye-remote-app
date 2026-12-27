"""Prints the QR code for the app, with qrencode when it is there, and always the text."""
import pathlib
import subprocess
import sys
from urllib.parse import quote

state = pathlib.Path(sys.argv[1])


def read(name):
    path = state / name
    return path.read_text().strip() if path.exists() else ""


text = f"mandeye://connect?url=http://{read('address')}:8080&token={quote(read('token'), safe='')}"
if (state / "wifi").exists():
    text += f"&ssid={quote(read('ssid'), safe='')}&password={quote(read('password'), safe='')}&name={quote(read('ssid'), safe='')}"
try:
    subprocess.run(["qrencode", "-t", "ANSIUTF8", text], check=True)
except (OSError, subprocess.CalledProcessError):
    pass
print(text)
