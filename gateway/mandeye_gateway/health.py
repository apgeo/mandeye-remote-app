"""Turns a series of samples into alerts. No input or output and no clock of its own, so it can be checked directly."""
from collections import deque

from .states import STILL, is_busy

MESSAGES = {
    "save_failed": ("critical", "Saving failed. Data is being lost."),
    "no_new_file": ("critical", "Recording, but no new file is being written."),
    "lidar_lost": ("critical", "The lidar sends no data."),
    "lidar_not_found": ("critical", "The lidar is not found. Does it turn? Check its power supply and plug."),
    "lidar_no_power": ("critical", "The lidar has no power. The battery is probably almost empty: charge or change it. If it is full, check the lidar's plug."),
    "lidar_dirty": ("warning", "The lidar reports that its window is dirty or covered."),
    "lidar_hot": ("warning", "The lidar reports that it is too hot."),
    "lidar_voltage": ("critical", "The lidar reports a wrong supply voltage. The battery is probably almost empty: charge or change it."),
    "lidar_fault": ("warning", "The lidar reports a fault."),
    "imu_lost": ("critical", "The lidar sends no motion data."),
    "storage_missing": ("critical", "The disk is missing or cannot be written."),
    "storage_low": ("warning", "Less than {storage_low_min:.0f} minutes of recording left."),
    "storage_very_low": ("critical", "Less than {storage_very_low_min:.0f} minutes of recording left."),
    "storage_slow": ("warning", "The disk is slow. Points may get lost."),
    "points_thinned": ("warning", "Only a part of the points was stored in the last file."),
    "under_voltage": ("warning", "The scanner's supply voltage is too low."),
    "throttled": ("warning", "The scanner's computer has slowed itself down."),
    "hot": ("warning", "The scanner's computer is hot."),
    "stopped_unexpectedly": ("critical", "The recording ended by itself."),
    "controller_restarted": ("warning", "The recording program has restarted."),
    "controller_offline": ("critical", "The recording program does not answer."),
    "limited_status": ("warning", "Original controller software: only its state is known, most checks are off."),
}
RATE_WINDOW_S = 5.0
LINK_WINDOW_S = 120.0
MB = 1024 * 1024
# What Livox lidars report themselves ("HMS codes"). Every other one of the level warning or worse is a "lidar_fault".
DIRTY = 0x0104
FAULTS = {0x0102: "lidar_hot", 0x0103: "lidar_hot", 0x0111: "lidar_hot", 0x0112: "lidar_hot", 0x0114: "lidar_hot", 0x0115: "lidar_hot", 0x0116: "lidar_voltage"}
# what the numbers mean, by Livox's description of the Mid-360
FAULT_TEXT = {
    0x0102: "Its surroundings are rather hot", 0x0103: "Its surroundings are hot", 0x0104: "Its window is dirty or covered", 0x0105: "Its firmware update failed",
    0x0111: "It is hot inside", 0x0112: "It is very hot inside", 0x0113: "Its motion sensor does not work", 0x0114: "Its surroundings are very hot",
    0x0115: "It is too hot and has stopped", 0x0116: "Its supply voltage is wrong", 0x0117: "Its settings are damaged", 0x0118: "A part inside is broken",
    0x0201: "Its mirror is warming up",
    **dict.fromkeys(range(0x0210, 0x021A), "Its mirror does not turn as it should"), 0x021C: "The disk that measures its turning is dirty", 0x0304: "It measures distances wrongly",
    0x0401: "Its network connection was disturbed", 0x0402: "The time from the scanner is missing or jumps", 0x0403: "The time comes in a version that it does not know",
    0x0404: "The time pulse is wrong", 0x0405: "Its clock could not be set", 0x0406: "Its clock is set only roughly",
    0x0407: "The satellite signal for its clock is lost", 0x0408: "The time pulse is lost", 0x0409: "The satellite signal is wrong",
    0x040A: "It gets the time in two ways at once (PTP and gPTP)",
}
WARNING, ERROR = 2, 3
FAULT_HOLD_S = 10.0


def _of_no_concern(fault):
    """The scan module warms up; and the network and the clock (04xx), which are not faults of the lidar"""
    return fault == 0x0201 or fault >> 8 == 0x04


class Rest:
    """Whether the lidar rests, or was woken and does not send data yet. Without a recording that is no fault, and a recording begins only after it."""

    def __init__(self, limits):
        self.limits = limits
        self._rested = False
        self._woken_at = None
        self._known = False  # whether anything was seen before

    def look(self, s, now):
        """Completes the sample: lidar_rest, and the state "waking" """
        if s.resting:
            self._rested, self._woken_at = True, None
        elif s.resting is False and (self._rested or not self._known and s.state == "idle" and s.data_flowing is False):  # or woken before this service began
            self._rested, self._woken_at = False, now
        elif s.state in ("offline", "starting"):
            self._rested, self._woken_at = False, None
        self._known = self._known or s.state != "offline"
        if self._woken_at is not None and (now - self._woken_at >= self.limits.lidar_wake_s or s.data_flowing and not s.begins):
            self._woken_at = None
        s.lidar_rest = "waking" if self._woken_at is not None else "resting" if s.resting else None
        if s.begins and s.resting is not None and (s.lidar_rest or s.data_flowing is False):
            s.state = s.lidar_rest = "waking"


class _Lidar:
    def __init__(self, now):
        self.history = deque()  # (time, points, imu)
        self.points_at = self.imu_at = now  # last increase

    def add(self, now, points, imu):
        if self.history:
            _, p, i = self.history[-1]
            if points is not None and points != p:
                self.points_at = now
            if imu is not None and imu != i:
                self.imu_at = now
        self.history.append((now, points, imu))
        while len(self.history) > 2 and now - self.history[1][0] >= RATE_WINDOW_S:
            self.history.popleft()

    def rate(self, column):
        (t0, *a), (t1, *b) = self.history[0], self.history[-1]
        first, last = a[column], b[column]
        if first is None or last is None or t1 <= t0 or last < first:
            return None
        return round((last - first) / (t1 - t0), 1)


class _Faults:
    """What one lidar reports, made steady: its reports come and go within a second, and only one per second is seen."""

    def __init__(self):
        self.dirty_seen = deque()  # (time, whether)
        self.dirty = False
        self.recent = {}  # id -> [times seen in a row, last seen, level]

    def add(self, now, faults, resting, limits):
        """faults: None when the lidar was asked and did not answer"""
        if resting:  # it does not look through its window then
            self.dirty_seen.clear()
        elif faults is None:
            if self.dirty_seen and now - self.dirty_seen[-1][0] > limits.lidar_dirty_window_s:
                self.dirty = False
        else:
            self.dirty_seen.append((now, any(f == DIRTY and level >= WARNING for f, level in faults)))
            while now - self.dirty_seen[0][0] > limits.lidar_dirty_window_s:
                self.dirty_seen.popleft()
            share = sum(yes for _, yes in self.dirty_seen) / len(self.dirty_seen)
            if now - self.dirty_seen[0][0] >= limits.lidar_dirty_window_s / 2:
                self.dirty = share >= limits.lidar_dirty_share * (0.75 if self.dirty else 1)
        for fault, level in faults or []:
            if fault != DIRTY and level >= WARNING and not _of_no_concern(fault):
                times, seen, _ = self.recent.get(fault, (0, now - 1, level))
                new = now - seen >= 0.9  # a command makes this service look more often than the lidar is asked
                self.recent[fault] = (times + new, now if new else seen, level)
        self.recent = {f: seen for f, seen in self.recent.items() if now - seen[1] < FAULT_HOLD_S}

    def alerts(self):
        """@return {code: (severity, ids)}"""
        found = {"lidar_dirty": (None, [])} if self.dirty else {}
        for fault, (times, _, level) in sorted(self.recent.items()):
            if times >= 2:
                code = FAULTS.get(fault, "lidar_fault")
                before, ids = found.get(code, (None, []))
                found[code] = ("critical" if level >= ERROR else before, ids + [f"{fault:04X}"])
        return found


class Monitor:
    def __init__(self, limits):
        self.limits = limits
        self.alerts = {}  # (code, lidar) -> raised at
        self._notices = {}  # code -> (severity, until)
        self._lidars = {}
        self._faults = {}
        self._details = {}  # (code, lidar) -> more about the alert
        self._previous = None  # last state that was not offline
        self._busy_since = None
        self._offline_since = None
        self._starting_since = self._no_link_since = None
        self._linked = self._voltage_was_low = False
        self._link_losses = deque()
        self._was_online = False
        self._reported_gone = False
        self._last_file = None
        self._last_file_at = None
        self._file_in_recording = False
        self._looked = False
        self._usual_points = None
        self._mb_per_s = None

    def command_accepted(self):
        """A new start by the user: one-time alerts about the previous recording are read."""
        self._notices.clear()

    def _notice(self, code, now, severity=None):
        self._notices[code] = (severity or MESSAGES[code][0], now + self.limits.notice_s)

    def update(self, s, now):
        """@return (raised, cleared) alerts as API objects"""
        active = {}
        self._track_state(s, now, active)
        self._check_start(s, now, active)
        if s.state != "offline":
            if s.limited:
                active["limited_status", None] = None
            self._check_lidars(s, now, active)
            self._check_faults(s, now, active)
        self._check_lidar_power(s, now, active)
        self._check_files(s, now, active)
        self._check_storage(s, active)
        if s.voltage_was_low and not self._voltage_was_low:  # a dip can be shorter than the time between two looks
            self._notice("under_voltage", now)
        self._voltage_was_low = bool(s.voltage_was_low)
        if s.under_voltage:
            active["under_voltage", None] = None
        if s.throttled:
            active["throttled", None] = None
        if s.cpu_temp_c is not None and s.cpu_temp_c >= self.limits.hot_c:
            active["hot", None] = None
        for code, (severity, until) in list(self._notices.items()):
            if now >= until:
                del self._notices[code]
            else:
                active[code, None] = severity
        cleared = [self._describe(key, now) for key in self.alerts if key not in active]
        raised_keys = [key for key, severity in active.items() if key not in self.alerts or severity == "critical" and self._severity(key) != "critical"]
        self.alerts = {key: self.alerts.get(key, (now, None))[0:1] + (severity,) for key, severity in active.items()}
        return [self._describe(key, now) for key in raised_keys], cleared

    def _track_state(self, s, now, active):
        if s.state == "offline":
            if self._offline_since is None:
                self._offline_since = now
            if now - self._offline_since >= self.limits.controller_silent_s:
                active["controller_offline", None] = None
            return
        came_back = self._offline_since is not None and self._was_online
        # "starting" after another state is a restart too quick to be seen as offline
        restarted = self._previous is not None and (
            (s.state == "starting" and self._previous != "starting") or (came_back and is_busy(self._previous) and not is_busy(s.state)))
        if restarted:
            busy = is_busy(self._previous)
            self._notice("controller_restarted", now, "critical" if busy else "warning")
        elif self._previous in ("recording",) + STILL and s.state in ("lidar_error", "storage_error"):
            self._notice("stopped_unexpectedly", now)
        if is_busy(s.state) and s.state != "waking" and self._busy_since is None:
            self._busy_since = now
            self._last_file_at = now
            self._file_in_recording = False
        elif not is_busy(s.state):
            self._busy_since = None
        self._previous, self._offline_since, self._was_online = s.state, None, True

    def _check_start(self, s, now, active):
        """The controller waits for its lidar without an end, and says nothing."""
        if s.state != "starting":
            if s.state != "offline":  # it restarts again and again while something is missing
                self._starting_since = None
            return
        if self._starting_since is None:
            self._starting_since = now
        if s.writable is not False and now - self._starting_since >= self.limits.lidar_start_s:
            active["lidar_not_found", None] = None

    def _check_lidar_power(self, s, now, active):
        """
        With a weak battery the lidar goes off, or starts again and again, long before the computer: that one runs on 5 V made from the
        battery and reports nothing. The port of the lidar shows it, as it does a pulled plug, so the message names both.
        """
        if s.lidar_link is not False:
            self._no_link_since = None
            self._linked = self._linked or bool(s.lidar_link)
        elif self._no_link_since is None:
            self._no_link_since = now
            if self._linked:
                self._link_losses.append(now)
        while self._link_losses and now - self._link_losses[0] > LINK_WINDOW_S:
            self._link_losses.popleft()
        silent = [key for key in active if key[0] in ("lidar_lost", "lidar_not_found", "imu_lost")]
        waiting = s.state in ("starting", "offline") or s.lidar_rest is not None and self._linked  # its silence tells nothing
        off = self._no_link_since is not None and (now - self._no_link_since >= self.limits.lidar_link_s if waiting else bool(silent))
        again_and_again = len(self._link_losses) >= self.limits.lidar_link_losses and (waiting or bool(silent))
        if off or again_and_again:  # a lidar that works elsewhere than at this port does not count
            for key in silent:
                del active[key]
            active["lidar_no_power", None] = None

    def _check_faults(self, s, now, active):
        self._faults = {lidar.serial: self._faults.get(lidar.serial, _Faults()) for lidar in s.lidars}
        self._details = {}
        for serial, faults in self._faults.items():
            faults.add(now, next(x.faults for x in s.lidars if x.serial == serial), s.lidar_rest is not None, self.limits)
            for code, (severity, ids) in faults.alerts().items():
                key = code, serial if len(s.lidars) > 1 else None
                active[key] = severity
                self._details[key] = ", ".join(ids) or None

    def _check_lidars(self, s, now, active):
        if s.state == "starting" or s.lidar_rest:
            self._lidars.clear()
            return
        if s.state == "lidar_error":
            active["lidar_lost", None] = None
        for lidar in s.lidars:
            track = self._lidars.setdefault(lidar.serial, _Lidar(now))
            track.add(now, lidar.points, lidar.imu)
            name = lidar.serial if len(s.lidars) > 1 else None
            if lidar.points is not None and now - track.points_at >= self.limits.sensor_silent_s:
                active["lidar_lost", name] = None
            if lidar.imu is not None and now - track.imu_at >= self.limits.sensor_silent_s:
                active["imu_lost", name] = None
        if s.data_flowing is False and not any(code == "lidar_lost" for code, _ in active):
            active["lidar_lost", None] = None

    def _check_files(self, s, now, active):
        if s.save_errors_consecutive:
            active["save_failed", None] = None
        if s.last_file and s.last_file != self._last_file:
            # Only between two files of one continuous recording: a still scan has 30 s in one file.
            between = now - self._last_file_at if self._last_file_at is not None else 0
            if s.state == "recording" and self._file_in_recording and between > 2:
                points, usual = s.last_file_points, self._usual_points
                # A file written while the lidar was silent says nothing about how fast the disk fills.
                normal = points is None or (points > 0 and points >= 0.9 * (usual or 0))
                if normal and s.last_file_mb and s.last_file_mb > 0:
                    self._mb_per_s = 1.25 * s.last_file_mb / between  # motion data and status files add about a quarter
                self._usual_points = s.last_file_points or self._usual_points
            self._file_in_recording = s.state == "recording" and self._last_file_at is not None
            self._last_file, self._last_file_at = s.last_file, now
            if self._looked and (s.decimation or 1) > 1:  # the controller does so with more than 4 million points in one file
                self._notice("points_thinned", now)
        self._looked = self._looked or s.state != "offline"
        if s.state == "recording" and not s.limited and self._busy_since is not None and self._last_file_at is not None:
            if now - self._last_file_at >= self.limits.no_new_file_s:
                active["no_new_file", None] = None
        if is_busy(s.state):
            slow = self._busy_since is not None and (s.save_seconds or 0) >= self.limits.save_slow_s and self._last_file_at > self._busy_since
            waiting = s.state == "recording" and s.buffer_points and self._usual_points and \
                s.buffer_points > self.limits.buffer_factor * self._usual_points
            if slow or waiting:
                active["storage_slow", None] = None

    def minutes_left(self, s):
        if s.free_bytes is None:
            return None
        return round(s.free_bytes / MB / (self._mb_per_s or self.limits.default_mb_per_s) / 60, 1)

    def _check_storage(self, s, active):
        if s.writable is False or s.state == "storage_error":
            active["storage_missing", None] = None
            return
        left = self.minutes_left(s)
        if left is not None and left < self.limits.storage_very_low_min:
            active["storage_very_low", None] = None
        elif left is not None and left < self.limits.storage_low_min:
            active["storage_low", None] = None

    def _severity(self, key):
        return self.alerts[key][1] or MESSAGES[key[0]][0]

    def _describe(self, key, now):
        code, lidar = key
        raised, severity = self.alerts.get(key, (now, None))
        default, text = MESSAGES[code]
        return {"code": code, "severity": severity or default, "message": text.format(**vars(self.limits)),
                "since_s": round(now - raised, 1), "lidar": lidar, "detail": self._details.get(key)}

    def alert_list(self, now):
        found = [self._describe(key, now) for key in self.alerts]
        return sorted(found, key=lambda a: (a["severity"] != "critical", a["since_s"]))

    def health(self, s, now):
        severities = {a["severity"] for a in self.alert_list(now)}
        for level in ("critical", "warning"):
            if level in severities:
                return level
        return "unknown" if s.state in ("starting", "offline") else "ok"

    def lidar_list(self, s, now):
        out = []
        for lidar in s.lidars:
            track = self._lidars.get(lidar.serial)
            silent = self.limits.sensor_silent_s
            out.append({
                "serial": lidar.serial, "model": lidar.model,
                "points_ok": None if not track or lidar.points is None else now - track.points_at < silent,
                "imu_ok": None if not track or lidar.imu is None else now - track.imu_at < silent,
                "point_packets_per_s": track.rate(0) if track else None,
                "imu_packets_per_s": track.rate(1) if track else None, "temp_c": lidar.temp_c})
        return out

    def last_file_age(self, now):
        return None if self._last_file is None or self._last_file_at is None else round(now - self._last_file_at, 1)
