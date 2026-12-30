"""What every SHOWTIME station shares: Practice or OBS control, the service order's now and next, the
before-going-live list, and the Status station's two lists (what needs a person, and everything else).

SHOWTIME is one app with five stations (Cameras, Presenter, Tracks, Levels, Status) under one top
bar (obs/pages/topbar.js). This file keeps the little each station must agree on, and works out the
Status station's view from what the spine already knows: the health look, the run of the service
(tools/rundown.py) and the presenter. It talks to no OBS and no network.

  mode       "rehearsal" or "live". Cameras follows it: in Practice a camera or scene take is only
             written down. Presenter screens and light cues work in both, so a rehearsal can use them.
             It is kept in memory only, so a restart always comes back in Practice.
  checked    the before-going-live list, ticked by hand. It belongs to one calendar day; the next
             day starts with nothing ticked.
  watched    when a person last said they watched the stream from outside the building's network.
             It counts for the stream that was running then; a stream started after it needs a
             new look.

Status speaks only when someone has to act. needs() is that list: each health problem, a stream
nobody has watched yet, a light cue that could not be sent, a run of the service left over from
another day. Everything that is fine goes in rows(), one line each, and asks nothing of anyone.

The commands, POST /api/station:
  {"command": "mode", "mode": "live" | "rehearsal"}
  {"command": "check", "id": "<check id>", "done": true | false}
  {"command": "watched"}
"""
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path

MODES = ("rehearsal", "live")
CHECKS = [
    ("picture-sound", "Program has picture and sound"),
    ("recording", "Recording is on"),
    ("stream-key", "The stream goes to this service's event"),
    ("words-plan", "Presenter's service matches the service order"),
    ("light-cue", "A test light cue was seen on stage"),
    ("click", "Click and guide are in the music director's ears"),
    ("backup", "The backup path is ready"),
]
CHECK_IDS = {check_id for check_id, _ in CHECKS}


class StationError(ValueError):
    pass


def day_of(at):
    return time.strftime("%Y-%m-%d", time.localtime(at))


def plain(title):
    """A title as words only, for matching a service item to a presenter item: 'Amazing Grace
    (My Chains Are Gone)' and 'amazing grace' are the same song."""
    words = re.sub(r"\([^)]*\)", " ", (title or "").lower())
    return " ".join(re.findall(r"[a-z0-9]+", words))


def matching_item(items, title):
    """The id of the presenter item that is this service item, or None. Same words first; then one
    title holding the other, for "Song: Amazing Grace" against "Amazing Grace"."""
    want = plain(title)
    if not want:
        return None
    named = [(item["id"], plain(item.get("title"))) for item in items if isinstance(item, dict) and item.get("id")]
    for item_id, words in named:
        if words == want:
            return item_id
    for item_id, words in named:
        if len(words) >= 4 and len(want) >= 4 and (f" {words} " in f" {want} " or f" {want} " in f" {words} "):
            return item_id
    return None


def minutes(seconds):
    seconds = int(seconds or 0)
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}" if seconds >= 3600 else f"{seconds // 60} min"


class Station:
    def __init__(self, path=None, clock=time.time):
        self.path = Path(path) if path else None
        self.clock = clock
        self.lock = threading.Lock()
        # "live" is the existing wire value for routing takes to OBS. It never starts a stream.
        self.mode = "live"
        self.mode_at = None
        saved = {}
        if self.path and self.path.exists():
            try:
                saved = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                saved = {}
        checked = saved.get("checked") if isinstance(saved.get("checked"), dict) else {}
        self.day = saved.get("day") if isinstance(saved.get("day"), str) else None
        self.checked = {k: v for k, v in checked.items() if k in CHECK_IDS and isinstance(v, (int, float))}
        self.watched = saved.get("watched") if isinstance(saved.get("watched"), (int, float)) else None

    # -- saving --
    def _save(self):
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(dir=self.path.parent, prefix="." + self.path.name, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                json.dump({"day": self.day, "checked": self.checked, "watched": self.watched}, out)
            os.replace(name, self.path)
        except BaseException:
            try:
                os.unlink(name)
            except OSError:
                pass
            raise

    def _today(self):
        """The list belongs to one day. A new day clears what was ticked."""
        today = day_of(self.clock())
        if self.day != today:
            self.day, self.checked = today, {}

    # -- changing --
    def change(self, asked):
        if not isinstance(asked, dict) or not isinstance(asked.get("command"), str):
            raise StationError("Choose a station action.")
        command, now = asked["command"], self.clock()
        with self.lock:
            if command == "mode":
                if asked.get("mode") not in MODES:
                    raise StationError("Choose Practice or OBS control.")
                if asked["mode"] != self.mode:
                    self.mode, self.mode_at = asked["mode"], now
                return self.brief()
            if command == "check":
                if asked.get("id") not in CHECK_IDS or not isinstance(asked.get("done"), bool):
                    raise StationError("That is not on the list.")
                self._today()
                if asked["done"]:
                    self.checked[asked["id"]] = now
                else:
                    self.checked.pop(asked["id"], None)
                self._save()
                return self.brief()
            if command == "watched":
                self.watched = now
                self._save()
                return self.brief()
        raise StationError("There is no such station action.")

    # -- reading --
    def brief(self):
        """What the top bar needs: the mode, and since when."""
        return {"mode": self.mode, "modeAt": self.mode_at}

    def checklist(self):
        with self.lock:
            self._today()
            return [{"id": check_id, "text": text, "done": check_id in self.checked, "at": self.checked.get(check_id)}
                    for check_id, text in CHECKS]

    def stream_watched(self, output):
        """Whether a person has watched the stream that is running now."""
        if not output or not output.get("streaming"):
            return False
        started = self.clock() - (output.get("streamSeconds") or 0)
        return self.watched is not None and self.watched >= started - 1

    def needs(self, health, run, presenter_state, presenter_error=None):
        """What a person has to do something about, most urgent first. Each says what is wrong and
        what to do, in plain words. Nothing that is fine goes here."""
        found = []
        health = health or {}
        for problem in health.get("problems") or []:
            found.append({"id": "health", "level": "fault" if not (health.get("obs") or {}).get("connected", True) else "warn",
                          "title": problem, "detail": ""})
        output = health.get("output") or {}
        if output.get("streaming") and not self.stream_watched(output):
            found.append({"id": "stream-unconfirmed", "level": "warn", "title": "Stream out: not confirmed",
                          "detail": "OBS says it is streaming. Nobody has watched it from outside this building's network yet. "
                                    "Watch it on a phone on cellular, then press I watched it.", "action": "watched"})
        if presenter_error:
            found.append({"id": "presenter", "level": "fault", "title": "Presenter is not running", "detail": presenter_error})
        sent = ((presenter_state or {}).get("midi") or {}).get("sent") or []
        if sent and sent[-1].get("error"):
            last = sent[-1]
            found.append({"id": "light-cue", "level": "warn", "title": "Lights: the last cue did not go out",
                          "detail": f"The cue at {last.get('at', '')} failed: {last['error']} Run it by hand in the lighting app."})
        old = ((run or {}).get("run") or {}).get("old")
        if old:
            found.append({"id": "run-old", "level": "warn", "title": "The service order is still on an earlier service",
                          "detail": "Carry it on or start over from the Cameras station before pressing Next."})
        return found

    def rows(self, health, run, presenter_state):
        """One line for each thing that is being watched, with how it is now."""
        health = health or {}
        obs = health.get("obs") or {}
        output = health.get("output")
        follow = health.get("follow")
        made = [("OBS", "Connected" if obs.get("connected") else "Not answering")]
        if obs.get("connected"):
            made.append(("On Program", obs.get("live") or "Nothing"))
        if output is not None:
            made.append(("Streaming", ("On air · " + minutes(output.get("streamSeconds"))) if output.get("streaming") else "Off"))
            made.append(("Recording", ("On · " + minutes(output.get("recordSeconds"))) if output.get("recording") else "Off"))
        if follow:
            cams = follow.get("cameras") or []
            seen = sum(1 for c in cams if c.get("picture") == "picture")
            made.append(("Cameras", f"{seen} of {len(cams)} with a picture" if cams else "None in the camera scene"))
            made.append(("Mixer", "Heard" if (follow.get("mixer") or {}).get("state") == "listening" else "Not heard"))
            made.append(("Following", "On" if follow.get("on") else "Off"))
        if presenter_state:
            live = presenter_state.get("live") or {}
            midi = presenter_state.get("midi") or {}
            made.append(("Presenter screens", "Showing words" if live.get("showing") and not live.get("black") else "Clear"))
            made.append(("Light cues (MIDI)", (presenter_state.get("settings") or {}).get("midi", {}).get("output") or ("No output chosen" if midi.get("available") else "MIDI not available")))
            made.append(("Planning Center", "Connected" if presenter_state.get("planningCenter") else "Not connected"))
        if run:
            info = run.get("run") or {}
            current = run.get("current")
            made.append(("Service order", f"{current['number']} of {info.get('count')}" if current else ("Over" if info.get("over") else "Not started")))
        show = health.get("show") or {}
        if show.get("title"):
            made.append(("Show file", show["title"]))
        return [{"name": name, "state": state} for name, state in made]

    def service(self, run, presenter_state):
        """The service order's now and next, and the presenter item that goes with now."""
        run = run or {}
        info, current, following = run.get("run") or {}, run.get("current"), run.get("next")
        items = ((presenter_state or {}).get("service") or {}).get("items") or []
        return {
            "now": {"itemId": current["itemId"], "title": current["title"], "number": current.get("number"),
                    "presenterItem": matching_item(items, current["title"])} if current else None,
            "next": {"itemId": following["itemId"], "title": following["title"],
                     "presenterItem": matching_item(items, following["title"])} if following else None,
            "count": info.get("count", 0), "started": bool(info.get("started")), "over": bool(info.get("over")),
            "old": bool(info.get("old")),
        }

    def view(self, health, run, presenter_state, presenter_error=None):
        output = (health or {}).get("output")
        return dict(self.brief(),
                    service=self.service(run, presenter_state),
                    needs=self.needs(health, run, presenter_state, presenter_error),
                    rows=self.rows(health, run, presenter_state),
                    checklist=self.checklist(),
                    stream={"streaming": bool(output and output.get("streaming")), "known": output is not None,
                            "watched": self.stream_watched(output), "watchedAt": self.watched},
                    checkedAt=(health or {}).get("checkedAt"))
