"""Synthetic and capture checks for the standalone DTMF detector."""

import gzip
import io
import wave
from pathlib import Path

import numpy as np
import pytest

from workbench.dsp.dtmf import HIGH, KEYS, LOW, detect


def tone(key="6", duration=0.12, rate=8000, offsets=(0, 0), twist=0, phase=0):
    row = next(i for i, keys in enumerate(KEYS) if key in keys)
    col = KEYS[row].index(key)
    t = np.arange(round(rate * duration)) / rate
    return 1000 * (
        np.sin(2 * np.pi * LOW[row] * (1 + offsets[0]) * t + phase)
        + 10 ** (twist / 20) * np.sin(2 * np.pi * HIGH[col] * (1 + offsets[1]) * t)
    )


def padded(x, rate=8000):
    return np.pad(x, (rate // 10, rate // 10))


@pytest.mark.parametrize("key", list("123A456B789C*0#D"))
def test_all_keys(key):
    assert "".join(d.digit for d in detect(padded(tone(key)), 8000)) == key


@pytest.mark.parametrize("rate", [8000, 11025, 48000])
@pytest.mark.parametrize("phase", [0, 1.2, 2.5])
def test_timing_levels_dc_and_phase(rate, phase):
    x = padded(tone(duration=0.04, rate=rate, phase=phase), rate) + 300
    found = detect(x, rate, t0=2)
    assert len(found) == 1 and found[0].digit == "6"
    assert found[0].start_s == pytest.approx(2.1, abs=0.008)
    assert found[0].end_s == pytest.approx(2.14, abs=0.008)
    assert found[0].low_hz == pytest.approx(1000 / np.sqrt(2), rel=0.15)
    assert found[0].high_hz == pytest.approx(1000 / np.sqrt(2), rel=0.15)
    assert not detect(padded(tone(duration=0.02, rate=rate, phase=phase), rate), rate)


@pytest.mark.parametrize("offset", [-0.035, -0.015, 0.015, 0.035])
@pytest.mark.parametrize("which", [0, 1, 2])
def test_frequency_offsets(offset, which):
    offsets = (offset if which != 1 else 0, offset if which != 0 else 0)
    result = detect(padded(tone(offsets=offsets)), 8000)
    assert bool(result) == (abs(offset) == 0.015)


@pytest.mark.parametrize("twist", [-8, 4])
def test_twist_boundaries(twist):
    assert detect(padded(tone(twist=twist)), 8000)[0].twist_db == pytest.approx(twist, abs=0.5)


def test_gaps_interruptions_edges_and_clipping():
    a = tone(duration=0.08)
    sequence = np.r_[a, np.zeros(320), a, np.zeros(320), tone("1", duration=0.08)]
    assert "".join(d.digit for d in detect(padded(sequence), 8000)) == "661"
    interrupted = a.copy()
    interrupted[280:360] = 0
    assert len(detect(padded(interrupted), 8000)) == 1
    assert detect(a, 8000)[0].edge_truncated
    assert detect(padded(np.clip(a, -1300, 1300)), 8000)[0].digit == "6"


def test_noise_sweep():
    # Predeclared limits: no errors at 10 and 20 dB; at lower SNR
    # report independently, without claiming a minimum detection rate.
    counts = {}
    signal = padded(tone())
    power = np.mean(tone() ** 2)
    for snr in (20, 10, 0, -5):
        substitutions = insertions = misses = noise_insertions = 0
        for seed in range(40):
            rng = np.random.default_rng(seed)
            sigma = np.sqrt(power / 10 ** (snr / 10))
            noise = rng.normal(0, sigma, len(signal))
            digits = "".join(d.digit for d in detect(signal + noise, 8000))
            substitutions += int(bool(digits) and digits[0] != "6")
            misses += int(not digits)
            insertions += max(0, len(digits) - 1)
            noise_insertions += len(detect(noise, 8000))
        counts[snr] = substitutions, insertions, misses, noise_insertions
    print("noise sweep (substitutions, insertions, misses, noise-only insertions):", counts)
    assert counts[20] == counts[10] == (0, 0, 0, 0)
    assert all(c[0] == c[1] == c[3] == 0 for c in counts.values())


def test_real_capture():
    path = Path(__file__).parent / "fixtures/audio/dtmf-k01.wav.gz"
    with wave.open(io.BytesIO(gzip.decompress(path.read_bytes())), "rb") as wav:
        assert wav.getnchannels() == 1 and wav.getsampwidth() == 2
        x = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2") * (5000 / 30000)
        assert "".join(d.digit for d in detect(x, wav.getframerate())) == "D661D"


def test_short_tones_and_offsets_across_keys():
    for key in "".join(KEYS):
        for phase in (0, 1, 2):
            for shift in (0, 7, 17):
                for duration in (0.02, 0.04):
                    for offset in (-0.035, -0.015, 0.015, 0.035):
                        x = np.pad(tone(key, duration, offsets=(offset, offset), phase=phase), (800 + shift, 800))
                        found = detect(x, 8000)
                        assert bool(found) == (duration == 0.04 and abs(offset) == 0.015), (
                            key,
                            phase,
                            shift,
                            duration,
                            offset,
                        )


def test_reject_single_competing_and_nontone_signals():
    rate = 8000
    t = np.arange(rate) / rate
    single = 1000 * np.sin(2 * np.pi * 770 * t)
    competing = tone(duration=1) + 1000 * np.sin(2 * np.pi * 852 * t)
    harmonic = single + 500 * np.sin(2 * np.pi * 1540 * t)
    music = sum(600 * np.sin(2 * np.pi * f * t) for f in (440, 554.37, 659.25))
    for signal in (np.zeros(rate), single, competing, harmonic, music):
        assert not detect(signal, rate)


def test_interruption_and_forty_ms_gap_all_keys():
    for key in "".join(KEYS):
        for phase in (0, 1, 2):
            for shift in (0, 7, 17):
                a = tone(key, duration=0.12, phase=phase)
                a[400:480] = 0
                assert len(detect(np.pad(a, (800 + shift, 800)), 8000)) == 1, (key, phase, shift)
                seq = np.r_[tone(key), np.zeros(320), tone(key)]
                assert len(detect(np.pad(seq, (800 + shift, 800)), 8000)) == 2, (key, phase, shift)
