#!/bin/bash
# The heavy runs, one after another, each through the gate with its own basetemp.
cd /home/user/allwell/.claude/worktrees/r17b
S=/tmp/claude-0/s/965629431244/scratchpad/r17bfix
G="/tmp/claude-0/s/965629431244/scratchpad/gate.sh --heavy"
export ALLWELL_TEST_WORKERS=1
run() { local n=$1; shift; echo "=== $n: $*"; timeout 5400 $G scripts/test.sh "$@" --basetemp=$S/bt-$n -p no:cacheprovider -q 2>&1 | grep -v "waiting for a test slot" | tail -25; }
run 20 tests/test_playground.py tests/test_playground_frame_source.py -m ""
run 21 tests/test_tracking_editor_app.py tests/test_zstack_tracking_app.py -m ""
run 22 tests/test_app_smoke.py -m ""
run 23 tests/test_every_page_renders.py -m "" -k "stacks-desk or stacks-phone-upright or tracked-volume-desk or tracked-volume-phone-upright"
run 24 --ui
run 25
