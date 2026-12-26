"""dPMR framing for direct radio-to-radio voice (ETSI TS 102 490 V1.9.1, dPMR446, and Mode 1 of TS 102 658 V2.6.1):
frame sync words, the channel (colour) code, header, control channel and end frame, at 2400 symbols/s.

Pure numpy, no I/O. `inspect` reads a stream of dibits (one per symbol, 0-3) and returns what it found; `build_call`
makes the dibits of a whole voice call for demos and the SDK. Dibit 01 is +3, 00 is +1, 10 is -1 and 11 is -3
(TS 102 490 clause 12.2.1), the mapping NXDN uses.

A transmission is a header, whole superframes and an end frame (clause 4.2.2):

- header: preamble (5F repeated, 72 bits or more), FS1 (48 bits), HI0 (120), channel code (24), HI1 (120);
- payload frame, 384 bits (80 ms): FS2 (24) in frames 1 and 3 or the channel code (24) in frames 2 and 4, the
  control channel CCH (72), then four 72-bit vocoder frames (TCH). Four frames make a superframe;
- end frame: FS3 (24) and the end information twice (2 x 36).

The CCH, header information and end information share one coding (clauses 7.2 to 7.8): a CRC, a shortened Hamming
(12,8) code over each byte, an interleave by 12-bit rows (CCH and header only) and a scrambler restarted for each
block. The vocoder frames are cut out as they are on air; nothing here decodes them.
"""

from __future__ import annotations

from collections import Counter

import numpy as np

FS1 = 0x57FF5F75D577  # clause 6.1.1: the header's frame sync, 48 bits
FS2 = 0x5FF77D  # clause 6.1.2: frames 1 and 3 of a superframe, 24 bits
FS3 = 0x7DDFF5  # clause 6.1.3: the end frame, 24 bits
FS4 = 0xFD55F5DF7FDD  # clause 6.1.4: a packet data header, 48 bits (recognised, not read)
PREAMBLE = 0x5F  # clause 6.1.6
FRAME_DIBITS = 192
SYMBOL_RATE = 2400
NOMINAL_HZ = (1050.0, 350.0)  # clause 12.2.1: the outer and inner symbol deviations
HEADER_DIBITS = 156  # FS1 (24 symbols), HI0 (60), channel code (12), HI1 (60): from FS1 to the first payload frame
END_DIBITS = 48  # FS3 (12 symbols) and the two 36-bit end blocks
VOICE_BITS = 72
# TS 102 658 Table 6.1, code numbers 0 to 63. TS 102 490 Table 6.1 lists the same sequences for 446 MHz: numbers 1 to
# 16 are its Group A (initial services, ISF) and 48 to 63 its Group B (configured services, CSF).
_CODES = bytes.fromhex(
    "575F77 577577 57DD75 57F775 55577D 557D7D 55D57F 55FF7F 5F555F 5F7F5F 5FD75D 5FFD5D 5D5D55 5D7755 5DDF57 "
    "5DF557 775DD7 7777D7 77DFD5 77F5D5 7555DD 757FDD 75D7DF 75FDDF 7F57FF 7F7DFF 7FD5FD 7FFFFD 7D5FF5 7D75F5 "
    "7DDDF7 7DF7F7 D755F7 D77FF7 D7D7F5 D7FDF5 D55DFD D577FD D5DFFF D5F5FF DF5FDF DF75DF DFDDDD DFF7DD DD57D5 "
    "DD7DD5 DDD5D7 DDFFD7 F75757 F77D57 F7D555 F7FF55 F55F5D F5755D F5DD5F F5F75F FF5D7F FF777F FFDF7D FFF57D "
    "FD5575 FD7F75 FDD777 FDFD77"
)
CHANNEL_CODES = tuple(int.from_bytes(_CODES[at : at + 3], "big") for at in range(0, len(_CODES), 3))
GROUP_A = range(1, 17)
GROUP_B = range(48, 64)
# Clause 7.3, Table 7.1: the four parity bits (C3 C2 C1 C0) of each of the eight data bits, most significant first.
HAMMING_PARITY = (0b1110, 0b0111, 0b1010, 0b0101, 0b1011, 0b1100, 0b0110, 0b0011)
MODES = {  # clause 5.7 (TS 102 658 clause 5.5.7 adds 110)
    0: "voice",
    1: "voice + slow data",
    2: "data type 1",
    3: "data type 2",
    4: "packet data",
    5: "voice + appended data",
    6: "service request",
}
VOICE_MODES = (0, 1, 5)
FORMATS = {0: "all call", 1: "peer-to-peer"}  # clause 5.8 (TS 102 658 Table 5.51, Mode 1)
HEADER_TYPES = {  # clause 5.11
    0: "communication start",
    1: "connection request",
    2: "unconnect request",
    3: "acknowledgement",
    4: "system request",
    5: "system request reply",
    6: "system delivery",
    7: "status response",
    8: "status request",
}
B2_WEIGHTS = (1464100, 146410, 14641, 1331, 121, 11, 1)  # Annex A, clause A.2.1.1.6.1
B2_MAX = 0xDF6767  # "999****", Table A.2
ALL_TALKGROUP = range(0xF8339C, 0xF833A7)  # Tables A.3 and A.4: "0******" to "9******", then "*******"
MAX_SYNC_ERRORS = 3  # bits of 24 (or of the 24-bit channel code) for a frame on a grid that is already set
MAX_FS1_ERRORS = 4  # bits of 48


def _bits(value: int, size: int) -> np.ndarray:
    return np.array([(value >> (size - 1 - i)) & 1 for i in range(size)], np.uint8)


def _int(bits) -> int:
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return value


def scrambler(size: int) -> np.ndarray:
    """The first `size` scrambler bits (clause 7.4): x^9 + x^5 + 1, every stage preset to 1."""
    register, out = [1] * 9, []
    for _ in range(size):
        out.append(register[8])
        register = [register[4] ^ register[8], *register[:8]]
    return np.array(out, np.uint8)


def crc(bits, size: int) -> int:
    """The CRC-7 (x^7 + x^3 + 1) of a CCH or an end block, or the CRC-8 (x^8 + x^2 + x + 1) of a header (clause 7.2).
    The register starts at zero."""
    poly = {7: 0x09, 8: 0x07}[size]
    mask = (1 << size) - 1
    value = 0
    for bit in bits:
        top = ((value >> (size - 1)) & 1) ^ int(bit)
        value = (value << 1) & mask
        if top:
            value ^= poly
    return value


def _parity(octet: int) -> int:
    parity = 0
    for i, row in enumerate(HAMMING_PARITY):
        if (octet >> (7 - i)) & 1:
            parity ^= row
    return parity


_ENCODE = np.array([(octet << 4) | _parity(octet) for octet in range(256)], np.uint16)
# A syndrome that is one data bit's parity column means that bit is wrong; one set bit means a parity bit is. The
# three left over (the code is shortened) are more errors than the code corrects.
_SYNDROME_FIX = {
    **{row: 1 << (11 - i) for i, row in enumerate(HAMMING_PARITY)},
    **{1 << i: 1 << i for i in range(4)},
}


def hamming_encode(bits: np.ndarray) -> np.ndarray:
    """Whole bytes to 12-bit blocks: each byte, then its four parity bits."""
    octets = np.packbits(np.asarray(bits, np.uint8))
    return np.concatenate([_bits(int(_ENCODE[octet]), 12) for octet in octets])


def hamming_decode(coded: np.ndarray) -> tuple[np.ndarray, int, bool]:
    """12-bit blocks to bytes, one wrong bit in each block put right: (the bits, how many bits were corrected,
    whether every block could be)."""
    out, fixed, good = [], 0, True
    for block in np.asarray(coded, np.uint8).reshape(-1, 12):
        word = _int(block)
        syndrome = _parity(word >> 4) ^ (word & 0xF)
        if syndrome:
            flip = _SYNDROME_FIX.get(syndrome)
            if flip is None:
                good = False
            else:
                word ^= flip
                fixed += 1
        out.append(_bits(word >> 4, 8))
    return np.concatenate(out), fixed, good


def _interleave(size: int) -> np.ndarray:
    """Where each coded bit goes on air (clause 7.5): written down the columns of a 12-row matrix, read along the
    rows. `on_air[i] = coded[order[i]]`."""
    return np.arange(size).reshape(size // 12, 12).T.reshape(-1)


CCH_ORDER = _interleave(72)
HI_ORDER = _interleave(120)


def _code(info: np.ndarray, crc_size: int, order: np.ndarray | None) -> np.ndarray:
    whole = np.concatenate([np.asarray(info, np.uint8), _bits(crc(info, crc_size), crc_size)])
    coded = hamming_encode(whole)
    if order is not None:
        coded = coded[order]
    return coded ^ scrambler(len(coded))


def _read(on_air: np.ndarray, crc_size: int, order: np.ndarray | None) -> dict:
    """One coded block: `{"ok", "info", "errors"}`. `ok` needs every Hamming block corrected and the CRC to pass;
    `errors` are the bits the Hamming code changed."""
    received = np.asarray(on_air, np.uint8) ^ scrambler(len(on_air))
    if order is not None:
        coded = np.zeros(len(received), np.uint8)
        coded[order] = received
    else:
        coded = received
    bits, fixed, good = hamming_decode(coded)
    info = bits[: len(bits) - crc_size]
    ok = good and crc(info, crc_size) == _int(bits[len(bits) - crc_size :])
    return {"ok": bool(ok), "info": info, "errors": fixed}


def cch_bits(
    fn: int, ident: int, *, mode: int = 0, version: int = 0, comms: int = 1, emergency: bool = False, sld: int = 0
) -> np.ndarray:
    """The 72 CCH bits on air (clauses 5.1 and 7.6): frame number 2, half an ID 12, communication mode 3, version 2,
    communication format 2, emergency priority 1 (TS 102 658 Table 5.5; reserved in TS 102 490), reserved 1, slow data
    18, then the CRC-7."""
    fields = ((fn, 2), (ident, 12), (mode, 3), (version, 2), (comms, 2), (int(emergency), 1), (0, 1), (sld, 18))
    return _code(np.concatenate([_bits(value, size) for value, size in fields]), 7, CCH_ORDER)


def header_bits(
    called: int,
    own: int,
    *,
    kind: int = 0,
    mode: int = 0,
    version: int = 0,
    comms: int = 1,
    emergency: bool = False,
    info: int = 0,
) -> np.ndarray:
    """The 120 header information bits on air (clauses 5.2 and 7.7): header type 4, called ID 24, own ID 24, mode 3,
    version 2, format 2, emergency priority 1, a second bit (reserved in TS 102 490) 1, call information 11, CRC-8."""
    fields = (
        (kind, 4),
        (called, 24),
        (own, 24),
        (mode, 3),
        (version, 2),
        (comms, 2),
        (int(emergency), 1),
        (0, 1),
        (info, 11),
    )
    return _code(np.concatenate([_bits(value, size) for value, size in fields]), 8, HI_ORDER)


def end_bits(*, kind: int = 0, ack: int = 0, wait: int = 0, status: int = 0) -> np.ndarray:
    """One 36-bit end block on air (clauses 5.3 and 7.8): end type 2, ack request 2, Tx wait 4, status 5, reserved 4,
    CRC-7; three Hamming blocks, scrambled, not interleaved. The end frame sends it twice."""
    fields = ((kind, 2), (ack, 2), (wait, 4), (status, 5), (0, 4))
    return _code(np.concatenate([_bits(value, size) for value, size in fields]), 7, None)


def _read_cch(bits: np.ndarray) -> dict:
    block = _read(bits, 7, CCH_ORDER)
    info = block.pop("info")
    if block["ok"]:
        sld = _int(info[23:41])
        block.update(
            fn=_int(info[0:2]),
            id=_int(info[2:14]),
            mode=_int(info[14:17]),
            version=_int(info[17:19]),
            format=_int(info[19:21]),
            emergency=bool(info[21]),
            sld=sld,
            data=(sld >> 11) & 3 == 3,  # clause 5.9.2, DP: this frame's payload is data (mode 101 only)
        )
    return block


def _read_header(bits: np.ndarray) -> dict:
    block = _read(bits, 8, HI_ORDER)
    info = block.pop("info")
    if block["ok"]:
        block.update(
            type=_int(info[0:4]),
            called=_int(info[4:28]),
            own=_int(info[28:52]),
            mode=_int(info[52:55]),
            version=_int(info[55:57]),
            format=_int(info[57:59]),
            emergency=bool(info[59]),
            info=_int(info[61:72]),
        )
    return block


def _read_end(bits: np.ndarray) -> dict:
    block = _read(bits, 7, None)
    info = block.pop("info")
    if block["ok"]:
        block.update(type=_int(info[0:2]), ack=_int(info[2:4]), wait=_int(info[4:8]), status=_int(info[8:13]))
    return block


def to_bits(dibits: np.ndarray) -> np.ndarray:
    dibits = np.asarray(dibits, np.int64)
    return np.stack([dibits >> 1, dibits & 1], axis=1).reshape(-1).astype(np.uint8)


def _dibits(bits: np.ndarray) -> np.ndarray:
    pairs = np.asarray(bits, np.int64).reshape(-1, 2)
    return 2 * pairs[:, 0] + pairs[:, 1]


def colour(code: int) -> dict:
    """What a 24-bit channel code is: `{"code", "hex", "number", "group"}`. `number` is its place in TS 102 658
    Table 6.1 (None when it is not one of the 64); `group` is TS 102 490's A (initial services) or B (configured
    services), or None."""
    number = CHANNEL_CODES.index(code) if code in CHANNEL_CODES else None
    group = None
    if number in GROUP_A:
        group = "A"
    elif number in GROUP_B:
        group = "B"
    return {"code": code, "hex": f"{code:06X}", "number": number, "group": group}


def address(ident: int, group: str | None) -> dict:
    """How the spec reads a 24-bit ID: `{"raw", "kind", "text"}`.

    With a Group A channel code and the low 16 bits all ones it is an initial services address (TS 102 490 clause
    8.1.1): `kind` "isf", the top 8 bits are the Common ID (255 is All call, 0 reserved). Otherwise the B2 rule of
    Annex A (clause A.2.1.1.6.1) turns it into seven dialled characters, `*` a talkgroup wildcard: `kind` "dialled",
    or "all talkgroup" for the IDs of Tables A.3 and A.4. A value neither rule covers is `kind` "unknown"."""
    raw = f"0x{ident:06X}"
    if group == "A" and ident & 0xFFFF == 0xFFFF:
        common = ident >> 16
        if common == 255:
            return {"raw": raw, "kind": "isf", "text": "All call (Common ID 255)"}
        if common == 0:
            return {"raw": raw, "kind": "isf", "text": "Common ID 0 (reserved)"}
        return {"raw": raw, "kind": "isf", "text": f"Common ID {common}"}
    if ident in ALL_TALKGROUP:
        prefix = ident - ALL_TALKGROUP.start
        return {"raw": raw, "kind": "all talkgroup", "text": ("*" if prefix == 10 else str(prefix)) + "******"}
    if 0 < ident <= B2_MAX:
        rest, digits = ident, ""
        for place, weight in enumerate(B2_WEIGHTS):
            digit, rest = divmod(rest, weight)
            if digit > (9 if place < 3 else 10):
                return {"raw": raw, "kind": "unknown", "text": None}
            digits += "0123456789*"[digit]
        return {"raw": raw, "kind": "dialled", "text": digits}
    return {"raw": raw, "kind": "unknown", "text": None}


def dialled(digits: str) -> int:
    """Seven dialled characters (0-9, and `*` in the last four) to the 24-bit ID, by B2."""
    return sum("0123456789*".index(char) * weight for char, weight in zip(digits, B2_WEIGHTS, strict=True))


def build_call(
    superframes: int = 2,
    *,
    called: int = 0x01FFFF,
    own: int = 0x01FFFF,
    code: int = 1,
    mode: int = 0,
    version: int = 0,
    comms: int = 1,
    header: bool = True,
    end: bool = True,
    preamble: int = 36,
    rng: np.random.Generator | None = None,
) -> list[tuple[str, np.ndarray]]:
    """The parts of a direct voice call as `(label, dibits)`: a header (H: `preamble` symbols of 5F, FS1, HI0, the
    channel code, HI1), `superframes` of four payload frames (V, 192 dibits each, random vocoder bits) and an end
    frame (E). `code` is the channel code number (TS 102 658 Table 6.1); the defaults are an initial services radio
    on Common ID 1."""
    rng = rng or np.random.default_rng(1)
    cc = _bits(CHANNEL_CODES[code], 24)
    parts = []
    if header:
        hi = header_bits(called, own, mode=mode, version=version, comms=comms)
        lead = np.tile(_bits(PREAMBLE, 8), -(-preamble // 4))[: 2 * preamble]
        parts.append(("H", _dibits(np.concatenate([lead, _bits(FS1, 48), hi, cc, hi]))))
    halves = (called >> 12, called & 0xFFF, own >> 12, own & 0xFFF)
    for _ in range(superframes):
        for fn in range(4):
            cch = cch_bits(fn, halves[fn], mode=mode, version=version, comms=comms)
            voice = rng.integers(0, 2, 4 * VOICE_BITS, dtype=np.uint8)
            parts.append(("V", _dibits(np.concatenate([cc if fn % 2 else _bits(FS2, 24), cch, voice]))))
    if end:
        block = end_bits()
        parts.append(("E", _dibits(np.concatenate([_bits(FS3, 24), block, block]))))
    return parts


# --- reading frames -------------------------------------------------------------------------------------------------


def _word_errors(bits: np.ndarray, word: int, size: int) -> np.ndarray:
    """Bit errors against `word` at every symbol (every second bit) of the stream."""
    if len(bits) < size:
        return np.zeros(0, np.int64)
    windows = np.lib.stride_tricks.sliding_window_view(bits, size)[::2]
    return (windows != _bits(word, size)[None, :]).sum(axis=1)


def _header_at(bits: np.ndarray, at: int, fs1_errors: int) -> dict | None:
    """The header whose FS1 starts at dibit `at`, or None when the stream ends inside it."""
    start = 2 * at
    if start + 2 * HEADER_DIBITS > len(bits):
        return None
    code = _int(bits[start + 168 : start + 192])
    return {
        "start": at,
        "fs1_errors": int(fs1_errors),
        "code": code,
        "hi": [_read_header(bits[start + 48 : start + 168]), _read_header(bits[start + 192 : start + 312])],
    }


def find_grid(bits: np.ndarray, fs1_errors: np.ndarray, fs2_errors: np.ndarray) -> tuple[int, dict | None] | None:
    """Where the frames are: (the dibit index of a frame that starts with FS2, the header that set it or None).

    A header whose FS1 is within two bits and whose information passes its CRC sets the grid by itself. Without one
    it takes two FS2s within one bit of the pattern, a whole number of two-frame spans apart: FS1 one symbol late is
    within two bits of FS2, so a single hit is never enough."""
    for at in np.flatnonzero(fs1_errors <= 2):
        header = _header_at(bits, int(at), int(fs1_errors[at]))
        if header is not None and any(block["ok"] for block in header["hi"]):
            return int(at) + HEADER_DIBITS, header
    hits = np.flatnonzero(fs2_errors <= 1)
    if len(hits) < 2:
        return None
    phase, count = Counter((hits % (2 * FRAME_DIBITS)).tolist()).most_common(1)[0]
    if count < 2:
        return None
    return int(hits[hits % (2 * FRAME_DIBITS) == phase][0]), None


def _majority(values) -> tuple[object, int]:
    counts = Counter(values)
    return (counts.most_common(1)[0][0], len(counts)) if counts else (None, 0)


def inspect(dibits: np.ndarray) -> dict | None:
    """Every dPMR frame in a stream of dibits, or None when there is no frame grid or nothing on it passes a CRC.

    Returns `{"frames", "slots", "span", "span_start", "start_known", "end_known", "first", "header", "end",
    "colour", "colours_seen", "called", "own", "ids_from", "mode", "version", "format", "emergency", "ber",
    "ber_parts"}`. `span` is the first and last slot a payload frame was expected in and `slots` their count: from
    the slot after a header that passed its CRC (`start_known`) and up to the end frame (`end_known`), so frames
    lost at either edge count as lost; an edge that was not read falls back to the first or last frame found.
    `colours_seen` counts the channel codes read in at least two slots. Each frame is a payload frame found on the
    192-symbol grid: `{"start", "index" (its slot), "kind" ("fs2" or "cc"), "sync_errors", "cch", "voice"}`, where
    `voice` is the four 72-bit vocoder frames as they are on air (None each when the call or the frame carries
    data). `header` and `end` are the header and end frames on the same grid, or None. The IDs, mode, version and
    format come only from blocks whose CRC passed: the header when it was heard, else the control channel
    (`ids_from`). `ber` counts the sync words, the channel code and the blocks whose CRC passed, never the voice."""
    bits = to_bits(dibits)
    count = len(bits) // 2
    fs1_errors = _word_errors(bits, FS1, 48)
    fs2_errors = _word_errors(bits, FS2, 24)
    grid = find_grid(bits, fs1_errors, fs2_errors)
    if grid is None:
        return None
    anchor, header = grid
    if header is None:  # the grid came from FS2s: look for the header one header length before a frame slot
        for at in np.flatnonzero(fs1_errors <= MAX_FS1_ERRORS):
            if (int(at) + HEADER_DIBITS - anchor) % FRAME_DIBITS == 0:
                header = _header_at(bits, int(at), int(fs1_errors[at]))
                if header is not None:
                    break
    fs3_errors = _word_errors(bits, FS3, 24)
    # The key-up's channel code: the one of the 64 most slots agree with. Counted within the sync tolerance, so a
    # transmitter read through the wrong receive filter still names its code.
    table = np.array([_bits(value, 24) for value in CHANNEL_CODES])
    codes = Counter()
    span = 2 * FRAME_DIBITS
    slots = [2 * at for at in range(anchor % span + FRAME_DIBITS, count - 11, span)]
    if header is not None:
        slots.append(2 * header["start"] + 168)
    for start in slots:
        distance = (table != bits[start : start + 24][None, :]).sum(axis=1)
        nearest = int(distance.argmin())
        if distance[nearest] <= MAX_SYNC_ERRORS:
            codes[CHANNEL_CODES[nearest]] += 1
    code = codes.most_common(1)[0][0] if codes else None
    seen = max(1, sum(times >= 2 for times in codes.values())) if codes else 0  # one misread slot is not a code
    code_bits = _bits(code, 24) if code is not None else None

    frames, ends = [], []
    origin = anchor % FRAME_DIBITS
    for index, at in enumerate(range(origin, count, FRAME_DIBITS)):
        start = 2 * at
        is_sync = (at - anchor) % span == 0
        if at + END_DIBITS <= count and fs3_errors[at] <= MAX_SYNC_ERRORS:
            blocks = [_read_end(bits[start + 24 : start + 60]), _read_end(bits[start + 60 : start + 96])]
            if any(block["ok"] for block in blocks):
                ends.append({"start": at, "index": index, "fs3_errors": int(fs3_errors[at]), "blocks": blocks})
        if at + FRAME_DIBITS > count:
            continue
        if header is not None and at < header["start"] + HEADER_DIBITS:
            continue
        if is_sync:
            errors = int(fs2_errors[at])
        elif code_bits is not None:
            errors = int((bits[start : start + 24] != code_bits).sum())
        else:
            continue
        if errors > MAX_SYNC_ERRORS:
            continue
        cch = _read_cch(bits[start + 24 : start + 96])
        if cch["ok"] and cch["fn"] % 2 != (0 if is_sync else 1):
            cch = {"ok": False, "errors": cch["errors"]}  # a frame number that cannot be in this slot: a false pass
        tch = bits[start + 96 : start + 384].reshape(4, VOICE_BITS)
        frames.append(
            {
                "start": at,
                "index": index,
                "kind": "fs2" if is_sync else "cc",
                "sync_errors": errors,
                "cch": cch,
                "voice": [np.packbits(chunk).tobytes() for chunk in tch],
            }
        )
    # An end frame ends the call, so nothing readable follows it. Five channel codes are within the sync tolerance
    # of FS3 and a control channel can pass an end block's CRC-7: such a slot has readable frames after it.
    readable = [frame["start"] for frame in frames if frame["cch"]["ok"]]
    after = [candidate for candidate in ends if not readable or candidate["start"] > readable[-1]]
    at_last = [candidate for candidate in ends if readable and candidate["start"] == readable[-1]]
    end = after[0] if after else (at_last[0] if at_last else None)
    if end is not None:
        frames = [frame for frame in frames if frame["start"] < end["start"]]
    good = [frame["cch"] for frame in frames if frame["cch"]["ok"]]
    heads = [block for block in (header["hi"] if header else []) if block["ok"]]
    if not good and not heads:
        return None

    said = [*heads, *good]
    mode, _ = _majority(block["mode"] for block in said)
    version, _ = _majority(block["version"] for block in said)
    comms, _ = _majority(block["format"] for block in said)
    called = own = ids_from = None
    if heads:
        called, own, ids_from = heads[0]["called"], heads[0]["own"], "header"
    else:
        halves = [_majority(block["id"] for block in good if block["fn"] == fn)[0] for fn in range(4)]
        if halves[0] is not None and halves[1] is not None:
            called, ids_from = (halves[0] << 12) | halves[1], "cch"
        if halves[2] is not None and halves[3] is not None:
            own, ids_from = (halves[2] << 12) | halves[3], "cch"
    for frame in frames:
        cch = frame["cch"]
        if mode not in VOICE_MODES or (cch["ok"] and cch["mode"] == 5 and cch["data"]):
            frame["voice"] = [None] * 4

    parts = {
        "sync": (
            sum(f["sync_errors"] for f in frames if f["kind"] == "fs2")
            + (header["fs1_errors"] if header else 0)
            + (end["fs3_errors"] if end else 0),
            24 * sum(f["kind"] == "fs2" for f in frames) + (48 if header else 0) + (24 if end else 0),
            0,
        ),
        "colour": (
            sum(f["sync_errors"] for f in frames if f["kind"] == "cc")
            + (int((_bits(header["code"], 24) != code_bits).sum()) if header and code_bits is not None else 0),
            24 * sum(f["kind"] == "cc" for f in frames) + (24 if header and code_bits is not None else 0),
            0,
        ),
    }
    for name, blocks, width in (
        ("cch", [f["cch"] for f in frames], 72),
        ("header", header["hi"] if header else [], 120),
        ("end", end["blocks"] if end else [], 36),
    ):
        passed = [block for block in blocks if block["ok"]]
        parts[name] = (sum(block["errors"] for block in passed), width * len(passed), len(blocks) - len(passed))
    start_known, end_known = bool(heads), end is not None
    first = (header["start"] + HEADER_DIBITS - origin) // FRAME_DIBITS if start_known else None
    last = end["index"] - 1 if end_known else None
    if first is None and frames:
        first = frames[0]["index"]
    if last is None and frames:
        last = frames[-1]["index"]
    slots = max(0, last - first + 1) if first is not None and last is not None else 0
    return {
        "frames": frames,
        "slots": slots,
        "span": (first, last) if slots else None,
        "span_start": origin + first * FRAME_DIBITS if slots else None,
        "start_known": start_known,
        "end_known": end_known,
        "first": frames[0]["start"] if frames else (header["start"] if header else anchor),
        "header": header,
        "end": end,
        "colour": colour(code) if code is not None else None,
        "colours_seen": seen,
        "called": called,
        "own": own,
        "ids_from": ids_from,
        "mode": mode,
        "version": version,
        "format": comms,
        "emergency": bool(_majority(block["emergency"] for block in said)[0]),
        "ber": (
            sum(part[0] for part in parts.values()),
            sum(part[1] for part in parts.values()),
            len(frames) + (1 if header else 0) + (1 if end else 0),
        ),
        "ber_parts": parts,
    }
