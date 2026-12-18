#!/usr/bin/env python3
"""Runs tools/remote.py and tools/build_obs.py against a stand-in OBS (tools/fake_obs.py) and
checks what they do. It never connects to this computer's OBS, and it uses its own connection,
token and show files and its own made-up OBS settings folder, all in a temporary folder. Exits 1
on any failure.

Run: python3 tools/test_remote.py
"""
import http.client
import json
import os
import re
import select
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import build_obs
import fake_obs
import remote as kit_remote
import rundown
import show as showfile

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "fake-OBS-pass-7Qx_zr41"
WRONG_PASSWORD = "not-the-pass-5Lm_wd08"
ADDRESS = re.compile(r"http://([0-9.]+):(\d+)/obs/pages/stage\.html#(\S+)")  # the app's address, the only kind printed
CHANGES = {"SetCurrentProgramScene", "SetCurrentPreviewScene", "TriggerStudioModeTransition", "SetSceneItemEnabled", "ToggleInputMute"}
failures = []
seen = []  # every response the remote gave, headers and body, to search for the password at the end


def check(ok, message):
    print(("ok    " if ok else "FAIL  ") + message)
    if not ok:
        failures.append(message)


class Remote:
    """tools/remote.py as a person would start it, on a free port, pointed at the stand-in OBS."""

    def __init__(self, tmp, name, obs_port, password, *options):
        assert obs_port != fake_obs.OBS_PORT, "the tests never use the real OBS port"
        self.connection = Path(tmp) / f"{name}-connection.js"
        self.connection.write_text("// test file\nwindow.KIT_CONNECTION = " + json.dumps({"port": obs_port, "password": password}) + ";\n", encoding="utf-8")
        self.token_file = Path(tmp) / f"{name}-remote.json"
        self.start(*options)

    def start(self, *options):
        # Listed before it is started, so it is stopped at the end whatever happens after this line.
        if self not in remotes_made:
            remotes_made.append(self)
        self.process = subprocess.Popen(
            [sys.executable, str(ROOT / "tools/remote.py"), "--port", "0", "--connection-file", str(self.connection),
             "--token-file", str(self.token_file), *options],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.output, self.addresses, self.lines = "", [], []
        # It prints its addresses and then serves. A blank line ends the list.
        while True:
            line = self.process.stdout.readline()
            self.output += line
            self.addresses += ADDRESS.findall(line)
            if not line or (self.addresses and not line.strip()):
                break
        self.started = bool(self.addresses)
        if self.started:
            self.host, port, self.token = self.addresses[0]
            self.port = int(port)
        # Everything it prints after that is kept in self.lines, for the checks on what the terminal shows.
        self.reader = threading.Thread(target=lambda out, lines: lines.extend(iter(out.readline, "")), args=(self.process.stdout, self.lines), daemon=True)
        self.reader.start()

    def stop(self):
        if self.process.stdout.closed:
            return  # stopped already
        self.process.terminate()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
        self.reader.join(timeout=5)
        self.process.stdout.close()

    def printed(self, text, wait=2.0):
        """How many lines printed since it started serving hold this text. Waits up to `wait` seconds for a first one."""
        deadline = time.time() + wait
        while time.time() < deadline and not any(text in line for line in self.lines):
            time.sleep(0.05)
        return sum(text in line for line in self.lines)

    def ask(self, method, path, token=None, body=None, host=None, headers=None):
        """(status, parsed JSON or None, body text). The path goes out exactly as written."""
        connection = http.client.HTTPConnection(host or self.host, self.port, timeout=10)
        headers = dict(headers or {})
        if token is not None:
            headers["X-Kit-Token"] = token
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body).encode("utf-8")
        if body is not None:
            headers["Content-Type"] = "application/json"
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        text = response.read().decode("utf-8", "replace")
        seen.append(f"{response.status} {response.reason}\n{response.msg}\n{text}")
        self.answered = response.msg  # the last answer's headers
        connection.close()
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        return response.status, parsed, text

    def state(self):
        return self.ask("GET", "/api/state", self.token)[1]

    def press(self, key, believed=None):
        """Press a key. believed is what the page thinks the key does, {"does", "target"}, as the phone page sends it."""
        return self.ask("POST", "/api/press", self.token, dict({"key": key}, **(believed or {})))


def pressed(fake, remote, key, believed=None):
    """Press one key. Returns (status, body, the requests OBS received because of it)."""
    before = len(fake.requests)
    status, body, _ = remote.press(key, believed)
    return status, body, fake.requests[before:]


fakes_made = []  # stand-in OBSes made part-way through, stopped at the end
remotes_made = []  # remotes started part-way through, stopped at the end
DEEP = "[" * 200000  # under showfile.MAX_BYTES, and deeper than any Python's JSON parser goes before it raises RecursionError
EXAMPLE = json.loads((ROOT / "obs/show.example.json").read_text(encoding="utf-8"))
# The keys a show adds after the kit's: its own, then a mute key for each audio input it names.
added_by = lambda show: show.get("keys", []) + [{"key": f"in:{n}", "title": name, "does": "input", "target": name} for n, name in enumerate(show.get("inputs", []))]


class Feed:
    """One page listening to GET /api/events, read in the background until it is closed."""

    def __init__(self, port, host="127.0.0.1", headers=None, path="/api/events"):
        self.raw = b""
        self.sock = socket.create_connection((host, port), timeout=10)
        lines = {"Host": f"127.0.0.1:{port}", "Accept": "text/event-stream", **(headers or {})}
        self.sock.sendall((f"GET {path} HTTP/1.1\r\n" + "".join(f"{name}: {value}\r\n" for name, value in lines.items()) + "\r\n").encode("ascii"))
        self.sock.settimeout(None)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        try:
            while True:
                chunk = self.sock.recv(65536)
                if not chunk:
                    return
                self.raw += chunk
        except OSError:
            pass

    def head(self, wait=5.0):
        """(status, the header lines in lower case) once they have arrived."""
        deadline = time.time() + wait
        while time.time() < deadline and b"\r\n\r\n" not in self.raw:
            time.sleep(0.02)
        head = self.raw.split(b"\r\n\r\n", 1)[0].decode("latin-1")
        return (int(head.split(" ")[1]) if head.count(" ") else 0), head.lower()

    def messages(self):
        body = self.raw.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in self.raw else b""
        return [json.loads(line[6:]) for line in body.decode("utf-8", "replace").split("\n") if line.startswith("data: ") and line.endswith("}")]

    def got(self, words, wait=5.0):
        """True once the newest message carries exactly these words."""
        deadline = time.time() + wait
        while time.time() < deadline and (self.messages() or [None])[-1] != {"words": words}:
            time.sleep(0.05)
        return (self.messages() or [None])[-1] == {"words": words}

    def close(self):
        seen.append(self.raw.decode("utf-8", "replace"))
        for end in (lambda s: s.shutdown(socket.SHUT_RDWR), lambda s: s.close()):
            try:
                end(self.sock)
            except OSError:
                pass


def page_pass(folder):
    """The pass the remote wrote for the kit's own pages in server.js, as a page opened from that folder reads it."""
    told = (Path(folder) / "server.js").read_text(encoding="utf-8")
    return json.loads(told.split("window.KIT_SERVER = ", 1)[1].rstrip().rstrip(";"))["pass"]


def show_checks(tmp):
    """The show file through the remote: /api/show, the keys it adds, and the two calls for pages on this computer."""
    folder = Path(tmp) / "show"
    folder.mkdir()
    fake = fake_obs.FakeObs(PASSWORD)
    fakes_made.append(fake)
    remote = Remote(folder, "main", fake.port, PASSWORD)
    remotes_made.append(remote)
    show_file = folder / "show.json"
    kit_keys = kit_remote.load_keys()
    keys = lambda: remote.ask("GET", "/api/keys", remote.token)[1]["keys"]

    def calm(method, path, body=None):
        """remote.ask with the token, or (None, None, "") when the remote dropped the call without an answer."""
        try:
            return remote.ask(method, path, remote.token, body)
        except (OSError, http.client.HTTPException):
            return None, None, ""

    put = lambda data: calm("PUT", "/api/show", data)

    # ---- no show file ----
    check(remote.ask("GET", "/api/show", remote.token)[:2] == (200, {"show": None}) and keys() == kit_keys and not show_file.exists(),
          "with no show file, /api/show says there is no show and the keys are the kit's own, as before")
    check("Show file" not in remote.output and "show file" not in remote.output, "and the terminal says nothing about a show")
    asks = [("GET", "/api/show", None), ("PUT", "/api/show", EXAMPLE)]
    check(all(remote.ask(m, p, None, b)[0] == 401 for m, p, b in asks) and all(remote.ask(m, p, "wrong" + remote.token, b)[0] == 401 for m, p, b in asks)
          and all(remote.ask(m, p + "?token=" + remote.token, None, b)[0] == 401 for m, p, b in asks) and not show_file.exists(),
          "reading or writing the show without the pairing token in the header gets 401, and nothing is written")
    server_file = folder / "server.js"
    told = server_file.read_text(encoding="utf-8") if server_file.is_file() else ""
    told_js = json.loads(told.split("window.KIT_SERVER = ", 1)[1].rstrip().rstrip(";")) if "window.KIT_SERVER = " in told else {}
    check(set(told_js) == {"port", "pass"} and told_js["port"] == remote.port and isinstance(told_js["pass"], str) and len(told_js["pass"]) >= 20,
          "at start it writes server.js beside its token file, holding the port it listens on, a pass for the kit's own pages, and nothing else")
    check(remote.token not in told and PASSWORD not in told, "that file holds neither the token nor the OBS password")
    passed = "?pass=" + told_js.get("pass", "")
    # Whoever serves this folder with a static web server lets any website include the file as a script.
    # So its one statement sets the pass only in a real document that was opened from a file.
    code = [line for line in told.splitlines() if line.strip() and not line.startswith("//")]
    check(len(code) == 1 and code[0].startswith("if (") and "location.protocol === 'file:'" in code[0].split(") window.KIT_SERVER = ")[0]
          and "document.all" in code[0].split(") window.KIT_SERVER = ")[0] and told.count("KIT_SERVER") == 1 and code[0].endswith("};"),
          f"the one statement in server.js sets the port and pass only when a document opened from a file includes it (wrote: {code[0][:110] if code else told!r})")
    check(told_js.get("pass", "x") not in remote.output and (os.name == "nt" or stat.S_IMODE(server_file.stat().st_mode) == 0o600),
          "the pass is not printed, and only this computer's user can read the file")

    # ---- writing a show ----
    status, body, _ = put(EXAMPLE)
    check(status == 200 and body.get("show") == EXAMPLE and showfile.load(show_file, kit_keys) == EXAMPLE, f"PUT /api/show checks the show and writes the show file (got {status})")
    check(remote.ask("GET", "/api/show", remote.token)[:2] == (200, {"show": EXAMPLE}), "GET /api/show gives it back")
    check(keys() == kit_keys + added_by(EXAMPLE), "the show's own keys are added after the kit's, with no restart")
    check([p.name for p in folder.iterdir() if p.name.startswith(".show")] == [], "the save leaves no temporary file behind")

    # ---- a show key whose scene OBS does not have ----
    state = remote.state()
    status, body, sent = pressed(fake, remote, "8", {"does": "scene", "target": "Prayer Wall"})
    check("Prayer Wall" not in state["scenes"] and status == 409 and "Prayer Wall" in body.get("error", "") and fake.program != "Prayer Wall",
          "a show key for a scene this OBS does not have is refused with 409, and the answer names the scene")
    check(state["overlays"].get("LT: Verse") is None and remote.press("v", {"does": "overlay", "target": "LT: Verse"})[1].get("error") == "This OBS has no LT: Verse overlay." and remote.state()["connected"] is True, "a show key for an overlay this OBS does not have is marked in state and refused with 409")
    fake.scenes.append("Prayer Wall")
    status, body, sent = pressed(fake, remote, "8", {"does": "scene", "target": "Prayer Wall"})
    check(status == 200 and [r for r in sent if r[0] in CHANGES] == [("SetCurrentProgramScene", {"sceneName": "Prayer Wall"})] and body["state"]["live"] == "Prayer Wall",
          "once OBS has the scene, the show key sends SetCurrentProgramScene for it")

    # ---- a show edit gives a key's id to another scene while a phone still shows the old button ----
    revision = lambda path: (remote.ask("GET", path, remote.token), remote.answered.get("X-Kit-Keys"))[1]
    had = revision("/api/keys")
    check(bool(had) and revision("/api/state") == had and revision("/api/rundown") == had, "the key list, the state and the run all carry the same revision of the keys")
    moved = dict(EXAMPLE, keys=[dict(EXAMPLE["keys"][0], title="Break", target="Break")] + EXAMPLE["keys"][1:])
    fake.program = "Host"
    check(put(moved)[0] == 200 and revision("/api/state") not in (None, had) and revision("/api/keys") == revision("/api/state") == revision("/api/rundown"),
          "when the show's keys change, the revision changes, so an open phone page knows to load the keys again")
    status, body, sent = pressed(fake, remote, "8", {"does": "scene", "target": "Prayer Wall"})  # the open phone still shows Prayer Wall on this key
    check(status == 409 and (body or {}).get("changed") is True and sent == [] and fake.program == "Host",
          f"a press that believes key 8 is Prayer Wall, when the show now gives that id to Break, is refused with 409 and OBS is sent nothing (got {status}, sent {sent}, on air {fake.program})")
    status, body, sent = pressed(fake, remote, "8")  # a page from before this change, which does not say what it believes
    check(status == 409 and (body or {}).get("changed") is True and sent == [] and fake.program == "Host",
          f"a press of a show key that does not say what it believes is refused the same way (got {status}, sent {[r[0] for r in sent]}, on air {fake.program})")
    status, body, sent = pressed(fake, remote, "8", {"does": "scene", "target": "Break"})
    check(status == 200 and [r for r in sent if r[0] in CHANGES] == [("SetCurrentProgramScene", {"sceneName": "Break"})], "a press that believes what the show now says is done")
    status, body, sent = pressed(fake, remote, "2")
    check(status == 200 and [r for r in sent if r[0] in CHANGES] == [("SetCurrentProgramScene", {"sceneName": "Host"})], "one of the kit's own keys still works from a page that says nothing of what it believes")
    status, body, sent = pressed(fake, remote, "3", {"does": "scene", "target": "Watch / Discuss"})
    check(status == 200 and fake.program == "Watch / Discuss", "and from a page that says what it believes, when that is right")
    codes = [pressed(fake, remote, "2", {"does": "scene", "target": "Break"}), pressed(fake, remote, "m", {"does": "overlay", "target": "LT: Host"}), pressed(fake, remote, "h", {"does": "overlay"})]
    check(all(status == 409 and body.get("changed") is True and sent == [] for status, body, sent in codes) and fake.program == "Watch / Discuss", "a wrong belief about one of the kit's own keys is refused too, and OBS is sent nothing")
    check(pressed(fake, remote, "m", {"does": "mic"})[0] == 200 and pressed(fake, remote, "m", {"does": "mic"})[0] == 200, "the mic key, which has no target, is pressed with its action alone")
    check(put(dict(EXAMPLE, keys=EXAMPLE["keys"][1:]))[0] == 200 and pressed(fake, remote, "8", {"does": "scene", "target": "Prayer Wall"})[:1] == (409,) and pressed(fake, remote, "8")[0] == 400,
          "a press that believes in a key the show no longer has gets 409, and one that believes nothing gets 400 as any unknown key does")
    codes = [remote.ask("POST", "/api/press", remote.token, body)[0] for body in ({"key": "2", "does": 5}, {"key": "2", "target": ["Host"]}, {"key": "2", "does": "scene", "target": "Host", "more": 1}, {"does": "scene"})]
    check(codes == [400] * 4, f"a press whose belief is not text, or that holds anything else, gets 400 (got {codes})")
    check(put(EXAMPLE)[0] == 200 and keys() == kit_keys + added_by(EXAMPLE), "the example show is put back for the checks that follow")

    # ---- a press that waits behind a slow OBS request, while the show is edited ----
    fake.program = "Host"
    hold, results = threading.Event(), {}
    fake.on_request = lambda kind, data: hold.wait(3) if kind == "GetSceneList" else None  # OBS is slow to answer the state call
    slow = threading.Thread(target=lambda: results.update(state=remote.state()))
    slow.start()
    time.sleep(0.4)  # the state call now holds the connection to OBS
    count = len(fake.requests)
    waiting = threading.Thread(target=lambda: results.update(press=remote.press("8", {"does": "scene", "target": "Prayer Wall"})))
    waiting.start()
    time.sleep(0.4)  # the press is waiting its turn
    edited = put(moved)[0]  # key 8 is given to Break while the press waits
    fake.on_request = None
    hold.set()
    slow.join(10), waiting.join(10)
    status, body, _ = results.get("press", (None, None, None))
    changes = [r for r in fake.requests[count:] if r[0] in CHANGES]
    check(edited == 200 and status == 409 and (body or {}).get("changed") is True and changes == [] and fake.program == "Host",
          f"a press that waited behind a slow OBS request while the show gave its key to another scene is refused with 409, and OBS is sent nothing for it (got {status}, sent {changes}, on air {fake.program})")
    check(put(EXAMPLE)[0] == 200 and keys() == kit_keys + added_by(EXAMPLE), "the example show is put back again")

    # ---- a show that is not valid is refused, and the file stays as it was ----
    kept = show_file.read_bytes()
    key = EXAMPLE["keys"][0]
    twice = dict(EXAMPLE, keys=[key, dict(key, title="Again", target="Another")])
    refusals = [
        (twice, ("keys[1].key", "keys[0]"), "a key id used twice"),
        (dict(EXAMPLE, keys=[dict(key, key="h")]), ("keys[0].key", "LT: Host"), "a key id the Stream Deck already has"),
        (dict(EXAMPLE, keys=[dict(key, does="stream")]), ("keys[0].does",), "a stream key"),
        (dict(EXAMPLE, keys=[dict(key, does="record")]), ("keys[0].does",), "a record key"),
        (dict(EXAMPLE, keys=[dict(key, does="mic")]), ("keys[0].does",), "a mic key"),
        (dict(EXAMPLE, password="x"), ("password",), "a field the format does not know"),
        ([EXAMPLE], ("show",), "a list"),
        (b'{"schemaVersion": 1, ', ("JSON",), "a body that is not JSON"),
        (DEEP.encode("utf-8"), ("JSON",), "a body nested deeper than Python will parse"),
    ]
    for data, names, what in refusals:
        status, body, _ = put(data)
        check(status == 400 and all(name in (body or {}).get("error", "") for name in names) and show_file.read_bytes() == kept,
              f"PUT /api/show with {what} gets 400, the error names {' and '.join(names)}, and the show file is as it was (got {status}: {(body or {}).get('error', '')[:90]})")
    status, _, _ = put(b" " * (showfile.MAX_BYTES + 1))
    check(status == 413 and show_file.read_bytes() == kept, f"a body over the size limit gets 413 and the file is as it was (got {status})")
    # A valid show that is under the limit as it is sent, and over it as the file is written.
    part = {"title": "Part", "kind": "talk", "durationSeconds": 60, "scene": "Host", "short": "x", "overlays": [f"o{n}" for n in range(20)],
            "words": {"host": {"title": "Hi", "note": "", "step": ""}}}
    wide = json.dumps(dict(EXAMPLE, plan=[dict(part, itemId=f"p{n}") for n in range(500)]), separators=(",", ":")).encode("utf-8")
    status, body, _ = put(wide)
    after = [remote.ask("GET", "/api/show", remote.token)[0], put(EXAMPLE)[0]]
    check(len(wide) < showfile.MAX_BYTES and status == 400 and "large" in (body or {}).get("error", "") and show_file.read_bytes() == kept and after == [200, 200],
          f"a valid show whose written file would be over the limit gets 400, the file is as it was, and the show can still be read and saved (got {status}, then {after})")
    check(remote.ask("PUT", "/api/show", remote.token)[0] == 400 and keys() == kit_keys + added_by(EXAMPLE), "a PUT with no body gets 400, and the keys are unchanged")
    codes = [remote.ask("POST", "/api/show", remote.token, EXAMPLE)[0], remote.ask("DELETE", "/api/show", remote.token)[0], remote.ask("PUT", "/api/keys", remote.token, {})[0],
             remote.ask("PUT", "/api/other", remote.token, {})[0], remote.ask("PUT", "/obs/pages/remote.html", remote.token, {})[0]]
    check(all(code in (404, 405, 501) for code in codes) and show_file.read_bytes() == kept, f"the show can only be read with GET and written with PUT (got {codes})")

    # ---- the words feed, for the kit's OBS pages on this computer ----
    feed = Feed(remote.port, headers={"Origin": "null"}, path="/api/events" + passed)
    status, head = feed.head()
    check(status == 200 and "content-type: text/event-stream" in head and "access-control-allow-origin: null" in head,
          f"GET /api/events answers a page on this computer with no token, as server-sent events a page opened from a file may read (got {status})")
    check(feed.got(rundown.words(EXAMPLE)) and len(feed.messages()) == 1, "it sends the show's words at once")
    changed = json.loads(json.dumps(EXAMPLE))
    changed["plan"][0]["words"]["starting-soon"]["title"] = "A new title, sent live"
    check(put(changed)[0] == 200 and feed.got(rundown.words(changed), wait=3), "after PUT /api/show the new words are sent to the page that is listening, within three seconds")
    changed["plan"][0]["words"]["starting-soon"]["title"] = "Edited by hand"
    changed["keys"] = [{"key": "9", "title": "Q and A", "does": "scene", "target": "Q and A"}]
    show_file.write_text(json.dumps(changed), encoding="utf-8")
    check(feed.got(rundown.words(changed), wait=4), "after the show file is edited by hand the new words are sent too")
    check(keys() == kit_keys + added_by(changed), "and the keys follow the edited file")

    # ---- a show file that stops being valid while the remote runs: the last good show stays in use, and the file is not overwritten ----
    broken = json.dumps(twice)
    sent_before = len(feed.messages())
    show_file.write_text('{"schemaVersion": 1, "profile": {"title": "Half wr', encoding="utf-8")  # as an editor's autosave leaves it mid-edit
    status, body, _ = remote.ask("GET", "/api/show", remote.token)
    time.sleep(2.5)  # longer than the feed takes to send a change
    check(status == 409 and "JSON" in body.get("error", "") and feed.messages()[sent_before:] == [] and feed.got(rundown.words(changed), wait=0),
          f"when the show file is half written, GET /api/show gets 409 with the reason, and the page that is listening keeps the words it had (got {status}, then {feed.messages()[sent_before:]})")
    check(keys() == kit_keys + added_by(changed) and remote.ask("GET", "/api/local/keys" + passed)[1] == {"keys": kit_keys + added_by(changed)},
          "and the show's own keys stay, on the phone and in Kit controls")
    show_file.write_text(broken, encoding="utf-8")
    status, body, _ = remote.ask("GET", "/api/show", remote.token)
    check(status == 409 and "keys[1].key" in body.get("error", "") and keys() == kit_keys + added_by(changed) and feed.got(rundown.words(changed), wait=0) and feed.messages()[sent_before:] == [],
          f"GET /api/show names the field that is wrong in the file on disk, while the last good show's words and keys stay in use (got {status})")
    status, body, _ = put(EXAMPLE)
    check(status == 409 and "keys[1].key" in body.get("error", "") and show_file.read_text(encoding="utf-8") == broken and [p.name for p in folder.iterdir() if "show" in p.name] == ["show.json"],
          f"PUT /api/show does not overwrite a show file that is not valid: 409, the error names the field, and the file is exactly as it was (got {status})")
    told = [line for line in remote.lines if "show file is not valid" in line]
    check(remote.printed("show file is not valid") == 1 and "last good version stays in use" in told[0] and "JSON" in told[0],
          f"the terminal says once, for both bad saves, that the show file is not valid and that the last good version stays in use, with the reason (lines: {told})")
    # ---- nor is one nested too deeply to parse ----
    mended = json.loads(json.dumps(EXAMPLE))
    mended["plan"][0]["words"]["starting-soon"]["title"] = "Mended by hand"
    show_file.write_text(json.dumps(mended), encoding="utf-8")
    check(feed.got(rundown.words(mended), wait=4) and keys() == kit_keys + added_by(EXAMPLE), "mended by hand, the show file is used again: the new words are sent and the keys follow it")
    again = [line for line in remote.lines if "valid again" in line]
    count = len(EXAMPLE["keys"])
    check(remote.printed("valid again") == 1 and f'"{EXAMPLE["profile"]["title"]}"' in again[0] and f"{count} key" in again[0],
          f"the terminal says once that the show file is valid again, with its title and how many keys of its own it has (lines: {again})")
    show_file.write_text(DEEP, encoding="utf-8")
    answers = [calm("GET", "/api/keys")[:2], calm("GET", "/api/show")[:2], put(EXAMPLE)[:2]]
    check(answers[0][0] == 200 and (answers[0][1] or {}).get("keys") == kit_keys + added_by(EXAMPLE) and [status for status, _ in answers[1:]] == [409, 409]
          and all("nested" in (body or {}).get("error", "") for _, body in answers[1:]) and show_file.read_text(encoding="utf-8") == DEEP,
          f"a show file nested too deeply to parse is not read and not overwritten: the last good show's keys stay, and GET and PUT /api/show get 409 with the reason (got {[status for status, _ in answers]})")
    check(remote.printed("show file is not valid") == 2 and any("nested" in line for line in remote.lines) and remote.printed("Traceback", wait=0.3) == 0,
          "the terminal says that this show file is not valid too, with no traceback")
    show_file.unlink()
    check(feed.got({}, wait=4) and remote.ask("GET", "/api/show", remote.token)[:2] == (200, {"show": None}) and keys() == kit_keys,
          "with the file moved away there is no show: the pages are sent no words, so they go back to their addresses, and the keys are the kit's own")
    for _ in range(5):
        keys()
    check(remote.printed("show file was removed") == 1, f"the terminal says once that the show file was removed (got {remote.printed('show file was removed', wait=0)})")
    check(put(EXAMPLE)[0] == 200 and feed.got(rundown.words(EXAMPLE), wait=3), "and a new one can be written")
    about_file = [line for line in remote.lines if "show file" in line]
    check(len(about_file) == 4 and not any(remote.token in line or told_js["pass"] in line or PASSWORD in line for line in about_file),
          f"those lines about the show file are four in all, and none holds the token, the pass or the OBS password (got {len(about_file)})")
    stream = feed.raw.decode("utf-8", "replace")
    check(remote.token not in stream and PASSWORD not in stream and "password" not in stream.lower() and "token" not in stream.lower(), "nothing the feed sent holds the token or the OBS password")
    check(all(set(message) == {"words"} for message in feed.messages()), "every message holds the words and nothing else")
    sent_words = json.dumps(feed.messages())
    _, listed, listed_text = remote.ask("GET", "/api/local/keys" + passed)
    check(str(fake.port) not in sent_words and PASSWORD not in sent_words and "KIT_CONNECTION" not in sent_words
          and set(listed or {}) == {"keys"} and all(set(k) <= {"key", "title", "does", "target"} for k in listed["keys"])
          and str(fake.port) not in listed_text and PASSWORD not in listed_text,
          "the feed holds the show's words and the key list holds keys: neither holds OBS's port or password from connection.js")

    # ---- the Stage look's pages: the scene on Program and the part of the plan on air ----
    def stage_events(listener):
        body = listener.raw.split(b"\r\n\r\n", 1)[1].decode("utf-8", "replace") if b"\r\n\r\n" in listener.raw else ""
        return [json.loads(block.split("\ndata: ", 1)[1]) for block in body.split("\n\n") if block.startswith("event: stage\ndata: ")]

    def stage_got(listener, wait=4.0, **want):
        deadline = time.time() + wait
        while time.time() < deadline and not (stage_events(listener) and all(stage_events(listener)[-1].get(k) == v for k, v in want.items())):
            time.sleep(0.05)
        return bool(stage_events(listener)) and all(stage_events(listener)[-1].get(k) == v for k, v in want.items())

    check(not any("event:" in line for line in stream.split("\n")), "a page that does not ask for the Stage events is sent none")
    fake.program = "Host"
    before = len(fake.requests)
    stage = Feed(remote.port, headers={"Origin": "null"}, path="/api/events" + passed + "&stage=1")
    started = time.time()
    check(stage_got(stage, scene="Host", name="Your name", handle="@yourchannel", now="Welcome", next="Watch", question=""),
          f"asked with stage=1, the feed also sends the scene on Program and the part of the plan on air (got {stage_events(stage)[-1:]})")
    ends = (stage_events(stage) or [{}])[-1].get("ends") or 0
    check(abs(ends / 1000 - (started + 300)) < 5, "with the time the part runs out: its length on from when it came on air")
    check({"words": rundown.words(EXAMPLE)} in stage.messages(), "and the words as before")
    status, _, _ = remote.press("3", {"does": "scene", "target": "Watch / Discuss"})
    check(status == 200 and stage_got(stage, scene="Watch / Discuss", now="Watch", next="Prayer", question="What stood out to you about this scene?"),
          f"when a key puts Watch / Discuss on Program, the pages are sent that part and its question (got {stage_events(stage)[-1:]})")
    since = (stage_events(stage) or [{}])[-1].get("since") or 0
    check(abs(since / 1000 - time.time()) < 5, "and when the scene got there, which is the shutter's cue")
    count = len(stage_events(stage))
    time.sleep(2.5)
    check(len(stage_events(stage)) == count, "while nothing changes, no Stage event is sent")
    asked = [kind for kind, _ in fake.requests[before:]]
    check(set(asked) <= {"GetSceneList", "GetStudioModeEnabled", "SetCurrentProgramScene", "SetCurrentPreviewScene", "GetSceneItemId", "GetSceneItemEnabled", "GetSpecialInputs", "GetInputMute"}
          and 2 <= asked.count("GetSceneList") <= 2 * (time.time() - started) + 6,
          "following the scene asks OBS only for its scene list, at most twice a second")
    text = stage.raw.decode("utf-8", "replace")
    check(remote.token not in text and PASSWORD not in text and "password" not in text.lower() and "token" not in text.lower(), "nothing the Stage events hold is the token or the OBS password")
    stage.close()
    pressed_at = time.time()
    remote.press("6", {"does": "scene", "target": "Closing"})
    time.sleep(2)
    later = Feed(remote.port, headers={"Origin": "null"}, path="/api/events" + passed + "&stage=1")
    check(stage_got(later, scene="Closing", now="Close", next="") and abs(stage_events(later)[-1]["since"] / 1000 - pressed_at) < 1.5,
          f"a scene change made while no Stage page listens is still followed, and timed from when it happened (got {stage_events(later)[-1:]})")
    later.close()

    # ---- who the two token-free calls answer ----
    own = {"Host": f"127.0.0.1:{remote.port}"}
    status, body, _ = remote.ask("GET", "/api/local/keys" + passed, headers={"Origin": "null"})
    check(status == 200 and body == {"keys": kit_keys + added_by(EXAMPLE)} and remote.answered.get("Access-Control-Allow-Origin") == "null",
          "GET /api/local/keys gives a kit page on this computer the same keys, with the pass and no token")
    check(remote.ask("GET", "/api/local/keys" + passed)[0] == 200 and remote.answered.get("Access-Control-Allow-Origin") is None, "an answer to anything but a local file carries no permission for another site to read it")
    strangers = [{"Host": "evil.example"}, {"Host": f"evil.example:{remote.port}"}, {"Origin": "https://evil.example"}, {"Origin": f"http://evil.example:{remote.port}"}]
    codes = [remote.ask("GET", path + passed, headers=h)[0] for path in ("/api/events", "/api/local/keys") for h in strangers]
    check(all(code == 403 for code in codes), f"both calls are refused (403) when the page is another site's, or reached this computer under another name, even with the pass (got {codes})")
    # A sandboxed frame on any website has the origin "null" too, as a page opened from a file has. It cannot read server.js, so it has no pass.
    no_pass = ["", "?pass=", "?pass=wrong" + told_js.get("pass", ""), "?pass=" + remote.token, "?token=" + remote.token]
    answers = []
    for path in ("/api/events", "/api/local/keys"):
        for query in no_pass:
            for headers in ({"Origin": "null"}, {}):
                code, _, said = remote.ask("GET", path + query, headers=headers)
                answers.append((code, remote.answered.get("Access-Control-Allow-Origin"), "words" in said or "keys" in said))
    check(all(answer == (403, None, False) for answer in answers),
          f"without the pass both calls are refused (403), to a page with the origin null as to any other, and the refusal gives no permission to read it (got {sorted(set(answers))})")
    crowd = [Feed(remote.port, headers={"Origin": "null"}) for _ in range(kit_remote.MAX_FEEDS)]
    codes = {listener.head()[0] for listener in crowd}
    late = Feed(remote.port, headers={"Origin": "null"}, path="/api/events" + passed)
    check(codes == {403} and late.head()[0] == 200 and late.got(rundown.words(EXAMPLE)),
          f"{kit_remote.MAX_FEEDS} listeners without the pass are each refused and take no place: a kit page is still answered (got {sorted(codes)}, then {late.head()[0]})")
    for listener in crowd + [late]:
        listener.close()
    # ---- text that cannot be saved ----
    kept = show_file.read_bytes()
    half = json.loads(json.dumps(EXAMPLE))
    half["profile"]["title"] = "\ud800"
    status, body, _ = put(half)
    check(status == 400 and "profile.title" in (body or {}).get("error", "") and show_file.read_bytes() == kept and [p.name for p in folder.iterdir() if p.name.startswith(".show")] == [],
          f"PUT /api/show with half of a character pair in a text gets 400 naming the field, and the show file is as it was (got {status}: {(body or {}).get('error', '')[:90]})")
    check(remote.printed("Traceback", wait=0.3) == 0 and remote.printed("Error", wait=0) == 0 and remote.state()["connected"] is True, "and the remote prints no error and keeps answering")
    codes = [remote.ask(method, path, remote.token, {})[0] for path in ("/api/events", "/api/local/keys") for method in ("POST", "PUT")]
    check(all(code in (404, 405) for code in codes), f"neither call can be used to write (got {codes})")
    feed.close()

    # ---- the show at start ----
    remote.stop()
    remote.start()
    check(remote.started and keys() == kit_keys + added_by(EXAMPLE) and f'Show file: "{EXAMPLE["profile"]["title"]}"' in remote.output, "started with a show file, the remote has its keys and names the show in the terminal")
    remote.stop()
    show_file.write_text(broken, encoding="utf-8")
    remote.start()
    check(remote.started and keys() == kit_keys and "is not valid" in remote.output and "keys[1].key" in remote.output and show_file.read_text(encoding="utf-8") == broken,
          "started with a show file that is not valid, it says so with the field, runs with the kit's own keys, and leaves the file as it is")
    remote.stop()
    show_file.write_text(DEEP, encoding="utf-8")
    remote.start()
    check(remote.started and keys() == kit_keys and "is not valid" in remote.output and "nested" in remote.output and "Traceback" not in remote.output and show_file.read_text(encoding="utf-8") == DEEP,
          "started with a show file nested too deeply to parse, it says so, runs with the kit's own keys, and leaves the file as it is")
    remote.stop()
    elsewhere = folder / "elsewhere.json"
    elsewhere.write_text(json.dumps(changed), encoding="utf-8")
    remote.start("--show-file", str(elsewhere))
    check(remote.started and keys() == kit_keys + added_by(changed), "--show-file reads the show from another file")

    # ---- pages that reload often do not use up the listening places ----
    # OBS loads a browser source again each time its scene goes on air, so listeners close and open all the time.
    fresh = "?pass=" + page_pass(folder)
    codes = []
    began = time.time()
    for _ in range(6):
        group = [Feed(remote.port, headers={"Origin": "null"}, path="/api/events" + fresh) for _ in range(12)]
        codes += [listener.head()[0] for listener in group]
        for listener in group:
            listener.close()
    after = Feed(remote.port, headers={"Origin": "null"}, path="/api/events" + fresh)
    took = time.time() - began
    check(codes.count(200) == 72 and after.head()[0] == 200 and after.got(rundown.words(changed)) and took < 8,
          f"12 listeners opened and closed 6 times over, {took:.1f} seconds in all, are each answered, and a new listener straight after is too (got {sorted(set(codes))} with {codes.count(503)} refused, then {after.head()[0]})")
    after.close()
    check(remote.printed("already listening", wait=0.5) == 0, "and the terminal says nothing about places, since none ran out")

    # ---- what the terminal says when a page is refused ----
    crowd = [Feed(remote.port, headers={"Origin": "null"}, path="/api/events" + fresh) for _ in range(kit_remote.MAX_FEEDS)]
    held = {listener.head()[0] for listener in crowd}
    late = [Feed(remote.port, headers={"Origin": "null"}, path="/api/events" + fresh) for _ in range(6)]
    refused = [listener.head()[0] for listener in late]
    full = [line for line in remote.lines if "already listening" in line]
    check(held == {200} and refused == [503] * 6 and remote.printed("already listening") == 1 and str(kit_remote.MAX_FEEDS) in full[0],
          f"with every place taken, six more listeners are refused with 503 and the terminal says so once, not six times (got {refused}, lines: {len(full)})")
    crowd[0].close()
    room = Feed(remote.port, headers={"Origin": "null"}, path="/api/events" + fresh)
    check(room.head()[0] == 200, f"and when one listener closes, the next page is answered at once (got {room.head()[0]})")
    for listener in crowd[1:] + late + [room]:
        listener.close()
    codes = [remote.ask("GET", path + query, headers={"Origin": "null"})[0] for path in ("/api/events", "/api/local/keys") for query in ("", "?pass=", "?pass=stale" + fresh[6:], "?pass=x")]
    stale = [line for line in remote.lines if "current pass" in line]
    check(codes == [403] * 8 and remote.printed("current pass") == 1 and "only one remote" in stale[0],
          f"eight calls without the current pass are refused with 403 and print one line, which says what to check (got {codes}, lines: {len(stale)})")
    check(not any(remote.token in line or fresh[6:] in line or PASSWORD in line for line in remote.lines) and len(remote.lines[1:]) == 2,
          f"those two lines are all it printed, and neither holds the token, the pass or the OBS password (printed after the start: {len(remote.lines[1:])})")
    types = {kind for kind, _ in fake.requests}
    check(types <= kit_remote.REQUESTS and not any(re.search(r"Stream|Record|Virtual|Replay|Output|Create|Remove", kind) for kind in types),
          "through all of this OBS was sent only the remote's own requests: none that streams, records, or adds or removes anything")

    # ---- with --lan the two token-free calls still answer only this computer ----
    wide = Remote(folder, "lan", fake.port, PASSWORD, "--lan", "--show-file", str(elsewhere))
    remotes_made.append(wide)
    lan = [host for host, _, _ in wide.addresses if not host.startswith("127.")]
    if lan:
        local = {"Host": f"127.0.0.1:{wide.port}"}
        wide_pass = "?pass=" + page_pass(folder)
        codes = [wide.ask("GET", path + wide_pass, host=lan[0], headers=h)[0] for path in ("/api/events", "/api/local/keys") for h in (local, {"Host": f"{lan[0]}:{wide.port}"}, dict(local, Origin="null"))]
        check(all(code == 403 for code in codes), f"with --lan, a call that arrives over the network address ({lan[0]}) is refused both, whatever it claims (got {codes})")
        claims = dict(local, **{"X-Forwarded-For": "127.0.0.1", "Forwarded": "for=127.0.0.1", "X-Real-IP": "127.0.0.1", "Origin": "null"})
        answers = [wide.ask("GET", path + wide_pass, host=lan[0], headers=claims) for path in ("/api/events", "/api/local/keys")]
        check(all(code == 403 and "words" not in text and "keys" not in text for code, _, text in answers),
              f"with --lan, a call on the network address with the right pass, Host: 127.0.0.1:{wide.port} and X-Forwarded-For: 127.0.0.1 is refused both (got {[a[0] for a in answers]})")
        check(wide.ask("GET", "/api/keys", wide.token, host=lan[0])[0] == 200 and wide.ask("GET", "/api/show", wide.token, host=lan[0])[1] == {"show": changed},
              "while a paired phone there still reads the keys and the show with its token")
        near = Feed(wide.port, path="/api/events" + wide_pass)
        check(near.head()[0] == 200 and near.got(rundown.words(changed)) and wide.ask("GET", "/api/local/keys" + wide_pass)[0] == 200, "and with --lan a page on this computer is still answered")
        near.close()
    else:
        print("skip  this computer has no network address, so the token-free calls were not tried over one")


def pages_checks(tmp):
    """The pages of keys (stream-deck/pages.json) and the show file's audio inputs through the remote."""
    folder = Path(tmp) / "pages"
    folder.mkdir()
    fake = fake_obs.FakeObs(PASSWORD)
    fakes_made.append(fake)
    (folder / "show.json").write_text(json.dumps({"schemaVersion": 1, "profile": {"title": "Inputs", "host": "Test"}, "inputs": ["Speech mic", "Not In OBS"]}), encoding="utf-8")
    remote = Remote(folder, "main", fake.port, PASSWORD)
    remotes_made.append(remote)
    kit_keys = kit_remote.load_keys()
    speech = {"key": "in:0", "title": "Speech mic", "does": "input", "target": "Speech mic"}
    missing = {"key": "in:1", "title": "Not In OBS", "does": "input", "target": "Not In OBS"}

    answer = remote.ask("GET", "/api/keys", remote.token)[1]
    laid = {page["id"]: page["keys"] for page in answer.get("pages", [])}
    check(list(laid) == ["show", "scenes", "sound"] and [page["title"] for page in answer["pages"]] == ["Show", "Scenes", "Sound"],
          "the keys come with the pages of stream-deck/pages.json, in its order")
    check(laid.get("show") == ["0", "t", "h", "g", "p", "a", "r", "m", "in:0"] and laid.get("scenes") == ["1", "2", "3", "4", "7", "5", "6", "0", "t"] and laid.get("sound") == ["in:0", "in:1", "0"],
          f"each page lists the ids of its keys, in order, with free positions and page links left out (got {laid})")
    check(answer["keys"] == kit_keys + [speech, missing], "each audio input the show file names is a key after the others, with an id no show key can have")
    check(remote.ask("GET", "/api/keys")[0] == 401, "the pages are not given without the pairing token")
    check(remote.state().get("inputs") == {"Speech mic": False, "Not In OBS": None}, "state says whether each input is muted, and null for one this OBS does not have")

    belief = lambda key: {"does": key["does"], "target": key["target"]}
    status, body, sent = pressed(fake, remote, "in:0", belief(speech))
    check(status == 200 and fake.inputs["Speech mic"] is True and body["state"]["inputs"]["Speech mic"] is True
          and [kind for kind, _ in sent if kind in CHANGES] == ["ToggleInputMute"] and fake.sent("ToggleInputMute")[-1] == {"inputName": "Speech mic"},
          f"pressing an input key mutes that input and nothing else (got {status})")
    status, body, _ = pressed(fake, remote, "in:0", belief(speech))
    check(status == 200 and fake.inputs["Speech mic"] is False and body["state"]["inputs"]["Speech mic"] is False, "pressing it again unmutes it")
    status, body, sent = pressed(fake, remote, "in:0")
    check(status == 409 and body.get("changed") is True and not [kind for kind, _ in sent if kind in CHANGES], f"an input key pressed by id alone is not done: the show file can move it (got {status})")
    status, body, sent = pressed(fake, remote, "in:0", {"does": "input", "target": "Mic/Aux"})
    check(status == 409 and body.get("changed") is True and fake.inputs["Mic/Aux"] is False, "nor one pressed as another input")
    status, body, _ = pressed(fake, remote, "in:1", belief(missing))
    check(status == 409 and "Not In OBS" in body.get("error", "") and remote.state()["connected"] is True, f"an input this OBS lacks is refused by name and the connection stays up (got {status})")

    # The show file loses an input: the key list follows, and a press of the old key is not done.
    (folder / "show.json").write_text(json.dumps({"schemaVersion": 1, "profile": {"title": "Inputs", "host": "Test"}, "inputs": ["Mic/Aux"]}), encoding="utf-8")
    listed = remote.ask("GET", "/api/keys", remote.token)[1]["keys"]
    status, body, _ = pressed(fake, remote, "in:0", belief(speech))
    check(listed[-1] == {"key": "in:0", "title": "Mic/Aux", "does": "input", "target": "Mic/Aux"} and status == 409 and body.get("changed") is True and fake.inputs["Mic/Aux"] is False,
          "when the show file's inputs change, a phone still showing the old key at that place mutes nothing")

    # Every key is on some page, also the ones no page names.
    pages = kit_remote.load_pages()
    overlay = {"key": "v", "title": "Verse", "does": "overlay", "target": "LT: Verse"}
    extra = [{"key": f"s{n}", "title": f"S{n}", "does": "scene", "target": f"S {n}"} for n in range(6)]
    full = kit_remote.load_keys(show_keys=[overlay] + extra, inputs=[f"In {n}" for n in range(showfile.MAX_INPUTS)])
    laid = {page["id"]: page["keys"] for page in kit_remote.lay_out(pages, full)}
    check(laid["show"] == ["0", "t", "h", "g", "p", "a", "r", "v", "m", "in:0"], f"a show file's own overlay key goes after the kit's overlays on Show (got {laid['show']})")
    check(laid["scenes"] == ["1", "2", "3", "4", "7", "5", "6", "0", "s0", "s1", "s2", "s3", "s4", "s5", "t"],
          f"scenes past the last scene place go after the other scenes, before Take (got {laid['scenes']})")
    check(laid["sound"] == [f"in:{n}" for n in range(showfile.MAX_INPUTS)] + ["0"], "Sound has a key for every input a show file may name")
    check({i for keys in laid.values() for i in keys} == {k["key"] for k in full}, "so no key the remote serves is left off the phone")
    check(kit_remote.lay_out([], full) == [] and sorted(kit_remote.lay_out([{"id": "only", "title": "Only", "keys": []}], full)[0]["keys"]) == sorted(k["key"] for k in full),
          "with no pages there is nothing to lay out, and a page that names nothing still gets every key")

    # load_pages gives no pages for a file that is missing or is not a pages file, so the phone falls back to its groups.
    bad = folder / "bad-pages.json"
    cases = {"missing": None, "not JSON": "{", "no pages": "{}", "an unknown kind of entry": {"pages": [{"id": "a", "title": "A", "keys": [{"hotkey": "F1"}]}]},
             "two things in one entry": {"pages": [{"id": "a", "title": "A", "keys": [{"key": "0", "scene": 1}]}]}, "a link to no page": {"pages": [{"id": "a", "title": "A", "keys": [{"page": "b"}]}]},
             "two pages with one id": {"pages": [{"id": "a", "title": "A", "keys": []}, {"id": "a", "title": "B", "keys": []}]}, "a scene place that is not a count": {"pages": [{"id": "a", "title": "A", "keys": [{"scene": True}]}]},
             "an id that could not be an element's": {"pages": [{"id": "A b", "title": "A", "keys": []}]},
             "an id that ends in a line break": {"pages": [{"id": "show\n", "title": "A", "keys": []}]},
             "an id the phone page already uses": {"pages": [{"id": "note", "title": "A", "keys": []}]},
             "an id that is another page's heading": {"pages": [{"id": "show-title", "title": "A", "keys": []}]},
             "nested too deeply to parse": DEEP}
    wrong = []
    for name, content in cases.items():
        if content is None:
            bad.unlink(missing_ok=True)
        else:
            bad.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        if kit_remote.load_pages(bad) != []:
            wrong.append(name)
    check(not wrong, f"a pages file that is missing or wrong gives no pages (wrong: {wrong})")
    bad.write_text(json.dumps({"pages": [{"id": "a", "title": "A", "keys": [None, {"key": "0"}, {"scene": 0}, {"input": 1}, {"page": "a"}]}]}), encoding="utf-8")
    check(len(kit_remote.load_pages(bad)) == 1, "and one with every kind of entry is read")


def local_page_checks():
    """kit_remote.loopback_with_pass: the one check behind the two token-free calls. The peer address
    is the socket's, and no header can stand in for it."""
    ask = lambda peer="127.0.0.1", host="127.0.0.1:8000", origin=None, given="the-pass": kit_remote.loopback_with_pass(peer, host, origin, given, 8000, "the-pass")
    check(ask() is True and ask(origin="null") is True and ask(host="localhost:8000", origin="http://localhost:8000") is True,
          "loopback_with_pass: a call from this computer's own address, to its own name, with the pass, is local")
    others = ["192.168.1.20", "10.0.0.7", "0.0.0.0", "", "::1", "::ffff:192.168.1.20", "127.0.0.1, 192.168.1.20", None]
    check(not any(ask(peer=peer) or ask(peer=peer, origin="null") for peer in others),
          "loopback_with_pass: a call from any other peer address is not local, though its Host, Origin and pass are all right")
    check(not any([ask(host="evil.example"), ask(host="192.168.1.20:8000"), ask(host=None), ask(origin="https://evil.example"), ask(origin="http://127.0.0.1:9"),
                   ask(given=""), ask(given="wrong"), kit_remote.loopback_with_pass("127.0.0.1", "127.0.0.1:8000", None, "", 8000, None),
                   kit_remote.loopback_with_pass("127.0.0.1", "127.0.0.1:8000", None, "", 8000, "")]),
          "loopback_with_pass: from this computer, a wrong Host, another site's Origin, a wrong pass or no pass at all is not local")
    check(kit_remote.Handler._this_computer.__code__.co_names.count("loopback_with_pass") == 1 and "client_address" in kit_remote.Handler._this_computer.__code__.co_names,
          "the handler asks loopback_with_pass, and gives it the socket's peer address")
    feed_names = set(kit_remote.Handler._feed.__code__.co_names)
    check(not feed_names & {"client_address", "loopback_with_pass", "_this_computer", "page_pass"},
          "the feed itself does not decide who may listen: the route does, before it starts the feed")


def snapshot_checks():
    """The key list and its revision are read together, and a closed page is told from one that is still there."""
    one = kit_remote.load_keys()
    two = one + [{"key": "8", "title": "Mine", "does": "scene", "target": "Break"}]
    remote = kit_remote.Remote(None, one)
    name = lambda keys: kit_remote.hashlib.sha256(json.dumps(keys, sort_keys=True).encode("utf-8")).hexdigest()[:12]
    stop = threading.Event()

    def flip():
        while not stop.is_set():
            remote.set_keys(two)
            remote.set_keys(one)

    flipper = threading.Thread(target=flip, daemon=True)
    flipper.start()
    torn = 0
    for _ in range(20000):
        keys, by_key, revision = remote.snapshot()
        torn += revision != name(keys) or list(by_key) != [k["key"] for k in keys]
    stop.set()
    flipper.join(5)
    check(torn == 0, f"Remote.snapshot gives the key list, its lookup and its revision from one moment, while another thread keeps replacing the keys ({torn} of 20000 were mixed)")
    handler = kit_remote.Handler
    names = set(handler.do_GET.__code__.co_names) | set(handler.do_POST.__code__.co_names) | set(handler._json.__code__.co_names)
    check("snapshot" in names and not names & {"keys", "by_key", "revision"},
          f"the handlers take the keys and the revision from snapshot alone, never one after the other ({sorted(names & {'keys', 'by_key', 'revision'})})")

    # ---- a listener whose socket has a high descriptor number ----
    try:
        import fcntl
        import resource
        high = 3000 if resource.getrlimit(resource.RLIMIT_NOFILE)[0] > 3000 else None
    except ImportError:
        high = None
    if high:
        near, far = socket.socketpair()
        listener = socket.socket(fileno=fcntl.fcntl(near.fileno(), fcntl.F_DUPFD, high))
        near.close()
        check(listener.fileno() >= high and kit_remote.gone(listener) is False, f"a listener that is still there is not taken for a closed one because its descriptor number is high ({listener.fileno()})")
        far.sendall(b"x")
        check(kit_remote.gone(listener) is False, "nor when it has sent something, which is read and dropped")
        far.close()
        if hasattr(select, "poll"):
            check(kit_remote.gone(listener) is True, "and once its page has closed, it is reported as gone")
        listener.close()
        check(kit_remote.gone(listener) is False, "a socket that cannot be checked at all is not reported as a closed page; the next write to it will tell")
    else:
        print("skip  descriptors cannot be numbered this high here, so a listener with a high one was not tried")
    near, far = socket.socketpair()
    check(kit_remote.gone(near) is False and (far.close(), kit_remote.gone(near))[1] is True, "with an ordinary descriptor, an open page is there and a closed one is gone")
    near.close()


def build_function_checks(tmp):
    """build_obs's two functions, called directly as another program would: one only reads OBS and
    says what is missing, the other backs up the scene collection and then adds what it is given."""
    folder = Path(tmp) / "build-functions"
    scenes_folder = folder / "obs-studio/basic/scenes"
    scenes_folder.mkdir(parents=True)
    fake = fake_obs.FakeObs(PASSWORD)
    fakes_made.append(fake)
    collection = scenes_folder / "Streamer_Kit.json"
    collection.write_text(json.dumps({"name": fake_obs.COLLECTION, "sources": []}), encoding="utf-8")
    show = showfile.validate({
        "schemaVersion": 1, "profile": {"title": "Function test", "host": "Sam"},
        "keys": [{"key": "8", "title": "Prayer\nwall", "does": "scene", "target": "Prayer Wall"}],
        "scenes": [{"name": "Prayer Wall", "page": "break.html", "feed": "prayer-wall"}, {"name": "Host", "page": "break.html"}],
    }, kit_remote.load_keys())
    backups = lambda: sorted(p.name for p in scenes_folder.iterdir() if ".before-kit-" in p.name)
    files = lambda: sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))
    order = []  # (request, was the backup there when it arrived?)
    fake.on_request = lambda kind, data: order.append((kind, bool(backups())))
    had, before, on_disk = list(fake.scenes), fake.dump(), files()

    # ---- (a) what is missing: reads only ----
    found = build_obs.missing(show, fake.port, PASSWORD)
    check([add["scene"] for add in found["adds"]] == ["Prayer Wall"] and found["adds"][0]["source"] == "Prayer Wall page" and found["collection"] == fake_obs.COLLECTION,
          f"build_obs.missing returns the one scene the show names and OBS lacks, with its page source (got {[add['scene'] for add in found['adds']]})")
    check(any('"Host"' in line for line in found["left"]) and found["cannot"] == [], "and says the Host scene OBS already has is left as it is")
    kinds = [kind for kind, _ in fake.requests]
    check(bool(kinds) and set(kinds) <= build_obs.READS and all(kind.startswith("Get") for kind in kinds) and not any(kind.startswith("Create") for kind in kinds),
          f"build_obs.missing sends OBS no create request, only requests that read ({sorted(set(kinds))})")
    check(fake.dump() == before and files() == on_disk and backups() == [], "it changes nothing in OBS and writes no file, not even a backup")

    # ---- (b) add what it is given: the backup first ----
    was = collection.read_bytes()
    existing = dict(found["adds"][0], scene="Host", source="Host page")  # a list that wrongly names a scene OBS already has
    lines, count = [], len(order)
    result = build_obs.add([existing] + found["adds"], found["collection"], fake.port, PASSWORD, config=folder / "obs-studio", say=lines.append)
    changes = [(kind, there) for kind, there in order[count:] if not kind.startswith("Get")]
    check(bool(changes) and changes[0][0] == "CreateScene" and all(there for _, there in changes) and len(backups()) == 1
          and result["backup"] == scenes_folder / backups()[0] and result["backup"].read_bytes() == was,
          f"build_obs.add writes the backup of the scene collection before its first create request reaches OBS (changes: {[kind for kind, _ in changes]})")
    check(fake.scenes == had + ["Prayer Wall"] and set(fake.made) == {"Prayer Wall page"} and (result["scenes"], result["sources"], result["lost"]) == (1, 1, False),
          f"it creates only what the list holds that OBS lacks: the Prayer Wall scene and its page (scenes: {fake.scenes[len(had):]}, made: {sorted(fake.made)})")
    check(fake.dump(had) == before and "Host page" not in fake.inputs and any("Host" in line for line in lines),
          "a scene of the same name that OBS already had is untouched, byte for byte, gets no page, and is named in what it says")
    check({kind for kind, _ in fake.requests} <= build_obs.REQUESTS, "both functions together sent only build_obs's own requests")

    # ---- (b) with no backup possible, nothing is created ----
    (folder / "none/basic/scenes").mkdir(parents=True)
    count = len(fake.requests)
    result = build_obs.add([dict(found["adds"][0], scene="One More", source="One More page")], found["collection"], fake.port, PASSWORD, config=folder / "none")
    check(result["backup"] is None and (result["scenes"], result["sources"]) == (0, 0) and "One More" not in fake.scenes
          and not [kind for kind, _ in fake.requests[count:] if not kind.startswith("Get")],
          "build_obs.add creates nothing when the scene collection file cannot be found to back up")
    # ---- (b) a second add in the same program keeps the first backup ----
    first = backups()[0]
    collection.write_text(json.dumps({"name": fake_obs.COLLECTION, "sources": ["after the first add"]}), encoding="utf-8")
    result = build_obs.add([dict(found["adds"][0], scene="Game", source="Game page")], found["collection"], fake.port, PASSWORD, config=folder / "obs-studio")
    check(len(backups()) == 2 and (scenes_folder / first).read_bytes() == was and result["backup"] != scenes_folder / first
          and result["backup"].read_bytes() == collection.read_bytes() and "Game" in fake.scenes,
          f"a second build_obs.add in the same program writes its backup under a new name, and the first backup still holds the collection as it was before the kit (backups: {backups()})")
    count = len(fake.requests)
    result = build_obs.add([], found["collection"], fake.port, PASSWORD, config=folder / "obs-studio")
    check(result["backup"] is None and len(fake.requests) == count and len(backups()) == 2, "given an empty list it makes no backup and sends OBS nothing")
    fake.on_request = None

    # ---- a scene's page source and another scene the show names want the same name ----
    clash = showfile.validate({
        "schemaVersion": 1, "profile": {"title": "Name test", "host": "Sam"},
        "scenes": [{"name": "Prayer", "page": "break.html"}, {"name": "Prayer page", "page": "closing.html"}],
    }, kit_remote.load_keys())
    found = build_obs.missing(clash, fake.port, PASSWORD)
    plan = {item["scene"]: item["source"] for item in found["adds"]}
    check(plan == {"Prayer": None, "Prayer page": "Prayer page page"} and any('"Prayer page"' in line and '"Prayer"' in line and "empty" in line for line in found["left"]),
          f"when the show names a scene Prayer with a page and a scene Prayer page, the dry run keeps the name for the scene and says Prayer starts empty (plan: {plan})")
    lines, before_scenes = [], list(fake.scenes)
    result = build_obs.add(found["adds"], found["collection"], fake.port, PASSWORD, config=folder / "obs-studio", say=lines.append)
    check(fake.scenes == before_scenes + ["Prayer", "Prayer page"] and (result["scenes"], result["sources"]) == (2, 1) and not any(line.strip().startswith("!") for line in lines)
          and fake.made.get("Prayer page page", {}).get("scene") == "Prayer page" and "Prayer" not in {made["scene"] for made in fake.made.values()},
          f"and apply does what the dry run said: both scenes are made, OBS refuses nothing, and a second run has nothing left ({result['scenes']} scenes, {result['sources']} sources, {[l for l in lines if '!' in l]})")
    check(build_obs.missing(clash, fake.port, PASSWORD)["adds"] == [], "run again, there is nothing left to add")

    # ---- the scene collection is switched between the check and the adding ----
    (scenes_folder / "Untitled.json").write_text(json.dumps({"name": "Untitled", "sources": []}), encoding="utf-8")
    later = showfile.validate({"schemaVersion": 1, "profile": {"title": "Switch test", "host": "Sam"}, "scenes": [{"name": "Later", "page": "break.html"}]}, kit_remote.load_keys())
    found = build_obs.missing(later, fake.port, PASSWORD)
    kept, count, lines = backups(), len(fake.requests), []
    fake.collection = "Untitled"  # as when the person changes the scene collection while the question is open
    result = build_obs.add(found["adds"], found["collection"], fake.port, PASSWORD, config=folder / "obs-studio", say=lines.append)
    check(result.get("switched") is True and result["backup"] is None and backups() == kept and "Later" not in fake.scenes
          and not [kind for kind, _ in fake.requests[count:] if not kind.startswith("Get")],
          f"build_obs.add stops before the backup and before any create when OBS has changed to another scene collection (backups: {len(backups()) - len(kept)} new, scenes: {fake.scenes[-1]})")
    fake.collection = fake_obs.COLLECTION
    result = build_obs.add(found["adds"], found["collection"], fake.port, PASSWORD, config=folder / "obs-studio", say=lines.append)
    check(result.get("switched") is False and "Later" in fake.scenes, "with the same scene collection as was checked, it adds as before")


def build_checks(tmp):
    """tools/build_obs.py: it says what it would add, adds only that, and leaves everything OBS already has as it is."""
    folder = Path(tmp) / "build"
    scenes_folder = folder / "obs-studio/basic/scenes"
    scenes_folder.mkdir(parents=True)
    fake = fake_obs.FakeObs(PASSWORD)
    fakes_made.append(fake)
    connection = folder / "connection.js"
    connection.write_text("window.KIT_CONNECTION = " + json.dumps({"port": fake.port, "password": PASSWORD}) + ";\n", encoding="utf-8")
    collection = scenes_folder / "Streamer_Kit.json"
    collection.write_text(json.dumps({"name": fake_obs.COLLECTION, "sources": [{"name": "Host", "id": "scene"}], "kept": "as OBS wrote it"}, indent=4), encoding="utf-8")
    other = scenes_folder / "Untitled.json"
    other.write_text(json.dumps({"name": "Untitled", "sources": []}), encoding="utf-8")
    show_file = folder / "show.json"
    part = lambda item, scene, overlays: {"itemId": item, "title": item, "kind": "talk", "durationSeconds": 60, "scene": scene, "overlays": overlays}
    the_show = {
        "schemaVersion": 1, "profile": {"title": "Build test", "host": "Sam"},
        "plan": [part("welcome", "Host", ["LT: Host"]), part("prayer", "Prayer Wall", ["LT: Verse"])],
        "keys": [{"key": "8", "title": "Prayer\nwall", "does": "scene", "target": "Prayer Wall"}, {"key": "v", "title": "Verse", "does": "overlay", "target": "LT: Verse"},
                 {"key": "9", "title": "Q and A", "does": "scene", "target": "Q and A"}, {"key": "x", "title": "Mic", "does": "scene", "target": "Mic/Aux"}],
        "scenes": [{"name": "Prayer Wall", "page": "break.html", "feed": "prayer-wall"}, {"name": "LT: Verse", "page": "discussion-prompt.html", "feed": "verse"},
                   {"name": "Host", "page": "break.html"}],
    }
    show_file.write_text(json.dumps(the_show), encoding="utf-8")

    def run(*args, answer=None, config=folder / "obs-studio", show=show_file, connect=connection):
        result = subprocess.run([sys.executable, str(ROOT / "tools/build_obs.py"), "--show-file", str(show), "--connection-file", str(connect), "--obs-config", str(config), *args],
                                input=answer, capture_output=True, text=True, timeout=30)
        seen.append(result.stdout + result.stderr)
        return result

    backups = lambda: sorted(p.name for p in scenes_folder.iterdir() if ".before-kit-" in p.name)
    creates = lambda requests: [r for r in requests if not r[0].startswith("Get")]
    order = []  # (request, was the backup there when it arrived?)
    fake.on_request = lambda kind, data: order.append((kind, bool(backups())))
    had = list(fake.scenes)
    before = fake.dump()

    # ---- without --apply it says what it would add and changes nothing ----
    result = run()
    out = result.stdout
    check(result.returncode == 0 and "Traceback" not in out + result.stderr, "build_obs runs against the stand-in OBS" + ("" if result.returncode == 0 else ": " + (out + result.stderr)[-300:]))
    adds = [line.strip() for line in out.splitlines() if line.strip().startswith("+ ")]
    check(len(adds) == 3 and all(any(f'"{name}"' in line for line in adds) for name in ("Prayer Wall", "LT: Verse", "Q and A")), f"it lists the three scenes OBS lacks as what it would add (listed: {adds})")
    check(any("Prayer Wall page" in line and "break.html" in line for line in adds) and any("LT: Verse page" in line and "discussion-prompt.html" in line for line in adds),
          "and names the page source it would put in each scene the show file gives a page")
    check(any('"Q and A"' in line and "empty" in line for line in adds), "a scene named only by a key, which OBS does not have, is listed as an empty scene to add")
    check(re.search(r'"Host".*(left|never changed)', out) is not None and "break.html" in out, "it says the Host scene OBS already has is left as it is, though the show file gives it another page")
    check(re.search(r'"Mic/Aux".*not a scene', out) is not None, "it says it cannot add a scene whose name another OBS source already has")
    check("--apply" in out and "Nothing was changed" in out, "it says nothing was changed and how to apply")
    check(fake.dump() == before and not creates(fake.requests) and backups() == [], "the dry run sent OBS only requests that read, changed nothing in it, and made no backup")

    # ---- --apply asks first ----
    result = run("--apply", answer="n\n")
    check(result.returncode == 0 and fake.dump() == before and not creates(fake.requests) and backups() == [], "--apply asks first, and a no changes nothing and makes no backup")

    # ---- --apply --yes adds only what is missing ----
    was = collection.read_bytes()
    result = run("--apply", "--yes")
    out = result.stdout
    check(result.returncode == 0, "--apply --yes finishes" + ("" if result.returncode == 0 else ": " + (out + result.stderr)[-300:]))
    check(len(backups()) == 1 and (scenes_folder / backups()[0]).read_bytes() == was and backups()[0].startswith("Streamer_Kit.json.before-kit-") and collection.read_bytes() == was,
          f"it backs up the scene collection file OBS is using, beside it, byte for byte (backups: {backups()})")
    firsts = [there for kind, there in order if not kind.startswith("Get")]
    check(bool(firsts) and all(firsts), "the backup file was there before the first request that changes OBS arrived")
    check(backups()[0] in out, "and it names the backup")
    check(fake.scenes == had + ["Prayer Wall", "LT: Verse", "Q and A"], f"OBS gained exactly the three missing scenes, after the ones it had (now: {fake.scenes[len(had):]})")
    check(fake.dump(had) == before, "every scene OBS already had, the scene on air and Preview, the overlay items and the inputs are byte for byte as they were in the stand-in")
    made = fake.made
    wall, verse = made.get("Prayer Wall page", {}), made.get("LT: Verse page", {})
    check(set(made) == {"Prayer Wall page", "LT: Verse page"} and wall.get("scene") == "Prayer Wall" and verse.get("scene") == "LT: Verse" and "Host" not in {m["scene"] for m in made.values()},
          f"it made a page source in each new scene that has a page, and none in Host or the empty scene (made: {sorted(made)})")
    check(wall.get("settings", {}).get("url") == (ROOT / "obs/pages/break.html").as_uri() + "?feed=prayer-wall" and wall["settings"].get("width") == 1920 and wall["settings"].get("height") == 1080
          and verse.get("settings", {}).get("url") == (ROOT / "obs/pages/discussion-prompt.html").as_uri() + "?feed=verse",
          "each is a 1920 x 1080 browser source showing the kit's own page from this folder, with the name it takes its words under")
    check(wall.get("kind") == "browser_source" and wall.get("muted") is True and verse.get("muted") is True, "the new page sources are muted, like the kit's own")
    check(fake.items["LT: Verse"]["enabled"] is False and fake.items["Prayer Wall"]["enabled"] is True, "an overlay's page starts hidden, and a scene's page starts shown")
    types = {kind for kind, _ in fake.requests}
    check(types <= build_obs.REQUESTS and not any(re.search(r"Stream|Record|Virtual|Replay|Output|Remove|Set(?!InputMute)|Trigger|Press", kind) for kind in types),
          f"OBS was sent only build_obs's own requests: none that streams, records, removes, renames, reorders or edits ({sorted(types)})")
    sets = fake.sent("SetInputMute")
    check({d["inputName"] for d in sets} == {"Prayer Wall page", "LT: Verse page"}, "the only inputs it muted are the two it had just made")
    check(PASSWORD not in out + result.stderr, "what it prints does not contain the OBS password")

    # ---- the keys now work through the remote ----
    remote = Remote(folder, "built", fake.port, PASSWORD, "--show-file", str(show_file))
    remotes_made.append(remote)
    status, body, sent = pressed(fake, remote, "8", {"does": "scene", "target": "Prayer Wall"})
    check(status == 200 and body["state"]["live"] == "Prayer Wall", "after the build, the show's Prayer Wall key puts that scene on air")
    status, body, sent = pressed(fake, remote, "v", {"does": "overlay", "target": "LT: Verse"})
    check(status == 200 and body["state"]["overlays"]["LT: Verse"] is True, "and its Verse key shows the new overlay's page")
    remote.stop()

    # ---- a second run finds nothing to add ----
    count, after = len(fake.requests), fake.dump()
    result = run("--apply", "--yes")
    check(result.returncode == 0 and "nothing to add" in result.stdout.lower() and not creates(fake.requests[count:]) and fake.dump() == after and len(backups()) == 1,
          "run again, it finds nothing to add, sends nothing that changes OBS and makes no second backup")

    # ---- it stops, having changed nothing, when it cannot back up or cannot read the show ----
    more = dict(the_show, keys=the_show["keys"] + [{"key": "n", "title": "New", "does": "scene", "target": "One More"}])
    show_file.write_text(json.dumps(more), encoding="utf-8")
    empty = folder / "no-collection/basic/scenes"
    empty.mkdir(parents=True)
    count = len(fake.requests)
    result = run("--apply", "--yes", config=folder / "no-collection")
    check(result.returncode == 1 and "back" in result.stdout and not creates(fake.requests[count:]) and "One More" not in fake.scenes and not list(empty.iterdir()),
          "when the scene collection file cannot be found to back up, it stops and adds nothing")
    logins = fake.logins
    bad = folder / "bad-show.json"
    bad.write_text(json.dumps(dict(the_show, keys=[the_show["keys"][0], the_show["keys"][0]])), encoding="utf-8")
    result = run("--apply", "--yes", show=bad)
    check(result.returncode == 1 and "keys[1].key" in result.stdout and fake.logins == logins and "Traceback" not in result.stderr, "with a show file that is not valid it names the field, stops, and never connects to OBS")
    bad.write_text(DEEP, encoding="utf-8")
    result = run("--apply", "--yes", show=bad)
    check(result.returncode == 1 and "nested" in result.stdout and fake.logins == logins and "Traceback" not in result.stderr, "with a show file nested too deeply to parse it says so, stops, and never connects to OBS")
    result = run("--apply", "--yes", show=folder / "nothing.json")
    check(result.returncode == 1 and "no show file" in result.stdout.lower() and fake.logins == logins, "with no show file it says so and stops")
    wrong = folder / "wrong.js"
    wrong.write_text("window.KIT_CONNECTION = " + json.dumps({"port": fake.port, "password": WRONG_PASSWORD}) + ";\n", encoding="utf-8")
    result = run("--apply", "--yes", connect=wrong)
    check(result.returncode == 1 and "password" in result.stdout and WRONG_PASSWORD not in result.stdout and "One More" not in fake.scenes, "when OBS refuses the password it says so, without printing it, and stops")
    fake.on_request = None
    fake.stop()
    result = run("--apply", "--yes")
    check(result.returncode == 1 and "not answering" in result.stdout and "Traceback" not in result.stderr and len(backups()) == 1, "with OBS closed it says OBS is not answering and stops")


def stage_checks(tmp):
    """The Stage app's calls: the plan from a template, the rundown commands, the run's clock and Safe scene."""
    folder = Path(tmp) / "stage"
    folder.mkdir()
    fake = fake_obs.FakeObs(PASSWORD)
    fakes_made.append(fake)
    clock_file = folder / "clock"
    starts, ends = "2026-12-06T19:00:00-06:00", "2026-12-06T20:00:00-06:00"
    t0 = showfile.moment(starts, "startsAt").timestamp()

    def at(seconds):
        clock_file.write_text(str(t0 + seconds), encoding="utf-8")

    at(-600)
    remote = Remote(folder, "main", fake.port, PASSWORD, "--clock-file", str(clock_file))
    remotes_made.append(remote)
    get = lambda path: remote.ask("GET", path, remote.token)
    post = lambda path, body: remote.ask("POST", path, remote.token, body)
    rundown_now = lambda: get("/api/rundown")[1]

    def command(name, believed, to=None):
        """Send one rundown command. Returns (status, body, the requests OBS received because of it)."""
        before = len(fake.requests)
        body = {"command": name, "itemId": believed}
        if to is not None:
            body["to"] = to
        status, answer, _ = post("/api/rundown", body)
        return status, answer, fake.requests[before:]

    changes = lambda sent: [(kind, data) for kind, data in sent if kind in CHANGES]
    overlays_set = lambda sent: {data["sceneName"]: data["sceneItemEnabled"] for kind, data in sent if kind == "SetSceneItemEnabled"}

    # ---- the page, and who may call ----
    status, _, page = remote.ask("GET", "/obs/pages/stage.html")
    check(status == 200 and "<title>Stage</title>" in page, "the Stage app's page is served at /obs/pages/stage.html")
    check(f"/obs/pages/stage.html#{remote.token}" in remote.output, "and the terminal prints its address with the pairing token")
    asks = [("GET", "/api/rundown", None), ("GET", "/api/plan", None), ("POST", "/api/rundown", {"command": "rundown.next", "itemId": None}),
            ("POST", "/api/plan", {"show": EXAMPLE}), ("POST", "/api/safe", {})]
    before = len(fake.requests)
    codes = [remote.ask(m, p, None, b)[0] for m, p, b in asks] + [remote.ask(m, p, "wrong" + remote.token, b)[0] for m, p, b in asks] \
        + [remote.ask(m, p + "?token=" + remote.token, None, b)[0] for m, p, b in asks]
    check(all(code == 401 for code in codes) and len(fake.requests) == before and fake.program == "Starting Soon",
          f"every Stage call without the pairing token in the header gets 401 and sends OBS nothing ({codes})")
    check(not (folder / "run.json").exists() and not (folder / "show.json").exists(), "and writes no file")

    # ---- with no show ----
    status, body, _ = get("/api/rundown")
    check(status == 200 and body["show"] is None and body["parts"] == [] and body["run"]["started"] is False and body["obs"]["connected"] is True and body["obs"]["live"] == "Starting Soon",
          "with no show, GET /api/rundown says so and still shows what OBS is doing")
    status, body, sent = command("rundown.next", None)
    check(status == 409 and "Plan" in body["error"] and not changes(sent), "and Next item is refused with a line that says to plan a show first")

    # ---- the plan, from the four answers ----
    status, body, _ = get("/api/plan")
    check(status == 200 and [t["title"] for t in body["templates"]] == ["Ministry stream"] and body["boardMost"] == 16 and {"kind": "talk", "label": "Talk to the camera", "seconds": 300} in body["kinds"],
          "GET /api/plan lists the template and the kinds of part by their plain names")
    answers = {"schemaVersion": 1, "profile": {"title": "chat with sparklehat", "host": "Charlie", "handle": "@sparklehat"}, "timing": {"startsAt": starts, "endsAt": ends}}
    status, body, _ = post("/api/plan", {"show": answers, "template": "ministry-stream"})
    planned = (body or {}).get("show") or {}
    check(status == 200 and len(planned.get("plan", [])) == 7 and body["check"]["overSeconds"] == 120 and body["check"]["offer"]["itemId"] == "play" and body["check"]["offer"]["toSeconds"] == 1080,
          "POST /api/plan fills the template from the answers, sums the parts against the end time and offers to shorten the longest")
    check(not (folder / "show.json").exists(), "and saves nothing: only PUT /api/show writes the show")
    status, body, _ = post("/api/plan", {"show": planned, "add": "break"})
    check(status == 200 and len(body["show"]["plan"]) == 8 and body["show"]["plan"][-1]["scene"] == "Break" and body["check"]["overSeconds"] == 420, "POST /api/plan with a kind adds a part of that kind")
    renamed = json.loads(json.dumps(planned))
    renamed["profile"]["host"] = "Tomi"
    status, body, _ = post("/api/plan", {"show": renamed, "was": planned["profile"]})
    check(status == 200 and body["show"]["plan"][1]["words"]["lower-third"]["name"] == "Tomi" and body["show"]["plan"][0]["words"]["starting-soon"]["note"].startswith("Tomi "),
          "POST /api/plan with the answers as they were fills the parts' words again from the new ones")
    codes = [post("/api/plan", bad)[0] for bad in ({"show": {"schemaVersion": 1}}, {"show": planned, "was": "x"}, {"show": planned, "was": {"host": 5}}, {"show": planned, "template": "no-such"}, {"show": planned, "add": "no-such"}, {"show": planned, "other": 1}, [], {})]
    codes.append(remote.ask("POST", "/api/plan", remote.token, b"not json")[0])
    check(all(code == 400 for code in codes), f"a draft that is not a show, or a template or kind that does not exist, is refused with 400 ({codes})")
    status, body, _ = post("/api/plan", {"show": {"schemaVersion": 1, "profile": {"title": "", "host": "Charlie"}}})
    check(status == 400 and body["error"].startswith("profile.title"), "and the refusal names the field that is wrong")
    next(p for p in planned["plan"] if p["itemId"] == "play")["durationSeconds"] = 1080
    status, body, _ = remote.ask("PUT", "/api/show", remote.token, planned)
    check(status == 200 and showfile.load(folder / "show.json") == planned, "the plan is saved through PUT /api/show")
    order = [p["itemId"] for p in planned["plan"]]

    # ---- before the run ----
    feed = Feed(remote.port, headers={"Origin": "null"}, path="/api/events?pass=" + page_pass(folder))
    check(feed.got(rundown.words(planned)), "before the run starts, the feed sends the words as before: the earlier part's win")
    view = rundown_now()
    check(view["show"] == {"title": "chat with sparklehat", "host": "Charlie"} and view["run"] == {"started": False, "over": False, "position": None, "index": None, "count": 7, "old": None}
          and view["next"]["itemId"] == "starting-soon" and view["time"]["behindSeconds"] == 0 and view["time"]["plannedEnd"] == t0 + 3600,
          "GET /api/rundown shows the run not started, the first part next, and the plan ending exactly on time")
    check([k["label"] for k in view["keys"] if k["does"] != "take"] == ["Your name", "Question", "Run sheet", "Guest name", "Alert", "Mic"] and [k["does"] for k in view["keys"]].count("take") == 0,
          "it lists the six show and hide keys by their plain names, and no Take: the Stage app puts a part on air itself")
    guest_key = next(k for k in view["keys"] if k["label"] == "Guest name")
    check(guest_key.get("off") == "Not planned" and [k["label"] for k in view["keys"] if "off" in k] == ["Guest name"],
          "with no guest in the plan, the Guest name key is marked off and says why, so the guest graphic cannot go on air without a guest's name")
    sent_now = feed.messages()[-1]["words"]
    check(sent_now["run-sheet"] == {"items": "Starting soon|Welcome|Scripture & clip|Discuss|Play|Prayer|Closing", "current": "0"} and "guest" not in sent_now
          and sent_now["lower-third"] == {"name": "Charlie", "title": "@sparklehat"},
          "the feed sends the run sheet the plan's parts by their board names, with no part current yet, and sends the guest's graphic nothing: the host's name goes to the host's graphic only")
    by_key = {k["key"]: k for k in kit_remote.load_keys()}
    check(all({name: k[name] for name in ("key", "does", "target") if name in k} == {name: by_key[k["key"]][name] for name in ("key", "does", "target") if name in by_key[k["key"]]} for k in view["keys"]),
          "each of them is one of the kit's own keys, so the page presses it through /api/press as the phone remote does")

    # ---- Next item ----
    fake.items["LT: Guest"]["enabled"] = True
    at(0)
    status, body, sent = command("rundown.next", None)
    check(status == 200 and body["rundown"]["current"]["itemId"] == "starting-soon" and changes(sent)[0] == ("SetCurrentProgramScene", {"sceneName": "Starting Soon"}),
          "the first Next item puts the first part's scene on air")
    check(overlays_set(sent) == {name: False for name in fake_obs.OVERLAYS} and fake.items["LT: Guest"]["enabled"] is False, "and switches every show overlay off, since that part uses none")
    check(json.loads((folder / "run.json").read_text(encoding="utf-8"))["position"] == {"itemId": "starting-soon"}, "the run is saved beside the token file")
    at(302)
    status, body, sent = command("rundown.next", "starting-soon")
    check(status == 200 and fake.program == "Host" and overlays_set(sent) == dict({name: False for name in fake_obs.OVERLAYS}, **{"LT: Host": True}) and fake.items["LT: Host"]["enabled"] is True,
          "Next item puts the next part's scene on air, switches that part's overlay on and leaves the others off")
    check(body["rundown"]["parts"][0]["tookSeconds"] == 302 and body["rundown"]["current"]["itemId"] == "welcome" and body["rundown"]["current"]["onScreen"] is True,
          "and the answer carries the run: the first part took 5:02, and Welcome is current and on screen")
    check(feed.got(rundown.words(planned, "welcome"), wait=3) and feed.messages()[-1]["words"]["run-sheet"]["current"] == "2",
          "the feed sends the words with the current part's first, and tells the run sheet the show is on part 2")
    # A guest planned on the Welcome part, as the Plan tab's field writes it.
    with_guest = json.loads(json.dumps(planned))
    with_guest["plan"][1]["words"]["guest"] = {"name": "Jo Rivera"}
    status, _, _ = remote.ask("PUT", "/api/show", remote.token, with_guest)
    guest_key = next(k for k in rundown_now()["keys"] if k["label"] == "Guest name")
    check(status == 200 and "off" not in guest_key and feed.got(rundown.words(with_guest, "welcome"), wait=3) and feed.messages()[-1]["words"]["guest"] == {"name": "Jo Rivera"}
          and feed.messages()[-1]["words"]["lower-third"]["name"] == "Charlie",
          "with a guest's name in the plan, the Guest name key is on and the feed sends that name to the guest's graphic, beside the host's for the host's")
    status, _, _ = remote.ask("PUT", "/api/show", remote.token, planned)
    check(status == 200 and next(k for k in rundown_now()["keys"] if k["label"] == "Guest name").get("off") == "Not planned" and feed.got(rundown.words(planned, "welcome"), wait=3),
          "and with the guest taken out again the key is off again")

    # ---- a stale belief: a double tap, or a second phone ----
    status, body, sent = command("rundown.next", "starting-soon")
    check(status == 409 and body.get("changed") is True and not sent and fake.program == "Host" and rundown_now()["current"]["itemId"] == "welcome",
          "a Next item that still believes the first part is current is refused with 409 and sends OBS nothing at all")
    for name, to in (("rundown.back", None), ("rundown.jump", "play"), ("rundown.reset", None)):
        status, body, sent = command(name, "starting-soon", to)
        check(status == 409 and body.get("changed") is True and not sent, f"so is a stale {name}")
    at(402)
    results = []
    both = [threading.Thread(target=lambda: results.append(command("rundown.next", "welcome")[0])) for _ in range(2)]
    for thread in both:
        thread.start()
    for thread in both:
        thread.join(15)
    check(sorted(results) == [200, 409] and rundown_now()["current"]["itemId"] == "scripture-clip" and fake.program == "Watch / Discuss",
          f"two Next items sent together with the same belief move the show one part, not two ({sorted(results)})")
    bad = [{"command": "rundown.next"}, {"command": "rundown.skip", "itemId": None}, {"command": "rundown.next", "itemId": 5}, {"command": "rundown.jump", "itemId": "scripture-clip"},
           {"command": "rundown.next", "itemId": "scripture-clip", "extra": 1}, {"command": "StartStream", "itemId": None}, [], {}]
    before = len(fake.requests)
    codes = [post("/api/rundown", body)[0] for body in bad] + [remote.ask("POST", "/api/rundown", remote.token, b"not json")[0]]
    check(all(code == 400 for code in codes) and len(fake.requests) == before, f"a body that is not a rundown command with a belief is refused with 400 and sends OBS nothing ({codes})")

    # ---- the clock: one definition of time ----
    at(302 + 100 + 500)
    view = rundown_now()
    check((view["current"]["usedSeconds"], view["current"]["leftSeconds"], view["current"]["plannedSeconds"]) == (500, 100, 600), "the current part's time used and left come from the server's clock")
    remaining = 100 + 900 + 1080 + 300 + 120
    check(view["time"]["projectedFinish"] == t0 + 902 + remaining and view["time"]["behindSeconds"] == 902 + remaining - 3600 and view["time"]["plannedEnd"] == t0 + 3600,
          "the projected finish is now plus what is left of this part plus the parts to come, and behind is that minus the show's end time")
    at(402 + 700)
    view = rundown_now()
    check(view["current"]["leftSeconds"] == -100 and view["time"]["behindSeconds"] == 1102 + 900 + 1080 + 300 + 120 - 3600, "a part past its length counts as zero remaining, so every second over is a second behind")

    # ---- a restarted remote resumes the same part ----
    feed.close()
    remote.stop()
    remote.start("--clock-file", str(clock_file))
    resumed = rundown_now()
    check(resumed["current"] == view["current"] and resumed["parts"] == view["parts"] and resumed["time"] == view["time"], "after the remote restarts, the run is on the same part with the same times")
    feed = Feed(remote.port, headers={"Origin": "null"}, path="/api/events?pass=" + page_pass(folder))
    check(feed.got(rundown.words(planned, "scripture-clip")), "and the feed sends that part's words")

    # ---- Back and jump ----
    status, body, sent = command("rundown.back", "scripture-clip")
    check(status == 200 and fake.program == "Host" and fake.items["LT: Host"]["enabled"] is True and body["rundown"]["current"]["itemId"] == "welcome", "Back puts the part before on air again, with its overlay")
    status, body, sent = command("rundown.jump", "welcome", "play")
    check(status == 200 and fake.program == "Gameplay" and fake.items["LT: Host"]["enabled"] is False and [p["state"] for p in body["rundown"]["parts"]][:5] == ["done", "done", "skipped", "skipped", "current"],
          "a jump puts the named part on air and marks the parts passed over as skipped")
    status, body, sent = command("rundown.jump", "play", "no-such-part")
    check(status == 409 and not changes(sent) and "changed" not in body, "a jump to a part that is not in the plan is refused")

    # ---- Safe scene ----
    before = len(fake.requests)
    status, body, _ = post("/api/safe", {})
    sent = fake.requests[before:]
    check(status == 200 and fake.program == "Safe Scene" and changes(sent) == [("SetCurrentProgramScene", {"sceneName": "Safe Scene"})], "Safe scene puts the Safe Scene on air, and changes nothing else in OBS")
    check(body["rundown"]["screen"] == {"safe": True} and body["rundown"]["current"]["itemId"] == "play" and body["rundown"]["current"]["onScreen"] is False,
          "the run stays on its part, and the answer says the holding card is on screen and the part is not")
    status, body, sent = command("rundown.jump", "play", "play")
    check(status == 200 and fake.program == "Gameplay" and body["rundown"]["screen"]["safe"] is False and body["rundown"]["current"]["onScreen"] is True, "a jump to the current part puts it back on screen")

    # ---- Studio Mode: Next item still puts the part on air at once, with its overlays and words ----
    fake.studio = True
    fake.preview = "Break"
    fake.items["LT: Host"]["enabled"] = True   # the host's name is showing on the live scene
    status, body, sent = command("rundown.next", "play")
    kinds = [kind for kind, _ in changes(sent)]
    check(status == 200 and changes(sent)[0] == ("SetCurrentProgramScene", {"sceneName": "Host"}) and fake.program == "Host" and fake.preview == "Break"
          and "SetCurrentPreviewScene" not in kinds and "TriggerStudioModeTransition" not in kinds,
          f"with Studio Mode on, Next item puts the part's scene on air at once and leaves Preview alone ({kinds[:2]}, on air {fake.program}, Preview {fake.preview})")
    check(kinds.count("SetCurrentProgramScene") == 1 and set(kinds[1:]) == {"SetSceneItemEnabled"} and overlays_set(sent) == dict({name: False for name in fake_obs.OVERLAYS}, **{"LT: Prompt": True})
          and fake.items["LT: Host"]["enabled"] is False,
          "the overlays change in the same press, after the scene: no overlay is switched while the scene before is still on air")
    prayer_words = rundown.words(planned, "prayer")
    check(prayer_words["discussion-prompt"]["question"] == "How can we pray for you? Type it in chat." != rundown.words(planned)["discussion-prompt"]["question"] and feed.got(prayer_words, wait=3),
          "the current part's words win: on Prayer the question graphic is sent the prayer line, which an earlier part also sets")
    check(body["rundown"]["current"]["itemId"] == "prayer" and body["rundown"]["current"]["onScreen"] is True and "inPreview" not in body["rundown"]["current"] and body["rundown"]["screen"] == {"safe": False},
          "the answer says the part is on screen, and has nothing about Preview")
    status, body, sent = command("rundown.back", "prayer")
    check(status == 200 and fake.program == "Gameplay" and fake.preview == "Break" and changes(sent)[0] == ("SetCurrentProgramScene", {"sceneName": "Gameplay"}), "Back goes on air at once too")
    status, body, sent = command("rundown.jump", "play", "prayer")
    check(status == 200 and fake.program == "Host" and fake.preview == "Break" and changes(sent)[0] == ("SetCurrentProgramScene", {"sceneName": "Host"}), "and so does a jump")
    post("/api/safe", {})
    check(fake.program == "Safe Scene", "Safe scene goes on air at once even with Studio Mode on")
    status, body, sent = command("rundown.jump", "prayer", "prayer")
    check(status == 200 and fake.program == "Host" and body["rundown"]["screen"]["safe"] is False and body["rundown"]["current"]["onScreen"] is True,
          "with Studio Mode on, a jump to the current part puts it back on air")
    post("/api/safe", {})
    fake.studio = False

    # ---- a scene or overlay this OBS does not have ----
    fake.scenes.remove("Closing")
    status, body, sent = command("rundown.next", "prayer")
    check(status == 200 and body["rundown"]["current"]["itemId"] == "closing" and fake.program == "Safe Scene" and any("Closing" in note for note in body["notes"]),
          "when OBS has no scene for a part, the run still moves to it and the answer says the screen did not change")
    fake.scenes.append("Closing")

    # ---- OBS has an overlay and will not switch it ----
    alert = fake.items.pop("LT: Alert")          # this OBS has no Alert overlay at all
    fake.failing.add("SetSceneItemEnabled")      # and it refuses to switch the ones it has
    fake.items["LT: Host"]["enabled"] = True     # the host's name is showing
    status, body, sent = command("rundown.back", "closing")   # Prayer: it wants the question and nothing else
    fake.failing.clear()
    fake.items["LT: Alert"] = alert
    notes = body.get("notes", [])
    check(status == 200 and body["rundown"]["current"]["itemId"] == "prayer" and fake.program == "Host" and fake.items["LT: Host"]["enabled"] is True
          and "OBS did not switch the Your name graphic off, so it may still be showing." in notes,
          f"when OBS refuses to switch an overlay off, the run moves, since the scene has changed, and the answer names the graphic that may still be showing ({notes[:1]})")
    check("OBS did not switch the Question graphic on, so it may not be showing." in notes and not any("Alert" in note for note in notes) and len(notes) == 4,
          f"it says so for the graphic the part wanted too, and stays silent about one this OBS does not have and the part does not want ({len(notes)} notes)")
    status, body, sent = command("rundown.next", "prayer")
    check(status == 200 and body["notes"] == [] and fake.items["LT: Host"]["enabled"] is False, "(with OBS switching overlays again there is no note)")

    # ---- the end ----
    # The last part is given a word an earlier part also sets, so its words can be told from the words with no run.
    farewell = json.loads(json.dumps(planned))
    farewell["plan"][-1].setdefault("words", {})["host"] = {"title": "Goodbye for now"}
    remote.ask("PUT", "/api/show", remote.token, farewell)
    status, body, sent = command("rundown.next", "closing")
    check(status == 200 and body["rundown"]["run"]["over"] is True and body["rundown"]["current"] is None and not changes(sent), "Next item on the last part ends the run and leaves the screen as it is")
    closing_words = rundown.words(farewell, "closing", marked=None)
    check(closing_words != rundown.words(farewell) and closing_words["host"]["title"] == "Goodbye for now" and feed.got(closing_words, wait=3) and not feed.got(rundown.words(farewell), wait=1.5),
          "after the end the feed keeps sending the last part's words, since its scene is still on screen, and does not go back to an earlier part's")
    check(feed.messages()[-1]["words"]["run-sheet"]["current"] == "0" and feed.messages()[-1]["words"]["host"]["title"] == "Goodbye for now",
          "and the run sheet marks no part Now once the run is over")
    remote.ask("PUT", "/api/show", remote.token, planned)
    status, body, sent = command("rundown.next", "closing")
    check(status == 409 and body.get("changed") is True and not sent, "a second tap on that Next item is refused")
    status, body, sent = command("rundown.next", None)
    check(status == 409 and "over" in body["error"] and not changes(sent), "and Next item after the end says the show is over")

    # ---- the next show: the same plan saved for another day starts with no run ----
    week = 7 * 86400
    later = json.loads(json.dumps(planned))
    later["timing"] = {"startsAt": "2026-12-13T19:00:00-06:00", "endsAt": "2026-12-13T20:00:00-06:00"}
    at(week - 1800)
    status, _, _ = remote.ask("PUT", "/api/show", remote.token, later)
    view = rundown_now()
    check(status == 200 and view["run"]["started"] is False and view["run"]["over"] is False and view["current"] is None and view["next"]["itemId"] == "starting-soon"
          and all(part["state"] == "waiting" and part["tookSeconds"] is None for part in view["parts"]),
          "after a show has been run to its end, the same plan saved for next week opens with nothing started and the first part next")
    check(view["time"]["plannedEnd"] == t0 + week + 3600 and view["time"]["projectedFinish"] == t0 + week + 3600 and view["time"]["behindSeconds"] == 0,
          "and its projected finish is measured against the new end time")
    at(week)
    status, body, sent = command("rundown.next", None)
    check(status == 200 and body["rundown"]["current"]["itemId"] == "starting-soon" and fake.program == "Starting Soon" and body["rundown"]["current"]["usedSeconds"] == 0,
          "Next item then starts the new show at its first part")
    status, _, _ = remote.ask("PUT", "/api/show", remote.token, planned)
    command("rundown.reset", None)
    command("rundown.next", None)
    command("rundown.jump", "starting-soon", "closing")
    status, body, sent = command("rundown.next", "closing")
    check(status == 200 and body["rundown"]["run"]["over"] is True, "(the first show is saved again and run to its end, for the checks that follow)")
    status, body, sent = command("rundown.reset", None)
    check(status == 200 and body["rundown"]["run"]["started"] is False and not changes(sent), "starting again clears the run and changes nothing in OBS")
    check(feed.got(rundown.words(planned), wait=3), "and the feed goes back to the words as they are before a run")

    # ---- Safe scene is the panic key: with the pairing token it acts, whatever it is sent and whatever the page believes ----
    at(0)
    command("rundown.next", None)
    at(300)
    command("rundown.next", "starting-soon")
    safe_only = [("SetCurrentProgramScene", {"sceneName": "Safe Scene"})]

    def safe(body=None):
        """Put a part's scene on air, then press Safe scene with this body. Returns (status, answer, the requests OBS received)."""
        fake.program = "Host"
        before = len(fake.requests)
        status, answer, _ = remote.ask("POST", "/api/safe", remote.token, body)
        return status, answer, fake.requests[before:]

    sent_with = [("a part that is not in the plan", {"itemId": "no-such-part"}), ("an earlier part, a command, a copy of the token and a time", {"itemId": "starting-soon", "command": "rundown.next", "token": remote.token, "at": 1796605200}),
                 ("no itemId", {}), ("no body at all", None), ("text that is not JSON", b"not json"), ("a JSON array", []), ("a number", 5), ("a JSON string", "safe")]
    for name, body in sent_with:
        status, answer, sent = safe(body)
        check(status == 200 and fake.program == "Safe Scene" and changes(sent) == safe_only and (answer or {}).get("rundown", {}).get("current", {}).get("itemId") == "welcome",
              f"Safe scene sent with {name} answers 200, puts the Safe Scene on air and leaves the run where it is ({status})")
    before = len(fake.requests)
    first, second = post("/api/safe", {"itemId": "welcome"}), post("/api/safe", {"itemId": "welcome"})
    check(first[0] == second[0] == 200 and fake.program == "Safe Scene" and second[1]["rundown"]["screen"]["safe"] is True and changes(fake.requests[before:]) == safe_only * 2,
          "Safe scene pressed twice answers 200 both times and the Safe Scene stays on air")
    command("rundown.next", "welcome")   # another device moves the show on, so a page still showing Welcome is behind
    status, answer, sent = safe({"itemId": "welcome", "command": "rundown.next"})
    check(status == 200 and fake.program == "Safe Scene" and changes(sent) == safe_only and answer["rundown"]["current"]["itemId"] == "scripture-clip",
          "Safe scene from a page that has fallen behind another device still works, and does not move the show")
    status, _, sent = safe(b"x" * (kit_remote.MAX_BODY + 1))
    check(status == 400 and not sent and fake.program == "Host", "a body over the size limit is refused without being read, and OBS is sent nothing")
    before = len(fake.requests)
    codes = [remote.ask("POST", "/api/safe", None, {"itemId": "welcome"})[0], remote.ask("POST", "/api/safe?token=" + remote.token, None, b"not json")[0], remote.ask("POST", "/api/safe", "wrong" + remote.token, [])[0]]
    check(codes == [401, 401, 401] and len(fake.requests) == before and fake.program == "Host", f"Safe scene without the pairing token in the header is still refused, whatever it is sent ({codes})")

    # ---- a run that is hours old does not go on by itself ----
    began = t0 + 300   # Scripture and clip, 10 minutes planned, started when the clock read 300
    at(300 + 600 + rundown.OLD_AFTER + 1)
    status, body, sent = command("rundown.jump", "scripture-clip", "scripture-clip")
    check(rundown_now()["run"]["old"] is None and status == 200, "a part past its planned length plus two hours is not old while the show's end time is less than two hours ago, and the run still moves")
    at(3600 + rundown.OLD_AFTER)
    check(rundown_now()["run"]["old"] is None, "at two hours past the show's end time it is not old yet")
    at(3600 + rundown.OLD_AFTER + 1)
    view = rundown_now()
    check(view["run"]["old"] == {"startedAt": began} and view["current"]["itemId"] == "scripture-clip", "one second later GET /api/rundown says the run is old, with when the current part started")
    fake.program = "Watch / Discuss"
    for name, to in (("rundown.next", None), ("rundown.back", None), ("rundown.jump", "play"), ("rundown.jump", "scripture-clip")):
        status, body, sent = command(name, "scripture-clip", to)
        check(status == 409 and "changed" not in body and "Scripture and clip" in body["error"] and "Carry on" in body["error"] and not sent and fake.program == "Watch / Discuss",
              f"while the run is old, {name}{' to ' + to if to else ''} is refused with 409 and a plain sentence, and OBS is sent nothing at all")
    check(rundown_now()["current"]["itemId"] == "scripture-clip" and rundown_now()["current"]["usedSeconds"] == 3600 + rundown.OLD_AFTER + 1 - 300, "and the run has not moved")
    for key in [k for k in view["keys"] if k["does"] in ("overlay", "mic") and "off" not in k]:
        status, _, _ = remote.press(key["key"], {name: key[name] for name in ("does", "target") if name in key})
        check(status == 200, f'while the run is old, the {key["label"]} key still works')
        remote.press(key["key"], {name: key[name] for name in ("does", "target") if name in key})
    check(len([k for k in view["keys"] if k["does"] in ("overlay", "mic")]) == 6, "(those are the six show and hide keys, less the guest's, which has no name planned)")
    status, answer, sent = safe({"itemId": "welcome"})
    check(status == 200 and fake.program == "Safe Scene" and changes(sent) == safe_only and answer["rundown"]["run"]["old"] == {"startedAt": began},
          "while the run is old, Safe scene still puts the Safe Scene on air, and the run is still old")
    # The remote is stopped and started the next day.
    feed.close()
    remote.stop()
    at(300 + 86400)
    remote.start("--clock-file", str(clock_file))
    view = rundown_now()
    check(view["run"]["old"] == {"startedAt": began} and view["current"]["itemId"] == "scripture-clip", "a remote started the next day says the run is old, and is still on that part")
    status, body, sent = command("rundown.next", "scripture-clip")
    check(status == 409 and not sent, "and it refuses Next item too")
    status, body, sent = command("rundown.resume", "welcome")
    check(status == 409 and body.get("changed") is True and not sent and rundown_now()["run"]["old"] is not None, "rundown.resume with a stale belief is refused like the other commands")
    codes = [post("/api/rundown", bad)[0] for bad in ({"command": "rundown.resume"}, {"command": "rundown.resume", "itemId": "scripture-clip", "to": "play"})]
    check(codes == [400, 400], f"rundown.resume needs the belief and takes no part to go to ({codes})")
    status, body, sent = command("rundown.resume", "scripture-clip")
    check(status == 200 and not changes(sent) and fake.program == "Safe Scene" and body["rundown"]["run"]["old"] is None and body["rundown"]["current"]["itemId"] == "scripture-clip"
          and body["rundown"]["current"]["usedSeconds"] == 86400 and body["rundown"]["parts"][0]["tookSeconds"] == 300,
          "rundown.resume carries the run on from the part it is on, with the same times, and changes nothing in OBS")
    check(json.loads((folder / "run.json").read_text(encoding="utf-8")).get("carriedOn") == "scripture-clip", "the saved run names the part that was carried on from")
    at(300 + 3 * 86400)
    remote.stop()
    remote.start("--clock-file", str(clock_file))
    check(rundown_now()["run"]["old"] is None, "so it is not asked about again for that part, even by a remote restarted days later")
    status, body, sent = command("rundown.next", "scripture-clip")
    check(status == 200 and fake.program == "Host" and body["rundown"]["current"]["itemId"] == "discuss", "and Next item moves the show again")
    at(300 + 4 * 86400)
    check(rundown_now()["run"]["old"] == {"startedAt": t0 + 300 + 3 * 86400}, "the next part, left for a day, is old in its own right")
    status, body, sent = command("rundown.reset", "discuss")
    check(status == 200 and not changes(sent) and body["rundown"]["run"]["old"] is None and body["rundown"]["run"]["started"] is False and body["rundown"]["next"]["itemId"] == "starting-soon",
          "rundown.reset starts an old run over from before the first part, and changes nothing in OBS")
    status, body, sent = command("rundown.resume", None)
    check(status == 200 and not changes(sent) and body["rundown"]["run"]["started"] is False, "rundown.resume on a run that is not old changes nothing")

    # ---- Safe scene when OBS has gone away and come back ----
    fake.hang_up()   # OBS drops the connection and is there again at once; the remote has not noticed yet
    status, answer, sent = safe({"itemId": "welcome"})
    check(status == 200 and fake.program == "Safe Scene" and changes(sent) == safe_only, f"Safe scene as the first call after OBS dropped the connection connects again and puts the Safe Scene on air ({status})")
    fake.stop()
    time.sleep(0.2)
    first, second = post("/api/safe", {})[:2], post("/api/safe", {"itemId": "welcome"})[:2]
    check(first == (503, {"error": "Not connected to OBS.", "reason": "down"}) and second == first, f"while OBS is closed, Safe scene answers 503 and says it is not connected ({first[0]}, {second[0]})")
    gone_port = fake.port
    fake = fake_obs.FakeObs(PASSWORD, port=gone_port)   # OBS is opened again
    fakes_made.append(fake)
    fake.program = "Host"
    status, answer, _ = post("/api/safe", {"itemId": "welcome"})
    check(status == 200 and fake.program == "Safe Scene" and changes(fake.requests)[:1] == safe_only and fake.requests[0] == safe_only[0] and fake.logins == 1 and answer["rundown"]["screen"]["safe"] is True,
          f"Safe scene as the very first call after OBS comes back connects and puts the Safe Scene on air in that one call ({status})")
    feed = Feed(remote.port, headers={"Origin": "null"}, path="/api/events?pass=" + page_pass(folder))

    # ---- a show key for one of the kit's overlays does not put a second key on the Service tab ----
    doubled = json.loads(json.dumps(planned))
    doubled["keys"] = [{"key": "n2", "title": "Name again", "does": "overlay", "target": "LT: Host"}, {"key": "q2", "title": "Ask", "does": "overlay", "target": "LT: Prompt"}]
    status, _, _ = remote.ask("PUT", "/api/show", remote.token, doubled)
    listed = rundown_now()["keys"]
    check(status == 200 and [k["label"] for k in listed if k["does"] != "take"] == ["Your name", "Question", "Run sheet", "Guest name", "Alert", "Mic"] and next(k for k in listed if k["label"] == "Your name")["key"] == by_key["h"]["key"],
          f'a show key that targets one of the kit\'s overlays is not listed as well: each graphic has one key, the kit\'s own ({[k["label"] for k in listed]})')
    remote.ask("PUT", "/api/show", remote.token, planned)

    # ---- the show is saved again while it runs ----
    at(0)
    command("rundown.next", None)
    at(300)
    command("rundown.next", "starting-soon")
    at(400)
    five_later = json.loads(json.dumps(planned))
    five_later["timing"]["startsAt"] = "2026-12-06T19:05:00-06:00"
    status, body, _ = remote.ask("PUT", "/api/show", remote.token, five_later)
    view = rundown_now()
    check(status == 200 and "runDropped" not in body and view["current"] and view["current"]["itemId"] == "welcome" and view["current"]["usedSeconds"] == 100 and view["parts"][0]["tookSeconds"] == 300,
          "a show saved in the middle of its run with the start five minutes later keeps the run: the same part and the same times")
    status, body, sent = command("rundown.next", "welcome")
    check(status == 200 and fake.program == "Watch / Discuss" and body["rundown"]["current"]["itemId"] == "scripture-clip", "and Next item goes to the part after it, not to the first part")
    status, body, _ = remote.ask("PUT", "/api/show", remote.token, later)
    check(status == 200 and body.get("runDropped") is True and rundown_now()["run"]["started"] is False, "a save that moves the show to another day says that the run that was going on is not this show's")
    status, body, _ = remote.ask("PUT", "/api/show", remote.token, planned)
    check(status == 200 and "runDropped" not in body and set(body) == {"ok", "show"} and rundown_now()["run"]["started"] is False and rundown_now()["current"] is None
          and json.loads((folder / "run.json").read_text(encoding="utf-8"))["started"] is False,
          "the dropped run is gone for good: saving the show for its first day again does not bring the old part and its clocks back")
    feed.close()
    remote.stop()
    remote.start("--clock-file", str(clock_file))
    feed = Feed(remote.port, headers={"Origin": "null"}, path="/api/events?pass=" + page_pass(folder))
    check(rundown_now()["run"]["started"] is False and rundown_now()["next"]["itemId"] == "starting-soon", "nor does restarting the remote")
    command("rundown.next", None)
    command("rundown.jump", "starting-soon", "scripture-clip")

    # ---- a part added after the part the show is on was removed is a new part ----
    command("rundown.jump", "scripture-clip", "play")
    draft_without = json.loads(json.dumps(planned))
    draft_without["plan"] = [part for part in planned["plan"] if part["itemId"] != "play"]
    status, body, _ = post("/api/plan", {"show": draft_without, "add": "play"})
    new_id = body["show"]["plan"][-1]["itemId"] if status == 200 else None
    check(status == 200 and new_id != "play" and str(new_id).startswith("play-") and body["show"]["plan"][-1]["scene"] == "Gameplay",
          f"with the Play part removed from the draft while the show is on it, Add a part gives the new Play part an id of its own ({new_id})")
    status, _, _ = remote.ask("PUT", "/api/show", remote.token, body["show"] if status == 200 else planned)
    view = rundown_now()
    new_row = view["parts"][-1]
    check(status == 200 and view["current"] is None and new_row["state"] == "waiting" and new_row["tookSeconds"] is None,
          f'once that draft is saved the new part is waiting, with no clock: it is not taken for the part that was on air ({new_row["state"]})')
    # A part taken out of the draft and not yet saved: its id is still the saved show's, and is not given out either.
    taken_ids = set()
    for _ in range(20):
        answer = post("/api/plan", {"show": dict(draft_without, plan=[]), "add": "play"})[1]
        taken_ids.add(answer["show"]["plan"][-1]["itemId"])
    check(not taken_ids & ({part["itemId"] for part in planned["plan"]} | {new_id}) and len(taken_ids) == 20, "a new part's id is never one the saved show or the run holds")
    remote.ask("PUT", "/api/show", remote.token, planned)

    # ---- the template used again after the part the show is on was removed ----
    view = rundown_now()
    check(view["current"]["itemId"] == "play" and [part["state"] for part in view["parts"]][:5] == ["done", "skipped", "done", "skipped", "current"], "(the show is on Play again, with parts before it done)")
    status, body, _ = post("/api/plan", {"show": draft_without, "template": "ministry-stream"})
    replaced = body["show"] if status == 200 else planned
    new_ids = [part["itemId"] for part in replaced["plan"]]
    check(status == 200 and len(new_ids) == 7 and not set(new_ids) & {part["itemId"] for part in planned["plan"]} and new_ids[4].startswith("play-") and [part["title"] for part in replaced["plan"]] == [part["title"] for part in planned["plan"]],
          f"replacing the parts with the template while the run holds its ids gives every part an id of its own ({new_ids[:2]})")
    status, _, _ = remote.ask("PUT", "/api/show", remote.token, replaced)
    view = rundown_now()
    check(status == 200 and view["current"] is None and all(part["state"] == "waiting" and part["tookSeconds"] is None for part in view["parts"]) and view["next"]["itemId"] == new_ids[0],
          "once saved, no replacement part is on air or done: none of them inherits the old part's place, clock or record")
    remote.ask("PUT", "/api/show", remote.token, planned)
    command("rundown.reset", rundown_now()["current"]["itemId"] if rundown_now()["current"] else None)
    status, body, _ = post("/api/plan", {"show": draft_without, "template": "ministry-stream"})
    check(status == 200 and [part["itemId"] for part in body["show"]["plan"]] == [part["itemId"] for part in planned["plan"]], "with the run cleared, the template keeps its plain ids")
    at(0)
    command("rundown.next", None)
    at(300)
    command("rundown.next", "starting-soon")
    at(400)
    command("rundown.next", "welcome")

    # ---- a poll is never given a part older than the screen it is paired with ----
    def slow_scene(kind, data):
        if kind in ("SetCurrentProgramScene", "SetCurrentPreviewScene"):
            time.sleep(0.8)
    fake.on_request = slow_scene
    polled = []
    moving = threading.Thread(target=lambda: polled.append(("command", command("rundown.next", "scripture-clip")[0])))
    moving.start()
    time.sleep(0.3)   # the command has asked OBS for the scene and is waiting
    seen_mid = rundown_now()
    moving.join(15)
    fake.on_request = None
    check(polled == [("command", 200)] and (seen_mid["current"]["itemId"], seen_mid["obs"]["live"], seen_mid["current"]["onScreen"]) == ("discuss", "Host", True),
          f'a poll that arrives while Next item is changing the scene is answered with the new part and the new scene together ({seen_mid["current"]["itemId"]}, {seen_mid["obs"]["live"]})')

    # ---- OBS drops the connection part-way through putting a part on screen ----
    def drop_at_overlays(kind, data):
        if kind == "SetSceneItemEnabled":
            fake.on_request = None
            fake.hang_up()
    fake.on_request = drop_at_overlays
    status, body, sent = command("rundown.next", "discuss")
    fake.on_request = None
    check(status == 503 and fake.program == "Gameplay" and "screen may have changed" in body["error"] and "did not move" in body["error"] and rundown_now()["current"]["itemId"] == "discuss",
          f'when OBS drops after the scene changed, the answer says the screen may have changed and the show did not move ({status}: {body.get("error")})')
    status, body, sent = command("rundown.next", "discuss")
    check(status == 200 and body["rundown"]["current"]["itemId"] == "play" and body["rundown"]["current"]["onScreen"] is True and overlays_set(sent) == {name: False for name in fake_obs.OVERLAYS},
          "pressing Next item again connects, puts the part on screen with its overlays, and moves the show")

    # ---- OBS drops the connection after it was sent the scene change and before it answers ----
    dropped_at = []

    def drop_at_scene(kind, data):   # each time: the remote asks once more on a new connection, and that is dropped too
        if kind == "SetCurrentProgramScene":
            dropped_at.append(data)
            fake.hang_up()
    fake.on_request = drop_at_scene
    status, body, sent = command("rundown.next", "play")
    fake.on_request = None
    check(status == 503 and len(dropped_at) == 2 and "screen may have changed" in body["error"] and "did not move" in body["error"] and rundown_now()["current"]["itemId"] == "play",
          f'when OBS drops before it answers the scene change, the answer still says the screen may have changed ({status}: {body.get("error")})')

    # ---- Next item as the first call after OBS has gone away and come back ----
    fake.stop()
    time.sleep(0.2)
    status, body, sent = command("rundown.next", "play")
    check(status == 503 and body == {"error": "Not connected to OBS, so the show did not move.", "reason": "down"} and rundown_now()["current"]["itemId"] == "play",
          f"with OBS closed, Next item answers 503, says the show did not move, and the run stays on its part ({status})")
    fake = fake_obs.FakeObs(PASSWORD, port=gone_port)
    fakes_made.append(fake)
    status, body, sent = command("rundown.next", "play")
    check(status == 200 and fake.program == "Host" and fake.logins == 1 and body["rundown"]["current"]["itemId"] == "prayer",
          f"Next item as the very first call after OBS comes back connects and puts the part on air in that one press ({status})")
    command("rundown.reset", "prayer")
    feed.close()
    feed = Feed(remote.port, headers={"Origin": "null"}, path="/api/events?pass=" + page_pass(folder))

    # ---- OBS drops the connection, and then is not ready to set the scene ----
    command("rundown.next", None)
    fake.hang_up()
    fake.failing.update({"SetCurrentProgramScene"})
    was_on_air = fake.program
    status, body, sent = command("rundown.next", "starting-soon")
    check(status == 409 and body == {"error": "OBS is not ready yet, so the show did not move. Press again in a moment."} and fake.program == was_on_air
          and not [kind for kind, _ in sent if kind == "SetSceneItemEnabled"] and rundown_now()["current"]["itemId"] == "starting-soon",
          f"when OBS answers that it is not ready to set the scene, the run does not move, no overlay is switched, and the answer says to press again ({status}: {body})")
    fake.failing.clear()
    status, body, sent = command("rundown.next", "starting-soon")
    check(status == 200 and body["rundown"]["current"]["itemId"] == "welcome" and fake.program == "Host" and body["notes"] == [], "pressed again once OBS is ready, it moves")
    fake.scenes.remove("Watch / Discuss")
    status, body, sent = command("rundown.next", "welcome")
    fake.scenes.append("Watch / Discuss")
    check(status == 200 and body["rundown"]["current"]["itemId"] == "scripture-clip" and fake.program == "Host" and any("has no Watch / Discuss scene" in note for note in body["notes"]),
          "only a scene this OBS does not have lets the run move on, with the line that says the screen did not change")

    # ---- the run cannot be saved ----
    not_a_folder = folder / "a-file"
    not_a_folder.write_text("not a folder", encoding="utf-8")
    stuck_folder = Path(tmp) / "stage-stuck"
    stuck_folder.mkdir()
    (stuck_folder / "show.json").write_text((folder / "show.json").read_text(encoding="utf-8"), encoding="utf-8")
    stuck = Remote(stuck_folder, "main", fake.port, PASSWORD, "--clock-file", str(clock_file), "--run-file", str(not_a_folder / "run.json"))
    remotes_made.append(stuck)
    status, body, _ = stuck.ask("POST", "/api/rundown", stuck.token, {"command": "rundown.next", "itemId": None})
    view = stuck.ask("GET", "/api/rundown", stuck.token)[1]
    check(status == 500 and body == {"error": "The run could not be saved on the computer, so the show did not move. The screen may have changed. Look at it before you press again."}
          and view["run"]["started"] is False and view["current"] is None and view["next"]["itemId"] == "starting-soon",
          f"when the run cannot be saved, the command is answered 500, says so, and the run has not moved in the remote either ({status})")
    stuck.stop()

    # ---- what the other calls answer is as it was ----
    deadline = time.time() + 10
    state = get("/api/state")[1]
    while not state.get("connected") and time.time() < deadline:
        time.sleep(0.2)
        state = get("/api/state")[1]
    check(set(state) == {"connected", "studio", "live", "preview", "scenes", "overlays", "mic", "inputs"} and set(get("/api/keys")[1]) == {"keys", "pages"} and get("/api/keys")[1]["keys"] == kit_remote.load_keys(),
          "the answers of /api/state and /api/keys have the fields they had: the Stage app adds none")
    status, body, _ = remote.press("2", {"does": "scene", "target": "Host"})
    check(status == 200 and set(body) == {"ok", "state"}, "and so has a press")
    codes = [remote.ask("GET", "/api/safe", remote.token)[0], remote.ask("PUT", "/api/rundown", remote.token, {})[0], remote.ask("PUT", "/api/plan", remote.token, {})[0], remote.ask("POST", "/api/show", remote.token, {})[0]]
    check(all(code == 405 for code in codes), f"a Stage call made with the wrong method gets 405 ({codes})")
    types = {kind for kind, _ in fake.requests}
    check(types <= kit_remote.REQUESTS and not any(re.search(r"Stream|Record|Virtual|Replay|Output", kind) for kind in types),
          "through all of it OBS was sent only the requests the phone remote may send, and none for a stream or a recording")
    check(rundown.SAFE_SCENE == "Safe Scene" and "Safe Scene" in fake_obs.SCENES, "the Safe scene is the kit's own Safe Scene")
    feed.close()


def stage_feed_run_checks(tmp):
    """The Stage look's feed once a run has started: the part comes from the run, not from the scene on Program."""
    folder = Path(tmp) / "stage-feed"
    folder.mkdir()
    fake = fake_obs.FakeObs(PASSWORD)
    fakes_made.append(fake)
    clock_file = folder / "clock"
    t0 = 1796605200.0

    def at(seconds):
        clock_file.write_text(str(t0 + seconds), encoding="utf-8")

    at(0)
    remote = Remote(folder, "main", fake.port, PASSWORD, "--clock-file", str(clock_file))
    remotes_made.append(remote)
    asking = lambda question: {"discussion-prompt": {"question": question}}
    show = {"schemaVersion": 1, "profile": {"title": "Two in a row", "host": "Ana", "handle": "@ana"}, "plan": [
        {"itemId": "first", "title": "First talk", "kind": "talk", "durationSeconds": 300, "scene": "Host", "words": asking("First question?")},
        {"itemId": "second", "title": "Second talk", "kind": "talk", "durationSeconds": 600, "scene": "Host", "short": "Second", "words": asking("Second question?")},
        {"itemId": "end", "title": "Closing", "kind": "card", "durationSeconds": 120, "scene": "Closing"}]}
    check(remote.ask("PUT", "/api/show", remote.token, show)[0] == 200, "(a show whose first two parts are on the same scene is saved)")
    command = lambda name, believed: remote.ask("POST", "/api/rundown", remote.token, {"command": name, "itemId": believed})[0]

    def events(listener):
        body = listener.raw.split(b"\r\n\r\n", 1)[1].decode("utf-8", "replace") if b"\r\n\r\n" in listener.raw else ""
        return [json.loads(block.split("\ndata: ", 1)[1]) for block in body.split("\n\n") if block.startswith("event: stage\ndata: ")]

    def got(listener, wait=4.0, **want):
        deadline = time.time() + wait
        while time.time() < deadline and not (events(listener) and all(events(listener)[-1].get(k) == v for k, v in want.items())):
            time.sleep(0.05)
        return bool(events(listener)) and all(events(listener)[-1].get(k) == v for k, v in want.items())

    last = lambda listener: (events(listener) or [{}])[-1]
    fake.program = "Host"
    listener = Feed(remote.port, headers={"Origin": "null"}, path="/api/events?pass=" + page_pass(folder) + "&stage=1")
    started = time.time()
    # No run yet: the part is worked out from the scene on Program, as before.
    check(got(listener, scene="Host", name="Ana", handle="@ana", now="First talk", next="Second", question="First question?") and abs(last(listener)["ends"] / 1000 - (started + 300)) < 5,
          f"with no run started, the Stage feed takes the part from the scene on Program, with its clock from when the scene was seen ({last(listener)})")
    # The run starts. The first part's clock is the run's.
    at(40)
    check(command("rundown.next", None) == 200 and got(listener, scene="Host", now="First talk", next="Second", question="First question?", ends=int((t0 + 40 + 300) * 1000)),
          f"once a run has started the part and its clock come from the run ({last(listener)})")
    # Next item: the second part, on the same scene. The scene on Program does not change.
    at(250)
    before = len(events(listener))
    check(command("rundown.next", "first") == 200 and fake.program == "Host" and got(listener, scene="Host", now="Second", next="Closing", question="Second question?", ends=int((t0 + 250 + 600) * 1000)),
          f"two parts in a row on the same scene each get their own words and clock: Next item moves the Stage feed to the second ({last(listener)})")
    check(len(events(listener)) > before and last(listener)["since"] == events(listener)[0]["since"], "the scene on Program is the one it was, since when it was")
    # Safe scene matches no part: the part stays the run's, with its clock, and the scene sent is the Safe Scene.
    check(remote.ask("POST", "/api/safe", remote.token, {})[0] == 200 and got(listener, scene="Safe Scene", now="Second", next="Closing", question="Second question?", ends=int((t0 + 250 + 600) * 1000)),
          f"with the Safe Scene on air during a run, the feed names that scene and keeps the run's part and clock ({last(listener)})")
    # Back, and on to the end.
    at(300)
    check(command("rundown.back", "second") == 200 and got(listener, scene="Host", now="First talk", next="Second", ends=int((t0 + 40 + 300) * 1000)), "Back returns the feed to the first part, with the clock it had")
    command("rundown.next", "first")
    at(900)
    check(command("rundown.next", "second") == 200 and got(listener, scene="Closing", now="Closing", next="", question="", ends=int((t0 + 900 + 120) * 1000)), "the last part has nothing after it")
    at(1000)
    check(command("rundown.next", "end") == 200 and got(listener, scene="Closing", now="Closing", next="", ends=None),
          f"after the end the last part stays, with no clock, until the run is cleared ({last(listener)})")
    # Cleared: the scene on Program decides again.
    fake.program = "Host"
    check(command("rundown.reset", None) == 200 and got(listener, scene="Host", now="First talk", next="Second", question="First question?"),
          f"once the run is cleared, the feed goes back to the scene on Program ({last(listener)})")
    check(set(last(listener)) == {"scene", "since", "name", "handle", "now", "next", "ends", "question"}, "the Stage events hold the fields they had and no others")
    listener.close()


def safe_view_checks(tmp):
    """Safe scene when the run cannot be drawn: the Safe Scene goes on air and the answer still says it worked."""
    fake = fake_obs.FakeObs(PASSWORD)
    fakes_made.append(fake)

    class Broken(rundown.Run):
        def view(self, show):
            raise KeyError("welcome")

    deck = kit_remote.load_keys()
    server = kit_remote.Server(("127.0.0.1", 0), kit_remote.Handler)
    server.token = "in-process-pairing-token-0001"
    server.show = kit_remote.ShowFile(Path(tmp) / "no-show.json", deck)
    server.remote = kit_remote.Remote(kit_remote.Obs(fake.port, PASSWORD), deck)
    server.templates = rundown.load_templates()
    server.run = Broken(None)
    server.sync(quiet=True)
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    serving.start()
    try:
        fake.program = "Host"
        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
        connection.request("POST", "/api/safe", body=b'{"itemId": "welcome"}', headers={"X-Kit-Token": server.token})
        try:
            response = connection.getresponse()
            status, text = response.status, response.read().decode("utf-8", "replace")
        except (OSError, http.client.HTTPException) as error:
            status, text = 0, repr(error)
        connection.close()
        seen.append(text)
        check(status == 200 and json.loads(text if status == 200 else "{}") == {"ok": True} and fake.program == "Safe Scene",
              f"when the run cannot be drawn, Safe scene still puts the Safe Scene on air and answers 200 with ok and no rundown ({status}: {text[:80]})")

        def call(method, path, body=None):
            connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
            try:
                connection.request(method, path, body=None if body is None else json.dumps(body).encode("utf-8"), headers={"X-Kit-Token": server.token})
                response = connection.getresponse()
                text = response.read().decode("utf-8", "replace")
                seen.append(text)
                return response.status, json.loads(text)
            except (OSError, ValueError, http.client.HTTPException) as error:
                return 0, {"lost": repr(error)}
            finally:
                connection.close()

        # A show and a run on its second part, with a view that still cannot be drawn.
        show = showfile.save(server.show.path, {"schemaVersion": 1, "profile": {"title": "T", "host": "H"}, "plan": [
            {"itemId": "a", "title": "A", "kind": "talk", "durationSeconds": 60}, {"itemId": "b", "title": "B", "kind": "talk", "durationSeconds": 60}]}, deck)
        for believed in (None, "a"):
            server.run.commit(server.run.step(show, "rundown.next", believed)[0])
        status, body = call("GET", "/api/rundown")
        check(status == 500 and set(body) == {"error", "itemId", "obs"} and body["itemId"] == "b" and body["error"].endswith(".") and "Traceback" not in body["error"] and "KeyError" not in body["error"],
              f"when the run cannot be drawn, GET /api/rundown answers 500 with a plain sentence and the part the run is on, and does not drop the connection ({status}: {body})")
        check(status == 500 and body.get("obs") == call("GET", "/api/state")[1] and "connected" in (body.get("obs") or {}),
              f"that answer still says what OBS is doing, as /api/state does, so the Keys tab follows OBS while the run cannot be drawn ({body.get('obs')})")
        status, body = call("POST", "/api/rundown", {"command": "rundown.reset", "itemId": "b"})
        check(status == 200 and body == {"ok": True, "notes": []} and server.run.state["started"] is False and server.run.state["position"] is None,
              f"rundown.reset is still done then: the run is cleared and the answer says so, with no rundown ({status}: {body})")
        check(call("GET", "/api/state")[0] == 200, "and the other calls still answer")

        # The events feed when the run cannot say which part's words win: the show's words with no run, and the feed goes on.
        class Speechless(rundown.Run):
            def speaking(self, show):
                raise KeyError("welcome")

        server.run = Speechless(None)
        server.page_pass = "in-process-page-pass-0001"
        listener = Feed(server.server_address[1], headers={"Origin": "null"}, path="/api/events?pass=" + server.page_pass)
        check(listener.got(rundown.words(show)), "when the run cannot say which part is on, the feed sends the show's words as they are with no run, and does not end")
        retitled = json.loads(json.dumps(show))
        retitled["plan"][0]["words"] = {"host": {"title": "Changed"}}
        showfile.save(server.show.path, retitled, deck)
        check(listener.got(rundown.words(retitled), wait=5), "and it still sends the words again when the show changes")
        listener.close()
    finally:
        server.shutdown()
        server.server_close()
        server.remote.obs.close()


def main(tmp):
    fake = fake_obs.FakeObs(PASSWORD)
    remote = Remote(tmp, "main", fake.port, PASSWORD)
    check(remote.started, "the remote starts and prints its address" + ("" if remote.started else ": " + remote.output.strip()[-300:]))
    if not remote.started:
        return [remote], [fake]
    deck = json.loads((ROOT / "stream-deck/keys.json").read_text(encoding="utf-8"))["keys"]

    # ---- starting, pairing, what is served ----
    check(remote.host == "127.0.0.1" and len(remote.addresses) == 1, "without --lan it gives one address, on this computer only")
    check(remote.output.count("http://") == 1 and "remote.html" not in remote.output and f"  The app, on this computer: http://127.0.0.1:{remote.port}/obs/pages/stage.html#{remote.token}\n" in remote.output,
          "that address is the only one it prints, it is the app's and is named so, and the phone remote's old address is not printed")
    check("The app's tabs: Plan to plan the show, Service to run it, Keys for the kit's keys, and Presentations." in remote.output, "and it says what the app's tabs are for")
    saved = json.loads(remote.token_file.read_text(encoding="utf-8"))
    check(saved.get("token") == remote.token and len(remote.token) >= 20, "the pairing token is random, saved, and printed after # in the address")
    check(os.name == "nt" or stat.S_IMODE(remote.token_file.stat().st_mode) == 0o600, "only this user can read the token file")
    check(PASSWORD not in remote.output, "what it prints does not contain the OBS password")

    status, _, page = remote.ask("GET", "/obs/pages/remote.html")
    check(status == 200 and "location.replace('stage.html?tab=keys' + location.hash)" in page and "X-Kit-Token" not in page,
          "the phone remote's old address is still answered: its page opens the app on the Keys tab, with the part after # carried over")
    status, _, text = remote.ask("GET", "/obs/pages/keys.js")
    check(status == 200 and "window.KitKeys" in text and remote.answered.get_content_type() == "text/javascript", "the Keys tab's script is served")
    status, _, text = remote.ask("GET", "/kit.config.js")
    check(status == 200 and "window.KIT_CONFIG" in text, "the page's ../../kit.config.js is served")
    check(remote.ask("GET", "/obs/pages/fonts/HankenGrotesk.woff2")[0] == 200, "the page's font is served")
    status, _, _ = remote.ask("GET", "/")
    check(status in (301, 302, 307, 308) and remote.answered["Location"] == "/obs/pages/stage.html", "the bare address sends a browser on to the app")
    refused = ["/obs/pages/media/README.md", "/obs/pages/media/connection.js", "/obs/pages/media/remote.json", "/obs/pages/controls.html",
               "/obs/pages/kit.js", "/tools/remote.py", "/stream-deck/keys.json", "/obs/pages/../../tools/remote.py",
               "/obs/pages/fonts/../media/README.md", "/obs/pages/remote.html/../media/README.md", "/obs/pages/%2e%2e/%2e%2e/README.md",
               "/obs/pages/media%2fREADME.md", "//obs/pages/media/README.md", "/obs/pages/remote.html%00", "/obs/pages/"]
    answers = {path: remote.ask("GET", path)[0] for path in refused}
    check(all(code == 404 for code in answers.values()), "nothing else is served: not obs/pages/media, not another page, not a path with .. in it"
          + "".join(f" [{p} gave {c}]" for p, c in answers.items() if c != 404))

    # ---- the token ----
    asks = [("GET", "/api/state", None), ("GET", "/api/keys", None), ("POST", "/api/press", {"key": "2"})]
    before = len(fake.requests)
    check(all(remote.ask(m, p, None, b)[0] == 401 for m, p, b in asks), "every call without the token gets 401")
    check(all(remote.ask(m, p, "wrong" + remote.token, b)[0] == 401 for m, p, b in asks), "every call with a wrong token gets 401")
    check(all(remote.ask(m, p + "?token=" + remote.token, None, b)[0] == 401 for m, p, b in asks), "the token is taken from the header only, not from the address")
    check(len(fake.requests) == before and fake.program == "Starting Soon", "a call without the token sends nothing to OBS")
    check(remote.printed("pairing token") == 1, f"nine calls without the right token print one line in the terminal, not nine (got {remote.printed('pairing token', wait=0)})")
    check(not any(remote.token in line or PASSWORD in line for line in remote.lines), "and that line holds neither the token nor the OBS password")

    # ---- the keys ----
    status, body, _ = remote.ask("GET", "/api/keys", remote.token)
    keys = (body or {}).get("keys", [])
    plain = lambda k: {name: k[name] for name in ("key", "title", "does", "target") if name in k}
    extra = [k for k in keys if k.get("key") not in {d["key"] for d in deck}]
    check(status == 200 and [plain(k) for k in keys if k not in extra] == [plain(d) for d in deck], "the keys are stream-deck/keys.json's, in its order")
    check([plain(k) for k in extra] == [{"key": "7", "title": "Screen\nShare", "does": "scene", "target": "Screen Share"}], "plus Screen Share, which OBS has and the deck does not")
    check({k.get("does") for k in keys} == {"scene", "overlay", "mic", "take"}, "there are scene, overlay, mic and Take keys and no other kind")

    # ---- state, and the login ----
    state = remote.state()
    check(fake.logins == 1 and fake.refused == 0, "the remote logs in to OBS with the password from the connection file")
    check(state.get("connected") is True and state.get("live") == "Starting Soon" and state.get("studio") is False and state.get("preview") is None,
          "state gives the live scene, and no preview scene while Studio Mode is off")
    check(state.get("overlays") == {name: False for name in fake_obs.OVERLAYS}, "state says which overlays are showing")
    check(state.get("mic") == {"name": "Mic/Aux", "muted": False}, "state gives OBS's first microphone and whether it is muted")
    check(set(state.get("scenes", [])) == set(fake_obs.SCENES), "state lists the scenes this OBS has")

    # ---- the stand-in has the shipped collection's scenes and overlay pages ----
    shipped = json.loads((ROOT / "obs/scene-collection/collection.template.json").read_text(encoding="utf-8"))
    pages = {s["name"]: [item["name"] for item in s["settings"]["items"]] for s in shipped["sources"] if s["id"] == "scene" and s["name"].startswith("LT: ")}
    check([s["name"] for s in shipped["scene_order"]] == fake_obs.SCENES and list(pages) == fake_obs.OVERLAYS
          and all(pages[name] == [name + " page"] == [fake.items[name]["source"]] for name in pages),
          "the stand-in OBS has the scenes, overlay scenes and overlay page names of obs/scene-collection/collection.template.json")

    # ---- each key sends the right request ----
    for k in [k for k in keys if k["does"] == "scene"]:
        status, body, sent = pressed(fake, remote, k["key"])
        changes = [r for r in sent if r[0] in CHANGES]
        check(status == 200 and changes == [("SetCurrentProgramScene", {"sceneName": k["target"]})] and body["state"]["live"] == k["target"],
              f"Studio Mode off: key {k['key']} sends SetCurrentProgramScene for {k['target']}, and state shows it live")
    status, body, sent = pressed(fake, remote, "t")
    check(status == 409 and not [r for r in sent if r[0] in CHANGES], "Studio Mode off: Take is refused and changes nothing")

    fake.studio = True
    fake.program, fake.preview = "Host", "Host"
    for k in [k for k in keys if k["does"] == "scene"]:
        status, body, sent = pressed(fake, remote, k["key"])
        changes = [r for r in sent if r[0] in CHANGES]
        check(status == 200 and changes == [("SetCurrentPreviewScene", {"sceneName": k["target"]})] and body["state"]["preview"] == k["target"] and body["state"]["live"] == "Host",
              f"Studio Mode on: key {k['key']} sends SetCurrentPreviewScene for {k['target']}, and the live scene stays")
    remote.press("5")
    status, body, sent = pressed(fake, remote, "t")
    check(status == 200 and [r for r in sent if r[0] in CHANGES] == [("TriggerStudioModeTransition", {})] and body["state"]["live"] == "Break" and body["state"]["studio"] is True,
          "Studio Mode on: Take sends TriggerStudioModeTransition, and the preview scene goes live")

    for k in [k for k in keys if k["does"] == "overlay"]:
        item = fake.items[k["target"]]
        status, body, sent = pressed(fake, remote, k["key"])
        show = {"sceneName": k["target"], "sceneItemId": item["id"], "sceneItemEnabled": True}
        check(status == 200 and ("GetSceneItemId", {"sceneName": k["target"], "sourceName": k["target"] + " page"}) in sent
              and [r for r in sent if r[0] in CHANGES] == [("SetSceneItemEnabled", show)] and body["state"]["overlays"][k["target"]] is True,
              f"key {k['key']} finds the page in {k['target']} and shows it with SetSceneItemEnabled")
        status, body, sent = pressed(fake, remote, k["key"])
        check(status == 200 and [r for r in sent if r[0] in CHANGES] == [("SetSceneItemEnabled", dict(show, sceneItemEnabled=False))] and body["state"]["overlays"][k["target"]] is False,
              f"key {k['key']} again hides {k['target']}")
    remote.press("h"), remote.press("p")
    check([n for n, on in remote.state()["overlays"].items() if on] == ["LT: Host", "LT: Prompt"], "two overlays can show together, and state names both")

    status, body, sent = pressed(fake, remote, "m")
    check(status == 200 and ("GetSpecialInputs", {}) in sent and [r for r in sent if r[0] in CHANGES] == [("ToggleInputMute", {"inputName": "Mic/Aux"})] and body["state"]["mic"]["muted"] is True,
          "the mic key sends ToggleInputMute for OBS's first microphone, and state shows it muted")
    status, body, sent = pressed(fake, remote, "m")
    check(status == 200 and body["state"]["mic"]["muted"] is False and fake.inputs["Speech mic"] is False, "the mic key again unmutes it, and no other input is touched")

    # ---- anything else is refused ----
    before = len(fake.requests)
    bad = ["x", "", "9", "T", "stream", "record", "StartStream", "StartRecord", "ToggleRecord", "Starting Soon", "LT: Host", "../t", None, 2, ["t"], {"key": "t"}]
    codes = [remote.press(key)[0] for key in bad]
    codes += [remote.ask("POST", "/api/press", remote.token, body)[0] for body in (b"not json", b"[]", b'"t"', b"{}", b'{"key": "2"' + b" " * 5000 + b"}")]
    check(all(code == 400 for code in codes) and len(fake.requests) == before, "an unknown key, a stream or record key, or a body that is not {key} is refused with 400 and sends nothing to OBS"
          + ("" if all(code == 400 for code in codes) else f" (got {codes})"))
    codes = [remote.ask("GET", "/api/press", remote.token)[0], remote.ask("POST", "/api/state", remote.token, {})[0], remote.ask("GET", "/api/other", remote.token)[0],
             remote.ask("PUT", "/api/press", remote.token, {"key": "2"})[0], remote.ask("DELETE", "/api/state", remote.token)[0]]
    check(all(code in (404, 405, 501) for code in codes) and len(fake.requests) == before, "no other call exists" + f" (got {codes})")
    types = {kind for kind, _ in fake.requests}
    allowed = {"GetSceneList", "GetStudioModeEnabled", "GetSceneItemId", "GetSceneItemEnabled", "GetSpecialInputs", "GetInputMute"} | CHANGES
    check(types <= allowed, "OBS was sent only the requests the remote is allowed" + ("" if types <= allowed else f": also {sorted(types - allowed)}"))
    check(not any(re.search(r"Stream|Record|Virtual|Replay|Output", kind) for kind in types), "OBS was never sent a stream, record, virtual camera or replay request")

    # ---- a scene or overlay this OBS does not have ----
    fake.scenes.remove("Screen Share")
    del fake.items["LT: Alert"]
    state = remote.state()
    check("Screen Share" not in state["scenes"] and state["overlays"]["LT: Alert"] is None and state["connected"] is True, "state marks a scene or overlay this OBS does not have")
    check(remote.press("7")[0] == 409 and remote.press("a")[0] == 409 and remote.state()["connected"] is True, "pressing its key is refused with 409 and the connection stays up")

    # ---- OBS answers, but cannot say what it is doing (as while it is still starting) ----
    logins = fake.logins
    fake.failing = {"GetSceneList"}
    answers = [remote.state() for _ in range(3)]
    check(all(a == {"connected": False, "reason": "failed"} for a in answers) and fake.logins == logins,
          f"when OBS answers GetSceneList with an error, state gives the reason \"failed\", not \"down\", and keeps the connection (got {answers[0]})")
    check(remote.printed("GetSceneList") == 1 and remote.printed("Lost the connection", wait=0) == 0, "the terminal says so once, not on every poll")
    fake.failing = set()
    check(remote.state().get("connected") is True and remote.printed("OBS is answering again.") == 1 and fake.logins == logins, "when OBS answers properly again, state is connected and the terminal says so once")

    # ---- OBS closes and comes back ----
    check(not any("Connected to OBS." in line for line in remote.lines), "while the connection holds, the terminal prints nothing about it")
    fake.stop()
    status, state, _ = remote.ask("GET", "/api/state", remote.token)
    check(status == 200 and state == {"connected": False, "reason": "down"}, "with OBS closed, state says it is not connected")
    check(remote.press("2")[0] == 503, "with OBS closed, a key press gets 503")
    time.sleep(1.2)  # long enough for it to try OBS again
    remote.state()
    check(remote.printed("Lost the connection to OBS.") == 1, f"the terminal says once that the connection was lost, not on every retry (got {remote.printed('Lost the connection to OBS.', wait=0)})")
    again = fake_obs.FakeObs(PASSWORD, port=fake.port, studio=True)
    deadline = time.time() + 15
    while time.time() < deadline and not remote.state().get("connected"):
        time.sleep(0.25)
    state = remote.state()
    check(state.get("connected") is True and again.logins >= 1 and state.get("live") == "Starting Soon" and state.get("preview") == "Host", "when OBS comes back the remote logs in again by itself")
    status, body, sent = pressed(again, remote, "2")
    check(status == 200 and ("SetCurrentPreviewScene", {"sceneName": "Host"}) in sent, "and keys work again")
    check(remote.printed("Connected to OBS.") == 1, "the terminal says once that it connected again")
    check(not any(remote.token in line or PASSWORD in line for line in remote.lines), "none of those lines holds the token or the OBS password")

    # ---- a second remote on the same port changes nothing ----
    kept = remote.token_file.read_text(encoding="utf-8")
    for options in (["--new-token"], ["--mic", "Speech mic"]):
        second = subprocess.run([sys.executable, str(ROOT / "tools/remote.py"), "--port", str(remote.port), "--connection-file", str(remote.connection),
                                 "--token-file", str(remote.token_file), *options], capture_output=True, text=True, timeout=20)
        check(second.returncode != 0 and "could not be opened" in second.stdout and remote.token_file.read_text(encoding="utf-8") == kept
              and remote.state().get("connected") is True and remote.token not in second.stdout,
              f"a second remote on the same port with {options[0]} stops, leaves the token file as it was, and the running one still takes its token")

    # ---- the token is kept, and --new-token replaces it ----
    old = remote.token
    remote.stop()
    remote.start()
    check(remote.started and remote.token == old and remote.state().get("connected") is True, "starting again keeps the same token, so the phone stays paired")
    remote.stop()
    remote.start("--new-token")
    check(remote.started and remote.token != old and remote.ask("GET", "/api/state", old)[0] == 401 and remote.state().get("connected") is True, "--new-token makes a new token and the old one gets 401")

    check("pair again" not in remote.output, "a start with a good token file says nothing about pairing again")
    for bad, what in (('{"token": "short"}', "too short"), ("not json {", "unreadable"), ("[1, 2]", "not the remote's")):
        newest = remote.token
        remote.stop()
        remote.token_file.write_text(bad, encoding="utf-8")
        remote.start()
        notice = [line for line in remote.output.splitlines() if "pair again" in line]
        check(remote.started and remote.token != newest and len(notice) == 1 and remote.token not in notice[0] and PASSWORD not in notice[0]
              and json.loads(remote.token_file.read_text(encoding="utf-8")).get("token") == remote.token,
              f"a token file that is {what} is replaced, and the terminal says phones must pair again")

    # ---- the mic key: OBS's first microphone unless --mic names another, and --mic is remembered ----
    mic_line = lambda r: " ".join(line.strip() for line in r.output.splitlines() if "mic key" in line)
    named = Remote(tmp, "mic", again.port, PASSWORD)
    check(named.state()["mic"]["name"] == "Mic/Aux" and '"Mic/Aux"' in mic_line(named) and "--mic" in named.output,
          "with no --mic the mic key is OBS's first microphone, and the terminal names it and says how to change it" + f" (printed: {mic_line(named)!r})")
    named.stop()
    named.start("--mic", "Speech mic")
    status, body, sent = pressed(again, named, "m")
    check(status == 200 and [r for r in sent if r[0] in CHANGES] == [("ToggleInputMute", {"inputName": "Speech mic"})] and body["state"]["mic"] == {"name": "Speech mic", "muted": True} and again.inputs["Mic/Aux"] is False,
          "--mic names the input the mic key mutes")
    check('"Speech mic"' in mic_line(named), "and the terminal names that input" + f" (printed: {mic_line(named)!r})")
    paired = named.token
    named.stop()
    named.start()
    status, body, sent = pressed(again, named, "m")
    check(named.token == paired and status == 200 and [r for r in sent if r[0] in CHANGES] == [("ToggleInputMute", {"inputName": "Speech mic"})] and body["state"]["mic"] == {"name": "Speech mic", "muted": False}
          and again.inputs["Mic/Aux"] is False, "a later start without --mic still uses that input, and keeps the token" + f" (state: {(body or {}).get('state', {}).get('mic')})")
    check('"Speech mic"' in mic_line(named) and "remembered" in mic_line(named), "and the terminal says the input was remembered" + f" (printed: {mic_line(named)!r})")
    named.stop()
    named.start("--new-token")
    check(named.token != paired and named.state()["mic"]["name"] == "Speech mic", "--new-token keeps the remembered input")
    named.stop()
    named.start("--mic", "Mic/Aux")
    named.stop()
    named.start()
    check(named.state()["mic"]["name"] == "Mic/Aux" and '"Mic/Aux"' in mic_line(named) and "remembered" in mic_line(named), "a later --mic replaces the remembered input")
    named.stop()
    named.start("--mic", "")
    again.special["mic1"] = "Speech mic"
    check(named.state()["mic"]["name"] == "Speech mic" and "mic" not in json.loads(named.token_file.read_text(encoding="utf-8")), "--mic with an empty name forgets it and goes back to OBS's first microphone")
    again.special["mic1"] = "Mic/Aux"
    named.stop()
    missing = Remote(tmp, "nomic", again.port, PASSWORD, "--mic", "No such mic")
    check(missing.state()["mic"] == {"name": "No such mic", "muted": None} and missing.press("m")[0] == 409 and missing.state()["connected"] is True, "a microphone OBS does not have is marked in state, and its key is refused with 409")
    check('OBS has no input named "No such mic"' in missing.output, "and the terminal says at the start that OBS has no input of that name")
    missing.stop()
    missing.start()
    check('OBS has no input named "No such mic"' in missing.output, "a remembered input OBS does not have is reported the same way")
    missing.stop()
    again.special = {key: None for key in again.special}
    check(remote.state()["mic"] == {"name": None, "muted": None} and remote.press("m")[0] == 409, "with no microphone set in OBS, the mic key is refused with 409")

    # ---- a wrong password ----
    locked = Remote(tmp, "wrong", again.port, WRONG_PASSWORD)
    status, state, _ = locked.ask("GET", "/api/state", locked.token)
    check(status == 200 and state == {"connected": False, "reason": "password"} and again.refused >= 1, "with a wrong OBS password, state says OBS refused it")
    check(locked.press("2")[0] == 503, "and a key press gets 503")
    refusals = again.refused
    for _ in range(5):
        locked.state()
    check(again.refused == refusals, "it does not try the wrong password again on every call")
    check("OBS refused the password." in locked.output and not locked.lines[1:], "the terminal says so at the start and prints nothing more while it waits" + f" (later lines: {locked.lines[1:]})")
    locked.stop()
    changed = fake_obs.FakeObs(PASSWORD)
    fakes_made.append(changed)
    late = Remote(tmp, "late", changed.port, PASSWORD)
    check(late.state().get("connected") is True, "a second stand-in OBS is up for the next check")
    changed.password = WRONG_PASSWORD  # as when OBS's password is changed while the remote runs
    changed.hang_up()
    deadline = time.time() + 10
    while time.time() < deadline and late.state().get("reason") != "password":
        time.sleep(0.25)
    for _ in range(5):
        late.state()
    check(late.state() == {"connected": False, "reason": "password"} and late.printed("OBS refused the password.") == 1 and late.printed("Lost the connection to OBS.") == 1,
          "when OBS starts refusing the password, the terminal says once that the connection was lost and once that the password was refused")
    check(not any(late.token in line or PASSWORD in line or WRONG_PASSWORD in line for line in late.lines), "and neither line holds the token or a password")
    late.stop()

    # ---- --lan ----
    wide = Remote(tmp, "lan", again.port, PASSWORD, "--lan")
    hosts = [host for host, _, _ in wide.addresses]
    check(wide.started and hosts[0] == "127.0.0.1" and "plain HTTP" in wide.output, "--lan still gives this computer's address, and says the traffic is plain HTTP")
    lan = [host for host in hosts if not host.startswith("127.")]
    check(wide.output.count("http://") == len(hosts) == 1 + len(lan) <= 2 and "remote.html" not in wide.output, "--lan prints the app's address once for this computer and once for a phone, and no other")
    if lan:
        check(f"  The app, on your phone:    http://{lan[0]}:{wide.port}/obs/pages/stage.html#{wide.token}\n" in wide.output, "and the phone's is named as the app's")
        check(wide.ask("GET", "/api/state", wide.token, host=lan[0])[1].get("connected") is True, f"--lan answers on this computer's network address ({lan[0]})")
        check(wide.ask("GET", "/api/state", None, host=lan[0])[0] == 401, "and still wants the token there")
        try:
            socket.create_connection((lan[0], remote.port), timeout=2).close()
            reached = True
        except OSError:
            reached = False
        check(not reached, "without --lan the remote does not answer on the network address")
    else:
        print("skip  this computer has no network address, so the --lan address was not tried")
    wide.stop()

    # ---- a Stream Deck that has its own Screen Share key ----
    deck_file = Path(tmp) / "keys.json"
    own = {"pos": "2,2", "title": "Share", "does": "scene", "target": "Screen Share", "key": "s"}
    deck_file.write_text(json.dumps({"keys": deck + [own]}), encoding="utf-8")
    sharing = [k for k in kit_remote.load_keys(deck_file) if k.get("target") == "Screen Share"]
    check(sharing == [{"key": "s", "title": "Share", "does": "scene", "target": "Screen Share"}], f"when stream-deck/keys.json has a Screen Share key, the phone gets that one and no second (got {sharing})")
    check([k for k in kit_remote.load_keys() if k.get("target") == "Screen Share"] == [kit_remote.SCREEN_SHARE], "and when it has none, the phone gets the remote's own")

    # ---- no connection file ----
    lost = subprocess.run([sys.executable, str(ROOT / "tools/remote.py"), "--port", "0", "--connection-file", str(Path(tmp) / "nothing.js"),
                           "--token-file", str(Path(tmp) / "nothing.json")], capture_output=True, text=True, timeout=20)
    check(lost.returncode == 1 and "Install Streamer Kit" in lost.stdout and "Traceback" not in lost.stdout + lost.stderr, "with no connection file it says to run the installer and stops")

    show_checks(tmp)
    pages_checks(tmp)
    local_page_checks()
    snapshot_checks()
    build_checks(tmp)
    build_function_checks(tmp)
    stage_checks(tmp)
    stage_feed_run_checks(tmp)
    safe_view_checks(tmp)
    return [remote], [fake, again]


with tempfile.TemporaryDirectory() as tmp:
    remotes, fakes = [], []
    try:
        remotes, fakes = main(tmp)
    finally:
        for remote in remotes + remotes_made:
            remote.stop()
        for fake in fakes + fakes_made:
            fake.stop()

# Nothing the remote said, to anyone, may hold the OBS password.
check(len(seen) > 100 or bool(failures), f"{len(seen)} responses were kept to search")
check(not any(PASSWORD in text or WRONG_PASSWORD in text for text in seen), "no response contains the OBS password")

print()
print(f"{len(failures)} failed" if failures else "All remote checks passed")
sys.exit(1 if failures else 0)
