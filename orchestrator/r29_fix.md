# R29 round 2 (Opus REJECT of zstack/r29 60555de00)

Work on zstack/r29 from 60555de00 in the worktree .claude/worktrees/r29. Fix all four, then push.

1. BLOCKING — an erase in the editor leaves the open Cell Browser's tile. The editor's landing
   (review/features/tracking/controller.py:1063-1097, trc.apply_mask_ops -> _land) calls only
   cell_browser.refresh_count and cell_browser.redraw_outlines; redraw_outlines (cell_browser/controller.py:355-375)
   recomposes st.cells[:st.loaded] and leaves cells/count alone. Probe: after apply_mask_ops deleting label 1,
   ids stayed ['1','2','7','8'] and the line read "Showing 17 / 17 cells · Includes cells edited in the track
   editor (1 removed; well A01)." Fix: on a landing the Cell Browser re-collects (or at least drops cells whose
   row now has MaskEdit_Pass 0, fixes n_matched/loaded) and recomposes — without Cell Browser importing Tracking
   (removable-feature rule). Test through the real control like tests/test_tracking_mask_edit_reaches_every_page.py:156:
   real trc.apply_mask_ops, qtbot.waitUntil, no apply_filters by the test. Add a withdraw_mask_ops case showing
   the cell coming back in the open gallery.
2. Saved-set source untested: moving the AND into _source_mask's criteria branch only stays green. Add a case:
   st.saved_cells holds nucleus 1 and a QC-failed member; erase nucleus 1; assert 1 is not a tile and the
   QC-failed member still is. Watch it fail with the mutation before keeping it.
3. _not_erased (collect.py:519-524) uses fillna(1) != 0; use fillna(1).eq(1) to match data_loading.df_included_mask.
4. Docs: README line ending "…are still listed, as before." — drop "as before" (no change-history wording).
   Amend the saved-set comment in _source_mask ("no criteria and no inclusion layer") for the erased-cell exception.

No new user-visible strings unless needed; list any in the report. ALLWELL_TEST_WORKERS=1; run the touched test
files, test_tracking_mask_edit_reaches_every_page.py, test_track_feature_removable.py, the guard family as a set,
ruff. Report each item with the mutation that proves its test bites.
