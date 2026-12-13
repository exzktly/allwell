# R23 round 3 (re-review: ACCEPT WITH SMALL FIXES of zstack/r23 135b33cbd)

Merge origin/claude/kind-hypatia-zqnzam into zstack/r23 first. ALLWELL_TEST_WORKERS=1, scripts/test.sh only, no whole
lane, no git checkout/reset in mutation proofs (copy and restore from a backup).

1. `flatfield_field_for` (review/.../renderer.py ~line 417) runs on the GUI thread. Under the basic flat-field model with
   Best-focus plane it takes about 56 s for 8 frames x 11 planes x 2048^2 (the cost is best_focus_index). CLAUDE.md §5:
   never block the UI thread. Move the build off the thread with core.worker_bridge.run_off_thread, the way the Playground
   builds its references; the redraw shows "Building flat-field preview…" meanwhile and repaints when it lands. A test
   asserts the GUI thread returns before the build finishes (a slow stub builder) and the result is drawn when it does.
2. The "Flat-field preview unavailable…" status is never cleared on a cache hit or a later success. Clear it; a test sets
   a failure, then a success, and asserts the status is gone.
3. `estimate_basic_flatfield` returning None while frames are present, and empty_well with no blanks, are cached as None
   silently, and a key whose build fails is rebuilt on every redraw. Cache the failure with its reason (shown once in the
   status line, per §7: degraded output must say so) and do not rebuild until the key changes. Tests for both.
4. Optional, if small: drop the unused well/fov/tp parameters of reference_array, and make `_sharpest_read` use the
   member's own plane_indices rather than the dataset-wide kept planes (a test on a dataset whose timepoints keep
   different planes).

Prove item 1 and item 3 by mutation (undo the fix, watch the new test fail with an AssertionError). Run the R23 test files,
the Playground/flat-field tests, the guard family; ruff. Commit, push to zstack/r23, hand back with commit id, the
mutations' failure messages and counts.
