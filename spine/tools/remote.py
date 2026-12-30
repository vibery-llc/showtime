#!/usr/bin/env python3
"""Serves the Stage app: plan a show, run it, and press the kit's keys, from a browser. Open OBS first.

Run:  python3 tools/remote.py          then open the address it prints, on this computer
      python3 tools/remote.py --lan    to open it from a phone on the same Wi-Fi

This program stays on the computer that runs OBS and holds the connection to OBS's WebSocket
server, using the port and password tools/install.py saved in obs/pages/media/connection.js.
It prints one address, the app's (obs/pages/stage.html), and with --lan the same address for a
phone. The app has the tabs Plan, Service and Keys, and talks only to this program. The OBS
password is never sent to it. A device proves itself with a pairing token: a random value
kept in obs/pages/media/remote.json and printed after the # in the address. The phone remote's
old address, obs/pages/remote.html, is still answered: it opens the app on its Keys tab with the
same token, so a phone that was paired stays paired.

While it runs it prints a line when the connection to OBS changes, and when the show file stops
being valid, is valid again or is removed. It prints at most one line every 30 seconds for each
of these: a device calls without the right token, a call for the show's words or keys comes
without the current pass, or a page is refused because every listening place is taken. Those
lines never hold the OBS password, the token or the pass.

From the Keys tab it can choose a scene, show or hide an overlay, Take, and mute or unmute one
microphone and the audio inputs the show file names. The keys are laid out in the pages of stream-deck/pages.json,
the same pages the Stream Deck is built from. A press
says what the phone's button shows it does, and is done only if the key still does that. It
cannot start or stop a stream or a recording, and it sends OBS no request outside REQUESTS.

It also reads and writes the show file (tools/show.py), obs/pages/media/show.json. If the file
stops being valid while this program runs, the last valid show stays in use until the file is
mended or removed. The show's
own keys are added after the Stream Deck's, and a paired device can read the show (GET
/api/show) and replace it (PUT /api/show). Two calls need no pairing token and are answered
only to the kit's own pages on this computer, never to another device, with --lan or without:
GET /api/events, the show's words for the kit's OBS pages, sent again each time they change
(and, for a Stage page that asks with stage=1, the scene on Program and the part on air),
and GET /api/local/keys, the key list for Kit controls. Neither holds the token or the OBS
password. At start it writes obs/pages/media/server.js, which holds the port it listens on and
a pass made new each run. A kit page opened from a file reads that file and sends the pass with
both calls. A page on a website cannot read a file on this computer, so it has no pass and is
refused. If the kit folder is being served by a static web server, a website can include
server.js as a script, so the file sets the pass only in a document that was opened from a file.
Anyone who can reach such a server can still download the file, and everything else in
obs/pages/media, so do not leave one running during a show.

The app's other two tabs: Plan writes the show file, and Service runs it. GET /api/plan lists the templates (obs/stage-templates.json)
and POST /api/plan fills one from a draft show and sums its parts against the end time; neither
saves anything. GET /api/rundown gives the run: the current part, the times, and what OBS is
doing. POST /api/rundown takes one command, named as vibery:SHOWTIME names them (rundown.next,
rundown.back, rundown.jump, rundown.reset to clear the run, and rundown.resume to carry an old
run on), with the itemId the page believes is current. If that is no longer the current part the
command is refused and OBS is sent nothing, so a double tap or a second phone cannot move the
show twice. A run is old (rundown.old) when its current part has been current for more than its
planned length plus two hours and the show's end time, if it has one, is more than two hours
ago: GET /api/rundown says so, and rundown.next, rundown.back and rundown.jump are refused with
409 and OBS is sent nothing, until rundown.resume carries it on from that part or rundown.reset
starts it over. The keys and the Safe Scene work all the while. A part that runs long during the
show is not old, and neither is a part a person has just gone back to. Moving to a part puts
its scene on air at once, with Studio Mode on or off, then switches its overlays on and the
show's other overlays off, and makes its words the ones the pages are sent: the scene, the
overlays, the words and the clock change in the one press. (A scene key on the Keys tab
still goes to Preview in Studio Mode.) A jump to the part that is already current puts its scene
back on air. After the last part the pages keep that part's words until the run is cleared. POST
/api/safe puts the Safe Scene on air at once. It needs the pairing token and nothing else: its
body is not looked at, it does not matter which part the page believes is current or whether the
run is old, and if the connection to OBS was lost it is made again in that same call. A rundown
command connects again in the same way before it asks OBS for anything. If OBS drops after it
was sent a request that changes the screen, answered or not, the answer says the screen may
have changed. If the run cannot be drawn, GET /api/rundown answers 500 with a sentence and the
part the run is on, and rundown.reset still clears it. All five need the pairing token, and
they send OBS only requests in REQUESTS. The run and all its times are worked out in
tools/rundown.py and saved to obs/pages/media/run.json, so a remote that is restarted resumes
the same part. A show saved with
another start time on the same day keeps a run that is going on; PUT /api/show adds "runDropped":
true to its answer when the save moved the show to another day and left such a run behind, and
that run is then cleared for good.

Options: --lan answers other devices on the network (without it, only this computer).
--port N listens on another port (default 8770). --mic NAME is the OBS input the mic key
mutes (default: the first microphone under OBS's Settings > Audio). The name is remembered
in remote.json and used on later runs; --mic "" forgets it. --new-token makes a new pairing
token, which unpairs every phone. --connection-file PATH reads OBS's port and password from
another file.

Traffic between the phone and this computer is plain HTTP. Someone watching the same Wi-Fi
could copy the token and press these keys. They could not learn the OBS password.
"""
import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import select
import socket
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import rundown
import presentations
import show as showfile

ROOT = Path(__file__).resolve().parents[1]
PAGE = "/obs/pages/remote.html"  # the phone remote's old address: a page that opens the app on its Keys tab
STAGE = "/obs/pages/stage.html"  # the app, and the one address printed
# The only files this program hands out. Nothing under obs/pages/media/ is ever one of them.
FILES = {
    PAGE: ("obs/pages/remote.html", "text/html; charset=utf-8"),
    STAGE: ("obs/pages/stage.html", "text/html; charset=utf-8"),
    "/obs/pages/keys.js": ("obs/pages/keys.js", "text/javascript; charset=utf-8"),  # the Keys tab's key grid
    "/obs/pages/presentations.html": ("obs/pages/presentations.html", "text/html; charset=utf-8"),
    "/obs/pages/presentations.js": ("obs/pages/presentations.js", "text/javascript; charset=utf-8"),
    "/kit.config.js": ("kit.config.js", "text/javascript; charset=utf-8"),
    "/obs/pages/fonts/HankenGrotesk.woff2": ("obs/pages/fonts/HankenGrotesk.woff2", "font/woff2"),
}
# The only requests this program sends to OBS. Obs.call refuses any other, and tools/check.py holds this list to these names.
REQUESTS = frozenset({
    "GetSceneList", "GetStudioModeEnabled", "SetCurrentProgramScene", "SetCurrentPreviewScene", "TriggerStudioModeTransition",
    "GetSceneItemId", "GetSceneItemEnabled", "SetSceneItemEnabled", "GetSpecialInputs", "GetInputMute", "ToggleInputMute",
})
KINDS = ("scene", "overlay", "mic", "take")  # what a key in stream-deck/keys.json may do. An input key comes from the show file.
PAGE_ID = re.compile(r"[a-z0-9-]{1,24}")
PAGE_IDS_TAKEN = ("dot", "status", "pair", "keys", "tabs", "pages", "note")  # ids the phone remote's page had; still refused, so a pages file means the same as before
# OBS has this scene and a chord for it (7); the Stream Deck's first page has no key for it yet.
SCREEN_SHARE = {"key": "7", "title": "Screen\nShare", "does": "scene", "target": "Screen Share"}
RETRY_AFTER = {"down": 1.0, "password": 10.0}  # seconds to wait before trying OBS again
UNPAIRED_LINE_EVERY = 30.0  # seconds between terminal lines about calls without the right token
REFUSED_LINE_EVERY = 30.0   # the same for a call without the current pass, and for a page refused for want of a place
MAX_BODY = 1024
# Calls a kit page on this computer may make with no pairing token, by sending the pass from server.js
# (?pass=...). They are refused to any other device and to a page that has no pass.
LOCAL_CALLS = ("/api/events", "/api/local/keys")
STAGE_CALLS = ("/api/rundown", "/api/plan", "/api/safe")  # the Stage app's; each needs the pairing token
CALLS = ("/api/state", "/api/keys", "/api/press", "/api/show") + STAGE_CALLS + LOCAL_CALLS
# The six keys on the Stage app's Service tab: five of the kit's overlays under plain names, then the mic.
STAGE_KEYS = (("LT: Host", "Your name"), ("LT: Prompt", "Question"), ("LT: Run sheet", "Run sheet"), ("LT: Guest", "Guest name"), ("LT: Alert", "Alert"))
FEED_EVERY = 1.0   # seconds between looks at the show file while a page listens to /api/events
FEED_QUIET = 10    # looks with nothing new before a line is sent anyway, so a connection that died without closing is noticed too
MAX_FEEDS = 64     # pages listening at once. A page that closes gives its place up when the next page asks for one.


def say(text):
    """One line in the terminal, with the time. Callers never pass the OBS password or the token."""
    print(time.strftime("%H:%M:%S") + "  " + text, flush=True)


def load_keys(path=ROOT / "stream-deck/keys.json", show_keys=(), inputs=()):
    """The keys of the phone remote and of Kit controls: the Stream Deck's, in its order, then the
    show file's own (show_keys), then one mute key for each audio input the show file names
    (inputs). If the deck has no Screen Share key, the remote's own goes after Gameplay.

    An input key's id is "in:" and its place in the list. A show key's id cannot hold a colon, so
    the two never meet."""
    deck = [k for k in json.loads(Path(path).read_text(encoding="utf-8"))["keys"] if k.get("does") in KINDS]
    add = not any(k.get("target") == SCREEN_SHARE["target"] for k in deck)
    keys = []
    for k in deck:
        key = {"key": k["key"], "title": k["title"], "does": k["does"]}
        if k["does"] in ("scene", "overlay"):
            key["target"] = k["target"]
        keys.append(key)
        if add and k.get("target") == "Gameplay":
            keys.append(dict(SCREEN_SHARE))
    if add and SCREEN_SHARE["key"] not in [k["key"] for k in keys]:
        keys.append(dict(SCREEN_SHARE))
    keys += [{"key": k["key"], "title": k["title"], "does": k["does"], "target": k["target"]} for k in show_keys]
    return keys + [{"key": f"in:{n}", "title": name, "does": "input", "target": name} for n, name in enumerate(inputs)]


def load_pages(path=ROOT / "stream-deck/pages.json"):
    """The pages of keys the phone draws (and the Stream Deck is built from), or [] when the kit has
    no pages file or it cannot be read as one. Each page is {"id", "title", "keys"}; an entry of keys is
    null, {"key": id}, {"scene": n}, {"input": n} or {"page": id}. With no pages the phone shows its keys
    in the three groups it always had. A page's id becomes the id of an element on the phone page, so
    it may not be one that page already uses."""
    try:
        pages = json.loads(Path(path).read_text(encoding="utf-8"))["pages"]
        ids = [page["id"] for page in pages]
        for page in pages:
            if not (isinstance(page["id"], str) and PAGE_ID.fullmatch(page["id"]) and page["id"] not in PAGE_IDS_TAKEN and not page["id"].endswith("-title")
                    and isinstance(page["title"], str) and 0 < len(page["title"]) <= 24 and isinstance(page["keys"], list)):
                return []
            for entry in page["keys"]:
                if entry is None:
                    continue
                if not isinstance(entry, dict) or len(entry) != 1:
                    return []
                (kind, value), = entry.items()
                if not ((kind == "key" and isinstance(value, str)) or (kind in ("scene", "input") and type(value) is int and 0 <= value < 64) or (kind == "page" and value in ids)):
                    return []
        return pages if len(set(ids)) == len(ids) else []
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return []


def lay_out(pages, keys):
    """What the phone draws: [{"id", "title", "keys": [key id, ...]}], each page's keys in its order.
    A free position, a link to another page, and a scene or input place the list has no key for give
    nothing. Every key is on some page: one that no page names, as a show file's own overlay or a
    scene past the last scene place, goes after the last key of its kind on the page that has the
    most keys of that kind (Scenes for a scene, not Show, which has Safe Scene alone), or at the end
    of the last page when no page has one."""
    by_id = {k["key"]: k for k in keys}
    of = lambda does: [k for k in keys if k["does"] == does]
    out, placed = [], set()
    for page in pages:
        found = []
        for entry in page["keys"]:
            if entry is None:
                continue
            (kind, value), = entry.items()
            key = by_id.get(value) if kind == "key" else (of(kind)[value:value + 1] or [None])[0] if kind in ("scene", "input") else None
            if key:
                found.append(key["key"])
        out.append({"id": page["id"], "title": page["title"], "keys": found})
        placed.update(found)
    for key in keys:
        if key["key"] in placed or not out:
            continue
        alike = lambda page: [n for n, i in enumerate(page["keys"]) if by_id[i]["does"] == key["does"]]
        home = max(out, key=lambda page: len(alike(page)))  # the first of the pages that tie
        home = home if alike(home) else out[-1]
        same = alike(home)
        home["keys"].insert(same[-1] + 1 if same else len(home["keys"]), key["key"])
    return out


def readable(sock):
    """True when a read on this socket would not wait. Never waits itself. poll() is used where the
    system has it, because select() cannot look at a descriptor numbered 1024 or more."""
    if hasattr(select, "poll"):
        watch = select.poll()
        watch.register(sock, select.POLLIN)
        return bool(watch.poll(0))
    return bool(select.select([sock], [], [], 0)[0])


def gone(sock):
    """True when the other end of this connection has closed it. Never waits. A listener sends
    nothing after its request, so anything it does send is read and dropped.

    Only a read that finds the connection ended says a page is gone. If the look itself cannot be
    made, the page is taken to be there: the next line written to it will fail if it is not."""
    try:
        while readable(sock):
            try:
                if not sock.recv(4096):
                    return True
            except (BlockingIOError, InterruptedError):
                return False
            except OSError:
                return True  # the connection was reset
    except (OSError, ValueError):
        pass
    return False


class ShowFile:
    """The show file, read again whenever it has changed on disk. If the file stops being valid
    while the program runs, the show it last held stays in use; only the error is new."""

    def __init__(self, path, deck):
        self.path = Path(path)
        self.deck = deck       # the kit's own keys; a show key may not take the id of one
        self.lock = threading.Lock()
        self.stamp = False     # what the file looked like when last read; False before the first read
        self.show = self.error = None

    def read(self):
        """(the show in use or None, why the file on disk is not valid or None, whether the file changed
        since the last read). When the file is not valid, the show in use is the last valid one this
        program read, or None if it has read none, as at start. With no file there is no show."""
        with self.lock:
            try:
                found = self.path.stat()
                stamp = (found.st_mtime_ns, found.st_size, found.st_ino)
            except OSError:
                stamp = None
            changed = stamp != self.stamp
            if changed:
                self.stamp, self.error = stamp, None
                try:
                    self.show = showfile.load(self.path, self.deck)
                except showfile.ShowError as error:
                    self.error = str(error)  # self.show stays: the last valid one
            return self.show, self.error, changed

    def save(self, data):
        """Check and write the show. Raises showfile.ShowError; a file that is not valid is not replaced."""
        return showfile.save(self.path, data, self.deck)


def file_clock(path):
    """A clock that reads the time, in seconds since 1970, from a file. The tests use it to run a
    whole show without waiting. Until the file holds a number it is the computer's own clock, and
    if the file cannot be read part-way through a show the time last read stays."""
    last = []

    def now():
        try:
            last[:] = [float(Path(path).read_text(encoding="utf-8").strip())]
        except (OSError, ValueError):
            pass
        return last[0] if last else time.time()
    return now


def save_server(path, port, page_pass, dock=None):
    """Tell the kit's own pages which port this program listens on, and the pass that lets them
    make the two token-free calls. The file holds those two and nothing else. False if it could
    not be written.

    A static web server on the kit folder hands this file to any website that includes it as a
    script. So its one statement sets window.KIT_SERVER only when the document that includes it
    was opened from a file. The document.all test is true only in a real document: there the page
    cannot replace `location`, while a worker, which has no document.all, could."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write("// Written by tools/remote.py so the kit's own pages can find it on this computer. Local only; Git ignores it.\n"
                    "// It sets nothing unless the page that includes it was opened from a file.\n"
                    "if (typeof document === 'object' && typeof document.all === 'undefined' && document.all !== undefined && location.protocol === 'file:') "
                    f"window.KIT_SERVER = {json.dumps(dict({'port': port, 'pass': page_pass}, **({'dock': dock} if dock else {})))};\n")
        if os.name != "nt":
            os.chmod(path, 0o600)
    except OSError:
        return False
    return True


def loopback_with_pass(peer, host, origin, given, port, page_pass):
    """True when a call is from one of the kit's own pages on this computer. This is the one check
    behind the two token-free calls (LOCAL_CALLS), and nothing else uses it.

    peer is the address at the other end of the socket, as the operating system reports it. Only
    that decides whether the caller is this computer: no header (Host, Origin, X-Forwarded-For)
    can make a caller local. The headers and the pass can only refuse a caller that is: the call
    must have been made to this computer's own name, must not come from another site's page, and
    must carry the pass from server.js.

    The pass is what tells a kit page from any other. A page opened from a file has the origin
    "null", and so does a sandboxed frame on any website, so the origin alone cannot."""
    if peer != "127.0.0.1":
        return False
    own = {f"127.0.0.1:{port}", f"localhost:{port}"}
    if (host or "").lower() not in own or not (origin is None or origin == "null" or origin in {"http://" + name for name in own}):
        return False
    return bool(page_pass) and hmac.compare_digest((given or "").encode("utf-8", "replace"), page_pass.encode("utf-8"))


def load_connection(path):
    """OBS's port and password from the file tools/install.py writes for Kit controls."""
    text = Path(path).read_text(encoding="utf-8")
    found = json.loads(text.split("window.KIT_CONNECTION = ", 1)[1].rstrip().rstrip(";"))
    return int(found["port"]), str(found.get("password") or "")


def load_saved(path, new=False, mic=None):
    """What the remote keeps between runs, in one file: the pairing token, made the first time so
    a paired phone stays paired, and the input --mic last named. mic is this run's --mic: None
    keeps the remembered input, a name replaces it, "" forgets it.

    Returns (token, mic, replaced). replaced is True when the file was there but held no usable
    token, so a new one was made without being asked for."""
    path = Path(path)
    saved, replaced = {}, False
    if path.is_file():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = None
        if not isinstance(saved, dict):
            saved = {}
        token = saved.get("token")
        if not (isinstance(token, str) and len(token) >= 20):
            saved, replaced = dict(saved, token=None), not new
    token = saved.get("token") if saved.get("token") and not new else secrets.token_urlsafe(24)
    if mic is None:
        mic = saved.get("mic") if isinstance(saved.get("mic"), str) else None
    keep = {"token": token, "mic": mic} if mic else {"token": token}
    if keep != saved:
        path.parent.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(keep, f)
        if os.name != "nt":
            os.chmod(path, 0o600)
    return token, mic or None, replaced


def lan_address():
    """This computer's address on the local network, or None. Sends nothing."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))  # a UDP socket only picks a route here; no packet leaves
        address = probe.getsockname()[0]
    except OSError:
        return None
    finally:
        probe.close()
    return None if address.startswith("127.") or address == "0.0.0.0" else address


# What the terminal says when the connection to OBS changes: (new state, state before) -> line.
# "failed" is OBS answering a state request with an error, which it does while it is still starting.
CHANGED = {
    ("connected", "failed"): "OBS is answering again.",
    ("down", "connected"): "Lost the connection to OBS.",
    ("down", "failed"): "Lost the connection to OBS.",
    ("down", "password"): "OBS is not answering.",
    ("down", None): "OBS is not answering.",
    ("password", None): "OBS refused the password.",
    ("connected", None): "Connected to OBS.",
}


class ObsDown(Exception):
    """OBS is not answering, or refused the password. reason is "down" or "password"."""

    def __init__(self, reason="down", sent=False):
        super().__init__(reason)
        self.reason = reason
        self.sent = sent  # True when the request had gone to OBS before the connection failed, so OBS may have done it


NO_SUCH = 600  # OBS's status code for a scene, source or input it does not have (ResourceNotFound)


class ObsSaidNo(Exception):
    """OBS answered, and the answer was that it could not do the request. The message is the
    request's name, and code is OBS's status code for why (NO_SUCH, or 207 while it is starting)."""

    def __init__(self, request, code=None):
        super().__init__(request)
        self.code = code


class CannotDo(Exception):
    """The key cannot work as OBS is set now. The message is for the phone's status line."""


def sha256_b64(text):
    return base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


def hung_up(sock):
    """True when the other end has already closed this connection. Never waits and takes nothing
    out of it: it looks at the next byte without reading it."""
    try:
        return readable(sock) and not sock.recv(1, socket.MSG_PEEK)
    except (BlockingIOError, InterruptedError):
        return False
    except (OSError, ValueError):
        return True


class Obs:
    """One connection to OBS's WebSocket server (protocol 5), made when first needed and again
    after OBS restarts. Python's standard library has no WebSocket client, so the little this
    needs is here: the opening handshake, masked text frames, ping and close."""

    def __init__(self, port, password, allowed=REQUESTS):
        self.port = port
        self.password = password
        self.allowed = allowed  # the only requests call() will send; tools/build_obs.py passes its own list
        self.told = None   # the connection state the terminal was last told: connected, down, password or failed
        self.tell = None   # called with one line when that state changes; main() sets it once the start-up text is out
        self.lock = threading.RLock()  # one request at a time; a key press holds it for all its steps
        self.sock = None
        self.buffer = b""
        self.count = 0
        self.reason = "down"
        self.retry_at = 0.0

    # ---- frames ----
    def _read(self, count):
        while len(self.buffer) < count:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("OBS closed the connection")
            self.buffer += chunk
        data, self.buffer = self.buffer[:count], self.buffer[count:]
        return data

    def _send(self, payload, opcode=1):
        mask = os.urandom(4)
        head = bytes([0x80 | opcode])
        if len(payload) < 126:
            head += bytes([0x80 | len(payload)])
        elif len(payload) < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", len(payload))
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", len(payload))
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def _message(self):
        """The next whole text message from OBS, as parsed JSON."""
        parts = b""
        while True:
            first, second = self._read(2)
            opcode, length = first & 0x0F, second & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read(8))[0]
            if length > 16 * 1024 * 1024:
                raise ConnectionError("OBS sent a message too large to be real")
            payload = self._read(length)
            if opcode == 8:
                code = struct.unpack(">H", payload[:2])[0] if len(payload) >= 2 else 0
                raise ObsDown("password" if code == 4009 else "down")
            if opcode == 9:
                self._send(payload, opcode=10)
            elif opcode in (0, 1):
                parts += payload
                if first & 0x80:
                    return json.loads(parts.decode("utf-8"))

    # ---- connecting ----
    def _connect(self):
        self.buffer = b""
        self.sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        self.sock.sendall((f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Protocol: obswebsocket.json\r\n\r\n").encode("ascii"))
        while b"\r\n\r\n" not in self.buffer:
            if len(self.buffer) > 8192:
                raise ConnectionError("that port is not OBS's WebSocket server")
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("OBS closed the connection")
            self.buffer += chunk
        head, self.buffer = self.buffer.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        headers = {name.strip().lower(): value.strip() for name, _, value in (line.partition(":") for line in lines[1:])}
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()).decode("ascii")
        if " 101 " not in lines[0] + " " or headers.get("sec-websocket-accept") != accept:
            raise ConnectionError("that port is not OBS's WebSocket server")
        # The same login Kit controls does: OBS says Hello, we Identify, OBS says Identified.
        hello = self._message()
        if hello.get("op") != 0:
            raise ConnectionError("OBS did not say Hello")
        identify = {"rpcVersion": 1, "eventSubscriptions": 0}
        auth = hello["d"].get("authentication")
        if auth:
            identify["authentication"] = sha256_b64(sha256_b64(self.password + auth["salt"]) + auth["challenge"])
        self._send(json.dumps({"op": 1, "d": identify}).encode("utf-8"))
        if self._message().get("op") != 2:
            raise ConnectionError("OBS did not accept the login")

    def _drop(self, reason):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None
        self.reason = reason
        self.retry_at = time.monotonic() + RETRY_AFTER[reason]
        self.changed(reason)

    def close(self):
        """End the connection, for a caller that is done with OBS. Says nothing in the terminal."""
        with self.lock:
            if self.sock is not None:
                try:
                    self.sock.close()
                except OSError:
                    pass
            self.sock = None

    def changed(self, state, detail=""):
        """Note the connection state, and print one line if it is not the one last printed."""
        with self.lock:
            before, self.told = self.told, state
            if state != before and self.tell:
                self.tell(detail or CHANGED.get((state, before)) or CHANGED[(state, None)])

    def call(self, request, data=None):
        """Send OBS one request and return its response data. Raises ObsDown or ObsSaidNo."""
        if request not in self.allowed:
            raise ValueError(f"{request} is not a request this program may send")
        with self.lock:
            sent = False
            try:
                if self.sock is not None and hung_up(self.sock):
                    # OBS closed the connection since the last request (it was restarted, say). Nothing
                    # has been sent on it, so connect again now and send the request on the new one.
                    self.close()
                    self.changed("down")
                if self.sock is None:
                    if time.monotonic() < self.retry_at:
                        raise ObsDown(self.reason)
                    self._connect()
                    self.changed("connected")
                self.count += 1
                request_id = str(self.count)
                self._send(json.dumps({"op": 6, "d": {"requestType": request, "requestId": request_id, "requestData": data or {}}}).encode("utf-8"))
                sent = True
                while True:
                    message = self._message()
                    if message.get("op") == 7 and message["d"].get("requestId") == request_id:
                        break
            except ObsDown as down:
                down.sent = sent
                if self.sock is not None:
                    self._drop(down.reason)
                raise
            except (OSError, ValueError, KeyError, TypeError, struct.error):
                self._drop("down")
                raise ObsDown("down", sent) from None
            if not message["d"].get("requestStatus", {}).get("result"):
                raise ObsSaidNo(request, message["d"].get("requestStatus", {}).get("code"))
            return message["d"].get("responseData") or {}


class Remote:
    """What the phone can ask for: the keys, OBS's state, and one key press."""

    def __init__(self, obs, keys, mic=None):
        self.obs = obs
        self.set_keys(keys)
        self.mic = mic

    def set_keys(self, keys):
        """Replace the keys, as when the show file's own keys change. revision names this exact list:
        it goes out with the keys and with the state, so a page that is open sees when to load the keys again."""
        self.listed = (keys, {k["key"]: k for k in keys}, hashlib.sha256(json.dumps(keys, sort_keys=True).encode("utf-8")).hexdigest()[:12])

    def snapshot(self):
        """(the keys, the same keys by id, their revision), all three from one moment. Anything that
        sends keys and a revision together, or checks a press, takes them from one call to this."""
        return self.listed

    keys = property(lambda self: self.listed[0])

    def _mic(self):
        if self.mic:
            return self.mic
        special = self.obs.call("GetSpecialInputs")
        return next((special[slot] for slot in ("mic1", "mic2", "mic3", "mic4") if special.get(slot)), None)

    def _item(self, scene):
        """The id of the overlay's page inside its "LT: ..." scene."""
        return self.obs.call("GetSceneItemId", {"sceneName": scene, "sourceName": scene + " page"})["sceneItemId"]

    def state(self):
        with self.obs.lock:
            try:
                scenes = self.obs.call("GetSceneList")
                studio = bool(self.obs.call("GetStudioModeEnabled")["studioModeEnabled"])
                overlays = {}
                for scene in [k["target"] for k in self.keys if k["does"] == "overlay"]:
                    try:
                        overlays[scene] = bool(self.obs.call("GetSceneItemEnabled", {"sceneName": scene, "sceneItemId": self._item(scene)})["sceneItemEnabled"])
                    except ObsSaidNo:
                        overlays[scene] = None  # this OBS has no such overlay
                mic, muted = self._mic(), None
                if mic:
                    try:
                        muted = bool(self.obs.call("GetInputMute", {"inputName": mic})["inputMuted"])
                    except ObsSaidNo:
                        pass
                inputs = {}
                for name in [k["target"] for k in self.keys if k["does"] == "input"]:
                    try:
                        inputs[name] = bool(self.obs.call("GetInputMute", {"inputName": name})["inputMuted"])
                    except ObsSaidNo:
                        inputs[name] = None  # this OBS has no such input
            except ObsDown as down:
                return {"connected": False, "reason": down.reason}
            except ObsSaidNo as no:
                # OBS is there and answered, so this is not "down". It answers like this while it is still starting.
                self.obs.changed("failed", f"OBS answered {no} with an error, so the phone cannot be shown what OBS is doing. OBS may still be starting.")
                return {"connected": False, "reason": "failed"}
            self.obs.changed("connected")
            return {
                "connected": True,
                "studio": studio,
                "live": scenes.get("currentProgramSceneName"),
                "preview": scenes.get("currentPreviewSceneName") if studio else None,
                "scenes": [s["sceneName"] for s in scenes.get("scenes", [])],
                "overlays": overlays,
                "mic": {"name": mic, "muted": muted},
                "inputs": inputs,
            }

    def press(self, key):
        """Do what one key does. key is an entry of self.keys, never anything the phone made up."""
        does, target = key["does"], key.get("target")
        with self.obs.lock:
            if does == "scene":
                # As Kit controls does: with Studio Mode on a scene goes to Preview, and Take sends it live.
                studio = self.obs.call("GetStudioModeEnabled")["studioModeEnabled"]
                if "expectedStudio" in key and key["expectedStudio"] != studio:
                    raise CannotDo("Studio Mode changed. Check Preview and Program before trying again.")
                try:
                    self.obs.call("SetCurrentPreviewScene" if studio else "SetCurrentProgramScene", {"sceneName": target})
                except ObsSaidNo:
                    raise CannotDo(f"This OBS has no {target} scene.") from None
            elif does == "overlay":
                try:
                    item = self._item(target)
                    showing = self.obs.call("GetSceneItemEnabled", {"sceneName": target, "sceneItemId": item})["sceneItemEnabled"]
                    self.obs.call("SetSceneItemEnabled", {"sceneName": target, "sceneItemId": item, "sceneItemEnabled": not showing})
                except ObsSaidNo:
                    raise CannotDo(f"This OBS has no {target} overlay.") from None
            elif does == "take":
                if not self.obs.call("GetStudioModeEnabled")["studioModeEnabled"]:
                    raise CannotDo("Studio Mode is off, so there is no Preview to take.")
                self.obs.call("TriggerStudioModeTransition")
            elif does == "mic":
                mic = self._mic()
                if not mic:
                    raise CannotDo("OBS has no microphone set. Start the remote with --mic and the microphone's name in OBS.")
                try:
                    self.obs.call("ToggleInputMute", {"inputName": mic})
                except ObsSaidNo:
                    raise CannotDo(f"This OBS has no input named {mic}.") from None
            elif does == "input":
                try:
                    self.obs.call("ToggleInputMute", {"inputName": target})
                except ObsSaidNo:
                    raise CannotDo(f"This OBS has no input named {target}.") from None


    def _at_once(self, request, data=None):
        """obs.call, for the first request of something a person is waiting on. It does not wait for
        the next try at OBS: if the connection has gone, or the wait after a failed try is not
        over, it connects now and asks again, once. Only for a request that is safe to send twice.
        Raises ObsDown when OBS is still not there."""
        with self.obs.lock:
            try:
                return self.obs.call(request, data)
            except ObsDown as down:
                if down.reason != "down":
                    raise  # OBS refused the password; asking again at once would only be refused again
                self.obs.retry_at = 0.0
                try:
                    return self.obs.call(request, data)
                except ObsDown as again:
                    again.sent = again.sent or down.sent  # the first try may have reached OBS
                    raise

    def cue(self, part, overlays):
        """Put a part of the plan on air: its scene, then its overlays on and every other one in
        overlays off. The scene goes on air at once, with Studio Mode on or off, as the Safe Scene
        does. The overlays are shared by the scenes and the words are sent to every page, so they
        change for viewers the moment they are switched: a scene left waiting in Preview would
        take the part before's graphics off the air before its own scene was on. Returns lines
        for the page about anything this OBS does not have; the show goes on without it. Raises
        ObsDown when OBS cannot be asked at all, and ObsSaidNo when OBS refuses the scene for any
        reason but not having it: nothing has been switched then. An ObsDown raised after OBS was sent
        a request that changes the screen, answered or not, has changed = True, so the caller can
        say that the screen may not be as it was.

        Its first request is sent with _at_once: a command pressed just as OBS comes back
        connects in that same press. Every request here is safe to send twice."""
        notes, changed, asked = [], False, []

        def ask(request, data):
            asked.append(request)
            return (self._at_once if len(asked) == 1 else self.obs.call)(request, data)

        with self.obs.lock:
            try:
                scene = part.get("scene")
                if scene:
                    try:
                        ask("SetCurrentProgramScene", {"sceneName": scene})
                        changed = True
                    except ObsSaidNo as no:
                        # Only a scene OBS does not have lets the show go on without it. Any other
                        # refusal (OBS is still starting, say) is passed on, with nothing switched.
                        if no.code != NO_SUCH:
                            raise
                        notes.append(f"This OBS has no {scene} scene, so the screen did not change.")
                wanted = part.get("overlays", [])
                for overlay in overlays:
                    try:
                        item = ask("GetSceneItemId", {"sceneName": overlay, "sourceName": overlay + " page"})["sceneItemId"]
                        ask("SetSceneItemEnabled", {"sceneName": overlay, "sceneItemId": item, "sceneItemEnabled": overlay in wanted})
                        changed = True
                    except ObsSaidNo as no:
                        # The scene has changed, so the show goes on. An overlay this OBS does not have
                        # matters only if the part wanted it. Any other refusal is said, on or off:
                        # a graphic OBS would not switch off may still be on air.
                        name = next((f"the {label} graphic" for target, label in STAGE_KEYS if target == overlay), overlay)
                        if no.code != NO_SUCH:
                            notes.append(f"OBS did not switch {name} on, so it may not be showing." if overlay in wanted else f"OBS did not switch {name} off, so it may still be showing.")
                        elif overlay in wanted:
                            notes.append(f"This OBS has no {overlay} overlay, so it was not shown.")
            except ObsDown as down:
                # down.sent: the request that failed had gone to OBS, which may have done it before the
                # connection went. Every request here but the look-up of an overlay's id changes the screen.
                down.changed = changed or (down.sent and asked[-1] != "GetSceneItemId")
                raise
        return notes

    def safe(self):
        """Put the Safe Scene on air at once, with Studio Mode on or off. It is sent with _at_once,
        so a lost connection to OBS is made again in the same press. Asking twice is safe, since
        the request names the scene. Raises ObsDown when OBS is still not there."""
        try:
            self._at_once("SetCurrentProgramScene", {"sceneName": rundown.SAFE_SCENE})
        except ObsSaidNo:
            raise CannotDo(f"This OBS has no {rundown.SAFE_SCENE}.") from None


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128  # Python 3.9 waits on only 5 at once, and drops the rest when many pages connect together
    token = remote = show = None
    pages = []  # stream-deck/pages.json, read once at start: it ships with the kit and does not change while this runs
    run = None        # rundown.Run: the current part and the times, for the Stage app
    templates = None  # rundown.load_templates(): the kinds of part and the templates
    page_pass = None  # what a kit page sends with the two token-free calls; written to server.js, new each run
    unpaired_lock = threading.Lock()
    unpaired_next = 0.0
    news = threading.Condition()  # woken when the show file has changed, for the pages listening to /api/events
    listeners = set()             # the handlers of the pages listening now; changed only while holding news
    file_was = None               # what the terminal last knew of the show file: "valid", "invalid" or "none"
    noted_lock = threading.Lock()
    noted_next = {}               # kind of refusal -> when a line about it may next be printed
    follow = None                 # which part of the plan is on air, for the Stage look's pages
    follow_lock = threading.Lock()
    program = None                # the scene OBS has on Program, as last asked; None when it did not answer
    staged = None                 # the show the Stage pages were last sent from

    def stage(self, show):
        """What the Stage look's pages are sent: the scene on Program and the part of the plan on
        air. The part comes from the run once one has started (rundown.Run.stage), and before
        that from the scene on Program (show.Follow). The first Stage page to listen starts a watch on OBS's Program scene:
        one request twice a second, however many pages listen, for as long as this program runs.
        It keeps on between pages, so a scene with no Stage page in it is still followed."""
        with self.follow_lock:
            self.staged = show
            if self.follow is None:
                self.follow = showfile.Follow()
                self.program = self._program()
                threading.Thread(target=self._watch, daemon=True).start()
            sent = self.follow.see(show, self.program, time.time())
            # Once a run has started, the part on air is the run's (the Stage app's Next item, Back
            # and Go to), and the scene on Program no longer decides it: two parts in a row on the
            # same scene are then told apart, and a scene no part names (the Safe Scene) leaves the
            # part and its clock as they are. The follower is still shown every scene, so it is
            # up to date when the run is cleared.
            if "now" in sent:
                try:
                    sent.update(self.run.stage(show) or {})
                except Exception:
                    pass  # the run cannot be read: the scene decides
            return sent

    def _program(self):
        try:
            scene = self.remote.obs.call("GetSceneList").get("currentProgramSceneName")
        except (ObsDown, ObsSaidNo):
            return None
        return scene if isinstance(scene, str) else None

    def _watch(self):
        while True:
            time.sleep(FEED_EVERY / 2)
            scene = self._program()
            with self.follow_lock:
                if scene == self.program:
                    continue
                self.program = scene
                self.follow.see(self.staged, scene, time.time())   # the follower takes the change at the time it happened
            with self.news:
                self.news.notify_all()

    def sync(self, quiet=False):
        """(the show in use, or None; why the file on disk is not valid, or None). When the file has
        changed, the keys follow the show in use, the pages that are listening are told, and the
        terminal gets one line if the file stopped being valid, is valid again or was removed."""
        with self.news:  # one reader at a time, so the keys and the terminal follow the file's changes in order
            show, error, changed = self.show.read()
            if changed:
                self.remote.set_keys(load_keys(show_keys=(show or {}).get("keys", ()), inputs=(show or {}).get("inputs", ())))
                before, self.file_was = self.file_was, "invalid" if error else "valid" if show else "none"
                if not quiet and self.file_was != before:
                    if error and show:
                        say(f"The show file is not valid, so the last good version stays in use and the file was left as it is. {error}")
                    elif error:
                        say(f"The show file is not valid, so it is not used and was left as it is. {error}")
                    elif show and before == "invalid":
                        count = len(show.get("keys", []))
                        say(f'The show file is valid again: "{show["profile"]["title"]}", with {count} key{"" if count == 1 else "s"} of its own.')
                    elif not show:
                        say("The show file was removed, so there is no show now. The pages go back to their addresses and the keys are the kit's own.")
                self.news.notify_all()
        return show, error

    def words(self):
        """The words the pages are sent now: the show's, with the current part's winning once a run is on."""
        show = self.sync()[0]
        try:
            speaking, current = self.run.speaking(show), self.run.current(show)
        except Exception:
            return rundown.words(show)  # the run cannot say which part is on: the words as they are with no run
        # After the end the last part's words stay, and the run sheet marks no part Now.
        return rundown.words(show, speaking, marked=current["itemId"] if current else None)

    def overlays(self, show):
        """Every overlay a part may switch: the ones with a key, then any other a part of the plan names."""
        found = [k["target"] for k in self.remote.snapshot()[0] if k["does"] == "overlay"]
        for part in (show or {}).get("plan", []):
            found += [name for name in part.get("overlays", []) if name not in found]
        return found

    def rundown(self, show, error=None):
        """What the Stage app's Service tab shows: the run and its times (rundown.Run.view), what OBS is doing, and the keys."""
        # Both are read while holding OBS's lock, which a command holds from its first request to OBS
        # until the run is saved. So the part and the screen in one answer are from the same moment:
        # never the part before a command with the screen after it.
        with self.remote.obs.lock:
            state = self.remote.state()
            view = self.run.view(show)
        on = state["connected"]
        view["show"] = {"title": show["profile"]["title"], "host": show["profile"]["host"]} if show else None
        view["error"] = error
        view["obs"] = state
        view["screen"] = {"safe": on and state["live"] == rundown.SAFE_SCENE}
        if view["current"]:
            scene = next(p for p in show["plan"] if p["itemId"] == view["current"]["itemId"]).get("scene")
            view["current"]["onScreen"] = state["live"] == scene if on and scene else None
        listed = self.remote.snapshot()[0]
        # One key for each graphic: the first listed, which is the kit's own. A show key for the same overlay is not a second one here.
        chosen = [dict(k, label=label) for target, label in STAGE_KEYS for k in [k for k in listed if k["does"] == "overlay" and k["target"] == target][:1]]
        chosen += [dict(k, label="Mic") for k in listed if k["does"] == "mic"][:1]  # no Take: a part goes on air when it is moved to
        # The guest's graphic has a name to show only when the plan gives one. Without it the key is off, and says why.
        if not rundown.guest(show, view["current"]["itemId"] if view["current"] else None):
            chosen = [dict(k, off="Not planned") if k.get("target") == rundown.GUEST_OVERLAY else k for k in chosen]
        view["keys"] = [{name: k[name] for name in ("key", "does", "target", "label", "off") if name in k} for k in chosen]
        return view

    def listen(self, handler):
        """Take a listening place for this page. False when all are taken. Places whose page has
        closed are freed first, so a page that reloads does not hold its old place."""
        with self.news:
            for other in [h for h in self.listeners if gone(h.connection)]:
                self.listeners.discard(other)
            if len(self.listeners) >= MAX_FEEDS:
                return False
            self.listeners.add(handler)
            return True

    def refused(self, kind, text):
        """Say that a call was refused, at most once every 30 seconds for each kind."""
        with self.noted_lock:
            now = time.monotonic()
            if now < self.noted_next.get(kind, 0.0):
                return
            self.noted_next[kind] = now + REFUSED_LINE_EVERY
        say(text)

    def unpaired(self, address, wrong):
        """A call came without the pairing token, or with a wrong one. Say so, at most once every 30 seconds."""
        with self.unpaired_lock:
            now = time.monotonic()
            if now < self.unpaired_next:
                return
            self.unpaired_next = now + UNPAIRED_LINE_EVERY
        say(f"A device at {address} called with {'a wrong' if wrong else 'no'} pairing token and was refused. "
            "To pair it, open the whole address above on it, including the part after the #.")


class Handler(BaseHTTPRequestHandler):
    server_version = "KitRemote"
    sys_version = ""
    timeout = 15

    def log_message(self, *args):
        pass  # the phone asks once a second; keep the terminal quiet

    def _send(self, status, body, content_type, extra=()):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, data, listed=None):
        """listed: the revision of the key list this answer goes with (see Remote.snapshot), sent in X-Kit-Keys."""
        self._send(status, json.dumps(data).encode("utf-8"), "application/json", [("X-Kit-Keys", listed)] if listed else ())

    def _paired(self):
        given = self.headers.get("X-Kit-Token") or ""
        if hmac.compare_digest(given.encode("utf-8", "replace"), self.server.token.encode("utf-8")):
            return True
        self._json(401, {"error": "Pair this phone first."})
        self.server.unpaired(self.client_address[0], bool(given))
        return False

    def _this_computer(self):
        """True when the call comes from one of the kit's own pages on this computer (see
        loopback_with_pass), with --lan or without. Otherwise the call is refused. The address it
        is judged by is the socket's own, self.client_address."""
        given = parse_qs(self.path.partition("?")[2]).get("pass", [""])[0]
        if loopback_with_pass(self.client_address[0], self.headers.get("Host"), self.headers.get("Origin"), given,
                              self.server.server_address[1], self.server.page_pass):
            return True
        self._json(403, {"error": "Only a page on this computer may ask for that."})
        self.server.refused("pass", f"A call from {self.client_address[0]} for the show's words or keys came without the current pass and was refused. "
                            "If it was a kit page, reload it, and check that only one remote is running.")
        return False

    def _local_headers(self):
        """A page opened from a file (as OBS opens the kit's pages) has the origin "null"; let it read
        the answer. Only an answer to a call that carried the pass gets this."""
        return [("Access-Control-Allow-Origin", "null")] if self.headers.get("Origin") == "null" else []

    def _feed(self):
        """The show's words for the kit's OBS pages, as server-sent events: once now, and again each
        time they change. It carries the words and nothing else. Who may listen is decided by the
        route that calls this (do_GET), not here.

        A Stage page asks with stage=1 and is also sent events named "stage": the scene on Program
        and the part of the plan on air (see show.Follow), once now and again each time they change."""
        server = self.server
        staged = parse_qs(self.path.partition("?")[2]).get("stage") == ["1"]
        if not server.listen(self):
            self._json(503, {"error": "Too many pages are listening."})
            return server.refused("full", f"A kit page asked for the show's words and was refused, because {MAX_FEEDS} pages are already listening. "
                                  "It asks again by itself every few seconds.")
        try:
            self.close_connection = True
            self.send_response(200)
            for name, value in [("Content-Type", "text/event-stream"), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                                ("Connection", "close")] + self._local_headers():
                self.send_header(name, value)
            self.end_headers()
            sent, sent_stage, quiet = None, None, 0
            while True:
                show = server.sync()[0]
                words = json.dumps({"words": server.words()}, sort_keys=True)
                if words != sent:
                    self.wfile.write(b"data: " + words.encode("utf-8") + b"\n\n")
                    sent, quiet = words, 0
                stage = json.dumps(server.stage(show), sort_keys=True) if staged else None
                if stage != sent_stage:
                    self.wfile.write(b"event: stage\ndata: " + stage.encode("utf-8") + b"\n\n")
                    sent_stage, quiet = stage, 0
                elif quiet >= FEED_QUIET:
                    self.wfile.write(b": still here\n\n")
                    quiet = 0
                quiet += 1
                with server.news:
                    server.news.wait(FEED_EVERY)
                    # The place may already have been given to another page, if this one closed.
                    if self not in server.listeners or gone(self.connection):
                        return
        except OSError:
            pass  # the page closed
        finally:
            with server.news:
                server.listeners.discard(self)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/presentation-output":
            # This document may bootstrap the local output pass only over loopback.
            if not loopback_with_pass(self.client_address[0], self.headers.get("Host"), self.headers.get("Origin"),
                                      self.server.page_pass, self.server.server_address[1], self.server.page_pass):
                return self._json(403, {"error": "Open the presentation output on the OBS computer."})
            html = (ROOT / "obs/pages/presentation-output.html").read_text(encoding="utf-8")
            return self._send(200, html.replace("__STAGE_OUTPUT_PASS__", self.server.page_pass).encode(),
                              "text/html; charset=utf-8")
        if path == "/api/local/presentation":
            if not self._this_computer():
                return
            if parse_qs(self.path.partition("?")[2]).get("image") is not None:
                return self._slide_image(live_only=True)
            return self._send(200, json.dumps({"slide": self.server.presentation.output()}).encode(),
                              "application/json", self._local_headers())
        if path in LOCAL_CALLS:
            if not self._this_computer():
                return
            if path == "/api/events":
                return self._feed()
            self.server.sync()
            return self._send(200, json.dumps({"keys": self.server.remote.snapshot()[0]}).encode("utf-8"), "application/json", self._local_headers())
        if path.startswith("/api/"):
            if not self._paired():
                return
            if path == "/api/presentation":
                return self._json(200, self.server.presentation.state())
            if path == "/api/presentation/image":
                return self._slide_image()
            show, error = self.server.sync()
            listed, _, revision = self.server.remote.snapshot()  # the list and its revision from one moment
            if path == "/api/state":
                return self._json(200, self.server.remote.state(), revision)
            if path == "/api/keys":
                return self._json(200, {"keys": listed, "pages": lay_out(self.server.pages, listed)}, revision)
            if path == "/api/show":
                return self._json(409, {"error": error}) if error else self._json(200, {"show": show})
            if path == "/api/rundown":
                # The answer carries the revision of the keys, as the state's does: the Keys tab is
                # drawn from this answer's "obs", and loads the keys again when the revision changes.
                try:
                    return self._json(200, self.server.rundown(show, error), revision)
                except Exception:
                    # The run or the show cannot be drawn. Say so, with the part the run is on if that
                    # can be told, so the page can still send rundown.reset with the right belief.
                    try:
                        current = self.server.run.current(show)
                    except Exception:
                        current = None
                    # What OBS is doing goes with it when it can be told, so the Keys tab still follows OBS.
                    try:
                        obs = self.server.remote.state()
                    except Exception:
                        obs = None
                    return self._json(500, {"error": "The computer could not work out where the run is. Press Start again to clear the run.", "itemId": current["itemId"] if current else None, "obs": obs}, revision)
            if path == "/api/plan":
                return self._json(200, rundown.listing(self.server.templates))
            if path == "/api/health":
                # The one program (tools/spine.py) answers this with what it checks. This program alone
                # checks nothing more than its own calls show, and says so, so the app hides its status strip.
                return self._json(200, {"spine": False})
            return self._json(405 if path in CALLS else 404, {"error": "There is no such call."})
        if path == "/":
            return self._send(302, b"", "text/plain", [("Location", STAGE)])
        # Only an exact name from FILES is served, so no path can reach another file.
        if path in FILES:
            name, content_type = FILES[path]
            try:
                return self._send(200, (ROOT / name).read_bytes(), content_type)
            except OSError:
                pass
        self._send(404, b"Not found.\n", "text/plain; charset=utf-8")

    def _slide_image(self, live_only=False):
        try:
            slide = int(parse_qs(self.path.partition("?")[2])["image"][0])
            if not 0 < slide < 2 ** 63:
                raise ValueError
        except (KeyError, ValueError):
            return self._json(400, {"error": "Choose a slide image."})
        image = self.server.presentation.image(slide, live_only)
        if image is None:
            return self._json(404, {"error": "Slide image unavailable."})
        return self._send(200, image, "image/jpeg", self._local_headers() if live_only else ())

    def _presentation_action(self, importing):
        try:
            if importing:
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 < length <= presentations.MAX_UPLOAD:
                    self.close_connection = True
                    raise presentations.PresentationError("Choose a PowerPoint file up to 25 MB.")
                if not self.server.presentation_import.acquire(blocking=False):
                    self.close_connection = True
                    return self._json(409, {"error": "A PowerPoint is already importing."})
                try:
                    slides = presentations.render_powerpoint(self.rfile.read(length))
                    self.server.presentation.append(slides)
                finally:
                    self.server.presentation_import.release()
            else:
                asked = self._asked(32 * 1024)
                if isinstance(asked, dict) and asked.get("command") == "new":
                    if not self.server.presentation_import.acquire(blocking=False):
                        return self._json(409, {"error": "Wait for the PowerPoint import to finish."})
                    try:
                        self.server.presentation.change(asked)
                    finally:
                        self.server.presentation_import.release()
                else:
                    self.server.presentation.change(asked)
        except presentations.PresentationError as error:
            return self._json(400, {"error": str(error)})
        except ValueError:
            self.close_connection = True
            return self._json(400, {"error": "Invalid slide request."})
        return self._json(200, self.server.presentation.state())

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if not path.startswith("/api/"):
            return self._send(404, b"Not found.\n", "text/plain; charset=utf-8")
        if not self._paired():
            return
        if path in ("/api/presentation", "/api/presentation/import"):
            return self._presentation_action(path.endswith("/import"))
        if path in STAGE_CALLS:
            return {"/api/rundown": self._command, "/api/plan": self._plan, "/api/safe": self._safe}[path]()
        if path != "/api/press":
            return self._json(405 if path in CALLS else 404, {"error": "There is no such call."})
        remote = self.server.remote
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= MAX_BODY:
                raise ValueError
            asked = json.loads(self.rfile.read(length).decode("utf-8"))
            if not (isinstance(asked, dict) and "key" in asked and set(asked) <= {"key", "does", "target"} and all(isinstance(value, str) for value in asked.values())):
                raise ValueError
        except ValueError:
            self.close_connection = True
            return self._json(400, {"error": "There is no such key."})
        # A page says what it believes the key does: {"key", "does", "target"}. The show file can give
        # a key's id to another scene while a phone still shows the old button, so a press is done
        # only when the belief matches the key as it is now. One of the kit's own keys, which no
        # show edit can change, is also done for a page that sends the key alone, as older pages do.
        # "Now" is the moment before OBS is sent the request: the show is read and the belief is
        # checked after this press has its turn with OBS, so an edit made while it waited counts.
        believed = "does" in asked or "target" in asked
        changed = {"error": "The keys have changed, so that press was not done. Look at the key and press it again.", "changed": True}
        try:
            with remote.obs.lock:
                self.server.sync()
                _, by_id, revision = remote.snapshot()
                key = by_id.get(asked["key"])
                own = key is not None and any(k["key"] == key["key"] for k in self.server.show.deck)
                if key is None and not believed:
                    answer = (400, {"error": "There is no such key."})
                elif key is None or (believed and (asked.get("does"), asked.get("target")) != (key["does"], key.get("target"))) or not (believed or own):
                    answer = (409, changed)
                else:
                    remote.press(key)
                    answer = (200, {"ok": True, "state": remote.state()})
        except CannotDo as cannot:
            return self._json(409, {"error": str(cannot)})
        except ObsDown as down:
            return self._json(503, {"error": "Not connected to OBS.", "reason": down.reason})
        except ObsSaidNo:
            return self._json(409, {"error": "OBS could not do that."})
        if answer[0] == 400:
            self.close_connection = True
        self._json(answer[0], answer[1], revision)

    def _asked(self, most):
        """The JSON in the body of a call. Raises ValueError when there is none, it is longer than
        most, or it is not JSON."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 < length <= most:
            self.close_connection = True  # the body was not read, so the connection cannot be used again
            raise ValueError
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except RecursionError:  # a body nested deeper than the JSON parser goes
            raise ValueError from None

    def _command(self):
        """POST /api/rundown: one rundown command, {"command", "itemId"} and "to" for a jump. itemId
        is the part the page believes is current, or null for none. The belief is checked after
        this command has its turn with OBS, right before OBS is asked for anything, as a key press's is."""
        server, remote = self.server, self.server.remote
        try:
            asked = self._asked(MAX_BODY)
            if not (isinstance(asked, dict) and set(asked) <= {"command", "itemId", "to"} and asked.get("command") in rundown.COMMANDS and "itemId" in asked
                    and (asked["itemId"] is None or isinstance(asked["itemId"], str))
                    and (isinstance(asked.get("to"), str) if asked["command"] == "rundown.jump" else "to" not in asked)):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": "That is not a rundown command."})
        try:
            with remote.obs.lock:
                show, _ = server.sync()
                try:
                    state, part = server.run.step(show, asked["command"], asked["itemId"], asked.get("to"))
                except rundown.Stale:
                    return self._json(409, {"error": "The show had already moved, so that was not done. Look at the part it is on and press again.", "changed": True})
                except rundown.Refused as refused:
                    return self._json(409, {"error": str(refused)})
                notes = remote.cue(part, server.overlays(show)) if part else []
                server.run.commit(state)
                # The command is done. If the run cannot be drawn, the answer still says so, with no run in it.
                try:
                    view = server.rundown(show)
                except Exception:
                    view = None
        except ObsDown as down:
            if getattr(down, "changed", False):  # OBS was told to change the screen before the connection went
                return self._json(503, {"error": "The connection to OBS was lost part-way, so the show did not move, but the screen may have changed. Look at it, then press again.", "reason": down.reason})
            return self._json(503, {"error": "Not connected to OBS, so the show did not move.", "reason": down.reason})
        except ObsSaidNo:  # OBS refused the part's scene, and not because it has no such scene (see Remote.cue)
            return self._json(409, {"error": "OBS is not ready yet, so the show did not move. Press again in a moment."})
        except OSError:
            # OBS was asked first, so the part's scene may already be on screen.
            return self._json(500, {"error": "The run could not be saved on the computer, so the show did not move. The screen may have changed. Look at it before you press again."})
        with server.news:
            server.news.notify_all()  # the pages that are listening get the new part's words
        self._json(200, {"ok": True, "notes": notes, "rundown": view} if view is not None else {"ok": True, "notes": notes})

    def _safe(self):
        """POST /api/safe: the Safe Scene on air at once. It needs the pairing token and no belief:
        it is right whatever the show is doing. The body is read, so the connection can be used
        again, and never looked at: a page that is behind, or sends something else, still gets
        the Safe Scene. Only a body over MAX_BODY, which is not read, is refused."""
        server = self.server
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY:
            self.close_connection = True  # the body was not read, so the connection cannot be used again
            return self._json(400, {"error": "That is too much to send with Safe scene. Send nothing."})
        self.rfile.read(length)
        try:
            server.remote.safe()
        except CannotDo as cannot:
            return self._json(409, {"error": str(cannot)})
        except ObsDown as down:
            return self._json(503, {"error": "Not connected to OBS.", "reason": down.reason})
        # The Safe Scene is on air. Nothing that goes wrong from here may turn that into an error:
        # if the run cannot be drawn, the answer says it worked and carries no run.
        try:
            answer = {"ok": True, "rundown": server.rundown(server.sync()[0])}
        except Exception:
            answer = {"ok": True}
        self._json(200, answer)

    def _plan(self):
        """POST /api/plan: {"show": a draft} and optionally "template" (fill the plan from it), "add"
        (add a part of that kind) or "was" (the profile the parts' words were filled from, when the
        title, host or handle has changed since: the words made from it are made again). Answers
        with the draft as changed and the sum of its parts against the end time. It saves nothing;
        PUT /api/show does that."""
        server = self.server
        try:
            asked = self._asked(showfile.MAX_BYTES + MAX_BODY)
            if not (isinstance(asked, dict) and "show" in asked and set(asked) <= {"show", "template", "add", "was"}
                    and all(isinstance(asked[name], str) for name in ("template", "add") if name in asked)
                    and isinstance(asked.get("was", {}), dict) and all(isinstance(value, str) for value in asked.get("was", {}).values())):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": "Send the draft show as JSON."})
        try:
            draft = showfile.validate(asked["show"], server.show.deck)
            if "was" in asked:
                rundown.refill(server.templates, draft.get("plan", []), asked["was"], draft["profile"])
            if "template" in asked:
                # While the run holds any of the template's ids, for the saved show or for the draft, the parts get ids of their own: see rundown.fill.
                saved = server.sync()[0]
                draft["plan"] = rundown.fill(server.templates, asked["template"], draft["profile"], (server.run.known(saved) if saved else set()) | server.run.known(draft))
            if "add" in asked:
                # A new part's id is never one the saved show or the run holds: see rundown.new_part.
                known = {part["itemId"] for part in (server.sync()[0] or {}).get("plan", [])} | server.run.known()
                draft["plan"] = draft.get("plan", []) + [rundown.new_part(server.templates, asked["add"], draft.get("plan", []), draft["profile"], known)]
            draft = showfile.validate(draft, server.show.deck)
        except (showfile.ShowError, rundown.Refused) as error:
            return self._json(400, {"error": str(error)})
        self._json(200, {"show": draft, "check": rundown.check_plan(draft, server.templates)})

    def do_PUT(self):
        """PUT /api/show replaces the show file with the show in the body, if it is valid."""
        path = self.path.split("?", 1)[0]
        if not path.startswith("/api/"):
            return self._send(404, b"Not found.\n", "text/plain; charset=utf-8")
        if not self._paired():
            return
        if path != "/api/show":
            return self._json(405 if path in CALLS else 404, {"error": "There is no such call."})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if not 0 < length <= showfile.MAX_BYTES:
            self.close_connection = True
            if length > 0:
                return self._json(413, {"error": f"A show file may be at most {showfile.MAX_BYTES // 1024} KB."})
            return self._json(400, {"error": "Send the show as JSON."})
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, RecursionError):  # RecursionError: a body nested deeper than the JSON parser goes
            return self._json(400, {"error": "show: the body is not JSON."})
        was = self.server.sync()[0]
        try:
            saved = self.server.show.save(data)
        except showfile.ShowError as error:
            # 409: the file on disk is the one that is not valid, and it was left as it is.
            return self._json(409 if error.on_disk else 400, {"error": str(error)})
        except OSError:
            return self._json(500, {"error": "The show file could not be written."})
        self.server.sync()
        answer = {"ok": True, "show": saved}
        with self.server.remote.obs.lock:  # a command holds this from its look at the run until the run is saved
            if self.server.run.dropped(was, saved):
                # The show moved to another day, so the run that was going on is not this show's. It is
                # cleared now, in the file too: saving the first day again must not bring it back.
                answer["runDropped"] = True
                try:
                    self.server.run.commit(rundown.fresh(rundown.stamp(saved, "startsAt")))
                except OSError:
                    pass  # the run file could not be written; the run is no run for the new show all the same
        with self.server.news:
            self.server.news.notify_all()
        self._json(200, answer)


def mic_lines(state, mic, given):
    """The start-up lines that name the input the mic key mutes. mic is the --mic name, given now or remembered."""
    change = "To use another input, start with --mic and its name in OBS."
    source = "The name was given with --mic and is remembered for later runs." if given else "The name is remembered from an earlier --mic."
    if not state["connected"]:
        if mic:
            return [f'  The mic key is set to mute "{mic}". {source}', f"  {change}"]
        return ["  The mic key will mute the first microphone under OBS's Settings > Audio.", f"  {change} The remote remembers it."]
    found = state["mic"]
    if mic and found["muted"] is None:
        return [f'  OBS has no input named "{mic}", so the mic key will do nothing. {source}',
                "  Start with --mic and the exact name of an input in OBS's Audio Mixer."]
    if mic:
        return [f'  The mic key mutes "{mic}". {source}', f"  {change}"]
    if not found["name"]:
        return ["  OBS has no microphone set under Settings > Audio, so the mic key will do nothing.",
                "  Start with --mic and the name of the input to mute, as OBS's Audio Mixer shows it. The remote remembers it."]
    return [f'  The mic key mutes "{found["name"]}", the first microphone under OBS\'s Settings > Audio.',
            "  If you speak into another input, the key will mute the wrong one.",
            f"  {change} The remote remembers it."]


def arguments(description=None):
    """The options this program takes. tools/spine.py adds its own to the same parser."""
    parser = argparse.ArgumentParser(description=description or __doc__.splitlines()[0])
    parser.add_argument("--lan", action="store_true", help="answer phones on the same network (default: this computer only)")
    parser.add_argument("--port", type=int, default=8770, help="port to listen on (default 8770)")
    parser.add_argument("--mic", help="the OBS input the mic key mutes (default: OBS's first microphone); remembered for later runs, and --mic \"\" forgets it")
    parser.add_argument("--new-token", action="store_true", help="make a new pairing token; every phone must pair again")
    parser.add_argument("--connection-file", type=Path, default=ROOT / "obs/pages/media/connection.js", help="where OBS's port and password are read from")
    parser.add_argument("--token-file", type=Path, default=ROOT / "obs/pages/media/remote.json", help=argparse.SUPPRESS)
    parser.add_argument("--show-file", type=Path, help="the show file (default: obs/pages/media/show.json)")
    parser.add_argument("--server-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--run-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--clock-file", type=Path, help=argparse.SUPPRESS)  # for the tests: see file_clock
    return parser


def build(args, server_class=None, handler_class=None):
    """The server, set up and not yet serving, and the lines to print; or 1 when it cannot start,
    after printing why. tools/spine.py passes its own server and handler classes."""
    server_class, handler_class = server_class or Server, handler_class or Handler
    try:
        obs_port, password = load_connection(args.connection_file)
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        print(f"OBS's connection details were not found in {args.connection_file}.\n"
              "Close OBS and run Install Streamer Kit first. It turns on OBS's WebSocket server and saves the port and password there.")
        return 1
    # Open the port before saving anything. If a remote is already running on it, this one stops
    # here and the file that one's phones are paired with is left as it was.
    try:
        server = server_class(("0.0.0.0" if args.lan else "127.0.0.1", args.port), handler_class)
    except OSError as error:
        print(f"Port {args.port} could not be opened ({error.strerror or error}). Is the remote already running? Try --port with another number.")
        return 1
    token, mic, replaced = load_saved(args.token_file, new=args.new_token, mic=args.mic)
    server.token = token
    presentation_folder = args.token_file.parent / "presentation"
    presentation_folder.mkdir(mode=0o700, exist_ok=True)
    server.presentation = presentations.Queue(presentation_folder / "slides.sqlite3")
    server.presentation_import = threading.Lock()
    # The show file, the run and server.js sit beside the token file, in obs/pages/media unless a test moved it.
    deck = load_keys()
    server.show = ShowFile(args.show_file or args.token_file.parent / "show.json", deck)
    server.remote = Remote(Obs(obs_port, password), deck, mic=mic)
    server.pages = load_pages()
    server.templates = rundown.load_templates()
    server.run = rundown.Run(args.run_file or args.token_file.parent / "run.json", file_clock(args.clock_file) if args.clock_file else time.time)
    show, show_error = server.sync(quiet=True)
    port = server.server_address[1]
    server.page_pass = secrets.token_urlsafe(24)
    server_file = args.server_file or args.token_file.parent / "server.js"
    told_pages = save_server(server_file, port, server.page_pass)

    # One address: the app's. The phone remote's old address is still answered and is not printed.
    lines = ["Streamer Kit", f"  The app, on this computer: http://127.0.0.1:{port}{STAGE}#{token}"]
    if args.lan:
        address = lan_address()
        if address:
            lines.append(f"  The app, on your phone:    http://{address}:{port}{STAGE}#{token}")
        else:
            lines.append("  This computer has no network address right now, so a phone cannot reach it.")
        lines.append("  The phone must be on the same Wi-Fi. Traffic to it is plain HTTP: someone watching that Wi-Fi could")
        lines.append("  copy the address and press these keys. They could not learn the OBS password.")
    else:
        lines.append("  Only this computer can open it. Start with --lan to use a phone on the same Wi-Fi.")
    lines.append("  The app's tabs: Plan to plan the show, Service to run it, Keys for the kit's keys, and Presentations.")
    lines.append("  The part after # pairs a device. Treat the address like a password, and use --new-token to replace it.")
    if replaced:
        lines.append(f"  The pairing token saved in {args.token_file} could not be read, so a new one was made.")
        lines.append("  Every phone must pair again with the address above.")
    state = server.remote.state()
    if state["connected"]:
        lines.append(f"  Connected to OBS. On air: {state['live']}.")
    elif state["reason"] == "password":
        lines.append("  OBS refused the password. Close OBS and run Install Streamer Kit again, then restart this.")
    elif state["reason"] == "failed":
        lines.append("  OBS answered but could not say what it is doing. It may still be starting; the remote keeps asking.")
    else:
        lines.append(f"  OBS is not answering on port {obs_port}. Open OBS; the remote connects by itself when it is up.")
    lines += mic_lines(state, mic, given=bool(args.mic))
    if show:
        count = len(show.get("keys", []))
        lines.append(f'  Show file: "{show["profile"]["title"]}", with {count} key{"" if count == 1 else "s"} of its own. ({server.show.path})')
    elif show_error:
        lines.append(f"  The show file {server.show.path} is not valid, so it is not used and was left as it is.")
        lines.append(f"  {show_error}")
    if not told_pages:
        lines.append(f"  {server_file} could not be written, so the kit's OBS pages and Kit controls cannot ask for the show's words or keys.")
    return server, lines


def main():
    built = build(arguments().parse_args())
    if built == 1:
        return 1
    server, lines = built
    print("\n".join(lines) + "\n\nPress Control + C to stop.", flush=True)
    server.remote.obs.tell = say  # from here on, one line each time the connection to OBS changes
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
