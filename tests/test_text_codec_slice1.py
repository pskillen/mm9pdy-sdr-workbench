"""Additional independent vectors and clear-header checks for TEXT codecs."""

import inspect

import pytest

from workbench.dsp import text_codec


@pytest.mark.parametrize(
    ("message", "crc", "wire"),
    [
        (
            "A",
            0x0786,
            "ca371fc3bcb240898bad833539ed0abe946e3f8779648113175b066a73da157d28dc7f0ef2c902262eb60cd4e7b42afa51b8fe1de592044c5d6c19a9cf6855f4a371fc3bcb240898bd2e",
        ),
        (
            "B",
            0x6006,
            "c902262eb60cd4e7b42afa51b8fe1de592044c5d6c19a9cf6855f4a371fc3bcb240898bad833539ed0abe946e3f8779648113175b066a73da157d28dc7f0ef2c902262eb60cd4e7b240e",
        ),
    ],
)
def test_k5_measured_vectors(message, crc, wire):
    packet = bytes.fromhex(wire)
    decoded = text_codec.decode_k5(packet)
    assert decoded["ok"] is True
    assert decoded["text"] == message
    assert decoded["crc"] == crc
    assert text_codec.seal_k5(message) == packet


def test_other_k5_seed_is_found():
    decoded = text_codec.decode_k5(text_codec.seal_k5("HELLO", seed=0x32))
    assert decoded["ok"] is True
    assert decoded["seed"] == 0x32


def test_encrypted_header_withholds_body():
    packet = text_codec.seal_aes_header(0xC2, 91, 1, 3, relay=True)
    result = text_codec.decode_5rm(packet)
    assert result == {
        "format": "aes",
        "sender": 0xC2,
        "number": 91,
        "part": 1,
        "parts": 3,
        "relay": True,
        "ok": None,
        "check": "encrypted",
    }
    assert not any(name.lower().startswith(("aes", "cmac")) for name in vars(text_codec))
    assert not any(
        word in inspect.signature(obj).parameters
        for obj in vars(text_codec).values()
        if inspect.isfunction(obj)
        for word in ("key", "secret", "passphrase")
    )


@pytest.mark.parametrize(
    ("index", "check"),
    [
        (0, "whitening (byte 0)"),
        (3, "header (byte 3)"),
        (29, "checksum (byte 29)"),
        (30, "trailer (byte 30)"),
        (31, "trailer (byte 31)"),
    ],
)
def test_5rm_corruption(index, check):
    plain = bytearray(text_codec.whiten(text_codec.seal_5rm("BAR", 0xE9, 0xD1)))
    plain[index] ^= 0x80 if index == 3 else 1
    assert text_codec.decode_5rm(text_codec.whiten(plain))["check"] == check


def test_self_check_failure():
    assert text_codec.decode_5rm(bytes([0x55]) * 32)["ok"] is False
