# R30 — The per-cell 3-D inspector (option C, Q163/Q164; stage 3)

Spec sources: tracker row R30 and §8a Q163, Q164 (`_Docs/Markdowns/Z_STACK_TRACKER.md`, lines 1260 and 1686-1687 at
`1cbc00c69`); the design review /tmp/claude-0/s/965629431244/scratchpad/ux3d_report.md (§2 "Option C", mock-up 2 and its phone
variant, §1's Imaris/ZEN/Neuroglancer lessons: *the selected cell, its numbers and its picture are one loop*). Style and depth
follow R17a's brief (/tmp/claude-0/s/965629431244/scratchpad/r17a_brief.md).

**Depends on R17 (R17a merged; R17b's step 1 helps).** It reuses R17a's Qt-free pieces (`review/domain/side_views.py`:
`side_cuts`, `plane_aspect`, `plan_stretch`, `stretch_lines`, `SPACING_UNKNOWN`, `boundaries`), R17a's readers
(`review/data/frame_load.field_stack`, `review/data/volume_mask.label_stack`, `review/data/dataset_dims.dataset_scale`) and, if
R17b has moved it, `review/core/side_views_figure.py`. At the time of writing these are **uncommitted** in R17a's worktree
(`.claude/worktrees/r17a`, branch `zstack/r17a`): re-read them on the merged tree first.

## 0. A spike before any UI (the tracker requires it)

"Measure matplotlib's rotation speed on a 3,000-face surface before committing to drag-to-rotate." Write a throwaway script in
your scratchpad (not the repo): a sphere-ish label from `skimage.draw.ellipsoid`, `skimage.measure.marching_cubes(..., spacing=(2.0, 0.65, 0.65), step_size=k)`
with `k` chosen to land at ~1,000 / 3,000 / 6,000 faces, drawn as `mpl_toolkits.mplot3d.art3d.Poly3DCollection` in a
`FigureCanvasQTAgg` at the dock card's size (320 × 200 px) under the offscreen QPA **and** the CI font settings; time
`ax.view_init(...)` + `canvas.draw()` over 36 angles. Report ms per frame for each size. Decide from it:
- ≥ 15 fps at 3,000 faces → drag-to-rotate on the desk, buttons as well.
- below → buttons only (⟲ ⟳ 45°) on the desk too, still re-rendered per press.
Note: skimage has no mesh decimation; `step_size` is the reduction knob (it coarsens the grid, so a small cell loses shape —
record faces and visual result per step). Put the numbers in the tracker row and the PR body.

## 1. Where it lives, and how it is reached

A **new feature package** (tracker row says so): `review/features/cell_inspector/`, registered in `review/features/registry.py`
as a `FeatureDescriptor` with no rail entry (no `group`, no `build`), its typed state through `states=(StateSpec(...),)`, and
services. Add a `[[feature]]` block to `profiles/full.toml` (name `Cell Inspector`, `paths = ["review/features/cell_inspector"]`,
`tests = ["tests/test_cell_inspector_*.py"]`) and make sure `tests/test_feature_removal.py` / `tests/test_feature_profile.py`
pass with it removed (a build without it shows no inspect action anywhere, and nothing raises). Verify a descriptor with no
`group` and no `parent` is accepted by `core/feature_registry.py` and `tests/test_rail_sections_are_declared.py`; if not, ask
the orchestrator before inventing a new descriptor kind.

Module layout (ARCHITECTURE §3 "File-name suffix conventions", enforced by `test_architecture_contracts.py::test_feature_module_naming`):
- `collect.py` — Qt-free: reads one cell's crop stack, its label crop and its run row (below).
- `inspector_compute.py` — Qt-free, matplotlib-free: area per plane, skipped planes, the mesh
  (`skimage.measure.marching_cubes` on the cell's own binary crop, padded by one voxel so the surface closes;
  `spacing=(um_per_plane, um_per_px, um_per_px)` from `dataset_scale`; unknown scale → spacing `(1, 1, 1)` and say so),
  the measurement rows, and every sentence.
- `renderer.py` — pure matplotlib: the ortho triplet (reuse `side_views_figure` with the crop as region, or its pieces —
  never a second stretch rule; Q: the inspector is drawn at **true scale** per mock-up 2, and a 96 px minimum applies only if
  `plan_stretch` says so, which then prints its line), the surface, the area-per-plane bars. One function
  `draw_inspector(fig, inputs)` that the card, the phone sheet, a Saved Plots replay and the headless report all call.
- `tab_view.py` (or `inspector_view.py`) — Qt: the card, its buttons, a canvas from `widgets.canvas.make_canvas`.
- `state.py` — dataclass only: the focused cell it shows, the view angle, `show_neighbours`, the track position.
- `worker.py` — off-thread read (`core.worker_bridge.run_off_thread`, the Scatter popup's pattern,
  `review/features/scatter/cell_viewer_view.py` docstring "Off the GUI thread"); a result for a cell no longer focused is dropped.

Reaching it:
- The card is shown in the inspector's **Detail** tab through `review/core/inspector_service.show_detail(ctx, widget, title, anchor=…)`
  (the seam the Scatter cell popup, `scatter/cell_viewer_view.py:474`, and the track viewer, `tracking/controller.py:824`, use).
  The Detail tab holds one thing at a time, so: **Q-I1** — does *Inspect cell* replace the Scatter popup / track viewer in
  Detail while it is open (recommendation: yes, with a *Back* to what it replaced), or stack under it?
- It follows the app's one focused cell (`review/core/focus_state.FocusedCell`, `cell_focus.focused_cell`, the bus event
  `focused_cell_changed`), never a selection of its own. Entry points, each one action that sets focus then opens the card:
  the Scatter cell popup, a Cell Browser tile, a nucleus clicked on the Segmentation page. Each is a **service call**
  (`ctx.features.query("cell_inspector.open", ctx, cell, default=None)`), so a build without the feature offers no action
  (the caller checks `ctx.features.get("Cell Inspector")`). Whole-volume datasets only (`review/data/volume_mask.is_volume`);
  a 2-D dataset offers no action.
- Phone: the inspector service's phone host is the Controls sheet (`inspector_service` docstring, `ui/phone_shell.py`).
  Mock-up 2 asks for a full-screen sheet with a still surface turned by ⟲ ⟳; **Q-I2** — use the existing phone host
  (recommendation: yes; no second sheet mechanism) and only change the surface to buttons-only there. Declare the card's
  phone form with `widgets.form_registry.register(card, apply)`, no `phone_layout` reads outside `*_phone.py`
  (`tests/test_phone_mode_stays_in_views.py`). Vertical scroll only (§7.10 #4).

## 2. What it reads (one reader each, no new file readers)
- The crop: `review/data/cell_crop.volume_site(ctx, cache, well, fov, tp, nid)` gives the box and centre plane (the rule the
  Cell Browser and the Scatter popup share, so the inspector cannot centre a cell on another plane). Widen the box to the
  cell's footprint over **every** plane (`ndi.find_objects` on the label stack, as `cell_crop._build_sites` does for an
  off-plane cell); then cut the intensity stack (`frame_load.field_stack` of the channel's member) and the label stack
  (`volume_mask.label_stack`, corrections applied) to that box. Decode cost is a whole field (~92 MB a channel): read off
  the GUI thread and keep one field's stack at most.
- The measurements: the cell's row from the run's table (`review/data/data_loading.get_rows`, the Scatter popup's reader).
  Show only what the run wrote: `volume_um3` (else `volume_vox`, labelled in voxels), `centroid_z_um` (else
  `centroid_z_index`), `z_extent_planes`, the centre plane, and each channel's mean intensity column. **The run writes no
  surface area and no sphericity** (`pipeline/shape_features.py`, `VOLUME_KEYS` and `_FEATURES` lines 63-92): mock-up 2's
  `Surface` and `Sphericity` rows are not run values. **Q-I3** — leave them out (recommendation), or compute them from the
  mesh and label them as computed by the viewer, not measured by the run? Never show a mesh number under the run's heading
  (CLAUDE.md §7: degraded or different output must not look like the measurement).
- The track: `tracking.track_of` exists (`review/features/registry.py:1345`, `tracking/controller.py:324`). Stepping needs the
  track's frames (`tracking/film_compute.track_frames`), which the inspector may not import (Tracking is removable). Add a
  service `tracking.track_frames(ctx, well, track_id) -> list[(fov, tp, nucleus_id) | None]` in Tracking's descriptor and use
  it; a gap is a named step (`No cell at t 14.`), never skipped silently.

## 3. What it draws (mock-up 2; tokens only from `ui.theme`)
1. Header: `Cell 1,482`, secondary `C04 · field 3 · t 12`, a ✕ tool button (no arrow).
2. Ortho triplet at true scale with its caption from `side_views.stretch_lines` (or `True scale · 0.65 µm per pixel, 2.0 µm per plane` — string for approval).
3. Surface: the cell's mesh, face colour `accent` with lighting, no edges; neighbours touching it as `accent2` wireframe at 40%
   when *Show neighbours* is on; a 10 µm scale bar; ⟲ ⟳ `Reset view`; drag-to-rotate only if the spike allows it.
   Neighbour meshes cost a marching-cubes each: bound them (e.g. the 6 largest contact areas) and say when more were left out.
4. Area on each plane: one bar per stored plane, µm² (`count × um_per_px²`; px² when the scale is unknown, and the axis says
   so), the current plane in the accent, planes it does not occupy empty with a dotted baseline (`plot_undefined_ink`). A gap
   between occupied planes is named: `This cell skips plane 5. Check the stitching.` A skipped plane is **not** a zero bar —
   "not occupied" and "occupied with 0 area" are different (CLAUDE.md §7 #3); test that.
5. Measurements (run values only, §2) and `Values from the run` on hover; a cell whose crop touches the field edge says
   `Cut at the field edge` beside Volume (the run's volume is still the run's; the sentence is about the picture).
6. Track row `‹ t 12 of 48 ›`, `Track ends at t 31.`; hidden for an untracked dataset.

## 4. The headless report and Saved Plots (Q164)
`allwell_report.py` draws **saved plots**: each record is replayed through `saved_plots.render` →
`review/features/saved_plots/_render.render_saved_plot`, which needs `cards_by_tab[rec.tab]` (a tab's main plot card with
`captureVectorSvg`), restores the record's params onto that tab and captures. A card registered as a secondary part is saved
`panel_only` and the report then **refuses** it (`_redraw_keeps_the_scope` → "saved as one panel or a side figure of its tab").
The inspector is a Detail card, not a tab, so neither path draws it today. The seam to add (needs the orchestrator's
agreement, because it changes Saved Plots):
- The inspector card saves to the gallery through the same `set_save_handler` contract plot cards use
  (`saved_plots/controller.py:60-91`), with `tab="Cell Inspector"` and params naming the cell (well, fov, tp, nucleus id,
  channel, view angle, show-neighbours).
- `render_saved_plot` consults a per-feature render service before the card path: if `ctx.features.query("<feature>.render_saved",
  ctx, rec, default=None)` returns a `RenderedPlot`, use it. The inspector's service draws `renderer.draw_inspector` into an
  offscreen `Figure` from the record's params — no tab, no restore, no widget — so the report needs no window. A cell that is
  no longer in the dataset (a re-run, a correction that deleted it) returns `RenderedPlot(reason="cell #1,482 of C04, field 3,
  t 12 is no longer in the segmentation")`, which the manifest already carries.
- The PowerPoint export path (`saved_plots/_deck.py`, `_regenerate_one`) should use the same service; check it, or say in the
  PR it still exports the stored picture.
Alternative if the orchestrator prefers not to touch Saved Plots' dispatch: the report gets a "Cell inspectors" section from a
list the user marks — reject unless asked; it is a second report mechanism.

## 5. Tests (name the wrong implementation each rules out, CLAUDE.md §7.8)
Compute (`tests/test_cell_inspector_compute.py`, fast lane):
1. Area per plane on a hand-built label crop where planes 2-4 and 6 hold the cell and plane 5 does not, in a 7-plane stack:
   assert planes 1 and 7 are *not occupied*, plane 5 is *skipped* and named, plane 3's area equals its voxel count × px².
   Rules out: a zero bar for a skipped plane; a gap sentence for the flanking planes.
2. Mesh spacing: an ellipsoid of known semi-axes in µm with anisotropic spacing; assert the mesh's extent in z is
   `planes × um_per_plane` within one voxel. Rules out: `spacing` left at its default `(1, 1, 1)` — a cell 3× too flat
   (build the fixture with `um_per_plane / um_per_px = 3.08`, the ux report's value, so the wrong answer differs).
3. Unknown scale prints `SPACING_UNKNOWN` (or the approved inspector wording) and labels areas in px².
4. Measurements show only run columns: a row with `volume_vox` and no `volume_um3` shows voxels; no row ever shows
   "Surface"/"Sphericity" unless Q-I3 says so.
Real builder (§7.8 rule 3): `tests/test_cell_inspector_app.py` through the real registry and `inspector_service`
(`tests._minimal_shell.build_page`, or `loaded_app` on a whole-volume fixture if the minimal shell cannot host the Detail tab
— then it is a slow-lane file, run with `scripts/test.sh <file> -m ""`, one file per process):
5. Focus a cell via `cell_focus.set_focused_cell`, press the Scatter popup's / Cell Browser tile's *Inspect cell* action (the
   real control, §7.6 #1), wait for the worker; assert the Detail tab's title is `Cell <n>`, the triplet's XZ image equals the
   fixture's `stack[:, y, x0:x1]` cut, the bar heights equal the fixture's per-plane counts, and the measurement text equals the
   row's values. Rules out: a card offered but connected to nothing; a card showing the previously focused cell.
6. Press ⟳ twice; assert the axes' `azim` moved by 90° and the figure redrew (spy on `canvas.draw_idle`).
7. Phone size: the card is in the Controls sheet, no horizontal scroll, buttons ≥ the 44 pt floor, no drag.
Report (`tests/test_headless_report_command.py` shape, slow): save an inspector figure, run `allwell_report.run_report`
(`allwell_report.py:265`) on the fixture, assert the manifest entry is `drawn` with a non-empty PNG, then delete the cell from
the label stack and assert `not_drawn` with the reason naming it. Rules out: the report capturing a stale picture as drawn.
Removal: `tests/test_feature_removal.py` covers the new descriptor (no edits to it needed if it is registry-driven — check).
Break it (§7.7 #2): set spacing to `(1,1,1)` in a worktree of HEAD and watch test 2 fail; make the report service return the
stored PNG and watch the deleted-cell test fail.

Run: the guard family (§2), `ruff check .`, the new files, `scripts/test.sh --ui` if any UI-lane file changes, the CI-font check
for the card's text fit (CLAUDE.md §2 font paragraphs), and the slow files one per process.

## 6. Docs
- README_WellViewer.md: **#### Segmentation** and **#### Cell Browser** (the *Inspect cell* action), **### Scatter Plot** (the
  popup's action), **#### The inspector** (what the Detail tab can hold), **#### Drawing the gallery without opening the app**
  (inspector figures in the report, and the reason a cell that is gone is not drawn), **## Using All-Well from a phone**.
- ARCHITECTURE.md: §3 directory map (the new package), §5.3 "The feature registry" (a descriptor with services and no rail
  entry, and `tracking.track_frames`), "The headless report (`allwell_report.py`)" (line 4913) and "Exporting the gallery" (line
  5015) for the render-service seam, §6.2m (the new Tracking service), §15/§16 if a guard is added. Present tense, no version markers.
- `profiles/full.toml` block; tracker row R30 updated in the same commits (§6.1 #2); the spike's numbers in the row.

## 7. CLAUDE.md rules that bite here
§3 rules 1-4 and the removable-feature guards (new package; Tracking reached by service only); §4 Nothing imports `ReviewApp`,
no `ctx.app`; §5 never block the UI thread (field decode, marching cubes, the report's render are all off-thread in the app),
theme tokens only, never swallow silently; §7 #3 not-computed vs zero (skipped plane, unknown scale, run columns absent) and the
design rule that degraded output is visible; §7.4 #1 assert what is drawn; §7.6 test the button; §7.8 the fixtures must make
right and wrong differ (anisotropy ≠ 1, a gap plane); §7.10 the card is hidden until used, so it needs its own phone-size test
through its real builder (#1) and no fixed widths (#3); §7.11 the page's controls — channel, Stage (raw/corrected), the shared
brightness window (`ImageViewState.lut_by_channel`, which the Scatter popup honours) — apply to the triplet the way they apply
to the popup; list any you cannot honour as a question.

## 8. New user-visible strings — need the user's approval (from mock-up 2 unless marked new)
`Inspect cell` (action) · `Cell 1,482` (title pattern `Cell {n:,}`) · `C04 · field 3 · t 12` · `True scale · 0.65 µm per pixel, 2.0 µm per plane` ·
`Rotate left 45°` · `Rotate right 45°` · `Reset view` · `Show neighbours` · `Drawn from the measured mask. Drag to turn.` (and a
buttons-only variant if the spike rules out drag: `Drawn from the measured mask. Turn it with the buttons.` — new) ·
`Area on each plane` · `This cell skips plane 5. Check the stitching.` (and a plural form for several planes — new) ·
`Volume` · `Planes 3–9 of 11` · `Centre plane` · `<channel> mean` · `Values from the run` · `Cut at the field edge` ·
`Show in Scatter` · `‹ t 12 of 48 ›` · `Track ends at t 31.` · `Done` (phone) · new: `No cell at t 14.` ·
new: `Volume (voxels)` when no µm³ · new: the report's not-drawn reason `cell #{n} of {well}, field {fov}, t {tp} is no longer in the segmentation` ·
new: the neighbours-bounded note `Showing the 6 neighbours that touch it most.` · new (only if Q-I3 says compute):
`Surface (computed here, not by the run)`, `Sphericity (computed here, not by the run)`.

## User rulings (2026-12-20)
- Q167 (Q-I1): the inspector replaces what the Detail tab held, with a Back button. Q-I2 not asked: use the existing phone host (recommendation).
- Q168 (Q-I3): no surface area or sphericity; show only run measurements.
- Q169: add the per-feature render service to Saved Plots; report and PowerPoint export use it.
- Also run tests/test_deferred_imports.py and tests/test_monolith_budgets.py with the guard family (a function-local 'from review.features' import counts against a budget).
