#!/usr/bin/env python3
"""Runs tools/spine.py against a stand-in OBS (tools/fake_obs.py) and a made-up level feed, and
checks what the one program adds to the Stage app and the mixer: one address and token for both,
following by scene, health, the list of actions, the journal and the dock's address. It never
connects to this computer's OBS or opens an audio device, and every file it uses is in a
temporary folder. Exits 1 on any failure.

Run: python3 tools/test_spine.py
"""
import http.client
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import fake_obs

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "fake-OBS-pass-spine-47"
CAMS = "Worship cams"
CAMERAS = ["Wide", "Keys", "Desk"]
ADDRESS = re.compile(r"http://([0-9.]+):(\d+)/obs/pages/stage\.html#(\S+)")
failures, started = [], []


def check(ok, message):
    print(("ok    " if ok else "FAIL  ") + message)
    if not ok:
        failures.append(message)


def until(test, wait=6.0, every=0.05):
    deadline = time.time() + wait
    while time.time() < deadline:
        if test():
            return True
        time.sleep(every)
    return bool(test())


class Obs(fake_obs.FakeObs):
    def __init__(self):
        super().__init__(PASSWORD)
        assert self.port != fake_obs.OBS_PORT
        self.add_cameras(CAMS, CAMERAS)
        self.add_cameras("Worship", [CAMS, "Worship page"], enabled=(CAMS, "Worship page"))
        self.pictures = {name: (120, 90, 60) for name in CAMERAS}
        started.append(self)

    def on(self):
        return [item["source"] for item in self.cameras[CAMS] if item["enabled"]]


class Spine:
    def __init__(self, tmp, name, obs, mixer_file=None, channels=None):
        self.folder = Path(tmp) / name
        self.folder.mkdir()
        (self.folder / "connection.js").write_text("window.KIT_CONNECTION = " + json.dumps({"port": obs.port, "password": PASSWORD}) + ";\n", encoding="utf-8")
        self.mixer_file = self.folder / "mixer.json"
        self.mixer_file.write_text(mixer_file if isinstance(mixer_file, str) else json.dumps(mixer_file or {
            "mixer": {"device": "Test mixer"}, "follow": {"settleSeconds": 0, "holdSeconds": 0.2, "recentSeconds": 0.5, "rest": "Wide"},
            "channels": channels or [{"usb": 1, "name": "Keys", "where": "", "camera": "Keys"}]}), encoding="utf-8")
        self.feed = self.folder / "feed.json"
        self.feed.write_text(json.dumps({"levels": [-120.0] * 4}), encoding="utf-8")
        self.journal = self.folder / "journal.jsonl"
        started.append(self)
        self.process = subprocess.Popen(
            [sys.executable, str(ROOT / "tools/spine.py"), "--port", "0", "--connection-file", str(self.folder / "connection.js"),
             "--token-file", str(self.folder / "remote.json"), "--mixer-file", str(self.mixer_file), "--journal-file", str(self.journal),
             "--feed-file", str(self.feed), "--exit-with-stdin"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.output, found = "", []
        while True:
            line = self.process.stdout.readline()
            self.output += line
            found += ADDRESS.findall(line)
            if not line or (found and not line.strip()):
                break
        self.host, port, self.token = found[0] if found else ("127.0.0.1", "0", "")
        self.port, self.lines = int(port), []
        threading.Thread(target=lambda: self.lines.extend(iter(self.process.stdout.readline, "")), daemon=True).start()

    def ask(self, method, path, body=None, token=True, headers=None):
        connection = http.client.HTTPConnection(self.host, self.port, timeout=10)
        headers = dict(headers or {})
        if token:
            headers["X-Kit-Token"] = self.token
        if body is not None:
            body = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        raw = response.read() if "event-stream" not in (response.getheader("Content-Type") or "") else b""
        self.answered = response
        connection.close()
        try:
            return response.status, json.loads(raw.decode("utf-8"))
        except ValueError:
            return response.status, None

    def follow(self):
        return self.ask("GET", "/api/mixer")[1]["follow"]

    def health(self):
        return self.ask("GET", "/api/health")[1]

    def stop(self, how=signal.SIGTERM):
        if self.process.poll() is None:
            self.process.send_signal(how)
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        return self.process.returncode


def check_tally(tmp):
    obs = Obs()
    obs.program = "Worship"
    spine = Spine(tmp, "tally", obs, mixer_file={"follow": {"auto": False}})
    def visible():
        report = spine.health()
        return (report.get("follow") or {}).get("worshipOnAir")
    check(until(lambda: visible() is True, wait=7), "enabled nested camera has tally with automatic following off")
    obs.add_cameras("Worship", [CAMS])
    check(until(lambda: visible() is False, wait=7), "hiding the camera scene clears tally without a Program change")
    spine.stop()
    obs.stop()


def main(tmp):
    check_tally(tmp)
    obs = Obs()
    spine = Spine(tmp, "one", obs)

    # ---- one address, one token ----
    check(spine.port > 0 and spine.output.count("http://") == 1, f"it prints one address, the app's ({spine.output.count('http://')} printed)")
    status, state = spine.ask("GET", "/api/state")
    check(status == 200 and state["connected"] and state["live"] == "Starting Soon", "the Stage app's calls answer on it")
    status, view = spine.ask("GET", "/api/mixer")
    check(status == 200 and [c["name"] for c in view["cameras"]] == CAMERAS, "and the mixer's, with the same token")
    check(spine.ask("GET", "/api/mixer", token=False)[0] == 401 and spine.ask("GET", "/api/state", token=False)[0] == 401 and spine.ask("GET", "/api/health", token=False)[0] == 401,
          "a call with no token is refused, for the Stage app, the mixer and health alike")
    check(spine.ask("GET", "/api/ping", token=False)[0] == 200, "ping answers with no token, so the dock can tell it is running")
    spine.ask("GET", "/obs/pages/stage.html", token=False)
    check(spine.answered.getheader("X-Frame-Options") == "SAMEORIGIN", "its pages may be framed by its own pages, for the app's tabs, and by no other site")
    status, _ = spine.ask("GET", "/obs/pages/mixer.html", token=False)
    check(status == 200, "the mixer's page is served from the same address")

    # ---- following by scene ----
    time.sleep(1.2)
    check(spine.follow()["on"] is False, "with Starting Soon on Program, following is off")
    obs.program = "Worship"
    check(until(lambda: spine.follow()["on"] is True), "when Worship goes to Program, following goes on by itself")
    check(until(lambda: obs.on() == ["Wide"]), f"and with nobody playing, the rest camera is shown ({obs.on()})")
    spine.feed.write_text(json.dumps({"levels": [-10.0, -120.0, -120.0, -120.0]}), encoding="utf-8")
    check(until(lambda: obs.on() == ["Keys"]), f"and when the keys play, it cuts to the keys' camera ({obs.on()})")
    obs.program = "Host"
    check(until(lambda: spine.follow()["on"] is False), "when Worship leaves Program, following goes off by itself")
    check(obs.on() == ["Keys"], f"and the camera on screen stays up ({obs.on()})")
    obs.program = "Worship"
    until(lambda: spine.follow()["on"] is True)
    spine.ask("POST", "/api/mixer", {"follow": {"on": False}}, headers={"X-Kit-Source": "deck"})
    time.sleep(1.5)
    check(spine.follow()["on"] is False, "switched off by hand while Worship is on Program, it stays off until Program changes")
    check(until(lambda: any("following is off" in p for p in spine.health()["problems"])), "and health says Worship is on air with following off")
    # Health shows a switch at once, not at the next look, so a deck key pressed twice asks for on, then off.
    spine.ask("POST", "/api/mixer", {"follow": {"on": True}})
    check(spine.health()["follow"]["on"] is True and not any("following is off" in p for p in spine.health()["problems"]), "health shows following switched on at once, and drops the problem")
    spine.ask("POST", "/api/mixer", {"follow": {"on": False}})
    check(spine.health()["follow"]["on"] is False and any("following is off" in p for p in spine.health()["problems"]), "and switched off at once")
    spine.ask("POST", "/api/mixer", {"follow": {"auto": False}})
    obs.program = "Host"
    time.sleep(1.0)
    obs.program = "Worship"
    time.sleep(1.5)
    check(spine.follow()["on"] is False, "with follow.auto off in the file, Program changes switch nothing")
    check(json.loads(spine.mixer_file.read_text())["follow"]["auto"] is False and "on" not in json.loads(spine.mixer_file.read_text())["follow"],
          "follow.auto is saved in the mixer file, and whether following is on never is")
    spine.ask("POST", "/api/mixer", {"follow": {"auto": True, "on": True}})

    # ---- OBS cannot say what a new Program scene holds ----
    obs.add_cameras("Worship + LT", [CAMS], enabled=(CAMS,))
    spine.ask("POST", "/api/mixer", {"follow": {"on": True}})
    obs.failing.add("GetSceneItemList")
    obs.program = "Worship + LT"
    time.sleep(1.5)
    on_while_failing = spine.follow()["on"]
    obs.failing.discard("GetSceneItemList")
    time.sleep(1.5)
    check(on_while_failing is True and spine.follow()["on"] is True,
          "when OBS cannot say what a new Program scene holds, following is left as it is and the scene is asked about again")
    obs.program = "Worship"

    # ---- health ----
    obs.pictures["Desk"] = (9, 8, 7)   # a working camera in a dim room: dark, but not black
    time.sleep(7)
    check(next(c for c in spine.health()["follow"]["cameras"] if c["name"] == "Desk")["picture"] == "picture",
          "a camera in a dim room is not counted black: only one with no feed at all is")
    obs.pictures["Desk"] = (0, 0, 0)
    check(until(lambda: next(c for c in spine.health()["follow"]["cameras"] if c["name"] == "Desk")["picture"] == "black", wait=10),
          "a camera sending only black is marked black")
    report = spine.health()
    check(report["state"] == "warn" and any("Desk" in p and "black" in p for p in report["problems"]) and next(c for c in report["follow"]["cameras"] if c["name"] == "Wide")["picture"] == "picture",
          f"and health warns about it in plain words, while the others have a picture ({report['problems']})")
    check(report["obs"]["connected"] and report["obs"]["live"] == "Worship" and report["follow"]["worshipOnAir"] and report["follow"]["mixer"]["state"] == "listening" and report["app"]["pid"] == spine.process.pid,
          "health says OBS answers, Worship is on air, the mixer is heard, and which process this is")
    # The keys' camera goes black while the keys play: following shows its stand-in, never black.
    spine.ask("POST", "/api/mixer", {"camera": {"name": "Keys", "standIn": "Desk"}})
    obs.pictures["Desk"] = (120, 90, 60)
    spine.ask("POST", "/api/mixer", {"follow": {"on": True}})
    spine.feed.write_text(json.dumps({"levels": [-10.0, -120.0, -120.0, -120.0]}), encoding="utf-8")
    check(until(lambda: obs.on() == ["Keys"]), f"with the keys playing and every camera sending a picture, the keys' camera is up ({obs.on()})")
    obs.pictures["Keys"] = (0, 0, 0)
    check(until(lambda: obs.on() == ["Desk"], wait=10), f"when the keys' camera sends only black, following cuts to its stand-in ({obs.on()})")
    report = spine.health()
    check(any("Keys" in p and "Desk in its place" in p for p in report["problems"]), f"and health says which camera is shown in its place ({report['problems']})")
    obs.pictures["Keys"] = (120, 90, 60)
    check(until(lambda: obs.on() == ["Keys"], wait=10), f"once it sends a picture again, following goes back to it ({obs.on()})")
    spine.feed.write_text(json.dumps({"levels": [-120.0] * 4}), encoding="utf-8")

    # Direct OBS control is the initial state. A stale station cannot override Practice.
    status, brief = spine.ask("GET", "/api/station")
    check(status == 200 and brief["mode"] == "live", "connected stations default to controlling OBS")
    spine.ask("POST", "/api/station", {"command": "mode", "mode": "rehearsal"})
    status, answer = spine.ask("POST", "/api/scene", {"name": "Wide"}, headers={"X-Showtime-Mode": "live"})
    check(status == 409 and "Practice" in answer["error"], "in Practice a stale OBS take is refused")
    status, answer = spine.ask("POST", "/api/scene", {"name": "Wide"})
    check("Practice" not in (answer or {}).get("error", ""), "a take with no mode mark (keys, phone, Stage app) is not")
    spine.ask("POST", "/api/station", {"command": "mode", "mode": "live"})
    status, answer = spine.ask("POST", "/api/scene", {"name": "Wide"}, headers={"X-Showtime-Mode": "live"})
    check("Practice" not in (answer or {}).get("error", ""), "in Live a take marked Live goes through")
    status, _ = spine.ask("POST", "/api/scene", {"name": "Wide"}, token=False, headers={"X-Showtime-Mode": "live"})
    check(status == 401, "and the mode mark needs the pairing token like any take")
    spine.ask("POST", "/api/station", {"command": "mode", "mode": "rehearsal"})

    # ---- actions and the journal ----
    status, listed = spine.ask("GET", "/api/actions")
    check(status == 200 and {"key.press", "rundown.step", "safe.scene", "mixer.change", "show.save", "presentation.change"} <= {a["name"] for a in listed["actions"]},
          "the list of actions names every call that changes something")
    spine.ask("POST", "/api/safe", {}, headers={"X-Kit-Source": "phone"})
    read = lambda: [json.loads(line) for line in spine.journal.read_text(encoding="utf-8").splitlines()]
    until(lambda: any(e["action"] == "safe.scene" for e in read()))   # written just after the answer is sent
    entries = read()
    deck = next((e for e in entries if e["action"] == "mixer.change" and e["source"] == "deck"), None)
    check(deck is not None and deck["status"] == 200 and '"on": false' in deck["asked"] and deck["risk"] == "air",
          "a follow switch from the deck is in the journal: the action, the source, what was asked and the status")
    check(any(e["action"] == "safe.scene" and e["source"] == "phone" for e in entries), "and so is the Safe Scene from the phone")
    check(spine.token not in spine.journal.read_text(encoding="utf-8") and PASSWORD not in spine.journal.read_text(encoding="utf-8"),
          "the journal holds no token and no password")
    check(oct(spine.journal.stat().st_mode & 0o777) == "0o600", "and only this user can read it")
    spine.ask("POST", "/api/safe", {}, token=False)
    time.sleep(0.5)
    check(len(spine.journal.read_text(encoding="utf-8").splitlines()) == len(entries), "a call refused for want of a token is not written down as an action")

    # ---- the dock ----
    written = (spine.folder / "server.js").read_text(encoding="utf-8")
    page_pass, dock = (re.search(rf'"{name}":\s*"([^"]+)"', written).group(1) for name in ("pass", "dock"))
    status, _ = spine.ask("GET", "/dock?pass=" + dock, token=False, headers={"Host": f"127.0.0.1:{spine.port}"})
    location = spine.answered.getheader("Location") or ""
    check(status == 302 and location.startswith("/obs/pages/stage.html?dock=1#") and location.endswith(spine.token), "the dock's address, with the dock secret from server.js, opens the app paired on this computer")
    check(spine.ask("GET", "/dock?pass=" + page_pass, token=False, headers={"Host": f"127.0.0.1:{spine.port}"})[0] == 403 and page_pass != dock,
          "the page pass, which /presentation-output hands to any local caller, does not open it")
    check(spine.ask("GET", "/dock", token=False, headers={"Host": f"127.0.0.1:{spine.port}"})[0] == 403 and spine.token not in (spine.answered.getheader("Location") or ""),
          "without the pass it hands out nothing")
    check(spine.ask("GET", "/dock?pass=wrong", token=False, headers={"Host": f"127.0.0.1:{spine.port}"})[0] == 403, "nor with a wrong pass")
    check(spine.ask("GET", "/dock?pass=" + dock, token=False, headers={"Host": "evil.example"})[0] == 403, "and refuses a call that names another host, pass or not")

    # ---- Setup: Kit controls, served to this computer with the token ----
    status, _ = spine.ask("GET", "/obs/pages/controls.html?token=" + spine.token, token=False, headers={"Host": f"127.0.0.1:{spine.port}"})
    check(status == 200, "Setup (Kit controls) is served to this computer with the token")
    connection = http.client.HTTPConnection("127.0.0.1", spine.port, timeout=10)
    connection.request("GET", "/obs/pages/controls.html?token=" + spine.token)
    page = connection.getresponse().read().decode("utf-8")
    connection.close()
    check('window.KIT_CONNECTION = {"port": ' + str(obs.port) in page and "<details" in page, "with OBS's connection put in the page, so it connects with nothing typed")
    check(spine.ask("GET", "/obs/pages/controls.html", token=False, headers={"Host": f"127.0.0.1:{spine.port}"})[0] == 403, "without the token it is refused")
    check(spine.ask("GET", "/obs/pages/controls.html?token=" + spine.token, token=False, headers={"Host": "evil.example"})[0] == 403, "and so it is for a call naming another host")
    check(spine.ask("GET", "/obs/pages/controls.html?token=" + spine.token, token=False, headers={"Host": f"127.0.0.1:{spine.port}", "Origin": "https://evil.example"})[0] == 403,
          "and for a call from another site")

    # ---- stopping ----
    until(lambda: len(obs.on()) == 1)
    code = spine.stop()
    check(code == 0 and len(obs.on()) == 1 and "Traceback" not in spine.output + "".join(spine.lines), f"stopped while following, it exits cleanly and leaves one camera up ({code}, {obs.on()})")

    # ---- started while Worship is on air, and switched on by hand before the first look ----
    obs4 = Obs()
    obs4.program = "Worship"
    live = Spine(tmp, "live", obs4)
    check(until(lambda: live.follow()["on"] is True), "started while Worship is on Program, following goes on by itself")
    live.stop()
    obs5 = Obs()
    early = Spine(tmp, "early", obs5)
    early.ask("POST", "/api/mixer", {"follow": {"on": True}})   # at once, before the first look at Program
    time.sleep(2.0)
    check(early.follow()["on"] is True, "switched on by hand just after it starts, with Starting Soon on Program, following stays on")
    early.stop()

    # ---- a mixer file that is not valid ----
    obs2 = Obs()
    broken = Spine(tmp, "broken", obs2, mixer_file='{"follow": {"thresholdDb": 99}}')
    status, _ = broken.ask("GET", "/api/state")
    check(status == 200, "with a mixer file that is not valid, the Stage app still runs")
    status, answer = broken.ask("GET", "/api/mixer")
    check(status == 503 and "not running" in answer["error"], "the mixer's calls say it is not running, and why")
    check(until(lambda: any("mixer is not running" in p for p in broken.health()["problems"])), "and health says so")
    broken.stop()

    # ---- a rest camera that is not in OBS ----
    obs3 = Obs()
    gone = Spine(tmp, "gone", obs3, mixer_file={"follow": {"rest": "Balcony"}})
    check(until(lambda: any('"Balcony"' in p for p in gone.health()["problems"])), "a rest camera that is not in the camera scene is named in health")
    gone.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        try:
            main(tmp)
        finally:
            for thing in started:
                try:
                    thing.stop()
                except Exception:
                    pass
    print(f"\n{len(failures)} failed" if failures else "\nAll spine checks passed")
    sys.exit(1 if failures else 0)
