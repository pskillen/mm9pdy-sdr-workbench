"""Streaming key-up detection over an `iq.u8` file.

The file is read through an `np.memmap` in gap-free chunks, so memory does not depend on the run length. Only the
small per-window series (10 ms power, 10 ms clip share, 20 ms SNR) are kept; the baseband never is.

Definitions match the bench prototype (`workbench.dsp.core.analyse`): baseband after a 15 kHz lowpass, power in 10 ms
windows, floor = 20th percentile of window power (see `_floor` for captures that are mostly on air), hot = floor +
`threshold_db`, hot runs with gaps under 6 windows
joined first, then kept when the joined span holds 5 or more hot windows (so a train of 27.5 ms TDMA bursts is one
key-up, and a lone spike is not). The audio rate is exactly 48 kHz (`scipy.signal.resample_poly`), not the prototype's integer
decimation.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy.fft import fft
from scipy.signal import resample_poly

from workbench.dsp import core

AUDIO_RATE = 48_000
WINDOW_S = 0.01
WINDOW_AUDIO = AUDIO_RATE // 100
MIN_RUN = 5
JOIN_GAP = 6
GAP_NOTICE_S = 1.0  # the recorder looks for missing samples once a second
CONTEXT_WINDOWS = 20
SNR_NFFT = 4096
QUIET_SNR_DB = 3.0  # a window this far above the capture's own noise-only SNR still holds no signal
QUIET_BASE_MAX_DB = 6.0  # the noise-only SNR baseline is never taken above this (an all-on-air capture has none)
CHANNEL_HALF_HZ = 6_250.0  # the SNR trace's signal band, against the 15 kHz baseband the power is taken over
BASEBAND_HALF_HZ = 15_000.0
QUIET_SHARE = 0.25  # below this share of quiet windows the 20th percentile may land on a transmission
MIN_QUIET = 10  # quiet windows (100 ms) needed to take the floor from them
MIN_SECONDS = 0.1
_MAX_CHUNK_SAMPLES = 1_000_000
_FILTER_PAD = 2048


def ratio(sample_rate: int) -> tuple[int, int]:
    """(up, down) that turn `sample_rate` into exactly 48 kHz."""
    fraction = Fraction(AUDIO_RATE, int(sample_rate))
    return fraction.numerator, fraction.denominator


def window_raw(sample_rate: int) -> int:
    """I/Q pairs in one 10 ms window."""
    return round(sample_rate * WINDOW_S)


def check_rate(sample_rate: int) -> None:
    """The 10 ms window must hold a whole number of input samples per resampler step."""
    _, down = ratio(sample_rate)
    if sample_rate < 50_000 or window_raw(sample_rate) % down or sample_rate % 100:
        raise ValueError(f"Sample rate {sample_rate} S/s is not supported by the analysis")


def gap_free_segments(total: int, sample_rate: int, gaps: Sequence[dict]) -> list[tuple[int, int]]:
    """Split [0, total) at the recorder's gaps. `at_s` is capture-clock time; the file holds no samples for the
    missing stretch, so its file position is the clock position minus everything missing up to and including it.

    The recorder notices a gap when it next checks the sample clock (once a second), so the real discontinuity lies
    somewhere in the `GAP_NOTICE_S` before the cut and cannot be recovered from the counters. `detect` therefore
    flags key-ups that end in that window as `near_gap`."""
    cuts = []
    missing = 0
    for gap in sorted(gaps, key=lambda g: g["at_s"]):
        missing += int(gap["missing_samples"])
        position = round(gap["at_s"] * sample_rate) - missing
        if 0 < position < total:
            cuts.append(position)
    edges = [0, *sorted(set(cuts)), total]
    return [(a, b) for a, b in itertools.pairwise(edges) if b > a]


@dataclass
class Chunk:
    segment: int
    seg_start: int
    seg_end: int
    start: int  # first core sample (absolute)
    stop: int  # end of the core (absolute, exclusive)
    raw: np.ndarray  # uint8 bytes for [read_start, read_stop), core plus overlap, clipped to the segment
    read_start: int


def iter_chunks(
    iq_path: Path,
    sample_rate: int,
    *,
    seconds: float = 5.0,
    overlap_samples: int = _FILTER_PAD + SNR_NFFT,
    upto_bytes: int | None = None,
    gaps: Sequence[dict] = (),
    span: tuple[int, int] | None = None,
) -> Iterator[Chunk]:
    """Yield core chunks of each gap-free segment with `overlap_samples` of context either side (clipped to the
    segment). Cores start on a multiple of the window, SNR hop and resampler step from the segment start."""
    check_rate(sample_rate)
    _, down = ratio(sample_rate)
    unit = math.lcm(down, window_raw(sample_rate), round(0.02 * sample_rate))
    nbytes = Path(iq_path).stat().st_size
    if upto_bytes is not None:
        nbytes = min(nbytes, upto_bytes)
    total = nbytes // 2
    if total == 0:
        return
    mm = np.memmap(iq_path, dtype=np.uint8, mode="r", shape=(total * 2,))
    target = max(1, int(min(seconds * sample_rate, _MAX_CHUNK_SAMPLES)) // unit) * unit
    overlap = -(-overlap_samples // unit) * unit
    for index, (seg_start, seg_end) in enumerate(gap_free_segments(total, sample_rate, gaps)):
        start, end = seg_start, seg_end
        if span is not None:
            lo, hi = max(seg_start, span[0]), min(seg_end, span[1])
            if lo >= hi:
                continue
            start = seg_start + (lo - seg_start) // target * target
            end = hi
        while start < end:
            stop = min(seg_end, start + target)
            read_start = max(seg_start, start - overlap)
            read_stop = min(seg_end, stop + overlap)
            yield Chunk(index, seg_start, seg_end, start, stop, mm[2 * read_start : 2 * read_stop], read_start)
            start = stop
    del mm


def to_audio(raw: np.ndarray, read_start: int, rate: int, offset_hz: float, lo: int, hi: int) -> np.ndarray:
    """Complex baseband at exactly 48 kHz for absolute samples [lo, hi).

    `raw` holds bytes from `read_start` onward with context around [lo, hi). `lo - read_start` and `hi - lo` must
    be multiples of the resampler step except at the end of data, so output sample k sits at input lo + k*down/up.
    """
    up, down = ratio(rate)
    x = core._complex_from(raw, read_start, rate, offset_hz)
    x = np.convolve(x, core.lowpass(15_000.0, rate), mode="same")
    y = resample_poly(x, up, down).astype(np.complex64)
    first = (lo - read_start) * up // down
    count = -(-(hi - lo) * up // down)
    return y[first : first + count]


def _runs_with_gap_join(hot: np.ndarray, gap: int = JOIN_GAP, minimum: int = MIN_RUN) -> list[tuple[int, int]]:
    """Join hot runs less than JOIN_GAP windows apart, then keep spans with at least MIN_RUN hot windows in total.

    Joining comes first because a DMR TDMA burst is only 2 to 3 windows long (27.5 ms on, 32.5 ms off): filtering
    short runs first would discard every burst. Counting hot windows (not span length) keeps isolated noise spikes
    that happen to sit close together from chaining into a key-up unless there are MIN_RUN of them.
    """
    merged = core._merge(core._runs(hot), gap=gap)
    return [(a, b) for a, b in merged if int(np.count_nonzero(hot[a:b])) >= minimum]


@dataclass
class KeyUp:
    n: int
    t0: float
    t1: float
    after_gap: bool
    segment: int
    w0: int  # first window within the segment
    w1: int
    near_gap: bool = False  # ends within GAP_NOTICE_S before a recorder gap: its end may be discontinuous

    @property
    def length_s(self) -> float:
        return self.t1 - self.t0


def window_keyup(
    n: int, segment: int, w0: int, w1: int, segments: Sequence[tuple[int, int]], sample_rate: int
) -> KeyUp:
    """Build a key-up on the segment's grid with the recorder's gap flags."""
    base = segments[segment][0] / sample_rate
    cut = segments[segment + 1][0] / sample_rate if segment + 1 < len(segments) else None
    t0, t1 = base + w0 * WINDOW_S, base + w1 * WINDOW_S
    near_gap = cut is not None and t1 > cut - GAP_NOTICE_S
    return KeyUp(n, t0, t1, segment > 0, segment, w0, w1, near_gap)


@dataclass
class Detection:
    sample_rate: int
    offset_hz: float
    threshold_db: float
    floor: float
    segments: list[tuple[int, int]]
    keyups: list[KeyUp]
    power: list[np.ndarray] = field(default_factory=list)  # linear, per segment, 10 ms windows
    clip: list[np.ndarray] = field(default_factory=list)  # share of clipped bytes, per segment and window
    snr: list[np.ndarray] = field(default_factory=list)  # dB, 20 ms steps, per segment
    channel_power: list[np.ndarray] = field(default_factory=list)  # dB in the channel, same 20 ms steps as `snr`
    total_samples: int = 0
    floor_from: str = "capture"  # "capture", "quiet" or "snr": see `_floor`
    quiet_base_db: float | None = None
    hot: list[np.ndarray] = field(default_factory=list)  # before joining runs, on each segment's power grid
    hot_w0: int = 0  # targeted evidence starts at the requested key-up, full evidence at segment start

    @property
    def floor_db(self) -> float:
        return float(10 * np.log10(self.floor))

    def seg_t0(self, segment: int) -> float:
        return self.segments[segment][0] / self.sample_rate

    def window_count(self, segment: int) -> int:
        start, stop = self.segments[segment]
        return (stop - start) // window_raw(self.sample_rate)

    def snr_dt(self) -> float:
        return round(0.02 * self.sample_rate) / self.sample_rate

    def snr_t0(self, segment: int) -> float:
        return self.seg_t0(segment) + SNR_NFFT / 2 / self.sample_rate

    def snr_between(self, segment: int, t0: float, t1: float) -> tuple[float, list[float]]:
        """(time of the first point, values) of the SNR trace between two times."""
        trace = self.snr[segment]
        dt = self.snr_dt()
        first = self.snr_t0(segment)
        i0 = max(0, int(np.floor((t0 - first) / dt)))
        i1 = min(len(trace), int(np.ceil((t1 - first) / dt)))
        return first + i0 * dt, (trace[i0:i1].tolist() if i1 > i0 else [])

    def hot_between(self, keyup: KeyUp, windows: int) -> np.ndarray:
        if not self.hot:
            return np.zeros(0, dtype=bool)
        first = keyup.w0 - self.hot_w0
        return self.hot[keyup.segment][first : first + min(windows, keyup.w1 - keyup.w0)]


def _wide_traces(chunk: Chunk, rate: int, offset: float, bws: Sequence[int], win: int) -> dict[int, np.ndarray]:
    """Upper quartile of the spectrum outside the narrow channel, per 10 ms.

    A swept chirp lights many bins in one window. A narrow carrier or a DC
    spike barely moves this statistic even if it dominates total power.
    """
    count = (chunk.stop - chunk.start) // win
    start = 2 * (chunk.start - chunk.read_start)
    raw = chunk.raw[start : start + 2 * count * win]
    samples = core._complex_from(raw, chunk.start, rate, offset).reshape(count, win)
    spectrum = fft(samples * np.hanning(win).astype(np.float32), axis=1)
    freq = np.abs(np.fft.fftfreq(win, 1 / rate))
    traces = {}
    for bw in bws:
        wings = np.abs(spectrum[:, (freq > BASEBAND_HALF_HZ) & (freq <= bw / 2)]) ** 2
        outside = np.abs(spectrum[:, (freq > 0.6 * bw) & (freq < 0.9 * bw)]) ** 2
        # A gain change or broadband noise lifts the adjacent band as well.
        traces[bw] = np.column_stack((np.percentile(wings, 75, axis=1), np.median(outside, axis=1)))
    return traces


def detect(
    iq_path: Path,
    sample_rate: int,
    offset_hz: float,
    *,
    threshold_db: float = 10.0,
    hang_s: float = 0.06,
    whole_capture: bool = False,
    min_windows: int = MIN_RUN,
    wide_bws: Sequence[int] = (),
    upto_bytes: int | None = None,
    gaps: Sequence[dict] = (),
    seconds: float = 5.0,
    progress: Callable[[float], None] | None = None,
) -> Detection:
    """Find the key-ups in one streaming pass. Raises ValueError for an empty or too short capture."""
    check_rate(sample_rate)
    nbytes = Path(iq_path).stat().st_size
    if upto_bytes is not None:
        nbytes = min(nbytes, upto_bytes)
    total = nbytes // 2
    if total < sample_rate * MIN_SECONDS:
        raise ValueError("Capture is empty or shorter than 0.1 s.")
    segments = gap_free_segments(total, sample_rate, gaps)
    power: list[list[np.ndarray]] = [[] for _ in segments]
    clip: list[list[np.ndarray]] = [[] for _ in segments]
    snr: list[list[np.ndarray]] = [[] for _ in segments]
    chan: list[list[np.ndarray]] = [[] for _ in segments]
    wide = {bw: [[] for _ in segments] for bw in wide_bws if 2 * bw <= sample_rate and not whole_capture}
    win = window_raw(sample_rate)
    hop = round(0.02 * sample_rate)
    for chunk in iter_chunks(iq_path, sample_rate, seconds=seconds, upto_bytes=upto_bytes, gaps=gaps):
        p, clipped, trace_snr, trace_power = _chunk_traces(chunk, sample_rate, offset_hz, win, hop)
        if wide:
            for bw, values in _wide_traces(chunk, sample_rate, offset_hz, tuple(wide), win).items():
                wide[bw][chunk.segment].append(values)
        power[chunk.segment].append(p)
        clip[chunk.segment].append(clipped)
        snr[chunk.segment].append(trace_snr)
        chan[chunk.segment].append(trace_power)
        if progress is not None:
            progress((chunk.stop) / total)
    empty = np.zeros(0)
    power_arrays = [np.concatenate(p) if p else empty for p in power]
    pooled = np.concatenate(power_arrays)
    if len(pooled) == 0:
        raise ValueError("Capture is empty or shorter than 0.1 s.")
    snr_arrays = [np.concatenate(s) if s else empty for s in snr]
    snr_t0 = SNR_NFFT / 2 / sample_rate
    snr_dt = hop / sample_rate
    window_snr = [_snr_per_window(len(p), s, snr_t0, snr_dt) for p, s in zip(power_arrays, snr_arrays, strict=True)]
    swept_windows = [np.zeros(len(p), dtype=bool) for p in power_arrays]
    for traces in wide.values():
        # Side bins are part of the swept signal. Use quiet times instead.
        arrays = [np.concatenate(t) if t else np.empty((0, 2)) for t in traces]
        baseline = max(float(np.percentile(np.concatenate(arrays)[:, 0], 5)), 1e-12)
        for hot, trace in zip(swept_windows, arrays, strict=True):
            wings, outside = trace.T
            swept = wings > baseline * 10 ** (threshold_db / 10)
            # In white noise the upper quartile is twice the median. Require
            # another 6 dB of separation for most of a candidate sweep.
            for start, stop in _runs_with_gap_join(swept, gap=2):
                if np.median((wings - 8 * outside)[start:stop]) > 0:
                    hot[start:stop] |= swept[start:stop]
    # Sweeps also contaminate the narrow detector's noise-reference bins.
    usable = ~np.concatenate(swept_windows)
    if usable.sum() < MIN_QUIET:
        usable[:] = True
    floor, floor_from, quiet_base = _floor(pooled[usable], np.concatenate(window_snr)[usable])
    hot_windows = [
        swept | _hot_windows(p, s, floor, floor_from, quiet_base, threshold_db)
        for swept, p, s in zip(swept_windows, power_arrays, window_snr, strict=True)
    ]
    keyups = group_windows(
        hot_windows, segments, sample_rate, hang_s=hang_s, whole_capture=whole_capture, min_windows=min_windows
    )
    return Detection(
        sample_rate,
        offset_hz,
        threshold_db,
        floor,
        segments,
        keyups,
        power_arrays,
        [np.concatenate(c) if c else empty for c in clip],
        snr_arrays,
        total_samples=total,
        channel_power=[np.concatenate(c) if c else empty for c in chan],
        floor_from=floor_from,
        quiet_base_db=quiet_base,
        hot=hot_windows,
    )


def group_windows(hot_windows, segments, sample_rate, *, hang_s, whole_capture, min_windows):
    """Same inexpensive grouping pass for the preview and the analysis worker."""
    keyups: list[KeyUp] = []
    for index, hot in enumerate(hot_windows):
        spans = (
            [(0, len(hot))]
            if whole_capture and len(hot)
            else _runs_with_gap_join(hot, gap=math.ceil(hang_s / WINDOW_S - 1e-9), minimum=min_windows)
        )
        for w0, w1 in spans:
            keyups.append(window_keyup(len(keyups) + 1, index, int(w0), int(w1), segments, sample_rate))
    return keyups


def _chunk_traces(chunk: Chunk, sample_rate: int, offset_hz: float, win: int, hop: int) -> tuple[np.ndarray, ...]:
    audio = to_audio(chunk.raw, chunk.read_start, sample_rate, offset_hz, chunk.start, chunk.stop)
    nwin = min(len(audio) // WINDOW_AUDIO, (chunk.stop - chunk.start) // win)
    power = (np.abs(audio[: nwin * WINDOW_AUDIO]) ** 2).reshape(nwin, WINDOW_AUDIO).astype(np.float64).mean(axis=1)
    offset = 2 * (chunk.start - chunk.read_start)
    core_bytes = chunk.raw[offset : offset + 2 * nwin * win]
    clipped = ((core_bytes == 0) | (core_bytes == 255)).reshape(nwin, 2 * win).sum(axis=1) / (2 * win)
    stop = min(chunk.stop + SNR_NFFT, chunk.seg_end)
    trace = core.snr_trace(chunk.raw[offset : 2 * (stop - chunk.read_start)], sample_rate, offset_hz)
    keep = -(-(chunk.stop - chunk.start) // hop)
    return (
        power,
        clipped,
        np.asarray(trace["snr_db"][:keep], np.float64),
        np.asarray(trace["power_db"][:keep], np.float64),
    )


def keyup_detection(
    iq: Path,
    rate: int,
    offset_hz: float,
    gaps: Sequence[dict],
    keyup: KeyUp,
    floor: float | None,
    threshold_db: float,
    *,
    measure_levels: bool,
    candidate_windows: int = 0,
    floor_from: str | None = None,
    quiet_base_db: float | None = None,
) -> Detection:
    """Restore one key-up's grid, with optional Levels traces and bounded candidate evidence."""
    win, hop = window_raw(rate), round(0.02 * rate)
    total = iq.stat().st_size // 2
    segments = gap_free_segments(total, rate, gaps)
    start, stop = segments[keyup.segment]
    det = Detection(
        rate,
        offset_hz,
        threshold_db,
        floor if floor is not None else 1.0,
        segments,
        [keyup],
        total_samples=total,
        floor_from=floor_from or "capture",
        quiet_base_db=quiet_base_db,
    )
    if measure_levels:
        size = (stop - start) // win
        det.power = [np.zeros(0) for _ in segments]
        det.clip = [np.zeros(0) for _ in segments]
        det.snr = [np.zeros(0) for _ in segments]
        det.power[keyup.segment] = np.zeros(size)
        det.clip[keyup.segment] = np.zeros(size)
        snr_size = max(0, (stop - start - SNR_NFFT) // hop + 1)
        det.snr[keyup.segment] = np.zeros(snr_size)
        lo = max(start, start + keyup.w0 * win - SNR_NFFT - hop)
        hi = min(stop, start + keyup.w1 * win + hop)
        for chunk in iter_chunks(iq, rate, gaps=gaps, span=(lo, hi)):
            p, clip, snr, _ = _chunk_traces(chunk, rate, offset_hz, win, hop)
            w = (chunk.start - start) // win
            j = (chunk.start - start) // hop
            det.power[keyup.segment][w : w + len(p)] = p
            det.clip[keyup.segment][w : w + len(clip)] = clip
            det.snr[keyup.segment][j : j + len(snr)] = snr
    nwin = min(candidate_windows, keyup.w1 - keyup.w0)
    if nwin > 0:
        power, snr = _candidate_traces(iq, det, gaps, keyup, nwin)
        if floor is None or floor_from is None or (floor_from == "snr" and quiet_base_db is None):
            local_floor, local_source, local_baseline = _floor(power, snr)
            det.floor_from = floor_from or local_source
            if quiet_base_db is None:
                det.quiet_base_db = local_baseline
            if floor is None:
                det.floor = local_floor
        det.hot = [np.zeros(0, dtype=bool) for _ in segments]
        det.hot[keyup.segment] = _hot_windows(power, snr, det.floor, det.floor_from, det.quiet_base_db, threshold_db)
        det.hot_w0 = keyup.w0
    return det


def _candidate_traces(
    iq: Path, det: Detection, gaps: Sequence[dict], keyup: KeyUp, nwin: int
) -> tuple[np.ndarray, np.ndarray]:
    """Read the requested windows and the neighbouring SNR hops, on the full pass's chunk grid."""
    rate = det.sample_rate
    win, hop = window_raw(rate), round(0.02 * rate)
    start, stop = det.segments[keyup.segment]
    first = start + keyup.w0 * win
    lo, hi = max(start, first - SNR_NFFT - hop), min(stop, first + nwin * win + hop)
    powers, traces = [], []
    chunks = iter_chunks(iq, rate, gaps=gaps, span=(lo, hi), upto_bytes=2 * det.total_samples)
    first_chunk = next(chunks)
    for chunk in itertools.chain((first_chunk,), chunks):
        power, _, snr, _ = _chunk_traces(chunk, rate, det.offset_hz, win, hop)
        powers.append(power)
        traces.append(snr)
    w0 = (first - first_chunk.start) // win
    power = np.concatenate(powers)[w0 : w0 + nwin]
    snr = _snr_per_window(
        nwin,
        np.concatenate(traces),
        SNR_NFFT / 2 / rate,
        hop / rate,
        first_window=keyup.w0,
        first_snr=(first_chunk.start - start) // hop,
    )
    return power, snr


def _hot_windows(
    power: np.ndarray,
    snr: np.ndarray,
    floor: float,
    floor_from: str,
    quiet_base_db: float | None,
    threshold_db: float,
) -> np.ndarray:
    if floor_from == "snr":
        assert quiet_base_db is not None
        return snr >= quiet_base_db + threshold_db
    return power > floor * 10 ** (threshold_db / 10.0)


def _snr_per_window(
    nwin: int, snr: np.ndarray, t0: float, dt: float, *, first_window: int = 0, first_snr: int = 0
) -> np.ndarray:
    """The SNR point nearest each 10 ms power window's centre (NaN where the trace has none)."""
    out = np.full(nwin, np.nan)
    if nwin == 0 or len(snr) == 0:
        return out
    centres = (np.arange(first_window, first_window + nwin) + 0.5) * WINDOW_S
    index = np.clip(np.round((centres - t0) / dt).astype(int) - first_snr, 0, len(snr) - 1)
    out[:] = snr[index]
    return out


def _floor(power: np.ndarray, snr: np.ndarray) -> tuple[float, str, float]:
    """The noise floor in linear power, where it came from, and the capture's noise-only SNR baseline in dB.

    The SNR trace (in-channel against the 15-25 kHz side bins) does not depend on how long anyone transmits. Its
    noise-only reading is not exactly 0 dB (the dongle's filter shape and a centred channel lift it a few dB), so the
    baseline is the trace's 5th percentile, capped at QUIET_BASE_MAX_DB, and a window is quiet under baseline +
    QUIET_SNR_DB. The 20th percentile of window power is the floor when at least a quarter of the windows are quiet
    ("capture"). When a transmission fills more than that, the percentile lands on it and nothing is hot above it, so
    the floor is the 20th percentile of the quiet windows alone ("quiet"). With almost no quiet windows there is no
    noise to measure ("snr"): the caller takes hot windows from the SNR itself, and the floor is estimated from each
    window's power and SNR, taking the noise as flat across the 15 kHz baseband.
    """
    capture = max(float(np.percentile(power, 20)), 1e-12)
    known = ~np.isnan(snr)
    if not known.any():
        return capture, "capture", 0.0
    base = min(float(np.percentile(snr[known], 5)), QUIET_BASE_MAX_DB)
    quiet = known & (snr < base + QUIET_SNR_DB)
    if quiet.sum() >= QUIET_SHARE * known.sum():
        return capture, "capture", base
    if quiet.sum() >= MIN_QUIET:
        return max(float(np.percentile(power[quiet], 20)), 1e-12), "quiet", base
    # P = S + N with S = snr * N_channel and N = N_channel * (baseband / channel): solve for N in each window.
    ratio = BASEBAND_HALF_HZ / CHANNEL_HALF_HZ
    linear = 10 ** (snr[known] / 10.0)
    noise = ratio * power[known] / (linear + ratio)
    return max(float(np.median(noise)), 1e-12), "snr", base
