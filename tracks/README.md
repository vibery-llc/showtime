# SHOWTIME Tracks · Mac rehearsal prototype

See [Supervised USB bench check](USB-BENCH.md) for explicit hardware routing, the offline simulator and the CQ-18T return table.

## Rehearse in the browser

Open **Tracks** from the station bar and select a song from Presenter. With no set, use Local rehearsal. Choose **Load stems** and select all aligned WAVs for that song together. Include the optional `song.json` for section times, key, tempo and role assignments. Use the section menu or click a section to seek immediately. **Loop** repeats the selected section. Timing follows the file, so a song without markers loops as one section.

The player starts silent. Check the browser’s output device before enabling **Monitor**. Review the music lanes and use **Add to mix** for unassigned music. Recognized cue names and files marked `cue` stay out of the browser mix. Explicitly label cues in the manifest, as filenames alone can be ambiguous. **Stop** turns monitoring off. Files stay in this tab and must be selected again after leaving. The browser uses a 24 kHz rehearsal copy and does not send MIDI, advance Presenter or route USB channels.

### Mark sections against the waveform

1. Pause the song and click a waveform or move the position slider to a section boundary. Choose **Split here**, enter a name and fine-tune the start in seconds.
2. Choose a section in the menu and use **Edit section** to rename or move it. **Merge left** removes its start marker. The first section always starts at zero. Slide cues keep their original timestamps, so check lyric timing after moving boundaries.
3. Use **Download song.json** before replacing stems or leaving the tab. If downloads are unavailable, expand **Copy song.json manually** and save the text as plain UTF-8. Keep a backup of the existing file. If Presenter changes the song key or you replace stems, expand **Previous edits** to recover the old section file before leaving the page.
4. Put the saved file beside the aligned WAVs as `song.json`. Reopen the song to verify its sections, key, cue roles and output assignments before rehearsal.

## Silent onsite check

Use the build in this checkout. An older installed copy may play click through the main mix. From the Showtime repository root on a Mac with macOS 14+ and full Xcode, run

```sh
cd tracks
./build.sh
"./.build/SHOWTIME Tracks.app/Contents/MacOS/Tracks" --offline
```

The flag blocks device playback in the player even after switching modes. Check for **Offline · No device playback** before loading files. Leave the Mac's sound settings alone.

1. **Load demo** loads 20 seconds of original audio. Select **Split mono · offline** and **Check split**. Both L Music and R Cue should show finite peaks.
2. Mute Click and check again. R should be silent and L unchanged. Unmute and solo Click, then check for silent L. Clear solo.
3. **Save WAV…** optionally writes a new local two-channel float WAV for inspection. Use a new name such as `Split - Music L - Cue R.wav` outside the stems folder. Existing files are refused. Inspect its channels visually in a separate offline session. Do not play this file through a stereo PA or summed output.
4. Switch to **Stereo music**. Only Music contributes to the transport duration. Cue controls are disabled. The offline flag still blocks Play. To run automated tests, use `DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer swift test --disable-automatic-resolution` from this folder.

**Split mono is a file render only.** Stereo sources are downmixed with (L + R) / 2. Mono sources retain their level. Music sums left and click/guide sum right. Out-of-phase parts can cancel. Check for silent or clipping channels. The report shows digital peaks for the full song at current gain, mute and solo. It cannot detect musical alignment, embedded clicks or wiring. This is not independent multichannel routing. No interface outputs are selected or verified.

## Logic Pro and Ableton Live interchange

Use rendered audio. Tracks does not read .logicx or .als projects, tempo maps, MIDI, plug-ins, markers or arrangements.

1. Prepare a single linear arrangement per song. Print instruments, effects and any tempo changes into the audio. Make the metronome and spoken guide separate audio parts, for example `01 Keys.wav`, `02 Bass.wav`, `90 Click.wav`, `91 Guide.wav`. Do not depend on a DAW's monitoring metronome being exported. Keep cues out of every music bus, effects return and reference bounce.
2. Choose one range from the beginning of the count-in through the last decay. Include leading silence even for late entrances. Use the same sample rate (for example 48 kHz), exact frame count and start for every part. Prefer 24-bit PCM WAV, mono or stereo. PCM AIFF also works. Turn off normalization, automatic trimming and per-track tail extension. Include tails inside the common range. Leave headroom.
3. **Logic Pro** — Set the cycle locators to that range. Use File → Export → All Tracks as Audio Files, or export selected tracks. Use the cycle range, choose the same bit depth for all parts, and print the intended processing. Verify bus effects separately. See [Apple's track export guide](https://support.apple.com/guide/logicpro/export-tracks-as-audio-files-lgcpb27f70f9/mac).
4. **Ableton Live** — In Arrangement View select the common range. Use File → Export Audio/Video, check Render Start and Render Length, and choose All Individual Tracks or Selected Tracks Only. Enable PCM, disable loop rendering and normalization. Choose either group stems or their children. Exclude duplicate returns and the main bounce. See [Ableton's export guide](https://www.ableton.com/en/live-manual/12/managing-files-and-sets/#exporting-audio-and-video).
5. Reimport the prints at the same start in an isolated DAW session without time stretching. Check count-in, first downbeat and last hit against the arrangement. Check each music print for cue bleed before marking it Music. Export corrections into a new folder. Import uses temporary local copies for both playback and render. Allow disk space for all parts. Reopen the exports after any edits.
6. In Tracks, **Open stems…** (⌘O) and select just the aligned parts together. Names containing click, guide, cue, count-in, metronome or split are conservatively locked to Cue, ignoring case, punctuation and numbers. Rename false positives before import. Other names start unassigned. Explicitly assign each, including any MD or count tracks. Reimport resets the mix and assignments. Choose Split mono and repeat the silent checks. Mismatched rates or lengths block the split. Equal lengths alone cannot prove alignment.

## Playback limits

In the normal launch mode, **Stereo music** can play Music through the system device. Cue is never scheduled, including on solo or fallback. Space toggles play/pause. Stop rewinds. Mute wins over solo. Changing mode stops and resets transport. An engine configuration notification stops playback and discards the graph. No automatic cue fallback exists. Music may follow system device routing. A mislabeled stem or a click baked into Music cannot be isolated by software here.

Dedicated cue playback requires the opt-in USB bench mode. No saved assignments, setlists or booth controls. Real interface mapping, hardware changes, FOH isolation and monitoring require a separate authorized bench test.

## Music director workspace

Open **Tracks** from the Mac panel or Presenter, or choose **Window → Tracks**. The native window and optional standalone player share the same Swift package. The integrated window defaults to a silent rehearsal clock. Play, pause, seek and section changes advance the interface without audio or outgoing MIDI. The standalone player retains its original stereo default. To explicitly opt into system stereo in the integrated app, launch with `--tracks-stereo`. Never use system stereo on a live booth computer. The supervised `--usb-bench` and silent `--offline` switches take priority.

Select a song from the set folder. Stacked peaks come from each audio file on a common time axis. Dim rows indicate excluded stems. Section widths use song.json times in seconds. Click a section to start there when stopped, or queue it at the next boundary when playing. **Once** repeats the current section one time. **Loop** holds it until cancelled. A new cue replaces the previous one. Pause, seek and stop reset the cue. USB changes happen inside the render buffer. System stereo is a preview and can gap when restarting. Opening lyric markers up to two seconds early (at most half the current section) are treated as leads.

While stopped and disarmed, use the song key menu to render music in another key. Click and guide must be assigned Cue. The original files stay unchanged. Key choices apply to this load only. The independent ambient pad follows the effective key across song selections. Confirm a missing recorded key before starting the pad. Stop song leaves the pad running, Stop all cuts it. Pads are unavailable in USB and split modes.

Presenter still needs the matching song, arrangement and service key. MIDI carries slide indexes only. Check the stage chart and upcoming lyrics separately before use.

## CQ rehearsal patch in the Mac app

Open Tracks from the SHOWTIME menu. For an isolated silent session use
`open -n app/Showtime/build/SHOWTIME.app --args --tracks-only --simulate-usb`
from the repository root after building the Mac app. Select a song, expand Routing, select USB multichannel, then select the simulated CQ and choose **Apply CQ patch**.

- Music assigned to 15 in song.json stays on Track2 (15/16). For the original demo map, 02 Bass and 03 Drums move from 19 to Track2. Other assigned music starts on Track1 (7/8). Pick either pair per stem.
- Named click and metronome cues use Perc T (6). Named guides use 19/20 with the same mono mix on each leg. Check all cue assignments in the stem mixer. A stem with both names requires manual assignment.
- Use **Check silently** to render through the USB mixer in memory. Solo Guide to check for 19 and 20 alone, then turn solo off and repeat with Click for 6 alone.
- The patch follows the selected interface across songs. Manual changes are per load. Reset restores the preset. Changing device or output mode clears the preset. Existing song files stay untouched.

Silent checks cannot establish mixer sends. For supervised playback use the bench instructions and verify both cues are absent from Main LR and present on the intended monitor bus. No mixer control is sent. Check individual source levels at the desk.
