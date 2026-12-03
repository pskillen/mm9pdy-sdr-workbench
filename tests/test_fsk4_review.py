"""Review fixes for fsk4: clock drift, two-level signals, CSV numbers, BER honesty, light size, 1.024 MS/s."""

import json
from types import SimpleNamespace

import pytest

from tests.fsk4_helpers import analyse_to, lab_capture, whole
from workbench.analysis import worker
from workbench.analysis.builtins import fsk4
from workbench.sdk import synthetic
from workbench.store.export import _cell


def _burst(tmp_path, name, seconds=10.0, **kw):
    folder = analyse_to(tmp_path, synthetic.fsk4_burst(seconds, seconds * 0.8, seed=9, **kw), name=name)
    results, skipped = whole(folder)
    return results, skipped


@pytest.mark.parametrize("ppm", [10, -10, 40])
def test_the_eye_stays_open_under_symbol_clock_error_over_10_s(tmp_path, ppm):
    results, _ = _burst(tmp_path, f"ppm{ppm}", baud=4800 * (1 + ppm * 1e-6))
    v = results["1"]["values"]
    assert v["eye_open"] > 0.9 and v["eye_snr_db"] > 30
    assert v["outer_hz"] == pytest.approx(2400, rel=0.01)
    assert v["symbol_rate_hz"] == pytest.approx(4800 * (1 + ppm * 1e-6), abs=0.05)
    noted = any("symbol clock reads" in note for note in results["1"]["notes"])
    assert noted == (abs(v["symbol_rate_hz"] - 4800) > 0.1)


def test_a_two_level_4800_baud_signal_is_not_called_a_preamble(tmp_path):
    iq = synthetic.fsk4_burst(2.0, 0.5, inner_ratio=1.0, seed=4)  # symbols are only +-1
    folder = analyse_to(tmp_path, iq, name="two")
    results, skipped = whole(folder)
    assert results == {} and "two-level" in skipped["1"]


def test_a_real_preamble_still_passes_the_tone_check(tmp_path):
    folder = analyse_to(tmp_path, lab_capture("ideal"), name="pre")
    results, _ = whole(folder)
    assert results["2"]["values"]["mode"] == "preamble"


def test_a_preamble_says_how_to_get_a_nominal(tmp_path):
    results, _ = whole(analyse_to(tmp_path, lab_capture("ideal"), name="note"))
    assert any('`analysers.m17.mode` to "expect"' in note for note in results["2"]["notes"])
    manifest = {"analysers": {"m17": {}, "fsk4": {"options": {"protocol": "m17"}}}}
    folder = analyse_to(tmp_path, lab_capture("ideal"), name="detect", manifest=manifest)
    measured, skipped = whole(folder, analyser="m17")
    assert "2" not in measured and skipped["2"]
    manifest["analysers"]["m17"]["mode"] = "expect"
    folder = analyse_to(tmp_path, lab_capture("ideal"), name="m17", manifest=manifest)
    v = whole(folder, analyser="m17")[0]["2"]["values"]
    assert v["protocol"] == "m17" and abs(v["outer_vs_nominal_pct"]) < 1.5


def test_numbers_stay_numeric_in_the_csv_and_formula_text_is_quoted():
    assert _cell(-0.5) == "-0.5" and _cell(-3) == "-3" and _cell(0.0) == "0.0"
    assert _cell("-0.5") == "'-0.5" and _cell("@ALL") == "'@ALL" and _cell("=1+1") == "'=1+1"
    assert _cell(None) == "" and _cell("MM9PDY") == "MM9PDY"


def test_ber_counts_its_frames_and_a_short_sample_says_so(tmp_path):
    results, _ = whole(analyse_to(tmp_path, lab_capture("ideal"), name="ber"), analyser="m17")
    v = results["1"]["values"]
    assert v["ber_frames"] == 49 and v["ber_bits"] == 13_424
    assert not any(note.startswith("BER covers") for note in results["1"]["notes"])
    lossy, _ = whole(
        analyse_to(tmp_path, lab_capture("lossy", snr_db=14), name="lossy", manifest={"analysers": {"m17": {}}}),
        analyser="m17",
    )
    values = lossy["1"]["values"]
    if values["m17_frames"] < 0.8 * values["m17_frames_expected"]:
        assert any(note.startswith("BER covers") for note in lossy["1"]["notes"])


def test_the_light_result_keeps_a_wide_margin_in_the_worst_case(tmp_path):
    results, _ = whole(analyse_to(tmp_path, lab_capture("ideal"), name="size"), analyser="m17")
    result = results["1"]
    result["values"].update(m17_src="ABCDEFGHI", m17_dst="ABCDEFGHI", m17_lich_src="ABCDEFGHI", protocol="m17")
    result["notes"] = [
        fsk4.GAP_NOTE,
        "Only the first 10 s of the key-up was analysed.",
        "The symbol clock reads 4800.15 Hz, not 4800: the transmitter or the dongle clock is off.",
        "BER covers 12 of 120 frames; the true rate is higher.",
        fsk4.HF_NOTE,
        "4 of 78 voice frames were missing: they are silent in the decoded audio.",
        (
            "Quiet and mostly bass, with the first LSP at its minimum in 98 % of frames: the microphone signal likely "
            "sits on a DC offset or strong rumble before the encoder. Check the mic path's DC blocking and gain."
        ),
    ]
    light = worker._offload_series(result, SimpleNamespace(path=tmp_path), 999, "m17")
    assert len(json.dumps(light)) < 2_500, len(json.dumps(light))


def test_the_gate_says_a_weak_clock_is_weak_not_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(fsk4, "MIN_LINE", 1e6)
    folder = analyse_to(tmp_path, synthetic.fsk4_burst(1.0, 0.5, seed=4), name="weak")
    reason = whole(folder)[1]["1"]
    assert reason.startswith("4800 Bd clock line too weak") and "needs" in reason


def test_values_at_1_mega_sample_per_second_are_within_3_percent_of_the_250_kS_s_answers(tmp_path):
    folder = analyse_to(tmp_path, lab_capture("ideal", fs=1_024_000), name="fast", sample_rate=1_024_000)
    results, skipped = whole(folder, analyser="m17")
    assert set(skipped) == {"2"}
    v = results["1"]["values"]
    assert v["outer_hz"] == pytest.approx(2402, rel=0.03) and v["inner_hz"] == pytest.approx(803, rel=0.03)
    assert v["eye_open"] == pytest.approx(0.98, abs=0.06)
    assert (v["m17_src"], v["m17_dst"], v["m17_lsf_crc_ok"]) == ("MM9PDY", "@ALL", True)
    p = whole(folder)[0]["2"]["values"]
    assert p["preamble_raw_peak_hz"] == pytest.approx(3490, rel=0.03)
    assert p["preamble_raw_rms_hz"] == pytest.approx(2408, rel=0.03)
    assert p["preamble_matched_hz"] == pytest.approx(2412, rel=0.03)
