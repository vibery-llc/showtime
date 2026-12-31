#!/usr/bin/env python3
"""Put a Tracks set into the SHOWTIME presenter, and make the presenter follow Tracks over MIDI.

    python3 -I tracks/DemoSet/seed-presenter.py "$HOME/Music/SHOWTIME Demo Set"

For each song folder with a lyrics.txt, it imports the song into the presenter library unless a song
with that title is already there, and adds it to the service unless the service already has it.
Then it sets the presenter's MIDI input to "SHOWTIME Tracks" in index mode (note n shows slide n+1
of the song that is live). Nothing is removed. Talks only to the spine on this Mac.
"""
import json
import os
import pathlib
import sys
import urllib.request

# A test spine elsewhere: SHOWTIME_SPINE=http://127.0.0.1:8790 SHOWTIME_TOKEN_FILE=/path/remote.json
SPINE = os.environ.get("SHOWTIME_SPINE", "http://127.0.0.1:8770")
TOKEN_FILE = pathlib.Path(os.environ.get("SHOWTIME_TOKEN_FILE")
                          or pathlib.Path(__file__).resolve().parents[2] / "spine/obs/pages/media/remote.json")


def call(path, body=None, raw=None):
    token = json.loads(TOKEN_FILE.read_text())["token"]
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    request = urllib.request.Request(SPINE + path, data=data, headers={"X-Kit-Token": token,
                                     "Content-Type": "text/plain" if raw is not None else "application/json"})
    with urllib.request.urlopen(request, timeout=10) as answer:
        return json.loads(answer.read())


def main(folder):
    folder = pathlib.Path(folder).expanduser()
    songs = sorted((d for d in folder.iterdir() if (d / "lyrics.txt").is_file()), key=lambda d: d.name)
    if not songs:
        sys.exit(f"No song folders with lyrics.txt in {folder}")
    state = call("/api/presenter")
    library = {s["title"]: s["id"] for s in state["library"]}
    in_service = {i.get("songId") for i in state["service"]["items"]}
    for song in songs:
        manifest = json.loads((song / "song.json").read_text()) if (song / "song.json").is_file() else {}
        title = manifest.get("title") or song.name
        if title not in library:
            made = call(f"/api/presenter/import?kind=song&name={urllib.parse.quote(song.name)}.txt",
                        raw=(song / "lyrics.txt").read_bytes())
            library[title] = made["made"]
            print(f"imported {title}")
        if library[title] not in in_service:
            call("/api/presenter", {"command": "service.add", "type": "song", "songId": library[title]})
            in_service.add(library[title])
            print(f"added {title} to the service")
    call("/api/presenter", {"command": "settings.save", "settings": {"midi": {
        "input": "SHOWTIME Tracks", "inputMode": "index", "inputChannel": 0, "slideFrom": "note", "base": 0}}})
    print("presenter MIDI in: SHOWTIME Tracks, index mode (note n = slide n+1)")


if __name__ == "__main__":
    import urllib.parse
    main(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path.home() / "Music/SHOWTIME Demo Set")
