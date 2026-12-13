# V10 round 5 (Opus REJECT of zstack/v10 cfb090a1b; round 6e13b9684..cfb090a1b)

Work on branch zstack/v10 from cfb090a1b. Round-3 findings 1, 3, 4 are fixed and bite; finding 2's fix regressed Review's hand-off.

## Must fix
1. A pending restore is dropped whenever the input text differs from the restore's. analyze/z_stack_section.py:207 stores
   self._form_state.input_dir; :218 compares `self._form_state.input_dir != folder` exactly. Review's hand-off
   (allwell.py:2120-2125) runs _apply_pipeline_info(pipeline_info) FIRST — setting the recorded input_dir, which may be
   another machine's path or <dataset>/in — and only THEN edit.setText(str(dataset_path)). So the scan that answers is never
   the restore's and nothing is re-applied; a trailing slash on the same folder drops it too.
   Reviewer's probes (classical segmenter, Whole volume), cfb090a1b vs 6e13b9684:
   (a) record states step 0.5 / pixel 0.325; sidecar input_dir="/nowhere/else/in", method 3d, same scale; setText(root):
       now boxes stay ('0.5','0.325') (the record's own values become typed overrides); before ('','').
   (b) same with input_dir=str(root), setText(str(root)+"/"): now ('0.5','0.325'); before ('','').
   (c) dataset with no scale, sidecar input_dir=<bare>/in asking 3d/3d, setText(bare): now restore note ''; before
       "This run asked for the 3-D watershed and the 3-D smFISH filter. Needs the Z step and pixel size. The plane-by-plane options are shown."
   (d) same path set again: correct on both.
   Fix: compare the Z settings only (settings_before != left already covers P1, and P2 with rows changed). Drop the restore
   when the PERSON picks a folder (Browse / a typed edit by the user), not when the hand-off's own setText replaces it. If a
   folder check stays, normalise both paths and let a restore whose folder was never scanned follow the next path the caller sets.
   Tests through the allwell.py hand-off order for (a) and (c) (and (b)); keep P1/P2 and the third folder test meaningful
   (P2 = a folder the person chose instead). Reviewer's probe: /tmp/claude-0/s/965629431244/scratchpad/test_zz_probe_v10.py.
   Each new test must fail with an AssertionError on cfb090a1b's rule.

## Should fix
2. _Docs/Markdowns/ARCHITECTURE.md:10056-10057 still says the scale is put back "unless a box was touched since"; describe the rule as it now is.
3. analyze/z_cost.py:16 imports pipeline.zstack_volume._measured_pages: rename to a public `measured_pages` (update all callers),
   and in its docstring and measured_planes' say which to use (measured_pages honours the kept planes; measured_planes does not).

Report: commits, tests run (ALLWELL_TEST_WORKERS=1 scripts/test.sh, files only), each mutation and the test it failed, new user-visible words verbatim.
