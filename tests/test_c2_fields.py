"""The Codec 2 3200 bit fields, read from the bits as the c2fx spec lays them out (no library needed)."""

import pytest

from workbench.dsp import codec2


def test_the_specs_worked_frame_reads_energy_22_and_first_lsp_index_10():
    got = codec2.fields(bytes.fromhex("d675ef7bdef7bdef"))
    assert (got.energy, got.lsp1) == (22, 10)


def test_gray_decoding_round_trips_every_five_bit_value():
    for n in range(32):
        assert codec2.gray_to_binary(n ^ (n >> 1)) == n


def _frame(energy: int, lsp1: int) -> bytes:
    gray = lambda n: n ^ (n >> 1)
    value = (gray(energy) << (64 - 9 - 5)) | (gray(lsp1) << (64 - 14 - 5))
    return value.to_bytes(8, "big")


@pytest.mark.parametrize(("energy", "lsp1"), [(0, 0), (22, 0), (8, 31), (31, 1), (5, 16)])
def test_fields_read_back_what_was_written_at_bits_9_and_14(energy, lsp1):
    got = codec2.fields(_frame(energy, lsp1))
    assert (got.energy, got.lsp1) == (energy, lsp1)


def test_other_bits_do_not_disturb_the_fields():
    frame = int.from_bytes(_frame(12, 3), "big") | (0xFF << 56) | 0x3FFF  # bits 0-7 and 50-63 all set
    got = codec2.fields(frame.to_bytes(8, "big"))
    assert (got.energy, got.lsp1) == (12, 3)


def test_a_frame_of_the_wrong_size_is_refused():
    with pytest.raises(ValueError, match="8 bytes"):
        codec2.fields(bytes(16))
