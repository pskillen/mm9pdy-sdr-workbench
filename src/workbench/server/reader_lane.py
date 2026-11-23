"""The reader lane: one worker thread that reads the photos of screen logs, one at a time, away from the run engine.

A step never waits for a read. The engine queues `(run, step, field, shot)` once it has released its lock; the worker
asks the engine for what to read (the engine says no when the shot is gone meanwhile), reads it with the configured
reader and posts the answer with `engine.shot_read`, which drops it if the shot has gone by then.
"""

from __future__ import annotations

import queue
from contextlib import suppress
from dataclasses import replace
from threading import Lock, Thread

from workbench.reader import Reader, ReadError

READ_TIMEOUT_S = 30.0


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
            thread.join(timeout=self.timeout_s + 2)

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
        reading, error = None, None
        try:
            image = replace(image, jpeg=path.read_bytes())
            reading = self.reader.read(image, self.timeout_s)
        except ReadError as problem:
            error = f"Not read: {problem}" if not str(problem).startswith("Not read") else str(problem)
        except OSError:
            error = "Not read: the photo could not be opened"
        except Exception:  # noqa: BLE001 - whatever a reader does wrong, the shot says so in plain words
            error = "Not read: the reader failed"
        self.engine.shot_read(ref, uid, field, shot_id, reading, error)
