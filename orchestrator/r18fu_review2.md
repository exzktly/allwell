# Second review of the R18 follow-ups fix round, f1a53c52f..f1d45162e (origin/claude/r18-followups)

Reviewed in /home/user/allwell/.claude/worktrees/r18furev, detached at f1d45162e and left clean. Mutations and an instrumented
FlowLayout probe ran in two scratch worktrees of the same commit, both removed afterwards. Nothing was committed or pushed.

## The findings of the first review

| # | Finding | Fixed? | Mutation I made, and the test that caught it |
|---|---|---|---|
| 1 | Stage change reads the page's channel | yes | `restage` → `set_channel(ctx, str(ctx.state.channel.active_image_channel))`: test_view_3d_follow.py fails twice (`mCherry's raw planes: [0..4] == [100..104]`, and the follow-once test); test_view_3d_app.py `-m ""` fails (`'dapi' == 'gfp'` on `win.channel == win.src.channel == other`) |
| 2 | App test asserts neither L6 nor L8 | yes | Same mutation, caught by test_view_3d_app.py (above). The test now covers a channel picked in the window, the Stage change, `keep_angle` True, True, then False on an open |
| 3 | FOLLOW_MS duplicated | yes, `review/core/page_follow.py` (`follow_timer`, `FOLLOW_MS`), used by both views | the inspector card builds its own 500 ms QTimer: test_cell_inspector_app.py::test_the_card_stops_comparing… fails (`500 == 400`). The 3-D window builds its own 500 ms QTimer: test_view_3d_follow.py::test_nothing_is_read_again… fails (`500 == 400`) |
| 4 | `_follow_stage` writing `_stage` is unguarded | yes | drop the `self._stage = …` line: test_a_stage_change_with_nothing_to_draw…_is_followed_once fails (`['raw', 'raw', …] == ['raw']`). The once-per-tick re-read loop no longer exists |
| 8 | Side views and the 3-D view disagree | yes: one rule, `side_views.unknown_scale_head`; `SideInputs.um_per_px` and `stretch_lines(plan, um_per_px)` | the mutation pass is in the table after this one: every caller was mutated and every mutation was caught |
| 9 | README wording | yes (README 10149–10150) | — |
| 10 | GL lane size in the docs | yes (CLAUDE.md:115, the timing row, and the `GL_FILES` reason) | — |
| 11 | `win._channel` read from the controller | yes, `View3dWindow.channel` | — |
| 12 | Film duo test failing | fixed (043b2cf53): ElidedLabel caption + FlowLayout clamp | clamp off: fails `('duo', 339, 333) assert 339 < 334` (the new right-edge assertion). ElidedLabel → plain QLabel: fails `assert 6 <= 0` (the scroll). The file passes at HEAD in DejaVu |

**Finding 8: one mutation per caller.** Each mutation hands `None` instead of the pixel size.

| Caller | Mutation | Test that failed |
|---|---|---|
| cell_inspector/renderer.py | `um_per_px=None` | test_cell_inspector_app.py::test_an_unevenly_cut_volume_has_no_true_scale_and_says_so, an existing test, which is the only inspector test for the pixel-known case |
| review_image/_side_views_page.py | `None` | test_side_views_page.py::test_a_dataset_with_no_recorded_z_step… (now anchored with `^`) |
| playground/_side_views.py | `None` | the new test_a_dataset_with_a_pixel_size_and_no_z_step… |
| tracking/_film_side_view.py | `None` | the new film test (`None == 0.75`) |
| batch_export/side_views_panel.py, figure argument | `None` | the new test_a_run_with_a_pixel_size_and_no_z_step_notes_only_the_spacing |
| batch_export/side_views_panel.py, CSV note | `None` | the same test |
| cell_browser/_tiles_load.py | `None` | the new gallery test |
| side_views_figure.corner_text | `None` | test_side_views_page.py |
| side_views_figure._draw_text, the phone branch | `None` | test_side_views_figure_text.py::test_a_sentence_that_fits_is_left_on_one_line |
| tiles_compute.side_view_rgb | `None` | test_cell_browser_tiles_compute.py::test_side_view_without_a_recorded_scale_says_so |

So all six SideInputs callers and the tile path are pinned, and each of these failures was an AssertionError naming the wrong head.

## Second-order checks

**FlowLayout clamp (widgets/flow_layout.py:406–410).**

- **The hosts.** I enumerated every FlowLayout in the tree: 24 modules.
  - analyze/nanowell_preview.
  - datasets/job_queue/recipes_view and datasets/subset/view (×4).
  - cell_gating tab and optimizer, variables/plate_view, cell_browser/tiles_view, image_table/builder_view.
  - nanowell tab and window, qc, saved_cells.
  - tracking _film_side_view, viewer_view (×6) and editor_inspector_view (×2).
  - widgets/button_row, control_band, plate_progress.
  - The rest only mention FlowLayout in prose (checkbox_fit, footer_scroll_area, inspector, phone_shell).
- **What can change.** The clamp changes only an item whose preferred width is above the line while its minimum is below it.
  Fixed-policy widgets have minimum = hint, so they are untouched.
- **How I measured it.** I patched the layout in a scratch worktree to log every case where the clamp changed a placed width:
  the widget, hint, minimum, line, height-for-width and parent chain. Then I ran six every-page cases with `-m ""`, heavy gate:
  mini-desk, mini-phone-upright, stacks-desk, images-phone-duo-upright, nanowell-phone-upright and tracked-phone-duo-upright.
  - **Result: 24 passed in 523 s.** The every-page tour's fit, overlap and double-caret checks were all green at HEAD.
  - **The clamp fired on two items only.** Both are `ControlBandGroup`s in a band's scope zone:
    - "Threshold": hint 156, min 100, on a 142 line;
    - "Image | Raw | Corrected": hint 221, min 191, on a 203 line.
  - **The effect.** Each is now given the line, never below its minimum. Before, it ran 14 px and 18 px past the band's edge.
    That is an improvement, and no host regressed. No item with height-for-width ever hit the clamp.
- **Unit tests.** test_flow_layout.py and test_flow_layout_visibility.py pass. The fast lane, all hosts' tests included, was
  measured green by the caller at this commit.
- **Fonts.** The tour ran in this container's Inter, and the film duo test ran in DejaVu.

**User-visible wording.** "Pixel size and Z spacing unknown: planes drawn ×N" now appears in several places:

- the Segmentation strips, the Playground, the film, Batch Export (figure and CSV `note`), the cell browser's side tiles and the
  cell inspector, whenever neither size is recorded;
- always, in the Playground, for a loose file with no Z step, because a loose file passes `um_px=None` by design
  (`_side_views.py:405`).

A loose file with a step still says "Pixel size unknown", as before. A dataset with a pixel size and no step still says
"Z spacing unknown", and every caller has a test for that now. The README (9232, 9967, 10141, 10567) and ARCHITECTURE were
updated. This user has pre-approved wording.

**The six callers.** I checked them by reading, and by the mutations above.

- All of them compute `aspect = sv.plane_aspect(um_px, um_plane)` from the same pair they pass as `um_per_px`. So the
  `or SPACING_UNKNOWN` fallback in `stretch_lines`, for "not known while both are recorded", is unreachable today.
- `SideInputs.um_per_px` has no default, so a caller that forgot it would raise. Every construction in review/ and tests/
  passes it.
- No stale references remain: nothing names `vc.PIXEL_UNKNOWN`, `vc.BOTH_UNKNOWN`, `window_view.FOLLOW_MS` or
  `inspector_view.FOLLOW_MS`.
- `volume_compute.known` is now an alias of `sv.recorded`, which settles the duplication.

**Timers.**

- `follow_timer(owner, compare)` is a child of its owner, connected to a bound method of that owner. It is started in
  `showEvent` and stopped in `hideEvent`, in both the 3-D window and the inspector card. A close goes through hide, and the
  window is WA_DeleteOnClose.
- The one real leak, a re-read every 400 ms when the window's channel has no stack, is fixed and pinned: finding 4 and its
  mutation.
- I traced the fallback page (verdict not ok): it follows once, and nothing is loaded. A window whose `frame` is None
  returns at once.
- I found no other timer that runs while hidden or outlives its owner.

## Non-blocking findings

1. **The clamp narrows an item with height-for-width but keeps its one-line height.**
   - **What happens.** widgets/flow_layout.py:409 sets only the width. An item whose height depends on its width keeps its
     `sizeHint().height()`, and the flow's own `heightForWidth` under-reports to match. Such items are a word-wrapped QLabel,
     a WrapCheckBox, a ButtonRow or a nested flow.
   - **Measured.** A word-wrapped QLabel, hint 302 and min 53, on a 200 px line:
     - at f1a53c52f it is placed 302×45 (overflowing to the right);
     - at HEAD it is placed 200×45 but needs 75, so its bottom lines are clipped and the flow reports 45.
   - **Reach.** No host reached it in the six-case tour, so this is latent, not a regression I can show in the app.
   - **Fix.** When it clamps and `item.hasHeightForWidth()`, set the height to `item.heightForWidth(width)`. Add that case to
     tests/test_flow_layout.py.
2. **The clamp has no unit test of its own.** Only the film duo test notices it removed: test_flow_layout.py stays green
   under `if False:`. A widget-level test of the shared rule belongs in tests/test_flow_layout.py: an item with min < line <
   hint is placed at the line's width and inside the rect.
3. **A stale module docstring.** review/features/image_browser/playground/_side_views.py:28–30 still says a loose file's
   strips print `Z spacing unknown`. They now print `Pixel size and Z spacing unknown`, and ARCHITECTURE:19679 and README:9967
   were updated. This is the same class as CLAUDE.md §7.3 #6.
4. **An inspector-specific test is missing.** No test is written for the inspector's pixel-known, step-unknown case. The
   mutation is caught only incidentally, by the uneven-cut test, which asserts `Z spacing unknown` for a reason of its own
   (an uneven cut). A test like the ones the other five callers got would pin it on purpose.
5. **The fallback is unreachable and contradicts itself if ever reached.**
   - `stretch_lines`'s `or SPACING_UNKNOWN` cannot be reached from any caller, which is fine.
   - Were it reached with a recorded step, it would print "Z spacing unknown" over "true: X µm per plane". The same holds for
     a `um_per_plane` of `0.0`, which is "not recorded" but not None.
   - Before this round that printed "Pixel size unknown"; the edge case predates the round.
6. **The elided film caption on a phone.** On the unfolded Duo in DejaVu the "Side views show" caption is cut with an
   ellipsis. Its whole text is only in a tooltip, which a touch screen does not show. The inspector rows set the precedent,
   so this is noted only.
7. **Carried over from the first review, not in this round's scope, still open:**
   - #5: a Stage change re-reads even when the pixels cannot change;
   - #6: `fit_view` keeps the angle but resets zoom and pan, which is a question for the user;
   - #7: `_has_view` is not reset by `drop_dataset`.

## Runs (all at f1d45162e, through gate.sh, ALLWELL_TEST_WORKERS=1)

- **`ruff check .`**: clean.
- **The guard family and the ratchets, with the tests of everything the round touched: 544 passed, 0 failed (261 s).**
  - The guard family: optional_returns_declared, no_unbound_names, no_silent_except, safe_helpers_used_right,
    architecture_contracts, layering, guardrails, complexity_ratchet, monolith_budgets, stale_app_attrs, doc_version_sync and
    ctx_app_burndown.
  - The ratchets: deferred_imports, hand_built_inputs_only_move_down, pixel_constants_only_move_down, hardcoded_tokens and
    manual_render.
  - The view_3d tests: compute, follow, probe, profile, window and window_reads.
  - The side-views tests: side_views_compute, figure_text and page.
  - The touched features: batch_export_side_views_mode, cell_browser_tile_modes, cell_browser_tiles_compute,
    cell_inspector_app, zstack_playground_side_views and zstack_tracking_film_side_views.
  - The rest: tracking_film_side_views_fit_a_phone, the_page_tour_waits_for_side_views, flow_layout,
    flow_layout_visibility and tracking_show_track.
- **tests/test_view_3d_app.py with `-m ""`**: 1 passed (8.4 s). It fails under the finding-1 mutation.
- **tests/test_every_page_renders.py with `-m ""`**, six cases: 24 passed (523 s). These are mini-desk, mini-phone-upright,
  stacks-desk, images-phone-duo-upright, nanowell-phone-upright and tracked-phone-duo-upright, run with the logging patch in a
  scratch worktree; the patch changes no behaviour.
- **16 mutations, plus the app test under M1.** Every one was caught with an AssertionError.
- **The branch's whole fast lane: not re-run by me.** The caller measured 15,155 passed and 0 failed at this commit.

## New user-visible strings

- `Pixel size and Z spacing unknown: planes drawn ×N`. It is now on every side-views surface and in the Batch Export CSV's
  `note`. Before, only the 3-D view had it.

ACCEPT

Blocking findings: none.
