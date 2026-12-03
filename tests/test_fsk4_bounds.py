"""Time and memory bounds for the fsk4 analyser (the numbers are also in docs/features/analysis/fsk4.md)."""

import json
import time
import tracemalloc

import numpy as np
import pytest

from tests.fsk4_helpers import FS, build_run, load, whole
from workbench.analysis import keyup_audio, stream
from workbench.analysis.builtins import fsk4, m17
from workbench.analysis.worker import analyse_run
from workbench.sdk import synthetic


def _key_audio(tmp_path, iq, sample_rate=FS):
    folder = build_run(tmp_path, iq, sample_rate=sample_rate)
    det = stream.detect(folder / "iq.u8", sample_rate, 50_000.0)
    assert len(det.keyups) == 1
    return keyup_audio.load(det, det.keyups[0], folder / "iq.u8"), det.keyups[0]


def test_a_skipped_keyup_costs_under_50_ms(tmp_path):
    audio, keyup = _key_audio(tmp_path, synthetic.tone_burst(4.0, 3.0, 100.0, 2000.0, 1000.0, amp=45, seed=1))
    assert keyup.length_s > 3.5
    _ = audio.core_freq
    took = min(_timed(lambda: fsk4.run(audio)) for _ in range(3))
    assert isinstance(fsk4.run(audio), fsk4.Skipped)
    assert took < 0.05, took


def _timed(call):
    start = time.perf_counter()
    call()
    return time.perf_counter() - start


@pytest.mark.slow
def test_an_analysed_keyup_costs_under_1_5_s_per_second_of_keyup(tmp_path, capsys):
    audio, _keyup = _key_audio(tmp_path, synthetic.fsk4_burst(10.0, 8.0, seed=9))
    _ = audio.freq
    took = _timed(lambda: fsk4.run(audio))
    seconds = len(audio.core_freq) / audio.rate
    assert 9.5 < seconds <= 10.1
    print(f"fsk4 10 s burst: {took:.2f} s ({took / seconds:.2f} s per second)")
    assert took < 1.5 * seconds, took


def test_the_cap_limits_what_the_gate_the_eyes_the_decode_and_the_response_read(tmp_path, monkeypatch):
    monkeypatch.setattr(fsk4, "MAX_ANALYSED_S", 1.0)
    audio, _ = _key_audio(tmp_path, synthetic.fsk4_burst(3.0, 2.5, seed=9))
    assert isinstance(m17.run(audio), fsk4.Skipped)
    result = m17.run(audio, expect=True)
    v = result["values"]
    assert v["analysed_s"] == pytest.approx(1.0, abs=0.01)
    assert v["m17_frames_expected"] == 25
    assert v["symbols"] < 4800 * 1.0
    assert v["h_gain_hz_per_outer_1k"] == pytest.approx(2400, rel=0.05)
    assert "Only the first 1 s of the key-up was analysed." in result["notes"]
    assert max(result["series"][0]["x"]) <= 4000


@pytest.mark.slow
def test_a_10_s_burst_stays_under_300_mb(tmp_path, capsys):
    iq = synthetic.fsk4_burst(10.0, 8.0, seed=9)
    folder = build_run(tmp_path, iq)
    tracemalloc.start()
    try:
        analyse_run(folder, 1, export=False)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    capsys.readouterr()
    print(f"fsk4 10 s burst at 240 kS/s: tracemalloc peak {peak / 1e6:.0f} MB")
    assert peak < 300_000_000, peak
    assert load(folder, "fsk4.json")["keyups"]["1"]["status"] == "ok"


@pytest.mark.slow
def test_a_long_burst_at_1_mega_sample_per_second_stays_under_400_mb_with_the_cap_at_2_s(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fsk4, "MAX_ANALYSED_S", 2.0)
    fs = 1_024_000
    iq = synthetic.fsk4_burst(12.0, 7.0, fs=fs, seed=9)
    folder = build_run(tmp_path, iq, sample_rate=fs)
    del iq
    tracemalloc.start()
    try:
        analyse_run(folder, 1, export=False)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    capsys.readouterr()
    print(f"fsk4 12 s burst at 1.024 MS/s: tracemalloc peak {peak / 1e6:.0f} MB")
    assert peak < 400_000_000, peak
    results, _ = whole(folder)
    assert any("first 2 s" in note for note in results["1"]["notes"])


@pytest.mark.slow
def test_120_short_keyups_keep_the_peak_flat_because_results_go_to_their_own_files(tmp_path, capsys):
    pieces = [synthetic.fsk4_burst(0.3, 0.2, seed=30 + i) for i in range(120)]
    folder = build_run(tmp_path, np.concatenate(pieces))
    del pieces
    tracemalloc.start()
    try:
        analyse_run(folder, 1, export=False)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    capsys.readouterr()
    print(f"fsk4 120 short key-ups: tracemalloc peak {peak / 1e6:.0f} MB")
    body = load(folder, "fsk4.json")
    shared = body["keyups"]
    assert len(shared) >= 110 and len(shared) + len(body["skipped"]) == len(load(folder, "summary.json")["keyups"])
    assert all(r["series"] == [] and r["series_file"].startswith("fsk4/k") for r in shared.values())
    assert max(len(json.dumps(r)) for r in shared.values()) < 2_048
    assert len(list((folder / "analysis" / "rev-1" / "fsk4").iterdir())) == len(shared)
    assert max(p.stat().st_size for p in (folder / "analysis" / "rev-1" / "fsk4").iterdir()) < 300_000
    assert peak < 250_000_000, peak
