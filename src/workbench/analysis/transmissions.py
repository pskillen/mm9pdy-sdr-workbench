"""Candidate transmissions inside one capped, gap-free key-up."""

from dataclasses import dataclass
from itertools import pairwise

import numpy as np

from workbench.analysis.stream import AUDIO_RATE, JOIN_GAP, WINDOW_AUDIO, _runs_with_gap_join

CONTEXT_SAMPLES = JOIN_GAP * WINDOW_AUDIO


@dataclass(frozen=True)
class TransmissionCandidate:
    """One RF interval and its decode context, as half-open 48 kHz offsets from the key-up start."""

    origin_s: float
    start: int
    stop: int
    context_start: int
    context_stop: int
    evidence: str  # "power" or "snr"
    hot_windows: int

    @property
    def t0_s(self) -> float:
        return self.origin_s + self.start / AUDIO_RATE

    @property
    def t1_s(self) -> float:
        return self.origin_s + self.stop / AUDIO_RATE

    @property
    def context_t0_s(self) -> float:
        return self.origin_s + self.context_start / AUDIO_RATE

    @property
    def context_t1_s(self) -> float:
        return self.origin_s + self.context_stop / AUDIO_RATE


def split(hot: np.ndarray, evidence: str, origin_s: float, sample_count: int) -> list[TransmissionCandidate]:
    """Join brief RF fades, then reserve disjoint decode contexts around the resulting intervals."""
    count, partial = divmod(sample_count, WINDOW_AUDIO)
    hot = hot[:count]
    runs = _runs_with_gap_join(hot)
    bounds = [(int(first) * WINDOW_AUDIO, int(last) * WINDOW_AUDIO) for first, last in runs]
    if bounds and bounds[-1][1] == count * WINDOW_AUDIO:
        # Carry the last complete hot window up to a cap inside the next window.
        bounds[-1] = (bounds[-1][0], bounds[-1][1] + partial)
    edges = [0, *((stop + start) // 2 for (_, stop), (start, _) in pairwise(bounds)), sample_count]
    return [
        TransmissionCandidate(
            origin_s,
            start,
            stop,
            max(edges[i], start - CONTEXT_SAMPLES),
            min(edges[i + 1], stop + CONTEXT_SAMPLES),
            evidence,
            int(np.count_nonzero(hot[first:last])),
        )
        for i, ((start, stop), (first, last)) in enumerate(zip(bounds, runs, strict=True))
    ]
