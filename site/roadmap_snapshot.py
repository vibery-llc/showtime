#!/usr/bin/env python3
"""Write site/roadmap.json from the repo's GitHub milestones and issues.

The landing page reads milestones and issues live from the GitHub API. While
the repository is private (or the API rate limit is hit) it falls back to this
snapshot. Only milestone fields and issue titles, numbers, states and the
`roadmap`/`bug` labels are kept; issue bodies and comments are never copied.

Usage: python3 site/roadmap_snapshot.py   (needs the `gh` CLI, signed in)
"""
import json
import pathlib
import subprocess

REPO = "vibery-llc/showtime"
OUT = pathlib.Path(__file__).with_name("roadmap.json")


def api(path):
    rows, page = [], 1
    while True:
        sep = "&" if "?" in path else "?"
        out = subprocess.run(["gh", "api", f"repos/{REPO}/{path}{sep}per_page=100&page={page}"],
                             check=True, capture_output=True, text=True).stdout
        batch = json.loads(out)
        rows += batch
        if len(batch) < 100:
            return rows
        page += 1


def main():
    milestones = []
    for m in api("milestones?state=all"):
        row = {k: m[k] for k in ("number", "title", "state", "due_on", "closed_at")}
        row["description"] = (m["description"] or "").split("\n---")[0].strip()  # drop any appended footer
        milestones.append(row)
    issues = []
    for i in api("issues?state=all"):
        labels = {l["name"] for l in i["labels"]}
        if "pull_request" in i or not i.get("milestone") or not labels & {"roadmap", "bug"}:
            continue
        issues.append({"number": i["number"], "title": i["title"], "state": i["state"],
                       "milestone": i["milestone"]["number"], "bug": "bug" in labels})
    OUT.write_text(json.dumps({"repo": REPO, "milestones": milestones, "issues": issues}, indent=1) + "\n")
    print(f"wrote {OUT.name}: {len(milestones)} milestones, {len(issues)} issues")


if __name__ == "__main__":
    main()
