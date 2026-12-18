#!/usr/bin/env python3
"""Writes obs/scene-collection/collection.template.json from the scene list below.

The template holds no devices, accounts or absolute paths. Page addresses start with
${KIT_URL}; tools/prepare.py swaps that for this folder's location on your machine.
Run: python3 tools/build_collection.py
"""
import json
import uuid
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
NAMESPACE = uuid.UUID("6f1d3c52-7a0e-4d7b-9a53-5d0f3f1b9c11")  # fixed, so rebuilds give the same ids

# (scene name, page, text for the page address)
SCENES = [
    ("Starting Soon", "starting-soon", {"title": "Your show title", "minutes": "5"}),
    # No guide=1: the page sits on top, so its labels would cover the streamer's sources.
    # The empty windows show placeholder cards from underneath instead (PLACEHOLDERS below).
    ("Host", "host", {"title": "Your show title"}),
    ("Watch / Discuss", "watch-discuss", {}),
    ("Gameplay", "gameplay", {}),
    ("Screen Share", "screen-share", {}),
    ("Break", "break", {}),
    ("Closing", "closing", {}),
    ("Safe Scene", "safe", {}),
]
# Overlay scenes. A name starting "LT: " becomes a toggle key on the Stream Deck profiles.
OVERLAYS = [
    ("LT: Host", "lower-third", {"name": "Host name", "title": "Your ministry"}),
    # feed=guest: the guest's page takes the show's words kept under "guest", never the host's (under "lower-third").
    ("LT: Guest", "lower-third", {"name": "Guest name", "title": "Guest", "tone": "reverse", "feed": "guest"}),
    ("LT: Prompt", "discussion-prompt", {}),
    ("LT: Alert", "stream-alert", {"kind": "joined", "name": "Viewer name"}),
    ("LT: Run sheet", "run-sheet", {"current": "1"}),
]
CLIP_WINDOW = {"x": 96.0, "y": 96.0, "scale": 1248 / 1920}  # 1248 x 702, see scene-spec.md
# One camera for every scene. The streamer adds it once to the Camera scene; each frame scene
# shows that scene in its camera window, scaled to cover the window and cropped to it.
CAMERA = "Camera"
CAMERA_WINDOWS = {  # scene: (x, y, width, height), see scene-spec.md
    "Host": (0, 0, 1920, 1080),
    "Watch / Discuss": (1376, 96, 448, 448),
    "Gameplay": (1376, 748, 448, 252),
    "Screen Share": (1504, 96, 320, 320),
}
SCREEN_WINDOW = {"x": 96.0, "y": 96.0, "scale": 1376 / 1920}  # 1376 x 774
# Cards at the bottom of a window: any source the streamer adds above them covers them.
# (source name, scene, window, text for the page address). The camera's card lives in the Camera scene.
PLACEHOLDERS = [
    ("Clip placeholder", "Watch / Discuss", CLIP_WINDOW,
     {"eyebrow": "Clip", "title": "Your clip goes here", "note": "Add your clip in this scene, below the page."}),
    ("Game placeholder", "Gameplay", {"x": 0.0, "y": 0.0, "scale": 1.0},
     {"eyebrow": "Gameplay", "title": "Your game goes here", "note": "Add a Game Capture in this scene, below the page."}),
    ("Screen placeholder", "Screen Share", SCREEN_WINDOW,
     {"eyebrow": "Screen share", "title": "Your screen goes here", "note": "Add a Window Capture of your browser, or a Display Capture, below the page."}),
]
# Which scenes each overlay is placed on. The overlay scene stays shown there; the page inside it
# starts hidden. Show or hide that page to toggle the overlay. This reaches program output at once,
# including in Studio Mode with scene duplication, and stays in step across scenes.
OVERLAY_ON = ["Host", "Watch / Discuss", "Gameplay", "Screen Share"]
# The Stage look: one stage-overlay.html source in each of these scenes, above the scene's page and below the overlays. It draws only when
# kit.config.js says look: "stage"; with the flat look it stays empty and loads no three.js, so the
# same collection serves both looks. (source name, scene, text for the page address.) scene tells
# the page which scene it sits in; the name, the parts, the clock and the question come from the
# show file's plan while tools/remote.py runs, and from this address when it does not.
# Watch / Discuss has no room for the name sign or the run sheet strip beside its two windows, so
# there the tally and the prompt plate sit in the band under the clip.
STAGE = [
    ("Stage: Host", "Host",
     {"scene": "Host", "pieces": "sign,strip,tally,prompt,shutter", "name": "Host name", "prompt": "0"}),
    ("Stage: Watch / Discuss", "Watch / Discuss",
     {"scene": "Watch / Discuss", "pieces": "tally,prompt,bezel,shutter", "bezel": "1376,96,448,448", "move": "tally:0:820,prompt:0:95", "prompt": "0"}),
    ("Stage: Gameplay", "Gameplay",
     {"scene": "Gameplay", "pieces": "sign,strip,tally,prompt,bezel,shutter", "bezel": "1376,748,448,252", "move": "prompt:0:-300", "name": "Host name", "prompt": "0"}),
]


def uid(name):
    return str(uuid.uuid5(NAMESPACE, name))


def page_source(name, page, params):
    query = ("?" + urlencode(params)) if params else ""
    return {
        "name": name, "uuid": uid(name), "id": "browser_source", "versioned_id": "browser_source",
        "settings": {
            "is_local_file": False, "url": "${KIT_URL}/obs/pages/%s.html%s" % (page, query),
            "width": 1920, "height": 1080, "css": "",
            # Reload when shown, so each page plays its entrance. Audio stays under OBS's control.
            "restart_when_active": True, "shutdown": True, "reroute_audio": True,
        },
        "mixers": 0, "volume": 0.0, "muted": True, "enabled": True, "monitoring_type": 0, "hotkeys": {},
    }


def window_item(source_name, item_id, window):
    entry = item(source_name, item_id)
    entry["locked"] = False
    entry["pos"] = {"x": window["x"], "y": window["y"]}
    entry["scale"] = {"x": window["scale"], "y": window["scale"]}
    return entry


def camera_item(item_id, window):
    x, y, width, height = window
    entry = item(CAMERA, item_id)
    entry["locked"] = False
    entry["pos"] = {"x": float(x), "y": float(y)}
    # Scale to outer bounds (2), centred (0), cropped to the bounds: fills the window, no bars.
    entry.update({"bounds_type": 2, "bounds_align": 0, "bounds": {"x": float(width), "y": float(height)}, "crop_to_bounds": True})
    return entry


def item(source_name, item_id, visible=True):
    return {
        "name": source_name, "source_uuid": uid(source_name), "visible": visible, "locked": True, "id": item_id,
        "pos": {"x": 0.0, "y": 0.0}, "scale": {"x": 1.0, "y": 1.0}, "rot": 0.0, "align": 5,
        "bounds_type": 0, "bounds_align": 0, "bounds": {"x": 0.0, "y": 0.0},
        "crop_left": 0, "crop_right": 0, "crop_top": 0, "crop_bottom": 0,
    }


def scene(name, items):
    return {
        "name": name, "uuid": uid(name), "id": "scene", "versioned_id": "scene",
        "settings": {"id_counter": len(items), "custom_size": False, "items": items},
        "mixers": 0, "volume": 1.0, "muted": False, "enabled": True, "monitoring_type": 0, "hotkeys": {},
    }


sources = []
for name, page, params in OVERLAYS:
    source = name + " page"
    sources.append(page_source(source, page, params))
    sources.append(scene(name, [item(source, 1, visible=False)]))
sources.append(page_source(CAMERA + " page", "placeholder", {}))
sources.append(scene(CAMERA, [item(CAMERA + " page", 1)]))
for name, _, _, params in PLACEHOLDERS:
    sources.append(page_source(name, "placeholder", params))
for name, _, params in STAGE:
    sources.append(page_source(name, "stage-overlay", params))
for name, page, params in SCENES:
    source = name + " page"
    sources.append(page_source(source, page, params))
    # OBS draws items in list order, so a source listed before the page sits under its frame.
    items = []
    for card, in_scene, window, _ in PLACEHOLDERS:
        if in_scene == name:
            items.append(window_item(card, len(items) + 1, window))
    if name in CAMERA_WINDOWS:
        items.append(camera_item(len(items) + 1, CAMERA_WINDOWS[name]))
    items.append(item(source, len(items) + 1))
    for stage, in_scene, _ in STAGE:   # just above the scene's page and below the overlays, so a flat overlay turned on is never hidden
        if in_scene == name:
            items.append(item(stage, len(items) + 1))
    if name in OVERLAY_ON:
        for overlay, _, _ in OVERLAYS:
            items.append(item(overlay, len(items) + 1))
    sources.append(scene(name, items))

collection = {
    "name": "Streamer Kit", "sources": sources, "groups": [],
    "scene_order": [{"name": n} for n, _, _ in SCENES] + [{"name": n} for n, _, _ in OVERLAYS] + [{"name": CAMERA}],
    "current_scene": "Safe Scene", "current_program_scene": "Safe Scene",
    "canvases": [], "current_transition": "Fade", "transition_duration": 300, "transitions": [],
    "quick_transitions": [], "saved_projectors": [], "modules": {},
    "resolution": {"x": 1920, "y": 1080}, "version": 2,
}
out = ROOT / "obs/scene-collection/collection.template.json"
out.write_text(json.dumps(collection, indent=2) + "\n", encoding="utf-8")
print("Wrote", out.relative_to(ROOT), "-", len(SCENES), "scenes,", len(OVERLAYS), "overlays")
