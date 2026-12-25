"""Air bits only: an independent dPMR encoder written from ETSI TS 102 490 V1.9.1 (clauses 4.2.2, 5.1 to 5.3, 6.1,
7.1 to 7.8 and Annex A). No Workbench imports, and nothing shared with `workbench.dsp.dpmr`: the Hamming code is
the generator matrix multiplied out, the CRC is polynomial long division, the interleave is the matrix written and
read, and the scrambler is the recurrence of x^9 + x^5 + 1."""

import numpy as np

FS1, FS2, FS3 = "57FF5F75D577", "5FF77D", "7DDFF5"
# Table 7.1: X7..1 (identity) then C3..C0, one row per data bit.
GENERATOR = np.array(
    [
        [1, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 0],
        [0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1],
        [0, 0, 1, 0, 0, 0, 0, 0, 1, 0, 1, 0],
        [0, 0, 0, 1, 0, 0, 0, 0, 0, 1, 0, 1],
        [0, 0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1],
        [0, 0, 0, 0, 0, 1, 0, 0, 1, 1, 0, 0],
        [0, 0, 0, 0, 0, 0, 1, 0, 0, 1, 1, 0],
        [0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 1, 1],
    ]
)


def bits(x, n):
    return [int(b) for b in f"{x:0{n}b}"]


def hexbits(text):
    return bits(int(text, 16), 4 * len(text))


def dibits(b):
    return np.array(b).reshape(-1, 2) @ [2, 1]


def remainder(b, n, poly):
    """Long division of the message, shifted up n places, by the generator polynomial (its x^n term included)."""
    v = int("".join(map(str, b)), 2) << n
    while v.bit_length() > n:
        v ^= poly << (v.bit_length() - n - 1)
    return bits(v, n)


def pn(n):
    """s[i] = s[i-5] xor s[i-9], the nine stages all ones to start (clause 7.4)."""
    s = [1] * 9
    while len(s) < n:
        s.append(s[-5] ^ s[-9])
    return s[:n]


def coded(info, crc_bits, poly, columns=None):
    """CRC, Hamming (12,8) per byte, the 12-row interleave when `columns` is given, then the scrambler."""
    whole = np.array(info + remainder(info, crc_bits, poly)).reshape(-1, 8)
    blocks = whole @ GENERATOR % 2  # one 12-bit block per byte
    if columns:
        # Written into the matrix down its columns (each block is a column), read along its rows.
        matrix = np.zeros((12, columns), int)
        for column, block in enumerate(blocks):
            matrix[:, column] = block
        out = matrix.reshape(-1)
    else:
        out = blocks.reshape(-1)
    return (out ^ np.array(pn(len(out)))).tolist()


def cch(fn, half, mode=0, version=0, comms=1, sld=0):
    info = bits(fn, 2) + bits(half, 12) + bits(mode, 3) + bits(version, 2) + bits(comms, 2) + [0, 0] + bits(sld, 18)
    return coded(info, 7, 0x89, 6)  # x^7 + x^3 + 1


def header(called, own, kind=0, mode=0, version=0, comms=1, info=0):
    fields = bits(kind, 4) + bits(called, 24) + bits(own, 24) + bits(mode, 3) + bits(version, 2) + bits(comms, 2)
    return coded(fields + [0, 0] + bits(info, 11), 8, 0x107, 10)  # x^8 + x^2 + x + 1


def end(kind=0, ack=0, wait=0, status=0):
    return coded(bits(kind, 2) + bits(ack, 2) + bits(wait, 4) + bits(status, 5) + [0] * 4, 7, 0x89)


def b2(digits):
    """Annex A, clause A.2.1.1.6.1: seven characters, the last four to base 11 with * worth 10."""
    weights = [1464100, 146410, 14641, 1331, 121, 11, 1]
    return sum("0123456789*".index(c) * w for c, w in zip(digits, weights, strict=True))


def call(rng, superframes=2, called=0x01FFFF, own=0x01FFFF, code="577577", mode=0, version=0, comms=1, sld=0):
    """`[(label, dibits)]` for a direct voice call: H (preamble, FS1, HI0, channel code, HI1), V payload frames with
    random vocoder bits, E (FS3 and the end block twice). Also returns the vocoder bits, frame by frame."""
    cc = hexbits(code)
    hi = header(called, own, mode=mode, version=version, comms=comms)
    parts = [("H", dibits(hexbits("5F") * 9 + hexbits(FS1) + hi + cc + hi))]
    halves = [called >> 12, called & 0xFFF, own >> 12, own & 0xFFF]
    voice = []
    for _ in range(superframes):
        for fn in range(4):
            tch = rng.integers(0, 2, 288).tolist()
            voice.append(tch)
            lead = cc if fn % 2 else hexbits(FS2)
            parts.append(("V", dibits(lead + cch(fn, halves[fn], mode, version, comms, sld) + tch)))
    parts.append(("E", dibits(hexbits(FS3) + end() * 2)))
    return parts, voice
