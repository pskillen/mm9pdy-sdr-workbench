"""Detect DTMF in FM discriminator audio, whose samples are in Hz deviation.

Times are relative to the capture origin supplied by the caller. This is a
conservative detector, not a claim of Q.24 receiver compliance.
"""

from dataclasses import dataclass

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

LOW = np.array([697, 770, 852, 941])
HIGH = np.array([1209, 1336, 1477, 1633])
KEYS = ("123A", "456B", "789C", "*0#D")
# -38 dBFS RMS on the workbench WAV scale (5000 Hz maps to 30000).
FLOOR_HZ = 5000 * 32767 / 30000 * 10 ** (-38 / 20)


@dataclass(frozen=True)
class Digit:
    digit: str
    start_s: float
    end_s: float
    low_hz: float
    high_hz: float
    twist_db: float
    edge_truncated: bool
    uncertain: bool


def detect(samples: np.ndarray, rate: float, t0: float = 0.0) -> list[Digit]:
    """Return measured digits from a one-dimensional discriminator signal.

    The edge times are estimates (5 ms resolution), end exclusive. No input
    resampling is performed, so there is no aliasing from decimation.
    """
    x = np.asarray(samples, dtype=float)
    if x.ndim != 1 or not np.isfinite(rate) or rate < 4000 or not np.isfinite(t0):
        raise ValueError("Expected mono audio, a finite rate of at least 4000 Hz and a finite origin")
    if not np.all(np.isfinite(x)):
        raise ValueError("Audio must be finite")
    n, hop = round(rate * 0.02), max(1, round(rate * 0.005))
    if len(x) < n:
        return []
    # Removing a frame's DC before projecting makes carrier offset harmless.
    window = np.hanning(n)
    times = np.arange(n) / rate
    freqs = np.r_[LOW, HIGH]
    kernel = np.exp(-2j * np.pi * freqs[:, None] * times) * window
    frames = sliding_window_view(x, n)[::hop]
    labels = []
    for start in range(0, len(frames), 256):
        a = frames[start : start + 256].copy()
        a -= np.mean(a, axis=1)[:, None]
        p = np.abs(a @ kernel.T) ** 2 * (2 / window.sum()) ** 2 / 2
        total = (a * a) @ (window * window) / (window @ window)
        lo, hi = np.argmax(p[:, :4], axis=1), np.argmax(p[:, 4:], axis=1) + 4
        ix = np.arange(len(a))
        l, h = p[ix, lo], p[ix, hi]
        l2 = np.partition(p[:, :4], -2, axis=1)[:, -2]
        h2 = np.partition(p[:, 4:], -2, axis=1)[:, -2]
        twist = 10 * np.log10((h + 1e-30) / (l + 1e-30))
        ok = (
            (l > FLOOR_HZ**2)
            & (h > FLOOR_HZ**2)
            & (l > 3 * l2)
            & (h > 3 * h2)
            & (twist >= -8.5)
            & (twist <= 4.5)
            & (l + h > 0.70 * total)
        )
        labels.extend(KEYS[i][j - 4] if good else "" for i, j, good in zip(lo, hi, ok, strict=True))
    # Fill only short holes bounded by the same key.
    i = 0
    while i < len(labels):
        if labels[i]:
            i += 1
            continue
        j = i
        while j < len(labels) and not labels[j]:
            j += 1
        if i and j < len(labels) and labels[i - 1] == labels[j] and (j - i) * hop / rate <= 0.02001:
            labels[i:j] = [labels[j]] * (j - i)
        i = j
    events = []
    i = 0
    while i < len(labels):
        if not labels[i]:
            i += 1
            continue
        j = i + 1
        while j < len(labels) and labels[j] == labels[i]:
            j += 1
        # Centres at half a window; compensate the half-window detection margin.
        begin = max(0, i * hop + n // 2 - hop // 2)
        end = min(len(x), (j - 1) * hop + n // 2 + hop // 2)
        if i == 0:
            begin = 0
        if j == len(labels):
            end = len(x)
        if (end - begin) / rate >= 0.029:
            event = _measure(x, rate, t0, begin, end, labels[i])
            if event is not None:
                events.append(event)
        i = j
    # A new key needs a real pause. Reject the latter when the gap is too short.
    accepted = []
    for event in events:
        if accepted and event.start_s - accepted[-1].end_s < 0.040:
            continue
        accepted.append(event)
    return accepted


def _measure(x: np.ndarray, rate: float, t0: float, begin: int, end: int, key: str) -> Digit | None:
    row = next(i for i, keys in enumerate(KEYS) if key in keys)
    col = KEYS[row].index(key)
    measure_end = min(end, begin + round(0.2 * rate))
    y = x[begin:measure_end].copy()
    y -= y.mean()
    w = np.hanning(len(y))
    # Zero padding interpolates the peak; search beyond the rejection boundary.
    size = 1 << (max(len(y) * 8, 4096) - 1).bit_length()
    spectrum = np.abs(np.fft.rfft(y * w, n=size))
    axis = np.fft.rfftfreq(size, 1 / rate)
    levels = []
    offsets = []
    for nominal in (LOW[row], HIGH[col]):
        band = np.flatnonzero((axis >= nominal * 0.95) & (axis <= nominal * 1.05))
        peak = band[np.argmax(spectrum[band])]
        offsets.append(abs(axis[peak] / nominal - 1))
        levels.append(float(spectrum[peak] * np.sqrt(2) / w.sum()))
    if max(offsets) >= 0.032:
        return None
    twist = float(20 * np.log10(levels[1] / levels[0]))
    if not -8.5 <= twist <= 4.5:
        return None
    edge = begin == 0 or end == len(x)
    return Digit(
        key,
        t0 + begin / rate,
        t0 + end / rate,
        *levels,
        twist,
        edge,
        edge or max(offsets) > 0.015 or not -8 <= twist <= 4,
    )
