# V6 round 2 (Opus REJECT of zstack/v6 6c2fcfaf1) + user rulings Q112/Q113

Work on zstack/v6 from 6c2fcfaf1. FIRST merge origin/zstack/pr-next (it now holds V5a fc8c4296a, V10, V11) and resolve the conflict in
review/features/image_browser/review_image/volume_view.py: volume_mask.clear_edited() returns the bytes freed; tests/test_idle_memory.py's
edited-stack test fills volume_mask._EDITED.

Must fix
1. tests/test_zstack_shared_helpers.py: 4 tests fail on 6c2fcfaf1 (AttributeError nucleus_id) because
   review/features/scatter/cell_viewer_view.py:145 measured_chips reads address.nucleus_id on every dataset. Ask volume_plane_for only when
   is_volume(ctx); 2-D unchanged. Run that file.
2. Idle release of the moved store: the Cell Browser and Scatter popup fill volume_mask's store without importing volume_view, so V5a's
   import-time registration misses it. Make review/core/idle_memory.release_idle_memory empty review.data.volume_mask directly (core may
   import review.data; volume_mask stays Qt-free), drop volume_view's registration if it becomes redundant, update ARCHITECTURE's V5a
   sentence. Test: a release frees the store when volume_view was never imported (e.g. run the check in a subprocess, or assert the release
   path reaches volume_mask without the registry).
3. "A page decodes a field's stack once" is false beyond 4 fields (cell_crop.py:122-147: volume_site calls _field_stack per tile; LRU of 4).
   Keep each cell's crop box and centre-page label crop in the page cache when the table is built, so later tiles don't touch the LRU.
   Test with >= 5 fields interleaved (a metric-sorted page): each field's stack decoded once.
4. Gap in Z (user ruling Q113): keep the footprint crop and say so on the Cell Browser tile tooltip and in the Scatter popup, exactly:
   "This cell has no pixels on its centre plane; outline not drawn." Test both surfaces (M6 — compose_cell_rgb box from mask_full — must fail).
   Add the case to README_WellViewer.md.
5. User ruling Q112: words approved — note "Tiles show each cell's centre plane."; tooltip line "Z:center 7/11"; the Scatter popup's first
   line on a whole-volume dataset says "Centre plane 7 of 11 · measured as a whole volume" (assert the exact text).

Should fix
6. pipeline/zstack_cells.py: acquisition_position (:140) and z_extents (:97) keep the subset/missing-id bug fixed in cell_centroids_3d
   (:76-84). One private helper mapping voxels to rows for all three; missing id -> NaN, never 0.0. Test a subset for each.
7. cell_browser/worker.py:83 drops volume_site's reason (_why): put it in frame_notes[(well, tp, fov)] so the loader's unshown path reports
   it, as the popup does. Test.
8. frame_load.py ~600 (and V5's load_mask_array) put str(ZReadError) with its repr tail "(read: ZRead(...))" into a user note. Strip the
   tail in both places (one helper). Test the missing-plane note (M8: remove the ZReadError branch must fail).
9. Test the 4-stack LRU bound of volume_mask._EDITED_MAX (M13: no eviction must fail).
10. Duplication: one frame_load helper for "the plane view of acquisition plane P" used by worker.centre_plane_token, measured_chips'
    volume branch and volume_tile_view, and reuse frame_load.resolve_frame's numbering step; _field_stack should reuse load_mask_array's
    mask-reference lookup rather than repeat it.
Run each mutation you name; report AssertionErrors. Also run tests/test_cell_browser_tab.py with -m "".
