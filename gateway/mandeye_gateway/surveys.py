"""List of surveys: names and times for the files the controller records. Never touches the recorded files.

The list is kept beside the recordings in two files that are written in turn. A power cut or a pulled stick can
damage only the one being written; the other still holds the state before.
"""
import json
import os
import re
import uuid
import zlib
from datetime import datetime, timezone

SLOTS = ("mandeye_surveys.a.json", "mandeye_surveys.b.json")
FOLDER = re.compile(r"^(continousScanning|stopScans)_\d+$")  # sic, as the controller writes it
LAZ = re.compile(r"^lidar(\d+)\.laz$")


def utc(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def file_numbers(folder):
    """Numbers of the point files in a folder, sorted. A folder that cannot be read counts as empty."""
    try:
        with os.scandir(folder) as entries:
            return sorted(int(m.group(1)) for m in (LAZ.match(e.name) for e in entries) if m)
    except OSError:
        return []


def last_number(folders):
    """The controller numbers continuous and still scans together, so look at both folders."""
    return max((n for f in folders if f for n in file_numbers(f)[-1:]), default=-1)


class Store:
    def __init__(self, root):
        self.root = root
        self.sequence = 0
        self.surveys = []
        self.device = None
        self.saved = True

    def _device(self):
        try:
            return os.stat(self.root).st_dev
        except OSError:
            return None

    def load(self):
        self.device = self._device()
        best = None
        for slot in SLOTS:
            try:
                with open(os.path.join(self.root, slot), encoding="utf-8") as f:
                    data = json.load(f)
                body = json.dumps(data["surveys"], sort_keys=True)
                if data["check"] == zlib.crc32(body.encode()) and (best is None or data["sequence"] > best["sequence"]):
                    best = data
            except (OSError, ValueError, KeyError, TypeError):
                continue
        self.sequence = best["sequence"] if best else 0
        self.surveys = best["surveys"] if best else []
        self.saved = True

    def changed_disk(self):
        """True after the stick was swapped, removed or put back."""
        return self._device() != self.device

    def save(self):
        """@return False if the list could not be written; it is then kept in memory only"""
        self.sequence += 1
        body = json.dumps(self.surveys, sort_keys=True)
        data = {"sequence": self.sequence, "check": zlib.crc32(body.encode()), "surveys": self.surveys}
        try:
            path = os.path.join(self.root, SLOTS[self.sequence % 2])
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            self.saved = True
        except OSError:
            self.sequence -= 1  # keeps the good file untouched at the next attempt
            self.saved = False
        return self.saved


class Tracker:
    """Follows the controller and writes down which files belong to which recording."""

    def __init__(self, store, wall):
        self.store = store
        self.wall = wall  # clock for the times in the list
        self.active = None
        self.started = None  # monotonic
        self.expected = None  # (name, phone_time, until) from a command
        self._gone_since = self._back_at = None
        store.load()
        self._close_left_over = True

    def expect(self, name, phone_time, now):
        self.expected = (name or None, phone_time, now + 15)

    def forget(self):
        self.expected = None

    @staticmethod
    def _folder(sample, kind):
        path = sample.folders.get(kind)
        return os.path.basename(path) if path else None

    def _numbers_after(self, sample, first, kind):
        folder = sample.folders.get(kind)
        return [n for n in file_numbers(folder) if n >= first] if folder else []

    def update(self, sample, now):
        """Call about once per second, not in the event loop: it reads the disk."""
        if self.store.changed_disk():
            self.active, self._close_left_over = None, True
            self.store.load()
        kind = {"recording": "continuous", "still_countdown": "still", "still_recording": "still"}.get(sample.state)
        if sample.state == "saving":
            return
        if self._close_left_over and sample.state != "offline":
            self._take_over(sample, kind, now)
        if self.active and kind == self.active["kind"]:
            self._continue(sample, kind)
            self._gone_since = self._back_at = None
        elif self.active and sample.state in ("offline", "starting"):
            # The controller may come back by itself and go on recording: wait before closing.
            self._gone_since = now if self._gone_since is None else self._gone_since
            self._back_at = None
            if now - self._gone_since > 600:
                self._close(sample)
        elif self.active:
            # with autostart, a restarted controller is idle for a moment before it goes on recording
            self._back_at = now if self._back_at is None else self._back_at
            if self._gone_since is None or now - self._back_at >= 3:
                self._close(sample)
        if kind and not self.active and self._folder(sample, kind):
            self._open(sample, kind, now)
        if not self.store.saved:
            self.store.save()  # the disk may be writable again

    def _take_over(self, sample, kind, now):
        """After a restart of the gateway: go on with the survey if the controller has been recording all the time."""
        self._close_left_over = False
        left = next((s for s in self.store.surveys if s.get("active")), None)
        if left is None:
            return
        self.active = left
        if kind == left["kind"] and left["segments"][-1]["folder"] == self._folder(sample, kind):
            self.started = now - max(0.0, self.wall() - _parse(left["started_at"]))
        else:
            left["interrupted"] = True
            self._close(sample)

    def _open(self, sample, kind, now):
        name = phone_time = None
        if self.expected and now <= self.expected[2]:
            name, phone_time, _ = self.expected
        self.expected = None
        self.active = {
            "id": uuid.uuid4().hex[:12], "name": name, "kind": kind, "started_at": utc(self.wall()), "ended_at": None,
            "phone_started_at": phone_time, "duration_s": None, "active": True, "interrupted": False,
            "segments": [{"folder": self._folder(sample, kind), "first": last_number(sample.folders.values()) + 1, "last": None}]}
        self.started = now
        self._gone_since = self._back_at = None
        self.store.surveys.append(self.active)
        self.store.save()

    def _continue(self, sample, kind):
        folder = self._folder(sample, kind)
        if folder and folder != self.active["segments"][-1]["folder"]:
            self._finish_segment()
            self.active["segments"].append({"folder": folder, "first": 0, "last": None})
            self.active["interrupted"] = True
            self.store.save()

    def _finish_segment(self):
        segment = self.active["segments"][-1]
        numbers = [n for n in file_numbers(os.path.join(self.store.root, segment["folder"])) if n >= segment["first"]]
        segment["last"] = numbers[-1] if numbers else None

    def _close(self, sample):
        self._finish_segment()
        # a restart that recorded nothing leaves an empty segment
        self.active["segments"] = [s for s in self.active["segments"] if s["last"] is not None] or self.active["segments"][:1]
        self.active["ended_at"] = utc(self.wall())
        self.active["duration_s"] = round(max(0.0, self.wall() - _parse(self.active["started_at"])), 1)
        self.active["active"] = False
        if sample.state in ("lidar_error", "storage_error") or self._gone_since is not None:
            self.active["interrupted"] = True
        self.active = self.started = self._gone_since = self._back_at = None
        self.store.save()

    def rename(self, survey_id, name):
        """@return the survey, or None if there is no such survey"""
        survey = next((s for s in self.store.surveys if s["id"] == survey_id), None)
        if survey is None:
            survey = next((s for s in self._unlisted() if s["id"] == survey_id), None)
            if survey is None:
                return None
            self.store.surveys.append(survey)
        survey["name"] = name.strip() or None
        self.store.save()
        return self._with_sizes(survey, {})

    def _unlisted(self):
        """Recordings made before the gateway was installed or while it was not running."""
        covered = {}
        for survey in self.store.surveys:
            for s in survey["segments"]:
                last = s["last"] if s["last"] is not None else (float("inf") if survey["active"] else s["first"] - 1)
                covered.setdefault(s["folder"], []).append((s["first"], last))
        found = []
        try:
            folders = sorted(n for n in os.listdir(self.store.root) if FOLDER.match(n))
        except OSError:
            return found
        for folder in folders:
            run = []
            free = [n for n in file_numbers(os.path.join(self.store.root, folder))
                    if not any(a <= n <= b for a, b in covered.get(folder, []))]
            for n in free + [None]:
                if run and (n is None or n != run[-1] + 1):
                    found.append(self._from_files(folder, run[0], run[-1]))
                    run = []
                if n is not None:
                    run.append(n)
        return found

    def _from_files(self, folder, first, last):
        def written(n):
            try:
                return os.stat(os.path.join(self.store.root, folder, f"lidar{n:04d}.laz")).st_mtime
            except OSError:
                return None
        start, end = written(first), written(last)
        return {"id": f"{folder}-{first}", "name": None, "kind": "still" if folder.startswith("stop") else "continuous",
                "started_at": utc(start) if start else None, "ended_at": utc(end) if end else None, "phone_started_at": None,
                "duration_s": round(end - start, 1) if start and end and end >= start else None,
                "active": False, "interrupted": False, "segments": [{"folder": folder, "first": first, "last": last}]}

    def _with_sizes(self, survey, cache):
        files = size = 0
        for s in survey["segments"]:
            if s["folder"] not in cache:
                cache[s["folder"]] = _sizes(os.path.join(self.store.root, s["folder"]))
            for n, (is_laz, length) in cache[s["folder"]]:
                if n >= s["first"] and (s["last"] is None and survey["active"] or s["last"] is not None and n <= s["last"]):
                    files += is_laz
                    size += length
        return {**survey, "files": files, "bytes": size}

    def list(self, writable):
        cache = {}
        surveys = [self._with_sizes(s, cache) for s in self.store.surveys + self._unlisted()]
        surveys.sort(key=lambda s: (s["active"], s["started_at"] or ""), reverse=True)
        available = os.path.isdir(self.store.root)
        return {"available": available, "writable": bool(writable and self.store.saved and available), "surveys": surveys}


def _parse(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def _sizes(folder):
    out = []
    try:
        with os.scandir(folder) as entries:
            for e in entries:
                m = re.match(r"^\D+(\d+)\.\w+$", e.name)
                if m:
                    try:
                        out.append((int(m.group(1)), (e.name.endswith(".laz"), e.stat().st_size)))
                    except OSError:
                        pass
    except OSError:
        pass
    return out
