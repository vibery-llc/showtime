#!/usr/bin/env python3
"""live_loudness — measure the stream mix or a recording, without altering it.

It listens to one audio input on this Mac (the one that carries the stream mix) and prints a
line every few seconds: momentary and short-term loudness, integrated loudness since it started,
true peak and loudness range, and how far the integrated reading is from the target. It stops
after --minutes, or on Ctrl-C, and prints a summary.

It only listens. It changes nothing in OBS, on the console or in the audio routing.

Use integrated loudness over a full song, segment or service for longer-term comparison
with a configurable reference target. Short-term and momentary readings guide mixing.
The default -14 LUFS and -1 dBTP are reference values, not requirements for every destination.

Usage:
  live_loudness.py --list                         # the audio inputs this Mac has
  live_loudness.py "Your Audio Device"                   # listen to an input until Ctrl-C
  live_loudness.py "Your Audio Device" --minutes 10      # listen for 10 minutes
  live_loudness.py --file service.m4a             # measure a recording instead
Options: --every S (seconds between lines, default 3), --target N (default -14 LUFS),
--tp N (highest true peak, default -1 dBTP), --log PATH (append every reading as CSV).
The input name must match the list exactly, trailing spaces included.
"""
import argparse
import re
import shutil
import subprocess
import sys
import time

LINE = re.compile(r"t:\s*(?P<t>[\d.]+)\s+TARGET:.*?M:\s*(?P<m>-?[\d.]+|-inf|nan)\s+S:\s*(?P<s>-?[\d.]+|-inf|nan)"
                  r"\s+I:\s*(?P<i>-?[\d.]+|-inf|nan) LUFS\s+LRA:\s*(?P<lra>-?[\d.]+|nan) LU"
)
PEAK_TOKEN = r"(?:[+-]?(?:[0-9]+(?:\.[0-9]+)?|inf)|nan)"
TRUE_PEAK = re.compile(r"(?<!F)\bTPK:\s*(?P<values>" + PEAK_TOKEN + r"(?:\s+" + PEAK_TOKEN + r")*)", re.I)
# The summary ffmpeg prints when it stops. Its numbers are the ones the final lines use.
SUMMARY = {"i": re.compile(r"^\s+I:\s+(-?[\d.]+|-inf) LUFS"), "lra": re.compile(r"^\s+LRA:\s+(-?[\d.]+) LU"),
           "tpk": re.compile(r"^\s+Peak:\s+(-?[\d.]+|-inf) dBFS")}
SILENT = -60.0        # momentary loudness below this is no sound reaching the input
SILENT_SECONDS = 10   # how long before the line says so


def number(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return None if value != value or value in (float("inf"), float("-inf")) or value <= -70 else value


def parse(line):
    """One ebur128 frame line as a dict of numbers (None where ffmpeg has no reading yet), or None."""
    found = LINE.search(line)
    if not found:
        return None
    reading = {key: number(found.group(key)) for key in ("m", "s", "i", "lra")}
    peak = TRUE_PEAK.search(line)
    peaks = [number(v) for v in peak.group("values").split()] if peak else []
    reading["tpk"] = max((v for v in peaks if v is not None), default=None)
    reading["t"] = float(found.group("t"))
    return reading


def fmt(value, unit=""):
    return "  —  " if value is None else f"{value:5.1f}{unit}"


def verdict(i, tpk, target, max_tp):
    """One plain sentence on the integrated reading and the peak against the targets."""
    if i is None:
        return "No loudness reading yet: nothing loud enough has reached the input."
    gap = i - target
    parts = [f"{abs(gap):.1f} LU {'under' if gap < 0 else 'over'} the {target:g} LUFS target" if abs(gap) >= 1
             else f"within 1 LU of the {target:g} LUFS target"]
    if tpk is not None and tpk > max_tp:
        parts.append(f"peaks reach {tpk:+.1f} dBTP, above the {max_tp:g} dBTP limit")
    return "; ".join(parts) + "."


def command(device=None, path=None, minutes=None):
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-nostats"]
    if path:
        cmd += ["-i", path]
    else:
        cmd += ["-f", "avfoundation", "-i", ":" + device]
    if minutes:
        cmd += ["-t", str(int(minutes * 60))]
    return cmd + ["-vn", "-af", "ebur128=peak=true", "-f", "null", "-"]


def list_inputs():
    out = subprocess.run(["ffmpeg", "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
                         capture_output=True, text=True).stderr
    names = re.findall(r"\[(\d+)\] (.*)$", out.split("audio devices:")[-1], re.M) if "audio devices:" in out else []
    for index, name in names:
        print(f'  [{index}] "{name}"')
    return 0 if names else 1


def run(args, out=sys.stdout):
    proc = subprocess.Popen(command(args.device, args.file, args.minutes), stderr=subprocess.PIPE, text=True, bufsize=1)
    log = open(args.log, "a") if args.log else None
    shown, quiet_since, latest = -args.every, None, None
    interrupted = False
    try:
        for line in proc.stderr:
            reading = parse(line)
            for key, pattern in SUMMARY.items():
                found = pattern.match(line)
                if found and latest is not None:
                    latest[key] = number(found.group(1))
            if reading is None:
                if "Input/output error" in line or "No such" in line:
                    print(line.strip(), file=out)
                continue
            latest = reading
            if log:
                log.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')},{reading['t']},{reading['m']},{reading['s']},{reading['i']},{reading['lra']},{reading['tpk']}\n")
            quiet_since = (quiet_since if quiet_since is not None else reading["t"]) if (reading["m"] if reading["m"] is not None else -99) < SILENT else None
            if args.file or reading["t"] - shown < args.every:
                continue
            shown = reading["t"]
            note = ""
            if quiet_since is not None and reading["t"] - quiet_since >= SILENT_SECONDS:
                note = "  no sound reaching this input"
            elif reading["i"] is not None:
                note = f"  {reading['i'] - args.target:+.1f} LU from target"
            print(f"{time.strftime('%H:%M:%S')}  now {fmt(reading['m'])}  3s {fmt(reading['s'])}  "
                  f"whole {fmt(reading['i'], ' LUFS')}  peak {fmt(reading['tpk'], ' dBTP')}  range {fmt(reading['lra'], ' LU')}{note}",
                  file=out, flush=True)
    except KeyboardInterrupt:
        interrupted = True
        proc.terminate()
    finally:
        exit_code = proc.wait()
        proc.stderr.close()
        if log:
            log.close()
    if exit_code != 0 and not interrupted:
        print(f"Measurement incomplete: ffmpeg exited with status {exit_code}. Any recorded values are partial.", file=out)
        return 1
    if latest is None:
        print("ffmpeg gave no loudness readings. Check the input name with --list.", file=out)
        return 1
    print(f"\nMeasured {latest['t'] / 60:.1f} min. Integrated {fmt(latest['i'], ' LUFS').strip()}, "
          f"true peak {fmt(latest['tpk'], ' dBTP').strip()}, loudness range {fmt(latest['lra'], ' LU').strip()}.", file=out)
    print(verdict(latest["i"], latest["tpk"], args.target, args.tp), file=out)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Live loudness of one audio input, or of a recording.")
    ap.add_argument("device", nargs="?")
    ap.add_argument("--file")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--minutes", type=float)
    ap.add_argument("--every", type=float, default=3.0)
    ap.add_argument("--target", type=float, default=-14.0)
    ap.add_argument("--tp", type=float, default=-1.0)
    ap.add_argument("--log")
    args = ap.parse_args(argv)
    if not shutil.which("ffmpeg"):
        print("ffmpeg is not installed (brew install ffmpeg).", file=sys.stderr)
        return 3
    if args.list or not (args.device or args.file):
        return list_inputs()
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
