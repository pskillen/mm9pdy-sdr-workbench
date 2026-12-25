"""The built-in fsk4 analyser on synthetic captures: known answers, the gate, modes, shapes and the density result."""

import copy
import math

import numpy as np
import pytest

from tests.fsk4_helpers import analyse_to, lab_capture, load, whole
from workbench.analysis import result as result_module
from workbench.analysis.builtins import fsk4
from workbench.sdk import synthetic


def _measure(tmp_path_factory, iq, name, **kw):
    folder = analyse_to(tmp_path_factory.mktemp(name), iq, name=name, **kw)
    results, skipped = whole(folder)
    return folder, results, skipped


@pytest.fixture(scope="module")
def ideal(tmp_path_factory):
    return _measure(tmp_path_factory, lab_capture("ideal"), "ideal")


@pytest.fixture(scope="module")
def lossy(tmp_path_factory):
    return _measure(tmp_path_factory, lab_capture("lossy"), "lossy")


def _hz_at(result, hz):
    x = next(s for s in result["series"] if s["name"] == "response")
    return x["y"][int(np.argmin(np.abs(np.array(x["x"]) - hz)))]


def test_ideal_take_3_gives_one_4fsk_result_and_one_preamble_result(ideal):
    _, results, skipped = ideal
    assert skipped == {} and sorted(results) == ["1", "2"]
    assert results["1"]["values"]["mode"] == "4fsk" and results["2"]["values"]["mode"] == "preamble"
    assert all(r["status"] == "ok" and r["name"] == "fsk4" and r["version"] == "2.2.0" for r in results.values())


def test_ideal_burst_levels_and_eyes(ideal):
    v = ideal[1]["1"]["values"]
    assert v["outer_hz"] == pytest.approx(2402, rel=0.01) and v["inner_hz"] == pytest.approx(803, rel=0.01)
    assert v["ratio"] == pytest.approx(0.334, abs=0.005)
    assert v["eye_open"] == pytest.approx(0.98, abs=0.03)
    assert v["eye_open_raw"] == pytest.approx(0.34, abs=0.03)
    assert v["eye_open_rrc02"] == pytest.approx(0.84, abs=0.03)
    assert v["eye_snr_db"] >= 30
    assert v["symbol_rate_hz"] == pytest.approx(4800, abs=1)
    rows = {row[0]: row for row in ideal[1]["1"]["table"]["rows"]}
    assert rows["raw"][1] == pytest.approx(2576, rel=0.015) and rows["raw"][2] == pytest.approx(865, rel=0.015)
    # pinned from this implementation, tight
    assert v["outer_hz"] == pytest.approx(2401.9, abs=1.0) and v["eye_open"] == pytest.approx(0.978, abs=0.005)


def test_ideal_burst_m17_decode_and_ber(ideal):
    v = whole(ideal[0], analyser="m17")[0]["1"]["values"]
    assert (v["m17_src"], v["m17_dst"], v["m17_lsf_crc_ok"], v["m17_type_hex"]) == ("MM9PDY", "@ALL", True, "0005")
    assert v["m17_sync_found"] is True and v["m17_eot"] is True
    assert v["m17_frames"] == pytest.approx(50, abs=1)
    assert (v["m17_lsf_frames"], v["m17_stream_frames"]) == (1, 48)
    assert v["m17_frames_expected"] == 51
    assert v["ber_est"] == 0.0 and v["ber_bits"] == 13_424
    assert (v["m17_lich_src"], v["m17_lich_dst"]) == ("MM9PDY", "@ALL")
    assert v["protocol"] == "m17" and abs(v["outer_vs_nominal_pct"]) < 1
    assert v["nominal_outer_hz"] == 2400.0 and v["nominal_inner_hz"] == 800.0


def test_ideal_burst_response_is_flat(ideal):
    result = ideal[1]["1"]
    for hz in (12, 35, 300, 2400, 3000, 3400):
        assert _hz_at(result, hz) == pytest.approx(0.0, abs=0.3), hz
    v = result["values"]
    assert v["h_gain_hz_per_outer_1k"] == pytest.approx(2401, rel=0.01)
    assert [v[k] for k in ("h_db_35hz", "h_db_300hz", "h_db_2400hz", "h_db_3000hz")] == [pytest.approx(0, abs=0.3)] * 4
    x = next(s for s in result["series"] if s["name"] == "response")["x"]
    assert 5 < min(x) and max(x) <= 4000
    assert [s["name"] for s in result["series"]] == ["response", "coherence", "histogram"]
    assert any("ideal M17 RRC" in note for note in result["notes"])


def test_ideal_preamble_reads_the_t5_way(ideal):
    result = ideal[1]["2"]
    v = result["values"]
    assert v["preamble_raw_peak_hz"] == pytest.approx(3490, rel=0.02)
    assert v["preamble_raw_rms_hz"] == pytest.approx(2408, rel=0.02)
    assert v["preamble_matched_hz"] == pytest.approx(2412, rel=0.02)
    assert v["outer_hz"] == v["preamble_matched_hz"]
    assert v["preamble_raw_peak_hz"] / v["preamble_matched_hz"] == pytest.approx(math.sqrt(2), rel=0.05)
    assert "inner_hz" not in v and "ratio" not in v and "h_db_300hz" not in v
    assert "density" not in result and result.get("table") is None
    assert [s["name"] for s in result["series"]] == ["histogram"]
    assert any("RMS or matched" in note for note in result["notes"])
    assert "protocol" not in v and any("analysers.m17" in note for note in result["notes"])


def test_lossy_take_3(lossy):
    _, results, _ = lossy
    v = whole(lossy[0], analyser="m17")[0]["1"]["values"]
    assert v["outer_hz"] == pytest.approx(2274, rel=0.015) and v["inner_hz"] == pytest.approx(741, rel=0.015)
    assert v["eye_open"] == pytest.approx(0.25, abs=0.04)
    assert v["eye_open_raw"] == pytest.approx(0.13, abs=0.04) and v["eye_open_rrc02"] == pytest.approx(0.22, abs=0.04)
    assert (v["m17_src"], v["m17_dst"], v["m17_lsf_crc_ok"]) == ("MM9PDY", "@ALL", True)
    assert v["m17_frames"] == pytest.approx(49, abs=1)
    assert v["ber_est"] == pytest.approx(0.0097, abs=0.003) and v["ber_bits"] == pytest.approx(13_152, abs=300)
    expected = {35: -2.84, 300: -0.03, 2400: -0.36, 3000: -2.90}
    for hz, db in expected.items():
        assert _hz_at(results["1"], hz) == pytest.approx(db, abs=0.5), hz
    assert _hz_at(results["1"], 12) == pytest.approx(-5.37, abs=1.0)
    assert _hz_at(results["1"], 3400) == pytest.approx(-9.98, abs=1.0)
    assert v["h_gain_hz_per_outer_1k"] == pytest.approx(2395, rel=0.02)
    p = results["2"]["values"]
    assert p["preamble_raw_peak_hz"] == pytest.approx(3320, rel=0.02)
    assert p["preamble_raw_rms_hz"] == pytest.approx(2291, rel=0.02)
    assert p["preamble_matched_hz"] == pytest.approx(2295, rel=0.02)


def test_values_are_scalars_or_short_strings_and_units_cover_every_number(ideal):
    for result in ideal[1].values():
        for key, value in result["values"].items():
            assert value is None or isinstance(value, bool | int | float | str), key
            assert not isinstance(value, float) or math.isfinite(value), key
            assert not isinstance(value, str) or len(value) < 40, key
            if isinstance(value, int | float) and not isinstance(value, bool) and key in fsk4.UNITS:
                assert key in result["units"]
        assert set(result["units"]) <= set(result["values"])


def test_the_table_has_three_views_and_eleven_columns(ideal):
    table = ideal[1]["1"]["table"]
    assert len(table["columns"]) == 11 and [row[0] for row in table["rows"]] == ["raw", "rrc0.5", "rrc0.2"]
    assert all(len(row) == 11 for row in table["rows"])
    assert table["columns"][-1] == "phase" and table["columns"][6:10] == [
        "level_m3_hz",
        "level_m1_hz",
        "level_p1_hz",
        "level_p3_hz",
    ]


def test_the_density_has_three_views_and_peaks_at_the_fitted_levels(ideal):
    result = ideal[1]["1"]
    assert [d["name"] for d in result["density"]] == ["raw", "rrc0.5", "rrc0.2"]
    matched = result["density"][1]
    counts = np.array(matched["counts"])
    assert counts.shape == (96, 80) and matched["x0"] == -1.0 and matched["dx"] == pytest.approx(1 / 40)
    assert matched["y0"] == -3900.0 and matched["dy"] == pytest.approx(7800 / 96)
    symbols = result["values"]["symbols"]
    assert counts.sum() <= (symbols + 2) * 80
    levels = result["table"]["rows"][1][6:10]
    for level in levels:
        row = int((level - matched["y0"]) / matched["dy"])
        assert abs(int(np.argmax(counts[row - 4 : row + 5, 40])) - 4) <= 1
    result_module.validate(result)
    histogram = next(s for s in result["series"] if s["name"] == "histogram")
    assert len(histogram["x"]) == 60 and sum(histogram["y"]) == symbols


# ---- generic 4FSK -------------------------------------------------------------------------------------------------


def _generic(tmp_path_factory, name, **kw):
    iq = synthetic.fsk4_burst(2.0, 0.3, seed=5, **kw)
    return _measure(tmp_path_factory, iq, name)


def test_generic_4fsk_at_dmr_levels(tmp_path_factory):
    _, results, _ = _generic(tmp_path_factory, "dmr", outer_hz=1944.0)
    v = results["1"]["values"]
    assert v["mode"] == "4fsk"
    assert v["outer_hz"] == pytest.approx(1944, rel=0.015) and v["inner_hz"] == pytest.approx(648, rel=0.015)
    assert v["ratio"] == pytest.approx(0.333, abs=0.005)
    assert {"m17_sync_found", "dmr_sync_found", "protocol", "ber_est"}.isdisjoint(v)


@pytest.mark.parametrize("expect", [False, True])
def test_dmr_inner_ratio_when_the_project_expects_dmr(tmp_path_factory, expect):
    manifest = {"analysers": {"fsk4": {"options": {"protocol": "dmr"}}}}
    if expect:
        manifest["analysers"]["dmr"] = {"mode": "expect"}
    iq = synthetic.fsk4_burst(2.0, 0.3, outer_hz=1944.0, inner_ratio=0.40, seed=5)
    folder = analyse_to(tmp_path_factory.mktemp("proto"), iq, name="proto", manifest=manifest)
    measured, skipped = whole(folder, analyser="dmr")
    if not expect:
        assert not measured and skipped["1"]
        return
    v = measured["1"]["values"]
    assert v["ratio"] == pytest.approx(0.40, abs=0.01)
    assert v["protocol"] == "dmr" and v["nominal_outer_hz"] == 1944.0
    assert v["matched_view"] == "rrc0.2"  # a DMR protocol reads its headline through DMR's own alpha 0.2 filter
    assert abs(v["outer_vs_nominal_pct"]) <= 2.5


def test_the_eye_closes_as_the_signal_gets_noisier(tmp_path_factory):
    opens = [
        _generic(tmp_path_factory, f"snr{snr}", snr_db=snr)[1]["1"]["values"]["eye_open"] for snr in (30.0, 20.0, 12.0)
    ]
    assert opens[0] > opens[1] > opens[2]


def test_a_2400_hz_tone_reads_as_preamble_by_design(tmp_path_factory):
    iq = synthetic.tone_burst(1.0, 0.4, 0.0, 2400.0, 2400.0, amp=40, sigma=1.0, seed=2)
    _, results, skipped = _measure(tmp_path_factory, iq, "tone2400")
    assert skipped == {} and results["1"]["values"]["mode"] == "preamble"


# ---- the gate -----------------------------------------------------------------------------------------------------


def test_the_gate_turns_away_everything_that_is_not_2400_or_4800_baud_4fsk(tmp_path_factory):
    scene = np.concatenate(
        [
            synthetic.tone_burst(1.0, 0.4, 100.0, 2000.0, 1000.0, amp=45, seed=1),
            synthetic.fsk_burst(16, 1, 450, pad=0.3, seed=2),
            synthetic.fsk_burst(44, 2, 700, pad=0.3, seed=3),
            synthetic.fsk_burst(128, 3, 1200, pad=0.3, seed=4),
            synthetic.dead_carrier(1.0, 0.4, 200.0, amp=40, seed=5),
            synthetic.noise(1.0, seed=6),
        ]
    )
    folder, results, skipped = _measure(tmp_path_factory, scene, "gate")
    assert results == {}
    count = len(load(folder, "summary.json")["keyups"])
    assert count >= 5 and sorted(skipped, key=int) == [str(n) for n in range(1, count + 1)]
    refusals = ("no 2400 or 4800 Bd symbol clock", "the 2400 Hz line is the harmonic of a 1200 Bd clock")
    assert all(reason.startswith(refusals) for reason in skipped.values()), skipped
    assert skipped["4"].startswith(refusals[1])  # a 1200 Bd 2FSK burst is not 2400 Bd 4FSK


def test_the_skip_reason_says_what_the_strongest_line_was(tmp_path_factory):
    iq = synthetic.tone_burst(1.0, 0.4, 100.0, 2000.0, 1000.0, amp=45, seed=1)
    _, _, skipped = _measure(tmp_path_factory, iq, "reason")
    assert "strongest line" in skipped["1"] and "Hz" in skipped["1"]


def test_a_very_short_keyup_is_skipped_as_too_short(tmp_path_factory):
    iq = synthetic.fsk4_burst(0.2, 0.4, seed=5)
    _, results, skipped = _measure(tmp_path_factory, iq, "short")
    assert results == {} and skipped["1"].startswith("too short")


# ---- the result shape -----------------------------------------------------------------------------------------------


def _density(**changes):
    entry = {"name": "d", "x0": -1.0, "dx": 0.5, "y0": 0.0, "dy": 1.0, "counts": [[0, 1], [2, 3]]}
    return entry | changes


def _result(**kw):
    return result_module.make_result("x", "1", "0" * 64, "keyup", **kw)


def test_a_good_density_validates_and_a_result_without_one_has_no_density_key():
    assert _result(density=[_density()])["density"] == [_density()]
    assert "density" not in _result()
    assert set(_result()) == {
        "name",
        "version",
        "sha256",
        "scope",
        "status",
        "values",
        "units",
        "series",
        "verdict",
        "notes",
    }


@pytest.mark.parametrize(
    "bad",
    [
        _density(counts=[[0, 1], [2]]),
        _density(counts=[[0, -1], [2, 3]]),
        _density(counts=[[0, 1.5], [2, 3]]),
        _density(counts=[[0, True], [2, 3]]),
        _density(counts=[]),
        _density(counts=[[0] * 257]),
        _density(counts=[[0]] * 257),
        _density(x0=float("nan")),
        _density(dx=float("inf")),
        _density(y0=float("nan")),
        _density(dy=float("nan")),
        _density(dx=0),
        _density(name=3),
        "nope",
    ],
)
def test_the_validator_refuses_a_bad_density(bad):
    with pytest.raises(ValueError, match="Invalid analyser result"):
        _result(density=[copy.deepcopy(bad)])


def test_the_validator_accepts_a_density_of_exactly_256_by_256():
    _result(density=[_density(counts=[[0] * 256] * 256)])
