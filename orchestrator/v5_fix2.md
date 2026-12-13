# V5 round 3 fixes (Opus re-review REJECT of zstack/v5 e6e57c19c)

Work on branch zstack/v5 from e6e57c19c. Every earlier finding is fixed and its mutations bite; these remain.

## Must fix
1. The edited-stack cache in review/features/image_browser/review_image/volume_view.py:48-79 (`_EDITED`, a module global)
   keys on (mask_ref.full_path_str, well, fov, tp, mask_signature(ctx, well)) and nothing about the label file itself.
   Nothing clears it (not invalidate_review_image_frame_cache, not the dataset-load path). Reviewer's probe on Segmentation's
   real builder via _World: add a redraw correction, show plane 3; rewrite A01_GFP_F001_0_labels.tif at the same path with
   cell 2 renumbered to 5 (a pipeline re-run into the same folder, corrections file untouched); D.invalidate_decode_cache() and
   invalidate_review_image_frame_cache(ctx); step to plane 4 and back: plane 3 still draws [1, 2]; with _EDITED.clear() it draws [1, 5].
   Fix: key on the label member's mtime_ns and size (as image_discovery._member_reader keys its stack cache on mtime) AND clear
   _EDITED wherever the frame cache is invalidated. Add a test that rewrites the archive and asserts the new labels are drawn.
   Correct the ARCHITECTURE sentence "keeps the edited stack per field and per corrections-file state" to name the full key.
2. No test pins the corrections signature in the key: dropping `signature` from the key leaves all 35 tests in
   test_zstack_mask_planes.py green. Add: show plane k, append an op, show plane k again, assert the new edit is drawn.
   Prove it by that mutation (AssertionError).

## Should fix
3. review/domain/z_view.py:191 (resolve's blank best-focus branch) still reads planes[len(planes) // 2]; route it through
   pipeline.zstack.middle_plane (whose docstring claims to be the one place). Mutation must fail a test.
4. test_as_measured_is_not_offered_for_a_volume_with_a_real_page checks only the bar's combo; also check the phone item
   `_review_image_phone_show`'s combo (row 0 hidden, greyed, tooltip). Passing None for the phone item in renderer.sync_z_bar must fail it.

Not V5's: tests/test_zstack_card.py::test_z_with_tracking_is_not_a_run_problem fails in a Tracking-less tree; already fixed on the
integration branch (importorskip). Do not touch it.

Report: commits, tests run (ALLWELL_TEST_WORKERS=1 scripts/test.sh, files only), each mutation and the test it failed, new user-visible words verbatim.
