# Z stacks through import, the pipeline and Review — plan and tracker

**This document is temporary.** It is a tracker in the sense of CLAUDE.md §6.1: the state of this body of work
lives here, one row per item, and nowhere else. It is deleted by the pull request that closes its last row, and
that pull request says so in its body.

**What this file is today.** The exploration, two design reviews and the user's decisions are done, and the
rows are written. One piece of code exists: the tool that runs the GPU measurements of §4 from Manage remote
servers. The row *specifications* (§10) are not: they are to be expanded, one per row, before any row
is handed to an implementer. None of the rows of §7 has been implemented. The work is in two stages (§5), and the sixth
Z handling, *Each plane separately*, is deferred. §2 is the design as decided; §6 is the design
guidance; §8 and §8a are the user's decisions, and they rule wherever another section disagrees.

**How to read the findings.** §3 lists what was found by reading and, where it says so, by running the code at
commit `2e61869` (§3.1–§3.5) and `b36efe5` (§3.6). CLAUDE.md §6.1 applies in full: each finding is a hypothesis about the tree as it stood then.
The line numbers will have moved. An implementer reproduces the finding before fixing it, and records what was
measured in the row.

---

## 1. Why

A Z stack is a set of images of one field taken at several focal depths. All-Well cannot analyse one. What it
does instead, today, depends on how the stack arrives, and three of the four behaviours are silent:

1. **Convert ND2 / Convert CZI / Convert OME-TIFF collapse every stack to its maximum-intensity projection while
   writing the dataset.** The planes are gone before the Analyze pane ever sees the plate. Nothing
   machine-readable records that it happened: not `in/acquisition.json`, not the `.aw_converted` marker, not
   `pipeline_info.json`. A run log line and the converter's help text are the only trace.
2. **A loose multi-page TIF is measured at its first page.** `pipeline/io.py::first_2d_plane` takes `arr[0]`
   and says nothing. A test pins that behaviour.
3. **Review decodes the same multi-page TIF differently.** `review/data/zip_members.py::open_imgref_as_array`
   treats a leading axis of length 1, 3 or 4 as colour, so a three-plane stack is displayed as its *mean*
   projection, and any other depth is averaged over the image's **width**, producing a `(Z, height)` strip.
   Reproduced: a 3-plane 6×8 stack came back 6×8 and equal to the mean over Z; a 10-plane one came back 10×6.
4. **Per-plane files with a Z token in the filename are mis-grouped.** `util/schema.py::parse_schema` turns an
   unknown `z` field into `ignore`; the schema guesser can then claim the Z slot as the *channel*; otherwise
   each plane becomes its own image group sharing one `(fov, timepoint)`, and the incremental-run filter, the
   CSV merge key and the field-quality record each keep one plane and drop the rest without saying so.

The request is: carry Z stacks through the analysis pipeline and through every Review tab, and turn the
projection that is mandatory at import today into something the user chooses when the pipeline runs.

## 2. The design in one page

**A stack is one image with a third axis, not several images.** A dataset holds one multi-page TIF, axes
`ZYX`, per (experiment, channel, well, field, timepoint): the same member name a 2-D image has today,
`{experiment}_{channel}_{well}_f{fov}_{tp}.tif`. Z never enters a member name (§8 Q2). What the alternative
would have cost:

| | Multi-page member (chosen) | One member per plane, `…_z003.tif` |
|---|---|---|
| `(fov, timepoint)` keys of image members in `incremental_keys`, `done_groups`, `completeness`, `auto_threshold`, Validate | unchanged | every one widens to three, or silently collapses planes as it does today |
| Review's scanners (`scan_zip_members`, `scan_folder_members`, `match_image_ref`, `PreviewState`), all keyed `(fov, tp)` | unchanged | key arity changes through about six data modules |
| CZI resume (`czi_acquisition._identity`, which splits the name on its last `_`) | unchanged | breaks without an error: every well reads incomplete and is rewritten |
| Concatenate / Merge Plates / Subset member rewriting (`member_names.rewrite_member_field`) | unchanged | needs the `z` field in every schema |
| Reading one plane for display | must open the whole member (see §4 M1) | one small member |
| Remote channel filter (`remote_staging._member_matches`, a substring test) | unchanged | a `Z01` token can collide with a short channel token |

Loose per-plane files still exist in the world, so the filename schema gains a `z` field, and **Zip Loose
Folder assembles the planes into stacks** when it builds the archives. The pipeline itself reads only the
canonical form and refuses an archive that holds several members for one (channel, field, timepoint), naming
the tool that fixes it — the same shape as `pipeline.input_layout.refuse_non_zip_input`.

**Importers keep every plane by default** (§8 Q3), and can still max-project at import when disk matters more
than the choice. Beside that choice they offer what they offer for timepoints: keep every nth Z-plane, and a
tick list of the planes to convert (§8, the Datasets instruction).

**Z handling is chosen per run**, with one setting for every channel (§8 Q4c). `--z_handling` takes six values,
in two families; the sixth, *Each plane separately*, is **deferred** (§8 Q4b) and is not offered until it is
built. On screen the control is **Measure on**.

| Family | Value | On screen | What a run does |
|---|---|---|---|
| One image per stack | `max` (the default whenever a stack is met) | Max projection | reduces the stack to one 2-D frame as each frame is loaded; everything after that is today's 2-D pipeline |
| | `mean` | Mean projection | the same |
| | `best_focus` | Best-focus plane | the sharpest plane of the segmentation channel, chosen per field and timepoint (§8 Q10) |
| | `plane` | One plane | one plane the user names |
| Every plane | `volume` | Whole volume (3-D) | each cell is one 3-D object with one row. Cellpose segments in 3-D. StarDist segments each plane and the plane masks are linked by overlap (§8 Q6). The classical segmenter and the seeded watershed offer a true 3-D watershed or that linking (§8a Q32, Q33) |
| | `planes` (deferred) | Each plane separately | every plane is segmented and measured as its own 2-D image: one row per cell per plane. The plane masks are then linked, so each row also carries the id of the cell it is a slice of (§8a Q14, Q19) |

Rules that hold across every value:

- **A phase or brightfield channel takes its own best-focus plane** under Max, Mean and Best-focus (§8 Q9).
- **A run is bounded** by a plane range and an every-nth-plane stride (§8a Q13); the worker count drops to fit
  memory and preflight says so. There is no refusal above a number of planes. The stride applies to every
  value.
- **Plane numbers are the original acquisition numbers everywhere a person reads them** — on screen, in the
  per-cell CSV (`z_plane`, counted from 1, §8a Q26), after an import stride, a run stride or a Subset cut.
  Nothing renumbers. In `pipeline_info.json`, on the CLI and in the field-quality record plane indices are
  0-based and their key names say so. One function converts (row P3).
- **Reuse is keyed on all of it**: the handling, the plane, the range and the stride. A well that an
  earlier version measured at page 0 keeps its numbers until the user re-runs it with *Redo it*, and reads
  `measured on plane 1 (earlier version)` wherever the handling is shown (§8 Q5).
- **The run records what it did**, including the planes it actually used.

**The 2-D family leaves the row model alone.** Each of the four reduces the stack where the frame is loaded, so
correction, segmentation, measurement, the processed images, the masks and the CSV columns are untouched. Three
readers do not go through `_load_image_group` and need the reduction themselves: the blank-well and
auto-threshold reads, the tracking step, and nanowell mode, which reads its tiles raw (§3.6.1, §3.6.2).

**The every-plane family changes what a row or a mask is.**

- *Whole volume*: the label image and the processed image are stacks; a cell's row gains volume, a Z centroid
  and a Z extent; the 2-D shape columns are measured on the cell's projected footprint.
- *Each plane separately* (deferred): the outputs are stacks whose page k belongs to plane k; label ids are independent
  per plane, so a `nucleus_id` repeats within a (field, timepoint). The row gains `z_plane` and the linked
  cell's id; the CSV merge key, the cell key, and every file saved by cell (overrides, cell sets, mask edits,
  field exclusions, which are per plane here by §8a Q25) carry the plane (§3.6.3).
- **Tracking** follows 3-D objects: the segmented objects of a volume run (and, when the deferred mode is built, the linked
  cells of a per-plane run, §8a Q14). Stage drift is corrected in XY only, distances are in µm when the Z step is
  recorded, and a field's stacks are streamed from disk rather than held whole (§8a Q18, Q31).
- **Nanowell mode** locates its wells once, on each tile's best-focus phase plane (§8a Q15), and measures by
  the Z handling. In a per-plane run (deferred) a nanowell's cell count is its number of linked cells (§8a Q16b).

**Review can look through a stack**, with one Z bar under the image in each single-frame viewer. In a 2-D run
it opens on *As measured*, and anything else is look-only. In an every-plane run there is no single measured
image: it opens on a plane, a plane view is the measured data, and a projection is look-only (§6.4, §6.14).

**In a per-plane dataset, plane is a plot variable as timepoint is** (§8a Q12; deferred with the mode): a `Plane` or `Planes` control
beside every `Timepoint` or `Timepoints` control, plane as a grouping, a colour, a facet and an x axis where
timepoint is one, and a shared **Combine planes** choice — each plane, the mean per linked cell, or the mean
of each plane's aggregate (§8a Q20) — over a shared list of the planes to average (§8a Q22). Nothing pools
planes without saying so.

**Why the sixth value is deferred.** After the decision to link the planes of every per-plane run (§8a Q19),
*Each plane separately* and *Whole volume* know the same cells; with StarDist or the classical segmenter they
have the same masks. What differs is the measurement: one row per cell, or one per plane. The applications
this one is compared with offer a projection or 3-D objects and no per-plane mode. The user deferred it on
2026-12-10; everything decided for it (§8a Q12, Q14, Q16, Q19–Q27) stands for when it is built, and the
paragraphs here that describe it describe that later work.

**The work is built in two stages** (§8 Q1 and Q8, and §8a Q37; §5 has the rows of each). First the 2-D
family, with stacks kept at import and looked through in Review on every image surface, the Nanowells page
included. Then *Whole volume (3-D)* together with tracking and nanowell mode on volumes. Inside the second
stage a combination whose rows have not landed yet is offered disabled with its reason and refused by the CLI;
the stage does not close with such a refusal standing, except one a measurement forces (K4, K9, N5).

**An oracle exists for the 2-D family, and it is strong.** A plate converted with *Keep all planes* and run
with `--z_handling max` must produce the same CSVs, byte for byte, as the same plate converted with *Max
projection only* and run as today. Row T4 is that test. The every-plane family has no such oracle; its
evidence is the reference segmentations and tracks of §4a (E6, E7) and rendered stacks with known answers.

## 3. What was found

Read at `2e61869`. "Reproduced" means the behaviour was run in this container; everything else was read.

### 3.1 Where the projection happens today

| Site | What it does | Memory |
|---|---|---|
| `pipeline/nd2_read.py::Nd2Reader.read_projection` (≈558–609) | one frame per Z, reduced in place with `np.maximum` | about two planes |
| `pipeline/czi_read.py::CziReader.read_projection` (≈1968–1992) | builds a list of every plane the coordinate *has*, then `np.stack(...).max(axis=0)`; depth can differ per channel | the whole stack |
| `pipeline/ome_explode.py::_extract_plane` (≈1179–1235) | `np.max` over the Z axis of a series the caller loaded whole (`tf.series[pos].asarray()`, ≈1553) | every timepoint × channel × plane of the position |
| `pipeline/ome_explode.py::_packed_plane` (≈1238–1278) | stacks every Z page, then `np.max` | the whole stack |

The read side already offers single planes for ND2 (`frame_index_for(layout, position, t, z)`) and CZI
(`read_plane(scene, tile, t, c, z)`); OME has to stop loading whole series.

Z is left out of every importer soundness check on purpose, with the written reason "it is projected away":
`czi_set._MUST_AGREE`, `CziLayout._ragged_scenes`, `ome_explode._ragged_positions`. Keeping stacks makes that
reason false. `CziLayout.missing_images` counts coordinates with *no* plane at all; ragged depth per channel is
routine in CZI and is not a fault.

**Z spacing is read nowhere.** `PhysicalSizeZ`, `z_step` and `voxel` do not appear in the code. The three
readers each read X and Y only and discard the Z calibration sitting beside them: `czi_read._pixel_size_um`
(`Scaling/Items/Distance`, ids X and Y), `nd2_read.read_stage_calibration` (`axesCalibration[:2]`),
`ome_acquisition._image_calibration` (`PhysicalSizeX` / `Y`). Pixel size lives in `in/acquisition.json`
(`util/acquisition_record.py::new_timepoint`, `pixel_size_um: {x, y}`), never in `pipeline_info.json`.

### 3.2 Silent behaviours that exist today (section H fixes these first)

| # | Site | Behaviour | Status |
|---|---|---|---|
| a | `pipeline/io.py::first_2d_plane` | multi-page input → page 0, no warning. Callers: `load_2d_gray_with_ceiling`, `_load_image_group`, `auto_threshold.py` (≈303), `empty_well.py` (≈102), Tracking's re-measure reads. Pinned by `tests/test_a_colour_image_is_not_read_as_a_strip.py` | reproduced |
| b | `review/data/zip_members.py::open_imgref_as_array` (≈355–361) | 3- or 4-plane stack → mean projection; other depths → averaged over width. Masks take the same path | reproduced |
| c | a and b together | the pipeline measures page 0 and Review shows something else, for the same file | follows from a, b |
| d | `util/schema.py::parse_schema` | a `z` field parses to `ignore` without complaint | read |
| e | `util/schema_infer._pick_channel_slot` | a `z0…z11` slot qualifies as the channel (alphabetic, 2–12 values, varies within a tile; fewest distinct values wins) | read |
| f | `process_microscopy.py` (≈2072), `pipeline/io.py::_MERGE_KEY_FIELDS`, `field_quality_record._key`, `auto_threshold._index_members`, `nanowell_task._tile_index`, Review's first-wins scanners | with per-plane members, each keeps one plane per `(fov, timepoint)` and drops the rest; Validate and completeness still read the well as complete | read |
| g | `pipeline/auto_threshold.py` (≈309–312) | `arr[..., 0]` on a 3-D array keeps a `(Z, H)` slice, not a plane | read |
| h | `pipeline/cellpose.py::_CellposeChatter.EXPECTED` (≈297) | mutes Cellpose's "3D stack used, but stitch_threshold=0 and do_3D=False" for the whole worker, so a stack that reached the segmenter would be segmented plane by plane with no notice | read |
| i | `services/remote_staging.py::_member_matches` | keeps a member when any channel token is a *substring* of its name, while its docstring claims to mirror the pipeline, which uses the schema's channel slot | read |
| j | `pipeline/tracking.py::_read_2d` | refuses non-2-D input (loudly), so a plate the pipeline measured from page 0 cannot be tracked | read |
| k | readers that bypass `first_2d_plane` altogether and would receive a raw 3-D array: `nanowell_task._read_tif`, `nanowell_tiles` (≈205), `review/features/nanowell/image_compute.py` (≈369), `full_montage_compute.py` (≈193), `playground/nanowell_compute.py` (≈184, `np.squeeze`), `smfish/controller.py` and `worker.py`. (`nanowell_identity` was listed here in error: it reads the run's own montage PNGs, §3.6.2) | read |

### 3.3 What the pipeline assumes

- **Identity.** Almost every key is `(fov, timepoint)` taken from the schema's slots: `incremental_keys`
  (every return type is `set[tuple[str, str]]`), `done_groups.Key`, `completeness`, `field_quality_record`,
  `auto_threshold`, `track_tables.LINK_KEY_COLUMNS` and `label_frames` (which raises on two label members with
  one `(fov, tp)`), `remote_fetch._scan_output_fov_tps`. The per-field checkpoint and the error records are
  keyed on the nuclear file's stem. Under the multi-page design none of these change.
- **Segmentation is 2-D throughout.** StarDist loads `StarDist2D` / `2D_versatile_fluo`; tiling is
  `(ny, nx)`. Cellpose is called with no `do_3D`, `anisotropy`, `z_axis` or `stitch_threshold` anywhere in
  `pipeline/` or `services/` (grep, zero hits outside the muted warning). The classical segmenter and the
  seeded watershed index `(y, x)`. Cellpose is the only engine here with a native 3-D mode.
- **Correction is 2-D** and mostly fails loudly on 3-D input (`apply_tophat`, the disk top-hat, the FFT
  band-pass, the robust mesh all unpack `h, w`). Two do not fail loudly: `estimate_background_field` and
  `estimate_basic_flatfield` filter `ndim == 2`, dropping a 3-D blank frame, and
  `compute_region_areas` wraps a 2-D `binary_closing` in `swallowed()`, which would skip the closing.
- **Measurement.** The intensity statistics are `scipy.ndimage` and dimension-agnostic. The shape columns are
  not: `perimeter`, `eccentricity`, `orientation` and therefore `circularity` are 2-D only in scikit-image;
  `compute_shape_features` maps regionprops `centroid-0` → `shape_centroid_row`, so on 3-D labels "row" would
  hold Z; `shape_features.labels_touching_border` returns an empty set for `ndim != 2`, so every 3-D cell
  would be written `qc_touches_border = 0`; `field_quality.edge_focus` uses an isotropic reach in pixels.
- **The per-cell CSV row** is `filename, experiment, channel, well, fov, timepoint, timepoint_hours`,
  `nucleus_id`, `area_px`, five intensity statistics per channel, the shape catalogue
  (`pipeline/shape_features.py::_FEATURES`), `qc_region_area`, `qc_touches_border`, `qc_edge_focus`. Merge key
  `(well, fov, timepoint, nucleus_id)`.
- **Outputs** are named from the input stem (`build_processed_output_path`): `_tophat`, `_smfish`, `_labels`
  (a raw int32 label TIF), `_overlay.png` (8-bit RGB, 2-D only), packed flat into `<well>_out.zip`.
- **A new option** must be classified in `util/settings_digest.py` (`KEYED_ON` or `NOT_KEYED_ON`;
  `tests/test_reuse_is_keyed_on_the_settings.py` fails otherwise). `_digest` skips `None`, so an option whose
  default is `None` leaves every existing plate's digest unchanged. Every non-underscore key of the shared
  kwargs is forwarded to `process_image_group`, which must therefore accept it. A new `pipeline/` module must
  join `services/remote_manifest._REQUIRED_REMOTE_FILES`.
- **Memory.** The main pipeline sizes its workers by CPU only (`parallelism.plan_parallelism`); there is no
  RAM-based cap outside nanowells and tracking. `capacity.sample_image_bytes` is the largest member's
  uncompressed size, so a multi-page member already counts every page; `count_groups` is fields × timepoints.

### 3.4 What Review assumes

- **One decode door.** `review/data/image_repository.py::array(ref, greyscale)` → `open_imgref_as_array`.
  Its cache key is `(path, greyscale, mtime)`. `tests/test_image_repo_bypass.py` holds features to the facade.
  A plane or a projection is a new argument here and a new member of that cache key.
- **The frame loaders every grid feature calls** are positional: `frame_load.load_frame_array(ctx, cache,
  well, chan, tp, fov, …)`, `load_mask_array(ctx, cache, well, tp, fov)`, `effective_mask.load_effective_mask`,
  `cell_crop.load_cell(ctx, well, fov, tp, nucleus_id)`. `effective_mask.read_label_frame` raises on non-2-D
  (loudly); `cell_crop` refuses `ndim != 2` with a message.
- **`read_pipeline_info` is a whitelist** (`review/domain/viewer_state.py`, ≈107–164). A key the pipeline
  starts writing is dropped before it reaches `ctx.state.dataset.pipeline_info` unless it is added there with
  a legacy default. The Pipeline Info tab re-reads the raw JSON and would show it regardless.
- **There is no shared image canvas.** Segmentation, Image Table, Playground, Cell Browser, the Tracking
  viewer and editor, and smFISH each paint their own. A Z control is added per viewer; the reusable part is
  the control (`widgets/styled_slider.py`, `widgets/stepper.py`) and the state.
- **Shared view state has a home**: `review/core/image_view_state.py::ImageViewState` (the per-channel LUT and
  tint every viewer shares). The event bus is capped at five signals by
  `tests/test_architecture_contracts.py::test_event_bus_signal_catalogue_is_capped`; a Z change rides
  `plot_options_changed`, as the shared timepoint does.
- **Image Table's dimensions are spelled out, not generic.** `_ROOT_DIMS = ("well", "timepoint", "fov")` is
  defined twice (`image_table/state.py` ≈285 and `builder_view.py` ≈74), and about a dozen functions carry an
  `if/elif` per dimension.
- **New numeric columns are not discovered.** Property pickers and Multivariate offer the fixed intensity
  suffixes of `review/domain/metric_registry.py::METRICS` and the closed shape catalogue. A column outside both
  appears only in Review CSV. Every column not in `domain/text_columns.py::TEXT_COLUMNS` is coerced numeric.
- **Spatial is explicitly 2-D** (`review/domain/spatial_compute.py::_as_points` requires `(N, 2)`), fed by
  `shape_centroid_row` / `shape_centroid_col`.
- **Tracking has no Z anywhere.** Every `z` in `pipeline/tracking.py`, `track_tables.py` and
  `review/features/tracking/` is `zip`, `zlib`, `zarr`, `timezone`, a UTC suffix or Qt's `setZValue`.

### 3.5 Per tab

| Tab | Reads | What Z requires |
|---|---|---|
| Home ▸ Cell Gating, Sample Map, Ratios | per-cell rows | nothing in the 2-D modes |
| Home ▸ Pipeline Info | sidecar | rows for plane count, Z handling, range, step |
| Home ▸ QC Triage | sidecar records per (well, field, timepoint) | the chosen plane in best-focus mode, and a flag when it is the first or last |
| Plotting ▸ Heat Map, Bar Plots, Line Graphs, Response Curves, Distribution | per-cell rows | nothing in the 2-D modes; the figure's Details names the Z handling |
| Plotting ▸ Scatter Plot | rows; the cell popup loads a crop | the popup follows the shared Z view |
| Statistics, Multivariate | rows, the metric catalogue | nothing in the 2-D modes; volumetric adds catalogue entries |
| Spatial | 2-D centroids | nothing in the 2-D modes; volumetric adds a 3-D path in physical units |
| Nanowells | its own readers, montages per (well, timepoint) | read through the shared reader; state the Z handling; the all-planes modes are sections N and G (§3.6.2) |
| Tracking | frames and masks per (field, timepoint); `(T, Y, X)` bundles | in the 2-D modes the films show the run's reduced image; the all-planes modes are section K (§3.6.1) |
| smFISH | its own `tifffile.imread` | read through the shared reader; Z control |
| Image Browser ▸ Segmentation | frames, masks, overlays | Z control beside the field and timepoint menus |
| Image Browser ▸ Image Table | frames per cell of the grid | Z as a layout dimension and a fixed filter |
| Image Browser ▸ Cell Browser | crops | follows the shared Z view |
| Image Browser ▸ Playground | one frame, previewed as a run would treat it | Z control, and the same Z handling a run applies |
| Review CSV, Saved Cells, Saved Plots, Batch Export | rows, saved figures | nothing in the 2-D modes; image panels carry the caption |

### 3.6 What the second round of surveys found

Four read-only surveys followed the decisions of §8, one for each area the first exploration had not costed.
They were read at `b36efe5`; nothing in this subsection was run. Each is a hypothesis in the sense of the note
at the top of this file.

#### 3.6.1 Tracking

- **The library is Trackastra 0.5.3** (`trackastra[ilp]==0.5.3`, `motile==0.4.0`, pinned in
  `requirements-remote-tracking.txt`). Whether its `track()` accepts `(T, Z, Y, X)`, and with which model, cannot
  be told from this repository: neither library is installed here or vendored (measurement M6). The same holds
  for Motile Tracker importing a 4-D segmentation (M7).
- **Every layer is `(T, Y, X)`**: `pipeline/tracking.py` (`read_field_stacks`, `estimate_drift`,
  `cell_centroids`, `tile_labels`, the linker call), `pipeline/track_tables.py` (2-D distances, px and frame
  units, `label_frames`), `review/data/track_store.py`, `track_join.py`, and all of
  `review/features/tracking/`.
- **Tracking skips every field of a stack input today, in every Z handling.** `read_field_stacks._header` reads
  `pages[0].shape`, so a stack passes the 2-D check; the memory check then undercounts by the plane count; and
  `_read_2d` raises `FieldSkipped`. The step reads the raw nuclear member itself, so row P2's reduction has to
  reach it.
- **Silent hazards once rows carry a plane**: `track_join` keys on `(fov, timepoint, nucleus_id)`, so every
  plane's row for id 7 would be given id 7's track; `film_compute.track_frames` uses `setdefault`, so the first
  plane wins; `_remeasure_reads` takes page 0.
- **Reuse.** `track_tables.field_is_current` keys on the settings digest, mode, model, weights, Trackastra
  version, drift and `tile_max_cells`, and has no Z handling. In the 2-D modes the raw image fed to the linker
  changes with the handling even where the labels coincide, so the key is incomplete as soon as P1 lands.
  `RECORD_FORMAT_VERSION` has to move to 2 to carry the handling.
- **Wrong axes on 4-D input**: `tile_labels` slices `[:, r0:r1, c0:c1]`. `apply_shift` works on the last two
  axes and is sound.
- **Node ids**: `NODE_ID_BASE` is 10⁶ and the editor's limit is the int32 maximum, which allows 2,147 timepoints
  today. An encoding that also carries a plane cuts that by the plane count.
- **Constants chosen for 2-D**: `ALLWELL_TRACK_MAX_STACK_GB` = 8 (most real volumes would be skipped) and
  `TILE_MAX_CELLS` = 400.

For *Each plane separately* the survey found four possible meanings of a track, and the choice is the user's
(§8a Q14): (a) each plane tracked independently, so a track is a track of one plane's cross-sections; (b) one
chosen plane tracked and the others not; (c) tracking on a projection and attaching plane rows by overlap,
which needs a segmentation the run never made; (d) linking the plane masks into 3-D objects with row V1b's
linker and tracking those as a volume. The user chose (d).

#### 3.6.2 Nanowell mode and tile registration

- **Tile registration exists only inside nanowell mode.** `pipeline/tile_register.py` is imported only by
  `pipeline/nanowell_run.py` and `pipeline/nanowell_seams.py`; the ordinary pipeline never registers or
  stitches (`pipeline/czi_read.py` says so). Registration of stacks is therefore the locating half of nanowell
  mode on stacks, not a subsystem of its own.
- **Nanowell mode bypasses `_load_image_group`.** `process_microscopy.py` hands the well to
  `nanowell_task.run_zip_task`, and tiles are read raw: `nanowell_task.load_phase` / `channel_loader` →
  `WellTiles.tile` → `nanowell_tiles.read_native` (`tifffile.imread`); *Test detection…* reads raw through
  `nanowell_task._read_tif`. The reduction of row P2 has to live in those readers, in every Z handling.
- **`nanowell_identity.py` does not read input tiles.** Its two image reads are of the run's own 8-bit montage
  PNGs in `<well>_out.zip`. §3.2 row k listed it in error.
- **The work splits in two.** *Geometry* — the tile plan, registration, the montage, the lattice, the central
  square, addresses, the roster, identity over time — is computed once per (well, timepoint) and needs one 2-D
  image per tile. *Measurement* — the template, normalisation, segmentation, counts, fluorescence, rim focus
  (`_tile_contents`) — is what a Z handling applies to. Which image geometry is computed on is a decision
  (§8a Q15): §8 Q9 gives the phase channel its best-focus plane under a projection and explicitly exempts the
  all-planes modes.
- **Reuse of located wells.** `--nanowell_registration_from` bypasses the settings key, so
  `refuse_unfitting_folder` has to compare the geometry rule recorded in the grid block and in `located.npz`.
- **Non-2-D input fails quietly in registration**: `register_tiles`, `build_montage`, `correlate_overlap` and
  `_AperiodicTiles` return `None` or `ok=False` rather than raising.
- **Per-plane results change the nanowell tables.** Site rows and cell rows gain the plane, `SCHEME_VERSION`
  moves to 2, outlines are keyed with the plane, and a nanowell's `n_cells` on one plane counts cells that
  other planes also count.
- **No public nanowell Z stack is known.** These modes rest on rendered data only, and D3 says so.

#### 3.6.3 Rows that carry a plane, and plane as a plot variable

**Timepoint is not one abstraction in Review; it is built separately into about 25 places.** Sample variables
(`review/domain/sample_variables.py`) cannot carry plane, because they hold one value per well and plane
varies row by row within a well.

- **The aggregate core is partitioned by timepoint**: `review/data/data_loading.py` (`AggPoint`, whose first
  element is `time_h`; `threshold_free_arrays`; `_aggregate_arrays`; `_aggregate_timepoint`; `_ratio_timepoint`),
  cached per well in `review/domain/well_population.py` (`_Group(t, vals, on, fov_codes)`) and reached through
  `review/domain/stats_compute.py` (`aggregate_well_cached`, `group_replicate_stats`, `compute_rep_*`,
  `aggregate_group`). The `tp_col` parameter looks generic and is not: `resolved_timepoints` falls back to
  parsing the text `timepoint` column whatever `tp_col` names, so a plane column must not be passed through it.
- **Columns.** `domain/image_identity.TIMEPOINT_COLUMN_NAMES` is `(timepoint, tp, time, time_h,
  timepoint_hours)`; the plane column must be none of these and must not be in `TEXT_COLUMNS`.
  `review/data/narrow_rows.IDENTITY_COLUMNS` decides what a narrow read keeps: a plane column outside it is
  dropped by every narrow read. `review/data/well_summary.py` (`SUMMARY_VERSION` 3, `SUMMARY_COLUMNS`) feeds the
  menus and `fov_integrity`.
- **Shared state.** `PlotState.focus_timepoint` with `review/core/timepoint_sync.py`; written only by Heat Map
  and Distribution, read once by Response. Saved in `review/persistence/view_state.py` (additive keys need no
  schema bump), in Saved Plots snapshots, in Heat Map layouts and in each tab's `view_state_io.py`.

How each tab uses timepoint today, which is the pattern §8a Q12 asks plane to follow:

| Tab | As x | As grouping | As filter | Control built at |
|---|---|---|---|---|
| Heat Map | — | — | one, follows the shared focus | `heatmap/controls.py` (a choice in the band) |
| Bar Plots | clusters, by `bar_group_mode` | yes | several | `barplot/controls.py` (a multi-picker) |
| Line Graphs | always | — | none | no control |
| Response Curves | — | one curve per timepoint | several | `response/controls.py` |
| Scatter, per cell | — | `color_by_tp` | several | `scatter/controls.py` |
| Scatter, aggregate | — | — | several | `scatter/controls.py` |
| Distribution | — | — | one, follows the shared focus | `distribution/controls.py` |
| Statistics | — | — | one | `stats/controls.py` |
| Multivariate | — | `color_by` and facet factors include `"timepoint"` | a list, empty meaning all | `multivariate/controls.py` |
| Spatial | — | — | one | `spatial/controls.py` |
| Batch Export | per panel | bar `multi_tp`; scatter `split_tp`, `color_tp` | a shared multi-select | `batch_export/controls.py` |
| Review CSV; Home ▸ Cell Gating optimizer | — | — | one | `review_csv/tab_view.py`; the gating controls |

Also timepoint-shaped: the fold-change baseline (`PlotState.fc_baseline_tp`), the time-axis rescale
(`review/domain/time_rescale.py`), and the cell-export scope (`export/cell_scope_compute.CellScope.timepoints`).
`tests/test_a_plot_leaf_is_wired_everywhere.py` covers the six Plotting leaves and **not** Statistics,
Multivariate, Spatial or Batch Export, which are top-level features.

**What assumes a `nucleus_id` is unique within a (field, timepoint)**, and so breaks on per-plane rows.
"Silent" gives wrong numbers with no error:

| Site | What happens on per-plane rows | |
|---|---|---|
| `pipeline/io.py::_MERGE_KEY_FIELDS`, and the same tuple repeated as a literal default in `merge_records_into_csv` | every plane after the first is dropped as a duplicate | silent |
| `domain/image_identity.py`: `CellKey`, `cell_keys_for_dataframe`, `cell_key_tuples_for_dataframe`, `frame_token_series`, `IDENTITY_COLUMN_NAMES` | one key for several cells | silent |
| `review/persistence/cell_overrides.py` (`_SCHEMA_VERSION` 2), `review/data/curation.py`, `saved_cells_gate.py`, `inclusion.py` | an override or exclusion applies to the same id on every plane | silent |
| `review/persistence/cell_sets.py` (`_SCHEMA_VERSION` 1) | the loader keeps only entries of length 4, so a set saved with a plane is **dropped on load without a word** | silent, loses data |
| Mask edits: `review/persistence/mask_edits.py` (`MASK_EDITS_FORMAT_VERSION` 1, newer files refused), `review/domain/mask_edits.py`, `review/data/effective_mask.py`, `tracking/mask_projection_compute.py` | an edit to label 7 on one plane marks label 7 on every plane | silent |
| `review/core/focus_state.FocusedCell` and about ten readers | the focused cell is ambiguous | silent |
| `review/domain/fov_integrity.check_fov_labels`, signal 2 (`df.duplicated(subset=["fov", "timepoint", "nucleus_id"])`) | the well is marked untrusted, which switches off per-field spread, field-quality exclusion, manual field exclusions and FOV selection for it | silent, wide |
| `review/data/cell_pool.py` | the pool has no plane to group or filter by | silent |
| `review/data/track_join.py`, `pipeline/track_tables.LINK_KEY_COLUMNS` | several planes' rows map to one link | silent |
| `review/features/smfish/worker.py` | spot counts written back to every plane's row of that id | silent |
| `review/data/cell_crop.load_cell` | refuses `ndim != 2` | loud |
| `pipeline/completeness.csv_keys_from_rows`, `pipeline/field_quality_record._key`, `review/data/field_quality_cache.py`, `review/data/field_exclusions.py` | keyed `(fov, timepoint)`: a field with only some planes measured reads complete | silent |
| Row-local gates (`population_gate.py`, `border_gate.py`, `focus_gate.py`), `row_cache`, `parquet_cache` (`PARSER_VERSION` 2), the cell export's `build_chunk` | nothing: they work on each row's own columns, and a numeric column passes through | sound |

On-disk formats and what a plane needs of each: `cell_overrides.json` version 2 → 3; `cell_sets.json` version
1 → 2, after its loader stops dropping what it does not recognise; the mask-edit file `format_version` 1 → 2;
the well summary sidecar 3 → 4; `view_state` and Heat Map layouts additive; field exclusions and the crop
region have no version field at all (a grep found none), so they either gain one or stay keyed without a
plane.

**The mean over planes.** Label ids are independent per plane, so a cell cannot be followed between planes and
there is no per-cell mean. The only defined quantity is, for a well at a timepoint, the unweighted mean over
planes of each plane's own aggregate (the mean above threshold, the fraction on, the median, the mean of all
cells, the counts). A count is a mean per plane and never a sum, because a sum counts each physical cell once
per plane it appears on. The replicate reduction above the well is unchanged. The per-cell views (Scatter per
cell, Distribution, Multivariate, the cell pool, the beeswarm and violin layers, Spatial's point clouds)
cannot honour it. (That is true of `nucleus_id`. Since §8a Q19 every per-plane row also carries the id of its
linked cell, so a mean per cell is defined as well, and those views can draw it: rows L8, X15a–X15c.)

**The Datasets tools on per-plane rows.** Subset copies kept rows verbatim and Concatenate and Merge Plates
take the union of headers, so a plane column passes through all three. What does not: Subset's
`_copy_filtered_overrides` keys on `(fov, tp)`; Concatenate's `_merge_cell_overrides` remaps the timepoint and
has to keep the plane; Validate's completeness is `(fov, timepoint)`.

#### 3.6.4 The Datasets tools' channel and timepoint options (row I9's inventory)

Every option, readout and refusal that concerns channels, timepoints or FOVs in the Datasets tools, with its
Z-plane counterpart or the reason it has none. No Datasets tool has a Z option of any kind today.

| Tool | What exists for channels / timepoints / FOVs | Z-plane counterpart |
|---|---|---|
| Converters | **Keep every nth timepoint** (`packed_stride` in `datasets/core/packed_form.py`; OME's own spec), refused with "Keep every nth timepoint must be a positive whole number, or blank to convert every timepoint." | **Keep every nth Z-plane** (I10b, I10c). The resume marker's `OMITTED_WHEN_EMPTY` drops only falsy values and a stride of 1 is truthy, so a new stride key written as 1 would refuse every marker that predates it: the key is omitted at its default. Keeping every nth plane multiplies the Z step, so the record states the effective step and the original plane indices |
| Converters | The **Timepoints** picker (`datasets/core/timepoint_picker.TimepointPicker`): everything ticked is reported as no selection; nothing ticked is refused ("Tick at least one timepoint to convert."); a restored token the source lacks is kept and marked | A **Z-planes** picker with the same three rules (I10a). Planes have no source token, so a pick that is not evenly spaced leaves the Z step undefined, and the record says so |
| Converters | Recipes (`services/job_recipes.py`) drop `timepoint_subset` and keep the stride | The plane pick is dropped as the timepoint pick is, and the plane stride is kept (§8a Q30, I10d) |
| Converters | **FOVs per well**, and OME's frame order | None: the plane count is read from the file and is not a mapping the user sets; OME's frame count is its T axis only |
| Converters | **Channel roles**, including *Skip* | None: roles pre-fill Analyze's tokens, and Z handling per channel is later work (§9) |
| Converters | The timepoint note and warning (elapsed hours used as names) | A note when the Z step is not calibrated (I10c) |
| Converters | The readout sentences that state counts (`timepoint_phrase`; each tool's `summary`; ND2's `_describe`, the only place a Z count is on screen today; `CziSet.describe`, which says "Z-plane(s) max-projected"; the OME header, which states no Z) and the run-log notes (`stride_note`, `kept_timepoints_note`) | A plane phrase in all three summaries, Z in the OME header, the Z step in the CZI metadata readout, a `kept_planes_note` in the logs (I10c) |
| Converters | Progress counts `planes_written` / `total_planes`, where "plane" means a 2-D image written | Renamed, so that the word means a Z-plane everywhere on screen (I10c) |
| Subset | Tick lists for **Timepoints**, **FOVs** and (on a dataset that has not been analysed) **Channels**; the run gate needs one ticked per axis; a job naming values its input lacks is refused; **Edit in place** removes what is unticked and is idempotent | A **Z-planes** tick list (I11a–c). Subset copies members byte for byte today; a plane cut decodes and rewrites every kept stack, and cutting an already-cut stack by index would remove the wrong planes unless each written stack records its original plane indices |
| Subset | Channels are refused on an analysed dataset; FOVs are refused on a dataset with nanowell results; tracks are not carried when the subset changes timepoints, fields or channels; the derivation record names the wells | A plane cut on an analysed dataset is refused unless its results are per plane, in which case the rows are filtered (I11b, §8a Q28); the tracks rule and the derivation record name the planes |
| Concatenate | The gap between the datasets and the preview of dataset 2's new timepoints | None: nothing is joined along Z, and appending one stack's planes to another's has no acquisition meaning |
| Concatenate | Analysed pairs refused on `COMPAT_KEYS` (`schema, separator, schema_fields, well_index, channel_index, fov_index, tp_index, nuclear_token, segmentation_method`); raw pairs on `RAW_COMPAT_KEYS` (`separator, schema_fields`) | The recorded Z handling joins `COMPAT_KEYS` (I8). Raw pairs carry nothing in a member name, so depth comes from the acquisition record (I12a) |
| Concatenate | Channels and FOVs are unioned without a refusal; a column present in one dataset only is warned about; differing pixel size is warned about (`scale_warning`, x and y only) | Differing plane count warns; the Z step joins `scale_warning` (I12a). A raw pair of differing depth is joined with a warning (§8a Q29) |
| Merge Plates | `COMPAT_KEYS`; differing timepoint sets warn in the run log only; channels and FOVs unioned; `_calibration_conflict` refuses differing calibration | The Z step joins `_calibration_conflict`; differing plane count warns; the page gains a line before the run, which it has none of today (I12b) |
| Validate | `missing_fov_tp` per well; `sidecar_timepoints_drift` and `sidecar_fovs_drift`; **Apply repairs** rebuilds the two availability lists; the acquisition record against the archives | A `short_stack` finding per well, field, timepoint and channel, and the Z record against disk (I13a). This needs a page count per member where today's scan lists names only. The Z record is not repaired automatically: it states what the analysis did |
| Validate | No per-channel completeness check, and `INCOMPLETE_WELLS.txt` is not read | Not a Z matter; noted in §9 so that the Z check is not mistaken for parity |
| Zip Loose Folder | The preview's `wells × FOVs × timepoints · channels` sentence, each dimension shown only when the schema names it | `× 11 Z-plane(s)` when the schema has `z`, and a count of multi-page files (I7) |
| Job queue | `job_queue/projection.Projection` holds wells, timepoints, FOVs and layout for a job whose input does not exist yet | Planes are projected only if Subset's picker must offer them over a pending input; otherwise the "known only when it runs" hint (I11c) |
| Watch Folder | Three timing controls; reads no image | None |
| Shared | `member_names.rewrite_member_field`, `known_channel_tokens`, `schema_values_from_stems` | None: Z is in no member name |

## 4. Measurements owed before the rows that depend on them

**How the GPU measurements are run.** M2, M6, M8 and M10 are run from the app: *Manage remote servers* ▸ select
the server ▸ **Z-stack measurements…** ▸ **Run** (`analyze/zstack_measure_dialog.py`,
`services/zstack_measure.py`, `pipeline/zstack_measure.py`). The script is sent to the server and launched as a
run is, through the scheduler command and in the Cellpose environment. **Quick check** first shows that the launch
works; the full run is the measurement. **Copy results** or **Save results…** gives the record as JSON, and that
record is what closes each of these rows: its numbers are written into the row here. M2 and M6 use
`Fluo-N3DH-CHO` (§4a) when the server can download and decode it and rendered volumes when it cannot; M8 and M10
use rendered volumes, so M10 says whether the 3-D path works on a phase-like image and not how accurate it is on
a plate. The tool has been tested here against stand-ins only: this container has no GPU, no Cellpose and no
server, so its first run on a real server is itself unproven. M7 needs a display and is not part of it.

| ID | Question | Why it decides something | Needs |
|---|---|---|---|
| M1 | How long does Review take to show one plane of an 11 × 2048² 16-bit stack stored as a deflated zip member, and how much memory does it hold? | A zip member cannot be seeked when deflated, so one plane costs the whole member. If that is seconds, either stack members are written `ZIP_STORED` (pages become seekable through the archive) or Review caches a decoded stack under a memory budget (`review/data/memory_budget.py`). Decides S1's writer and R1's cache | this container |
| M2 | Does the pinned Cellpose segment a `(Z, Y, X)` stack with `do_3D=True` on the remote host's GPU, how long does a field take, and how much GPU and host memory? What does it do with a bare 3-D array and no flag? | Decides whether Cellpose in 3-D (V1) is viable at plate scale and what its worker cap is. The other engines' volume paths (V1b–V1d) do not wait on it | a GPU host with the `allwell-cellpose` environment; run from *Z-stack measurements…* (above) |
| M3 | Peak memory of one pipeline worker loading an 11-plane group with a streamed projection, against today's 2-D group | Confirms the 2-D modes need no change to `plan_parallelism` | this container |
| M4 | *Declined (§8 Q3, Q7).* Size on disk of one real plate kept as stacks against projected: the default is decided, and no real plate will be supplied. The converter's readout states the multiplier from the plane count | — | — |
| M5 | Do public ND2, CZI and OME sample files carry a usable Z step, and is depth ragged across channels or positions? | Decides S4 and whether best-focus and volumetric can use physical units | the public samples of E4; no instrument file will be supplied (§8 Q7) |
| M6 | Does Trackastra 0.5.3 `track()` accept `(T, Z, Y, X)`, with which model, and at what time and memory on `Fluo-N3DH-CHO`? | Decides whether K4 links in 3-D or refuses, and the memory cap of K1 | the tracking environment, ideally a GPU host; run from *Z-stack measurements…* (above) |
| M7 | Does the verified Motile Tracker import a 4-D segmentation with a Z scale, export it, and round-trip the node-id labels? | Decides whether K9 is a round trip or a refusal | a host with a display |
| M8 | Segmentation time and GPU memory of one nanowell well in a *Whole volume* run (planes × about 30 tiles × the crop batches) | Decides N2's constants and what N7's preflight says | a GPU host; run from *Z-stack measurements…* (above) |
| M9 | How much the nanowell template varies from plane to plane | §8a Q16a chose a template per plane; this measures what that costs (N4). Deferred with N4 | this container, on rendered stacks |
| M10 | Accuracy of 3-D Cellpose on label-free phase crops of a nanowell | Decides whether N5 can offer *Whole volume* on phase at all | a GPU host; run from *Z-stack measurements…* (above) |
| M11 | Registering each plane of one stack on its own: do the per-pair offsets agree across planes to well under a pitch? | Confirms that one registration on the geometry image serves every plane (G1, G2) | this container |
| M12 | With a best-focus plane chosen per tile, how often neighbouring tiles differ in plane, and whether the registration's content decisions degrade | Informs §8a Q15 | this container |

## 4a. The public data the work is built and tested against

Synthetic fixtures (row T1) prove rules; they cannot prove that the feature works on a file somebody else's
software wrote. Two public datasets were downloaded into this container on 2026-12-10 and inspected, and both
are small enough to fetch in an end-to-end test. Neither is committed to the repository: row E1 adds a
fetch-and-verify script that downloads into a cache directory outside the tree and checks the SHA-256 below.

### Primary: Cell Tracking Challenge `Fluo-N3DH-CHO` — two fields, 92 timepoints, 5 planes

| | |
|---|---|
| URL | `https://data.celltrackingchallenge.net/training-datasets/Fluo-N3DH-CHO.zip` (also served over `http://`) |
| Size, SHA-256 | 108,592,002 bytes, `48d7e32b6408dddd04f1b6e4153e91f19181b405f4c75610629a25e05d40fe77` |
| Content | CHO nuclei, one channel. Sequences `01/` and `02/` are two separate fields of view; each holds `t000.tif` … `t091.tif` |
| Each file | a bare 5-page TIF, 443 × 512, `uint8`, **LZW-compressed**, no ImageJ or OME metadata (tifffile reports axes `IYX`, not `ZYX`) |
| Reference answers | `01_ST/SEG/man_seg###.tif`, `02_ST/SEG/…`: a 3-D `uint16` label stack for every timepoint (the challenge's "silver truth"); `01_GT/`, `02_GT/`: human-annotated segmentation of selected planes and the tracking truth (`TRA/`) |
| Terms | the challenge's own; see `celltrackingchallenge.net` for the citation and conditions before redistributing. Not read here beyond the download page being public |

Why it is the primary: it is the only candidate found that is multi-field **and** a Z stack **and** a time
lapse, it is 104 MB, and it arrives with reference segmentations and tracks, which nothing synthetic can
offer. It maps onto All-Well as one well with two fields: `ctc_nuc_A01_f0_t000.tif`, `ctc_nuc_A01_f1_t000.tif`,
and so on (row E2 builds that mapping through Zip Loose Folder, which is itself the test of row I7).

What it found already, before a line of the feature exists:

- **The test environment cannot read it.** The files are LZW-compressed, tifffile needs `imagecodecs` for LZW,
  and the test stack does not install it (`ModuleNotFoundError` in `~/.allwell-test-venv`; reproduced by
  calling `asarray()` on `01/t000.tif`). `requirements-remote.txt` pins `imagecodecs==2023.9.18`; no line of
  `requirements.txt` begins with it, which is read here and not yet checked against a built app. Row E0
  settles what the app does with a compressed TIF it cannot decode, on each of the three install paths,
  before anything else uses this dataset.
- **It carries no axes metadata.** Five pages with nothing saying they are planes is exactly the case §3.2 a–c
  mis-read today, and exactly the "3, 4 or 5 pages: colour or stack?" question S1 has to answer.

What it cannot test: more than one channel (so nothing about a fluorescence channel measured under a nuclear
mask, and nothing about ragged depth between channels), more than one well, and the three converters.

### Secondary: OME sample `tubhiswt-4D` — two channels, 43 timepoints, 10 planes, one field

| | |
|---|---|
| URL | `https://downloads.openmicroscopy.org/images/OME-TIFF/2016-06/tubhiswt-4D.zip` |
| Size, SHA-256 | 108,469,270 bytes, `5302ba69f9ab99743b92b2338f9e46743b71ba3c33a65efc55efc25e1414073c` |
| Content | 86 files `tubhiswt_C{0,1}_TP{0…42}.ome.tif`: tubulin and histone in a *C. elegans* embryo. Each file is a 10-page, 512 × 512, `uint8`, uncompressed OME-TIFF |
| Metadata | one OME `Image`, `DimensionOrder="XYZTC"`, `SizeC="2" SizeT="43" SizeZ="10"`, spread across the 86 files (a multi-file OME dataset) |

It covers what the primary cannot: two channels with a nuclear one (histone), real OME axes, and the Convert
OME-TIFF path. It is one field, and a single embryo rather than a field of cells, so it is a format and
plumbing test, not a biological one. Whether Convert OME-TIFF accepts a multi-file dataset of this shape at
all is not established; row E3 finds out first.

### Native ND2 and CZI: candidates, not inspected

`https://downloads.openmicroscopy.org/images/ND2/` and `…/Zeiss-CZI/` hold public sample files, including
`ND2/aryeh/multipoint.nd2` (277,604,034 bytes) and `ND2/karl/sample_image.nd2` (218,652,672 bytes). Their
dimensions were not read. Row E4 opens the candidates with the app's own readers (`pipeline.nd2_read`,
`pipeline.czi_read`) and records which, if any, is multi-position with Z and T; if none is, the oracle of row
T4 runs for ND2 and CZI on synthetic files only, and D3 says so (§8 Q7: no instrument file will be supplied).

## 5. Order of work

Two stages, each its own series of pull requests (§8 Q1, Q8; §8a Q37). This file stays until the last row of the last
stage closes.

**Stage 1 — one image per stack, and looking through a stack.** The four 2-D values of *Measure on*, importers
that keep stacks, and Review's Z bar.

1. **H** — the silent behaviours of §3.2. Independent of the feature, each is a defect today, and each is small.
2. **S** — the stack container, the schema field, the acquisition record. Everything else builds on S1.
3. **I** and **P** — importers keep stacks; the pipeline reduces at load. These two meet at T4. With them go
   the two rows that make the 2-D values work where the frame is not loaded by `_load_image_group`: **K0**
   (tracking) and **N1**, **N2**, **N6**, **G1**, **G4** (nanowell mode and its registration, on the locating
   image).
4. **R** — Review reads stacks. R1–R3 first (the decode door, the state, the control), then one row per tab.
   With them **N9** and **G3**: the Nanowells page and its registered views look through a stack (§8a Q38).
5. **E** — the end-to-end rows on public data run alongside: E0, E1 and E4 can start at once, and the rest
   follow the rows they exercise. E7 belongs to stage 2.
6. **T**, and **D1**, **D2** for what stage 1 changed.

**Stage 2 — Whole volume (3-D), with tracking and nanowell mode on volumes** (§8a Q37).

7. **V** — V1b first: it needs no GPU, and every other row of V builds on it. Only V1 (Cellpose in 3-D) waits
   on M2. The linker of V1b serves StarDist, and the seeded watershed and the classical
   segmenter as one of their two paths (V1c, V1d).
8. **E7** — the 3-D segmentation scored against the public reference stacks.

9. **K1–K11**, **K15** — tracking of 3-D objects, after V4. K4 waits on M6 and K9 on M7, which need a GPU
   host and a display; the stage cannot close until both are measured.
10. **N5**, **N7**, **N10**, **N12**, **G2** — nanowell mode as a volume. N5 waits on M10 (a GPU host).
    Until the rows of 9 and 10 land, *Whole volume* is disabled with its reason while tracking or nanowell
    mode is on (V10).
11. **D3** — reconcile, move the deferred rows to §9, and delete this file.

**Deferred — Each plane separately**: sections L and X, K12–K14, N3, N4, N8, N11, N13.

Rows within a section that share no files can go to separate workers; §7's `Depends` column is the order.
Workers share the container's CPUs, so each runs its own tests with `ALLWELL_TEST_WORKERS=1` and none runs a
whole lane (CLAUDE.md §6.1 #8).

## 6. Design review

The planned surfaces were reviewed for UX, UI and visual design by a reviewer reading the application as it
is (the theme, the control specs, the existing scrubbers, the two design trackers, the phone shell). This
section is that guidance, edited into decisions. Where it overrules the first draft of the design, the rows of
§7 follow this section, not the draft. File and line references are the reviewer's, read at `2e61869`; three of
its claims are marked unverified where they appear.

**§6.1–§6.10 are the first review, and they describe the four handlings that measure one image per stack**
(Max, Mean, Best-focus plane, One plane). They were written when the two every-plane modes were thought to be
cut, and are corrected here where the decisions of §8 made a statement false. §6.11–§6.18 are the second
review, for the every-plane modes and everything else decided since.

### 6.1 What the review changed

| First draft | Decision | Why |
|---|---|---|
| One app-wide current plane, saved with the dataset | The display choice is shared by the single-frame viewers only (Segmentation, Playground, smFISH), lives for the session, is cleared when a dataset is swapped, and is never written to disk. Every dataset measured on one image per stack opens on *As measured*; an every-plane run opens on a plane (§6.14) | `ImageViewState.reset_for_new_dataset` exists because carried-over display state "reads as the data rather than as a stale setting" |
| `Z handling` as the first row of *Image correction* | Its own card, **Z stack**, between *Channels* and *Segmentation* | *Image correction*'s folded summary is a two-decision line; and the setting gates the segmentation engine, so it must be read before *Segmentation* |
| Volumetric forces the engine to Cellpose | No engine is forced and none is required: every engine can measure a whole volume (§8 Q6). The one prerequisite left is the Z step, and a run without it is refused with that reason | The form never changes one control because another moved; it explains |
| Z as an Image Table row or column dimension, and a movie through Z | Z as a **Fixed** chip only. Rows, columns and the Z movie are later work (§9) | The builder is 1,878 lines, its phone sheet was a 2,961 px scroll, its three dimension swatches use the only three inks available, and movie mode is written around timepoints |
| A per-tile projection toggle in Cell Browser | Cell tiles (Cell Browser, the Scatter popup, Saved Cells) always show the measured image: in a volume run the cell's own centre plane, in a per-plane run the row's plane (§6.14) | One fewer way for a tile to show something the numbers did not come from |
| `[` and `]` step planes; swipe up/down on a phone | `,` and `.`; no swipe | `[` `]` need AltGr on several keyboard layouts; a vertical drag on a phone page already scrolls it and already pans the image |
| A caption "chip" on exports | The Z token joins the existing identity label every export already burns in | One source for the on-image label and the export title already exists (`image_table/image_compose.py::cell_identity_label`) |
| An "Advanced" disclosure for the plane range | One always-visible **Planes** row | The form already has a card called *Advanced*; a second meaning of the word confuses |
| A `sum` projection | Cut (§8 Q4a) | Overflows 16-bit storage |
| "Z handling", "Volumetric (3-D)", "Keep every plane" | **Measure on**, **Whole volume (3-D)**, **Keep all planes** | A label says what the user gets, not what the code does |

### 6.2 Where each control lives

| Surface | Control | Where, and what it mirrors |
|---|---|---|
| Convert ND2 / CZI | `Z stacks` choice, then the stride and the picker of §6.12 | The *Conversion options* card (`datasets/core/packed_form.py::packed_specs`), after the timepoint stride, visible only when the scan found more than one plane, locked while converting. The existing readout sentence is extended; no second readout |
| Convert OME-TIFF | the same choice, the same strings | its own form (`datasets/ome_import/controls.py`) |
| Zip Loose Folder | a `Z plane` schema field | the schema picker; no new control |
| Analyze | card **Z stack** | between *Channels* and *Segmentation*; the whole card visible only when the input scan found stacks. Rows in order: **Measure on**, **Plane** (only for *One plane*), **Planes** (hidden for *One plane*), **Use every nth plane** (hidden for *One plane*), **Z step (µm)** (only for *Whole volume*); §6.12 has the notes |
| Analyze | layout readout | the existing layout label gains the stack sentence |
| Segmentation | Z bar | **under the image, in the tool row where Zoom lives**, not in the control band: a scrubber belongs beside the image it scrubs (the band itself wraps, §6.11) |
| Playground | the same bar | under its preview |
| smFISH | the same bar | under its image |
| Image Table | a `Plane` Fixed chip | the Fixed area only; named `Plane` so that the application has one word |
| Home ▸ Pipeline info | four rows | the existing *Acquisition* section |
| Home ▸ QC Triage | no new column | the text goes in **Problem** |

### 6.3 Names and words

House vocabulary, which the new strings follow: control labels say **FOV**, table headers say **Field**, prose
says "field"; **Timepoint** everywhere; counts read **Z-plane(s)**; positions read `5 / 12`; an unset value
reads **not set** or **not recorded** in the secondary ink. Labels are sentence case with no colon.

**Plane numbers are 1-based on screen and in every string a person reads. In `pipeline_info.json`, the CLI and
the field-quality record they are 0-based, and the key names say so (`plane_index`).** One function converts,
and row P3 owns it.

| Where | String |
|---|---|
| Converter choice | label `Z stacks`; options `Keep all planes` (default), `Max projection only` |
| Converter tooltip | `Keep all planes stores the whole stack, so Analyze can choose how to combine it. Max projection only keeps one image per stack and cannot be undone.` |
| Converter readout tail | `11 Z-planes, kept · about 11× the size` / `11 Z-planes, max projection only` |
| Converter help | `Z stacks are kept whole unless you choose Max projection only` |
| Zip Loose Folder | field `Z plane`; readouts `11 Z-planes per image, stacked into one file each`, `Multi-page TIFs: 11 planes each` |
| Analyze card and row | `Z stack`; `Measure on` |
| Analyze options | `Max projection`, `Mean projection`, `Best-focus plane`, `One plane`, `Whole volume (3-D)`, `Each plane separately`, under the two captions of §6.13 |
| Analyze rows | `Plane` (placeholder `1 to 11`); `Planes` (shows `1 to 11 (all)`); `Z step (µm)` (placeholder `from the acquisition record`) |
| Best-focus tooltip | `For each field and timepoint, the sharpest plane of the segmentation channel. Fields and frames may sit at different depths.` |
| Analyze layout readout | `Z stacks: 11 planes, 0.5 µm apart` / `Z stacks: max projection at import (11 planes)` |
| Analyze folded summary | `Max projection · 11 planes` / `One plane · 6 of 11` / `Best-focus plane · planes 3 to 9` |
| Analyze disabled reasons | `This input has no Z stacks.` · `This dataset was projected when it was converted.` Every engine is supported with every value (§8 Q6). Until the tracking and nanowell rows of stage 2 land (§5), with *Whole volume* chosen (the wording names only the values offered): `Whole volume and Each plane separately do not run with nanowell mode yet. Choose a projection or one plane.` and the same for `Track cells` |
| Analyze preflight | `Whole volume holds 11 planes per image in memory. Workers reduced from 8 to 3.` |
| Z bar choice | label `Show`; options `As measured`, `One plane`, `Max projection`, `Mean projection` |
| Z bar readout and tips | `6 / 11`; `Previous plane. Key: ,` and `Next plane. Key: .` |
| On-image chip | `As measured · max of 11 planes` · `As measured · best-focus plane 4 of 11` · `Plane 6 of 11 · measured on max projection` · `Mean of 11 planes · measured on max projection` |
| Z bar disabled reasons | `Planes need the dataset's in/ folder.` · `This field has one plane.` |
| Stage options disabled | `Corrected images exist only as measured.` |
| Edit tools disabled | `Switch Show to As measured to edit.` |
| Burned-in label token | appended to `A01  GFP  0 h  FOV:1`: `Z:max`, `Z:mean`, `Z:6/11`, `Z:focus 4/11` |
| Pipeline info rows | `Z planes`, `Measured on`, `Planes used`, `Z step`. A dataset from before this work reads `Z planes: not recorded`; never "1" |
| QC Triage Problem | `Best focus on the first plane (1 of 11). The stack may have missed focus.` |
| Run summary | `7 of 96 fields focused on an end plane` |
| Concatenate / Merge refusal | `These datasets were measured differently: A on max projection, B on mean projection. Re-run one so they match.` |
| Restored plane out of range | `Plane 14 is not in this stack (11 planes). Using 11.` |
| Undecidable file | `Cannot tell a 3-plane stack from a color image. Re-convert this dataset.` |

### 6.4 Displayed against measured: the rules

This is CLAUDE.md §7's rule — a substituted image must never be indistinguishable from the real one — applied
to a feature whose whole purpose is to let the user look at an image other than the one that was measured.

1. **The default view is what was measured.** It is the first option, it is called *As measured*, and it is
   never restored from disk.
2. **A neutral chip on the image states the view whenever the dataset has stacks**, the as-measured case
   included (`widgets/status_chip.py`, tone `neutral`). Not amber: amber is an alert, and this is the user's
   own choice.
3. **Anything other than the measured image is look-only.** Mask outlines draw **dashed** (a pattern, not a
   colour). The hover intensity readout is prefixed `measured:`. The `> threshold` and binary renders are
   disabled, because they would be computed from pixels the run never measured. Mask editing and delete are
   disabled, with the reason.
4. **Stage and Z are one decision.** Corrected and flat-field images exist only for the measured image, so any
   other *Show* value switches Stage to Raw and disables the other two Stage options, with the reason. The chip
   then reads `Raw · plane 6 of 11 · measured on max projection`.
5. **Every exported image carries the Z token in its identity label** — figure, movie, PowerPoint — through the
   one function that already writes that label. The token is present for *As measured* too, so an unmarked
   image only ever means "no stack".
6. **Cell tiles are always as measured.**
7. **Plots carry the handling in Details and in the saved figure's note**, not on the canvas.
8. **Mixing is refused**: Concatenate and Merge Plates refuse differing handling; Validate reports it.
9. **A dataset projected at import says so**, in Pipeline info and in the Analyze readout. The absence of a Z
   bar is not the message.

### 6.5 The Z bar

- **Built from the parts of the Tracking frame bar** (`review/features/tracking/editor_frame_bar_view.py`): two
  icon chevrons, a number readout whose minimum width is pinned to its widest value so that stepping from 9 to
  10 does not move the slider, and `widgets/styled_slider.StyledSlider`. Those parts are extracted into a
  widget in `widgets/` with no app knowledge; the tracking class itself is not imported, because it carries
  jump-row logic.
- **Layout**: `[Show ▾] [‹] [›] 6 / 11 ━━━●━━━` in one row at control-row height. The slider stretches, under
  a **maximum** width (never a fixed one, CLAUDE.md §7.10 #3). *Show* is a plain choice; if it is ever built as
  a menu button, CLAUDE.md §7.12 applies.
- **Mode coupling**: stepping or dragging while *Show* is not *One plane* switches it to *One plane*. Choosing
  *As measured* greys the slider and keeps its position.
- **Ends**: clamp, and disable the chevron. No wrap.
- **Keys**: `,` and `.`. Neither is bound today. The arrow keys are not taken: they mean frames in Tracking.
- **Mouse**: the wheel over the slider scrubs. Over the image, Shift + wheel scrubs, reading both delta axes
  because macOS turns Shift + wheel into a horizontal delta. (What the plain wheel over the image does today
  was not read by the reviewer; the implementer reads `review/features/preview/panel_view.py` before binding.)
- **Ragged depth**: the slider's range is the displayed channel's plane count; a channel switch clamps the
  plane and updates the count; in an overlay, a channel without that plane draws the named placeholder
  `(no plane 9 · GFP has 7)`, as `review/data/frame_load.py::missing_frame_note` does for a missing frame.
- **Latency**: decode off the UI thread. During a drag keep the last image and update only the readout, in the
  secondary ink; render on a throttle of about 100 ms and on release. Prefetch two planes either side. The
  first scrub of a frame may pay for the whole stack (§4 M1): the bar shows `Loading planes…` once. The two
  projection display modes need every plane; compute once per frame and cache.
- **Mixed dataset** (some fields stacked, some not): the bar stays in place, disabled with
  `This field has one plane.` It is not hidden per frame, or the image would jump.

### 6.6 What a user sees, and when

- **Never has a stack**: nothing new on any surface, except reworded converter help.
- **First conversion of a stack**: one new choice, shown after the scan finds more than one plane, and the
  size in the readout before Convert is pressed.
- **First run on stacks**: the *Z stack* card, one row at its default, *Planes* reading "all". The results
  equal what conversion used to produce.
- **First Review of a stack dataset**: the bar under the image on *As measured*, and the chip.
- **Hidden until asked for**: *Plane*, *Z step*.
- **Hidden against disabled**: hidden when the input or dataset has no stacks (the per-row `visible=`
  predicates of `analyze/qc_controls.py`); disabled with a reason when it has stacks but this frame cannot be
  scrubbed. One exception: a restored preset or sidecar holding a non-default Z setting on an input with no
  stacks shows the row disabled with its reason, as `focus_cut_dropped` does.

### 6.7 Phone layout

- The scrubber stays **under the image**, not in the ⚙ Controls sheet: a scrubber is only useful while the
  image is visible. Only the *Show* choice goes in the sheet.
- Chevrons at the 44 pt floor (`core/phone_layout.py`); the slider on its own full-width row; the widget
  declares its phone form in its constructor (`widgets.form_registry.declare`).
- No fixed widths; the readout is sized from font metrics.
- Each surface hidden until used gets its own phone-size test through its page's real builder (CLAUDE.md
  §7.10 #1): the *Plane* row, the *Z step* row, the bar on a stack frame. The every-page tour needs a stack
  dataset or it never sees any of this.
- The Analyze card is an ordinary form card; `ui/phone_fit` has turned a stepper row into a column before, so
  the *Planes* row is measured.

### 6.8 Accessibility and visual design

- Nothing is said by colour alone: off-measured is the chip's text plus the dashed outline; a disabled control
  shows its reason.
- The burned-in label uses Image Table's existing chrome font and backing, so it is legible over bright and
  dark images.
- *Planes* is a spec `RANGE` or `NUMBER` control, not `widgets/range_slider.py`, which holds floats and snaps
  to powers of ten.
- Unset values are in the secondary ink, not the disabled ink.
- *Show* is a choice: not a switch (those are inspector rows only) and not a segmented control (four long nouns
  would crowd the row).
- No hardcoded colours or pixels: `ui.theme.Colors` / `Spacing`, and named module constants for geometry.
- The slider takes focus and the arrow keys *while focused*; the chevrons get the shared focus ring.

### 6.9 Risks the review found that the plan had not

Each is a row in §7 or a question in §8.

1. **The intensity scale moves.** Maximum, mean and a single plane give different intensities for the same
   cell. Every saved ON threshold, gate, auto-threshold, focus cut and LUT becomes wrong after a re-run with a
   different handling, and nothing says so. Row P9.
2. **Reuse** must be keyed on *Measure on*, *Planes* and *Plane*, or half a plate is silently measured
   differently (CLAUDE.md §7.7 #3). Row P1.
3. **Phase and brightfield.** A maximum projection of a brightfield stack is not a usable image, and the form
   offers a label-free preset and nanowell runs judge rim focus. Decided by §8 Q9: a phase channel takes its
   own best-focus plane under a projection.
4. **Best focus picks a different plane per field and per timepoint.** Fields become less comparable in thick
   samples, a time lapse flickers, and one nuclear-channel plane ignores chromatic offset. The tooltip says so;
   §8 Q10 keeps the unit at the field and timepoint.
5. **The Playground and the nanowell "Test detection…" must apply the run's handling** (CLAUDE.md §7.11). Row
   P7.
6. **The per-cell focus column measured on a projection is a different quantity.** Row P10.
7. **Disk and upload.** The pre-run disk check sizes from the largest image and will refuse more runs; a
   remote run uploads several times the data. Rows S5, P6.
8. **Blank wells.** Flat-field and background frames must be reduced exactly as the samples are. Row P2.
9. **Word collisions.** "Stage" already means the correction stage, a Triage column and a stage position.
   "Projection" is a code concept in `datasets/job_queue/projection.py`; whether that word reaches the screen
   was not checked. Row R4 checks before the strings ship.
10. **An incremental run after the handling changed** must refuse or redo, never mix. Row P1.

### 6.10 Acceptance checks, observable on screen

**Converters.** A single-plane file shows no `Z stacks` row. An 11-plane file shows it with `Keep all planes`
selected and the size in the readout before Convert. After `Max projection only`, Pipeline info reads
`Measured on: max projection at import (11 planes)`.

**Analyze.** No stacks: no *Z stack* card. With stacks: the card sits between *Channels* and *Segmentation*
and its folded header reads `Max projection · 11 planes`. Choosing *One plane* shows *Plane* and hides
*Planes*. Loading a preset with *One plane* onto an input with no stacks shows the row disabled with its
reason. An 11-plane dataset run at the default, and the same data converted with `Max projection only`, give
identical CSVs.

**Segmentation.** A stack dataset opens on `As measured` with the chip visible. Pressing `.` moves the readout
to `2 / 11` and *Show* to `One plane`; Stage reads Raw with the other two options disabled and explained;
outlines are dashed; the edit tools are disabled with a reason. At `11 / 11` the next chevron is disabled.
Stepping 9 to 10 does not move the slider's left edge. Reopening the dataset shows `As measured`. Renaming
`in/` disables the bar with the reason.

**Image Table.** The Fixed area offers `Plane`. An exported PNG, a movie frame and a PowerPoint slide each show the
`Z:` token, for *As measured* too.

**Other pages.** Cell Browser tiles show the measured image and no Z control. A field whose best plane is 1 or
N appears in QC Triage with the Problem text. Merging a max dataset with a mean dataset is refused with both
named.

**Phone (432 × 936).** The bar is under the image, chevrons at least 44 pt, no sideways scroll. A vertical drag
on the image still pans or scrolls and never changes the plane.

**Not examined by the review**: the OME-TIFF and Zip Loose Folder views, Cell Browser, smFISH, Nanowells and
Spatial code, `ui/phone_fit.py`, `widgets/lut_selector.py`, and the mockups under `_Docs/design/`. Rows that
touch those read them first.

### 6.11 The second review: what it covers and what it found

*Each plane separately* has been deferred since this review (§8 Q4b). Its guidance on that mode and on plane
as a plot variable, here and in §6.12–§6.17, is kept for when the mode is built; nothing of it ships now, and
the *Measure on* list has five values under its two captions until then.

The first review (§6.1–§6.10) was told that the two every-plane modes were cut. After the decisions of §8 and
§8a Q12–Q13 the design was reviewed again, for those two modes, for plane as a plot variable, for the Datasets
tools' Z-plane options, and for the nanowell and tracking surfaces. §6.12–§6.18 are that review, edited into
decisions. Its file and line references were read at `b36efe5` and are approximate to a few lines.

**The user's answers Q14–Q31 came after this review, and several overrule it.** So do two changed answers:
there is no planes limit (§8a Q13), and tracking and nanowell mode with *Whole volume* are built in the same stage as it and refused only
until their rows land (§8 Q8, §8a Q37), where the review had assumed both from the start. Where they do, the text below
follows the answer and is marked †: it was adapted from the review's guidance, and was not itself reviewed.
The overruled recommendations are: tracking each plane on its own (Q14 links the planes instead); nanowell
counts shown per plane or as a mean only (Q16b counts linked cells); one meaning for the mean over planes (Q20
offers two); every measured plane averaged with no control (Q22 adds a shared list); a field excluded across
all its planes (Q25 excludes per plane); one fold-change order and no baseline plane (Q27 offers both orders,
with the reviewer's as the default, and adds a baseline plane).

Five things the review found the plan had wrong about the application:

1. **The image tabs and the plots do not share a timepoint today.** `set_focus_tp` is called only from Heat
   Map, Distribution and their persistence. So the image viewers keep their own plane, for the session only
   (§6.1), and the plots share a focus plane among themselves. The two meet through cell focus alone: opening
   a cell from a plot takes the viewer to that row's plane. Sharing would also make every `,` or `.` key press
   re-aggregate every visible plot.
2. **The shared focus timepoint is shared by two tabs**, Heat Map and Distribution. Statistics, Spatial,
   Multivariate and Nanowells each hold their own timepoint, and each holds its own plane the same way.
3. **The control band wraps.** Its scope zone is a `FlowLayout` (`widgets/control_band.py`); "already full"
   means "will wrap", not "will break". A band group keeps two controls in one flow item, which is how `Plane`
   stays beside `Timepoint`.
4. **Multivariate's Timepoint is a choice whose first entry is `All timepoints`**, not a list.
5. **Nothing on screen is called "Force".** The run scope reads `Skip it` / `Fill in what's missing` /
   `Redo it`.

Decisions on the remaining points, each mirroring something the application already does:

| Point | Decision | What it mirrors |
|---|---|---|
| Six values in *Measure on* | One choice, with two captions inside the list: `One image per stack` and `Every plane` | `ui.controls.spec.heading()`, as Multivariate's feature list uses it |
| The run's stride | A row `Use every nth plane` under *Planes*, in the Z stack card, with a read-only line stating the planes that result, in original numbers. The converter's row is `Keep every nth Z-plane`: "keep" discards at import, "use" reads at run | *Pool replicates* sits in Data "because it changes what each number is" |
| *Show* in an every-plane run | Three values, `Plane` (default), `Max projection`, `Mean projection`. No *As measured*: with a live slider under it the word would mean two things | §6.5 greys the slider under *As measured* |
| A mask edit on a 3-D object | Said in text at the tool: a notice while a tool is armed, the delete tool's tooltip, the status line after an edit; an edit that would split an object is refused | the edit-tools-disabled reason lives on the tool |
| Where the plane controls go | Beside each timepoint control, of the same kind, in the same place: a band choice in one band group with `Timepoint`, or a `Planes` multi-picker beside `Timepoints` on the Data page | `nanowell/controls.py` (`k.band("where")`), `multi_pickers.plain_picker` |
| The combine switch | One shared control, built as *Observations* is, with each leaf declaring what it can draw | `plotting_band.OBSERVATIONS`, `FeatureDescriptor.observations`, `observation_band.py` |
| The spread across planes | A second switch beside `Spread across FOVs`; the `Error band` control keeps its one meaning (which statistic) | `review/core/statistics_specs.py` |
| Names | `Plane` and `Planes` as control labels and options; `Z-plane` as an axis title, which is read outside the app; `Z-plane(s)` for counts; list entries are bare original plane numbers | §6.3 |
| The converter's three Z rows | `Z stacks`, then `Keep every nth Z-plane`, then the `Z-planes` picker. Nothing hides under *Max projection only*: the stride and the picker decide which planes are projected | a restored selection the form hid would be ignored without a word |
| Conversion progress | a unit of progress is an `image`; `Z-plane` is used only for depth | — |
| Where the located-on image is stated | a neutral chip on the montage, and a row in Home ▸ Pipeline info | §6.4 rules 2 and 9 |
| A dataset mixing page-0 wells with re-run wells | an `attention`-tone notice on Home, a row in Pipeline info, the same sentence in Details of any figure that includes such a well, and a `Show wells` action | §6.4 rule 8, within one dataset |

### 6.12 Where each new control lives

Every Review row below is **hidden** on a dataset that is not per-plane (or not a volume, for the volume-only
ones). §6.6's "never has a stack: nothing new" stays true.

| Surface | Control | Where, and what it mirrors |
|---|---|---|
| Analyze ▸ Z stack card | `Measure on` | first row; one `CHOICE` with two `heading()` captions (`spec.py:154`) |
| | `Plane` | only for *One plane* (unchanged) |
| | `Planes` | hidden for *One plane* (unchanged) |
| | `Use every nth plane` | new row under `Planes`; hidden for *One plane*; a per-row `visible=` predicate as in `analyze/qc_controls.py:60-100` |
| | planes readout | a help-role label under the two rows, shown by the section as `qc_section`'s hints are (read: `qc_controls.py:15-18`) |
| | `Z step (µm)` | only for *Whole volume* (unchanged) |
| | phase note, per-plane note | help-role labels at the foot of the card, same mechanism |
| Analyze ▸ preflight | cost and refusal lines | the existing preflight list (`analyze/preflight.py`, not read) |
| Convert ND2 / CZI ▸ Conversion options | `Z stacks`, `Keep every nth Z-plane`, `Z-planes` picker | in that order after `Keep every nth timepoint` and the timepoint picker (read: `packed_form.py:84-90`). The picker is a sibling of `TimepointPicker` (read: `timepoint_picker.py:30-45`), hand-built by the page as that one is (`packed_form.py:10-11`). All three visible only when the scan found more than one plane; locked while converting (`_locked`, `packed_form.py:48-49`) |
| Convert OME-TIFF | the same three, same strings | its own form (`datasets/ome_import/controls.py`, not read) |
| Subset | `Z-planes` heading, hint, flow of ticks | after `FOVs`, before `Channels` (read: `subset/view.py:190-218`); shown or replaced by the refusal of §8a Q28 |
| Concatenate | plane count, Z step, handling per source; warnings | the existing preview and its one warning sentence (`scale_warning`, read: `concatenate_compute.py:511`, joined at `:715-721`); handling joins `COMPAT_KEYS` (read: `datasets/core/dataset_paths.py:562`) |
| Merge Plates | Z step conflict | the existing calibration refusal (not read) |
| Validate | `short_stack` finding | the findings list (not read) |
| Segmentation / Playground / smFISH | Z bar | under the image (unchanged). In an all-planes run *Show* has three values |
| Segmentation | edit notice | the tool row, beside the edit tools |
| Image Table | Fixed chip | unchanged in placement; **rename the chip `Plane`** so the app has one word (§6.2 says `Z`) |
| Heat Map, Distribution, Statistics, Spatial, Multivariate | `Plane` `CHOICE`, `compact=True` | the band, in one band group with `Timepoint` (`k.band("where")` pattern, `nanowell/controls.py:440-448`). Heat Map and Distribution read and write the shared focus plane as they do the focus timepoint; the other three hold their own, as they do for timepoint |
| Bar Plots, Response Curves, Scatter (both) | `Planes` `MULTI` | `k.data("Planes")`, a `plain_picker` button beside the Timepoints button (read: `barplot/controls.py:157-159`, `response/controls.py:181-183`, `scatter/controls.py:269-273`) |
| Bar Plots | `Group by` gains `Plane` | the existing `SEGMENTED` on Appearance ▸ Display (read: `barplot/controls.py:161-163`); three segments is within `SEGMENTED_MAX = 5` (`spec.py:92`) |
| Line Graphs | `X axis` (`Timepoint` / `Plane`) and a fixed `Plane` or `Timepoint` `CHOICE` | the band. Line Graphs has no spec module today (read: `statistics_specs.py:11-12`), so this is its first; the fixed control shown is the dimension not on the axis |
| Scatter (per cell) | `Color by` | replaces the `Color by time` switch (read: `scatter/controls.py:282-284`) with a `SEGMENTED` `Sample` / `Time` / `Plane` **on per-plane datasets only**; one selector rather than two switches that cannot both be on (the rule stated at `barplot/controls.py:168`) |
| Multivariate | `Plane` in `Color by` and in Rows / Cols | `COLOR_BY`, `FACET_FACTORS` (read: `multivariate/controls.py:30-31`) |
| Spatial | `Distances` (`2-D` / `3-D`) | band, after `Level`; Whole volume datasets only |
| Every Plotting leaf, Statistics, Batch Export panels | `Combine planes`, and on its page `Planes to average` | a Data row built with `plotting_band.make_mode_row` (`plotting_band.py:152-166`), whose page holds the three-way choice and the shared tick list of planes (§8a Q20, Q22) †; each leaf declares on the registry which of the two means it can draw, and shows static text for one it cannot |
| Shared Statistics panel | `Spread across planes` | `statistics_specs.specs()`, same row group as `Spread across FOVs` (`statistics_specs.py:50-62`) |
| Batch Export | plane multi-select; bar `Multiple planes`; scatter split / colour by plane | beside `multi_tp`, `sc_split_tp`, `sc_color_tp` (read: `batch_export/bar_panel.py:156`, `batch_export/controls.py:411-418`) |
| Review CSV, Cell Gating optimizer | `Plane` filter | beside their timepoint filter (not read) |
| Nanowells | `Plane` | `k.band("where")` with Well and Timepoint; pop-out gains a `Planes` `MULTI` beside `popout_tps` (read: `nanowell/controls.py:544-547`). The count metric is linked cells and needs no plane (§8a Q16b) † |
| Nanowells montage | located-on chip | on the montage, neutral tone |
| Tracking | none new for the tracks | in both every-plane modes a track follows a 3-D object (§8a Q14), so the page lists one set of tracks; the Z bar under the film chooses the plane shown; the table gains a `Planes` column (the planes a cell spans) and the inspector a `Z position` row † |
| Home | mixed-wells notice | top of Home; Pipeline info row `Measured on` |
| Fold-change controls | `Order` (`Mean, then fold change` / `Fold change, then mean`) and `Baseline plane` | beside the existing Control and Baseline (`review/core/fold_change_specs.py`); `Order` visible only under a mean (§8a Q27) † |
| Home ▸ QC Triage, field exclusions | a `Plane` column | per-plane datasets only: a row per (well, FOV, timepoint, plane) (§8a Q25) † |

### 6.13 Names and words for the new surfaces

| Where | String |
|---|---|
| Analyze `Measure on` captions | `One image per stack` · `Every plane` |
| Analyze options | `Max projection`, `Mean projection`, `Best-focus plane`, `One plane`, `Whole volume (3-D)`, `Each plane separately` |
| Whole volume tooltip | `Segments and measures each cell as one 3-D object. Cellpose works in 3-D. Other methods segment each plane and join the pieces that overlap.` |
| Each plane tooltip | `Segments and measures every plane as its own image. A cell that spans several planes gets one row per plane; the rows share a cell number.` † |
| Best-focus tooltip (rewritten for Q9, Q10) | `For each field and timepoint, the sharpest plane of the segmentation channel. Fields and frames may sit at different depths.` |
| Analyze row | `Use every nth plane`; placeholder `all`; tooltip `Measure every 2nd, 3rd… plane of the range. Applies to every choice of Measure on.` |
| Planes readout | `6 of 11 planes: 1, 3, 5, 7, 9, 11` · after an import stride `6 planes in this dataset (every 2nd of 11 acquired); using 3: 1, 5, 9` |
| Phase note | `The phase channel uses its own best-focus plane.` (shown for Max, Mean and Best-focus when a phase channel is present) |
| Per-plane note | `Every plane is segmented, including planes away from focus.` |
| Folded summary | `Whole volume (3-D) · 11 planes · 0.5 µm apart` · `Whole volume (3-D) · 11 planes · Z step not set` · `Each plane · 4 of 11 planes (3 to 9, every 2nd)` |
| Disabled reasons removed | `Nanowell runs measure a projection.` · `Tracked runs measure a projection.` · `Whole volume needs a Cellpose method. Choose one in Segmentation.` |
| Disabled reasons kept | `This input has no Z stacks.` · `This dataset was projected when it was converted.` |
| New refusal (run) | `Whole volume needs the Z step. Enter it in Z step (µm).` † Only with a Cellpose method, which has no per-plane path here. With the classical segmenter, the seeded watershed and the smFISH filter the run is not refused: the per-plane option is selected and the 3-D one is disabled with `Needs the Z step. Enter it in Z step (µm).` (§8a Q36). Entering a Z step in that row enables the 3-D options |
| Preflight | `Each plane separately measures 11 planes per image: about 11 times the run time and the output size.` · `Whole volume holds 11 planes per image in memory.` · `Wells in parallel reduced from 8 to 3 to fit memory.` (the form's own label, `advanced_controls.py:91`) |
| Converter rows | `Z stacks` (`Keep all planes` / `Max projection only`); `Keep every nth Z-plane` (placeholder `all`); `Z-planes` |
| Z-plane picker | noun `Z-planes`; empty `No Z-planes ticked`; reading `Reading the Z-planes… they are listed here once the source has been read`; missing `7 (not in this source)`; ragged `9 (not in every channel)` (the first four mirror `timepoint_picker.py:25-34`) |
| Converter readout tail | `11 Z-planes, kept · about 11× the size` · `11 Z-planes, every 2nd kept (6) · about 6× the size · planes 1 µm apart` · `11 Z-planes, max projection of 6 (every 2nd)` |
| Converter progress | `1,240 of 5,280 images` |
| Subset | heading `Z-planes`; hint before a source `Pick a source dataset to preview Z-planes.` (mirrors `_FOV_PICK_SOURCE`, `subset/view.py:60`); refusal `These results were measured on a max projection of planes 1 to 11. Planes cannot be removed from under them. Subset the unanalysed dataset, or re-run after cutting.`; whole volume: `… measured as a whole volume …` |
| Subset page blurb | `… chosen wells, timepoints, FOVs and/or Z-planes … Timepoints keep their original hours and planes their original numbers; nothing is relabelled.` |
| Concatenate preview, per source | `11 Z-planes, 0.5 µm apart, measured on max projection` |
| Concatenate warnings | `Z step differs: 0.5 µm in dataset 1, 1 µm in dataset 2.` · `Dataset 1 has 11 Z-planes and dataset 2 has 9.` |
| Concatenate / Merge refusal | unchanged from §6.3, extended: `… A as a whole volume, B on each plane separately …` |
| Validate | `A03 FOV 2, 4 h: 9 of 11 Z-planes` |
| Z bar `Show`, all-planes run | `Plane`, `Max projection`, `Mean projection` |
| Chip, Whole volume | `Plane 6 of 11 · measured as a whole volume` · `Max of 11 planes · measured as a whole volume` |
| Chip, Each plane | `Plane 6 of 11 · measured on this plane` · `Max of 11 planes · each plane measured separately` |
| Chip, plane the run skipped | `Plane 2 of 11 · not measured (run used planes 3 to 9)` |
| Chip, old wells | `Plane 1 of 11 · measured by an earlier version` |
| Edit notice, volume run | `Editing plane 6 of 11. A cell here is one object through its planes.` · delete: `Delete removes the cell from every plane (4 to 8).` · after an edit: `Cell 41 reshaped on plane 6. Volume and Z extent re-measured.` · refusal: `This would split cell 41 into two objects. Erase it on every plane, or delete it.` |
| Edit tools disabled (projection view) | `Switch Show to Plane to edit.` |
| Burned-in token | `Z:6/11` (plane view, both modes); `Z:max`, `Z:mean`; cell tiles in a volume run `Z:center 6/11` (US spelling: the app's labels read `Color by`, `Color map`; read: `multivariate/controls.py:149`, `heatmap/controls.py:231`) |
| Plot controls | `Plane`; `Planes`; picker face `Planes: 2 of 7` (the form `multi_pickers.py:3-4` gives for timepoints); no plane loaded `No plane is loaded.` (mirrors `NO_TIMEPOINT`, `heatmap/controls.py:50`) |
| Group / colour / facet option | `Plane` |
| Line Graphs | `X axis` with `Timepoint` / `Plane` |
| Axis title | `Z-plane` |
| Multivariate | `All planes`, tip `A cell appears once for every plane it was found on.` |
| Combine planes | row `Combine planes`; options `Each plane` / `Mean per cell` / `Mean of planes`; row summary `Each plane`, `Mean per cell · 7 planes` or `Mean of 7 planes`; tooltips `Mean per cell: each cell's value is averaged over the planes it appears on, then cells are combined as usual.` and `Mean of planes: each plane's value is worked out first, then the planes are averaged with equal weight. Counts are the mean per plane, never a total.` † |
| Leaf that cannot | under *Mean of planes*, on a per-cell view: `Mean of planes is not drawn here: each dot is a cell. Use Mean per cell.` † |
| Plane control while a mean is on | disabled, `A mean over planes is on. Averaging planes 3, 5, 7.`; the list on the *Combine planes* page is `Planes to average`, picker face `Planes: 3 of 7` † |
| Bar `Show` Beeswarm / Violin under *Mean of planes* | option disabled, tip `Each dot is a cell. Use Mean per cell to show cells.` (the `Option(enabled=False, tip=…)` pattern of `heatmap/controls.py:202-212`) † |
| Spread across planes | label `Spread across planes`; tooltip `The error band is taken across the planes' values, not across replicates.`; disabled `Turn off Spread across FOVs first.` |
| Details / saved-figure note | `Plane 6 of 11` · `Planes 3, 5, 7` · `Mean per cell over planes 3, 5, 7` · `Mean of planes 3, 5, 7, of each plane's mean` · `± SEM across 3 replicates` / `± SD across 3 planes` · `5 of 7 planes had cells in B03` · `One ON threshold for every plane` · `Fold change of each plane, then the mean` / `Mean over planes, then fold change` † |
| Count metric labels | `Cells` (linked cells, under *Mean per cell* and on the Nanowells page) · `Cells on plane 6` · `Cells per plane (mean of 7)` † |
| Threshold note | `One threshold for every plane. Planes away from focus are dimmer, so fewer cells pass there.` |
| Triage | a `Plane` column on a per-plane dataset; Problem text names the plane's own problem (`Out of focus`) † |
| Spatial | `Distances` with `2-D` / `3-D`; disabled `3-D distances need the Z step, which is not recorded.` |
| Nanowells | chip `Located on phase, best-focus plane · showing GFP, plane 6 of 11`; Details `Cells are counted once each, across the planes they span.` † |
| Tracking | table header `Planes` (`4 to 8`); inspector `Z position` → `12.5 µm (plane 6 of 11)` or `plane 6 of 11 · Z step not recorded`; `3-D distances need the Z step, which is not recorded.`; `Drift is corrected in X and Y only.`; mask tools disabled in a projected film `Edit masks on a plane, in Image Browser ▸ Segmentation.` † |
| Pipeline info | `Measured on` → `Whole volume (3-D)` / `Each plane separately` / `Plane 1 (earlier version)`; `Planes used` → `3, 5, 7, 9 of 11`; new row `Nanowells located on` |
| Home notice | `12 of 96 wells were measured on plane 1 by an earlier version; the rest on max projection. To re-measure them, run again with Redo it.` action `Show wells` |
| Restored plane missing | `Plane 14 is not in this dataset (planes 3 to 9). Using 9.` |
| Fold change | `Order` with `Mean, then fold change` (default) / `Fold change, then mean`; `Baseline plane` (placeholder `none`), tooltip `Divide each value by its own value at this plane.` † |
| Re-measuring | every string that tells the user how to re-measure says `Redo it`, the form's own word (`analyze/advanced_controls.py`); nothing on screen is called "Force" |

### 6.14 Displayed against measured in the two every-plane modes

**Whole volume run.**

1. There is no single measured image and no *As measured* entry. The default view is `Plane`, on the middle measured plane, never restored from disk.
2. The chip always ends `measured as a whole volume`.
3. A **plane view is the measured data**: outlines solid (the object's slice), hover intensity unprefixed, `> threshold` and binary renders enabled, edit tools enabled and addressed to that plane.
4. A **projection view is look-only**: footprints dashed, hover prefixed `measured:`, renders and edit tools disabled with `Switch Show to Plane to edit.`
5. A plane the run did not use (outside *Planes*, or skipped by the stride) is look-only with **no** outlines and the `not measured` chip.
6. Stage is free in every view: corrected images exist per plane (V4). §6.4 rule 4 applies only where the corrected image does not exist.
7. Cell tiles show the cell's own centre plane, token `Z:center 6/11`.
8. Exports carry the token as before; a projection export also carries the chip's second half in the figure note.

**Each plane separately run.**

1. The measured image of a row is its plane. Default view `Plane`, on the middle measured plane.
2. Chip `Plane 6 of 11 · measured on this plane`.
3. A plane view is measured data: that plane's own mask, solid, editable. An edit touches that plane's mask only, and the edited cell is linked to its neighbours on the planes above and below again (row L9). †
4. A projection view is look-only and draws **no outlines** (no mask belongs to it). Hover has no `measured:` value to show; it reads the displayed pixel, prefixed `shown:`.
5. Unmeasured planes: as rule 5 above.
6. Cell tiles show the plane of their row. A focused, saved or overridden cell names its plane wherever it names its FOV.
7. **Plots never pool planes without saying so.** Every figure's Details names the plane, the planes, or the mean, its kind and its planes; a count is of linked cells, or is worded per plane. †
8. A value that is undefined on a plane (no cells there) is left out of a mean and counted in Details; a count of zero is a measurement and stays in (CLAUDE.md §7).

Rules 5, 7, 8 and 9 of §6.4 stand in both modes. Rule 8 gains: a dataset that mixes handlings inside itself (wells an earlier version measured at page 0, beside re-run wells) says so on Home and in Details.

### 6.15 Phone layout for the new surfaces

| Surface | Rule |
|---|---|
| Analyze rows (`Use every nth plane`, readout, notes) | ordinary card rows. `row_text` pins a width when given one (read: `form_controls.py:114-120`, `extra={"fixed_width": …}`); give the new rows none, or a ceiling, per CLAUDE.md §7.10 #3. Each row hidden until a value is chosen gets a phone-size test through the real builder (§7.10 #1): the stride row, the readout at its longest (`6 planes in this dataset (every 2nd of 11 acquired)…`), both notes together |
| `Measure on` with captions | the list is Qt's own popup: measure it on a real offscreen screen (§7.10 #5); the longest entry is `Each plane separately` |
| Converter rows and Z-plane picker | the picker is a `MultiSelectButton` like the timepoint one; its menu at 120 planes must scroll, not grow. Test with a 120-plane source |
| Subset `Z-planes` | a `FlowLayout` of ticks as Timepoints and FOVs are (read: `subset/view.py:196-205`); wraps. The refusal sentence wraps (`setWordWrap(True)`, as `_wells_hint`, `view.py:176`) |
| Band `Plane` | on a phone the band is the ⚙ Controls sheet (the band declares form kind `controls`, read: `widgets/control_band.py:346`); `Plane` is one more form row. The tour's `"<page> ▸ Controls"` stop sees it only on a per-plane dataset, so R14 / E5 need one |
| `Planes` picker page, `Combine planes` page | inspector pages; rows at the 44 pt floor (`core/phone_layout.py:115`). The static "cannot" sentence must wrap to two lines at 432 px, not elide |
| `Spread across planes` | in the Statistics panel's row group with the FOV switch; measure the row with both switches and the SEM / SD control, since that group is one row at the desk (`statistics_specs.py:50-56`) |
| Bar `Group by` with three segments | measure at 432 px; a segmented control cannot give way |
| Scatter `Color by` segmented | same |
| Z bar | unchanged from §6.7. The edit notice sits on its own line under the tool row, never beside the slider |
| Chips | the longest (`Located on phase, best-focus plane · showing GFP, plane 6 of 11`) must wrap or elide with the full text in the tooltip; never widen the image column |
| Home notice | wraps; `Show wells` is a 44 pt button under the sentence |
| Tracking `Plane` | in the page's Controls sheet; the inspector row is text |

No surface gets a fixed width. No new swipe gesture.

### 6.16 Risks the second review found

Each is a row in §7.

1. **Planes the run did not measure are still in the file.** *Planes* and the stride leave unmeasured planes that the Z bar can show. They need a state (rule 5 above), and the plot `Plane` lists must offer only measured planes, by original number.
2. **Plane numbers after a cut.** Import stride, run stride and Subset each remove planes. If any of them renumbers, "plane 3" means three things. One rule everywhere: original acquisition numbers, on screen and in the CSV.
3. **A 0-based CSV beside a 1-based screen.** Settled by §8a Q26: the CSV counts from 1.
4. **"Force" is not a word on the form** (finding 5). §8 Q5's phrase must not become a string.
5. **Order of operations under the mean.** Mean of ratios is not the ratio of means: fold change, fraction-above-threshold, and Home ▸ Ratios all need the order stated once (§8a Q27) and written in Details.
6. **Counts multiply.** Any total over rows now counts a cell once per plane: Heat Map's "Cell count metric is a total rather than an average" (read: tooltip at `heatmap/controls.py:262-264`), plate dials, gating "events", Home receipts, Saved Cells counts. "Nothing pools planes silently" (section X) needs a guard stated against the registry, and each count label needs its plane.
7. **Planes are not replicates.** The Statistics tab must never take planes as n. Its Timepoint "is a test parameter like any other: it invalidates what had been run" (read: `stats/controls.py:103`); `Plane` and `Combine planes` must invalidate the same way.
8. **Three varying dimensions on one figure.** Bar clusters by well or timepoint with the other inside (two dimensions; `plot_state.py:182-188`); Response gives colour to the series and dashes to the timepoint (read: tooltip at `response/controls.py:178-180`), leaving no channel for plane. Rule to adopt: a figure varies at most two of wells, timepoints, planes; the picker that would make a third vary refuses in its own page with `Tick one timepoint to compare planes.`
9. **`All planes` in Multivariate** puts the same cell into a PCA or a clustering once per plane. Offer it only with its tip and the Details line; default to one plane.
10. **Saved views, saved plots, heat-map layouts and Batch Export recipes store a timepoint** (read: `heatmap_layouts.py:274-295`); they must store the plane and the combine mode, and restoring onto a dataset without that plane uses the named "not in this dataset" message, never a silent nearest.
11. **Ragged depth and short stacks.** A plane that exists in some wells only: a bar for a well without it draws the named placeholder, not a gap; a mean over planes whose plane sets differ by well says `planes vary by well` in Details.
12. **Unweighted mean.** A plane with three dim, out-of-focus cells weighs as much as the focal plane. The tooltip says "equal weight"; the manual shows the consequence.
13. **Global thresholds on dimmer planes** (§8a Q24) make "fraction above" fall with distance from focus, which reads as biology on a plane axis.
14. **Phase segmentation channel.** Q9 exempts the all-planes modes, so a label-free run in *Each plane separately* segments out-of-focus phase planes. Under Max / Mean with a phase segmentation channel, masks come from one plane and intensities from a projection of all. Both need a sentence in the card.
15. **§6.3's best-focus tooltip says "used for every channel"**, which Q9 makes false when a phase channel is present.
16. **Whole volume without a Z step.** The placeholder "from the acquisition record" may be empty; anisotropy then has no value. Refuse with the named reason, and put it in the folded summary. † The user's answer to §8a Q36 narrows the refusal to Cellpose methods; the other engines and the smFISH filter fall back to their per-plane option and say so.
17. **An edit that splits or merges a 3-D object** by erasing one plane's slice (B2).
18. **Tracks and nanowell counts in a per-plane run are only as good as the linking.** A cell split or merged between planes by the linker becomes two tracks or one, and a wrong count. The linker's accuracy is scored (E7) and stated in the manual, and a linked cell's planes are visible wherever the cell is named. †
19. **Nanowell statistics on counts** (starting count, cohort, rare responders): every page control is a requirement there (CLAUDE.md §7.11). They run on linked-cell counts (§8a Q16b); a count "on plane 6" is never fed to them. †
20. **Disk.** *Each plane separately* writes processed images, labels and overlays as stacks: output grows about N times, not only run time. Preflight says both.
21. **Word collisions.** `Planes` now names a range row, a picker and (if not renamed) a mode: hence `Combine planes`. `Z` (Image Table chip) against `Plane` (everywhere else): rename the chip.
22. **Split View.** The focus timepoint emits only in Split View and is otherwise picked up on next show (read: `heatmap/controller.py:245-249`); the focus plane must copy that exactly or the two panes disagree.
23. **Picker scale.** 120 planes as tick boxes (Subset, converter, `Planes` page) is a long page; the timepoint pickers have the same shape, so it is parity, but it needs a test at that size.
24. **Two means with similar names.** *Mean per cell* and *Mean of planes* give different numbers for the same figure, and differ again by the fold-change order. Details states the kind, the planes and the order on every figure, and a saved plot stores all three. †
25. **Exclusion per plane multiplies the Triage table** by the plane count, and a field excluded on some planes only changes what *Mean of planes* averages for it: Details counts the planes that contributed. †

### 6.17 Acceptance checks for the new surfaces, observable on screen

**Analyze.** `Measure on` lists five values under two captions (six once *Each plane separately* is built); a caption cannot be chosen. *One plane* hides `Planes` and `Use every nth plane`. Planes `3 to 9`, every 2nd: the readout reads `4 of 11 planes: 3, 5, 7, 9` and the folded header `Each plane · 4 of 11 planes (3 to 9, every 2nd)`. *Whole volume* with no Z step: the header ends `Z step not set` and Run is refused with the named reason. With a phase channel and *Max projection* the phase note is visible; with *One plane* it is not. A 120-plane input under *Each plane separately* is not refused: preflight states 120 planes, the time and the output size, and the reduced worker count. Until stage 3, turning Nanowell or Track cells on with an every-plane value shows that value disabled with its reason.

**Converters.** A single-plane file shows none of the three Z rows. An 11-plane file shows all three; stride 2 makes the readout `11 Z-planes, every 2nd kept (6) · about 6× the size`. `Max projection only` leaves the stride and picker visible and the readout reads `max projection of 6 (every 2nd)`. A queued job restored with plane 14 on an 11-plane source lists `14 (not in this source)` ticked, and Convert is refused naming it. Progress reads `images`.

**Subset.** A raw stack dataset lists its planes, all ticked. A dataset analysed on max projection shows the `Z-planes` heading, the refusal sentence and no ticks. Cutting a per-plane dataset to planes 5 and 7: the copy's `Plane` control offers `5` and `7`, not `1` and `2`.

**Concatenate / Validate.** The preview shows plane count, step and handling per source; differing handling is refused naming both; differing step appears in the warning line. A 9-of-11 stack is reported as `A03 FOV 2, 4 h: 9 of 11 Z-planes`.

**Segmentation, Whole volume.** `Show` has three values and opens on `Plane`, the slider live, the chip `Plane 6 of 11 · measured as a whole volume`. Outlines are solid on a plane and dashed on a projection. Arming an edit tool shows the plane notice; deleting says the cell left every plane. Stage offers all its options on a plane. A plane outside the run's range shows no outlines and the `not measured` chip.

**Segmentation, Each plane.** Stepping from plane 6 to 7 changes the outlines (a different mask). A projection shows no outlines. Stepping the Z bar does **not** change the Heat Map's `Plane`.


**Plots, per-plane dataset.** Every tab that shows `Timepoint` or `Timepoints` shows `Plane` or `Planes` beside it; on a dataset that is not per-plane none of them is present. First open: `Plane` reads the middle measured plane on every tab and Details names it. Choosing plane 3 on Heat Map and switching to Distribution shows plane 3. Bar `Group by` offers `Plane`. Line Graphs `X axis: Plane` draws planes on x with the axis titled `Z-plane` and shows a `Timepoint` control. Scatter `Color by` offers `Plane`. `Combine planes` set to *Mean of planes* on Bar is the same on Heat Map; `Plane` is disabled with its reason; Distribution shows the static sentence and Bar's Beeswarm entry is disabled with its tip; under *Mean per cell* both draw. Unticking a plane in `Planes to average` changes every open plot and its Details. `Spread across planes` appears only under *Mean of planes*, and the `±` note names planes or replicates. The cell count reads `Cells` under *Mean per cell*, `Cells on plane 6` on a plane, `Cells per plane (mean of 7)` under *Mean of planes*. With a baseline timepoint set, switching `Order` changes the values and Details names the order. Running a test, then changing `Plane`, clears the result. †

**Cell tiles.** A per-plane Cell Browser tile carries `Z:6/11` and matches the row's plane; a volume tile carries `Z:center 6/11`.

**Nanowells.** `Plane` sits with Well and Timepoint. The montage chip names the image the wells were located on and the one shown. The count metric is `Cells` and does not change with `Plane`; `Cells on plane 6` does. No entry sums planes. †

**Tracking.** In both every-plane modes the page lists one set of tracks, the table has a `Planes` column, and stepping the Z bar changes the image and not the tracks listed. The inspector shows `Z position` with µm and plane; with no Z step recorded the 3-D distances are absent with the reason. Mask tools are disabled on a projected film with the reason; link edits still work. †

**Old wells.** A dataset with 12 page-0 wells shows the Home notice with the count and `Redo it`; `Show wells` selects exactly those 12; a figure including one says so in Details; a figure of re-run wells only does not.

**Phone (432 × 936).** No new row scrolls sideways; the Controls sheet of every plot page on a per-plane dataset fits; `Group by` with three segments fits; the longest chip does not widen the page.

### 6.18 Not examined by the second review

- `ui/phone_shell.py`, `ui/phone_fit.py`, `ui/theme.py`: not opened. Phone guidance rests on `core/phone_layout.py:115` (the 44 pt floor), `widgets/control_band.py` (form kind `controls`) and §6.7.
- `analyze/form.py` beyond the section order (lines 86-100); `analyze/preflight.py`, `analyze/form_chrome.py`, `analyze/well_scope.py`, `analyze/nanowell_*`, `analyze/tracking_*`. Where preflight lines are drawn is inferred.
- `datasets/core/timepoint_picker.py` past line 60 (how a missing token is drawn was taken from its docstring); how the timepoint stride and picker compose; `datasets/ome_import/`, `datasets/import_loose/`, `datasets/merge_plates/`, `datasets/validate/` views and compute; `datasets/concatenate/view.py`. Whether any visible progress string says "planes" is not established.
- `review/features/lineplot/` (only the fact that it has no `controls.py`); `review/features/batch_export/` beyond three grep hits; Review CSV; Cell Gating; Home (Triage, Pipeline info, the notices area); Saved Plots; Saved Cells; Cell Browser; Image Table; Segmentation / `preview/panel_view.py`; Playground; smFISH.
- `review/features/nanowell/` beyond the spec list of `controls.py`; the montage, Details and statistics views.
- `review/features/tracking/` beyond the frame bar's docstring, the first 40 lines of `_inspector_reads.py` and the spec ids of `controls.py`; the inspector view and mask tools.
- `review/core/inspector_pages.py`, `inspector_panels.py`, `statistics_panel.py`, `plot_toggles.py`, `observation_band.py` past line 40, `review/features/registry.py` descriptors (only that `observations` is a declared field).
- `widgets/status_chip.py` beyond its tones; `widgets/multi_select.py`; `widgets/styled_slider.py`.
- The mockups under `_Docs/design/`, ARCHITECTURE.md and the manual.
- No code was run; every "read" is a reading, and line numbers are as printed today, within a few lines.

## 7. Rows

States: `open`, `in progress` (assigned to a worker in the current round, §10.0), `deferred` (not part of this body of work as now scoped; kept with its decisions, and moved to §9 when this file is deleted), `done` (with the evidence: the test that pins it, watched failing without the
change), `declined` (with the reason, here and at the site), `blocked` (on what).

### H — silent behaviours that exist today

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| H1 | Review's decoder no longer reads a stack as colour or averages it over its width. One rule for "colour or stack" shared with the pipeline; until R1 lands a stack decodes to the same plane the pipeline measures | `review/data/zip_members.py`, `pipeline/io.py` | — | open |
| H2 | A run that meets a multi-page input says so: a warning per well in the run log and a count in `pipeline_info.json`, visible in Home ▸ Pipeline Info. Kept as the record of §8 Q5: results an earlier version measured at page 0 read `measured on plane 1 (earlier version)` | `pipeline/io.py`, `process_microscopy.py`, `review/domain/viewer_state.py` | — | open |
| H3 | The schema guesser never offers a Z-looking slot as the channel, and says a Z token was seen | `util/schema_infer.py` | — | open |
| H4 | `auto_threshold` stops slicing the last axis of a 3-D array | `pipeline/auto_threshold.py` | — | open |
| H5 | Cellpose's "3D stack used" warning is muted only where a batch of 2-D crops is deliberately passed, not for the whole worker | `pipeline/cellpose.py` | — | open |
| H6 | Remote staging keeps a member by the schema's channel slot, as the pipeline groups it, not by substring | `services/remote_staging.py` | — | open |
| H7 | Every reader of an input or output image in §3.2 row k goes through one function, and a guard holds the roster of callers of `tifffile.imread` at that | `pipeline/nanowell_*.py`, `pipeline/tracking.py`, `review/features/nanowell/`, `review/features/smfish/`, `tests/` | H1 | open |
| H8 | A TIF whose first page is planar colour (RGB) is measured today at its red plane, and nothing says so; tifffile also writes a 3- or 4-plane `(Z, Y, X)` array as one planar-RGB page unless `photometric='minisblack'` is passed. A colour page is refused with the reason, or converted by a stated rule written into the run record, and is never silently measured at one channel; `pipeline/zstack.write_stack` and every test fixture that writes a stack pass `photometric='minisblack'` (§8a Q51) | `pipeline/io.py`, `pipeline/zstack.py`, `tests/` | H1 | open |

### S — the stack container, the schema, the record

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| S1 | `pipeline/zstack.py`, Qt-free: plane count without decoding; read one plane; streamed reductions (`max`, `mean`, `plane`, `best_focus`; no sum, §8 Q4a) with an optional range; write a `ZYX` multi-page TIF with axes metadata; tell colour from stack by metadata first and shape second. Listed in the remote manifest | `pipeline/zstack.py`, `services/remote_manifest.py` | M1 | open |
| S2 | The filename schema gains a `z` field: `SCHEMA_FIELDS`, the picker's labels, the CLI help, `PipelineSchema.z_idx`, `parse_filename`'s defaults, `schema_index_block`, a `_Z_RE` in the guesser, `TEXT_COLUMNS` | `util/schema.py`, `util/schema_infer.py`, `widgets/schema_picker.py`, `domain/image_identity.py`, `domain/text_columns.py`, `pipeline/pipeline_info_schema.py`, `process_microscopy.py` | H3 | open |
| S3 | The pipeline refuses an archive holding several members for one (channel, field, timepoint), naming Zip Loose Folder as the remedy; the Analyze planner shows the same verdict before the run | `pipeline/input_layout.py`, `process_microscopy.py`, `services/input_resolution_service.py` | S2 | open |
| S4 | The acquisition record carries the Z step and the plane count; the three readers stop discarding the Z calibration | `util/acquisition_record.py`, `pipeline/converter_record.py`, `pipeline/czi_read.py`, `pipeline/nd2_read.py`, `pipeline/ome_acquisition.py`, `pipeline/scan_cache.py` (`PARSER_VERSION`) | M5 | open |
| S5 | Disk and scratch estimates count planes correctly for a stack input (`capacity`), and the run's group count is unchanged | `pipeline/capacity.py`, `process_microscopy.py` | S1 | open |

### I — importers and the Datasets pane

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| I1 | The shared explode code writes a stack member, reports progress per plane, carries the plane count on `ExplodeResult`, and the resume signature includes the Z choice in all three tools (omitted when empty, so older markers still match) | `pipeline/explode_common.py`, `datasets/core/convert_marker.py`, `datasets/*/…_compute.py` | S1 | open |
| I2 | Convert ND2 can keep every plane | `pipeline/nd2_read.py`, `pipeline/nd2_explode.py` | I1 | open |
| I3 | Convert CZI can keep every plane; ragged depth per channel is recorded, not refused; `size_z` joins the multi-file agreement check; `missing_images` is redefined for kept stacks | `pipeline/czi_read.py`, `pipeline/czi_explode.py`, `pipeline/czi_set.py`, `pipeline/czi_acquisition.py` | I1 | open |
| I4 | Convert OME-TIFF can keep every plane, on both the multi-image and the packed path, without loading a whole position series; Z depth is checked per position | `pipeline/ome_explode.py` | I1 | open |
| I5 | The dataset records what was done to Z at import (kept, or projected and how), where Analyze and Review can read it | `pipeline/converter_record.py`, `datasets/core/convert_marker.py`, `util/acquisition_record.py` | S4 | open |
| I6 | The converters' forms offer `Z stacks` (§6.2, §6.3, §6.12, §6.13), their one readout sentence states plane count and cost before Convert is pressed, their help text stops promising a projection, and a queued job keeps the choice | `datasets/core/packed_form.py`, `datasets/ome_import/controls.py`, `datasets/*/view.py`, `services/job_recipes.py` | I1 | open |
| I7 | Zip Loose Folder understands the `z` field, assembles per-plane files into stacks, and reports multi-page files it found | `pipeline/well_plate_zipper.py`, `datasets/import_loose/` | S1, S2 | open |
| I8 | Validate reports ragged depth and the dataset's Z record; Concatenate and Merge Plates refuse to combine results measured with different Z handling (`COMPAT_KEYS`); Subset copies stacks intact | `datasets/validate/`, `datasets/core/dataset_paths.py`, `datasets/concatenate/`, `datasets/merge_plates/`, `datasets/subset/` | I5, P3 | open |
| I9 | The inventory: every option any Datasets tool offers for channels, timepoints or FOVs, tool by tool, each with a Z-plane counterpart or a written reason it has none (CLAUDE.md §7.11). Evidence: the table of §3.6.4, read at `b36efe5` from each tool's `controls.py`, view and `*_compute.py`; a document row, so there is no test. The rows it produced are I10a–I13a | this file, `datasets/` | — | done |
| I10a | The converters' timepoint picker's shared part is extracted and a **Z-planes** picker is built on it with the same three rules: everything ticked is no selection, nothing ticked is refused, a restored plane the source lacks is kept and marked | `datasets/core/timepoint_picker.py`, a new picker beside it, the three converters' `view.py` | I6 | open |
| I10b | The plane plan: `plane_plan(depth, stride, subset)` and a `kept_planes_note`; the stride and the pick on `ConversionParams`, in the form's problems ("Keep every nth Z-plane must be …", "Tick at least one Z-plane to convert.") and in the resume signature, omitted at their defaults so that a marker written before this work still matches; the record states the effective Z step and the original plane indices, and says when a pick leaves the step undefined | `pipeline/explode_common.py`, `datasets/core/convert_marker.py`, `datasets/*_import/*_compute.py`, `pipeline/*_explode.py` | I1, I5 | open |
| I10c | The converters' readouts: a plane phrase in all three summaries, Z in the OME header, the Z step in the CZI metadata readout, a note when the Z step is not calibrated, the kept-planes note in the logs; the progress counter that calls a written image a "plane" is renamed | `datasets/*_import/*_compute.py`, `nd2_import/view.py`, `ome_import/view.py`, `czi_import/metadata_readout.py`, `datasets/core/packed_convert.py` | I10b | open |
| I10d | A queued job and a recipe keep the plane stride; the plane pick is dropped, as the timepoint pick is (§8a Q30) | `services/job_recipes.py`, `tests/test_job_recipes.py` | I10b | open |
| I11a | Subset cuts Z-planes on a dataset that has not been analysed: `SubsetFilter.planes`; kept stacks rewritten; each written stack records its original plane indices so that cutting a cut stack again changes nothing; the in-place marker and the acquisition record follow | `datasets/subset/subset_compute.py`, `apply_raw.py`, `raw_compute.py`, `datasets/core/containers.py`, `pipeline/zstack.py` | S1, I5 | open |
| I11b | Subset and Z-planes on an analysed dataset: refused with the reason (§8a Q28). Filtering per-plane results to the planes kept is deferred with section L | `datasets/subset/subset_compute.py`, `apply.py`, `datasets/core/inclusion_carry.py` | I11a | open |
| I11c | Subset's page and queue: the **Z-planes** tick list, the run gate, the in-place warning, the job spec, the refusal of a job naming planes its input lacks, and the hint when the input is a job not yet run | `datasets/subset/view.py`, `controller.py`, `datasets/job_queue/projection.py` | I11a | open |
| I12a | Concatenate: the Z step joins the scale warning, differing plane count warns, a raw pair's depth is read from the acquisition record and a differing depth is warned about, naming both (§8a Q29), and the merged acquisition record carries both Z records | `datasets/concatenate/concatenate_compute.py`, `apply.py`, `in_place.py` | I5, I8 | open |
| I12b | Merge Plates: the Z step joins the calibration conflict, differing plane count warns, and the page states each source's plane count, Z step and Z handling before the run | `datasets/merge_plates/merge_plates_compute.py`, `view.py`, `util/acquisition_record.py` | I5, I8 | open |
| I13a | Validate: a short-stack finding per well, field, timepoint and channel against the recorded depth; the Z record against disk; a page-count probe whose cost is bounded and stated; the Z record is never repaired automatically | `datasets/validate/validate_compute.py`, `dashboard.py`, `apply.py` | I5, P3, S1 | open |

### P — the pipeline chooses the Z handling

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| P1 | `--z_handling`, `--z_plane_index`, `--z_range_index`, `--z_step_every` (§8a Q13; spelled as §10.1 rules): parsed, default `None`, all keyed in the settings digest, forwarded to `process_image_group`. A well an earlier version measured at page 0 of a stack keeps its numbers until it is re-run with *Redo it* (§8 Q5) and is recorded as such; an incremental run whose handling differs from a *recorded* one refuses or redoes, never mixes | `pipeline/cli_args.py`, `util/settings_digest.py`, `process_microscopy.py`, `pipeline/settings_record.py`, `tests/test_reuse_is_keyed_completely.py` | S1 | open |
| P2 | Every frame the run loads is reduced by the chosen handling; a phase channel always takes its best-focus plane under a projection (§8 Q9): the image group, the blank frames of `empty_well`, the input frames of `auto_threshold`, tracking, nanowells. Saturation is measured per plane before reduction; best focus is chosen once per field on the nuclear channel | `process_microscopy.py`, `pipeline/io.py`, `pipeline/empty_well.py`, `pipeline/auto_threshold.py`, `pipeline/tracking.py`, `pipeline/nanowell_task.py` (`load_phase`, `channel_loader`, `_read_tif`), `pipeline/nanowell_tiles.py`, `pipeline/nanowell_preview.py` | P1, H7 | open |
| P3 | The run records it: a `z` block in `pipeline_info.json` (planes, handling, range, step), the chosen plane per field in the field-quality record for best focus, and `read_pipeline_info` keeps the block with a legacy default. The remote fetch's recompute preserves it | `process_microscopy.py`, `pipeline/field_quality_record.py`, `review/domain/viewer_state.py`, `services/remote_fetch.py` | P2 | open |
| P4 | The Analyze input scan detects stacks (a page-count probe on sampled members) and the layout readout says so | `analyze/domain/input.py`, `services/run_detect.py`, `services/input_resolution_service.py` | S1 | open |
| P5 | The Analyze form's **Z stack** card (§6.2, §6.3, §6.6, §6.12, §6.13): the five values offered under two captions (*Each plane separately* is deferred and is not in the list), *Use every nth plane* and its readout of the planes that result, the phase note; its specs, its state, its run options, its argv, its folded summary, its restore from a sidecar (including the disabled-with-reason restore onto an input with no stacks), presets, and the Home receipts; the parity tests' fixtures updated | new `analyze/z_stack_controls.py` and `analyze/z_stack_section.py`, `analyze/form_state.py`, `analyze/form.py`, `analyze/section_summaries.py`, `analyze/pinfo.py`, `services/pipeline_service.py`, `review/features/home/collect.py` | P1, P4 | open |
| P6 | A remote run carries the option and the larger members: argv digest, staging, upload estimate, the single-flag whitelist | `services/remote_process.py`, `services/remote_batch_staging.py`, `services/remote_run_id.py`, `services/remote_staging.py` | P1, H6 | open |
| P7 | The Playground, the frame preview and the nanowell *Test detection…* reduce a stack exactly as a run with the same setting would | `services/frame_preview.py`, `review/features/image_browser/playground/` | P2, R1 | open |
| P8 | Best focus that lands on the first or last plane of a stack is flagged per field, counted in the run summary, and reaches QC Triage's Problem column | `pipeline/field_quality.py`, `pipeline/run_report.py`, `review/features/home/triage/` | P3 | open |
| P9 | A re-run that changes the Z handling says that saved thresholds, gates, the focus cut and LUTs were set on a different intensity scale; what is keyed on the handling, and what is only warned about, is decided per item and written down | `review/persistence/`, `review/features/home/`, `pipeline/auto_threshold_pass.py`, `analyze/preflight.py` | P3 | open |
| P10 | The per-cell focus column says what it was measured on when the frame is a projection, or is not offered for a projection; decided with the measurement in hand | `pipeline/field_quality.py`, `analyze/qc_controls.py`, `review/data/focus_gate.py` | P2 | open |
| P11 | With an smFISH channel and a projection chosen, the Z stack card and the smFISH tab's Details say that spots at different depths merge in a projection, so dense cells are undercounted. True of every plate projected at import until now. (Added by the assistant from the smFISH review, not asked for; decline it if unwanted). *Declined by the user on 2026-12-10 (§8a Q48): nothing is built.* | `analyze/z_stack_section.py`, `review/features/smfish/` | P5 | declined |
| P12 | An incremental run whose settings key differs from the one its output was measured with is refused, for **any** setting, not only the Z ones: today such a run writes a CSV that mixes old and new rows, the old rows winning the merge (`pipeline/io.py` about 858–970), and the remote path has no guard because the host never sees `--incremental`. The refusal names what differs and points at *Redo it*; it is enforced in the pipeline and on the client before a remote run is staged. P1's and P6's Z-only refusals become cases of this one (§8a Q49) | `pipeline/io.py`, `process_microscopy.py`, `services/remote_run_state.py`, `services/pipeline_runner.py`, `analyze/preflight.py` | — | open |

### R — Review

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| R1 | The decode door takes a Z view (a plane, or a projection); the decode cache is keyed on it; a stack's planes are cached under the memory budget; `dataset_dims` offers the plane list | `review/data/image_repository.py`, `review/data/zip_members.py`, `review/data/image_discovery.py`, `review/data/frame_load.py`, `review/data/dataset_dims.py`, `review/data/memory_budget.py` | S1, H1, M1 | open |
| R2 | One Z view on `ImageViewState` shared by the single-frame viewers, for the session only: cleared in `reset_for_new_dataset`, never written to disk, announced on `plot_options_changed` (§6.1) | `review/core/image_view_state.py` | R1 | open |
| R3 | The Z bar (§6.5, §6.7): the frame bar's parts extracted into one widget with no app knowledge, declared for phone layout; the Tracking frame bar rebuilt on the same parts | `widgets/`, `review/features/tracking/editor_frame_bar_view.py`, `ui/phone_shell.py` | — | open |
| R4 | Displayed against measured (§6.4, and §6.14 for a *Whole volume* run, where a plane view is the measured data and *Show* has three values): the on-image chip; the look-only rules (dashed outlines, the `measured:` prefix, threshold and binary renders and edit tools disabled with reasons); Stage coupled to *Show*; the `Z:` token in the one identity label every export uses. The words "Stage" and "Projection" checked for collisions first | `review/features/image_browser/`, `review/features/preview/panel_view.py`, `review/features/image_browser/image_table/image_compose.py`, `review/features/export/`, `review/features/batch_export/` | R2, P3 | open |
| R5 | Segmentation: the Z bar in the tool row under the image | `review/features/image_browser/review_image/`, `review/features/preview/panel_view.py` | R2, R3, R4 | open |
| R6 | Image Table: Z as a **Fixed** chip, saved with the table's own layout; the two `_ROOT_DIMS` become one. Rows, columns and a Z movie are §9 | `review/features/image_browser/image_table/` | R2, R3 | open |
| R7 | Cell Browser, the Scatter cell popup and Saved Cells thumbnails always show the measured image (in a volume run the cell's centre plane, §6.14), through `cell_crop`, and say so; no Z control | `review/data/cell_crop.py`, `review/features/image_browser/cell_browser/`, `review/features/scatter/`, `review/features/saved_cells/` | R2 | open |
| R8 | Playground | `review/features/image_browser/playground/` | R2, R3, P7 | open |
| R9 | smFISH, and the Tracking page's smFISH overlay | `review/features/smfish/`, `review/data/smfish_frames.py`, `review/features/tracking/_smfish_overlay.py` | R2, R3, H7 | open |
| R10 | Tracking: films and the editor show the run's projection and say so; re-measure reads through the shared reader | `review/features/tracking/` | R2, P2 | open |
| R11 | Nanowells: its readers, and the Z handling in each view's Details | `review/features/nanowell/`, `review/data/nanowell_images.py` | H7, P3 | open |
| R12 | Home ▸ Pipeline Info and QC Triage | `review/features/home/pipeline_info/`, `review/features/home/triage/` | P3, P8 | open |
| R13 | Every plot's Details names the Z handling, derived from the feature registry rather than a list of tabs | `review/core/`, `review/features/registry.py` | P3 | open |
| R14 | The every-page tour stops at the new surfaces, at every screen; phone-size tests for what appears only once a control is pressed | `tests/_page_tour.py`, `tests/` | R5–R9 | open |
| R15 | A dataset that mixes wells an earlier version measured at page 0 with re-run wells says so: a notice on Home with the count and a `Show wells` action, a row in Pipeline info, and the same sentence in Details of any figure that includes such a well (§6.11) | `review/features/home/`, `review/core/` | H2, P3 | open |
| R16 | A plane the run did not measure (outside the range, or skipped by the stride) can be shown and is look-only with no outlines and the `not measured` chip; every plane list on screen offers original plane numbers, (§6.14, §6.16). The plot tabs' plane lists are deferred with section X | `review/features/image_browser/`, `review/data/dataset_dims.py` | R4, P3 | open |

### V — Whole volume (3-D)

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| V1 | `--z_handling volume` with a Cellpose method, on the volume path V1b builds: native 3-D with the Z step as anisotropy; the worker count is capped by memory | `pipeline/cellpose.py`, `pipeline/parallelism.py`, `pipeline/cli_args.py` | V1b, S4, M2 | open |
| V1b | `--z_handling volume` by plane linking, and the volume path every engine shares (the stack kept through loading, the 3-D label image handed on): each plane segmented in 2-D and the plane masks linked into 3-D objects by overlap. The only path for StarDist, and one of two for the seeded watershed and the classical segmenter (V1c, V1d); the linking rule, its failure cases (a cell split or merged between planes) and its accuracy are written down | `pipeline/zstack_link.py`, `pipeline/stardist.py`, `process_microscopy.py`, `services/remote_manifest.py` | P1, P2, S4 | open |
| V1c | The classical segmenter in true 3-D (§8a Q32): the threshold, the distance transform with the Z step as anisotropy, the seeds and the watershed run on the whole volume, with no linking. The form offers it beside plane linking for this engine; it is the default (§8a Q32); without a recorded Z step the form selects plane linking, disables this option with the reason, and the run record states which was used (§8a Q36). Its memory on a real stack is measured, and both paths are scored with E7 | `process_microscopy.py`, `pipeline/zstack.py`, `pipeline/cli_args.py`, `util/settings_digest.py` | V1b, S4 | open |
| V1d | The seeded watershed in 3-D (§8a Q33): StarDist nuclei per plane are linked into 3-D nuclei, which seed one 3-D watershed of the cytoplasm, so that cytoplasm slices are never linked by overlap. Offered beside plane linking of both, and the default (§8a Q33); without a recorded Z step the form selects plane linking, disables this option with the reason, and the run record states which was used (§8a Q36); a seed outside the mask is reported, as the 2-D path reports it | `pipeline/stardist.py`, `pipeline/zstack_link.py`, `pipeline/cli_args.py`, `util/settings_digest.py` | V1b, S4 | open |
| V2 | Corrections applied per plane with 2-D fields; the smFISH LoG filter either per plane in 2-D or as one 3-D filter with the Z step, by a choice on the form (§8a Q35). The 3-D filter is the default; without a recorded Z step the form selects the per-plane filter, disables the 3-D one with the reason, and the run record states which was used (§8a Q36) | `pipeline/background.py`, `pipeline/flatfield.py`, `process_microscopy.py` | V1b | open |
| V3 | Measurement in 3-D: volume, Z centroid and Z extent join the shape catalogue; the 2-D shape columns are measured on the projected footprint; the centroid mapping is fixed; a stated border rule; region areas; edge focus with anisotropy | `process_microscopy.py`, `pipeline/shape_features.py`, `pipeline/field_quality.py` | V1b | open |
| V4 | Outputs: `_labels` and `_tophat` as stacks, the overlay as a projection; `label_frames` and `read_label_frame` accept them | `pipeline/output_images.py`, `pipeline/track_tables.py`, `review/data/effective_mask.py` | V3 | open |
| V5 | Review shows the plane's slice of a 3-D mask; mask edits are addressed by plane, with the persisted format versioned | `review/data/effective_mask*.py`, `review/data/mask_source.py`, `review/persistence/mask_edits.py`, `review/domain/mask_edits.py` | V4, R5 | open |
| V6 | Cell crops in 3-D: a cell's own centre plane, or its projection | `review/data/cell_crop.py` | V4, R7 | open |
| V7 | Spatial in three dimensions, in physical units, with a 2-D / 3-D choice | `review/domain/spatial_compute.py`, `review/features/spatial/` | V3 | open |
| V8 | The new columns reach the property pickers, Multivariate, size classes and the debris gate | `review/data/data_loading.py`, `review/core/channel_state_controller.py`, `review/features/qc/` | V3 | open |
| V9 | smFISH counts in a volume run, two columns (§8a Q34): above-threshold voxels inside the 3-D label (today's rule in 3-D, which counts a spot once per plane it appears on), and 3-D spots (above-threshold voxels grouped into connected spots, each counted once). Each column's name and description say which it is, and neither is presented as comparable with a 2-D run's pixel count | `review/data/smfish_frames.py`, `review/features/smfish/` | V4, R9 | open |
| V10 | The Analyze card offers *Whole volume (3-D)* (*Each plane separately* is deferred, §8 Q4b, and is not in the list), the *Planes* range, and the every-nth-plane row (§8a Q13), the choice between a 3-D watershed and plane linking for the classical segmenter and the seeded watershed (§8a Q32, Q33), the smFISH filter choice (§8a Q35), each opening on its 3-D option and falling back with the reason when no Z step is recorded (§8a Q36), with the memory, time and output-size cost stated in preflight before Run and the worker count reduced to fit. Until the rows of K and N land, in this same stage (§8a Q37), *Whole volume* is disabled with its reason while nanowell mode or tracking is on, and the CLI refuses the combination; K4 and N7 lift the refusals | `analyze/`, `pipeline/cli_args.py` | V1b | open |
| V11 | Auto-threshold samples a 3-D run correctly | `pipeline/auto_threshold.py` | V4, H4 | open |
| V12 | Tracking in the all-planes modes surveyed and its rows written. Evidence: §3.6.1, read at `b36efe5`; the rows are section K | this file | — | done |
| V13 | Nanowell mode in the all-planes modes surveyed and its rows written. Evidence: §3.6.2; the rows are section N | this file | — | done |
| V14 | Tile registration of stacks surveyed and its rows written. Evidence: §3.6.2 (registration exists only inside nanowell mode); the rows are section G | this file | — | done |

### K — tracking on stacks

K0 is needed in every Z handling. K1–K11 and K15 are tracking of the 3-D objects of a *Whole volume* run.
K12–K14 are what an *Each plane separately* run adds (it tracks its linked cells, §8a Q14) and are deferred
with that mode. (K16–K19 were rows for tracking each plane on its
own, drafted before Q14 was answered, and were withdrawn with that design.)

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| K0 | The tracking step on a stack input in the 2-D modes: the header counts pages, the memory check counts planes, the raw nuclear image is read through the shared reader and reduced as the run reduced it; the Z handling joins `field_is_current` and the record (`RECORD_FORMAT_VERSION` 2) | `pipeline/tracking.py`, `pipeline/track_tables.py`, `pipeline/tracking_launch.py`, `tests/test_reuse_is_keyed_completely.py` | P2, H7 | open |
| K1 | The step reads stacks: `read_field_stacks` and `FieldStacks` carry `(T, Z, Y, X)` | `pipeline/tracking.py` | K0, V4 | open |
| K2 | Centroids in three dimensions; drift estimated and corrected in XY on the projected masks; Z drift is not corrected, and the record and the page say so (§8a Q18a); `correct_stacks` checked on 4-D | `pipeline/tracking.py` | K1 | open |
| K3 | Tiling in XY with each tile keeping its full depth; the overlap from an equivalent diameter | `pipeline/tracking.py` | K2 | open |
| K4 | The linker on 4-D input with a model that accepts it; a model that does not is refused at the Analyze control and by the CLI with the reason; a 3-D case in the self-test | `pipeline/tracking.py`, `pipeline/cli_args.py`, `analyze/tracking_controls.py`, `services/remote_conda.py` | K3, M6 | open |
| K5 | The tables: a stored Z position, 3-D step, path, net displacement and MSD in µm when the pixel size and the Z step are recorded; without a Z step the 3-D distances are not computed, the XY ones still are, and the page says why (§8a Q18b); the field's 3-D shape in the record | `pipeline/track_tables.py`, `pipeline/tracking_launch.py` | K4, S4, P3 | open |
| K6 | The exchange archive: GEFF axes `t, z, y, x` with a Z scale | `pipeline/tracking.py` | K5 | open |
| K7 | Review's store and join on 3-D labels; units with a Z step | `review/data/track_store.py`, `review/data/effective_mask.py`, `review/features/tracking/units_compute.py` | K5, V4 | open |
| K8 | The film and the editor show a projection with each object's footprint, or the Z bar's plane, by the rules of §6.4 for a volume run; geometry edits follow V5 | `review/features/tracking/` (`_film_load.py`, `film_compute.py`, `_frame_masks.py`, `editor_view.py`, `editor_frame_bar_view.py`) | K7, R3, R4, R10 | open |
| K9 | The Motile Tracker round trip in 3-D, or its refusal with the reason if M7 finds it cannot | `review/features/tracking/bundle_compute.py`, `_motile_launcher.py`, `roundtrip_compute.py` | K7, K8, M7 | open |
| K10 | Re-measure on a volume run calls V3's measurement, or is refused with the reason | `review/features/tracking/_remeasure_reads.py`, `remeasure_compute.py` | V3 | open |
| K11 | A `(T, Z, Y, X)` tracked fixture with known answers; E6 gains a volume score against the challenge's truth | `tests/fixtures/tracked_dataset.py`, `tests/` | K1–K7 | open |
| K12 | An *Each plane separately* run is tracked on its linked cells: the 3-D label stack is built from the linked ids of L8 and goes through K1–K7; the record says the objects were linked, not segmented in 3-D | `pipeline/tracking.py`, `pipeline/track_tables.py` | K1–K7, L8 | deferred |
| K13 | Every plane's row of a per-plane dataset carries its cell's track: Review's join goes through the linked-cell id, never through `(fov, timepoint, nucleus_id)` alone, which would give every plane's cell 7 one track | `review/data/track_join.py`, `review/data/track_store.py`, `pipeline/track_tables.py` | K12, L3a | deferred |
| K14 | A per-plane tracked fixture in which a cell spans planes and another crosses them over time; a join test that fails on the silent cross-plane match | `tests/fixtures/tracked_dataset.py`, `tests/test_tracking_join.py` | K12, K13 | deferred |
| K15 | A field's stacks are streamed from disk through the linker instead of being held whole, so a volume above the in-memory limit is tracked rather than skipped (§8a Q31); a field that still cannot be tracked is named in the run summary and on the page | `pipeline/tracking.py` | K1, M6 | open |

### N — nanowell mode on stacks

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| N1 | Geometry is split from measurement: one 2-D geometry image per tile the phase channel's best-focus plane chosen per tile and timepoint (§8a Q15); the rule recorded in the grid block and in `located.npz`; a located well made under another rule is refused for reuse. This is also where a nanowell run reduces a stack in the 2-D modes | `pipeline/nanowell_task.py`, `nanowell_tiles.py`, `nanowell_located.py`, `nanowell_run.py` | S1, P1, P2 | open |
| N2 | The tile cache decodes a stack once and serves the geometry image and the planes; the thread and memory constants scale with the plane count, and preflight says so | `pipeline/nanowell_tiles.py`, `nanowell_parallel.py`, `nanowell_run.py` | N1, M1 | open |
| N3 | *Each plane separately*: the measurement loops over planes; site rows and cell rows carry the plane; seams renumber per plane; outlines and checkpoints are keyed with it; `SCHEME_VERSION` 2 | `pipeline/nanowell_run.py`, `nanowell_task.py`, `nanowell_outlines.py`, `nanowell_seams.py` | N1, L2a | deferred |
| N4 | A template and an empty reference per plane (§8a Q16a), with the earliest-template fallback and the drift flags keyed to match | `pipeline/nanowell_run.py`, `nanowell_reference.py`, `nanowell_measure.py` | N3 | deferred |
| N5 | *Whole volume*: 3-D crops, the 3-D segmenter, a cell counted once by its XY centroid, the 3-D cell columns, footprint outlines, and the site-level measures of §8a Q17: confluence, the area estimate and rim focus on the locating plane, integrated fluorescence over the whole volume | `pipeline/nanowell_measure.py`, `nanowell_run.py`, `nanowell_task.py`, `pipeline/cellpose.py` | N1, V1, V1b, M10 | open |
| N6 | *Test detection…* and the Playground in a stack run: the geometry image as a run makes it, and crops of a chosen plane or of the volume | `pipeline/nanowell_preview.py`, `services/nanowell_preview_job.py`, `analyze/nanowell_preview.py`, `review/features/image_browser/playground/nanowell_compute.py` | N1, P7 | open |
| N7 | Analyze and the CLI allow nanowell mode with *Whole volume*; preflight states time and memory | `analyze/nanowell_section.py`, `nanowell_controls.py`, `nanowell_preflight.py`, `pipeline/cli_args.py`, `util/settings_digest.py` | V10, N2 | open |
| N8 | Review's nanowell data on per-plane tables: the scheme-2 read, the plane list, one plane or the mean over planes in `collect`, and the plane in the keys of the cell gate, the size classes, the focus gate, the outlines and the overlay | `review/features/nanowell/collect.py`, `cell_gate_compute.py`, `size_class_compute.py`, `cell_outline_compute.py`, `overlay_compute.py`, `review/data/nanowell_focus_gate.py` | N3, X1 | deferred |
| N9 | The Nanowells page on a stack dataset (its plane control is deferred with N8): the owner-tile and full-montage reads go through the decode door with a Z view; Details state the Z handling and the image the wells were located on | `review/features/nanowell/image_compute.py`, `full_montage_compute.py`, `table_frame_compute.py`, `observation_compute.py`, `controls.py`, `review/data/nanowell_images.py` | N1, R1, R11 | open |
| N10 | The Nanowells page on a volume run: the new columns in the site metrics, the observations and the pickers; crops show the footprint or a plane | `review/features/nanowell/series_compute.py`, `observation_compute.py`, `cell_outline_compute.py` | N5, V8 | open |
| N11 | The Datasets tools on scheme-2 tables: Concatenate's linking, Validate's relabel and findings, and the carry through Subset and Merge Plates | `datasets/concatenate/nanowell_link.py`, `datasets/validate/nanowell_relabel.py`, `datasets/core/nanowell_tables.py` | N3, L7a | deferred |
| N12 | Rendered nanowell stacks with known answers, in the nanowell end-to-end roster; the helpers kept cheap (`tests/test_nanowell_test_helpers_stay_cheap.py`) | `tests/`, `tests/_lanes.py` | N5 | open |
| N13 | In a per-plane run a nanowell's cell count is its number of linked cells (§8a Q16b): the site row carries it, the page's count metric and its count statistics (starting count, cohort, rare responders) use it, and a count on one plane is offered only worded with its plane | `pipeline/nanowell_run.py`, `pipeline/nanowell_measure.py`, `review/features/nanowell/collect.py`, `series_compute.py` | N3, L8 | deferred |

### G — tile registration of stacks

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| G1 | Registration runs on the geometry image of N1; a non-2-D array passed to `register_tiles`, `build_montage`, `correlate_overlap` or `_AperiodicTiles` raises instead of returning nothing | `pipeline/tile_register.py`, `pipeline/nanowell_run.py`, `pipeline/nanowell_located.py` | N1 | open |
| G2 | Seam and fused images per stack (*Whole volume*) at the registered positions; per plane is deferred with N3 | `pipeline/nanowell_seams.py`, `pipeline/tile_register.py` | G1, N5 | open |
| G3 | Review's registered views (the full-resolution montage, the owner crops, the overlay) read a chosen plane at the registered positions | `review/features/nanowell/full_montage_compute.py`, `image_compute.py`, `overlay_compute.py` | G1, R1 | open |
| G4 | A rendered stack registers to the same positions as its geometry plane run alone, and a stack passed raw is refused loudly | `tests/test_tile_register.py`, `tests/_lanes.py` | G1 | open |

### L — Each plane separately (deferred)

**Deferred by the user on 2026-12-10 (§8 Q4b).** The rows stay, with the decisions made for them, for when
the mode is built.

Every plane of a stack is segmented and measured as its own 2-D image. The image members are unchanged (§2);
the *rows* gain a plane. L2, L3 and L7 as first written are split below after the survey of §3.6.3; L4a–L4c
became section X.

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| L1 | `--z_handling planes`: the image group is processed once per plane; processed images, masks and overlays are written as stacks whose page k belongs to plane k; label ids are independent per plane; a field's planes are written to the CSV contiguously and under one `filename` | `process_microscopy.py`, `pipeline/output_images.py`, `pipeline/fov_checkpoint.py` | P2, S1 | deferred |
| L2a | The per-cell row gains the numeric column `z_plane`, counted from 1 in original acquisition numbers (§8a Q26; a name outside `TIMEPOINT_COLUMN_NAMES` and `TEXT_COLUMNS`). The CSV merge key includes it when present and the duplicated literal of that key is folded into the one constant; the field-quality record's key and completeness gain a per-plane form. A dataset without the column merges exactly as today | `pipeline/io.py`, `pipeline/field_quality_record.py`, `pipeline/completeness.py` | L1 | deferred |
| L2b | Plane in Review's read path: kept by narrow reads, listed in the well summary (`SUMMARY_VERSION` 4), cached as the dataset's plane list, offered by `dataset_dims` | `review/data/narrow_rows.py`, `review/data/well_summary.py`, `review/core/dataset_state.py`, `review/data/dataset_dims.py` | L2a, P3 | deferred |
| L2c | `check_fov_labels` keys its duplicate test on the plane when present, so a per-plane well keeps its trusted field labels | `review/domain/fov_integrity.py` | L2b | deferred |
| L3a | `CellKey` and the three key builders carry an optional plane, empty when the rows have none, so every existing key compares equal | `domain/image_identity.py` | L2b | deferred |
| L3b | Cell overrides (format version 3), curation, the saved-cells gate and the dropped-cell outlines carry the plane | `review/persistence/cell_overrides.py`, `review/data/curation.py`, `saved_cells_gate.py`, `inclusion.py` | L3a | deferred |
| L3c | Saved cell sets (format version 2) accept entries with and without a plane and never drop one they do not recognise without saying so; the focused cell and its readers carry the plane | `review/persistence/cell_sets.py`, `review/core/cell_sets.py`, `cell_sets_state.py`, `focus_state.py` | L3a | deferred |
| L3d | Mask edits (format version 2) address a plane; `effective_mask` indexes and reads a plane's labels; the mask-edit projector's keys follow | `review/persistence/mask_edits.py`, `review/domain/mask_edits.py`, `review/data/effective_mask.py`, `review/features/tracking/mask_projection_compute.py` | L3a, L5 | deferred |
| L3e | A cell crop is loaded for a plane; smFISH counts are keyed and written back per plane | `review/data/cell_crop.py`, `review/features/smfish/worker.py` | L3a | deferred |
| L5 | In a per-plane run the image viewers show a plane with that plane's own mask, by the rules of §6.4 for this mode; mask editing addresses the plane | `review/data/effective_mask*.py`, `review/data/frame_load.py`, `review/features/image_browser/` | L1, R5 | deferred |
| L6 | Every tab of §3.5 is walked on a per-plane dataset and its row there is rewritten with what was found; Review CSV, Saved Cells, Cell Browser and Spatial each state the plane | `review/features/` | L3a–L3e, X4–X14 | deferred |
| L7a | Validate checks completeness per plane against the run's plane record, and tells a plane with no cells from a plane that was not measured | `datasets/validate/validate_compute.py`, `pipeline/completeness.py` | L2a, I13a | deferred |
| L7b | Subset's row filter and override copy, and Concatenate's override merge, carry the plane | `datasets/subset/apply.py`, `datasets/concatenate/apply.py` | L2a, I11b | deferred |
| L8 | Every *Each plane separately* run links its plane masks into cells with the linker of V1b and writes the linked cell's id on each row (the column's name is ruled in §10); a cell on one plane only is its own linked cell; the linking is scored with E7 (§8a Q19) | `pipeline/zstack_link.py`, `process_microscopy.py`, `pipeline/io.py` | L1, V1b | deferred |
| L9 | A mask edit on one plane of a per-plane run links the edited cell to the planes above and below again, and the rows' linked ids follow | `review/data/effective_mask*.py`, `review/domain/mask_edits.py`, `pipeline/zstack_link.py` | L3d, L8 | deferred |
| L10 | Field exclusion and QC Triage are per plane in a per-plane dataset (§8a Q25): a row and a key per (well, field, timepoint, plane); the field-exclusion file gains a version and loads a file written before this work unchanged; Details counts the planes that contributed to a mean | `review/data/field_exclusions.py`, `review/data/field_quality_cache.py`, `review/features/home/triage/`, `pipeline/field_quality_record.py` | L2a, L2b | deferred |

### X — plane as a plot variable (§8a Q12; deferred with section L)

Timepoint is built into each tab separately (§3.6.3), so plane is too: once in the aggregate core, once as
shared state, and then one row per surface. Nothing pools planes by default: until a tab offers plane, a
per-plane dataset shows the shared focus plane as a filter. The controls of X4–X20 are placed and worded by §6.11–§6.13.

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| X1 | The aggregate core is partitioned by (timepoint, plane): `threshold_free_arrays` returns the plane, the per-well population is keyed by it, and `aggregate` and `aggregate_well_cached` take a planes argument (none, one plane, each plane, the mean) that joins every cache key. `tp_col` is not reused for it | `review/data/data_loading.py`, `review/domain/well_population.py`, `review/domain/stats_compute.py` | L2b | deferred |
| X2 | A shared focus plane beside the shared focus timepoint: the state, a sync module, reset with the dataset, opening on the middle measured plane (§8a Q21), saved in the view state; the multi-pickers take a dimension; the cell pool carries the plane | `review/core/plot_state.py`, a module beside `review/core/timepoint_sync.py`, `review/core/multi_pickers.py`, `review/persistence/view_state.py`, `review/data/cell_pool.py` | L2b | deferred |
| X3 | A guard: each feature declares on the registry which frame dimensions it handles, and a feature that handles timepoint and not plane fails. It covers Statistics, Multivariate, Spatial and Batch Export, which the Plotting-leaf guard does not; ARCHITECTURE's seam table gains the row | `review/features/registry.py`, `tests/`, `_Docs/Markdowns/ARCHITECTURE.md` | X2 | deferred |
| X4 | Heat Map: one plane, following the shared focus plane; its layouts store it | `review/features/heatmap/` | X1–X3, D0 | deferred |
| X5 | Bar Plots: several planes, and plane as a grouping | `review/features/barplot/` | X1–X3, D0 | deferred |
| X6 | Line Graphs: plane as the x axis at a fixed timepoint, otherwise a fixed plane | `review/features/lineplot/` | X1–X3, D0 | deferred |
| X7 | Response Curves: several planes, a curve per (timepoint, plane) | `review/features/response/` | X1–X3, D0 | deferred |
| X8 | Scatter, per cell and aggregate: several planes, and colour by plane | `review/features/scatter/` | X1–X3, D0 | deferred |
| X9 | Distribution: one plane, following the shared focus plane | `review/features/distribution/` | X1–X3, D0 | deferred |
| X10 | Statistics: one plane | `review/features/stats/` | X1–X3, D0 | deferred |
| X11 | Multivariate: a plane list, and plane among the colour and facet factors | `review/features/multivariate/` | X1–X3, D0 | deferred |
| X12 | Spatial: one plane | `review/features/spatial/` | X1–X3, D0 | deferred |
| X13 | Batch Export: the shared plane selection and each panel's plane options; Saved Plots replay the plane | `review/features/batch_export/`, `review/features/saved_plots/` | X4–X12 | deferred |
| X14 | Review CSV's scope filter, the Cell Gating optimizer, and the cell export's scope take a plane that matches the plot | `review/features/review_csv/`, `review/features/home/cell_gating/`, `review/features/export/cell_scope_compute.py` | X1–X3, D0 | deferred |
| X15a | *Combine planes*, one shared control built as *Observations* is, with three values (§8a Q20): each plane; the mean per linked cell; the mean of each plane's aggregate. Each feature declares on the registry which it can draw, and shows static text for one it cannot | `review/core/plotting_band.py`, `review/core/plot_state.py`, `review/core/feature_registry.py`, the features of X4–X13 | X1, L8 | deferred |
| X15b | The two reductions, Qt-free: per linked cell (one value per cell from its planes, then aggregated as today, counts being cells), and of plane aggregates (unweighted, counts a mean per plane and never a sum, an undefined plane left out and counted). Details names the kind and the planes | `review/domain/`, `review/data/data_loading.py`, `review/domain/well_population.py` | X1, L8 | deferred |
| X15c | *Planes to average*: one shared tick list of the measured planes, on the *Combine planes* page, used by every plot under either mean (§8a Q22); saved with the view | `review/core/plot_state.py`, `review/core/multi_pickers.py`, `review/persistence/view_state.py` | X15a | deferred |
| X16 | Fold change with planes (§8a Q27): Control and Baseline apply within each plane; under a mean an `Order` choice, the mean first by default; a `Baseline plane` that divides each value by its own value at a chosen plane. Details names the order | `review/domain/fold_change.py`, `review/core/fold_change_specs.py`, `review/core/plot_state.py` | X1, X15b | deferred |
| X17 | `Spread across planes` beside `Spread across FOVs` under *Mean of planes*: SD, SEM and 95 % CI labelled "across N planes", off by default, each switch disabled with its reason while the other is on (§8a Q23) | `review/core/statistics_specs.py`, `review/core/plot_state.py`, `review/domain/stats_compute.py` | X15b | deferred |
| X18 | One gate, ON threshold, size class and debris gate per channel for every plane, with the note that planes away from focus are dimmer on the threshold row, in Cell Gating and in Details of a fraction-above figure (§8a Q24) | `review/core/threshold_note.py`, `review/core/plotting_band.py`, `review/features/home/cell_gating/` | X1 | deferred |
| X19 | Counts never total over planes: a guard, stated against the registry, that every count a feature shows on a per-plane dataset is of linked cells or is worded with its plane (Heat Map's cell-count metric, the plate dials, gating events, Home's receipts, Saved Cells) | `tests/`, `review/features/` | X15b | deferred |
| X20 | A figure varies at most two of wells, timepoints and planes: the picker that would make a third vary refuses on its own page with the reason; a saved view, a saved plot, a Heat Map layout and a Batch Export recipe store the plane, the combine mode and the planes averaged, and restoring onto a dataset without that plane says so and never takes the nearest | `review/core/multi_pickers.py`, `review/persistence/`, `review/features/saved_plots/`, `review/features/batch_export/` | X2, X15c | deferred |

### E — end to end on public data (§4a)

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| E0 | What the app does with a compressed TIF it cannot decode (LZW without `imagecodecs`) is established on the three install paths (GUI requirements, remote requirements, test stack) and made loud where it is silent; the test stack gains what the end-to-end tests need | `requirements.txt`, `tests/requirements-dev.txt`, `pipeline/io.py`, `.claude/hooks/session-start.sh` | — | open |
| E1 | A fetch-and-verify script for the two datasets of §4a: downloads to a cache outside the tree, checks size and SHA-256, and the tests that need them skip with the reason when the network refuses | `scripts/`, `tests/` | — | open |
| E2 | `Fluo-N3DH-CHO` becomes an All-Well dataset (one well, two fields, 92 timepoints, 5 planes) through Zip Loose Folder, and runs end to end at each of the four 2-D handlings, and as a *Whole volume* when V1b lands (scored by E7); a gated, slow test, with a short form of three timepoints for everyday use | `tests/`, `tests/_lanes.py` | E0, E1, I7, P2 | open |
| E3 | `tubhiswt-4D` through Convert OME-TIFF with planes kept and with planes projected, then the oracle of T4 on it; first establish whether the converter accepts a multi-file OME dataset at all | `tests/`, `pipeline/ome_explode.py` | E1, I4, P2 | open |
| E4 | The public ND2 and CZI samples are opened with the app's readers and the ones that are multi-position with Z and T are recorded in §4a with size and SHA-256, or the absence of any is | this file | E1 | open |
| E5 | The Review tour of row R14 runs on the dataset of E2, so every page is measured with a real stack and a real time lapse | `tests/_page_tour.py`, `tests/test_every_page_renders.py` | E2, R14 | open |
| E6 | Tracking on the dataset of E2 at the default Z handling, scored against the challenge's `TRA` truth for the projected stack; a number recorded here, not a pass mark | `tests/`, this file | E2 | open |
| E7 | 3-D segmentation of E2 scored against `01_ST/SEG` and `02_ST/SEG`, for Cellpose (V1) and for linked 2-D masks (V1b) separately; the scores recorded here | `tests/`, this file | E2, V4, V1b | open |
| E8 | *Declined (§8 Q11, as changed on a second asking).* No further search of public archives for one dataset that is multi-field, multi-channel, a Z stack and a time lapse: the combination is covered by the two datasets of §4a for what each holds, and by a rendered synthetic plate with known answers (T1) | this file | — | declined |

### T — fixtures, oracles, guards

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| T1 | Stack fixtures that carry the mess of real data: depths of 1, 3 and 4 (the colour trap), ragged depth across channels, 8-bit / 16-bit / float, a bare multi-page file, an ImageJ hyperstack, an OME file with axes, per-plane loose files; and a rendered multi-well, multi-field, multi-channel Z time lapse with known answers, which no public dataset provides (§8 Q11) | `tests/fixtures/` | S1 | open |
| T2 | A guard: input and output image members are read through one function (H7's roster, with a liveness test) | `tests/` | H7 | open |
| T3 | A guard: every Review feature that loads a frame passes the shared Z view, stated against the feature registry | `tests/` | R2 | open |
| T4 | The oracle: kept stacks run with `max` equal import-projected run as today, byte for byte, for each of ND2, CZI and OME | `tests/` | I2–I4, P2 | open |
| T5 | New test files join their lane rosters (`tests/_lanes.py`), and the guard-bite file gains a case per new guard | `tests/_lanes.py`, `tests/test_guards_bite.py` | T2, T3 | open |
| T6 | Datasets written before this work load unchanged: the legacy fixtures, and a projected-at-import dataset with no Z record | `tests/test_backwards_compat.py`, `tests/fixtures/` | P3, I5 | open |

### D — documents and closing

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| D0 | §2 and §6 of this file agree with §8 and §8a. Evidence (a document row, so no test): §2 rewritten; §6.1–§6.10 corrected in place; the second design review is §6.11–§6.18, with the text adapted after Q14–Q31 marked †. As first written: the six modes, the reused page-0 wells, the phase channel, what the Z bar and the *As measured* rules mean in the two all-planes modes; the design review is repeated for those two modes, which it was told were cut | this file | — | done |
| D1 | ARCHITECTURE.md describes Z as it now is: the module tree, §6.1, §6.2a–c, §6b, the sidecar and persistence sections, the Review data layer | `_Docs/Markdowns/ARCHITECTURE.md` | all | open |
| D2 | The manual: Data, Filename schema, Image correction, each converter, Playground, each image tab, CSV output format | `_Docs/Markdowns/README_WellViewer.md`, `ui/help_topics.py` | all | open |
| D4 | *Declined by the user on 2026-12-10: the tool is kept.* The measurement tool is removed once M2, M6, M8 and M10 are recorded here: the script, the launcher, the window, the button and its spec, the manifest line, the test file and its roster entry, and the paragraphs in ARCHITECTURE.md and the manual. (Decline this row to keep the tool) | `pipeline/zstack_measure.py`, `services/zstack_measure.py`, `analyze/zstack_measure_dialog.py`, `analyze/dialog_controls.py`, `analyze/remote_dialog.py`, `services/remote_manifest.py`, `tests/` | M2, M6, M8, M10 | declined |
| W1 | The rows are worked by parallel Sonnet implementers in worktrees, and each result is reviewed by a fresh Opus reviewer before it is merged into the integration branch, as §10.0 sets out; a rejected result is fixed and reviewed again. Stays open until the last stage's pull request | this file, the integration branch | — | open |
| D3 | Reconcile every finding of §3 against the tree, move the deferred rows to §9 with their decisions, then delete this file | this file | all | open |

## 8. Decisions made with the user

Asked one at a time on 2026-12-10, each with the alternatives set out; the answer is the user's. Where an
answer differs from the recommendation the tracker carried, the rows of §7 follow the answer. §2 and §6 have
since been rewritten to match (row D0); where they still disagree with this table, this table rules.

| ID | Question | Answer | What it changes |
|---|---|---|---|
| Q1 | Is true 3-D analysis in scope, or only a projection chosen at run time plus viewing? | **Both are in this tracker; the projection chosen at run time, with Z viewing, is built first**, and the every-plane modes follow as their own series of pull requests. (First answered "one body of work"; changed on a second asking) | §5's stages (two since §8a Q37). Section V waits on stage 1; within it only V1 (Cellpose) waits on M2 |
| Q2 | A stack as one multi-page image, or one file per plane? | **Multi-page TIF** | §2 stands |
| Q3 | What a converter does with a stack by default | **Keep all planes** | I6; M4 no longer decides anything |
| Q4a | Which 2-D reductions | **Max, mean, best-focus plane, one plane.** No sum | P1, P5 |
| Q4b | "Analysis on all planes" | **Both: Whole volume (3-D), and Each plane separately** (every plane segmented and measured as its own 2-D image, one row per cell per plane) | **Each plane separately was deferred by the user on 2026-12-10**, after comparing it with *Whole volume*: its rows are `deferred` and the mode is not offered. New section L. `--z_handling` takes `max`, `mean`, `best_focus`, `plane`, `volume`, `planes` |
| Q4c | One setting or one per channel | **One setting for every channel**; per channel stays later work (§9) | — |
| Q5 | Wells whose multi-page input an earlier version measured at page 0 | **Keep the old numbers until Force is ticked** (on the form the choice reads *Redo it*), and say what they are | P1: such a well *is* reused. H2 and R12 mark it `measured on plane 1 (earlier version)` wherever the Z handling is shown, so the kept number is never mistaken for a projection (CLAUDE.md §7) |
| Q6 | Engines for Whole volume | **Cellpose natively in 3-D; StarDist and the classical segmenter plane by plane, the plane masks linked into 3-D objects** | V1 splits: V1 (Cellpose) and V1b (linking), which needs its own accuracy evidence against `Fluo-N3DH-CHO`'s reference stacks (E7) |
| Q7 | Real instrument files | **No. Public data only** | M4 is declined. M5 and the per-format oracle run on public samples (E4) and synthetic files; what no public file exercises is listed by D3 as untested on real data |
| Q8 | The all-planes modes with tracking, nanowell mode, tile registration | **Refused at first, each with its reason; built afterwards.** (First answered "all three must work"; changed on a second asking) | V10 disables the every-plane values while nanowell mode or tracking is on. Sections K (tracking), N (nanowells) and G (tile registration) stay in this tracker, built in stage 2 with *Whole volume* since §8a Q37; K0, N1, N2, N6, G1 and G4 are needed for the 2-D values and belong to stage 1. V12–V14 were the surveys |
| Q9 | A phase or brightfield channel under a projection | **Always its best-focus plane**, whatever *Measure on* says, except under *One plane* and the all-planes modes; the card says so | P2, P5 |
| Q10 | The unit over which best focus is chosen | **Per field and timepoint**; the tooltip says fields and frames may sit at different depths | P2 |
| Q11 | No public dataset is multi-field, multi-channel, Z and time lapse at once | **The two datasets found, plus a rendered synthetic plate for the combination.** (First answered "search further first"; changed on a second asking) | E8 is declined. T1's fixtures include a multi-well, multi-field, multi-channel Z time lapse with known answers |
| — | (Instruction, 2026-12-10) In the Datasets tools | **Every option that exists for channels and timepoints is extended to Z-planes** | Rows I9–I13a: an inventory of those options first, then the converters' stride and picker, Subset, Concatenate and Merge Plates, Validate. Also §6.2 and §6.3, which the design review wrote without these controls (D0) |

### What the answers add that the plan had not costed

*Written when Q4b and Q8 were first answered. Since then the surveys it asks for were done (§3.6), Q8 was
changed to a later build (now stage 2, §8a Q37), and* Each plane separately *was deferred; the first bullet describes that deferred mode.*

The answers to Q4b and Q8 are the two largest changes to this tracker, and neither was explored before it was
written. The rows they add are stated; what they touch is partly known from §3 and partly not, and each of
these is surveyed (reproduced against the tree, CLAUDE.md §6.1) before its specification is written:

- **Each plane separately breaks the property §2 was built on.** With one row per cell per plane, a `nucleus_id`
  repeats within a `(fov, timepoint)`. §3.2 f and §3.4 list what assumes it does not: the CSV merge key
  (`pipeline/io.py::_MERGE_KEY_FIELDS`), `CellKey(well, fov, tp, nid)` and everything persisted by it
  (`review/persistence/cell_overrides.py`, `mask_edits.py`, `review/core/cell_sets.py`), the track link key,
  Review's aggregation (`data_loading._aggregate_timepoint`, which would count a cell once per plane), and
  `review/domain/fov_integrity.py::check_fov_labels`, which reads a repeated `nucleus_id` as untrusted field
  labels and switches off per-field spread for the well. The image *members* still do not gain a Z token; the
  *rows* gain a Z-plane column, and every consumer of rows has to decide what a plane is to it.
- **Tracking, nanowells and tile registration in the all-planes modes** were each going to be refused. Tracking
  is `(T, Y, X)` from the step through the tables, the viewer and the Motile round trip; nanowell detection
  reads montages per `(well, timepoint)`; tile registration returns nothing for a non-2-D tile. None of the
  three had been surveyed for what a third axis costs when the answers were given; §3.6 is those surveys.

## 8a. Questions raised after §8, and their answers

None. Q12 and Q13 were raised by the answers of §8; Q14–Q31 by the surveys of §3.6 and the second design
review (§6.11); Q32–Q36 by the user's questions about 3-D watershed and smFISH; Q37–Q39 by the audit made after *Each plane
separately* was deferred. Q40–Q49 by the specification of section P, and Q50–Q51 by that of sections H and S. All were put to the user on 2026-12-10, each with its alternatives, and are recorded here.

| ID | Question | Answer | What it changes |
|---|---|---|---|
| Q12 | In *Each plane separately*, what the plot tabs show | **Plane is a variable, as timepoint is**: an x axis, a grouping or a fixed filter in each plot; **with a switch to the mean of the metric over planes** | Section X (X1–X20), which replaced L4a–L4c after the survey of §3.6.3. This is the largest change to the plot tabs in the tracker: every Plotting leaf, Statistics, Multivariate and Batch Export's panels gain a dimension, found through the feature registry and not through a list of tabs (CLAUDE.md §3, *A new tab is not one edit*) |
| Q13 | How an all-planes run is bounded | **A plane range and every nth plane.** No refusal above a number of planes; the worker count drops to fit memory and preflight says so. (First answered with a planes limit as well; the user dropped the limit on a second asking) | P1 gains `--z_step_every`; range and stride are keyed for reuse. The stride applies to every Z handling, not only the all-planes modes, and the record states the planes actually used |
| Q14 | In *Each plane separately*, what tracking tracks | **The plane masks are linked into cells and the cells are tracked** | Rows K12–K15 replace the per-plane tracking rows first drafted: a per-plane run is tracked through the volume path on its linked objects, and each plane's row carries its cell's track |
| Q15 | The image nanowell mode locates its wells on, in the every-plane modes | **The phase channel's best-focus plane, chosen per tile** | N1, G1. M12 measures how often neighbouring tiles differ in plane |
| Q16a | The nanowell template in *Each plane separately* | **One per plane** | N4 |
| Q16b | Nanowell cell counts across planes in *Each plane separately* | **A nanowell's count is its number of linked cells**; a count on one plane stays available, worded with its plane | New row N13. Overrules the design review, which had the page show one plane or a mean only |
| Q17 | A nanowell's site-level measures in *Whole volume* | **Confluence, the area estimate and rim focus on the locating plane; integrated fluorescence over the whole volume; counts from the 3-D objects** | N5 |
| Q18a | Z drift in tracking | **Not corrected: XY only, and the record and the page say so** | K2 |
| Q18b | Units of 3-D track distances | **µm when the pixel size and the Z step are recorded; without a Z step the 3-D distances are not computed, XY ones still are, and the page says why** | K5 |
| Q19 | Whether every *Each plane separately* run links its planes | **Always**: every row carries its linked cell's id | New row L8. "Cells cannot be followed between planes" (§3.6.3) is true of `nucleus_id` and no longer of the row |
| Q20 | What the mean over planes computes | **Both are offered**: the mean per linked cell, then aggregated as today; and the mean of each plane's aggregate | X15 splits into X15a–X15c. *Combine planes* has three values |
| Q21 | The plane a per-plane dataset opens on | **The middle measured plane** (the lower middle for an even count) | X2 |
| Q22 | Which planes the two means average | **A shared tick list of planes**, beside the switch, used by every plot | X15c. Overrules the design review's "every measured plane, no extra control" |
| Q23 | Error bars under *Mean of planes* | **Across replicates by default; a `Spread across planes` switch offers SD, SEM and 95 % CI labelled "across N planes"**, and the manual says planes are not independent samples | X17 |
| Q24 | Gates, ON thresholds, size classes and the debris gate in a per-plane dataset | **One per channel for every plane**, with a visible note that planes away from focus are dimmer | X18 |
| Q25 | Excluding a field in a per-plane dataset | **Per plane**: exclusion and QC Triage rows are per (well, field, timepoint, plane) | New row L10. Overrules the design review's "a field is excluded across all its planes" |
| Q26 | The plane column of the per-cell CSV | **`z_plane`, counted from 1**, matching the screen | L2a. The JSON, the CLI and the field-quality record stay 0-based with key names that say so |
| Q27 | Fold change with planes | **Control and Baseline apply within each plane. Under a mean, both orders are offered and the default is the mean first, then the fold change. A baseline plane is added**: each value divided by its own value at a chosen plane. A plane axis in µm is later work (§9) | X16. The user confirmed Q14, Q16b, Q20, Q22, Q25 and Q31 when asked a second time, and on that second asking moved this default to the mean first |
| Q28 | Subset cutting planes from a dataset analysed on a projection or as a volume | **Refused, with the reason** | I11b |
| Q29 | Concatenate on two unanalysed datasets of different depth | **Joined, with a warning naming both depths** | I12a |
| Q30 | A recipe and the converter's Z-plane pick | **Dropped, as the timepoint pick is; the stride is kept** | I10d |
| Q31 | Memory in whole-volume tracking | **Stream the stacks from disk**, so that a large field is tracked rather than skipped | New row K15 |
| Q32 | The classical segmenter in *Whole volume* | **Both are offered**: a true 3-D watershed, and segmenting each plane and linking | New row V1c; V10 carries the choice. **The 3-D watershed is the default** |
| Q33 | The seeded watershed in *Whole volume* | **Both are offered**: one 3-D watershed of the cytoplasm seeded from linked 3-D nuclei, and plane linking of both | New row V1d; **the 3-D option is the default** |
| Q34 | smFISH counts in *Whole volume* | **Both columns**: above-threshold voxels, and 3-D spots | V9 |
| Q35 | The smFISH LoG filter in *Whole volume* | **Both are offered**: one 3-D filter with the Z step, and today's 2-D filter per plane | V2; **the 3-D option is the default** |
| Q36 | A 3-D option is the default and the dataset records no Z step | **Fall back and say so**: the form selects the per-plane option, disables the 3-D one with the reason, and the run record states which was used | V1c, V1d, V2, V10. The run is still refused without a Z step when the method is Cellpose, which has no per-plane path (§6); the *Z step (µm)* row already on the card lets the user enter one, which enables the 3-D options |
| Q37 | Where tracking and nanowell mode with *Whole volume* are built, now that one every-plane mode remains | **In stage 2, with Whole volume**; there is no stage 3 | §5 has two stages. The stage waits on M6, M7 and M10 before it can close |
| Q38 | The Z bar on the Nanowells page and its registered views (N9, G3), which need only stage-1 rows | **Stage 1** | §5 |
| Q39 | Only Cellpose in 3-D waits on the GPU measurement M2; the shared volume path sits in V1b | **Kept** | V1, V1b, V2, V3, V10 |
| Q40 | Automatic ON thresholds a run wrote itself, after a re-run under another Z handling. Today the pass never replaces a stored value (`pipeline/auto_threshold_pass.py:70`), so the old estimate, made on other pixels, keeps gating and the new one is discarded | **Re-estimate**: the run replaces an automatic value it wrote itself, and records which handling it was estimated on. A value the user typed or edited is never touched. Under the same handling the value is kept, so it does not drift from run to run | P9 |
| Q41 | Thresholds the user typed, and gates, after a re-run under another Z handling | **Kept, and a warning says so** | P9 |
| Q42 | The focus cut (`focus_min`) after a re-run under another Z handling | **Dropped, with a note**: the override is removed and the default applies | P9, P10 |
| Q43 | Colour ranges saved with heat-map layouts | **Nothing is said**: they are display settings and no number changes | P9 |
| Q44 | Where the warning appears | **In Analyze's pre-flight before the run, and as a notice on Home after it**. The handling is stamped beside the user's saved gates and thresholds when they are saved | P9 |
| Q45 | The pre-flight sentence | **Accepted**: "This output was measured on Max projection. Thresholds you set and gates were set on those intensities; check them after this run. Automatic thresholds are estimated again and the focus cut is reset." The handling's name follows the earlier run's display name | P9 |
| Q46 | Under *Best-focus plane*, an empty-well blank (used to build the background and flat-field models) has no nuclei to choose a sharpest plane on | **The middle considered plane**, a single real plane like the measured fields | P2 |
| Q47 | The per-cell focus column on a projection, never measured | **Measure first, then ask**: P10's first task is the synthetic measurement (and the public CHO stack if readable); its numbers go into §4 and the choice is put to the user then | P10 |
| Q48 | The smFISH-and-projection note the assistant added unasked (P11) | **Declined** | P11 |
| Q49 | A defect outside Z found while specifying P1: any incremental run whose settings changed writes a mixed CSV, and the remote path has no guard | **A new stage-1 row, P12**, refusing it for every setting; P1's Z-only refusal folds into it | P12, P1, P6 |
| Q50 | The score *Best-focus plane* uses to pick a plane before segmentation (the app's edge-focus measure needs a nucleus mask, which does not exist yet) | **Normalised Tenengrad**: gradient energy divided by mean intensity, on the nuclear channel, compared only between the planes of one field | S1, P2 |
| Q51 | A colour (planar RGB) first page, measured today at its red plane with nothing said, found while specifying section S | **A new stage-1 row, H8** | H8, S1 |

## 9. Later work, not in this tracker

- *Each plane separately*, and plane as a plot variable (the `deferred` rows of §7, with the decisions of §8a
  made for them).
- A depth profile in *Whole volume*: each cell keeps its one row, and its per-plane values are written to a
  separate table. Raised and deferred by the user on 2026-12-10. One thing was decided before the deferral: a
  switch on the Z stack card, on by default. What is measured per plane, and what Review offers from it, were
  not decided.
- Z handling per channel.
- Z as an Image Table row or column dimension, and a movie through Z.
- A plane choice on cell tiles.
- A saved display plane.
- Extended-depth-of-field projection.
- A three-dimensional rendering of a stack or a mask.
- Deconvolution.
- A plane axis in µm, from the Z step (§8a Q27).
- A per-plane auto-threshold (§8a Q24 keeps one threshold for every plane).
- A per-channel completeness check in Validate, and Validate reading the converters' `INCOMPLETE_WELLS.txt`.
  Neither exists today (§3.6.4); the Z check of I13a is not parity with channels.

## 10. Row specifications

Written so that one assistant can implement a row and another can review it without either having seen the
conversation behind this plan. §2 and §6 say what and why; §8 and §8a are the user's decisions and rule where
anything else disagrees; this section says where, with what signature, and how it is proved. Line numbers are
from the tree each specification was written against (named at the top of its section) and will have moved:
find each symbol by name.

Deferred rows (sections L and X, K12–K14, N3, N4, N8, N11, N13) have no specification: they are written when
*Each plane separately* is built. A row that is `declined` has none either.

### 10.0 How the rows are worked: Sonnet implementers, Opus reviewers, one integration branch

The rows are implemented by **parallel Sonnet sub-agents**, each reviewed by an **Opus sub-agent** before its work
reaches the integration branch. The session that runs them (the *orchestrator*) does neither job itself; it
assigns, merges and keeps this file.

**Branches.** The integration branch is the session's branch (at the time of writing `claude/kind-hypatia-zqnzam`).
Each implementer works in its own git worktree (the Agent tool's `isolation: "worktree"`) on a branch named
`zstack/<row ids>`, made from the integration branch as it stands when the worker starts. Nothing is pushed to
`main`, and no pull request is opened until the stage's last row is integrated (CLAUDE.md §6).

**One round.**

0. **Refresh from `main` first, keeping the branch's own work.** `git fetch origin main`, then `git merge --no-edit
   origin/main` into the integration branch (a merge, never a rebase or a `checkout -B`, so nothing already on the
   branch is dropped). Resolve any conflict by editing the markers, never by taking a whole file from one side.
   Then confirm the branch's own work survived: `pipeline/zstack_measure.py`, `services/zstack_measure.py`,
   `analyze/zstack_measure_dialog.py` and `tests/test_zstack_measure.py` exist, Manage remote servers still builds
   the **Z-stack measurements…** button (`analyze/dialog_controls.py::MANAGE_ZSTACK`), and
   `scripts/test.sh tests/test_zstack_measure.py` passes on the merged tree. Read `git log origin/main --` the
   files this round's rows touch (CLAUDE.md §6, *Another session may be in your files*): a change there may move a
   seam a specification names, and the specification is corrected before the row starts. Push the merge. Workers
   branch from the merged integration branch, never from an older commit.
1. **Choose the rows.** From §5's order, take the rows whose `Depends` are all `done`, and group them so that no
   two workers' **Files** lines (each specification's last line) overlap. A row whose files overlap another
   running row waits for the next round. Write `in progress` in each chosen row's State cell, in one commit on
   the integration branch, before any worker starts.
2. **Start the implementers**, one Sonnet sub-agent per row or per group the specification joins, in parallel, in
   worktrees. Each is given: this file's path, its row ids, §10.0–§10.3, and the instruction to read its row's
   specification and the sections it cites before writing anything. Each runs its own tests with
   `ALLWELL_TEST_WORKERS=1` (the container's CPUs are shared) and never a whole lane (CLAUDE.md §6.1 #8).
3. **Review each worker's result with an Opus sub-agent before it is merged.** The reviewer is a fresh agent,
   given the row's specification, the worker's branch and commit, and §10.0's *Reviewer* rules; it is **not**
   given the worker's summary until it has read the diff. It reports *accept* or *reject* with findings. A
   rejected result goes back to a Sonnet worker with the findings, and the fixed result is reviewed again by an
   Opus reviewer. Only an accepted result is merged.
4. **Merge** each accepted branch into the integration branch (`git merge --no-ff zstack/<rows>`), resolving any
   conflict by editing the markers (never `checkout --ours/--theirs` on a whole file), then run on the merged
   tree: the guard family, `ruff check .`, and the union of the merged rows' test files. A failure here is fixed
   on the integration branch before the next merge.
5. **Record.** In the merge commit, or the commit after it, each merged row's State cell becomes `done` and its
   row text gains `Evidence:` naming its tests and the Break-it edit seen failing. The review verdict is named
   too: `reviewed: accepted (round N)`. The Counts are re-derived (§Counts), never typed.
6. **Push** the integration branch. With no pull request open this costs nothing (CLAUDE.md §2).
7. **Next round** in the same turn, on the rows that are now unblocked (CLAUDE.md §6.1 #8). At the end of each
   stage of §5: `scripts/preflight.sh` on the integration branch with nothing else running, the every-page render
   test where a row changed a page (`scripts/test.sh tests/test_every_page_renders.py -m ""`), then the pull
   request for that stage.

Row **W1** (§7, section D) is this process, and it stays `open` until the last stage's pull request.

**Implementer (Sonnet).**

1. Read the row's specification here, the parts of §2, §6 and §8/§8a it cites, and the code it names, before
   writing anything. Each claim about the code is a hypothesis about a tree that has moved (CLAUDE.md §6.1):
   confirm each seam exists as described. If one does not, stop and report what was found; do not improvise a
   different design. The orchestrator updates the specification.
2. Use the shared names of §10.1 exactly. A name a row needs that §10.1 does not rule is reported, not invented.
3. One row (or the group the specification joins) per commit on the worker's branch. Do not edit this file's §7
   table or Counts: the orchestrator does that when it merges.
4. Before reporting, run through `scripts/test.sh` only (never a bare `pytest`, CLAUDE.md §2), with
   `ALLWELL_TEST_WORKERS=1`: the row's test files; the guard family as a set (`test_optional_returns_declared`,
   `test_no_unbound_names`, `test_no_silent_except`, `test_safe_helpers_used_right`,
   `test_architecture_contracts`, `test_layering`, `test_guardrails`, `test_complexity_ratchet`,
   `test_monolith_budgets`, `test_stale_app_attrs`, `test_doc_version_sync`, `test_ctx_app_burndown`);
   `ruff check .`; a full-app file the row names, one or two at a time with `-m ""`; `scripts/test.sh --ui` when
   the row touches a widget (these never run in CI, CLAUDE.md §2).
5. Make the row's **Break it** edit, watch the named test fail with an `AssertionError` that says what the row
   claims (not an `ImportError` or a `NameError`), undo it, and report the failure message. A test that stays green
   under it is not finished (CLAUDE.md §7.7 #2, §7.8).
6. Assert values, never properties; build fixtures so the right and wrong answers differ (CLAUDE.md §7.8). One
   test per user-facing control drives the real control through the real builder (CLAUDE.md §7.6, §7.8 rule 3).
7. Never raise a budget or ratchet, never add a module at the repository root, never write a version number in a
   document, never touch `version.py` (CLAUDE.md §3, §4, §6). A new top-level package is added to
   `tests/_repo_scan.py::PACKAGE_ROOTS` in the same commit; a new test file joins its roster in `tests/_lanes.py`
   when it belongs to a gated lane or the UI lane.
8. Update `ARCHITECTURE.md` and `README_WellViewer.md` as the row's **Docs** line says, in the same commit:
   current-tense description, never a changelog (CLAUDE.md §6).
9. Commit messages in full prose, ending with the attribution lines the session supplies. Read `git status`
   before staging; scratch output stays out of the repository.
10. Report: the commit, the files changed, each test file and its result on that commit, the Break-it failure
    message, and anything the specification got wrong.

**Reviewer (Opus).** For each worker's result:

1. Read the row's specification, then the diff, then the tests. Only then the worker's report.
2. Run the named tests yourself through `scripts/test.sh` with `ALLWELL_TEST_WORKERS=1`. Make the **Break it**
   edit in a worktree of the worker's commit and confirm the named test fails for the stated reason, and passes
   again undone.
3. For each new test, name a wrong implementation that would still pass it. If you can, reject the result and
   say which implementation.
4. Check that the row did what the specification says and nothing it does not: the shared names of §10.1, the
   files on its **Files** line (a change outside them is a finding unless the specification allows it), the
   decisions of §8/§8a it cites.
5. Always check: no silent `except`; `swallow` (context manager) and `swallowed` (inside an `except`) not
   swapped; a shortfall visible in the output and not only in a log (CLAUDE.md §7); no colour or pixel size
   hardcoded in UI code; no new roster where the feature registry could be asked; a menu button draws one arrow
   (§7.12); the pipeline side imports no Qt, `review`, `widgets`, `ui`, `analyze` or `datasets`; a new reader of
   an image member goes through the shared reader (H7).
6. Report *accept* or *reject*. Findings as: file and line, what is wrong, the input that shows it. Say separately
   what was checked and found sound.

### 10.1 Shared names, ruled once

A row that needs one of these uses it exactly; a row that needs another reports it to the orchestrator, who
adds it here before the row continues.

**Planes.** A plane *index* is 0-based, in the original acquisition order, and is what code, `pipeline_info.json`,
the CLI and every record store; its key or flag name ends in `_index`. A plane *number* is `index + 1`, and is
what a person reads: on screen, in log sentences, and in the per-cell CSV's `z_plane` column (deferred with
section L). Nothing renumbers after a stride, a range or a Subset cut. The only conversion is
`pipeline.zstack.plane_number(index) -> int` and `pipeline.zstack.plane_index(number) -> int`.

**The CLI** (`pipeline/cli_args.py`; every flag defaults to `None` so a settings digest that predates this work
is unchanged, and each one, when set, joins the digest):

| Flag | Values | Meaning |
|---|---|---|
| `--z_handling` | `max`, `mean`, `best_focus`, `plane`, `volume` | *Measure on* (§2). `planes` is reserved for the deferred mode and refused until it is built. `None` means today's behaviour: page 0 of a multi-page member, which H2 reports |
| `--z_plane_index` | int ≥ 0 | the plane for `plane`; required with it, refused without it |
| `--z_range_index` | `A:B`, inclusive, 0-based | the planes considered by every handling |
| `--z_step_every` | int ≥ 1 | every *n*th plane of the range, starting at its first |
| `--z_volume_method` | `3d`, `linked` | with `volume` and the classical segmenter or the seeded watershed only: a true 3-D watershed (default) or plane linking (§8a Q32, Q33). Cellpose is always `3d`, StarDist always `linked` |
| `--smfish_filter_z` | `3d`, `per_plane` | with `volume` only: the smFISH LoG filter (§8a Q35), default `3d` |

Without a recorded Z step (§10.1 *The acquisition record*), a run asked for `--z_volume_method 3d` or
`--smfish_filter_z 3d` uses the per-plane option and records the substitution (`z.fallbacks`, below) (§8a Q36);
with a Cellpose method it refuses: `Whole volume needs the Z step. Enter it in Z step (µm).`

**Modules.**

- `pipeline/zstack.py` (S1): Qt-free, numpy and tifffile only at module scope.
  - `ZSpec`: frozen dataclass `(handling: str | None, plane_index: int | None, range_index: tuple[int, int] |
    None, step_every: int = 1)`, with `ZSpec.from_args(args)` and `ZSpec.planes(depth) -> list[int]` (the
    indices that result, in order).
  - `REDUCTIONS = ("max", "mean", "best_focus", "plane")`; `EVERY_PLANE = ("volume",)`.
  - `page_count(source) -> int` without decoding pixels; `read_stack(source) -> np.ndarray` (`ZYX`, or `YX`
    for a 2-D member, never a colour image read as a stack); `read_plane(source, index) -> np.ndarray`.
  - `reduce_stack(stack, spec, *, focus_index: int | None = None) -> np.ndarray` (`YX`); `best_focus_index(stack,
    planes) -> int` (the measure is the one `pipeline/field_quality.py` already uses for edge focus, named in S1's
    specification).
  - `write_stack(path_or_buffer, stack, *, z_step_um: float | None)`: `ZYX` multi-page TIF with `axes='ZYX'`
    in its metadata.
  - `plane_number`, `plane_index` (above).
- `pipeline/zstack_link.py` (V1b): `link_planes(plane_labels: np.ndarray, *, min_iou: float = 0.5) -> np.ndarray`
  — `ZYX` labels with independent ids per plane in, `ZYX` labels with one id per linked object out.
- `pipeline/zstack_measure.py`, `services/zstack_measure.py`, `analyze/zstack_measure_dialog.py`: the GPU
  measurement tool of §4; kept (row D4 declined).
- `analyze/z_stack_controls.py` (the specs) and `analyze/z_stack_section.py` (the card) (P5).
- `review/domain/z_view.py` (R1, R2): `ZView`, a frozen dataclass `(kind: Literal["measured", "plane", "max",
  "mean"], plane_index: int | None = None)`; `ZView.MEASURED` is the default. Qt-free.

**The shared reader (H7, T2).** Every read of an input or output image member, pipeline or Review, goes through
`pipeline.zstack.read_stack` / `read_plane` (Review through its decode door, R1, which calls them). The roster of
direct `tifffile.imread` callers left, each with a written reason, is `tests/test_one_image_reader.py::ALLOWED`.

**`pipeline_info.json`'s `z` block** (P3; absent in a dataset written before this work, which `read_pipeline_info`
reads as `{"handling": None}`):

```json
"z": {
  "handling": "best_focus",
  "planes_total": 11,
  "plane_indices": [2, 4, 6, 8],
  "plane_index": null,
  "range_index": [2, 8],
  "step_every": 2,
  "z_step_um": 0.5,
  "volume_method": null,
  "smfish_filter_z": null,
  "fallbacks": [],
  "page0_wells": []
}
```

`fallbacks` lists each substitution of §8a Q36 as `{"option": "volume_method", "asked": "3d", "used": "linked",
"reason": "no Z step"}`. `page0_wells` lists the wells kept from a run that read page 0 of a stack (§8 Q5).

**The field-quality record** gains `best_focus_plane_index` per field and timepoint (P3), and `best_focus_edge`
(bool) when that index is the range's first or last (P8).

**The acquisition record** (S4) gains `z_step_um: float | null`, `z_planes: int | null`, and `z_import:
"kept" | "max_projection" | null`, plus `z_plane_indices_kept: list[int] | null` after a stride or a cut (I10b,
I11a).

**Per-cell CSV columns** in a volume run (V3, V9): `volume_um3` (or `volume_vox` with no Z step or pixel size),
`centroid_z_um` (or `centroid_z_index`), `z_extent_planes`; smFISH: `<token>_smfish_count` stays the
above-threshold count (voxels in a volume run), and `<token>_smfish_spots3d` is added in a volume run.

**Review state.** `ImageViewState.z_view: ZView` (R2), session-only, never written to disk.

**Test files.** `tests/test_zstack_*.py` for every new test file of this work, named after the row's subject
(`test_zstack_reader.py`, `test_zstack_cli.py`, …), so that a reviewer can list them with one glob. A file that
builds a `ReviewApp` says so in its first docstring line.

### 10.2 What every specification holds

Each row below has: **Reproduce first** (the finding, and how to see it on today's tree); **Change** (files,
functions, signatures); **Tests** (file and test names, and the fixture that makes right and wrong differ);
**Wrong implementation** (one that the tests must reject); **Break it** (the one edit that must fail a named
test, and the message); **Run** (the commands); **Docs**; **Review** (what the reviewer checks for this row in
particular); **Files** (every file the row may change — the orchestrator's conflict check reads this line).

## Counts

Derived from the rows above, never typed:

```bash
grep -cE '^\| [A-Z][0-9]+[a-z]? \|.*\| (open|in progress|done|declined|blocked|deferred) \|$' _Docs/Markdowns/Z_STACK_TRACKER.md   # rows
grep -cE '^\| [A-Z][0-9]+[a-z]? \|.*\| done \|$'    _Docs/Markdowns/Z_STACK_TRACKER.md                                      # done
grep -cE '^\| [A-Z][0-9]+[a-z]? \|.*\| blocked \|$' _Docs/Markdowns/Z_STACK_TRACKER.md                                      # blocked
grep -cE '^\| [A-Z][0-9]+[a-z]? \|.*\| deferred \|$' _Docs/Markdowns/Z_STACK_TRACKER.md                                     # deferred
```
