"""A detailed RF or audio spectrogram of one key-up, computed on demand from the run's raw IQ for the Inspector's
Expand view.

It is a derived view, not a result: nothing is written into the revision, so results stay immutable. The saved
`spectra` series are packed to 160 columns (about 156 Hz a column on RF); this keeps every FFT bin, about 11.7 Hz at
the default 4096 points, over the same span the Inspector shows (the key-up plus 200 ms either side).

Cost is bounded: the span comes from `keyup_audio.load` (48 kHz), cut at `MAX_KEYUP_S`; the hop widens so there are at most
`MAX_ROWS` rows, the FFTs run in blocks of `_BLOCK` rows, and one computation runs at a time (`_GATE`), so a phone
tapping Expand during a recording cannot pile work onto the machine. A cached key-up is answered without the gate; at
most `MAX_WAITERS` requests wait for it, each for at most `GATE_TIMEOUT_S`, and any more get a 503, so a script
looping over key-ups cannot hold the server's shared thread pool. Building the 48 kHz baseband is most of the
cost (about 0.2 s for a 4 s key-up, 2.5 s at the 60 s cap, against under 0.1 s for the FFTs), so one load fills the
cache for both sources.
"""

from __future__ import annotations

import base64
import json
import threading
import time
from collections import OrderedDict
from dataclasses import replace
from pathlib import Path

import numpy as np

from workbench.analysis import keyup_audio, revs, worker
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.keyup_edits import CaptureGrid, EditError
from workbench.analysis.stream import WINDOW_S, Detection, gap_free_segments
from workbench.store.paths import inside

SOURCES = ("rf", "af")
NFFT_MIN, NFFT_MAX, NFFT_DEFAULT = 1024, 16384, 4096
MAX_ROWS = 1000
MAX_KEYUP_S = 60.0
HOP_S = 0.01
RF_HALF_HZ = 12_500.0
AF_MAX_HZ = 8_000.0
_BLOCK = 64  # rows per FFT block: 64 x 16384 complex128 is 16 MB at the largest size
_FULL_SCALE = 127.5  # a u8 IQ sample's full scale after centring
_GATE = threading.Lock()  # one computation at a time
_LOCK = threading.Lock()  # guards `_CACHE` and `_waiting`; never held while computing
_CACHE: OrderedDict[tuple, dict[str, dict]] = OrderedDict()
_CACHE_BYTES = 32 * 1024 * 1024  # about eight key-ups at the default nfft, two at 16384
MAX_WAITERS = 2
GATE_TIMEOUT_S = 15.0
BUSY = "Another detailed spectrogram is being computed. Try again in a moment."
_waiting = 0


class DetailError(Exception):
    """A request the view cannot serve, with a plain message and an HTTP status."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


def hop_for(length: int, nfft: int, hop: int) -> int:
    """The hop really used: widened so `length` samples give at most `MAX_ROWS` rows."""
    if length <= nfft:
        return hop
    return max(hop, -(-(length - nfft) // (MAX_ROWS - 1)))


def spectrogram(x: np.ndarray, rate: int, nfft: int, hop: int, lo_hz: float, hi_hz: float):
    """Rows of dB (time down, frequency across) between `lo_hz` and `hi_hz`, their bin frequencies and the hop used,
    or None when `x` is shorter than one FFT.

    Complex input is read as baseband (negative frequencies kept) and scaled to dBFS of a u8 IQ sample. Real input is
    one-sided and scaled so a sine of amplitude A reads 20 log10(A) dB: for the FM discriminator, dB re 1 Hz deviation.
    """
    if len(x) < nfft:
        return None
    hop = hop_for(len(x), nfft, hop)
    window = np.hanning(nfft)
    complex_input = np.iscomplexobj(x)
    if complex_input:
        freqs = np.fft.fftshift(np.fft.fftfreq(nfft, 1 / rate))
        ref = window.sum() * _FULL_SCALE
    else:
        freqs = np.fft.rfftfreq(nfft, 1 / rate)
        ref = window.sum() / 2
    keep = np.flatnonzero((freqs >= lo_hz) & (freqs <= hi_hz))
    first, last = int(keep[0]), int(keep[-1]) + 1
    frames = np.lib.stride_tricks.sliding_window_view(x, nfft)[::hop]
    out = np.empty((len(frames), last - first), np.float32)
    for start in range(0, len(frames), _BLOCK):
        block = frames[start : start + _BLOCK] * window
        if complex_input:
            spec = np.fft.fftshift(np.fft.fft(block, axis=1), axes=1)
        else:
            spec = np.fft.rfft(block, axis=1)
        out[start : start + len(block)] = 20 * np.log10(np.abs(spec[:, first:last]) / ref + 1e-12)
    return out, freqs[first:last], hop


def quantise(rows: np.ndarray) -> tuple[np.ndarray, float, float]:
    """u8 levels between the 5th percentile and the maximum, as the saved spectrograms use."""
    lo, hi = float(np.percentile(rows, 5)), float(rows.max())
    scale = max(hi - lo, 1e-6)
    return np.clip((rows - lo) / scale * 255, 0, 255).astype(np.uint8), lo, hi


def from_audio(audio: KeyAudio, src: str, nfft: int) -> dict:
    """The detail series of one key-up's baseband (`rf`) or FM-discriminator audio (`af`)."""
    rate = audio.rate
    if src == "rf":
        x, lo_hz, hi_hz, unit, offset = audio.bb, -RF_HALF_HZ, RF_HALF_HZ, "dBFS", 0.0
    else:
        # `centred` starts half a sample after `bb[0]` (one difference per pair of samples).
        x, lo_hz, hi_hz, unit, offset = audio.centred, 0.0, AF_MAX_HZ, "dB re 1 Hz", 0.5 / rate
    started = time.perf_counter()
    spec = spectrogram(x, rate, nfft, round(HOP_S * rate), lo_hz, hi_hz)
    if spec is None:
        raise DetailError("This key-up is too short for a detailed spectrogram.", 422)
    rows, freqs, hop = spec
    levels, lo, hi = quantise(rows)
    notes = []
    if audio.truncated_s is not None:
        notes.append(
            f"Key-up longer than {audio.truncated_s:.0f} s: only the first {audio.truncated_s:.0f} s is shown."
        )
    return {
        "src": src,
        "nfft": nfft,
        "rate": rate,
        "t0": audio.t0 + offset + nfft / 2 / rate,
        "dt": hop / rate,
        "f0": float(freqs[0]),
        "f1": float(freqs[-1]),
        "df": rate / nfft,
        "db": [round(lo, 1), round(hi, 1)],
        "unit": unit,
        "height": int(levels.shape[0]),
        "width": int(levels.shape[1]),
        "levels": base64.b64encode(levels.tobytes()).decode("ascii"),
        "compute_ms": round((time.perf_counter() - started) * 1000, 1),
        "notes": notes,
    }


def _keyup(run_dir: Path, record: dict, rev: int, n: int):
    """The key-up, its detection and the IQ path, and whether that is exact: a legacy revision with no saved geometry
    reads the capture as it is now, which a capture still recording changes."""
    summary = revs.rev_dir(run_dir, rev) / "summary.json"
    try:
        body = json.loads(inside(run_dir, summary.relative_to(run_dir)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise DetailError("That revision is not available", 404) from None
    row = next((item for item in body.get("keyups", []) if isinstance(item, dict) and item.get("n") == n), None)
    if row is None:
        raise DetailError("That key-up is not in this revision", 404)
    try:
        iq, rate, offset_hz, gaps = worker._capture(run_dir, record)
        total = iq.stat().st_size // 2
        geometry = worker._saved_geometry(record, rev)
        if geometry is not None:
            # The revision's own segments: a capture still recording has grown since, but these samples have not moved.
            grid = CaptureGrid(int(geometry["sample_rate"]), tuple(tuple(pair) for pair in geometry["segments"]))
            offset_hz = float(geometry.get("offset_hz", offset_hz))
        else:
            grid = CaptureGrid(rate, tuple(gap_free_segments(total, rate, gaps)))
        keyup = worker._restore_keyup(grid, geometry, row)
    except EditError as error:
        raise DetailError(str(error), 409) from None
    except (OSError, KeyError, TypeError, ValueError):
        raise DetailError("Could not read this run's capture.", 409) from None
    if grid.segments and grid.segments[-1][1] > total:
        raise DetailError("The capture is shorter than this revision expects.", 409)
    det = Detection(grid.sample_rate, offset_hz, 0.0, 1.0, list(grid.segments), [keyup], total_samples=total)
    return det, keyup, iq, geometry is not None


def _cached(key: tuple, src: str) -> dict | None:
    with _LOCK:
        if key not in _CACHE:
            return None
        _CACHE.move_to_end(key)
        return _CACHE[key][src]


def _size(bodies: dict[str, dict]) -> int:
    return sum(len(body["levels"]) for body in bodies.values())


def _remember(key: tuple, bodies: dict[str, dict]) -> None:
    with _LOCK:
        _CACHE[key] = bodies
        while len(_CACHE) > 1 and sum(_size(item) for item in _CACHE.values()) > _CACHE_BYTES:
            _CACHE.popitem(last=False)


def for_keyup(run_dir: Path, record: dict, rev: int, n: int, src: str, nfft: int = NFFT_DEFAULT) -> tuple[dict, bool]:
    """The detail series for key-up `n` of revision `rev`, from the run's `iq.u8`, and whether it is exact (the same
    on every request, so cacheable). Raises `DetailError`."""
    global _waiting
    if src not in SOURCES:
        raise DetailError("Choose rf or af.", 400)
    if not NFFT_MIN <= nfft <= NFFT_MAX or nfft & (nfft - 1):
        raise DetailError(f"The FFT size must be a power of two from {NFFT_MIN} to {NFFT_MAX}.", 400)
    key = (str(run_dir), rev, n, nfft)
    hit = _cached(key, src)
    if hit is not None:
        return hit, True
    with _LOCK:
        if _waiting >= MAX_WAITERS:
            raise DetailError(BUSY, 503)
        _waiting += 1
    try:
        acquired = _GATE.acquire(timeout=GATE_TIMEOUT_S)
    finally:
        with _LOCK:
            _waiting -= 1
    if not acquired:
        raise DetailError(BUSY, 503)
    try:
        hit = _cached(key, src)  # computed while this request waited
        if hit is not None:
            return hit, True
        return _compute(key, run_dir, record, rev, n, src, nfft)
    finally:
        _GATE.release()


def _compute(key: tuple, run_dir: Path, record: dict, rev: int, n: int, src: str, nfft: int) -> tuple[dict, bool]:
    started = time.perf_counter()
    det, keyup, iq, exact = _keyup(run_dir, record, rev, n)
    limit = round(MAX_KEYUP_S / WINDOW_S)
    cut = keyup.w1 - keyup.w0 > limit
    if cut:
        keyup = replace(keyup, w1=keyup.w0 + limit, t1=keyup.t0 + MAX_KEYUP_S)
    audio = keyup_audio.load(det, keyup, iq)
    if cut:
        audio.truncated_s = MAX_KEYUP_S
    loaded_ms = (time.perf_counter() - started) * 1000
    bodies = {name: from_audio(audio, name, nfft) for name in SOURCES}
    for body in bodies.values():
        body["total_ms"] = round(loaded_ms + body["compute_ms"], 1)
    if exact:
        _remember(key, bodies)
    return bodies[src], exact
