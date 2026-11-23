"""Tolerances, stated here so a failure says what was promised.

Offset of a strong FM tone: ±150 Hz.
Peak deviation of a 2.5 kHz tone: ±500 Hz.
Transmission start: ±0.08 s.
Noise-only SNR (median): within ±3 dB of 0.
In-channel SNR of that FM tone: at least 12 dB.
FSK tones: ±250 Hz. Bit rate: ±5%. Payload text exact.
A dead carrier's peak deviation stays under 800 Hz.
"""

import unittest

import numpy as np

from workbench.dsp import core as dsp
from workbench.sdk import synthetic

FS = 240_000
SETTINGS = {"sample_rate": FS, "offset_hz": 50_000, "threshold_db": 10.0}


class TestDsp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.voice = synthetic.tone_burst(
            0.45, 0.2, offset_hz=400, deviation_hz=2_500, tone_hz=1_000, amp=55, sigma=0.8, fs=FS, seed=1
        )
        cls.dead = synthetic.tone_burst(
            0.4, 0.2, offset_hz=-250, deviation_hz=0, tone_hz=0, amp=55, sigma=0.8, fs=FS, seed=2
        )
        cls.quiet = synthetic.noise(0.8, fs=FS, sigma=3.0, seed=3)
        cls.fsk1200 = synthetic.fsk_burst(
            44, 7, 1200, pad=0.15, offset_hz=150, deviation_hz=2_200, amp=55, sigma=0.8, fs=FS, seed=4
        )
        cls.fsk450 = synthetic.fsk_burst(
            16, 42, 450, pad=0.15, offset_hz=-80, deviation_hz=2_200, amp=55, sigma=0.8, fs=FS, seed=5
        )

    def test_noise_has_no_transmission_and_snr_near_zero(self):
        result = dsp.analyse(self.quiet, SETTINGS)
        self.assertIsNone(result["error"])
        self.assertEqual(result["segments"], [])
        snr = np.asarray(result["timeline"]["snr_db"], np.float64)
        self.assertGreater(len(snr), 10)
        med = float(np.median(snr))
        self.assertLess(abs(med), 3.0, f"median SNR {med:.2f} dB")

    def test_fm_voice_offset_deviation_time_and_snr(self):
        result = dsp.analyse(self.voice, SETTINGS)
        self.assertEqual(len(result["segments"]), 1, result["segments"])
        seg = result["segments"][0]
        self.assertAlmostEqual(seg["start"], 0.2, delta=0.08, msg=seg)
        self.assertAlmostEqual(seg["offset_hz"], 400, delta=150, msg=seg)
        self.assertAlmostEqual(seg["peak_dev_hz"], 2500, delta=500, msg=seg)
        self.assertGreater(seg["level_db"], 10, seg)
        self.assertGreater(seg["snr_db"], 12, seg)
        self.assertFalse(seg["fsk"]["looks_like_fsk"], seg["fsk"])
        self.assertIsNotNone(seg["rf"])
        self.assertIsNotNone(seg["af"])
        self.assertGreater(len(seg["snr"]["db"]), 5)
        self.assertIn("_pcm", seg)

    def test_dead_carrier_is_detected_with_little_deviation(self):
        result = dsp.analyse(self.dead, SETTINGS)
        self.assertEqual(len(result["segments"]), 1, result.get("note"))
        seg = result["segments"][0]
        self.assertAlmostEqual(seg["offset_hz"], -250, delta=150, msg=seg)
        self.assertLess(seg["peak_dev_hz"], 800, seg)
        self.assertGreater(seg["snr_db"], 12, seg)
        self.assertFalse(seg["fsk"]["sync_found"])

    def test_threshold_can_drop_the_same_burst(self):
        loud = dsp.analyse(self.voice, SETTINGS)
        self.assertEqual(len(loud["segments"]), 1)
        threshold = loud["segments"][0]["level_db"] + 5
        quiet = dsp.analyse(self.voice, {**SETTINGS, "threshold_db": threshold})
        self.assertEqual(quiet["segments"], [])

    def test_empty_file(self):
        result = dsp.analyse(np.zeros(10, np.uint8), SETTINGS)
        self.assertIn("empty", result["error"])

    def test_truncated_iq_is_reported(self):
        result = dsp.analyse(self.voice[:-1], SETTINGS)
        self.assertIn("corrupt", result["error"])

    def test_fsk_iq_both_rates(self):
        cases = (
            (self.fsk1200, 1200, 44, 7, 150),
            (self.fsk450, 450, 16, 42, -80),
        )
        for raw, bitrate, length, seq, offset in cases:
            with self.subTest(bitrate=bitrate):
                result = dsp.analyse(raw, SETTINGS)
                self.assertEqual(len(result["segments"]), 1, result)
                info = result["segments"][0]["fsk"]
                self.assertTrue(info["sync_found"], info)
                self.assertTrue(info["crc_ok"], info)
                self.assertEqual(info["sequence"], seq)
                self.assertEqual(info["bit_order"], "msb")
                self.assertEqual(info["polarity"], "high_is_1")
                self.assertAlmostEqual(info["bit_rate"], bitrate, delta=bitrate * 0.05, msg=info)
                self.assertAlmostEqual(info["tone_low_hz"], offset - 2200, delta=250, msg=info)
                self.assertAlmostEqual(info["tone_high_hz"], offset + 2200, delta=250, msg=info)
                self.assertTrue(info["inferred"])
                if length >= 44:
                    self.assertIn(f"MM9PDY TEST {seq:03d}", info["text"])
                else:
                    self.assertEqual(info["text"].rstrip(), "MM9PDY TEST")

    def test_live_row_snr_rises_when_a_carrier_is_present(self):
        quiet = synthetic.noise(0.05, fs=FS, sigma=3.0, seed=9)
        _, _, _, snr_q, _, _ = dsp.live_row(quiet, FS, 50_000, 0, None)
        carrier = synthetic.tone_burst(
            0.05, 0.0, offset_hz=0, deviation_hz=0, tone_hz=0, amp=40, sigma=1.0, fs=FS, seed=10
        )
        _, _, _, snr_c, _, _ = dsp.live_row(carrier[: 4096 * 2], FS, 50_000, 0, None)
        self.assertLess(abs(snr_q), 4, snr_q)
        self.assertGreater(snr_c, snr_q + 12, (snr_q, snr_c))

    def test_level_dbfs_reads_a_tone_against_full_scale(self):
        n = 4096
        phase = 2 * np.pi * 50_000 * np.arange(n) / FS  # the channel's offset: the tone sits at DC after the shift
        for amplitude, expected in ((127.0, -0.1), (63.75, -6.0), (12.75, -20.0)):
            raw = np.empty(2 * n, dtype=np.uint8)
            raw[0::2] = np.round(127.5 + amplitude * np.cos(phase) - 0.5 * (amplitude < 127))
            raw[1::2] = np.round(127.5 + amplitude * np.sin(phase) - 0.5 * (amplitude < 127))
            _, _, _, _, power, _ = dsp.live_row(raw, FS, 50_000, 0, None)
            self.assertAlmostEqual(dsp.level_dbfs(power, n, FS), expected, delta=0.7, msg=(amplitude, power))


if __name__ == "__main__":
    unittest.main()
