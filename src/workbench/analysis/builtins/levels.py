"""Key-up-scope built-in: level, SNR, offset, deviation, RMS deviation, silence and clipping. See levels.md.

The measurement streams the key-up (plus 200 ms of context either side) in chunks of at most about 1 M input
samples, in two passes: the first finds the median offset (from a histogram) and the spectrum centroid, the second
measures the deviation against that offset. Memory therefore does not depend on the key-up's length.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfilt

from workbench.analysis.declare import option, units, value
from workbench.analysis.result import make_result, make_series, source_sha256
from workbench.analysis.stream import (
    AUDIO_RATE,
    CONTEXT_WINDOWS,
    WINDOW_AUDIO,
    Detection,
    KeyUp,
    ratio,
    to_audio,
    window_raw,
)
from workbench.dsp import core

NAME = "levels"
VERSION = "1.1.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)

BAND_HZ = (300.0, 3_000.0)
TRIM_S = 0.2
TRIM_FRACTION = 0.2
SILENT_RMS_HZ = 10.0
CLIP_WARNING = 0.01
SERIES_POINTS = 20_000
_PAD = 2048
_CHUNK_SAMPLES = 1_000_000
_HIST_SCALE = 10  # histogram bins per hertz
_HIST_RANGE = 25_000  # demodulated frequency is within +/-24 kHz at 48 kHz audio
_PSD_BLOCKS = 400
SUMMARY = "Measures each key-up: level, SNR, offset, peak and RMS deviation, silence and clipping."
OPTIONS = (
    option(
        "silent_rms_hz",
        "number",
        SILENT_RMS_HZ,
        "RMS deviation (Hz, 300 Hz to 3 kHz) under which a key-up is flagged silent: a carrier with no audio.",
    ),
    option(
        "bandwidth_hz",
        "number",
        12_500.0,
        "Channel width in Hz for the offset. Default: the frequency's own bandwidth_hz, or the key-up's bandwidth tag.",
    ),
)
VALUES = {
    "level_db": value("dB", "Mean power over the key-up against the capture's noise floor."),
    "snr_db": value("dB", "Median SNR over the key-up: in-channel power against the 15-25 kHz side bins."),
    "offset_hz": value(
        "Hz",
        "Carrier offset from the channel centre: the power centroid of the key-up's spectrum (the plain offset when too short for one).",
    ),
    "offset_demod_hz": value("Hz", "Median of the demodulated frequency over the key-up (the plain offset)."),
    "peak_dev_hz": value("Hz", "Peak deviation: 99th percentile of the demodulated frequency about the median offset."),
    "rms_dev_audio_hz": value(
        "Hz",
        "RMS deviation of the audio, band-passed 300 Hz to 3 kHz, trimmed at each end by 200 ms or 20 % of the key-up, whichever is less.",
    ),
    "silent": value(None, "True when the RMS deviation is under silent_rms_hz: a carrier with no audio."),
    "clip_frac": value("fraction", "Share of raw samples at full scale during the key-up (over 0.01 raises a note)."),
    "length_s": value("s", "Duration of the key-up."),
}
UNITS = units(VALUES)


def _bins(values: np.ndarray, offset: float) -> np.ndarray:
    index = np.floor((values + offset) * _HIST_SCALE).astype(np.int64)
    return np.clip(index, 0, 2 * _HIST_RANGE * _HIST_SCALE)


def _quantile(counts: np.ndarray, q: float, origin: float) -> float:
    """Quantile of a histogram of `_HIST_SCALE` bins per hertz, interpolated inside its bin."""
    cumulative = np.cumsum(counts)
    target = q * cumulative[-1]
    index = int(np.searchsorted(cumulative, target))
    before = cumulative[index - 1] if index else 0
    fraction = (target - before) / max(counts[index], 1)
    return (index + min(max(fraction, 0.0), 1.0)) / _HIST_SCALE - origin


class _Psd:
    """Averaged periodogram of up to `_PSD_BLOCKS` blocks spread over the key-up."""

    def __init__(self, samples: int):
        nfft = 4096
        while nfft > 256 and nfft > samples:
            nfft //= 2
        self.nfft = nfft if samples >= nfft else 0
        self.stride = max(1, math.ceil(samples / max(nfft, 1) / _PSD_BLOCKS))
        self.psd = np.zeros(nfft, np.float64)
        self.window = np.hanning(nfft).astype(np.float32)
        self.blocks = 0

    def add(self, audio: np.ndarray) -> None:
        if not self.nfft:
            return
        for start in range(0, len(audio) - self.nfft + 1, self.nfft * self.stride):
            spectrum = np.fft.fft(audio[start : start + self.nfft] * self.window)
            self.psd += spectrum.real.astype(np.float64) ** 2 + spectrum.imag.astype(np.float64) ** 2
            self.blocks += 1

    def centroid(self, bandwidth_hz: float) -> float | None:
        if not self.blocks:
            return None
        freqs = np.fft.fftfreq(self.nfft, 1 / AUDIO_RATE)
        smooth = np.convolve(np.concatenate([self.psd[-10:], self.psd, self.psd[:10]]), np.ones(21) / 21, mode="valid")
        peak = freqs[int(np.argmax(smooth))]
        near = (np.abs(freqs - peak) <= bandwidth_hz / 2) & (np.abs(freqs) <= 20_000.0)
        weights = self.psd[near]
        return float((freqs[near] * weights).sum() / weights.sum())


def _chunks(det: Detection, keyup: KeyUp, mm: np.ndarray, lo_w: int, hi_w: int):
    """Yield (index of the first demodulated pair, audio, demodulated frequency) over windows [lo_w, hi_w).

    Pair g is the frequency between audio samples g and g+1 (the span's own sample numbering). The last sample of
    each chunk is carried into the next, so no pair is lost at a seam.
    """
    rate = det.sample_rate
    seg_start, seg_end = det.segments[keyup.segment]
    win = window_raw(rate)
    _, down = ratio(rate)
    pad = -(-_PAD // down) * down
    step = max(1, _CHUNK_SAMPLES // win)
    carry = None
    for c0 in range(lo_w, hi_w, step):
        c1 = min(hi_w, c0 + step)
        lo, hi = seg_start + c0 * win, seg_start + c1 * win
        read_start, read_stop = max(seg_start, lo - pad), min(seg_end, hi + pad)
        audio = to_audio(mm[2 * read_start : 2 * read_stop], read_start, rate, det.offset_hz, lo, hi)
        first = (c0 - lo_w) * WINDOW_AUDIO
        joined = audio if carry is None else np.concatenate([carry, audio])
        yield first - (carry is not None), audio, core.fm_demod(joined, AUDIO_RATE).astype(np.float64), first
        carry = audio[-1:]


def run(
    det: Detection,
    keyup: KeyUp,
    iq_path: Path,
    *,
    bandwidth_hz: float = 12_500.0,
    silent_rms_hz: float = SILENT_RMS_HZ,
    progress=None,
) -> dict:
    rate = det.sample_rate
    nwin_seg = len(det.power[keyup.segment])
    notes: list[str] = []
    w0, w1 = keyup.w0, keyup.w1
    lo_w, hi_w = max(0, w0 - CONTEXT_WINDOWS), min(nwin_seg, w1 + CONTEXT_WINDOWS)
    a0 = (w0 - lo_w) * WINDOW_AUDIO
    a1 = a0 + (w1 - w0) * WINDOW_AUDIO
    pairs = a1 - 1 - a0  # demodulated pairs inside the key-up
    span = (hi_w - lo_w) * WINDOW_AUDIO
    trim = min(int(TRIM_S * AUDIO_RATE), int(TRIM_FRACTION * pairs))
    mm = np.memmap(iq_path, dtype=np.uint8, mode="r", shape=(2 * det.total_samples,))
    try:
        # Pass 1: median offset (histogram) and the spectrum for the centroid.
        counts = np.zeros(2 * _HIST_RANGE * _HIST_SCALE + 1, np.int64)
        psd = _Psd(a1 - a0)
        for g0, audio, freq, first in _chunks(det, keyup, mm, lo_w, hi_w):
            i0, i1 = max(a0, g0) - g0, min(a1 - 1, g0 + len(freq)) - g0
            if i1 > i0:
                counts += np.bincount(_bins(freq[i0:i1], _HIST_RANGE), minlength=len(counts))
            s0, s1 = max(a0, first) - first, min(a1, first + len(audio)) - first
            if progress is not None:
                progress(0.5 * (first + len(audio)) / span)
            if s1 > s0:
                psd.add(audio[s0:s1])
        offset_demod = _quantile(counts, 0.5, _HIST_RANGE)
        centroid = psd.centroid(bandwidth_hz)

        # Pass 2: deviation against the median offset.
        sos = butter(4, BAND_HZ, btype="bandpass", fs=AUDIO_RATE, output="sos")
        zi = np.zeros((sos.shape[0], 2))
        dev_counts = np.zeros(_HIST_RANGE * 2 * _HIST_SCALE + 1, np.int64)
        squares, measured = 0.0, 0
        block = 48 * max(1, math.ceil(pairs / SERIES_POINTS / 48))
        leftover = np.zeros(0)
        series: list[float] = []
        for g0, _audio, freq, _first in _chunks(det, keyup, mm, lo_w, hi_w):
            dev = freq - offset_demod
            band, zi = sosfilt(sos, dev, zi=zi)
            i0, i1 = max(a0, g0) - g0, min(a1 - 1, g0 + len(freq)) - g0
            if i1 > i0:
                inside = dev[i0:i1]
                dev_counts += np.bincount(
                    np.clip(np.floor(np.abs(inside) * _HIST_SCALE).astype(np.int64), 0, len(dev_counts) - 1),
                    minlength=len(dev_counts),
                )
                leftover = np.concatenate([leftover, inside])
                whole = len(leftover) // block * block
                if whole:
                    series.extend(leftover[:whole].reshape(-1, block).mean(axis=1).tolist())
                    leftover = leftover[whole:]
            if progress is not None:
                progress(0.5 + 0.5 * (_first + len(_audio)) / span)
            r0, r1 = max(a0 + trim, g0) - g0, min(a1 - 1 - trim, g0 + len(freq)) - g0
            if r1 > r0:
                squares += float(np.sum(band[r0:r1] ** 2))
                measured += r1 - r0
    finally:
        del mm
    peak = _quantile(dev_counts, 0.99, 0.0)
    rms = math.sqrt(squares / measured) if measured else None
    offset = offset_demod if centroid is None else centroid
    power = det.power[keyup.segment][w0:w1]
    level = float(10 * np.log10(power.mean() / det.floor))
    t_start = det.segments[keyup.segment][0] / rate + w0 * 0.01
    t_end = det.segments[keyup.segment][0] / rate + w1 * 0.01
    snr_t0, snr_y = det.snr_between(keyup.segment, t_start, t_end)
    clip = float(det.clip[keyup.segment][w0:w1].mean())
    silent = None if rms is None else bool(rms < silent_rms_hz)
    if rms is None:
        notes.append("Key-up too short to measure RMS deviation.")
    if clip > CLIP_WARNING:
        notes.append(f"{clip * 100:.1f} % of samples clipped: lower the gain.")
    return make_result(
        NAME,
        VERSION,
        SHA256,
        SCOPE,
        values={
            "level_db": round(level, 1),
            "snr_db": round(float(np.median(snr_y)), 1) if snr_y else None,
            "offset_hz": round(offset, 1),
            "offset_demod_hz": round(offset_demod, 1),
            "peak_dev_hz": round(peak, 1),
            "rms_dev_audio_hz": None if rms is None else round(rms, 2),
            "silent": silent,
            "clip_frac": round(clip, 4),
            "length_s": round(t_end - t_start, 3),
        },
        units=UNITS,
        series=[
            make_series(
                "deviation",
                "Hz",
                round(t_start, 4),
                block / AUDIO_RATE,
                np.round(series, 1).tolist(),
                zones=[{"lo": -100, "hi": 100, "label": "dead carrier"}],
            ),
            make_series("snr", "dB", round(snr_t0, 4), det.snr_dt(), snr_y),
        ],
        notes=notes,
    )
