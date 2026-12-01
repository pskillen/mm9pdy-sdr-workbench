"""The `fm` analyser on synthetic key-ups: the figures it reads, the tone and code it finds, and what its gate
turns away."""

from __future__ import annotations

import numpy as np
import pytest

from tests.fsk4_helpers import analyse_to, lab_capture, load
from workbench.analysis import keyup_audio
from workbench.analysis.builtins import fm
from workbench.analysis.builtins.fsk4 import Skipped
from workbench.analysis.stream import detect
from workbench.dsp import fm as dsp
from workbench.sdk import synthetic

FS = 240_000


def measure(tmp_path, iq, n=0, **options):
    path = tmp_path / "iq.u8"
    np.asarray(iq, np.uint8).tofile(path)
    det = detect(path, FS, 50_000.0, threshold_db=10.0)
    return fm.run(keyup_audio.load(det, det.keyups[n], path), **options)


def test_dcs_words_are_golay_code_words_and_the_list_has_no_rotations():
    assert dsp.dcs_word(0o023) == 0x763813  # the code word every DCS table gives for 023
    assert len(dsp.DCS_CODES) == 104
    for code in dsp.DCS_CODES:
        word = dsp.dcs_word(code)
        assert dsp._mod2(word, dsp.DCS_GENERATOR) == 0
        assert dsp.dcs_read(word) == [code]  # no other listed code is a rotation of this one
    assert dsp.dcs_read(dsp.dcs_word(0o023) ^ 0x7FFFFF) == [0o047]  # 023 inverted is 047
    assert len(dsp.CTCSS_TONES) == 50 and list(dsp.CTCSS_TONES) == sorted(dsp.CTCSS_TONES)


def test_voice_with_a_ctcss_tone_reads_its_deviation_and_tone(tmp_path):
    result = measure(tmp_path, synthetic.fm_voice(2.0, deviation_hz=2000, ctcss_hz=88.5, offset_hz=400), ctcss_hz=88.5)
    v = result["values"]
    assert v["carrier_offset_hz"] == pytest.approx(400, abs=40)
    assert 1900 < v["peak_dev_hz"] < 2500 and not v["over_deviation"]
    assert 300 < v["voice_rms_hz"] < 1200 and v["voice_present"]
    assert v["ctcss_found"] and v["ctcss_hz"] == 88.5
    assert v["ctcss_measured_hz"] == pytest.approx(88.5, abs=0.3)
    assert v["ctcss_dev_hz"] == pytest.approx(300, rel=0.1)
    assert v["tone_missing"] is False and not v["dcs_found"]
    assert v["audio_snr_db"] > 15 and v["audio_bw_hz"] < 4200 and v["hum_share"] < 0.08
    assert [s["name"] for s in result["series"]] == ["deviation", "audio spectrum"]
    assert result["units"]["peak_dev_hz"] == "Hz"


def test_flags_over_deviation_a_missing_tone_and_hum(tmp_path):
    iq = synthetic.fm_voice(1.5, deviation_hz=3500, hum_hz=800)
    result = measure(tmp_path, iq, ctcss_hz=100.0)
    v = result["values"]
    assert v["over_deviation"] and v["peak_vs_max_pct"] > 100
    assert v["tone_missing"] and not v["ctcss_found"]
    assert v["hum_share"] > 0.15
    assert any("Over-deviation" in note for note in result["notes"])
    assert any("expects a 100 Hz CTCSS tone" in note for note in result["notes"])
    wide = measure(tmp_path, iq, channel="25k")["values"]
    assert wide["max_dev_hz"] == 5000 and not wide["over_deviation"] and "tone_missing" not in wide


@pytest.mark.parametrize(("inverted", "code", "alias"), [(False, "023", "047"), (True, "047", "023")])
def test_dcs_is_read_with_its_alias(tmp_path, inverted, code, alias):
    v = measure(tmp_path, synthetic.fm_voice(1.5, dcs=0o023, dcs_inverted=inverted))["values"]
    assert v["dcs_found"] and v["dcs_code"] == code and v["dcs_alias"] == alias and v["dcs_inverted"] is False
    assert v["dcs_dev_hz"] == pytest.approx(300, rel=0.15)
    assert not v["ctcss_found"] and v["hum_share"] is None


def test_a_tone_only_carrier_and_a_test_tone_are_measured(tmp_path):
    v = measure(tmp_path, synthetic.fm_voice(1.0, deviation_hz=0, ctcss_hz=123.0))["values"]
    assert v["ctcss_hz"] == 123.0 and v["voice_present"] is False
    tone = measure(tmp_path, synthetic.tone_burst(1.0, 0.5, 300.0, 2400.0, 1200.0, amp=50, seed=3))
    assert tone["values"]["peak_dev_hz"] == pytest.approx(2400, rel=0.03)  # a 1200 Hz tone is not a 2400 Bd clock
    assert tone["values"]["audio_snr_db"] is None


@pytest.mark.parametrize(
    ("scene", "reason"),
    [
        ("dead", "dead carrier"),
        ("noise", "too noisy"),
        ("m17", "4800 Bd symbol clock"),
        ("fsk4", "4800 Bd symbol clock"),
        ("dmr", "bursts"),
        ("short", "too short"),
    ],
)
def test_the_gate_turns_other_signals_away(tmp_path, scene, reason):
    rng = np.random.default_rng(5)
    quiet, loud = rng.normal(0, 1, (2, 2 * FS // 2)), rng.normal(0, 30, (2, 2 * FS))
    iq = {
        "dead": lambda: synthetic.dead_carrier(1.0, 0.5, 300.0, amp=50, seed=4),
        "noise": lambda: synthetic.to_u8(
            np.concatenate([quiet[0] + 1j * quiet[1], loud[0] + 1j * loud[1], quiet[0] + 1j * quiet[1]])
        ),
        "m17": lambda: lab_capture("ideal"),
        "fsk4": lambda: synthetic.fsk4_burst(1.0, 0.5, snr_db=16),
        "dmr": lambda: synthetic.dmr_voice(3),
        "short": lambda: synthetic.fm_voice(0.2),
    }[scene]()
    result = measure(tmp_path, iq)
    assert isinstance(result, Skipped) and reason in result.reason, result


def test_a_run_writes_fm_json_with_results_and_skipped_reasons(tmp_path):
    iq = np.concatenate([synthetic.fm_voice(1.0, ctcss_hz=88.5), synthetic.dead_carrier(1.0, 0.5, amp=50, seed=4)])
    manifest = {"analysers": {"fm": {"options": {"channel": "25k", "ctcss_hz": 88.5}}}}
    folder = analyse_to(tmp_path, iq, manifest=manifest)
    body = load(folder, "fm.json")
    assert list(body["keyups"]) == ["1"] and "dead carrier" in body["skipped"]["2"]
    values = body["keyups"]["1"]["values"]
    assert values["max_dev_hz"] == 5000 and values["tone_missing"] is False
    assert "2" in load(folder, "fsk4.json")["skipped"]
