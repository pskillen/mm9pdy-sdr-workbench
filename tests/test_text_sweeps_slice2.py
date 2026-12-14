"""Noise and bounded-duration checks for TEXT scans."""

import resource
import time

import numpy as np
import pytest
from test_text_dsp import signal

from workbench.analysis.builtins import text5rm, textk5
from workbench.analysis.keyup_audio import KeyAudio
from workbench.dsp import text
from workbench.dsp.text_codec import seal_5rm, seal_k5


@pytest.mark.slow
@pytest.mark.parametrize("kind,noise", [("5rm", 1800), ("5rm", 3000), ("k5", 1800), ("k5", 3000)])
def test_noise_sweep(kind, noise):
    payload = seal_5rm("BAR", 1, 2) if kind == "5rm" else seal_k5("HELLO")
    expected = "BAR" if kind == "5rm" else "HELLO"
    base = signal([(kind, payload)], rate=450 if kind == "5rm" else 1200)
    wrong_weak = wrong_strong = correct = 0
    for seed in range(40):
        samples = base + np.random.default_rng(seed).normal(0, noise, len(base))
        for packet in text.scan(samples):
            if (
                packet["kind"] == kind
                and packet["result"].get("ok") is True
                and packet["result"].get("text") == expected
            ):
                correct += 1
            if (
                packet["kind"] == kind
                and packet["result"].get("ok") is True
                and packet["result"].get("text") != expected
            ):
                if packet["weak"]:
                    wrong_weak += 1
                else:
                    wrong_strong += 1
    print(f"{kind} noise={noise}: correct OK={correct}, wrong OK weak={wrong_weak}, unflagged={wrong_strong}")
    assert wrong_strong == 0


@pytest.mark.slow
def test_long_voice_scan_is_bounded():
    baseline_kib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    t = np.arange(120 * text.RATE, dtype=np.float64) / text.RATE
    frequency = 1500 * np.sin(2 * np.pi * 137 * t) + 450 * np.sin(2 * np.pi * 307 * t)
    bb = np.exp(2j * np.pi * np.cumsum(frequency) / text.RATE).astype(np.complex64)
    key = KeyAudio(bb, 0, 0, len(bb))
    started = time.monotonic()
    assert text5rm.run(key, expect=True)["values"]["sync"] is False
    assert textk5.run(key, expect=True)["values"]["sync"] is False
    assert key.text_scan is key.text_scan
    peak_delta = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - baseline_kib
    assert peak_delta < 512 * 1024
    print(
        f"120 s voice-like key-up, both modes: {time.monotonic() - started:.2f}s; peak increase <= {peak_delta / 1024:.1f} MiB"
    )
