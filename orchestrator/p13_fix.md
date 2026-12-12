# P13+P17 round 2 fixes (review REJECT of zstack/p13 6bba18349)

User decisions:
- Q83: the run record stores ORIGINAL (acquisition) plane numbers, as §10.1 says: z block plane_index,
  plane_indices, range_index, and field records' best_focus_plane_index. Review (z_view measured_planes,
  plane_options, the chip, frame_load) maps acquisition -> page when it reads, using the member's own
  plane_indices first, then the dataset's z_plane_indices_kept. Home's Pipeline info, Home's run receipt
  "Measured on", and QC Triage end-plane rows then show original numbers ("Plane 5", "4 to 8 of 11").
- Q84: when the timepoints keep different planes, a plane, a narrowed range AND a stride are refused —
  in Analyze (PLANES_DIFFER, now also for stride) and in the pipeline itself (same reason, before any run).

Findings to fix (reviewer, each reproduced):
1. review/domain/z_view.py _planes_used/_measured_on_row: page numbers shown as planes.
2. review/features/home/collect.py ~725: receipt reads page-space block; must agree with execution flags.
3. review/features/home/triage/collect.py ~404: end-plane wording must use original numbers.
4. Record written from the dataset-level kept list while frames read the member's own plane_indices;
   with no record, acquisition indices are treated as pages (As measured points at another image).
   Fix by recording acquisition indices from what the members actually held; add the record assertion to
   test_the_member_alone_decides_when_the_run_has_no_record.
5. pipeline/field_quality.py:495 note_end_plane and pipeline/nanowell_tiles.py:317 _record use the run's
   spec, not the member's (with_kept(own)).
6. pipeline/tracking.py z_spec_from_record drops kept; pass recorded_plane_kept through
   (review/features/tracking/bundle_compute.py:333).
7. test_best_focus_on_a_cut_member_records_the_acquisition_plane: assert the value, not `in (0,1,2,3)`;
   name matches what it asserts.
Add tests: Pipeline info, Home receipt and QC Triage on a cut dataset show original numbers (a test that
fails on 6bba18349). Keep the readout wording as built; I amend §6.13.
Budget: the account's weekly quota is nearly spent. Run only the tests these touch plus the guard family,
ALLWELL_TEST_WORKERS=1. No subagents. Commit on zstack/p13 and hand back.
