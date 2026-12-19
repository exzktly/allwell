# K7 round 2 (Opus REJECT of zstack/k7 ebb2d1b49)

Work on branch zstack/k7 from ebb2d1b49. First `git fetch origin zstack/pr-next && git merge --no-edit origin/zstack/pr-next`.
Follow /tmp/claude-0/s/965629431244/scratchpad/round_brief.md (rules, tests, report). Row K15 round 2 may also touch
review/features/tracking/collect.py (adds WellStatus.untracked); keep your changes there minimal.

Fix every item:
1. Four existing tests fail on the branch and pass on 51f01046a:
   tests/test_tracking_frame_results_are_kept.py (3: they spy on effective_mask.read_label_frame, but track_store._edited_frame
   now calls read_label_stack — move the spy to the reader actually used; keep the tests' purpose: the frame cache and that a
   failed read is never kept) and tests/test_track_feature_removable.py::test_a_test_that_stays_names_the_feature_only_where_the_roster_says_how_it_copes
   (add tests/test_zstack_tracking_review_store.py to TESTS_THAT_NAME_THE_FEATURE with how it copes).
2. The inspector's "of N" is false on a cut dataset: editor_inspector_view.py ~834 uses frame_load.dataset_depth(ctx) = the run
   block's planes_total = HELD pages (z block {'handling':'volume','planes_total':5,'plane_indices':[1,3,5,7,9]} gives
   "plane 10 of 5"). Use the Z bar's rule: add a small public helper in review/domain/z_view.py beside _total_against (the
   acquired total via dataset_dims.source_planes(ctx), None when unknown) and call it; omit "of N" when None. Replace
   test_the_editors_inspector_asks_the_stores_scale_and_the_z_bars_depth with one on a cut fixture and NO monkeypatch of the depth.
3. Motility 3-D paths untested: (a) motility_compute.display_msd's 3-D branch (`if units.distances_3d and "msd_um2" ...`) and
   (b) collect_motility passing three_d= to track_speeds. Add a value test for each (both mutations must fail). Pick ONE scale
   source for the page: well_msd uses units.um_per_px while path_um/step_um use the record's parameters["um_per_px"]
   (track_store.record_scales) — use the record's as-run scale everywhere on this page, with a test that the two cannot disagree.
4. Duplication: (a) units_compute.plane_number_of re-writes round-half-up (math.floor(z + 0.5)) owned by
   pipeline/zstack_cells.measured_centre_plane — call it, then pipeline.zstack.plane_number. (b) read_label_stack copies
   read_label_frame's zip open and range(depth) fallback: share the open/held code with read_label_frame and take the plane
   indices from pipeline.zstack.held_planes (with the dataset's kept planes) for an untagged stack, or write the reason not.
5. Run the touched UI files with the UI lane's files that read the tracking table header (the reviewer says `scripts/test.sh --ui`
   is owed; do NOT run the whole lane — run only the tracking-related UI files listed in tests/_lanes.py UI_LANE_FILES).
Run: the new file, test_tracking_frame_results_are_kept, test_track_feature_removable, test_tracking_motility,
test_tracking_units, test_tracking_editor_inspector (and siblings you touch), the guard family, ruff.
