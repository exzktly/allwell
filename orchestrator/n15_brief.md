# N15 — a whole-volume nanowell run's Array view at Full resolution

Work in /home/user/allwell/.claude/worktrees/n15 (local branch n15, from origin/zstack/pr-next). Push after every commit: timeout 110 git push origin n15:zstack/n15.
Read /tmp/claude-0/s/965629431244/scratchpad/round_brief.md (standing rules), the tracker row N15 and Q154 in _Docs/Markdowns/Z_STACK_TRACKER.md, and finding 1 of /tmp/claude-0/s/965629431244/scratchpad/c4_review1.txt.

Defect: on a whole-volume nanowell run (z block handling "volume"), Nanowells ▸ Array ▸ Image set "tiles" ▸ Full resolution offers no Z bar (z_bar_compute.SHOWN_HANDLINGS / has_z excludes volume) and a fluorescence channel draws no tile: review/domain/z_view.py raises NotImplementedError("Review does not yet show a whole-volume run's frame …") at ~:126 and ~:187.

Build (the default taken pending the user's Q154 — keep it easy to change):
- has_z / the Z bar is offered on a volume run. Every plane and the max/mean projections are a look of the measured volume; the chip uses the shared wording (z_view.VOLUME_TAIL, e.g. "Plane 3 of 5 · measured as a whole volume"), the same chip Review's other image views use for volume runs (find the shared helper; do not write a new string).
- "As measured" on a volume run resolves to the plane the wells were located on (the tile's geometry_plane_index / the located plane the phase channel already draws), so the page opens on it; say so in the chip if the shared chip has such a form, else plain "Plane k of N · measured as a whole volume".
- Phase keeps drawing the located plane as today.
- Remove the NotImplementedError paths this makes reachable, and any docstring that says a volume frame is "a later row's".
- README_WellViewer.md: the Full-resolution section (~8210–8222) says where the bar is absent; add the volume case correctly. Fix the stale line ~2140 that says --z_handling volume with a nanowell run "is refused" (lines ~1391 and ~7547 say it is allowed). ARCHITECTURE: update the z_view / z_bar section that describes the handlings.
- Check whether Extremes and Distribution-window GFP crops also come out blank on a volume run (the reviewer did not check); fix them the same way if they share the resolver, or report.

Tests (behaviour at the boundary, fixture where right and wrong differ):
- A volume dataset (tests/test_zstack_nanowell_bar.py has write_stack_dataset; rewrite its z block to {"handling":"volume","planes_total":3,"plane_indices":[0,1,2]}). Assert: the bar is offered; pressing "." steps the plane and the tile store loads that plane's pixels (distinct pixel values per plane so a wrong plane fails); GFP tiles are drawn (store loaded() > 0); the chip text is the shared volume chip.
- Mutation: restore the raise → the test fails with an AssertionError naming the missing bar/tiles.
Run: the files you touch and their importers, the guard family as a set, ruff. ALLWELL_TEST_WORKERS=1, one pytest process at a time; a full-app file only with -m "" and alone. Never a whole lane.
No new user-visible wording beyond reusing existing strings; if you must add one, quote it verbatim in the report (it needs the user's approval).
Report each item with evidence and the final commit hash.
