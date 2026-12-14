# N7 round 2 (Opus REJECT of zstack/n7 58772a96f)

Work on `zstack/n7`, starting from 58772a96f. First merge the current `origin/zstack/pr-next`. Push `origin zstack/n7` after each commit.
`ALLWELL_TEST_WORKERS=1` throughout; never run a whole lane.

Correction to the premise: M8 measured **32 crops** (583.8 s at 11 planes), not a well. On M8's geometry the run measures about 167–178 nanowells per well, which is ~0.85–0.9 h per well, or ~82–87 h for 96 wells. The branch says 161.5 h, about 2× over.

1. **(High) Delete the tile-thread GPU cap** (`pipeline/nanowell_run.py:2165-2168`, `volume_gpu_cap` and its run-log sentence).
   - Tile threads segment through `serialised(segment)` (`_SEGMENTER_LOCK`), and in 3-D `segment_many` loops one crop at a time, so the GPU never holds more than one crop per worker.
   - The branch also skipped the host-memory fit: with 20 GB of GPU free, it raised threads from 1 to 4.
   - GPU memory is bounded at the wells-in-parallel level (`fit_volume_workers` → `parallelism.gpu_worker_cap`), which already exists.
   - Add a test: with a GPU read and a host fit of 1, the thread count stays 1. Use `images` that make the host fit run.
2. **(High) Count crops with the run's own rule.**
   - Delete `nanowells_per_tile` and the tiles × crops-per-tile product.
   - Use `analyze/nanowell_preflight.seam_site_estimate(plan, format, margin, opts=)`, which asks `pipeline.tile_grid.ownership_report`, the run's code. A volume run does not measure seam sites (`SEAM_NOT_MEASURED_NOTE`), so the run measures `total − seams` per placed (well, timepoint) plan.
   - If the cost function lives in `pipeline/` and `seam_site_estimate` lives in `analyze/`, do not import upward. Pass the count in, or move the estimator's pipeline-side half down to `pipeline/` so both call it. Decide by CLAUDE.md §3 and say why.
   - Cache it by tile layout (about 20 ms each, and it runs on the interface thread).
   - The sentence says "up to", because the array may be smaller than the tiles.
3. **(Medium) Segment scope "tile".** Under `--nanowell_segment_scope tile` the run segments each whole tile in 3-D and takes no crops. Cost the whole tile (`cellpose_3d_tiles` on the tile, with the field GPU figure), and word the sentence without crops.
4. **(Medium) GPU figure.**
   - Add an M8 crop constant beside `VOLUME_GPU_PEAK_BYTES`, with its provenance in the comment: 1.5 GB measured for one 160×160×11 crop on an L4, times M2's ×1.3 allocator factor.
   - Crops use it, and so does `fit_volume_workers` (`process_microscopy.py:2692`, V1's code) when the run is a nanowell volume run with crop scope. That keeps the form and the run on one number. Add a test that a nanowell crop-scope run caps wells on the crop figure, not the 4.5 GB field figure.
   - The sentence says "of GPU memory at a time", not "per batch of 32". Fix the README line ("one batch of crops holds") to match.
5. **(Medium) Drop the host-memory clause.** It applied one crop's Cellpose overhead as if it were the worker's memory; M8 recorded no host memory.
6. **(Low) Keep "over N timepoints"** (the run segments every timepoint). List it for the user's approval.
7. **(Low) Name the GPU** with `MEASURED_ON_GPU`, as V10's sentence does, and say it is segmentation time on one GPU.
8. **(Low) Duplication:**
   - Make one function in `pipeline/` (for example `zstack_volume`) that builds the volume args namespace. Both `z_cost._range_args` and `volume_cost_report`'s inline plan fields, and the cost, call it.
   - Derive `crop_side_px` from `nanowell_measure.crop_window`, or place it beside it with the same formula; today's is 1–2 px short.
   - Move `plate_pitch_diameter` beside `PLATE_FORMATS` / `NanowellSettings.pitch_um` (`nanowell_run.py:188`). Make `nanowell_task.py:92` and `analyze/nanowell_preflight` call it.
   - Drop `measured_page_count` if `_stack_warnings` already has the depth.
9. **(Low) One byte formatter:** `_gib` in `nanowell_run.py:2202` prints GiB as "GB". Use the shared formatter `z_cost` uses, or remove the line together with item 1.
10. **(Low) `_duration` says "about 1 seconds"** below 1.5 s. Make the unit singular when the number is 1, in the shared helper, with a test.
11. **Test independence.** `test_the_preflight_states_time_and_gpu_memory` computes its expectation with `nanowell_volume_cost` itself. Pin it instead to an expected crop count computed independently from the run's ownership rule (`ownership_report` on the fixture's layout), and to M8's per-tile seconds.

The sentence to fill in your report, for M8's geometry (96 wells, 30 tiles, 11 planes, 10% overlap), with one and with three timepoints:
"About <duration> for up to <crops> nanowells in <W> wells[ over <T> timepoints] (<tiles> tiles × <planes> planes), segmentation on one <GPU>, and about <gpu> of GPU memory at a time."
List every new or changed user-visible sentence verbatim. Report the sha, each mutation's failure message verbatim, test counts for the files you touched plus the guard family as a set, and ruff.
