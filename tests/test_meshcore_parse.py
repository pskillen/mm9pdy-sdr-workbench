import json
import random

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from workbench.mesh import meshcore as mc


@pytest.mark.parametrize("route", range(4))
@pytest.mark.parametrize("hash_size", [1, 2, 3])
@pytest.mark.parametrize("hops", [0, 2])
def test_frame_routes_and_paths(route, hash_size, hops):
    path = [bytes([i + 1]) * hash_size for i in range(hops)]
    transport = (123, 456) if route in (0, 3) else None
    frame = mc.build(
        route=route, payload_type=3, payload=b"\x01\x02\x03\x04", path=path, hash_size=hash_size, transport=transport
    )
    parsed = mc.parse(frame)
    assert parsed["ok"]
    assert (parsed["route"], parsed["hash_size"], parsed["hops"]) == (route, hash_size, hops)
    assert parsed["transport"] == (list(transport) if transport else None)
    assert parsed["path"] == [p.hex() for p in path]
    assert parsed["content"]["checksum"] == 0x04030201


def test_reserved_and_truncated():
    assert "Reserved" in mc.parse(b"\x01\xc0")["error"]
    for frame in (b"", b"\x00", b"\x01", b"\x01\x02\x01"):
        assert not mc.parse(frame)["ok"]
    with pytest.raises(ValueError):
        mc.build(route=0, payload_type=3, payload=b"", transport=None)
    with pytest.raises(ValueError):
        mc.build(route=1, payload_type=3, payload=b"", transport=(1, 2))


@pytest.mark.parametrize("location", [False, True])
@pytest.mark.parametrize("name", [None, "MM9PDY rpt"])
def test_advert(location, name):
    private = Ed25519PrivateKey.generate()
    kwargs = {"lat": 55.123456, "lon": -3.123456} if location else {}
    payload = mc.advert_payload(private, timestamp=123, node_type=2, name=name, **kwargs)
    parsed = mc.parse(mc.build(route=1, payload_type=4, payload=payload))
    assert parsed["ok"] and parsed["content"]["signature_ok"]
    assert parsed["content"]["name"] == name
    assert parsed["content"]["lat"] == (55.123456 if location else None)
    assert parsed["content"]["lon"] == (-3.123456 if location else None)
    if name:
        changed = payload[:-1] + bytes([payload[-1] ^ 1])
        assert not mc.parse(mc.build(route=1, payload_type=4, payload=changed))["content"]["signature_ok"]


def test_group_text_and_keys():
    assert mc.channel_hash(mc.PUBLIC_CHANNEL_KEY) == 0x11
    payload = mc.group_text_payload(mc.PUBLIC_CHANNEL_KEY, timestamp=123, sender="Alice", text="Hello")
    frame = mc.build(route=1, payload_type=5, payload=payload)
    result = mc.parse(frame)
    assert result["ok"] and not result["encrypted"]
    assert result["decrypted_with"] == "public key"
    assert {k: result["content"][k] for k in ("timestamp", "sender", "text")} == {
        "timestamp": 123,
        "sender": "Alice",
        "text": "Hello",
    }
    assert "unverified sender" in result["summary"]
    wrong = mc.parse(frame, keys=[mc.Key("wrong", b"x" * 16)])
    assert wrong["encrypted"] and wrong["decrypted_with"] is None
    # A hash collision must still pass the MAC.
    collision = next(
        i.to_bytes(16, "little") for i in range(10000) if mc.channel_hash(i.to_bytes(16, "little")) == 0x11
    )
    assert mc.parse(frame, keys=[mc.Key("collision", collision)])["encrypted"]


def test_cipher_round_trip_and_rejection():
    for plain in (b"", b"abc", bytes(range(32))):
        sealed = mc.encrypt_then_mac(mc.PUBLIC_CHANNEL_KEY, plain)
        assert mc.mac_then_decrypt(mc.PUBLIC_CHANNEL_KEY, sealed) == plain + bytes(-len(plain) % 16)
        assert mc.mac_then_decrypt(mc.PUBLIC_CHANNEL_KEY, bytes([sealed[0] ^ 1]) + sealed[1:]) is None


def test_outer_types_and_control():
    for kind in (0, 1, 2, 8):
        content = mc.parse(mc.build(route=1, payload_type=kind, payload=b"\x12\x34\x00\x00" + bytes(16)))["content"]
        assert (content["dest_hash"], content["src_hash"], content["ciphertext_len"]) == (0x12, 0x34, 16)
        # Ciphertext that is not whole AES blocks is not MeshCore: random 0x12 traffic must not be claimed.
        assert not mc.parse(mc.build(route=1, payload_type=kind, payload=b"\x12\x34\x00\x00abc"))["ok"]
    anon = mc.parse(mc.build(route=1, payload_type=7, payload=b"\x12" + bytes(34) + bytes(16)))
    assert anon["content"]["dest_hash"] == 0x12
    assert not mc.parse(mc.build(route=1, payload_type=7, payload=b"\x12" + bytes(34)))["ok"]
    for kind in (12, 13, 14):
        assert not mc.parse(mc.build(route=1, payload_type=kind, payload=b"ab"))["ok"]
    control = mc.parse(mc.build(route=1, payload_type=11, payload=b"\x81\xab"))
    assert control["content"] == {"flags": 0x81, "sub_type": 8, "data": "ab"}
    for kind in (9, 10):
        assert mc.parse(mc.build(route=1, payload_type=kind, payload=b"ab"))["content"] == {"size": 2, "hex": "6162"}


def test_random_frames_never_raise():
    rng = random.Random(203)
    for _ in range(1000):
        frame = rng.randbytes(rng.randrange(260))
        json.dumps(mc.parse(frame))
