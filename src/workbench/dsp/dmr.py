"""DMR (ETSI TS 102 361-1 / -2) burst decode: SYNC search, slot type, colour code, LC, embedded LC and a bit-error estimate.

Pure numpy and scipy, no I/O, like `dsp/m17.py`. Written from the ETSI text alone ("-1" is TS 102 361-1 V2.7.1, "-2" is
TS 102 361-2 V2.5.1) and the project's spec-only prototype; every table and constant names its clause. Nothing here
was taken from any other decoder.

Bits are lists or arrays of 0/1, first-transmitted first. `inspect` takes the 192 kS/s frequency-discriminator signal
(`dsp.fsk4.front_end`'s `full`) and returns what it found; `fsk4` maps that to values. See docs/features/analysis/fsk4.md.
"""

from __future__ import annotations

import itertools
from collections import Counter

import numpy as np
from scipy import signal

from workbench.dsp.fsk4 import F4, SPS, rrc_taps

BURST_SYMBOLS = 132  # 4.2.2: 264 bits
SLOT_SYMBOLS = 144  # 30 ms
SYNC_AT = 54  # symbol index of the SYNC's first symbol inside a burst (Table E.1: L12 ...)
OUTER_HZ = 1944.0  # 10.2.2.1
MIN_SCORE = 0.92  # normalised correlation for a SYNC hit
GRID_TOLERANCE = 2.0  # symbols: a hit further than this from the slot grid is not a burst

# 9.1.1 Table 9.2: SYNC patterns (48 bits).
SYNC = {
    "bs_voice": 0x755FD7DF75F7,
    "bs_data": 0xDFF57D75DF5D,
    "ms_voice": 0x7F7D5DD57DFD,
    "ms_data": 0xD5D7F77FD757,
    "ms_rc": 0x77D55F7DFD77,
    "dm1_voice": 0x5D577F7757FF,
    "dm1_data": 0xF7FDD5DDFD55,
    "dm2_voice": 0x7DFFD5F55D5F,
    "dm2_data": 0xD7557F5FF7F5,
}
SYNC_LABEL = {  # 4.3: what the owner reads
    "bs_voice": "BS sourced",
    "bs_data": "BS sourced",
    "ms_voice": "MS sourced",
    "ms_data": "MS sourced",
    "ms_rc": "MS sourced (reverse channel)",
    "dm1_voice": "TDMA direct, slot 1",
    "dm1_data": "TDMA direct, slot 1",
    "dm2_voice": "TDMA direct, slot 2",
    "dm2_data": "TDMA direct, slot 2",
}

# 9.3.6 Table 9.22: Data Type.
DATA_TYPES = {
    0: "PI header",
    1: "voice LC header",
    2: "terminator with LC",
    3: "CSBK",
    4: "MBC header",
    5: "MBC continuation",
    6: "data header",
    7: "rate 1/2 data",
    8: "rate 3/4 data",
    9: "idle",
    10: "rate 1 data",
    11: "unified single block data",
}
# B.3.12 Table B.21: Data Type CRC masks (those whose payload is BPTC(196,96) with a 16- or 24-bit check).
CRC_MASK = {0: 0x6969, 1: 0x969696, 2: 0x999999, 3: 0xA5A5, 4: 0xAAAA, 6: 0xCCCC, 11: 0x3333}
RS_TYPES = (1, 2)  # voice LC header, terminator with LC: RS(12,9)
CRC_TYPES = (0, 3, 6)  # PI header, CSBK, data header: CRC-CCITT over 80 bits

# 10.2.2.1 Table 10.3: dibit (bit 1, bit 0) -> symbol.
_DIBIT_TO_SYMBOL = {(0, 1): 3, (0, 0): 1, (1, 0): -1, (1, 1): -3}
_SYMBOL_BITS = {3: (0, 1), 1: (0, 0), -1: (1, 0), -3: (1, 1)}


def int_bits(value: int, n: int) -> list[int]:
    return [(value >> (n - 1 - i)) & 1 for i in range(n)]


def bits_int(bits) -> int:
    v = 0
    for b in bits:
        v = (v << 1) | int(b)
    return v


def bits_to_symbols(bits) -> np.ndarray:
    return np.array([_DIBIT_TO_SYMBOL[(int(bits[i]), int(bits[i + 1]))] for i in range(0, len(bits), 2)])


def symbols_to_bits(symbols) -> list[int]:
    out: list[int] = []
    for s in symbols:
        out.extend(_SYMBOL_BITS[int(s)])
    return out


def sync_symbols(name: str) -> np.ndarray:
    return bits_to_symbols(int_bits(SYNC[name], 48))


# --- Linear block codes from their generator matrices (B.3). Row i of G is the i-th data bit in transmit order. ---


def _rows(text: str) -> list[list[int]]:
    return [[int(c) for c in line.split()] for line in text.strip().splitlines()]


GOLAY_20_8 = _rows("""
1 0 0 0 0 0 0 0 0 0 1 1 1 1 0 1 1 0 1 0
0 1 0 0 0 0 0 0 1 1 0 1 1 0 0 1 1 0 0 1
0 0 1 0 0 0 0 0 0 1 1 0 1 1 0 0 1 1 0 1
0 0 0 1 0 0 0 0 0 0 1 1 0 1 1 0 0 1 1 1
0 0 0 0 1 0 0 0 1 1 0 1 1 1 0 0 0 1 1 0
0 0 0 0 0 1 0 0 1 0 1 0 1 0 0 1 0 1 1 1
0 0 0 0 0 0 1 0 1 0 0 1 0 0 1 1 1 1 1 0
0 0 0 0 0 0 0 1 1 0 0 0 1 1 1 0 1 0 1 1
""")  # B.3.1 Table B.11

QR_16_7 = _rows("""
1 0 0 0 0 0 0 0 0 1 0 0 1 1 1 1
0 1 0 0 0 0 0 1 0 0 0 1 1 1 1 0
0 0 1 0 0 0 0 1 1 0 1 1 0 1 1 1
0 0 0 1 0 0 0 1 1 1 1 0 0 0 1 0
0 0 0 0 1 0 0 1 1 1 0 0 1 0 0 1
0 0 0 0 0 1 0 0 1 1 1 0 0 1 0 1
0 0 0 0 0 0 1 0 0 1 1 1 0 0 1 1
""")  # B.3.2 Table B.12

HAMMING_13_9 = _rows("""
1 0 0 0 0 0 0 0 0 1 1 1 1
0 1 0 0 0 0 0 0 0 1 1 1 0
0 0 1 0 0 0 0 0 0 0 1 1 1
0 0 0 1 0 0 0 0 0 1 0 1 0
0 0 0 0 1 0 0 0 0 0 1 0 1
0 0 0 0 0 1 0 0 0 1 0 1 1
0 0 0 0 0 0 1 0 0 1 1 0 0
0 0 0 0 0 0 0 1 0 0 1 1 0
0 0 0 0 0 0 0 0 1 0 0 1 1
""")  # B.3.4 Table B.14

HAMMING_15_11 = _rows("""
1 0 0 0 0 0 0 0 0 0 0 1 0 0 1
0 1 0 0 0 0 0 0 0 0 0 1 1 0 1
0 0 1 0 0 0 0 0 0 0 0 1 1 1 1
0 0 0 1 0 0 0 0 0 0 0 1 1 1 0
0 0 0 0 1 0 0 0 0 0 0 0 1 1 1
0 0 0 0 0 1 0 0 0 0 0 1 0 1 0
0 0 0 0 0 0 1 0 0 0 0 0 1 0 1
0 0 0 0 0 0 0 1 0 0 0 1 0 1 1
0 0 0 0 0 0 0 0 1 0 0 1 1 0 0
0 0 0 0 0 0 0 0 0 1 0 0 1 1 0
0 0 0 0 0 0 0 0 0 0 1 0 0 1 1
""")  # B.3.4 Table B.15

HAMMING_16_11 = _rows("""
1 0 0 0 0 0 0 0 0 0 0 1 0 0 1 1
0 1 0 0 0 0 0 0 0 0 0 1 1 0 1 0
0 0 1 0 0 0 0 0 0 0 0 1 1 1 1 1
0 0 0 1 0 0 0 0 0 0 0 1 1 1 0 0
0 0 0 0 1 0 0 0 0 0 0 0 1 1 1 0
0 0 0 0 0 1 0 0 0 0 0 1 0 1 0 1
0 0 0 0 0 0 1 0 0 0 0 0 1 0 1 1
0 0 0 0 0 0 0 1 0 0 0 1 0 1 1 0
0 0 0 0 0 0 0 0 1 0 0 1 1 0 0 1
0 0 0 0 0 0 0 0 0 1 0 0 1 1 0 1
0 0 0 0 0 0 0 0 0 0 1 0 0 1 1 1
""")  # B.3.4 Table B.16


class Block:
    """A systematic binary block code [I | P] with nearest-codeword (small k) or syndrome (Hamming) decoding."""

    def __init__(self, rows):
        self.g = np.array(rows, np.uint8)
        self.k, self.n = self.g.shape
        self.p = self.g[:, self.k :]
        self._table = None
        h = np.concatenate([self.p.T, np.eye(self.n - self.k, dtype=np.uint8)], axis=1)  # H = [P^T | I]
        self.h = h
        self._single = {tuple(h[:, i]): i for i in range(self.n)}

    def encode(self, data) -> list[int]:
        d = np.array(data, np.uint8)
        return [int(v) for v in d] + [int(v) for v in (d @ self.p) % 2]

    def table(self) -> np.ndarray:
        if self._table is None:
            words = np.array(
                [[(i >> (self.k - 1 - b)) & 1 for b in range(self.k)] for i in range(1 << self.k)], np.uint8
            )
            self._table = np.concatenate([words, (words @ self.p) % 2], axis=1)
        return self._table

    def nearest(self, word) -> tuple[list[int], int]:
        """Exact nearest codeword (k <= 8): (data bits, Hamming distance = bit errors)."""
        w = np.array(word, np.uint8)
        dist = (self.table() != w).sum(axis=1)
        best = int(np.argmin(dist))
        return [int(v) for v in self.table()[best, : self.k]], int(dist[best])

    def hamming(self, word) -> tuple[list[int], int | None]:
        """Single-error syndrome decoding: (corrected word, errors corrected 0 or 1), or (word, None) when the error
        is detected but not correctable."""
        w = np.array(word, np.uint8)
        s = tuple(int(v) for v in (self.h @ w) % 2)
        if not any(s):
            return [int(v) for v in w], 0
        i = self._single.get(s)
        if i is None:
            return [int(v) for v in w], None
        w[i] ^= 1
        return [int(v) for v in w], 1


GOLAY = Block(GOLAY_20_8)
QR = Block(QR_16_7)
H139 = Block(HAMMING_13_9)
H1511 = Block(HAMMING_15_11)
H1611 = Block(HAMMING_16_11)

# --- B.3.6 Reed-Solomon (12,9) over GF(2^8), primitive polynomial x^8+x^4+x^3+x^2+1 (B.14). ---

_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]
RS_G = [1, 0x0E, 0x38, 0x40]  # B.10: g(x) = x^3 + 0E x^2 + 38 x + 40


def _gmul(a: int, b: int) -> int:
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def rs_parity(msg: bytes) -> bytes:
    """x^3 m(x) mod g(x); msg[0] is the highest-degree symbol (Table B.18's first and last rows are the tests)."""
    reg = [0, 0, 0]
    for m in msg:
        f = m ^ reg[0]
        reg = [reg[1] ^ _gmul(f, RS_G[1]), reg[2] ^ _gmul(f, RS_G[2]), _gmul(f, RS_G[3])]
    return bytes(reg)


def rs_check(code: bytes) -> tuple[bytes | None, int]:
    """Decode a 12-octet RS(12,9,4) word: corrects one symbol. Returns (the 9 message octets or None, symbols fixed)."""

    def syndrome(j: int) -> int:
        s = 0
        for c in code:
            s = _gmul(s, _EXP[j]) ^ c
        return s

    s1, s2, s3 = syndrome(1), syndrome(2), syndrome(3)
    if s1 == s2 == s3 == 0:
        return bytes(code[:9]), 0
    if s1 == 0 or s2 == 0:
        return None, 0
    k = (_LOG[s2] - _LOG[s1]) % 255  # the error is at power x^k
    e = _EXP[(_LOG[s1] - k) % 255]
    if _gmul(e, _EXP[(3 * k) % 255]) != s3 or k >= 12:
        return None, 0
    fixed = bytearray(code)
    fixed[11 - k] ^= e
    return bytes(fixed[:9]), 1


def crc_ccitt(bits) -> int:
    """B.3.8: CRC-CCITT, G(x) = x^16 + x^12 + x^5 + 1, register cleared, bits shifted in first-transmitted first, the
    remainder inverted."""
    reg = 0
    for b in bits:
        top = ((reg >> 15) & 1) ^ int(b)
        reg = (reg << 1) & 0xFFFF
        if top:
            reg ^= 0x1021
    return reg ^ 0xFFFF


# --- B.1.1 BPTC(196,96) ---


def bptc_encode(info96) -> list[int]:
    """96 info bits I(95)..I(0) -> 196 transmitted bits, TX(195) first (B.1.1, Tables B.2 and B.3)."""
    data = [0, 0, 0] + [int(b) for b in info96]  # R(2) R(1) R(0) then I(95)...
    m = np.zeros((13, 15), np.uint8)
    for r in range(9):
        m[r, :] = H1511.encode(data[11 * r : 11 * r + 11])
    for c in range(15):
        m[:, c] = H139.encode(m[:9, c])
    flat = [0] + [int(v) for v in m.reshape(-1)]  # R(3) is index 0
    tx = [0] * 196
    for index, bit in enumerate(flat):
        tx[(index * 181) % 196] = bit
    return tx


def bptc_decode(tx) -> tuple[list[int], int, bool]:
    """196 received bits (TX(195) first) -> (96 info bits, bits the iteration flipped, every row and column a codeword)."""
    flat = [int(tx[(index * 181) % 196]) for index in range(196)]
    m = np.array(flat[1:], np.uint8).reshape(13, 15)
    original = m.copy()
    for _ in range(4):
        changed = False
        for c in range(15):
            word, fixed = H139.hamming(m[:, c])
            if fixed:
                m[:, c] = word
                changed = True
        for r in range(9):
            word, fixed = H1511.hamming(m[r, :])
            if fixed:
                m[r, :] = word
                changed = True
        if not changed:
            break
    clean = all(not np.any((H139.h @ m[:, c]) % 2) for c in range(15)) and all(
        not np.any((H1511.h @ m[r, :]) % 2) for r in range(9)
    )
    info = [int(v) for v in m[:9, :11].reshape(-1)][3:]
    return info, int((m != original).sum()), clean


# Annex D Table D.2 / Figure D.1: the FEC-encoded Idle message, the self-test of the BPTC tables.
IDLE_INFO = [
    int(c) for c in ("111111111000001111011111000101110011001000001001010011101101000111100111110011011000101010010001")
]

# --- LC (7.1, B.3.11, B.2.1; -2 7.1.1.1 and 7.1.1.2) ---


def lc_bytes(flco: int, dst: int, src: int, options: int = 0, fid: int = 0) -> bytes:
    return bytes([flco & 0x3F, fid, options]) + dst.to_bytes(3, "big") + src.to_bytes(3, "big")


def lc_parse(lc: bytes) -> dict:
    flco = lc[0] & 0x3F
    kind = {0: "group", 3: "private"}.get(flco)
    options = lc[2]
    return {
        "flco": flco,
        "fid": lc[1],
        "call": kind,
        "options": options,
        "privacy": bool(options & 0x40),  # -2 7.2.1
        "dst": int.from_bytes(lc[3:6], "big") if kind else None,
        "src": int.from_bytes(lc[6:9], "big") if kind else None,
    }


def header_info(lc: bytes, data_type: int) -> list[int]:
    """72 LC bits + RS(12,9) parity XOR the Data Type mask (7.1.1, 7.1.2, B.3.12) -> 96 info bits."""
    parity = int.from_bytes(rs_parity(lc), "big") ^ CRC_MASK[data_type]
    return int_bits(int.from_bytes(lc, "big"), 72) + int_bits(parity, 24)


def header_read(info96, data_type: int) -> tuple[bytes | None, int]:
    code = bits_int(info96).to_bytes(12, "big")
    code = code[:9] + (int.from_bytes(code[9:], "big") ^ CRC_MASK[data_type]).to_bytes(3, "big")
    return rs_check(code)


def crc_info(data80, data_type: int) -> list[int]:
    """80 data bits + the masked CRC-CCITT -> 96 info bits (CSBK, PI header, data header)."""
    return [int(b) for b in data80] + int_bits(crc_ccitt(data80) ^ CRC_MASK[data_type], 16)


def crc_ok(info96, data_type: int) -> bool:
    return (crc_ccitt(info96[:80]) ^ CRC_MASK[data_type]) == bits_int(info96[80:])


def embedded_encode(lc: bytes) -> list[list[int]]:
    """72-bit LC -> four 32-bit transmit rows (B.2.1, Figure B.3)."""
    bits = int_bits(int.from_bytes(lc, "big"), 72)
    csb = int_bits(sum(lc) % 31, 5)  # B.3.11
    m = np.zeros((8, 16), np.uint8)
    pos = 0
    for r in range(7):
        if r < 2:
            data = bits[pos : pos + 11]
            pos += 11
        else:
            data = [*bits[pos : pos + 10], csb[r - 2]]
            pos += 10
        m[r] = H1611.encode(data)
    m[7] = m[:7].sum(axis=0) % 2
    stream = [int(v) for v in m.T.reshape(-1)]  # columns top to bottom, left to right
    return [stream[32 * i : 32 * i + 32] for i in range(4)]


def embedded_decode(rows) -> tuple[bytes | None, int, bool]:
    """Four 32-bit rows -> (the LC or None, bit errors counted, checksum ok). Each Hamming(16,11,4) row counts 1 for a
    corrected bit and 2 for a detected double error."""
    stream = [int(b) for row in rows for b in row]
    m = np.array(stream, np.uint8).reshape(16, 8).T.copy()
    errors = 0
    failed = False
    for r in range(7):
        word, fixed = H1611.hamming(m[r])
        if fixed is None:
            errors += 2
            failed = True
        else:
            errors += fixed
            m[r] = word
    if failed or np.any(m[:8].sum(axis=0) % 2):
        return None, errors, False
    bits, cs = [], []
    for r in range(7):
        if r < 2:
            bits += [int(v) for v in m[r, :11]]
        else:
            bits += [int(v) for v in m[r, :10]]
            cs.append(int(m[r, 10]))
    lc = bits_int(bits).to_bytes(9, "big")
    return lc, errors, sum(lc) % 31 == bits_int(cs)


# --- burst construction (4.2.2, 6.1, Annex E): what the SDK's synthetic over is built from ---


def slot_type_bits(cc: int, data_type: int) -> list[int]:
    return GOLAY.encode(int_bits(cc, 4) + int_bits(data_type, 4))  # 9.1.3, B.3.1


def emb_bits(cc: int, lcss: int, pi: int = 0) -> list[int]:
    return QR.encode(int_bits(cc, 4) + [pi] + int_bits(lcss, 2))  # 9.1.2, B.3.2


def data_burst(info96, cc: int, data_type: int, sync: str) -> list[int]:
    """Table E.1: 98 info | slot type 10 | SYNC 48 | slot type 10 | 98 info."""
    tx = bptc_encode(info96)
    st = slot_type_bits(cc, data_type)
    return tx[:98] + st[:10] + int_bits(SYNC[sync], 48) + st[10:] + tx[98:]


def voice_burst(vocoder216, centre48) -> list[int]:
    """Tables E.5 to E.11: vocoder(215..108) | 48-bit centre | vocoder(107..0)."""
    return [int(b) for b in vocoder216[:108]] + [int(b) for b in centre48] + [int(b) for b in vocoder216[108:]]


def embedded_centre(cc: int, lcss: int, row32) -> list[int]:
    e = emb_bits(cc, lcss)
    return e[:8] + [int(b) for b in row32] + e[8:]  # Table E.6: CC PI LCSS QR(8) | 32 | QR(7..0)


_LCSS = {"B": 1, "C": 3, "D": 3, "E": 2}  # 9.3.3: first, continuation, continuation, last fragment


def build_over(
    superframes: int,
    *,
    cc: int = 1,
    src: int = 2351234,
    dst: int = 91,
    group: bool = True,
    sync: str = "ms",
    header: bool = True,
    terminator: bool = True,
    rng: np.random.Generator,
    null_f: bool = True,
) -> list[tuple[str, list[int]]]:
    """(label, 264 bits) for each burst of one voice over: LC header, superframes A to F, terminator with LC. Labels
    are H, A..F and T. The vocoder bits are random, drawn from `rng`."""
    voice_sync = {"ms": "ms_voice", "bs": "bs_voice", "dm1": "dm1_voice", "dm2": "dm2_voice"}[sync]
    data_sync = voice_sync.replace("voice", "data")
    lc = lc_bytes(0 if group else 3, dst, src)
    out: list[tuple[str, list[int]]] = []
    if header:
        out.append(("H", data_burst(header_info(lc, 1), cc, 1, data_sync)))
    rows = embedded_encode(lc)
    for _ in range(superframes):
        for letter in "ABCDEF":
            vocoder = rng.integers(0, 2, 216)
            if letter == "A":
                centre = int_bits(SYNC[voice_sync], 48)
            elif letter == "F":
                centre = embedded_centre(cc, 0, [0] * 32 if null_f else [1] * 32)  # the Null message, D.1
            else:
                centre = embedded_centre(cc, _LCSS[letter], rows["BCDE".index(letter)])
            out.append((letter, voice_burst(vocoder, centre)))
    if terminator:
        out.append(("T", data_burst(header_info(lc, 2), cc, 2, data_sync)))
    return out


# --- the decoder ---

_TEMPLATES = np.array([sync_symbols(name) for name in SYNC], float).T  # 24 x 9
_TEMPLATE_NAMES = list(SYNC)
_TEMPLATE_NORM = np.sqrt((_TEMPLATES**2).sum(axis=0))


def find_syncs(g: np.ndarray, min_score: float = MIN_SCORE) -> list[dict]:
    """Every SYNC hit: the normalised correlation of each Table 9.2 pattern with the symbol stream at each of the 40
    phases. One hit per 12 symbols, the best score kept. Returns hits sorted by sample position (the first SYNC
    symbol's instant), each `{"score", "at", "sync"}`."""
    hits = []
    for phase in range(SPS):
        s = g[phase::SPS]
        if len(s) < 24:
            continue
        windows = np.lib.stride_tricks.sliding_window_view(s, 24)
        energy = np.sqrt((windows**2).sum(axis=1))
        corr = (windows @ _TEMPLATES) / (energy[:, None] * _TEMPLATE_NORM[None, :] + 1e-9)
        for pos, which in zip(*np.nonzero(corr > min_score), strict=True):
            hits.append((float(corr[pos, which]), phase + int(pos) * SPS, _TEMPLATE_NAMES[which]))
    hits.sort(reverse=True)
    kept: list[dict] = []
    for score, at, name in hits:
        if all(abs(at - other["at"]) > 12 * SPS for other in kept):
            kept.append({"score": score, "at": at, "sync": name})
    return sorted(kept, key=lambda h: h["at"])


def _grid(hits: list[dict]) -> tuple[list[dict], float, float]:
    """Keep the hits that sit on one 30 ms slot grid. The strongest hit anchors it; a line through the survivors'
    sample positions against slot number follows a clock that is not exactly 4800 Bd. Returns (kept hits each with
    `slot`, intercept, samples per slot)."""
    if not hits:
        return [], 0.0, float(SLOT_SYMBOLS * SPS)
    anchor = max(hits, key=lambda h: h["score"])
    nominal = SLOT_SYMBOLS * SPS
    slots = np.array([round((h["at"] - anchor["at"]) / nominal) for h in hits], float)
    at = np.array([h["at"] for h in hits], float)
    a, b = float(anchor["at"]), float(nominal)
    keep = np.abs(at - (a + b * slots)) <= GRID_TOLERANCE * SPS
    for _ in range(4):
        if keep.sum() >= 3 and np.ptp(slots[keep]) >= 1:
            b, a = np.polyfit(slots[keep], at[keep], 1)
        slots = np.round((at - a) / b)
        keep = np.abs(at - (a + b * slots)) <= GRID_TOLERANCE * SPS
    kept = []
    for h, slot, ok in zip(hits, slots, keep, strict=True):
        if ok:
            kept.append({**h, "slot": int(slot)})
    if len(kept) >= 2 and np.ptp([h["slot"] for h in kept]) >= 1:
        b, a = np.polyfit([h["slot"] for h in kept], [h["at"] for h in kept], 1)
    return kept, float(a), float(b)


def _payload_cost(y):
    """Blind four-level eye cost outside SYNC. Equiprobable ±1 and ±3 have mean square 5."""
    payload = np.concatenate((y[:SYNC_AT], y[SYNC_AT + 24 :]))
    centred = payload - payload.mean()
    scale = np.sqrt(np.mean(centred**2) / 5)
    if not scale:
        return np.inf
    z = centred / scale
    return float(np.mean(np.minimum((abs(z) - 1) ** 2, (abs(z) - 3) ** 2)))


def _fit_burst(g: np.ndarray, start: float, known: np.ndarray | None, levels: dict | None):
    """132 symbol instants from `start` (the first symbol's sample) with a +-3 sample phase search. The levels (a gain
    and a DC) come from the burst's own SYNC when `known` is given, else from `levels`. Returns (symbols -3/-1/1/3,
    levels, first sample, SYNC decisions at the payload eye or None) or None when the burst runs off the signal."""
    best = eye = None
    for shift in range(-3, 4):
        first = round(start) + shift
        at = first + np.arange(BURST_SYMBOLS) * SPS
        if at[0] < 0 or at[-1] >= len(g):
            continue
        y = g[at]
        if known is not None:
            sync = y[SYNC_AT : SYNC_AT + 24]
            kc = known - known.mean()
            scale = float(np.dot(sync - sync.mean(), kc) / np.dot(kc, kc))
            if scale <= 0:
                continue
            lv = {"scale": scale, "dc": float(sync.mean() - scale * known.mean())}
        else:
            lv = levels
        z = (y - lv["dc"]) / lv["scale"]
        dec = np.clip(2 * np.round((z - 1) / 2) + 1, -3, 3)
        cost = (
            float(np.mean((z[SYNC_AT : SYNC_AT + 24] - known) ** 2))
            if known is not None
            else float(np.mean((z - dec) ** 2))
        )
        if known is not None:
            # Keep the original decode and its timing. Only the SYNC contribution to BER
            # uses this independent phase, with the same gain and DC fit at that phase.
            rank = (_payload_cost(y), abs(first - start))
            if eye is None or rank < eye[0]:
                eye = rank, dec[SYNC_AT : SYNC_AT + 24].astype(int)
        if best is None or cost < best[0]:
            best = (cost, dec.astype(int), lv, first)
    if best is None:
        return None
    cost, symbols, lv, first = best
    return symbols, {**lv, "cost": cost}, first, eye[1] if eye is not None else None


def _decode_data(bits: list[int]) -> dict | None:
    """A data burst's slot type, BPTC payload and checks (6.1, 9.1.3, B.1.1). None when the slot type is not a codeword
    within distance 3."""
    word, distance = GOLAY.nearest(bits[98:108] + bits[156:166])
    if distance > 3:
        return None
    cc, data_type = bits_int(word[:4]), bits_int(word[4:])
    info, fixed, clean = bptc_decode(bits[:98] + bits[166:])
    out = {
        "cc": cc,
        "data_type": data_type,
        "slot_errors": distance,
        "bptc_fixed": fixed,
        "bptc_clean": clean,
        "bptc_counted": False,
        "lc": None,
        "lc_ok": None,
    }
    if clean and data_type in RS_TYPES:
        lc, _ = header_read(info, data_type)
        out["lc_ok"] = lc is not None
        out["bptc_counted"] = lc is not None
        out["lc"] = lc_parse(lc) if lc is not None else None
    elif clean and data_type in CRC_TYPES:
        out["bptc_counted"] = out["crc_ok"] = crc_ok(info, data_type)
    elif clean and data_type == 9:  # Idle (D.1): a fixed message, so it is its own check
        out["bptc_counted"] = info == IDLE_INFO
    return out


def _decode_emb(centre: list[int]) -> dict | None:
    word, distance = QR.nearest(centre[:8] + centre[40:])
    if distance > 2:
        return None
    return {"cc": bits_int(word[:4]), "pi": word[4], "lcss": bits_int(word[5:]), "emb_errors": distance}


def _levels_near(sync_bursts: list[dict], slot: int) -> dict:
    return min(sync_bursts, key=lambda b: abs(b["slot"] - slot))["levels"]


def _period_slots(hits: list[dict]) -> int:
    """2 slots (60 ms, a direct-mode radio) or 1 (30 ms, continuous). Voice SYNCs sit six bursts apart; failing that,
    the gap between consecutive data bursts says it."""
    voice = sorted(h["slot"] for h in hits if h["sync"].endswith("voice"))
    gaps = [b - a for a, b in itertools.pairwise(voice) if b > a]
    if gaps:
        return 1 if min(gaps) <= 6 else 2
    data = sorted(h["slot"] for h in hits)
    gaps = [b - a for a, b in itertools.pairwise(data) if b > a]
    return 1 if gaps and min(gaps) == 1 else 2


def inspect(f192: np.ndarray, alpha: float = 0.2) -> dict:
    """Decode the DMR bursts in a key-up's 192 kS/s discriminator signal.

    Returns a dict: `sync_found`, `bursty` (the carrier drops between bursts: a direct-mode key-up), `period_symbols`
    (288 direct, 144 continuous), `bursts` (each: `t_s`, `slot`, `start`, `kind` voice or data, `sync` (a Table 9.2
    name or None for B to F), `letter` A to F (voice), `sf` (superframe number), `data_type`, `cc`, the per-part error
    counts of the BER estimate, and for a voice burst `vocoder`, its 216 bits with the centre 48 cut out), `instants`
    (the sample of every decoded symbol), `rate_hz` (from the SYNC train), `cc`, `ccs_seen`, `lc`, `lc_from`,
    `lc_ok`, `embedded_ok`, `embedded_blocks`, `ber` (errors, bits, bursts), `ber_parts`, and `notes`."""
    g = signal.fftconvolve(f192, rrc_taps(alpha), "same") if len(f192) >= 48 * SPS else f192
    return _inspect_grid(g, find_syncs(g) if len(g) >= 48 * SPS else [])


def inspect_overs(f192: np.ndarray, regions: list[tuple[int, int]]) -> list[dict]:
    """Split checked calls and incompatible RF candidates before fitting slot clocks.

    RF candidate contexts are half-open discriminator sample ranges. A fade can
    divide one direct-mode call into several candidates. Retain its erasures when
    the voice syncs still share a superframe cadence and no call boundary was read.
    """
    if len(f192) < 48 * SPS:
        return []
    g = signal.fftconvolve(f192, rrc_taps(0.2), "same")
    hits = find_syncs(g)
    grouped: list[list[dict]] = []
    current: list[dict] = []
    last_voice = None
    closed = False
    region = None
    starts = np.array([lo for lo, _ in regions])
    for hit in hits:
        index = int(np.searchsorted(starts, hit["at"], side="right")) - 1
        owner = index if index >= 0 and hit["at"] < regions[index][1] else None
        is_voice = hit["sync"].endswith("voice")
        boundary = _checked_boundary(g, hit) if not is_voice else None
        next_call = boundary == 1 and last_voice is not None
        after_end = closed and (is_voice or boundary == 1)
        split = next_call or after_end
        if current and owner != region and owner is not None:
            anchor = last_voice if is_voice else current[-1]
            cadence = 12 if is_voice else 1
            compatible = anchor is not None and _on_cadence(anchor["at"], hit["at"], cadence)
            split = split or not compatible
        if split:
            grouped.append(current)
            current, last_voice, closed = [], None, False
        current.append(hit)
        region = owner
        if is_voice:
            last_voice = hit
        if boundary == 2:
            closed = True
    if current:
        grouped.append(current)
    if not grouped:
        return []
    limits = [*(group[0]["at"] - SYNC_AT * SPS for group in grouped[1:]), None]
    return [_inspect_grid(g, group, stop=stop) for group, stop in zip(grouped, limits, strict=True)]


def _on_cadence(a: int, b: int, slots: int) -> bool:
    step = slots * SLOT_SYMBOLS * SPS
    gap = b - a
    return abs(gap - round(gap / step) * step) <= GRID_TOLERANCE * SPS


def _checked_boundary(g: np.ndarray, hit: dict) -> int | None:
    known = sync_symbols(hit["sync"]).astype(float)
    fitted = _fit_burst(g, hit["at"] - SYNC_AT * SPS, known, None)
    decoded = _decode_data(symbols_to_bits(fitted[0])) if fitted is not None else None
    if decoded and decoded["lc_ok"]:
        return decoded["data_type"]
    return None


def _inspect_grid(g: np.ndarray, candidates: list[dict], *, stop: int | None = None) -> dict:
    result: dict = {
        "sync_found": False,
        "bursty": True,
        "period_symbols": 2 * SLOT_SYMBOLS,
        "bursts": [],
        "instants": np.zeros(0, np.int64),
        "rate_hz": None,
        "cc": None,
        "ccs_seen": 0,
        "lc": None,
        "lc_from": None,
        "lc_ok": None,
        "embedded_ok": 0,
        "embedded_blocks": 0,
        "ber": (0, 0, 0),
        "ber_parts": {},
        "notes": [],
    }
    hits, a, b = _grid(candidates)
    if not hits:
        return result
    period = _period_slots(hits)
    result["period_symbols"] = period * SLOT_SYMBOLS
    result["bursty"] = period == 2
    sync_bursts: list[dict] = []
    for h in hits:
        known = sync_symbols(h["sync"]).astype(float)
        fitted = _fit_burst(g, a + b * h["slot"] - SYNC_AT * SPS, known, None)
        if fitted is None:
            continue
        symbols, levels, first, eye_sync = fitted
        bits = symbols_to_bits(symbols)
        centre = symbols_to_bits(eye_sync)
        burst = {
            "slot": h["slot"],
            "start": first,
            "sync": h["sync"],
            "levels": levels,
            "score": h["score"],
            "sync_errors": sum(x != y for x, y in zip(centre, int_bits(SYNC[h["sync"]], 48), strict=True)),
            "symbols": symbols,
        }
        if h["sync"].endswith("voice"):
            burst.update(kind="voice", letter="A", vocoder=np.array(bits[:108] + bits[156:], np.uint8))
        else:
            decoded = _decode_data(bits)
            if decoded is None:
                continue
            burst.update(kind="data", **decoded)
        sync_bursts.append(burst)
    if not sync_bursts:
        return result
    cc_votes = Counter(b["cc"] for b in sync_bursts if b["kind"] == "data")
    over_cc = cc_votes.most_common(1)[0][0] if cc_votes else None
    taken = {b["slot"] for b in sync_bursts}
    voice_a = [b for b in sync_bursts if b["kind"] == "voice"]
    followers: list[dict] = []
    candidates = []
    for sf, a_burst in enumerate(voice_a):
        a_burst["sf"] = sf
        for i, letter in enumerate("BCDEF", start=1):
            slot = a_burst["slot"] + i * period
            start = a + b * slot - SYNC_AT * SPS
            if slot in taken or (stop is not None and start + BURST_SYMBOLS * SPS > stop):
                continue
            fitted = _fit_burst(g, start, None, _levels_near(sync_bursts, slot))
            if fitted is None:
                continue
            symbols, levels, first, _ = fitted
            bits = symbols_to_bits(symbols)
            emb = _decode_emb(bits[108:156])
            if emb is None:
                continue
            candidates.append(
                {
                    "slot": slot,
                    "start": first,
                    "sync": None,
                    "levels": levels,
                    "kind": "voice",
                    "letter": letter,
                    "sf": sf,
                    "vocoder": np.array(bits[:108] + bits[156:], np.uint8),
                    "centre": bits[108:156],
                    "symbols": symbols,
                    **emb,
                }
            )
    if over_cc is None:
        votes = Counter(c["cc"] for c in candidates)
        over_cc = votes.most_common(1)[0][0] if votes and votes.most_common(1)[0][1] >= 3 else None
    followers = [c for c in candidates if over_cc is None or c["cc"] == over_cc]
    bursts = sorted([*sync_bursts, *followers], key=lambda b: b["slot"])
    _embedded(bursts, voice_a, result)
    ccs = [bb["cc"] for bb in bursts if "cc" in bb and bb["cc"] is not None]
    result["cc"] = Counter(ccs).most_common(1)[0][0] if ccs else None
    result["ccs_seen"] = len(set(ccs))
    _identity(bursts, result)
    _ber(bursts, result)
    instants = []
    for bb in bursts:
        bb["t_s"] = bb["start"] / F4
        instants.append(bb["start"] + np.arange(BURST_SYMBOLS) * SPS)
        bb.pop("symbols", None)
        bb.pop("centre", None)
    result["sync_found"] = True
    result["bursts"] = bursts
    result["instants"] = np.concatenate(instants) if instants else np.zeros(0, np.int64)
    slots = np.array([bb["slot"] for bb in sync_bursts], float)
    firsts = np.array([bb["start"] for bb in sync_bursts], float)
    if len(sync_bursts) >= 2 and np.ptp(slots) >= 1:
        samples_per_slot = float(np.polyfit(slots, firsts, 1)[0])
        result["rate_hz"] = SLOT_SYMBOLS * F4 / samples_per_slot
    for bb in bursts:
        bb.pop("levels", None)
    return result


def _embedded(bursts: list[dict], voice_a: list[dict], result: dict) -> None:
    """Decode the embedded LC of every superframe whose bursts B to E are all there; sets `embedded` on the A burst."""
    by_sf: dict[int, dict[str, dict]] = {}
    for bb in bursts:
        if bb["kind"] == "voice":
            by_sf.setdefault(bb["sf"], {})[bb["letter"]] = bb
    for a_burst in voice_a:
        got = by_sf.get(a_burst["sf"], {})
        a_burst["embedded"] = None
        if all(letter in got and got[letter].get("centre") for letter in "BCDE"):
            rows = [got[letter]["centre"][8:40] for letter in "BCDE"]
            lc, errors, ok = embedded_decode(rows)
            a_burst["embedded"] = {"errors": errors, "ok": ok, "lc": lc_parse(lc) if lc is not None and ok else None}
        f = got.get("F")
        if f is not None and f.get("centre") is not None:
            ones = int(sum(f["centre"][8:40]))
            f["null_errors"] = ones if ones <= 3 else None


def _identity(bursts: list[dict], result: dict) -> None:
    """The LC of the over: the first RS-good header, else an RS-good terminator, else the most common checksum-good
    embedded Grp or UU LC (-1 7.1)."""
    for data_type, source in ((1, "header"), (2, "terminator")):
        for bb in bursts:
            if bb["kind"] == "data" and bb["data_type"] == data_type and bb.get("lc"):
                result["lc"], result["lc_from"], result["lc_ok"] = bb["lc"], source, True
                break
        if result["lc"]:
            break
    blocks = [bb["embedded"] for bb in bursts if bb["kind"] == "voice" and bb["letter"] == "A" and bb.get("embedded")]
    result["embedded_blocks"] = len(blocks)
    good = [e["lc"] for e in blocks if e["ok"] and e["lc"] and e["lc"]["call"]]
    result["embedded_ok"] = len(good)
    heard = Counter((e["call"], e["src"], e["dst"]) for e in good)
    if good:
        top = heard.most_common(1)[0][0]
        embedded = next(e for e in good if (e["call"], e["src"], e["dst"]) == top)
        if result["lc"] is None:
            result["lc"], result["lc_from"], result["lc_ok"] = embedded, "embedded", False
        elif (embedded["call"], embedded["src"], embedded["dst"]) != (
            result["lc"]["call"],
            result["lc"]["src"],
            result["lc"]["dst"],
        ):
            result["notes"].append("The embedded LC and the LC header name different calls.")
    elif result["lc"] is None and any(bb["kind"] == "data" and bb["data_type"] in RS_TYPES for bb in bursts):
        result["lc_ok"] = False


def _ber(bursts: list[dict], result: dict) -> None:
    """The estimate of 4.8: errors and bits over the parts the public spec protects (never the vocoder bits)."""
    parts = {name: [0, 0] for name in ("sync", "slot_type", "bptc", "emb", "embedded_lc", "null_f")}
    for bb in bursts:
        if bb.get("sync"):
            parts["sync"][0] += bb["sync_errors"]
            parts["sync"][1] += 48
        if bb["kind"] == "data":
            parts["slot_type"][0] += bb["slot_errors"]
            parts["slot_type"][1] += 20
            if bb["bptc_counted"]:
                parts["bptc"][0] += bb["bptc_fixed"]
                parts["bptc"][1] += 196
        elif bb["letter"] != "A":
            parts["emb"][0] += bb["emb_errors"]
            parts["emb"][1] += 16
            if bb["letter"] == "F" and bb.get("null_errors") is not None:
                parts["null_f"][0] += bb["null_errors"]
                parts["null_f"][1] += 32
        if bb["kind"] == "voice" and bb["letter"] == "A" and bb.get("embedded"):
            parts["embedded_lc"][0] += bb["embedded"]["errors"]
            parts["embedded_lc"][1] += 128
    result["ber_parts"] = {name: tuple(v) for name, v in parts.items()}
    result["ber"] = (sum(v[0] for v in parts.values()), sum(v[1] for v in parts.values()), len(bursts))
