#!/bin/bash
# SHOWTIME home demo: one double-click brings up Tracks, OBS and SHOWTIME, wired together.
# Walkthrough: tracks/DemoSet/DEMO.md. Safe to run again; every step skips what is already done.
set -uo pipefail
repo="$(cd "$(dirname "$0")/../.." && pwd)"
set_dir="${SHOWTIME_DEMO_SET:-$HOME/Music/SHOWTIME Demo Set}"
tracks_app="$repo/tracks/.build/SHOWTIME Tracks.app"
showtime_app="$repo/app/Showtime/build/SHOWTIME.app"
say() { printf '\n▸ %s\n' "$*"; }

say "Spine"
if curl -s -m 3 http://127.0.0.1:8770/api/ping >/dev/null; then echo "  running on 8770"
else echo "  The spine is not answering on 8770. Start it with: launchctl kickstart gui/$(id -u)/org.streamerkit.spine"; exit 1; fi

say "Demo songs"
if [[ -f "$set_dir/2 Amazing Grace/song.json" ]]; then echo "  $set_dir"
else swift "$repo/tracks/DemoSet/make-demo-set.swift" "$set_dir" || exit 1; fi

say "SHOWTIME Tracks"
if [[ ! -x "$tracks_app/Contents/MacOS/Tracks" ]]; then (cd "$repo/tracks" && ./build.sh) || exit 1; fi
if pgrep -f "SHOWTIME Tracks.app/Contents/MacOS/Tracks" >/dev/null; then echo "  already open"
else open -n "$tracks_app" --args --usb-bench --set "$set_dir"; echo "  opened with the demo set (USB to the CQ18T)"; fi

say "Presenter songs and MIDI"
sleep 2
python3 -I "$repo/tracks/DemoSet/seed-presenter.py" "$set_dir"
REPO="$repo" python3 -I - <<'PY'
import json, pathlib, urllib.request, os
token = json.loads(pathlib.Path(os.environ["REPO"] + "/spine/obs/pages/media/remote.json").read_text())["token"]
state = json.load(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8770/api/presenter", headers={"X-Kit-Token": token}), timeout=5))
ins = state["midi"]["inputs"]
print("  presenter hears SHOWTIME Tracks" if "SHOWTIME Tracks" in ins else
      "  The presenter can't see SHOWTIME Tracks yet (MIDI inputs: %s). The spine needs the late-MIDI-port fix\n"
      "  (issue 31) and one restart: launchctl kickstart -k gui/%d/org.streamerkit.spine" % (", ".join(ins), os.getuid()))
PY

say "OBS"
if ! pgrep -x obs >/dev/null; then open -a OBS; echo "  opening…"; fi
for _ in $(seq 1 30); do nc -z 127.0.0.1 4455 2>/dev/null && break; sleep 1; done
python3 -I "$repo/tracks/DemoSet/obs-demo-scene.py" || echo "  OBS scene not made (is OBS's WebSocket server on?)"

say "SHOWTIME"
open "$showtime_app" && echo "  SHOWTIME.app opened; open the Presenter from Window → Presenter"

say "Ready. Follow tracks/DemoSet/DEMO.md"
open "$repo/tracks/DemoSet/DEMO.md"
