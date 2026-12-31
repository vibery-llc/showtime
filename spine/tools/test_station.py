#!/usr/bin/env python3
"""Checks for tools/station.py: the mode every station shares, the before-going-live list, the
service order's now and next with the presenter item that goes with it, and the Status station's
two lists. Run: python3 tools/test_station.py"""
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import station

failures = []


def check(name, got, want):
    if got != want:
        failures.append(f"FAIL {name}: got {got!r}, want {want!r}")


def raises(name, run, kind=station.StationError):
    try:
        run()
    except kind:
        return
    failures.append(f"FAIL {name}: no {kind.__name__}")


class Clock:
    def __init__(self, at):
        self.at = at

    def __call__(self):
        return self.at


HEALTHY = {"state": "ok", "problems": [], "obs": {"connected": True, "live": "Host"},
           "output": {"streaming": False, "streamSeconds": 0, "recording": True, "recordSeconds": 125},
           "follow": {"on": True, "cameras": [{"name": "Wide", "picture": "picture"}, {"name": "Keys", "picture": "black"}], "mixer": {"state": "listening"}},
           "show": {"title": "Sunday"}, "checkedAt": "2026-12-20T10:00:00-0800"}
RUN = {"run": {"started": True, "over": False, "index": 1, "count": 3, "old": None},
       "current": {"itemId": "song1", "title": "Amazing Grace", "number": 2},
       "next": {"itemId": "talk", "title": "Welcome and announcements"}}
PRESENTER = {"service": {"items": [{"id": "aaa", "title": "Countdown"}, {"id": "bbb", "title": "Amazing Grace (My Chains Are Gone)"},
                                   {"id": "ccc", "title": "Announcements"}]},
             "live": {"showing": False, "black": False}, "midi": {"available": True, "sent": []},
             "settings": {"midi": {"output": "Lights"}}, "planningCenter": False}


def main():
    folder = Path(tempfile.mkdtemp())
    clock = Clock(time.mktime((2026, 12, 20, 9, 0, 0, 0, 0, -1)))
    made = station.Station(folder / "station.json", clock=clock)

    # The mode: OBS control is independent of streaming, and only two modes exist.
    check("direct OBS control by default", made.brief()["mode"], "live")
    made.change({"command": "mode", "mode": "rehearsal"})
    check("practice is opt-in", made.brief()["mode"], "rehearsal")
    made.change({"command": "mode", "mode": "live"})
    check("restores OBS control", made.brief()["mode"], "live")
    check("live since", made.brief()["modeAt"], clock.at)
    raises("no third mode", lambda: made.change({"command": "mode", "mode": "on air"}))
    raises("no such command", lambda: made.change({"command": "explode"}))
    raises("not an object", lambda: made.change(["mode"]))
    check("restart defaults to OBS control", station.Station(folder / "station.json", clock=clock).brief()["mode"], "live")

    # The list: ticked by hand, kept across a restart, cleared the next day.
    check("nothing ticked", [c["done"] for c in made.checklist()], [False] * len(station.CHECKS))
    made.change({"command": "check", "id": "recording", "done": True})
    check("ticked", [c["id"] for c in made.checklist() if c["done"]], ["recording"])
    raises("unknown check", lambda: made.change({"command": "check", "id": "nope", "done": True}))
    raises("done must be yes or no", lambda: made.change({"command": "check", "id": "recording", "done": "yes"}))
    again = station.Station(folder / "station.json", clock=clock)
    check("kept across a restart", [c["id"] for c in again.checklist() if c["done"]], ["recording"])
    made.change({"command": "check", "id": "recording", "done": False})
    check("unticked", [c["id"] for c in made.checklist() if c["done"]], [])
    made.change({"command": "check", "id": "backup", "done": True})
    clock.at += 24 * 3600
    check("a new day starts clear", [c["id"] for c in made.checklist() if c["done"]], [])
    clock.at -= 24 * 3600

    # Matching a service item to the presenter's item.
    items = PRESENTER["service"]["items"]
    check("same words, brackets left out", station.matching_item(items, "amazing grace"), "bbb")
    check("one title holds the other", station.matching_item(items, "Welcome and Announcements"), "ccc")
    check("no match", station.matching_item(items, "Sermon"), None)
    check("short words are not matched inside others", station.matching_item([{"id": "x", "title": "Go"}], "Go Tell It"), None)
    check("no title", station.matching_item(items, ""), None)

    # The service order's now and next, for the top bar.
    service = made.service(RUN, PRESENTER)
    check("now", (service["now"]["title"], service["now"]["number"], service["now"]["presenterItem"]), ("Amazing Grace", 2, "bbb"))
    check("next", (service["next"]["title"], service["next"]["presenterItem"]), ("Welcome and announcements", "ccc"))
    check("count", service["count"], 3)
    check("no run", made.service(None, None), {"now": None, "next": None, "count": 0, "started": False, "over": False, "old": False})

    # Needs a person: nothing while all is well.
    check("healthy needs nothing", made.needs(HEALTHY, RUN, PRESENTER), [])
    sick = dict(HEALTHY, problems=["No picture, only black, from Keys. Check that the camera is connected and awake."])
    check("a health problem needs a person", [(n["id"], n["level"]) for n in made.needs(sick, RUN, PRESENTER)], [("health", "warn")])
    down = dict(HEALTHY, problems=["OBS is not answering. Open OBS."], obs={"connected": False})
    check("OBS down is a fault", made.needs(down, RUN, PRESENTER)[0]["level"], "fault")

    # A stream nobody has watched needs a person, until someone says they watched it.
    streaming = dict(HEALTHY, output={"streaming": True, "streamSeconds": 600, "recording": True, "recordSeconds": 600})
    check("unwatched stream", [n["id"] for n in made.needs(streaming, RUN, PRESENTER)], ["stream-unconfirmed"])
    check("unwatched has an action", made.needs(streaming, RUN, PRESENTER)[0]["action"], "watched")
    made.change({"command": "watched"})
    check("watched", made.needs(streaming, RUN, PRESENTER), [])
    check("watched in the view", made.view(streaming, RUN, PRESENTER)["stream"]["watched"], True)
    clock.at += 60
    restarted = dict(streaming, output=dict(streaming["output"], streamSeconds=30))   # a new stream, started after the look
    check("a new stream needs a new look", [n["id"] for n in made.needs(restarted, RUN, PRESENTER)], ["stream-unconfirmed"])
    check("watched is kept across a restart", station.Station(folder / "station.json", clock=clock).watched, made.watched)

    # A light cue that failed, a presenter that did not start, a run from another day.
    failed = dict(PRESENTER, midi={"available": True, "sent": [{"at": "10:43:22", "note": 12, "error": "No MIDI output is chosen."}]})
    check("failed cue", [n["id"] for n in made.needs(HEALTHY, RUN, failed)], ["light-cue"])
    check("no presenter", [n["id"] for n in made.needs(HEALTHY, RUN, None, "The folder cannot be written.")], ["presenter"])
    old = dict(RUN, run=dict(RUN["run"], old={"startedAt": "9:00"}))
    check("old run", [n["id"] for n in made.needs(HEALTHY, old, PRESENTER)], ["run-old"])

    # Everything else: one line each, and nothing in it asks for anything.
    rows = {r["name"]: r["state"] for r in made.rows(HEALTHY, RUN, PRESENTER)}
    check("OBS row", rows["OBS"], "Connected")
    check("program row", rows["On Program"], "Host")
    check("streaming row", rows["Streaming"], "Off")
    check("recording row", rows["Recording"], "On · 2 min")
    check("cameras row", rows["Cameras"], "1 of 2 with a picture")
    check("light cue row", rows["Light cues (MIDI)"], "Lights")
    check("service row", rows["Service order"], "2 of 3")
    check("no output known", "Streaming" in {r["name"] for r in made.rows(dict(HEALTHY, output=None), None, None)}, False)
    check("minutes past an hour", station.minutes(3725), "1:02")

    # The whole view is JSON.
    json.dumps(made.view(HEALTHY, RUN, PRESENTER))
    check("view with nothing known", made.view(None, None, None)["needs"], [])

    for line in failures:
        print(line)
    print(f"{len(failures)} station checks failed" if failures else "All station checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
