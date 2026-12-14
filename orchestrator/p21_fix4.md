# P21 follow-up: a whole-volume classical run splits a deep cell along Z (regression from 9c39b0f19)

Work on a new branch zstack/p21z from origin/zstack/pr-next (9c39b0f19 or later; it contains P21). Rules: scratchpad/impl_brief.md.

Symptom: `tests/test_zstack_tracking_review.py` fails 3 tests at 9c39b0f19 (P21 merged) and passes at f697e6e1a (before P21):
- test_a_volume_cell_re_measures_to_the_row_the_pipeline_wrote[1] and [2]: `assert labels.ndim == 3 and len(records) == len(BOXES)` -> 3 records, 2 boxes.
- test_a_seeded_volume_run_still_measures_focus: [1,2,3] == [1,2].
Fixture: DEPTH 7, SIDE 40, Z_STEP 1.5 µm, PIXEL 0.5 µm, --z_step_every 2 (4 planes measured, effective spacing 3 µm), two 6x6 boxes through all planes, box 1 touching the left edge; nucleus intensity 800+10z (rises with z).
Probe (scratchpad/trk_probe.py): labels come out as
  1: 48 vox, z 0-1, y 10-15, x 1-5
  2: 144 vox, z 0-3, y 24-29, x 20-25
  3: 102 vox, z 0-3, y 9-16, x 0-5
so the edge box is split into two objects overlapping in XY, one only on planes 0-1.
Hypothesis (unverified): P21 converts the 8 µm seed spacing to a Z footprint of ~2.7 planes (8/3), so on a 4-plane column two maxima of the distance transform survive (a tied or near-tied plateau in Z, plus the edge), where the old 5-pixel footprint covered the whole depth. Verify by printing the seeds (`_seeds` in pipeline/classical_segment.py or wherever P21 put the 3-D seeding) before fixing.

Do: find the real cause by running, not reading. Fix it in the app (not by changing the fixture) so a cell that is one connected column in the mask gets one seed regardless of depth/spacing — e.g. the Z footprint must not drop below the column or ties along Z must be joined, whichever the measurement shows. Keep P21's intent (seeds in µm in XY; CHO public-data numbers unchanged: run tests/test_zstack_public_classical_seeding.py with --public-data, data is cached). Add a regression test of a deep column at a coarse effective Z spacing touching the edge, prove it fails on 9c39b0f19 with an AssertionError, and passes after. Run: tests/test_zstack_tracking_review.py, tests/test_classical_seeding_follows_pixel_size.py, tests/test_zstack_classical3d.py, tests/test_zstack_volume.py, the public-data file above, guard family as a set, ruff. ALLWELL_TEST_WORKERS=1. Commit, push zstack/p21z, report cause (with the printed seeds), fix, mutation and counts.
Note: zstack/p22 (Li threshold) is being changed in parallel in pipeline/classical_segment.py `_foreground`; touch only the seeding, not the threshold, to keep the merge clean.
