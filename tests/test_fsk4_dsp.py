import numpy as np
import pytest
from scipy import signal

from workbench.dsp import fsk4

LEVELS = np.array([-1.0, -1 / 3, 1 / 3, 1.0])


def _shaped(symbols, outer=2400.0, alpha=0.5):
    """Symbols (-1, -1/3, 1/3, 1 of an outer symbol) as a 192 kS/s frequency signal, through a unit-energy TX pulse."""
    impulses = np.zeros(len(symbols) * fsk4.SPS)
    impulses[:: fsk4.SPS] = symbols
    return signal.fftconvolve(impulses, fsk4.rrc_taps(alpha) * fsk4.SPS, "same") * outer


def _random(n, seed=3):
    return LEVELS[np.random.default_rng(seed).integers(0, 4, n)]


def test_an_ideal_pulse_pair_peaks_at_one():
    taps = fsk4.rrc_taps(0.5)
    assert signal.fftconvolve(taps * fsk4.SPS, taps)[len(taps) - 1] == pytest.approx(1.0, abs=1e-3)
    assert fsk4.SPS * np.sum(taps**2) == pytest.approx(1.0)


def test_fit_levels_finds_four_clusters():
    rng = np.random.default_rng(1)
    centres = np.array([-2400.0, -800.0, 800.0, 2400.0])
    samples = (centres[rng.integers(0, 4, 4000)] + rng.normal(0, 50, 4000)).astype(float)
    assert fsk4.fit_levels(samples) == pytest.approx(centres, abs=15)
    assert fsk4.fit_levels(samples, 7) == pytest.approx(centres, abs=30)


def test_the_symbol_rate_is_found_in_a_4800_baud_signal_and_not_in_a_tone():
    f = _shaped(_random(6000))
    rate, line = fsk4.sym_rate(f, fsk4.F4)
    assert rate == pytest.approx(4800, abs=2) and line > 50
    tone = 2400 * np.sin(2 * np.pi * 1000 * np.arange(len(f)) / fsk4.F4) + np.random.default_rng(4).normal(0, 5, len(f))
    tone_rate, tone_line = fsk4.sym_rate(tone, fsk4.F4)
    assert abs(tone_rate - 4800) > 48 or tone_line < 15


def test_the_matched_eye_reads_the_levels_and_the_raw_eye_reads_higher():
    f = _shaped(_random(6000))
    matched, _g, pv = fsk4.eye(f, 0.5)
    assert matched["outer_hz"] == pytest.approx(2400, rel=0.01)
    assert matched["inner_hz"] == pytest.approx(800, rel=0.01)
    assert matched["ratio"] == pytest.approx(1 / 3, abs=0.005)
    assert matched["eye_open"] > 0.95 and matched["eye_snr_db"] > 30
    assert matched["symbols"] == len(pv) and 0 <= matched["phase"] < fsk4.SPS
    raw, _, _ = fsk4.eye(f, None)
    assert raw["outer_hz"] == pytest.approx(2576, rel=0.015) and raw["eye_open"] < 0.5


def test_noise_closes_the_eye():
    f = _shaped(_random(6000)) + np.random.default_rng(2).normal(0, 600, 6000 * fsk4.SPS)
    quiet = fsk4.eye(_shaped(_random(6000)), 0.5)[0]
    noisy = fsk4.eye(f, 0.5)[0]
    assert noisy["eye_open"] < quiet["eye_open"] and noisy["eye_snr_db"] < quiet["eye_snr_db"] - 10


def test_the_preamble_reads_its_level_from_rms_and_the_matched_filter_not_the_raw_peak():
    f = _shaped(np.tile([1.0, -1.0], 3000))
    levels = fsk4.preamble_levels(f[fsk4.TRIM : -fsk4.TRIM])
    assert levels["raw_rms_hz"] == pytest.approx(2408, rel=0.02)
    assert levels["matched_hz"] == pytest.approx(2412, rel=0.02)
    assert levels["raw_peak_hz"] == pytest.approx(2400 * np.sqrt(2), rel=0.02)
    assert levels["raw_peak_hz"] / levels["matched_hz"] == pytest.approx(np.sqrt(2), rel=0.03)


def test_a_preamble_has_almost_no_symbols_near_zero_and_random_data_has_about_half():
    assert fsk4.inner_share(np.tile([2400.0, -2400.0], 500)) < 0.01
    assert 0.4 < fsk4.inner_share(_random(4000) * 2400) < 0.6


def test_the_response_of_an_ideal_signal_is_flat_and_its_gain_is_the_outer_deviation():
    f = _shaped(_random(8000))
    freq, h, coherence, gain = fsk4.dd_response(f)
    assert gain == pytest.approx(2400, rel=0.01)
    for hz in (35, 300, 2400, 3000):
        assert 20 * np.log10(h[np.argmin(np.abs(freq - hz))]) == pytest.approx(0, abs=0.3)
    assert coherence[np.argmin(np.abs(freq - 1000))] > 0.99


def test_a_low_pass_shows_up_in_the_response():
    b, a = signal.butter(2, 2500, fs=fsk4.F4)
    f = signal.lfilter(b, a, _shaped(_random(8000)))
    freq, h, _, _ = fsk4.dd_response(f)
    assert 20 * np.log10(h[np.argmin(np.abs(freq - 3400))]) < -3


def test_the_density_counts_every_trace_and_peaks_at_each_level_at_the_symbol_instant():
    f = _shaped(_random(3000))
    info, g, _ = fsk4.eye(f, 0.5)
    radius = fsk4.view_radius(fsk4.eye(f, None)[0]["levels_hz"])
    counts = np.array(fsk4.eye_density(g, info["instants"], radius))
    assert counts.shape == (fsk4.DENSITY_ROWS, fsk4.DENSITY_COLS)
    assert counts.sum() <= (info["symbols"] + 2) * fsk4.DENSITY_COLS and counts.min() >= 0
    step = 2 * radius / fsk4.DENSITY_ROWS
    column = counts[:, fsk4.SPS]
    for level in info["levels_hz"]:
        row = int((level + radius) / step)
        window = column[row - 4 : row + 5]
        assert abs(int(np.argmax(window)) - 4) <= 1


def test_the_histogram_has_sixty_bins_over_the_radius():
    centres, counts = fsk4.histogram(_random(2000) * 2400, 3600.0)
    assert len(centres) == len(counts) == fsk4.HIST_BINS == 60
    assert sum(counts) == 2000 and centres[0] == pytest.approx(-3540) and centres[-1] == pytest.approx(3540)


def test_the_view_radius_is_at_least_3600_and_a_multiple_of_100():
    assert fsk4.view_radius(np.array([-2576.0, 2576.0])) == 3900.0
    assert fsk4.view_radius(np.array([-1500.0, 1500.0])) == 3600.0


def test_the_ber_estimate_counts_the_coded_bits_of_each_kind_of_frame():
    frames = [
        {"kind": "LSF", "bit_errors": 3},
        {"kind": "stream", "bit_errors": 1},
        {"kind": "stream", "bit_errors": 0},
        {"kind": "EOT"},
    ]
    rate, bits, counted = fsk4.ber_estimate(frames)
    assert counted == 3
    assert bits == 368 + 2 * 272 and rate == pytest.approx(4 / bits)
    assert fsk4.ber_estimate([{"kind": "EOT"}]) == (None, 0, 0)
