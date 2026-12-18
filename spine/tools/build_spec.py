#!/usr/bin/env python3
"""Writes obs/scene-spec.md from the collection template. Run after tools/build_collection.py."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
data = json.loads((ROOT / "obs/scene-collection/collection.template.json").read_text(encoding="utf-8"))
by_name = {s["name"]: s for s in data["sources"]}

lines = [
    "# Scene spec", "",
    "Generated from `scene-collection/collection.template.json` by `tools/build_spec.py`, for whoever builds the scenes in OBS over the WebSocket.", "",
    "- Canvas 1920 × 1080, 30 fps. Every source is a browser source at 1920 × 1080, position 0, 0, scale 1, locked.",
    "- Browser source settings: local file off, URL as listed, custom CSS empty, \"Refresh browser when scene becomes active\" on, \"Shutdown source when not visible\" on, \"Control audio via OBS\" on, muted.",
    "- `KIT` below is `file://` plus the absolute path of this repository, for example `file:///Users/you/streamer-kit`.",
    "- Sources are listed top to bottom, as OBS shows them.",
    "- Overlays: each `LT: ...` scene sits shown on Host, Watch / Discuss and Gameplay. The page inside the `LT: ...` scene starts hidden. Show or hide that page to toggle the overlay.", "",
]


def target(name):
    source = by_name[name]
    if source["id"] != "browser_source":
        return "scene `%s`" % name
    return "`%s`" % source["settings"]["url"].replace("${KIT_URL}", "KIT").replace("|", "\\|")


for heading, is_overlay in (("Cut-to scenes", False), ("Overlay scenes", True)):
    lines += ["## " + heading, ""]
    for entry in data["scene_order"]:
        name = entry["name"]
        if name.startswith("LT: ") != is_overlay:
            continue
        lines += ["### " + name, "", "| Order | Source | Kind | Shown | URL or target |", "| --- | --- | --- | --- | --- |"]
        for order, it in enumerate(reversed(by_name[name]["settings"]["items"]), 1):
            kind = "browser source" if by_name[it["name"]]["id"] == "browser_source" else "nested scene"
            lines.append("| %d | %s | %s | %s | %s |" % (order, it["name"], kind, "yes" if it["visible"] else "hidden", target(it["name"])))
        lines.append("")

lines += [
    "## Sources the streamer adds", "",
    "These are not in the template.", "",
    "| Scene | Source | Position | Size |", "| --- | --- | --- | --- |",
    "| Camera | Your camera, above `Camera page` | 0, 0 | 1920 × 1080 |",
    "| Watch / Discuss | Your own clip | 96, 96 | 1248 × 702 |",
    "| Gameplay | Game capture, below the page | 0, 0 | 1920 × 1080 |", "",
    "The camera is added once. Host, Watch / Discuss and Gameplay each show the `Camera` scene,",
    "scaled to cover their camera window and cropped to it:", "",
    "| Scene | Camera window | Size |", "| --- | --- | --- |",
    "| Host | 0, 0 | 1920 × 1080 |",
    "| Watch / Discuss | 1376, 96 | 448 × 448 (square, cropped from the middle) |",
    "| Gameplay | 1376, 748 | 448 × 252 |", "",
]
out = ROOT / "obs/scene-spec.md"
out.write_text("\n".join(lines), encoding="utf-8")
print("Wrote", out.relative_to(ROOT))
