# Z stacks through import, the pipeline and Review — plan and tracker

**This document is temporary.** It is a tracker in the sense of CLAUDE.md §6.1: the state of this body of work
lives here, one row per item, and nowhere else. It is deleted by the pull request that closes its last row, and
that pull request says so in its body.

**What this file is today.** The exploration is done and the rows are written. The row *specifications* (§10)
are not: they are to be expanded, one per row, before any row is handed to an implementer. Nothing has been
implemented. Every row is `open`. The user's decisions are §8; §2 and §6 predate them (row D0).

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
whenever a stack is met, which is exactly what converted plates have always been given), `mean`,
`best_focus` (the sharpest plane of each field, chosen on the nuclear channel and used for every channel) and
`plane` (one index), plus an optional plane range. A `sum` mode is an open question (§8 Q4), not a default
member of the list: the design review (§6) cut it because a sum overflows the 16-bit type the processed images
are stored in. On screen the control is called **Measure on**, and plane numbers are 1-based everywhere a
person reads them and 0-based nowhere a person reads them (§6.3). Each of these reduces the stack to one 2-D frame *at the
moment the frame is loaded*, so everything downstream of `_load_image_group` — correction, segmentation,
measurement, the processed images, the masks, the CSV columns, tracking, nanowells — is untouched, and the run
records what it did.

**Importers stop projecting, optionally.** Each converter gains a choice: keep every plane, or max-project now
(today's behaviour, for when disk matters more than the choice).

**Review can look through a stack.** One Z control under the image in each single-frame viewer, opening
always on *As measured*; every image, on screen and exported, says what it is showing and what the run
measured; anything other than the measured image is look-only (§6.4).

**Volumetric analysis was planned as a second milestone; §8 Q1 puts it in this one.** Segmenting and measuring in three dimensions (3-D labels,
volume, a Z centroid, 3-D spatial statistics, plane-addressed mask edits) is a different order of work from
choosing a projection, depends on decisions only the user can make (§8 Q1, Q6, Q8), and on measurements that
need a GPU host (§4 M2). Its rows are section V; section L is the second all-planes mode (§8 Q4b).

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
| M4 | *Declined (§8 Q3, Q7).* Size on disk of one real plate kept as stacks against projected: the default is decided, and no real plate will be supplied. The converter's readout states the multiplier from the plane count | — | — |
| M5 | Do public ND2, CZI and OME sample files carry a usable Z step, and is depth ragged across channels or positions? | Decides S4 and whether best-focus and volumetric can use physical units | the public samples of E4; no instrument file will be supplied (§8 Q7) |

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

1. **H** — the silent behaviours of §3.2. Independent of the feature, each is a defect today, and each is small.
2. **S** — the stack container, the schema field, the acquisition record. Everything else builds on S1.
3. **I** and **P** — importers keep stacks; the pipeline projects at load. These two meet at T4.
4. **R** — Review reads stacks. R1–R3 first (the decode door, the state, the control), then one row per tab.
5. **E** — the end-to-end rows on public data run alongside: E0, E1, E4 and E8 can start at once, and the rest
   follow the rows they exercise.
6. **V** and **L** — the two all-planes modes, part of this body of work (§8 Q1, Q4b). V1 waits on M2. V12–V14
   and L begin with a survey each, because none of them was explored before this tracker was written.
7. **D** — the documents, and deleting this file.

Rows within a section that share no files can go to separate workers; §7's `Depends` column is the order.
Workers share the container's CPUs, so each runs its own tests with `ALLWELL_TEST_WORKERS=1` and none runs a
whole lane (CLAUDE.md §6.1 #8).

## 6. Design review

The planned surfaces were reviewed for UX, UI and visual design by a reviewer reading the application as it
is (the theme, the control specs, the existing scrubbers, the two design trackers, the phone shell). This
section is that guidance, edited into decisions. Where it overrules the first draft of the design, the rows of
§7 follow this section, not the draft. File and line references are the reviewer's, read at `2e61869`; three of
its claims are marked unverified where they appear.

### 6.1 What the review changed

| First draft | Decision | Why |
|---|---|---|
| One app-wide current plane, saved with the dataset | The display choice is shared by the single-frame viewers only (Segmentation, Playground, smFISH), lives for the session, is cleared when a dataset is swapped, and is never written to disk. Every dataset opens on *As measured* | `ImageViewState.reset_for_new_dataset` exists because carried-over display state "reads as the data rather than as a stale setting" |
| `Z handling` as the first row of *Image correction* | Its own card, **Z stack**, between *Channels* and *Segmentation* | *Image correction*'s folded summary is a two-decision line; and the setting gates the segmentation engine, so it must be read before *Segmentation* |
| Volumetric forces the engine to Cellpose | The option is offered disabled, with one named reason at a time, until its prerequisites hold (`Option(enabled=False, tip=…)`) | The form never changes one control because another moved; it explains |
| Z as an Image Table row or column dimension, and a movie through Z | Z as a **Fixed** chip only. Rows, columns and the Z movie are later work (§9) | The builder is 1,878 lines, its phone sheet was a 2,961 px scroll, its three dimension swatches use the only three inks available, and movie mode is written around timepoints |
| A per-tile projection toggle in Cell Browser | Cell tiles (Cell Browser, the Scatter popup, Saved Cells) always show the measured image | One fewer way for a tile to show something the numbers did not come from |
| `[` and `]` step planes; swipe up/down on a phone | `,` and `.`; no swipe | `[` `]` need AltGr on several keyboard layouts; a vertical drag on a phone page already scrolls it and already pans the image |
| A caption "chip" on exports | The Z token joins the existing identity label every export already burns in | One source for the on-image label and the export title already exists (`image_table/image_compose.py::cell_identity_label`) |
| An "Advanced" disclosure for the plane range | One always-visible **Planes** row | The form already has a card called *Advanced*; a second meaning of the word confuses |
| A `sum` projection | Cut, pending §8 Q4 | Overflows 16-bit storage |
| "Z handling", "Volumetric (3-D)", "Keep every plane" | **Measure on**, **Whole volume (3-D)**, **Keep all planes** | A label says what the user gets, not what the code does |

### 6.2 Where each control lives

| Surface | Control | Where, and what it mirrors |
|---|---|---|
| Convert ND2 / CZI | `Z stacks` choice | The *Conversion options* card (`datasets/core/packed_form.py::packed_specs`), after the timepoint stride, visible only when the scan found more than one plane, locked while converting. The existing readout sentence is extended; no second readout |
| Convert OME-TIFF | the same choice, the same strings | its own form (`datasets/ome_import/controls.py`) |
| Zip Loose Folder | a `Z plane` schema field | the schema picker; no new control |
| Analyze | card **Z stack** | between *Channels* and *Segmentation*; the whole card visible only when the input scan found stacks. Rows in order: **Measure on**, **Plane** (only for *One plane*), **Planes** (hidden for *One plane*), **Z step (µm)** (only for *Whole volume*) |
| Analyze | layout readout | the existing layout label gains the stack sentence |
| Segmentation | Z bar | **under the image, in the tool row where Zoom lives**, not in the control band, which is one row and already full |
| Playground | the same bar | under its preview |
| smFISH | the same bar | under its image |
| Image Table | a `Z` Fixed chip | the Fixed area only |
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
| Converter choice | label `Z stacks`; options `Keep all planes` (default, pending §8 Q3), `Max projection only` |
| Converter tooltip | `Keep all planes stores the whole stack, so Analyze can choose how to combine it. Max projection only keeps one image per stack and cannot be undone.` |
| Converter readout tail | `11 Z-planes, kept · about 11× the size` / `11 Z-planes, max projection only` |
| Converter help | `Z stacks are kept whole unless you choose Max projection only` |
| Zip Loose Folder | field `Z plane`; readouts `11 Z-planes per image, stacked into one file each`, `Multi-page TIFs: 11 planes each` |
| Analyze card and row | `Z stack`; `Measure on` |
| Analyze options | `Max projection`, `Mean projection`, `Best-focus plane`, `One plane`, later `Whole volume (3-D)` |
| Analyze rows | `Plane` (placeholder `1 to 11`); `Planes` (shows `1 to 11 (all)`); `Z step (µm)` (placeholder `from the acquisition record`) |
| Best-focus tooltip | `Per field, the sharpest plane of the segmentation channel, used for every channel.` |
| Analyze layout readout | `Z stacks: 11 planes, 0.5 µm apart` / `Z stacks: max projection at import (11 planes)` |
| Analyze folded summary | `Max projection · 11 planes` / `One plane · 6 of 11` / `Best-focus plane · planes 3 to 9` |
| Analyze disabled reasons | `This input has no Z stacks.` · `Whole volume needs a Cellpose method. Choose one in Segmentation.` · `Nanowell runs measure a projection.` · `Tracked runs measure a projection.` · `This dataset was projected when it was converted.` |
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
   offers a label-free preset and nanowell runs judge rim focus. Per-channel behaviour has to be decided now,
   not later. §8 Q9.
4. **Best focus picks a different plane per field and per timepoint.** Fields become less comparable in thick
   samples, a time lapse flickers, and one nuclear-channel plane ignores chromatic offset. The tooltip says so;
   §8 Q10 asks whether the unit should be the well.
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

**Image Table.** The Fixed area offers Z. An exported PNG, a movie frame and a PowerPoint slide each show the
`Z:` token, for *As measured* too.

**Other pages.** Cell Browser tiles show the measured image and no Z control. A field whose best plane is 1 or
N appears in QC Triage with the Problem text. Merging a max dataset with a mean dataset is refused with both
named.

**Phone (432 × 936).** The bar is under the image, chevrons at least 44 pt, no sideways scroll. A vertical drag
on the image still pans or scrolls and never changes the plane.

**Not examined by the review**: the OME-TIFF and Zip Loose Folder views, Cell Browser, smFISH, Nanowells and
Spatial code, `ui/phone_fit.py`, `widgets/lut_selector.py`, and the mockups under `_Docs/design/`. Rows that
touch those read them first.

## 7. Rows

States: `open`, `in progress`, `done` (with the evidence: the test that pins it, watched failing without the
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
| I6 | The converters' forms offer `Z stacks` (§6.2, §6.3), their one readout sentence states plane count and cost before Convert is pressed, their help text stops promising a projection, and a queued job keeps the choice | `datasets/core/packed_form.py`, `datasets/ome_import/controls.py`, `datasets/*/view.py`, `services/job_recipes.py` | I1 | open |
| I7 | Zip Loose Folder understands the `z` field, assembles per-plane files into stacks, and reports multi-page files it found | `pipeline/well_plate_zipper.py`, `datasets/import_loose/` | S1, S2 | open |
| I8 | Validate reports ragged depth and the dataset's Z record; Concatenate and Merge Plates refuse to combine results measured with different Z handling (`COMPAT_KEYS`); Subset copies stacks intact | `datasets/validate/`, `datasets/core/dataset_paths.py`, `datasets/concatenate/`, `datasets/merge_plates/`, `datasets/subset/` | I5, P3 | open |
| I9 | **Inventory first.** Every option any Datasets tool offers for channels or timepoints is listed in a table in this file, tool by tool, by reading each tool's `controls.py`, view and `*_compute.py` (nine tools: the three converters, Zip Loose Folder, Subset, Concatenate, Merge Plates, Validate, Watch Folder, and the job queue's recipes). Each entry gets a Z-plane counterpart or a written reason it has none (CLAUDE.md §7.11: a control on the page is a requirement until shown otherwise). Rows I10–I13 are the ones already known; the inventory adds a row for anything they miss | this file, `datasets/` | — | open |
| I10 | The converters' **Keep every nth timepoint** has a **Keep every nth Z-plane** beside it, and their timepoint picker (`datasets/core/timepoint_picker.py`: which timepoints to convert, everything ticked reported as no selection, a restored token the source lacks kept and marked) has a Z-plane picker with the same three rules. Both join the resume signature (omitted when empty) and the queued job's recipe, and the readout's plane count and size follow them | `datasets/core/packed_form.py`, `datasets/core/timepoint_picker.py` (the shared part extracted), `datasets/ome_import/controls.py`, `datasets/*/…_compute.py`, `datasets/core/convert_marker.py`, `pipeline/explode_common.py`, `services/job_recipes.py` | I1, I6, I9 | open |
| I11 | Subset picks Z-planes as it picks wells, timepoints, FOVs and channels: a tick list of the planes the source holds, *all* by default, and the written stack holds only the planes kept, with the record saying which planes of the original they were (so plane 3 of a subset is not mistaken for plane 3 of the source). For per-plane results (section L) the CSV rows are filtered to match | `datasets/subset/view.py`, `datasets/subset/controls.py`, `datasets/subset/subset_compute.py`, `datasets/subset/raw_compute.py`, `pipeline/zstack.py` | S1, I5, I9 | open |
| I12 | Concatenate and Merge Plates treat Z as they treat timepoints and channels: the preview states each source's plane count, Z step and Z handling; sources whose stacks differ in depth or step are refused or reconciled by the rule the inventory finds those tools apply to differing channels and timepoints, and the refusal names both | `datasets/concatenate/`, `datasets/merge_plates/`, `datasets/core/dataset_paths.py` | I5, I9 | open |
| I13 | Validate checks Z-planes as it checks timepoints and FOVs: the planes each well holds against the planes the record says it should, a short stack named per well and field, and the sidecar's availability lists compared the same way | `datasets/validate/validate_compute.py`, `datasets/validate/` | I5, P3, I9 | open |

### P — the pipeline chooses the Z handling

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| P1 | `--z_handling`, `--z_plane`, `--z_range`, `--z_step_every`, `--z_max_planes` (§8a Q13): parsed, default `None`, all keyed in the settings digest, forwarded to `process_image_group`. A well an earlier version measured at page 0 of a stack keeps its numbers until Force is ticked (§8 Q5) and is recorded as such; an incremental run whose handling differs from a *recorded* one refuses or redoes, never mixes | `pipeline/cli_args.py`, `util/settings_digest.py`, `process_microscopy.py`, `pipeline/settings_record.py`, `tests/test_reuse_is_keyed_completely.py` | S1 | open |
| P2 | Every frame the run loads is reduced by the chosen handling; a phase channel always takes its best-focus plane under a projection (§8 Q9): the image group, the blank frames of `empty_well`, the input frames of `auto_threshold`, tracking, nanowells. Saturation is measured per plane before reduction; best focus is chosen once per field on the nuclear channel | `process_microscopy.py`, `pipeline/io.py`, `pipeline/empty_well.py`, `pipeline/auto_threshold.py`, `pipeline/tracking.py`, `pipeline/nanowell_task.py`, `pipeline/nanowell_tiles.py`, `pipeline/nanowell_identity.py` | P1, H7 | open |
| P3 | The run records it: a `z` block in `pipeline_info.json` (planes, handling, range, step), the chosen plane per field in the field-quality record for best focus, and `read_pipeline_info` keeps the block with a legacy default. The remote fetch's recompute preserves it | `process_microscopy.py`, `pipeline/field_quality_record.py`, `review/domain/viewer_state.py`, `services/remote_fetch.py` | P2 | open |
| P4 | The Analyze input scan detects stacks (a page-count probe on sampled members) and the layout readout says so | `analyze/domain/input.py`, `services/run_detect.py`, `services/input_resolution_service.py` | S1 | open |
| P5 | The Analyze form's **Z stack** card (§6.2, §6.3, §6.6): its specs, its state, its run options, its argv, its folded summary, its restore from a sidecar (including the disabled-with-reason restore onto an input with no stacks), presets, and the Home receipts; the parity tests' fixtures updated | new `analyze/z_stack_controls.py` and `analyze/z_stack_section.py`, `analyze/form_state.py`, `analyze/form.py`, `analyze/section_summaries.py`, `analyze/pinfo.py`, `services/pipeline_service.py`, `review/features/home/collect.py` | P1, P4 | open |
| P6 | A remote run carries the option and the larger members: argv digest, staging, upload estimate, the single-flag whitelist | `services/remote_process.py`, `services/remote_batch_staging.py`, `services/remote_run_id.py`, `services/remote_staging.py` | P1, H6 | open |
| P7 | The Playground, the frame preview and the nanowell *Test detection…* reduce a stack exactly as a run with the same setting would | `services/frame_preview.py`, `review/features/image_browser/playground/` | P2, R1 | open |
| P8 | Best focus that lands on the first or last plane of a stack is flagged per field, counted in the run summary, and reaches QC Triage's Problem column | `pipeline/field_quality.py`, `pipeline/run_report.py`, `review/features/home/triage/` | P3 | open |
| P9 | A re-run that changes the Z handling says that saved thresholds, gates, the focus cut and LUTs were set on a different intensity scale; what is keyed on the handling, and what is only warned about, is decided per item and written down | `review/persistence/`, `review/features/home/`, `pipeline/auto_threshold_pass.py`, `analyze/preflight.py` | P3 | open |
| P10 | The per-cell focus column says what it was measured on when the frame is a projection, or is not offered for a projection; decided with the measurement in hand | `pipeline/field_quality.py`, `analyze/qc_controls.py`, `review/data/focus_gate.py` | P2 | open |

### R — Review

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| R1 | The decode door takes a Z view (a plane, or a projection); the decode cache is keyed on it; a stack's planes are cached under the memory budget; `dataset_dims` offers the plane list | `review/data/image_repository.py`, `review/data/zip_members.py`, `review/data/image_discovery.py`, `review/data/frame_load.py`, `review/data/dataset_dims.py`, `review/data/memory_budget.py` | S1, H1, M1 | open |
| R2 | One Z view on `ImageViewState` shared by the single-frame viewers, for the session only: cleared in `reset_for_new_dataset`, never written to disk, announced on `plot_options_changed` (§6.1) | `review/core/image_view_state.py` | R1 | open |
| R3 | The Z bar (§6.5, §6.7): the frame bar's parts extracted into one widget with no app knowledge, declared for phone layout; the Tracking frame bar rebuilt on the same parts | `widgets/`, `review/features/tracking/editor_frame_bar_view.py`, `ui/phone_shell.py` | — | open |
| R4 | Displayed against measured (§6.4): the on-image chip; the look-only rules (dashed outlines, the `measured:` prefix, threshold and binary renders and edit tools disabled with reasons); Stage coupled to *Show*; the `Z:` token in the one identity label every export uses. The words "Stage" and "Projection" checked for collisions first | `review/features/image_browser/`, `review/features/preview/panel_view.py`, `review/features/image_browser/image_table/image_compose.py`, `review/features/export/`, `review/features/batch_export/` | R2, P3 | open |
| R5 | Segmentation: the Z bar in the tool row under the image | `review/features/image_browser/review_image/`, `review/features/preview/panel_view.py` | R2, R3, R4 | open |
| R6 | Image Table: Z as a **Fixed** chip, saved with the table's own layout; the two `_ROOT_DIMS` become one. Rows, columns and a Z movie are §9 | `review/features/image_browser/image_table/` | R2, R3 | open |
| R7 | Cell Browser, the Scatter cell popup and Saved Cells thumbnails always show the measured image, through `cell_crop`, and say so; no Z control | `review/data/cell_crop.py`, `review/features/image_browser/cell_browser/`, `review/features/scatter/`, `review/features/saved_cells/` | R2 | open |
| R8 | Playground | `review/features/image_browser/playground/` | R2, R3, P7 | open |
| R9 | smFISH, and the Tracking page's smFISH overlay | `review/features/smfish/`, `review/data/smfish_frames.py`, `review/features/tracking/_smfish_overlay.py` | R2, R3, H7 | open |
| R10 | Tracking: films and the editor show the run's projection and say so; re-measure reads through the shared reader | `review/features/tracking/` | R2, P2 | open |
| R11 | Nanowells: its readers, and the Z handling in each view's Details | `review/features/nanowell/`, `review/data/nanowell_images.py` | H7, P3 | open |
| R12 | Home ▸ Pipeline Info and QC Triage | `review/features/home/pipeline_info/`, `review/features/home/triage/` | P3, P8 | open |
| R13 | Every plot's Details names the Z handling, derived from the feature registry rather than a list of tabs | `review/core/`, `review/features/registry.py` | P3 | open |
| R14 | The every-page tour stops at the new surfaces, at every screen; phone-size tests for what appears only once a control is pressed | `tests/_page_tour.py`, `tests/` | R5–R9 | open |

### V — Whole volume (3-D)

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| V1 | `--z_handling volume` with a Cellpose method: native 3-D with the Z step as anisotropy; the worker count is capped by memory | `pipeline/cellpose.py`, `pipeline/parallelism.py`, `pipeline/cli_args.py` | P1, S4, M2 | open |
| V1b | `--z_handling volume` with StarDist, the seeded watershed or the classical segmenter: each plane segmented in 2-D and the plane masks linked into 3-D objects by overlap; the linking rule, its failure cases (a cell split or merged between planes) and its accuracy are written down | `pipeline/zstack_link.py`, `pipeline/stardist.py`, `process_microscopy.py`, `services/remote_manifest.py` | V1 | open |
| V2 | Corrections applied per plane with 2-D fields; the smFISH filter per plane | `pipeline/background.py`, `pipeline/flatfield.py`, `process_microscopy.py` | V1 | open |
| V3 | Measurement in 3-D: volume, Z centroid and Z extent join the shape catalogue; the 2-D shape columns are measured on the projected footprint; the centroid mapping is fixed; a stated border rule; region areas; edge focus with anisotropy | `process_microscopy.py`, `pipeline/shape_features.py`, `pipeline/field_quality.py` | V1 | open |
| V4 | Outputs: `_labels` and `_tophat` as stacks, the overlay as a projection; `label_frames` and `read_label_frame` accept them | `pipeline/output_images.py`, `pipeline/track_tables.py`, `review/data/effective_mask.py` | V3 | open |
| V5 | Review shows the plane's slice of a 3-D mask; mask edits are addressed by plane, with the persisted format versioned | `review/data/effective_mask*.py`, `review/data/mask_source.py`, `review/persistence/mask_edits.py`, `review/domain/mask_edits.py` | V4, R5 | open |
| V6 | Cell crops in 3-D: a cell's own centre plane, or its projection | `review/data/cell_crop.py` | V4, R7 | open |
| V7 | Spatial in three dimensions, in physical units, with a 2-D / 3-D choice | `review/domain/spatial_compute.py`, `review/features/spatial/` | V3 | open |
| V8 | The new columns reach the property pickers, Multivariate, size classes and the debris gate | `review/data/data_loading.py`, `review/core/channel_state_controller.py`, `review/features/qc/` | V3 | open |
| V9 | smFISH spot counts in 3-D | `review/data/smfish_frames.py`, `review/features/smfish/` | V4, R9 | open |
| V10 | The Analyze card offers *Whole volume (3-D)* and *Each plane separately*, the *Planes* range, an every-Nth-plane row and, in *Advanced*, the planes limit (§8a Q13), with the memory and time cost stated in preflight before Run; whatever combination is still not supported when the work closes is disabled with its reason and refused by the CLI | `analyze/`, `pipeline/cli_args.py` | V1, L1 | open |
| V11 | Auto-threshold samples a 3-D run correctly | `pipeline/auto_threshold.py` | V4, H4 | open |
| V12 | Tracking in the all-planes modes: surveyed first (the step, the tables, drift, the viewer, the editor, the Motile round trip, all `(T, Y, X)` today), then a row per part is added here | `pipeline/tracking.py`, `pipeline/track_tables.py`, `review/data/track_store.py`, `review/features/tracking/` | V4, L2 | open |
| V13 | Nanowell mode in the all-planes modes: surveyed first (detection, montages per well and timepoint, counting, identity over time), then a row per part is added here | `pipeline/nanowell_*.py`, `review/features/nanowell/`, `review/data/nanowell_images.py` | V4, L2 | open |
| V14 | Tile registration of tiles that are stacks: surveyed first (`tile_register` returns nothing for a non-2-D tile today), then specified | `pipeline/tile_register.py`, `pipeline/tile_grid.py` | S1 | open |

### L — Each plane separately

Every plane of a stack is segmented and measured as its own 2-D image. The image members are unchanged (§2);
the *rows* gain a plane.

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| L1 | `--z_handling planes`: the image group is processed once per plane; processed images, masks and overlays are written as stacks whose page k belongs to plane k; label ids are independent per plane | `process_microscopy.py`, `pipeline/output_images.py`, `pipeline/fov_checkpoint.py` | P2, S1 | open |
| L2 | The per-cell row gains a 0-based plane column (name ruled in §10, outside `TIMEPOINT_COLUMN_NAMES`); the CSV merge key, the salvage of a cut CSV, the field-quality record and the track link key include it when present, and a dataset without it merges as today | `pipeline/io.py`, `pipeline/field_quality_record.py`, `pipeline/track_tables.py`, `domain/image_identity.py`, `review/data/narrow_rows.py` | L1 | open |
| L3 | Cell identity in Review carries the plane where rows have one: `CellKey`, saved cell sets, cell overrides, mask edits, the focused cell; each persisted format is versioned and a file written before this work loads unchanged | `domain/image_identity.py`, `review/persistence/cell_overrides.py`, `review/persistence/mask_edits.py`, `review/core/cell_sets.py`, `review/core/focus_state.py` | L2 | open |
| L4a | Plane is a dimension of the data layer, as timepoint is: the plane list of a dataset, a shared focus plane beside the shared focus timepoint, aggregation grouped by plane, and `fov_integrity` no longer reading per-plane ids as untrusted field labels. Nothing pools planes silently | `review/data/data_loading.py`, `review/data/dataset_dims.py`, `review/domain/fov_integrity.py`, `review/core/plot_state.py`, `review/core/timepoint_sync.py` | L2 | open |
| L4b | Every plot that offers timepoint as an axis, a grouping or a fixed filter offers plane the same way, reached through the feature registry; a guard holds a new Plotting leaf to it (the pattern of `tests/test_a_plot_leaf_is_wired_everywhere.py`). The design review is repeated for this surface before it is built (D0) | `review/features/heatmap/`, `barplot/`, `lineplot/`, `response/`, `scatter/`, `distribution/`, `stats/`, `multivariate/`, `batch_export/`, `saved_plots/` | L4a, D0 | open |
| L4c | The switch to the mean of the metric over planes: one row per cell is not available (ids are independent per plane), so it is the mean over planes of each plane's aggregate, the figure's Details says so and names the planes, and the spread across planes is offered as the error bar | `review/domain/`, `review/core/plot_state.py`, the features of L4b | L4a | open |
| L5 | The Z bar's *As measured* view in a per-plane run is the plane, with that plane's own mask; mask editing addresses the plane | `review/data/effective_mask*.py`, `review/data/frame_load.py`, `review/features/image_browser/` | L1, R5 | open |
| L6 | Every tab of §3.5 is walked on a per-plane dataset and its row there is rewritten with what was found; Review CSV, Saved Cells, Cell Browser and Spatial each state the plane | `review/features/` | L3, L4b | open |
| L7 | Validate, Concatenate, Merge Plates and Subset on per-plane results | `datasets/` | L2 | open |

### E — end to end on public data (§4a)

| ID | Row | Main files | Depends | State |
|---|---|---|---|---|
| E0 | What the app does with a compressed TIF it cannot decode (LZW without `imagecodecs`) is established on the three install paths (GUI requirements, remote requirements, test stack) and made loud where it is silent; the test stack gains what the end-to-end tests need | `requirements.txt`, `tests/requirements-dev.txt`, `pipeline/io.py`, `.claude/hooks/session-start.sh` | — | open |
| E1 | A fetch-and-verify script for the two datasets of §4a: downloads to a cache outside the tree, checks size and SHA-256, and the tests that need them skip with the reason when the network refuses | `scripts/`, `tests/` | — | open |
| E2 | `Fluo-N3DH-CHO` becomes an All-Well dataset (one well, two fields, 92 timepoints, 5 planes) through Zip Loose Folder, and runs end to end at each Z handling; a gated, slow test, with a short form of three timepoints for everyday use | `tests/`, `tests/_lanes.py` | E0, E1, I7, P2 | open |
| E3 | `tubhiswt-4D` through Convert OME-TIFF with planes kept and with planes projected, then the oracle of T4 on it; first establish whether the converter accepts a multi-file OME dataset at all | `tests/`, `pipeline/ome_explode.py` | E1, I4, P2 | open |
| E4 | The public ND2 and CZI samples are opened with the app's readers and the ones that are multi-position with Z and T are recorded in §4a with size and SHA-256, or the absence of any is | this file | E1 | open |
| E5 | The Review tour of row R14 runs on the dataset of E2, so every page is measured with a real stack and a real time lapse | `tests/_page_tour.py`, `tests/test_every_page_renders.py` | E2, R14 | open |
| E6 | Tracking on the dataset of E2 at the default Z handling, scored against the challenge's `TRA` truth for the projected stack; a number recorded here, not a pass mark | `tests/`, this file | E2 | open |
| E7 | 3-D segmentation of E2 scored against `01_ST/SEG` and `02_ST/SEG`, for Cellpose (V1) and for linked 2-D masks (V1b) separately; the scores recorded here | `tests/`, this file | E2, V4, V1b | open |
| E8 | A search of public archives (IDR, BioImage Archive, Zenodo, the OME sample files) for one dataset under about 1 GB that is multi-field, multi-channel, a Z stack and a time lapse; what was searched and found is recorded in §4a. If none exists, the combination is covered by the two datasets plus a rendered synthetic plate with known answers (T1) | this file | — | open |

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
| D0 | §2 and §6 of this file are rewritten to agree with §8: the six modes, the reused page-0 wells, the phase channel, what the Z bar and the *As measured* rules mean in the two all-planes modes; the design review is repeated for those two modes, which it was told were cut | this file | — | open |
| D1 | ARCHITECTURE.md describes Z as it now is: the module tree, §6.1, §6.2a–c, §6b, the sidecar and persistence sections, the Review data layer | `_Docs/Markdowns/ARCHITECTURE.md` | all | open |
| D2 | The manual: Data, Filename schema, Image correction, each converter, Playground, each image tab, CSV output format | `_Docs/Markdowns/README_WellViewer.md`, `ui/help_topics.py` | all | open |
| D3 | Reconcile every finding of §3 against the tree, then delete this file | this file | all | open |

## 8. Decisions made with the user

Asked one at a time on 2026-12-10, each with the alternatives set out; the answer is the user's. Where an
answer differs from the recommendation the tracker carried, the rows of §7 follow the answer. §2 and §6 were
written before these answers: where they disagree with this table, this table rules, and row D0 rewrites them.

| ID | Question | Answer | What it changes |
|---|---|---|---|
| Q1 | Is true 3-D analysis in scope, or only a projection chosen at run time plus viewing? | **Both, as one body of work** | Section V is no longer a later series. Its rows wait only on M2 and on the rows they depend on |
| Q2 | A stack as one multi-page image, or one file per plane? | **Multi-page TIF** | §2 stands |
| Q3 | What a converter does with a stack by default | **Keep all planes** | I6; M4 no longer decides anything |
| Q4a | Which 2-D reductions | **Max, mean, best-focus plane, one plane.** No sum | P1, P5 |
| Q4b | "Analysis on all planes" | **Both: Whole volume (3-D), and Each plane separately** (every plane segmented and measured as its own 2-D image, one row per cell per plane) | New section L. `--z_handling` takes `max`, `mean`, `best_focus`, `plane`, `volume`, `planes` |
| Q4c | One setting or one per channel | **One setting for every channel**; per channel stays later work (§9) | — |
| Q5 | Wells whose multi-page input an earlier version measured at page 0 | **Keep the old numbers until Force is ticked**, and say what they are | P1: such a well *is* reused. H2 and R12 mark it `measured on plane 1 (earlier version)` wherever the Z handling is shown, so the kept number is never mistaken for a projection (CLAUDE.md §7) |
| Q6 | Engines for Whole volume | **Cellpose natively in 3-D; StarDist and the classical segmenter plane by plane, the plane masks linked into 3-D objects** | V1 splits: V1 (Cellpose) and V1b (linking), which needs its own accuracy evidence against `Fluo-N3DH-CHO`'s reference stacks (E7) |
| Q7 | Real instrument files | **No. Public data only** | M4 is declined. M5 and the per-format oracle run on public samples (E4) and synthetic files; what no public file exercises is listed by D3 as untested on real data |
| Q8 | The all-planes modes with tracking, nanowell mode, tile registration | **All three must work** | V10 no longer refuses them. New rows V12 (tracking), V13 (nanowells), V14 (tile registration), each for `volume` and for `planes` |
| Q9 | A phase or brightfield channel under a projection | **Always its best-focus plane**, whatever *Measure on* says, except under *One plane* and the all-planes modes; the card says so | P2, P5 |
| Q10 | The unit over which best focus is chosen | **Per field and timepoint**; the tooltip says fields and frames may sit at different depths | P2 |
| Q11 | No public dataset is multi-field, multi-channel, Z and time lapse at once | **Search further first**, then fall back to the two datasets plus a synthetic one | New row E8, ahead of E2 and E3 |
| — | (Instruction, 2026-12-10) In the Datasets tools | **Every option that exists for channels and timepoints is extended to Z-planes** | Rows I9–I13: an inventory of those options first, then the converters' stride and picker, Subset, Concatenate and Merge Plates, Validate. Also §6.2 and §6.3, which the design review wrote without these controls (D0) |

### What the answers add that the plan had not costed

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
  three was surveyed for what a third axis costs.

## 8a. Questions still open

None. Q12 and Q13, raised by the answers above, were put to the user on 2026-12-10 and are recorded here.

| ID | Question | Answer | What it changes |
|---|---|---|---|
| Q12 | In *Each plane separately*, what the plot tabs show | **Plane is a variable, as timepoint is**: an x axis, a grouping or a fixed filter in each plot; **with a switch to the mean of the metric over planes** | L4 becomes L4a–L4c. This is the largest change to the plot tabs in the tracker: every Plotting leaf, Statistics, Multivariate and Batch Export's panels gain a dimension, found through the feature registry and not through a list of tabs (CLAUDE.md §3, *A new tab is not one edit*) |
| Q13 | How an all-planes run is bounded | **A plane range, every Nth plane, and a refusal above a planes limit** that the user can raise in *Advanced*; the worker count still drops to fit memory and preflight says so | P1 gains `--z_step_every` and `--z_max_planes`; all of range, stride and limit are keyed for reuse. The stride applies to every Z handling, not only the all-planes modes, and the record states the planes actually used |

## 9. Later work, not in this tracker

- Z handling per channel.
- Z as an Image Table row or column dimension, and a movie through Z.
- A plane choice on cell tiles.
- A saved display plane.
- Extended-depth-of-field projection.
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
grep -cE '^\| [A-Z][0-9]+[a-c]? \|.*\| (open|in progress|done|declined|blocked) \|$' _Docs/Markdowns/Z_STACK_TRACKER.md   # rows
grep -cE '^\| [A-Z][0-9]+[a-c]? \|.*\| done \|$'    _Docs/Markdowns/Z_STACK_TRACKER.md                                      # done
grep -cE '^\| [A-Z][0-9]+[a-c]? \|.*\| blocked \|$' _Docs/Markdowns/Z_STACK_TRACKER.md                                      # blocked
```
