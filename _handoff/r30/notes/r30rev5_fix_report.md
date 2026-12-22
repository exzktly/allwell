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

## Runs, all at f047730e2
- Run 1 of the whole fast lane (ALLWELL_TEST_WORKERS=1, through gate.sh --heavy). It stopped at 91%, killed by the disk filling container-wide at about 18:50Z. 19,975 passed, 46 skipped, 0 failed. Its 45 errors were all `OSError: No space left on device`.
- Run 2 resumes run 1 with ALLWELL_RESUME=1 (623 unsettled files, log at scratchpad/r30rev5/lane5r.log, results at /tmp/allwell-test-reports/fast-f047730e2-20261221T185149Z.results). It was at 25% with 0 failures when this report was written. It is still running and the coordinator should read its result with `python scripts/lane_status.py --lane fast`.
- tests/test_feature_removal.py and tests/test_cell_inspector_phone.py with -m "": 18 passed.
- Guard family as a set, plus test_deferred_imports, test_hardcoded_tokens, the move-down ratchets, test_manual_render, the cell_inspector_track, cell_browser_controls, cell_focus and services-partition tests: 108 passed.
- ruff check .: clean.
- Touched files: test_cell_inspector_app.py, test_cell_inspector_track.py, test_scatter_show_cell_through_the_real_page.py and test_saved_plots_render_service.py, 92 passed.
