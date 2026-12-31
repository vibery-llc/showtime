"""Synthetic input only. Exercise the snapshot report, including FFmpeg."""
import json
import random
import shutil
import unittest

import board_listen


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
class Character(unittest.TestCase):
    def snapshot(self, right=-1, pulses=(0, 250, 500, 750), width=2, rate=48000, noise=False, amplitude=5000):
        def encode(value):
            return (value << (8 * (width-2))).to_bytes(width, "little", signed=True)

        rng = random.Random(1)
        data = bytearray()
        for i in range(rate):
            left = amplitude if i % 2 else -amplitude
            center = left if i * 1000 // rate in pulses else 0
            if noise:
                center = rng.randint(-5000, 5000)
            data.extend(encode(left) + encode(center) + encode(int(right * left)))
        patch = {"rate": rate, "channels": 3, "buses": {"pair": [3, 1], "solo": [2]}}
        result = board_listen.report(memoryview(data), width, patch, False)
        json.dumps(result, allow_nan=False)
        return result

    def test_cancellation_and_timing(self):
        for width, rate in [(2, 44100), (3, 48000), (4, 96000)]:
            with self.subTest(width=width):
                result = self.snapshot(width=width, rate=rate)
                self.assertTrue(any("pair" in n and "cancel" in n for n in result["notes"]), result["notes"])
                pair = result["buses"]["pair"]
                self.assertEqual(pair["correlation"], -1)
                self.assertEqual(pair["fold_down_loss_db"], 120)
                solo = result["buses"]["solo"]
                self.assertEqual(solo["pulse_count"], 4)
                self.assertAlmostEqual(solo["median_interval_ms"], 250, delta=1)
                self.assertEqual(solo["regularity"], 1)

    def test_fold_uses_both_channel_powers(self):
        for right, correlation, loss in [(1, 1, 0), (0, None, 3.01), (-0.5, -1, 10)]:
            with self.subTest(right=right):
                result = self.snapshot(right=right)
                pair = result["buses"]["pair"]
                self.assertAlmostEqual(pair.get("fold_down_loss_db"), loss, places=2)
                self.assertEqual(pair["correlation"], correlation)
                self.assertEqual(any("cancel" in n for n in result["notes"]), loss >= 10)

    def test_silence_noise_tone_and_sparse_hits(self):
        for args, hits in [({"pulses": ()}, 0), ({"noise": True}, 0),
                           ({"pulses": range(1000)}, 0), ({"pulses": (90, 540)}, 2)]:
            with self.subTest(args=args):
                solo = self.snapshot(**args)["buses"]["solo"]
                self.assertEqual(solo.get("pulse_count"), hits)
                self.assertIsNone(solo["median_interval_ms"])
                self.assertIsNone(solo["regularity"])

    def test_loss_just_under_ten_db(self):
        result = self.snapshot(amplitude=10000, right=-0.4999)
        self.assertFalse(any("cancel" in n for n in result["notes"]), result["notes"])
        self.assertLess(result["buses"]["pair"]["fold_down_loss_db"], 10)

    def test_silent_pair(self):
        pair = self.snapshot(amplitude=0, noise=True)["buses"]["pair"]
        self.assertIsNone(pair["correlation"])
        self.assertIsNone(pair["fold_down_loss_db"])

    def test_irregular_hits(self):
        solo = self.snapshot(pulses=(0, 100, 500, 750))["buses"]["solo"]
        self.assertLess(solo.get("regularity", 1), 0.8)


if __name__ == "__main__":
    unittest.main()
