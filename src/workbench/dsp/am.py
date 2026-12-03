"""Coherent full-carrier AM at 48 kHz complex baseband."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import signal

from workbench.dsp import core, fm

CARRIER_SEARCH_HZ = 500
VOICE_LOW_HZ = 300
AUDIO_RATE = 16_000
EDGE_S = 0.020
MIN_ANALYSED_S = 0.25
MAX_ANALYSED_S = 60
DEFAULT_BW_HZ = 3000
MIN_BW_HZ = 1800
MAX_BW_HZ = 4500

_GATE_RATE = 12_000
_GATE_WINDOW_S = 0.20
_GATE_WINDOWS = 5
_UPPER_TRANSITION_HZ = 300
_LOWER_TRANSITION_HZ = 150


@dataclass(frozen=True)
class Carrier:
    offset_hz: float
    noise_density: float  # one-sided power per Hz in either real projection
    modulated: bool
    voice_present: bool


def _mix(iq: np.ndarray, offset: float, rate: int) -> np.ndarray:
    phase = np.arange(iq.shape[-1], dtype=np.float64) * (-2j * np.pi * offset / rate)
    return iq * np.exp(phase).astype(np.complex64)


def _carrier_peak(windows: np.ndarray) -> float:
    nfft = 16_384
    power = np.median(np.abs(np.fft.fft(windows * np.hanning(windows.shape[-1]), nfft, axis=-1)) ** 2, axis=0)
    frequencies = np.fft.fftfreq(nfft, 1 / _GATE_RATE)
    near = np.flatnonzero(np.abs(frequencies) <= CARRIER_SEARCH_HZ + _GATE_RATE / nfft)
    peak = int(near[np.argmax(power[near])])
    left, middle, right = np.log(np.maximum(power[[(peak - 1) % nfft, peak, (peak + 1) % nfft]], 1e-30))
    curvature = left - 2 * middle + right
    correction = np.clip(0.5 * (left - right) / curvature, -0.5, 0.5) if curvature < 0 else 0
    return float(frequencies[peak] + correction * _GATE_RATE / nfft)


def _in_band(f: np.ndarray, power: np.ndarray, low: float, high: float) -> float:
    return float(power[..., (f >= low) & (f <= high)].sum() * (f[1] - f[0]))


def _digital_clock(windows: np.ndarray, rate: int) -> bool:
    votes = 0
    for window in windows:
        discriminator = core.fm_demod(window, rate)
        if fm.tone_share(discriminator, rate) < 0.8 and any(
            fm.clock_line(discriminator, rate, baud, 10) >= 12 for baud in (1200, 2400, 4800)
        ):
            votes += 1
    return votes > len(windows) // 2


def gate(iq: np.ndarray, rate: int, upper_hz: float, *, explicit: bool) -> Carrier | str:
    """Look for a persistent carrier and phase-aligned modulation in bounded windows."""
    size = round(_GATE_WINDOW_S * rate)
    starts = np.unique(np.linspace(0, len(iq) - size, _GATE_WINDOWS, dtype=int))
    wide = np.stack([iq[start : start + size] for start in starts])
    narrow = signal.resample_poly(wide, 1, rate // _GATE_RATE, axis=-1)
    offset = _carrier_peak(narrow)
    rotated = _mix(narrow, offset, _GATE_RATE)
    window = signal.windows.hann(rotated.shape[-1], sym=False)
    line = (rotated @ window.astype(np.float32)) / window.sum()
    aligned = rotated * np.exp(-1j * np.angle(line[:, None]))
    f, spectrum = signal.periodogram(aligned, _GATE_RATE, window=window, return_onesided=False)
    guard = (np.abs(f) >= 5100) & (np.abs(f) <= 5500)
    noise = float(np.median(np.mean(spectrum[:, guard], axis=1)))
    # A Hann window spreads the line over 1.5 bins of noise bandwidth.
    line_floor = max(0.25, 16 * noise * 1.5 / _GATE_WINDOW_S)
    carrier_power = float(np.median(np.abs(line) ** 2))
    if abs(offset) > CARRIER_SEARCH_HZ + 0.25 or carrier_power < line_floor:
        return "No steady AM carrier near the marked frequency."

    f_audio, real = signal.periodogram(aligned.real, _GATE_RATE, window=window)
    _, imag = signal.periodogram(aligned.imag, _GATE_RATE, window=window)
    real_power, imag_power = real.mean(axis=0), imag.mean(axis=0)
    in_phase = _in_band(f_audio, real_power, 30, upper_hz)
    quadrature = _in_band(f_audio, imag_power, 30, upper_hz)
    voice = _in_band(f_audio, real_power, VOICE_LOW_HZ, upper_hz)
    noise_band = max(noise * (upper_hz - 30), carrier_power * 1e-6)
    wide_power = float(np.median(np.mean(np.abs(wide) ** 2, axis=1)))
    # Wide IQ exposes frequency swings that can look like AM after channel filtering.
    off_carrier = wide_power > 2 * carrier_power + 12 * noise * _GATE_RATE
    if off_carrier and quadrature > 0.25 * in_phase and _digital_clock(wide, rate):
        return "A symbol clock was found in the key-up."
    f = np.fft.fftshift(f)
    spectrum = np.fft.fftshift(spectrum.mean(axis=0))
    positive = _in_band(f, spectrum, 30, upper_hz)
    negative = _in_band(f, spectrum, -upper_hz, -30)
    if max(positive, negative) > max(5 * min(positive, negative), 8 * noise_band):
        return "One sideband is much stronger than the other."
    if quadrature > max(0.5 * in_phase, 4 * noise_band):
        return "The modulation mostly changes phase, as in FM."
    margin = 4 if explicit else 8
    if in_phase < margin * noise_band:
        if wide_power > 1.35 * carrier_power + 12 * noise * _GATE_RATE:
            return "The key-up has energy away from the carrier but no clear AM modulation."
        if explicit:
            return Carrier(offset, noise, False, False)
        return "No AM modulation above the noise."
    radius = np.abs(wide)
    radius_span = np.percentile(radius, 90, axis=1) - np.percentile(radius, 10, axis=1)
    if float(np.max(radius_span)) < np.sqrt(in_phase):
        return "The signal level stays too steady for AM."
    if not off_carrier and quadrature > 0.25 * in_phase and _digital_clock(wide, rate):
        return "A symbol clock was found in the key-up."
    voice_present = voice >= margin * noise_band
    if not explicit and not voice_present:
        return "No voice-band AM modulation above the noise."
    return Carrier(offset, noise, True, voice_present)


def coherent(iq: np.ndarray, rate: int, offset: float, start: int, stop: int) -> tuple[np.ndarray, float, float]:
    """Refine the frequency from phase across blocks, then project onto the fitted carrier axis."""
    baseband = _mix(iq, offset, rate)
    size = round(0.04 * rate)
    count = (stop - start) // size
    means = baseband[start : start + count * size].reshape(count, size).mean(axis=1)
    times = (np.arange(count) - (count - 1) / 2) * (size / rate)
    residual = float(times @ np.unwrap(np.angle(means)) / (2 * np.pi * (times @ times)))
    offset += residual
    baseband = _mix(baseband, residual, rate)
    phasor = baseband[start:stop].mean(dtype=np.complex128)
    signed = (baseband * np.exp(-1j * np.angle(phasor))).real
    return signed, offset, float(abs(phasor))


def _band_filter(values: np.ndarray, rate: int, upper_hz: float, *, voice: bool) -> np.ndarray:
    transition = _LOWER_TRANSITION_HZ if voice else _UPPER_TRANSITION_HZ
    count, beta = signal.kaiserord(75, transition / (rate / 2))
    high = upper_hz + _UPPER_TRANSITION_HZ / 2
    cutoff = (VOICE_LOW_HZ - _LOWER_TRANSITION_HZ / 2, high) if voice else high
    taps = signal.firwin(count | 1, cutoff, fs=rate, window=("kaiser", beta), pass_zero=not voice)
    return signal.oaconvolve(values, taps.astype(values.dtype), mode="same")


def envelope(signed: np.ndarray, rate: int, upper_hz: float) -> np.ndarray:
    """Keep the signed channel envelope, including modulation below the voice band."""
    return _band_filter(signed, rate, upper_hz, voice=False)


def voice_audio(signed: np.ndarray, rate: int, upper_hz: float, start: int, stop: int) -> np.ndarray:
    """Filter with context, then return 16 kHz audio from the usable core."""
    filtered = _band_filter(signed, rate, upper_hz, voice=True)
    stride = rate // AUDIO_RATE
    # Keep source samples aligned to the first wanted sample during resampling.
    playback = signal.resample_poly(filtered[start % stride :], 1, stride)
    first = start // stride
    return playback[first : first + (stop - start + stride - 1) // stride]


def phase_reversals(signed: np.ndarray, margin: float) -> bool:
    """Require at least three distinct excursions, each lasting two samples or more."""
    below = signed < -margin
    pairs = below[1:] & below[:-1]
    return bool(np.count_nonzero(pairs[1:] & ~pairs[:-1]) + pairs[0] >= 3)


def spectrum(values: np.ndarray, rate: int) -> tuple[np.ndarray, np.ndarray]:
    return signal.welch(values, rate, nperseg=min(round(rate / 5), len(values)))


def spectrum_metrics(f: np.ndarray, power: np.ndarray, upper_hz: float) -> tuple[float, float | None]:
    low = (f >= 30) & (f < VOICE_LOW_HZ)
    voice = (f >= VOICE_LOW_HZ) & (f <= upper_hz)
    voice_total = float(power[voice].sum())
    low_total = float(power[low].sum())
    bandwidth = None
    if voice_total > 0:
        index = np.searchsorted(np.cumsum(power[voice]), 0.99 * voice_total)
        bandwidth = float(f[voice][index])
    return low_total / (low_total + voice_total), bandwidth
