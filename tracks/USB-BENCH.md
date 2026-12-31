# Supervised USB bench check · Mac only

This build can address a USB interface directly. No assignment is saved. Neither the Mac's default device nor its sample rate is changed. Nothing configures the mixer. **Do not connect this test to a live PA or booth.** The older installed app has different behavior. Run the checkout binary from the tracks directory.

## First, no hardware playback

```sh
./build.sh
"./.build/SHOWTIME Tracks.app/Contents/MacOS/Tracks" --simulate-usb
```

Load demo, choose USB multichannel and select Simulation only. Assign the three Music stems to a common stereo pair and Click to a distinct mono number. Try separate pairs for individual music parts. Check silently should list only those outputs carrying nonzero samples. Solo Click and check again. Only its output should remain. Deliberately overlap it with Music to see the rejection. This tests the renderer, not any physical connection. For read-only hardware discovery instead, use `--offline` and leave the device unassigned. Both flags disable all playback.

## Record the routing with the operator before arming

**The old attenuation is gone. The same slider position can now be 40 dB louder.** USB sums each channel at its selected gains, then hard-clamps samples at −5 dBFS. This is a sample ceiling, not a true-peak limiter or a safe listening level. Reduce the mix below the ceiling to avoid distortion.

Read the actual mixer first. Use [Allen & Heath's downstream table](https://support.allen-heath.com/hc/en-gb/articles/31464715078929-CQ-USB-B-Routing) for the CQ-18T only. Outputs 1–16 correspond to numbered input strips, 17/18 to ST1, 19/20 to USB, 21/22 are unavailable, and 23/24 to BT over USB. Custom routes reserve 15/16 for music. The CQ rehearsal patch sends click to 6 and copies the mono guide to 19 and 20. This table says nothing about active sources, links, levels or sends. Other supported interfaces show numbers only.

| Signal | USB output(s) chosen onsite | Actual return and source | Verified destination |
|---|---|---|---|
| Music L/R | Unassigned | Check both strips and pan | Isolated test mix |
| Click | Unassigned | Check mono strip and any links | Monitor only |
| Guide if present | Unassigned | Same cue destination or another mono strip | Monitor only |

1. Have the operator confirm USB-B multichannel mode, matching rate, source on every selected return and no other app feeding those channels. Check patching, stereo links, groups, sends, FX and recording feeds. Cue must be excluded from Main LR and all public mixes. Leave amps and speakers disconnected, headphones off and output levels down. If any destination is unknown, stop here.
2. Only when supervised and authorized, start a fresh process from this checkout with `"./.build/SHOWTIME Tracks.app/Contents/MacOS/Tracks" --usb-bench`. This flag enables USB arming and disables system stereo playback. A saved song can restore outputs for a named interface. Check every assignment against the physical device. Load the 48 kHz demo, select the intended interface and assign only the verified USB numbers. The demo has a click but no spoken guide. Use an isolated guide print for that check. Review every source, including embedded clicks, before labeling Music.
3. Check silently first. Solo one Music stem, keep all other stems muted and start with its slider low. The supervised operator alone should confirm **Arm USB**, wait for **USB armed**, then press **Play**. Stop cancels queued playback and returns to the beginning. The same device can prepare again automatically. Use **Stop USB output** to cancel preparation and end the session. Arming alone never starts audio. Downstream gain is unknown. Check return meters first. Stop. Use separate left-only and right-only test material for stereo polarity and side checks. The mono demo is identical on both sides.
4. With speakers still disconnected, repeat with only Click, then Guide. Check that the intended return shows signal, Music returns stay dark and Main LR and all unintended buses stay dark. Stop immediately on any unexpected meter. Do not compensate for absent signal by blindly raising gain. After verifying isolation, the operator can decide whether to monitor quietly. Record actual channel numbers, meter results and exceptions before any further use.
5. Press **Stop USB output** and verify the device is disarmed. In a separate isolated test, verify loss of the selected device stops transport and never resumes automatically. Recheck all routes after reconnect. Do not unplug equipment in use.

## Limits

Supported USB devices expose one packed interleaved Float32 output stream with 3–64 channels and matching physical and virtual channel counts and rates. No aggregate, mono, stereo, format conversion or fallback. Music uses adjacent odd/even pairs, Cue uses mono (stereo cues fold to the average). Same-role stems can share an output. Every stem needs an explicit assignment, including muted parts. Music and Cue may never share a channel. Use aligned prints at the device's existing rate. Shorter stems end in silence. Preload is bounded at 512 MiB total and 128 MiB per decoded stereo stem. Large songs may take time to prepare.

A single callback advances all stems. After **Arm USB**, the same verified device can prepare again after Stop, pause, seek, a routing change or a song change. Seeking while playing can resume playback. Stop, pause and routing or song changes cancel a pending Play request. Use **Stop USB output** before changing the physical setup. A different device requires fresh confirmation even if it has the same name. Changing mode, deselecting the device or losing it ends the session. Device loss, invalid buffers, a configuration fault or a callback gap over one second requires a fresh check. A disconnected or changed device must be selected again. A silent check disarms. Software cannot detect a mixer-side downmix, a misassigned source or a click baked into Music. Physical isolation is unverified until the operator completes the checks.

## Reading HAL diagnostics

In USB multichannel mode, open **HAL diagnostics**. Arming starts a new measurement history. Check silently uses a separate simulation. It cannot populate the HAL counters or confirm delivery. Stop freezes the last run, with its own device ID, UID, stream and timestamp. Reopening a frozen report does not describe the current route.

- **Callbacks** counts observed output buffers including startup silence and rejected callbacks. **Rendered frames** counts source frames advanced during this run, excluding seek offset and tail padding. A running label alone does not establish either.
- A valid callback reports one interleaved Float32 buffer. Compare the callback device ID, channel count, frame count and bytes against the selected stream. Rejected layouts show no valid levels.
- Latest peak and RMS are measured at the end of buffer processing. Run peak and RMS include all valid returned frames, including zero padding and silent startup buffers. RMS uses a full-scale sample amplitude of 1 as reference. The display samples snapshots about five times a second. Short peaks are retained in the run column.
- A clock gap over a second or a progress timeout stops playback. A layout, device or rendering fault also requires rechecking the route. Never increase gain to troubleshoot a missing callback.
- The last software buffer is the limit of this observation. Even with counts advancing and nonzero levels, USB transmission, mixer input selection, meters and physical output isolation remain unverified.

For an offline reference, exact 4% Keys gain in the 48 kHz demo with only Keys soloed yields −48.20 dBFS peak and −59.90 dBFS RMS over 20 seconds on both assigned channels. The slider displays rounded percentages. This is a measurement, not a suggested live level.
