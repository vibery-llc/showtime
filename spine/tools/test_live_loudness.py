"""Tests for live_loudness.py. Run: python3 spine/tools/test_live_loudness.py"""
import io
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(__file__))
from live_loudness import parse, run, verdict  # noqa: E402

FRAME = ("[Parsed_ebur128_0 @ 0x7bd911ccc0] t: 5.865312   TARGET:-23 LUFS    M: -33.7 S: -28.8     "
         "I: -27.8 LUFS       LRA:   1.7 LU  FTPK: -20.9 dBFS  TPK:  -7.5 dBFS")


class Parse(unittest.TestCase):
    def test_frame_line(self):
        r = parse(FRAME)
        self.assertEqual((r["t"], r["m"], r["s"], r["i"], r["lra"]), (5.865312, -33.7, -28.8, -27.8, 1.7))

    def test_overall_peak_not_frame_peak(self):
        # FTPK is this frame's peak; TPK is the highest since the start. Mixing them up made the
        # peak jump around and the summary report the last frame's peak.
        self.assertEqual(parse(FRAME)["tpk"], -7.5)

    def test_peak_uses_loudest_channel(self):
        self.assertEqual(parse(FRAME.replace("TPK:  -7.5", "TPK:  -20.0 0.3"))["tpk"], 0.3)
        self.assertEqual(parse(FRAME.replace("TPK:  -7.5", "TPK:  -inf -7.5 -2.0"))["tpk"], -2.0)

    def test_no_reading_yet(self):
        r = parse("[Parsed_ebur128_0 @ 0x1] t: 0.1   TARGET:-23 LUFS    M:-120.7 S:-120.7     I: -70.0 LUFS       LRA:   0.0 LU  FTPK: -inf dBFS  TPK: -inf dBFS")
        self.assertIsNone(r["m"])
        self.assertIsNone(r["i"])
        self.assertIsNone(r["tpk"])

    def test_other_lines(self):
        self.assertIsNone(parse("size=N/A time=00:00:05.97 bitrate=N/A speed=0.989x"))


class Verdict(unittest.TestCase):
    def test_under(self):
        self.assertEqual(verdict(-21.5, -6.0, -14, -1), "7.5 LU under the -14 LUFS target.")

    def test_on_target_but_clipping(self):
        self.assertEqual(verdict(-14.4, 0.3, -14, -1),
                         "within 1 LU of the -14 LUFS target; peaks reach +0.3 dBTP, above the -1 dBTP limit.")

    def test_nothing_heard(self):
        self.assertIn("No loudness reading yet", verdict(None, None, -14, -1))


class ProcessFailure(unittest.TestCase):
    def test_partial_read_is_not_a_success(self):
        proc = types.SimpleNamespace(stderr=io.StringIO(FRAME + "\nFatal read error\n"), wait=lambda: 7)
        output = io.StringIO()
        args = types.SimpleNamespace(device=None, file="fixture.wav", minutes=None, every=3.0, target=-14.0, tp=-1.0, log=None)
        with patch("live_loudness.subprocess.Popen", return_value=proc):
            self.assertNotEqual(run(args, out=output), 0)
        self.assertIn("incomplete", output.getvalue().lower())
        self.assertIn("7", output.getvalue())

    def test_intentional_stop_can_summarize_existing_readings(self):
        class Interrupting:
            def __iter__(self):
                yield FRAME + "\n"
                raise KeyboardInterrupt()
            def close(self):
                pass
        stopped = []
        proc = types.SimpleNamespace(stderr=Interrupting(), terminate=lambda: stopped.append(True), wait=lambda: -15)
        output = io.StringIO()
        args = types.SimpleNamespace(device=None, file="fixture.wav", minutes=None, every=3.0, target=-14.0, tp=-1.0, log=None)
        with patch("live_loudness.subprocess.Popen", return_value=proc):
            self.assertEqual(run(args, out=output), 0)
        self.assertEqual(stopped, [True])
        self.assertIn("Measured", output.getvalue())


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
class Recording(unittest.TestCase):
    def measure(self, volume):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "tone.wav")
            subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
                            f"sine=frequency=1000:duration=8,volume={volume}", "-ac", "2", path], check=True)
            out = io.StringIO()
            args = types.SimpleNamespace(device=None, file=path, minutes=None, every=3.0, target=-14.0, tp=-1.0, log=None)
            self.assertEqual(run(args, out=out), 0)
            return out.getvalue()

    def test_quiet_tone(self):
        # A stereo 1 kHz tone with peaks at -27.1 dBFS measures -27.1 LUFS: ffmpeg's own summary.
        text = self.measure(0.5)
        self.assertIn("Integrated -27.1 LUFS, true peak -27.1 dBTP", text)
        self.assertIn("13.1 LU under the -14 LUFS target.", text)

    def test_hot_tone(self):
        text = self.measure(11.0)
        self.assertIn("above the -1 dBTP limit", text)


if __name__ == "__main__":
    unittest.main()
