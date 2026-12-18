"""The decision model for suggested takes: the local model picks the next take from a closed list.

The rules in obs/pages/takes.js answer at once from cue words. This is the second tier: the
model named in the mixer file (an OpenAI-compatible server on this computer, never anywhere
else) is told the run sheet, what is on air, the call names and the last words spoken, and
picks one option by its id, or none. It never makes up an action: an answer that names an id
not on the list is dropped. It changes nothing on air; the operator takes it or not.
"""
import json

LINES_MOST = 8          # transcript lines the model is told
WHY_MOST = 120


def options(view, calls, showing):
    """The takes the operator could make now, each {"id", "action", "target", "label", "does"}."""
    out, current = [], view.get("current")
    obs = view.get("obs") or {}
    call = {(c["kind"], c["name"]): c["call"] for c in calls}
    if view.get("next"):
        n = view["next"]
        out.append({"id": "next", "action": "rundown.next", "target": n["itemId"], "label": "Next: " + n["title"],
                    "does": f'move the run sheet on to "{n["title"]}" ({n["viewersSee"]})'})
    for part in view.get("parts", []):
        if part["state"] == "waiting" and not (view.get("next") and part["itemId"] == view["next"]["itemId"]):
            out.append({"id": "jump:" + part["itemId"], "action": "rundown.jump", "target": part["itemId"], "label": "Jump to: " + part["title"],
                        "does": f'skip ahead in the run sheet to "{part["title"]}"'})
    for c in calls:
        if c["kind"] == "scene" and c["name"] != obs.get("live") and not c["name"].startswith("LT: "):
            out.append({"id": "scene:" + c["call"].lower(), "action": "scene", "target": c["name"], "label": "Scene: " + c["call"],
                        "does": f'put the {c["call"]} scene up'})
        if c["kind"] == "camera" and c["name"] != showing:
            out.append({"id": "camera:" + c["call"].lower(), "action": "camera", "target": c["name"], "label": "Camera: " + c["call"],
                        "does": f'cut to the {c["call"]} camera' + (f' ({c["shows"]})' if c.get("shows") else "")})
    seen, unique = set(), []
    for o in out:
        if o["id"] not in seen:
            seen.add(o["id"])
            unique.append(o)
    return unique


def messages(view, calls, showing, lines, listed, instruction=""):
    told = {
        "runSheet": {"now": (view.get("current") or {}).get("title"), "next": (view.get("next") or {}).get("title"),
                     "later": [p["title"] for p in view.get("parts", []) if p["state"] == "waiting"][:6],
                     "nowLeftSeconds": (view.get("current") or {}).get("leftSeconds")},
        "onAir": next((c["call"] for c in calls if c["kind"] == "scene" and c["name"] == (view.get("obs") or {}).get("live")), (view.get("obs") or {}).get("live")),
        "cameraUp": next((c["call"] for c in calls if c["kind"] == "camera" and c["name"] == showing), showing or None),
        "options": [{"id": o["id"], "does": o["does"]} for o in listed],
        "lastWordsSpoken": [str(line)[:300] for line in lines][-LINES_MOST:],
    }
    return [
        {"role": "system", "content": "You help the volunteer running the live stream of a church service. From the last words spoken and the run sheet, "
                                      "pick the one take they most likely want next, or none if nothing has changed. Prefer none to a guess. "
                                      + (instruction + " " if instruction else "") + "Reply with one line of JSON only."},
        {"role": "user", "content": json.dumps(told) + '\nAnswer {"take": "<an option id, or none>", "confidence": <0 to 1>, "why": "<10 words at most>"}'},
    ]


def parse(text, listed):
    """The suggestion in a model's answer, or None for none, no answer, or an id not on the list."""
    if not isinstance(text, str) or "{" not in text or "}" not in text:
        return None
    try:
        found = json.loads(text[text.index("{"):text.rindex("}") + 1])
    except (ValueError, RecursionError):
        return None
    if not isinstance(found, dict) or not isinstance(found.get("take"), str):
        return None
    chosen = next((o for o in listed if o["id"] == found["take"].strip().lower() or o["id"] == found["take"].strip()), None)
    if chosen is None:
        return None
    try:
        weight = min(max(float(found.get("confidence", 0.5)), 0.0), 1.0)
    except (TypeError, ValueError):
        weight = 0.5
    why = found.get("why")
    why = " ".join(why.split())[:WHY_MOST] if isinstance(why, str) and why.strip() else "The model picked it."
    return {"key": chosen["action"] + ":" + chosen["target"], "action": chosen["action"], "target": chosen["target"], "label": chosen["label"],
            "why": why, "weight": weight, "source": "model"}
