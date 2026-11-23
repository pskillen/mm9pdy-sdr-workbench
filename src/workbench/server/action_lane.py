"""The action lane: one allow-listed command at a time, streamed live, killed as a whole group when it must be.

`start` takes a fully resolved `Job` (argv, cwd, environment: see `workbench.actions`), never a command string, and
spawns it with `shell=False` in its own session. A thread reads its merged stdout and stderr line by line (a line
longer than `LINE_LIMIT` is cut, never held whole), hides the secrets, keeps the last 200 lines, writes the redacted
log (stopping at 20 MB with a marker), and pushes batches of lines as `job` messages every 100 ms (a flood sends only
the newest 200 lines of the batch and says how many were skipped). When the leader exits the whole process group is
killed, so a descendant cannot keep the lane busy. When the process is gone `Job.on_exit` gets an `Outcome`; it is
called from the lane's thread, so it must only queue work. A second `start` while one runs is refused.
See docs/features/actions/README.md.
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

from workbench.actions import Redactor

RING_LINES = 200
BATCH_S = 0.1
BATCH_LINES = 200
KILL_GRACE_S = 5.0
HELD_S = 1.0
LINE_LIMIT = 4000
LOG_LIMIT = 20 * 1024 * 1024
POLL_S = 0.02
TRUNCATED = "[output truncated: the log stops at 20 MB]"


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
    on_start: Callable[[int], None] | None = None  # called with the process group id once the process exists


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
    pending: list[tuple[int, str]] = field(default_factory=list)
    sent: int = 0
    why: str | None = None  # set by cancel: stopped | aborted
    process: subprocess.Popen | None = None
    done: Event = field(default_factory=Event)
    exit: int | None = None
    status: str = "running"
    detached: bool = False  # the reader was given up on: it must add nothing more
    redactor: Redactor | None = None
    logged: int = 0
    log: object = None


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

    def tail(self, uid: str, run: str | None = None) -> dict | None:
        """The last lines of the command with this uid (and run, when given), if the lane still has them."""
        with self._lock:
            found = next(
                (
                    item
                    for item in (self._active, self._last)
                    if item and item.job.uid == uid and (run is None or item.job.run == run)
                ),
                None,
            )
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
        """Run the job, whatever happens: the lane is always freed and `on_exit` always told."""
        outcome = Outcome("error", None, active.started, self.clock(), "The command could not run")
        try:
            outcome = self._spawn_and_watch(active)
        except (OSError, ValueError) as error:
            outcome = Outcome("error", None, active.started, self.clock(), f"Could not start the command: {error}")
        except Exception as error:  # noqa: BLE001 - nothing may leave the lane stuck
            outcome = Outcome("error", None, active.started, self.clock(), f"The command failed: {error}")
        finally:
            if active.log is not None:
                with suppress(OSError, ValueError):
                    active.log.close()
            outcome = Outcome(
                outcome.status,
                outcome.exit,
                outcome.started,
                outcome.ended,
                None if outcome.error is None else self._hide(active, outcome.error),
                outcome.tail,
            )
            self._finish(active, outcome)

    @staticmethod
    def _hide(active: _Active, text: str) -> str:
        from workbench.actions import redact

        return redact(text, active.job.secrets)

    def _spawn_and_watch(self, active: _Active) -> Outcome:
        job = active.job
        active.redactor = Redactor(job.secrets)
        job.log.parent.mkdir(parents=True, exist_ok=True)
        active.log = open(job.log, "w", encoding="utf-8", errors="replace")  # noqa: SIM115 - closed in _run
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
        active.process = process
        if job.on_start is not None:
            with suppress(Exception):
                job.on_start(process.pid)
        reader = Thread(target=self._read, args=(active, process), name="action-reader", daemon=True)
        reader.start()
        try:
            return self._watch(active, process)
        finally:
            # Whatever the leader left behind is killed, so the pipe closes and the reader reaches the end.
            self._signal(process, signal.SIGKILL)
            reader.join(2)
            if reader.is_alive():
                active.detached = True  # something outside the group holds the pipe: stop listening to it
            else:
                with self._lock:
                    held = active.redactor.flush() if active.redactor else []
                for line in held:
                    self._emit(active, line)

    def _watch(self, active: _Active, process: subprocess.Popen) -> Outcome:
        job = active.job
        deadline = time.monotonic() + job.timeout_s
        term_at: float | None = None
        killed = False
        reason: str | None = None
        next_batch = time.monotonic() + BATCH_S
        while True:
            # Wait for the leader to exit without reaping it, so its group id cannot be reused before we kill it.
            if os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None:
                break
            time.sleep(POLL_S)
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
                self._tick(active)
                next_batch = now + BATCH_S
        self._signal(process, signal.SIGKILL)  # the leader is a zombie still: its group id is still ours
        code = process.wait()
        with self._lock:
            if reason is None and active.why is not None:
                reason = active.why  # a stop that arrived as it exited still counts
        status = reason or ("ok" if code == 0 else "failed")
        return Outcome(status, code, active.started, self.clock())

    @staticmethod
    def _signal(process: subprocess.Popen, sig: int) -> None:
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, sig)  # the process is its own group leader (start_new_session)

    def _tick(self, active: _Active) -> None:
        """Every 100 ms: let a held line go once it has waited long enough, and send what has arrived."""
        with self._lock:
            held = active.redactor.flush(older_than=HELD_S) if active.redactor else []
        for line in held:
            self._emit(active, line)
        self._flush(active)

    def _read(self, active: _Active, process: subprocess.Popen) -> None:
        stream = process.stdout
        try:
            while True:
                raw = stream.readline(LINE_LIMIT + 1)
                if not raw:
                    return
                cut = False
                if len(raw) > LINE_LIMIT and not raw.endswith(b"\n"):
                    cut = True  # an over-long line: keep its start, throw the rest of it away unread
                    while True:
                        chunk = stream.readline(65536)
                        if not chunk or chunk.endswith(b"\n"):
                            break
                text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if cut:
                    text = text[:LINE_LIMIT] + " ... [line cut]"
                if active.detached:
                    return
                with self._lock:
                    lines = active.redactor.feed(text)
                for line in lines:
                    self._emit(active, line)
        except (OSError, ValueError):
            return

    def _emit(self, active: _Active, text: str) -> None:
        with self._lock:
            if active.detached:
                return
            number = active.total
            active.total += 1
            active.ring.append(text)
            active.pending.append((number, text))
            if len(active.pending) > 4 * BATCH_LINES:
                del active.pending[: len(active.pending) - 2 * BATCH_LINES]  # a flood: only the newest are sent
            log = active.log
            if log is None or active.logged < 0:
                return
            active.logged += len(text) + 1
            if active.logged > LOG_LIMIT:
                active.logged = -1
                note = TRUNCATED
                active.total += 1
                active.ring.append(note)
                active.pending.append((number + 1, note))
                text = note
        with suppress(OSError, ValueError):
            log.write(text + "\n")
            log.flush()

    # -- publishing --

    def _flush(self, active: _Active, *, final: bool = False) -> None:
        with self._lock:
            batch, active.pending = active.pending, []
            code = active.exit if final else None
        if not batch and not final:
            return
        skipped = 0
        if len(batch) > BATCH_LINES:  # more than a page can use: the ring and the log hold the rest
            skipped = len(batch) - BATCH_LINES
            batch = batch[-BATCH_LINES:]
        first = batch[0][0] if batch else active.total
        message = {
            "lane": "action",
            "step": active.job.uid,
            "run": active.job.run,
            "lines": [text for _, text in batch],
            "from_line": first,
        }
        if skipped:
            message["skipped"] = skipped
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
