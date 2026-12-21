# R17b — fresh review of zstack/r17b 03e747597 (diff from merge-base d9e9e4048)

**REJECT.** Two defects reach the user's picture on every use: the Tracking film's XY frame is garbled in side views (finding 1), and every Batch Export side-views file has the plot-style pass's grid lines and enlarged ticks over its images (finding 2). There are 13 findings in all, listed below.

## Findings

1. **BLOCKING. The film's XY frame is sheared and its colours are mangled whenever Side views are on, which is always.**
   - **Where:** `review/features/tracking/_film_side_view.py:49-52` (`rgb_of`), used at `:269`.
   - **The defect:** `_compose`/`_paint` return `QImage(rgb.data, w, h, 3*w, Format_RGB888).copy()` (`viewer_view.py:175`). `.copy()` pads each row to 4 bytes. `rgb_of` reads the buffer as if it were packed tight (`count=3*w*h`).
   - **Why it always happens:** the window side is always odd (`film_compute.window_side`: `2*ceil(..)+2*pad+1`), so `3*side` is never a multiple of 4. Row *r* is read *r* bytes late.
   - **The input that shows it:** any track. The film side-views fixture has side 49, `bytesPerLine` 148 against the 147 assumed. My probe found the array `rgb_of` returns differs from the image on both draws. A test pattern with a white column at x=30 comes back at 30, 34 and 44 in rows 0, 10 and 40.
   - **Seen on screen:** the page-tour shot `tracked-volume_desk_Tracking-Traces-Side-views.png` shows the tracked cell about 8 window pixels to the right of the crosshair, with red, green and blue fringes on every cell edge. The window is centred on that cell, so the cell should sit on the crosshair.
   - **Why no test noticed:** no test compares `inputs.rgb` with the film's own frame.
   - **Proposed fix:** have `_paint` hand back the numpy RGB it builds, or read the buffer with `bytesPerLine`: `np.frombuffer(bits, count=bpl*h).reshape(h, bpl)[:, :3*w].reshape(h, w, 3)`. Add a test that `viewer._sv.inputs.rgb` equals the frame the viewer paints with Side views off, at an odd side.

2. **Batch Export side-views files are restyled by the plot style pass: dashed grid lines over the strips, and tick labels enlarged.**
   - **Where:** `side_views_panel.py:224` calls `base_panel._save_figure`, which calls `save_export_figure(..., export_prefs=plot_style_of(ctx, "side_views"))`, which calls `apply_export_style_prefs`. `grid_show` defaults to True (`plot_style.py:1931`). The axes made by `draw_side_views` carry neither `_aw_image_panel` nor `_aw_no_grid`.
   - **What I measured:** after the save, the XZ and YZ axes have visible gridlines and the plane tick labels are 11.16 pt. `layout()` reserved its margin for the small font.
   - **The input that shows it:** any run. The saved PNG, `side_views_Drug_A_A01_001_00h00m.png` from the batch test fixture, shows dashed lines at planes 1, 3 and 5 across both strips.
   - **Proposed fix:** mark the three axes `_aw_image_panel = True` and `_aw_no_grid = True` in `draw_side_views` (or in the panel), and keep the tick size (the typography pass still runs on image panels). Alternatively, pass this mode an empty prefs overlay. Then assert on the saved figure: no visible gridline, and tick font size equal to `theme.PlotType.small`.

3. **Batch Export figures are drawn in the screen theme's tokens.**
   - **Where:** `draw_side_views` sets `fig.patch` to `Colors.plot_bg`. The corner and spines use `Colors.text_secondary` and the screen spine ink.
   - **What I measured:** facecolor (0.075, 0.102, 0.141), text `#98A2B3`.
   - **Effect:** savefig puts these on the publication white background (`plot_bg=CPub.bg`), so an exported file carries screen-dark chrome on publication white.
   - **Proposed fix:** draw the export under the publication tokens, as the other modes' figures are (`CPub`).

4. **Batch Export contrast is chosen per field, is not the page's, and is recorded nowhere.**
   - **Where:** `side_views_panel.py:258-260`.
   - **The defect:** `lo, hi = percentile(stack, 1, 99.8)` is computed separately for each field, with a white tint. The channel's Brightness and tint, which the Segmentation page's figure uses, are ignored. Figures of two wells are therefore not comparable in brightness, and neither the figure nor the CSV records the window.
   - **Proposed fix:** use the channel's display range and tint as the Segmentation page does, or one window for the whole run, and add `lut_lo` and `lut_hi` columns to the CSV. This is a §7.11 control-inheritance question, so put it to the user if it is not obvious.

5. **`StackReader.clear()` does not stop the read under way. After a clear, asking again for the same key starts a second, parallel job, and the old one is never superseded.**
   - **Where:** `review/core/side_views_load.py:69-71` (`superseded` compares only the key), `:77-84` (`clear` sets `running = None`), `:86-100`.
   - **What I measured:** a script ran `get(K)`, then `clear()`, then `get(K)` again. Peak concurrency was **2**. The cleared job ran to completion.
   - **Effect in the app:** on the Playground, unticking and reticking Side views during a Sliding-disk correction (about 35 s at 11 x 2048²) runs two full corrections at once. That doubles about 185 MB of float32 and the CPU, and breaks the docstring's "at most one read under way". The same holds for the film's `forget()` followed by a redraw of the same frame.
   - **Proposed fix:** carry the generation into the job's check (`superseded(key)` becomes `key != wanted or gen != self.generation`). Keep the cleared job counted as running, so a new start queues behind it until it lands. Test: clear and re-request the same key; assert one job at a time and that the old job returns SUPERSEDED.

6. **"Only the newest is kept" is untested.**
   - **Where:** `side_views_load.py:117` (`if result is SUPERSEDED or not wanted:`).
   - **Mutation:** changed to `if result is SUPERSEDED:`. It survived all 55 tests in `test_side_views_stack_reader.py`, `test_zstack_tracking_film_side_views.py` and `test_side_views_page.py`.
   - **Effect:** a stale key is held, and `StackReader.data` then reports it. `_volume_included` (`review_image/_side_views_page.py:412`) keys on `data[0]`.
   - **Proposed fix:** assert `list(reader.held)` after the burst in `test_a_burst_of_requests_starts_the_first_and_the_last_and_only_the_last_lands`.

7. **A run where every group is skipped writes no CSV, although the module docstring and a test name say one-plane fields are "still listed".**
   - **Where:** `side_views_panel.py:21-25`; `tests/test_batch_export_side_views_mode.py:290`.
   - **The defect:** `base_panel._run_batch_jobs` discards the staging when `len(skipped) == len(jobs)`, so the CSV that holds the `one plane: no side view` rows is thrown away. The test never reads the CSV.
   - **Proposed fix:** either say so in the docstring, the README and the test name, or commit the CSV alone in that case. That is a runner rule, so it is the user's or the orchestrator's call.

8. **A loose file, or a dataset, that records its Z step but no pixel size contradicts itself on the figure and in the CSV.**
   - **Where:** `review/domain/side_views.py:186-191`.
   - **The defect:** the figure prints `Z spacing unknown: planes drawn ×N` and then `true: 2.0 µm per plane`. In Batch Export the CSV writes `um_per_plane = 2.0` and, in the same row, the note `Z spacing unknown: planes drawn` (`side_views_panel.py:275`, `SPACING_UNKNOWN.rstrip("× ")`). That note is also a sentence fragment.
   - **Wording:** it is pre-approved (Q200), but the meaning is wrong: it is the pixel size that is unknown.
   - **Proposed fix:** when `um_per_plane` is known and `aspect` is not, use a "pixel size unknown" head. Write the CSV note in words of its own rather than a trimmed constant.

9. **Batch Export draws a crosshair (the XY cross, the accent lines on both strips) and the readout `x 32 · y 32` in a figure whose strips are a maximum over the whole field.**
   - **The defect:** no cut exists there, so the lines suggest one. The README documents it ("The crosshair is the field's centre"), so this is low.
   - **Proposed fix:** a `SideInputs` flag that leaves out the cross and the readout in MAX-over-whole-field.

10. **The page-tour stop does not wait for the strips.**
    - **Where:** `tests/_page_tour.py:_side_views`.
    - **The defect:** after `box.click()` it pumps a fixed `pump(qapp, 20, 600)` and does not wait for the read off the GUI thread. The stop can measure the `Reading the stack…` placeholder rather than the strips.
    - **Proposed fix:** a bounded wait until the surface's drawn inputs have `cuts`, or until a message other than READING is shown.

11. **Pan drift on the Playground.**
    - **Where:** `playground/_side_views.py:500` stores `side_centre` unclamped. `visible_region` clamps only the region it draws.
    - **The input that shows it:** zoom 2, drag past the image's edge, then drag back. Nothing moves until the stored centre comes back inside the image, and a drag made at zoom 1 moves the centre invisibly, so the next zoom jumps.
    - **Proposed fix:** clamp the stored centre to `[w/zoom/2, w - w/zoom/2]`, and the same for y.

12. **The Playground's raw-strips note gives a false reason.** When a reference field is still being built, the strips print `Strips show the raw planes: this run kept no corrected stack.`, which is not the reason. Q201 chose the shared note, so this is recorded as an observation only: no change asked without the user.

13. **Batch Export pumps `processEvents` per field on the GUI thread, so a dataset or channel change mid-run reaches `_figure_of`, which reads `ctx` live.** This is tracked as H21 and is R17b's own decision. Recorded so the H21 row also names it.

## Duplication

None found. `pixel_text` was extracted to the controller, and the tick rule is shared (`plane_ticks`). The one helper of its kind, `rgb_of`, is the defect in finding 1: no other module converts a QImage to an array.

## Mutations

| Edit | Result |
|---|---|
| `plan_stretch` factor forced to 1 (the spec's Break it) | 2 failed: the Playground and Batch Export stretch tests |
| The film reads `frames[0]` (the spec's Break it) | 3 failed: follows the cell, one read per step, scrub |
| Batch Export `page = None` | 1 failed, `AssertionError: assert (None == 3)` |
| Playground per-plane correction removed | 5 failed |
| StackReader keeps results nobody wants | **survived** (finding 6) |
| Film `rgb_of` | no edit needed: the shipped code is wrong, and no test notices (finding 1) |

## Runs, at 03e747597

- **Fast lane:** `scripts/test.sh` with no file arguments, `ALLWELL_TEST_WORKERS=1`, through gate.sh `--heavy`. **21,732 passed, 2 failed, 46 skipped** in 1 h 11 min. The two failures are both known and not R17b's: `test_idle_memory::test_a_release_empties_every_dataset_cache_and_counts_what_it_freed` and `test_a_double_click_leaves_no_button_down::test_a_window_shown_after_a_double_click_still_sees_the_pointer_arrive`. The lane includes the guard family, the ratchets and the UI tests.
- **Every-page render:** `scripts/test.sh tests/test_every_page_renders.py -m "" -k "stacks-desk] or stacks-phone-upright] or tracked-volume-desk] or tracked-volume-phone-upright]"`. **16 passed** in 6 min 37 s. It passes despite finding 1, because the tour measures layout, not pixels.
- **`ruff check .`:** clean.
