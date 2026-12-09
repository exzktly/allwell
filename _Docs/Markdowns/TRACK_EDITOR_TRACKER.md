# In-app track and segmentation editor — tracker

This is a remediation tracker in the sense of `CLAUDE.md` §6.1. It is written
for an assistant that starts with **no other context** than this repository:
everything the work rests on (the user's decisions, the existing code it
builds on, the rules it must follow, the order of the rows) is in this file.
Read it whole before writing any code, then read the files §4 points at.

The pull request that closes the last row deletes this file and says so in its
body. Counts are derived from the rows (§7); no total is typed anywhere else.

---

## 0. Where this work lives

- **Repository:** `exzktly/allwell`. Read `CLAUDE.md` at the root before
  anything else; it is the operational rulebook and it overrides habit.
  `_Docs/Markdowns/ARCHITECTURE.md` is the codebase map: §6.2m describes cell
  tracking, which is what this work extends.
- **Branch and base.** The work goes on the branch
  `claude/in-app-track-editor`, based on `main`. It builds on the Tracking
  feature, which reached `main` with pull request #1408 (*remote single-cell
  tracking*), so the pull request targets `main` directly.
- **Commit and push as you go; open the PR last** (`CLAUDE.md` §2 and §6). No
  PR is open for this branch until the work is done, so pushes are free.
- **Do not bump `version.py`.** Label the PR `minor`: a new editor is a
  workflow users must learn (`CLAUDE.md` §6).

## 1. What is being built

Today a user who finds a tracking mistake can only fix it in **Motile
Tracker**, an external napari application, through a round trip: All-Well
writes a bundle (raw frames, label masks, links), launches Motile Tracker,
and reads back what the user changed. All-Well never imports a changed mask
(decision 8a below): a cell whose mask came back different loses its whole
track.

This work adds an **internal editor, Qt-native, inside All-Well**, in which a
user can:

1. **Correct segmentation**: add a cell by clicking vertices around its edge
   (a polygon), erase a cell, merge two cells, and redraw a cell. A drawn
   polygon **takes the pixels it overlaps** from the cells already there, so
   splitting a cell is drawing a polygon over part of it.
2. **Correct tracks manually**: link a cell to a parent in an earlier frame,
   cut a link, delete a cell from the tracks. **Nothing is relinked
   automatically**, not after a segmentation edit or at any other time.
3. **See which cells have no parent or no daughter**, coloured as such,
   whatever the cause: the tracker's own output, a manual deletion, or a
   re-segmentation.

And it changes the round trip so that:

4. **The bundle sent to Motile Tracker carries the edits**: masks with the
   mask edits applied, links with the track edits applied.
5. **Mask changes made in Motile Tracker come back as mask edits** (decision
   8a is reversed), instead of removing the track.

The external round trip stays. The internal editor is a **user option** beside
it, not a replacement.

## 2. The user's decisions (binding; do not reopen without asking)

| # | Decision |
|---|---|
| D1 | A cell is added by **clicking several vertices around its edge**; the polygon closes into the new cell's mask. |
| D2 | A drawn polygon **takes the overlapping pixels** from existing cells (it is drawn on top). A cell left with no pixels by this is removed, and the removal is reported, never silent. |
| D3 | Segmentation edits **allow relinking tracks, manually only**. No automatic relinking, nearest-neighbour or otherwise, ever. A new, split or merged cell starts **unlinked** until the user links it. |
| D4 | A cell with **no parent** or **no daughter** in a frame is coloured as such, **whatever the cause**. The **first** timepoint of the field is exempt from "no parent"; the **last** from "no daughter". A cell can be both. |
| D5 | **Edits are an overlay.** They never change the run's original data (`out/<WELL>_out.zip`, `out/tracks/<WELL>_links.*`, `in/<WELL>.zip`). They live in operation files applied at read time, exactly as track corrections already do. Deleting the operation file returns the original. |
| D6 | **No napari.** The editor is Qt-native (PySide6 6.7.3, already pinned). Add no new dependency. |
| D7 | **The external editor stays.** "Correct in Motile Tracker…" keeps working. The internal editor is a user option offered beside it. |
| D8 | **The round trip sends the edits**: the bundle's masks have every mask edit applied and its links every track edit. |
| D9 | **Decision 8a is reversed** in this PR: a mask that comes back from Motile Tracker changed, added or deleted becomes a mask edit, not a removed track. |

Decision 8a, as it stands before this PR, is in
`review/features/tracking/roundtrip_compute.py` (module docstring and
`WHY_MASK_CHANGED`) and in ARCHITECTURE §6.2m. Both texts are rewritten by row
R3, not annotated: ARCHITECTURE is a running description, never a changelog
(`CLAUDE.md` §6).

## 3. The user's answers to the questions this work raised

These were asked on 2026-12-08 and answered; they are as binding as §2.

| # | Question | Answer |
|---|---|---|
| D10 | Where do re-measured values of an edited cell show up? | **On every Review page** (histograms, plate heatmaps, gating and the rest), through a cache projector registered only when the Tracking feature is in the build. A deleted cell disappears everywhere, not only in the viewer. Every page showing edited cells says so (row M3). |
| D11 | Can masks be edited when the raw frames (`in/<WELL>.zip`) are not on this machine? | **No.** The mask tools (Draw, Redraw, Delete cell, Merge) are disabled, with the reason shown as their tooltip and in the editor's note, until the raw frames are present. Track tools (Link, Cut, Remove from tracks) still work, since they need no re-measurement. A mask edit already saved whose raw frames have since gone is not silently shown with stale numbers: its cells' measured columns are NaN with the reason (row M3). |
| D12 | Is the editor offered in phone layout? | **Desk only.** In phone layout the action is shown disabled with the reason *"Editing needs the desk layout"* as its tooltip and in the page's note. |
| D13 | A Motile Tracker bundle returns, but local edits were made after it was sent. | **Refuse it** with a named reason (edits were made since it was sent) and offer to discard it. Two edit histories are never merged. |

| D14 | Do the image pages that draw masks (Segmentation, Image Table, Cell Browser, cell crops) draw the **edited outlines**? | **Yes.** The outline a page draws and the numbers beside it describe the same cell: every reader of a label image in Review goes through the effective-mask function of row E3 while Tracking is in the build (row E4). This question was raised by checking this plan against ARCHITECTURE.md and answered on 2026-12-08. |

## 4. What already exists — read these before writing code

All paths are from the repository root. Line numbers drift; search by name.

**Tracking feature** (`review/features/tracking/`, one removable feature,
`tests/test_track_feature_removable.py`):

- `controller.py`
  - `preview_track_ops(ctx, well, ops) -> EditReport`: what *ops* would do,
    touching no file and no widget.
  - `apply_track_ops(ctx, well, ops) -> EditReport`: the **only** writer of
    track corrections besides `withdraw_track_ops`; refreshes every view.
  - `withdraw_track_ops(ctx, well, ids) -> EditReport`: removes operations by
    id. This is how undo works.
- `viewer_view.py`: `TrackViewer` (a `QWidget`), `TrackViewerWindow` (a
  `QDialog`), and the module functions `_compose` / `_paint`, which paint a
  frame crop with its mask outlines into a `QImage`.
- `_film_load.py`: `load_frames(ctx, cache, well, frames, channel, source,
  side)` loads the frames the viewer shows.
- `_roundtrip_controller.py`: `RoundTrip`, `bundle_sources`, `pick_target`,
  `disabled_reason`, `build_correct_button` (the "Correct in Motile Tracker…"
  button).
- `bundle_compute.py`: the bundle format. `write_bundle(dest, *, well, fov,
  in_zip, out_zip, record, cells, frame_checksums, session, created_at)`.
  *cells* is already the link table **after** corrections
  (`WellTracks.links`), but the label masks are read from the **original**
  archive through `pipeline.tracking.read_field_stacks`. Row R1 changes that.
  `read_returned(dest)` reads what came back.
- `roundtrip_compute.py`: `compare`, `to_ops`, `summary`, decision 8a,
  `WHY_MASK_CHANGED`, and the `stamp` helper inside `to_ops` that gives every
  operation an `id`, the `frames` checksums it was made on, `source`, `batch`
  and `written_at`.
- `_return_controller.py`: `ReturnOffer`, which offers a returned bundle.
- `_motile_launcher.py`, `_motile_env.py`: the external launcher. Leave alone
  except where R1/R3 need it.

**Track corrections — the pattern to copy** for mask edits:

- `review/domain/track_edits.py`: `apply_edits(links, ops, frame_checksums)
  -> (links, EditReport)`. Pure pandas. Operation kinds `cut`, `link`,
  `delete`; `REASON_*` texts; an operation that cannot apply is reported as
  `not_applicable`, `stale` (a frame it was made on changed) or `unknown`, and
  changes nothing. A cell is `Cell = (fov, timepoint, nucleus_id)`. Read the
  module docstring: order is part of the meaning.
- `review/persistence/track_edits.py`: `edits_path(out_dir, well)`,
  `read_edits`, `append_ops`, `remove_ops`, `op_problem`, `EditsFormatTooNew`,
  `EditsUnreadable`. The file is `out/tracks/<WELL>_edits.json`.
- `review/data/track_store.py`: `load_well_tracks(out_dir, well, *, schema,
  sep) -> WellTracks`, memoised; `invalidate(well)`; `FIELD_STATES`. Applies
  the corrections at read time. Qt-free, owned by the Tracking feature.
- `review/data/track_join.py`: `apply_tracks_to_cache`, the cache projector
  that merges track columns onto the cells.
- `review/data/cache_projectors.register_cache_projector`, and where the
  feature registry registers the tracking projector (search
  `register_cache_projector` in `review/features/registry.py`).

**Masks and measurement:**

- A label value in a mask **is** the cell's `nucleus_id`.
- Masks are the `_labels` images inside `out/<WELL>_out.zip`; raw frames are
  in `in/<WELL>.zip`.
- `review/data/frame_load.py::load_mask_array(ctx, cache, well, tp, fov,
  decode_errors=None) -> np.ndarray | None` (int32).
- `pipeline/track_tables.py`: `frame_checksum`, `frame_checksums(out_zip, *,
  schema, sep)` give `(fov, timepoint) -> checksum text` of each label image.
  Mask edits are stamped with these, as track edits are. Because edits are an
  overlay, the archive and so its checksums do not change when a user edits.
- `process_microscopy._quantify_image_group(*, labels, fluor_tophat,
  fluor_tokens, nir_corr, nuclear_path, schema, sep, shape_features,
  measure_focus=True, focus_labels=None)` measures cells from a label image.
  `process_microscopy.py` may not import Review or Qt
  (`test_architecture_contracts.py::test_pipeline_is_self_sufficient`); Review
  may call into it.

**What ARCHITECTURE.md already says that this work must fit** (read §6.2m
whole, §5.6's module table rows for `data/curation.py`, `data/cache_projectors.py`,
`data/narrow_rows.py` and `data/cell_pool.py`, and §6.6b):

- **`track_edited` is taken.** It is the column Review derives from the track
  corrections file (§6.2m, file table). The column for re-measured cells needs
  its own name; this tracker uses `mask_edited`.
- **A cell is removed from the numbers by a verdict layer, never by dropping
  its row.** Inclusion is the AND of the columns in
  `data_loading.VERDICT_LAYERS` through the one chokepoint
  `df_included_mask`; each layer defaults to pass when absent. Manual curation
  (`data/curation.py`, Segmentation's *Delete*) is the model: its own column
  `Curation_Pass`, a registered cache projector, a "Deleted by hand" step in
  Cell Gating's funnel, and its own ink in Segmentation's *Show why cells were
  removed* overlay (`review/features/image_browser/review_image/collect.py::EXCLUSION_LAYERS`,
  inks chosen by measurement: every pairwise CIE76 ΔE ≥ 31, §6.6b).
- **Every cache projector declares the columns it reads**
  (`register_cache_projector(fn, columns=...)`), because `data/narrow_rows.py`
  reads a well's Parquet cache for only the declared columns and runs the
  projectors on that narrow frame; an undeclared input fails open. Projectors
  are registered lazily in `review/features/registry.py::build_feature_registry`
  (`_lazy_projector`), and `tests/test_registry_build_stays_light.py` measures
  that the registry build stays cheap.
- **A projector so far only writes columns onto existing rows** (`track_join`
  "only merges … so the frame's rows and order are untouched"). The row cache,
  the Parquet cache, `narrow_rows`, `cell_pool` (which stores each cell's row
  index in its well's frame) and the memoised aggregates keyed on
  `rows_version` all assume a well's rows come from its CSV. Nothing yet adds a
  row. Row M0 exists because of this.
- **Three "deletes" would exist.** Segmentation's *Delete* excludes a cell by
  curation (its pixels stay); the track operation `delete` takes a cell out of
  tracking (its measurements stay); the new mask operation removes its pixels.
  The editor labels them apart: **Erase cell** (mask), **Remove from tracks**
  (track `delete`), and Segmentation's *Delete* is untouched.
- **A track has one parent, so merges are not representable** (§6.2m, *What
  tracking does not do*). A mask `merge` therefore keeps the links of `into`;
  each cell merged away is removed from the tracks as a track `delete` would
  remove it (its daughters become roots), and the report says so.
- **Writes**: JSON through `util.json_write.write_json_atomic`, every file to a
  staging name and renamed (§6.2m).
- **The viewer already has a place for an editor**: `TrackViewer` exposes
  `current_cell()` and `focused_track()` and "keeps an empty action row for an
  editor to fill" (§6.2m, *The track viewer*).
- **Phone layout is read in three modules only**: `_viewer_phone.py`,
  `_narrow_watch.py`, `_figure_phone.py` (§6.2m). A widget with a different
  form on a phone declares it with `widgets.form_registry.declare` (`CLAUDE.md`
  §3). The editor reads no phone state itself.
- **Removability is a roster**: the `Tracking` entry of `profiles/full.toml`
  lists every module that leaves with the feature. Tests that leave with it are
  named `tests/test_tracking_*.py`; a test of something that stays in every
  build is `tests/test_track_*.py`.
- **The Datasets tools carry tracking files**: `carry_track_files` copies the
  corrections file with the well's other tracking files, in-place
  Concatenate's `drop_track_files` deletes it, Validate & Repair reports each
  well's tracking state (`track_findings`), and round-trip bundles are never
  carried (§6.2m). A new file in `out/tracks/` must join each of these.
- **Settings**: the Motile Tracker location is the app setting
  `tracking/motile_python` (`core.app_settings`); the editor preference sits
  beside it as `tracking/editor`.
- **Repaints go through one fan-out**, `plot_orchestrator.redraw_every_scope`
  (`CLAUDE.md` §3). A mask edit that changes values on every page (D10) uses
  it, and bumps `rows_version` so no memoised aggregate is served stale
  (see `data/curation.py`'s row for when the bump is and is not right).

**Tests to read first**, for their shape: `tests/test_track_edits*.py`,
`tests/test_tracking_roundtrip*.py`, `tests/test_run_journal_reattach.py`
(the caller's-sequence test shape), `tests/test_track_feature_removable.py`.
List them with `ls tests | grep -i track`.

## 5. Rules for this work (from `CLAUDE.md`, the ones it will hit)

1. **Tests run through `scripts/test.sh` only**, never bare `pytest`
   (`CLAUDE.md` §2). A file list: `scripts/test.sh tests/test_x.py`. A
   full-app file: `scripts/test.sh tests/test_x.py -m ""`, one or two at a
   time. At most two workers if anything else is running.
2. **The guard family before every push** (list in `CLAUDE.md` §2), plus
   `ruff check .`, plus the files this touches. The full fast lane before
   opening the PR. UI tests run locally only, never in CI: run
   `scripts/test.sh --ui` when you touch a widget.
3. **Text measured in a figure:** this container's matplotlib font differs
   from CI's. Run layout tests also with
   `MATPLOTLIBRC=<empty dir holding an empty matplotlibrc>`.
4. **Every row needs a "break it" edit** (`CLAUDE.md` §7.7 #2, §7.8): name
   the wrong implementation that would still pass the test, make that edit in
   the tree, watch a test fail with an `AssertionError` that says why, revert.
   Record the edit in the row's notes. A row without one is not `done`.
5. **One test per user-facing piece drives the real entry point** (§7.6,
   §7.8 #3): the real builder, the real button, a real mouse event on the
   real view. Stubbed contexts may not invent attributes the app lacks.
6. **Degraded output is never indistinguishable from good output** (`CLAUDE.md`
   §7). Not measured is NaN with a marker, never 0. A refused operation is
   reported with a reason, never dropped.
7. **Never hardcode colours or pixel sizes**: `ui.theme.Colors` and tokens.
   The no-parent / no-daughter colours must pass the colour-blind checks the
   plates use (`tests/test_run_plate_is_colour_blind_safe.py` is the shape).
8. **No silent `except`**: `core.safe.swallow()` / `swallowed()` (they differ;
   §7.6 #4).
9. **Never block the UI thread**: re-measurement and bundle writing run in a
   worker; results cross threads by queued signal.
10. **Layering**: domain code (`review/domain/…`) is Qt-free; persistence is
    one module per on-disk block; new modules in the Tracking package follow
    the suffix rules (`*_compute.py` pure, `*_view.py` Qt builders,
    `controller.py` orchestration). `test_architecture_contracts.py`,
    `test_layering.py`, `test_a_module_lives_at_its_widest_use.py`.
11. **The feature stays one-line removable**: everything added here leaves
    with Tracking. `test_feature_removal.py`, `test_track_feature_removable.py`.
12. **Update this file in the same commit as each fix**, row state and
    evidence (`CLAUDE.md` §6.1 #2). Report progress from this file, not from
    memory.
13. **Name the new modules into the `Tracking` roster** of `profiles/full.toml`
    in the same commit that creates them, and name tests by the convention in
    §4 (`test_tracking_*` leaves with the feature, `test_track_*` stays).
14. **A shared reader has a blast radius** (`CLAUDE.md` §7.3 #5): rows E3/E4
    and M2 change what every page reads. List the hosts in the PR body and
    measure one.
15. **Docs in the same commit series**: ARCHITECTURE §6.2m rewritten (not
    appended to) and the manual's *Cell tracking* section in
    `_Docs/Markdowns/README_WellViewer.md`. No version numbers in either.

## 6. Specifications

### 6.1 The mask-edit file and its operations

File: `out/tracks/<WELL>_mask_corrections.json` (named so it does not end the way `<WELL>_edits.json` does: `tests/test_tracking_edit_path.py` holds every `_edits.json` name to the track corrections' one write path), found under any spelling of the
well label the same way `edits_path` finds `<WELL>_edits.json`. JSON object
`{"format": 1, "ops": [...]}`, written atomically, the same envelope and the
same `EditsFormatTooNew` / `EditsUnreadable` behaviour as the track file.

Every operation carries `id`, `op`, `fov`, `timepoint`, `frames` (the frame
checksum it was made on: `{timepoint: checksum}`), `source` (`"all-well"` or
`"motile-tracker"`), `batch`, `written_at`. Kinds:

| `op` | Keys | Meaning |
|---|---|---|
| `add` | `label` (int), `polygon` (list of `[x, y]` in full-frame pixel coordinates, ≥ 3 vertices) | A new cell, label `label`, filling the polygon. Takes overlapped pixels (D2). |
| `redraw` | `label`, `polygon` | Replace an existing cell's pixels with the polygon; same label, so its links stay. Takes overlapped pixels from others. |
| `delete` | `label` | Remove the cell's pixels. |
| `merge` | `labels` (two or more ints), `into` (one of them) | The listed cells become one cell, `into`. |
| `paint` | `label`, `rle` (run-length encoding of the cell's full mask in the frame, row-major) | The cell's pixels are exactly these; used by the round trip (R3), which returns arbitrary shapes no polygon describes. Creates the label if absent. |

Rules:

- **The new label is chosen when the operation is created and stored in it**,
  so a track operation can name the cell and the id never changes on re-read.
  It is one more than the largest of: every label in the original frame and
  every label any operation in the file has ever minted for that field-frame.
  **A label is never reused**, even after the cell that held it is erased,
  because a curation override (`(well, fov, tp, nid)`), a track operation or a
  saved selection may still name it. Applying an `add` whose label is already
  present is `not_applicable` with a reason.
- **Rasterisation is deterministic and specified**: a pixel belongs to the
  polygon when its centre is inside (even-odd rule). Implement with numpy (or
  `skimage.draw.polygon`, already a dependency: check `requirements.txt`) and
  test it against a hand-counted case, not against itself.
- **Order is meaning**, as for track edits: operations apply in file order,
  each judged against the frame the earlier ones left.
- **Refusal, not partial application**: a malformed op, a label that does not
  exist (for `delete`, `redraw`, `merge`), a polygon that rasterises to zero
  pixels, a stale frame: reported and changes nothing.
- A cell **emptied by another cell's polygon** (D2) is reported in the
  report's `emptied` list with the op that emptied it.

### 6.2 Effective masks, and the order mask edits and track edits apply in

1. Read the original label frame.
2. Apply the field-frame's mask edits → the **effective mask** and a
   `MaskEditReport` (applied / not applicable / stale / unknown / emptied).
3. Derive the cell set change: cells **removed** (deleted, merged away,
   emptied), cells **created** (`add`, `paint` of a new label), cells
   **reshaped** (`redraw`, `paint`, pixels taken by a polygon, the `into` of a
   merge).
4. Build the **effective link table** from the original links: rows of removed
   cells are taken out the way a track `delete` does (their daughters become
   roots); created cells get rows with **no parent** (D3); reshaped cells keep
   their links.
5. Apply the track edits (`apply_edits`) to that table. A track op may name a
   created cell; that is why step 4 runs first.

The one place this sequence runs is `track_store.load_well_tracks`, so every
reader (pages, viewer, bundle, projector) sees the same effective data. Its
memo key gains the mask-edit file (content, size, time), as the edits file is
keyed now.

### 6.3 Re-measurement of edited cells

The re-measured values are an overlay too (D5): computed from the effective
mask and the raw frames, held beside nothing on disk unless a measured need
appears, and carried onto the cells by a registered cache projector, as §4
describes. Three cases, each fitting the data layer's existing rules:

- **Removed cells** (erased, merged away, emptied by a polygon) keep their
  rows and are excluded by a new verdict layer, `MaskEdit_Pass` (0 = removed
  in the editor), added to `VERDICT_LAYERS`, to Cell Gating's funnel as its
  own step, and to Segmentation's *why removed* overlay with an ink measured
  against the others (§6.6b's ΔE rule). Absent reads as pass, like every
  verdict.
- **Reshaped cells** (redrawn, painted, pixels taken, the `into` of a merge)
  have their measurement columns overwritten in place by the projector, and
  `mask_edited = 1`. The projector declares, through `columns=`, every column
  it writes and reads, so a narrow read gets the edited values too.
- **Created cells** (`add`, `paint` of a new label) need rows the well's CSV
  does not have. How they enter the row cache without breaking the Parquet
  cache, `narrow_rows`, `cell_pool`'s row indices and the `rows_version` memo
  is row M0's design, decided and measured before M2 is built. The projector applies on every page
(D10). Mask editing needs the raw frames (D11). Call `process_microscopy._quantify_image_group` with the same
arguments the pipeline used, read from the run's `pipeline_info.json`; a
setting that cannot be recovered is a named shortfall, not a guess.

### 6.4 No parent / no daughter colouring

Computed from the **effective** link table (6.2 step 5), per field:

- **no parent**: a cell with no parent link, at any timepoint except the
  field's first.
- **no daughter**: a cell with no child link, at any timepoint except the
  field's last.
- a cell can be both (an isolated cell in a middle frame).

"First" and "last" are the field's first and last timepoints in the tracks
record, not the first and last frame currently on screen. Pure function in a
`*_compute.py`, tested on its own; the viewer and editor draw outline colours
from theme tokens, plus a legend saying what each colour means. Colour alone
is not enough: the cell card/tooltip names the state in words.

### 6.5 The editor

The editor fills the action row `TrackViewer` keeps for it (§4) with its entry
point, and opens as its own view. A new Qt view in the Tracking package (e.g. `editor_view.py`), built on
`QGraphicsView`/`QGraphicsScene` or on the existing `TrackViewer` painting,
whichever reuses more of `viewer_view.py` without making it harder to read;
decide by reading it, and say why in the module docstring. It shows one field,
one frame at a time, with frame stepping, the mask outlines coloured per 6.4,
and the cell ids.

Tools (one active at a time, keyboard shortcuts shown in the toolbar):

- **Draw**: click to place vertices; Backspace removes the last; Enter,
  a double-click, or a click on the first vertex closes; Esc cancels. While
  drawing, the polygon and the pixels it would take are previewed.
- **Redraw**: pick a cell, then draw; becomes `redraw`.
- **Erase cell** (mask `delete`), **Merge** (pick two or more, confirm; the
  links of `into` are kept, per §4), **Link** (pick a
  cell, step to an earlier frame, pick its parent → track `link`), **Cut**
  (pick a cell → track `cut`), **Remove from tracks** (track `delete`).
- **Undo / Redo** within the session, implemented as withdrawing / re-adding
  the operations by id (`withdraw_track_ops` and its mask twin).

Every operation is **previewed through the domain function before it is
saved**; a refusal is shown with its reason and nothing is written. Saving
goes through one controller writer per file (`apply_track_ops` and a new
`apply_mask_ops`), so every page refreshes the same way it does today.

### 6.6 Choosing the editor

Both actions exist wherever the Motile Tracker action exists today:
**Correct in All-Well…** and **Correct in Motile Tracker…**. A preference,
"Correct tracks in: All-Well / Motile Tracker", stored through
`core.app_settings` as `tracking/editor` beside `tracking/motile_python`, decides which is the primary action of the button; the
other is in its menu. Default: All-Well (it needs nothing installed). The
Motile Tracker action keeps its existing `disabled_reason`. A menu button
draws one arrow (`CLAUDE.md` §7.12).

### 6.7 The round trip

- **Sending (D8):** `write_bundle` writes the **effective** masks (6.2 step 2)
  and the effective links. The bundle records the ids of the mask and track
  operations applied when it was sent, so the return can tell whether local
  edits happened since (D13: refuse it).
- **Returning (D9):** `compare` diffs the returned masks against the
  **effective masks that were sent**, cell by cell: a label present only in
  the return → `paint` (new cell); present only in what was sent → mask
  `delete`; present in both with different pixels → `paint`. Link changes
  become track ops as now. All ops are stamped with `source:
  "motile-tracker"` and one `batch`, so a whole return can be withdrawn. The
  mask ops are applied before the track ops (6.2), and a new cell from the
  return starts unlinked unless the returned links link it.
- `WHY_MASK_CHANGED` and the whole-track removal go away; the docstring and
  ARCHITECTURE §6.2m say what happens now.

## 7. Rows

States: `todo`, `doing`, `done` (with the evidence and the break-it edit
named), `declined` (with the reason, here and at the site), `blocked` (with
what it waits on). Work them roughly in order; each group's rows depend on the
one before.

| Row | Item | State | Evidence / notes |
|---|---|---|---|
| S0 | Check out the branch `claude/in-app-track-editor` (§0), merge `origin/main` into it, and confirm the whole fast lane is green on it before changing anything, so later failures are yours | todo | |
| S1 | Domain: `review/domain/mask_edits.py`, `apply_mask_edits(mask, ops, frame_checksum) -> (mask, MaskEditReport)` for one field-frame, all five kinds of §6.1, refusal and `emptied` reporting. Pure numpy, input never mutated | done | `apply_mask_edits`, `rasterise_polygon`, `encode_rle` / `decode_rle` in `review/domain/mask_edits.py`; the rasterisation rule (pixel centre inside the polygon, even-odd, pixel-edge coordinates) and the RLE format (flat `[start, length, ...]` over row-major indices) are specified in its docstring; the report carries per-op `effects` (created / reshaped / removed) and the net sets for row E1. Tests: `tests/test_tracking_mask_edits.py`, hand-counted 8 x 10 fixture. Break-it: `<` to `<=` in the crossing test failed the triangle, bow-tie and edge-rule tests; letting a polygon take only background pixels failed 5 overlap / emptied / order tests; making every operation non-stale failed the stale test |
| S2 | Persistence: `review/persistence/mask_edits.py`, the file of §6.1 (path finding under any label spelling, atomic append and remove, format-too-new and unreadable errors), mirroring `review/persistence/track_edits.py` | done | `review/persistence/mask_edits.py`: `mask_edits_path`, `read_mask_edits`, `append_ops`, `remove_ops`, `op_problem`; `EditsFormatTooNew` / `EditsUnreadable` are the track file's own classes. The envelope key is `format_version`, as in the track file (§6.1 writes `format`; "the same envelope" was taken to rule). Tests: `tests/test_tracking_mask_edits_file.py`. Break-it: matching the stem without `canonical_well_label` failed the two spelling tests (a write landed beside `A1_mask_corrections.json`); naming the suffix `_edits.json` failed 4 path tests |
| S3 | Label choice: the largest label in the effective frame plus one, stored in the op at creation; applying an `add` whose label is taken is refused | done | `review.domain.mask_edits.next_label` / `minted_labels` (pure) and `review.persistence.mask_edits.mint_label(out_dir, well, fov, timepoint, original)`: one more than the largest of the original frame's labels and every label any operation of that field-frame names (add, paint, redraw, delete, merge, even a stale or refused one); a label stays taken after its cell is erased and is free again only when its operation is withdrawn. Tests in both files. Break-it: ignoring the operations failed 4 domain tests; reading `[]` instead of the file in `mint_label` failed 2 file tests. Note: `add` in the domain is refused with `REASON_LABEL_TAKEN` when the label is in the frame at that point |
| E1 | Effective data in `track_store.load_well_tracks`: the sequence of §6.2 (mask edits, then the cell-set change, then track edits); memo keyed on the mask-edit file too; `invalidate` covers it | done | `track_store._apply_mask_corrections` runs before `_apply_corrections` in `_build`: per field-frame an operation addresses it reads the archive's label image (`effective_mask.frame_index` / `read_label_frame`), applies `apply_mask_edits` with the archive's frame checksum, takes the removed cells out of the link table through the track `delete` engine (daughters become roots), gives created cells a row with no parent and a position (pixel-mean centroid plus the record's drift for that timepoint; NaN, not zero, without a drift entry), leaves reshaped cells' links alone; then the track operations apply to that table. `WellTracks.mask_ops` / `.mask_report` (`MaskReport`); `_Files.mask_edits` and the signature carry the mask file by content, size and time (`invalidate` drops the whole entry); `correction_notes` says stale and not-applicable mask operations. Tests: `tests/test_tracking_effective_data.py`, the caller's sequence: `mint_label` and `append_ops` write an `add`, `load_well_tracks` reads it (created cell, no parent, position 52.5 / 52.5), a track `link` naming it is written and applies. Break-its (all AssertionErrors): applying the track corrections before the mask ones fails that test (the `link` is not applied); dropping the mask file from the memo signature fails `test_the_memo_is_keyed_on_the_mask_file_and_invalidate_covers_it`; not adding the created rows fails the sequence test ("0 rows"); taking the drift out of a created cell's position fails the drifting-field test. Not done here: a reshaped cell's `corrected_*_px` is not recomputed from its new pixels (re-measurement, M1) |
| E2 | A cell removed by a mask edit leaves the tracks visibly: its daughters become roots, and the store's report names it (no silent drop) | done | `MaskReport.removed` (every removed cell), `.unlinked` (those that were rows of the tracks), `.orphaned` (their daughters, now track starts), `.emptied` (cell and the operation that emptied it); the daughters and the cell before the removed one are `track_edited`; `track_store.removal_notes` words it ("1 cell(s) of A01 were removed by mask corrections and left the tracks."). It is not a `correction_notes` problem, because the edit was applied as written. Tests: `test_a_deleted_cell_leaves_the_tracks_and_its_daughters_become_roots`, `test_reshaped_cells_keep_their_links_and_a_removed_cell_the_tracker_never_linked_is_only_reported`. Break-its: reporting no `unlinked` cells fails both with AssertionErrors; leaving the daughters pointing at the removed cell (rows dropped by hand, links untouched) fails the first, the second and the memo test |
| E3 | Effective masks for every Tracking reader: one function the viewer, the editor and the bundle all call (a sibling of `load_mask_array`, inside the Tracking feature) | done | `review/data/effective_mask.py` (Qt-free, in the `Tracking` roster of `profiles/full.toml` and its pinning test): `effective_frame(out_dir, well, fov, timepoint, original, *, schema=None, sep=None) -> EffectiveFrame(mask, report, problem)` and `effective_mask(...)` need no GUI context (a bundle writer passes the original it read); `load_effective_mask(ctx, cache, well, tp, fov, decode_errors)` is the `load_mask_array` sibling the viewer's `_film_load.load_frames` now calls. The store reads the same archive frames through `frame_index` / `read_label_frame` and applies the same operations. An operation made on a changed frame is stale and the original image comes back; a field token is matched normalised (`1` finds `001`). Tests: `test_effective_mask_is_the_edited_image_and_leaves_an_unaddressed_frame_alone`, `test_an_operation_made_on_a_changed_frame_is_stale_and_the_image_is_the_original`, `test_the_track_viewer_loads_the_edited_outline`. Break-its: `_film_load` back on `load_mask_array` fails the viewer test; judging a missing frame as unchecked fails the stale test. The bundle half is closed by R1: `test_the_viewer_and_the_bundle_see_the_same_pixels_of_an_edited_frame` (`tests/test_tracking_bundle.py`) compares `load_effective_mask` with the sent `labels.tif` frame, both of an edited frame. **Left:** the editor (U1) reading the same pixels; `editor_view.py` was not on the branch when R1 was written, so this row stays `doing` Closed: the editor reads `controller.frame_mask` → `_frame_masks.frame_mask` → `load_effective_mask`, the viewer's function; `test_tracking_bundle.py::test_the_editor_and_the_bundle_see_the_same_pixels_of_an_edited_frame` holds the editor's frame equal to the sent `labels.tif` frame (mutation: `_frame_masks.frame_mask` returning `load_mask_array`'s raw frame fails it with an AssertionError). |
| E4 | The other image pages draw edited outlines (D14): enumerate every reader of a label image in Review and route each through E3, or record why not | done | **The seam.** `review/data/mask_source.py` (stays in every build, Qt-free): `register_mask_source(edit, signature)`, `clear_mask_source()`, `edit_frame_mask(ctx, well, fov, tp, original)` (the original array itself with no source, no `ctx` or no image) and `mask_signature(ctx, well)` (`None` with no source or no corrections). Registered by `review/features/registry.py::_register_mask_source`, called from `build_feature_registry` beside the cache projectors, only when `registry.get("Tracking")` is present, cleared first on every build; the two hooks resolve `review/data/effective_mask_source.py` (new, in the `Tracking` roster of `profiles/full.toml` and its pinning test) on first call. Its `edit_frame` is a no-op without a corrections file (one directory listing and a `stat`), else it calls `effective_mask.effective_frame`, matching the operations by the page's timepoint and field in normalised form: Segmentation's combos hold `"1"` and `"1.5"`, not the archive's `001` / `01h30m`. **Readers, converted** (each calls `edit_frame_mask` on the array it decoded, so every existing `monkeypatch` of `load_mask_array` still works): Segmentation `review_image/renderer.py` (own decode path via `state.images.array(mask_ref)`; the cached frame's key gains `mask_signature` so saving a correction redraws, and outline, hover, delete and crop all read the edited `center`); Image Table, once, in `image_compose._load_mask_array`, which `controller.py`, `_hover_mfi.py`, `export.py` and `image_compose.py` (its 3 uses) all call, so the grid, the Binary views, the export, the movie and the hover MFI follow; Cell Browser `cell_browser/worker.py::compose_cell_rgb`; `review/data/cell_crop.py::load_cell` (its one caller is the Scatter cell viewer, `scatter/cell_viewer_view.py`); the track viewer already (E3). **Not converted, with the reason.** Playground `playground/controller.py:500`: its stored mask is the *reference* the live segmentation is compared against while tuning parameters (`"pipeline mask"`, line 825), and the pipeline would regenerate from the raw frame, never from edits, so the comparison must stay with what the run produced. `review/data/auto_threshold.py:364`: reads labels to sample cell and background intensities for suggested cut-offs, a number and not a drawing (the numbers are M2's). **Pixels versus the numbers beside them.** Which cell is under the cursor follows the edited mask everywhere (Image Table hover finds it in the mask it loads), but the value read for it does not: the Image Table's hover MFI (`mfi_frame`), Segmentation's hover readout, include map and exclusion reasons, the Cell Browser's captions and the Image Table's per-cell labels come from the well's row cache (`get_rows`), which **M2 will update** (until then a deleted cell has no outline but its row, and a created cell has an outline and no row). Tests: `tests/test_tracking_edited_outlines_on_image_pages.py` (real frame loader on the tracked dataset; Segmentation through the real panel, asserting the label array the painter receives and a redraw after saving; Image Table asserting the array and the painted outline pixels; Cell Browser and cell crop; each with the feature registered and with it absent), `tests/test_track_mask_source.py` (the seam with nothing registered). Break-its: the `edit_frame_mask` line removed from Segmentation fails with `assert (25, 100) == (0, 100)`; removed from the Image Table, the same; `mask_signature` dropped from the Segmentation cache key, the same (a stale frame); `register_mask_source` removed from the registry fails the `has_mask_source` assertion. **Hosts for the PR body (rule 14):** Segmentation, Image Table (grid, Binary mask / threshold views, mask-channel LUT pass, export, movie export, hover MFI), Cell Browser, Scatter's cell viewer (through `cell_crop.load_cell`). |
| M0 | Design, then measure: how a **created** cell's row enters the row cache (§6.3, third case) so that the Parquet cache, `narrow_rows`, `cell_pool`'s row indices and the `rows_version` memo stay correct. Write the design into this row before coding; if it cannot be done without changing one of those contracts, stop and ask the user | done | Design written in "M0 design" below the table (options, choice, per-contract requirements, what breaks, tests). No contract has to change, so no user decision is needed; M2 builds it and the conditions listed there are its acceptance tests. Evidence: the pandas experiment (1.1M rows x 35 columns) and the code reads quoted in the design. |
| M1 | Re-measurement of created and reshaped cells through `_quantify_image_group`, with settings read from `pipeline_info.json`; runs off the UI thread | done | `review/features/tracking/remeasure_compute.py` (Qt-free: `settings_from_pipeline_info`, `correct_frames`, `remeasure`, `RemeasureResult` with `refusal`, `shortfalls`, `not_in_image`) and `_remeasure_reads.py` (no ctx: `remeasure_field_frame(out_dir, in_dir, well, fov, timepoint, labels, wanted)`, `refusal_for(out_dir, in_dir, well)` for the D11 tooltip). Corrects the raw frames of `in/<WELL>.zip` with `process_microscopy._correct_image_group` and measures with `_quantify_image_group`, using the arguments recorded in `pipeline_info.json::execution_options` (every required key is named; a missing one refuses). Refused with a named reason: no sidecar or no `execution_options`; a nanowell run; flat-field `basic`/`empty_well` or background `empty_well` (the blank-well models are not stored); no `in/<WELL>.zip` (D11); no or ambiguous image group for the field and timepoint; frame size mismatch. Named shortfall, column NaN in every row: the focus column of a seeded-watershed run (its seed nuclei are not stored) and of a sidecar without `no_focus_metric`; a run that measured no focus has no focus column, as in the pipeline. `None` from the pipeline becomes NaN, never 0. Only the columns `_quantify_image_group` writes are produced (not tracking, smFISH or verdict columns): M2 decides those. The whole label image is quantified and the wanted rows kept, because shape and border columns read the whole image. It runs synchronously and holds no Qt state, so the caller (M2/U7) puts it on a worker. Evidence: `tests/test_tracking_remeasure.py` (22 tests), the key test builds a real well archive (with `.DS_Store` and AppleDouble members) and sidecar, runs the real `process_image_group` (classical segmentation) for two timepoints and requires every cell to re-measure to the pipeline's record, every column, exact and in order. Break-it, each watched fail with an AssertionError: dropping `shape_features` from the call (column list differs) and forcing the top-hat off (`dapi_total_intensity` 1323000.0 vs 1287720.0). |
| M2 | Projector onto every page (D10): `mask_edited` column, overwritten measurements of reshaped cells, created cells per M0; registered lazily, only with the Tracking feature, with its `columns=` declaration | done | `review/features/tracking/_mask_projector.py` (`apply_mask_edits_to_cache`, the registered projector; `plan_for`, the per-well memoised re-measurement, to be called on a worker by the editor; `refresh_well`, the one way to re-project a well after its edits change; `shortfall_notes`, the reasons M3 shows; `mask_edit_input_columns`, the `columns=` declaration `("MaskEdit_Pass",)`) and `mask_projection_compute.py` (Qt-free `project_mask_edits` on a frame and a `MaskPlan`). Registered first in `features/registry._register_cache_projectors`, and only when the registry has `Tracking`, so every verdict judges the edited and created cells. Cell sets come from `track_store.load_well_tracks(...).mask_report` (so a well with mask edits but **no tracking record shows none of them**), values from `_remeasure_reads.remeasure_field_frame` per field-frame, memoised until the edit file, the label archive, the raw archive, the sidecar or the cell sets change. Removed cells keep their rows with `MaskEdit_Pass` 0 (an existing column is kept and zeroed, never dropped). Reshaped cells: every numeric measurement column is overwritten with the re-measured value and `mask_edited` 1. Created cells: appended in place as the last rows, labels `n, n+1, ...`, `mask_edited` 1, `mask_created` 1, `Included` 1, identity copied from the cell's field-frame, NaN where unmeasured. **Decisions made here, for the user to see:** (1) a measurement column the re-measurement does not produce (the integer smFISH spot count, `dapi_*` when the run's fluor tokens omit it) is **NaN on a reshaped cell, never the old value** (the count was made inside the previous outline; not re-counted); the same rule gives every measurement column NaN when the raw frames are absent (D11), with the reason in `shortfall_notes`. (2) `mask_edited` is 1 for reshaped and created cells and 0 for removed ones (they carry `MaskEdit_Pass` 0); the column, `mask_created` and `MaskEdit_Pass` exist only on a frame whose well has applied edits (absent reads as none, like every verdict). (3) The well summary stays the CSV's: `summarize_frame` leaves created rows out and the three columns are in `PROJECTED_COLUMNS`, so **`cells_upper_bound` undercounts an unheld well by its created cells** (M0's "add the created count" was not built: it would make the data layer read the mask edits; the bound only picks a pooling path). (4) A frame that already has `mask_edited` is not projected again (the overwritten values cannot be restored); `refresh_well` drops and re-reads it. Evidence: `tests/test_tracking_mask_projector.py` (18 tests, real `AppState`, registry, Parquet cache and `get_rows`/`narrow_rows`; the dataset is `tracked_dataset` with raw images and a sidecar whose run corrected nothing, so the expected numbers are counted by hand: a 3 x 3 redraw inside a 1000 square gives area 9, mean 1000.0, total 9000.0, centroid (23.0, 11.0); a 6 x 6 add on background 100 gives area 36, total 3600.0, centroid (52.5, 52.5)). The required test: a mask `delete` takes the cell out of the values the histogram's collector `_all_fluor_values_filtered` returns, exactly one value gone, the row kept, and the narrow read agrees. Also: reshaped values overwritten, old outline's numbers NaN, untouched cells unchanged, created row with NaN where unmeasured and `mask_created`, dtypes (no new `object`, integers given integers stay integers), same row label after eviction and in a narrow read, Parquet and summary untouched, refused duplicate label, no raw images gives NaN with the reason, undo returns the original frame exactly, `rows_version` bumped by refresh and not by a load, registration only with Tracking and first, and the M4 case left for this row (a `MaskEdit_Pass` column in a file is applied by the narrow read only because of the declaration). `test_row_cache_writers.py` now sees row growth (`df.loc[new_label] = row`, rostered with its reason) and `test_row_cache_readers.py` rosters the two readers. Break-it, each watched fail with AssertionError: the projector returning at once failed 9 of 18 (the delete test on the histogram values: the collector still returned the removed cell's value; the redraw, created-cell, refused-duplicate, no-raw-images and undo tests too); registering it with `columns=None` failed the narrow-read tests ("a narrow frame never enters the row cache": the read fell back to the whole frame) and the declaration test; overwriting every row instead of the cell's own failed `test_every_cell_a_redraw_did_not_touch_keeps_exactly_the_values_it_had` (`area_px` differs) while the redraw-value test alone stayed green, which is why that test exists. Not run: the full lane, the UI lane. **Left for later rows:** the editor's apply step must call `plan_for` on a worker and then `refresh_well` and `invalidate_stats_cache` (U7); the pages' "edited" notes and the NaN reasons on screen (M3). |
| M4 | The `MaskEdit_Pass` verdict layer for removed cells: `VERDICT_LAYERS`, Cell Gating's funnel step, the *why removed* overlay's roster and a measured ink, the hover readout's phrase | done | `MaskEdit_Pass` added to `data_loading.VERDICT_LAYERS` (second, after `Curation_Pass`), to `gating_compute._FUNNEL_LAYERS` as "Removed in the track editor", to `collect.EXCLUSION_LAYERS` as "removed in the track editor" (the hover readout reads that label), ink `theme.Colors.exclusion_mask_edit` `#8CA50A` (nearest ink CIE76 ΔE 35.4 across the 13 layer inks, the kept and focused outlines and both size-class inks; relative luminance 0.33). Pinned by `test_exclusion_layers_overlay.py` (reason map, hover phrase, exact ink, and the existing ΔE >= 31 / luminance >= 0.28 / outline tests at unchanged floors), `test_cell_gating_funnel.py` (own step, counted once, "not applied" when the column is absent), `test_curation_has_its_own_column.py` and `test_cell_gating_optimises_on_the_cells_the_plots_count.py` (rosters now 12). Break-it: removing `MaskEdit_Pass` from `VERDICT_LAYERS` fails `test_every_layer_the_chokepoint_ands_is_named` (the overlay names a layer inclusion no longer applies) and `test_the_chokepoint_and_the_export_rule_name_the_layer`, both with AssertionErrors. **Left for M2:** the `tests/test_narrow_rows.py` case. A narrow read takes only the verdict columns some projector *declares* (`narrow_rows.verdict_columns`), not every `VERDICT_LAYERS` column the file holds, so a `MaskEdit_Pass` column placed in a well file is excluded by the full read and silently missed by the narrow one until the M2 projector declares it. I wrote that test, watched it fail for exactly that reason (full excluded cell 26, narrow excluded nothing), and removed it, since it can only pass once the projector's `columns=` declaration exists; it is this row's own break-it (drop the declaration, see the narrow read include an erased cell). |
| M3 | The edit is visible: pages showing edited cells say so (caption or badge); a saved edit whose raw frames are gone gives NaN with the reason, never stale or zero values (D11) | done | **Mechanism reused:** the figure-level notice `plot_style._apply_grouping_notice`, which every plot's `apply_export_style_to_current` runs (so the page list is the set of plots, not a roster). New seam `review/data/mask_source.py::register_edit_notice` / `edit_notice(ctx)` (cleared with the mask source), registered by `registry._register_mask_source` only with Tracking; its half is `review/features/tracking/_mask_notice.py::edit_notice`, reading `_mask_projector.built_plan` (memo only, never measures) and `notes_of` (the sentences `shortfall_notes` returns, now sharing one function). Text: `Includes cells edited in the track editor (1 removed, 1 reshaped, 1 created; well A01).` and, with raw frames gone, a second line `Edited cells are NaN, not zero, where they could not be measured. 2 edited cell(s) of A01 have no measurements: <reason>.`. It names the dataset's edited wells, not one figure's wells. **Not done, stated:** the image pages (Segmentation, Image Table, Cell Browser) carry no edit caption; they draw the edited outlines (E4) but have no shared notice mechanism, so each needs its own line (open for the user: add them in a later row?). **E4 item, `auto_threshold.py:364`: not routed, open question for the user.** It runs from the pipeline's end (no `ctx`, no edits, Qt-free) and from Cell Gating's Auto-threshold button; it samples cell and background intensities from the run's masks for a suggested cut-off, so an edit can shift it only by the few cells it touches. Routing it would need a `ctx` and well plumbed into a shared pipeline function; I judged it should not apply but this is the user's decision. Tests: `tests/test_tracking_edited_cells_are_stated.py` (5, real registry, state, row cache and `apply_export_style_to_current`: exact text for removed/reshaped/created, raw frames absent gives NaN and the reason line, unedited dataset no notice, withdrawal clears it, no registration none). Break-it: dropping `edit_notice(ctx)` from `_apply_grouping_notice` failed 3 of 5 with `assert [] == ['Includes ce...']`. |
| M5 | The image pages say so too (user's answer, 2026-12-08: "Yes, caption each"): Segmentation's status line, the Image Table and the Cell Browser's count label carry the same sentence the plots do when they show a well with mask edits, from the one `mask_source.edit_notice` | done | **Seam.** `mask_source.edit_notice(ctx, wells=None)` now takes the wells a page shows (the registered hook and `_mask_notice.edit_notice` accept `wells`; `None` keeps M3's every-edited-well behaviour for plots) and `edit_notice_line(ctx, wells)` joins the lines for a one-line surface. **Choice, as asked:** each image page names only the wells it shows, since it knows them (a plot cannot). **Surfaces:** Segmentation, the end of `_review_image_status` for the selected well (`review_image/renderer._edit_notice_suffix`, after the scan-shortfall suffix, so it is also inside the rich-text branch); Image Table, the Generate status line for the wells in the grid (`image_table/image_compose.edit_notice_clause`, called by `generate_status_message`); Cell Browser, the count label (`_update_count`) for the wells of the loaded cells, which now word-wraps. **Refresh:** each text is recomputed at every redraw, recount or Generate from the plans the projector holds, so saving or withdrawing an edit shows at the page's next refresh; the Image Table's line is as current as its grid, which is not redrawn by an edit either. No push-refresh of an open page exists because the editor's write path (U7) is not built; whoever builds it calls `refresh_well` and the page refresh. Tests: `tests/test_tracking_edited_cells_are_stated_on_image_pages.py` (7, each page built by `build_page`, exact sentences, unedited none, withdrawn clears, other-well none, feature absent none). Break-its, each a real AssertionError: removing the suffix from Segmentation, `edit_notice_clause` from `generate_status_message`, or the suffix from the Cell Browser count failed that page's test; passing `wells=None` instead of the page's wells failed each page's only-the-wells-it-shows test. |
| M6 | Auto-threshold follows the edited masks (user's answer, 2026-12-08: "Use edited masks"): `review/data/auto_threshold.py`'s label sampling goes through `mask_source.edit_frame_mask` when run from Review; the pipeline's own call, which has no edits, is unchanged | done | **Traced:** `review/data/auto_threshold.py` is a Review-side sibling; the pipeline imports only `pipeline/auto_threshold.py` (via `auto_threshold_pass`), so no shared code needed a `ctx`. Its only live caller is `cell_gating/controller.py::_AutoThresholdWorker` (a QThread); `apply_auto_thresholds_to_pipeline_info` calls it with no hook. **Seam:** `compute_auto_thresholds(..., mask_edit=None)`, called as `mask_edit(well, fov, tp, labels)` on each decoded label image before `sample_cell_and_bg` (`_well_of` names the well from the target: the label, or `A01` from `A01_out.zip`); the worker passes `lambda ...: edit_frame_mask(ctx, ...)`. The hook reads files and plain dataset fields, no Qt, so it is safe on the worker thread. Tests: `tests/test_tracking_auto_threshold_follows_mask_edits.py` (5; a fixture of four 5 x 5 cells, GFP 1000 except nucleus 2 at 5000, background 100: unedited pool of cell means `[1000, 5000, 1000, 1000]` with 4 background pixels of 100, nucleus 2 deleted gives `[1000, 1000, 1000]` and 3 background pixels, each threshold equal to rounded Otsu of its own pool; both the zip walk and the well-label walk; the no-hook path equals an identity hook and is unchanged by a saved edit and a registered source; the hook receives `("A01", "001", "00h00m", (64, 64))`; and through the real `_AutoThresholdWorker` with the feature registered (6 samples) and without (8)). Break-its, each an AssertionError: removing the `mask_edit=` argument from the worker fails the worker test (`assert 8 == 6`); removing the hook call from the loop fails the unit tests (`[1000.0, 5000.0, 1000.0] == [1000.0, 1000.0, 1000.0]`). |
| M7 | A saved or withdrawn mask edit reaches every page at once (D10), not only when the well is next read: the controller's mask writers (`apply_mask_ops`, `withdraw_mask_ops`) build the well's plan on a worker (`_mask_projector.plan_for`) and then call `refresh_well` and redraw through the one fan-out, so the re-measurement never runs on the UI thread. Found by the W1 docs pass: nothing in the app called `refresh_well` or `plan_for` | done | `controller._refresh_after_mask_write` (both mask writers end in it) is `_refresh_after_write` and then `_reach_every_page`: the plan is built on a worker (`run_off_thread` running the new `_mask_projector.prepare`), and its landing, on the window's thread, calls `refresh_well(..., keep_plan=True)` (new keyword: the store and plan are not dropped, so nothing re-measures on the UI thread), then `tr_refresh_well`, then `plot_orchestrator.redraw_every_scope`, then the services `review_image.refresh` (Segmentation status) and the new `cell_browser.refresh_count`. Bookkeeping on `TrackingState` (`mask_request`, `mask_latest`, `mask_bridges`, none stored): a landing under an older request for the well is dropped, `adopt` (a dataset change) forgets the newest requests, a closed window does nothing, and no editor is held. With no Qt application the steps run inline. **Decisions, for the user to see:** (1) the **Image Table's Generate status is not refreshed** (it is a message about a grid already generated; only a new Generate recomputes it); (2) a failed plan build is logged and the landing still re-projects (the plan is then built where that runs, i.e. on the window's thread, in the failure case only); (3) track-only writes (`apply_track_ops`) do not take the new path. Evidence: `tests/test_tracking_mask_edit_reaches_every_page.py` (9, through the real writers; nothing calls `refresh_well`, a redraw or a page refresh itself): a saved edit changes the histogram collector's values (one value fewer, hand-checked) and the figure's notice (`Includes cells edited in the track editor (1 removed, 1 reshaped; well A01).`) with no reload and the held frame is unchanged when the writer returns; the recorded thread of `_build_plan` is not the main thread and every `refresh_well` is on it, build before refresh; Segmentation's real status line and the Cell Browser's real count label gain and lose the notice on save and on withdraw; withdraw returns the original values; two quick saves refresh once and show both; a landing after `adopt` does nothing; an editor closed and deleted mid-build leaves the Tracking page's refresh intact; no Qt application runs inline; a refused op starts nothing. Break-its (each an AssertionError / pytest-qt TimeoutError, restored): dropping `_reach_every_page` from the writer timed out the first test; running the plan inline on the window's thread failed 3 (`the writer returned before anything was re-measured`, refresh counted 2 not 1, refresh after adopt); replacing `redraw_every_scope` with `pass` failed `every plot is repainted once` (`[] == ['every scope']`); removing `review_image.refresh` or `cell_browser.refresh_count` from the landing's services timed out the page's test. The three sentences that described the gap (ARCHITECTURE's refresh_well and `_refresh_after_write` paragraphs, README's *Other pages follow*, W1's note) now describe this.
| M8 | *Discard corrections* removes a field's outline corrections as well as its track corrections (user's answer, 2026-12-08: "Throw away both"), asking first and naming how many of each it removes | done | `_roundtrip_controller.RoundTrip.ask_discard` (the menu item's slot) reads the field's saved track operations (store) and outline operations (`field_mask_op_ids`: `<WELL>_mask_corrections.json`, field compared normalised, so field 002 is untouched), asks through `QMessageBox.question` (default *No*; title `Discard corrections?`) with `discard_question`, and on Yes calls `discard_corrections(well, fov, ids, mask_ids)`: track operations through `withdraw_track_ops` first (one may name a created cell), then outline operations through `withdraw_mask_ops` (so M7's every-page refresh follows). The item is offered when the field has either kind; the sentence counts both (`2 track corrections and 3 outline corrections of A01 · field 001 were discarded.`); a field with no outline operation keeps the earlier wording. **Decisions, for the user to see:** the question always names both counts, including `0`; the order is tracks then outlines, so a failure of the outline file is said after the track corrections already went (`2 track corrections of A01 · field 001 discarded, but the outline corrections could not be: ...`); a stale or refused outline operation still in the file is discarded with the rest. Evidence: `tests/test_tracking_discard_removes_outlines.py` (5), through the real menu item, real `apply_track_ops` / `apply_mask_ops` writers and a `QMessageBox.question` replacement that records its text: the exact question (`... removes 2 track corrections and 3 outline corrections of this field. Other fields are not touched ...`), both files lose field 001's operations and keep field 002's (1 and 1), the erased cell is back in field 001's effective mask and field 002's stays erased, the status sentence, *No* removes nothing, the discard reaches the other pages (`refresh_well` called once, `MaskEdit_Pass` 0 count falls to field 002's one cell), an outline-only field is offered and says `0 track corrections`, an unwritable mask file is said. The three tests in `tests/test_tracking_edit_path.py` that press the item now answer the question. Break-its (restored): handing only the track ids to `discard_corrections` failed 4 of 5 (`field 002's outline correction survives`: `['001', '002'] == ['002']`); dropping the field filter in `field_mask_op_ids` failed the exact-question test and the other-pages test (`got 0`). README (*Cell tracking* paragraphs on Discard) and ARCHITECTURE (*Track corrections, and the one write path*) describe it.
| C1 | No parent / no daughter compute of §6.4, with first/last exemptions, from the effective links | done | `review/features/tracking/link_state_compute.py` (`field_bounds`, `link_states`, `states_by_cell`); `tests/test_tracking_link_states.py` pins a middle-frame isolated cell as both, the first frame never no-parent, the last never no-daughter, a division as neither. Break-it: bounds taken from the rows held instead of the record (the first frame on screen) fails `test_the_ends_are_the_fields_and_never_the_frames_on_screen` with an AssertionError. (plan was: a middle-frame isolated cell is both; the first frame's cells never "no parent"; break-it: exempt the first frame shown on screen instead of the field's first) |
| C2 | Colouring in the existing viewer and the editor, theme tokens, a legend, the state in words on the cell card; colour-blind safe | done | Viewer half done: tokens `track_no_parent`, `track_no_daughter`, `track_no_parent_no_daughter` in `ui/theme.py` (with `cell_outline` for linked; worst pairwise CIEDE2000 21.5 under deuteranopia, floor 18, `tests/test_tracking_link_inks_are_colour_blind_safe.py`); outline in the frame, filmstrip and relative cards (`viewer_view._paint(..., state)`), a legend section (`TrackLinkLegend`), the state in words in the frame caption, the frame's and each thumbnail's and card's tooltip; `tests/test_tracking_link_state_viewer.py`. Break-its: `_show_frame` always drawing the linked ink fails `test_the_picture_the_viewer_shows_and_its_thumbnail_carry_the_state_s_ink`; the legend swatches all in the linked ink fails `test_the_legend_names_every_state_with_its_swatch_in_that_ink`. **Editor half (row U1):** the editor draws every outline and id through `viewer_view.link_ink` / `LINK_INKS` and shows the viewer's own legend (`viewer_view.make_legend`, extracted from the viewer so the colours are named once), the state in words under the picture on hover; `tests/test_tracking_editor.py`. Break-it: drawing every outline in the linked ink failed the per-state ink tests. |
| U1 | Editor view, read-only first: one field, frame stepping, coloured outlines, cell ids, built through the real builder | done | `review/features/tracking/editor_view.py` (`TrackEditor`, a non-modal `QDialog` registered `_tr_editor`; `open_editor(ctx, well, fov, timepoint=None)`; `add_entry(ctx, viewer)`) and the pure `editor_compute.py` (outline pixels, inks, centres, unlinked-cell state, stepping). **QGraphicsView, not the viewer's painting**, because the viewer paints a fixed window around one cell into a `QLabel` (outlines only that cell, no pixel coordinates) while the editor draws the whole field, outlines every cell, zooms, and U2+ must turn a click into a label-image pixel; the docstring says so. Masks come from `controller.frame_mask` (the E3 seam, row U7). Opened by *Correct … in All-Well…*: `tab_view` sets `RoundTrip.editor_opener`; the viewer's empty action row now holds *Edit in All-Well…* (`_tr_viewer_edit_btn`). A cell with no row in the links is drawn as no parent and no daughter under the first/last exemption (D4 'whatever the cause'). Desk only (D12): `_viewer_phone.editing_reason()` is the one layout read; the entry is disabled with 'Editing needs the desk layout' and `open_editor` says it in the status line instead of opening. After a write the controller's refresh redraws an open editor on its frame. Tests: `tests/test_tracking_editor.py` (9, through the real menu action, the real entry button and the real writer) and `tests/test_tracking_editor_compute.py` (7, hand-counted). Break-its: every outline in the linked ink failed 3 tests (the unlinked and the first-frame created cells and the per-state inks); an unlinked cell read as linked failed 2; dropping the editor refresh in `_refresh_after_write` failed 2 (timed out waiting for the new cell). Not done here: the page note for phone (row U8), the Correct menu entry's own phone reason (it is in `RoundTrip._editor_reason`, a round-trip module) |
| U2 | Draw tool (vertices, Backspace, Enter / double-click / first-vertex close, Esc), with the overlap preview | done | `review/features/tracking/editor_tools_view.py` (`EditorTools`, the Qt half, attached to `TrackEditor`; the canvas hands it presses, double-clicks and keys through `_Canvas.handler`) and the pure `editor_tools_compute.py`. Tests: `tests/test_tracking_editor_tools.py` (22, real `qtbot.mouseClick` / `mouseDClick` / `keyClick` on the real canvas viewport at positions the *test* computes with `mapFromScene`, asserting the operation read back from the file and the effective mask's pixels) and `tests/test_tracking_editor_tools_compute.py` (9, hand-counted on a 6 x 8 frame). **Coordinates:** the scene is the label image at one unit per pixel from its top-left corner, which is the file's `[x, y]` pixel-edge unit, so the scene point under the pointer *is* a vertex; `snap_vertex` rounds it to the nearest pixel corner (x along columns, y along rows) and refuses a point more than half a pixel off the picture. The test draws an 8-wide, 4-tall rectangle at `(30,30)-(38,34)` and asserts `polygon == [[30,30],[38,30],[38,34],[30,34]]` and that the effective mask's label 9 is exactly `[30:34, 30:38]`. The `add` label is `mint_label` over the *original* frame (label 9 where the frame's largest is 8). Close by Enter, a double-click, or a click within `theme.Spacing.md` of the first vertex; a click on the vertex just placed is not a second point; Backspace, Esc, a click off the picture and a step to another frame are tested. The live preview (from three vertices) paints the covered pixels, those over other cells in the `warn` ink, and says in words how many pixels, whose, and which cells would be emptied (D2); the same is said after saving. Break-its (all AssertionErrors): `+ 1` on the x of `snap_vertex` failed 9 tests; swapping x and y failed 9; Backspace a no-op failed the Backspace test |
| U3 | Redraw, Delete cell (shipped as **Erase cell**), Merge | done | `review/features/tracking/editor_tools_view.py` (`EditorTools`, the Qt half, attached to `TrackEditor`; the canvas hands it presses, double-clicks and keys through `_Canvas.handler`) and the pure `editor_tools_compute.py`. Tests: `tests/test_tracking_editor_tools.py` (22, real `qtbot.mouseClick` / `mouseDClick` / `keyClick` on the real canvas viewport at positions the *test* computes with `mapFromScene`, asserting the operation read back from the file and the effective mask's pixels) and `tests/test_tracking_editor_tools_compute.py` (9, hand-counted on a 6 x 8 frame). Redraw picks a cell (highlighted in the accent) and then draws; the op is `redraw` with that label and its links are untouched (the cell is still `linked` after). Erase cell saves a mask `delete` and no track op. Merge picks two or more cells (a second click on a picked cell drops it), shows an in-window *Merge* / *Cancel* pair (no dialog) and saves nothing until *Merge* or Enter; `into` is the first cell picked and its links stay. Break-it: `into=labels[-1]` failed both Merge cases; the Erase and Redraw tests pin the op dicts and the pixels |
| U4 | Link, Cut, Remove from tracks, through `apply_track_ops` | done | `review/features/tracking/editor_tools_view.py` (`EditorTools`, the Qt half, attached to `TrackEditor`; the canvas hands it presses, double-clicks and keys through `_Canvas.handler`) and the pure `editor_tools_compute.py`. Tests: `tests/test_tracking_editor_tools.py` (22, real `qtbot.mouseClick` / `mouseDClick` / `keyClick` on the real canvas viewport at positions the *test* computes with `mapFromScene`, asserting the operation read back from the file and the effective mask's pixels) and `tests/test_tracking_editor_tools_compute.py` (9, hand-counted on a 6 x 8 frame). Cut and Remove from tracks save a track `cut` / `delete` of `[fov, timepoint, label]`; Link picks the child, *keeps it chosen while the frame is stepped*, and the next cell clicked is the parent (`link` with both frames' checksums); the test cuts cell 5, links it back to cell 3 one frame earlier and sees it `linked` again. Nothing relinks by itself (D3). Break-it: also cancelling a Link's pick on a frame step failed the Link test |
| U5 | Preview and refusal: every op previewed before saving; a refusal shown with its reason and nothing written | done | `EditorTools._commit` is the one exit: it calls `preview_mask_ops` / `preview_track_ops`, and unless every id is applied it shows `Not saved: <reason>.` in the editor's message line and writes nothing. Tests: a three-collinear-points polygon ("Not saved: The shape covers no pixel of this frame.", file absent, vertices kept) and a Link whose parent is in the same frame ("...not at an earlier timepoint than the child"). Break-it: removing the refusal check from `_commit` failed both with AssertionErrors (the message read `Added cell 9.` and `Linked cell 6 ...`: the controller's own refusal had written nothing but the editor had claimed success) |
| U6 | Undo / Redo by withdrawing and re-adding ops by id | done | `editor_tools_compute.History` and `EditorTools.undo` / `redo` (buttons, Ctrl+Z, Ctrl+Shift+Z or Ctrl+Y): undo withdraws the last edit's operation ids through `withdraw_mask_ops` / `withdraw_track_ops`, redo writes the *same* operation dicts (same ids) again after a preview; a new edit empties redo; the history is per opened field. Tests: add, undo, redo gives the same id, label and polygon and the same 32 pixels; a track cut then a mask erase undone in reverse order across both files, and a fresh edit disables Redo. Break-it: undo that only pops the history failed both. **D11 (row U8's mask-tool half) was built here too:** without `in/<WELL>.zip` the four mask tools are disabled with the reason as tooltip and in the editor's note, the track tools work (`test_without_the_raw_images_...`; break-it: tools always enabled failed it); U8 stays `todo` for the phone half and its own page note |
| U7 | `apply_mask_ops` / `withdraw_mask_ops` controller writers, refreshing every view as `apply_track_ops` does | done | In `review/features/tracking/controller.py`: `preview_mask_ops(ctx, well, ops, *, cache=None) -> MaskEditReport`, `apply_mask_ops` (same signature; saves only what the preview reports applied, returns the preview's report), `withdraw_mask_ops(ctx, well, ids) -> int removed`, the editor's helpers `frame_stamp(ctx, well, fov, timepoint)` (the `frames` of an op) and `frame_mask(ctx, well, fov, timepoint, *, cache=None)`. The ONLY callers of `review.persistence.mask_edits.append_ops` / `remove_ops` (rows added to `tests/test_tracking_edit_path.py`'s roster, by function name, with the reason). The pure half is `mask_preview_compute.preview` (group by field-frame, join the reports in the list's order; an op the writer's `op_problem` would refuse is declined with its sentence; a frame with no label image declines its ops with `REASON_NO_FRAME`). **Seam for E1/E3:** `_frame_masks.frame_mask` is the original label image (`load_mask_array`, primed by a channel scan) with the frame's *saved* mask ops applied through `apply_mask_edits`, because the store does not apply them yet; E3 replaces its body with the effective-mask function. Tests: `tests/test_tracking_mask_ops.py` (13, exact values on the J13 fixture's 5 x 5 labels). Break-its: writing `ops` instead of the applied ones failed 5 tests (stale, refusal, writer sentence, missing frame, refresh order) with AssertionErrors and one ValueError; `frame_mask` ignoring the saved ops failed 4 (the cell still drawn after its delete, the order test, the 16-pixel overlap, the withdraw restore) |
| U8 | Desk only (D12): in phone layout the action is disabled with the reason as tooltip and page note; and the mask tools are disabled without raw frames (D11) | done | **D12 (built partly in U1, finished here):** `_viewer_phone.editing_reason()` is the one layout read; the viewer's *Edit in All-Well…* button and `editor_view.open_editor` (U1) used it, and this row added the two entries U1 left: `RoundTrip._editor_reason` returns it first, so the *Correct … in All-Well…* menu action is disabled with the reason as its tooltip and the Correct button's tooltip is the reason while All-Well's editor leads; `controller.refresh_status` appends it to the page's status line (`_tr_status`) as the page note; `build_correct_button` follows `phone_layout` (`_viewer_phone.follow`) to rebuild the menu and the note, so switching phone and desk with the page open updates both. Test: `tests/test_tracking_editor_is_desk_only.py` (through `_phone` of `test_tracking_fits_a_phone.py`, the real builder at phone size): action disabled with exactly 'Editing needs the desk layout' as tooltip, button tooltip and status line carry it, triggering the action and calling `open_editor` open no `_tr_editor` and say the reason once; leaving phone layout re-enables it and the note goes, and a press opens the editor; entering again disables it. The viewer's entry button on phone is `tests/test_tracking_editor.py::test_on_a_phone_the_entry_is_disabled_...` (U1). **D11 half** (built in U6): `EditorTools.mask_reason` / `editor_tools_compute.raw_frames_reason`, test `tests/test_tracking_editor_tools.py::test_without_the_raw_images_the_mask_tools_are_disabled_with_the_reason_and_the_track_tools_still_work` (the four mask tools disabled with the exact reason as tooltip and in the editor's note, key D does not arm, track tools still work). Break-it: `_editor_reason` ignoring the layout (`if False and desk_only`) failed the new test with `assert (not True)` on the action's `isEnabled()`. Decision stated, not silent: the Motile Tracker action stays enabled on a phone (open question for the user). An editor window already open when the layout turns to phone is left open. |
| P1 | The preference of §6.6 and both actions on the button; the menu button draws one arrow | done | `tracking/editor` (`_roundtrip_controller.editor_preference` / `set_editor_preference`, default All-Well), set by the *Correct tracks in* segmented control on the page's Display panel, section *Corrections* (`controls.py`, registry `_tr_editor_seg`; written through `TrackingStore._write_editor`, which rebuilds the menu). It was first two checkable *Default editor:* menu entries; `tests/test_a_menu_holds_commands_only.py` and `tests/test_one_way_to_pick_several.py` refuse a setting in a menu, so it moved. The menu leads with the preferred editor's action; *Correct … in All-Well…* is disabled with "The in-app editor is not built yet." until the editor sets `RoundTrip.editor_opener`. The button stays an instant-popup menu button, so "primary" is the first menu entry and the button's tooltip. `tests/test_tracking_editor_choice.py` drives the real control; break-it: the store not calling `set_editor_preference` failed `test_choosing_motile_tracker_on_the_data_page_stores_the_setting_and_makes_it_lead` with an AssertionError (None == 'motile-tracker'). One arrow: `test_the_button_still_draws_one_arrow_with_either_editor_leading` |
| R1 | Sending: `write_bundle` writes effective masks and records the applied op ids | done | `bundle_compute._effective_labels` passes every frame of the field through `effective_mask.effective_frame` (out dir = `write_bundle(out_dir=...)`, default the folder of `out_zip`) and records the **applied** mask ids (`report.applied`, sorted) as `mask_op_ids`; `write_bundle` no longer takes `mask_op_ids`. `track_op_ids` stay the caller's. D13 compares like with like: `_return_controller.current_edit_ids` (what `send_field` and the return check both call) now counts only the ids the store's `edit_report.applied` / `mask_report.applied` name, so a stale or not-applicable operation on file at the send is on neither side, and `roundtrip_compute.edit_ids` matches a mask operation's field token normalised (`2` is `002`) as `effective_frame` does. A frame whose mask file has a `problem` (newer format, unreadable, archive unreadable) refuses the send with that sentence plus "so field <fov> cannot be sent." and writes nothing. Tests in `tests/test_tracking_bundle.py`: `test_an_edited_mask_is_in_the_bundle_s_labels_pixel_for_pixel_and_its_id_is_recorded` (exact pixels), `test_a_stale_operation_is_not_sent_and_its_id_is_not_recorded`, the normalised-token test, `test_a_field_whose_mask_file_cannot_be_used_is_refused_and_nothing_is_written` (newer, unreadable); in `tests/test_tracking_return_notice.py`: `test_an_operation_that_was_not_applied_when_the_field_was_sent_neither_is_recorded_nor_refuses_the_return`. Break-its: sending the archive's labels (`_scatter` without the effective stack) failed four bundle tests with AssertionErrors on array equality (the edited frame still held cell 1: 25 pixels != 0); counting every id of the mask file in `current_edit_ids` failed the stale-operation return test. The two earlier notice tests that wrote a mask operation on a cell that does not exist (label 3 at frame 1, `not_applicable`) were recording the old "every id" rule; `_own_mask_op` now deletes cell 2 there, which applies |
| R2 | Returning: `compare` / `to_ops` diff against the effective masks sent, and emit `paint` / `delete` mask ops plus track ops, one batch | done | `roundtrip_compute.compare` diffs the returned label stack against the bundle's own `labels.tif` (what was sent, never the archive), frame by frame: a label only in the return is a new cell (`MaskPaint` in `mask_added`; its label is the returned value less its frame's `index * node_id_base` when that is a valid nucleus id nothing in the field-frame holds, else `review.domain.mask_edits.next_label` over the sent frame, the well's mask operations and the labels already given out in this return, and the cell is marked `renumbered` and the summary says so), only in what was sent is an erased cell (`mask_erased`), in both with different pixels is a redrawn cell (`mask_redrawn`, run-length encoded by `encode_rle`). A cell the graph lost with its pixels still in the frame stays a track `delete`; an erased cell gets no second operation. A link to a new cell is a track `link` to the label it was given. `to_ops` orders mask `delete`, mask `paint` (redrawn, then added), then the track operations, every one `source` `"motile-tracker"` and one `batch`; `split_ops` separates the two writers' lists. Tests: `tests/test_tracking_return.py` (hand-counted run lengths in the worked example, one case per label rule, the mask operations run through `apply_mask_edits` reproduce the returned frames exactly), `tests/test_tracking_return_notice.py` (through the real page). Break-it: reading the sent labels from an archive-like stack instead of `labels.tif` failed both `test_the_diff_is_against_the_labels_that_were_sent_not_against_the_archive` (`mask_erased` held a cell the user never erased) and `test_a_cell_erased_before_sending_that_the_editor_draws_again_is_a_new_cell_not_a_redrawn_one` with AssertionErrors; minting without the labels already given out in the return failed `test_two_new_cells_in_one_frame_never_share_a_label_even_when_one_was_chosen_here` (4 != 5). **Waits on U7** for the end-to-end write: `ReturnOffer.apply` hands the mask operations to `controller.apply_mask_ops(ctx, well, ops)` (or `ReturnOffer.mask_writer`), which does not exist yet; with neither, Apply refuses with a named sentence and writes nothing. A track operation that names a created cell is applied only once E1 makes the store see created cells. `write_bundle` records the sent operation ids as `track_op_ids` and `mask_op_ids`; the effective masks themselves are R1 |
| R3 | Decision 8a reversed: `WHY_MASK_CHANGED` and whole-track removal removed, docstrings and ARCHITECTURE rewritten; a return sent before later local edits is refused with a named reason and an offer to discard it (D13) | done | Code done: `WHY_MASK_CHANGED`, `mask_changed`, `mask_tracks`, `_mask_tracks` and the "will be deleted because a mask was changed" sentence are gone (`test_the_module_no_longer_has_the_whole_track_removal_of_decision_8a`); `roundtrip_compute.py`'s docstring describes what happens now. D13: the bundle manifest records `track_op_ids` / `mask_op_ids` of the field at sending (`write_bundle`, `_roundtrip_controller.send_field`); `roundtrip_compute.edits_since` refuses a return when any mask or track operation of the field was added or withdrawn since, at the offer (`load_and_compare(current_ids=...)`, a failure-severity notice "The corrections are out of date." with no Apply, Discard offered by its close symbol) and again when Apply is pressed. A bundle that recorded no ids (written before this) is not refused. Tests in `test_tracking_return.py` and `test_tracking_return_notice.py` (track or mask operation added after the send, an edit made while the notice is up, an operation withdrawn after the send, the ids the manifest records). Break-its: `_refuse_edited` made a no-op failed `test_an_edit_made_while_the_notice_is_up_refuses_apply_and_writes_nothing_of_the_return`; `send_field` recording no ids failed `test_a_bundle_records_the_ids_of_the_operations_the_field_had_when_it_was_sent` and `test_an_operation_withdrawn_since_the_send_refuses_the_return_too`. **Docs (row W1):** ARCHITECTURE.md §6.2m's *The round trip with Motile Tracker* is rewritten: its opening no longer says All-Well has no editor of its own and describes the two editors and the `tracking/editor` preference; the bundle bullet says `labels.tif` is the effective mask stack and the manifest records `track_op_ids` / `mask_op_ids`; *The return* bullet describes the diff against the sent `labels.tif`, `paint` / `delete` mask operations, mask-before-track application and the notice's `Masks:` sentence; a new bullet states the D13 refusal (`edits_since`, *The corrections are out of date.*, no Apply, Discard offered); *What no longer exists* says a changed mask becomes a mask correction. *What tracking does not do* no longer says an edited mask is not accepted. README_WellViewer.md's *Correcting tracks with Motile Tracker* lost 'never imports a mask' and its 'whole track is deleted' paragraph, its notice description gained the `Masks:` sentence, and it states the D13 refusal. Grep over ARCHITECTURE.md, README_WellViewer.md, `review/` and `pipeline/` for `no track editor`, `decision 8a`, `whole-track`, `WHY_MASK_CHANGED`, `never imports a mask`, `because a mask was changed`, `mask_tracks` finds none (the one remaining `decision 8a` is `review/domain/track_edits.py:237`, an unrelated earlier tracker decision about operations that do not cover their frames); the tests that encoded 8a (`test_tracking_return.py`, `test_tracking_return_notice.py`) were rewritten around D9 |
| R4 | `ReturnOffer` and the round-trip summary describe mask edits in words ("3 cells redrawn, 1 added") | done | `roundtrip_compute.mask_words` / `summary`: the notice reads e.g. "A01 · field 001: 1 link removed, 2 links added. Masks: 3 cells redrawn, 1 added, 2 erased." (noun on the first clause only, each count left out at 0, renumbered new cells named), and `ReturnOffer.apply`'s result sentence says what was saved, e.g. "5 corrections applied to A01 · field 001 (1 cell redrawn, 1 added)." (counted from the operations the writers reported applied). Tests: the parametrised `test_summary_counts_are_digits_...` and `test_apply_writes_exactly_the_five_operations_...`. Break-it: dropping the `Masks:` sentence from `summary` fails the worked-example summary and every notice test that reads its text |
| X1 | Removability: everything leaves with the Tracking feature; the mask-edit projector is registered only when Tracking is in the build | todo | `test_feature_removal.py`, `test_track_feature_removable.py` |
| X3 | Every new module in the `Tracking` entry of `profiles/full.toml`; test names follow §4's convention | todo | `test_track_feature_removable.py` by profile and by deletion |
| X4 | The Datasets tools handle `<WELL>_mask_corrections.json` as they handle `<WELL>_edits.json`: `carry_track_files` copies it, `drop_track_files` deletes it, Validate & Repair's `track_findings` reports it | done | `pipeline.track_tables.mask_corrections_path` names the file (so Datasets, which stays in every build, never imports Review); `datasets/core/track_files.py` copies it in `carry_track_files` (byte for byte, after the edits file, before the record) and lists it in `_KINDS`, which is what `drop_track_files`, `track_file_names` and so `track_findings` (`tracks_record_missing` names it, `tracks_orphan` counts it) read. `tests/test_tracking_edit_path.py` needed no roster row: `_mask_corrections.json` does not contain `_edits.json`. Tests: `tests/test_track_mask_corrections_files.py`. Break-it: dropping it from the carried path functions failed the carry and Merge plates tests; dropping it from `_KINDS` failed the drop, in-place Concatenate and Validate tests, all with AssertionErrors |
| X2 | Guards and budgets: guard family green, complexity and line budgets not raised (extract instead) | todo | |
| W1 | ARCHITECTURE §6.2m rewritten for mask edits, effective data, colouring, the editor and the round trip (its file table gains the mask-edits file; *The round trip* no longer says "All-Well has no track editor of its own"; *What tracking does not do* no longer says accepting an edited mask is not done; the removable roster lists the new modules); §5.6's module table and §6.6b's layer list gain `MaskEdit_Pass` | done | ARCHITECTURE.md §6.2m rewritten into one description (no fragments left from M2, M3, M6, U8, E4): the opening paragraph says what track and mask corrections are; the file table gains `<WELL>_mask_corrections.json` (and says why its name does not end `_edits.json`); new paragraphs *Mask corrections* (the five operations, rasterisation rule, label minting, merge, the three deletes, stamping), *Effective data* (the four-step order, `MaskReport`, memo key, `effective_mask.effective_frame`), *Link states* (first/last exemption, the four inks, legend and words); the store paragraph names the mask file in its key; *Mask corrections on every page* gains the re-measurement refusals; new *Edited outlines on the image pages* (the `mask_source` seam, readers converted and the two left alone with reasons) replaces the dangling '§ above' reference; the viewer paragraph no longer says its action row is empty; *Track corrections, and the one write path* gains `preview_mask_ops` / `apply_mask_ops` / `withdraw_mask_ops`, and says that the mask writers also call `_reach_every_page`, which re-projects the well and repaints every page once the plan is built on a worker (row M7); new *The editor* (entries, `QGraphicsView` reason, the seven tools with keys, Undo/Redo, `_commit`, `Not saved:`); *The editor is desk only* states the D11 mask-tool disabling; *The round trip* and *What tracking does not do* per R3; *Datasets tools* name both corrections files; *Tracking is removable* lists `effective_mask.py`, `effective_mask_source.py`, `domain/mask_edits.py`, `persistence/mask_edits.py` and that `mask_source.py` stays (checked against `profiles/full.toml`'s `Tracking` paths); the guard row for the corrections write path names both files; the two directory trees list the new modules; §5.6's `data_loading` and `curation` rows gain `MaskEdit_Pass` and a row for `effective_mask.py` / `effective_mask_source.py` / `mask_source.py` is added; §6.6b names all fourteen `EXCLUSION_LAYERS` (it said ten and omitted `Curation_Pass`) and the track editor's layer and ink. Tests: `tests/test_doc_version_sync.py` and the other tests that read ARCHITECTURE.md, run with `ALLWELL_TEST_WORKERS=1`. Break-it: not applicable to prose; the stale-concept greps listed under R3 are the check |
| W2 | Manual: the *Cell tracking* section of `README_WellViewer.md` describes the editor, its tools and shortcuts, the colours, the preference and the changed round trip | done | README_WellViewer.md, *Cell tracking*: new section *Correcting tracks and cell outlines in All-Well* (how to open the editor from **Correct tracks** and **Edit in All-Well…**, the **Correct tracks in** choice on Display ▸ Corrections, what the editor shows, the link-state colour table with the first/last exemption, the seven tools with keys D, R, E, M, L, C, X, Undo Ctrl+Z, Redo Ctrl+Shift+Z / Ctrl+Y, `Not saved:` refusals, overlay and withdrawal, no raw images, desk only, other pages following); *Correcting tracks with Motile Tracker* rewritten (the stale 'no track editor of its own' sentence and the 'never imports a mask' paragraph gone, the `Masks:` notice sentence, D13 refusal); the tracking files list and output tree gain `<well>_mask_corrections.json`; the Datasets paragraph and *What tracking does not do* updated; the Install section's pointer reworded. Every quoted string was grepped against the code (`SHORTCUTS`, `HINTS`, `EDITING_NEEDS_DESK`, `ENTRY_TEXT`, the menu labels in `_roundtrip_controller.rebuild_menu`, the control label in `controls.py`, `roundtrip_compute.LEAD` / `STALE_LEAD` / `mask_words`, `editor_tools_view` messages, `link_state_compute.WORDS`). Break-it: not applicable to prose |
| V1 | Every-page render test run with the editor reachable (`scripts/test.sh tests/test_every_page_renders.py -m ""`, about 33 minutes) | todo | |
| V2 | A fresh-eyes review of the pushed diff (`CLAUDE.md` §7.3, *On self-review*), findings fixed or declined here | todo | |
| V3 | Reconciliation (`CLAUDE.md` §6.1 #6): re-read §2 and §6 against the tree, every decision and every spec line, before opening the PR | todo | |
| V4 | Open the PR against `main` with the `minor` label; delete this file in the PR that closes its last row and say so | todo | |
| F1 | (V2 review, High, reproduced) A label freed by Undo is minted again, and a saved link that named it attaches to the new cell, breaking D3 and "a label is never reused": `next_label` counts only the mask file's labels, and a withdrawn `add` frees its label. Mint so that no label any corrections file (mask or track), curation override or the archive has ever named is handed out again; `test_tracking_mask_edits_file.py:285` pins the defect and must be rewritten around the report | done | Design: three sources, all in `review/persistence/mask_edits.py::mint_label`. (1) A per-field-frame high-water record `label_high_water` (`{fov: {timepoint: largest label}}`) in the mask corrections envelope: `append_ops` raises it, `remove_ops` raises it to cover the ops it is about to drop (so a file written before the record existed is covered too) and never lowers it; chosen over scanning alone because only a persisted mark survives the withdrawal of the very op that named the label, and the envelope is preserved key-for-key and a newer-version file is never rewritten. (2) Every cell triple `[fov, timepoint, label]` in the track corrections file's ops for that frame (`domain.named_cells`, recursive so an unknown future key is read too), which covers a link, cut or delete whose label the archive or the mask file no longer has. (3) Every label a curation override names for the well's frame, read raw so a row with a stale fingerprint still counts. Redo rewrites the same op with the same label and mints nothing, so it cannot collide. Tests: `test_tracking_mask_edits_file.py::test_a_label_is_not_reused_after_its_cell_is_erased_or_after_its_operation_is_withdrawn` (rewritten; it asserted 4 after the withdrawal, which pinned the defect), `…high_water_mark_is_per_field_frame_and_covers_a_file_written_before_it_existed`, `…a_label_a_track_edit_or_an_override_names_is_never_minted`; `test_tracking_editor_tools.py::test_a_label_freed_by_undo_is_not_given_to_the_next_cell_a_saved_link_named_it` drives the reviewer's sequence through the real Draw tool and Undo key (second cell is 10, shown unlinked). Two existing envelope-equality tests now expect the record. Break-it: with `review/domain/mask_edits.py` and `review/persistence/mask_edits.py` reverted to the base, the tools test fails `assert 9 == 10` and the file tests fail on 5 vs 4, 8 vs 4, 13 vs 4; restored, all pass |
| F2 | (V2, High, reproduced) The editor stays open across a dataset change and writes its next edit into the new dataset, judged against a frame it never showed: a dataset load must close (or reset) the editor | done | `controller.tr_on_dataset_loaded` calls `TrackEditor.dataset_changed` on the window registered `_tr_editor` (hides it, drops its field, half-drawn shape, picks, undo history, any frame in flight); `EditorTools` also records the data folder when a field is opened and `_commit`, `undo` and `redo` refuse (message line, nothing written) when the loaded dataset's folder is another. The load hook is the only dataset-change path (`load_controller` fans `on_dataset_loaded` out; nothing else assigns `data_dir`). Evidence: `tests/test_tracking_editor_tools.py::test_loading_another_dataset_closes_the_editor_and_nothing_is_written_there` (a half-drawn shape on dataset 1, `tr_on_dataset_loaded` on dataset 2: editor not visible, no vertices, no undo, Enter writes no file in either dataset) and `::test_an_edit_attempted_after_the_dataset_moved_under_an_open_editor_writes_nothing`. Break-its: removing the `dataset_changed` call failed the first (AssertionError, editor still visible); removing the guard from `_commit` failed the second (AssertionError, the file was written into dataset 2) |
| F3 | (V2, Medium, reproduced) Deleting `<WELL>_mask_corrections.json` (D5's way back to the original) leaves every page saying cells were edited: `_mask_projector._MEMO` survives a re-read and a dataset load, and `built_plan` trusts it. The notice must come only from a plan whose files still match | done | `built_plan` compares the plan's files (edit file, label archive, raw archive, sidecar: name, size, time) with the files now and shows no plan when one changed or went; `plan_for` drops the entry when no edit applies; a dataset change drops other datasets' plans. Pinned by `test_tracking_edited_cells_are_stated.py::test_deleting_the_corrections_file_and_reading_the_well_again_leaves_no_notice_on_the_plot` and `::test_a_notice_is_not_drawn_from_a_plan_whose_file_has_gone_even_before_the_well_is_read_again`, and `..._on_image_pages.py::test_a_deleted_corrections_file_read_again_leaves_no_notice_on_the_cell_browser` (Segmentation and the Image Table read the same `mask_source` seam). Break-it: with the file comparison and the `plan_for` drop removed, those three fail (the plot still draws `Includes cells edited ...`; the Cell Browser count keeps the sentence) |
| F4 | (V2, Medium, reproduced) The editor's D11 check and the re-measurer disagree: the editor looks only for `<in_dir>/<WELL>.zip` (so `in/A1.zip` disables the mask tools for a well the re-measurer can read), and never asks `_remeasure_reads.refusal_for`, so with unrecoverable settings the tools stay enabled and every edited cell is NaN. One predicate for both; the tools disabled with that reason. Also the editor tests' J13 fixture is in the refused case, so no editor-driven test re-measures: at least one must | done | `EditorTools.refresh_availability` asks `_remeasure_reads.refusal_for(out_dir, in_dir, well)` (unchanged; it already calls `well_archive`, so `in/A1.zip` counts for A01, and `settings_from_pipeline_info`) and `editor_tools_compute.mask_tools_reason` words it (`Drawing and erasing cells is not possible: <refusal>.`); `raw_frames_reason` is gone. `refusal_for` reads one small JSON file and lists `in/`, no frame, so it runs on every frame without a cache. The shared `_open` helper of `tests/test_tracking_viewer.py` now writes recoverable `execution_options` (`write_recoverable_settings`, `settings=False` for the refused case), so the editor tests' mask tools are enabled. Evidence in `tests/test_tracking_editor_tools.py`: `test_a_well_archive_under_another_spelling_of_the_label_enables_the_mask_tools` (`in/A1.zip`), `test_settings_the_re_measurer_cannot_recover_disable_the_mask_tools_with_its_exact_reason` (no `execution_options`, archive present: four mask tools off with the reason as tooltip and note, track tools on), the rewritten missing-archive test, and `test_a_saved_redraw_re_measures_the_cell_from_the_raw_pixels_counted_by_hand` (Redraw cell 2 as the 3 x 3 square at rows 22 to 24, columns 10 to 12: the page's frame reads `area_px` 9, `gfp_mean_intensity` 1000.0, centroid (23, 11), where the old outline gave 25). Break-its: the old `<in_dir>/<WELL>.zip` check failed 3 tests (A1.zip, no-settings, missing-archive text); `refusal = ""` failed 2 (no-settings, missing-archive) |
| F5 | (V2, Medium, mechanism reproduced) Cells next to an edit keep values the edit changed: `qc_region_area` reads the union of the label image, so a neighbour's value changes while its pixels do not, and only edited cells are re-measured. Re-measure every cell of an edited field-frame and overwrite the values that changed | done | the plan re-measures every cell of each edited field-frame (removal, reshape or creation) in the effective and the original label image from one reading of the raw frames, and keeps for untouched cells only the columns that differ (`MaskPlan.neighbours`), written without `mask_edited`; where the frame cannot be measured their `qc_region_area` is NaN with a note (`neighbours_unmeasured`). `test_tracking_mask_projector.py::test_an_add_beside_a_cell_changes_that_cells_region_area_to_the_hand_counted_value` (cell 2: 25.0 to 50.0, two touching 5 x 5 squares, `mask_edited` 0), `::test_without_the_raw_images_the_cells_beside_an_edit_have_no_region_area_rather_the_old_one`, `::test_a_delete_alone_is_measured_too_so_its_neighbours_are_judged_and_unmoved_ones_keep_their_values` (the fixture has no two cells close enough for a delete to move a neighbour, so a delete's changed value is not hand-counted). Break-it: dropping the `neighbours` write leaves 25.0 (`assert 25.0 == 50.0`). Not decided, put to the user: whether neighbours whose value an edit changed get a marker (none now), and NaN versus keeping the old value when they cannot be measured (NaN now) User's answers, 2026-12-09: neighbours whose values an edit changed carry no marker ("No marker"), and a neighbour that cannot be re-measured shows NaN with the note ("Blank with a note"), both as built. |
| F6 | (V2, Low, inferred) `_mask_projector._MEMO` is written under a per-well lock and iterated by `forget` under the global lock, so a concurrent insert can raise during iteration | done | every read, write and iteration of `_MEMO` (`plan_for`, `built_plan`, `forget`, `forget_other_datasets`) takes `_LOCK`, which is only ever taken innermost (inside a well's lock, never the reverse), so there is no ordering to deadlock on; the well's lock serialises only the build. `::test_every_touch_of_the_memo_holds_its_lock` swaps the memo for a dict that asserts the lock is held on each touch; with the write's `with _LOCK` removed it fails. No threaded stress test: a race on dict iteration is not reproducible on demand, so the lock-held assertion is the guard |
| F7 | (V2, Low, inferred) After every save the store re-decodes each label frame any mask operation of the well addresses, on the UI thread (`_refresh_after_write` → `apply_tracks_to_cache`); unmeasured | todo | measure on a well with many edited frames; fix or decline with the number |
| F8 | (V2, Low, inferred) M7 repaints the plots, the Segmentation status and the Cell Browser count, but not the Image Table's or the Cell Browser thumbnails' outlines, which stay stale until those pages render again | todo | an open Image Table redraws its outlines after a save, or the row declined with the reason |
| F9 | (V2, Low, inferred) `_mask_projector._effective_labels` passes the sidecar's `schema`/`separator` to `frame_index` with no fallback to the record's `filename_schema`/`filename_sep`, which `effective_frame` and the store both have | done | `_labels` resolves schema and separator through `effective_mask.filename_parameters` (the helper `effective_frame` uses, now public). `::test_a_sidecar_without_schema_and_separator_is_read_as_the_store_reads_it`: the redraw is measured as 1000.0 / area 9 with no `schema`/`separator` in the sidecar. Break-it: reading them from the sidecar alone gives NaN (`assert (nan == 1000.0)`) |

### M0 design: how a created cell gets a row

**Question.** A created cell (a new label the CSV does not have) must be a row on every page (D10). Everything below the pages assumes a well's rows are its CSV's rows.

**What each contract actually does (read, with the file that decides it).**

- *Parquet cache* (`data/parquet_cache.py`): `write_cache` is documented "frame must be the CSV's own parse", fingerprinted on the CSV (and parser version); `well_summary` strips projector columns (`PROJECTED_COLUMNS`) for the same reason. Nothing projected ever reaches it. Created rows therefore must never be written to it. Appending them after the read, as a projection, leaves it untouched.
- *`narrow_rows`* (`data/narrow_rows.py`): reads the Parquet columns, runs every projector on a one-well scratch context (`_detached`, a plain dict cache) and **returns its local `frame` variable**, not `cache[label]`. `data_loading.load_and_project` likewise returns the local `frame` (its comment says so). So a projector that *replaces* the cached object (`cache[label] = bigger`) is silently lost on both paths; a projector that grows the frame **in place** is seen by both.
- *`cell_pool`* (`data/cell_pool.py`): stores `df.index.to_numpy()` values (the scatter collector, `scatter/_pooled.py`) and maps back with `df.loc[idx]`, on the full frame or a narrow one alike. Pools are closed and rebuilt on every draw (`close_previous_pools`). So the labels of existing rows must not move, and a created row's label must be the same in the full and the narrow frame.
- *`rows_version`* (`core/dataset_state.py`, `note_rows_changed`): bumped on every change of what a cached frame holds; `tests/test_row_cache_writers.py` enumerates writers from the AST (`df[col] = ...`, `.loc/.iloc[...] =`). It must **not** bump on first load (that strands every other well's memo, see `curation.apply_curation_to_cache(note_change=...)`), only when the edit set changes after the frame is held.
- *Summaries* (`well_summary.n_rows`) feed `cell_pool.cells_upper_bound` and `lineplot/controller.py:973`; they describe the CSV, so they undercount by the number of created cells.

**Options considered.**

1. **A. Append in place, as a projection (chosen).** The Tracking projector, after writing verdicts and overwrites, deletes any rows it appended earlier and appends the current created cells at the tail of the held frame: labels `n, n+1, ...` where `n` is the CSV's row count, in a deterministic order (field, timepoint, label). Created rows are marked (`mask_created = 1`, absent otherwise) so the previous set can be found and stripped; `Included = 1` and the verdict columns are written explicitly, and every measured column the re-measure cannot produce is NaN (D11: not computed, never 0). Parquet and summaries are untouched; `narrow_rows` and `load_and_project` see the rows because the object is the same; indices of CSV rows never move; an evicted well comes back with the same rows because the projector re-appends the same set in the same order.
2. **B. Replace the cached frame object** with a concatenation. Equivalent result, but it changes `load_and_project` and `narrow_rows` to return `cache[label]` after the projectors, and anyone holding the old frame (the gating worker, a view) keeps a stale object. Needs two contract edits for no gain over A. Rejected unless A's thread problem (below) cannot be met.
3. **C. A sidecar frame of created cells that readers union in.** Every reader of `get_rows` (scores of them) would have to know; the failure when one does not is silent (the cell is missing from that page). Rejected.
4. **D. Write created cells into the CSV or the Parquet cache.** Violates D5 (edits are an overlay; deleting the edit file returns the original) and "frame is the CSV's own parse", and a CSV rewrite changes the fingerprint and discards them anyway. Rejected.
5. **E. Created cells exist only in the editor and the track table, not in any page's data.** Needs no row at all, but contradicts D10 ("on every Review page"). Only the user could choose it; not recommended.

**Measured (scratch pandas, 1.1M rows x 35 columns, one machine).** Growing the held frame in place with `df.loc[n] = {...}` keeps the object (`id` unchanged) and takes 0.17 s; `pd.concat` of one row takes 0.125 s (new object); truncating the tail back with `drop(index=..., inplace=True)` takes 0.19 s. Two side effects that matter: **every integer column becomes float64** (`Included` and a count column both did), and the index stops being a `RangeIndex`. `DataFrame._update_inplace` does it in 0.016 s but is private API and is not proposed.

**What A needs, per contract (these are M2's acceptance tests).**

- *Parquet / summaries:* nothing; a test that a held frame with created rows leaves `read_cached(path)` identical and the summary file unchanged.
- *`narrow_rows`:* the projector must append to whatever columns the frame has (a narrow frame has few), taking values from the edit overlay by column name, and must not need the full set; test that the narrow frame and the full frame have the same row count and the same labels for created rows, and that `narrow_rows` returns them (the projector runs inside `run_projectors` on the scratch cache).
- *`cell_pool`:* test through the real scatter collector that a created cell's index maps back through `df.loc[idx]` to the right nucleus id, and that evicting and re-reading the well gives the same labels.
- *`rows_version`:* the edit controller calls `note_rows_changed()` and `dataset.cache.remeasure(label)` (the budget must count the new rows) after the projection when the edit set changes; the registered-projector path does not bump. Add the new write shape (row growth and truncation, not a column write) to `tests/test_row_cache_writers.py`, which today cannot see it. Test: a memoised aggregate before and after creating a cell differs, and does not change after an unrelated well's load.
- *dtype:* decide per column, in M2, between float upcast (what pandas does) and an explicit cast back; an upcast `Included` or count column must still read as the same numbers (`pd.to_numeric(...).eq(1)`); a test builds a frame with int columns, appends, and asserts the old rows' values and that no column silently became object.
- *`cells_upper_bound` / `lineplot` totals:* add the well's created count to the summary's `n_rows` so "upper bound" stays true; test with a created cell on a held and an unheld well.

**What could break and is not covered by the above.**

- *Threads.* The gating worker reads and rewrites held frames off the GUI thread. Growing a frame reallocates every column; a reader mid-pass could see torn data. Curation's scalar writes share this risk in a milder form. Mitigation to decide in M2 and test: the editor applies a mask edit only while no gating pass runs, or builds the grown frame and swaps it (option B's two edits). I have not measured a race; this is inferred from the code, not observed.
- *Other tools reading the CSV directly* never see created cells: smFISH apply-global (`smfish/worker.py`) rewrites the CSV from its own read, so a created cell gets no spot count (blank), which that code reports as "never counted"; the export service and anything else that reads frames through `get_rows` does see them. Say so in M3's note.
- *A re-run of the pipeline* changes the CSV: a created label may then exist in the CSV. The projector must refuse a created label already present (the S1 `frame_checksum` refusal covers the mask; add the same check on the row side) rather than duplicate a key.
- *`record_fov_verdict`* runs after the projectors and so sees created rows; a created label cannot collide with an existing one if the refusal above holds.

**Decision needed from the user:** none, unless they prefer option E (created cells not on other pages), which this design does not recommend.


## 8. Counts

Derived from §7's rows when this file was last edited: 51 rows; 41 `done`,
0 `doing`, 0 `blocked`, 10 `todo`. Recount from the table whenever you edit a
row; if this line and the table disagree, the table is right and this line is
the bug.
