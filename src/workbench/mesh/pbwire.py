"""Small protobuf wire reader and writer, independent of generated schemas."""

from collections.abc import Iterator


class WireError(ValueError):
    """Malformed or unsupported protobuf wire data."""


def _varint(data: bytes, offset: int) -> tuple[int, int]:
    value = 0
    for shift in range(0, 70, 7):
        if offset >= len(data):
            raise WireError("Truncated varint")
        byte = data[offset]
        offset += 1
        if shift == 63 and byte > 1:
            raise WireError("Varint is too large")
        value |= (byte & 127) << shift
        if byte < 128:
            return value, offset
    raise WireError("Varint is too large")


def walk(data: bytes) -> Iterator[tuple[int, int, int | bytes]]:
    offset = 0
    while offset < len(data):
        tag, offset = _varint(data, offset)
        field, wire = tag >> 3, tag & 7
        if not field or field > 0x1FFFFFFF:
            raise WireError("Invalid field number")
        if wire == 0:
            value, offset = _varint(data, offset)
        elif wire in (1, 2, 5):
            if wire == 2:
                size, offset = _varint(data, offset)
            else:
                size = 8 if wire == 1 else 4
            end = offset + size
            if end > len(data):
                raise WireError("Truncated field")
            raw = data[offset:end]
            value = raw if wire == 2 else int.from_bytes(raw, "little")
            offset = end
        else:
            raise WireError("Unsupported wire type")
        yield field, wire, value


def _encode(value: int) -> bytes:
    if not 0 <= value < 1 << 64:
        raise WireError("Integer out of range")
    result = bytearray()
    while value >= 128:
        result.append((value & 127) | 128)
        value >>= 7
    result.append(value)
    return bytes(result)


def message(*fields: tuple[int, int, int | bytes]) -> bytes:
    result = bytearray()
    for field, wire, value in fields:
        if not 0 < field <= 0x1FFFFFFF or wire not in (0, 1, 2, 5):
            raise WireError("Invalid field or wire type")
        result.extend(_encode((field << 3) | wire))
        if wire == 2:
            if not isinstance(value, bytes):
                raise WireError("Expected bytes")
            result.extend(_encode(len(value)))
            result.extend(value)
        else:
            if not isinstance(value, int):
                raise WireError("Expected integer")
            if wire == 0:
                result.extend(_encode(value))
            else:
                size = 8 if wire == 1 else 4
                if not 0 <= value < 1 << (size * 8):
                    raise WireError("Integer out of range")
                result.extend(value.to_bytes(size, "little"))
    return bytes(result)
