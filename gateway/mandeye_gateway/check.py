"""Is a finished recording complete, and did the lidar send everything? For the app, and as a program on any computer:

    python -m mandeye_gateway.check FOLDER

It reads the names and sizes of the files, the first bytes of the point files, the small status files beside them, and the times of the motion
data; never the points. It changes nothing. What these files do not tell is "not known", and that is never the same as good.
"""
import argparse
import csv
import json
import os
import re
import stat
import statistics
import struct
import sys
from dataclasses import asdict, dataclass, field

from . import notes
from .health import DIRTY, ERROR, FAULT_TEXT, MESSAGES, WARNING, _of_no_concern
from .media import inside
from .sample import MODELS, _dict, _faults, _list, _number

FILE_S = 5.0  # one point file of a continuous recording
POINTS_IN_PACKET = 96  # Livox
# Packets with points per second. Only what was measured can say "too few" of a whole recording; the other is from the data sheet.
RATES = {"Mid-360L": 100_000 / POINTS_IN_PACKET, "Mid-360": 200_000 / POINTS_IN_PACKET}
MEASURED = ("Mid-360L",)
MOTION_RATE = 200.0  # readings per second; measured: 200.004 to 200.007
RATE_KNOWN = 0.001  # so close to the data sheet, another lidar sends what is normal
ENOUGH_S = 0.02  # a file with so few points less than normal has them all; seen: 0.0125, because it begins and ends in the middle of a packet
OTHER_MOTION = "MURATA_IMU"  # its own files, from a sensor beside the lidar
SLIP = 2 ** 32  # ns; now and then a Mid-360L gives a single reading that is so much off
MOST_FILES = 30_000  # 41 hours
MEMORY = 90_000_000  # more than at its begin; 24 hours need half of it
TELEMETRY_BYTES, LINE_BYTES = 50_000_000, 4_000
GAP_S = 0.02  # between two readings of motion data: more is a loss. Normal: 0.005, seen: up to 0.011
VERDICTS = {"good": "Good: complete, and the lidar sent everything.", "look": "Look at the points below before you leave.", "bad": "Bad: consider repeating it.",
            "unknown": "No fault found, but not everything could be checked."}
LEVELS = ("bad", "look", "note", "unknown")
# What the service noticed while it was recording. Everything else counts by its severity.
WATCHED = {"save_failed": "bad", "under_voltage": "look", "lidar_dirty": "look", "lidar_fault": "look", "hot": "note", "lidar_hot": "note", "throttled": "note", "storage_slow": "note",
           "controller_offline": "note", "points_thinned": None, "storage_low": None, "storage_very_low": None, "limited_status": None}
SAME = {"lidar_lost": "points_missing", "imu_lost": "motion_missing"}  # when the files show it, they show it better


@dataclass
class Limits:
    """In 14 recordings of a Mid-360L (6863 files, 9.5 hours) with recorder 0.82 nothing came near these. "guess": where exactly it begins to matter is not known."""
    missing_s: float = 0.1  # of points or motion data in one file; seen: below 0.013. Guess
    missing_bad_s: float = 1.0  # together, in such files. Guess
    missing_share: float = 0.001  # of the whole recording, however little it is in each file; seen: below 0.00005. Guess
    missing_bad_share: float = 0.01  # Guess
    jump_s: float = 0.05  # of the lidar's clock, or between it and that of the scanner; seen: 0.004. Guess
    wrong_times: int = 10  # single readings with a wrong time; seen: 1 in 4 of the 14 recordings. HDMapping sorts by time, so a few do no harm. Guess
    drift_ppm: float = 200.0  # between the clocks of lidar and scanner; seen: 36 to 46
    save_slow_s: float = 4.0  # as the service warns; seen: 2.5
    between_s: float = 15.0  # two files; seen: 7.0
    few_points_share: float = 0.05  # of the points the lidar can send. Guess
    known_share: float = 0.9  # of the files, to say something about the whole recording
    hot_c: float = 80.0  # as the service warns; seen: 43
    memory_mb: float = 300.0  # seen: 3538
    dirty_share: float = 0.4  # as the service warns


@dataclass(eq=False)
class File:
    folder: str
    number: int
    bytes: int = None  # None: missing
    points: int = None  # as the file itself says
    whole: bool = False
    motion_bytes: int = None
    status: dict = None  # None: missing or damaged
    path: str = ""
    unreadable: bool = False  # it is there, but the stick did not give it
    motion: dict = None  # see _motion
    # found by comparing with the file before
    seconds: float = None  # since the end of the one before, by the lidar's clock
    points_lost_s: float = None
    motion_lost_s: float = None
    jump_s: float = 0.0  # of the lidar's clock
    beside_jump: bool = False  # there the clock tells nothing about points
    silent: bool = False  # not one packet with points
    new: bool = False  # nothing before it belongs to the same recording
    unsure: bool = False  # fewer points than normal, and nothing says whether they were lost or had no echo
    apart_step_s: float = None
    at_s: float = 0.0  # when it began


def clock(seconds):
    s = round(max(0, seconds))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}"


def _long(seconds):
    return f"{seconds:.1f} s" if seconds < 10 else f"{seconds:.0f} s" if seconds < 120 else f"{seconds / 60:.0f} min"


def _files(n):
    return "1 file" if n == 1 else f"{n} files"


# --- reading ------------------------------------------------------------------------------------------------------------

class Gone(OSError):
    """The stick was pulled or changed, so nothing can be said about what is on it."""


def _stick(root):
    """What changes when it is pulled: a folder may stay, and without its device it still looks as if it were there"""
    device = os.stat(root).st_dev
    return device, hasattr(os, "major") and os.path.exists(f"/sys/dev/block/{os.major(device)}:{os.minor(device)}")


def _laz(path):
    """@return (points, whether its end is there): the data begins with the place of the table at the end, which is written last"""
    try:
        with open(path, "rb") as f:
            head = f.read(227)
            if len(head) < 227 or head[:4] != b"LASF":
                return None, False
            begin, points = struct.unpack_from("<I", head, 96)[0], struct.unpack_from("<I", head, 107)[0]
            f.seek(begin)
            table = struct.unpack("<q", f.read(8))[0]
            return points, begin + 8 <= table <= f.seek(0, os.SEEK_END) - 8
    except struct.error:
        return None, False


def _status(path):
    """@return what matters of a status file, or None. Older recorders leave things out"""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            given = json.load(f)
    except (ValueError, RecursionError):
        return None
    if not isinstance(given, dict):
        return None
    lidar, last, errors = _dict(given.get("lidar")), _dict(given.get("lastLazStatus")), _dict(given.get("saveErrors"))
    multi, one, counters = _dict(lidar.get("multi")), _dict(lidar.get("LivoxLidarInfo")), _dict(lidar.get("counters"))
    infos = [_dict(i) for i in _list(multi.get("LivoxLidarInfo"))]
    points, motion = ([_number(i.get(k)) for i in infos] for k in ("point_packets", "imu_packets"))
    if not infos or None in points or None in motion:  # the separate lists may have another order than infos, but always the same
        points, motion = ([_number(v) for v in _list(multi.get(k)) or [counters.get(old)]] for k, old in (("lidar", "lidar"), ("imu", "imu")))
    times = [t for t in map(_number, _list(multi.get("timestamps"))) if t]
    synced, saved = lidar.get("is_synced"), last.get("filename")
    return {
        "state": given.get("state"), "models": [MODELS.get(i.get("dev_type")) for i in infos] or [MODELS.get(one.get("dev_type"))],
        "points": points, "motion": motion, "time_s": [t / 1e9 for t in (times if len(times) > 1 else [_number(one.get("timestamp"))]) if t],
        "begun": _number(one.get("m_sessionStart")), "apart_s": _number(one.get("m_time_diff")), "synced": synced if isinstance(synced, bool) else None,
        "saved": re.split(r"[\\/]", saved)[-1] if isinstance(saved, str) else None, "saved_points": _number(last.get("points_count")),
        "save_s": _number(last.get("save_duration_sec2")), "step": _number(last.get("decimation_step")),
        "errors": _number(errors.get("total")), "errors_now": _number(errors.get("consecutive")),
        "cpu_c": _number(given.get("cpu_temp_c")), "memory_mb": _number(given.get("mem_available_mb")),
        "lidar_c": max((t for t in (_number(i.get("core_temp_c")) for i in infos) if t is not None), default=None),
        "faults": [f for i in infos for f in _faults(i.get("fault_codes")) or []] if any("fault_codes" in i for i in infos) else None}


def _motion(path, several):
    """Goes through the times of the motion data. @return None if there are none, else
    first, last: (time of the lidar, time of the scanner) in seconds; lost_s: where nothing came; jump_s: of the lidar's clock; wrong: readings with a time of their own;
    steps, steps_s: between the others"""
    with open(path, "rb") as f:
        lines = [line for line in f.read().split(b"\n")[1:] if line[:1].isdigit() and line.count(b" ") > 7]
    if several:  # each lidar has its own readings; the one that lost most counts
        lidars = {}
        for line in lines:
            lidars.setdefault(line.split(b" ")[7], []).append(line)
        found = [x for x in map(_times, lidars.values()) if x]
        return max(found, key=lambda x: (x["lost_s"] + x["steps_s"] - x["steps"] / MOTION_RATE, abs(x["jump_s"])), default=None)
    return _times(lines)


def _arrived(line):
    try:
        return int(line.split(b" ")[8]) / 1000
    except (ValueError, IndexError):
        return None


def _step(a, b, came_a, came_b):
    """@return (lost, jump) between two readings: when the scanner had to wait as long, nothing came; when it did not, the clock jumped"""
    apart = b - a
    if 0 <= apart <= GAP_S:
        return 0.0, 0.0
    waited = came_b - came_a if came_a and came_b else apart
    if apart > 0 and abs(waited - apart) < max(0.05, 0.2 * apart):
        return apart, 0.0
    return waited if waited > 0.05 else 0.0, apart - waited


def _times(lines):
    times = [int(line[:line.index(b" ")]) for line in lines]
    if len(times) < 2:
        return None
    lost = jump = steps_s = 0.0
    wrong = steps = 0
    for a, b, cut in ((0, 1, slice(1, None)), (-2, -1, slice(None, -1))):
        if len(times) > 2 and abs(abs(times[b] - times[a]) - SLIP) < GAP_S * 1e9:
            times, lines, wrong = times[cut], lines[cut], wrong + 1
    i = 1
    while i < len(times):
        if not 0 <= times[i] - times[i - 1] <= GAP_S * 1e9:
            if i + 1 < len(times) and 0 <= times[i + 1] - times[i - 1] <= 1.5 * GAP_S * 1e9:  # only this one
                wrong, steps, steps_s = wrong + 1, steps + 2, steps_s + (times[i + 1] - times[i - 1]) / 1e9
                i += 2
                continue
            more, by = _step(times[i - 1] / 1e9, times[i] / 1e9, _arrived(lines[i - 1]), _arrived(lines[i]))
            lost, jump = lost + more, jump + by
        else:
            steps, steps_s = steps + 1, steps_s + (times[i] - times[i - 1]) / 1e9
        i += 1
    return {"first": (times[0] / 1e9, _arrived(lines[0])), "last": (times[-1] / 1e9, _arrived(lines[-1])), "lost_s": lost, "jump_s": jump, "wrong": wrong, "steps": steps, "steps_s": steps_s}


def read(root, segments):
    """@param segments [{"folder", "first", "last"}]  yields the files one after the other, so that whoever reads can pause or stop"""
    def given(file, function, name, *args):
        try:
            return function(os.path.join(file.path, name), *args)
        except OSError:
            file.unreadable = True

    for segment in segments:
        folder = os.path.join(root, segment["folder"])
        try:
            with os.scandir(folder) as entries:
                sizes = {e.name: e.stat(follow_symlinks=False).st_size for e in entries if e.is_file(follow_symlinks=False)}
        except FileNotFoundError:
            sizes = {}
        for number in range(segment["first"], (segment["first"] - 1 if segment["last"] is None else segment["last"]) + 1):
            name = f"lidar{number:04d}.laz"
            file = File(segment["folder"], number, sizes.get(name), motion_bytes=sizes.get(f"imu{number:04d}.csv"), path=folder)
            if file.bytes:
                file.points, file.whole = given(file, _laz, name) or (None, False)
            if f"status{number:04d}.json" in sizes:
                file.status = given(file, _status, f"status{number:04d}.json")
            if file.motion_bytes:
                file.motion = given(file, _motion, f"imu{number:04d}.csv", not file.status or len(file.status["points"]) > 1)
            yield file


# --- judging ------------------------------------------------------------------------------------------------------------

def _difference(new, old, key):
    """@return for each lidar, how much its counter has grown; None if that cannot be said"""
    a, b = old[key], new[key]
    return [y - x for x, y in zip(a, b)] if a and len(a) == len(b) and None not in a + b else None


def _goes_on(before, file):
    """Is this the next file of the same recording? Only Stop ends one within a folder; the counters also begin again when the lidar does."""
    if before.folder != file.folder:
        return False
    # Stop while a file is being written: that one says so too, and then comes the last one, without a gap
    return not before.status or before.status["state"] not in ("STOPPING", "STOPING_STOP_SCAN") or not file.status \
        or bool(before.motion and file.motion and 0 <= file.motion["first"][0] - before.motion["last"][0] <= 0.1)


def _counted(before, file):
    """@return (packets with points of each lidar since the file before, or None; seconds)"""
    if not (before.status and file.status):
        return None, None
    grown = [_difference(file.status, before.status, key) for key in ("points", "motion")]
    if before.status["begun"] != file.status["begun"] or any(g is not None and min(g) < 0 for g in grown):
        return None, None
    return grown[0], _seconds(before.status, file.status)


def _rates(files):
    """@return ([packets with points per second, for each lidar], whether that is what is normal, and not only what this recording has most of the time, motion readings per second)"""
    models = next((f.status["models"] for f in files if f.status), [])
    seen = []
    for old, new in zip(files, files[1:]):
        if new.number == old.number + 1 and _goes_on(old, new):
            points, seconds = _counted(old, new)
            if seconds and seconds > 1 and points:
                seen.append([p / seconds for p in points])
    lidars = max((len(x) for x in seen), default=0)
    own = [statistics.median(x[i] for x in seen if len(x) == lidars) for i in range(lidars)]
    normal = RATES.get(models[0]) if models and len(set(models)) == 1 else None
    measured = bool(normal) and models[0] in MEASURED
    motion = statistics.median([f.motion["steps"] / f.motion["steps_s"] for f in files if f.motion and f.motion["steps_s"]] or [MOTION_RATE])
    if measured or abs(motion / MOTION_RATE - 1) < RATE_KNOWN:
        motion = MOTION_RATE
    if normal and (measured or own and all(abs(o / normal - 1) < RATE_KNOWN for o in own)):
        return [normal] * max(lidars, len(models)), True, motion
    return own, False, motion


def _seconds(old, new):
    """By the lidars' own clocks, which are in the points too"""
    a, b = old["time_s"], new["time_s"]
    return statistics.median(y - x for x, y in zip(a, b)) if a and len(a) == len(b) else None


def compare(files, rates, motion_rate, limits):
    """Fills in what can be told by comparing each file with the one before"""
    at, before, last = 0.0, None, None  # last: the one before with motion data
    for f in files:
        f.at_s, s = at, f.status
        f.new = before is None or not _goes_on(before, f)
        last = None if f.new else last
        points, window = (None, None) if f.new else _counted(before, f)
        if window is not None:
            f.silent = points is not None and min(points) == 0
            if points and len(points) == len(rates) and 0 not in rates:
                f.points_lost_s = max((window - n / rate for n, rate in zip(points, rates)), key=abs)
        if s and before and before.status and not f.new and None not in (s["apart_s"], before.status["apart_s"]):
            f.apart_step_s = abs(s["apart_s"] - before.status["apart_s"])
        if f.motion:
            m = f.motion
            f.seconds, f.motion_lost_s, f.jump_s = m["last"][0] - m["first"][0], m["lost_s"] + m["steps_s"] - m["steps"] / motion_rate, m["jump_s"]
            if last:
                a, b = last.motion["last"], m["first"]
                lost, jump = _step(a[0], b[0], a[1], b[1])
                f.motion_lost_s, f.jump_s, f.seconds = f.motion_lost_s + lost, f.jump_s + jump, m["last"][0] - a[0]
            f.seconds -= f.jump_s
            last = f
        elif f.unreadable:
            last = None
        elif window:
            f.seconds = window
        if f.seconds is not None and not 0 < f.seconds < 86400:
            f.seconds = None
        if f.points_lost_s is None and f.points and not f.silent:  # the first one, or beside one without a status file
            # newer recorders leave out what has no echo, often more than half: enough points are all of them, fewer say nothing
            normal = f.seconds and len(rates) == 1 and rates[0] * POINTS_IN_PACKET / ((s or {}).get("step") or 1)
            f.unsure = not normal or f.seconds < 1 or f.seconds - f.points / normal > ENOUGH_S
            f.points_lost_s = None if f.unsure else 0.0
        at += f.seconds or FILE_S
        before = f
    for i, f in enumerate(files):
        if abs(f.jump_s) > limits.jump_s:
            for x in files[max(0, i - 1):i + 2]:
                x.beside_jump = True


@dataclass
class Findings:
    reasons: list = field(default_factory=list)
    several: bool = False  # folders

    def add(self, level, code, text, files=()):
        """@param files where it is; the first one is named, because there somebody will look"""
        first = files[0] if files else None
        if first:
            text = f"{text} {'At' if len(files) == 1 else 'First at'} {clock(first.at_s)}, file {first.folder + ' ' if self.several else ''}{first.number:04d}."
        self.reasons.append({"level": level, "code": code, "text": text, "at_s": round(first.at_s, 1) if first else None, "file": first.number if first else None})

    def has(self, *codes):
        return any(r["code"] in codes for r in self.reasons)


def _completeness(files, out, limits):
    """@return the files that are there, without those at the end that a power cut left unfinished"""
    end = len(files)
    whole = lambda f: f.unreadable or f.whole and f.motion_bytes and (f.status or not any(x.status for x in files))  # noqa: E731
    while end > 1 and end > len(files) - 2 and not whole(files[end - 1]) and whole(files[end - 2]):
        end -= 1
    last = files[end - 1]
    if end < len(files) or last.status and last.status["state"] in ("SCANNING", "STOPPING_STAGE_1", "STOPPING_STAGE_2"):
        out.add("note", "not_stopped", "It did not end with Stop, for example because the power was cut. Its last seconds are missing, usually 5 to 10. The rest is not affected.")
    kept = files[:end]
    unread = [f for f in kept if f.unreadable]
    if unread:
        out.add("look", "files_unreadable", f"The USB stick did not give {_files(len(unread))}. Look at its contact, then check again.", unread)
    gone = [f for f in kept if f.bytes is None]
    if gone:
        out.add("bad", "files_missing", f"{_files(len(gone))} with points missing, about {_long(len(gone) * FILE_S)}.", gone)
    empty = [f for f in kept if f.bytes == 0 or f.whole and not f.points and not (f is last and len(kept) > 1)]
    if empty:
        out.add("bad", "files_empty", f"{_files(len(empty))} without points.", empty)
    damaged = [f for f in kept if f.bytes and not f.whole and not f.unreadable or f.whole and f.status and f.status["saved"] == f"lidar{f.number:04d}.laz" and f.status["saved_points"] not in (None, f.points)]
    if damaged:
        out.add("bad", "files_damaged", f"{_files(len(damaged))} with points damaged or not complete.", damaged)
    lost = [f for f in kept if f.bytes and not f.motion and not f.silent and not f.unreadable and not (f is last and len(kept) > 1 and f.motion_bytes)]
    if lost and not (not any(f.motion for f in kept) and os.path.isdir(os.path.join(last.path, OTHER_MOTION))):
        out.add("bad", "motion_files_missing", f"{_files(len(lost))} without motion data.", lost)
    return kept


def _missing(files, key, silent, limits):
    """@return (level or None, seconds that are missing, the files with much of it, whether most of it is a little everywhere)"""
    points = key == "points_lost_s"
    counts = lambda f: getattr(f, key) is not None and not (points and f.beside_jump)  # noqa: E731
    known = [f for f in files if counts(f)]
    there = [f for f in files if counts(f) and getattr(f, key) >= limits.missing_s or points and f.silent]
    here = sum(max(0, getattr(f, key) or 0) for f in there)
    total = sum(getattr(f, key) for f in known)  # what one file has too few, because it was cut a moment earlier, the next one has too many
    share = total / (sum(f.seconds or FILE_S for f in known) or 1) if total >= limits.missing_s else 0
    level = "bad" if here >= limits.missing_bad_s or points and silent and here < 1 or share >= limits.missing_bad_share else "look" if there or share >= limits.missing_share else None
    spread = total >= limits.missing_s and total > 2 * here
    return level, total if spread else here, there, spread


def _flow(files, out, limits, telemetry, rates, exact):
    silent = [f for f in files if f.silent]
    jumped = [f for f in files if abs(f.jump_s) > limits.jump_s]
    if jumped:
        most = max(abs(f.jump_s) for f in jumped)
        out.add("bad" if most >= limits.missing_bad_s else "look", "lidar_clock_jumped", ("The lidar's clock was set during the recording." if most >= 3600 else
                f"The lidar's clock jumped by {_long(most) if most >= 1 else f'{most * 1000:.0f} ms'}.") + " The map may break there.", jumped)
    for key, code, what in (("points_lost_s", "points_missing", "Points"), ("motion_lost_s", "motion_missing", "Motion data")):
        level, seconds, there, spread = _missing(files, key, silent, limits)
        if level and spread:
            out.add(level, code, f"{what} missing: a little again and again, together {_long(seconds)}.", there)
        elif level:
            silence = key == "points_lost_s" and seconds < 1 and bool(silent)
            out.add(level, code, f"{what} missing: {'nothing came in ' + _files(len(silent)) if silence else _long(seconds) + ' in ' + _files(len(there))}.", there)
    wrong = [f for f in files if f.motion and f.motion["wrong"]]
    if wrong:
        n = sum(f.motion["wrong"] for f in wrong)
        out.add("look" if n > limits.wrong_times else "note", "wrong_times", "One motion reading has a wrong time. One alone does no harm." if n == 1 else
                f"{n} motion readings have a wrong time.{'' if n > limits.wrong_times else ' So few do no harm.'}", wrong)
    few = [f for f in files if f.whole and f.points and f.seconds and f.seconds > 2 and not f.silent and f.points_lost_s is not None and f.points_lost_s < 1 and f.status
           and f.points * (f.status["step"] or 1) < limits.few_points_share * RATES["Mid-360L"] * POINTS_IN_PACKET * f.seconds]
    if few:
        out.add("look", "few_points", f"Hardly any points in {_files(len(few))}. Was the lidar covered?", few)
    share = lambda key: sum(getattr(f, key) is not None or f.silent for f in files) / len(files)  # noqa: E731
    counted = share("points_lost_s") >= limits.known_share
    unsure = [f for f in files if f.unsure]
    if (unsure or not counted) and telemetry and telemetry["points"] and len(telemetry["points"][1]) == len(rates) and 0 not in rates:
        counted, unsure, lost = True, [], max(telemetry["points"][0] - n / rate for n, rate in zip(telemetry["points"][1], rates))
        if lost >= limits.missing_s and not out.has("points_missing"):
            out.add("bad" if lost >= limits.missing_bad_s else "look", "points_missing", f"Points missing: {_long(lost)}, says the telemetry.")
    if not counted:
        out.add("unknown", "rate", "Whether all points arrived.")
    elif unsure:
        out.add("unknown", "points_unknown", f"Whether all points arrived in {_files(len(unsure))}: some had no echo, or were lost.", unsure)
    if counted and not exact and not out.has("points_missing"):
        out.add("unknown", "rate", "Whether all points arrived: what is normal for this lidar is not known. It was steady.")
    if share("motion_lost_s") < limits.known_share and not out.has("motion_files_missing", "motion_missing"):
        out.add("unknown", "rate", "Whether all motion data arrived.")


def _clocks(files, out, limits):
    """@return (how fast they drift apart in millionths, how far they were apart at the end)"""
    states = [f.status["synced"] for f in files if f.status and f.status["synced"] is not None]
    lidars = max((len(f.status["points"]) for f in files if f.status), default=1)
    if not states:
        out.add("unknown", "clock", "Whether the scanner had set the lidar's clock.")
    elif not all(states):
        if lidars > 1:
            out.add("bad", "not_synced", "The clocks of the lidars were not set by the scanner. Their points do not fit together.")
        elif any(states):
            out.add("look", "not_synced", "The lidar's clock was set only during a part of the recording.", [f for f in files if f.status and f.status["synced"] is False])
        else:
            out.add("note", "not_synced", "The scanner did not set the lidar's clock. This matters only together with GNSS or cameras.")
    moved = [f for f in files if (f.apart_step_s or 0) > limits.jump_s and not f.silent and f.motion and abs(f.jump_s) <= limits.jump_s and f.motion_lost_s < limits.missing_s]
    if moved:
        out.add("note", "scanner_clock_moved", "The scanner's own clock was changed during the recording. The points are not affected.", moved)
    pieces, at = [[]], 0.0
    for f in files:
        if f.new or (f.apart_step_s or 0) > limits.jump_s:
            pieces.append([])
        if f.status and f.status["apart_s"] is not None:
            pieces[-1].append((f.at_s, f.status["apart_s"]))
    piece = max(pieces, key=len)
    ppm = None
    if len(piece) > 2 and piece[-1][0] - piece[0][0] >= 300:
        ppm = statistics.linear_regression(*zip(*piece)).slope * 1e6
        if abs(ppm) > limits.drift_ppm:
            out.add("look", "clock_drift", f"The clocks of lidar and scanner drift apart by {abs(ppm):.0f} millionths; below 100 is normal.")
    return ppm, piece[-1][1] if piece else None


def _saving(files, out, limits):
    seen = [f for f in files if f.status]
    failed = [f for f in seen if f.status["saved"] and f.status["saved"] != f"lidar{f.number:04d}.laz" or f.status["errors_now"]]
    failed += [b for a, b in zip(seen, seen[1:]) if not b.new and None not in (a.status["errors"], b.status["errors"]) and b.status["errors"] > a.status["errors"] and b not in failed]
    if failed:
        out.add("bad", "save_failed", f"Saving failed {'once' if len(failed) == 1 else f'{len(failed)} times'}.", sorted(failed, key=lambda f: f.at_s))
    thinned = [f for f in seen if (f.status["step"] or 1) > 1]
    if thinned:
        out.add("look", "points_thinned", f"Only a part of the points was stored in {_files(len(thinned))}, because the USB stick was too slow.", thinned)
    slow = [f for f in seen if (f.status["save_s"] or 0) >= limits.save_slow_s or f.seconds and f.seconds > limits.between_s and not f.silent and (f.motion_lost_s or 0) < limits.missing_s and len(files) > 1 and not f.new and abs(f.jump_s) <= limits.jump_s]
    if slow and not thinned:
        most = max(max(f.status["save_s"] or 0, (f.seconds or 0) - FILE_S) for f in slow)
        out.add("note", "save_slow", f"The USB stick was slow {'once' if len(slow) == 1 else f'{len(slow)} times'}, up to {_long(most)}. Nothing was lost by it.", slow)


def _conditions(files, out, limits, watched, problems, telemetry):
    seen = [f for f in files if f.status]
    hot = [f for f in seen if (f.status["cpu_c"] or 0) >= limits.hot_c]
    if hot:
        out.add("note", "hot", f"The scanner's computer was hot, up to {max(f.status['cpu_c'] for f in hot):.0f} °C.", hot)
    low = [f for f in seen if f.status["memory_mb"] is not None and f.status["memory_mb"] < limits.memory_mb]
    if low:
        out.add("note", "memory_low", f"The scanner's computer had little free memory, down to {min(f.status['memory_mb'] for f in low):.0f} MB.", low)
    told = [f for f in seen if f.status["faults"] is not None]
    dirty = [f for f in told if any(i == DIRTY and level >= WARNING for i, level in f.status["faults"])]
    if len(told) >= 12 and len(dirty) >= limits.dirty_share * len(told):
        out.add("look", "lidar_dirty", "The lidar reported again and again that its window is dirty or covered.", dirty)
    faults = {}
    for f in told:
        for i, level in f.status["faults"]:
            if level >= ERROR and i != DIRTY and not _of_no_concern(i):
                faults.setdefault(i, []).append(f)
    for i, where in sorted(faults.items()):
        out.add("look", "lidar_fault", f"The lidar reported: {FAULT_TEXT.get(i, 'an unknown fault')} ({i:04X}).", where)
    if telemetry:
        for key, level, code, text in (("low_voltage", "look", "under_voltage", MESSAGES["under_voltage"][1].replace(" is ", " was ")), ("no_link", "look", "lidar_no_power", "The lidar's cable had no signal, or the lidar no power."),
                                       ("slowed_down", "note", "throttled", MESSAGES["throttled"][1].replace(" has slowed itself", " slowed itself"))):
            if telemetry[key]:
                out.add(level, code, f"{text[:-1]}, for {_long(telemetry[key][1])}, first at {clock(telemetry[key][0])}.")
    for p in problems:
        level = WATCHED.get(p["code"], "look" if p["severity"] == "critical" else "note")
        if level and not out.has(p["code"], SAME.get(p["code"])):
            lasted = f", for {_long(p['lasted_s'])}" if p["lasted_s"] else ""
            text = MESSAGES.get(p["code"], (None, p["code"].replace("_", " ") + "."))[1].split(". ")[0].rstrip(".")
            out.add(level, p["code"], f"The scanner warned at {clock(p['at_s'])}{lasted}: {text}.")
            out.reasons[-1]["at_s"] = p["at_s"]
    if watched != "full" and not telemetry:
        out.add("unknown", "not_watched", "Low voltage and the lidar's cable: nobody watched them.")


def judge(files, watched="none", problems=(), telemetry=None, limits=None):
    """@param files from read()  @return what the interface calls RecordingCheck, without "state" """
    limits, out = limits or Limits(), Findings(several=len({f.folder for f in files}) > 1)
    if not files or not any(f.bytes for f in files):
        out.add("bad", "nothing", "There are no points in it.")
        return _result(out, {})
    rates, exact, motion_rate = _rates(files)
    compare(files, rates, motion_rate, limits)
    kept = _completeness(files, out, limits)
    parts = [f for f in kept[1:] if f.new]
    if any(f.folder != kept[0].folder for f in parts):
        out.add("look", "parts", f"It has {len(parts) + 1} parts, because the recording program started again. Some seconds between them are missing.", parts)
    elif parts:
        out.add("note", "several", f"These files are {len(parts) + 1} recordings, one after the other.", parts)
    if not any(f.status for f in kept):
        out.add("unknown", "status", "Speed, clocks and saving: the recorder's status files are missing.")
    _flow(kept, out, limits, telemetry, rates, exact)
    ppm, apart = _clocks(kept, out, limits) if any(f.status for f in kept) else (None, None)
    _saving(kept, out, limits)
    _conditions(kept, out, limits, watched, problems, telemetry)
    most = lambda key, pick=max: pick((f.status[key] for f in kept if f.status and f.status[key] is not None), default=None)  # noqa: E731
    nothing = [f for f in kept if not f.points and not f.unreadable and (f is not kept[-1] or len(kept) == 1)]  # what the lidar sent then is not there

    def share(key, unsaved=()):
        without = {id(f) for f in unsaved}
        known = [(f.seconds or FILE_S, getattr(f, key)) for f in kept if id(f) not in without and getattr(f, key) is not None and not f.beside_jump] + [(FILE_S, FILE_S)] * len(unsaved)
        return max(0.0, min(100.0, round(100 * (1 - sum(lost for _, lost in known) / sum(seconds for seconds, _ in known)), 1))) if known else None

    return _result(out, {
        "files": sum(f.bytes is not None for f in kept), "duration_s": round(sum(f.seconds or FILE_S for f in kept), 1), "points": sum(f.points or 0 for f in kept),
        "points_percent": share("points_lost_s", nothing), "motion_percent": share("motion_lost_s"), "between_files_s": round(max((f.seconds for f in kept if f.seconds and not f.new), default=0), 1) or None,
        "save_s": most("save_s") and round(most("save_s"), 1), "clocks_ppm": ppm and round(ppm, 1), "clocks_apart_ms": round(apart * 1000, 1) if apart is not None and apart < 3600 else None,
        "cpu_temp_c": most("cpu_c") and round(most("cpu_c")), "lidar_temp_c": most("lidar_c") and round(most("lidar_c")), "memory_mb": most("memory_mb", min) and round(most("memory_mb", min))})


NAMES = ("files", "duration_s", "points", "points_percent", "motion_percent", "between_files_s", "save_s", "clocks_ppm", "clocks_apart_ms", "cpu_temp_c", "lidar_temp_c", "memory_mb")


def _result(out, values):
    levels = {r["level"] for r in out.reasons}
    verdict = "bad" if "bad" in levels else "look" if "look" in levels else "unknown" if out.has("rate", "status") else "good"
    reasons = sorted(out.reasons, key=lambda r: LEVELS.index(r["level"]))
    return {"verdict": verdict, "text": VERDICTS[verdict], "reasons": reasons, "values": {name: values.get(name) for name in NAMES}}


# --- telemetry ----------------------------------------------------------------------------------------------------------

def read_telemetry(path):
    """@return what the lines of telemetry.py say beyond the status files, or None. A line that a power cut has damaged is left out"""
    def number(row, key):
        try:
            return float(row.get(key) or "")
        except ValueError:
            return None

    def lines(f):
        while line := f.readline(LINE_BYTES):
            if line.endswith("\n"):
                yield line.replace("\0", "")

    seen = {key: [None, 0] for key in ("low_voltage", "slowed_down", "no_link")}  # first at, how often
    first = at = lidar_time = begun = None  # of the line before
    count, whole, sums = 0, True, {}
    try:
        with open(path, encoding="utf-8", errors="replace", newline="") as f:
            for row in csv.DictReader(lines(f)):
                now = number(row, "since_start_s")
                if None in row or None in row.values() or now is None:
                    continue
                for key, column, value in (("low_voltage", "low_voltage", 1), ("slowed_down", "slowed_down", 1), ("no_link", "lidar_link", 0)):
                    if number(row, column) == value:
                        seen[key] = [now if seen[key][0] is None else seen[key][0], seen[key][1] + 1]
                lidar_time = number(row, "lidar_time_s")
                if first is None:
                    first, begun = now, lidar_time
                    sums = {name: 0 for name in row if re.fullmatch(r"lidar\d+_points_packets", name)}
                else:
                    new = [number(row, name) for name in sums]
                    whole = whole and None not in new and 0 <= now - at < 30
                    if whole:
                        sums = {name: total + n for (name, total), n in zip(sums.items(), new)}
                whole = whole and lidar_time is not None
                at, count = now, count + 1
    except (OSError, csv.Error):
        return None
    if not count:
        return None
    found = {key: (when, float(n)) if n else None for key, (when, n) in seen.items()}
    return {**found, "points": (lidar_time - begun, list(sums.values())) if count > 2 and first < 3 and whole and sums else None}  # (seconds, [packets of each lidar]), if no line is missing


# --- as a program -------------------------------------------------------------------------------------------------------

def surveys(place):
    """@return (root, [survey]) for a recording's folder, or for a stick with several"""
    from .surveys import FOLDER, Store, Tracker, file_numbers
    place = os.path.realpath(place)
    numbers = file_numbers(place)
    if numbers:
        folder = os.path.basename(place)
        return os.path.dirname(place), [{"name": None, "segments": [{"folder": folder, "first": numbers[0], "last": numbers[-1]}], "watched": "none", "problems": [], "telemetry": None}]
    if not any(FOLDER.match(name) for name in os.listdir(place)):
        return place, []
    return place, Tracker(Store(place), lambda: 0).list(False)["surveys"][::-1]


def _telemetry(root, survey):
    """The list of surveys comes from the stick, so what it names is looked at first. @return the path of this recording's telemetry, or None"""
    from .surveys import FOLDER
    path = survey.get("telemetry")
    folder, _, name = path.partition("/") if isinstance(path, str) else ("", "", "")
    if not notes.TELEMETRY.fullmatch(name) or FOLDER.match(folder) or path != notes.telemetry_path(survey, folder) or not inside(root, path):
        return None
    try:
        found = os.lstat(os.path.join(root, path))
    except OSError:
        return None
    return os.path.join(root, path) if stat.S_ISREG(found.st_mode) and found.st_size <= TELEMETRY_BYTES else None


def check(root, survey, limits=None, progress=None, device=None):
    """@param progress is told the share of the files that were read  @param device of the stick on which this recording was. Gone: it was pulled or changed"""
    files, last = [], [s for s in survey["segments"] if s["last"] is not None]
    total = sum(s["last"] - s["first"] + 1 for s in last)
    if total > MOST_FILES:
        raise ValueError("so many files cannot be checked at once")
    if not all(inside(root, s["folder"]) for s in last):
        raise ValueError("this is no folder of a recording")
    stick = _stick(root)
    if device is not None and stick[0] != device:
        raise Gone("another stick")
    for file in read(root, last):
        files.append(file)
        if progress and len(files) % 10 == 0:
            progress(len(files) / total)
    path = _telemetry(root, survey)
    result = judge(files, survey["watched"], survey["problems"], read_telemetry(path) if path else None, limits)
    if _stick(root) != stick:
        raise Gone("the stick was pulled")
    return result, files


def job():
    """For the service: one question as JSON comes in, progress and the answer go out, a line each. keep: whether it will be the same next time"""
    import resource  # not there on Windows

    from .surveys import FOLDER
    with open("/proc/self/statm") as f:
        most = int(f.read().split()[0]) * resource.getpagesize() + MEMORY
    resource.setrlimit(resource.RLIMIT_AS, (most, most))
    given = json.load(sys.stdin)
    if not all(FOLDER.fullmatch(s["folder"]) for s in given["survey"]["segments"]):
        raise ValueError("this is no folder of a recording")
    say = lambda data: print(json.dumps(data), flush=True)  # noqa: E731
    result, files = check(given["root"], given["survey"], Limits(**given["limits"]), lambda share: say({"share": round(share, 3)}), given["device"])
    say({"result": result, "keep": not any(f.unreadable for f in files)})


def main():
    parser = argparse.ArgumentParser(prog="python -m mandeye_gateway.check", description="Checks finished recordings. Reads only.")
    parser.add_argument("folder", help="of one recording, or the USB stick with several")
    parser.add_argument("--files", action="store_true", help="also a line for each file, to find the place where something went wrong")
    parser.add_argument("--json", action="store_true", help="for other programs")
    args = parser.parse_args()
    sys.stdout.reconfigure(errors="replace")
    root, found = surveys(args.folder)
    if not found:
        sys.exit("There is no recording in this folder.")
    worst = 0
    for survey in found:
        try:
            result, files = check(root, survey)
        except (OSError, ValueError) as e:
            sys.exit(f"This recording could not be checked: {e}")
        worst = max(worst, ("good", "unknown", "look", "bad").index(result["verdict"]))
        title = ", ".join(f"{s['folder']} {s['first']:04d}-{s['last'] or 0:04d}" for s in survey["segments"]) + (f" ({survey['name']})" if survey["name"] else "")
        if args.json:
            print(json.dumps({"recording": title, **result, **({"list": [{k: v for k, v in asdict(f).items() if k not in ("status", "path", "motion")} for f in files]} if args.files else {})}))
            continue
        print(f"{title}\n  {result['text']}")
        for r in result["reasons"]:
            print(f"  {'Not known' if r['level'] == 'unknown' else r['level'].capitalize()}: {r['text']}")
        print("  " + ", ".join(f"{k} {v}" for k, v in result["values"].items() if v is not None))
        if args.files:
            print("  begins   file  seconds  points lost  motion lost  save   (s)")
            show = lambda v, n: f"{v:{n}.3f}" if v is not None else " " * (n - 1) + "-"  # noqa: E731
            for f in files:
                print(f"  {clock(f.at_s):8} {f.number:04d} {show(f.seconds, 8)} {show(f.points_lost_s, 12)} {show(f.motion_lost_s, 12)} {show((f.status or {}).get('save_s'), 6)}")
    sys.exit(worst)


if __name__ == "__main__":
    job() if sys.argv[1:] == ["--job"] else main()
