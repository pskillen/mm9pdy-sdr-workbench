"""The DMR analyser with the owner's DMR voice decoder: the frames file goes to the program, its WAV goes the way M17's voice
goes. Uses the committed `dmr-*-short` slices of the owner's DM-32UV run and a fake decoder; no real decoder is
involved anywhere."""

from __future__ import annotations

import gzip
import json
import wave
from pathlib import Path

import numpy as np
import pytest

from tests.decoder_helpers import fake_decoder, frames_file, setting
from tests.fsk4_helpers import analyse_to, legacy_fsk4, rev_dir, whole
from workbench import decoders
from workbench.analysis import keyup_audio, voice_hook
from workbench.analysis.builtins import dmr
from workbench.analysis.stream import detect

IQ = Path(__file__).parent / "fixtures" / "iq"


def slice_iq(name: str) -> np.ndarray:
    return np.frombuffer(gzip.decompress((IQ / f"{name}.u8.gz").read_bytes()), np.uint8)


def measure(tmp_path: Path, name: str, **kw) -> dict:
    """DMR on the first key-up of a slice, the way the worker runs it, with the revision's folders under tmp_path."""
    path = tmp_path / "iq.u8"
    slice_iq(name).tofile(path)
    det = detect(path, 240_000, 60_000.0, threshold_db=10.0)
    return dmr.run(
        keyup_audio.load(det, det.keyups[0], path),
        n=1,
        voice_dir=tmp_path / "dmr",
        frames_dir=tmp_path / "dmr",
        **kw,
    )


def run_decoder(tmp_path, mode="ok", timeout=30, name="dmr-silent-short") -> dict:
    script = fake_decoder(tmp_path, mode)
    return measure(tmp_path, name, decoder=decoders.validate_dmr(setting(script, timeout)))


def wav_blocks(path: Path) -> np.ndarray:
    with wave.open(str(path)) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, 8000)
        pcm = np.frombuffer(wav.readframes(wav.getnframes()), "<i2")
    return pcm.reshape(-1, 160)


def test_without_a_decoder_nothing_changes(tmp_path):
    result = measure(tmp_path, "dmr-silent-short")
    v = result["values"]
    assert v["dmr_voice_frames"] == 72 and "voice_decoded" not in v and "voice_decoder" not in v
    assert not (tmp_path / "dmr" / "k01-voice.wav").exists()
    assert (tmp_path / "dmr" / "1.frames").is_file()


def test_the_decoders_wav_goes_through_the_m17_voice_path(tmp_path):
    script = fake_decoder(tmp_path)
    result = measure(tmp_path, "dmr-silent-short", decoder=decoders.validate_dmr(setting(script, 30)))
    v = result["values"]
    assert v["voice_decoded"] is True and v["voice_reason"] is None
    assert v["voice_codec"] == 2450 and v["voice_s"] == pytest.approx(72 * 0.02)
    assert (v["voice_frames"], v["voice_frames_missing"], v["voice_frames_skipped"]) == (66, 6, 0)
    assert v["voice_file"] == "dmr/k01-voice.wav" and (tmp_path / v["voice_file"]).is_file()
    assert v["voice_mp3_file"] is None or (tmp_path / v["voice_mp3_file"]).is_file()
    assert v["c2_energy_median"] is None and v["c2_lsp1_min_share"] is None  # Codec 2-only readings
    assert v["voice_rms_dbfs"] == pytest.approx(-15.3, abs=0.5) and v["voice_silent"] is False
    assert v["voice_decoder"] == "fake-dmr-ok" and len(v["voice_decoder_sha256"]) == 64
    assert any("6 of 72 voice frames were missing" in note for note in result["notes"])


def test_erasures_stay_silent_and_are_never_counted_as_voice(tmp_path):
    result = run_decoder(tmp_path)
    data = (tmp_path / "dmr" / "1.frames").read_bytes()
    erased = [data[i] == 1 for i in range(0, len(data), 10)]
    blocks = wav_blocks(tmp_path / "dmr" / "k01-voice.wav")
    assert len(blocks) == len(erased) == 72 and sum(erased) == 6
    assert [bool(np.abs(block).max() == 0) for block in blocks] == erased
    v = result["values"]
    assert v["voice_active_share"] == pytest.approx(1.0)  # 66 voiced blocks of the 66 that were received


@pytest.mark.parametrize(
    ("mode", "timeout", "reason"),
    [
        ("exit", 30, "exited with code 3"),
        ("hang", 0.5, "did not finish within 0.5 s"),
        ("wrong-rate", 30, "16000 Hz"),
        ("no-output", 30, "without writing the WAV"),
        ("garbage", 30, "not a WAV"),
    ],
)
def test_a_failing_decoder_is_a_reason_and_a_note_and_never_fails_the_analysis(tmp_path, mode, timeout, reason):
    result = run_decoder(tmp_path, mode, timeout)
    v = result["values"]
    assert result["status"] == "ok" and v["dmr_sync_found"] is True and v["eye_open"] is not None
    assert v["voice_decoded"] is False and reason in v["voice_reason"] and "voice_file" not in v
    assert v["voice_decoder"] == f"fake-dmr-{mode}" and len(v["voice_decoder_sha256"]) == 64
    if mode != "exit":  # a decoder that printed nothing: the note says the reason again; one that printed adds its line
        assert any(reason in note for note in result["notes"])
    assert not (tmp_path / "dmr" / "k01-voice.wav").exists()
    if mode == "exit":
        assert any("no good" in note for note in result["notes"])


def test_a_decoder_whose_audio_is_the_wrong_length_is_aligned_with_a_note(tmp_path):
    result = run_decoder(tmp_path, "short")
    v = result["values"]
    assert v["voice_decoded"] is True and v["voice_s"] == pytest.approx(72 * 0.02)
    assert any("padded with silence" in note for note in result["notes"])


def test_a_key_up_without_voice_frames_runs_no_decoder(tmp_path):
    marker = tmp_path / "ran"
    script = tmp_path / "prog"
    script.write_text(f"#!/bin/sh\ntouch {marker}\n")
    script.chmod(0o755)
    run = decoders.validate_dmr({"argv": [str(script), "{frames}", "{wav}"]})
    folder = analyse_to(tmp_path, slice_iq("m17-154528-short"), name="m17", dmr_decoder=run)
    found, _ = whole(folder, analyser="dmr")
    assert not marker.exists() and found == {}


def test_the_worker_hands_the_decoder_the_frames_file_and_keeps_the_wav_and_mp3(tmp_path):
    script = fake_decoder(tmp_path)
    folder = analyse_to(
        tmp_path,
        slice_iq("dmr-speech-short"),
        offset_hz=60_000,
        dmr_decoder=decoders.validate_dmr(setting(script, 30)),
    )
    found, _ = whole(folder, analyser="dmr")
    v = found["1"]["values"]
    assert v["voice_decoded"] is True and v["voice_codec"] == 2450 and v["voice_decoder"] == "fake-dmr-ok"
    assert v["voice_file"] == "dmr/k01-voice.wav" and (rev_dir(folder) / v["voice_file"]).is_file()
    assert v["voice_mp3_file"] is None or (rev_dir(folder) / v["voice_mp3_file"]).is_file()


def test_the_same_run_without_a_decoder_has_no_voice(tmp_path):
    folder = analyse_to(tmp_path, slice_iq("dmr-speech-short"), offset_hz=60_000)
    found, _ = whole(folder, analyser="dmr")
    assert "voice_decoded" not in found["1"]["values"]


def test_historical_dmr_summary_keeps_the_voice_status(tmp_path):
    from tests.test_runs_api import authorize, make_client

    root = tmp_path / "runs" / "default"
    with make_client(tmp_path) as client:
        authorize(client)
        for scene, decoded in (("dmr-voice", True), ("mixed-dmr", None)):
            folder = legacy_fsk4(root, scene)
            response = client.get(f"/api/runs/default/{folder.name}/revs/1/summary")
            assert response.status_code == 200
            assert response.json()["keyups"][0]["eye"]["voice_decoded"] is decoded


def test_the_frames_file_alone_drives_the_slots(tmp_path):
    frames = frames_file(tmp_path / "1.frames", "..xx..")
    values, notes = voice_hook.decode(
        "dmr", decoders.validate_dmr(setting(fake_decoder(tmp_path), 30)), frames, 1, tmp_path / "dmr", False
    )
    assert values["voice_decoded"] is True and values["voice_frames_missing"] == 2 and values["voice_frames"] == 4
    assert any("2 of 6 voice frames were missing" in note for note in notes)


def test_the_worker_command_line_carries_the_decoder_setting(tmp_path):
    from tests.fsk4_helpers import build_run
    from workbench.analysis import worker

    run = decoders.validate_dmr(setting(fake_decoder(tmp_path), 30))
    folder = build_run(tmp_path, slice_iq("dmr-speech-short"), offset_hz=60_000)
    assert worker.main([str(folder), "--rev", "1", "--dmr-decoder", json.dumps(run)]) == 0
    found, _ = whole(folder, analyser="dmr")
    assert found["1"]["values"]["voice_decoded"] is True
    other = build_run(tmp_path, slice_iq("dmr-speech-short"), name="other", offset_hz=60_000)
    assert worker.main([str(other), "--rev", "1", "--dmr-decoder", "not json"]) == 0  # ignored, never fatal
    assert "voice_decoded" not in whole(other, analyser="dmr")[0]["1"]["values"]
