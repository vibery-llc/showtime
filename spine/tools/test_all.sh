#!/bin/bash
# Runs each Python test file of the spine and its browser tests. The release checks (check.py,
# test_install.py) and the landing page tests stay in streamer-kit with the installer and site.
# Exits 1 if any of them fails, after running them all. Run from anywhere: tools/test_all.sh
cd "$(dirname "$0")/.." || exit 1
failed=()
for name in test_remote test_show test_rundown test_follow test_mixer test_presentations test_presenter test_prop_follow test_spine test_decide test_station test_live_loudness test_board_listen test_signal_character test_bible; do
  echo "== tools/$name.py"
  if ! python3 -B "tools/$name.py" >"/tmp/kit-$name.$$.log" 2>&1; then
    failed+=("tools/$name.py")
    grep -E "^FAIL|Error|Traceback" "/tmp/kit-$name.$$.log" | head -20
  fi
  tail -1 "/tmp/kit-$name.$$.log"
  rm -f "/tmp/kit-$name.$$.log"
done
echo "== suggested takes (node --test)"
node --test test/takes.test.mjs >/dev/null || failed+=("test/takes.test.mjs")
echo "== director shadow decisions"
node --test tools/director/shadow.test.mjs || failed+=("tools/director/shadow.test.mjs")
echo "== browser tests (Playwright)"
if [ ! -d node_modules/@playwright/test ]; then
  CI=true npm ci || failed+=("npm ci")
fi
npx playwright test --reporter=dot || failed+=("playwright")
if [ ${#failed[@]} -gt 0 ]; then
  echo; echo "FAILED: ${failed[*]}"; exit 1
fi
echo; echo "Everything passed."
