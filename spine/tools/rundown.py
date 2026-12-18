#!/usr/bin/env python3
"""The Stage app's plan and run: the templates, what viewers see in plain words, the plan's sum
against the end time, and the run (which part is current and when each started and ended).

tools/remote.py serves all of it to obs/pages/stage.html. This file talks to no OBS and no
network. Time is worked out here and nowhere else:

  planned end       the show's timing.endsAt
  projected finish  now, plus what is left of the current part's planned length (zero once it is
                    over), plus the planned lengths of the parts after it. Before the run starts
                    it is the planned start (or now, if that has passed) plus every part's length.
                    Once the run is over it is when the last part ended.
  behind            projected finish minus planned end. Negative means ahead.

Every time comes from one clock, handed to Run, so a test can run a whole show without waiting.

The run is saved to obs/pages/media/run.json, in the folder Git ignores, each time it changes, so
a remote that is restarted resumes the same part. Its position is an object, {"itemId": ...}, and
anything else in it is kept as read: a later part that holds a list (songs, with a next song
inside the part) can add where it is in that list without a new file format.

A run belongs to one show: it holds that show's timing.startsAt. A show saved with another start
has no run, with one exception: a run that has started and is not over is kept when the new start
is on the same calendar day, and when the times are added or taken out (a run started with no
times is kept for the day it began). So moving the start by five minutes in the middle of a show
keeps the part it is on, and the next show, saved from Plan with its own date, opens on "Ready to
start" and is run with Next item, with nothing to clear first. A change to the parts or to the
end time keeps the run. A run that was going on when the show is saved for another day is cleared
then (tools/remote.py). Any other run made for another show stays in the file until the new show's
first command replaces it.

The commands are named as vibery:SHOWTIME names them: rundown.next, rundown.back, rundown.jump.
rundown.reset clears the run. Each carries the itemId the page believes is current, and is refused
(Stale) when that is no longer so, so a double tap or a second phone cannot move the show twice.

A run that is hours old does not go on by itself. old() is the one definition: the current part
has been current for more than its planned length plus OLD_AFTER, the show's end time (when it
has one) is more than OLD_AFTER ago, and nobody has chosen that part since. That is so for a
remote started the next day and for one left running overnight, and not for a remote restarted in
the middle of a show or a part that runs long during it. While the run is old, next, back and
jump are refused. rundown.resume carries the run on from the part it is on, and the run file then
names that part under "carriedOn" so it is not asked about again. Back, or a jump to a part that
goes on from its earlier start, names it there too. rundown.reset starts over.

When the last Next item ends the run, the run file names the part it ended on under "endedWith".
That part's words stay on the pages, and Back after the end returns to it, whatever the clock or
the plan's order did since. A run file without it goes by the part with the latest end.
"""
import json
import math
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path

import show as showfile

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "obs/stage-templates.json"
SAFE_SCENE = "Safe Scene"
BOARD_MOST = 16     # letters in a part's short name, the one the board shows
SHORTEST = 60       # the offer never shortens a part below this many seconds
COMMANDS = ("rundown.next", "rundown.back", "rundown.jump", "rundown.reset", "rundown.resume")
OLD_AFTER = 2 * 3600  # seconds past a part's planned length after which a run still on that part is old (see old())
MARKERS = ("title", "host", "handle")  # {title}, {host} and {handle} in a template's words are filled from the profile
RUN_SHEET = "run-sheet"       # the page of the run sheet overlay
GUEST_OVERLAY = "LT: Guest"   # the guest's name graphic
GUEST_WORDS = "guest"         # the name its page takes its words under: its address has feed=guest (tools/build_collection.py)

# What viewers see, by the kit's own scene and overlay names. A scene or overlay that is not the
# kit's is the streamer's own, and is described without its OBS name.
SCENES = {
    "Starting Soon": "the Starting soon card",
    "Host": "you, full screen",
    "Watch / Discuss": "the clip, you beside it, and the question",
    "Gameplay": "the game, with you in the corner",
    "Screen Share": "your screen, with you in the corner",
    "Break": "the Break card",
    "Closing": "the Closing card",
    SAFE_SCENE: "the holding card",
}
OVERLAYS = {
    "LT: Host": "your name",
    "LT: Guest": "your guest's name",
    "LT: Prompt": "the question",
    "LT: Alert": "an alert",
    "LT: Run sheet": "the run sheet",
}


class Stale(Exception):
    """The page's belief about the current part is no longer true, so the command was not done."""


class Refused(Exception):
    """The command cannot be done as the run is now. The message is for the page."""


# ---- the templates ----
def load_templates(path=TEMPLATES):
    """The kinds of part and the templates, from the tracked file."""
    found = json.loads(Path(path).read_text(encoding="utf-8"))
    for template in found["templates"]:
        for part in template["parts"]:
            if part["kind"] not in found["kinds"]:
                raise ValueError(f'{template["id"]}: "{part["kind"]}" is not a kind of part')
    return found


def seconds_of(kind, part=None):
    return int((part or {}).get("minutes", kind["minutes"]) * 60)


def listing(templates):
    """What the Plan tab lists: the templates and the kinds, by their plain names."""
    return {
        "templates": [{"id": t["id"], "title": t["title"], "about": t["about"], "parts": len(t["parts"]),
                       "seconds": sum(seconds_of(templates["kinds"][p["kind"]], p) for p in t["parts"])} for t in templates["templates"]],
        "kinds": [{"kind": name, "label": kind["label"], "seconds": seconds_of(kind)} for name, kind in templates["kinds"].items()],
        "boardMost": BOARD_MOST,
    }


def filled(text, profile):
    for marker in MARKERS:
        value = profile.get(marker)
        text = text.replace("{" + marker + "}", value if isinstance(value, str) else "")
    return text


def make_part(templates, kind_name, item_id, title, profile, short=None, over=None):
    """One part of the given kind: the app picks its scene and overlays, and fills its words from the profile."""
    kind = templates["kinds"][kind_name]
    over = over or {}
    part = {"itemId": item_id, "title": title, "kind": kind_name, "durationSeconds": seconds_of(kind, over), "scene": kind["scene"]}
    if kind.get("overlays"):
        part["overlays"] = list(kind["overlays"])
    words = {page: dict(options) for page, options in kind.get("words", {}).items()}
    for page, options in over.get("words", {}).items():
        words.setdefault(page, {}).update(options)
    if words:
        part["words"] = {page: {option: filled(text, profile) for option, text in options.items()} for page, options in words.items()}
    part["short"] = (short or title)[:BOARD_MOST]
    return part


def fill(templates, template_id, profile, known=()):
    """The parts of a template, with real words from the answers. Raises Refused for a template that does not exist.

    known is the ids the run holds for this show (Run.known). When it holds any of the template's
    ids, the show is being planned again while a run knows the old parts, so every part gets an
    id of its own (its plain id and a few random letters): a replacement part must not be taken
    for the old part with that id, on air with its clock or already done. With no such run the
    template keeps its plain ids."""
    template = next((t for t in templates["templates"] if t["id"] == template_id), None)
    if template is None:
        raise Refused("There is no such template.")
    known = set(known)
    again = any(p["itemId"] in known for p in template["parts"])

    def item_id(plain):
        found = plain
        while again and (found == plain or found in known):
            found = f"{plain}-{secrets.token_hex(3)}"
        return found

    return [make_part(templates, p["kind"], item_id(p["itemId"]), p["title"], profile, p.get("short"), p) for p in template["parts"]]


def refill(templates, plan, was, now):
    """After the title, the host's name or the handle changes: every word that still reads as its
    kind made it from the earlier answers (was) is made again from the new ones (now). A word a
    person has changed since is left as they wrote it."""
    for part in plan:
        for page, options in templates["kinds"].get(part["kind"], {}).get("words", {}).items():
            held = part.get("words", {}).get(page, {})
            for option, text in options.items():
                if "{" in text and held.get(option) == filled(text, was):
                    held[option] = filled(text, now)
    return plan


def new_part(templates, kind_name, plan, profile, known=()):
    """A part of this kind to add to the plan. Its id is the kind and a few random letters, and is
    never one a part of the plan has nor one in known (the ids the saved show and the run hold).
    A plain id like "play" is never given to a new part: if the Play part was removed and the run
    is still on it, a new part with its id would be taken for the old one, on air with its clock.
    Raises Refused for a kind that does not exist."""
    if kind_name not in templates["kinds"]:
        raise Refused("There is no such kind of part.")
    taken = {p.get("itemId") for p in plan} | set(known)
    item_id = None
    while item_id is None or item_id in taken:
        item_id = f"{kind_name}-{secrets.token_hex(3)}"
    kind = templates["kinds"][kind_name]
    return make_part(templates, kind_name, item_id, kind["label"], profile, kind.get("short"))


# ---- plain words ----
def viewers_see(part):
    """What viewers see during this part, in plain words. Never an OBS scene name."""
    scene = part.get("scene")
    if not scene:
        return "what was already on screen"
    see = SCENES.get(scene, "a scene of your own")
    extra = []
    for overlay in part.get("overlays", []):
        words = OVERLAYS.get(overlay, "a graphic of your own")
        if words not in extra:
            extra.append(words)
    if not extra:
        return see
    return see + ", with " + (" and ".join(extra) if len(extra) < 3 else ", ".join(extra[:-1]) + " and " + extra[-1])


SAME = object()  # words(): the run sheet marks the same part whose words win


def words(show, current=None, marked=SAME):
    """What the kit's OBS pages are sent: the show's words (show.words, where the current part's
    win), and for the run sheet overlay the plan itself: every part by its board name (its title
    when it has none), and the number of the part the run is on, 0 when it is on none. A part
    that sets the run sheet's words itself still wins.

    marked is the itemId of the part the run sheet marks Now, when that is not the part whose
    words win: after the end the last part's words stay (current) and no part is Now (None)."""
    found = showfile.words(show, current)
    if marked is not SAME:
        current = marked
    plan = (show or {}).get("plan", [])
    if plan:
        sheet = found.setdefault(RUN_SHEET, {})
        # The page splits the parts at each |, so a board name may not hold one.
        sheet.setdefault("items", "|".join(board_name(part).replace("|", "/") for part in plan))
        sheet.setdefault("current", str(next((n + 1 for n, part in enumerate(plan) if part["itemId"] == current), 0)))
    return found


def board_name(part):
    """The name the board shows for a part: its short name, or its title when it has none, and
    never more than BOARD_MOST letters of either."""
    return (part.get("short") or part["title"])[:BOARD_MOST].strip()


def guest(show, current=None):
    """The guest's name the guest graphic would show now, or "" when the plan gives none."""
    return showfile.words(show, current).get(GUEST_WORDS, {}).get("name", "").strip()


def stamp(show, name):
    """timing.startsAt or timing.endsAt as seconds since 1970, or None when the show sets no times.
    A time written without a zone is taken in this computer's zone."""
    timing = (show or {}).get("timing")
    return showfile.moment(timing[name], "timing." + name).timestamp() if timing else None


def whole(seconds):
    """Seconds as a whole number where they are one, so the page is sent 300 and not 300.0."""
    return int(seconds) if seconds is not None and float(seconds).is_integer() else seconds


# ---- the plan against the end time ----
def check_plan(show, templates):
    """What the Plan tab shows under the parts. show is a valid show (showfile.validate has passed)."""
    plan = show.get("plan", [])
    total = sum(p["durationSeconds"] for p in plan)
    starts, ends = stamp(show, "startsAt"), stamp(show, "endsAt")
    over = None if ends is None else whole(starts + total - ends)
    offer = None
    if over and over > 0 and plan:
        longest = max(plan, key=lambda p: p["durationSeconds"])  # the first of them, when two are as long
        if longest["durationSeconds"] - over >= SHORTEST:
            offer = {"itemId": longest["itemId"], "title": longest["title"], "fromSeconds": longest["durationSeconds"], "toSeconds": int(longest["durationSeconds"] - over)}
    problems = []
    if not plan:
        problems.append({"itemId": None, "text": "The plan has no parts yet. Choose a template or add a part."})
    parts = []
    for part in plan:
        kind = templates["kinds"].get(part["kind"], {})
        fields = []
        for field in kind.get("fields", []):
            page, option = field["words"][0]
            fields.append({"label": field["label"], "most": field["most"], "optional": bool(field.get("optional")), "words": field["words"],
                           "value": part.get("words", {}).get(page, {}).get(option, "")})
        parts.append({"itemId": part["itemId"], "viewersSee": viewers_see(part), "fields": fields})
        if len(part.get("short", "")) > BOARD_MOST:
            problems.append({"itemId": part["itemId"], "text": f'{part["title"]}: the board name is {len(part["short"])} letters. The most is {BOARD_MOST}.'})
    return {"count": len(plan), "totalSeconds": total, "startsAt": whole(starts), "endsAt": whole(ends),
            "plannedFinish": None if starts is None else whole(starts + total), "overSeconds": over, "offer": offer, "problems": problems, "parts": parts}


# ---- the run ----
def fresh(starts=None):
    """No run yet, for the show that starts at starts (stamp(show, "startsAt"))."""
    return {"version": 1, "startsAt": starts, "started": False, "over": False, "position": None, "times": {}}


def usable(state):
    """True when what a run file held is a run the view can be drawn from. "carriedOn" (the part a
    person chose to go on from) may be left out, as it is in a file written before there was one.
    So may "endedWith", the part that ended the run.
    Every time is a finite number (JSON as Python reads it can hold NaN and Infinity), no part
    ended before it started, and the current part has its times."""
    if not isinstance(state, dict) or state.get("version") != 1 or set(state) - {"carriedOn", "endedWith"} != {"version", "startsAt", "started", "over", "position", "times"}:
        return False
    if any(name in state and not isinstance(state[name], str) for name in ("carriedOn", "endedWith")):
        return False
    if not isinstance(state["started"], bool) or not isinstance(state["over"], bool) or not isinstance(state["times"], dict):
        return False
    position = state["position"]
    if position is not None and not (isinstance(position, dict) and isinstance(position.get("itemId"), str)):
        return False

    def number(value):
        try:
            return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
        except OverflowError:  # a whole number too large to be a time
            return False

    if state["startsAt"] is not None and not number(state["startsAt"]):
        return False
    if not all(isinstance(item, str) and isinstance(times, dict) and set(times) == {"startedAt", "endedAt"} and number(times["startedAt"])
               and (times["endedAt"] is None or (number(times["endedAt"]) and times["endedAt"] >= times["startedAt"])) for item, times in state["times"].items()):
        return False
    return position is None or position["itemId"] in state["times"]


def same_day(show, at):
    """True when the moment at (seconds since 1970) falls on the calendar day written in the show's
    start, read in that start's own time zone (this computer's, when it names none)."""
    starts = showfile.moment(show["timing"]["startsAt"], "timing.startsAt")
    return datetime.fromtimestamp(at, starts.tzinfo).date() == starts.date()


def old(state, plan, now, ends=None):
    """When the current part started, if the run is old, and None if it is not. This is the one
    definition of an old run. All of these hold: it has started, it is not over, it has a current
    part, nobody has chosen that part since it grew old (rundown.resume, or going back to it),
    the part has been current for more than its planned length plus OLD_AFTER, and the show's end
    time, when it has one, is more than OLD_AFTER ago. So a part that runs long during the show
    is not old, and a show with no end time goes by the part alone. state is a run, plan the
    show's parts, now the time from the run's clock and ends the show's end time (stamp(show,
    "endsAt")) or None."""
    position = state["position"]
    if not state["started"] or state["over"] or not position or state.get("carriedOn") == position["itemId"]:
        return None
    part = next((part for part in plan if part["itemId"] == position["itemId"]), None)
    record = state["times"].get(position["itemId"])
    if part is None or record is None:
        return None
    if now - record["startedAt"] <= part["durationSeconds"] + OLD_AFTER or (ends is not None and now <= ends + OLD_AFTER):
        return None
    return record["startedAt"]


def upcoming(state, plan, index):
    """The parts still to come, in the plan's order: those after the current part (index; None for
    no current part, which counts every part) that have not been done. This one list is what Next
    item goes to the first of, what the view names as next, and what the projected finish adds
    up. A part that was done and then moved to after the current one is not in it; a person can
    still go to it by name."""
    done = lambda part: (state["times"].get(part["itemId"]) or {}).get("endedAt") is not None
    return [part for n, part in enumerate(plan) if (index is None or n > index) and not done(part)]


class Run:
    """Where the show is: the current part, and when each part started and ended.

    path is the file the run is saved to (None keeps it in memory only). clock gives the time in
    seconds since 1970; every time this class works out comes from it."""

    def __init__(self, path=None, clock=time.time):
        self.path = Path(path) if path else None
        self.clock = clock
        self.lock = threading.Lock()
        self.state = fresh()
        if self.path:
            try:
                found = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                found = None
            if usable(found):
                self.state = found

    def _held(self, show):
        """A copy of the run when it is this show's, and no run when it was made for another show.
        It is this show's when the show starts when the run's show did. A run that has started and
        is not over is also this show's when the start has moved within the same calendar day, or
        the times were added or taken out; the copy then holds the show's start as it is now."""
        starts = stamp(show, "startsAt")
        with self.lock:
            state = json.loads(json.dumps(self.state))
        if state["startsAt"] == starts:
            return state
        if state["started"] and not state["over"]:
            # A run made with no times set is placed on the day its first part started.
            began = state["startsAt"] if state["startsAt"] is not None else min((t["startedAt"] for t in state["times"].values()), default=None)
            if starts is None or (began is not None and same_day(show, began)):
                state["startsAt"] = starts
                return state
        return fresh(starts)

    def dropped(self, was, show):
        """True when saving show in place of was leaves a run that had started and was not over
        with no show: the new show starts on another day. The Plan tab says so after such a save."""
        going = lambda held: held["started"] and not held["over"]
        return going(self._held(was)) and not going(self._held(show))

    @staticmethod
    def _index(state, plan):
        """The current part's place in the plan, or None when there is no current part or the plan no longer has it."""
        position = state["position"]
        if not position:
            return None
        return next((n for n, part in enumerate(plan) if part["itemId"] == position["itemId"]), None)

    def current(self, show):
        """The current part, or None."""
        plan = (show or {}).get("plan", [])
        index = self._index(self._held(show), plan)
        return None if index is None else plan[index]

    def speaking(self, show):
        """The itemId of the part whose words the pages show: the current part, and once the run
        is over the part that ended last, since its scene is still on air until someone changes
        it. None before a run and after it is cleared."""
        plan = (show or {}).get("plan", [])
        state = self._held(show)
        index = self._index(state, plan)
        if index is not None:
            return plan[index]["itemId"]
        if not state["over"]:
            return None
        last = self._last(state, plan)
        return plan[last]["itemId"] if last is not None else None

    @staticmethod
    def _last(state, plan):
        """The place in the plan of the part that ended the run, or None. The run names it
        ("endedWith") when its last Next item was pressed. For a run saved before it did, or when
        that part has since been taken out of the plan, it is the part with the latest end."""
        named = next((n for n, part in enumerate(plan) if part["itemId"] == state.get("endedWith")), None)
        if named is not None:
            return named
        ended = [(state["times"][part["itemId"]]["endedAt"], n) for n, part in enumerate(plan) if (state["times"].get(part["itemId"]) or {}).get("endedAt") is not None]
        return max(ended)[1] if ended else None

    def stage(self, show):
        """What the Stage look's pages are sent about the part on air, once a run has started:
        {"now", "next", "ends", "question"}, as show.Follow gives them, taken from the run and not
        from the scene on Program. None when no run has started, and the scene decides then.

        now is the current part, and after the end the part that ended last (speaking()), so two
        parts in a row on the same scene are told apart and the last part stays until the run is
        cleared. next is the first part still to come (upcoming()). ends is when the current
        part's planned length runs out, in milliseconds since 1970, and None when no part is
        current. Between parts there is no part on air."""
        plan = (show or {}).get("plan", [])
        state = self._held(show)
        if not state["started"]:
            return None
        index = self._index(state, plan)
        on = self.speaking(show)
        part = next((p for p in plan if p["itemId"] == on), None)
        coming = [] if state["over"] else upcoming(state, plan, index)
        label = lambda p: (p.get("short") or p["title"]) if p else ""
        return {"now": label(part), "next": label(coming[0] if coming else None),
                "ends": int((state["times"][part["itemId"]]["startedAt"] + part["durationSeconds"]) * 1000) if index is not None else None,
                "question": next((w["question"] for w in (part or {}).get("words", {}).values() if w.get("question")), "")}

    def known(self, show=None):
        """Every itemId the run holds: a new part must not take one. With a show, only those it
        holds for that show (none when the run is another show's); with none, whatever show the
        run is for."""
        if show is None:
            with self.lock:
                state = self.state
                return set(state["times"]) | ({state["position"]["itemId"]} if state["position"] else set())
        state = self._held(show)
        return set(state["times"]) | ({state["position"]["itemId"]} if state["position"] else set())

    def step(self, show, command, believed, to=None):
        """What one command would do: (the run after it, the part to put on screen or None).
        Nothing changes until commit() is given that run, so the caller can ask OBS first and keep
        the run where it was if OBS cannot do it. Raises Stale when believed is not the current
        part's itemId (None for no current part), and Refused when the command cannot be done."""
        if command not in COMMANDS:
            raise ValueError(command)
        plan = (show or {}).get("plan", [])
        now = self.clock()
        state = self._held(show)
        index = self._index(state, plan)
        if believed != (None if index is None else plan[index]["itemId"]):
            raise Stale()
        if command == "rundown.reset":  # nothing above reads a time, so a run that cannot be drawn can still be cleared
            return fresh(stamp(show, "startsAt")), None
        aged = old(state, plan, now, stamp(show, "endsAt")) is not None
        if command == "rundown.resume":
            if aged:
                state["carriedOn"] = plan[index]["itemId"]
            return state, None  # what is on screen stays; pressed when the run is not old, it changes nothing
        if aged:
            title = plan[index]["title"]
            raise Refused(f'The run has been on {title} for hours, so that was not done. Press "Carry on from {title}" or "Start over" first.')
        if not plan:
            raise Refused("There is no plan to run yet. Open Plan and save one first.")
        times = state["times"]

        def start(target, keep=False, rewind=False):
            """Make target the current part. keep: a part that was started before goes on from then.
            rewind: a person went back to it (Back, or a jump backwards), so the parts after it are
            to come again and their times are cleared. Going forward keeps them: a part that was
            done and then moved later in the plan stays done."""
            for gone in [item for item in times if not any(part["itemId"] == item for part in plan)]:
                del times[gone]  # a part taken out of the plan; a new part given its id starts with no times
            before = times.get(target["itemId"])
            times[target["itemId"]] = {"startedAt": before["startedAt"] if keep and before else now, "endedAt": None}
            # A part that goes on from an earlier start was chosen by a person just now, so it is not
            # old, however long ago that start was. A part that starts again is judged from its new start.
            if keep and before:
                state["carriedOn"] = target["itemId"]
            elif state.get("carriedOn") == target["itemId"]:
                state.pop("carriedOn", None)
            for later in plan[plan.index(target) + 1:] if rewind else ():
                times.pop(later["itemId"], None)
            state.update(started=True, over=False, position={"itemId": target["itemId"]})
            state.pop("endedWith", None)  # a part is on again, so the run has not ended
            return state, target

        def end(part):
            """Record that this part ended now, and never before it started: if the computer's clock
            was set back past its start, it ended when it started. (A run file with a part that
            ended before it started is not read as a run.)"""
            record = times[part["itemId"]]
            record["endedAt"] = max(now, record["startedAt"])

        if command == "rundown.next":
            if state["over"]:
                raise Refused("The show is over. Start again to run it from the first part.")
            coming = upcoming(state, plan, index)
            if index is None:
                if not coming:
                    raise Refused("Every part has been done. Start again to run the show from the first part.")
                return start(coming[0])
            end(plan[index])
            if not coming:
                # The run ends on this part, and says so: which part ended it is not worked out later
                # from the times or the plan's order, either of which may have changed.
                state.update(over=True, position=None, endedWith=plan[index]["itemId"])
                return state, None
            return start(coming[0])
        if command == "rundown.back":
            if state["over"]:
                # Back to the part that ended the run, wherever it is in the plan now; the last part
                # of the plan when the run does not say or that part is gone. Nothing after it is cleared.
                named = next((part for part in plan if part["itemId"] == state.get("endedWith")), None)
                return start(named or plan[-1], keep=True)
            if not index:
                raise Refused("There is no part before this one.")
            return start(plan[index - 1], keep=True, rewind=True)
        # rundown.jump
        target = next((part for part in plan if part["itemId"] == to), None)
        if target is None:
            raise Refused("That part is not in the plan.")
        place = plan.index(target)
        if index is not None and place == index:
            return state, target  # the current part again: put it back on screen, and leave its clock alone
        if index is not None and place > index:
            end(plan[index])
            return start(target)
        return start(target, keep=True, rewind=index is not None or state["over"])

    def commit(self, state):
        """Save this run, and then make it the run. The file is written whole, as the show file is
        (showfile.write_whole). Raises OSError when it cannot be saved, and the run is then the
        one it was, in the file and here."""
        with self.lock:
            if self.path:
                showfile.write_whole(self.path, json.dumps(state).encode("utf-8"), ".run-")
            self.state = state

    def view(self, show):
        """The run against the plan, with every time the Stage app shows. The page only displays these."""
        plan = (show or {}).get("plan", [])
        now = self.clock()
        state = self._held(show)
        index = self._index(state, plan)
        times = state["times"]
        seconds = lambda value: whole(int(value))
        parts, ended = [], [t["endedAt"] for item, t in times.items() if t["endedAt"] is not None and any(p["itemId"] == item for p in plan)]
        for n, part in enumerate(plan):
            record = times.get(part["itemId"])
            took = None
            if n == index:
                condition = "current"
            elif record and record["endedAt"] is not None:
                condition, took = "done", seconds(record["endedAt"] - record["startedAt"])
            else:
                condition = "skipped" if index is not None and n < index else "waiting"
            parts.append({"itemId": part["itemId"], "title": part["title"], "plannedSeconds": part["durationSeconds"], "tookSeconds": took,
                          "state": condition, "viewersSee": viewers_see(part)})

        brief = lambda part: {"itemId": part["itemId"], "title": part["title"], "plannedSeconds": part["durationSeconds"], "viewersSee": viewers_see(part)}
        current = following = None
        starts, ends = stamp(show, "startsAt"), stamp(show, "endsAt")
        if index is not None:
            part = plan[index]
            spent = max(0, now - times[part["itemId"]]["startedAt"])  # never less than none, if the clock was set back
            used = seconds(spent)
            current = dict(brief(part), number=index + 1, usedSeconds=used, leftSeconds=part["durationSeconds"] - used)
            coming = upcoming(state, plan, index)  # the same parts Next item goes through
            following = brief(coming[0]) if coming else None
            finish = now + max(0, part["durationSeconds"] - spent) + sum(p["durationSeconds"] for p in coming)
        elif state["over"]:
            finish = max(ended) if ended else now
        else:
            waiting = upcoming(state, plan, None)
            following = brief(waiting[0]) if waiting else None
            begin = now if state["started"] or starts is None else max(now, starts)
            finish = begin + sum(p["durationSeconds"] for p in waiting)
        began = min((t["startedAt"] for item, t in times.items() if any(p["itemId"] == item for p in plan)), default=None)
        aged = old(state, plan, now, ends)
        return {
            "run": {"started": state["started"], "over": state["over"], "position": state["position"] if index is not None else None, "index": index, "count": len(plan),
                    "old": None if aged is None else {"startedAt": whole(aged)}},
            "current": current,
            "next": following,
            "parts": parts,
            "time": {
                "now": whole(now), "startsAt": whole(starts), "startedAt": whole(began),
                "elapsedSeconds": None if began is None else seconds(max(0, (max(ended) if state["over"] and ended else now) - began)),
                "plannedSeconds": sum(p["durationSeconds"] for p in plan),
                "plannedEnd": whole(ends),
                "projectedFinish": whole(finish) if plan else None,
                "behindSeconds": None if ends is None or not plan else whole(round(finish - ends)),
            },
        }
