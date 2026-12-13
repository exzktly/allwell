# V12b round 3 (review: ACCEPT WITH SMALL FIXES of zstack/v12b 981d19ab6)
Work on zstack/v12b (fetch; commit on top; push). Do not edit the tracker.
Ruling (orchestrator): take the narrow rule, so a CSV-only fetch behaves as before.
1. services/remote_finished_wells.finished_here: add keyword `require_archive: bool = True`. When True: today's rule
   (pipeline.well_skip.output_exists_for_well — CSV and non-empty <well>_out.zip). When False: CSV-only (non-empty CSV),
   everything else (settings marker, seal, force) unchanged. Pass
   `OutputFilter(self._output_filter) is OutputFilter.FULL` (services/remote_run_state.OutputFilter) from its three
   callers: services/pipeline_runner.py _finished_here (~2356) and _only_measured_blanks (~2468), and
   services/remote_process.py (~1089) — read how each caller holds the run's output filter; use the same source the
   Fetcher uses at remote_fetch.py ~825. Docstring: the archive is required only where the run's fetch brings it back
   (the Fetcher's own rule), with the reason.
   Tests: under CSV-only a well with CSV + record and no archive IS finished here; under FULL it is not (existing test).
   Drive the batched path (remote_process) once with CSV-only. Break-it: hard-code require_archive=True at the
   remote_process caller -> the CSV-only test fails; hard-code False -> the existing FULL test fails.
2. Comments that now contradict the code:
   - services/remote_process.py ~1072-1076 comment -> "the per-well CSV and, when this run's fetch brings it back, its
     non-empty <well>_out.zip (well_skip.output_exists_for_well, the pipeline's own skip)".
   - services/pipeline_runner.py ~2446-2453 _only_measured_blanks docstring: a finished blank is its CSV, and its
     archive when the run fetches archives, recorded under these settings, whole, not forced.
   - tests/test_remote_manifest.py ~251: "The guard above reads the pipeline/ and util/ directories whole; it does not
     follow…" (the root-import guard is deleted).
3. ARCHITECTURE: "three places read the option" -> "three places read it for the page-0 key". Also describe the
   require_archive rule beside the finished_here / "A well is finished when" text, and in README if it states the
   archive rule.
4. tests/test_remote_volume_runs.py ..._is_measured_again: the `new_out != remote_out` assertion holds by construction
   (the resume uploads only B02, so its address differs and re-attach never fires). Keep it but add a one-line comment
   saying so, so nobody reads it as a guard.
Run test_remote_volume_runs, test_remote_manifest, test_remote_runner, test_one_definition_of_a_finished_well,
test_a_batched_restart_reuses_the_remote, every file naming finished_here/_finished_here (test_nanowell_cli,
test_zstack_reuse, test_a_batched_host_s_blank_copy_is_not_a_setting, test_done_record_readers_agree,
test_a_remote_rerun_skips_finished_wells, test_reuse_is_keyed_completely), the guard family, ruff;
ALLWELL_TEST_WORKERS=1. Never spawn ssh/rsync.
