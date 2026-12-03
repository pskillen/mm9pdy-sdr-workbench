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
    result = _load(analysed, "spectra/k01.json")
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
    rf, af = _load(analysed, "spectra/k01.json")["series"]

    def peak_hz(series):
        mean = np.asarray(series["rows"], float).mean(axis=0)
        return series["f0"] + int(np.argmax(mean)) * (series["f1"] - series["f0"]) / (len(mean) - 1)

    assert abs(peak_hz(rf)) < 3_000.0  # the carrier (300 Hz off the channel) with its FM sidebands
    assert peak_hz(af) == pytest.approx(1_000.0, abs=60.0)  # the 1 kHz modulation tone


def test_a_long_key_up_keeps_at_most_400_rows(make_run):
    folder = make_run(synthetic.tone_burst(30.0, 4.0, 100.0, 2000.0, 300.0, amp=50, seed=5))
    analyse_run(folder, 1)
    rf, af = _load(folder, "spectra/k01.json")["series"]
    assert len(rf["rows"]) <= 400 and len(af["rows"]) <= 400
    assert rf["dt"] > 0.02  # the hop widened to fit the row limit
    assert rf["dt"] * len(rf["rows"]) == pytest.approx(30.4, rel=0.05)


def test_the_validator_accepts_spectrograms_and_refuses_broken_ones(analysed):
    good = _load(analysed, "spectra/k01.json")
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
    assert _load(folder, "spectra/k01.json")["status"] == "ok"
    assert _load(folder, "summary.json")["errors"] == 2


@pytest.mark.slow
def test_spectrograms_live_in_per_keyup_files_so_memory_and_the_shared_file_stay_flat(make_run, capsys):
    import tracemalloc

    pieces = [synthetic.tone_burst(0.15, 0.1, 100.0, 2000.0, 700.0, amp=50, seed=20 + i) for i in range(120)]
    folder = make_run(np.concatenate(pieces))
    tracemalloc.start()
    try:
        analyse_run(folder, 1)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    capsys.readouterr()
    root = folder / "analysis" / "rev-1"
    shared = json.loads((root / "spectra.json").read_text(encoding="utf-8"))["keyups"]
    assert len(shared) >= 100
    assert all(r["series"] == [] and r["series_file"].startswith("spectra/k") for r in shared.values())
    assert (root / "spectra.json").stat().st_size < 1_000 * len(shared)
    whole = json.loads((root / "spectra" / "k01.json").read_text(encoding="utf-8"))
    assert [s["name"] for s in whole["series"]] == ["rf", "af"]
    assert len(list((root / "spectra").iterdir())) == len(shared)
    assert peak < 200_000_000, peak


def test_the_keyup_route_puts_the_series_back(tmp_path):
    from tests.test_results_api import _poll
    from tests.test_runs_api import authorize, make_client, wait_for_run

    with make_client(tmp_path) as client:
        authorize(client)
        ref = client.post("/api/runs", json={}).json()
        wait_for_run(client, lambda run: run["rec"] and run["rec"]["samples"] >= 4 * 240_000)
        client.post("/api/runs/current/stop")
        _poll(client, lambda run: run.get("analysis", {}).get("current_rev") == 1)
        base = f"/api/runs/{ref['project']}/{ref['id']}/revs/1"
        found = client.get(f"{base}/keyups/1").json()["results"]["spectra"]
        assert [s["name"] for s in found["series"]] == ["rf", "af"]
        assert "series_file" not in found


def test_the_caps_on_a_long_keyup_say_so_at_1_mega_sample_per_second(make_run, monkeypatch, capsys):
    import tracemalloc

    from workbench.analysis import keyup_audio
    from workbench.analysis.builtins import fsk2

    # The real caps are 120 s and 20 s; shrink them so the test stays quick. The logic is the same.
    monkeypatch.setattr(keyup_audio, "MAX_KEYUP_S", 3.0)
    monkeypatch.setattr(fsk2, "MAX_ANALYSED_S", 1.0)
    fs = 1_024_000
    burst = synthetic.tone_burst(6.0, 2.0, 100.0, 2000.0, 300.0, amp=50, fs=fs, seed=5)
    folder = make_run(burst, sample_rate=fs, name="fast")
    tracemalloc.start()
    try:
        analyse_run(folder, 1)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    capsys.readouterr()
    assert peak < 400_000_000, peak
    root = folder / "analysis" / "rev-1"
    notes = {
        n: json.loads((root / f"{n}.json").read_text())["keyups"]["1"]["notes"] for n in ("spectra", "audio", "fsk2")
    }
    assert any("first 3 s" in note for note in notes["spectra"])
    assert any("first 3 s" in note for note in notes["audio"])
    assert any("first 1 s" in note for note in notes["fsk2"])
    with wave.open(str(root / "clips" / "k01.wav")) as clip:
        assert clip.getnframes() / 48_000 == pytest.approx(3.4, abs=0.1)
