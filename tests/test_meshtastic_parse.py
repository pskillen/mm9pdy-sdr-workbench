import base64
import json
import random
import struct

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from workbench.mesh.meshtastic import (
    DEFAULT_PSK,
    Key,
    build,
    channel_hash,
    crypt,
    expand_psk,
    parse,
)
from workbench.mesh.pbwire import WireError, message, walk


def test_wire():
    fields = ((1, 0, 300), (2, 1, 123456789), (3, 2, b"abc"), (4, 5, 123))
    assert list(walk(message(*fields))) == list(fields)
    for bad in (b"\x08\x80", b"\x0a\x05abc", b"\x0b", b"\x00"):
        with pytest.raises(WireError):
            list(walk(bad))


VECTORS = [
    (
        "DYnPgxoV/////yIfCEMSGw3Eb/BqEhQIOxVI4XJAHby7HUElXLUHPiirAjU5oThDPcRv8GpIBlgK",
        1794142148,
        59,
        3.795,
        9.858334,
        0.13252777,
        299,
    ),
    (
        "DYnPgxoV/////yIfCEMSGw0AcPBqEhQIUBUpXH9AHX6xgEAlXLUHPijnAjU64YPNPQBw8GpIBlgK",
        1794142208,
        80,
        3.99,
        4.0216665,
        0.13252777,
        359,
    ),
    (
        "DYnPgxoV/////yIfCEMSGw08cPBqEhQIYBVOYoRAHQAAAAAlXLUHPiijAzU7WbwnPTxw8GpIBlgK",
        1794142268,
        96,
        4.137,
        0.0,
        0.13252777,
        419,
    ),
    (
        "DYnPgxoV/////yIfCEMSGw14cPBqEhQITxVSuH5AHY/CxT8lXLUHPijfAzU8dTJZPXhw8GpIBlgK",
        1794142328,
        79,
        3.98,
        1.545,
        0.13252777,
        479,
    ),
    (
        "DYnPgxoV/////yIfCEMSGw20cPBqEhQIUxV/aoBAHaRwoUAlrWgkPiibBDU9mXyXPbRw8GpIBlgK",
        1794142388,
        83,
        4.013,
        5.045,
        0.16055556,
        539,
    ),
]
ROUTING = [
    "DUFv7PoVQW/s+iIVCAUSDBgAIgiEyaMHcApD3DXtZ41kNe6jowpFAAC4QFh4YLD//////////wGYAfAB",
    "DUFv7PoVQW/s+iIVCAUSDBgAIgj/rCat3Bp7jjXxh0heNfLHxgNFAADYQFh4YK///////////wGYAbQB",
    "DTlnp+AVOWen4CIVCAUSDBgAIgik2Uih2WctCzUpjAmQNTWtdCs9U4HwakgEWHiIAQE=",
]


def packet_data(raw):
    return next(value for field, wire, value in walk(base64.b64decode(raw)) if (field, wire) == (4, 2))


def frame(data, key=DEFAULT_PSK, dest=0xFFFFFFFF):
    return build(
        dest=dest,
        sender=0x1A83CF89,
        packet_id=12345,
        hop_limit=3,
        hop_start=5,
        channel_hash=8,
        data=data,
        key=key,
        want_ack=True,
        via_mqtt=True,
        next_hop=4,
        relay_node=5,
    )


@pytest.mark.parametrize("raw,timestamp,battery,voltage,channel,air,uptime", VECTORS)
def test_owner_telemetry(raw, timestamp, battery, voltage, channel, air, uptime):
    result = parse(frame(packet_data(raw)))
    assert result["port"] == "TELEMETRY_APP"
    assert result["content"]["time"] == timestamp
    metrics = result["content"]["device_metrics"]
    assert metrics["battery_level"] == battery
    assert metrics["voltage"] == pytest.approx(voltage)
    assert metrics["channel_utilization"] == pytest.approx(channel)
    assert metrics["air_util_tx"] == pytest.approx(air)
    assert metrics["uptime_seconds"] == uptime


@pytest.mark.parametrize("raw", ROUTING)
def test_owner_routing(raw):
    assert parse(frame(packet_data(raw)))["port"] == "ROUTING_APP"


def test_keys_and_counter():
    assert channel_hash("LongFast", DEFAULT_PSK) == 8
    assert expand_psk(b"") == expand_psk(b"\x00") == b""
    assert expand_psk(b"\x01") == DEFAULT_PSK
    assert expand_psk(b"\x02") == DEFAULT_PSK[:-1] + b"\x02"
    assert expand_psk(bytes(range(16))) == bytes(range(16))
    assert expand_psk(bytes(range(32))) == bytes(range(32))
    payload = bytes(range(50))
    counter = (12345).to_bytes(8, "little") + (0x1A83CF89).to_bytes(4, "little") + bytes(4)
    enc = Cipher(algorithms.AES(DEFAULT_PSK), modes.CTR(counter)).encryptor()
    encrypted = crypt(payload, DEFAULT_PSK, packet_id=12345, sender=0x1A83CF89)
    assert encrypted == enc.update(payload) + enc.finalize()
    assert crypt(encrypted, DEFAULT_PSK, packet_id=12345, sender=0x1A83CF89) == payload


def float_bits(value):
    return int.from_bytes(struct.pack("<f", value), "little")


@pytest.mark.parametrize(
    "port,body,expected",
    [
        (1, b"hello\xff", {"text": "hello\ufffd"}),
        (
            3,
            message((1, 5, (-12345678) & 0xFFFFFFFF), (2, 5, 23456789), (3, 0, 42), (4, 5, 123)),
            {"latitude": pytest.approx(-1.2345678), "longitude": pytest.approx(2.3456789), "altitude": 42, "time": 123},
        ),
        (
            4,
            message(
                (1, 2, b"!12345678"),
                (2, 2, b"Long"),
                (3, 2, b"S"),
                (5, 0, 4),
                (7, 0, 2),
                (8, 2, bytes.fromhex("1234567890")),
            ),
            {
                "id": "!12345678",
                "long_name": "Long",
                "short_name": "S",
                "hw_model": 4,
                "role": 2,
                "public_key": "12345678",
            },
        ),
        (
            67,
            message(
                (1, 5, 123),
                (
                    2,
                    2,
                    message(
                        (1, 0, 70), (2, 5, float_bits(3.5)), (3, 5, float_bits(2)), (4, 5, float_bits(1)), (5, 0, 99)
                    ),
                ),
            ),
            {
                "time": 123,
                "device_metrics": {
                    "battery_level": 70,
                    "voltage": 3.5,
                    "channel_utilization": 2,
                    "air_util_tx": 1,
                    "uptime_seconds": 99,
                },
            },
        ),
    ],
)
def test_roundtrip(port, body, expected):
    data = message((1, 0, port), (2, 2, body))
    result = parse(frame(data))
    assert result["content"] == expected
    assert result["port_num"] == port
    assert result["decrypted_with"] == "public key"
    assert (result["dest"], result["sender"], result["hop_limit"], result["hop_start"]) == ("^all", "!1a83cf89", 3, 5)
    assert result["want_ack"] and result["via_mqtt"]
    assert (result["next_hop"], result["relay_node"]) == (4, 5)
    assert parse(frame(data, key=None))["content"] == expected


def test_unreadable_and_random():
    data = message((1, 0, 1), (2, 2, b"hello"))
    for result in (
        parse(frame(data), keys=[Key("wrong", bytes(16))]),
        parse(frame(bytes(range(60)), key=None, dest=123), keys=[]),
    ):
        assert result["encrypted"] and result["summary"]
    assert not parse(b"short")["ok"]
    rng = random.Random(456)
    for _ in range(500):
        result = parse(rng.randbytes(rng.randrange(256)))
        json.dumps(result, allow_nan=False)
