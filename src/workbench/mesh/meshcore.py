"""Parse MeshCore v1 packets and open group messages with known keys."""

import hashlib
import hmac
import struct
from collections.abc import Sequence
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

PUBLIC_CHANNEL_KEY = bytes.fromhex("8b3387e9c5cdea6ac9e5edbaa115cd72")


@dataclass(frozen=True)
class Key:
    label: str
    secret: bytes


PUBLIC_KEYS = (Key("public key", PUBLIC_CHANNEL_KEY),)
ROUTE_TYPES = {0: "transport flood", 1: "flood", 2: "direct", 3: "transport direct"}
PAYLOAD_TYPES = dict(
    enumerate(
        (
            "REQ",
            "RESPONSE",
            "TXT_MSG",
            "ACK",
            "ADVERT",
            "GRP_TXT",
            "GRP_DATA",
            "ANON_REQ",
            "PATH",
            "TRACE",
            "MULTIPART",
            "CONTROL",
            "RESERVED",
            "RESERVED",
            "RESERVED",
            "RAW_CUSTOM",
        )
    )
)
_NODE_TYPES = {1: "chat", 2: "repeater", 3: "room server", 4: "sensor"}


def channel_hash(key: bytes) -> int:
    return hashlib.sha256(key).digest()[0]


def encrypt_then_mac(key: bytes, plaintext: bytes) -> bytes:
    if len(key) != 16:
        raise ValueError("Channel key must be 16 bytes")
    padded = plaintext + b"\0" * (-len(plaintext) % 16)
    cipher = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    ciphertext = cipher.update(padded) + cipher.finalize()
    return hmac.digest(key + bytes(16), ciphertext, "sha256")[:2] + ciphertext


def mac_then_decrypt(key: bytes, data: bytes) -> bytes | None:
    if len(key) != 16 or len(data) < 2 or (len(data) - 2) % 16:
        return None
    mac, ciphertext = data[:2], data[2:]
    if not hmac.compare_digest(mac, hmac.digest(key + bytes(16), ciphertext, "sha256")[:2]):
        return None
    cipher = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
    return cipher.update(ciphertext) + cipher.finalize()


def advert_payload(
    private_key,
    *,
    timestamp: int,
    node_type: int,
    name: str | None = None,
    lat: float | None = None,
    lon: float | None = None,
) -> bytes:
    if not 0 <= node_type <= 15 or (lat is None) != (lon is None):
        raise ValueError("Invalid node type or incomplete location")
    flags = node_type | (0x10 if lat is not None else 0) | (0x80 if name is not None else 0)
    appdata = bytes([flags])
    if lat is not None and lon is not None:
        appdata += struct.pack("<ii", round(lat * 1_000_000), round(lon * 1_000_000))
    if name is not None:
        appdata += name.encode("utf-8")
    public = private_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    time = struct.pack("<I", timestamp)
    return public + time + private_key.sign(public + time + appdata) + appdata


def group_text_payload(key: bytes, *, timestamp: int, sender: str, text: str) -> bytes:
    plaintext = struct.pack("<IB", timestamp, 0) + f"{sender}: {text}".encode()
    return bytes([channel_hash(key)]) + encrypt_then_mac(key, plaintext)


def build(
    *,
    route: int,
    payload_type: int,
    payload: bytes,
    path: Sequence[bytes] = (),
    hash_size: int = 1,
    transport: tuple[int, int] | None = None,
    version: int = 0,
) -> bytes:
    if route not in ROUTE_TYPES or not 0 <= payload_type <= 15 or not 0 <= version <= 3:
        raise ValueError("Invalid header")
    if (
        hash_size not in (1, 2, 3)
        or len(path) > 63
        or len(path) * hash_size > 64
        or any(len(p) != hash_size for p in path)
    ):
        raise ValueError("Invalid path")
    if (route in (0, 3)) != (transport is not None):
        raise ValueError("Transport codes do not match route")
    if len(payload) > 184:
        raise ValueError("Payload is too long")
    header = bytes([route | payload_type << 2 | version << 6])
    codes = struct.pack("<HH", *transport) if transport is not None else b""
    return header + codes + bytes([len(path) | (hash_size - 1) << 6]) + b"".join(path) + payload


def _advert(payload: bytes) -> dict:
    if len(payload) < 101:
        raise ValueError("Advertisement is too short")
    public, time, signature, app = payload[:32], payload[32:36], payload[36:100], payload[100:]
    flags, offset = app[0], 1
    result = {
        "public_key_prefix": public[:8].hex(),
        "timestamp": int.from_bytes(time, "little"),
        "node_type": flags & 15,
        "node_type_name": _NODE_TYPES.get(flags & 15, "unknown"),
        "name": None,
        "lat": None,
        "lon": None,
        "signature_ok": False,
    }
    if flags & 0x10:
        if len(app) < offset + 8:
            raise ValueError("Advertisement location is incomplete")
        lat, lon = struct.unpack_from("<ii", app, offset)
        result.update(lat=lat / 1_000_000, lon=lon / 1_000_000)
        offset += 8
    for flag, field in ((0x20, "feature_1"), (0x40, "feature_2")):
        if flags & flag:
            if len(app) < offset + 2:
                raise ValueError("Advertisement feature is incomplete")
            result[field] = int.from_bytes(app[offset : offset + 2], "little")
            offset += 2
    if flags & 0x80:
        result["name"] = app[offset:].decode("utf-8", errors="replace")
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(signature, public + time + app)
        result["signature_ok"] = True
    except InvalidSignature:
        pass
    return result


def parse(frame: bytes, *, keys: Sequence[Key] = PUBLIC_KEYS) -> dict:
    result = {
        "ok": False,
        "error": None,
        "route": None,
        "route_type": None,
        "payload_type": None,
        "payload_name": None,
        "version": None,
        "transport": None,
        "hops": None,
        "hash_size": None,
        "path": [],
        "payload_len": None,
        "encrypted": False,
        "decrypted_with": None,
        "content": {},
        "summary": "",
    }
    try:
        if not frame:
            raise ValueError("Frame is empty")
        header = frame[0]
        route, kind, version = header & 3, (header >> 2) & 15, header >> 6
        result.update(
            route=route,
            route_type=ROUTE_TYPES[route],
            payload_type=kind,
            payload_name=PAYLOAD_TYPES[kind],
            version=version,
        )
        offset = 1
        if route in (0, 3):
            if len(frame) < offset + 4:
                raise ValueError("Transport codes are incomplete")
            result["transport"] = list(struct.unpack_from("<HH", frame, offset))
            offset += 4
        if len(frame) <= offset:
            raise ValueError("Path length is missing")
        path_len = frame[offset]
        offset += 1
        hops, hash_size = path_len & 63, (path_len >> 6) + 1
        result.update(hops=hops, hash_size=hash_size)
        if hash_size == 4:
            raise ValueError("Reserved path hash size")
        size = hops * hash_size
        if size > 64:
            raise ValueError("Path is too long")
        if len(frame) < offset + size:
            raise ValueError("Path is incomplete")
        result["path"] = [frame[i : i + hash_size].hex() for i in range(offset, offset + size, hash_size)]
        payload = frame[offset + size :]
        result["payload_len"] = len(payload)
        if len(payload) > 184:
            raise ValueError("Payload is too long")
        if version != 0:
            raise ValueError("Unsupported payload version")
        if kind in (12, 13, 14):
            raise ValueError("Reserved payload type")
        content = {}
        if kind == 4:
            content = _advert(payload)
        elif kind == 3:
            if len(payload) != 4:
                raise ValueError("Acknowledgement must have four bytes")
            content = {"checksum": int.from_bytes(payload, "little")}
        elif kind == 11:
            if not payload:
                raise ValueError("Control flags are missing")
            content = {"flags": payload[0], "sub_type": payload[0] >> 4, "data": payload[1:].hex()}
        elif kind in (0, 1, 2, 5, 6, 7, 8):
            result["encrypted"] = True
            minimum = 35 if kind == 7 else 3 if kind in (5, 6) else 4
            if len(payload) <= minimum or (len(payload) - minimum) % 16:
                raise ValueError("Encrypted payload is not whole AES blocks")
            if kind in (5, 6):
                content = {"channel_hash": payload[0], "ciphertext_len": len(payload) - 3}
                for key in keys:
                    if len(key.secret) != 16 or channel_hash(key.secret) != payload[0]:
                        continue
                    plain = mac_then_decrypt(key.secret, payload[1:])
                    if plain is None:
                        continue
                    result["decrypted_with"] = key.label
                    result["encrypted"] = False
                    if kind == 5:
                        if len(plain) < 5:
                            raise ValueError("Group text is incomplete")
                        message = plain[5:].rstrip(b"\0").decode("utf-8", errors="replace")
                        sender, sep, text = message.partition(": ")
                        content.update(
                            timestamp=int.from_bytes(plain[:4], "little"),
                            flags=plain[4],
                            sender=sender if sep else None,
                            text=text if sep else message,
                        )
                    else:
                        content["data"] = plain.hex()
                    break
            elif kind == 7:
                content = {
                    "dest_hash": payload[0],
                    "sender_public_key": payload[1:33].hex(),
                    "ciphertext_len": len(payload) - 35,
                }
            else:
                content = {"dest_hash": payload[0], "src_hash": payload[1], "ciphertext_len": len(payload) - 4}
        else:
            content = {"size": len(payload), "hex": payload.hex()}
        result["content"] = content
        summary = f"{PAYLOAD_TYPES[kind]} · {ROUTE_TYPES[route]} · {hops} {'hop' if hops == 1 else 'hops'}"
        if kind == 4:
            summary += f' · "{content["name"] or content["public_key_prefix"]}" ({content["node_type_name"]}) · signature {"ok" if content["signature_ok"] else "invalid"}'
        elif kind == 5 and result["decrypted_with"] is not None:
            summary += f" · {content['sender'] or 'unknown'} (unverified sender): {content['text']}"
        result.update(ok=True, summary=summary)
    except (ValueError, TypeError, IndexError, OverflowError, struct.error) as exc:
        result.update(error=str(exc) or "Invalid frame", summary="Invalid MeshCore frame")
    return result
