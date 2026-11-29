"""Reading the link setup frame's TYPE field in both layouts."""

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
def test_the_older_layout(type_hex, data_type, can, encryption):
    got = _read(type_hex)
    assert got["layout"] == "legacy" and got["mode"] == "stream" and got["signed"] is (type_hex == "0805")
    assert (got["data_type"], got["can"], got["encryption"]) == (data_type, can, encryption)


def test_the_older_layout_with_the_stream_bit_clear_is_a_packet():
    assert _read("0004")["mode"] == "packet"


@pytest.mark.parametrize(
    ("type_hex", "mode", "data_type", "encryption", "signed", "can"),
    [
        ("2000", "stream", "voice", None, False, 0),  # Payload 2 = voice (3200)
        ("3000", "stream", "voice/data", None, False, 0),  # 3 = voice and data (1600)
        ("1000", "stream", "data", None, False, 0),
        ("2800", "stream", "voice", "Encrypted (AES 128)", False, 0),
        ("2200", "stream", "voice", "Scrambled (8-bit)", False, 0),
        ("2100", "stream", "voice", None, True, 0),  # signed
        ("200a", "stream", "voice", None, False, 10),  # CAN in the low nibble
        ("f000", "packet", "packet", None, False, 0),
        ("5000", "stream", "reserved", None, False, 0),
    ],
)
def test_the_draft_3_layout(type_hex, mode, data_type, encryption, signed, can):
    got = _read(type_hex)
    assert got["layout"] == "v3"
    assert (got["mode"], got["data_type"], got["encryption"], got["signed"], got["can"]) == (
        mode,
        data_type,
        encryption,
        signed,
        can,
    )


def test_the_old_keys_are_unchanged():
    got = _read("0085")
    assert got["type_hex"] == "0085" and got["crc_ok"] is True and got["meta_hex"] == "00" * 14
