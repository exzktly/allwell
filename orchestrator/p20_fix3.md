# P20 round 3 (review: ACCEPT WITH SMALL FIXES of zstack/p20 da8b3eb00)
Work on zstack/p20 (fetch; commit on top; push). Do not edit the tracker.
1. Nanowell paths with a custom prefix are untested. Add csv_prefix="cells" cases:
   - well_files_to_delete / release_batch delete cells_<well>.csv and cells_<well>.csv.gz;
   - pull_nanowell_results / release_batch pull …/cells_<well>.csv.gz and retire the stale local twin.
   Prove: hard-coding measurements_{well}.csv in _per_well_remote_paths (services/remote_fetch_nanowells.py ~125)
   fails one; hard-coding measurements_{well}.csv.gz in the pull (~179, ~324/331) fails one.
2. Unit test Fetcher._already_local (services/remote_fetch.py ~830): a complete out.zip (not empty — use a zip
   _zip_is_complete accepts), the well NOT in expected_wells, only other_A01.csv beside it -> returns None; once
   measurements_A01.csv exists -> "already complete…". Prove the any-prefix mutation fails it.
3. _reconcile_fetch (~1905, ~1940): say "finished on the remote" only when self._finished_only is not None (a Resume);
   otherwise keep "with output on the remote". Test both labels; match the ARCHITECTURE sentence (~22590 area).
4. A prefix outside [A-Za-z0-9._*+-] (e.g. "my cells") makes the per-well delete refuse the whole list
   (services/remote_delete.py:73 _NAME). Fall back to the old *_<well>.csv[.gz] pattern for such a prefix in the
   delete paths and the rsync sources (~125, ~179, ~324) — the run directory holds only this run's CSVs. Test with
   "my cells": the delete command is accepted and names the input zip, out.zip and the CSV pattern.
5. tests/test_remote_transit_volume.py:185: /r/out/m_A01.csv.gz -> /r/out/measurements_A01.csv.gz so the test drives
   the path its comment describes.
6. remote_fetch.py ~1029 message still prints *_{well}.csv: print the prefix-specific name.
Keep remote_fetch.py within REMOTE_FETCH_BUDGET (2028; it is at 2025) — extract to remote_csv if needed, never raise
the budget. Run the touched files, test_nanowell_batch_release, test_remote_fetch_nanowells, test_remote_unsealed_resume,
test_remote_fetch_verification, test_remote_transit_volume, test_remote_delete*, the guard family, ruff;
ALLWELL_TEST_WORKERS=1. Never spawn ssh/rsync. Break-it for 1-4.
