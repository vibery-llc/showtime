#!/usr/bin/env python3
"""Reads, checks and saves the show file: one file on this computer that holds a stream's plan.

Check a file:  python3 tools/show.py            (the kit's own, obs/pages/media/show.json)
               python3 tools/show.py FILE

The show file lives at obs/pages/media/show.json, in the folder Git ignores. Copy
obs/show.example.json there to start one. It holds:

  profile  title, host, handle, look
  timing   startsAt, endsAt
  plan     the parts in order. Each has the rundown fields vibery:SHOWTIME uses (itemId, title,
           kind, durationSeconds) and may add scene, overlays, words and short.
  keys     the streamer's own keys, added after the Stream Deck's on the phone remote and in
           Kit controls. A key is a scene or an overlay, nothing else.
  scenes   the streamer's own scenes and the kit page each shows, for tools/build_obs.py.
  inputs   the names of the OBS audio inputs to give a mute key each, in key order, on the phone
           remote and the Stream Deck's Sound page.

Only schemaVersion and profile are required. A missing file means there is no show yet, and the
kit works as it does without one. A file that is not valid is never read as a show and never overwritten:
the error says which field is wrong, and the file stays as it is until a person mends it.
(tools/remote.py, once running, keeps the last valid show it read while the file is not valid.)
"""
import json
import os
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "obs/pages/media/show.json"
EXAMPLE = ROOT / "obs/show.example.json"
MAX_BYTES = 256 * 1024
LOOKS = ("hope",)
DOES = ("scene", "overlay")  # what a show key may do. Mic and Take are the kit's own keys.
NOT_SCENE_PAGES = ("controls.html", "remote.html", "stage.html")  # the dock, the phone page and the Stage app are not pages a scene shows
# Each of these is held to the whole of a name with fullmatch: with match, $ also lets a name end in a line break.
ITEM_ID = re.compile(r"^[a-zA-Z0-9_-]{1,100}$")
KEY_ID = re.compile(r"^[a-z0-9_-]{1,16}$")  # no colon: the remote's own ids for input keys ("in:0") have one
MAX_INPUTS = 8
WORDS_NAME = re.compile(r"^[a-z0-9-]{1,64}$")
PARAM = re.compile(r"^[a-z_]{1,32}$")
PAGE = re.compile(r"^[a-z0-9-]{1,64}\.html$")
STAMP = re.compile(r"^\d{4}-\d\d-\d\dT")


class ShowError(ValueError):
    """The show is not valid. The message starts with the field that is wrong."""

    on_disk = False  # True when the file already on disk is the one that is not valid


def fail(field, problem):
    raise ShowError(f"{field}: {problem}")


def text(value, field, most, least=1):
    if not isinstance(value, str) or not least <= len(value) <= most:
        fail(field, f"must be text of {least} to {most} characters")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        # JSON can carry half of a character pair (a lone "\\ud800"), which no file can hold.
        fail(field, "holds half of a character pair, which cannot be saved; write the character itself")
    return value


def fields(value, field, known, required=()):
    """value is an object holding only known fields, and every required one."""
    if not isinstance(value, dict):
        fail(field, "must be an object, written in { }")
    for name in value:
        if name not in known:
            fail(f"{field}.{name}" if field != "show" else str(name), "is not a field of the show file")
    for name in required:
        if name not in value:
            fail(f"{field}.{name}" if field != "show" else name, "is missing")
    return value


def items(value, field, most):
    if not isinstance(value, list) or len(value) > most:
        fail(field, f"must be a list of at most {most}, written in [ ]")
    return value


def moment(value, field):
    if not isinstance(value, str) or not STAMP.match(value):
        fail(field, "must be a date and time like 2026-12-06T19:00:00-06:00")
    try:
        return datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError:
        fail(field, "must be a date and time like 2026-12-06T19:00:00-06:00")


def kit_pages():
    """The pages a scene may show: the kit's own, by file name."""
    return sorted(p.name for p in (ROOT / "obs/pages").glob("*.html") if p.name not in NOT_SCENE_PAGES)


def validate(data, deck=()):
    """The show, checked, with its fields in a fixed order. Raises ShowError naming the first wrong field.

    deck is the kit's own keys (remote.load_keys() without a show). A show key may not take the id of one."""
    fields(data, "show", ("schemaVersion", "profile", "timing", "plan", "keys", "scenes", "inputs"), ("schemaVersion", "profile"))
    if data["schemaVersion"] != 1 or isinstance(data["schemaVersion"], bool):
        fail("schemaVersion", "must be 1")
    out = {"schemaVersion": 1}

    profile = fields(data["profile"], "profile", ("title", "host", "handle", "look"), ("title", "host"))
    out["profile"] = {"title": text(profile["title"], "profile.title", 120), "host": text(profile["host"], "profile.host", 120)}
    if "handle" in profile:
        out["profile"]["handle"] = text(profile["handle"], "profile.handle", 64, least=0)
    if "look" in profile:
        if profile["look"] not in LOOKS:
            fail("profile.look", "must be one of " + ", ".join(LOOKS))
        out["profile"]["look"] = profile["look"]

    if "timing" in data:
        timing = fields(data["timing"], "timing", ("startsAt", "endsAt"), ("startsAt", "endsAt"))
        starts, ends = moment(timing["startsAt"], "timing.startsAt"), moment(timing["endsAt"], "timing.endsAt")
        if (starts.tzinfo is None) != (ends.tzinfo is None):
            fail("timing.endsAt", "must give a time zone if timing.startsAt does, and none if it does not")
        if ends <= starts:
            fail("timing.endsAt", "must be later than timing.startsAt")
        out["timing"] = {"startsAt": timing["startsAt"], "endsAt": timing["endsAt"]}

    if "plan" in data:
        out["plan"], seen = [], {}
        for n, part in enumerate(items(data["plan"], "plan", 500)):
            at = f"plan[{n}]"
            fields(part, at, ("itemId", "title", "kind", "durationSeconds", "scene", "overlays", "words", "short"), ("itemId", "title", "kind", "durationSeconds"))
            if not isinstance(part["itemId"], str) or not ITEM_ID.fullmatch(part["itemId"]):
                fail(f"{at}.itemId", "must be 1 to 100 letters, digits, - or _")
            if part["itemId"] in seen:
                fail(f"{at}.itemId", f'"{part["itemId"]}" is already the itemId of plan[{seen[part["itemId"]]}]')
            seen[part["itemId"]] = n
            seconds = part["durationSeconds"]
            if not isinstance(seconds, int) or isinstance(seconds, bool) or not 0 <= seconds <= 86400:
                fail(f"{at}.durationSeconds", "must be a whole number of seconds from 0 to 86400")
            kept = {"itemId": part["itemId"], "title": text(part["title"], f"{at}.title", 240), "kind": text(part["kind"], f"{at}.kind", 64), "durationSeconds": seconds}
            if "scene" in part:
                kept["scene"] = text(part["scene"], f"{at}.scene", 100)
            if "overlays" in part:
                kept["overlays"] = []
                for i, name in enumerate(items(part["overlays"], f"{at}.overlays", 20)):
                    if text(name, f"{at}.overlays[{i}]", 100) in kept["overlays"]:
                        fail(f"{at}.overlays[{i}]", f'"{name}" is listed twice')
                    kept["overlays"].append(name)
            if "words" in part:
                if not isinstance(part["words"], dict):
                    fail(f"{at}.words", "must be an object: a page's name, then its words")
                kept["words"] = {}
                for name, words_for in part["words"].items():
                    if not WORDS_NAME.fullmatch(name):
                        fail(f"{at}.words", f'"{name}" is not a page\'s name; use the page file\'s name without .html, like starting-soon')
                    if not isinstance(words_for, dict):
                        fail(f"{at}.words.{name}", "must be an object: an address option's name, then its text")
                    for param, value in words_for.items():
                        if not PARAM.fullmatch(param):
                            fail(f"{at}.words.{name}", f'"{param}" is not the name of an address option, like title or note')
                        text(value, f"{at}.words.{name}.{param}", 500, least=0)
                    kept["words"][name] = dict(words_for)
            if "short" in part:
                kept["short"] = text(part["short"], f"{at}.short", 40)
            out["plan"].append(kept)

    if "keys" in data:
        out["keys"], seen = [], {}
        taken = {k["key"]: (k.get("target") or k["title"].replace("\n", " ")) for k in deck}
        for n, key in enumerate(items(data["keys"], "keys", 40)):
            at = f"keys[{n}]"
            fields(key, at, ("key", "title", "does", "target"), ("key", "title", "does", "target"))
            if not isinstance(key["key"], str) or not KEY_ID.fullmatch(key["key"]):
                fail(f"{at}.key", "must be 1 to 16 lower-case letters, digits, - or _")
            if key["key"] in seen:
                fail(f"{at}.key", f'"{key["key"]}" is already the key of keys[{seen[key["key"]]}]')
            if key["key"] in taken:
                fail(f"{at}.key", f'"{key["key"]}" is already the Stream Deck\'s key for {taken[key["key"]]}')
            seen[key["key"]] = n
            if key["does"] not in DOES:
                fail(f"{at}.does", "must be scene or overlay")
            out["keys"].append({"key": key["key"], "title": text(key["title"], f"{at}.title", 40), "does": key["does"], "target": text(key["target"], f"{at}.target", 100)})

    if "scenes" in data:
        out["scenes"], seen, pages = [], {}, kit_pages()
        for n, scene in enumerate(items(data["scenes"], "scenes", 100)):
            at = f"scenes[{n}]"
            fields(scene, at, ("name", "page", "feed"), ("name", "page"))
            name = text(scene["name"], f"{at}.name", 100)
            if name in seen:
                fail(f"{at}.name", f'"{name}" is already the name of scenes[{seen[name]}]')
            seen[name] = n
            if not isinstance(scene["page"], str) or not PAGE.fullmatch(scene["page"]) or scene["page"] not in pages:
                fail(f"{at}.page", "must be the file name of a page in obs/pages, like break.html")
            kept = {"name": name, "page": scene["page"]}
            if "feed" in scene:
                if not isinstance(scene["feed"], str) or not WORDS_NAME.fullmatch(scene["feed"]):
                    fail(f"{at}.feed", "must be 1 to 64 lower-case letters, digits or -")
                if scene["page"] == "safe.html":
                    fail(f"{at}.feed", "the Safe Scene page never listens for words, so it takes no feed")
                kept["feed"] = scene["feed"]
            out["scenes"].append(kept)

    if "inputs" in data:
        out["inputs"] = []
        for n, name in enumerate(items(data["inputs"], "inputs", MAX_INPUTS)):
            name = text(name, f"inputs[{n}]", 100)
            if name in out["inputs"]:
                fail(f"inputs[{n}]", f'"{name}" is already inputs[{out["inputs"].index(name)}]')
            out["inputs"].append(name)
    return out


def words(show, current=None):
    """What the pages are sent: {page name: {address option: text}}, from every part of the plan.
    current is the itemId of the part the run is on (tools/rundown.py), or None before a run starts.
    The current part's words win. Among the other parts, where two set the same word on the same
    page, the earlier part's is used."""
    plan = (show or {}).get("plan", [])
    found = {}
    for part in [p for p in plan if p["itemId"] == current] + [p for p in plan if p["itemId"] != current]:
        for name, words_for in part.get("words", {}).items():
            for param, value in words_for.items():
                found.setdefault(name, {}).setdefault(param, value)
    return found


class Follow:
    """Which part of the plan is on air, worked out from the scene OBS has on Program, for the
    Stage look's pages (obs/pages/stage-overlay.html). tools/remote.py uses this until a run has
    started in the Stage app; from then the run says which part is on air (rundown.Run.stage).

    The rule: when the Program scene changes, the part on air becomes the next part after the
    current one that names that scene, or, if no later part does, the first part that names it.
    A scene no part names leaves the part as it is. A part's clock starts when it comes on air."""

    def __init__(self):
        self.scene = None   # the Program scene last seen
        self.since = None   # when it was first seen there, in seconds since 1970
        self.item = None    # the itemId of the part on air
        self.began = None   # when that part came on air

    def see(self, show, scene, now):
        """Take in the Program scene as it is now (None when OBS does not answer) and the time,
        and return what the Stage pages are sent:

          scene     the Program scene, or None when OBS does not answer
          since     when that scene came on Program, in milliseconds since 1970
          name, handle   profile.host and profile.handle, when there is a show
          now, next      the part on air and the one after it: each part's short, or its title
          ends      when the part on air runs out, in milliseconds since 1970, or None
          question  the first question among the part's words, or ""

        now, next, ends and question are sent only when the show has a plan."""
        plan = (show or {}).get("plan", [])
        ids = [part["itemId"] for part in plan]
        index = ids.index(self.item) if self.item in ids else None
        # Parts are matched only to a scene seen on Program: with none seen yet, a part that names no
        # scene would otherwise match None and come on air without anything having been seen.
        known = scene if scene is not None else self.scene
        named = [n for n, part in enumerate(plan) if known is not None and part.get("scene") == known]
        if scene is not None and scene != self.scene:
            self.scene, self.since = scene, now
            found = next((n for n in named if index is None or n > index), named[0] if named else None)
            if found is not None and found != index:
                index, self.began = found, now
        elif index is None and named:   # the plan arrived, or lost the part on air, under the same scene
            index, self.began = named[0], now
        self.item = ids[index] if index is not None else None

        sent = {"scene": scene, "since": int(self.since * 1000) if scene is not None else None}
        if show:
            sent["name"], sent["handle"] = show["profile"]["host"], show["profile"].get("handle", "")
        if show and "plan" in show:
            part = plan[index] if index is not None else None
            after = plan[index + 1] if part and index + 1 < len(plan) else None
            label = lambda p: (p.get("short") or p["title"]) if p else ""
            sent["now"], sent["next"] = label(part), label(after)
            sent["ends"] = int((self.began + part["durationSeconds"]) * 1000) if part else None
            sent["question"] = next((w["question"] for w in (part or {}).get("words", {}).values() if w.get("question")), "")
        return sent


def load(path=PATH, deck=()):
    """The show in this file, checked. None when there is no file. Raises ShowError when it is not valid."""
    path = Path(path)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise ShowError(f"show: the file could not be read ({error.strerror or error})") from None
    if len(raw) > MAX_BYTES:
        raise ShowError(f"show: the file is too large (more than {MAX_BYTES // 1024} KB)")
    try:
        data = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError:
        raise ShowError("show: the file is not UTF-8 text") from None
    except ValueError as error:
        where = f"line {error.lineno}, column {error.colno}" if isinstance(error, json.JSONDecodeError) else "somewhere"
        raise ShowError(f"show: the file is not JSON at {where} ({getattr(error, 'msg', error)})") from None
    except RecursionError:  # lists or objects inside each other, deeper than Python's JSON parser goes
        raise ShowError("show: the file is not JSON a show can hold (it is nested too deeply)") from None
    return validate(data, deck)


def save(path, data, deck=()):
    """Check the show and write it. The whole file goes to a temporary file beside it, which then
    replaces it, so the show file is never half written. A file on disk that is not valid is left
    exactly as it is, and the error says why. A show whose written file would be over MAX_BYTES is
    refused, so save() never writes a file that load() will not read."""
    path = Path(path)
    checked = validate(data, deck)
    try:
        load(path, deck)
    except ShowError as error:
        refusal = ShowError(f"{error}. The show file on disk is not valid, so it was left as it is. Mend it or move it away first.")
        refusal.on_disk = True
        raise refusal from None
    try:
        written = (json.dumps(checked, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    except UnicodeEncodeError:
        raise ShowError("show: it holds half of a character pair, which cannot be saved") from None
    if len(written) > MAX_BYTES:  # load() refuses a file this large, so writing it would leave a show that can be neither read nor replaced
        raise ShowError(f"show: the file is too large (more than {MAX_BYTES // 1024} KB once it is written)")
    write_whole(path, written, ".show-")
    return checked


def write_whole(path, written, prefix):
    """Write these bytes as the file at path, whole or not at all: they go to a temporary file
    beside it (its name starts with prefix), are written through to the disk, and that file then
    replaces the one at path. Raises OSError, with the file at path as it was. The run file
    (tools/rundown.py) is written this way too."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=prefix, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as f:
            f.write(written)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else PATH
    try:
        import remote
        found = load(path, remote.load_keys())
    except ShowError as error:
        print(f"{path} is not a valid show file.\n  {error}")
        return 1
    if found is None:
        print(f"There is no show file at {path}. That means no show yet; the kit works as it does without one.\n"
              f"To start one, copy {EXAMPLE.relative_to(ROOT)} there and edit it.")
        return 0
    print(f"{path} is a valid show file: \"{found['profile']['title']}\", {len(found.get('plan', []))} parts, "
          f"{len(found.get('keys', []))} keys of its own, {len(found.get('scenes', []))} scenes of its own.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
