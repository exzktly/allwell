# C6 finding — the public CHO whole-volume tracking run segments ~2,085 objects per frame
Worktree: /home/user/allwell/.claude/worktrees/c6d (branch c6d, from origin/zstack/pr-next). Push to zstack/c6d. Read /tmp/claude-0/s/965629431244/scratchpad/e2e_common.md first.

Run with the real linker (a separate interpreter, never install into ~/.allwell-test-venv):
  ALLWELL_TRACK_PYTHON=/root/.allwell-track-venv/bin/python ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_public_tracking.py -m "" -rfs
Result at 56b005406: 2 passed, 1 failed:
  test_short_volume_tracking_run_is_scored_in_three_dimensions: "the run did not track: skipped: too dense to tile: a 3 × 4 grid still has 2085 cells in one tile, and smaller tiles would be narrower than twice the 64 px overlap"
The max-projection cases track. Earlier measurements of the classical 3-D watershed on CHO (rows P21/P22) gave ~10-13 objects per frame, so ~2,085 per frame means the whole-volume segmentation over-splits (or something counts voxels/planes as cells) under the current defaults (robust-mesh background with the µm-scaled radius, Li/Otsu switch foreground, h-maxima split scaled to the nucleus diameter, P21 seeds).

1. Reproduce outside the tracker: run the same plate (the test's _Plate/plate.run without --track, --z_handling volume) and print objects per frame and their size distribution. Establish (by running, not reading) which component produces the count: bisect the defaults one at a time (--background_method, --classical_foreground, the split option, --nucleus_diameter_um; read pipeline/cli_args.py for the spellings), and git-bisect across pr-next's merges if needed (the test was green when last run by its author — find that commit in git log of tests/test_zstack_public_tracking.py).
2. Fix the cause in the app if it is a defect (CLAUDE.md §7: say what is established vs inferred). If the fix changes a default the user chose, do NOT change it: report the numbers instead, so the orchestrator can ask the user.
3. Add a guard that fails without the fix: a cheap synthetic-volume test (fast lane) asserting the object count, plus the public test passing with the real linker. Report the public test's printed scores.
Commit, push, report: cause (measured), fix, tests with counts, mutations.
