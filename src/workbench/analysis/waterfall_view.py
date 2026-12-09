"""The waterfall explorer's spectrogram of one run, computed on request from `iq.u8` and never stored.

It is a derived view, not a result: nothing is written to the run or its revisions. The page asks for a window of
file time (`t0`..`t1`, seconds into the compact `iq.u8`, the clock the key-up times use) and a band
(`f0`..`f1`, Hz from the channel), and gets back one picture's worth of levels at the resolution that window needs:
`nfft` is chosen so a column is no narrower than a bin, unless the page asks for a size.

How a view is made:

- Row `i` covers `[t0 + i*dt, t0 + (i+1)*dt)` of the file. It holds up to `MAX_FRAMES` FFT frames spread evenly
  across the row (fewer when the row is shorter than the frames), combined as a power mean or a per-bin max.
- A frame never straddles a recorder gap: the file is compact, so a gap is an instant at a segment boundary, and
  a frame is shifted into the segment holding its centre (dropped when that segment is shorter than the FFT). A row
  left with no frame is a `gap_rows` entry.
- No mixing: IQ bin `f` sits at `f - offset_hz` from the channel (the dongle is tuned `offset_hz` below it).
- Columns pack the bins inside `[f0, f1]` by **max**, so a one-bin tone keeps its level when many bins share a
  column; zoomed in past the bin width a column repeats its nearest bin.
- Levels are u8 `round(-2 * dBFS)`: 0.5 dB steps from 0 dBFS down to -127.5 dBFS, base64 in a JSON body.
- A request FFTs at most `BUDGET_SAMPLES`: fewer frames per row first, then fewer rows, and the body says when it did.
- It runs behind `derived_gate`, shared with the detail spectrogram, and the bodies are kept in an LRU.
"""

from __future__ import annotations

import base64
import math
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from workbench.analysis import derived_gate, worker
from workbench.analysis.stream import gap_free_segments
from workbench.store.paths import PathError

NFFT_MIN, NFFT_MAX = 256, 65536
MAX_FRAMES = 16  # frames per row
BUDGET_SAMPLES = 2**25  # samples FFT'd per request
_BLOCK_SAMPLES = 2**20  # samples per FFT block
_CHUNK_BINS = 2**22  # row-spectrum bins held at once while combining
_FULL_SCALE = 127.5  # a u8 IQ sample's full scale after centring
_CARRIER_OVER_DB = 20.0
_CACHE_BYTES = 64 * 1024 * 1024
_LOCK = threading.Lock()  # guards `_CACHE`; never held while computing
_CACHE: OrderedDict[tuple, dict] = OrderedDict()
BAD_NFFT = f"The FFT size must be Auto or a power of two from {NFFT_MIN} to {NFFT_MAX}."


class WaterfallError(Exception):
    """A request the view cannot serve, with a plain message and an HTTP status."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Capture:
    iq: Path
    rate: int
    offset_hz: float
    channel_hz: float | None
    bandwidth_hz: float
    total: int  # complex samples in the file
    segments: list[tuple[int, int]]  # gap-free stretches, in file samples
    cuts: list[dict]  # recorder gaps: `{"t": file seconds, "missing_s": seconds the file does not hold}`

    @property
    def duration(self) -> float:
        return self.total / self.rate

    @property
    def span(self) -> tuple[float, float]:
        return -self.rate / 2 - self.offset_hz, self.rate / 2 - self.offset_hz


@dataclass(frozen=True)
class Request:
    t0: float
    t1: float
    f0: float
    f1: float
    rows: int
    cols: int
    nfft: int | None  # None: Auto
    row: str  # "mean" or "max"


def auto_nfft(rate: float, f0: float, f1: float, cols: int) -> int:
    """The smallest power of two whose bins are no wider than a column, between `NFFT_MIN` and `NFFT_MAX`."""
    nfft = NFFT_MIN
    while nfft < NFFT_MAX and rate / nfft > (f1 - f0) / cols:
        nfft *= 2
    return nfft


def parse_nfft(value: str | int | None) -> int | None:
    """None for Auto; else the power of two, or a `WaterfallError`."""
    if value is None or value == "auto":
        return None
    try:
        nfft = int(value)
    except (TypeError, ValueError):
        raise WaterfallError(BAD_NFFT, 400) from None
    if not NFFT_MIN <= nfft <= NFFT_MAX or nfft & (nfft - 1):
        raise WaterfallError(BAD_NFFT, 400)
    return nfft


def read_capture(run_dir: Path, record: dict) -> Capture:
    """The run's capture geometry, or a `WaterfallError` (409) when it cannot be read or is empty."""
    try:
        iq, rate, offset_hz, gaps = worker._capture(run_dir, record)
        total = iq.stat().st_size // 2
        segments = gap_free_segments(total, rate, gaps)
        cuts = _cuts(total, rate, gaps)
        bandwidth = float(worker._project_settings(record)[2].get("bandwidth_hz", 12_500.0))
        channel = record.get("frequency_hz")
        channel = float(channel) if isinstance(channel, int | float) and not isinstance(channel, bool) else None
    except (OSError, PathError, KeyError, TypeError, ValueError):
        raise WaterfallError("Could not read this run's capture.", 409) from None
    if rate <= 0:
        raise WaterfallError("Could not read this run's capture.", 409)
    if total <= 0:
        raise WaterfallError("This run has no samples yet.", 409)
    return Capture(iq, rate, offset_hz, channel, bandwidth, total, segments, cuts)


def _cuts(total: int, rate: int, gaps: list) -> list[dict]:
    """The recorder gaps as the file holds them: an instant at `t` (file seconds) with `missing_s` not captured."""
    found = []
    missing = 0
    for gap in sorted(gaps, key=lambda g: g["at_s"]):
        missing += int(gap["missing_samples"])
        position = round(gap["at_s"] * rate) - missing
        if 0 < position < total:
            found.append({"t": position / rate, "missing_s": int(gap["missing_samples"]) / rate})
    return found


def clamp_request(
    cap: Capture,
    t0: float | None,
    t1: float | None,
    f0: float | None,
    f1: float | None,
    rows: int,
    cols: int,
    nfft: str | int | None,
    row: str,
) -> Request:
    """The request with the window and band clamped to the capture, or a 400 when either is empty."""
    lo, hi = cap.span
    a = 0.0 if t0 is None else min(max(t0, 0.0), cap.duration)
    b = cap.duration if t1 is None else min(max(t1, 0.0), cap.duration)
    if not b > a:
        raise WaterfallError("That time window is empty: choose a start before the end, inside the capture.", 400)
    c = lo if f0 is None else min(max(f0, lo), hi)
    d = hi if f1 is None else min(max(f1, lo), hi)
    if not d > c:
        raise WaterfallError("That frequency band is empty: choose a start below the end, inside the capture.", 400)
    return Request(a, b, c, d, rows, cols, parse_nfft(nfft), row)


def _plan(cap: Capture, req: Request, nfft: int):
    """Rows, frames per row, the row length in samples, each frame's start and row, and the notes on how the budget
    cut the request."""
    notes = []
    view = (req.t1 - req.t0) * cap.rate
    rows = min(req.rows, max(1, math.ceil(view / (nfft / 4))))
    if rows < req.rows:
        notes.append(f"Rows limited to {rows}: a row is never finer than a quarter of the FFT length.")
    frames = min(MAX_FRAMES, max(1, int(view / rows // nfft)))
    if rows * frames * nfft > BUDGET_SAMPLES:
        frames = max(1, BUDGET_SAMPLES // (rows * nfft))
    if rows * frames * nfft > BUDGET_SAMPLES:
        rows = max(1, BUDGET_SAMPLES // nfft)
        frames = 1
        notes = [f"Rows were capped at {rows} to bound the work."]
    row_len = view / rows
    first = req.t0 * cap.rate
    centres = (first + (np.arange(rows)[:, None] + (np.arange(frames)[None, :] + 0.5) / frames) * row_len).ravel()
    centres = np.clip(centres.astype(np.int64), 0, cap.total - 1)
    row_ids = np.repeat(np.arange(rows), frames)
    seg = np.array(cap.segments, dtype=np.int64)
    which = np.clip(np.searchsorted(seg[:, 0], centres, side="right") - 1, 0, len(seg) - 1)
    seg_lo, seg_hi = seg[which, 0], seg[which, 1]
    fits = seg_hi - seg_lo >= nfft
    starts = np.clip(centres - nfft // 2, seg_lo, np.maximum(seg_hi - nfft, seg_lo))
    return rows, frames, row_len, starts[fits], row_ids[fits], notes


def compute(cap: Capture, req: Request, cached: Callable[[], dict | None] | None = None) -> dict:
    """The waterfall body for `req`. Raises `derived_gate.Busy` when the machine is busy with another view. `cached`
    is asked again once the gate is held, so a request that waited behind the same view is answered from the cache."""
    started = time.perf_counter()
    nfft = req.nfft or auto_nfft(cap.rate, req.f0, req.f1, req.cols)
    rows, frames, row_len, starts, row_ids, notes = _plan(cap, req, nfft)
    bin_hz = cap.rate / nfft
    window = np.hanning(nfft).astype(np.float32)
    ref2 = (float(window.sum()) * _FULL_SCALE) ** 2
    freqs = np.fft.fftshift(np.fft.fftfreq(nfft, 1 / cap.rate)) - cap.offset_hz  # from the channel, ascending
    near = np.flatnonzero(np.abs(freqs) <= cap.bandwidth_hz / 2)
    if not len(near):
        near = np.array([int(np.argmin(np.abs(freqs)))])
    packing = _packing(freqs, req.f0, req.f1, req.cols)
    levels = np.full((rows, req.cols), 255, np.uint8)
    carrier_db: list[float | None] = [None] * rows
    carrier_hz: list[float | None] = [None] * rows
    gap_rows = np.ones(rows, bool)
    gap_rows[np.unique(row_ids)] = False
    per_chunk = max(1, _CHUNK_BINS // nfft)
    per_block = max(1, _BLOCK_SAMPLES // nfft)
    offsets = np.arange(nfft)
    with derived_gate.held():
        if cached is not None and (hit := cached()) is not None:
            return hit
        mm = np.memmap(cap.iq, np.uint8, mode="r", shape=(cap.total, 2))
        for a in range(0, rows, per_chunk):
            b = min(rows, a + per_chunk)
            f_lo, f_hi = np.searchsorted(row_ids, [a, b])
            acc = np.zeros((b - a, nfft), np.float32)
            count = np.zeros(b - a, np.int64)
            for s in range(f_lo, f_hi, per_block):
                e = min(f_hi, s + per_block)
                block = mm[starts[s:e, None] + offsets[None, :]]
                x = np.empty(block.shape[:2], np.complex64)
                x.real = block[..., 0] - np.float32(_FULL_SCALE)
                x.imag = block[..., 1] - np.float32(_FULL_SCALE)
                spec = np.fft.fftshift(np.fft.fft(x * window, axis=1), axes=1)
                power = (spec.real**2 + spec.imag**2).astype(np.float32)
                unique, first = np.unique(row_ids[s:e] - a, return_index=True)
                if req.row == "max":
                    acc[unique] = np.maximum(acc[unique], np.maximum.reduceat(power, first, axis=0))
                else:
                    acc[unique] += np.add.reduceat(power, first, axis=0)
                count[unique] += np.diff(first, append=e - s)
            seen = count > 0
            if not seen.any():
                continue
            if req.row != "max":
                acc[seen] /= count[seen, None]
            acc /= ref2
            _carrier(acc, seen, near, freqs, a, carrier_db, carrier_hz)
            db = 10 * np.log10(_pack(acc[seen], packing) + 1e-20)
            levels[a:b][seen] = np.clip(np.round(-2 * db), 0, 255).astype(np.uint8)
        del mm
    sampled = min(1.0, len(starts) * nfft / max(1.0, (req.t1 - req.t0) * cap.rate))
    dt = row_len / cap.rate
    if sampled < 0.5:
        notes.insert(
            0, f"Sampled {sampled * 100:.0f} % of the capture in this view: a brief event between frames can be missed."
        )
    if nfft / cap.rate > dt:
        notes.append(f"Time resolution is limited by the FFT length ({nfft / cap.rate * 1000:.0f} ms).")
    col_hz = (req.f1 - req.f0) / req.cols
    if col_hz < bin_hz:
        notes.append(f"Zoomed past the bin width ({bin_hz:.1f} Hz).")
    gaps = [int(i) for i in np.flatnonzero(gap_rows)]
    if gaps:
        notes.append(f"{len(gaps)} row{' falls' if len(gaps) == 1 else 's fall'} at a recorder gap.")
    lo, hi = cap.span
    return {
        "t0": req.t0,
        "t1": req.t1,
        "dt": dt,
        "f0": req.f0,
        "f1": req.f1,
        "col_hz": col_hz,
        "nfft": nfft,
        "bin_hz": bin_hz,
        "frames_per_row": frames,
        "sampled": round(sampled, 4),
        "rows": rows,
        "cols": req.cols,
        "row": req.row,
        "gap_rows": gaps,
        "carrier_dbfs": carrier_db,
        "carrier_hz": carrier_hz,
        "levels": base64.b64encode(levels.tobytes()).decode("ascii"),
        "notes": notes,
        "compute_ms": round((time.perf_counter() - started) * 1000, 1),
        "rate": cap.rate,
        "offset_hz": cap.offset_hz,
        "channel_hz": cap.channel_hz,
        "bandwidth_hz": cap.bandwidth_hz,
        "duration_s": cap.duration,
        "span": [lo, hi],
        "cuts": [cut for cut in cap.cuts if req.t0 <= cut["t"] <= req.t1],
    }


def _packing(freqs: np.ndarray, f0: float, f1: float, cols: int) -> dict:
    """How the bins in `[f0, f1]` fall into `cols` columns: the bin range of each column, and the nearest bin for a
    column no bin centre falls in."""
    edges = np.linspace(f0, f1, cols + 1)
    lo = np.searchsorted(freqs, edges[:-1], side="left")
    hi = np.searchsorted(freqs, edges[1:], side="left")
    hi[-1] = np.searchsorted(freqs, f1, side="right")
    full = hi > lo
    centres = (edges[:-1] + edges[1:]) / 2
    j = np.clip(np.searchsorted(freqs, centres), 1, len(freqs) - 1)
    nearest = np.where(np.abs(freqs[j - 1] - centres) <= np.abs(freqs[j] - centres), j - 1, j)
    start = int(lo[full][0]) if full.any() else 0
    stop = int(hi[full][-1]) if full.any() else 0
    return {"full": full, "starts": lo[full] - start, "nearest": nearest, "span": (start, stop)}


def _pack(power: np.ndarray, packing: dict) -> np.ndarray:
    """Columns of a row block: the max of the bins in each, the nearest bin for a column with none."""
    full = packing["full"]
    out = power[:, packing["nearest"]]
    if full.any():
        a, b = packing["span"]
        out[:, full] = np.maximum.reduceat(power[:, a:b], packing["starts"], axis=1)
    return out


def _carrier(acc: np.ndarray, seen: np.ndarray, near: np.ndarray, freqs: np.ndarray, offset: int, db, hz) -> None:
    """Per row, the strongest bin within the channel width, kept when it stands 20 dB over the row's median bin."""
    rows = np.flatnonzero(seen)
    inside = acc[rows][:, near]
    peak = inside.argmax(axis=1)
    top = inside[np.arange(len(rows)), peak]
    strong = top > np.median(acc[rows], axis=1) * 10 ** (_CARRIER_OVER_DB / 10)
    for k, row in enumerate(rows):
        if strong[k]:
            db[offset + row] = round(float(10 * np.log10(top[k] + 1e-20)), 1)
            hz[offset + row] = float(freqs[near[peak[k]]])


def _size(body: dict) -> int:
    return len(body["levels"]) + 16 * len(body["carrier_dbfs"])


def _cached(key: tuple) -> dict | None:
    with _LOCK:
        if key not in _CACHE:
            return None
        _CACHE.move_to_end(key)
        return _CACHE[key]


def _remember(key: tuple, body: dict) -> None:
    with _LOCK:
        _CACHE[key] = body
        while len(_CACHE) > 1 and sum(_size(item) for item in _CACHE.values()) > _CACHE_BYTES:
            _CACHE.popitem(last=False)


def for_run(
    run_dir: Path,
    record: dict,
    *,
    t0: float | None = None,
    t1: float | None = None,
    f0: float | None = None,
    f1: float | None = None,
    rows: int = 600,
    cols: int = 1024,
    nfft: str | int | None = None,
    row: str = "mean",
    exact: bool = True,
) -> dict:
    """The waterfall body for a window and band of one run. With `exact` False (a run still recording, whose file
    grows) the body is neither cached nor served from the cache. Raises `WaterfallError`."""
    if row not in ("mean", "max"):
        raise WaterfallError("Rows are Average or Peak.", 400)
    cap = read_capture(run_dir, record)
    req = clamp_request(cap, t0, t1, f0, f1, rows, cols, nfft, row)
    key = (str(run_dir), cap.total, req)
    if exact and (hit := _cached(key)) is not None:
        return hit
    try:
        body = compute(cap, req, (lambda: _cached(key)) if exact else None)
    except derived_gate.Busy as busy:
        raise WaterfallError(str(busy), 503) from None
    except OSError:
        raise WaterfallError("Could not read this run's capture.", 409) from None
    if exact:
        _remember(key, body)
    return body
