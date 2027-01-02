"""Joins controller, health rules and survey list, once per second."""
import asyncio
import logging
import os
import re
import time
from datetime import datetime, timezone

from . import API_VERSION, __version__, buzzer, media, stats, stick, system
from .checking import RECORDING, Checking
from .health import Monitor, Rest
from .journal import Journal, Refused
from .sample import Sample
from .states import STILL, STILL_TOTAL_S, is_busy
from .surveys import Store, Tracker, inside
from .switches import Switches
from .methods import Methods
from .telemetry import Telemetry

log = logging.getLogger("mandeye_gateway")
TICK_S = 1.0
DISK_TIMEOUT_S = 5.0
FLUSH_TIMEOUT_S = 60.0
SWITCHING_OFF_S = 60.0  # after this, it has not worked
REJECTED = {
    "starting": ("starting", "The scanner is still starting."),
    "lidar_error": ("lidar_error", "The lidar does not work."),
    "storage_error": ("storage_error", "The disk is missing or cannot be written."),
    "offline": ("offline", "The recording program does not answer."),
}
# states that prove that a command was carried out; short ones may be missed, so the following ones count too
PROOF = {"start": ("waking", "recording"), "stop": ("saving", "idle"), "still": ("waking",) + STILL + ("saving",)}


class Service:
    def __init__(self, config, controller):
        self.config = config
        self.controller = controller
        self.monitor = Monitor(config.limits)
        self.rest = Rest(config.limits)
        self.tracker = None
        self.sample = Sample()
        self.listeners = set()
        self._flushed = False
        self._flush_task = None
        self._command_lock = asyncio.Lock()
        self._buzzer_lock = asyncio.Lock()
        self._disk_call = None
        self._disk = (None, None, None)
        self._recording_files = None  # (first file seen, files, points)
        self._listed = (None, {})  # survey and its files, for copying
        self.copies = 0  # files that are being sent
        self.receiving = set()  # pictures and voice notes that are just arriving
        self.switches = Switches(config.switches, {"statistics": config.statistics.allowed, "logs": config.logs.allowed})
        self.journal = Journal(config.logs, [config.token])
        self._statistics = stats.Statistics(config)
        self.methods = Methods(config.switches, config.map.program)
        self.telemetry = Telemetry(config, signal=self._statistics.station)
        self.checking = Checking(self._may_record)
        self._off_at = None
        self._alerts = []  # as of the tick before
        self._sent = (None, 0.0)
        self._task = None

    async def open(self):
        await self.controller.open()
        self.tracker = await asyncio.to_thread(lambda: Tracker(Store(self.config.recordings), time.time, self.config.notes))
        self.tracker.wants_telemetry = self.telemetry.wanted
        await self.tick()
        self._task = asyncio.create_task(self._run())

    async def close(self):
        self._task.cancel()
        self.checking.close()
        await self.telemetry.close()
        await self.controller.close()

    async def _run(self):
        while True:
            await asyncio.sleep(TICK_S)
            try:
                await self.tick()
            except Exception:  # the service must go on; the recording does not depend on it
                log.exception("tick failed")

    async def _on_disk(self, function, *args):
        """Runs one disk call at a time. A hanging stick must not block the service. @return None when busy or late"""
        if self._disk_call and not self._disk_call.done():
            return None
        self._disk_call = asyncio.ensure_future(asyncio.to_thread(function, *args))
        try:
            return await asyncio.wait_for(asyncio.shield(self._disk_call), DISK_TIMEOUT_S)
        except asyncio.TimeoutError:
            log.warning("the disk does not answer")
            return None

    def _look_at_disk(self, sample, now):
        disk = system.disk(self.config.recordings, self.config.recordings_must_be_mounted)
        sample.writable = disk[0]
        self.tracker.update(sample, now)
        self.tracker.watch(self._alerts, now)
        return disk

    async def tick(self):
        sample, power = await asyncio.gather(self.controller.read(), asyncio.to_thread(system.power, self.config.throttled_file))
        sample.under_voltage, sample.throttled, sample.voltage_was_low = power
        sample.cpu_temp_c = system.temperature(self.config.temperature_file)
        sample.lidar_link = system.link(self.config.lidar_link_file)
        now = time.monotonic()
        self.rest.look(sample, now)
        disk = await self._on_disk(self._look_at_disk, sample, now)
        if disk is not None:
            self._disk = disk
        sample.writable, sample.free_bytes, sample.total_bytes = self._disk
        self._count_files(sample)
        was = self.sample.state, self.sample.lidar_rest
        self.sample = sample
        raised, cleared = self.monitor.update(sample, now)
        self._alerts = self.monitor.alert_list(now)
        self._keep_flushed(sample)
        for alert in raised:
            log.warning("alert %s: %s%s%s", alert["code"], alert["message"], f" ({alert['lidar']})" if alert["lidar"] else "", f" [{alert['detail']}]" if alert["detail"] else "")
            self._send("alert", alert)
        for alert in cleared:
            log.info("cleared %s", alert["code"])
            self._send("cleared", alert)
        if raised or cleared or was != (sample.state, sample.lidar_rest) or now - self._sent[1] >= 1.9:
            self._sent = (None, now)
            self._send("status", self.status())
        try:
            self.telemetry.look(sample, self.tracker.active, self.tracker.started, now)  # last: the alerts come first
        except Exception:  # a mistake there must not reach the watching
            log.exception("telemetry failed")
            self.telemetry.failed()

    def _count_files(self, sample):
        active = self.tracker.active
        if active is None:
            self._recording_files = None
            return
        if self._recording_files is None or self._recording_files[0] != active["id"]:
            self._recording_files = [active["id"], self.sample.last_file, 0, 0]
        count = self._recording_files
        if sample.last_file and sample.last_file != count[1]:
            count[1] = sample.last_file
            count[2] += 1
            count[3] += sample.last_file_points or 0

    def _keep_flushed(self, sample):
        if is_busy(sample.state) or sample.state in ("starting", "offline") or self.receiving or self.telemetry.waiting:
            self._flushed = False
        elif not self._flushed and (self._flush_task is None or self._flush_task.done()):
            async def flush():
                self._flushed = await asyncio.to_thread(system.flush, self.config.recordings)
            self._flush_task = asyncio.create_task(flush())

    def _send(self, kind, data):
        for queue in list(self.listeners):
            if queue.full():  # a slow phone gets the newest, not the oldest
                queue.get_nowait()
            queue.put_nowait((kind, data))

    # --- what the interface returns -------------------------------------------------------------------------------

    def info(self):
        c = self.controller.capabilities or {}
        return {"api": API_VERSION, "gateway_version": __version__, "name": self.config.scanner_name, "demo": False,
                "controller": {"version": c.get("version"), "hash": c.get("hash"), "hardware": c.get("hardware"),
                               "lidar_sdk": None},
                "features": self.controller.features, "lidar_rest_after_s": c.get("lidar_rest_after_s"),
                "can": [name for name, yes in (("copy", self.config.copies.allowed), ("media", self.config.notes.media), ("power-off", self._can_power_off()), ("wake", self._can_wake()), ("way", True),
                                                ("statistics", True), ("logs", self.journal.there()), ("check", True), ("telemetry", True), ("map-method", self.methods.can_choose()), ("files", True), ("buzzer", self._can_buzz())) if yes]}

    def status(self):
        s, now = self.sample, time.monotonic()
        alerts = self.monitor.alert_list(now)
        lost = any(a["code"] == "save_failed" for a in alerts)
        still_there = s.state in ("idle", "lidar_error") and s.writable is True or s.state == "storage_error"
        return {
            "state": s.state, "health": self.monitor.health(s, now), "alerts": alerts, "recording": self._recording(now),
            "storage": {"writable": s.writable, "free_bytes": s.free_bytes, "total_bytes": s.total_bytes,
                        "minutes_left": self.monitor.minutes_left(s)},
            "lidars": self.monitor.lidar_list(s, now), "lidar_rest": s.lidar_rest,
            "system": {"cpu_temp_c": s.cpu_temp_c, "mem_available_mb": s.mem_available_mb, "mem_total_mb": s.mem_total_mb,
                       "under_voltage": s.under_voltage, "throttled": s.throttled,
                       "time": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")},
            "safe_to_power_off": bool(still_there and self._flushed and not self.receiving and not self.telemetry.waiting and not lost and not s.limited),
            "limited": s.limited}

    def _recording(self, now):
        active = self.tracker.active
        if active is None or self.tracker.started is None:
            return None
        elapsed = round(now - self.tracker.started, 1)
        known = not self.sample.limited and self._recording_files is not None
        age = self.monitor.last_file_age(now) if known and self._recording_files[2] else None
        return {"kind": active["kind"], "elapsed_s": elapsed,
                "remaining_s": round(max(0.0, STILL_TOTAL_S - elapsed), 1) if active["kind"] == "still" else None,
                "survey_id": active["id"], "survey_name": active["name"],
                "files": self._recording_files[2] if known else None, "points": self._recording_files[3] if known else None,
                "last_file_age_s": age}

    def _result(self, reason=None, message=None):
        return {"result": "rejected" if reason else "accepted", "state": self.sample.state, "reason": reason, "message": message}

    async def command(self, name, details=None, phone_time=None):
        async with self._command_lock:
            state = self.sample.state
            if self._off_at is not None and time.monotonic() - self._off_at < SWITCHING_OFF_S:
                return self._result("switching_off", "The scanner is being switched off.")
            if state in REJECTED:
                return self._result(*REJECTED[state])
            if name == "stop" and state == "waking":
                return self._result("not_recording", "The lidar is just waking up. Stop works as soon as the recording has begun.")
            if name == "stop" and state != "recording":
                return self._result("not_recording", "No continuous recording is running.")
            if name != "stop" and state != "idle":
                return self._result("not_idle", "A recording is already running.")
            if name != "stop":
                self.tracker.expect(details or {}, phone_time, time.monotonic(), 15 + self.config.limits.lidar_wake_s)
            try:
                accepted = await self.controller.command(name)
                deadline = time.monotonic() + 5
                while (accepted is not False or name == "stop") and time.monotonic() < deadline:
                    await self.tick()
                    if self.sample.state in PROOF[name]:
                        if name != "stop":
                            self.monitor.command_accepted()
                        return self._result()
                    await asyncio.sleep(0.2)
                    if name == "stop" and self.sample.state == "recording":
                        await self.controller.command(name)  # the controller refuses it while a recording is just starting
            except Exception as e:  # any failure here means: not known to be carried out
                log.warning("command %s failed: %r", name, e)
            self.tracker.forget()
            try:
                await self.tick()
            except Exception:  # the answer matters more
                log.exception("tick failed")
            return self._result("no_reaction", "The scanner did not react to the command.")

    def _can_buzz(self):
        return "buzzer-settings" in self.controller.features

    async def buzzer(self, wanted=None):
        """
        How the recorder beeps. wanted: what to change, for every phone. It counts at once, also during a recording.
        @return (settings, None) or (None, (status, code, message))
        """
        if not self._can_buzz():
            return None, (409, "not_possible", "The recorder on this scanner has no settings for its beeps, or it does not answer.")
        async with self._buzzer_lock:
            try:
                if wanted:
                    refused = await self._change_buzzer(wanted)
                    if refused:
                        return None, refused
                return await self.controller.buzzer(), None
            except Exception as e:  # any failure of the recorder
                log.warning("buzzer: %r", e)
                return None, (503, "no_reaction", "The recorder does not answer.")

    async def _change_buzzer(self, wanted):
        if self.sample.writable is not True:
            return 503, "not_saved", "The USB stick is missing or cannot be written, so nothing has changed."
        try:
            deadline = time.monotonic() + DISK_TIMEOUT_S
            while not await self._on_disk(buzzer.write, self.config.recordings, wanted):  # the disk is asked one thing at a time
                if time.monotonic() > deadline:
                    return 503, "disk_silent", "The USB stick does not answer."
                await asyncio.sleep(0.1)
        except buzzer.Unreadable:
            return 409, "bad_file", f"The file {buzzer.FILE} on the USB stick has a mistake in it. Correct or remove it on a computer first. Nothing has changed."
        except OSError as e:
            log.warning("buzzer settings not written: %r", e)
            return 503, "not_saved", "The scanner could not store it, so nothing has changed."
        self._flushed = False
        if await self.controller.command("buzzer") is not True:
            return 503, "not_applied", "It is stored, but the recorder did not take it over. It counts from the next start of the scanner."
        return None

    def _can_wake(self):
        return "lidar-rest" in self.controller.features

    async def wake(self):
        """Wakes a resting lidar without a recording, for example to look at its view. It rests again after the usual time."""
        async with self._command_lock:
            state = self.sample.state
            if not self._can_wake():
                return self._result("not_possible", "This scanner does not let its lidar rest.")
            if state in REJECTED:
                return self._result(*REJECTED[state])
            if state != "idle":  # it is awake
                return self._result()
            try:
                if await self.controller.command("wake"):
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        await self.tick()
                        if self.sample.lidar_rest != "resting":
                            return self._result()
                        await asyncio.sleep(0.2)
            except Exception as e:
                log.warning("waking the lidar failed: %r", e)
            return self._result("no_reaction", "The scanner did not react to the command.")

    def _can_power_off(self):
        path = self.config.power_off_file
        return bool(path) and os.path.isdir(os.path.dirname(path))

    async def power_off(self, anyway=False):
        """anyway: also when it is not known whether everything is saved. Never while something is being recorded."""
        async with self._command_lock:
            if not self._can_power_off():
                return self._result("not_possible", "This scanner cannot be switched off from the app.")
            await self.tick()
            state = self.sample.state
            if is_busy(state):
                return self._result("not_idle", "The scanner is still recording or saving. Stop first.")
            if not anyway and state in ("starting", "offline"):
                return self._result(*REJECTED[state])
            if not anyway and self.copies:
                return self._result("copying", "Files are being copied to a phone.")
            if not anyway and self.receiving:
                return self._result("copying", "Pictures or voice notes are just arriving.")
            if self.sample.writable is not False:
                try:
                    saved = await asyncio.wait_for(asyncio.to_thread(system.flush, self.config.recordings), FLUSH_TIMEOUT_S)
                except asyncio.TimeoutError:
                    saved = False
                if not saved and not anyway:
                    return self._result("not_saved", "The USB stick did not confirm that everything is written.")
                await self.tick()  # that took a while, and the scanner has buttons of its own
                if is_busy(self.sample.state):
                    return self._result("not_idle", "A recording was started meanwhile. Stop first.")
            if not await asyncio.to_thread(system.power_off, self.config.power_off_file):
                return self._result("no_reaction", "The scanner did not react to the command.")
            log.info("switching off, asked by the app")
            self._off_at = time.monotonic()
            return self._result()

    # --- looking after the scanner --------------------------------------------------------------------------------

    def switch(self, name, on):
        """@return why this may not be changed, or None. OSError: it holds only until this service starts again"""
        if self.switches.state(name) == "never":
            return "not_allowed", "This is forbidden in the settings of the scanner itself."
        if not on and name == "statistics":
            self._statistics.forget()
        self.switches.set(name, on)
        return None

    async def statistics(self, phone):
        """Reads now, because somebody looks at it. Nothing here goes on afterwards."""
        found = await self._statistics.read(phone, self.journal if self.switches.state("logs") == "on" else None)
        s = self.sample
        clock = {"lidar_ms": None if s.clock_off_s is None else round(s.clock_off_s * 1000, 1), **(found["clock"] or {"network_ns": None, "network_ppb": None, "network_steady": None})}
        found["cpu"] = {**found["cpu"], "temp_c": s.cpu_temp_c}
        found["stick"] = {**found["stick"], "free_bytes": s.free_bytes, "total_bytes": s.total_bytes}
        return {**found, "clock": clock, "lidars": stats.lidars(s, self.monitor.lidar_list(s, time.monotonic()))}

    def _records(self):
        """Not while it starts: a scanner that finds no lidar stays so, and then its log matters most."""
        return bool(is_busy(self.sample.state) or self.tracker.active)

    async def log_starts(self, gone):
        starts, limited = await self.journal.starts(gone, self._records)
        return {"starts": starts, "limited": limited}

    async def logs(self, part, start, warnings, gone):
        return await self.journal.part(part, start, warnings, gone, self._records)

    async def lidar_events(self, start, gone):
        interface = re.fullmatch(r"/sys/class/net/([\w.-]+)/carrier", self.config.lidar_link_file)
        return await self.journal.about_lidar(start, interface[1] if interface else "eth0", gone, self._records)

    async def telemetry_state(self):
        try:
            there = await self._on_disk_or_wait(self.telemetry.sizes)
        except TimeoutError:
            there = None
        return self.telemetry.state(there)

    async def check(self, survey_id, again=False):
        """@param again: not what it found before  @return how far the check of a recording is, or what it found"""
        if self._may_record():
            raise RECORDING
        survey = await self._on_disk_or_wait(self.tracker.one, survey_id)
        if survey is None:
            raise Refused(404, "not_found", "There is no such survey.")
        device = self.tracker.store.device
        question = {"root": self.config.recordings, "device": device, "limits": vars(self.config.check), "survey": {k: survey[k] for k in ("id", "segments", "watched", "problems", "telemetry")}}
        return await self.checking.ask((survey_id, device), question, again)

    # --- copying recordings -----------------------------------------------------------------------------------------

    def copy_refused(self):
        """@return why no file may be sent now, or None. Asked again and again while one is being sent"""
        if not self.config.copies.allowed:
            return "not_allowed", "Copying is switched off on this scanner."
        if not self.config.copies.while_recording and self._may_record():
            return "recording", "Files are copied only while nothing is being recorded."
        return None

    async def stick_folder(self, path, begin):
        """Also during a recording: it is no more work than the list of surveys. @return None if there is no such folder, "no_stick" without a stick"""
        return await self._on_disk_or_wait(self._on_stick, stick.folder, path, begin)

    async def stick_file(self, path):
        return await self._on_disk_or_wait(self._on_stick, stick.file, path)

    def _on_stick(self, look, *args):
        root = self.config.recordings
        if not os.path.isdir(root) or self.config.recordings_must_be_mounted and not os.path.ismount(os.path.realpath(root)):
            return "no_stick"  # without it, the folder is on the SD card
        return look(root, *args)

    def _may_record(self):
        """Also when the controller is silent since a recording: that may still go on."""
        return bool(is_busy(self.sample.state) or self.sample.state == "starting" or self.tracker.active)

    async def files(self, survey_id):
        """@return {path: bytes}, or None if there is no such survey"""
        found = await self._on_disk_or_wait(self.tracker.files, survey_id)
        self._listed = (survey_id, found or {})
        return found

    async def open_file(self, survey_id, path):
        """Only what is in the list of the survey can be asked for. @return an open file, or None"""
        if self._listed[0] != survey_id:
            await self.files(survey_id)
        size = self._listed[1].get(path)
        if size is None:
            return None

        def look():
            if not inside(self.config.recordings, path):
                return None
            try:
                f = open(os.open(os.path.join(self.config.recordings, path), os.O_RDONLY | os.O_NOFOLLOW), "rb", buffering=0)
            except OSError:
                return None
            if os.fstat(f.fileno()).st_size == size:
                return f
            f.close()  # another stick with the same folder
            return None

        file = await asyncio.wait_for(asyncio.to_thread(look), DISK_TIMEOUT_S)
        if file is None:
            self._listed = (None, {})
        return file

    async def surveys(self):
        return await self._on_disk_or_wait(self.tracker.list, self.sample.writable)

    async def describe(self, survey_id, details, *expected):
        return await self._on_disk_or_wait(self.tracker.describe, survey_id, details, *expected)

    async def mark(self, survey_id, mark_id, values):
        return await self._on_disk_or_wait(self.tracker.mark, survey_id, mark_id, values)

    async def unmark(self, survey_id, mark_id):
        return await self._on_disk_or_wait(self.tracker.unmark, survey_id, mark_id)

    # --- pictures and voice notes -----------------------------------------------------------------------------------

    def media_refused(self):
        """@return why no picture or voice note is taken now, or None. Asked again and again while one is arriving"""
        if not self.config.notes.media:
            return "not_allowed", "Pictures and voice notes are switched off on this scanner."
        if not self.config.notes.media_while_recording and self._may_record():
            return "recording", "Pictures and voice notes are taken only while nothing is being recorded."
        return None

    async def media_place(self, survey_id, mark_id, name, size):
        """@return path below the root, None (no such mark), "full" (the mark) or "no_room" (the stick)"""
        free = self.sample.free_bytes
        if free is not None and free < size + self.config.notes.media_reserve_mb * 1e6:
            return "no_room"
        return await self._on_disk_or_wait(self.tracker.media_place, survey_id, mark_id, name)

    async def attach(self, survey_id, mark_id, path, size):
        self._flushed = False
        return await self._on_disk_or_wait(self.tracker.attach, survey_id, mark_id, media.entry(path, size))

    async def detach(self, survey_id, mark_id, name):
        return await self._on_disk_or_wait(self.tracker.detach, survey_id, mark_id, name)

    async def _on_disk_or_wait(self, function, *args):
        """For requests: wait for a running disk call instead of giving up."""
        end = time.monotonic() + DISK_TIMEOUT_S
        while self._disk_call and not self._disk_call.done():
            if time.monotonic() > end:
                raise TimeoutError
            await asyncio.sleep(0.02)
        result = await self._on_disk(lambda: (function(*args),))
        if result is None:
            raise TimeoutError
        return result[0]
