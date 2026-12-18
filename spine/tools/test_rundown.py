#!/usr/bin/env python3
"""Checks tools/rundown.py: the templates, what viewers see in plain words, the plan's sum against
the end time, and a run stepped through with a clock the test sets, so a whole show and an
over-time show run without waiting. It touches no OBS and writes only in a temporary folder.
Exits 1 on any failure.

Run: python3 tools/test_rundown.py
"""
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import remote as kit_remote
import rundown
import show as showfile

ROOT = Path(__file__).resolve().parents[1]
failures = []


def check(ok, message):
    print(("ok    " if ok else "FAIL  ") + message)
    if not ok:
        failures.append(message)


class Clock:
    """The time, as the test sets it."""

    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


STARTS, ENDS = "2026-12-06T19:00:00-06:00", "2026-12-06T20:00:00-06:00"
T0 = datetime.fromisoformat(STARTS).timestamp()
END = datetime.fromisoformat(ENDS).timestamp()
PROFILE = {"title": "chat with sparklehat", "host": "Charlie", "handle": "@sparklehat"}
DECK = kit_remote.load_keys()

# ---- the template ----
templates = rundown.load_templates()
listed = rundown.listing(templates)
check([t["id"] for t in listed["templates"]] == ["ministry-stream"] and listed["templates"][0]["title"] == "Ministry stream"
      and listed["templates"][0]["parts"] == 7 and listed["templates"][0]["seconds"] == 62 * 60,
      "the tracked file holds one template, Ministry stream: 7 parts, 62 minutes")
plan = rundown.fill(templates, "ministry-stream", PROFILE)
show = {"schemaVersion": 1, "profile": dict(PROFILE), "timing": {"startsAt": STARTS, "endsAt": ENDS}, "plan": plan}
check([p["title"] for p in plan] == ["Starting soon", "Welcome", "Scripture and clip", "Discuss with chat", "Play", "Prayer", "Closing"]
      and [p["durationSeconds"] for p in plan] == [300, 300, 600, 900, 1200, 300, 120], "its parts are the seven of the plan, with their lengths")
try:
    valid = showfile.validate(show, DECK) == show
except showfile.ShowError as error:
    valid = str(error)
check(valid is True, f"a show made from the template is a valid show file ({valid})")
text = json.dumps(plan)
check("chat with sparklehat" in text and "Charlie will be with you" in text and "@sparklehat" in text, "the template's words are filled from the answers: the show's title, the host's name and handle")
check("{" not in "".join(v for p in plan for w in p["words"].values() for v in w.values()) and not any(bad in text for bad in ("Your show", "Your name", "Host name", "Your clip", "yourchannel")),
      "no word is left as a placeholder")
scenes = {p["itemId"]: (p.get("scene"), p.get("overlays", [])) for p in plan}
check(scenes == {"starting-soon": ("Starting Soon", []), "welcome": ("Host", ["LT: Host"]), "scripture-clip": ("Watch / Discuss", []),
                 "discuss": ("Host", ["LT: Prompt"]), "play": ("Gameplay", []), "prayer": ("Host", ["LT: Prompt"]), "closing": ("Closing", [])},
      "the app picks the OBS scene and overlays for each kind of part")
check(all(len(p["short"]) <= rundown.BOARD_MOST for p in plan) and rundown.BOARD_MOST == 16, "every board name is 16 letters or fewer")
bare = rundown.fill(templates, "ministry-stream", {"title": "Sunday", "host": "Ana"})
check(bare[1]["words"]["lower-third"] == {"name": "Ana", "title": ""} and "{" not in "".join(v for p in bare for w in p["words"].values() for v in w.values()), "with no handle given, the handle's places are empty and no marker is left")
try:
    rundown.fill(templates, "no-such", PROFILE)
    refused = False
except rundown.Refused:
    refused = True
check(refused, "a template that does not exist is refused")
added = rundown.new_part(templates, "break", plan, PROFILE)
check(added["scene"] == "Break" and added["durationSeconds"] == 300 and added["itemId"] not in {p["itemId"] for p in plan} and showfile.ITEM_ID.fullmatch(added["itemId"])
      and added["title"] == "Take a break", "a part added by its kind gets that kind's scene, length and words, and an id no other part has")
again = rundown.new_part(templates, "break", plan + [added], PROFILE)
check(again["itemId"] != added["itemId"], "and a second one of the same kind gets another id")
# A new part never takes an id that a part has had: the run may still hold that part's place and times.
fresh_ids = [rundown.new_part(templates, "play", [p for p in plan if p["itemId"] != "play"], PROFILE)["itemId"] for _ in range(50)]
check(all(item != "play" and item.startswith("play-") and showfile.ITEM_ID.fullmatch(item) for item in fresh_ids) and len(set(fresh_ids)) > 40,
      f"a part added after the Play part was removed does not get the id play back: its id is the kind and a few random letters ({fresh_ids[0]})")
import random
real_token = rundown.secrets.token_hex
rundown.secrets.token_hex = lambda n: random.choice(["aaaaaa", "bbbbbb", "cccccc"])
crowded = rundown.new_part(templates, "play", plan, PROFILE, known={"play-aaaaaa", "play-bbbbbb"})["itemId"]
rundown.secrets.token_hex = real_token
check(crowded == "play-cccccc", "and never one the caller says is known already, to the saved show or to the run")
check([p["itemId"] for p in plan] == ["starting-soon", "welcome", "scripture-clip", "discuss", "play", "prayer", "closing"], "a plan filled from a template keeps its plain ids")

renamed = dict(PROFILE, host="Tomi", handle="")
edited = json.loads(json.dumps(plan))
edited[3]["words"]["host"]["title"] = "Question time"
rundown.refill(templates, edited, PROFILE, renamed)
check(edited[0]["words"]["starting-soon"]["note"] == "Tomi will be with you in a few minutes." and edited[1]["words"]["lower-third"] == {"name": "Tomi", "title": ""}
      and edited[3]["words"]["host"]["title"] == "Question time" and edited[1]["words"]["host"]["title"] == "chat with sparklehat",
      "when an answer changes, the words made from the old answer take the new one, and a word a person changed is left alone")

# ---- what viewers see, in plain words ----
see = [rundown.viewers_see(p) for p in plan]
check(see == ["the Starting soon card", "you, full screen, with your name", "the clip, you beside it, and the question", "you, full screen, with the question",
              "the game, with you in the corner", "you, full screen, with the question", "the Closing card"], f"each part says what viewers see in plain words ({see})")
names = ["Starting Soon", "Watch / Discuss", "Gameplay", "LT:", "Host"]
check(not any(name in line for line in see for name in names), "and never an OBS scene name")
check(rundown.viewers_see({"scene": "Prayer Wall", "overlays": ["LT: Verse"]}) == "a scene of your own, with a graphic of your own"
      and rundown.viewers_see({}) == "what was already on screen", "a personal scene or a part with no scene is described without its OBS name")

# ---- the plan against the end time ----
found = rundown.check_plan(show, templates)
check(found["count"] == 7 and found["totalSeconds"] == 3720 and found["startsAt"] == T0 and found["endsAt"] == END and found["plannedFinish"] == T0 + 3720 and found["overSeconds"] == 120,
      "62 minutes of parts against a one hour show is 2 minutes over")
check(found["offer"] == {"itemId": "play", "title": "Play", "fromSeconds": 1200, "toSeconds": 1080}, f"and the offer is to shorten the longest part by the difference ({found['offer']})")
shorter = json.loads(json.dumps(show))
next(p for p in shorter["plan"] if p["itemId"] == found["offer"]["itemId"])["durationSeconds"] = found["offer"]["toSeconds"]
fits = rundown.check_plan(shorter, templates)
check(fits["overSeconds"] == 0 and fits["offer"] is None and fits["problems"] == [], "taking the offer makes the parts end exactly at the end time, with nothing left to offer")
tiny = dict(show, timing={"startsAt": STARTS, "endsAt": "2026-12-06T19:30:00-06:00"})
check(rundown.check_plan(tiny, templates)["overSeconds"] == 1920 and rundown.check_plan(tiny, templates)["offer"] is None,
      "when no one part is long enough to take the whole difference, there is no offer")
untimed = {k: v for k, v in show.items() if k != "timing"}
check(rundown.check_plan(untimed, templates)["overSeconds"] is None and rundown.check_plan(untimed, templates)["totalSeconds"] == 3720, "with no times set, the parts are summed and nothing is said to be over")
long_name = json.loads(json.dumps(show))
long_name["plan"][2]["short"] = "Scripture and clip"
problems = rundown.check_plan(long_name, templates)["problems"]
check(len(problems) == 1 and problems[0]["itemId"] == "scripture-clip" and "16" in problems[0]["text"], "a board name over 16 letters is listed as a problem")
check(rundown.check_plan(dict(show, plan=[]), templates)["problems"][0]["itemId"] is None, "a plan with no parts is listed as a problem")
part_found = found["parts"][2]
check(part_found["itemId"] == "scripture-clip" and part_found["viewersSee"] == see[2] and [f["label"] for f in part_found["fields"]] == ["Clip title", "Where the clip is from", "Question"]
      and part_found["fields"][2]["value"] == "What stood out to you?", "the check gives each part's plain words and the words a person may change")

# ---- a whole show, with Next item only ----
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "run.json"
    clock = Clock(T0 - 600)
    run = rundown.Run(path, clock)

    def move(command, believed, to=None):
        state, part = run.step(show, command, believed, to)
        run.commit(state)
        return part

    view = run.view(show)
    check(view["run"] == {"started": False, "over": False, "position": None, "index": None, "count": 7, "old": None} and view["current"] is None and view["next"]["itemId"] == "starting-soon",
          "before the first press nothing is current and the next part is the first")
    check(view["time"]["plannedEnd"] == END and view["time"]["projectedFinish"] == T0 + 3720 and view["time"]["behindSeconds"] == 120,
          "before the start, the projected finish is the planned start plus every part's length: the same 2 minutes the plan check gave")
    check(all(p["state"] == "waiting" and p["tookSeconds"] is None for p in view["parts"]) and [p["plannedSeconds"] for p in view["parts"]] == [300, 300, 600, 900, 1200, 300, 120],
          "every part is waiting, with its planned length")
    check(not path.exists(), "reading the run writes no file")

    clock.now = T0
    part = move("rundown.next", None)
    view = run.view(show)
    check(part["itemId"] == "starting-soon" and view["run"]["started"] and view["run"]["position"] == {"itemId": "starting-soon"} and view["current"]["number"] == 1,
          "the first Next item starts the run on the first part")
    check(json.loads(path.read_text(encoding="utf-8"))["position"] == {"itemId": "starting-soon"}, "and the run is saved to its file")
    clock.now = T0 + 252
    view = run.view(show)
    check((view["current"]["usedSeconds"], view["current"]["leftSeconds"], view["current"]["plannedSeconds"]) == (252, 48, 300), "four minutes twelve in, the part has used 4:12 of 5:00 and has 0:48 left")
    check(view["time"]["projectedFinish"] == T0 + 3720 and view["time"]["behindSeconds"] == 120 and view["time"]["elapsedSeconds"] == 252,
          "a part inside its planned length does not move the projected finish")

    # A stale belief: the page thinks another part is current.
    for believed in (None, "welcome", "no-such-part"):
        try:
            run.step(show, "rundown.next", believed)
            stale = False
        except rundown.Stale:
            stale = True
        check(stale, f"a command that believes the current part is {believed!r} is refused")
    check(run.view(show)["run"]["position"] == {"itemId": "starting-soon"}, "and the run has not moved")

    # Over a part's planned length.
    clock.now = T0 + 302
    part = move("rundown.next", "starting-soon")
    clock.now = T0 + 302 + 386
    view = run.view(show)
    check(part["itemId"] == "welcome" and view["parts"][0]["state"] == "done" and view["parts"][0]["tookSeconds"] == 302 and view["parts"][1]["state"] == "current",
          "Next item ends the part, keeps how long it took, and makes the next part current")
    check((view["current"]["usedSeconds"], view["current"]["leftSeconds"]) == (386, -86), "a part past its planned length has a negative time left")
    remaining = 600 + 900 + 1200 + 300 + 120
    check(view["time"]["projectedFinish"] == clock.now + remaining and view["time"]["behindSeconds"] == clock.now + remaining - END == 208,
          "behind is now plus the planned lengths of the parts still to come, counting zero for a current part that is already over, minus the end time")
    check(view["next"]["itemId"] == "scripture-clip" and view["next"]["plannedSeconds"] == 600, "the next part is named with its planned length")

    # A second Run on the same file, as after the remote restarts.
    resumed = rundown.Run(path, clock)
    check(resumed.view(show) == view, "a run read again from its file is on the same part with the same times")

    # Back, and Next again.
    clock.now += 10
    part = move("rundown.back", "welcome")
    view = run.view(show)
    check(part["itemId"] == "starting-soon" and view["run"]["position"] == {"itemId": "starting-soon"} and view["parts"][1]["state"] == "waiting"
          and view["current"]["usedSeconds"] == 302 + 386 + 10, "Back returns to the part before, whose clock goes on from when it first started")
    try:
        run.step(show, "rundown.back", "starting-soon")
        refused = False
    except rundown.Refused:
        refused = True
    check(refused, "Back on the first part is refused")
    part = move("rundown.next", "starting-soon")
    check(part["itemId"] == "welcome" and run.view(show)["current"]["usedSeconds"] == 0, "Next item after a Back starts the next part's clock again")

    # Jump: forward over a part, to the part that is current, and back.
    clock.now += 60
    part = move("rundown.jump", "welcome", "discuss")
    view = run.view(show)
    check(part["itemId"] == "discuss" and [p["state"] for p in view["parts"]] == ["done", "done", "skipped", "current", "waiting", "waiting", "waiting"]
          and view["parts"][1]["tookSeconds"] == 60, "a jump forward ends the current part and marks the part passed over as skipped")
    check(view["time"]["projectedFinish"] == clock.now + 900 + 1200 + 300 + 120, "a skipped part is not counted in the projected finish")
    clock.now += 30
    part = move("rundown.jump", "discuss", "discuss")
    check(part["itemId"] == "discuss" and run.view(show)["current"]["usedSeconds"] == 30, "a jump to the current part gives that part to put on screen again and does not restart its clock")
    part = move("rundown.jump", "discuss", "welcome")
    view = run.view(show)
    check(part["itemId"] == "welcome" and [p["state"] for p in view["parts"]] == ["done", "current", "waiting", "waiting", "waiting", "waiting", "waiting"]
          and view["current"]["usedSeconds"] == 90, "a jump back makes the earlier part current again and clears the parts after it")
    for bad in ("no-such-part", None):
        try:
            run.step(show, "rundown.jump", "welcome", bad)
            refused = False
        except rundown.Refused:
            refused = True
        check(refused, f"a jump to {bad!r} is refused")

    # To the end, with Next item only.
    order = [p["itemId"] for p in plan]
    for item in order[1:]:
        clock.now += 100
        move("rundown.next", item)
    view = run.view(show)
    finished = clock.now
    check(view["run"] == {"started": True, "over": True, "position": None, "index": None, "count": 7, "old": None} and view["current"] is None and view["next"] is None
          and view["parts"][-1]["state"] == "done" and view["parts"][-1]["tookSeconds"] == 100, "Next item on the last part ends the run")
    clock.now += 500
    view = run.view(show)
    check(view["time"]["projectedFinish"] == finished and view["time"]["behindSeconds"] == finished - END, "once the run is over, the finish is when it ended and no longer moves")
    try:
        run.step(show, "rundown.next", None)
        refused = False
    except rundown.Refused:
        refused = True
    check(refused, "Next item after the end is refused")
    try:
        run.step(show, "rundown.next", "closing")
        stale = False
    except rundown.Stale:
        stale = True
    check(stale, "and a second tap that still believes the last part is current is refused as stale, so a double tap ends the show once")
    # The last scene is still on air after the end, so the last part's words stay with it.
    check(run.current(show) is None and run.speaking(show) == "closing" and rundown.words(show, run.speaking(show)) == rundown.words(show, "closing") != rundown.words(show),
          "after the end no part is current, and the words stay the last part's until the run is cleared")
    ended = rundown.words(show, run.speaking(show), marked=None)
    check(ended["run-sheet"]["current"] == "0" and {page: held for page, held in ended.items() if page != "run-sheet"} == {page: held for page, held in rundown.words(show, "closing").items() if page != "run-sheet"}
          and rundown.words(show, "closing")["run-sheet"]["current"] == "7" and rundown.words(show, "closing", marked="prayer")["run-sheet"]["current"] == "6",
          "the run sheet can be told to mark no part Now while the last part's words stay")
    check(run.stage(show) == {"now": "Closing", "next": "", "ends": None, "question": ""}, "for the Stage look, the last part stays after the end with no clock and nothing next")
    part = move("rundown.back", None)
    check(part["itemId"] == "closing" and run.view(show)["run"]["over"] is False and run.view(show)["current"]["usedSeconds"] == 600, "Back after the end returns to the last part")
    check(run.speaking(show) == "closing", "while a part is current, the words are that part's")

    # Starting again.
    move("rundown.reset", "closing")
    view = run.view(show)
    check(view["run"]["started"] is False and all(p["state"] == "waiting" for p in view["parts"]), "starting again clears the run")
    check(run.speaking(show) is None and rundown.Run(None, clock).speaking(show) is None, "and before a run no part's words win")
    check(run.stage(show) is None and rundown.Run(None, clock).stage(show) is None, "and the Stage look is given no part by a run that has not started")

    # ---- an over-time show, start to finish ----
    clock.now = T0 + 300   # five minutes late
    believed = None
    for item in order:
        move("rundown.next", believed)
        believed = item
        clock.now += next(p["durationSeconds"] for p in plan if p["itemId"] == item) + 30   # every part runs 30 seconds long
    clock.now -= 120 + 30
    view = run.view(show)
    check(view["current"]["itemId"] == "closing" and view["time"]["projectedFinish"] == clock.now + 120 and view["time"]["behindSeconds"] == 300 + 6 * 30 + 120,
          "a show that started five minutes late and ran 30 seconds long on six parts is 10 minutes behind on its last part")
    check(view["time"]["plannedEnd"] == END and found["endsAt"] == END, "the plan check and the run give the same planned end")

    # ---- the plan changes while the run is on ----
    move("rundown.reset", "closing")
    clock.now = T0
    move("rundown.next", None)
    clock.now += 300
    move("rundown.next", "starting-soon")
    edited = dict(show, plan=[p for p in plan if p["itemId"] != "welcome"])
    view = run.view(edited)
    check(view["run"]["position"] is None and view["current"] is None and view["next"]["itemId"] == "scripture-clip" and view["parts"][0]["state"] == "done",
          "when the current part is taken out of the plan, nothing is current and the next part is the first one not yet done")
    state, part = run.step(edited, "rundown.next", None)
    check(part["itemId"] == "scripture-clip", "and Next item goes there, not back to the first part")
    check(run.view(None)["parts"] == [] and run.view(None)["run"]["count"] == 0 and run.view(None)["time"]["plannedEnd"] is None, "with no show there are no parts and no times")
    try:
        run.step(None, "rundown.next", None)
        refused = False
    except rundown.Refused:
        refused = True
    check(refused, "and Next item with no show is refused")

    # ---- the words follow the current part ----
    two = dict(show, plan=[
        {"itemId": "a", "title": "A", "kind": "talk", "durationSeconds": 60, "words": {"host": {"title": "First"}, "closing": {"step": "Pray"}}},
        {"itemId": "b", "title": "B", "kind": "talk", "durationSeconds": 60, "words": {"host": {"title": "Second", "note": "Only here"}}}])
    check(showfile.words(two) == {"host": {"title": "First", "note": "Only here"}, "closing": {"step": "Pray"}}, "before a run starts, the earlier part's words are used, as before")
    check(showfile.words(two, "b") == {"host": {"title": "Second", "note": "Only here"}, "closing": {"step": "Pray"}}, "once a part is current, its words win, and the other pages keep theirs")
    check(showfile.words(two, "a") == showfile.words(two) and showfile.words(two, "gone") == showfile.words(two), "a current part that sets nothing more, or is not in the plan, changes nothing")

    # ---- the run sheet and the guest's graphic ----
    sent = rundown.words(show)
    check(sent["run-sheet"] == {"items": "Starting soon|Welcome|Scripture & clip|Discuss|Play|Prayer|Closing", "current": "0"}
          and {page: held for page, held in sent.items() if page != "run-sheet"} == showfile.words(show),
          "the pages are sent the show's words, and the run sheet the plan's parts by their board names, with no part current before the run")
    check(rundown.words(show, "prayer")["run-sheet"]["current"] == "6" and rundown.words(show, "gone")["run-sheet"]["current"] == "0",
          "the run sheet is told the number of the current part, and 0 for a part the plan does not have")
    odd = dict(show, plan=[{"itemId": "a", "title": "Pray | sing", "kind": "talk", "durationSeconds": 60}, {"itemId": "b", "title": "B", "kind": "talk", "durationSeconds": 60, "short": "Bee"}])
    check(rundown.words(odd, "b")["run-sheet"] == {"items": "Pray / sing|Bee", "current": "2"}, "a part with no board name goes by its title, and a | in a name does not split it in two")
    own = dict(show, plan=[{"itemId": "a", "title": "A", "kind": "talk", "durationSeconds": 60, "words": {"run-sheet": {"items": "One|Two"}}}])
    check(rundown.words(own, "a")["run-sheet"] == {"items": "One|Two", "current": "1"}, "a part that sets the run sheet's own words keeps them")
    check(rundown.words(None) == {} and rundown.words(dict(show, plan=[])) == {}, "with no show or no parts the run sheet is sent nothing")
    check("guest" not in sent and sent["lower-third"]["name"] == "Charlie" and rundown.guest(show) == "" and rundown.guest(None) == "",
          "the template gives the guest's graphic no words: the host's name is kept for the host's graphic only")
    check(found["parts"][1]["fields"] == [{"label": "Guest's name, if you have one", "most": 60, "optional": True, "words": [["guest", "name"]], "value": ""}]
          and found["parts"][2]["fields"][0]["optional"] is False, "a part where you talk to the camera has a field for a guest's name, which may be left empty")
    invited = json.loads(json.dumps(show))
    invited["plan"][1]["words"]["guest"] = {"name": "Jo Rivera"}
    blank = json.loads(json.dumps(show))
    blank["plan"][1]["words"]["guest"] = {"name": "  "}
    check(showfile.validate(invited, DECK) == invited and rundown.guest(invited) == rundown.guest(invited, "play") == "Jo Rivera" and rundown.words(invited, "play")["guest"] == {"name": "Jo Rivera"}
          and rundown.guest(blank) == "", "a guest named on one part is the guest for the whole show, and a blank name is no guest")

    # ---- a run file that cannot be used ----
    for bad in ("not json", "[]", '{"version": 1, "position": {"itemId": 5}}', '{"version": 2, "started": true}', '{"version": 1, "started": true, "over": false, "position": null, "times": {"a": {"startedAt": "soon"}}}'):
        path.write_text(bad, encoding="utf-8")
        check(rundown.Run(path, clock).view(show)["run"]["started"] is False, f"a run file holding {bad[:24]!r} is read as no run")
    # A position that is more than an item, as a later part with a list inside it would have.
    path.write_text(json.dumps({"version": 1, "startsAt": T0, "started": True, "over": False, "position": {"itemId": "play", "step": 2}, "times": {"play": {"startedAt": T0, "endedAt": None}}}), encoding="utf-8")
    kept = rundown.Run(path, clock)
    check(kept.view(show)["run"]["position"] == {"itemId": "play", "step": 2}, "a position may carry more than the part's id, and is kept as it was read")

    # ---- the run belongs to one show: the next show, planned for another start, begins with no run ----
    WEEK = 7 * 86400
    later = dict(show, timing={"startsAt": "2026-12-13T19:00:00-06:00", "endsAt": "2026-12-13T20:00:00-06:00"})
    for ended_on, presses in (("the last part still on air", 7), ("the show over", 8)):
        week = Path(tmp) / f"run-{presses}.json"
        clock.now = T0
        run = rundown.Run(week, clock)
        for n in range(presses):
            move("rundown.next", plan[n - 1]["itemId"] if n else None)
            clock.now += 420
        check(run.view(show)["run"]["started"] is True and run.view(show)["run"]["over"] is (presses == 8), f"a show is run and left with {ended_on}")
        # The same show with a part made shorter or its end moved is still that show.
        trimmed = json.loads(json.dumps(show))
        trimmed["plan"][4]["durationSeconds"] = 1080
        trimmed["timing"]["endsAt"] = "2026-12-06T20:30:00-06:00"
        check(run.view(trimmed)["run"]["started"] is True and run.view(trimmed)["parts"][0]["tookSeconds"] == 420, f"({ended_on}) a change to the parts or the end time keeps the run")
        clock.now = T0 + WEEK - 1800
        view = run.view(later)
        check(view["run"] == {"started": False, "over": False, "position": None, "index": None, "count": 7, "old": None} and view["current"] is None and view["next"]["itemId"] == "starting-soon"
              and all(p["state"] == "waiting" and p["tookSeconds"] is None for p in view["parts"]) and run.current(later) is None,
              f"({ended_on}) the same plan saved for next week has no run: nothing is current, every part is waiting and the next part is the first")
        check(view["time"]["startedAt"] is None and view["time"]["plannedEnd"] == END + WEEK and view["time"]["projectedFinish"] == T0 + WEEK + 3720 and view["time"]["behindSeconds"] == 120,
              f"({ended_on}) and its finish is measured from the new start against the new end")
        try:
            run.step(later, "rundown.next", "closing")
            stale = False
        except rundown.Stale:
            stale = True
        check(stale, f"({ended_on}) a press from a page still showing last week's part is refused as fallen behind")
        clock.now = T0 + WEEK
        first = None
        for n in range(7):
            state, part = run.step(later, "rundown.next", plan[n - 1]["itemId"] if n else None)
            run.commit(state)
            first = first or part
            clock.now += plan[n]["durationSeconds"]
        check(first["itemId"] == "starting-soon" and run.view(later)["current"]["itemId"] == "closing" and run.view(later)["parts"][0]["tookSeconds"] == 300,
              f"({ended_on}) Next item alone runs the new show from its first part, with its own times")
        again = rundown.Run(week, clock)
        check(again.view(later)["current"]["itemId"] == "closing" and again.view(show)["run"]["started"] is False,
              f"({ended_on}) the saved run is the new show's, and is no run for last week's show")
    legacy = Path(tmp) / "run-legacy.json"
    legacy.write_text(json.dumps({"version": 1, "started": True, "over": True, "position": None, "times": {}}), encoding="utf-8")
    check(rundown.Run(legacy, clock).view(show)["run"]["over"] is False, "a run file that does not say which show it is for is read as no run")
    untimed = {"schemaVersion": 1, "profile": dict(PROFILE), "plan": plan}
    run = rundown.Run(None, clock)
    move_state, _ = run.step(untimed, "rundown.next", None)
    run.commit(move_state)
    check(run.view(untimed)["current"]["itemId"] == "starting-soon", "a show with no times keeps its run")

    # ---- a run that is hours old does not go on by itself ----
    HOURS = rundown.OLD_AFTER
    WINDOW = END + HOURS   # until then the show may still be going on
    check(HOURS == 2 * 3600, "the limit is two hours: past a part's planned length, and past the show's end time")
    aged = Path(tmp) / "run-old.json"
    untimed = {"schemaVersion": 1, "profile": dict(PROFILE), "plan": plan}

    def refused_as_old(command, believed, to=None, of=None):
        try:
            run.step(of or show, command, believed, to)
        except rundown.Refused as refused:
            return str(refused)
        except rundown.Stale:
            return None
        return None

    # A show with no end time: the part's own length decides, and nothing else.
    clock.now = T0
    run = rundown.Run(None, clock)
    state, _ = run.step(untimed, "rundown.next", None)
    run.commit(state)
    clock.now = T0 + 300
    state, _ = run.step(untimed, "rundown.next", "starting-soon")   # Welcome, 5 minutes planned
    run.commit(state)
    began = T0 + 300
    clock.now = began + 300 + HOURS
    check(run.view(untimed)["run"]["old"] is None and run.step(untimed, "rundown.jump", "welcome", "welcome")[1]["itemId"] == "welcome",
          "with no end time set, a part at exactly its planned length plus two hours is not old yet, and the run still moves")
    clock.now = began + 300 + HOURS + 1
    view = run.view(untimed)
    check(view["run"]["old"] == {"startedAt": began} and view["current"]["itemId"] == "welcome" and view["run"]["position"] == {"itemId": "welcome"},
          "one second later the view says the run is old, with when the current part started, and the part is still current")
    check("Welcome" in (refused_as_old("rundown.next", "welcome", of=untimed) or ""), "and Next item is refused")

    # A show with an end time: a part that runs long while the show may still be going on is not old.
    eighteen = json.loads(json.dumps(show))
    eighteen["plan"][4]["durationSeconds"] = 18 * 60   # Play
    clock.now = T0
    run = rundown.Run(aged, clock)
    move("rundown.next", None)
    clock.now = T0 + 600
    state, _ = run.step(eighteen, "rundown.jump", "starting-soon", "play")
    run.commit(state)
    clock.now = T0 + 600 + 8400   # Play has been on for 2 h 20, and the show was to end at 8 pm; it is 9:30 pm
    check(run.view(eighteen)["run"]["old"] is None and run.step(eighteen, "rundown.next", "play")[1]["itemId"] == "prayer",
          "an 18 minute part played for 2 h 20 inside two hours of the show's end time is not old, and Next item moves it")
    clock.now = WINDOW
    check(run.view(eighteen)["run"]["old"] is None, "at exactly two hours past the show's end time it is still not old")
    clock.now = WINDOW + 1
    check(run.view(eighteen)["run"]["old"] == {"startedAt": T0 + 600}, "one second later it is")
    clock.now = T0 + 14 * 3600   # the next morning
    check(run.view(eighteen)["run"]["old"] == {"startedAt": T0 + 600} and "Play" in (refused_as_old("rundown.next", "play", of=eighteen) or ""), "the same run the next morning is old, and Next item is refused")
    move("rundown.reset", "play")
    # A show that runs very late: a part started a little while ago is not old, however late it is.
    clock.now = WINDOW - 100
    move("rundown.next", None)
    clock.now = WINDOW + 1000
    check(run.view(show)["run"]["old"] is None, "past the show's window, a part that is inside its own length plus two hours is not old")
    move("rundown.reset", "starting-soon")

    # The run left on Welcome overnight.
    clock.now = T0
    move("rundown.next", None)
    clock.now = T0 + 300
    move("rundown.next", "starting-soon")           # Welcome, started at T0 + 300
    clock.now = began + 86400
    said = [refused_as_old("rundown.next", "welcome"), refused_as_old("rundown.back", "welcome"), refused_as_old("rundown.jump", "welcome", "play"), refused_as_old("rundown.jump", "welcome", "welcome")]
    check(all(line and "Welcome" in line and line.endswith(".") for line in said), f"while the run is old, Next item, Back and a jump are refused with a plain sentence ({said[0]})")
    try:
        run.step(show, "rundown.next", "starting-soon")
        stale = False
    except rundown.Stale:
        stale = True
    except rundown.Refused:
        stale = False
    check(stale, "a command with a stale belief is still refused as stale")
    check(json.loads(aged.read_text(encoding="utf-8"))["position"] == {"itemId": "welcome"} and run.view(show)["run"]["old"] == {"startedAt": began}, "and none of that moved the run")
    tomorrow = rundown.Run(aged, clock)
    check(run.view(show)["run"]["old"] == {"startedAt": began} and tomorrow.view(show) == run.view(show),
          "a day later the run is old both for a remote left running and for one started then")

    # Carry on: the run goes on from where it is, and is not asked about again for that part.
    state, part = run.step(show, "rundown.resume", "welcome")
    check(part is None, "carrying on gives no part to put on screen: what is on screen stays")
    run.commit(state)
    view = run.view(show)
    check(view["run"]["old"] is None and view["current"]["itemId"] == "welcome" and view["current"]["usedSeconds"] == 86400 and view["parts"][0]["tookSeconds"] == 300,
          "after Carry on the run is no longer old, and it is on the same part with the same times")
    clock.now += 10 * 3600
    check(run.view(show)["run"]["old"] is None and rundown.Run(aged, clock).view(show)["run"]["old"] is None,
          "it is not asked about again for that part, however long it goes on, and a remote restarted then does not ask either")
    try:
        run.step(show, "rundown.resume", "starting-soon")
        stale = False
    except rundown.Stale:
        stale = True
    check(stale, "Carry on with a stale belief is refused as stale")
    state, part = run.step(show, "rundown.resume", "welcome")
    check(part is None and state == json.loads(aged.read_text(encoding="utf-8")), "Carry on pressed again changes nothing")
    part = move("rundown.next", "welcome")
    check(part["itemId"] == "scripture-clip" and run.view(show)["run"]["old"] is None, "and Next item works again")
    part = move("rundown.back", "scripture-clip")
    check(part["itemId"] == "welcome" and run.view(show)["run"]["old"] is None, "Back to the part that was carried on from does not ask again either")
    move("rundown.next", "welcome")
    # The next part is asked about in its own right.
    clock.now += 600 + HOURS + 1
    check(run.view(show)["run"]["old"] == {"startedAt": clock.now - 600 - HOURS - 1}, "a later part left for hours is old in its own right")

    # Start over clears it.
    move("rundown.reset", "scripture-clip")
    view = run.view(show)
    check(view["run"]["old"] is None and view["run"]["started"] is False and "carriedOn" not in json.loads(aged.read_text(encoding="utf-8")), "Start over clears an old run, and the new run is not old")

    # A part a person has just gone back to was chosen now, so it is not old, however long ago it first started.
    long_show = {"schemaVersion": 1, "profile": dict(PROFILE), "plan": [
        {"itemId": "a", "title": "A", "kind": "talk", "durationSeconds": 300}, {"itemId": "b", "title": "B", "kind": "talk", "durationSeconds": 9000},
        {"itemId": "c", "title": "C", "kind": "talk", "durationSeconds": 300}]}
    live = rundown.Run(None, clock)

    def go(command, believed, to=None):
        state, part = live.step(long_show, command, believed, to)
        live.commit(state)
        return part

    clock.now = T0
    go("rundown.next", None)
    clock.now = T0 + 300
    go("rundown.next", "a")
    clock.now = T0 + 7600   # 9:06:40 pm: B, two and a half hours long, has been on for two hours
    go("rundown.back", "b")
    view = live.view(long_show)
    check(view["current"]["itemId"] == "a" and view["current"]["usedSeconds"] == 7600 and view["run"]["old"] is None,
          "Back to a part that first started more than two hours ago keeps its start, and the run is not old")
    check(go("rundown.next", "a")["itemId"] == "b", "and Next item after that Back works")
    go("rundown.next", "b")
    clock.now = T0 + 7600 + 600
    go("rundown.jump", "c", "a")
    check(live.view(long_show)["current"]["usedSeconds"] == 8200 and live.view(long_show)["run"]["old"] is None and go("rundown.next", "a")["itemId"] == "b",
          "a jump back to a part that started hours ago is not old either")
    clock.now += 9000 + HOURS + 1
    check(live.view(long_show)["run"]["old"] is not None, "a part left alone after that is old in its turn")

    # A remote restarted in the middle of a show resumes the same part and asks nothing.
    clock.now = T0
    move("rundown.next", None)
    clock.now = T0 + 290
    restarted = rundown.Run(aged, clock)
    state, part = restarted.step(show, "rundown.next", "starting-soon")
    check(restarted.view(show)["run"]["old"] is None and restarted.view(show)["current"]["itemId"] == "starting-soon" and part["itemId"] == "welcome",
          "a remote restarted in the middle of a show is on the same part, is not old, and Next item moves it")

    # Before the first part, between parts and after the end, no run is old.
    clock.now = T0 + 30 * 86400
    removed = dict(show, plan=[p for p in plan if p["itemId"] != "starting-soon"])
    check(run.view(removed)["run"]["old"] is None and run.view(removed)["current"] is None, "a run with no current part is not old")
    clock.now = T0 + 290
    move("rundown.jump", "starting-soon", "closing")
    move("rundown.next", "closing")
    clock.now = T0 + 30 * 86400
    check(run.view(show)["run"]["over"] is True and run.view(show)["run"]["old"] is None, "a run that is over is not old")
    idle = rundown.Run(None, clock)
    check(idle.view(show)["run"]["old"] is None, "and a run that has not started is not old")

    # A run file written before this change has no note of Carry on, and still loads.
    before_change = {"version": 1, "startsAt": T0, "started": True, "over": False, "position": {"itemId": "welcome"},
                     "times": {"starting-soon": {"startedAt": T0, "endedAt": T0 + 300}, "welcome": {"startedAt": T0 + 300, "endedAt": None}}}
    aged.write_text(json.dumps(before_change), encoding="utf-8")
    clock.now = T0 + 400
    loaded = rundown.Run(aged, clock)
    check(loaded.view(show)["current"]["itemId"] == "welcome" and loaded.view(show)["current"]["usedSeconds"] == 100 and loaded.view(show)["run"]["old"] is None,
          "a run file written before this change loads, on the same part with the same times")
    clock.now = T0 + 86400
    check(loaded.view(show)["run"]["old"] == {"startedAt": T0 + 300}, "and is old once its part has been current for hours")
    for bad in (5, {"itemId": "welcome"}, ["welcome"]):
        aged.write_text(json.dumps(dict(before_change, carriedOn=bad)), encoding="utf-8")
        check(rundown.Run(aged, clock).view(show)["run"]["started"] is False, f"a run file whose note of Carry on is {bad!r} is read as no run")
    aged.write_text(json.dumps(dict(before_change, carriedOn="welcome")), encoding="utf-8")
    check(rundown.Run(aged, clock).view(show)["run"]["old"] is None and rundown.Run(aged, clock).view(show)["current"]["itemId"] == "welcome", "and one that names the part carried on from is read, and is not old")

    # ---- a run file the page could not be drawn from is no run ----
    def with_times(position, times, **more):
        return json.dumps(dict({"version": 1, "startsAt": T0, "started": True, "over": False, "position": position, "times": times}, **more))

    on_welcome = {"starting-soon": {"startedAt": T0, "endedAt": T0 + 300}, "welcome": {"startedAt": T0 + 300, "endedAt": None}}
    unusable = [
        ("names a current part and holds no times for it", with_times({"itemId": "welcome"}, {})),
        ("names a current part whose times are another part's", with_times({"itemId": "welcome"}, {"starting-soon": {"startedAt": T0, "endedAt": None}})),
        ("holds a start that is not a number (NaN)", with_times({"itemId": "welcome"}, on_welcome).replace(str(T0 + 300) + ', "endedAt": null', 'NaN, "endedAt": null')),
        ("holds a start that is Infinity", with_times({"itemId": "welcome"}, on_welcome).replace(str(T0 + 300) + ', "endedAt": null', 'Infinity, "endedAt": null')),
        ("holds an end that is -Infinity", with_times({"itemId": "welcome"}, on_welcome).replace(str(T0 + 300) + "}", "-Infinity}")),
        ("holds a start too large to be a time", with_times({"itemId": "welcome"}, dict(on_welcome, welcome={"startedAt": 10 ** 400, "endedAt": None}))),
        ("holds a part that ended before it started", with_times({"itemId": "welcome"}, dict(on_welcome, **{"starting-soon": {"startedAt": T0, "endedAt": T0 - 1}}))),
        ("is for a show whose start is NaN", with_times({"itemId": "welcome"}, on_welcome).replace('"startsAt": ' + str(T0), '"startsAt": NaN')),
    ]
    clock.now = T0 + 400
    for what, written in unusable:
        aged.write_text(written, encoding="utf-8")
        try:
            read = rundown.Run(aged, clock)
            view = read.view(show)
            state, part = read.step(show, "rundown.next", None)
            fine = view["run"]["started"] is False and view["current"] is None and part["itemId"] == "starting-soon"
        except Exception as error:   # the page would get no answer at all
            fine = repr(error)
        check(fine is True, f"a run file that {what} is read as no run, and the view and Next item work ({fine})")
    aged.write_text(with_times({"itemId": "welcome"}, on_welcome), encoding="utf-8")
    check(rundown.Run(aged, clock).view(show)["current"]["itemId"] == "welcome", "(the same file with whole times is read)")

    # ---- the show is saved again while it runs ----
    clock.now = T0
    run = rundown.Run(aged, clock)
    move("rundown.reset", "welcome")
    move("rundown.next", None)
    clock.now = T0 + 300
    move("rundown.next", "starting-soon")
    clock.now = T0 + 400
    moved = dict(show, timing={"startsAt": "2026-12-06T19:05:00-06:00", "endsAt": ENDS})
    view = run.view(moved)
    check(view["current"] and view["current"]["itemId"] == "welcome" and view["current"]["usedSeconds"] == 100 and view["parts"][0]["tookSeconds"] == 300 and view["time"]["startsAt"] == T0 + 300,
          "a show saved with its start five minutes later on the same day keeps its run: the same part, the same times")
    check(run.dropped(show, moved) is False, "and the save is said not to drop the run")
    state, part = run.step(moved, "rundown.next", "welcome")
    run.commit(state)
    check(part["itemId"] == "scripture-clip" and json.loads(aged.read_text(encoding="utf-8"))["startsAt"] == T0 + 300 and rundown.Run(aged, clock).view(moved)["current"]["itemId"] == "scripture-clip",
          "Next item goes on from that part, and the saved run is then the show's with its new start")
    check(run.view(untimed)["current"]["itemId"] == "scripture-clip" and run.dropped(moved, untimed) is False, "a show saved with its times taken out keeps its run")
    late = dict(show, timing={"startsAt": "2026-12-06T23:30:00-06:00", "endsAt": "2026-12-07T00:30:00-06:00"})
    past_midnight = dict(show, timing={"startsAt": "2026-12-07T00:30:00-06:00", "endsAt": "2026-12-07T01:30:00-06:00"})
    check(run.view(late)["current"]["itemId"] == "scripture-clip" and run.view(past_midnight)["current"] is None and run.view(past_midnight)["run"]["started"] is False,
          "the day is the one written in the show's start: 11:30 pm that day keeps the run, and half past midnight is another day and has no run")
    check(run.dropped(moved, past_midnight) is True and run.dropped(moved, later) is True and run.dropped(moved, late) is False,
          "a save that moves the show to another day is said to drop the run that was going on")
    check(run.view(later)["run"]["started"] is False and run.view(later)["next"]["itemId"] == "starting-soon", "and next week's show still has no run")
    move_state, _ = run.step(moved, "rundown.jump", "scripture-clip", "closing")
    run.commit(move_state)
    move_state, _ = run.step(moved, "rundown.next", "closing")
    run.commit(move_state)
    check(run.view(moved)["run"]["over"] is True and run.view(show)["run"]["started"] is False and run.dropped(moved, later) is False,
          "a run that is over is not carried to a show with another start, and a save then drops nothing that was going on")
    timeless = rundown.Run(None, clock)
    clock.now = T0 + 10
    state, _ = timeless.step(untimed, "rundown.next", None)
    timeless.commit(state)
    check(timeless.view(show)["current"]["itemId"] == "starting-soon" and timeless.view(later)["current"] is None,
          "a run started with no times set is kept when times are set for the day it began, and not for another day")
    check(rundown.Run(None, clock).dropped(show, later) is False, "with no run, a save drops nothing")

    # ---- saving the run ----
    blocked = Path(tmp) / "a-file"
    blocked.write_text("not a folder", encoding="utf-8")
    stuck = rundown.Run(blocked / "run.json", clock)
    state, _ = stuck.step(show, "rundown.next", None)
    try:
        stuck.commit(state)
        raised = False
    except OSError:
        raised = True
    check(raised and stuck.view(show)["run"]["started"] is False and stuck.current(show) is None, "when the run cannot be saved, commit raises and the run in memory has not moved either")
    synced = []
    real_fsync = os.fsync
    os.fsync = lambda number: (synced.append(number), real_fsync(number))[1]
    clock.now = T0
    run = rundown.Run(Path(tmp) / "run-synced.json", clock)
    move("rundown.next", None)
    os.fsync = real_fsync
    check(len(synced) == 1 and not [name for name in os.listdir(tmp) if name.endswith(".tmp")], "the run is written through to the disk before it replaces the file, and no temporary file is left")

    # ---- a part taken out of the plan leaves no times behind for a new part with its id ----
    clock.now = T0 + 300
    move("rundown.next", "starting-soon")
    without = dict(show, plan=[p for p in plan if p["itemId"] != "starting-soon"])
    clock.now = T0 + 600
    state, _ = run.step(without, "rundown.next", "welcome")
    run.commit(state)
    readded = dict(show, plan=without["plan"] + [dict(plan[0])])
    view = run.view(readded)
    check(view["parts"][-1]["itemId"] == "starting-soon" and view["parts"][-1]["state"] == "waiting" and view["parts"][-1]["tookSeconds"] is None
          and "starting-soon" not in json.loads((Path(tmp) / "run-synced.json").read_text(encoding="utf-8"))["times"],
          "a part removed from the plan is dropped from the run when the next part starts, so a new part with its id starts with no times")

    # ---- a finished part moved after the current one is not counted again ----
    reordered = dict(show, plan=[plan[2], plan[1]] + plan[3:])   # Scripture and clip is current; Welcome, done, now comes after it
    view = run.view(reordered)
    check(view["current"]["itemId"] == "scripture-clip" and view["parts"][1]["state"] == "done"
          and view["time"]["projectedFinish"] == clock.now + 600 + sum(p["durationSeconds"] for p in plan[3:]),
          "a finished part that is moved after the current part is left out of the projected finish")
    state, part = run.step(reordered, "rundown.next", "scripture-clip")
    check(view["next"]["itemId"] == "discuss" and part["itemId"] == "discuss" and rundown.upcoming(run.state, reordered["plan"], 0) == reordered["plan"][2:],
          f'the part named as next, the parts the footer adds up and the part Next item goes to are the same: the finished part is passed over ({view["next"]["itemId"]}, {part["itemId"]})')
    state, part = run.step(reordered, "rundown.jump", "scripture-clip", "welcome")
    check(part["itemId"] == "welcome", "a finished part can still be gone to by name")
    only_done_left = dict(show, plan=[plan[2], plan[1]])
    state, part = run.step(only_done_left, "rundown.next", "scripture-clip")
    check(part is None and state["over"] is True and run.view(only_done_left)["next"] is None, "when every part after the current one is finished, nothing is next and Next item ends the run")

    # ---- the clock goes backwards ----
    clock.now = T0 + 500   # the computer's clock was set back 100 seconds after the part started
    view = run.view(reordered)
    check(view["current"]["usedSeconds"] == 0 and view["current"]["leftSeconds"] == 600 and view["time"]["projectedFinish"] == clock.now + 600 + sum(p["durationSeconds"] for p in plan[3:])
          and view["time"]["elapsedSeconds"] >= 0, "when the clock is set back to before the part started, the part has used no time, never less than none")
    clock.now = T0

    # ---- a part done and then moved later in the plan stays done as the show goes forward ----
    four = {"schemaVersion": 1, "profile": dict(PROFILE), "plan": [{"itemId": i, "title": i.upper(), "kind": "talk", "durationSeconds": 300} for i in "abcd"]}
    moved_later = dict(four, plan=[four["plan"][n] for n in (0, 2, 3, 1)])   # A, C, D, B
    clock.now = T0
    onward = rundown.Run(None, clock)

    def forward(of, command, believed, to=None):
        state, part = onward.step(of, command, believed, to)
        onward.commit(state)
        clock.now += 60
        return part["itemId"] if part else None

    reached = [forward(four, "rundown.next", believed) for believed in (None, "a", "b")]   # A, B, C: B is done
    after = [forward(moved_later, "rundown.next", "c"), forward(moved_later, "rundown.next", "d")]
    view = onward.view(moved_later)
    check(reached == ["a", "b", "c"] and after == ["d", None] and view["run"]["over"] is True and [p["state"] for p in view["parts"]] == ["done"] * 4,
          f"with B done and then moved to the end, Next item takes D and then ends the show: B is not offered again ({after})")
    clock.now = T0
    onward = rundown.Run(None, clock)
    for believed in (None, "a", "b"):
        forward(four, "rundown.next", believed)
    hopped = forward(moved_later, "rundown.jump", "c", "d")
    check(hopped == "d" and onward.view(moved_later)["parts"][3]["state"] == "done" and forward(moved_later, "rundown.next", "d") is None,
          "a jump forward keeps a later part's finished record too")
    clock.now = T0
    onward = rundown.Run(None, clock)
    for believed in (None, "a", "b"):
        forward(four, "rundown.next", believed)
    check(forward(four, "rundown.back", "c") == "b" and [p["state"] for p in onward.view(four)["parts"]] == ["done", "current", "waiting", "waiting"]
          and forward(four, "rundown.next", "b") == "c" and forward(four, "rundown.jump", "c", "a") == "a" and [p["state"] for p in onward.view(four)["parts"]] == ["current", "waiting", "waiting", "waiting"],
          "Back and a jump backwards still clear the parts after the one gone back to")

    # ---- the clock is set back past the current part's start, and the show goes on ----
    held_file = Path(tmp) / "run-clock-back.json"
    for command, to in (("rundown.next", None), ("rundown.jump", "c"), ("rundown.back", None)):
        clock.now = T0
        backwards = rundown.Run(held_file, clock)
        backwards.commit(rundown.fresh())
        for believed in (None, "a"):
            backwards.commit(backwards.step(four, "rundown.next", believed)[0])
            clock.now += 300
        clock.now = T0 + 100   # B started at T0 + 300; the computer's clock now reads 200 seconds before that
        backwards.commit(backwards.step(four, command, "b", to)[0])
        saved = json.loads(held_file.read_text(encoding="utf-8"))
        again = rundown.Run(held_file, clock)
        ok = all(t["endedAt"] is None or t["endedAt"] >= t["startedAt"] for t in saved["times"].values()) and rundown.usable(saved) and again.view(four)["run"]["started"] is True \
            and again.view(four)["current"]["itemId"] == backwards.view(four)["current"]["itemId"] and again.view(four) == backwards.view(four)
        check(ok, f"after {command} with the clock set back past the part's start, no part is saved as ending before it started, and a restarted remote still has the whole run")

    # ---- a template used again while a run knows its ids ----
    plain = [p["itemId"] for p in rundown.fill(templates, "ministry-stream", PROFILE)]
    again_ids = [p["itemId"] for p in rundown.fill(templates, "ministry-stream", PROFILE, known={"play", "welcome"})]
    check(plain == ["starting-soon", "welcome", "scripture-clip", "discuss", "play", "prayer", "closing"] and rundown.fill(templates, "ministry-stream", PROFILE, known=set()) == rundown.fill(templates, "ministry-stream", PROFILE),
          "a template filled with no run keeps its plain ids")
    check(not set(again_ids) & set(plain) and len(set(again_ids)) == 7 and all(new.startswith(old + "-") and showfile.ITEM_ID.fullmatch(new) for new, old in zip(again_ids, plain)),
          f"a template filled while a run holds any of its ids gets ids of its own for every part ({again_ids[:2]})")
    check(rundown.fill(templates, "ministry-stream", PROFILE, known={"some-other-part"}) == rundown.fill(templates, "ministry-stream", PROFILE), "and ids the run holds for other parts do not change it")
    clock.now = T0
    knowing = rundown.Run(None, clock)
    knowing.commit(knowing.step(show, "rundown.next", None)[0])
    check(knowing.known(show) == {"starting-soon"} and knowing.known(later) == set() and knowing.known() == {"starting-soon"},
          "the run says which ids it holds for a show, and holds none for a show on another day")

    # ---- which part ended the run is kept, not worked out afterwards ----
    def said(page_title, itemId, n):
        return {"itemId": itemId, "title": itemId.upper(), "kind": "talk", "durationSeconds": 300, "words": {"host": {"title": page_title}}}

    three = {"schemaVersion": 1, "profile": dict(PROFILE), "plan": [said("First words", "a", 0), said("Second words", "b", 1), said("Last words", "c", 2)]}
    ended_file = Path(tmp) / "run-ended.json"
    clock.now = T0
    ending = rundown.Run(ended_file, clock)

    def press(of, command, believed, to=None):
        state, part = ending.step(of, command, believed, to)
        ending.commit(state)
        return part["itemId"] if part else None

    press(three, "rundown.next", None)
    clock.now = T0 + 300
    press(three, "rundown.next", "a")
    clock.now = T0 + 100          # the computer's clock is set back
    press(three, "rundown.next", "b")
    clock.now = T0 + 150
    press(three, "rundown.next", "c")   # the end: C ended at T0 + 150, earlier on the clock than A and B did
    saved = json.loads(ended_file.read_text(encoding="utf-8"))
    check(saved["over"] is True and saved["times"]["c"]["endedAt"] < saved["times"]["b"]["endedAt"], "(the last part's end is earlier on the clock than an earlier part's)")
    check(ending.speaking(three) == "c" and rundown.words(three, ending.speaking(three))["host"]["title"] == "Last words" and ending.stage(three)["now"] == "C"
          and rundown.Run(ended_file, clock).speaking(three) == "c" and saved.get("endedWith") == "c",
          f"after the end the words are those of the part that ended the run, whatever the clock did, and a restarted remote agrees ({ending.speaking(three)})")
    check(press(three, "rundown.back", None) == "c" and "endedWith" not in json.loads(ended_file.read_text(encoding="utf-8")), "Back after the end returns to that part, and the run no longer names a part that ended it")

    # A done part moved to the end of the plan is not the part that ended the run.
    clock.now = T0
    ending = rundown.Run(ended_file, clock)
    ending.commit(rundown.fresh())
    for believed in (None, "a", "b"):
        press(four, "rundown.next", believed)
        clock.now += 60
    press(moved_later, "rundown.next", "c")     # D, in the plan A, C, D, B
    clock.now += 60
    press(moved_later, "rundown.next", "d")     # the end
    check(ending.view(moved_later)["run"]["over"] is True and ending.speaking(moved_later) == "d" and ending.stage(moved_later)["now"] == "D",
          f"with a done part moved to the end of the plan, the part that ended the run is still the one that was on ({ending.speaking(moved_later)})")
    back_to = press(moved_later, "rundown.back", None)
    view = ending.view(moved_later)
    check(back_to == "d" and view["current"]["itemId"] == "d" and view["parts"][3]["state"] == "done",
          f"and Back after the end puts that part back on, not the last part in the plan, and the moved part stays done ({back_to})")
    press(moved_later, "rundown.next", "d")
    # The part that ended the run is then taken out of the plan.
    without_d = dict(four, plan=[four["plan"][n] for n in (0, 2, 1)])   # A, C, B
    check(ending.speaking(without_d) in ("b", "c") and ending.stage(without_d)["now"] in ("B", "C") and press(without_d, "rundown.back", None) == "b",
          "when the part that ended the run has been removed from the plan, the words fall back to the part that ended last and Back to the last part of the plan")

    # A run file from before this, with the run over and no note of which part ended it.
    old_over = {"version": 1, "startsAt": None, "started": True, "over": True, "position": None,
                "times": {"a": {"startedAt": T0, "endedAt": T0 + 300}, "b": {"startedAt": T0 + 300, "endedAt": T0 + 600}, "c": {"startedAt": T0 + 600, "endedAt": T0 + 900}}}
    ended_file.write_text(json.dumps(old_over), encoding="utf-8")
    earlier = rundown.Run(ended_file, clock)
    check(earlier.view(three)["run"]["over"] is True and earlier.speaking(three) == "c" and earlier.step(three, "rundown.back", None)[1]["itemId"] == "c",
          "a run file written before this loads, and goes by the part that ended last and the last part of the plan")
    for bad in (5, None, ["c"]):
        ended_file.write_text(json.dumps(dict(old_over, endedWith=bad)), encoding="utf-8")
        check(rundown.Run(ended_file, clock).view(three)["run"]["started"] is False, f"a run file whose note of the part that ended it is {bad!r} is read as no run")
    ended_file.write_text(json.dumps(dict(old_over, endedWith="a")), encoding="utf-8")
    check(rundown.Run(ended_file, clock).speaking(three) == "a", "and one that names it is read, and the named part is the one")

    # ---- no name on the board is longer than 16 letters ----
    long = dict(show, plan=[{"itemId": "a", "title": "Discuss with chat", "kind": "talk", "durationSeconds": 60},
                            {"itemId": "b", "title": "Prayer requests from everyone in the chat tonight", "kind": "talk", "durationSeconds": 60},
                            {"itemId": "c", "title": "C", "kind": "talk", "durationSeconds": 60, "short": "A board name that is too long"}])
    check(rundown.words(long)["run-sheet"]["items"] == "Discuss with cha|Prayer requests|A board name tha" and rundown.BOARD_MOST == 16,
          "a part with no board name goes on the board by the first 16 letters of its title, and a longer board name is cut to 16")

print()
print(f"{len(failures)} failed" if failures else "All rundown checks passed")
sys.exit(1 if failures else 0)
