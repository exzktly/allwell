# R31 — Cell Browser *Planes strip* tiles (option D, Q164; stage 3)

Spec sources: tracker row R31 and §8a Q164 (`_Docs/Markdowns/Z_STACK_TRACKER.md`, lines 1261 and 1687 at `1cbc00c69`); the
design review /tmp/claude-0/s/965629431244/scratchpad/ux3d_report.md (§2 "Option D", mock-up 3 and its phone variant). Style
follows R17a's brief (/tmp/claude-0/s/965629431244/scratchpad/r17a_brief.md).

**Q164 (decided):** *Tiles show* keeps **Centre plane** as the default (today's tile, unchanged); *Planes strip* and *Side view*
are choices. Whole-volume datasets only.

**Depends on R17a merged** for the *Side view* choice (it reuses `review/domain/side_views.py`: `side_cuts`, `plane_aspect`,
`plan_stretch`, `stretch_lines`, `SPACING_UNKNOWN`; and `review/data/dataset_dims.dataset_scale`, `frame_load.field_stack`,
`volume_mask.label_stack`). At the time of writing those are **uncommitted** in R17a's worktree (`.claude/worktrees/r17a`,
branch `zstack/r17a`); re-read them on the merged tree. *Planes strip* needs nothing from R17a and may be built first if the
orchestrator wants to split the row (R31a planes strip, R31b side view) — say so in the tracker if you do.

## 0. The tile pipeline today (read before changing it)
- `review/features/image_browser/cell_browser/worker.py`: `compose_cell_rgb(ctx, desc, channels, show_boundaries, cache, …)`
  builds one tile's RGB. For a whole-volume dataset it asks `review/data/cell_crop.volume_site` for the cell's centre plane,
  box and label crop (`VolumeSite`: `plane`, `box`, `mask_crop`, `centred`, `shape`) and reads every channel at that one plane
  through `frame_load.load_frame_array(..., z_view=ZView.MEASURED, plane=site.plane)`. `CellImageLoader.load_page` runs it on a
  daemon thread and emits `cell_ready` per tile (`{"gen","index","rgb","desc","extents","z_token","z_note"}`).
- `controller.py`: `make_cell_thumb` builds a **fixed-size** `_CellThumb(QLabel)` (`setFixedSize(THUMB_PX, THUMB_PX)`,
  `state.THUMB_PX = 110`); `on_cell_ready` places it at `grid.addWidget(tile, idx // GRID_COLS, idx % GRID_COLS)` with
  `GRID_COLS = 6`; `apply_filters` copies the staged `want_*` fields to the applied ones (lines 170-173); `load_next_page`
  and `redraw_outlines` (line 374) call `loader.load_page` again.
- `controls.py`: the page's display controls are `ControlSpec`s (`SPECS`, lines 117-134) over `CellBrowserStore` paths
  (`cell_browser.source`, `.boundaries`, `.spot_counts`, `.page_size`); all **staged** (applied on Generate).
- `state.py`: `CellBrowserState` (`want_boundaries`, `show_boundaries`, … `unshown`).
- `tab_view.py`: `build_cell_browser_tab` (line 56), the `QGridLayout` in a `QScrollArea` (lines 134-163).
- Finding to check first (§6.1, a hypothesis until measured): the ux report says "Phone: tiles in one column already". The
  code places tiles in a fixed 6-column grid of 110 px tiles (660 px + gaps), wider than the 432 px test phone. Run the page
  tour's Cell Browser phone case (or build the page at phone size and read `grid_host.width()`) and report what you find; a
  strip tile (9 × 56 px ≈ 520 px) makes it worse either way.

## 1. Build
1. **The control.** A `ControlSpec` in `controls.py`: kind `CHOICE` (a plain combo, Qt's own popup arrow, one arrow,
   CLAUDE.md §7.12) or `SEGMENTED` — match how *Image* is placed: it chooses which image a tile shows, so `place=k.band()`
   beside *Image*; label `Tiles show`, options `centre` → `Centre plane`, `planes` → `Planes strip`, `side` → `Side view`,
   bound to `cell_browser.tile_mode`, `registry="_cell_browser_tiles_show"`. Staged like its siblings: `want_tile_mode` /
   `tile_mode` in `CellBrowserState`, copied in `apply_filters`. Shown only for a whole-volume dataset
   (`review/data/volume_mask.is_volume`); hidden for a 2-D dataset (a choice with one meaning is noise). If the control-spec
   machinery has a `disabled=`/visibility hook (as `load_next` has `disabled=`), use it rather than a hand-written show/hide.
2. **Compose, Qt-free.** A new `review/features/image_browser/cell_browser/tiles_compute.py` (pure numpy; `*_compute.py`
   naming, ARCHITECTURE §3 "File-name suffix conventions"): 
   - `strip_planes(occupied: list[int], depth: int) -> list[int]`: the planes the cell occupies plus one either side, clamped,
     **in acquisition order**, including any skipped plane between occupied ones.
   - `planes_strip_rgb(channel_stacks, label_crop_stack, nid, planes, centre_plane, …) -> (rgb, squares)` — each square
     the tile composite at that plane with the same per-channel window/tint rule as `compose_cell_rgb` (extract that rule
     into a shared helper and call it from both, never a second copy, §7.5 #5), outline on occupied planes only, and a
     `squares` record per plane: `occupied | flank | skipped`, its plane **number** (the acquisition's, from 1 — reuse
     `frame_load.plane_view`/`field_label` numbering as `centre_plane_token` does), and whether it is the centre.
   - `side_view_rgb(...)`: the XY crop above its XZ cut through the cell's centroid, via `side_views.side_cuts` with the crop
     as region and `plan_stretch` for the tile's own scale, returning the stretch lines for the tile's caption.
   The crop box for a strip is the cell's footprint over **every** plane (as `cell_crop._build_sites` does for an off-plane
   cell), so the cell is in frame on every square.
3. **Read, off the GUI thread, bounded.** `worker.compose_cell_rgb` gains a `tile_mode` argument (or a sibling
   `compose_cell_tile`) and `CellImageLoader.load_page` passes it. A strip needs the cell's planes of every shown channel:
   read the field's channel stacks once per page per field through `frame_load.field_stack` and keep them in the per-page
   `cache` that already holds the label stack (`cell_crop._field_stack`); a page that visits many fields must not hold every
   field's stacks — the label path's comment measures 21 MiB per field of crops alone (`cell_crop._build_sites` docstring), and
   a channel stack is ~92 MB. Keep at most one field's channel stacks, ordered by field, or cut each cell's crop stack and drop
   the field. Measure a 50-tile page of the `cho` / `tracked-volume` fixtures before and after (time and peak RSS) and put both
   in the PR body.
4. **Draw.** The tile becomes a widget sized from its content, not `setFixedSize(THUMB_PX, THUMB_PX)`: a strip tile's width is
   `n_planes × square + gaps`, with a header line (`C04 · f3 · cell 1,482 · planes 3–9`) above; each square has its plane number
   burned bottom-left, occupied planes outlined, flanking planes without an outline and their number in `text_disabled`, the
   centre plane framed 2 px `accent`, a skipped plane drawn with `no mask` in `plot_undefined_ink` and a dashed `hairline` frame
   (the gap is text and shape, never colour alone — §6.8 of the tracker). Square size from a theme metric, not a literal
   (CLAUDE.md §5; `tests/test_guards_bite.py` has the pixel-literal guard's cases). The grid's column count follows the
   viewport width and the tile width (recomputed on resize), so wide tiles reflow to fewer columns and a phone gets one column
   with a strip wrapped to two rows (mock-up 3 phone variant); a `QGridLayout` with a constant `GRID_COLS` cannot do that.
   `widgets/flow_layout.FlowLayout` exists — check whether it fits before writing a new layout.
5. **Count line.** In *Planes strip* mode the count label (`_update_count`) adds `each tile shows the planes the cell occupies,
   plus one either side.`; in *Side view* mode it adds the stretch sentence when every tile on the page shares one stretch, else
   each tile prints its own `×N` in its XZ corner (mock-up 3 "Side view variant"). `tiles_note` (`review/domain/z_view.py`) still
   says which plane the *Centre plane* tile is; do not drop it from the other modes where it is still true of the centre square.
6. **Click.** A tile click still focuses the cell (`on_cell_clicked`), whatever the mode. A click on one square of a strip
   could also set the Segmentation page's Z bar to that plane — **Q-C1**, a question, not an assumption.
7. **Saved Cells / Scatter popup.** They share `cell_crop`, not the tile composer; this row does not change them. Say so in
   ARCHITECTURE so a reader does not expect strips there.

## 2. Tests (name the wrong implementation each rules out, CLAUDE.md §7.8)
Compute (`tests/test_cell_browser_tiles_compute.py`, fast lane):
1. `strip_planes([3, 4, 6], depth=8)` → `[2, 3, 4, 5, 6, 7]` with 5 marked `skipped`, 2 and 7 `flank`. Rules out: dropping the
   skipped plane (the stitching error the strip exists to show), and treating a flank as skipped.
2. Edges: a cell on plane 0 has no lower flank; a one-plane field gives one square.
3. Numbering of a converter-cut file (kept planes `(0, 2, 4, …)`): squares are numbered with the acquisition's numbers, not
   1..n. Rules out: page indices shown as plane numbers (build the fixture with a cut so the two differ).
4. `side_view_rgb` with anisotropy 3.08 and a tile scale that needs ×2: caption lines equal `stretch_lines(plan)`.
Real builder (§7.8 rule 3), extending `tests/test_zstack_cell_tiles.py`'s `world` fixture and `_blank_gallery` helper:
5. Build the real Cell Browser page (`build_cell_browser_tab`), choose *Planes strip* through the real control, press Generate,
   let the real loader run; assert a tile's squares' pixel contents equal the fixture's planes (a fixture where each plane
   carries a distinct intensity, so a strip that repeats the centre plane fails) and the skipped square's text is `no mask`.
   Rules out: a combo connected to nothing (§7.6), and a strip of the centre plane repeated.
6. Staging: choose *Planes strip* without Generate → tiles unchanged; Generate → strips. Rules out: a control that redraws live
   in a page whose every other display control is staged.
7. Default: a fresh page on a whole-volume dataset is *Centre plane* and its tiles are byte-identical to today's (compare against
   `compose_cell_rgb` with the old arguments). Rules out: the default quietly changing (Q164).
8. 2-D dataset: the control is not shown.
9. Phone (§7.10 #1/#4, a surface shown only after a control is pressed): at the test phone's size, after Generate in
   *Planes strip*, no tile is wider than the viewport and the grid host has no horizontal overflow
   (`tests/test_zstack_bar_phone.py` / `tests/_screens.FakeScreen` shape). Add a `"Cell Browser ▸ Planes strip"` stop to
   `tests/_page_tour.py` so `tests/test_every_page_renders.py` measures it on every screen (run only its `cho` /
   `tracked-volume` cases with `-k`; the file is ~87 min whole).
10. Memory: spy on `frame_load.field_stack`; a page of 50 tiles in 3 fields reads each field's channel stack once.
Break it (§7.7 #2): in a worktree of HEAD make `strip_planes` return only occupied planes and watch tests 1 and 5 fail; make
`apply_filters` skip `tile_mode` and watch test 6 fail.

Run: the guard family (§2), `ruff check .`, `tests/test_cell_browser_*.py`, `tests/test_zstack_cell_tiles.py`,
`tests/test_zstack_cell_crop.py`, `scripts/test.sh --ui` (tile layout is UI), and the CI-font check for the header line's fit
(CLAUDE.md §2's fontconfig paragraph — the header is Qt text measured against a tile width).

## 3. Docs
- README_WellViewer.md **#### Cell Browser** (line 9725): *Tiles show*, what each choice draws, the skipped-plane square, that it is
  applied on Generate; **## Using All-Well from a phone** (strips wrap).
- ARCHITECTURE.md: the Image Browser paragraph in §5.2 (line 3126) and wherever the Cell Browser's loader/tile pipeline is
  described (grep `compose_cell_rgb`, `THUMB_PX`, `GRID_COLS` — each sentence that says tiles are 110 px squares in six columns
  becomes false; §7.5 #6 says grep the concept, not only the symbol), §3's file-suffix table if `tiles_compute.py` is a new
  shape. Present tense; no version markers.
- Tracker row R31 in the same commits (§6.1 #2).

## 4. CLAUDE.md rules that bite here
§3 rule 1 (shared numbering/window helpers live where both callers reach them); §5 never block the UI thread, theme tokens and
no pixel literals, typed state (`want_tile_mode` on `CellBrowserState`, no loose attributes); §7 #3 a skipped plane is not
computed-as-zero, and the design rule (a tile that cannot be composed is the existing named placeholder, counted under the count
line by its reason — `unshown`, `frame_notes`); §7.5 #5 convert every sibling (there are two composers and one window rule;
§7.5 #9 measure before sharing); §7.6 press the control; §7.8 fixtures where right and wrong differ (distinct per-plane
intensities; a cut file's numbering); §7.10 #1 (hidden-until-pressed surface → its own phone test and a tour stop), #3 (no fixed
widths — the reason `setFixedSize(THUMB_PX, THUMB_PX)` cannot hold a strip), #4 (no sideways scroll on a phone); §7.11 the page's
existing controls — Image (raw/corrected), Boundaries, Spot counts, channels, Brightness, tint — apply to every square of a strip
the way they apply to today's tile; enumerate and honour each (Spot counts: one caption per tile, not per square); §7.12 one arrow.

## 5. New user-visible strings — need the user's approval
`Tiles show` · `Centre plane` · `Planes strip` · `Side view` (the three choices; from mock-up 3 and the tracker row) ·
tile header `C04 · f3 · cell 1,482 · planes 3–9` (pattern `{well} · f{fov} · cell {nid:,} · planes {a}–{b}`) ·
`no mask` (skipped square) · count-line addition `each tile shows the planes the cell occupies, plus one either side.` ·
side-view tile corner `×1` / `×N` · new: the tooltip line for a square, e.g. `Plane 5 of 11 · this cell has no mask here` ·
new: the control's tooltip, e.g. `What each cell's tile shows. Applied on Generate.` · new (if the control is shown disabled
rather than hidden on a field with one plane): `This field has one plane.` (the Z bar's sentence, already approved there).

## User rulings (2026-12-20)
- Q170 (Q-C1): a click on a strip square focuses the cell only.
- Also run tests/test_deferred_imports.py and tests/test_monolith_budgets.py with the guard family (a function-local 'from review.features' import counts against a budget).
