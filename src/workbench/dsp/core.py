# ruff: noqa: PLW0127, RUF046
"""IQ to transmissions: baseband, detector, spectrograms, SNR, FSK.

The detector matches the original bench page. Power is measured in 10 ms
windows after a 15 kHz lowpass and ×5 decimation, and a window is "on" when
it is `threshold_db` (default 10) above the 20th percentile of those windows.
Runs shorter than 50 ms are dropped; gaps shorter than 60 ms are joined.

SNR is a separate measurement on the full-rate IQ, after a shift that puts
the channel at DC:

    10 log10( mean power in ±6.25 kHz  /  mean power in the 15–25 kHz side bins )

Steps are 20 ms. It is not the same number as `level_db`, which is the
wideband detector ratio against the capture's own noise floor.
"""

from __future__ import annotations

import numpy as np

from workbench.dsp import fsk, m17

SNR_DEFINITION = (
    "10*log10(mean FFT-bin power within ±6.25 kHz of the channel / "
    "mean FFT-bin power in 15–25 kHz either side), 20 ms steps, "
    "full-rate IQ shifted so the channel is at DC"
)
MAX_SPEC_ROWS = 400
SIG_HALF_HZ = 6_250.0
NOISE_LO_HZ = 15_000.0
NOISE_HI_HZ = 25_000.0


def audio_rate(sample_rate: int) -> tuple[int, int]:
    dec = max(1, int(round(sample_rate / 48_000)))
    return dec, sample_rate // dec


def lowpass(cut_hz: float, sample_rate: int, taps: int = 127) -> np.ndarray:
    n = np.arange(taps) - (taps - 1) / 2
    h = np.sinc(2 * cut_hz / sample_rate * n) * np.hamming(taps)
    return (h / h.sum()).astype(np.float32)


def _complex_from(raw: np.ndarray, start: int, sample_rate: int, offset_hz: float) -> np.ndarray:
    """uint8 IQ → complex64, channel shifted to DC. `start` is the absolute sample index."""
    n = len(raw) // 2
    i = raw[0 : n * 2 : 2].astype(np.float32) - 127.5
    q = raw[1 : n * 2 : 2].astype(np.float32) - 127.5
    x = i + 1j * q
    idx = start + np.arange(n, dtype=np.float64)
    x *= np.exp(-2j * np.pi * offset_hz * idx / sample_rate).astype(np.complex64)
    return x.astype(np.complex64)


def baseband(raw: np.ndarray, sample_rate: int, offset_hz: float, dec: int, cut_hz: float = 15_000.0) -> np.ndarray:
    """Full-rate uint8 IQ → complex baseband at sample_rate/dec, channel at DC.

    Chunks overlap by the filter length so the seams of a long capture stay continuous.
    """
    taps = lowpass(cut_hz, sample_rate)
    kernel = taps.astype(np.float32)
    total = len(raw) // 2
    if total < dec:
        return np.zeros(0, np.complex64)
    chunk = sample_rate * 5
    overlap = len(kernel)
    out = []
    pos = 0
    while pos < total:
        start = max(0, pos - overlap)
        end = min(total, pos + chunk)
        x = _complex_from(raw[2 * start : 2 * end], start, sample_rate, offset_hz)
        y = np.convolve(x, kernel, mode="same")
        keep = y[pos - start : end - start]
        off = (-pos) % dec
        out.append(keep[off::dec].astype(np.complex64))
        pos += chunk
    return np.concatenate(out) if out else np.zeros(0, np.complex64)


def fm_demod(bb: np.ndarray, rate: int) -> np.ndarray:
    """Instantaneous frequency in hertz, one sample shorter than `bb`."""
    if len(bb) < 2:
        return np.zeros(0, np.float32)
    return np.angle(bb[1:] * np.conj(bb[:-1])).astype(np.float32) * (rate / (2 * np.pi))


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    m = np.asarray(mask, np.int8)
    if len(m) == 0:
        return []
    d = np.diff(m)
    starts = list(np.flatnonzero(d == 1) + 1)
    ends = list(np.flatnonzero(d == -1) + 1)
    if m[0]:
        starts.insert(0, 0)
    if m[-1]:
        ends.append(len(m))
    return list(zip(starts, ends))


def _merge(spans: list[tuple[int, int]], gap: int) -> list[list[int]]:
    merged: list[list[int]] = []
    for start, end in spans:
        if merged and start - merged[-1][1] < gap:
            merged[-1][1] = end
        else:
            merged.append([start, end])
    return merged


def spectrogram_hop(length: int, nfft: int, hop: int) -> int:
    """The hop `spectrogram` really uses: widened so a long input still gives at most `MAX_SPEC_ROWS` rows."""
    est = max(1, (length - nfft) // hop + 1)
    if est > MAX_SPEC_ROWS:
        hop = max(hop, int(np.ceil((length - nfft) / (MAX_SPEC_ROWS - 1))))
    return hop


def spectrogram(x: np.ndarray, rate: int, nfft: int, hop: int, keep) -> tuple[np.ndarray, np.ndarray] | None:
    if len(x) < nfft:
        return None
    hop = spectrogram_hop(len(x), nfft, hop)
    win = np.hanning(nfft).astype(np.float32)
    complex_input = np.iscomplexobj(x)
    rows = []
    for i in range(0, len(x) - nfft + 1, hop):
        spec = np.fft.fft(x[i : i + nfft] * win)
        if complex_input:
            spec = np.fft.fftshift(spec)
        rows.append(10 * np.log10(np.abs(spec) ** 2 + 1e-9))
    freqs = np.fft.fftshift(np.fft.fftfreq(nfft, 1 / rate)) if complex_input else np.fft.fftfreq(nfft, 1 / rate)
    mask = keep(freqs)
    if not np.any(mask):
        return None
    return np.asarray(rows)[:, mask], freqs[mask]


def pack(spec: tuple[np.ndarray, np.ndarray], cols: int = 160) -> dict:
    arr, freqs = spec
    if arr.shape[1] > cols:
        step = arr.shape[1] // cols
        arr = arr[:, : step * cols].reshape(arr.shape[0], cols, step).max(axis=2)
        freqs = freqs[: step * cols : step]
    lo, hi = float(np.percentile(arr, 5)), float(arr.max())
    scale = max(hi - lo, 1e-6)
    q = np.clip((arr - lo) / scale * 255, 0, 255).astype(np.uint8)
    return {
        "rows": q.tolist(),
        "f0": float(freqs[0]),
        "f1": float(freqs[-1]),
        "db": [round(lo, 1), round(hi, 1)],
    }


def _band_masks(nfft: int, sample_rate: int):
    freqs = np.fft.fftfreq(nfft, 1 / sample_rate)
    sig = np.abs(freqs) <= SIG_HALF_HZ
    hi = min(NOISE_HI_HZ, sample_rate / 2 - sample_rate / nfft)
    noise = (np.abs(freqs) >= NOISE_LO_HZ) & (np.abs(freqs) <= hi)
    if not np.any(sig) or not np.any(noise):
        raise ValueError("SNR bands do not fit in this sample rate (need Nyquist above 25 kHz)")
    return sig, noise


def level_dbfs(power_db: float, n_samples: int, sample_rate: int) -> float:
    """The channel's level in dBFS from `live_row`'s in-channel power, for a window of `n_samples` complex samples.

    `live_row`'s power is the mean per-bin power of an unnormalised Hann-windowed FFT over the ±6.25 kHz channel. The
    sum over those bins, divided by `nfft * sum(window**2)` (Parseval), is the mean power of the channel in counts
    squared, and a full-scale complex tone (|x| = 127.5 counts) reads 0 dBFS."""
    nfft = 4096 if n_samples >= 4096 else 1024
    sig, _ = _band_masks(nfft, sample_rate)
    window = np.hanning(nfft)
    gain_db = 10 * np.log10(sig.sum() / (nfft * float((window**2).sum())))
    return round(float(power_db + gain_db - 20 * np.log10(127.5)), 1)


def snr_trace(raw: np.ndarray, sample_rate: int, offset_hz: float, progress=None) -> dict:
    """SNR and in-channel power, one point every 20 ms."""
    hop = int(round(0.02 * sample_rate))
    nfft = 4096
    n = len(raw) // 2
    empty = {"dt": hop / sample_rate, "t0": 0.0, "snr_db": [], "power_db": []}
    if n < nfft:
        return empty
    sig, noise = _band_masks(nfft, sample_rate)
    win = np.hanning(nfft).astype(np.float32)
    starts = np.arange(0, n - nfft + 1, hop)
    snr = np.empty(len(starts), np.float64)
    power = np.empty(len(starts), np.float64)
    batch = 24
    for b in range(0, len(starts), batch):
        chosen = starts[b : b + batch]
        block = np.empty((len(chosen), nfft), np.complex64)
        for row, start in enumerate(chosen):
            sl = raw[2 * int(start) : 2 * int(start + nfft)]
            x = _complex_from(sl, int(start), sample_rate, offset_hz)
            block[row] = x * win
        spec = np.fft.fft(block, axis=1)
        p = spec.real**2 + spec.imag**2
        ps = p[:, sig].mean(axis=1)
        pn = p[:, noise].mean(axis=1)
        snr[b : b + len(chosen)] = 10 * np.log10((ps + 1e-20) / (pn + 1e-20))
        power[b : b + len(chosen)] = 10 * np.log10(ps + 1e-20)
        if progress is not None and len(starts):
            progress("snr", 0.35 + 0.25 * (b + len(chosen)) / len(starts))
    return {
        "dt": hop / sample_rate,
        "t0": (nfft / 2) / sample_rate,
        "snr_db": np.round(snr, 2).tolist(),
        "power_db": np.round(power, 2).tolist(),
    }


def _slice_trace(trace: dict, t_start: float, t_end: float) -> dict:
    values = trace["snr_db"]
    dt = trace["dt"] or 0.02
    if not values:
        return {"dt": dt, "t0": t_start, "db": []}
    i0 = max(0, int(np.floor((t_start - trace["t0"]) / dt)))
    i1 = min(len(values), int(np.ceil((t_end - trace["t0"]) / dt)))
    if i1 < i0:
        i0, i1 = i0, i0
    return {"dt": dt, "t0": trace["t0"] + i0 * dt, "db": values[i0:i1]}


def _median_between(trace: dict, t_start: float, t_end: float) -> float | None:
    sl = _slice_trace(trace, t_start, t_end)["db"]
    if not sl:
        return None
    return float(np.median(sl))


def live_row(
    raw: np.ndarray,
    sample_rate: int,
    offset_hz: float,
    start: int,
    floor_db: float | None,
    f_lo: float = -25_000.0,
    f_hi: float = 25_000.0,
    cols: int = 140,
):
    """One live waterfall row plus the SNR of this window.

    Returns (row, f0, f1, snr_db, power_db, floor_db). `row` is None when the
    window is shorter than 1024 samples.
    """
    n = len(raw) // 2
    if n < 1024:
        return None, f_lo, f_hi, None, None, floor_db
    nfft = 4096 if n >= 4096 else 1024
    start = start + (n - nfft)
    tail = raw[2 * (n - nfft) : 2 * n]
    x = _complex_from(tail, start, sample_rate, offset_hz)
    win = np.hanning(nfft).astype(np.float32)
    spec = np.fft.fft(x * win)
    power = spec.real.astype(np.float64) ** 2 + spec.imag.astype(np.float64) ** 2
    freqs = np.fft.fftfreq(nfft, 1 / sample_rate)
    sig, noise = _band_masks(nfft, sample_rate)
    snr = float(10 * np.log10((power[sig].mean() + 1e-20) / (power[noise].mean() + 1e-20)))
    pwr = float(10 * np.log10(power[sig].mean() + 1e-20))
    disp = np.fft.fftshift(power)
    df = np.fft.fftshift(freqs)
    mask = (df >= f_lo) & (df <= f_hi)
    bins = 10 * np.log10(disp[mask] + 1e-12)
    kept = df[mask]
    if len(bins) == 0:
        return None, f_lo, f_hi, round(snr, 2), round(pwr, 2), floor_db
    if len(bins) > cols:
        step = len(bins) // cols
        bins = bins[: step * cols].reshape(cols, step).max(axis=1)
        kept = kept[: step * cols : step]
    row_floor = float(np.percentile(bins, 20))
    if floor_db is None or row_floor < floor_db:
        floor_db = row_floor
    else:
        floor_db = floor_db * 0.99 + row_floor * 0.01
    row = np.clip((bins - floor_db) / 30.0 * 255.0, 0, 255).astype(np.uint8)
    return row.tolist(), float(kept[0]), float(kept[-1]), round(snr, 2), round(pwr, 2), floor_db


def _empty(error: str, threshold: float, rate: int) -> dict:
    return {
        "error": error,
        "seconds": 0.0,
        "audio_rate": rate,
        "threshold_db": threshold,
        "note": None,
        "snr_definition": SNR_DEFINITION,
        "timeline": {"dt": 0.02, "t0": 0.0, "snr_db": [], "power_db": []},
        "segments": [],
    }


def analyse(raw: np.ndarray, settings: dict, progress=None) -> dict:
    """Analyse one uint8 IQ capture. Segment `_pcm` is int16 audio for the WAV writer."""
    sample_rate = int(settings["sample_rate"])
    offset_hz = float(settings["offset_hz"])
    threshold = float(settings.get("threshold_db", 10.0))
    dec, afs = audio_rate(sample_rate)
    if progress:
        progress("baseband", 0.05)
    if len(raw) % 2:
        return _empty("Capture is corrupt: incomplete IQ sample.", threshold, afs)
    n = len(raw) // 2
    if n < sample_rate // 10:
        return _empty("Capture is empty or shorter than 0.1 s.", threshold, afs)
    bb = baseband(raw, sample_rate, offset_hz, dec)
    if progress:
        progress("detect", 0.28)
    if len(bb) < afs // 10:
        return _empty("Capture is empty after demodulation.", threshold, afs)
    window = afs // 100
    nwin = len(bb) // window
    power = (np.abs(bb[: nwin * window]) ** 2).reshape(nwin, window).mean(axis=1)
    floor = float(np.percentile(power, 20))
    floor = max(floor, 1e-12)
    hot = power > floor * 10 ** (threshold / 10.0)
    spans = _merge([span for span in _runs(hot) if span[1] - span[0] >= 5], gap=6)
    audio = fm_demod(bb, afs)
    m17_audio = fm_demod(baseband(raw, sample_rate, offset_hz, dec, cut_hz=6_250), afs)
    if progress:
        progress("snr", 0.35)
    timeline = snr_trace(raw, sample_rate, offset_hz, progress=progress)
    note = None
    if len(hot) and float((~hot).mean()) < 0.05:
        note = (
            "Almost no quiet time in this capture, so the noise floor is taken from the "
            "signal itself and a transmission can be missed."
        )
    segments = []
    for index, (start, end) in enumerate(spans):
        if progress:
            progress("segment", 0.62 + 0.3 * index / max(1, len(spans)))
        lo = max(0, start - 20) * window
        hi = min(nwin, end + 20) * window
        chunk = bb[lo:hi]
        dev = audio[lo : hi - 1]
        core = audio[start * window : end * window - 1]
        offset = float(np.median(core)) if len(core) else 0.0
        centred = dev - offset
        deviation = np.abs(core - offset) if len(core) else np.zeros(0)
        rf = spectrogram(chunk, afs, 1024, max(1, afs // 50), lambda f: np.abs(f) <= 12_500)
        af = spectrogram(centred, afs, 2048, max(1, afs // 50), lambda f: (f >= 0) & (f <= 4_000))
        t0 = lo / afs
        t1 = hi / afs
        core_t0 = start * window / afs
        core_t1 = end * window / afs
        snr_med = _median_between(timeline, core_t0, core_t1)
        fsk_in = core
        fsk_info = (
            fsk.inspect(fsk_in, afs)
            if len(fsk_in) >= 256
            else {
                "inferred": True,
                "looks_like_fsk": False,
                "sync_found": False,
                "reason": "too short",
                "note": fsk.INFERENCE,
            }
        )
        pcm = np.clip(centred / 5000.0 * 30000.0, -32767, 32767).astype("<i2")
        m17_result = m17.inspect(m17_audio[start * window : end * window - 1], afs)
        voice = m17.voice_pcm(m17_result)
        segments.append(
            {
                "start": round(core_t0, 3),
                "length": round(core_t1 - core_t0, 3),
                "level_db": round(float(10 * np.log10(power[start:end].mean() / floor)), 1),
                "offset_hz": round(offset),
                "peak_dev_hz": round(float(np.percentile(deviation, 99))) if len(deviation) else 0,
                "snr_db": None if snr_med is None else round(snr_med, 1),
                "snr": _slice_trace(timeline, t0, t1),
                "rf": pack(rf) if rf else None,
                "af": pack(af) if af else None,
                "fsk": fsk_info,
                "decodes": [dict(profile="2-FSK", **fsk_info), m17_result],
                "_pcm": pcm,
                "_m17_pcm": voice,
            }
        )
    if progress:
        progress("done", 1.0)
    return {
        "error": None,
        "seconds": round(len(bb) / afs, 3),
        "audio_rate": afs,
        "threshold_db": threshold,
        "noise_floor": floor,
        "note": note,
        "snr_definition": SNR_DEFINITION,
        "timeline": timeline,
        "segments": segments,
    }


def analyse_file(path, settings: dict, progress=None) -> dict:
    raw = np.fromfile(path, dtype=np.uint8)
    return analyse(raw, settings, progress=progress)
