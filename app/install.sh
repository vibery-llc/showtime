#!/bin/bash
# Install Booth.app on this Mac (the Camera Mac) and keep it running in the menu bar.
# Run from a copy of this app/ folder after ./build.sh on the build Mac.
#   ./install.sh            install or update
#   HUB_URL=https://hub.example.org ./install.sh   also set the Team Hub the menu links to
#   ./install.sh --uninstall
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
L=gg.vibery.showtime.booth-menubar
DEST_APP="$HOME/Applications/Booth.app"
PLIST="$HOME/Library/LaunchAgents/$L.plist"
launchctl bootout "gui/$UID/$L" 2>/dev/null || true
# Earlier installs used another label; stop and remove any such agent so two copies never run.
for old in "$HOME"/Library/LaunchAgents/*.booth-menubar.plist; do
  [[ -e "$old" && "$(basename "$old" .plist)" != "$L" ]] || continue
  launchctl bootout "gui/$UID/$(basename "$old" .plist)" 2>/dev/null || true
  rm -f "$old"
done
if [[ "${1:-}" == "--uninstall" ]]; then rm -f "$PLIST"; rm -rf "$DEST_APP"; echo "uninstalled"; exit 0; fi
[[ -d "$HERE/build/Booth.app" ]] || { echo "error: $HERE/build/Booth.app not found (run build.sh on the build Mac and copy it here)" >&2; exit 1; }
mkdir -p "$HOME/Applications" "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
rm -rf "$DEST_APP"
cp -R "$HERE/build/Booth.app" "$DEST_APP"
xattr -dr com.apple.quarantine "$DEST_APP" 2>/dev/null || true
sed -e "s|__APP__|$DEST_APP|g" -e "s|__HOME__|$HOME|g" "$HERE/launchd/$L.plist" > "$PLIST"
[[ -n "${HUB_URL:-}" ]] && defaults write gg.vibery.showtime.booth HubURL "$HUB_URL"
launchctl bootstrap "gui/$UID" "$PLIST"
echo "Booth is in the menu bar (launchd $L; log ~/Library/Logs/booth-menubar.log)"
