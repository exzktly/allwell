### 10.8 Section V

Read against HEAD `3ea9067` (branch `claude/kind-hypatia-zqnzam`). Every row from V1 to V11, with V1b, V1c and V1d,
is `open`; all fourteen are specified below (V12–V14 are done and are not repeated). Line numbers are as of that
commit. Section V is stage 2 (§5): it starts only once stage 1 is complete, so every spec here assumes that S1–S4,
H1–H8, I1–I12, P1–P11 and the stage-1 R and T rows have landed, and uses their names as §10.1, `spec_P.md` and
`spec_I.md` rule them: `ZSpec`, `read_stack`, `read_plane`, `write_stack(..., plane_indices=)`,
`read_plane_indices`, `pipeline/zstack_record.py` (`z_block_for_run`, `merge_z_block`, `read_z_block`),
`z_options_from_args`, the constants `Z_VOLUME_NOT_BUILT` and `Z_NOT_YET_WITH`, `util.acquisition_record.dataset_z`,
`load_2d_reduced` / `ReducedFrame`, the form state `z_handling`, `z_plane`, `z_range`, `z_step_every`, `z_stacks`,
the `ZStackSection` mixin and the spec ids `analyze_z_*`. Where a spec below needs a name those files do not rule,
it is listed at the end.

Common to every row: tests run through `scripts/test.sh` only, with `ALLWELL_TEST_WORKERS=1` because several
workers share the container (§10.0), and the guard family of CLAUDE.md §2 runs as a set before the row is handed
back:

`ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_optional_returns_declared.py tests/test_no_unbound_names.py
tests/test_no_silent_except.py tests/test_safe_helpers_used_right.py tests/test_architecture_contracts.py
tests/test_layering.py tests/test_guardrails.py tests/test_complexity_ratchet.py tests/test_monolith_budgets.py
tests/test_stale_app_attrs.py tests/test_doc_version_sync.py tests/test_ctx_app_burndown.py` and `ruff check .`

Each spec's **Run** line names only what it adds to that. Every row that adds a pipeline module also runs
`tests/test_remote_manifest.py` and `tests/test_remote_runner.py` (the module must join
`services/remote_manifest.py::_REQUIRED_REMOTE_FILES`, line 45), and every row that adds a keyed option runs
`tests/test_reuse_is_keyed_on_the_settings.py` (each parser destination must sit in `KEYED_ON` or `NOT_KEYED_ON`).

Order of landing. V1b first (it builds the volume path every other row extends). Then V1c, V1d and V2, one at a
time, because each edits `pipeline/zstack_volume.py`'s dispatch; V3 and V4 may run beside any one of them (they
touch different files). V1 lands when M2's measurement is recorded. V10 lands after V1b, V1c, V1d, V2, V3 and V4
(it offers what they build). V11, V5, V6, V7, V8 and V9 follow V3/V4 and may run in parallel with each other,
except that V8 and V9 both edit `review/domain/metric_registry.py`-adjacent pickers and should be serialised.

**The monolith budget decides V1b's first step.** `process_microscopy.py` is 3,004 lines against
`PROCESS_MICROSCOPY_BUDGET = 3005` (`tests/test_monolith_budgets.py`). Every V row that touches it must remove at
least as many lines as it adds; the ratchet is never raised. V1b therefore begins by extracting two cohesive
pieces that section V then extends: `_segment_classical` (`process_microscopy.py:701–772`) to a new
`pipeline/classical_segment.py`, and `SMFISH_LOG_KERNEL` with `apply_smfish_log` (about 560–572) to a new
`pipeline/smfish_filter.py`. `tests/test_process_microscopy_facade.py` forbids re-exports, so every test that
imports either name from `process_microscopy` (at least `tests/test_labelfree_phase.py`; find the rest with
`grep -rn "_segment_classical\|apply_smfish_log\|SMFISH_LOG_KERNEL" tests/`) is changed to import from the owner.

#### V1b — Plane linking and the shared whole-volume path

Must land first: **S1–S4**, **P1**, **P2**, **P3** (the `z` block writer this row extends), **I-rows that record
`z_step_um`** (`dataset_z` reads it). No V row lands before this one.

**Reproduce first.**

1. `pipeline/zstack_link.py` does not exist; `python -c "import pipeline.zstack_link"` raises
   `ModuleNotFoundError`. There is no volume path anywhere in the pipeline: `process_image_group`
   (`process_microscopy.py:1151–1286`) runs load → correct → segment → write → quantify on 2-D arrays only, and
   after P1 a `--z_handling volume` run is refused with `Z_VOLUME_NOT_BUILT` by `z_options_from_args`.
2. Every downstream stage assumes 2-D. Check each with a two-line script on a `(3, 64, 64)` label array before
   changing anything, so the row knows what it must route around rather than through:
   - `pipeline/shape_features.py::labels_touching_border` returns an empty set for `ndim != 2` (line ~183): a
     3-D label image silently reports no border cells.
   - `skimage.measure.regionprops_table` on 3-D labels (scikit-image 0.24.0 in the test venv) computes `area`,
     `centroid`, `solidity`, `extent`, `major_axis_length`, but **raises `NotImplementedError` for `perimeter`,
     `eccentricity` and `orientation`**. `compute_shape_features` (`process_microscopy.py:575`) always asks for
     `perimeter` (circularity is in `ALWAYS_ON_KEYS`), so any 3-D label reaching it fails the field. This was
     measured for this spec, not inferred.
   - `pipeline/field_quality.py::edge_focus` (160) uses a 2-D signed `distance_transform_edt` with
     `EDGE_REACH_PX = 8.0` (151) — no anisotropy.
   - `pipeline/io.py::save_overlay` (1504) draws 2-D boundaries on a 2-D grey image.
   - `pipeline/stardist.py::nucleus_seed_markers` (485) reshapes centres to `(-1, 2)`.
   So V1b cannot hand a 3-D label image to the existing quantifier: it would either raise or, worse, write a
   border column that reads "touches nothing". This is why this row writes intensity columns only and leaves the
   shape, border, region and focus columns to V3 (see *Change* 6, and the contradictions list: the tracker's V1b
   implies a complete per-cell row).
3. `process_microscopy.py` is at its budget (3,004 / 3,005). Confirm with `wc -l process_microscopy.py` before
   starting; the extraction in the section's preamble is this row's first commit.

**Change.**

1. **Extraction (first commit, behaviour unchanged).** Move `_segment_classical` to
   `pipeline/classical_segment.py` as `segment_classical` and `SMFISH_LOG_KERNEL` / `apply_smfish_log` to
   `pipeline/smfish_filter.py`; `_segment_image_group` and `_correct_image_group` import them from there. Update
   `tests/test_labelfree_phase.py`'s import. Both modules join `services/remote_manifest.py`. The commit message
   says it is a pure move and the facade and monolith tests are its evidence.
2. **`pipeline/zstack_link.py::link_planes(plane_labels, *, min_iou=0.5) -> np.ndarray`** (§10.1's signature).
   *plane_labels* is a sequence of 2-D integer label images, one per **measured** plane (after `--z_range_index`
   and `--z_step_every`), each labelled independently. The rule, stated in the module docstring with the three
   failure shapes:
   - Only **adjacent measured planes** are compared (plane k with plane k+1 of the sequence). No gap is bridged:
     an object absent from one plane and present again two planes on is two objects.
   - IoU is computed for every overlapping pair from one `np.bincount` over the paired label values (no per-object
     loop); a pair below *min_iou* is never linked.
   - Pairs are linked **greedily one-to-one by descending IoU**; ties are broken by the lower id already assigned
     on plane k, then by the lower label on plane k+1, so the result does not depend on dictionary order.
   - An unmatched label on plane k+1 starts a new object. An unmatched object on plane k ends.
   - Output: a `(Z, Y, X)` `int32` array in which ids run 1..N in order of first appearance (plane, then label
     order on that plane); 0 stays background. An empty sequence raises
     `ValueError("link_planes needs at least one plane")`; a sequence of all-zero planes returns zeros.
   - Known failure shapes, written in the docstring because E7 measures them: **split** (one cell that touches
     two on the next plane keeps one, the other starts a new object), **merge** (two that touch one: the larger
     IoU wins, the other ends), **pole dropout** (a nucleus's top plane is small, its IoU with the plane below
     falls under 0.5 and it becomes a separate one-plane object). §8a Q32/Q33's choice of 3-D as the default
     rests on these.
3. **New `pipeline/zstack_volume.py`** — the one place a volume run is planned, loaded, corrected, segmented
   and handed to quantification. Qt-free; joins the remote manifest. It holds:
   - `VolumeScale(z_um: float | None, y_um: float | None, x_um: float | None)` (frozen dataclass) with
     `anisotropy -> float | None` = `z_um / x_um` when both are known, else `None`. `z_um` is the **effective**
     spacing between measured planes: the recorded `z_step_um` (spacing between adjacent *stored* planes, as
     `spec_I.md` rules it) × `ZSpec.step_every`. This multiplication is the whole reason the field exists; a test
     pins it.
   - `DEFAULT_VOLUME_METHOD = {"classical_threshold": "linked", "stardist_seeded_watershed_cell": "linked"}` (the method names of `pipeline/cli_args.py:99–100`) and
     `BUILT_3D: frozenset = frozenset()` at this row. V1c and V1d each add their engine to `BUILT_3D` and flip its
     default to `"3d"`; Cellpose is `"3d"` by definition and StarDist `"linked"` by definition (§10.1), so neither
     appears in the dict.
   - `VolumePlan(volume_method: str, smfish_filter_z: str | None, scale: VolumeScale, fallbacks: tuple[dict, ...])`
     and `plan_volume(args, record) -> VolumePlan`, built **once in `main`**, never per field. It reads the Z
     step and pixel size through `util.acquisition_record.dataset_z(record)` and the first timepoint's
     `pixel_size_um` (`util/acquisition_record.py`, `new_timepoint`); it resolves `--z_volume_method` (absent →
     the engine's default) and, when a 3-D option is asked for but `scale.anisotropy is None`, falls back to
     `linked` and appends `{"option": "volume_method", "asked": "3d", "used": "linked", "reason": "no Z step"}`
     (§10.1's shape; reason `no pixel size` when it is the XY size that is missing — see contradictions).
     A `3d` asked for an engine not in `BUILT_3D` is refused by `z_options_from_args` with a sentence, not
     silently downgraded.
   - `load_volume(nuclear_path, fluor_paths, fluor_tokens, open_image, z_spec) -> (nir_stack, fluor_stacks,
     acquisition, ceilings)`: `read_stack` per channel, keeps `z_spec.planes(depth)`, refuses a channel whose
     depth differs from the nuclear channel's with `ValueError` naming the member and both depths (ragged stacks
     are a §7 "named failure", not a crop), and computes the saturation ceiling per plane and records the
     **largest** per-plane saturated fraction in the acquisition record (one bright plane must not be averaged
     away).
   - `correct_volume(...)`: calls the injected 2-D corrector (`process_microscopy._correct_image_group`, passed in
     as a callable so `pipeline/` never imports the orchestrator) **once per plane** with the same arguments as a
     2-D run, and stacks the results. smFISH filtering is skipped inside the per-plane call and done afterwards by
     V2; at this row the per-plane LoG of today runs unchanged, which is the `per_plane` behaviour.
   - `segment_volume(...)`: dispatch on engine and `plan.volume_method`. At this row every engine takes the
     `linked` path: segment each plane with the existing 2-D segmenter (injected the same way) and call
     `link_planes`. Cellpose is refused upstream by `Z_VOLUME_NOT_BUILT` narrowed to Cellpose (see 5).
   - `process_volume_group(...) -> (records, quality)`: the volume counterpart of `process_image_group`, called
     from it at the top when `z_spec is not None and z_spec.handling == "volume"`. That call is the only line
     this row adds to `process_image_group`; everything else lives in the new modules so the budget holds.
4. **New `pipeline/zstack_quantify.py::quantify_volume(labels, fluor_stacks, fluor_tokens, ...)`**: the same
   per-channel `ndi.sum/mean/maximum/minimum/standard_deviation` over 3-D labels that `_quantify_image_group`
   (1050) runs over 2-D ones, so `<token>_total_intensity` and friends are computed over every voxel of the cell.
   It emits `well`, `fov`, `timepoint`, `nucleus_id` and the intensity columns, and **no** shape, region, border
   or focus column: those are V3's. Its docstring says so and names V3.
5. **Flags and keys.**
   - `pipeline/cli_args.py`, in P1's `Z stack` group: `--z_volume_method {3d,linked}` (default `None` = the
     engine's default), `--z_step_um FLOAT` and `--pixel_size_um FLOAT` (both default `None`). The last two are
     how a run states the scale it used, so the digest sees it: `main` fills them from the record when absent
     (through `plan_volume`) **before** `settings_key` is computed (2904). A value given on the command line
     wins: it is what the form's *Z step (µm)* row sends (§6.12: placeholder `from the acquisition record`,
     and entering one enables the 3-D options, §8a Q36). When it differs from the record by more than 1 % the
     run log says `Z step 0.5 µm entered; the acquisition record says 0.4 µm.` and the `z` block records the
     value used. `--z_volume_method`, `--z_step_um` and `--pixel_size_um` without `--z_handling volume` are
     refused.
   - `util/settings_digest.py`: the three join `KEYED_ON` with their reasons (the method changes every label; the
     two scales change every 3-D distance and every volume). `_digest` skips `None`, so a 2-D run's digest is
     unchanged — pin it.
   - `z_options_from_args`: `Z_VOLUME_NOT_BUILT` is now raised only for Cellpose methods
     (`process_microscopy._CELLPOSE_METHODS`, line 123); V1 deletes the constant.
   - `pipeline/zstack_record.py::z_block_for_run` (P3) gains the values: `volume_method`, `smfish_filter_z`
     (`"per_plane"` at this row), `fallbacks` (the plan's list), and a new key `pixel_size_um` beside `z_step_um`
     (named at the end of this file).
6. **Workers sized by memory.** `pipeline/parallelism.py::plan_parallelism` (187) sizes by CPU only. Add a cap
   for volume runs: `volume_worker_cap(bytes_per_group, available=None) -> int`, using
   `pipeline/nanowell_parallel.py::memory_available` (196) for *available* and a peak factor measured by this row
   (peak RSS of one `process_volume_group` call divided by the bytes of its input stacks, measured with
   `tracemalloc` plus `resource.getrusage` on a synthetic 11-plane, 4-channel, 1024² group; the factor and its
   method are written beside the constant). `main` logs the reduction in §6.13's words:
   `Wells in parallel reduced from 8 to 3 to fit memory.` When `memory_available` returns `None` the plan is
   unchanged and a log line says memory could not be read.
7. **Outputs.** V1b calls the existing `_write_processed_images` only with what it can already write honestly:
   it does **not** write `_labels` / `_tophat` / overlay for a volume group until V4 (a 2-D writer given a 3-D
   array would either write a multi-page file without plane indices or fail in `save_overlay`). The run log says
   `Whole-volume images are not written yet.` once per run, and the `z` block records `"outputs": "none"` —
   removed by V4. Without labels on disk Review cannot open the dataset's masks; that is deliberate and short-lived,
   and the PR body says it.

**Tests.** New `tests/test_zstack_link.py`:
- `test_one_cell_through_three_planes_is_one_object` (a disc on planes 0–2 → one id on all three);
- `test_iou_below_threshold_starts_a_new_object` (two discs offset so IoU is 0.45 and 0.55: assert one is
  linked and the other is not, with the IoU computed in the test from the masks, not restated);
- `test_greedy_one_to_one_takes_the_larger_iou_on_a_merge` and `..._on_a_split` (assert which plane-k id the
  survivor carries, by value);
- `test_ties_break_by_lower_id_then_lower_label` (build the tie exactly; shuffle input label numbering and assert
  the same output);
- `test_no_gap_bridging` (cell on planes 0 and 2, empty plane 1 → two ids);
- `test_ids_run_from_one_by_first_appearance` and `test_output_is_int32_zyx`.

New `tests/test_zstack_volume.py`:
- `test_effective_z_step_multiplies_the_run_stride` (record `z_step_um=0.5`, `--z_step_every 2` → `scale.z_um == 1.0`);
- `test_missing_z_step_falls_back_and_records_it` (assert the exact fallback dict);
- `test_asking_3d_of_an_engine_without_it_is_refused` (sentence);
- `test_ragged_channel_stack_is_refused_naming_the_member`;
- `test_volume_group_runs_load_correct_segment_link_quantify_through_process_image_group` — the caller's
  sequence (§7.7 #1): a synthetic zip well with an 11-page nuclear and one fluor member, `process_image_group`
  called as `process_well_zip_task` calls it with `z_spec=ZSpec("volume", …)`, assert one row per 3-D cell and a
  `<token>_total_intensity` equal to the sum over the cell's voxels computed in the test;
- `test_volume_rows_carry_no_shape_or_border_columns_yet` (removed by V3, which replaces it);
- `test_two_d_digest_is_unchanged_by_the_new_keys`;
- `test_an_entered_z_step_wins_over_the_record_and_is_logged` (assert the value used in the `z` block and the log sentence);
- `test_volume_worker_cap_divides_available_memory` (inject *available*; assert the integer);
- `test_main_logs_the_worker_reduction_sentence` (inject a small *available* through the seam; assert the
  sentence verbatim).

**Wrong implementation.** (a) Linking by "largest overlap" without one-to-one: a merge assigns both plane-k cells
to one object, and every count test on separate cells still passes because no fixture has a merge — the merge
test's assertion on *which* id survives is what fails. (b) `scale.z_um = z_step_um` ignoring the stride: every
test with `step_every=1` passes; the stride test is the only one that can see it. (c) Quantifying the max
projection of the labels instead of the 3-D labels: per-cell totals agree whenever the fixture's cells are one
plane deep, so the caller-sequence test uses a cell three planes deep with different intensities per plane.

**Break it.** In a worktree of HEAD: (1) replace the greedy one-to-one with "each plane-k+1 label takes its best
plane-k partner" → `test_greedy_one_to_one_takes_the_larger_iou_on_a_merge` fails with an `AssertionError`
naming two objects sharing an id. (2) Drop `* step_every` → `test_effective_z_step_multiplies_the_run_stride`
fails. (3) Delete the `process_volume_group` call in `process_image_group` → the caller-sequence test fails
(volume groups would be read as page 0 or refused).

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_link.py tests/test_zstack_volume.py
tests/test_zstack_cli.py tests/test_labelfree_phase.py tests/test_process_microscopy_facade.py
tests/test_reuse_is_keyed_on_the_settings.py tests/test_remote_manifest.py tests/test_remote_runner.py`, then
`scripts/test.sh --remote` (it selects on its own; the manifest changed).

**Docs.** ARCHITECTURE.md: the pipeline section gains the volume path (`zstack_volume` → `zstack_link` →
`zstack_quantify`), the linking rule and its three failure shapes, the effective-spacing rule, the memory cap;
the module table lists `classical_segment.py` and `smfish_filter.py`. README_WellViewer.md: none yet (no form
control until V10); the PR body says so.

**Review.** Adversarial review of the diff focused on: the one-to-one tie rule, the stride multiplication, the
order of `plan_volume` against `settings_key` in `main` (the scale must be in the digest), and that the
extraction is byte-for-byte a move (`git diff --color-moved`).

**Files.** `pipeline/classical_segment.py` (new), `pipeline/smfish_filter.py` (new), `pipeline/zstack_link.py`
(new), `pipeline/zstack_volume.py` (new), `pipeline/zstack_quantify.py` (new), `process_microscopy.py`,
`pipeline/cli_args.py`, `pipeline/parallelism.py`, `pipeline/zstack_record.py`, `util/settings_digest.py`,
`services/remote_manifest.py`, `tests/test_labelfree_phase.py`, the two new test files.

#### V1c — The classical segmenter as one 3-D watershed (the default)

Must land first: **V1b** (the volume path, `classical_segment.py`, `BUILT_3D`), **S4**. Serialise with V1d, V2
and V1 (all edit `pipeline/zstack_volume.py`'s dispatch).

**Reproduce first.**

1. After V1b, `--z_handling volume --segmentation_method classical_threshold --z_volume_method 3d` is refused by
   `z_options_from_args` because `classical_threshold` is not in `BUILT_3D`; the volume runs through `linked`. Confirm the
   refusal sentence before changing anything.
2. `segment_classical` (moved by V1b from `process_microscopy.py:701–730`) is 2-D in three places: the marker
   loop unpacks `(y, x)` (721–723), `peak_local_max(min_distance=5)` is in pixels of an isotropic grid, and
   `ndi.distance_transform_edt(mask)` has no `sampling`. A `(Z, Y, X)` array fails at the unpack. Run it on a
   `(5, 64, 64)` array to see the exact error.
3. Measure, do not assume, the 3-D memory cost: peak of `distance_transform_edt` on a `float32` `(11, 2048, 2048)`
   mask (the EDT allocates a `float64` distance and, by default, an index array — `return_indices=False` must be
   passed explicitly) and of `watershed` on the same volume. Record both numbers in the module docstring with the
   method (`tracemalloc` peak, one run, the container named).

**Change.**

1. `pipeline/classical_segment.py::segment_classical_3d(volume, scale: VolumeScale) -> np.ndarray` (`int32`
   ZYX). Otsu on the whole volume (one threshold, so a dim plane is judged against the stack, not against
   itself); `distance_transform_edt(mask, sampling=(scale.z_um, scale.y_um, scale.x_um),
   return_indices=False)` so the distance is in µm; `peak_local_max(distance, footprint=…, labels=mask)` with an
   **ellipsoidal footprint** whose semi-axes are 5 pixels in XY and `max(1, round(5 · x_um / z_um))` planes in Z —
   the 2-D `min_distance=5` translated into the same physical reach — then markers from the returned `(z, y, x)`
   coordinates by fancy indexing (no loop), and `watershed(-distance, markers, mask=mask)`. The fallback when no
   peak is found is `skimage.measure.label(mask)` in 3-D, as the 2-D path falls back.
2. `pipeline/zstack_volume.py`: add `"classical_threshold"` to `BUILT_3D`, set `DEFAULT_VOLUME_METHOD["classical_threshold"] = "3d"`,
   dispatch `3d` to `segment_classical_3d`. The fallback without a Z step (V1b's `plan_volume`) now fires for the
   classical engine by default and records `{"option": "volume_method", "asked": "3d", "used": "linked",
   "reason": "no Z step"}`.
3. `pipeline/cli_args.py` help for `--z_volume_method` states the classical default; `util/settings_digest.py`
   needs no new key (V1b keyed `z_volume_method`). **But** a run that asked nothing under V1b recorded
   `z_volume_method=None` → resolved `linked`; under V1c the same argv resolves `3d`. `main` writes the
   *resolved* method into `args.z_volume_method` before the digest (V1b's canonicalisation), so the two runs get
   different digests and an incremental run refuses rather than merging two segmenters — pin that.
4. Memory: V1b's `volume_worker_cap` factor is re-measured for the 3-D watershed and stored per engine
   (`VOLUME_PEAK_FACTOR = {"linked": …, "classical_3d": …}`), each with its measurement written beside it.
5. E7: the row is scored when E7 lands (E7 depends on V1b and V4); the tracker's "scored with E7" is satisfied by
   E7's own row, not by this one — say so in the PR body.

**Tests.** New `tests/test_zstack_classical3d.py`:
- `test_two_touching_spheres_are_two_cells` (two balls of radius 8 px, centres 14 px apart, anisotropy 1: assert
  exactly ids `{1, 2}` and that each ball's voxels carry one id, by value);
- `test_anisotropy_changes_the_split` — the fixture where right and wrong differ (§7.8 rule 2): two ellipsoids
  that touch along Z, spaced so that with `z_um = 2 · x_um` they are two seeds and with `sampling` omitted
  (isotropic) the EDT peaks merge into one. Assert two cells with the scale and, in the same test, one cell with
  `VolumeScale(1, 1, 1)` — so deleting `sampling` flips it;
- `test_an_empty_volume_is_all_zero` and `test_a_single_blob_without_peaks_falls_back_to_connected_components`;
- `test_classical_default_is_3d_and_falls_back_without_a_z_step` (assert `plan.volume_method` and the exact
  fallback dict);
- `test_the_resolved_method_is_in_the_digest` (V1b-era argv and V1c-era argv → different digests).

**Wrong implementation.** Running the 2-D `segment_classical` on each plane and linking, while recording `3d`:
two spheres separated in XY pass the first test. The anisotropy test cannot pass that way, because linked 2-D
labels of two ellipsoids touching along Z are one object per plane overlap chain. Also: omitting
`sampling` — every isotropic fixture passes; only the anisotropy test sees it.

**Break it.** In a worktree of HEAD remove `sampling=` from the EDT → `test_anisotropy_changes_the_split` fails
with one cell where two are asserted. Set the default back to `linked` → the default test fails naming the value.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_classical3d.py tests/test_zstack_volume.py
tests/test_zstack_link.py tests/test_labelfree_phase.py`.

**Docs.** ARCHITECTURE.md: the volume path's engine table gains the classical 3-D watershed with its anisotropic
distance and footprint, and the memory figures. README_WellViewer.md: deferred to V10 (no control yet); the PR
body says so.

**Review.** Check the footprint's Z semi-axis rounding for `z_um < x_um` (finer Z than XY: the footprint grows
in Z, which is right) and that `return_indices=False` is passed.

**Files.** `pipeline/classical_segment.py`, `pipeline/zstack_volume.py`, `pipeline/cli_args.py`,
`tests/test_zstack_classical3d.py`, `tests/test_zstack_volume.py`. The tracker names `process_microscopy.py` and
`pipeline/zstack.py`; neither is needed once V1b has extracted the segmenter and built the volume module (see
contradictions).

#### V1d — The seeded watershed as one 3-D cytoplasm watershed from linked nuclei (the default)

Must land first: **V1b**, **S4**. Serialise with V1c, V2 and V1.

**Reproduce first.**

1. After V1b, the seeded engine under `volume` runs only `linked`: each plane through
   `pipeline/stardist.py::_segment_stardist_seeded_watershed_cell` (609–662), then `link_planes` over the
   *cytoplasm* labels — which is exactly what §8a Q33 says should not happen ("cytoplasm slices are never linked
   by overlap"): cytoplasm outlines of touching cells overlap much more from plane to plane than nuclei do, so
   linking them is where merges happen.
2. Three 2-D assumptions in the seeded path, each confirmed on a `(3, 64, 64)` input before changing it:
   `nucleus_seed_markers` reshapes centres to `(-1, 2)` (531) and indexes `markers[ys, xs]`; `cytoplasm_mask`
   thresholds per call, so per-plane calls give per-plane thresholds; `distance_transform_edt` has no sampling.
   `_isotropic_disk_tophat` (`pipeline/background.py:251`) is a 2-D disk and stays per plane by design (V2's
   corrections rule).
3. The seed-outside-mask warning (645–651) counts pixels of a 2-D marker image; it must count 3-D seeds.

**Change.**

1. `pipeline/stardist.py`:
   - `nucleus_seed_markers` generalised to any `ndim` by reshaping centres to `(-1, labels.ndim)` and indexing
     with `tuple(...)` of the rounded coordinates; its 2-D behaviour is byte-identical (the docstring's
     "the arithmetic is the same arithmetic" claim is re-proved by the existing 2-D tests plus one that compares
     the new function's output with the old one's on a 2-D fixture, the old one copied into the test as an oracle).
     `seed_nucleus_labels` is already dimension-agnostic (a LUT).
   - New `segment_seeded_volume(nir_stack, cytoplasm_stack, tophat_radius_fluor, min_nucleus_area_px, scale)
     -> (labels, nuclear_points, cytoplasm_tophat, cytoplasm_binary_mask, seed_nuclei)`, every array ZYX: StarDist
     nuclei per plane (`_segment_stardist_nuclei`, 451) → `link_planes` → 3-D nuclei; `nucleus_seed_markers` on
     the 3-D nuclei, with `min_nucleus_area_px` compared with each nucleus's **largest single-plane area**, not its
     voxel count, so the number the user set keeps its 2-D meaning (a `_label_areas` variant over the per-plane
     labels before linking; see contradictions); `_isotropic_disk_tophat` per plane;
     **one** `cytoplasm_mask` threshold over the whole tophat stack; the seed-outside-mask count and warning as in
     2-D, worded with `voxel` seeds; `distance_transform_edt(mask, sampling=(z_um, y_um, x_um),
     return_indices=False)`; one `watershed(-distance, markers, mask=mask)`.
2. `pipeline/zstack_volume.py`: `"stardist_seeded_watershed_cell"` (`pipeline/cli_args.py:99`) joins `BUILT_3D`,
   default `3d`. `linked` for this engine stays what §8a Q33 rules — "plane linking of both": the seeded watershed
   per plane (V1b's generic path), its cytoplasm labels linked by `link_planes`. That is exactly the path whose
   merges the 3-D option exists to avoid, and the docstring says so. (Linking the *nuclei* and carrying each
   nucleus's id to its cytoplasm cell on every plane would avoid most of those merges in the linked option too;
   it is not what Q33 rules, so it is raised in the contradictions list as a question, not built.)
3. The seed-outside-mask count joins the field record as `seeds_outside_mask` (an integer, `None` for engines
   without seeds), so the shortfall is visible in the artifact and not only in the log (§7's design rule). The
   2-D path writes it too — it already computes the number.

**Tests.** New `tests/test_zstack_seeded3d.py` (StarDist stubbed: the test injects per-plane nucleus labels
through the same seam `tests/` already uses for `_segment_stardist_nuclei`; find it with
`grep -rn "_segment_stardist_nuclei" tests/`):
- `test_nucleus_seed_markers_is_unchanged_in_2d` (old implementation as oracle, byte-for-byte);
- `test_seed_markers_in_3d_sit_at_each_nucleus_voxel_centroid` (assert the coordinates, by value);
- `test_two_cells_touching_in_z_stay_two_with_3d_seeds` — the fixture where right and wrong differ: two cells
  whose nuclei are disjoint but whose cytoplasm, one cell's on plane k and the other's on plane k+1, overlaps by
  IoU 0.7 (so linking the cytoplasm merges them). Assert two ids under `3d`, and — in the same test, as the
  documented reason for the default — one merged id under `linked`;
- `test_one_threshold_over_the_stack` (a dim plane whose own Otsu would keep pixels the stack's threshold drops);
- `test_seeds_outside_the_mask_are_counted_in_the_field_record`;
- `test_seeded_default_is_3d_and_falls_back_without_a_z_step`.

**Wrong implementation.** Running the `linked` path and recording `3d`: every fixture whose cells are separated
in XY passes. Only the overlapping-cytoplasm fixture can see it, because there the two options give different
counts. Also: a
per-plane threshold — passes on uniform-brightness stacks; the dim-plane test sees it.

**Break it.** In a worktree of HEAD, dispatch `3d` to the linked path → the touching-in-Z test fails with one id
where two are asserted. Drop `.reshape(-1, labels.ndim)` back to `(-1, 2)` → the 3-D seed test fails with
a `ValueError` (that is a crash, not an assertion: also keep the 3-D centroid assertion so the failure names the
wrong value when the reshape is subtly wrong, e.g. swapped axes).

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_seeded3d.py tests/test_zstack_volume.py
tests/test_zstack_link.py` and every existing test importing `pipeline.stardist`
(`grep -rln "pipeline.stardist\|from pipeline import stardist" tests/`).

**Docs.** ARCHITECTURE.md: the engine table gains the 3-D seeded watershed (cytoplasm never linked by overlap) and
the linked option's known merge, the
`min_nucleus_area_px` meaning in a volume, and the `seeds_outside_mask` field-record key. README: deferred to V10.

**Review.** The area-threshold meaning, and that the 2-D path's output is
unchanged.

**Files.** `pipeline/stardist.py`, `pipeline/zstack_volume.py`, `pipeline/field_quality.py` (the new key),
`pipeline/cli_args.py` (help), `tests/test_zstack_seeded3d.py`. The tracker names `pipeline/zstack_link.py`;
`link_planes` is called, not changed, and `util/settings_digest.py` needs no new key (V1b keyed the method).

#### V2 — Corrections per plane with 2-D fields; the smFISH filter per plane or in 3-D (3-D the default)

Must land first: **V1b** (`correct_volume`, `pipeline/smfish_filter.py`), **P2** (blank frames reduced by
handling). Serialise with V1c, V1d and V1.

**Reproduce first.**

1. After V1b, `correct_volume` calls `_correct_image_group` (`process_microscopy.py:852–976`) once per plane.
   That gives per-plane background subtraction, which is what this row wants, but three things in it are wrong
   for a volume and should be shown on a three-plane fixture first:
   - **Gaussian flatfield** (`_flatfield_for`, about line 897: `estimate_gaussian_flatfield(img)`) is estimated
     from each plane separately, so each plane is divided by a different field and a cell's intensity profile
     through Z is reshaped by the correction. Print the three fields' ratio at the image centre.
   - **Empty-well fields** (`_empty_well_field(flatfield_models, token, tp)`) are read from models built from
     blank frames, which P2 reduces by the run's handling; under `volume` there is no reduction (`reduce_stack`
     raises for `volume`, §10.1), so P2's blank loader must be told what to do. Run `plan_blank_groups`
     (`pipeline/empty_well.py:718`) on a stacked blank under `volume` and read the error.
   - **smFISH** (`fluor_corr[i] = apply_smfish_log(fluor_tophat[i])`, about line 972) is the 2-D 5×5 kernel per
     plane, which is the `per_plane` option and nothing else.
2. **The 2-D kernel is not a Gaussian LoG, so "the same filter in 3-D" has no single meaning.** Fitting
   `-gaussian_laplace` of a unit impulse (a 5×5 window) to `SMFISH_LOG_KERNEL` by least squares over σ in
   0.5–3.0 px gives σ = 1.37 px with a residual of 47.7 against the kernel's energy of 140 — about two thirds of
   the kernel is explained. Measured for this spec with a short scipy script; repeat it and write the numbers
   beside the constant. The consequence is in the contradictions list: a 3-D run's filtered values are on a
   different scale from a 2-D run's, so a threshold chosen on one does not transfer.

**Change.**

1. `pipeline/zstack_volume.py::correct_volume`:
   - **Gaussian flatfield**: estimated once per channel per field from the mean over the measured planes, and
     the one 2-D field applied to every plane. Implemented by passing a precomputed field into
     `_correct_image_group` through a new keyword `flatfield_override: dict[str, np.ndarray] | None = None`
     (token → field), which the 2-D path never sets. The keyword is the only change to
     `process_microscopy.py`; the extraction of V1b left the room.
   - **Empty-well fields**: under `volume`, the blank frames are reduced by the **mean over the measured planes**
     (the same `ZSpec.planes`), giving one 2-D field per channel per timepoint, applied to every plane. P2's blank
     loader (`pipeline/empty_well.py::_load_image_source`, 92, through P2's `load_2d_reduced`) takes `volume` to
     mean that; the choice is written in its docstring and in the `z` block as `"blank_reduction": "mean"`
     (named at the end).
   - **Background per plane** (sliding disk, top-hat, mesh, FFT): unchanged, per plane, 2-D — "corrections applied
     per plane with 2-D fields".
   - **smFISH**: the per-plane LoG inside `_correct_image_group` is skipped under `volume` (a keyword
     `smfish_tokens=()` passed by `correct_volume`), and `correct_volume` then filters the smFISH channels itself:
     `per_plane` → `apply_smfish_log` on each plane (byte-identical to today); `3d` →
     `pipeline/smfish_filter.py::filter_volume(stack, scale)`.
2. `pipeline/smfish_filter.py`:
   - `SMFISH_LOG_SIGMA_PX = 1.37` with the fit's method and residual written beside it;
   - `filter_volume(stack, scale) -> np.ndarray` (`float32`): `-scipy.ndimage.gaussian_laplace(stack,
     sigma=(σ_z, σ, σ))` with `σ = SMFISH_LOG_SIGMA_PX` and `σ_z = max(0.5, σ · scale.x_um / scale.z_um)` planes.
     The floor exists because a Gaussian derivative sampled below half a plane is no longer one (the stencil
     collapses to a three-point difference); the floor and its reason are in the docstring, and the σ actually
     used is recorded (`z.smfish_sigma`, a `[z, y, x]` list in planes and pixels, named at the end).
3. `pipeline/cli_args.py`: `--smfish_filter_z {3d,per_plane}` (default `None` → `3d`), refused without
   `--z_handling volume` and without `--smfish_tokens`. `plan_volume` resolves it (canonicalised into `args`
   before the digest, as V1b does the volume method), and without a Z step falls back to `per_plane` with
   `{"option": "smfish_filter_z", "asked": "3d", "used": "per_plane", "reason": "no Z step"}`.
   `util/settings_digest.py`: `smfish_filter_z` joins `KEYED_ON` (it changes every smFISH count).
4. `pipeline/zstack_record.py::z_block_for_run` writes the resolved `smfish_filter_z` instead of V1b's
   `"per_plane"`.

**Tests.** New `tests/test_zstack_smfish_filter.py`:
- `test_per_plane_is_byte_identical_to_the_2d_filter` (stack of three; compare with `apply_smfish_log` per plane);
- `test_3d_filter_responds_to_a_spot_that_spans_planes_more_than_to_one_that_does_not` — the fixture where the
  options differ: a spot present on three planes and a same-intensity spot on one plane; assert the 3-D
  response ranks them (three-plane spot higher) while `per_plane` gives them the same peak on their brightest
  plane. Both numbers asserted;
- `test_sigma_z_follows_the_scale_and_is_floored` (assert the recorded `[z, y, x]` for two scales, one hitting the
  floor);
- `test_default_is_3d_and_falls_back_without_a_z_step` (exact fallback dict);
- `test_smfish_filter_flag_needs_volume_and_smfish_tokens` (sentences).

New cases in `tests/test_zstack_volume.py`:
- `test_gaussian_flatfield_is_one_field_for_every_plane` — the fixture where per-plane and per-stack differ: a
  stack whose planes have different overall brightness. Assert that each plane's corrected/raw ratio is the same
  2-D field (equal arrays), which per-plane estimation fails;
- `test_blank_frames_are_reduced_by_the_mean_of_the_measured_planes` (assert the field equals the mean over the
  planes `ZSpec.planes` keeps, by value, with a range that excludes a bright end plane).

**Wrong implementation.** (a) Leaving the 2-D per-plane LoG running inside `_correct_image_group` and running
`filter_volume` on its output — the smFISH channel is filtered twice; the per-plane byte-identity test passes
(it calls the filter directly), and the caller-sequence check is the three-plane-spot test run *through*
`correct_volume`, not through `filter_volume`. Make it so. (b) Estimating the Gaussian field per plane — every
uniform-brightness fixture passes; only the varying-brightness stack sees it.

**Break it.** In a worktree of HEAD remove the `smfish_tokens=()` override → the through-`correct_volume` spot test
fails (doubled filter changes the ranking values). Replace the mean-over-planes flatfield with per-plane
estimation → the one-field test fails.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_smfish_filter.py tests/test_zstack_volume.py`
and every existing test naming `empty_well` or `flatfield` (`grep -rln "empty_well\|flatfield" tests/ | head`,
fast-lane files only — check none is marked `slow`).

**Docs.** ARCHITECTURE.md: the correction stage under `volume` (field from the mean, background per plane, blanks
by mean, the two smFISH filters with σ, floor and fit). README_WellViewer.md: deferred to V10's control; the
PR body says so.

**Review.** The scale mismatch between 2-D and 3-D filtered values (contradictions list), and the σ_z floor.

**Files.** `pipeline/smfish_filter.py`, `pipeline/zstack_volume.py`, `process_microscopy.py` (one keyword),
`pipeline/empty_well.py` (P2's loader under `volume`), `pipeline/cli_args.py`, `util/settings_digest.py`,
`pipeline/zstack_record.py`, the test files. The tracker names `pipeline/background.py` and
`pipeline/flatfield.py`; neither needs a change, because per-plane background is the existing 2-D call and the
field is passed in, not re-estimated.

#### V3 — Measurement in 3-D: volume, Z centroid, Z extent; shape on the footprint; border, region and focus rules

Must land first: **V1b** (`pipeline/zstack_quantify.py`, `VolumeScale`). May run beside V1c, V1d or V2 (it does not
touch `zstack_volume.py`'s dispatch); serialise with V4 only on `pipeline/zstack_quantify.py` if V4 writes the
footprint helper there (it should import it, not edit it).

**Reproduce first.**

1. After V1b, a volume run's rows carry intensities only; `test_volume_rows_carry_no_shape_or_border_columns_yet`
   pins that. This row replaces that test.
2. Each existing 2-D measurement fails or lies on 3-D labels — confirm each on a `(5, 64, 64)` label array with two
   cells, one touching the left edge on plane 3 only:
   - `compute_shape_features` (`process_microscopy.py:575`): `regionprops_table` raises `NotImplementedError` for
     `perimeter` (and `eccentricity`, `orientation`) in 3-D (measured with scikit-image 0.24.0); and the centroid
     mapping at 610–613 (`centroid-0` → `shape_centroid_row`, `centroid-1` → `shape_centroid_col`) would put **Z
     into the row column and Y into the column column** — the "centroid mapping" the tracker says is fixed.
   - `labels_touching_border` (`pipeline/shape_features.py:183`) returns an empty set for `ndim != 2`, so
     `qc_touches_border` would be 0 for every cell, including the one cut by the edge.
   - `compute_region_areas` (633) closes with a 2-D `disk` (674–676) — a 3-D array raises in `binary_closing`, which
     runs inside `swallowed()`, so the closing is skipped silently and the area is of the unclosed foreground.
   - `cell_focus_by_label` (`pipeline/field_quality.py:321`) uses `edge_focus` (160): a 2-D signed EDT with
     `EDGE_REACH_PX = 8.0` (151).
   - `_quantify_image_group` (1050) writes `qc_region_area` as `0.0` when a cell has no region (about line 1136,
     `region_by_id.get(int(nid), 0.0)`) — a computed-as-zero default (§7 #3). It cannot happen in 2-D because
     `fg |= lab > 0` anchors every cell; it must not start happening in 3-D. Pin it with a test rather than trust it.
3. `pipeline/field_quality.py::group_record` (482) is already elementwise: `nuc_count` is `np.unique` of the labels
   and `background_level` (418) masks by `labels == 0` when the shapes agree, so 3-D arrays give the right count and
   a background over every unlabelled voxel. Confirm with a two-line check; no change is needed there.

**Change.** Everything in `pipeline/zstack_quantify.py` except the catalogue entries, so `process_microscopy.py`
does not grow.

1. **Footprints.** `cell_footprints(labels) -> dict[int, tuple[slice, slice, np.ndarray]]`: per cell, the YX bounding
   slices and the boolean footprint (`(labels[sl] == id).any(axis=0)`), via one `scipy.ndimage.find_objects`.
   Footprints of different cells overlap in projection, so no 2-D label image can hold them; every 2-D measure below
   runs per cell on its own crop. Measure the cost on 1,500 cells in an 11 × 2048² volume and write it in the
   docstring.
2. **2-D shape columns on the footprint.** For each cell, `regionprops_table` of its footprint crop with the
   selected catalogue properties; every existing `shape_*` column keeps its name and its 2-D meaning ("as seen
   from above"). `area_px` and `shape_area` are the **footprint** area in pixels, so a 2-D size gate keeps its
   meaning; the voxel count goes in the volume column.
3. **Centroids.** `shape_centroid_row` / `shape_centroid_col` = the mean Y / X of the cell's voxels (3-D
   `regionprops` `centroid-1` / `centroid-2`), not the footprint's centroid (a cell leaning in Z has its mass
   elsewhere).
4. **The three new columns (§10.1).**
   - `volume_um3` = voxels × `y_um` × `x_um` × `scale.z_um` (the **effective** spacing, V1b); `volume_vox` (the voxel
     count) instead when the scale is incomplete. Never both, never a zero for "unknown".
   - `centroid_z_um` = `centroid_z_index` × the record's `z_step_um` (the stored-plane spacing); `centroid_z_index`
     instead when there is no Z step. `centroid_z_index` is the 0-based **stored page** index of the voxel-mean Z,
     mapped from the measured-plane axis with `np.interp` over `ZSpec.planes(depth)`, so a run with
     `--z_step_every 2` reports a position on the stack's own axis, not on the subsampled one.
   - `z_extent_planes` = the number of **measured** planes the cell occupies (an integer).
   They join `pipeline/shape_features.py`'s catalogue as `ShapeFeature` entries with `kind` `volume_um3`,
   `coord`, `count` (a new `VOLUME_KEYS` tuple, always on in a volume run, never offered in the 2-D selector).
   §10.1 names them without the `shape_` prefix, and `is_shape_column` (96) is a prefix test used by Scatter,
   Spatial, Multivariate, metric labels and the metric registry (`grep -rn is_shape_column review/`). Changing it to
   catalogue membership would change what those callers see for every other column (Spatial, for one, relies on it
   to keep `shape_class_share::` columns out, `review/features/spatial/collect.py:226`). So the change is additive:
   `is_shape_column(col)` = prefix **or** `col in VOLUME_COLUMNS`, and `review/features/tracking/inspector_compute.py`'s
   own `SHAPE_PREFIX` test (316) is switched to `is_shape_column` with a display name from the catalogue's `label`.
5. **Border rule, stated.** `qc_touches_border` = 1 when the cell has a voxel on the XY edge of **any** plane
   (`labels_touching_border` applied to the footprint union — `labels.any(axis=0)` is wrong because it loses ids, so
   apply the edge-strip read to every plane's four strips at once: `labels[:, 0, :]`, `labels[:, -1, :]`,
   `labels[:, :, 0]`, `labels[:, :, -1]`). A cell on the first or last **measured** plane is cut by the stack, not by
   the field: it is reported in a second column, `qc_touches_z_end` (named at the end), so the user can gate on either
   and the XY meaning of the existing column does not change.
6. **Region areas.** `compute_region_areas` run once on the maximum projection of the corrected nuclear stack, with
   the union of footprints as its anchor (`fg |= any(labels > 0, axis=0)`), and each cell assigned to the component
   holding most of its **footprint**. Pixels, as today. The no-region case keeps `None`, not `0.0` (pinned).
7. **Focus.** `cell_focus_by_label` is run in 2-D on each cell's **centre plane** (round-half-up of the voxel-mean Z on
   the measured axis — the same plane V6 crops): the corrected nuclear plane and that plane's mask of the cell. Not
   "edge focus with anisotropy": the axial point-spread is several times the lateral one, so a 3-D edge width mixes
   the Z step into a number the plate-wide focus score compares across wells (see contradictions). The field's
   `focus` stays the median of the cells' values.
8. **Field record.** `group_record` receives the 3-D labels and the corrected nuclear stack (point 3 of *Reproduce
   first*), and `areas` from the footprint `area_px`.

**Tests.** New `tests/test_zstack_volume_measure.py` (pure numpy, no segmentation):
- `test_volume_is_voxels_times_the_effective_voxel_size` (a 3 × 4 × 5 box, scale `(1.0, 0.2, 0.2)` with
  `step_every=2` → assert `volume_um3 == 60 * 0.2 * 0.2 * 2.0`);
- `test_volume_vox_without_a_scale_and_never_both`;
- `test_centroid_z_is_on_the_stacks_own_axis_with_a_stride` — the fixture where right and wrong differ: cell on
  measured planes 1 and 2 of a run keeping stored pages `[0, 2, 4, 6]`; assert `centroid_z_index == 3.0` (not 1.5);
- `test_centroid_row_and_col_are_y_and_x_not_z_and_y` (a cell off-centre in all three axes with distinct values);
- `test_shape_columns_are_measured_on_the_footprint` (a cell whose planes are a small disc and a large disc: assert
  `shape_area` equals the large disc's pixel count and `shape_perimeter` is finite);
- `test_overlapping_footprints_are_measured_separately` (two cells stacked in Z with overlapping footprints);
- `test_border_is_xy_on_any_plane` (edge only on plane 3 → 1) and `test_z_end_is_its_own_column`;
- `test_region_area_is_never_a_silent_zero`;
- `test_focus_is_read_on_the_centre_plane` (a stack whose centre plane is sharp and the others blurred, edge reach
  in range: assert the value equals `edge_focus` of the centre plane, computed in the test);
- `test_new_columns_are_shape_columns_and_class_shares_are_not`.
Replace V1b's `test_volume_rows_carry_no_shape_or_border_columns_yet` with
`test_volume_rows_carry_every_always_on_column` through `process_image_group` (the caller's sequence).

**Wrong implementation.** (a) `volume_um3` with the stored `z_step_um` instead of the effective spacing: right
whenever `step_every=1`; only the stride fixture sees it. (b) Shape on the max-projected label image: identical to
per-cell footprints whenever footprints do not overlap; only the stacked-cells test sees it. (c) Border by
`labels.any(0)`: ids lost, every edge cell reported as one — the two-cell fixture catches it only if both cells touch
an edge; build it so.

**Break it.** In a worktree of HEAD: drop the `np.interp` mapping → the stride centroid test fails with `1.5`.
Replace per-cell footprints with a projected label image → the overlapping test fails. Restore the `0.0` default →
the region test fails.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_volume_measure.py tests/test_zstack_volume.py`
plus the existing shape and QC tests (`grep -rln "shape_features\|labels_touching_border\|compute_region_areas"
tests/`, fast-lane files).

**Docs.** ARCHITECTURE.md: the measurement table for a volume run (each column, its rule, its unit), the footprint
rule, the border and Z-end rule, focus on the centre plane and why. README_WellViewer.md: the per-cell CSV columns
section gains the three columns and `qc_touches_z_end`, each with its unit and what "footprint" means.

**Review.** The `is_shape_column` widening across its callers; the interp mapping; that the 2-D path's output is
byte-identical (run one existing 2-D quantify test with a fixed seed before and after).

**Files.** `pipeline/zstack_quantify.py`, `pipeline/shape_features.py`, `review/features/tracking/inspector_compute.py`,
`tests/test_zstack_volume_measure.py`, `tests/test_zstack_volume.py`. `process_microscopy.py` and
`pipeline/field_quality.py`, which the tracker names, need no change (contradictions).

#### V4 — Outputs as stacks: `_labels`, `_tophat` and the intermediates; the overlay as a projection

Must land first: **V1b** (the volume group's arrays), **S1** (`write_stack`, `read_plane_indices`). The tracker says
V3; nothing here uses V3's code — the overlay's footprint boundaries are computed here from the labels — so V4 may
land beside V3 (contradictions list). V5, V6, V9, V11 and E7 wait for this row.

**Reproduce first.**

1. After V1b a volume group writes no images (`"outputs": "none"` in the `z` block, the run-log sentence
   `Whole-volume images are not written yet.`); Review can therefore open no mask of a volume dataset.
2. What the existing writer would do if handed 3-D arrays — check each before replacing it, on a `(3, 32, 32)`
   input in the scratchpad:
   - `pipeline/io.py::_safe_imwrite` (621) calls `tifffile.imwrite` with no `photometric`, so tifffile guesses;
     a stack whose last axis is 3 or 4 is written as RGB(A) pages. S1's `write_stack` exists to forbid that.
   - Nothing records which stored page a written plane came from, so a run with `--z_range_index 2:8` or
     `--z_step_every 2` would write a 4-page `_labels` that Review cannot place on the input's axis. S1/I-rows'
     `write_stack(..., plane_indices=)` / `read_plane_indices` carry exactly that.
   - `save_overlay` (`pipeline/io.py:1504`) builds `rgb = np.stack([grey]*3, axis=-1)` and `find_boundaries` in 3-D:
     a `(Z, Y, X, 3)` array, which the PNG writer refuses.
3. `pipeline/track_tables.py::label_frames` (1269) "reads `ZipFile.infolist()` and opens no member" (its docstring),
   so a stacked `_labels` member is already listed correctly — **the tracker's "label_frames accepts them" needs no
   change**; a test pins it. `review/data/effective_mask.py::read_label_frame` (140) refuses `ndim != 2` with
   `"<member> is not a 2-D image"`, which is the right behaviour for its two callers (tracking:
   `review/data/track_store.py:514`, `review/features/tracking/_mask_projector.py:128`) until K rows lift volume ×
   tracking (V10's interim refusal keeps the two from meeting).

**Change.**

1. `pipeline/output_images.py::write_processed_images` (170) gains `plane_indices: Sequence[int] | None = None`.
   When the arrays are 3-D (a volume group), every TIFF it writes goes through `pipeline.zstack.write_stack(path,
   stack, z_step_um=scale.z_um, plane_indices=plane_indices)` instead of `_safe_imwrite`: `_tophat` (each channel, in
   the dtype the tophat-dtype policy chooses, unchanged), `_labels` (`int32`), `_smfish` (`float32`), and the seeded
   intermediates `_nuclear_points`, `_cytoplasm_tophat`, `_cytoplasm_otsu_mask`. `write_stack` must be atomic and
   retried as `_safe_imwrite` is; if S1's version is not, this row adds a `_safe_imwrite_stack` in `pipeline/io.py`
   (named at the end) sharing `_safe_imwrite`'s retry loop, rather than a second loop. The `z_step_um` written into
   the stack's metadata is the **effective** spacing (the stack holds only the measured planes) — say so in the
   docstring, because the acquisition record's `z_step_um` is the stored-plane spacing.
2. **Overlay.** New `pipeline/io.py::save_volume_overlay(nir_raw_stack, labels, out_path)`: the grey image is the
   maximum projection of the raw nuclear stack, and the red outlines are the union of each cell's **footprint**
   boundary (`find_boundaries(footprint, mode="outer")` per cell crop, OR-ed into the frame), so two cells whose
   footprints overlap both stay outlined. One PNG, as today, so every reader of `_overlay` is unchanged.
3. `pipeline/zstack_volume.py::process_volume_group` calls the writer with the volume arrays and
   `plane_indices=ZSpec.planes(depth)`; the `"outputs": "none"` entry and the log sentence are removed.
4. `review/data/effective_mask.py::read_label_frame(archive, member, *, plane: int | None = None)`: reads with
   `pipeline.zstack.read_stack` (through H7's one reader — `read_label_frame` is in
   `tests/test_one_image_reader.py::ALLOWED`); with `plane=None` a single-page member returns 2-D as today and a
   multi-page member raises `ValueError(f"{member} is a stack of {n} planes; this view reads one plane.")`; with a
   plane index (the **stored page** index, mapped through `read_plane_indices`) it returns that plane, or raises when
   the plane was not measured. V5 is its first caller with a plane.
5. `services/remote_fetch` and the output zipper move members as bytes; check (do not assume) that nothing
   decodes a `_labels` member on the way back — `grep -rn "_labels" services/` — and say what was found in the PR.

**Tests.** New `tests/test_zstack_volume_outputs.py`:
- `test_labels_and_tophat_are_written_as_minisblack_stacks_with_their_plane_indices` (through
  `process_volume_group` with a `--z_range_index 2:4` spec: read back with `read_stack` and `read_plane_indices`,
  assert shapes, dtype and `[2, 3, 4]`);
- `test_a_three_plane_labels_stack_is_not_read_as_rgb` — the fixture where the guess goes wrong: exactly 3 planes;
  assert `page_count == 3` and each page is 2-D;
- `test_the_overlay_is_one_png_of_the_max_projection_with_every_footprint_outlined` (two cells with overlapping
  footprints at different Z: assert red pixels on both outlines, by coordinate);
- `test_label_frames_lists_a_stacked_member_without_opening_it` (an archive whose `_labels` member is a stack;
  `label_frames` returns one frame for it);
- `test_read_label_frame_refuses_a_stack_without_a_plane_and_names_it` (the sentence) and
  `test_read_label_frame_returns_the_stored_page_asked_for` and `..._refuses_a_plane_that_was_not_measured`;
- `test_two_d_outputs_are_byte_identical` (a 2-D group before and after: compare the written bytes; the 2-D path must
  still use `_safe_imwrite`).
`tests/test_tracking_frame_results_are_kept.py` monkeypatches `read_label_frame` with `lambda *a`; the tracking
callers pass no `plane`, so it keeps working — run it to show that.

**Wrong implementation.** Writing every plane of the input instead of the measured ones (labels padded with zero
planes): the indices test passes only if it checks the indices, so it does, and a full-range fixture would not see
it — hence `2:4`. Overlay drawn from `labels.max(axis=0)`: identical when footprints do not overlap; only the
overlapping fixture sees it.

**Break it.** In a worktree of HEAD route the volume `_labels` through `_safe_imwrite` → the 3-plane test fails (RGB
page). Draw the overlay from the max-projected labels → the overlay test fails on the hidden cell's outline.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_volume_outputs.py tests/test_zstack_volume.py
tests/test_one_image_reader.py tests/test_tracking_frame_results_are_kept.py tests/test_tracking_mask_smfish_overlay.py`
and `scripts/test.sh --remote` if `services/` changed.

**Docs.** ARCHITECTURE.md: the output archive under `volume` (which members are stacks, the plane-index tag, the
effective spacing in their metadata, the overlay rule); `read_label_frame`'s plane contract. README_WellViewer.md:
the outputs section says which images are stacks in a whole-volume run and that the overlay is a projection.

**Review.** Atomicity of the stack write; the 2-D byte identity; that the spacing written into a stack is the
effective one.

**Files.** `pipeline/output_images.py`, `pipeline/io.py`, `pipeline/zstack_volume.py`, `review/data/effective_mask.py`,
`tests/test_zstack_volume_outputs.py`. `pipeline/track_tables.py`, which the tracker names, needs no change.

#### V1 — Cellpose in native 3-D, with the Z step as anisotropy and workers capped by memory

Must land first: **V1b**, **S4**, **H5** (the "3D stack used" warning muted only for deliberate 2-D crop batches),
and **M2's measurement recorded in §4** (the tracker's dependency; without it the worker cap has no number). Serialise
with V1c, V1d and V2. Deletes P1's `Z_VOLUME_NOT_BUILT`.

**Reproduce first.**

1. After V1b, `--z_handling volume` with any Cellpose method (`process_microscopy._CELLPOSE_METHODS`, line 123:
   `cellpose`, `cellpose_labelfree`) is refused with `Z_VOLUME_NOT_BUILT`. Confirm the sentence.
2. `pipeline/cellpose.py::_segment_cellpose` (391) passes a 2-D image (or a 2-D image with the nucleus channel
   stacked on the last axis and `channel_axis=-1` for Cellpose ≥ 4, line ~446) and no `z_axis`, `do_3D` or
   `anisotropy`. `pipeline/zstack_measure.py:281–286` already calls the model the three ways a stack can be given
   (`do_3D=True` with `anisotropy`, `stitch_threshold=0.5`, and the bare stack). Read M2's recorded result in §4 —
   time per field, GPU and host peak, and what the bare stack does — before writing any code; if M2 is still
   `open`, this row stops here.
3. `pipeline/parallelism.py::plan_parallelism` (187) gives Cellpose `CELLPOSE_WORKERS_PER_GPU = 2` workers per GPU
   whatever the input size. An 11 × 2048² field in 3-D holds flows of shape `(3, Z, Y, X)` `float32` — about 0.55 GB
   per field before the model's own buffers; M2's number replaces this estimate.

**Change.**

1. `pipeline/cellpose.py::segment_volume(stack, *, scale, model, diameter, flow_threshold, cellprob_threshold,
   nucleus_stack=None) -> np.ndarray` (`int32` ZYX): `model.eval(stack, z_axis=0, do_3D=True,
   anisotropy=scale.anisotropy, diameter=…, flow_threshold=…, cellprob_threshold=…)`, with `nucleus_stack` stacked on
   a last channel axis and `channel_axis=-1` as the 2-D path does for Cellpose ≥ 4 (and `channels=[1, 2]` for < 4,
   mirroring 2-D). `diameter` is in XY pixels as in 2-D; the docstring says so. It runs through
   `_eval_halving_on_oom` (641) only if M2 shows an OOM can be recovered by halving in 3-D; otherwise an OOM is a
   field failure with its traceback in `errors/`, as any other.
2. `pipeline/zstack_volume.py`: Cellpose methods dispatch to `segment_volume`; `plan_volume` **refuses** (no
   fallback, §8a Q36) when `scale.anisotropy is None`, with §6.13's sentence `Whole volume needs the Z step. Enter it
   in Z step (µm).` — raised from `z_options_from_args` when the record and the flags lack it, so the CLI and the
   card share one constant (`Z_VOLUME_NEEDS_STEP`, named at the end). `Z_VOLUME_NOT_BUILT` is deleted, with its test.
3. `pipeline/parallelism.py`: the volume worker cap of V1b gains the Cellpose case — host memory from M2's host peak
   and **GPU memory** per worker from M2's GPU peak against `torch.cuda.mem_get_info` where available — so
   `workers = min(CPU plan, host cap, GPUs × floor(GPU free / GPU peak))`. The factors are constants with M2's
   measurement and date beside them. The reduction is logged with V1b's sentence.
4. `pipeline/cli_args.py`: the help for `--z_volume_method` says Cellpose is always 3-D; giving `--z_volume_method
   linked` with a Cellpose method is refused (`Cellpose segments the whole volume in 3-D; plane linking is not
   offered for it.`).
5. `pipeline/cellpose.py::_CellposeChatter.EXPECTED` (297): the "3D stack used" line is **not** muted on the 3-D path
   (H5 scopes the mute to the crop batch); any other line Cellpose prints in 3-D is left to be heard.

**Tests.** New `tests/test_zstack_cellpose3d.py` (Cellpose stubbed by a fake model object recording its call, so
the file runs in CI where Cellpose is not installed; one `importorskip` test runs the real model on a small rendered
stack where it is):
- `test_volume_calls_cellpose_with_z_axis_do_3d_and_the_anisotropy` — assert the recorded kwargs by value, with a
  scale whose anisotropy is not 1 and a stride of 2 so `anisotropy == z_step_um * 2 / x_um` is what is asserted;
- `test_the_nucleus_stack_is_passed_on_a_channel_axis`;
- `test_no_z_step_refuses_with_the_sentence` (CLI and `plan_volume` both);
- `test_linked_is_refused_for_cellpose`;
- `test_gpu_and_host_caps_take_the_smaller` (inject free memory values; assert the integer);
- `test_real_cellpose_segments_two_touching_spheres_as_two` (`importorskip("cellpose")`, marked as the existing
  Cellpose tests are).

**Wrong implementation.** Passing `stitch_threshold=0.5` (Cellpose's own plane stitching) and calling it 3-D: the
fake-model test asserts `do_3D=True` and the absence of `stitch_threshold`. Passing `anisotropy=scale.z_um` (µm, not
a ratio): right only when `x_um == 1`; the fixture's `x_um` is 0.2.

**Break it.** In a worktree of HEAD drop `anisotropy=` → the kwargs test fails naming it. Pass the stored
`z_step_um` instead of the effective one → the same test fails with the factor-of-two value.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_cellpose3d.py tests/test_zstack_volume.py
tests/test_zstack_cli.py` and the existing Cellpose fast-lane tests (`grep -rln "pipeline.cellpose" tests/`; leave
out any marked `slow`), plus `tests/test_cellpose_load_oom.py`.

**Docs.** ARCHITECTURE.md: Cellpose's 3-D call, the refusal, the worker caps with M2's figures. README_WellViewer.md:
deferred to V10 for the control; the Cellpose section states that whole-volume Cellpose needs the Z step and how much
memory a field takes (M2's figure).

**Review.** That `Z_VOLUME_NOT_BUILT` is gone everywhere (`grep -rn Z_VOLUME_NOT_BUILT`), and the GPU cap's
behaviour on a host with no CUDA (no cap from GPU; host cap only; logged).

**Files.** `pipeline/cellpose.py`, `pipeline/zstack_volume.py`, `pipeline/parallelism.py`, `pipeline/cli_args.py`,
`tests/test_zstack_cellpose3d.py`, `tests/test_zstack_cli.py`.

#### V10 — The Analyze card offers Whole volume, its method and smFISH filter choices, the Z step, and the cost

Must land first: **P5** (the Z stack card, `ZStackSection`, `analyze/z_stack_controls.py`), **P6** (the remote
single-flag whitelist), and **V1b, V1c, V1d, V2, V3, V4** — the tracker lists V1b only, but the card offers the
3-D options V1c/V1d/V2 build and a run whose images V4 writes; offering `Whole volume` before V4 would produce a
dataset Review cannot open (contradictions list). V1 need not have landed: until it does, a Cellpose method with
`Whole volume` is a run problem with `Z_VOLUME_NOT_BUILT`'s sentence, and V1 removes that clause.

**Reproduce first.**

1. After P5, `MEASURE_ON` in `analyze/z_stack_controls.py` offers four values under one caption, `One image per
   stack`; there is no `Every plane` caption, no `Whole volume (3-D)`, no `Z step (µm)` row, and no volume-method or
   smFISH-filter row. P5's `PLANES` and `STEP` rows are visible for every handling but One plane, so **the
   tracker's "the *Planes* range and the every-nth-plane row" already exist** after P5; this row only makes them
   apply under `Whole volume` too (they do, by P5's `_not_one_plane` predicate — pin it rather than rebuild it).
2. `analyze/run_problems.py:127–133` lists the section checks; `_z_validation_error` is there from P5 with
   `Z_NOT_YET_WITH` for every handling while tracking or nanowell mode is on. §8a Q37 narrows the interim rule for
   this row's value: *Whole volume* is disabled with its reason while nanowell mode or tracking is on, until K4/N7.
3. §6.13 states two different preflight sentences for the worker reduction — line 644 of the tracker
   (`Whole volume holds 11 planes per image in memory. Workers reduced from 8 to 3.`) and line 924
   (`… Wells in parallel reduced from 8 to 3 to fit memory.`, marked † and naming the form's own label at
   `analyze/advanced_controls.py:91`). The later, marked one is used here; the earlier row should be corrected
   (contradictions list).

**Change.**

1. `analyze/z_stack_controls.py`:
   - `MEASURE_ON` gains `heading("Every plane")` and `Option("volume", "Whole volume (3-D)")` with §6.13's tooltip
     (`Segments and measures each cell as one 3-D object. Cellpose works in 3-D. Other methods segment each plane and
     join the pieces that overlap.`). `Each plane separately` is deferred and is not in the list.
   - `Z_STEP = row_text("analyze_z_step_um", "Z step (µm)", "analyze.z_step_um", _Z, placeholder="from the
     acquisition record", visible=_whole_volume)`; the placeholder shows the recorded value when the probe read one
     (`0.5` — the record's value, not a word).
   - `VOLUME_METHOD = row_choice("analyze_z_volume_method", <label>, "analyze.z_volume_method", _Z,
     (Option("3d", <3-D words>), Option("linked", <linked words>)), visible=_whole_volume_and_classical_or_seeded,
     disabled=…)`. §6 rules no words for this row; proposed: label `Volume segmentation`, values `3-D watershed` and
     `Each plane, linked` (named at the end — the user approves the words before the code). The `3d` option is
     disabled with `Needs the Z step. Enter it in Z step (µm).` when neither the record nor the Z step row holds a
     step, and the row then shows `linked` selected (§8a Q36).
   - `SMFISH_FILTER = row_choice("analyze_smfish_filter_z", <label>, "analyze.smfish_filter_z", _Z,
     (Option("3d", …), Option("per_plane", …)), visible=_whole_volume_and_smfish)`; proposed label `smFISH filter`,
     values `3-D` and `Each plane`; the same disabled reason and fallback.
   - Predicates read the store only, as P5's do.
2. `analyze/z_stack_section.py`:
   - `_z_option_values` adds, under `volume`: `z_volume_method` (only for the classical segmenter and the seeded
     watershed, and always the **resolved** value, so the argv states what will run), `smfish_filter_z` (only with
     smFISH channels), and `z_step_um` only when the row holds a value the user typed. With no step, the resolved
     values are `linked` / `per_plane`, which is what the pipeline would fall back to — the form and the run agree
     and the run records the fallback.
   - `_z_validation_error` adds: a Z step that is not a positive number; `Whole volume needs the Z step. Enter it in Z
     step (µm).` with a Cellpose method and no step; and, replacing P5's general `Z_NOT_YET_WITH` for this value only,
     the interim sentences while tracking or nanowell mode is on (proposed, named at the end): `Whole volume is not
     yet available with tracking.` and `Whole volume is not yet available in nanowell mode.` K4 and N7 delete them.
   - `_apply_z_settings` restores `z_volume_method`, `smfish_filter_z` and `z_step_um` from a sidecar's
     `execution_options`; a restored `3d` on a dataset with no step shows `linked` selected with the reason, not a
     silent change.
3. `analyze/form_state.py`: `z_step_um: str = ""`, `z_volume_method: str = "3d"`, `smfish_filter_z: str = "3d"`.
4. `services/pipeline_service.py::_emit_z_flags` (P5) emits `--z_volume_method`, `--smfish_filter_z`, `--z_step_um`
   when set. `services/remote_process.py`: the three join P6's single-flag whitelist.
5. **Cost before Run.** New Qt-free `analyze/z_volume_preflight.py::volume_cost_report(probe, opts, *, available:
   int | None, cpu_workers: int) -> tuple[list[str], list[str]]` (`(problems, warnings)`, the shape of
   `analyze/nanowell_preflight.py:87 nanowell_input_report`): the memory line `Whole volume holds 11 planes per image
   in memory.`, the worker line `Wells in parallel reduced from 8 to 3 to fit memory.` computed with the **same**
   `pipeline.parallelism.volume_worker_cap` the run uses (one function, so the form cannot promise a number the run
   will not keep), and the output size from `pipeline/capacity.py::estimate_well_output_bytes` (181), whose sample is
   already a whole stack. Shown through the card's help labels, refreshed when the probe or the handling changes.
6. `analyze/section_summaries.py`: the folded summary under `volume`: `Whole volume (3-D) · 11 planes · 0.5 µm
   apart` or `Whole volume (3-D) · 11 planes · Z step not set` (§6.13).
7. `pipeline/cli_args.py::z_options_from_args`: the CLI side of the interim refusal — `--z_handling volume` with
   `--track` or `--nanowell_format` is refused with the same two sentences (constants shared with the card).
   K4 and N7 delete them.

**Tests.** New `tests/test_zstack_volume_card.py` (drives the real Analyze tab through its builder, as P5's
`tests/test_zstack_card.py` does):
- `test_whole_volume_is_offered_under_every_plane` (the caption and the option, by text);
- `test_the_z_step_row_shows_only_under_whole_volume` (drive the combo; assert the row's visibility);
- `test_volume_method_shows_for_classical_and_seeded_only` (drive the segmentation method combo through each value);
- `test_without_a_step_3d_is_disabled_with_its_reason_and_linked_is_emitted` — drive the real controls, assert the
  disabled reason text and the argv `["--z_volume_method", "linked"]`;
- `test_typing_a_step_enables_3d_and_emits_it` (argv carries `--z_step_um 0.5` and `--z_volume_method 3d`);
- `test_cellpose_without_a_step_is_a_run_problem` (the sentence);
- `test_whole_volume_with_tracking_or_nanowell_is_a_run_problem` (each sentence) and the CLI counterparts in
  `tests/test_zstack_cli.py`;
- `test_the_worker_line_uses_the_runs_own_cap` — inject `available` and a monkeypatched
  `volume_worker_cap`; assert the sentence's numbers come from it (a form computing its own number would pass a
  test that only checks the sentence's shape, so the test changes the cap and asserts the sentence follows);
- `test_the_folded_summary_with_and_without_a_step`;
- `test_restore_of_3d_on_a_dataset_without_a_step_shows_linked_with_the_reason`;
- `test_the_remote_argv_keeps_the_three_flags` (P6's whitelist).
A phone-layout case for the new rows joins P5's `tests/test_zstack_card_phone.py`.

**Wrong implementation.** Emitting `--z_volume_method 3d` whenever the option is selected even if disabled (the
form shows `linked` but sends `3d`): the run would then fall back and record it, so the dataset is right and only the
argv lies — the no-step argv test catches it. Computing the worker figure in the form from CPU count and a guessed
factor: the cap-follows test catches it.

**Break it.** In a worktree of HEAD, drop the disabled check from `_z_option_values` → the no-step argv test fails
with `'3d' != 'linked'`. Replace `volume_worker_cap` in the preflight with a constant → the cap test fails.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_volume_card.py tests/test_zstack_card.py
tests/test_zstack_card_phone.py tests/test_zstack_cli.py tests/test_analyze_job_edit.py tests/test_analyze_presets.py
tests/test_a_menu_button_draws_one_arrow.py`, `ALLWELL_TEST_WORKERS=1 scripts/test.sh --ui`, the phone file under the
CI font (CLAUDE.md §2), and `scripts/test.sh --remote` (the whitelist).

**Docs.** README_WellViewer.md: *Whole volume (3-D)* — what it measures, which engines work in 3-D and which link,
the method and smFISH filter rows, the Z step row and what happens without a step, the memory and worker lines, the
interim refusals. ARCHITECTURE.md: the card's rows and the argv; the shared worker cap between preflight and run.

**Review.** Every string against §6.13 (and the proposed ones flagged as proposed until approved); no fixed widths;
that a flat plate's argv is unchanged.

**Files.** `analyze/z_stack_controls.py`, `analyze/z_stack_section.py`, `analyze/form_state.py`,
`analyze/section_summaries.py`, new `analyze/z_volume_preflight.py`, `services/pipeline_service.py`,
`services/remote_process.py`, `pipeline/cli_args.py`, `tests/test_zstack_volume_card.py`,
`tests/test_zstack_card_phone.py`, `tests/test_zstack_cli.py`, `analyze/pinfo.py` if the restore needs a new key.

#### V11 — Auto-threshold samples a whole-volume run's cells in 3-D

Must land first: **V4** (stacked `_labels` / `_tophat` with plane indices), **H4** (labels and tophat through
`first_2d_plane`, shape mismatch counted), **P3** (the `z` block, read to know the run was a volume run).

**Reproduce first.**

1. After H4, `pipeline/auto_threshold.py::_sample_one_well` (273–318) reads every label and tophat member through
   `first_2d_plane`, i.e. **page 0**. On a volume dataset that is the first *measured* plane of each stack — usually
   the dimmest, farthest from focus — and the sample's cells are only the ones that reach that plane. The threshold
   is then estimated from a non-representative slice and reported as a clean sample. Reproduce on a synthetic
   volume output archive (V4's writer): a cell occupying planes 2–4 of a 5-plane stack with mean 100 contributes
   nothing; a cell on planes 0–1 contributes its plane-0 mean.
2. `review/data/auto_threshold.py::_open_image_at` (71–89) — Cell Gating's sampler, which the module docstring of
   `process_microscopy.py` (about line 740) says must give "identical defaults on the same dataset" — has the same
   reading after H4. The tracker names only the pipeline file; both must change together or the two disagree.
3. `sample_cell_and_bg` (76) is dimension-agnostic (it ravels both arrays and checks `shape` equality), so a 3-D
   label stack and a 3-D tophat stack of the same shape give one mean per **3-D cell** over its voxels — exactly the
   per-cell mean the volume run's CSV holds (V1b's `quantify_volume`). Check with a two-line script.
4. The phase-reference path reads an **input** frame when no tophat is archived (`_index_input_frames`, 243): under
   `volume` the input stack holds every stored plane while the label stack holds the measured ones, so their shapes
   differ whenever a range or a stride was used — H4 counts that as a decode failure, so the channel silently loses
   every sample.

**Change.**

1. `pipeline/auto_threshold.py`: the pass reads the output's `z` block (`pipeline/zstack_record.read_z_block`) once.
   When `handling == "volume"`, `_sample_one_well` reads label and tophat members whole with
   `pipeline.zstack.read_stack`, and an input frame with `read_stack` then keeps the pages named by the label stack's
   `read_plane_indices`, so the two shapes agree; any remaining mismatch is H4's counted failure. Otherwise H4's
   plane-0 reading stands (a projection run's outputs are 2-D).
2. `review/data/auto_threshold.py`: the same rule through the same helper. Put the "read this member as the run
   measured it" decision in one Qt-free function both call — `pipeline/auto_threshold.py::read_sample_frame(zf,
   name, *, volume: bool, plane_indices=None) -> np.ndarray` — so the GUI and the pipeline cannot drift; Review
   imports it (Review already imports `sample_cell_and_bg` from the pipeline side).
3. The log line reporting the pass's sample count says, in a volume run, that the means are per 3-D cell
   (`Auto-threshold: GFP — 412 cells (whole volume) …`), so the number cannot be mistaken for a per-plane count.

**Tests.** New `tests/test_zstack_auto_threshold_volume.py` (pure; archives built with V4's writer):
- `test_a_volume_run_is_sampled_per_3d_cell` — the fixture where right and wrong differ: two cells, one on planes
  0–1 (mean 20) and one on planes 2–4 (mean 100); assert the sampled cell means are exactly `{20.0, 100.0}`
  (page-0 reading gives `{20.0}`; a max projection gives different numbers);
- `test_a_phase_reference_input_is_cut_to_the_measured_planes` (`--z_range_index 1:3` archive; assert samples
  exist and equal the per-cell means over planes 1–3);
- `test_a_projection_run_still_reads_one_plane` (H4's behaviour unchanged when the block is not `volume`);
- `test_review_and_pipeline_sample_the_same_values` (same archive through both entry points; equal sample lists).

**Wrong implementation.** Max-projecting the tophat and the labels and sampling in 2-D: plausible, and it gives one
mean per cell — but not the voxel mean the CSV holds; the first test's values reject it. Changing only the pipeline
side: the agreement test rejects it.

**Break it.** In a worktree of HEAD make `read_sample_frame` return page 0 for volume → the per-3-D-cell test fails
with the missing 100.0. Drop the plane cut for input frames → the phase-reference test fails with no samples.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_auto_threshold_volume.py
tests/test_zstack_auto_threshold_planes.py` and the existing auto-threshold tests (`grep -rln "auto_threshold" tests/`,
fast-lane files only).

**Docs.** ARCHITECTURE.md: the auto-threshold pass under `volume` (per 3-D cell, shared reader). README_WellViewer.md:
Cell Gating's auto-threshold note gains one sentence for whole-volume datasets.

**Review.** That the shared reader is the only place the decision is made (`grep -rn "first_2d_plane\|read_stack"
pipeline/auto_threshold.py review/data/auto_threshold.py`).

**Files.** `pipeline/auto_threshold.py`, `review/data/auto_threshold.py` (not in the tracker's list; see
contradictions), `tests/test_zstack_auto_threshold_volume.py`.

#### V5 — Review shows a plane's slice of a 3-D mask; mask edits are addressed by plane; the format is versioned

Must land first: **V4** (stacked `_labels` with plane indices, `read_label_frame(..., plane=)`), **R5** (the Z bar on
Segmentation), and so R1–R4 (the decode door's `ZRead`, the view, the chip, the look-only rules). V5 builds the
*Whole volume* variant of §6.14 that `spec_R.md` leaves to stage 2 (its R4/R7 contradictions say so).

**Reproduce first.**

1. Open a V4-written volume dataset in Segmentation. `review/data/frame_load.py::load_mask_array` (603) reads the
   `_labels` member through `open_imgref_as_array` greyscale; after H1/R1 that is one page — the **first measured
   plane**, whatever the Z bar says — so the outlines stay fixed while the image steps through planes. The renderer
   (`review/features/image_browser/review_image/renderer.py:649`) re-casts any non-`int32` / non-2-D mask but does
   not choose a plane. Reproduce by stepping the bar on a fixture whose cells occupy different planes and printing
   which ids the drawn mask holds.
2. The plane addressed on screen is a **stored page** of the input stack (R1's `ZRead`), but the label stack holds the
   **measured** planes only (V4), so page *k* of `_labels` is not plane *k* whenever a range or stride was used. The
   mapping is V4's `read_plane_indices`.
3. Mask edits: `review/persistence/mask_edits.py` (`MASK_EDITS_FORMAT_VERSION = 1`, line 63; a newer file is refused
   by `_read_doc`, 99–100, with `EditsFormatTooNew`) stores ops `add` / `redraw` / `delete` / `merge` / `paint`
   addressed by `(fov, timepoint)` only; `review/domain/mask_edits.py::apply_mask_edits` (413) applies them to a 2-D
   frame (`rasterise_polygon` takes a 2-D shape; the RLE is row-major 2-D). Applied to a 3-D label image an op either
   raises or — for `delete`/`merge`, which are id operations — acts on every plane. The tracker's §3 table (line 391)
   records the silent version: "an edit to label 7 on one plane marks label 7 on every plane".
4. **Who edits.** Segmentation's tool row (`review/features/preview/panel_view.py:162–232`) holds `Delete cell`
   (curation: marks `Included=0` by id), `Crop cells` (curation by centroid) and `Edit ▾` (crop/reset). None of these
   writes a mask edit; the only writer of `mask_corrections.json` is the Tracking editor
   (`review/features/tracking/controller.py:1183 apply_mask_ops`, 1201 `append_ops`), and V10's interim refusal keeps
   volume and tracking apart until K4. So §6.13's "Edit notice, volume run" strings split: the **delete** and
   **armed** notices belong to Segmentation's curation tools now; the **reshape** and **split refusal** notices belong
   to the mask editor, which reaches volume datasets only with K. This row builds the domain rules and strings for
   all four and wires the two Segmentation can use (contradictions list).

**Change.**

1. `review/data/frame_load.py::load_mask_array` gains the view: in a volume dataset (the `z` block's `handling ==
   "volume"`), it reads the `_labels` page for the shown plane through `read_label_frame(archive, member,
   plane=stored_index)` (V4) — or through R1's door with a `ZRead` plane if the door reads label members (one or the
   other; the implementer picks the one H7's `ALLOWED` roster already admits and says which). A plane the run did not
   measure returns `None` with a reason, which R16's `not measured` chip already shows (no outlines).
2. `review/data/mask_source.py::mask_signature` (146): the signature includes the plane for volume datasets, so the
   renderer's cache (`renderer.py:359–366`) cannot return plane 5's outlines for plane 6. `edit_frame_mask` (137)
   gains `plane: int | None = None` and passes it to the source.
3. **Show under Whole volume (§6.14, §6.16).** `review/domain/z_view.py` (R's module): `chip_text` for a volume
   dataset gives `Plane 6 of 11 · measured as a whole volume` on a plane; `Show` opens on `Plane` (R2's default
   for an every-plane run); a projection is look-only with **dashed** outlines of each cell's footprint (the mask
   drawn under a projection is the union of footprints, computed from the label stack, cached per field); Stage
   offers all options on a plane, because a plane view is measured data. These are R4's rules with the volume
   branch filled in; R4's tests gain the volume cases.
4. **Mask-edit format 2.** `review/persistence/mask_edits.py`: `MASK_EDITS_FORMAT_VERSION = 2`; an op may carry
   `plane_index` (the **stored page** index, an int; §10.1's JSON rule — indices, not numbers). `_check_op` (123)
   accepts it on `add`, `redraw`, `paint` (pixel operations, which need a plane in a volume dataset) and on `delete`
   (optional: absent means every plane). `_write` writes `format_version: 2` **only when the file holds an op with
   `plane_index`**, so a 2-D dataset's file stays readable by an older build, and an older build refuses a volume
   file with its existing `EditsFormatTooNew` instead of mis-applying it. Version-1 files read as today.
5. `review/domain/mask_edits.py`:
   - `apply_mask_edits(frame, ops, *, plane_indices=None)`: for a 3-D frame, a pixel op is applied to the page whose
     stored index equals its `plane_index` (via *plane_indices*); a pixel op with no `plane_index` on a 3-D frame is
     refused (`op_problem` names it) rather than guessed; `delete` without a plane and `merge` act on every plane.
   - `split_check(frame_after, label) -> bool`: True when the label's voxels are no longer one 26-connected component
     (`scipy.ndimage.label` with a full structuring element on the label's crop). An edit that would split a cell
     is refused with `This would split cell 41 into two objects. Erase it on every plane, or delete it.`
   - `label_high_water` already works on any array; check it.
   - The four strings live with R's other Z strings in `review/domain/z_view.py` (`edit_notice(plane, planes)`,
     `delete_notice(first, last)`, `reshaped_notice(cell, plane)`, `split_refusal(cell)`), as text the tests read.
6. Segmentation's `Delete cell`, armed in a volume dataset on a plane, shows `Editing plane 6 of 11. A cell here is one
   object through its planes.`; a delete reports `Delete removes the cell from every plane (4 to 8).` with the cell's
   first and last **plane numbers** (`plane_number` of the stored indices its voxels span — read from the label
   stack, not from the CSV, so a cell's `z_extent_planes` and the notice cannot disagree). Under a projection the
   tools are disabled with `Switch Show to Plane to edit.` (§6.13). Curation itself is unchanged: an override is
   keyed by `(well, fov, timepoint, nucleus_id)`, and a volume run has one row per 3-D cell.
7. The reshape notice and the re-measure it promises (`Volume and Z extent re-measured.`) need a volume re-measure in
   Tracking's `_remeasure_reads.py`; that is K's caller. This row provides the strings and `split_check`, and the
   K row that lifts volume × tracking wires them (named in the contradictions list so it is not lost).

**Tests.** New `tests/test_zstack_mask_planes.py` (pure, except the one builder test):
- `test_the_mask_follows_the_plane` — two cells on different planes; for each stored plane assert the ids
  `load_mask_array` returns, by value (the fixed-page reading returns the same ids for both);
- `test_a_strided_run_maps_planes_through_the_indices` (label stack of pages `[0, 2, 4]`; plane 4 → page 2; plane 3 →
  `None`, not measured);
- `test_the_signature_changes_with_the_plane`;
- `test_a_pixel_op_lands_on_its_plane_only` and `test_delete_without_a_plane_clears_every_plane`;
- `test_a_pixel_op_without_a_plane_on_a_volume_is_refused`;
- `test_split_check_refuses_an_erase_that_cuts_a_cell_in_z` (erase the middle plane of a three-plane cell: refused
  with the sentence; erase an end plane: accepted);
- `test_format_2_is_written_only_when_an_op_has_a_plane` and `test_a_version_1_file_reads_as_before`;
- `test_the_delete_notice_names_the_cells_planes` (driving Segmentation's real `Delete cell` on a light ctx built as
  R5's tests build it; assert the notice text);
- `test_edit_tools_are_disabled_under_a_projection_with_the_reason`.

**Wrong implementation.** (a) Always writing `format_version: 2`: every V5 test passes, and every 2-D dataset becomes
unreadable to an older build — the format-2 test asserts a 2-D file stays at 1. (b) Mapping the plane by position
instead of through the indices: right for a full-range run; the strided test sees it. (c) `split_check` with 6-
connectivity: a cell whose planes touch only diagonally is reported split; build the accepted case so that a
diagonal neighbour exists.

**Break it.** In a worktree of HEAD drop the plane from `mask_signature` → `test_the_signature_changes_with_the_plane`
fails (and in the app, stale outlines). Make `_write` always write 2 → the format test fails naming the version.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_mask_planes.py tests/test_zstack_segmentation.py`
and the existing mask-edit tests (`grep -rln "mask_edits\|mask_source\|effective_mask" tests/`, fast-lane files;
any `slow` file there run alone with `-m ""`), plus `ALLWELL_TEST_WORKERS=1 scripts/test.sh --ui` if the chip or the
tool row's layout changed.

**Docs.** ARCHITECTURE.md: the mask-edit format 2 (the key, the write-only-when-needed rule, what an old build does),
the plane mapping, the split rule. README_WellViewer.md: Segmentation on a whole-volume dataset (Show, the chip,
dashed footprints on a projection, what Delete does).

**Review.** The older-build compatibility rule; that no pixel op is ever applied to a guessed plane.

**Files.** `review/data/frame_load.py`, `review/data/mask_source.py`, `review/data/effective_mask.py` (passing the
plane through `effective_frame`), `review/persistence/mask_edits.py`, `review/domain/mask_edits.py`,
`review/domain/z_view.py`, `review/features/image_browser/review_image/renderer.py`,
`review/features/preview/panel_view.py` (the notices), `tests/test_zstack_mask_planes.py`.

#### V6 — Cell crops in a whole-volume dataset show the cell's own centre plane

Must land first: **V4** (stacked labels and plane indices), **R7** (`load_cell(..., z_view=)`, explicit at every
caller, `tiles_note`), and **V3** for the shared centre-plane rule (one function, below). V5 helps (the plane-aware
`load_mask_array`) but is not required if this row reads the mask page through V4's `read_label_frame(plane=)`.

**Reproduce first.**

1. `review/data/cell_crop.py::load_cell` (112–154) loads each channel and the mask, then refuses `arr.ndim != 2` or a
   shape mismatch (148). On a V4-written volume dataset after R7, the image arrives as one measured view — for a
   volume run R1's `measured` has no single plane to resolve to (the run measured every plane), so either the door
   returns a projection or R1 resolves `measured` to a default plane; and the mask arrives as page 0 of the label
   stack. Print which plane each half came from for a cell on planes 4–8: they disagree, and the outline drawn by
   `outline` (76) is of a different slice from the pixels.
2. The Cell Browser does not use `cell_crop` (`review/features/image_browser/cell_browser/worker.py:24
   compose_cell_rgb` reads frames itself, `spec_R.md` R7 point 2). The tracker lists only `cell_crop.py`; both must
   change or the two tile surfaces disagree (contradictions list).
3. **"Or its projection" against §6.1 and §9.** The tracker row says "a cell's own centre plane, or its projection".
   §6 (line 597 of the tracker) rules that cell tiles "always show the measured image: in a volume run the cell's own
   centre plane", and §9 defers "a plane choice on cell tiles". So this row builds the centre plane only, and the
   projection is not offered (contradictions list).

**Change.**

1. **One centre-plane rule.** `pipeline/zstack_quantify.py::cell_centre_plane(labels_stack, label, plane_indices)
   -> int`: the voxel-mean Z of the cell on the **measured** axis, rounded half up, mapped through *plane_indices* to
   the stored page index. V3's focus-on-the-centre-plane calls the same function, so the plane a tile shows is the
   plane the cell's focus was measured on. Qt-free; Review imports it (Review already imports
   `pipeline.shape_features`).
2. `review/data/cell_crop.py::load_cell`: in a volume dataset (the `z` block), read the field's label stack once
   (cached in the frame cache under the field's key — one stack decode per field, not per tile; measure it on an
   11 × 2048² field and write the figure in the docstring), find the cell's centre plane with `cell_centre_plane`,
   then load every channel at that plane through R1's door (`ZRead` plane) and take that page of the labels for the
   outline. The `ndim`/shape check stays. A cell whose id is not in the stack returns the existing `problem` text
   naming the cell.
3. `review/features/image_browser/cell_browser/worker.py::compose_cell_rgb`: the same, through the same helper
   (`cell_crop.volume_plane_for(ctx, well, fov, tp, nucleus_id) -> int | None`, named at the end), so the two
   surfaces share the rule without moving the Cell Browser onto `cell_crop` (R7 declined that refactor).
4. The identity token: R4's `label_token` gains the volume form `Z:center 6/11` (§6.16, "a volume tile carries
   `Z:center 6/11`"), plane number and depth from the stack's indices. `tiles_note` (R7) for a volume dataset:
   `Tiles show each cell's centre plane.` (proposed, named at the end).

**Tests.** New `tests/test_zstack_cell_crop.py` (pure, small TIF archives written with V4's writer):
- `test_the_crop_and_its_outline_come_from_the_cells_centre_plane` — the fixture where right and wrong differ: a
  cell on planes 4–8 whose intensity differs per plane (plane *k* holds value 10·k) and whose shape differs per plane;
  assert the crop's pixel value is 60 (plane 6) and the outline equals the plane-6 slice's outline, both by value;
- `test_the_centre_plane_rounds_half_up_and_maps_through_the_indices` (a cell on measured planes 1–2 of stored
  `[0, 2, 4, 6]` → stored 4);
- `test_the_cell_browser_and_the_popup_agree` (both entry points on one cell: the same plane);
- `test_the_field_stack_is_decoded_once_for_many_tiles` (count `read_label_frame` / door calls over 10 tiles of one
  field);
- `test_the_tile_token_reads_center` (`Z:center 6/11`).

**Wrong implementation.** The middle plane of the **stack** instead of the cell's own centre: right for a cell
centred in the stack; the 4–8 fixture in an 11-plane stack (stack middle is 5, cell centre is 6) sees it. A max
projection with the centre plane's outline: the crop's value test sees it (80, not 60).

**Break it.** In a worktree of HEAD replace `cell_centre_plane` with `depth // 2` → the first test fails with 50
instead of 60. Drop the cache → the decode-count test fails.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_cell_crop.py tests/test_zstack_cell_tiles.py
tests/test_zstack_volume_measure.py` and the existing cell-crop and Cell Browser tests (`grep -rln "cell_crop\|
compose_cell_rgb" tests/`, fast-lane files).

**Docs.** ARCHITECTURE.md: the centre-plane rule and its one function, shared by focus and tiles. README_WellViewer.md:
Cell Browser and the Scatter popup on a whole-volume dataset.

**Review.** One rule, two surfaces; the per-field cache's memory.

**Files.** `pipeline/zstack_quantify.py`, `review/data/cell_crop.py`,
`review/features/image_browser/cell_browser/worker.py` (not in the tracker's list), `review/domain/z_view.py`,
`tests/test_zstack_cell_crop.py`.

#### V7 — Spatial in three dimensions, in µm, with a `Distances` 2-D / 3-D choice

Must land first: **V3** (`centroid_z_um`, `centroid_z_index`, voxel-mean `shape_centroid_row/col`), **S4** (the
acquisition record's pixel size), **R13** (the page's Data/Details line, where the mode is stated). **A user
decision is needed before code** (CLAUDE.md §7.11): which of the page's computations become 3-D. The spec below
states the recommendation and each exclusion's own reason; the orchestrator puts the question before the row is
started.

**Reproduce first.**

1. `review/domain/spatial_compute.py::_as_points` (35–40) raises for anything but `(N, 2)`; every metric goes through
   it. `review/features/spatial/collect.py::position_columns` (42–53) returns the nanowell well frame in µm or
   `shape_centroid_col` / `shape_centroid_row` in **pixels** — so even a 2-D run with a recorded pixel size is
   analysed in px, and a Z position in µm cannot be combined with XY in px.
2. Which computations are dimension-agnostic once handed `(N, 3)` points in one unit — check each by reading and with
   a three-line call on random `(N, 3)` points after relaxing `_as_points`:
   - `nearest_neighbour_distance` (77), `knn_mean_distance` (101): `cKDTree` queries; agnostic.
   - `local_density` (122): `k / (π · d_k²)` — an **area** density; in 3-D the honest formula is
     `k / (4/3 · π · d_k³)`, cells per µm³. Not agnostic: the formula and the unit change.
   - `_dbscan` (266), `_single_linkage_cut` (314), `detect_colonies` (344): neighbourhood queries; agnostic, with `eps`
     a multiple of the median NND, which is then the 3-D NND.
   - `ripley_l` (173): needs the study region's area and an edge correction; 3-D needs a volume and a slab
     correction (the stack is shallow, so most neighbourhoods are cut by the top and bottom). Not agnostic.
   - `colony_stats` / `_hull_area` (419, 455), `_distance_to_hull_edge` (523), `intra_colony_geometry` (550),
     `radial_profile` (690): planar geometry (convex hull area, radial rings). Not agnostic.
3. §6.13: `Distances` (`2-D` / `3-D`) on the band after `Level`, whole-volume datasets only; disabled with
   `3-D distances need the Z step, which is not recorded.` The band's specs are
   `review/features/spatial/controls.py:279–310`.

**Change** (the recommendation; each "stays XY" has its own reason, §7.11 #3).

1. `review/features/spatial/collect.py`: `position_columns` gains the 3-D case — when the dataset is a volume run and
   the mode is 3-D, positions are `(x, y, z)` in µm: `shape_centroid_col × x_um`, `shape_centroid_row × y_um` (the
   pixel size from `util.acquisition_record` per timepoint, S4), `centroid_z_um` (V3). Returned unit `"µm"`, and
   `field_ids` keeps each field separate exactly as for px (µm here are per-field, not a well frame — the docstring
   says so, because `field_ids` today treats µm as "one frame already": that assumption holds for the nanowell well
   frame only, so it is keyed on the column, not on the unit). 2-D mode is unchanged (px, as today).
2. `review/domain/spatial_compute.py`: `_as_points` accepts `(N, 2)` or `(N, 3)`; `local_density` uses the sphere
   volume for 3 columns and its docstring and the metric's unit label say `cells per µm³`; neighbour metrics and
   colony detection take 3-D as is. **Stays XY, with the reason written beside each:** Ripley's L (its edge
   correction is for a plane; a slab correction is new statistics, not a port), hull area and distance to hull edge
   and intra-colony geometry (a convex hull in 3-D is a volume and the page's metrics are named as areas), radial
   profile (rings about a well centre are a plate-geometry question). In 3-D mode these are computed on the XY
   columns and the Details line says `Ripley, colony area and the radial profile are measured in X and Y.`
   (proposed, named at the end).
3. `review/features/spatial/controls.py` and `state.py`: `Distances` segmented control (`2-D` / `3-D`), bound to
   `spatial.distances`, placed after `Level`, `visible` only on a whole-volume dataset (the `z` block), `disabled`
   with §6.13's sentence when the Z step or the pixel size is missing (the sentence names the Z step; when it is
   the pixel size that is missing a second sentence is needed — contradictions). Default `3-D` when available.
   The control is a removable-feature-safe spec like the others, and the state field is session-saved like
   `level`.
4. R13's line on the page states the mode (`3-D distances, µm` / `2-D distances, px`).

**Tests.** New `tests/test_zstack_spatial3d.py` (pure compute plus one test through the band's real store):
- `test_nearest_neighbour_uses_z` — the fixture where right and wrong differ: three cells, A and B 2 µm apart in XY
  and 10 µm apart in Z, A and C 5 µm apart in XY at the same Z; assert A's NND is 5.0 in 3-D and 2.0 in 2-D;
- `test_density_in_3d_is_per_cubic_micron` (a lattice with known spacing; assert the value);
- `test_xy_pixels_are_scaled_by_the_recorded_pixel_size` (assert the µm coordinates by value with `x_um != y_um`);
- `test_3d_positions_stay_within_their_field` (two fields with overlapping coordinates: no cross-field neighbour);
- `test_ripley_stays_xy_in_3d_mode` (the same result as 2-D mode, asserted equal);
- `test_distances_shows_only_on_a_volume_dataset_and_is_disabled_without_a_step` (driving the band's store; the
  reason text).

**Wrong implementation.** Z in µm with XY in px (no scaling): the NND fixture is built in pixels with
`x_um = 0.5`, so an unscaled XY gives a different number. Treating µm positions as one frame (today's `field_ids`
rule): the two-field test sees it.

**Break it.** In a worktree of HEAD drop the Z column from `position_columns` → `test_nearest_neighbour_uses_z` fails
with 2.0. Keep `π · d²` for 3 columns → the density test fails.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_spatial3d.py` and the existing Spatial tests
(`grep -rln "spatial_compute\|features.spatial" tests/`, fast-lane files), and `--ui` for the band.

**Docs.** README_WellViewer.md: Spatial on a whole-volume dataset — the `Distances` choice, what is 3-D and what
stays XY, the units. ARCHITECTURE.md: `spatial_compute`'s dimension rule and the per-field µm positions.

**Review.** That every metric's unit label matches the mode; that 2-D datasets are untouched.

**Files.** `review/domain/spatial_compute.py`, `review/features/spatial/collect.py`,
`review/features/spatial/controls.py`, `review/features/spatial/state.py`, the Spatial controller if it passes the
mode, `tests/test_zstack_spatial3d.py`.

#### V8 — The volume columns reach the property pickers, Multivariate, size classes and the debris gate

Must land first: **V3** (the three columns in the shape catalogue, `VOLUME_COLUMNS`, the widened `is_shape_column`).
**A user decision is needed before the gate and size-class half** (CLAUDE.md §7.11 #2): in a whole-volume dataset,
does the debris gate's area bound and the size-class rule judge the footprint area (what the 2-D numbers meant) or
the volume? The recommendation and its reason are below; the orchestrator puts the question first.

**Reproduce first.**

1. The pickers find shape columns by catalogue: `review/data/data_loading.py::detect_shape_features` (454–467) returns
   `[c for c in sfc.ALL_COLUMNS if c in present]`, and `review/core/channel_state_controller.py:154` puts that list
   in `ctx.state.channel.shape_features`; Multivariate's `review/features/multivariate/collect.py` reads the same
   (`detect_shape_features`, ~222) and labels a column through `is_shape_column` → `shape_column_label` (47–49). So
   **once V3 adds the three columns to `ALL_COLUMNS` and widens `is_shape_column`, they appear in every picker with
   no change here.** Confirm on a CSV fixture holding the three columns before writing anything: the work left is
   units, labels and the two gates, not discovery (contradictions list: the tracker's file list assumes otherwise).
2. The debris gate: `review/domain/qc_params.py` gates on the first present of `AREA_COLS = ("shape_area",
   "area_px")` (30, used at 354). Size classes judge `size_classes.area_column` (192), the same tuple, and print
   their bounds as circle diameters (`diameter_um`, 301; used at 311–315). After V3 both columns hold the
   **footprint** area in a volume run, so the gate runs and means "seen from above". A one-plane fragment of a large
   flat cell and a whole small round cell can have the same footprint.
3. `AREA_COLS` is also the nanowell cell-area column (`review/features/nanowell/collect.py:564`) and the population
   gate's (`review/data/population_gate.py:76–78`); those must not change meaning.
4. The QC bound boxes and their labels (`review/features/qc/controls.py:93`, `BOUNDS` at 123) name pixels; a volume
   bound would need `µm³` or `voxels`.

**Change** (recommendation: the volume judges size in a whole-volume dataset).

1. `review/domain/qc_params.py`: `SIZE_COLS = ("volume_um3", "volume_vox", *AREA_COLS)` and `size_column(columns)
   -> str | None` (first present); the gate's size bound reads `size_column` instead of `AREA_COLS` (354). Only a
   volume run's table has the first two, so a 2-D dataset is untouched, and `AREA_COLS` itself (nanowell, population
   gate) is unchanged. Reason, written beside the tuple: debris is judged on how much of a cell there is, and in a
   volume run the volume is that measure; the footprint stays available as `Area` in every picker.
2. `review/domain/size_classes.py::area_column` → reads `qc_params.size_column`; the bound text for a volume column
   is a sphere diameter: `diameter_um_from_volume(volume_um3) = (6 V / π)^(1/3)` (`≈ 4.2–7.8 µm`), and for
   `volume_vox` the bound is shown in voxels with no diameter (there is no scale).
3. `review/features/qc/controls.py`: the area bounds' labels and tooltips read the unit of the column the gate will
   use (`Min size (µm³)` / `(voxels)` / today's px wording), from `size_column` of the loaded table; the saved bound
   values are per dataset already (`pipeline_info.json`'s `qc_options`), so no migration — but a bound restored from
   a 2-D sidecar onto a volume dataset is in the wrong unit: it is shown disabled with the sentence `These bounds were
   set in pixels for a 2-D run.` (proposed, named at the end) until edited.
4. Labels and units for the pickers: `pipeline/shape_features.py`'s catalogue entries (V3) carry `label` `Volume`,
   `Z centre`, `Z extent` and kinds whose unit the axis label shows (`µm³` / `voxels`, `µm` / `plane index`,
   `planes`). Check `review/data/metric_labels.py:179–214` renders a unit for these kinds; add the three kinds there
   if it keys units on kind.
5. Multivariate: `z_extent_planes` is an integer count and `centroid_z_*` is a position; position columns are
   excluded from Multivariate's default feature set the way the XY centroids are (check how
   `shape_centroid_row/col` are treated there and do the same for `centroid_z_*`; say what was found).

**Tests.** New `tests/test_zstack_volume_columns.py`:
- `test_the_three_columns_reach_the_shape_pickers` (a loaded-table fixture through `detect_shape_features` and the
  channel controller's population step; assert the three labels in the picker's Shape section);
- `test_the_debris_gate_judges_volume_in_a_volume_table` — the fixture where right and wrong differ: two cells with
  equal `shape_area` and volumes 50 and 500 µm³, a min bound of 100; assert cell 1 fails and cell 2 passes (an
  area-judged gate passes or fails both);
- `test_a_2d_table_is_gated_on_area_as_before` (unchanged result);
- `test_size_class_bounds_print_sphere_diameters` (assert the text for a known volume);
- `test_nanowell_and_population_gate_area_columns_are_unchanged` (they still read `AREA_COLS`);
- `test_a_pixel_bound_on_a_volume_dataset_is_disabled_with_its_reason`;
- `test_centroid_z_is_not_a_default_multivariate_feature`.

**Wrong implementation.** Adding the volume columns to `AREA_COLS` itself: the gate test passes, and nanowell /
population-gate meanings silently change — the unchanged-columns test catches it. Labelling volume bounds with
circle diameters: the diameter text test catches it.

**Break it.** In a worktree of HEAD revert the gate to `AREA_COLS` → the volume gate test fails naming the two
cells' pass flags. Revert `area_column` → the size-class diameter test fails.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_volume_columns.py` and the existing QC, size-class,
Multivariate and channel-state tests (`grep -rln "qc_params\|size_classes\|multivariate\|channel_state_controller"
tests/`, fast-lane files), and `--ui` if the QC bound labels' widths change.

**Docs.** README_WellViewer.md: the QC debris gate and size classes on a whole-volume dataset (volume, its unit, the
diameter), and the three columns in the picker list. ARCHITECTURE.md: `SIZE_COLS` against `AREA_COLS` and why.

**Review.** That `AREA_COLS`' other users are untouched; units on every surface that shows a bound.

**Files.** `review/domain/qc_params.py`, `review/domain/size_classes.py`, `review/features/qc/controls.py`,
`review/data/metric_labels.py` (if it keys units on kind), `review/features/multivariate/collect.py` (if position
columns are excluded by name), `tests/test_zstack_volume_columns.py`. The tracker's `review/data/data_loading.py` and
`review/core/channel_state_controller.py` need no change after V3.

#### V9 — smFISH in a whole-volume run: two count columns, each saying what it counts

Must land first: **V4** (stacked `_smfish` and `_labels`), **R9** (the smFISH page on a stack dataset), **H7** (the
worker's reader through the one reader), **V2** (the 3-D or per-plane filter that made `_smfish`). Serialise with V8
on `review/domain/metric_registry.py` / `review/data/metric_labels.py` if V8 touches them.

**Reproduce first.**

1. Counts are written by **Review**, not by the pipeline: `review/features/smfish/worker.py::_process_well` (36)
   reads each `_smfish` / `_labels` member pair with `tifffile.imread`, counts with
   `review/data/smfish_frames.py::spot_counts` (153–166), and `_write_counts_to_csvs` (140) writes the column
   `f"{channel}_smfish_count"` (306) into the per-well CSV. `spot_counts` is elementwise, so given two `(Z, Y, X)`
   arrays it already returns, per 3-D cell, the number of **voxels** above the threshold — §10.1's "stays the
   above-threshold count (voxels in a volume run)" and §8a Q34's first column, which counts a spot once per plane
   it appears on. But after H7 the worker reads **page 0** through `read_plane(…, 0)` (`spec_HS.md` H7's table:
   `worker.py:67, 73`), so on a volume dataset the count would silently be the first measured plane's. Reproduce
   with a two-plane fixture: H7's reading gives the plane-0 count; the whole stack gives the voxel count.
2. Nothing groups voxels into spots. Measured for this spec: `skimage.measure.label` on a multi-valued array keeps
   equal-value regions separate (`[[0 1 1 2 2 0]]` gives two components), so labelling `np.where(above, labels, 0)`
   gives connected spots **within** each cell in one call, with a spot that crosses a cell boundary cut at the
   boundary — each piece counted in its own cell.
3. The metric registry (`review/domain/metric_registry.py:51–58`) has one smFISH metric, `MetricDef("smfish_count",
   "smFISH Count", "count", True)`; `detect_smfish_channels` (`review/data/data_loading.py:445`) and
   `_METRIC_SUFFIXES` (59) know only `_smfish_count`; `column_gating_exempt` (84) exempts any `_<key>` of a
   `gating_exempt` metric.

**Change.**

1. `review/data/smfish_frames.py`:
   - `SPOT_CONNECTIVITY = 3` (full 26-connectivity in 3-D, 8 in 2-D) with its reason beside it: with anisotropic
     voxels a spot's planes touch diagonally as often as face-on, and face connectivity splits one spot into
     several;
   - `spot_counts_3d(smfish_stack, labels_stack, threshold) -> dict[int, int]`: per cell, the number of connected
     above-threshold components inside it (`skimage.measure.label(np.where((labels > 0) & (img > threshold),
     labels, 0), connectivity=SPOT_CONNECTIVITY)`, then each component's cell from one `ndi.maximum` /
     `find_objects` pass — no per-cell loop over the frame); `0` for a cell present with none, as `spot_counts` does.
2. `review/features/smfish/worker.py::_process_well`: in a volume dataset (the `z` block), read both members whole
   with `pipeline.zstack.read_stack` (H7's `ALLOWED` roster gains this one site with its reason: the count is defined
   over the whole cell); refuse a pair whose shapes differ by leaving the cell blank and counting the frame in the
   worker's failed tally (§7's "never computed" ≠ zero). Compute both `spot_counts` (voxels) and `spot_counts_3d`.
   `_write_counts_to_csvs` writes `<token>_smfish_count` and, in a volume dataset only, `<token>_smfish_spots3d`
   (§10.1). A 2-D dataset's write is byte-identical.
3. `review/domain/metric_registry.py`: `MetricDef("smfish_spots3d", "smFISH Spots (3-D)", "count", True)`.
   `_METRIC_SUFFIXES` and a `detect_smfish_spots3d_channels` (or a generalised `detect_smfish_channels(df,
   suffix=…)`) follow. `channel_supports_smfish` offers the new metric only where the column exists.
4. **Names and descriptions say which is which, and neither claims comparability with 2-D** (the row's own words).
   In a volume dataset the existing column's display label reads `smFISH Count (voxels)` through
   `review/data/metric_labels.py` (dataset-aware, the `MetricDef` label unchanged so `METRIC_BY_LABEL` and saved
   selections keep working), and R13's Details line for either metric carries `Counted in 3-D cells: voxels above the
   threshold, not comparable with a 2-D run's pixel count.` / `Connected spots in each 3-D cell, each counted once.`
   (proposed, named at the end).
5. The smFISH page's per-cell readout (R9) shows the two 3-D totals; the plane overlay marks only the shown plane's
   above-threshold pixels, and the page says the counts are of the whole cell (one proposed sentence, named at
   the end).

**Tests.** New `tests/test_zstack_smfish_spots3d.py` (pure, small archives from V4's writer):
- `test_a_spot_on_three_planes_is_three_voxels_and_one_spot` — the fixture where the two columns differ: one spot
  of one pixel on planes 2–4 inside one cell; assert `smfish_count == 3` and `smfish_spots3d == 1`;
- `test_diagonal_planes_join_into_one_spot` (spot pixels offset by one in X between planes: 1 spot at
  connectivity 3; a 6-connected implementation gives 2);
- `test_a_spot_across_a_cell_boundary_counts_in_each_cell`;
- `test_a_cell_with_no_spot_is_zero_and_a_mismatched_pair_is_blank` (zero written for the first, blank for the
  second);
- `test_the_worker_reads_whole_stacks_in_a_volume_dataset` (through `_process_well`, the caller's sequence);
- `test_a_2d_dataset_writes_only_the_count_column_unchanged` (byte-identical CSV);
- `test_the_spots3d_metric_is_offered_only_where_its_column_exists` and `test_the_count_label_says_voxels_in_a_volume_dataset`.

**Wrong implementation.** Counting components over the whole frame and assigning each to the cell holding its first
voxel: right whenever no spot crosses a boundary; the boundary test sees it. 2-D connectivity per plane summed over
planes (spots per plane): equals the voxel count for one-pixel spots; the three-plane test asserts 1, not 3.

**Break it.** In a worktree of HEAD make the worker read page 0 in a volume dataset → the whole-stack test fails
with a count of 1 where 3 is asserted. Set `SPOT_CONNECTIVITY = 1` → the diagonal test fails with 2.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_smfish_spots3d.py tests/test_zstack_smfish.py
tests/test_one_image_reader.py` and the existing smFISH tests (`grep -rln "smfish" tests/`, fast-lane files; any
`slow` one alone with `-m ""`).

**Docs.** README_WellViewer.md: smFISH on a whole-volume dataset — the two columns, what each counts, why neither
compares with a 2-D run. ARCHITECTURE.md: the worker's volume branch, the connectivity rule, the new metric.

**Review.** The one-reader roster entry and its reason; that a 2-D dataset's CSV is unchanged.

**Files.** `review/data/smfish_frames.py`, `review/features/smfish/worker.py`, `review/domain/metric_registry.py`,
`review/data/data_loading.py`, `review/data/metric_labels.py`, `tests/test_one_image_reader.py` (the roster),
`tests/test_zstack_smfish_spots3d.py`. The tracker lists `review/features/smfish/` and `smfish_frames.py`; the
registry, the loader's suffix list and the label function are also needed (contradictions list).

## Names this section needs that §10.1 does not rule

| Proposed name | Row(s) | Why |
|---|---|---|
| `pipeline/classical_segment.py` (`segment_classical`, `segment_classical_3d`) and `pipeline/smfish_filter.py` (`SMFISH_LOG_KERNEL`, `apply_smfish_log`, `filter_volume`, `SMFISH_LOG_SIGMA_PX = 1.37`) | V1b, V1c, V2 | `process_microscopy.py` is at its line budget (3,004 / 3,005); both pieces are extended by section V, so they move out first. Both join the remote manifest |
| `pipeline/zstack_volume.py`: `VolumeScale(z_um, y_um, x_um)` (`.anisotropy`), `VolumePlan(volume_method, smfish_filter_z, scale, fallbacks)`, `plan_volume(args, record)`, `load_volume`, `correct_volume`, `segment_volume`, `process_volume_group`, `DEFAULT_VOLUME_METHOD`, `BUILT_3D`, `VOLUME_PEAK_FACTOR` | V1b, V1, V1c, V1d, V2 | The one place a volume run is planned and dispatched; the dicts are what V1c/V1d flip |
| `pipeline/zstack_quantify.py`: `quantify_volume`, `cell_footprints`, `cell_centre_plane(labels_stack, label, plane_indices)` | V1b, V3, V6 | Per-cell 3-D measurement outside the monolith; one centre-plane rule shared by focus (V3) and tiles (V6) |
| `pipeline/parallelism.py::volume_worker_cap(bytes_per_group, available=None)` | V1b, V1, V10 | One cap used by the run and by the form's preflight, so the two cannot disagree |
| Flags `--z_step_um`, `--pixel_size_um` (keyed) | V1b, V10 | The scale a volume run used must be in the digest; the form's *Z step (µm)* row needs a flag to send; filled from the record when absent |
| `z` block keys `pixel_size_um`, `blank_reduction` (`"mean"`), `smfish_sigma` (`[z, y, x]`), and V1b's interim `outputs: "none"` (removed by V4) | V1b, V2, V4 | What the run used, stated in the artifact |
| Fallback `reason` value `"no pixel size"` | V1b | Anisotropy needs the XY pixel size as well as the Z step |
| Field-record key `seeds_outside_mask` | V1d | The seeded watershed's dropped seeds, visible in the artifact and not only in the log |
| Per-cell column `qc_touches_z_end` | V3 | A cell cut by the first or last measured plane, kept apart from the XY border column |
| `pipeline/shape_features.py`: `VOLUME_KEYS`, `VOLUME_COLUMNS`; `is_shape_column` widened to prefix **or** membership | V3, V8 | §10.1's unprefixed column names must count as shape columns without changing the prefix rule for every other caller |
| `pipeline/io.py::save_volume_overlay`, and `_safe_imwrite_stack` only if S1's `write_stack` is not atomic | V4 | The overlay as a max projection with every footprint outlined; atomic stack writes |
| `review/data/effective_mask.read_label_frame(..., plane=None)` and its refusal `"<member> is a stack of <n> planes; this view reads one plane."` | V4, V5 | The stored-page plane contract for label stacks |
| `pipeline/cellpose.py::segment_volume`; constant `Z_VOLUME_NEEDS_STEP` (`Whole volume needs the Z step. Enter it in Z step (µm).`); refusal `Cellpose segments the whole volume in 3-D; plane linking is not offered for it.` | V1 | Shared by CLI and card |
| `pipeline/stardist.py::segment_seeded_volume` | V1d | The 3-D seeded watershed |
| Run-log sentences `Z step 0.5 µm entered; the acquisition record says 0.4 µm.`, `Whole-volume images are not written yet.` (V1b only) | V1b | Not in §6.13 |
| Mask-edit op key `plane_index` (stored page index), `MASK_EDITS_FORMAT_VERSION = 2` written only when an op carries it; `review/domain/mask_edits.split_check`; `review/domain/z_view` functions `edit_notice`, `delete_notice`, `reshaped_notice`, `split_refusal` | V5 | Per-plane edits, versioned so an older build refuses rather than misapplies |
| `review/data/cell_crop.volume_plane_for(ctx, well, fov, tp, nucleus_id)`; `tiles_note` volume text `Tiles show each cell's centre plane.`; token `Z:center 6/11` (from §6.16) | V6 | Shared by the Cell Browser and the Scatter popup |
| Spatial state `spatial.distances`; Details sentence `Ripley, colony area and the radial profile are measured in X and Y.`; a second disabled sentence for a missing pixel size | V7 | §6.13 names only the Z step's sentence |
| `review/domain/qc_params.SIZE_COLS`, `size_column(columns)`; `size_classes.diameter_um_from_volume`; QC labels `Min size (µm³)` / `(voxels)`; `These bounds were set in pixels for a 2-D run.` | V8 | The gate and size classes judge volume in a volume dataset (pending the user's answer) |
| `review/data/smfish_frames.SPOT_CONNECTIVITY = 3`, `spot_counts_3d`; `MetricDef("smfish_spots3d", "smFISH Spots (3-D)", "count", True)`; display label `smFISH Count (voxels)` in a volume dataset; the two Details sentences and the page sentence of V9 | V9 | §8a Q34's two columns, each saying what it counts |
| Card rows and ids `analyze_z_step_um` (`Z step (µm)`, from §6.12), `analyze_z_volume_method` (proposed label `Volume segmentation`, values `3-D watershed` / `Each plane, linked`), `analyze_smfish_filter_z` (proposed label `smFISH filter`, values `3-D` / `Each plane`); form state `z_step_um`, `z_volume_method`, `smfish_filter_z` | V10 | §6 rules no words for the two choice rows |
| Interim refusals `Whole volume is not yet available with tracking.` / `Whole volume is not yet available in nanowell mode.` (CLI and card) | V10 | §8a Q37's interim rule, narrower than P1's `Z_NOT_YET_WITH`; deleted by K4 / N7 |
| `analyze/z_volume_preflight.py::volume_cost_report(probe, opts, *, available, cpu_workers)` | V10 | Qt-free cost lines, modelled on `nanowell_input_report` |
| `pipeline/auto_threshold.py::read_sample_frame(zf, name, *, volume, plane_indices=None)` | V11 | One reading rule for the pipeline pass and Cell Gating |
| Test files `tests/test_zstack_link.py`, `test_zstack_volume.py`, `test_zstack_classical3d.py`, `test_zstack_seeded3d.py`, `test_zstack_smfish_filter.py`, `test_zstack_volume_measure.py`, `test_zstack_volume_outputs.py`, `test_zstack_cellpose3d.py`, `test_zstack_volume_card.py`, `test_zstack_auto_threshold_volume.py`, `test_zstack_mask_planes.py`, `test_zstack_cell_crop.py`, `test_zstack_spatial3d.py`, `test_zstack_volume_columns.py`, `test_zstack_smfish_spots3d.py` | all | §10.1's `test_zstack_*` rule; none clashes with sections P, I or R (`test_zstack_card.py`, `test_zstack_cell_tiles.py`, `test_zstack_smfish.py`, `test_zstack_segmentation.py` are theirs and are only extended here) |

## Contradictions with §7 or §8 found while reading the code

| Row | What the tracker says | What the code (or another decision) shows |
|---|---|---|
| V1b (and every V row touching it) | Files include `process_microscopy.py` | The file is at 3,004 lines against `PROCESS_MICROSCOPY_BUDGET = 3005`; no V row may add net lines there. V1b first extracts `_segment_classical` and the smFISH LoG (with `tests/test_labelfree_phase.py`'s import, since the facade test forbids re-exports); the volume path lives in new modules and `process_image_group` gains one dispatch line |
| V1b | One row produces a whole volume run | In 3-D, `regionprops_table` raises `NotImplementedError` for `perimeter`, `eccentricity` and `orientation` (scikit-image 0.24.0, measured), circularity is always on, `labels_touching_border` returns an empty set for `ndim != 2`, and `save_overlay` cannot draw a 3-D frame. V1b therefore writes intensity columns only and no images; V3 adds the shape/QC/focus columns and V4 the images. Until V4, Review cannot open a volume dataset's masks |
| V1b / V1 | Anisotropy is "the Z step" | Anisotropy is the effective Z spacing (recorded `z_step_um` × the run's `--z_step_every`) **divided by the XY pixel size**, so a missing pixel size blocks the 3-D options just as a missing Z step does. §6.13's sentences name only the Z step; a second reason is needed |
| V1b / V4 | `z_step_um` (§10.1, I rows: spacing between stored planes) | Everything 3-D uses the effective spacing; a written stack's own metadata holds the effective spacing, and the record keeps the stored one. Both are stated where written |
| V1c, V1d | Files include `process_microscopy.py`, `pipeline/zstack.py`, `pipeline/zstack_link.py`, `util/settings_digest.py` | After V1b these rows edit `classical_segment.py`, `stardist.py` and `zstack_volume.py`; the method key is already in the digest (V1b). They change the resolved default, so `main` writes the resolved method into the digest to keep an incremental run from mixing segmenters |
| V1d | `min_nucleus_area_px` | A 2-D area; in a volume it is compared with each nucleus's largest single-plane area so the number keeps its meaning. The user should confirm |
| V1d / Q33 | The linked option is "plane linking of both" | Linking cytoplasm labels by overlap is exactly where touching cells merge (the reason 3-D is the default). Linking only the nuclei and carrying each nucleus's id to its cytoplasm cell on every plane would avoid most merges in the linked option too. Not built; a question for the user |
| V1b / E7 | `min_iou=0.5` linking | Known failure shapes (split, merge, pole dropout where a nucleus's top plane has IoU < 0.5) are written in the docstring; E7 measures them. "Scored with E7" in V1c is satisfied by E7's row, not by V1c's |
| V2 | "The smFISH LoG filter … as one 3-D filter" | The 2-D kernel is not a Gaussian LoG: the best least-squares σ (1.37 px) leaves a residual of 47.7 against the kernel's energy of 140 (measured). A 3-D LoG's filtered values are on a different scale from the 2-D kernel's, so a threshold set on one does not transfer; and σ_z must be floored (0.5 planes) for fine XY / coarse Z. Files `background.py`, `flatfield.py` need no change; `empty_well.py` (P2's blank loader) does |
| V3 | "Edge focus with anisotropy" | The axial point-spread is several times the lateral one, so a 3-D edge width mixes the Z step into a number the plate-wide focus score compares across wells. The spec measures 2-D focus on each cell's centre plane instead. The user should confirm |
| V3 | Files `process_microscopy.py`, `field_quality.py` | `group_record` and `background_level` are already elementwise and correct in 3-D (checked); the work goes in `zstack_quantify.py` and `shape_features.py` |
| V3 / §10.1 | Columns `volume_um3`, `centroid_z_um`, `z_extent_planes` "join the shape catalogue" | The catalogue's rule is the `shape_` prefix (`is_shape_column`, used by Scatter, Spatial, Multivariate, metric labels, the registry); `review/features/tracking/inspector_compute.py:58` has its own prefix test. Widening by membership is additive; a stated border rule for Z (`qc_touches_z_end`) is a new column the user should confirm |
| V3 | — | `_quantify_image_group` writes `qc_region_area = 0.0` for a cell with no region (`process_microscopy.py` ≈1136), a computed-as-zero default that cannot fire in 2-D but must not start firing in 3-D; V3 pins `None` |
| V4 | Depends on V3; `label_frames` must "accept" stacks | No V3 code is used; V4 can land beside V3. `track_tables.label_frames` (1269) opens no member and already lists a stacked member; only `read_label_frame` changes |
| V5 / §6.13 | Edit notices for a volume run on Segmentation | Segmentation's tools (`Delete cell`, `Crop cells`, `Edit ▾`) are curation, not mask edits; the only mask-edit writer is the Tracking editor (`tracking/controller.py:1183, 1201`), which reaches a volume dataset only once K lifts V10's interim refusal. V5 builds the format, the per-plane apply, the split check and all four strings, and wires the delete and armed notices; the reshape notice and its re-measure (`Volume and Z extent re-measured.`) need the K row that lifts volume × tracking — it should name them |
| V6 | "A cell's own centre plane, or its projection" | §6 (tracker line 597) rules the centre plane only, and §9 defers a plane choice on tiles; the projection is not built. The Cell Browser does not use `cell_crop` (`cell_browser/worker.py:24`), so it must change too |
| V7 | "Spatial in three dimensions" | Neighbour distances, kNN and colony detection are dimension-agnostic once points are 3-D in one unit; local density needs a volume formula (cells/µm³); Ripley's L, hull area, distance to hull edge, intra-colony geometry and the radial profile are planar and are kept XY with reasons. Which become 3-D is the user's decision (CLAUDE.md §7.11). Also `field_ids` treats any µm positions as one frame, true only of the nanowell well frame |
| V8 | Files `data_loading.py`, `channel_state_controller.py`, `features/qc/` | Pickers discover columns through the catalogue, so after V3 they need no change. The real question is whether the debris gate and size classes judge footprint area or volume in a volume dataset — a user decision; `AREA_COLS` must not change because nanowell and the population gate read it |
| V9 | Files `smfish_frames.py`, `features/smfish/` | Counts are written by Review's smFISH worker, which after H7 reads page 0; it must read whole stacks in a volume dataset (an H7 roster entry). The metric registry, the loader's suffix list and the label function also change. `spot_counts` already counts voxels in 3-D |
| V10 | Depends on V1b; offers "the *Planes* range, and the every-nth-plane row" | P5 already builds both rows, visible for every handling but One plane. The card offers 3-D options built by V1c, V1d, V2 and a run whose images V4 writes, so it must follow all of them |
| V10 / §6.13 | Preflight sentence | Tracker line 644 reads `… Workers reduced from 8 to 3.`; line 924 (marked †) reads `… Wells in parallel reduced from 8 to 3 to fit memory.` The spec uses the latter; line 644 should be corrected |
| V10 | Words for the method and smFISH-filter rows | §6 rules none; proposed words are listed above for the user's approval |
| V11 | File `pipeline/auto_threshold.py` | Cell Gating's sampler (`review/data/auto_threshold.py:71–89`) must change with it or the two give different defaults on the same dataset, which `process_microscopy.py`'s own comment (≈740) says must not happen. After H4, both read page 0 of a volume run's stacks — the first measured plane — and report a clean sample |
| V1b (remote) | — | `settings_key_from_argv` cannot read the acquisition record, so a client-side key matches the host's only if the form sends `--z_step_um` / `--pixel_size_um` explicitly or the host canonicalises before keying; V1b canonicalises in `main` and V10's form sends the step it shows |
