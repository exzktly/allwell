# D2 stage-1 round 2 (review: ACCEPT WITH SMALL FIXES of zstack/d2 a5fe02191) — README only
Work on zstack/d2 (fetch; commit on top; push). Merge origin/claude/kind-hypatia-zqnzam into it first.
1. §3a "Looking through a stack": "each is the page's own and moves no other page" is false. Segmentation
   (review/features/preview/panel_view.py:421), Playground (playground/zbar_view.py:166) and smFISH
   (smfish/zbar_view.py:24) bars are shared (build_bar shared=True: one ctx.state.image_view.z_view). Write:
   Segmentation, the Playground and smFISH share one choice — stepping one moves the other two; the Nanowells bar
   and the Image Table's Plane are each their own page's.
2. "the one Z-dependent column is qc_edge_focus" (§3a "What a run records") and the CSV section's "qc_edge_focus
   … is the one column that depends on a Z stack's handling": false — every column is measured on the one reduced
   image, so intensities, area, shape and smFISH counts all depend on the handling. Say that; single out
   qc_edge_focus only because its scale shifts even for the same cell's sharpness (point at "Per-cell focus").
3. The focus score is described twice and the card bullet says "after the plane's overall brightness is divided
   out" (the rejected mean² rule). One sentence: variance of the image's Laplacian of Gaussian (sigma 3 pixels)
   divided by the plane's variance (pipeline/zstack.py best_focus_index).
4. `fallbacks` is grouped with page0_wells under one parenthesis; nothing writes it (z_block_for_run is never
   passed it, always []). Say so, as the text does for volume_method and smfish_filter_z.
5. "Each field's own record adds…": say where — the field's entry in pipeline_info.json's field_quality block,
   which also carries z_planes.
6. Codec paragraph: missing full stop after the quoted message; the CZI message names the same imagecodecs
   package and also offers re-exporting uncompressed from ZEN — say that rather than "the same need for its own
   codec".
7. Table row "plane with --z_plane_index": add "(counted from 0)"; the card's Plane box counts from 1.
8. "Planes and Use every nth plane limit which planes every choice considers": both rows are hidden for One
   plane — "every other choice" (or name the three).
9. §3a: one clause that an older plate a converter projected shows no Z card and reads as 2-D (T6).
10. Sweep three pre-existing sentences that imply Whole volume is available (lines ~4626 Pipeline info "Measured
    on" list incl. "Whole volume (3-D)", ~8474 Tracking "when the run measured the whole volume", ~9484 Playground
    "A Whole volume run … says so"): Whole volume is not offered in this version — remove or reword so nothing
    reads as available (the V rows add them back).
Run: ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_help_topics.py tests/test_doc_version_sync.py
tests/test_docs_fences_close.py plus the test files that read README_WellViewer (grep -l README_WellViewer tests/*.py),
excluding test_guards_bite/test_change_scope/test_profile_build. Report each item done.
