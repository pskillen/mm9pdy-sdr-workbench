"""fsk4 you can trust: the reliability gate on decision-directed figures, the tone test for the preamble, and the real
D890 take-3 key-ups (a closed-eye burst and the T5 preamble)."""

from __future__ import annotations

import csv
import gzip
from pathlib import Path

import numpy as np
import pytest
from scipy import signal

from tests.fsk4_helpers import analyse_to, lab_capture, lab_tables, load, rev_dir, whole
from workbench.analysis import keyup_audio
from workbench.analysis.builtins import fsk4, m17
from workbench.analysis.stream import detect
from workbench.sdk import synthetic

IQ = Path(__file__).parent / "fixtures" / "iq"
FS = 240_000


def measure(tmp_path: Path, iq: np.ndarray, n: int = 1, *, analyser=fsk4, **kw) -> dict | fsk4.Skipped:
    """fsk4 on the `n`-th key-up of `iq`, the way the worker runs it."""
    path = tmp_path / "iq.u8"
    np.asarray(iq, np.uint8).tofile(path)
    det = detect(path, FS, 50_000.0, threshold_db=10.0)
    return analyser.run(keyup_audio.load(det, det.keyups[n - 1], path), **kw)


def through(table: np.ndarray, *, high_pass: float = 0.0, low_pass: float = 0.0) -> np.ndarray:
    """An 8 kHz lab table through a radio's audio path: a 2-pole low-pass and a 1-pole high-pass (Hz, 0 for none)."""
    if low_pass:
        b, a = signal.butter(2, low_pass, fs=8000)
        table = signal.lfilter(b, a, table)
    if high_pass:
        b, a = signal.butter(1, high_pass, "high", fs=8000)
        table = signal.lfilter(b, a, table)
    return table


def capture(*, high_pass: float, low_pass: float, snr_db: float = 30.0) -> np.ndarray:
    burst, preamble = lab_tables()
    return synthetic.m17_lab_capture(
        through(burst, high_pass=high_pass, low_pass=low_pass),
        through(preamble, high_pass=high_pass, low_pass=low_pass),
        path="ideal",
        snr_db=snr_db,
    )


def _db_at(result: dict, hz: float) -> float:
    series = next(s for s in result["series"] if s["name"] == "response")
    return series["y"][min(range(len(series["x"])), key=lambda i: abs(series["x"][i] - hz))]


def _series(result: dict, name: str) -> dict:
    return next(s for s in result["series"] if s["name"] == name)


# A radio audio path that high-passes at 600 Hz closes the eye. The matched eye SNR reads 3.4 dB, there is no M17 sync
# and H(f), measured against the symbols the analyser decided, reads +0.5 dB at 300 Hz where the true path is -5.8 dB.
CLOSED = {"high_pass": 600.0, "low_pass": 3000.0}


def test_a_good_burst_passes_the_gate_and_h_of_f_is_flat(tmp_path):
    result = measure(tmp_path, lab_capture("ideal"))
    v = result["values"]
    assert v["decisions_reliable"] is True and v["decisions_reason"] is None
    assert v["eye_snr_db"] > 30
    assert abs(v["h_db_300hz"]) < 0.3 and abs(v["h_db_2400hz"]) < 0.3
    assert abs(_db_at(result, 300)) < 0.3
    assert not _series(result, "response").get("unreliable")
    assert not any("too closed" in note for note in result["notes"])


def test_the_gate_leaves_the_lossy_burst_alone(tmp_path):
    """A 3 kHz low-pass and 30 Hz high-pass open the eye only 0.25, but its decisions are right and H(f) is true: a
    gate on the opening alone (0.3) would wrongly trip here, which is why the gate reads the eye SNR."""
    result = measure(tmp_path, lab_capture("lossy"))
    v = result["values"]
    assert v["eye_open"] == pytest.approx(0.25, abs=0.05)
    assert v["decisions_reliable"] is True
    assert v["h_db_35hz"] == pytest.approx(-2.9, abs=0.3)
    assert not _series(result, "response").get("unreliable")


def test_a_closed_eye_trips_the_gate_and_h_of_f_is_marked_unreliable(tmp_path):
    iq = capture(**CLOSED)
    assert isinstance(measure(tmp_path, iq, analyser=m17), fsk4.Skipped)
    result = measure(tmp_path, iq, analyser=m17, expect=True)
    v = result["values"]
    assert v["mode"] == "4fsk" and v["m17_frames"] == 0
    assert v["eye_snr_db"] < fsk4.MIN_DECISION_SNR_DB
    assert v["decisions_reliable"] is False
    reason = v["decisions_reason"]
    assert reason.startswith("The eye is too closed to trust the symbol decisions")
    assert "H(f), the fitted outer and inner levels and the ratio" in reason and "not measurements" in reason
    assert reason in result["notes"]
    # H(f) is not presented as a measurement: no figures, and its curve is flagged for the page to draw hatched.
    assert not [key for key in v if key.startswith("h_")]
    assert _series(result, "response")["unreliable"] is True
    # The decision-directed estimate really would have misled: it reads about 6 dB better than the channel at 300 Hz.
    assert _db_at(result, 300) > -1.0  # the true path is -5.8 dB re 1 kHz


def test_the_threshold_sits_between_a_closed_eye_and_the_lossy_one(tmp_path):
    """The evidence behind 6 dB: an ideal burst reads 40 dB, the lossy path 9 dB, the closed channels 3 to 5 dB."""
    assert fsk4.reliability(9.0) == (True, None)
    assert fsk4.reliability(6.0)[0] is True
    ok, reason = fsk4.reliability(5.9)
    assert ok is False and "5.9 dB" in reason and "under 6 dB" in reason
    assert fsk4.reliability(float("nan"))[0] is False and fsk4.reliability(None)[0] is False


def test_the_flag_reaches_the_summary_and_the_export(tmp_path):
    folder = analyse_to(tmp_path, np.concatenate([capture(**CLOSED), lab_capture("ideal")]))
    results, _ = whole(folder)
    flags = [results[n]["values"].get("decisions_reliable") for n in sorted(results)]  # None: a preamble
    assert False in flags and True in flags
    summary = load(folder, "summary.json")
    assert [row["eye"].get("decisions_reliable") for row in summary["keyups"] if row.get("eye")] == flags
    light = load(folder, "fsk4.json")["keyups"]
    assert all(len(str(value)) < 2200 for value in light.values())
    rows = list(csv.DictReader((folder / "export" / "keyups.csv").open(encoding="utf-8")))
    exported = [row["fsk4_decisions_reliable"] for row in rows if row["fsk4_mode"]]
    assert exported == [{True: "true", False: "false", None: ""}[flag] for flag in flags]
    assert rev_dir(folder).exists()


def test_a_clean_2400_hz_tone_through_a_closed_eye_channel_is_a_preamble(tmp_path):
    """The T5 case. The channel sags the preamble's 2400 Hz tone (to about 1.5 kHz deviation, as the real key-up did)
    and its peak sits a few hertz off 2400, so the tone walks across the symbol clock: the sampled values spread and
    the share of near-zero symbols is no longer small. The tone test alone makes it a preamble."""
    iq = synthetic.tone_burst(1.4, 0.5, 0.0, 1500.0, 2395.0, amp=45.0, sigma=1.0)
    result = measure(tmp_path, iq)
    assert not isinstance(result, fsk4.Skipped)
    v = result["values"]
    assert v["inner_share"] > fsk4.PREAMBLE_SHARE  # the share test alone would have called this 4fsk
    assert v["mode"] == "preamble"
    assert v["preamble_matched_hz"] == pytest.approx(1076, rel=0.05) and v["preamble_raw_rms_hz"] > 900
    assert "decisions_reliable" not in v and not [key for key in v if key.startswith("h_")]


def test_the_two_level_rejection_stays(tmp_path):
    """A two-level 4800 Bd signal (not a 2400 Hz tone) is still skipped."""
    rng = np.random.default_rng(3)
    levels = np.where(rng.integers(0, 2, 6000) == 1, 1.0, -1.0)
    impulses = np.zeros(6000 * 40)
    impulses[::40] = levels
    from workbench.dsp.fsk4 import rrc_taps

    shaped = np.convolve(impulses, rrc_taps(0.5) * 40, "same")
    f = signal.resample_poly(shaped, 5, 4) * 2400.0
    n_pad = FS // 2
    deviation = np.zeros(2 * n_pad + len(f))
    deviation[n_pad : n_pad + len(f)] = f
    on = np.zeros(len(deviation), bool)
    on[n_pad : n_pad + len(f)] = True
    iq = synthetic._fm_iq(deviation, on, 50_000.0, 30.0, np.random.default_rng(1), FS)
    result = measure(tmp_path, iq)
    assert isinstance(result, fsk4.Skipped) and result.reason == fsk4.TWO_LEVEL


def _fixture(tmp_path: Path, name: str) -> np.ndarray:
    return np.frombuffer(gzip.decompress((IQ / f"{name}.u8.gz").read_bytes()), np.uint8)


def test_real_d890_t5_key_up_is_a_preamble(tmp_path):
    """Real key-up 6 of the D890 take 3: 1.38 s, spectrum peak 2398-2402 Hz. Before this fix it was called 4fsk
    (inner_share 0.48) and no preamble figure was produced."""
    iq = _fixture(tmp_path, "d890-take3-t5")
    assert isinstance(measure(tmp_path, iq, analyser=m17), fsk4.Skipped)
    result = measure(tmp_path, iq, analyser=m17, expect=True)
    assert not isinstance(result, fsk4.Skipped)
    v = result["values"]
    assert v["mode"] == "preamble"
    assert v["inner_share"] > fsk4.PREAMBLE_SHARE  # the old test would have said 4fsk
    assert v["preamble_matched_hz"] == pytest.approx(1477, abs=60)
    assert v["preamble_raw_rms_hz"] == pytest.approx(1268, abs=60)
    assert v["outer_vs_nominal_pct"] < -30  # the radio's audio path sags a 2.4 kHz tone: read it, it is a measurement


def test_real_d890_closed_eye_burst_is_flagged_and_h_of_f_is_not_a_measurement(tmp_path):
    """Real key-up 3 (first 1.17 s of it; the whole key-up reads 2.9 dB, this part 5.0): 47 % of the symbols are
    wrong against the transmitted table. H(f) read -3.6 dB at 300 Hz before; the true path there is -15 dB."""
    iq = _fixture(tmp_path, "d890-take3-burst")
    assert isinstance(measure(tmp_path, iq, analyser=m17), fsk4.Skipped)
    result = measure(tmp_path, iq, analyser=m17, expect=True)
    v = result["values"]
    assert v["mode"] == "4fsk" and v["m17_frames"] == 0
    assert v["eye_open"] < 0.1 and 2.0 < v["eye_snr_db"] < fsk4.MIN_DECISION_SNR_DB
    assert v["decisions_reliable"] is False
    assert not [key for key in v if key.startswith("h_")]
    assert _series(result, "response")["unreliable"] is True


@pytest.mark.parametrize(("name", "low"), [("m17-154528-short", 6.0), ("m17-155000-short", 6.0)])
def test_real_open_eye_captures_stay_reliable(tmp_path, name, low):
    """The false-alarm side on real data: the clipped overloaded capture (about 7.2 dB) and the clean one (about 8.8)
    both keep their H(f) and levels."""
    result = measure(tmp_path, _fixture(tmp_path, name))
    v = result["values"]
    assert v["mode"] == "4fsk" and v["decisions_reliable"] is True and v["decisions_reason"] is None
    assert v["eye_snr_db"] >= low
    assert "h_db_300hz" in v and not _series(result, "response").get("unreliable")


def test_a_closed_eye_leaves_out_the_percentages_off_nominal(tmp_path):
    iq = capture(**CLOSED)
    assert isinstance(measure(tmp_path, iq, analyser=m17), fsk4.Skipped)
    closed = measure(tmp_path, iq, analyser=m17, expect=True)
    v = closed["values"]
    assert v["decisions_reliable"] is False and v["nominal_outer_hz"] == 2400.0
    assert "outer_vs_nominal_pct" not in v and "inner_vs_nominal_pct" not in v
    ok = measure(tmp_path, lab_capture("ideal"), analyser=m17, expect=True)["values"]
    assert "outer_vs_nominal_pct" in ok and "inner_vs_nominal_pct" in ok


def test_the_threshold_text_never_rounds_up_to_the_limit_and_zero_error_is_reliable():
    ok, reason = fsk4.reliability(5.96)
    assert ok is False and "5.9 dB" in reason and "6.0 dB" not in reason
    assert fsk4.reliability(float("inf")) == (True, None)
