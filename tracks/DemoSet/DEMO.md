# SHOWTIME home demo

Start here: double-click `tracks/DemoSet/home-demo.command` (a copy sits on the Desktop as **SHOWTIME Home Demo**). It opens SHOWTIME Tracks with the demo set, puts the songs into the presenter, opens OBS with a **SHOWTIME Demo** scene, and opens SHOWTIME.app. Running it again is safe.

What is wired to what:

```
Tracks ──USB 19/20──▶ CQ18T "USB" channel ──▶ Main LR ──USB 23/24──▶ OBS "CQ18 Main Out"
Tracks ──USB 16 (click + spoken guide)──▶ CQ18T ch 16 ──▶ your headphones only
Tracks ──MIDI "SHOWTIME Tracks"──▶ SHOWTIME presenter ──▶ OBS "SHOWTIME Lyrics" band
```

## Before the first play (once)

1. On the CQ18T (or CQ MixPad): pull the **USB** stereo channel fader down to start.
2. For click in your ears: set channel 16's source to **USB**, take channel 16 out of Main LR, and send it to your headphone mix. If you'd rather skip click, mute **90 Click** and **91 Guide** in Tracks.
3. In OBS, pick the **SHOWTIME Demo** scene. The lyrics band sits over the camera.

## Run a song

1. **Open the Presenter:** in SHOWTIME.app use **Window → Presenter** (or the SHOWTIME icon in the menu bar → **Open Presenter**). Click the song in the service (say **Amazing Grace**) so it is the live item. Tracks moves the slides of whatever song is live.
2. **Tracks:** click **Amazing Grace** in the set list on the left. Its parts load as Music or Cue and their CQ18T outputs fill in by themselves (Music on 19/20, Click and Guide on 16).
3. **Arm USB…** → confirm, once per session. Wait for **USB armed**. It stays armed for every song after this.
4. **Play** (Space). You hear a two-bar count-in, then the intro. Bring up the USB fader on the mixer.
5. Watch the presenter and OBS: the lyrics change a beat and a half before each line. Tracks shows the section (VERSE 1 …) and **Lyrics → slide n** under the title.
6. **Stop** when done. Tracks gets the next play ready by itself after Stop, pause, seek or a new song. **Stop USB output** ends that; a device change or fault also ends it, and you arm again.

Do the same for **Prelude** (instrumental, shows a welcome slide) and **Doxology**.

## What to look at

- The CQ18T **USB** channel meter moves while Tracks plays; channel 16 meters only with click and guide.
- OBS's **CQ18 Main Out** meter moves with the music (it's the mixer's main mix coming back).
- Solo **05 Lead** in Tracks to hear the melody alone; mute **03 Drums** for a quieter verse.

## Known limits today

- The presenter has to have the right song live; Tracks only sends slide numbers.
- The spine sees SHOWTIME Tracks only if Tracks was open before the spine started, until the fix for issue 31 is in the live spine.
- Issue 28 has the other live-use gaps.
- The songs are synthesized demos: Amazing Grace and the Doxology words and tunes are public domain, the arrangements are original. Rebuild them with `swift tracks/DemoSet/make-demo-set.swift`.

## Your own songs

Make a folder per song inside a set folder (`1 Opener`, `2 …`). Put the aligned WAV or AIFF stems in it. Add a `song.json` like the demo's to save roles, CQ18T outputs and lyrics markers; without one, Tracks asks you to assign each stem. Use **Open set…** in Tracks to switch sets.
