# Z stacks through import, the pipeline and Review — plan and tracker

**This document is temporary.** It is a tracker in the sense of CLAUDE.md §6.1: the state of this body of work
lives here, one row per item, and nowhere else. It is deleted by the pull request that closes its last row, and
that pull request says so in its body.

**What this file is today.** The exploration is done and the rows are written. The row *specifications* (§10)
are not: they are to be expanded, one per row, before any row is handed to an implementer. Nothing has been
implemented. Every row is `open`.

**How to read the findings.** §3 lists what was found by reading and, where it says so, by running the code at
commit `2e61869`. CLAUDE.md §6.1 applies in full: each finding is a hypothesis about the tree as it stood then.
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
`{experiment}_{channel}_{well}_f{fov}_{tp}.tif`. Z never enters a member name or a key. This is the decision
that keeps the work tractable, and it is the first open question (§8 Q2) because the alternative is real:

| | Multi-page member (proposed) | One member per plane, `…_z003.tif` |
|---|---|---|
| `(fov, timepoint)` keys in `incremental_keys`, `done_groups`, `completeness`, `field_quality_record`, `auto_threshold`, `track_tables`, Validate, the CSV merge key | unchanged | every one widens to three, or silently collapses planes as it does today |
| Review's scanners (`scan_zip_members`, `scan_folder_members`, `match_image_ref`, `PreviewState`), all keyed `(fov, tp)` | unchanged | key arity changes through about six data modules |
| CZI resume (`czi_acquisition._identity`, which splits the name on its last `_`) | unchanged | breaks without an error: every well reads incomplete and is rewritten |
| Concatenate / Merge Plates / Subset member rewriting (`member_names.rewrite_member_field`) | unchanged | needs the `z` field in every schema |
| Reading one plane for display | must open the whole member (see §4 M1) | one small member |
| Remote channel filter (`remote_staging._member_matches`, a substring test) | unchanged | a `Z01` token can collide with a short channel token |

Loose per-plane files still exist in the world, so the filename schema gains a `z` field, and **Zip Loose
Folder assembles the planes into stacks** when it builds the archives. The pipeline itself reads only the
canonical form and refuses an archive that holds several members for one (channel, field, timepoint), naming
the tool that fixes it — the same shape as `pipeline.input_layout.refuse_non_zip_input`.

**Z handling is chosen per run.** A new pipeline option, `--z_handling`, with the 2-D modes `max` (the default
whenever a stack is met, which is exactly what converted plates have always been given), `mean`, `sum`,
`best_focus` (the sharpest plane of each field, chosen on the nuclear channel and used for every channel) and
`plane` (one index), plus an optional plane range. Each of these reduces the stack to one 2-D frame *at the
moment the frame is loaded*, so everything downstream of `_load_image_group` — correction, segmentation,
measurement, the processed images, the masks, the CSV columns, tracking, nanowells — is untouched, and the run
records what it did.

**Importers stop projecting, optionally.** Each converter gains a choice: keep every plane, or max-project now
(today's behaviour, for when disk matters more than the choice).

**Review can look through a stack.** One shared Z control, used by every image viewer, and one shared piece of
view state; every image says what it is showing (a plane, a projection) and what the run measured.

**Volumetric analysis is a second milestone.** Segmenting and measuring in three dimensions (3-D labels,
volume, a Z centroid, 3-D spatial statistics, plane-addressed mask edits) is a different order of work from
choosing a projection, depends on decisions only the user can make (§8 Q1, Q6, Q8), and on measurements that
need a GPU host (§4 M2). Its rows are written (section V) so the scope is visible, and they are gated.

**An oracle exists for the first milestone, and it is strong.** A plate converted with *keep every plane* and
run with `--z_handling max` must produce the same CSVs, byte for byte, as the same plate converted with
*max-project now* and run as today. Row T4 is that test.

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
| k | readers that bypass `first_2d_plane` altogether and would receive a raw 3-D array: `nanowell_task._read_tif`, `nanowell_tiles` (≈205), `nanowell_identity` (≈1068, 1090), `review/features/nanowell/image_compute.py` (≈369), `full_montage_compute.py` (≈193), `playground/nanowell_compute.py` (≈184, `np.squeeze`), `smfish/controller.py` and `worker.py` | read |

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
| Nanowells | its own readers, montages per (well, timepoint) | read through the shared reader; state the Z handling |
| Tracking | frames and masks per (field, timepoint); `(T, Y, X)` bundles | films show the run's projection; volumetric tracking is out of scope |
| smFISH | its own `tifffile.imread` | read through the shared reader; Z control |
| Image Browser ▸ Segmentation | frames, masks, overlays | Z control beside the field and timepoint menus |
| Image Browser ▸ Image Table | frames per cell of the grid | Z as a layout dimension and a fixed filter |
| Image Browser ▸ Cell Browser | crops | follows the shared Z view |
| Image Browser ▸ Playground | one frame, previewed as a run would treat it | Z control, and the same Z handling a run applies |
| Review CSV, Saved Cells, Saved Plots, Batch Export | rows, saved figures | nothing in the 2-D modes; image panels carry the caption |

## 4. Measurements owed before the rows that depend on them

| ID | Question | Why it decides something | Needs |
|---|---|---|---|
| M1 | How long does Review take to show one plane of an 11 × 2048² 16-bit stack stored as a deflated zip member, and how much memory does it hold? | A zip member cannot be seeked when deflated, so one plane costs the whole member. If that is seconds, either stack members are written `ZIP_STORED` (pages become seekable through the archive) or Review caches a decoded stack under a memory budget (`review/data/memory_budget.py`). Decides S1's writer and R1's cache | this container |
| M2 | Does the pinned Cellpose segment a `(Z, Y, X)` stack with `do_3D=True` on the remote host's GPU, how long does a field take, and how much GPU and host memory? What does it do with a bare 3-D array and no flag? | Decides whether section V is viable at plate scale and what its worker cap is | a GPU host with the `allwell-cellpose` environment |
| M3 | Peak memory of one pipeline worker loading an 11-plane group with a streamed projection, against today's 2-D group | Confirms the 2-D modes need no change to `plan_parallelism` | this container |
| M4 | Size on disk of one real plate kept as stacks against projected, and upload time to a remote host | Decides the import default (§8 Q3) and what the converter's readout must say | one real ND2 or CZI plate |
| M5 | Do ND2, CZI and OME files from the user's instruments carry a usable Z step, and is depth ragged across channels or positions? | Decides S4 and whether best-focus and volumetric can use physical units | one real file per format |

## 5. Order of work

1. **H** — the silent behaviours of §3.2. Independent of the feature, each is a defect today, and each is small.
2. **S** — the stack container, the schema field, the acquisition record. Everything else builds on S1.
3. **I** and **P** — importers keep stacks; the pipeline projects at load. These two meet at T4.
4. **R** — Review reads stacks. R1–R3 first (the decode door, the state, the control), then one row per tab.
5. **V** — volumetric. Not started until §8 Q1, Q6 and Q8 are answered and M2 is measured.
6. **D** — the documents, and deleting this file.

Rows within a section that share no files can go to separate workers; §7's `Depends` column is the order.
Workers share the container's CPUs, so each runs its own tests with `ALLWELL_TEST_WORKERS=1` and none runs a
whole lane (CLAUDE.md §6.1 #8).

## 6. Design review

*To be filled from the UX / UI / design review of §2's surfaces — see §6 below once written.*

## 7. Rows

States: `open`, `in progress`, `done` (with the evidence: the test that pins it, watched failing without the
change), `declined` (with the reason, here and at the site), `blocked` (on what).

### H — silent behaviours that exist today

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| H1 | Review's decoder no longer reads a stack as colour or averages it over its width. One rule for "colour or stack" shared with the pipeline; until R1 lands a stack decodes to the same plane the pipeline measures | `review/data/zip_members.py`, `pipeline/io.py` | — | open |
| H2 | A run that meets a multi-page input says so: a warning per well in the run log and a count in `pipeline_info.json`, visible in Home ▸ Pipeline Info. Superseded in behaviour by P2, kept as its record | `pipeline/io.py`, `process_microscopy.py`, `review/domain/viewer_state.py` | — | open |
| H3 | The schema guesser never offers a Z-looking slot as the channel, and says a Z token was seen | `util/schema_infer.py` | — | open |
| H4 | `auto_threshold` stops slicing the last axis of a 3-D array | `pipeline/auto_threshold.py` | — | open |
| H5 | Cellpose's "3D stack used" warning is muted only where a batch of 2-D crops is deliberately passed, not for the whole worker | `pipeline/cellpose.py` | — | open |
| H6 | Remote staging keeps a member by the schema's channel slot, as the pipeline groups it, not by substring | `services/remote_staging.py` | — | open |
| H7 | Every reader of an input or output image in §3.2 row k goes through one function, and a guard holds the roster of callers of `tifffile.imread` at that | `pipeline/nanowell_*.py`, `pipeline/tracking.py`, `review/features/nanowell/`, `review/features/smfish/`, `tests/` | H1 | open |

### S — the stack container, the schema, the record

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| S1 | `pipeline/zstack.py`, Qt-free: plane count without decoding; read one plane; streamed reductions (`max`, `mean`, `sum`, `plane`, `best_focus`) with an optional range; write a `ZYX` multi-page TIF with axes metadata; tell colour from stack by metadata first and shape second. Listed in the remote manifest | `pipeline/zstack.py`, `services/remote_manifest.py` | M1 | open |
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
| I6 | The converters' forms offer the choice, their readouts state plane count and its cost, their help text stops promising a projection, and a queued job keeps the choice | `datasets/core/packed_form.py`, `datasets/ome_import/controls.py`, `datasets/*/view.py`, `services/job_recipes.py` | I1, §6 | open |
| I7 | Zip Loose Folder understands the `z` field, assembles per-plane files into stacks, and reports multi-page files it found | `pipeline/well_plate_zipper.py`, `datasets/import_loose/` | S1, S2 | open |
| I8 | Validate reports ragged depth and the dataset's Z record; Concatenate and Merge Plates refuse to combine results measured with different Z handling (`COMPAT_KEYS`); Subset copies stacks intact | `datasets/validate/`, `datasets/core/dataset_paths.py`, `datasets/concatenate/`, `datasets/merge_plates/`, `datasets/subset/` | I5, P3 | open |

### P — the pipeline chooses the Z handling

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| P1 | `--z_handling`, `--z_plane`, `--z_range`: parsed, default `None`, keyed in the settings digest, forwarded to `process_image_group`. A well measured before this option existed is not reused when its input is a stack | `pipeline/cli_args.py`, `util/settings_digest.py`, `process_microscopy.py`, `pipeline/settings_record.py`, `tests/test_reuse_is_keyed_completely.py` | S1 | open |
| P2 | Every frame the run loads is reduced by the chosen handling: the image group, the blank frames of `empty_well`, the input frames of `auto_threshold`, tracking, nanowells. Saturation is measured per plane before reduction; best focus is chosen once per field on the nuclear channel | `process_microscopy.py`, `pipeline/io.py`, `pipeline/empty_well.py`, `pipeline/auto_threshold.py`, `pipeline/tracking.py`, `pipeline/nanowell_task.py`, `pipeline/nanowell_tiles.py`, `pipeline/nanowell_identity.py` | P1, H7 | open |
| P3 | The run records it: a `z` block in `pipeline_info.json` (planes, handling, range, step), the chosen plane per field in the field-quality record for best focus, and `read_pipeline_info` keeps the block with a legacy default. The remote fetch's recompute preserves it | `process_microscopy.py`, `pipeline/field_quality_record.py`, `review/domain/viewer_state.py`, `services/remote_fetch.py` | P2 | open |
| P4 | The Analyze input scan detects stacks (a page-count probe on sampled members) and the layout readout says so | `analyze/domain/input.py`, `services/run_detect.py`, `services/input_resolution_service.py` | S1 | open |
| P5 | The Analyze form's control, its state, its run options, its argv, its folded summary, its restore from a sidecar, presets, and the Home receipts; the parity tests' fixtures updated | `analyze/qc_controls.py`, `analyze/qc_section.py`, `analyze/form_state.py`, `analyze/form.py`, `analyze/section_summaries.py`, `analyze/pinfo.py`, `services/pipeline_service.py`, `review/features/home/collect.py` | P1, P4, §6 | open |
| P6 | A remote run carries the option and the larger members: argv digest, staging, upload estimate, the single-flag whitelist | `services/remote_process.py`, `services/remote_batch_staging.py`, `services/remote_run_id.py`, `services/remote_staging.py` | P1, H6 | open |
| P7 | The Playground and the frame preview reduce a stack exactly as a run with the same setting would | `services/frame_preview.py`, `review/features/image_browser/playground/` | P2, R1 | open |
| P8 | Best focus that lands on the first or last plane of a stack is flagged per field and reaches QC Triage | `pipeline/field_quality.py`, `review/features/home/triage/` | P3 | open |

### R — Review

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| R1 | The decode door takes a Z view (a plane, or a projection); the decode cache is keyed on it; a stack's planes are cached under the memory budget; `dataset_dims` offers the plane list | `review/data/image_repository.py`, `review/data/zip_members.py`, `review/data/image_discovery.py`, `review/data/frame_load.py`, `review/data/dataset_dims.py`, `review/data/memory_budget.py` | S1, H1, M1 | open |
| R2 | One shared Z view on `ImageViewState`, saved with the dataset's view state, announced on `plot_options_changed` | `review/core/image_view_state.py`, `review/persistence/` | R1 | open |
| R3 | The Z control: one widget with no app knowledge, declared for phone layout | `widgets/`, `ui/phone_shell.py` | §6 | open |
| R4 | Every image and every exported image says what it shows and what the run measured | `review/features/image_browser/`, `review/features/export/`, `review/features/batch_export/` | R2, P3, §6 | open |
| R5 | Segmentation | `review/features/image_browser/review_image/` | R2, R3 | open |
| R6 | Image Table: Z as a dimension and a fixed filter; the two `_ROOT_DIMS` become one | `review/features/image_browser/image_table/` | R2, R3 | open |
| R7 | Cell Browser, the Scatter cell popup and Saved Cells thumbnails, through `cell_crop` | `review/data/cell_crop.py`, `review/features/image_browser/cell_browser/`, `review/features/scatter/`, `review/features/saved_cells/` | R2 | open |
| R8 | Playground | `review/features/image_browser/playground/` | R2, R3, P7 | open |
| R9 | smFISH, and the Tracking page's smFISH overlay | `review/features/smfish/`, `review/data/smfish_frames.py`, `review/features/tracking/_smfish_overlay.py` | R2, R3, H7 | open |
| R10 | Tracking: films and the editor show the run's projection and say so; re-measure reads through the shared reader | `review/features/tracking/` | R2, P2 | open |
| R11 | Nanowells: its readers, and the Z handling in each view's Details | `review/features/nanowell/`, `review/data/nanowell_images.py` | H7, P3 | open |
| R12 | Home ▸ Pipeline Info and QC Triage | `review/features/home/pipeline_info/`, `review/features/home/triage/` | P3, P8 | open |
| R13 | Every plot's Details names the Z handling, derived from the feature registry rather than a list of tabs | `review/core/`, `review/features/registry.py` | P3 | open |
| R14 | The every-page tour stops at the new surfaces, at every screen; phone-size tests for what appears only once a control is pressed | `tests/_page_tour.py`, `tests/` | R5–R9 | open |

### V — volumetric analysis (gated: §8 Q1, Q6, Q8 and M2)

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| V1 | `--z_handling volume`: Cellpose in 3-D with the Z step as anisotropy; every other engine refuses with the reason; the worker count is capped by memory | `pipeline/cellpose.py`, `pipeline/parallelism.py`, `pipeline/cli_args.py` | P1, S4, M2 | blocked |
| V2 | Corrections applied per plane with 2-D fields; the smFISH filter per plane | `pipeline/background.py`, `pipeline/flatfield.py`, `process_microscopy.py` | V1 | blocked |
| V3 | Measurement in 3-D: volume, Z centroid and Z extent join the shape catalogue; the 2-D shape columns are measured on the projected footprint; the centroid mapping is fixed; a stated border rule; region areas; edge focus with anisotropy | `process_microscopy.py`, `pipeline/shape_features.py`, `pipeline/field_quality.py` | V1 | blocked |
| V4 | Outputs: `_labels` and `_tophat` as stacks, the overlay as a projection; `label_frames` and `read_label_frame` accept them | `pipeline/output_images.py`, `pipeline/track_tables.py`, `review/data/effective_mask.py` | V3 | blocked |
| V5 | Review shows the plane's slice of a 3-D mask; mask edits are addressed by plane, with the persisted format versioned | `review/data/effective_mask*.py`, `review/data/mask_source.py`, `review/persistence/mask_edits.py`, `review/domain/mask_edits.py` | V4, R5 | blocked |
| V6 | Cell crops in 3-D: a cell's own centre plane, or its projection | `review/data/cell_crop.py` | V4, R7 | blocked |
| V7 | Spatial in three dimensions, in physical units, with a 2-D / 3-D choice | `review/domain/spatial_compute.py`, `review/features/spatial/` | V3 | blocked |
| V8 | The new columns reach the property pickers, Multivariate, size classes and the debris gate | `review/data/data_loading.py`, `review/core/channel_state_controller.py`, `review/features/qc/` | V3 | blocked |
| V9 | smFISH spot counts in 3-D | `review/data/smfish_frames.py`, `review/features/smfish/` | V4, R9 | blocked |
| V10 | What volumetric cannot be combined with (tracking, nanowell mode, tile registration, the 2-D engines) is stated at the Analyze control and refused by the CLI | `analyze/`, `pipeline/cli_args.py` | V1, §6 | blocked |
| V11 | Auto-threshold samples a 3-D run correctly | `pipeline/auto_threshold.py` | V4, H4 | blocked |

### T — fixtures, oracles, guards

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| T1 | Stack fixtures that carry the mess of real data: depths of 1, 3 and 4 (the colour trap), ragged depth across channels, 8-bit / 16-bit / float, a bare multi-page file, an ImageJ hyperstack, an OME file with axes, per-plane loose files | `tests/fixtures/` | S1 | open |
| T2 | A guard: input and output image members are read through one function (H7's roster, with a liveness test) | `tests/` | H7 | open |
| T3 | A guard: every Review feature that loads a frame passes the shared Z view, stated against the feature registry | `tests/` | R2 | open |
| T4 | The oracle: kept stacks run with `max` equal import-projected run as today, byte for byte, for each of ND2, CZI and OME | `tests/` | I2–I4, P2 | open |
| T5 | New test files join their lane rosters (`tests/_lanes.py`), and the guard-bite file gains a case per new guard | `tests/_lanes.py`, `tests/test_guards_bite.py` | T2, T3 | open |
| T6 | Datasets written before this work load unchanged: the legacy fixtures, and a projected-at-import dataset with no Z record | `tests/test_backwards_compat.py`, `tests/fixtures/` | P3, I5 | open |

### D — documents and closing

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| D1 | ARCHITECTURE.md describes Z as it now is: the module tree, §6.1, §6.2a–c, §6b, the sidecar and persistence sections, the Review data layer | `_Docs/Markdowns/ARCHITECTURE.md` | all | open |
| D2 | The manual: Data, Filename schema, Image correction, each converter, Playground, each image tab, CSV output format | `_Docs/Markdowns/README_WellViewer.md`, `ui/help_topics.py` | all | open |
| D3 | Reconcile every finding of §3 against the tree, then delete this file | this file | all | open |

## 8. Open questions for the user

| ID | Question | Recommendation | Blocks |
|---|---|---|---|
| Q1 | Does this work include segmenting and measuring in three dimensions, or is the goal a projection chosen at run time plus looking through stacks in Review? | Ship H, S, I, P, R first as one body; treat V as its own pull-request series afterwards | V |
| Q2 | A stack as one multi-page image (§2), or one file per plane with a Z token? | Multi-page | S, I, P, R |
| Q3 | When converting, keep every plane by default (a dataset several times larger) or keep projecting by default? | Decide after M4 | I6 |
| Q4 | Which reductions: maximum, mean, sum, best-focus plane, a single plane? One setting for every channel, or one per channel (maximum for nuclei, sum for smFISH)? | The five, one setting for all channels first | P1, P5 |
| Q5 | A plate whose multi-page files were measured at page 0 by an earlier version: decline reuse and re-measure on the next run (proposed), or keep the old numbers until Force is ticked? | Decline reuse | P1 |
| Q6 | Volumetric segmentation is possible only with Cellpose here. Acceptable? | — | V1 |
| Q7 | Can one real stack per format (ND2, CZI, OME-TIFF) be provided for M4, M5 and acceptance? | — | M4, M5, T4 |
| Q8 | Volumetric together with tracking, nanowell mode or tile registration: refuse in the first version (proposed), or in scope? | Refuse | V10 |

## 9. Later work, not in this tracker

- Z handling per channel.
- Extended-depth-of-field projection.
- Tracking in three dimensions.
- A three-dimensional rendering of a stack or a mask.
- Deconvolution.

## 10. Row specifications

*To be written before any row is implemented.* One subsection per row, each giving: the finding reproduced
against the current tree; the exact functions and signatures to add or change; the names shared with other
rows (the option's spelling, the sidecar block's keys, the Z view's type), ruled once here and not per row; the
test that proves the row, and the wrong implementation that test must reject (CLAUDE.md §7.8); the documents
the row changes. The headings of `CELL_TRACKING_TRACKER.md` as first committed (`git log --follow`) — rules
for the implementer and the reviewer, shared definitions, then a section per area — are the model.

## Counts

Derived from the rows above, never typed:

```bash
grep -cE '^\| [A-Z][0-9]+ \|.*\| (open|in progress|done|declined|blocked) \|$' _Docs/Markdowns/Z_STACK_TRACKER.md   # rows
grep -cE '^\| [A-Z][0-9]+ \|.*\| done \|$'    _Docs/Markdowns/Z_STACK_TRACKER.md                                      # done
grep -cE '^\| [A-Z][0-9]+ \|.*\| blocked \|$' _Docs/Markdowns/Z_STACK_TRACKER.md                                      # blocked
```
