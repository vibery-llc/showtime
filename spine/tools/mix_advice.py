#!/usr/bin/env python3
"""Check roles or compare stereo buses in local board_listen JSON. See board_listen.md."""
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


def snapshot_patch(row):
    channels = row["channels"]
    buses = {name: bus["channels"] for name, bus in row["buses"].items()}
    patch = {"channels": len(channels), "rate": row["rate"], "buses": buses}
    validate(patch)
    if [ch["channel"] for ch in channels] != list(range(1, len(channels)+1)):
        raise ValueError("Channel order changed")
    return patch


def character_notes(role, name, bus):
    """Interpret only evidence present at this tap. Older snapshots have no waveform fields."""
    if len(bus["channels"]) == 2:
        loss = level(bus.get("fold_down_loss_db"))
        if loss is not None and loss >= 10:
            yield (f"{role} {name} loses {loss:.1f} dB in mono. Compare stereo with a mono sum "
                   "off-air and check polarity and timing on each leg before adjusting gain.")
    elif role == "click":
        interval = level(bus.get("median_interval_ms"))
        regularity = level(bus.get("regularity"))
        count = bus.get("pulse_count")
        if type(count) == int and count >= 4 and interval and interval > 0 and regularity is not None:
            yield (f"Detected {count} pulses on {name}, median spacing {interval:.0f} ms "
                   f"(regularity {regularity:.2f}). Compare spacing to the planned subdivision "
                   "in an isolated passage. Pulse timing cannot identify the sound or the beat.")
            if regularity < 0.8:
                yield ("Pulse spacing is uneven. Check the arrangement for intentional rests or tempo changes, "
                       "then retest a steady section for missing or extra hits.")
        else:
            yield f"No reliable pulse timing on {name}. Retest with several isolated clicks."


def check_roles(row, assignments, only):
    patch = snapshot_patch(row)
    frames, rate = row["frames"], patch["rate"]
    if ("error" in row or type(frames) != int or frames % rate or not 1 <= frames // rate <= 8):
        raise ValueError("Expected a successful 1–8 second snapshot")
    by_bus = {}
    for assignment in assignments:
        role, _, name = assignment.partition("=")
        if (role not in ("program", "music", "click", "guide", "desktop", "iem")
                or (role != "music" and role in by_bus.values()) or name in by_bus
                or not name or name not in patch["buses"]):
            raise ValueError("Use distinct existing buses. Only music may repeat")
        by_bus[name] = role
    if "click_only" in row and (only != "click" or by_bus.get("click") != "click"
                                or by_bus.get("stream") != "program"):
        raise ValueError("Click-only snapshot requires --only click, click=click and program=stream")

    slots = {role: patch["buses"][name] for name, role in by_bus.items() if role != "music"}
    active = {ch["channel"] for ch in row["channels"]
              if level(ch["peak_dbfs"]) is not None and ch["peak_dbfs"] >= -60}
    if not active:
        raise ValueError("No signal at or above -60 dBFS on any channel")
    notes, channels = [], []
    for name, role in by_bus.items():
        ids = patch["buses"][name]
        for i in ids:
            peak = row["channels"][i-1]["peak_dbfs"]
            channels.append({"role": role, "bus": name, "channel": i,
                             "peak_dbfs": peak, "active": i in active})
            if i not in active:
                notes.append(f"{role} slot {i} below -60 dBFS peak. Retest with a known source and verify the tap.")
        bus = row["buses"][name]
        if active.issuperset(ids):
            notes.extend(character_notes(role, name, bus))
        if role in ("program", "music") and len(ids) == 2 and active.issuperset(ids):
            notes.append(f"Compare {role} balance and peaks over separate windows using --bus {name} "
                         "and your own --ceiling-dbtp.")
    for role in ("program", "click", "guide", "iem", "desktop"):
        if role not in slots:
            notes.append(f"{role} unobservable. Supply a verified tap to check it.")

    program = active.intersection(slots.get("program", []))
    if "iem" in slots:
        notes.append("Listen to the verified in-ear return. A meter cannot establish cue balance or listening safety.")
    if not only:
        for role in ("click", "guide"):
            if active.intersection(slots.get(role, [])):
                notes.append(f"Retest off-air with {role} alone and a verified program return using --only {role}.")
    if only:
        if "program" not in slots or not active.intersection(slots.get(only, [])):
            raise ValueError(f"Supply a program tap and an active {only} source for isolation")
        others = active.difference(slots[only], slots["program"])
        if others:
            raise ValueError(f"Unexpected signal on slots {sorted(others)}. Retest with {only} alone")
        finding = "program signal detected" if program else "program below -60 dBFS peak"
        notes.append(f"{only} alone: {finding}. Check routing and ambient bleed. A silent return cannot prove "
                     "isolation. Verify program with music before and after the off-air retest.")
    elif program and active.intersection(slots.get("desktop", [])):
        notes.append("Desktop active alongside program. Possible competing source. Overlap does not prove "
                     "leakage. Retest off-air with desktop muted and compare the same program passage.")
    return {"channels": channels, "notes": notes}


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
        patch = snapshot_patch(row)
        buses = patch["buses"]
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
    parser.add_argument("--bus", help="Ordered stereo bus (default stream)")
    parser.add_argument("--ceiling-dbtp", type=float)
    parser.add_argument("--role-check", action="append", metavar="ROLE=BUS",
                        help="Map program, music, click, guide, desktop or iem. Repeat for each role")
    parser.add_argument("--only", choices=("click", "guide"), help="Off-air isolation check")
    parser.add_argument("snapshots", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        rows = [json.loads(path.read_text(), object_pairs_hook=unique_patch_keys) for path in args.snapshots]
        if args.role_check:
            if len(rows) != 1 or args.bus is not None or args.ceiling_dbtp is not None:
                raise ValueError("Role checks use one snapshot without --bus or --ceiling-dbtp")
            result = check_roles(rows[0], args.role_check, args.only)
        else:
            if args.only or args.ceiling_dbtp is None:
                raise ValueError("Supply --ceiling-dbtp for comparison or --role-check to check roles")
            result = advise(rows, args.ceiling_dbtp, args.bus if args.bus is not None else "stream")
        print(json.dumps(result))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
        print(json.dumps({"error": str(error)}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
