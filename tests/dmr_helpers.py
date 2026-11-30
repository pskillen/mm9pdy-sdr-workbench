"""Shared helpers for the DMR tests: synthetic IQ to the 192 kS/s discriminator the decoder reads."""

from __future__ import annotations

import numpy as np
from scipy import signal

from workbench.dsp import dmr, fsk4


def discriminator(iq: np.ndarray, fs: int = 240_000, rf_hz: float = 50_000.0) -> np.ndarray:
    """uint8 IQ at `fs`, carrier at `rf_hz`, to fsk4's `full`: the 192 kS/s discriminator with the median removed."""
    centred = iq.astype(float) - 127.5
    x = centred[0::2] + 1j * centred[1::2]
    x = x * np.exp(-2j * np.pi * rf_hz * np.arange(len(x)) / fs)
    return fsk4.front_end(signal.resample_poly(x, 48_000, fs))[1]


def decode(iq: np.ndarray, **kw) -> dict:
    return dmr.inspect(discriminator(iq, **kw))


def flip(bursts, index: int, *bit_positions: int) -> list:
    """`bursts` (from `synthetic.dmr_bursts`) with the given bit positions of burst `index` inverted."""
    out = list(bursts)
    label, packed = out[index]
    bits = np.unpackbits(np.frombuffer(packed, np.uint8))
    for position in bit_positions:
        bits[position] ^= 1
    out[index] = (label, np.packbits(bits).tobytes())
    return out
