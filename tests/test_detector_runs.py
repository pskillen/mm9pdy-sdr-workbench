"""The detector's run rule: join hot windows first, then require enough hot time in the joined span."""

import numpy as np

from workbench.analysis import stream
from workbench.dsp import core


def _tdma_hot(seconds: float, on_s: float = 0.0275, period_s: float = 0.060, lead_s: float = 0.0) -> np.ndarray:
    """Per-10 ms-window hot flags for a DMR-style burst train: a window is hot when the burst covers at least half."""
    n = int(round(seconds / stream.WINDOW_S))
    hot = np.zeros(n, bool)
    for w in range(n):
        w0, w1 = w * stream.WINDOW_S, (w + 1) * stream.WINDOW_S
        phase0 = (w0 - lead_s) % period_s
        covered = 0.0
        for k in (-1, 0, 1):
            b0, b1 = k * period_s, k * period_s + on_s
            covered += max(0.0, min(phase0 + stream.WINDOW_S, b1) - max(phase0, b0))
        hot[w] = covered >= stream.WINDOW_S / 2
    return hot


def test_tdma_burst_train_is_one_keyup():
    hot = _tdma_hot(2.0)
    runs = core._runs(hot)
    assert all(b - a < stream.MIN_RUN for a, b in runs), "every burst alone is shorter than the minimum run"
    assert len(runs) >= 30
    keyups = stream._runs_with_gap_join(hot)
    assert len(keyups) == 1
    assert keyups[0][0] <= 2 and keyups[0][1] >= len(hot) - 4


def test_isolated_spikes_are_not_keyups():
    hot = np.zeros(300, bool)
    hot[[10, 40, 90, 150, 151, 220]] = True  # all far apart (more than the join gap)
    assert stream._runs_with_gap_join(hot) == []


def test_a_few_close_spikes_are_not_enough():
    hot = np.zeros(100, bool)
    hot[[10, 14, 18]] = True  # joined into one span, but only three hot windows
    assert stream._runs_with_gap_join(hot) == []


def test_a_solid_run_still_counts_and_a_short_one_does_not():
    hot = np.zeros(100, bool)
    hot[20:25] = True
    hot[60:64] = True
    assert stream._runs_with_gap_join(hot) == [(20, 25)]
