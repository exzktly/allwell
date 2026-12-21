# R29 round 3 (Opus REJECT of zstack/r29 ad4db9346)
Work on zstack/r29 in .claude/worktrees/r29: first merge origin/zstack/pr-next. Fix:
1. redraw_outlines' early returns (controller.py:368-370: st.loaded <= 0, and the well not among loaded tiles) are judged on
   the list BEFORE re-collecting, so once an erase empties the gallery (or a well's only listed cell), withdrawing it never
   brings the cell back and the count line drops "(1 removed; well A01)". Gate on "a gallery has been generated" and on
   the well being one of the gallery's source wells, not its loaded tiles. Test: criteria admitting only nucleus 1; erase
   -> [] with the removed note; withdraw -> ['1'] — through real trc.apply_mask_ops/withdraw_mask_ops + qtbot.waitUntil.
   Also a two-well case where the erased cell was its well's only listed cell.
2. The `if not shown:` branch (controller.py:381-384) clears loading_page but never re-enables Generate/Apply
   (_set_apply_busy(ctx, False)) nor runs _sync_empty_state / the _empty_gallery_hint that apply_filters:199-206 does;
   a landing during a page compose that empties the list leaves the buttons "Loading…" forever. Fix and test.
3. st.loaded (controller.py:378) credits the length change to loaded tiles even when the erased cell was past `loaded`;
   count only erased/restored cells within the first `loaded`. Test: 120 cells, 50 loaded, erase #100 -> still 50 tiles.
ALLWELL_TEST_WORKERS=1; touched files, the Cell Browser files, guard family, ruff. Push with
`timeout 110 git push origin HEAD:zstack/r29`. Report each fix with its mutation.
