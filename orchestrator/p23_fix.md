# P23 round 2 (Opus REJECT of zstack/p23 56486f55e)

Work on zstack/p23 from 56486f55e (git fetch origin zstack/p23 zstack/pr-next; git checkout -B zstack/p23 origin/zstack/p23).
Follow impl_brief.md. Before committing, `git diff origin/zstack/pr-next --stat` lists only P23's files.

1. BROKEN EXISTING TEST: tests/test_a_resumed_run_keeps_its_field_quality.py::test_the_remote_fetch_tells_the_merge_the_run_was_incremental
   (line ~233) greps services/remote_fetch.py's source for the old merge_fetched_field_quality(...) call and now fails. Replace it with a
   behavioural test driving FetchedOutputVerifier.verify (local field-quality block f1+f2, host block f1: an unforced incremental well keeps
   ['f1','f2'] merged as today, a forced well gives ['f1']). Run that whole file.
2. FOUR CONVERTED REMOTE SITES HAVE NO TEST (reviewer reverted each alone to run.incremental: everything stayed green). Add a test per
   site whose fixture makes the forced and merged answers differ, and prove each fails when that one site is reverted:
   a. the verifier's field-quality call (remote_fetch.py ~1533, replaced_wells) — item 1's test may cover it; prove it.
   b. the done-record pull (remote_fetch.py ~1275): a done-record that differs between the two runs.
   c. well_shortfall (remote_fetch_verify.py ~89): a forced well whose CSV was never replaced must be reported short; test 3 only asserts
      A01 is not missing.
   d. the end-of-run retry, merging = run.merges_into_local(well) (remote_fetch.py ~1794): a stale local CSV on a forced well.
3. USER-VISIBLE DEFECT: Fetcher._retire_answered_force_notes (remote_fetch.py ~1640-1650) returns early when run.incremental, so a forced
   well in an incremental remote run keeps its 'Remedy: force' note in errors/ (reproduced: A01_local_csv_cut_short.txt survives a passed
   fetch that replaced A01). The app reaches this from Datasets → Validate & Repair → Complete this run in Analyze (always incremental=True
   with force_wells). The local path already retires per well (process_microscopy.py ~1991, rewritten=not incremental per well).
   Fix: forced = {w for w in scope if run.replaces_local(w)}, drop the run.incremental early return. Test: the reproduction above, note
   archived for the forced well, kept for an unforced well of the same incremental run.
4. DUPLICATION (user rule):
   - pipeline/well_skip.py::replaced_wells_of re-implements the negation of incremental_for_well three lines above; write it in terms of
     incremental_for_well (with _canonical_force_wells).
   - "is this well forced" (self.force or well in self.force_wells) is still inline at remote_fetch.py ~819 and ~878, and the verifier call
     ~1533 re-derives it at run level; route all three through run.replaces_local / merges_into_local.
5. STALE WORDING: docstrings that say "an incremental run" where they now mean an unforced well of one: remote_fetch.py _retry_one_well
   (~1780 "An incremental run never pulls over a present file"), _place (~1044), remote_fetch_verify.py module docstring (lines 15-17).
6. TEST-HARNESS TRAP (recommended, do it): tests/_pipeline_plate.serial_well_pool ignores force_wells (it misled the P21 review). Make it
   call well_skip.incremental_for_well and pass force or label in forced, as tests/test_only_wells_run._serial does. Run every test file
   that uses serial_well_pool / run_main (grep) to show nothing relied on the old behaviour.
Report: per item what changed, each new test's mutation and its failure message, and runs with counts (ALLWELL_TEST_WORKERS=1; remote files
via scripts/test.sh --remote <files>; never a whole lane).
