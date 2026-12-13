# Brief: fix a native crash (segfault) in the fast lane that blocks PR #1415's CI

You are a Sonnet implementer. Work in your worktree on branch `zstack/crash-fix`, created from `origin/zstack/pr-next`
(git fetch origin zstack/pr-next; git checkout -b zstack/crash-fix origin/zstack/pr-next). Commit and push each commit
to origin zstack/crash-fix. Never open a PR. Read CLAUDE.md §2 (rules 1 and 5 of "Five things keep the fast lane fast"),
§5, §7.3, §7.7, §7.10 #7 first.

## The crash (established by measurement, not inference)
- CI fast lane part 2 (ALLWELL_SHARD=2/2) hangs at 99% until the 20-minute cap because an xdist worker segfaults
  ("[gwN] node down: Not properly terminated"); the lane then waits for ever.
- Faulthandler (per worker) shows the crash at `tests/test_tracking_editor_messages.py:41`, the autouse fixture
  `app_sheet`'s `app.setStyleSheet(theme.qss())`, in the setup of
  `test_the_two_cell_view_is_whole_in_the_280_px_column[Merge-labels0]`. setStyleSheet re-polishes every live widget.
- **It reproduces on origin/main (810f2f35f) too, deterministically, with two files in one process:**
  `ALLWELL_TEST_WORKERS=0 scripts/test.sh tests/test_control_band_widget.py tests/test_tracking_editor_messages.py`
  → exit 139. Each file alone passes. Excluding that file's last three tests (`-k "not two_cell_view and not
  merge_sentence and not real_editor"`) passes. A different, disjoint set of 9 files
  (test_scatter_density_gating, test_batch_export_axes_and_cells, test_focus_setting_reaches_the_pipeline,
  test_zstack_unmeasured, test_focus_distribution, test_a_focused_button_shows_a_ring, test_plot_members,
  test_field_quality_reaches_the_review_pane, test_well_token_single_parser) followed by the same file also crashes,
  so test_control_band_widget is one trigger, not the only one.
- Reverting widgets/control_band.py and widgets/control_band_form.py to origin/main's did NOT stop the crash.
- Reproduce with CI's fonts as well: FONTCONFIG_FILE=/tmp/claude-0/s/965629431244/scratchpad/cifont/fonts.conf
  MATPLOTLIBRC=/tmp/claude-0/s/965629431244/scratchpad/cimpl. A per-worker faulthandler plugin is at
  /tmp/claude-0/s/965629431244/scratchpad/fhplug/fh_per_worker.py (use with PYTHONPATH=<that dir> and `-p fh_per_worker`;
  it writes into scratchpad/fh/). Do not commit it.

## What to do
1. Find what is left alive in a broken state that setStyleSheet then touches. Likely shapes: a widget left by a test
   whose C++ object was deleted but is still reachable (a Python-owned QLayoutItem wrapper, §7.10 #7), an event filter
   object outliving its target, a widget the autouse reaper skipped (not a top-level), or the test's own fixture
   building a widget with no qtbot ownership. Get a native stack (gdb is acceptable if installed: `gdb -batch -ex run -ex bt
   --args python -m pytest ...` run from scripts/test.sh's environment) to name the Qt frame.
2. Fix the cause where it lives (app code or test helper), not by removing the style-sheet call, not by reordering tests,
   not by skipping. If the defect is in app code a user can reach, say so.
3. Add a regression test that crashes (or fails) without the fix — proven by reverting the fix — in the fast lane.
4. Verify: the two-file reproduction passes; the 9-file reproduction passes; the guard family as a set; `ruff check .`;
   then the CI-style shard: `ALLWELL_FULL_LANE=1 ALLWELL_SHARD=2/2 ALLWELL_TEST_WORKERS=2 FONTCONFIG_FILE=... MATPLOTLIBRC=...
   scripts/test.sh --no-ui` (this one shard only, ~15 min; it is the one exception to "never a whole lane" for this task).
Report: the cause (established vs inferred, with the stack), the fix (file:line), the regression test and its proof, every
command and result.
