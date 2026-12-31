#!/usr/bin/env python3
"""Shows every channel the mixer sends over USB, live, and lets the Worship scene's cameras follow who is playing. Open OBS first.

Run:  python3 tools/mixer.py          then open the address it prints, on this computer
      python3 tools/mixer.py --lan    to open it from a phone on the same Wi-Fi

It is its own program, beside the phone remote (tools/remote.py), and uses that program's OBS
client and its pairing token: the token in obs/pages/media/remote.json pairs a device with both.
It serves one page, obs/pages/mixer.html, and that page talks only to this program.

The channels. ffmpeg listens to the mixer named in the streamer's file and this program works
out a level and a peak for each channel every 50 ms. The channels are the ones the mixer sends,
numbered as it numbers them: the count comes from the stream ffmpeg sends, and none is made up.
It only listens. It changes nothing on the mixer. Without ffmpeg, without a mixer named, or
without the mixer plugged in, it runs all the same and the page says which of those it is.
Camera microphones are not listened to.

The cameras. They are the items of one OBS scene (cameraScene in the file, "Worship cams"
unless it says otherwise), which the streamer nests in the Worship scene. Following shows one
item and hides the rest. Following is off every time this program starts, whatever it was
before. While it is off this program sends OBS no change at all: it only asks which items the
scene holds, when the page asks. While it is on it asks that every few seconds too, so a camera
switched on or off in OBS by hand is seen: a second camera that was switched on is hidden again.
Switching it off, or stopping this program while it is on, leaves one camera up: the one on screen, or
else the rest camera, and only with neither are they all hidden. The
choosing is in tools/follow.py. A camera's name is kept exactly as OBS has it, spaces included.
A camera that sends only black is never cut to: run inside tools/spine.py, which takes a small
screenshot of each camera every few seconds, the black ones are set in Mixer.dark. standIns in
the file names, for a camera, the one to show in its place while it sends only black (two Desk
View cameras, of which macOS often feeds only one, stand in for each other).

The model. If the file names a local model (an OpenAI-compatible chat completions server), and
the page switches it on, each proposed cut is put to it first, with the streamer's instruction.
Its address must be this computer's own (127.x.x.x or ::1): loopback() refuses any other, in
the file and again before each call, and tools/check.py holds that. Its key is read from the
file the streamer names and is sent only to that address. It is never printed, never sent to
the page and never saved by this program. If the model has not answered within the set time,
the random pick goes ahead.

OBS is asked for the camera scene’s items and can show or hide them. The paired preview
reads a small screenshot of the enabled camera. The tool cannot change the program scene,
start or stop a stream or recording, or touch audio.

The streamer's file is obs/pages/media/mixer.json, which Git ignores; obs/mixer.example.json
is an example. The page saves into it the channel names, the who-or-where lines, the camera
picks, what each camera shows, the follow settings, and the model's switch, wait and
instruction. The mixer's device name, the camera scene's name and the model's address, name
and key file are set in the file by hand, and the page cannot change them.

Every call needs the pairing token, in the X-Kit-Token header. Options: --lan answers other
devices on the network. --port N listens on another port (default 8780). --file PATH is the
streamer's file. --connection-file PATH reads OBS's port and password from another file.
"""
import argparse
import hashlib
import http.client
import ipaddress
import json
import math
import os
import queue
import random
import re
import select
import shutil
import signal
import subprocess
import sys
import threading
import time
from array import array
from pathlib import Path

import follow
import remote as kit_remote

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "obs/pages/media/mixer.json"
PAGE = "/obs/pages/mixer.html"
# The only files this program hands out. Nothing under obs/pages/media/ is ever one of them.
FILES = {
    PAGE: ("obs/pages/mixer.html", "text/html; charset=utf-8"),
    "/kit.config.js": ("kit.config.js", "text/javascript; charset=utf-8"),
    "/obs/pages/fonts/HankenGrotesk.woff2": ("obs/pages/fonts/HankenGrotesk.woff2", "font/woff2"),
}
# The only requests this program sends to OBS. The OBS client refuses any other, and tools/check.py holds this list.
REQUESTS = frozenset({"GetSceneItemList", "SetSceneItemEnabled", "GetSourceScreenshot"})
CALLS = ("/api/mixer", "/api/mixer/levels", "/api/mixer/preview")
CAMERA_SCENE = "Worship cams"
INSTRUCTION = "Vary the shots, do not cut away from someone who has just started, and do not go back and forth between two cameras."
RATE = 16000          # samples a second ffmpeg is asked for; enough to measure a level
WINDOW = 0.05         # seconds of sound behind each level
PEAK_HOLD = 2.5       # seconds a peak stays on the meter
RETRY_CAPTURE = 3.0   # seconds before the mixer is tried again
LOOK_EVERY = 5.0      # seconds between looks at the cameras while following is on
MAX_CHANNELS = 128
MAX_BODY = 4096
MAX_STREAMS = 16      # pages reading the levels at once
MAX_ANSWER = 65536    # bytes of a model's answer that are read
LIMITS = {"device": 200, "scene": 200, "name": 24, "where": 60, "camera": 200, "shows": 200, "instruction": 600, "model": 200, "keyFile": 1000, "keyField": 200}
TIMEOUT = (0.2, 10)   # seconds the model may be given
# What the page calls each follow setting, for the sentence that says a value is out of range.
SETTING_WORDS = {"thresholdDb": "The playing level must be from -90 to 0 dB.", "settleSeconds": "The time it must stay loud must be from 0 to 10 seconds.",
                 "recentSeconds": "The time it still counts after it stops must be from 0 to 120 seconds.", "holdSeconds": "The time on a camera must be from 0 to 120 seconds.",
                 "rest": "That is not one of the cameras in the OBS scene.", "auto": "Following by scene is switched with true or false."}
CAPTURE_STATES = ("starting", "listening", "no-device", "no-ffmpeg", "no-mixer", "unsupported")
say = kit_remote.say


class MixerError(Exception):
    """The streamer's file, or something a page sent, is not valid. The message is a sentence that names what."""


# ---- the model's address ----
def loopback(address):
    """(host, port) of a model address, which must be plain http on this computer with a port:
    http://127.0.0.1:8000. Raises MixerError for anything else. Only an address written as
    numbers is taken. A name, localhost included, is refused, because a name can be pointed
    at another computer."""
    problem = MixerError("mixer: model.address must be a plain http address on this computer, with a port and nothing after it, as http://127.0.0.1:8000")
    found = re.fullmatch(r"http://(\d{1,3}(?:\.\d{1,3}){3}|\[[0-9a-fA-F:]+\]):(\d{1,5})/?", address) if isinstance(address, str) else None
    if not found:
        raise problem
    try:
        host = ipaddress.ip_address(found.group(1).strip("[]"))
    except ValueError:
        raise problem from None
    port = int(found.group(2))
    if not host.is_loopback or not 0 < port < 65536:
        raise problem
    return str(host), port


# ---- the streamer's file ----
def _text(value, most, what, empty=True):
    if not isinstance(value, str) or len(value) > most or (not empty and not value.strip()):
        raise MixerError(f"mixer: {what} must be text of at most {most} letters" + ("" if empty else ", and not empty"))
    return " ".join(value.split())


def _name(value, most, what, empty=True):
    """A name OBS gave, kept letter for letter: OBS finds a scene or an item only by its exact
    name, spaces included, so none is taken out or put in."""
    if not isinstance(value, str) or len(value) > most or (not empty and not value):
        raise MixerError(f"mixer: {what} must be text of at most {most} letters" + ("" if empty else ", and not empty"))
    return value


def _fields(given, known, what):
    if not isinstance(given, dict):
        raise MixerError(f"mixer: {what} must be an object")
    unknown = sorted(set(given) - set(known))
    if unknown:
        raise MixerError(f"mixer: {what} has a field this program does not know: {unknown[0]}")
    return given


def validate(data):
    """The file's contents, checked and with every field written out. Raises MixerError."""
    data = _fields(data, ("schemaVersion", "mixer", "cameraScene", "follow", "cameras", "standIns", "channels", "model"), "the file")
    if data.get("schemaVersion", 1) != 1:
        raise MixerError("mixer: schemaVersion must be 1")
    device = _text(_fields(data.get("mixer", {}), ("device",), "mixer").get("device", ""), LIMITS["device"], "mixer.device")
    scene = _name(data.get("cameraScene", CAMERA_SCENE), LIMITS["scene"], "cameraScene", empty=False)
    given = _fields(data.get("follow", {}), follow.DEFAULTS, "follow")
    for name, value in given.items():
        if not follow.setting(name, value):
            low, high = follow.LIMITS.get(name, ("", ""))
            raise MixerError(f"mixer: follow.{name} must be " + ("text" if name == "rest" else "true or false" if name == "auto" else f"a number from {low} to {high}"))
    cameras = data.get("cameras", {})
    if not isinstance(cameras, dict) or len(cameras) > MAX_CHANNELS:
        raise MixerError("mixer: cameras must be an object: each camera's name, then what it shows")
    cameras = {_name(name, LIMITS["camera"], "a camera's name", empty=False): _text(shows, LIMITS["shows"], f"cameras.{name}") for name, shows in cameras.items()}
    stand_ins = data.get("standIns", {})
    if not isinstance(stand_ins, dict) or len(stand_ins) > MAX_CHANNELS:
        raise MixerError("mixer: standIns must be an object: a camera's name, then the camera shown in its place while it sends only black")
    stand_ins = {_name(name, LIMITS["camera"], "a camera's name", empty=False): _name(other, LIMITS["camera"], f"standIns.{name}", empty=False) for name, other in stand_ins.items()}
    if any(name == other for name, other in stand_ins.items()):
        raise MixerError("mixer: a camera cannot stand in for itself in standIns")
    channels = data.get("channels", [])
    if not isinstance(channels, list) or len(channels) > MAX_CHANNELS:
        raise MixerError("mixer: channels must be a list")
    listed = {}
    for channel in channels:
        channel = _fields(channel, ("usb", "name", "where", "camera"), "a channel")
        usb = channel.get("usb")
        if type(usb) is not int or not 1 <= usb <= MAX_CHANNELS or usb in listed:
            raise MixerError(f"mixer: a channel's usb must be its number on the mixer, from 1 to {MAX_CHANNELS}, and each number once")
        listed[usb] = {"usb": usb, "name": _text(channel.get("name", ""), LIMITS["name"], f"channel {usb}'s name"),
                       "where": _text(channel.get("where", ""), LIMITS["where"], f"channel {usb}'s where"),
                       "camera": _name(channel.get("camera", ""), LIMITS["camera"], f"channel {usb}'s camera")}
    model = _fields(data.get("model", {}), ("address", "name", "keyFile", "keyField", "extra", "use", "timeoutSeconds", "instruction"), "model")
    address = model.get("address", "")
    if address != "":
        loopback(address)
    wait = model.get("timeoutSeconds", 1.5)
    if not follow.number(wait) or not TIMEOUT[0] <= wait <= TIMEOUT[1]:
        raise MixerError(f"mixer: model.timeoutSeconds must be a number from {TIMEOUT[0]} to {TIMEOUT[1]}")
    if not isinstance(model.get("use", False), bool) or not isinstance(model.get("extra", {}), dict):
        raise MixerError("mixer: model.use must be true or false, and model.extra an object")
    return {
        "schemaVersion": 1,
        "mixer": {"device": device},
        "cameraScene": scene,
        "follow": follow.settings(given),
        "cameras": cameras,
        "standIns": stand_ins,
        "channels": [listed[usb] for usb in sorted(listed)],
        "model": {"address": address, "name": _text(model.get("name", ""), LIMITS["model"], "model.name"),
                  "keyFile": _text(model.get("keyFile", ""), LIMITS["keyFile"], "model.keyFile"), "keyField": _text(model.get("keyField", ""), LIMITS["keyField"], "model.keyField"),
                  "extra": model.get("extra", {}), "use": model.get("use", False), "timeoutSeconds": wait,
                  "instruction": _text(model.get("instruction", INSTRUCTION), LIMITS["instruction"], "model.instruction")},
    }


def load(path=PATH):
    """The streamer's file, checked. With no file, the defaults. Raises MixerError when it is not valid."""
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        return validate({})
    except OSError as error:
        raise MixerError(f"mixer: the file could not be read ({error.strerror or error})") from None
    try:
        return validate(json.loads(raw.decode("utf-8")))
    except (ValueError, RecursionError):
        raise MixerError("mixer: the file is not valid JSON") from None


def save(path, data):
    """Write the file whole: to a temporary file beside it, which then replaces it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".saving")
    try:
        temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


def read_key(model):
    """The model's key, from the file the streamer names: the whole file, or with keyField the
    value at that place in a JSON file ("auth.api_key"). "" when no file is named, None when
    the file cannot be read or holds no usable key. The key goes nowhere but back to the caller."""
    if not model.get("keyFile"):
        return ""
    try:
        text = Path(model["keyFile"]).expanduser().read_text(encoding="utf-8")
        if model.get("keyField"):
            found = json.loads(text)
            for part in model["keyField"].split("."):
                found = found[part]
            text = found
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None
    if not isinstance(text, str) or not text.strip() or len(text) > 4096 or not re.fullmatch(r"[\x21-\x7e]+", text.strip()):
        return None
    return text.strip()


# ---- the model ----
def ask_model(model, key, messages, seconds):
    """Put one question to the local model and return its answer's text, or None when there is
    none. The address is checked again here: nothing is sent to any computer but this one."""
    try:
        host, port = loopback(model.get("address"))
    except MixerError:
        return None
    body = dict({"max_tokens": 60, "temperature": 0.7}, **(model.get("extra") or {}))
    body.update(model=model.get("name"), messages=messages)
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    connection = http.client.HTTPConnection(host, port, timeout=seconds)
    try:
        connection.request("POST", "/v1/chat/completions", json.dumps(body).encode("utf-8"), headers)
        response = connection.getresponse()
        if response.status != 200:
            return None
        text = json.loads(response.read(MAX_ANSWER).decode("utf-8"))["choices"][0]["message"]["content"]
        return text if isinstance(text, str) else None
    except (OSError, ValueError, KeyError, IndexError, TypeError, RecursionError, http.client.HTTPException):
        return None
    finally:
        connection.close()


def ask_within(model, key, messages, seconds):
    """ask_model, given up after this many seconds in all. An answer that comes later is dropped."""
    answer = queue.Queue(1)
    threading.Thread(target=lambda: answer.put(ask_model(model, key, messages, seconds)), daemon=True).start()
    try:
        return answer.get(timeout=seconds)
    except queue.Empty:
        return None


# ---- the capture ----
def decibels(value):
    return max(follow.SILENT, 20 * math.log10(value)) if value > 0 else follow.SILENT


def wav_header(buffer):
    """(channels, samples a second, where the sound starts) from the start of a WAV stream, or
    None when more of it is needed. Raises ValueError when it is not 16-bit WAV."""
    if len(buffer) < 12:
        return None
    if buffer[:4] != b"RIFF" or buffer[8:12] != b"WAVE":
        raise ValueError("not a WAV stream")
    at, channels, rate = 12, None, None
    while len(buffer) >= at + 8:
        name, size = bytes(buffer[at:at + 4]), int.from_bytes(buffer[at + 4:at + 8], "little")
        if name == b"data":
            if not channels:
                raise ValueError("no format before the sound")
            return channels, rate, at + 8
        if size > 65536:
            raise ValueError("not a WAV stream")
        if len(buffer) < at + 8 + size:
            return None
        if name == b"fmt ":
            if size < 16:
                raise ValueError("not a WAV stream")
            kind, channels, rate = int.from_bytes(buffer[at + 8:at + 10], "little"), int.from_bytes(buffer[at + 10:at + 12], "little"), int.from_bytes(buffer[at + 12:at + 16], "little")
            bits = int.from_bytes(buffer[at + 22:at + 24], "little")
            if kind not in (1, 0xFFFE) or bits != 16 or not 1 <= channels <= MAX_CHANNELS or not 1000 <= rate <= 384000:
                raise ValueError("not 16-bit WAV")
        at += 8 + size + (size & 1)
    return None


def wav_levels(chunks):
    """For each 50 ms of a 16-bit WAV stream, ([level of each channel], [peak of each channel]),
    in dB below full scale. The channel count is the one the stream's header gives. chunks is
    the stream in pieces of any size. Raises ValueError when it is not such a stream."""
    buffer, frame, channels = bytearray(), None, 0
    for chunk in chunks:
        buffer += chunk
        if frame is None:
            header = wav_header(buffer)
            if header is None:
                if len(buffer) > 1 << 20:
                    raise ValueError("not a WAV stream")
                continue
            channels, rate, start = header
            del buffer[:start]
            frame = channels * 2 * max(1, int(rate * WINDOW))
        while len(buffer) >= frame:
            samples = array("h")
            samples.frombytes(bytes(buffer[:frame]))
            del buffer[:frame]
            if sys.byteorder == "big":
                samples.byteswap()
            levels, peaks = [], []
            for channel in range(channels):
                part = samples[channel::channels]
                levels.append(decibels(math.sqrt(sum(v * v for v in part) / len(part)) / 32768))
                peaks.append(decibels(max(max(part), -min(part)) / 32768))
            yield levels, peaks


def capture_command(program, device, system=sys.platform):
    """The ffmpeg command that listens to the named device, or None on a system this is not
    written for yet. It names no channel count, so ffmpeg sends the channels the device has."""
    if system != "darwin":
        return None
    return [program, "-hide_banner", "-loglevel", "error", "-nostdin", "-f", "avfoundation", "-i", ":" + device, "-c:a", "pcm_s16le", "-ar", str(RATE), "-f", "wav", "-"]


def audio_index(program, device):
    """AVFoundation interprets numeric prefixes as indices and other names as prefixes.
    Resolve the Mac picker's exact name against the current audio list on every open.
    """
    try:
        result = subprocess.run([program, "-hide_banner", "-nostdin", "-f", "avfoundation",
                                 "-list_devices", "true", "-i", ""], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    _, _, audio = result.stderr.decode("utf-8", "replace").partition("AVFoundation audio devices:")
    matches = [index for index, name in re.findall(r"^\[[^\n]+?\] \[(\d+)\] (.*)$", audio, re.MULTILINE)
               if name == device]
    return matches[0] if len(matches) == 1 else None


class Ffmpeg:
    """The mixer, heard through ffmpeg. Called with an event that says when to stop, it gives
    ("state", one of CAPTURE_STATES) and ("levels", levels, peaks) until ffmpeg ends. Anything
    with this shape can stand in for it: the tests use Feed."""

    def __init__(self, device, choice=None):
        self.default, self.choice, self.process = device, choice, None
        self.device = self.selected()

    def selected(self):
        """Only the Mac app writes this local override. Paired browsers cannot select an input."""
        if self.choice is None:
            return self.default
        try:
            value = json.loads(self.choice.read_text(encoding="utf-8"))["device"]
            return _name(value, LIMITS["device"], "device")
        except FileNotFoundError:
            return self.default
        except (OSError, ValueError, TypeError, KeyError, MixerError):
            return ""

    def chunks(self, pipe, stop):
        # Check the picker even if a disconnected interface stops producing samples.
        check = time.monotonic()
        while not stop.is_set():
            if time.monotonic() >= check:
                if self.selected() != self.device:
                    return
                check = time.monotonic() + 0.5
            if select.select([pipe], [], [], 0.5)[0]:
                chunk = pipe.read1(65536)
                if not chunk:
                    return
                yield chunk

    def __call__(self, stop):
        chosen = self.selected()
        if chosen != self.device:
            self.device = chosen
            yield "state", "starting"
        if not self.device:
            yield "state", "no-device"
            return
        if capture_command("ffmpeg", self.device) is None:
            yield "state", "unsupported"
            return
        program = shutil.which("ffmpeg")
        if not program:
            yield "state", "no-ffmpeg"
            return
        target = self.device
        if self.choice is not None and self.choice.is_file():
            target = audio_index(program, self.device)
            if target is None or self.selected() != self.device:
                yield "state", "no-mixer"
                return
        if stop.is_set():
            return
        try:
            self.process = subprocess.Popen(capture_command(program, target), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            yield "state", "no-ffmpeg"
            return
        process = self.process
        try:
            for levels, peaks in wav_levels(self.chunks(process.stdout, stop)):
                yield "levels", levels, peaks
                if stop.is_set():
                    break
        except (ValueError, OSError):
            pass
        finally:
            self.close()
            process.stdout.close()
        if self.selected() != self.device:
            yield "state", "starting"
            return
        yield "state", "no-mixer"   # ffmpeg ended: the device was not found, is in use, or was unplugged

    def close(self):
        """Stop the ffmpeg this started, if it is running."""
        process, self.process = self.process, None
        if process is not None:
            try:
                process.kill()
            except OSError:
                pass
            process.wait()


class Feed:
    """Levels read from a file every 50 ms, for the tests: {"levels": [dB, ...]} and optionally
    "peaks", or {"state": one of CAPTURE_STATES} for a mixer that is not there."""

    def __init__(self, path):
        self.path = Path(path)

    def __call__(self, stop):
        while not stop.is_set():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = None
            if isinstance(data, dict) and data.get("state") in CAPTURE_STATES:
                yield "state", data["state"]
            elif isinstance(data, dict) and isinstance(data.get("levels"), list) and len(data["levels"]) <= MAX_CHANNELS and all(follow.number(v) for v in data["levels"]):
                peaks = data.get("peaks")
                yield "levels", list(data["levels"]), list(peaks) if isinstance(peaks, list) and len(peaks) == len(data["levels"]) else list(data["levels"])
            stop.wait(WINDOW)

    def close(self):
        pass


def detect_people(frames):
    """Return camera names with a person detected locally by Apple Vision."""
    if not frames:
        return set()
    try:
        result = subprocess.run(
            ["/usr/bin/swift", str(ROOT / "tools/worship_visibility.swift")],
            input=json.dumps(frames), text=True, capture_output=True, check=True, timeout=5,
        )
        return set(json.loads(result.stdout))
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        return set()


# ---- OBS ----
class Cameras:
    """The items of the camera scene. Everything this program asks of OBS is asked here."""

    def __init__(self, obs, scene):
        self.obs, self.scene = obs, scene
        self.items = []        # as OBS draws them, the top one first: [{"name", "id", "on"}]
        self.state = "down"    # connected, down, password, no-scene or failed

    def read(self):
        """Ask OBS which items the scene holds and which are on. True when it answered."""
        try:
            found = self.obs.call("GetSceneItemList", {"sceneName": self.scene}).get("sceneItems") or []
            self.items = [{"name": item["sourceName"], "id": item["sceneItemId"], "on": bool(item.get("sceneItemEnabled"))} for item in reversed(found)]
        except kit_remote.ObsDown as down:
            self.state = down.reason   # the list last read is kept: OBS is likely to come back with the same cameras
            return False
        except kit_remote.ObsSaidNo as no:
            self.items, self.state = [], "no-scene" if no.code == kit_remote.NO_SUCH else "failed"
            return False
        except (KeyError, TypeError):
            self.items, self.state = [], "failed"
            return False
        self.state = "connected"
        return True

    def names(self):
        return [item["name"] for item in self.items]

    def one_on(self):
        """The camera that is on, when exactly one is. "" when none is, and None when more than
        one is, as when cameras have just been added to the scene: OBS adds each one switched on."""
        on = [item["name"] for item in self.items if item["on"]]
        return on[0] if len(on) == 1 else None if on else ""

    def preview(self):
        if not self.read():
            return None
        name = self.one_on()
        if not name:
            return None
        frame = self.frame(name, 640)
        return {"name": name, "image": frame} if frame else None

    def frame(self, name, width):
        try:
            frame = self.obs.call("GetSourceScreenshot", {
                "sourceName": name, "imageFormat": "jpeg", "imageWidth": width, "imageCompressionQuality": 60,
            }).get("imageData")
        except (kit_remote.ObsDown, kit_remote.ObsSaidNo):
            return None
        if isinstance(frame, str) and frame.startswith("data:image/jpeg;base64,"):
            return frame
        return None

    def show(self, name):
        """Show this camera and hide every other; "" hides them all. The one to show is switched
        on first, so the screen is never without a camera part-way. An item that is already as
        it should be is sent nothing. True when OBS did all of it."""
        with self.obs.lock:
            if not self.read():
                return False
            chosen = next((item for item in self.items if item["name"] == name), None) if name else None
            if name and chosen is None:
                return False
            try:
                for item, on in ([(chosen, True)] if chosen else []) + [(item, False) for item in self.items if item is not chosen]:
                    if item["on"] != on:
                        self.obs.call("SetSceneItemEnabled", {"sceneName": self.scene, "sceneItemId": item["id"], "sceneItemEnabled": on})
                        item["on"] = on
            except kit_remote.ObsDown as down:
                self.state = down.reason
                return False
            except kit_remote.ObsSaidNo:
                return False
            return True


OBS_WORDS = {
    "down": "OBS is not answering, so the camera did not change.",
    "password": "OBS refused the password, so the camera did not change.",
    "no-scene": "OBS has no camera scene, so there is no camera to show.",
    "failed": "OBS could not do that, so the camera did not change.",
    "connected": "OBS did not switch the camera.",
}


class Mixer:
    """The levels, the streamer's file, and the camera that is on. source is what is listened
    to (Ffmpeg, or anything of its shape); clock gives seconds; rng picks at random."""

    def __init__(self, path, data, obs, source, clock=time.monotonic, rng=None, tell=say):
        self.path, self.data, self.source, self.clock, self.told = Path(path), data, source, clock, tell
        self.rng = rng or random.Random()
        self.cameras = Cameras(obs, data["cameraScene"])
        self.lock = threading.RLock()     # the file's contents, the levels and the follow state; never held while OBS or a model is asked
        self.acting = threading.RLock()   # one thing at a time with OBS: a look, a cut, or switching following on or off
        self.news = threading.Condition()  # woken at each new reading, for the pages reading the levels
        self.stopping = threading.Event()
        self.printing, self.quiet = threading.Lock(), False   # see tell()
        self.on = False                   # following: off at every start, and never saved
        self.epoch = 0                    # goes up each time following is switched, so a late model answer is dropped
        self.state = follow.fresh()
        self.showing, self.why = "", ""   # showing is None while more than one camera is on, until a cut hides the others
        self.capture, self.count = "starting", 0
        self.levels, self.peaks, self.held = [], [], []
        self.look_at = 0.0
        self.detect_people = detect_people if sys.platform == "darwin" and os.path.isfile("/usr/bin/swift") else None
        self.scan_at = 0.0
        self.visible = set()
        self.dark = frozenset()           # the cameras sending only black, set by tools/spine.py from its screenshots
        self.key = read_key(data["model"])
        self.threads = []

    def tell(self, text):
        """One line in the terminal. Nothing is written once the program is stopping: a thread still
        writing when Python shuts down holds the terminal's lock, and Python aborts."""
        with self.printing:
            if not self.quiet:
                self.told(text)

    # ---- the model ----
    def model_set(self):
        model = self.data["model"]
        return bool(model["address"] and model["name"]) and self.key is not None

    # ---- listening ----
    def start(self):
        for target in (self._listen, self._direct):
            thread = threading.Thread(target=target, daemon=True)
            thread.start()
            self.threads.append(thread)

    def stop(self):
        """Stop listening and directing. If following is on, it is switched off first, which leaves one camera up.
        Stopping is marked while holding the lock that switch() takes, so a page's call that is
        still being answered cannot switch following on after the cameras were hidden."""
        with self.acting:
            self.stopping.set()
            self.switch(False)
        with self.printing:   # waits for a line that is being written, and there is no other after it
            self.quiet = True
        self.source.close()
        for thread in self.threads:
            thread.join(timeout=5)

    def _listen(self):
        while not self.stopping.is_set():
            try:
                for event in self.source(self.stopping):
                    if self.stopping.is_set():
                        break
                    if event[0] == "levels":
                        self._heard(event[1], event[2])
                    else:
                        self._state(event[1])
            except Exception:
                self._state("no-mixer")   # whatever went wrong with the capture, the page and OBS keep working
            self.stopping.wait(RETRY_CAPTURE)

    def _heard(self, levels, peaks):
        now = self.clock()
        with self.lock:
            if len(levels) != self.count:
                self.count, self.peaks, self.held = len(levels), [follow.SILENT] * len(levels), [now] * len(levels)
            self.capture, self.levels = "listening", levels
            for n, peak in enumerate(peaks):
                if peak >= self.peaks[n] or now - self.held[n] > PEAK_HOLD:
                    self.peaks[n], self.held[n] = peak, now
            # Heard with following off too, and OBS is sent nothing for it: when following is switched on, who is playing is already known.
            follow.hear(self.state, self.data["channels"], levels, self.data["follow"], now)
        with self.news:
            self.news.notify_all()

    def _state(self, state):
        """The mixer is not being heard. The channels it had stay on the page, and all read silent."""
        with self.lock:
            if state in ("starting", "no-device"):
                self.count, self.held = 0, []
            self.capture = state
            self.levels, self.peaks = [follow.SILENT] * self.count, [follow.SILENT] * self.count
            follow.hear(self.state, self.data["channels"], self.levels, self.data["follow"], self.clock())
        with self.news:
            self.news.notify_all()

    # ---- following ----
    def switch(self, on):
        """Switch following on or off. Off leaves one camera up, so the Worship scene is never
        left with none: the one following last showed, or else the rest camera. Only with
        neither is every camera hidden. Switching to what it already is does nothing, and
        neither does switching it on once the program is stopping."""
        with self.acting:
            with self.lock:
                if on == self.on or (on and self.stopping.is_set()):
                    return
                self.on, self.why = on, ""
                self.state.update(cuts=[], cutAt=None, askAt=0.0)   # the cuts start again; what was heard is kept
                self.epoch += 1
                self.scan_at = 0.0
                self.visible.clear()
            if on:
                self.cameras.read()
                with self.lock:
                    self.showing, self.look_at = self.cameras.one_on(), self.clock() + LOOK_EVERY
                self.tell("Following is on.")
            else:
                with self.lock:
                    names, rest = self.cameras.names(), self.data["follow"]["rest"]
                    keep = self.showing if self.showing in names else rest if rest in names else ""   # a renamed or removed camera falls back to the rest camera
                done = self.cameras.show(keep)
                with self.lock:
                    self.showing = keep if done else ""
                    self.why = "" if done else "Following is off, but OBS did not answer, so more than one camera may be on."
                if not done:
                    self.tell("Following is off. OBS did not answer, so more than one camera may be on.")
                elif keep:
                    self.tell(f"Following is off. {keep} stays on.")
                else:
                    self.tell("Following is off. No rest camera is set, so every camera in the scene is hidden.")

    def _direct(self):
        while not self.stopping.wait(WINDOW):
            try:
                self.step()
            except Exception as error:
                self.tell(f"Following hit an error ({type(error).__name__}) and goes on.")
                self.stopping.wait(1.0)

    def step(self):
        """One look at whether to cut, while following is on."""
        now = self.clock()
        with self.lock:
            if not self.on:
                return
            look = now >= self.look_at
            if look:
                self.look_at = now + LOOK_EVERY
        if look:
            with self.acting:
                self.cameras.read()
        with self.lock:
            if not self.on:
                return
            extra = False
            if self.cameras.state == "connected":
                # What is on is what OBS last said: OBS may have been opened since, or a camera switched there by hand.
                on = self.cameras.one_on()
                extra = on is None and bool(self.showing) and any(item["on"] for item in self.cameras.items if item["name"] == self.showing)
                if not extra:
                    self.showing = on
            epoch, names, showing, settings = self.epoch, self.cameras.names(), self.showing, dict(self.data["follow"])
        if extra and look:
            self._only(epoch, showing)   # another camera was switched on beside the one following shows: it is hidden now, whatever the minimum time
        with self.lock:
            if not self.on or self.epoch != epoch:
                return
            active = follow.candidates(self.state, names, settings, now)
            # Who is visible matters only with no rest camera to fall back on (tools/follow.py), so only then are screenshots taken for it.
            scan = self.detect_people and names and not active and settings["rest"] not in names and now >= self.scan_at
        if scan:
            frames = {}
            for name in dict.fromkeys(names):
                with self.lock:
                    if not self.on or self.epoch != epoch:
                        return
                    if follow.candidates(self.state, names, settings, self.clock()):
                        break
                frame = self.cameras.frame(name, 480)
                if frame:
                    frames[name] = frame
            visible = self.detect_people(frames)
            with self.lock:
                if not self.on or self.epoch != epoch:
                    return
                self.visible = visible
                self.scan_at = self.clock() + LOOK_EVERY
        with self.lock:
            if not self.on or self.epoch != epoch:
                return
            dark, stand_ins = self.dark, dict(self.data["standIns"])
            lit = [name for name in names if name not in dark]   # what a model is told of and may pick: never a black camera
            proposal = follow.propose(self.state, names, showing, settings, self.clock(), self.rng,
                                      visible=self.visible, dark=dark, stand_ins=stand_ins)
            if proposal["action"] == "wait":
                return
            # With more than one camera on, no model is asked: a stay would leave them all on.
            model = dict(self.data["model"]) if "active" in proposal and showing is not None and self.data["model"]["use"] and self.model_set() else None
            if model:
                told = follow.brief(self.state, self.data["channels"], self.levels, lit, self.data["cameras"], showing, settings, self.clock(), proposal)
        if not model:
            if proposal["action"] == "cut":
                self._cut(epoch, proposal, settings)
            return
        answer = follow.parse_answer(ask_within(model, self.key, follow.messages(told, model["instruction"]), model["timeoutSeconds"]))
        decision = follow.decide(proposal, lit, showing, answer)
        if decision["action"] == "cut":
            return self._cut(epoch, decision, settings)
        with self.lock:
            if self.on and self.epoch == epoch:
                follow.apply(self.state, decision, settings, self.clock())
                self.why = decision["why"]

    def _only(self, epoch, camera):
        """Hide every camera but this one, the one following last showed. It is not a cut: the time on the camera goes on."""
        with self.acting:
            with self.lock:
                if not self.on or self.epoch != epoch or self.showing != camera:
                    return
            self.cameras.show(camera)

    def _cut(self, epoch, decision, settings):
        with self.acting:
            with self.lock:
                if not self.on or self.epoch != epoch:
                    return   # following was switched off while this was being decided
            done = self.cameras.show(decision["camera"])
            with self.lock:
                if done:
                    self.showing, self.why = decision["camera"], decision["why"]
                    follow.apply(self.state, decision, settings, self.clock())
                else:
                    self.why = OBS_WORDS.get(self.cameras.state, OBS_WORDS["failed"])
                    self.state["askAt"] = self.clock() + 1.0   # try again in a second, not on every reading
        if done:
            self.tell(f"Camera: {decision['camera'] or 'none'}. {decision['why']}")

    # ---- what a page is given ----
    def input_name(self):
        return self.source.device if isinstance(self.source, Ffmpeg) else self.data["mixer"]["device"]

    def revision(self):
        """Names what a page was built from: the capture, the channel count, OBS and the cameras. A page that sees another loads again."""
        return hashlib.sha256(json.dumps([self.capture, self.input_name(), self.count, self.cameras.state, self.cameras.names(), self.model_set(), sorted(self.dark)]).encode("utf-8")).hexdigest()[:12]

    def reading(self):
        with self.lock:
            return {"l": [int(round(v)) for v in self.levels], "p": [int(round(v)) for v in self.peaks], "capture": self.capture,
                    "on": self.on, "showing": self.showing or "", "why": self.why, "revision": self.revision()}

    def view(self, look=True):
        """Everything the page shows. look: ask OBS for the cameras first (a question only)."""
        if look:
            with self.acting:
                self.cameras.read()
        with self.lock:
            data, saved = self.data, {c["usb"]: c for c in self.data["channels"]}
            return {
                "capture": {"state": self.capture, "device": self.input_name(), "count": self.count},
                "obs": {"state": self.cameras.state, "scene": self.cameras.scene},
                "cameras": [{"name": item["name"], "shows": data["cameras"].get(item["name"], ""), "on": item["on"],
                             "standIn": data["standIns"].get(item["name"], ""), "dark": item["name"] in self.dark} for item in self.cameras.items],
                "channels": [saved.get(usb, {"usb": usb, "name": "", "where": "", "camera": ""}) for usb in range(1, self.count + 1)],
                "follow": dict(data["follow"], on=self.on, showing=self.showing or "", why=self.why),
                "model": {"set": self.model_set(), "name": data["model"]["name"], "use": data["model"]["use"] and self.model_set(),
                          "timeoutSeconds": data["model"]["timeoutSeconds"], "instruction": data["model"]["instruction"]},
                "revision": self.revision(),
            }

    def change(self, asked):
        """Do what a page asked: {"channel": ...}, {"camera": ...}, {"follow": ...} or {"model": ...}.
        Raises MixerError with a sentence when it is not something the page may set. The file is
        saved before following is switched."""
        if not isinstance(asked, dict) or len(asked) != 1 or next(iter(asked)) not in ("channel", "camera", "follow", "model"):
            raise MixerError("Send one of channel, camera, follow or model.")
        (kind, given), = asked.items()
        with self.lock:
            data = json.loads(json.dumps(self.data))
            names, switch = self.cameras.names(), None
            if kind == "channel":
                given = _fields(given, ("usb", "name", "where", "camera"), "channel")
                usb = given.get("usb")
                if type(usb) is not int or not 1 <= usb <= self.count:
                    raise MixerError(f"The mixer sends {self.count} channel{'' if self.count == 1 else 's'}, and that is not one of them.")
                was = next((c for c in data["channels"] if c["usb"] == usb), {"usb": usb, "name": "", "where": "", "camera": ""})
                now = dict(was, **{name: given[name] for name in ("name", "where", "camera") if name in given})
                if now["camera"] not in [""] + names + [was["camera"]]:
                    raise MixerError("That is not one of the cameras in the OBS scene.")
                data["channels"] = [c for c in data["channels"] if c["usb"] != usb] + ([now] if now["name"] or now["where"] or now["camera"] else [])
            elif kind == "camera":
                given = _fields(given, ("name", "shows", "standIn"), "camera")
                name = given.get("name")
                if name not in names or not ({"shows", "standIn"} & set(given)) or not all(isinstance(given.get(k, ""), str) for k in ("shows", "standIn")):
                    raise MixerError("That is not one of the cameras in the OBS scene.")
                if "shows" in given:
                    data["cameras"][name] = given["shows"]
                    if not given["shows"].strip():
                        del data["cameras"][name]
                if "standIn" in given:
                    if given["standIn"] not in [""] + names + [data["standIns"].get(name, "")] or given["standIn"] == name:
                        raise MixerError("Pick another camera in the OBS scene to show in its place.")
                    data["standIns"][name] = given["standIn"]
                    if not given["standIn"]:
                        del data["standIns"][name]
            elif kind == "follow":
                given = _fields(given, tuple(follow.DEFAULTS) + ("on",), "follow")
                if "on" in given and not isinstance(given["on"], bool):
                    raise MixerError("Following is switched with true or false.")
                if "rest" in given and given["rest"] not in [""] + names + [data["follow"]["rest"]]:
                    raise MixerError("That is not one of the cameras in the OBS scene.")
                for name, value in given.items():
                    if name != "on" and not follow.setting(name, value):
                        raise MixerError(SETTING_WORDS[name])
                switch = given.get("on")
                data["follow"].update({name: value for name, value in given.items() if name != "on"})
            else:
                given = _fields(given, ("use", "timeoutSeconds", "instruction"), "model")
                if given.get("use") is True and not self.model_set():
                    raise MixerError("No local model is set in the mixer file, so there is none to switch on.")
                wait = given.get("timeoutSeconds", 1)
                if not follow.number(wait) or not TIMEOUT[0] <= wait <= TIMEOUT[1]:
                    raise MixerError(f"The wait for the model must be from {TIMEOUT[0]} to {TIMEOUT[1]} seconds.")
                data["model"].update(given)
            try:
                data = validate(data)
            except MixerError as error:   # said to a person on the page, so without the file's own prefix
                words = str(error)[len("mixer: "):] if str(error).startswith("mixer: ") else str(error)
                raise MixerError(words[:1].upper() + words[1:] + ".") from None
            if data != self.data:
                save(self.path, data)
                self.data = data
        if switch is not None:
            self.switch(switch)


class Server(kit_remote.Server):
    """The phone remote's server, for its pairing: the token, and the line about a device that has none."""
    mixer = None
    streams = 0
    streams_lock = threading.Lock()

    def unpaired(self, address, wrong):
        """The phone remote's line about a device with no token, written through Mixer.tell so that none is written while stopping."""
        with self.unpaired_lock:
            now = time.monotonic()
            if now < self.unpaired_next:
                return
            self.unpaired_next = now + kit_remote.UNPAIRED_LINE_EVERY
        self.mixer.tell(f"A device at {address} called with {'a wrong' if wrong else 'no'} pairing token and was refused. "
                        "To pair it, open the whole address above on it, including the part after the #.")


class Handler(kit_remote.Handler):
    """The phone remote's handler, for its answers' headers and its pairing check, with this program's own calls."""
    server_version = "KitMixer"

    def _none(self, path):
        return self._json(405 if path in CALLS else 404, {"error": "There is no such call."})

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path.startswith("/api/"):
            if not self._paired():
                return
            if path == "/api/mixer":
                return self._json(200, self.server.mixer.view())
            if path == "/api/mixer/levels":
                return self._levels()
            if path == "/api/mixer/preview":
                mixer = self.server.mixer
                if not mixer.acting.acquire(blocking=False):
                    return self._send(204, b"", "application/json")
                try:
                    frame = mixer.cameras.preview()
                finally:
                    mixer.acting.release()
                if frame is None:
                    return self._send(204, b"", "application/json")
                return self._json(200, frame)
            return self._none(path)
        if path == "/":
            return self._send(302, b"", "text/plain", [("Location", PAGE)])
        if path in FILES:   # only an exact name from FILES is served, so no path can reach another file
            name, content_type = FILES[path]
            try:
                return self._send(200, (ROOT / name).read_bytes(), content_type)
            except OSError:
                pass
        self._send(404, b"Not found.\n", "text/plain; charset=utf-8")

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if not path.startswith("/api/"):
            return self._send(404, b"Not found.\n", "text/plain; charset=utf-8")
        if not self._paired():
            return
        if path != "/api/mixer":
            return self._none(path)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= MAX_BODY:
                raise ValueError
            asked = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, RecursionError):
            self.close_connection = True
            return self._json(400, {"error": "Send one change as JSON."})
        try:
            self.server.mixer.change(asked)
        except MixerError as error:
            return self._json(400, {"error": str(error)})
        except OSError:
            return self._json(500, {"error": "The mixer file could not be written, so that was not saved."})
        self._json(200, self.server.mixer.view(look=False))

    def do_PUT(self):
        path = self.path.split("?", 1)[0]
        if not path.startswith("/api/"):
            return self._send(404, b"Not found.\n", "text/plain; charset=utf-8")
        if self._paired():
            self._none(path)

    def _levels(self):
        """Every channel's level and held peak, as server-sent events: at each new reading that differs from the last one sent, and once a second all the same."""
        server, mixer = self.server, self.server.mixer
        with server.streams_lock:
            if server.streams >= MAX_STREAMS:
                return self._json(503, {"error": "Too many pages are reading the levels."})
            server.streams += 1
        try:
            self.close_connection = True
            self.send_response(200)
            for name, value in (("Content-Type", "text/event-stream"), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Connection", "close")):
                self.send_header(name, value)
            self.end_headers()
            sent, at = None, 0.0
            while not mixer.stopping.is_set():
                message = json.dumps(mixer.reading())
                if message != sent or time.monotonic() - at >= 1.0:
                    self.wfile.write(b"data: " + message.encode("utf-8") + b"\n\n")
                    self.wfile.flush()
                    sent, at = message, time.monotonic()
                with mixer.news:
                    mixer.news.wait(0.25)
                if kit_remote.gone(self.connection):
                    return
        except OSError:
            pass  # the page closed
        finally:
            with server.streams_lock:
                server.streams -= 1


def closed_stdin():
    """Wait until standard input closes. It reads the descriptor itself: a thread left waiting
    inside sys.stdin's own reader stops Python from shutting down cleanly."""
    try:
        while os.read(0, 4096):
            pass
    except OSError:
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lan", action="store_true", help="answer phones on the same network (default: this computer only)")
    parser.add_argument("--port", type=int, default=8780, help="port to listen on (default 8780)")
    parser.add_argument("--file", type=Path, default=PATH, help="the streamer's file (default: obs/pages/media/mixer.json)")
    parser.add_argument("--connection-file", type=Path, default=ROOT / "obs/pages/media/connection.js", help="where OBS's port and password are read from")
    parser.add_argument("--token-file", type=Path, default=ROOT / "obs/pages/media/remote.json", help=argparse.SUPPRESS)
    parser.add_argument("--feed-file", type=Path, help=argparse.SUPPRESS)              # for the tests: see Feed
    parser.add_argument("--exit-with-stdin", action="store_true", help=argparse.SUPPRESS)  # for the tests: stop when standard input closes
    args = parser.parse_args()

    # Control + C, or another program asking this one to stop, only leaves a note, which the wait at
    # the end of main() looks at. Python's own way, an exception raised wherever the program happens
    # to be, can land inside the starting of a thread and end the program with an error instead of
    # the clean way out below, which hides the cameras.
    asked_to_stop = []
    for name in ("SIGINT", "SIGTERM"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: asked_to_stop.append(True))

    try:
        obs_port, password = kit_remote.load_connection(args.connection_file)
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        print(f"OBS's connection details were not found in {args.connection_file}.\n"
              "Close OBS and run Install Streamer Kit first. It turns on OBS's WebSocket server and saves the port and password there.")
        return 1
    try:
        data = load(args.file)
    except MixerError as error:
        print(f"The mixer file {args.file} is not valid, so this did not start and the file was left as it is.\n{error}")
        return 1
    try:
        server = Server(("0.0.0.0" if args.lan else "127.0.0.1", args.port), Handler)
    except OSError as error:
        print(f"Port {args.port} could not be opened ({error.strerror or error}). Is this already running? Try --port with another number.")
        return 1
    token = kit_remote.load_saved(args.token_file)[0]   # the phone remote's token; its other settings are left as they are
    server.token = token
    obs = kit_remote.Obs(obs_port, password, allowed=REQUESTS)
    mixer = server.mixer = Mixer(args.file, data, obs, Feed(args.feed_file) if args.feed_file else Ffmpeg(data["mixer"]["device"]))
    port = server.server_address[1]

    lines = ["Streamer Kit mixer channels", f"  On this computer: http://127.0.0.1:{port}{PAGE}#{token}"]
    if args.lan:
        address = kit_remote.lan_address()
        if address:
            lines.append(f"  On your phone:    http://{address}:{port}{PAGE}#{token}")
        else:
            lines.append("  This computer has no network address right now, so a phone cannot reach it.")
        lines.append("  The phone must be on the same Wi-Fi. Traffic to it is plain HTTP: someone watching that Wi-Fi could")
        lines.append("  copy the address and switch following on or off. They could not learn the OBS password or the model key.")
    else:
        lines.append("  Only this computer can open it. Start with --lan to use a phone on the same Wi-Fi.")
    lines.append("  The part after # pairs a device, and it is the phone remote's. Treat the address like a password.")
    device = data["mixer"]["device"]
    if args.feed_file:
        lines.append("  Mixer: the levels are read from a file, for a test.")
    elif not device:
        lines.append(f"  No mixer is named yet, so no channel is shown. Put its name under mixer.device in {args.file}; obs/README.md says how to find it.")
    elif capture_command("ffmpeg", device) is None:
        lines.append("  Hearing the mixer is written for macOS only so far, so no channel is shown on this computer.")
    elif not shutil.which("ffmpeg"):
        lines.append("  ffmpeg is not installed, so the mixer cannot be heard and no channel is shown. Install ffmpeg; it is looked for again every few seconds.")
    else:
        lines.append(f'  Mixer: listening for "{device}". The page says whether it is heard.')
    mixer.cameras.read()
    scene, found = data["cameraScene"], mixer.cameras.names()
    if mixer.cameras.state == "connected":
        lines.append(f'  Cameras: the OBS scene "{scene}" holds {len(found)}' + (": " + ", ".join(found) + "." if found else ". Add your cameras to it."))
    elif mixer.cameras.state == "no-scene":
        lines.append(f"  This OBS has no scene named {scene}. Make it, add your cameras to it, and put it in the Worship scene; obs/README.md has the steps.")
    elif mixer.cameras.state == "password":
        lines.append("  OBS refused the password. Close OBS and run Install Streamer Kit again, then restart this.")
    elif mixer.cameras.state == "failed":
        lines.append("  OBS answered but could not list the cameras. It may still be starting; the page asks again.")
    else:
        lines.append(f"  OBS is not answering on port {obs_port}. Open OBS; this connects by itself when it is up.")
    model = data["model"]
    if not (model["address"] and model["name"]):
        lines.append("  Model: none is set, so cameras are picked at random.")
    elif mixer.key is None:
        lines.append("  Model: the key file named in the mixer file could not be read, so the model is not used and cameras are picked at random.")
    else:
        lines.append(f'  Model: "{model["name"]}" on this computer. It is asked only while the page has it switched on.')
    lines.append("  Following is off. Switch it on from the page.")
    print("\n".join(lines) + "\n\nPress Control + C to stop.", flush=True)
    obs.tell = mixer.tell
    left = threading.Event()   # standard input closed: the program that started this one has gone
    if args.exit_with_stdin:
        threading.Thread(target=lambda: (closed_stdin(), left.set()), daemon=True).start()
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    try:
        mixer.start()
        serving.start()
        while not asked_to_stop and not left.is_set():
            time.sleep(0.1)   # a signal ends the sleep early
    finally:
        # The way out: the cameras are hidden and the threads joined, whatever else is asked meanwhile.
        if serving.is_alive():
            server.shutdown()
        mixer.stop()
        server.server_close()
        obs.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
