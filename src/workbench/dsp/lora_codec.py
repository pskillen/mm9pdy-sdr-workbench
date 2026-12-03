"""Bit-level LoRa codec, following LoRaPHY (jkadbear, MIT) and Xu et al.,
'From Demodulation to Decoding', ACM TOSN 2022.
"""

from dataclasses import dataclass

import numpy as np


def _whitening() -> bytes:
    state = 255
    out = []
    for _ in range(255):
        out.append(state)
        state = ((state << 1) | ((state >> 7 ^ state >> 5 ^ state >> 4 ^ state >> 3) & 1)) & 255
    return bytes(out)


WHITENING = _whitening()
_CHECKSUM = (0xF00, 0x8E1, 0x49A, 0x257, 0x12F)


def whiten(data: bytes) -> bytes:
    if len(data) > 255:
        raise ValueError("payload exceeds 255 bytes")
    return bytes(a ^ b for a, b in zip(data, WHITENING, strict=False))


def payload_crc(payload: bytes) -> bytes:
    if not payload:
        return b"\0\0"
    if len(payload) == 1:
        return bytes((payload[0], 0))
    crc = 0
    for byte in payload[:-2]:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ (0x1021 if crc & 0x8000 else 0)) & 0xFFFF
    return bytes(((crc & 255) ^ payload[-1], (crc >> 8) ^ payload[-2]))


def _validate(sf: int, cr: int) -> None:
    if not 7 <= sf <= 12 or not 1 <= cr <= 4:
        raise ValueError("SF must be 7–12 and CR must be 1–4")


def symbol_count(length: int, *, sf: int, cr: int, has_crc: bool = True, ldro: bool = False) -> int:
    _validate(sf, cr)
    if not 0 <= length <= 255:
        raise ValueError("length must be 0–255")
    numerator = 2 * length - sf + 7 + 4 * has_crc
    width = sf - 2 * ldro
    return 8 + (4 + cr) * max(0, -(-numerator // width))


def _header_nibbles(length: int, cr: int, has_crc: bool) -> list[int]:
    value = length << 4 | cr << 1 | has_crc
    checksum = sum(((value & mask).bit_count() & 1) << (4 - i) for i, mask in enumerate(_CHECKSUM))
    return [length >> 4, length & 15, cr << 1 | has_crc, checksum >> 4, checksum & 15]


def _hamming(nibble: int, cr: int) -> int:
    def parity(mask: int) -> int:
        return (nibble & mask).bit_count() & 1

    if cr == 1:
        return nibble | parity(15) << 4
    result = nibble | parity(7) << 4 | parity(14) << 5
    if cr >= 3:
        result |= parity(11) << 6
    if cr == 4:
        result |= parity(13) << 7
    return result


def _unhamming(word: int, cr: int) -> tuple[int, int, int]:
    nibble = word & 15
    if cr <= 2:
        return nibble, 0, int(word != _hamming(nibble, cr))
    syndrome = (((word >> 6) & 1) ^ ((nibble & 11).bit_count() & 1)) << 2
    syndrome |= (((word >> 4) & 1) ^ ((nibble & 7).bit_count() & 1)) << 1
    syndrome |= ((word >> 5) & 1) ^ ((nibble & 14).bit_count() & 1)
    fix = {3: 4, 5: 8, 6: 1, 7: 2}.get(syndrome, 0)
    # Count any corrected single-bit error, including parity bits.
    corrected = int(bool(syndrome) or (cr == 4 and word != _hamming(nibble, cr)))
    return nibble ^ fix, corrected, 0


def _interleave(words: list[int], rdd: int) -> list[int]:
    width = len(words)
    return [sum(((words[(row + bit) % width] >> bit) & 1) << row for row in range(width)) for bit in range(rdd)]


def _deinterleave(symbols: list[int], width: int) -> list[int]:
    words = [0] * width
    for bit, symbol in enumerate(symbols):
        for row in range(width):
            words[(row + bit) % width] |= ((symbol >> row) & 1) << bit
    return words


def _gray_inverse(value: int) -> int:
    result = value
    while value:
        value >>= 1
        result ^= value
    return result


def encode(payload: bytes, *, sf: int, cr: int, has_crc: bool = True, ldro: bool = False) -> np.ndarray:
    count = symbol_count(len(payload), sf=sf, cr=cr, has_crc=has_crc, ldro=ldro)
    width = sf - 2 * ldro
    nibbles = _header_nibbles(len(payload), cr, has_crc)
    data = whiten(payload) + (payload_crc(payload) if has_crc else b"")
    for byte in data:
        nibbles.extend((byte & 15, byte >> 4))
    needed = sf - 2 + (count - 8) // (4 + cr) * width
    nibbles.extend([15] * max(0, needed - len(nibbles)))
    words = [_hamming(n, 4 if i < sf - 2 else cr) for i, n in enumerate(nibbles[:needed])]
    values = _interleave(words[: sf - 2], 8)
    for i in range(sf - 2, needed, width):
        values.extend(_interleave(words[i : i + width], 4 + cr))
    return np.array(
        [(_gray_inverse(v) * (4 if i < 8 or ldro else 1) + 1) % (1 << sf) for i, v in enumerate(values)], dtype=np.int64
    )


@dataclass(frozen=True)
class Header:
    length: int
    cr: int
    has_crc: bool
    checksum_ok: bool


@dataclass(frozen=True)
class Decoded:
    header: Header
    payload: bytes
    crc_ok: bool | None
    fixed_bits: int
    parity_errors: int


def _header(shifts: np.ndarray, sf: int) -> tuple[Header, list[int], int]:
    values = [int(s) // 4 for s in shifts[:8]]
    words = _deinterleave([v ^ (v >> 1) for v in values], sf - 2)
    decoded = [_unhamming(w, 4) for w in words]
    n = [x[0] for x in decoded]
    length, cr, has_crc = n[0] * 16 + n[1], n[2] >> 1, bool(n[2] & 1)
    expected = _header_nibbles(length, cr, has_crc)
    return (
        Header(length, cr, has_crc, n[3] & 1 == expected[3] and n[4] == expected[4]),
        n[5:],
        sum(x[1] for x in decoded),
    )


def decode_header(shifts: np.ndarray, *, sf: int) -> Header:
    _validate(sf, 1)
    if len(shifts) < 8:
        raise ValueError("at least eight shifts required")
    return _header(shifts, sf)[0]


def decode(shifts: np.ndarray, *, sf: int, ldro: bool) -> Decoded | None:
    _validate(sf, 1)
    if len(shifts) < 8:
        return None
    header, nibbles, fixed = _header(shifts, sf)
    if not header.checksum_ok or not 1 <= header.cr <= 4:
        return None
    count = symbol_count(header.length, sf=sf, cr=header.cr, has_crc=header.has_crc, ldro=ldro)
    if len(shifts) < count:
        return None
    errors = 0
    rdd = 4 + header.cr
    for i in range(8, count, rdd):
        values = [int(s) // 4 if ldro else (int(s) - 1) % (1 << sf) for s in shifts[i : i + rdd]]
        words = _deinterleave([v ^ (v >> 1) for v in values], sf - 2 * ldro)
        for word in words:
            nibble, correction, error = _unhamming(word, header.cr)
            nibbles.append(nibble)
            fixed += correction
            errors += error
    data = bytes(nibbles[i] | nibbles[i + 1] << 4 for i in range(0, 2 * (header.length + 2 * header.has_crc), 2))
    payload = whiten(data[: header.length])
    crc_ok = data[header.length : header.length + 2] == payload_crc(payload) if header.has_crc else None
    return Decoded(header, payload, crc_ok, fixed, errors)
