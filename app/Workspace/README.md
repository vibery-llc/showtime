# SHOWTIME Workspace for OBS

Experimental video-only input for macOS 14+ with OBS 33.0.1. This module runs
inside OBS. It needs no SHOWTIME server, websocket password or audio device.
Approvals exist only for the lifetime of one source instance.

## Build and try off air

With Xcode and OBS in /Applications, run `./build.sh`. This downloads
checksum-pinned OBS and SIMDe headers, runs the focus tests, ad-hoc signs
the bundle and loads it in an isolated libobs smoke test. The smoke test does
not run a graphics context or capture a window. Use a dedicated build directory.

1. Quit OBS when convenient. Copy `build/showtime-workspace.plugin` to
   `~/Library/Application Support/obs-studio/plugins/`. To remove, quit OBS
   and remove just that bundle. This is a local developer build.
2. Use a new, empty test scene. Add **SHOWTIME Workspace**. Give OBS macOS
   Screen Recording access if needed. Start with a blank background and no
   display capture underneath. Blanking the source reveals lower layers.
3. In Properties, approve one visible Ghostty window. Repeat for a dedicated
   Chrome report window. Click each in turn and hold focus for about 0.4 s.
   A different Chrome window or another app should leave the previous feed live.
   Check the actual Program view. Studio Mode may share sources across scenes.
4. Click **Blank and forget both windows** before sensitive work. Check that
   both feeds disappear and switching focus cannot bring either back.
   Closing Properties or switching scenes does not revoke approval.

**Every tab, navigation, terminal pane and update within an approved window
can appear**, even in the background. Use only sanitized windows. This is
window capture, without tab, domain or content filtering. Both approved streams
may run while hidden. A stopped stream loses approval. Reset and reapprove
if a window closes, changes Space or capture fails. No desktop fallback.
Focus detection samples the front app every 100 ms and holds if a panel covers its normal window.
Test dialogs, Spaces, window resizing and close/reopen before public use.

## Legibility check

Try a single maximized terminal pane with 22 pt type and a wide work window.
For a 1920 × 1080 canvas, fit Workspace into 1600 × 900 at (0, 90).
Place a separate 304 × 171 camera at (1616, 90). Avoid a tall title card.
Check at 720p before recording. Source video is 1920 × 1080 up to 30 fps.
Camera and microphone remain independent OBS inputs.

Chrome may add a separate 66 × 20 title-bar control window. The selector
recognizes the two observed layouts, at (10, 13) for tabbed windows and
(6, 6) for popups. Other layouts may prevent switching. Other apps or agents
can open tabs in an approved window. Prefer a dedicated standalone report.
