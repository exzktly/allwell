# R30 round 5 fix report (Opus, the round-5 reviewer)

Commit: f047730e2 on zstack/r30 (pushed), on top of merge 96586fcdc (origin/zstack/stage3 2c2b2f678 into r30 5fec3f873).

## Fixes (finding -> change -> mutation that failed a test)
1. Cell with no run row -> inspector_compute.NO_RUN_ROW on the figure (renderer._sentences) and the card (_standing). Mutations N1 (card), N2 (renderer) killed.
2/9. Scatter pick keeps its popup; card reads only while shown -> _on_focus records _pending and reads it a turn later (_read_pending) only if visible; showEvent reads a pending focus; a newer focus replaces a waiting one. README and inspector_view docstring corrected; ARCHITECTURE updated. Mutations P1 (no visibility check), P2 (read synchronously), P3 (no read on show), P4 (stale pending kept) killed.
3. New dataset during a read -> test_a_new_dataset_during_a_read_drops_the_read. Mutation D (round 4 survivor) killed.
4. render_with_service with no PNG -> tests/test_saved_plots_render_service.py. Mutation I (round 4 survivor) killed.
5. scatter.show_cell while plots held -> answers PLOT_HELD without redrawing. Mutation H1 killed.
6. Real Scatter page -> tests/test_scatter_show_cell_through_the_real_page.py (scatter_ctx, real redraw_scatter_orchestrate, axes cleared first). Mutation S1 (drop redraw) killed.
7. Save / Show in Scatter disabled with tooltips NOTHING_TO_SAVE / NO_CELL_SHOWN. Mutations C1, C2, C3 killed.
8. Show in Scatter keeps the flat-field shortfall. Mutation F1 killed.
10. Stage reload clears the gap line. Mutation G1 killed.
11. cell_row_mask via normalize_tp; blank lines fixed. Mutation T1 killed.
Also removed two redundant on_show() checks (a visibility mutation of them survived because a card off the Detail tab is never visible).
