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
import mix_advice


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

    def test_six_db_boundary_at_astats_precision(self):
        def compare(left, right):
            row = {"channels": [{"channel": 1, "rms_dbfs": left}, {"channel": 2, "rms_dbfs": right}],
                   "buses": {"stream": {"channels": [1, 2], "true_peak_dbtp": -28.8}},
                   "board": "avantis", "live": False, "read_at": 100, "rate": 48000, "frames": 144000}
            return mix_advice.advise([dict(row, source=name) for name in ("a.wav", "b.wav")], -3)["notes"]

        self.assertTrue(compare(-31.8, -37.8))
        self.assertTrue(compare(-37.8, -31.8))
        self.assertEqual(compare(-31.8, -37.799999), [])

    def test_rehearsal_roles_cover_both_pairs_and_cadence(self):
        buses = {"keys": {"channels": [1, 2]}, "band": {"channels": [3, 4]},
                 "perc": {"channels": [5], "pulse_count": 8, "median_interval_ms": 790,
                          "regularity": 0.99}}
        row = {"channels": [{"channel": i, "peak_dbfs": -12} for i in range(1, 6)],
               "buses": buses, "rate": 48000, "frames": 336000}
        roles = ["music=keys", "music=band", "click=perc"]
        result = mix_advice.check_roles(row, roles, None)
        self.assertEqual([c["bus"] for c in result["channels"]], ["keys", "keys", "band", "band", "perc"])
        self.assertIn("790 ms", " ".join(result["notes"]))
        self.assertNotIn("uneven", " ".join(result["notes"]))
        buses["perc"]["regularity"] = 0
        self.assertIn("uneven", " ".join(mix_advice.check_roles(row, roles, None)["notes"]))
        with self.assertRaises(ValueError):
            mix_advice.check_roles(row, roles + ["music=keys"], None)

    def test_program_mono_loss_has_actionable_retest(self):
        row = {"channels": [{"channel": i, "peak_dbfs": -12} for i in (1, 2)],
               "buses": {"lr": {"channels": [1, 2], "correlation": -1, "fold_down_loss_db": 120}},
               "rate": 48000, "frames": 144000}
        def notes():
            return " ".join(mix_advice.check_roles(row, ["program=lr"], None)["notes"])
        self.assertIn("polarity", notes())
        row["buses"]["lr"].update(correlation=1, fold_down_loss_db=0)
        self.assertNotIn("polarity", notes())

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

    def stream(self, name, left, right):
        self.wav = self.wav.with_name(name)
        period = bytearray()
        for i in range(48):
            tone = math.sin(i * math.pi / 24)
            period.extend(struct.pack("<4h", 0, round(left * tone), 0, round(right * tone)))
        with wave.open(str(self.wav), "wb") as out:
            out.setparams((4, 2, 48000, 0, "NONE", "NONE"))
            out.writeframes(period * 3000)
        return self.read("--board", "avantis", "--patch", str(self.patch), "--seconds", "3")

    def check_roles(self, tones, *args, error=False):
        self.patch.write_text('{"channels":4,"rate":48000,"buses":{"aux":[1],"cue":[3],"lr":[2,4]}}')
        fixture(self.wav, 4, tones)
        row = self.read("--board", "avantis", "--patch", str(self.patch))
        snapshot = self.wav.with_suffix(".snapshot")
        snapshot.write_text(json.dumps(row))
        run = subprocess.run([sys.executable, "-B", mix_advice.__file__, snapshot, *args],
                             text=True, capture_output=True)
        self.assertEqual(run.returncode, int(error), run.stdout + run.stderr)
        self.assertNotIn(str(self.wav), run.stdout)
        return json.loads(run.stdout)

    def test_desktop_alongside_program_and_retest(self):
        args = ("--role-check", "desktop=aux", "--role-check", "program=lr")
        result = self.check_roles({1: 200, 2: 440, 4: 440}, *args)
        notes = " ".join(result["notes"])
        self.assertIn("competing", notes)
        self.assertIn("guide unobservable", notes)
        self.assertIn("iem unobservable", notes)
        self.assertEqual([c["channel"] for c in result["channels"]], [1, 2, 4])
        self.assertNotIn("competing", " ".join(self.check_roles({2: 440, 4: 440}, *args)["notes"]))
        self.assertNotIn("competing", " ".join(self.check_roles({1: 200}, *args)["notes"]))

    def test_cue_checks_require_exclusive_source_and_program_tap(self):
        for role in ("click", "guide"):
            args = ("--role-check", role + "=cue", "--only", role)
            self.assertIn("program", self.check_roles({3: 440}, *args, error=True)["error"])
            args += ("--role-check", "program=lr")
            for tones in ({4: 440}, {1: 200, 3: 440}):
                self.assertIn(role, self.check_roles(tones, *args, error=True)["error"])
            quiet = self.check_roles({3: 440}, *args)
            self.assertIn("cannot prove isolation", " ".join(quiet["notes"]))
            detected = self.check_roles({3: 440, 4: 440}, *args)
            self.assertIn("program signal detected", " ".join(detected["notes"]))

    def test_stream_advice_and_retest(self):
        def compare(a, b):
            files = [self.wav.with_name(name) for name in ("first.json", "second.json")]
            for path, row in zip(files, (a, b)):
                path.write_text(json.dumps(row))
            return json.loads(subprocess.check_output(
                [sys.executable, "-B", mix_advice.__file__, "--ceiling-dbtp", "-3", *files]))

        advice = compare(self.stream("a.wav", 32000, 8000), self.stream("b.wav", 30000, 7500))
        imbalance, peak = advice["notes"]
        self.assertIn("left (slot 2) at least 12.0 dB", imbalance)
        self.assertIn("2.8 dB of linear attenuation", peak)
        self.assertIn("Retest", imbalance)
        self.assertIn("Retest", peak)
        retest = compare(self.stream("c.wav", 20000, 20000), self.stream("d.wav", 19000, 19000))
        self.assertEqual(retest["notes"], [])

    def test_stream_requires_comparable_windows(self):
        a = self.stream("a.wav", 3000, 15000)
        b = self.stream("b.wav", 15000, 3000)
        self.assertEqual(mix_advice.advise([a, b], -3)["notes"], [])
        with self.assertRaisesRegex(ValueError, "0.1 dB"):
            mix_advice.advise([a, b], -3.04)
        live = dict(a, live=True, source="Desk", read_at=100)
        with self.assertRaisesRegex(ValueError, "non-overlapping"):
            mix_advice.advise([live, dict(live, read_at=102)], -3)
        self.assertTrue(mix_advice.advise([live, dict(live, read_at=103)], -3)["notes"])
        silent = self.stream("silent.wav", 0, 10000)
        self.patch.write_text('{"channels":4,"rate":48000,"buses":{"track1":[2,4]}}')
        track = self.stream("track.wav", 3000, 15000)
        other = self.stream("other.wav", 2000, 10000)
        self.assertIn("track1 right (slot 4)", mix_advice.advise([track, other], -3, "track1")["notes"][0])
        for rows in ([a], [a, a], [a, silent], [a, track], [a, dict(b, frames=48000)],
                     [a, dict(b, board="cq18t")], [a, dict(b, click_only="stream_signal_detected")]):
            with self.subTest(count=len(rows)), self.assertRaises(ValueError):
                mix_advice.advise(rows, -3)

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
