import itertools

import numpy as np
import pytest

from workbench.dsp import lora_codec as codec


def test_whitening_and_crc():
    assert codec.WHITENING[:8] == bytes.fromhex("fffefcf8f0e1c285")
    data = bytes(range(255))
    assert codec.whiten(codec.whiten(data)) == data
    assert codec.payload_crc(b"") == b"\0\0"
    assert codec.payload_crc(b"\x42") == b"\x42\0"
    assert codec.payload_crc(b"\x42\x23") == b"\x23\x42"
    data = bytes(range(10))
    bits = [int(bit) for byte in data[:-2] for bit in f"{byte:08b}"] + [0] * 16
    divisor = [int(bit) for bit in f"{0x11021:017b}"]
    for i in range(len(bits) - 16):
        if bits[i]:
            for j, bit in enumerate(divisor):
                bits[i + j] ^= bit
    remainder = int("".join(map(str, bits[-16:])), 2)
    assert codec.payload_crc(data) == bytes((remainder % 256 ^ data[-1], remainder // 256 ^ data[-2]))


@pytest.mark.parametrize(
    "sf,cr,has_crc,ldro,length",
    tuple(itertools.product(range(7, 13), range(1, 5), (False, True), (False, True), (0, 1, 2, 13, 255))),
)
def test_roundtrip(sf, cr, has_crc, ldro, length):
    payload = bytes(i % 256 for i in range(length))
    shifts = codec.encode(payload, sf=sf, cr=cr, has_crc=has_crc, ldro=ldro)
    assert shifts.dtype == np.int64
    assert len(shifts) == codec.symbol_count(length, sf=sf, cr=cr, has_crc=has_crc, ldro=ldro)
    assert np.all((0 <= shifts) & (shifts < 2**sf))
    assert np.all(shifts[:8] % 4 == 1)
    result = codec.decode(shifts, sf=sf, ldro=ldro)
    assert result is not None
    assert result.payload == payload
    assert result.crc_ok is (True if has_crc else None)
    assert result.fixed_bits == result.parity_errors == 0


def test_header_checksum():
    n = codec._header_nibbles(42, 3, True)

    def shifts_for(nibbles):
        words = [codec._hamming(x, 4) for x in nibbles]
        return np.array([codec._gray_inverse(v) * 4 + 1 for v in codec._interleave(words, 8)])

    n += [15, 15, 15]
    header = codec.decode_header(shifts_for(n), sf=10)
    assert header == codec.Header(42, 3, True, True)
    for i in range(3):
        for bit in range(4):
            altered = n.copy()
            altered[i] ^= 1 << bit
            shifts = shifts_for(altered)
            assert not codec.decode_header(shifts, sf=10).checksum_ok
            assert codec.decode(shifts, sf=10, ldro=False) is None
    assert codec.decode(np.array([1] * 7), sf=10, ldro=False) is None


def test_hamming_equations_and_errors():
    # Each row is p1, p2, p3, p4, p5 for the corresponding data bit.
    rows = ((1, 1, 1, 1, 0), (0, 1, 1, 1, 1), (1, 0, 1, 1, 1), (1, 1, 0, 1, 1))
    for nibble in range(16):
        p = [sum(rows[bit][column] for bit in range(4) if nibble & (1 << bit)) % 2 for column in range(5)]
        assert codec._hamming(nibble, 4) == nibble | p[2] << 4 | p[4] << 5 | p[1] << 6 | p[0] << 7
        for cr in (3, 4):
            word = codec._hamming(nibble, cr)
            for bit in range(4 + cr):
                decoded, fixed, errors = codec._unhamming(word ^ (1 << bit), cr)
                assert (decoded, fixed, errors) == (nibble, 1, 0)
        for cr in (1, 2):
            assert codec._unhamming(codec._hamming(nibble, cr) ^ 1, cr)[2] == 1


def test_truncated_frame():
    shifts = codec.encode(b"hello", sf=7, cr=1)
    assert codec.decode(shifts[:-1], sf=7, ldro=False) is None


def test_header_matrix_and_interleave_vectors():
    # Matrix rows transcribed independently, in MSB-first order.
    rows = ("111100000000", "100011100001", "010010011010", "001001010111", "000100101111")
    for length, cr, crc in ((42, 3, True), (255, 4, False), (0, 1, True)):
        bits = f"{length:08b}{(cr * 2 + crc):04b}"
        check = [sum(int(a) * int(b) for a, b in zip(row, bits, strict=True)) % 2 for row in rows]
        assert codec._header_nibbles(length, cr, crc)[3:] == [check[0], int("".join(map(str, check[1:])), 2)]
    assert codec._interleave([1, 2, 4, 8, 16], 5) == [1, 1, 1, 1, 1]


@pytest.mark.parametrize("cr", [1, 3, 4])
def test_frame_reports_codeword_errors(cr):
    sf = 7
    shifts = codec.encode(b"abcdefgh", sf=sf, cr=cr)
    rdd = cr + 4
    values = [(int(s) - 1) % (1 << sf) for s in shifts[8 : 8 + rdd]]
    words = codec._deinterleave([v ^ (v >> 1) for v in values], sf)
    words = [word ^ 1 for word in words]
    values = codec._interleave(words, rdd)
    shifts[8 : 8 + rdd] = [codec._gray_inverse(v) + 1 for v in values]
    result = codec.decode(shifts, sf=sf, ldro=False)
    assert result is not None
    if cr == 1:
        assert result.parity_errors == sf
    else:
        assert result.payload == b"abcdefgh"
        assert result.fixed_bits == sf
