"""LoRa baseband modem, following LoRaPHY (jkadbear, MIT) and Tapparel et al.,
"An Open-Source LoRa Physical Layer Prototype on GNU Radio", SPAWC 2020.
"""

from dataclasses import dataclass
from math import gcd

import numpy as np
from scipy.fft import fft, next_fast_len
from scipy.signal import firwin, resample_poly

from workbench.dsp import lora_codec

BANDWIDTHS = (62_500, 125_000, 250_000, 500_000)
SEARCH_BANDWIDTHS = (62_500, 125_000, 250_000)
_HEADER_SYMBOLS = 8
_SFD_SYMBOLS = 2.25
_MIN_PREAMBLE = 5
_FFT_OVERSAMPLE = 4
_FFT_BATCH = 64
_MESHTASTIC_SYNC_WORD = 0x2B
_MESHTASTIC_SYNC_SHIFTS = (16, -40)


def ldro_for(sf: int, bw: int) -> bool:
    return (1 << sf) / bw > 0.016


def _sync_word_shifts(word: int, bins: int) -> tuple[int, int]:
    # SX126x captures of 0x2B show -40, consistent with interpreting nibble B as -5.
    # Keep the conventional mapping for other words without assuming a device's encoding.
    if word == _MESHTASTIC_SYNC_WORD:
        first, second = _MESHTASTIC_SYNC_SHIFTS
        return first, second % bins
    return 8 * (word >> 4), 8 * (word & 15)


def _read_sync_word(shifts: tuple[int, int], bins: int) -> int | None:
    if shifts == _sync_word_shifts(_MESHTASTIC_SYNC_WORD, bins):
        return _MESHTASTIC_SYNC_WORD
    if all(shift % 8 == 0 and shift < 128 for shift in shifts):
        word = (shifts[0] // 8) * 16 + shifts[1] // 8
        if word != _MESHTASTIC_SYNC_WORD:
            return word
    return None


def _upchirp(chips: np.ndarray, bins: int, shift: np.ndarray | int = 0) -> np.ndarray:
    # Integrate the instantaneous frequency and subtract the wrap from +BW/2 to -BW/2.
    phase = chips * ((chips / 2 + shift) / bins - 0.5) - np.maximum(chips - (bins - shift), 0)
    return np.exp(2j * np.pi * phase)


def modulate(
    shifts,
    *,
    sf: int,
    bw: int,
    rate: int,
    preamble: int = 16,
    sync_word: int = 0x12,
    cfo_hz: float = 0.0,
    clock_ppm: float = 0.0,
) -> np.ndarray:
    if not 7 <= sf <= 12 or bw not in BANDWIDTHS or rate < 2 * bw:
        raise ValueError("LoRa needs SF 7–12, a supported bandwidth and at least two samples per chip")
    if preamble < 0 or not 0 <= sync_word <= 255:
        raise ValueError("Invalid LoRa preamble length or sync word")
    bins = 1 << sf
    samples_per_chip = rate / (bw * (1 + clock_ppm * 1e-6))
    if not np.isfinite(samples_per_chip) or samples_per_chip <= 0:
        raise ValueError("Invalid LoRa clock rate")
    data = np.asarray(shifts, dtype=np.int64)
    if data.ndim != 1 or np.any((data < 0) | (data >= bins)):
        raise ValueError("LoRa chirp shifts must be between zero and 2**SF - 1")

    up = np.concatenate((np.zeros(preamble, dtype=np.int64), _sync_word_shifts(sync_word, bins)))
    sfd_start = len(up) * bins
    data_start = sfd_start + _SFD_SYMBOLS * bins
    size = round((data_start + len(data) * bins) * samples_per_chip)
    iq = np.empty(size, dtype=np.complex64)
    # Derive every boundary from one clock so non-integer samples per symbol never accumulate rounding error.
    for start, stop, symbols in ((0, sfd_start, up), (sfd_start, data_start, None), (data_start, None, data)):
        lo = min(size, int(np.ceil(start * samples_per_chip)))
        hi = size if stop is None else min(size, int(np.ceil(stop * samples_per_chip)))
        samples = np.arange(lo, hi)
        chips = np.maximum(samples / samples_per_chip - start, 0)
        in_symbol = chips % bins
        if symbols is None:
            waveform = _upchirp(in_symbol, bins).conj()
        else:
            waveform = _upchirp(in_symbol, bins, symbols[(chips // bins).astype(np.intp)])
            if start == data_start:
                waveform *= _upchirp(np.asarray(bins / 4), bins).conj()
        waveform *= np.exp(2j * np.pi * cfo_hz / rate * samples)
        iq[lo:hi] = waveform
    return iq


def frame_iq(
    payload: bytes,
    *,
    sf: int,
    bw: int,
    cr: int,
    rate: int,
    sync_word: int = 0x12,
    preamble: int = 16,
    has_crc: bool = True,
    cfo_hz: float = 0.0,
    clock_ppm: float = 0.0,
) -> np.ndarray:
    shifts = lora_codec.encode(payload, sf=sf, cr=cr, has_crc=has_crc, ldro=ldro_for(sf, bw))
    return modulate(
        shifts, sf=sf, bw=bw, rate=rate, sync_word=sync_word, preamble=preamble, cfo_hz=cfo_hz, clock_ppm=clock_ppm
    )


@dataclass
class LoraFrame:
    t0_s: float
    sf: int
    bw_hz: int
    ldro: bool
    preamble_symbols: int
    sync_word: int | None
    sync_shifts: tuple[int, int]
    header_ok: bool
    length: int | None
    cr: int | None
    has_crc: bool | None
    crc_ok: bool | None
    payload: bytes
    cfo_hz: float
    drift_ppm: float | None
    snr_db: float
    symbols: int
    time_on_air_s: float
    fixed_bits: int
    parity_errors: int
    shifts: list[int]


@dataclass
class ScanResult:
    frames: list[LoraFrame]
    best: dict | None
    notes: list[str]


def _wrap(value, period):
    return (value + period / 2) % period - period / 2


@dataclass
class _Peaks:
    bins: np.ndarray
    power: np.ndarray
    noise: np.ndarray


class _Channel:
    def __init__(self, iq: np.ndarray, bw: int, sf: int):
        self.iq = iq
        self.bw = bw
        self.sf = sf
        self.bins = 1 << sf
        self.size = 2 * self.bins
        self.up = _upchirp(np.arange(self.size) / 2, self.bins).astype(np.complex64)
        self.down = self.up.conj()
        self.indices = np.arange(self.size)
        self.fft_size = _FFT_OVERSAMPLE * self.size

    def windows(self, starts: np.ndarray) -> np.ndarray:
        indices = starts[:, None] + self.indices
        if starts.min() < 0 or starts.max() + self.size > len(self.iq):
            # The nominal grid can reach just past the recording when the radio's clock runs fast.
            inside = (indices >= 0) & (indices < len(self.iq))
            return np.where(inside, self.iq[indices.clip(0, len(self.iq) - 1)], 0)
        return self.iq[indices]

    def peaks(self, starts: np.ndarray, *, down: bool = False) -> _Peaks:
        offsets, powers, floors = [], [], []
        midpoint = self.fft_size // 2
        rows = np.arange(_FFT_BATCH)
        for i in range(0, len(starts), _FFT_BATCH):
            windows = self.windows(starts[i : i + _FFT_BATCH])
            spectrum = fft(windows * (self.up if down else self.down), n=self.fft_size, axis=-1)
            power = np.square(np.abs(spectrum))
            folded = power[:, :midpoint] + power[:, midpoint:]
            best = np.argmax(folded, axis=1)
            row = rows[: len(best)]
            left = folded[row, (best - 1) % midpoint]
            middle = folded[row, best]
            right = folded[row, (best + 1) % midpoint]
            curvature = left + right - 2 * middle
            step = np.divide(left - right, 2 * curvature, out=np.zeros_like(middle), where=curvature < 0)
            offsets.append((best + step) / _FFT_OVERSAMPLE)
            powers.append(middle)
            # Measure noise over one LoRa bandwidth, leaving out the peak's main lobe and adjacent bins.
            in_band = np.arange(-self.bins // 2, self.bins // 2)
            keep = np.abs(_wrap(in_band - (best + step)[:, None] / _FFT_OVERSAMPLE, self.bins)) > 2
            band_power = power[:, in_band * _FFT_OVERSAMPLE]
            floors.append(np.sum(band_power * keep, axis=1) / np.sum(keep, axis=1))
        return _Peaks(np.concatenate(offsets), np.concatenate(powers), np.concatenate(floors))

    def preambles(self, peaks: _Peaks):
        strong = peaks.power > 12 * peaks.noise
        same = np.abs(_wrap(np.diff(peaks.bins), self.bins)) <= 1
        starts = np.flatnonzero(strong & ~np.r_[False, strong[:-1] & same])
        stops = np.flatnonzero(strong & ~np.r_[strong[1:] & same, False]) + 1
        for start, stop in zip(starts, stops, strict=True):
            if stop - start >= _MIN_PREAMBLE:
                yield int(start), int(stop)

    def snr(self, peaks: _Peaks) -> float:
        noise = float(np.sum(peaks.noise))
        signal = float(np.sum(peaks.power)) - noise
        return float(10 * np.log10(max(signal, 1e-20) / max(self.bins * noise, 1e-20)))

    def preamble_snr(self, starts: np.ndarray, bins: np.ndarray) -> float:
        # A fractional chip delay and carrier offset both leave a fractional tone
        # after dechirping. Fit that tone away from the chirp wraps, then measure
        # the residual in the original channel, not on the dechirped FFT grid.
        edge = self.size // 16
        index = self.indices[edge:-edge]
        taper = np.hanning(len(index))
        signal = noise = 0.0
        for i in range(0, len(starts), _FFT_BATCH):
            samples = self.windows(starts[i : i + _FFT_BATCH])[:, edge:-edge]
            freq = _wrap(bins[i : i + _FFT_BATCH], self.bins)
            ref = self.up[index] * np.exp(2j * np.pi * freq[:, None] * index / self.size)
            amplitude = np.mean(samples * ref.conj(), axis=1)
            residual = samples - amplitude[:, None] * ref
            spectrum = fft(residual * taper, axis=1)
            band = np.abs(np.fft.fftfreq(len(index))) < 0.25
            noise += np.sum(np.abs(spectrum[:, band]) ** 2) / (len(index) * np.sum(taper**2))
            signal += np.sum(np.abs(amplitude) ** 2)
        return float(10 * np.log10(max(signal - 2 * noise / len(index), 1e-20) / max(noise, 1e-20)))

    def sfd(self, peaks: _Peaks, first: int, stop: int) -> int | None:
        # A capture-grid window can split a down-chirp. Of the two repeated chirps, at least
        # one window falls wholly inside the SFD, where the down-chirp peak is strongest.
        nearby = np.arange(max(first + 3, stop - 3), min(stop + 5, len(peaks.bins))) * self.size
        if not len(nearby):
            return None
        down = self.peaks(nearby, down=True)
        index = np.argmax(down.power)
        if down.power[index] <= 12 * down.noise[index]:
            return None
        grid = nearby[index]
        up = peaks.bins[max(first, min(stop - 2, grid // self.size - 1))]
        # Timing moves the two peaks in opposite directions, while CFO moves both together.
        # Folding leaves two timing hypotheses per symbol. Test both on the original samples.
        phase = (down.bins[index] - up) % self.bins
        starts = grid + np.rint(phase + np.arange(-4, 3) * self.bins).astype(np.intp)
        starts = starts[(starts >= 3 * self.size) & (starts + 2 * self.size <= len(self.iq))]
        if not len(starts):
            return None
        cfo = _wrap(up + (starts - grid) / 2, self.bins)
        template = self.up * np.exp(-2j * np.pi * cfo[:, None] * self.indices / self.size)
        before = self.iq[starts[:, None] - self.size + self.indices]
        first_down = self.iq[starts[:, None] + self.indices]
        second_down = self.iq[starts[:, None] + self.size + self.indices]
        prior = np.abs(np.sum(before * template, axis=1))
        first_match = np.abs(np.sum(first_down * template, axis=1))
        second_match = np.abs(np.sum(second_down * template, axis=1))
        score = np.minimum(first_match, second_match) - prior
        best = np.argmax(score)
        if score[best] <= 0.25 * np.sqrt(down.power[index]):
            return None
        return int(starts[best])

    def frame(self, sfd: int) -> LoraFrame | None:
        data_start = sfd + round(_SFD_SYMBOLS * self.size)
        edge = self.size // 32
        available = (len(self.iq) - data_start + edge) // self.size
        if available < _HEADER_SYMBOLS:
            return None
        # Count backward until the up-chirps no longer share the preamble's peak.
        starts = np.arange(sfd - 3 * self.size, -edge - 1, -self.size)
        up_bin = self.peaks(starts[:1]).bins[0]
        count = 0
        for i in range(0, len(starts), _FFT_BATCH):
            up = self.peaks(starts[i : i + _FFT_BATCH])
            good = (np.abs(_wrap(up.bins - up_bin, self.bins)) <= 1) & (up.power > 12 * up.noise)
            end = np.flatnonzero(~good)
            count += int(end[0]) if len(end) else len(good)
            if len(end):
                break
            up_bin = up.bins[-1]
        if count < _MIN_PREAMBLE:
            return None
        preamble = self.peaks(starts[:count])
        snr = self.preamble_snr(starts[:count], preamble.bins)
        down_bins = self.peaks(sfd + self.size * np.arange(2), down=True).bins
        # Keep up peaks near their first value before fitting across the circular FFT axis.
        preamble_bins = preamble.bins[0] + _wrap(preamble.bins - preamble.bins[0], self.bins)
        slope, intercept = np.polyfit(-np.arange(count), preamble_bins, 1)
        sync_bins = self.peaks(sfd - self.size * np.array([2, 1])).bins
        net = np.rint(sync_bins - intercept - slope * np.array([1, 2])).astype(int) % self.bins
        sync_shifts = (int(net[0]), int(net[1]))
        sync_word = _read_sync_word(sync_shifts, self.bins)

        data_bin = intercept + slope * (3 + _SFD_SYMBOLS)
        cfo_bin = _wrap(intercept + 3 * slope, self.bins)
        cfo_bin = _wrap(cfo_bin + np.mean(_wrap(down_bins - cfo_bin, self.bins)) / 2, self.bins)
        ldro = ldro_for(self.sf, self.bw)
        header_shifts = self.data_shifts(data_start, _HEADER_SYMBOLS, data_bin, slope, cfo_bin, ldro)
        header = lora_codec.decode_header(header_shifts, sf=self.sf)
        header_ok = header.checksum_ok and 1 <= header.cr <= 4
        shifts = header_shifts
        decoded = None
        drift = None
        if header_ok:
            count_symbols = lora_codec.symbol_count(
                header.length, sf=self.sf, cr=header.cr, has_crc=header.has_crc, ldro=ldro
            )
            count_symbols = min(count_symbols, available)
            if count_symbols - _HEADER_SYMBOLS >= 8:
                data_bins = self.peaks(data_start + np.arange(count_symbols) * self.size).bins - data_bin
                slope, offset = self.drift(data_bins, slope, preamble_bins - intercept, ldro)
                data_bin += offset
                drift = slope * 1e6 / self.bins
            if count_symbols > _HEADER_SYMBOLS:
                shifts = self.data_shifts(data_start, count_symbols, data_bin, slope, cfo_bin, ldro)
                shifts[:_HEADER_SYMBOLS] = header_shifts
            decoded = lora_codec.decode(shifts, sf=self.sf, ldro=ldro)
            if decoded is not None and decoded.crc_ok is False:
                # Carrier drift shifts the FFT peak just as clock drift does, but it
                # doesn't rotate the two frequency branches relative to one another.
                # If coherent combining fails CRC, try combining their powers instead.
                retry = self.data_shifts(data_start, count_symbols, data_bin, slope, cfo_bin, ldro, coherent=False)
                retry[:_HEADER_SYMBOLS] = header_shifts
                recovered = lora_codec.decode(retry, sf=self.sf, ldro=ldro)
                if recovered is not None and recovered.crc_ok is True:
                    shifts, decoded = retry, recovered

        return LoraFrame(
            t0_s=max(0, sfd - (count + 2) * self.size) / (2 * self.bw),
            sf=self.sf,
            bw_hz=self.bw,
            ldro=ldro,
            preamble_symbols=count,
            sync_word=sync_word,
            sync_shifts=sync_shifts,
            header_ok=header_ok,
            length=header.length if header_ok else None,
            cr=header.cr if header_ok else None,
            has_crc=header.has_crc if header_ok else None,
            crc_ok=decoded.crc_ok if decoded else None,
            payload=decoded.payload if decoded else b"",
            cfo_hz=float(cfo_bin * self.bw / self.bins),
            drift_ppm=drift,
            snr_db=snr,
            symbols=len(shifts),
            time_on_air_s=(count + 2 + _SFD_SYMBOLS + len(shifts)) * self.bins / self.bw,
            fixed_bits=decoded.fixed_bits if decoded else 0,
            parity_errors=decoded.parity_errors if decoded else 0,
            shifts=shifts.tolist(),
        )

    def data_shifts(
        self,
        start: int,
        count: int,
        data_bin: float,
        slope: float,
        cfo_bin: float,
        ldro: bool,
        *,
        coherent: bool = True,
    ) -> np.ndarray:
        # Evaluate only legal shifts at the predicted fractional frequency. Their two FFT
        # components come from opposite sides of the chirp's frequency wrap.
        shifts = np.arange(self.bins)
        before = 1 - shifts / self.bins
        after = 1 - before
        scale = np.hypot(before, after)
        out = np.empty(count, dtype=int)
        for i in range(0, count, _FFT_BATCH):
            index = np.arange(i, min(i + _FFT_BATCH, count))
            windows = self.windows(start + index * self.size)
            center = _wrap(data_bin + slope * index, self.bins)
            rotate = np.exp(-2j * np.pi * center[:, None] * self.indices / self.size).astype(np.complex64)
            spectrum = fft(windows * self.down * rotate, axis=1)
            lower = spectrum[:, : self.bins]
            upper = spectrum[:, self.bins :]
            if coherent:
                phase = np.exp(2j * np.pi * (center - cfo_bin))
                score = np.abs(lower * before + upper * after * phase[:, None]) / scale
            else:
                score = np.abs(lower) ** 2 + np.abs(upper) ** 2
            reduced = np.ones(len(index), dtype=bool) if ldro else index < _HEADER_SYMBOLS
            out[index[reduced]] = 1 + 4 * np.argmax(score[reduced, 1::4], axis=1)
            out[index[~reduced]] = np.argmax(score[~reduced], axis=1)
        return out

    def drift(self, bins: np.ndarray, slope: float, preamble: np.ndarray, ldro: bool) -> tuple[float, float]:
        # The noisy fractional peak errors wrap at the legal shift spacing. Combine them
        # with the preamble's earlier measurements so a short payload cannot skew the fit.
        index = np.arange(len(bins))
        steps = np.full(len(bins), 4 if ldro else 1)
        steps[:_HEADER_SYMBOLS] = 4
        errors = bins - 1 - index * slope
        period = steps[-1]
        payload = slice(_HEADER_SYMBOLS, None)
        pre_index = -np.arange(len(preamble)) - (3 + _SFD_SYMBOLS)
        pre_error = preamble - (pre_index + 3 + _SFD_SYMBOLS) * slope
        # A slope error can push the last symbols across a whole bin. Find the slope
        # on the circular residuals near the preamble estimate before assigning bins.
        phase = np.exp(2j * np.pi * errors[payload] / period)
        fft_size = next_fast_len(8 * len(phase))
        resolution = period / fft_size
        uncertainty = np.linalg.norm(pre_error) / (
            np.sqrt(len(preamble) - 2) * np.linalg.norm(pre_index - pre_index.mean())
        )
        radius = min(fft_size // 2, int(np.ceil(4 * uncertainty / resolution)))
        plausible = np.arange(-radius, radius + 1)
        peak = np.argmax(np.abs(fft(phase, n=fft_size)[plausible]))
        error_slope = plausible[peak] * resolution
        corrected = phase * np.exp(-2j * np.pi * error_slope * index[payload] / period)
        offset = np.angle(np.sum(corrected)) * period / (2 * np.pi)
        fit_index = np.r_[pre_index, index]
        weights = np.r_[np.full(len(preamble), 2), np.ones(len(bins))]
        for _ in range(3):
            predicted = offset + error_slope * index
            residual = predicted + _wrap(errors - predicted, steps)
            error_slope, offset = np.polyfit(fit_index, np.r_[pre_error, residual], 1, w=weights)
        return float(slope + error_slope), float(offset)


def _resample(iq: np.ndarray, rate: int, bw: int) -> np.ndarray:
    target = 2 * bw
    divisor = gcd(rate, target)
    up, down = target // divisor, rate // divisor
    # Allow for CFO while removing noise that would fold into the new Nyquist band.
    width = max(up, down)
    taps = firwin(24 * width + 1, 0.875 / width, window=("kaiser", 5)).astype(np.float32)
    if up == down:
        return np.convolve(iq, taps, mode="full")[len(taps) // 2 : len(taps) // 2 + len(iq)]
    return resample_poly(iq, up, down, window=taps)


def scan(
    iq: np.ndarray,
    rate: int,
    *,
    bws=SEARCH_BANDWIDTHS,
    sfs=range(7, 13),
    sync_words: tuple[int, ...] | None = None,
    max_frames: int = 16,
) -> ScanResult:
    result = ScanResult([], None, [])
    iq = np.asarray(iq, dtype=np.complex64)
    if not len(iq):
        return result
    sfs = tuple(sfs)
    for bw in bws:
        if rate < 2 * bw:
            continue
        samples = _resample(iq, rate, bw)
        for sf in sfs:
            channel = _Channel(samples, bw, sf)
            if len(samples) < _MIN_PREAMBLE * channel.size:
                continue
            peaks = channel.peaks(np.arange(0, len(samples) - channel.size + 1, channel.size))
            consumed = -1
            for first, stop in channel.preambles(peaks):
                if stop <= consumed:
                    continue
                sfd = channel.sfd(peaks, first, stop)
                frame = channel.frame(sfd) if sfd is not None else None
                if frame is None:
                    run = slice(first, stop)
                    snr = channel.snr(_Peaks(peaks.bins[run], peaks.power[run], peaks.noise[run]))
                    t0_s = first * channel.size / (2 * bw)
                    chirps = stop - first
                else:
                    snr = frame.snr_db
                    t0_s = frame.t0_s
                    chirps = frame.preamble_symbols
                if result.best is None or snr > result.best["snr_db"]:
                    result.best = {
                        "sf": sf,
                        "bw_hz": bw,
                        "t0_s": t0_s,
                        "snr_db": snr,
                        "chirps": chirps,
                    }
                if frame is None or sfd is None:
                    continue
                consumed = sfd / channel.size + _SFD_SYMBOLS + frame.symbols
                if sync_words is not None and frame.sync_word not in sync_words:
                    continue
                if any(abs(frame.t0_s - other.t0_s) < (1 << other.sf) / other.bw_hz for other in result.frames):
                    continue
                result.frames.append(frame)

    result.frames.sort(key=lambda frame: frame.t0_s)
    result.frames = result.frames[:max_frames]
    if any(abs(frame.cfo_hz) >= 0.24 * frame.bw_hz for frame in result.frames):
        result.notes.append("CFO near ±BW/4: the integer bin may be wrong")
    return result
