# Brief: fix the 9 slow-lane failures on main (run 48917290987, main 810f2f35f)

You are a Sonnet implementer. Work in your worktree on a NEW branch `claude/slow-lane-fixes-1212`
created from `origin/main` (git fetch origin main; git checkout -b claude/slow-lane-fixes-1212 origin/main).
Commit as you go and push to origin `claude/slow-lane-fixes-1212` (git push -u origin claude/slow-lane-fixes-1212)
after every commit. Do NOT open a pull request. Do not touch version.py.

Read CLAUDE.md first (sections 2, 5, 7, 7.3, 7.7, 7.8). These are FULL-APP tests: run each file alone with
`ALLWELL_TEST_WORKERS=1 scripts/test.sh <file> -m ""` — one or two files per invocation, never a lane, never a bare pytest.
Logs: `gh api repos/exzktly/allwell/actions/jobs/<job id>/logs` (job ids below).

Failing tests (all fail on main 810f2f35f):
| job | test | error |
|---|---|---|
| 150447358765 | tests/test_a_closed_review_app_is_freed.py::test_a_window_closed_mid_drain_builds_nothing_after_it_is_gone | AssertionError: assert <[RuntimeError('Internal C++ object (ReviewApp) already deleted.')...] |
| 150447358765 | tests/test_stats_groups_need_no_focus.py::test_the_rail_keeps_the_shared_picker_on_a_single_statistics_pane | 0 pickers on the rail; expected one |
| 150447359003 | tests/test_playground.py::test_ctxbar_threshold_box_reflects_set_value | assert False |
| 150447359003 | tests/test_playground.py::test_ctxbar_threshold_box_loads_saved_value | assert False |
| 150447359003 | tests/test_track_feature_removable.py::test_a_tree_with_the_feature_deleted_runs_the_app_the_form_the_tools_and_every_surviving_test_that_could_name_it | a surviving test skipped for a reason other than the missing section: ['no ruff bin…'] (slow, ~8 min; note branch claude/kind-hypatia-zqnzam commit 8b6c6d102 already copies .claude/hooks into that test's tree — read it; port only if it is the same cause) |
| 150447359044 | tests/test_scatter_modes_fill_the_inspector.py::test_a_mode_change_drops_the_other_mode_s_pages_from_the_data_tab | the Cells mode's Timepoints page is still under Points |
| 150447359066 | tests/test_nanowell_page_app.py::test_group_by_and_colour_by_are_one_setting_on_the_page_and_the_plotting_band | ValueError: too many values to unpack (expected 1) |
| 150447359066 | tests/test_phone_layout_snapshot.py::test_phone_layout_shows_what_the_baseline_recorded | scenarios only now: review/Tracking/Divisions, Lineage, Motility, ... |
| 150447359166 | tests/test_cell_browser_tab.py::test_cell_browser_click_sets_normalized_timepoint | assert ([]) |

For each: reproduce locally first. Then decide, per CLAUDE.md §6 "A failing test may be asserting the bug" and §7.8:
is the APP wrong (fix the app) or is the TEST stale against a deliberate change (find the commit with git log -S / git log -- <file>,
and update the test to the new intended behaviour, saying which commit in the commit message)? Never loosen an assertion to get green,
never skip or delete a test. For a snapshot baseline, regenerate only if the new scenarios are intended (find the commit that added them) and say so.
If a failure does not reproduce locally, say so with the command and output; do not guess.

Before finishing: the guard family as a set (CLAUDE.md §2 list), `ruff check .`, and each fixed file once more.
Report: per test — cause (established vs inferred), fix, commit, the command you ran and its result; anything left unfixed and why.
