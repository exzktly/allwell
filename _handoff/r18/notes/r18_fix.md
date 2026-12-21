# R18 round 2 (Opus REJECT of zstack/r18 787ea53b8). Worktree /home/user/allwell/.claude/worktrees/r18 (branch zstack/r18).
First: `git fetch origin zstack/stage3 && git merge --no-edit origin/zstack/stage3`.
GL lane: PYTHONPATH=/tmp/claude-0/-home-user-allwell/d14424ed-93a8-5454-9af6-eff5ec299f1a/scratchpad/glpath ALLWELL_GL_REQUIRED=1 scripts/test.sh tests/test_view_3d_gl.py
(that dir holds only vispy, OpenGL, freetype, hsluv; never put all of r18m site-packages on the path; never pip install into ~/.allwell-test-venv).
Wording is pre-approved (Q200): list new strings in the report; do not wait.

Fix every item:
1. Ratchet: tests/test_deferred_imports.py budget was raised 66->67. Undo it. Move the two deferred imports in
   review/features/nanowell/image_compute.py (~:243 `crop_outlines`, ~:312 `well_outlines` from cell_outline_compute)
   to one module-scope import (no cycle: cell_outline_compute imports stdlib, numpy, review.data.nanowell_focus_gate).
   Then set the budget to the new count (65) and rewrite its comment. No importlib or relative-import dodges.
2. Silent raw substitution: _side_views_page.read_stack passes no flat field, so on the flat-field Stage the 3-D view
   draws raw planes with no note, and the corrected Stage's raw fallback (_Fields.raw_note) is silent. Pass
   _flat_plan(ctx, src.fields), wait on `pending` as `_data` does, carry raw_note into a window line (reuse
   sv.RAW_STRIPS meaning), add a line for a failed flat-field build. Test on the flat-field Stage.
3. canvas_view.recolour calls _mesh.set_data(vertices,faces,face_colors) — a full MeshData rebuild (0.29 s at 250k verts)
   on every focus change app-wide. Use mesh_data.set_face_colors(...) + mesh_data_changed(); make the docstring true.
4. "This run made no whole-volume masks" is shown whenever prepared.meshes is None, also for a label/stack shape
   mismatch (collect.py:45) and an unreadable label volume. Separate the three cases with true lines (mismatch:
   sv.MISMATCH meaning). Extend the mismatch test to assert the window line.
5. tests/_lanes.py gl triggers are hand-written: removing the view_3d/image_browser regexes made changes to
   canvas_view.py, controller.py, volume_compute.py and _side_views_page.read_stack select nothing. Add a guard that
   every ctx.features.service("<literal>") used in review/features/view_3d/ resolves via registry to a module the gl
   triggers match, and a liveness check that each gl pattern matches >=1 tracked file. Fix the wrong comment (cause is
   name narrowing + registry strings, not function-local imports). Drop the redundant _view_3d_entry regex if the
   graph reaches it.
6. Channel control (brief §4) missing: add the Channel combo; changing it re-reads; from the track viewer it opens on the
   film's channel.
7. open_in_3d (viewer_view.py ~1569) drives image_browser.show_cell then view_3d.open reading the page's _fields; tests
   stub both. Add a test through the real Segmentation builder with two fields proving stack_source names the cell's
   field after show_cell. Make the tooltip say it switches to Segmentation (or build the StackSource for
   (well,fov,tp) directly without driving the page — prefer this if simple).
8. Survived mutations, add tests: (a) _view_3d_entry setEnabled(stacks and not one_plane) one-plane disabled + ONE_PLANE
   tooltip; (b) window_view Image mode hides S-W4/S-W5; (c) viewer_view 3-D button disabled when no cell / missing.
9. controller read_landed and prepared_landed stale-target drops each unproven: test re-target during prepare (nothing
   drawn) and that collect.prepare is never called for a read whose target moved.
10. Duplication: volume_compute.uneven_refusal re-implements review/domain/side_views.uneven_planes — share one helper;
    scale_line re-implements sv.stretch_lines branches — reuse; vc.TRACK_BUTTON/TRACK_TIP are dead while viewer_view.py
    ~587 hard-codes the strings: use the constants.
11. Docs: ARCHITECTURE/README as needed. Tracker row R18 text: remove "behind a profile flag/off by default" (Q172 ships it
    in every build) and "approval of new strings" (Q200). Do NOT edit CLAUDE.md; put the exact lines you propose for
    CLAUDE.md §1 (scripts/test.sh --gl), §2 (a fifth gated roster) and the timing table (6 tests, 41.7 s locally) in
    your report; the coordinator applies them.
12. ci.yml GL job: apt-get install xvfb with no update on default mirrors, and no xcb/libgl1-mesa-dri libs. Route xvfb and
    the xcb plugin libs (libxcb-cursor0 libxkbcommon-x11-0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0
    libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libgl1-mesa-dri) through scripts/install_qt_system_libs.sh (it
    takes extra packages; check its early exit doesn't skip them).
13. tests/test_view_3d_gl.py CHILD_TIMEOUT_S=240 is dead under the global --timeout 90: mark the parents
    @pytest.mark.timeout(300).
14. _gl_probe.py SceneCanvas(show=True) flashes a window: try show=False + canvas.render() (prove in the GL lane); add a
    Mac checklist item about a Dock bounce.
15. test_view_3d_probe.py launcher check fails with IndexError when the block is deleted: make it assert.
16. Minor: prune st.bridges; _stretch_changed keeps the user's rotation; scale_line says pixel size unknown when that is
    what is unknown; Volume gets a float32 copy — keep uint16 (texture_format="auto") or measure the conversion.

Done-checklist (CLAUDE.md §6.2): each new branch has a test shown failing under mutation; fixtures where right and wrong
differ; no volume-sized work on the UI thread; guard family as a set + test_deferred_imports + test_monolith_budgets +
test_hardcoded_tokens + test_manual_render + test_a_gated_lane_runs_on_what_changed + your files + GL lane + ruff;
stacks-desk every-page cases. ALLWELL_TEST_WORKERS=1; never a whole lane. Commit as you go (trailer below), push with
`timeout 110 git push origin HEAD:zstack/r18`. Report commits, tests, mutations, new strings, CLAUDE.md lines.
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm
