"""P25 Phase 1 (TIA-102.BAAA) framing: frame sync, NID, HDU, LDU1, LDU2, TDU, TDULC and TSBK, and the codes they use.

Pure numpy, no I/O. `inspect` reads a stream of dibits (one per symbol, 0-3) and returns what it found; `build_call`
makes the dibits of a whole voice call for tests and demos. C4FM maps dibit 01 to +3, 00 to +1, 10 to -1 and 11
to -3. IMBE voice frames are cut out as they are on air (144 bits each); nothing here decodes them.

Constants were checked against a second implementation where one was at hand (see docs/features/analysis/p25.md).
"""

from __future__ import annotations

from collections import Counter

import numpy as np
from scipy.signal import firwin

SYNC = 0x5575F5FF77FF  # 48 bits, 24 symbols, all outer
SYNC_BITS = np.array([(SYNC >> (47 - i)) & 1 for i in range(48)], np.uint8)
DIBIT_SYMBOL = np.array([1.0, 3.0, -1.0, -3.0])  # dibit value -> symbol
LEVEL_DIBIT = np.array([3, 2, 0, 1])  # index of the level, lowest first -> dibit
STATUS_EVERY = 36  # a status symbol is every 36th dibit of a frame (bits 70 and 71, 142 and 143, ...)
DUID_NAMES = {0x0: "HDU", 0x3: "TDU", 0x5: "LDU1", 0x7: "TSBK", 0xA: "LDU2", 0xC: "PDU", 0xF: "TDULC"}
FRAME_DIBITS = {"HDU": 396, "TDU": 72, "LDU1": 864, "LDU2": 864, "TDULC": 216, "TSBK": 180}
FRAME_S = {name: count / 4800 for name, count in FRAME_DIBITS.items()}
BCH_GENERATOR = 0o6331141367235453  # BCH (63,16,23), degree 47
GOLAY_GENERATOR = 0xC75  # Golay (23,12,7)
ALGID_CLEAR = 0x80
MAX_SYNC_ERRORS = 4  # bits of 48
MAX_NID_ERRORS = 11  # what BCH (63,16,23) corrects
IMBE_BITS = 144
# Bit offsets, after the 112 bits of sync and NID, of an LDU's nine IMBE frames, six 40-bit code blocks and the LSD.
LDU_VOICE = (0, 144, 328, 512, 696, 880, 1064, 1248, 1424)
LDU_CODE = (288, 472, 656, 840, 1024, 1208)
LDU_LSD = 1392


def _mod2(value: int, generator: int) -> int:
    size = generator.bit_length()
    while value.bit_length() >= size:
        value ^= generator << (value.bit_length() - size)
    return value


def _to_int(bits) -> int:
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return value


def _to_bits(value: int, size: int) -> np.ndarray:
    return np.array([(value >> (size - 1 - i)) & 1 for i in range(size)], np.uint8)


def _words(bits: np.ndarray, size: int) -> np.ndarray:
    """`bits` cut into `size`-bit words, first bit the most significant, as integers."""
    grid = np.asarray(bits, np.int64).reshape(-1, size)
    return (grid << np.arange(size - 1, -1, -1)).sum(axis=1)


def _nearest(words: np.ndarray, table: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For each word the index of the closest code word in `table`, and how many bits differ."""
    distance = np.bitwise_count(np.asarray(words, np.uint64)[:, None] ^ table[None, :])
    index = distance.argmin(axis=1)
    return index, distance[np.arange(len(index)), index].astype(np.int64)


# --- the codes ------------------------------------------------------------------------------------------------------


def _bch_table() -> np.ndarray:
    """Every BCH (63,16) code word, indexed by its 16 data bits (NAC then DUID)."""
    basis = [((1 << k) << 47) | _mod2((1 << k) << 47, BCH_GENERATOR) for k in range(16)]
    table = np.zeros(1 << 16, np.uint64)
    index = np.arange(1 << 16)
    for k, word in enumerate(basis):
        table ^= np.where((index >> k) & 1, np.uint64(word), np.uint64(0))
    return table


def _golay_table() -> np.ndarray:
    """Every extended Golay (24,12,8) code word, indexed by its 12 data bits: data, 11 parity bits, overall parity."""
    out = np.zeros(4096, np.uint64)
    for data in range(4096):
        word = (data << 11) | _mod2(data << 11, GOLAY_GENERATOR)
        out[data] = (word << 1) | (word.bit_count() & 1)
    return out


def _hamming_table() -> np.ndarray:
    """Every Hamming (10,6,3) code word, indexed by its 6 data bits (data first, then the four parity bits)."""
    out = np.zeros(64, np.uint64)
    for data in range(64):
        d = [(data >> (5 - i)) & 1 for i in range(6)]
        parity = (
            d[0] ^ d[1] ^ d[2] ^ d[5],
            d[0] ^ d[1] ^ d[3] ^ d[5],
            d[0] ^ d[2] ^ d[3] ^ d[4],
            d[1] ^ d[2] ^ d[3] ^ d[4],
        )
        out[data] = (data << 4) | _to_int(parity)
    return out


BCH = _bch_table()
GOLAY24 = _golay_table()
GOLAY18 = GOLAY24[:64]  # the (18,6,8) code is the (24,12,8) one with the top six data bits zero
HAMMING = _hamming_table()

_GF_EXP = [1] * 126
for _i in range(1, 126):
    _v = _GF_EXP[_i - 1] << 1
    _GF_EXP[_i] = _v ^ 0x43 if _v & 0x40 else _v  # GF(64), x^6 + x + 1
_GF_LOG = {_GF_EXP[_i]: _i for _i in range(63)}


def _gf_mul(a: int, b: int) -> int:
    return 0 if a == 0 or b == 0 else _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def rs_parity(message: list[int], parity: int) -> list[int]:
    """The `parity` check symbols of a Reed-Solomon code over GF(64) whose generator has the roots a^1 to a^parity:
    RS (24,12,13) for link control, (24,16,9) for the encryption sync, (36,20,17) for the header."""
    generator = [1]
    for i in range(1, parity + 1):
        generator = [
            x ^ y for x, y in zip([*generator, 0], [0, *(_gf_mul(c, _GF_EXP[i]) for c in generator)], strict=True)
        ]
    rest = [*message, *([0] * parity)]
    for i in range(len(message)):
        lead = rest[i]
        if lead:
            for k, c in enumerate(generator):
                rest[i + k] ^= _gf_mul(c, lead)
    return rest[len(message) :]


def rs_ok(codeword: list[int], parity: int) -> bool:
    """True when all the syndromes of `codeword` (message then check symbols) are zero."""
    for i in range(1, parity + 1):
        total = 0
        for symbol in codeword:
            total = _gf_mul(total, _GF_EXP[i]) ^ int(symbol)
        if total:
            return False
    return True


# 1/2-rate trellis (TSBK): the constellation point for (state, input dibit), and each point's pair of dibits.
TRELLIS = np.array([[0, 15, 12, 3], [4, 11, 8, 7], [13, 2, 1, 14], [9, 6, 5, 10]])
POINT_DIBITS = np.array(
    [(0, 2), (2, 2), (1, 3), (3, 3), (3, 2), (1, 2), (2, 3), (0, 3), (3, 1), (1, 1), (2, 0), (0, 0), (0, 1), (2, 1), (1, 0), (3, 0)]
)  # fmt: skip
# Dibit i on air is dibit TSBK_INTERLEAVE[i] of the trellis coder's output.
TSBK_INTERLEAVE = np.array([k + 8 * j + e for k in (0, 2, 4, 6) for j in range(13 if k == 0 else 12) for e in (0, 1)])


def crc_ccitt(bits) -> int:
    """CRC-CCITT (x^16 + x^12 + x^5 + 1) over bits, register 0 at the start, inverted at the end."""
    crc = 0
    for bit in bits:
        top = ((crc >> 15) & 1) ^ int(bit)
        crc = (crc << 1) & 0xFFFF
        if top:
            crc ^= 0x1021
    return crc ^ 0xFFFF


def trellis_encode(bits: np.ndarray) -> np.ndarray:
    """96 bits to the 98 interleaved dibits of one TSBK."""
    dibits = [*(2 * int(a) + int(b) for a, b in np.asarray(bits).reshape(48, 2)), 0]
    state, pairs = 0, []
    for dibit in dibits:
        pairs.extend(POINT_DIBITS[TRELLIS[state][dibit]])
        state = dibit
    out = np.zeros(98, np.int64)
    out[np.arange(98)] = np.array(pairs)[TSBK_INTERLEAVE]
    return out


def trellis_decode(dibits: np.ndarray) -> tuple[np.ndarray, int]:
    """98 on-air dibits to 96 bits by Viterbi, and the number of bits the best path disagrees with."""
    pairs = np.zeros(98, np.int64)
    pairs[TSBK_INTERLEAVE] = dibits
    pairs = pairs.reshape(49, 2)
    cost = np.array([0, 10**6, 10**6, 10**6])
    back = []
    apart = np.bitwise_count((POINT_DIBITS[:, :, None] ^ np.arange(4)[None, None, :]).astype(np.uint8)).astype(np.int64)
    for first, second in pairs:
        branch = apart[TRELLIS, 0, first] + apart[TRELLIS, 1, second]  # [state, input]
        total = cost[:, None] + branch
        back.append(total.argmin(axis=0))
        cost = total.min(axis=0)
    state = 0  # the last input dibit is always 0
    errors = int(cost[0])
    out = []
    for choice in reversed(back):
        out.append(state)
        state = int(choice[state])
    out.reverse()
    bits = np.array([[d >> 1, d & 1] for d in out[:48]], np.uint8).reshape(-1)
    return bits, errors


# --- building frames (tests and demos) ------------------------------------------------------------------------------


def nid_bits(nac: int, duid: int) -> np.ndarray:
    """The 64 NID bits: NAC, DUID, 47 BCH parity bits and one bit of even parity over the 63."""
    word = int(BCH[((nac & 0xFFF) << 4) | (duid & 0xF)])
    return _to_bits((word << 1) | (word.bit_count() & 1), 64)


def _hex_bits(symbols: list[int]) -> np.ndarray:
    return np.concatenate([_to_bits(s, 6) for s in symbols])


def _symbols(bits) -> list[int]:
    return [int(v) for v in _words(np.asarray(bits), 6)]


def frame_dibits(duid: int, nac: int, payload: np.ndarray, status: int = 3) -> np.ndarray:
    """One frame on air: sync, NID and `payload` bits, padded with nulls to the frame's length, a status symbol
    after every 35 dibits."""
    name = DUID_NAMES[duid]
    total = FRAME_DIBITS[name]
    bits = np.zeros(2 * (total - total // STATUS_EVERY), np.uint8)
    head = np.concatenate([SYNC_BITS, nid_bits(nac, duid), np.asarray(payload, np.uint8)])
    bits[: len(head)] = head
    data = bits.reshape(-1, 2)
    data = 2 * data[:, 0] + data[:, 1]
    out = np.full(total, status, np.int64)
    out[np.arange(total) % STATUS_EVERY != STATUS_EVERY - 1] = data
    return out


def lc_bits(
    lco: int, *, mfid: int = 0, tgid: int = 0, src: int = 0, dst: int = 0, emergency: bool = False
) -> np.ndarray:
    """A 72-bit link control word: LCO 0 (group voice: service options, talkgroup, source) or 3 (unit to unit:
    destination, source)."""
    if lco == 0:
        octets = [0, mfid, 0x80 if emergency else 0, 0, tgid >> 8, tgid & 255, src >> 16, (src >> 8) & 255, src & 255]
    else:
        octets = [lco, mfid, 0, dst >> 16, (dst >> 8) & 255, dst & 255, src >> 16, (src >> 8) & 255, src & 255]
    return np.unpackbits(np.array(octets, np.uint8))


def _ldu_payload(code: np.ndarray, voice: np.ndarray) -> np.ndarray:
    """An LDU's 1568 bits after the NID from its 240 code bits and nine IMBE frames (9 x 144 bits)."""
    out = np.zeros(1568, np.uint8)
    for k, at in enumerate(LDU_VOICE):
        out[at : at + IMBE_BITS] = voice[k]
    for k, at in enumerate(LDU_CODE):
        out[at : at + 40] = code[40 * k : 40 * k + 40]
    return out


def _hamming_coded(symbols: list[int]) -> np.ndarray:
    return np.concatenate([_to_bits(int(HAMMING[s]), 10) for s in symbols])


def build_call(
    ldu_pairs: int = 2,
    *,
    nac: int = 0x293,
    tgid: int = 1001,
    src: int = 1234567,
    dst: int | None = None,
    algid: int = ALGID_CLEAR,
    kid: int = 0,
    mi: bytes = bytes(9),
    mfid: int = 0,
    header: bool = True,
    terminator: str = "TDULC",
    tsbk_opcodes: tuple[int, ...] = (),
    rng: np.random.Generator | None = None,
) -> list[tuple[str, np.ndarray]]:
    """The frames of a voice call as `(name, dibits)`: an HDU, `ldu_pairs` of LDU1 and LDU2 (random voice bits), a
    terminator ("TDULC", "TDU" or ""), then one single-block TSBK frame per opcode. `dst` makes it unit to unit."""
    rng = rng or np.random.default_rng(1)
    frames = []
    crypto = [*mi, algid, kid >> 8, kid & 255]
    if header:
        message = _symbols(
            np.unpackbits(np.array([*mi, mfid, algid, kid >> 8, kid & 255, tgid >> 8, tgid & 255], np.uint8))
        )
        symbols = [*message, *rs_parity(message, 16)]
        payload = np.concatenate([_to_bits(int(GOLAY18[s]), 18) for s in symbols])
        frames.append(("HDU", frame_dibits(0x0, nac, payload)))
    if dst is None:
        lc = lc_bits(0, mfid=mfid, tgid=tgid, src=src)
    else:
        lc = lc_bits(3, mfid=mfid, dst=dst, src=src)
    lc_symbols = _symbols(lc)
    lc_symbols = [*lc_symbols, *rs_parity(lc_symbols, 12)]
    es_symbols = _symbols(np.unpackbits(np.array(crypto, np.uint8)))
    es_symbols = [*es_symbols, *rs_parity(es_symbols, 8)]
    for _ in range(ldu_pairs):
        for duid, symbols in ((0x5, lc_symbols), (0xA, es_symbols)):
            voice = rng.integers(0, 2, (9, IMBE_BITS), dtype=np.uint8)
            frames.append((DUID_NAMES[duid], frame_dibits(duid, nac, _ldu_payload(_hamming_coded(symbols), voice))))
    if terminator == "TDULC":
        words = _words(_hex_bits(lc_symbols), 12)
        payload = np.concatenate([_to_bits(int(GOLAY24[w]), 24) for w in words])
        frames.append(("TDULC", frame_dibits(0xF, nac, payload)))
    elif terminator == "TDU":
        frames.append(("TDU", frame_dibits(0x3, nac, np.zeros(0, np.uint8))))
    for opcode in tsbk_opcodes:
        block = np.concatenate(
            [_to_bits(0x80 | (opcode & 0x3F), 8), _to_bits(mfid, 8), rng.integers(0, 2, 64, dtype=np.uint8)]
        )
        block = np.concatenate([block, _to_bits(crc_ccitt(block), 16)])
        dibits = trellis_encode(block)
        payload = np.stack([dibits >> 1, dibits & 1], axis=1).reshape(-1).astype(np.uint8)
        frames.append(("TSBK", frame_dibits(0x7, nac, payload)))
    return frames


# --- reading frames -------------------------------------------------------------------------------------------------


def _data_bits(dibits: np.ndarray) -> np.ndarray:
    """A frame's dibits with the status symbols dropped, as bits."""
    kept = dibits[np.arange(len(dibits)) % STATUS_EVERY != STATUS_EVERY - 1]
    return np.stack([kept >> 1, kept & 1], axis=1).reshape(-1).astype(np.uint8)


def find_syncs(dibits: np.ndarray) -> list[tuple[int, int]]:
    """`(dibit index, bit errors)` of every place the frame sync matches within `MAX_SYNC_ERRORS` bits."""
    if len(dibits) < 24:
        return []
    want = np.stack([SYNC_BITS[0::2], SYNC_BITS[1::2]], axis=1)
    want = 2 * want[:, 0] + want[:, 1]
    windows = np.lib.stride_tricks.sliding_window_view(np.asarray(dibits, np.uint8), 24)
    errors = np.bitwise_count(windows ^ want[None, :].astype(np.uint8)).sum(axis=1)
    return [(int(i), int(errors[i])) for i in np.flatnonzero(errors <= MAX_SYNC_ERRORS)]


def _link_control(symbols: list[int]) -> dict:
    octets = np.packbits(_hex_bits(symbols[:12])).tolist()
    lco = octets[0] & 0x3F
    out = {"lco": lco, "mfid": octets[1], "call": None, "tgid": None, "dst": None, "src": None, "emergency": None}
    source = (octets[6] << 16) | (octets[7] << 8) | octets[8]
    if lco == 0:
        out.update(call="group", tgid=(octets[4] << 8) | octets[5], src=source, emergency=bool(octets[2] & 0x80))
    elif lco == 3:
        out.update(call="private", dst=(octets[3] << 16) | (octets[4] << 8) | octets[5], src=source)
    return out


def _decode_frame(name: str, bits: np.ndarray) -> dict:
    """What one frame's data bits (sync and NID first) hold, by kind. `errors` and `coded_bits` count what the
    inner codes corrected and covered."""
    body = bits[112:]
    out: dict = {"errors": 0, "coded_bits": 0}
    if name == "HDU":
        index, errors = _nearest(_words(body[:648], 18), GOLAY18)
        symbols = [int(v) for v in index]
        octets = np.packbits(_hex_bits(symbols[:20])).tolist()
        out.update(
            errors=int(errors.sum()),
            coded_bits=648,
            ok=rs_ok(symbols, 16),
            mi=bytes(octets[:9]).hex(),
            mfid=octets[9],
            algid=octets[10],
            kid=(octets[11] << 8) | octets[12],
            tgid=(octets[13] << 8) | octets[14],
        )
    elif name in ("LDU1", "LDU2"):
        code = np.concatenate([body[at : at + 40] for at in LDU_CODE])
        index, errors = _nearest(_words(code, 10), HAMMING)
        symbols = [int(v) for v in index]
        out.update(errors=int(errors.sum()), coded_bits=240)
        out["voice"] = [np.packbits(body[at : at + IMBE_BITS]).tobytes() for at in LDU_VOICE]
        if name == "LDU1":
            out.update(ok=rs_ok(symbols, 12), lc=_link_control(symbols))
        else:
            octets = np.packbits(_hex_bits(symbols[:16])).tolist()
            out.update(
                ok=rs_ok(symbols, 8), mi=bytes(octets[:9]).hex(), algid=octets[9], kid=(octets[10] << 8) | octets[11]
            )
    elif name == "TDULC":
        index, errors = _nearest(_words(body[:288], 24), GOLAY24)
        symbols = _symbols(np.concatenate([_to_bits(int(v), 12) for v in index]))
        out.update(errors=int(errors.sum()), coded_bits=288, ok=rs_ok(symbols, 12), lc=_link_control(symbols))
    elif name == "TSBK":
        blocks = []
        for k in range(len(body) // 196):
            pairs = body[196 * k : 196 * k + 196].reshape(98, 2)
            block, errors = trellis_decode(2 * pairs[:, 0].astype(np.int64) + pairs[:, 1])
            ok = crc_ccitt(block[:80]) == _to_int(block[80:])
            blocks.append({"opcode": _to_int(block[2:8]), "mfid": _to_int(block[8:16]), "ok": ok})
            out["errors"] += errors
            out["coded_bits"] += 196
            if block[0] or not ok:  # the last block, or nothing to trust about what follows
                break
        out["blocks"] = blocks
    return out


def inspect(dibits: np.ndarray) -> dict:
    """Every P25 frame in a stream of dibits.

    Returns `{"frames": [...], "nac", "nacs_seen", "ber": (errors, bits, frames)}`. Each frame is `{"kind", "start"
    (dibit index of the sync), "nac", "duid", "sync_errors", "nid_errors", "complete", ...}` plus what
    `_decode_frame` read. A sync whose NID is more than 11 bits from every BCH code word is not a frame. `ber`
    counts the sync, the NID and the bits the inner codes protect: a lower bound."""
    dibits = np.asarray(dibits, np.int64)
    frames = []
    busy_until = -1
    best: dict[int, tuple[int, int]] = {}
    for at, errors in find_syncs(dibits):  # keep the best match of each cluster of neighbouring hits
        key = next((k for k in best if abs(k - at) <= 2), at)
        if key not in best or errors < best[key][1]:
            best.pop(key, None)
            best[at] = (at, errors)
    for at, sync_errors in sorted(best.values()):
        if at < busy_until or at + 57 > len(dibits):
            continue
        head = _data_bits(dibits[at : at + 72])
        nid = _to_int(head[48:111])
        index, nid_errors = _nearest(np.array([nid], np.uint64), BCH)
        if int(nid_errors[0]) > MAX_NID_ERRORS:
            continue
        duid = int(index[0]) & 0xF
        name = DUID_NAMES.get(duid)
        frame = {
            "kind": name or f"DUID {duid:X}",
            "start": at,
            "nac": int(index[0]) >> 4,
            "duid": duid,
            "sync_errors": sync_errors,
            "nid_errors": int(nid_errors[0]),
            "complete": False,
        }
        length = FRAME_DIBITS.get(name)
        if length is not None and at + length <= len(dibits):
            frame["complete"] = True
            frame.update(_decode_frame(name, _data_bits(dibits[at : at + length])))
            busy_until = at + length - 2
        frames.append(frame)
    nacs = Counter(frame["nac"] for frame in frames)
    errors = sum(f["sync_errors"] + f["nid_errors"] + f.get("errors", 0) for f in frames)
    bits = sum(48 + 63 + f.get("coded_bits", 0) for f in frames)
    return {
        "frames": frames,
        "nac": nacs.most_common(1)[0][0] if nacs else None,
        "nacs_seen": len(nacs),
        "ber": (errors, bits, len(frames)),
    }


# --- the modem ------------------------------------------------------------------------------------------------------

NOMINAL_HZ = (1800.0, 600.0)  # outer and inner deviation at the symbol instants, after the receive filter


def rx_taps(sps: int = 40) -> np.ndarray:
    """The C4FM receive filter: integrate over one symbol. It undoes the transmitter's x/sin(x) shaping, so what is
    left is a raised cosine with no inter-symbol interference: an ideal outer symbol reads 1800 Hz."""
    return np.ones(sps) / sps


def matched_taps(sps: int = 40) -> np.ndarray:
    """Reject discriminator noise beyond the 0.6-symbol-rate edge of the C4FM pulse."""
    return np.convolve(rx_taps(sps), firwin(40 * sps + 1, 0.6, fs=sps))


def tx_taps(sps: int = 40, span: int = 8, alpha: float = 0.2) -> np.ndarray:
    """The C4FM transmit pulse (TIA-102.BAAA): a raised cosine (alpha 0.2) times x/sin(x), x = pi f / 4800, up to
    2880 Hz. Scaled so a unit impulse reads 1 at its symbol instant after `rx_taps`."""
    size = 64 * sps
    f = np.abs(np.fft.fftfreq(size, 1 / sps))  # in units of the symbol rate
    low, high = (1 - alpha) / 2, (1 + alpha) / 2
    cosine = np.where(f <= low, 1.0, np.where(f <= high, 0.5 * (1 + np.cos(np.pi / alpha * (f - low))), 0.0))
    x = np.pi * f
    shaping = np.where(f > 0, x / np.sin(np.where((f > 0) & (f < 1), x, 1.0)), 1.0)
    pulse = np.fft.fftshift(np.real(np.fft.ifft(cosine * np.where(f <= high, shaping, 0.0))))
    pulse = pulse[size // 2 - span * sps : size // 2 + span * sps + 1]
    through = np.convolve(pulse, rx_taps(sps))
    return pulse / through.max()


def to_dibits(levels: np.ndarray) -> np.ndarray:
    """Symbol decisions as level indexes (0 the lowest of the four) to dibits."""
    return LEVEL_DIBIT[np.asarray(levels)]
