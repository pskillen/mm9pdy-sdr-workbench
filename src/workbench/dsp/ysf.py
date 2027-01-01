"""Yaesu System Fusion. All positions count dibits from the start of the 100 ms frame.

See Yaesu Amateur Radio Digital Standards v1.02, sections 3 and 4. The dibit map
and extended Golay code match P25. The rate-1/2 convolutional code matches M17
without puncturing. Neither the frame layout nor the receive filter is P25's.
"""

from binascii import crc_hqx

import numpy as np

from workbench.dsp import m17, p25

FRAME = 480
SYNC = np.array([(0xD471C9634D >> i) & 3 for i in range(38, -1, -2)], np.uint8)
WHITEN = bytes.fromhex("93d751219c2f6cd0ef0ff83df1732094ed1e7cd8")
KINDS = ("Header", "Communication", "Terminator", "Test")
MODES = ("V/D 1", "Data FR", "V/D 2", "Voice FR")
CALLS = ("Group/CQ", "Radio ID", "Reserved", "Individual")


def _bits(dibits):
    return np.column_stack((dibits >> 1, dibits & 1)).astype(np.uint8).ravel()


def _decode(dibits):
    # The transmitter reads down the columns of a 20-row matrix. Four zero
    # bits bring the trellis back to state zero.
    coded = _bits(dibits.reshape(-1, 20).T.ravel())
    block, _ = m17.viterbi(coded, (1,), (len(dibits) - 4) // 8)
    return block, coded


def _checked(data):
    return crc_hqx(data[:-2], 0) ^ 0xFFFF == int.from_bytes(data[-2:], "big")


def _fich(symbols):
    block, coded = _decode(symbols)
    data = 0
    corrected = bytearray()
    for pos in range(0, 12, 3):
        word = int.from_bytes(block[pos : pos + 3], "big")
        distances = np.bitwise_count(p25.GOLAY24 ^ word)
        index = int(distances.argmin())
        if distances[index] > 3:
            return None
        data = (data << 12) | index
        corrected.extend(int(p25.GOLAY24[index]).to_bytes(3, "big"))
    raw = data.to_bytes(6, "big")
    if not _checked(raw):
        return None
    a, b, c, d = raw[:4]
    return {
        "fich": raw[:4].hex(),
        "fi": a >> 6,
        "cm": (a >> 2) & 3,
        "fn": (b >> 3) & 7,
        "ft": b & 7,
        "narrow": bool(c & 0x40),
        "dt": c & 3,
        "dg_id": d & 0x7F,
        "fich_errors": m17.coded_errors(coded, (1,), np.unpackbits(np.frombuffer(corrected, np.uint8))),
    }


def _addresses(frame, payload):
    """Only interpret data slots assigned to CSD1/2. Check the CRC before removing whitening."""
    fi, dt, fn = frame["fi"], frame["dt"], frame["fn"]
    chunks = payload.reshape(5, 72)
    if fi in (0, 2) or (fi == 1 and dt == 1 and fn == 0):
        blocks = [(0, chunks[:, :36]), (2, chunks[:, 36:])]
    elif fi == 1 and dt == 0 and fn < 2:
        blocks = [(2 * fn, chunks[:, :36])]
    elif fi == 1 and dt == 2 and fn < 4:
        blocks = [(fn, chunks[:, :20])]
    else:
        return
    fields = ("dst", "src", "downlink", "uplink")
    for first, symbols in blocks:
        encoded, _ = _decode(symbols.ravel())
        if not _checked(encoded):
            frame["csd_failed"] += 1
            continue
        frame["csd_ok"] += 1
        data = bytes(a ^ b for a, b in zip(encoded[:-2], WHITEN, strict=False))
        for offset in range(0, len(data), 10):
            field = fields[first + offset // 10]
            chunk = data[offset : offset + 10]
            if field == "dst" and frame["cm"] == 1:
                # Two radio IDs occupy the destination field, never a callsign.
                chunk = chunk[:5]
            if all(32 <= ch < 127 for ch in chunk) and chunk.strip():
                frame[field] = chunk.decode("ascii").strip()


def inspect(dibits: np.ndarray) -> list[dict]:
    """Find sync within three bit errors and require a valid FICH, even on the last partial frame."""
    if len(dibits) < 120:
        return []
    dibits = np.asarray(dibits, np.uint8)
    windows = np.lib.stride_tricks.sliding_window_view(dibits[:-100], len(SYNC))
    distances = np.bitwise_count(windows ^ SYNC).sum(axis=1)
    frames = []
    for index in np.flatnonzero(distances <= 3):
        start = int(index)
        if frames and start < frames[-1]["start"] + FRAME - 1:
            continue
        symbols = dibits[start : start + FRAME]
        frame = _fich(symbols[20:120])
        if frame is None:
            continue
        frame.update(
            start=start, sync_errors=int(distances[index]), csd_ok=0, csd_failed=0, complete=len(symbols) == FRAME
        )
        if frame["complete"]:
            _addresses(frame, symbols[120:])
            frame["air_hex"] = np.packbits(_bits(symbols)).tobytes().hex()
        frames.append(frame)
    return frames
