# V7 round 3 (re-review ACCEPT WITH SMALL FIXES of zstack/v7 282a78ad8)
Work on zstack/v7 (fetch; commit on top; push).
1. The "(no Z)" mark never splits: write it with a non-breaking space ("(no Z)") at renderer.py ~660 so
   review/core/tick_fit.py can break only between the well name and the mark. Test: render the Summary heatmap on a
   ~512 px canvas with marked wells; assert no y label contains "(no\n" and each marked label ends in "(no Z)".
   Remove the .replace("\n", " ") normalisation at tests/test_zstack_spatial3d.py ~325.
2. Lines display (_render_summary_lines): a marked well (all NaN) gets a legend entry "<well> (no Z)" (an empty
   handle), not silence. Test with summary_display="line" asserting the legend texts.
3. On a narrow canvas the 3-D suptitle (renderer.py ~613-618, _state_distances) overlaps the axes title: reserve
   its measured height or let the layout engine place it. Test at ~512 px canvas width that the two text bounding
   boxes do not intersect (measure in whatever font the run has, per CLAUDE.md §2's font note).
4. position_unit values are ASCII "um" / "px" (the tracker's ruling; column values stay ASCII like the _um column
   names). Change collect.py ~467 and the test; a mixed-unit payload writes "mixed".
Run test_zstack_spatial3d.py, test_spatial_*, the guard family, ruff; ALLWELL_TEST_WORKERS=1. Break-it for 1, 2, 3.
