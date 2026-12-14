# K10 round 2 (Opus REJECT of zstack/k10 0ddd5b6f0)

Work on zstack/k10 from 0ddd5b6f0 (merge origin/zstack/pr-next first). The measurement itself is right; docs and tests are not.

Must fix
1. Docs describe a path no user can reach. Tracking is refused on a volume run (pipeline/cli_args.py:721 Z_VOLUME_WITH_TRACKING), and the
   reader's one caller, review/features/tracking/_mask_projector.py:128 (`effective_mask.read_label_frame(archive, member)`, no plane),
   raises ValueError on a volume label archive (review/data/effective_mask.py:158-160); track_store._edited_frame (:514) likewise. Reword
   README_WellViewer.md (~8579) and ARCHITECTURE.md (~18975): the re-measure reader measures a volume field in 3-D when handed a ZYX label
   stack, through the pipeline's own functions; no caller hands it one until K7/K8 (name the projector's read_label_frame call). Remove
   "re-measuring gives the run's 3-D numbers" as user-facing behaviour from the README.
2. Tests cannot tell right from wrong on correction, acquisition record and kept planes (tests/test_zstack_tracking_review.py::_volume_run
   uses --background none, no acquisition record, ZSpec.from_args). Add a test of the shape the reviewer used — copy and adapt
   /tmp/claude-0/s/965629431244/scratchpad/test_zz_k10_review_scratch.py: a Subset-cut dataset (record kept planes [0,3,...,18]),
   --z_step_every 2, a background ramp plus sliding_disk, the pipeline run under run_z_spec with resolve_volume_plan, with both an entered Z
   step and the record's own; every column must match. Use a shape feature that is not always on (e.g. eccentricity) instead of solidity.
   Mutations that must then fail (report each AssertionError): correction skipped (nir_corr, fluor_tophat = nir_stack, fluor_stacks);
   read_input_record -> None; with_kept removed in _run_z_spec; shape_features=[] in _measure_records.

Should fix
3. remeasure_compute.settings_from_pipeline_info (~146-149) sets measure_focus=False with NO_FOCUS_SEEDS for every seeded run, but a volume
   run's focus comes from centre_plane_focus over the cell labels (zstack_quantify.py:157), not seeds. Apply the seeds rule only when
   handling != "volume"; test it (monkeypatch/stub the seeded method if StarDist is absent; assert focus is measured on a seeded volume run).
4. Duplication: correct_volume_frames (remeasure_compute.py:208-222) repeats correct_frames' argument list (193-203). Build the shared
   arguments once (e.g. _correction_kwargs(settings)). In test_remeasure_under_max_reads_the_projection drop the duplicated
   rc.correct_frames(...) call.
5. volume_measure plans at the field's own depth; the run planned once at plate_depth (recorded as info["z"]["planes_total"]). Pass that.
   Test a mixed-depth case if feasible.
Any new user-visible words: list verbatim.
