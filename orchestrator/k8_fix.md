# K8 round 2 (Opus REJECT of zstack/k8 af23af2a9)

Work on zstack/k8 from af23af2a9 in your own worktree; first merge origin/zstack/pr-next (e1f1ecf60) into
it. Local branch, push `git push origin <local>:zstack/k8` after every commit. Rules: scratchpad/round_brief.md.

1. The spec's Break-it does not fail. With `open_on_plane` mutated to `page = depth // 2`,
   tests/test_zstack_tracking_film.py stays green: the fixture file holds only the measured planes
   (1, 2, 4, 5, 9), whose middle page is also the middle measured plane. Build the default-plane test
   on a file holding unmeasured planes too (e.g. 6+ pages where depth//2 lands on a different plane than
   the middle measured one), assert the view AND the pixels, and fix the test file's docstring (its
   "plane 2, page 1" arithmetic is wrong). Watch it fail under `depth // 2`.
2. Spec Change item 2 is missing: "The track overlay places each cell at its XY position on every plane,
   drawn solid on planes its object occupies and faint elsewhere (the store's per-cell z range from K7
   decides)." Today a plane the tracked cell does not occupy shows no mark at all, identical to an
   unmeasured plane or a missing mask (CLAUDE.md §7). Implement it (solid where it occupies, faint —
   theme token, not a hardcoded alpha — at its XY elsewhere), say it in README where the film is
   described, and test it with pixels on an occupied and an unoccupied plane.
3. Edit path tests. Each mutation below left every test green; add a test that fails for each:
   (a) PLANE_OPS = ("add",): redraw on a volume end to end, saved with plane_index;
   (b) original_stack returning one page: a fixture with a label present only on another plane, and a
       new label minted that must not collide with it;
   (c) _frame_masks.edited_stack reading the unedited stack: the film and the editor show a saved edit;
   (d) editor_view._outline_image drawing projection footprints solid: the editor's dashed outlines,
       measured as the film's are;
   plus undo of a plane edit.
4. _mask_projector._labels on a volume is untested. Add a volume case to tests/test_tracking_mask_projector.py.
   Check whether the ZYX mask then reaching `overlay.count(fov, tp, mask)` in `_build_plan` is handled
   (run it); if not, fix it or limit it, and make ARCHITECTURE say what is true.
5. Phone: the film's Z bar has no Show item in the Controls sheet (build_bar passes no band=/phone_key=),
   so a phone user cannot choose Max or Mean on Tracking. Wire it the way Segmentation does
   (z_bar_view.add_phone_show) and test it at phone size (tests/test_tracking_fits_a_phone._phone).
6. README says erasing changes "that plane of the cell (erasing removes the whole cell)" — erase sends
   delete with no plane_index and removes every plane. Fix the README sentence, and make Tracking's
   erase say what Segmentation says, reusing `volume_view.delete_note` (move it to a shared layer if a
   feature cannot import it), e.g. "Delete removes the cell from every plane (4 to 8)." Do not invent
   new wording.
7. Minor: update the old importers of the moved symbols (renderer.py:708, :745,
   tests/test_zstack_mask_planes.py:630) to the new homes and drop the `# noqa: F401` re-exports if
   nothing else uses them.
8. The reviewer saw a worker crash in tests/test_tracking_edit_path.py (node down) during a 134-file run
   with other sessions contending; those files passed alone. Run test_tracking_edit_path.py and
   test_tracking_smfish_overlay_reads_plane_one.py alone on your branch and report.

New user-visible strings: list them verbatim; prefer existing approved text. Run the tracking and zstack
tracking test files (non-slow, a few files at a time), the full-app tracking files a file or two at a
time with -m "", the guard family as a set, test_guards_bite, ruff. ALLWELL_TEST_WORKERS=1, one pytest at
a time, never a whole lane, never pip install. Report each mutation and which test it fails.
