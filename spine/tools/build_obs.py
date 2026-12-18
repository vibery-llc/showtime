#!/usr/bin/env python3
"""Adds to OBS the scenes and page sources the show file names and OBS lacks. Open OBS first.

Run:  python3 tools/build_obs.py              says what it would add, and changes nothing
      python3 tools/build_obs.py --apply      asks, backs up the scene collection, then adds them

It reads the show file (tools/show.py), asks OBS which scenes and sources it has, and compares.
A scene counts as named by the show when a part of the plan uses it as its scene or as an
overlay, when one of the show's own keys targets it, or when it is listed under "scenes" with
the kit page it shows.

It only adds. A scene OBS lacks is created, and if the show file gives it a page, one browser
source named "<scene> page" is created inside it, muted, showing that page from this folder.
Anything that already exists is left exactly as it is: no scene, source or scene item is changed,
renamed, reordered or removed, and a scene OBS already has is given nothing, even when the show
file names a page for it. A new overlay scene is not placed on other scenes, because that would
change them; add it to the scenes that should show it by hand.

Before the first change it copies the scene collection file OBS is using to
<name>.before-kit-<time> beside it, as the installer does. If it cannot find that file it stops.

It sends OBS no request outside REQUESTS below, and none that starts or stops a stream or a
recording. It is run from a terminal on this computer; the phone remote cannot start it.

Another program can import the two steps. missing(show, port, password) only reads OBS and
returns what the show names that OBS lacks. add(adds, collection, port, password) takes that
list and the scene collection it was worked out against, backs up the scene collection file, and
then creates those items and nothing else. It stops first if OBS has changed scene collection.

Options: --apply adds what is missing (it asks first). --yes answers yes. --show-file PATH reads
another show file. --connection-file PATH reads OBS's port and password from another file.
--obs-config PATH is the OBS settings folder the backup is made in (default: this computer's).
"""
import argparse
import json
import sys
from pathlib import Path

import install
import remote as kit_remote
import show as showfile

ROOT = Path(__file__).resolve().parents[1]
# The only requests this program sends to OBS. tools/check.py holds this list to these names.
# Four read, two add, and SetInputMute is sent only for a page source this run has just made.
REQUESTS = frozenset({"GetSceneCollectionList", "GetSceneList", "GetInputList", "GetGroupList", "CreateScene", "CreateInput", "SetInputMute"})
# The four that read. missing() connects with these alone, so it cannot send one that changes OBS.
READS = frozenset(request for request in REQUESTS if request.startswith("Get"))


def wanted(show):
    """The scenes the show file names, in the order it names them: name -> {"page", "feed", "overlay", "by"}."""
    found = {}

    def name(scene, by, overlay=False):
        entry = found.setdefault(scene, {"page": None, "feed": None, "overlay": False, "by": by})
        entry["overlay"] = entry["overlay"] or overlay

    for n, part in enumerate(show.get("plan", [])):
        if "scene" in part:
            name(part["scene"], f"plan[{n}].scene")
        for i, overlay in enumerate(part.get("overlays", [])):
            name(overlay, f"plan[{n}].overlays[{i}]", overlay=True)
    for n, key in enumerate(show.get("keys", [])):
        name(key["target"], f"keys[{n}]", overlay=key["does"] == "overlay")
    for n, scene in enumerate(show.get("scenes", [])):
        name(scene["name"], f"scenes[{n}]")
        found[scene["name"]].update(page=scene["page"], feed=scene.get("feed"))
    return found


def compare(show, scenes, others):
    """What to add, what is left alone and what cannot be added.

    scenes is the names of the scenes OBS has; others is every other name OBS holds (inputs and groups).
    Returns (adds, left, cannot). adds is a list of {"scene", "page", "feed", "source", "overlay", "by"};
    "source" is None when no page source is to be made. left and cannot are lines to print."""
    adds, left, cannot, there = [], [], [], 0
    named = wanted(show)  # OBS keeps one set of names for scenes and sources, so every scene's name is kept for it before any page source is named
    for scene, entry in named.items():
        source = f"{scene} page"
        if scene in scenes:
            there += 1
            if entry["page"] and source not in others:
                left.append(f'"{scene}": OBS already has this scene, and an existing scene is never changed. The show file gives it the page '
                            f'{entry["page"]}, but it has no source named "{source}". Add that page to it by hand if you want it.')
        elif scene in others:
            cannot.append(f'"{scene}" ({entry["by"]}): OBS already has a source of that name that is not a scene. It was left as it is. Use another name in the show file.')
        else:
            add = dict(entry, scene=scene, source=source if entry["page"] else None)
            if entry["page"] and (source in others or source in scenes):
                add["source"] = None
                left.append(f'"{source}": OBS already has a source of that name, so it was left as it is and the new scene "{scene}" starts empty.')
            elif entry["page"] and source in named:
                add["source"] = None
                left.append(f'"{source}": the show file also names a scene of that name, so the name is kept for that scene and the new scene "{scene}" starts empty. '
                            f"Add the page {entry['page']} to it by hand, or use another name for one of them in the show file.")
            adds.append(add)
    if there:
        left.insert(0, f"{there} scene{'' if there == 1 else 's'} the show file names {'is' if there == 1 else 'are'} already in OBS.")
    return adds, left, cannot


def describe(add):
    if add["source"]:
        return f'scene "{add["scene"]}" with the page {add["page"]} (a source named "{add["source"]}"{", hidden until its key shows it" if add["overlay"] else ""})'
    if add["page"]:
        return f'scene "{add["scene"]}", empty'
    return f'scene "{add["scene"]}", empty: the show file names no page for it ({add["by"]})'


def page_settings(add):
    """A browser source like the kit's own (tools/build_collection.py): the page from this folder, 1920 x 1080."""
    url = (ROOT / "obs/pages" / add["page"]).as_uri() + (f"?feed={add['feed']}" if add["feed"] else "")
    return {"is_local_file": False, "url": url, "width": 1920, "height": 1080, "css": "", "restart_when_active": True, "shutdown": True, "reroute_audio": True}


def collection_file(config, name):
    """The file OBS keeps this scene collection in, found by the name inside it. None when there is none."""
    for path in sorted((Path(config) / "basic/scenes").glob("*.json")):
        try:
            if json.loads(path.read_text(encoding="utf-8")).get("name") == name:
                return path
        except (OSError, ValueError, AttributeError):
            continue
    return None


def missing(show, port, password):
    """What the show names that OBS lacks. It only asks OBS what it has: it sends no request that
    changes OBS, and it writes no file.

    Returns {"collection": the scene collection OBS is using, "adds": the list add() takes,
    "left": lines about what is left alone, "cannot": lines about what cannot be added}.
    Raises remote.ObsDown when OBS does not answer or refuses the password, and remote.ObsSaidNo
    or KeyError when OBS cannot say what it has, as while it is still starting."""
    obs = kit_remote.Obs(port, password, allowed=READS)
    try:
        collection = obs.call("GetSceneCollectionList")["currentSceneCollectionName"]
        scenes = [s["sceneName"] for s in obs.call("GetSceneList").get("scenes", [])]
        others = [i["inputName"] for i in obs.call("GetInputList").get("inputs", [])] + list(obs.call("GetGroupList").get("groups", []))
    finally:
        obs.close()
    adds, left, cannot = compare(show, set(scenes), set(others))
    return {"collection": collection, "adds": adds, "left": left, "cannot": cannot}


def add(adds, collection, port, password, config=None, say=print):
    """Create in OBS the items in adds, a list as missing() returns under "adds", and nothing else.
    collection is the scene collection that list was worked out against, as missing() returned it.
    If OBS is using another one by now, nothing is backed up or created.

    The scene collection file OBS is using is copied first, under config (the OBS settings folder;
    default: this computer's). If it cannot be found, nothing is created. A scene whose name OBS
    already has is refused by OBS and left as it is, and gets no page. say is called with one line
    for each thing done or refused.

    Returns {"collection": the one OBS is using now, "switched": True when that is not the one
    given, "backup": the copy's path, or None when none was made, "scenes" and "sources": how many
    were created, "lost": True when the connection to OBS ended part-way}.
    Raises remote.ObsDown when OBS cannot be asked which scene collection it is using."""
    result = {"collection": None, "switched": False, "backup": None, "scenes": 0, "sources": 0, "lost": False}
    if not adds:
        return result
    obs = kit_remote.Obs(port, password, allowed=REQUESTS)
    try:
        try:
            result["collection"] = obs.call("GetSceneCollectionList")["currentSceneCollectionName"]
        except (kit_remote.ObsSaidNo, KeyError):
            return result
        if result["collection"] != collection:
            result["switched"] = True
            return result
        # The backup comes before the first request that changes OBS. Without it, nothing is added.
        kept = collection_file(config or install.obs_config_dir(), result["collection"])
        result["backup"] = install.backup(kept) if kept else None
        if not result["backup"]:
            return result
        say(f"Backed up the scene collection to {result['backup'].name}, beside the original.")
        try:
            for item in adds:
                try:
                    obs.call("CreateScene", {"sceneName": item["scene"]})
                except kit_remote.ObsSaidNo:
                    say(f'  ! OBS would not add the scene "{item["scene"]}". Something of that name may have been made meanwhile. It was left as it is.')
                    continue
                result["scenes"] += 1
                say(f'  added scene "{item["scene"]}"')
                if not item["source"]:
                    continue
                try:
                    obs.call("CreateInput", {"sceneName": item["scene"], "inputName": item["source"], "inputKind": "browser_source",
                                             "inputSettings": page_settings(item), "sceneItemEnabled": not item["overlay"]})
                except kit_remote.ObsSaidNo:
                    say(f'  ! OBS would not add the source "{item["source"]}", so the scene "{item["scene"]}" is empty. Add the page {item["page"]} to it by hand.')
                    continue
                result["sources"] += 1
                say(f'  added source "{item["source"]}"')
                try:
                    obs.call("SetInputMute", {"inputName": item["source"], "inputMuted": True})
                except kit_remote.ObsSaidNo:
                    say(f'  ! OBS would not mute "{item["source"]}". The kit\'s pages make no sound, so this is safe to leave.')
        except kit_remote.ObsDown:
            result["lost"] = True
    finally:
        obs.close()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="add what is missing (default: only say what would be added)")
    parser.add_argument("--yes", action="store_true", help="with --apply, do not ask first")
    parser.add_argument("--show-file", type=Path, default=showfile.PATH, help="the show file (default: obs/pages/media/show.json)")
    parser.add_argument("--connection-file", type=Path, default=ROOT / "obs/pages/media/connection.js", help="where OBS's port and password are read from")
    parser.add_argument("--obs-config", type=Path, help="OBS settings folder, where the backup is made (default: this computer's)")
    args = parser.parse_args()

    print(f"Streamer Kit: build OBS from the show file\n  show file: {args.show_file}")
    try:
        show = showfile.load(args.show_file, kit_remote.load_keys())
    except showfile.ShowError as error:
        print(f"\nThe show file is not valid, so nothing was done.\n  {error}")
        return 1
    if show is None:
        print(f"\nThere is no show file there, so there is nothing to build. Copy {showfile.EXAMPLE.relative_to(ROOT)} there and edit it first.")
        return 1
    try:
        port, password = kit_remote.load_connection(args.connection_file)
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        print(f"\nOBS's connection details were not found in {args.connection_file}.\nClose OBS and run Install Streamer Kit first.")
        return 1

    down = lambda reason: ("\nOBS refused the password. Close OBS and run Install Streamer Kit again." if reason == "password"
                           else f"\nOBS is not answering on port {port}. Open OBS and run this again.")
    try:
        found = missing(show, port, password)
    except kit_remote.ObsDown as error:
        print(down(error.reason))
        return 1
    except (kit_remote.ObsSaidNo, KeyError) as error:
        print(f"\nOBS could not say what it has ({error}). It may still be starting. Nothing was changed.")
        return 1
    print(f"  OBS scene collection: {found['collection']}\n")

    adds, left, cannot = found["adds"], found["left"], found["cannot"]
    if adds:
        print(("Will add to OBS:" if args.apply else "Would add to OBS:") + "".join(f"\n  + {describe(item)}" for item in adds))
    if left:
        print("Left exactly as they are:" + "".join(f"\n  = {line}" for line in left))
    if cannot:
        print("Cannot add:" + "".join(f"\n  ! {line}" for line in cannot))
    if not adds:
        print("\nThere is nothing to add: OBS has every scene the show file names. Nothing was changed.")
        return 0
    if not args.apply:
        print("\nNothing was changed. Run again with --apply to add them. The scene collection is backed up first.")
        return 0
    if not install.ask("\nAdd these to OBS?", args.yes, default=False):
        print("Nothing was changed.")
        return 0

    config = args.obs_config or install.obs_config_dir()
    print()
    try:
        done = add(adds, found["collection"], port, password, config)
    except kit_remote.ObsDown as error:
        print(down(error.reason).lstrip() + " Nothing was changed.")
        return 1
    if done["switched"]:
        print(f'OBS has changed to the scene collection "{done["collection"]}" since this was checked against "{found["collection"]}".\n'
              "Nothing was changed. Run this again to check the scene collection OBS is using now.")
        return 1
    if not done["backup"]:
        print(f'The file for the scene collection "{done["collection"] or found["collection"]}" was not found under {Path(config) / "basic/scenes"}, so it could not be backed up.\n'
              "Nothing was changed. In OBS, use Scene Collection > Export to keep a copy, check --obs-config, and run this again.")
        return 1
    if done["lost"]:
        print(f"\nThe connection to OBS was lost. Added so far: {done['scenes']} scenes and {done['sources']} sources. Run this again to see what is still missing.")
        return 1
    print(f"\nDone. Added {done['scenes']} scene{'' if done['scenes'] == 1 else 's'} and {done['sources']} page source{'' if done['sources'] == 1 else 's'}. Nothing OBS already had was changed.")
    if any(item["overlay"] for item in adds):
        print("A new overlay scene is not on any other scene yet. Add it by hand to each scene that should show it (Sources > + > Scene).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
