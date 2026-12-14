# V10 round 6 (Opus REJECT of zstack/v10 818d1e3f4; round cfb090a1b..818d1e3f4)

Work on branch zstack/v10 from 818d1e3f4. Round 4's must-fix (Review hand-off) is fixed; the claim that Browse is the only way a
person chooses a folder is false, so round 3's P2 defect is back on every other route.

## Must fix
1. A pending restore whose scan never answered (its input folder does not exist here: a moved input, an unmounted drive, a
   hydrated queue job whose raw folder is missing) stays in _z_restored indefinitely, and with no Z setting touched the next
   folder set by any route but Browse gets the old restore re-applied (analyze/z_stack_section.py:211-222; forget_z_restore's
   only caller is analyze/tab.py:326 _browse_input). Routes that re-apply it:
   - Datasets > Import loose > Open in Analyze: AllWellApp._open_dataset_in_analyze(path) with no sidecar (datasets/import_loose/controller.py:169-171);
   - selecting a job in the Job Queue (AnalyzeTab.show_job, analyze/run_spec.py:464-471);
   - editing a job (hydrate_job / hydrate_options, analyze/domain/job_edit.py:127-137, 186-189);
   - the 'Output of a queued job >' menu beside Browse (show_input_folder, run_spec.py:333-338).
   Probe (classical segmenter; restore {input_dir: tmp/moved_away, z_handling: volume, z_volume_method: 3d, smfish_filter_z: 3d};
   then a bare plate): via _open_dataset_in_analyze(shell, bare, None) and via tab.show_job({"opts": {"raw": bare}}) HEAD shows
   "This run asked for the 3-D watershed and the 3-D smFISH filter. Needs the Z step and pixel size. The plane-by-plane options are shown."
   where cfb090a1b showed ''. Probe file: /tmp/claude-0/s/965629431244/scratchpad/v10r5/test_zz_probe_v10r5.py.
   Fix: end the restore on every input-path change except the restore's own _apply_input_path and the one setText(dataset_path)
   that immediately follows a sidecar in _open_dataset_in_analyze. Prefer marking the two legitimate setters and forgetting on
   every other change of the input path (so a future route is covered without remembering to call forget), or else call
   forget_z_restore() at the start of _open_dataset_in_analyze, show_job, show_input_folder and job hydration (before any sidecar
   is applied). Tests for the no-sidecar hand-off, show_job, hydration and show_input_folder, each failing on 818d1e3f4 with an
   AssertionError. Update ARCHITECTURE.md:10056 ("a folder the person browses to ends the restore").

## Should fix
2. tests/test_zstack_volume_card.py:624 (the trailing-slash hand-off test) cannot fail: pathlib strips the slash, and it passed
   with cfb090a1b's exact-path compare restored. Drop it.
3. Nit: analyze/z_cost.py:16 imports `measured_pages, fit_workers` out of order.

Report: commits, tests run (ALLWELL_TEST_WORKERS=1 scripts/test.sh, files only), each mutation and the test it failed, new user-visible words verbatim.
