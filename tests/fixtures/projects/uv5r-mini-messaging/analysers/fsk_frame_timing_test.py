import unittest

import fsk_frame_timing

from workbench.profiles import resolve_profile
from workbench.sdk import synthetic


class FrameTiming(unittest.TestCase):
    def test_a_frame_with_a_sixteen_byte_preamble(self):
        iq = synthetic.fsk_frame(resolve_profile("bk4819-2fsk@1"), 44, 3, 1200)
        keyup, ctx = synthetic.make_keyup(iq, options={"min_preamble_bits": 32})
        result = fsk_frame_timing.analyse(keyup, ctx)
        self.assertEqual(result["verdict"]["status"], "pass")
        self.assertTrue(120 <= result["values"]["preamble_bits"] <= 136, result["values"])

    def test_no_frame_is_unrated(self):
        keyup, ctx = synthetic.make_keyup(synthetic.tone_burst(0.5, 0.3, 0.0, 2500.0, 1000.0))
        result = fsk_frame_timing.analyse(keyup, ctx)
        self.assertEqual(result["verdict"]["status"], "unrated")
        self.assertIsNone(result["values"]["preamble_bits"])


if __name__ == "__main__":
    unittest.main()
