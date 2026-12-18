#!/usr/bin/env python3
"""Chooses which camera the Worship scene shows, from who is playing.

This is the choosing only, and tools/mixer.py is the one that uses it. Nothing here listens to a
mixer, talks to OBS, asks a model, reads a clock or picks at random by itself: the caller passes
the levels, the time in seconds, and the thing that picks (anything with choice(), as
random.Random has). So every rule below can be checked without waiting; tools/test_follow.py does.

The rules:
- An input is playing once its level has stayed at or above the playing level for the settle
  time. A pause starts the settle time again.
- A camera has someone active while an input that picked it is playing, and for the recent window
  after that input stops. If the readings stop coming, the last one counts as playing for one
  second and no longer.
- Nothing is proposed until the camera on screen has been on for the minimum time.
- With nobody active, show the rest camera. With no rest camera set, show a camera with a
  visible person and hold it while someone is still visible there; with nobody visible either,
  hide every camera.
- A camera sending only black (dark, from the caller's screenshots) is never cut to. Its stand-in
  is shown in its place when the stand-in has a picture; otherwise it is left out. A dark rest
  camera with no stand-in gives way to the first camera with a picture. With a dark camera on
  screen, the minimum time does not hold: it is cut away from at once.
- Otherwise one camera is picked at random among those with someone active, other than the one
  on screen. If the only one is on screen, the proposal is to stay.
- A model, when one is used, is told all of this and answers cut or stay and a camera. It may
  name any camera. A camera that does not exist, or the one on screen, is a stay. No answer in
  time, or one that cannot be read, means the random pick goes ahead. An answer whose "cut" is
  not true or false cannot be read.

The state is one dict, made by fresh() and changed by hear() and apply():
  above   input number -> when it last went above the playing level and has stayed there
  heard   input number -> when it was last above the playing level
  active  camera -> when an input that picked it was last playing
  playing the cameras with an input playing at the last reading
  at      when the last reading was taken, or None
  cuts    the last cuts to a camera, [{"camera", "at"}]
  cutAt   when the screen last changed, or None
  askAt   no proposal before this time (set by a stay)
"""
import json
import re

DEFAULTS = {"thresholdDb": -45, "settleSeconds": 0.4, "recentSeconds": 8, "holdSeconds": 4, "rest": "", "auto": True}
# auto: following goes on by itself while a scene that holds the camera scene is on Program, and off when none is (tools/spine.py).
LIMITS = {"thresholdDb": (-90, 0), "settleSeconds": (0, 10), "recentSeconds": (0, 120), "holdSeconds": (0, 120)}
SILENT = -120   # the level, in dB, of an input with no signal
STALE = 1.0     # seconds after which a reading no longer says who is playing now; readings come every 50 ms or so
CUTS_KEPT = 6
WHY_MOST = 80   # letters of the model's reason that are kept
PAIR_SIDE = re.compile(r"\s+[LR]$")   # "Keys L" and "Keys R" are one input, "Keys"


def number(value):
    """True for a whole or decimal number. True and False are not numbers here."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and abs(value) != float("inf")


def setting(name, value):
    """True when this value may be saved under this name."""
    if name == "rest":
        return isinstance(value, str) and len(value) <= 200
    if name == "auto":
        return isinstance(value, bool)
    return name in LIMITS and number(value) and LIMITS[name][0] <= value <= LIMITS[name][1]


def settings(saved=None):
    """The follow settings: the saved ones that are in range, and the default for every other."""
    saved = saved if isinstance(saved, dict) else {}
    return {name: saved[name] if name in saved and setting(name, saved[name]) else default for name, default in DEFAULTS.items()}


def fresh():
    """The state with nothing heard and no cut made, as when the mixer tool starts."""
    return {"above": {}, "heard": {}, "active": {}, "playing": [], "at": None, "cuts": [], "cutAt": None, "askAt": 0.0}


def hear(state, channels, levels, settings, now):
    """Take one reading of every input's level, in dB. levels[0] is input 1. channels is the
    streamer's list, [{"usb", "name", "where", "camera"}]; an input not in it has no camera."""
    camera = {c["usb"]: c.get("camera") for c in channels}
    state["playing"], state["at"] = [], now
    for n, db in enumerate(levels):
        usb = n + 1
        if db >= settings["thresholdDb"]:
            state["heard"][usb] = now
            since = state["above"].setdefault(usb, now)
            if camera.get(usb) and now - since >= settings["settleSeconds"]:
                state["active"][camera[usb]] = now
                if camera[usb] not in state["playing"]:
                    state["playing"].append(camera[usb])
        else:
            state["above"].pop(usb, None)


def candidates(state, cameras, settings, now):
    """The cameras with an active or recently active input, in the order OBS lists them. An input
    playing at the last reading counts whatever the recent window is: the window is for an input
    that has stopped. A last reading older than STALE says nothing about now, as when the capture
    has stalled, and then only the recent window counts."""
    live = state["at"] is not None and now - state["at"] <= STALE
    return [c for c in cameras if (live and c in state["playing"]) or (c in state["active"] and now - state["active"][c] <= settings["recentSeconds"])]


def usable(cameras, dark, stand_ins):
    """camera -> the camera to show for it: itself when it has a picture, and its stand-in when it
    sends only black and the stand-in has a picture. A dark camera with neither is not listed."""
    found = {}
    for camera in cameras:
        if camera not in dark:
            found[camera] = camera
        elif stand_ins.get(camera) in cameras and stand_ins[camera] not in dark:
            found[camera] = stand_ins[camera]
    return found


def propose(state, cameras, showing, settings, now, rng, *, visible=(), dark=(), stand_ins=None):
    """What to do now, before any model is asked. showing is the camera on screen, "" for none,
    and None when more than one is on: that is never left as it is, so the proposal is a cut.

    {"action": "wait"}: do nothing, and ask no model.
    {"action": "cut", "camera", "rest": True, "why"}: nobody is active or visible; show the rest camera ("" hides them all).
    {"action": "cut", "camera", "why"}: with no rest camera set, a camera with a visible person during a quiet moment.
    {"action": "cut", "camera", "active", "why"}: the random pick.
    {"action": "stay", "camera": "", "active", "why"}: the only camera with someone active is on screen.
    A proposal with "active" in it is one a model may be asked about.
    dark: the cameras sending only black. stand_ins: camera -> the camera shown in its place when it does."""
    dark = set(dark) & set(cameras)
    use = usable(cameras, dark, stand_ins or {})
    blank = showing in dark   # black is on screen: no minimum time holds it there
    if not blank and state["cutAt"] is not None and now - state["cutAt"] < settings["holdSeconds"]:
        return {"action": "wait"}
    if not blank and now < state["askAt"]:
        return {"action": "wait"}
    active = list(dict.fromkeys(use[c] for c in candidates(state, cameras, settings, now) if c in use))
    if not active:
        wanted = settings["rest"] if settings["rest"] in cameras else ""
        occupied = [] if wanted else list(dict.fromkeys(c for c in cameras if c in visible and c not in dark))
        if occupied:
            if showing in occupied:
                return {"action": "wait"}
            return {"action": "cut", "camera": occupied[0], "why": "Nobody is playing and no rest camera is set, so a shot with someone in it is on."}
        rest = (use.get(wanted) or next((c for c in cameras if c not in dark), "")) if wanted else ""
        if showing == rest:
            return {"action": "wait"}
        if rest == wanted:
            why = "Nobody is playing, so the rest camera is on." if rest else "Nobody is playing, so no camera is on."
        elif rest:
            why = f"Nobody is playing, and the rest camera {wanted} sends only black, so {rest} is on."
        else:
            why = "Nobody is playing, and every camera sends only black, so no camera is on."
        return {"action": "cut", "camera": rest, "rest": True, "why": why}
    pool = [c for c in active if c != showing]
    if not pool:
        return {"action": "stay", "camera": "", "active": active, "why": "The only camera with someone playing is on screen."}
    count = len(active)
    return {"action": "cut", "camera": rng.choice(pool), "active": active, "why": f"Picked at random among {count} camera{'' if count == 1 else 's'} with someone playing."}


def brief(state, channels, levels, cameras, shows, showing, settings, now, proposal):
    """What a model is told: numbers and the streamer's own words, never the picture or the sound.
    Each named input is listed once, the left and right of a pair as one. An input with no camera
    is listed only while it is loud. shows is camera -> the streamer's line for what it shows."""
    inputs = {}
    for channel in channels:
        usb, name = channel["usb"], channel.get("name") or ""
        db = levels[usb - 1] if 0 < usb <= len(levels) else SILENT
        if not name or (not channel.get("camera") and db < settings["thresholdDb"]):
            continue
        name = PAIR_SIDE.sub("", name)
        entry = inputs.setdefault(name, {"input": name, "where": channel.get("where") or "", "camera": channel.get("camera") or "none", "level_db": SILENT, "playing": False})
        entry["level_db"] = max(entry["level_db"], int(round(db)))
        since, last = state["above"].get(usb), state["heard"].get(usb)
        if since is not None and now - since >= settings["settleSeconds"]:
            entry["playing"] = True
            entry["seconds_playing"] = max(entry.get("seconds_playing", 0), int(round(now - since)))
        elif last is not None:
            entry["seconds_since_played"] = min(entry.get("seconds_since_played", 10 ** 9), int(round(now - last)))
    listed = []
    for entry in inputs.values():
        if entry["playing"]:
            entry.pop("seconds_since_played", None)
        if not entry["where"]:
            del entry["where"]
        listed.append(entry)
    active = proposal.get("active", [])
    return {
        "on_screen": showing or "none",
        "seconds_on_screen": int(round(now - state["cutAt"])) if state["cutAt"] is not None else 0,
        "cameras": [{"camera": c, "shows": shows.get(c) or "not described", "someone_active_there": c in active} for c in cameras],
        "inputs": listed,
        "recent_cuts": [{"camera": cut["camera"], "seconds_ago": int(round(now - cut["at"]))} for cut in state["cuts"]],
        "suggested": proposal.get("camera") or "stay",
    }


def messages(told, instruction):
    """The two messages a model is sent: the streamer's instruction, then what brief() made."""
    return [
        {"role": "system", "content": "You direct camera cuts for a live worship music stream. " + instruction + " Reply with one line of JSON only."},
        {"role": "user", "content": json.dumps(told) + "\nYou know only what is listed: which inputs are playing, where each one is, and what each camera shows. "
                                    'Answer {"cut": true or false, "camera": "<one of the cameras>", "why": "<8 words at most>"}'},
    ]


def parse_answer(text):
    """The JSON object in a model's answer, or None when it holds none, or one whose "cut" is not true or false."""
    if not isinstance(text, str) or "{" not in text or "}" not in text:
        return None
    try:
        found = json.loads(text[text.index("{"):text.rindex("}") + 1])
    except (ValueError, RecursionError):
        return None
    return found if isinstance(found, dict) and isinstance(found.get("cut"), bool) else None


def decide(proposal, cameras, showing, answer):
    """What to do once a model has been asked about a proposal. answer is parse_answer()'s dict,
    or None when the model gave no answer in time or none that could be read. An answer whose
    "cut" is not true or false is read as None too.
    Returns {"action": "cut", "camera", "why"} or {"action": "stay", "why"}."""
    if not isinstance(answer, dict) or not isinstance(answer.get("cut"), bool):
        if proposal.get("camera"):
            return {"action": "cut", "camera": proposal["camera"], "why": "The model did not answer in time, so the camera was picked at random."}
        return {"action": "stay", "why": "The model did not answer in time, and no other camera has anyone playing."}
    why = answer.get("why")
    why = " ".join(why.split())[:WHY_MOST] if isinstance(why, str) else ""
    camera = answer.get("camera")
    if not answer["cut"]:
        return {"action": "stay", "why": "The model said stay" + (": " + why if why else ".")}
    if not isinstance(camera, str) or camera not in cameras:
        return {"action": "stay", "why": "The model named a camera that is not one of the cameras, so the camera stayed."}
    if camera == showing:
        return {"action": "stay", "why": "The model chose the camera that is already on screen."}
    return {"action": "cut", "camera": camera, "why": "The model chose it" + (": " + why if why else ".")}


def apply(state, decision, settings, now):
    """Note what was done. A cut starts the minimum time, and a cut to a camera is listed. A stay
    puts the next proposal off by the minimum time, so a model is not asked over and over."""
    if decision["action"] == "cut":
        state["cutAt"] = now
        if decision.get("camera"):
            state["cuts"] = (state["cuts"] + [{"camera": decision["camera"], "at": now}])[-CUTS_KEPT:]
    elif decision["action"] == "stay":
        state["askAt"] = now + settings["holdSeconds"]
