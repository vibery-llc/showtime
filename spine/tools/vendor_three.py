#!/usr/bin/env python3
"""Builds the one three.js file the Stage look loads: obs/pages/vendor/three.iife.min.js.

It downloads the pinned three package from npm, checks the download against the pinned
integrity value, and bundles its module build with a pinned esbuild into one classic script
that sets the global THREE. A classic script is needed because OBS opens the pages from file://,
where module imports fail. Beside the script it writes three's MIT licence
(LICENSE-three.txt) and a record of the pin and the script's sha256 (three.json).

This is the only step that uses the network, and it runs on a maintainer's machine. The built
file is committed, so the pages and the installer never download anything.

Run: python3 tools/vendor_three.py     (needs Node for npx; change PIN to move to a new version)
"""
import base64
import hashlib
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "obs/pages/vendor"
SCRIPT = "three.iife.min.js"
LICENCE = "LICENSE-three.txt"
RECORD = "three.json"

# The pin. "integrity" is the value npm publishes for this version's tarball
# (https://registry.npmjs.org/three/0.187.0, dist.integrity).
PIN = {
    "package": "three",
    "version": "0.187.0",
    "tarball": "https://registry.npmjs.org/three/-/three-0.187.0.tgz",
    "integrity": "sha512-Qiu7R+Cmh8CstZsY1uJOSWnVlfo7ZtNLV7mF8Jltk3LB3AtDu9cRZlcnRKkAk8Y4z6KKw35z7Y7Urd7jWY8etA==",
    "esbuild": "0.28.2",
    "licence": "MIT",
}
# The module build and the file it imports, as they are named inside the tarball.
SOURCES = ("package/build/three.module.js", "package/build/three.core.js")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def main():
    print(f"Downloading {PIN['tarball']}")
    with urllib.request.urlopen(PIN["tarball"], timeout=120) as response:
        tarball = response.read()
    found = "sha512-" + base64.b64encode(hashlib.sha512(tarball).digest()).decode("ascii")
    if found != PIN["integrity"]:
        sys.exit(f"The download does not match the pin.\n  pinned {PIN['integrity']}\n  found  {found}")

    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as archive:
            licence = archive.extractfile("package/LICENSE").read()
            for name in SOURCES:
                (work / Path(name).name).write_bytes(archive.extractfile(name).read())
        out = work / SCRIPT
        command = ["npx", "--yes", f"esbuild@{PIN['esbuild']}", "three.module.js", "--bundle", "--format=iife",
                   "--global-name=THREE", "--minify", "--legal-comments=eof", "--log-level=warning", f"--outfile={out.name}"]
        print("Bundling with esbuild " + PIN["esbuild"])
        subprocess.run(command, cwd=work, check=True)
        script = out.read_bytes()

    VENDOR.mkdir(parents=True, exist_ok=True)
    (VENDOR / SCRIPT).write_bytes(script)
    (VENDOR / LICENCE).write_bytes(licence)
    record = dict(PIN, file=SCRIPT, sha256=sha256(script), bytes=len(script))
    (VENDOR / RECORD).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {SCRIPT} ({len(script)} bytes, sha256 {record['sha256']}), {LICENCE} and {RECORD} in {VENDOR.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
