REJECT

# Review of R18 follow-ups L6–L11 at f1a53c52f (origin/claude/r18-followups, merging claude/r18-followups-b, on main 625a758f3)

Reviewed the whole diff against origin/main: the review/features/view_3d/ changes, the track viewer, test_view_3d_follow.py,
test_view_3d_app.py, the GL child, test_tracking_show_track.py and the docs. Worktree /home/user/allwell/.claude/worktrees/r18furev,
left clean. I made the mutations in a second worktree of the same commit, in my own scratch directory. Nothing was pushed.

## Blocking findings

1. **L8: no test notices a Stage change that reads the page's channel instead of the window's.**
   `controller.restage` (review/features/view_3d/controller.py:144–154) re-reads with `set_channel(ctx, win._channel)`. Every
   Stage test in tests/test_view_3d_follow.py opens the window in the page's own channel, so the window channel and the page
   channel are the same, and the right answer and a wrong one cannot differ. The brief's done-checklist item 2 names exactly
   this case: two channels plus a Stage change.
   - **The mutation.** I replaced the call with `set_channel(ctx, str(ctx.state.channel.active_image_channel))`.
   - **What survived.** test_view_3d_follow.py, test_view_3d_window_reads.py and test_view_3d_window.py all passed: 51 passed.
   - **What the user would see.** I ran a probe: open the window, pick mcherry in its Channel combo, then set the Stage to Raw.
     On HEAD it stays `mcherry`, and the combo and the title agree. Under the mutation the picture and the title become GFP
     while the combo still says `mcherry`. So a user's channel choice is silently replaced, the picture contradicts its own
     control, and nothing goes red.
   - **The fix.** Add a test using `_second_channel(w)`: pick mcherry, change the Stage, then assert `win.src.channel ==
     "mcherry"` and that the picture is mCherry's raw planes. Show that it fails under the mutation above.

## Non-blocking findings (in one list, per §6.2 #2)

2. **L11: the app test asserts none of L6 or L8 after the merge.** The second worker's brief said the L6/L8 assertions "get
   added once both branches merge". The merge commit f1a53c52f adds nothing to tests/test_view_3d_app.py. The test still covers
   open → fallback-or-canvas → focus selection → close, which is what L11's decision asks for. In the real app, nothing
   checks that a Stage change re-reads or that a channel change keeps `keep_angle=True`. That would be cheap to add on the
   recording-canvas path.

3. **Duplication without a written reason (user rule).** `window_view.FOLLOW_MS = 400` and the timer started in showEvent and
   stopped in hideEvent copy `cell_inspector/inspector_view.py:71` (FOLLOW_MS = 400) and its lines 107–109 and 251–261. The
   comment says the two run "at the same interval", but nothing ties the two constants together.
   - The compare logic differs: the inspector compares Stage, channel list and window; the 3-D view compares only the Stage.
   - A feature may not import another feature, so I do not count this as re-implemented logic.
   - Either move the interval into review/core, or write at the site why the two are kept apart. A one-line answer settles it.

4. **L8: no test covers what `_follow_stage` writes to `_stage`** (window_view.py:282–285). The line only matters on the
   `drop_target` path: `set_channel` finds no stack, so `target()` never refreshes `_stage`. Without the line, a window
   showing "MCHERRY has no stack…" would call `restage` every 400 ms for good. Today it is correct but unguarded.

5. **L8: a Stage change re-reads even when the picture cannot change.** One example is Corrected ↔ Raw on a run that kept no
   corrected stack: the test shows the pixels are identical. This is correct, because the raw-planes line does change, and it
   is cheap because the read runs off the UI thread. Noted only.

6. **L6: `fit_view` keeps the angle but resets zoom and pan.** It calls `camera.set_range()`. This matches the Z-stretch path
   and the decision's word "angle", and the README says "keep the angle". A user who zoomed in loses the zoom on a channel or
   Stage change. Ask whether the zoom should be kept too.

7. **L6: `_has_view` is not reset by `drop_dataset`.** This is harmless today, because the only way back to a field is
   `open_view`, which calls `forget_view`. Noted as a reliance.

8. **L9: the 3-D view and the side views on the same page now disagree when both values are unknown.**
   - The side views (review/domain/side_views.py:202) still say `Z spacing unknown: planes drawn ×N`.
   - The 3-D view now says `Pixel size and Z spacing unknown: …`.
   - `scale_line`'s docstring still says it uses "the side views' words".
   - The decision covers only the 3-D view, so either make the side views match or say at the site why they differ.
   - Pre-existing: `volume_compute.PIXEL_UNKNOWN` duplicates `side_views.PIXEL_SIZE_UNKNOWN`, the same string.
     `BOTH_UNKNOWN` sits beside the duplicate rather than in side_views.

9. **README wording (L7).** "built nearest the cell selected when the picture appears first" is ambiguous: it reads as "the
   picture appears first". Suggested: "built nearest the selected cell first (the one selected when the picture appears)".

10. **The docs give the GL lane's old size.**
    - CLAUDE.md:115 says "~6 tests".
    - CLAUDE.md:249's timing row says "36–40 s (6 passed, 2 skipped)".
    - The tests/_lanes.py `GL_FILES` reason does not mention the new angle test.
    - I measured 7 passed and 2 skipped in 93 s, holding two gate slots; the container was not otherwise idle.

11. **`restage` reads the window's private `win._channel` from the controller.** Expose it, for example as `win.channel`.

12. **Pre-existing failure, not this branch's.**
    `tests/test_tracking_film_side_views_fit_a_phone.py::test_the_detail_tab_with_side_views_ticked_is_no_wider_than_the_sheet[duo]`
    fails in the fast lane with `('duo', 374, {'least': 285, 'scroll': 0}, {'least': 340, 'scroll': 6}) assert 6 <= 0`.
    - It fails the same way alone on HEAD.
    - It fails the same way on HEAD with L10's line removed.
    - It fails the same way on origin/main 625a758f3.
    - The CI font (DejaVu) is in force, per scripts/test.sh.

## Inputs I tried myself (all fine)

I used throwaway probe tests and deleted them afterwards.

- **Stage change, then the LUT.** I changed the Stage and compared the window's lut and clim with a fresh open. Both gave
  (2.0, 30.0) on raw, against (0, 100) when opened on corrected. So the LUT follows the Stage.
- **Stage change while hidden.** I hid the window and changed the Stage: nothing was read during 1 s. When I showed it again,
  it re-read.
- **Stage change on the fallback page.** I gave a failing verdict and changed the Stage. The window stayed on the fallback page,
  nothing was read, the title was unchanged, and nothing was raised.

## Threading and lifecycle (checked)

- **L7.** The focus is read on the GUI thread in `read_landed` and `prepared_landed`, after the stale-target check. The rebuild
  runs `build_meshes` through `_run`, on a worker. The test asserts the worker threads, and the inline-call mutation (L7c below)
  fails it.
- **L7 rebuild rule.** The rebuild reuses `vc.build_meshes` with the prepare's own budget. That is the same call `collect.prepare`
  makes, so it is not duplicated. The image is not shrunk a second time: the test asserts `len(prepares) == 1`.
- **Closing during a rebuild.** `closeEvent` sets `src` to None, so a late result returns before it touches the window.
- **L8's timer** is a child of the window and is stopped in hideEvent, which also runs on close. The window is
  WA_DeleteOnClose. test_a_closed_shell_is_freed.py passes with the new `on_stage` argument.
- **Stage reading** happens on the GUI thread, but only `stack_source` (which decodes nothing) and the existing
  `included_ids`. The read and the prepare stay on workers. No volume-sized work runs on the UI thread.

## Mutations

Each mutation was made in a worktree of f1a53c52f and run through gate.sh with `ALLWELL_TEST_WORKERS=1`.

| Item | Mutation | Result |
|---|---|---|
| L6a | drop `win.forget_view()` in `open_view` | caught: test_only_opening_a_field_resets_the_angle, "opening the field again resets the view" |
| L6b | `keep_angle=True` always | caught: same test, "the first picture of an opened field" |
| L6 GL | the canvas ignores `keep_angle` | caught by the GL lane: test_the_real_camera_keeps_the_angle_through_a_new_read_and_resets_on_an_open (_view_3d_gl_child.py:191) |
| L7a | prepare with `src.focused` | caught: `[1, 2] == [2]`, "built once, around the cell focused by then" |
| L7b | never rebuild | caught: "never happened: they are built again around cell 2" |
| L7c | rebuild inline on the GUI thread | caught: "the picture ordered around cell 1 is not shown" |
| L7d | the rebuild's callback compares with the old centre | caught: `(2,) == (1,)` |
| L8a | the timer is never started | caught: 3 tests |
| L8b | `restage` drops the channel note | caught: test_a_stage_change_keeps_the_note… |
| L8c | the timer is not stopped on hide | caught: `assert not True` (isActive) |
| L8d | `target()` does not record the Stage | caught: re-reads with no Stage change |
| L8e | `restage` uses the page's channel | **SURVIVED** (51 passed); finding 1 |
| L9 | drop the both-unknown branch | caught: 2 parametrised cases of test_view_3d_compute.py |
| L10 | drop `_update_open_button()` in `_on_phone` | caught: test_a_switch_of_layout_alone_withdraws_and_offers_the_3d_button (`_offered` stayed True) |
| L11 | the window's `_focus_changed` recolours `None` | caught: test_view_3d_app.py, `[None] == [2]` |

## Runs

All runs are at f1a53c52f.

- **`ruff check .`**: clean.
- **Guard family as a set, with the view_3d tests and the files the diff touched: 309 passed.**
  - The guard family: optional_returns_declared, no_unbound_names, no_silent_except, safe_helpers_used_right,
    architecture_contracts, layering, guardrails, complexity_ratchet, monolith_budgets, stale_app_attrs, doc_version_sync,
    ctx_app_burndown, pixel_constants_only_move_down and deferred_imports.
  - The ratchets the review brief adds: hand_built_inputs_only_move_down, hardcoded_tokens and manual_render.
  - The view_3d tests: compute, follow, probe, profile, window and window_reads.
  - The touched files: tracking_show_track, a_closed_shell_is_freed and a_spec_page_fits_once_its_row_is_pressed.
- **`tests/test_view_3d_app.py -m ""`**: 1 passed in 9.7 s. It took the no-GL fallback path, then the recording canvas.
- **GL lane.** Command: `PYTHONPATH=<my scratch>/glpath ALLWELL_GL_REQUIRED=1 ALLWELL_FULL_LANE=1 scripts/test.sh --gl`. vispy
  0.17.0, PyOpenGL 4.0.0, freetype-py and hsluv were installed into my own scratch directory. Result: 7 passed, 2 skipped,
  93 s.
- **The branch's own fast lane**, with no file arguments and one worker: 1079 of 1728 files reached; 1 failed, 13,142 passed,
  28 skipped, in 49 min 44 s. The one failure is pre-existing (finding 12).
- **The slow lane on GitHub.** test_view_3d_app.py uses `viewer_app`, so conftest auto-marks it slow. scripts/test_slow.sh
  finds its files by `-m slow --collect-only`, so it is dealt to a slow-lane shard. In CI there is no vispy and the QPA is
  offscreen, so it takes the fallback path there.

## New user-visible strings

- `Pixel size and Z spacing unknown: planes drawn ×N` (L9).

## Blocking findings

1. The L8 Stage tests use only the page's channel: `restage` reading the page's channel instead of the window's own survives
   every test, and under that mutation the combo says MCHERRY while the picture and title are GFP. Add a two-channel Stage-change
   test and show it fails under the mutation.
