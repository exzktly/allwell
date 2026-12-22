ACCEPT, with one condition: the merge must carry a one-line test fix (B1 below). Nothing in R30's own code blocks.

# R30 round 6 review: the per-cell 3-D inspector (f047730e2 merged with origin/zstack/stage3 bd81900cc)

Reviewed tree: f047730e2 with `git merge origin/zstack/stage3` (bd81900cc) on top, committed locally as 5aa9d6f8b in
/home/user/allwell/.claude/worktrees/r30rev6. Nothing was pushed.

## Merge conflicts and how each was resolved
1. `review/core/side_views_figure.py` (`draw_side_views`). r30 changed the figure size to `fig.bbox.size`, because a SubFigure
   has no size in inches. stage3 added `inks = _inks(inp)` and `fig.patch.set_facecolor(inks.bg)`. Resolution keeps both:
   `fw, fh = (float(v) for v in fig.bbox.size)`, then `inks = _inks(inp)` and `fig.patch.set_facecolor(inks.bg)`. No other
   `get_size_inches` remains in the file.
2. `tests/_spec_pages.py` `WALK_EXEMPT`. Kept both entries: `review.features.cell_inspector.controls` (r30) and
   `review.features.tracking._film_side_view` (stage3).
3. `_Docs/Markdowns/ARCHITECTURE.md`. Kept both bullets: "The per-cell 3-D inspector" (r30) and "Side views on the
   Playground" (stage3).
4. `_Docs/Markdowns/Z_STACK_TRACKER.md`. Took stage3's R17b, R18 and R31 rows and r30's R30 row.
- `tests/_page_tour.py` and `tests/test_every_page_renders.py` merged automatically. Both the side-views stops (`SIDE_STOP`)
  and the Planes strip stops (`STRIP_STOP`, `_planes_strip`) are present.
- `tests/test_side_views_page.py` merged automatically. It uses only `_held(w)[...]`; `side_data` appears nowhere in the tree.

## Findings that block the merge
**B1. A test broken by the merge (not by R30's code).**
- Where: `tests/test_cell_inspector_compute.py:92`, `test_an_unknown_scale_draws_unit_voxels_and_says_so`.
- Evidence: it passed at f047730e2 (the record `fast-f047730e2-…results` says `passed`) and fails on the merged tree.
- Cause: stage3 (R17b/R31) changed `review/domain/side_views.stretch_lines`. When the Z step is recorded and the pixel size
  is not, the head is now `PIXEL_SIZE_UNKNOWN` ("Pixel size unknown: planes drawn ×N", then "true: X µm per plane").
  `SPACING_UNKNOWN` is used only when the step itself is unknown. The fixture `fx.cell(um_per_px=None)` has
  `um_per_plane=2.0`.
- What the merged figure draws: `'Pixel size unknown: planes drawn ×2\ntrue: 2.0 µm per plane…'`. That is correct under
  stage3's rule. Only the test's expected string is stale.
- Fix: one line, saved at /tmp/claude-0/s/965629431244/scratchpad/r30rev6/merge_test_fix.diff. The asserted text becomes
  `f"Pixel size unknown: planes drawn ×{plan.factor}"`. With the fix, the file gave 17 passed on the merged tree.
- Apply it in the merge commit that lands R30 on stage3.

## Low findings and follow-ups (none blocks)
- **L1. Timepoint normalising costs time on the GUI thread.** `domain/image_identity.py:684`: `cell_row_mask` now runs
  `normalize_tp` over every row (finding 11's fix), on top of the per-row `normalize_fov` it already had. The Scatter
  popup's `_refresh_show_track` (`review/features/scatter/cell_viewer_view.py:287`) calls `tracking.track_of` on the GUI
  thread for each pick. Measured: 0.18 s for a 100,000-row well and 0.04 s for 20,000 rows. Follow-up: normalise the column's
  unique values and map them back.
- **L2. The test for a Scatter Plot held during a load does not cover the redraw that ends the hold.**
  `tests/test_scatter_show_cell_through_the_real_page.py::test_show_cell_while_the_plots_are_held_says_it_waits_and_does_not_redraw`
  calls `real(ctx)` itself after `plot_hold.release`. It proves the focus is set and a redraw rings the cell. It does not
  prove that releasing the hold triggers that redraw. That is the hold mechanism's job, not R30's.
- **L3. A remembered focus can outlive the pick that set it.** After a Scatter pick, the hidden card keeps `_pending` set
  to the picked cell. Any later showing of the card then reads that cell. It is always the app's focused cell, so this
  follows Q203. It is only a note.
- **L4. One over-long comment line.** In `review/features/cell_inspector/controller.py` at about line 62, the
  `open_inspector` comment runs past the file's usual width. Cosmetic.

## The previous review's 11 findings: each checked by running it
Each fix was checked by a mutation, run in a separate scratch worktree of the merged tree and reverted afterwards. All 14
mutations made a test fail with an AssertionError:

| # | Mutation | Test that failed (AssertionError) |
|---|---|---|
| 1 | N2: renderer `missing = []` | `test_a_cell_the_run_s_table_has_no_row_for_says_so_on_the_figure_and_the_card`, `test_the_renderer_says_a_missing_row_only_when_the_row_is_missing` |
| 1 | N1: `_standing` drops NO_RUN_ROW | `test_a_cell_the_run_s_table_has_no_row…` (message `''`) |
| 2/9 | P1: `_read_pending` without `isVisible()` | `test_a_scatter_pick_keeps_the_scatter_popup…` (`[2] == []`), `test_a_focus_while_the_card_is_hidden…` |
| 2/9 | P3: `showEvent` never reads a pending focus | `test_a_focus_while_the_card_is_hidden…` ("never happened") |
| 2/9 | P4: an older pending focus is kept | `test_a_newer_focus_replaces_one_still_waiting…` (`2 == 1`) |
| 3 | D: `_on_dataset` without `st.request += 1` | `test_a_new_dataset_during_a_read_drops_the_read` (`_loaded` not None) |
| 4 | I: `render_with_service` without `or not png` | `test_saved_plots_render_service.py` (2 cases) |
| 5 | H1: no `plots_held` branch | `test_show_cell_while_the_plots_are_held…` |
| 6 | S1: `show_cell` does not redraw | `test_show_cell_rings_exactly_the_asked_cell…` (NOT_PLOTTED) |
| 7 | C1 / C2: Save / Show in Scatter Plot always enabled | `test_save_and_scatter_are_offered_only_with_something_to_act_on…` |
| 8 | F1: Show in Scatter Plot clears the message | `test_show_in_scatter_keeps_the_flat_field_shortfall_on_the_card` |
| 10 | G1: `reload` keeps `_gap` | `test_a_stage_reload_after_a_gap_step_clears_the_gap_line` |
| 11 | T1: `cell_row_mask` compares the timepoint as text | `test_cell_row_mask_compares_the_field_and_the_timepoint_normalised` |

- **Finding 2, against the ruling.** The Scatter popup keeps the Detail tab and the card reads only while shown
  (`_on_focus` → `_pending` → `_read_pending`; `showEvent`). This matches the coordinator's ruling and Q203/Q208. *Inspect
  cell* (`open_inspector`) still reads at once.
- **The side effect on Tracking.** `tracking.track_of` now normalises timepoints too. The lane ran every Tracking test that
  reaches it, and all passed: `test_tracking_page` 41, `test_tracking_motility` 49, `test_tracking_edit_path` 21,
  `test_zstack_tracking_film` 22, plus `test_track_end_to_end`, `test_tracking_show_track` and `test_cell_inspector_track`
  in the baseline run (37 passed).
- **Duplication.** None found. The row lookup goes through the shared `cell_row_mask`, and `track_of` and `row_of` both
  call it. Timepoints are compared by the app's one `normalize_tp`.
- **Wording.** Not held over (pre-approved): `NO_RUN_ROW`, `PLOT_HELD`, `NOTHING_TO_SAVE`, `NO_CELL_SHOWN`.

## Runs, all at merged commit 5aa9d6f8b (f047730e2 + stage3 bd81900cc)
- **Whole fast lane** (`scripts/test.sh` with no file arguments, `ALLWELL_TEST_WORKERS=1`, through `gate.sh --heavy`):
  - The change scope chose the whole lane because `pyproject.toml` differs.
  - Run 1 settled 13,236 tests with 0 failures. Its background job then hit the 30-minute background time limit, which
    killed it.
  - Run 2 finished it with `ALLWELL_RESUME=1`: 8,836 tests, 1 failed (B1), 8,825 passed, 10 skipped.
  - `lane_status.py`: 22,051 of 22,052 settled across both runs; the one failure is B1. That includes the guard family,
    `test_deferred_imports`, `test_monolith_budgets`, the move-down ratchets, `test_hardcoded_tokens`,
    `test_manual_render` and every whole-tree `_repo_scan` guard.
- `ruff check .`: all checks passed.
- **Baseline** of `test_saved_plots_render_service`, `test_scatter_show_cell_through_the_real_page`,
  `test_cell_inspector_track`, `test_track_end_to_end` and `test_tracking_show_track`: 37 passed.
- **B1 fix** applied to the merged tree: `test_cell_inspector_compute.py`, 17 passed.
- **Not run:** the every-page tour and full-app (`-m ""`) files.
