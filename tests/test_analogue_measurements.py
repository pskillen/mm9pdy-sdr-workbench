"""Known-input controls for the analyser warnings, independent of the SDK modulator."""

import numpy as np
import pytest

from workbench.analysis import keyup_audio
from workbench.analysis.builtins import fm, levels, ssb
from workbench.analysis.stream import detect
from workbench.sdk.synthetic import to_u8

RATE = 240_000
T = np.arange(RATE) / RATE


def _capture(tmp_path, wave, db):
    rng = np.random.default_rng(954)
    iq = np.pad(wave, RATE // 4) * np.exp(2j * np.pi * 50_000 * np.arange(len(wave) + RATE // 2) / RATE)
    iq += (rng.normal(size=len(iq)) + 1j * rng.normal(size=len(iq))) * np.sqrt(RATE / 25_000 * 10 ** (-db / 10))
    path = tmp_path / "iq.u8"
    to_u8(32 * iq).tofile(path)
    det = detect(path, RATE, 50_000)
    (key,) = det.keyups
    return det, key, path


def _tone(peak, sub=0):
    hz = 300 + peak * np.sin(2 * np.pi * 1000 * T) + sub * np.sin(2 * np.pi * 250.3 * T)
    return np.exp(2j * np.pi * np.cumsum(hz) / RATE)


@pytest.mark.parametrize("peak", [4000, 4500, 5000])
def test_offset_centres_on_carrier_even_with_stronger_sidebands(tmp_path, peak):
    capture = _capture(tmp_path, _tone(peak), 40)
    for bw in (12_500, 25_000):
        assert levels.run(*capture, bandwidth_hz=bw)["values"]["offset_hz"] == pytest.approx(300, abs=3)


@pytest.mark.parametrize("db,peak", [(20, 2500), (15, 2500), (20, 3000)])
def test_noisy_limit_retains_observed_peak_and_checks_sine(tmp_path, db, peak):
    audio = keyup_audio.load(*_capture(tmp_path, _tone(peak), db))
    v = fm.run(audio)["values"]
    assert v["peak_dev_hz"] > peak + 100
    assert v["sine_peak_hz"] == pytest.approx(peak, abs=10)
    assert v["over_deviation"] is (peak > 2500)


def test_noise_and_a_joined_gap_are_not_modulation_measurements(tmp_path):
    dead = levels.run(*_capture(tmp_path, _tone(0), 20))["values"]
    assert dead["rms_dev_audio_hz"] > 70 and dead["silent"]
    wave = _tone(0)
    wave[100_000:109_600] = 0
    gap = levels.run(*_capture(tmp_path, wave, 40))
    assert gap["values"]["peak_dev_hz"] > 10_000
    assert any("gaps" in note for note in gap["notes"])


def test_ctcss_near_filter_edge(tmp_path):
    audio = keyup_audio.load(*_capture(tmp_path, _tone(1600, 300), 40))
    assert fm.run(audio)["values"]["ctcss_dev_hz"] == pytest.approx(300, abs=2)


@pytest.mark.parametrize("side,sign", [("usb", 1), ("lsb", -1)])
def test_fixed_multitone_beats_are_not_a_digital_clock(tmp_path, side, sign):
    x = sum(np.exp(sign * 2j * np.pi * T * h) for h in (500, 1100, 2300)) / np.sqrt(3)
    audio = keyup_audio.load(*_capture(tmp_path, x + 10 ** (-24 / 20) * x.conj() + 0.1, 45))
    v = ssb.run(audio, expect=True, sideband=side)["values"]
    assert v["opposite_sideband_suppression_db"] == pytest.approx(24, abs=0.1)
