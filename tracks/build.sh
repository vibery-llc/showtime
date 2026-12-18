#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
[[ -d /Applications/Xcode.app ]] && export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"
swift build -c release
app=".build/SHOWTIME Tracks.app"
mkdir -p "$app/Contents/MacOS"
cp "$(swift build -c release --show-bin-path)/Tracks" "$app/Contents/MacOS/Tracks"
cat > "$app/Contents/Info.plist" <<'PLIST'
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>Tracks</string>
<key>CFBundleIdentifier</key><string>llc.vibery.showtime.tracks</string>
<key>CFBundleName</key><string>SHOWTIME Tracks</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
</dict></plist>
PLIST
codesign --force --sign - "$app"
codesign --verify "$app"
