"""Independent frame synchronization on the capture clock."""

import json

import numpy as np
import pytest

from tests.decoder_helpers import fake_decoder, setting
from workbench import decoders
from workbench.analysis import keyup_audio
from workbench.analysis.builtins import nxdn, p25
from workbench.analysis.stream import WINDOW_AUDIO, detect
from workbench.sdk import synthetic

FS = 240_000
MODES = pytest.mark.parametrize("mode", ["p25", "nxdn48", "nxdn96"])


def _call(mode, repeats, pad, *, seed=1, level=1, late=False, **call):
    if mode == "p25":
        frames = synthetic.p25_frames(repeats, header=not late, seed=seed, src=1000 + seed, **call)
        iq = synthetic.p25_voice(frames=frames, pad=pad, seed=seed)
        baud, voice_label, records = 4800, "LDU1", repeats * 18
    else:
        rate = int(mode[4:])
        frames = synthetic.nxdn_frames(repeats, mode=2, header=not late, seed=seed, src=1000 + seed, **call)
        if rate == 96:
            control = synthetic.nxdn_frames(0, mode=2, src=1000 + seed)[0]
            # Half-rate voice alternates with a signalling frame at the 4800 Bd rate.
            frames = [slot for frame in frames for slot in ((frame, control) if frame[0] == "V" else (frame,))]
        iq = synthetic.nxdn_voice(rate=rate, frames=frames, pad=pad, seed=seed)
        baud, voice_label, records = rate * 50, "V", repeats * 16
    first = next(i for i, (kind, _) in enumerate(frames) if kind == voice_label)
    onset = pad + (24 + sum(len(dibits) for _, dibits in frames[:first])) / baud
    edge = 2 * round(pad * FS)
    iq[edge:-edge] = np.rint(127.5 + (iq[edge:-edge].astype(float) - 127.5) * level).astype(np.uint8)
    return iq, onset, records, len(frames)


def _load(tmp_path, iq, *, whole_capture=False):
    path = tmp_path / "digital.u8"
    iq.tofile(path)
    det = detect(path, FS, 50_000.0, threshold_db=10.0, whole_capture=whole_capture, hang_s=1.0)
    assert len(det.keyups) == 1
    return keyup_audio.load(det, det.keyups[0], path)


@MODES
@pytest.mark.parametrize("pad", [0.2, 0.5])
def test_p25_and_nxdn_decode_late_entry_with_dead_air(tmp_path, mode, pad):
    iq, onset, records, frame_count = _call(mode, 2, pad, late=True)
    audio = _load(tmp_path, iq, whole_capture=True)
    analyser = p25 if mode == "p25" else nxdn
    result = analyser.run(audio, expect=True, n=1, frames_dir=tmp_path / "frames")
    described = json.loads((tmp_path / "frames" / "1.json").read_text())
    assert result["values"][f"{analyser.NAME}_frames"] == frame_count
    assert described["frames"] == records and described["erasures"] == 0
    assert described["t0"] == pytest.approx(onset, abs=0.001)


@MODES
@pytest.mark.parametrize("count", [2, 3])
def test_p25_and_nxdn_decode_each_joined_over(tmp_path, mode, count, monkeypatch):
    parts, expected = [], []
    length = 0
    for i in range(count):
        iq, onset, records, frames = _call(mode, i + 1, 0.2, seed=i + 1, level=[1.0, 0.6, 0.8][i])
        expected.append((length / FS + onset, records, frames))
        shift = synthetic.noise((17 + 19 * i) / FS, seed=i + 9)
        length += (len(iq) + len(shift)) // 2
        parts.extend([iq, shift])
    audio = _load(tmp_path, np.concatenate(parts))
    analyser = p25 if mode == "p25" else nxdn
    record = decoders.MODES[analyser.NAME]["record"]
    decoder = decoders.validate(analyser.NAME, setting(fake_decoder(tmp_path, record=record), 30))
    folder = tmp_path / analyser.NAME
    calls = []
    decode = decoders.run

    def track(*args):
        calls.append(args[1])
        return decode(*args)

    monkeypatch.setattr(decoders, "run", track)
    result = analyser.run(audio, n=1, frames_dir=folder, voice_dir=folder, decoder=decoder)
    keyup_t0 = audio.t0 + audio.a0 / audio.rate
    overs = result["voice_map"]["transmissions"]
    assert len(overs) == len(calls) == count
    assert calls[0] == folder / "1.frames"
    assert result["values"][f"{analyser.NAME}_frames"] == expected[0][2]
    assert result["values"][f"{analyser.NAME}_src"] == 1001
    assert result["values"]["voice_frames"] == expected[0][1]
    assert (folder / "k01-voice.wav").is_file()
    payload_offset = p25.VOICE_PAYLOAD_OFFSET_S if mode == "p25" else nxdn.VOICE_PAYLOAD_OFFSET_S[int(mode[4:])]
    for over, (onset, records, _) in zip(overs, expected, strict=True):
        per_over = folder / "transmissions" / "k01" / over["id"]
        description = json.loads((per_over / "1.json").read_text())
        assert (per_over / "1.frames").stat().st_size == records * record
        assert over["frames"] == records and over["frames_missing"] == 0 and over["reason"] is None
        assert over["voice_t0_s"] == pytest.approx(onset + payload_offset, abs=0.001)
        assert keyup_t0 + description["t0"] == pytest.approx(onset, abs=0.001)
        assert keyup_t0 + description["record_t0_s"][0] == pytest.approx(over["voice_t0_s"], abs=1e-6)
        assert {"decoded", "non_voice"} <= {run["state"] for run in over["runs"]}
        assert len(description["record_t0_s"]) == records


@MODES
def test_fallback_recovers_voice_without_detector_evidence(tmp_path, mode):
    iq, _, records, _ = _call(mode, 2, 0.2)
    audio = _load(tmp_path, iq)
    audio.hot_windows[:] = False
    analyser = p25 if mode == "p25" else nxdn
    result = analyser.run(audio)
    (over,) = result["voice_map"]["transmissions"]
    assert over["frames"] == records
    assert over["reason"] == f"No {analyser.NAME.upper()} voice decoder is configured."


def test_p25_secondary_failure_and_encryption_are_scoped_to_each_over(tmp_path, monkeypatch):
    iq = np.concatenate(
        [
            _call("p25", 1, 0.2, seed=1, algid=0x84)[0],
            _call("p25", 2, 0.2, seed=2)[0],
            _call("p25", 3, 0.2, seed=3)[0],
        ]
    )
    audio = _load(tmp_path, iq)
    folder = tmp_path / "p25"
    decoder = decoders.validate("p25", setting(fake_decoder(tmp_path, record=19), 30))
    original = decoders.run
    calls = []

    def fail_middle(settings, frames_file, mode):
        calls.append(frames_file)
        if frames_file.parent.name == "over-02":
            raise decoders.DecoderError("The P25 voice decoder exited with code 3.")
        return original(settings, frames_file, mode)

    monkeypatch.setattr(decoders, "run", fail_middle)
    result = p25.run(audio, n=1, frames_dir=folder, voice_dir=folder, decoder=decoder)
    first, middle, last = result["voice_map"]["transmissions"]
    assert [file.parent.name for file in calls] == ["over-02", "over-03"]
    assert "encrypted" in first["reason"]
    assert "exited with code 3" in middle["reason"]
    assert last["reason"] is None and any(run["state"] == "decoded" for run in last["runs"])
    assert result["values"]["p25_src"] == 1001 and result["values"]["voice_decoded"] is False
    assert (folder / "1.frames").is_file() and not (folder / "k01-voice.wav").exists()


def test_p25_primary_is_first_over_with_voice_and_unsynced_over_has_a_reason(tmp_path):
    header = synthetic.p25_frames(1)[0]
    signalling = synthetic.p25_voice(frames=[header] * 8, pad=0.2)
    unrelated = synthetic.fm_voice(0.8, pad=0.2)
    voice = _call("p25", 2, 0.2, seed=3)[0]
    audio = _load(tmp_path, np.concatenate([signalling, unrelated, voice]))
    result = p25.run(audio, expect=True, n=1, frames_dir=tmp_path)
    first, middle, last = result["voice_map"]["transmissions"]
    assert any(run["state"] == "non_voice" for run in first["runs"])
    assert middle["frames"] == 0 and "No P25 frame sync" in middle["reason"]
    assert {run["state"] for run in middle["runs"]} == {"unavailable"}
    assert result["values"]["p25_src"] == 1003
    assert result["values"]["p25_imbe_frames"] == last["frames"] == 36
    assert (tmp_path / "1.frames").read_bytes() == (
        tmp_path / "transmissions" / "k01" / last["id"] / "1.frames"
    ).read_bytes()


def test_p25_recovers_unclaimed_voice_after_a_confirmed_over(tmp_path):
    first = _call("p25", 1, 0.1, seed=1)[0]
    second = _call("p25", 3, 0.1, seed=2)[0]
    audio = _load(tmp_path, np.concatenate([first, second]))
    candidates = audio.transmission_candidates(len(audio.core_freq))
    assert len(candidates) == 2
    audio.hot_windows[candidates[1].start // WINDOW_AUDIO :] = False

    result = p25.run(audio)
    first, second = result["voice_map"]["transmissions"]
    assert (first["frames"], second["frames"]) == (18, 54)
    assert first["t1_s"] < second["t0_s"] < second["voice_t0_s"]
