# N15 round 2 (Opus REJECT of zstack/n15 20f22cb61)

Work in /home/user/allwell/.claude/worktrees/n15 (local branch n15). First `git merge --no-edit origin/zstack/pr-next`. Push after every commit: timeout 110 git push origin n15:zstack/n15.
Review: /tmp/claude-0/s/965629431244/scratchpad/n15_review1.txt (read all of it).

CHANGE OF DEFAULT (orchestrator decision, overnight, Q154 still pending for the user): follow the app's existing whole-volume convention (§6.14 rule 1) instead of "As measured = located plane". A whole-volume run has no single measured image:
- On a volume run the Nanowells Z bar hides its *As measured* entry, exactly as Segmentation does: reuse review/core/z_bar_view.sync_measured_entry(..., hidden=True) (see review/features/image_browser/review_image/renderer.py:737-744). No new wording; reuse NO_MEASURED_IMAGE only where Segmentation shows it.
- The page opens on z_view.volume_default_plane(block) (the middle measured plane), the same rule every other page uses, never restored from disk.
- Every view on a volume run is then a plane or a projection, so `is_look_only` is True everywhere and the hover "measured:" prefix, the Array footer's chip words and the Extremes/Distribution crop note follow without special cases. Verify each of those three surfaces with a test (finding 2): hover value carries "measured:", the footer carries the chip words, the crop note says the crop is one plane / projection of the volume in the chip's words.
- Remove the new As-measured volume branch in tile_read and the new string "… showing GFP as measured (best-focus plane) · measured as a whole volume" and its duplicate literal (findings 1, 5). Phase keeps the located plane only where phase is drawn as its located plane today (check what Segmentation does with phase on a volume run and match; report).
- Make the change easy to swap if the user rules otherwise: the default-view choice lives in one function.
Also:
- Finding 3: rewrite ARCHITECTURE ~16003-16005 (only a malformed block is refused now).
- Finding 4: the app test locates tiles on planes that differ from each other and from the middle (F0 on 0, F1 on 2); a test for a volume tile with no geometry_plane_index if any path still reads it.
- Finding 5: the volume z-block + geometry_plane_index loop: one shared helper in tests (the C4 branch has write_stack_dataset doing the same; make the helper usable by both — it lives in tests/test_zstack_nanowell_bar.py or a tests/_ support module).
- Finding 6: check the readout and "." stepping at the opening plane are consistent (no skipped plane); fix if this branch causes it, report if pre-existing for best_focus.
- README (~8210-8224, ~9179) and ARCHITECTURE describe the final behaviour.
Mutations to prove: As measured shown on volume → test fails; opening plane not the middle → test fails; hover prefix missing at the opening view → test fails.
Run: test_zstack_nanowell_bar.py -m "" alone; test_zstack_nanowell_reads, test_nanowell_page_extremes, test_nanowell_crop_view, test_nanowell_full_montage; the other importers the review listed; guard family; ruff. ALLWELL_TEST_WORKERS=1, one pytest at a time.
Report with evidence and final hash.
