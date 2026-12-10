"""Reading the link setup frame's TYPE field (spec 2.2.0, 3.1.2)."""

import pytest

from workbench.dsp import m17


def _read(type_hex: str) -> dict:
    data = bytes(12) + bytes.fromhex(type_hex) + bytes(14)
    return m17.lsf(data + m17.crc(data).to_bytes(2, "big"))


@pytest.mark.parametrize(
    ("type_hex", "data_type", "can", "encryption"),
    [
        ("0005", "voice", 0, None),  # what the radios send: stream, voice (3200)
        ("0045", "voice", 0, None),  # META subtype
        ("0085", "voice", 1, None),  # the faulty DM-32UV: CAN 1
        ("0007", "voice/data", 0, None),  # voice and data (1600)
        ("0003", "data", 0, None),
        ("0015", "voice", 0, "Encrypted (AES 128)"),
        ("000d", "voice", 0, "Scrambled (8-bit)"),
        ("002d", "voice", 0, "Scrambled (16-bit)"),
        ("0035", "voice", 0, "Encrypted (AES 192)"),
        ("0055", "voice", 0, "Encrypted (AES 256)"),
        ("0805", "voice", 0, None),  # Signed Stream is TYPE bit 11
    ],
)
def test_the_type_field(type_hex, data_type, can, encryption):
    got = _read(type_hex)
    assert got["mode"] == "stream" and got["signed"] is (type_hex == "0805")
    assert (got["data_type"], got["can"], got["encryption"]) == (data_type, can, encryption)


def test_the_stream_bit_clear_is_a_packet():
    assert _read("0004")["mode"] == "packet"


@pytest.mark.parametrize("top", ["1", "2", "5", "8", "f"])
def test_the_top_four_type_bits_are_reserved_and_ignored(top):
    """Spec 2.2.0 3.1.2: bits 15..12 are reserved and a receiver ignores them; there is only the one layout."""
    plain, reserved = _read("0005"), _read(top + "005")
    for key in ("mode", "data_type", "can", "encryption", "signed"):
        assert reserved[key] == plain[key]
    assert reserved["type_hex"] == top + "005"
    assert "layout" not in reserved


@pytest.mark.parametrize("type_hex", ["0045", "0065", "0004", "0044"])
def test_the_meta_type_bits_are_not_an_encryption_subtype_when_encryption_is_none(type_hex):
    assert _read(type_hex)["encryption"] is None


def test_the_old_keys_are_unchanged():
    got = _read("0085")
    assert got["type_hex"] == "0085" and got["crc_ok"] is True and got["meta_hex"] == "00" * 14
