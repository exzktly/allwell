# V12 round 2 (review: ACCEPT WITH SMALL FIXES of zstack/v12 cae1284b4)
Branch zstack/v12, continue from cae1284b4. Stage 2: do NOT merge the integration branch.
1. 28 remote-lane tests fail here and pass on base: AttributeError 'SimpleNamespace' has no attribute
   'no_archive' at services/remote_batch_resume.py:345 (take_from_remote passes no_archive=run.no_archive).
   tests/test_a_batched_restart_reuses_the_remote.py (25; stub _run ~line 76) and
   tests/test_reuse_is_keyed_completely.py (3: remote_batch_resume.take_from_remote-{completion_seal,
   force,force_wells}). Fix the stubs (add no_archive=False) — the real _RemoteRun always has the field,
   so do not add a getattr default in production code; if _materialize/_list_completed_wells_in already
   use getattr defaults, make them plain attribute reads too, and fix any stub that then breaks.
   Then run EVERY test file in tests/ that names `_RemoteRun`, `take_from_remote`, `list_remote_outputs`,
   `find_leftovers`, `list_completed_wells`, `reattach_output_dir` or `_all_brought_home` (grep), by name,
   ALLWELL_TEST_WORKERS=2, and report the count. No failures allowed that pass on base 1aa22d801.
2. Tests for the five surviving mutations (each must then fail with an AssertionError):
   M14 an unsealed non-empty volume CSV must read part_way and be re-uploaded — in the listing test and in
       the Resume end-to-end test;
   M12 one batched-resume test through take_from_remote (dropping no_archive= there must fail);
   M9  reattach_output_dir with a volume well that wrote no zip;
   M11 remote_reuse._all_brought_home with a volume well;
   M13 an empty CSV in the find_leftovers batch test (dropping -size +0c must fail).
3. Minor, do them: remote_listing.list_completed_wells(no_archive=True) requires a non-empty CSV like the
   other two listings; well_of_csv honours --csv_prefix (the host's own skip looks only at
   <csv_prefix>_<well>.csv) — unify with remote_finished_wells.wells_with_csvs and
   pipeline/completeness.py:556 if they answer the same question with a prefix argument; fix the stale
   docstrings (RemoteOutputs ~412, list_remote_outputs' first line, _list_remote_completed_wells ~1974);
   the download dial uses csv_bytes as the denominator for a volume well.
Mutations on cp copies. Never spawn ssh/rsync. Commit with trailer, push origin HEAD:zstack/v12, hand back
sha + counts.
