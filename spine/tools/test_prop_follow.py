#!/usr/bin/env python3
"""Checks the ProPresenter follower (tools/prop_follow.py): taking the live cue, matching a deck to a
song in the service, and reading a deck again when the booth changes it during the service, which
is what broke on Dec 13 when a loop grew from 11 to 16 cues. Also the client against a stand-in of
ProPresenter's network API on a local port, shaped like the answers saved that Sunday. Every file
is in a temporary folder. Exits 1 on any failure.

Run: python3 tools/test_prop_follow.py
"""
import json
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import presenter as P
import prop_follow as F

failures = []


def check(ok, message):
    print(("ok    " if ok else "FAIL  ") + message)
    if not ok:
        failures.append(message)


class FakeProp:
    """Decks by uuid: {"name", "cues": [text, ...]}; live is (uuid, cue) or None."""

    def __init__(self):
        self.decks, self.live, self.down, self.broken, self.reads = {}, None, False, set(), []

    def slide_index(self):
        if self.down:
            raise OSError("Connection refused")
        if self.live is None:
            return None
        uuid, cue = self.live
        deck = self.decks[uuid]
        return {"uuid": uuid, "name": deck["name"], "index": cue, "count": len(deck["cues"])}

    def presentation(self, uuid):
        self.reads.append(uuid)
        if uuid in self.broken:
            raise OSError("timed out")
        deck = self.decks[uuid]
        return {"name": deck["name"], "count": len(deck["cues"]), "texts": list(deck["cues"])}

    def thumbnail(self, uuid, cue):
        return f"{uuid}-{cue}-{len(self.decks[uuid]['cues'])}".encode()


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


SONG = """The Joy

Verse 1
Joy to the world the Lord is come
Let earth receive her King

Verse 2
Joy to the earth the Savior reigns
Let men their songs employ
"""


def presenter_with_song(folder):
    made = P.Presenter(folder)
    made.settings["linesPerSlide"] = 2
    song_id = made._keep_song(P.check_song(P.parse_song(SONG)))
    song_id = song_id["id"] if isinstance(song_id, dict) else song_id
    made.change({"command": "service.add", "type": "song", "songId": song_id})
    return made, made.service["items"][0]["id"]


def live(made):
    return made.live["itemId"], made.live["slide"], made.live["showing"]


def test_powerpoint_guard(folder):
    made = P.Presenter(folder)
    prop = FakeProp()
    follower = F.Follower(made, prop, clock=Clock(), say=lambda line: None)
    prop.decks["ANN"] = {"name": "Announcements", "cues": ["Welcome", "Coffee after"]}
    prop.live = ("ANN", 0)
    follower.step()
    item_id = follower.matches["ANN"]["itemId"]
    made.change({"command": "clear"})
    original = made._item(item_id)["pictures"]
    check("deckVersion" not in made.state()["service"]["items"][0],
          "the operator is not offered PowerPoint updates on follower stills")
    try:
        made.replace_powerpoint(item_id, "legacy", [dict(p, notes="Unrelated sermon") for p in original])
        check(False, "the server refuses to replace a followed deck with a PowerPoint")
    except P.PresenterError:
        check(made._item(item_id)["pictures"] == original, "the server preserves follower stills")
    prop.live = ("ANN", 1)
    follower.step()
    check(live(made) == (item_id, 1, True), "the next ProPresenter cue still goes live after a rejected update")
    made._item(item_id)["deckVersion"] = "old"
    prop.live = ("ANN", 0)
    follower.step()
    check("deckVersion" not in made.state()["service"]["items"][0] and live(made) == (item_id, 0, True),
          "a saved deck version cannot override follower ownership")


def test_follow(folder):
    made, song_item = presenter_with_song(folder)
    texts = [slide["text"] for slide in made._slides(made._item(song_item))]
    song_slides = len(texts)
    prop, clock, said = FakeProp(), Clock(), []
    follower = F.Follower(made, prop, clock=clock, say=said.append)

    prop.decks["LOOP"] = {"name": "Pre-Post Service Slides", "cues": [""] * 11}
    prop.decks["JOY"] = {"name": "The Joy - Joy to the World", "cues": list(texts)}
    prop.live = ("LOOP", 3)
    follower.step()
    loop_item = follower.matches["LOOP"]["itemId"]
    check(live(made) == (loop_item, 3, True), "a deck the service does not have is read as stills and its live cue is taken")
    check(len(made._item(loop_item)["pictures"]) == 11 and made._item(loop_item)["pictures"][3]["file"], "the stills item has a picture for each of the 11 cues")
    prop.live = ("LOOP", 4)
    reads = len(prop.reads)
    follower.step()
    check(live(made) == (loop_item, 4, True) and len(prop.reads) == reads, "the next cue is taken without reading the deck again")

    # Dec 13, 08:07: the booth loop grew from 11 to 16 cues during pre-service.
    prop.decks["LOOP"]["cues"] = [""] * 16
    prop.live = ("LOOP", 13)
    follower.step()
    check(follower.matches["LOOP"] == {"itemId": loop_item, "count": 16}, "when the loop grows to 16 cues the same item is refilled, not a new one")
    check(len(made._item(loop_item)["pictures"]) == 16 and live(made) == (loop_item, 13, True),
          "cue 13 of the grown loop is taken at once (on Dec 13 the follower cleared and ignored it)")
    check(sum(1 for i in made.service["items"] if i.get("follows") == "LOOP") == 1, "the service still holds one stills item for the loop")
    check(any("was 11" in line for line in said), "the log says the deck was read again and what it was")

    prop.live = ("JOY", 1)
    follower.step()
    check(follower.matches["JOY"]["itemId"] == song_item and live(made) == (song_item, 1, True),
          "a deck named after a song in the service, whose cues have the song's words in order, takes the song's slide")

    # The worship leader switches arrangement: the song deck now has more cues than the song has slides.
    prop.decks["JOY"]["cues"] = texts + ["Tag", "Tag"]
    prop.live = ("JOY", song_slides + 1)
    follower.step()
    stills = follower.matches["JOY"]["itemId"]
    items = [i["id"] for i in made.service["items"]]
    check(stills != song_item and made._item(song_item)["type"] == "song", "a song whose deck changed keeps its words, and the follower stops taking its slides")
    check(items.index(stills) == items.index(song_item) + 1, "the stills for the changed song go right after the song")
    check(live(made) == (stills, song_slides + 1, True), "the cue past the song's old end is taken from the stills")

    prop.live = None
    follower.step()
    check(not made.live["showing"], "the screens clear when ProPresenter shows no presentation")

    prop.down = True
    follower.step()
    follower.step()
    check(follower.last == ("offline",) and sum("did not answer" in line for line in said) == 1,
          "ProPresenter going away clears the screens and is written down once")
    prop.down = False

    prop.decks["NEW"] = {"name": "Offering", "cues": ["", ""]}
    prop.broken.add("NEW")
    prop.live = ("NEW", 0)
    follower.step()
    follower.step()
    check(prop.reads.count("NEW") == 1 and not made.live["showing"], "a deck that cannot be read clears the screens and is not asked for again at once")
    clock.now += F.RETRY + 1
    prop.broken.discard("NEW")
    follower.step()
    check(prop.reads.count("NEW") == 2 and live(made) == (follower.matches["NEW"]["itemId"], 0, True), "it is read again after RETRY seconds and then taken")

    prop.live = ("NEW", 7)
    follower.step()
    check(not made.live["showing"], "a cue past the end of the item clears rather than taking a wrong slide")

    again = F.Follower(P.Presenter(folder), prop, clock=clock, say=said.append)
    check(again.matches == follower.matches, "the matches are kept in follow.json and read back at the next start")
    removed = P.Presenter(folder)
    removed.change({"command": "service.remove", "id": follower.matches["NEW"]["itemId"]})
    prop.live = ("NEW", 1)
    reads = prop.reads.count("NEW")
    third = F.Follower(removed, prop, clock=clock, say=said.append)
    third.step()
    check(prop.reads.count("NEW") == reads + 1 and removed.live["showing"], "a matched item the operator removed is read again and put back")


def test_review_cases(folder):
    """What a cold review found: a song deck in another order, a reordered song, a new service, a take
    that fails, a deck with no cue count, and an error the follower did not expect."""
    made, song_item = presenter_with_song(folder)
    texts = [slide["text"] for slide in made._slides(made._item(song_item))]
    prop, clock, said = FakeProp(), Clock(), []
    follower = F.Follower(made, prop, clock=clock, say=said.append)

    prop.decks["JOY"] = {"name": "The Joy", "cues": list(reversed(texts))}
    prop.live = ("JOY", 0)
    follower.step()
    item = made._item(made.live["itemId"])
    check(item["type"] == "pictures" and made.live["slide"] == 0,
          "a song deck with the same count but another order is not taken as the song: its stills are")

    folder2 = folder / "second"
    made2, song2 = presenter_with_song(folder2)
    texts2 = [slide["text"] for slide in made2._slides(made2._item(song2))]
    prop.decks["JOY2"] = {"name": "The Joy", "cues": list(texts2)}
    follower2 = F.Follower(made2, prop, clock=clock, say=said.append)
    prop.live = ("JOY2", 0)
    follower2.step()
    check(made2.live["itemId"] == song2, "a song deck with the song's words in order is taken as the song")
    song_id = made2._item(song2)["songId"]
    made2.change({"command": "clear"})
    made2.change({"command": "service.new", "title": "Next week"})
    made2.change({"command": "service.add", "type": "song", "songId": song_id})
    new_song = made2.service["items"][0]["id"]
    prop.live = ("JOY2", 1)
    follower2.step()
    check(made2.live["itemId"] == new_song and made2._item(new_song)["type"] == "song",
          "after a new service the saved deck is matched to the song again, not read as stills")

    prop.decks["JOY2"]["cues"] = list(reversed(texts2))
    clock.now += F.RECHECK + 1
    follower2.step()
    check(made2._item(made2.live["itemId"])["type"] == "pictures",
          "when the booth reorders the song's deck without changing the count, the follower stops taking the song")

    prop.decks["LOOP"] = {"name": "Loop", "cues": ["", "", ""]}
    prop.live = ("LOOP", 1)
    follower2.step()
    loop = follower2.matches["LOOP"]["itemId"]
    original = made2.change
    def failing(asked):
        if asked.get("command") == "take":
            raise P.PresenterError("That slide is no longer in the item.")
        return original(asked)
    made2.change = failing
    prop.live = ("LOOP", 2)
    follower2.step()
    made2.change = original
    check(not made2.live["showing"], "a take that fails clears the screens rather than leaving the old slide up")

    class NoCount(FakeProp):
        def slide_index(self):
            live = super().slide_index()
            return dict(live, count=None) if live else live
    quiet = F.Follower(made2, NoCount(), clock=clock, say=said.append)
    quiet.prop.decks, quiet.prop.live = prop.decks, ("LOOP", 0)
    quiet.step()
    check(not made2.live["showing"], "with no cue count from ProPresenter nothing is taken")

    import http.client
    class Cut(FakeProp):
        def slide_index(self):
            raise http.client.IncompleteRead(b"")
    cut = F.Follower(made2, Cut(), clock=clock, say=said.append)
    check(cut.step() == ("offline",), "a reply cut off mid-body counts as ProPresenter not answering")
    class Odd(FakeProp):
        def slide_index(self):
            raise RuntimeError("something nobody expected")
    odd = F.Follower(made2, Odd(), clock=clock, say=said.append)
    F.EVERY, F.OFFLINE_WAIT = 0.01, 0.0
    odd.start()
    import time as _t
    _t.sleep(0.2)
    alive = odd.thread.is_alive()
    odd.stop()
    check(alive and any("RuntimeError" in line for line in said), "an error the follower did not expect is written down and the follower keeps going")


def test_second_review(folder):
    """What a second, independent review found: words drawn twice over stills, a deck changed without
    changing its count, the screen changed behind the follower's back, a cue that moved on while a deck
    was read, an empty picture, a damaged follow.json, an old clock reading, and lyrics in another script."""
    made, song_item = presenter_with_song(folder)
    prop, clock, said = FakeProp(), Clock(), []
    follower = F.Follower(made, prop, clock=clock, say=said.append)

    prop.decks["ANN"] = {"name": "Announcements", "cues": ["Welcome", "Coffee after"]}
    prop.live = ("ANN", 0)
    follower.step()
    ann = follower.matches["ANN"]["itemId"]
    shown = made._slides(made._item(ann))[0]
    check(shown["text"] == "" and shown["notes"] == "Welcome" and shown["image"],
          "a still's words stay in the operator's notes, not drawn again over the picture on the audience screen")

    made.change({"command": "clear"})
    follower.step()
    check(live(made) == (ann, 0, True), "when the operator clears while ProPresenter still shows the cue, the next look puts it back")

    old = made._item(ann)["pictures"][1]["file"]
    original = prop.thumbnail
    prop.thumbnail = lambda uuid, cue: original(uuid, cue) + (b"-new" if cue == 1 else b"")
    prop.live = ("ANN", 1)
    follower.step()
    check(made._item(ann)["pictures"][1]["file"] != old and live(made) == (ann, 1, True),
          "a cue whose picture changed in ProPresenter without the count changing goes up with its new picture")
    prop.thumbnail = original

    class Moves(FakeProp):
        def __init__(self):
            super().__init__()
            self.looks = 0
        def slide_index(self):
            self.looks += 1
            live = super().slide_index()
            return dict(live, index=2) if live and self.looks > 1 else live
    moving = Moves()
    moving.decks["LONG"] = {"name": "Long loop", "cues": [""] * 4}
    moving.live = ("LONG", 0)
    mover = F.Follower(made, moving, clock=clock, say=said.append)
    mover.step()
    check(live(made) == (mover.matches["LONG"]["itemId"], 2, True), "after a slow read the cue ProPresenter shows now is taken, not the one from before the read")

    class Blank(FakeProp):
        def thumbnail(self, uuid, cue):
            return b"" if cue == 1 else super().thumbnail(uuid, cue)
    blank = Blank()
    blank.decks["GAP"] = {"name": "Gap", "cues": ["", ""]}
    blank.live = ("GAP", 0)
    gap = F.Follower(made, blank, clock=clock, say=said.append)
    gap.step()
    check("GAP" not in gap.matches and not made.live["showing"], "a cue with no picture fails the read, so it is tried again rather than kept blank")

    (made.folder / "follow.json").write_text("[1, 2")
    damaged = F.Follower(made, prop, clock=clock, say=said.append)
    check(damaged.matches == {} and any("without the saved matches" in line for line in said), "a damaged follow.json starts the follower empty instead of stopping the spine")

    P.write_json(made.folder / "follow.json", {"X": {"itemId": song_item, "count": 2, "words": ["a"], "checked": 10_000_000.0}})
    reloaded = F.Follower(made, prop, clock=clock, say=said.append)
    check("checked" not in reloaded.matches["X"], "a song check time from before a restart is dropped, so the deck is checked again")

    check(F.words("恩典 奇妙, 主!") == "恩典 奇妙 主" and F.words("Él es Señor") == "él es señor", "words keep letters of any script")


class Answers(BaseHTTPRequestHandler):
    deck = None

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/v1/presentation/slide_index":
            body = json.dumps({"presentation_index": {"index": 2, "total_cues": 3,
                               "presentation_id": {"uuid": "270FFD03-094F-48F8-8E21-A04089BE6017", "name": "Pre-Post Service Slides", "index": 1}}}).encode()
        elif self.path == "/v1/presentation/270FFD03-094F-48F8-8E21-A04089BE6017":
            body = json.dumps(self.deck).encode()
        elif self.path.startswith("/v1/presentation/270FFD03-094F-48F8-8E21-A04089BE6017/thumbnail/1?quality="):
            body = b"\xff\xd8jpeg"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def test_client():
    slide = {"enabled": True, "notes": "", "text": "", "label": "Pre-Post Show Slides", "size": {"width": 1920, "height": 1080}}
    Answers.deck = {"presentation": {"id": {"uuid": "270FFD03-094F-48F8-8E21-A04089BE6017", "name": "Pre-Post Service Slides", "index": 1},
                                     "groups": [{"name": "", "slides": [slide]}, {"name": "", "slides": [dict(slide, text="Welcome")]},
                                                {"name": "", "slides": [slide]}],
                                     "total_cues": 3, "current_arrangement": None}}
    server = ThreadingHTTPServer(("127.0.0.1", 0), Answers)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        prop = F.ProPresenter("127.0.0.1", server.server_address[1])
        check(prop.slide_index() == {"uuid": "270FFD03-094F-48F8-8E21-A04089BE6017", "name": "Pre-Post Service Slides", "index": 2, "count": 3},
              "the client reads the live presentation, cue and cue count")
        check(prop.presentation("270FFD03-094F-48F8-8E21-A04089BE6017") == {"name": "Pre-Post Service Slides", "count": 3, "texts": ["", "Welcome", ""],
                                                                           "labels": ["Pre-Post Show Slides"] * 3},
              "the client reads a deck's name, count, and the text and label of each cue")
        check(prop.thumbnail("270FFD03-094F-48F8-8E21-A04089BE6017", 1) == b"\xff\xd8jpeg", "the client fetches a cue's picture")
    finally:
        server.shutdown()
        server.server_close()
    check(F.address("presenter-mac.local:1025") == ("presenter-mac.local", 1025), "HOST:PORT is read")
    try:
        F.address("ProP-Mac.local")
        check(False, "an address with no port is refused")
    except ValueError:
        check(True, "an address with no port is refused")
    check(F.same_song("Joy to the World", "The Joy - Joy to the World") is False and F.same_song("The Joy", "The Joy - Joy to the World"),
          "a song matches a deck whose name starts with the song's title")


def main():
    with tempfile.TemporaryDirectory() as folder:
        test_powerpoint_guard(Path(folder))
    with tempfile.TemporaryDirectory() as folder:
        test_follow(Path(folder))
    with tempfile.TemporaryDirectory() as folder:
        test_review_cases(Path(folder))
    with tempfile.TemporaryDirectory() as folder:
        test_second_review(Path(folder))
    test_client()
    print(f"\n{len(failures)} failed" if failures else "\nAll passed.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
