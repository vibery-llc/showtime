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

## Running the tests

- Spine: `spine/tools/test_all.sh` runs the Python tests and the Playwright browser tests (`cd spine && npm ci` first).
- Swift packages: `swift test` in `tracks/`, `app/` and `app/Showtime` on a Mac with Xcode.

## Contributing

Bug reports and feature requests go in GitHub issues. The roadmap is the repository's milestones. Pull requests are welcome; please run the tests first.

## License

GPL-3.0-or-later. See `LICENSE`. Vendored code keeps its own license (for example `spine/obs/pages/vendor/LICENSE-three.txt`, MIT).
