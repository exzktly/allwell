# K10 round 3 (Opus review of zstack/k10 a12a6bd17: ACCEPT WITH SMALL FIXES)

Work on zstack/k10 from a12a6bd17. First merge origin/zstack/pr-next (resolve conflicts by editing markers). Do all six.

1. BLOCKING. tests/test_track_feature_removable.py::test_a_test_that_stays_names_the_feature_only_where_the_roster_says_how_it_copes
   fails: 'tests/test_zstack_tracking_review.py' (created by K10) imports review.features.tracking but is not in
   TESTS_THAT_NAME_THE_FEATURE (~line 394) and does not cope with the feature being deleted. Make it cope the way the other
   rows of that roster do (read how they skip when the feature is absent; e.g. analyze.tracking_hook.tracking_in_build or an
   importorskip on review.features.tracking) and add the roster row with the reason. Run that test file and the file itself.
2. BLOCKING in substance. In tests/test_zstack_tracking_review.py, `zip(result.rows, records)` (~lines 139, 209, 227) stops at
   the shorter list, so returning no rows (mutation: in remeasure_compute.remeasure, `if int(rec["nucleus_id"]) not in ids:` ->
   `if True:`) or dropping id 3 leaves the cut test and the seeded-focus test green. Assert the exact id list before each loop
   (`assert [r["nucleus_id"] for r in result.rows] == wanted`) or use zip(..., strict=True) plus that assertion. Prove both
   mutations now fail THESE tests with an AssertionError.
3. The fixture's z block (~line 104) sets planes_total 19 beside plane_indices [0,6,12,18]; a real run writes
   planes_total = plate_depth(well_zips) (process_microscopy.py ~2802), the member's page depth (7 here). Build the block the way
   the pipeline does: z_block_for_run(vars(args), planes_total=plate_depth(find_well_zips(in_dir)), z_step_um=..., plane_kept=
   plate_kept(...)) (read process_microscopy for the exact call). Re-run M5 (plan at the field's depth instead of _plate_depth):
   the cut test should now tell them apart if the depths plan differently; if they still plan identically, say so and why.
4. The "step entered" parametrisation enters --z_step_um equal to the record's (CUT_STEP 0.5), so ignoring the entered step
   (volume_measure options z_step_um=None) stays green. Enter a step that differs from the record's and assert the number that
   follows from it; prove the mutation fails.
5. review/features/tracking/_remeasure_reads.py:111-115 `_plate_depth`: when the block has no planes_total it plans at the
   field's own depth, a substitution the run itself never makes (plan_volume(depth=None) falls back to the record's kept_depth).
   Return None and let plan_volume apply the run's rule. Test: a block without planes_total plans as the run would (spy on
   plan_volume's depth argument being None, or assert the planned scale equals the run's).
6. ARCHITECTURE.md ~18984 says "a caller that reads a volume's labels as a ZYX stack arrives with K7 and K8, and until then ...".
   Rewrite as a running description with no tracker row ids and no "until": say no caller hands the reader a stack today and
   name what would have to change (the projector's / track_store._edited_frame's read of a plane-less label frame).

Out of scope (note only): no test pins smfish_tokens in the 2-D re-measure correction (mutation M12 green, predates K10).
