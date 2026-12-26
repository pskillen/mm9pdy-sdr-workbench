"""dPMR framing (`workbench.dsp.dpmr`) against an independent encoder written from the spec (tests/reference_dpmr.py)
and against the spec's own worked figures."""

from __future__ import annotations

import numpy as np
import pytest

from tests import reference_dpmr as ref
from workbench.dsp import dpmr


def stream(parts, *, lead=40, tail=40, seed=9) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return np.concatenate([rng.integers(0, 4, lead), *(d for _, d in parts), rng.integers(0, 4, tail)])


def flip(dibits: np.ndarray, bit: int) -> None:
    dibits[bit // 2] ^= 2 >> (bit % 2)


def test_the_sync_words_and_the_channel_code_table_are_the_specs():
    assert (dpmr.FS1, dpmr.FS2, dpmr.FS3) == (int(ref.FS1, 16), int(ref.FS2, 16), int(ref.FS3, 16))
    codes = dpmr.CHANNEL_CODES
    assert len(set(codes)) == 64 and (codes[0], codes[1], codes[48], codes[63]) == (
        0x575F77,
        0x577577,
        0xF75757,
        0xFDFD77,
    )
    for code in codes:  # clause 7.1: every code bit is sent as a dibit, 0 -> 01 and 1 -> 11
        assert all(pair in (1, 3) for pair in ((code >> shift) & 3 for shift in range(0, 24, 2)))
    assert dpmr.colour(0x577577) == {"code": 0x577577, "hex": "577577", "number": 1, "group": "A"}
    assert dpmr.colour(0xF75757)["group"] == "B" and dpmr.colour(0x7777D7)["group"] is None
    assert dpmr.colour(0x123456)["number"] is None


def test_the_scrambler_crc_and_hamming_code_match_the_independent_ones():
    assert dpmr.scrambler(120).tolist() == ref.pn(120)
    rng = np.random.default_rng(1)
    for _ in range(20):
        info = rng.integers(0, 2, 41).tolist()
        assert dpmr.crc(info, 7) == int("".join(map(str, ref.remainder(info, 7, 0x89))), 2)
        info = rng.integers(0, 2, 72).tolist()
        assert dpmr.crc(info, 8) == int("".join(map(str, ref.remainder(info, 8, 0x107))), 2)
    octets = np.arange(256, dtype=np.uint8)
    ours = dpmr.hamming_encode(np.unpackbits(octets)).reshape(-1, 12)
    theirs = np.unpackbits(octets).reshape(-1, 8) @ ref.GENERATOR % 2
    assert (ours == theirs).all()


def test_one_wrong_bit_in_a_hamming_block_is_put_right_and_two_are_not_hidden():
    block = dpmr.hamming_encode(np.unpackbits(np.array([0xA7], np.uint8)))
    for at in range(12):
        bad = block.copy()
        bad[at] ^= 1
        bits, fixed, good = dpmr.hamming_decode(bad)
        assert (np.packbits(bits)[0], fixed, good) == (0xA7, 1, True)
    refused = 0
    for a in range(12):
        for b in range(a + 1, 12):
            bad = block.copy()
            bad[[a, b]] ^= 1
            bits, _, good = dpmr.hamming_decode(bad)
            refused += not good
            assert not good or np.packbits(bits)[0] != 0xA7  # never silently the right byte
    assert refused > 0


def test_the_coded_blocks_are_the_independent_encoders():
    assert dpmr.cch_bits(2, 0xABC, mode=1, sld=0x2A5A5).tolist() == ref.cch(2, 0xABC, mode=1, sld=0x2A5A5)
    assert dpmr.header_bits(0x1B91FD, 0x02C00A, kind=1, info=5).tolist() == ref.header(0x1B91FD, 0x02C00A, 1, info=5)
    assert dpmr.end_bits(kind=1, ack=1, wait=4, status=21).tolist() == ref.end(1, 1, 4, 21)


def test_the_interleave_is_the_matrix_of_table_7_2():
    # A vector 1..72 into the transmit interleaver comes out 1, 13, 25, 37, 49, 61, 2, ... (clause 7.5).
    assert (dpmr.CCH_ORDER[:7] + 1).tolist() == [1, 13, 25, 37, 49, 61, 2] and dpmr.CCH_ORDER[-1] == 71
    assert (dpmr.HI_ORDER[:11] + 1).tolist() == [1, 13, 25, 37, 49, 61, 73, 85, 97, 109, 2]


def test_ids_read_as_the_spec_says():
    # TS 102 490 Table A.2, the B2 examples.
    for digits, ident in (("1234567", 0x1B91FD), ("468956*", 0x68BF08), ("012345*", 0x02C00A), ("999****", 0xDF6767)):
        assert dpmr.dialled(digits) == ref.b2(digits) == ident
        assert dpmr.address(ident, "B") == {"raw": f"0x{ident:06X}", "kind": "dialled", "text": digits}
    # Clause 8.1.1: initial services, an 8-bit Common ID then 16 ones, on a Group A code.
    assert dpmr.address(0x01FFFF, "A") == {"raw": "0x01FFFF", "kind": "isf", "text": "Common ID 1"}
    assert dpmr.address(0xFFFFFF, "A")["text"] == "All call (Common ID 255)"
    assert dpmr.address(0x01FFFF, "B")["kind"] == "dialled"  # not a Group A code: the B2 rule applies
    assert dpmr.address(0xF8339C, "B") == {"raw": "0xF8339C", "kind": "all talkgroup", "text": "0******"}
    assert dpmr.address(0xF833A6, None)["text"] == "*******"
    assert dpmr.address(0xFFFFFE, "B") == {"raw": "0xFFFFFE", "kind": "unknown", "text": None}
    assert dpmr.address(0, "B")["kind"] == "unknown"


def test_a_call_from_the_independent_encoder_reads_back():
    parts, voice = ref.call(np.random.default_rng(4), 3, called=ref.b2("1234567"), own=ref.b2("0123460"), code="F75757")
    found = dpmr.inspect(stream(parts))
    assert len(found["frames"]) == found["slots"] == 12 and [f["kind"] for f in found["frames"][:2]] == ["fs2", "cc"]
    assert found["colour"] == {"code": 0xF75757, "hex": "F75757", "number": 48, "group": "B"}
    assert (found["called"], found["own"], found["ids_from"]) == (0x1B91FD, 0x02C00B, "header")
    assert (found["mode"], found["version"], found["format"]) == (0, 0, 1)
    assert [block["ok"] for block in found["header"]["hi"]] == [True, True] and found["header"]["hi"][0]["type"] == 0
    assert [block["ok"] for block in found["end"]["blocks"]] == [True, True]
    assert all(f["cch"]["ok"] and f["cch"]["fn"] == i % 4 for i, f in enumerate(found["frames"]))
    for frame, tch in zip(found["frames"], voice, strict=True):
        assert b"".join(frame["voice"]) == np.packbits(tch).tobytes()
    errors, bits, frames = found["ber"]
    # 12 frames (6 FS2, 6 colour codes, 12 CCH), the header (FS1, a colour code, two HI) and the end (FS3, two blocks).
    assert (errors, bits, frames) == (0, 6 * 24 + 6 * 24 + 12 * 72 + 48 + 24 + 240 + 24 + 72, 14)


def test_the_ids_come_from_the_control_channel_when_the_header_is_missed():
    parts, _ = ref.call(np.random.default_rng(4), 2, called=0x05FFFF, own=0x07FFFF)
    found = dpmr.inspect(stream(parts[1:]))  # late entry: no header
    assert found["header"] is None and found["ids_from"] == "cch"
    assert (found["called"], found["own"]) == (0x05FFFF, 0x07FFFF) and len(found["frames"]) == 8
    one = dpmr.inspect(stream(parts[1:3] + parts[5:7]))  # frames 1 and 2 of two superframes: no own ID halves
    assert one["called"] == 0x05FFFF and one["own"] is None


def test_a_failed_crc_is_never_read():
    parts, _ = ref.call(np.random.default_rng(4), 2, called=0x05FFFF, own=0x07FFFF)
    dibits = stream(parts[1:], lead=0)
    for frame in (0, 4):  # both frames that carry the called ID's top half: two wrong bits in one Hamming block
        flip(dibits, 2 * 192 * frame + 24)
        flip(dibits, 2 * 192 * frame + 30)
    found = dpmr.inspect(dibits)
    assert [f["cch"]["ok"] for f in found["frames"]] == [False, True, True, True, False, True, True, True]
    assert found["called"] is None and found["own"] == 0x07FFFF
    assert found["ber_parts"]["cch"] == (0, 6 * 72, 2)


def test_bit_errors_are_corrected_and_counted():
    parts, _ = ref.call(np.random.default_rng(4), 2)
    dibits = stream(parts, lead=0)
    start = 2 * len(parts[0][1])  # the first payload frame, in bits
    flip(dibits, start + 3)  # FS2
    flip(dibits, start + 24)  # the first CCH: one bit, corrected
    flip(dibits, start + 2 * 192 + 5)  # the second frame's colour code
    found = dpmr.inspect(dibits)
    assert all(f["cch"]["ok"] for f in found["frames"]) and found["called"] == 0x01FFFF
    assert found["ber"][0] == 3
    assert [found["ber_parts"][part][0] for part in ("sync", "colour", "cch", "header", "end")] == [1, 1, 1, 0, 0]


def test_one_sync_word_or_noise_is_not_a_grid():
    rng = np.random.default_rng(2)
    assert dpmr.inspect(rng.integers(0, 4, 20_000)) is None
    parts, _ = ref.call(np.random.default_rng(4), 1)
    assert dpmr.inspect(stream(parts[1:2])) is None  # one FS2 frame alone
    # FS1 one symbol late is within two bits of FS2: a header by itself must not set a payload grid from that.
    header_only = dpmr.inspect(stream(parts[:1] + parts[-1:]))
    assert header_only["frames"] == [] and header_only["called"] == 0x01FFFF and header_only["end"] is not None


@pytest.mark.parametrize(("mode", "version", "voiced"), [(0, 0, True), (1, 0, True), (2, 0, False), (0, 3, True)])
def test_data_calls_carry_no_voice_frames(mode, version, voiced):
    parts, _ = ref.call(np.random.default_rng(4), 1, mode=mode, version=version)
    found = dpmr.inspect(stream(parts))
    assert (found["mode"], found["version"]) == (mode, version)
    assert all((v is not None) == voiced for f in found["frames"] for v in f["voice"])


def test_appended_data_frames_are_not_voice():
    # Clause 9.1's example: mode 101, the SLD's DP bits 11 in the frames that carry data.
    rng = np.random.default_rng(4)
    voice, _ = ref.call(rng, 1, mode=5, sld=0b00000_00_0010_1_000000)
    data, _ = ref.call(rng, 1, mode=5, sld=0b00000_11_0010_1_010100)
    found = dpmr.inspect(stream([*voice[:3], *data[3:]]))
    assert [f["voice"][0] is not None for f in found["frames"]] == [True, True, False, False]


def test_build_call_agrees_with_the_independent_encoder():
    ours = dpmr.build_call(1, called=0x1B91FD, own=0x02C00B, code=48, rng=np.random.default_rng(4))
    theirs, _ = ref.call(np.random.default_rng(4), 1, called=0x1B91FD, own=0x02C00B, code="F75757")
    assert [label for label, _ in ours] == [label for label, _ in theirs] == ["H", "V", "V", "V", "V", "E"]
    for (_, a), (_, b) in zip(ours, theirs, strict=True):
        assert a[:48].tolist() == b[:48].tolist()  # sync or colour code and the control channel (or the header's start)
    assert ours[0][1].tolist() == theirs[0][1].tolist() and ours[-1][1].tolist() == theirs[-1][1].tolist()


# --- where a call starts and ends ----------------------------------------------------------------------------------

NEAR_FS3 = ("77DFD5", "7FFFFD", "7D5FF5", "7DDDF7", "7DF7F7")  # the channel codes within 3 bits of FS3


def lost(parts, indexes, seed=21):
    """`parts` with the listed ones sent as random symbols: frames the receiver lost."""
    rng = np.random.default_rng(seed)
    return [(k, rng.integers(0, 4, len(d)) if i in indexes else d) for i, (k, d) in enumerate(parts)]


@pytest.mark.parametrize("code", NEAR_FS3)
def test_a_control_channel_is_not_taken_for_the_end_frame(code):
    """These channel codes are within the sync tolerance of FS3, and a control channel can pass an end block's CRC-7.
    An end frame has no readable frame after it, so such a slot is not the end and the call is not cut short."""
    assert (int(code, 16) ^ dpmr.FS3).bit_count() <= dpmr.MAX_SYNC_ERRORS
    pairs = [(ref.b2("1234567"), ref.b2("1000022"))]  # cut to 3 frames on 7D5FF5 before the fix
    rng = np.random.default_rng(int(code, 16))
    pairs += [tuple(int(x) for x in rng.integers(0, 0xDF6767, 2)) for _ in range(60)]
    for called, own in pairs:
        parts, _ = ref.call(rng, 24, called=called, own=own, code=code)
        found = dpmr.inspect(stream(parts))
        assert (len(found["frames"]), found["slots"]) == (96, 96), (code, hex(called), hex(own))
        assert found["end"]["index"] == found["frames"][-1]["index"] + 1 and found["ber"][0] == 0
        assert all(block["ok"] for block in found["end"]["blocks"])


@pytest.mark.parametrize("code", ("577577", "7D5FF5"))
def test_a_real_end_frame_followed_by_noise_still_ends_the_call(code):
    parts, _ = ref.call(np.random.default_rng(4), 3, code=code)
    for seed in range(20):
        found = dpmr.inspect(stream(parts, tail=3000, seed=seed))
        assert (len(found["frames"]), found["slots"], found["end_known"]) == (12, 12, True)
        assert found["end"]["index"] == found["frames"][-1]["index"] + 1


def test_frames_lost_at_the_start_or_the_end_of_a_call_count_as_lost():
    """The header fixes where the first payload frame is and the end frame where the last one is, so frames lost at
    either edge are expected frames that were not found, like frames lost in the middle."""
    parts, _ = ref.call(np.random.default_rng(4), 10)  # H, 40 payload frames, E
    for gone, kept in ((range(1, 21), range(20, 40)), (range(21, 41), range(20)), (range(2, 40), (0, 39))):
        found = dpmr.inspect(stream(lost(parts, set(gone))))
        assert (found["start_known"], found["end_known"]) == (True, True)
        assert (len(found["frames"]), found["slots"]) == (len(kept), 40)
        first = found["span"][0]
        assert found["span"] == (first, first + 39) and [f["index"] - first for f in found["frames"]] == list(kept)
    middle = dpmr.inspect(stream(lost(parts, set(range(11, 31)))))
    assert (len(middle["frames"]), middle["slots"]) == (20, 40)


def test_an_edge_that_was_not_read_is_unknown_and_counted_from_the_frames_found():
    parts, _ = ref.call(np.random.default_rng(4), 10)
    no_header = dpmr.inspect(stream(lost(parts, {0, *range(1, 9)})))  # header and the first 8 frames lost
    assert (no_header["start_known"], no_header["end_known"]) == (False, True)
    assert (len(no_header["frames"]), no_header["slots"]) == (32, 32)
    no_end = dpmr.inspect(stream(lost(parts, {*range(33, 41), 41})))  # the last 8 frames and the end frame lost
    assert (no_end["start_known"], no_end["end_known"]) == (True, False)
    assert (len(no_end["frames"]), no_end["slots"]) == (32, 32)
    neither = dpmr.inspect(stream(lost(parts, {0, *range(1, 5), *range(20, 24), *range(37, 41), 41})))
    assert (neither["start_known"], neither["end_known"]) == (False, False)
    assert (len(neither["frames"]), neither["slots"]) == (28, 32)  # the middle loss still counts
    whole = dpmr.inspect(stream(parts))
    assert (whole["start_known"], whole["end_known"], len(whole["frames"]), whole["slots"]) == (True, True, 40, 40)


def test_one_misread_colour_code_slot_is_not_a_second_colour_code():
    parts, _ = ref.call(np.random.default_rng(4), 6)  # 24 frames on 577577: 12 colour code slots and the header's
    other = ref.dibits(ref.hexbits("F75757"))  # channel code 48
    once = [(k, d.copy()) for k, d in parts]
    once[2][1][:12] = other
    assert dpmr.inspect(stream(once))["colours_seen"] == 1
    twice = [(k, d.copy()) for k, d in once]
    twice[6][1][:12] = other
    assert dpmr.inspect(stream(twice))["colours_seen"] == 2
