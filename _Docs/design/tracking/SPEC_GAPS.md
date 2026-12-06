# Cell tracking plan: specification gaps found by a dry run

Four reviewers with no prior context each took a group of rows from
`_Docs/Markdowns/CELL_TRACKING_TRACKER.md` (as of commit ae1d751), opened every file
and symbol the rows name, and reported what they would have to guess in order to
implement them. Their reports are reproduced below unedited. They are reviewer
output, not decisions: each point is a hypothesis to check against the tree before
the tracker is changed. This file is working state for revising the tracker and is
deleted once every point is either answered in the tracker or declined there with a
reason.

## Environment, tables, files, key, tracking step (§9.2–9.4)

Dry run of §9.2 (A), §9.3 (C/H/F2) and §9.4 (B), checked against the tree. Nothing was edited and no lane was run. Trackastra is not installed here, so its API claims are unchecked.

**Cross-section contradictions**
- §5.2 step 2 and §5.4 say gaps come from `pipeline_info.json`'s `available_timepoints`. B4 and §9.1 say they come from the `_labels` union in the archive.
- B4's reason is also false: "pipeline_info.json is written after the wells". `process_microscopy.py:2675-2687` writes it before any image work, from `input_dir`. The conclusion (read the archive) is still defensible.
- The `_labels` union misses a timepoint whose every field failed segmentation, so that gap is silently closed. That contradicts §5.3's "nothing silently closes a gap".
- §5.3 lists `step_px` as derived "through one function, `derive_track_columns`". C7's output list omits it, and C9's `add_positions` writes it instead.
- Review needs `step_px` after a correction, but `add_positions(cells, centroids, drift)` needs raw centroids, which Review does not hold.
- A5's marker JSON holds "result, Trackastra version, time". A3's readiness helper requires the marker to name "the Trackastra and Torch versions".
- Weights folder: A4's fetch passes the root `WEIGHTS_DIR` as `download_dir`. A4 and B3 then pass `weights_path(model)`, "the model's folder", as `download_dir`. §3 says Trackastra skips the download when the model's folder already exists inside `download_dir`, so the two uses disagree about the layout.
- B3 says `weight` is an edge attribute and the return may be "a graph". §3 says `track` returns `(DiGraph, masks)` and nodes carry `weight`.
- B5 says nodes are `(timepoint_index, nucleus_id)`. B3 maps Trackastra nodes by their `time` and `label` attributes. The plan never says where one becomes the other.
- Phase order in §4 conflicts with the guards:
  - `tests/test_remote_manifest.py::test_manifest_includes_all_pipeline_and_util_files` fails the moment `pipeline/track_tables.py` exists. So B6 must land with C7 (phase 1), not phase 4.
  - C2 adds a `DECISION_SITES` entry for a caller (B8) that does not exist yet. `test_every_reuse_decision_is_registered` fails on a rostered site that calls no primitive. The entry has to move to B8's commit.
  - C11 appears in no phase of §4.
  - A5 depends on B3 (`link_stack`), and A4/A5 depend on `pipeline/tracking.py`.

**A2**
- WRONG/AMBIGUOUS: the reason comment must name `motile[gurobi]`, but the test requires "no line of the file names `gurobi`". The existing `_requirements()` helper strips comments; say whether the new test does.
- BLOCKER: the whole file is one `pip install -r`. If the trackastra pins fail, `.pip_cellpose_failed` is set, `aw_cellpose_env_ready` refuses the env, and Cellpose falls back to float32. §5.1 forbids exactly that regression. Nothing says how to prevent it.

**A3**
- AMBIGUOUS: the plan does not say how versions are read. `importlib.metadata` cannot see the empty stub modules the `remote` fixture builds, and `__version__` may not exist.
- AMBIGUOUS: it does not say whether the helper also applies the `pip_cellpose` running/failed markers or `PIPELINE_IMPORTS`.
- The marker's JSON keys are unnamed.
- MINOR: both named test files are in the `remote` lane (`tests/_lanes.py:408,433`), not the fast lane.
- The names `CELLPOSE_REQUIRED_IMPORTS`, `CELLPOSE_VERSION_PINS`, `CELLPOSE_IMPORTS` and `CONDA_ENV_SHELL_HELPERS` are correct.

**A4**
- BLOCKER: the new bootstrap step has no function name, no working directory, no activation line, and no failure behaviour. `install_cellpose_deps` is non-fatal; this one is not specified.
- The weights hash is undefined: which file, which algorithm, which function.
- `TrackingUnavailable` has no home module.
- `ALLWELL_TRACK_WEIGHTS` versus `~` expansion precedence is unstated.
- MINOR: the bootstrap test lists steps by function name (`test_bootstrap_cellpose_env.py:143`), so the new step needs one.

**A5**
- BLOCKER: `link_stack(images, labels, *, mode, model)` has no `device` argument, so the self-test cannot force CPU.
- The marker writer's name and signature are unspecified.
- The self-test calls `weights_path`, so it depends on A4.

**A1, A6**: implementable. The A6 paragraph exists at `ARCHITECTURE.md:2080`.

**C7**
- BLOCKER: "fov order" for numbering is undefined (lexical, numeric, `sort_key`, or first appearance). The test table is deliberately out of order, so first appearance is ill-defined. It changes every `track_id`.
- The exception type for a missing predecessor is unstated.
- Output dtypes, row order, and `root_track_id` for a root (its own id?) are not given.
- "Field's first and last" for `spans_movie` is taken from rows or from the record? Unstated.
- The 10 s timing test on 400,000 rows is flaky-prone.

**C9**
- BLOCKER: the type of `cells` is unspecified. A centroid dict keyed by address is slow at 400,000 rows.
- AMBIGUOUS: the drift shifts are cumulative (B2 registers against the corrected previous frame). C9's test text does not say whether it feeds cumulative or per-frame values.

**H1/H2/H3/C8**
- BLOCKER: `track_table(cells, *, field_shape_by_fov, gaps_by_fov, edge_margin_px)` has no `well_timepoints` and no `timepoint_index` column. `span_frames`, `after_gap`, `present_at_end` and the MSD lag all need the timepoint index.
- BLOCKER: `left_field` needs the drift "removed again", but there is no drift argument and no stored raw centroid.
- The format of `gaps_by_fov` is undefined.
- The shape order (row, column) and the edge test (`<=` or `<`, and the `H-1` versus `H` convention) are undefined. The 1-px inside/outside test depends on it.
- The "complete/incomplete cycle counts" function has no name or signature.
- MINOR: C8 appears in two rows.

**C1/C10**
- BLOCKER: per-column dtypes beyond "ids nullable integers" are unspecified (`generation`, `n_cells`, `cycle_frames`, `spans_movie`). The exact-round-trip test depends on them.
- BLOCKER (on-disk format): the JSON key names inside `provenance`, `fields[*]` and each `columns` entry are not given.
- BLOCKER: if the record write fails while an earlier record exists (re-track), the old record sits beside the new CSVs. The test only covers a fresh folder. Should the writer delete the old record first?
- `record` is passed in; who adds `format_version` and `columns`?
- The home of `TrackFormatTooNew` and `TrackFormatError` is not stated.

**C2**
- WRONG: the plan says to use "the helper `find_image_groups_in_zip` uses". That function (`process_microscopy.py:1368`) does not parse fov or timepoint. The real helpers are:
  - `pipeline/incremental_keys.py::fov_tp_from_name(name, schema=, sep=)`.
  - `pipeline/auto_threshold.py::_index_members` and `_SchemaReader`, which already index `_labels` members.
- BLOCKER: `field_digests(out_zip_path, schema)` and `frame_checksum(out_zip_path, fov, timepoint)` have no `sep`, so names cannot be parsed.
- The fov/timepoint conventions differ. `_SchemaReader.group_key` maps an unnamed or empty fov to `"0"` and an empty timepoint to `"0"`. `fov_tp_from_name` and the CSV give `""`. The plan says "exactly as the per-cell CSV names it".
- The digest joiner is unspecified.
- `provenance`'s key set is undefined. The frame interval, `tile_max_cells` and `edge_margin_px` are not keys, and that is not discussed.
- AMBIGUOUS: should `field_is_current` accept a field whose status is `failed` or `skipped`?

**C11**
- WRONG: "Review's `read_pipeline_info` returns it in `data`". `data` is a local variable. The function returns a whitelisted dict as the 4th tuple element (`review/domain/viewer_state.py:101-157`), so a `tracking` key must be added there.
- BLOCKER: `write_pipeline_info` rewrites the file and preserves only `USER_SIDE_BLOCKS` (`pipeline/sidecar.py:40`). "Survive a later run only if `out/tracks/` exists" is left for the implementer to decide.
- The source of the values depends on D1's flags.

**F2**: BLOCKER: `check_ids_fit(max_nucleus_id, base)` must raise a message naming `<fov>`, but it has no `fov` argument. The home of `TrackingRefused` is unstated.

**B1**
- BLOCKER: `find_image_groups_in_zip` needs `fluor_tokens`, `sep` and `dest_dir`. B1 and B8 supply none of them. Without fluor tokens, raw nuclear frames of groups the pipeline skipped appear as "raw with no labels".
- The function lives in the root `process_microscopy.py`. `pipeline/nanowell_task.py` injects it rather than importing it, so the import direction needs a decision.
- The skip mechanism (exception or return) is unspecified.
- §5.2 says "refuse where arrays alone would not fit the node's memory". B1 says a fixed 8 GB env limit.
- The `images` dtype is not stated.

**B4**
- AMBIGUOUS: `well_timepoints(out_zip, schema)` has no `sep`.
- The index base (0 or 1) is not in §9.1. F2's "timepoint 0" implies 0.

**B2**
- AMBIGUOUS: the sign and meaning of "recovered exactly" are unstated.
- The constant-offset test cannot call `estimate_drift(labels)`, which takes no image.
- Behaviour on an all-empty frame is unspecified.
- Cells shifted off the edge are not addressed.

**B5**
- BLOCKER: `stitch(tile_graphs, plan)` needs node centroids and tile bounds. Neither is passed, and `TilePlan` is undefined.
- The grid growth sequence past 2×3 is undefined, as are whether tile counts use the core or the widened window and what stops the loop.
- Handling of cells cut by a tile window is unspecified.

**B3/B7**: ambiguous only through the `weight` and node-key contradictions above.

**B8**
- BLOCKER for tests: provenance needs the Trackastra version. With the package absent it raises `PackageNotFoundError`, and the plan does not say to tolerate that.
- Re-deriving whole-well track ids after carrying unchanged fields is unspecified.
- The flags `--schema` and `--sep` differ in spelling from the pipeline's `--filename_schema` and `--filename_sep`. `--fluor_tokens` is missing (see B1).

**B6**: WRONG on timing (see the phase-order point above). Otherwise implementable.

**Fully implementable as written**: A1, A6, B6 (once moved earlier).

Everything else needs a gap closed first.

## Remote wiring, Analyze form, export, Review staleness, Datasets tools (§9.5–9.6, C11)

Dry run of §9.5 (D1–D8, E1, E2, F1), §9.6 (C3–C6, H4), C11 (specified in §9.3, line ~1468, not in §9.5/9.6) against the tree. Nothing was run; I read and grepped only.

**Contradictions between sections**
- §5.6 says a local run spec carrying tracking is "refused by the spec, not ignored". E1 puts the refusal in `analyze/run_problems.py::_run_problems`, which reads form state and never sees a spec. `services/run_spec.py::RunSpec` has `RunSpecError` but no validation hook. E1's test "a spec forced to carry tracking produces the run problem" has no seam.
- D5 says "a record without its links file is reported as a WARNING". D2 and D7 write records with every field `skipped` or `failed`, and those have no links file. Two rows contradict each other.
- D1's stub writes "the three files". D5 fetches four, with `exchange.zip`. B8 (§9.4, which prints three files and never calls `write_export`) leaves F1's call site unassigned.
- C5 says "the record's `frame_interval_min`". `acquisition.json` has no such key (`util/acquisition_record.py::new_timepoint`: `started_at`, `pixel_size_um`, …). §5.3 puts the interval in the tracking record's `provenance`, and C11 names it `frame_interval_min`.

**Rows in my letters with no spec:** none. D6 is only "covered by B8 and D1" (see D6).

**D1**
- BLOCKER: `track_finished_well(..., options, ...)`. `process_well_zip_task` (`process_microscopy.py:1958`) has no parameter that carries options, and its signature is fixed and picklable. The plan does not say whether options ride in `shared_kwargs_template` or a new parameter, nor what type `options` is.
- BLOCKER: `python -m pipeline.tracking` needs the repo root on `sys.path` on the host. The pipeline runs as `conda run python <remote_dir>/process_microscopy.py`, and the plan states no cwd or PYTHONPATH.
- AMBIGUOUS: "the argv is asserted in full", but the order of flags after `-m pipeline.tracking` and the value of `--tracks_dir` (`output_dir/"tracks"`?) are not stated.
- AMBIGUOUS: the call site. In `process_well_zip_task` the `if records:` guards mean a well can have no CSV. Is tracking skipped then? Which `well_label` spelling (A1 vs A01) names the files?
- MINOR: D8 requires every parser destination to be classified. D1 adds the flags and D8 classifies them, so they must land in one commit.

**D2**
- WRONG: the argv carries `--track_python "$AW_TRACK_PY"`, but `services/remote_transport.py::_remote_quote` (line 100) exempts only `AW_PREFIX_ARG` and would single-quote it. It needs the same exemption, and the plan does not mention it.
- BLOCKER: `_conda_env_guard(selector)` (`services/remote_conda.py:259`) takes only the selector. How it learns "the run asks for tracking" is unstated, and it has three call sites in `remote_commands.py` (385, 463, 543). The guard also needs `aw_env_prefix allwell-cellpose` for every selector kind, not only `prefer`.
- BLOCKER: the skipped and failed records (D2, D7) need the well's fields and timepoints, which `track_finished_well` does not have. `write_well_tracks(tracks_dir, well, links, table, record)` also has no way to write a record with no tables.
- AMBIGUOUS: "one WARNING per run, not per well". The pipeline workers are separate processes, so the per-run state is not named.
- MINOR: A3 says `CELLPOSE_REQUIRED_IMPORTS` "gains" modules. It is a `dict[str, str]` (dist to module, `services/remote_bootstrap.py:592`), so the entries are `"trackastra": "trackastra"` and so on.

**D3**
- AMBIGUOUS: "terminates the subprocess if still running" while suspended. A suspend can only be seen by polling `_suspend.is_suspended()` during `Popen.wait`. The poll interval, terminate versus kill, and the grace period are unstated.
- AMBIGUOUS: the existing helper `_one_copy_at_a_time(folder)` is a class that builds its own lock path. The plan's `exclusive_file_lock(path)` has no stated return or context-manager shape.
- AMBIGUOUS: the plan says to return "exactly as existing suspend exits do". Those return `[], []` (lines 1995, 2093), although the CSV and out.zip were already written.
- MINOR: `release_cellpose_gpu_cache` lives in `pipeline.nanowell_parallel`. That is fine, since the Torch import is lazy, but it sits oddly with "tracking_launch imports nothing heavy".

**D4**
- WRONG: "emits `("stage","tracking")` for that well". In `services/pipeline_runner.py`, `("stage", name)` carries no well (it calls `set_active_stage(name)`, run-level). Per-well stages are `("well_stage", (well, stage))` (lines 714–784), and `set_well_stage` rejects any stage not in `_STAGE_KEYS` (`widgets/run_dashboard.py:76`).
- The test "assert through `set_active_stage`'s effect" therefore tests the wrong seam.
- BLOCKER: the rail is the module-level `_RAIL_REMOTE`. How the dashboard learns "tracking is on" (a setter, a constructor argument) is unstated, as is the row's denominator. Finished wells are not tracked, so `set_stage_total` is needed.
- `_STAGE_PHASES` is listed as a file, but no phase mapping is specified.
- MINOR: `_COMPUTED_STAGES` is listed, but whether "tracking" belongs in it (dial fullness) is not decided.

**D5**
- BLOCKER: incremental remote runs. `_build_remote_argv` drops `--incremental`, and the remote output and input hold only the uploaded split (§9.5's own premise in `remote_runner.py`). The remote cannot re-track a well "whole", so the fetched record's key would not match the full local zip. D5 and D6 do not address this.
- AMBIGUOUS: the helper's module name is "beside `remote_fetch_nanowells.py`" with no file name. `fetch_track_files` has no return contract (compare `fetch_nanowell_tables`: count, or `None` when a listing failed). The incremental path uses transit dirs.
- AMBIGUOUS: `_per_well_remote_paths` and `well_files_to_delete` live in `remote_fetch_nanowells.py:106,112`. Does the delete list name `tracks/<WELL>_*`? Delete after fetch only?

**D6**
- BLOCKER: no implementation spec. It says "covered by B8's skip". How a resume or incremental run presents an existing record to B8 is not stated.
- AMBIGUOUS: the test lane is "remote lane or stand-in cluster". The new test file name is not given, and `tests/_lanes.py::REMOTE_FILES` (line 344) must list it.

**D7**
- AMBIGUOUS: "last lines of the subprocess output" gives no count or length bound.
- MINOR: the D3 and D7 precedence is clear.

**D8**
- AMBIGUOUS: `NOT_KEYED_ON` is the settings digest. The remote run address uses `pipeline_argv_digest` with separate `_DIGEST_SKIP_*` sets (`services/remote_run_id.py:148`). The plan never says whether the `--track*` flags join those. If they do not, toggling tracking changes the run address. If they do, a toggled run re-attaches to a complete run and fetches old results with no tracks (the CLAUDE.md §7.7 trap). The choice is not stated.

**E1**
- BLOCKER: unstated plumbing. The form is a typed store, `analyze/form_state.py` (`analyze.<name>` binds). New controls need form-state fields plus `SPECS` registration (`analyze/advanced_controls.py:258`). They also need preset and "Copy from a run" round trip and `RunSpec.to_json/from_json` persistence (the opts dict). None is mentioned.
- Existing helpers are `row_check`, `row_choice` and `row_text` (`analyze/form_controls.py:124`), and `ControlSpec` lives in `ui.controls.spec`.
- BLOCKER: "prefilled from the timepoint tokens when they parse as hours". The form has no timepoint scan before the run, and no source is named.
- The test expects `--track_interval_min 30` with no fixture that yields 30.
- AMBIGUOUS: whether a blank interval omits the flag.
- AMBIGUOUS: option values. `greedy_nodiv` and `ilp` come only from §5.6, and the model values `general_2d` and `ctc` likewise.
- MINOR: "disabled with reason" uses `disabled=` callables returning a string (`_run_reason`), which is fine. Nanowell mode comes from `opts["nanowell_format"]` (`services/pipeline_service.py:299`).

**E2**
- AMBIGUOUS: "Tick Force". Force is an `existing_output` choice (`== "force"`), not a checkbox.
- BLOCKER: "the form's pre-run summary". The only candidate is `analyze/preflight.py::_preflight_headline`, which is unnamed in the plan. `finished_here` (`services/remote_finished_wells.py:58`) takes `(output_dir, pipeline_argv, wells, …)`. The plan does not say which surface calls it for a remote target, or when.

**F1**
- BLOCKER: `write_export` has no signature, and no caller (B8 prints and writes only three files).
- UNVERIFIABLE: `geff` is not installed here, so I could not check `geff.write(graph, store, axis_names=…, zarr_format=2)`.
- The geff 1.x writer is, as I recall, `write_nx`. The plan's own §5.7 names `geff.write`. Verify before coding.
- BLOCKER: node `y, x` are not said to be corrected or raw. How "node_id_base and the tokens" go into GEFF metadata is not said. Writing zarr into `atomic_zip` (a temp dir then zip?) is not said.
- AMBIGUOUS: `ctc_rows(table)` input. Is it the link table with derived columns, or the per-track table? It also has no stated line format or separators.

**C3 / C4**
- `register_cache_projector(fn, *, columns)` and the `(ctx, label)` shape match. The real wrapper passes `label=None` (meaning all wells; `apply_field_exclusions_to_cache`, `field_exclusions.py:79`). The plan's `label` handling is unstated, and `apply_tracks_to_cache` returns `None` where `apply_field_exclusions_to_cache` returns the failed wells.
- BLOCKER: how the projector finds `out_dir`, and the label-to-file-stem spelling for `<WELL>_*` (A1 vs A01).
- AMBIGUOUS: "reported once per load via `ctx.notify`". The projector runs per well and on narrow reads, and the dedupe is unstated. `ctx.notify.set_status` and `.toast` are the real calls (`load_controller.py:410`).
- MINOR: the join should use `domain.image_identity.resolve_identity_column`, since the real column spellings vary (`image_identity.py:640`). The plan names none.
- MINOR: the memo's size bound "same idea as `row_cache.py`" is vague. `columns=lambda ctx, label: ()` is correct, since a declaration returns columns and the identity columns are carried automatically.
- `tests/_minimal_shell.py::load_dataset` exists (line 65). `review/features/registry.py::_register_cache_projectors` (line 1670) exists.

**C5**
- `review/domain/track_time.py` does not exist yet (fine). The signature `frame_interval(timepoint_hours, started_at, recorded_min)` leaves the argument types open (dict by token, or list?), as well as `Interval.source` values and `hours` units.
- AMBIGUOUS: `started_at` handling is unstated (ISO parse, time zone, median step). Is `uneven` computed for that source too?
- AMBIGUOUS: Review already has `review/features/nanowell/collect.py::_times`, `recorded_hours`, `label_hours` and `timepoint_hours` for this (lines ~211–290). The plan duplicates it without saying whether to reuse or lift it.

**H4**
- WRONG: `read_record(dataset_dir)` reads `<dir>/in/acquisition.json`, and Review holds the output folder. The existing precedent tries `data_dir/in` and `data_dir.parent/in` (`nanowell/collect.py:210`). The plan does not.
- AMBIGUOUS: `pixel_size_um` is per timepoint (`{"x","y"}`). Which timepoint, and what if they differ? Non-square tolerance is unstated.
- AMBIGUOUS: `to_display` "converts the per-track columns" and only `Speed` is labelled. The list of columns, their units and labels is not given (presumably §5.9, not specified here).
- AMBIGUOUS: an `uneven` interval, pixel-size and interval partially known (`px/h`), and Units field types.
- Test file names are unspecified, and the lane (`tests/test_tracking_*` vs `test_track_*`) follows the §9.1 rule but is not applied.

**C6**
- AMBIGUOUS: `carry_track_files` is said to have "the signature and behaviour of `carry_nanowell_tables`", which also has `keep_timepoint` and `plate` and returns `dict[dest well, rows]`. The return type is unspecified.
- Edits-file well rewrite: only the record's `well` is rewritten, and whether the edits file names a well is unstated.
- BLOCKER: Subset's "keeps all its fields and timepoints". How to compute it from `plan.filt` is unstated (`_copy_one_well` is a nested function at `datasets/subset/apply.py:282`). Channel filters are not addressed.
- Concatenate: which wells get the log line, and which dataset's tracks. For analysed+raw it keeps ds1's outputs (`_keep_nanowell_tables`), so are ds1 tracks dropped?
- Validate: `_scan_one_well` (`validate_compute.py:746`) already takes `out_dir`. The finding codes, severity and message text for "report state" are not given, so the test's exact sentence cannot be written. Layering also means it must not import `review/data/track_store`.
- Merge plates carry sites exist at `merge_plates/apply.py:512,515`, so `well_map` usage is clear.

**C11** (in §9.3)
- BLOCKER: "must survive a later run that does not track only if `out/tracks/` still exists: read `pipeline/sidecar.py` … and say in the row's notes which rule". The on-disk behaviour is delegated to the implementer. `merge_into_pipeline_info` is at `pipeline/run_report.py:654` and `write_pipeline_info` at `process_microscopy.py:2521`.
- AMBIGUOUS: batched runs write the info per batch, and the plan does not say how the block is merged.

**Rows fully implementable as written:** none. The nearest are A2–A3-style items outside my letters; within my letters every row has at least one AMBIGUOUS or worse.

## Review join, Tracking page, track viewer (§9.7–9.8)

Dry run of §9.7 (J1–J13) and §9.8 (K1–K5) against the tree at ae1d751. I read the whole tracker, DESIGN.md, and the Spatial and Nanowells packages and the seams the rows name. Nothing was run.

**Row table (§6) vs §9.** Every J and K row has a spec in §9. But §9.10 amends J6, J11, K1 and K2, and the row texts were not updated (see those rows).

**J13**
- WRONG: "Builds on `mini_dataset.py` / `dataset_builder.py`". `build_mini_dataset` has a hard-coded `WELLS`, 3 `TIMEPOINTS` ("0h/24h/48h"), 6 cells per timepoint, fov "1","2", constant centroids, flat output (no `in/`/`out/`, no zips). `dataset_builder.build_dataset` writes stub `b"mask"` zips and one cell. J13 needs its own writer. `fovs=("001","002")`, `n_timepoints=12` and 10× tracks in A02 are unreachable through either.
- BLOCKER: the record is unspecified. No builder exists for the `fields` block (status, gaps, drift, `labels_digest`). `track_table` also needs `cells` with positions and `field_shape_by_fov`; the fixture must invent them. `_labels` members must be real so `field_digests` matches. Nothing says which `pipeline_info.json` schema keys (`schema`, `fov_index`, `tp_index`) are written, or whether `dest` is the root or `out/`.
- AMBIGUOUS: which timepoint tokens `n_timepoints=12` produces, and which timepoint the gap field lacks.
- K2 conflict: the "field with a gap" is split at the gap (decision 8), so no track has an interior gap. K2's test needs an edits file; J13 does not build one.

**J1**
- WRONG: `build_tracking_tab(ctx)`. The registry calls `build(ctx, frame)`, and `build_spatial_tab(ctx, parent)` has that signature.
- WRONG: "Spatial and Nanowells shape … `on_dataset_loaded`, `view_state_io`". Spatial has neither, nor `to_config`. Spatial is in group "Analysis", not "Assays".
- BLOCKER: Spatial is the wrong template. It has no view tab bar, no Notice, no status line and no Detail-tab hosting. Those come from `nanowell/tab_view.py::build_view_bar` (`QTabBar` "PlottingSubTabs" + `register_page_tabs`) and `status_view`. DESIGN says "exactly as Nanowells", but J1 says "Spatial step for step".
- WRONG (DESIGN §2): "a slot per view (`band.slot(view)`), as Plotting and Nanowells do". Nanowells uses no slots, only `group_visible` and `visible` predicates.
- BLOCKER: the descriptor kwargs omit `rail_sections=_MAIN`; without it the page has no rail plate.
- BLOCKER: `cells_cb` is required, so the page needs a `cell_scope_compute.py`. Which cells "Save cell data…" exports is unstated (all selected wells? only the filtered tracks? with track columns?).
- AMBIGUOUS: whether `TrackingState` persists. `to_config` is named but no `review/persistence/*` module or `persistence=` spec is. `view_state_io` is a `(snapshot, apply)` pair; J10's `reset_tracking` has no registration point. `snapshot` must also cope with an unbuilt lazy page.
- MINOR: `waypoints` is already Spatial's icon.

**J2**
- AMBIGUOUS: the roster is incomplete. These also name pages: `tests/test_a_page_has_the_three_fixed_actions.py::PAGES`, `test_plot_save_menu.py::PLOT_TAB_VIEWS`, `test_export_menu_acts_on_its_own_card.py::_TAB_VIEWS`, `test_review_bands_fit_one_row.py`. `profiles/full.toml` also needs the persistence module if one is added.
- MINOR: the `_FIGURE_OWNING_FEATURES` tuple is `(attr, feature)`, and the row gives no entry text.

**J3**
- WRONG: `tracking_empty_reason(ctx) -> str | None`. `wrap_with_empty_state(reason=…)` takes `ctx -> EmptyReason | None` (title, hint, icon, in `ui_helpers.py:197`).
- WRONG vs DESIGN §5: J3 uses one sentence. DESIGN uses heading and explanation, and has a third state ("None of the selected wells has tracks… A04 was not tracked in this run"). J3 conflates "dataset has none" with "selection has none".
- BLOCKER: DESIGN's stale text uses a re-segmentation date ("2026-12-03"). The record (§5.3) stores no timestamp.
- AMBIGUOUS: DESIGN's notice action "Show the run log", and the failed vs not-asked-for distinction ("tracking failed (out of memory)"). Failed vs untracked is derivable from the record; the cause "out of memory" has no source. Three caption wordings differ (J3, §5.9, DESIGN §5).

**J4**
- BLOCKER: `min_frames` vs DESIGN's "Shortest track 2.0 h". The conversion is not stated.
- BLOCKER: the `TracesData` counts (`n_filtered_short`, `n_filtered_other`) cannot yield DESIGN's caption "34 one frame long, 31 shorter than 2.0 h, 214 with no birth".
- Missing: the "mean stops where fewer than 5 tracks of a well remain" rule, and the ± SD band across wells.
- Missing: how a measurement plus channel maps to a column name.
- Missing: whether QC, Cell Gating or Included exclusions apply (CLAUDE.md §7.11).
- Missing: how x in hours is obtained, and how the mean handles wells that end at different times.

**J5**
- WRONG: "drawn compressed with a note, per DESIGN.md". DESIGN has no compression; §11.7 says "fixes branch pitch and lets the card grow".
- BLOCKER: `layout_lineage(table, root)` takes only the per-track table, but colour is "per cell, frame by frame".
- AMBIGUOUS: daughter order for the "exact leaf order" test, and whether the "fork at the division timepoint" x is the parent's last or the daughters' first.
- Missing: end-shape marks (▷ □ ✕), the 2nd–98th percentile colour range, and compression.

**J6**
- WRONG vs §9.10: no *Shortest cycle counted* parameter. `cycle_lengths(table, units)` takes a per-track table, but §5.9 says durations come from per-cell `timepoint_hours`, and `Units` carries only one interval.
- AMBIGUOUS: whether `n_complete` in "n of m" is counted before or after the shortest-cycle filter. "Cumulative divisions per starting cell" does not define the division time (parent's last or daughters' first) or the denominator.
- Open: how per-well arrays are formed when the table has no well column.

**J7**
- Missing: two thresholds (2.0 h and 5.0 h), the longest lag, and the 60-path cap, all in DESIGN.
- AMBIGUOUS: the contradiction on showing `n_tracks` per lag (H2 returns it; DESIGN §11.9 says "not yet shown").

**J8**
- MINOR: "find the existing table widget" is deferred, while DESIGN says `QTableView` as Review CSV does. The label "Save ▸ Data" differs from DESIGN's "Save track table…". The Table's Start, Fate and Search controls are unspecified. The phone form of the Table is not stated.

**J9**
- MINOR: the "mean of well values" definition is stated, but its inputs depend on J4, J6 and J7 being resolved.

**J10**
- WRONG: "emits one bus event". `EventBus` has a capped catalogue of five signals, held by a guard. The only candidate is `focused_cell_changed`, whose payload is `FocusState`. The relation to `review.core.cell_focus` (app-wide focused cell) is unstated. Scatter's viewer calls `focus_cell`.
- AMBIGUOUS: DESIGN §8 says a click takes the nearest track within 6 px on `button_press`, while the row says a matplotlib "pick event". DESIGN also picks from Divisions and Motility points; J10 omits them.
- MISSING: "selection change clears focus and closes the viewer". The restored focus's behaviour when the `track_id` no longer exists is unspecified.

**J11**
- MINOR: the colour fallbacks are in §9.10 and DESIGN §9, not in the row.

**J12**
- AMBIGUOUS: "tracked" in `DATASETS` also needs `EMPTY` entries for each `Tracking/<view>` key (five views × three kinds × desk/phone), and a `("tracked", family)` entry. The row says "list Tracking in EMPTY".
- Missing: `_page_tour.INSPECTOR_PAGES_OF` (the viewer lives in the inspector). `test_tracking_fits_a_phone.py` must join `tests/_lanes.py::UI_LANE_FILES` with a reason.
- AMBIGUOUS: which widget and which `form_registry` kind is declared.
- CONTRADICTION: the viewer is "below the figure" (§5.9, J12) vs the Detail tab in the Controls sheet (DESIGN §7).

**K1**
- WRONG: `load_cell` (K4, §5.10) returns a bbox-plus-18 px crop clipped to the field, with variable shape and an outline relative to that box. It cannot give a fixed window centred on the centroid and zero-padded. It needs `frame_load.load_frame_array` / `load_mask_array` directly.
- BLOCKER: the window is the track's largest bbox, but frames load "current first, then outward". The size is unknown until every mask is read. The source of the boxes is unspecified.
- BLOCKER: the centre must use `shape_centroid_*` or the mask, not `corrected_*` (drift-shifted).
- WRONG vs DESIGN: the percentile rule is `display_window`'s 1st–99th, but DESIGN says 1st–99.9th "of the track".
- BLOCKER: `track_cells(frame, track_id)` has no well-timepoint list, so it cannot emit `None` gaps. "CellAddress" is Scatter's 4-field dataclass; §9.1 defines a 3-tuple.
- Missing from the row: hosting through `inspector_service.show_detail(ctx, widget, title, anchor=…)`, Pop out, the Brightness min/max/Auto fields, the facts line, hover and keyboard, and the play/pause glyph (§9.10 says to add one; `icons.py` has none).

**K2**
- CONTRADICTION: Parent / Daughter 1 / Daughter 2 buttons (K2) vs DESIGN's always-present thumbnail relative cards, lit at the ends.
- CONTRADICTION: §9.10 says to build the gap track via an edits file, but K2 says to use J13's gap field.

**K3**
- MINOR: how the page is activated is unspecified. The button should hide when `image_browser.show_cell` is absent (§5.10), but K3 only sets a status line on a falsy result.

**K4**
- MINOR: the LRU bound and the per-channel cache key are unspecified (`load_cell` loads every channel in one call).

**K5**
- CONTRADICTION: Traces only (K5, §5.10) vs Traces and Lineage (DESIGN §2). The conversion of the marker's x for "since birth" is unstated.

**Implementable as written:** none fully. J9, J11 and J8 need only MINOR choices.

## Corrections round trip, docs, guards, host proof (§9.9–9.10) and whole-document checks

Dry run of §9.9 (L1–L9), §9.10 (U1, G1–G3, P1) and the dependent parts of §5.8, §9.0 and §9.1. I checked the repository, and I downloaded the motile-tracker 5.0.1, funtracks 2.2.1 and geff wheels to check the launcher calls. Nothing was edited.

**Whole-document checks**
- (a) Row ids: all 74 rows in §6 have a §9 spec, and every §9 id is in §6. P0 has no §9 spec, which is fine because it is done. The Counts line (74 rows, 72 todo, 2 done) matches the table.
- (b) §4 never names C11 (the `pipeline_info.json` tracking block). The other rows are covered by range or group ("C3–C5", "(B)", "(L)").
- (b) **BLOCKER (ordering):** J2 (phase 2) adds the `ui/help_topics.py::SECTION_BY_PAGE` entry, but G1 (phase 5) writes the README heading it names. `tests/test_help_topics.py::test_every_topic_names_a_real_heading` fails in between, and it is part of the guard family. The heading text is also never given.
- (b) J12 (phase 2) tests "the corrections summary", which is built in L7 (phase 3). Nothing in J or L builds the **Correct tracks…** band button that DESIGN.md §2 says is there. The plan also does not say which field is sent when no track is focused.
- (c) 9.0 does not name `scripts/preflight.sh`, the commit trailer or the push cadence. Those are in CLAUDE.md and §4. It says to "update the counts line" in each row's commit, but line 10 and CLAUDE.md §6.1 #3 say no total is typed. MINOR.

**L1**
- BLOCKER: the checksum is written "crc:size" (L1) and "CRC:size" (§9.3), and the CRC base (decimal or hex) is not given. `frames` is keyed by timepoint only, so the fov is implicit. The type of `frame_checksums` in `apply_edits` is not given, and neither is how many zips `load_well_tracks` opens to build it.
- AMBIGUOUS: "touched cells". L2 requires both halves of a cut track to be `track_edited`, but `cut` stores only the child. Either the touched set includes the old parent (the test needs this), or only the child (the text reads this way).
- AMBIGUOUS: the not-applicable reasons are not enumerated, though the tests assert their text.
- AMBIGUOUS: the decision on `STORED_AT` / registry / `reset_scopes`. `cell_overrides.json` is a fixed filename in `data_dir`, handled through `registry.register("cell_overrides", save=…, load=…)` and `STORED_AT[("cell_overrides.json", None)]`. A per-well file under `out/tracks/` does not map onto that, so "follow what that file does" gives no answer.
- MINOR: it is not said whether `append_ops` keeps unknown ops when it rewrites the file, or what happens to duplicates when *Apply* runs twice. `out_dir` is used for both `out/` and the dataset root: `load_well_tracks(out_dir, …)` "finds `out/tracks/…`", and `nanowell_focus_gate.py:63` says "out/ or its parent".

**L2**
- BLOCKER: `derive_track_columns` (C7) adds six columns, not `step_px` (§5.3 says "derived"). After a correction, `step_px`, `path_px` and `mean_step_px` go stale unless `add_positions` is re-run, and the plan does not say to.
- BLOCKER: the per-track table is recomputed by `track_table(cells, field_shape_by_fov, …)`, but the record (§5.3) has no field shape. Review cannot recompute `left_field` after an edit.
- MINOR: `track_edited` is not in C7, in `describe_columns`, or in §5.3's column list. The `describe_columns` test requires every written column to have an entry.

**L3**
- BLOCKER: the signature `write_bundle(dest, *, well, fov, labels, images, …)` does not say whether `labels` and `images` are arrays or callables. The frame loaders it points to are `load_frame_array(ctx, cache, …)`, which returns float32 and may be top-hat, and `load_mask_array`, which rint-casts to int32. That contradicts "raw nuclear frames" and "the `_labels` images unchanged". Both need `ctx` and a populated cache, which clashes with "Qt-free".
- BLOCKER: the nuclear channel is never identified on the Review side. The record does not store `nuclear_token`.
- BLOCKER: `links.csv` `y`/`x` do not say whether they are raw centroids or drift-corrected. `labels.tif` is unshifted, so they must be image coordinates (corrected minus drift).
- BLOCKER: the dtypes of `nuclear.tif` and `labels.tif` and the fields of `bundle.json` are not given. The per-frame checksum shape is not given, nor its value for a missing timepoint. Empty `parent_node_id` is not defined in the CSV.
- MINOR: `bundle_compute.py` tests must be named `tests/test_tracking_*.py` (§9.1). The row gives no file names for L3, L4, L5 or L7.

**L4**
- WRONG: L5 and the launcher assume `motile_tracker.__version__`. In the 5.0.1 wheel `motile_tracker/__init__.py` only exports `StartupWidget`, and the version is in `motile_tracker._version`. L5's check command would always fail with `AttributeError`. Use `importlib.metadata.version("motile-tracker")`.
- BLOCKER: the exact `geff.write` call is missing. geff 1.4 `write` takes `axis_names`, `axis_types` and `zarr_format` (default 3), and the plan itself says "building the GEFF from a CSV inside the launcher" is unverified. The launcher's read-back call (`geff.read`) is not named.
- BLOCKER: `export_to_geff` writes the graph to `<out_dir>/tracks.geff` and the segmentation to `<out_dir>.parent/segmentation.tif`, a sibling of `out_dir` (funtracks `_export.py`, checked against the 2.2.1 wheel). The plan says "copies the exported segmentation" without a path.
- BLOCKER: with `seg_relabel=None` the exported labels are the node ids themselves, as int32 (the import also relabels seg_id to node id). Returned label values are therefore `t*base+nucleus_id`, not `nucleus_id`. The plan never says this. `compare` has no decoding rule, so `cells_changed` cannot be written. At the default base, int32 overflows from t=2148, and a larger base overflows sooner (a base of 10 million from t=215).
- AMBIGUOUS: `done.json`, the returned `links.csv` and the argv/exit behaviour are unspecified.
  - `done.json` has no fields; it is only a marker.
  - The returned `links.csv` is "(node_id, t, parent_node_id)" and a node with two parents is unrepresentable.
  - `--self-check` does not say which edit it makes.
  - `name` for `add_tracks`, the temporary GEFF's lifetime and any launcher error report are not given.

**L5**
- BLOCKER: "Settings ▸ Tracking" does not exist. The app has no settings dialog, only the rail-head Palette menu (`ui/palette_setting.py`). The key `tracking/motile_python` is given and is storable through `core.app_settings.app_settings()`, but nothing says how the user sets it.
- MINOR: U1 adds a second disabled state, "images not on this machine", with its own sentence. Neither the L5 spec nor its tests say how it is detected or what it says.

**L6 and the process lifecycle**
- BLOCKER: the lifecycle is undefined. The plan says only a detached `Popen` and a `QTimer` poll for `done.json`.
  - Not specified: the environment (a frozen app's `PYTHONHOME`/`DYLD_*` would break the child), the platform detach flags, and where stdout/stderr go.
  - There is no watching of process exit, so a crashed launcher or a closed window leaves the UI waiting forever.
  - There is no cancel, no poll interval, and no behaviour on dataset change, app quit or restart.
  - "Cleared first" would delete a returned folder the user has not yet applied.
  - The UI states (starting, open, returned, failed, cancelled) are not listed.

**L7 and L8**
- BLOCKER: the diff algorithm is not defined.
  - A changed parent gives a removal and an addition; whether to emit a `cut` plus a `link`, or only the `link`, is not said.
  - The bridging link the editor adds on a delete is not covered; whether to import it is not said.
  - Links touching a deleted, changed or added cell are not covered.
  - Op order is not given, although L1 applies ops in order.
  - A node with two parents is not covered.
  - Returned-label decoding is missing (see L4).
- AMBIGUOUS: the UI differs from DESIGN.md. L7 describes a panel with *Apply* and *Discard* and the text "3 links removed, 2 added, 1 cell deleted". DESIGN.md §5 describes an information notice with **Review and apply…** opening a dialog, and the text "9 links cut, 4 links added, 1 division set". `Comparison` has no "division" category. §9.7 says DESIGN.md wins on appearance.

**L9**
- WRONG: `_Docs/_Installation/all_well.spec:199-205` already ships the whole `review` package (as a directory, or per file under a profile), so the launcher is already bundled. A separate data entry would duplicate it, which `test_spec_ships_every_first_party_module` argues against. The "data list" is directory tuples, so the test and the "remove the data entry" break-it do not exist as written. `launcher_path()` has no named home, and the "bundled resources helper" is not identified.

**U1, G1, G2, G3, P1**
- G1: the heading name and its level and parent in the README are not given. The heading must also be mapped in `scripts/profile_build.py::README_SECTION_FEATURES`. See the ordering BLOCKER above.
- G2: its section references exist (§6.2, §6.6, §9.6, §5.6, §6.2i). MINOR.
- P1: BLOCKER for anyone but a human with a host. The row gives no procedure, instrumentation, output location or threshold-change rule, and the record stores no per-field seconds or peak GPU memory. "See its row" in §9.10 points back to a one-line row.
- MINOR: U1 says ".aw_* folders", but the existing `.aw_*` items in `datasets/` are marker files, not folders.

**Fully implementable as written**
- G2 (references checked).
- U1 (done).
- G3 (only mechanical).

Everything else in L1–L9, G1 and P1 has at least one BLOCKER above.
