# ruff: noqa: SIM102
"""Experimental receive-only M17 decoder. Channel coding constants checked against
independent libm17 vectors from the neighbouring firmware project's test suite.
"""

from collections import Counter

import numpy as np

SYNC = {"LSF": 0x55F7, "stream": 0xFF5D, "packet": 0x75FF, "BERT": 0xDF55, "EOT": 0x555D}
RANDOM = bytes.fromhex("d6b5e23082ff8462ba4e9690d898dd5d0cc85243911df86e682f35da14eacd76198dd580d133871357182d2978c3")
P1 = [1, 1, 0, 1] * 15 + [1]
P2 = [1] * 11 + [0]
P3 = [1] * 7 + [0]
ALPHABET = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-/."


def crc(data):
    v = 0xFFFF
    for c in data:
        v ^= c << 8
        for _ in range(8):
            v = ((v << 1) ^ (0x5935 if v & 0x8000 else 0)) & 0xFFFF
    return v


def callsign(data):
    n = int.from_bytes(data, "big")
    if n == 0xFFFFFFFFFFFF:
        return "@ALL"
    if not n or n >= 40**9:
        return None
    s = ""
    while n:
        n, i = divmod(n, 40)
        s += ALPHABET[i]
    return s


def lsf(data):
    typ = int.from_bytes(data[12:14], "big")
    return {
        "destination": callsign(data[:6]),
        "source": callsign(data[6:12]),
        "mode": "stream" if typ & 1 else "packet",
        "data_type": ["reserved", "data", "voice", "voice/data"][(typ >> 1) & 3],
        "can": (typ >> 7) & 15,
        "type_hex": f"{typ:04x}",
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


def decode_frame(frame):
    name = next((k for k, v in SYNC.items() if v == int.from_bytes(frame[:2], "big")), None)
    result = {"kind": name}
    if name not in ("LSF", "stream", "packet"):
        return result
    raw = np.frombuffer(bytes(a ^ b for a, b in zip(frame[2:], RANDOM)), dtype=np.uint8)
    bits = np.unpackbits(raw)
    idx = np.arange(368)
    bits = bits[(45 * idx + 92 * idx * idx) % 368]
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
    for f in frames:
        if f["kind"] != "packet":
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
    for f in stream:
        if f.get("last") and f is not frames[-1]:
            f["last"] = False
            f["last_dropped"] = "last flag before final grid frame"
    return result


def voice_pcm(result):
    import ctypes

    frames = result["frames"]
    setup = next((f for f in frames if f["kind"] == "LSF" and f.get("crc_ok")), None)
    if not setup or setup["mode"] != "stream" or setup["data_type"] != "voice" or int(setup["type_hex"], 16) & 0x18:
        return None
    if any(int(item["type_hex"], 16) & 0x18 for item in result.get("lich_lsf", [])):
        return None
    try:
        lib = ctypes.CDLL("libcodec2.so.1.2")
    except OSError:
        return None
    lib.codec2_create.argtypes = [ctypes.c_int]
    lib.codec2_create.restype = ctypes.c_void_p
    lib.codec2_destroy.argtypes = [ctypes.c_void_p]
    lib.codec2_decode.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_short), ctypes.POINTER(ctypes.c_ubyte)]
    state = lib.codec2_create(0)  # CODEC2_MODE_3200
    if not state:
        return None
    output = []
    try:
        for f in frames:
            if f["kind"] != "stream":
                continue
            data = bytes.fromhex(f["payload_hex"])
            for i in (0, 8):
                samples = (ctypes.c_short * 160)()
                bits = (ctypes.c_ubyte * 8).from_buffer_copy(data[i : i + 8])
                lib.codec2_decode(state, samples, bits)
                output.extend(samples)
    finally:
        lib.codec2_destroy(state)
    return np.asarray(output, dtype="<i2") if output else None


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


def reject_off_sequence(slots):
    """Reject stream numbers inconsistent with the prevailing frame clock.

    Count at most one vote per slot, so many phase candidates cannot outweigh
    independent frames. Leave short or ambiguous sequences alone.
    """
    votes = Counter()
    for slot, (_, frame) in slots.items():
        if frame["kind"] == "stream":
            votes[(frame["number"] - slot) % 32768] += 1
    if not votes:
        return slots
    offset, count = votes.most_common(1)[0]
    if count < 3 or count * 2 <= sum(votes.values()):
        return slots
    return {
        slot: item
        for slot, item in slots.items()
        if item[1]["kind"] != "stream" or (item[1]["number"] - slot) % 32768 == offset
    }


def inspect(audio, rate):
    result = {"profile": "M17", "inferred": True, "sync_found": False, "frames": []}
    if len(audio) < rate * 0.04:
        return result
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
            template = np.array([1, 3, -1, -3])[dib]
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
                indexes = np.argmin(abs(levels[:, None] - np.array([1, 3, -1, -3])), axis=1)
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
                )
                candidates.append((float(score[pos]), decoded))
    # A CRC-valid LSF supplies a frame-clock anchor. This prevents sync-like
    # bit patterns inside payloads being reported as additional frames.
    anchors = [f for _, f in candidates if f["kind"] == "LSF" and f.get("crc_ok")]
    if anchors:
        anchor = max(anchors, key=lambda f: f["sync_quality"])["time_s"]
        slots = {}
        for _, f in candidates:
            slot = round((f["time_s"] - anchor) / 0.04)
            if abs(f["time_s"] - (anchor + slot * 0.04)) > 0.002:
                continue
            if f["kind"] == "LSF" and not f.get("crc_ok"):
                continue
            if f["kind"] == "stream" and f.get("bit_errors", 100) >= 15:
                continue
            rank = (f.get("crc_ok", False), -f.get("bit_errors", 100), f["sync_quality"])
            if slot not in slots or rank > slots[slot][0]:
                slots[slot] = (rank, f)
        slots = reject_off_sequence(slots)
        result["frames"] = [slots[k][1] for k in sorted(slots)]
    else:
        # Without a CRC anchor only strong decoded stream candidates are shown;
        # their presence alone is not proof of M17.
        for _, f in sorted(candidates, reverse=True, key=lambda x: x[0]):
            if f["kind"] != "stream" or f.get("bit_errors", 100) >= 5:
                continue
            if all(abs(f["time_s"] - other["time_s"]) > 0.025 for other in result["frames"]):
                result["frames"].append(f)
        result["frames"].sort(key=lambda f: f["time_s"])
    result["sync_found"] = bool(result["frames"])
    return finish_frames(result)
