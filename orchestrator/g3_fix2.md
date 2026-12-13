# G3 round 2 (review: ACCEPT WITH SMALL FIXES of zstack/g3 41187c4f4)
Branch zstack/g3, continue from 41187c4f4; first merge origin/claude/kind-hypatia-zqnzam.
F1. Caller wiring untested. Each of these mutations left test_zstack_nanowell_reads, _bar and
    test_nanowell_crop_view green: drop view=view at review/features/nanowell/controller.py ~2160
    (Extremes), ~2276 (draw_popout), ~2308 (_popout_more), ~2415 (redraw_detail), _window_controller.py
    ~713 (_want_crops); and table_frame_compute.table_frame (~172) calling channel_frame without view.
    Add tests that drive _draw_extremes (or draw_popout) and _want_crops with st.z_view = ZView("plane", 3)
    and spy on crops_for_sites / site_crops for view= (assert at the boundary); one that calls
    table_frame(..., view=) on a GFP montage token and asserts the view reached the read. Each mutation
    above must then fail with an AssertionError — report which test catches each.
F2. Image Table pinned to a plane: the phase MONTAGE frame (table_frame_compute._phase_frame ~194) is the
    run's saved montage with no note, beside MONTAGE GFP at the pinned plane. When is_look_only(view) and
    channel == "", return a NanowellFrame note (reaches the status line via _note_nanowell_frame) saying
    the phase montage is the plane the wells were located on, not the pinned plane. Fix the stale
    image_compose.cell_z_token docstring ("a nanowell frame (a picture of the whole well, not of a plane)")
    for MONTAGE <CH>. Value-assert the note text.
F3. A crop that fell back to the montage under a look-only view (_cut_well, image_compute.py ~346-360):
    the figure note from crop_z_sentence claims "plane 4 of 5" for the whole figure. When
    is_look_only(view), add a clause saying the montage panel is the plane the wells were located on,
    not the chosen one. Make ARCHITECTURE's "falls back to the run's montage ... as it always did" match.
F4. Pre-z-block stack whose tile store was released shows no chip: Array + Full resolution -> plane 3 ->
    Image layer to Run montage (controller.py ~1467 release_tiles) -> Extremes: crops cut at plane 3,
    chip "" because chip_of_view reads depth from st.tile_store. Fix: keep the tile depth on the state
    when tiles are released (preferred), and a test following that exact sequence asserting the chip text.
F5. On the integration branch tests/test_image_table_frames_export.py fails 19 tests
    (AttributeError: 'types.SimpleNamespace' object has no attribute 'pipeline_info' at
    review/data/dataset_dims.py:264, from image_compose.cell_z_token -> member_depth). It failed the same
    before G3, so an earlier merged row broke it. Find which (git log -S on dataset_dims / cell_z_token),
    decide whether the stub is wrong (the test's ctx lacks a field the real ctx has) or the code reaches
    for something it should not, fix the right side, say which and why. All 32 must pass.
Optional: M10 (crop_z_sentence using zbc.chip) fails with AttributeError on the stub; make that test's
    stub real enough that it fails with an AssertionError.
Run touched files + guard family by name, ALLWELL_TEST_WORKERS=1 (nanowell files are gated lanes: name
them). Mutations on cp copies. Commit with trailer, push origin HEAD:zstack/g3, hand back sha + per-item.
