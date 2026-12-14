# V9 round 3 (Opus REJECT of zstack/v9 7e8643d69; round 3207b0870..7e8643d69)

Work on branch zstack/v9 from 7e8643d69; first `git merge --no-edit origin/zstack/pr-next` (the stage-2 integration branch).
Every earlier finding is fixed and bites. The rejection is about Q103's own cutoff (ThreshSpots3DOn).

## Must fix
1. Nothing tests that the new cutoff is applied and saved when the user edits it. Each of these left 69 targeted tests green:
   - M20 review/features/home/cell_gating/controller.py:1965: the new box's editingFinished connected to
     _on_threshold_edit_finished(_c, "count") (the edit then silently does nothing);
   - M21 controller.py:1076: cell_gating_on_threshold_spots3d_on_change without its _cell_gating_sync_gate_state /
     _cell_gating_persist_params calls;
   - M22 review/persistence/cell_gating.py:61: thresh_spots3d_on= dropped from save_to_pipeline_info.
   Also green against wider sets: M11 (restore_gating_block no longer clears it), M16 (_recalculate_threshold no longer reloads
   it), M17 (cell_gating_apply_persisted_state no longer loads it).
   Needed: one test that builds the table through _cell_gating_build_channel_controls in a volume ctx, types into the
   ThreshSpots3DOn box, fires editingFinished (stub progress_jobs.run_in_background to run on_done), and asserts both
   thresh_spots3d_on in pipeline_info.json and that the voxel cutoff did not move; then a restore that puts the value back in
   the box. Each of M20, M21, M22, M11, M16, M17 must then fail a test with an AssertionError — run each and report.
2. M10: deleting thresh_spots3d_on=existing_ts3 at review/data/auto_threshold.py:560 leaves everything green; the voxel twin
   fails tests/test_gating_state_count_persistence.py::test_the_auto_threshold_rebuild_preserves_count_cutoffs. Extend that test.
3. Duplication (the user's rule): the ThreshCountOn code is copied, not shared:
   channel_state_controller.py:1224 get_thresh_spots3d_on (= 1203 get_thresh_count_on), :1391 set_thresh_spots3d_on (= 1373),
   cell_gating/controller.py:591 load (= 578), :1076 change handler (= 1056), :1952 _add_spots3d_cell (= count cell block
   1919-1944), :670 loop in _cell_gating_sync_gate_state, persistence/cell_gating.py:330 parse loop, domain/gating_state.py:208
   ts3_out loop, metric_registry.py:223 count_metric_of_column repeating cutoff_kind_for_column (205-207); and two rosters
   describing the same banks: _GATING_EDIT_KINDS (channel_state_controller.py:1407) and _THRESHOLD_COLUMNS (controller.py:1092).
   Share one per-bank table and parameterise these sites by kind (count / spots3d), so a future cutoff is one table row.
   Keep behaviour identical for ThreshCountOn (its existing tests must stay green).

## Should fix
4. review/data/dataset_dims.py:35 dataset_is_volume was loosened only for two test stubs (test_metric_registry.py
   ::test_adding_a_metric_flows_everywhere, test_refresh_metric_combo_for_channel.py::test_refresh_repopulates_every_property_combo_with_intensity_metrics).
   Give those stubs a dataset slot and revert the production loosening.
5. M18: removing (rt.thresh_spots3d_edits, spots_keys) from _drop_edits_without_a_row (controller.py ~1999) stays green; add a
   volume case to test_cell_gating_rebuild_keeps_edits_alive.py::test_a_channel_that_leaves_the_table_takes_no_dead_edit_with_it.
   (After item 3 this may be one table walk; the test still needs the volume case.)
6. review/features/batch_export/controls.py:245: a greyed 'smFISH Spots (3-D)' in a volume dataset says NO_SMFISH ("This channel
   has no smFISH spot count.") even for a channel with a count; use the band's NO_COLUMN_TIPS table (NO_SPOTS3D_TIP).
7. In a volume dataset the band's quick-edit edits the voxel cutoff but is captioned "ON spots" (on_cutoff_caption) with
   ON_COUNT_TIP ("spot count"), while Cell Gating heads it "voxel count". PROPOSE words (e.g. "ON voxels" and a tooltip naming
   the voxel count) and implement them, listing them verbatim in your report as needing the user's approval.

Pre-existing, not this row's: tests/test_auto_threshold_pass.py::test_the_batched_local_rerun_* (AttributeError
'_BatchedRemoteProcess' object has no attribute '_output_filter') — report whether they still fail after the merge of pr-next; do not fix.

Report: commits, tests run (ALLWELL_TEST_WORKERS=1 scripts/test.sh, files only), each mutation and the test it failed, new user-visible words verbatim.

## User ruling (tracker §8a Q109)
Item 7's words approved as written: caption "ON voxels" (voxel count in a volume dataset only) and ON_VOXELS_TIP as implemented in e8bc5585e.
