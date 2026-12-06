# Gaps report, "Environment, tables, files, key, tracking step (§9.2–9.4)": one line per point

Checked against the tree at 771d646. "Closed (row)" means the rewritten
row in `s92_94.md` pins it. File:line is where the claim was checked.

## Cross-section contradictions
1. Gaps from `available_timepoints` (§5.2, §5.4) vs the archive (B4, §9.1) — closed (B4, decision 1; §5.2 and §9.1 corrected in `s92_94_sec5.md` items 5, 14). §5.4 has no such sentence (grep: only tracker §5.2 step 2 names `available_timepoints`).
2. B4's reason "written after the wells" is false — confirmed (`process_microscopy.py:2687` calls `write_pipeline_info` before the image work; body at 2521–2584); closed (B4 gives the true reason: the file describes the input folder handed to the run, one batch in a batched run).
3. `_labels` union misses a timepoint that failed in every field — closed (B4 `well_timepoints` takes the union with the nuclear images of the input archive, decision 1; test `test_a_timepoint_that_failed_in_every_field_is_still_a_gap`).
4. `step_px` listed as derived by `derive_track_columns` but written by `add_positions` — closed (C7 derives it, C9 no longer writes it; decision 4).
5. Review needs `step_px` after a correction without raw centroids — closed (C7 computes it from the stored corrected positions alone).
6. A5 marker keys vs A3's requirement of Trackastra and Torch versions — closed (A5 `write_selftest_marker` keys; A3 reads `versions`).
7. Weights folder: root vs model folder as `download_dir` — closed (A4 "One layout rule": `download_dir` is always the root; the sub-folder's name is marked to confirm in A1).
8. `weight` on edges vs on nodes; return "a graph" vs a pair — closed (B3 `graph_to_edges`: edge attribute, else later node's, else NaN, marked to confirm in A1; `link_stack` takes the first element of the pair, as §3 measured).
9. Nodes `(timepoint_index, nucleus_id)` vs `time`/`label` — closed (B5 "Edges" paragraph and B3: the edge table is where one becomes the other; B7 maps frame index to token).
10. `test_manifest_includes_all_pipeline_and_util_files` fails when `pipeline/track_tables.py` exists — confirmed (`tests/test_remote_manifest.py:62`); closed (B6, C7, decision 20; §4 corrected, sec5 item 1).
11. C2's `DECISION_SITES` entry for a caller that does not exist — confirmed (`tests/test_reuse_is_keyed_completely.py:511`, the `stale` check); closed (C2 registers the primitive and contract only, B8 the site).
12. C11 in no phase of §4 — closed (C11 "Depends on: D1"; sec5 item 2).
13. A5 depends on B3, A4/A5 on `pipeline/tracking.py` — closed (Depends-on lines of A4, A5; sec5 item 2 orders phase 4).

## A2
14. Comment must name `motile[gurobi]` while the test forbids `gurobi` — closed (A2: the test strips comments with the `_requirements()` helper of `tests/test_bootstrap_cellpose_env.py:19`).
15. One `pip install -r`: a failed Trackastra pin sets `.pip_cellpose_failed` and Cellpose falls back — confirmed (`services/remote_bootstrap.py:1070–1073`, `services/remote_conda.py:224,243`); closed (A2/A3: separate file, step and `pip_tracking` markers, decision 13; test asserts `aw_cellpose_env_ready` still passes).

## A3
16. How versions are read with stub modules — closed (A3: `importlib.metadata.version`, as `_OFF_PIN_PY` at `services/remote_bootstrap.py:615`; the test fixture writes `*.dist-info/METADATA` into the stubs folder).
17. Whether the helper applies the `pip_cellpose` markers and `PIPELINE_IMPORTS` — closed (A3: it calls `aw_cellpose_env_ready` first, then the `pip_tracking` markers and `TRACKING_IMPORTS`).
18. Marker JSON keys unnamed — closed (A5).
19. Both named test files are in the remote lane — confirmed (`tests/_lanes.py`, `REMOTE_FILES` entries for `test_bootstrap_cellpose_env.py` and `test_remote_env_readiness.py`); closed (§9.2 intro: the new files join `REMOTE_FILES`).
20. Roster names correct — confirmed (`services/remote_bootstrap.py:592,608`; `services/remote_conda.py:171,210`); nothing to close.

## A4
21. Bootstrap step has no name, working directory, activation or failure behaviour — closed (A3 `install_tracking_deps`, A4 `tracking_prepare_script` / `prepare_tracking`: `conda activate allwell-cellpose`, `cd "$HOME/allwell"`, non-fatal with a stated sentence).
22. Weights hash undefined — closed (A4 `weights_hash`).
23. `TrackingUnavailable` has no home — closed (A4: `pipeline/tracking.py`).
24. `ALLWELL_TRACK_WEIGHTS` vs `~` precedence — closed (A4 `weights_root`).
25. Bootstrap test lists steps by function name — confirmed (`tests/test_bootstrap_cellpose_env.py:138–148`); closed (A3: both new names join that test's stub loop and expected list).

## A5
26. `link_stack` has no `device` — closed (B3 signature, A5 `self_test(device="cpu")`).
27. Marker writer's name and signature — closed (A5 `write_selftest_marker`).
28. Self-test depends on A4 — closed (A5 Depends on).

## A1, A6
29. Implementable; A6 paragraph exists — not re-verified line by line; A1 now also carries the "to confirm in A1" list, A6 gains a Depends on. Closed.

## C7
30. "fov order" undefined — closed (C7: ascending string, decision 5; test uses fields "10" and "9").
31. Exception for a missing predecessor — closed (`TrackFormatError`, decision 5).
32. Output dtypes, row order, a root's `root_track_id` — closed (§9.3 "What every row here shares"; C7).
33. Field's first and last for `spans_movie` — closed (C7 `field_timepoints` argument; rows when absent).
34. 10 s timing test flaky — closed (bound 30 s, stated as a tripwire for a quadratic loop).

## C9
35. Type of `cells`/centroids — closed (C9: a DataFrame, merged).
36. Cumulative vs per-frame drift in the test — closed (C9 `test_drift_is_cumulative_not_per_frame`; B2).

## H1/H2/H3/C8
37. `track_table` lacks `well_timepoints` / timepoint index — closed (signature takes `well_timepoints`; MSD too).
38. `left_field` needs the drift removed with no drift argument — closed (`fields` argument is the record's `fields`, which holds `drift` and `shape_px`; decision 4).
39. Format of `gaps_by_fov` — closed (replaced by `fields[fov]["gaps"]`, a list of tokens, defined in C10 and B4).
40. Shape order and the edge test — closed (H1: `[rows, cols]`, strict comparisons, pixel centres 0 to rows − 1; four boundary cases).
41. Cycle-count function unnamed — closed (`cycle_counts`).
42. C8 appears in two rows — declined: the id is one row in §6; the table's contents are specified with H1–H3 and its file with C1/C10, and both paragraphs keep the id so neither half loses its specification.

## C1/C10
43. Per-column dtypes — closed (§9.3 dtype tables).
44. JSON key names — closed (C10 tables).
45. Old record beside new CSVs when a re-track's record write fails — closed (`write_well_tracks` step 1 removes the old record first; test).
46. Who adds `format_version` and `columns` — closed (`build_record`).
47. Home of `TrackFormatTooNew`, `TrackFormatError` — closed (`pipeline/track_tables.py`).

## C2
48. "The helper `find_image_groups_in_zip` uses" does not parse fov or timepoint — confirmed (`process_microscopy.py:1368–1431`); closed (C2: `fov_tp_from_name`, `pipeline/incremental_keys.py:54`, decision 2).
49. No `sep` on `field_digests` / `frame_checksum` — closed (both take `schema` and `sep`).
50. `"0"` vs `""` conventions — confirmed (`pipeline/auto_threshold.py:158–183` vs `incremental_keys.py:54–76`); closed (C2: empty string, as the CSV; `_SchemaReader.group_key` not used). Added: the `_labels` suffix is removed before parsing, which neither helper does for a non-underscore separator.
51. Digest joiner — closed (decision 3; `"\n"`).
52. `provenance` key set; interval, `tile_max_cells`, `edge_margin_px` not discussed — closed (C10 keys; C2 keys on `tile_max_cells`, and states why the interval, the margin and the id base are not keys).
53. `field_is_current` on `failed`/`skipped` — closed (never current; retried).

## C11
54. "returns it in `data`" — confirmed wrong (`review/domain/viewer_state.py:107–157` builds a whitelist); closed (C11 adds the `tracking` entry beside `nanowell`).
55. Survival across a rewrite — confirmed (`pipeline/sidecar.py:40,151–174` preserves only `USER_SIDE_BLOCKS`); closed (`carry_tracking_block`, decision 16). Added: a `*_BLOCK` constant under `pipeline/` must join `_UNMERGEABLE_BLOCKS` (`tests/test_sidecar_blocks_are_merge_rostered.py`).
56. Values depend on D1's flags — closed (C11 Depends on D1).

## F2
57. `check_ids_fit` has no `fov`; home of `TrackingRefused` — closed (keyword `fov`; `pipeline/track_tables.py`).

## B1
58. `find_image_groups_in_zip` needs `fluor_tokens`, `sep`, `dest_dir` — confirmed (`process_microscopy.py:1368–1375`); closed by not using it: the raw frame is found from the label member's own name (`pipeline/output_images.py:133–155`), so no channel list is needed and a group the pipeline skipped cannot appear.
59. Import direction (root `process_microscopy.py`) — closed (B1: not imported; `_is_nuclear_filename` and `_grouping_channel_idx`, `process_microscopy.py:1294–1307`, move to `util/schema.py`).
60. Skip mechanism — closed (`FieldSkipped` exception, messages listed).
61. "Node's memory" vs fixed 8 GB — closed (`stack_limit_bytes`: the smaller of the setting and half of `pipeline.nanowell_parallel.memory_available()`, `nanowell_parallel.py:195`).
62. `images` dtype — closed (frames' own dtype, else `float32`; what Trackastra accepts is to confirm in A1).

## B4
63. `well_timepoints` has no `sep` — closed (signature).
64. Index base — closed (zero, decision 1; sec5 item 14).

## B2
65. Sign and "recovered exactly" — closed (B2: literal expected arrays; decision 4). Measured here: `phase_cross_correlation` needs `normalization=None` on jittered masks.
66. Constant-offset test cannot pass an image to `estimate_drift` — closed (the function takes no image; the offset test is on `correct_stacks`).
67. All-empty frame — closed (carries the previous shift, listed in `drift_not_estimated`).
68. Cells shifted off the edge — closed (zero fill, counted in `n_cells_shifted_out`, the cell keeps its row).

## B5
69. `stitch` needs centroids and tile bounds; `TilePlan` undefined — closed (signature and dataclass).
70. Growth sequence, core vs window counts, stop — closed (`plan_tiles`).
71. Cells cut by a window — closed (`tile_labels`).

## B3/B7
72. Ambiguous through weight and node key — closed (see 8, 9).

## B8
73. Trackastra version with the package absent — closed (`linker_versions` returns `""`).
74. Re-deriving whole-well ids after carrying fields — closed (`track_well` step 4; test).
75. `--schema`/`--sep` spellings; `--fluor_tokens` missing — closed (`--filename_schema`, `--filename_sep`, `--nuclear_token`; no fluor tokens needed, see 58).

## B6
76. Wrong on timing — closed (see 10).

## Could not verify (stated as such in the text)
- Everything about Trackastra beyond §3: the model folder's name under `download_dir`, edge scores, `time` as frame index, accepted image dtype, a two-frame stack, `geff`'s import name.
- That pip accepts the Cellpose requirements file, with its environment-marker line, as a constraints file through `-c` inside a requirements file.
- The bootstrap steps against a real host (working directory, activation, shared home on compute nodes).
