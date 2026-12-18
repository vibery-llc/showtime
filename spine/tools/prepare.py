#!/usr/bin/env python3
"""Makes an importable scene collection for this machine. It does not touch OBS.

Run it after you extract or move the kit:  python3 tools/prepare.py
Then in OBS: Scene Collection > Import, and choose obs/scene-collection/Streamer-Kit.import.json
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Prefer the collection saved by OBS itself; fall back to the hand-built template.
exported = ROOT / "obs/scene-collection/exports/Streamer-Kit.collection.json"
source = exported if exported.is_file() else ROOT / "obs/scene-collection/collection.template.json"
template = source.read_text(encoding="utf-8")
out = ROOT / "obs/scene-collection/Streamer-Kit.import.json"
out.write_text(template.replace("${KIT_URL}", ROOT.as_uri()), encoding="utf-8")
print("Prepared:", out, "from", source.relative_to(ROOT))
print("Kit controls dock address (Docks > Custom Browser Docks):", (ROOT / "obs/pages/controls.html").as_uri())
print("If you move the folder, run this again and re-import.")
