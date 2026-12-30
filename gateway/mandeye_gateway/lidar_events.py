"""What happened to the lidar, as a list to read, made from the scanner's log. Only text in and data out, so it can be checked directly.

The texts are those of mandeye_controller 0.82 and of the kernel. Livox's library prints some of its own without ending the line, so
nothing may be expected at the beginning of one.
"""
import re

from .health import FAULT_TEXT, MESSAGES
from .journal import local

MOST = 1000
AGAIN_S = 30.0  # the same message within this time counts as one that goes on
RECORDER, PHONE = "mandeye_controller.service", "mandeye-gateway.service"
# quick look at the raw line: most have nothing to do with the lidar
INTERESTING = re.compile(rb'Link is |State trans|Adding lidar|program: |not flowing|not synced|goes to rest|Waking the lidar|did not wake up|wakey wakey|'
                         rb'internal info failed|Time sync mode|different network segments|ip conflic|Send to lidar failed|Main process exited|alert \w|cleared \w|"MESSAGE":\[')
CONTINUOUS = {"STARTING_SCAN", "SCANNING", "STOPPING", "STOPPING_STAGE_1", "STOPPING_STAGE_2"}
STILL = {"STARTING_STOP_SCAN", "STOP_SCAN_IN_PROGRESS", "STOP_SCAN_IN_INITIAL_PROGRESS", "STOPING_STOP_SCAN", "STOPPING_STOP_SCAN"}
# (pattern, kind, level, text); the same one again and again is shown once, with a number
SIMPLE = [(re.compile(p), kind, level, text) for p, kind, level, text in (
    (r"Lidar data is not flowing", "silence", "critical", "The lidar sent no data after the start"),
    (r"Lidar not synced even after", "clock", "critical", "The lidar's clock was not set after the start"),
    (r"No recording for (\d+) s, the lidar goes to rest", "rest", "info", "Goes to rest, {0} s without a recording"),
    (r"The lidar did not wake up in time", "rest", "warning", "Did not wake up in time, recording all the same"),
    (r"Waking the lidar", "rest", "info", "Is woken"),
    (r"wakey wakey", "rest", "info", "Is told to turn"),
    (r"internal info failed", "silence", "warning", "Does not answer"),
    (r"Send to lidar failed", "silence", "warning", "Cannot be reached over the network"),
    (r"Time sync mode is +0 ", "clock", "info", "Its clock is not set yet"),
    (r"different network segments", "found", "warning", "Its address does not fit the scanner's network"),
    (r"[Ii]p conflic", "found", "warning", "Two lidars have the same address"),
)]
STATE = re.compile(r"State trans\w* from (\w+) to (\w+)")
PROGRAM = re.compile(r"\bprogram: \S+ (\S+)")
ADDED = re.compile(r"Adding lidar (\w+)")
EXITED = re.compile(r"Main process exited, code=(\w+), status=(\w+)(?:/(\w+))?")
RAISED = re.compile(r"\balert (\w+): (.*)")
CLEARED = re.compile(r"\bcleared (\w+)")
DETAIL = re.compile(r" \[([^\[\]]*)\]$")


def _doing(state):
    return "Recording" if state in CONTINUOUS else "Still scan" if state in STILL else None


def _raised(m):
    """An alert of the phone service, with what the numbers of the lidar mean"""
    code, text = m.groups()
    more = DETAIL.search(text)
    words = [FAULT_TEXT[n] for word in re.findall(r"[0-9A-F]{4}\b", more[1]) if (n := int(word, 16)) in FAULT_TEXT] if more else []
    level = MESSAGES.get(code, ("warning", ""))[0]
    return ("fault" if code in ("lidar_dirty", "lidar_hot", "lidar_voltage", "lidar_fault") else "alert"), level, "Alert: " + text + "".join(f". {w}" for w in words)


class _Reader:
    def __init__(self, interface):
        self.link = re.compile(rf"\b{re.escape(interface)}\b.{{0,200}}\bLink is (Up|Down)\b(?:\W+(\d+ ?[GM]bps))?", re.I)
        self.found = set()
        self.started = 0

    def read(self, e):
        """@return [(kind, level, text, whether it may repeat)]"""
        text = e.text
        if not e.unit:
            m = self.link.search(text)
            up = m and m[1].lower() == "up"
            return [("link", "info" if up else "warning", f"Cable: signal{f', {m[2]}' if m[2] else ''}" if up else "Cable: no signal", False)] if m else []
        if e.unit == PHONE:
            if m := RAISED.search(text):
                return [(*_raised(m), False)]
            if m := CLEARED.search(text):
                known = MESSAGES.get(m[1])
                return [("alert", "info", f"Over: {known[1].format_map(_Any()) if known else m[1]}", False)]
            return []
        out = []
        if m := EXITED.search(text):
            if m[2] not in ("0", "TERM"):
                out.append(("restart", "critical", f"The recording program ended by itself ({m[3] or m[2]})", False))
        if m := PROGRAM.search(text):
            self.started += 1
            self.found.clear()
            again = self.started > 1
            out.append(("restart", "warning" if again else "info", f"The recording program {m[1]} started{' again' if again else ''}", False))
        if m := ADDED.search(text):
            out.append(("found", "info", f"Found{' again' if m[1] in self.found else ''}: {m[1]}", False))
            self.found.add(m[1])
        if m := STATE.search(text):
            before, now = _doing(m[1]), _doing(m[2])
            if before and before != now:
                out.append(("recording", "info", f"{before} ended", False))
            if m[2] in ("LIDAR_ERROR", "USB_IO_ERROR"):
                out.append(("silence" if m[2] == "LIDAR_ERROR" else "recording", "critical", "The recording program gave the lidar up" if m[2] == "LIDAR_ERROR" else "The recording program cannot write to the disk", False))
            if now and before != now:
                out.append(("recording", "info", f"{now} started", False))
        for pattern, kind, level, words in SIMPLE:
            if m := pattern.search(text):
                out.append((kind, level, words.format(*m.groups()), True))
        return out


class _Any(dict):
    """The limits in the texts of the alerts are not known here."""
    def __missing__(self, key):
        return _Number()


class _Number:
    def __format__(self, _):
        return "a few"


def events(entries, interface="eth0"):
    """@param entries oldest first  @return (events oldest first, whether these are all)"""
    reader, out, going = _Reader(interface), [], {}
    for e in entries:
        for kind, level, text, repeats in reader.read(e):
            last = going.get(text) if repeats else None
            if last and -1 <= e.at - last[1] <= AGAIN_S:  # not after the clock was set back
                last[0]["times"] += 1
                last[0]["until"], last[1] = local(e.at), e.at
                continue
            event = {"at": local(e.at), "until": None, "times": 1, "kind": kind, "level": level, "text": text}
            if repeats:
                going[text] = [event, e.at]
            out.append(event)
    return out[-MOST:], len(out) <= MOST
