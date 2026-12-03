"""Read Meshtastic LoRa frames without generated protocol code."""

import math
import struct
from collections.abc import Sequence
from dataclasses import dataclass
from functools import reduce
from operator import xor

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .pbwire import WireError, walk

HEADER_LEN = 16
DEFAULT_PSK = bytes.fromhex("d4f1bb3a20290759f0bcffabcf4e6901")


@dataclass(frozen=True)
class Key:
    label: str
    secret: bytes
    channel: str | None = None


PUBLIC_KEYS = (Key("public key", DEFAULT_PSK, "LongFast"),)
PORTS = dict(
    enumerate(
        (
            "UNKNOWN_APP",
            "TEXT_MESSAGE_APP",
            "REMOTE_HARDWARE_APP",
            "POSITION_APP",
            "NODEINFO_APP",
            "ROUTING_APP",
            "ADMIN_APP",
            "TEXT_MESSAGE_COMPRESSED_APP",
            "WAYPOINT_APP",
            "AUDIO_APP",
            "DETECTION_SENSOR_APP",
        )
    )
) | {
    32: "REPLY_APP",
    33: "IP_TUNNEL_APP",
    34: "PAXCOUNTER_APP",
    64: "SERIAL_APP",
    65: "STORE_FORWARD_APP",
    66: "RANGE_TEST_APP",
    67: "TELEMETRY_APP",
    70: "TRACEROUTE_APP",
    71: "NEIGHBORINFO_APP",
    73: "MAP_REPORT_APP",
    256: "PRIVATE_APP",
}


def expand_psk(psk: bytes) -> bytes:
    if not psk or psk == b"\x00":
        return b""
    if len(psk) == 1:
        return DEFAULT_PSK[:-1] + bytes([(DEFAULT_PSK[-1] + psk[0] - 1) % 256])
    if len(psk) in (16, 32):
        return psk
    raise ValueError("Key must be one, 16 or 32 bytes")


def channel_hash(name: str, key: bytes) -> int:
    return reduce(xor, name.encode("utf-8") + key, 0)


def crypt(payload: bytes, key: bytes, *, packet_id: int, sender: int) -> bytes:
    counter = struct.pack("<QI4x", packet_id, sender)
    cipher = Cipher(algorithms.AES(key), modes.CTR(counter)).encryptor()
    return cipher.update(payload) + cipher.finalize()


def build(
    *,
    dest: int,
    sender: int,
    packet_id: int,
    hop_limit: int,
    hop_start: int,
    channel_hash: int,
    data: bytes,
    key: bytes | None,
    want_ack: bool = False,
    via_mqtt: bool = False,
    next_hop: int = 0,
    relay_node: int = 0,
) -> bytes:
    flags = (hop_limit & 7) | ((hop_start & 7) << 5) | (8 if want_ack else 0) | (16 if via_mqtt else 0)
    payload = crypt(data, key, packet_id=packet_id, sender=sender) if key else data
    return struct.pack("<IIIBBBB", dest, sender, packet_id, flags, channel_hash, next_hop, relay_node) + payload


def _fields(data: bytes) -> dict[int, tuple[int, int | bytes]]:
    return {field: (wire, value) for field, wire, value in walk(data)}


def _get(fields: dict, number: int, wire: int):
    item = fields.get(number)
    return item[1] if item is not None and item[0] == wire else None


def _signed(value: int) -> int:
    return (value & 0x7FFFFFFF) - (value & 0x80000000)


def _content(port: int, payload: bytes) -> dict:
    if port == 1:
        return {"text": payload.decode("utf-8", errors="replace")}
    if port not in (3, 4, 67):
        return {"payload_size": len(payload)}
    fields = _fields(payload)
    result = {}
    if port == 3:
        for number, name in ((1, "latitude"), (2, "longitude")):
            value = _get(fields, number, 5)
            if value is not None:
                result[name] = _signed(value) * 1e-7
        altitude = _get(fields, 3, 0)
        if altitude is not None:
            result["altitude"] = _signed(altitude & 0xFFFFFFFF)
        value = _get(fields, 4, 5)
        if value is not None:
            result["time"] = value
    elif port == 4:
        for number, name in ((1, "id"), (2, "long_name"), (3, "short_name"), (8, "public_key")):
            value = _get(fields, number, 2)
            if value is not None:
                result[name] = value.hex()[:8] if number == 8 else value.decode("utf-8", errors="replace")
        for number, name in ((5, "hw_model"), (7, "role")):
            value = _get(fields, number, 0)
            if value is not None:
                result[name] = value
    else:
        value = _get(fields, 1, 5)
        if value is not None:
            result["time"] = value
        metrics = _get(fields, 2, 2)
        if metrics is not None:
            values = _fields(metrics)
            decoded = {}
            for number, name, wire in (
                (1, "battery_level", 0),
                (2, "voltage", 5),
                (3, "channel_utilization", 5),
                (4, "air_util_tx", 5),
                (5, "uptime_seconds", 0),
            ):
                value = _get(values, number, wire)
                if value is not None:
                    if wire == 5:
                        value = struct.unpack("<f", value.to_bytes(4, "little"))[0]
                        if not math.isfinite(value):
                            value = None
                    decoded[name] = value
            result["device_metrics"] = decoded
    return result


def _data(payload: bytes):
    fields = _fields(payload)
    port = _get(fields, 1, 0)
    body = _get(fields, 2, 2)
    if port is None or port > 511 or body is None:
        return None
    return port, body


def parse(frame: bytes, *, keys: Sequence[Key] = PUBLIC_KEYS) -> dict:
    result = dict.fromkeys(
        (
            "dest",
            "dest_id",
            "sender",
            "sender_id",
            "packet_id",
            "hop_limit",
            "hop_start",
            "want_ack",
            "via_mqtt",
            "channel_hash",
            "next_hop",
            "relay_node",
            "port_num",
            "port",
            "content",
            "decrypted_with",
        )
    )
    result.update(ok=False, error=None, payload_len=max(0, len(frame) - HEADER_LEN), encrypted=True, summary="")
    if len(frame) < HEADER_LEN:
        result.update(error="Packet is too short", summary="Packet is too short")
        return result
    dest, sender, packet_id, flags, chash, next_hop, relay = struct.unpack("<IIIBBBB", frame[:HEADER_LEN])
    sender_name = f"!{sender:08x}"
    dest_name = "^all" if dest == 0xFFFFFFFF else f"!{dest:08x}"
    result.update(
        ok=True,
        dest=dest_name,
        dest_id=dest,
        sender=sender_name,
        sender_id=sender,
        packet_id=packet_id,
        hop_limit=flags & 7,
        hop_start=(flags >> 5) & 7,
        want_ack=bool(flags & 8),
        via_mqtt=bool(flags & 16),
        channel_hash=chash,
        next_hop=next_hop,
        relay_node=relay,
    )
    payload = frame[HEADER_LEN:]
    prefix = f"{sender_name} → {'all' if dest_name == '^all' else dest_name} · "
    result["summary"] = prefix + f"encrypted, {len(payload)} bytes, channel hash 0x{chash:02x}"
    candidates = sorted(keys, key=lambda key: key.channel is None or channel_hash(key.channel, key.secret) != chash)
    for key in [None, *candidates]:
        try:
            plain = payload if key is None else crypt(payload, key.secret, packet_id=packet_id, sender=sender)
            decoded = _data(plain)
            if decoded is None:
                continue
            port, body = decoded
            try:
                content = _content(port, body)
            except WireError:
                content = {"payload_size": len(body)}
            name = PORTS.get(port, f"PORT_{port}")
            result.update(
                encrypted=False, decrypted_with=key.label if key else None, port_num=port, port=name, content=content
            )
            result["summary"] = prefix + (
                f'TEXT · "{content["text"].splitlines()[0] if content["text"].splitlines() else ""}"'
                if port == 1
                else f"{name} · {len(body)} bytes"
            )
            break
        except (WireError, ValueError, TypeError, OverflowError):
            continue
    return result
