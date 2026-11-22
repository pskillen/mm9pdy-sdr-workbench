"""Key-up-scope built-in: level, SNR, offset, deviation, RMS deviation, silence and clipping. See levels.md."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfiltfilt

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
VERSION = "1.0.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)

BAND_HZ = (300.0, 3_000.0)
TRIM_S = 0.2
TRIM_FRACTION = 0.2
SILENT_RMS_HZ = 10.0
CLIP_WARNING = 0.01
MAX_CORE_WINDOWS = 6_000  # 60 s: longer key-ups are measured over their first minute
SERIES_POINTS = 20_000
_PAD = 2048
UNITS = {
    "level_db": "dB",
    "snr_db": "dB",
    "offset_hz": "Hz",
    "offset_demod_hz": "Hz",
    "peak_dev_hz": "Hz",
    "rms_dev_audio_hz": "Hz",
    "clip_frac": "fraction",
    "length_s": "s",
}


def _centroid(audio: np.ndarray, bandwidth_hz: float) -> float | None:
    """Power centroid within +/- bandwidth/2 of the strongest spectral peak, from an averaged periodogram."""
    nfft = 4096
    while nfft > 256 and nfft > len(audio):
        nfft //= 2
    if len(audio) < nfft or nfft < 256:
        return None
    count = max(1, min(400, (len(audio) - nfft) // (nfft // 2) + 1))
    starts = np.linspace(0, len(audio) - nfft, count).astype(int)
    window = np.hanning(nfft).astype(np.float32)
    psd = np.zeros(nfft, np.float64)
    for start in starts:
        spectrum = np.fft.fft(audio[start : start + nfft] * window)
        psd += spectrum.real.astype(np.float64) ** 2 + spectrum.imag.astype(np.float64) ** 2
    freqs = np.fft.fftfreq(nfft, 1 / AUDIO_RATE)
    smooth = np.convolve(np.concatenate([psd[-10:], psd, psd[:10]]), np.ones(21) / 21, mode="valid")
    peak = freqs[int(np.argmax(smooth))]
    near = (np.abs(freqs - peak) <= bandwidth_hz / 2) & (np.abs(freqs) <= 20_000.0)
    weights = psd[near]
    return float((freqs[near] * weights).sum() / weights.sum())


def run(
    det: Detection,
    keyup: KeyUp,
    iq_path: Path,
    *,
    bandwidth_hz: float = 12_500.0,
    silent_rms_hz: float = SILENT_RMS_HZ,
) -> dict:
    rate = det.sample_rate
    _, down = ratio(rate)
    win = window_raw(rate)
    seg_start, seg_end = det.segments[keyup.segment]
    nwin_seg = len(det.power[keyup.segment])
    notes: list[str] = []
    w0 = keyup.w0
    w1 = keyup.w1
    if w1 - w0 > MAX_CORE_WINDOWS:
        w1 = w0 + MAX_CORE_WINDOWS
        notes.append("Key-up longer than 60 s: deviation and offset are measured over its first 60 s.")
    lo_w = max(0, w0 - CONTEXT_WINDOWS)
    hi_w = min(nwin_seg, w1 + CONTEXT_WINDOWS)
    first, last = seg_start + lo_w * win, seg_start + hi_w * win
    pad = -(-_PAD // down) * down
    read_start = max(seg_start, first - pad)
    read_stop = min(seg_end, last + pad)
    mm = np.memmap(iq_path, dtype=np.uint8, mode="r", offset=2 * read_start, shape=(2 * (read_stop - read_start),))
    try:
        audio = to_audio(mm, read_start, rate, offset_hz=det.offset_hz, lo=first, hi=last)
    finally:
        del mm
    a0 = (w0 - lo_w) * WINDOW_AUDIO
    a1 = a0 + (w1 - w0) * WINDOW_AUDIO
    freq = core.fm_demod(audio, AUDIO_RATE).astype(np.float64)
    core_f = freq[a0 : a1 - 1]
    offset_demod = float(np.median(core_f))
    dev = freq - offset_demod
    core_dev = dev[a0 : a1 - 1]
    peak = float(np.percentile(np.abs(core_dev), 99))
    trim = min(int(TRIM_S * AUDIO_RATE), int(TRIM_FRACTION * len(core_dev)))
    sos = butter(4, BAND_HZ, btype="bandpass", fs=AUDIO_RATE, output="sos")
    band = sosfiltfilt(sos, dev)[a0 + trim : a1 - 1 - trim]
    rms = float(np.sqrt(np.mean(band**2))) if len(band) else None
    centroid = _centroid(audio[a0:a1], bandwidth_hz)
    offset = offset_demod if centroid is None else centroid
    power = det.power[keyup.segment][w0:w1]
    level = float(10 * np.log10(power.mean() / det.floor))
    t_start = seg_start / rate + w0 * 0.01
    t_end = seg_start / rate + w1 * 0.01
    snr_t0, snr_y = det.snr_between(keyup.segment, t_start, t_end)
    clip = float(det.clip[keyup.segment][w0:w1].mean())
    silent = None if rms is None else bool(rms < silent_rms_hz)
    if rms is None:
        notes.append("Key-up too short to measure RMS deviation.")
    if clip > CLIP_WARNING:
        notes.append(f"{clip * 100:.1f} % of samples clipped: lower the gain.")
    block = max(48, math.ceil(len(core_dev) / SERIES_POINTS))
    nblocks = len(core_dev) // block
    deviation = core_dev[: nblocks * block].reshape(nblocks, block).mean(axis=1) if nblocks else np.zeros(0)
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
                np.round(deviation, 1).tolist(),
                zones=[{"lo": -100, "hi": 100, "label": "dead carrier"}],
            ),
            make_series("snr", "dB", round(snr_t0, 4), det.snr_dt(), snr_y),
        ],
        notes=notes,
    )
