# ruff: noqa: RUF046
"""Synthetic RTL-SDR IQ (uint8 I,Q centred on 127.5) for tests and demo mode.

The dongle is tuned `rf_hz` below the channel, so a signal on the channel sits
at +rf_hz in the file. `offset_hz` is an extra error on top of that.
"""

from __future__ import annotations

from fractions import Fraction

import numpy as np
from scipy import signal

from workbench.dsp import fsk
from workbench.dsp.fsk4 import SPS, rrc_taps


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


def _fm_iq(f: np.ndarray, on: np.ndarray, rf_hz: float, snr_db: float, rng: np.random.Generator, fs: int):
    """Frequency `f` (hertz, the deviation) as a unit carrier at `rf_hz`, only where `on`, over complex noise at
    `snr_db` below it, scaled so the carrier is 40 counts."""
    phase = 2 * np.pi * np.cumsum(f + rf_hz) / fs
    x = np.where(on, np.exp(1j * phase), 0)
    x = x + _noise(len(x), 10 ** (-snr_db / 20) / np.sqrt(2), rng)
    return to_u8(x * 40)


def fsk4_burst(
    seconds_on: float,
    pad: float,
    *,
    outer_hz: float = 2400.0,
    inner_ratio: float = 1 / 3,
    baud: float = 4800.0,
    alpha: float = 0.5,
    offset_hz: float = 0.0,
    snr_db: float = 30.0,
    fs: int = 240_000,
    rf_hz: float = 50_000.0,
    seed: int = 1,
) -> np.ndarray:
    """Noise, then random 4-level FSK, then noise. Each symbol (-3, -1, +1, +3) is an impulse shaped by a unit-energy
    RRC pulse, so a matched receiver reads `outer_hz` for +-3 and `inner_ratio * outer_hz` for +-1. Generic 4FSK,
    no M17 framing."""
    rng = np.random.default_rng(seed)
    n_sym = int(round(seconds_on * baud))
    levels = np.array([-1.0, -inner_ratio, inner_ratio, 1.0])
    impulses = np.zeros(n_sym * SPS)
    impulses[::SPS] = levels[rng.integers(0, 4, n_sym)]
    shaped = np.convolve(impulses, rrc_taps(alpha) * SPS, "same")
    ratio = Fraction(fs, int(round(SPS * baud)))
    f = signal.resample_poly(shaped, ratio.numerator, ratio.denominator) * outer_hz
    n_pad = int(round(pad * fs))
    n = n_pad + len(f) + n_pad
    deviation = np.zeros(n)
    deviation[n_pad : n_pad + len(f)] = f + offset_hz
    on = np.zeros(n, bool)
    on[n_pad : n_pad + len(f)] = True
    return _fm_iq(deviation, on, rf_hz, snr_db, rng, fs)


def m17_lab_capture(
    burst: np.ndarray,
    preamble: np.ndarray,
    *,
    path: str = "ideal",
    outer_hz: float = 2400.0,
    snr_db: float = 30.0,
    fs: int = 240_000,
    rf_hz: float = 50_000.0,
    seed: int = 7,
) -> np.ndarray:
    """A bench "take 3" from a lab burst table: 0.5 s noise, the burst, 0.5 s noise, the preamble alone, 0.5 s noise.

    `burst` and `preamble` are 8 kHz tables as floats (1.0 is an outer symbol at the matched filter). `path="lossy"`
    runs the 8 kHz PCM through a 3 kHz low-pass and a 30 Hz high-pass first, like a radio's audio path."""
    gap = np.zeros(4000)  # 0.5 s at 8 kHz
    burst, preamble = np.asarray(burst, float), np.asarray(preamble, float)
    pcm8 = np.r_[gap, burst, gap, preamble, gap]
    on8 = np.r_[gap, np.ones_like(burst), gap, np.ones_like(preamble), gap] > 0
    if path == "lossy":
        b, a = signal.butter(2, 3000, fs=8000)
        pcm8 = signal.lfilter(b, a, pcm8)
        b, a = signal.butter(1, 30, "high", fs=8000)
        pcm8 = signal.lfilter(b, a, pcm8)
    elif path != "ideal":
        raise ValueError("path is 'ideal' or 'lossy'")
    up = fs // 8000
    f = signal.resample_poly(pcm8, up, 1) * outer_hz
    return _fm_iq(f, np.repeat(on8, up), rf_hz, snr_db, np.random.default_rng(seed), fs)
