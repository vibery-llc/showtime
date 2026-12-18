#!/usr/bin/env python3
"""Checks the call names (tools/calls.py) and the decision model's options and answers
(tools/decide.py). Asks no model and no OBS. Exits 1 on any failure.

Run: python3 tools/test_decide.py
"""
import sys
import tempfile
from pathlib import Path

import calls
import decide

failures = []


def check(ok, message):
    print(("ok    " if ok else "FAIL  ") + message)
    if not ok:
        failures.append(message)


check(calls.derived("Cam 2 - Pulpit (PTZ)", "camera") == "Pulpit", "a camera's code, number and symbols are dropped when it has a word of its own")
check(calls.derived("Cam 1", "camera") == "Camera One", "a camera named only by a number is called Camera and the number")
check(calls.derived("Watch / Discuss", "scene") == "Watch Discuss", "a slash is dropped")
check(calls.derived("LT: Host", "scene") == "Host", "the lower-third code is dropped")

listed = calls.sheet(["Starting Soon", "Worship", "Watch / Discuss"], ["Cam 1", "Cam 2", "Wide"],
                     {"Cam 1": {"call": "Wide", "say": []}, "Starting Soon": {"call": "Holding", "say": ["countdown"]}})
by = {e["name"]: e for e in listed}
check(by["Starting Soon"]["call"] == "Holding" and by["Starting Soon"]["set"], "a call name in the file wins over the derived one")
check(by["Cam 2"]["call"] == "Camera Two" and not by["Cam 2"]["set"], "a name with no entry gets a derived call")
problems = calls.check(listed)
check(any("same word" in p["problem"] and p["name"] == "Wide" for p in problems), "two calls that start with the same word are named")
check(any("same word" in p["problem"] for p in problems if p["name"] == "Cam 2") is False, "Camera Two alone is not a clash")
bad = calls.check([{"name": "x", "call": "Cam 2!"}, {"name": "y", "call": "Amen"}])
check(len(bad) == 2, "a symbol or digit, and a word the service says all the time, are named")
check(calls.soundex("Pulpit") == calls.soundex("Pullpit"), "soundex hears Pullpit as Pulpit")

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "calls.json"
    check(calls.load(path) == {}, "no calls file is no entries")
    calls.save(path, calls.clean({"calls": {"Cam 2": {"call": " Pulpit ", "say": ["pastor cam", 3]}}}))
    check(calls.load(path) == {"Cam 2": {"call": "Pulpit", "say": ["pastor cam"]}}, "a saved file reads back trimmed, with only words in say")
    check(sorted(p.name for p in Path(tmp).iterdir()) == ["calls.json"], "a save leaves no temporary file beside it")
    path.write_text("{", encoding="utf-8")
    try:
        calls.load(path)
        check(False, "a broken calls file is refused")
    except ValueError:
        check(True, "a broken calls file is refused with a sentence")

view = {
    "current": {"itemId": "worship", "title": "Worship", "leftSeconds": 30},
    "next": {"itemId": "prayer", "title": "Prayer", "viewersSee": "you, full screen"},
    "parts": [{"itemId": "worship", "title": "Worship", "state": "current"}, {"itemId": "prayer", "title": "Prayer", "state": "waiting"},
              {"itemId": "sermon", "title": "Sermon", "state": "waiting"}],
    "obs": {"live": "Worship"},
}
sheet = [{"kind": "scene", "name": "Worship", "call": "Worship"}, {"kind": "scene", "name": "Host", "call": "Host"},
         {"kind": "camera", "name": "Cam 1", "call": "Wide", "shows": "the room"}, {"kind": "camera", "name": "Cam 2", "call": "Pulpit", "shows": ""}]
options = decide.options(view, sheet, "Cam 1")
ids = [o["id"] for o in options]
check(ids == ["next", "jump:sermon", "scene:host", "camera:pulpit"], f"the options leave out what is already up: {ids}")
told = decide.messages(view, sheet, "Cam 1", ["Let's pray"], options)[1]["content"]
check('"onAir": "Worship"' in told and '"cameraUp": "Wide"' in told and "Let's pray" in told, "the model is told what is up by call name, and what was said")
picked = decide.parse('Sure: {"take": "next", "confidence": 0.9, "why": "prayer cue"}', options)
check(picked and picked["action"] == "rundown.next" and picked["key"] == "rundown.next:prayer" and picked["weight"] == 0.9, "an answer naming an option becomes a suggestion")
check(decide.parse('{"take": "none", "confidence": 1}', options) is None, "none is no suggestion")
check(decide.parse('{"take": "scene:fireworks"}', options) is None, "an option not on the list is dropped")
check(decide.parse("no json here", options) is None, "an answer with no JSON is dropped")
check(decide.parse('{"take": "camera:pulpit", "confidence": "high"}', options)["weight"] == 0.5, "a confidence that is not a number counts as 0.5")

print("\n" + ("All decide checks passed" if not failures else f"{len(failures)} failed"))
sys.exit(1 if failures else 0)
