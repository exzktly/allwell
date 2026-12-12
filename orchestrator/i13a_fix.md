# I13a round 2 fixes (review REJECT of zstack/i13a 77c3b60b4)

1. validate_compute.py ~1453: when every member is unreadable (probed == 0, unreadable > 0) a z_probe_coverage finding
   must appear. Condition: budget.skipped or budget.unreadable. Test pinning the 0-of-N case (every member b"junk").
2. Orchestrator ruling: with no record, the expected depth is the channel's MODAL depth across the whole dataset, as
   the spec says (not per well). Tests: A03 every GFP stack 9 vs A02 11 -> A03 flagged; A03 with 3 of 4 at 9 -> those
   3 flagged. The docstring and README state what inference cannot see (a plate whose images are all equally short;
   a no-record plate merged from two depths flags the minority depth). Keep the live per-well dashboard paint working
   (compute the dataset mode once the scan has the depths, or repaint short_stack wells when it completes).
3. No timepoint field in the schema: leave the timepoint out of the label (no "A03 FOV 3, , GFP"). Test.
4. short_stack findings must tell the person Apply will not fix them: add the not-repaired sentence to the short_stack
   message (same wording as z_record_mismatch's), and remove the unused NOT_REPAIRED_Z_FINDINGS constant from
   apply.py (only a docstring change is allowed there).
5. README: a complete well with short stacks is drawn amber (warn), never green; fix the parenthetical.
6. Minor: "1 Z-plane" singular in the projected-timepoint message.

ALLWELL_TEST_WORKERS=1: test_zstack_validate.py, the test_validate*.py files, test_one_image_reader.py,
test_dashboard_legends.py, guard family, ruff. Commit on zstack/i13a, push it (git push origin zstack/i13a), hand back.
