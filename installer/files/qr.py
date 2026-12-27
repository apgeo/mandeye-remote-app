"""Prints the link for a browser and the QR code for the app, with qrencode when it is there, and always the text."""
import pathlib
import subprocess
import sys
from urllib.parse import quote

state = pathlib.Path(sys.argv[1])


def read(name):
    path = state / name
    return path.read_text().strip() if path.exists() else ""


print("Without the app:", f"join the WiFi {read('ssid')} (password {read('password')}) and" if (state / "wifi").exists() else "", "open this link in a browser:")
print(f"http://{read('address')}:8080/#token={quote(read('token'), safe='')}\n\nFor the app:", flush=True)
text = f"mandeye://connect?url=http://{read('address')}:8080&token={quote(read('token'), safe='')}"
if (state / "wifi").exists():
    text += f"&ssid={quote(read('ssid'), safe='')}&password={quote(read('password'), safe='')}&name={quote(read('ssid'), safe='')}"
try:
    subprocess.run(["qrencode", "-t", "ANSIUTF8", text], check=True)
except (OSError, subprocess.CalledProcessError):
    pass
print(text)
