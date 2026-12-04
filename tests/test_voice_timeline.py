"""The digital listen WAV uses the analysed span's sample clock."""

import json
import wave

import numpy as np
import pytest

from tests.decoder_helpers import fake_decoder, setting
from tests.test_digital_transmissions import _load
from workbench import decoders
from workbench.analysis.builtins import dmr
from workbench.sdk import synthetic


def _pcm(path):
    with wave.open(str(path), "rb") as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (8000, 1, 2)
        return np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")


def _run(tmp_path, monkeypatch, *, fail=None):
    calls = []

    def decode(settings, frames_file, mode):
        calls.append(frames_file)
        if len(calls) == fail:
            raise decoders.DecoderError("The DMR voice decoder exited with code 3.")
        slots = decoders.read_frames(frames_file, decoders.MODES[mode]["record"])
        # Put audible markers in erasures too. Only received slots belong in the listen WAV.
        pcm = np.repeat(1000 * len(calls) + np.arange(len(slots)), 160).astype("<i2")
        return decoders.Decoded(pcm, slots, b"", "")

    monkeypatch.setattr(decoders, "run", decode)
    parts = [synthetic.dmr_voice(3, seed=i + 1, src=1001 + i, drop=(8,) if i == 0 else ()) for i in range(3)]
    gap = synthetic.noise(0.017, sigma=1)
    audio = _load(tmp_path, np.concatenate([parts[0], gap, parts[1], gap, parts[2]]), whole_capture=True)
    audio.t0 = 12.25  # The span starts at a nonzero capture time.
    folder = tmp_path / "dmr"
    decoder = decoders.validate("dmr", setting(fake_decoder(tmp_path), 30))
    result = dmr.run(audio, n=1, frames_dir=folder, voice_dir=folder, decoder=decoder)
    assert len(calls) == 3
    return result, folder


def test_listen_wav_places_overs_on_the_capture_sample_clock(tmp_path, monkeypatch):
    result, folder = _run(tmp_path, monkeypatch)
    mapped = result["voice_map"]
    origin = mapped["analysed_t0_s"]
    assert mapped["voice_timeline_file"] == "dmr/k01-listen.wav"
    assert mapped["voice_timeline_t0_s"] == origin == 12.25
    pcm = _pcm(folder / "k01-listen.wav")
    assert len(pcm) == round((mapped["analysed_t1_s"] - origin) * 8000)
    assert mapped["voice_timeline_s"] == len(pcm) / 8000
    expected = np.zeros_like(pcm)
    for i, over in enumerate(mapped["transmissions"], 1):
        per_over = folder / "transmissions" / "k01" / over["id"]
        times = json.loads((per_over / "1.json").read_text())["record_t0_s"]
        statuses = (per_over / "1.frames").read_bytes()[::10]
        for j, (at, status) in enumerate(zip(times, statuses, strict=True)):
            start = round(at * 8000)
            if status == 0:
                assert not expected[start : start + 160].any()
                expected[start : start + 160] = i * 1000 + j
        assert over["voice_t0_s"] - origin == pytest.approx(times[statuses.index(0)])
    assert np.array_equal(pcm, expected)
    assert result["values"]["voice_file"] == "dmr/k01-voice.wav"
    assert len(_pcm(folder / "k01-voice.wav")) < len(pcm)


def test_one_failed_over_keeps_the_other_overs_playable(tmp_path, monkeypatch):
    result, folder = _run(tmp_path, monkeypatch, fail=2)
    mapped = result["voice_map"]
    first, middle, last = mapped["transmissions"]
    assert first["reason"] is None and last["reason"] is None
    assert middle["reason"] == "The DMR voice decoder exited with code 3."
    assert not any(run["state"] == "decoded" for run in middle["runs"])
    pcm = _pcm(folder / "k01-listen.wav")
    t0 = mapped["voice_timeline_t0_s"]
    assert pcm[round((first["voice_t0_s"] - t0) * 8000)] == 1000
    assert not pcm[round((middle["t0_s"] - t0) * 8000) : round((middle["t1_s"] - t0) * 8000)].any()
    assert pcm[round((last["voice_t0_s"] - t0) * 8000)] == 3000


@pytest.mark.parametrize(("setup", "width"), [("0805", 160), ("0807", 320)])
def test_m17_timeline_keeps_signatures_and_missing_slots_silent(tmp_path, monkeypatch, setup, width):
    from tests.test_m17_voice import _result, _setup, _stream
    from workbench.analysis import framed_voice
    from workbench.analysis.builtins import m17
    from workbench.dsp import codec2
    from workbench.dsp import m17 as dsp_m17

    frames = [
        {**_stream(number), "time_s": at}
        for number, at in [(0x7FFA, 0.12), (0x7FFB, 0.16), (0x7FFC, 0.20), (0, 0.36), (2, 0.44)]
    ]
    plan = dsp_m17.voice_plan(_result(frames, lich=[_setup(setup, kind="lich")]))
    monkeypatch.setattr(codec2, "available", lambda: (True, None))
    decoded = np.repeat(np.arange(1, len(plan.slots) + 1) * 1000, width).astype("<i2")
    monkeypatch.setattr(codec2, "decode", lambda slots, rate: decoded)
    timeline = framed_voice.ListenTimeline(0.47)
    values, _ = m17._voice(
        plan, 1, tmp_path, False, keyup_t0_s=5, max_analysed_s=10, analysed_s=0.47, timeline=timeline
    )
    assert values["voice_decoded"] is True
    mapped = framed_voice.new_map(5, 0.47)
    timeline.write(mapped, tmp_path, 1)
    pcm = _pcm(tmp_path / "k01-listen.wav")
    expected = np.zeros(3760, dtype="<i2")
    stride = 320 // width
    for record, start, stop in [(0, 960, 1280), (1, 2880, 3200), (3, 3520, 3760)]:
        begin = record * stride * width
        expected[start:stop] = decoded[begin : begin + stop - start]
    assert np.array_equal(pcm, expected)
