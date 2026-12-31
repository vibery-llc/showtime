#!/bin/bash
# Build SHOWTIME.app (arm64 by default, macOS 14+) into ./build/SHOWTIME.app, ad-hoc signed.
# Needs Xcode or the Command Line Tools. Run: app/Showtime/build.sh, then open app/Showtime/build/SHOWTIME.app
set -euo pipefail
cd "$(dirname "$0")"
[[ -d /Applications/Xcode.app ]] && export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"
swift build -c release --arch "${ARCH:-arm64}"
BIN="$(swift build -c release --arch "${ARCH:-arm64}" --show-bin-path)/Showtime"
APP=build/SHOWTIME.app
if [[ "${ARCH:-arm64}" == x86_64 ]]; then APP=build/lighting/SHOWTIME.app; fi
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS"
cp "$BIN" "$APP/Contents/MacOS/Showtime"
cp Info.plist "$APP/Contents/Info.plist"
# Include the listener and its transitive imports without a checkout or a running spine.
LISTENER="$APP/Contents/Resources/Listener"
mkdir -p "$LISTENER"
cp ../../spine/tools/{board_listen,mixer,follow,remote,rundown,presentations,show}.py "$LISTENER/"
codesign --force --sign - --timestamp=none "$APP"
codesign --verify "$APP"
echo "built $(pwd)/$APP"
