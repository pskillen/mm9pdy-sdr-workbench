"""The generic 2400 Bd eye judged against the standard dPMR and NXDN48 pulse: the standard view beside the plain one,
which pulse fits, and a weak raw clock found through the receive filter."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import numpy as np
import pytest
from scipy import signal

from tests import reference_modulation as ref
from tests.test_receiver_controls import _load, _record
from workbench.analysis import keyup_audio, pulse, stream
from workbench.analysis.builtins import fsk4

IQ = Path(__file__).parent / "fixtures" / "iq"


def _audio(tmp_path, shape, db, *, highpass_hz=None, baud=2400):
    """Random symbols at nominal level through a standard ("sinc") or plain ("rrc") pulse, `db` over the noise in
    25 kHz; `highpass_hz` is a radio audio path that removes the low end and closes the eye."""
    symbols = np.random.default_rng(2).choice([1, 3, -1, -3], 2 * baud)
    outer = 1050 if baud == 2400 else 2400
    hz, _ = ref.shape_hz(symbols * outer / 3, ref.FS // baud, shape)
    if highpass_hz:
        hz = signal.sosfilt(signal.butter(1, highpass_hz, "high", fs=ref.FS, output="sos"), hz)
    return _load(tmp_path, _record(hz, db), 4)


@pytest.fixture(scope="module")
def standard(tmp_path_factory):
    return fsk4.run(_audio(tmp_path_factory.mktemp("standard"), "sinc", 30))


@pytest.fixture(scope="module")
def plain(tmp_path_factory):
    return fsk4.run(_audio(tmp_path_factory.mktemp("plain"), "rrc", 50))


def _row(result, name):
    table = result["table"]
    return dict(zip(table["columns"], next(row for row in table["rows"] if row[0] == name), strict=True))


def test_a_standard_signal_reads_open_and_on_nominal_through_the_standard_view(standard):
    v = standard["values"]
    assert v["shaped_eye_open"] == pytest.approx(0.93, abs=0.03) and v["shaped_eye_snr_db"] == pytest.approx(30, abs=1)
    assert v["shaped_outer_hz"] == pytest.approx(1050, rel=0.01) and v["shaped_inner_hz"] == pytest.approx(
        350, rel=0.01
    )
    assert v["shaped_ratio"] == pytest.approx(1 / 3, abs=0.005) and v["shaped_decisions_reliable"] is True
    assert abs(v["shaped_outer_vs_nominal_pct"]) < 1 and abs(v["shaped_inner_vs_nominal_pct"]) < 1
    assert v["pulse_fit"] == "standard"
    assert not any("off standard" in note or note.startswith("Can't tell") for note in standard["notes"])


def test_the_plain_values_keep_their_meaning_beside_the_standard_ones(standard):
    """`outer_hz`, `eye_open` and `matched_view` are still the plain RRC alpha 0.2 view's, so old runs compare."""
    v = standard["values"]
    row = _row(standard, "rrc0.2")
    assert v["matched_view"] == "rrc0.2" and (v["outer_hz"], v["eye_open"]) == (row["outer_hz"], row["eye_open"])
    assert v["outer_hz"] == pytest.approx(0.873 * 1050, rel=0.02) and v["eye_open"] < 0.5
    assert v["outer_vs_nominal_pct"] == pytest.approx(-12.7, abs=1.5)
    assert any(note.startswith("The standard view reads through the dPMR and NXDN48") for note in standard["notes"])


def test_the_standard_view_has_a_table_row_a_picture_and_a_histogram(standard):
    v = standard["values"]
    assert [row[0] for row in standard["table"]["rows"]] == ["raw", "rrc0.5", "rrc0.2", "standard"]
    row = _row(standard, "standard")
    assert (row["outer_hz"], row["inner_hz"], row["ratio"]) == (
        v["shaped_outer_hz"],
        v["shaped_inner_hz"],
        v["shaped_ratio"],
    )
    assert (row["eye_open"], row["eye_snr_db"]) == (v["shaped_eye_open"], v["shaped_eye_snr_db"])
    assert [density["name"] for density in standard["density"]] == ["raw", "rrc0.5", "rrc0.2", "standard"]
    picture = standard["density"][-1]
    assert len(picture["counts"]) == 96 and len(picture["counts"][0]) == 80
    assert (picture["y0"], picture["dy"]) == (standard["density"][0]["y0"], standard["density"][0]["dy"])
    names = [series["name"] for series in standard["series"]]
    assert names.count("histogram") == 1 and names.count("histogram_standard") == 1
    histogram = next(series for series in standard["series"] if series["name"] == "histogram_standard")
    assert sum(histogram["y"]) == v["symbols"] or abs(sum(histogram["y"]) - v["symbols"]) < 40


def test_a_plain_rrc_transmitter_is_called_off_standard_and_the_standard_view_overstates_it(plain):
    v = plain["values"]
    assert v["pulse_fit"] == "plain_rrc" and v["eye_open"] > 0.9 and v["shaped_eye_open"] < 0.4
    assert v["outer_hz"] == pytest.approx(1050, rel=0.01) and v["shaped_outer_hz"] > 1.1 * 1050
    assert any("this transmitter looks off standard" in note for note in plain["notes"])


def test_two_closed_eyes_say_the_pulse_cannot_be_told(tmp_path):
    result = fsk4.run(_audio(tmp_path, "sinc", 50, highpass_hz=80))
    v = result["values"]
    assert v["pulse_fit"] == "uncertain" and max(v["eye_open"], v["shaped_eye_open"]) < 0.2
    assert any(note.startswith("Can't tell which pulse") for note in result["notes"])
    assert v["shaped_decisions_reliable"] is False and "shaped_outer_vs_nominal_pct" not in v
    assert any(note.startswith("The standard view's eye is too closed") for note in result["notes"])
    assert v["decisions_reliable"] is False and v["decisions_reason"].startswith("The plain RRC eye is too closed")


@pytest.mark.parametrize(
    ("standard_eye", "plain_eye", "fit"),
    [
        ((0.44, 13.0), (0.16, 8.4), "standard"),  # the DM-32
        ((0.18, 8.9), (0.66, 16.7), "plain_rrc"),  # the DM-1701
        ((0.50, 14.0), (0.52, 14.0), None),  # within 0.03: a tie
        ((0.19, 9.0), (0.10, 8.0), None),  # the better eye is under 0.2 open
        ((0.30, 5.9), (0.10, 5.0), None),  # the better eye is under 6 dB
        ((0.10, 5.0), (0.30, 5.9), None),
    ],
)
def test_the_pulse_rule_is_the_nxdn_one(standard_eye, plain_eye, fit):
    def as_eye(eye):
        return {"eye_open": eye[0], "eye_snr_db": eye[1]}

    assert pulse.fit(as_eye(standard_eye), as_eye(plain_eye)) == fit
    assert (pulse.TIE_OPEN, pulse.MIN_SHAPING_SNR_DB, pulse.MIN_SHAPING_OPEN) == (0.03, 6.0, 0.2)


# ---- a weak raw clock ----------------------------------------------------------------------------------------------


def test_a_weak_raw_clock_is_found_through_the_receive_filter_and_measured(tmp_path):
    audio = _audio(tmp_path, "sinc", 20)
    skipped = fsk4._ANALYSER.select_clocks(audio)[0]
    assert isinstance(skipped, fsk4.WeakClock) and "clock" in skipped.reason  # the raw checks alone say no
    assert skipped.filtered_line >= fsk4.MIN_LINE and skipped.rate == pytest.approx(2400, abs=0.5)
    result = fsk4.run(audio)
    v = result["values"]
    assert v["baud"] == 2400 and v["mode"] == "4fsk" and v["protocol"] == "nxdn48"
    assert v["symbol_line"] < fsk4.MIN_LINE <= v["symbol_line_filtered"]
    assert v["symbol_rate_hz"] == pytest.approx(2400, abs=0.5)
    assert v["shaped_outer_hz"] == pytest.approx(1050, rel=0.01) and v["shaped_eye_open"] > 0.7
    assert any(note.startswith("The raw clock line was too weak") for note in result["notes"])


def test_a_weak_clock_without_a_four_level_grid_keeps_the_original_skip(tmp_path, monkeypatch):
    audio = _audio(tmp_path, "sinc", 20)
    reason = fsk4._ANALYSER.select_clocks(audio)[0].reason
    monkeypatch.setattr(fsk4.GenericFsk4Analyser, "four_level_grid", staticmethod(lambda view: False))
    skipped = fsk4.run(audio)
    assert type(skipped) is fsk4.Skipped and skipped.reason == reason


def _view(symbols, levels=(-1050.0, -350.0, 350.0, 1050.0)):
    return {"levels_hz": np.array(levels)}, None, np.asarray(symbols, float)


def test_the_four_level_grid_check():
    rng = np.random.default_rng(5)
    clean = rng.choice([-1050.0, -350.0, 350.0, 1050.0], 4000)
    grid = fsk4.GenericFsk4Analyser.four_level_grid
    assert grid(_view(clean + rng.normal(0, 100, 4000)))  # 10.9 dB
    assert not grid(None)
    assert not grid(_view(clean + rng.normal(0, 200, 4000)))  # 4.9 dB: too noisy to call a grid
    assert not grid(_view(rng.choice([-1050.0, 1050.0], 4000) + rng.normal(0, 100, 4000)))  # two levels
    assert not grid(_view(rng.choice([-350.0, 350.0], 4000) + rng.normal(0, 100, 4000)))  # all inner
    drifting = clean + np.r_[rng.normal(0, 60, 2000), rng.normal(0, 260, 2000)]  # the clock is lost half way
    assert not grid(_view(drifting))


def test_a_two_level_clock_is_not_looked_at_again(tmp_path):
    """A 1200 Bd two-level burst has a 2400 Hz line through the filter too: its 1200 Hz line vetoes it."""
    bits = np.random.default_rng(3).integers(0, 2, 2400)
    hz = np.repeat(2 * bits - 1.0, ref.FS // 1200) * 2100
    audio = _load(tmp_path, _record(hz, 14), 4)
    skipped = fsk4.run(audio)
    assert type(skipped) is fsk4.Skipped
    assert fsk4.GenericFsk4Analyser.weak_clock(audio.core_freq, audio.rate, "none") is None


# ---- nothing new is detected on the committed captures, and 4800 Bd is as it was ----------------------------------

FIXTURES = [
    # (capture, what fsk4 does with each key-up: a baud, or None for skipped)
    ("uv5r-131941.u8", [None, None]),  # FM voice
    ("d890-round1-fm.u8.gz", [None]),
    ("gd77-132456.u8", [None]),  # DMR
    ("dmr-speech-short.u8.gz", [None]),
    ("dmr-silent-short.u8.gz", [None]),
    ("d890-round1-dmr.u8.gz", [None]),
    ("text5rm-bar.u8.gz", [None]),  # 2FSK text
    ("textk5-hello.u8.gz", [None, None]),
    ("nxdn48-d890-short.u8.gz", [2400]),  # found by the 5 kHz check, as before
    ("d890-round1-nxdn48.u8.gz", [2400]),
    ("nxdn96-dm32-short.u8.gz", [4800]),
    ("d890-round1-nxdn96.u8.gz", [4800]),
]


@pytest.mark.parametrize(("name", "expected"), FIXTURES, ids=[name.split(".")[0] for name, _ in FIXTURES])
def test_no_committed_capture_gains_a_detection_from_the_weak_clock_check(tmp_path, name, expected):
    spec = json.loads((IQ / (name.split(".")[0] + ".json")).read_text())
    raw = (IQ / name).read_bytes()
    path = tmp_path / "iq.u8"
    path.write_bytes(gzip.decompress(raw) if name.endswith(".gz") else raw)
    det = stream.detect(path, spec["sample_rate"], spec["offset_hz"], threshold_db=10.0)
    got = []
    for keyup in det.keyups:
        result = fsk4.run(keyup_audio.load(det, keyup, path))
        if isinstance(result, fsk4.Skipped):
            got.append(None)
        else:
            assert "symbol_line_filtered" not in result["values"]
            got.append(result["values"]["baud"])
    assert got == expected


def test_a_4800_bd_result_has_no_standard_view(tmp_path):
    result = fsk4.run(_audio(tmp_path, "rrc50", 50, baud=4800))
    v = result["values"]
    assert v["baud"] == 4800 and v["matched_view"] == "rrc0.5" and v["eye_open"] > 0.9
    assert [row[0] for row in result["table"]["rows"]] == ["raw", "rrc0.5", "rrc0.2"]
    assert not any(key.startswith("shaped_") or key in ("pulse_fit", "symbol_line_filtered") for key in v)
    assert [series["name"] for series in result["series"]] == ["response", "coherence", "histogram"]
    assert v["decisions_reason"] is None and not any("standard" in note for note in result["notes"])
