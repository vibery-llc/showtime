#!/usr/bin/env python3
"""Runs tools/mixer.py against a stand-in OBS (tools/fake_obs.py), a made-up level feed and a
made-up model, and checks what it does. It needs no mixer, no ffmpeg and no model. It never
connects to this computer's OBS, never opens an audio device and never calls a model server that
is really running: the stand-ins listen on ports the system picks, and every file it uses is in
a temporary folder. Every program and server it starts is stopped again on any way out, and the
last checks say so. Exits 1 on any failure.

Run: python3 tools/test_mixer.py
"""
import http.client
import json
import math
import os
import re
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import fake_obs
import follow
import mixer
import remote as kit_remote

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "fake-OBS-pass-4Mx_ch47"
MODEL_KEY = "fake-model-key-9Zq_follow47"
SCENE = "Worship cams"
CAMERAS = ["Wide", "Keys", "Desk"]        # as OBS draws them, the first on top
ADDRESS = re.compile(r"http://([0-9.]+):(\d+)/obs/pages/mixer\.html#(\S+)")
MODEL_PORT_NEVER = 8000                   # a model server this computer may really be running
failures = []
seen = []      # every answer the tool gave and every line it printed, to search for the OBS password and the model key at the end
exits = []     # the exit code of every run of the tool; a negative one is a death by signal, as -6 when Python aborts on its way out
started = []   # every program and server this file started; each has stop() and stopped()


def check(ok, message):
    print(("ok    " if ok else "FAIL  ") + message)
    if not ok:
        failures.append(message)


def until(test, wait=4.0, every=0.03):
    """True as soon as test() is true, False if it is not within `wait` seconds."""
    deadline = time.time() + wait
    while time.time() < deadline:
        if test():
            return True
        time.sleep(every)
    return bool(test())


def closed(port):
    """True when nothing listens on this port of this computer any more."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.settimeout(1)
    try:
        return probe.connect_ex(("127.0.0.1", port)) != 0
    finally:
        probe.close()


class Obs(fake_obs.FakeObs):
    """The stand-in OBS, kept in the list of things to stop."""

    def __init__(self, cameras=CAMERAS, scene=SCENE, enabled=(), port=0):
        super().__init__(PASSWORD, port=port)
        assert self.port != fake_obs.OBS_PORT, "the tests never use the real OBS port"
        if cameras is not None:
            self.add_cameras(scene, cameras, enabled)
        started.append(self)

    def stopped(self):
        return closed(self.port)

    def on(self, scene=SCENE):
        """The cameras OBS is showing now."""
        return [item["source"] for item in self.cameras[scene] if item["enabled"]]

    def changes(self):
        return self.sent("SetSceneItemEnabled")

    def hide(self, scene=SCENE):
        """Every camera hidden, as by hand in OBS."""
        with self.lock:
            for item in self.cameras[scene]:
                item["enabled"] = False


class Model:
    """A stand-in for a local model server (OpenAI-compatible chat completions), on a port the
    system picks. answer is what its message says, or a function of the request that gives it;
    delay is how long it waits first. It keeps every request it was sent."""

    def __init__(self, answer='{"cut": true, "camera": "Wide", "why": "test"}', delay=0.0):
        self.answer, self.delay, self.requests = answer, delay, []
        model = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8"))
                model.requests.append({"path": self.path, "authorization": self.headers.get("Authorization"), "body": body})
                time.sleep(model.delay)
                text = model.answer(body) if callable(model.answer) else model.answer
                reply = json.dumps({"choices": [{"message": {"role": "assistant", "content": text}}]}).encode("utf-8")
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(reply)))
                    self.end_headers()
                    self.wfile.write(reply)
                except OSError:
                    pass  # the tool gave up waiting

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        assert self.port != MODEL_PORT_NEVER, "the tests never use a real model server's port"
        self.address = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        started.append(self)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def stopped(self):
        return closed(self.port)


class Tool:
    """tools/mixer.py as a person would start it, on a free port, pointed at the stand-in OBS.
    It is started with --exit-with-stdin and this file holds the other end of its standard
    input, so if this file dies in any way the tool stops by itself."""

    def __init__(self, tmp, name, obs_port, *options, settings=None, feed=True, env=None):
        assert obs_port != fake_obs.OBS_PORT, "the tests never use the real OBS port"
        self.folder = Path(tmp) / name
        self.folder.mkdir()
        self.connection = self.folder / "connection.js"
        self.connection.write_text("// test file\nwindow.KIT_CONNECTION = " + json.dumps({"port": obs_port, "password": PASSWORD}) + ";\n", encoding="utf-8")
        self.token_file = self.folder / "remote.json"
        self.file = self.folder / "mixer.json"
        self.feed_file = self.folder / "feed.json"
        if settings is not None:
            self.file.write_text(settings if isinstance(settings, str) else json.dumps(settings), encoding="utf-8")
        self.feed, self.env, self.options = feed, env, options
        if feed:
            self.levels()
        started.append(self)
        self.start()

    def levels(self, *loud, count=6, state=None, **named):
        """Set what the made-up mixer sends: `count` channels, silent but for the ones named (usb2=-20)."""
        heard = [-120.0] * count
        for name, db in named.items():
            heard[int(name[3:]) - 1] = db
        temporary = self.feed_file.with_suffix(".tmp")
        temporary.write_text(json.dumps({"state": state} if state else {"levels": heard}), encoding="utf-8")
        os.replace(temporary, self.feed_file)

    def start(self, *more):
        feed = ["--feed-file", str(self.feed_file)] if self.feed else []
        self.process = subprocess.Popen(
            [sys.executable, str(ROOT / "tools/mixer.py"), "--port", "0", "--connection-file", str(self.connection), "--token-file", str(self.token_file),
             "--file", str(self.file), "--exit-with-stdin", *feed, *self.options, *more],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=self.env)
        self.output, self.addresses, self.lines = "", [], []
        while True:  # it prints its addresses and then serves; a blank line ends the list
            line = self.process.stdout.readline()
            self.output += line
            self.addresses += ADDRESS.findall(line)
            if not line or (self.addresses and not line.strip()):
                break
        self.started = bool(self.addresses)
        if self.started:
            self.host, port, self.token = self.addresses[0]
            self.port = int(port)
        self.reader = threading.Thread(target=lambda out, lines: lines.extend(iter(out.readline, "")), args=(self.process.stdout, self.lines), daemon=True)
        self.reader.start()

    def stop(self, how=None):
        """Stop it and return its exit code. how: None closes its standard input and then terminates it; a signal sends that."""
        if self.process.poll() is None:
            if how is not None:
                self.process.send_signal(how)
            else:
                self.process.terminate()
            try:
                self.process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        self.reader.join(timeout=5)
        for pipe in (self.process.stdin, self.process.stdout):
            try:
                pipe.close()
            except OSError:
                pass
        seen.append(self.output + "".join(self.lines))
        exits.append(self.process.returncode)
        return self.process.returncode

    def stopped(self):
        return self.process.poll() is not None and (not self.started or closed(self.port))

    def printed(self, text, wait=2.0):
        until(lambda: any(text in line for line in self.lines), wait)
        return sum(text in line for line in self.lines)

    def ask(self, method, path, body=None, token=True, headers=None):
        """(status, parsed JSON or None, body text)."""
        connection = http.client.HTTPConnection(self.host, self.port, timeout=10)
        headers = dict(headers or {})
        if token:
            headers["X-Kit-Token"] = self.token if token is True else token
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body).encode("utf-8")
        if body is not None:
            headers["Content-Type"] = "application/json"
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        # The level stream never ends. If it is ever given to a call that should have been refused,
        # it is read for two seconds and no longer, so the check fails and does not hang.
        raw, give_up = b"", time.time() + 2
        while "event-stream" not in (response.getheader("Content-Type") or "") or time.time() < give_up:
            chunk = response.read1(65536)
            if not chunk:
                break
            raw += chunk
        text = raw.decode("utf-8", "replace")
        seen.append(f"{response.status} {response.reason}\n{response.msg}\n{text}")
        self.answered = response.msg
        connection.close()
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        return response.status, parsed, text

    def view(self):
        return self.ask("GET", "/api/mixer")[1]

    def post(self, **body):
        return self.ask("POST", "/api/mixer", body)

    def stream(self, count=3, wait=5.0):
        """The first `count` messages of GET /api/mixer/levels, and the headers it came with."""
        connection = http.client.HTTPConnection(self.host, self.port, timeout=wait)
        connection.request("GET", "/api/mixer/levels", headers={"X-Kit-Token": self.token})
        response = connection.getresponse()
        found, raw = [], b""
        try:
            while len(found) < count and response.status == 200:
                chunk = response.read1(4096)
                if not chunk:
                    break
                raw += chunk
                found = [json.loads(block[6:]) for block in raw.decode("utf-8").split("\n\n")[:-1] if block.startswith("data: ")]
        except OSError:
            pass
        finally:
            connection.close()
        seen.append(raw.decode("utf-8", "replace"))
        return response.status, found, response.msg


def wav(channels, amplitudes, seconds=0.2, rate=mixer.RATE, extra_chunk=True):
    """A WAV stream as ffmpeg writes one to a pipe: the many-channel header, a LIST chunk, then
    16-bit samples with no end. Each channel is a square wave of its amplitude (0 to 32767)."""
    fmt = struct.pack("<HHIIHH", 0xFFFE, channels, rate, rate * channels * 2, channels * 2, 16) + struct.pack("<HHI", 22, 16, 0) + b"\x01\x00\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38\x9b\x71"
    head = b"RIFF\xff\xff\xff\xffWAVEfmt " + struct.pack("<I", len(fmt)) + fmt
    if extra_chunk:
        head += b"LIST" + struct.pack("<I", 5) + b"INFOx" + b"\x00"   # an odd length, padded to an even one
    head += b"data\xff\xff\xff\xff"
    frames = b"".join(struct.pack("<" + "h" * channels, *[(a if n % 2 else -a) for a in amplitudes]) for n in range(int(rate * seconds)))
    return head + frames


def function_checks(tmp):
    """What can be checked without starting the tool."""
    # ---- the model's address must be this computer ----
    ok = ["http://127.0.0.1:8000", "http://127.0.0.1:8000/", "http://127.0.0.1:1234", "http://127.9.8.7:80", "http://[::1]:9000"]
    check([mixer.loopback(a)[:2] for a in ok] == [("127.0.0.1", 8000), ("127.0.0.1", 8000), ("127.0.0.1", 1234), ("127.9.8.7", 80), ("::1", 9000)],
          "a model address on this computer is taken: 127.x.x.x or ::1, with a port")
    bad = ["https://127.0.0.1:8000", "http://localhost:8000", "http://192.168.1.20:8000", "http://10.0.0.5:8000", "http://example.com", "http://example.com:8000",
           "http://127.0.0.1.example.com:8000", "http://127.0.0.1@example.com:8000", "http://example.com@127.0.0.1:8000", "http://0.0.0.0:8000", "http://127.0.0.1",
           "http://127.0.0.1:8000/v1", "http://127.0.0.1:8000/?x=1", "http://127.0.0.1:8000#x", "127.0.0.1:8000", "ftp://127.0.0.1:21", "http://[::ffff:8.8.8.8]:80",
           "http://2130706433:8000", "http://127.1:8000", "http://127.0.0.1:0", "http://127.0.0.1:99999", "", None, 5]
    refused = []
    for address in bad:
        try:
            mixer.loopback(address)
        except mixer.MixerError:
            refused.append(address)
    check(refused == bad, f"any other address is refused: another computer, a name, https, a path, a user name, or no port ({[a for a in bad if a not in refused]})")

    made = []

    class Never:
        def __init__(self, *args, **kwargs):
            made.append(args)
            raise AssertionError("a connection was made")

    real, mixer.http.client.HTTPConnection = mixer.http.client.HTTPConnection, Never
    try:
        answers = [mixer.ask_model({"address": address, "name": "m"}, "", [{"role": "user", "content": "x"}], 0.5) for address in ("http://example.com:80", "http://192.168.1.20:8000", "")]
    finally:
        mixer.http.client.HTTPConnection = real
    check(answers == [None, None, None] and made == [], "asking a model at an address that is not this computer makes no connection at all")

    # ---- the streamer's file ----
    example = json.loads((ROOT / "obs/mixer.example.json").read_text(encoding="utf-8"))
    check(mixer.validate(example) == example, "obs/mixer.example.json is a valid mixer file, with every field written out")
    check(mixer.validate({}) == mixer.validate({"schemaVersion": 1}) and mixer.validate({})["cameraScene"] == "Worship cams" and mixer.validate({})["mixer"] == {"device": ""}
          and mixer.validate({})["follow"] == follow.settings() and mixer.validate({})["model"]["use"] is False and mixer.validate({})["model"]["address"] == "",
          "an empty file is the defaults: no mixer named, the camera scene Worship cams, no model")
    wrong = [("a list", []), ("model address elsewhere", {"model": {"address": "http://example.com:8000"}}), ("unknown field", {"cameraScen": "x"}),
             ("scene not text", {"cameraScene": 5}), ("empty scene", {"cameraScene": ""}), ("channel 0", {"channels": [{"usb": 0, "name": "a"}]}),
             ("a channel twice", {"channels": [{"usb": 1, "name": "a"}, {"usb": 1, "name": "b"}]}), ("name too long", {"channels": [{"usb": 1, "name": "x" * 25}]}),
             ("version 2", {"schemaVersion": 2}), ("timeout too long", {"model": {"timeoutSeconds": 60}}), ("device not text", {"mixer": {"device": 5}}),
             ("cameras a list", {"cameras": ["Wide"]}), ("use without a model", {"model": {"use": "yes"}}),
             ("stand-ins a list", {"standIns": ["Wide"]}), ("a camera its own stand-in", {"standIns": {"Wide": "Wide"}}), ("an empty stand-in", {"standIns": {"Wide": ""}})]
    told = {}
    for label, data in wrong:
        try:
            mixer.validate(data)
        except mixer.MixerError as error:
            told[label] = str(error)
    check(sorted(told) == sorted(label for label, _ in wrong) and all(text.startswith("mixer") for text in told.values()),
          f"a file with a wrong value is refused with a sentence that names it ({[label for label, _ in wrong if label not in told]})")
    check("this computer" in told.get("model address elsewhere", ""), "and a model address on another computer is refused in those words")
    path = Path(tmp) / "saved.json"
    mixer.save(path, mixer.validate({"channels": [{"usb": 2, "name": "Keys L", "where": "left", "camera": "Keys"}]}))
    check(mixer.load(path)["channels"] == [{"usb": 2, "name": "Keys L", "where": "left", "camera": "Keys"}] and mixer.load(Path(tmp) / "none.json") == mixer.validate({}),
          "a saved file reads back the same, and no file reads as the defaults")
    path.write_text("{not json", encoding="utf-8")
    try:
        mixer.load(path)
        raised = False
    except mixer.MixerError:
        raised = True
    check(raised and path.read_text(encoding="utf-8") == "{not json", "a file that is not JSON is refused and left as it is")

    # ---- the model key ----
    key_file = Path(tmp) / "key.txt"
    key_file.write_text(MODEL_KEY + "\n", encoding="utf-8")
    nested = Path(tmp) / "settings.json"
    nested.write_text(json.dumps({"auth": {"api_key": MODEL_KEY}}), encoding="utf-8")
    check(mixer.read_key({"keyFile": str(key_file), "keyField": ""}) == MODEL_KEY and mixer.read_key({"keyFile": str(nested), "keyField": "auth.api_key"}) == MODEL_KEY,
          "the model key is read from the file the streamer names: the whole file, or one field of a JSON file")
    check(mixer.read_key({"keyFile": "", "keyField": ""}) == "" and mixer.read_key({"keyFile": str(Path(tmp) / "no-such"), "keyField": ""}) is None
          and mixer.read_key({"keyFile": str(nested), "keyField": "auth.missing"}) is None, "no key file is no key, and a key file that cannot be read is said to be so")

    # ---- the capture: channel count and levels from the WAV stream ffmpeg sends ----
    stream = wav(5, [32767, 16384, 0, 3277, 32767])
    for size in (1, 7, 4096, len(stream)):
        chunks = [stream[n:n + size] for n in range(0, len(stream), size)]
        got = list(mixer.wav_levels(chunks))
        ok = len(got) == 4 and all(len(rms) == 5 and len(peak) == 5 for rms, peak in got) and [round(v) for v in got[0][0]] == [0, -6, -120, -20, 0] and [round(v) for v in got[0][1]] == [0, -6, -120, -20, 0]
        check(ok, f"a WAV stream read {size} bytes at a time gives a level and a peak, in dB, for each of its five channels every 50 ms ({got[0] if got else None})")
    check([len(rms) for rms, _ in mixer.wav_levels([wav(24, [100] * 24, extra_chunk=False)])][:1] == [24], "the channel count is the one the stream's header gives: 24 for a 24-channel mixer")
    for label, junk in (("not a WAV stream", [b"ffmpeg: no such device\n" * 10]), ("8-bit samples", [wav(2, [1, 1]).replace(struct.pack("<HH", 4, 16), struct.pack("<HH", 2, 8), 1)]), ("nothing", [])):
        try:
            got = list(mixer.wav_levels(junk))
        except ValueError:
            got = "refused"
        check(got in ("refused", []), f"{label} gives no levels and does not crash")
    check(mixer.capture_command("ffmpeg", "My mixer", "darwin")[:1] == ["ffmpeg"] and ":My mixer" in mixer.capture_command("ffmpeg", "My mixer", "darwin")
          and "-ac" not in mixer.capture_command("ffmpeg", "My mixer", "darwin") and mixer.capture_command("ffmpeg", "My mixer", "linux") is None,
          "ffmpeg is asked for the named device with no channel count of its own, so the channels are the mixer's; on a system this is not written for, it is not run")

    # ---- the only requests ----
    check(mixer.REQUESTS == {"GetSceneItemList", "SetSceneItemEnabled", "GetSourceScreenshot"}, "the tool allows camera state, camera switching and screenshots")
    try:
        kit_remote.Obs(1, "", allowed=mixer.REQUESTS).call("SetCurrentProgramScene", {"sceneName": "Host"})
        refusal = False
    except ValueError:
        refusal = True
    check(refusal, "and the OBS client it is given refuses any other before a connection is made")


def page_and_file_checks(tmp):
    """Start-up, pairing, the channels, saving, and following off."""
    obs = Obs()
    tool = Tool(tmp, "first", obs.port)
    check(tool.started and tool.host == "127.0.0.1" and "Following is off" in tool.output,
          "it starts, prints the page's address on this computer, and says following is off")
    check(PASSWORD not in tool.output, "what it prints holds no OBS password")
    status, _, text = tool.ask("GET", "/obs/pages/mixer.html", token=False)
    check(status == 200 and "<title>Mixer channels</title>" in text and tool.answered["X-Frame-Options"] == "DENY", "it serves the page")
    check([tool.ask("GET", path, token=False)[0] for path in ("/kit.config.js", "/obs/pages/fonts/HankenGrotesk.woff2")] == [200, 200], "with the kit's switches and font")
    check([tool.ask("GET", path)[0] for path in ("/obs/pages/media/connection.js", "/obs/pages/media/mixer.json", "/obs/pages/remote.html", "/tools/mixer.py", "/obs/pages/../../tools/mixer.py")] == [404] * 5,
          "and nothing else: no file from obs/pages/media, no other page, no tool")
    check(tool.ask("GET", "/", token=False)[0] == 302 and tool.answered["Location"] == "/obs/pages/mixer.html", "the bare address goes to the page")
    check([tool.ask(method, path, body, token=token)[0] for method, path, body in (("GET", "/api/mixer", None), ("POST", "/api/mixer", {"follow": {"on": True}}), ("GET", "/api/mixer/levels", None))
           for token in (False, "wrong-token-000000000000")] == [401] * 6 and obs.changes() == [],
          "every call needs the pairing token: without it, or with a wrong one, nothing is answered and OBS is sent nothing")
    saved = json.loads(tool.token_file.read_text(encoding="utf-8"))
    check(saved["token"] == tool.token and stat.S_IMODE(tool.token_file.stat().st_mode) == 0o600, "the token is the phone remote's, kept in the same file, which only this user can read")

    view = tool.view()
    check(view["capture"] == {"state": "listening", "device": "", "count": 6} and [c["usb"] for c in view["channels"]] == [1, 2, 3, 4, 5, 6]
          and all(c == {"usb": c["usb"], "name": "", "where": "", "camera": ""} for c in view["channels"]),
          f"the page is given one channel for each the mixer sends, numbered from 1, and no other ({view.get('capture')})")
    check(view["obs"] == {"state": "connected", "scene": SCENE} and view["cameras"] == [{"name": name, "shows": "", "on": False, "standIn": "", "dark": False} for name in CAMERAS],
          f"and the cameras: the items of the camera scene, in the order OBS draws them ({view.get('cameras')})")
    check(view["follow"]["on"] is False and view["follow"]["showing"] == "" and {k: view["follow"][k] for k in follow.DEFAULTS} == follow.settings(), "following is off, with the default settings")
    check(view["model"] == {"set": False, "name": "", "use": False, "timeoutSeconds": 1.5, "instruction": mixer.INSTRUCTION}, f"no model is set ({view.get('model')})")
    tool.levels(usb2=-20.4, usb5=-3)
    status, messages, headers = tool.stream(count=4)
    last = messages[-1] if messages else {}
    check(status == 200 and headers["Content-Type"] == "text/event-stream" and last.get("l") == [-120, -20, -120, -120, -3, -120] and len(last.get("p", [])) == 6
          and last.get("capture") == "listening" and last.get("on") is False,
          f"the level stream sends each channel's level and held peak, in whole dB ({last})")
    tool.levels(count=8, usb8=-10)
    check(until(lambda: tool.view()["capture"]["count"] == 8) and len(tool.view()["channels"]) == 8, "when the mixer sends eight channels, the page is given eight")
    tool.levels(usb2=-20)

    # ---- saving ----
    status, answer, _ = tool.post(channel={"usb": 2, "name": "Keys L", "where": "left, at the keys", "camera": "Keys"})
    check(status == 200 and answer["channels"][1] == {"usb": 2, "name": "Keys L", "where": "left, at the keys", "camera": "Keys"}, "a channel's name, who or where line and camera are saved")
    tool.post(channel={"usb": 4, "name": "Guitar", "where": "right", "camera": "Desk"})
    tool.post(channel={"usb": 1, "name": "Vocal", "where": "", "camera": "Wide"})
    status, answer, _ = tool.post(camera={"name": "Keys", "shows": "close on the keys"})
    check(status == 200 and answer["cameras"][1] == {"name": "Keys", "shows": "close on the keys", "on": False, "standIn": "", "dark": False}, "a camera's what-it-shows line is saved")
    quick = {"thresholdDb": -40, "settleSeconds": 0.1, "recentSeconds": 0.4, "holdSeconds": 0.3, "rest": "Wide"}
    status, answer, _ = tool.post(follow=quick)
    check(status == 200 and {k: answer["follow"][k] for k in quick} == quick and answer["follow"]["on"] is False, "the five follow settings are saved, and saving them does not switch following on")
    on_disk = json.loads(tool.file.read_text(encoding="utf-8"))
    check(on_disk["channels"] == [{"usb": 1, "name": "Vocal", "where": "", "camera": "Wide"}, {"usb": 2, "name": "Keys L", "where": "left, at the keys", "camera": "Keys"}, {"usb": 4, "name": "Guitar", "where": "right", "camera": "Desk"}]
          and on_disk["cameras"] == {"Keys": "close on the keys"} and on_disk["follow"] == dict(quick, auto=True) and "on" not in on_disk["follow"] and mixer.validate(on_disk) == on_disk,
          "all of it is in the streamer's file, which holds only the channels that were given something, and never whether following is on")
    # A page sends only the field that was edited, so an edit on one device does not put back what another device changed.
    guitar = lambda: next(c for c in json.loads(tool.file.read_text(encoding="utf-8"))["channels"] if c["usb"] == 4)
    status, answer, _ = tool.post(channel={"usb": 4, "where": "right, seated"})
    check(status == 200 and answer["channels"][3] == guitar() == {"usb": 4, "name": "Guitar", "where": "right, seated", "camera": "Desk"}, "a channel change that holds only the who or where line leaves the name and the camera as they were")
    tool.post(channel={"usb": 4, "camera": "Wide"})
    tool.post(channel={"usb": 4, "name": "Gtr"})
    check(guitar() == {"usb": 4, "name": "Gtr", "where": "right, seated", "camera": "Wide"}, f"and so does one that holds only the camera, or only the name ({guitar()})")
    tool.post(channel={"usb": 4, "name": "Guitar", "where": "right", "camera": "Desk"})
    before = tool.file.read_text(encoding="utf-8")
    refusals = [tool.post(channel={"usb": 2, "name": "x", "where": "", "camera": "Balcony"}), tool.post(channel={"usb": 0, "name": "x", "where": "", "camera": ""}),
                tool.post(channel={"usb": 2, "name": "x" * 25, "where": "", "camera": ""}), tool.post(channel={"usb": 99, "name": "x", "where": "", "camera": ""}),
                tool.post(camera={"name": "Balcony", "shows": "x"}), tool.post(follow={"thresholdDb": 5}), tool.post(follow={"rest": "Balcony"}), tool.post(follow={"on": "yes"}),
                tool.post(model={"use": True}), tool.post(model={"address": "http://example.com"}), tool.post(mixer={"device": "x"}), tool.post(cameraScene="Host"), tool.post(),
                tool.ask("POST", "/api/mixer", b"{not json"), tool.ask("POST", "/api/mixer", b"[" * 3000), tool.ask("POST", "/api/mixer", b" " * 9000)]
    check([r[0] for r in refusals] == [400] * len(refusals) and all(isinstance(r[1], dict) and r[1].get("error") for r in refusals) and tool.file.read_text(encoding="utf-8") == before,
          f"a camera OBS does not have, a channel the mixer does not send, a value out of range, a model switched on with none set, and any setting the page does not own are refused, and the file stays as it was ({[r[0] for r in refusals]})")
    check([tool.ask(method, path)[0] for method, path in (("PUT", "/api/mixer"), ("POST", "/api/mixer/levels"), ("GET", "/api/state"), ("POST", "/api/press"), ("DELETE", "/api/mixer"))] == [405, 405, 404, 404, 501],
          "it has no other call: none of the phone remote's")

    # ---- following off: OBS is untouched ----
    tool.levels(usb1=-10, usb2=-10, usb4=-10)
    still = obs.dump()
    time.sleep(1.2)
    check(obs.changes() == [] and obs.dump() == still and {kind for kind, _ in obs.requests} == {"GetSceneItemList"} and all(data == {"sceneName": SCENE} for _, data in obs.requests),
          f"with following off and three inputs playing, OBS is sent no change: only the question of which cameras the scene holds ({sorted({kind for kind, _ in obs.requests})})")
    status, answer, _ = tool.post(follow={"on": False})
    check(status == 200 and answer["follow"]["on"] is False and obs.changes() == [], "switching it off when it is off sends OBS nothing")

    # ---- following on ----
    tool.levels(usb2=-10)
    time.sleep(0.8)   # the other two stopped longer ago than the recent window, so only Keys has anyone playing
    status, answer, _ = tool.post(follow={"on": True})
    check(status == 200 and answer["follow"]["on"] is True, "following is switched on from the page")
    check(until(lambda: obs.on() == ["Keys"]), f"the camera of the input that is playing is shown and no other ({obs.on()})")
    check(tool.printed("Keys") >= 1, "and the terminal says which camera")
    check(until(lambda: tool.view()["follow"]["showing"] == "Keys") and [c["on"] for c in tool.view()["cameras"]] == [False, True, False] and "random" in tool.view()["follow"]["why"],
          "the page is told the camera on screen and why")
    tool.levels(usb2=-10, usb4=-10)
    check(until(lambda: obs.on() == ["Desk"]), f"when a second input plays, the cut goes to its camera, the only other one with someone playing ({obs.on()})")
    ids = {item["source"]: item["id"] for item in obs.cameras[SCENE]}
    until(lambda: len(obs.changes()) >= 5)
    sets = [(d["sceneItemId"], d["sceneItemEnabled"]) for d in obs.changes()]
    sets = sets[:len(sets) - (len(sets) - 1) % 2]   # a cut that is half made is left out
    # The input was playing before following was switched on, so its camera comes first and the rest camera is not shown. Each cut after that is the new camera on, then the old one off.
    check(len(sets) >= 5 and sets[:5] == [(ids["Keys"], True), (ids["Desk"], True), (ids["Keys"], False), (ids["Keys"], True), (ids["Desk"], False)]
          and all(sets[n][1] is True and sets[n + 1] == (sets[n - 2 if n > 1 else 0][0], False) for n in range(1, len(sets), 2)),
          f"at each cut the new camera is switched on before the old one is switched off, and an item that is already as it should be is sent nothing ({sets[:7]})")
    tool.levels()
    check(until(lambda: obs.on() == ["Wide"]), f"when nobody plays for the recent window, the rest camera is shown ({obs.on()})")
    tool.post(follow={"rest": ""})
    tool.levels(usb4=-10)
    until(lambda: obs.on() == ["Desk"])
    tool.levels()
    check(until(lambda: obs.on() == []), "with no rest camera set, nobody playing hides every camera")
    tool.post(follow={"rest": "Wide"})
    tool.levels(usb1=-10, usb2=-10, usb4=-10)
    shown = set()
    until(lambda: shown.update(obs.on()) or shown >= set(CAMERAS), wait=12)
    check(shown >= set(CAMERAS), f"with all three playing, the random pick gets to every camera ({sorted(shown)})")
    counts = []
    for n in range(40):
        counts.append(len(obs.on()))
        time.sleep(0.02)
    check(set(counts) <= {1, 2} and counts.count(1) > 30, "one camera is on at a time, but for the moment of a cut")
    scene_requests = {"GetSceneItemList", "SetSceneItemEnabled"}
    check(scene_requests <= {kind for kind, _ in obs.requests} and all(
        (kind in scene_requests and data.get("sceneName") == SCENE)
        or (kind == "GetSourceScreenshot" and data.get("sourceName") in CAMERAS)
        for kind, data in obs.requests
    ), "OBS receives only camera scene reads and cuts, and screenshots of that scene's sources")

    # ---- switching off leaves the camera on screen up ----
    until(lambda: len(obs.on()) == 1)
    status, answer, _ = tool.post(follow={"on": False})
    # Three inputs are playing, so a cut may land just before the switch: the camera kept is the one
    # following showed last, as the answer says, and not one read a moment earlier.
    kept = answer["follow"]["showing"] if status == 200 else None
    check(status == 200 and answer["follow"]["on"] is False and kept in CAMERAS and obs.on() == [kept],
          f"switching following off leaves the camera on screen up, and only that one ({kept} -> {obs.on()})")
    count = len(obs.changes())
    time.sleep(0.8)
    check(len(obs.changes()) == count and obs.on() == [kept], "and with it off again, three inputs playing change nothing")

    # ---- off at every start ----
    tool.post(follow={"on": True})
    until(lambda: len(obs.on()) == 1)
    code = tool.stop(signal.SIGTERM)
    check(code == 0 and len(obs.on()) == 1, f"stopped while following, it leaves one camera up on its way out (exit {code}, {obs.on()})")
    count = len(obs.changes())
    tool.start()
    time.sleep(0.8)
    view = tool.view()
    check(view["follow"]["on"] is False and len(obs.changes()) == count and {k: view["follow"][k] for k in quick} == quick and view["channels"][1]["name"] == "Keys L"
          and view["cameras"][1]["shows"] == "close on the keys",
          "started again, following is off and OBS is left alone, and the names, lines, camera picks and settings are as they were saved")

    # ---- it stops when the program that started it goes away ----
    tool.process.stdin.close()
    check(until(lambda: tool.process.poll() is not None, wait=6) and closed(tool.port), "when its standard input closes, as when the test that started it dies, it stops by itself")
    check(tool.stop() == 0, f"and leaves cleanly (exit {tool.process.returncode})")

    # ---- every way of stopping it is a clean exit ----
    # Python aborts on its way out (exit -6, and a crash report on macOS) if a thread it left running
    # still holds the lock of standard input or output. The thread that waits for standard input to
    # close reads the descriptor itself for that reason. Each stop here is made while following is on,
    # a page is reading the levels and the terminal is being written to.
    for how, label in ((signal.SIGTERM, "terminated"), (signal.SIGINT, "interrupted with Control + C"), ("stdin", "left by the program that started it")):
        tool.start()
        tool.levels(usb1=-10, usb2=-10, usb4=-10)
        tool.post(follow={"on": True})
        reader = threading.Thread(target=tool.stream, kwargs={"count": 10 ** 6, "wait": 3.0}, daemon=True)
        reader.start()
        until(lambda: len(obs.on()) == 1)
        if how == "stdin":
            tool.process.stdin.close()
            until(lambda: tool.process.poll() is not None, wait=8)
        code = tool.stop(None if how == "stdin" else how)
        reader.join(timeout=5)
        check(code == 0 and len(obs.on()) == 1 and "Traceback" not in "".join(tool.lines) and "Fatal Python error" not in "".join(tool.lines),
              f"{label} while following, it leaves one camera up and exits cleanly (exit {code}, {obs.on()})")
    for how in ("stdin", signal.SIGINT):
        stand_in = subprocess.Popen([sys.executable, str(ROOT / "tools/fake_obs.py"), "--exit-with-stdin"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            stand_in.stdout.readline()
            stand_in.stdin.close() if how == "stdin" else stand_in.send_signal(how)
            code = stand_in.wait(timeout=8)
        finally:
            if stand_in.poll() is None:
                stand_in.kill()
                stand_in.wait()
            rest = stand_in.stdout.read()
            stand_in.stdout.close()
        check(code == 0 and "Fatal Python error" not in rest, f"the stand-in OBS run as a program exits cleanly when {'its standard input closes' if how == 'stdin' else 'interrupted'} (exit {code})")

    # ---- OBS has a camera on already ----
    showing = Obs(enabled=["Desk"])
    second = Tool(tmp, "second", showing.port, settings={"follow": quick, "channels": [{"usb": 2, "name": "Keys", "where": "", "camera": "Keys"}]})
    time.sleep(0.5)
    check(showing.on() == ["Desk"] and showing.changes() == [], "a camera someone switched on in OBS is left on while following is off")
    second.levels(usb2=-10)
    second.post(follow={"on": True})
    check(until(lambda: showing.on() == ["Keys"]), "and when following is switched on, it is hidden as the first camera is shown")
    second.stop()
    showing.stop()

    # ---- OBS has more than one camera on already, as it does when cameras have just been added to the scene ----
    for name, start, rest, want in (("three-on", CAMERAS, "", []), ("two-on", ["Wide", "Keys"], "", []), ("three-on-rest", CAMERAS, "Desk", ["Desk"])):
        several = Obs(enabled=start)
        third = Tool(tmp, name, several.port, settings={"follow": dict(quick, rest=rest)})
        third.levels()
        status, answer, _ = third.post(follow={"on": True})
        check(status == 200 and until(lambda: several.on() == want),
              f"with {len(start)} cameras on in OBS, nobody playing and {'the rest camera ' + rest if rest else 'no rest camera'}, switching following on leaves {want or 'no camera'} on ({several.on()})")
        check(answer["follow"]["showing"] == "" and until(lambda: third.view()["follow"]["showing"] == (want[0] if want else "")) and "Nobody is playing" in third.view()["follow"]["why"],
              f"and the page says what is showing and why ({third.view()['follow']})")
        third.stop()
        several.stop()
    obs.stop()


def model_checks(tmp):
    """The model: asked, obeyed, timed out, and naming a camera that is not there."""
    obs = Obs()
    model = Model()
    key_file = Path(tmp) / "model-key.txt"
    key_file.write_text(MODEL_KEY + "\n", encoding="utf-8")
    quick = {"thresholdDb": -40, "settleSeconds": 0.1, "recentSeconds": 0.4, "holdSeconds": 0.3, "rest": ""}
    settings = {"follow": quick, "cameras": {"Wide": "the whole room", "Keys": "close on the keys"},
                "channels": [{"usb": 1, "name": "Vocal", "where": "centre", "camera": "Wide"}, {"usb": 2, "name": "Keys L", "where": "left", "camera": "Keys"},
                             {"usb": 3, "name": "Keys R", "where": "left", "camera": "Keys"}, {"usb": 4, "name": "Guitar", "where": "right", "camera": "Desk"}],
                "model": {"address": model.address, "name": "test-model", "keyFile": str(key_file), "use": False, "timeoutSeconds": 2, "instruction": "Stay wide during prayer.", "extra": {"seed": 47}}}
    tool = Tool(tmp, "model", obs.port, settings=settings)
    view = tool.view()
    check(view["model"] == {"set": True, "name": "test-model", "use": False, "timeoutSeconds": 2, "instruction": "Stay wide during prayer."}
          and MODEL_KEY not in json.dumps(view) and "model-key.txt" not in json.dumps(view) and model.address not in json.dumps(view),
          "the page is told a model is set and its name, and not its address, its key or where the key is kept")
    tool.levels(usb2=-10, usb3=-12)
    tool.post(follow={"on": True})
    check(until(lambda: obs.on() == ["Keys"]) and model.requests == [], "with the model set and not switched on, the pick is the random one and the model is not asked")
    tool.post(follow={"on": False})

    status, answer, _ = tool.post(model={"use": True, "timeoutSeconds": 1.5, "instruction": "Prefer the wide shot."})
    check(status == 200 and answer["model"]["use"] is True and json.loads(tool.file.read_text(encoding="utf-8"))["model"]["instruction"] == "Prefer the wide shot."
          and json.loads(tool.file.read_text(encoding="utf-8"))["model"]["address"] == model.address,
          "the page switches the model on and saves its wait and its instruction, and the address in the file stays")
    tool.post(follow={"on": True})
    check(until(lambda: obs.on() == ["Wide"]), f"the model answers cut to a camera nobody is playing at, and that camera is shown ({obs.on()})")
    check(until(lambda: "The model chose it: test" in "".join(tool.lines), wait=2), "and the terminal says the model chose it, with its reason")
    first = model.requests[0] if model.requests else {"body": {"messages": [{"content": ""}, {"content": "{}\n"}]}}
    told = json.loads(first["body"]["messages"][1]["content"].split("\n")[0])
    check(first.get("path") == "/v1/chat/completions" and first.get("authorization") == "Bearer " + MODEL_KEY and first["body"].get("model") == "test-model" and first["body"].get("seed") == 47,
          "the model is asked at /v1/chat/completions on this computer, with the key from the file, the model's name and the file's extra fields")
    check("Prefer the wide shot." in first["body"]["messages"][0]["content"] and told.get("suggested") in ("Keys", "stay")
          and [c["camera"] for c in told.get("cameras", [])] == CAMERAS and told["cameras"][0]["shows"] == "the whole room" and told["cameras"][1]["someone_active_there"] is True
          and {"input": "Keys", "where": "left", "camera": "Keys", "playing": True} .items() <= next((i for i in told.get("inputs", []) if i["input"] == "Keys"), {}).items(),
          f"it is sent the streamer's instruction, the inputs, the cameras, and the random suggestion ({told})")

    # ---- stay ----
    model.answer = '{"cut": false, "camera": "Keys", "why": "still good"}'
    time.sleep(0.5)
    count, asked = len(obs.changes()), len(model.requests)
    time.sleep(1.2)
    check(len(obs.changes()) == count and obs.on() == ["Wide"] and len(model.requests) > asked and "stay" in tool.view()["follow"]["why"],
          "when the model says stay, the camera stays, and the model is asked again after the minimum time")
    rate = len(model.requests) - asked
    check(rate <= 6, f"the model is asked at most once each minimum time, not on every reading ({rate} times in 1.2 s with a 0.3 s minimum)")

    # ---- a camera that does not exist ----
    model.answer = '{"cut": true, "camera": "Balcony", "why": "better angle"}'
    time.sleep(0.5)
    count = len(obs.changes())
    time.sleep(0.8)
    check(len(obs.changes()) == count and obs.on() == ["Wide"] and "not one of the cameras" in tool.view()["follow"]["why"], "when the model names a camera that does not exist, the camera stays and the page says why")

    # ---- an answer that cannot be read, and no answer in time ----
    model.answer = "I think the keys look nice."
    check(until(lambda: obs.on() == ["Keys"]), "an answer with no JSON in it is no answer: the random pick goes ahead")
    tool.post(follow={"on": False})
    obs.hide()   # switching off leaves Keys up; hide it so the next pick is seen
    model.answer, model.delay = '{"cut": true, "camera": "Desk"}', 3.0
    tool.post(model={"timeoutSeconds": 0.3})
    began = time.time()
    tool.post(follow={"on": True})
    took = until(lambda: obs.on() == ["Keys"], wait=2.5) and time.time() - began
    check(took and took < 2.5 and "did not answer in time" in tool.view()["follow"]["why"], f"when the model has not answered within the set time, the random pick goes ahead ({took and round(took, 2)} s, with the model taking 3 s)")
    time.sleep(3.3)
    check("Desk" not in obs.on(), "and the answer that comes late is not used")
    model.delay = 0.0

    # ---- switched off while the model is thinking ----
    model.delay, model.answer = 0.6, '{"cut": true, "camera": "Desk"}'
    tool.post(model={"timeoutSeconds": 2})
    time.sleep(0.4)
    left = obs.on()
    tool.post(follow={"on": False})
    time.sleep(1.0)
    check("Desk" not in obs.on() and obs.on() == left, f"an answer that comes after following was switched off is not used: the camera left up stays ({left} -> {obs.on()})")
    model.delay = 0.0

    # ---- the model server is not running ----
    model.stop()
    tool.post(follow={"on": True})
    check(until(lambda: obs.on() == ["Keys"]), "with the model server not running, the random pick goes ahead")
    check({kind for kind, _ in obs.requests} <= set(mixer.REQUESTS), "and through all of it OBS was sent only the two requests")
    tool.stop()
    obs.stop()

    # ---- more than one camera is on when following is switched on ----
    # Run in this program and stepped by hand, so the input is playing before the first look.
    stacked = Obs(enabled=CAMERAS)
    stays = Model(answer='{"cut": false, "camera": "Keys", "why": "still good"}')
    settings["model"].update(address=stays.address, use=True)
    client = kit_remote.Obs(stacked.port, PASSWORD, allowed=mixer.REQUESTS)
    try:
        stack = mixer.Mixer(Path(tmp) / "stacked.json", mixer.validate(dict(settings, follow=dict(quick, settleSeconds=0))), client, None, tell=lambda text: None)
        stack.switch(True)
        loud = [-120, -10, -120, -120]
        stack._heard(loud, loud)
        stack.step()
        check(stack.model_set() and stacked.on() == ["Keys"] and stays.requests == [] and stack.view()["follow"]["showing"] == "Keys",
              f"with three cameras on in OBS, the first cut is made without asking the model: a stay would leave three on ({stacked.on()}, asked {len(stays.requests)} times)")
        stack._heard(loud, loud)
        stack.state["cutAt"] = None
        stack.step()
        check(len(stays.requests) == 1 and stacked.on() == ["Keys"], "and once one camera is on, the model is asked again")
    finally:
        client.close()
        stays.stop()
        stacked.stop()

    # ---- a key file that cannot be read ----
    again = Obs()
    other = Model()
    settings["model"].update(address=other.address, keyFile=str(Path(tmp) / "no-such-key.txt"), use=True)
    keyless = Tool(tmp, "keyless", again.port, settings=settings)
    check(keyless.started and "key" in keyless.output and "no-such-key" not in keyless.output and keyless.view()["model"]["set"] is False,
          "a key file that cannot be read is said at start, the model is not used, and the tool runs")
    keyless.levels(usb2=-10)
    keyless.post(follow={"on": True})
    check(until(lambda: again.on() == ["Keys"]) and other.requests == [], "and the pick is the random one")
    keyless.stop()
    other.stop()
    again.stop()


def trouble_checks(tmp):
    """No ffmpeg, no mixer, no OBS, no camera scene, and a file that is not valid."""
    obs = Obs()
    empty = Path(tmp) / "empty-path"
    empty.mkdir()
    no_ffmpeg = dict(os.environ, PATH=str(empty))
    named = {"mixer": {"device": "Test mixer 47"}}

    unnamed = Tool(tmp, "unnamed", obs.port, feed=False, env=no_ffmpeg)
    view = unnamed.view()
    check(unnamed.started and view["capture"] == {"state": "no-device", "device": "", "count": 0} and view["channels"] == [] and "No mixer is named" in unnamed.output,
          f"with no mixer named, it runs, says so, and shows no channels ({view.get('capture')})")
    unnamed.stop()

    wide = Tool(tmp, "lan", obs.port, "--lan")
    check(wide.started and wide.host == "127.0.0.1" and "same Wi-Fi" in wide.output and wide.view()["capture"]["state"] == "listening" and wide.ask("GET", "/api/mixer", token=False)[0] == 401,
          "with --lan it says a phone on the same Wi-Fi can open it, and still answers only with the token")
    wide.stop()

    missing = Tool(tmp, "no-ffmpeg", obs.port, feed=False, env=no_ffmpeg, settings=named)
    view = missing.view()
    want = "no-ffmpeg" if sys.platform == "darwin" else "unsupported"
    check(missing.started and view["capture"] == {"state": want, "device": "Test mixer 47", "count": 0} and view["channels"] == [] and view["obs"]["state"] == "connected",
          f"without ffmpeg it runs and the page is told so, with no channels invented ({view.get('capture')})")
    check(missing.stream(count=1)[1][:1] == [{"l": [], "p": [], "capture": want, "on": False, "showing": "", "why": "", "revision": view["revision"]}], "and the level stream says the same")
    check(missing.post(follow={"on": True})[0] == 200 and missing.process.poll() is None and obs.changes() == [], "following can be switched on then, and nothing crashes or changes")
    missing.stop()

    if sys.platform == "darwin":
        # A made-up ffmpeg on the path: one that fails as ffmpeg does when the device is not there, and one that sends four channels.
        fails, sends = Path(tmp) / "bin-fails", Path(tmp) / "bin-sends"
        for folder, body in ((fails, 'import sys\nsys.stderr.write("Audio device not found\\n")\nsys.exit(1)\n'),
                             (sends, "import sys, time\n"
                                     f"sys.path.insert(0, {str(ROOT / 'tools')!r})\n"
                                     "import test_mixer as w\n"
                                     f"open({str(Path(tmp) / 'ffmpeg-args.json')!r}, 'w').write(__import__('json').dumps(sys.argv[1:]))\n"
                                     "data = w.wav(4, [32767, 3277, 0, 16384], seconds=30)\n"
                                     "out = sys.stdout.buffer\n"
                                     "for n in range(0, len(data), 6400):\n"
                                     "    out.write(data[n:n + 6400]); out.flush(); time.sleep(0.05)\n")):
            folder.mkdir()
            program = folder / "ffmpeg"
            program.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
            program.chmod(0o755)
        absent = Tool(tmp, "no-mixer", obs.port, feed=False, env=dict(os.environ, PATH=str(fails)), settings=named)
        check(until(lambda: absent.view()["capture"]["state"] == "no-mixer") and absent.view()["channels"] == [] and absent.process.poll() is None,
              f"when ffmpeg cannot open the mixer, it runs and the page is told the mixer was not found ({absent.view().get('capture')})")
        absent.stop()
        present = Tool(tmp, "wav", obs.port, feed=False, env=dict(os.environ, PATH=str(sends)), settings=named)
        heard = until(lambda: present.view()["capture"] == {"state": "listening", "device": "Test mixer 47", "count": 4})
        levels = (present.stream(count=3)[1] or [{}])[-1]
        check(heard and levels.get("l") == [0, -20, -120, -6] and levels.get("p") == [0, -20, -120, -6], f"with ffmpeg sending four channels, the page is given four, with their levels ({present.view().get('capture')}, {levels})")
        args = json.loads((Path(tmp) / "ffmpeg-args.json").read_text(encoding="utf-8")) if (Path(tmp) / "ffmpeg-args.json").is_file() else []
        check(":Test mixer 47" in args and "avfoundation" in args and "-ac" not in args and not any("4455" in a or "http" in a for a in args), f"ffmpeg is run on the named device and nothing else ({args})")
        present.stop()
        check(until(lambda: not subprocess.run(["pgrep", "-f", str(sends / "ffmpeg")], capture_output=True).stdout.strip(), wait=5), "and when the tool stops, the ffmpeg it started stops too")
    else:
        print("ok    (the ffmpeg checks are for macOS, where the capture is written; skipped here)")

    # ---- the feed says the mixer went away ----
    feed = Tool(tmp, "unplugged", obs.port)
    feed.levels(usb1=-10)
    until(lambda: feed.view()["capture"]["count"] == 6)
    feed.levels(state="no-mixer")
    check(until(lambda: feed.view()["capture"]["state"] == "no-mixer") and feed.view()["capture"]["count"] == 6 and (feed.stream(count=2)[1] or [{}])[-1].get("l") == [-120] * 6,
          "when the mixer goes away mid-show, the page is told, the channels stay on the page, and every level reads silent")
    feed.stop()
    obs.stop()

    # ---- OBS ----
    closed_port = socket.socket()
    closed_port.bind(("127.0.0.1", 0))
    port = closed_port.getsockname()[1]
    closed_port.close()
    down = Tool(tmp, "no-obs", port)
    down.levels(usb1=-10)
    view = down.view()
    check(down.started and view["obs"] == {"state": "down", "scene": SCENE} and view["cameras"] == [] and view["capture"]["state"] == "listening", f"with OBS closed it runs, shows the channels, and says OBS is not answering ({view.get('obs')})")
    status, answer, _ = down.post(follow={"on": True})
    time.sleep(0.6)
    check(status == 200 and down.process.poll() is None and down.view()["follow"]["on"] is True, "following can be switched on with OBS closed, and nothing crashes")
    check(down.post(follow={"on": False})[0] == 200 and down.process.poll() is None, "and off again")
    down.stop()

    # ---- OBS is opened after following was switched on (run in this program and stepped by hand) ----
    for start in (["Keys"], ["Wide", "Keys"]):
        client = kit_remote.Obs(port, PASSWORD, allowed=mixer.REQUESTS)
        late = None
        try:
            waiting = mixer.Mixer(Path(tmp) / "late.json", mixer.validate({}), client, None, tell=lambda text: None)
            waiting.switch(True)
            waiting.step()
            late = Obs(enabled=start, port=port)
            until(lambda: waiting.view()["obs"]["state"] == "connected")   # a page asks for the cameras, and OBS answers now
            waiting.step()
            check(waiting.cameras.state == "connected" and late.on() == [] and waiting.view()["follow"]["showing"] == "",
                  f"when OBS is opened after following was switched on, with {len(start)} camera{'s' if len(start) > 1 else ''} on and nobody playing, every camera is hidden ({late.on()})")
        finally:
            client.close()
            if late:
                late.stop()

    bare = Obs(cameras=None)
    other = Tool(tmp, "no-scene", bare.port)
    view = other.view()
    check(view["obs"] == {"state": "no-scene", "scene": SCENE} and view["cameras"] == [] and "has no scene named Worship cams" in other.output, f"when OBS has no camera scene, the page and the terminal say so ({view.get('obs')})")
    other.stop()
    bare.add_cameras("Band cams", ["Left", "Right"])
    renamed = Tool(tmp, "renamed", bare.port, settings={"cameraScene": "Band cams", "follow": {"settleSeconds": 0, "holdSeconds": 0.2}, "channels": [{"usb": 1, "name": "Vocal", "where": "", "camera": "Right"}]})
    renamed.levels(usb1=-10)
    renamed.post(follow={"on": True})
    check(until(lambda: bare.on("Band cams") == ["Right"]) and all(data["sceneName"] == "Band cams" for name, data in [r for r in bare.requests if r[0] in ("GetSceneItemList", "SetSceneItemEnabled")][-3:]), "the camera scene's name is a setting: with another name in the file, that scene's cameras are the ones switched")
    wrong_password = renamed.connection.read_text(encoding="utf-8").replace(PASSWORD, "not-the-pass-0Kd_wr12")
    renamed.stop()
    refused = Tool(tmp, "password", bare.port)
    refused.stop()
    refused.connection.write_text(wrong_password, encoding="utf-8")
    refused.start()
    check(refused.view()["obs"]["state"] == "password" and "refused the password" in refused.output, "when OBS refuses the password, the page and the terminal say so")
    refused.stop()
    bare.stop()

    # ---- a file that is not valid, and a model address that is not this computer ----
    for name, text, words in (("bad-json", "{not json", "not valid"), ("elsewhere", json.dumps({"model": {"address": "http://192.168.1.20:8000", "name": "m"}}), "this computer")):
        broken = Tool(tmp, name, port, settings=text)
        code = broken.stop()
        check(not broken.started and code == 1 and words in broken.output and broken.file.read_text(encoding="utf-8") == text and "Traceback" not in broken.output,
              f"with a mixer file that is {words}, it does not start, says why in a sentence, and leaves the file as it is")
    no_connection = Tool(tmp, "no-connection", port)
    no_connection.stop()
    no_connection.connection.unlink()
    no_connection.start()
    code = no_connection.stop()
    check(not no_connection.started and code == 1 and "Install Streamer Kit" in no_connection.output and "Traceback" not in no_connection.output, "with no OBS connection file it says to run the installer, as the phone remote does")


def stepped(tmp, name, obs, settings=None):
    """A Mixer in this program, on a clock the test moves, and the OBS client to close after it.
    play(mixer, clock, seconds, *loud) feeds it four channels and steps it every 50 ms."""
    clock, said = [1000.0], []
    client = kit_remote.Obs(obs.port, PASSWORD, allowed=mixer.REQUESTS)
    made = mixer.Mixer(Path(tmp) / f"{name}.json", mixer.validate(settings or {}), client, None, clock=lambda: clock[0], rng=__import__("random").Random(1), tell=said.append)
    return made, client, clock, said


def play(made, clock, seconds, *loud):
    levels = [-10.0 if usb in loud else -120.0 for usb in range(1, 5)]
    for _ in range(int(round(seconds / 0.05))):
        clock[0] += 0.05
        made._heard(levels, levels)
        made.step()


class NoSource:
    """In place of the mixer, for a Mixer that is stopped and never listened."""

    def close(self):
        pass


def switch_on_checks(tmp):
    """Switching following on while someone is already playing: their camera is kept or shown, and the rest camera is not."""
    channels = [{"usb": 1, "name": "Keys", "where": "", "camera": "Keys"}]
    for label, enabled, rest in (("its camera on already", ["Keys"], "Wide"), ("no camera on", [], "Wide"), ("its camera on already and no rest camera", ["Keys"], "")):
        obs = Obs(enabled=enabled)
        made, client, clock, said = stepped(tmp, f"switch-on-{len(started)}", obs, {"follow": {"rest": rest}, "channels": channels})   # the default times: 0.4 s loud, 4 s on a camera
        try:
            until(lambda: made.view()["obs"]["state"] == "connected")
            play(made, clock, 1, 1)          # the input plays for a second with following off
            quiet = obs.changes() == []
            made.switch(True)
            shown = []
            for _ in range(100):             # five seconds, a reading and a look every 50 ms
                play(made, clock, 0.05, 1)
                shown.append(obs.on())
            other = [on for on in shown if on != ["Keys"]]
            sent = [] if enabled else [(obs.cameras[SCENE][1]["id"], True)]
            check(quiet and not other and [(d["sceneItemId"], d["sceneItemEnabled"]) for d in obs.changes()] == sent,
                  f"with an input playing and {label}, switching following on shows its camera from the first look and never the rest camera or none ({other[:3]}, {len(obs.changes())} changes)")
            made.switch(False)
        finally:
            client.close()
            obs.stop()

    # ---- nobody was playing: the rest camera, as before ----
    obs = Obs(enabled=["Keys"])
    made, client, clock, said = stepped(tmp, "switch-on-quiet", obs, {"follow": {"rest": "Wide"}, "channels": channels})
    try:
        until(lambda: made.view()["obs"]["state"] == "connected")
        play(made, clock, 1)
        made.switch(True)
        play(made, clock, 1)
        check(obs.on() == ["Wide"], f"with nobody playing, switching following on shows the rest camera ({obs.on()})")
        made.switch(False)
    finally:
        client.close()
        obs.stop()


def stopping_checks(tmp):
    """Once the program is stopping, following cannot be switched on, so no camera is left on."""
    channels = [{"usb": 1, "name": "Keys", "where": "", "camera": "Keys"}]
    settings = {"follow": {"settleSeconds": 0, "holdSeconds": 0}, "channels": channels}

    # ---- a page's call that is still being answered when the program has stopped ----
    obs = Obs()
    made, client, clock, said = stepped(tmp, "stopped", obs, settings)
    made.source = NoSource()
    try:
        until(lambda: made.view()["obs"]["state"] == "connected")
        made.switch(True)
        play(made, clock, 0.5, 1)
        shown = obs.on()
        made.stop()
        hidden = obs.on()
        made.change({"follow": {"on": True}})
        play(made, clock, 1, 1)   # a step that was under way when the program stopped
        check(shown == ["Keys"] and hidden == ["Keys"] and made.view(look=False)["follow"]["on"] is False and obs.on() == ["Keys"],
              f"after the program has stopped, a call that switches following on is not done, and the camera left up stays ({shown}, then {hidden}, then {obs.on()})")
    finally:
        client.close()
        obs.stop()

    # ---- a call that arrives while stopping is hiding the cameras ----
    obs = Obs()
    made, client, clock, said = stepped(tmp, "stopping", obs, settings)
    made.source = NoSource()
    late = threading.Thread(target=made.switch, args=(True,), daemon=True)
    hide = made.cameras.show

    def slow_hide(name):
        late.start()       # the call comes in now, and waits its turn with OBS
        time.sleep(0.3)
        return hide(name)

    try:
        until(lambda: made.view()["obs"]["state"] == "connected")
        made.switch(True)
        play(made, clock, 0.5, 1)
        made.cameras.show = slow_hide
        made.stop()
        late.join(timeout=5)
        made.cameras.show = hide
        play(made, clock, 1, 1)
        check(late.ident is not None and not late.is_alive() and made.view(look=False)["follow"]["on"] is False and obs.on() == ["Keys"],
              f"a call that switches following on while stopping is not done either ({obs.on()})")
    finally:
        client.close()
        obs.stop()


def exact_name_checks(tmp):
    """OBS names are kept letter for letter, and what OBS shows is looked at again while following is on."""
    saved = mixer.validate({"cameraScene": "Band  cams ", "cameras": {"Keys  cam ": "the keys"}, "channels": [{"usb": 1, "name": " Keys  L ", "where": "", "camera": " Keys  cam"}]})
    check(saved["cameraScene"] == "Band  cams " and saved["cameras"] == {"Keys  cam ": "the keys"} and saved["channels"][0]["camera"] == " Keys  cam" and saved["channels"][0]["name"] == "Keys L",
          "a mixer file keeps the camera scene's name and each camera's name with every space OBS has in it, and still tidies the streamer's own words")

    for cameras, pick in ((["Wide", "Keys cam"], "Keys cam"), (["Wide", "Keys  cam"], "Keys  cam"), (["Wide", "Keys cam "], "Keys cam "), (["Wide", " Keys cam"], " Keys cam")):
        obs = Obs(cameras=cameras)
        made, client, clock, said = stepped(tmp, f"spaces-{len(started)}", obs)
        try:
            made._heard([-120.0] * 4, [-120.0] * 4)
            until(lambda: made.view()["obs"]["state"] == "connected")
            made.change({"channel": {"usb": 1, "name": "Keys", "camera": pick}})
            made.change({"camera": {"name": pick, "shows": "the keyboard player"}})
            made.change({"follow": {"rest": pick}})
            view, on_disk = made.view(), json.loads(made.path.read_text(encoding="utf-8"))
            check(view["channels"][0]["camera"] == pick and on_disk["channels"][0]["camera"] == pick and on_disk["follow"]["rest"] == pick,
                  f"a camera OBS names {pick!r} is saved as the pick under that very name ({view['channels'][0]['camera']!r})")
            check([c["shows"] for c in view["cameras"]] == ["", "the keyboard player"] and on_disk["cameras"] == {pick: "the keyboard player"}, f"and its line for what it shows comes back ({view['cameras']})")
            made.change({"follow": {"rest": ""}})
            made.change({"follow": {"on": True}})
            play(made, clock, 10, 1)
            check(obs.on() == [pick] and made.view()["follow"]["showing"] == pick and any(line.startswith(f"Camera: {pick}.") for line in said), f"and with following on it is shown while its input plays ({obs.on()})")
            made.switch(False)
        finally:
            client.close()
            obs.stop()

    # ---- a camera switched on in OBS by hand while following is on ----
    obs = Obs(cameras=["Wide", "Keys", "Desk"])
    channels = [{"usb": 1, "name": "Keys", "where": "", "camera": "Keys"}, {"usb": 2, "name": "Vocal", "where": "", "camera": "Desk"}]
    made, client, clock, said = stepped(tmp, "by-hand", obs, {"follow": {"settleSeconds": 0, "holdSeconds": 1}, "channels": channels})
    try:
        until(lambda: made.view()["obs"]["state"] == "connected")
        made.switch(True)
        play(made, clock, 0.5, 1)
        first = obs.on()
        obs.cameras[SCENE][0]["enabled"] = True   # the eye beside Wide is clicked in OBS
        play(made, clock, 20, 1)
        check(first == ["Keys"] and obs.on() == ["Keys"] and made.view()["follow"]["showing"] == "Keys",
              f"with following on and Keys playing, a second camera switched on in OBS is hidden again within seconds ({first}, then {obs.on()})")
        sent = len(obs.changes())
        play(made, clock, 20, 1)
        check(len(obs.changes()) == sent and obs.on() == ["Keys"], "and while OBS shows the one camera it should, it is sent no change")
        for item in obs.cameras[SCENE]:
            item["enabled"] = item["source"] == "Wide"   # in OBS, Keys is hidden and Wide shown, by hand
        play(made, clock, 6, 1)
        check(obs.on() == ["Keys"] and made.view()["follow"]["showing"] == "Keys", f"a camera swapped by hand in OBS is seen, and the one whose input is playing is shown again ({obs.on()})")
        for item in obs.cameras[SCENE]:
            item["enabled"] = False                   # every camera hidden by hand
        play(made, clock, 6, 1)
        check(obs.on() == ["Keys"], f"and so is every camera hidden by hand ({obs.on()})")
        asked = len(obs.sent("GetSceneItemList"))
        made.switch(False)
        asked_off = len(obs.sent("GetSceneItemList"))
        obs.cameras[SCENE][0]["enabled"] = True
        play(made, clock, 20, 1)
        check(asked_off - asked <= 1 and len(obs.sent("GetSceneItemList")) == asked_off and sorted(obs.on()) == ["Keys", "Wide"], f"with following off again, OBS is asked nothing and a camera switched on by hand is left on beside the one left up ({obs.on()})")
    finally:
        client.close()
        obs.stop()


def preview_checks(tmp):
    class PreviewObs(Obs):
        def _answer(self, kind, data):
            if kind == "GetSourceScreenshot":
                return 100, {"imageData": "data:image/jpeg;base64,/9j/2Q=="}
            return super()._answer(kind, data)

    obs = PreviewObs(enabled=["Wide"])
    tool = Tool(tmp, "preview", obs.port)
    path = "/api/mixer/preview?source=Screen%20Capture"
    check(tool.ask("GET", path, token=False)[0] == 401 and not obs.sent("GetSourceScreenshot"),
          "preview requests require pairing before OBS is queried")
    status, frame, _ = tool.ask("GET", path)
    check(status == 200 and frame == {"name": "Wide", "image": "data:image/jpeg;base64,/9j/2Q=="}
          and [request["sourceName"] for request in obs.sent("GetSourceScreenshot")] == ["Wide"],
          "the paired preview shows the enabled camera and ignores the requested source name")
    for item in obs.cameras[SCENE]:
        item["enabled"] = False
    check(tool.ask("GET", path)[0] == 204 and len(obs.sent("GetSourceScreenshot")) == 1,
          "with all cameras hidden, preview returns no frame and asks OBS for no screenshot")
    tool.stop()
    obs.stop()


def visibility_checks(tmp):
    class VisibilityObs(Obs):
        def _answer(self, kind, data):
            if kind == "GetSourceScreenshot":
                return 100, {"imageData": "data:image/jpeg;base64," + data["sourceName"]}
            return super()._answer(kind, data)

    obs = VisibilityObs(enabled=["Wide"])
    channels = [{"usb": 1, "name": "Desk", "camera": "Desk"}]
    made, client, clock, _ = stepped(tmp, "visibility", obs, {
        "follow": {"rest": "Wide", "settleSeconds": 0, "recentSeconds": 1},
        "channels": channels,
    })
    visible, looks = {"Keys", "Desk"}, []
    def detect(frames):
        looks.append(sorted(frames))
        return visible.intersection(name for name, image in frames.items() if image.endswith("," + name))
    made.detect_people = detect
    try:
        made.switch(True)
        play(made, clock, 20)
        check(obs.on() == ["Wide"] and not looks and not obs.sent("GetSourceScreenshot"),
              f"with a rest camera set, a quiet moment holds it and takes no snapshots to look for people ({obs.on()}, {len(looks)} looks)")
        made.change({"follow": {"rest": ""}})
        play(made, clock, 0.1)
        first = obs.on()
        check(len(first) == 1 and first[0] in visible and looks, f"with no rest camera set, a shot with someone visible is shown, including hidden sources ({first})")
        play(made, clock, 16)
        play(made, clock, 16)
        check(obs.on() == first, f"and it holds while someone is still visible there, with someone visible in another shot too ({obs.on()})")
        visible.discard(first[0])
        play(made, clock, 6)
        check(len(obs.on()) == 1 and obs.on()[0] in visible, f"once nobody is visible in it, the shot with someone in it is shown ({obs.on()})")
        visible.clear()
        visible.add("Keys")
        play(made, clock, 6)
        play(made, clock, 5, 1)
        check(obs.on() == ["Desk"], "playing audio still takes its mapped shot from a held one")
        visible.clear()
        play(made, clock, 6)
        check(obs.on() == [], "with nobody visible and no rest camera, every camera is hidden")
    finally:
        client.close()
        obs.stop()


def black_checks(tmp):
    """A camera sending only black (Mixer.dark, set by tools/spine.py) is never cut to: its stand-in is, or it is left out."""
    channels = [{"usb": 1, "name": "Keys", "where": "", "camera": "Keys"}]
    settings = {"follow": {"settleSeconds": 0, "holdSeconds": 0, "rest": "Wide"}, "channels": channels}
    obs = Obs(enabled=["Wide"])
    made, client, clock, said = stepped(tmp, "black", obs, settings)
    try:
        until(lambda: made.view()["obs"]["state"] == "connected")
        made.change({"camera": {"name": "Keys", "standIn": "Desk"}})
        check(made.data["standIns"] == {"Keys": "Desk"} and json.loads((Path(tmp) / "black.json").read_text())["standIns"] == {"Keys": "Desk"},
              "a page sets a camera's stand-in, and it is saved in the file")
        refused = []
        for bad in ({"name": "Keys", "standIn": "Keys"}, {"name": "Keys", "standIn": "Balcony"}, {"name": "Keys"}):
            try:
                made.change({"camera": bad})
            except mixer.MixerError:
                refused.append(bad)
        check(len(refused) == 3, f"a camera standing in for itself, one OBS does not have, or a change with nothing in it is refused ({refused})")
        made.dark = frozenset({"Keys"})
        view = made.view()
        check([c["dark"] for c in view["cameras"] if c["name"] == "Keys"] == [True] and [c["standIn"] for c in view["cameras"] if c["name"] == "Keys"] == ["Desk"],
              "the page is told which camera sends only black, and its stand-in")
        made.switch(True)
        shown = []
        for _ in range(40):
            play(made, clock, 0.05, 1)
            shown.append(obs.on())
        check("Keys" not in sum(shown, []) and obs.on() == ["Desk"], f"with the keys playing and their camera black, its stand-in is shown and the black camera never is ({obs.on()})")
        made.change({"camera": {"name": "Keys", "standIn": ""}})
        play(made, clock, 1, 1)
        check("Keys" not in obs.on(), f"with no stand-in, the black camera is still never shown ({obs.on()})")
        made.dark = frozenset()
        play(made, clock, 1, 1)
        check(obs.on() == ["Keys"], f"once it sends a picture again, following shows it ({obs.on()})")
        made.dark = frozenset({"Keys"})
        play(made, clock, 0.2, 1)
        check(obs.on() != ["Keys"], f"and when it goes black on screen, following cuts away at once ({obs.on()})")
        made.switch(False)
    finally:
        client.close()
        obs.stop()


def main(tmp):
    black_checks(tmp)
    preview_checks(tmp)
    visibility_checks(tmp)
    function_checks(tmp)
    page_and_file_checks(tmp)
    model_checks(tmp)
    trouble_checks(tmp)
    exact_name_checks(tmp)
    switch_on_checks(tmp)
    stopping_checks(tmp)


if __name__ == "__main__":
    # A signal that would end this file without running the clean-up below is turned into an exit that runs it.
    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: sys.exit(1))
    with tempfile.TemporaryDirectory() as tmp:
        try:
            main(tmp)
        finally:
            for thing in started:
                try:
                    thing.stop()
                except Exception:
                    pass
    check(len(started) >= 20 and all(thing.stopped() for thing in started), f"every program and server this file started has stopped: {len(started)} of them")
    check(len(exits) >= 20 and all(code in (0, 1) for code in exits), f"every run of the tool ended with exit 0, or 1 when it refused to start: none was killed or aborted ({sorted(set(exits))})")
    check(len(seen) > 100 or bool(failures), f"{len(seen)} answers and outputs were kept to search")
    check(not any(PASSWORD in text for text in seen), "nothing the tool answered or printed holds the OBS password")
    check(not any(MODEL_KEY in text for text in seen), "and nothing holds the model key")

    print()
    print(f"{len(failures)} failed" if failures else "All mixer checks passed")
    sys.exit(1 if failures else 0)
