"""Runs check.py for the app: a process of its own with the lowest priority, that is ended as soon as a recording begins or nobody waits any more."""
import asyncio
import json
import logging
import os
import pathlib
import sys
import time
from collections import OrderedDict

from .journal import QUIET, Refused

log = logging.getLogger("mandeye_gateway")
LEFT_S = 15.0  # the app asks every second
LOOK_S = 0.5
KEPT = 20  # results, in memory only
RECORDING = Refused(409, "recording", "A recording is checked only while nothing is being recorded.")
FAILED = Refused(503, "failed", "This recording could not be checked. Is the USB stick still there?")


class _Job:
    def __init__(self, key):
        self.key, self.share, self.asked, self.refused, self.task = key, 0.0, time.monotonic(), None, None


class Checking:
    def __init__(self, records, command=(*QUIET, sys.executable, "-m", "mandeye_gateway.check", "--job")):
        """@param records says whether something is being recorded"""
        self._records, self._command = records, command
        self._results = OrderedDict()
        self._job = None

    def runs(self, key):
        return bool(self._job and self._job.key == key and not self._job.task.done())

    async def ask(self, key, question):
        """@return the result, or how far it is"""
        if self._records():
            raise RECORDING
        if key in self._results:
            return {"state": "done", "share": 1, **self._results[key]}
        job = self._job
        if job and not job.task.done():
            if job.key != key:
                raise Refused(503, "busy", "Another recording is being checked. Try again in a moment.")
            job.asked = time.monotonic()
        elif job and job.key == key and job.refused:  # said once, then it may be tried again
            self._job = None
            raise job.refused
        else:
            job = self._job = _Job(key)
            job.task = asyncio.create_task(self._run(job, question))
        return {"state": "running", "share": round(job.share, 3)}

    async def _run(self, job, question):
        process = None
        try:
            package = str(pathlib.Path(__file__).parents[1])
            process = await asyncio.create_subprocess_exec(*self._command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=2 ** 20,
                                                           env={**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [package, os.environ.get("PYTHONPATH")])), "PYTHONDONTWRITEBYTECODE": "1"})
            process.stdin.write(json.dumps(question).encode())
            process.stdin.close()
            line = asyncio.ensure_future(process.stdout.readline())
            while True:
                await asyncio.wait({line}, timeout=LOOK_S)
                if self._records():
                    job.refused = RECORDING
                    return
                if time.monotonic() - job.asked > LEFT_S:
                    return
                if not line.done():
                    continue
                said = json.loads(line.result() or "null")
                if said is None:
                    raise ValueError("it ended without a result")
                if "result" in said:
                    self._results[job.key] = said["result"]
                    while len(self._results) > KEPT:
                        self._results.popitem(last=False)
                    return
                job.share = said["share"]
                line = asyncio.ensure_future(process.stdout.readline())
        except (OSError, ValueError) as e:
            log.warning("a recording could not be checked: %s", e)
            job.refused = FAILED
        finally:
            if process:
                if process.returncode is None:
                    try:
                        process.kill()
                    except ProcessLookupError:
                        pass
                await process.wait()  # with a stick that hangs this may take long, and until then no other check begins

    def close(self):
        if self._job:
            self._job.task.cancel()
