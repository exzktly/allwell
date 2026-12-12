# I12b round 2 fixes (review REJECT of zstack/i12b 617ed4af8)

First merge origin/claude/kind-hypatia-zqnzam (3701b0264; P13 landed: recorded plane indices are acquisition's).

1. Depth means KEPT depth everywhere: z_record_differences (util/acquisition_record.py ~571) must compare
   len(z_plane_indices_kept) if kept else z_planes, the same count source_z_line shows. A cut dataset (11 cut to 5)
   against a 5-plane one: no warning, both lines "5 Z-planes". A cut (5 of 11) against an uncut 11: warns, and the
   merged timepoint must not claim 11 planes kept for wells holding 5 (null the differing keys, as now). Tests for
   both, plus cut-against-uncut.
2. Orchestrator ruling on the Z step: a z_step_um absent (None) on one side is UNKNOWN, not a conflict, as the
   spec's "Added after S4's review" paragraph and your ARCHITECTURE sentence already say. Only two known, different
   steps refuse. So: no-Z-keys record vs z_planes 11 / z_step_um 0.5 merges (merged step None for that timepoint,
   source_records keeps both, the page/Note says the step is known for one dataset only); a post-S4 flat plate
   (z_planes 1, step None) vs an 11-plane stack merges with the depth warning. Keep z_step_um out of the generic
   calibration refusal for the None case (z_step_acquired_um likewise). Tests for both cases; docs (ARCHITECTURE,
   README) must then be true as written.
3. test_the_page_states_each_source: assert not page._z_lines.isHidden(), plus a case where the label hides again
   once a dataset field becomes invalid.
4. Parametrise test_kept_and_projected_merge_and_warn over both orders, each asserting its exact sentence.

ALLWELL_TEST_WORKERS=1; test_zstack_merge_plates, test_acquisition_record, the test_merge_plates_* files, guard
family; also scripts/test.sh --ui is NOT needed (labels are word-wrapped). Commit on zstack/i12b, push it
(git push origin zstack/i12b), hand back.
