"""The reader lane: one worker thread that reads the photos of screen logs, one at a time, away from the run engine.

A step never waits for a read. The engine queues `(run, step, field, shot)` once it has released its lock; the worker
asks the engine for what to read (the engine says no when the shot is gone meanwhile), reads it with the configured
reader and posts the answer with `engine.shot_read`, which drops it if the shot has gone by then.
"""

from __future__ import annotations

import queue
from contextlib import suppress
from dataclasses import replace
from threading import Event, Lock, Thread

from workbench.reader import Reader, ReadError, mark_confusions

READ_TIMEOUT_S = 30.0
_SHUTDOWN_JOIN_S = 1.0


class ReaderLane:
    def __init__(self, reader: Reader, *, timeout_s: float = READ_TIMEOUT_S):
        self.reader = reader
        self.timeout_s = timeout_s
        self.engine = None
        self._queue: queue.Queue = queue.Queue()
        self._thread: Thread | None = None
        self._lock = Lock()
        self._stopped = False

    def attach(self, engine) -> None:
        self.engine = engine

    def submit(self, ref, uid: str, field: str, shot_id: str) -> None:
        with self._lock:
            if self._stopped:
                return
            if self._thread is None:
                self._thread = Thread(target=self._work, name="screen-reader", daemon=True)
                self._thread.start()
        self._queue.put((ref, uid, field, shot_id))

    def shutdown(self) -> None:
        with self._lock:
            self._stopped = True
            thread = self._thread
        self._queue.put(None)
        if thread is not None:
            thread.join(timeout=_SHUTDOWN_JOIN_S)

    def _work(self) -> None:
        while True:
            job = self._queue.get()
            if job is None or self._stopped:
                return
            with suppress(Exception):  # one bad read must never stop the lane
                self._read(*job)

    def _read(self, ref, uid: str, field: str, shot_id: str) -> None:
        found = self.engine.shot_source(ref, uid, field, shot_id)
        if found is None:
            return  # the shot was undone, cleared or left behind while it waited
        image, path = found
        finished = Event()
        outcome: dict = {"reading": None, "error": None}

        def run_read() -> None:
            try:
                reading = self.reader.read(replace(image, jpeg=path.read_bytes()), self.timeout_s)
                outcome["reading"] = replace(reading, rows=[mark_confusions(row) for row in reading.rows])
            except ReadError as problem:
                text = str(problem)
                outcome["error"] = f"Not read: {problem}" if not text.startswith("Not read") else text
            except OSError:
                outcome["error"] = "Not read: the photo could not be opened"
            except Exception:  # noqa: BLE001 - whatever a reader does wrong, the shot says so in plain words
                outcome["error"] = "Not read: the reader failed"
            finally:
                finished.set()

        Thread(target=run_read, name="screen-reader-job", daemon=True).start()
        if not finished.wait(self.timeout_s):
            self.engine.shot_read(ref, uid, field, shot_id, None, "Not read: it took too long")
            return
        self.engine.shot_read(ref, uid, field, shot_id, outcome["reading"], outcome["error"])
