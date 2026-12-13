# P20 round 2 (review: REJECT for small fixes of zstack/p20 abe99527a; base integration 6c27aae4e)
Work on zstack/p20 (fetch; merge origin/claude/kind-hypatia-zqnzam into it first; commit on top; push).
1. Two remote-lane tests go red: tests/test_remote_fetch_verification.py:43/262
   (test_a_fetched_gz_is_not_shadowed_by_the_previous_runs_plain_csv) and
   tests/test_a_slow_merge_does_not_hold_the_next_download.py:51,65 — their runs list plate_<well>.csv while
   _RemoteRun.csv_prefix defaults to measurements. Pass csv_prefix="plate" to those runs. Then find every other remote
   test fixture that lists CSVs under a prefix other than its run's (grep the remote roster files for `_A01.csv`,
   `plate_`, `data_`, `m_`) and fix them the same way. Then run the remote test files you touched plus every file
   in tests/_lanes.py REMOTE_FILES that names csv (grep -l csv), ALLWELL_TEST_WORKERS=1. Do NOT run the whole lane.
2. Add a custom-prefix Resume end-to-end test (csv_prefix="cells", B02 unsealed) to
   tests/test_remote_unsealed_resume.py: cells_A01.csv.gz comes home, only B02 is uploaded. Prove it bites by
   (a) deleting csv_prefix= at one construction site (remote_runner, remote_process, remote_recover — check each
   construction site is reached by some test; add one where none is), (b) deleting the csvs_of_well filter in
   Fetcher._fetch_one (remote_fetch.py ~904) and in remote_csv.list_remote_csvs (~109). Each must fail a test.
3. Parametrize test_resume_uploads_and_launches_the_well_the_host_left_unsealed over 2-D (no z_handling), max and
   volume (the row asks for 2-D and volume).
4. Sweep the local `*_{well}` checks to the run's prefix through well_of_csv, so there is one definition:
   remote_fetch_verify.py well_shortfall (~83), remote_fetch.py _already_local (~829), _csv_bytes_landed (~968),
   _report_csvs (~1768), _retry_one_well (~1806), and the nanowell pulls in remote_fetch_nanowells.py
   (~125, 178, 183, 323, 330) — check what prefix the nanowell CSVs carry before converting them. A Resume into a
   folder holding other_A01.csv must not read A01 as present (test it). Keep remote_fetch.py within its budget
   (REMOTE_FETCH_BUDGET = 2028): extract into remote_csv.py rather than raising the number.
5. The Resume verifier's reconciliation (_reconcile_fetch, remote_fetch.py ~1905) reports "N fetched (of N with
   output on the remote)" while dropping part-way wells: relabel to "finished on the remote" and list the part-way
   wells in the report line. Build well_of_csv on util.csv_gz.is_csv_name / csv_stem (shared with
   pipeline/completeness.py's CSV branch); match its case rule to completeness's and say which in the docstring.
6. Update the ARCHITECTURE rows so they describe what the code does after 4.
Report per item, test counts, Break-it.
