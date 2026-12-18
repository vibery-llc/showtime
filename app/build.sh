#!/bin/bash
# Build Booth.app (arm64, macOS 14+) into ./build/Booth.app, ad-hoc signed.
# Needs Xcode or the Command Line Tools on the build Mac; the Camera Mac only runs the app.
set -euo pipefail
cd "$(dirname "$0")"
[[ -d /Applications/Xcode.app ]] && export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"
swift build -c release --arch arm64
BIN="$(swift build -c release --arch arm64 --show-bin-path)/BoothApp"
APP=build/Booth.app
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS"
cp "$BIN" "$APP/Contents/MacOS/BoothApp"
cp Info.plist "$APP/Contents/Info.plist"
codesign --force --sign - --timestamp=none "$APP"
codesign --verify "$APP"
echo "built $(pwd)/$APP"
