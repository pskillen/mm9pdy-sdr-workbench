"""Synthetic frequency-domain TEXT search regressions."""

import numpy as np
import pytest

from workbench.analysis.keyup_audio import KeyAudio
from workbench.dsp import text
from workbench.dsp.text_codec import seal_5rm, seal_aes_header, seal_k5


def signal(
    packets, *, rate=450, clock=1.0, deviation=2100, offset=300, invert=False, lsb=False, swap=False, tail=(), lead=0.1
):
    bits = []
    order = "lsb" if lsb else "msb"
    for kind, packet in packets:
        wire = (
            bytes(v for i in range(0, len(packet), 2) for v in packet[i : i + 2][::-1])
            if swap and kind == "5rm"
            else packet
        )
        bits.extend([0, 1] * 64)
        bits.extend(text._bits(text.SYNC_WORDS[kind], order))
        bits.extend(text._bits(wire, order))
        bits.extend(tail)
        bits.extend([0] * 20)
    samples_per_bit = text.RATE / (rate * clock)
    n = int(len(bits) * samples_per_bit)
    indices = np.minimum((np.arange(n) / samples_per_bit).astype(int), len(bits) - 1)
    levels = (np.asarray(bits)[indices] * 2 - 1) * deviation * (-1 if invert else 1) + offset
    return np.concatenate((np.full(round(lead * text.RATE), offset), levels, np.full(4000, offset)))


@pytest.mark.parametrize(
    ("clock", "offset", "invert", "lsb", "swap"),
    [
        (1.0, 300, False, False, False),
        (0.97, -550, True, True, True),
        (1.03, 550, False, True, False),
        (1.0, -300, True, False, True),
    ],
)
def test_5rm_grid(clock, offset, invert, lsb, swap):
    raw = seal_5rm("BAR", 0xE9, 0xD1)
    packets = text.scan(signal([("5rm", raw)], clock=clock, offset=offset, invert=invert, lsb=lsb, swap=swap))
    assert len(packets) == 1
    packet = packets[0]
    assert packet["result"]["text"] == "BAR"
    assert packet["result"]["ok"] is True
    assert packet["word_order"] == ("swapped" if swap else "normal")
    assert packet["bit_order"] == ("lsb" if lsb else "msb")
    assert packet["centre_hz"] == pytest.approx(offset, abs=50)


def test_both_syncs_and_k5():
    raw = seal_k5("HELLO")
    packets = text.scan(signal([("k5", raw)], rate=1200))
    assert len(packets) == 1
    assert packets[0]["kind"] == "k5"
    assert packets[0]["result"]["text"] == "HELLO"
    assert packets[0]["result"]["ok"] is True


def test_aes_header_is_not_exposed_as_raw():
    packets = text.scan(signal([("5rm", seal_aes_header(0xC2, 91))]))
    assert packets[0]["result"]["format"] == "aes"
    assert "raw_hex" not in packets[0]


def test_cut_is_reported():
    samples = signal([("5rm", seal_5rm("BAR", 1, 2))])
    packets = text.scan(samples[: int(0.1 * text.RATE + (128 + 32 + 80) * text.RATE / 450)])
    assert packets[0]["truncated"]
    assert "The key-up ends inside this packet" in packets[0]["notes"]


def test_one_minute_noise_has_no_packets():
    rng = np.random.default_rng(19)
    # The scanner has a 20 second cap; cover one minute in three independent spans.
    for _ in range(3):
        assert text.scan(rng.normal(0, 2000, 20 * text.RATE)) == []


def test_key_audio_scan_is_cached(monkeypatch):
    calls = []
    monkeypatch.setattr(text, "scan", lambda freq, rates: calls.append((len(freq), rates)) or [])
    key = KeyAudio(np.ones(1000, dtype=np.complex64), 0, 0, 1000, text_rates=(450, 1200, 2400))
    assert key.text_scan is key.text_scan
    assert calls == [(999, (450, 1200, 2400))]


def test_weak_when_sync_has_error():
    samples = signal([("5rm", seal_5rm("BAR", 1, 2))])
    lo = round((0.1 + (128 + 10) / 450) * text.RATE)
    hi = round((0.1 + (128 + 11) / 450) * text.RATE)
    samples[lo:hi] = 600 - samples[lo:hi]
    packet = text.scan(samples)[0]
    assert packet["result"]["ok"] is True
    assert packet["sync_errors"] == 1
    assert packet["weak"] is True


def test_lsb_trailing_byte():
    tail = text._bits(bytes([0xA7]), "lsb")
    samples = signal([("5rm", seal_5rm("BAR", 1, 2))], lsb=True, tail=tail)
    end = round((0.1 + (128 + 32 + 256 + 8) / 450) * text.RATE)
    samples[end:] = 300
    packet = text.scan(samples)[0]
    assert packet["after"]["byte"] == 0xA7


def test_bad_swapped_anchor_retains_order():
    raw = bytearray(seal_5rm("BAR", 1, 2))
    raw[0] ^= 1
    packet = text.scan(signal([("5rm", raw)], swap=True))[0]
    assert packet["word_order"] == "swapped"
    assert packet["result"]["ok"] is False
    assert packet["result"]["check"] == "whitening (byte 0)"


@pytest.mark.parametrize("rate", [150, 300, 450, 1200, 2400, 4800])
def test_configured_rates(rate):
    packets = text.scan(signal([("5rm", seal_aes_header(1, 2))], rate=rate), rates=(rate,))
    assert len(packets) == 1
    assert packets[0]["result"]["format"] == "aes"


@pytest.mark.parametrize("deviation", [800, 1200, 2500])
def test_deviation_grid(deviation):
    packets = text.scan(signal([("5rm", seal_5rm("BAR", 1, 2))], deviation=deviation))
    assert packets[0]["result"]["ok"] is True
    assert packets[0]["deviation_hz"] == pytest.approx(deviation, rel=0.1)


def test_two_packets_in_one_scan():
    samples = signal([("5rm", seal_5rm("ONE", 1, 2)), ("5rm", seal_5rm("TWO", 1, 3))])
    packets = text.scan(samples)
    assert [packet["result"]["text"] for packet in packets] == ["ONE", "TWO"]


def test_local_centre_with_wander():
    samples = signal([("5rm", seal_5rm("BAR", 1, 2))])
    samples = samples + 1000 * np.sin(2 * np.pi * np.arange(len(samples)) / text.RATE)
    packet = text.scan(samples)[0]
    assert packet["result"]["ok"] is True
    assert packet["preamble_bits"] >= 120
