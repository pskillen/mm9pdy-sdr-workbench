"""One key-up as 48 kHz complex baseband, shared by the spectra, audio and fsk2 analysers.

The span is the key-up plus 200 ms of context either side (clipped at the capture or a recorder gap), the same span
`levels` uses. It is built in chunks, so reading it never needs more than one chunk of raw IQ at a time. The baseband
itself is kept (a minute is 23 MB), which is why a key-up longer than `MAX_KEYUP_S` is cut and says so.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import numpy as np

from workbench.analysis import transmissions
from workbench.analysis.stream import (
    AUDIO_RATE,
    CONTEXT_WINDOWS,
    WINDOW_AUDIO,
    WINDOW_S,
    Detection,
    KeyUp,
    ratio,
    to_audio,
    window_raw,
)
from workbench.dsp import core, text

MAX_KEYUP_S = 120.0
_CHUNK_SAMPLES = 1_000_000
_PAD = 2048


@dataclass
class KeyAudio:
    bb: np.ndarray  # complex64 at 48 kHz, the span including context
    t0: float  # capture time of bb[0], seconds
    a0: int  # first sample of the key-up inside bb
    a1: int  # end of the key-up inside bb (exclusive)
    truncated_s: float | None = None  # set when the key-up was longer than MAX_KEYUP_S: the length analysed
    hot_windows: np.ndarray | None = None  # complete windows from a0, up to the requested candidate cap
    hot_source: str = "power"
    text_rates: tuple[float, ...] = text.DEFAULT_RATES

    @property
    def rate(self) -> int:
        return AUDIO_RATE

    @cached_property
    def freq(self) -> np.ndarray:
        """Instantaneous frequency in hertz, one sample shorter than `bb`."""
        return core.fm_demod(self.bb, AUDIO_RATE)

    @cached_property
    def offset(self) -> float:
        """Median frequency over the key-up (the prototype's `offset`)."""
        inside = self.freq[self.a0 : max(self.a0, self.a1 - 1)]
        return float(np.median(inside)) if len(inside) else 0.0

    @property
    def core_freq(self) -> np.ndarray:
        return self.freq[self.a0 : max(self.a0, self.a1 - 1)]

    @cached_property
    def text_scan(self) -> list[dict]:
        """Share one bounded TEXT search between the two packet formats."""
        return text.scan(self.core_freq, self.text_rates)

    @cached_property
    def centred(self) -> np.ndarray:
        """Frequency with the key-up's median offset removed, over the whole span."""
        return self.freq - self.offset

    def capped_sample_count(self, n_cap: int) -> int:
        """Complex samples in the key-up prefix that supplies up to `n_cap` discriminator samples."""
        return min(n_cap + 1, self.a1 - self.a0)

    def transmission_candidates(self, n_cap: int) -> list[transmissions.TransmissionCandidate]:
        """RF candidates in the capped prefix, ordered by capture time. An empty list means no usable RF evidence."""
        if self.hot_windows is None:
            return []
        return transmissions.split(
            self.hot_windows, self.hot_source, self.t0 + self.a0 / self.rate, self.capped_sample_count(n_cap)
        )


def load(det: Detection, keyup: KeyUp, iq_path: Path, candidate_windows: int | None = None) -> KeyAudio:
    mm = np.memmap(iq_path, dtype=np.uint8, mode="r", shape=(2 * det.total_samples,))
    audio = load_span(  # the baseband is built into new arrays, so nothing keeps the map alive afterwards
        lambda lo, hi: mm[2 * lo : 2 * hi],
        det.sample_rate,
        det.offset_hz,
        det.segments[keyup.segment],
        det.window_count(keyup.segment),
        keyup.w0,
        keyup.w1,
    )
    windows = (audio.a1 - audio.a0) // WINDOW_AUDIO
    if candidate_windows is not None:
        windows = min(windows, candidate_windows)
    if windows:
        audio.hot_windows = det.hot_between(keyup, windows)
    audio.hot_source = "snr" if det.floor_from == "snr" else "power"
    return audio


def load_span(
    read_raw: Callable[[int, int], np.ndarray],
    rate: int,
    offset_hz: float,
    segment: tuple[int, int],
    nwin_seg: int,
    w0: int,
    w1: int,
) -> KeyAudio:
    """The 48 kHz baseband of a key-up spanning windows [w0, w1) of a gap-free `segment` (sample indices) of
    `nwin_seg` windows. `read_raw(start, stop)` returns the raw uint8 pairs of samples [start, stop): the worker hands
    in a slice of one memmap, a plug-in's process maps only the span it needs."""
    truncated = None
    if (w1 - w0) * WINDOW_S > MAX_KEYUP_S:
        w1 = w0 + round(MAX_KEYUP_S / WINDOW_S)
        truncated = MAX_KEYUP_S
    lo_w, hi_w = max(0, w0 - CONTEXT_WINDOWS), min(nwin_seg, w1 + CONTEXT_WINDOWS)
    seg_start, seg_end = segment
    win = window_raw(rate)
    _, down = ratio(rate)
    pad = -(-_PAD // down) * down
    step = max(1, _CHUNK_SAMPLES // win)
    parts = []
    for c0 in range(lo_w, hi_w, step):
        c1 = min(hi_w, c0 + step)
        lo, hi = seg_start + c0 * win, seg_start + c1 * win
        read_start, read_stop = max(seg_start, lo - pad), min(seg_end, hi + pad)
        parts.append(to_audio(read_raw(read_start, read_stop), read_start, rate, offset_hz, lo, hi))
    bb = np.concatenate(parts) if parts else np.zeros(0, np.complex64)
    a0 = (w0 - lo_w) * WINDOW_AUDIO
    a1 = a0 + (w1 - w0) * WINDOW_AUDIO
    return KeyAudio(bb, segment[0] / rate + lo_w * WINDOW_S, a0, min(a1, len(bb)), truncated)
