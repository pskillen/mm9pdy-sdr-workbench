"""The detector's run rule: join hot windows first, then require enough hot time in the joined span."""

import numpy as np
import pytest

from workbench.analysis import stream
from workbench.dsp import core


def _tdma_hot(seconds: float, on_s: float = 0.0275, period_s: float = 0.060, lead_s: float = 0.0) -> np.ndarray:
    """Per-10 ms-window hot flags for a DMR-style burst train: a window is hot when the burst covers at least half."""
    n = round(seconds / stream.WINDOW_S)
    hot = np.zeros(n, bool)
    for w in range(n):
        w0 = w * stream.WINDOW_S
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


def test_a_keyup_filling_most_of_the_capture_is_found(make_run, analyse):
    """A transmission over 80% of the capture puts the 20th percentile on the signal; the quiet windows set the floor."""
    from workbench.sdk import synthetic

    iq = synthetic.tone_burst(4.0, 0.3, 0.0, 2000.0, 1000.0, amp=50, seed=11)
    summary, _, detector = analyse(make_run(iq))
    assert detector["values"]["floor_from"] == "quiet"
    assert len(summary["keyups"]) == 1
    keyup = summary["keyups"][0]
    assert keyup["t0"] == pytest.approx(0.3, abs=0.08)
    assert keyup["length_s"] == pytest.approx(4.0, abs=0.1)


def test_a_capture_that_is_all_transmission_is_one_keyup(make_run, analyse):
    """No quiet window at all: the SNR trace decides which windows are hot."""
    from workbench.sdk import synthetic

    iq = synthetic.tone_burst(2.0, 0.0, 0.0, 2000.0, 1000.0, amp=50, seed=12)
    summary, _, detector = analyse(make_run(iq))
    assert detector["values"]["floor_from"] == "snr"
    assert len(summary["keyups"]) == 1
    assert summary["keyups"][0]["length_s"] > 1.8


def test_a_capture_with_plenty_of_quiet_keeps_the_whole_capture_floor(make_run, analyse):
    from workbench.sdk import synthetic

    iq = synthetic.tone_burst(1.0, 1.0, 0.0, 2000.0, 1000.0, amp=50, seed=13)
    summary, _, detector = analyse(make_run(iq))
    assert detector["values"]["floor_from"] == "capture"
    assert len(summary["keyups"]) == 1


def test_noise_alone_has_no_keyups(make_run, analyse):
    from workbench.sdk import synthetic

    iq = synthetic.tone_burst(0.0, 1.5, 0.0, 0.0, 0.0, amp=0, seed=14)
    summary, _, detector = analyse(make_run(iq))
    assert detector["values"]["floor_from"] == "capture"
    assert summary["keyups"] == []


def test_a_noise_floor_that_reads_a_few_db_of_snr_is_still_quiet():
    """A centred channel or the dongle's filter shape can lift the noise-only SNR to about 5 dB (a real M17 run)."""
    rng = np.random.default_rng(5)
    snr = np.where(np.arange(1000) < 800, 4.9 + rng.normal(0, 0.8, 1000), 35.0)
    power = np.where(np.arange(1000) < 800, 1.0, 1000.0)
    floor, source, base = stream._floor(power, snr)
    assert source == "capture"
    assert base == pytest.approx(4.9, abs=1.5)
    assert floor == pytest.approx(1.0)


def test_all_on_air_still_reads_a_sensible_level(make_run, analyse):
    """With no quiet window the floor is estimated from power and SNR, so level_db is not the signal against itself."""
    from workbench.sdk import synthetic

    _, lead_levels, _ = analyse(
        make_run(synthetic.tone_burst(2.0, 0.5, 0.0, 2000.0, 1000.0, amp=50, seed=12), name="lead")
    )
    _, all_levels, detector = analyse(
        make_run(synthetic.tone_burst(2.0, 0.0, 0.0, 2000.0, 1000.0, amp=50, seed=12), name="all")
    )
    assert detector["values"]["floor_from"] == "snr"
    assert all_levels["1"]["values"]["level_db"] == pytest.approx(lead_levels["1"]["values"]["level_db"], abs=4.0)


def test_detector_options_join_fades_and_keep_recorder_segments(tmp_path):
    from workbench.sdk import synthetic

    rate = 240_000
    iq = synthetic.am_voice(3.0, pad=0.5, seed=22)
    raw = np.frombuffer(iq, dtype=np.uint8).copy()
    for start in (1.2, 2.2):
        raw[round(start * rate) * 2 : round((start + 0.3) * rate) * 2] = 127
    path = tmp_path / "iq.u8"
    path.write_bytes(raw.tobytes())

    def detect(**options):
        return stream.detect(path, rate, 50_000, **options)

    assert len(detect().keyups) == 3
    assert len(detect(hang_s=1).keyups) == 1
    whole = detect(whole_capture=True)
    assert [(k.t0, k.t1) for k in whole.keyups] == [(0, 4.0)]
    split = detect(whole_capture=True, gaps=[{"at_s": 2.0, "missing_samples": rate // 10}])
    assert len(split.keyups) == 2
    assert split.keyups[0].near_gap and split.keyups[1].after_gap
    assert len(whole.power[0]) and len(whole.snr[0])
