# R14 round 2 (review REJECT of zstack/r14 4fc388f60)
Merge origin/claude/kind-hypatia-zqnzam into zstack/r14 first (H9d merged: build_bar, ZBar.sync; N9 merged: Nanowells has a Z bar now — add the Nanowells "▸ plane 2" stop if the stacks dataset can carry nanowells cheaply; otherwise keep the EMPTY row and say why in it).
1. test_after_a_plane_is_pressed_the_page_asks_for_no_more_width_than_the_phone_has: measure the PAGE's content width against the phone, not the bar's hint. It will then fail on smFISH (status line); mark that case a strict xfail naming row R19, like the chip test.
2. Move test_a_vertical_drag_on_the_image_does_not_change_the_plane (behaviour) out of tests/test_zstack_bar_phone.py (UI lane, never in CI) into a non-roster file; update the roster reason for test_zstack_bar_phone.py in tests/_lanes.py to mention R14's additions.
3. Playground chip test: drive the real '.' press path instead of calling update_chip yourself (or, if R8 already tests that wiring, name that test in a comment and keep the direct call).
4. ARCHITECTURE.md §10.4: say Playground has no Controls-sheet stop at plane 2 (no control band; its phone Show lives in a dock) instead of claiming every Z page gets one.
5. tests/test_zstack_page_dataset.py imports Qt via tests._page_datasets — make it Qt-free or say in its docstring why not.
Each KNOWN entry in tests/test_every_page_renders.py must name its tracker row: smFISH status line -> R19, Segmentation sideways -> R20, Cell Browser note -> R21, Show combo label -> R22.
Do NOT run the full every-page render test; run one case with `python -m tests._page_render_case` as the reviewer did if needed (pytest -k does not narrow it).
