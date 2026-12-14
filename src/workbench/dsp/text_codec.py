"""TEXT packet formats, from Open UV5R Mini's documented format facts.

No firmware code is used. K5 framing was measured on the BK4819 radio.
"""

from __future__ import annotations

import binascii


def whiten(data: bytes, start: int = 0xA5) -> bytes:
    """Apply the 5RM whitening stream; applying it twice restores the input."""
    state = start
    result = bytearray()
    for byte in data:
        result.append(byte ^ state)
        state = ((state << 1) ^ (0x1D if state & 0x80 else 0)) & 0xFF
    return bytes(result)


def find_transform(data: bytes) -> str | None:
    """Find a 5RM frame hidden by byte/bit transforms or a different whitening seed."""
    if len(data) != 32:
        return None
    for swapped in (False, True):
        for reversed_bits in (False, True):
            for inverted in (False, True):
                transformed = bytes(int(f"{byte:08b}"[::-1], 2) if reversed_bits else byte for byte in data)
                if inverted:
                    transformed = bytes(byte ^ 0xFF for byte in transformed)
                if swapped:
                    transformed = bytes(v for i in range(0, 32, 2) for v in transformed[i : i + 2][::-1])
                for seed in (0xA5, *range(0xA5), *range(0xA6, 256)):
                    plain = whiten(transformed, seed)
                    if plain[0] != 0xB5 or plain[30:] != b"\x55\x55":
                        continue
                    if decode_5rm(whiten(plain)).get("ok"):
                        parts = []
                        if swapped:
                            parts.append("pairs swapped")
                        if reversed_bits:
                            parts.append("bits reversed")
                        if inverted:
                            parts.append("inverted")
                        if seed != 0xA5:
                            parts.append(f"LFSR start 0x{seed:02x}")
                        return "valid after " + ", ".join(parts) if parts else None
    return None


def decode_5rm(data: bytes) -> dict:
    """Read a 32-byte 5RM frame or the clear header of an encrypted frame."""
    if len(data) != 32:
        return {"format": "unknown", "ok": False, "check": "length"}
    if data == bytes([0x55]) * 32:
        return {"format": "unknown", "ok": False, "check": "self-check failure"}
    plain = whiten(data)
    magic, sender, number, flags = plain[:4]
    if magic not in (0xB5, 0xC5):
        return {"format": "unknown", "ok": False, "check": "whitening (byte 0)"}
    encrypted = magic == 0xC5
    parts = flags & (7 if encrypted else 15)
    part = flags >> 4
    result = {
        "format": "aes" if encrypted else "5rm",
        "sender": sender,
        "number": number,
        "part": part,
        "parts": parts,
    }
    if parts > (5 if encrypted else 2) or (parts and part >= parts):
        return {**result, "ok": False, "check": "header (byte 3)"}
    if encrypted:
        return {**result, "relay": bool(flags & 8), "ok": None, "check": "encrypted"}
    if plain[29] != (0x5A + sum(plain[:29])) & 0xFF:
        return {**result, "ok": False, "check": "checksum (byte 29)"}
    for index in (30, 31):
        if plain[index] != 0x55:
            return {**result, "ok": False, "check": f"trailer (byte {index})"}
    result.update(ok=True, check="ok", kind="message" if parts else "reply", raw_hex=data.hex())
    if parts:
        result["text"] = plain[4:29].split(b"\0", 1)[0].decode("ascii", errors="replace")
    else:
        result["reply_to"] = {"sender": plain[4], "number": plain[5]}
    return result


def seal_5rm(text: str, sender: int, number: int, part: int = 0, parts: int = 1) -> bytes:
    """Make a synthetic 5RM message for tests."""
    encoded = text.encode("ascii")
    if len(encoded) > 25 or parts not in (1, 2) or not 0 <= part < parts:
        raise ValueError("Invalid message length or part")
    frame = bytearray(32)
    frame[:4] = bytes((0xB5, sender, number, (part << 4) | parts))
    frame[4 : 4 + len(encoded)] = encoded
    frame[29] = (0x5A + sum(frame[:29])) & 0xFF
    frame[30:] = b"\x55\x55"
    return whiten(frame)


def seal_aes_header(sender: int, number: int, part: int = 0, parts: int = 1, *, relay: bool = False) -> bytes:
    """Make a synthetic encrypted-format header with an opaque zero-filled body."""
    if not 0 <= parts <= 5 or not 0 <= part <= 15 or (parts and part >= parts):
        raise ValueError("Invalid part")
    frame = bytearray(32)
    frame[:4] = bytes((0xC5, sender, number, (part << 4) | (8 if relay else 0) | parts))
    return whiten(frame)


def _scramble(data: bytes, seed: int, *, encode: bool) -> bytes:
    state = seed
    out = bytearray()
    for byte in data:
        result = 0
        for shift in range(7, -1, -1):
            bit = (byte >> shift) & 1
            transformed = bit ^ ((state >> 3) & 1) ^ ((state >> 6) & 1)
            state = ((state << 1) | (transformed if encode else bit)) & 0x7F
            result = (result << 1) | transformed
        out.append(result)
    return bytes(out)


def seal_k5(text: str, *, seed: int = 0x1B) -> bytes:
    """Build a synthetic K5 FIFO and CRC, then scramble it."""
    raw = text.encode("ascii")
    if not 1 <= len(raw) <= 50 or any(b < 32 or b > 126 for b in raw):
        raise ValueError("K5 text must be 1 to 50 printable ASCII characters")
    fifo = raw.ljust(72, b"\0")
    crc = binascii.crc_hqx(fifo, 0xFFFF)
    return _scramble(fifo + crc.to_bytes(2, "big"), seed, encode=True)


def decode_k5(data: bytes, *, search_seeds: bool = True) -> dict:
    """Descramble a K5 frame and verify its CRC, trying alternate seeds if needed."""
    if len(data) != 74:
        return {"ok": False, "check": "length"}
    seeds = (0x1B, *(i for i in range(128) if i != 0x1B)) if search_seeds else (0x1B,)
    first = None
    for seed in seeds:
        decoded = _scramble(data, seed, encode=False)
        fifo, received = decoded[:72], int.from_bytes(decoded[72:], "big")
        valid = binascii.crc_hqx(fifo, 0xFFFF) == received
        if first is None or valid:
            text = fifo.split(b"\0", 1)[0].decode("ascii", errors="replace")
            first = {
                "ok": valid,
                "check": "crc ok" if valid else "crc fail",
                "crc": received,
                "text": text,
                "length": len(text),
                "raw_hex": fifo.hex(),
            }
            if valid and seed != 0x1B:
                first["seed"] = seed
        if valid:
            break
    return first
