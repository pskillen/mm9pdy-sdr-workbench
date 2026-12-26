"""NXDN (Technical Specifications part 1-A, the common air interface) framing: frame sync word, scrambler, LICH,
SACCH, FACCH1 and the voice channel, at 2400 symbols/s (NXDN48) or 4800 (NXDN96).

Pure numpy, no I/O. `inspect` reads a stream of dibits (one per symbol, 0-3) and returns what it found; `build_call`
makes the dibits of a whole voice call for tests and demos. A frame is 192 symbols: FSW (10), LICH (8), SACCH (30)
and two 72-symbol halves that each hold a FACCH1 or two 72-bit AMBE+2 voice frames. Dibit 01 is +3, 00 is +1, 10 is
-1 and 11 is -3. The voice frames are cut out as they are on air, descrambled; nothing here decodes them.

The scrambler sequence was checked against an independent implementation's table; the other constants are from the
spec and not cross-checked (see docs/features/analysis/nxdn.md).
"""

from __future__ import annotations

from collections import Counter

import numpy as np
from scipy import signal

from workbench.dsp import m17

FSW = 0xCDF59  # 20 bits, 10 symbols
FSW_BITS = np.array([(FSW >> (19 - i)) & 1 for i in range(20)], np.uint8)
FRAME_DIBITS = 192
DIBIT_SYMBOL = np.array([1.0, 3.0, -1.0, -3.0])
LEVEL_DIBIT = np.array([3, 2, 0, 1])  # index of the level, lowest first -> dibit
MAX_FSW_ERRORS = 2  # bits of 20, for a frame on a grid two exact FSWs set
SCRAMBLER_START = 0x0E4  # PN9, x^9 + x^4 + 1: one bit per symbol after the FSW; a 1 inverts the symbol's sign
SACCH_AT, SLOT_AT, SLOT_BITS, VOICE_BITS = 36, (96, 240), 144, 72
SACCH_PATTERN = (1, 1, 1, 1, 1, 0, 1, 1, 1, 1, 1, 0)  # of every 12 coded bits the 6th and 12th are not sent
FACCH1_PATTERN = (1, 0, 1, 1)  # of every 4 coded bits the 2nd is not sent
SACCH_INTERLEAVE = np.array(
    [(i % 12) * 5 + i // 12 for i in range(60)]
)  # sent bit [i] of the coded bits is on air here
FACCH1_INTERLEAVE = np.array([(i % 16) * 9 + i // 16 for i in range(144)])
RF_CHANNELS = ("RCCH", "RTCH", "RDCH", "RTCH-C")
MESSAGE_TYPES = {0x01: "VCALL", 0x03: "VCALL_IV", 0x08: "TX_REL", 0x09: "DCALL_HDR", 0x0B: "DCALL_DATA", 0x10: "IDLE"}
CALL_TYPES = {0: "broadcast", 1: "group", 4: "individual", 6: "interconnect", 7: "speed dial"}
CIPHERS = ("none", "scramble", "des", "aes")
NOMINAL_HZ = {48: (1050.0, 350.0), 96: (2400.0, 800.0)}
SYMBOL_RATE = {48: 2400, 96: 4800}


def _scrambler() -> np.ndarray:
    """The 182 scrambler bits of a frame (symbols 10 to 191)."""
    register, out = SCRAMBLER_START, []
    for _ in range(FRAME_DIBITS - 10):
        out.append(register & 1)
        register = (register >> 1) | (((register ^ (register >> 4)) & 1) << 8)
    return np.array(out, np.int64)


SCRAMBLER = _scrambler()


def _bits(value: int, size: int) -> np.ndarray:
    return np.array([(value >> (size - 1 - i)) & 1 for i in range(size)], np.uint8)


def _int(bits) -> int:
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return value


def crc(bits, size: int) -> int:
    """NXDN's CRC-6 (x^6 + x^5 + x^2 + x + 1), CRC-12 (x^12 + x^11 + x^3 + x^2 + x + 1) or CRC-15, register all ones
    at the start."""
    poly = {6: 0x27, 12: 0x80F, 15: 0x4CC5}[size]
    mask = (1 << size) - 1
    value = mask
    for bit in bits:
        top = ((value >> (size - 1)) & 1) ^ int(bit)
        value = (value << 1) & mask
        if top:
            value ^= poly
    return value


def convolve(bits) -> np.ndarray:
    """The rate 1/2, constraint 5 code (1 + D^3 + D^4 and 1 + D + D^2 + D^4), first polynomial's bit first."""
    register, out = 0, []
    for bit in bits:
        register = ((register << 1) | int(bit)) & 0x1F
        out.extend(((register & 0x19).bit_count() & 1, (register & 0x17).bit_count() & 1))
    return np.array(out, np.uint8)


def _encode(info: np.ndarray, crc_size: int, pattern: tuple, interleave: np.ndarray) -> np.ndarray:
    whole = np.concatenate([info, _bits(crc(info, crc_size), crc_size), np.zeros(4, np.uint8)])
    coded = convolve(whole)
    sent = coded[np.resize(np.array(pattern, bool), len(coded))]
    out = np.zeros(len(sent), np.uint8)
    out[interleave] = sent
    return out


def _decode(on_air: np.ndarray, crc_size: int, pattern: tuple, interleave: np.ndarray) -> tuple[np.ndarray, bool, int]:
    """(the information bits, whether the CRC passed, the sent bits the Viterbi path disagrees with)."""
    sent = np.asarray(on_air)[interleave]
    size = (len(sent) * len(pattern) // sum(pattern)) // 2 - 4  # information and CRC bits
    packed, errors = m17.viterbi(sent, pattern, (size + 7) // 8, size)
    bits = np.unpackbits(np.frombuffer(packed, np.uint8))[:size]
    info = bits[: size - crc_size]
    return info, crc(info, crc_size) == _int(bits[size - crc_size :]), errors


def sacch_encode(info: np.ndarray) -> np.ndarray:
    """26 bits (structure 2, RAN 6, 18 of message) to the 60 SACCH bits on air."""
    return _encode(info, 6, SACCH_PATTERN, SACCH_INTERLEAVE)


def facch1_encode(info: np.ndarray) -> np.ndarray:
    """80 message bits to the 144 FACCH1 bits on air."""
    return _encode(info, 12, FACCH1_PATTERN, FACCH1_INTERLEAVE)


def lich_bits(rf: int, function: int, option: int, outbound: bool) -> np.ndarray:
    """The 16 LICH bits on air: the 7 information bits and an even parity bit over the top four, each followed by a 1
    (so every LICH symbol is an outer one)."""
    top = ((rf & 3) << 2) | (function & 3)
    octet = (top << 4) | ((option & 3) << 2) | (int(outbound) << 1) | (top.bit_count() & 1)
    return np.stack([_bits(octet, 8), np.ones(8, np.uint8)], axis=1).reshape(-1)


def message(kind: int, *, src: int = 0, dst: int = 0, call: int = 1, cipher: int = 0, key: int = 0, mode: int = 0):
    """An 80-bit layer 3 call message (VCALL 0x01, TX_REL 0x08): message type, call type and voice option, source,
    destination, cipher type and key ID."""
    octets = [kind & 0x3F, 0, ((call & 7) << 5) | (mode & 0x1F), src >> 8, src & 255, dst >> 8, dst & 255]
    return np.unpackbits(np.array([*octets, ((cipher & 3) << 6) | (key & 0x3F), 0, 0], np.uint8))


def read_message(bits: np.ndarray) -> dict:
    """The fields of a call message's first 64 bits. Only VCALL and TX_REL carry the IDs."""
    octets = np.packbits(np.asarray(bits[:64], np.uint8)).tolist()
    kind = octets[0] & 0x3F
    out = {"type": kind, "name": MESSAGE_TYPES.get(kind, f"0x{kind:02X}")}
    if kind in (0x01, 0x08):
        out.update(
            call=CALL_TYPES.get(octets[2] >> 5, "other"),
            mode=octets[2] & 0x1F,
            src=(octets[3] << 8) | octets[4],
            dst=(octets[5] << 8) | octets[6],
        )
    if kind == 0x01:
        out.update(cipher=CIPHERS[octets[7] >> 6], key=octets[7] & 0x3F)
    return out


def frame_dibits(lich: np.ndarray, sacch: np.ndarray, slots: tuple[np.ndarray, np.ndarray]) -> np.ndarray:
    """One frame on air from its 16 LICH bits, 60 SACCH bits and two 144-bit halves: FSW, then the rest scrambled."""
    bits = np.concatenate([FSW_BITS, lich, sacch, *slots]).reshape(-1, 2)
    dibits = (2 * bits[:, 0] + bits[:, 1]).astype(np.int64)
    dibits[10:] ^= 2 * SCRAMBLER
    return dibits


def build_call(
    superframes: int = 2,
    *,
    ran: int = 1,
    src: int = 1234,
    dst: int = 100,
    individual: bool = False,
    cipher: int = 0,
    key: int = 0,
    mode: int = 0,
    header: bool = True,
    release: bool = True,
    rng: np.random.Generator | None = None,
) -> list[tuple[str, np.ndarray]]:
    """The frames of a conventional voice call as `(label, 192 dibits)`: a header frame (VCALL in both FACCH1
    halves), `superframes` of four voice frames (the SACCH carries the VCALL in four parts; four random 72-bit voice
    frames each) and a release frame (TX_REL). Labels are H, V and R."""
    rng = rng or np.random.default_rng(1)
    fields = {"src": src, "dst": dst, "call": 4 if individual else 1, "cipher": cipher, "key": key, "mode": mode}
    call = message(0x01, **fields)

    def sacch(structure: int, part: np.ndarray) -> np.ndarray:
        return sacch_encode(np.concatenate([_bits(structure, 2), _bits(ran, 6), part]))

    def control(kind: int) -> np.ndarray:
        both = facch1_encode(message(kind, **fields))
        return frame_dibits(lich_bits(2, 0, 0, False), sacch(0, np.zeros(18, np.uint8)), (both, both))

    frames = [("H", control(0x01))] if header else []
    for _ in range(superframes):
        for part in range(4):
            voice = rng.integers(0, 2, (2, SLOT_BITS), dtype=np.uint8)
            chunk = call[18 * part : 18 * part + 18]
            frames.append(("V", frame_dibits(lich_bits(2, 2, 3, False), sacch(3 - part, chunk), (voice[0], voice[1]))))
    if release:
        frames.append(("R", control(0x08)))
    return frames


# --- reading frames -------------------------------------------------------------------------------------------------


def find_grid(dibits: np.ndarray) -> tuple[int, np.ndarray] | None:
    """Where the frames are: (the dibit index of the first frame, the FSW bit errors at every dibit). Two FSWs within
    one bit of the pattern, a whole number of frames apart, set the grid; None without them."""
    if len(dibits) < 10 + FRAME_DIBITS:
        return None
    want = (2 * FSW_BITS[0::2] + FSW_BITS[1::2]).astype(np.uint8)
    windows = np.lib.stride_tricks.sliding_window_view(np.asarray(dibits, np.uint8), 10)
    errors = np.bitwise_count(windows ^ want[None, :]).sum(axis=1)
    hits = np.flatnonzero(errors <= 1)
    if len(hits) < 2:
        return None
    phase, count = Counter((hits % FRAME_DIBITS).tolist()).most_common(1)[0]
    if count < 2:
        return None
    return int(hits[hits % FRAME_DIBITS == phase][0]), errors


def _read_frame(dibits: np.ndarray) -> dict:
    """One frame's 192 dibits: LICH, SACCH and its two halves. `errors` and `coded_bits` count what the codes saw."""
    plain = dibits.copy()
    plain[10:] ^= 2 * SCRAMBLER
    bits = np.stack([plain >> 1, plain & 1], axis=1).reshape(-1).astype(np.uint8)
    octet = _int(bits[20:36:2])
    top = octet >> 4
    filler = int(8 - bits[21:36:2].sum())
    lich = {
        "ok": (top.bit_count() & 1) == (octet & 1) and filler <= 2,
        "rf": RF_CHANNELS[octet >> 6],
        "function": (octet >> 4) & 3,
        "option": (octet >> 2) & 3,
        "outbound": bool(octet & 2),
    }
    out: dict = {"lich": lich, "errors": filler, "coded_bits": 8, "sacch": None, "facch1": [], "voice": [None] * 4}
    out["lich_filler_errors"] = filler
    if not lich["ok"] or lich["function"] == 1:  # a UDCH frame has no SACCH; nothing more is read from it
        return out
    info, ok, errors = _decode(bits[SACCH_AT : SACCH_AT + 60], 6, SACCH_PATTERN, SACCH_INTERLEAVE)
    out["sacch"] = {"ok": ok, "structure": _int(info[:2]), "ran": _int(info[2:8]), "data": info[8:26]}
    out["sacch"].update(errors=int(errors), zero=not bits[SACCH_AT : SACCH_AT + 60].any())
    if ok:
        out["errors"] += errors
        out["coded_bits"] += 60
    for half, at in enumerate(SLOT_AT):
        chunk = bits[at : at + SLOT_BITS]
        voiced = lich["rf"] != "RCCH" and bool(lich["option"] & (2 >> half))  # option bit 1: first half is voice
        if voiced:
            out["voice"][2 * half] = np.packbits(chunk[:VOICE_BITS]).tobytes()
            out["voice"][2 * half + 1] = np.packbits(chunk[VOICE_BITS:]).tobytes()
        elif lich["rf"] != "RCCH":
            info, ok, errors = _decode(chunk, 12, FACCH1_PATTERN, FACCH1_INTERLEAVE)
            out["facch1"].append({"ok": ok, "half": half, "errors": int(errors), **(read_message(info) if ok else {})})
            if ok:
                out["errors"] += errors
                out["coded_bits"] += SLOT_BITS
    return out


def _edge(dibits, frame, step):
    """A control message can survive a ruined sync. Keep that evidence out of the decode and BER."""
    at = frame["start"]
    while True:
        if step > 0 and any(m["ok"] and m["name"] == "TX_REL" for m in frame["facch1"]):
            return at, True
        adjacent = at + step
        if adjacent < 0 or adjacent + FRAME_DIBITS > len(dibits):
            break
        slot = dibits[adjacent : adjacent + FRAME_DIBITS]
        # VCALL repeats even in voice frames. Only a header preceded by a full
        # slot of padding or two-level preamble establishes the start.
        if step < 0 and np.unique(slot).size <= 2:
            return at, frame["lich"]["function"] == 0
        frame = _read_frame(slot)
        if not (frame["sacch"] and frame["sacch"]["ok"] and not frame["sacch"]["zero"]):
            break
        at = adjacent
    return at, False


def extend_span(found, samples, levels, lo, hi):
    """Count contiguous complete slots of clocked four-level modulation inside the RF interval.
    A slot of modulation establishes duration, but cannot confirm a header or release."""
    width = FRAME_DIBITS
    spacing = np.median(np.diff(levels))
    for side, step in (("start", -width), ("end", width)):
        if found[side + "_known"]:
            continue
        at = found["span_start"] - width if step < 0 else found["span_start"] + found["slots"] * width
        while lo <= at and at + width <= hi:
            distance = abs(samples[at : at + width, None] - levels)
            # Require all four levels and an open eye throughout, excluding quiet context and repeated preambles.
            decisions = distance.argmin(axis=1)
            if np.min(np.bincount(decisions, minlength=4)) < 12:
                break
            quarters = decisions.reshape(4, -1)
            if np.any(np.all(quarters[:, 2:] == quarters[:, :-2], axis=1)):
                break
            if np.any(np.median(distance.min(axis=1).reshape(4, -1), axis=1) > spacing / 4):
                break
            found["slots"] += 1
            if step < 0:
                found["span_start"] = at
            at += step


def inspect(dibits: np.ndarray) -> dict | None:
    """Every NXDN frame in a stream of dibits, or None when no frame grid is found.

    Returns `{"frames": [...], "slots", "ran", "rans_seen", "call", "ber": (errors, bits, frames)}`. `slots` is the
    number of 192-symbol slots supported by the frame grid and edge signalling; each frame is `{"start", "index"
    (its slot), "fsw_errors", "lich", "sacch", "facch1", "voice"}`. `call` is the VCALL (or TX_REL) read from a
    FACCH1 or put together from four SACCHs of a superframe, with `from` saying which. `ber` counts the FSW, the
    LICH filler and the SACCH and FACCH1 blocks whose CRC passed."""
    dibits = np.asarray(dibits, np.int64)
    grid = find_grid(dibits)
    if grid is None:
        return None
    first, fsw_errors = grid
    # A partial last frame can still have a good sync, LICH and SACCH. A sustained
    # one- or two-symbol pattern crossing its end is padding, not scrambled data.
    aligned = np.flatnonzero(fsw_errors[first::FRAME_DIBITS] <= MAX_FSW_ERRORS)
    stop = first + (int(aligned[-1]) + 1) * FRAME_DIBITS
    tail = dibits[stop - 32 : stop + 16]
    if len(tail) == 48 and np.array_equal(tail[2:], tail[:-2]):
        dibits = dibits[: stop - 32]
    frames = []
    for index, at in enumerate(range(first, len(dibits) - FRAME_DIBITS + 1, FRAME_DIBITS)):
        if fsw_errors[at] > MAX_FSW_ERRORS:
            continue
        frame = _read_frame(dibits[at : at + FRAME_DIBITS])
        if frame["lich"]["ok"]:
            frames.append({"start": at, "index": index, "fsw_errors": int(fsw_errors[at]), **frame})
    if not frames:
        return None
    start, start_known = _edge(dibits, frames[0], -FRAME_DIBITS)
    end, end_known = _edge(dibits, frames[-1], FRAME_DIBITS)
    sacchs = [f["sacch"] for f in frames if f["sacch"] and f["sacch"]["ok"]]
    rans = Counter(s["ran"] for s in sacchs)
    calls = [(m, "facch1") for f in frames for m in f["facch1"] if m["ok"] and "src" in m]
    parts: dict[int, np.ndarray] = {}
    for frame in frames:  # a superframe's SACCHs count the structure down 3, 2, 1, 0 over consecutive frames
        sacch = frame["sacch"]
        if not sacch or not sacch["ok"] or frame["lich"]["function"] != 2:
            parts = {}
            continue
        if sacch["structure"] == 3:
            parts = {}
        parts[sacch["structure"]] = (frame["index"], sacch["data"])
        if sacch["structure"] == 0 and len(parts) == 4 and parts[3][0] == frame["index"] - 3:
            found = read_message(np.concatenate([parts[k][1] for k in (3, 2, 1, 0)]))
            if "src" in found:
                calls.append(({"ok": True, **found}, "sacch"))
            parts = {}
    call = None
    if calls:
        vcalls = [c for c in calls if c[0]["type"] == 0x01] or calls
        key = Counter((c[0]["src"], c[0]["dst"], c[0]["call"]) for c in vcalls).most_common(1)[0][0]
        chosen = next(c for c in vcalls if (c[0]["src"], c[0]["dst"], c[0]["call"]) == key)
        call = {**chosen[0], "from": chosen[1]}
    # Keep physical half numbers even on a mixed voice/signalling frame.
    parts = {
        "sync": (sum(f["fsw_errors"] for f in frames), 20 * len(frames), 0),
        "lich_filler": (sum(f["lich_filler_errors"] for f in frames), 8 * len(frames), 0),
    }
    blocks = {"sacch": [f["sacch"] for f in frames if f["sacch"]]}
    for half, name in enumerate(("facch1_first", "facch1_second")):
        blocks[name] = [b for f in frames for b in f["facch1"] if b["half"] == half]
    for name, all_blocks in blocks.items():
        good = [b for b in all_blocks if b["ok"]]
        width = 60 if name == "sacch" else SLOT_BITS
        parts[name] = (sum(b["errors"] for b in good), width * len(good), len(all_blocks) - len(good))
    errors = sum(part[0] for part in parts.values())
    bits = sum(part[1] for part in parts.values())
    return {
        "frames": frames,
        "slots": (end - start) // FRAME_DIBITS + 1,
        "span_start": start,
        "start_known": start_known,
        "end_known": end_known,
        "first": first,
        "ran": rans.most_common(1)[0][0] if rans else None,
        "rans_seen": len(rans),
        "call": call,
        "messages": Counter(m["name"] for f in frames for m in f["facch1"] if m["ok"]),
        "ber": (errors, bits, len(frames)),
        "ber_parts": parts,
        "zero_sacch": sum(b["zero"] for b in blocks["sacch"]),
    }


# --- the modem ------------------------------------------------------------------------------------------------------


def _pulse(sps: int, response, span: int = 8) -> np.ndarray:
    """The impulse response of a frequency response `response(f)`, f in units of the symbol rate, `span` symbols each
    side, zero phase (so the pulse is symmetric: linear phase once centred)."""
    size = 64 * sps
    f = np.abs(np.fft.fftfreq(size, 1 / sps))
    pulse = np.fft.fftshift(np.real(np.fft.ifft(response(f))))
    return pulse[size // 2 - span * sps : size // 2 + span * sps + 1]


def _rrc_response(f: np.ndarray, alpha: float) -> np.ndarray:
    low, high = (1 - alpha) / 2, (1 + alpha) / 2
    cosine = np.where(f <= low, 1.0, np.where(f <= high, 0.5 * (1 + np.cos(np.pi / alpha * (f - low))), 0.0))
    return np.sqrt(cosine)


def rx_taps(sps: int, *, plain: bool = False, alpha: float = 0.2) -> np.ndarray:
    """The NXDN receive filter (TS 1-A section 3.5): a root-raised cosine (alpha 0.2) times pi f T / sin(pi f T), over
    |f| <= (1 + alpha) / 2T, linear phase, DC gain 1, the same at both rates. The sinc term undoes the transmitter's
    sin(x)/x (section 3.4), so a spec unit impulse reads 1 at its symbol instant.

    `plain` gives the root-raised cosine alone (DC gain 1): the receive filter for a transmitter that sends a plain
    root-raised cosine, which some radios do although the spec says otherwise."""
    high = (1 + alpha) / 2

    def spec(f):
        x = np.pi * np.where((f > 0) & (f < 1), f, 0.5)  # x/sin(x), 1 at DC; outside the band it is not used
        return _rrc_response(f, alpha) * np.where(f <= high, np.where(f > 0, x / np.sin(x), 1.0), 0.0)

    pulse = _pulse(sps, (lambda f: _rrc_response(f, alpha)) if plain else spec)
    return pulse / pulse.sum()


def tx_taps(sps: int, span: int = 8, alpha: float = 0.2, *, plain: bool = False) -> np.ndarray:
    """The NXDN transmit pulse (TS 1-A section 3.4): a root-raised cosine (alpha 0.2) times sin(x)/x, x = pi f T, over
    |f| <= (1 + alpha) / 2T. NXDN puts the sinc on transmit, the reverse of P25 C4FM. Scaled so a unit impulse reads 1
    at its symbol instant after `rx_taps`. `plain` is the root-raised cosine alone (an off-spec radio, read at 1
    through `rx_taps(sps, plain=True)`)."""
    high = (1 + alpha) / 2
    shaping = (lambda f: 1.0) if plain else (lambda f: np.sinc(f))
    pulse = _pulse(sps, lambda f: _rrc_response(f, alpha) * np.where(f <= high, shaping(f), 0.0), span)
    return pulse / signal.fftconvolve(pulse, rx_taps(sps, plain=plain, alpha=alpha)).max()


def to_dibits(levels: np.ndarray) -> np.ndarray:
    """Symbol decisions as level indexes (0 the lowest of the four) to dibits."""
    return LEVEL_DIBIT[np.asarray(levels)]
