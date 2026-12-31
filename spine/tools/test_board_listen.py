"""Offline mixer harness regressions. No real audio device, OBS or console."""
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

import board_listen as listen


def fixture(path, count, tones):
    """One second of 50ms-periodic tones, keyed by one-based USB or Dante slot."""
    with wave.open(str(path), "wb") as out:
        out.setparams((count, 2, 48000, 0, "NONE", "NONE"))
        block = bytearray(count * 2 * 2400)
        for number, frequency in tones.items():
            for i in range(2400):
                sample = round(5000 * math.sin(2 * math.pi * frequency * i / 48000))
                struct.pack_into("<h", block, (i*count + number-1)*2, sample)
        out.writeframes(block * 20)


class Capture(unittest.TestCase):
    def test_missing_device_does_not_use_default(self):
        with patch.object(sys, "platform", "darwin"), patch.object(listen.mixer, "audio_index", return_value=None), \
             patch.object(subprocess, "Popen") as start:
            with self.assertRaisesRegex(ValueError, "ambiguous"):
                listen.capture("Desk", listen.CQ, 1)
            start.assert_not_called()

    def test_stall_is_not_a_valid_snapshot(self):
        with patch.object(sys, "platform", "darwin"), patch.object(listen.mixer, "audio_index", return_value="4"), \
             patch.object(subprocess, "Popen") as start, patch.object(listen.select, "select", return_value=([], [], [])):
            with self.assertRaisesRegex(ValueError, "stalled"):
                listen.capture("Desk", listen.CQ, 1)
            self.assertIn(":4", start.call_args.args[0])
            start.return_value.__enter__.return_value.kill.assert_called_once()

    def test_bad_patch(self):
        for ids in ([0], [25], [True], [1, 1], [3, 2, 1], [6]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                listen.validate({**listen.CQ, "buses": {"click": [6], "other": ids}})


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
class Listening(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.wav = Path(tmp.name) / "desk.wav"
        self.patch = self.wav.with_suffix(".json")
        self.patch.write_text(json.dumps({"channels": 4, "rate": 48000,
                                          "buses": {"click": [3], "stream": [2, 4]}}))

    def read(self, *args, error=False):
        run = subprocess.run([sys.executable, "-B", listen.__file__, "--wav", str(self.wav),
                              "--seconds", "1", *args], text=True, capture_output=True)
        self.assertEqual(run.returncode, int(error), run.stdout + run.stderr)
        return json.loads(run.stdout)

    def test_cq_measures_loudness_not_just_equal_peaks(self):
        fixture(self.wav, 24, {6: 100, 7: 4000, 8: 4000, 16: 100, 23: 1000, 24: 1000})
        reading = self.read("--board", "cq18t")
        levels = reading["channels"]
        self.assertEqual(len(levels), 24)
        self.assertEqual(levels[5]["peak_dbfs"], levels[6]["peak_dbfs"])
        self.assertAlmostEqual(levels[5]["rms_dbfs"], levels[6]["rms_dbfs"], places=1)
        self.assertGreater(levels[6]["integrated_lufs"] - levels[5]["integrated_lufs"], 2)
        self.assertEqual(reading["buses"]["track2"]["channels"], [15, 16])
        self.assertIsNone(levels[14]["peak_dbfs"])
        self.assertAlmostEqual(reading["buses"]["track1"]["integrated_lufs"],
                               levels[6]["integrated_lufs"] + 3, delta=.2)
        self.assertLess(reading["lu_vs_stream"]["click"], 0)
        self.assertTrue(any("15" in s for s in reading["notes"]))

    def test_dante_non_adjacent_stream_right_leg_and_click(self):
        args = ("--board", "avantis", "--patch", str(self.patch), "--click-only")
        fixture(self.wav, 4, {3: 1000})
        self.assertEqual(self.read(*args)["click_only"], "stream_below_-60_dbfs")
        fixture(self.wav, 4, {3: 1000, 4: 1000})
        self.assertEqual(self.read(*args)["click_only"], "stream_signal_detected")
        fixture(self.wav, 4, {4: 1000})
        self.assertIn("Click missing", self.read(*args, error=True)["error"])
        fixture(self.wav, 4, {})
        self.assertIn("No signal", self.read(*args, error=True)["error"])

    def test_24_bit_peaks_straddling_signal_floor(self):
        self.patch.write_text('{"channels":1,"rate":48000,"buses":{"click":[1]}}')
        for peak, below in ((8385, True), (8389, False)):
            with self.subTest(peak=peak):
                period = b"".join(n.to_bytes(3, "little", signed=True) for n in (0, peak, 0, -peak))
                with wave.open(str(self.wav), "wb") as out:
                    out.setparams((1, 3, 48000, 0, "NONE", "NONE"))
                    out.writeframes(period * 12000)
                result = self.read("--board", "avantis", "--patch", str(self.patch), error=below)
                if below:
                    self.assertIn("No signal", result["error"])
                else:
                    self.assertGreater(result["channels"][0]["peak_dbfs"], -60)

    def test_duplicate_patch_keys_cannot_pass_click_only(self):
        fixture(self.wav, 4, {3: 1000})
        for key, patch in (
            ("stream", '{"channels":4,"rate":48000,"buses":{"click":[3],"stream":[1,2],"stream":[2,4]}}'),
            ("channels", '{"channels":8,"channels":4,"rate":48000,"buses":{"click":[3],"stream":[2,4]}}'),
        ):
            with self.subTest(key=key):
                self.patch.write_text(patch)
                result = self.read("--board", "avantis", "--patch", str(self.patch),
                                   "--click-only", error=True)
                self.assertIn(f"Duplicate patch key: {key}", result["error"])

    def test_music_cannot_be_a_click_only_pass(self):
        fixture(self.wav, 4, {1: 200, 3: 1000})
        error = self.read("--board", "avantis", "--patch", str(self.patch), "--click-only", error=True)
        self.assertIn("unexpected signal", error["error"])

    def test_no_dante_guess_or_partial_windows(self):
        fixture(self.wav, 4, {1: 1000})
        self.assertIn("--patch", self.read("--board", "avantis", error=True)["error"])
        self.assertIn("mismatch", self.read("--board", "cq18t", error=True)["error"])
        self.assertIn("shorter", self.read("--board", "avantis", "--patch", str(self.patch),
                                          "--seconds", "2", error=True)["error"])


if __name__ == "__main__":
    unittest.main()
