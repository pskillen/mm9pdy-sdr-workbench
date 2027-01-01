"""Analog FM voice measurements: the gate's band powers, deviation, CTCSS, DCS and the audio figures.

Pure numpy and scipy, no I/O. Everything works on a key-up's frequency-discriminator signal in hertz at 48 kHz (the
`KeyAudio.core_freq` of `workbench.analysis.keyup_audio`). See src/workbench/analysis/builtins/fm.md.
"""

from __future__ import annotations

import numpy as np
from scipy import signal

RATE = 48_000
AUDIO_RATE = 16_000  # the voice figures are measured here (0 to 8 kHz)
SUB_RATE = 2400  # the sub-audible tone and DCS are measured here
VOICE_BAND = (300.0, 3000.0)
SUB_BAND = (30.0, 300.0)
GUARD_BAND = (4000.0, 8000.0)  # above the voice: only discriminator noise lives here on a clean signal
# Discriminator noise rises as f². Integrate across the audio and guard bands.
GUARD_TO_VOICE = (3000**3 - 300**3) / (8000**3 - 4000**3)
PEAK_CUT_HZ = 4000.0  # the deviation is read under this, so discriminator noise does not set the peak
BLOCK_S = 0.02

# The 50 tones radios offer: the 38 of TIA-603 and the 12 extra ones most sets add.
CTCSS_TONES = (
    67.0, 69.3, 71.9, 74.4, 77.0, 79.7, 82.5, 85.4, 88.5, 91.5, 94.8, 97.4, 100.0, 103.5, 107.2, 110.9, 114.8, 118.8,
    123.0, 127.3, 131.8, 136.5, 141.3, 146.2, 151.4, 156.7, 159.8, 162.2, 165.5, 167.9, 171.3, 173.8, 177.3, 179.9,
    183.5, 186.2, 189.9, 192.8, 196.6, 199.5, 203.5, 206.5, 210.7, 218.1, 225.7, 229.1, 233.6, 241.8, 250.3, 254.1,
)  # fmt: skip
CTCSS_SEARCH_HZ = (60.0, 260.0)
CTCSS_TOLERANCE_HZ = 1.0  # a measured tone this close to a standard one is that tone
CTCSS_MIN_DEV_HZ = 40.0
CTCSS_MIN_SHARE = 0.5  # of the power between 30 and 300 Hz
CTCSS_MIN_PROMINENCE = 30.0  # the tone's line over the median of the search band, in power

DCS_BIT_RATE = 134.4
DCS_GENERATOR = 0xC75  # Golay (23,12): x^11 + x^10 + x^6 + x^5 + x^4 + x^2 + 1
DCS_MAX_S = 4.0
DCS_MIN_WINDOWS = 30  # sliding 23-bit windows needed: about 0.4 s of signal
DCS_MIN_SHARE = 0.6  # of them that must be Golay code words
DCS_MIN_DEV_HZ = 40.0
# The 104 codes radios offer, as three octal digits. No two are rotations of one another's code word.
DCS_CODES = tuple(
    int(code, 8)
    for code in (  # noqa: SIM905
        "023 025 026 031 032 036 043 047 051 053 054 065 071 072 073 074 114 115 116 122 125 131 132 134 143 145 152 "
        "155 156 162 165 172 174 205 212 223 225 226 243 244 245 246 251 252 255 261 263 265 266 271 274 306 311 315 "
        "325 331 332 343 346 351 356 364 365 371 411 412 413 423 431 432 445 446 452 454 455 462 464 465 466 503 506 "
        "516 523 526 532 546 565 606 612 624 627 631 632 654 662 664 703 712 723 731 732 734 743 754"
    ).split()
)
_MASK23 = (1 << 23) - 1


def _mod2(value: int, generator: int) -> int:
    size = generator.bit_length()
    while value.bit_length() >= size:
        value ^= generator << (value.bit_length() - size)
    return value


def dcs_word(code: int) -> int:
    """The 23-bit DCS word of a code (0 to 0o777): bits 0-8 the code, bits 9-11 the fixed 100, bits 12-22 the Golay
    parity. Bit 0 goes on air first. Code 023 is 0x763813."""
    data = 0x800 | (code & 0x1FF)
    return (_mod2(data << 11, DCS_GENERATOR) << 12) | data


_SYNDROME = np.array([_mod2(1 << k, DCS_GENERATOR) for k in range(23)], np.int64)


def dcs_read(word: int) -> list[int]:
    """The standard codes a 23-bit word (any rotation of a code word, as caught off air) stands for: every rotation
    that has the fixed 100 and is on the list. One code on a healthy signal."""
    found = []
    for shift in range(23):
        turned = ((word >> shift) | (word << (23 - shift))) & _MASK23
        code = turned & 0x1FF
        if (turned >> 9) & 7 == 4 and code in DCS_CODES and dcs_word(code) == turned:
            found.append(code)
    return sorted(set(found))


def dcs_wave(code: int, n: int, rate: float, inverted: bool = False) -> np.ndarray:
    """`n` samples at `rate` of a code's NRZ wave, +1 for a 1 bit (-1 when `inverted`), repeating."""
    word = dcs_word(code)
    bits = np.array([(word >> k) & 1 for k in range(23)], float) * 2 - 1
    which = (np.arange(n) * DCS_BIT_RATE / rate).astype(np.int64) % 23
    return -bits[which] if inverted else bits[which]


def band_powers(freq: np.ndarray, rate: int = RATE) -> dict:
    """Welch power (Hz^2) of the discriminator in the sub-audible, voice and guard bands, for the gate."""
    f, psd = signal.welch(freq - np.mean(freq), rate, nperseg=min(4096, len(freq)))
    step = f[1] - f[0]

    def inside(band: tuple[float, float]) -> float:
        return float(psd[(f >= band[0]) & (f < band[1])].sum() * step)

    return {"sub": inside(SUB_BAND), "voice": inside(VOICE_BAND), "guard": inside(GUARD_BAND)}


def clock_line(
    freq: np.ndarray, rate: int, baud: float, tolerance_hz: float = 48.0, *, band: tuple[float, float] = (1500, 12000)
) -> float:
    """How far a symbol clock line at `baud` stands above the median of the squared derivative's spectrum (by default
    1.5 to 12 kHz). Voice reads 3 to 8; 4-level FSK at that rate reads tens to hundreds."""
    d = np.diff(freq) ** 2
    d -= d.mean()
    n = 1 << int(np.ceil(np.log2(max(len(d), 2))))
    spectrum = np.abs(np.fft.rfft(d * np.hanning(len(d)), n))
    f = np.fft.rfftfreq(n, 1 / rate)
    median = float(np.median(spectrum[(f > band[0]) & (f < band[1])]))
    near = spectrum[np.abs(f - baud) <= tolerance_hz]
    return float(near.max() / median) if median > 0 and len(near) else 0.0


def tone_share(freq: np.ndarray, rate: int = RATE) -> float:
    """The share of the discriminator's power (30 Hz to 6 kHz) within 30 Hz of its strongest line: near 1 on a
    steady test tone, small on voice and on data."""
    x = freq - np.mean(freq)
    spectrum = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
    f = np.fft.rfftfreq(len(x), 1 / rate)
    band = (f >= 30) & (f <= 6000)
    total = float(spectrum[band].sum())
    if total <= 0:
        return 0.0
    peak = f[band][int(np.argmax(spectrum[band]))]
    return float(spectrum[band & (np.abs(f - peak) <= 30)].sum() / total)


def sine_peak(low: np.ndarray, noise: float) -> float | None:
    """Fit a steady sine under 4 kHz. Reject extra modulation above the noise."""
    window = np.hanning(len(low))
    spectrum = np.abs(np.fft.rfft(low * window))
    k = int(np.argmax(spectrum))
    if k <= 1 or k >= len(spectrum) - 1:
        return None
    a, b, c = spectrum[k - 1 : k + 2]
    # Three-bin Hann frequency interpolation.
    frequency = k + 2 * (c - a) / (a + 2 * b + c)
    reference = np.exp(2j * np.pi * frequency * np.arange(len(low)) / len(low))
    amplitude = 2 * np.mean(low * reference.conj())
    residual = np.sqrt(np.mean((low - (amplitude * reference).real) ** 2))
    if residual > max(0.01 * abs(amplitude), 1.25 * noise):
        return None
    return float(abs(amplitude))


def split(freq: np.ndarray, rate: int = RATE) -> tuple[float, np.ndarray, np.ndarray, np.ndarray]:
    """The discriminator as (carrier offset, deviation under 4 kHz at 16 kHz, voice band 300-3000 Hz at 16 kHz,
    sub-audible band under 300 Hz at 2400 Hz), the offset (the mean) removed from all three."""
    offset = float(np.mean(freq))
    audio = signal.resample_poly(freq - offset, 1, rate // AUDIO_RATE)
    low = signal.sosfiltfilt(signal.butter(6, PEAK_CUT_HZ, fs=AUDIO_RATE, output="sos"), audio)
    voice = signal.sosfiltfilt(signal.butter(4, VOICE_BAND, "bandpass", fs=AUDIO_RATE, output="sos"), audio)
    sub = signal.resample_poly(freq - offset, 1, rate // SUB_RATE)
    sub = signal.sosfiltfilt(signal.butter(6, SUB_BAND[1], fs=SUB_RATE, output="sos"), sub)
    return offset, low, voice, sub


def filtered_audio(centred: np.ndarray, rate: int = RATE) -> np.ndarray:
    """Suppress the sub-audible band on the playback copy, with no delay or gain normalisation."""
    # Two passes give >= 70 dB rejection through 260 Hz (including 254.1 Hz CTCSS)
    # and <= 0.1 dB ripple from 300 Hz up. Keep the original sample clock for A/B playback.
    sos = signal.iirdesign(VOICE_BAND[0], CTCSS_SEARCH_HZ[1], 0.05, 35, fs=rate, output="sos")
    return signal.sosfiltfilt(sos, centred)


def find_ctcss(sub: np.ndarray, rate: int = SUB_RATE) -> dict | None:
    """A steady sub-audible tone in `sub`, or None. `{"measured_hz", "tone_hz" (the standard tone within 1 Hz, or
    None), "dev_hz" (its peak deviation), "share", "prominence"}`."""
    if len(sub) < rate // 5:
        return None
    window = np.hanning(len(sub))
    n = 1 << int(np.ceil(np.log2(8 * len(sub))))
    spectrum = np.abs(np.fft.rfft(sub * window, n))
    f = np.fft.rfftfreq(n, 1 / rate)
    search = (f >= CTCSS_SEARCH_HZ[0]) & (f <= CTCSS_SEARCH_HZ[1])
    k = int(np.flatnonzero(search)[np.argmax(spectrum[search])])
    a, b, c = spectrum[k - 1 : k + 2]
    bend = a - 2 * b + c
    measured = float((k + (0.5 * (a - c) / bend if bend else 0.0)) * rate / n)
    # split applies the low pass twice, once in each direction.
    sos = signal.butter(6, SUB_BAND[1], fs=rate, output="sos")
    _, gain = signal.sosfreqz(sos, worN=[measured], fs=rate)
    dev = float(2 * b / window.sum() / abs(gain[0]) ** 2)
    power = spectrum**2
    wide = (f >= SUB_BAND[0]) & (f <= SUB_BAND[1])
    width = 2.0 * rate / len(sub) + 0.5  # the Hann main lobe
    share = float(power[wide & (np.abs(f - measured) <= width)].sum() / power[wide].sum())
    prominence = float(power[k] / np.median(power[search]))
    if dev < CTCSS_MIN_DEV_HZ or share < CTCSS_MIN_SHARE or prominence < CTCSS_MIN_PROMINENCE:
        return None
    nearest = min(CTCSS_TONES, key=lambda tone: abs(tone - measured))
    return {
        "measured_hz": measured,
        "tone_hz": nearest if abs(nearest - measured) <= CTCSS_TOLERANCE_HZ else None,
        "dev_hz": dev,
        "share": share,
        "prominence": prominence,
    }


def find_dcs(sub: np.ndarray, rate: int = SUB_RATE) -> dict | None:
    """A DCS code in `sub`, or None. Bits are sliced at 134.4 bit/s on every sample phase; the phase whose sliding
    23-bit windows are most often Golay code words wins, and the most common word is read with `dcs_read`.

    `{"code", "inverted", "alias", "dev_hz", "share"}`: `code` is read with a positive shift as a 1 where that gives
    a standard code, else with the bits inverted (`inverted` true). `alias` is the code the same signal is when read
    the other way round (most codes have one: 023 inverted is 047), or None."""
    sub = sub[: int(DCS_MAX_S * rate)]
    per_bit = rate / DCS_BIT_RATE
    count = int(len(sub) / per_bit) - 1
    if count - 22 < DCS_MIN_WINDOWS:
        return None
    best = None
    for phase in range(int(np.ceil(per_bit))):
        at = np.rint(phase + np.arange(count) * per_bit).astype(np.int64)
        at = at[at < len(sub)]
        bits = (sub[at] > 0).astype(np.int64)
        windows = len(bits) - 22
        words = np.zeros(windows, np.int64)
        syndrome = np.zeros(windows, np.int64)
        for k in range(23):
            part = bits[k : k + windows]
            words |= part << k
            syndrome ^= part * _SYNDROME[k]
        valid = (syndrome == 0) & (words != 0) & (words != _MASK23)
        share = float(valid.mean())
        if best is None or share > best[0]:
            best = (share, words[valid], float(np.median(np.abs(sub[at]))))
    share, words, dev = best
    if share < DCS_MIN_SHARE or dev < DCS_MIN_DEV_HZ:
        return None
    values, counts = np.unique(words, return_counts=True)
    word = int(values[np.argmax(counts)])
    normal, flipped = dcs_read(word), dcs_read(word ^ _MASK23)
    if not normal and not flipped:
        return None
    return {
        "code": (normal or flipped)[0],
        "inverted": not normal,
        "alias": flipped[0] if normal and flipped else None,
        "dev_hz": dev,
        "share": share,
    }


def block_peaks(x: np.ndarray, rate: int, points: int = 300) -> tuple[np.ndarray, float]:
    """The peak of |x| in equal blocks of at least 20 ms, at most `points` of them: (peaks, block length in s)."""
    size = max(int(BLOCK_S * rate), -(-len(x) // points))
    n = len(x) // size
    if n == 0:
        return np.zeros(0), size / rate
    return np.abs(x[: n * size]).reshape(n, size).max(axis=1), size / rate


def audio_snr(voice: np.ndarray, rate: int = AUDIO_RATE) -> tuple[float | None, float]:
    """The voice band's power in its loudest tenth of 20 ms blocks over its quietest tenth, in dB, and the spread
    itself. None when the two are under 6 dB apart or there are under 20 blocks: no pauses to read the noise in."""
    size = int(BLOCK_S * rate)
    n = len(voice) // size
    if n < 20:
        return None, 0.0
    power = np.sort((voice[: n * size].reshape(n, size) ** 2).mean(axis=1))
    tenth = max(n // 10, 1)
    quiet, loud = float(power[:tenth].mean()), float(power[-tenth:].mean())
    if quiet <= 0:
        return None, float("inf")
    spread = 10 * np.log10(loud / quiet)
    return (float(spread) if spread >= 6.0 else None), float(spread)


def audio_spectrum(freq: np.ndarray, rate: int = RATE) -> tuple[np.ndarray, np.ndarray]:
    """Welch power spectral density of the discriminator from 0 to 8 kHz: (frequencies, Hz^2 per Hz)."""
    f, psd = signal.welch(freq - np.mean(freq), rate, nperseg=min(8192, len(freq)))
    keep = f <= 8000
    return f[keep], psd[keep]


def audio_shape(f: np.ndarray, psd: np.ndarray, skip_hz: float | None) -> dict:
    """From the audio spectrum: the frequency under which 99 % of the power between 300 Hz and 6 kHz lies, the share
    of that power above 3 kHz, and the share of the power from 30 Hz to 3 kHz that is under 300 Hz, the bins within
    4 Hz of `skip_hz` (the sub-audible tone) left out."""
    band = (f >= 300) & (f <= 6000)
    total = float(psd[band].sum())
    cumulative = np.cumsum(psd[band])
    bandwidth = float(f[band][int(np.searchsorted(cumulative, 0.99 * total))]) if total > 0 else float("nan")
    above = float(psd[band & (f > 3000)].sum() / total) if total > 0 else float("nan")
    keep = np.ones(len(f), bool) if skip_hz is None else np.abs(f - skip_hz) > 4.0
    low = float(psd[keep & (f >= 30) & (f < 300)].sum())
    whole = low + float(psd[(f >= 300) & (f <= 3000)].sum())
    return {"bandwidth_hz": bandwidth, "above_3k_share": above, "low_share": low / whole if whole > 0 else float("nan")}
