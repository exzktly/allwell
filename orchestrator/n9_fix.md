# N9 round 2 fixes (review REJECT of zstack/n9 1fac9f9e6)

Work on branch zstack/n9 (fetch, check out origin/zstack/n9). First `git merge --no-edit origin/claude/kind-hypatia-zqnzam`
(merge-tree is clean; R8's tuning_text and R15b's mixed_clause are now in review/domain/z_view.py). One fix commit on top.

D1. review/domain/z_view.py `nanowell_chip_text` must reuse `_block_facts`, `_shown` and `_measured_as` (lower-casing
    the first letter, as R8's `tuning_text` does) instead of re-writing them; keep only the two nanowell-specific branches
    (best-focus "each tile's best-focus plane"; phase "as measured (best-focus plane)") and one shared volume message.
    The rendered strings must not change ("showing GFP, max of 11 planes", etc.) — assert the exact strings.
D2. review/features/nanowell/z_bar_compute.py `plan()`: use `review.data.dataset_dims.original_numbers(kept, depth)`,
    `source_planes` for the z_planes check, and the existing measured-plane-to-page mapping (renderer.z_frame's concept,
    A19) — call the shared function if one exists; if it is private to another feature, leave a comment naming A19 / H9d
    as the row that will share it. No hand-written `+1`.
D3. `scrub_from_scroll` is now written three times (smfish/zbar_view.py:66, nanowell/z_bar_view.py:97, A21). Move one
    shared version into review/core/z_bar_view.py (taking the Shift check / bool return as needed) and make smfish and
    nanowell both call it. smfish behaviour must not change (run its tests).
D4. Add a one-line comment at nanowell z_bar_view.sync_z_bar naming §10.18 A20 and row H9d (shared ZBar.sync does not
    exist yet), and say so in your report.
F1. Ruling: a stack dataset with no `z` block (pre-work, multi-page tiles) DOES get the bar, as Segmentation already
    offers one there (`dataset_has_stacks`) and chip_text words it "As measured · plane 1 of 11". Fix has_z and the
    docstring. Rename the misnamed test to say what it pins (now: such a stack gets the bar), and add the real 2-D case
    (1-page tiles, no z block) → no bar, page unchanged.
F2. Make `test_one_page_of_tiles_disables_the_bar…` use genuinely 1-page tiles (a state a run writes), or rename it to
    what it measures.
F3. `test_the_view_is_never_saved`: assert the saved snapshot is identical at MEASURED and at ZView("plane", 1).
F4. Add a page-path test that a cut dataset (kept [2,4,6] of 11, plane run at index 4) gives plan() numbers (3,5,7),
    total 11, measured page 1 — and check a plan() returning numbers=None fails it.
Also add a bar-file test that the footer does NOT carry the chip's words under As measured.
F5 files outside the Files line are accepted (review/core/z_bar_view.py shared= param, hover/renderer, new modules,
the stub fix).

Run: tests/test_zstack_nanowell_bar.py, tests/test_zstack_nanowell_reads.py (-m ""), the smfish zbar tests,
test_zstack_bar, test_zstack_bar_phone, test_zstack_segmentation, the nanowell array tests the reviewer named, the guard
family, test_phone_mode_stays_in_views, ruff — all with ALLWELL_TEST_WORKERS=1 scripts/test.sh. Push origin zstack/n9.
Report commit, totals, and the F4 mutation result.
