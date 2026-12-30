"""Reads the scanner's system log for the app: only when somebody asks, only these parts, and without secrets and places.

journalctl runs without a shell, with low priority, once at a time and never for long. The newest entries come first, so that
those are what is left when there is too much, or when it takes too long.
"""
import asyncio
import json
import os
import re
import shutil
import time
from dataclasses import dataclass
from datetime import datetime, timezone

QUIET = ("nice", "-n", "19", "ionice", "-c", "3")  # the recording always comes first
LIMIT_S = 15.0  # the app waits 20 s for an answer
MOST_STARTS = 50
PIECE = 64 * 1024
MOST_SAID = 1024 * 1024  # of complaints; the first of them tells what is wrong
FIELDS = "MESSAGE,PRIORITY,SYSLOG_IDENTIFIER,_COMM,_SYSTEMD_UNIT,UNIT"

TIME_SERVICE = ("mandeye_ptp4l-gm-eth0.service", "mandeye_phc2sys-gm-eth0.service")
# What can be asked for. Nothing that comes from the phone is ever given to journalctl, except the number of the start.
PARTS = {
    "recorder": ("mandeye_controller.service",),
    "phone": ("mandeye-gateway.service",),
    "live": ("mandeye-live.service",),
    "wifi": ("mandeye-ap-net.service", "mandeye-ap.service", "mandeye-ap-dhcp.service", "mandeye-wifi-again.service", "mandeye-usb-stick.service",
             "hostapd.service", "dnsmasq.service"),
    "time": (*TIME_SERVICE, "mandeye_fake_pps.service", "mandeye_slave_pps.service", "systemd-timesyncd.service"),
    "kernel": (),
}

GONE = "(removed)"
# After "password" these begin a sentence about it. Anything else may be the password itself.
ORDINARY = ("authentication|auth|login|logins|prompt|protection|policy|hash|database|file|files|agent|manager|check|checking|request|requests|requested|required|needed|"
            "is|was|set|to|has|had|have|must|should|may|can|cannot|will|does|did|not|no|for|from|of|in|on|at|by|with|and|or|too|"
            "changed|change|updated|accepted|rejected|refused|expired|disabled|enabled|missing|wrong|incorrect|invalid|bad|mismatch|failed|failure|unchanged|unknown|empty")
# (what, by what), one line at a time. Rather too much than too little. The time must grow with the length only: no two repeats beside each other
# that fit the same characters, and numbers begin where their digits begin.
HIDDEN = [
    (re.compile(r"mandeye://\S*", re.I), "mandeye://" + GONE),
    (re.compile(r"(://)[^/\s@]+@"), r"\1" + GONE + "@"),
    (re.compile(r"\bWIFI:[A-Z]:.*", re.I), "WIFI:" + GONE),  # what the QR code of a WiFi says
    # a password may have spaces, so without quotes everything after it goes
    (re.compile(r"""((?:passphrase|password|passwd|psk|token|secret|api_?key|credentials?|authorization)(?:\\*["'])?\s*[:=]\s*)(?:"(?:[^"\\]|\\.)*"|'[^']*'|\S.*)""", re.I), r"\1" + GONE),
    (re.compile(r"""\b(pass(?:word|phrase)\s+(?:is\s+)?)(["']).*\2""", re.I), r"\1" + GONE),
    (re.compile(rf"""((?<![\w-])(?:passphrase|password|passwd|psk) +(?:(?:is|was|set|changed|to) +)*)(?!\(removed\)|(?:{ORDINARY})[.,;:!?)]*(?:\s|$))\S.*""", re.I), r"\1" + GONE),
    # places, as the receivers for GNSS send them. The recorder shows a line that was damaged on its way, so any piece of one may come
    (re.compile(r"(Invalid line:|RMC:).*"), r"\1 " + GONE),
    (re.compile(r"[$!](?:[A-Z]{2}[A-Z]{3}|P[A-Z]{3,})\b.*"), "$ " + GONE),
    (re.compile(r"\b[A-Z]{0,2}(?:GGA|RMC|GLL|GNS),.*"), GONE),
    (re.compile(r"(?:(?<!\d)\d*\.\d+\s*,\s*[NSEW]\b|\b[NS]\s*,\s*\d+\.\d+).*"), GONE),
    (re.compile(r"""(\b(?:lat|latitude|lon|lng|long|longitude|altitude)\b(?:\\*["'])?\s*(?:[:=]\s*)?(?:\\*["'])?)[-+]?\d.*""", re.I), r"\1" + GONE),
    (re.compile(r"[-+]?\d{1,3}\.\d{4,}°?(?:\s*[,;/]\s*|\s+)[-+]?\d{1,3}\.\d{4,}.*"), GONE),
]
CONTROL = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|[\x00-\x09\x0b-\x1f\x7f-\x9f]")
# Most programs here write errors and everything else in the same way, so the words must tell.
BAD = re.compile(r"\b(warn(ing)?|err(ors?)?|fail(s|ed|ure)?|faile?ld|critical|fatal|exception|traceback|cannot|can't|could not|did not|unable|denied|invalid|"
                 r"time(d )?out|lost|crash(ed)?|core.dump(ed)?|segfault|abrt|not (flowing|synced)|lidar_error|usb_io_error)\b", re.I)


class Refused(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


class Left(Exception):
    """The phone does not wait for the answer any more."""


@dataclass
class Entry:
    at: float
    who: str
    unit: str
    priority: int
    text: str

    @property
    def bad(self):
        return self.priority <= 4 or bool(self.unit and not self.text.startswith("INFO ") and BAD.search(self.text))


def clean(text, secrets=()):
    """The text without control characters, access codes, passwords and places"""
    text = CONTROL.sub("", text)
    for secret in secrets:
        if secret:
            text = text.replace(secret, GONE)
    for what, by in HIDDEN:
        text = what.sub(by, text)
    return text


def _one(value):
    """A field that came several times is a list, and one that is not plain text a list of its bytes."""
    if isinstance(value, list):
        if value and all(isinstance(b, int) for b in value):
            return bytes(b & 255 for b in value).decode(errors="replace")
        return _one(value[0]) if value else ""
    return value if isinstance(value, str) else ""


def entry(line, secrets=()):
    """@return what one line of journalctl's JSON says, or None"""
    try:
        data = json.loads(line)
        at = int(data["__REALTIME_TIMESTAMP"]) / 1e6
        priority = int(_one(data.get("PRIORITY")) or 6)
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    text = "(a very long entry)" if data.get("MESSAGE", "") is None else _one(data.get("MESSAGE"))
    return Entry(at, clean(_one(data.get("SYSLOG_IDENTIFIER")) or _one(data.get("_COMM")) or "?"), _one(data.get("UNIT")) or _one(data.get("_SYSTEMD_UNIT")),
                 priority, clean(text, secrets))


def local(at):
    """By the scanner's clock and time zone, as everything here"""
    return datetime.fromtimestamp(at, timezone.utc).astimezone().isoformat(timespec="seconds")


def matches(units, kernel=False):
    """Their own lines, and what systemd says about them"""
    found = [m for unit in units for m in ([f"_SYSTEMD_UNIT={unit}"], ["_PID=1", f"UNIT={unit}"])] + ([["_TRANSPORT=kernel"]] if kernel else [])
    return [word for i, m in enumerate(found) for word in ((["+"] if i else []) + m)]


BOOT = re.compile(r"^\s*(-?\d+)\s+[0-9a-f]{32}\s.*?(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) UTC.*?(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) UTC")


class Journal:
    def __init__(self, config, secrets=()):
        self.config, self.secrets = config, secrets
        self.lock = asyncio.Lock()  # also for the statistics
        self.reading = False
        self._process = None
        self._starts = None  # they stay as they are while this computer runs, and looking for them takes seconds

    @staticmethod
    def there():
        return shutil.which("journalctl") is not None

    async def _lines(self, args, take, gone, limit_s):
        """Gives every line to take(), until that returns False. @return whether that was all"""
        if self.reading or self._process and self._process.returncode is None:
            raise Refused(503, "busy", "The log is being read already. Try again in a moment.")
        self.reading = True
        try:
            async with self.lock:
                return await self._read(args, take, gone, limit_s)
        finally:
            self.reading = False

    @staticmethod
    async def _said(process):
        """@return the beginning of what it complains about, and whether it was ended because it did not stop complaining"""
        said, size = b"", 0
        while piece := await process.stderr.read(PIECE):
            said, size = said or piece, size + len(piece)
            if size > MOST_SAID and process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
            await asyncio.sleep(0)
        return said.decode(errors="replace"), size > MOST_SAID

    async def _read(self, args, take, gone, limit_s):
        try:
            process = self._process = await asyncio.create_subprocess_exec(
                *QUIET, "journalctl", "--no-pager", *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                env={"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C", "TZ": "UTC", "SYSTEMD_COLORS": "0"})
        except OSError:
            raise Refused(503, "no_log", "The scanner's log cannot be read.") from None
        trouble = asyncio.create_task(self._said(process))
        end, rest, seen, complete = time.monotonic() + limit_s, b"", False, False
        try:
            while not complete and time.monotonic() < end:
                if gone():
                    raise Left
                try:
                    piece = await asyncio.wait_for(process.stdout.read(PIECE), 0.3)
                except asyncio.TimeoutError:
                    continue
                complete = not piece
                *lines, rest = (rest + piece).split(b"\n")
                if complete and rest:
                    lines.append(rest)
                rest = rest[-PIECE:]  # a longer line is not one of ours
                seen = seen or bool(lines)
                if not all(take(line) for line in lines if line):
                    break
                await asyncio.sleep(0)  # a long log must not keep the state of the scanner waiting
            if complete:
                await asyncio.wait_for(process.wait(), 2)
        except asyncio.TimeoutError:
            pass
        finally:
            code = process.returncode
            if code is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
            try:
                while await asyncio.wait_for(process.stdout.read(PIECE), 2):  # what is left; otherwise the pipe stays open
                    pass
                said, endless = await asyncio.wait_for(trouble, 2)
                await asyncio.wait_for(process.wait(), 2)
            except asyncio.TimeoutError:  # it hangs in the disk; until it is gone no other one begins
                said, endless = "", False
        complete = complete and not endless
        self._understand(said, code, seen)
        if not seen and not complete:
            raise Refused(503, "log_silent", "The scanner's log did not come in time. Try again.")
        return complete

    @staticmethod
    def _understand(said, code, seen):
        if "insufficient permissions" in said or "not seeing messages from other users" in said:
            raise Refused(503, "no_access", "The phone service may not read the scanner's log. Install the scanner's software again.")
        if re.search(r"specified boot|boot ID|boot entry", said, re.I):
            raise Refused(404, "no_start", "The log of this start is not there any more.")
        if "No journal files were found" in said or code and not seen:
            raise Refused(503, "no_log", "The scanner's log cannot be read.")

    async def starts(self, gone=lambda: False, few=lambda: False):
        """
        The starts of the scanner in the log, newest first. They are looked for once, and never during a recording: unless they are known
        already, only this start is told then. @param few whether something is being recorded  @return (starts, whether only this one was looked at)
        """
        if self._starts is None and not few():
            try:
                self._starts = await self._find_starts(self._until(gone, few)) or None
            except Refused as e:
                if e.code != "recording":
                    raise
        if self._starts is None:
            if not few():
                return [], False
            return [{"start": 0, "first_at": local(time.time() - time.clock_gettime(time.CLOCK_BOOTTIME)), "last_at": local(time.time())}], True
        return [s if s["start"] else {**s, "last_at": local(time.time())} for s in self._starts], False

    async def _find_starts(self, gone):
        found = []

        def take(line):
            m = BOOT.match(line.decode(errors="replace"))
            if m:
                first, last = (local(datetime.strptime(t + "+0000", "%Y-%m-%d %H:%M:%S%z").timestamp()) for t in m.group(2, 3))
                found.append({"start": int(m[1]), "first_at": first, "last_at": last})
            return True

        await self._lines(["--list-boots"], take, gone, LIMIT_S)
        return sorted((s for s in found if s["start"] <= 0), key=lambda s: -s["start"])[:MOST_STARTS]

    @staticmethod
    def _until(gone, few):
        def ends():
            if few():
                raise Refused(409, "recording", "A recording has just begun. Ask again for the newest lines.")
            return gone()
        return ends

    async def _entries(self, start, match, take, gone, few):
        limited = bool(few())
        only = ["-n", str(self.config.lines_while_recording)] if limited else []
        return await self._lines([f"--boot={start}", "--reverse", "--output=json", f"--output-fields={FIELDS}", *only, *match], take, gone if limited else self._until(gone, few), LIMIT_S), limited

    async def part(self, name, start, warnings, gone=lambda: False, few=lambda: False):
        """@param few whether something is being recorded; then only the newest lines are read"""
        lines, size = [], 0

        def take(line):
            nonlocal size
            e = entry(line, self.secrets)
            if e and (e.bad or not warnings):
                text = f"{local(e.at)[:19].replace('T', ' ')} {e.who}: " + e.text.replace("\n", "\n    ")
                size += len(text.encode()) + 1
                if size > self.config.most_kb * 1000:
                    return False
                lines.append(text)
            return True

        complete, limited = await self._entries(start, matches(PARTS[name], name == "kernel"), take, gone, few)
        return {"part": name, "start": start, "lines": len(lines), "cut": not complete, "limited": limited, "text": "\n".join(reversed(lines))}

    async def about_lidar(self, start, interface, gone=lambda: False, few=lambda: False):
        from .lidar_events import INTERESTING, events
        found = []

        def take(line):
            if INTERESTING.search(line) and (e := entry(line, self.secrets)):
                found.append(e)
            return len(found) < 50_000

        complete, limited = await self._entries(start, matches(PARTS["recorder"] + PARTS["phone"], True), take, gone, few)
        listed, all_ = events(reversed(found), interface)
        return {"start": start, "cut": not (complete and all_), "limited": limited, "events": listed}
