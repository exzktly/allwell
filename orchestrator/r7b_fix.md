# R7b round 2 fixes (review REJECT of zstack/r7b 1095d652e)

First merge origin/claude/kind-hypatia-zqnzam (3701b0264; P13 landed: recorded plane indices are the acquisition's).

1. tests/test_scatter_cell_popup.py::test_a_load_that_finishes_after_another_click_is_dropped calls
   on_done(CellCrops(problem="second")) and now fails with TypeError since _load returns (crops, chips). Update the
   payload to (CellCrops(...), {}). Run the scatter cell-viewer files R7's Run line names.
2. Add a Subset-cut test: dataset_dims.source_planes returns ((3,4,5,6,7), 11), a best-focus record at acquisition
   index 5; expected chip "As measured · best-focus plane 6 of 11". (Reviewer: numbers=None, source_total=None
   left every test green while the popup said "plane 6 of 5".)
3. Add a case where the popup shows the phase channel and the chip names the phase best-focus plane (phase=False
   must fail it), or drop the argument with a stated reason.
4. The early return is never taken in the app: read_pipeline_info always yields {"handling": None}. Gate on
   (z_block or {}).get("handling") plus dataset_has_stacks, so a 2-D dataset does no extra scan per click; use the
   real {"z": {"handling": None}} shape in the 2-D and pre-Z-work tests.

ALLWELL_TEST_WORKERS=1; test_zstack_cell_tiles.py, test_scatter_cell_popup.py, test_scatter_cell_viewer_dock.py
(-m ""), guard family, ruff. Commit on zstack/r7b, push it (git push origin zstack/r7b), hand back.
