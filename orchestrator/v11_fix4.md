# V11 round 5 (Opus REJECT of zstack/v11 f0daa4df1): one test, one comment

Work on branch zstack/v11 from f0daa4df1. The code is correct.
1. review/data/auto_threshold.py:136 `return None, None` is unpinned: replacing it with `planes = None` (fall through) leaves all 75
   tests green, because the new test's garbage member also fails the mask decode. Add the case where they differ: a `_labels`
   member that is a valid TIFF whose plane record ZStack.plane_indices refuses (pipeline/zstack.py:385-392), e.g. 3 pages with
   metadata {"plane_indices": [3, 2, 1]}; through the worker, assert no `failed` signal and failed == {"bf": 1} (with the mutation
   it is {"bf": 0}: the frame is read uncut and _sample_cell_and_bg returns [], [] silently). Probe:
   /tmp/claude-0/s/965629431244/scratchpad/v11r4/test_probe_bad_record.py. Run M-noreturn and report the AssertionError.
2. tests/test_zstack_auto_threshold_volume.py:329: the comment has the wells backwards (the corrupt member is written into
   A01_out.zip; B01 is the good copy). Fix the comment.
3. _open_pair logs at WARNING once per failed pair; log at DEBUG like _open_image_at and the pipeline's sampler, leaving the >=25%
   summary to warn.
Report: commit, tests run (ALLWELL_TEST_WORKERS=1 scripts/test.sh, files only), the mutation result.
