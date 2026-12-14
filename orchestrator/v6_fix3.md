# V6 round 4 (Opus review of zstack/v6 52b07da5a: ACCEPT WITH SMALL FIXES)

Work on zstack/v6 from 52b07da5a. First merge origin/zstack/pr-next. Do all five.

1. review/data/cell_crop.py:231, the re-cut path: `stack[planes.index(site.plane)]` -> `stack[site.plane]` stays green because
   test_a_cell_the_page_did_not_name_is_still_cut_with_its_own_outline uses the `world` fixture (planes 0..10, plane == page).
   Repeat that test on the 6-page world (planes 1,3,5,...,11) and prove the mutation fails it with an AssertionError (assert
   the crop equals the expected page's labels in the box, so it is not an IndexError that fails it).
2. review_image/renderer.py:814 `_why_undecodable` has no test: reverting it to `return str(exc)` is green. Add a test that
   reaches it with a ZReadError and asserts the exact sentence (no "(read: ...)" tail); prove the mutation fails it.
3. ARCHITECTURE.md ~18836-18837 still says every cell's VolumeSite holds "a copy of the centre plane's labels inside the box".
   Rewrite: the crop is copied only for the cells asked for (the page's cells for that field, or the popup's one cell), the
   others hold None, and volume_site(crop=True) cuts it from the stack (through the edited-stack store) when a cell outside
   them is asked for.
4. The sentence "No segmentation mask was found for {well}, field {fov}, timepoint {tp}, so the cell cannot be located." is
   written three times in cell_crop.py (:219, :227, :301). One helper holds it; the three sites call it. Words unchanged.
5. test_a_page_copies_label_crops_only_for_its_own_cells: the last assertion ("token and note ask for no crop") asks about cell
   2, which already has its crop, so removing crop=False from centre_plane_token (worker.py:171) is green. Ask about a cell
   outside the page (assert its mask_crop stays None after token and note); prove the mutation fails.
