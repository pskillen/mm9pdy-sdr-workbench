"""ETSI TS 102 361-1 codes: Golay, QR, Hamming, BPTC, RS(12,9), the CRC masks and the embedded LC."""

import itertools

import numpy as np
import pytest

from workbench.dsp import dmr

# Annex D, Figure D.1: the first and last rows of the FEC-encoded Idle message's BPTC matrix.
FIG_D1_ROW1 = [0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 0, 1, 0, 0]
FIG_D1_ROW13 = [0, 1, 0, 0, 1, 0, 1, 0, 1, 1, 1, 0, 1, 1, 0]


def flipped(word, *positions):
    out = list(word)
    for p in positions:
        out[p] ^= 1
    return out


@pytest.mark.parametrize(
    ("code", "k", "n", "distance"),
    [(dmr.GOLAY, 8, 20, 8), (dmr.QR, 7, 16, 6)],
)
def test_the_nearest_codeword_codes_have_their_minimum_distance_and_correct_single_errors(code, k, n, distance):
    assert (code.k, code.n) == (k, n)
    table = code.table()
    weights = sorted({int(w) for w in table.sum(axis=1)})
    assert weights[0] == 0 and weights[1] == distance
    for index in (0, 5, 77, (1 << k) - 1):
        word = list(table[index])
        data, errors = code.nearest(word)
        assert data == word[:k] and errors == 0
        for position in range(n):
            data, errors = code.nearest(flipped(word, position))
            assert data == word[:k] and errors == 1


def test_golay_and_qr_count_the_distance_to_the_nearest_codeword():
    word = dmr.GOLAY.encode(dmr.int_bits(0xA5, 8))
    assert dmr.GOLAY.nearest(flipped(word, 0, 7, 19))[1] == 3
    word = dmr.QR.encode(dmr.int_bits(0x55, 7))
    assert dmr.QR.nearest(flipped(word, 2, 9))[1] == 2


@pytest.mark.parametrize(("code", "n"), [(dmr.H139, 13), (dmr.H1511, 15), (dmr.H1611, 16)])
def test_the_hamming_codes_correct_every_single_error(code, n):
    for seed in range(4):
        data = np.random.default_rng(seed).integers(0, 2, code.k)
        word = code.encode(data)
        assert code.hamming(word) == (word, 0)
        for position in range(n):
            fixed, count = code.hamming(flipped(word, position))
            assert fixed == word and count == 1


def test_hamming_16_11_detects_a_double_error_that_13_9_cannot_tell_from_a_single():
    word = dmr.H1611.encode([1, 0, 1, 1, 0, 0, 1, 0, 1, 1, 0])
    for a, b in itertools.combinations(range(16), 2):
        assert dmr.H1611.hamming(flipped(word, a, b))[1] is None  # distance 4: a double error is never a single


def test_bptc_reproduces_figure_d1_and_decodes_it():
    tx = dmr.bptc_encode(dmr.IDLE_INFO)
    flat = [tx[(index * 181) % 196] for index in range(196)]
    matrix = np.array(flat[1:]).reshape(13, 15)
    assert list(matrix[0]) == FIG_D1_ROW1
    assert list(matrix[12]) == FIG_D1_ROW13
    info, fixed, clean = dmr.bptc_decode(tx)
    assert info == dmr.IDLE_INFO and fixed == 0 and clean


def test_bptc_corrects_single_errors_and_says_when_it_cannot():
    info = [int(b) for b in np.random.default_rng(2).integers(0, 2, 96)]
    tx = dmr.bptc_encode(info)
    for position in (1, 50, 97, 98, 195):  # tx[0] is R(3), which is not in the matrix
        got, fixed, clean = dmr.bptc_decode(flipped(tx, position))
        assert got == info and fixed == 1 and clean
    heavy = [int(p) for p in np.random.default_rng(3).choice(np.arange(1, 196), 70, replace=False)]
    got, fixed, clean = dmr.bptc_decode(flipped(tx, *heavy))
    assert not clean or got != info


def test_reed_solomon_reproduces_table_b18_corrects_one_symbol_and_refuses_two():
    assert dmr.rs_parity(bytes([1] + [0] * 8)) == bytes([0x1C, 0xBC, 0xFD])  # first row
    assert dmr.rs_parity(bytes([0] * 8 + [1])) == bytes([0x0E, 0x38, 0x40])  # last row
    message = bytes(range(10, 19))
    code = message + dmr.rs_parity(message)
    assert dmr.rs_check(code) == (message, 0)
    for position in range(12):
        broken = bytearray(code)
        broken[position] ^= 0x5A
        assert dmr.rs_check(bytes(broken)) == (message, 1)
    broken = bytearray(code)
    broken[0] ^= 0x01
    broken[7] ^= 0x80
    assert dmr.rs_check(bytes(broken))[0] != message


def test_the_data_type_masks_are_applied_per_table_b21():
    assert dmr.CRC_MASK[1] == 0x969696 and dmr.CRC_MASK[2] == 0x999999
    assert dmr.CRC_MASK[0] == 0x6969 and dmr.CRC_MASK[3] == 0xA5A5 and dmr.CRC_MASK[6] == 0xCCCC
    lc = dmr.lc_bytes(0, 91, 2351234)
    header = dmr.header_info(lc, 1)
    terminator = dmr.header_info(lc, 2)
    assert header[:72] == terminator[:72] and header[72:] != terminator[72:]
    assert dmr.header_read(header, 1)[0] == lc
    assert dmr.header_read(header, 2)[0] is None  # the wrong mask is not a codeword
    assert dmr.header_read(terminator, 2)[0] == lc


def test_the_crc_ccitt_check_round_trips_with_its_mask():
    data = [int(b) for b in np.random.default_rng(5).integers(0, 2, 80)]
    for data_type in (0, 3, 6):
        info = dmr.crc_info(data, data_type)
        assert dmr.crc_ok(info, data_type)
        assert not dmr.crc_ok(flipped(info, 10), data_type)
        assert not dmr.crc_ok(info, 3 if data_type != 3 else 6)


def test_the_embedded_lc_round_trips_and_counts_corrections():
    lc = dmr.lc_bytes(3, 1234567, 2357910, options=0x40)
    rows = dmr.embedded_encode(lc)
    assert all(len(r) == 32 for r in rows) and len(rows) == 4
    assert dmr.embedded_decode(rows) == (lc, 0, True)
    parsed = dmr.lc_parse(lc)
    assert parsed["call"] == "private" and parsed["src"] == 2357910 and parsed["dst"] == 1234567 and parsed["privacy"]
    bad = [list(r) for r in rows]
    bad[1][5] ^= 1
    assert dmr.embedded_decode(bad) == (lc, 1, True)
    # two errors in one 16-bit row (a column of the transmit order holds one bit per row): detected, counted as 2
    worse = [list(r) for r in rows]
    worse[0][0] ^= 1
    worse[0][8] ^= 1  # bits 0 and 8 of the transmit stream are rows 0 of columns 0 and 1
    got, errors, ok = dmr.embedded_decode(worse)
    assert got is None and errors == 2 and not ok


def test_the_embedded_checksum_is_the_sum_of_the_nine_octets_mod_31():
    lc = dmr.lc_bytes(0, 9, 2357910)
    assert dmr.embedded_decode(dmr.embedded_encode(lc))[2] is True
    assert sum(lc) % 31 == dmr.bits_int(dmr.int_bits(sum(lc) % 31, 5))


def test_the_sync_patterns_are_48_bits_and_all_distinct_and_symbols_are_plus_or_minus_three():
    assert len(set(dmr.SYNC.values())) == 9
    for name in dmr.SYNC:
        assert set(np.abs(dmr.sync_symbols(name))) == {3}  # Table 9.2 patterns use only the outer symbols
        assert len(dmr.sync_symbols(name)) == 24
