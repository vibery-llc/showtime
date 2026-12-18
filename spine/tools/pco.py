"""Planning Center Services, read only: the next plan of one service type, with its songs.

The presenter uses this to build Sunday's service from the plan the worship team keeps in
Planning Center. It only reads. The computer asks Planning Center; nothing outside the building
can reach in.

Credentials are a Planning Center personal access token (an application id and a secret) and the
service type's id, taken from the environment (PCO_APP_ID, PCO_SECRET, PCO_SERVICE_TYPE_ID) or
from a KEY=value file named by PCO_ENV_FILE, or from pco.env in the presenter's folder. They are
never written anywhere and never sent to the screens or the operator's page.
"""
import base64
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://api.planningcenteronline.com/services/v2"
KEYS = ("PCO_APP_ID", "PCO_SECRET", "PCO_SERVICE_TYPE_ID")
ITEMS_MOST = 150
TIMEOUT = 12


class PcoError(Exception):
    pass


def read_env_file(path):
    found = {}
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return found
    for line in text.splitlines():
        match = re.match(r"\s*(?:export\s+)?([A-Z_][A-Z0-9_]*)\s*=\s*(.*?)\s*$", line)
        if match:
            value = match.group(2)
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            found[match.group(1)] = value
    return found


def credentials(folder=None, env=None):
    """(app id, secret, service type id), or None when this computer has none."""
    env = os.environ if env is None else env
    found = {k: env.get(k, "") for k in KEYS}
    for path in (env.get("PCO_ENV_FILE"), Path(folder) / "pco.env" if folder else None):
        if path and not all(found.values()):
            from_file = read_env_file(path)
            found = {k: found[k] or from_file.get(k, "") for k in KEYS}
    if not all(found.values()):
        return None
    if not re.fullmatch(r"\d{1,20}", found["PCO_SERVICE_TYPE_ID"]):
        raise PcoError("PCO_SERVICE_TYPE_ID is a number, from the service type's address in Planning Center.")
    return found["PCO_APP_ID"], found["PCO_SECRET"], found["PCO_SERVICE_TYPE_ID"]


def _get(path, creds, base, opener):
    request = urllib.request.Request(base + path, headers={
        "Authorization": "Basic " + base64.b64encode(f"{creds[0]}:{creds[1]}".encode()).decode(),
        "Accept": "application/json", "User-Agent": "showtime-presenter"})
    try:
        with opener(request, timeout=TIMEOUT) as answer:
            return json.loads(answer.read(8 * 1024 * 1024))
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise PcoError("Planning Center refused the token. Check PCO_APP_ID and PCO_SECRET.") from None
        if error.code == 404:
            raise PcoError("Planning Center has no such service type. Check PCO_SERVICE_TYPE_ID.") from None
        raise PcoError(f"Planning Center answered {error.code}.") from None
    except (urllib.error.URLError, OSError) as error:
        raise PcoError(f"Planning Center could not be reached: {getattr(error, 'reason', error)}") from None
    except ValueError:
        raise PcoError("Planning Center sent something that is not JSON.") from None


def _text(value, most=200):
    return value.strip()[:most] if isinstance(value, str) else ""


def next_plan(creds, base=BASE, opener=urllib.request.urlopen):
    """The next plan: {"title", "date", "items": [{"type": "song"|"header"|"item"|"media", "title",
    "song": {...}, "lyrics", "sequence": [...]}]}."""
    service_type = creds[2]
    plans = _get(f"/service_types/{service_type}/plans?filter=future&order=sort_date&per_page=1", creds, base, opener)
    data = plans.get("data") if isinstance(plans, dict) else None
    if not data:
        raise PcoError("Planning Center has no plan coming up for this service type.")
    plan = data[0]
    plan_id = str(plan.get("id", ""))
    if not re.fullmatch(r"\d{1,20}", plan_id):
        raise PcoError("Planning Center sent a plan with no id.")
    attrs = plan.get("attributes") or {}
    answer = _get(f"/service_types/{service_type}/plans/{plan_id}/items?per_page=100&include=song,arrangement",
                  creds, base, opener)
    included = {(i.get("type"), str(i.get("id"))): i.get("attributes") or {} for i in answer.get("included") or [] if isinstance(i, dict)}
    items = []
    for raw in (answer.get("data") or [])[:ITEMS_MOST]:
        a = raw.get("attributes") or {}
        kind = a.get("item_type") if a.get("item_type") in ("song", "header", "item", "media") else "item"
        entry = {"type": kind, "title": _text(a.get("title")) or kind.capitalize(), "description": _text(a.get("description"), 2000)}
        if kind == "song":
            rel = raw.get("relationships") or {}
            song_ref = ((rel.get("song") or {}).get("data") or {})
            arrangement_ref = ((rel.get("arrangement") or {}).get("data") or {})
            song = included.get(("Song", str(song_ref.get("id"))), {})
            arrangement = included.get(("Arrangement", str(arrangement_ref.get("id"))), {})
            entry["song"] = {"title": _text(song.get("title")) or entry["title"], "author": _text(song.get("author")),
                             "copyright": _text(song.get("copyright"), 400), "ccli": re.sub(r"\D", "", str(song.get("ccli_number") or ""))[:12]}
            entry["key"] = _text(a.get("key_name"), 4)
            entry["lyrics"] = arrangement.get("lyrics") if isinstance(arrangement.get("lyrics"), str) else ""
            entry["chart"] = arrangement.get("chord_chart") or ""
            entry["sourceKey"] = _text(arrangement.get("chord_chart_key"), 8)
            sequence = arrangement.get("sequence") or []
            entry["sequence"] = [_text(s, 40) for s in sequence if isinstance(s, str) and s.strip()][:60]
        items.append(entry)
    title = _text(attrs.get("title")) or _text(attrs.get("series_title"))
    date = _text(attrs.get("dates"))
    return {"title": " · ".join(x for x in (date, title) if x) or "Planning Center plan", "items": items}
