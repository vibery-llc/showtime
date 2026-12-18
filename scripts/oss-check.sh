#!/bin/bash
# Checks a checkout before it is published: no secrets, and no site-specific details.
#
#   scripts/oss-check.sh [path]          path defaults to the repo root
#
# Secrets: runs gitleaks over the files (https://github.com/gitleaks/gitleaks).
# Site details: reads one extended regex per line from $OSS_DENYLIST (default ~/.showtime-oss-denylist)
# and fails if any tracked file matches. Keep that list outside the repo, since its lines are the
# details (addresses, hostnames, logins, names) that must not be published.
# Exits 1 if anything is found or a check could not run.
root="${1:-$(git rev-parse --show-toplevel)}"
list="${OSS_DENYLIST:-$HOME/.showtime-oss-denylist}"
found=0
if command -v gitleaks >/dev/null; then
  gitleaks dir --no-banner "$root" || found=1
else
  echo "gitleaks is not installed, so secrets were not checked." >&2; found=1
fi
if [ -f "$list" ]; then
  pattern=$(grep -vE '^\s*(#|$)' "$list" | paste -sd'|' -)
  if [ -n "$pattern" ]; then
    # git grep exits 0 on a match, 1 on no match, and higher on an error such as a bad regex.
    git -C "$root" grep -nIE "$pattern"; status=$?
    if [ $status -eq 0 ]; then found=1
    elif [ $status -ne 1 ]; then echo "The denylist check failed (git grep exit $status)." >&2; found=1; fi
  fi
else
  echo "No denylist at $list, so site details were not checked." >&2; found=1
fi
[ $found -eq 0 ] && echo "Nothing found."
exit $found
