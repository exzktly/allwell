# Cell tracking plan: what a second dry run still found

After the row specifications were rewritten (tracker at commit 2caa1da), four
readers with no prior context dry-ran them again. Their reports are below,
unedited. They are hypotheses to check against the tree. This file replaces the
first round's report, whose points are accounted for in `revision_notes/`, and is
deleted with that folder when every point is answered in the tracker.

## Sections 9.2–9.4

Dry-run of §9.2–9.4 against the repo (read/grep only; one throwaway pandas check in /tmp).

BLOCKER
- B8 `--tile_max_cells INT` (l.3090) has no destination. `track_well` (l.3124) takes no `tile_max_cells`, `track_field` takes `max_cells`, and `field_is_current` is called with the constant `TILE_MAX_CELLS` (l.3142). P1 (l.7097–7101) calls it "the one option B8 has". Missing: whether it reaches `track_field`, the keys and the record's `parameters["tile_max_cells"]`.
- B8 step 1/3 and C10: an all-`skipped` record (weights missing) or a `failed` field has no stated value for `weights_hash` (the call that raised), `trackastra_version`, the field's `timepoints`, `gaps`, `shape_px` or `labels_digest`. C10 only fixes `drift {}`, `tiling` null and counts 0. These are on-disk values.
- F2/B8: nothing says who calls `check_ids_fit`, or when `export_refused` is set. F2 says "the step catches it per field", but B8's `track_field`/`track_well` never mention it, and `write_export` receives an already-built record (l.4005).
- B5 `cell_centroids(labels, timepoint_indices)`: the output `t` is the frame index in the stack, so the purpose of `timepoint_indices` is unstated. The conversion to C9's input frame (`fov, timepoint, …`) is also unstated.

WRONG
- C1 "two writes of one table are the same bytes" (l.2217, test l.2506): pandas writes the target filename into the gzip header. I checked pandas 2.2.3 with `mtime=0`. Two files with different names give different bytes. C1 step 3 writes to `staging_path(target)`, whose name carries `pid<N>`. Same-process tests pass, but a re-run in another process (B8 `test_a_second_run…bytes equal`, the real resume) does not. The spec needs a fixed header name, for example `gzip.GzipFile(filename="")`.
- B1 move (l.2748–2754): `process_microscopy.py:1299` is `_is_nuclear_filename(name, stem, nuclear_token, channel_idx, sep)`, positional, with `stem`. The plan's `is_nuclear_name(name, *, nuclear_token, channel_idx, sep)` has no `stem` and is keyword-only. "Bodies unchanged" and "one-line bindings" cannot hold; the call at `process_microscopy.py:1349` is positional.
- C11 fetch side: the plan puts the `read_user_blocks` line "in `verify_and_cleanup` (services/remote_fetch.py)". It is in the fetch class's `verify` (remote_fetch.py:1529, `restore_user_blocks` ~1542). `verify_and_cleanup` lives in `RemoteRunner`. The variable is `run.local_output_dir`.
- §9.5 fixture (l.4717–4720) uses `provenance` `mode "pretrained"` and `drift true`, and `field_digests(out_zip_path, schema)`. §9.1/C10 say modes are `greedy/greedy_nodiv/ilp` and the key is `drift_correction`. C2 says `field_digests(out_zip, *, schema, sep)`.

CONTRADICTION
- Dependency cycles, against l.363 "No row uses anything made by a row after it" and decision 20:
  - A4 "Depends on B3" (l.1980) vs B3 "Depends on A4's `weights_path`" (l.3019).
  - B1 `list_well_frames` fills `WellFrames.timepoints` with B4's `well_timepoints` (l.2840), but B1 is committed first and B4 "Depends on B1".
  - B4's `test_no_link_crosses_a_gap` (l.2857) uses B8's `track_field`.
  - A4's `--fetch_weights` and A5's `--self_test` CLIs, and A5's `test_the_self_test_command…` (l.2115, B8's `main`), need B8, yet A4/A5 depend only on B3/A4.
- l.2154 says "none of these test files joins a roster in `tests/_lanes.py`" (§9.3), but C11 adds `tests/test_track_remote_fetch.py` to the remote roster (l.2671).
- A3 `TRACKING_IMPORTS` includes `geff` (l.1887), but `TRACKING_REQUIRED_IMPORTS` (probe/install, l.1805) does not. A host can be "install complete" yet "not ready". This is deliberate-looking, but the plan never says so.

Verified as matching the repo, with no issue:
- `services/remote_bootstrap.py`: `_PROBE_SCRIPT` placeholders, `HostProbe`, `probe_host`, `pip_install_script`, `_ssh_run`, `install_cellpose_deps`, and `main` step 6 (second probe).
- `services/remote_conda.py`: `CONDA_ENV_SHELL_HELPERS`, `aw_env_ready`, `aw_cellpose_env_ready`, `_IMPORT_PROBE_PY`.
- `_REQUIRED_REMOTE_FILES`, the spec data tuple (all_well.spec:179), and the literal manifest tail (test_remote_runner.py:1959).
- Both REMOTE_FILES test entries, and the `DECISION_SITES`/`REUSE_PRIMITIVES` scan (it covers `pipeline/`).
- `util/schema_infer`-style helpers: `fov_tp_from_name`, `is_run_input_member`, `is_group_image`, `staging_path`, `write_json_atomic`, `copy_container_members`, `memory_available`, `sort_key` (timepoint and fov).
- skimage 0.24 `normalization` argument, label-to-raw pairing via `build_processed_output_path`, and `_UNMERGEABLE_BLOCKS` plus its guard test.
- Hand-computed literals in C9, H1, H2, H3, F2, A5 and B5 (overlap 120/64) are arithmetically correct.

Implementable as written: A2, A6, C7, C9, H1, H2, H3, C8, C2, F2 (node-id functions only), B2, B5, B6, A5 (code and tests, apart from the B8 `main` dependency).
Not as written: A3 (the geff mismatch is harmless but ambiguous), A4, B1, B3/B7, B4, B8, C1/C10, C11 (the items above).

Overall: a competent implementer could build most of §9.2–9.4 from the text. The four BLOCKERs, the gzip header defect, the `is_nuclear_name` signature and the A4/B3/B1/B4/B8 ordering cycle need decisions before a faithful, committable-in-order build.

## Sections 9.5–9.6

Dry-run of rows in §9.5–§9.6 (read-only, nothing edited, no lanes run). Line numbers in quotes are the tracker's unless a path is given.

**BLOCKER**
- **D5.** `fetch_track_files` and `well_files_to_delete` must know "the run's pipeline arguments carry `--track`". `_RemoteRun` (`services/remote_run_state.py:71-112`) holds no argv. Its only argv-derived flag is `nanowell: bool`, set at `services/remote_runner.py:626`. The row's Files list names neither file, and no source for the flag is given. A new `tracked` field there is implied but never stated.
- **D3 and B6.** D3 creates `pipeline/file_lock.py`. `tests/test_remote_manifest.py:66-88` fails for any new `pipeline/*.py` missing from `_REQUIRED_REMOTE_FILES`, and `nanowell_tiles` would import it. B6 (3205-3222) lists only `track_tables`, `tracking`, `tracking_launch` and the requirements file, and D3's Files omit `services/remote_manifest.py`.
- **F1.** `ctc_rows(links)` must emit well timepoint indices as `start`/`end`. The link table holds only timepoint tokens, and no derived column is an index (§9.3 `LINK_DERIVED_COLUMNS`). The ordered `timepoints` list is not a parameter, so the signature cannot produce the output.
- **C3.**
  - Only one toast sentence is quoted. The text for one stale well with no unverified wells, and for unreadable wells, is not given, yet test 3 asserts the text.
  - "The dataset-load path calls `clear_memo()`" names no function. Core code (`review/core/dataset_state.py::begin_load`) cannot import a removable module.

**WRONG**
- **D3 staging names.** `util/zip_write.py:84-86` `staging_path()` embeds `os.getpid()`. The step subprocess writes the staging files, so the launcher computes names with its own pid and cannot find them. The JSON record stages through `util/json_write.py` (`tempfile`), not `staging_path`. The test-2 assertion "none of their staging names exists" is therefore unsatisfiable as written.
- **D1 test 3 and D3 test 2.** They patch `pipeline.run_report.seal_well_complete`. `process_microscopy.py:186` binds it by name and calls it at `:2139` (same for `record_well_settings`, `:174`/`:2138`). The patch must target `process_microscopy.seal_well_complete`.
- **D1 test 6.** It asserts `fcntl` is absent after `import pipeline.tracking_launch`. I verified that `import subprocess` pulls in `fcntl` on CPython 3.11 POSIX (`/usr/lib/python3.11/subprocess.py`, top-level `import fcntl`). So `subprocess` must be imported inside the function, which the row never says.
- **D3 test 2.** `pipeline/suspend.py:105-107` `request_suspend()` only sets the in-process flag. "(through the request file named by `ALLWELL_SUSPEND_FILE`)" is wrong: the file route is `is_suspended()` seeing the path from `watch_request_file`.
- **E1.** Spec `disabled=` callables receive `store` (`analyze/nanowell_controls.py:138`, `analyze/advanced_controls.py:230-231`: `store.read("analyze.remote_name")`), not `self._form_state`. The `place=` argument required by `row_check`/`row_choice`/`row_text` (`analyze/form_controls.py:114-134`) is not specified. How the section renders specs (`nanowell_section.py:279`, `_spec_entry`) is not stated.
- **D6 test 2.** It reads the spec from `_collect_run_spec` (`analyze/run_spec.py:56`). `resume_aware_spec` and `_nanowell_remote_resume_by_well` run only inside `start_run` (`:119-124`), so the test seam is unspecified.

**CONTRADICTION**
- §5.3 line 532 says the edits file is written "through `apply_track_ops` and `withdraw_track_ops` only". §5.12 (1193-1197) and decision 21 (1741) name `remove_ops`.
- B8 (3100) says argparse errors exit 2. D1 (3345) treats exit 2 plus a record as `"skipped"`. A stale record from an earlier run is never removed before the spawn, so a flag error would read as `"skipped"`.
- C6 Concatenate says to log "at the two sites … (`_keep_nanowell_tables` and `_carry_nanowell_results`' caller)", yet requires the sentence "once per well". It is unclear whether both sites log, which could duplicate.

**Checked and matching the repository.** Matched as claimed:
- `pipeline/cli_args.py` (`--incremental` at `:419`, `nanowell_options_from_args` at `:684`).
- `process_well_zip_task` structure (record/seal at `:2138-2139`), the `_nanowell=` template line (`:2803`) and the `args.*` values passed to `write_pipeline_info`.
- `ProgressTracker.parse`, `RunDashboard.reset` and `_set_running_ui_state` signatures.
- The `_compose_*` and `_handover_*` call sites in `services/`, the `_remote_quote` exemption and the `AW_PREFIX_ARG` precedent.
- `NOT_KEYED_ON`, `_DIGEST_SKIP_VALUE` and the launch-command test.
- `PipelineRunner._finished_here`.
- `FetchedOutputVerifier` owns `_rsync_optional` and `_retry_one_well`, which resolves D5's "not traced" note.
- The cache-projector registry (`_lazy_projector` sets `__name__`; `registry.get` exists) and `ctx.state.dataset.pipeline_info["schema"]` / `["separator"]`, which resolves C3's "not traced" note.
- The `review/features/nanowell/collect.py` time helpers, `SubsetFilter` fields, `Finding`, `carry_nanowell_tables` and the call sites in `datasets/`.

**Implementable as written** (trivial fixes only): D2, D4, D7, D8, E2, E3, C5, H4, C6.

**Needing the fixes above first:** D1 (code fine, tests 3 and 6 wrong), D3, D5, D6 (test seam), E1, F1, C3/C4.

**Judgement:** a competent implementer could build §9.5–§9.6 from this text, but not blindly. About nine rows are clean. The remaining seven or so each need a short correction or one guess: the D5 run flag, the manifest entry for `file_lock`, the `ctc_rows` signature, the exact toast strings, and the three wrong test patch targets or assertions. None of these changes an on-disk format.

## Sections 9.7–9.8

Dry run of 9.7–9.8 against tree 2caa1da. Read-only; no lanes run. Line numbers are tracker lines unless a path is given.

**BLOCKER**
- **J4 Steps box.** The `Shortest track`, `Shortest cycle counted` and `Longest lag` controls store steps but show hours with a ` h` or ` frames` suffix. `ui/controls/spec.py` has no suffix or unit-conversion kind. NUMBER has min/max/step/decimals only, and `to_text`/`from_text` exist only for TEXT. The plan says "a steps box as defined under *Steps*" and never names a ControlSpec kind or a custom widget.
- **J1 Display button.** The band-action order (4819–4821) omits `band.add_action(display_btn)`. `nanowell/tab_view.py:329` adds it, and `review/core/band_fixed_actions.py` finds the Appearance tab through that button. As written, the Display page would be unreachable.
- **J3 `collect_wells` bridge.** It says "keep the returned bridge on the controller". `AppRuntime` (`review/core/app_runtime.py`) has fixed `__slots__` and no tracking namespace, and `TrackingState` lists only `data`, `hits` and `request`. There is nowhere to keep it.
- **J3 test.** The partial-state caption's "plus the group clause" for `B01` is not given. `B01` is a solo group with 0 of 1 usable wells, so "drawn from 0 of its 1 wells" reads oddly and the literal is unstated.
- **K3 test.** It needs `ctx.window._notebook`, which the minimal shell lacks. `image_browser/controller.py:92` guards with `getattr(ctx.window, "_notebook", None)`. The plan does not say whether to use a real `ReviewApp` or a stub notebook.
- **K3 Scatter test.** "Show the cell (A01, 001, 02h30m, 3)". `ScatterCellViewer.show_cell(well, row_idx, nuclear_id)` (`cell_viewer_view.py:229`) takes a row index. `tests/test_scatter_cell_popup.py` reaches it through `open_scatter_cell_viewer(ctx, well, "", nid, row_idx)`, and the plan names neither.
- **J10 / K3 selection.** "Selected wells" is ambiguous. `build_page` selects nothing, and `plot_group_well_lists` ignores `selected_wells` once replicate sets exist.

**WRONG**
- **J4 Measurement/Channel model is inverted.** Shape features and ratios are entries of `plot_channel_options` (`channel_state_controller.py:797`). For them `metric_options` returns only `Calculated Val`, and `metric_disabled_reason` (843) greys the metric control (`NO_PROPERTY_CHOICE`). The plan greys Channel for a shape measurement and says `metric_disabled_reason` greys "an option". It also lists Area and Eccentricity as Measurement entries, as DESIGN §6 does, and no function maps them onto (channel entry, metric key).
- **"Groups and wells" (4570–4576).**
  - `page_groups` (`nanowell/controller.py:305`) does not call `plot_group_well_lists`. It calls `active_wells` (277) with `fallback_to_all=False` and then `replicate_groups` → `named_groups`. The plan says copy that use with `fallback_to_all=True`.
  - Display names come from `replicate_display_label` and `well_names`, not from the raw `name` the function returns.
  - `sel_color(ctx, group)` (`selection_controller.py:1850`) takes a selection dict, not a group. The helper that fits is `data_loading.plot_group_color(ctx, name, rset)`.
- **J1 `cell_scope`.** `CellScope.wells` is `tuple[(group_name, well_label)]` (`export/cell_scope_compute.py:128`). The plan says `wells=<the usable wells>`. The J1 test asserts "its `wells` are the usable wells" without giving a shape.
- **J1 registry helpers.** `redraw`, `view_state_io` and `services` need `() -> callable` factories, as `_redraw_nanowell`, `_nanowell_view_state_io` and `_svc_nanowell_plot_link` are. `_lazy_hook` returns `hook(ctx)` and `_lazy_state` calls the attribute, so none of the four helpers named produces a service factory.
- **J3 `Notice.ATTENTION`** does not exist. The constant is module-level `widgets.notice.ATTENTION`.
- **J4 `spans_movie`.** It is a links/cells column. `TRACK_COLUMNS` (2190–2194) has no `spans_movie`, and `WellData.table` is not said to gain it.
- **J12 tour anchor.** `_page_tour._inspector_pages` (`tests/_page_tour.py:229`) anchors on the hard-coded `_nw_metric_cb`. Adding `"Tracking/"` to `INSPECTOR_PAGES_OF` finds no band and does nothing. The `kind == "nanowell"` gate is at line 58.
- **K3 button name.** The existing Scatter button is **Show in Segmentation** (`_show_in_seg_btn`, line 197), not "Open in Segmentation". Its own failure sentence differs from the plan's.
- **K1 Pop out.** `nanowell/popout_view.py` holds control rows only. The top-level window class is in `nanowell/tab_view.py` around lines 695–730.
- **K1 `popup_channels`** is about six lines, not four. Minor.

**CONTRADICTION**
- **`current_cell()` return.** 9.8 (5589) gives `(fov, timepoint, nucleus_id)`. L10 (6959) gives `(well, fov, timepoint, nucleus_id)`.
- **Edit row key.** 9.8 (5598) uses `_tr_viewer_edit_row` with object name `TrackViewerEditRow`. L10 (6964) registers `_tr_viewer_actions`.
- **Refresh path.** J's `tr_refresh_well` (4613–4621) is called after the file write and re-projection, and it calls `set_track` again. L10's `_refresh_well` (6950–6957) does invalidate, project, recompute and a viewer `reload()`. `reload()` is not in 9.8's interface.
- **Record key.** 9.7 (4985, J7 test, J13 provenance) says provenance `drift`. C10 (2436) says `drift_correction`, `weights_hash`, `trackastra_version`, `frame_interval_min`.
- **`WellTracks.record`.** J3 (4588) says C3 exposes it. C3's field list (4118–4122) has no `record`.
- **Field statuses.** `well_status` counts `tracked` and `unverified` as usable. C3 `field_states` has only `tracked`, `stale`, `unverified`, `skipped`, `failed`, while C10 and C6 also have `split_at_gap` and `tiled`. J13 gives the gap field status `tracked`, but C10's rule makes it `split_at_gap`.
- **`load_well_tracks` signature.** C3 requires keyword-only `schema` and `sep`. J's `collect_wells` and the J13 tests call it without them. The plan itself says where Review keeps them was "not traced".
- **Unit labels.** H4 `Units.time` is `"frames"`, and its labels are `Net displacement (µm)` and `Cell cycle`. J8's headers are `First (h)`, `Net (µm)` and `Cycle (h)`, with fallback `(frame)`. J8 says the unit comes from H4 without saying how.
- **DESIGN vs tracker, no winner stated.**
  - DESIGN §4.8 and §10.3 put **Correct tracks…** in the viewer's actions. 9.8 lists only K3 and Pop out.
  - DESIGN §8 specifies hover tooltips and hover thickening, which the tracker never mentions.
  - DESIGN names the rail icon `waypoints` (Spatial already uses it); the tracker says `move`. The 9.7 preamble covers wording, not icons.

**Implementable as written:** J2, J5, J6, J9, J11, J14, K2, K4, K5. The arithmetic of the J13 fixture and the J4–J9 expected values checked out on spot checks. J1, J3, J4, J7, J8, J10, J12, J13, K1 and K3 each hit an item above.

**Overall:** a competent implementer could build most of 9.7–9.8 from this text, but not all of it without guessing. The Measurement/Channel model, the steps-box control, group naming and colour, the band's Display button, the K3 test setup and the L10 interface mismatches need fixing first.

## Sections 9.9–9.10 and whole-document checks

Dry-run of §9.9 (L1–L10) and §9.10 (U1, G1–G3, P1) against /home/user/allwell. The file is `_Docs/Markdowns/CELL_TRACKING_TRACKER.md`. Every repository symbol I checked exists as claimed, except the one WRONG below. Those include `atomic_write_json`, `writes_suspended`, `WritesSuspended`, `STORED_AT`, `before_write`, `SIDECAR_DOMAINS`, `Notice` and its signals, `make_action_menu_button`, `run_off_thread`, `app_settings`, `find_*_well_zips_in_dir`, `build_page`, `write_json_atomic`, the spec's package loop, and `_MEIPASS` use.

**BLOCKER**
1. **Field token form (L1, L2, L3, L10).** The plan never says which fov form ops, bundles and links use. `WellTracks.links` has a normalised fov (C3, line 4118; `normalize_fov("001")` returns `"1"`, `domain/image_identity.py:384`). The ops (line 5972), `frame_checksums` keys and `record["fields"]` keys are raw `"001"`. L2 step 4 builds `field_timepoints` from raw record keys. L10 previews against `load_well_tracks(...).links`. L3 filters `cells` by `fov`. As written, J13's `"001"` ops decline with `REASON_NO_CELL`, and the L5 and L10 text "field 001" has no stated form.
2. **WellTracks attribute names (L2, L10).** L2 line 6160 says "`WellTracks` gains `deleted` and `ops`, and its state gains `edits_applied`, `edits_not_applicable`, `edits_stale`, `edits_unknown`, `edits_problem`". Line 6135 says "sets `state.edits_problem`". C3 (line 4118) defines a frozen `WellTracks` with `edit_counts`. There is no "state" object, and L10 says `withdraw_track_ops` returns "the one `load_well_tracks` produces", which is an `EditReport` that the store never holds.
3. **J13 cannot supply what L2 and L3 tests need.** L2 (line 6181) and L3 (line 6283) need "non-zero drift (J13's)" and `uint16` raw frames with a drifting second field. J13 (line 4690) writes "drift zero at every timepoint" and gives no dtype.
4. **RoundTrip test seam (L6, L5).** The plan names no attribute for the `RoundTrip` instance, not even under the feature's runtime slot. It also gives no seam for injecting `FakeProcess` as `process_factory` into a controller that the page builds. L5's causes 5 and 6 need the `starting`, `open` and `returned` states from L6, which is placed after L5.
5. **`append_ops` and missing ids (L1, J13).** The plan does not say what `append_ops` does with an op that lacks `id` or `written_at`. L10 completes ids, but J13's `edits=` and L2's test call `append_ops` directly.

**WRONG**
- **G1 (line 7028):** "add its line to the `## Contents` list beside Nanowells". `README_WellViewer.md:34-70` has no Nanowells entry. Image Browser, smFISH and Review CSV share one line (about line 49). `README_SECTION_FEATURES` in `scripts/profile_build.py:127` also has no Nanowells key, which is fine. The `### Nanowells` and `### Image Browser` positions (README lines 6773 and 8015) and the `#### Nanowell arrays` heading (line 215) are correct.

**CONTRADICTION**
- **Viewer `current_cell()`:** L10 (line 6959) gives `tuple[str, str, str, int]` with the well included. §9.8 (line 5591) gives `tuple[str, str, int]`, which is the address of §9.1.
- **Viewer edit-row name:** L10 registers `_tr_viewer_actions` (line 6964). §9.8 (line 5599) registers `_tr_viewer_edit_row` with object name `TrackViewerEditRow`.
- **Refresh path:** L10's `_refresh_well` (line 6951-6957) calls `tr_recompute`, clears the focus itself and calls a viewer `reload()`. §9.7 (line 4613) says `tr_refresh_well(ctx, well)` does that work and calls `set_track`. §9.8 has no `reload`, and L10 never mentions `tr_refresh_well`.
- **Link across a gap:** L2 (line 6184) says a `link` across the gap makes the edited track's `path_px` include the step. C8 (line 2352) says `path_px` counts only steps whose predecessor is exactly one timepoint index earlier ("a step across a skipped timepoint is not counted").
- **`track_table` signature:** J13 (line 4712) calls `track_table(links, field_shape_by_fov=…, gaps_by_fov=…)`. C8 (line 2324) takes `(cells, *, well_timepoints, fields, edge_margin_px)`. J13 also writes `error` on failed fields, where C10 (line 2439) says `reason`.
- **Order, L7 and L10:** L7's Apply and its tests call `apply_track_ops`, defined in L10. L10 lists L7 as a dependency. L5's *Discard* action also calls L10's `withdraw_track_ops`. §4 says no row uses a later row, and it puts L7 before L10.
- **`invalidate`:** L10 calls `review.data.track_store.invalidate` "(new)", but C3 (line 4140) already defines it.

**Whole-document checks**
- **(a) Order against "Depends on".** All 77 ids are in §4. P0 and U1 appear only in the intro paragraph, as done. Dependency violations:
  - J5 depends on J10 but comes first.
  - J10 depends on K1 but comes first.
  - K2 depends on L1 and L2 (the gap test) but sits in phase 2.
  - D6 depends on E1 but comes first.
  - L7 depends on L10 (see above).
- **(b) Specs.** Every id has a §9 spec except P0. P0 is done and described only in §3. C7 does have a spec; its bold heading contains backticks.
- **(c) Counts.** The `## Counts` line (77 rows, 75 todo, 2 done) matches the table. The rule-2 regex also returns 77.

**Implementable as written:** L1 (domain and persistence, once blocker 1 is fixed), L4, L9, the pure parts of L7 and L8 (`compare`, `to_ops`, `summary`), U1, G2, G3, P1.

**Not implementable as written:** L2, L3, L5, L6, L10, G1, and the notice and Apply parts of L7 and L8.

**Overall:** A competent implementer could build most of §9.9–§9.10 from this text alone, because the specs are exact in sentences, signatures and worked examples. L2, L3, L5, L6 and L10 would stall on the fov token form, the `WellTracks` and edit-report shape, the drifting J13 fixture, and the RoundTrip seam. I read only the other §9 sections for names, and I ran no tests.
