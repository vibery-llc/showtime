#!/bin/bash
# Builds the public copy of SHOWTIME: the product code only, with no git history.
#
#   scripts/make-public-tree.sh <dest>
#
# Copies the tracked files under spine/, tracks/, app/ and scripts/ plus LICENSE, and installs
# README.public.md as README.md. The booth scripts, .planning/ and DECISIONS.md are site and
# planning records and stay in the private repository. Then runs scripts/oss-check.sh on <dest>.
set -euo pipefail
dest="${1:?usage: make-public-tree.sh <dest>}"
root="$(git rev-parse --show-toplevel)"
[[ -e "$dest" && -n "$(ls -A "$dest")" ]] && { echo "error: $dest is not empty" >&2; exit 1; }
mkdir -p "$dest"
git -C "$root" archive HEAD spine tracks app scripts LICENSE | tar -x -C "$dest"
cp "$root/README.public.md" "$dest/README.md"
printf '.DS_Store\nnode_modules/\n__pycache__/\ntest-results/\nplaywright-report/\n.build/\nbuild/\n' > "$dest/.gitignore"
git -C "$dest" init -q -b main
git -C "$dest" add -A
"$root/scripts/oss-check.sh" "$dest"
