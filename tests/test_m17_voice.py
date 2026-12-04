"""From decoded M17 frames to the Codec 2 frames of the voice: missing frames, wrap-around, signatures, 1600, the
fallbacks and every reason there is no voice. Pure: no Codec 2 library is used."""

import pytest

from workbench.dsp import m17


def _setup(type_hex="0005", crc_ok=True, kind="LSF"):
    data = bytes(12) + bytes.fromhex(type_hex) + bytes(14)
    return {"kind": kind, **m17.lsf(data + m17.crc(data).to_bytes(2, "big")), "crc_ok": crc_ok}


def _stream(number, fill=None):
    fill = number & 0x7F if fill is None else fill
    return {"kind": "stream", "number": number, "payload_hex": (bytes([fill]) * 8 + bytes([fill + 1]) * 8).hex()}


def _result(frames, lich=()):
    return {"frames": list(frames), **({"lich_lsf": list(lich)} if lich else {})}


def test_a_plain_3200_stream_gives_two_codec_frames_per_stream_frame():
    plan = m17.voice_plan(_result([_setup(), _stream(0), _stream(1)]))
    assert plan.reason is None and plan.rate == 3200 and plan.frames == 2 and plan.missing == 0
    assert plan.slots == [bytes([0]) * 8, bytes([1]) * 8, bytes([1]) * 8, bytes([2]) * 8]


def test_an_absent_frame_number_becomes_two_silent_slots_and_is_counted():
    plan = m17.voice_plan(_result([_setup(), _stream(0), _stream(1), _stream(4)]))
    assert (plan.frames, plan.missing) == (3, 2)
    assert plan.slots[4:8] == [None] * 4 and len(plan.slots) == 10  # 2 frames each side, 2 missing frames in the gap


def test_frame_numbers_wrap_at_0x8000():
    plan = m17.voice_plan(_result([_setup(), _stream(0x7FFE), _stream(0x7FFF), _stream(0), _stream(2)]))
    assert (plan.frames, plan.missing) == (4, 1)


def test_a_huge_jump_is_a_break_not_loss():
    plan = m17.voice_plan(_result([_setup(), _stream(10), _stream(5000)]))
    assert (plan.frames, plan.missing) == (2, 0)


def test_1600_takes_the_first_eight_bytes_only_and_a_gap_is_one_slot_per_frame():
    plan = m17.voice_plan(_result([_setup("0007"), _stream(0, 7), _stream(2, 9)]))
    assert plan.rate == 1600 and plan.missing == 1
    assert plan.slots == [bytes([7]) * 8, None, bytes([9]) * 8]


@pytest.mark.parametrize("type_hex", ["2100", "0805"])  # the draft layout and the 2.1.1 layout (bit 11)
def test_a_signed_streams_authentication_and_signature_frames_are_left_out_and_counted(type_hex):
    frames = [_setup(type_hex), _stream(0x7FFA), _stream(0x7FFB), _stream(0x7FFC), _stream(0x7FFF)]
    plan = m17.voice_plan(_result(frames))
    assert (plan.frames, plan.skipped, plan.missing) == (1, 3, 0)
    unsigned = m17.voice_plan(_result([_setup("2000"), _stream(0x7FFB), _stream(0x7FFC)]))
    assert unsigned.skipped == 0 and unsigned.frames == 2


def test_with_no_good_lsf_the_first_lich_rebuilt_one_decides():
    plan = m17.voice_plan(_result([_stream(0), _stream(1)], lich=[_setup("0007", kind="lich")]))
    assert plan.reason is None and plan.rate == 1600 and plan.type_hex == "0007"


def test_a_crc_good_lsf_wins_over_a_lich_one():
    plan = m17.voice_plan(_result([_setup("0005"), _stream(0)], lich=[_setup("0007")]))
    assert plan.rate == 3200


def test_an_lsf_that_failed_its_crc_is_not_a_setup():
    plan = m17.voice_plan(_result([_setup(crc_ok=False), _stream(0)]))
    assert plan.reason == m17.NO_SETUP


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        ("0015", "Encrypted (AES 128): the voice cannot be decoded without the key."),
        ("000d", "Scrambled (8-bit): the voice cannot be decoded without the key."),
        ("2800", "Encrypted (AES 128): the voice cannot be decoded without the key."),
        ("0004", "Packet mode: no voice in this transmission."),
        ("f000", "Packet mode: no voice in this transmission."),
        ("0003", "Data-only stream: no voice."),
        ("1000", "Data-only stream: no voice."),
        ("5000", "The stream's payload type is reserved: no voice was decoded."),
    ],
)
def test_each_reason_there_is_no_voice(setup, reason):
    plan = m17.voice_plan(_result([_setup(setup), _stream(0)]))
    assert plan.reason == reason and plan.slots == []


def test_any_encrypted_setup_means_no_audio_even_when_the_first_is_clear():
    plan = m17.voice_plan(_result([_setup("0005"), _stream(0)], lich=[_setup("0015")]))
    assert plan.reason.startswith("Encrypted (AES 128)")


def test_no_setup_and_no_stream_frames_have_their_own_reasons():
    assert m17.voice_plan(_result([_stream(0)])).reason == m17.NO_SETUP
    assert m17.voice_plan(_result([_setup()])).reason == m17.NO_FRAMES
    assert m17.voice_plan(_result([_setup("2100"), _stream(0x7FFD)])).reason == m17.NO_FRAMES


@pytest.mark.parametrize(("setup", "offsets"), [("0805", [0, 0.02]), ("0807", [0])])
def test_m17_voice_plan_keeps_slot_times(setup, offsets):
    frames = [
        _setup(setup),
        {**_stream(0x7FFA), "time_s": 0.12},
        {**_stream(0x7FFB), "time_s": 0.16},
        {**_stream(0), "time_s": 0.36},
        {**_stream(2), "time_s": 0.44},
        {**_stream(5000), "time_s": 1.12},
    ]
    plan = m17.voice_plan(_result(frames))
    assert (plan.frames, plan.missing, plan.skipped) == (4, 1, 1)
    assert plan.slot_times_s == pytest.approx(
        [start + offset for start in (0.12, 0.36, 0.4, 0.44, 1.12) for offset in offsets]
    )
    assert plan.slots[2 * len(offsets) : 3 * len(offsets)] == [None] * len(offsets)
