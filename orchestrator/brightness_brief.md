# Nanowell lane failure at 34b78a6cd: test_nanowell_tile_brightness
Worktree: /home/user/allwell/.claude/worktrees/bright (branch bright, from origin/zstack/pr-next). Push to zstack/bright.

`ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_nanowell_tile_brightness.py -k light_added_toward_the_middle` fails alone (35 s):
  assert (0.056657223796033995 < 0.05), where 0.0566 = max([0.0116, 0.0, 0.0, 0.0, 0.0, 8.4e-06, ...])
The file passes on origin/main (check). Find which commit on zstack/pr-next made it fail: `git bisect run` between origin/main's merge-base with pr-next and HEAD, with the command above as the test (exit 0 pass / 1 fail; skip commits that fail to import with exit 125). Then:
1. Read what the test is for (its docstring) and what the culprit commit meant to change (CLAUDE.md §6 "A failing test may be asserting the bug" — decide whether the test pins a real property the commit broke, or encodes the old behaviour of something the user deliberately changed, e.g. the robust-mesh default background with a µm-scaled radius, the Li/Otsu foreground, the classical 3-D gate).
2. If the commit broke a real property: fix the app so the test passes again without loosening it, and report.
3. If the user's deliberate change legitimately moved a measured number: do NOT loosen the bound yourself — report the culprit, the old and new values, and the property, so the orchestrator can decide (and ask the user if needed).
Run the file, the culprit's own tests, the guard family as a set, ruff; ALLWELL_TEST_WORKERS=1; never bare scripts/test.sh. Commit with full prose ending in the two trailer lines (Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com> / Claude-Session: https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm), push, report.
