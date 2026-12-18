#!/usr/bin/env python3
"""Checks tools/show.py: what a show file may hold, and how it is read and saved.
It works in a temporary folder and never touches obs/pages/media. Exits 1 on any failure.

Run: python3 tools/test_show.py
"""
import copy
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import remote as kit_remote
import show

ROOT = Path(__file__).resolve().parents[1]
DECK = kit_remote.load_keys()
DEEP = "[" * 200000  # under show.MAX_BYTES, and deeper than any Python's JSON parser goes before it raises RecursionError
failures = []


def check(ok, message):
    print(("ok    " if ok else "FAIL  ") + message)
    if not ok:
        failures.append(message)


def refused(data, *names, deck=DECK):
    """The error validate() gives for this data, if it names every one of `names`. Otherwise None."""
    try:
        show.validate(data, deck)
    except show.ShowError as error:
        return str(error) if all(name in str(error) for name in names) else None
    return None


def changed(path, value, base):
    """A copy of base with the field at path (a list of keys and indexes) set to value, or removed if value is GONE."""
    data = copy.deepcopy(base)
    at = data
    for step in path[:-1]:
        at = at[step]
    if value is GONE:
        del at[path[-1]]
    else:
        at[path[-1]] = value
    return data


GONE = object()
example = json.loads((ROOT / "obs/show.example.json").read_text(encoding="utf-8"))

# ---- the example ----
try:
    valid = show.validate(example, DECK)
    problem = ""
except show.ShowError as error:
    valid, problem = None, str(error)
check(valid == example, "obs/show.example.json is a valid show file, and holds no field the format does not know" + (f": {problem}" if problem else ""))
check(set(example) == {"schemaVersion", "profile", "timing", "plan", "keys", "scenes", "inputs"} and set(example["profile"]) == {"title", "host", "handle", "look"},
      "the example has a profile (title, host, handle, look), timing, a plan, keys, scenes and inputs")
part = example["plan"][0]
check({"itemId", "title", "kind", "durationSeconds"} <= set(part) and {"scene", "overlays", "words", "short"} <= {name for p in example["plan"] for name in p},
      "its parts carry the rundown v1 fields (itemId, title, kind, durationSeconds) plus scene, overlays, words and short")
check(all(k["does"] in ("scene", "overlay") for k in example["keys"]) and example["keys"], "its own keys are scenes and overlays")
minimal = {"schemaVersion": 1, "profile": {"title": "Sunday stream", "host": "Sam"}}
check(show.validate(minimal, DECK) == minimal, "a file with only a profile is valid: the plan, timing, keys and scenes may be left out")
check(show.validate(dict(minimal, keys=[{"key": "8", "title": "Prayer\nwall", "does": "scene", "target": "Prayer Wall"}]), DECK)["keys"][0]["target"] == "Prayer Wall",
      "a profile and one personal scene key is valid")

# ---- each invalid field is refused, and the error names it ----
bad = [
    (["schemaVersion"], 2, "schemaVersion"), (["schemaVersion"], GONE, "schemaVersion"),
    (["profile"], GONE, "profile"), (["profile"], [], "profile"),
    (["profile", "title"], "", "profile.title"), (["profile", "title"], GONE, "profile.title"), (["profile", "title"], 7, "profile.title"),
    (["profile", "title"], "x" * 121, "profile.title"),
    (["profile", "host"], "", "profile.host"), (["profile", "handle"], 5, "profile.handle"),
    (["profile", "look"], "neon", "profile.look"), (["profile", "colour"], "red", "profile.colour"),
    (["timing"], "soon", "timing"), (["timing", "startsAt"], "7pm", "timing.startsAt"), (["timing", "startsAt"], GONE, "timing.startsAt"),
    (["timing", "endsAt"], "2026-13-45T00:00:00Z", "timing.endsAt"), (["timing", "endsAt"], example["timing"]["startsAt"], "timing.endsAt"),
    (["plan"], {}, "plan"), (["plan"], [part] * 501, "plan"),
    (["plan", 0], "welcome", "plan[0]"),
    (["plan", 0, "itemId"], "has spaces", "plan[0].itemId"), (["plan", 0, "itemId"], GONE, "plan[0].itemId"),
    (["plan", 1, "title"], "", "plan[1].title"), (["plan", 1, "title"], "x" * 241, "plan[1].title"),
    (["plan", 0, "kind"], "", "plan[0].kind"), (["plan", 0, "kind"], "k" * 65, "plan[0].kind"),
    (["plan", 0, "durationSeconds"], -1, "plan[0].durationSeconds"), (["plan", 0, "durationSeconds"], 90.5, "plan[0].durationSeconds"),
    (["plan", 0, "durationSeconds"], "300", "plan[0].durationSeconds"), (["plan", 0, "durationSeconds"], True, "plan[0].durationSeconds"),
    (["plan", 0, "durationSeconds"], 86401, "plan[0].durationSeconds"), (["plan", 0, "durationSeconds"], GONE, "plan[0].durationSeconds"),
    (["plan", 0, "scene"], "", "plan[0].scene"), (["plan", 0, "scene"], 4, "plan[0].scene"),
    (["plan", 0, "overlays"], "LT: Host", "plan[0].overlays"), (["plan", 0, "overlays"], ["LT: Host", ""], "plan[0].overlays[1]"),
    (["plan", 0, "overlays"], ["LT: Host", "LT: Host"], "plan[0].overlays[1]"),
    (["plan", 0, "words"], ["title"], "plan[0].words"), (["plan", 0, "words"], {"Starting Soon": {"title": "x"}}, "plan[0].words"),
    (["plan", 0, "words"], {"starting-soon": "x"}, "plan[0].words.starting-soon"),
    (["plan", 0, "words"], {"starting-soon": {"title": 5}}, "plan[0].words.starting-soon.title"),
    (["plan", 0, "words"], {"starting-soon": {"Bad Name": "x"}}, "plan[0].words.starting-soon"),
    (["plan", 0, "words"], {"starting-soon": {"title": "x" * 501}}, "plan[0].words.starting-soon.title"),
    (["plan", 0, "short"], "", "plan[0].short"), (["plan", 0, "short"], "x" * 41, "plan[0].short"),
    (["plan", 0, "camera"], "wide", "plan[0].camera"),
    (["keys"], {}, "keys"), (["keys", 0], "8", "keys[0]"),
    (["keys", 0, "key"], "", "keys[0].key"), (["keys", 0, "key"], "Has Space", "keys[0].key"), (["keys", 0, "key"], GONE, "keys[0].key"),
    (["keys", 0, "title"], "", "keys[0].title"), (["keys", 0, "title"], "x" * 41, "keys[0].title"),
    (["keys", 0, "does"], "mic", "keys[0].does"), (["keys", 0, "does"], "take", "keys[0].does"),
    (["keys", 0, "does"], "stream", "keys[0].does"), (["keys", 0, "does"], "record", "keys[0].does"),
    (["keys", 0, "target"], "", "keys[0].target"), (["keys", 0, "target"], GONE, "keys[0].target"),
    (["keys", 0, "hotkey"], "F1", "keys[0].hotkey"),
    (["inputs"], {}, "inputs"), (["inputs"], "Music", "inputs"), (["inputs"], ["x"] * 9, "inputs"),
    (["inputs", 0], "", "inputs[0]"), (["inputs", 0], 5, "inputs[0]"), (["inputs", 0], "x" * 101, "inputs[0]"), (["inputs", 1], "Music", "inputs[1]"),
    (["scenes"], "Prayer Wall", "scenes"), (["scenes", 0, "name"], "", "scenes[0].name"),
    (["scenes", 0, "page"], "https://example.invalid/page.html", "scenes[0].page"), (["scenes", 0, "page"], "../../README.md", "scenes[0].page"),
    (["scenes", 0, "page"], "no-such-page.html", "scenes[0].page"), (["scenes", 0, "page"], "controls.html", "scenes[0].page"),
    (["scenes", 0, "page"], "remote.html", "scenes[0].page"), (["scenes", 0, "page"], GONE, "scenes[0].page"),
    (["scenes", 0, "feed"], "Not A Name", "scenes[0].feed"), (["scenes", 0, "url"], "x", "scenes[0].url"),
    (["extra"], 1, "extra"),
]
missed = [f"{'.'.join(map(str, path))}={'(removed)' if value is GONE else repr(value)[:30]}" for path, value, name in bad if not refused(changed(path, value, example), name)]
check(not missed, f"{len(bad)} invalid values, one field at a time, are each refused with an error that names the field" + ("" if not missed else ": not so for " + "; ".join(missed)))
check(all(refused(data, "show") for data in ([], "show", None, 3)), "a file that is not an object is refused")

# ---- text that cannot be written to a file ----
# JSON may hold half of a character pair ("\\ud800"). It cannot be saved as UTF-8, so it is refused like any other wrong value.
halves = [(["profile", "title"], "profile.title"), (["profile", "host"], "profile.host"), (["profile", "handle"], "profile.handle"),
          (["timing", "startsAt"], "timing.startsAt"), (["plan", 0, "title"], "plan[0].title"), (["plan", 0, "kind"], "plan[0].kind"),
          (["plan", 0, "scene"], "plan[0].scene"), (["plan", 0, "overlays"], "plan[0].overlays[0]"), (["plan", 0, "short"], "plan[0].short"),
          (["plan", 0, "words"], "plan[0].words.starting-soon.title"), (["keys", 0, "title"], "keys[0].title"), (["keys", 0, "target"], "keys[0].target"),
          (["scenes", 0, "name"], "scenes[0].name")]
wrap = {"overlays": lambda text: [text], "words": lambda text: {"starting-soon": {"title": text}}}
missed = [name for path, name in halves for text in ("\ud800", "Sunday \udfff stream", example["timing"]["startsAt"] + "\ud800")
          if not refused(changed(path, wrap.get(path[-1], str)(text), example), name)]
check(not missed, f"half of a character pair in any of {len(halves)} texts is refused with an error that names the field" + ("" if not missed else ": not so for " + ", ".join(sorted(set(missed)))))
check(show.validate(changed(["profile", "title"], "Sunday \U0001F64F stream", example), DECK)["profile"]["title"] == "Sunday \U0001F64F stream", "a whole character pair, as in an emoji, is kept")

# ---- duplicates ----
key = example["keys"][0]
twice = dict(example, keys=[key, dict(example["keys"][1]), dict(key, title="Again", target="Another scene")])
error = refused(twice, "keys[2].key", "keys[0]", f'"{key["key"]}"')
check(bool(error), f"a key id used twice is refused, and the error names both keys and the id (got: {error or refused(twice)})")
taken = dict(example, keys=[dict(key, key="h")])
error = refused(taken, "keys[0].key", '"h"', "LT: Host")
check(bool(error), f"a show key with the id of a Stream Deck key is refused, and the error names the show key and the deck's key (got: {error or refused(taken)})")
error = refused(dict(example, keys=[dict(key, key="7")]), "keys[0].key", "Screen Share")
check(bool(error), "that goes for Screen Share's key too, which the remote adds itself")
check(show.validate(taken, [])["keys"][0]["key"] == "h", "with no deck keys given, the same file is valid")
same_part = dict(example, plan=[example["plan"][0], dict(example["plan"][1], itemId=example["plan"][0]["itemId"])])
check(bool(refused(same_part, "plan[1].itemId", "plan[0]")), "an itemId used by two parts is refused, and the error names both")
# A name that ends in a line break is not that name: "welcome\n" would be a part no page can ask for by its id.
with_break = [(["plan", 0, "itemId"], example["plan"][0]["itemId"] + "\n", "plan[0].itemId"), (["keys", 0, "key"], example["keys"][0]["key"] + "\n", "keys[0].key"),
              (["scenes", 0, "feed"], "host\n", "scenes[0].feed")]
missed = [name for path, value, name in with_break if not refused(changed(path, value, example), name)]
words_break = copy.deepcopy(example)
words_break["plan"][0]["words"] = {"host\n": {"title": "x"}}
param_break = copy.deepcopy(example)
param_break["plan"][0]["words"] = {"host": {"title\n": "x"}}
missed += [name for name, data in (("a page's name in words", words_break), ("an address option's name in words", param_break)) if not refused(data, "plan[0].words")]
check(not missed, "an itemId, a key id, a feed, a page's name or an option's name that ends in a line break is refused" + ("" if not missed else f": accepted {missed}"))
same_scene = dict(example, scenes=[example["scenes"][0], dict(example["scenes"][0])])
check(bool(refused(same_scene, "scenes[1].name", "scenes[0]")), "a scene listed twice is refused, and the error names both")
safe_fed = dict(example, scenes=[{"name": "Fallback", "page": "safe.html", "feed": "fallback"}])
check(bool(refused(safe_fed, "scenes[0].feed", "Safe Scene")) and show.validate(dict(example, scenes=[{"name": "Fallback", "page": "safe.html"}]), DECK)["scenes"][0]["page"] == "safe.html",
      "a scene that shows the Safe Scene page may not name a feed, since that page never listens; without a feed it is valid")

# ---- the words the pages are sent ----
plan = [
    {"itemId": "a", "title": "A", "kind": "talk", "durationSeconds": 60, "words": {"host": {"title": "First"}, "closing": {"step": "Pray"}}},
    {"itemId": "b", "title": "B", "kind": "talk", "durationSeconds": 60, "words": {"host": {"title": "Second", "note": "Only here"}}},
]
check(show.words(dict(minimal, plan=plan)) == {"host": {"title": "First", "note": "Only here"}, "closing": {"step": "Pray"}},
      "the words for the pages are every part's words together; where two parts set the same word, the earlier part's is used")
check(show.words(None) == {} and show.words(minimal) == {}, "no show, or a show with no plan, gives no words")

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "media" / "show.json"

    # ---- a missing file ----
    check(show.load(path, DECK) is None, "a missing show file is no show yet, not an error")

    # ---- saving ----
    saved = show.save(path, example, DECK)
    check(saved == example and show.load(path, DECK) == example, "save writes the file (and its folder), and load reads the same show back")
    check(path.read_text(encoding="utf-8").endswith("}\n") and "\n  " in path.read_text(encoding="utf-8"), "the saved file is indented JSON a person can edit")
    check([p.name for p in path.parent.iterdir()] == ["show.json"], "saving leaves no other file beside it")

    before = path.read_bytes()
    seen = {}
    real_replace = os.replace

    def watching(source, target):
        seen["source"], seen["target"] = Path(source), Path(target)
        seen["whole"] = json.loads(Path(source).read_text(encoding="utf-8"))
        seen["old"] = Path(target).read_bytes()
        return real_replace(source, target)

    newer = changed(["profile", "title"], "A newer title", example)
    show.os.replace = watching
    try:
        show.save(path, newer, DECK)
    finally:
        show.os.replace = real_replace
    check(seen.get("target") == path and seen.get("source") != path and seen["source"].parent == path.parent and seen.get("whole") == newer and seen.get("old") == before,
          "a save writes the whole new show to a temporary file in the same folder and then replaces show.json with it, so the file is never half written")

    def failing(source, target):
        raise OSError("the disk said no")

    before = path.read_bytes()
    show.os.replace = failing
    try:
        show.save(path, example, DECK)
        raised = False
    except OSError:
        raised = True
    finally:
        show.os.replace = real_replace
    check(raised and path.read_bytes() == before and [p.name for p in path.parent.iterdir()] == ["show.json"],
          "if the replace fails, show.json is as it was and the temporary file is gone")

    try:
        show.save(path, twice, DECK)
        raised = ""
    except show.ShowError as error:
        raised = str(error)
    check("keys[2].key" in raised and path.read_bytes() == before, "a show that is not valid is not saved, and the file is as it was")
    try:
        show.save(path, changed(["profile", "title"], "\ud800", example), DECK)
        raised = ""
    except show.ShowError as error:
        raised = str(error)
    except UnicodeError as error:
        raised = f"not a ShowError: {error!r}"
    check("profile.title" in raised and "ShowError" not in raised and path.read_bytes() == before and [p.name for p in path.parent.iterdir()] == ["show.json"],
          f"a show with half of a character pair is not saved: the error names the field and the file is as it was ({raised[:80]})")

    # ---- a file that fails validation is never overwritten ----
    for broken, name, what in ((json.dumps(twice), "keys[2].key", "a duplicate key"), ('{"schemaVersion": 1, "profile": ', "line 1", "a syntax error"),
                               (json.dumps(changed(["plan", 0, "durationSeconds"], "five minutes", example)), "plan[0].durationSeconds", "a wrong value"),
                               (DEEP, "nested", "lists nested deeper than Python will parse")):
        path.write_text(broken, encoding="utf-8")
        try:
            show.load(path, DECK)
            said = ""
        except show.ShowError as error:
            said = str(error)
        check(name in said, f"loading a file with {what} raises an error that names where ({name}): {said[:120]}")
        try:
            show.save(path, example, DECK)
            said = ""
        except show.ShowError as error:
            said = str(error)
        check(name in said and path.read_text(encoding="utf-8") == broken and [p.name for p in path.parent.iterdir()] == ["show.json"],
              f"saving over a file with {what} is refused: the file is left exactly as it was, and the error names {name}")
    path.write_bytes(b" " * (show.MAX_BYTES + 1))
    try:
        show.load(path, DECK)
        said = ""
    except show.ShowError as error:
        said = str(error)
    check("large" in said, "a file larger than the limit is refused before it is parsed")
    # A show that is under the limit as compact JSON and over it as the file is written.
    roomy = Path(tmp) / "roomy" / "show.json"
    show.save(roomy, example, DECK)
    before = roomy.read_bytes()
    part = {"title": "Part", "kind": "talk", "durationSeconds": 60, "scene": "Host", "short": "x", "overlays": [f"o{n}" for n in range(20)],
            "words": {"host": {"title": "Hi", "note": "", "step": ""}}}
    wide = dict(example, plan=[dict(part, itemId=f"p{n}") for n in range(500)])
    compact = len(json.dumps(wide, separators=(",", ":")).encode("utf-8"))
    try:
        show.save(roomy, wide, DECK)
        said = ""
    except show.ShowError as error:
        said = str(error)
    readable = True
    try:
        show.load(roomy, DECK)
    except show.ShowError:
        readable = False
    check(compact < show.MAX_BYTES and "large" in said and roomy.read_bytes() == before and readable and [p.name for p in roomy.parent.iterdir()] == ["show.json"],
          f"a valid show whose written file would be over the limit is not saved, and the file is as it was and can still be read ({compact} bytes compact; said: {said[:80]})")
    fits = dict(example, plan=wide["plan"][:100])
    show.save(roomy, fits, DECK)
    check(len(roomy.read_bytes()) <= show.MAX_BYTES and show.load(roomy, DECK) == show.save(roomy, fits, DECK), "every file save() writes can be read back and saved over")

    # ---- which part is on air, for the Stage look's pages ----
    part = lambda item, scene, seconds, **more: dict({"itemId": item, "title": item.title(), "kind": "talk", "durationSeconds": seconds, "scene": scene}, **more)
    staged = {"schemaVersion": 1, "profile": {"title": "Sunday", "host": "Sam", "handle": "samstreams"}, "plan": [
        part("welcome", "Host", 300, short="Hello"),
        part("watch", "Watch / Discuss", 600, words={"watch-discuss": {"title": "Clip"}, "discussion-prompt": {"question": "What stood out?"}}),
        part("play", "Gameplay", 900),
        part("wrap", "Host", 120, short="Goodbye"),
    ]}
    follow = show.Follow()
    first = follow.see(staged, "Host", 1000.0)
    check(first == {"scene": "Host", "since": 1000000, "name": "Sam", "handle": "samstreams", "now": "Hello", "next": "Watch", "ends": 1300000, "question": ""},
          f"with Host on Program the first Host part is on air: its short, the next part's title, and its end 300 s on (got {first})")
    check(follow.see(staged, "Host", 1100.0) == first, "while the scene stays, nothing that is sent changes, so the pages are sent nothing new")
    second = follow.see(staged, "Watch / Discuss", 1200.0)
    check((second["scene"], second["since"], second["now"], second["next"], second["ends"], second["question"]) == ("Watch / Discuss", 1200000, "Watch", "Play", 1800000, "What stood out?"),
          f"when Program changes to Watch / Discuss that part comes on air, with its question and a clock that starts then (got {second})")
    away = follow.see(staged, "Break", 1300.0)
    check((away["scene"], away["now"], away["ends"]) == ("Break", "Watch", 1800000), "a scene no part names leaves the part and its clock as they were")
    back = follow.see(staged, "Watch / Discuss", 1350.0)
    check((back["now"], back["ends"], back["since"]) == ("Watch", 1800000, 1350000), "and coming back to the part's scene does not start its clock again")
    follow.see(staged, "Gameplay", 2000.0)
    last = follow.see(staged, "Host", 3000.0)
    check((last["now"], last["next"], last["ends"]) == ("Goodbye", "", 3120000), f"Host a second time is the later Host part, not the first one again, and the last part has no next (got {last})")
    again = follow.see(staged, "Gameplay", 3200.0)
    check(again["now"] == "Play" and again["ends"] == 4100000, "with no later part for a scene, the first part that names it comes on air")
    down = follow.see(staged, None, 3300.0)
    check(down["scene"] is None and down["since"] is None and down["now"] == "Play" and down["ends"] == 4100000, "when OBS does not answer the scene is sent as none, and the part stays")
    no_plan = show.Follow().see({"schemaVersion": 1, "profile": {"title": "T", "host": "Sam"}}, "Host", 10.0)
    check(no_plan == {"scene": "Host", "since": 10000, "name": "Sam", "handle": ""}, "a show with no plan sends the host and no part, so the page keeps its address's words")
    check(show.Follow().see(None, "Host", 10.0) == {"scene": "Host", "since": 10000}, "with no show only the scene is sent")
    late = show.Follow()
    late.see(None, "Gameplay", 50.0)
    arrived = late.see(staged, "Gameplay", 60.0)
    check((arrived["now"], arrived["ends"], arrived["since"]) == ("Play", 960000, 50000), "a plan that arrives under a scene already on Program puts that scene's part on air from then")
    dropped = late.see(dict(staged, plan=staged["plan"][:2]), "Gameplay", 70.0)
    check(dropped["now"] == "" and dropped["ends"] is None and dropped["question"] == "", "a part removed from the plan while on air leaves no part on air")
    unscened = dict(staged, plan=[{"itemId": "free", "title": "Free", "kind": "talk", "durationSeconds": 60}] + staged["plan"])
    blind = show.Follow().see(unscened, None, 80.0)
    check(blind.get("now") == "" and blind.get("ends") is None, f"with OBS not answering, a part that names no scene is not put on air (got {blind})")
    check(show.Follow().see(show.load(ROOT / "obs/show.example.json", DECK), "Watch / Discuss", 5.0)["question"] == "What stood out to you about this scene?", "the example show's Watch part gives its question")

    # ---- from the command line ----
    run = lambda *args: subprocess.run([sys.executable, str(ROOT / "tools/show.py"), *args], capture_output=True, text=True, timeout=20)
    result = run(str(ROOT / "obs/show.example.json"))
    check(result.returncode == 0 and "valid" in result.stdout, "python3 tools/show.py FILE says a valid file is valid")
    path.write_text(json.dumps(twice), encoding="utf-8")
    result = run(str(path))
    check(result.returncode == 1 and "keys[2].key" in result.stdout and "Traceback" not in result.stdout + result.stderr, "and names the field in one that is not, with exit code 1")
    path.write_text(DEEP, encoding="utf-8")
    result = run(str(path))
    check(result.returncode == 1 and "not a valid show file" in result.stdout and "nested" in result.stdout and "Traceback" not in result.stdout + result.stderr,
          "and says a file nested too deeply to parse is not valid, with exit code 1 and no traceback")
    result = run(str(Path(tmp) / "nothing.json"))
    check(result.returncode == 0 and "no show file" in result.stdout.lower(), "and says a missing file means no show yet")

print()
print(f"{len(failures)} failed" if failures else "All show file checks passed")
sys.exit(1 if failures else 0)
