#!/usr/bin/env python3
"""A stand-in for OBS's WebSocket server (protocol 5), for tools/test_remote.py and the browser checks.

It speaks just enough of the protocol for the phone remote: the password login, scenes, Studio
Mode, Take, the overlay scenes' items and a microphone. For tools/build_obs.py it also names its
scene collection, lists its inputs, and can be given a new scene or a new input in a scene. It
tells the clients that asked for events when a scene is created, as OBS does. For tools/mixer.py
it can hold a scene of cameras (add_cameras), whose items it lists and switches on and off. It
keeps every request it is sent, so a test can say exactly what OBS was asked to do, and dump()
gives everything it holds as text, so a test can say what did not change. It never listens on
OBS's own port.

Run by hand: python3 tools/fake_obs.py --password secret [--port 4466] [--studio] [--cameras "Worship cams=Wide,Keys"]
"""
import argparse
import base64
import hashlib
import json
import os
import secrets
import signal
import socket
import struct
import sys
import threading
import time
import zlib

OBS_PORT = 4455  # the real OBS. This file refuses to use it.
SCENES = ["Starting Soon", "Host", "Watch / Discuss", "Gameplay", "Screen Share", "Break", "Closing", "Safe Scene",
          "LT: Host", "LT: Guest", "LT: Prompt", "LT: Alert", "LT: Run sheet", "Camera"]
OVERLAYS = ["LT: Host", "LT: Guest", "LT: Prompt", "LT: Alert", "LT: Run sheet"]
COLLECTION = "Streamer Kit"


def sha256_b64(text):
    return base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


class Gone(Exception):
    pass


def png(width, height, colour):
    """A PNG of one colour, as OBS sends a screenshot: 8-bit RGBA, each row with filter 0."""
    row = b"\x00" + bytes(colour + (255,)) * width
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(row * height)) + chunk(b"IEND", b""))


class FakeObs:
    def __init__(self, password, port=0, studio=False):
        if port == OBS_PORT:
            raise ValueError("the fake OBS never uses the real OBS port")
        self.password = password
        self.requests = []     # (requestType, requestData) for every request received, in order
        self.logins = 0        # connections that gave the right password
        self.refused = 0       # connections closed for a wrong password
        self.scenes = list(SCENES)
        self.studio = studio
        self.program = "Starting Soon"
        self.preview = "Host"
        self.items = {name: {"id": 10 + n, "source": name + " page", "enabled": False} for n, name in enumerate(OVERLAYS)}
        self.inputs = {"Mic/Aux": False, "Speech mic": False}   # name -> muted
        self.special = {"desktop1": "Desktop Audio", "desktop2": None, "mic1": "Mic/Aux", "mic2": None, "mic3": None, "mic4": None}
        self.failing = set()   # request types to answer "not ready" (207), as OBS does while it is still starting
        self.pictures = {}     # source name -> (r, g, b): what a PNG screenshot of it shows. A source not listed has no PNG screenshot.
        self.collection = COLLECTION
        self.streaming = None  # seconds the stream has been running, or None when it is not
        self.recording = None  # the same for the recording
        self.cameras = {}      # scene -> its items, top first as OBS draws them: [{"id", "source", "enabled"}] (see add_cameras)
        self.made = {}         # inputs added with CreateInput: name -> {"kind", "settings", "scene", "muted"}
        self.on_request = None  # called with (requestType, requestData) before each request is answered
        self.lock = threading.Lock()
        self.clients = []
        self.listening = []    # clients that asked for events when they logged in (Kit controls does; the remote and build_obs ask for none)
        self.sending = threading.Lock()  # one frame at a time, since an event goes out on another client's thread
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(("127.0.0.1", port))
        self.server.listen(8)
        self.port = self.server.getsockname()[1]
        if self.port == OBS_PORT:
            self.server.close()
            raise ValueError("the fake OBS never uses the real OBS port")
        threading.Thread(target=self._accept, daemon=True).start()

    def stop(self):
        # shutdown() wakes the accept() that is waiting; close() alone leaves the port answering on some systems.
        for sock in [self.server] + list(self.clients):
            for end in (lambda s: s.shutdown(socket.SHUT_RDWR), lambda s: s.close()):
                try:
                    end(sock)
                except OSError:
                    pass

    def hang_up(self):
        """Close every open connection and keep listening, as when OBS drops a client."""
        clients, self.clients = list(self.clients), []
        for sock in clients:
            for end in (lambda s: s.shutdown(socket.SHUT_RDWR), lambda s: s.close()):
                try:
                    end(sock)
                except OSError:
                    pass

    def add_cameras(self, scene, names, enabled=()):
        """Give OBS a scene that holds these sources, the first on top, all hidden but the ones in enabled."""
        with self.lock:
            if scene not in self.scenes:
                self.scenes.append(scene)
            self.cameras[scene] = [{"id": 200 + n, "source": name, "enabled": name in enabled} for n, name in enumerate(names)]

    def sent(self, request_type):
        """The data of every request of this type, in the order received."""
        return [data for kind, data in self.requests if kind == request_type]

    def dump(self, names=None):
        """Everything the stand-in holds about these scenes (default: all of them) and about OBS as a
        whole, as text. Two dumps are equal only if nothing in them changed."""
        names = list(self.scenes) if names is None else [n for n in self.scenes if n in names]
        return json.dumps({
            "order": names, "program": self.program, "preview": self.preview, "studio": self.studio,
            "items": {n: self.items.get(n) for n in names},
            "made": {name: made for name, made in self.made.items() if made["scene"] in names},
            "inputs": {name: muted for name, muted in self.inputs.items() if name not in self.made},
            "special": self.special, "collection": self.collection,
            "cameras": {n: self.cameras[n] for n in names if n in self.cameras},
        }, sort_keys=True)

    # ---- sockets ----
    def _accept(self):
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return
            self.clients.append(client)
            threading.Thread(target=self._serve, args=(client,), daemon=True).start()

    def _read(self, sock, count):
        data = b""
        while len(data) < count:
            chunk = sock.recv(count - len(data))
            if not chunk:
                raise Gone()
            data += chunk
        return data

    def _send(self, sock, payload, opcode=1):
        head = bytes([0x80 | opcode])
        if len(payload) < 126:
            head += bytes([len(payload)])
        elif len(payload) < 65536:
            head += bytes([126]) + struct.pack(">H", len(payload))
        else:
            head += bytes([127]) + struct.pack(">Q", len(payload))
        with self.sending:
            sock.sendall(head + payload)

    def _event(self, kind, data):
        """Tell every client that asked for events, as OBS does."""
        for sock in list(self.listening):
            try:
                self._send(sock, json.dumps({"op": 5, "d": {"eventType": kind, "eventIntent": 4, "eventData": data}}).encode("utf-8"))
            except OSError:
                self.listening.remove(sock)

    def _message(self, sock):
        """The next text message from the client. Client frames are always masked."""
        while True:
            first, second = self._read(sock, 2)
            opcode, length = first & 0x0F, second & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read(sock, 2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read(sock, 8))[0]
            if not second & 0x80:
                raise Gone()
            mask = self._read(sock, 4)
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(self._read(sock, length)))
            if opcode == 8:
                raise Gone()
            if opcode == 9:
                self._send(sock, payload, opcode=10)
            elif opcode == 1:
                return json.loads(payload.decode("utf-8"))

    def _serve(self, sock):
        try:
            head = b""
            while b"\r\n\r\n" not in head:
                head += self._read(sock, 1)
            lines = head.decode("latin-1").split("\r\n")
            headers = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in lines[1:]) if k}
            accept = base64.b64encode(hashlib.sha1((headers["sec-websocket-key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()).decode("ascii")
            # Name the protocol only to a client that asked for it. A browser that did not (Kit controls) refuses the answer otherwise.
            protocol = "Sec-WebSocket-Protocol: obswebsocket.json\r\n" if "sec-websocket-protocol" in headers else ""
            sock.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          f"Sec-WebSocket-Accept: {accept}\r\n{protocol}\r\n").encode("ascii"))
            salt, challenge = secrets.token_urlsafe(12), secrets.token_urlsafe(12)
            hello = {"obsWebSocketVersion": "5.5.0", "rpcVersion": 1}
            if self.password:
                hello["authentication"] = {"challenge": challenge, "salt": salt}
            self._send(sock, json.dumps({"op": 0, "d": hello}).encode("utf-8"))
            identify = self._message(sock)
            want = sha256_b64(sha256_b64(self.password + salt) + challenge)
            if identify.get("op") != 1 or (self.password and identify["d"].get("authentication") != want):
                self.refused += 1
                self._send(sock, struct.pack(">H", 4009) + b"Authentication failed.", opcode=8)
                return
            self.logins += 1
            self._send(sock, json.dumps({"op": 2, "d": {"negotiatedRpcVersion": 1}}).encode("utf-8"))
            if identify["d"].get("eventSubscriptions", 1023):  # OBS sends its usual events unless the client asked for none (0)
                self.listening.append(sock)
            while True:
                message = self._message(sock)
                if message.get("op") != 6:
                    continue
                d = message["d"]
                with self.lock:
                    if self.on_request:
                        self.on_request(d["requestType"], d.get("requestData") or {})
                    self.requests.append((d["requestType"], d.get("requestData") or {}))
                    code, data = self._answer(d["requestType"], d.get("requestData") or {})
                status = {"result": code == 100, "code": code}
                reply = {"requestType": d["requestType"], "requestId": d["requestId"], "requestStatus": status}
                if data is not None:
                    reply["responseData"] = data
                self._send(sock, json.dumps({"op": 7, "d": reply}).encode("utf-8"))
        except (Gone, OSError, KeyError, ValueError):
            pass
        finally:
            try:
                sock.close()
            except OSError:
                pass

    # ---- OBS ----
    def _answer(self, kind, d):
        """(status code, response data) as OBS would give them. 100 is success."""
        if kind in self.failing:
            return 207, None
        if kind == "GetSceneList":
            return 100, {"currentProgramSceneName": self.program, "currentPreviewSceneName": self.preview if self.studio else None,
                         "scenes": [{"sceneIndex": i, "sceneName": n} for i, n in enumerate(reversed(self.scenes))]}
        if kind == "GetStudioModeEnabled":
            return 100, {"studioModeEnabled": self.studio}
        if kind in ("SetCurrentProgramScene", "SetCurrentPreviewScene"):
            if kind == "SetCurrentPreviewScene" and not self.studio:
                return 506, None
            if d.get("sceneName") not in self.scenes:
                return 600, None
            if kind == "SetCurrentProgramScene":
                self.program = d["sceneName"]
            else:
                self.preview = d["sceneName"]
            return 100, None
        if kind == "TriggerStudioModeTransition":
            if not self.studio:
                return 506, None
            self.program = self.preview
            return 100, None
        if kind == "GetSourceScreenshot" and d.get("imageFormat") in ("png", "jpeg"):
            # A JPEG is asked for by the Service Panel's thumbnails. This stand-in answers with a PNG
            # under the JPEG name, which a browser draws all the same; it has no JPEG encoder.
            colour = self.pictures.get(d.get("sourceName"))
            if colour is None:
                return 600, None
            return 100, {"imageData": "data:image/png;base64," + base64.b64encode(png(int(d.get("imageWidth") or 16), int(d.get("imageHeight") or 9), colour)).decode("ascii")}
        if kind == "GetSceneItemList":
            if d.get("sceneName") not in self.scenes:
                return 600, None
            # OBS lists a scene's items from the bottom one up.
            held = self.cameras.get(d["sceneName"], [])
            return 100, {"sceneItems": [{"sceneItemId": item["id"], "sceneItemIndex": index, "sourceName": item["source"], "sceneItemEnabled": item["enabled"]}
                                        for index, item in enumerate(reversed(held))]}
        if kind == "SetSceneItemEnabled" and d.get("sceneName") in self.cameras:
            item = next((item for item in self.cameras[d["sceneName"]] if item["id"] == d.get("sceneItemId")), None)
            if not item or not isinstance(d.get("sceneItemEnabled"), bool):
                return 600, None
            item["enabled"] = d["sceneItemEnabled"]
            return 100, None
        if kind in ("GetSceneItemId", "GetSceneItemEnabled", "SetSceneItemEnabled"):
            item = self.items.get(d.get("sceneName"))
            if not item:
                return 600, None
            if kind == "GetSceneItemId":
                return (100, {"sceneItemId": item["id"]}) if d.get("sourceName") == item["source"] else (600, None)
            if d.get("sceneItemId") != item["id"]:
                return 600, None
            if kind == "GetSceneItemEnabled":
                return 100, {"sceneItemEnabled": item["enabled"]}
            item["enabled"] = bool(d["sceneItemEnabled"])
            return 100, None
        if kind in ("GetStreamStatus", "GetRecordStatus"):
            seconds = self.streaming if kind == "GetStreamStatus" else self.recording
            return 100, {"outputActive": seconds is not None, "outputDuration": int((seconds or 0) * 1000)}
        if kind == "GetSpecialInputs":
            return 100, dict(self.special)
        if kind in ("GetInputMute", "ToggleInputMute"):
            if d.get("inputName") not in self.inputs:
                return 600, None
            if kind == "ToggleInputMute":
                self.inputs[d["inputName"]] = not self.inputs[d["inputName"]]
            return 100, {"inputMuted": self.inputs[d["inputName"]]}
        if kind == "GetSceneCollectionList":
            return 100, {"currentSceneCollectionName": self.collection, "sceneCollections": [self.collection, "Untitled"]}
        if kind == "GetInputList":
            pages = [(item["source"], "browser_source") for item in self.items.values() if item["source"] not in self.made]
            audio = [(name, "coreaudio_input_capture") for name in self.inputs if name not in self.made]
            made = [(name, m["kind"]) for name, m in self.made.items()]
            return 100, {"inputs": [{"inputName": n, "inputKind": k, "unversionedInputKind": k} for n, k in pages + audio + made]}
        if kind == "GetGroupList":
            return 100, {"groups": []}
        if kind in ("CreateScene", "CreateInput"):
            # OBS keeps one set of names for scenes, inputs and groups: 601 when the name is taken.
            name = d.get("sceneName") if kind == "CreateScene" else d.get("inputName")
            taken = set(self.scenes) | set(self.inputs) | set(self.made) | {item["source"] for item in self.items.values()}
            if not isinstance(name, str) or not name:
                return 300, None
            if name in taken:
                return 601, None
            if kind == "CreateScene":
                self.scenes.append(name)
                uuid = "scene-" + secrets.token_hex(4)
                self._event("SceneCreated", {"sceneName": name, "sceneUuid": uuid, "isGroup": False})
                self._event("SceneListChanged", {"scenes": [{"sceneIndex": i, "sceneName": n} for i, n in enumerate(reversed(self.scenes))]})
                return 100, {"sceneUuid": uuid}
            if d.get("sceneName") not in self.scenes:
                return 600, None
            if d.get("inputKind") != "browser_source":
                return 605, None
            item_id = 100 + len(self.made)
            self.made[name] = {"kind": d["inputKind"], "settings": d.get("inputSettings") or {}, "scene": d["sceneName"], "muted": False}
            self.inputs[name] = False
            # The remote looks for one page in an overlay scene; the first input made in a scene is that page.
            self.items.setdefault(d["sceneName"], {"id": item_id, "source": name, "enabled": d.get("sceneItemEnabled", True) is not False})
            return 100, {"inputUuid": "input-" + secrets.token_hex(4), "sceneItemId": item_id}
        if kind == "SetInputMute":
            if d.get("inputName") not in self.inputs or not isinstance(d.get("inputMuted"), bool):
                return 600, None
            self.inputs[d["inputName"]] = d["inputMuted"]
            if d["inputName"] in self.made:
                self.made[d["inputName"]]["muted"] = d["inputMuted"]
            return 100, None
        return 204, None  # anything else, StartStream and StartRecord included, is recorded and refused


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=0, help="port to listen on (default: any free one; never 4455)")
    parser.add_argument("--password", default="", help="the password a client must log in with")
    parser.add_argument("--studio", action="store_true", help="start with Studio Mode on")
    parser.add_argument("--cameras", action="append", default=[], metavar="SCENE=A,B", help="a scene of cameras, the first on top, all hidden")
    parser.add_argument("--pictures", action="store_true", help="give every scene and camera a picture of its own colour, for the Service Panel's thumbnails")
    parser.add_argument("--streaming", type=int, metavar="SECONDS", help="say a stream has been running this many seconds")
    parser.add_argument("--exit-with-stdin", action="store_true", help="stop when standard input closes, so it never outlives the test that started it")
    args = parser.parse_args()
    # A signal to stop only leaves a note, which the wait below looks at. Python's own way, an
    # exception raised wherever the program happens to be, can land inside the starting of a thread
    # and end the program with an error, and a wait with no end can miss it altogether: both seen
    # with Python 3.15 on macOS, about once in 50 stops.
    asked_to_stop = []
    for name in ("SIGINT", "SIGTERM"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: asked_to_stop.append(True))
    fake = FakeObs(args.password, port=args.port, studio=args.studio)
    fake.streaming = args.streaming
    for given in args.cameras:
        scene, _, names = given.partition("=")
        fake.add_cameras(scene, [name for name in names.split(",") if name])
    if args.pictures:
        names = list(fake.scenes) + [item["source"] for held in fake.cameras.values() for item in held]
        for n, name in enumerate(dict.fromkeys(names)):
            hue = (n * 47) % 360
            fake.pictures.setdefault(name, tuple(int(40 + 140 * max(0.0, min(1.0, abs(((hue / 60 + k) % 6) - 3) - 1))) for k in (0, 4, 2)))
    print(f"Fake OBS listening on 127.0.0.1:{fake.port}", flush=True)
    done = threading.Event()
    if args.exit_with_stdin:
        def wait_for_close():   # reads the descriptor itself: a thread left inside sys.stdin's reader stops Python shutting down cleanly
            try:
                while os.read(0, 4096):
                    pass
            except OSError:
                pass
            done.set()
        threading.Thread(target=wait_for_close, daemon=True).start()
    while not asked_to_stop and not done.is_set():
        time.sleep(0.1)   # a signal ends the sleep early
    fake.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
