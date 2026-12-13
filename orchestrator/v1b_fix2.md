# V1b round 2 (review REJECT of zstack/v1b 020d576ab — a successful volume run reads as degraded)

Merge origin/claude/kind-hypatia-zqnzam into zstack/v1b first. ALLWELL_TEST_WORKERS=1, scripts/test.sh only, no whole
lane, no git checkout/reset in mutation proofs. The reviewer's synthetic plate and logs: /tmp/claude-0/s/965629431244/scratchpad/e2e/.
Scope ruling (orchestrator, following CLAUDE.md §7 — correct output must not look degraded, and V1c/V1d inherit it): fix
item 1 in V1b, including the files outside V1b's Files line it needs.

1. A volume run writes no archive, and every consumer reads that as broken: the log says "0 image(s) -> C01_out.zip"
   (false) and warns "No image files found"; the auto-threshold pass warns no threshold could be estimated; run_check
   records every well health "csv_only", totals.complete 0; Review triage shows KIND_NO_ARCHIVE with false advice
   ("a forced re-run rebuilds both"); Home's plate and Validate paint the wells stale ("the output archive is gone"); and a
   second identical run re-measures every well because pipeline/well_skip.py::output_exists_for_well requires a non-empty
   <well>_out.zip. Fix: the skip/completeness predicates (output_exists_for_well, pipeline/completeness.py's health, the
   remote readers) accept a well with no archive when the run's z block says outputs == "none"; skip the auto-threshold
   pass and the compress warning for a volume run with an info sentence instead; the "-> out.zip" line says no archive was
   written. Add one test through the real CLI path WITHOUT tests/_pipeline_plate.run_main's stand-in overlay image,
   asserting: no stale/no-archive health, totals.complete == wells, and a second identical run skips every well.
2. --incremental on an unchanged volume plate is refused ("measured with other settings"): refuse_mixed_incremental
   (process_microscopy.py ~2621) computes settings_key_for(vars(args)) before prepare_volume_run (~2762) fills
   z_volume_method / z_step_um / pixel_size_um. Split prepare_volume_run: the canonicalising half (method plus stated scale
   from the record, depth from the record's kept_depth or a probe of the first zip) runs right after z_options_from_args,
   before refuse_mixed_incremental and write_pipeline_info; the worker fit stays where it is. Tests: run twice, second with
   --incremental, assert no refusal; and execution_options carries the resolved values.
3. The tie test does not pin "lower id on plane k": `np.lexsort((b, a, -iou))` leaves tests/test_zstack_link.py green,
   because the plane-k tie is built on plane 0 where ids follow labels. Build it on plane k >= 1 where a higher label
   carries the lower id; prove with that mutation.
4. Small: fit_workers says "Memory could not be read" when it was the group header that could not be read
   (bytes_per_group is None) — say so. prepare_volume_run reads the record with its own read_record_file + swallow (a third
   copy of recorded_z_step / recorded_plane_kept's read) and stated_scale skips recorded_z_step's float/bool sanitising:
   read the record once and share it. _pair_ious uses np.unique(return_counts=True) instead of the spec's bincount — keep
   it, and say why in the docstring.

Run the spec's set plus test_zstack_record, test_zstack_fixtures, test_zstack_link, test_zstack_volume, the files your
completeness/skip/triage/validate edits reach (name them), test_remote_runner, test_remote_manifest, and the guard family;
ruff. Commit, push zstack/v1b, hand back with the commit id, the mutations' failure messages and counts. V1c and V1d are
being built on top of zstack/v1b; they will merge your round 2.
