REJECT

R30 round 5 review (fresh reviewer). Worktree /home/user/allwell/.claude/worktrees/r30rev: origin/zstack/r30 5fec3f873 merged with origin/zstack/stage3 2c2b2f678, giving local commit 96586fcdc (not pushed). I judged R30's own diff only: the tree `git merge-tree --write-tree origin/zstack/stage3 a142c32de` (f1cbdd01f) against HEAD, which is 55 files and +4,446/-113 lines. R31's commits were set aside.

Two findings block the row: #1, a silent shortfall, and #2, a documented behaviour the app does not have. Both are small fixes. The rest do not block, but the next round should close them in the same pass (CLAUDE.md §6.2).

## Findings

1. **BLOCKING. A cell with no run row shows an empty "Values from the run" and never says the row is missing (CLAUDE.md §7, "degraded output must never be indistinguishable").**
   - Where: `review/features/cell_inspector/collect.py:28` (`row_of` returns `{}`), `inspector_compute.measurement_rows` (returns `[]`), and `renderer.py:240` (draws the `RUN_VALUES` heading regardless).
   - How it is reached: a cell that is in the label volume but not in the CSV. Examples are a cell made by a saved mask correction (`volume_mask.label_stack` applies corrections, but the CSV is the run's) and a cell whose timepoint is spelled differently from the table's (see #11).
   - Reproduced on the test fixture: `_open(world, FocusedCell("A01","F001","0",3))`. Cell 3 is in `_labels()` and not in `A01.csv`. The figure reads `… 'Values from the run', 'XY cut on plane 2, the centre of the mask drawn.', 'Brightness: …'`, with no rows under the heading and nothing on the card's message line. That card looks the same as one for a cell the run measured with no values.
   - Fix: when `data.row` is empty, put a sentence under the heading, for example "The run has no row for this cell (a cell added by a correction since the run, or not in the table)." Add a test that opens cell 3 through the real fixture and asserts that sentence.

2. **BLOCKING. The README and the card's docstring say a pick on the Scatter Plot shows that cell in the card. The Scatter popup replaces the card instead, after the card has started a full read of the new cell.**
   - Where: `_Docs/Markdowns/README_WellViewer.md:9262-9263` ("picking another cell on Segmentation, in the Cell Browser, on the Scatter Plot or on the track shows that cell") and `review/features/cell_inspector/inspector_view.py:4-6`.
   - What happens: `scatter/callbacks.on_scatter_click` calls `open_scatter_cell_viewer`. Its `viewer.show_cell` focuses the cell (`cell_viewer_view.py:315`), so the card's `_on_focus` starts a whole-field read with marching cubes. Then `show_detail(viewer)` takes the Detail tab.
   - Reproduced: open the card, then call `open_scatter_cell_viewer(ctx, "A01", "f", "2", 1)`. Afterwards `inspector.tabWidget("detail") is card` is False and `card.cell` is cell 2, so the read was spent on a hidden card.
   - Q203 says "focusing another cell anywhere shows that cell". This is a fork in the sense of §7.11 #5: either the doc is wrong or the behaviour is. Minimum fix: say in the README and the docstring that a Scatter point pick shows its popup in place of the card (the popup's *Inspect cell* brings the card back), and the same for the track viewer if it applies. Alternatively, keep the card when it holds the Detail tab and raise the question with the user. Either way, add a test through `open_scatter_cell_viewer` that pins the chosen behaviour.

3. **No test pins that opening a new dataset drops a read still in flight.**
   - Where: `inspector_view.py:286`, `self.st.request += 1` in `_on_dataset`.
   - Mutation D (replace the line with `pass`) left `test_cell_inspector_app.py` at 71 passed.
   - My probe shows the code is correct today: a gated `worker.load`, then `dataset_loaded`, then releasing the gate leaves `card.cell None`, figure empty. But nothing fails if the bump is removed, and the old dataset's picture would then land on the new dataset's card.
   - Fix: turn that probe into a test (the shape of `test_a_read_that_lands_after_another_cell_was_asked_for_is_dropped`, with `dataset_loaded.emit` in place of the second `show_cell`).

4. **No test pins `render_with_service`'s empty-picture branch.**
   - Where: `saved_plots/_render.py`, `if reason or not png:`.
   - Mutation I (change it to `if reason:`) left 86 tests passing (`test_cell_inspector_app.py` + `test_headless_report.py`). A service that returned `(b"", b"", "")` would put an empty image in the report instead of "the figure rendered no image".
   - Fix: a 3-line unit test with a stub service.

5. **Show in Scatter Plot while plots are held reports a reason that is not true.**
   - Where: `review/features/scatter/controller.py:720` (`if not plots_held(ctx): redraw…`).
   - What happens: during a load or a gating pass (`PlotState.held_for`) there is no redraw, so `paint_focus_ring` finds no point and the card and status line say "This cell is not plotted in Scatter: it is filtered out, or its well is not selected." When the hold lifts, the plot draws the ring (`_cell_rings.py:207`), so the sentence was false.
   - Fix: while held, return a sentence saying the plot is waiting for the load or gating, or defer the check until the hold is released.

6. **No Show in Scatter Plot test reaches the real Scatter page (§7.8, the stub agrees with the code).** All of them replace `redraw_scatter_orchestrate` with a stub that files points (`tests/test_cell_inspector_app.py:693`). So the real redraw, the lazy build of the Scatter sub-tab and `set_mode("cells")` never run under any test. Fix: one test through the real Scatter tab builder, slow lane if it needs the app.

7. **Save to Saved Plots and Show in Scatter Plot stay enabled when they can do nothing, and pressing them does nothing silently (§7.6).**
   - Where: `inspector_view.py:610` (`save_to_gallery`: `inputs() is None`, so it returns) and `:593`.
   - Input: press Save while "Reading the cell…" is shown, or on a cell that is gone. Nothing is filed and nothing is said.
   - Fix: disable both buttons while `_loaded` is None (`cell` is None for Scatter), or say why on the status line.

8. **A successful Show in Scatter Plot hides "Shown without the flat field: it could not be built."** At `inspector_view.py:607`, the `else` branch hides the message, so the card's line stops saying it although the picture is still uncorrected. The strips' corner still says it, so this is low severity. Fix: re-show `FLATFIELD_FAILED` when `self._loaded.data.note` is that note.

9. **The card reads cells nobody sees.** `_on_focus` (`:275`) reads on every focus change while the card is the Detail tab's widget, even when the inspector is closed or on another tab: a whole-field decode plus marching cubes per focus change (the decode cache is per page). Q208 says "follows … while shown". Fix: when the card is not visible, record the cell and read it on `showEvent`.

10. **After a step onto a track gap, a Stage, channel or window reload leaves the two lines disagreeing.** `reload()` sets `track_index` back to the cell's own index, but `_gap` is still set, so the stepper shows "Frame i" under "No cell at t …". Fix: clear `_gap` in `reload()`, or keep `track_index` on the gap.

11. **Minor: `domain/image_identity.cell_row_mask` compares the timepoint as raw text.** Its neighbour `normalize_tp` says it is "used by every site that compares timepoint identity", so "24h" against "24" misses and feeds #1. This behaviour was moved unchanged from Tracking's `track_of`. Consider `normalize_tp` on both sides. Cosmetic: three blank lines before the function and one after it.

12. **Notes, not findings.** The button reads "Show in Scatter Plot" because of the sentence-case guard (recorded for Q196). Docstrings in `tracking/editor_view.py:682,707` and `ui/theme.py:645` still call the tracking panel "cell inspector"; no user-visible string does.

## Mutations (each on 96586fcdc, file restored after; `git status` clean)

| | Mutation | Result |
|---|---|---|
| D | `_on_dataset` no request bump | **survived** (71 passed): #3 |
| A | `_back` lends with `fill=True` | killed: `test_inspect_cell_replaces_the_scatter_popup_and_back_puts_it_back` |
| I | `render_with_service` drops `or not png` | **survived** (86 passed): #4 |
| O | tile context menu without the `can_inspect` check | killed: `test_a_cell_browser_tile_offers_inspect_cell_on_a_right_click` |
| H | `inspect_on_right_click` accepts any button | killed: `test_a_right_click_on_a_nucleus_in_segmentation_opens_the_inspector_and_a_left_click_does_not` |
| E | `show_in_scatter` never lends the card again | killed: `test_after_show_in_scatter_the_card_is_on_the_new_pages_detail_tab_with_no_back` |
| Q | `_rewindow` does not record the window during a read | killed: `test_a_brightness_drag_while_the_cell_is_read_does_not_restart_the_read_and_it_lands_in_the_last_window` |
| R | band *Inspect cell* shown with no cell focused | killed: `test_inspect_cell_is_offered_for_the_focused_cell_of_a_whole_volume_and_opens_the_inspector_on_it` |
| S | `row_of` takes the table's first row | killed: `test_the_run_s_numbers_are_the_row_at_the_cell_s_own_timepoint` |

7 of 9 killed, 2 survived.

## Runs (all on 96586fcdc, the merged tree)

- `ALLWELL_TEST_WORKERS=1 gate.sh --heavy scripts/test.sh --basetemp=…/bt-1`, no file arguments. It ran the whole fast lane (the merge moves `pyproject.toml`): **21,904 passed, 46 skipped, 0 failed**, in 1:13:15.
- `scripts/test.sh tests/test_feature_removal.py tests/test_cell_inspector_phone.py -m ""`: **18 passed**.
- `ruff check .`: all checks passed (ruff 0.15.8).
- The guard family and the brief's ratchets ran inside the whole lane, all green.

## Checked and found sound

- Q167 (replace with Back, lent the way it came via `tabFilled`); Q168 (no surface area or sphericity; rows only from the run's columns); Q169 (`render_service_for` / `restore_service_for` with a roster of computed keys and reasons); Q190s / Q194 (`scatter.show_cell` focuses, switches an aggregate plot and says so, handles a non-numeric id); Q203 / Q204 (the deck leaves out records that draw their own; the report redraws); Q206 (user-visible strings renamed); Q207 (band button visible only with a whole volume and a focused cell, refreshed on focus and dataset load, hidden in a build without the feature); Q208 (400 ms poll only while visible, stopped on hide, a window change re-windows without a read and does not restart one in flight); Q209 (`_flat_field` uses `side_views.stack_gaussian_field`, and a refused range is said).
- Q210: Edit mode excludes before the right-click inspector is asked.
- No silent excepts; `swallow` used as a context manager; no hardcoded colours.
- Feature removability: 18 slow tests pass.
- `test_nothing_is_reachable_by_gesture_alone` has the tile's right-click on its roster with a reason.
- The `flatfield_for_strips(wait=True)` / `measured` survivor from round 4 is unreachable for the inspector: `_stack_gaussian_key` keys a volume by `"volume"`, not by `measured`.
- No duplication found: popup_channels, grey_with_outline, window_sentence, padded_box, scale_bar and cell_row_mask are each shared, each with one definition.
