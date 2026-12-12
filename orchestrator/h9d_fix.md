# H9d round 2 fixes (review REJECT of zstack/h9d 68c1ac1c7)
Merge integration (claude/kind-hypatia-zqnzam) first; conflicts in tests/test_guards_bite.py and tests/test_zstack_shared_helpers.py are append-both.
1. review/features/smfish/tab_view.py:803 — chip_text(...) must pass numbers=z.numbers, source_total=z.total, depth=z.depth so the status line matches the bar on cut files (expect "Plane 5 of 11 · …", "As measured · plane 7 of 11"). Add a test on a cut file (acq planes 3,5,7,9,11 of 11; block handling=plane plane_index=6).
2. tests/test_zstack_shared_helpers.py:412 — rename H9d's _PLANE_RUN to _CUT_PLANE_RUN (it rebinds the global used at :304/:308).
3. Guard z_viewer_offenders_in: also flag ZRead("plane", …, acquisition=True, …) built directly outside the owner, and bar.set_unavailable(...) outside review/core/z_bar_view.py; add a case each to Z_VIEWER_VIOLATIONS in tests/test_guards_bite.py. Write in the guard's docstring the known limit: it does not hold A19's one-frame-resolver for a fourth viewer that rebuilds field_record+resolve+measured_page+source_numbering.
4. Test build_bar(page=...) where page != parent: assert shortcuts installed on page (mutation install_keys(parent) must fail).
5. Optional: renderer.py:682 drop the hand phase= and use frame.phase.
Ruling recorded: measured_read(read, kept) accepted over A22's (read, ctx).
Widen the H9d row's Files line: nanowell/image_compute.py, nanowell/z_bar_view.py, nanowell/z_bar_compute.py, preview/panel_view.py, smfish/tab_view.py.
