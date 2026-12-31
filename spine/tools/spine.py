#!/usr/bin/env python3
"""Streamer Kit as one program: the Stage app, the mixer and the presentations behind one address.

Run:  python3 tools/spine.py --lan     (install.py sets it to start at login and come back if it stops)

It is tools/remote.py and tools/mixer.py in one process, on the Stage app's port (8770), with one
pairing token. It adds four things neither had:

- Following by scene. While a scene that holds the camera scene ("Worship cams") is on Program,
  following is on; when none is, it is off, and the camera on screen stays up. It acts only when
  Program changes, so a switch flipped by hand holds until the next change. follow.auto in the
  mixer file turns this off.
- Health. GET /api/health (paired) says in one answer whether OBS answers, which scene is on
  air, whether the mixer is heard, whether following is on and on which camera, whether each
  camera is sending a picture or only black, whether the show file is valid, and whether ffmpeg,
  LibreOffice and Swift are there. "problems" lists what is wrong in plain words. GET /api/ping
  answers with no token, so a page that is not served from here (the OBS dock's own file) can
  tell whether this program is running.
- One list of actions. Every call that changes something is one of ACTIONS, with a name, what it
  does and how much it can change on air. GET /api/actions lists them, for the deck, voice and
  agents. This is the start of SHOWTIME's command bus (CTRL-01); the policy gate is not here yet.
- A journal. Each of those calls is added to journal.jsonl in ~/Library/Logs/Streamer Kit: when,
  which action, from where (X-Kit-Source: page, deck, phone, voice or agent), what was asked and
  the answer's status. No token or password is ever written to it.

GET /dock?pass=... opens the app on this computer with the pairing token, for the OBS dock. It
needs the dock secret from media/server.js (not the page pass, which /presentation-output hands
to any local caller), over loopback, with this program's own Host. GET /obs/pages/controls.html?token=... serves Kit controls (the Setup tab)
with OBS's connection put in the page, only over loopback and only with the pairing token, since
that page talks to OBS itself.

If the mixer file is not valid, the Stage app runs without the mixer and /api/health says why.
Stopping this program while following is on leaves the camera on screen up.
"""
import argparse
import base64
import hmac
import secrets
import io
import json
import os
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
import zlib
from pathlib import Path
from urllib.parse import parse_qs

from follow import usable
import calls as callnames
import decide
import midi
import mixer
import presentations
import pco
import presenter
import prop_follow
import remote
import station

ROOT = Path(__file__).resolve().parents[1]
LOGS = Path.home() / "Library/Logs/Streamer Kit"
JOURNAL_MOST = 5 * 1024 * 1024   # bytes; the journal is moved to journal.1.jsonl past this
ASKED_MOST = 2048                # letters of what was asked that the journal keeps
LOOK_EVERY = 3.0                 # seconds between health looks
PROGRAM_EVERY = 0.5              # seconds between looks at Program, for following by scene
BLACK = 3                        # a picture whose brightest pixel is below this (of 255) is black. A camera with no feed is
                                 # exactly 0; a working camera in a dim room measured 7 to 22, so 12 called dim cameras black.
BLACK_LOOKS = 2                  # looks in a row a camera must be black before it counts, so one dark frame cuts nothing
SOURCES = ("page", "deck", "phone", "voice", "agent", "panel")
FRAMES_MOST = 24                 # names one GET /api/frames may ask for
FRAME_WIDTHS = (64, 960)         # the smallest and largest width a frame may be asked at
FRAME_KEEP = 0.6                 # seconds a frame is shared between panels before OBS is asked again
# The Service Panel spike (obs/pages/panel.html). Served like the Stage app's own files.
remote.FILES["/obs/pages/panel.html"] = ("obs/pages/panel.html", "text/html; charset=utf-8")
remote.FILES["/obs/pages/takes.js"] = ("obs/pages/takes.js", "text/javascript; charset=utf-8")
# The one app: the top bar every station shares, and the Status station (tools/station.py).
remote.FILES["/obs/pages/sharing-rehearsal.js"] = ("obs/pages/sharing-rehearsal.js", "text/javascript; charset=utf-8")
remote.FILES["/obs/pages/topbar.js"] = ("obs/pages/topbar.js", "text/javascript; charset=utf-8")
remote.FILES["/obs/pages/status.html"] = ("obs/pages/status.html", "text/html; charset=utf-8")
remote.FILES["/obs/pages/status-rows.js"] = ("obs/pages/status-rows.js", "text/javascript; charset=utf-8")
remote.FILES["/obs/pages/status.css"] = ("obs/pages/status.css", "text/css; charset=utf-8")
remote.FILES["/obs/pages/tracks.html"] = ("obs/pages/tracks.html", "text/html; charset=utf-8")
remote.FILES["/obs/pages/tracks.css"] = ("obs/pages/tracks.css", "text/css; charset=utf-8")
remote.FILES["/obs/pages/tracks.js"] = ("obs/pages/tracks.js", "text/javascript; charset=utf-8")
# The presenter (tools/presenter.py): the operator's page, and the page each screen shows.
remote.FILES["/obs/pages/presenter.html"] = ("obs/pages/presenter.html", "text/html; charset=utf-8")
remote.FILES["/obs/pages/presenter.js"] = ("obs/pages/presenter.js", "text/javascript; charset=utf-8")
remote.FILES["/obs/pages/presenter-output.html"] = ("obs/pages/presenter-output.html", "text/html; charset=utf-8")
remote.FILES["/obs/pages/chords.js"] = ("obs/pages/chords.js", "text/javascript; charset=utf-8")
for asset, mime in (("html", "text/html"), ("css", "text/css"), ("js", "text/javascript")):
    path = "obs/pages/looks." + asset
    remote.FILES["/" + path] = (path, mime + "; charset=utf-8")
# Every call that changes something. (method, path) -> (name, what it does, risk on air).
# Risk: "none" changes nothing on air, "low" changes words or settings, "air" changes what is on air.
ACTIONS = {
    ("POST", "/api/press"): ("key.press", "Press one of the kit's keys: a scene, an overlay, the mic, Take or an input.", "air"),
    ("POST", "/api/rundown"): ("rundown.step", "Start, move or clear the run of the show.", "air"),
    ("POST", "/api/safe"): ("safe.scene", "Put the Safe Scene on air at once.", "air"),
    ("POST", "/api/plan"): ("plan.draft", "Work on a draft of the plan. Saves nothing.", "none"),
    ("PUT", "/api/show"): ("show.save", "Save the show file.", "low"),
    ("POST", "/api/mixer"): ("mixer.change", "Switch following, or change a channel, a camera's line, a follow setting or the model.", "air"),
    ("POST", "/api/presentation"): ("presentation.change", "Change the slides or which one is live.", "air"),
    ("POST", "/api/presentation/import"): ("presentation.import", "Import a PowerPoint into the slides.", "low"),
    ("POST", "/api/presenter"): ("presenter.change", "Change the songs, the service, or what is on the screens.", "air"),
    ("POST", "/api/presenter/import"): ("presenter.import", "Import a song, a Bible, a PowerPoint, a picture or a video.", "low"),
    ("POST", "/api/presenter/plan"): ("presenter.plan", "Make the next Planning Center plan the service. It replaces the service and clears the screens.", "air"),
    ("PUT", "/api/calls"): ("calls.save", "Save the call names said for scenes and cameras.", "low"),
    ("POST", "/api/scene"): ("scene.put", "Put one scene up: on Preview with Studio Mode on, else on Program.", "air"),
    ("POST", "/api/camera"): ("camera.take", "Put one camera up in the camera scene by hand. Following goes off.", "air"),
    ("POST", "/api/station"): ("station.change", "Switch every station between Practice and OBS control, tick the before-going-live list, or say the stream was watched.", "low"),
}
NOT_RECORDED = {"/api/presentation/import", "/api/presenter/import"}   # its body is a file: only its size is written down


# ---- the journal ----
class Journal:
    def __init__(self, path):
        self.path, self.lock = Path(path), threading.Lock()

    def write(self, entry):
        line = json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n"
        with self.lock:
            try:
                self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                if self.path.exists() and self.path.stat().st_size > JOURNAL_MOST:
                    os.replace(self.path, self.path.with_name(self.path.stem + ".1.jsonl"))
                fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                with os.fdopen(fd, "a", encoding="utf-8") as out:
                    out.write(line)
            except OSError:
                pass   # a journal that cannot be written never stops a call


# ---- pictures ----
def brightest(data_url):
    """The brightest channel value (0-255) in a PNG screenshot from OBS, or None if it cannot be read."""
    try:
        raw = base64.b64decode(data_url.split(",", 1)[1])
        if raw[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        at, idat, width, height, depth, kind = 8, b"", 0, 0, 0, 0
        while at < len(raw):
            length, name = struct.unpack(">I4s", raw[at:at + 8])
            body = raw[at + 8:at + 8 + length]
            if name == b"IHDR":
                width, height, depth, kind = struct.unpack(">IIBB", body[:10])
            elif name == b"IDAT":
                idat += body
            at += 12 + length
        if depth != 8 or kind not in (2, 6):
            return None
        step = 4 if kind == 6 else 3
        rows, stride, prior, most = zlib.decompress(idat), width * step, bytearray(width * step), 0
        for y in range(height):
            line = rows[y * (stride + 1):(y + 1) * (stride + 1)]
            mode, cur = line[0], bytearray(line[1:])
            for x in range(stride):
                a = cur[x - step] if x >= step else 0
                b, c = prior[x], prior[x - step] if x >= step else 0
                if mode == 1:
                    cur[x] = (cur[x] + a) & 255
                elif mode == 2:
                    cur[x] = (cur[x] + b) & 255
                elif mode == 3:
                    cur[x] = (cur[x] + (a + b) // 2) & 255
                elif mode == 4:
                    p = a + b - c
                    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                    cur[x] = (cur[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
            most = max([most] + [cur[x] for x in range(stride) if step == 3 or x % 4 != 3])
            prior = cur
        return most
    except Exception:
        return None


def tool_found(name):
    if name == "ffmpeg":
        return bool(shutil.which("ffmpeg"))
    if name == "libreoffice":
        return bool(shutil.which("soffice")) or os.path.isfile("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    if name == "swift":
        return os.path.isfile("/usr/bin/swift")
    return False


# ---- the server ----
class Server(mixer.Server):
    mixer = None
    mixer_error = None      # why there is no mixer, when there is none
    journal = None
    health = None           # the last look, from Spine.look
    started = 0.0
    version = ""
    connection_file = None  # OBS's port and password, for the Setup tab
    dock_pass = None        # what /dock needs; written only to media/server.js
    frames_obs = None       # a connection to OBS for thumbnails only (GET /api/frames)
    calls_file = None       # the call names said for scenes and cameras (tools/calls.py)
    presenter = None        # the songs, the service and the screens (tools/presenter.py)
    presenter_error = None  # why there is no presenter, when there is none
    station = None          # what every station shares (tools/station.py)
    output_obs = None       # a connection to OBS that only asks whether it is streaming and recording
    pco_base = pco.BASE     # Planning Center's address; the tests use a stand-in

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.frames_kept = {}               # (name, width): (when, picture), shared by every panel
        self.deciding = threading.Lock()    # held while the model answers POST /api/decide
        self.presenter_import = threading.Lock()   # one PowerPoint renders at a time

    def unpaired(self, address, wrong):
        if self.mixer is None:
            return remote.Server.unpaired(self, address, wrong)
        return mixer.Server.unpaired(self, address, wrong)


# Takes the Cameras page sends only in OBS control; see do_POST.
LIVE_TAKES = ("/api/camera", "/api/scene", "/api/press", "/api/rundown")

class Handler(mixer.Handler):
    """The Stage app's calls and the mixer's, on one port, each change written to the journal."""
    server_version = "StreamerKit"

    def send_response(self, code, message=None):
        self.status = code
        super().send_response(code, message)

    def _send(self, status, body, content_type, extra=()):
        # The app shows the mixer and the presentations inside its own tabs, so a page from here may frame another page from here.
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "no-referrer")
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _mixer_path(self, path):
        return path in mixer.CALLS or path == mixer.PAGE

    def _no_mixer(self):
        return self._json(503, {"error": "The mixer is not running: " + (self.server.mixer_error or "it did not start.")})

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/ping":
            return self._send(200, json.dumps({"ok": True, "app": "Streamer Kit"}).encode(), "application/json",
                              [("Access-Control-Allow-Origin", "null")] if self.headers.get("Origin") == "null" else [])
        if path == "/dock":
            # The dock's own file page (obs/pages/dock.html) reads the dock secret from media/server.js,
            # which only this user can read, and sends it here. It is not the page pass: /presentation-output
            # hands the page pass to any local caller, so it must never be enough to get the token.
            given = parse_qs(self.path.partition("?")[2]).get("pass", [""])[0]
            local = remote.loopback_with_pass(self.client_address[0], self.headers.get("Host"), self.headers.get("Origin"),
                                              self.server.page_pass, self.server.server_address[1], self.server.page_pass)
            if not local or not self.server.dock_pass or not hmac.compare_digest(given.encode("utf-8", "replace"), self.server.dock_pass.encode("utf-8")):
                return self._json(403, {"error": "Open the dock on the OBS computer."})
            return self._send(302, b"", "text/plain", [("Location", remote.STAGE + "?dock=1#" + self.server.token)])
        if path == "/obs/pages/controls.html":
            return self._setup()
        if path.startswith("/api/presenter"):
            return self._presenter_get(path)
        if path == "/api/frames":
            return self._frames() if self._paired() else None
        if path == "/api/calls":
            return self._calls_get() if self._paired() else None
        if path == "/api/station":
            if not self._paired():
                return
            return self._station_get() if self.server.station is not None else self._json(503, {"error": "The stations are not running."})
        if path in ("/api/health", "/api/actions"):
            if not self._paired():
                return
            if path == "/api/actions":
                return self._json(200, {"actions": [{"name": n, "method": m, "path": p, "does": d, "risk": r} for (m, p), (n, d, r) in ACTIONS.items()]})
            return self._json(200, current_health(self.server))
        if self._mixer_path(path):
            if self.server.mixer is None and path in mixer.CALLS:
                return self._no_mixer() if self._paired() else None
            return mixer.Handler.do_GET(self)
        return remote.Handler.do_GET(self)

    def _frames(self):
        """GET /api/frames?n=<source>&n=...&w=<width>: a JPEG of each source as OBS draws it now
        (a scene, a camera, anything with a name), for the Service Panel's thumbnails. It asks OBS
        on its own connection, which may send no other request, so a thumbnail never waits on a cut
        and a cut never waits on a thumbnail. A source OBS has no picture of comes back null."""
        query = parse_qs(self.path.partition("?")[2])
        names = [name for name in query.get("n", []) if name][:FRAMES_MOST]
        try:
            width = min(max(int(query.get("w", ["320"])[0]), FRAME_WIDTHS[0]), FRAME_WIDTHS[1])
        except ValueError:
            width = 320
        obs = self.server.frames_obs
        if obs is None:
            return self._json(503, {"error": "OBS's connection details were not found, so there are no pictures."})
        frames, now, kept = {}, time.time(), self.server.frames_kept
        for name in names:
            had = kept.get((name, width))
            if had and now - had[0] < FRAME_KEEP:   # another panel asked a moment ago: OBS draws it once
                frames[name] = had[1]
                continue
            try:
                data = obs.call("GetSourceScreenshot", {"sourceName": name, "imageFormat": "jpeg", "imageWidth": width, "imageCompressionQuality": 55}).get("imageData")
            except (remote.ObsDown, remote.ObsSaidNo):
                data = None
            frames[name] = data if isinstance(data, str) and data.startswith("data:image/") else None
            kept[(name, width)] = (now, frames[name])
        if len(kept) > 4 * FRAMES_MOST:
            for key in [key for key, (at, _) in list(kept.items()) if now - at >= FRAME_KEEP]:
                kept.pop(key, None)
        return self._json(200, {"frames": frames, "width": width, "at": time.time()})

    # ---- call names and the decision model ----
    def _call_sheet(self):
        """(sheet, problems, error): every scene and camera with its call name, from what OBS and the mixer have now."""
        state = self.server.remote.state()
        made = self.server.mixer
        cam_scene = made.data["cameraScene"] if made else None
        scenes = [s for s in state.get("scenes", []) if not s.startswith("LT: ") and s != cam_scene] if state.get("connected") else []
        cameras = made.cameras.names() if made else []
        try:
            entries, error = callnames.load(self.server.calls_file), None
        except ValueError as problem:
            entries, error = {}, str(problem)
        listed = callnames.sheet(scenes, cameras, entries)
        shows = made.data["cameras"] if made else {}
        for entry in listed:
            if entry["kind"] == "camera":
                entry["shows"] = shows.get(entry["name"], "")
        return listed, callnames.check(listed), error

    def _station_view(self):
        """The Status station's view and the top bar's: tools/station.py, given what the spine knows."""
        server = self.server
        try:
            run = server.rundown(server.sync()[0])
        except Exception:
            run = None   # the service order cannot be drawn: the stations still get the rest
        made = server.presenter
        try:
            state = made.state() if made is not None else None
        except Exception:
            state = None
        return server.station.view(current_health(server), run, state, server.presenter_error)

    def _station_get(self):
        return self._json(200, self._station_view())

    def _station_change(self):
        try:
            asked = self._asked(4096)
            self.server.station.change(asked)
        except ValueError as error:
            return self._json(400, {"error": str(error) if isinstance(error, station.StationError) else "That is not a station action."})
        return self._json(200, self._station_view())

    def _calls_get(self):
        listed, problems, error = self._call_sheet()
        return self._json(200, {"calls": listed, "problems": problems, "error": error})

    def _calls_put(self):
        try:
            entries = callnames.clean(self._asked(64 * 1024))
        except ValueError as error:
            return self._json(400, {"error": str(error) or "Send the calls as JSON."})
        try:
            callnames.save(self.server.calls_file, entries)
        except OSError:
            return self._json(500, {"error": "The calls file could not be written."})
        return self._calls_get()

    def _decide(self):
        """POST /api/decide {"lines": [the last words spoken]}: the local model's pick of the next take, or none.
        It changes nothing on air, so it is not one of ACTIONS."""
        made = self.server.mixer
        try:
            asked = self._asked(16 * 1024)
            lines = asked.get("lines") if isinstance(asked, dict) else None
            if not (isinstance(lines, list) and lines and all(isinstance(line, str) for line in lines)):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": 'Send {"lines": [what was said]}.'})
        if made is None or not made.model_set():
            return self._json(503, {"error": "No local model is set in the mixer file, so only the rules suggest takes.", "model": None})
        show, _ = self.server.sync()
        try:
            view = self.server.rundown(show)
        except Exception:
            view = {"current": None, "next": None, "parts": [], "obs": self.server.remote.state()}
        listed, _, _ = self._call_sheet()
        showing = made.reading()["showing"]
        listed_options = decide.options(view, listed, showing)
        model = dict(made.data["model"])
        # A thinking model spends its whole budget thinking and answers nothing, so thinking is off
        # unless the mixer file says otherwise (seen with Qwen on oMLX, 2026-12-08).
        model["extra"] = dict({"max_tokens": 80, "temperature": 0.2, "chat_template_kwargs": {"enable_thinking": False}}, **(model.get("extra") or {}))
        wait = max(model["timeoutSeconds"], 4.0)
        # One question at a time: the mixer asks the same model which camera to follow, and a pile of
        # waiting questions would make it miss its own answers.
        if not self.server.deciding.acquire(blocking=False):
            return self._json(429, {"error": "The model is still answering the last question.", "model": model["name"]})
        try:
            began = time.time()
            answer = mixer.ask_within(model, made.key, decide.messages(view, listed, showing, lines, listed_options), wait)
            took = int((time.time() - began) * 1000)
        finally:
            self.server.deciding.release()
        if answer is None:
            why = "The model did not answer in time." if took >= wait * 1000 - 50 else "The model answered with an error or with nothing. Check its address, name and key, and that thinking is off."
            return self._json(200, {"suggestion": None, "model": model["name"], "ms": took, "why": why})
        return self._json(200, {"suggestion": decide.parse(answer, listed_options), "model": model["name"], "ms": took})

    def _camera(self):
        """POST /api/camera {"name": camera}: that camera up in the camera scene and every other one
        hidden. Following goes off first, so it does not cut away a moment later; it leaves the
        camera it showed up, so the scene is never without one part-way."""
        made = self.server.mixer
        try:
            asked = self._asked(1024)
            if not (isinstance(asked, dict) and set(asked) == {"name"} and isinstance(asked["name"], str)):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": 'Send {"name": a camera}.'})
        name = asked["name"]
        made.cameras.read()
        if name not in made.cameras.names():
            return self._json(409, {"error": f'"{name}" is not one of the cameras in the {made.data["cameraScene"]} scene.'})
        made.switch(False)
        with made.acting:
            done = made.cameras.show(name)
            with made.lock:
                if done:
                    made.showing, made.why = name, "Taken by hand."
        if not done:
            return self._json(503, {"error": "OBS did not answer, so the camera may not have changed."})
        made.tell(f"Camera: {name}. Taken by hand.")
        return self._json(200, {"ok": True, "showing": name})

    def _scene(self):
        """POST /api/scene {"name": scene}: as a scene key does, for any scene OBS has, keyed or not."""
        try:
            asked = self._asked(1024)
            if not (isinstance(asked, dict) and set(asked) <= {"name", "expectedStudio"}
                    and isinstance(asked.get("name"), str) and asked["name"]
                    and isinstance(asked.get("expectedStudio", False), bool)):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": 'Send {"name": a scene}.'})
        try:
            key = {"does": "scene", "target": asked["name"]}
            if "expectedStudio" in asked:
                key["expectedStudio"] = asked["expectedStudio"]
            self.server.remote.press(key)
        except remote.CannotDo as cannot:
            return self._json(409, {"error": str(cannot)})
        except remote.ObsDown as down:
            return self._json(503, {"error": "Not connected to OBS.", "reason": down.reason})
        except remote.ObsSaidNo:
            return self._json(409, {"error": "OBS could not do that."})
        return self._json(200, {"ok": True, "state": self.server.remote.state()})

    def _setup(self):
        """Kit controls, for the app's Setup tab. It talks to OBS's WebSocket server itself, so the
        page carries OBS's port and password: it is served only over loopback, with this program's
        own Host and no other site's Origin, and only with the pairing token in ?token=."""
        given = parse_qs(self.path.partition("?")[2]).get("token", [""])[0]
        local = remote.loopback_with_pass(self.client_address[0], self.headers.get("Host"), self.headers.get("Origin"),
                                          self.server.page_pass, self.server.server_address[1], self.server.page_pass)
        if not local or not hmac.compare_digest(given.encode("utf-8", "replace"), self.server.token.encode("utf-8")):
            return self._send(403, b"Setup is served only to the computer that runs OBS, from the app.\n", "text/plain; charset=utf-8")
        try:
            port, password = remote.load_connection(self.server.connection_file)
            page = (ROOT / "obs/pages/controls.html").read_text(encoding="utf-8")
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            return self._send(500, b"OBS's connection details were not found. Run Install Streamer Kit.\n", "text/plain; charset=utf-8")
        preset = "<script>window.KIT_CONNECTION = " + json.dumps({"port": port, "password": password}).replace("<", "\\u003c") + ";</script>"
        return self._send(200, page.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n' + preset, 1).encode("utf-8"), "text/html; charset=utf-8")

    # ---- the presenter ----
    def _output_allowed(self):
        """The screens read with the output key (?key=), which reads and changes nothing else; the
        operator's page reads with the pairing token."""
        made = self.server.presenter
        given = parse_qs(self.path.partition("?")[2]).get("key", [""])[0]
        if made is not None and given and hmac.compare_digest(given.encode("utf-8", "replace"), made.output_key.encode("utf-8")):
            return True
        token = self.headers.get("X-Kit-Token") or ""
        if token and hmac.compare_digest(token.encode("utf-8", "replace"), self.server.token.encode("utf-8")):
            return True
        self._json(401, {"error": "Open this screen from the address the presenter gives."})
        return False

    def _presenter_get(self, path):
        made = self.server.presenter
        query = parse_qs(self.path.partition("?")[2])
        if path in ("/api/presenter/live", "/api/presenter/media"):
            if not self._output_allowed():
                return
        elif not self._paired():
            return
        if made is None:
            return self._json(503, {"error": "The presenter is not running: " + (self.server.presenter_error or "it did not start.")})
        try:
            if path == "/api/presenter":
                return self._json(200, made.state())
            if path == "/api/presenter/song":
                return self._json(200, {"song": made.song(query.get("id", [""])[0])})
            if path == "/api/presenter/live":
                try:
                    since = int(query.get("since", ["0"])[0])
                except ValueError:
                    since = 0
                return self._json(200, made.wait(since))
            if path == "/api/presenter/media":
                return self._presenter_media(made, query.get("name", [""])[0])
        except presenter.PresenterError as error:
            return self._json(404, {"error": str(error)})
        return self._json(404, {"error": "There is no such call."})

    def _presenter_media(self, made, name):
        """A picture or video for the screens, with byte ranges, so a video can be played and looped."""
        path = made.media_file(name)
        if path is None:
            return self._json(404, {"error": "That picture or video is not on this computer."})
        size = path.stat().st_size
        kind = presenter.PICTURES.get(path.suffix) or presenter.VIDEOS.get(path.suffix)
        start, end, status = 0, size - 1, 200
        wanted = self.headers.get("Range") or ""
        if wanted.startswith("bytes=") and "," not in wanted:
            first, _, last = wanted[6:].partition("-")
            try:
                if first:
                    start, end = int(first), min(int(last) if last else size - 1, size - 1)
                else:
                    start, end = max(0, size - int(last)), size - 1
                if start > end or start >= size:
                    raise ValueError
                status = 206
            except ValueError:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "private, max-age=86400")   # named by content, so it never changes
        self.send_header("X-Content-Type-Options", "nosniff")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        try:
            with path.open("rb") as source:
                source.seek(start)
                left = end - start + 1
                while left:
                    chunk = source.read(min(left, 256 * 1024))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except OSError:
            pass   # the screen stopped reading

    def _presenter_change(self):
        try:
            asked = self._asked(1024 * 1024)
        except ValueError:
            return self._json(400, {"error": "Send one presenter action as JSON."})
        try:
            return self._json(200, self.server.presenter.change(asked))
        except presenter.PresenterError as error:
            return self._json(409 if "moved on" in str(error) else 400, {"error": str(error)})

    def _presenter_preview(self):
        """POST /api/presenter/preview: the slides a song's words make, for the song editor. Saves nothing,
        so it is not written to the journal (it is sent as the operator types)."""
        try:
            asked = self._asked(256 * 1024)
        except ValueError:
            return self._json(400, {"error": "Send the song's words as JSON."})
        try:
            return self._json(200, self.server.presenter.preview(asked.get("text") if isinstance(asked, dict) else None))
        except presenter.PresenterError as error:
            return self._json(400, {"error": str(error)})

    def _presenter_plan(self):
        """POST /api/presenter/plan: read the next plan from Planning Center and make it the service."""
        made = self.server.presenter
        try:
            creds = pco.credentials(made.folder)
            if creds is None:
                raise pco.PcoError("This computer has no Planning Center token. Put PCO_APP_ID, PCO_SECRET and PCO_SERVICE_TYPE_ID "
                                   f"in {made.folder / 'pco.env'}.")
            plan = pco.next_plan(creds, base=self.server.pco_base)
            result = made.import_plan(plan)
        except (pco.PcoError, presenter.PresenterError) as error:
            return self._json(400, {"error": str(error)})
        return self._json(200, dict(made.state(), plan=result))

    def _presenter_import(self):
        """POST /api/presenter/import?kind=song|bible|deck|pptx|media&name=FILE with the file as the body.
        A song goes into the library, a ProPresenter deck or a PowerPoint into the service as slides, and a picture or
        video is kept for the service or the background (the answer names its file)."""
        made = self.server.presenter
        query = parse_qs(self.path.partition("?")[2], keep_blank_values=True)
        kind, name = query.get("kind", [""])[0], query.get("name", [""])[0][:200]
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        try:
            if kind == "song":
                if not 0 < length <= presenter.SONG_FILE_MOST:
                    self.close_connection = True
                    raise presenter.PresenterError("Choose a song file up to 8 MB.")
                made_id = made.import_song(name, self.rfile.read(length))
                return self._json(200, dict(made.state(), made=made_id))
            if kind == "bible":
                import bible
                if not 0 < length <= bible.BIBLE_FILE_MOST:
                    self.close_connection = True
                    raise presenter.PresenterError("Choose a Bible file up to 40 MB.")
                made_id = made.import_bible(name, self.rfile.read(length))
                return self._json(200, dict(made.state(), made=made_id))
            if kind == "media":
                if not 0 < length <= presenter.MEDIA_MOST:
                    self.close_connection = True
                    raise presenter.PresenterError("A picture or video can be up to 2 GB.")
                kept = made.import_media(name, self.rfile, length)
                return self._json(200, {"file": kept})
            if kind == "deck":
                if not 0 < length <= presenter.MEDIA_MOST:
                    self.close_connection = True
                    raise presenter.PresenterError("Choose a ProPresenter file up to 2 GB.")
                made_id, missing = made.import_deck(name, self.rfile, length)
                return self._json(200, dict(made.state(), made=made_id, missing=missing))
            if kind == "pptx":
                if not 0 < length <= presentations.MAX_UPLOAD:
                    self.close_connection = True
                    raise presenter.PresenterError("Choose a PowerPoint file up to 25 MB.")
                if not self.server.presenter_import.acquire(blocking=False):
                    self.close_connection = True
                    return self._json(409, {"error": "A PowerPoint is already importing."})
                try:
                    slides = presentations.render_powerpoint(self.rfile.read(length))
                    pictures = [{"file": made.keep_picture(image), "title": title, "notes": notes} for title, _, notes, image in slides]
                    if "replace" in query:
                        made_id = made.replace_powerpoint(query["replace"][0], query.get("version", [""])[0], pictures)
                    else:
                        title = (name.rsplit(".", 1)[0] or "PowerPoint")[:120]
                        made_id = made.add_item({"type": "pictures", "title": title, "pictures": pictures,
                                                 "deckVersion": presenter.new_id(), "cues": {}})
                finally:
                    self.server.presenter_import.release()
                return self._json(200, dict(made.state(), made=made_id))
            self.close_connection = True
            raise presenter.PresenterError("Import a song, a Bible, a ProPresenter deck, a PowerPoint, a picture or a video.")
        except (presenter.PresenterError, presentations.PresentationError) as error:
            return self._json(400, {"error": str(error)})

    def _record(self, method, run):
        """Do one call, and write it to the journal if it is one of ACTIONS."""
        path = self.path.split("?", 1)[0]
        action = ACTIONS.get((method, path))
        if action is None:
            return run()
        asked = None
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if path in NOT_RECORDED:
            asked = {"bytes": length}
        elif 0 < length <= 512 * 1024 and hmac.compare_digest((self.headers.get("X-Kit-Token") or "").encode("utf-8", "replace"), self.server.token.encode("utf-8")):
            body = self.rfile.read(length)
            self.rfile = io.BytesIO(body)   # the handler reads it again, as it was sent
            text = body.decode("utf-8", "replace")
            asked = text if len(text) <= ASKED_MOST else text[:ASKED_MOST] + "…"
        self.status = None
        began = time.time()
        try:
            return run()
        finally:
            source = (self.headers.get("X-Kit-Source") or "").lower()
            if self.server.journal is not None and self.status not in (401,):   # an unpaired call is not an action; the terminal already says so
                self.server.journal.write({
                    "at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(began)), "action": action[0], "risk": action[2],
                    "source": source if source in SOURCES else "unknown", "from": self.client_address[0],
                    "asked": asked, "status": self.status, "ms": int((time.time() - began) * 1000),
                })

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path in LIVE_TAKES and self.headers.get("X-Showtime-Mode") == "live":
            # A take sent by a page that still thinks it controls OBS is refused once any station has gone
            # back to Practice. Calls without the header (keys, the phone, the Stage app) are unchanged.
            station = self.server.station
            if not self._paired():
                return
            if station is not None and station.mode != "live":
                return self._json(409, {"error": "Practice is on. Panel takes are only logged.", "mode": station.mode})
        if path == "/api/presenter/preview":
            if not self._paired():
                return
            if self.server.presenter is None:
                return self._json(503, {"error": "The presenter is not running."})
            return self._presenter_preview()
        if path == "/api/presenter/heard":
            # A line of the transcript. Not written to the journal: it is speech, sent line by line.
            if not self._paired():
                return
            if self.server.presenter is None:
                return self._json(503, {"error": "The presenter is not running."})
            try:
                asked = self._asked(8192)
            except ValueError:
                return self._json(400, {"error": "Send the line as JSON."})
            line = asked.get("text") if isinstance(asked, dict) else None
            if not isinstance(line, str):
                return self._json(400, {"error": "Send the line as text."})
            return self._json(200, {"passages": self.server.presenter.hear(line)})
        if path in ("/api/presenter", "/api/presenter/import", "/api/presenter/plan"):
            if not self._paired():
                return
            if self.server.presenter is None:
                return self._json(503, {"error": "The presenter is not running: " + (self.server.presenter_error or "it did not start.")})
            handler = {"/api/presenter/import": self._presenter_import, "/api/presenter/plan": self._presenter_plan}.get(path, self._presenter_change)
            return self._record("POST", handler)
        if path == "/api/scene":
            return self._record("POST", self._scene) if self._paired() else None
        if path == "/api/station":
            if not self._paired():
                return
            if self.server.station is None:
                return self._json(503, {"error": "The stations are not running."})
            return self._record("POST", self._station_change)
        if path == "/api/decide":
            return self._decide() if self._paired() else None
        if path == "/api/camera":
            if not self._paired():
                return
            if self.server.mixer is None:
                return self._no_mixer()
            return self._record("POST", self._camera)
        if path == "/api/mixer":
            if self.server.mixer is None:
                return self._no_mixer() if self._paired() else None
            return self._record("POST", lambda: mixer.Handler.do_POST(self))
        return self._record("POST", lambda: remote.Handler.do_POST(self))

    def do_PUT(self):
        if self.path.split("?", 1)[0] == "/api/calls":
            return self._record("PUT", self._calls_put) if self._paired() else None
        return self._record("PUT", lambda: remote.Handler.do_PUT(self))


FOLLOW_OFF = "Worship is on air and following is off. Switch it on in the Worship tab."


def current_health(server):
    """The last health look, with following as it is this moment. The look runs every few seconds
    because it asks OBS for pictures; following is in memory, so a key pressed a moment ago shows
    at once and the next press asks for the right thing."""
    health = server.health
    if health is None:
        return {"state": "starting", "problems": [], "checkedAt": None}
    made = server.mixer
    if made is None or not health.get("follow"):
        return health
    now = made.reading()
    follow = dict(health["follow"], on=now["on"], showing=now["showing"], why=now["why"])
    problems = [p for p in health["problems"] if p != FOLLOW_OFF]
    if follow["worshipOnAir"] and not follow["on"]:
        problems.append(FOLLOW_OFF)
    state = "down" if not health["obs"]["connected"] else "warn" if problems else "ok"
    return dict(health, follow=follow, problems=problems, state=state)


# ---- what runs beside the server ----
UNSEEN = object()   # Program has not been seen yet

class Spine:
    def __init__(self, server, clock=time.monotonic):
        self.server, self.clock = server, clock
        self.stopping = threading.Event()
        self.program = UNSEEN     # the scene last seen on Program
        self.holds = {}           # scene -> whether it holds the camera scene, asked again at each change
        self.pictures = {}        # camera -> "picture", "black" or "unknown"
        self.dark_looks = {}      # camera -> black looks in a row

    def start(self):
        for target in (self._follow_by_scene, self._looks):
            threading.Thread(target=target, daemon=True).start()

    def stop(self):
        self.stopping.set()

    # following by scene
    def _holds_cameras(self, scene, *, visible=False):
        made = self.server.mixer
        if made is None or not scene:
            return False
        if scene == made.data["cameraScene"]:
            return True
        try:
            items = made.cameras.obs.call("GetSceneItemList", {"sceneName": scene}).get("sceneItems") or []
        except (remote.ObsDown, remote.ObsSaidNo):
            if visible:
                return None
            return self.holds.get(scene)   # None: not known, and asked again at the next look
        if visible:
            # Tally follows the enabled source even with automatic following off.
            # Keep the existing follow policy based on membership alone.
            return any(item.get("sourceName") == made.data["cameraScene"] and item.get("sceneItemEnabled")
                       for item in items)
        self.holds[scene] = any(item.get("sourceName") == made.data["cameraScene"] for item in items)
        return self.holds[scene]

    def follow_step(self):
        """One look at Program. When it has changed, following goes on or off to match it."""
        made = self.server.mixer
        scene = self.server._program()
        if scene is None or scene == self.program:
            return
        if made is None or not made.data["follow"].get("auto", True):
            self.program = scene
            return
        want = self._holds_cameras(scene)
        if want is None:
            return   # OBS did not say what the scene holds: nothing is switched, and the next look asks again
        first, self.program = self.program is UNSEEN, scene
        # The first look only switches following on (the kit started while Worship was on air). It
        # never switches it off: a person may have switched it on before this look came in.
        if want != made.on and (want or not first):
            made.tell(f"{scene} is on Program, so following is switched {'on' if want else 'off'}.")
            made.switch(want)

    def _follow_by_scene(self):
        while not self.stopping.wait(PROGRAM_EVERY):
            try:
                self.follow_step()
            except Exception as error:
                remote.say(f"Following by scene hit an error ({type(error).__name__}) and goes on.")

    # health
    def _camera_pictures(self, made):
        if not made.acting.acquire(blocking=False):
            return   # a cut or a look is under way; the next look checks again
        try:
            made.cameras.read()   # the cameras as OBS has them now, following on or off
            names = made.cameras.names()
        finally:
            made.acting.release()   # the screenshots below never hold up a cut
        for name in names:
            try:
                frame = made.cameras.obs.call("GetSourceScreenshot", {"sourceName": name, "imageFormat": "png", "imageWidth": 32, "imageHeight": 18}).get("imageData")
            except (remote.ObsDown, remote.ObsSaidNo):
                frame = None
            level = brightest(frame) if isinstance(frame, str) else None
            if level is None:
                self.pictures[name] = "unknown"
                continue
            self.dark_looks[name] = self.dark_looks.get(name, 0) + 1 if level < BLACK else 0
            # Black only after BLACK_LOOKS black looks in a row; a picture counts again at its first look.
            self.pictures[name] = "black" if self.dark_looks[name] >= BLACK_LOOKS else "picture" if level >= BLACK else self.pictures.get(name, "unknown")
        # Following never cuts to these, and cuts away from one on screen (tools/follow.py). A camera
        # whose screenshot could not be read is not counted black: OBS may just be busy.
        made.dark = frozenset(name for name in names if self.pictures.get(name) == "black")

    def look(self):
        server, made, problems = self.server, self.server.mixer, []
        obs = server.remote.state()
        if not obs["connected"]:
            problems.append({"down": "OBS is not answering. Open OBS.", "password": "OBS refused the password. Run Install Streamer Kit again.",
                             "failed": "OBS is answering but not ready. It may still be starting."}.get(obs.get("reason"), "OBS is not answering."))
        show, show_error = server.sync()
        if show_error:
            problems.append("The show file is not valid: " + show_error)
        follow = None
        if made is None:
            problems.append("The mixer is not running: " + (server.mixer_error or "it did not start."))
        else:
            view = made.view(look=False)
            if view["obs"]["state"] == "no-scene":
                problems.append(f'OBS has no scene named "{made.data["cameraScene"]}", so there are no cameras to follow.')
            capture = view["capture"]["state"]
            if capture != "listening":
                problems.append({"no-device": "No mixer selected. Open Mac settings → Mixer input.", "no-mixer": f'The mixer "{view["capture"]["device"]}" cannot be heard.',
                                 "no-ffmpeg": "ffmpeg is not installed, so the mixer cannot be heard.", "starting": "Still starting to listen to the mixer.",
                                 "unsupported": "Hearing the mixer is not written for this computer."}.get(capture, "The mixer is not being heard."))
            if obs["connected"]:
                self._camera_pictures(made)
            names = made.cameras.names()
            rest = made.data["follow"]["rest"]
            if rest and names and rest not in names:
                problems.append(f'The rest camera "{rest}" is not in the {made.data["cameraScene"]} scene.')
            black = [name for name in names if self.pictures.get(name) == "black"]
            use = usable(names, set(black), made.data["standIns"])
            for name in black:
                problems.append(f"No picture, only black, from {name}. " + (f"Following shows {use[name]} in its place." if name in use else "Following leaves it out until it has a picture.")
                                + (" For a Desk View camera, open the Desk View app." if "desk view" in name.lower() else " Check that the camera is connected and awake."))
            follow = {"on": view["follow"]["on"], "auto": made.data["follow"].get("auto", True), "showing": view["follow"]["showing"], "why": view["follow"]["why"],
                      "scene": made.data["cameraScene"], "worshipOnAir": bool(obs.get("connected") and self._holds_cameras(obs.get("live"), visible=True)),
                      "cameras": [{"name": c["name"], "shows": c["shows"], "on": c["on"], "picture": self.pictures.get(c["name"], "unknown")} for c in view["cameras"]],
                      "mixer": view["capture"]}
            if follow["worshipOnAir"] and not follow["on"]:
                problems.append(FOLLOW_OFF)
        output = self._output() if obs["connected"] else None
        tools = {name: tool_found(name) for name in ("ffmpeg", "libreoffice", "swift")}
        if not tools["libreoffice"]:
            problems.append("LibreOffice is not installed, so PowerPoints cannot be imported.")
        server.health = {
            "state": "down" if not obs["connected"] else "warn" if problems else "ok",
            "problems": problems,
            "obs": {"connected": obs["connected"], "reason": obs.get("reason"), "live": obs.get("live"), "studio": obs.get("studio")},
            "follow": follow,
            "output": output,
            "show": {"title": show["profile"]["title"] if show else None, "error": show_error},
            "tools": tools,
            "app": {"version": server.version, "pid": os.getpid(), "upSeconds": int(time.time() - server.started)},
            "checkedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        return server.health

    def _output(self):
        """Whether OBS is streaming and recording, and for how long. None when OBS does not say."""
        asker = self.server.output_obs
        if asker is None:
            return None
        try:
            stream, record = asker.call("GetStreamStatus"), asker.call("GetRecordStatus")
        except (remote.ObsDown, remote.ObsSaidNo):
            return None
        seconds = lambda answer: int((answer.get("outputDuration") or 0) / 1000)
        return {"streaming": bool(stream.get("outputActive")), "streamSeconds": seconds(stream),
                "recording": bool(record.get("outputActive")), "recordSeconds": seconds(record)}

    def _looks(self):
        while not self.stopping.is_set():
            try:
                self.look()
            except Exception as error:
                remote.say(f"The health look hit an error ({type(error).__name__}) and goes on.")
            self.stopping.wait(LOOK_EVERY)


def trim_log(path):
    """Started by launchd, this program's output goes to one log that launchd keeps open. Past
    JOURNAL_MOST bytes it is copied to spine.1.log and emptied, at start, so it never grows without end."""
    if not path:
        return
    try:
        log = Path(path)
        os.chmod(log, 0o600)   # it holds the app's address with the pairing token
        if log.stat().st_size > JOURNAL_MOST:
            shutil.copyfile(log, log.with_name(log.stem + ".1.log"))
            os.truncate(log, 0)
    except OSError:
        pass


def version():
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def main():
    parser = remote.arguments(__doc__.splitlines()[0])
    parser.add_argument("--mixer-file", type=Path, default=mixer.PATH, help="the mixer file (default: obs/pages/media/mixer.json)")
    parser.add_argument("--journal-file", type=Path, default=LOGS / "journal.jsonl", help="where each action is written down")
    parser.add_argument("--feed-file", type=Path, help=argparse.SUPPRESS)          # for the tests: see mixer.Feed
    parser.add_argument("--calls-file", type=Path, help="the call names for scenes and cameras (default: obs/pages/media/calls.json)")
    parser.add_argument("--exit-with-stdin", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--pco-base", default=pco.BASE, help=argparse.SUPPRESS)   # tests point this at a stand-in
    parser.add_argument("--presenter-dir", type=Path, help="where the presenter keeps its songs, service and media (default: obs/pages/media/presenter)")
    parser.add_argument("--no-midi", action="store_true", help="run the presenter without MIDI")
    parser.add_argument("--follow-propresenter", metavar="HOST:PORT", help="take the slide ProPresenter has live (tools/prop_follow.py)")
    args = parser.parse_args()

    trim_log(os.environ.get("STREAMER_KIT_LOG"))
    asked_to_stop = []
    for name in ("SIGINT", "SIGTERM"):
        signal.signal(getattr(signal, name), lambda *_: asked_to_stop.append(True))

    built = remote.build(args, Server, Handler)
    if built == 1:
        return 1
    server, lines = built
    server.journal, server.started, server.version = Journal(args.journal_file), time.time(), version()
    server.pco_base = args.pco_base
    server.connection_file = args.connection_file
    server.calls_file = args.calls_file or args.token_file.parent / "calls.json"
    server.dock_pass = secrets.token_urlsafe(24)
    server_file = args.server_file or args.token_file.parent / "server.js"
    if not remote.save_server(server_file, server.server_address[1], server.page_pass, dock=server.dock_pass):
        lines.append(f"  {server_file} could not be written, so the OBS dock cannot open the app.")
    lines[0] = "Streamer Kit" + (f" ({server.version})" if server.version else "")
    obs_port, password = remote.load_connection(args.connection_file)
    server.frames_obs = remote.Obs(obs_port, password, allowed=frozenset({"GetSourceScreenshot"}))
    server.output_obs = remote.Obs(obs_port, password, allowed=frozenset({"GetStreamStatus", "GetRecordStatus"}))
    server.station = station.Station(args.token_file.parent / "station.json")
    try:
        data = mixer.load(args.mixer_file)
        source = mixer.Feed(args.feed_file) if args.feed_file else mixer.Ffmpeg(data["mixer"]["device"], args.token_file.parent / "mixer-input.json")
        server.mixer = mixer.Mixer(args.mixer_file, data, remote.Obs(obs_port, password, allowed=mixer.REQUESTS), source)
        lines.append(f'  Mixer: listening for "{data["mixer"]["device"]}"; cameras in the OBS scene "{data["cameraScene"]}".' if data["mixer"]["device"]
                     else "  Mixer: none is named in the mixer file yet.")
        lines.append("  Following goes on by itself while a scene holding the cameras is on Program." if data["follow"]["auto"]
                     else "  Following by scene is off in the mixer file; switch following from the Worship tab.")
    except mixer.MixerError as error:
        server.mixer_error = str(error)
        lines.append(f"  The mixer file {args.mixer_file} is not valid, so the mixer is not running. {error}")
    try:
        server.presenter = presenter.Presenter(args.presenter_dir or args.token_file.parent / "presenter",
                                               None if args.no_midi else midi.open_midi())
        server.presenter.start_timer()
        lines.append("  Presenter: the app's address with presenter.html in place of stage.html."
                     + ("" if server.presenter.midi else " MIDI is not available on this computer."))
    except (OSError, presenter.PresenterError) as error:
        server.presenter_error = str(error)
        lines.append(f"  The presenter could not start: {error}")
    follower = None
    if args.follow_propresenter and server.presenter is not None:
        try:
            host, port = prop_follow.address(args.follow_propresenter)
        except ValueError as error:
            lines.append(f"  Not following ProPresenter: {error}")
        else:
            try:
                follower = prop_follow.Follower(server.presenter, prop_follow.ProPresenter(host, port), say=remote.say)
            except Exception as error:   # following is optional: the rest of the spine starts anyway
                lines.append(f"  Not following ProPresenter: {type(error).__name__}: {error}")
            else:
                lines.append(f"  Presenter follows ProPresenter at {host}:{port}.")
    lines.append(f"  Each action is written to {args.journal_file}.")
    lines.append("  Service Panel spike: the app's address with panel.html in place of stage.html.")
    lines.append("  Status station: the app's address with status.html in place of stage.html.")
    print("\n".join(lines) + "\n\nPress Control + C to stop.", flush=True)

    server.remote.obs.tell = remote.say
    spine = Spine(server)
    left = threading.Event()
    if args.exit_with_stdin:
        threading.Thread(target=lambda: (mixer.closed_stdin(), left.set()), daemon=True).start()
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    try:
        if server.mixer is not None:
            server.mixer.cameras.obs.tell = server.mixer.tell
            server.mixer.start()
        spine.start()
        if follower is not None:
            follower.start()
        serving.start()
        while not asked_to_stop and not left.is_set():
            time.sleep(0.1)
    finally:
        if follower is not None:
            follower.stop()
        spine.stop()
        if server.mixer is not None:
            server.mixer.stop()   # following off leaves the camera on screen up
        if serving.is_alive():
            server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
