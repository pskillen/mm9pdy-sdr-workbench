import numpy as np
from scipy import signal

from tests.fsk4_helpers import lab_tables
from workbench.dsp import m17


def test_the_crc_matches_the_m17_specification_vectors():
    assert m17.crc(b"") == 0xFFFF
    assert m17.crc(b"A") == 0x206E
    assert m17.crc(b"123456789") == 0x772B
    assert m17.crc(bytes(range(256))) == 0x1C31


def test_the_all_ones_address_is_everyone():
    assert m17.callsign(b"\xff" * 6) == "@ALL"
    assert m17.callsign(b"\x00" * 6) is None


def test_the_lich_decoder_corrects_three_flipped_bits_in_a_golay_word():
    values = [0x123, 0x456, 0x789, 0x040]  # the last word's low byte, 0x40, makes the chunk number 2
    words = [m17.golay_encode(v) for v in values]
    words[1] ^= 0b100000000100000001  # three bits flipped (data and parity)
    raw = b"".join(w.to_bytes(3, "big") for w in words)
    packed = sum(v << (36 - 12 * i) for i, v in enumerate(values)).to_bytes(6, "big")
    assert m17.decode_lich(raw) == {"number": 2, "chunk_hex": packed[:5].hex()}
    words[1] ^= 0b1000  # a fourth flipped bit is beyond what it corrects
    assert m17.decode_lich(b"".join(w.to_bytes(3, "big") for w in words)) != {
        "number": 2,
        "chunk_hex": packed[:5].hex(),
    }


def test_the_decoder_reads_the_lab_burst_discriminator():
    burst, _ = lab_tables()
    discriminator = signal.resample_poly(np.r_[np.zeros(400), burst, np.zeros(400)], 6, 1) * 2400.0
    result = m17.inspect(discriminator.astype(np.float32), 48_000)
    assert result["sync_found"] is True
    lsf = next(frame for frame in result["frames"] if frame["kind"] == "LSF")
    assert (lsf["source"], lsf["destination"], lsf["crc_ok"], lsf["type_hex"]) == ("MM9PDY", "@ALL", True, "0005")
    kinds = [frame["kind"] for frame in result["frames"]]
    assert kinds.count("stream") >= 47 and kinds[-1] == "EOT"
    assert all(frame["bit_errors"] == 0 for frame in result["frames"] if "bit_errors" in frame)
