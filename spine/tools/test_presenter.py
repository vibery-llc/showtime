#!/usr/bin/env python3
"""Checks the presenter (tools/presenter.py and its calls in tools/spine.py): reading songs from
SongSelect, ChordPro and plain text, the order and slides of a song, the service, taking and
stepping slides across items, clearing, the MIDI cues that go out with a slide, MIDI in moving the
slides, the screens' output key, and the calls through the spine. MIDI is a stand-in that writes
down what it is asked to send. Every file it uses is in a temporary folder. Exits 1 on any failure.

Run: python3 tools/test_presenter.py
"""
import http.client
import json
import sys
import tempfile
import threading
import time
from pathlib import Path

import presenter as P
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
        for page in ("presenter.html", "presenter.js", "presenter-output.html"):
            check(spine.ask("GET", f"/obs/pages/{page}", token=False)[0] == 200, f"the spine serves {page}")
        journal = [json.loads(line) for line in spine.inner.journal.read_text(encoding="utf-8").splitlines()]
        actions = [entry["action"] for entry in journal]
        check("presenter.change" in actions and "presenter.import" in actions, "presenter actions are written to the journal")
        check(all(entry["asked"] == {"bytes": len(SONGSELECT.encode("utf-8"))} or entry["action"] != "presenter.import" or "bytes" in entry["asked"]
                  for entry in journal), "an import's file is not copied into the journal, only its size")
        status, actions_list = spine.ask("GET", "/api/actions")
        check(any(a["name"] == "presenter.change" and a["risk"] == "air" for a in actions_list["actions"]), "the presenter's actions are in the action list")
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
    made.change({"command": "service.update", "id": names, "style": "full"})
    check(not made.snapshot()["slide"]["lower"], "the same text can fill the screen again")
    check(refused(lambda: made.change({"command": "service.update", "id": names, "style": "corner"}), "lower third"), "an unknown text style is refused")

    # a countdown whose time has gone stays at 0:00, and one with nothing after it stops at zero
    made.change({"command": "service.update", "id": count, "to": "9:00"})
    made.change({"command": "take", "itemId": count, "slide": 0})
    check(made.snapshot()["until"] < clock[0], "a time already gone today shows as zero")
    made.change({"command": "service.remove", "id": names})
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
    made.change({"command": "service.remove", "id": text_id})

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


def main():
    words()
    propresenter_files()
    with tempfile.TemporaryDirectory() as tmp:
        service(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        long_songs(tmp)
        midi_ports()
        encodings(tmp)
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
    with tempfile.TemporaryDirectory() as tmp:
        through_spine(tmp)
    print(f"\n{len(failures)} failed" if failures else "\nAll presenter checks passed.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
