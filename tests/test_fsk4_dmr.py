"""The DMR analyser: the gate's SYNC-train pass, eyes over the bursts only, the DMR values, the frames file, and the
two committed slices of the owner's DM-32UV run."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import numpy as np
import pytest

from tests.dmr_helpers import decode
from tests.fsk4_helpers import analyse_to, legacy_fsk4, load, rev_dir, whole
from workbench.analysis import keyup_audio
from workbench.analysis.builtins import dmr as dmr_analyser
from workbench.analysis.builtins import fsk4, m17
from workbench.analysis.stream import detect
from workbench.analysis.worker import analyse_run, retest_run
from workbench.dsp import fsk4 as dsp
from workbench.sdk import synthetic

IQ = Path(__file__).parent / "fixtures" / "iq"


def measure(
    tmp_path: Path, iq: np.ndarray, offset: float = 50_000.0, *, analyser=dmr_analyser, **kw
) -> dict | fsk4.Skipped:
    """One analyser on the first key-up of `iq`, the way the worker runs it, for a carrier `offset` Hz above the tuner."""
    path = tmp_path / "iq.u8"
    np.asarray(iq, np.uint8).tofile(path)
    det = detect(path, 240_000, offset, threshold_db=10.0)
    return analyser.run(keyup_audio.load(det, det.keyups[0], path), **kw)


def over(superframes=8, **kw) -> np.ndarray:
    return synthetic.dmr_voice(superframes, **kw)


def slice_iq(name: str) -> np.ndarray:
    return np.frombuffer(gzip.decompress((IQ / f"{name}.u8.gz").read_bytes()), np.uint8)


@pytest.fixture(scope="module")
def synthetic_result(tmp_path_factory):
    return measure(tmp_path_factory.mktemp("dmr"), over(8, src=2357910, dst=9))


@pytest.fixture(scope="module")
def silent_slice(tmp_path_factory):
    return measure(tmp_path_factory.mktemp("silent"), slice_iq("dmr-silent-short"), offset=60_000.0)


def test_the_gate_lets_a_dmr_over_in_by_its_sync_train(synthetic_result):
    assert not isinstance(synthetic_result, fsk4.Skipped)
    v = synthetic_result["values"]
    assert v["dmr_sync_found"] is True
    assert v["symbol_rate_hz"] == pytest.approx(4800.0, abs=0.01)  # from the SYNC train, not the clock line
    assert v["protocol"] == "dmr"  # auto resolves to dmr
    assert (v["dmr_colour_code"], v["dmr_call"], v["dmr_src"], v["dmr_dst"]) == (1, "group", 2357910, 9)
    assert (v["dmr_lc_from"], v["dmr_lc_ok"], v["dmr_sync"]) == ("header", True, "MS sourced")


def test_the_eye_is_measured_over_the_bursts_and_headlines_the_alpha_02_view(synthetic_result):
    v = synthetic_result["values"]
    assert v["matched_view"] == "rrc0.2" and v["eye_open"] == v["eye_open_rrc02"] and v["eye_open"] >= 0.9
    assert v["eye_open_rrc05"] < v["eye_open"]
    assert v["outer_hz"] == pytest.approx(1946, abs=8) and v["inner_hz"] == pytest.approx(648, abs=8)
    assert abs(v["outer_vs_nominal_pct"]) < 1 and v["symbols"] > 6000  # the bursts' symbols only: about 50 x 132
    assert v["decisions_reliable"] is True
    assert v["mode"] == "4fsk"
    density = synthetic_result["density"]
    assert [view["name"] for view in density] == ["raw", "rrc0.5", "rrc0.2"]


def test_the_burst_counts_and_the_ber_estimate(synthetic_result):
    v = synthetic_result["values"]
    assert (v["dmr_bursts"], v["dmr_superframes"], v["dmr_voice_bursts"]) == (50, 8, 48)
    assert (v["dmr_lc_headers"], v["dmr_terminators"], v["dmr_csbk"], v["dmr_idle"]) == (1, 1, 0, 0)
    assert v["dmr_bursts_expected"] >= 49 and 0.99 <= v["dmr_burst_share"] <= 1.0
    assert v["dmr_burst_period_ms"] == 60.0 and v["dmr_continuous"] is False
    assert 0.45 < v["dmr_on_air_share"] < 0.55
    assert v["ber_est"] == 0.0 and v["ber_bits"] == 2832 and v["ber_frames"] == 50
    assert (v["dmr_embedded_lc_ok"], v["dmr_embedded_lc_blocks"]) == (8, 8)
    assert v["dmr_privacy"] is False and v["dmr_service_options"] == 0 and v["dmr_voice_frames"] == 144


def test_h_of_f_is_not_measured_on_bursts(synthetic_result):
    v = synthetic_result["values"]
    assert not any(key.startswith("h_") for key in v)
    assert [s["name"] for s in synthetic_result["series"]] == ["histogram"]
    assert any("H(f) is not measured on TDMA bursts" in note for note in synthetic_result["notes"])


def test_m17_rejects_a_dmr_burst_without_a_valid_clock(tmp_path):
    iq = over(4)
    # The key-up has no 4800 Bd clock the gate trusts, and DMR recovers it from burst sync.
    skipped = measure(tmp_path, iq, analyser=m17)
    assert isinstance(skipped, fsk4.Skipped) and "4800 Bd" in skipped.reason
    result = measure(tmp_path, iq, analyser=m17, expect=True, n=1, voice_dir=tmp_path / "m17")
    assert result["status"] == "ok" and result["values"]["sync"] is False
    assert not (tmp_path / "m17").exists()


def test_dmr_results_only_include_dmr_decode_fields(tmp_path):
    v = measure(tmp_path, over(4), expect=True)["values"]
    assert v["protocol"] == "dmr" and {"m17_sync_found", "m17_frames"}.isdisjoint(v)
    assert v["dmr_sync_found"] is True and v["matched_view"] == "rrc0.2"


def test_a_continuous_dmr_key_up_keeps_h_of_f_against_alpha_02(tmp_path):
    result = measure(tmp_path, over(10, period="continuous"))
    v = result["values"]
    assert v["dmr_sync_found"] and v["dmr_continuous"] is True and v["dmr_burst_period_ms"] == 30.0
    assert v["h_db_300hz"] is not None and v["matched_view"] == "rrc0.2"
    assert [s["name"] for s in result["series"]][:2] == ["response", "coherence"]


def test_noise_and_analogue_voice_are_still_skipped(tmp_path):
    voice = synthetic.tone_burst(1.0, 0.5, 300.0, 2500.0, 1000.0, amp=50, seed=3)
    assert isinstance(measure(tmp_path, voice), fsk4.Skipped)
    iq = synthetic.fsk4_burst(1.0, 0.5)
    assert isinstance(measure(tmp_path, iq), fsk4.Skipped)
    generic = measure(tmp_path, iq, analyser=fsk4)
    assert {"dmr_sync_found", "protocol"}.isdisjoint(generic["values"])
    assert generic["values"]["matched_view"] == "rrc0.5"


def test_the_m17_values_keep_their_view_and_gain_the_new_ones(tmp_path):
    from tests.fsk4_helpers import lab_capture

    v = measure(tmp_path, lab_capture("ideal"), analyser=m17)["values"]
    assert v["matched_view"] == "rrc0.5" and v["eye_open_rrc05"] == v["eye_open"]
    assert "dmr_sync_found" not in v and v["protocol"] == "m17"


# --- the committed slices of the owner's DM-32UV run ---


def test_the_silent_slice_decodes_as_group_call_2357910_to_9(silent_slice):
    assert not isinstance(silent_slice, fsk4.Skipped)
    v = silent_slice["values"]
    assert v["dmr_sync_found"] and v["dmr_sync"] == "MS sourced" and v["dmr_colour_code"] == 1
    assert (v["dmr_call"], v["dmr_src"], v["dmr_dst"], v["dmr_lc_from"], v["dmr_lc_ok"]) == (
        "group",
        2357910,
        9,
        "header",
        True,
    )
    assert (v["dmr_bursts"], v["dmr_lc_headers"], v["dmr_superframes"], v["dmr_voice_bursts"]) == (25, 3, 4, 22)
    assert v["symbol_rate_hz"] == pytest.approx(4800.0, abs=0.1)
    assert 0.25 < v["dmr_on_air_share"] < 0.7 and v["dmr_burst_share"] == 1.0


def test_the_slices_read_poorly_and_the_speech_over_reads_worse(silent_slice, tmp_path):
    speech = measure(tmp_path, slice_iq("dmr-speech-short"), offset=60_000.0)
    quiet, loud = silent_slice["values"], speech["values"]
    assert (loud["dmr_call"], loud["dmr_src"], loud["dmr_dst"], loud["dmr_colour_code"]) == ("group", 2357910, 9, 1)
    assert 0.08 < quiet["eye_open"] < 0.25 and loud["eye_open"] < 0.15  # the design's runs read 0.17 and 0.06
    assert quiet["eye_open"] > loud["eye_open"] and quiet["eye_snr_db"] > loud["eye_snr_db"]
    assert 0.005 < quiet["ber_est"] < 0.03 and 0.01 < loud["ber_est"] < 0.05  # 1.4 % and 3.4 % over whole overs
    assert loud["ber_est"] > quiet["ber_est"]
    assert abs(quiet["outer_vs_nominal_pct"]) < 5 and abs(loud["outer_vs_nominal_pct"]) < 5


# --- the frames file (decision 106) ---


def frame_records(path: Path) -> list[tuple[int, bytes]]:
    data = path.read_bytes()
    assert len(data) % 10 == 0
    return [(data[i], data[i + 1 : i + 10]) for i in range(0, len(data), 10)]


def sent_frames(bursts) -> list[bytes]:
    """The 72-bit frames of every voice burst, in order, packed MSB first."""
    out = []
    for label, packed in bursts:
        if label not in "ABCDEF":
            continue
        bits = np.unpackbits(np.frombuffer(packed, np.uint8))
        vocoder = np.concatenate([bits[:108], bits[156:]])
        out += [np.packbits(vocoder[72 * i : 72 * i + 72]).tobytes() for i in range(3)]
    return out


def test_the_frames_file_round_trips_the_payload_bits_exactly(tmp_path):
    bursts = synthetic.dmr_bursts(5, seed=17, sync="dm2")
    folder = analyse_to(tmp_path, synthetic.dmr_voice(bursts=bursts))
    records = frame_records(rev_dir(folder) / "dmr" / "1.frames")
    want = sent_frames(bursts)
    assert len(records) == len(want) == 90
    assert all(status == 0 for status, _ in records)
    assert [payload for _, payload in records] == want
    description = load(folder, "dmr/1.json")
    assert description["format"] == "dmr-ambe72-v1" and description["frame_ms"] == 20
    assert (description["frames"], description["erasures"], description["slot"]) == (90, 0, 2)
    assert 0.0 < description["t0"] < 1.0 and "no vocoder FEC" in description["layout"]
    found, _ = whole(folder, analyser="dmr")
    assert found["1"]["values"]["dmr_voice_frames"] == 90


def records_of(voice: dict) -> list[tuple[int, bytes]]:
    data = voice["data"]
    return [(data[i], data[i + 1 : i + 10]) for i in range(0, len(data), 10)]


def test_a_dropped_burst_gives_three_erasures_in_its_place():
    bursts = synthetic.dmr_bursts(3, seed=4)
    # Index 0 is the header; the second superframe is 7-12 and its C is 9. (Decoded straight from the signal: the
    # detector would split the key-up at a hole this long.)
    voice = dmr_analyser.voice_frames(decode(synthetic.dmr_voice(bursts=bursts, drop=(9,))))
    want = sent_frames(bursts)
    records = records_of(voice)
    assert len(records) == len(want) == 54 and voice["erasures"] == 3
    gone = range(3 * 8, 3 * 8 + 3)  # voice bursts 0-5 are the first superframe, then A 6, B 7, C 8
    for i, (status, payload) in enumerate(records):
        assert (status, payload) == ((1, bytes(9)) if i in gone else (0, want[i]))


def test_a_missing_superframe_is_filled_so_the_time_stays_right():
    bursts = synthetic.dmr_bursts(3, seed=5)
    voice = dmr_analyser.voice_frames(
        decode(synthetic.dmr_voice(bursts=bursts, drop=(7,)))
    )  # the second superframe's A
    want = sent_frames(bursts)
    records = records_of(voice)
    assert len(records) == 54 and voice["erasures"] == 18
    for i, (status, payload) in enumerate(records):
        assert (status, payload) == ((0, want[i]) if i < 18 or i >= 36 else (1, bytes(9)))


def test_there_is_no_frames_file_without_voice_bursts_or_dmr(tmp_path):
    folder = analyse_to(tmp_path, synthetic.fsk4_burst(1.0, 0.5))
    assert not (rev_dir(folder) / "dmr").exists()


def test_a_re_analysis_of_another_analyser_carries_the_frames_over(tmp_path):
    folder = analyse_to(tmp_path, over(3))
    analyse_run(folder, 2, only="levels")
    assert (rev_dir(folder, 2) / "dmr" / "1.frames").is_file()
    assert json.loads((rev_dir(folder, 2) / "dmr" / "1.json").read_text())["format"] == "dmr-ambe72-v1"


# --- the DSP pieces ---


def test_the_burst_mask_finds_the_on_air_share_and_calls_a_steady_carrier_continuous():
    rng = np.random.default_rng(1)
    on = np.tile(np.r_[np.ones(1320), np.zeros(1560)], 20)
    bb = (on * 10 + rng.normal(0, 0.1, len(on))).astype(complex)
    _mask, share, bursty = dsp.burst_mask(bb)
    assert bursty and share == pytest.approx(1320 / 2880, abs=0.02)
    steady = np.ones(5000, complex) * 10 + rng.normal(0, 0.1, 5000)
    assert dsp.burst_mask(steady)[1:] == (1.0, False)


def test_erode_shortens_each_run_at_both_ends():
    mask = np.zeros(100, bool)
    mask[10:50] = True
    mask[60:64] = True
    out = dsp.erode(mask, 5)
    assert out[15:45].all() and not out[:15].any() and not out[45:].any()  # the 4-sample run vanishes


def test_the_eye_over_given_instants_ignores_the_gaps():
    rng = np.random.default_rng(3)
    levels = np.array([-1.0, -1 / 3, 1 / 3, 1.0])
    symbols = levels[rng.integers(0, 4, 4000)]
    impulses = np.zeros(4000 * dsp.SPS)
    impulses[:: dsp.SPS] = symbols
    from scipy import signal

    shaped = signal.fftconvolve(impulses, dsp.rrc_taps(0.2) * dsp.SPS, "same") * 1944
    shaped[1000 * dsp.SPS : 1200 * dsp.SPS] = rng.normal(0, 8000, 200 * dsp.SPS)  # a gap of noise
    instants = np.concatenate([np.arange(0, 990), np.arange(1210, 4000)]) * dsp.SPS  # not the symbols the gap smears
    info, _g, pv = dsp.eye(shaped, 0.2, instants=instants)
    assert info["eye_open"] > 0.9 and info["outer_hz"] == pytest.approx(1944, rel=0.02) and len(pv) < 3800
    keep = np.ones(len(shaped), bool)
    keep[1000 * dsp.SPS : 1200 * dsp.SPS] = False
    masked = dsp.eye(shaped, 0.2, keep=keep)[0]
    assert masked["eye_open"] > 0.9


# --- export ---


def test_keyups_csv_has_the_dmr_columns_blank_on_a_key_up_that_is_not_dmr(tmp_path):
    import csv
    import io

    from workbench.store.export import FSK4_COLUMNS, write_export

    names = [name for name, _ in FSK4_COLUMNS]
    assert names[names.index("fsk4_ber_frames") + 1 :][:11] == [
        "fsk4_dmr_sync",
        "fsk4_dmr_colour_code",
        "fsk4_dmr_call",
        "fsk4_dmr_src",
        "fsk4_dmr_dst",
        "fsk4_dmr_bursts",
        "fsk4_dmr_bursts_expected",
        "fsk4_dmr_superframes",
        "fsk4_dmr_terminators",
        "fsk4_dmr_lc_ok",
        "fsk4_matched_view",
    ]
    folder = legacy_fsk4(tmp_path, "mixed-dmr")
    write_export(folder, 1)
    rows = list(csv.DictReader(io.StringIO((folder / "export" / "keyups.csv").read_text())))
    dmr_row = next(row for row in rows if row["fsk4_dmr_sync"])
    assert dmr_row["fsk4_dmr_sync"] == "MS sourced" and dmr_row["fsk4_dmr_colour_code"] == "1"
    assert (dmr_row["fsk4_dmr_call"], dmr_row["fsk4_dmr_src"], dmr_row["fsk4_dmr_dst"]) == ("group", "2357910", "9")
    assert dmr_row["fsk4_dmr_lc_ok"] == "true" and dmr_row["fsk4_matched_view"] == "rrc0.2"
    assert int(dmr_row["fsk4_dmr_bursts"]) == 20 and int(dmr_row["fsk4_dmr_superframes"]) == 3
    others = [row for row in rows if row is not dmr_row and row["fsk4_mode"]]
    assert others and all(row["fsk4_dmr_sync"] == "" and row["fsk4_dmr_src"] == "" for row in others)


# --- the frames file: time base, real slices, continuous mode, the SDK path ---


def test_t0_is_the_first_symbol_of_the_first_a_burst_and_frames_are_20_ms_apart():
    voice = dmr_analyser.voice_frames(decode(synthetic.dmr_voice(3, seed=2)))
    # The header is burst 0; A is burst 1, centred at pad + 1 burst period + half a slot, its first symbol 65.5 symbols earlier.
    assert voice["t0"] == pytest.approx(0.5 + 0.060 + 0.015 - 65.5 / 4800, abs=0.001)
    assert voice["frames"] * 0.020 == pytest.approx(3 * 0.360)  # three superframes of 360 ms


def test_the_real_slices_have_a_frames_file_with_the_unfinished_superframe_padded():
    voice = dmr_analyser.voice_frames(decode_slice("dmr-silent-short"))
    assert voice["frames"] == 72 and voice["erasures"] == 6  # 22 voice bursts found, E and F of the fourth are padded
    records = records_of(voice)
    assert all(status == 1 for status, _ in records[-6:]) and all(status == 0 for status, _ in records[:-6])
    assert voice["slot"] is None and 0.65 < voice["t0"] < 0.72  # 0.5 s of lead-in, three headers


def decode_slice(name: str) -> dict:
    from tests.dmr_helpers import discriminator
    from workbench.dsp import dmr

    return dmr.inspect(discriminator(slice_iq(name), rf_hz=60_000.0))


def test_a_continuous_key_up_gets_no_frames_file_and_says_why(tmp_path):
    folder = analyse_to(tmp_path, over(6, period="continuous"))
    assert not (rev_dir(folder) / "dmr" / "1.frames").exists()
    result = whole(folder, analyser="dmr")[0]["1"]
    assert result["values"]["dmr_continuous"] is True and result["values"]["dmr_voice_frames"] == 0
    assert any("No DMR voice frames file" in note for note in result["notes"])


def test_a_dmr_over_works_through_make_keyup():
    keyup, _ctx = synthetic.make_keyup(over(4, src=2357910, dst=9), builtins=("levels", "dmr"))
    values = keyup.values["dmr"]
    assert values["dmr_src"] == 2357910 and values["protocol"] == "dmr"


def test_the_ber_note_says_coarse_when_coverage_is_full_but_the_bits_are_few(silent_slice):
    notes = silent_slice["notes"]
    assert any("only 1656 bits" in note and "coarse" in note for note in notes)
    assert not any("true rate is higher" in note for note in notes)


def test_named_dmr_rerun_owns_the_frame_folder_when_carrying_legacy_fsk4(tmp_path):
    from tests.decoder_helpers import fake_decoder, setting
    from tests.test_runs_api import authorize, make_client
    from workbench import decoders
    from workbench.store.runs import write_json

    data = tmp_path / "data"
    manifest = {
        "tests": [{"id": "dmr-synced", "kind": "threshold", "pass": "dmr.dmr_sync_found == true"}],
        "results_table": {
            "group_by": [],
            "columns": ["decoded", {"id": "dmr_sync", "label": "DMR sync", "count": "dmr.dmr_sync_found == true"}],
        },
    }
    folder = analyse_to(data / "runs" / "default", over(3), only="levels", manifest=manifest)
    first = rev_dir(folder)
    legacy = load(legacy_fsk4(tmp_path, "mixed-dmr"), "fsk4.json")
    legacy["keyups"] = {"1": legacy["keyups"]["1"]}
    write_json(first / "fsk4.json", legacy)
    old_result = (first / "fsk4.json").read_bytes()
    (first / "dmr").mkdir()
    (first / "dmr" / "1.frames").write_bytes(b"old frame file")
    (first / "fsk4").mkdir()
    (first / "fsk4" / "k01-voice.wav").write_bytes(b"old voice file")

    decoder = decoders.validate_dmr(setting(fake_decoder(tmp_path), 30))
    analyse_run(folder, 2, only="dmr", dmr_decoder=decoder)
    second = rev_dir(folder, 2)
    assert (first / "fsk4.json").read_bytes() == (second / "fsk4.json").read_bytes() == old_result
    assert (second / "fsk4" / "k01-voice.wav").read_bytes() == b"old voice file"
    assert (second / "dmr" / "1.frames").read_bytes() != b"old frame file"
    assert (first / "dmr" / "1.frames").read_bytes() == b"old frame file"
    assert load(folder, "dmr.json", 2)["keyups"]["1"]["values"]["dmr_voice_frames"] == 54
    eye = load(folder, "summary.json", 2)["keyups"][0]["eye"]
    assert eye["dmr_sync_found"] is True and eye["dmr_src"] == 2351234 and eye["voice_decoded"] is True

    with make_client(data) as client:
        authorize(client)
        url = "/api/runs/default/run/revs/2/voice/1.wav"
        assert client.get(url).content == b"old voice file"
        dmr_audio = (second / "dmr" / "k01-voice.wav").read_bytes()
        assert dmr_audio.startswith(b"RIFF") and client.get(url, params={"analyser": "dmr"}).content == dmr_audio

    retest_run(folder, 3, point=False)
    third = rev_dir(folder, 3)
    for name in (
        "fsk4.json",
        "fsk4/k01-voice.wav",
        "dmr.json",
        "dmr/k01.json",
        "dmr/1.frames",
        "dmr/1.json",
        "dmr/k01-voice.wav",
    ):
        assert (third / name).read_bytes() == (second / name).read_bytes(), name
    assert load(folder, "summary.json", 3)["keyups"] == load(folder, "summary.json", 2)["keyups"]
    totals = load(folder, "table.json", 3)["totals"]["cells"]
    assert totals["dmr_sync"] == 1 and totals["decoded"] == 0
    assert load(folder, "tests.json", 3)["keyups"]["1"]["verdict"]["verdict"] == "pass"
