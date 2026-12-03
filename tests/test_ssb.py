"""Signed SSB measurements, playback, mode refusal and detector fragment boundaries."""

from __future__ import annotations

import wave

import numpy as np
import pytest

from workbench.analysis import keyup_audio
from workbench.analysis.builtins import am, ssb
from workbench.analysis.builtins.fsk4 import Skipped
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.stream import detect
from workbench.sdk import synthetic

FS = 240_000
RATE = 48_000
TONES = ((820, 1), (1660, 0.6), (2310, 0.35))


def _load(tmp_path, iq):
    path = tmp_path / "iq.u8"
    np.asarray(iq, np.uint8).tofile(path)
    detection = detect(path, FS, 50_000, threshold_db=10)
    return [(key, keyup_audio.load(detection, key, path)) for key in detection.keyups]


def _measure(tmp_path, iq, **options):
    [(_, fragment)] = _load(tmp_path, iq)
    return ssb.run(fragment, **options)


def _wav(path):
    with wave.open(str(path), "rb") as stream:
        assert (stream.getnchannels(), stream.getsampwidth(), stream.getframerate()) == (1, 2, 16_000)
        return np.frombuffer(stream.readframes(stream.getnframes()), dtype="<i2")


def _tone_amplitudes(samples, tones):
    sample_times = np.arange(len(samples)) / 16_000
    windowed = samples * np.hanning(len(samples))
    return np.array([abs(windowed @ np.exp(-2j * np.pi * tone * sample_times)) for tone in tones])


@pytest.mark.parametrize(("sideband", "sign", "offset", "amp"), [("usb", 1, 83.4, 14), ("lsb", -1, -106.7, 39)])
def test_signed_measurements_and_selected_audio(tmp_path, sideband, sign, offset, amp):
    iq = synthetic.ssb_voice(
        0.8,
        sideband=sideband,
        tones=TONES,
        pauses=False,
        offset_hz=offset,
        amp=amp,
        residual_carrier_dbc=-21,
        mirror_dbc=-17,
    )
    result = _measure(tmp_path, iq, n=3, voice_dir=tmp_path)
    assert not isinstance(result, Skipped), result
    v = result["values"]
    assert (v["sideband"], v["sideband_source"]) == (sideband, "detected")
    assert v["residual_carrier_dbc"] == pytest.approx(-21, abs=0.35)
    assert v["opposite_sideband_suppression_db"] == pytest.approx(17, abs=0.35)
    rms_power = amp**2 * sum(weight**2 for _, weight in TONES)
    assert v["mean_power_dbfs"] == pytest.approx(10 * np.log10(rms_power / 127.5**2), abs=0.2)
    theoretical_crest = 10 * np.log10(sum(weight for _, weight in TONES) ** 2 * amp**2 / rms_power)
    assert v["crest_factor_db"] == pytest.approx(theoretical_crest, abs=0.35)
    assert v["peak_envelope_dbfs"] - v["mean_power_dbfs"] == pytest.approx(v["crest_factor_db"], abs=0.011)
    assert v["audio_low_hz"] == pytest.approx(TONES[0][0] + sign * offset, abs=9)
    assert v["audio_high_hz"] == pytest.approx(TONES[-1][0] + sign * offset, abs=9)
    # The farthest mirror tone holds less than 0.5% of RF power. The second mirror tone crosses that percentile.
    assert v["rf_occupied_bw_hz"] == pytest.approx(TONES[-1][0] + TONES[1][0], abs=20)
    assert result["units"]["residual_carrier_dbc"] == "dBc"
    rf, envelope = result["series"]
    assert rf["name"] == "RF spectrum"
    strongest = rf["x"][np.argmax(rf["y"])]
    assert strongest == pytest.approx(sign * TONES[0][0] + offset, abs=3)
    assert rf["x"][0] < 0 < rf["x"][-1]
    assert envelope["name"] == "envelope power"
    assert 1 < len(envelope["x"]) <= 300
    assert v["voice_file"] == "k03-voice.wav"
    samples = _wav(tmp_path / v["voice_file"])
    assert len(samples) / 16_000 == v["voice_seconds"] == pytest.approx(v["analysed_s"])
    assert np.max(np.abs(samples)) == 30_000
    wanted = [hz + sign * offset for hz, _ in TONES]
    mirror = [hz - sign * offset for hz, _ in TONES]
    strengths = _tone_amplitudes(samples, wanted)
    assert strengths / strengths[0] == pytest.approx([weight for _, weight in TONES], abs=0.02)
    assert np.max(_tone_amplitudes(samples, mirror)) < strengths[0] / 100


def test_floor_limited_values_are_missing(tmp_path):
    iq = synthetic.ssb_voice(0.85, pauses=False, tones=TONES, snr_db=19, residual_carrier_dbc=-65, mirror_dbc=-65)
    result = _measure(tmp_path, iq)
    assert not isinstance(result, Skipped), result
    v = result["values"]
    assert "residual_carrier_dbc" not in v and "opposite_sideband_suppression_db" not in v
    assert "voice_file" not in v and "voice_seconds" not in v
    assert v["rf_occupied_bw_hz"] == pytest.approx(TONES[-1][0] - TONES[0][0], abs=20)
    assert any("residual carrier" in note for note in result["notes"])
    assert any("opposite sideband" in note for note in result["notes"])


def test_only_a_fixed_explicit_sideband_accepts_a_test_tone(tmp_path):
    iq = synthetic.ssb_voice(0.34, sideband="lsb", tones=((1010, 1),), pauses=False, amp=18, snr_db=18)
    [(_, audio)] = _load(tmp_path, iq)
    for options in ({}, {"explicit": True}, {"sideband": "lsb"}):
        skipped = ssb.run(audio, **options)
        assert isinstance(skipped, Skipped) and "Only one spectral line" in skipped.reason
    mismatch = ssb.run(audio, sideband="usb", explicit=True)
    assert isinstance(mismatch, Skipped) and "other sideband" in mismatch.reason
    fixed = ssb.run(audio, sideband="lsb", explicit=True, n=1, voice_dir=tmp_path)
    assert not isinstance(fixed, Skipped), fixed
    assert fixed["values"]["sideband_source"] == "project"
    assert fixed["values"]["crest_factor_db"] < 1
    assert fixed["values"]["audio_low_hz"] == pytest.approx(1010, abs=8)


@pytest.mark.parametrize(("suppression", "auto", "explicit_auto"), [(6.5, False, True), (2.5, False, False)])
def test_auto_margin_and_explicit_weak_suppression(tmp_path, suppression, auto, explicit_auto):
    iq = synthetic.ssb_voice(0.7, tones=TONES, amp=18, pauses=False, mirror_dbc=-suppression)
    [(_, audio)] = _load(tmp_path, iq)
    assert (not isinstance(ssb.run(audio), Skipped)) is auto
    assert (not isinstance(ssb.run(audio, explicit=True), Skipped)) is explicit_auto
    result = ssb.run(audio, explicit=True, sideband="usb")
    assert not isinstance(result, Skipped), result
    assert result["values"]["opposite_sideband_suppression_db"] == pytest.approx(suppression, abs=0.2)


def test_fixed_sideband_mismatch_can_distinguish_resolvable_leakage(tmp_path):
    iq = synthetic.ssb_voice(0.7, tones=TONES, amp=22, pauses=False, mirror_dbc=-18)
    result = _measure(tmp_path, iq, explicit=True, sideband="lsb")
    assert isinstance(result, Skipped) and "other sideband" in result.reason


def test_dial_guard_edge_does_not_truncate_the_residual_line(tmp_path):
    iq = synthetic.ssb_voice(0.8, tones=TONES, pauses=False, offset_hz=149.2, residual_carrier_dbc=-16)
    result = _measure(tmp_path, iq)
    assert not isinstance(result, Skipped), result
    v = result["values"]
    assert v["residual_carrier_dbc"] == pytest.approx(-16, abs=0.2)
    assert v["rf_occupied_bw_hz"] == pytest.approx(TONES[-1][0], abs=15)


def test_interrupted_near_dial_line_is_not_a_persistent_carrier():
    t = np.arange(RATE) / RATE
    wanted = 15 * sum(weight * np.exp(2j * np.pi * hz * t) for hz, weight in TONES)
    short_line = 8 * np.exp(2j * np.pi * 40 * t) * ((t >= 0.45) & (t < 0.55))
    rng = np.random.default_rng(12)
    noise = rng.normal(size=len(t)) + 1j * rng.normal(size=len(t))
    iq = (wanted + short_line + noise).astype(np.complex64)
    result = ssb.run(KeyAudio(iq, 0, 0, len(iq)))
    assert not isinstance(result, Skipped), result
    assert "residual_carrier_dbc" not in result["values"]


def test_switching_sideband_is_inconclusive():
    t = np.arange(RATE // 2) / RATE
    usb = 18 * sum(weight * np.exp(2j * np.pi * hz * t) for hz, weight in TONES)
    iq = np.concatenate((usb, usb.conj())).astype(np.complex64)
    result = ssb.run(KeyAudio(iq, 0, 0, len(iq)), explicit=True)
    assert isinstance(result, Skipped) and "consistently stronger" in result.reason


@pytest.mark.parametrize(("offset", "amp"), [(-2250, 12), (1900, 46), (90, 20)])
@pytest.mark.parametrize("mode", ["am", "fm", "fm-tone", "2fsk", "4fsk"])
def test_other_modes_do_not_pass_ssb_gate(tmp_path, offset, amp, mode):
    match mode:
        case "am":
            iq = synthetic.am_voice(0.66, offset_hz=offset, amp=amp, snr_db=27)
        case "fm":
            iq = synthetic.fm_voice(0.66, offset_hz=offset, snr_db=24)
            if amp != 40:
                iq = np.rint((iq.astype(float) - 127.5) * amp / 40 + 127.5).astype(np.uint8)
        case "fm-tone":
            iq = synthetic.tone_burst(0.66, 0.5, offset, 700, 900, amp=amp, sigma=0.9)
        case "2fsk":
            iq = synthetic.fsk_burst(128, 3, 1200, offset_hz=offset, deviation_hz=1100, amp=amp, sigma=0.9)
        case "4fsk":
            iq = synthetic.fsk4_burst(0.66, 0.5, offset_hz=offset, outer_hz=1550, snr_db=26)
            iq = np.rint((iq.astype(float) - 127.5) * amp / 40 + 127.5).astype(np.uint8)
    [(_, audio)] = _load(tmp_path, iq)
    for options in (
        {},
        {"explicit": True},
        {"explicit": True, "sideband": "usb"},
        {"explicit": True, "sideband": "lsb"},
    ):
        result = ssb.run(audio, **options)
        assert isinstance(result, Skipped), (mode, offset, options, result["values"])


@pytest.mark.parametrize(("sideband", "amp", "offset"), [("usb", 4, -80), ("lsb", 52, 125), ("usb", 20, 0)])
def test_ssb_passes_its_gate_and_is_refused_by_am(tmp_path, sideband, amp, offset):
    iq = synthetic.ssb_voice(
        0.65,
        sideband=sideband,
        amp=amp,
        offset_hz=offset,
        residual_carrier_dbc=-19,
        snr_db=20,
        pauses=False,
    )
    [(_, audio)] = _load(tmp_path, iq)
    result = ssb.run(audio)
    assert not isinstance(result, Skipped), result
    assert result["values"]["sideband"] == sideband
    assert isinstance(am.run(audio, explicit=True), Skipped)


@pytest.mark.parametrize(("offset", "sideband"), [(-2100, "lsb"), (2100, "usb")])
def test_fsk_burst_edges_cannot_supply_ssb_amplitude_evidence(tmp_path, offset, sideband):
    iq = synthetic.dmr_voice(2, rf_hz=50_000 + offset, snr_db=26)
    [(_, audio)] = _load(tmp_path, iq)
    result = ssb.run(audio, sideband=sideband, explicit=True)
    assert isinstance(result, Skipped) and ("symbol clock" in result.reason or "too steady" in result.reason)


def test_wide_channel_noise_and_carrier_do_not_pass():
    rng = np.random.default_rng(4691)
    noise = rng.normal(size=RATE) + 1j * rng.normal(size=RATE)
    for iq in (noise, noise + 20):
        for sideband in ("auto", "usb", "lsb"):
            result = ssb.run(KeyAudio(iq.astype(np.complex64), 0, 0, len(iq)), sideband=sideband, explicit=True)
            assert isinstance(result, Skipped) and "above the noise" in result.reason


def test_voice_filter_edges_limit_width_and_audio_edges(tmp_path):
    tones = ((130, 0.4), (330, 0.8), (1140, 1), (1770, 0.8), (2020, 0.4))
    iq = synthetic.ssb_voice(0.9, tones=tones, amp=23, pauses=False, snr_db=44)
    result = _measure(tmp_path, iq, audio_bw_hz=1800, n=2, voice_dir=tmp_path)
    assert not isinstance(result, Skipped), result
    v = result["values"]
    assert not {"rf_occupied_bw_hz", "audio_low_hz", "audio_high_hz"} & v.keys()
    assert any("analysis filter edge" in note for note in result["notes"])
    samples = _wav(tmp_path / v["voice_file"])
    strengths = _tone_amplitudes(samples, [hz for hz, _ in tones])
    assert strengths[[1, 3]] / strengths[2] == pytest.approx([0.8, 0.8], abs=0.01)
    assert all(strengths[[0, 4]] < strengths[2] / 100)


def test_short_and_long_speech_pauses_keep_detector_fragment_boundaries(tmp_path):
    iq = synthetic.ssb_voice(0.96, pad=0.2, pauses=((0.23, 0.26), (0.50, 0.65), (0.73, 0.88)))
    fragments = _load(tmp_path, iq)
    assert [(key.n, key.w0, key.w1) for key, _ in fragments] == [(1, 20, 70), (2, 85, 93), (3, 108, 116)]
    results = [ssb.run(audio, n=key.n, voice_dir=tmp_path) for key, audio in fragments]
    assert [result.reason for result in results[1:]] == ["Too short to measure SSB audio."] * 2
    assert len(_wav(tmp_path / "k01-voice.wav")) == 7360
    assert len(list(tmp_path.glob("*.wav"))) == 1


def test_distinct_long_fragments_have_separate_audio(tmp_path):
    iq = synthetic.ssb_voice(1.1, pad=0.2, sideband="lsb", pauses=((0.32, 0.35), (0.55, 0.70)))
    fragments = _load(tmp_path, iq)
    assert [(key.n, key.w0, key.w1) for key, _ in fragments] == [(1, 20, 75), (2, 90, 130)]
    for key, audio in fragments:
        result = ssb.run(audio, n=key.n, voice_dir=tmp_path)
        assert not isinstance(result, Skipped), result
        assert result["values"]["sideband"] == "lsb"
        assert result["values"]["voice_seconds"] == pytest.approx(key.length_s - 0.04)
        assert len(_wav(tmp_path / f"k{key.n:02d}-voice.wav")) == round(16_000 * (key.length_s - 0.04))


def test_fixed_minimum_checked_after_trim():
    t = np.arange(round(RATE * 0.14)) / RATE
    iq = (20 * np.exp(2j * np.pi * 920 * t)).astype(np.complex64)
    result = ssb.run(KeyAudio(iq, 0, 0, len(iq)), explicit=True, sideband="usb")
    assert not isinstance(result, Skipped), result
    assert result["values"]["analysed_s"] == 0.1
    skipped = ssb.run(KeyAudio(iq, 0, 0, len(iq) - 1), explicit=True, sideband="usb")
    assert isinstance(skipped, Skipped) and "Too short" in skipped.reason


def test_duration_cap_and_gap_notes():
    t = np.arange(RATE * 61) / RATE
    iq = (17 * sum(weight * np.exp(2j * np.pi * hz * t) for hz, weight in TONES)).astype(np.complex64)
    result = ssb.run(KeyAudio(iq, 10, 0, len(iq)), near_gap=True)
    assert not isinstance(result, Skipped), result
    assert result["values"]["analysed_s"] == 59.96
    assert any("first 60 s" in note for note in result["notes"])
    assert any("missing" in note for note in result["notes"])


@pytest.mark.parametrize("value", [True, "3000", 1799, 4501, float("nan"), float("inf")])
def test_bandwidth_option_rejects_invalid_values(value):
    with pytest.raises(ValueError, match="1800 through 4500 Hz"):
        ssb.validate_audio_bw(value)


@pytest.mark.parametrize("value", ["USB", "dsb", False, 3000, ["lsb"]])
def test_sideband_option_rejects_invalid_values(value):
    with pytest.raises(ValueError, match="auto, usb or lsb"):
        ssb.validate_sideband(value)
