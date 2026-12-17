"""Key-up-scope built-in: level, SNR, offset, deviation, RMS deviation, silence and clipping. See levels.md.

The measurement streams the key-up (plus 200 ms of context either side) in chunks of at most about 1 M input
samples, in two passes: the first finds the median offset (from a histogram), the spectrum centroid and the 0.5 ms
power envelope, the second measures the deviation against that offset. A TDMA key-up (DMR: 27.5 ms on, 32.5 ms off)
needs one extra pass for the offset, because the median must come from the bursts only. Memory therefore does not
depend on the key-up's length (the envelope is one float per 0.5 ms).
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from scipy.ndimage import binary_erosion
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
from workbench.dsp import core, fm

NAME = "levels"
VERSION = "1.3.0"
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
_ENV_BLOCK = 24  # audio samples in one 0.5 ms envelope block
_ENV_ERODE = 3  # blocks (1.5 ms) trimmed from each side of a burst: the PA ramp
_ENV_BLOCK_MS = 0.5
_ENV_SPREAD_DB = 25.0  # 5th-95th percentile spread above which the envelope can be bursty (real DMR: about 50 dB)
_ENV_FLOOR_DB = 60.0  # the dB trace is floored this far under its 95th percentile
_ENV_MIN_GAPS = 2  # off-runs a bursty key-up must have
_TDMA_ON_MS = (22.0, 33.0)  # median burst length (DMR: 27.5 ms plus the ramps)
_TDMA_OFF_MS = (26.0, 38.0)  # median gap length (DMR: 32.5 ms minus the ramps)
_TDMA_JITTER_MS = 4.0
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
    "level_db": value(
        "dB", "Mean power over the key-up (over the bursts only on a TDMA key-up) against the capture's noise floor."
    ),
    "on_air_share": value(
        "fraction",
        "Share of the key-up with the carrier on: 1 for a continuous key-up, about 0.48 for DMR TDMA bursts (the bursts plus their ramps).",
    ),
    "snr_db": value("dB", "Median SNR over the key-up: in-channel power against the 15-25 kHz side bins."),
    "offset_hz": value(
        "Hz",
        "Carrier offset from the channel centre: the power centroid of the key-up's spectrum (the plain offset when too short for one).",
    ),
    "offset_demod_hz": value(
        "Hz",
        "Median of the demodulated frequency over the key-up (over the bursts only on a TDMA key-up): the plain offset.",
    ),
    "peak_dev_hz": value(
        "Hz",
        "Peak deviation: 99th percentile of the demodulated frequency about the median offset (over the bursts only on a TDMA key-up).",
    ),
    "rms_dev_audio_hz": value(
        "Hz",
        "RMS deviation of the audio, band-passed 300 Hz to 3 kHz, trimmed at each end by 200 ms or 20 % of the key-up, whichever is less (over the bursts only on a TDMA key-up).",
    ),
    "silent": value(
        None,
        "True when audio is below the RMS limit or indistinguishable from receiver noise on a steady carrier.",
    ),
    "clip_frac": value("fraction", "Share of raw samples at full scale during the key-up (over 0.01 raises a note)."),
    "length_s": value("s", "Duration of the key-up."),
}
UNITS = units(VALUES)


def _bins(values: np.ndarray, offset: float) -> np.ndarray:
    index = np.floor((values + offset) * _HIST_SCALE).astype(np.int64)
    return np.clip(index, 0, 2 * _HIST_RANGE * _HIST_SCALE)


def _block_power(audio: np.ndarray) -> np.ndarray:
    """Mean |x|^2 of each 0.5 ms block of `audio` (the last block may be short)."""
    power = audio.real.astype(np.float64) ** 2 + audio.imag.astype(np.float64) ** 2
    whole = len(power) // _ENV_BLOCK * _ENV_BLOCK
    out = power[:whole].reshape(-1, _ENV_BLOCK).mean(axis=1)
    if whole < len(power):
        out = np.append(out, power[whole:].mean())
    return out


def _tdma_runs(inside: np.ndarray) -> bool:
    """True when the on/off runs of `inside` look like DMR: bursts near 27.5 ms on and gaps near 32.5 ms off, each
    run within 4 ms of its kind's median (at least 90 % of them). The first and last on-runs may be cut short."""
    on_at = np.flatnonzero(inside)
    if not len(on_at):
        return False
    span = inside[on_at[0] : on_at[-1] + 1].astype(np.int8)
    edges = np.flatnonzero(np.diff(span)) + 1
    lengths = np.diff(np.r_[0, edges, len(span)]) * _ENV_BLOCK_MS  # on, off, on, ..., on
    ons, offs = lengths[2:-1:2], lengths[1::2]  # interior on-runs and every off-run
    if len(offs) < _ENV_MIN_GAPS or not len(ons):
        return False
    on_med, off_med = float(np.median(ons)), float(np.median(offs))
    if not (_TDMA_ON_MS[0] <= on_med <= _TDMA_ON_MS[1] and _TDMA_OFF_MS[0] <= off_med <= _TDMA_OFF_MS[1]):
        return False
    steady = np.count_nonzero(np.abs(ons - on_med) <= _TDMA_JITTER_MS) + np.count_nonzero(
        np.abs(offs - off_med) <= _TDMA_JITTER_MS
    )
    return steady >= 0.9 * (len(ons) + len(offs))


def _burst_mask(env: np.ndarray, b0: int, b1: int) -> tuple[np.ndarray | None, float]:
    """(measurement mask over the envelope blocks, on-air share of blocks b0..b1).

    The block power in dB is floored 60 dB under its 95th percentile (noise-free gaps must not drag the threshold
    down). The threshold sits halfway between the 5th and 95th percentiles and is used only when they are more than
    25 dB apart and the on and off runs look like DMR TDMA (see `_tdma_runs`): dropouts, fading and AM on a
    continuous carrier are not masked. The mask is the on-air blocks eroded by 1.5 ms each side. None means
    continuous: no gating.
    """
    if b1 <= b0:
        return None, 1.0
    db = 10 * np.log10(np.maximum(env, 1e-30))
    lo, hi = np.percentile(db[b0:b1], [5, 95])
    db = np.maximum(db, hi - _ENV_FLOOR_DB)
    lo = max(lo, hi - _ENV_FLOOR_DB)
    if hi - lo <= _ENV_SPREAD_DB:
        return None, 1.0
    on = db >= (lo + hi) / 2
    inside = on[b0:b1]
    if not _tdma_runs(inside):
        return None, 1.0
    mask = binary_erosion(on, structure=np.ones(2 * _ENV_ERODE + 1, bool), border_value=1)
    if not mask[b0:b1].any():
        return None, 1.0
    return mask, float(inside.mean())


def _sample_mask(mask: np.ndarray, start: int, count: int) -> np.ndarray:
    """The envelope mask at audio samples [start, start + count) of the span."""
    return mask[np.minimum(np.arange(start, start + count) // _ENV_BLOCK, len(mask) - 1)]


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
        # A strong FM sideband is a poor centre. Start at the tuned frequency
        # and re-centre the same bandwidth on its power centroid.
        centre = 0.0
        for _ in range(4):
            near = (np.abs(freqs - centre) <= bandwidth_hz / 2) & (np.abs(freqs) <= 20_000.0)
            weights = self.psd[near]
            if not weights.sum():
                return None
            previous = centre
            centre = float((freqs[near] * weights).sum() / weights.sum())
            if abs(centre - previous) < 1:
                break
        return centre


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
        envelope: list[np.ndarray] = []
        for g0, audio, freq, first in _chunks(det, keyup, mm, lo_w, hi_w):
            envelope.append(_block_power(audio))
            i0, i1 = max(a0, g0) - g0, min(a1 - 1, g0 + len(freq)) - g0
            if i1 > i0:
                counts += np.bincount(_bins(freq[i0:i1], _HIST_RANGE), minlength=len(counts))
            s0, s1 = max(a0, first) - first, min(a1, first + len(audio)) - first
            if progress is not None:
                progress(0.5 * (first + len(audio)) / span)
            if s1 > s0:
                psd.add(audio[s0:s1])
        env = np.concatenate(envelope)
        del envelope
        b0, b1 = a0 // _ENV_BLOCK, -(-a1 // _ENV_BLOCK)
        mask, on_air = _burst_mask(env, b0, b1)
        if mask is not None:  # TDMA: the median offset comes from the bursts only
            counts = np.zeros_like(counts)
            for g0, _audio, freq, _first in _chunks(det, keyup, mm, lo_w, hi_w):
                i0, i1 = max(a0, g0) - g0, min(a1 - 1, g0 + len(freq)) - g0
                if i1 > i0:
                    keep = _sample_mask(mask, g0 + i0, i1 - i0)
                    counts += np.bincount(_bins(freq[i0:i1][keep], _HIST_RANGE), minlength=len(counts))
        offset_demod = _quantile(counts, 0.5, _HIST_RANGE)
        centroid = psd.centroid(bandwidth_hz)

        # Pass 2: deviation against the median offset.
        sos = butter(4, BAND_HZ, btype="bandpass", fs=AUDIO_RATE, output="sos")
        zi = np.zeros((sos.shape[0], 2))
        dev_counts = np.zeros(_HIST_RANGE * 2 * _HIST_SCALE + 1, np.int64)
        squares, measured = 0.0, 0
        guard_energy = 0.0
        block = 48 * max(1, math.ceil(pairs / SERIES_POINTS / 48))
        leftover = np.zeros(0)
        series: list[float] = []
        for g0, _audio, freq, _first in _chunks(det, keyup, mm, lo_w, hi_w):
            dev = freq - offset_demod
            band, zi = sosfilt(sos, dev, zi=zi)
            i0, i1 = max(a0, g0) - g0, min(a1 - 1, g0 + len(freq)) - g0
            if i1 > i0:
                inside = dev[i0:i1]
                keep = None if mask is None else _sample_mask(mask, g0 + i0, i1 - i0)
                gated = inside if keep is None else inside[keep]
                dev_counts += np.bincount(
                    np.clip(np.floor(np.abs(gated) * _HIST_SCALE).astype(np.int64), 0, len(dev_counts) - 1),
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
                kept = band[r0:r1] if mask is None else band[r0:r1][_sample_mask(mask, g0 + r0, r1 - r0)]
                squares += float(np.sum(kept**2))
                measured += len(kept)
                if mask is None and r1 - r0 >= 256:
                    guard_energy += (r1 - r0) * fm.band_powers(dev[r0:r1])["guard"]
    finally:
        del mm
    peak = _quantile(dev_counts, 0.99, 0.0)
    rms = math.sqrt(squares / measured) if measured else None
    offset = offset_demod if centroid is None else centroid
    power = det.power[keyup.segment][w0:w1]
    level = float(10 * np.log10(power.mean() / det.floor))
    if mask is not None:  # mean power of the bursts against the mean over the whole key-up
        blocks = np.arange(b0, b1)
        level += float(10 * np.log10(env[blocks][mask[blocks]].mean() / env[blocks].mean()))
    t_start = det.segments[keyup.segment][0] / rate + w0 * 0.01
    t_end = det.segments[keyup.segment][0] / rate + w1 * 0.01
    snr_t0, snr_y = det.snr_between(keyup.segment, t_start, t_end)
    clip = float(det.clip[keyup.segment][w0:w1].mean())
    silent = None if rms is None else bool(rms < silent_rms_hz)
    if not silent and rms is not None and mask is None and snr_y and np.median(snr_y) >= 10:
        noise = math.sqrt(guard_energy / measured * fm.GUARD_TO_VOICE)
        if rms < 1.4 * noise:
            silent = True
            notes.append(f"Audio is indistinguishable from receiver noise (about {noise:.0f} Hz RMS).")
    if peak > bandwidth_hz / 2 or (snr_y and np.median(snr_y) < 25):
        notes.append("The raw deviation peak includes noise and gaps. Check the filtered FM peak for a steady carrier.")
    if rms is None:
        notes.append("Key-up too short to measure RMS deviation.")
    if mask is not None:
        notes.append(f"TDMA bursts: measured over the bursts only ({on_air * 100:.0f} % of the key-up is on air).")
    if clip > CLIP_WARNING:
        notes.append(f"{clip * 100:.1f} % of samples clipped: lower the gain.")
    return make_result(
        NAME,
        VERSION,
        SHA256,
        SCOPE,
        values={
            "level_db": round(level, 1),
            "on_air_share": round(on_air, 3),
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
