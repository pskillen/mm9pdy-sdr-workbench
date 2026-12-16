"""A two-level (2-FSK) eye: one helper for the fsk2 analyser and the two TEXT analysers.

The input is a frequency signal in hertz (the FM discriminator at the analyser's rate) and the symbol period in
samples. Each view is the same signal after the filter a decoder slices on, so the eye shows what that decoder saw.
The symbol instant is found by trying `OFFSETS` sample phases across one period and keeping the one whose symbols
fall into the two tightest clusters. Everything is bounded: at most `MAX_SYMBOLS` symbols are counted however long
the key-up is (every k-th symbol, so the whole burst is covered), and the density is `ROWS` by `COLUMNS`.
"""

from __future__ import annotations

import math

import numpy as np

ROWS = 96
COLUMNS = 80  # -1 to +1 symbol, the symbol instant at column 40
HIST_BINS = 60
MAX_SYMBOLS = 20_000
MIN_SYMBOLS = 16
OFFSETS = 48
_BLOCK = 4000  # symbols per density block


def fit_levels(x: np.ndarray) -> tuple[float, float]:
    """The two symbol levels by 1-D k-means (low, high)."""
    c = np.percentile(x, [5, 95]).astype(np.float64)
    for _ in range(50):
        mid = 0.5 * (c[0] + c[1])
        below, above = x[x < mid], x[x >= mid]
        new = np.array([below.mean() if len(below) else c[0], above.mean() if len(above) else c[1]])
        done = np.allclose(new, c, rtol=0, atol=1e-6)
        c = new
        if done:
            break
    return float(c[0]), float(c[1])


def _stride(count: int) -> int:
    return max(1, math.ceil(count / MAX_SYMBOLS))


def instants(length: int, step: float, offset: float) -> np.ndarray:
    """The sample index of every symbol instant (at most `MAX_SYMBOLS`, every k-th symbol of a long key-up)."""
    count = int((length - offset) / step)
    idx = np.rint(offset + np.arange(0, max(count, 0), _stride(count)) * step).astype(np.int64)
    return idx[(idx >= 0) & (idx < length)]


def best_offset(g: np.ndarray, step: float) -> float | None:
    """The sample phase (0 to `step`) at which the symbols split into the two tightest clusters, or None when the
    signal is too short for `MIN_SYMBOLS` symbols."""
    count = int((len(g) - step) / step) - 1
    if count < MIN_SYMBOLS:
        return None
    best = None
    for k in range(OFFSETS):
        offset = step * (k + 0.5) / OFFSETS + step / 2
        sample = g[instants(len(g), step, offset)]
        lo_edge, hi_edge = np.percentile(sample, [5, 95])
        if hi_edge - lo_edge <= 0:
            continue
        mid = 0.5 * (lo_edge + hi_edge)
        low, high = sample[sample < mid], sample[sample >= mid]
        if len(low) < 2 or len(high) < 2:
            continue
        gap = high.mean() - low.mean()
        cost = (low.var() * len(low) + high.var() * len(high)) / (len(sample) * gap * gap)
        if best is None or cost < best[0]:
            best = (cost, offset)
    return None if best is None else best[1]


def span(low: float, high: float) -> tuple[float, float]:
    """The y range of every view's density and histogram: the two tones with three quarters of their gap either
    side, rounded out to 100 Hz."""
    gap = max(high - low, 200.0)
    return (
        math.floor((low - 0.75 * gap) / 100.0) * 100.0,
        math.ceil((high + 0.75 * gap) / 100.0) * 100.0,
    )


def measure(g: np.ndarray, step: float, offset: float, y_range: tuple[float, float]) -> dict | None:
    """One view's eye at the given symbol phase: fitted levels, eye SNR and opening, the density and the symbols.

    `eye_snr_db` is half the level gap over the RMS error from the nearer level (20 log10), like the 4-level eye's.
    `eye_open` is the gap between the 1st percentile of the high symbols and the 99th of the low, over the level gap."""
    idx = instants(len(g), step, offset)
    if len(idx) < MIN_SYMBOLS:
        return None
    symbols = g[idx]
    low, high = fit_levels(symbols)
    gap = high - low
    if gap <= 0:
        return None
    mid = 0.5 * (low + high)
    below, above = symbols[symbols < mid], symbols[symbols >= mid]
    if len(below) < 2 or len(above) < 2:
        return None
    error = np.where(symbols < mid, symbols - low, symbols - high)
    rms = float(np.sqrt(np.mean(error**2)))
    snr = float(20 * np.log10(gap / 2 / rms)) if rms > 0 else float("inf")
    opening = float((np.percentile(above, 1) - np.percentile(below, 99)) / gap)
    return {
        "level_low_hz": low,
        "level_high_hz": high,
        "eye_snr_db": snr,
        "eye_open": opening,
        "symbols": len(symbols),
        "samples": symbols,
        "density": density(g, idx, step, y_range),
    }


def density(g: np.ndarray, instants: np.ndarray, step: float, y_range: tuple[float, float]) -> dict:
    """A 2-D histogram of the eye traces: `ROWS` rows (hertz, from the bottom of the range up) by `COLUMNS` columns
    (-1 to +1 symbol). Counted in blocks, so the traces are never all in memory at once."""
    y0, y1 = y_range
    dy = (y1 - y0) / ROWS
    reach = np.rint((np.arange(COLUMNS) - COLUMNS // 2) * step / (COLUMNS // 2)).astype(np.int64)
    instants = instants[(instants + reach[0] >= 0) & (instants + reach[-1] < len(g))]
    counts = np.zeros(ROWS * COLUMNS, np.int64)
    for start in range(0, len(instants), _BLOCK):
        block = instants[start : start + _BLOCK]
        rows = np.floor((g[block[:, None] + reach[None, :]] - y0) / dy).astype(np.int64)
        inside = (rows >= 0) & (rows < ROWS)
        flat = rows * COLUMNS + np.arange(COLUMNS)[None, :]
        counts += np.bincount(flat[inside], minlength=counts.size)
    return {
        "x0": -1.0,
        "dx": 1 / (COLUMNS // 2),
        "y0": float(y0),
        "dy": float(dy),
        "counts": counts.reshape(ROWS, COLUMNS).tolist(),
    }


def histogram(symbols: np.ndarray, y_range: tuple[float, float]) -> tuple[list[float], list[int]]:
    counts, edges = np.histogram(symbols, bins=HIST_BINS, range=y_range)
    centres = (edges[:-1] + edges[1:]) / 2
    return [round(float(c), 1) for c in centres], [int(c) for c in counts]


def _clean(value: float, digits: int):
    return round(float(value), digits) if math.isfinite(value) else None


def eyes(views: dict[str, np.ndarray], step: float) -> dict | None:
    """The eyes of several views of one signal (`{name: filtered signal}`, the first being the raw one that fixes the
    y range and the symbol phase). Returns None when the signal is too short or has no two levels, else
    `{"density": [...], "histogram": {...}, "figures": {view: {...}}, "matched": name}`; each density entry carries its
    own `figures` (fitted levels, eye SNR and opening). The last view is the matched one: the filter the decoder uses."""
    names = list(views)
    raw = views[names[0]]
    matched = names[-1]
    offset = best_offset(views[matched], step)
    if offset is None:
        return None
    # The y range comes from the raw view's levels at the chosen phase.
    probe = raw[instants(len(raw), step, offset)]
    if len(probe) < MIN_SYMBOLS:
        return None
    low, high = fit_levels(probe)
    if high - low <= 0:
        return None
    y_range = span(low, high)
    entries, figures, samples, snr_matched = [], {}, None, None
    for name in names:
        one = measure(views[name], step, offset, y_range)
        if one is None:
            return None
        figure = {
            "level_low_hz": _clean(one["level_low_hz"], 1),
            "level_high_hz": _clean(one["level_high_hz"], 1),
            "eye_snr_db": _clean(one["eye_snr_db"], 1),
            "eye_open": _clean(one["eye_open"], 3),
        }
        figures[name] = figure
        entries.append({"name": name, **one["density"], "figures": figure})
        if name == matched:
            samples, snr_matched = one["samples"], one["eye_snr_db"]
    centres, counts = histogram(samples, y_range)
    return {
        "density": entries,
        "histogram": {"name": "histogram", "unit": "symbols", "x_unit": "Hz", "x": centres, "y": counts},
        "figures": figures,
        "matched": matched,
        "eye_snr_raw": snr_matched,  # unrounded and may be inf: the reliability test reads this one
        "symbols": len(samples),
    }
