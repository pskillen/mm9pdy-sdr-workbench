import copy
import hashlib
import json
import wave

import numpy as np
import pytest

from workbench.analysis import result as result_module
from workbench.analysis.worker import analyse_run
from workbench.sdk import synthetic

FS = 240_000


def _scene():
    return np.concatenate(
        [
            synthetic.tone_burst(1.0, 0.5, 300.0, 2000.0, 1000.0, amp=50, seed=3),
            synthetic.noise(1.0, sigma=1.0, seed=8),
            synthetic.tone_burst(0.6, 0.3, -200.0, 1500.0, 700.0, amp=50, seed=4),
        ]
    )


def _load(folder, name, rev=1):
    return json.loads((folder / "analysis" / f"rev-{rev}" / name).read_text(encoding="utf-8"))


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def analysed(make_run):
    folder = make_run(_scene())
    analyse_run(folder, 1)
    return folder


def test_spectrogram_shapes_and_frequency_ranges(analysed):
    result = _load(analysed, "spectra.json")["keyups"]["1"]
    assert result["status"] == "ok"
    rf, af = result["series"]
    assert (rf["name"], rf["kind"]) == ("rf", "spectrogram")
    assert (af["name"], af["kind"]) == ("af", "spectrogram")
    # RF: the complex baseband, |f| <= 12.5 kHz, 1024-point FFTs every 20 ms over the key-up and 200 ms either side.
    # `core.pack` merges 3 bins per column and drops the remainder, so the top edge ends near +9.9 kHz.
    assert -12_500 <= rf["f0"] < -12_000
    assert 9_000 < rf["f1"] <= 12_500
    # AF: the centred deviation, 0..4 kHz, 2048-point FFTs.
    assert 0 <= af["f0"] < 50
    assert 3_000 < af["f1"] <= 4_000
    for series in (rf, af):
        assert series["dt"] == pytest.approx(0.02, abs=1e-4)
        assert len(series["rows"]) <= 400
        assert max(len(row) for row in series["rows"]) <= 160
        assert series["db"][0] < series["db"][1]
        assert 0 <= min(map(min, series["rows"])) and max(map(max, series["rows"])) <= 255
    assert len(rf["rows"]) == pytest.approx(1.4 / 0.02, abs=4)
    summary_row = next(k for k in _load(analysed, "summary.json")["keyups"] if k["n"] == 1)
    assert summary_row["t0"] - 0.21 <= rf["t0"] <= summary_row["t0"] + 0.1
    result_module.validate(result)


def test_spectrogram_peaks_sit_where_the_signal_is(analysed):
    rf, af = _load(analysed, "spectra.json")["keyups"]["1"]["series"]

    def peak_hz(series):
        mean = np.asarray(series["rows"], float).mean(axis=0)
        return series["f0"] + int(np.argmax(mean)) * (series["f1"] - series["f0"]) / (len(mean) - 1)

    assert abs(peak_hz(rf)) < 3_000.0  # the carrier (300 Hz off the channel) with its FM sidebands
    assert peak_hz(af) == pytest.approx(1_000.0, abs=60.0)  # the 1 kHz modulation tone


def test_a_long_key_up_keeps_at_most_400_rows(make_run):
    folder = make_run(synthetic.tone_burst(30.0, 4.0, 100.0, 2000.0, 300.0, amp=50, seed=5))
    analyse_run(folder, 1)
    rf, af = _load(folder, "spectra.json")["keyups"]["1"]["series"]
    assert len(rf["rows"]) <= 400 and len(af["rows"]) <= 400
    assert rf["dt"] > 0.02  # the hop widened to fit the row limit
    assert rf["dt"] * len(rf["rows"]) == pytest.approx(30.4, rel=0.05)


def test_the_validator_accepts_spectrograms_and_refuses_broken_ones(analysed):
    good = _load(analysed, "spectra.json")["keyups"]["1"]
    result_module.validate(good)
    for change in (
        lambda s: s.update(kind="spectrogram", f1=s["f0"]),
        lambda s: s.update(rows=[]),
        lambda s: s.update(rows=[[1, 2], [3]]),
        lambda s: s.update(rows=[[1, 256]]),
        lambda s: s.update(db=[1]),
        lambda s: s.pop("dt"),
    ):
        broken = copy.deepcopy(good)
        change(broken["series"][0])
        with pytest.raises(ValueError, match="Invalid analyser result"):
            result_module.validate(broken)


def test_wav_header_rate_and_duration(analysed):
    clips = analysed / "analysis" / "rev-1" / "clips"
    assert sorted(p.name for p in clips.iterdir()) == ["k01.wav", "k02.wav"]
    audio = _load(analysed, "audio.json")["keyups"]
    for n, length_s in (("1", 1.0), ("2", 0.6)):
        values = audio[n]["values"]
        assert values["clip"] == f"k{int(n):02d}.wav"
        with wave.open(str(clips / values["clip"])) as clip:
            assert clip.getnchannels() == 1
            assert clip.getsampwidth() == 2
            assert clip.getframerate() == 48_000
            # the key-up plus 200 ms of context either side
            assert clip.getnframes() / 48_000 == pytest.approx(length_s + 0.4, abs=0.03)
            assert values["duration_s"] == pytest.approx(clip.getnframes() / 48_000, abs=0.001)
            pcm = np.frombuffer(clip.readframes(clip.getnframes()), "<i2")
        assert audio[n]["status"] == "ok"
        assert audio[n]["values"]["rate"] == 48_000
        # 2 kHz deviation maps to 2000 / 5000 * 30000 = 12000 (the second tone deviates 1.5 kHz). The 200 ms
        # of context either side is noise, and an FM discriminator on noise clips, so measure inside the key-up.
        expected = 12_000 if n == "1" else 9_000
        assert np.percentile(np.abs(pcm[9_600:-9_600]), 99) == pytest.approx(expected, rel=0.2)
        assert np.abs(pcm).max() <= 32_767


def test_a_clip_carries_the_modulation_tone(analysed):
    with wave.open(str(analysed / "analysis" / "rev-1" / "clips" / "k01.wav")) as clip:
        pcm = np.frombuffer(clip.readframes(clip.getnframes()), "<i2").astype(float)
    inside = pcm[9_600:-9_600]
    spectrum = np.abs(np.fft.rfft(inside * np.hanning(len(inside))))
    assert np.fft.rfftfreq(len(inside), 1 / 48_000)[int(np.argmax(spectrum))] == pytest.approx(1_000, abs=5)


def test_a_reanalysis_writes_clips_into_the_new_revision_and_leaves_the_old_one_alone(analysed):
    old_clip = analysed / "analysis" / "rev-1" / "clips" / "k01.wav"
    before = _sha(old_clip)
    analyse_run(analysed, 2)
    new_clip = analysed / "analysis" / "rev-2" / "clips" / "k01.wav"
    assert new_clip.is_file() and new_clip != old_clip
    assert _sha(old_clip) == before
    assert _sha(new_clip) == before  # the same capture and settings give the same samples
    assert (analysed / "analysis" / "rev-2" / "clips" / "k02.wav").is_file()


def test_only_fsk2_carries_the_clips_over(analysed):
    analyse_run(analysed, 2, only="fsk2")
    clips = analysed / "analysis" / "rev-2" / "clips"
    assert sorted(p.name for p in clips.iterdir()) == ["k01.wav", "k02.wav"]
    assert _sha(clips / "k01.wav") == _sha(analysed / "analysis" / "rev-1" / "clips" / "k01.wav")
    assert _load(analysed, "audio.json", 2) == _load(analysed, "audio.json", 1)
    assert _load(analysed, "spectra.json", 2) == _load(analysed, "spectra.json", 1)


def test_a_failing_audio_analyser_is_an_error_result(make_run, monkeypatch):
    from workbench.analysis.builtins import audio

    def broken(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(audio, "run", broken)
    folder = make_run(_scene())
    analyse_run(folder, 1)
    found = _load(folder, "audio.json")["keyups"]
    assert all(r["status"] == "error" and "disk full" in r["error"] for r in found.values())
    assert _load(folder, "spectra.json")["keyups"]["1"]["status"] == "ok"
    assert _load(folder, "summary.json")["errors"] == 2
