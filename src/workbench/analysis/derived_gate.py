"""The one gate every derived view (the detail spectrogram, the waterfall) computes behind.

One computation runs at a time, so a phone or a script cannot pile FFT work onto the machine. At most `MAX_WAITERS`
requests wait for the gate, each for at most `GATE_TIMEOUT_S`; any more raise `Busy`, so a loop of requests cannot
hold the server's shared thread pool. A cache hit is answered before asking for the gate.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager

_GATE = threading.Lock()  # one computation at a time
_LOCK = threading.Lock()  # guards `_waiting`; never held while computing
MAX_WAITERS = 2
GATE_TIMEOUT_S = 15.0
BUSY = "Another spectrogram is being computed. Try again in a moment."
_waiting = 0


class Busy(Exception):
    """The gate is held and the queue behind it is full or the wait ran out."""


@contextmanager
def held() -> Iterator[None]:
    """Hold the gate for the body of the `with`. Raises `Busy` when too many are waiting or the wait times out."""
    global _waiting
    with _LOCK:
        if _waiting >= MAX_WAITERS:
            raise Busy(BUSY)
        _waiting += 1
    try:
        acquired = _GATE.acquire(timeout=GATE_TIMEOUT_S)
    finally:
        with _LOCK:
            _waiting -= 1
    if not acquired:
        raise Busy(BUSY)
    try:
        yield
    finally:
        _GATE.release()
