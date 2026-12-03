"""Decoded M17 voice on real captures, through the whole analysis: two healthy transmitters and a slice of the owner's
faulty DM-32UV run (quiet, almost all bass, the first LSP pinned at its minimum). Needs libcodec2 (skips without it)."""

import csv
import gzip
import io
import wave
from pathlib import Path

import numpy as np
import pytest

from tests.fsk4_helpers import analyse_to, legacy_fsk4, load, rev_dir, whole
from workbench.analysis.worker import analyse_run
from workbench.dsp import codec2
from workbench.store import mp3
from workbench.store.export import write_export

IQ = Path(__file__).parent / "fixtures" / "iq"
pytestmark = pytest.mark.skipif(not codec2.available()[0], reason="libcodec2 not installed")


def _run(tmp_path_factory, name):
    root = tmp_path_factory.mktemp(name)
    plain, packed = IQ / f"{name}.u8", IQ / f"{name}.u8.gz"
    iq = plain if plain.exists() else np.frombuffer(gzip.decompress(packed.read_bytes()), np.uint8)
    return analyse_to(root, iq, name=name, offset_hz=60_000 if name.startswith("dm32") else 50_000)


@pytest.fixture(scope="module")
def good(tmp_path_factory):
    return _run(tmp_path_factory, "m17-154528")


@pytest.fixture(scope="module")
def clean(tmp_path_factory):
    return _run(tmp_path_factory, "m17-155000")


@pytest.fixture(scope="module")
def faulty(tmp_path_factory):
    return _run(tmp_path_factory, "dm32-fault-short")


def _values(folder):
    results, skipped = whole(folder, analyser="m17")
    assert skipped == {} and list(results) == ["1"]
    return results["1"]["values"], results["1"]["notes"]


def test_a_healthy_transmitter_reads_about_minus_20_dbfs_with_a_little_bass(good):
    v, notes = _values(good)
    assert v["voice_decoded"] is True and v["voice_reason"] is None and v["voice_codec"] == 3200
    assert (v["voice_frames"], v["voice_frames_missing"], v["voice_frames_skipped"]) == (74, 4, 0)
    assert v["voice_s"] == pytest.approx(3.12, abs=0.01)
    assert v["voice_rms_dbfs"] == pytest.approx(-19.2, abs=1) and v["voice_low_share"] < 0.2
    assert v["c2_energy_median"] == pytest.approx(22, abs=1.5) and v["c2_lsp1_min_share"] == 0.0
    assert not (v["voice_silent"] or v["voice_quiet"] or v["voice_bass_heavy"])
    assert 0.8 < v["voice_active_share"] < 0.95
    assert any("4 of 78 voice frames were missing" in note for note in notes)
    assert not any("microphone" in note for note in notes)


def test_the_clean_capture_has_no_missing_frames(clean):
    v, _ = _values(clean)
    assert (v["voice_frames"], v["voice_frames_missing"], v["m17_type_hex"]) == (78, 0, "0045")
    assert v["voice_rms_dbfs"] == pytest.approx(-19.2, abs=1) and v["voice_low_share"] < 0.2
    assert v["c2_energy_median"] == pytest.approx(22, abs=1.5) and v["c2_lsp1_min_share"] == 0.0


def test_the_faulty_radios_voice_reads_quiet_bassy_and_with_the_first_lsp_pinned(faulty):
    """The owner's DM-32UV: eye and bit errors perfect, nothing else flagged it. These are warnings, never a verdict."""
    v, notes = _values(faulty)
    assert v["m17_type_hex"] == "0085" and v["mode"] == "4fsk" and v["voice_decoded"] is True
    assert v["voice_rms_dbfs"] < -36 and v["voice_low_share"] > 0.85
    assert v["c2_energy_median"] <= 9 and v["c2_lsp1_min_share"] > 0.9
    assert v["voice_quiet"] is True and v["voice_bass_heavy"] is True and v["voice_silent"] is False
    assert notes[0].startswith("Quiet and mostly bass, with the first LSP at its minimum in ")
    assert "DC offset" in notes[0]


def test_the_wav_is_8_khz_mono_in_the_m17_folder_and_named_in_the_values(good):
    v, _ = _values(good)
    assert v["voice_file"] == "m17/k01-voice.wav"
    with wave.open(str(rev_dir(good) / v["voice_file"])) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, 8000)
        assert wav.getnframes() / 8000 == pytest.approx(v["voice_s"], abs=0.001)


def test_a_legacy_voice_summary_and_csv_keep_the_voice_values(tmp_path):
    faulty = legacy_fsk4(tmp_path, "faulty")
    write_export(faulty, 1)
    row = load(faulty, "summary.json")["keyups"][0]["eye"]
    assert row["voice_decoded"] is True and row["voice_quiet"] is True and row["voice_bass_heavy"] is True
    assert row["voice_rms_dbfs"] < -36 and row["c2_energy_median"] <= 9
    rows = list(csv.DictReader(io.StringIO((faulty / "export" / "keyups.csv").read_text())))
    assert rows[0]["fsk4_voice_decoded"] == "true" and rows[0]["fsk4_voice_quiet"] == "true"
    assert float(rows[0]["fsk4_voice_low_share"]) > 0.85 and float(rows[0]["fsk4_c2_lsp1_min_share"]) > 0.9
    assert rows[0]["fsk4_voice_silent"] == "false"


def test_re_running_audio_alone_keeps_the_voice_and_m17_alone_rewrites_it(tmp_path_factory):
    folder = _run(tmp_path_factory, "m17-155000-short")
    wav = rev_dir(folder) / "m17" / "k01-voice.wav"
    first = wav.read_bytes()
    analyse_run(folder, 2, only="audio")
    assert (rev_dir(folder, 2) / "m17" / "k01-voice.wav").read_bytes() == first
    assert whole(folder, 2, analyser="m17")[0]["1"]["values"]["voice_file"] == "m17/k01-voice.wav"
    analyse_run(folder, 3, only="m17")
    again = (rev_dir(folder, 3) / "m17" / "k01-voice.wav").read_bytes()
    assert len(again) == len(first)  # rewritten (the unvoiced samples may differ: Codec 2's random phase)


def test_without_libcodec2_the_eye_is_unchanged_and_the_row_says_why(tmp_path_factory, monkeypatch):
    monkeypatch.setattr(codec2, "_try", lambda name: None)
    codec2.reset()
    try:
        folder = _run(tmp_path_factory, "m17-155000-short")
    finally:
        monkeypatch.undo()
        codec2.reset()
    v, _ = _values(folder)
    assert v["voice_decoded"] is False and v["voice_reason"] == codec2.MISSING
    assert v["mode"] == "4fsk" and v["m17_frames"] == 29 and v["eye_open"] is not None
    assert "voice_rms_dbfs" not in v and "voice_file" not in v and "voice_mp3_file" not in v
    assert not (rev_dir(folder) / "m17" / "k01-voice.wav").exists()


def test_an_error_in_the_voice_step_does_not_lose_the_eye(tmp_path_factory, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("deliberate\nfailure")

    monkeypatch.setattr(codec2, "decode", broken)
    folder = _run(tmp_path_factory, "m17-155000-short")
    v, _ = _values(folder)
    assert v["voice_decoded"] is False and v["voice_reason"] == "The voice could not be decoded: deliberate failure"
    assert v["mode"] == "4fsk" and v["eye_open"] is not None and v["m17_frames"] == 29


@pytest.mark.parametrize("expect", [False, True])
def test_a_key_up_with_no_m17_sync_gets_no_voice_values(tmp_path, expect):
    from tests.test_fsk4_trust import CLOSED, capture

    settings = {"mode": "expect"} if expect else {}
    folder = analyse_to(tmp_path, capture(**CLOSED), manifest={"analysers": {"m17": settings}})
    results, skipped = whole(folder, analyser="m17")
    if not expect:
        assert not results and skipped
        return
    assert results
    for result in results.values():
        v = result["values"]
        assert v["m17_sync_found"] is False
        assert not [key for key in v if key.startswith(("voice_", "c2_"))]


@pytest.mark.skipif(not mp3.available()[0], reason="libmp3lame not installed")
def test_the_mp3_sits_beside_the_wav_and_is_named_in_the_values(good):
    v, _ = _values(good)
    assert v["voice_mp3_file"] == "m17/k01-voice.mp3"
    data = (rev_dir(good) / v["voice_mp3_file"]).read_bytes()
    assert int.from_bytes(data[:4], "big") >> 21 == 0x7FF and len(data) > 5000


def test_without_libmp3lame_the_wav_is_still_written_and_the_values_say_why(tmp_path_factory, monkeypatch):
    monkeypatch.setattr(mp3, "_try", lambda name: None)
    mp3.reset()
    try:
        folder = _run(tmp_path_factory, "m17-155000-short")
    finally:
        monkeypatch.undo()
        mp3.reset()
    v, notes = _values(folder)
    assert v["voice_decoded"] is True and v["voice_file"] == "m17/k01-voice.wav"
    assert v["voice_mp3_file"] is None and mp3.MISSING in notes
    assert (rev_dir(folder) / "m17" / "k01-voice.wav").is_file()
    assert not (rev_dir(folder) / "m17" / "k01-voice.mp3").exists()


def test_a_failing_encoder_costs_only_the_mp3(tmp_path_factory, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("deliberate\nfailure")

    monkeypatch.setattr(mp3, "encode", broken)
    monkeypatch.setattr(mp3, "available", lambda: (True, None))
    folder = _run(tmp_path_factory, "m17-155000-short")
    v, notes = _values(folder)
    assert v["voice_decoded"] is True and v["voice_mp3_file"] is None
    assert "MP3 not made: deliberate failure" in notes
