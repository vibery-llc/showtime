#!/usr/bin/env python3
"""Installs the Streamer Kit into OBS on this computer. Close OBS first.

Double-click "Install Streamer Kit" in the kit folder, or run:  python3 tools/install.py
It puts in the kit's scene collection and profile, adds the Streamer Kit dock (the app, inside
OBS), turns on OBS's WebSocket server if you agree (the kit needs it), and connects the kit to it.
On a Mac it also sets the kit (tools/spine.py) to start when you log in and to start again
within seconds if it ever stops. Anything it replaces is backed up next to the original first.

Options: --yes answers yes to every question. --obs-config PATH installs into another
OBS settings folder (used by tools/test_install.py); with it, nothing is set to start at login
unless --launch-agents PATH names where to write that too. --no-load writes the login item
without starting it now.
"""
import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
NAME = "Streamer Kit"
FILE = "Streamer_Kit"  # how OBS names the files for "Streamer Kit"
DOCK_TITLE = "Streamer Kit"
OLD_DOCK_TITLE = "Kit controls"   # the dock's name before the app replaced it
LABEL = "org.streamerkit.spine"   # the login item's name for launchd
LOGS = Path.home() / "Library/Logs/Streamer Kit"
STAMP = time.strftime("%Y%m%d-%H%M%S")


def obs_config_dir():
    if sys.platform == "win32":
        return Path(os.environ["APPDATA"]) / "obs-studio"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/obs-studio"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "obs-studio"


def obs_is_running():
    try:
        if sys.platform == "win32":
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq obs64.exe", "/NH"], capture_output=True, text=True).stdout
            return "obs64.exe" in out.lower()
        names = ["OBS"] if sys.platform == "darwin" else ["obs"]
        return any(subprocess.run(["pgrep", "-x", n], capture_output=True).returncode == 0 for n in names)
    except OSError:
        return False


def ask(question, yes, default=True):
    if yes:
        return True
    hint = "[Y/n]" if default else "[y/N]"
    answer = input(f"{question} {hint} ").strip().lower()
    return default if not answer else answer.startswith("y")


def backup(path):
    """Copy the file beside itself and return the copy's path. A backup that is already there is
    never written over: a later copy made in the same second or by the same program gets -2, -3, ..."""
    if path.exists():
        copy, n = path.with_name(f"{path.name}.before-kit-{STAMP}"), 1
        while copy.exists():
            n += 1
            copy = path.with_name(f"{path.name}.before-kit-{STAMP}-{n}")
        shutil.copy2(path, copy)
        return copy


# OBS's .ini files are plain "key=value" lines in [sections], UTF-8, sometimes with a BOM.
# Edited line by line so everything else in the file stays exactly as OBS wrote it.
class Ini:
    def __init__(self, path):
        self.path = path
        raw = path.read_bytes() if path.exists() else b""
        self.bom = raw.startswith(b"\xef\xbb\xbf")
        text = raw.decode("utf-8-sig")
        self.newline = "\r\n" if "\r\n" in text else "\n"
        self.lines = text.splitlines()

    def _section(self, name):
        start = next((i for i, l in enumerate(self.lines) if l.strip() == f"[{name}]"), None)
        if start is None:
            if self.lines and self.lines[-1].strip():
                self.lines.append("")
            self.lines.append(f"[{name}]")
            start = len(self.lines) - 1
        end = next((i for i in range(start + 1, len(self.lines)) if self.lines[i].startswith("[")), len(self.lines))
        return start, end

    def get(self, section, key):
        start, end = self._section(section)
        for line in self.lines[start + 1:end]:
            k, sep, v = line.partition("=")
            if sep and k == key:
                return v
        return None

    def set(self, section, key, value):
        start, end = self._section(section)
        for i in range(start + 1, end):
            k, sep, _ = self.lines[i].partition("=")
            if sep and k == key:
                self.lines[i] = f"{key}={value}"
                return
        # After the section's last setting, before any blank line that ends it.
        at = end
        while at > start + 1 and not self.lines[at - 1].strip():
            at -= 1
        self.lines.insert(at, f"{key}={value}")

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        text = self.newline.join(self.lines) + self.newline
        self.path.write_bytes((b"\xef\xbb\xbf" if self.bom else b"") + text.encode("utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--yes", action="store_true", help="answer yes to every question")
    parser.add_argument("--obs-config", type=Path, help="OBS settings folder (default: this computer's)")
    parser.add_argument("--connection-file", type=Path, default=ROOT / "obs/pages/media/connection.js", help=argparse.SUPPRESS)
    parser.add_argument("--launch-agents", type=Path, help="where to write the login item (default: ~/Library/LaunchAgents)")
    parser.add_argument("--no-load", action="store_true", help="write the login item but do not start it now")
    args = parser.parse_args()
    config = args.obs_config or obs_config_dir()
    done = []

    print(f"Streamer Kit installer\n  kit:  {ROOT}\n  OBS settings: {config}\n")
    if not args.obs_config and obs_is_running():
        print("OBS is open. Close OBS (File > Exit), then run this again.")
        return 1
    if not config.is_dir():
        print("OBS settings were not found. Open OBS once, close it, then run this again.")
        return 1

    # 1. Scene collection and profile.
    subprocess.run([sys.executable, str(ROOT / "tools/prepare.py")], check=True, capture_output=True)
    scenes = config / "basic/scenes" / f"{FILE}.json"
    if not scenes.exists() or ask(f"OBS already has a \"{NAME}\" scene collection. Replace it with a fresh copy? (yours is backed up)", args.yes, default=False):
        saved = backup(scenes)
        scenes.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "obs/scene-collection/Streamer-Kit.import.json", scenes)
        done.append("Scene collection installed" + (f" (old one kept as {saved.name})" if saved else ""))
    else:
        done.append("Scene collection left as it was")
    profile = config / "basic/profiles" / FILE / "basic.ini"
    if not profile.exists():
        profile.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "obs/profile/basic.ini", profile)
        done.append("Profile installed")
    else:
        done.append("Profile already there, left as it was")

    # OBS 31 and later keep window and dock settings in user.ini; earlier versions in global.ini.
    ini = Ini(config / "user.ini" if (config / "user.ini").exists() else config / "global.ini")
    backup(ini.path)

    # 2. The Streamer Kit dock: the app inside OBS. It replaces the old Kit controls dock, whose
    # page is now the app's Setup tab.
    url = (ROOT / "obs/pages/dock.html").as_uri()
    docks = json.loads(ini.get("BasicWindow", "ExtraBrowserDocks") or "[]")
    # A dock the streamer added by hand under another name counts too: match on the page as well.
    ours = lambda d: d.get("title") in (DOCK_TITLE, OLD_DOCK_TITLE) or d.get("url", "").endswith(("/obs/pages/controls.html", "/obs/pages/dock.html"))
    mine = next((d for d in docks if ours(d)), None)
    if mine:
        mine["url"] = url
        if mine.get("title") == OLD_DOCK_TITLE:
            mine["title"] = DOCK_TITLE
    else:
        mine = {"title": DOCK_TITLE, "url": url, "uuid": uuid.uuid4().hex}
        docks.append(mine)
    docks = [d for d in docks if d is mine or not ours(d)]   # one kit dock, never two
    ini.set("BasicWindow", "ExtraBrowserDocks", json.dumps(docks))
    done.append("Streamer Kit dock added: the app inside OBS (find it under Docks if it is hidden)")

    # 3. Open on the kit next time.
    if ask(f"Open OBS on the {NAME} scenes and profile next time?", args.yes):
        file_value = ini.get("Basic", "SceneCollectionFile") or ""
        ini.set("Basic", "SceneCollection", NAME)
        ini.set("Basic", "SceneCollectionFile", FILE + (".json" if file_value.endswith(".json") or not file_value else ""))
        ini.set("Basic", "Profile", NAME)
        ini.set("Basic", "ProfileDir", FILE)
        done.append("OBS will open on the Streamer Kit")
    ini.save()

    # 4. OBS's WebSocket server, which Kit controls talks to.
    socket_path = config / "plugin_config/obs-websocket/config.json"
    socket = json.loads(socket_path.read_text(encoding="utf-8")) if socket_path.exists() else {}
    if not socket.get("server_enabled"):
        if ask("Turn on OBS's WebSocket server so Kit controls can work? It asks for a password, which this sets up for you.", args.yes):
            backup(socket_path)
            socket.update(server_enabled=True, auth_required=True)
            socket.setdefault("server_port", 4455)
            if not socket.get("server_password"):
                socket["server_password"] = secrets.token_urlsafe(12)
            socket.setdefault("first_load", False)
            socket_path.parent.mkdir(parents=True, exist_ok=True)
            socket_path.write_text(json.dumps(socket, indent=4), encoding="utf-8")
            done.append("WebSocket server turned on")
        else:
            done.append("WebSocket server left off: Kit controls cannot connect until you turn it on")
    if socket.get("server_enabled"):
        # The dock reads this file to connect by itself. It stays on this computer, in a
        # folder Git ignores, and holds the same password OBS keeps in its own settings.
        connection = args.connection_file
        connection.parent.mkdir(parents=True, exist_ok=True)
        password = socket.get("server_password", "") if socket.get("auth_required", True) else ""
        connection.write_text(
            "// Written by tools/install.py so Kit controls connects by itself. Local only; Git ignores it.\n"
            f"window.KIT_CONNECTION = {json.dumps({'port': int(socket.get('server_port', 4455)), 'password': password})};\n",
            encoding="utf-8")
        done.append("Kit controls will connect by itself")

    # 5. Start at login, and again if it stops.
    if sys.platform == "darwin" and (args.launch_agents or not args.obs_config):
        done.append(login_item(args.launch_agents or Path.home() / "Library/LaunchAgents", load=not args.no_load))

    print("\n".join("  - " + line for line in done))
    print("\nDone. Open OBS. Then, in the Streamer Kit dock, open Setup > Camera and pick your camera.")
    return 0


def python():
    """The python3 for the login item: Homebrew's stable link when there is one, so a Python
    upgrade does not leave the item pointing at a folder that is gone; else this one."""
    for link in ("/opt/homebrew/bin/python3", "/usr/local/bin/python3"):
        if os.path.exists(link) and os.path.realpath(link) == os.path.realpath(sys.executable):
            return link
    return sys.executable


def login_item(folder, load=True):
    """Write the launchd login item that runs the kit at login and starts it again within a few
    seconds if it stops, and start it now unless load is False. Returns the line to print."""
    import plistlib
    LOGS.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = Path(folder) / f"{LABEL}.plist"
    item = {
        "Label": LABEL,
        "ProgramArguments": [python(), str(ROOT / "tools/spine.py"), "--lan"],
        "WorkingDirectory": str(ROOT),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 5,
        "ProcessType": "Interactive",
        "StandardOutPath": str(LOGS / "spine.log"),
        "StandardErrorPath": str(LOGS / "spine.log"),
        # ffmpeg, which hears the mixer, is usually in Homebrew's folder, which launchd does not search.
        "EnvironmentVariables": {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin", "STREAMER_KIT_LOG": str(LOGS / "spine.log"), "PYTHONUNBUFFERED": "1"},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    backup(path)
    with open(path, "wb") as out:
        plistlib.dump(item, out)
    log = LOGS / "spine.log"
    os.close(os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600))   # the log holds the app's address with the token
    os.chmod(log, 0o600)
    if not load:
        return f"Set to start at login ({path}); not started now"
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], capture_output=True)   # an older copy, if one is loaded
    # bootout returns before the old copy has gone, and bootstrap fails (error 5) until it has: wait, then try a few times.
    for _ in range(50):
        if subprocess.run(["launchctl", "print", f"{domain}/{LABEL}"], capture_output=True).returncode != 0:
            break
        time.sleep(0.1)
    for attempt in range(5):
        started = subprocess.run(["launchctl", "bootstrap", domain, str(path)], capture_output=True, text=True)
        if started.returncode == 0:
            break
        time.sleep(1)
    if started.returncode != 0:
        return f"WARNING: set to start at login, but it could not be started now ({started.stderr.strip() or started.returncode}). Log out and in, or run Open Streamer Kit."
    return f"Running now, and set to start at login and again if it stops. Its log: {LOGS / 'spine.log'}"


if __name__ == "__main__":
    sys.exit(main())
