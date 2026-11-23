"""Mono 16-bit WAV files, written with the standard library."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

FULL_SCALE_HZ = 5_000.0  # deviation that maps to 30000 of 32767
PEAK = 30_000


def to_pcm(deviation_hz: np.ndarray) -> np.ndarray:
    """Demodulated frequency (Hz, offset removed) as little-endian int16, 5 kHz deviation at 30000."""
    return np.clip(np.asarray(deviation_hz) / FULL_SCALE_HZ * PEAK, -32767, 32767).astype("<i2")


def write_wav(path: Path, pcm: np.ndarray, rate: int) -> None:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(int(rate))
        out.writeframes(np.asarray(pcm, "<i2").tobytes())
