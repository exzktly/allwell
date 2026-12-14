# V11 round 3 (Opus REJECT of zstack/v11 9366d2a22): tests only, the code is correct

Work on branch zstack/v11 from 9366d2a22.

## Must fix (two wrong implementations still pass all 71 tests)
1. pipeline/auto_threshold.py sample_frame_from_bytes: `ZSpec().with_kept(own if own is not None else kept)`. Swapping to
   `kept if kept is not None else own` (M3b) passes everything: the tagged test has no acquisition record. Add a case with BOTH a
   record (kept [0,2,4,6,8]) and frames tagged [2,4,6] (a Subset cut with the record unchanged), labels on some of those planes,
   values chosen so M3b gives a different number or a refusal, through both entry points (run_auto_threshold_pass and
   Review's _AutoThresholdWorker.run). M3b must fail it with an AssertionError.
2. The 2-D behaviour change is untested: _run_spec (pipeline/auto_threshold_pass.py:133-140) gives the pass's z_spec the record's
   kept planes, so load_2d_reduced(data, z_spec, phase=True) (pipeline/auto_threshold.py:387) now matches the run. Probe
   /tmp/claude-0/s/965629431244/scratchpad/v11r2/probe2d.py: record kept [0,2,4,6,8], untagged 5-page phase input values 10..50,
   --z_handling plane --z_plane_index 4: the run reads 30, the pass now samples [30.0, 0.0]; with _run_spec reverted it samples
   [50.0, 0.0]. Add it as a test (tests/test_zstack_auto_threshold_planes.py). Mutation M4 load_2d_reduced(data, z_spec.with_kept(None), phase=True) must fail it.

## Should fix
3. review/data/auto_threshold.py:121-128: _label_planes(mask_ref) opens the label member for its tags and _open_image_at reads it
   again; read it once, as the pipeline side now does.
4. review/data/auto_threshold.py:543: apply_auto_thresholds_to_pipeline_info calls compute_auto_thresholds without kept though
   it has in_dir; pass recorded_plane_kept(in_dir).

Report: commits, tests run (ALLWELL_TEST_WORKERS=1 scripts/test.sh, files only), each mutation and the test it failed, new user-visible words verbatim (expected: none).
