"""What the gateway reads from the Raspberry Pi itself. Blocking: call it in a worker thread."""
import ctypes
import os
import subprocess
import time

_libc = ctypes.CDLL(None, use_errno=True)


def temperature(path):
    try:
        with open(path) as f:
            return round(int(f.read()) / 1000, 1)
    except (OSError, ValueError):
        return None


def link(path):
    """Whether a network port has a signal from the other end; None when unknown, also while the port is switched off"""
    try:
        with open(path) as f:
            return f.read().strip() == "1"
    except OSError:
        return None


def power(path):
    """@return (under_voltage, throttled, under_voltage at some time since the computer was switched on), None when unknown"""
    try:
        if path:
            with open(path) as f:
                text = f.read()
        else:
            text = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=2, check=True).stdout
        bits = int(text.strip().split("=")[-1], 16)
        return bool(bits & 0x1), bool(bits & 0xC), bool(bits & 0x10000)
    except (OSError, ValueError, subprocess.SubprocessError):
        return (False, False, False) if path else (None, None, None)


def disk(path, must_be_mounted):
    """@return (writable, free bytes, total bytes)"""
    try:
        if must_be_mounted and not os.path.ismount(os.path.realpath(path)):
            return False, None, None
        info = os.statvfs(path)
        writable = os.access(path, os.W_OK) and not info.f_flag & os.ST_RDONLY
        return writable, info.f_bavail * info.f_frsize, info.f_blocks * info.f_frsize
    except OSError:
        return False, None, None


def flush(path):
    """Writes everything of this disk to the stick. @return True on success"""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return False
    try:
        return _libc.syncfs(fd) == 0
    finally:
        os.close(fd)


def power_off(path, wait_s=5.0):
    """Asks the service mandeye-poweroff to switch the computer off, because this one has no right to. @return False if it did not react"""
    try:
        with open(path, "w"):
            pass
        end = time.monotonic() + wait_s
        while os.path.exists(path):
            if time.monotonic() > end:
                os.unlink(path)  # nobody may find it later
                return False
            time.sleep(0.05)
        return True
    except OSError:
        return False
