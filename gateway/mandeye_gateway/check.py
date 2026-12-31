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
import statistics
import struct
import sys
from dataclasses import asdict, dataclass, field

from .health import DIRTY, ERROR, FAULT_TEXT, MESSAGES, WARNING, _of_no_concern
from .sample import MODELS, _dict, _faults, _list, _number

FILE_S = 5.0  # one point file of a continuous recording
POINTS_IN_PACKET = 96  # Livox
# Packets with points per second. Only what was measured can say "too few" of a whole recording; the other is from the data sheet.
RATES = {"Mid-360L": 100_000 / POINTS_IN_PACKET, "Mid-360": 200_000 / POINTS_IN_PACKET}
MEASURED = ("Mid-360L",)
OTHER_MOTION = "MURATA_IMU"  # its own files, from a sensor beside the lidar
SLIP = 2 ** 32  # ns; now and then a Mid-360L gives a single reading that is so much off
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
    missing_bad_s: float = 1.0  # together. Guess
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
    motion: dict = None  # see _motion
    # found by comparing with the file before
    seconds: float = None  # since the end of the one before, by the lidar's clock
    points_lost_s: float = None
    motion_lost_s: float = None
    jump_s: float = 0.0  # of the lidar's clock
    silent: bool = False  # not one packet with points
    new: bool = False  # nothing before it belongs to the same recording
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
    except (OSError, struct.error):
        return None, False


def _status(path):
    """@return what matters of a status file, or None. Older recorders leave things out"""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            given = json.load(f)
    except (OSError, ValueError, RecursionError):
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
    first, last: (time of the lidar, time of the scanner) in seconds; lost_s: where nothing came; jump_s: of the lidar's clock; wrong: readings with a time of their own"""
    try:
        with open(path, "rb") as f:
            lines = [line for line in f.read().split(b"\n")[1:] if line[:1].isdigit() and line.count(b" ") > 7]
    except OSError:
        return None
    if several:  # each lidar has its own readings; the one that lost most counts
        lidars = {}
        for line in lines:
            lidars.setdefault(line.split(b" ")[7], []).append(line)
        found = [x for x in map(_times, lidars.values()) if x]
        return max(found, key=lambda x: (x["lost_s"], abs(x["jump_s"])), default=None)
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
    lost = jump = 0.0
    wrong = 0
    for a, b, cut in ((0, 1, slice(1, None)), (-2, -1, slice(None, -1))):
        if len(times) > 2 and abs(abs(times[b] - times[a]) - SLIP) < GAP_S * 1e9:
            times, lines, wrong = times[cut], lines[cut], wrong + 1
    i = 1
    while i < len(times):
        if not 0 <= times[i] - times[i - 1] <= GAP_S * 1e9:
            if i + 1 < len(times) and 0 <= times[i + 1] - times[i - 1] <= 1.5 * GAP_S * 1e9:  # only this one
                wrong += 1
                i += 2
                continue
            more, by = _step(times[i - 1] / 1e9, times[i] / 1e9, _arrived(lines[i - 1]), _arrived(lines[i]))
            lost, jump = lost + more, jump + by
        i += 1
    return {"first": (times[0] / 1e9, _arrived(lines[0])), "last": (times[-1] / 1e9, _arrived(lines[-1])), "lost_s": lost, "jump_s": jump, "wrong": wrong}


def read(root, segments):
    """@param segments [{"folder", "first", "last"}]  yields the files one after the other, so that whoever reads can pause or stop"""
    for segment in segments:
        folder = os.path.join(root, segment["folder"])
        try:
            with os.scandir(folder) as entries:
                sizes = {e.name: e.stat().st_size for e in entries}
        except OSError:
            sizes = {}
        for number in range(segment["first"], (segment["first"] - 1 if segment["last"] is None else segment["last"]) + 1):
            name = f"lidar{number:04d}.laz"
            file = File(segment["folder"], number, sizes.get(name), motion_bytes=sizes.get(f"imu{number:04d}.csv"), path=folder)
            if file.bytes:
                file.points, file.whole = _laz(os.path.join(folder, name))
            if f"status{number:04d}.json" in sizes:
                file.status = _status(os.path.join(folder, f"status{number:04d}.json"))
            if file.motion_bytes:
                file.motion = _motion(os.path.join(folder, f"imu{number:04d}.csv"), not file.status or len(file.status["points"]) > 1)
            yield file


# --- judging ------------------------------------------------------------------------------------------------------------

def _difference(new, old, key):
    """@return for each lidar, how much its counter has grown; None if that cannot be said"""
    a, b = old[key], new[key]
    return [y - x for x, y in zip(a, b)] if a and len(a) == len(b) and None not in a + b else None


def _same_run(before, file):
    """Is this the next file of the same recording? The counters and the session begin again with the program."""
    old, new = before.status, file.status
    if old["begun"] != new["begun"] or any(g is not None and min(g) < 0 for g in (_difference(new, old, key) for key in ("points", "motion"))):
        return False
    # Stop while a file is being written: that one says so too, and then comes the last one, without a gap
    return old["state"] not in ("STOPPING", "STOPING_STOP_SCAN") or bool(before.motion and file.motion and 0 <= file.motion["first"][0] - before.motion["last"][0] <= 0.1)


def _rates(files):
    """@return ([packets with points per second, for each lidar], whether that is what is normal, and not only what this recording has most of the time)"""
    models = next((f.status["models"] for f in files if f.status), [])
    seen = []
    for old, new in zip(files, files[1:]):
        if old.status and new.status and new.number == old.number + 1 and _same_run(old, new):
            seconds, points = _seconds(old.status, new.status), _difference(new.status, old.status, "points")
            if seconds and seconds > 1 and points:
                seen.append([p / seconds for p in points])
    lidars = max((len(x) for x in seen), default=0)
    own = [statistics.median(x[i] for x in seen if len(x) == lidars) for i in range(lidars)]
    normal = RATES.get(models[0]) if models and len(set(models)) == 1 else None
    if normal and (models[0] in MEASURED or all(abs(o / normal - 1) < 0.03 for o in own)):
        return [normal] * max(lidars, len(models)), True
    return own, False


def _seconds(old, new):
    """By the lidars' own clocks, which are in the points too"""
    a, b = old["time_s"], new["time_s"]
    return statistics.median(y - x for x, y in zip(a, b)) if a and len(a) == len(b) else None


def compare(files, rates):
    """Fills in what can be told by comparing each file with the one before"""
    at, before, last = 0.0, None, None  # last: the one before with motion data
    for f in files:
        f.at_s, s, old = at, f.status, before.status if before else None
        f.new = before is None or before.folder != f.folder or bool(s and old and not _same_run(before, f))
        window, last = None, None if f.new else last
        if s and old and not f.new:
            points, window = _difference(s, old, "points"), _seconds(old, s)
            f.silent = points is not None and min(points) == 0
            if window is not None and points and len(points) == len(rates) and 0 not in rates:
                f.points_lost_s = max((window - n / rate for n, rate in zip(points, rates)), key=abs)
            if None not in (s["apart_s"], old["apart_s"]):
                f.apart_step_s = abs(s["apart_s"] - old["apart_s"])
        if f.motion:
            f.seconds, f.motion_lost_s, f.jump_s = f.motion["last"][0] - f.motion["first"][0], f.motion["lost_s"], f.motion["jump_s"]
            if last:
                a, b = last.motion["last"], f.motion["first"]
                lost, jump = _step(a[0], b[0], a[1], b[1])
                f.motion_lost_s, f.jump_s, f.seconds = f.motion_lost_s + lost, f.jump_s + jump, f.motion["last"][0] - a[0]
            last = f
            if window is None and len(rates) == 1 and rates[0] and f.points and f.seconds > 1:  # the first one, or without a status file
                lost = f.seconds - f.points * ((s or {}).get("step") or 1) / POINTS_IN_PACKET / rates[0]
                f.points_lost_s = lost if lost < 0.03 * f.seconds else None  # newer recorders leave out what has no echo, so fewer may be right
        elif window:
            f.seconds = window
        at += f.seconds if f.seconds and 0 < f.seconds < 600 else FILE_S
        before = f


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
    whole = lambda f: f.whole and f.motion_bytes and (f.status or not any(x.status for x in files))  # noqa: E731
    while end > 1 and end > len(files) - 2 and not whole(files[end - 1]) and whole(files[end - 2]):
        end -= 1
    last = files[end - 1]
    if end < len(files) or last.status and last.status["state"] in ("SCANNING", "STOPPING_STAGE_1", "STOPPING_STAGE_2"):
        out.add("note", "not_stopped", "It did not end with Stop, for example because the power was cut. Its last seconds are missing, usually 5 to 10. The rest is not affected.")
    kept = files[:end]
    gone = [f for f in kept if f.bytes is None]
    if gone:
        out.add("bad", "files_missing", f"{_files(len(gone))} with points missing, about {_long(len(gone) * FILE_S)}.", gone)
    empty = [f for f in kept if f.bytes == 0 or f.whole and not f.points and not (f is last and len(kept) > 1)]
    if empty:
        out.add("bad", "files_empty", f"{_files(len(empty))} without points.", empty)
    damaged = [f for f in kept if f.bytes and not f.whole or f.whole and f.status and f.status["saved"] == f"lidar{f.number:04d}.laz" and f.status["saved_points"] not in (None, f.points)]
    if damaged:
        out.add("bad", "files_damaged", f"{_files(len(damaged))} with points damaged or not complete.", damaged)
    lost = [f for f in kept if f.bytes and not f.motion and not f.silent and not (f is last and len(kept) > 1 and f.motion_bytes)]
    if lost and not (not any(f.motion for f in kept) and os.path.isdir(os.path.join(last.path, OTHER_MOTION))):
        out.add("bad", "motion_files_missing", f"{_files(len(lost))} without motion data.", lost)
    return kept


def _flow(files, out, limits, telemetry, rates, exact):
    silent = [f for f in files if f.silent]
    jumped = [f for f in files if abs(f.jump_s) > limits.jump_s]
    if jumped:
        most = max(abs(f.jump_s) for f in jumped)
        out.add("bad" if most >= limits.missing_bad_s else "look", "lidar_clock_jumped", f"The lidar's clock jumped by {_long(most) if most >= 1 else f'{most * 1000:.0f} ms'}. The map may break there.", jumped)
    beside = {id(x) for i, f in enumerate(files) if f in jumped for x in files[max(0, i - 1):i + 2]}  # there the clock tells nothing about points
    for key, code, what in (("points_lost_s", "points_missing", "Points"), ("motion_lost_s", "motion_missing", "Motion data")):
        points = key == "points_lost_s"
        there = [f for f in files if (getattr(f, key) or 0) >= limits.missing_s and not (points and id(f) in beside) or points and f.silent]
        if there:
            seconds = sum(max(0, getattr(f, key) or 0) for f in there)
            silence = points and seconds < 1 and bool(silent)
            out.add("bad" if seconds >= limits.missing_bad_s or silence else "look", code,
                    f"{what} missing: {'nothing came in ' + _files(len(silent)) if silence else _long(seconds) + ' in ' + _files(len(there))}.", there)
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
    if not counted and telemetry and telemetry["points"] and len(telemetry["points"][1]) == len(rates) and 0 not in rates:
        counted, lost = True, max(telemetry["points"][0] - n / rate for n, rate in zip(telemetry["points"][1], rates))
        if lost >= limits.missing_s and not out.has("points_missing"):
            out.add("bad" if lost >= limits.missing_bad_s else "look", "points_missing", f"Points missing: {_long(lost)}, says the telemetry.")
    if not counted:
        out.add("unknown", "rate", "Whether all points arrived.")
    elif not exact and not out.has("points_missing"):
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
    rates, exact = _rates(files)
    compare(files, rates)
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
    nothing = [f for f in kept if not f.points and (f is not kept[-1] or len(kept) == 1)]  # what the lidar sent then is not there
    came = [(f.seconds, None if f in nothing else f.points_lost_s, f.motion_lost_s) for f in kept if f.seconds and 0 < f.seconds < 600 and not f.jump_s]

    def share(i):
        known = [(x[0], x[i]) for x in came if x[i] is not None] + [(FILE_S, FILE_S)] * (len(nothing) if i == 1 else 0)
        return min(100.0, round(100 * (1 - sum(lost for _, lost in known) / sum(seconds for seconds, _ in known)), 1)) if known else None

    return _result(out, {
        "files": sum(f.bytes is not None for f in kept), "duration_s": round(sum(f.seconds or FILE_S for f in kept), 1), "points": sum(f.points or 0 for f in kept),
        "points_percent": share(1), "motion_percent": share(2), "between_files_s": round(max((f.seconds for f in kept if f.seconds and not f.new), default=0), 1) or None,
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

    found = {"low_voltage": None, "slowed_down": None, "no_link": None, "points": None}  # points: (seconds, [packets of each lidar]), if no line is missing
    try:
        with open(path, encoding="utf-8", errors="replace", newline="") as f:
            rows = [r for r in csv.DictReader(line.replace("\0", "") for line in f) if None not in r and None not in r.values() and number(r, "since_start_s") is not None]
    except (OSError, csv.Error):
        return None
    if not rows:
        return None
    at = [number(r, "since_start_s") for r in rows]
    for key, column, value in (("low_voltage", "low_voltage", 1), ("slowed_down", "slowed_down", 1), ("no_link", "lidar_link", 0)):
        times = [t for t, r in zip(at, rows) if number(r, column) == value]
        if times:
            found[key] = times[0], float(len(times))
    lidar_time = [number(r, "lidar_time_s") for r in rows]
    counts = [[number(r, name) for r in rows[1:]] for name in rows[0] if re.fullmatch(r"lidar\d+_points_packets", name)]
    if len(rows) > 2 and at[0] < 3 and None not in lidar_time and counts and not any(None in c for c in counts) and all(0 <= b - a < 30 for a, b in zip(at, at[1:])):
        found["points"] = lidar_time[-1] - lidar_time[0], [sum(c) for c in counts]
    return found


# --- as a program -------------------------------------------------------------------------------------------------------

def surveys(place):
    """@return (root, [survey]) for a recording's folder, or for a stick with several"""
    from .surveys import FOLDER, Store, Tracker, file_numbers
    place = os.path.abspath(place)
    numbers = file_numbers(place)
    if numbers:
        folder = os.path.basename(place)
        return os.path.dirname(place), [{"name": None, "segments": [{"folder": folder, "first": numbers[0], "last": numbers[-1]}], "watched": "none", "problems": [], "telemetry": None}]
    if not any(FOLDER.match(name) for name in os.listdir(place)):
        return place, []
    return place, Tracker(Store(place), lambda: 0).list(False)["surveys"][::-1]


def check(root, survey, limits=None, progress=None):
    """@param progress is told the share of the files that were read"""
    files, last = [], [s for s in survey["segments"] if s["last"] is not None]
    total = sum(s["last"] - s["first"] + 1 for s in last)
    for file in read(root, last):
        files.append(file)
        if progress and len(files) % 10 == 0:
            progress(len(files) / total)
    path = survey.get("telemetry")
    return judge(files, survey["watched"], survey["problems"], read_telemetry(os.path.join(root, path)) if path else None, limits), files


def job():
    """For the service: one question as JSON comes in, progress and the answer go out, a line each."""
    given = json.load(sys.stdin)
    say = lambda data: print(json.dumps(data), flush=True)  # noqa: E731
    say({"result": check(given["root"], given["survey"], Limits(**given["limits"]), lambda share: say({"share": round(share, 3)}))[0]})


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
        result, files = check(root, survey)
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
