#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=${1:-"$PWD/build"}
mkdir -p "$out"
out=$(cd "$out" && pwd)
frameworks="${OBS_APP:-/Applications/OBS.app}/Contents/Frameworks"
test -f "$frameworks/libobs.framework/libobs"
sdk() {
    local archive="$out/$1.tar.gz"
    if [[ ! -f "$archive" ]]; then
        curl -fsSL "https://codeload.github.com/$2/tar.gz/refs/tags/$3" -o "$archive.part"
        mv "$archive.part" "$archive"
    fi
    echo "$4  $archive" | shasum -a 256 -c -
    tar xzf "$archive" -C "$out" "$5"
}
sdk libobs obsproject/obs-studio 33.0.1 9174ee0e3677c92d0d060bdce4c5d44dfee9fd3afddfb6333f098fd029b8de2b obs-studio-33.0.1/libobs
sdk simde simd-everywhere/simde v0.8.2 ed2a3268658f2f2a9b5367628a85ccd4cf9516460ed8604eed369653d49b25fb simde-0.8.2/simde
printf '#define OBS_RELEASE_CANDIDATE 0\n#define OBS_BETA 0\n' > "$out/obsconfig.h"
flags=(-fobjc-arc -mmacosx-version-min=14.0 -I"$out" -I"$out/obs-studio-33.0.1/libobs" -I"$out/simde-0.8.2"
       -F"$frameworks" -framework libobs -framework Cocoa -framework ScreenCaptureKit -framework CoreMedia -framework CoreVideo -framework CoreGraphics)
clang -Wall -Werror test-focus.c -o "$out/test-focus"
"$out/test-focus"
bundle="$out/showtime-workspace.plugin"
mkdir -p "$bundle/Contents/"{MacOS,Resources}
cp Info.plist "$bundle/Contents/"
clang -Wall -O2 -bundle Workspace.m "${flags[@]}" -Wl,-rpath,@executable_path/../Frameworks -o "$bundle/Contents/MacOS/showtime-workspace"
codesign --force --sign - --timestamp=none "$bundle"
codesign --verify --strict "$bundle"
clang smoke.m "${flags[@]}" "-Wl,-rpath,$frameworks" -o "$out/smoke"
"$out/smoke" "$bundle/Contents/MacOS/showtime-workspace" "$bundle/Contents/Resources"
clang test-frame.m "${flags[@]}" "-Wl,-rpath,$frameworks" -o "$out/test-frame"
"$out/test-frame"
