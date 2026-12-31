# Listen to a board without changing the mix

Run from `spine/` with Python 3.12+ and ffmpeg (astats and ebur128). An agent can run the same commands and read one JSON object per invocation. Allow microphone access to the terminal only when using live input. The listener reads audio into memory, closes its capture, then measures each channel. It sends no controls, plays no sound, and writes no recordings.

## Standalone Mac app

Choose **Open Mix Check** from the SHOWTIME menu bar or Mac settings. To run only this window without starting the service panel, build from the repository root with `bash app/Showtime/build.sh`, then run `open -n app/Showtime/build/SHOWTIME.app --args --mix-check`. The signed bundle includes the listener scripts. Install Python 3.12+ and ffmpeg in the usual Homebrew bin directory on that Mac.

- Start in **WAV file** with a 16, 24 or 32-bit integer PCM export. Load a matching JSON patch if the file differs from the rehearsal map. Analysis covers the first 1–8 seconds. A stereo recording measures only the printed mix.
- For **Live input**, confirm the physical tap and select a uniquely named device. Verify the patch against the operator's receive list before measuring. The app checks format and slot ranges. A valid file with the wrong labels can still misidentify signals. Microphone permission is required for live checks.
- At an Avantis rehearsal, use the existing Dante receiver. Record the rate, channel count, slot numbers and pre/post-fader and FX tap points locally. Select **Avantis**, choose the matching JSON and compare a quiet window with an identified channel active during soundcheck. Compare its onset and side with the desk meters and repeat for the program pair. Leave any unavailable taps unverified. Do not repatch the console or subscriptions.
- Read the snapshot timestamp, peak, true peak and integrated loudness for each mapped bus. A dash means the measure is unavailable. A short reading cannot establish whole-service loudness, rule out distortion upstream or prove in-ear isolation. The window does not play audio, move faders or operate OBS.

## CQ-18T over USB

```sh
python3 tools/live_loudness.py --list
python3 tools/board_listen.py --board cq18t --device 'CQ18T - Audio' --seconds 5
```

The included **rehearsal patch** expects 24 channels at 48 kHz. Check the mixer and override with `--patch` if your desk differs. Numbers are one-based channels arriving at the Mac.

| JSON bus | Input slots | Rehearsal meaning |
| --- | --- | --- |
| click | 6 | Mono percussion click |
| track1 | 7, 8 | First music pair |
| track2 | 15, 16 | Second music pair |
| stream | 23, 24 | Main LR tap feeding the stream application |

The desk's USB sends determine what the listener can hear. In this patch 19/20 return Out 1/2 to the computer. Sending audio *to* the desk on 19/20 goes to its stereo USB input. A guide has no assigned capture slot. Out 5/6 is absent, so a click on 6 proves input signal only. Confirm monitor balance by listening or by measuring an independently verified return. [CQ routing reference](https://support.allen-heath.com/hc/en-gb/articles/31464715078929-CQ-USB-B-Routing)

## Avantis over Dante

Use an existing multichannel Core Audio receive device on the audio Mac. Verify its name, sample rate, receive slot count and patch with the operator. Record tap points in the setup notes. Pre-fader channels cannot show how the house or stream faders sound. Include the actual stereo program return if available. Director's control connection alone does not provide these audio channels. Avoid changing the existing Dante subscriptions or enabling Virtual SoundCheck for this test.

Example **fictional** `patch.json` for a four-channel recording with a nonadjacent stereo pair. Replace the entire example with your verified map. Bus names are arbitrary except that `click` and `stream` enable the isolation check and `stream` is the reference for loudness differences.

```json
{"channels":4,"rate":48000,"buses":{"vocal":[1],"click":[3],"stream":[2,4]}}
```

```sh
python3 tools/board_listen.py --board avantis --patch patch.json --wav rehearsal.wav --seconds 4
python3 tools/board_listen.py --board avantis --patch patch.json --device 'Exact Dante input name' --seconds 5
```

Supply distinct mono slots or ordered left/right pairs. Supported input widths are 1–128 channels at 44.1, 48 or 96 kHz. File input reads the first 1–8 seconds of an integer PCM WAV (16, 24 or 32 bit). Live capture requires macOS and ffmpeg and uses 16-bit PCM. Check for a fresh successful result each time. Never reuse a past reading after an input change or failure.

## Interpret a snapshot

- `channels` reports one measurement per slot. `buses` also measures stereo pairs together. Levels are sample peak and RMS in dBFS, true peak in dBTP and integrated loudness in LUFS over this window. A null metric means silence or no gated reading. `read_at` is Unix time after the file read or, for live input, after the device has been rechecked. It does not timestamp the last audio frame.
- `lu_vs_stream` subtracts stream loudness from each named bus. A short click can peak high yet sound quiet. Compare similar material across repeated windows. The notes flag quiet buses (over 12 LU below stream), true peaks over −1 dBTP and missing sides. These are prompts for a listening check, not gain targets. Digital levels cannot determine room SPL.
- **Off-air isolation**. First verify the stream return carries music. Then stop music and other sources and run the same command with `--click-only` while only the click plays. A missing click or another active input invalidates the check. `stream_signal_detected` means investigate the stream tap, including possible ambient bleed. `stream_below_-60_dbfs` means the peak stayed below the threshold for this window. Silence alone cannot prove isolation. Verify the return again with music and check the final recording for other sources such as open microphones.
- On capture failure, stalled or short input, patch mismatch or all channels below −60 dBFS peak, expect a nonzero exit and an `error` object. Argument errors go to stderr. A valid measurement can still contain warnings or a detected signal in the stream.

Run `python3 -B tools/test_board_listen.py` for offline synthetic tests.

## Check channel roles in one local snapshot

Assign each role once (music may repeat) to a distinct verified mono or stereo bus in the same successful listener JSON. Use only the taps you actually have. For the rehearsal patch try

```sh
python3 tools/mix_advice.py rehearsal.json --role-check program=stream --role-check music=track1 --role-check music=track2 --role-check click=click
```

Add `--role-check desktop=computer`, `--role-check guide=voice` or `--role-check iem=ears` only if your patch includes those example buses. A desktop feed and program both active in the window could compete. Repeat the passage off-air with desktop muted and listen to the final program. Concurrent activity alone cannot identify what reached the output. A cue input cannot establish its level in the in-ear mix.

The output lists the mapped slots with their sample peaks and activity at the listener's −60 dBFS threshold. An unobservable role means the check has no mapped tap. For repeated stereo comparisons use the next section.

For off-air isolation, verify the program return with music before and after testing. Capture a fresh window with **only** the selected cue playing. Even activity outside the named buses invalidates the test. A silent program return cannot establish isolation.

```sh
python3 tools/mix_advice.py cue.json --role-check program=stream --role-check click=click --only click
python3 tools/mix_advice.py guide.json --role-check program=stream --role-check guide=voice --only guide
```

Use an ordinary listener snapshot for guide. Listener snapshots marked `click_only` require the first command's exact click and program assignments.

## Interpret the waveform

These measurements describe a 1–8 second window of audio at the mapped tap. Older JSON without waveform fields still supports level checks. No cue name, instrument or actual wiring is inferred.

- For stereo pairs, `correlation` is the signed normalized dot product. It is null if either side is silent. `fold_down_loss_db` compares the RMS of the mono average (L + R)/2 with the stereo RMS, with loss capped at 120 dB and null for two silent channels. Identical sides lose 0 dB and unrelated sides typically lose about 3 dB. Loss of 10 dB or more warrants a mono listening check. Test a known centered signal before changing any polarity, timing or processing. A wide arrangement can have intentional cancellation.
- For mono channels, `pulse_count` counts isolated peaks in 10 ms blocks separated by at least 50 ms below the detection threshold. Hits must reach −60 dBFS, one eighth of the loudest peak and four times the median block peak. After four hits, `median_interval_ms` estimates the spacing. `regularity` is one minus the worst relative interval deviation from that median, floored at zero. The click check prompts a retest below 0.8. Speech, percussion, rests and different subdivisions can fool the detector. Compare a known steady passage against the source.
- A quiet input or an absent monitor tap cannot establish what anyone heard. A loud cue at a source cannot establish leakage. Test the intended output separately.

## Compare local snapshots

Choose two or more independent 3–8 second windows of comparable program material from the same session and verified patch. Save each successful listener JSON object locally. Keep device names and paths private. For WAV input, use separate excerpts because each invocation starts at frame zero. For live readings, use one input and wait for each listener command to finish before starting the next. Supply results in chronological order. The comparison reads JSON only. It never opens a device, plays audio, contacts the mixer or uploads data.

```sh
python3 tools/mix_advice.py --bus track1 --ceiling-dbtp -3 a.json b.json
```

Select an ordered stereo bus (default `stream`) and your own peak ceiling in tenths of a dBTP at or below zero. The example ceiling is illustrative. The output includes a window count and a list of notes.

- A side at least 6 dB higher in RMS **in every window** prompts a routing and pan check. This heuristic can also flag deliberately wide arrangements. Verify with equal signals off-air.
- Any true peak over the ceiling prompts a check against the highest observed peak. The difference estimates the linear attenuation needed for that peak at that tap. Dynamics, downstream processing and future peaks can change the result. Lowering the output cannot undo earlier clipping.
- An empty list means neither check fired. These windows cannot establish overall mix quality, a particular source's contribution to a bus, or a safe fader setting. Retest new excerpts separately after any operator changes.

Short windows, repeated WAV paths, live timestamps closer together than the later window duration, patch changes, click-only checks or either side below −60 dBFS RMS return an error. Because device rechecks can take different amounts of time, timestamp spacing is only a heuristic. It can miss overlaps or reject separate windows. The tool cannot detect copied excerpts with different names, old sessions or physical routing changes. Use fresh, unedited observations and verify the tap before comparing.
