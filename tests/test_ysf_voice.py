"""Fusion voice coding, the owner's codec hooks and capture-timed listening."""

import wave

import numpy as np
import pytest

from tests import reference_modulation, reference_ysf
from tests.decoder_helpers import fake_decoder, setting
from tests.fsk4_helpers import analyse_to, load, rev_dir
from tests.test_ysf import heard
from workbench import cli, decoders
from workbench.analysis import keyup_audio, worker
from workbench.analysis.builtins import ysf
from workbench.analysis.stream import detect
from workbench.dsp import ysf as wire


def configured(folder, behaviour="ok"):
    return {
        mode: decoders.validate(
            mode, setting(fake_decoder(folder, behaviour, name=mode + "-decoder", record=width), 30)
        )
        for mode, width in (("dmr", 10), ("p25", 19))
    }


def test_wire_vectors():
    # YSF2DMR silence vectors in OpenDMR ysf/facts.md §4.3.
    air = bytes.fromhex("7BB28E4336E4A2397849336833")
    ambe = bytes.fromhex("B9E881526173002A6B")
    vf = {"fi": 1, "dt": 2, "complete": True, "fn": 0, "ft": 1}
    for error in (0, 0x80):
        slot = bytes(5) + bytes([air[0] ^ error]) + air[1:]
        assert wire.voice_blocks(dict(vf, air_hex=(bytes(30) + 5 * slot).hex())) == [ambe] * 5
    payload = bytes(range(90))
    vf.update(air_hex=(bytes(30) + payload).hex())
    assert wire.voice_blocks(dict(vf, dt=0)) == [payload[i + 9 : i + 18] for i in range(0, 90, 18)]
    assert wire.voice_blocks(dict(vf, dt=3)) == [None] * 3 + [payload[54:72], payload[72:]]
    assert wire.voice_blocks(dict(vf, dt=3, fn=1)) == [payload[i : i + 18] for i in range(0, 90, 18)]
    for change in ({"complete": False}, {"fi": 0}, {"fi": 2}, {"fi": 3}, {"dt": 1}):
        assert not wire.voice_blocks(dict(vf, **change))


@pytest.mark.parametrize(("dt", "mode", "rate"), [(0, "dmr", 2450), (2, "dmr", 2450), (3, "p25", 7200)])
def test_decode_and_save(tmp_path, dt, mode, rate):
    folder = tmp_path / "ysf"
    audio = heard(tmp_path, reference_ysf.capture(dt))
    result = ysf.run(audio, n=1, frames_dir=folder, voice_dir=folder, voice_decoders=configured(tmp_path))
    values = result["values"]
    assert values["voice_decoded"] and values["voice_codec"] == rate
    assert values["voice_decoder"] == mode + "-decoder"
    assert values["voice_t0_s"] == pytest.approx(0.36, abs=0.001)
    assert values["voice_file"] == "ysf/k01-voice.wav"
    assert values["voice_frames"] == values["ysf_voice_frames"] == 30
    assert set(values) <= ysf.VALUES.keys()
    with wave.open(str(folder / "k01-voice.wav")) as wav:
        assert wav.getframerate() == 8000 and wav.getnframes() == 30 * 160
    assert (folder / "1.frames").stat().st_size == 30 * decoders.MODES[mode]["record"]
    assert result["voice_map"]["voice_timeline_file"] == "ysf/k01-listen.wav"


def test_erasures_and_immutable_revision(tmp_path):
    frames = [reference_ysf.frame(fn=k, bad_fich=k == 2) for k in range(6)]
    iq = reference_modulation.signal("ysf", frames, "rrc")
    folder = analyse_to(tmp_path, iq, voice_decoders=configured(tmp_path))
    values = load(folder, "ysf/k01.json")["values"]
    assert values["voice_frames_missing"] == 5
    assert values["voice_frames"] == 25
    assert load(folder, "ysf/1.json")["format"] == "dmr-ambe72-v1"
    assert cli._frames_of(folder, None) == cli._frames_of(folder, "dmr") == rev_dir(folder) / "ysf/1.frames"
    with pytest.raises(cli.ServerError, match="no P25"):
        cli._frames_of(folder, "p25")
    wavfile = rev_dir(folder) / values["voice_file"]
    with wave.open(str(wavfile)) as wav:
        samples = np.frombuffer(wav.readframes(wav.getnframes()), "<i2").reshape(30, 160)
    assert not samples[10:15].any() and samples[9].any() and samples[15].any()
    worker.analyse_keyup(folder, 2, base_rev=1, number=1, analyser="ysf")
    assert wavfile.is_file() and not (rev_dir(folder, 2) / values["voice_file"]).exists()
    assert (rev_dir(folder, 2) / "ysf/1.frames").is_file()


def test_no_voice_and_decoder_failure(tmp_path):
    folder = tmp_path / "ysf"
    options = {"n": 1, "frames_dir": folder, "voice_dir": folder, "voice_decoders": configured(tmp_path, "exit")}
    data = ysf.run(heard(tmp_path, reference_ysf.capture(1)), **options)
    assert "voice_decoded" not in data["values"] and not folder.exists()
    failed = ysf.run(heard(tmp_path, reference_ysf.capture()), **options)["values"]
    assert failed["sync"] and not failed["voice_decoded"] and "exited" in failed["voice_reason"]


def test_joined_calls_choose_their_own_decoders(tmp_path):
    path = tmp_path / "iq.u8"
    np.concatenate([reference_ysf.capture(2), reference_ysf.capture(3)]).tofile(path)
    det = detect(path, 240000, 50000, whole_capture=True)
    audio = keyup_audio.load(det, det.keyups[0], path)
    folder = tmp_path / "ysf"
    result = ysf.run(audio, n=1, frames_dir=folder, voice_dir=folder, voice_decoders=configured(tmp_path))
    a, b = result["voice_map"]["transmissions"]
    assert all(t["frames"] == 30 and not t["reason"] for t in (a, b))
    assert (folder / "transmissions/k01/over-02/1.frames").stat().st_size == 30 * 19
    with wave.open(str(folder / "k01-listen.wav")) as wav:
        pcm = np.frombuffer(wav.readframes(wav.getnframes()), "<i2")
    assert pcm[3200:4000].any() and not pcm[8400:12400].any() and pcm[14000:15000].any()


def test_no_rf_gap_at_codec_switch(tmp_path):
    frames = [reference_ysf.frame(dt=dt, fn=i) for i, dt in enumerate((2, 2, 3, 3, 2, 2))]
    audio = heard(tmp_path, reference_modulation.signal("ysf", frames, "rrc"))
    folder = tmp_path / "ysf"
    result = ysf.run(audio, n=1, frames_dir=folder, voice_dir=folder, voice_decoders=configured(tmp_path))
    assert result["values"]["ysf_frames"] == 6
    parts = result["voice_map"]["transmissions"]
    assert [part["frames"] for part in parts] == [10, 10, 10]
    assert all(part["frames_missing"] == 0 and not part["reason"] for part in parts)
    assert (folder / "transmissions/k01/over-02/1.frames").stat().st_size == 10 * 19
    assert (folder / "transmissions/k01/over-03/1.frames").stat().st_size == 10 * 10
