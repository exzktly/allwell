# CLAUDE.md lines owed once R18 is accepted (from the R18 r2 worker; apply on pr-next after stage3 merges)
§1 after --public-data:
scripts/test.sh --gl   # the 3-D view on real OpenGL (Mesa llvmpipe under an Xvfb): needs tests/requirements-gl.txt and Xvfb; skips without them, except under ALLWELL_GL_REQUIRED=1 (CI sets it)
§2: "four rosters" -> "five"; bullet: GL (~6 tests, --gl, roster GL_FILES): the 3-D view on a real OpenGL context (llvmpipe on an Xvfb display per child pytest); triggers in tests/_lanes.py::GATES["gl"] are the view_3d package and _side_views_page.py, because registry string-named services hide them from the import graph (tests/test_gl_lane_triggers_cover_the_3d_view.py holds that).
Timing table: | GL lane, local, 4 CPUs | 22–42 s (6 tests, each a child pytest on its own Xvfb display) | — re-measure on a quiet container first.

## Also owed in CLAUDE.md §2 (from st3poll 6ffe14e30): sixth item in "Five things keep the fast lane fast" → reword count
6. **A test leaves phone layout as it found it.** phone_layout.set_on(False) clears only the flag; PhoneShell.set_on(False) also drops ui.theme's touch unit. An autouse fixture in tests/conftest.py (_a_test_leaves_the_layout_as_it_found_it, plus _a_file_leaves_the_desk_layout per file) fails the test that changed them by name and restores the desk. Leave through the shell in a finally, then the flag. ARCHITECTURE.md §10.4 rule 13.
