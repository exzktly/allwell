# R17b — Side views on the Playground, the Tracking film and Batch Export (stage 3, second slice of R17)

Spec sources: tracker row R17 and §8a Q161, Q162, Q164 (`_Docs/Markdowns/Z_STACK_TRACKER.md`, rows at lines 1258 and
1684-1687 at `1cbc00c69`); the design review /tmp/claude-0/s/965629431244/scratchpad/ux3d_report.md (§2 Option A
"Where"/"Links", Option B, mock-up 1 and its phone variant); R17a's brief /tmp/claude-0/s/965629431244/scratchpad/r17a_brief.md.
The tracker has no R17b row yet: add one (split from R17, like R7/R7b) in the first commit, and close R17 only when both
slices are `done`.

**Depends on R17a merged.** Do not start until R17a is on the branch you build on. Everything below names R17a's pieces as
they stood in its worktree (`.claude/worktrees/r17a`, branch `zstack/r17a`, **uncommitted** at the time of writing, on top of
`1cbc00c69`). Re-read them on the merged tree before writing a line: names may have moved (CLAUDE.md §7.2, never state an
uncommitted tree as fact; §6.1, each finding is a hypothesis about the tree as it stood).

## 0. What R17a provides, and what you must reuse rather than duplicate

| Piece (R17a WIP) | What it is | R17b use |
|---|---|---|
| `review/domain/side_views.py` | Qt-free, matplotlib-free: `Region`, `visible_region`, `clamp_point`, `SideCuts`, `side_cuts(stack, x, y, region, mode, labels)`, `cell_centre`, `boundaries`, `MIN_STRIP_PX = 96`, `z_stretch`, `plane_aspect`, `StretchPlan`, `plan_stretch`, `stretch_lines`, `status_line`, `readout`, the strings `MODES`, `SPACING_UNKNOWN`, `TRUE_SCALE`, `PHONE_NOTE` | All three surfaces call these. **No second stretch rule, no second cut, no second copy of any of the strings.** |
| `review/features/image_browser/review_image/_side_views_figure.py` | Pure matplotlib: `SideInputs`, `layout`, `draw_side_views(fig, inp, region)`, `corner_text` | The one figure. **Must move first** (step 1). |
| `review/features/image_browser/review_image/collect.py::tint_rgb` | The Tint rule shared by image and strips | Moves with the figure (step 1). |
| `review/data/frame_load.py::field_stack(ref, convert=None)` | The one reader of a member's every plane (decode door, page by page) | The intensity stack on every surface. |
| `review/data/volume_mask.py::label_stack(ctx, mask_ref, well, fov, tp)` | The label volume with saved corrections applied | Outlines in the strips. |
| `review/data/dataset_dims.py::dataset_scale(ctx)`, `stated_pixel_size_um(z_block, record)` | `(um_per_px, um_per_plane)` from the run then the acquisition record | The stretch's input everywhere. |
| `ReviewImageState.side_*` fields (`review_image/state.py`) | Segmentation's own session state | **Not** reused: each surface has its own typed state (below). |

**Step 1 — move the figure to where three features can reach it.** `_side_views_figure.py` sits inside `review_image/`
and imports `review_image.collect.tint_rgb`. Tracking and Batch Export are separate removable features
(`profiles/full.toml` `[[feature]] Tracking`, `Batch Export`); `test_architecture_contracts.py::test_no_module_scope_imports_of_removable_features`
forbids them importing `review.features.image_browser` at module scope, and a lazy import would make Tracking depend on a
sibling feature's private module. The precedent is `review/core/frame_render.py` (the Playground's RGB build lives in
`core` "because anything a second pane could want to reuse has to live in core", `playground/renderer.py` docstring).
So, in its own commit with no behaviour change:

- `review/features/image_browser/review_image/_side_views_figure.py` → `review/core/side_views_figure.py` (no leading
  underscore: it is the shared module now). `git mv`, then fix importers.
- `tint_rgb` → `review/core/frame_render.py`, beside `build_frame_rgb`; `review_image/renderer.py` and the figure import it
  from there; delete it from `review_image/collect.py`.
- Run `scripts/rename_sweep_check.sh _side_views_figure side_views_figure review_image` and fix every doc sentence it
  finds (CLAUDE.md §7.5 #6). Run `test_a_module_lives_at_its_widest_use.py`, `test_architecture_contracts.py`,
  `test_layering.py`, `test_first_party_imports_resolve.py`.

If R17a also put the stack read (worker), the crosshair-follow logic or the click-to-pixel mapping in `review_image/`,
extract the parts the film and the Playground need in the same commit: a Qt-free mapping into `review/domain/side_views.py`,
a QThread/`core.worker_bridge.run_off_thread` reader into `review/core/side_views_load.py` (one reader, keyed by
`(well, fov, tp, channel, stage, mask_signature)`: every input that makes the stack different, §7.7 #3). Measure member
identity before sharing anything that "looks alike" (CLAUDE.md §7.5 #9).

## 1. The Playground

Files (each verified to exist at `1cbc00c69`):
- `review/features/image_browser/playground/tab_view.py` (`build_playground_tab`, the image tool row)
- `review/features/image_browser/playground/state.py` (`PlaygroundState`: `base_rgb`, `zoom`, `pan_x`, `pan_y`, `z_frame`)
- `review/features/image_browser/playground/renderer.py` (`render_playground_display`: today a **QLabel pixmap blit**, not matplotlib)
- `review/features/image_browser/playground/zbar_view.py` (`PlaygroundZ`, `dataset_z`, `loose_z`, `sync_z`, the shared Z bar)
- `review/features/image_browser/playground/controller.py` (`_resolve_frame`, `_dataset_pixel_size_um` — R17a already
  routed it through `dataset_dims.stated_pixel_size_um`)
- `review/features/image_browser/playground/controls.py` (the page's ControlSpecs; `tests/test_playground_controls_are_specs.py` holds that its controls are specs)

Build:
1. A checkable **Side views** control and a **Side views show** choice in the Playground's tool row, as `ControlSpec`s in
   `playground/controls.py` (kind `CHECKBOX`/`SWITCH` and `CHOICE` per R17a's choice on Segmentation — use the **same kinds
   and labels**, read from `side_views.MODES`). State on `PlaygroundState` (`side_views`, `side_mode`, `side_x`, `side_y`,
   `side_follow`), session-only, reset in its dataset-clear path.
2. When on, the image area shows `core.side_views_figure.draw_side_views` in a canvas built with `widgets.canvas.make_canvas`
   (CLAUDE.md §3: a plot canvas is built with `make_canvas` so the phone shell reads its declaration). The XY panel is the
   Playground's own composed frame (`PlaygroundState.base_rgb`, which already carries the live-tuning outlines), cropped to
   the region the zoom/pan shows (`side_views.visible_region`). When off, today's blit is unchanged — test it.
3. The stack: a **dataset** frame reads the raw member (`PlaygroundZ.ref`, the Playground corrects live from raw) through
   `frame_load.field_stack`, off the GUI thread. A **loose file** (`PlaygroundZ.loose`) has no run and usually no recorded
   scale: if neither the file nor a record states one, the figure prints `side_views.SPACING_UNKNOWN`
   (never true scale by default, CLAUDE.md §7 design rule). Find out what `pipeline.zstack`/`tifffile` metadata the loose
   path already reads before deciding; if none, say so in your report.
4. **Outlines in the strips.** The Playground's live segmentation is 2-D (it segments the shown plane). The strips show: (a)
   the pipeline's 3-D label volume when the dataset is a whole-volume run (`volume_mask.label_stack`), in the outline ink;
   (b) nothing for the live result, and the corner says why — a 2-D tuning result has no side view. This is a **decision for
   the user** (string S-P3 below); do not invent an XZ outline from one plane.
5. Status line: reuse `side_views.status_line` for the first sentence; the Playground's tuning line
   (`zbar_view.tuning_line`, "Tuning on plane 6 of 11; the run measured on …") stays after it — check the order with the
   user's approved R17a wording and do not drop either.
6. Phone: XZ only, `side_views.PHONE_NOTE` in the Controls sheet, the same mechanism R17a used on Segmentation (it declared
   a custom form through `widgets.form_registry.register(widget, apply)` that sets `side_phone`). Reuse that apply function
   if R17a made it shared; otherwise make it shared in step 1, never a second copy. No `phone_layout` read in this package
   outside a `*_phone.py`/`phone_view.py` (`tests/test_phone_mode_stays_in_views.py`).
7. Clicking the image moves the crosshair (the click → image-pixel mapping already exists for the hover tooltip:
   `win._playground_disp`); the `,` `.` keys step the Z bar as today.

## 2. The Tracking film (Q162: phase 1)

The "film" is `TrackViewer` (`review/features/tracking/viewer_view.py`, in the inspector's Detail tab, ARCHITECTURE §6.2m
"The track viewer", line 19558): one square window per frame centred on the tracked cell (`film_compute.window_side`,
`centred_crop`), a filmstrip, and its own Z bar for whole-volume runs (`Z_BAR_KEY = "_tr_viewer_z_bar"`, line 90). It paints
with `QPainter`/pixmaps, not matplotlib. Files:
- `review/features/tracking/viewer_view.py` (`TrackViewer`, `FRAME_PX = 300`, `FRAME_MIN_PX = 240`, the scrub row, `z_bar()`)
- `review/features/tracking/_film_load.py` (`load_frames`, `Loaded`; the batch loader off the GUI thread)
- `review/features/tracking/film_compute.py` (Qt-free; `Frame.centre_rc`, `window_side`, `centred_crop`, `scale_bar`)
- `review/features/tracking/z_note_compute.py` (`TrackZ`, `track_z`, `follow_z_view`)
- `review/features/tracking/_viewer_phone.py` (the viewer's phone form)
- `review/features/tracking/state.py` (typed state; add the film's side-view fields here)

Build:
1. A **Side views** toggle in the viewer's scrub row (whole-volume runs only — the same condition that shows the film's Z
   bar, `viewer_view.py:1443`), and the same **Side views show** choice. One arrow on any menu button (§7.12).
2. The crosshair is **the tracked cell's centroid in that frame** (`Frame.centre_rc`), i.e. the window's centre: it moves
   with the cell as the scrubber steps (UX report Option A, "Links": "stepping a frame keeps the crosshair on the tracked
   cell's new centroid"). No click-to-move on the film in this slice (the window is centred on the cell by design,
   `film_compute` docstring "the cell stays still"). If the user wants a movable crosshair here, that is a question, not
   an assumption.
3. The strips cover the **window** (`Region` = the square crop), XZ under the frame and YZ to its right. Draw them with
   `core.side_views_figure` into an offscreen `Figure` rendered to a pixmap (the film is QPainter; do not convert the film
   to a matplotlib canvas). At `FRAME_PX = 300` over a typical 60-110 px window the true-scale strip is
   11 planes × ~3 × ~3 px ≈ 100 px, so the stretch is often ×1: the printed `Z at true scale` matters as much as `×N`.
4. **Load only the frame on show.** `field_stack` decodes every plane of the whole field (~92 MB a channel, ux report "Facts");
   the filmstrip has up to 48 frames. Read the stack for the scrubbed frame only, through the viewer's existing request-number
   scheme (`_film_load`: a result whose number is no longer the viewer's is dropped), cut the window's columns/rows, and
   cache the **cuts**, not the stacks, in the viewer's bounded LRU (`FRAME_CACHE_MAX`). Measure the step latency on the
   `tracked-volume` fixture (`tests/fixtures/tracked_dataset.build_tracked_dataset`) and put the number in the PR body.
5. The label cut comes from the field's label volume (`volume_mask.label_stack`); the tracked cell's cut is in the accent,
   2 px, every other cell in the outline ink (the film's own `SOLID/DASHED/FAINT` styles, `_film_load.py:30`, apply to the
   XY frame only — state that in ARCHITECTURE).
6. The dock is 360 px wide (`ui.theme.Metrics.dock_w`); a YZ strip beside a 300 px frame does not fit. Lay out the frame and
   strips together inside the dock's width (the frame shrinks to make room, never below `FRAME_MIN_PX`; under that, XZ only and
   the phone sentence). Phone (`_viewer_phone.py`): XZ only, with `side_views.PHONE_NOTE`.

## 3. Batch Export (Q164)

Batch Export exports a page's figure for many groups (`review/features/batch_export/`, ARCHITECTURE §5 "Batch Export
(`features/batch_export/`)", line 5812). Its modes are `_modes.MODES`, each named after a registry page
(`tests/test_batch_export_modes_are_called_what_plotting_calls_them.py`; *Nanowells* shows a non-Plotting page is allowed).
Files:
- `review/features/batch_export/_modes.py` (add `("side_views", "Segmentation", "side views", None)` → label
  `Segmentation (side views)` — **string for approval**)
- `review/features/batch_export/tab_view.py` (`_build_mode_panel`, a `_lazy` builder like `_build_nanowell_panel`)
- new `review/features/batch_export/side_views_panel.py`, modelled on `nanowell_panel.py` (it reaches the drawing through
  `core.side_views_figure`, so no `_lazy` proxy into a feature is needed)
- `review/features/batch_export/state.py` (a `SideViewOptions` dataclass beside `NanowellOptions`)
- `review/core/plot_orchestrator.py` (an `open_side_views_batch_export_shim` beside `open_nanowell_batch_export_shim`,
  line 338, and its entry in `tab_view.py`'s shim map at lines 203-217)
- `review/features/batch_export/service.py` (`save_export_figure`, staging, manifest — reuse, do not fork)

What a job is: **one figure per field (well × field × timepoint) of each export group's wells**, drawn by
`draw_side_views` with the whole field as the region. Questions the user must answer before the panel is built (do not
pick silently):
- **Q-B1** Where does the crosshair go in a batch? Recommendation: *Max over the shown region* by default (a whole-field cut
  through one row is arbitrary); *Cut* through the field's centre as the alternative.
- **Q-B2** Which plane's XY panel and plane line? Recommendation: the measured plane (`ZView.MEASURED`), named on the figure.
- **Q-B3** Whether the mode is offered for a 2-D dataset (recommendation: offered only when `dataset_dims.dataset_offers_z_bar`;
  otherwise not in the bar, like a profiled-out feature, but `_offered_modes` is computed per build, not per dataset —
  decide whether to recompute it on dataset load or to show the panel with a sentence).
A whole field at true scale is a ribbon (ux report: ~16 px for 2048 px × 11 planes), so the stretch is the norm here and the
printed `Z stretched ×N` is mandatory on every exported file. One CSV per run listing each figure's well, field, timepoint,
mode, crosshair, stretch factor and true spacing (Batch Export writes "one figure + CSV"; this is that CSV).

## 4. Tests (name the wrong implementation each one rules out, CLAUDE.md §7.8)

1. **Move is behaviour-free** — R17a's own side-view tests pass unchanged after step 1 (run them, name them in the report).
2. **Playground through the real builder** (`build_playground_tab`, through `tests._minimal_shell.build_page` as
   `tests/test_zstack_playground_bar.py` does): load a stack dataset, press **Side views**, click the image at a known pixel,
   press `.`; assert the XZ axes' image equals `stack[:, y, x0:x1]` of the fixture **built so cut and max differ** (a bright
   voxel off the crosshair row), and the corner text is `side_views.stretch_lines(...)` for the fixture's scale. Rules out:
   a strip drawn from the shown plane repeated (the 2-D frame stretched), and a mode choice connected to nothing.
3. **Playground off is unchanged**: with Side views off the blit path runs and `_playground_disp` is set exactly as before.
4. **Loose file with no scale** prints `SPACING_UNKNOWN`. Rules out: defaulting a loose file to true scale with aspect 1.
5. **Film follows the cell** (`tests/test_zstack_tracking_film.py`'s fixture and helpers `_focus`, `_shown`): step the scrubber
   two frames on a track whose cell **moves**; assert the crosshair readout and the YZ column are the new `Frame.centre_rc`.
   Rules out: a crosshair fixed at the first frame's position, and a crosshair at the window's pixel centre computed from a
   rounded `side` that differs from the centroid.
6. **Film reads one stack per step**: spy on `frame_load.field_stack`; stepping 5 frames calls it at most 5 times and opening
   the viewer calls it once. Rules out: decoding every filmstrip frame's stack.
7. **Film in the dock width**: at `dock_w` the frame plus YZ fit without horizontal scroll; at phone size YZ is absent and the
   sheet says `PHONE_NOTE` (through the real viewer, as `tests/test_zstack_tracking_phone.py` does).
8. **Batch Export through the real panel**: build the mode's panel through `tab_view._build_mode_panel(ctx, "side_views", host)`,
   run it on a two-well stack fixture into `tmp`, assert one file per field, each PNG non-empty and each CSV row's stretch equal
   to `plan_stretch` for that field. Rules out: a run that writes the files the dry-run promised but draws the same field twice.
9. Update `test_the_mode_bar_offers_these_names_in_this_order` (it lists the labels).
10. **Break it** (§7.7 #2): make `plan_stretch` return factor 1 in a worktree of HEAD and watch tests 2 and 8 fail on the text;
    make the film read `frames[0].centre_rc` and watch test 5 fail.
11. Page tour: `tests/_page_tour.py` has a `"<page> ▸ plane 2"` stop; add a `"<page> ▸ Side views"` stop for Playground (and
    Segmentation, if R17a did not) so `tests/test_every_page_renders.py` measures the strips on every screen (§7.10 #1). That
    file is slow-lane (`scripts/test.sh tests/test_every_page_renders.py -m ""`, ~87 min): run only the `stacks`, `cho` and
    `tracked-volume` cases with `-k`.

Run: the guard family (§2), `ruff check .`, the files above, `scripts/test.sh --ui` (UI files touched), and the CI-font
check for any text-fit assertion (CLAUDE.md §2, `FONTCONFIG_FILE` and `MATPLOTLIBRC`): the corner block is matplotlib text
and the Inter/DejaVu difference applies.

## 5. Docs
- `_Docs/Markdowns/README_WellViewer.md`: **#### Playground** (Side views, the tuning caveat for strips), **#### The track viewer**
  (Side views on the film), **### Batch export** (the new mode, its CSV, Q-B1..3 as answered), **## Using All-Well from a
  phone** (XZ only on all three).
- `_Docs/Markdowns/ARCHITECTURE.md`: §3's directory map and the paragraph on `core/frame_render.py` (the moved figure and
  `tint_rgb`), §5.2's Image Browser paragraph (line 3126), §6.2m "The track viewer" (line 19558), §5 "Batch Export" (line
  5812) and the Output row of the page table (line 3124, "in six modes" becomes seven — the count is prose; fix it), and
  §10.4 if a page-tour stop is added. Describe what is true now; no "new in" (`test_no_introduced_in_version_markers`).
- Tracker: the R17b row, updated in the same commit as each piece (§6.1 #2).

## 6. CLAUDE.md rules that bite here
§3 rule 1/3 and the removable-feature guards (why step 1 exists); §3 phone declarations (`make_canvas`, `form_registry`, no
`phone_layout` reads in views); §5 never block the UI thread (the stack read), queued signals from workers, theme tokens only;
§7 degraded output visible (unknown scale, a 2-D tuning result with no side view, a field whose stack did not decode: a named
placeholder in the strip, never an empty axis); §7.4 #1 assert at the boundary (the drawn image and text, not `SideCuts`);
§7.5 #6 rename sweep; §7.7 #3 cache keyed on everything that changes the stack; §7.10 #1/#3 (hidden surfaces get a tour stop;
no fixed widths in the film's layout); §7.11 (the film's and Playground's existing controls — Stage, channel, Tint, Brightness,
the film's one display range — apply to the strips the way they apply to the frame: enumerate them, honour each, and list any
you cannot as a question); §7.12 one arrow.

## 7. New user-visible strings — need the user's approval (none of these is approved yet)
R17a's approved strings (`Side views`, `Side views show`, `Cut through the crosshair`, `Max over the shown region`, the two
status sentences, `Z stretched ×N`, `true: … µm per plane`, `Z at true scale`, `Z spacing unknown: one plane per pixel row`,
`Side view: XZ under the image (YZ needs a wider screen)`, `This field has one plane.`) are reused as they are. New:
- S-P1 Playground status when strips are on and the tuning is on another plane — the order/joining of R17a's sentence and the
  existing tuning sentence.
- S-P2 Playground, loose file with a recorded scale from the file itself: wording of the source (e.g. `true: 2.0 µm per plane (from the file)`).
- S-P3 Playground corner/strip note for the live 2-D result: `The live segmentation is one plane; side views show the run's 3-D cells.`
  (or, for a dataset with no 3-D labels, `The live segmentation is one plane, so it has no side view.`)
- S-T1 Film toggle tooltip when the window is too narrow for YZ on a desk dock: `YZ needs a wider panel.`
- S-T2 Film placeholder while a step's stack is read: `Reading the planes of this frame…`; and when it fails: `The planes of this frame could not be read.`
- S-B1 Mode label `Segmentation (side views)`.
- S-B2 Panel option labels for Q-B1/Q-B2 once answered, e.g. `Crosshair: Centre of the field` / `Max over the whole field`.
- S-B3 CSV column headers (`well, field, timepoint, mode, x, y, z_stretch, um_per_plane`) and the file-name stem pattern.
- S-B4 Panel sentence for a dataset without stacks: `This dataset has no Z stacks, so there are no side views to export.`

## User rulings (2026-12-20)
- Q166 (Q-B1..B3): side panels are the max over the whole field; XY panel is the measured plane, named on the figure; the mode is offered only on datasets with stacks.
- Also run tests/test_deferred_imports.py and tests/test_monolith_budgets.py with the guard family (a function-local 'from review.features' import counts against a budget).
