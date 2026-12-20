# C4 round 2 (Opus REJECT of zstack/c4 77d7dc341) — start after N15 merges into zstack/pr-next

Work on zstack/c4, merged with the current origin/zstack/pr-next first (it carries N15). Review: /tmp/claude-0/s/965629431244/scratchpad/c4_review1.txt.
1. Test 2 (or a third test) covers the WHOLE-VOLUME run's Array view at Full resolution, as the row asks: the bar is offered, "." steps planes, GFP tiles are drawn with that plane's pixels. Drop the `max` substitution, or keep it as an extra case with its reason.
2. Fix the test's stated reason: nanowell_chip_text's NotImplementedError is unreachable (chip_of_view/chip return "" first and catch it); the docstring and the ARCHITECTURE line must not claim it.
3. Test 1's "every view draws with it": assert what each view DREW (a label or value per view that differs between metric "volume" and "n"). Mutation B (draw_view swaps metric "volume" for "n") must fail. Give the volume fixture raw tiles so Full resolution is exercised, or say why the other test covers it.
4. The restore assertion: switch the metric through the real combo and wait for the redraw, so the y-label reads "Cell count" before restore_saved_plot; then assert it reads the volume label after. A restore that never redraws must fail.
5. Duplication in tests/test_zstack_nanowell_bar.py: write_stack_dataset and stack_page both loop the grid blocks setting geometry_plane_index and copying Z_MAX: share one helper.
6. Keep the 1500x900 resize; cite tracker row N16 (the pre-existing short-window defect) in its comment.
Run: the C4 file with -m "" alone; test_nanowell_full_montage.py, test_zstack_nanowell_bar.py, test_zstack_tests_are_placed.py; the guard family; ruff. ALLWELL_TEST_WORKERS=1. Report mutations with results.
