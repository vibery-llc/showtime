# From service plan to Sunday handoff

**Product direction and acceptance scenarios.** The [workspace prototype](../spine/stories/README.md#browse-and-edit-the-selected-item) covers selection, simulated output and draft editing. The scenarios below define work to deliver and validate. They do not grant permissions or describe completed integrations.

Track four roles in three customer groups. A single person can hold both worship and music responsibilities, or cover the booth as well. Keep one service order and one revision history. Record the responsible role and person separately for each handoff. A role describes a job, not a machine or a requirement to have four accounts.

## Production director

**Outcome** — prepare the room, accept late material and hand over a known working service.

1. **PD-1 · Set up.** I assign video production to a Mac and slides to a second station. Opening SHOWTIME should bring the video engine online only where needed. Readiness shows the actual engine version, destinations and missing requirements. Starting the app never starts a stream or recording.
2. **PD-2 · Ingest.** I put a draft sermon between two songs. Preview the complete deck, speaker notes, fonts and images before approving. Keep the source filename and revision separate from the service title. Flag unsupported animations or missing assets. Notes must never appear on the audience screen.
3. **PD-3 · Revise.** A speaker sends a new file, individual pictures or a correction after rehearsal. Find the existing sermon, compare slide counts, changed pages and notes, preview, then confirm once. Keep item identity, position and timing. Stop if another operator has changed the deck, if it is on screen, or if cues would attach to different slides. Failed conversion leaves the old version usable. Retain the prior revision for rollback.
4. **PD-4 · Hand off.** Review the final revision, screen assignments and backup path with the volunteer. On an unexpected disconnect, preserve the known output, show what failed and offer a local recovery action. After service, verify the recording, log incidents and schedule maintenance.

**Field check** — replace slide two with a correction and insert a picture before it five minutes before doors. Verify one sermon remains, its neighbors are unchanged, no cue moved silently and the volunteer can identify the accepted revision.

## Volunteer

**Outcome** — run the approved order without needing production software knowledge.

1. **V-1 · Arrive.** I open the assigned service and see today’s revision, readiness and the person to call. Identify which screens and lights are active independently of camera rehearsal.
2. **V-2 · Follow.** I select the sermon while the last chorus is still showing. Only the center storyboard changes. On screen and Up next stay anchored to output. Next advances that sequence. Selecting a thumbnail shows it immediately. Find in rundown returns me to the current item.
3. **V-3 · Recover.** The speaker jumps back to a previous point. I choose that thumbnail, clear a mistaken slide, then restore it. If a revision is pending, I see which version remains on screen. A focused setup or edit control must never advance output.
4. **V-4 · Finish.** I leave a clear screen and hand off remaining warnings to the production director. Stopping a stream requires a distinct, explicit action.

**Field check** — ask a first-time operator to predict the next line, browse a different item, follow an unexpected repeat and recover once without coaching. Record wrong predictions, accidental takes and requests for help.

## Worship director

**Outcome** — own the congregation’s sequence, words and visual intent.

1. **WD-1 · Plan.** I choose songs, scripture, transitions and response moments. Identify the correct lyric revision and arrangement by service occurrence. Repeating a song later can use a shorter order without editing the library master.
2. **WD-2 · Prepare.** I correct a lyric, split a dense slide, choose a reusable theme and inspect line breaks on audience, stage and stream layouts. Preview changes before publishing. Mark scripture, spoken notes and stage-only instructions explicitly.
3. **WD-3 · Rehearse and release.** I request one more chorus, compare it with the music director’s repeat and publish one agreed order. During the service a spontaneous repeat changes the running position, not next week’s default.

**Field check** — repeat the chorus in the first song only. Confirm the band and volunteer see the new order, the second occurrence stays unchanged and private instructions stay off the audience screen.

## Music director

**Outcome** — make the band’s arrangement, timing and routing agree with the visual order.

1. **MD-1 · Arrange.** I set key, tempo, meter, click, stems and section repeats for a specific song occurrence. Tie each musical section to a lyric section by identity, not just its row number.
2. **MD-2 · Check.** I audition the guide and click on the band path, verify the audience mix excludes them and test MIDI follow on simulated outputs. Missing devices, stale mappings and unmatched repeats need named owners.
3. **MD-3 · Perform.** I hold or repeat a section, or return to manual following after a failure. Show the volunteer the current and next section. Reconnecting a device must not fire queued cues.
4. **MD-4 · Review.** Save a successful variation as an option for next time. Keep the performed sequence separate from the approved plan.

**Field check** — change key and repeat a bridge. Confirm the stage chart follows the new key, audience lyrics have no chord labels and the guide is inaudible on program.

## When roles overlap

| Handoff | Shared decision | If one person covers both |
| --- | --- | --- |
| Worship → Music | Song occurrence, section order and repeat count | One review shows both lyric and musical consequences |
| Music → Production | Routing and follow readiness | Keep the output check even when assignment is shared |
| Production → Volunteer | Approved revision and destinations | Switch to Run without switching accounts or duplicating the plan |
| Volunteer → Production | Incident or correction request | Let the same person open a draft without disturbing output |

A changed section invalidates only affected approvals. A new sermon revision should not invalidate the band’s click check. Display who needs to review what changed.

## Editing backlog

| Area | First useful slice | Completion check |
| --- | --- | --- |
| Rendered sermons | Import PowerPoint and replace in place. Export Keynote to PowerPoint first | Compare a real revision with notes, reordered pages, changed art and a failed render |
| Editable text | Change a specific slide, preview, save or cancel, then explicitly show | Saving and restoring never silently replace an active frame |
| Themes | Named looks for titles, scripture, lyrics and lower thirds | Support per-output defaults, item overrides, contrast and overflow checks, and reverting to inherited style |
| Authoring | Insert images and notes, split, merge, reorder, undo and recover drafts | Reopen after restart and recover edits without losing cues or title |
| Revision review | Track source, received time, approved version and changed pages | A later file cannot overwrite a different operator’s revision or remap actions silently |
| Output layouts | Audience, stage, stream and confidence previews | Notes, guide audio and chords stay confined to their intended destinations |

Native text themes apply to authored content. A rendered slide already includes its design. Preserve its pixels and edit its source for a full refresh. A separate editable overlay needs an explicit preview. Validate Keynote exports for fonts, builds, video and notes before accepting them.

## Managed video engine

**Target experience** — install SHOWTIME once. On a production Mac SHOWTIME supplies, starts and maintains the compatible engine and supported plugins. A volunteer should never need to find installers, copy plugins or choose versions. A slides-only station has no reason to load the video engine.

- **OBS-1 · Provision.** Package a tested, signed engine and an explicit list of supported plugins by OS and architecture. Verify version, provenance, signature and required features before activation. Include licensing and source notices. Prefer the built-in [WebSocket integration](https://obsproject.com/kb/remote-control-guide). Validate the offline first launch on a clean Mac with no OBS, development tools or existing spine.
- **OBS-2 · Launch.** Identify the assigned machine role and existing processes. Connect to a healthy owned instance or start one owned instance. Authenticate locally, wait for readiness and verify destinations. Do not take over a personal OBS session. Keep existing settings and plugins untouched. A slow launch is not a reason to spawn a second instance.
- **OBS-3 · Maintain.** Pin engine and plugin versions together. Download staged updates outside service, check compatibility and health, then activate in a maintenance window. Defer while rehearsing, streaming, recording or when state is unknown. Keep the last working set and roll back on failure. A broken optional plugin should identify affected features without disabling slides.
- **OBS-4 · Recover.** Test missing binaries, wrong architecture, failed upgrades, offline start, engine crashes and user-owned OBS already recording. Preserve recordings and configuration. Never restart an active third-party session, automatically resume broadcast or expose remote control over the internet.

**First engineering decision** — prove two paths on disposable macOS test profiles. Compare an app-owned OBS distribution with an embedded libobs host. OBS documents [no portable configuration on macOS](https://obsproject.com/kb/portable-mode). Its [profile, collection and bundled-plugin launch options](https://obsproject.com/kb/launch-parameters) are useful for selection but do not prove isolation. Check [plugin compatibility](https://obsproject.com/kb/plugins-guide) and demonstrate unchanged user files before choosing a packaging path. If isolation fails, do not run a second unmanaged copy. No deployment should depend on commands from the hub.
