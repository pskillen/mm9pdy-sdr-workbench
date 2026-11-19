# ruff: noqa: F841
"""2-FSK tone estimate and frame decode for the messaging spike.

The air format is inferred from the BK4819-class driver, not from a decoded
on-air capture. See `INFERENCE` and the note attached to every result.

Driver facts used here (msg_fsk.c and the UV-K5 messenger comments):

- Direct FM FSK, not audio AFSK. Register 0x40 deviation field is 850; that
  number is not a calibrated hertz value, so the tones are measured.
- Bit rates 450 and 1200 (also 700 on the driver). Register 0x72.
- Preamble length field 15 means 16 bytes. Preamble type 0 follows the MSB of
  sync byte 0 (`0x30`, MSB clear), which the messenger comment ties to 0x55.
- Sync word `30 72 57 6C` (registers 0x5A / 0x5B). Scramble and invert are off
  (register 0x59 base `0x00F8`).
- Then 16, 44 or 128 payload bytes and a 2-byte CRC (register 0x5C `0x5665`,
  CRC on; messenger's CRC-off value is `0x5625`).
- Payload: version 1, length, sequence uint16 little-endian, then
  `MM9PDY TEST nnn` padded with spaces.

CRC polynomial, init and byte order are not stated in the driver. The 0x5C
init field is the CCITT family (0x0000 / 0xFFFF / 0x1D0F). The decoder tries
those, plus a reflected CRC, both CRC endiannesses, both bit orders and both
tone polarities. Synthetic captures are built as MSB-first, high tone = 1,
CRC-16/CCITT-FALSE over the payload only, CRC high byte first.
"""

from __future__ import annotations

import numpy as np

SYNC = bytes.fromhex("3072576C")
LENGTHS = (16, 44, 128)
INFERENCE = (
    "Inferred until a real capture decodes: MSB-first bits, high tone is 1, "
    "16 × 0x55 preamble, CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF) over the "
    "payload only, CRC high byte first. The decoder also tries the other bit "
    "order, tone polarity and the CCITT inits."
)

# Fraction of samples that must sit on one of the two tones. A voice sine
# (arcsine histogram) lands near 0.5; a square FSK waveform lands above 0.8.
FSK_OCCUPANCY = 0.65


def crc16(data: bytes, poly: int, init: int, reflect: bool = False) -> int:
    crc = init & 0xFFFF
    for byte in data:
        if reflect:
            byte = int(f"{byte:08b}"[::-1], 2)
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ poly) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    if reflect:
        crc = int(f"{crc:016b}"[::-1], 2)
    return crc


# Name, poly, init, reflected. Endianness of the two transmitted bytes is tried separately.
CRC_VARIANTS = (
    ("ccitt-false", 0x1021, 0xFFFF, False),
    ("xmodem", 0x1021, 0x0000, False),
    ("aug-ccitt", 0x1021, 0x1D0F, False),
    ("kermit", 0x1021, 0x0000, True),
)


def build_payload(length: int, seq: int) -> bytes:
    """The spike's frame body: version, length, sequence, padded test text."""
    if length not in LENGTHS:
        raise ValueError("length must be 16, 44 or 128")
    seq &= 0xFFFF
    buf = bytearray(length)
    buf[0] = 1
    buf[1] = length
    buf[2] = seq & 0xFF
    buf[3] = (seq >> 8) & 0xFF
    text = f"MM9PDY TEST {seq % 1000:03d}"
    for i in range(length - 4):
        buf[4 + i] = ord(text[i]) if i < len(text) else ord(" ")
    return bytes(buf)


def append_crc(payload: bytes) -> bytes:
    crc = crc16(payload, 0x1021, 0xFFFF, False)
    return payload + bytes((crc >> 8, crc & 0xFF))


def build_frame(length: int, seq: int) -> bytes:
    """Preamble + sync + payload + CRC, using the inferred conventions."""
    return bytes([0x55]) * 16 + SYNC + append_crc(build_payload(length, seq))


def bytes_to_bits(data: bytes, msb_first: bool = True) -> np.ndarray:
    bits = np.empty(len(data) * 8, np.uint8)
    for i, byte in enumerate(data):
        for k in range(8):
            shift = 7 - k if msb_first else k
            bits[i * 8 + k] = (byte >> shift) & 1
    return bits


def _sync_patterns() -> dict[str, np.ndarray]:
    return {
        "msb": bytes_to_bits(SYNC, True),
        "lsb": bytes_to_bits(SYNC, False),
    }


_PATTERNS = _sync_patterns()


def _median_filter(x: np.ndarray, width: int = 5) -> np.ndarray:
    if len(x) < width:
        return x
    pad = width // 2
    xp = np.pad(x, pad, mode="edge")
    view = np.lib.stride_tricks.sliding_window_view(xp, width)
    return np.median(view, axis=1)


def _two_tones(freq: np.ndarray) -> tuple[float, float] | None:
    lo, hi = np.percentile(freq, [2, 98])
    if hi - lo < 400:
        return None
    # Pad the histogram so a tone that sits on the percentile is not stuck in an
    # edge bin, which the peak picker never treats as a peak.
    pad = max(80.0, float(hi - lo) * 0.08)
    hist, edges = np.histogram(freq, bins=120, range=(float(lo - pad), float(hi + pad)))
    kernel = np.array([1, 2, 3, 2, 1], np.float64)
    kernel /= kernel.sum()
    smooth = np.convolve(hist, kernel, mode="same")
    peaks = []
    for i in range(1, len(smooth) - 1):
        if smooth[i] >= smooth[i - 1] and smooth[i] >= smooth[i + 1] and smooth[i] > smooth.max() * 0.15:
            peaks.append(i)
    if len(peaks) < 2:
        return None
    peaks.sort(key=lambda i: smooth[i], reverse=True)
    chosen = [peaks[0]]
    for peak in peaks[1:]:
        if abs(peak - chosen[0]) >= 4:
            chosen.append(peak)
            break
    if len(chosen) < 2:
        return None
    tones = tuple(sorted(0.5 * (edges[i] + edges[i + 1]) for i in chosen))
    return float(tones[0]), float(tones[1])


def _occupancy(freq: np.ndarray, low: float, high: float) -> float:
    sep = abs(high - low)
    band = 0.12 * sep
    near = (np.abs(freq - low) <= band) | (np.abs(freq - high) <= band)
    return float(near.mean())


def _bit_period(freq: np.ndarray, mid: float, sample_rate: float) -> float | None:
    centred = freq - mid
    idx = np.where(centred[:-1] * centred[1:] <= 0)[0]
    if len(idx) < 8:
        return None
    den = centred[idx] - centred[idx + 1]
    good = np.abs(den) > 1e-6
    idx, den = idx[good], den[good]
    if len(idx) < 8:
        return None
    crossings = idx + centred[idx] / den
    intervals = np.diff(crossings)
    intervals = intervals[intervals > 2]
    if len(intervals) < 6:
        return None
    short = intervals[intervals <= np.percentile(intervals, 40) * 1.5]
    if len(short) < 4:
        short = intervals
    period = float(np.median(short))
    multiples = np.clip(np.rint(intervals / period), 1, 16)
    refined = float(np.median(intervals / multiples))
    bitrate = sample_rate / refined
    if not 200 <= bitrate <= 4000:
        return None
    return refined


def _pack(bits: np.ndarray, msb_first: bool) -> bytes:
    n = len(bits) // 8
    out = bytearray(n)
    chunk = bits[: n * 8].reshape(n, 8)
    if msb_first:
        weights = 1 << np.arange(7, -1, -1)
    else:
        weights = 1 << np.arange(0, 8)
    return bytes((chunk * weights).sum(axis=1).astype(np.uint8))


def _find_sync(bits: np.ndarray, pattern: np.ndarray) -> int:
    if len(bits) < len(pattern):
        return -1
    corr = np.correlate(bits.astype(np.float32) * 2 - 1, pattern.astype(np.float32) * 2 - 1, mode="valid")
    hits = np.flatnonzero(corr >= len(pattern) - 0.5)
    return int(hits[0]) if len(hits) else -1


def _parse_body(raw: bytes) -> dict:
    """Interpret bytes after the sync word. CRC may or may not check."""
    result = {
        "payload_hex": raw[:130].hex(),
        "crc_ok": False,
        "crc": None,
        "length": None,
        "version": raw[0] if raw else None,
        "sequence": None,
        "text": "",
    }
    if len(raw) < 4:
        return result
    length = raw[1]
    if raw[0] != 1 or length not in LENGTHS or len(raw) < length + 2:
        # Still show whatever ASCII is sitting there so a near-miss is visible.
        result["text"] = "".join(chr(b) if 32 <= b < 127 else "." for b in raw[:64])
        return result
    body, crc_bytes = raw[:length], raw[length : length + 2]
    result["length"] = length
    result["payload_hex"] = body.hex()
    result["sequence"] = body[2] | (body[3] << 8)
    result["text"] = "".join(chr(b) if 32 <= b < 127 else "." for b in body[4:])
    # A 16-byte frame has 12 text bytes, so the three digits (text positions 12–14) do not fit.
    # 44- and 128-byte frames carry "MM9PDY TEST nnn" and then spaces. Same as msg_frame_build.
    result["text_stripped"] = result["text"].rstrip(" ")
    for name, poly, init, reflect in CRC_VARIANTS:
        calc = crc16(body, poly, init, reflect)
        for endian, label in (("big", name), ("little", name + "-le")):
            if int.from_bytes(crc_bytes, endian) == calc:
                result["crc_ok"] = True
                result["crc"] = label
                return result
    return result


def _empty(reason: str, **extra) -> dict:
    out = {
        "inferred": True,
        "looks_like_fsk": False,
        "sync_found": False,
        "note": INFERENCE,
        "reason": reason,
    }
    out.update(extra)
    return out


def inspect(freq_hz: np.ndarray, sample_rate: float) -> dict:
    """Estimate tones and bit rate, then search for the sync word.

    `freq_hz` is instantaneous frequency relative to the channel, one sample
    per `sample_rate` hertz (the FM demod at the decimated rate).
    """
    freq = np.asarray(freq_hz, np.float64)
    if len(freq) < 256:
        return _empty("too short")
    freq = _median_filter(freq, 5)
    tones = _two_tones(freq)
    if tones is None:
        return _empty("no two-tone histogram")
    low, high = tones
    occupy = _occupancy(freq, low, high)
    base = {
        "tone_low_hz": round(low),
        "tone_high_hz": round(high),
        "tone_separation_hz": round(high - low),
        "occupancy": round(occupy, 2),
    }
    if occupy < FSK_OCCUPANCY:
        return _empty("tones are not a square FSK waveform", **base)
    period = _bit_period(freq, 0.5 * (low + high), sample_rate)
    if period is None:
        return _empty("no bit clock", looks_like_fsk=True, **base)
    bitrate = sample_rate / period
    found = _search(freq, low, high, period, sample_rate)
    result = {
        "inferred": True,
        "looks_like_fsk": True,
        "sync_found": found is not None,
        "tone_low_hz": round(low),
        "tone_high_hz": round(high),
        "tone_separation_hz": round(high - low),
        "bit_rate": round(bitrate, 1),
        "occupancy": round(occupy, 2),
        "note": INFERENCE,
    }
    if found is None:
        result["reason"] = "sync word not found"
        return result
    result.update(found)
    return result


def _search(freq: np.ndarray, low: float, high: float, period: float, sample_rate: float) -> dict | None:
    mid = 0.5 * (low + high)
    best = None
    phases = np.linspace(0.0, period, 8, endpoint=False)
    for scale in np.arange(0.97, 1.0301, 0.002):
        step = period * scale
        nbits = int((len(freq) - step) / step)
        if nbits < 48:
            continue
        rate = round(sample_rate / step, 1)
        for phase in phases:
            idx = phase + step / 2.0 + np.arange(nbits) * step
            ii = np.clip(np.rint(idx).astype(int), 0, len(freq) - 1)
            sample = freq[ii]
            for polarity, name in ((sample > mid, "high_is_1"), (sample < mid, "high_is_0")):
                bits = polarity.astype(np.uint8)
                for order, pattern in _PATTERNS.items():
                    at = _find_sync(bits, pattern)
                    if at < 0:
                        continue
                    parsed = _parse_body(_pack(bits[at + len(pattern) :], order == "msb"))
                    cand = {"bit_order": order, "polarity": name, "bit_rate": rate, **parsed}
                    score = (1 if parsed["crc_ok"] else 0, 1 if parsed["length"] else 0)
                    if best is None or score > best[0]:
                        best = (score, cand)
                        if score[0]:
                            return cand
    return None if best is None else best[1]
