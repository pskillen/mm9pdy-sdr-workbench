# ruff: noqa: RUF046
"""Synthetic RTL-SDR IQ (uint8 I,Q centred on 127.5) for tests and demo mode.

The dongle is tuned `rf_hz` below the channel, so a signal on the channel sits
at +rf_hz in the file. `offset_hz` is an extra error on top of that.
"""

from __future__ import annotations

import json
import os
import warnings
from fractions import Fraction
from pathlib import Path

import numpy as np
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from scipy import signal

from workbench.analysis.builtins import LORA_MODES, MESH_MODES, TEXT_MODES
from workbench.dsp import fsk
from workbench.dsp import lora as lora_dsp
from workbench.dsp.fsk4 import SPS, rrc_taps
from workbench.mesh import meshcore as meshcore_wire
from workbench.mesh import meshtastic as meshtastic_wire
from workbench.mesh import pbwire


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
    bits = fsk.bytes_to_bits(fsk.build_frame(length, seq, sync), msb_first=True)
    return _render_bits(bits, bitrate, pad, offset_hz, deviation_hz, amp, sigma, fs, rf_hz, seed)


def _render_bits(bits, bitrate, pad, offset_hz, deviation_hz, amp, sigma, fs, rf_hz, seed) -> np.ndarray:
    rng = np.random.default_rng(seed)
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


def profile_frame(profile, length: int, seq: int, preamble_bytes: int = 16) -> bytes:
    """The bytes of one frame as a decode profile describes it: `preamble_bytes` of the preamble byte, the sync word,
    the payload (version, length, sequence, test text) and the profile's first CRC, in its first byte order."""
    if length not in profile.length_one_of:
        raise ValueError(f"length must be one of {list(profile.length_one_of)} for {profile.ref}")
    payload = fsk.build_payload(length, seq) if length in fsk.LENGTHS else bytes(length)
    spec = profile.crc[0] if profile.crc else None
    tail = b""
    if spec is not None:
        value = fsk.crc16(payload, spec.poly, spec.init, spec.reflect)
        order = "big" if (profile.crc_byte_orders or ("be",))[0] == "be" else "little"
        tail = value.to_bytes(2, order)
    return bytes([profile.preamble_byte]) * preamble_bytes + profile.sync + payload + tail


def fsk_frame(
    profile,
    length: int,
    seq: int,
    bitrate: float,
    *,
    preamble_bytes: int = 16,
    pad: float = 0.2,
    offset_hz: float = 0.0,
    deviation_hz: float = 2_200.0,
    amp: float = 50.0,
    sigma: float = 1.0,
    fs: int = 240_000,
    rf_hz: float = 50_000.0,
    seed: int = 1,
) -> np.ndarray:
    """Noise, then one 2-FSK frame built from a decode profile (`workbench.profiles.resolve_profile("bk4819-2fsk@1")`):
    preamble, the profile's sync word, the length-prefixed payload and its CRC, then noise. Bits go out in the
    profile's first bit order and polarity. Returns uint8 IQ like the other builders."""
    raw = profile_frame(profile, length, seq, preamble_bytes)
    msb = (profile.bit_orders or ("msb",))[0] == "msb"
    bits = fsk.bytes_to_bits(raw, msb_first=msb)
    if (profile.polarities or ("high_is_1",))[0] == "high_is_0":
        bits = 1 - bits
    return _render_bits(bits, bitrate, pad, offset_hz, deviation_hz, amp, sigma, fs, rf_hz, seed)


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


def fm_voice(
    seconds_on: float,
    pad: float = 0.5,
    *,
    deviation_hz: float = 2000.0,
    ctcss_hz: float | None = None,
    dcs: int | None = None,
    dcs_inverted: bool = False,
    tone_dev_hz: float = 300.0,
    hum_hz: float = 0.0,
    pauses: bool = True,
    offset_hz: float = 0.0,
    snr_db: float = 30.0,
    fs: int = 240_000,
    rf_hz: float = 50_000.0,
    seed: int = 1,
) -> np.ndarray:
    """Noise, then an analog FM voice key-up, then noise. The "voice" is noise shaped to 300-2700 Hz in syllables
    (0.35 s on, 0.15 s off when `pauses`), scaled so its peak (99.5th percentile) is `deviation_hz`; 0 sends no
    voice. `ctcss_hz` adds a sub-audible tone and `dcs` (a code as an integer, `0o023`) a DCS code, each at
    `tone_dev_hz`; `hum_hz` adds 50 Hz hum of that deviation. `snr_db` is the carrier over the noise."""
    from workbench.dsp import fm

    rng = np.random.default_rng(seed)
    n_on = int(round(seconds_on * fs))
    t = np.arange(n_on) / fs
    f = np.zeros(n_on)
    if deviation_hz:
        sos = signal.butter(4, (300, 2700), "bandpass", fs=fs, output="sos")
        speech = signal.sosfilt(sos, rng.normal(0, 1, n_on))
        if pauses:
            speech *= np.clip(10 * (np.sin(2 * np.pi * 2 * t) + 0.6), 0, 1)
        f += speech * deviation_hz / np.percentile(np.abs(speech), 99.5)
    if ctcss_hz:
        f += tone_dev_hz * np.sin(2 * np.pi * ctcss_hz * t)
    if dcs is not None:
        wave = fm.dcs_wave(dcs, n_on, fs, dcs_inverted)
        f += tone_dev_hz * signal.sosfiltfilt(signal.butter(2, 300, fs=fs, output="sos"), wave)
    if hum_hz:
        f += hum_hz * np.sin(2 * np.pi * 50 * t)
    n_pad = int(round(pad * fs))
    deviation = np.zeros(n_pad + n_on + n_pad)
    deviation[n_pad : n_pad + n_on] = f + offset_hz
    on = np.zeros(len(deviation), bool)
    on[n_pad : n_pad + n_on] = True
    return _fm_iq(deviation, on, rf_hz, snr_db, rng, fs)


def am_voice(
    seconds_on: float,
    pad: float = 0.5,
    *,
    depth: float = 0.65,
    tones: tuple[tuple[float, float], ...] = ((713.0, 0.6), (1279.0, 0.3), (2143.0, 0.1)),
    pauses: bool = True,
    offset_hz: float = 0.0,
    amp: float = 40.0,
    snr_db: float = 32.0,
    fs: int = 240_000,
    rf_hz: float = 50_000.0,
    seed: int = 1,
) -> np.ndarray:
    """Full-carrier AM with seeded phase and noise, and optional pauses in the audio.

    Each (frequency, weight) pair contributes weight times a cosine. Depth scales the sum,
    so one unit-weight tone has the requested peak depth. Depth 0 sends only the carrier.
    The carrier flips phase when the signed envelope goes below zero. Choose amp and depth
    to keep the peak within the IQ range. SNR is carrier power divided by complex noise power.
    """
    rng = np.random.default_rng(seed)
    t = np.arange(round(seconds_on * fs)) / fs
    modulation = np.zeros(len(t))
    for hz, weight in tones:
        modulation += weight * np.cos(2 * np.pi * hz * t)
    if pauses:
        modulation *= np.clip(10 * (0.6 + np.sin(4 * np.pi * t)), 0, 1)
    carrier = np.exp(1j * (2 * np.pi * (rf_hz + offset_hz) * t + rng.uniform(-np.pi, np.pi)))
    samples = np.pad(amp * (1 + depth * modulation) * carrier, round(pad * fs))
    sigma = amp * 10 ** (-snr_db / 20) / np.sqrt(2)
    return to_u8(samples + _noise(len(samples), sigma, rng))


def ssb_voice(
    seconds_on: float,
    pad: float = 0.5,
    *,
    sideband: str = "usb",
    tones: tuple[tuple[float, float], ...] = ((713.0, 0.6), (1279.0, 0.3), (2143.0, 0.1)),
    pauses: bool | tuple[tuple[float, float], ...] = True,
    residual_carrier_dbc: float | None = None,
    mirror_dbc: float | None = None,
    offset_hz: float = 0.0,
    amp: float = 40.0,
    snr_db: float = 32.0,
    fs: int = 240_000,
    rf_hz: float = 50_000.0,
    seed: int = 1,
) -> np.ndarray:
    """Directly sum signed RF components of a seeded SSB stimulus.

    Tones are (audio Hz, amplitude weight). USB puts them above the suppressed-carrier frequency
    and LSB below. Leakage and complex noise are relative to the unpaused wanted RMS power.
    The carrier persists through pauses and the mirror follows the wanted envelope. Pass explicit
    (start, stop) seconds for exact gaps within the key-up, or True for a syllable-shaped envelope.
    """
    if sideband not in ("usb", "lsb"):
        raise ValueError("Synthetic SSB sideband must be usb or lsb.")
    rng = np.random.default_rng(seed)
    t = np.arange(round(seconds_on * fs)) / fs
    sign = 1 if sideband == "usb" else -1
    wanted = np.zeros(len(t), dtype=np.complex128)
    for hz, weight in tones:
        phase = rng.uniform(-np.pi, np.pi)
        wanted += amp * weight * np.exp(1j * (sign * 2 * np.pi * hz * t + phase))
    rms = amp * np.linalg.norm([weight for _, weight in tones])
    if pauses is True:
        wanted *= np.clip(10 * (0.6 + np.sin(4 * np.pi * t)), 0, 1)
    elif pauses:
        for start, stop in pauses:
            wanted[round(start * fs) : round(stop * fs)] = 0
    if mirror_dbc is not None:
        wanted += wanted.conj() * 10 ** (mirror_dbc / 20) * np.exp(1j * rng.uniform(-np.pi, np.pi))
    if residual_carrier_dbc is not None:
        wanted += rms * 10 ** (residual_carrier_dbc / 20) * np.exp(1j * rng.uniform(-np.pi, np.pi))
    carrier = np.exp(1j * (2 * np.pi * (rf_hz + offset_hz) * t))
    samples = np.pad(wanted * carrier, round(pad * fs))
    sigma = rms * 10 ** (-snr_db / 20) / np.sqrt(2)
    return to_u8(samples + _noise(len(samples), sigma, rng))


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

    `burst` and `preamble` are 8 kHz tables as floats: 1.0 is the outer deviation, so an outer symbol (+-3) is +-1.0
    and an inner one (+-1) about +-1/3, as read through the matched filter. An int16 lab table is therefore divided
    by its outer level first (`table / 16384` for a table whose outer symbols peak at 16384). Each sample is scaled by
    `outer_hz` (default 2400 Hz, M17's outer deviation at the matched filter), so a 1.0 reads 2400 Hz; pass another
    `outer_hz` for a radio that deviates less or more. `snr_db` is the carrier over the noise (default 30 dB).
    `path="lossy"` runs the 8 kHz PCM through a 3 kHz low-pass and a 30 Hz high-pass first, like a radio's audio
    path."""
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


def dmr_bursts(
    superframes: int,
    *,
    cc: int = 1,
    src: int = 2351234,
    dst: int = 91,
    group: bool = True,
    sync: str = "ms",
    header: bool = True,
    terminator: bool = True,
    seed: int = 1,
) -> list[tuple[str, bytes]]:
    """The 264-bit bursts of one DMR voice over as `(label, 33 bytes)`, first bit in the top bit of the first byte.

    Built from ETSI TS 102 361-1's tables: an LC header (RS(12,9) with its mask, BPTC), `superframes` voice
    superframes A to F (A carries the voice SYNC; B to E the embedded LC; F the Null message; random vocoder bits),
    then a terminator with LC. The labels are H, A to F and T. `sync` is "ms", "bs", "dm1" or "dm2"; `group` False
    makes a private call. Bits 0-107 and 156-263 of a voice burst are its three 72-bit vocoder frames' bits."""
    from workbench.dsp import dmr

    over = dmr.build_over(
        superframes,
        cc=cc,
        src=src,
        dst=dst,
        group=group,
        sync=sync,
        header=header,
        terminator=terminator,
        rng=np.random.default_rng(seed),
    )
    return [(label, np.packbits(np.array(bits, np.uint8)).tobytes()) for label, bits in over]


def dmr_voice(
    superframes: int = 8,
    *,
    bursts: list[tuple[str, bytes]] | None = None,
    drop: tuple[int, ...] = (),
    period: str = "direct",
    outer_hz: float = 1944.0,
    alpha: float = 0.2,
    snr_db: float = 30.0,
    audio_leak_hz: float = 0.0,
    audio_tone_hz: float = 400.0,
    ramp_s: float = 0.0015,
    pad: float = 0.5,
    fs: int = 240_000,
    rf_hz: float = 50_000.0,
    seed: int = 3,
    **over,
) -> np.ndarray:
    """A DMR voice over as uint8 IQ: noise, the bursts, noise. `over` is `dmr_bursts`' options (`cc`, `src`, `dst`,
    `group`, `sync`, `header`, `terminator`) and `bursts` replaces the built bursts (for a test that flips bits).

    "direct" sends one 27.5 ms burst per 60 ms with the carrier off between them (a direct-mode radio), each with a
    raised-cosine power ramp of `ramp_s`; "continuous" sends one every 30 ms with the carrier up. `drop` lists burst
    indexes that are not sent (their slot stays empty). Symbols are shaped through RRC `alpha` and scaled so the
    outer symbols read `outer_hz` (1944 Hz is ETSI's nominal). `audio_leak_hz` adds a tone of `audio_tone_hz` to the
    deviation: a microphone leaking into the modulation. `snr_db` is the carrier over the noise."""
    from workbench.dsp import dmr

    if period not in ("direct", "continuous"):
        raise ValueError("period is 'direct' or 'continuous'")
    if bursts is None:
        bursts = dmr_bursts(superframes, **{"seed": seed, **over})
    elif over:
        raise ValueError("pass either bursts or the options that build them")
    rng = np.random.default_rng(seed)
    f4 = SPS * 4800
    slot = int(round(0.030 * f4))
    per = 2 if period == "direct" else 1
    pad_n = int(pad * f4)
    total = pad_n * 2 + per * len(bursts) * slot
    impulses = np.zeros(total)
    on = np.zeros(total)
    ramp = max(int(ramp_s * f4), 1)
    w = 0.5 - 0.5 * np.cos(np.pi * np.arange(ramp) / ramp)
    for k, (_, packed) in enumerate(bursts):
        if k in drop:
            continue
        bits = np.unpackbits(np.frombuffer(packed, np.uint8))
        centre = pad_n + k * per * slot + slot // 2
        first = centre - int(65.5 * SPS)  # 10.2.3.1.2: the first symbol is 65.5 symbols before the slot centre
        impulses[first : first + dmr.BURST_SYMBOLS * SPS : SPS] = dmr.bits_to_symbols(bits) / 3.0
        a, b = first - SPS // 2, first + dmr.BURST_SYMBOLS * SPS - SPS // 2
        on[a:b] = 1.0
        on[a - ramp : a] = np.maximum(on[a - ramp : a], w)
        on[b : b + ramp] = np.maximum(on[b : b + ramp], w[::-1])
    if per == 1:
        on[pad_n : total - pad_n] = 1.0  # continuous: the carrier stays up between bursts
    shaped = signal.fftconvolve(impulses, rrc_taps(alpha) * SPS, "same") * outer_hz
    if audio_leak_hz:
        shaped += audio_leak_hz * np.sin(2 * np.pi * audio_tone_hz * np.arange(total) / f4)
    ratio = Fraction(fs, f4)
    fdev = signal.resample_poly(shaped, ratio.numerator, ratio.denominator)
    env = np.clip(signal.resample_poly(on, ratio.numerator, ratio.denominator), 0, 1)
    x = env * np.exp(2j * np.pi * np.cumsum(fdev + rf_hz) / fs)
    x = x + _noise(len(x), 10 ** (-snr_db / 20) / np.sqrt(2), rng)
    return to_u8(x * 40)


def _symbols_iq(
    symbols: np.ndarray,
    taps: np.ndarray,
    outer_hz: float,
    *,
    sps: int = SPS,
    pad: float = 0.5,
    offset_hz: float = 0.0,
    snr_db: float = 30.0,
    fs: int = 240_000,
    rf_hz: float = 50_000.0,
    seed: int = 1,
) -> np.ndarray:
    """Noise, then 4-level symbols (-3, -1, +1, +3) shaped by `taps` (one impulse per `sps` samples at 192 kS/s) so an
    outer symbol deviates `outer_hz` where the taps say, then noise."""
    rng = np.random.default_rng(seed)
    f4 = SPS * 4800
    impulses = np.zeros(len(symbols) * sps)
    impulses[::sps] = np.asarray(symbols, float) / 3.0
    shaped = signal.fftconvolve(impulses, taps, "same") * outer_hz
    ratio = Fraction(fs, f4)
    f = signal.resample_poly(shaped, ratio.numerator, ratio.denominator)
    n_pad = int(round(pad * fs))
    deviation = np.zeros(n_pad + len(f) + n_pad)
    deviation[n_pad : n_pad + len(f)] = f + offset_hz
    on = np.zeros(len(deviation), bool)
    on[n_pad : n_pad + len(f)] = True
    return _fm_iq(deviation, on, rf_hz, snr_db, rng, fs)


def p25_frames(ldu_pairs: int = 2, *, seed: int = 1, **call) -> list[tuple[str, np.ndarray]]:
    """The frames of one P25 Phase 1 voice call as `(name, dibits)`, built from TIA-102.BAAA: an HDU, `ldu_pairs` of
    LDU1 and LDU2 (random voice bits), then a terminator. `call` is `workbench.dsp.p25.build_call`'s options: `nac`,
    `tgid`, `src`, `dst` (a unit-to-unit call), `algid`, `kid`, `header`, `terminator` ("TDULC", "TDU" or "") and
    `tsbk_opcodes`."""
    from workbench.dsp import p25

    return p25.build_call(ldu_pairs, rng=np.random.default_rng(seed), **call)


def p25_voice(
    ldu_pairs: int = 2,
    *,
    frames: list[tuple[str, np.ndarray]] | None = None,
    drop: tuple[int, ...] = (),
    outer_hz: float = 1800.0,
    pad: float = 0.5,
    offset_hz: float = 0.0,
    snr_db: float = 30.0,
    fs: int = 240_000,
    rf_hz: float = 50_000.0,
    seed: int = 3,
    **call,
) -> np.ndarray:
    """A P25 Phase 1 voice call as uint8 IQ: noise, the frames as C4FM, noise. `frames` replaces the built frames
    (for a test that flips bits) and `drop` lists frame indexes sent as random symbols instead. Symbols go through
    the C4FM transmit pulse, scaled so an outer symbol reads `outer_hz` (1800 Hz nominal) at the receive filter."""
    from workbench.dsp import p25

    if frames is None:
        frames = p25_frames(ldu_pairs, **{"seed": seed, **call})
    elif call:
        raise ValueError("pass either frames or the options that build them")
    rng = np.random.default_rng(seed)
    parts = [rng.integers(0, 4, len(d)) if k in drop else d for k, (_, d) in enumerate(frames)]
    dibits = np.concatenate([rng.integers(0, 4, 24), *parts, rng.integers(0, 4, 24)])
    return _symbols_iq(
        p25.DIBIT_SYMBOL[dibits],
        p25.tx_taps(SPS),
        outer_hz,
        pad=pad,
        offset_hz=offset_hz,
        snr_db=snr_db,
        fs=fs,
        rf_hz=rf_hz,
        seed=seed,
    )


def nxdn_frames(superframes: int = 2, *, seed: int = 1, **call) -> list[tuple[str, np.ndarray]]:
    """The frames of one NXDN conventional voice call as `(label, 192 dibits)`, built from the NXDN common air
    interface: a header frame (H: VCALL in both FACCH1 halves), `superframes` of four voice frames (V) and a release
    frame (R). `call` is `workbench.dsp.nxdn.build_call`'s options: `ran`, `src`, `dst`, `individual`, `cipher`,
    `key`, `mode` (voice option), `header` and `release`."""
    from workbench.dsp import nxdn

    return nxdn.build_call(superframes, rng=np.random.default_rng(seed), **call)


def nxdn_voice(
    superframes: int = 2,
    *,
    rate: int = 48,
    frames: list[tuple[str, np.ndarray]] | None = None,
    drop: tuple[int, ...] = (),
    outer_hz: float | None = None,
    pad: float = 0.5,
    offset_hz: float = 0.0,
    snr_db: float = 35.0,
    fs: int = 240_000,
    rf_hz: float = 50_000.0,
    seed: int = 3,
    plain_rrc: bool = False,
    **call,
) -> np.ndarray:
    """An NXDN voice call as uint8 IQ: noise, the frames, noise. `rate` is 48 (2400 symbols/s) or 96 (4800).
    `frames` replaces the built frames and `drop` lists frame indexes sent as random symbols instead. Symbols go
    through the NXDN transmit pulse, scaled so an outer symbol reads `outer_hz` at the receive filter (the rate's
    nominal by default: 1050 Hz for NXDN48, 2400 Hz for NXDN96). `plain_rrc` sends a plain root-raised cosine, as an
    off-spec radio does, instead of the spec's pulse (root-raised cosine times sin(x)/x)."""
    from workbench.dsp import nxdn

    if frames is None:
        frames = nxdn_frames(superframes, **{"seed": seed, **call})
    elif call:
        raise ValueError("pass either frames or the options that build them")
    rng = np.random.default_rng(seed)
    sps = SPS * 4800 // nxdn.SYMBOL_RATE[rate]
    parts = [rng.integers(0, 4, len(d)) if k in drop else d for k, (_, d) in enumerate(frames)]
    dibits = np.concatenate([rng.integers(0, 4, 24), *parts, rng.integers(0, 4, 24)])
    return _symbols_iq(
        nxdn.DIBIT_SYMBOL[dibits],
        nxdn.tx_taps(sps, plain=plain_rrc),
        nxdn.NOMINAL_HZ[rate][0] if outer_hz is None else outer_hz,
        sps=sps,
        pad=pad,
        offset_hz=offset_hz,
        snr_db=snr_db,
        fs=fs,
        rf_hz=rf_hz,
        seed=seed,
    )


def dpmr_frames(superframes: int = 2, *, seed: int = 1, **call) -> list[tuple[str, np.ndarray]]:
    """The parts of one dPMR direct voice call as `(label, dibits)`, built from ETSI TS 102 490: a header (H), then
    `superframes` of four 192-symbol payload frames (V) and an end frame (E). `call` is
    `workbench.dsp.dpmr.build_call`'s options: `called`, `own`, `code` (the channel code number), `mode`, `version`,
    `comms`, `header`, `end` and `preamble`."""
    from workbench.dsp import dpmr

    return dpmr.build_call(superframes, rng=np.random.default_rng(seed), **call)


def dpmr_voice(
    superframes: int = 2,
    *,
    frames: list[tuple[str, np.ndarray]] | None = None,
    drop: tuple[int, ...] = (),
    outer_hz: float | None = None,
    pad: float = 0.5,
    offset_hz: float = 0.0,
    snr_db: float = 35.0,
    fs: int = 240_000,
    rf_hz: float = 50_000.0,
    seed: int = 3,
    plain_rrc: bool = False,
    **call,
) -> np.ndarray:
    """A dPMR direct voice call (2400 symbols/s) as uint8 IQ: noise, the frames, noise. `frames` replaces the built
    parts and `drop` lists part indexes sent as random symbols instead. Symbols go through the standard transmit
    pulse (root-raised cosine times sin(x)/x, TS 102 490 clause 12.2.2.2), scaled so an outer symbol reads
    `outer_hz` at the receive filter (1050 Hz by default). `plain_rrc` sends a plain root-raised cosine, as an
    off-standard radio does."""
    from workbench.dsp import dpmr, nxdn

    if frames is None:
        frames = dpmr_frames(superframes, **{"seed": seed, **call})
    elif call:
        raise ValueError("pass either frames or the options that build them")
    rng = np.random.default_rng(seed)
    sps = SPS * 4800 // dpmr.SYMBOL_RATE
    parts = [rng.integers(0, 4, len(d)) if k in drop else d for k, (_, d) in enumerate(frames)]
    dibits = np.concatenate([rng.integers(0, 4, 24), *parts, rng.integers(0, 4, 24)])
    return _symbols_iq(
        nxdn.DIBIT_SYMBOL[dibits],
        nxdn.tx_taps(sps, plain=plain_rrc),
        dpmr.NOMINAL_HZ[0] if outer_hz is None else outer_hz,
        sps=sps,
        pad=pad,
        offset_hz=offset_hz,
        snr_db=snr_db,
        fs=fs,
        rf_hz=rf_hz,
        seed=seed,
    )


def text_packet(
    payload: bytes,
    *,
    kind: str = "5rm",
    rate: int | None = None,
    deviation_hz: float = 2100,
    fs: int = 240_000,
    rf_hz: float = 50_000,
    pad: float = 0.5,
    amp: float = 40,
    seed: int = 1,
) -> np.ndarray:
    """Generate one FM TEXT packet as unsigned IQ for a synthetic capture."""
    from workbench.dsp.text import SYNC_WORDS, _bits

    if kind not in SYNC_WORDS:
        raise ValueError("kind must be 5rm or k5")
    rate = rate or (450 if kind == "5rm" else 1200)
    bits = [0, 1] * 64 + _bits(SYNC_WORDS[kind], "msb") + _bits(payload, "msb") + [0] * 9
    indices = np.minimum((np.arange(round(len(bits) * fs / rate)) * rate / fs).astype(int), len(bits) - 1)
    frequency = rf_hz + (np.asarray(bits)[indices] * 2 - 1) * deviation_hz
    wave = amp * np.exp(2j * np.pi * np.cumsum(frequency) / fs)
    padding = round(pad * fs)
    samples = _noise(len(wave) + 2 * padding, 3, np.random.default_rng(seed))
    samples[padding : padding + len(wave)] += wave
    return to_u8(samples)


def lora_packet(
    payload: bytes,
    *,
    sf: int = 8,
    bw: int = 62_500,
    cr: int = 4,
    sync_word: int = 0x12,
    preamble: int = 16,
    cfo_hz: float = 0.0,
    clock_ppm: float = 0.0,
    snr_db: float = 20.0,
    pad: float = 0.5,
    frames: int = 1,
    gap_s: float = 0.03,
    fs: int = 240_000,
    rf_hz: float = 50_000.0,
    amp: float = 40.0,
    seed: int = 1,
) -> np.ndarray:
    """LoRa frames with receiver noise and the same tuning offset as the other synthetic signals."""
    packet = lora_dsp.frame_iq(
        payload,
        sf=sf,
        bw=bw,
        cr=cr,
        rate=fs,
        sync_word=sync_word,
        preamble=preamble,
        cfo_hz=cfo_hz,
        clock_ppm=clock_ppm,
    )
    rng = np.random.default_rng(seed)
    sigma = amp * np.sqrt(fs / (2 * bw * 10 ** (snr_db / 10)))
    padding, gap = round(pad * fs), round(gap_s * fs)
    stride = len(packet) + gap
    samples = _noise(2 * padding + frames * len(packet) + max(0, frames - 1) * gap, sigma, rng)
    for index in range(frames):
        start = padding + index * stride
        rotation = np.exp(2j * np.pi * rf_hz * (start + np.arange(len(packet))) / fs)
        samples[start : start + len(packet)] += amp * packet * rotation
    return to_u8(samples)


def meshtastic_frame(
    *,
    sender: int = 0x1A83CF89,
    dest: int = 0xFFFFFFFF,
    packet_id: int = 1,
    hop_limit: int = 3,
    hop_start: int = 3,
    channel_hash: int | None = None,
    port: int = 1,
    data: bytes = b"hello from the bench",
    key: bytes | None = meshtastic_wire.DEFAULT_PSK,
) -> bytes:
    """Build a synthetic Meshtastic LoRa payload. Pass protobuf bytes as data for a non-text port."""
    if channel_hash is None:
        channel_hash = meshtastic_wire.channel_hash("LongFast", key) if key else 0
    return meshtastic_wire.build(
        sender=sender,
        dest=dest,
        packet_id=packet_id,
        hop_limit=hop_limit,
        hop_start=hop_start,
        channel_hash=channel_hash,
        data=pbwire.message((1, 0, port), (2, 2, data)),
        key=key,
    )


def meshcore_advert(
    *,
    name: str = "MM9PDY rpt",
    node_type: int = 2,
    timestamp: int = 1_700_000_000,
    lat: float | None = None,
    lon: float | None = None,
) -> bytes:
    """Build a signed MeshCore advert using an ephemeral signing key."""
    payload = meshcore_wire.advert_payload(
        Ed25519PrivateKey.generate(),
        timestamp=timestamp,
        node_type=node_type,
        name=name,
        lat=lat,
        lon=lon,
    )
    return meshcore_wire.build(route=1, payload_type=4, payload=payload)


def meshcore_group_text(
    *,
    sender: str = "Bench",
    text: str = "hello from the bench",
    timestamp: int = 1_700_000_000,
    key: bytes = meshcore_wire.PUBLIC_CHANNEL_KEY,
) -> bytes:
    """Build a MeshCore group text LoRa payload, using the Public channel by default."""
    payload = meshcore_wire.group_text_payload(key, timestamp=timestamp, sender=sender, text=text)
    return meshcore_wire.build(route=1, payload_type=5, payload=payload)


# JSON `{"project_dir", "references": {name: path}, "options": {...}, "builtin_options": {name: {...}}}`, set by
# `sdr-workbench selftest` from the project's own `analysers` settings.
SELFTEST_ENV = "WORKBENCH_SELFTEST"
BUILTINS = (
    "levels",
    "spectra",
    "audio",
    "fsk2",
    "fsk4",
    "dmr",
    "m17",
    "fm",
    "p25",
    "nxdn",
    "dpmr",
    "ysf",
    "am",
    "ssb",
    *LORA_MODES,
    *TEXT_MODES,
    "dtmf",
)


def _selftest_context() -> dict:
    """What `sdr-workbench selftest` hands its test process from the project: the folder, the analyser's checked
    references and options, and the built-ins' options, so a self-test sees what a run would. Empty outside it."""
    try:
        given = json.loads(os.environ.get(SELFTEST_ENV) or "{}")
        return {
            "project_dir": Path(given["project_dir"]) if given.get("project_dir") else None,
            "references": {str(name): Path(path) for name, path in (given.get("references") or {}).items()},
            "options": dict(given.get("options") or {}),
            "builtin_options": {str(k): dict(v) for k, v in (given.get("builtin_options") or {}).items()},
        }
    except (ValueError, TypeError, AttributeError):
        return {"project_dir": None, "references": {}, "options": {}, "builtin_options": {}}


def make_keyup(
    iq: np.ndarray,
    *,
    n: int = 1,
    sample_rate: int = 240_000,
    offset_hz: float = 50_000.0,
    needs: tuple[str, ...] = ("iq", "audio"),
    options: dict | None = None,
    references: dict[str, str | Path] | None = None,
    builtins: tuple[str, ...] | str = ("levels", "fsk2"),
    builtin_options: dict[str, dict] | None = None,
    profile: str = "bk4819-2fsk@1",
    threshold_db: float = 10.0,
):
    """`(keyup, ctx)` for the `n`-th key-up the workbench detects in synthetic uint8 IQ, built exactly as the harness
    builds it for a real run. This is how an analyser's self-test calls `analyse` without a dongle:

        iq = synthetic.fsk_frame(profile, 44, 3, 1200)
        keyup, ctx = synthetic.make_keyup(iq)
        result = analyse(keyup, ctx)

    `builtins` gives the full set of analysers to run (default `("levels", "fsk2")`). Their values appear as
    `keyup.values["<name>"]`. A named digital mode such as `builtins=("levels", "m17")` uses Expect and
    can report a diagnostic even when the clock or frame sync search fails. Named AM and SSB follow the same gates as a named rerun. With `builtins="all"`, mode detection
    follows the supplied project settings. Off modes are excluded from both forms.

    In `sdr-workbench selftest`, `ctx.project_dir`, `ctx.options`, `ctx.references` and the built-in settings come
    from the project. `options` replaces the custom analyser's options, `builtin_options` replaces settings for
    each built-in you specify, and a named `references` entry replaces the project's reference of the same name.
    A project's Off setting still applies when its options are replaced.

    Raises ValueError when there is no such key-up, a built-in is unknown, or a reference is not a file. The temporary
    capture file lives as long as the key-up."""
    import tempfile

    from workbench.analysis import analog_options, digital_options, keyup_audio, keyup_iq
    from workbench.analysis.builtins import (
        MODES,
        am,
        audio,
        dmr,
        dpmr,
        dtmf,
        fm,
        fsk2,
        fsk4,
        intent,
        levels,
        lora,
        m17,
        meshcore,
        meshtastic,
        nxdn,
        p25,
        spectra,
        ssb,
        text5rm,
        textk5,
        ysf,
    )
    from workbench.analysis.stream import detect
    from workbench.profiles import resolve_profile
    from workbench.sdk import harness
    from workbench.sdk.types import AUDIO_RATE, Context

    automatic = builtins == "all"
    if automatic:
        builtins = BUILTINS
    unknown = [name for name in builtins if name not in BUILTINS]
    if unknown:
        raise ValueError(f"unknown built-in analyser {unknown[0]!r}; the choices are {', '.join(BUILTINS)}")
    project = _selftest_context()
    project_dir = project["project_dir"]
    given = {**project["references"], **{name: Path(path) for name, path in (references or {}).items()}}
    if options is None:
        options = project["options"]
    project_options = project["builtin_options"]
    extra = {**project_options, **(builtin_options or {})}
    intents = {}
    for name in MODES:
        project_intent = intent(name, project_options, named=not automatic)
        override = extra.get(name)
        intents[name] = project_intent
        if (
            (project_intent != "off" or name not in project_options)
            and isinstance(override, dict)
            and "mode" in override
        ):
            intents[name] = intent(name, {name: override}, named=not automatic)
    digital_modes = {"dmr": dmr, "m17": m17, "nxdn": nxdn, "dpmr": dpmr, "p25": p25, "ysf": ysf}
    analog_modes = {"am": am, "ssb": ssb}
    lora_modes = {"lora": lora, "meshtastic": meshtastic, "meshcore": meshcore}
    text_modes = {"text5rm": text5rm, "textk5": textk5}
    for name, path in given.items():
        if not path.is_file():
            raise ValueError(f"reference {name!r}: {path} is not a file")
    folder = tempfile.TemporaryDirectory(prefix="workbench-selftest-")
    path = Path(folder.name) / "iq.u8"
    np.asarray(iq, np.uint8).tofile(path)
    det = detect(path, sample_rate, offset_hz, threshold_db=threshold_db)
    if not 1 <= n <= len(det.keyups):
        raise ValueError(f"the synthetic capture holds {len(det.keyups)} key-up(s), not {n}")
    found = det.keyups[n - 1]
    loaded = None
    key_iq = None
    values: dict = {}
    results: dict = {}
    ordered = list(builtins)
    if "fm" in ordered:
        fm_index = ordered.index("fm")
        later_digital = [i for i, name in enumerate(ordered) if name in digital_modes and i > fm_index]
        if later_digital:
            ordered.insert(max(later_digital), ordered.pop(fm_index))
    for name in ordered:
        intent = intents.get(name)
        if intent == "off":
            continue
        try:
            if name == "levels":
                result = levels.run(det, found, path, **extra.get("levels", {}))
            elif name in lora_modes:
                if key_iq is None:
                    entry = extra.get("lora", {})
                    opts = entry.get("options", entry)
                    scan = lora.scan_options(sf=opts.get("sf"), bw_hz=opts.get("bw_hz"))
                    key_iq = keyup_iq.load(det, found, path, scan_options=scan)
                mesh_options = {}
                if name in MESH_MODES:
                    entry = extra.get(name, {})
                    mesh_options["decrypt"] = entry.get("options", entry).get("decrypt", "public")
                result = lora_modes[name].run(key_iq, expect=intent == "expect", **mesh_options)
            else:
                loaded = loaded or keyup_audio.load(det, found, path)
                if name in text_modes:
                    rates = set()
                    for text_name in TEXT_MODES:
                        if text_name in ordered and intents.get(text_name) != "off":
                            entry = extra.get(text_name, {})
                            rates.update(entry.get("options", entry).get("rates", [450, 1200]))
                    loaded.text_rates = tuple(sorted(rates))
                    result = text_modes[name].run(loaded, expect=intent == "expect")
                elif name == "dtmf":
                    result = dtmf.run(loaded, expect=intent == "expect")
                elif name == "spectra":
                    result = spectra.run(loaded)
                elif name == "audio":
                    result = audio.run(found.n, loaded, Path(folder.name) / "clips")
                elif name == "fsk2":
                    result = fsk2.run(loaded, [resolve_profile(profile)], **extra.get("fsk2", {}))
                elif name == "fm":
                    fm_options = {
                        key: value for key, value in extra.get("fm", {}).items() if key not in ("mode", "enabled")
                    }
                    result = fm.run(
                        loaded,
                        near_gap=found.near_gap,
                        expect=intent == "expect",
                        synced_modes=fm.confirmed_sync_modes(results),
                        **fm_options,
                    )
                elif name in digital_modes:
                    result = digital_modes[name].run(
                        loaded,
                        near_gap=found.near_gap,
                        expect=intent == "expect",
                        **digital_options.normalize(extra.get(name, {})),
                    )
                elif name in analog_modes:
                    result = analog_modes[name].run(
                        loaded,
                        near_gap=found.near_gap,
                        expect=intent == "expect",
                        n=found.n,
                        voice_dir=Path(folder.name) / name,
                        **analog_options.normalize(name, extra.get(name)),
                    )
                else:
                    result = fsk4.run(loaded, near_gap=found.near_gap)
        except Exception as error:  # noqa: BLE001 - as in a run, a built-in that raises gives no values
            warnings.warn(f"built-in {name} failed on this key-up: {type(error).__name__}: {error}", stacklevel=2)
            continue
        results[name] = result
        if not isinstance(result, fsk4.Skipped):
            values[name] = result["values"]
    record = {
        "n": found.n,
        "t0": found.t0,
        "t1": found.t1,
        "segment": list(det.segments[found.segment]),
        "nwin_seg": len(det.power[found.segment]),
        "w0": found.w0,
        "w1": found.w1,
        "values": values,
    }
    wide = {"sample_rate": sample_rate, "offset_hz": offset_hz, "read": harness._read_raw(path, det.total_samples)}
    keyup = harness.build_keyup(record, wide, tuple(needs))
    keyup._keepalive = folder  # the capture file goes when the key-up does
    out_dir = Path(folder.name) / "out"
    out_dir.mkdir()
    ctx = Context(
        sample_rate=sample_rate,
        audio_rate=AUDIO_RATE,
        channel_hz=None,
        bandwidth_hz=12_500.0,
        offset_hz=offset_hz,
        options=dict(options or {}),
        run_dir=Path(folder.name),
        project_dir=project_dir,
        out_dir=out_dir,
        references=given,
    )
    return keyup, ctx
