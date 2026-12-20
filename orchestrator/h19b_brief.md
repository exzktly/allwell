# H19 round 2: the window contexts that still leak (tracker row H19, "Still owed")

Work ONLY in /home/user/allwell/.claude/worktrees/h19b (branch h19b from origin/zstack/pr-next 583585ccd).
Push: timeout 110 git push origin h19b:zstack/h19b . Rules: round_brief.md. Read the H19 row, commits 539bb707b and
602dbf60c (the first round's two weak-dict fixes and tests/test_a_page_the_inspector_dropped_is_not_kept.py), and the
first worker's scratch tools in /tmp/claude-0/h19scr/ (per-file RSS plugin, gc census, referrer walks) — reuse them.

Task: windows (ViewerContext + EventBus) still survive after their tests in the cell browser and cell gating test files and
tests/test_every_band_spec_shows_its_state_in_the_phone_sheet.py (3-14 per file, solo). gc referrers found no Python
holder; suspect: a core.worker_bridge.WorkerBridge whose queued signal never arrives, its closure holding on_done and
through it the context; other candidates: QTimer.singleShot closures, connections to QApplication-level signals
(focusChanged, screen changes, styleChanged), QThreadPool runnables, a class-level cache/registry, functools.lru_cache on a
method (holds self).
1. Find the holder for each leaking file (gc.get_referrers chains, objgraph-style back-ref walks written by hand, or
   by bisecting the file's tests and deleting suspects one by one). Report the chain.
2. Fix it in the app if a user's session would leak the same way (closing a window, loading another dataset);
   in the test fixture only if it is test-only. A test per fix in the shape of the existing collected-window test
   (a window built, closed, gc'd, ref() is None), watched failing without the fix.
3. Re-measure: live contexts after each file solo, and one chunk's peak (same chunk and order as round 1: files 330-546;
   round 1 measured 3,572 MB). Do not attack the one-time parse/import costs; state them.
Constraints: one pytest at a time, ALLWELL_TEST_WORKERS=0/1, stop a run passing 5 GB, never bare scripts/test.sh.
Run touched files + guard family as a set + ruff. Report: holder chains, fixes, tests, numbers before/after.
