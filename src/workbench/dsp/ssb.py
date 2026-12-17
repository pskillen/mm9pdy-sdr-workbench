"""Gate and measure single-sideband signals on signed baseband frequencies."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import signal

from workbench.dsp import core, fm

DEFAULT_BW_HZ = 3000
MIN_BW_HZ = 1800
MAX_BW_HZ = 4500
VOICE_LOW_HZ = 300
AUDIO_RATE = 16_000
EDGE_S = 0.020
MIN_AUTO_S = 0.15
MIN_FIXED_S = 0.10
MAX_ANALYSED_S = 60

_DIAL_GUARD_HZ = 150
_TRANSITION_HZ = 150
_WIDE_NOISE_BW_HZ = 30_000  # KeyAudio's two-sided channel bandwidth
_GATE_WINDOW_S = 0.10
_GATE_WINDOWS = 7
_LINE_HALF_WIDTH_HZ = 20


@dataclass(frozen=True)
class Selection:
    sideband: str
    carrier_hz: float | None


@dataclass(frozen=True)
class Spectrum:
    frequencies: np.ndarray
    density: np.ndarray
    carrier_ratio: float | None
    suppression_ratio: float | None
    rf_width_hz: float | None
    audio_edges_hz: tuple[float, float] | None
    filter_limited: bool


def _periodograms(windows: np.ndarray, rate: int) -> tuple[np.ndarray, np.ndarray]:
    f, density = signal.periodogram(windows, rate, "hann", detrend=False, return_onesided=False)
    return np.fft.fftshift(f), np.fft.fftshift(density, axes=-1)


def _noise_density(f: np.ndarray, density: np.ndarray) -> float:
    guard = (np.abs(f) >= 7500) & (np.abs(f) <= 12_000)
    return float(np.median(density[..., guard]) / np.log(2))


def _bands(f: np.ndarray, upper_hz: float) -> tuple[np.ndarray, np.ndarray]:
    return (f >= VOICE_LOW_HZ) & (f <= upper_hz), (f <= -VOICE_LOW_HZ) & (f >= -upper_hz)


def _line(f: np.ndarray, density: np.ndarray, band: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    peaks = f[band][np.argmax(density[:, band], axis=1)]
    return peaks, np.abs(f - peaks[:, None]) <= _LINE_HALF_WIDTH_HZ


def _persistent_carrier(f: np.ndarray, density: np.ndarray, noise: float) -> float | None:
    guard = np.abs(f) <= _DIAL_GUARD_HZ
    peaks, lines = _line(f, density, guard)
    center = float(np.median(peaks))
    line_power = (density * lines).sum(axis=1)
    surrounding = (density * (~lines & guard)).sum(axis=1) / (guard & ~lines).sum(axis=1)
    resolved = (np.abs(peaks - center) <= f[1] - f[0]) & (line_power > np.maximum(20 * noise, 12 * surrounding))
    if np.count_nonzero(resolved) > len(density) // 2:
        return float(np.median(peaks[resolved]))
    return None


def _am_evidence(windows: np.ndarray, f: np.ndarray, density: np.ndarray, rate: int, upper_hz: float) -> bool:
    # Test symmetry about the signal's own carrier, including mistuned AM.
    peaks, lines = _line(f, density, np.abs(f) <= upper_hz + VOICE_LOW_HZ)
    fractions = (density * lines).sum(axis=1) / density.sum(axis=1)
    votes = 0
    t = np.arange(windows.shape[1]) / rate
    taper = signal.windows.hann(len(t), sym=False)
    step = f[1] - f[0]
    for window, psd, peak, fraction in zip(windows, density, peaks, fractions, strict=True):
        if fraction < 0.25:
            continue
        # Refine the strongest RF line using the log spectrum before projecting its sidebands.
        index = np.searchsorted(f, peak)
        left, middle, right = np.log(np.maximum(psd[index - 1 : index + 2], 1e-20))
        curvature = left - 2 * middle + right
        shift = np.clip(0.5 * (left - right) / curvature, -0.5, 0.5) if curvature < 0 else 0
        mixed = window * np.exp(-2j * np.pi * (peak + shift * step) * t)
        carrier = mixed @ taper / taper.sum()
        aligned = (mixed - carrier) * np.exp(-1j * np.angle(carrier))
        relative_f, psd = _periodograms(aligned[None, :], rate)
        positive, negative = _bands(relative_f, upper_hz)
        pos, neg = psd[0, positive].sum(), psd[0, negative].sum()
        audio_f, power = signal.periodogram(aligned.imag, rate, "hann", detrend=False)
        quadrature = power[(audio_f >= VOICE_LOW_HZ) & (audio_f <= upper_hz)].sum() * step
        bilateral_power = (pos + neg) * step
        if min(pos, neg) > 0.4 * max(pos, neg) and bilateral_power > 0.003 * abs(carrier) ** 2:
            votes += quadrature < 0.15 * bilateral_power
    return votes > len(windows) // 2


def _constant_envelope(windows: np.ndarray, rate: int, noise: float) -> bool:
    # Inspect the stronger 5 ms blocks to separate burst interiors from ramps and quiet periods.
    size = rate // 200
    power = np.abs(windows.reshape(-1, size)) ** 2
    mean = power.mean(axis=1)
    noise_power = noise * _WIDE_NOISE_BW_HZ
    hot = mean >= max(0.65 * float(np.percentile(mean, 80)), 3 * noise_power)
    if not np.any(hot):
        return False
    corrected = np.maximum(mean[hot] - noise_power, 0)
    expected_variance = noise_power * (2 * corrected + noise_power)
    steady = power[hot].var(axis=1) <= 1.5 * expected_variance + 0.002 * corrected**2
    return np.count_nonzero(steady) >= 0.7 * len(steady)


def _symbol_clock(windows: np.ndarray, rate: int) -> bool:
    votes = 0
    for window in windows:
        discriminator = core.fm_demod(window, rate)
        if fm.tone_share(discriminator, rate) < 0.8 and any(
            fm.clock_line(discriminator, rate, baud, 10) >= 12 for baud in (1200, 2400, 4800)
        ):
            votes += 1
    return votes > len(windows) // 2


def gate(iq: np.ndarray, rate: int, upper_hz: float, *, explicit: bool, sideband: str) -> Selection | str:
    """Check signed sidebands and wide-channel evidence in representative 100 ms windows."""
    size = round(_GATE_WINDOW_S * rate)
    starts = np.unique(np.linspace(0, len(iq) - size, _GATE_WINDOWS, dtype=int))
    windows = np.stack([iq[start : start + size] for start in starts])
    f, density = _periodograms(windows, rate)
    noise = _noise_density(f, density)
    bands = _bands(f, upper_hz)
    totals = np.stack([density[:, band].sum(axis=1) for band in bands], axis=1)
    floor = noise * np.count_nonzero(bands[0])
    above_noise = totals > max((4 if explicit else 8) * floor, 0.03 / (f[1] - f[0]))
    active = np.any(above_noise, axis=1)
    if not np.any(active):
        return "No usable SSB audio above the noise."

    fixed = explicit and sideband != "auto"
    plus, minus = np.maximum(totals[active] - floor, 0).T
    if fixed:
        selected = int(sideband == "lsb")
        wanted, mirror = (plus, minus) if selected == 0 else (minus, plus)
        other_dominates = (mirror > 10 ** (8 / 10) * wanted).mean() >= 2 / 3
        if not np.any(above_noise[:, selected]) or other_dominates:
            return f"The signal is on the other sideband. The request was for {sideband.upper()}."
    else:
        margin = 10 ** ((5 if explicit else 8) / 10)
        dominance = np.array([plus > margin * minus, minus > margin * plus])
        selected = int(dominance[1].sum() > dominance[0].sum())
        if dominance[selected].mean() < 2 / 3 or dominance[1 - selected].any():
            return "Neither sideband is consistently stronger."

    density, windows = density[active], windows[active]
    if _am_evidence(windows, f, density, rate, upper_hz):
        return "A carrier has matching modulation on both sides, as in AM."

    wanted = bands[selected]
    peaks, lines = _line(f, density, wanted)
    line_power = (density * lines * wanted).sum(axis=1)
    remaining = totals[active, selected] - line_power
    diverse = remaining > np.maximum(0.10 * totals[active, selected], 4 * floor)
    if not fixed and not np.any(diverse):
        return "Only one spectral line is strong. Select a sideband explicitly to measure a test tone."

    wide_total = density.sum(axis=1)
    # A stable line can be an explicit test tone. A sequence of FSK tones cannot.
    wide_line = (density * lines).sum(axis=1)
    wide_floor = noise * _WIDE_NOISE_BW_HZ / (f[1] - f[0])
    pure_tone = np.all(np.abs(peaks - np.median(peaks)) <= f[1] - f[0]) and np.all(
        wide_total - wide_line <= 0.015 * wide_total + 1.4 * wide_floor
    )
    if not (fixed and pure_tone):
        if _constant_envelope(windows, rate, noise):
            return "The signal level stays too steady for SSB, as in FM or FSK."
        # In a fixed-sideband test, several continuous tones can beat at
        # the symbol rate. They keep their power in the same few bins.
        band = density[:, wanted]
        strongest = np.argsort(band.mean(axis=0))[-12:]
        stationary = np.all(band[:, strongest].sum(axis=1) > 0.98 * band.sum(axis=1))
        if not (fixed and stationary) and _symbol_clock(windows, rate):
            return "A symbol clock was found in the key-up."

    return Selection(("usb", "lsb")[selected], _persistent_carrier(f, density, noise))


def _resolved_power(density: np.ndarray, noise: float, step: float) -> float | None:
    excess = float(density.sum()) - noise * len(density)
    # Adjacent Hann bins are correlated. Keep a margin above the integrated noise estimate.
    if excess <= max(6 * noise * np.sqrt(len(density)), 0.1 * noise * len(density), 1e-12):
        return None
    return excess * step


def _occupied_edges(f: np.ndarray, power: np.ndarray) -> tuple[float, float] | None:
    cumulative = np.cumsum(power)
    if cumulative[-1] <= 0:
        return None
    low, high = np.searchsorted(cumulative, (0.005 * cumulative[-1], 0.995 * cumulative[-1]))
    return float(f[low]), float(f[high])


def measure_spectrum(iq: np.ndarray, rate: int, upper_hz: float, selection: Selection) -> Spectrum:
    """Measure signed RF power and occupied edges on the trimmed core."""
    size = min(round(0.20 * rate), len(iq))
    f, density = signal.welch(iq, rate, "hann", nperseg=size, detrend=False, return_onesided=False)
    f, density = np.fft.fftshift(f), np.fft.fftshift(density)
    # Welch averages change the median of white-noise power. Estimate its mean from the guard,
    # using the median of short frequency-band averages to resist a nearby narrow interferer.
    guard = density[(np.abs(f) >= 7500) & (np.abs(f) <= 12_000)]
    noise = float(np.median([block.mean() for block in np.array_split(guard, 16)]))
    step = f[1] - f[0]
    positive, negative = _bands(f, upper_hz)
    wanted, mirror = (positive, negative) if selection.sideband == "usb" else (negative, positive)
    carrier = np.zeros(len(f), dtype=bool)
    if selection.carrier_hz is not None:
        carrier = np.abs(f - selection.carrier_hz) <= _LINE_HALF_WIDTH_HZ + step
    wanted_power = _resolved_power(density[wanted], noise, step)
    mirror_power = _resolved_power(density[mirror], noise, step)
    carrier_power = _resolved_power(density[carrier], noise, step) if carrier.any() else None

    # Avoid accumulating the positive half of random noise across empty bins.
    averages = max(1, 2 * len(iq) // size - 1)
    signal_power = np.where(density > noise * (1 + 4 / np.sqrt(averages)), density - noise, 0)
    rf = wanted.copy()
    if mirror_power is not None:
        rf |= mirror
    if carrier_power is not None:
        rf |= carrier
    # Compare edge power with the resolved RF power. Exclude a resolved carrier from the lower edge check.
    upper_edge = np.abs(np.abs(f) - upper_hz) <= _TRANSITION_HZ
    lower_edge = (np.abs(np.abs(f) - VOICE_LOW_HZ) <= _TRANSITION_HZ) & ~carrier
    edge = upper_edge | lower_edge
    wanted_sign = f > 0 if selection.sideband == "usb" else f < 0
    rf_limited = signal_power[edge].sum() > 0.01 * signal_power[rf].sum()
    audio_limited = signal_power[edge & wanted_sign].sum() > 0.01 * signal_power[wanted].sum()
    rf_edges = None if rf_limited else _occupied_edges(f[rf], signal_power[rf])
    audio_order = slice(None) if selection.sideband == "usb" else slice(None, None, -1)
    audio_edges = None
    if not audio_limited:
        audio_edges = _occupied_edges(np.abs(f[wanted][audio_order]), signal_power[wanted][audio_order])
    return Spectrum(
        f,
        density,
        carrier_power / wanted_power if carrier_power and wanted_power else None,
        wanted_power / mirror_power if mirror_power and wanted_power else None,
        rf_edges[1] - rf_edges[0] if rf_edges is not None else None,
        audio_edges,
        bool(rf_limited or audio_limited),
    )


def wanted_band(iq: np.ndarray, rate: int, upper_hz: float, sideband: str, start: int, stop: int) -> np.ndarray:
    """Return only the selected complex sideband at 16 kHz, aligned to the measurement core."""
    stride = rate // AUDIO_RATE
    low_rate = signal.resample_poly(iq[start % stride :], 1, stride)
    width = upper_hz - VOICE_LOW_HZ
    center = (upper_hz + VOICE_LOW_HZ) / 2 * (1 if sideband == "usb" else -1)
    count, beta = signal.kaiserord(75, _TRANSITION_HZ / (AUDIO_RATE / 2))
    taps = signal.firwin(count | 1, width / 2 + _TRANSITION_HZ / 2, fs=AUDIO_RATE, window=("kaiser", beta))
    phase = (np.arange(len(taps)) - len(taps) // 2) * (2j * np.pi * center / AUDIO_RATE)
    filtered = signal.oaconvolve(low_rate, (taps * np.exp(phase)).astype(low_rate.dtype), mode="same")
    first = start // stride
    return filtered[first : first + (stop - start + stride - 1) // stride]
