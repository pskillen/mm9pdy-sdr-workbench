"""Carrier fit, signed depth, playback and the AM gate on synthetic receive IQ."""

from __future__ import annotations

import wave

import numpy as np
import pytest

from tests.fsk4_helpers import lab_capture
from workbench.analysis import keyup_audio
from workbench.analysis.builtins import am
from workbench.analysis.builtins.fsk4 import Skipped
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.stream import detect
from workbench.sdk import synthetic

FS = 240_000
RATE = 48_000


def measure(tmp_path, iq, **options):
    path = tmp_path / "iq.u8"
    np.asarray(iq, np.uint8).tofile(path)
    detection = detect(path, FS, 50_000, threshold_db=10)
    audio = keyup_audio.load(detection, detection.keyups[0], path)
    return am.run(audio, **options)


def _wav(path):
    with wave.open(str(path), "rb") as stream:
        assert (stream.getnchannels(), stream.getsampwidth(), stream.getframerate()) == (1, 2, 16_000)
        return np.frombuffer(stream.readframes(stream.getnframes()), dtype="<i2")


@pytest.mark.parametrize(("offset", "amp"), [(-491.37, 12), (347.83, 42)])
def test_coherent_carrier_signed_depth_and_playback(tmp_path, offset, amp):
    iq = synthetic.am_voice(1.25, depth=0.6, tones=((1130, 1),), pauses=False, offset_hz=offset, amp=amp)
    folder = tmp_path / "am"
    result = measure(tmp_path, iq, n=3, voice_dir=folder)
    v = result["values"]
    assert v["carrier_offset_hz"] == pytest.approx(offset, abs=0.1)
    assert v["carrier_dbfs"] == pytest.approx(20 * np.log10(amp / 127.5), abs=0.1)
    assert v["positive_depth_pct"] == pytest.approx(60, abs=1)
    assert v["negative_depth_pct"] == pytest.approx(60, abs=1)
    assert v["mean_abs_depth_pct"] == pytest.approx(60 * 2 / np.pi, abs=0.5)
    assert v["audio_rms_pct"] == pytest.approx(60 / np.sqrt(2), abs=0.5)
    assert v["audio_bw_hz"] == pytest.approx(1130, abs=10)
    assert v["hum_share"] < 0.01
    assert v["over_modulation"] is False
    assert "audio_pause_contrast_db" not in v
    assert v["voice_file"] == "k03-voice.wav"
    samples = _wav(folder / v["voice_file"])
    assert len(samples) / 16_000 == v["voice_seconds"]
    assert v["voice_seconds"] == pytest.approx(v["analysed_s"], abs=0.001)
    assert np.max(np.abs(samples)) == 30_000
    bins = np.fft.rfftfreq(len(samples), 1 / 16_000)
    assert bins[np.argmax(np.abs(np.fft.rfft(samples * np.hanning(len(samples)))))] == pytest.approx(1130, abs=1)
    assert [s["name"] for s in result["series"]] == ["signed envelope", "audio spectrum"]
    assert result["units"]["carrier_offset_hz"] == "Hz"


@pytest.mark.parametrize(("depth", "over"), [(0.99, False), (1.0, False), (1.19, True), (1.65, True)])
def test_repeated_phase_reversals_need_margin(tmp_path, depth, over):
    iq = synthetic.am_voice(0.9, depth=depth, tones=((2400, 1),), pauses=False, offset_hz=-183, amp=43, snr_db=26)
    result = measure(tmp_path, iq)
    assert result["values"]["negative_depth_pct"] == pytest.approx(100 * depth, abs=2)
    assert result["values"]["over_modulation"] is over
    assert any("Over-modulation" in note for note in result["notes"]) is over
    if over:
        assert min(result["series"][0]["y"]) < -15


def test_pause_contrast_and_hum_share(tmp_path):
    iq = synthetic.am_voice(1.5, tones=((50, 0.3), (830, 0.6), (1500, 0.1)), offset_hz=63)
    v = measure(tmp_path, iq)["values"]
    assert v["hum_share"] == pytest.approx(0.3**2 / (0.3**2 + 0.6**2 + 0.1**2), abs=0.035)
    assert v["audio_pause_contrast_db"] >= 12


def test_explicit_bare_carrier_has_no_audio_or_modulation_metrics(tmp_path):
    iq = synthetic.am_voice(0.8, depth=0, offset_hz=499.8)
    auto = measure(tmp_path, iq)
    assert isinstance(auto, Skipped) and "No AM modulation" in auto.reason
    result = measure(tmp_path, iq, explicit=True, n=1, voice_dir=tmp_path / "am", near_gap=True)
    assert set(result["values"]) == {"carrier_dbfs", "carrier_offset_hz", "analysed_s"}
    assert result["values"]["carrier_offset_hz"] == pytest.approx(499.8, abs=0.1)
    assert any("Only the carrier" in note for note in result["notes"])
    assert any("missing" in note for note in result["notes"])
    assert not list(tmp_path.rglob("*.wav"))


def test_explicit_low_frequency_am_has_depth_but_no_voice_metrics(tmp_path):
    iq = synthetic.am_voice(1, depth=0.5, tones=((80, 1),), pauses=False)
    result = measure(tmp_path, iq, explicit=True, n=1, voice_dir=tmp_path / "am")
    v = result["values"]
    assert v["positive_depth_pct"] == pytest.approx(50, abs=1)
    assert v["hum_share"] > 0.99
    assert "audio_bw_hz" not in v and "voice_file" not in v
    assert any("No voice-band audio" in note for note in result["notes"])


@pytest.mark.parametrize(
    ("make_signal", "reason"),
    [
        (lambda: synthetic.am_voice(0.24), "Too short"),
        (lambda: synthetic.am_voice(0.6, offset_hz=620), "One sideband"),
        (lambda: synthetic.fm_voice(1.0, offset_hz=-270), "as in FM"),
        (lambda: synthetic.fm_voice(1.3, deviation_hz=145, offset_hz=195), "as in FM"),
        (lambda: synthetic.tone_burst(0.8, 0.5, -300, 45, 1200, amp=18, sigma=0.4), "as in FM"),
        (lambda: synthetic.tone_burst(0.8, 0.5, 300, 2400, 1200, amp=45, sigma=0.4), "as in FM"),
        (lambda: synthetic.fsk_burst(128, 1, 1200, offset_hz=1800, amp=14), "One sideband"),
        (lambda: synthetic.fsk_burst(128, 1, 1200, offset_hz=-1900, amp=45), "symbol clock"),
        (lambda: synthetic.fsk4_burst(1, 0.5, offset_hz=300), "symbol clock"),
        (lambda: lab_capture("ideal"), "symbol clock"),
    ],
)
def test_gate_keeps_other_signals_out_even_when_explicit(tmp_path, make_signal, reason):
    iq = make_signal()
    for explicit in (False, True):
        result = measure(tmp_path, iq, explicit=explicit)
        assert isinstance(result, Skipped) and reason in result.reason, result


def test_noise_and_single_sideband_are_not_am():
    t = np.arange(RATE) / RATE
    rng = np.random.default_rng(912)
    noise = rng.normal(size=len(t)) + 1j * rng.normal(size=len(t))
    for iq, reason in [
        (noise, "No steady AM carrier"),
        (30 + 10 * np.exp(-2j * np.pi * 850 * t) + noise, "One sideband"),
        (30 + 10 * np.exp(2j * np.pi * 850 * t) + noise, "One sideband"),
    ]:
        result = am.run(KeyAudio(iq.astype(np.complex64), 0, 0, len(t)), explicit=True)
        assert isinstance(result, Skipped) and reason in result.reason


def test_configured_filter_passes_and_rejects_tones_near_audio_edges(tmp_path):
    tones = ((130, 0.25), (330, 0.25), (1770, 0.25), (2150, 0.25))
    iq = synthetic.am_voice(1, depth=0.9, tones=tones, pauses=False)
    v = measure(tmp_path, iq, audio_bw_hz=1800, n=2, voice_dir=tmp_path)["values"]
    samples = _wav(tmp_path / v["voice_file"])
    t = np.arange(len(samples)) / 16_000

    def strength(hz):
        return abs(np.sum(samples * np.hanning(len(samples)) * np.exp(-2j * np.pi * hz * t)))

    assert strength(330) == pytest.approx(strength(1770), rel=0.02)
    assert strength(130) < strength(330) / 100
    assert strength(2150) < strength(1770) / 100
    assert v["audio_bw_hz"] == pytest.approx(1770, abs=10)


@pytest.mark.parametrize("value", [True, "3000", 1799, 4501, float("nan"), float("inf")])
def test_bandwidth_option_rejects_invalid_values(value):
    with pytest.raises(ValueError, match="1800 through 4500 Hz"):
        am.validate_audio_bw(value)


def test_cap_and_frequency_refinement_across_long_keyup():
    offset = -423.8715
    t = np.arange(RATE * 61) / RATE
    iq = ((25 + 9 * np.cos(2 * np.pi * 721 * t)) * np.exp(2j * np.pi * offset * t)).astype(np.complex64)
    result = am.run(KeyAudio(iq, 10, 0, len(iq)))
    assert result["values"]["analysed_s"] == 59.96
    assert result["values"]["carrier_offset_hz"] == pytest.approx(offset, abs=0.01)
    assert result["values"]["negative_depth_pct"] == pytest.approx(36, abs=0.2)
    assert any("first 60 s" in note for note in result["notes"])
    assert result["series"][0]["x"][0] >= 10.02
