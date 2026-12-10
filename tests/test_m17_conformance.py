"""A small CC0 subset of the M17 conformance suite (spec 2.2.0) run against `workbench.dsp.m17`.

The vectors are in tests/fixtures/m17/conformance (see its README for the source and licence).
"""

import json
from pathlib import Path

import numpy as np
import pytest

from workbench.dsp import m17

VECTORS = Path(__file__).parent / "fixtures" / "m17" / "conformance"


def vector(name: str) -> dict:
    return json.loads((VECTORS / f"{name}.json").read_text())


def frame(vec: dict) -> bytes:
    return bytes.fromhex(vec["inputs"]["frame"]["hex"])[:48]


def hex_of(field: dict) -> bytes:
    return bytes.fromhex(field["hex"])


@pytest.mark.parametrize("name", ["lsf/decode/data-stream", "lsf/decode/voice-aes-128"])
def test_a_link_setup_frame_reads_as_the_vector_says(name):
    vec = vector(name)
    decoded = m17.decode_frame(frame(vec))
    expected = vec["expected"]
    raw = bytes.fromhex(decoded["raw_hex"])
    assert decoded["kind"] == "LSF"
    assert decoded["crc_ok"] is expected["crc_ok"]
    assert raw[:6] == hex_of(expected["dst"])
    assert raw[6:12] == hex_of(expected["src"])
    assert raw[12:14] == hex_of(expected["type"])


@pytest.mark.parametrize("name", ["stream/decode/fn-last-0005", "stream/decode/fn-7fff"])
def test_a_stream_frame_reads_as_the_vector_says(name):
    vec = vector(name)
    decoded = m17.decode_frame(frame(vec))
    expected = vec["expected"]
    fn = int.from_bytes(hex_of(expected["fn"]), "big")
    assert decoded["kind"] == "stream"
    assert decoded["number"] == fn & 0x7FFF
    assert decoded["last"] is bool(fn & 0x8000)
    assert bytes.fromhex(decoded["payload_hex"]) == hex_of(expected["payload"])
    assert decoded["lich"]["number"] == expected["lich_cnt"]


@pytest.mark.parametrize("name", ["packet/frame-decode/sms-typical-f00", "packet/frame-decode/raw-24-f01"])
def test_a_packet_frame_reads_as_the_vector_says(name):
    vec = vector(name)
    decoded = m17.decode_frame(frame(vec))
    expected = vec["expected"]
    assert decoded["kind"] == "packet"
    assert decoded["packet_last"] is expected["eof"]
    assert decoded["counter"] == expected["counter"]
    chunk = hex_of(expected["chunk"])
    assert bytes.fromhex(decoded["payload_hex"])[: len(chunk)] == chunk


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("hash-abc", "#ABC"),
        ("hash-min", "#A"),
        ("hash-max", "#........"),
        ("reserved-zero", None),
        ("reserved-40-9", None),
        ("extended-min", None),
    ],
)
def test_addresses_decode_as_spec_2_2_0_says(name, text):
    vec = vector(f"callsign/decode/{name}")
    assert m17.callsign(hex_of(vec["inputs"]["address"])) == text
    assert vec["expected"].get("callsign") == text


def test_a_hash_address_range_ends_where_the_spec_says():
    assert m17.callsign(bytes.fromhex("ee6b28000000")) is None
    assert m17.callsign(bytes.fromhex("f46109000000")) is None
    assert m17.callsign(bytes.fromhex("ee6b28000001")) == "#A"


def baseband(name: str):
    vec = vector(f"baseband/decode/{name}")
    audio = np.fromfile(VECTORS / vec["inputs"]["samples_file"], dtype="<f4").astype(float)
    return vec, audio, vec["inputs"]["sample_rate"]


def test_a_clean_voice_baseband_keeps_the_end_of_stream_flag_before_the_eot():
    vec, audio, rate = baseband("voice-48k-span8-p000")
    streams = m17.inspect_streams(audio, rate)
    assert len(streams) == 1
    frames = streams[0]["frames"]
    assert frames[-1]["kind"] == "EOT"
    stream = [f for f in frames if f["kind"] == "stream"]
    assert [f["number"] | (0x8000 if f["last"] else 0) for f in stream] == vec["expected"]["fns"]
    assert stream[-1]["number"] == 0x000B
    assert stream[-1]["last"] is True
    assert not any("last_dropped" in f for f in stream)
    assert [bytes.fromhex(f["payload_hex"]) for f in stream] == [hex_of(p) for p in vec["expected"]["payloads"]]


def stream_frame(number, *, last=False):
    return {"kind": "stream", "number": number, "last": last, "payload_hex": "00" * 16}


def test_a_last_flag_followed_by_more_stream_frames_is_still_dropped():
    frames = [stream_frame(0), stream_frame(1, last=True), stream_frame(2), {"kind": "EOT"}]
    m17.finish_frames({"frames": frames})
    assert frames[1]["last"] is False
    assert frames[1]["last_dropped"]


def test_a_last_flag_is_kept_with_or_without_the_eot():
    for tail in ([], [{"kind": "EOT"}], [{"kind": "EOT"}, {"kind": "EOT"}]):
        frames = [stream_frame(0), stream_frame(1, last=True), *tail]
        m17.finish_frames({"frames": frames})
        assert frames[1]["last"] is True


def synth_result(name: str) -> dict:
    """Render a symbol-level vector to 48 kHz baseband with the suite's own RRC taps and decode it."""
    vec = vector(name)
    taps = next(
        t
        for t in json.loads((VECTORS / "baseband" / "rrc-taps.json").read_text())["tables"]
        if t["sample_rate"] == 48000 and t["span_symbols"] == 8
    )["taps"]
    symbols = np.array(vec["inputs"]["symbols"], dtype=float)
    impulses = np.zeros((len(symbols) + 20) * 10)
    impulses[100 : 100 + len(symbols) * 10 : 10] = symbols * 800
    audio = np.convolve(impulses, np.array(taps), mode="same")
    streams = m17.inspect_streams(audio, 48000)
    assert len(streams) == 1
    return streams[0]


def test_an_encrypted_packet_transmission_is_not_reassembled():
    result = synth_result("robust/type/packet-encrypted")
    kinds = [f["kind"] for f in result["frames"]]
    assert kinds.count("LSF") == 1
    assert kinds.count("packet") >= 1
    assert "packets" not in result
    assert result["packets_reason"].startswith("Encrypted (AES")
    assert result["packets_reason"].endswith("the packet data cannot be read without the key.")


def test_a_clear_packet_transmission_still_gives_its_text():
    lsf = bytes.fromhex("00004b13d10600004b13d12e0002") + bytes(14)
    body = b"\x05Hello" + b"\x00"
    body += m17.crc(body).to_bytes(2, "big")
    chunk = body.ljust(25, b"\x00")
    setup = {"kind": "LSF", "crc_ok": True, "raw_hex": (lsf + m17.crc(lsf).to_bytes(2, "big")).hex(), **m17.lsf(lsf)}
    packet = {"kind": "packet", "packet_last": True, "counter": len(body), "payload_hex": chunk.hex()}
    result = m17.finish_frames({"frames": [setup, packet]})
    assert result["packets"][0]["text"] == "Hello"
    assert "packets_reason" not in result


def test_an_eot_then_another_stream_frame_still_drops_the_earlier_flag():
    frames = [stream_frame(0), stream_frame(1, last=True), {"kind": "EOT"}, stream_frame(2)]
    m17.finish_frames({"frames": frames})
    assert frames[1]["last"] is False
    assert frames[1]["last_dropped"]


def test_a_hash_address_in_the_source_field_is_shown_as_received():
    raw = bytes.fromhex("ee6b28001311ee6b28000001") + bytes(18)
    assert m17.lsf(raw)["source"] == "#A"


def packet_result(type_hex: str, *, crc_ok: bool = True) -> dict:
    lsf = bytes.fromhex("00004b13d10600004b13d12e" + type_hex) + bytes(14)
    body = b"\x05Hello\x00"
    body += m17.crc(body).to_bytes(2, "big")
    setup = {**m17.lsf(lsf), "kind": "LSF", "crc_ok": crc_ok, "raw_hex": (lsf + bytes(2)).hex()}
    packet = {"kind": "packet", "packet_last": True, "counter": len(body), "payload_hex": body.ljust(25, b"\0").hex()}
    return m17.finish_frames({"frames": [setup, packet]})


@pytest.mark.parametrize(
    ("type_hex", "reason"),
    [("0008", "Scrambled (8-bit)"), ("0010", "Encrypted (AES 128)"), ("0018", "Encrypted (unknown method)")],
)
def test_scrambled_and_reserved_method_packets_are_withheld_too(type_hex, reason):
    result = packet_result(type_hex)
    assert "packets" not in result
    assert result["packets_reason"].startswith(reason)


def test_an_encrypted_setup_with_a_bad_crc_is_not_trusted_to_withhold_the_packet():
    result = packet_result("0010", crc_ok=False)
    assert result["packets"][0]["text"] == "Hello"
    assert "packets_reason" not in result


def test_reserved_type_bits_do_not_change_a_voice_stream():
    """TYPE 0xF005: bits 15..12 are reserved and ignored (spec 2.2.0 3.1.2)."""
    vec = vector("robust/type/reserved-bits-set")
    result = synth_result("robust/type/reserved-bits-set")
    setup = next(f for f in result["frames"] if f["kind"] == "LSF")
    assert setup["raw_hex"] == vec["expected"]["lsf"]["hex"]
    assert (setup["type_hex"], setup["mode"], setup["data_type"], setup["encryption"]) == (
        "f005",
        "stream",
        "voice",
        None,
    )
    stream = [f for f in result["frames"] if f["kind"] == "stream"]
    assert [f["number"] | (0x8000 if f["last"] else 0) for f in stream] == vec["expected"]["fns"]
    assert m17.voice_plan(result).reason is None


def test_reserved_packet_mode_bits_do_not_hide_a_clear_packet():
    """TYPE 0x5806: reserved bits 14 and 12 and reserved Packet Mode fields are ignored, and the data is delivered."""
    vec = vector("robust/type/packet-reserved-fields-set")
    result = synth_result("robust/type/packet-reserved-fields-set")
    setup = next(f for f in result["frames"] if f["kind"] == "LSF")
    assert (setup["type_hex"], setup["mode"], setup["encryption"]) == ("5806", "packet", None)
    assert "packets_reason" not in result
    (packet,) = result["packets"]
    assert packet["crc_ok"] is True
    assert bytes.fromhex(packet["payload_hex"]) == hex_of(vec["expected"]["packet_data"])
