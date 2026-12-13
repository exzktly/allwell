# N6 round 2 (review: ACCEPT WITH SMALL FIXES of zstack/n6 a759bd019)

Merge origin/claude/kind-hypatia-zqnzam into zstack/n6 first (it may by then include zstack/n2; if it does, resolve
item 4 there). ALLWELL_TEST_WORKERS=1, scripts/test.sh only, no whole lane, no git checkout/reset in mutation proofs.

1. tests/test_zstack_nanowell_preview_job.py::test_playground_montage_of_a_stack_uses_best_focus_and_says_so passes when
   _read_member reads page 0 and still adds the caption. Spy on nr.locate_timepoint and assert each tile equals
   phase_stack(image, 1 + n % 3)[focus], with a fixture whose page 0 differs from the focus plane. Prove with that
   mutation.
2. pipeline/nanowell_preview.py::_z_note (~271) repeats nanowell_tiles.TileReads._record (~341) character for character
   (`geometry_spec(z).with_kept(frame.kept).planes(frame.planes_total) if frame.planes_total > 1 else [0]`). Lift
   `considered_planes(z_spec, frame)` into nanowell_tiles; call it from both.
3. review/features/image_browser/playground/controller.py ~1851 with nanowell_compute._stack_spec: for the loaded
   dataset's archive, ZSpec.from_block returns None for handling None, and _stack_spec turns None + stack members into
   best focus — so a nanowell dataset whose run read page 0 is searched on a plane its run never used, contradicting the
   comment. Honour the dataset: pass an explicit "the dataset recorded no handling (page 0)" marker so _stack_spec
   defaults to best focus only when there is no dataset. Test both cases.
4. Merge with zstack/n2 conflicts in pipeline/nanowell_tiles.py (N2 splits TileReads._tile into _read + _tile and adds a
   `plane` branch in geometry() reading geometry and named planes together through WellTiles.tiles). If N2 is on the
   integration branch when you merge: move frame_of into _read, and make N2's plane branch pass the geometry_frame /
   measure_phase_frame closures to both _read calls, so the run and the preview keep sharing reads in the plane case.
   Re-run test_nanowell_tiles, test_zstack_nanowell_tiles, test_zstack_nanowell_geometry, test_zstack_nanowell_preview on
   the merge. If N2 is not yet merged, leave this item and say so.
5. Wording: _z_note says "planes 1 to 11 of 11" under a stride — use util.z_words.plane_list. _stack_spec's docstring and
   ARCHITECTURE: "agrees with a Z run over the whole stack", not "with any Z run". montage_from_archive decompresses each
   member twice (page_count then read): read with best focus once and take stacks from frame.planes_total > 1.
6. Delete nanowell_task._read_tif (no production caller); point tests/test_nanowell_tiles.py:54/99 at read_native or a
   direct tifffile read, drop the test of the dead function in test_zstack_readers_read_one_plane.py, and fix the stale
   comment at pipeline/run_report.py:396.

Recorded decision: the Playground's best-focus default for a stack archive with no run follows §8a Q15 and the N1 ruling;
not a user question.

Run the row files plus test_nanowell_preview, test_nanowell_preview_job, test_playground_nanowell_compute,
test_one_image_reader, test_nanowell_tiles, test_zstack_readers_read_one_plane, and the guard family; ruff. Commit, push
zstack/n6, hand back with the commit id, the mutation's failure message and counts.
