# ruff: noqa: SIM102
"""Experimental receive-only M17 decoder. Channel coding constants checked against
independent libm17 vectors from the neighbouring firmware project's test suite.
"""

from collections import Counter
from dataclasses import dataclass, field

import numpy as np

SYNC = {"LSF": 0x55F7, "stream": 0xFF5D, "packet": 0x75FF, "BERT": 0xDF55, "EOT": 0x555D}
RANDOM = bytes.fromhex("d6b5e23082ff8462ba4e9690d898dd5d0cc85243911df86e682f35da14eacd76198dd580d133871357182d2978c3")
P1 = [1, 1, 0, 1] * 15 + [1]
P2 = [1] * 11 + [0]
P3 = [1] * 7 + [0]
HASH_FIRST, HASH_LAST = 0xEE6B28000001, 0xF46108FFFFFF  # spec 2.2.0 A.3: "#" and up to 8 characters; destination only
ALPHABET = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-/."


def crc(data):
    v = 0xFFFF
    for c in data:
        v ^= c << 8
        for _ in range(8):
            v = ((v << 1) ^ (0x5935 if v & 0x8000 else 0)) & 0xFFFF
    return v


def callsign(data):
    """Text for a 6-byte address: @ALL, a base-40 callsign, or a 2.2.0 hash address (`#ROOM`). The reserved values
    (0 and 0xEE6B28000000) and application-use extended addresses give None."""
    n = int.from_bytes(data, "big")
    if n == 0xFFFFFFFFFFFF:
        return "@ALL"
    if HASH_FIRST <= n <= HASH_LAST:
        return "#" + _base40(n - 40**9)
    if not n or n >= 40**9:
        return None
    return _base40(n)


def _base40(n):
    s = ""
    while n:
        n, i = divmod(n, 40)
        s += ALPHABET[i]
    return s


_DATA_TYPES = ["reserved", "data", "voice", "voice/data"]
_KEY_BITS = {"scrambler": (8, 16, 24), "aes": (128, 192, 256)}


def _encryption(kind: str | None, size: int) -> str | None:
    """A plain name for an encryption field: `kind` is None, "scrambler", "aes" or anything else (unknown); `size`
    indexes the key length."""
    if kind is None:
        return None
    if kind in _KEY_BITS:
        bits = _KEY_BITS[kind][size] if size < 3 else "unknown"
        return f"Scrambled ({bits}-bit)" if kind == "scrambler" else f"Encrypted (AES {bits})"
    return "Encrypted (unknown method)"


def lsf(data):
    """Read a link setup frame. The TYPE field follows spec 2.2.0 (3.1.2): bit 0 stream (else packet), bits 1-2 the
    data type, bits 3-4 encryption, bits 5-6 the encryption subtype (the META type when encryption is None, and then
    ignored), bits 7-10 the CAN, and bit 11 the Signed Stream flag. Bits 15..12 are reserved and ignored. The
    3.0.0-draft layout is not read."""
    typ = int.from_bytes(data[12:14], "big")
    return {
        "destination": callsign(data[:6]),
        "source": callsign(data[6:12]),
        "mode": "stream" if typ & 1 else "packet",
        "data_type": _DATA_TYPES[(typ >> 1) & 3],
        "can": (typ >> 7) & 15,
        "type_hex": f"{typ:04x}",
        "encryption": _encryption((None, "scrambler", "aes", "?")[(typ >> 3) & 3], (typ >> 5) & 3),
        "signed": bool(typ & 0x0800),
        "meta_hex": data[14:28].hex(),
        "crc_ok": crc(data[:28]) == int.from_bytes(data[28:30], "big"),
    }


def viterbi(bits, pattern, length, bit_length=None):
    bit_length = length * 8 if bit_length is None else bit_length
    received = []
    j = 0
    for i in range((bit_length + 4) * 2):
        if pattern[i % len(pattern)]:
            received.append(int(bits[j]))
            j += 1
        else:
            received.append(-1)
    costs = [10**6] * 16
    costs[0] = 0
    hist = []
    for i in range(0, len(received), 2):
        nxt = [10**6] * 16
        prev = [0] * 16
        for state in range(16):
            for bit in (0, 1):
                reg = (state << 1) | bit
                ns = reg & 15
                a = (reg & 0x19).bit_count() & 1
                b = (reg & 0x17).bit_count() & 1
                cost = (
                    costs[state]
                    + (received[i] >= 0 and received[i] != a)
                    + (received[i + 1] >= 0 and received[i + 1] != b)
                )
                if cost < nxt[ns]:
                    nxt[ns] = cost
                    prev[ns] = state
        hist.append(prev)
        costs = nxt
    state = 0
    out = []
    for prev in reversed(hist):
        out.append(state & 1)
        state = prev[state]
    out.reverse()
    return bytes(np.packbits(np.array(out[:bit_length], dtype=np.uint8))), int(costs[0])


def _coded(frame):
    """A frame's 368 coded bits, the whitening and interleaving undone."""
    raw = np.frombuffer(bytes(a ^ b for a, b in zip(frame[2:], RANDOM)), dtype=np.uint8)
    idx = np.arange(368)
    return np.unpackbits(raw)[(45 * idx + 92 * idx * idx) % 368]


def decode_frame(frame):
    name = next((k for k, v in SYNC.items() if v == int.from_bytes(frame[:2], "big")), None)
    result = {"kind": name}
    if name not in ("LSF", "stream", "packet"):
        return result
    bits = _coded(frame)
    if name == "LSF":
        data, metric = viterbi(bits, P1, 30)
        result.update(lsf(data), raw_hex=data.hex())
    elif name == "packet":
        data, metric = viterbi(bits, P3, 26, 206)
        result.update(payload_hex=data[:25].hex(), packet_last=bool(data[25] & 0x80), counter=(data[25] >> 2) & 31)
    else:
        result["lich"] = decode_lich(bytes(np.packbits(bits[:96])))
        data, metric = viterbi(bits[96:], P2, 18)
        num = int.from_bytes(data[:2], "big")
        result.update(number=num & 0x7FFF, last=bool(num & 0x8000), payload_hex=data[2:].hex())
    result["bit_errors"] = metric
    return result


def encode(data_bits, pattern):
    """The punctured convolutional code of `data_bits` (four flush bits added), as the coded bits sent on air: the
    inverse of `viterbi`."""
    out = []
    state = 0
    for i, bit in enumerate([*(int(b) for b in data_bits), 0, 0, 0, 0]):
        reg = (state << 1) | bit
        state = reg & 15
        for j, taps in enumerate((0x19, 0x17)):
            if pattern[(2 * i + j) % len(pattern)]:
                out.append((reg & taps).bit_count() & 1)
    return np.array(out, dtype=np.uint8)


def coded_errors(received, pattern, data_bits):
    """How many of the coded bits received differ from the ones `data_bits` would have been sent as."""
    sent = encode(data_bits, pattern)
    return int(np.count_nonzero(np.asarray(received[: len(sent)]) != sent))


def errors_against(frame, decoded):
    """How many coded bits of `frame` (the 48 bytes as received at some timing) differ from what the `decoded` frame
    was sent as: `decoded`'s fields encoded again. Its LICH is not part of the count, as it is not part of the
    Viterbi metric. None for a kind with no convolutional code."""
    kind = decoded["kind"]
    if kind == "LSF":
        data, pattern, length, received = bytes.fromhex(decoded["raw_hex"]), P1, 240, _coded(frame)
    elif kind == "stream":
        number = decoded["number"] | (0x8000 if decoded["last"] else 0)
        data = number.to_bytes(2, "big") + bytes.fromhex(decoded["payload_hex"])
        pattern, length, received = P2, 144, _coded(frame)[96:]
    elif kind == "packet":
        last = bytes([(0x80 if decoded["packet_last"] else 0) | (decoded["counter"] << 2)])
        data, pattern, length, received = bytes.fromhex(decoded["payload_hex"]) + last, P3, 206, _coded(frame)
    else:
        return None
    return coded_errors(received, pattern, np.unpackbits(np.frombuffer(data, dtype=np.uint8))[:length])


# Generator matrix from OpenRTX's Golay(24,12) implementation.
GOLAY_MATRIX = (0x8EB, 0x93E, 0xA97, 0xDC6, 0x367, 0x6CD, 0xD99, 0x3DA, 0x7B4, 0xF68, 0x63B, 0xC75)


def golay_encode(n):
    parity = 0
    for i, row in enumerate(GOLAY_MATRIX):
        if n & (1 << i):
            parity ^= row
    return (n << 12) | parity


_GOLAY = [golay_encode(i) for i in range(4096)]


def decode_lich(raw):
    values = []
    for i in range(0, 12, 3):
        word = int.from_bytes(raw[i : i + 3], "big")
        # Systematic data usually needs no search; correct up to three errors.
        n = word >> 12
        if (word ^ _GOLAY[n]).bit_count() > 3:
            n = next((j for j, c in enumerate(_GOLAY) if (word ^ c).bit_count() <= 3), None)
        if n is None:
            return None
        values.append(n)
    packed = sum(v << (36 - 12 * i) for i, v in enumerate(values)).to_bytes(6, "big")
    number = packed[5] >> 5
    return {"number": number, "chunk_hex": packed[:5].hex()} if number < 6 else None


def finish_frames(result):
    frames = result["frames"]
    chunks = {}
    assembled = []
    for frame in frames:
        if frame["kind"] == "stream":
            lich = frame.get("lich")
            if lich:
                chunks[lich["number"]] = bytes.fromhex(lich["chunk_hex"])
                if len(chunks) == 6:
                    data = b"".join(chunks[i] for i in range(6))
                    if crc(data[:28]) == int.from_bytes(data[28:], "big"):
                        if data.hex() not in [x["raw_hex"] for x in assembled]:
                            assembled.append(dict(lsf(data), raw_hex=data.hex()))
                    chunks = {}
    if assembled:
        result["lich_lsf"] = assembled
    packet = bytearray()
    expected = 0
    # Spec 2.2.0 3.1.2: a receiver discards a packet transmission whose encryption type is not None. The frames and
    # counts stay (this is an analyser); the payload is not reassembled and no text is shown.
    secret = next((item["encryption"] for item in _setup_frames(result) if item.get("encryption")), None)
    if secret and not any(f["kind"] == "packet" for f in frames):
        secret = None
    if secret:
        result["packets_reason"] = f"{secret}: the packet data cannot be read without the key."
    for f in frames:
        if secret or f["kind"] != "packet":
            continue
        data = bytes.fromhex(f["payload_hex"])
        if f["packet_last"]:
            if f["counter"] > 25:
                break
            packet.extend(data[: f["counter"]])
            if len(packet) >= 3:
                ok = crc(packet[:-2]) == int.from_bytes(packet[-2:], "big")
                entry = {"crc_ok": ok, "payload_hex": packet[:-2].hex(), "type": packet[0]}
                if ok and packet[0] == 5:
                    entry["text"] = bytes(packet[1:-2]).rstrip(b"\0").decode("utf-8", errors="replace")
                result.setdefault("packets", []).append(entry)
            packet = bytearray()
            expected = 0
        elif f["counter"] == expected:
            packet.extend(data)
            expected += 1
        else:
            packet = bytearray()
            expected = 0
    stream = [f for f in frames if f["kind"] == "stream"]
    # A transmitter sends an EoT after the final stream frame, so the final stream frame is the last one before it.
    ended = len(frames)
    while ended and frames[ended - 1]["kind"] == "EOT":
        ended -= 1
    final = frames[ended - 1] if ended else None
    for f in stream:
        if f.get("last") and f is not final:
            f["last"] = False
            f["last_dropped"] = "last flag before final grid frame"
    return result


def rrc(rate):
    sps = rate / 4800.0
    t = np.arange(-int(5 * sps), int(5 * sps) + 1) / sps
    a = 0.5
    h = np.empty_like(t)
    for i, x in enumerate(t):
        if abs(x) < 1e-9:
            h[i] = 1 + a * (4 / np.pi - 1)
        elif abs(abs(x) - 1 / (4 * a)) < 1e-9:
            h[i] = (
                a / np.sqrt(2) * ((1 + 2 / np.pi) * np.sin(np.pi / (4 * a)) + (1 - 2 / np.pi) * np.cos(np.pi / (4 * a)))
            )
        else:
            h[i] = (np.sin(np.pi * x * (1 - a)) + 4 * a * x * np.cos(np.pi * x * (1 + a))) / (
                np.pi * x * (1 - (4 * a * x) ** 2)
            )
    return h / h.sum()


def reject_off_sequence(slots, *, signed=False):
    """Reject stream numbers inconsistent with the prevailing frame clock.

    Count at most one vote per slot, so many phase candidates cannot outweigh
    independent frames. Leave short or ambiguous sequences alone.
    """
    votes = Counter()
    for slot, (_, frame) in slots.items():
        if frame["kind"] == "stream" and (not signed or frame["number"] not in SIGNATURE_FRAMES):
            votes[(frame["number"] - slot) % FRAME_WRAP] += 1
    if not votes:
        return slots
    offset, count = votes.most_common(1)[0]
    if count < 3 or count * 2 <= sum(votes.values()):
        return slots
    return {
        slot: item
        for slot, item in slots.items()
        if item[1]["kind"] != "stream"
        or (signed and item[1]["number"] in SIGNATURE_FRAMES)
        or (item[1]["number"] - slot) % FRAME_WRAP == offset
    }


_LEVELS = np.array([1, 3, -1, -3])


def _sync_candidates(audio, rate):
    """Every sync word found at every sample phase, decoded: `(sync score, frame, start in samples, the 48 bytes
    read at that phase)`. One frame on air shows up several times here, once for each sample phase near its true
    timing."""
    if len(audio) < rate * 0.04:
        return []
    filtered = np.convolve(audio, rrc(rate), mode="same")
    sps = rate / 4800
    # Search all integer timing phases. Four-level calibration is fitted independently
    # to each candidate sync, avoiding signal tails and carrier offsets.
    candidates = []
    for phase in range(int(np.ceil(sps))):
        samples = np.interp(
            phase + np.arange(int((len(filtered) - phase) / sps)) * sps, np.arange(len(filtered)), filtered
        )
        for name, word in SYNC.items():
            bits = np.unpackbits(np.frombuffer(word.to_bytes(2, "big"), dtype=np.uint8))
            dib = bits[::2] * 2 + bits[1::2]
            template = _LEVELS[dib]
            if len(samples) < 8:
                continue
            corr = np.correlate(samples, template - template.mean(), mode="valid")
            power = (
                np.convolve(samples * samples, np.ones(8), mode="valid")
                - np.convolve(samples, np.ones(8), mode="valid") ** 2 / 8
            )
            score = corr / np.sqrt(np.maximum(power * np.sum((template - template.mean()) ** 2), 1e-9))
            for pos in np.flatnonzero(score > 0.985):
                if pos + 192 > len(samples):
                    continue
                y = samples[pos : pos + 192]
                scale = corr[pos] / np.sum((template - template.mean()) ** 2)
                off = y[:8].mean() - scale * template.mean()
                if scale < 300 or scale > 1400:
                    continue
                levels = (y - off) / scale
                indexes = np.argmin(abs(levels[:, None] - _LEVELS), axis=1)
                bb = np.empty(384, dtype=np.uint8)
                bb[::2] = indexes >> 1
                bb[1::2] = indexes & 1
                frame = bytes(np.packbits(bb))
                decoded = decode_frame(frame)
                if decoded["kind"] != name:
                    continue
                decoded.update(
                    time_s=round((phase + pos * sps) / rate, 4),
                    sync_quality=round(float(score[pos]), 3),
                    histogram=np.histogram(levels, bins=[-10, -2, 0, 2, 10])[0].tolist(),
                    # How far the frame's 192 symbols sit from the four levels (RMS, where the levels are 1 and 3):
                    # the eye at this sample phase. It knows nothing of the error correction.
                    eye_error=round(float(np.sqrt(np.mean(np.min(abs(levels[:, None] - _LEVELS), axis=1) ** 2))), 5),
                )
                candidates.append((float(score[pos]), decoded, phase + pos * sps, frame))
    return candidates


def _frame_candidates(audio, rate):
    """The frames found, one for each sync word: `(sync score, frame)`.

    A sync word is found at several sample phases around its true timing, and two things are taken from them.

    - **The frame** (whether it is kept, its fields, IDs and voice) is the phase that decodes best: a passed CRC,
      then the fewest corrected bits, then the sync score. So a frame any phase can decode is kept. Its
      `decode_errors` is that phase's corrected bits, which the accept rules and `_frame_rank` use.
    - **Its `bit_errors`, the figure the BER is made of,** is counted at the phase with the most open eye (the
      smallest `eye_error`, then the better sync score): how many of the coded bits read at that timing differ from
      the kept frame's, encoded again. It is not capped, so it can be 15 or more on a stream frame that was kept.

    A receiver sets its clock from the signal and takes the errors that come; reporting the corrected bits of the
    best-decoding phase, as this once did, read the BER low. Sync words of the same kind more than half a symbol
    apart are different frame alignments, not timings of one frame, and stay separate."""
    found = _sync_candidates(audio, rate)
    half_symbol = rate / 4800 / 2
    kept = []
    for name in SYNC:
        phases = []
        for item in sorted((item for item in found if item[1]["kind"] == name), key=lambda item: item[2]):
            if phases and item[2] - phases[-1][2] > half_symbol:
                kept.append(_one_frame(phases))
                phases = []
            phases.append(item)
        if phases:
            kept.append(_one_frame(phases))
    return [(score, frame) for score, frame, _ in sorted(kept, key=lambda item: item[2])]


def _one_frame(phases):
    score, frame, start, _ = max(phases, key=lambda item: _decode_rank(item[1]))
    eye = min(phases, key=_eye_rank)
    frame["eye_error"] = eye[1]["eye_error"]
    errors = errors_against(eye[3], frame)
    if errors is not None:
        frame["decode_errors"] = frame["bit_errors"]
        frame["bit_errors"] = errors
    return score, frame, start


def _eye_rank(item):
    score, frame, *_ = item
    return (frame["eye_error"], -score)


FRAME_S = 0.04
GRID_TOLERANCE_S = 0.002


def _decode_errors(frame):
    """The corrected bits of the decode a frame was kept by (`bit_errors` is the eye-timed count, for the BER)."""
    return frame.get("decode_errors", frame.get("bit_errors", 100))


def _decode_rank(frame):
    return (frame.get("crc_ok", False), -_decode_errors(frame), frame["sync_quality"])


def _frame_rank(frame):
    """Which frame a grid slot keeps when sync words at different alignments (or of different kinds) land in it:
    a passed CRC, then the fewest corrected bits of its decode, then the sync score. It mostly rejects a false sync
    word found in the payload a few symbols off."""
    return _decode_rank(frame)


def _on_grid(at, anchor):
    slot = round((at - anchor) / FRAME_S)
    return abs(at - anchor - slot * FRAME_S) <= GRID_TOLERANCE_S


def _grid_frames(candidates, anchor):
    slots = {}
    for _, frame in candidates:
        if not _on_grid(frame["time_s"], anchor["time_s"]):
            continue
        if frame["kind"] == "LSF" and not frame.get("crc_ok"):
            continue
        # The CRC-checked setup fixes the mode for this grid. Packet sync can occur in voice data.
        if frame["kind"] == "packet" and anchor.get("mode") == "stream":
            continue
        if frame["kind"] == "stream" and _decode_errors(frame) >= 15:
            continue
        slot = round((frame["time_s"] - anchor["time_s"]) / FRAME_S)
        rank = _frame_rank(frame)
        if slot not in slots or rank > slots[slot][0]:
            slots[slot] = (rank, frame)
    return slots


def _distinct(candidates, accept):
    kept = []
    for _, frame in sorted(candidates, key=lambda x: _frame_rank(x[1]), reverse=True):
        if accept(frame) and all(abs(frame["time_s"] - other["time_s"]) > 0.025 for other in kept):
            kept.append(frame)
    return sorted(kept, key=lambda frame: frame["time_s"])


def same_stream(previous, current, *, signed=False):
    """Whether two retained frames agree in both air time and sequence number."""
    gap = current["time_s"] - previous["time_s"]
    if gap < GRID_TOLERANCE_S or not _on_grid(current["time_s"], previous["time_s"]):
        return False
    slots = round(gap / FRAME_S)
    if signed and slots <= len(SIGNATURE_FRAMES):
        if previous["number"] in SIGNATURE_FRAMES or current["number"] in SIGNATURE_FRAMES:
            return True
    return (current["number"] - previous["number"]) % FRAME_WRAP == slots


def _late_groups(candidates):
    strong = _distinct(candidates, lambda f: f["kind"] == "stream" and _decode_errors(f) < 5)
    groups = []
    for frame in strong:
        if not groups or not same_stream(groups[-1][-1], frame, signed=True):
            groups.append([])
        groups[-1].append(frame)
    return groups


def frame_result(frames):
    return finish_frames({"profile": "M17", "inferred": True, "sync_found": bool(frames), "frames": frames})


def _late_results(candidates, *, minimum):
    groups = _late_groups(candidates)
    eots = _distinct(candidates, lambda f: f["kind"] == "EOT")
    results = []
    for frames in groups:
        if len(frames) < minimum:
            continue
        last = frames[-1]["time_s"]
        eot = next((f for f in eots if abs(f["time_s"] - last - FRAME_S) <= GRID_TOLERANCE_S), None)
        if eot is not None:
            frames.append(eot)
        results.append(frame_result(frames))
    return results


def inspect_streams(audio, rate):
    """Fit each CRC-checked link setup or late-entry sequence on its own frame grid."""
    candidates = _frame_candidates(audio, rate)
    anchors = _distinct(candidates, lambda f: f["kind"] == "LSF" and f.get("crc_ok"))
    if not anchors:
        return _late_results(candidates, minimum=1)

    streams = []
    stops = [*(f["time_s"] - GRID_TOLERANCE_S for f in anchors[1:]), float("inf")]
    early = [item for item in candidates if item[1]["time_s"] < anchors[0]["time_s"] - GRID_TOLERANCE_S]
    streams.extend(_late_results(early, minimum=2))
    for anchor, stop in zip(anchors, stops, strict=True):
        start = anchor["time_s"] - GRID_TOLERANCE_S
        local = [item for item in candidates if start <= item[1]["time_s"] < stop]
        grid = _grid_frames(local, anchor)
        end = min((slot for slot, (_, f) in grid.items() if f["kind"] == "EOT"), default=max(grid))
        # A later late entry can land on the same grid and outnumber the
        # earlier stream, so find a restart before voting on the sequence.
        signed = anchor.get("signed", False)
        groups = [
            group for group in _late_groups(local) if len(group) > 1 and _on_grid(group[0]["time_s"], anchor["time_s"])
        ]
        restart = next(
            (group[0]["time_s"] for group in groups[1:] if not same_stream(groups[0][-1], group[0], signed=signed)),
            float("inf"),
        )
        grid = {
            slot: item for slot, item in grid.items() if slot <= end and item[1]["time_s"] < restart - GRID_TOLERANCE_S
        }
        grid = reject_off_sequence(grid, signed=signed)
        retained = [grid[k][1] for k in sorted(grid)]
        streams.append(frame_result(retained))
        late = [item for item in local if item[1]["time_s"] > retained[-1]["time_s"] + GRID_TOLERANCE_S]
        streams.extend(_late_results(late, minimum=2))
    return streams


def inspect(audio, rate):
    """Read the primary frame stream for callers that consume one M17 result."""
    streams = inspect_streams(audio, rate)
    return next((stream for stream in streams if has_voice(stream)), None) or (
        streams[0] if streams else frame_result([])
    )


# A signed stream ends with an Authentication Frame (FN 0x7FFB) and four signature frames (0x7FFC-0x7FFF): not voice
# (spec 2.2.0, 'Digital Signatures').
SIGNATURE_FRAMES = range(0x7FFB, 0x8000)
FRAME_WRAP = 0x8000
MAX_FILL = 300  # a bigger jump in frame numbers is a break in the stream, not loss: no silence is made for it
NO_SETUP = "No link setup frame was recovered, so the codec is unknown and the voice was not decoded."
NO_FRAMES = "No voice frames were decoded."


@dataclass
class VoicePlan:
    """The Codec 2 frames of a key-up's voice, in order, ready to decode. `reason` is None when there is voice to
    decode, else the plain reason there is none. `slots` holds one entry per Codec 2 frame (two per stream frame at
    3200, one at 1600); a `None` entry is silence for a missed frame. `slot_times_s` gives each slot's time from
    the start of the analysed samples. Missing slots follow the last retained frame's grid, and a slot has no time
    if its source frame had none."""

    reason: str | None
    rate: int | None = None
    slots: list[bytes | None] = field(default_factory=list)
    frames: int = 0
    missing: int = 0
    skipped: int = 0
    type_hex: str | None = None
    slot_times_s: list[float | None] = field(default_factory=list)
    non_voice_times_s: list[float] = field(default_factory=list)


def _setup_frames(result) -> list[dict]:
    """Every link setup the key-up gave: the CRC-good LSF frames first, then those rebuilt from LICH chunks."""
    direct = [f for f in result["frames"] if f["kind"] == "LSF" and f.get("crc_ok")]
    return [*direct, *result.get("lich_lsf", [])]


def has_voice(result) -> bool:
    """Recognize voice-bearing streams even when the setup forbids decoding."""
    setups = _setup_frames(result)
    if not setups or setups[0]["mode"] != "stream" or setups[0]["data_type"] not in ("voice", "voice/data"):
        return False
    signed = any(setup.get("signed") for setup in setups)
    return any(f["kind"] == "stream" and (not signed or f["number"] not in SIGNATURE_FRAMES) for f in result["frames"])


def _append_voice_slots(plan: VoicePlan, start: float | None, step: float, data: bytes | None) -> None:
    # 3200: two 20 ms codec frames. 1600: one 40 ms frame, and the other 8 bytes are data (spec Table 2.11).
    for index in range(2 if plan.rate == 3200 else 1):
        plan.slots.append(None if data is None else data[index * 8 : (index + 1) * 8])
        plan.slot_times_s.append(None if start is None else start + index * step)


def voice_plan(result) -> VoicePlan:
    """From an `inspect` result, the voice frames to decode, or why there are none. The first CRC-good LSF says what
    the stream is (the first LICH-rebuilt one if there is none); if any setup says encrypted there is no audio.
    Stream frames with 1-14 corrected bits are used as they are; frame numbers absent between the first and last
    decoded one become silence (`missing`); a signed stream's authentication and signature frames are left out (`skipped`)."""
    setups = _setup_frames(result)
    if not setups:
        return VoicePlan(NO_SETUP)
    setup = setups[0]
    plan = VoicePlan(None, type_hex=setup["type_hex"])
    secret = next((item["encryption"] for item in setups if item.get("encryption")), None)
    if secret:
        plan.reason = f"{secret}: the voice cannot be decoded without the key."
    elif setup["mode"] == "packet":
        plan.reason = "Packet mode: no voice in this transmission."
    elif setup["data_type"] == "data":
        plan.reason = "Data-only stream: no voice."
    elif setup["data_type"] == "reserved":
        plan.reason = "The stream's payload type is reserved: no voice was decoded."
    if plan.reason:
        return plan
    plan.rate = 3200 if setup["data_type"] == "voice" else 1600
    signed = any(item.get("signed") for item in setups)
    slot_step = 0.02 if plan.rate == 3200 else 0.04
    previous = None
    previous_time = None
    for frame in (f for f in result["frames"] if f["kind"] == "stream"):
        number = frame["number"]
        at = frame.get("time_s")
        if signed and number in SIGNATURE_FRAMES:
            plan.skipped += 1
            if at is not None:
                plan.non_voice_times_s.append(at)
            continue
        if previous is not None:
            gap = (number - previous) % FRAME_WRAP - 1
            timed_gap = None if at is None or previous_time is None else round((at - previous_time) / FRAME_S) - 1
            if 0 < gap <= MAX_FILL and (timed_gap is None or gap <= timed_gap):
                for step in range(1, gap + 1):
                    if signed and (previous + step) % FRAME_WRAP in SIGNATURE_FRAMES:
                        continue
                    plan.missing += 1
                    start = None if previous_time is None else previous_time + step * FRAME_S
                    _append_voice_slots(plan, start, slot_step, None)
        previous = number
        previous_time = at
        _append_voice_slots(plan, previous_time, slot_step, bytes.fromhex(frame["payload_hex"]))
        plan.frames += 1
    if not plan.frames:
        plan.reason = NO_FRAMES
    return plan
