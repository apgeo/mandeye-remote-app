"""List of surveys: names and times for the files the controller records. Never touches the recorded files.

The list is kept beside the recordings in two files that are written in turn. A power cut or a pulled stick can
damage only the one being written; the other still holds the state before.
"""
import json
import logging
import os
import re
import uuid
import zlib
from datetime import datetime, timezone

from . import media, notes
from .media import inside

log = logging.getLogger("mandeye_gateway")

SLOTS = ("mandeye_surveys.a.json", "mandeye_surveys.b.json")
FOLDER = re.compile(r"^(continousScanning|stopScans)_\d+$")  # sic, as the controller writes it
LAZ = re.compile(r"^lidar(\d+)\.laz$")
DETAILS = ("name", "project", "team", "note")
ONE_TIME = ("stopped_unexpectedly", "points_thinned", "controller_restarted")
SAVE_PROBLEMS_S = 10  # a loose cable must not make the stick busy with the list


def new_fields():
    """What lists written by older versions lack."""
    return {"project": None, "team": None, "note": None, "marks": [], "problems": [], "notes_files": [], "watched": "none", "telemetry": None}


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
        self.surveys = [{**new_fields(), **s} for s in best["surveys"]] if best else []
        for survey in self.surveys:
            survey["marks"] = [{**m, "media": m.get("media", [])} for m in survey["marks"]]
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
            whole = json.dumps(data, ensure_ascii=False).encode()  # before the file is opened, because that empties it
            path = os.path.join(self.root, SLOTS[self.sequence % 2])
            with open(path, "wb") as f:
                f.write(whole)
                f.flush()
                os.fsync(f.fileno())
            self.saved = True
        except (OSError, ValueError):
            self.sequence -= 1  # keeps the good file untouched at the next attempt
            self.saved = False
        return self.saved


class Tracker:
    """Follows the controller and writes down which files belong to which recording."""

    def __init__(self, store, wall, settings=None):
        self.store = store
        self.settings = settings  # config.Notes; None: no files with notes
        self.wall = wall  # clock for the times in the list
        self.active = None
        self._to_delete = []  # pictures and voice notes
        self.started = None  # monotonic
        self.expected = None  # (details, phone_time, until) from a command
        self.wants_telemetry = lambda: False  # asked when a recording begins
        self._closed = None  # (survey, when), for problems that are noticed with the end of a recording
        self._problems_saved_at = None  # None: nothing to save
        self._gone_since = self._back_at = None
        store.load()
        self._close_left_over = True

    def expect(self, details, phone_time, now, seconds=15):
        self.expected = (details, phone_time, now + seconds)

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
            self.active, self._close_left_over, self._to_delete = None, True, []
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
        self._delete([])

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
            # It ended with its last file, not now: the scanner may have been off for days.
            numbers = file_numbers(os.path.join(self.store.root, left["segments"][-1]["folder"]))
            begin = _parse(left["started_at"])
            end = self._written(left["segments"][-1]["folder"], numbers[-1]) if numbers else begin
            self._close(sample, end if begin <= end <= self.wall() else begin)
            self._closed = None  # what is wrong now has nothing to do with it

    def _open(self, sample, kind, now):
        details, phone_time = {}, None
        if self.expected and now <= self.expected[2]:
            details, phone_time, _ = self.expected
        self.expected = None
        self.active = {
            **new_fields(), "id": uuid.uuid4().hex[:12], "name": None, **details, "kind": kind, "started_at": utc(self.wall()), "ended_at": None,
            "phone_started_at": phone_time, "duration_s": None, "active": True, "interrupted": False,
            "watched": "limited" if sample.limited else "full",
            "segments": [{"folder": self._folder(sample, kind), "first": last_number(sample.folders.values()) + 1, "last": None}]}
        if self.settings and self.wants_telemetry():
            self.active["telemetry"] = notes.telemetry_path(self.active, self.settings.folder)
        self.started = now
        self._gone_since = self._back_at = None
        self.store.surveys.append(self.active)
        self.store.save()

    def _continue(self, sample, kind):
        if sample.limited:
            self.active["watched"] = "limited"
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

    def _close(self, sample, end=None):
        end = self.wall() if end is None else end
        self._finish_segment()
        # a restart that recorded nothing leaves an empty segment
        self.active["segments"] = [s for s in self.active["segments"] if s["last"] is not None] or self.active["segments"][:1]
        self.active["ended_at"] = utc(end)
        self.active["duration_s"] = round(max(0.0, end - _parse(self.active["started_at"])), 1)
        self.active["active"] = False
        for problem in self.active["problems"]:
            if problem["lasted_s"] is None:
                problem["lasted_s"] = round(max(0.0, self.active["duration_s"] - problem["at_s"]), 1)
        if sample.state in ("lidar_error", "storage_error") or self._gone_since is not None:
            self.active["interrupted"] = True
        closed = self.active
        self._closed = (closed, self.wall())
        self.active = self.started = self._gone_since = self._back_at = None
        self._save(closed)

    def _save(self, survey):
        """The list, and the notes of this survey as files if there is anything in them."""
        s = self.settings
        if s and s.formats and not survey["active"] and (survey["notes_files"] or survey["marks"] or any(survey[d] for d in DETAILS)):
            try:
                survey["notes_files"] = notes.write(self.store.root, s.folder, s.formats, survey, s.page)
            except (OSError, ValueError) as e:  # the list is what counts
                log.warning("notes not written: %s", e)
        self.store.save()

    def watch(self, alerts, now):
        """Writes down what went wrong during a recording. alerts: all present ones. Call after update()."""
        survey = self.active
        if survey is None and self._closed and self.wall() - self._closed[1] < 3:
            survey = self._closed[0]
        if survey is None:
            return
        at = max(0.0, self.wall() - _parse(survey["started_at"]))
        present = {(a["code"], a["lidar"]): a for a in alerts if a["code"] != "limited_status"}
        changed = False
        if survey["active"]:
            for problem in survey["problems"]:
                if problem["lasted_s"] is None and (problem["code"], problem["lidar"]) not in present:
                    problem["lasted_s"] = round(max(0.0, at - problem["at_s"]), 1)
                    changed = True
                elif problem["lasted_s"] is None and problem["severity"] != "critical" and present[problem["code"], problem["lidar"]]["severity"] == "critical":
                    problem["severity"] = "critical"  # it got worse
                    changed = True
        known = {(p["code"], p["lidar"]) for p in survey["problems"] if p["lasted_s"] is None}
        for key, a in present.items():
            # An older one-time alert is about the recording before; a condition such as low voltage still counts.
            old = a["code"] in ONE_TIME and a["since_s"] > at + 1
            again = any((p["code"], p["lidar"]) == key for p in survey["problems"]) and not survey["active"]
            if key in known or old or again or len(survey["problems"]) >= (self.settings.max_problems if self.settings else 200):
                continue
            began = round(max(0.0, at - a["since_s"]), 1)
            if not survey["active"] and began > survey["duration_s"] + 1.5:
                continue  # for example the stick was pulled after the recording
            survey["problems"].append({"code": a["code"], "severity": a["severity"], "lidar": a["lidar"], "at_s": began,
                                       "lasted_s": None if survey["active"] else 0.0})
            changed = True
        if changed and self._problems_saved_at is None:
            self._problems_saved_at = now
        if self._problems_saved_at is not None and (now - self._problems_saved_at >= SAVE_PROBLEMS_S or not survey["active"]):
            self._problems_saved_at = None
            self._save(survey)

    def _find(self, survey_id):
        """@return the survey, now in the list even if it was only found on the disk; None if there is no such survey"""
        survey = next((s for s in self.store.surveys if s["id"] == survey_id), None)
        if survey is None:
            survey = next((s for s in self._unlisted() if s["id"] == survey_id), None)
            if survey is not None:
                self.store.surveys.append(survey)
        return survey

    def _file_at(self, survey, at_s):
        """Folder and number of the file that holds this moment, from the times at which the files were finished."""
        if at_s is None or not survey["started_at"]:
            return None, None
        when = _parse(survey["started_at"]) + at_s
        folder = number = None
        for s in survey["segments"]:
            folder, number = s["folder"], s["first"]
            for n in file_numbers(os.path.join(self.store.root, folder)):
                if n < s["first"] or s["last"] is not None and n > s["last"]:
                    continue
                if self._written(folder, n) >= when:
                    return folder, n
                number = n if s["last"] is not None else n + 1
        return folder, number

    def mark(self, survey_id, mark_id, values):
        """Adds or changes a mark. The phone may send the same one again. @return the survey, None, or "full" """
        survey = self._find(survey_id)
        if survey is None:
            return None
        old = next((m for m in survey["marks"] if m["id"] == mark_id), None)
        if old is None and len(survey["marks"]) >= (self.settings.max_marks if self.settings else 2000):
            return "full"
        folder, number = self._file_at(survey, values["at_s"])
        mark = {"id": mark_id, **values, "folder": folder, "file": number, "media": old["media"] if old else []}
        survey["marks"] = sorted([m for m in survey["marks"] if m is not old] + [mark], key=lambda m: m["at_s"] or 0)
        self._save(survey)
        return self._with_sizes(survey, {})

    def unmark(self, survey_id, mark_id):
        survey = self._find(survey_id)
        if survey is None:
            return None
        gone = [x for m in survey["marks"] if m["id"] == mark_id for x in m["media"]]
        survey["marks"] = [m for m in survey["marks"] if m["id"] != mark_id]
        self._save(survey)
        self._delete(gone)
        return self._with_sizes(survey, {})

    def _marked(self, survey_id, mark_id):
        """@return survey and mark, or (None, None). Looks only at surveys in the list, because the others have no marks"""
        found = ((s, m) for s in self.store.surveys if s["id"] == survey_id for m in s["marks"] if m["id"] == mark_id)
        return next(found, (None, None))

    def media_place(self, survey_id, mark_id, name):
        """@return where a picture or voice note of this mark belongs, below the root; None if there is no such mark, or "full" """
        survey, mark = self._marked(survey_id, mark_id)
        if mark is None:
            return None
        old = next((x["path"] for x in mark["media"] if x["name"] == name), None)
        if old is None and len(mark["media"]) >= self.settings.max_media:
            return "full"
        if old and media.ours(self.store.root, self.settings.folder, old):
            return old
        return f"{self.settings.folder}/{notes.base(survey)}/media/{name}"

    def attach(self, survey_id, mark_id, entry):
        """The file is there already. @return the survey, or None if there is no such mark (any more)"""
        survey, mark = self._marked(survey_id, mark_id)
        if mark is None:
            self._delete([entry])
            return None
        mark["media"] = sorted([x for x in mark["media"] if x["name"] != entry["name"]] + [entry], key=lambda x: x["name"])
        self._save(survey)
        return self._with_sizes(survey, {})

    def detach(self, survey_id, mark_id, name):
        """Removes a picture or voice note. One that is gone already is no fault. @return the survey, or None if there is no such mark"""
        survey, mark = self._marked(survey_id, mark_id)
        if mark is None:
            return None
        gone = [x for x in mark["media"] if x["name"] == name]
        mark["media"] = [x for x in mark["media"] if x["name"] != name]
        self._save(survey)
        self._delete(gone)
        return self._with_sizes(survey, {})

    def _delete(self, gone):
        """Later, if the list cannot be written now: on the stick it still names them."""
        self._to_delete += gone
        if not self.store.saved or not self._to_delete:
            return
        named = {x["path"] for s in self.store.surveys for m in s["marks"] for x in m["media"]}  # one may have been sent again
        gone, self._to_delete = [x for x in self._to_delete if x["path"] not in named], []
        for x in gone:
            if media.ours(self.store.root, self.settings.folder, x["path"]):
                try:
                    os.unlink(os.path.join(self.store.root, x["path"]))
                except OSError as e:
                    log.warning("not deleted: %s", e)

    def describe(self, survey_id, details, *expected):
        """Changes name, project, team or note.
        @param expected at most one: the name that is to be replaced. The wanted one is fine, too: a phone repeats itself when the answer was lost
        @return the survey, None if there is no such survey, or "renamed" when it has another name: then nothing is changed"""
        survey = self._find(survey_id)
        if survey is None:
            return None
        if expected and survey["name"] not in (*expected, details.get("name", *expected)):
            return "renamed"
        survey.update(details)
        self._save(survey)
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

    def _written(self, folder, n):
        try:
            return os.stat(os.path.join(self.store.root, folder, f"lidar{n:04d}.laz")).st_mtime
        except OSError:
            return 0

    def _from_files(self, folder, first, last):
        start, end = self._written(folder, first), self._written(folder, last)
        return {**new_fields(), "id": f"{folder}-{first}", "name": None, "kind": "still" if folder.startswith("stop") else "continuous",
                "started_at": utc(start) if start else None, "ended_at": utc(end) if end else None, "phone_started_at": None,
                "duration_s": round(end - start, 1) if start and end and end >= start else None,
                "active": False, "interrupted": False, "segments": [{"folder": folder, "first": first, "last": last}]}

    def _with_sizes(self, survey, cache):
        files = size = empty = missing = 0
        for s in survey["segments"]:
            if s["folder"] not in cache:
                cache[s["folder"]] = _sizes(os.path.join(self.store.root, s["folder"]))
            found = 0
            for n, name, length in cache[s["folder"]]:
                is_laz = name.endswith(".laz")
                if n >= s["first"] and (s["last"] is None and survey["active"] or s["last"] is not None and n <= s["last"]):
                    found += is_laz
                    empty += is_laz and not length
                    size += length
            files += found
            if s["last"] is not None:
                missing += max(0, s["last"] - s["first"] + 1 - found)
        return {**survey, "files": files, "bytes": size, "empty_files": empty, "missing_files": missing}

    def one(self, survey_id):
        """@return the survey, also one that was only found on the disk, or None"""
        return next((s for s in self.store.surveys + self._unlisted() if s["id"] == survey_id), None)

    def files(self, survey_id):
        """@return {path below the root: bytes} of everything that belongs to a survey; None if there is no such survey"""
        survey = self.one(survey_id)
        if survey is None:
            return None
        found = {}
        for s in survey["segments"]:
            if s["last"] is not None and inside(self.store.root, s["folder"]):
                found.update({f"{s['folder']}/{name}": length for n, name, length in sorted(_sizes(os.path.join(self.store.root, s["folder"])))
                              if s["first"] <= n <= s["last"]})
        for path in survey["notes_files"] + [x["path"] for m in survey["marks"] for x in m["media"]] + ([survey["telemetry"]] if survey.get("telemetry") else []):
            if not inside(self.store.root, path):
                continue
            try:
                found[path] = os.stat(os.path.join(self.store.root, path)).st_size
            except OSError:
                pass
        return found

    def list(self, writable):
        cache = {}
        surveys = [self._with_sizes(s, cache) for s in self.store.surveys + self._unlisted()]
        surveys.sort(key=lambda s: (s["active"], s["started_at"] or ""), reverse=True)
        available = os.path.isdir(self.store.root)
        return {"available": available, "writable": bool(writable and self.store.saved and available), "surveys": surveys}


def _parse(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def _sizes(folder):
    """@return [(number, name, bytes)] of all files with a number, points and others"""
    out = []
    try:
        with os.scandir(folder) as entries:
            for e in entries:
                m = re.match(r"^\D+(\d+)\.\w+$", e.name)
                if m:
                    try:
                        out.append((int(m.group(1)), e.name, e.stat().st_size))
                    except OSError:
                        pass
    except OSError:
        pass
    return out
