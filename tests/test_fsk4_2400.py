"""The generic fsk4 analyser at 2400 Bd (NXDN48 and dPMR): the gate, the headline view, the levels, the H(f) band, and
Analyze as NXDN reaching it on the owner's weak NXDN48 key-up."""

from __future__ import annotations

import csv
import gzip
import io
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
    assert result["name"] == "fsk4" and result["version"] == "2.2.0"
    assert v["mode"] == "4fsk" and v["baud"] == 2400 and v["matched_view"] == "rrc0.2"
    assert v["symbol_rate_hz"] == pytest.approx(2400, abs=1.0)
    assert v["outer_hz"] == pytest.approx(1050, rel=0.03) and v["inner_hz"] == pytest.approx(350, rel=0.03)
    assert v["protocol"] == "nxdn48" and (v["nominal_outer_hz"], v["nominal_inner_hz"]) == (1050.0, 350.0)
    assert abs(v["outer_vs_nominal_pct"]) < 3 and v["decisions_reliable"] is True


def test_the_summary_and_the_csv_carry_the_standard_figures_and_keep_the_plain_ones(tmp_path_factory):
    from workbench.store.export import FSK4_COLUMNS

    iq = synthetic.fsk4_burst(1.5, 0.4, baud=2400.0, alpha=0.2, outer_hz=1050.0)
    folder = analyse_to(tmp_path_factory.mktemp("export"), iq, name="export")
    v = whole(folder)[0]["1"]["values"]
    eye = load(folder, "summary.json")["keyups"][0]["eye"]
    new = ("shaped_outer_hz", "shaped_inner_hz", "shaped_ratio", "shaped_eye_open", "shaped_eye_snr_db", "pulse_fit")
    new = (*new, "shaped_decisions_reliable")
    assert {key: eye[key] for key in new} == {key: v[key] for key in new}
    assert eye["baud"] == 2400 and eye["shaped_decisions_reliable"] is True and eye["pulse_fit"] == "plain_rrc"
    assert (eye["outer_hz"], eye["eye_open"], eye["matched_view"]) == (v["outer_hz"], v["eye_open"], "rrc0.2")
    row = next(csv.DictReader(io.StringIO((folder / "export" / "keyups.csv").read_text())))
    names = [name for name, _ in FSK4_COLUMNS]
    old = names[: names.index("fsk4_voice_bass_heavy") + 1]
    assert len(old) == 34 and names[len(old) :] == ["fsk4_" + key for key in new]  # appended: the rest keep place
    assert [name for name in row if name.startswith("fsk4_")] == names
    assert float(row["fsk4_outer_hz"]) == v["outer_hz"] and float(row["fsk4_eye_open"]) == v["eye_open"]
    assert float(row["fsk4_shaped_outer_hz"]) == v["shaped_outer_hz"] and row["fsk4_pulse_fit"] == "plain_rrc"
    assert float(row["fsk4_shaped_eye_open"]) == v["shaped_eye_open"] and row["fsk4_matched_view"] == "rrc0.2"
    assert row["fsk4_shaped_decisions_reliable"] == "true"  # the standard view's own flag, beside the plain view's


def test_a_result_stored_before_the_standard_view_still_fills_its_csv_columns():
    """A 2.1.1 result has `shaped_` levels but no ratio and no `pulse_fit`: those two cells stay empty."""
    from workbench.store.export import keyups_csv

    values = {"mode": "4fsk", "outer_hz": 923.1, "eye_open": 0.158, "shaped_outer_hz": 1054.6, "shaped_eye_open": 0.438}
    keyup = {"n": 1, "t0": 1.0, "length_s": 2.0, "marker": None, "values": {"fsk4": {"values": values}}}
    row = next(csv.DictReader(io.StringIO(keyups_csv({"keyups": [keyup]}))))
    assert (row["fsk4_outer_hz"], row["fsk4_shaped_outer_hz"], row["fsk4_shaped_eye_open"]) == (
        "923.1",
        "1054.6",
        "0.438",
    )
    assert row["fsk4_shaped_ratio"] == "" and row["fsk4_pulse_fit"] == ""
    assert row["fsk4_shaped_decisions_reliable"] == ""


def test_the_density_axes_stay_80_columns_wide_at_2400_bd(clean):
    result = clean[0]["1"]
    for density in result["density"]:
        assert len(density["counts"][0]) == 80 and density["dx"] == pytest.approx(1 / 40)
    assert result["table"]["rows"][1][0] == "rrc0.5" and len(result["table"]["rows"]) == 4  # the standard view too


def test_h_of_f_stops_at_1_4_khz_and_leaves_the_out_of_band_readings_out(clean):
    result = clean[0]["1"]
    v = result["values"]
    response = next(s for s in result["series"] if s["name"] == "response")
    assert response["x"][-1] <= 1400 and response["x"][-1] > 1300
    assert next(s for s in result["series"] if s["name"] == "coherence")["x"][-1] <= 1400
    assert "h_db_2400hz" not in v and "h_db_3000hz" not in v
    assert {"h_db_35hz", "h_db_300hz", "h_gain_hz_per_outer_1k"} <= set(v)
    assert abs(v["h_db_300hz"]) < 1.5  # a clean synthetic signal has a flat response
    assert any(note.startswith("H(f) is measured against plain NXDN48/dPMR RRC") for note in result["notes"])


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


def test_a_weak_nxdn48_key_up_recovers_a_filtered_clock_without_forcing(weak):
    results, skipped = whole(weak)
    assert not skipped and results["1"]["values"]["baud"] == 2400
    assert results["1"]["values"]["shaped_outer_hz"] == pytest.approx(1006, abs=5)


def test_analyse_as_nxdn_also_measures_fsk4_at_2400_bd(weak):
    worker.analyse_keyup(weak, 2, base_rev=1, number=1, analyser="nxdn")
    fsk4_results, _ = whole(weak, 2)
    v = fsk4_results["1"]["values"]
    assert v["mode"] == "4fsk" and v["baud"] == 2400 and v["matched_view"] == "rrc0.2"
    assert v["protocol"] == "nxdn48" and 600 < v["outer_hz"] < 1300 and v["eye_snr_db"] > 3
    response = next(s for s in fsk4_results["1"]["series"] if s["name"] == "response")
    assert response["x"][-1] <= 1400 and "h_db_3000hz" not in v
    nxdn = load(weak, "nxdn/k01.json", 2)["values"]
    assert nxdn["nxdn_rate"] == 48
    row = next(row for row in load(weak, "summary.json", 2)["keyups"] if row["n"] == 1)
    # A synced NXDN result's own matched-filter eye is the summary eye (it outranks the generic fsk4 eye).
    assert (
        row["analyse_as"]["analyser"] == "nxdn"
        and row["eye"]["mode"] == "4fsk"
        and row["eye"]["eye_mode"] == "nxdn"
        and row["eye"]["outer_hz"] == nxdn["outer_hz"]
        and row["eye"]["nxdn_rate"] == 48  # Compare puts it beside a generic 2400 Bd eye's standard view
    )
    assert "1" not in load(weak, "fsk4.json", 2).get("skipped", {})


def test_clearing_the_choice_restores_the_automatically_recovered_eye(weak):
    automatic = whole(weak, 1)[0]["1"]["values"]
    worker.analyse_keyup(weak, 2, base_rev=1, number=1, analyser="nxdn")
    worker.analyse_run(weak, 3, base_rev=2)
    assert whole(weak, 3)[0]["1"]["values"]["baud"] == 2400
    worker.analyse_keyup(weak, 4, base_rev=3, number=1, analyser=None)
    results, skipped = whole(weak, 4)
    assert not skipped and results["1"]["values"] == automatic


def test_analyse_as_fsk4_picks_the_stronger_clock_line_as_well(weak):
    worker.analyse_keyup(weak, 2, base_rev=1, number=1, analyser="fsk4")
    v = whole(weak, 2)[0]["1"]["values"]
    assert v["baud"] == 2400 and v["protocol"] == "nxdn48"


# ---- the headline filter against NXDN's own, the H(f) band and two-level signals ------------------------------------


def test_the_alpha_02_view_reads_a_plain_rrc_nxdn48_true_and_carries_the_filter_note(tmp_path_factory):
    """The plain RRC alpha 0.2 view reads a plain-RRC transmitter at its true level. The note tells the reader a
    standard one reads low there (fsk4.md)."""
    results = _run_2400(tmp_path_factory, "plain")[0]["1"]
    v = results["values"]
    assert v["outer_hz"] == pytest.approx(1050, rel=0.03) and v["eye_open"] > 0.8
    assert any(note.startswith("The standard view reads through the dPMR and NXDN48") for note in results["notes"])
    assert v["pulse_fit"] == "plain_rrc"


def test_a_2400_bd_2fsk_signal_is_not_an_nxdn48_result(tmp_path_factory):
    for deviation in (2200.0, 4500.0):
        iq = synthetic.fsk_burst(128, 3, 2400, deviation_hz=deviation, pad=0.3, seed=4)
        folder = analyse_to(tmp_path_factory.mktemp("two"), iq, name="two")
        results, skipped = whole(folder)
        assert results == {} and "two-level or unknown 2400 Bd signal" in skipped["1"]
