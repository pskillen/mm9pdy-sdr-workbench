"""The analysis lane: one worker process at a time, at most one queued job per run.

The worker is a child process (`python -I -m workbench.analysis.worker`) in its own process group, so a crash or a
kill is a `job` status and never takes the server down. The lane, not the worker, points `run.json` at the new
revision (`--no-point`), so there is a single `run.json` writer.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from threading import Condition, Event, Thread

from workbench.analysis import revs
from workbench.server.ws import Hub
from workbench.store.runs import RunRef, RunStore

_PROGRESS_INTERVAL = 0.25
_STDERR_TAIL = 400
_FAILED = "The analysis stopped unexpectedly. Try Re-analyse."
_STALLED = "The analysis took too long and was stopped. Try Re-analyse."
_STALL_SECONDS = 180  # no progress line for this long: the worker is hung
_WORKER = [b"-I", b"-m", b"workbench.analysis.worker"]


@dataclass
class Job:
    ref: RunRef
    provisional: bool = False
    threshold_db: float = 10.0
    upto_bytes: int | None = None
    only: str | None = None  # re-run just this analyser (a built-in or one of the project's own)
    tests_only: bool = False  # carry the current revision's analyser results forward and re-run only the tests

    @property
    def run(self) -> str:
        return f"{self.ref.project}/{self.ref.id}"


class AnalysisLane:
    def __init__(
        self,
        store: RunStore,
        hub: Hub,
        *,
        plugin_memory_bytes: int | None = None,
        voice_decoders: dict | None = None,
        mesh_keys: dict | None = None,
    ):
        self.store = store
        self.voice_decoders = dict(voice_decoders or {})  # the config's decoders block, read once at server start
        self.mesh_keys = dict(mesh_keys or {})
        self.plugin_memory_bytes = plugin_memory_bytes
        self.hub = hub
        self._cond = Condition()
        self._queue: deque[Job] = deque()
        self._active: Job | None = None
        self._process: subprocess.Popen | None = None
        self._closed = False
        self._thread: Thread | None = None

    def _reap_orphans(self) -> None:
        """Kill analysis workers of this data dir left running by a server that was killed."""
        root = os.fsencode(str(self.store.root))
        for entry in os.scandir("/proc"):
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            try:
                argv = Path(f"/proc/{pid}/cmdline").read_bytes().rstrip(b"\0").split(b"\0")
                if argv[1:4] == _WORKER and argv[4].startswith(root) and os.getpgid(pid) == pid:
                    os.killpg(pid, signal.SIGKILL)
            except (OSError, IndexError):
                continue

    def start(self) -> None:
        self._reap_orphans()
        self._thread = Thread(target=self._loop, name="analysis-lane", daemon=True)
        self._thread.start()
        self._publish(None)

    def shutdown(self) -> None:
        with self._cond:
            self._closed = True
            self._queue.clear()
            process = self._process
            self._cond.notify_all()
        if process is not None:
            _kill(process)
        if self._thread is not None:
            self._thread.join(timeout=10)

    def request(
        self,
        ref: RunRef,
        *,
        now: bool = False,
        threshold_db: float = 10.0,
        only: str | None = None,
        tests_only: bool = False,
    ) -> Job:
        """Queue an analysis. A second request for a run that is already waiting replaces the waiting one, except that
        a tests-only request never replaces a waiting full analysis (that one runs the tests too)."""
        upto = None
        if now and not tests_only:
            size = self.store.path(ref, "iq.u8").stat().st_size
            upto = size - size % 2
        job = Job(ref, provisional=now and not tests_only, threshold_db=threshold_db, upto_bytes=upto, only=only)
        job.tests_only = tests_only
        with self._cond:
            if self._closed:
                raise RuntimeError("The analysis lane is stopped")
            if tests_only:
                waiting = next((item for item in self._queue if item.ref == ref), None)
                if waiting is not None:
                    return waiting
            self._queue = deque(waiting for waiting in self._queue if waiting.ref != ref)
            self._queue.append(job)
            self._cond.notify()
        self._publish("queued", job)
        return job

    def retest(self, ref: RunRef) -> Job:
        """Queue a tests-only pass over the run's current revision: new revision, same analyser results. The run
        engine calls this after an input step; the page calls it after a project's test changed."""
        return self.request(ref, tests_only=True)

    def is_busy(self, ref: RunRef) -> bool:
        """Whether an analysis of this run is running or waiting."""
        with self._cond:
            return (self._active is not None and self._active.ref == ref) or any(job.ref == ref for job in self._queue)

    def _loop(self) -> None:
        while True:
            with self._cond:
                while not self._queue and not self._closed:
                    self._cond.wait()
                if self._closed:
                    return
                job = self._queue.popleft()
                self._active = job
            try:
                self._run(job)
            except Exception as error:  # noqa: BLE001 - a bad run must not stop the lane
                self._publish("error", job, error=f"The analysis could not run: {error}")
            finally:
                with self._cond:
                    self._active = None
                    self._process = None

    def _run(self, job: Job) -> None:
        run_dir = job.ref.dir
        rev = revs.next_rev(run_dir)
        argv = [
            sys.executable,
            "-I",
            "-m",
            "workbench.analysis.worker",
            str(run_dir),
            "--rev",
            str(rev),
            "--threshold-db",
            str(job.threshold_db),
            "--no-point",
            "--data-dir",
            str(self.store.root.parent),
        ]
        if job.tests_only:
            argv += ["--tests-only"]
        if job.only:
            argv += ["--only", job.only]
        if job.upto_bytes is not None:
            argv += ["--upto-bytes", str(job.upto_bytes)]
        if self.plugin_memory_bytes:
            argv += ["--plugin-memory-bytes", str(self.plugin_memory_bytes)]
        if self.voice_decoders:
            argv += ["--decoders", json.dumps(self.voice_decoders)]
        if self.mesh_keys:
            argv += ["--mesh-keys", json.dumps(self.mesh_keys)]
        self._publish("running", job, phase="detect", frac=0.0)
        stderr_file = tempfile.TemporaryFile("w+")  # noqa: SIM115 - a file, so a chatty worker can never fill a pipe
        process = subprocess.Popen(argv, start_new_session=True, stdout=subprocess.PIPE, stderr=stderr_file, text=True)
        with self._cond:
            self._process = process
            closed = self._closed
        if closed:
            _kill(process)
        done: dict | None = None
        last = 0.0
        beat = [time.monotonic()]
        finished = Event()
        stalled = []

        def watchdog() -> None:
            while not finished.wait(5):
                if time.monotonic() - beat[0] > _STALL_SECONDS:
                    stalled.append(True)
                    _kill(process)
                    return

        Thread(target=watchdog, name="analysis-watchdog", daemon=True).start()
        assert process.stdout is not None
        for line in process.stdout:
            beat[0] = time.monotonic()
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if message.get("phase") == "done":
                done = message
            elif time.monotonic() - last >= _PROGRESS_INTERVAL:
                last = time.monotonic()
                self._publish("running", job, phase=message.get("phase"), frac=message.get("frac", 0.0))
        returncode = process.wait()
        finished.set()
        stderr_file.seek(0)
        stderr = stderr_file.read()
        stderr_file.close()
        if returncode != 0 or done is None:
            tail = stderr.strip()[-_STDERR_TAIL:]
            self._publish("error", job, error=_STALLED if stalled else tail or _FAILED)
            return
        self.store.modify(job.ref, lambda record: _point(record, done))  # the lane is the only run.json writer here
        revs.prune(run_dir)
        self._publish("done", job)
        self.hub.publish(
            "results",
            {
                "run": {"project": job.ref.project, "id": job.ref.id},
                "rev": rev,
                "keyups": done.get("keyups", 0),
                "provisional": job.provisional,
                "changed": ["tests"] if job.tests_only else ["detector", "levels", "spectra", "audio", "fsk2", "tests"],
            },
        )

    def _publish(
        self, status: str | None, job: Job | None = None, *, phase=None, frac=None, error: str | None = None
    ) -> None:
        if job is None:
            self.hub.publish_state("jobs", {"analysis": None})
            return
        body = {
            "lane": "analysis",
            "run": job.run,
            "status": status,
            "phase": phase,
            "frac": frac,
            "provisional": job.provisional,
            "error": error,
        }
        self.hub.publish_state("jobs", {"analysis": body})
        if status in ("running", "error"):
            self.hub.publish("job", body)


def _point(record: dict, done: dict) -> None:
    """Point `run.json` at the new revision and keep the tests' computed run verdict beside the engine's `aborted`
    and the owner's `override`, which are never touched here."""
    record["analysis"] = done["analysis"]
    computed = done.get("computed")
    if isinstance(computed, dict):
        stored = record.get("verdict") if isinstance(record.get("verdict"), dict) else {}
        record["verdict"] = {**stored, "computed": computed}


def _kill(process: subprocess.Popen) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()
