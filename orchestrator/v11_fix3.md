# V11 round 4 (Opus REJECT of zstack/v11 9603dfb39; round 9366d2a22..9603dfb39)

Work on branch zstack/v11 from 9603dfb39. All mutations bite; one defect remains.

## Must fix
1. review/data/auto_threshold.py:128-134 (_open_pair): only OSError from reading the bytes is caught; read_plane_indices(mask_raw)
   at :134 and the ValueError a record that does not fit the member raises run outside any handler, and the worker loop (:440)
   has no try around _open_pair. A corrupt _labels member (b"II*\x00garbage"*10 in a --phase_output reference volume dataset,
   _phase_dataset(label_planes=[1,2,3], raw_values=[1000,10,20,30,5000])) makes _AutoThresholdWorker.run emit `failed`
   ('list index out of range'); no threshold for any well. The pipeline's run_auto_threshold_pass counts it as one failed read
   and carries on. Put the plane read (and the page mapping) inside the guarded block so a failure returns None for the pair and
   is counted as a decode failure, the way the pipeline counts it (do not widen to bare `except Exception` without logging —
   follow the codebase's swallow/logging rules, CLAUDE.md §5). Test through _review_samples / the worker: no `failed` signal,
   one counted decode failure, other wells still sampled. Probe: /tmp/claude-0/s/965629431244/scratchpad/v11r3/test_probe_corrupt_label.py
   (test_review fails, test_pipe passes). The new test must fail with an AssertionError on 9603dfb39.

## Should fix
2. The M3b test tags the frame [2,4,6,8,10] while the record keeps [0,2,4,6,8] — plane 10 is not in the dataset, so no Subset cut
   produces it. Replace it with the realistic case: record [0,2,4,6,8], 3-page frame tagged [2,4,6] with values 10/20/30, labels on
   4 and 6 → [25.0, 0.0] through both entry points (under M3b it fails cleanly: `assert [] == [25.0, 0.0]`). Run M3b and report.

Report: commits, tests run (ALLWELL_TEST_WORKERS=1 scripts/test.sh, files only), each mutation and the test it failed, new user-visible words verbatim.
