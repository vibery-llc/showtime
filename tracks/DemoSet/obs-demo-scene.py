#!/usr/bin/env python3
"""Make the OBS scene for the home Tracks demo, once. Run it with OBS open:

    python3 -I tracks/DemoSet/obs-demo-scene.py

It adds a scene "SHOWTIME Demo" holding the existing "FaceCam - Mac" scene, the existing
"CQ18 Main Out" audio (the CQ18T's main mix, USB 23/24), and a new Browser Source
"SHOWTIME Lyrics" showing the presenter's lyrics band. If the scene is already there it changes
nothing. It never switches scenes, starts a stream or a recording, or touches another scene.
"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "spine/tools"))
import remote  # noqa: E402

SCENE, LYRICS = "SHOWTIME Demo", "SHOWTIME Lyrics"
NEEDS = frozenset({"GetSceneList", "GetInputList", "CreateScene", "CreateInput", "CreateSceneItem"})


def main():
    media = ROOT / "spine/obs/pages/media"
    connection = media / "connection.js"
    port, password = remote.load_connection(connection)
    key = json.loads((media / "presenter/settings.json").read_text())["outputKey"]
    obs = remote.Obs(port, password, allowed=NEEDS)
    scenes = {s["sceneName"] for s in obs.call("GetSceneList")["scenes"]}
    if SCENE in scenes:
        print(f'OBS already has the scene "{SCENE}"; nothing changed.')
        return
    inputs = {i["inputName"] for i in obs.call("GetInputList")["inputs"]}
    obs.call("CreateScene", {"sceneName": SCENE})
    for name in ("FaceCam - Mac", "CQ18 Main Out"):
        if name in scenes or name in inputs:
            obs.call("CreateSceneItem", {"sceneName": SCENE, "sourceName": name})
        else:
            print(f'  "{name}" is not in OBS; left out')
    url = f"http://127.0.0.1:8770/obs/pages/presenter-output.html?screen=lyrics#{key}"
    if LYRICS in inputs:
        obs.call("CreateSceneItem", {"sceneName": SCENE, "sourceName": LYRICS})
    else:
        obs.call("CreateInput", {"sceneName": SCENE, "inputName": LYRICS, "inputKind": "browser_source",
                                 "inputSettings": {"url": url, "width": 1920, "height": 1080, "reroute_audio": True}})
    print(f'OBS: made the scene "{SCENE}" (camera, CQ18 main mix, lyrics). It is not on Program until you pick it.')


if __name__ == "__main__":
    main()
