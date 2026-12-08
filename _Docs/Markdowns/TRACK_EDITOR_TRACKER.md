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
- **This is a stacked pull request.** It is based on the branch
  `claude/admiring-mendel-yb7z2c`, whose pull request (#1408, *remote
  single-cell tracking*) adds the whole Tracking feature and was still open
  when this tracker was written. The work goes on its own branch,
  `claude/in-app-track-editor`, created from `claude/admiring-mendel-yb7z2c`.
- **Retargeting condition, to be copied into the PR body when it is opened:**
  *this pull request targets `claude/admiring-mendel-yb7z2c` rather than
  `main`; once #1408 merges, retarget this one to `main` before merging it.*
  Before merging, check the base; after merging, verify a file this PR added
  is on `main` with `git cat-file -e origin/main:<path>` (`CLAUDE.md` §6,
  stacked PRs). If #1408 has already merged when you start, base the branch on
  `main` instead and drop the condition.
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
   (a polygon), delete a cell, merge two cells, and redraw a cell. A drawn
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

## 3. Open questions for the user — ask before the row that needs the answer

`CLAUDE.md` §7.11 #2: excluding or narrowing a user-visible behaviour is the
user's decision, not yours. These were not settled when this tracker was
written. Ask each one **before** starting the row it blocks, with the
recommendation and what each answer would compute, and record the answer in
the row's notes. Do not build the recommended answer silently.

| Q | Question | Recommendation | Blocks |
|---|---|---|---|
| Q1 | Do re-measured values of an edited cell reach **every Review page** (histograms, plate heatmaps, gating…), or only the Tracking pages? | Every page, through a cache projector registered only when the Tracking feature is in the build, so a deleted cell does not linger in a histogram while the viewer shows it gone. Every page then shows the shortfall marker of row M3. | M2, M3 |
| Q2 | When the raw frames (`in/<WELL>.zip`) are not on this machine, can a user still edit masks? | Yes. Area and shape are re-measured from the mask; every intensity column of an edited cell is **not measured** (NaN, never 0), and the page says so (row M3). | M2 |
| Q3 | Is the editor offered in **phone layout**? | No: editing by clicking vertices needs a pointer. In phone layout the action is shown disabled with the reason as its tooltip and in the page's note (*"Editing needs the desk layout"*). | U8 |
| Q4 | What happens when a returned Motile Tracker bundle was sent **before** further local edits were made? | Refuse the return with a named reason, offering to discard it, rather than merging two divergent edit histories. | R3 |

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
13. **Docs in the same commit series**: ARCHITECTURE §6.2m rewritten (not
    appended to) and the manual's *Cell tracking* section in
    `_Docs/Markdowns/README_WellViewer.md`. No version numbers in either.

## 6. Specifications

### 6.1 The mask-edit file and its operations

File: `out/tracks/<WELL>_mask_edits.json`, found under any spelling of the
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
  as the largest label in the effective frame plus one, so a track operation
  can name the cell and the id never changes on re-read. Applying an `add`
  whose label is already present is `not_applicable` with a reason.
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

Created and reshaped cells are re-measured; removed cells are dropped. The
re-measured rows are an overlay too (D5): computed from the effective mask and
the raw frames, cached beside nothing on disk unless a measured need appears,
and projected onto the cells frame by a cache projector. Each row carries
`track_edited = True` (column name to settle when writing; it must be one
column, documented in ARCHITECTURE). Scope of the projector: Q1. Missing raw
frames: Q2. Call `process_microscopy._quantify_image_group` with the same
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

A new Qt view in the Tracking package (e.g. `editor_view.py`), built on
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
- **Delete cell**, **Merge** (pick two or more, confirm), **Link** (pick a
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
`core.app_settings`, decides which is the primary action of the button; the
other is in its menu. Default: All-Well (it needs nothing installed). The
Motile Tracker action keeps its existing `disabled_reason`. A menu button
draws one arrow (`CLAUDE.md` §7.12).

### 6.7 The round trip

- **Sending (D8):** `write_bundle` writes the **effective** masks (6.2 step 2)
  and the effective links. The bundle records the ids of the mask and track
  operations applied when it was sent, so the return can tell whether local
  edits happened since (Q4).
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
| S0 | Create the branch `claude/in-app-track-editor` from `claude/admiring-mendel-yb7z2c` (or from `main` if #1408 has merged; see §0), and confirm the whole fast lane is green on it before changing anything, so later failures are yours | todo | |
| S1 | Domain: `review/domain/mask_edits.py`, `apply_mask_edits(mask, ops, frame_checksum) -> (mask, MaskEditReport)` for one field-frame, all five kinds of §6.1, refusal and `emptied` reporting. Pure numpy, input never mutated | todo | tests: hand-counted rasterisation of a small polygon; overlap taking pixels (D2); each refusal reason; order matters (two ops in both orders give different results); input array unchanged |
| S2 | Persistence: `review/persistence/mask_edits.py`, the file of §6.1 (path finding under any label spelling, atomic append and remove, format-too-new and unreadable errors), mirroring `review/persistence/track_edits.py` | todo | tests mirror `track_edits` persistence tests; break-it: write beside the store's file under another spelling |
| S3 | Label choice: the largest label in the effective frame plus one, stored in the op at creation; applying an `add` whose label is taken is refused | todo | test: two adds made one after another get distinct labels and survive a re-read unchanged |
| E1 | Effective data in `track_store.load_well_tracks`: the sequence of §6.2 (mask edits, then the cell-set change, then track edits); memo keyed on the mask-edit file too; `invalidate` covers it | todo | the caller's-sequence test (`CLAUDE.md` §7.7 #1): write a mask op through the controller writer, then read the store as a page would, and see the created cell unlinked and a track `link` to it applied |
| E2 | A cell removed by a mask edit leaves the tracks visibly: its daughters become roots, and the store's report names it (no silent drop) | todo | |
| E3 | Effective masks for every reader: one function the viewer, the editor and the bundle all call (a sibling of `load_mask_array`, inside the Tracking feature) | todo | test that the viewer, the editor and `write_bundle` see the same pixels for an edited frame |
| M1 | Re-measurement of created and reshaped cells through `_quantify_image_group`, with settings read from `pipeline_info.json`; runs off the UI thread | todo | test against the pipeline's own numbers: an `add` whose polygon is exactly an existing cell's mask must re-measure to that cell's pipeline row |
| M2 | Projector of the re-measured rows, `track_edited` column, scope per Q1, missing raw frames per Q2 | blocked | waits on Q1 and Q2 |
| M3 | The shortfall is visible: pages showing edited cells say so (caption or badge), and unmeasured intensities are NaN with the reason | blocked | waits on Q1 and Q2 |
| C1 | No parent / no daughter compute of §6.4, with first/last exemptions, from the effective links | todo | tests: a middle-frame isolated cell is both; the first frame's cells never "no parent"; break-it: exempt the first frame shown on screen instead of the field's first |
| C2 | Colouring in the existing viewer and the editor, theme tokens, a legend, the state in words on the cell card; colour-blind safe | todo | |
| U1 | Editor view, read-only first: one field, frame stepping, coloured outlines, cell ids, built through the real builder | todo | |
| U2 | Draw tool (vertices, Backspace, Enter / double-click / first-vertex close, Esc), with the overlap preview | todo | a test drives real mouse and key events on the real view and asserts the op that reaches the writer (`CLAUDE.md` §7.4 #1: assert the outbound call) |
| U3 | Redraw, Delete cell, Merge | todo | |
| U4 | Link, Cut, Remove from tracks, through `apply_track_ops` | todo | |
| U5 | Preview and refusal: every op previewed before saving; a refusal shown with its reason and nothing written | todo | break-it: save without previewing and see the refusal test fail |
| U6 | Undo / Redo by withdrawing and re-adding ops by id | todo | |
| U7 | `apply_mask_ops` / `withdraw_mask_ops` controller writers, refreshing every view as `apply_track_ops` does | todo | |
| U8 | Phone layout per Q3 | blocked | waits on Q3; whatever the answer, a test at phone size through the page's real builder (`CLAUDE.md` §7.10 #1) |
| P1 | The preference of §6.6 and both actions on the button; the menu button draws one arrow | todo | `tests/test_a_menu_button_draws_one_arrow.py` gets a case if the button is hidden until used |
| R1 | Sending: `write_bundle` writes effective masks and records the applied op ids | todo | test: edit a mask, send, read the bundle's `labels` back, and find the edit in it |
| R2 | Returning: `compare` / `to_ops` diff against the effective masks sent, and emit `paint` / `delete` mask ops plus track ops, one batch | todo | tests for each of added, deleted and changed cells; break-it: diff against the original archive instead of what was sent |
| R3 | Decision 8a reversed: `WHY_MASK_CHANGED` and whole-track removal removed, docstrings and ARCHITECTURE rewritten; the divergent-history case per Q4 | blocked | waits on Q4 for the divergent case; the rest can start |
| R4 | `ReturnOffer` and the round-trip summary describe mask edits in words ("3 cells redrawn, 1 added") | todo | |
| X1 | Removability: everything leaves with the Tracking feature; the mask-edit projector is registered only when Tracking is in the build | todo | `test_feature_removal.py`, `test_track_feature_removable.py` |
| X2 | Guards and budgets: guard family green, complexity and line budgets not raised (extract instead) | todo | |
| W1 | ARCHITECTURE §6.2m rewritten for mask edits, effective data, colouring, the editor and the round trip; the module tables list the new modules | todo | |
| W2 | Manual: the *Cell tracking* section of `README_WellViewer.md` describes the editor, its tools and shortcuts, the colours, the preference and the changed round trip | todo | |
| V1 | Every-page render test run with the editor reachable (`scripts/test.sh tests/test_every_page_renders.py -m ""`, about 33 minutes) | todo | |
| V2 | A fresh-eyes review of the pushed diff (`CLAUDE.md` §7.3, *On self-review*), findings fixed or declined here | todo | |
| V3 | Reconciliation (`CLAUDE.md` §6.1 #6): re-read §2 and §6 against the tree, every decision and every spec line, before opening the PR | todo | |
| V4 | Open the PR against the base in §0, with the retargeting condition and the `minor` label; delete this file in the PR that closes its last row and say so | todo | |

## 8. Counts

Derived from §7's rows when this file was last edited: 33 rows; 0 `done`,
0 `doing`, 4 `blocked`, 29 `todo`. Recount from the table whenever you edit a
row; if this line and the table disagree, the table is right and this line is
the bug.
