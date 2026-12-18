"""Call names: what a person says for each scene and camera.

OBS names are written for a screen ("Watch / Discuss", "LT: Host", "Cam 2 - Pulpit (PTZ)"), and
speech recognition does not bring them back. Each scene and camera gets a call name: one or two
everyday words a volunteer can say and a recognizer can hear, plus other ways people say it.
OBS keeps its own names; the call names are kept beside them in calls.json:

    {"calls": {"<OBS name>": {"call": "Pulpit", "say": ["pastor cam", "preacher"]}}}

A name with no entry gets one made from its OBS name. check() says which names break the
standard, so they can be fixed before anyone has to say them on a Sunday.

The standard (Charlie decides; see .planning/spikes/010-service-panel/NAMING.md):
  1. One or two everyday words. No symbols, codes, abbreviations or digits.
  2. Cameras are named for what they show (Wide, Pulpit, Keys), scenes for the moment (Welcome,
     Worship, Message, Prayer, Holding).
  3. No two call names start with the same word, or sound alike.
  4. Never a word the service says all the time on its own ("amen", "Jesus", "church", "next").
"""
import json
import os
import re
from pathlib import Path

CALL_MOST, SAY_MOST, SAYS_MOST = 40, 60, 8
COMMON = {"amen", "jesus", "god", "lord", "church", "next", "take", "showtime", "yes", "no", "go", "safe"}
NUMBERS = {"0": "zero", "1": "one", "2": "two", "3": "three", "4": "four", "5": "five", "6": "six", "7": "seven", "8": "eight", "9": "nine", "10": "ten"}
NOISE = {"lt", "scene", "cam", "cams", "camera", "ptz", "ndi", "src", "source", "the"}


def words(text):
    return [w for w in re.split(r"[^a-z0-9]+", str(text).lower()) if w]


def derived(name, kind):
    """A call name made from an OBS name: symbols and codes dropped, digits said as words."""
    kept = [NUMBERS.get(w, w) for w in words(name) if w not in NOISE and not (len(w) <= 2 and not w.isdigit())]
    if not kept:
        kept = [NUMBERS.get(w, w) for w in words(name)] or ["unnamed"]
    if any(w not in NUMBERS.values() for w in kept):
        kept = [w for w in kept if w not in NUMBERS.values()]   # "Cam 2 - Pulpit" is the Pulpit
    elif kind == "camera":
        kept = ["camera"] + kept
    return " ".join(kept[:2]).title()


def soundex(word):
    codes = {**dict.fromkeys("bfpv", "1"), **dict.fromkeys("cgjkqsxz", "2"), **dict.fromkeys("dt", "3"), "l": "4", **dict.fromkeys("mn", "5"), "r": "6"}
    word = re.sub(r"[^a-z]", "", word.lower())
    if not word:
        return ""
    out, last = word[0].upper(), codes.get(word[0], "")
    for ch in word[1:]:
        code = codes.get(ch, "")
        if code and code != last:
            out += code
        if ch not in "hw":
            last = code
    return (out + "000")[:4]


def load(path):
    """The calls file's entries, {} when there is none. Raises ValueError with a sentence when it is not valid."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise ValueError(f"The calls file could not be read: {error}") from None
    return clean(data)


def clean(data):
    if not isinstance(data, dict) or not isinstance(data.get("calls"), dict):
        raise ValueError('The calls file must be {"calls": {"<OBS name>": {"call": "...", "say": [...]}}}.')
    kept = {}
    for name, entry in data["calls"].items():
        if not isinstance(entry, dict) or not isinstance(entry.get("call", ""), str) or not isinstance(entry.get("say", []), list):
            raise ValueError(f'The call for "{name}" must be {{"call": "...", "say": [...]}}.')
        say = [s.strip()[:SAY_MOST] for s in entry.get("say", []) if isinstance(s, str) and s.strip()][:SAYS_MOST]
        call = entry.get("call", "").strip()[:CALL_MOST]
        if call or say:
            kept[str(name)[:200]] = {"call": call, "say": say}
    return kept


def save(path, entries):
    """Write the file whole: to a temporary file beside it, which then replaces it, so a crash
    part-way never leaves half a file."""
    path = Path(path)
    temporary = path.with_name(path.name + ".saving")
    try:
        temporary.write_text(json.dumps({"calls": entries}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


def sheet(scenes, cameras, entries):
    """Every scene and camera with its call name and other ways to say it."""
    out = []
    for kind, names in (("scene", scenes), ("camera", cameras)):
        for name in names:
            given = entries.get(name, {})
            out.append({"kind": kind, "name": name, "call": given.get("call") or derived(name, kind), "say": given.get("say", []),
                        "set": bool(given.get("call"))})
    return out


def check(listed):
    """What breaks the standard, as {"name": OBS name, "problem": sentence} for each."""
    problems = []
    for entry in listed:
        call = entry["call"]
        if re.search(r"[^A-Za-z ']", call):
            problems.append({"name": entry["name"], "problem": f'"{call}" has a symbol or digit in it. Use words only.'})
        if len(call.split()) > 2:
            problems.append({"name": entry["name"], "problem": f'"{call}" is more than two words.'})
        if call.lower() in COMMON or (call.split() and call.split()[0].lower() in COMMON):
            problems.append({"name": entry["name"], "problem": f'"{call}" is a word said all the time in a service or used as a command.'})
    for i, a in enumerate(listed):
        for b in listed[i + 1:]:
            wa, wb = words(a["call"]), words(b["call"])
            if not wa or not wb:
                continue
            if wa[0] == wb[0]:
                problems.append({"name": b["name"], "problem": f'"{b["call"]}" starts with the same word as "{a["call"]}" ({a["name"]}).'})
            elif soundex(" ".join(wa)) == soundex(" ".join(wb)):
                problems.append({"name": b["name"], "problem": f'"{b["call"]}" sounds like "{a["call"]}" ({a["name"]}).'})
    return problems
