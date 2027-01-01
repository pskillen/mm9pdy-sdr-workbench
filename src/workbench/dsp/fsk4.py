"""4-level FSK measurements at 4800 symbols/s: symbol clock, channel front end, eyes, levels, density and H(f).

Pure numpy and scipy, no I/O. Everything works on a frequency-discriminator signal `f` in hertz at `F4` (192 kS/s,
40 samples per symbol). The clock, eye and density functions take `sps` for another symbol rate (80 for 2400
symbols/s) and `eye` takes `taps` for a receive filter that is not a root-raised cosine (P25, NXDN). The matched view is a unit-energy root-raised-cosine filter (alpha 0.5), scaled so an ideal
M17 signal reads outer +-2400 Hz and inner +-800 Hz; the raw discriminator reads about 7 % higher on an ideal signal
because the RRC pulse overshoots between symbols. See docs/features/analysis/fsk4.md.
"""

from __future__ import annotations

import numpy as np
from scipy import signal

BAUD = 4800
F4 = 192_000
SPS = F4 // BAUD  # 40
BAUD_2400 = 2400  # NXDN48 and dPMR: the 6.25 kHz channel's 4FSK rate
SPS_2400 = F4 // BAUD_2400  # 80
IN_RATE = 48_000
FRONT_END_TAPS = 255
# Discarded FIR prefix minus its group delay. Discriminator and even receive taps offset by half a sample each.
FRONT_END_ADVANCE = FRONT_END_TAPS - (FRONT_END_TAPS - 1) // 2
TRIM = 9600  # 50 ms at F4: dropped from each end for every eye statistic
HIST_BINS = 60
DENSITY_ROWS = 96
DENSITY_COLS = 2 * SPS
BLOCK_SYMBOLS = 2400  # symbols per timing block (0.5 s)
_FIT_STRIDE = 7  # prime to SPS, so a subsample still visits every phase
_BLOCK = 4000  # symbols per density block


def rrc_taps(alpha: float, sps: int = SPS, span: int = 8) -> np.ndarray:
    """Root-raised-cosine taps scaled to a unit-energy transmit pulse: matched to it, an ideal outer symbol reads
    its nominal deviation."""
    t = np.arange(-span * sps, span * sps + 1) / sps
    r = np.empty_like(t)
    for i, x in enumerate(t):
        if abs(x) < 1e-9:
            r[i] = 1 - alpha + 4 * alpha / np.pi
        elif abs(abs(x) - 1 / (4 * alpha)) < 1e-9:
            r[i] = (
                alpha
                / np.sqrt(2)
                * ((1 + 2 / np.pi) * np.sin(np.pi / (4 * alpha)) + (1 - 2 / np.pi) * np.cos(np.pi / (4 * alpha)))
            )
        else:
            r[i] = (np.sin(np.pi * x * (1 - alpha)) + 4 * alpha * x * np.cos(np.pi * x * (1 + alpha))) / (
                np.pi * x * (1 - (4 * alpha * x) ** 2)
            )
    return r / np.sqrt(sps * np.sum(r**2))


def fit_levels(f: np.ndarray, stride: int = 1) -> np.ndarray:
    """The four symbol levels by 1-D k-means, sorted. `stride` fits on a subsample."""
    f = f[::stride] if stride > 1 else f
    c = np.percentile(f, [10, 35, 65, 90])
    for _ in range(50):
        idx = np.argmin(np.abs(f[:, None] - c[None, :]), axis=1)
        new = np.array([f[idx == k].mean() if np.any(idx == k) else c[k] for k in range(4)])
        done = np.allclose(new, c, rtol=0, atol=1e-6)
        c = new
        if done:
            break
    return np.sort(c)


def discriminate(x: np.ndarray, fs: float) -> np.ndarray:
    return np.angle(x[1:] * np.conj(x[:-1])) * fs / (2 * np.pi)


def sym_rate(f: np.ndarray, fs: float) -> tuple[float, float]:
    """The clock line in the spectrum of the squared derivative: (rate in Hz, prominence over the band median)."""
    d = np.diff(f) ** 2
    d -= d.mean()
    n = 1 << int(np.ceil(np.log2(max(len(d), 2))))
    spec = np.abs(np.fft.rfft(d * np.hanning(len(d)), n))
    fr = np.fft.rfftfreq(n, 1 / fs)
    band = (fr > 1500) & (fr < 12000)
    k = np.argmax(spec * band)
    if 0 < k < len(spec) - 1:  # parabolic refinement
        a, b, c = spec[k - 1 : k + 2]
        denominator = a - 2 * b + c
        if denominator != 0:
            k = k + 0.5 * (a - c) / denominator
    median = float(np.median(spec[band]))
    return float(k * fs / n), float(spec[int(k)] / median) if median > 0 else 0.0


def clock_reading(
    f: np.ndarray, fs: float, baud: float, tolerance_hz: float, *, band: tuple[float, float] = (1500, 12000)
) -> tuple[float, float]:
    """The clock line within `tolerance_hz` of `baud` in the spectrum of the squared derivative: (its refined
    frequency in Hz, its prominence over the band median). Use a local band for filtered signals."""
    d = np.diff(f) ** 2
    d -= d.mean()
    n = 1 << int(np.ceil(np.log2(max(len(d), 2))))
    spec = np.abs(np.fft.rfft(d * np.hanning(len(d)), n))
    fr = np.fft.rfftfreq(n, 1 / fs)
    median = float(np.median(spec[(fr > band[0]) & (fr < band[1])]))
    near = np.flatnonzero(np.abs(fr - baud) <= tolerance_hz)
    if not len(near) or median <= 0:
        return float(baud), 0.0
    k = int(near[np.argmax(spec[near])])
    peak = float(spec[k])
    if 0 < k < len(spec) - 1:
        a, b, c = spec[k - 1 : k + 2]
        denominator = a - 2 * b + c
        if denominator != 0:
            k = k + 0.5 * (a - c) / denominator
    return float(k * fs / n), peak / median


def front_end(bb: np.ndarray) -> tuple[float, np.ndarray]:
    """A key-up's 48 kHz complex baseband to the 192 kS/s discriminator, median removed.

    Returns (carrier offset in hertz, `full`). The offset is the spectral centroid within +-6 kHz. `full` is not
    trimmed: the M17 LSF sits 40-80 ms in, and a trim loses it."""
    spectrum = np.abs(np.fft.fft(bb * np.hanning(len(bb)))) ** 2
    freq = np.fft.fftfreq(len(bb), 1 / IN_RATE)
    near = np.abs(freq) < 6000
    f0 = float(np.sum(freq[near] * spectrum[near]) / np.sum(spectrum[near]))
    mixed = bb * np.exp(-2j * np.pi * f0 / IN_RATE * np.arange(len(bb)))
    x = signal.resample_poly(mixed, 4, 1)
    x = signal.lfilter(signal.firwin(FRONT_END_TAPS, 9000, fs=F4), 1, x)[FRONT_END_TAPS:]
    full = discriminate(x, F4)
    # Near-zero envelope has no useful phase. Constant ADC bytes in
    # TDMA gaps can otherwise set the median to a residual mixer spur.
    magnitude = np.abs(x)
    valid = magnitude > 1e-3 * magnitude.max()
    active = valid[1:] & valid[:-1]
    if active.any():
        full -= np.median(full[active])
    full[~active] = 0
    return f0, full


def clock_drift(g: np.ndarray, lv: np.ndarray, sps: int = SPS) -> float:
    """How far the symbol instants walk, in samples per symbol (0.0 when under one sample over the whole signal).

    The best phase is found for every block of about 0.5 s and a robust line (the median of the pairwise slopes, a
    refit on the blocks that agree) is fitted through them, so a clock a few tens of ppm off 4800 Bd is followed over
    a long key-up. Measured on the matched view, whose eye is the widest."""
    block = BLOCK_SYMBOLS * sps
    phases, centres = [], []
    for start in range(0, len(g), block):
        part = g[start : start + block]
        n = len(part) // sps
        if n < 8:
            break
        grid = part[: n * sps].reshape(n, sps)  # grid[:, k] is phase k
        phases.append(int(np.argmin(np.min((grid[:, :, None] - lv[None, None, :]) ** 2, axis=2).mean(axis=0))))
        centres.append((start + n * sps / 2) / sps)
    if len(phases) < 3:
        return 0.0
    phases, centres = np.array(phases, float), np.array(centres)
    phases = np.unwrap(phases, period=sps)  # a clock off by tens of ppm walks through more than one symbol
    pairs = [
        (phases[k] - phases[i]) / (centres[k] - centres[i])
        for i in range(len(phases))
        for k in range(i + 1, len(phases))
    ]
    slope = float(np.median(pairs))
    offsets = phases - slope * centres
    good = np.abs(offsets - np.median(offsets)) <= 2.0
    if good.sum() >= 3:
        slope = float(np.polyfit(centres[good], phases[good], 1)[0])
    return slope if abs(slope) * (len(g) // sps) >= 1.0 else 0.0


def symbol_instants(
    g: np.ndarray, lv: np.ndarray, slope: float = 0.0, sps: int = SPS, *, fit: slice | None = None
) -> np.ndarray:
    """Sample indices of the symbol instants: the phase that fits the levels best over the whole signal, moving by
    `slope` samples per symbol."""
    n = len(g) // sps
    j = np.arange(n)
    best, best_cost = None, np.inf
    for k in range(sps):
        at = np.rint(sps * j + k + slope * j).astype(np.int64)
        at = at[(at >= 0) & (at < len(g))]
        fit_at = at if fit is None else at[(at >= fit.start) & (at < fit.stop)]
        cost = float(np.mean(np.min((g[fit_at][:, None] - lv[None, :]) ** 2, axis=1)))
        if cost < best_cost:
            best, best_cost = at, cost
    if best is None or len(best) < 8:
        raise ValueError("too short for an eye")
    return best


def eye(
    f: np.ndarray,
    alpha: float | None,
    slope: float | None = None,
    instants: np.ndarray | None = None,
    search: int = 0,
    keep: np.ndarray | None = None,
    *,
    taps: np.ndarray | None = None,
    sps: int = SPS,
) -> tuple[dict, np.ndarray, np.ndarray]:
    """One eye view of a trimmed discriminator signal: `alpha` None is the raw discriminator, else a matched RRC.

    `slope` is the clock drift in samples per symbol (see `clock_drift`); None measures it on this view.

    `instants` (sample indices into `f`, from a decoder that knows where the symbols are) skips the clock search and
    measures the eye on those samples only: a TDMA key-up's gaps then leave no trace. `search` lets them move up to
    that many samples to the best fit (the raw and alpha 0.5 views are zero-phase like the one the decoder used, so
    they sit within a sample or two). `keep` (a boolean mask over `f`) is for a bursty key-up with no decoder: the
    levels are fitted, and the symbol instants kept, only where it is true. `taps` is a receive filter to use
    instead of the RRC (`alpha` is then ignored) and `sps` the samples per symbol.

    Returns (measurements, the filtered signal with its level mean removed, the symbol-instant samples)."""
    if taps is not None:
        g = signal.fftconvolve(f, taps, "same")
    else:
        g = f if alpha is None else signal.fftconvolve(f, rrc_taps(alpha, sps), "same")
    edge = 16 * sps
    if instants is not None:
        inside = (instants >= edge) & (instants < len(g) - edge)
        instants = np.asarray(instants)[inside]
        if len(instants) < 8:
            raise ValueError("too short for an eye")
        lv = fit_levels(g[instants])
        if search:
            lv = lv - lv.mean()
            best = None
            for shift in range(-search, search + 1):
                at = instants + shift
                gg = g[at] - fit_levels(g[at]).mean()
                cost = float(np.mean(np.min((gg[:, None] - lv[None, :]) ** 2, axis=1)))
                if best is None or cost < best[0]:
                    best = (cost, at)
            instants = best[1]
        lv = fit_levels(g[instants])
        g, lv = g - lv.mean(), lv - lv.mean()
        slope = 0.0
    else:
        g = g[edge:-edge]
        if keep is not None:
            keep = keep[edge:-edge]
            lv = fit_levels(g[keep][::_FIT_STRIDE])
        else:
            lv = fit_levels(g, _FIT_STRIDE)
        g, lv = g - lv.mean(), lv - lv.mean()
        if slope is None:
            slope = clock_drift(g, lv, sps)
        instants = symbol_instants(g, lv, slope, sps)
        if keep is not None:
            instants = instants[keep[instants]]
            if len(instants) < 8:
                raise ValueError("too short for an eye")
    pv = g[instants]
    lv = fit_levels(pv)
    pv, lv = pv - lv.mean(), lv - lv.mean()
    idx = np.argmin(np.abs(pv[:, None] - lv[None, :]), 1)
    err = pv - lv[idx]
    openings = []
    for k in range(3):
        low, high = pv[idx == k], pv[idx == k + 1]
        openings.append(
            (np.percentile(high, 1) - np.percentile(low, 99)) / (lv[k + 1] - lv[k])
            if len(low) and len(high)
            else np.nan
        )
    rms = float(np.sqrt(np.mean(err**2)))
    return (
        {
            "levels_hz": lv,
            "outer_hz": float((lv[3] - lv[0]) / 2),
            "inner_hz": float((lv[2] - lv[1]) / 2),
            "ratio": float((lv[2] - lv[1]) / (lv[3] - lv[0])) if lv[3] != lv[0] else float("nan"),
            "eye_snr_db": float(20 * np.log10(np.min(np.diff(lv)) / 2 / rms)) if rms > 0 else float("inf"),
            "eye_open": float(min(openings)),
            "symbols": len(pv),
            "phase": int(instants[0]),
            "instants": instants,
            "slope": float(slope),
        },
        g,
        pv,
    )


def eye_density(g: np.ndarray, instants: np.ndarray, radius: float, sps: int = SPS) -> list[list[int]]:
    """A 2-D histogram of every eye trace: 96 rows (hertz, from -radius up) by 80 columns (-1 to +1 symbol, the
    symbol instant at column 40). Counted in blocks of symbols, so the traces are never all in memory at once. With
    more than 40 samples per symbol (`sps` 80) every second sample is counted, so the grid stays 80 columns."""
    counts = np.zeros(DENSITY_ROWS * DENSITY_COLS, np.int64)
    instants = instants[(instants >= sps) & (instants + sps <= len(g))]
    step = 2 * radius / DENSITY_ROWS
    columns = np.arange(-SPS, SPS) * (sps // SPS)
    for start in range(0, len(instants), _BLOCK):
        block = instants[start : start + _BLOCK]
        traces = g[block[:, None] + columns[None, :]]
        rows = np.floor((traces + radius) / step).astype(np.int64)
        inside = (rows >= 0) & (rows < DENSITY_ROWS)
        flat = rows * DENSITY_COLS + np.arange(DENSITY_COLS)[None, :]
        counts += np.bincount(flat[inside], minlength=counts.size)
    return counts.reshape(DENSITY_ROWS, DENSITY_COLS).tolist()


def histogram(symbols: np.ndarray, radius: float) -> tuple[list[float], list[int]]:
    counts, edges = np.histogram(symbols, bins=HIST_BINS, range=(-radius, radius))
    centres = (edges[:-1] + edges[1:]) / 2
    return [round(float(c), 1) for c in centres], [int(c) for c in counts]


def view_radius(raw_levels: np.ndarray, floor_hz: float = 3600.0) -> float:
    """Histogram and density half-range: at least `floor_hz` (3600 Hz; 1800 Hz at 2400 Bd), 1.5 times the raw view's
    outer level, rounded up to 100."""
    wanted = max(floor_hz, 1.5 * float(np.max(np.abs(raw_levels))))
    return float(np.ceil(wanted / 100.0) * 100.0)


def inner_share(symbols: np.ndarray) -> float:
    """The share of symbols near zero. Alternating +3/-3 (the M17 preamble) leaves almost none; random 4FSK has about
    half its symbols at +-1."""
    top = float(np.percentile(np.abs(symbols), 95))
    return float(np.mean(np.abs(symbols) < 0.5 * top)) if top > 0 else 0.0


def preamble_levels(core: np.ndarray) -> dict:
    """Raw peak, raw RMS and matched level of a key-up that is a steady tone (the M17 preamble).

    At a correct +-2400 Hz outer deviation the preamble is a near-pure 2400 Hz tone: it peaks at about 3.4 kHz raw
    (sqrt 2 times the deviation) and reads about 2400 Hz as RMS or through the matched filter."""
    matched = signal.fftconvolve(core, rrc_taps(0.5), "same")[16 * SPS : -16 * SPS]
    return {
        "raw_peak_hz": float(np.percentile(np.abs(core), 99.5)),
        "raw_rms_hz": float(np.sqrt(np.mean(core**2))),
        "matched_hz": float(np.percentile(np.abs(matched), 99.5)),
    }


def dd_response(f: np.ndarray, alpha: float = 0.5, sps: int = SPS) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """Decision-directed H(f) of the FM path, reference-free: decide the symbols from the matched view, rebuild the
    ideal signal (M17's alpha 0.5, DMR's or NXDN48's 0.2) from them, and compare. `f` is the untrimmed 192 kS/s
    discriminator, median removed. `sps` is the samples per symbol (40 at 4800 Bd, 80 at 2400).

    Returns (frequencies, |H| relative to 1 kHz, coherence, Hz of deviation per outer symbol at 1 kHz)."""
    tx = rrc_taps(alpha, sps) * sps
    mf = signal.fftconvolve(f, rrc_taps(alpha, sps), "same")
    margin = 16 * sps
    core = mf[margin:-margin]
    lv = fit_levels(core, _FIT_STRIDE)
    idx = symbol_instants(core, lv, clock_drift(core, lv, sps), sps) + margin
    dec = np.array([-3, -1, 1, 3])[np.argmin(np.abs(mf[idx][:, None] - lv[None, :]), 1)] / 3.0
    imp = np.zeros(len(f))
    imp[idx] = dec
    xh = signal.fftconvolve(imp, tx, "same")
    a, b = 2000, len(f) - 2000
    x48, y48 = signal.resample_poly(xh[a:b], 1, 4), signal.resample_poly(f[a:b], 1, 4)
    fr, pxy = signal.csd(x48, y48, IN_RATE, nperseg=4096)
    _, pxx = signal.welch(x48, IN_RATE, nperseg=4096)
    _, coh = signal.coherence(x48, y48, IN_RATE, nperseg=4096)
    h = np.abs(pxy / pxx)
    ref = float(h[np.argmin(np.abs(fr - 1000))])
    return fr, h / ref, coh, ref


def burst_mask(bb: np.ndarray, rate: int = IN_RATE) -> tuple[np.ndarray, float, bool]:
    """Which samples of a key-up's 48 kHz baseband are on air, from its power envelope: a 0.5 ms moving mean of
    |bb|^2, threshold halfway in dB between its 5th and 95th percentiles. A key-up whose percentiles are not more than
    10 dB apart is continuous (every sample on). Returns (mask, share on air, bursty)."""
    power = bb.real**2 + bb.imag**2
    k = max(1, int(0.0005 * rate))
    smooth = np.convolve(power, np.ones(k) / k, "same")
    db = 10 * np.log10(np.maximum(smooth, 1e-12))
    low, high = np.percentile(db, [5, 95])
    bursty = bool(high - low > 10)
    mask = db > (low + high) / 2 if bursty else np.ones(len(bb), bool)
    return mask, float(mask.mean()), bursty


def erode(mask: np.ndarray, samples: int) -> np.ndarray:
    """`mask` with every run of True shortened by `samples` at each end (a PA ramp is not the signal)."""
    if samples <= 0 or not mask.any():
        return mask
    padded = np.r_[False, mask, False].astype(np.int8)
    edges = np.flatnonzero(np.diff(padded))
    out = np.zeros(len(mask), bool)
    for a, b in zip(edges[0::2], edges[1::2], strict=True):
        if b - a > 2 * samples:
            out[a + samples : b - samples] = True
    return out


def ber_estimate(frames: list[dict]) -> tuple[float | None, int, int]:
    """The decoder's own pre-FEC bit error estimate: its Viterbi path metrics over the coded bits of every LSF
    (368), stream (272) and packet (368) frame found. Returns (rate or None, bits counted, frames counted). It is a lower bound: a Viterbi path metric is the fewest
    errors that explain the frame, and frames the decoder drops leave no trace."""
    bits_per = {"LSF": 368, "stream": 272, "packet": 368}
    errors = total = counted = 0
    for frame in frames:
        size = bits_per.get(frame.get("kind"))
        if size is None or "bit_errors" not in frame:
            continue
        errors += int(frame["bit_errors"])
        total += size
        counted += 1
    return (errors / total if total else None), total, counted


def slice_symbols(
    full: np.ndarray, taps: np.ndarray, slope: float = 0.0, sps: int = SPS, *, fit: slice | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """Every symbol of an untrimmed discriminator signal, decided through the receive filter `taps`: (the level index
    of each, 0 the lowest of the four, and its sample index). A frame decoder reads these; the eyes are measured
    separately, on the trimmed signal. `slope` is the clock drift the eye found. A fit interval excludes quiet
    context from level and phase fitting while preserving symbol positions across the whole discriminator."""
    g = signal.fftconvolve(full, taps, "same")
    inner = g[TRIM:-TRIM] if len(g) > 4 * TRIM else g
    if fit is not None:
        inner = g[fit]
    lv = fit_levels(inner, _FIT_STRIDE)
    at = symbol_instants(g, lv, slope, sps, fit=fit)
    return np.argmin(np.abs(g[at][:, None] - lv[None, :]), axis=1), at
