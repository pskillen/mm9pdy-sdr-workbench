"""The action lane: one allow-listed command at a time, streamed live, killed as a whole group when it must be.

`start` takes a fully resolved `Job` (argv, cwd, environment: see `workbench.actions`), never a command string, and
spawns it with `shell=False` in its own session. A thread reads its merged stdout and stderr line by line, hides the
secrets, keeps the last 200 lines, writes the full redacted log, and pushes batches of lines as `job` messages every
100 ms. When the process is gone `Job.on_exit` gets an `Outcome`; it is called from the lane's thread, so it must
only queue work. A second `start` while one runs is refused. See docs/features/actions/README.md.
"""

from __future__ import annotations

import os
import signal
import subprocess
import time
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event, Lock, Thread

from workbench.actions import redact

RING_LINES = 200
BATCH_S = 0.1
KILL_GRACE_S = 5.0
LINE_LIMIT = 4000
LOG_LIMIT = 20 * 1024 * 1024
POLL_S = 0.02


class LaneBusy(RuntimeError):
    """A command is already running, or still being stopped."""


@dataclass
class Job:
    uid: str
    run: str  # "project/run-id", so a page can tell whose lines these are
    argv: list[str]
    cwd: Path
    env: dict[str, str]
    secrets: list[str]
    timeout_s: float
    log: Path
    on_exit: Callable[[Outcome], None]


@dataclass(frozen=True)
class Outcome:
    status: str  # ok | failed | timeout | stopped | aborted | error
    exit: int | None
    started: float
    ended: float
    error: str | None = None
    tail: tuple[str, ...] = ()


@dataclass
class _Active:
    job: Job
    started: float
    ring: deque = field(default_factory=lambda: deque(maxlen=RING_LINES))
    total: int = 0
    pending: list[str] = field(default_factory=list)
    sent: int = 0
    why: str | None = None  # set by cancel: stopped | aborted
    process: subprocess.Popen | None = None
    done: Event = field(default_factory=Event)
    exit: int | None = None
    status: str = "running"


class ActionLane:
    def __init__(self, hub, jobs=None, *, clock: Callable[[], float] = time.time, grace_s: float = KILL_GRACE_S):
        self.hub = hub
        self.jobs = jobs  # a `JobsState`, or None to publish nothing in the state
        self.clock = clock
        self.grace_s = grace_s
        self._lock = Lock()
        self._active: _Active | None = None
        self._last: _Active | None = None
        self._closed = False

    # -- asking --

    def start(self, job: Job) -> None:
        with self._lock:
            if self._closed:
                raise LaneBusy("The workbench is stopping")
            if self._active is not None:
                raise LaneBusy("Another command is still running. Wait for it, or stop it first")
            active = _Active(job, self.clock())
            self._active = active
        self._publish_state(active)
        Thread(target=self._run, args=(active,), name="action-lane", daemon=True).start()

    def cancel(self, why: str = "stopped") -> bool:
        """Ask the running command to stop (SIGTERM to its group, SIGKILL after the grace period)."""
        with self._lock:
            active = self._active
            if active is None or active.why is not None:
                return False
            active.why = why
            return True

    def running(self) -> str | None:
        with self._lock:
            return None if self._active is None else self._active.job.uid

    def tail(self, uid: str) -> dict | None:
        """The last lines of the command with this uid, if the lane still has them."""
        with self._lock:
            found = next((item for item in (self._active, self._last) if item and item.job.uid == uid), None)
            if found is None:
                return None
            lines = list(found.ring)
            return {
                "lines": lines,
                "from_line": found.total - len(lines),
                "exit": found.exit,
                "running": found is self._active,
            }

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
            active = self._active
            if active is not None and active.why is None:
                active.why = "aborted"
        if active is not None:
            active.done.wait(self.grace_s + 3)

    # -- the thread --

    def _run(self, active: _Active) -> None:
        job = active.job
        outcome: Outcome
        log = None
        try:
            job.log.parent.mkdir(parents=True, exist_ok=True)
            log = open(job.log, "w", encoding="utf-8", errors="replace")  # noqa: SIM115 - closed in finally
            process = subprocess.Popen(  # the argv is an allow-listed action's, resolved; never a shell
                job.argv,
                cwd=job.cwd,
                env=job.env,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                shell=False,
            )
        except OSError as error:
            reason = redact(f"Could not start the command: {error.strerror or error}", job.secrets)
            outcome = Outcome("error", None, active.started, self.clock(), reason)
            if log is not None:
                log.close()
            self._finish(active, outcome)
            return
        active.process = process
        reader = Thread(target=self._read, args=(active, process, log), name="action-reader", daemon=True)
        reader.start()
        try:
            outcome = self._watch(active, process)
        finally:
            reader.join(2)
            if reader.is_alive():
                with suppress(OSError, ValueError):
                    process.stdout.close()
                reader.join(1)
            with suppress(OSError):
                log.close()
        self._finish(active, outcome)

    def _watch(self, active: _Active, process: subprocess.Popen) -> Outcome:
        job = active.job
        deadline = time.monotonic() + job.timeout_s
        term_at: float | None = None
        killed = False
        reason: str | None = None
        next_batch = time.monotonic() + BATCH_S
        while True:
            try:
                code = process.wait(timeout=POLL_S)
                break
            except subprocess.TimeoutExpired:
                pass
            now = time.monotonic()
            if term_at is None:
                with self._lock:
                    why = active.why
                if why is not None:
                    reason, term_at = why, now
                    self._signal(process, signal.SIGTERM)
                elif now >= deadline:
                    reason, term_at = "timeout", now
                    self._signal(process, signal.SIGTERM)
            elif not killed and now - term_at >= self.grace_s:
                killed = True
                self._signal(process, signal.SIGKILL)
            if now >= next_batch:
                self._flush(active)
                next_batch = now + BATCH_S
        if reason is not None:
            self._signal(process, signal.SIGKILL)  # nothing of the group may outlive a stop or a timeout
        status = reason or ("ok" if code == 0 else "failed")
        return Outcome(status, code, active.started, self.clock())

    @staticmethod
    def _signal(process: subprocess.Popen, sig: int) -> None:
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, sig)  # the process is its own group leader (start_new_session)

    def _read(self, active: _Active, process: subprocess.Popen, log) -> None:
        job = active.job
        written = 0
        capped = False
        try:
            for raw in iter(process.stdout.readline, b""):
                text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                text = redact(text, job.secrets)
                if len(text) > LINE_LIMIT:
                    text = text[:LINE_LIMIT] + " ..."
                with self._lock:
                    active.ring.append(text)
                    active.pending.append(text)
                    active.total += 1
                if not capped:
                    written += len(text) + 1
                    if written > LOG_LIMIT:
                        capped = True
                        text = "[the log stops here: it passed 20 MB]"
                    with suppress(OSError, ValueError):
                        log.write(text + "\n")
                        log.flush()
        except (OSError, ValueError):
            pass

    # -- publishing --

    def _flush(self, active: _Active, *, final: bool = False) -> None:
        with self._lock:
            lines, active.pending = active.pending, []
            first = active.sent
            active.sent += len(lines)
            code = active.exit if final else None
        if not lines and not final:
            return
        message = {"lane": "action", "step": active.job.uid, "run": active.job.run, "lines": lines, "from_line": first}
        if final:
            message["exit"] = code
            message["status"] = active.status
        with suppress(RuntimeError):  # a hub that is shutting down has nobody to tell
            self.hub.publish("job", message)

    def _publish_state(self, active: _Active) -> None:
        if self.jobs is None:
            return
        running = active.done.is_set() is False
        self.jobs.set(
            "action",
            {
                "step": active.job.uid,
                "run": active.job.run,
                "argv": list(active.job.argv),
                "started": active.started,
                "running": running,
                "exit": active.exit,
                "status": active.status,
            },
        )

    def _finish(self, active: _Active, outcome: Outcome) -> None:
        with self._lock:
            active.exit = outcome.exit
            active.status = outcome.status
            active.done.set()
            self._active = None
            self._last = active
            tail = tuple(active.ring)[-RING_LINES:]
        outcome = Outcome(outcome.status, outcome.exit, outcome.started, outcome.ended, outcome.error, tail)
        with suppress(Exception):
            self._flush(active, final=True)
            self._publish_state(active)
        with suppress(Exception):  # a bad callback must not leave the lane stuck
            active.job.on_exit(outcome)
