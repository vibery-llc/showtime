#!/usr/bin/env python3
"""Compare local board_listen JSON snapshots of the same stereo bus. See board_listen.md."""
import argparse
import json
import math
from pathlib import Path
import sys

from board_listen import unique_patch_keys, validate


def level(value):
    if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
        raise ValueError("Expected a finite level or null")
    return value


def advise(rows, ceiling, name="stream"):
    if not math.isfinite(ceiling) or ceiling > 0 or round(ceiling, 1) != ceiling:
        raise ValueError("Specify a ceiling at or below 0 dBTP in 0.1 dB steps")
    if len(rows) < 2:
        raise ValueError("Supply at least two independent windows")
    first = None
    seen = set()
    peaks, differences = [], []
    for row in rows:
        channels = row["channels"]
        rate, frames = row["rate"], row["frames"]
        buses = {name: bus["channels"] for name, bus in row["buses"].items()}
        patch = {"channels": len(channels), "rate": rate, "buses": buses}
        validate(patch)
        if ("error" in row or "click_only" in row or len(buses.get(name, [])) != 2
                or type(frames) != int or frames % rate or not 3 <= frames // rate <= 8):
            raise ValueError("Expected successful 3–8 second stereo bus program windows")
        live, source, end = row["live"], row["source"], row["read_at"]
        if type(live) != bool or not isinstance(source, str) or not source.strip() or level(end) is None:
            raise ValueError("Missing snapshot provenance")
        identity = (row["board"], patch, live, source if live else None)
        if first is None:
            first = identity
        elif identity != first:
            raise ValueError("Board, live input or patch changed")
        key = end if live else source
        if key in seen or (live and seen and end - max(seen) < frames / rate):
            raise ValueError("Use separate WAVs or consecutive non-overlapping live windows in order")
        seen.add(key)
        left, right = buses[name]
        if [ch["channel"] for ch in channels] != list(range(1, len(channels)+1)):
            raise ValueError("Channel order changed")
        left_rms, right_rms = (level(channels[i-1]["rms_dbfs"]) for i in (left, right))
        peak = level(row["buses"][name]["true_peak_dbtp"])
        if left_rms is None or right_rms is None or min(left_rms, right_rms) < -60 or peak is None:
            raise ValueError("Insufficient stereo signal. Verify both sides with known program and retest")
        # Match astats precision so e.g. -31.8 minus -37.8 reaches exactly 6 dB.
        differences.append(round(left_rms - right_rms, 6))
        peaks.append(peak)

    notes = []
    if min(differences) >= 6 or max(differences) <= -6:
        side, channel = ("left", left) if differences[0] > 0 else ("right", right)
        gap = min(map(abs, differences))
        notes.append(f"{name} {side} (slot {channel}) at least {gap:.1f} dB higher RMS in every window. "
                     "Check intentional panning and routing. Retest off-air with identical audio on both "
                     "sides and compare RMS for near equality.")
    excess = round(max(peaks) - ceiling, 1)
    if excess > 0:
        notes.append(f"{name} reached {max(peaks):.1f} dBTP. An estimated {excess:.1f} dB of linear attenuation "
                     f"would bring this peak to {ceiling:.1f} dBTP. Check the tap and upstream clipping. "
                     "Retest the loudest passage off-air and verify every peak stays at or below the ceiling.")
    return {"windows": len(rows), "notes": notes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bus", default="stream", help="Ordered stereo bus (default stream)")
    parser.add_argument("--ceiling-dbtp", type=float, required=True)
    parser.add_argument("snapshots", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        rows = [json.loads(path.read_text(), object_pairs_hook=unique_patch_keys) for path in args.snapshots]
        print(json.dumps(advise(rows, args.ceiling_dbtp, args.bus)))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
        print(json.dumps({"error": str(error)}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
