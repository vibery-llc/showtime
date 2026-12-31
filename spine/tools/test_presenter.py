#!/usr/bin/env python3
"""Checks the presenter (tools/presenter.py and its calls in tools/spine.py): reading songs from
SongSelect, ChordPro, OpenLyrics, SongPro and plain text, the order and slides of a song, the service, taking and
stepping slides across items, clearing, the MIDI cues that go out with a slide, MIDI in moving the
slides, the screens' output key, and the calls through the spine. MIDI is a stand-in that writes
down what it is asked to send. Every file it uses is in a temporary folder. Exits 1 on any failure.

Run: python3 tools/test_presenter.py
"""
import http.client
import json
import random
import sys
import tempfile
import threading
import time
from pathlib import Path

import presenter as P
import songformats
from midi import split_messages, matches, chosen_ports

failures = []


def check(ok, message):
    print(("ok    " if ok else "FAIL  ") + message)
    if not ok:
        failures.append(message)


def refused(run, *words):
    try:
        run()
    except Exception as error:
        import pco
        if not isinstance(error, (P.PresenterError, pco.PcoError)):
            raise
        return all(w.lower() in str(error).lower() for w in words)
    return False


class FakeMidi:
    def __init__(self):
        self.sent, self.heard, self.input, self.fail = [], None, None, None

    def listen(self, heard):
        self.heard = heard

    def choose_input(self, name):
        self.input = name

    def outputs(self):
        return ["Network lightkey", "IAC Driver Bus 1"]

    def inputs(self):
        return ["Network tracks"]

    def problem(self):
        return None

    def send(self, chosen, channel, note, velocity):
        if self.fail:
            raise OSError(self.fail)
        self.sent.append((chosen, channel, note, velocity))


SONGSELECT = """Great Is Thy Faithfulness

Verse 1
Great is Thy faithfulness O God my Father
There is no shadow of turning with Thee
Thou changest not Thy compassions they fail not
As Thou hast been Thou forever wilt be

Chorus
Great is Thy faithfulness
Great is Thy faithfulness
Morning by morning new mercies I see

Verse 2
Summer and winter and springtime and harvest

CCLI Song # 18723
Thomas Chisholm | William Runyan
© 1923. Renewed 1951 Hope Publishing Company
For use solely with the SongSelect® Terms of Use.  All rights reserved. www.ccli.com
CCLI License # 11111
"""

CHORDPRO = """{title: Chord Song}
{artist: A Writer}
{ccli: 777}
{c: Verse 1}
[G]First line [C]here
[D]Second line
{soc}
[Em]Chorus words
{eoc}
"""


def words():
    song = P.finish(P.parse_song(SONGSELECT))
    check(song["title"] == "Great Is Thy Faithfulness", "a SongSelect file's first line is the title")
    check([s["label"] for s in song["sections"]] == ["Verse 1", "Chorus", "Verse 2"], "its sections are read under their headings")
    check(song["ccli"] == "18723" and song["author"] == "Thomas Chisholm, William Runyan" and song["copyright"].startswith("1923"),
          "the CCLI number, the writers and the copyright are read from the end, and the terms lines are dropped")
    check("CCLI" not in json.dumps(song["sections"]), "no footer line ends up in the words")
    chord = P.finish(P.parse_song(CHORDPRO))
    check(chord["title"] == "Chord Song" and chord["author"] == "A Writer" and chord["ccli"] == "777", "ChordPro directives give the title, writer and CCLI number")
    check(chord["sections"][0]["text"] == "First line here\nSecond line" and chord["sections"][1]["label"] == "Chorus",
          "ChordPro chords are taken out of the words, and {soc} is a chorus")
    for root in ("G", "C"):
        solo = P.parse_song("{title: Test}\nFirst words\n[" + root + "]\nLast words")
        check(solo["sections"][0]["text"] == "First words\nLast words" and
              solo["sections"][0].get("chart") == "First words\n[" + root + "]Last words",
              "a standalone ChordPro chord keeps the preceding words and aligns to the next line")
    comments = P.parse_song("{title: Test}\n# private note\n{sov}\n[G]\n  # another note\nWords")
    check([s.get("chart") for s in comments["sections"]] == ["[G]Words"],
          "ChordPro comments never reach lyrics or interrupt a pending chord")
    opening = P.parse_song("{title: Test}\nFirst words\n[G]\nLast words\n{soc}\nSing it")
    check([s["text"] for s in opening["sections"]] == ["First words\nLast words", "Sing it"],
          "an unlabelled ChordPro opening survives a later chorus")
    short = P.parse_song("[V1]\nAmazing\n[C]\nGrace")
    check([s["label"] for s in short["sections"]] == ["V1", "C"], "a short chorus heading stays a section")
    altered = P.parse_song("[Verse 1]\n[G]Amazing [D7(b9)]grace")
    check(altered["sections"][0]["text"] == "Amazing grace", "altered chords stay off public screens")
    chart = P.parse_song("[Verse 1]\nG   C   D\nWords under chords\n")
    check(chart["sections"][0]["text"] == "Words under chords", "a line of chords alone is dropped")
    plain = P.finish(P.parse_song("one a\none b\n\nchorus a\nchorus b\n\ntwo a\n\nchorus a\nchorus b\n", "Plain.txt"))
    check(plain["title"] == "Plain" and [s["label"] for s in plain["sections"]] == ["Verse 1", "Chorus", "Verse 2"] and plain["order"] == "V1 C V2 C",
          "plain words: the file name is the title, a stanza that comes back is the chorus, and the order sings it twice")
    own = P.song_text(P.check_song(dict(plain, sections=[dict(s, cue=None) for s in plain["sections"]])))
    again = P.parse_song(own)
    check(again["order"] == "V1 C V2 C" and [s["text"] for s in again["sections"]] == [s["text"] for s in plain["sections"]],
          "a song written out for the editor reads back the same")
    cued = P.parse_song("Title: Cued\n\n[Chorus] cue 2:61 v90\nla\n\n[Bridge] cue 62\nda\n")
    check(cued["sections"][0]["cue"] == {"channel": 2, "note": 61, "velocity": 90} and cued["sections"][1]["cue"] == {"channel": 1, "note": 62, "velocity": 127},
          "a heading can carry a MIDI cue, with the channel and velocity optional")
    check(refused(lambda: P.parse_song("[Chorus] cue 2:200\nla\n")), "a cue note above 127 is refused")
    check(refused(lambda: P.parse_song("\n\n"), "no words"), "a file with no words is refused")

    song = P.check_song(P.finish(P.parse_song(SONGSELECT)))
    check(P.resolve_order(dict(song, order="V1 C V2 C C")) == [0, 1, 2, 1, 1], "an order of short names picks the sections")
    check(P.resolve_order(dict(song, order="Verse 1, Chorus")) == [0, 1], "an order can name sections in full, with commas")
    check(refused(lambda: P.check_song(dict(song, order="V1 B")), "no such section"), "an order naming a missing section is refused when saved")
    slides = P.song_slides(song, 2)
    check([s["label"] for s in slides] == ["Verse 1", "Verse 1", "Chorus", "Chorus", "Verse 2"], "sections are cut into slides of the lines per slide")
    check(slides[0]["text"].count("\n") == 1 and slides[3]["text"] == "Morning by morning new mercies I see", "each slide holds at most that many lines")
    check([s["label"] for s in P.song_slides(song, 0)] == ["Verse 1", "Chorus", "Verse 2"], "lines per slide 0 keeps each section on one slide")
    split = P.check_song(P.parse_song("Title: S\n\n[Verse 1]\na\nb\n\nc\nd\n"))
    check([s["text"] for s in P.song_slides(split, 0)] == ["a\nb", "c\nd"], "a blank line inside a section starts a new slide")
    check(P.color_of("Pre-Chorus 2") == P.COLORS["Pre-Chorus"] and P.color_of("Chorus") == P.COLORS["Chorus"], "each kind of section has its colour")
    check(refused(lambda: P.check_song(dict(song, sections=song["sections"] + [song["sections"][1]])), "same label"), "two sections with one label are refused")
    long_words = "\n".join("line %d of a very long section" % n for n in range(800))
    check(len(long_words) > 20_000 and refused(lambda: P.check_song(dict(song, sections=[{"label": "Verse 1", "text": long_words}], order="")), "longer than"),
          "a section too long to keep is refused, never cut short")


# ---- a ProPresenter file, made here field by field as ProPresenter writes it ----
def pb_varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def pb(number, value):
    if isinstance(value, int):
        return pb_varint(number << 3) + pb_varint(value)
    if isinstance(value, str):
        value = value.encode("utf-8")
    return pb_varint(number << 3 | 2) + pb_varint(len(value)) + value


def pb_uuid(text):
    return pb(1, text)


def rtf(words):
    body = words.replace("\n", "\\\n")
    return ("{\\rtf1\\ansi\\ansicpg1252\\cocoartf2639\n{\\fonttbl\\f0\\fswiss\\fcharset0 Helvetica;}\n"
            "{\\colortbl;\\red255\\green255\\blue255;}\n\\pard\\qc\\f0\\fs120 \\cf1 " + body + "}")


def pro_cue(uuid, words, midi=None):
    element = pb(1, pb(13, pb(5, rtf(words))))   # Slide.Element.element -> Graphics.Element.text -> rtf_data
    slide_action = pb(23, pb(2, pb(1, pb(1, element))))
    actions = pb(10, pb(9, 11) + slide_action)
    if midi:
        actions += pb(10, pb(9, 4) + pb(32, pb(5, pb(2, midi[0]) + pb(3, midi[1]) + pb(4, midi[2]))))
    return pb(13, pb(1, pb_uuid(uuid)) + actions)


def pro_file():
    cues = pro_cue("c1", "Amazing grace how sweet\nthe sound") + pro_cue("c2", "That saved a wretch\nlike me") + \
        pro_cue("c3", "Through many dangers toils and snares", (1, 64, 127)) + pro_cue("c4", "Caf\\'e9 \\u8212? end")
    groups = pb(12, pb(1, pb(1, pb_uuid("g1")) + pb(2, "Verse 1")) + pb(2, pb_uuid("c1")) + pb(2, pb_uuid("c2"))) + \
        pb(12, pb(1, pb(1, pb_uuid("g2")) + pb(2, "Chorus")) + pb(2, pb_uuid("c3"))) + \
        pb(12, pb(1, pb(1, pb_uuid("g3")) + pb(2, "Tag")) + pb(2, pb_uuid("c4")))
    arrangement = pb(11, pb(1, pb_uuid("a1")) + pb(2, "Sunday") + pb(3, pb_uuid("g1")) + pb(3, pb_uuid("g2")) + pb(3, pb_uuid("g1")) + pb(3, pb_uuid("g2")))
    ccli = pb(14, pb(1, "John Newton") + pb(3, "Amazing Grace (Verses)") + pb(4, "Public Domain") + pb(5, 1779) + pb(6, 22025))
    return pb(1, b"") + pb(2, pb_uuid("p1")) + pb(3, "Amazing Grace") + pb(10, pb_uuid("a1")) + arrangement + groups + cues + ccli


def propresenter_files():
    import propresenter
    song = propresenter.read_pro(pro_file(), "Amazing Grace.pro")
    check(song["title"] == "Amazing Grace (Verses)" and song["author"] == "John Newton" and song["ccli"] == "22025"
          and song["copyright"] == "1779 Public Domain", "a ProPresenter file gives the title, writer, CCLI number and copyright")
    check([s["label"] for s in song["sections"]] == ["Verse 1", "Chorus", "Tag"], "its groups become sections")
    check(song["sections"][0]["text"] == "Amazing grace how sweet\nthe sound\n\nThat saved a wretch\nlike me",
          "each of its slides is a slide, with the RTF's line breaks kept and its formatting dropped")
    check(song["sections"][2]["text"] == "Café — end", "escaped and Unicode characters in the RTF are read")
    check(propresenter.rtf_text(rtf("Praise \\u-10179?\\u-8704? \\u-10179? end")) == "Praise \U0001F600 \ufffd end",
          "a character past U+FFFF, written as a UTF-16 pair, is read as one character, and half a pair is replaced")
    check(song["order"] == "Verse 1, Chorus, Verse 1, Chorus", "the chosen arrangement becomes the order")
    check(song["sections"][1]["cue"] == {"channel": 1, "note": 64, "velocity": 127}, "a MIDI note action on a group's slide becomes its cue")
    made = P.check_song(song)
    slides = P.song_slides(made, 1)
    check([s["text"] for s in slides][:2] == ["Amazing grace how sweet\nthe sound", "That saved a wretch\nlike me"],
          "the slides stay as ProPresenter had them, whatever the lines per slide")
    check(P.parse_song(P.song_text(made))["lines"] == -1, "the editor keeps them as written")
    check(refused(lambda: propresenter.read_pro(b"\x0f\xff\xff", "bad.pro")), "a file that is not a ProPresenter file is refused")

    import io, zipfile
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as z:
        z.writestr("__MACOSX/._Amazing Grace.pro", b"junk")
        z.writestr("Amazing Grace.pro", pro_file())
        z.writestr("Media/background.jpg", b"\xff\xd8")
    bundled = propresenter.read_bundle(packed.getvalue(), "Amazing Grace.probundle")
    check(bundled["title"] == song["title"] and bundled["order"] == song["order"], "a .probundle gives the song from the presentation inside it")
    empty = io.BytesIO()
    with zipfile.ZipFile(empty, "w") as z:
        z.writestr("Media/background.jpg", b"\xff\xd8")
    check(refused(lambda: propresenter.read_bundle(empty.getvalue(), "x.probundle"), "no presentation"), "a bundle with no presentation is refused")
    check(refused(lambda: propresenter.read_bundle(b"not a zip", "x.probundle"), "bundle"), "a file that is not a bundle is refused")

    # a group with a blank slide in it, a cue on its second slide, and an arrangement of one group
    cues = pro_cue("d1", "First") + pro_cue("d2", "") + pro_cue("d3", "Last", (2, 70, 100))
    group = pb(12, pb(1, pb(1, pb_uuid("h1")) + pb(2, "Verse 1")) + pb(2, pb_uuid("d1")) + pb(2, pb_uuid("d2")) + pb(2, pb_uuid("d3")))
    one = pb(11, pb(1, pb_uuid("b1")) + pb(2, "Short") + pb(3, pb_uuid("h1")))
    song = propresenter.read_pro(pb(3, "Pause") + pb(10, pb_uuid("b1")) + one + group + cues, "Pause.pro")
    check(song["order"] == "Verse 1", "an arrangement of one group becomes that group's name")
    made = P.check_song(song)
    slides = P.song_slides(made, 2)
    check([s["text"] for s in slides] == ["First", "", "Last"], "a blank ProPresenter slide stays a blank slide, so the words clear there")
    check([s["cue"] for s in slides] == [None, None, {"channel": 2, "note": 70, "velocity": 100}],
          "a MIDI action on a group's third slide stays on its third slide")
    check(P.resolve_order({"order": "Verse 1", "sections": [{"label": "Verse 1"}, {"label": "Verse 2"}]}) == [0],
          "an order of one full label is not read as two short names")


def service(tmp):
    midi = FakeMidi()
    clock = [1000.0]
    made = P.Presenter(Path(tmp) / "presenter", midi, clock=lambda: clock[0])
    check(len(made.output_key) >= 20 and (Path(tmp) / "presenter/settings.json").exists(), "an output key is made and kept on the first run")
    song_id = made.import_song("faith.txt", SONGSELECT.encode("utf-8"))
    state = made.change({"command": "service.add", "type": "song", "songId": song_id})
    song_item = state["made"]
    made.change({"command": "settings.save", "settings": {"ccliLicense": "11111", "midi": {"output": "lightkey"}}})
    state = made.change({"command": "service.add", "type": "text", "title": "Welcome", "text": "Welcome to Grace Church\n\nNext steps"})
    text_item = state["made"]
    items = state["service"]["items"]
    check([i["type"] for i in items] == ["song", "text"] and len(items[0]["slides"]) == 5 and len(items[1]["slides"]) == 2,
          "a song and text slides go into the service with their slides worked out")
    check("CCLI License #11111" in items[0]["slides"][0]["footer"] and "CCLI Song #18723" in items[0]["slides"][0]["footer"],
          "a song's first slide carries its copyright, CCLI number and the church's licence")

    # cues: on a song the cue belongs to the section; on text, to the slide
    made.change({"command": "cue.set", "itemId": song_item, "slide": 2, "cue": {"channel": 1, "note": 60, "velocity": 127}})
    made.change({"command": "cue.set", "itemId": text_item, "slide": 1, "cue": {"channel": 3, "note": 10, "velocity": 100}})
    check(made.songs[song_id]["sections"][1]["cue"]["note"] == 60, "a cue set on a song's chorus is saved on the song")

    state = made.change({"command": "take", "itemId": song_item, "slide": 0})
    live = made.snapshot()
    check(state["live"]["itemId"] == song_item and live["slide"]["text"].startswith("Great is Thy faithfulness O God"), "taking a slide puts it on screen")
    check(live["next"]["label"] == "Verse 1" and live["since"] == 1000.0, "the screens are told the next slide and when the item started")
    check(midi.sent == [], "a slide with no cue sends no MIDI")
    made.change({"command": "next"})
    made.change({"command": "next"})
    check(midi.sent == [("lightkey", 1, 60, 127)], "reaching the chorus sends its cue to the chosen output")
    check(refused(lambda: made.change({"command": "next", "from": {"itemId": song_item, "slide": 0}}), "moved on"),
          "a press made for a slide that is no longer live changes nothing")
    for _ in range(2):
        made.change({"command": "next"})
    check(made.live["itemId"] == song_item and made.live["slide"] == 4, "next walks the song to its last slide")
    made.change({"command": "next"})
    check(made.live["itemId"] == text_item and made.live["slide"] == 0 and made.snapshot()["slide"]["text"] == "Welcome to Grace Church",
          "next from a song's last slide goes to the next item")
    made.change({"command": "next"})
    check(midi.sent[-1] == ("lightkey", 3, 10, 100), "a text slide's own cue goes out")
    check(refused(lambda: made.change({"command": "next"}), "end of the service"), "next at the end of the service says so")
    made.change({"command": "back"})
    made.change({"command": "back"})
    check(made.live["itemId"] == song_item and made.live["slide"] == 4, "back from an item's first slide goes to the last slide of the one before")
    made.change({"command": "take", "itemId": song_item, "slide": 2})
    check(midi.sent[-1] == ("lightkey", 1, 60, 127) and len(midi.sent) == 3, "taking the chorus again sends its cue again, as ProPresenter does")

    made.change({"command": "clear", "layer": "slide"})
    check(made.snapshot()["slide"] is None and made.snapshot()["current"]["label"] == "Chorus", "clearing the slide empties the screen and the stage display still says where we are")
    made.change({"command": "next"})
    check(made.snapshot()["slide"]["label"] == "Chorus", "next after a clear shows the next slide")
    made.change({"command": "clear", "layer": "all"})
    check(made.snapshot()["black"] and made.snapshot()["slide"] is None, "clear all blacks the screen")
    check(refused(lambda: made.change({"command": "clear", "layer": "sideways"})), "an unknown layer is refused")
    made.change({"command": "message", "text": "Two minutes"})
    check(made.snapshot()["message"] == "Two minutes", "a stage message reaches the screens")

    midi.fail = "The MIDI output \"lightkey\" is not there."
    made.change({"command": "cue.test", "cue": {"channel": 1, "note": 1, "velocity": 1}})
    check(made.state()["midi"]["sent"][-1]["error"].startswith("The MIDI output"), "a cue that cannot be sent says why on the page, and the slide still changes")
    midi.fail = None

    # MIDI in
    made.change({"command": "settings.save", "settings": {"midi": {"input": "tracks", "inputMode": "index", "slideFrom": "note", "base": 0}}})
    check(midi.input == "tracks", "choosing a MIDI input listens to it")
    made.change({"command": "take", "itemId": song_item, "slide": 0})
    midi.heard(0x90, 3, 100)
    check(made.live["slide"] == 3 and made.state()["midi"]["heard"]["did"] == "slide 4", "a note heard picks that slide of the item on screen")
    midi.heard(0x90, 40, 100)
    check(made.live["slide"] == 3 and "no longer" in made.state()["midi"]["heard"]["error"], "a note for a slide the item does not have changes nothing and says why")
    made.change({"command": "settings.save", "settings": {"midi": {"inputMode": "off", "map": [{"channel": 0, "note": 5, "command": "next"}]}}})
    midi.heard(0x95, 5, 1)
    check(made.live["slide"] == 4, "a mapped note does its action, here next")
    midi.heard(0x80, 5, 0)
    midi.heard(0x95, 5, 0)
    check(made.live["slide"] == 4, "a note off, or a note on with velocity 0, does nothing")
    check(split_messages(bytes([0x90, 60, 100, 61, 0, 0xF8, 0xC0, 5])) == [(0x90, 60, 100), (0x90, 61, 0), (0xC0, 5, 0)],
          "MIDI bytes are split into messages, with running status, skipping clock bytes")
    check(split_messages(bytes([0x90, 60, 100, 0xF2, 1, 2, 0xF1, 5, 62, 0])) == [(0x90, 60, 100)],
          "a song position or time code message's data bytes are not read as notes, and running status ends there")
    check(split_messages(bytes([0x90, 60, 0xF8, 100])) == [(0x90, 60, 100)], "a clock byte inside a note leaves the note whole")
    check(matches("lightkey", "Network lightkey") and not matches("", "Network lightkey"), "a port named in part is found, and no name finds nothing")

    # the service holds together
    check(refused(lambda: made.change({"command": "song.delete", "id": song_id}), "in the service"), "a song in the service cannot be deleted")
    check(refused(lambda: made.change({"command": "service.remove", "id": song_item}), "clear"), "the item on screen cannot be removed")
    made.change({"command": "service.move", "id": text_item, "to": 0})
    check([i["id"] for i in made.state()["service"]["items"]] == [text_item, song_item], "items can be moved")
    made.change({"command": "service.update", "id": song_item, "order": "C V1"})
    check([s["label"] for s in made.state()["service"]["items"][1]["slides"]][:2] == ["Chorus", "Chorus"], "a service can sing a song in its own order")
    check(refused(lambda: made.change({"command": "service.update", "id": song_item, "order": "Z9"}), "no such section"), "a service order naming a missing section is refused")
    check(made.live["slide"] is None and not made.live["showing"], "a change that removes the live slide clears it from the screen")
    check(refused(lambda: made.change({"command": "settings.save", "settings": {"theme": {"color": "red;}body{display:none"}}}), "style"),
          "a colour that could break out of the style is refused")
    check(refused(lambda: made.change({"command": "settings.save", "settings": {"midi": {"map": [{"channel": 1, "note": 1, "command": "explode"}]}}})),
          "a MIDI action that is not one of the actions is refused")

    again = P.Presenter(Path(tmp) / "presenter", None)
    check(again.output_key == made.output_key and len(again.service["items"]) == 2 and song_id in again.songs and not again.live["showing"],
          "after a restart the songs, service and key are kept, and the screens start clear")
    check(again.state()["midi"]["available"] is False, "without CoreMIDI the page is told MIDI is not available")

    # the screens wait for news
    took = []
    rev = made.rev
    waiter = threading.Thread(target=lambda: took.append(made.wait(rev, 5)))
    waiter.start()
    time.sleep(0.2)
    made.change({"command": "message", "text": "now"})
    waiter.join(3)
    check(took and took[0]["message"] == "now", "a screen waiting for news is told as soon as something changes")
    started = time.time()
    made.wait(made.rev, 0.3)
    check(time.time() - started < 1.5, "and with no news it is answered after its wait")

    # media
    import io
    name = made.import_media("loop.mp4", io.BytesIO(b"x" * 3000), 3000)
    check(P.MEDIA_NAME.fullmatch(name) and made.media_file(name), "a video is kept under a name made from its content")
    check(made.media_file("../settings.json") is None and made.media_file("abc.mp4") is None, "only a kept file's own name can be read")
    check(refused(lambda: made.import_media("x.exe", io.BytesIO(b"x"), 1), "picture"), "a file that is not a picture or video is refused")
    check(refused(lambda: made.import_media("short.png", io.BytesIO(b"x"), 5), "stopped"), "an upload that ends early is not kept")
    made.change({"command": "media", "file": name})
    check(made.snapshot()["background"]["video"] is True, "a video can play behind the words")
    made.change({"command": "service.add", "type": "video", "file": name, "title": "Countdown", "loop": False})
    return made


class Spine:
    """The spine, running in a temporary folder against the stand-in OBS."""
    def __init__(self, tmp):
        import fake_obs
        import test_spine
        self.obs = test_spine.Obs()
        self.inner = test_spine.Spine(tmp, "spine", self.obs)
        self.inner.process.stdin.close = lambda: None

    def ask(self, method, path, body=None, token=True, raw=None, headers=None):
        if raw is not None:
            connection = http.client.HTTPConnection(self.inner.host, self.inner.port, timeout=10)
            h = {"X-Kit-Token": self.inner.token, "Content-Type": "application/octet-stream"}
            connection.request(method, path, body=raw, headers=h)
            response = connection.getresponse()
            data = response.read()
            connection.close()
            return response.status, json.loads(data.decode("utf-8"))
        return self.inner.ask(method, path, body, token=token, headers=headers)


def text_revisions(tmp):
    """The editor and an older volunteer tab share the same service."""
    made = P.Presenter(tmp, clock=lambda: 60)
    made.change({"command": "service.add", "type": "text", "text": "Welcome"})
    initial = made.change({"command": "service.add", "type": "text", "title": "Sunday",
                           "text": "First\n\nSecond", "look": "Twilight"})
    item = initial["service"]["items"][1]
    version = item.get("textVersion", "legacy")
    target = {"itemId": item["id"], "slide": 1, "textVersion": version}
    edit = {"command": "service.update", "id": item["id"], "textVersion": version,
            "title": "Revised", "text": "Updated\n\nDetails", "look": "Paper"}
    check(len(initial.get("textLooks", [])) >= 4 and item.get("look") == "Twilight",
          "a fresh service offers text themes and remembers the one chosen on add")
    check(refused(lambda: made.change(dict(edit, text="A\n\nB", look="Missing"))), "an unknown text theme is refused")
    check(refused(lambda: made.change(dict(edit, style="corner"))), "an invalid text style is refused")
    check(made.state()["service"] == initial["service"], "a failed edit does not partially change the item")
    made = P.Presenter(tmp, clock=lambda: 60)
    made.change(dict(target, command="take"))
    before = made.snapshot()
    check(before["theme"]["background"] == "#182641", "the audience gets the text item's own theme")
    check(refused(lambda: made.change(edit), "clear") and made.snapshot() == before,
          "a text edit cannot change a slide on screen")
    made.change({"command": "clear", "layer": "slide"})
    cleared = made.snapshot()
    check(cleared["theme"] == before["theme"], "Clear slide keeps the active text background")
    cue = {"channel": 1, "note": 71, "velocity": 127}
    made.change(dict(target, command="cue.set", cue=cue))
    check(refused(lambda: made.change(edit), "cue"), "an edit cannot orphan a lighting cue")
    made.change(dict(target, command="cue.set", cue=None))
    saved = made.change(edit)["service"]["items"][1]
    check(saved.get("textVersion", "legacy") != version and saved.get("look") == "Paper",
          "a revision saves the changed look and rotates the text version")
    check(made.snapshot()["slide"] is None and (made.snapshot()["next"] or {}).get("text") == "Updated",
          "a cleared text revision stays off screen and resumes on its first slide")
    check(made.snapshot()["theme"] == cleared["theme"], "saving a new look cannot recolor a cleared screen")
    stale = dict(target, slide=0)
    for action in [edit, dict(stale, command="take"), dict(stale, command="cue.set", cue=cue),
                   {"command": "take", "itemId": item["id"], "slide": 0}]:
        check(refused(lambda: made.change(action), "text changed"), "old tab refused for " + action["command"])
    restored = P.Presenter(tmp)
    check(restored.state()["service"]["items"][1] == saved, "the revised text item survives restart")
    restored.change({"command": "settings.save", "settings": {"looks": [{"name": "Custom", "color": "#abcdef"}]}})
    changed = restored.change(dict(edit, textVersion=saved.get("textVersion"), look="Custom"))
    updated = changed["service"]["items"][1]
    restored.change(dict(stale, command="take", textVersion=updated.get("textVersion")))
    check(restored.snapshot()["theme"]["color"] == "#abcdef", "a custom look can also style a text item")
    restored.change({"command": "take", "itemId": initial["service"]["items"][0]["id"], "slide": 0})
    check(restored.snapshot()["theme"] == restored.settings["theme"], "an unstyled item keeps the service theme")
    check(refused(lambda: restored.change({"command": "service.remove", "id": item["id"], "textVersion": version}), "text changed"),
          "an old delete confirmation cannot remove revised slides")


def replace_powerpoint(tmp):
    """Exercise the actual import handler. Stub only native slide rendering for cross-platform runs."""
    import io
    from types import SimpleNamespace
    from unittest.mock import patch
    import spine

    made = P.Presenter(Path(tmp) / "sermon", None, clock=lambda: 60)
    server = SimpleNamespace(presenter=made, presenter_import=threading.Lock())

    def upload(query="", render=None):
        request = SimpleNamespace(path="/api/presenter/import?kind=pptx&name=Talk.pptx" + query,
                                  server=server, rfile=io.BytesIO(b"deck"), headers={"Content-Length": "4"},
                                  _json=lambda status, body: (status, body))
        with patch.object(spine.presentations, "render_powerpoint", side_effect=render or revision):
            return spine.Handler._presenter_import(request)

    def revision(data):
        return [("Slide 1", "", "Revised notes", b"updated")]

    _, first = upload(render=lambda data: [("Slide 1", "", "First notes", b"before"), ("Slide 2", "", "", b"last")])
    target = first["made"]
    version = first["service"]["items"][0]["deckVersion"]
    update = "&replace=" + target + "&version=" + version
    welcome = made.change({"command": "service.add", "type": "text", "text": "Welcome"})["made"]
    made.change({"command": "service.move", "id": welcome, "to": 0})
    made.change({"command": "service.update", "id": target, "title": "Sunday sermon", "advance": 12})
    made.change({"command": "take", "itemId": target, "deckVersion": version, "slide": 1})
    before = made.snapshot()
    check(upload(update)[0] == 400 and made.snapshot() == before, "a live deck cannot be replaced")
    made.change({"command": "clear", "layer": "all"})
    made.change({"command": "cue.set", "itemId": target, "deckVersion": version, "slide": 0, "cue": {"channel": 1, "note": 60, "velocity": 127}})
    check(upload(update)[0] == 400, "never guess where an existing slide cue belongs in a revision")
    made.change({"command": "cue.set", "itemId": target, "deckVersion": version, "slide": 0, "cue": None})
    check(upload("&replace=" + welcome)[0] == 400 and upload("&replace=")[0] == 400, "invalid replacements cannot append")
    status, answer = upload(update)
    items = made.state()["service"]["items"]
    check(status == 200 and answer["made"] == target and [item["id"] for item in items] == [welcome, target],
          "a revised PowerPoint keeps the same item and position instead of appending another deck")
    check(items[1]["title"] == "Sunday sermon" and items[1]["advance"] == 12 and
          [s["notes"] for s in items[1]["slides"]] == ["Revised notes"], "replace slides and notes but preserve title and timing")
    check(made.snapshot()["slide"] is None and made.live["slide"] is None, "a cleared deck stays clear without a stale cursor")
    check(upload(update)[0] == 400, "a stale editor cannot overwrite a newer revision")
    check(made.snapshot()["next"]["image"] == items[1]["slides"][0]["image"], "the next preview stays with the revised sermon")
    slide = {"itemId": target, "slide": 0}
    current = dict(slide, deckVersion=items[1]["deckVersion"])
    cue = {"channel": 1, "note": 62, "velocity": 127}
    for old in (dict(slide, deckVersion=version), slide):
        check(refused(lambda: made.change(dict(old, command="cue.set", cue=cue)), "changed"),
              "a stale cue editor cannot add a cue to the replacement")
        made.change(dict(current, command="cue.set", cue=cue))
        check(refused(lambda: made.change(dict(old, command="cue.set", cue=None)), "changed")
              and made.state()["service"]["items"][1]["slides"][0].get("cue") == cue,
              "a stale cue editor cannot remove a new cue")
        made.change(dict(current, command="cue.set", cue=None))
        check(refused(lambda: made.change(dict(old, command="take")), "changed") and not made.live["showing"],
              "a stale tile cannot take a replacement slide live")
    made.change({"command": "next"})
    check(made.live["itemId"] == target and made.live["slide"] == 0, "Next starts the revised sermon without restarting the service")
    check(P.Presenter(Path(tmp) / "sermon", None).state()["service"]["items"] == items, "revisions survive restart")
    made.change({"command": "clear"})
    check(refused(lambda: made.change({"command": "service.remove", "id": target, "deckVersion": version}), "changed"),
          "an old delete confirmation cannot remove a revised PowerPoint")


def through_spine(tmp):
    import test_spine
    spine = Spine(tmp)
    try:
        status, state = spine.ask("GET", "/api/presenter")
        check(status == 200 and state["library"] == [] and "available" in state["midi"], "the spine answers the presenter's state")
        check(spine.ask("GET", "/api/presenter", token=False)[0] == 401, "the presenter's state needs the pairing token")
        key = state["outputKey"]
        status, answer = spine.ask("POST", "/api/presenter/import?kind=song&name=faith.txt", raw=SONGSELECT.encode("utf-8"))
        check(status == 200 and answer["library"][0]["title"] == "Great Is Thy Faithfulness", "a SongSelect file is imported through the spine")
        song_id = answer["made"]
        status, answer = spine.ask("POST", "/api/presenter", {"command": "service.add", "type": "song", "songId": song_id})
        item_id = answer["made"]
        status, answer = spine.ask("POST", "/api/presenter", {"command": "take", "itemId": item_id, "slide": 1})
        check(status == 200 and answer["live"]["slide"] == 1, "a slide is taken through the spine")
        status, live = spine.ask("GET", f"/api/presenter/live?since=0&key={key}", token=False)
        check(status == 200 and live["slide"]["text"].startswith("Thou changest"), "a screen reads what is live with the output key alone")
        check(spine.ask("GET", "/api/presenter/live?since=0&key=wrong", token=False)[0] == 401, "a wrong output key is refused")
        check(spine.ask("GET", f"/api/presenter?key={key}", token=False)[0] == 401, "the output key cannot read the operator's state")
        check(spine.ask("POST", f"/api/presenter?key={key}", {"command": "clear"}, token=False)[0] == 401, "and cannot change anything")
        check(spine.ask("POST", "/api/presenter", {"command": "launch"})[0] == 400, "an unknown action is refused")
        rev = spine.ask("GET", "/api/presenter")[1]["rev"]
        status, seen = spine.ask("POST", "/api/presenter/preview", {"text": "Title: P\nOrder: C V1 C\n\n[Verse 1]\na\nb\nc\n\n[Chorus]\nla\n"})
        check(status == 200 and [x["label"] for x in seen["slides"]] == ["Chorus", "Verse 1", "Verse 1", "Chorus"] and seen["error"] == "",
              "the song editor's preview shows the slides the words make, in their order")
        check(spine.ask("GET", "/api/presenter")[1]["rev"] == rev and len(spine.ask("GET", "/api/presenter")[1]["library"]) == 1,
              "a preview saves nothing")
        status, seen = spine.ask("POST", "/api/presenter/preview", {"text": "Order: V9\n\n[Verse 1]\na\n"})
        check(status == 200 and "no such section" in seen["error"] and seen["slides"] == [], "a preview says what is wrong with the words")
        check(spine.ask("POST", "/api/presenter/preview", {"text": "x"}, token=False)[0] == 401, "a preview needs the pairing token")
        status, answer = spine.ask("POST", "/api/presenter/import?kind=media&name=bg.png", raw=b"\x89PNG fake picture")
        check(status == 200 and answer["file"].endswith(".png"), "a picture is uploaded and named by its content")
        status, _ = spine.ask("GET", f"/api/presenter/media?name={answer['file']}&key={key}", token=False)
        check(status == 200 and spine.inner.answered.getheader("Content-Type") == "image/png", "a screen reads the picture with the output key")
        connection = http.client.HTTPConnection(spine.inner.host, spine.inner.port, timeout=10)
        connection.request("GET", f"/api/presenter/media?name={answer['file']}&key={key}", headers={"Range": "bytes=2-5"})
        response = connection.getresponse()
        check(response.status == 206 and response.read() == b"NG f" and response.getheader("Content-Range").endswith("/17"),
              "media answers byte ranges, so a video can seek and loop")
        connection.close()
        import test_bible
        status, answer = spine.ask("POST", "/api/presenter/import?kind=bible&name=teb.xml", raw=test_bible.ZEFANIA.encode())
        check(status == 200 and answer["bibles"][0]["abbreviation"] == "TEB", "a Bible is imported through the spine")
        status, answer = spine.ask("POST", "/api/presenter/heard", {"text": "my private words, then John three sixteen"})
        check(status == 200 and answer["passages"] == ["John 3:16"], "a transcript line is read for passages through the spine")
        check(spine.ask("POST", "/api/presenter/heard", {"text": "John 3:16"}, token=False)[0] == 401, "and that needs the pairing token")
        check(spine.ask("POST", "/api/presenter/heard", {"text": 5})[0] == 400, "a line that is not text is refused")
        check(spine.ask("GET", "/api/presenter")[1]["heard"][0]["ref"] == "John 3:16", "the operator's page sees the passage heard")
        for page in ("presenter.html", "presenter.js", "presenter-output.html"):
            check(spine.ask("GET", f"/obs/pages/{page}", token=False)[0] == 200, f"the spine serves {page}")
        journal = [json.loads(line) for line in spine.inner.journal.read_text(encoding="utf-8").splitlines()]
        kept = [f for f in Path(spine.inner.folder).rglob("*") if f.is_file() and b"private words" in f.read_bytes()]
        check(kept == [] and "three sixteen" not in json.dumps(journal), f"a transcript line is written to no file, the journal included: {kept}")
        actions = [entry["action"] for entry in journal]
        check("presenter.change" in actions and "presenter.import" in actions, "presenter actions are written to the journal")
        check(all(entry["asked"] == {"bytes": len(SONGSELECT.encode("utf-8"))} or entry["action"] != "presenter.import" or "bytes" in entry["asked"]
                  for entry in journal), "an import's file is not copied into the journal, only its size")
        status, actions_list = spine.ask("GET", "/api/actions")
        check(any(a["name"] == "presenter.change" and a["risk"] == "air" for a in actions_list["actions"]), "the presenter's actions are in the action list")

        # the Looks rehearsal page fetches /api/presenter: a ChordPro file with a tab block sends no
        # tab content to any screen, and keeps its exact source through the spine
        tabbed = "{title: Tab Song}\r\n{c: Verse 1}\r\n[G]First line\r\n{start_of_tab: Intro}\r\ne|--0--|\r\n{end_of_tab}\r\n{soc}\r\n[Em]Chorus\r\n{eoc}\r\n"
        status, answer = spine.ask("POST", "/api/presenter/import?kind=song&name=tabbed.cho", raw=tabbed.encode("utf-8"))
        check(status == 200, "a ChordPro file with a tab block is imported through the spine")
        tab_id = answer["made"]
        status, answer = spine.ask("POST", "/api/presenter", {"command": "service.add", "type": "song", "songId": tab_id})
        tab_item = answer["made"]
        status, answer = spine.ask("POST", "/api/presenter", {"command": "take", "itemId": tab_item, "slide": 0})
        status, full = spine.ask("GET", "/api/presenter")
        check(status == 200 and "e|" not in json.dumps(full["service"]) and "--0--" not in json.dumps(full["service"]),
              "the service state the Looks page fetches carries no tab content")
        status, seen = spine.ask("GET", f"/api/presenter/live?since=0&key={key}", token=False)
        check(status == 200 and "e|" not in json.dumps(seen) and "--0--" not in json.dumps(seen),
              "and neither does the audience's live output")
        status, one = spine.ask("GET", f"/api/presenter/song?id={tab_id}")
        check(status == 200 and one["song"]["source"] == tabbed, "the import's exact source is kept through the spine")
        status, answer = spine.ask("POST", "/api/presenter/import?kind=song&name=half.cho", raw=b"{sot\nWords here\n")
        check(status == 400 and "whole directive" in answer.get("error", ""), "a half-written tab marker is refused by the import API")
        check(len(spine.ask("GET", "/api/presenter")[1]["library"]) == 2, "and the refused import adds nothing to the library")
        status, answer = spine.ask("POST", "/api/presenter", {"command": "song.save", "song": {"text": tabbed}})
        status, one = spine.ask("GET", f"/api/presenter/song?id={answer['made']}")
        check(status == 200 and one["song"]["source"] == tabbed, "a new song pasted as ChordPro through the API keeps its exact source")
        status, answer = spine.ask("POST", "/api/presenter", {"command": "song.save", "song": {"id": tab_id, "text": "{title: Tab Song}\n{sot}\ne|--9--|\n{eot}\nNew words\n"}})
        check(status == 400 and "tab block" in answer.get("error", ""), "saving a tab block into an existing song is refused by the API")
        check(len(spine.ask("GET", "/api/presenter")[1]["library"]) == 3, "and that refusal changes nothing in the library")
    finally:
        spine.inner.stop()
        spine.obs.stop() if hasattr(spine.obs, "stop") else None
        for thing in test_spine.started:
            try:
                thing.stop()
            except Exception:
                pass


def encodings(tmp):
    made = P.Presenter(Path(tmp) / "encodings", None)
    text = "Café\n\nVerse 1\nDieu est fidèle\n"
    if len(text.encode("cp1252")) % 2:
        text += " "
    for name, data in (("cp1252", text.encode("cp1252")), ("utf-8", text.encode("utf-8")), ("utf-16", text.encode("utf-16"))):
        song = made.songs[made.import_song("song.txt", data)]
        check(song["title"] == "Café" and "fidèle" in song["sections"][0]["text"], f"a {name} song file keeps its accents")


OPENLYRICS = """<?xml version="1.0" encoding="UTF-8"?>
<song xmlns="http://openlyrics.info/namespace/2009/song" version="0.9" createdIn="Test">
  <properties>
    <titles><title>Morning Light</title><title lang="es">Luz</title></titles>
    <authors><author>A. Writer</author><author type="music">B. Composer</author></authors>
    <copyright>2020 Example Music</copyright>
    <ccliNo>1234567</ccliNo>
    <key>G</key>
    <verseOrder>v1 c v2 c b c</verseOrder>
  </properties>
  <lyrics>
    <verse name="v1" xml:lang="en">
      <lines><chord root="G"/>Morning comes <tag name="b">across</tag> the hills<br/>Every <chord root="C" structure="maj7"/>shadow flees</lines>
      <lines><comment>softly</comment>Light is here</lines>
    </verse>
    <verse name="v1" xml:lang="es"><lines>La luz viene</lines></verse>
    <verse name="c" xml:lang="en"><lines>Sing it <chord name="D/F#"/>out<br/>Sing it loud</lines></verse>
    <verse name="v2" xml:lang="en"><lines>Second verse words</lines></verse>
    <verse name="b" xml:lang="en"><lines>Bridge words</lines></verse>
  </lyrics>
</song>"""

SONGPRO = """@title=Harbor Song
@artist=C. Sailor
@key=D
!ccli=7654321

# Verse 1
[D]Out on the [A]water
We [G]sail tonight

> Whistle the melody here
| [G] | [D] | [A] |

# Chorus
|-8--10--12-|
[G]Harbor lights, [D]bring us home
"""


def song_formats(tmp):
    made = P.Presenter(Path(tmp) / "formats", None)
    song = made.songs[made.import_song("morning.xml", OPENLYRICS.encode("utf-8"))]
    labels = [s["label"] for s in song["sections"]]
    check(song["title"] == "Morning Light" and song["ccli"] == "1234567" and song.get("key") == "G",
          "an OpenLyrics song keeps its title, CCLI number and key")
    check(song["author"] == "A. Writer, B. Composer" and song["copyright"] == "2020 Example Music",
          "an OpenLyrics song keeps its authors and copyright")
    check(labels == ["Verse 1", "Chorus", "Verse 2", "Bridge"], f"OpenLyrics verse names become sections: {labels}")
    first = song["sections"][0]["text"]
    check("Morning comes across the hills\nEvery shadow flees" in first and "Light is here" in first and "softly" not in first,
          "OpenLyrics lines keep their breaks and formatting words, and drop comments")
    check("La luz" not in json.dumps(song), "an OpenLyrics translation into a second language is left out")
    check("Cmaj7" in song["sections"][0].get("chart", "") and "D/F#" in song["sections"][1].get("chart", ""),
          "OpenLyrics chords (0.8 names and 0.9 roots) go to the chord chart, not the words")
    check("[" not in first, "no chord brackets are left in OpenLyrics words")
    check([song["sections"][i]["label"] for i in P.resolve_order(song)] == ["Verse 1", "Chorus", "Verse 2", "Chorus", "Bridge", "Chorus"],
          "the OpenLyrics verse order becomes the song's order")
    check(refused(lambda: made.import_song("bad.xml", b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><song xmlns="http://openlyrics.info/namespace/2009/song"><lyrics/></song>'), "entities"),
          "an OpenLyrics file that declares entities is refused")
    check(refused(lambda: made.import_song("broken.xml", b'<song xmlns="http://openlyrics.info/namespace/2009/song"><lyrics>'), "well-formed"),
          "a broken OpenLyrics file is refused with a reason")

    def openlyrics(verses, root=""):
        text = f'<song xmlns="http://openlyrics.info/namespace/2009/song" version="0.9"{root}><properties><titles><title>T</title></titles></properties><lyrics>{verses}</lyrics></song>'
        return [(s["label"], s["text"]) for s in made.songs[made.import_song("t.xml", text.encode("utf-8"))]["sections"]]

    def verse(name, words, lang=""):
        return f'<verse name="{name}"' + (f' xml:lang="{lang}"' if lang else "") + f"><lines>{words}</lines></verse>"

    check(openlyrics(verse("v1", "\n      Alpha beta\n      gamma<br/>\n      delta\n    ")) == [("Verse 1", "Alpha beta gamma\ndelta")],
          "line breaks in the OpenLyrics XML itself are spaces; only <br/> starts a new line")
    english = [("Verse 1", "One"), ("Verse 2", "Two")]
    check(openlyrics(verse("v1", "One") + verse("v1", "Eins", "de") + verse("v2", "Zwei", "de") + verse("v2", "Two")) == english,
          "OpenLyrics verses with no language are the original, whichever order the translations come in")
    check(openlyrics(verse("v1", "Eins", "de") + verse("v1", "One", "en") + verse("v2", "Two"), ' xml:lang="en"') == english,
          "the OpenLyrics song's own language is kept when a translation comes first")
    check(openlyrics(verse("v1", "Uno", "es") + verse("v1", "One", "en")) == [("Verse 1", "Uno")],
          "with every OpenLyrics verse marked and no song language, the first verse's language is kept")

    def imported(name, text):
        song = made.songs[made.import_song(name, text.encode("utf-8"))]
        return song, [(x["label"], x["text"], x.get("chart", x["text"])) for x in song["sections"]]

    def openlyrics_song(lines, props="", name="v1"):
        return ('<song xmlns="http://openlyrics.info/namespace/2009/song" version="0.9"><properties><titles><title>T</title></titles>'
                + props + f'</properties><lyrics><verse name="{name}"><lines>{lines}</lines></verse></lyrics></song>')

    alone, got = imported("alone.xml", openlyrics_song('<chord root="D"/><br/>Words here<br/>Last line<br/><chord root="G"/><chord root="A"/>', "<verseOrder>v1</verseOrder>"))
    check(got == [("Verse 1", "Words here\nLast line", "[D]Words here\nLast line[G][A]")],
          f"an OpenLyrics chord on a line of its own stays with the words beside it: {got}")
    again = P.check_song(P.finish(P.parse_song(P.song_text(alone))))
    check(again["sections"] == alone["sections"], "that song reads back the same after the editor")
    _, got = imported("alone.sng", "@title=T\n# Verse 1\n[D]\nWords here\n\n[A] [G]\nMore [x9]words\n# Intro\n[G] [D]\n")
    check(got == [("Verse 1", "Words here\n\nMore words", "[D]Words here\n\n[A][G]More words")],
          f"a SongPro chord on a line of its own stays with the words, and a part with no words is left out: {got}")
    song, got = imported("copyright.xml", openlyrics_song("Words here", "<copyright>2026 Example Publishing\n    © Example Music</copyright><verseOrder>i v1</verseOrder>"))
    check(song["copyright"] == "2026 Example Publishing © Example Music" and got[0][1] == "Words here",
          "a copyright over several lines is one line, and the words are kept")
    check(P.resolve_order(song) == [0], "an OpenLyrics order skips a part that has no words")
    odd, got = imported("lookalike.xml", openlyrics_song("Chorus<br/>© sung line<br/>Key: G<br/>A"))
    check(got == [("Verse 1", "Chorus\n© sung line\nKey: G\nA", "Chorus\n© sung line\nKey: G\nA")],
          f"OpenLyrics words that look like headings, credits or chords are still words: {got}")
    P.do_song_save(made, {"song": {"id": odd["id"], "text": made.song(odd["id"])["text"]}}, [])
    check(made.songs[odd["id"]]["sections"] == odd["sections"], "and saving that song from the editor unchanged keeps every line")
    slash = P.check_song(dict(odd, sections=[{"label": "Verse 1", "text": "\\\\Words\n[Chorus]\nccli song of ours\n(c) line\n  Bridge 2\nplain", "cue": None}]))
    check(P.check_song(P.finish(P.parse_song(P.song_text(slash))))["sections"] == slash["sections"], "words with their own backslash or brackets come back the same too")
    check("\\" not in made.song(alone["id"])["text"], "ordinary songs show no backslashes in the editor")
    _, got = imported("twice.sng", "@title=T\n# Chorus\nOne\n# Chorus\nTwo\n# Chorus 1\nThree\n")
    check([g[1] for g in got] == ["One", "Two", "Three"] and len({g[0] for g in got}) == 3, f"SongPro parts with the same name are numbered: {got}")

    harbor = made.songs[made.import_song("harbor.sng", SONGPRO.encode("utf-8"))]
    check(harbor["title"] == "Harbor Song" and harbor["author"] == "C. Sailor" and harbor.get("key") == "D" and harbor["ccli"] == "7654321",
          "a SongPro song keeps its title, artist, key and CCLI number")
    check([s["label"] for s in harbor["sections"]] == ["Verse 1", "Chorus"], "SongPro # headings become sections")
    verse = harbor["sections"][0]["text"]
    check(verse.startswith("Out on the water\nWe sail tonight") and "Whistle" not in verse and "|" not in verse,
          "SongPro words keep their lines and drop comments, measures and tablature")
    check(harbor["sections"][1]["text"].strip() == "Harbor lights, bring us home", "SongPro chords leave the words")
    unnamed = made.songs[made.import_song("unnamed.txt", b"@artist=Someone\n# Verse\n[G]Words here\n")]
    check(unnamed["title"] == "unnamed" and unnamed["author"] == "Someone", "a SongPro file with no title is named after its file")
    check(refused(lambda: made.import_song("beamer.sng", b"#LangCount=1\n#Title=Old\n---\nVerse 1\nWords\n"), "SongBeamer"),
          "a SongBeamer .sng file is refused and says so")
    cho = made.songs[made.import_song("c.cho", b"{title: Chord Song}\n# a comment\n[G]Words of it\n")]
    check(cho["title"] == "Chord Song", "a ChordPro file with # comments is still read as ChordPro")


def editor_round_trip(tmp):
    """Any words a song can hold come back from the editor's text exactly as they were."""
    pieces = ["{c: softly}", "{title: X}", "{soc}", "{t:x}", " {comment: hi", "{eoc}", "{", "{x: y}", "sing {c: softly} now", "[Selah]", "[Verse 1]", "[Chorus] cue 1:60", "[G]", "[G] [D]",
              "[G]Holy [D/F#]Lord", "[Amen] and [G]amen", "Chorus", "Verse 2:", "Ver\u017fe", "Br\u0131dge 1", "Blank", "A", "G  D  Em", "| G | D |", "A x2", "\u00a9 2020 Me", "(c) Me", "(C) Me",
              "CCLI Song # 123", "CCLI License 5", "Note: reproduction", "For use solely with the SongSelect", "Title: no", "Order: V1 C", "Key: G", "Lines: 3", "Author# x", "\\", "\\Chorus",
              "\\\\{c: x}", "# not a comment", "#", "@title=x", "> softly", "|--3--|", "*", "...", "\u266a", "two  spaces", "<lines>"]
    around = ["", "", "", " ", "\t", "   ", "\u00a0", "\u3000", "\u200b", "\ufeff", "\x0b", "\x1f", "\x85", "\x02"]
    pick, wrong, crashed = random.Random(56), [], []
    for _ in range(4000):
        def line():
            kind = pick.random()
            return pick.choice(around) if kind < 0.15 else pick.choice(around) + pick.choice(pieces) + pick.choice(["", "", " " + pick.choice(pieces)]) + pick.choice(around)
        song = {"title": pick.choice(["T", *pieces]), "author": pick.choice(["", *pieces]), "copyright": pick.choice(["", *pieces]), "ccli": "", "order": "", "lines": pick.choice([0, -1, 2]),
                "sections": [{"label": f"{kind} {n}", "text": "w" + pick.choice(["\n", "\r\n", "\n\n", "\u2028"]).join(line() for _ in range(pick.randint(1, 5)))}
                             for n, kind in enumerate(pick.choices(["Verse", "Chorus", "Tag"], k=pick.randint(1, 3)), 1)]}
        for section in song["sections"]:
            section["text"] = section["text"][1:] if any(c.isalpha() for c in section["text"][1:]) else section["text"]
        try:
            before = P.check_song(song)
            after = P.check_song(P.finish(P.parse_song(P.song_text(before))))
        except Exception as error:
            crashed.append(f"{type(error).__name__}: {error} from {song['sections']}")
            continue
        if before != after:
            wrong.append((before, after))
    check(not crashed, f"the editor reads back every song it is given: {len(crashed)} of 4000 failed, such as {crashed[:1]}")
    check(not wrong, f"a song is the same after the editor: {len(wrong)} of 4000 changed, such as {[[s['text'] for s in x['sections']] + [x['title']] for x in (wrong or [((),) * 2])[0] if x]}")
    pasted = P.parse_song("{title: T}\n{soc}\n[G]Hey {c: x} you\n{eoc}\n\\{c: softly}\n")
    check(pasted["title"] == "T" and pasted["sections"][0]["label"] == "Chorus" and pasted["sections"][0]["text"] == "Hey {c: x} you\n{c: softly}",
          f"real ChordPro pasted in the editor is still read, with an escaped line kept: {pasted}")
    check(P.parse_song("Title: T\n\n[Verse 1]\nOne\n  {c: Verse 2}\nTwo\n")["sections"][1]["label"] == "Verse 2", "a directive typed under SHOWTIME's own headings still works")


def format_rules(tmp):
    """The rest of the OpenLyrics and SongPro rules: nothing sung is lost, repeated by mistake or put out of order."""
    head = '<song xmlns="http://openlyrics.info/namespace/2009/song" version="0.9"%s><properties><titles>%s</titles>%s</properties><lyrics>'

    def xml(verses, order="", lang="", titles="<title>T</title>"):
        order = f"<verseOrder>{order}</verseOrder>" if order else ""
        song = P.check_song(songformats.read_openlyrics(head % (lang, titles, order) + verses + "</lyrics></song>"))
        return song, [(s["label"], s["text"]) for s in song["sections"]]

    def refused(verses):
        began = time.process_time()
        try:
            xml(verses)
            return ""
        except (songformats.SongFormatError, P.PresenterError) as error:
            return str(error) if time.process_time() - began < 2 else "slow"
        except Exception as error:   # anything else is a crash
            return type(error).__name__

    _, got = xml('<verse name="v1"><lines repeat="2"><chord root="G"/>Holy<br/>Lord</lines><lines>Amen</lines></verse>')
    check(got == [("Verse 1", "Holy\nLord\n\nHoly\nLord\n\nAmen")], f"lines marked repeat are written out: {got}")
    for times in ("", "0", "1", "-2", "two"):
        _, got = xml(f'<verse name="v1"><lines repeat="{times}">Holy</lines></verse>')
        check(got == [("Verse 1", "Holy")], f"repeat {times!r} sings the lines once: {got}")
    for times in ("21", "9" * 5000):
        check("repeat" in refused(f'<verse name="v1"><lines repeat="{times}">Holy</lines></verse>'), f"a repeat of {times[:4]} is refused with a reason")
    check("long" in refused("".join(f'<verse name="v1"><lines repeat="20">{"la " * 300}{n}</lines></verse>' for n in range(3000))), "repeats cannot make a song past the size limit")
    song, got = xml('<verse name="v1a"><lines>One</lines></verse><verse name="v1b"><lines>Two</lines></verse><verse name="c"><lines>Hey</lines></verse>', "V1, c v1b")
    check([song["sections"][i]["text"] for i in P.resolve_order(song)] == ["One", "Two", "Hey", "Two"], f"an order naming a verse sings all its parts: {song['order']}")
    _, got = xml('<verse name="v1"><lines>One</lines></verse><verse name="v1"><lines>One</lines></verse><verse name="v1"><lines>More</lines></verse>')
    check(got == [("Verse 1", "One\n\nMore")], f"a name used twice keeps the words of both: {got}")
    _, got = xml('<verse name="v1" lang="en"><lines>One</lines></verse><verse name="v1" lang="es"><lines>Uno</lines></verse><verse name="v2" lang="es"><lines>Dos</lines></verse>', lang=' xml:lang="en"')
    check(got == [("Verse 1", "One"), ("Verse 2", "Dos")], f"a verse only in another language is sung in it: {got}")
    song, got = xml('<verse name="v1" lang="he" translit="en"><lines>Shalom</lines></verse><verse name="v1" lang="he"><lines>\u05e9\u05dc\u05d5\u05dd</lines></verse>', lang=' xml:lang="he"',
                    titles='<title lang="en">Peace</title><title lang="he" translit="en">Shalom</title><title lang="he">\u05e9\u05dc\u05d5\u05dd</title>')
    check(got == [("Verse 1", "\u05e9\u05dc\u05d5\u05dd")] and song["title"] == "\u05e9\u05dc\u05d5\u05dd", f"a spelling-out in other letters gives way to the words: {song['title']} {got}")
    _, got = xml('<verse><lines>One</lines></verse><verse name="v1"><lines>Two</lines></verse><verse><lines>Three</lines></verse>')
    check([text for _, text in got] == ["One", "Two", "Three"], f"verses with no name keep their words: {got}")
    _, got = xml('<verse name="v1"><lines><line>One</line><line>Two <chord name="G"/>words</line></lines><lines><line>Three</line></lines></verse>')
    check(got == [("Verse 1", "One\nTwo words\n\nThree")], f"the older <line> starts a new line: {got}")
    _, got = xml('<verse name="v1">Loose<lines>One<!-- note --> more<comment>softly</comment><tag name="b"> bold</tag></lines>after</verse>')
    check(got == [("Verse 1", "Loose\n\nOne more bold\n\nafter")], f"words outside <lines>, comments and tags: {got}")
    song, got = xml('<instrument name="i"><lines><beat><chord root="G"/></beat></lines></instrument><verse name="v1"><lines part="men" break="optional">One</lines></verse>', "i v1")
    check(got == [("Verse 1", "One")] and song["order"] == "Verse 1", f"an instrument part has nothing to sing: {got} {song['order']}")
    for structure, chord in (("power", "G5"), ("halfdim7", "Gm7b5"), ("minmaj7", "Gmmaj7"), ("aug7", "Gaug7"), ("maj6", "G6"), ("dom9b", "G7b9"), ("min11", "Gm"), ("m3-5-m7", "Gm"), ("3-5", "G")):
        song, _ = xml(f'<verse name="v1"><lines><chord root="G" structure="{structure}">One</chord></lines></verse>')
        check(song["sections"][0].get("chart") == f"[{chord}]One", f"structure {structure}: {song['sections'][0].get('chart')}")

    def pro(text):
        try:
            song = P.check_song(songformats.read_songpro(text))
        except (songformats.SongFormatError, P.PresenterError) as error:
            return [], [str(error)]
        return [(s["label"], s["text"]) for s in song["sections"]], [song["sections"][i]["text"] for i in P.resolve_order(song)]
    got, sung = pro("@title=T\n@stray\n# Verse\nOne\nE|--0--|\n|-3-|\n B|---|\n| [G] [D] |\n> softly\n# Chorus\nHey\n# Verse\nTwo\n# chorus\n# Outro\n| [G] |\n")
    check(got == [("Verse", "One"), ("Chorus", "Hey"), ("Verse 2", "Two")], f"SongPro tablature, measures and notes are not sung: {got}")
    check(sung == ["One", "Hey", "Two", "Hey"], f"a SongPro heading alone sings that section again: {sung}")
    check(pro("@title=T\n# Chorus\n# Verse\nOne\n")[1] == ["One"], "a heading with no words anywhere adds nothing")

    def v(name, words, more=""):
        return f'<verse name="{name}"{more}><lines>{words}</lines></verse>'

    def sings(verses, order="", lang="", **more):
        try:
            song, _ = xml(verses, order, lang, **more)
        except Exception as error:
            return type(error).__name__, str(error)[:80]
        return [song["sections"][i]["text"] for i in P.resolve_order(song)]
    de = ' lang="de"'
    en, es, english = ' lang="en"', ' lang="es"', ' xml:lang="en"'
    for what, got, want in (
            ("a translation in a song that states no language is left out", sings(v("v1", "Graca") + v("c", "Santo") + v("v1", "Grace", en) + v("c", "Holy", en), "v1 c v1"), ["Graca", "Santo", "Graca"]),
            ("a chorus written out twice is sung once each time", sings(v("v1", "One") + v("c", '<chord root="G"/>Hey, you') + v("v2", "Two") + v("c", "Hey you"), "v1 c v2 c"), ["One", "Hey, you", "Two", "Hey, you"]),
            ("a translation split into parts is left out", sings(v("v1", "One<br/>Two", en) + v("v1a", "Uno", es) + v("v1b", "Dos", es), lang=english), ["One\nTwo"]),
            ("a translation in one part does not replace the parts", sings(v("v1a", "One", en) + v("v1b", "Two", en) + v("v1", "Uno dos", es), "v1", english), ["One", "Two"]),
            ("a translated chorus with no number is left out", sings(v("c1", "Hey", en) + v("c", "Oye", es), lang=english), ["Hey"]),
            ("an intro in the order is not the interlude", sings('<instrument name="i"><lines><beat><chord root="G"/></beat></lines></instrument>' + v("v1", "One") + v("in", "Between"), "i v1 in v1"), ["One", "Between", "One"]),
            ("c in the order sings c1", sings(v("v1", "One") + v("c1", "Hey") + v("v2", "Two"), "v1 c v2 c"), ["One", "Hey", "Two", "Hey"]),
            ("c1 in the order sings c", sings(v("v1", "One") + v("c", "Hey"), "v1 c1"), ["One", "Hey"]),
            ("a region of the song's language is that language", sings(v("v1", "Eins", ' lang="de"') + v("v1", "One", en), lang=' xml:lang="en-US"'), ["One"]),
            ("two regions of it are not both sung", sings(v("v1", "Color", ' lang="en-US"') + v("v1", "Colour", ' lang="en-GB"'), lang=english), ["Color"]),
            ("line elements with breaks between them", sings('<verse name="v1"><lines><line>One</line><br/><line>Two</line>loose<line>Three</line></lines></verse>'), ["One\nTwo\nloose\nThree"]),
            ("a verse with no lines element", sings('<verse name="v1">Amazing <chord root="G"/>grace<br/>how <tag name="b">sweet</tag> the sound</verse>'), ["Amazing grace\nhow sweet the sound"]),
            ("one verse with no language, first in German", sings(v("v1", "Eins", de) + v("v1", "One", en) + v("v2", "Zwei", de) + v("v2", "Two", en) + v("b", "Halleluja"), "v1 v2 b"), ["One", "Two", "Halleluja"]),
            ("one verse with no language, mixed", sings(v("v1", "One", en) + v("v1", "Eins", de) + v("v2", "Zwei", de) + v("v2", "Two", en) + v("b", "Halleluja")), ["One", "Two", "Halleluja"]),
            ("verses with a language and no name", sings('<verse lang="en"><lines>One</lines></verse><verse lang="en"><lines>Two</lines></verse>' + v("c", "Hey")), ["One", "Two", "Hey"]),
            ("a translation in a song that states the wrong language is left out", sings(v("v1", "Graca") + v("c", "Santo") + v("v1", "Grace", en) + v("c", "Holy", en), "v1 c v1", english), ["Graca", "Santo", "Graca"]),
            ("a chord-only chorus beside c1", sings(v("v1", "One") + v("c", '<chord root="G"/>') + v("c1", "Hey"), "v1 c"), ["One", "Hey"]),
            ("a verse of only chords gives way to one with words", sings(v("v1", '<chord root="G"/>', en) + v("v1", "Uno", es), lang=english), ["Uno"]),
            ("a verse with no words gives way to one with words", sings(v("v1", "", en) + v("v1", "Uno", es), lang=english), ["Uno"]),
            ("a verse of symbols", sings(v("v1", "One") + v("b", "\u266a \u2026"), "v1 b"), ["One", "\u266a \u2026"]),
            ("verses that differ in a vowel sign", sings(v("v1", "\u0939\u093f") + v("v1", "\u0939\u0940")), ["\u0939\u093f\n\n\u0939\u0940"]),
            ("a very long verse number", sings(v("v" + "1" * 5000, "One")), ["One"])):
        check(got == want, f"{what}: {got}")
    song, _ = xml(v("v1", "One"), titles='<title lang="cs">Deset tisic</title><title lang="en">Ten thousand</title></titles><authors><author type="words">John Newton</author>'
                  '<author type="music">John Newton</author><author type="translation" lang="cs">Jan Novak</author></authors><titles><title lang="de">x</title>')
    check((song["title"], song["author"]) == ("Deset tisic", "John Newton"), f"title and authors: {song['title']}, {song['author']}")
    check("deep" in refused('<verse name="v1"><lines>' + "<tag>" * 2000 + "One" + "</tag>" * 2000 + "</lines></verse>"), "elements nested thousands deep are refused with a reason")
    check(refused('<verse name="v1"><lines repeat="20">' + "<br/>" * 200000 + "x</lines></verse>") == "", "a run of blank lines is one blank line")
    check("sections" in refused("<verse/>" * 1000000), "a million verses are refused quickly")

    for order, verses in (("b " * 200000, "".join(v(f"v{n}", f"w{n}") for n in range(1, 60))), ("b " * 3000, v("c", "x") + "".join(v(f"v{n}", "[H7]") for n in range(4900)))):
        began = time.process_time()
        song, _ = xml(verses, order)
        check(time.process_time() - began < 1.5, f"a long order is read quickly: {time.process_time() - began:.1f} s")
    got, sung = pro("@title=T\n# Chorus\nHey\n# Chorus\n[G] [D]\n# Verse\nOne\n# Chorus:\n")
    check(sung == ["Hey", "One", "Hey"], f"a heading alone after a chord-only one: {sung}")
    got, sung = pro("@title=T\n# Verse 1\nOne\n# Verse 1\n| [G] [D] |\n# Verse 2\nTwo\n")
    check(sung == ["One", "Two"], f"a heading over measures is not sung again: {sung}")
    for heading in ("Foo : :", "Chorus with every single voice nowx abc"):
        got, sung = pro(f"@title=T\n# {heading}\nOne\n# {heading}\nTwo\n# {heading}\n")
        check(sung == ["One", "Two", "Two"], f"an odd heading that comes back imports: {sung}")
    got, _ = pro("@title=T\n# Verse\nOne\ne|0--2--|\nB |--3--|\nE:|--1--|\nD|x-----|\n")
    check(got == [("Verse", "One")], f"tablature in its usual forms is not sung: {got}")
    for name, text in (("attribute", "@title=x" + " " * 24000 + "y\nOne"), ("blank lines", "\n" * 36000 + "a"), ("brackets", "# V\n" + "[Hello]\n" * 500000)):
        began = time.process_time()
        try:
            songformats.looks_like_songpro(text) and songformats.read_songpro(text)
        except songformats.SongFormatError:
            pass
        check(time.process_time() - began < 1, f"a long SongPro file is read or refused quickly: {name}")


def bracketed_words(tmp):
    """Words sung in square brackets stay words in every format. Chords still become chords, and
    marks that look like a chord SHOWTIME can't use are left out without leaving a blank line."""
    made = P.Presenter(Path(tmp) / "brackets", None)
    xml = ('<song xmlns="http://openlyrics.info/namespace/2009/song" version="0.9"><properties><titles><title>T</title></titles>'
           '</properties><lyrics><verse name="v1"><lines>%s</lines></verse></lyrics></song>')
    forms = {"OpenLyrics": ("t.xml", lambda lines: xml % "<br/>".join(lines)),
             "SongPro": ("t.sng", lambda lines: "@title=T\n# Verse 1\n" + "\n".join(lines) + "\n"),
             "ChordPro": ("t.cho", lambda lines: "{title: T}\n{sov: Verse 1}\n" + "\n".join(lines) + "\n{eov}\n")}
    cases = [
        ("a bracketed word on its own line is sung", ["One", "[Selah]", "Two"], "One\n[Selah]\nTwo"),
        ("a bracketed word at the start is sung", ["[Selah]", "Two"], "[Selah]\nTwo"),
        ("bracketed words inside a line are sung", ["Sing [Selah] now [oh yeah]"], "Sing [Selah] now [oh yeah]"),
        ("a longer bracketed line is sung", ["One", "[Repeat it once more]", "Two"], "One\n[Repeat it once more]\nTwo"),
        ("bracketed words beside chords are sung", ["[G]One [Amen] [D]two"], "One [Amen] two"),
        ("a line of chords leaves no words and no gap", ["One", "[G] [D/F#]", "Two"], "One\nTwo"),
        ("a chord line before a bracketed word keeps both", ["One", "[G]", "[Selah]", "Two"], "One\n[Selah]\nTwo"),
        ("marks that are not sung leave no gap", ["One", "[N.C.]", "[x2]", "[|]", "[H7]", "[G - D]", "Two [E\u266d]now"], "One\nTwo now"),
    ]
    for form, (name, write) in forms.items():
        for what, lines, words in cases:
            song = made.songs[made.import_song(name, write(lines).encode("utf-8"))]
            got = [s["text"] for s in song["sections"]]
            check(got == [words] and len(P.song_slides(song, 0)) == 1, f"{form}: {what}: {got}")
            again = P.check_song(P.finish(P.parse_song(P.song_text(song))))
            check(again["sections"] == [{k: v for k, v in s.items()} for s in song["sections"]], f"{form}: {what}, and the editor keeps it")
    charts = [made.songs[made.import_song(name, write(["One", "[G] [D/F#]", "Two"]).encode("utf-8"))]["sections"][0].get("chart")
              for name, write in forms.values()]
    check(charts == ["One\n[G][D/F#]Two"] * 3, f"a line of chords goes to the next line's chart in every format: {charts}")
    odd = made.songs[made.import_song("odd.xml", (xml % 'One<br/><chord name="Zz"/><br/><chord root="H"/>Two').encode("utf-8"))]
    check([s["text"] for s in odd["sections"]] == ["One\nTwo"], "an OpenLyrics chord SHOWTIME can't read never turns into words")
    named = made.songs[made.import_song("n.cho", b"{title: T}\n[Verse 1 (soft)]\nOne\n[Chorus]\nTwo\n")]
    check([(s["label"], s["text"]) for s in named["sections"]] == [("Verse 1 (soft)", "One"), ("Chorus", "Two")],
          "a ChordPro line that names a section in brackets is still its heading")
    # In SongPro and ChordPro brackets hold chords, so every way of writing one is kept off the screens.
    marks = ["CMaj7", "Cma7", "Ami7", "am", "D/f#", "Es", "C\u25b37", "Em7 (add9)", "Do", "Rem", "Sol", "IV", "vi", "b7",
             "n.c.", "No chord", "X2", "2X", "(x2)", "Repeat 2x", "*Rit.",
             "Repeat", "D.C. al Fine", "D.S.", "Capo 2", "2nd time only", "I V vi IV", "Em7 A D/F#",
             "N/C", "(N.C.)", "N.C. x2", "G N.C.", "G x2", "G D (x2)", "G (hold)", "4 bars", "G.", "G...", "G!", "G~", "G->D", "G\u2192D",
             "C major", "A minor", "Bflat", "F sharp", "R\u00e9b", "D\u00f3", "B\u266e", "Capo: 2", "Key: G", "Key change to G", "Key of G, capo 2",
             "Break", "Guitar Break", "Musical Break", "Breakdown", "Riff", "Build", "Middle 8", "Pre", "Ch", "Ad lib", "Rit.", "Hold", "Stop",
             "Do Sol", "Lam Fa", "Sol x2", "am em", "g d", "riff in G", "End on G", "G 2 beats", "Let ring", "Drums only", "Last time", "Segno", "Written by John Smith", "CCLI Song 1234", "Copyright notice"]
    song = made.songs[made.import_song("t.xml", (xml % "[Hmm] [Hm] [Sol] [I Am] one<br/>two").encode("utf-8"))]
    check(song["sections"][0]["text"] == "[Hmm] [Hm] [Sol] [I Am] one\ntwo", f"OpenLyrics: brackets are words, its chords are tags: {song['sections']}")
    for form in ("SongPro", "ChordPro"):
        name, write = forms[form]
        shown = [m for m in marks if [s["text"] for s in made.songs[made.import_song(name, write([f"[{m}]Amazing grace", "how sweet"]).encode("utf-8"))]["sections"]]
                 != ["Amazing grace\nhow sweet"]]
        check(not shown, f"{form}: other ways to write a chord never reach the words: {shown}")
        kept = [w for w in ["Selah", "Amen", "Hmm", "His", "Dad", "Oh", "Hey", "No", "Come", "all ye", "He is", "I am", "I Am", "I do", "la la la", "Oh oh oh", "Do re mi", "Selah x2", "I hold", "Hold me", "Break my heart", "chorus of angels", "Hook and line", "All the time",
                                  "Every knee will bow and sing the chorus"]
                if made.songs[made.import_song(name, write([f"One [{w}]", "two"]).encode("utf-8"))]["sections"][0]["text"] != f"One [{w}]\ntwo"]
        check(not kept, f"{form}: short bracketed words are still words: {kept}")
    cho = lambda text: [(s["label"], s["text"].strip(), s.get("chart")) for s in made.songs[made.import_song("c.cho", ("{title: T}\n" + text).encode())]["sections"]]
    got = cho("[Verse 1]\nOne\n\n[Chorus 1]\nHey\n\n[Verse 2]\nTwo\n\n[Chorus 1]\nHey\n")
    check([w for _, w, _ in got] == ["One", "Hey", "Two", "Hey"], f"a ChordPro heading that comes back does not stop the import: {got}")
    got = cho("[Chorus (all the voices together, and louder)]\nHey\n" * 3)
    check([w for _, w, _ in got] == ["Hey"] * 3, f"a long heading that comes back does not stop the import: {got}")
    got = cho("[Verse 1]\nEm C\n[G] [D]\n\n[Chorus]\nHey\n")
    check([w for _, w, _ in got][-1] == "Hey" and "Em" not in "".join(w for _, w, _ in got), f"a row of plain chords before bracketed ones is not shown: {got}")
    got = cho("{c: Verse 1}\nEm             D\nHoly, holy is Your name\nG        D        Em       C\nYahweh\n[G] [D]\n\n{c: Chorus}\nHey\n")
    check(got[0][1] == "Holy, holy is Your name\nYahweh" and got[0][2].endswith("[Em][C][G][D]"), f"bracketed chords after a row that is wider than its words: {got}")
    got = cho("[Verse 1]\nG        D        Em\n[C] [D]\nYahweh\n")
    check(got[0][1] == "Yahweh", f"bracketed chords between such a row and its words: {got}")
    got = cho("One\nwords\n\n[Refrain]\nHey\nhey\n\nTwo\nwords\n\nThree\nwords\n")
    check([(l, w) for l, w, _ in got] == [("Verse 1", "One\nwords"), ("Refrain", "Hey\nhey"), ("Verse 2", "Two\nwords"), ("Verse 3", "Three\nwords")],
          f"only the refrain is named: {got}")
    got = cho("[Intro] [G] [D]\n\nOne\n\n[Chorus]\nHey\n\nTwo\n\n[Chorus]\nHey\n")
    check([(l, w) for l, w, _ in got] == [("Verse 1", "One"), ("Chorus 1", "Hey"), ("Verse 2", "Two"), ("Chorus 2", "Hey")],
          f"an intro and a chorus are named: {got}")
    got = cho("[Verse 1]\nOne\n[Join the chorus]\n[My refrain]\nthe [angel chorus] sings\n")
    check(got[0][1] == "One\n[Join the chorus]\n[My refrain]\nthe [angel chorus] sings", f"phrases with a section word are sung: {got}")
    for heading in ("Pre Chorus", "PreChorus", "Repeat Chorus", "Musical Interlude", "Guitar Solo 1", "Final Chorus x2", "Verse 2 - Women only",
                    "Chorus 1 (All voices together)", "Repeat Verse 1 and Chorus",
                    "Chorus 1 (All voices together, then women only please)", "Verse 1a", "Bridge 1a", "Chorus A",
                    "Verse One", "Verse I", "Bridge II", "Vs 1", "PC", "Down Chorus", "Verse 2 Women", "Acapella Chorus", "Verse 1 | Leader",
                    "Verse 1 = Men", "Chorus w/ band", "Verso 1", "Estrofa 2", "Coro", "Puente", "Final", "Refr\u00e3o", "Ponte", "Strophe 1",
                    "Br\u00fccke", "Schluss", "Couplet 1", "Pont", "Refrein", "Brug", "Vers 2", "Refr\u00e4ng", "Brygga", "Fin"):
        got = cho(f"[Verse 1]\nOne\n\n[{heading}]\nTwo\n")
        check([w for _, w, _ in got] == ["One", "Two"] and got[1][0] != "Verse", f"[{heading}] heads a ChordPro section and is not sung: {got}")
    got = cho("[Intro] [G] [D]\n\n[Verse 1]\nOne\n")
    check([(l, w) for l, w, _ in got] == [("Intro", ""), ("Verse 1", "One")] and got[0][2] == "[G] [D]", f"a heading and its chords on one line: {got}")
    got = cho("[Verse 1] [G]Amazing [D]grace\nhow sweet\n")
    check([(l, w) for l, w, _ in got] == [("Verse 1", "Amazing grace\nhow sweet")], f"a heading and words on one line: {got}")
    got = cho("[Verse 1]\nOne\n[G] [D]\n[Selah]\n[Em]\n\nTwo\n")
    check([(l, w) for l, w, _ in got] == [("Verse 1", "One\n[Selah]\n\nTwo")] and got[0][2] == "One\n[G][D][Selah][Em]\n\nTwo",
          f"chord lines around a bracketed word: {got}")
    got = cho("[Verse 1]\n[G]\n[D]\n\nOne\n\n[Em] [C]\n\nTwo\n\n[A] [B]\n")
    check([(l, w) for l, w, _ in got] == [("Verse 1", "One\n\nTwo")] and got[0][2] == "[G][D]One\n\n[Em][C]Two[A][B]", f"chords between stanzas add no empty slide: {got}")
    got = cho("{sov: Verse 1}\n[G]\n\\[Selah]\nTwo\n{eov}\n")
    check(got[0][1] == "[Selah]\nTwo", f"a chord line before a line with a backslash: {got}")
    for heading in ("[Intro] [G] [D]", "[Instrumental]"):
        song = made.songs[made.import_song("c.cho", ("{title: T}\n" + heading + "\n\nAmazing\n\nPraise him\n\nTwas grace\n\nPraise him\n").encode())]
        check([s["label"] for s in song["sections"]] == ["Verse 1", "Chorus", "Verse 2"] and song["order"], f"{heading} leaves the verses and chorus to be found: {song}")
    song = made.songs[made.import_song("c.cho", (
        "{title: T}\n{artist: X}\n\nIntro\n[G] [C] [D]\n\nVerse 1\n[G]Amazing [C]grace\nhow [D]sweet\n[G] [D]\nChorus:\n[C]My chains\n\n[D]\n\n"
        "Instrumental\n[G] [C] [D]\n\nVerse 2\n[G]Twas grace\n\n[G] [C]\n\n\u00a9 2006 Some Publishing\nCCLI Song # 4768151\n").encode("utf-8"))]
    got = [(s["label"], s["text"].strip(), s.get("chart")) for s in song["sections"]]
    check(got == [("Intro", "", "[G] [C] [D]"), ("Verse 1", "Amazing grace\nhow sweet", "[G]Amazing [C]grace\nhow [D]sweet[G][D]"),
                  ("Chorus", "My chains", "[C]My chains[D]"), ("Instrumental", "", "[G] [C] [D]"), ("Verse 2", "Twas grace", "[G]Twas grace[G][C]")]
          and song["ccli"] == "4768151" and song["copyright"] == "2006 Some Publishing", f"chord lines beside plain headings and credits: {song}")
    got = cho("[Verse 1]\nG    D\nAmazing grace\n[G] [D]\nEm   C\nhow sweet\n")
    check([w for _, w, _ in got] == ["Amazing grace\nhow sweet"], f"bracketed chords before a row of plain ones: {got}")
    song = made.songs[made.import_song("c.cho", b"{title: T}\nOne\nwords\n\nPraise him\n\n[Em] [C]\n\nTwo\nwords\n\n[G] [D]\n\nPraise him\n")]
    check([s["label"] for s in song["sections"]] == ["Verse 1", "Chorus", "Verse 2"], f"an interlude before a chorus does not hide that it comes back: {song['sections']}")
    for what, body, charts, order in (
            ("chords the stanzas are written with", "[G]Same words\n\n[D]Same words", ["[G]Same words", "[D]Same words"], ""),
            ("chords on a line of their own in the stanza", "[G]\nSame words\n\n[D]\nSame words", ["[G]Same words", "[D]Same words"], ""),
            ("chords under the stanza", "Same words\n[G]\n\nSame words\n[D]", ["Same words[G]", "Same words[D]"], ""),
            ("the same chords", "[G]Same words\n\nOne\n\n[G]Same words", ["[G]Same words", "One"], "C V1 C"),
            ("an interlude between them", "[G]Same words\n\n[Em] [C]\n\n[G]Same words\n\n[A] [B]", ["[G]Same words"], "C C")):
        song = made.songs[made.import_song("c.cho", ("{title: T}\n" + body + "\n").encode())]
        check([s.get("chart", s["text"]).replace("\x02", "!") for s in song["sections"]] == charts and song["order"] == order,
              f"stanzas are the same by their words and their own chords ({what}): {[s.get('chart', s['text']) for s in song['sections']]} {song['order']}")
    for what, text, want in (
            ("an author", "{title: T}\nAuthor: John Newton\n\n[G] [D]\n{tempo: 70}\nAmazing grace", ("T", "John Newton", "", "[G][D]Amazing grace")),
            ("a title", "{key: G}\nTitle: Song\n[G] [D]\n\nAmazing grace", ("Song", "", "", "[G][D]Amazing grace")),
            ("a copyright", "{title: T}\nCopyright: 1998 X\n\n[G] [D]\n{tempo: 70}\nAmazing", ("T", "", "1998 X", "[G][D]Amazing")),
            ("credits at the end", "{title: T}\nAmazing grace\n[A] [B]\nCCLI Song # 123\n[G]\n\nJohn Newton\n\n[G] [D]", ("T", "John Newton", "", "Amazing grace[A][B]")),
            ("credits before a directive", "{title: T}\nAmazing grace\nCCLI Song # 123\n{eoc}\n[G] [D]\nJohn Newton", ("T", "John Newton", "", None)),
            ("words like a credit", "{title: T}\nOne\nAuthor: of life\n[G] [D]", ("T", "", "", "One\nAuthor: of life[G][D]"))):
        song = made.songs[made.import_song("c.cho", text.encode())]
        got = (song["title"], song["author"], song["copyright"], song["sections"][0].get("chart"))
        check(got == want and len(song["sections"]) == 1, f"chords beside {what} do not join it: {got}")
    song = made.songs[made.import_song("c.cho", b"{title: T}\n[G]\n[D]\n{tempo: 70}\nOther\n\nOther")]
    check([s["label"] for s in song["sections"]] == ["Chorus"] and song["order"] == "C C", f"chords above a tempo are not a stanza: {song['sections']}")
    began = time.process_time()
    try:
        P.parse_song("{title: T}\n" + "Title: x\n" * 100000)
    except P.PresenterError:
        pass
    check(time.process_time() - began < 3, "a file of nothing but titles is read quickly")
    began = time.process_time()
    P.sung_line("[Verse" + " " * 5000 + "y]", True)
    check(time.process_time() - began < 0.5, "a bracket full of spaces is read quickly")
    for name, text in (("c.cho", "{title: T}\n" + "[Chorus 1]\nx\n" * 14000), ("c.sng", "@title=T\n" + "# Verse\nx\n" * 6000),
                       ("c.xml", xml.replace('<verse name="v1"><lines>%s</lines></verse>', "".join(f'<verse name="v{n}"><lines>x</lines></verse>' for n in range(6000))))):
        began = time.process_time()
        try:
            made.import_song(name, text.encode())
            check(False, f"{name}: a song with too many sections is refused")
        except P.PresenterError as error:
            check("up to 60 sections" in str(error) and time.process_time() - began < 2, f"{name}: a song with too many sections is refused quickly: {error}")
    got = cho("{c: Intro}\n[G] [D] [C]\n\n{sov: Verse 1}\nOne\n{eov}\n")
    check(got[0] == ("Intro", "", "[G] [D] [C]") and got[1][1] == "One", f"a ChordPro part that is only chords keeps them: {got}")

    plain = made.songs[made.import_song("p.txt", b"Title: T\n\n[Verse 1]\nSing [Selah] now\n\\[Selah]\nTwo\n")]
    check([s["text"] for s in plain["sections"]] == ["Sing [Selah] now\n[Selah]\nTwo"], "plain text keeps bracketed words too")


def bibles(tmp):
    import test_bible
    made = P.Presenter(Path(tmp) / "bibles", None)
    check(refused(lambda: made.change({"command": "service.add", "type": "bible", "ref": "John 3:16", "bibles": []}), "Choose one Bible"),
          "a passage needs a Bible on this computer")
    teb = made.import_bible("teb.xml", test_bible.ZEFANIA.encode())
    otb = made.import_bible("otb.xml", test_bible.OSIS_DOC.encode())
    state = made.state()
    check([b["abbreviation"] for b in state["bibles"]] == ["TEB", "OTB"], "imported Bibles are listed by name and abbreviation")
    check(refused(lambda: made.import_bible("x.txt", b"words"), "Zefania"), "a file that is not a Bible is refused with the formats it can be")
    one = made.change({"command": "service.add", "type": "bible", "ref": "jn 3:16-17", "bibles": [teb]})["made"]
    item = made._item(one)
    slides = made._slides(item)
    check(item["title"] == "John 3:16-17" and len(slides) == 1 and slides[0]["text"] == "16 For God so loved the world. 17 Not to judge, but to save.",
          "a passage in one translation shows two verses on a slide, with their numbers")
    check(slides[0]["footer"] == "John 3:16-17 · TEB" and "parallel" not in slides[0], "its footer names the passage and the translation")
    two = made.change({"command": "service.add", "type": "bible", "ref": "John 3:16-17", "bibles": [teb, otb]})["made"]
    slides = made._slides(made._item(two))
    check([s["label"] for s in slides] == ["John 3:16", "John 3:17"], "two translations show one verse a slide")
    check(slides[0]["parallel"] == [{"name": "TEB", "text": "16 For God so loved the world."}, {"name": "OTB", "text": "16 God loved the world."}],
          "each slide carries both translations side by side")
    made.change({"command": "take", "itemId": two, "slide": 0})
    shown = made.snapshot()["slide"]
    check(shown["parallel"][1]["name"] == "OTB" and shown["footer"] == "John 3:16-17 · TEB / OTB", "the screens get both translations and the footer")
    check(refused(lambda: made.change({"command": "service.add", "type": "bible", "ref": "Romans 8:28", "bibles": [teb]}), "not in Test English Bible"),
          "a passage the translation lacks is refused, naming the translation")
    check(refused(lambda: made.change({"command": "service.add", "type": "bible", "ref": "John 3:16", "bibles": [teb, teb]}), "Choose one Bible"),
          "the same translation twice is refused")
    check(refused(lambda: made.change({"command": "service.add", "type": "bible", "ref": "Hezekiah 1:1", "bibles": [teb]}), "not a passage"),
          "a passage SHOWTIME cannot read is refused")
    psalm = made.change({"command": "service.add", "type": "bible", "ref": "Psalm 23", "bibles": [teb], "perSlide": 1})["made"]
    check(len(made._slides(made._item(psalm))) == 2, "a whole chapter is every verse, and verses per slide can be chosen")

    check(refused(lambda: made.change({"command": "service.add", "type": "bible", "ref": "John 3:16-40", "bibles": [teb]}), "ends at verse 17"),
          "a passage that runs past its chapter is refused, naming the last verse")
    check(refused(lambda: made.change({"command": "service.add", "type": "bible", "ref": "Psalm 23", "bibles": [teb, otb]}), "not in Other Test Bible"),
          "a passage the second translation lacks is refused, naming it")
    gap = made.import_bible("gap.json", json.dumps({"name": "Gap", "abbreviation": "GAP", "books": {"John": {"3": {"17": "Seventeen.", "18": "Eighteen."}}}}).encode())
    uneven = made.change({"command": "service.add", "type": "bible", "ref": "John 3:16-18", "bibles": [gap, teb]})["made"]
    check([(s["label"], s["text"], [p["name"] for p in s.get("parallel", [])]) for s in made._slides(made._item(uneven))]
          == [("John 3:16", "16 For God so loved the world.", ["TEB"]), ("John 3:17", "17 Seventeen.", ["GAP", "TEB"]), ("John 3:18", "18 Eighteen.", ["GAP"])],
          "a verse only one translation has is shown alone, under its name")
    both = made.import_bible("both.json", json.dumps({"name": "Gap", "abbreviation": "GAP", "books": {"John": {"3": {"17-18": "Joined."}}}}).encode())
    check(made.bibles[-1]["abbreviation"] == "GAP2", "a second Bible with the same abbreviation gets a number")
    joined = made._item(made.change({"command": "service.add", "type": "bible", "ref": "John 3:18", "bibles": [both]})["made"])
    check([(s["label"], s["text"]) for s in made._slides(joined)] == [("John 3:17-18", "17-18 Joined.")], "joined verses are shown and numbered together")
    paired = made._item(made.change({"command": "service.add", "type": "bible", "ref": "John 3:17-18", "bibles": [both, gap]})["made"])
    check([(s["label"], s["parallel"]) for s in made._slides(paired)] == [
        ("John 3:17-18", [{"name": "GAP2", "text": "17-18 Joined."}, {"name": "GAP", "text": "17 Seventeen. 18 Eighteen."}])],
        "parallel slides align a joined range with the other translation's separate verses")
    for single in ("John 3:17", "John 3:18"):
        partial = made._slides(dict(paired, ref=single))
        check(partial == made._slides(paired) and partial[0]["footer"] == "John 3:17-18 · GAP2 / GAP",
              f"the full joined range appears in both columns and the footer for {single}")
    check(made._slides(joined)[0]["footer"] == "John 3:17-18 · GAP2", "a joined verse expands the single edition footer too")
    bridge = made.import_bible("bridge.json", json.dumps({"name": "Bridge", "abbreviation": "BR",
                              "books": {"John": {"3": {"16-17": "Earlier."}}}}).encode())
    try:
        chained = made.change({"command": "service.add", "type": "bible", "ref": "John 3:18", "bibles": [bridge, both]})["made"]
    except P.PresenterError:
        check(False, "a joined range brings in a second overlapping range before translation validation")
    else:
        slide = made._slides(made._item(chained))[0]
        check(slide["footer"] == "John 3:16-18 · BR / GAP2" and len(slide["parallel"]) == 2,
              "a joined range brings in a second overlapping range before translation validation")
        made.change({"command": "service.remove", "id": chained})
    made.change({"command": "bible.remove", "id": bridge})
    made.change({"command": "service.remove", "id": paired["id"]})
    made.change({"command": "service.remove", "id": joined["id"]})
    made.change({"command": "bible.remove", "id": both})
    for odd in ([[teb]], [{}], [None], "x"):
        check(refused(lambda: made.change({"command": "service.add", "type": "bible", "ref": "John 3:16", "bibles": odd}), "Choose one Bible"), f"Bibles sent as {odd} are refused")
    check(refused(lambda: made.change({"command": "bible.remove", "id": gap}), "in the service"), "a Bible the service uses is not removed")
    made.change({"command": "service.remove", "id": uneven})
    made.change({"command": "bible.remove", "id": gap})
    check([b["id"] for b in made.state()["bibles"]] == [teb, otb] and not (made.folder / "bibles" / f"{gap}.json").exists(), "a Bible can be removed, its file too")
    check(refused(lambda: made.change({"command": "bible.remove", "id": gap}), "no longer"), "removing it twice says so")

    rev = made.rev
    check(made.hear("John 45:16") == [] and made.hear("Romans 8:28") == [] and made.rev == rev, "a passage none of the Bibles here has is not offered")
    check(made.hear("and the band played on") == [] and made.rev == rev, "a line with no passage changes nothing")
    check(made.hear("turn with me to John chapter three verse sixteen") == ["John 3:16"], "a passage in a transcript line is heard")
    check(made.hear("and now Psalm 23") == [], "a passage already in the service is not offered")
    made.change({"command": "service.remove", "id": psalm})
    made.hear("Psalm twenty three")
    made.hear("John 3:16 again")
    heard = made.state()["heard"]
    check([h["ref"] for h in heard] == ["John 3:16", "Psalm 23"], "heard passages are listed newest first, each once")
    check(made.snapshot()["slide"]["parallel"][0]["text"].startswith("16 For God"), "hearing a passage never changes what is on screen")
    made.change({"command": "heard.dismiss", "ref": "John 3:16"})
    check([h["ref"] for h in made.state()["heard"]] == ["Psalm 23"], "an offer turned down is gone from every page")
    psalm = made.change({"command": "service.add", "type": "bible", "ref": "Psalm 23", "bibles": [teb]})["made"]
    check(made.state()["heard"] == [], "an offer that was added is no longer offered")
    made.change({"command": "service.remove", "id": psalm})
    made.hear("Psalm twenty three")
    fresh = P.Presenter(Path(tmp) / "fresh", None)
    fresh.hear("Psalm twenty three")
    fresh.change({"command": "service.new", "title": "Next"})
    check(fresh.state()["heard"] == [], "a new service starts with no offers")
    again = P.Presenter(Path(tmp) / "bibles", None)
    check([b["id"] for b in again.state()["bibles"]] == [teb, otb] and len(again._slides(again._item(two))) == 2,
          "Bibles and passages are still there after a restart")
    listed = (again.folder / "bibles.json").read_text()
    (again.folder / "bibles.json").write_text("{damaged")
    check({b["abbreviation"] for b in P.Presenter(Path(tmp) / "bibles", None).state()["bibles"]} == {"TEB", "OTB"}, "a damaged list of Bibles is made again from their files")
    (again.folder / "bibles.json").write_text(listed)
    (again.folder / "bibles" / f"{teb}.json").write_text("{damaged")
    damaged = P.Presenter(Path(tmp) / "bibles", None)
    check(damaged.state()["service"]["items"] and damaged._slides(damaged._item(one)) == [], "a damaged Bible file leaves the rest of the Presenter working")
    check(refused(lambda: damaged.change({"command": "service.add", "type": "bible", "ref": "John 3:16", "bibles": [teb]}), "Import it again"), "and adding from it says what to do")


def midi_ports():
    ports = [(1, "Tracks Backup"), (2, "Tracks"), (3, "Network lightkey")]
    check(chosen_ports("Tracks", ports) == [(2, "Tracks")], "an exact port name picks only that port, not one whose name holds it")
    check(chosen_ports("lightkey", ports) == [(3, "Network lightkey")], "part of a name still picks the port when no name is exact")


def long_songs(tmp):
    made = P.Presenter(Path(tmp) / "presenter", None)
    too_long = "\n".join(f"line {n}" for n in range(602))
    check(refused(lambda: made.import_song("long.txt", too_long.encode("utf-8")), "300"),
          "a song longer than 300 slides is refused when it is imported, before it reaches the service")
    check(refused(lambda: made.change({"command": "song.save", "song": {"text": "Long\n\n" + too_long}}), "300"),
          "a song longer than 300 slides is refused when it is saved")
    long_id = made.import_song("long.txt", "\n".join(f"line {n}" for n in range(400)).encode("utf-8"))
    made.change({"command": "service.add", "type": "song", "songId": long_id})
    made.change({"command": "settings.save", "settings": {"linesPerSlide": 1}})
    items = made.state()["service"]["items"]
    check(len(items) == 1 and len(items[0]["slides"]) == 300,
          "a song that grows past 300 slides after a settings change shows its first 300, and the service still reads")
    check(P.Presenter(Path(tmp) / "presenter", None).snapshot() is not None, "and it still reads after a restart")

    big = made.import_song("big.txt", ("Big\n\nVerse 1\n" + "\n\n".join(f"v {n}\nw {n}" for n in range(100)) + "\n\nChorus\nthe chorus\n").encode())
    made.change({"command": "settings.save", "settings": {"linesPerSlide": 0}})
    big_item = made.change({"command": "service.add", "type": "song", "songId": big})["made"]
    check(refused(lambda: made.change({"command": "service.update", "id": big_item, "order": "C V1 V1 V1 V1"}), "300"),
          "a service order that runs past 300 slides is refused when it is set")
    made.change({"command": "service.update", "id": big_item, "order": "C V1 V1"})
    made.change({"command": "settings.save", "settings": {"linesPerSlide": 1}})
    grown = next(i for i in made.state()["service"]["items"] if i["id"] == big_item)["slides"]
    made.change({"command": "settings.save", "settings": {"linesPerSlide": 0}})
    check(len(grown) == 300 and grown[0]["label"] == "Chorus" and grown[1]["text"] == "v 0", "a song that grows past the limit keeps its order and is cut at the end")


def slide_cues(tmp):
    made = P.Presenter(Path(tmp) / "presenter", None)
    song_id = made.import_song("pause.txt", b"Pause\n\n[Verse 1]\nFirst\n\nSecond\n\nThird")
    item = made.change({"command": "service.add", "type": "song", "songId": song_id})["service"]["items"][0]
    made.change({"command": "cue.set", "itemId": item["id"], "slide": 2, "cue": {"channel": 1, "note": 9, "velocity": 100}})
    slides = made.state()["service"]["items"][0]["slides"]
    check([s["cue"] and s["cue"]["note"] for s in slides] == [None, None, 9], "a cue set on a song's third slide stays on that slide")
    text = P.song_text(made.songs[song_id])
    made.change({"command": "song.save", "song": {"id": song_id, "text": text.replace("Second", "Second line")}})
    slides = made.state()["service"]["items"][0]["slides"]
    check(slides[1]["text"] == "Second line" and slides[2]["cue"] and slides[2]["cue"]["note"] == 9,
          "editing the song's words keeps the cue on its later slide")


def video_takes(tmp):
    made = P.Presenter(Path(tmp) / "presenter", None)
    name = made.import_media("count.mp4", __import__("io").BytesIO(b"\0" * 64), 64)
    one = made.change({"command": "service.add", "type": "video", "file": name, "title": "One"})["service"]["items"][0]["id"]
    two = made.change({"command": "service.add", "type": "video", "file": name, "title": "Two"})["service"]["items"][1]["id"]
    made.change({"command": "take", "itemId": one, "slide": 0})
    first = made.snapshot()
    made.change({"command": "take", "itemId": two, "slide": 0})
    second = made.snapshot()
    check(first["slide"]["video"] == second["slide"]["video"] and second["take"] != first["take"],
          "two items with the same video are two takes, so the screen can start the video again")


def sunday_items(tmp):
    """A countdown, an announcement loop and lower thirds: the pre-service and baptism pieces."""
    import time as _time
    clock = [_time.mktime((2026, 12, 13, 9, 40, 0, 0, 0, -1))]
    made = P.Presenter(Path(tmp) / "sunday", None, clock=lambda: clock[0])
    check(refused(lambda: made.change({"command": "service.add", "type": "countdown", "to": "9:75"}), "time"), "a countdown time that is not a time of day is refused")
    check(refused(lambda: made.change({"command": "service.add", "type": "countdown", "to": "9:45", "then": "later"}), "zero"), "a countdown must stay or go next at zero")
    loop = made.change({"command": "service.add", "type": "text", "title": "Announcements", "text": "Coffee\n\nKids\n\nGroups"})["made"]
    made.change({"command": "service.update", "id": loop, "advance": 8, "loop": True})
    count = made.change({"command": "service.add", "type": "countdown", "title": "Countdown", "to": "9:45", "text": "We start in", "then": "next"})["made"]
    names = made.change({"command": "service.add", "type": "text", "title": "Baptisms", "text": "Ana Ruiz\nBaptized today\n\nSam Lee", "style": "lower"})["made"]
    check(refused(lambda: made.change({"command": "service.update", "id": count, "advance": 5}), "text and picture"), "only text and picture items move on by themselves")
    check(refused(lambda: made.change({"command": "service.update", "id": loop, "advance": 9999}), "3600"), "an advance over an hour is refused")

    # the announcement loop moves on every 8 seconds and goes round
    made.change({"command": "take", "itemId": loop, "slide": 0})
    clock[0] += 7
    check(not made.tick(), "an announcement waits its full time")
    clock[0] += 1
    check(made.tick() and made.live["slide"] == 1, "after 8 seconds the next announcement goes up")
    clock[0] += 8; made.tick(); clock[0] += 8; made.tick()
    check(made.live["itemId"] == loop and made.live["slide"] == 0, "after the last announcement the loop starts again at the first")
    made.change({"command": "clear", "layer": "slide"})
    clock[0] += 60
    check(not made.tick(), "a cleared slide does not move on")
    made.change({"command": "service.update", "id": loop, "loop": False})
    made.change({"command": "take", "itemId": loop, "slide": 2})
    clock[0] += 60
    check(not made.tick() and made.live["slide"] == 2, "without loop the last announcement stays up")

    # the countdown runs to 9:45 and then goes to the next slide
    clock[0] = _time.mktime((2026, 12, 13, 9, 40, 0, 0, 0, -1))
    made.change({"command": "take", "itemId": count, "slide": 0})
    snap = made.snapshot()
    check(snap["until"] - snap["now"] == 60 * 5 and snap["slide"]["until"] == snap["until"],
          "the screens get the countdown's end, five minutes away, and the spine's own time")
    check(made.state()["service"]["items"][1]["slides"][0]["countdown"] == "9:45", "the countdown tile names its time")
    clock[0] += 299
    check(not made.tick(), "the countdown waits for zero")
    clock[0] += 1
    check(made.tick() and made.live["itemId"] == names, "at zero the countdown goes to the next slide")

    # lower thirds
    shown = made.snapshot()["slide"]
    check(shown["lower"] is True and shown["text"] == "Ana Ruiz\nBaptized today", "a lower-third slide reaches the screens marked as one")
    style = {"command": "service.update", "id": names, "style": "full"}
    check(refused(lambda: made.change(style), "clear"), "a style change cannot interrupt live output")
    made.change({"command": "clear"})
    check(refused(lambda: made.change({"command": "service.update", "id": names, "style": "corner"}), "lower third"), "an unknown text style is refused")

    revised = made.change(style)["service"]["items"][-1]
    made.change({"command": "take", "itemId": names, "slide": 0, "textVersion": revised.get("textVersion")})
    check(not made.snapshot()["slide"]["lower"], "the same text can fill the screen again")

    # a countdown whose time has gone stays at 0:00, and one with nothing after it stops at zero
    made.change({"command": "service.update", "id": count, "to": "9:00"})
    made.change({"command": "take", "itemId": count, "slide": 0})
    check(made.snapshot()["until"] < clock[0], "a time already gone today shows as zero")
    made.change({"command": "service.remove", "id": names, "textVersion": revised["textVersion"]})
    made.change({"command": "take", "itemId": count, "slide": 0})
    check(not made.tick() and made.live["itemId"] == count and made.live["at"] is None,
          "a countdown at the end of the service stays at zero")


PCO_PLAN = {"data": [{"id": "88001", "type": "Plan", "attributes": {"title": "Advent 3", "series_title": "Advent", "dates": "December 13, 2026"}}]}
PCO_ITEMS = {
    "data": [
        {"id": "1", "type": "Item", "attributes": {"item_type": "header", "title": "Pre-service"}},
        {"id": "2", "type": "Item", "attributes": {"item_type": "media", "title": "Countdown video"}},
        {"id": "3", "type": "Item", "attributes": {"item_type": "song", "title": "Great Is Thy Faithfulness"},
         "relationships": {"song": {"data": {"type": "Song", "id": "501"}}, "arrangement": {"data": {"type": "Arrangement", "id": "601"}}}},
        {"id": "4", "type": "Item", "attributes": {"item_type": "song", "title": "O Come All Ye Faithful"},
         "relationships": {"song": {"data": {"type": "Song", "id": "502"}}, "arrangement": {"data": {"type": "Arrangement", "id": "602"}}}},
        {"id": "5", "type": "Item", "attributes": {"item_type": "song", "title": "A Song With No Words"},
         "relationships": {"song": {"data": {"type": "Song", "id": "503"}}, "arrangement": {"data": {"type": "Arrangement", "id": "603"}}}},
        {"id": "6", "type": "Item", "attributes": {"item_type": "item", "title": "Message: Joy", "description": "Pastor Mark"}},
        {"id": "7", "type": "Item", "attributes": {"item_type": "song", "title": "Amazing Grace"},
         "relationships": {"song": {"data": {"type": "Song", "id": "504"}}, "arrangement": {"data": {"type": "Arrangement", "id": "604"}}}},
    ],
    "included": [
        {"type": "Song", "id": "501", "attributes": {"title": "Great Is Thy Faithfulness", "author": "Thomas Chisholm", "ccli_number": 18723}},
        {"type": "Arrangement", "id": "601", "attributes": {"lyrics": "VERSE 1\nOther words\n", "sequence": ["Verse 1"]}},
        {"type": "Song", "id": "502", "attributes": {"title": "O Come All Ye Faithful", "author": "John Wade", "copyright": "Public Domain", "ccli_number": 31054}},
        {"type": "Arrangement", "id": "602", "attributes": {"lyrics": "VERSE 1\nO come all ye faithful\nJoyful and triumphant\n\nCHORUS\nO come let us adore Him\nChrist the Lord\n\nVERSE 2\nSing choirs of angels\n",
                                                         "sequence": ["Verse 1", "Chorus", "Verse 2", "Chorus", "Tag"]}},
        {"type": "Song", "id": "503", "attributes": {"title": "A Song With No Words"}},
        {"type": "Arrangement", "id": "603", "attributes": {"lyrics": None, "sequence": []}},
        {"type": "Song", "id": "504", "attributes": {"title": "Amazing Grace"}},
        {"type": "Arrangement", "id": "604", "attributes": {"lyrics": "Amazing grace how sweet the sound\nThat saved a wretch like me\n"}},
    ],
}


def fake_pco(seen, answers=None):
    """An opener that answers like Planning Center's API, and notes what was asked."""
    import io, urllib.error
    class Answer(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): self.close()
    def opener(request, timeout=None):
        seen.append((request.full_url, request.get_header("Authorization")))
        url = request.full_url
        if answers is not None:
            return answers(url)
        if url.endswith("/service_types/77/plans?filter=future&order=sort_date&per_page=1"):
            return Answer(json.dumps(PCO_PLAN).encode())
        if "/service_types/77/plans/88001/items?" in url and "include=song,arrangement" in url:
            return Answer(json.dumps(PCO_ITEMS).encode())
        raise urllib.error.HTTPError(url, 404, "no", {}, None)
    return opener


def planning_center(tmp):
    import pco, base64, urllib.error
    folder = Path(tmp) / "pco"
    folder.mkdir()
    check(pco.credentials(folder, env={}) is None, "with no token the presenter says Planning Center is not set up")
    (folder / "pco.env").write_text('export PCO_APP_ID="app"\nPCO_SECRET=shh\n# a comment\nPCO_SERVICE_TYPE_ID=77\n')
    creds = pco.credentials(folder, env={})
    check(creds == ("app", "shh", "77"), "the token is read from pco.env in the presenter's folder")
    check(pco.credentials(folder, env={"PCO_APP_ID": "a2", "PCO_SECRET": "s2", "PCO_SERVICE_TYPE_ID": "9"}) == ("a2", "s2", "9"),
          "the environment wins over the file")
    check(refused(lambda: pco.credentials(None, env={"PCO_APP_ID": "a", "PCO_SECRET": "s", "PCO_SERVICE_TYPE_ID": "../1"}), "number"), "a service type id that is not a number is refused")

    seen = []
    plan = pco.next_plan(creds, base="https://pco.test/services/v2", opener=fake_pco(seen))
    check(seen[0][1] == "Basic " + base64.b64encode(b"app:shh").decode(), "the token goes to Planning Center as basic auth")
    check(plan["title"] == "December 13, 2026 · Advent 3" and [i["type"] for i in plan["items"]] == ["header", "media", "song", "song", "song", "item", "song"],
          "the next plan comes back with its items in order")
    check(plan["items"][3]["song"]["ccli"] == "31054" and plan["items"][3]["sequence"][:2] == ["Verse 1", "Chorus"], "a song brings its CCLI number and the arrangement's sequence")

    made = P.Presenter(folder, None)
    made.import_song("faith.txt", SONGSELECT.encode())
    kept = len(made.songs)
    background = made.import_media("loop.mp4", __import__("io").BytesIO(b"\0" * 64), 64)
    made.change({"command": "media", "file": background})
    result = made.import_plan(plan)
    check(made.snapshot()["background"] is None and made.snapshot()["slide"] is None, "making the plan the service clears every layer of the screens")
    check(result == {"songs": 3, "new": 2, "slots": 2, "nolyrics": ["A Song With No Words"]}, "the plan becomes the service: " + json.dumps(result))
    state = made.state()
    titles = [i["title"] for i in state["service"]["items"]]
    check(titles == ["Countdown video", "Great Is Thy Faithfulness", "O Come All Ye Faithful", "A Song With No Words", "Message: Joy", "Amazing Grace"],
          "headers are left out and every other item keeps its place: " + json.dumps(titles))
    faith = state["service"]["items"][1]
    check(faith["slides"][0]["text"].startswith("Great is Thy faithfulness"), "a song already in the library is used as it is, not the plan's lyrics")
    come = state["service"]["items"][2]
    grace = state["service"]["items"][5]["slides"]
    check(len(grace) == 1 and grace[0]["text"].startswith("Amazing grace"), "a song with no headings has no slide holding only its title")
    check(len(made.songs) == kept + 2 and come["order"] == "", "a new song is made from the plan's lyrics; a sequence naming a missing section is dropped")
    check([s["label"] for s in come["slides"]] == ["Verse 1", "Chorus", "Verse 2"] and come["slides"][0]["footer"].startswith("O Come All Ye Faithful · John Wade"),
          "the new song has its sections and its credit line")
    check(P.title_keys("The Joy / Joy to the World") >= {"the joy", "joy to the world"} and "angels" in P.title_keys("Angels (Glory To God)"),
          "a plan's song title with a slash or brackets has each of its names")
    check(not P.title_keys("Joy") & P.title_keys("The Joy"), "a name only matches a whole name")
    joy = P.Presenter(folder / "joy", None)
    joy.import_song("joy.txt", b"The Joy\n\nVerse 1\nThe joy of the Lord\n")
    got = joy.import_plan({"title": "Dec 13", "items": [{"type": "song", "title": "The Joy / Joy to the World",
                                                       "song": {"title": "The Joy / Joy to the World", "author": "", "copyright": "", "ccli": ""},
                                                       "lyrics": "", "sequence": ["Intro", "Verse 1"]}]})
    check(got["songs"] == 1 and not got["nolyrics"], "a plan song with no words and no CCLI number finds the library song by one of its names")
    check(made.state()["planningCenter"] is True, "the page is told a token is set up, and nothing more")
    check("shh" not in json.dumps(made.state()), "the secret never reaches the page")

    def refuse(code):
        def answers(url):
            raise urllib.error.HTTPError(url, code, "no", {}, None)
        return answers
    check(refused(lambda: pco.next_plan(creds, base="https://pco.test", opener=fake_pco([], refuse(401))), "refused the token"), "a refused token says so")
    def nothing(url):
        import io
        class A(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): pass
        return A(b'{"data": []}')
    check(refused(lambda: pco.next_plan(creds, base="https://pco.test", opener=fake_pco([], nothing)), "no plan coming up"), "no plan coming up says so")


TINY_JPEG = "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAA0JCgsKCA0LCgsODg0PEyAVExISEyccHhcgLikxMC4pLSwzOko+MzZGNywtQFdBRkxOUlNSMj5aYVpQYEpRUk//2wBDAQ4ODhMREyYVFSZPNS01T09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT0//wAARCAASACADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDDooorA80KKKKACiiigAooooA//9k="


def deck_bundle():
    """A .probundle as ProPresenter writes one: a sermon deck with a picture slide, a video slide and
    a words slide, its media stored under whole paths from another Mac, and a zip64 record Python's
    zipfile refuses (here the end record is broken, which makes zipfile refuse it the same way)."""
    import io, zipfile
    def picture_cue(uuid, path, words=""):
        media = pb(10, pb(9, 2) + pb(6, pb(1, pb(1, "file://" + path.replace(" ", "%20")))))
        said = pb(10, pb(9, 11) + pb(23, pb(2, pb(1, pb(1, pb(1, pb(13, pb(5, rtf(words))))))))) if words else b""
        return pb(13, pb(1, pb_uuid(uuid)) + media + said)
    cues = picture_cue("k1", "/Users/someone/Documents/ProPresenter/Media/Planted/slide01 family.jpg") + \
        picture_cue("k2", "/Users/someone/Media/intro.mov") + pro_cue("k3", "Psalm 1:3\nLike a tree", (1, 70, 90)) + \
        picture_cue("k4", "/Users/someone/Media/Planted/missing.png", "Roots")
    group = pb(12, pb(1, pb(1, pb_uuid("q1")) + pb(2, "Planted")) + pb(2, pb_uuid("k1")) + pb(2, pb_uuid("k2")) + pb(2, pb_uuid("k3")) + pb(2, pb_uuid("k4")))
    pro = pb(3, "Planted (Mark)") + group + cues
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("/Users/someone/Documents/ProPresenter/Media/Planted/slide01 family.jpg", __import__("base64").b64decode(TINY_JPEG))
        z.writestr("/Users/someone/Media/intro.mov", b"\0\0\0\x14ftypqt  video")
        z.writestr("Planted (Mark).pro", pro)
        z.writestr("../../escape.pro", b"")
    data = packed.getvalue().replace(b"PK\x05\x06", b"XX\x05\x06")
    return data


def decks(tmp):
    import propresenter
    made = P.Presenter(Path(tmp) / "presenter", None)
    data = deck_bundle()
    item_id, missing = made.import_deck("Planted.probundle", __import__("io").BytesIO(data), len(data))
    item = next(i for i in made.state()["service"]["items"] if i["id"] == item_id)
    slides = item["slides"]
    check(item["title"] == "Planted (Mark)" and len(slides) == 4, "a ProPresenter bundle Python's zip reader refuses still imports, as one item with every slide")
    check(slides[0]["image"] and made.media_file(slides[0]["image"]).read_bytes() == __import__("base64").b64decode(TINY_JPEG),
          "a picture slide shows the picture from inside the bundle")
    check(slides[1]["video"] and slides[1]["video"].endswith(".mov"), "a video slide plays the video from inside the bundle")
    check(slides[2]["text"] == "Psalm 1:3\nLike a tree" and slides[2]["cue"] == {"channel": 1, "note": 70, "velocity": 90},
          "a words slide keeps its words and its MIDI cue")
    check(slides[3]["text"] == "Roots" and not slides[3]["image"] and missing == 1,
          "a picture the bundle does not hold leaves the slide's words, and the import says one was missing")
    check(sorted(p.name for p in (Path(tmp) / "presenter" / "media").iterdir() if not p.name.startswith(".")) == sorted([slides[0]["image"], slides[1]["video"]])
          and not (Path(tmp) / "escape.pro").exists(), "only the slides' media is kept, under SHOWTIME's own names, and nothing lands outside")
    made.change({"command": "take", "itemId": item_id, "slide": 2})
    made.change({"command": "clear", "layer": "media"})
    check(made.snapshot()["slide"] is not None, "clearing the media leaves a words slide of a deck on screen")
    made.change({"command": "take", "itemId": item_id, "slide": 0})
    made.change({"command": "clear", "layer": "media"})
    check(made.snapshot()["slide"] is None, "and takes a picture slide off")
    loose = propresenter.read_deck(deck_bundle_pro(), "x.pro")
    check(len(loose["slides"]) == 4, "a loose .pro deck reads too")


def deck_bundle_pro():
    import io
    from propresenter import bundle_entries, bundle_presentation
    return bundle_presentation(bundle_entries(io.BytesIO(deck_bundle())))[0]


def song_editing(tmp):
    """Named arrangements kept with a song, slide edits that land in the section (so every repeat
    and every later service shows them), split and join, a song's lines and look, and a song saved
    from the words editor keeping its arrangements."""
    made = P.Presenter(Path(tmp) / "edit", None)
    words = "Title: Edit Me\n\n[Verse 1]\none\ntwo\n\nthree\nfour\n\n[Chorus]\nla la\nlo lo\n\n[Bridge]\nhigh\n"
    song_id = made.change({"command": "song.save", "song": {"text": words}})["made"]
    item_id = made.change({"command": "service.add", "type": "song", "songId": song_id})["made"]
    first = made.change({"command": "service.update", "id": item_id, "order": "V1 C V1 C"})
    item = first["service"]["items"][0]
    check([x["short"] for x in item["song"]["sections"]] == ["V1", "C", "B"], "the page is told the song's sections and their short names")

    made.change({"command": "arrangement.save", "songId": song_id, "name": "Short", "order": "C B C", "itemId": item_id})
    check(made.songs[song_id]["arrangements"] == {"Short": "C B C"}, "an arrangement is kept with the song under its name")
    check(made.service["items"][0]["order"] == "C B C" and made.service["items"][0]["arrangement"] == "Short",
          "saving it from a service makes that service sing it")
    check(refused(lambda: made.change({"command": "arrangement.save", "songId": song_id, "name": "Bad", "order": "V1 X"}), "no such section"),
          "an arrangement naming a missing section is refused")
    check(refused(lambda: made.change({"command": "arrangement.save", "songId": song_id, "name": " ", "order": "C"}), "name"),
          "an arrangement needs a name")
    made.change({"command": "service.new", "title": ""})
    again = made.change({"command": "service.add", "type": "song", "songId": song_id, "arrangement": "Short"})["made"]
    check(made._item(again)["order"] == "C B C", "a later service can add the song in a saved arrangement")
    made.change({"command": "service.update", "id": again, "arrangement": ""})
    check(made._item(again)["order"] == "" and "arrangement" not in made._item(again), "choosing no arrangement sings the song's own order")
    made.change({"command": "service.update", "id": again, "arrangement": "Short"})
    made.change({"command": "service.update", "id": again, "order": "C C"})
    check("arrangement" not in made._item(again), "changing the order by hand leaves the arrangement unchosen")
    check(refused(lambda: made.change({"command": "service.update", "id": again, "arrangement": "Nope"}), "no arrangement"),
          "an arrangement the song does not have is refused")
    made.change({"command": "song.set", "songId": song_id, "order": "V1 C B C"})
    check(made.songs[song_id]["order"] == "V1 C B C", "a song's own order can be set from a service")

    # a slide edit lands in the section: both choruses change, and so does the library
    made.change({"command": "service.update", "id": again, "order": "C V1 C"})
    slides = made.state()["service"]["items"][0]["slides"]
    chorus = slides[0]
    made.change({"command": "slide.edit", "songId": song_id, "section": chorus["section"], "piece": chorus["piece"], "text": "LA LA\nlo lo"})
    texts = [x["text"] for x in made.state()["service"]["items"][0]["slides"]]
    check(texts[0] == "LA LA\nlo lo" and texts[-1] == "LA LA\nlo lo", "editing the chorus changes every time it is sung")
    check(made.songs[song_id]["sections"][1]["text"] == "LA LA\nlo lo", "the edit is kept in the song for later services")
    made.change({"command": "slide.edit", "songId": song_id, "section": 0, "piece": 1, "text": "three\n\nfour"})
    check(made.songs[song_id]["sections"][0]["text"] == "one\ntwo\n\nthree\n\nfour", "a blank line in an edit splits the slide")
    made.change({"command": "slide.merge", "songId": song_id, "section": 0, "piece": 1})
    check(made.songs[song_id]["sections"][0]["text"] == "one\ntwo\n\nthree\nfour", "join puts a slide and the next one together")
    check(refused(lambda: made.change({"command": "slide.merge", "songId": song_id, "section": 0, "piece": 0}), "more than"),
          "a join that the lines per slide would cut again is refused, and says why")
    check(refused(lambda: made.change({"command": "slide.merge", "songId": song_id, "section": 2, "piece": 0}), "last slide"),
          "the last slide of a section has nothing to join")
    # at 2 lines a slide, a split in a 4-line block moves the lines after it; join puts them back
    made.songs[song_id]["sections"][0]["text"] = "one\ntwo\nthree\nfour"
    made.change({"command": "slide.split", "songId": song_id, "section": 0, "piece": 0, "line": 1})
    check(P.slide_texts(made.songs[song_id]["sections"][0]["text"], 2) == ["one", "two\nthree", "four"], "a split moves the later lines of the block")
    made.change({"command": "slide.merge", "songId": song_id, "section": 0, "piece": 0})
    check(P.slide_texts(made.songs[song_id]["sections"][0]["text"], 2) == ["one\ntwo", "three\nfour"], "join undoes the split at 2 lines a slide")
    made.songs[song_id]["sections"][0]["text"] = "one\ntwo\n\nthree\nfour"
    made.change({"command": "slide.split", "songId": song_id, "section": 1, "piece": 0, "line": 1})
    check(made.songs[song_id]["sections"][1]["text"] == "LA LA\n\nlo lo", "split starts a new slide at the chosen line")
    check(refused(lambda: made.change({"command": "slide.split", "songId": song_id, "section": 1, "piece": 0, "line": 1}), "line inside"),
          "a split needs a line inside the slide")
    check(refused(lambda: made.change({"command": "slide.edit", "songId": song_id, "section": 2, "piece": 0, "text": ""}), "needs words"),
          "a section's last words cannot be edited away")
    check(refused(lambda: made.change({"command": "slide.edit", "songId": song_id, "section": 0, "piece": 9, "text": "x"}), "no longer"),
          "a slide that is gone is refused")

    # a blank slide inside a verse is told to the page as blank, and saving it as "(blank)" keeps it
    made.change({"command": "song.set", "songId": song_id, "lines": -1})
    made.change({"command": "slide.edit", "songId": song_id, "section": 2, "piece": 0, "text": "high\n\n(blank)\n\nlow"})
    blank = [x for x in P.song_slides(dict(made.songs[song_id], order="B"), 2)]
    check([x["blank"] for x in blank] == [False, True, False] and blank[1]["text"] == "", "a blank slide inside a section is marked blank for the page")
    made.change({"command": "slide.edit", "songId": song_id, "section": 2, "piece": 1, "text": "(blank)"})
    check(made.songs[song_id]["sections"][2]["text"] == "high\n\n(blank)\n\nlow", "saving a blank slide unchanged keeps it")
    made.change({"command": "slide.edit", "songId": song_id, "section": 2, "piece": 0, "text": "high\n\n(blank)\n\nlow".split("\n\n")[0]})
    made.change({"command": "slide.edit", "songId": song_id, "section": 2, "piece": 1, "text": ""})
    made.change({"command": "slide.edit", "songId": song_id, "section": 2, "piece": 1, "text": ""})
    check(made.songs[song_id]["sections"][2]["text"] == "high", "emptying a slide takes it out")
    made.change({"command": "song.set", "songId": song_id, "lines": 0})

    # a cue on a later slide follows its slide when a split moves it
    made.change({"command": "song.set", "songId": song_id, "lines": -1})
    made.songs[song_id]["sections"][0]["cues"] = {"1": {"channel": 1, "note": 70, "velocity": 127}}
    made.change({"command": "slide.split", "songId": song_id, "section": 0, "piece": 0, "line": 1})
    check(made.songs[song_id]["sections"][0]["cues"] == {"2": {"channel": 1, "note": 70, "velocity": 127}},
          "a cue on a later slide moves with its slide when an earlier slide is split")

    # deleting the first slide brings the next slide's cue to the start of the section
    made.songs[song_id]["sections"][0].update(text="First\n\nSecond\n\nThird", cue=None, cues={"1": {"channel": 1, "note": 71, "velocity": 127}})
    made.change({"command": "slide.edit", "songId": song_id, "section": 0, "piece": 0, "text": ""})
    first = made.songs[song_id]["sections"][0]
    check(first["text"] == "Second\n\nThird" and first["cue"] == {"channel": 1, "note": 71, "velocity": 127} and not first.get("cues"),
          "a cue whose slide becomes the first of its section goes with it, as the section's cue")
    made.songs[song_id]["sections"][0].update(text="First\n\nSecond\n\nThird", cue=None, cues={"1": {"channel": 1, "note": 72, "velocity": 127}})
    text = made.song(song_id)["text"].replace("[Verse 1]\nFirst\n\nSecond", "[Verse 1]\nSecond")
    made.change({"command": "song.save", "song": {"id": song_id, "text": text}})
    first = made.songs[song_id]["sections"][0]
    check(first["text"].startswith("Second") and first["cue"] == {"channel": 1, "note": 72, "velocity": 127} and not first.get("cues"),
          "a later slide's cue follows its words when the song editor takes an earlier slide out")
    made.songs[song_id]["sections"][0].update(text="one\ntwo\n\nthree\nfour", cue=None)
    made.songs[song_id]["sections"][0].pop("cues", None)

    # a cue stays with its line when the lines per slide change, for the song or for the service
    made.change({"command": "song.set", "songId": song_id, "lines": 2})
    made.songs[song_id]["sections"][0].update(text="l1\nl2\nl3\nl4", cue=None, cues={"1": {"channel": 1, "note": 73, "velocity": 127}})
    made.change({"command": "song.set", "songId": song_id, "lines": 1})
    check(made.songs[song_id]["sections"][0]["cues"] == {"2": {"channel": 1, "note": 73, "velocity": 127}},
          "a cue stays on the line its slide began with when the song's lines per slide change")
    made.change({"command": "song.set", "songId": song_id, "lines": 0})
    made.change({"command": "settings.save", "settings": {"linesPerSlide": 1}})
    check(made.songs[song_id]["sections"][0]["cues"] == {"2": {"channel": 1, "note": 73, "velocity": 127}},
          "and when the service's lines per slide change for a song that uses them")
    made.change({"command": "settings.save", "settings": {"linesPerSlide": 2}})
    made.songs[song_id]["sections"][0].update(text="one\ntwo\n\nthree\nfour")
    made.songs[song_id]["sections"][0].pop("cues", None)

    # a text item's cues follow their slides when its text is edited
    text_id = made.change({"command": "service.add", "type": "text", "title": "News", "text": "First\n\nSecond\n\nThird"})["made"]
    made._item(text_id)["cues"] = {"1": {"channel": 1, "note": 74, "velocity": 127}}
    made.change({"command": "service.update", "id": text_id, "text": "Second\n\nThird"})
    check(made._item(text_id)["cues"] == {"0": {"channel": 1, "note": 74, "velocity": 127}}, "a text slide's cue follows its words when an earlier slide is taken out")
    made.change({"command": "service.remove", "id": text_id, "textVersion": made._item(text_id)["textVersion"]})

    # lines and looks
    check(refused(lambda: made.change({"command": "song.set", "songId": song_id, "lines": 40})), "a song's lines per slide is checked")
    check(refused(lambda: made.change({"command": "song.set", "songId": song_id, "look": "Christmas"}), "no look"),
          "a look has to be saved before a song can wear it")
    made.change({"command": "settings.save", "settings": {"looks": [{"name": "Christmas", "font": "Georgia", "size": 9, "color": "#ffeecc", "background": "#203060", "uppercase": True}]}})
    made.change({"command": "song.set", "songId": song_id, "look": "Christmas"})
    made.change({"command": "take", "itemId": again, "slide": 0})
    theme = made.snapshot()["theme"]
    check(theme["font"] == "Georgia" and theme["size"] == 9.0 and theme["uppercase"] is True and theme["background"] == "#203060",
          "a song's look is laid over the theme while it is on screen")
    check(refused(lambda: made.change({"command": "settings.save", "settings": {"looks": [{"name": "A"}, {"name": "a"}]}}), "two looks"),
          "two looks with one name are refused")
    check(refused(lambda: made.change({"command": "settings.save", "settings": {"looks": [{"name": "A", "font": "x;y"}]}})),
          "a look's font is checked like the theme's")

    # the words editor keeps arrangements and the look; one naming a section that went away is dropped
    text = made.song(song_id)["text"].replace("[Bridge]\nhigh\n", "")
    saved = made.change({"command": "song.save", "song": {"id": song_id, "text": text.replace("Order: V1 C B C", "Order: V1 C")}})
    check(saved["dropped"] == ["Short"] and made.songs[song_id]["arrangements"] == {} and made.songs[song_id]["look"] == "Christmas",
          "a song saved from the words editor keeps its look, and drops an arrangement whose section is gone")
    made.change({"command": "arrangement.save", "songId": song_id, "name": "Twice", "order": "C C"})
    made.change({"command": "service.update", "id": again, "arrangement": "Twice"})
    made.change({"command": "arrangement.delete", "songId": song_id, "name": "Twice"})
    check(made.songs[song_id]["arrangements"] == {} and made._item(again)["order"] == "C C" and "arrangement" not in made._item(again),
          "deleting an arrangement keeps the order a service was singing")
    reread = P.Presenter(Path(tmp) / "edit", None)
    check(reread.songs[song_id]["look"] == "Christmas" and reread.settings["looks"][0]["name"] == "Christmas",
          "looks and a song's settings are kept on disk")


def late_ports():
    """A MIDI port another app makes after the spine opened CoreMIDI (SHOWTIME Tracks started later) is listed."""
    import platform
    import subprocess
    import uuid
    import midi
    if platform.system() != "Darwin":
        print("skip  late MIDI ports (no CoreMIDI here)")
        return
    seen = midi.open_midi()
    if seen is None:
        print("skip  late MIDI ports (CoreMIDI did not open)")
        return
    name = "Late port " + uuid.uuid4().hex[:6]
    maker = subprocess.Popen([sys.executable, "-c", (
        "import ctypes, sys, time\n"
        "sys.path.insert(0, %r)\n"
        "import midi\n"
        "m = midi.CoreMidi('late port maker')\n"
        "m.cm.MIDISourceCreate.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]\n"
        "s = ctypes.c_uint32()\n"
        "m.cm.MIDISourceCreate(m.client, m._cf(%r), ctypes.byref(s))\n"
        "time.sleep(8)\n") % (str(Path(__file__).resolve().parent), name)])
    try:
        until = time.time() + 6
        while name not in seen.inputs() and time.time() < until:
            time.sleep(0.1)
        check(name in seen.inputs(), "a MIDI source another app makes after CoreMIDI opened is listed as an input")
    finally:
        maker.kill()


def chordpro_tabs(tmp):
    """ChordPro tab blocks ({start_of_tab}/{sot} up to {end_of_tab}/{eot}) never reach the words on
    the screens or the Looks rehearsal page, a broken block is refused at import without touching
    the library, and the song keeps the exact source its import brought, through edits and a restart."""
    tabbed = ("{title: Tab Song}\r\n{key: G}\r\n{c: Verse 1}\r\n[G]First line [C]of words\r\n[D]Second line\r\n"
              "{start_of_tab: Intro}\r\ne|--0--2--|\r\nB|--1--3--|\r\n{end_of_tab}\r\n[E]Third line\r\n"
              "{soc}\r\n[Em]Chorus words\r\n{eoc}\r\n")
    made = P.Presenter(Path(tmp) / "tabs", None)
    song_id = made.import_song("tabbed.cho", tabbed.encode("utf-8"))
    song = made.songs[song_id]
    check(song.get("source") == tabbed, "an import keeps the file's exact source as its own field, line breaks and all")
    check([s["label"] for s in song["sections"]] == ["Verse 1", "Chorus"],
          "a tab block takes no section of its own, and the sections around it stay")
    check(song["sections"][0]["text"] == "First line of words\nSecond line\nThird line",
          "guitar tab never becomes lyrics")
    check(song["sections"][0].get("chart") == "[G]First line [C]of words\n[D]Second line\n[E]Third line",
          "the chords beside a tab block are kept")
    check(song["key"] == "G", "a tab block does not disturb the song's key")

    # what the Looks rehearsal page reads: the service's slides, and the live slide on the screens
    item_id = made.change({"command": "service.add", "type": "song", "songId": song_id})["made"]
    made.change({"command": "take", "itemId": item_id, "slide": 0})
    served = json.dumps(made.state()["service"]["items"])
    live = json.dumps(made.snapshot())
    check("e|" not in served and "--0--" not in served, "the service's slides the Looks page reads carry no tab content")
    check("e|" not in live and "--0--" not in live, "the live slide and its chart on the screens carry no tab content")

    short = P.parse_song("{title: T}\n{sov}\n[G]Verse opens\n{sot}\ne|-5-|\n{eot}\n[D]Verse closes\n")
    check([s["text"] for s in short["sections"]] == ["Verse opens\nVerse closes"]
          and short["sections"][0]["chart"] == "[G]Verse opens\n[D]Verse closes",
          "the {sot} and {eot} short names work the same, and the verses on either side keep their chords")
    held = P.parse_song("{title: T}\nWords\n[G]\n{start_of_tab}\ne|x|\n{end_of_tab}\nMore words")
    check(held["sections"][0]["text"] == "Words\nMore words" and held["sections"][0]["chart"] == "Words\n[G]More words",
          "a chord waiting before a tab block still lands on the next line of words")
    check(refused(lambda: P.parse_song("{sot}\ne|x|\n{eot}\n"), "no words"), "a file that is only a tab block has no words")

    # broken blocks are refused with a clear word, and the library is left exactly as it was
    disk = (Path(tmp) / "tabs" / "songs.json").read_bytes()
    check(refused(lambda: made.import_song("broken.cho", "{title: Broken}\nWords\n{sot}\nnever closed\n".encode()), "never closed"),
          "a tab block that is never closed is refused at import")
    check(refused(lambda: made.import_song("stray.cho", "{title: Stray}\nWords\n{end_of_tab}\nMore\n".encode()), "open"),
          "an {end_of_tab} with nothing open is refused at import")
    check(refused(lambda: made.import_song("half.cho", "{title: Half}\n{start_of_tab\nWords\n".encode()), "whole directive"),
          "a tab marker that is not a whole directive is refused at import")
    check(len(made.songs) == 1 and (Path(tmp) / "tabs" / "songs.json").read_bytes() == disk,
          "a refused import leaves the library untouched")

    # a half-written tab marker is refused even when it is the only thing ChordPro-like in the file:
    # detection must not need the closing brace, and the refusal happens before anything is saved
    for half in ("{start_of_tab\nWords here\n", "{sot\nWords here\n", "{end_of_tab\nWords here\n", "{eot\nWords here\n", "{sot extra\nWords\n"):
        check(refused(lambda half=half: P.parse_song(half)), f"a half-written tab marker ({half.splitlines()[0]}) is refused, not read as words")
    check(refused(lambda: made.import_song("sot.cho", "{sot\nWords here\n".encode()), "whole directive"),
          "a file whose only marker is half-written is refused at import")
    check(len(made.songs) == 1 and (Path(tmp) / "tabs" / "songs.json").read_bytes() == disk,
          "and the library is left untouched again")
    literal = P.finish(P.parse_song("Sot Song\n\nVerse 1\nWe wait for the Lord {sot to speak\nand {eot grace comes\n"))
    check([s["text"] for s in literal["sections"]] == ["We wait for the Lord {sot to speak\nand {eot grace comes"],
          "a brace-like phrase inside words never makes a plain song ChordPro, and stays as words")

    # the source is kept exactly through every kind of edit, and only a new import sets a new one
    made.change({"command": "slide.edit", "songId": song_id, "section": 0, "piece": 0, "text": "First line of words"})
    check(made.songs[song_id]["source"] == tabbed and made.songs[song_id]["sections"][0]["text"] == "First line of words\nThird line",
          "a slide edit keeps the source exactly and changes only the words")
    made.change({"command": "song.set", "songId": song_id, "order": "V1 C"})
    check(made.songs[song_id]["source"] == tabbed, "changing a song's order keeps the source exactly")
    made.change({"command": "song.save", "song": {"id": song_id, "text": made.song(song_id)["text"]}})
    check(made.songs[song_id]["source"] == tabbed, "saving the song's own words from the editor keeps the source exactly")
    made.change({"command": "song.save", "song": {"id": song_id, "text": "{title: Tab Song}\n[Am]New words\n"}})
    check(made.songs[song_id]["source"] == tabbed and made.songs[song_id]["sections"][0]["text"] == "New words",
          "an edit whose words happen to be ChordPro (without a tab block) keeps the imported source and takes the new words")
    given = made.song(song_id)
    given["source"] = "replaced by a page"
    given.pop("text", None)
    made.change({"command": "song.save", "song": given})
    check(made.songs[song_id]["source"] == tabbed, "a page cannot change a song's source")
    made.change({"command": "song.save", "song": {"title": "Fresh", "sections": [{"label": "Verse", "text": "hi"}], "source": "sneaky"}})
    check(all("source" not in s for s in made.songs.values() if s["title"] == "Fresh"),
          "a song made in the editor, not imported, gets no source")
    fresh_id = next(i for i, s in made.songs.items() if s["title"] == "Fresh")
    made.change({"command": "song.delete", "id": fresh_id})

    # the source is on disk, and survives a restart and the edits after it
    check(json.loads((Path(tmp) / "tabs" / "songs.json").read_text())["songs"][0]["source"] == tabbed,
          "the exact source is what the library saves")
    again = P.Presenter(Path(tmp) / "tabs", None)
    check(again.songs[song_id]["source"] == tabbed, "the source is kept after a restart")
    again.change({"command": "slide.edit", "songId": song_id, "section": 0, "piece": 0, "text": "New WORDS"})
    check(again.songs[song_id]["source"] == tabbed and again.songs[song_id]["sections"][0]["text"] == "New WORDS",
          "an edit after a restart still keeps the source exactly")

    # an oversize source is refused, never cut short to fit
    check(refused(lambda: P.check_song(dict(song, source="x" * 200_001)), "longer"),
          "a source too long to keep is refused rather than truncated")
    check(P.check_song(dict(song, source=tabbed))["source"] == tabbed, "a source the library can hold is kept letter for letter")

    # a new song pasted into the song editor as ChordPro takes the submitted text as its new source,
    # exactly as a file import's is — CRLF and all — and it survives later edits and a restart
    pasted = ("{title: Pasted Song}\r\n{key: G}\r\n{c: Verse 1}\r\n[G]First line\r\n"
              "{start_of_tab: Intro}\r\ne|--0--|\r\n{end_of_tab}\r\n[D]Second line\r\n")
    pasted_id = made.change({"command": "song.save", "song": {"text": pasted}})["made"]
    check(made.songs[pasted_id]["source"] == pasted, "a new song pasted as ChordPro keeps the submitted text as its source, line breaks and all")
    check([s["label"] for s in made.songs[pasted_id]["sections"]] == ["Verse 1"]
          and made.songs[pasted_id]["sections"][0]["text"] == "First line\nSecond line",
          "the pasted song's words are clean, with the tab block out of them")
    made.change({"command": "slide.edit", "songId": pasted_id, "section": 0, "piece": 0, "text": "First LINE"})
    made.change({"command": "song.save", "song": {"id": pasted_id, "text": made.song(pasted_id)["text"]}})
    check(made.songs[pasted_id]["source"] == pasted, "edits to a pasted song keep its source exactly")
    check(P.Presenter(Path(tmp) / "tabs", None).songs[pasted_id]["source"] == pasted, "a pasted song's source is kept after a restart")
    plain_id = made.change({"command": "song.save", "song": {"text": "Plain New\n\nVerse 1\njust words\n"}})["made"]
    check("source" not in made.songs[plain_id], "a new song made from plain text gets no source")
    made.change({"command": "song.save", "song": {"text": "Plain Two\n\nVerse 1\njust words\n", "source": "sneaky"}})
    check("source" not in [s for s in made.songs.values() if s["title"] == "Plain Two"][0],
          "a page-sent source on a new save is not trusted")

    # a tab block in the words of a song that already exists is refused before any write, whether
    # the song has a source or not; ordinary edits keep working and keep the source
    disk = (Path(tmp) / "tabs" / "songs.json").read_bytes()
    pasted_text = "{title: Tab Song}\n{sov}\nNew words\n{sot}\ne|--9--|\n{eot}\n"
    check(refused(lambda: made.change({"command": "song.save", "song": {"id": song_id, "text": pasted_text}}), "tab block"),
          "saving a tab block into an imported song is refused")
    check(refused(lambda: made.change({"command": "song.save", "song": {"id": plain_id, "text": pasted_text}}), "tab block"),
          "saving a tab block into a song with no source is refused too")
    check(len(made.songs) == 4 and (Path(tmp) / "tabs" / "songs.json").read_bytes() == disk,
          "and the refused saves change nothing in the library")
    check(refused(lambda: made.change({"command": "song.save", "song": {"id": song_id, "text": "{title: " + made.songs[song_id]["title"] + "}\n{sot\nbroken\n"}}), "whole directive"),
          "a broken tab block in a save is refused before anything is written")
    check((Path(tmp) / "tabs" / "songs.json").read_bytes() == disk, "and that save changed nothing either")
    made.change({"command": "song.save", "song": {"id": plain_id, "text": "Plain Edited\n\nVerse 1\nplain words, no braces to speak of\n"}})
    check("source" not in made.songs[plain_id] and made.songs[plain_id]["title"] == "Plain Edited",
          "a plain edit of a song with no source still works and invents none")
    made.change({"command": "song.save", "song": {"id": song_id, "text": made.song(song_id)["text"]}})
    check(made.songs[song_id]["source"] == tabbed, "a tab-free editor save of an imported song keeps its source")

    # every decision runs on the one normalized form parse_song reads, so a marker hidden behind any
    # kind of line break, or a leading mark, is seen the same way — and the source kept is the text
    # exactly as it was submitted
    ls = "\u2028"
    spaced = "Some words" + ls + "{start_of_tab}" + ls + "e|--0--|" + ls + "{end_of_tab}" + ls + "More words"
    spaced_id = made.change({"command": "song.save", "song": {"text": spaced}})["made"]
    check(made.songs[spaced_id]["source"] == spaced, "a new song whose lines all break on U+2028 keeps its exact submitted source")
    check("e|--0--|" not in json.dumps(made.songs[spaced_id]["sections"]), "and its tab block is out of the words")
    bom = "\ufeff{title: BOM Song}\n{sov}\nWords\n"
    bom_id = made.change({"command": "song.save", "song": {"text": bom}})["made"]
    check(made.songs[bom_id]["source"] == bom, "a leading mark is kept in the source exactly as submitted")
    disk = (Path(tmp) / "tabs" / "songs.json").read_bytes()
    check(refused(lambda: made.change({"command": "song.save", "song": {"id": song_id, "text": "words" + ls + "{sot}\ne|x|\n{eot}\nmore"}}), "tab block"),
          "a tab marker hidden behind a U+2028 break is refused for an existing song too")
    check(refused(lambda: made.change({"command": "song.save", "song": {"id": plain_id, "text": "\ufeff{sot}\ne|y|\n{eot}\nmore words"}}), "tab block"),
          "and one hidden behind a leading mark is refused as well")
    check((Path(tmp) / "tabs" / "songs.json").read_bytes() == disk, "neither of those refusals changed the library")
    hidden = made.change({"command": "song.save", "song": {"id": plain_id, "text": "Plain Third\n\nVerse 1\nsingers" + ls + " sing {sot praise\n"}})["made"]
    check(hidden == plain_id and "source" not in made.songs[plain_id]
          and "{sot praise" in made.songs[plain_id]["sections"][0]["text"],
          "a brace phrase behind a U+2028 break in plain words stays plain, with no source invented")


def tracks_sections(tmp):
    midi = FakeMidi()
    path = Path(tmp) / "tracks"
    p = P.Presenter(path, midi)
    song = {"title": "Rehearsal", "key": "C", "order": "V1 C V1 C",
            "sections": [{"label": "Verse 1", "text": "First"},
                         {"label": "Chorus", "text": "One\n\nTwo", "cue": {"note": 20}, "cues": {"1": {"note": 22}}}],
            "arrangements": {"Short": "C V1 C"}}
    sid = p.change({"command": "song.save", "song": song})["made"]
    add = {"command": "service.add", "type": "song", "songId": sid}
    item = p.change(dict(add, arrangement="Short"))["made"]
    other = p.change(add)["made"]
    p.change({"command": "service.update", "id": item, "key": "G"})
    p._item(item)["music"] = {"sourceKey": "C", "sections": {"Chorus": "[C]One\n\nTwo"}}
    p._item(item)["cue"] = {"note": 30, "velocity": 80, "channel": 1}
    take = {"command": "tracks.take", "itemId": item, "songId": sid, "key": "G", "part": 2,
            "parts": ["Chorus", "Verse 1", "Chorus"], "take": p.live["take"], "rev": p.rev}
    rename = {"command": "section.rename", "songId": sid, "itemId": item, "section": 1,
              "was": "Chorus", "order": [1, 0, 1], "label": "Bridge"}
    for bad in ({"itemId": other}, {"songId": "missing"}, {"part": True}, {"part": 3}, {"key": "C"},
                {"rev": p.rev - 1}, {"take": -1}, {"parts": ["Chorus", "Chorus", "Verse 1"]}):
        check(refused(lambda: p.change({**take, **bad})), f"Tracks rejects a wrong binding {bad}")
    check(not p.live["showing"] and not midi.sent, "rejected jumps leave the screens and MIDI untouched")
    try:
        live = p.change(take)["live"]
    except P.PresenterError as error:
        check(False, f"Tracks can jump to the second chorus without sending MIDI ({error})")
    else:
        check(live["slide"] == 3 and live.get("tracks") and not midi.sent and not p.cues_sent,
              "Tracks jumps to the second chorus, at its first slide, without sending MIDI")
        check(refused(lambda: p.change(take)), "a delayed Tracks retry cannot replay an old jump")
        check(refused(lambda: p.change(dict(rename, itemId=other, order=[0, 1, 0, 1]))),
              "a song live from another service slot cannot be renamed")
        pending = dict(take, rev=p.rev, take=p.live["take"], part=1, outgoing=2)
        p.change({"command": "take", "itemId": item, "slide": 4})
        check(not refused(lambda: p.change(pending)) and p.live["slide"] == 2,
              "a last moment manual advance inside the outgoing section allows the next boundary")
        manual = p.change({"command": "take", "itemId": item, "slide": 2})
        check(not manual["live"].get("tracks"), "manual takes end Tracks ownership")
        p.change(dict(take, rev=p.rev, take=p.live["take"]))
        stale = dict(take, rev=p.rev, take=p.live["take"])
        check(not p.change({"command": "clear"})["live"].get("tracks") and refused(lambda: p.change(stale)),
              "Clear releases Tracks and rejects a delayed take even if the take counter is unchanged")
        fresh = dict(stale, rev=p.rev)
        check(refused(lambda: p.change(fresh)) and not refused(lambda: p.change(dict(fresh, start=True))),
              "after Clear all only deliberate Play with a fresh revision can restore output")
        p.change({"command": "clear"})
    for bad in ({"itemId": other}, {"songId": "missing"}, {"section": True}, {"order": [1, 0]}, {"was": "Old"},
                {"label": "VERSE 1"}, {"label": "A, B"}, {"label": " "}, {"label": "a" * 41}):
        check(refused(lambda: p.change({**rename, **bad})), f"unsafe section rename refused {bad}")
    try:
        p.change(rename)
    except P.PresenterError as error:
        check(False, f"renaming a section updates every arrangement without changing words or cues ({error})")
        return
    restored = P.Presenter(path)
    first, second = restored.state()["service"]["items"]
    check([s["label"] for s in first["slides"]] == ["Bridge", "Bridge", "Verse 1", "Bridge", "Bridge"]
          and [s["section"] for s in second["slides"]] == [0, 1, 1, 0, 1, 1]
          and first["arrangement"] == "Short"
          and P.resolve_order(dict(restored.songs[sid], order=first["song"]["arrangements"]["Short"])) == [1, 0, 1],
          "section rename preserves the library, named and service orders across restart")
    check(first["slides"][0]["chart"] == "[C]One" and first["slides"][3]["color"] == P.color_of("Bridge")
          and [s["cue"]["note"] for s in first["slides"] if s.get("cue")] == [20, 22, 20, 22],
          "renamed sections keep borrowed chords and slide cues, and share one color")
    chart_copy = P.Presenter(path)
    chart_copy._item(item)["music"]["sections"]["Intro"] = "[C]First"
    check(refused(lambda: chart_copy.change(dict(rename, section=0, was="Verse 1", label="Intro"))),
          "a rename cannot attach an unrelated chart with matching words")
    p = P.Presenter(path)
    arrange = {"command": "tracks.order", "itemId": item, "songId": sid, "order": [1, 0, 1],
               "next": [0, 0], "was": ["Bridge", "Verse 1", "Bridge"]}
    for bad in ({"order": [0, 1]}, {"was": ["Bridge"]}, {"songId": "missing"}, {"next": [2]},
                {"next": []}, {"next": [True]}, {"next": [-1]}, {"next": "V1"}):
        check(refused(lambda: p.change({**arrange, **bad})), f"unsafe Tracks order refused {bad}")
    p.change({"command": "take", "itemId": item, "slide": 3})
    check(refused(lambda: p.change(arrange)), "Tracks cannot rearrange the item on screen")
    p.change({"command": "clear", "layer": "slide"})
    before = p.songs[sid]
    stale = dict(take, rev=p.rev, take=p.live["take"], parts=arrange["was"])
    try:
        result = p.change(arrange)
    except P.PresenterError as error:
        check(False, f"Tracks can rearrange only the selected service item ({error})")
        return
    changed, untouched = result["service"]["items"]
    check([s["section"] for s in changed["slides"]] == [0, 0] and "arrangement" not in changed
          and untouched == second and result["live"]["slide"] is None and not result["live"]["showing"],
          "removing Bridge repeats only the selected service item's verse and resets the old slide")
    check(refused(lambda: p.change(stale)) and refused(lambda: p.change(dict(stale, rev=p.rev))),
          "old jumps cannot display a removed lyric, even after polling the new revision")
    reloaded = P.Presenter(path)
    check(reloaded.songs[sid] == before and reloaded.state()["service"]["items"][0]["slides"] == changed["slides"],
          "the service order persists without changing the source song or saved arrangements")

    restored.change({"command": "service.update", "id": other, "order": "V1 V1 B"})
    check(P.Presenter(path)._item(other).get("recordingRepeats") == [0, 1, 1],
          "a typed cut keeps the surviving second Bridge after reopening")

    restored.change(dict(take, rev=restored.rev, take=restored.live["take"],
                         parts=["Bridge", "Verse 1", "Bridge"]))
    check(refused(lambda: restored.change({"command": "service.update", "id": item, "order": "V1 B"})),
          "a typed cut cannot silently replace a linked lyric on air")
    restored.import_plan({"title": "Next", "items": []})
    check(not restored.state()["live"].get("tracks"), "replacing the service also releases Tracks ownership")


def main():
    words()
    late_ports()
    propresenter_files()
    with tempfile.TemporaryDirectory() as tmp:
        service(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        long_songs(tmp)
        midi_ports()
        encodings(tmp)
        song_formats(tmp)
        bracketed_words(tmp)
        format_rules(tmp)
        editor_round_trip(tmp)


        bibles(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        slide_cues(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        video_takes(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        decks(tmp)
        sunday_items(tmp)
        planning_center(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        song_editing(tmp)
        tracks_sections(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        chordpro_tabs(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        text_revisions(Path(tmp) / "text")
        replace_powerpoint(tmp)
        through_spine(tmp)
    print(f"\n{len(failures)} failed" if failures else "\nAll presenter checks passed.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
