#!/usr/bin/env python3
"""Follows ProPresenter's live slide with the presenter, for running SHOWTIME beside the booth.

Each second it asks ProPresenter's network API which presentation and cue are live
(GET /v1/presentation/slide_index) and takes the matching slide in the presenter. A presentation
is matched to a service item once, and the match is kept in follow.json in the presenter's folder.

When the booth changes a deck during the service (a loop grows from 11 to 16 cues, a song switches
arrangement, a deck the service never had goes up), the cue count no longer matches the item.
The follower then reads that deck again: ProPresenter's own picture of every cue
(GET /v1/presentation/{uuid}/thumbnail/{cue}), kept as a pictures item. A pictures item the
follower made is refilled in place; a song item keeps its words and a stills item is put after it.
The screens are cleared only while ProPresenter shows nothing or the deck cannot be read, and a
deck that could not be read is tried again after RETRY seconds.

A deck the follower has not seen is matched to a song in the service when the song's title starts
the deck's name (or the other way round) and the song's slides have, one by one, the same words as
the deck's cues. The match is checked again whenever the song's slides change and every RECHECK
seconds against the deck. Otherwise the deck becomes stills. Without ProPresenter's cue count
nothing is taken.

Started by the spine with --follow-propresenter HOST:PORT. Nothing is sent to ProPresenter but
GET requests.
"""
import http.client
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import presenter as P

EVERY = 1.0          # seconds between looks at ProPresenter
OFFLINE_WAIT = 3.0   # extra seconds after ProPresenter did not answer
RETRY = 10.0         # seconds before a deck that could not be read is read again
TIMEOUT = 3.0        # seconds for one request
QUALITY = 1280       # the width ProPresenter draws each cue's picture at
RECHECK = 30.0       # seconds between checks that a song's deck still has the song's words in order
READ_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, http.client.HTTPException, urllib.error.URLError)


class ProPresenter:
    """GET requests to ProPresenter's network API (Preferences > Network > Enable Network)."""

    def __init__(self, host, port, opener=None):
        self.base = f"http://{host}:{int(port)}"
        self.opener = opener or urllib.request.urlopen

    def _get(self, path):
        with self.opener(self.base + path, timeout=TIMEOUT) as answer:
            return answer.read()

    def slide_index(self):
        """{"uuid", "name", "index", "count"} of the live cue, or None while no presentation is live."""
        data = json.loads(self._get("/v1/presentation/slide_index") or b"null") or {}
        live = data.get("presentation_index") or {}
        ident = live.get("presentation_id") or {}
        if not ident.get("uuid") or type(live.get("index")) is not int:
            return None
        count = live.get("total_cues")
        return {"uuid": ident["uuid"], "name": ident.get("name") or "", "index": live["index"],
                "count": count if type(count) is int else None}

    def presentation(self, uuid):
        """The deck: its name, its cue count in the chosen arrangement, and the text of each cue."""
        data = json.loads(self._get("/v1/presentation/" + urllib.parse.quote(uuid)))["presentation"]
        slides = [(slide, group.get("name") or "") for group in data.get("groups") or [] for slide in group.get("slides") or []]
        count = data.get("total_cues")
        return {"name": (data.get("id") or {}).get("name") or "", "count": count if type(count) is int else len(slides),
                "texts": [slide.get("text") or "" for slide, _ in slides],
                "labels": [(slide.get("label") or group)[:120] for slide, group in slides]}

    def thumbnail(self, uuid, cue):
        return self._get(f"/v1/presentation/{urllib.parse.quote(uuid)}/thumbnail/{int(cue)}?quality={QUALITY}")


def words(text):
    """The words of a slide, in any script, lowercased and without punctuation."""
    return " ".join(re.findall(r"[^\W_]+", (text or "").casefold()))


def same_song(title, name):
    a, b = words(title), words(name)
    return bool(a and b) and (b == a or b.startswith(a + " ") or a.startswith(b + " "))


class Follower:
    def __init__(self, made, prop, clock=time.monotonic, say=print):
        self.made, self.prop, self.clock, self.say = made, prop, clock, say
        self.path = made.folder / "follow.json"
        try:
            saved = P.read_json(self.path, {})
        except (P.PresenterError, OSError, ValueError) as error:
            say(f"follow: starting without the saved matches: {error}")
            saved = {}
        if not isinstance(saved, dict):
            saved = {}
        self.matches = {uuid: m for uuid, m in saved.items()
                        if isinstance(m, dict) and isinstance(m.get("itemId"), str) and type(m.get("count")) is int}
        for m in self.matches.values():
            m.pop("checked", None)   # a monotonic clock reading means nothing after a restart: check again soon
        self.failed = {}       # (uuid, count) -> when reading that deck last failed
        self.last = None       # what was last done: ("take", itemId, slide), ("clear",) or ("offline",)
        self.stopping = threading.Event()
        self.thread = None

    # -- the presenter's side --
    def _save(self):
        P.write_json(self.path, self.matches)

    def _count(self, item_id):
        with self.made.news:
            item = self.made._item(item_id)
            return None if item is None else len(self.made._slides(item))

    def _song_words(self, item_id):
        """The words of each slide of a song item, as words() writes them, or None when it is not a song."""
        with self.made.news:
            item = self.made._item(item_id)
            if item is None or item["type"] != "song":
                return None
            return [words(slide.get("text")) for slide in self.made._slides(item)]

    def _showing(self, done):
        """Whether the presenter already shows what done asks for. The operator, or a slide that moves
        on by itself, can change the screen behind the follower's back; then it is done again."""
        with self.made.news:
            live = self.made.live
            if done[0] == "take":
                return live["showing"] and live["itemId"] == done[1] and live["slide"] == done[2]
            return not live["showing"]

    def _do(self, done):
        if done == self.last and self._showing(done):
            return
        try:
            if done[0] == "take":
                self.made.change({"command": "take", "itemId": done[1], "slide": done[2]})
            else:
                self.made.change({"command": "clear"})
        except P.PresenterError as error:
            # The item changed under the take: never leave a slide up that ProPresenter has left.
            self.say(f"follow: {error}")
            if done[0] == "take":
                self.last = None
                self._do(("clear",))
            return
        self.last = done

    def _match_song(self, deck, count):
        """A song item in the service whose title fits the deck's name and whose slides have, one by one,
        the same words as the deck's cues. Only then is a song's own slide taken for a cue."""
        cues = [words(text) for text in deck["texts"]]
        if len(cues) != count or not any(cues):
            return None   # without words on the cues there is nothing to prove the deck is the song
        with self.made.news:
            taken = {m["itemId"] for m in self.matches.values()}
            for item in self.made.service["items"]:
                if item["type"] != "song" or item["id"] in taken:
                    continue
                song = self.made.songs.get(item["songId"])
                if song and same_song(song["title"], deck["name"]) and \
                        [words(slide.get("text")) for slide in self.made._slides(item)] == cues:
                    return item["id"], cues
        return None

    def _keep_stills(self, uuid, deck, pictures):
        """Refill the follower's own pictures item for this deck, or put a new one in the service."""
        old = self.matches.get(uuid)
        with self.made.news:
            item = self.made._item(old["itemId"]) if old else None
            if item is not None and item["type"] == "pictures" and item.get("follows") == uuid:
                item["pictures"] = pictures
                item["cues"] = {}   # a cue set on the old deck could land on a different slide of the new one
                if self.made.live["itemId"] == item["id"]:
                    self.made.live.update(slide=None, showing=False)
                self.made._save_service()
                self.made._changed()
                return item["id"]
            items = self.made.service["items"]
            after = item["id"] if item is not None else self.made.live.get("itemId")
            place = next((n + 1 for n, i in enumerate(items) if i["id"] == after), None)
        title = (deck["name"] or "ProPresenter")[:110] + " · stills"
        return self.made.add_item({"type": "pictures", "title": title, "pictures": pictures, "cues": {}, "follows": uuid}, place)

    def _read_deck(self, uuid, count):
        """Read the deck from ProPresenter and match it to an item. The item's id."""
        deck = self.prop.presentation(uuid)
        if count is None:
            count = deck["count"]
        if not 0 < count <= P.SLIDES_MOST:
            raise ValueError(f"the deck has {count} cues")
        old = self.matches.get(uuid)
        song = None if old else self._match_song(deck, count)
        if song:
            self.matches[uuid] = {"itemId": song[0], "count": count, "words": song[1], "checked": self.clock()}
            self._save()
            self.say(f'follow: "{deck["name"]}" is the song in the service ({count} slides, the same words).')
            return song[0]
        self._do(("clear",))   # reading every cue's picture takes a while; nothing stale stays up meanwhile
        pictures = []
        for cue in range(count):
            picture = self.prop.thumbnail(uuid, cue)
            if not picture:
                raise ValueError(f"ProPresenter sent no picture for cue {cue + 1}")
            text = deck["texts"][cue] if cue < len(deck["texts"]) else ""
            label = deck.get("labels", [])[cue] if cue < len(deck.get("labels", [])) else ""
            # The picture already has the cue's words drawn on it; as "text" they would be drawn a second time
            # over it on the audience screen, so they go in the operator's notes.
            pictures.append({"file": self.made.keep_picture(picture), "title": label, "text": "", "notes": text[:5000]})
        item_id = self._keep_stills(uuid, deck, pictures)
        self.matches[uuid] = {"itemId": item_id, "count": count}
        self._save()
        self.say(f'follow: read "{deck["name"]}" again: {count} cues, was {old["count"]}.' if old else f'follow: read "{deck["name"]}": {count} cues.')
        return item_id

    def _fresh_still(self, uuid, item_id, cue):
        """Before a cue of the follower's own stills goes up, ask ProPresenter for that cue's picture again.
        The booth can change a deck without changing its cue count (a new announcement, another
        arrangement); pictures are kept by their content, so a changed picture gets a new name."""
        with self.made.news:
            item = self.made._item(item_id)
            if item is None or item.get("follows") != uuid or not 0 <= cue < len(item["pictures"]):
                return
            had = item["pictures"][cue].get("file")
        picture = self.prop.thumbnail(uuid, cue)
        if not picture:
            raise ValueError(f"ProPresenter sent no picture for cue {cue + 1}")
        name = self.made.keep_picture(picture)
        if name == had:
            return
        with self.made.news:
            item = self.made._item(item_id)
            if item is not None and cue < len(item["pictures"]):
                item["pictures"][cue]["file"] = name
                self.made._save_service()
                self.made._changed()
        self.say(f"follow: cue {cue + 1} of the stills changed in ProPresenter; took its new picture.")

    def _still_same_song(self, uuid, match):
        """A song match holds while the song's slides keep their words and, looked at every RECHECK seconds,
        the deck's cues still have them too (the booth can change arrangement without changing the count)."""
        if self._song_words(match["itemId"]) != match["words"]:
            return False
        if match.get("checked") is not None and self.clock() - match["checked"] < RECHECK:
            return True
        deck = self.prop.presentation(uuid)
        match["checked"] = self.clock()
        return [words(text) for text in deck["texts"]] == match["words"]

    # -- one look --
    def step(self):
        """One look at ProPresenter. Returns what was done, for the tests and the log."""
        try:
            live = self.prop.slide_index()
        except READ_ERRORS as error:
            if self.last != ("offline",):
                self.say(f"follow: ProPresenter did not answer: {error}")
                self._do(("clear",))
                self.last = ("offline",)
            return self.last
        if live is None:
            self._do(("clear",))
            return self.last
        uuid, count, cue = live["uuid"], live["count"], live["index"]
        if count is None:
            self._do(("clear",))   # without the cue count a deck change cannot be seen, so nothing is taken
            return self.last
        match = self.matches.get(uuid)
        have = self._count(match["itemId"]) if match else None
        if match and have is None:
            # The operator removed the item, or a new service came in: match the deck afresh, songs first.
            del self.matches[uuid]
            self._save()
            match = None
        try:
            if match and "words" in match and not self._still_same_song(uuid, match):
                self.say(f'follow: "{live["name"]}" no longer has the song\'s words in the same order; reading it as stills.')
                del self.matches[uuid]
                self._save()
                match, have = None, None
        except READ_ERRORS as error:
            self.say(f'follow: could not check "{live["name"]}": {error}')
            self._do(("clear",))
            return self.last
        item_id = match["itemId"] if match else None
        if have is None or count != match["count"] or have != count:
            when = self.failed.get((uuid, count))
            if when is not None and self.clock() - when < RETRY:
                self._do(("clear",))
                return self.last
            try:
                item_id = self._read_deck(uuid, count)
                self.failed.pop((uuid, count), None)
                # Reading every picture takes a while: take only what ProPresenter shows now.
                now = self.prop.slide_index()
            except READ_ERRORS + (P.PresenterError,) as error:
                self.failed[(uuid, count)] = self.clock()
                self.say(f'follow: could not read "{live["name"]}": {error}')
                self._do(("clear",))
                return self.last
            if now is None or now["uuid"] != uuid or now["count"] != count:
                self._do(("clear",))   # the booth moved on during the read; the next look follows it
                return self.last
            cue = now["index"]
            have = self._count(item_id)
        if have is None or not 0 <= cue < have:
            self._do(("clear",))
            return self.last
        if not self._showing(("take", item_id, cue)):
            try:
                self._fresh_still(uuid, item_id, cue)
            except READ_ERRORS as error:
                self.say(f'follow: could not check cue {cue + 1} of "{live["name"]}": {error}')
                self._do(("clear",))
                return self.last
        self._do(("take", item_id, cue))
        return self.last

    # -- running --
    def start(self):
        self.thread = threading.Thread(target=self._run, name="prop-follow", daemon=True)
        self.thread.start()

    def stop(self):
        self.stopping.set()

    def _run(self):
        while not self.stopping.is_set():
            try:
                done = self.step()
            except Exception as error:   # the follower never stops by itself and never leaves a stale slide up
                self.say(f"follow: {type(error).__name__}: {error}")
                self.last = None
                try:
                    self._do(("clear",))
                except Exception:
                    pass
                done = ("offline",)
            self.stopping.wait(EVERY + (OFFLINE_WAIT if done == ("offline",) else 0))


def address(text):
    """HOST:PORT for --follow-propresenter."""
    host, _, port = (text or "").rpartition(":")
    if not host or not port.isdigit() or not 0 < int(port) < 65536:
        raise ValueError("Give ProPresenter as HOST:PORT, for example ProP-Mac.local:1025.")
    return host, int(port)
