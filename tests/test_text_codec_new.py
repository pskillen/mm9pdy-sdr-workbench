"""Packet vectors measured on air and independent synthetic round trips."""

from workbench.dsp.text_codec import decode_5rm, decode_k5, seal_5rm, seal_k5


def test_k5_captured_hello():
    packet = bytes.fromhex(
        "c3fd6085146e3f8779648113175b066a73da157d28dc7f0ef2c902262eb60cd4"
        "e7b42afa51b8fe1de592044c5d6c19a9cf6855f4a371fc3bcb240898bad833539"
        "ed0abe946e3f877c90e"
    )
    decoded = decode_k5(packet)
    assert decoded["ok"] is True
    assert decoded["text"] == "HELLO"
    assert decoded["crc"] == 0x5A0C
    assert seal_k5("HELLO") == packet
    for bit in range(592):
        damaged = bytearray(packet)
        damaged[bit // 8] ^= 1 << (bit % 8)
        assert decode_k5(damaged, search_seeds=False)["ok"] is False


def test_5rm_round_trip_and_checksum():
    packet = seal_5rm("BAR", 0xE9, 0xD1)
    decoded = decode_5rm(packet)
    assert decoded["ok"] is True
    assert decoded["text"] == "BAR"
    damaged = bytearray(packet)
    damaged[8] ^= 1
    assert decode_5rm(damaged)["check"] == "checksum (byte 29)"
