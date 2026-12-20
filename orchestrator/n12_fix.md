# N12 round 2 (Opus REJECT of zstack/n12 1324e37f1)

Work on zstack/n12 from 1324e37f1 in your own worktree; merge origin/zstack/pr-next (d5c35da29) first.
Local branch, push `git push origin <local>:zstack/n12` after every commit. Rules: scratchpad/round_brief.md.

1. The painter oracle passes a tightened bounding box on all four ends (x1 +2->+0, x0 -1->+1,
   y1 +2->+0, y0 -1->+1), because no cell centre sits on a pixel centre. Add pixel-centred cells to
   test_paint_cell_3d_paints_exactly_the_voxels_the_whole_stack_painter_paints, e.g.
   `left, top = next(iter(rendered.true_left_top_um.values())); cells += [((left + (i + 0.5) * PX,
   top + (i + 0.5) * PX), 1.0, 1.0, r) for i in (50, 120) for r in (2.0, 3.0, 4.0, 5.0)]`.
   Watch all four mutants fail, then pass on the shipped painter.
2. Duplication (user rule): `_stand_in` in tests/test_zstack_nanowell_volume_run.py is a third copy of
   `_volume_segmenter` (tests/test_zstack_nanowell_volume.py:31, tests/test_zstack_nanowell_preview.py:167).
   Use one shared helper (put it in tests/_nanowell_stack.py and have all three call it, with the level
   as a parameter), not a fourth.
3. Add one run at the default segmenter scale (no --nanowell_segment_scale) asserting n_cells ==
   EXPECTED_COUNTS and the integrated fluorescence; keep the tile-scale run for the leaning cell and the
   Break-it. Say in the docstring why both exist.
4. Docstrings: the "cannot be swapped" claim is vacuous (P1 and P2 have identical voxel counts) and the
   exactness is attributed to segmentation when GFP_integrated is the interior over every plane minus
   each plane's floor (pipeline/nanowell_measure.py ~1595). Assert per-cell GFP_mean_intensity (P1 20.0,
   P2 73.0, A 45.0 measured) so the swap claim becomes true, and correct the attribution.
5. Correct the PHASE_AMOUNT comment's figures: lowest painted voxel 1.337, highest background 1.068
   (0.137 / 0.132 either side of the 1.2 threshold).
6. Read the fitted radius (49.3) from a run's output instead of typing it.
7. Say in the docstring that --nanowell_empty_well A01 is there because without a named empty well
   confluence is blank.
Also update the tracker's shared-names table entry (_Docs/Markdowns/Z_STACK_TRACKER.md, the row that
lists paint_cell_3d) to name paint_cell_planes and the new paint_cell_3d. Do not touch any other tracker row.

Run the row files (test_zstack_nanowell_volume_run, test_nanowell_test_helpers_stay_cheap,
test_zstack_nanowell_volume, test_zstack_nanowell_preview) and the guard family as a set; ruff.
ALLWELL_TEST_WORKERS=1, one pytest at a time, never a whole lane, never pip install. Report mutations.
