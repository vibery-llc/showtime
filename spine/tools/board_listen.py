#!/usr/bin/env python3
"""Read one bounded multichannel snapshot into memory. See board_listen.md."""
import argparse
from array import array
import concurrent.futures
import json
import math
from operator import mul
import os
from pathlib import Path
import re
import select
from statistics import median
import subprocess
import sys
import time
import wave

import mixer

CQ = {"channels": 24, "rate": 48000,
      "buses": {"click": [6], "track1": [7, 8], "track2": [15, 16], "stream": [23, 24]}}


def unique_patch_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate patch key: {key}")
        result[key] = value
    return result


def validate(patch):
    if not isinstance(patch, dict) or set(patch) != {"channels", "rate", "buses"}:
        raise ValueError("Patch must specify channels, rate and buses")
    count, rate, buses = patch["channels"], patch["rate"], patch["buses"]
    if type(count) != int or not 1 <= count <= 128 or type(rate) != int or rate not in (44100, 48000, 96000):
        raise ValueError("Expected 1–128 channels at 44100, 48000 or 96000 Hz")
    if not isinstance(buses, dict) or not buses:
        raise ValueError("Supply verified mono or stereo buses")
    used = set()
    for name, ids in buses.items():
        if (not name.strip() or not isinstance(ids, list) or len(ids) not in (1, 2)
                or any(type(i) != int or not 1 <= i <= count for i in ids)
                or len(set(ids)) != len(ids) or used.intersection(ids)):
            raise ValueError("Use unique channel numbers in range for each mono or stereo bus")
        used.update(ids)


def check_format(patch, count, rate):
    if (count, rate) != (patch["channels"], patch["rate"]):
        raise ValueError(f"Patch mismatch: input has {count} channels at {rate} Hz")


def capture(device, patch, seconds):
    if sys.platform != "darwin" or not device.strip():
        raise ValueError("Live listening requires a named macOS audio input")
    index = mixer.audio_index("ffmpeg", device)
    if index is None:
        raise ValueError("Missing or ambiguous audio device. Use live_loudness.py --list")
    cmd = ["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "avfoundation",
           "-i", ":" + index, "-c:a", "pcm_s16le", "-f", "wav", "-"]
    deadline = time.monotonic() + seconds + 5
    data = bytearray()
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        try:
            header = None
            while True:
                wait = min(3, deadline - time.monotonic())
                if wait <= 0 or not select.select([process.stdout], [], [], wait)[0]:
                    raise ValueError("Capture stalled. No current reading")
                chunk = os.read(process.stdout.fileno(), 65536)
                if not chunk:
                    raise ValueError("Capture ended early. Check device and microphone permission")
                data.extend(chunk)
                if not header:
                    header = mixer.wav_header(data)
                    if not header:
                        if len(data) > 1 << 20:
                            raise ValueError("Missing audio header")
                        continue
                    count, rate, start = header
                    check_format(patch, count, rate)
                    end = start + count * rate * seconds * 2
                if len(data) >= end:
                    break
        finally:
            process.kill()
    if mixer.audio_index("ffmpeg", device) != index:
        raise ValueError("Device list changed during capture. Recheck the exact input")
    return memoryview(data)[start:end], 2


def read_wav(path, patch, seconds):
    with wave.open(str(path), "rb") as source:
        check_format(patch, source.getnchannels(), source.getframerate())
        width = source.getsampwidth()
        if width not in (2, 3, 4):
            raise ValueError("Use a 16, 24 or 32 bit integer PCM WAV")
        frames = seconds * patch["rate"]
        data = source.readframes(frames)
        if len(data) != frames * patch["channels"] * width:
            raise ValueError("Recording shorter than requested window")
        return memoryview(data), width


def measure(raw, width, rate, count):
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-f", f"s{8*width}le",
           "-ar", str(rate), "-ac", str(count), "-i", "-",
           "-af", "astats=measure_perchannel=none:measure_overall=Peak_level+RMS_level,ebur128=peak=true",
           "-f", "null", "-"]
    result = subprocess.run(cmd, input=raw, stderr=subprocess.PIPE, timeout=12, check=True)
    log = result.stderr.decode(errors="replace")

    def metric(pattern):
        matches = re.findall(pattern + r"\s*(-?[\d.]+|-inf)", log)
        if not matches:
            raise ValueError("Missing ffmpeg astats or ebur128 reading")
        value = float(matches[-1])
        # Preserve FFmpeg precision across the -60 dBFS signal threshold.
        return value if math.isfinite(value) else None

    loudness = metric(r"\n\s*I:")
    return {"peak_dbfs": metric("Peak level dB:"), "rms_dbfs": metric("RMS level dB:"),
            "true_peak_dbtp": metric(r"\n\s*Peak:"),
            "integrated_lufs": loudness if loudness is not None and loudness > -70 else None}


def samples(raw, width):
    if width == 3:
        # Left-align signed 24-bit little-endian samples in 32 bits.
        padded = bytearray(len(raw) // 3 * 4)
        for b in range(3):
            padded[b+1::4] = raw[b::3]
        raw = padded
    values = array("h" if width == 2 else "i", raw)
    if sys.byteorder == "big":
        values.byteswap()
    return values


def stereo_shape(raw, width):
    """Signed normalized dot product and loss of (L+R)/2 vs stereo RMS."""
    pair = samples(raw, width)
    left, right = pair[::2], pair[1::2]
    ll = sum(map(mul, left, left))
    rr = sum(map(mul, right, right))
    lr = sum(map(mul, left, right))
    correlation = round(lr / math.sqrt(ll * rr), 4) if ll and rr else None
    # Use integer powers until division. Floor the power ratio at -120 dB
    # so a perfect null is representable in JSON.
    loss = None
    if ll + rr:
        ratio = (ll + rr + 2 * lr) / (2 * (ll + rr))
        loss = -10 * math.log10(max(1e-12, ratio))
    return {"correlation": correlation, "fold_down_loss_db": loss}


def pulse_timing(raw, width, rate):
    """Count separated excursions in the 10 ms peak envelope."""
    values = samples(raw, width)
    step = rate // 100
    peaks = [max(map(abs, values[i:i+step])) for i in range(0, len(values), step)]
    # Require a quiet background, with hits at least 12 dB above it,
    # within 18 dB of the strongest hit and at least -60 dBFS.
    threshold = max(4 * median(peaks), max(peaks) / 8, 2 ** (8 * values.itemsize - 1) / 1000)
    hits = []
    last = -10
    for i, peak in enumerate(peaks):
        if peak >= threshold:
            if i - last >= 6:  # Require 50 ms of quiet between hits.
                hits.append(i)
            last = i
    interval = regularity = None
    if len(hits) >= 4:
        gaps = [b - a for a, b in zip(hits, hits[1:])]
        typical = median(gaps)
        interval = typical * 10
        regularity = round(max(0, 1 - max(abs(g - typical) for g in gaps) / typical), 3)
    return {"pulse_count": len(hits), "median_interval_ms": interval, "regularity": regularity}


def report(pcm, width, patch, click_only):
    buses = patch["buses"]
    count = patch["channels"]
    rate = patch["rate"]
    frames = len(pcm) // (count * width)

    mono = {ids[0] for ids in buses.values() if len(ids) == 1}

    def channel(i):
        # Copy the requested bytes in order. Never downmix a multichannel device.
        raw = bytearray(frames * width)
        for b in range(width):
            raw[b::width] = pcm[(i-1)*width+b::count*width]
        level = measure(raw, width, rate, 1)
        return level, pulse_timing(raw, width, rate) if i in mono else {}

    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        levels, timings = zip(*pool.map(channel, range(1, count+1)))
    groups = {}
    for name, ids in buses.items():
        if len(ids) == 1:
            reading = {**levels[ids[0]-1], **timings[ids[0]-1]}
        else:
            pair = bytearray(frames*width*2)
            for side, i in enumerate(ids):
                for b in range(width):
                    pair[side*width+b::2*width] = pcm[(i-1)*width+b::count*width]
            reading = {**measure(pair, width, rate, 2), **stereo_shape(pair, width)}
        groups[name] = {"channels": ids, **reading}

    def above_floor(level):
        peak = level["peak_dbfs"]
        return peak is not None and peak >= -60

    if not any(map(above_floor, levels)):
        raise ValueError("No signal at or above -60 dBFS on any channel")
    result = {"rate": rate, "frames": frames, "buses": groups,
              "channels": [{"channel": i, **level} for i, level in enumerate(levels, 1)]}
    notes = []
    for name, reading in groups.items():
        if not above_floor(reading):
            notes.append(f"{name} below -60 dBFS peak. Check source and patch if expected")
        elif len(reading["channels"]) == 2:
            if reading["fold_down_loss_db"] >= 10:
                notes.append(f"{name} loses {reading['fold_down_loss_db']:g} dB in mono. Check for cancellation")
            for channel in reading["channels"]:
                if not above_floor(levels[channel - 1]):
                    notes.append(f"{name} channel {channel} below -60 dBFS while its partner has signal")
        if reading["true_peak_dbtp"] is not None and reading["true_peak_dbtp"] > -1:
            notes.append(f"{name} above -1 dBTP. Check headroom")
    if click_only:
        if not above_floor(groups["click"]):
            raise ValueError("Click missing. Cannot evaluate isolation")
        allowed = set(buses["click"] + buses["stream"])
        others = [i for i, value in enumerate(levels, 1) if i not in allowed and above_floor(value)]
        if others:
            raise ValueError(f"Click-only check has unexpected signal on channels {others}")
        result["click_only"] = "stream_signal_detected" if above_floor(groups["stream"]) else "stream_below_-60_dbfs"
        notes.append("Check the stream separately with known music. A silent or disconnected return cannot prove isolation")
    elif "stream" in groups:
        target = groups["stream"]["integrated_lufs"]
        if target is not None:
            result["lu_vs_stream"] = {name: round(level["integrated_lufs"] - target, 1)
                                      for name, level in groups.items() if name != "stream"
                                      and level["integrated_lufs"] is not None}
            for name, delta in result["lu_vs_stream"].items():
                if delta < -12:
                    notes.append(f"{name} is {-delta} LU below stream. Check balance in the intended mix")
    result["notes"] = notes
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--board", choices=("cq18t", "avantis"), required=True)
    parser.add_argument("--patch", type=Path)
    parser.add_argument("--seconds", type=int, choices=range(1, 9), default=5)
    parser.add_argument("--click-only", action="store_true")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--wav", type=Path)
    source.add_argument("--device")
    args = parser.parse_args()
    try:
        if args.board == "avantis" and not args.patch:
            raise ValueError("Avantis requires a verified Dante --patch")
        patch = json.loads(args.patch.read_text(), object_pairs_hook=unique_patch_keys) if args.patch else CQ
        validate(patch)
        if args.click_only and not {"click", "stream"} <= patch["buses"].keys():
            raise ValueError("Click-only check requires click and stream buses")
        if args.wav:
            data, width = read_wav(args.wav, patch, args.seconds)
        else:
            data, width = capture(args.device, patch, args.seconds)
        end = time.time()
        reading = report(data, width, patch, args.click_only)
        print(json.dumps({"board": args.board, "source": args.device or str(args.wav),
                          "live": not args.wav, "read_at": end, **reading}, allow_nan=False))
    except (OSError, ValueError, EOFError, subprocess.SubprocessError, wave.Error) as error:
        print(json.dumps({"error": str(error)}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
