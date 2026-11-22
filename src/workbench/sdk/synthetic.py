# ruff: noqa: RUF046
"""Synthetic RTL-SDR IQ (uint8 I,Q centred on 127.5) for tests and demo mode.

The dongle is tuned `rf_hz` below the channel, so a signal on the channel sits
at +rf_hz in the file. `offset_hz` is an extra error on top of that.
"""

from __future__ import annotations

import numpy as np

from workbench.dsp import fsk


def to_u8(samples: np.ndarray) -> np.ndarray:
    i = np.clip(np.real(samples) + 127.5, 0, 255).astype(np.uint8)
    q = np.clip(np.imag(samples) + 127.5, 0, 255).astype(np.uint8)
    out = np.empty(len(samples) * 2, np.uint8)
    out[0::2] = i
    out[1::2] = q
    return out


def _noise(n: int, sigma: float, rng: np.random.Generator) -> np.ndarray:
    return rng.normal(0, sigma, n) + 1j * rng.normal(0, sigma, n)


def noise(seconds: float, fs: int = 240_000, sigma: float = 3.0, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return to_u8(_noise(int(round(seconds * fs)), sigma, rng))


def tone_burst(
    seconds_on: float,
    pad: float,
    offset_hz: float,
    deviation_hz: float,
    tone_hz: float,
    amp: float = 50.0,
    sigma: float = 1.0,
    fs: int = 240_000,
    rf_hz: float = 50_000.0,
    seed: int = 1,
) -> np.ndarray:
    """Noise, then an FM tone (or a dead carrier when deviation is 0), then noise."""
    rng = np.random.default_rng(seed)
    n_pad = int(round(pad * fs))
    n_on = int(round(seconds_on * fs))
    n = n_pad + n_on + n_pad
    t = np.arange(n_on) / fs
    carrier = rf_hz + offset_hz
    if deviation_hz and tone_hz:
        phase = 2 * np.pi * carrier * t + (deviation_hz / tone_hz) * np.sin(2 * np.pi * tone_hz * t)
    else:
        phase = 2 * np.pi * carrier * t
    sig = np.zeros(n, np.complex64)
    sig[n_pad : n_pad + n_on] = (amp * np.exp(1j * phase)).astype(np.complex64)
    return to_u8(sig + _noise(n, sigma, rng))


def fsk_burst(
    length: int,
    seq: int,
    bitrate: float,
    pad: float = 0.2,
    offset_hz: float = 0.0,
    deviation_hz: float = 2_200.0,
    amp: float = 50.0,
    sigma: float = 1.0,
    fs: int = 240_000,
    rf_hz: float = 50_000.0,
    seed: int = 1,
    sync: bytes = fsk.SYNC,
) -> np.ndarray:
    """2-FSK of one inferred frame. High tone is a 1 bit, MSB first."""
    rng = np.random.default_rng(seed)
    bits = fsk.bytes_to_bits(fsk.build_frame(length, seq, sync), msb_first=True)
    sps = fs / float(bitrate)
    n_sig = int(round(len(bits) * sps))
    n_pad = int(round(pad * fs))
    n = n_pad + n_sig + n_pad
    which = np.minimum((np.arange(n_sig) / sps).astype(int), len(bits) - 1)
    tone = np.where(bits[which] == 1, deviation_hz, -deviation_hz)
    phase_inc = np.zeros(n, np.float64)
    phase_inc[n_pad : n_pad + n_sig] = rf_hz + offset_hz + tone
    phase = 2 * np.pi * np.cumsum(phase_inc) / fs
    sig = np.zeros(n, np.complex64)
    sig[n_pad : n_pad + n_sig] = (amp * np.exp(1j * phase[n_pad : n_pad + n_sig])).astype(np.complex64)
    return to_u8(sig + _noise(n, sigma, rng))


def demo_iq(fs: int = 240_000, rf_hz: float = 50_000.0) -> np.ndarray:
    """A short bench scene: voice, quiet, then a 1200 bit/s test frame."""
    voice = tone_burst(
        0.7,
        0.35,
        offset_hz=300.0,
        deviation_hz=2_500.0,
        tone_hz=1_000.0,
        amp=45.0,
        sigma=1.2,
        fs=fs,
        rf_hz=rf_hz,
        seed=11,
    )
    data = fsk_burst(
        44,
        3,
        bitrate=1200,
        pad=0.3,
        offset_hz=-180.0,
        deviation_hz=2_200.0,
        amp=45.0,
        sigma=1.2,
        fs=fs,
        rf_hz=rf_hz,
        seed=12,
    )
    return np.concatenate([voice, data])


def dead_carrier(seconds_on: float, pad: float, offset_hz: float = 0.0, **kw) -> np.ndarray:
    return tone_burst(seconds_on, pad, offset_hz, deviation_hz=0.0, tone_hz=0.0, **kw)
