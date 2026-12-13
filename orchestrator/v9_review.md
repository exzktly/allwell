# V9 review REJECT of zstack/v9 3207b0870 (verbatim reviewer report)

REJECT — V9 at `3207b0870` (branch `zstack/v9`, built on `8b6c6d102`)

The core of the row is sound: `spot_counts_3d`, the worker's volume branch, the two columns, and the 2-D CSV staying byte-identical. But the commit breaks 10 existing tests, offers its new metric on pages where it draws an empty plot, and leaves gaps in the tests and the spec that have to be closed before merge.

**Findings (each must be fixed before merge)**

1. **The change breaks 10 fast-lane tests, all of which pass on `8b6c6d102`.** I checked by running the same files on the base: 109 passed.
   - `review/core/z_note.py:51`: `getattr(ctx.state.channel, "active_metric", "")` only guards the attribute lookup. A ctx whose `state` has no `channel` raises `AttributeError: 'types.SimpleNamespace' object has no attribute 'channel'`. This takes down 8 tests in `tests/test_zstack_mixed_wells.py` (band line, saved note, cell export header, heat map) and `tests/test_home_collect.py::test_the_plot_note_s_measured_on_line_reads_the_loaded_record_and_opens_no_file`.
   - `tests/test_zstack_frame_reads_name_a_view.py::test_every_door_call_names_its_view` (the T3 guard) fails on 2 sites:
     - `review/features/smfish/controller.py::read_volume_arrays` (the `read_stack` call, line 51);
     - `review/features/smfish/worker.py::_process_well.<lambda>@77`. Turning the plane-0 read into a lambda changed the site's qualname, so the guard no longer recognises it.
   - Neither failure is in the worker's report, which says only "UI lane and full-app files not run".

2. **Duplication (user rule).** `controller.read_volume_arrays` (controller.py:42–52) and the worker's volume branch (worker.py:72–90) are the same logic written twice: read both members with `read_member_bytes`, `read_stack`, cast to float32, refuse on a shape mismatch. The worker already imports from `smfish.controller`, so it can call one shared helper. The report gives no reason why it cannot. Folding them together also fixes the second T3 site.

3. **Scatter's aggregate view and Batch Export's scatter both break on the new metric.** This is the report's "Not done #1", and it is this row's defect: the row added `smFISH Spots (3-D)` to `metric_options`, which Scatter's axes use (`scatter/_axes.py:77`).
   - Reproduced: `compose_scatter_agg_stat(ctx, "MCHERRY", "smFISH Spots (3-D)")` gives `'Mean Fluorescence MCHERRY (smFISH Spots (3-D))'`.
   - `parse_statistic` (`scatter/collect.py:440–466`) splits that at the last `" ("` into the label `3-D)`, which is no metric. The channel then parses as `'mcherry (smfish spots (3-d))'`, and the column becomes `mcherry (smfish spots (3-d))_mean_intensity`, which does not exist. The plot is empty.
   - Batch Export's scatter (`scatter_panel.py:386`) goes through the same function.
   - Even with the parsing fixed, the value would go down the "mean above the ON cutoff" path, not the smFISH path, which only knows `smfish_count` (collect.py:529, 541).
   - Statistics: `stats/controller.py:258` labels `smfish_count` "(spots)" but has no branch for the new metric. That one is cosmetic; it falls back to `split_metric_col`'s "(3-D spots)".

4. **Line and Bar plots don't show "(voxels)".** This is "Not done #2", and it is this row's own spec point 4. `populate_metric_combo` fills `_metric_cb` (registered at `lineplot/tab_view.py:74`) and `_metric_cb_bar` (`barplot/tab_view.py:89`) from bare `METRIC_ORDER` labels. So in a volume dataset those two live combos read "smFISH Count" while the Plotting band reads "smFISH Count (voxels)". README and ARCHITECTURE both say the Property list shows the "(voxels)" form.

5. **The page's two Apply-global-threshold changes are untested (CLAUDE.md §7.7 #1, §7.8 rule 3).** In a worktree of HEAD I made two edits together:
   - removed `volume=dataset_is_volume(ctx)` from `tab_view._smfish_apply_to_all`, so a volume dataset is counted on page 0;
   - made `_spots_title` always return the 2-D title.

   All 127 smFISH tests (19 files) stayed green. Every new worker test calls `apply_global_threshold_async(volume=True)` directly, never through the tab, which is the app's real path. One test needs to drive the real tab (or at least `_smfish_apply_to_all`) and assert the `volume` value that reaches the worker, plus the title text.

6. **The page title blocks the UI thread.** `_spots_title` calls `whole_cell_totals`, a 3-D connected-component labelling of the whole stack, on every `_smfish_redraw`: a LUT drag release, an overlay toggle, a threshold change. Nothing is cached.
   - Measured: a 20×1024×1024 stack with 200 cells takes 2.5 s per call. A real 2048² × 40-plane frame will take several times that.
   - Fix: cache per (frame, threshold), or compute off the UI thread (CLAUDE.md §5).

7. **The ThreshCountOn cutoff is applied to a second scale.** This is a §7.11 question for the user, and the row must ask it rather than settle it silently.
   - The new metric is declared with `kind="count"`, so `cutoff_kind_for_column("…_smfish_spots3d")` returns `CUTOFF_COUNT`, and `metric_has_own_cutoff` is true.
   - Fraction-on, Events and "mean above threshold" for 3-D spots are therefore judged against the same per-channel ThreshCountOn the user set for `smfish_count`, which in a volume dataset counts voxels. That is a different scale, and the plot shows nothing wrong.
   - Either give the new metric its own cutoff, or put the question to the user before merge.

**Lesser findings (fix in the same round)**

- `worker.py:446`: the closing message gives the uncounted cells' reason as "no smFISH or mask image … or one that could not be read". A pair skipped for mismatched stack shapes is reported under that wrong reason; README says this message counts those cells.
- `tab_view._spots_title`: when `read_volume_arrays` returns `None` (shape mismatch or a failed read) in a volume dataset, the title quietly falls back to the 2-D form with no totals and no note. That shortfall should be visible on the page, not indistinguishable from a 2-D dataset (CLAUDE.md §7).
- A 2-D dataset's Property lists (band, Statistics, Response, Tracking, Batch Export, Line, Bar) now all contain a greyed "smFISH Spots (3-D)". `NO_SMFISH_TIP` was also reworded for every 2-D smFISH greying ("This channel has no column for this smFISH count."). The spec says the metric is "offered only where its column exists", which reads more naturally as *not listed* in a 2-D dataset. Hiding it or greying it is a decision; whichever is taken should be stated.
- Remaining sites that still special-case the smFISH count by its own name:
  - routed through `channel_supports_metric`: `channel_state_controller.metric_options`, `populate_metric_combo`, `set_band_metric`, `col_for_scatter_axis`, `ChannelState.normalize_metric` / `set_active_channel`, `stats/controller.on_stats_property_change`, `batch_export/base_panel`;
  - **not** routed: `scatter/controller.py:614, 637` and `scatter/collect.py:463, 529–546` (finding 3); `stats/controller.py:258` (label only); `channel_state_controller.py:1403` (the quick-edit count-cutoff retarget still asks `channel_supports_smfish` with `smfish_channels`, so the Stepper retargets ThreshCountOn for spots3d too, tied to finding 7); `cell_gating/controller.py:1886, 1928`, which is count-cutoff territory (finding 7). `home/ratios/tab_view.py:45` `_METRIC_CHOICES` and `image_browser/cell_browser/collect.py:157, 319` are smfish_count-specific by design.
- The pipeline change (`pipeline/zstack_volume.py`: smFISH tokens passed to `correct_volume`, `_smfish` written) is outside V9's **Files** line. It is the step V2's accepted note and docstring assigned to V9, so it is justified, but the orchestrator should record it in §10.16.

**The worker's "Not done" list**

1. **Scatter aggregate parser and stat strings:** this row's defect, must fix (finding 3).
2. **`populate_metric_combo` shows no "(voxels)":** this row's defect, must fix (finding 4).
3. **Tracking mask-edit projector (`_smfish_overlay.py`) counts plane 0:** not this row. A volume run refuses `--track` (`pipeline/cli_args.py:781`, §8a Q37), and mask edits by plane are V5 / L3d, so Tracking can't reach a volume dataset yet. No spec names the projector's 3-D count rule, though. The orchestrator should add it to K's (or V5's) spec so it is not lost.
4. **The smFISH page opens a volume dataset at page 0 because `z_view` raises `NotImplementedError`:** plane navigation in a volume dataset is V5's (§6.14, "Show under Whole volume", `z_view`'s volume branch). V5's **Files** line does not include `review/features/smfish/`, so the orchestrator must assign the smFISH page's Show/chip under volume explicitly (V5 or an H9e follow-up). Within V9, the title saying "this plane" without naming which plane is acceptable for now.

**Checked and found sound**

- Break-it 1 (worker reads page 0 in a volume dataset) fails 5 tests with real AssertionErrors, among them `test_the_worker_reads_whole_stacks_in_a_volume_dataset`: `assert ['0','0'] == ['3','0']`. The spec predicted 1 vs 3; the fixture has no spot on page 0, so 0 is right.
- Break-it 2 (`SPOT_CONNECTIVITY = 1`) fails `test_diagonal_planes_join_into_one_spot` ("…face connectivity would count 2; assert 2 == 1") and the one-plane test. Both undone.
- The spec's two wrong implementations (assigning a spot to the cell holding its first voxel; counting spots per plane) are caught by the boundary test and the three-plane test. Labelling `np.where(above, labels, 0)` keeps cells apart; `ndi.maximum` gives each spot its cell in one pass with no per-cell loop.
- A 2-D dataset's CSV is byte-identical (the test compares exact text). The 2-D worker path is unchanged apart from the lambda. The pipeline's 2-D path is untouched (`smfish_set` changes only in `process_volume_group`), so 2-D labels and images are unchanged.
- No new reader of an image member bypasses the shared reader; `read_stack` is the shared reader, so `test_one_image_reader.py` needs no roster entry. The T3 guard is the one broken (finding 1).
- No silent except; `swallow`/`swallowed` untouched; no hardcoded colours; no Qt or review import on the pipeline side; ruff clean; the guard family is green.
- Mismatched pair: both columns blank and the cells tallied. A cell with no spot gets a measured 0.

**Tests run (all with `ALLWELL_TEST_WORKERS=1`)**

- The row's files plus `test_zstack_smfish`, `test_one_image_reader`, `test_zstack_smfish_filter` and the guard family: 106 passed.
- 160 targeted fast-lane and UI-lane files reaching the changed symbols: 2931 passed, 11 failed, 3 skipped. 10 of the failures are finding 1. The 11th, `test_analyze_phone_view.py::test_progress_on_a_short_screen_fits_the_page_without_scrolling`, passes alone at HEAD and on the base, so it is intermittent under a long serial run, not this row's.
- The every-page render test and full-app files were not run.

**Words that are the user's to approve (listed, not judged)**

- "smFISH Spots (3-D)"
- "smFISH Count (voxels)"
- "Counted in 3-D cells: voxels above the threshold, not comparable with a 2-D run's pixel count."
- "Connected spots in each 3-D cell, each counted once."
- Page title: "Spots above threshold on this plane: n" / "Whole cells, in 3-D: v voxels, s spots (the outlines and circles mark this plane only)"
- Also the worker's own wording: "(3-D spots)" as the stats/scatter column label (`metric_labels.split_metric_col`), "smFISH Spots (3-D)" in `column_label`, and `NO_SMFISH_TIP` "This channel has no column for this smFISH count."

## User rulings (2026-12-13, Q103-Q105)
- Q103: the 3-D spot count gets its OWN per-channel cutoff, set in Cell Gating like the voxel count's. Neither scale is judged against the other's number (fixes finding 7 and the channel_state_controller.py:1403 / cell_gating 1886,1928 retarget sites).
- Q104: in a 2-D dataset 'smFISH Spots (3-D)' is HIDDEN from every Property list (not greyed); restore NO_SMFISH_TIP's earlier wording for 2-D greying.
- Q105: V9's words approved as written.
