"""The generic fsk4 analyser at 2400 Bd (NXDN48 and dPMR): the gate, the headline view, the levels, the H(f) band, and
Analyze as NXDN reaching it on the owner's weak NXDN48 key-up."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import numpy as np
import pytest

from tests.fsk4_helpers import analyse_to, build_run, lab_capture, load, whole
from workbench.analysis import worker
from workbench.sdk import synthetic

IQ = Path(__file__).parent / "fixtures" / "iq"


def _run_2400(tmp_path_factory, name="clean", **kw):
    iq = synthetic.fsk4_burst(1.5, 0.4, baud=2400.0, alpha=0.2, outer_hz=1050.0, **kw)
    folder = analyse_to(tmp_path_factory.mktemp(name), iq, name=name)
    results, skipped = whole(folder)
    return results, skipped


@pytest.fixture(scope="module")
def clean(tmp_path_factory):
    return _run_2400(tmp_path_factory)


def test_a_clean_2400_bd_key_up_reads_at_2400_with_the_alpha_02_headline(clean):
    results, skipped = clean
    assert skipped == {} and sorted(results) == ["1"]
    result = results["1"]
    v = result["values"]
    assert result["name"] == "fsk4" and result["version"] == "2.1.0"
    assert v["mode"] == "4fsk" and v["baud"] == 2400 and v["matched_view"] == "rrc0.2"
    assert v["symbol_rate_hz"] == pytest.approx(2400, abs=1.0)
    assert v["outer_hz"] == pytest.approx(1050, rel=0.03) and v["inner_hz"] == pytest.approx(350, rel=0.03)
    assert v["protocol"] == "nxdn48" and (v["nominal_outer_hz"], v["nominal_inner_hz"]) == (1050.0, 350.0)
    assert abs(v["outer_vs_nominal_pct"]) < 3 and v["decisions_reliable"] is True


def test_the_density_axes_stay_80_columns_wide_at_2400_bd(clean):
    result = clean[0]["1"]
    for density in result["density"]:
        assert len(density["counts"][0]) == 80 and density["dx"] == pytest.approx(1 / 40)
    assert result["table"]["rows"][1][0] == "rrc0.5" and len(result["table"]["rows"]) == 3


def test_h_of_f_stops_at_1_4_khz_and_leaves_the_out_of_band_readings_out(clean):
    result = clean[0]["1"]
    v = result["values"]
    response = next(s for s in result["series"] if s["name"] == "response")
    assert response["x"][-1] <= 1400 and response["x"][-1] > 1300
    assert next(s for s in result["series"] if s["name"] == "coherence")["x"][-1] <= 1400
    assert "h_db_2400hz" not in v and "h_db_3000hz" not in v
    assert {"h_db_35hz", "h_db_300hz", "h_gain_hz_per_outer_1k"} <= set(v)
    assert abs(v["h_db_300hz"]) < 1.5  # a clean synthetic signal has a flat response
    assert any(note.startswith("H(f) is measured against ideal NXDN48/dPMR RRC") for note in result["notes"])


def test_the_clock_note_names_the_measured_rate_against_2400(tmp_path_factory):
    results, _ = _run_2400(tmp_path_factory, "off", offset_hz=0.0)
    iq = synthetic.fsk4_burst(1.5, 0.4, baud=2400.0 * 1.0004, alpha=0.2, outer_hz=1050.0)
    folder = analyse_to(tmp_path_factory.mktemp("fast"), iq, name="fast")
    fast, _ = whole(folder)
    notes = fast["1"]["notes"]
    assert any("not 2400" in note for note in notes) and not any("not 4800" in note for note in notes)
    assert results["1"]["values"]["baud"] == 2400


def test_a_4800_bd_key_up_is_unchanged_by_the_2400_option(tmp_path_factory):
    folder = analyse_to(tmp_path_factory.mktemp("lab"), lab_capture("ideal"), name="lab")
    results, skipped = whole(folder)
    assert skipped == {}
    burst, preamble = results["1"]["values"], results["2"]["values"]
    assert burst["baud"] == 4800 and burst["matched_view"] == "rrc0.5" and "protocol" not in burst
    assert "h_db_3000hz" in burst and preamble["mode"] == "preamble" and preamble["baud"] == 4800  # the M17 preamble


def test_a_1200_bd_2fsk_burst_is_not_a_2400_bd_result(tmp_path_factory):
    folder = analyse_to(tmp_path_factory.mktemp("fsk"), synthetic.fsk_burst(128, 3, 1200, pad=0.3, seed=4), name="fsk")
    results, skipped = whole(folder)
    assert results == {} and "1200 Bd" in skipped["1"]


# ---- the owner's weak NXDN48 key-up -------------------------------------------------------------------------------


@pytest.fixture
def weak(tmp_path_factory):
    name = "nxdn48-d890-short"
    spec = json.loads((IQ / f"{name}.json").read_text())
    iq = np.frombuffer(gzip.decompress((IQ / f"{name}.u8.gz").read_bytes()), np.uint8)
    folder = build_run(
        tmp_path_factory.mktemp("weak"), iq, sample_rate=spec["sample_rate"], offset_hz=spec["offset_hz"]
    )
    worker.analyse_run(folder, 1)
    return folder


def test_a_weak_nxdn48_key_up_has_no_fsk4_result_until_the_owner_forces_nxdn(weak):
    results, skipped = whole(weak)
    assert results == {} and "clock" in skipped["1"]  # automatic detection of a weak key-up stays a known gap


def test_analyse_as_nxdn_also_measures_fsk4_at_2400_bd(weak):
    worker.analyse_keyup(weak, 2, base_rev=1, number=1, analyser="nxdn")
    fsk4_results, _ = whole(weak, 2)
    v = fsk4_results["1"]["values"]
    assert v["mode"] == "4fsk" and v["baud"] == 2400 and v["matched_view"] == "rrc0.2"
    assert v["protocol"] == "nxdn48" and 600 < v["outer_hz"] < 1300 and v["eye_snr_db"] > 3
    response = next(s for s in fsk4_results["1"]["series"] if s["name"] == "response")
    assert response["x"][-1] <= 1400 and "h_db_3000hz" not in v
    assert load(weak, "nxdn/k01.json", 2)["values"]["nxdn_rate"] == 48
    row = next(row for row in load(weak, "summary.json", 2)["keyups"] if row["n"] == 1)
    assert (
        row["analyse_as"]["analyser"] == "nxdn"
        and row["eye"]["mode"] == "4fsk"
        and row["eye"]["outer_hz"] == v["outer_hz"]
    )
    assert "1" not in load(weak, "fsk4.json", 2).get("skipped", {})


def test_a_full_reanalysis_keeps_the_forced_nxdn_fsk4_result_and_clearing_the_choice_clears_it(weak):
    worker.analyse_keyup(weak, 2, base_rev=1, number=1, analyser="nxdn")
    worker.analyse_run(weak, 3, base_rev=2)
    assert whole(weak, 3)[0]["1"]["values"]["baud"] == 2400
    worker.analyse_keyup(weak, 4, base_rev=3, number=1, analyser=None)
    results, skipped = whole(weak, 4)
    assert results == {} and "1" in skipped


def test_analyse_as_fsk4_picks_the_stronger_clock_line_as_well(weak):
    worker.analyse_keyup(weak, 2, base_rev=1, number=1, analyser="fsk4")
    v = whole(weak, 2)[0]["1"]["values"]
    assert v["baud"] == 2400 and v["protocol"] == "nxdn48"


# ---- the headline filter against NXDN's own, the H(f) band and two-level signals ------------------------------------


def test_the_alpha_02_headline_reads_a_spec_shaped_nxdn48_high_and_a_plain_rrc_one_true(tmp_path_factory):
    """The headline is a plain RRC alpha 0.2: a transmitter with NXDN's x/sin(x) shaping reads about 19 % high with
    a small eye, a plain RRC one at its true level. The NXDN card's filter reads the first one true (see fsk4.md)."""
    folder = analyse_to(tmp_path_factory.mktemp("spec"), synthetic.nxdn_voice(2, rate=48), name="spec")
    spec = whole(folder)[0]["1"]
    v = spec["values"]
    assert v["baud"] == 2400 and v["matched_view"] == "rrc0.2"
    assert v["outer_hz"] == pytest.approx(1253, rel=0.04) and v["inner_hz"] == pytest.approx(420, rel=0.04)
    assert v["outer_vs_nominal_pct"] == pytest.approx(19, abs=4)
    assert v["eye_open"] < 0.4
    assert any(note.startswith("The levels here are read through a plain RRC alpha 0.2") for note in spec["notes"])
    plain = _run_2400(tmp_path_factory, "plain")[0]["1"]["values"]
    assert plain["outer_hz"] == pytest.approx(1050, rel=0.03) and plain["eye_open"] > 0.8


def test_a_2400_bd_2fsk_signal_is_not_an_nxdn48_result(tmp_path_factory):
    for deviation in (2200.0, 4500.0):
        iq = synthetic.fsk_burst(128, 3, 2400, deviation_hz=deviation, pad=0.3, seed=4)
        folder = analyse_to(tmp_path_factory.mktemp("two"), iq, name="two")
        results, skipped = whole(folder)
        assert results == {} and "two-level or unknown 2400 Bd signal" in skipped["1"]
