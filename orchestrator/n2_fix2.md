# N2 round 2 (review: ACCEPT WITH SMALL FIXES of zstack/n2 2a4fc4acc)

Work on branch zstack/n2 from 2a4fc4acc; merge origin/claude/kind-hypatia-zqnzam first (`git fetch origin
claude/kind-hypatia-zqnzam && git merge --no-edit FETCH_HEAD`). One commit, push zstack/n2. Run with
ALLWELL_TEST_WORKERS=1 only the files you touch plus the guard family; ruff. The tests in
test_nanowell_threads_change_nothing.py sit near their 90 s timeout under container load (pre-existing on the base);
a Timeout there under load is not yours, but say so if you see one.

1. pipeline/nanowell_tiles.py `_member_planes`: it catches (ValueError, OSError, zipfile.BadZipFile) but tifffile
   raises tifffile.TiffFileError (subclasses Exception only), so the documented "warning, counted as single planes"
   fallback never runs, and a well whose first member is the bytes b"not a tiff at all" now fails in WellTiles'
   constructor (on the base, constructing WellTiles opened no member). Catch TiffFileError too; add a test with
   that archive asserting the warning and that construction succeeds.
2. Switch `_member_planes` to H9b's `stack_header` (the one header peek; no new TIFF reader) and take both the page
   count and the dtype itemsize from it.
3. Page count from the record (the spec's and §10.18's instruction): when the record states a depth, use
   `timepoint_depth` per channel (record in scope at pipeline/nanowell_task.py ~:898; pass `planes=` or a per-member
   depth by channel into WellTiles); fall back to the header only when the record states none. Today the first
   member in archive order decides for every member, so a dataset with z_planes_by_channel and a stack first divides
   2-D members by the stack depth (estimate too low, _copy_pays wrong, summary wrong). Test: a two-channel record
   with different depths per channel; assert the estimate and the summary line.
4. Thread-memory model (nanowell_run.py comment, ARCHITECTURE): measured, the reduction's working set does not
   scale with plane count (mean peaks 88 MiB at 11 and at 21 planes of 2048² uint16) — it is per pixel. Size the
   stack term as planes × pixels × itemsize (itemsize from the header, item 2) plus pixels × a per-pixel working-set
   constant derived from the measured 32/72/88 MiB at 2048²; rewrite the comment and the ARCHITECTURE sentence to
   say what was measured (figures, shape, date). A float32 stack must no longer be under-counted: add a test pinning
   the bytes for an 11-plane float32 member.
5. tests/test_zstack_nanowell_tiles.py::test_the_estimate_counts_the_reductions_not_the_planes: tighten the
   tolerance to one tile (spec: "within one tile"), and assert the `max` channel entry's kept dtype is uint16 (a
   max is kept native). Mutation "kept_form always returns float32" and "max kept as float32" must each fail it.
6. The locating test's expected reason is computed with nr._stack_bytes, the function under test (CLAUDE.md §7.8
   face one). Pin literal numbers instead (e.g. the bytes for 11 × 2048² uint16 written out as an integer).
7. Three changes are tested by nothing (each mutation left all tests green):
   - nanowell_task's `twice=` replaced by `[]`;
   - `prepared.stack_planes = _stack_planes(record, tp)` deleted from run_well;
   - the preflight reading raw `z_planes` instead of `timepoint_depth` (a cut dataset warned at its acquired depth).
   Add: a cut-record case to tests/test_zstack_nanowell_preflight.py; a test that run_well's prepared timepoint
   carries stack_planes (or _tile_threads_why driven from it); and a through-the-task open count under
   `--z_handling plane --z_plane_index 4` on the test_zstack_nanowell_geometry harness (each PHASE and GFP member
   opened exactly once; ~20 s a case) — put it in the nanowell roster that file belongs to (tests/_lanes.py), and
   say which. Prove each of the three mutations now fails.
8. Spec correction (orchestrator will record it): pipeline/nanowell_task.py is legitimately edited. Mention it in
   the commit message.

Report: the commit, each item with the test that pins it and the mutation that proves it, the measured constant.
