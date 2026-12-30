# vibery:SHOWTIME

SHOWTIME is a free, open-source live production app for churches and streamers. It runs the service or the stream from one place: switching, streaming and recording through OBS, slides and lyrics on the screens, cameras, live transcription, and the health of the production machines in the room.

It is early. It is being piloted in a real church booth, and it changes every week.

## The hard rule

Nothing outside the building controls anything inside it. Commands stay on site. Data leaves the building by outbound push only (status, transcript, recordings). Every feature, tunnel or remote-access idea is checked against this rule before it is built.

## What is here

| Folder | What |
|---|---|
| `spine/` | The control spine that drives OBS: the Stage app, rundown, mixer, camera following, and the presenter (song library, service playlist, audience and stage screens, MIDI cues). Python and plain web pages, no build step. |
| `tracks/` | A macOS player for worship tracks and click (Swift). |
| `app/` | The Booth menu bar app for each production Mac, and `app/Showtime`, the SHOWTIME app with on-device listening (Swift, macOS). |
| `scripts/` | Repository tools, such as the pre-publish check. |

## Run and edit a service

Choose a rundown item to browse its storyboard. The audience keeps seeing the current slide until you choose a slide or advance. **Next** follows the on-screen item while you browse. **Find in grid** brings its storyboard back. Open **Arrangement** for song order and key, **Slide options** for automatic timing, or **Production tools** for stage messages, backgrounds, MIDI and screen addresses.

Choose **+ Add → Text** or **Edit text** to prepare slides. Paste an outline with blank lines between slides. Preview a theme, insert, duplicate, reorder or delete slides, and undo changes before saving. The theme belongs to that text item. Saving does not put the draft on screen. Clear the item or show another item before saving a revision. Remove any affected lighting cues before changing their words. If another operator saved first, copy out your draft before closing and reopening the editor.

## Sermon slides in Presenter

Choose **+ Add → PowerPoint** to import a .pptx file. For Keynote, choose **File → Export To → PowerPoint** first. The existing Mac converter requires LibreOffice and the Swift toolchain. Import up to 100 slides and 25 MB. Check the rendered images and speaker notes before the service. Animations and embedded video do not play in rendered slides.

To revise a sermon, edit it in the source application, export again and select the original item in Presenter. Choose **Update PowerPoint**, pick the revision and confirm **Replace slides**. This keeps the title, place in the service and timing. The screen must be clear or showing another item. Record and remove any slide lighting cues before replacement and assign them again afterward. A revision never takes a slide automatically.

## Live loudness meter

A read-only meter for a selected macOS audio input or a recording. With FFmpeg installed:

```sh
python3 spine/tools/live_loudness.py --list
python3 spine/tools/live_loudness.py --file recording.m4a
python3 spine/tools/live_loudness.py "Your Audio Device" --minutes 10 --target -14 --tp -1
```

It reports integrated, short-term and momentary loudness, true peak and loudness range. Targets are configurable references, not platform guarantees; the optional `--log` records numerical measurements locally. No gain changes, console/OBS control, automatic stream routing or audio recording. This CLI is a foundation for a future Mixer/Status display; the control surface does not yet include it.

## Design system

Use Storybook to try the [operator components](spine/stories/README.md) without starting the spine, OBS, or the Mac app. With Node 22.12+ and npm, run these commands from the repository root.

```sh
cd spine
npm ci
npm run storybook
```

Open [Storybook](http://127.0.0.1:6006/) and select **Presenter → Cues → Ready**. Change the cue text or size in Controls and advance with Next. Storybook is for development only. The stations still run without Node.

## Running the tests

- Spine: `spine/tools/test_all.sh` runs the Python tests and the Playwright browser tests (`cd spine && npm ci` first).
- Swift packages: `swift test` in `tracks/`, `app/` and `app/Showtime` on a Mac with Xcode.

## Contributing

Bug reports and feature requests go in GitHub issues. The roadmap is the repository's milestones. Pull requests are welcome; please run the tests first.

## License

GPL-3.0-or-later. See `LICENSE`. Vendored code keeps its own license (for example `spine/obs/pages/vendor/LICENSE-three.txt`, MIT).
