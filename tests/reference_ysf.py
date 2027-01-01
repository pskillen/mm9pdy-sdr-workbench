"""Independent YSF wire data and file-only modulation, from Yaesu v1.02 §§3–4."""

import numpy as np

from tests import reference_modulation


def _divide(n, poly):
    while n.bit_length() >= poly.bit_length():
        n ^= poly << (n.bit_length() - poly.bit_length())
    return n


def _coded(data, *, fich=False, bad_crc=False):
    if not fich:
        state = 0x1C9
        mask = 0
        for _ in range(len(data) * 8):
            mask = mask << 1 | (state & 1)
            state = state >> 1 | (((state ^ (state >> 4)) & 1) << 8)
        data = (int.from_bytes(data, "big") ^ mask).to_bytes(len(data), "big")
    check = _divide(int.from_bytes(data, "big") << 16, 0x11021) ^ 65535 ^ bad_crc
    bits = "".join(f"{byte:08b}" for byte in data) + f"{check:016b}"
    if fich:
        words = []
        for i in range(0, 48, 12):
            word = int(bits[i : i + 12], 2) << 11
            word |= _divide(word, 0xC75)
            words.append(f"{word:023b}{word.bit_count() % 2}")
        bits = "".join(words)
    b = [0] * 4 + list(map(int, bits)) + [0] * 4
    air = np.zeros(len(b) - 4, np.uint8)
    width = len(air) // 20
    for i in range(len(air)):
        d4, d3, d2, d1, x = b[i : i + 5]
        air[i % width * 20 + i // width] = 2 * (x ^ d3 ^ d4) + (x ^ d1 ^ d2 ^ d4)
    return air


def frame(fi=1, dt=2, fn=0, dg=23, narrow=False, src="MM9PDY", dst="ALL", bad_fich=False, bad_csd=False, cm=0):
    control = bytes([fi * 64 + 32 + 4 * cm, fn * 8 + 5, 64 * narrow + dt, dg])
    payload = np.random.default_rng(100 * fi + 10 * dt + fn).integers(0, 4, (5, 72), dtype=np.uint8)
    calls = [s.ljust(10).encode() for s in (dst, src, "GB3GL", "GB3CS")]
    if fi in (0, 2) or (dt == 1 and fn == 0):
        payload[:, :36] = _coded(calls[0] + calls[1], bad_crc=bad_csd).reshape(5, 36)
        payload[:, 36:] = _coded(calls[2] + calls[3]).reshape(5, 36)
    elif dt == 0 and fn < 2:
        payload[:, :36] = _coded(calls[2 * fn] + calls[2 * fn + 1], bad_crc=bad_csd).reshape(5, 36)
    elif dt == 2 and fn < 4:
        payload[:, :20] = _coded(calls[fn], bad_crc=bad_csd).reshape(5, 20)
    sync = [3, 1, 1, 0, 1, 3, 0, 1, 3, 0, 2, 1, 1, 2, 0, 3, 1, 0, 3, 1]
    return np.concatenate([sync, _coded(control, fich=True, bad_crc=bad_fich), payload.ravel()]).astype(np.uint8)


def capture(dt=2, narrow=False, count=6, **kwargs):
    frames = [
        frame(fi, dt, fn, narrow=narrow, **kwargs) for fi, fn in [(0, 0), *((1, k % 6) for k in range(count)), (2, 0)]
    ]
    return reference_modulation.signal("ysf", frames, "rrc", scale=0.5 if narrow else 1)
