# ruff: noqa: RUF046
import unittest

import numpy as np

from workbench.dsp import fsk


class TestFsk(unittest.TestCase):
    def test_ccitt_false_known_vector(self):
        self.assertEqual(fsk.crc16(b"123456789", 0x1021, 0xFFFF, False), 0x29B1)

    def test_short_frame_has_no_room_for_the_digits(self):
        body = fsk.build_payload(16, 7)
        self.assertEqual(body[:4], bytes((1, 16, 7, 0)))
        self.assertEqual(body[4:].decode().rstrip(), "MM9PDY TEST")

    def test_longer_frame_carries_the_test_text(self):
        body = fsk.build_payload(44, 7)
        self.assertEqual(body[2] | (body[3] << 8), 7)
        self.assertTrue(body[4:].decode().startswith("MM9PDY TEST 007"))
        self.assertTrue(body[4:].decode()[15:].strip() == "")

    def test_perfect_square_wave_decodes(self):
        for bitrate, length, seq in ((1200, 44, 7), (450, 16, 42)):
            with self.subTest(bitrate=bitrate, length=length):
                decoded = _decode_square(bitrate, length, seq)
                self.assertTrue(decoded["sync_found"], decoded)
                self.assertTrue(decoded["crc_ok"], decoded)
                self.assertEqual(decoded["bit_order"], "msb")
                self.assertEqual(decoded["polarity"], "high_is_1")
                self.assertEqual(decoded["sequence"], seq)
                self.assertAlmostEqual(decoded["bit_rate"], bitrate, delta=bitrate * 0.05)
                text = decoded["text"]
                if length >= 44:
                    self.assertIn(f"MM9PDY TEST {seq % 1000:03d}", text)
                else:
                    self.assertEqual(text.rstrip(), "MM9PDY TEST")


def _decode_square(bitrate, length, seq):
    bits = fsk.bytes_to_bits(fsk.build_frame(length, seq), True)
    rate = 48_000.0
    step = rate / bitrate
    n = int(round(len(bits) * step))
    which = np.minimum((np.arange(n) / step).astype(int), len(bits) - 1)
    freq = np.where(bits[which] == 1, 2_200.0, -2_200.0)
    return fsk.inspect(freq, rate)


if __name__ == "__main__":
    unittest.main()
