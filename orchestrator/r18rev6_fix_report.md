R18 final fix round (r18rev6): commit e6a76efb9 on zstack/r18 (above merge 86a2a4775 = c3b20d28a + origin/zstack/pr-next-wip 60cd906f7)

## Per finding, with mutation evidence (each mutation applied alone, then reverted)
- B1 (channel with no stack kept the old target): View3dWindow.drop_target(channel) sets src=None, keeps win.frame (well, fov, tp); controller.set_channel reads win.frame. 3 new tests in tests/test_view_3d_window_reads.py (read in flight / held flat build / running graphics check, then pick cy5). Mutation "drop_target keeps src": all 3 fail ("the old channel's picture was drawn while CY5 is chosen").
- L3 (title): drop_target sets the title from win.frame + new channel. Mutation (no title update): the same 3 fail ('… GFP' == '… CY5').
- B2 (strip/side tiles not ringed): ring_focused walks _CellThumb, StripTileWidget, SideTileWidget; make_cell_thumb sets `focused` on composed tiles; _Tile.desc property. New parametrized test (strip, side) in tests/test_cell_browser_rings_the_focused_cell.py. Mutation walk=_CellThumb only: 2 fail; mutation no property at build: 2 fail.
- B3: the two tests/test_view_3d_window.py sentences now include the inspector (and assert the inspector is in the build). They failed on 86a2a4775 in the fast lane; pass now.
- L1/L2: README sentences updated (inspector clause, noted as build-dependent); "yellow" -> the theme's accent colour (blue in the default theme). ARCHITECTURE: win.frame/drop_target, tile kinds ringed, weak ctx, flat_plan tuple renamed per_plane->estimate.
- B4: _view_3d_entry button and phone-form callback via core.weak_slot.weak_ctx_slot with module-level handlers. Mutation (phone_form a lambda over ctx): test_a_closed_shell_is_freed fails ("a closed shell … is still alive"). Mutation (click a lambda over ctx): the guard stays green — that connection dies with the button, so it was never a leak; the weak slot there is defensive.
- L4: new test_on_the_flat_field_stage_another_channel_is_divided_by_its_own_field (per-channel _estimate_flatfield). Mutation M4 (_flat_plan uses the page channel): fails ('mcherry' in ['gfp']).
- L5: new test_on_the_gaussian_flat_field_stage_every_plane_is_divided_by_the_run_s_one_field. Mutations (per-plane own field; no division): both fail.
- L6–L11: recorded in R18's tracker row as follow-ups, not fixed.

## New user-visible strings
None new. Shipped sentences only re-documented (README).

## Runs (at e6a76efb9's tree, before commit for the first three)
- ruff check .: clean.
- Guard family as a set + test_deferred_imports, test_a_closed_shell_is_freed, the 4 ratchets, and the touched files (cell_browser ring, view_3d_window, view_3d_window_reads, view_3d_compute, side_views_page, feature_removal): 208 passed.
- GL lane (Xvfb, ALLWELL_GL_REQUIRED=1, whole): 6 passed, 2 skipped (same as before the fix).
- Fast lane (whole selection, ALLWELL_TEST_WORKERS=1, gate.sh --heavy) at e6a76efb9: DONE (passed), 22,227 of 22,227 — 22,182 passed, 45 skipped, 0 failed. Results: /tmp/allwell-test-reports/fast-e6a76efb9-20261221T224130Z.results.
- Pushed: c3b20d28a..e6a76efb9 to zstack/r18 (the merge 86a2a4775 is included). bt-* scratch folders deleted.
