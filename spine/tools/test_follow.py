#!/usr/bin/env python3
"""Checks tools/follow.py: which camera the Worship scene shows, worked out from who is playing.
The test sets the time and the levels and gives the random pick a seed, so nothing here waits,
listens to a mixer, talks to OBS or asks a model. Exits 1 on any failure.

Run: python3 tools/test_follow.py
"""
import json
import random
import sys

import follow

failures = []


def check(ok, message):
    print(("ok    " if ok else "FAIL  ") + message)
    if not ok:
        failures.append(message)


CAMERAS = ["Wide", "Keys", "Desk"]
CHANNELS = [
    {"usb": 1, "name": "Vocal", "where": "centre, standing", "camera": "Wide"},
    {"usb": 2, "name": "Keys L", "where": "left, at the keys", "camera": "Keys"},
    {"usb": 3, "name": "Keys R", "where": "left, at the keys", "camera": "Keys"},
    {"usb": 4, "name": "Guitar", "where": "right, seated", "camera": "Desk"},
    {"usb": 5, "name": "Click", "where": "", "camera": ""},
]
SET = follow.settings({"thresholdDb": -40, "settleSeconds": 0.5, "recentSeconds": 8, "holdSeconds": 4, "rest": "Wide"})
QUIET = [-120.0] * 6
STEP = 0.05   # the mixer tool hears a level every 50 ms


def levels(**loud):
    """Six channels, silent but for the ones named: levels(usb2=-20)."""
    out = list(QUIET)
    for name, db in loud.items():
        out[int(name[3:]) - 1] = db
    return out


def play(state, heard, start, seconds, settings=SET, channels=CHANNELS):
    """Feed the same levels every 50 ms from start for this long. Returns the time of the last one."""
    now = start
    for n in range(int(round(seconds / STEP)) + 1):
        now = start + n * STEP
        follow.hear(state, channels, heard, settings, now)
    return now


class Fixed:
    """A random pick the test decides: always the first, or always the last, of the pool."""

    def __init__(self, last=False):
        self.last, self.pools = last, []

    def choice(self, pool):
        self.pools.append(list(pool))
        return pool[-1] if self.last else pool[0]


# ---- the settings ----
check(follow.settings() == {"thresholdDb": -45, "settleSeconds": 0.4, "recentSeconds": 8, "holdSeconds": 4, "rest": "", "auto": True},
      "with nothing saved the settings are the defaults: -45 dB, 0.4 s loud, 8 s recent, 4 s on a camera, no rest camera, following by scene on")
check(follow.settings({"thresholdDb": -30, "settleSeconds": 1, "recentSeconds": 20, "holdSeconds": 6.5, "rest": "Wide", "auto": False})
      == {"thresholdDb": -30, "settleSeconds": 1, "recentSeconds": 20, "holdSeconds": 6.5, "rest": "Wide", "auto": False}, "saved settings are used as they are")
check(follow.settings({"auto": "yes"})["auto"] is True and follow.settings({"auto": 0})["auto"] is True, "following by scene is true or false, and anything else is the default")
junk = follow.settings({"thresholdDb": 12, "settleSeconds": -1, "recentSeconds": "8", "holdSeconds": True, "rest": 5, "other": 1})
check(junk == follow.settings(), f"a setting out of range or of the wrong kind is left at its default, and an unknown one is dropped ({junk})")
check(follow.settings({"thresholdDb": -90, "settleSeconds": 10, "recentSeconds": 120, "holdSeconds": 0})["thresholdDb"] == -90
      and follow.settings({"thresholdDb": -90.5})["thresholdDb"] == -45 and follow.settings({"holdSeconds": 120.5})["holdSeconds"] == 4,
      "the ranges are -90 to 0 dB, 0 to 10 s loud, 0 to 120 s recent and 0 to 120 s on a camera")

# ---- settle time: an input counts once it has stayed loud for the settle time ----
state = follow.fresh()
play(state, levels(usb2=-20), 100.0, 0.45)
check(follow.candidates(state, CAMERAS, SET, 100.45) == [], "an input that has been loud for less than the settle time does not count yet")
play(state, levels(usb2=-20), 100.5, 0)
check(follow.candidates(state, CAMERAS, SET, 100.5) == ["Keys"], "once it has stayed loud for the settle time, its camera has someone playing")

state = follow.fresh()
play(state, levels(usb2=-20), 100.0, 0.4)
play(state, QUIET, 100.45, 0)            # one quiet reading
play(state, levels(usb2=-20), 100.5, 0.4)
check(follow.candidates(state, CAMERAS, SET, 100.9) == [], "a pause starts the settle time again: two short bursts do not add up")
state = follow.fresh()
play(state, levels(usb2=-41), 100.0, 2)
check(follow.candidates(state, CAMERAS, SET, 102.0) == [], "a level under the playing level never counts, however long it lasts")
state = follow.fresh()
play(state, levels(usb2=-40), 200.0, 0.5)
check(follow.candidates(state, CAMERAS, SET, 200.5) == ["Keys"], "a level exactly at the playing level counts")
state = follow.fresh()
play(state, levels(usb5=-10), 100.0, 3)
check(follow.candidates(state, CAMERAS, SET, 103.0) == [], "an input with no camera picked gives no camera anyone to show")
state = follow.fresh()
play(state, levels(usb1=-20), 100.0, 0, follow.settings(dict(SET, settleSeconds=0)))
check(follow.candidates(state, CAMERAS, SET, 100.0) == ["Wide"], "with a settle time of 0 the first loud reading counts")

# ---- recent window: a stopped input still counts for a while ----
state = follow.fresh()
last = play(state, levels(usb4=-20), 100.0, 2)      # played until 102.0
play(state, QUIET, last + STEP, 9)
check(follow.candidates(state, CAMERAS, SET, last + 8) == ["Desk"], "an input that stopped still counts until the recent window has passed")
check(follow.candidates(state, CAMERAS, SET, last + 8.05) == [], "and no longer after it")
check(follow.candidates(state, CAMERAS, follow.settings(dict(SET, recentSeconds=0)), last + 0.05) == [], "with a recent window of 0 it stops counting as soon as it stops")
# The mixer tool hears on one thread and asks on another, so the asking comes a little after the last reading.
NO_RECENT = follow.settings(dict(SET, recentSeconds=0))
state = follow.fresh()
last = play(state, levels(usb4=-20), 100.0, 2, NO_RECENT)
check(follow.candidates(state, CAMERAS, NO_RECENT, last + 0.01) == ["Desk"], "with a recent window of 0, an input that is playing now counts, asked a moment after its last reading")
check(follow.propose(state, CAMERAS, "Wide", NO_RECENT, last + 0.01, Fixed()).get("camera") == "Desk", "and its camera is the one proposed")
play(state, QUIET, last + STEP, 0, NO_RECENT)
check(follow.candidates(state, CAMERAS, NO_RECENT, last + STEP + 0.01) == [], "and at the first quiet reading it no longer counts")
state = follow.fresh()
play(state, levels(usb4=-20), 100.0, 0.45, NO_RECENT)
check(follow.candidates(state, CAMERAS, NO_RECENT, 100.46) == [], "with a recent window of 0, an input still inside the settle time does not count")
# ---- readings stop: the capture stalls after a loud reading, and no quiet one ever comes ----
state = follow.fresh()
last = play(state, levels(usb4=-20), 100.0, 2, NO_RECENT)
check(follow.candidates(state, CAMERAS, NO_RECENT, last + follow.STALE - 0.05) == ["Desk"], "a reading that is a little late does not stop an input counting as playing now")
check(follow.candidates(state, CAMERAS, NO_RECENT, last + follow.STALE + 0.05) == [], "when no reading has come for the staleness limit, the last one no longer says anyone is playing now")
stalled = follow.propose(state, CAMERAS, "Desk", NO_RECENT, last + 60, Fixed())
check(stalled["action"] == "cut" and stalled["camera"] == "Wide" and stalled.get("rest") is True, f"so with the readings stopped, the rest camera is proposed and the last camera does not stay for ever ({stalled})")
state = follow.fresh()
last = play(state, levels(usb4=-20), 100.0, 2)
check(follow.candidates(state, CAMERAS, SET, last + 8) == ["Desk"] and follow.candidates(state, CAMERAS, SET, last + 8.05) == [],
      "with a recent window, an input whose readings stopped counts until the window has passed from its last reading, and no longer")
play(state, levels(usb4=-20), last + 30, 0)
check(follow.candidates(state, CAMERAS, SET, last + 30.01) == ["Desk"], "and when the readings come back with the input still loud, it counts again")
state = follow.fresh()
play(state, levels(usb1=-20, usb4=-20), 100.0, 1)
check(follow.candidates(state, CAMERAS, SET, 101.0) == ["Wide", "Desk"], "the cameras with someone playing come in the order OBS lists them")
check(follow.candidates(state, ["Desk"], SET, 101.0) == ["Desk"], "a camera OBS does not have is never one of them")

# ---- minimum hold: no cut until the camera on screen has been on for the minimum time ----
state = follow.fresh()
play(state, levels(usb2=-20), 100.0, 1)
first = follow.propose(state, CAMERAS, "", SET, 101.0, Fixed())
check(first["action"] == "cut" and first["camera"] == "Keys", f"with nothing on screen yet, the first cut is made at once ({first})")
follow.apply(state, first, SET, 101.0)
play(state, levels(usb2=-20, usb4=-20), 101.05, 3.9)
check(follow.propose(state, CAMERAS, "Keys", SET, 104.95, Fixed())["action"] == "wait", "another input plays, and before the minimum time on the camera is up nothing is proposed")
after = follow.propose(state, CAMERAS, "Keys", SET, 105.0, Fixed())
check(after["action"] == "cut" and after["camera"] == "Desk", f"once the minimum time is up, the cut is proposed ({after})")
check(follow.propose(state, CAMERAS, "Keys", follow.settings(dict(SET, holdSeconds=0)), 101.05, Fixed())["action"] == "cut", "with a minimum time of 0 a cut can follow at once")

# ---- rest camera: when nobody plays ----
state = follow.fresh()
rest = follow.propose(state, CAMERAS, "Keys", SET, 50.0, Fixed())
check(rest["action"] == "cut" and rest["camera"] == "Wide" and rest.get("rest") is True, f"with nobody playing, the rest camera is proposed ({rest})")
check(follow.propose(state, CAMERAS, "Wide", SET, 50.0, Fixed())["action"] == "wait", "and nothing is proposed while the rest camera is the one on screen")
none = follow.propose(state, CAMERAS, "Keys", follow.settings(dict(SET, rest="")), 50.0, Fixed())
check(none["action"] == "cut" and none["camera"] == "" and none.get("rest") is True, "with no rest camera set, nobody playing hides every camera")
check(follow.propose(state, CAMERAS, "", follow.settings(dict(SET, rest="")), 50.0, Fixed())["action"] == "wait", "and with every camera hidden already, nothing is proposed")
gone = follow.propose(state, CAMERAS, "Keys", follow.settings(dict(SET, rest="Balcony")), 50.0, Fixed())
check(gone["action"] == "cut" and gone["camera"] == "", "a rest camera OBS does not have is read as no rest camera")
several = follow.propose(state, CAMERAS, None, follow.settings(dict(SET, rest="")), 50.0, Fixed())
check(several["action"] == "cut" and several["camera"] == "" and several.get("rest") is True, f"with more than one camera on, no rest camera and nobody playing, hiding every camera is proposed ({several})")

# ---- people visible while nobody plays (issue #59) ----
PEOPLE = {"Keys", "Desk"}
NO_REST = follow.settings(dict(SET, rest=""))
state = follow.fresh()
state["cutAt"] = 0.0
seen = follow.propose(state, CAMERAS, "Keys", SET, 50.0, Fixed(), visible=PEOPLE)
check(seen["action"] == "cut" and seen["camera"] == "Wide" and seen.get("rest") is True, f"with a rest camera set, nobody playing shows it even with people visible elsewhere ({seen})")
check(all(follow.propose(state, CAMERAS, "Wide", SET, t, Fixed(), visible=PEOPLE)["action"] == "wait" for t in (50.0, 500.0, 5000.0)),
      "and the rest camera holds however long nobody plays: no rotating among visible people")
first = follow.propose(state, CAMERAS, "", NO_REST, 50.0, Fixed(), visible=PEOPLE)
check(first["action"] == "cut" and first["camera"] == "Keys", f"with no rest camera set, a shot with someone visible is shown ({first})")
check(all(follow.propose(state, CAMERAS, "Keys", NO_REST, t, Fixed(), visible=PEOPLE)["action"] == "wait" for t in (50.0, 500.0, 5000.0)),
      "and held while someone is still visible there, with others visible too")
left = follow.propose(state, CAMERAS, "Keys", NO_REST, 500.0, Fixed(), visible={"Desk"})
check(left["action"] == "cut" and left["camera"] == "Desk", f"once nobody is visible in the shot, a shot with someone in it is shown ({left})")
several = follow.propose(state, CAMERAS, None, SET, 50.0, Fixed())
check(several["action"] == "cut" and several["camera"] == "Wide", f"with more than one camera on and nobody playing, the rest camera is proposed, to be shown alone ({several})")
state = follow.fresh()
play(state, levels(usb2=-20), 100.0, 1)
several = follow.propose(state, CAMERAS, None, SET, 101.0, Fixed())
check(several["action"] == "cut" and several["camera"] == "Keys", f"with more than one camera on and one input playing, its camera is proposed and not a stay ({several})")
state = follow.fresh()
last = play(state, levels(usb2=-20), 100.0, 1)
follow.apply(state, {"action": "cut", "camera": "Keys"}, SET, 101.0)
play(state, QUIET, last + STEP, 9)
check(follow.propose(state, CAMERAS, "Keys", SET, last + 8, Fixed())["action"] == "stay", "while the one input still counts as recent, its camera stays")
back = follow.propose(state, CAMERAS, "Keys", SET, last + 8.05, Fixed())
check(back["action"] == "cut" and back["camera"] == "Wide" and back.get("rest") is True, "when the recent window has passed with nobody playing, the rest camera is proposed")
follow.apply(state, back, SET, last + 8.05)
check(state["cuts"][-1] == {"camera": "Wide", "at": last + 8.05} and state["cutAt"] == last + 8.05, "going to the rest camera is a cut like any other: it is listed and starts the minimum time")

# ---- random pick: among the cameras with an active or recently active input, other than the one on screen ----
state = follow.fresh()
play(state, levels(usb1=-20, usb2=-20, usb4=-20), 100.0, 1)
rng, picked = random.Random(47), []
for n in range(200):
    proposal = follow.propose(state, CAMERAS, "Wide", SET, 101.0, rng)
    picked.append((proposal["action"], proposal["camera"]))
check(set(picked) == {("cut", "Keys"), ("cut", "Desk")}, f"the pick is one of the other cameras with someone playing, never the one on screen ({sorted(set(picked))})")
check(60 <= picked.count(("cut", "Keys")) <= 140, f"and both are picked: Keys {picked.count(('cut', 'Keys'))} times in 200")
pool = Fixed()
follow.propose(state, CAMERAS, "Wide", SET, 101.0, pool)
check(pool.pools == [["Keys", "Desk"]], f"the pick is made among exactly those cameras ({pool.pools})")
state = follow.fresh()
last = play(state, levels(usb4=-20), 100.0, 1)        # Desk played and stopped
play(state, levels(usb2=-20), last + STEP, 1)        # Keys is playing now
pool = Fixed()
follow.propose(state, CAMERAS, "Wide", SET, last + 1.05, pool)
check(pool.pools == [["Keys", "Desk"]], "a camera whose input stopped within the recent window is in the pick with the ones playing now")
state = follow.fresh()
play(state, levels(usb2=-20), 100.0, 1)
alone = follow.propose(state, CAMERAS, "Keys", SET, 101.0, Fixed())
check(alone["action"] == "stay" and alone["camera"] == "" and alone["active"] == ["Keys"], f"when the only camera with someone playing is on screen, the proposal is to stay ({alone})")
check(follow.propose(state, CAMERAS, "Wide", SET, 101.0, Fixed())["active"] == ["Keys"], "a proposal names the cameras with someone playing")

# ---- the model: it is told what is going on, and may pick any camera ----
state = follow.fresh()
play(state, levels(usb1=-18.4, usb2=-20, usb3=-25), 100.0, 3)
follow.apply(state, {"action": "cut", "camera": "Desk"}, SET, 90.0)
follow.apply(state, {"action": "cut", "camera": "Wide"}, SET, 97.0)
proposal = follow.propose(state, CAMERAS, "Wide", SET, 103.0, Fixed())
shows = {"Wide": "the whole room", "Keys": "close on the keys"}
brief = follow.brief(state, CHANNELS, levels(usb1=-18.4, usb2=-20, usb3=-25, usb5=-70), CAMERAS, shows, "Wide", SET, 103.0, proposal)
check(brief["on_screen"] == "Wide" and brief["seconds_on_screen"] == 6 and brief["suggested"] == "Keys", f"the model is told the camera on screen, for how long, and the random suggestion ({brief})")
check(brief["cameras"] == [{"camera": "Wide", "shows": "the whole room", "someone_active_there": True},
                           {"camera": "Keys", "shows": "close on the keys", "someone_active_there": True},
                           {"camera": "Desk", "shows": "not described", "someone_active_there": False}],
      "it is told every camera, what each shows, and whether anyone is active there")
check(brief["inputs"] == [{"input": "Vocal", "where": "centre, standing", "camera": "Wide", "level_db": -18, "playing": True, "seconds_playing": 3},
                          {"input": "Keys", "where": "left, at the keys", "camera": "Keys", "level_db": -20, "playing": True, "seconds_playing": 3},
                          {"input": "Guitar", "where": "right, seated", "camera": "Desk", "level_db": -120, "playing": False}],
      f"it is told each named input once, the left and right of a pair as one: name, where, camera, level, playing and for how long; a quiet input with no camera is left out ({brief['inputs']})")
check(brief["recent_cuts"] == [{"camera": "Desk", "seconds_ago": 13}, {"camera": "Wide", "seconds_ago": 6}], "and the last cuts, with how long ago each was")
stopped = follow.fresh()
last = play(stopped, levels(usb4=-20), 100.0, 1)
play(stopped, levels(usb5=-20), last + STEP, 2)
told = follow.brief(stopped, CHANNELS, levels(usb5=-20), CAMERAS, {}, "", SET, last + 2.05, {"action": "stay", "camera": "", "active": ["Desk"]})
check(told["inputs"] == [{"input": "Vocal", "where": "centre, standing", "camera": "Wide", "level_db": -120, "playing": False},
                         {"input": "Keys", "where": "left, at the keys", "camera": "Keys", "level_db": -120, "playing": False},
                         {"input": "Guitar", "where": "right, seated", "camera": "Desk", "level_db": -120, "playing": False, "seconds_since_played": 2},
                         {"input": "Click", "camera": "none", "level_db": -20, "playing": True, "seconds_playing": 2}]
      and told["on_screen"] == "none" and told["suggested"] == "stay",
      f"an input that stopped says how long ago, an input with no camera is listed while it is loud, and no suggestion reads as stay ({told})")
messages = follow.messages(brief, "Stay wide during prayer.")
check(len(messages) == 2 and messages[0]["role"] == "system" and "Stay wide during prayer." in messages[0]["content"] and messages[1]["role"] == "user"
      and json.dumps(brief) in messages[1]["content"] and '"cut"' in messages[1]["content"] and '"camera"' in messages[1]["content"],
      "the model is sent the streamer's instruction and everything above, and asked for cut or stay and a camera")

# ---- model answer ----
check(follow.parse_answer('{"cut": true, "camera": "Desk", "why": "guitar solo"}') == {"cut": True, "camera": "Desk", "why": "guitar solo"}, "an answer that is one line of JSON is read")
check(follow.parse_answer('Sure. {"cut": false, "camera": "Wide"} That is my answer.') == {"cut": False, "camera": "Wide"}, "JSON with words around it is read")
check([follow.parse_answer(text) for text in ("", "stay", "{not json}", "[1, 2]", '"Desk"', "}{", None)] == [None] * 7, "an answer with no JSON object in it is no answer")
answered = follow.decide(proposal, CAMERAS, "Wide", {"cut": True, "camera": "Desk", "why": "wide  shot\nis stale"})
check(answered == {"action": "cut", "camera": "Desk", "why": "The model chose it: wide shot is stale"},
      f"the model may choose any camera, one with nobody playing included, and the suggestion is not used ({answered})")
# ---- model answer without a true or false for cut: it cannot be read, so the random pick goes ahead ----
for label, bad in (("no cut", {"camera": "Desk", "why": "guitar solo"}), ("cut as the text false", {"cut": "false", "camera": "Desk"}), ("cut as the text true", {"cut": "true", "camera": "Desk"}),
                   ("cut as 1", {"cut": 1, "camera": "Desk"}), ("cut as 0", {"cut": 0, "camera": "Desk"}), ("cut as null", {"cut": None, "camera": "Desk"})):
    unread = follow.decide(proposal, CAMERAS, "Wide", bad)
    check(unread == follow.decide(proposal, CAMERAS, "Wide", None) and unread["camera"] == "Keys",
          f"an answer with {label} is not cut to its camera: it is taken as no answer, and the random pick goes ahead ({unread})")
    check(follow.parse_answer(json.dumps(bad)) is None, f"and reading an answer with {label} gives no answer")
check(follow.decide(alone, CAMERAS, "Keys", {"cut": "false", "camera": "Desk"}) == follow.decide(alone, CAMERAS, "Keys", None), "with no other camera to pick, such an answer leaves the camera as it is")
long_why = follow.decide(proposal, CAMERAS, "Wide", {"cut": True, "camera": "Keys", "why": "x" * 500})
check(len(long_why["why"]) <= 120 and follow.decide(proposal, CAMERAS, "Wide", {"cut": True, "camera": "Keys", "why": ["a"]})["why"] == "The model chose it.",
      "the model's reason is cut short, and a reason that is not text is left out")

# ---- model timeout: no answer in time means the random pick goes ahead ----
late = follow.decide(proposal, CAMERAS, "Wide", None)
check(late["action"] == "cut" and late["camera"] == "Keys" and "did not answer" in late["why"], f"with no answer in time the random pick goes ahead ({late})")
nothing = follow.decide(alone, CAMERAS, "Keys", None)
check(nothing["action"] == "stay" and "did not answer" in nothing["why"], "with no answer and no other camera to pick, the camera stays")

# ---- model naming a camera that does not exist ----
missing = follow.decide(proposal, CAMERAS, "Wide", {"cut": True, "camera": "Balcony", "why": "better angle"})
check(missing["action"] == "stay" and "not one of the cameras" in missing["why"], f"a camera that does not exist is not cut to: the camera stays ({missing})")
check(all(follow.decide(proposal, CAMERAS, "Wide", {"cut": True, "camera": bad})["action"] == "stay" for bad in (None, 5, "", ["Keys"], "keys")),
      "and so does a camera that is missing, not text, or spelled another way")

# ---- stay ----
stay = follow.decide(proposal, CAMERAS, "Wide", {"cut": False, "camera": "Keys", "why": "still singing"})
check(stay == {"action": "stay", "why": "The model said stay: still singing"}, f"the model can say stay, and the suggestion is not cut to ({stay})")
check(follow.decide(proposal, CAMERAS, "Wide", {"cut": True, "camera": "Wide"})["action"] == "stay", "naming the camera already on screen is a stay")
state = follow.fresh()
play(state, levels(usb1=-20, usb2=-20), 100.0, 1)
follow.apply(state, {"action": "cut", "camera": "Wide"}, SET, 90.0)
follow.apply(state, stay, SET, 101.0)
check(state["cutAt"] == 90.0 and follow.propose(state, CAMERAS, "Wide", SET, 104.95, Fixed())["action"] == "wait"
      and follow.propose(state, CAMERAS, "Wide", SET, 105.0, Fixed())["action"] == "cut",
      "after a stay the model is not asked again until the minimum time has passed, and the camera's own time is not started again")

# ---- a camera sending only black: never cut to, its stand-in in its place ----
DESKS = ["Wide", "Mac Desk", "Phone Desk"]   # two Desk View cameras that stand in for each other
SWAP = {"Mac Desk": "Phone Desk", "Phone Desk": "Mac Desk"}
DESK_CHANNELS = [{"usb": 1, "name": "Vox", "where": "", "camera": "Mac Desk"}]
REST_DESK = follow.settings(dict(SET, rest="Phone Desk"))
state = follow.fresh()
play(state, levels(usb1=-20), 100.0, 1, channels=DESK_CHANNELS)
check(follow.propose(state, DESKS, "Wide", SET, 101.0, Fixed())["camera"] == "Mac Desk", "with every camera sending a picture, the vocal's camera is cut to")
swapped = follow.propose(state, DESKS, "Wide", SET, 101.0, Fixed(), dark={"Mac Desk"}, stand_ins=SWAP)
check(swapped["action"] == "cut" and swapped["camera"] == "Phone Desk", f"with that camera sending only black, its stand-in is cut to in its place ({swapped})")
out = follow.propose(state, DESKS, "Wide", SET, 101.0, Fixed(), dark={"Mac Desk"})
check(out["action"] != "cut" or out["camera"] != "Mac Desk", f"with no stand-in, a black camera is never cut to ({out})")
both = follow.propose(state, DESKS, "Wide", SET, 101.0, Fixed(), dark={"Mac Desk", "Phone Desk"}, stand_ins=SWAP)
check(both.get("camera") not in ("Mac Desk", "Phone Desk"), f"with the stand-in black too, neither is cut to ({both})")
check(follow.propose(state, DESKS, "Phone Desk", SET, 101.0, Fixed(), dark={"Mac Desk"}, stand_ins=SWAP)["action"] == "stay",
      "with the stand-in already on screen for the only camera with someone playing, it stays")
state = follow.fresh()
quiet_rest = follow.propose(state, DESKS, "Wide", REST_DESK, 50.0, Fixed(), dark={"Phone Desk"}, stand_ins=SWAP)
check(quiet_rest["camera"] == "Mac Desk" and "sends only black" in quiet_rest["why"], f"a black rest camera gives way to its stand-in, and says so ({quiet_rest})")
quiet_rest = follow.propose(state, DESKS, "Mac Desk", REST_DESK, 50.0, Fixed(), dark={"Phone Desk"})
check(quiet_rest["action"] == "cut" and quiet_rest["camera"] == "Wide", f"and with no stand-in, to the first camera with a picture ({quiet_rest})")
check(follow.propose(state, DESKS, "Wide", REST_DESK, 50.0, Fixed(), dark=set(DESKS))["camera"] == "",
      "with every camera black, no camera is proposed")
state = follow.fresh()
follow.apply(state, {"action": "cut", "camera": "Phone Desk"}, SET, 100.0)
away = follow.propose(state, DESKS, "Phone Desk", REST_DESK, 100.5, Fixed(), dark={"Phone Desk"})
check(away["action"] == "cut" and away["camera"] == "Wide", f"a camera that goes black on screen is cut away from at once, whatever the minimum time ({away})")
check(follow.propose(state, DESKS, "Phone Desk", REST_DESK, 100.5, Fixed())["action"] == "wait", "while one with a picture waits out the minimum time as before")
check(follow.usable(DESKS, {"Mac Desk"}, {"Mac Desk": "Balcony"}) == {"Wide": "Wide", "Phone Desk": "Phone Desk"}, "a stand-in OBS does not have stands in for nothing")

# ---- what a cut leaves behind ----
state = follow.fresh()
for n in range(8):
    follow.apply(state, {"action": "cut", "camera": CAMERAS[n % 3]}, SET, 10.0 * n)
check(len(state["cuts"]) == 6 and state["cuts"][-1] == {"camera": "Keys", "at": 70.0} and state["cutAt"] == 70.0, "the last six cuts are kept")
follow.apply(state, {"action": "cut", "camera": "", "rest": True}, SET, 80.0)
check(len(state["cuts"]) == 6 and state["cuts"][-1]["camera"] == "Keys" and state["cutAt"] == 80.0, "hiding every camera starts the minimum time and is not listed as a cut to a camera")
before = json.dumps(state, sort_keys=True)
follow.apply(state, {"action": "wait"}, SET, 90.0)
check(json.dumps(state, sort_keys=True) == before, "waiting changes nothing")

print()
print(f"{len(failures)} failed" if failures else "All follow checks passed")
sys.exit(1 if failures else 0)
