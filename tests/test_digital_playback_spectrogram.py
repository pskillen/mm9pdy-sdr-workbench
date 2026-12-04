"""A revision's digital playback plot follows the WAV selected by the Inspector."""

import wave

import numpy as np
import pytest

from tests.decoder_helpers import fake_decoder, setting
from tests.fsk4_helpers import build_run, load, rev_dir
from workbench import decoders
from workbench.analysis.builtins.spectra import playback_audio
from workbench.analysis.worker import analyse_run
from workbench.sdk import synthetic


@pytest.mark.parametrize(("mode", "voice"), [("dmr", synthetic.dmr_voice), ("p25", synthetic.p25_voice)])
@pytest.mark.parametrize("joined", [False, True], ids=["single", "joined"])
def test_worker_saves_the_spectrogram_of_the_selected_digital_wav(tmp_path, mode, voice, joined):
    first = voice(2, pad=0.15, seed=2, src=1002)
    iq = first
    if joined:
        second = voice(3, pad=0.15, seed=4, src=1004)
        iq = np.concatenate([first, synthetic.noise(0.017, sigma=1), second])
    manifest = {"analysers": {"detector": {"options": {"hang_s": 0.6}}}}
    folder = build_run(tmp_path, iq, manifest=manifest)
    decoder = fake_decoder(tmp_path, record=decoders.MODES[mode]["record"])
    analyse_run(folder, 1, only=mode, voice_decoders={mode: setting(decoder, 30)}, export=False)

    (keyup,) = load(folder, "summary.json")["keyups"]
    (light,) = load(folder, f"{mode}.json")["keyups"].values()
    result = load(folder, light["series_file"])
    values, voice_map = result["values"], result["voice_map"]
    overs = voice_map["transmissions"]
    assert len(overs) == (2 if joined else 1)
    assert all(any(run["state"] == "decoded" for run in over["runs"]) for over in overs)
    assert voice_map["voice_timeline_t0_s"] == keyup["t0"]
    assert 0 < voice_map["voice_timeline_t0_s"] < values["voice_t0_s"]
    assert voice_map["voice_timeline_file"] == f"{mode}/k01-listen.wav"
    assert values["voice_file"] == f"{mode}/k01-voice.wav"

    # Both files exist even for a single over. Only the joined Inspector plays the listen WAV.
    if joined:
        filename, origin = voice_map["voice_timeline_file"], voice_map["voice_timeline_t0_s"]
    else:
        filename, origin = values["voice_file"], values["voice_t0_s"]
    with wave.open(str(rev_dir(folder) / filename), "rb") as wav:
        rate = wav.getframerate()
        pcm = np.frombuffer(wav.readframes(wav.getnframes()), "<i2")
    (plot,) = [series for series in result["series"] if series["name"] == "playback audio"]
    assert [plot] == playback_audio(pcm, rate, origin)
