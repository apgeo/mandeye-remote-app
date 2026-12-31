"""One line per second about the scanner while it is recording, for those who want to know later where something went wrong.

Off as delivered, and then nothing here reads or writes anything. The files are beside the notes, never in the folder of a recording, because
HDMapping reads every .csv there as motion data. Nearly all values are those that the service has anyway. Lines are written in batches by a
thread; a slow stick only makes them wait in memory, and one that is getting full ends them.
"""
import asyncio
import csv
import io
import logging
import os
import re
import time
from datetime import datetime, timezone

from . import notes
from .media import inside
from .stats import cores

log = logging.getLogger("mandeye_gateway")
MODES = ("off", "next", "always")
FILES = ("always", "next", "now")  # now: the recording that "next" was meant for is running
LINE_S = 0.9  # the service looks once per second, and more often while it waits for the recorder
MOST_WAITING = 900  # lines; 15 minutes of a stick that does not answer
COLUMNS = ("time_utc", "lidar_time_s", "since_start_s", "part", "file", "state")
OF_LIDAR = ("points_packets", "motion_packets", "silent_s", "temp_c", "faults")
MORE = ("clocks_apart_ms", "points_waiting", "last_save_s", "thinning", "save_errors", "cpu_percent", "cpu_temp_c", "memory_free_mb", "stick_free_mb",
        "low_voltage", "slowed_down", "lidar_link", "wifi_dbm")
FILE = re.compile(r"lidar(\d+)\.laz$")


def columns(lidars):
    return [*COLUMNS, *(f"lidar{i + 1}_{name}" for i in range(lidars) for name in OF_LIDAR), *MORE]


def _say(value, digits=1):
    return "" if value is None else int(value) if isinstance(value, bool) else round(value, digits) if isinstance(value, float) else value


class _Run:
    """The telemetry of one recording"""

    def __init__(self, survey, now):
        self.id, self.path = survey["id"], survey["telemetry"]
        self.rows, self.over, self.task = [], False, None
        self.line_at = self.written_at = now - 1
        self.names = None  # of the columns, as soon as the first lines are written
        self.lidars = {}  # serial -> [points, motion, silent since]
        self.order = []  # of their serials in the columns; one that comes later has no column
        self.busy = None  # counters of the processor
        self.device = self.others = None  # the stick, and bytes in the other files


class Telemetry:
    def __init__(self, config, proc="/proc", signal=None):
        """@param signal gives the WiFi signal of a phone. It may take a moment"""
        self.config, self.settings, self.proc, self._signal = config, config.telemetry, proc, signal
        self.phone = None  # address of the one that listens
        self.stopped = None
        self._wifi = None
        self._run = None
        self._seen = None  # id of the recording that was running a second ago
        self._mode = next((m for m in FILES if config.switches and os.path.exists(self._file(m))), "off")

    # --- the switch ---------------------------------------------------------------------------------------------------

    def _file(self, mode):
        return os.path.join(self.config.switches, "telemetry-" + mode)

    @property
    def mode(self):
        return "never" if not self.settings.allowed else "next" if self._mode == "now" else self._mode

    def _keep(self, mode):
        """An empty file with a telling name, so that nothing can be damaged in it. OSError: it counts, but only until this service starts again"""
        self._mode = mode
        if not self.config.switches:
            return
        if mode != "off":
            with open(self._file(mode), "w"):
                pass
        for other in FILES:
            if other != mode and os.path.exists(self._file(other)):
                os.unlink(self._file(other))

    def set(self, mode):
        """@return why this may not be changed, or None"""
        if not self.settings.allowed:
            return "not_allowed", "This is forbidden in the settings of the scanner itself."
        if mode == "off" and self._run:
            self._end()
        if mode != self._mode:  # "next" while the one it was meant for is running: the following one too
            self._keep(mode)
        return None

    def wanted(self):
        """For a recording that is just beginning"""
        return self.settings.allowed and self._mode in ("next", "always")

    # --- once per second ----------------------------------------------------------------------------------------------

    def look(self, sample, survey, started, now):
        """Never waits for anything. @param survey the running one, or None"""
        begins = survey is not None and survey["id"] != self._seen
        self._seen = survey and survey["id"]
        if self._mode == "off" and self._run is None or not self.settings.allowed:
            return
        run = self._run
        if run and (survey is None or survey["id"] != run.id):
            self._end()
            if self._mode == "now":
                self._forget_now()
            run = None
        if run and run.over and not self.stopped and not self.writing:  # switched off meanwhile, and perhaps on again
            run = self._run = None
        if survey is None or not survey.get("telemetry") or survey["telemetry"] != notes.telemetry_path(survey, self.config.notes.folder):
            if self._mode == "now" and sample.state != "offline":  # this service was started again, and that recording is over
                self._forget_now()
            return
        if run is None:
            if self._mode == "off" or self._mode == "next" and not begins:  # chosen during a recording: the following one is meant
                return
            if self._mode == "next":
                try:
                    self._keep("now")
                except OSError as e:
                    log.warning("the switch of the telemetry could not be stored: %s", e)
            self.stopped = None
            run = self._run = _Run(survey, now)
        if run.over or now - run.line_at < LINE_S:
            return
        free = sample.free_bytes
        if free is not None and free < self.config.notes.media_reserve_mb * 1e6:
            return self._stop(run, "stick_full")
        run.rows.append(self._row(run, sample, survey, started, now))
        del run.rows[:-MOST_WAITING]
        run.line_at = now
        if now - run.written_at >= self.settings.every_s and sample.writable:
            run.written_at = now
            self._begin_writing(run)

    def _forget_now(self):
        try:
            self._keep("off")
        except OSError as e:
            log.warning("the switch of the telemetry could not be stored: %s", e)

    def _row(self, run, s, survey, started, now):
        row = {"time_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"), "lidar_time_s": _say(s.lidar_time_s, 3),
               "since_start_s": round(now - started, 1), "part": len(survey["segments"]), "file": _number_of_file(s, survey["segments"][-1]), "state": s.state}
        for lidar in s.lidars:
            before = run.lidars.get(lidar.serial)
            grown = [None if before is None or a is None or b is None or a < b else a - b for a, b in zip((lidar.points, lidar.imu), before or (None, None))]
            since = now if before is None or grown[0] != 0 else before[2]
            run.lidars[lidar.serial] = [lidar.points, lidar.imu, since]
            row[lidar.serial] = [*map(_say, grown), None if lidar.points is None else round(now - since, 1), _say(lidar.temp_c), None if lidar.faults is None else "+".join(f"{f:04X}" for f, _ in lidar.faults)]
        busy, old = cores(self.proc).get("cpu"), run.busy
        run.busy = busy
        row.update({
            "clocks_apart_ms": None if s.clock_off_s is None or s.clock_off_s > 3600 else round(s.clock_off_s * 1000, 1), "points_waiting": s.buffer_points, "last_save_s": _say(s.save_seconds, 2),
            "thinning": s.decimation, "save_errors": s.save_errors_total, "cpu_percent": round(100 * (busy[0] - old[0]) / (busy[1] - old[1])) if busy and old and busy[1] > old[1] else None,
            "cpu_temp_c": s.cpu_temp_c, "memory_free_mb": s.mem_available_mb, "stick_free_mb": None if s.free_bytes is None else s.free_bytes // 1_000_000,
            "low_voltage": _say(s.under_voltage), "slowed_down": _say(s.throttled), "lidar_link": _say(s.lidar_link), "wifi_dbm": self._wifi if self.phone else None})
        return row

    # --- writing ------------------------------------------------------------------------------------------------------

    @property
    def writing(self):
        """Lines of a recording that is over are still on their way to the stick."""
        return bool(self._run and self._run.over and self._run.task and not self._run.task.done())

    @property
    def waiting(self):
        """There are lines that are not on the stick yet."""
        return bool(self._run and (self._run.rows or self._run.task and not self._run.task.done()))

    def _begin_writing(self, run):
        if run.rows and (run.task is None or run.task.done()):
            run.task = asyncio.create_task(self._drain(run))

    def _end(self):
        self._run.over = True
        self._begin_writing(self._run)
        if self._run.task is None or self._run.task.done():
            self._run = None

    def _stop(self, run, why):
        log.warning("telemetry ends: %s. The recording goes on", why)
        self.stopped = why
        run.over = True
        if why == "stick_full":
            self._begin_writing(run)
        else:
            run.rows = []

    def failed(self):
        if self._run:
            self._stop(self._run, "not_written")
        else:
            self._mode = "off"

    async def _drain(self, run):
        try:
            while run.rows:
                rows, run.rows = run.rows, []
                full = await asyncio.to_thread(self._write, run, rows)
                if full:
                    self._stop(run, "limit")
                if not run.over:
                    break
        except (OSError, ValueError) as e:
            log.warning("telemetry was not written: %s", e)
            self._stop(run, "not_written")

    def _write(self, run, rows):
        """In a thread. @return whether this file alone is more than all may be"""
        root = self.config.recordings
        device = os.stat(root).st_dev
        if run.device not in (None, device) or not notes.TELEMETRY.fullmatch(os.path.basename(run.path)) or not inside(root, run.path):
            raise OSError("this is another stick")
        run.device = device
        path = os.path.join(root, run.path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if run.others is None:
            run.others = self._make_room(run.path)
        with open(os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o644), "r+b", buffering=0) as f:
            size = f.seek(0, os.SEEK_END)
            begin = b""
            if size and run.names is None:  # this service was started again
                f.seek(0)
                run.names = f.read(4096).split(b"\n")[0].decode(errors="replace").strip().split(",")
                f.seek(size - 1)
                begin = b"" if f.read(1) == b"\n" else b"\n"
            out = io.StringIO()
            w = csv.writer(out, lineterminator="\n")
            if run.names is None or run.names[:len(COLUMNS)] != list(COLUMNS):
                run.names = columns(max([1, *(sum(isinstance(v, list) for v in row.values()) for row in rows)]))
                w.writerow(run.names)
            run.order += sorted({k for row in rows for k, v in row.items() if isinstance(v, list)} - set(run.order))
            for row in rows:
                given = {**row, **{f"lidar{i + 1}_{name}": v for i, serial in enumerate(run.order) for name, v in zip(OF_LIDAR, row.get(serial, ()))}}
                w.writerow([given.get(name) for name in run.names])  # None becomes nothing
            data = begin + out.getvalue().encode()
            if f.write(data) != len(data):
                raise OSError("the stick took only a part of it")
            os.fsync(f.fileno())
            size = f.seek(0, os.SEEK_END)
        most = self.settings.most_mb * 1e6
        if run.others + size > most:
            run.others = self._make_room(run.path, size)
        if self._signal and self.phone:
            self._wifi = (self._signal(self.phone) or {}).get("signal_dbm")
        return size > most

    def _all(self):
        """@return [(changed, name, bytes)], oldest first"""
        try:
            with os.scandir(os.path.join(self.config.recordings, self.config.notes.folder)) as entries:
                return sorted((e.stat(follow_symlinks=False).st_mtime, e.name, e.stat(follow_symlinks=False).st_size) for e in entries if notes.TELEMETRY.fullmatch(e.name) and e.is_file(follow_symlinks=False))
        except OSError:
            return []

    def _make_room(self, keep, size=0):
        """Removes the oldest of these files, and only these. @return bytes in the others that stay"""
        others = [x for x in self._all() if x[1] != os.path.basename(keep)]
        total = sum(x[2] for x in others)
        for _, name, length in others:
            if total + size <= self.settings.most_mb * 1e6:
                break
            os.unlink(os.path.join(self.config.recordings, self.config.notes.folder, name))
            total -= length
            log.info("removed the oldest telemetry, because there is more than %g MB of it", self.settings.most_mb)
        return total

    # --- for the app --------------------------------------------------------------------------------------------------

    def state(self, there=None):
        """@param there from sizes(), or None when the stick does not answer"""
        run = self._run
        return {"mode": self.mode, "writing": bool(run and not run.over), "stopped": self.stopped, "files": there and there[0], "bytes": there and there[1], "most_bytes": round(self.settings.most_mb * 1e6)}

    def sizes(self):
        found = self._all()
        return len(found), sum(x[2] for x in found)

    async def close(self):
        """The service ends; the recording may go on, and then the next service goes on with the file."""
        if self._run:
            self._end()
            if self._run and self._run.task:
                await asyncio.wait({self._run.task}, timeout=3)


def _number_of_file(sample, segment):
    """The point file that is being filled. While one is being saved this is a second or two uncertain; the lidar's time is exact."""
    last = FILE.search(sample.last_file or "")
    here = last and os.path.basename(os.path.dirname(sample.last_file)) == segment["folder"] and int(last[1]) >= segment["first"]
    return f"{int(last[1]) + 1 if here else segment['first']:04d}"
