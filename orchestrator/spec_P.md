### 10.6 Section P

Read against HEAD `3ea9067` (branch `claude/kind-hypatia-zqnzam`). Every row in section P is `open`; all eleven
are specified below. Line numbers are as of that commit. `pipeline/zstack.py` does not exist yet (S1 is open), so
every reference to `ZSpec`, `page_count`, `read_stack`, `read_plane`, `reduce_stack`, `best_focus_index`,
`plane_number` and `plane_index` is to the names §10.1 rules, which S1 builds.

Common to every row: tests run through `scripts/test.sh` only, with `ALLWELL_TEST_WORKERS=1` because several
workers share the container (§10.0), and the guard family of CLAUDE.md §2 runs as a set before the row is handed
back:

`ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_optional_returns_declared.py tests/test_no_unbound_names.py
tests/test_no_silent_except.py tests/test_safe_helpers_used_right.py tests/test_architecture_contracts.py
tests/test_layering.py tests/test_guardrails.py tests/test_complexity_ratchet.py tests/test_monolith_budgets.py
tests/test_stale_app_attrs.py tests/test_doc_version_sync.py tests/test_ctx_app_burndown.py` and `ruff check .`

Each spec's **Run** line names only what it adds to that.

#### P1 — The Z flags: parsed, validated, keyed, forwarded; page-0 wells kept and recorded; no mixed incremental

Must land first: **S1** (`ZSpec`, `page_count`). No other P row may land before it; P2–P11 all build on it.

**Reproduce first.**

1. `python -c "from pipeline.cli_args import build_parser; build_parser().parse_args(['--input_dir','a','--output_dir','b','--z_handling','max'])"` exits with `unrecognized arguments`. None of the four flags exists. `build_parser` is `pipeline/cli_args.py:48–676`.
2. `util/settings_digest.py`: `KEYED_ON` (lines 62–158) and `NOT_KEYED_ON` (166–240) name no `z_` key. `settings_digest` (256) skips a `None` value (the check at about line 474, before `_CANONICAL`), so adding four keys that default to `None` leaves every digest recorded so far unchanged. This is the property the whole row rests on; check it with a two-line script that digests a parsed default argv before and after.
3. The page-0 case (§8 Q5). Today a well measured from a multi-page member was read at page 0 (`pipeline/io.py:85 first_2d_plane`, called from `load_2d_gray_with_ceiling` at 128) and recorded under digest D0. Once `--z_handling max` joins the digest, D1 ≠ D0, so `pipeline/well_skip.py:173 finished_output` → `settings_record.well_settings_allow_reuse` (`pipeline/settings_record.py:83`) → `settings_match` (`util/settings_digest.py:489`) declines, and the well is recomputed. §8 Q5 says such a well keeps its numbers until *Redo it* (`--force` / `--force_wells`). So without this row's page-0 rule the binding decision is broken by the act of adding the flag.
4. **The tracker's "never mixes" is wrong against the code as it stands, for every setting, not only Z.** In `process_microscopy.py:1953 process_well_zip_task`, the incremental branch (2050–2075) sets the per-well `prior` to `None` when the recorded settings differ, recomputes every group, and then hands the rows to `merge_well_records` → `pipeline/io.py:858–970 merge_records_into_gz_csv`, in which an existing row wins on `(well, fov, timepoint, nucleus_id)`. So an incremental run under a changed setting writes a CSV in which every group that was already present keeps its old numbers and only new groups carry the new ones, and the well is then recorded under the new digest. Reproduce it before fixing anything: a scratchpad script that builds a two-field zip well, runs `process_microscopy.main` once, changes one keyed option (for example `--min_nucleus_area_px`), runs with `--incremental`, and prints the recorded digest and the first rows' values. The remote side has the same gap: `services/remote_staging.py:642 _done_here` passes `settings_key=None`, and `services/remote_fetch._materialize_incremental` merges. This row closes it for the Z keys (refuse, below); the general defect is reported in the closing list and is not this row's to fix.

**Change.**

1. `pipeline/cli_args.py`, a `Z stack` argument group placed before the tracking group (656): `--z_handling` (`choices=("max","mean","best_focus","plane","volume","planes")`, default `None`), `--z_plane_index` (int, default `None`), `--z_range_index` (str `A:B`, default `None`), `--z_step_every` (int, default `None`). The help text uses plane *numbers* only where a person reads them, and says the flags take 0-based indices. `planes` is in `choices` only so that it can be refused with a sentence rather than with argparse's list.
2. `pipeline/cli_args.py`, new `z_options_from_args(args, error) -> None`, modelled on `tracking_options_from_args` (678), called from `process_microscopy.main` beside the other `*_options_from_args` calls and from `settings_key_from_argv` (892) after `nanowell_options_from_args`, so the client derives the same key. It:
   - refuses `planes`: `Each plane separately is not available yet.`;
   - refuses `volume` until V1 lands, with the shared constant `Z_VOLUME_NOT_BUILT` (V-row work deletes it);
   - refuses `plane` without `--z_plane_index`, and `--z_plane_index` with any other handling;
   - refuses `--z_range_index` or `--z_step_every` without `--z_handling`;
   - parses `A:B` into a tuple `(A, B)` with `0 ≤ A ≤ B`, refusing anything else, and stores it back on `args` as the canonical string `"A:B"` so the digest sees one spelling;
   - refuses `--z_step_every < 1`, and normalises `1` to `None` the way `_count_thresholds` (703) normalises a default, so that "every plane" and "flag absent" are one digest;
   - refuses `--z_handling` together with `--track` or `--nanowell_format` with the shared constant `Z_NOT_YET_WITH` (`Z handling is not yet available with tracking or nanowell runs.`), because K0 and N1, not P2, own those readers (see the contradictions list). K0 and N1 each delete their half of the condition;
   - is a no-op when `--z_handling` is `None`.
3. `util/settings_digest.py`: add `z_handling`, `z_plane_index`, `z_range_index`, `z_step_every` to `KEYED_ON`, each with its written reason (each changes which pixels every measurement is made on). No `_CANONICAL` entry is needed once the parser canonicalises the range.
4. New `pipeline/zstack_record.py` (stdlib only at module scope, so `services/remote_fetch.py` and `services/remote_finished_wells.py` can import it without the imaging stack; it joins `services/remote_manifest.py` beside `pipeline/zstack.py`):
   - `Z_KEYS = ("z_handling", "z_plane_index", "z_range_index", "z_step_every")`;
   - `page0_settings_key(opts: dict) -> str`: `settings_key_for` of *opts* with the four `Z_KEYS` set to `None` — the key a run of today's build would have recorded for the same options, legacy aliases included;
   - `read_z_block(info_path) -> dict`: the sidecar's `z` block, `{"handling": None}` when absent or unreadable (§10.1);
   - `spec_of_block(block) -> tuple` and `z_conflict(recorded: dict, current_opts: dict, *, input_has_stacks: bool) -> str | None`: the sentence that refuses an incremental run, or `None`. A recorded handling of `None` against a current non-`None` handling conflicts only when the input has stacks (on a single-page input every handling reads the same pixels);
   - `merge_z_block(info_path, block: dict) -> None`: writes the run's block into `pipeline_info.json`, keeping `page0_wells` as the union of the prior list minus the wells this run measured and the wells this run kept. P1 writes `handling`, `plane_index`, `range_index` (a list `[A, B]` or `null`), `step_every` (`1` when unset, as §10.1's example shows a number) and `page0_wells`; P3 adds the rest of §10.1's keys.
5. `pipeline/well_skip.py:173 finished_output` gains a keyword `page0_key: str = ""`. When `well_settings_allow_reuse(..., settings_key)` declines but `page0_key` is non-empty and `well_settings_allow_reuse(..., page0_key)` accepts, the well is finished (the seal check below it still applies) and the function reports it as kept-at-page-0 through a new return-free channel: a `kept_page0: set[str] | None` keyword that it adds the label to. The page-0 key is passed **only** here — never into `incremental_for_well`, the fov checkpoint, or the incremental branch of `process_well_zip_task` — so a well is either kept whole or measured whole, never mixed (§8 Q5 keeps *wells*).
6. `process_microscopy.py`:
   - `main` (2595): call `z_options_from_args`; compute `page0_key = page0_settings_key(vars(args))` only when `args.z_handling` is set (otherwise it equals `settings_key` and means nothing); pass `z_spec=ZSpec.from_args(args)` in `shared_kwargs` (2733–2790; the dict is written out by hand, so the key is added there, not discovered).
   - `process_well_zips` (2332): the `output_exists` lambda at 2399 passes `page0_key` and a shared `kept_page0` set to `finished_output`; `--force` and `--force_wells` already bypass `output_exists`, which is what *Redo it* sends.
   - The incremental refusal: before any well is submitted, when `args.incremental` (or `--only_wells` with a prior output) is set, read `read_z_block` of the output's sidecar and of `args.incremental_prior_dir`'s when given (the carried blocks are already read at 2681–2685), and call `z_conflict` with `input_has_stacks` decided by `page_count` on the first image member of the first well; on a sentence, `parser.error`-style refusal (exit 2) naming both handlings and saying `Redo it` re-measures the plate. Refuse rather than redo: a redo inside an incremental run is exactly the merge of point 4 of *Reproduce first*.
   - After the run: a well in `kept_page0` whose first image member has `page_count > 1` is recorded in `page0_wells`; so is a well with an empty recorded digest (grandfathered by `settings_match`) under the same page-count condition; a well outside `--only_wells` keeps its earlier entry through `merge_z_block`'s union. Write the block with `merge_z_block` after `write_pipeline_info` (2523), which rewrites the sidecar and keeps only `USER_SIDE_BLOCKS`, so the order matters.
   - `process_image_group` (1151) gains `z_spec=None`, accepted and passed to `_load_image_group` (774), which accepts it and ignores it until P2. This is the "forwarded" half; P2 makes it act.
7. `services/remote_finished_wells.py:98 finished_here` mirrors the page-0 rule so a remote re-run does not upload a well the host would keep: a second key `page0_settings_key` of the parsed args (with `_key_either_way`'s alias treatment, lines 168–178), accepted by the same `well_settings_allow_reuse` test. It does not need to know the page count: it decides only "need not upload", and the host records `page0_wells`.

**Tests.** New `tests/test_zstack_cli.py`:
- `test_each_flag_parses_and_defaults_to_none`;
- `test_plane_needs_an_index_and_an_index_needs_plane`, `test_range_and_step_need_a_handling`, `test_range_is_parsed_inclusive_and_canonical` (`"2:8"`, `" 2 : 8"` give one canonical string; `"8:2"`, `"-1:3"`, `"a:b"` refused), `test_step_one_is_the_same_digest_as_no_step`, `test_planes_and_volume_are_refused_with_their_sentences`, `test_z_with_track_or_nanowell_is_refused`;
- `test_a_default_run_keeps_its_digest`: the digest of a default argv equals a literal recorded at HEAD `3ea9067` (computed once by the implementer on the base tree and written into the test with that provenance). The wrong answer here is a digest that moved.
- `test_settings_key_from_argv_applies_the_z_validation` (a refused z argv gives `None`).

`tests/test_reuse_is_keyed_on_the_settings.py`: an OTHER value for each of the four keys (lines 60–128); `test_no_pipeline_option_is_left_unclassified` (156) then passes. `tests/test_reuse_is_keyed_completely.py`: no edit needed for the contract itself (`REUSE_CONTRACTS["settings_record.well_settings_allow_reuse"]` is `dict(KEYED_ON)`), but add a contract row for `well_skip.finished_output`'s page-0 path saying which keys it ignores (the four `Z_KEYS`) and why (§8 Q5), so the "every key declines alone" test does not read the page-0 path as a hole.

New `tests/test_zstack_reuse.py`, built on a two-well zip input whose first image member is a three-page TIF written with `tifffile` (not a fixture that is single-page: on a single-page input the page-0 rule and a wrong "always reuse" rule agree):
- `test_a_page0_well_is_kept_and_listed`: run `main` with no `--z_handling`, then with `--z_handling max`; the second run does not recompute (the CSV's mtime and bytes are unchanged) and `pipeline_info.json`'s `z.page0_wells` is `["A01"]`.
- `test_redo_it_measures_the_kept_well`: the same with `--force`: the CSV changes and `page0_wells` is `[]`.
- `test_a_single_page_well_is_kept_and_not_listed`.
- `test_changing_the_handling_between_two_set_handlings_recomputes` (`max` then `mean`: not kept).
- `test_an_incremental_run_with_another_handling_refuses` (`max` then `--incremental --z_handling mean`: exit 2, the sentence names both, the CSV is untouched), and `test_an_incremental_run_from_page0_on_a_stack_refuses`, and `test_an_incremental_run_from_page0_on_single_pages_runs`.
- `test_only_wells_keeps_the_other_wells_page0_entry`.
- `test_the_remote_client_does_not_send_a_page0_well`: `finished_here` on the first run's output with the second run's argv lists the well.

These end-to-end tests run the real pipeline on tiny frames with the classical segmenter; keep frames at 64×64 so each `main` call stays well under a second.

**Wrong implementation.** (a) Joining the page-0 key into `settings_key` as an alias (`KEY_ALIAS_SEP`): every test of whole-well reuse passes, and an incremental run then accepts the page-0 record per field and mixes — `test_an_incremental_run_from_page0_on_a_stack_refuses` must reject it. (b) Listing every kept well in `page0_wells` regardless of page count — `test_a_single_page_well_is_kept_and_not_listed` rejects it. (c) Leaving the z keys out of `KEYED_ON` and passing them through `NOT_KEYED_ON`: `max` → `mean` is then "reused".

**Break it.** Delete the `page0_key` argument from the `output_exists` lambda: `test_a_page0_well_is_kept_and_listed` must fail with an assertion that the CSV was rewritten (the test's own message names the well). Then restore it and drop `z_conflict`'s call: `test_an_incremental_run_with_another_handling_refuses` must fail on the exit status.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_cli.py tests/test_zstack_reuse.py tests/test_reuse_is_keyed_on_the_settings.py tests/test_reuse_is_keyed_completely.py tests/test_a_remote_rerun_skips_finished_wells.py tests/test_remote_manifest.py`, then `python scripts/lane_needed.py remote` and, if it names files, `scripts/test.sh --remote` (remote_finished_wells is reached).

**Docs.** ARCHITECTURE.md: the reuse section (the settings digest and `finished_output`) gains the page-0 key, where it is used and where it is deliberately not, and the incremental refusal; the CLI table gains the four flags. README_WellViewer.md: the command-line flags, and one paragraph under re-running a plate saying a well measured before Z handling existed keeps its numbers until *Redo it*, and that an incremental run refuses a changed Z handling.

**Review.** That no default digest moved (the literal test). That `page0_key` reaches `finished_output` and nothing else (grep every caller of `well_settings_allow_reuse` and `incremental_for_well`). That the refusal happens before any well is submitted, so a refused run leaves nothing half-written. That `zstack_record.py` imports nothing beyond the standard library and `util/` at module scope, and is in the remote manifest. That no string says "Force".

**Files.** `pipeline/cli_args.py`, `util/settings_digest.py`, new `pipeline/zstack_record.py`, `pipeline/well_skip.py`, `pipeline/settings_record.py` (docstring only, if at all), `process_microscopy.py`, `services/remote_finished_wells.py`, `services/remote_manifest.py`, new `tests/test_zstack_cli.py`, new `tests/test_zstack_reuse.py`, `tests/test_reuse_is_keyed_on_the_settings.py`, `tests/test_reuse_is_keyed_completely.py`, `_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

#### P2 — Every frame a 2-D run loads is reduced by the handling

Must land first: **P1** (the flags, `z_spec` reaching `process_image_group`), **H7** (the one reader; this row's
helper is a caller of `pipeline.zstack.read_stack` / `read_plane` and joins no `tifffile.imread` roster), and
therefore **S1**.

**Reproduce first.**

1. Every pipeline load of an input frame ends in `pipeline/io.py:85 first_2d_plane`, which takes page 0 of a `(Z, H, W)` array (the `while arr.ndim > 2: arr = arr[0]` at the end). Show it with a scratchpad script: write a three-page TIF whose pages hold 1, 2 and 3 everywhere, call `pipeline.io.load_2d_gray_with_ceiling` on it, and print the mean (1.0). After this row, with `ZSpec("max", None, None)`, the same file must give 3.0, and with `None` still 1.0.
2. The image group: `process_microscopy.py:774 _load_image_group` loads the nuclear frame (about line 823) and each fluor frame (about 838) with `load_2d_gray_with_ceiling`, and measures `acquisition["sat_frac"]` and `["dyn_range"]` on the nuclear frame (827–831). It does not know which channel is phase; `process_image_group` (1151) has `phase_token` (1184) and calls `_load_image_group` at 1217 without it.
3. The blanks: `pipeline/empty_well.py:92 _load_image_source` → `load_2d_gray`; reached through `_load_capped` (188) → `_stacks_from_sources` (200) → `sample_empty_well_images` (225), which the background and flat-field builders call, and which `prepare_models` (740) reaches through `build_grouped_models(**kwargs)` from `process_microscopy.main` (the two calls at about 2839 and 2849).
4. The auto-threshold input frames: `pipeline/auto_threshold.py:273 _sample_one_well` reads a referenced phase frame from the input archive and takes `first_2d_plane` (about 303). The `[..., 0]` slices just below it (about 310 and 312) are H4's, not this row's. It is reached from `pipeline/auto_threshold_pass.py:156` with `referenced_channels=_referenced_channels(args)`.
5. **The tracker's file list is wider than this row can own.** It lists `pipeline/tracking.py` and `pipeline/nanowell_task.py` / `nanowell_tiles.py` / `nanowell_preview.py`, but K0 ("the raw nuclear image is read through the shared reader and reduced as the run reduced it", `pipeline/tracking.py`, `track_tables.py`, `tracking_launch.py`) and N1 ("this is also where a nanowell run reduces a stack in the 2-D modes", `nanowell_task.py`, `nanowell_tiles.py`, …) each claim the same readers and depend on P2. If P2 edits them too, three rows edit the same functions. This spec gives tracking to K0 and nanowells to N1/N6, and P1 refuses `--z_handling` with `--track` or `--nanowell_format` until they land, so neither path can silently read page 0 of a run that asked for a projection (CLAUDE.md §7: degraded output must not look like good output).
6. **`--phase_output reference` (the default) stops being true under a reduction.** `pipeline/output_images.py:201–217` skips archiving the phase channel's `_tophat` on the ground that the phase frame *is* the input member, and Review and the auto-threshold pass then read the input member. With a stack input the member is the whole stack and the run measured one chosen plane of it. This row records which plane (below) so that the readers can take the same one; the auto-threshold reader is fixed here, Review's is R1's.

**Change.**

1. `pipeline/io.py`, new `ReducedFrame` (frozen dataclass: `image: np.ndarray` float32 `YX`, `ceiling: float | None`, `sat_frac_planes: float | None`, `plane_index: int | None`, `planes_total: int`) and `load_2d_reduced(source, z_spec, *, phase: bool = False, focus_index: int | None = None, name: object = "") -> ReducedFrame`:
   - `z_spec is None` or `z_spec.handling is None`: exactly today's `load_2d_gray_with_ceiling` path (`first_2d_plane`), byte-identical, `plane_index=None`, `sat_frac_planes=None`; `planes_total` from the array read (1 for a 2-D member).
   - Otherwise read with `pipeline.zstack.read_stack` (a 2-D member comes back `YX`: then every handling returns that frame, `planes_total=1`, and a `plane` handling with `plane_index > 0` fails as a missing plane). `planes = z_spec.planes(depth)`; an empty list, or a `plane_index` / range end at or beyond `depth`, raises `ValueError` naming the member, the depth and the request in plane *numbers* (`plane_number`), so the FOV group fails loudly through the existing per-group error file rather than measuring something else.
   - `phase=True` under `max`, `mean` or `best_focus`: the phase stack's own `best_focus_index(stack, planes)`, that plane (§8 Q9); under `plane`: the named plane.
   - Otherwise `reduce_stack(stack, z_spec, focus_index=focus_index)`; under `best_focus` the caller passes the index chosen on the segmentation channel, and the function computes it itself only when none is passed.
   - `sat_frac_planes`: the largest per-plane `field_quality.saturated_fraction(plane, dtype_max=ceiling)` over `planes` — saturation before reduction (a mean of a clipped and an unclipped plane is not at the ceiling, and would read as unsaturated).
2. `process_microscopy.py:774 _load_image_group(..., open_image=None, *, z_spec=None, phase_token="")`:
   - the segmentation (nuclear) frame first; under `best_focus` take `focus = best_focus_index(...)` on its stack once (§10.1 rules it once per field and timepoint, on the segmentation channel), and pass it to every non-phase fluor channel;
   - each channel loaded with `load_2d_reduced(..., phase=is_phase_token(tok, phase_token))` (the helper `pipeline/output_images.py` already uses);
   - `acquisition["sat_frac"]` = the nuclear frame's `sat_frac_planes` when set, else today's call; `dyn_range` stays on the frame that is measured (the reduced one);
   - `acquisition["best_focus_plane_index"]` = `focus` under `best_focus` (P3 owns the record and the reader; it is put in `acquisition` here because `pipeline/field_quality.py:482 group_record` does `record.update(acquisition)`, which is how it reaches the field record), `acquisition["z_planes"]` = the nuclear member's depth, and, when a phase channel exists, `acquisition["phase_plane_index"]` = the plane it took;
   - `process_image_group` (1151) passes `z_spec` and `phase_token` through at 1217. Its other callers are tests (`test_a_zip_well_is_read_in_place`, `test_phase_passthrough`, `test_saturation_reads_the_cameras_ceiling`, `test_field_quality_is_wired_into_a_run`), which keep working through the defaults.
3. `pipeline/empty_well.py`: `_load_image_source(source, z_spec=None, phase=False)` calls `load_2d_reduced`; `_load_capped`, `_stacks_from_sources`, `sample_empty_well_images` and the two builders take a `z_spec=None` keyword and pass it down; `process_microscopy.main` passes `z_spec=ZSpec.from_args(args)` in the `prepare_models(**kwargs)` calls. **A blank under `best_focus` uses the mean of the considered planes**: a blank well has no nuclei, so "the sharpest plane of the segmentation channel" has nothing to be sharp on, and a mean is what a flat field or background estimate wants. §8 does not decide this; it is the orchestrator's question for the user before the row is handed out (listed at the end). A blank's phase channel follows the phase rule.
4. `pipeline/auto_threshold.py`: `estimate_thresholds_from_outputs(..., z_spec=None)` → `_sample_one_well(..., z_spec=None)`: the referenced input frame (only phase channels are referenced, `_index_input_frames` at 243) is read with `load_2d_reduced(BytesIO, z_spec, phase=True)`, which picks the same plane the run picked because the choice is a deterministic function of the same stack and planes. `pipeline/auto_threshold_pass.py:156` passes `z_spec=ZSpec.from_args(args)`.
5. Not here: tracking (K0), nanowell readers (N1, N6), the Playground and preview (P7), Review (R1).

**Tests.** New `tests/test_zstack_reduce_run.py`, on stacks whose planes differ by design so that every wrong plane gives a different number (plane *k* holds a value of 10·(k+1) in a disc, and the sharpest plane is a middle one made sharp by an un-blurred disc while the others are Gaussian-blurred — the first and the last plane must not be the sharpest, or page 0 and "best focus" agree):
- `test_no_handling_is_page_zero_byte_for_byte` (`load_2d_reduced(..., None)` equals `load_2d_gray_with_ceiling` array and ceiling exactly);
- `test_max_mean_plane_take_what_they_say` (max = the brightest plane's values, mean = the average, `plane` index 2 = 30);
- `test_best_focus_takes_the_sharp_middle_plane` and `test_best_focus_index_is_applied_to_every_fluor_channel` (`_load_image_group` with a nuclear stack sharp at plane 3 and a fluor stack sharp at plane 1: the fluor frame is plane 3's);
- `test_a_phase_channel_takes_its_own_best_plane_under_max` and `..._under_plane_takes_the_named_plane`;
- `test_saturation_is_measured_per_plane` (one plane at the ceiling in a corner, the others not: `sat_frac` > 0 under `mean`, where the reduced frame is below the ceiling);
- `test_range_and_stride_choose_the_planes` (range 1:5 step 2 → planes 1, 3, 5 only: a value on plane 0 never reaches `max`);
- `test_a_missing_plane_fails_the_group` (`plane` index 7 of 3 raises, and through `process_image_group` the group's error file names the member);
- `test_blank_frames_are_reduced` (`sample_empty_well_images` with `z_spec` max returns the max frame) and `test_blank_best_focus_uses_the_mean` (pending the user's answer);
- `test_auto_threshold_reads_the_phase_plane_the_run_took` (a referenced phase stack: the sampled frame equals the best-focus plane, not page 0).

And one end-to-end test through `process_microscopy.main` on a 64×64 two-channel zip well with `--z_handling max`: the per-cell CSV's fluor mean equals the value painted on the brightest plane, and the field record carries `z_planes`.

**Wrong implementation.** (a) Reducing the nuclear channel and loading the fluor channels with page 0 — `test_max_mean_plane_take_what_they_say` through `_load_image_group` rejects it. (b) Choosing best focus per channel — the two-stack fixture rejects it. (c) Measuring saturation on the reduced frame — the corner-plane fixture rejects it. (d) A stride that renumbers or starts at plane 0 instead of the range's first.

**Break it.** In `load_2d_reduced`, replace the per-channel `focus_index` pass-through with `None`: `test_best_focus_index_is_applied_to_every_fluor_channel` must fail with the fluor frame's plane in its message. Separately, swap the `sat_frac_planes` line for the reduced frame's saturation: `test_saturation_is_measured_per_plane` fails with `0.0`.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_reduce_run.py tests/test_phase_passthrough.py tests/test_field_quality.py tests/test_empty_well.py tests/test_auto_threshold.py` (each file named only if it exists; `ls tests | grep` first), plus every file `python scripts/lane_needed.py fast` names for these modules, and `scripts/test.sh --nanowell` only if `lane_needed.py nanowell-e2e` reaches a file (it will, through `process_microscopy.py`): run what it selects.

**Docs.** ARCHITECTURE.md: the pipeline's load step (one reduction helper, where best focus is chosen, the phase rule, saturation before reduction, the blank rule) and the `--phase_output reference` note that the referenced plane is recorded per field. README_WellViewer.md: nothing user-visible beyond P5's card; say so in the row's PR body.

**Review.** That `z_spec=None` leaves every existing test byte-identical (the first test, and the unchanged fast lane). That best focus is chosen once per field and timepoint, on the segmentation channel, and reused. That no load path in `process_microscopy.py`, `empty_well.py` or `auto_threshold.py` still calls `load_2d_gray*` on an input member while a `z_spec` is in scope (grep). That tracking and nanowell code is untouched and refused by P1.

**Files.** `pipeline/io.py`, `process_microscopy.py`, `pipeline/empty_well.py`, `pipeline/auto_threshold.py`, `pipeline/auto_threshold_pass.py`, new `tests/test_zstack_reduce_run.py`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### P3 — The run records the Z handling: the `z` block, the chosen plane per field, the reader, the remote fetch

Must land first: **P2** (the values recorded are the ones P2 computes), and through it P1. **S4** for `z_step_um`
in the acquisition record: if S4 has not landed, `z_step_um` is written as `null` and the reader is a
`.get`, so P3 does not wait on it.

**Reproduce first.**

1. After P1, `pipeline_info.json` carries a partial `z` block (`handling`, `plane_index`, `range_index`, `step_every`, `page0_wells`) written by `pipeline/zstack_record.merge_z_block`. §10.1's block has six more keys: `planes_total`, `plane_indices`, `z_step_um`, `volume_method`, `smfish_filter_z`, `fallbacks`.
2. `review/domain/viewer_state.py:66 read_pipeline_info` builds a whitelist dict (107–163) of the keys the app holds as `dataset.pipeline_info`; a key not in it is invisible to Review whatever the file says (the `nanowell` and `tracking` entries at about 154–158 are the pattern, each with a comment saying why it is there). Today there is no `z` key, so a dataset with a block reads exactly as one without.
3. After P2, each field record carries `best_focus_plane_index`, `z_planes` and (with a phase channel) `phase_plane_index` because `pipeline/field_quality.py:482 group_record` does `record.update(acquisition)`; `pipeline/field_quality_record.py:85 merge_well_records` keeps each record dict whole, keyed by `(fov, tp)`. So the per-field half of this row is already carried by P2's placement; this row names it, reads it, and tests it, and does not add a second write.
4. The remote fetch: `services/remote_fetch.py` 1505–1573 captures the prior `run_report`, `field_quality` and user blocks (`services/remote_fetch_sidecar.read_prior_blocks`), overwrites the local sidecar with the host's (`_rsync_optional` of `pipeline_info.json`), then merges or restores each. A `z` block is not captured: after a remote incremental or `--only_wells` run, the host's sidecar names only the wells it ran in `page0_wells`, and the local list of kept page-0 wells is lost. `refresh_pipeline_info_available_from_outputs` (334) rewrites the file but keeps every key, so it is not a loss point.

**Change.**

1. `pipeline/zstack_record.py`: `z_block_for_run(opts: dict, *, planes_total: int | None, z_step_um: float | None, fallbacks=()) -> dict` builds every §10.1 key (`plane_indices = ZSpec.planes(planes_total)` when the depth is known, else `[]`; `volume_method` and `smfish_filter_z` `None` until the V rows; `fallbacks` `[]`). It imports `pipeline.zstack` lazily, inside the function, so the module stays importable without numpy for the remote client. `merge_fetched_z_block(info_path, prior: dict, *, measured_wells) -> bool` applies P1's union rule to a fetched sidecar.
2. `process_microscopy.main`: `planes_total` is the page count of the first image member of the first well (P1 already probes it for the refusal; reuse that value, do not probe twice), `z_step_um` is `util.acquisition_record.read_record(input_dir)` `.get("z_step_um")` when the record exists. The block is written in the same `merge_z_block` call P1 added, after `write_pipeline_info` (2523). With `--z_handling` unset, the block is still written (`handling: null`, the depth, `page0_wells`) when the input has stacks, so H2 and R12 can say what an unset run did; on a single-page input with no handling no block is written, which reads as `{"handling": None}` and is the same statement.
3. `pipeline/field_quality_record.py`: no new write. Add `FOCUS_PLANE_KEY = "best_focus_plane_index"` beside `FOCUS_COLUMN` and a reader `focus_planes(block) -> dict[(well, fov, tp), int]` that P8 and R1 use, so the key is spelled once.
4. `review/domain/viewer_state.py:66`: add `"z": dict(data["z"]) if isinstance(data.get("z"), dict) else {"handling": None}` to the whitelist, with a comment naming §10.1 and what reads it (R12, H2's label, P7, P9).
5. `services/remote_fetch.py` verify path: capture `prior_z = read_z_block(info_path)` with the others before the overwrite, and call `merge_fetched_z_block(info_path, prior_z, measured_wells=<the wells this run sent>)` beside `merge_fetched_field_quality`; log one line when it merged. The wells sent are already known to the runner (the staged list); use the same value the field-quality merge's `incremental` flag comes from, not a new scan.

**Tests.** New `tests/test_zstack_record.py`:
- `test_the_block_holds_every_ruled_key` (keys equal §10.1's set exactly, so a twelfth key or a missing one fails);
- `test_plane_indices_follow_range_and_stride` (`max`, range `2:8`, step 2, depth 11 → `[2, 4, 6, 8]`, `range_index [2, 8]`, `step_every 2`);
- `test_an_absent_block_reads_as_no_handling` (`read_pipeline_info` on a sidecar without `z` gives `{"handling": None}`) and `test_a_present_block_survives_read_pipeline_info` (on a sidecar with a non-default block, every key round-trips);
- `test_the_chosen_plane_is_in_each_field_record` (an end-to-end 64×64 run with `best_focus` on a stack sharp at plane 3 for field 1 and plane 1 for field 2: the `field_quality` block's records hold 3 and 1, which a constant or a page-0 value cannot satisfy);
- `test_z_step_comes_from_the_acquisition_record` (with and without `in/acquisition.json`);
- `test_the_remote_fetch_keeps_page0_wells_of_wells_it_did_not_run` (`merge_fetched_z_block` with a prior list `["A01", "B01"]`, measured `["B01"]`, fetched `[]` → `["A01"]`), and one through the Fetcher's verify step with `offline_transport` (CLAUDE.md §2 rule 3), asserting the file on disk after the fetch.

**Wrong implementation.** (a) `read_pipeline_info` returning `data.get("z")` (None for a legacy file instead of `{"handling": None}`): `test_an_absent_block_reads_as_no_handling` rejects it. (b) The fetch restoring the prior block whole (so a well the remote run measured stays listed as page-0): the merge test with `B01` rejects it. (c) Writing `plane_indices` renumbered from 0 after a stride.

**Break it.** Delete the `merge_fetched_z_block` call from the verify path: the Fetcher test fails, its message naming `A01` as missing from `page0_wells`.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_record.py tests/test_viewer_state.py` (if present; otherwise the files `lane_needed.py fast` names for `review/domain/viewer_state.py`), then `scripts/test.sh --remote` (it selects the files `remote_fetch.py` reaches).

**Docs.** ARCHITECTURE.md: the `pipeline_info.json` section gains the `z` block, its writer, its reader default, and the remote fetch's capture-and-merge beside the run-report and field-quality ones. README_WellViewer.md: the description of `pipeline_info.json` (if the manual lists its blocks) gains one line.

**Review.** That `pipeline/zstack_record.py` still imports nothing outside the standard library and `util/` at module scope (the remote client imports it). That the block is written after `write_pipeline_info`, not before it (or the rewrite drops it). That `z` is not added to `pipeline/sidecar.USER_SIDE_BLOCKS` — it is the run's, not the user's.

**Files.** `pipeline/zstack_record.py`, `process_microscopy.py`, `pipeline/field_quality_record.py`, `review/domain/viewer_state.py`, `services/remote_fetch.py`, new `tests/test_zstack_record.py`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### P4 — The Analyze input scan detects stacks, and the layout readout says so

Must land first: **S1** (`pipeline.zstack.page_count`). Independent of P1–P3, so it can run beside them. P5
reads what this row detects.

**Reproduce first.**

1. `analyze/domain/input.py:260 _refresh_output` calls `services/input_resolution_service.py:266 plan_input_layout` and shows `plan.message` in `self._layout_lbl` (294). `InputPlan` (154) has `action`, `input_dir`, `output_dir`, `loose_count`, `message` and nothing about pages. `_refresh_output` runs on the input field's change, on the GUI thread, which is why `plan_input_layout` is pure and bounded (`PLANNER_MAX_FOLDERS`, CLAUDE.md §2's slow-test lesson 5).
2. `analyze/domain/input.py:132 _autofill_from_input_scan` (`infer_from_dir`) reads names only; nothing opens a member.
3. A page count is not free on a zip input: a deflated multi-page TIF member has its IFDs spread through the stream, so counting pages means inflating most of the member (S1's `page_count` avoids decoding pixels, not reading bytes). §4 M1 measured the member read. So the probe cannot go in `plan_input_layout` or anywhere on the GUI thread; this row puts it on a worker, the pattern `analyze/preflight.py:451 _start_coverage_scan` uses (a daemon thread, the result returned through a queued `Signal`, line 91).
4. `services/run_detect.py:79 DetectedLayout` and `resolve_detection` (425) are what a queued job's run-time detection applies; they know nothing of Z either. §2 says `max` is "the default whenever a stack is met"; a job queued before its input existed (chained after an import) cannot have had the form's default applied, so run-time detection is where it is applied.

**Change.**

1. `services/input_resolution_service.py`: a frozen dataclass `ZProbe(planes: int | None, sampled: int, mixed: bool, z_step_um: float | None, z_import: str | None)` and `probe_z_stacks(input_dir: Path, *, sample_wells: int = 3) -> ZProbe`. Qt-free. It reads `in/acquisition.json` first (`util.acquisition_record.read_record`, `.get("z_planes")`, `.get("z_step_um")`, `.get("z_import")`, all optional until S4 lands) and, unless the record says `z_import == "max_projection"`, opens the first image member of up to `sample_wells` well archives (the same member-name filter the pipeline groups by, not every zip entry: CLAUDE.md §7.1's predicate lesson — `.DS_Store`, directory entries and AppleDouble members are skipped) and calls `pipeline.zstack.page_count` on each. `planes` is the largest count found (1 means no stacks); `mixed` is set when the sampled members disagree. An unreadable member is skipped, not counted as one page.
2. `analyze/domain/input.py`: `_refresh_output` starts the probe on a worker when the plan is runnable (one in flight at a time, a newer request replacing a queued one, as `_start_coverage_scan` does), and a queued signal delivers the `ZProbe` to `_on_z_probe`, which stores it as `self._z_probe` (read by P5's card) and appends the Z sentence to the layout label: `Z stacks: 11 planes, 0.5 µm apart` (without a Z step: `Z stacks: 11 planes`), or `Z stacks: max projection at import (11 planes)` from the record. Plane counts are whole numbers and need no conversion. A probe that answers for a folder the field no longer shows is dropped (compare the folder it was started for).
3. `services/run_detect.py`: `DetectedLayout` gains `z_planes: int | None = None`; `detect_layout` fills it from `probe_z_stacks`; `as_opts()` adds `"z_handling": "max"` only when `z_planes > 1` and leaves the key out otherwise. `resolve_detection` then applies it only when the spec's own opts carry no `z_handling` (a job that chose one keeps it: compare before `opts.update`). `summary()` adds `Z stacks of 11 planes, measured on the max projection` when it applied the default.
4. Nothing reaches the pipeline from the probe directly; the card (P5) and run-time detection turn it into a flag.

**Tests.** New `tests/test_zstack_input_probe.py` (Qt-free part): `test_a_single_page_plate_reads_as_no_stacks`, `test_a_stack_plate_reports_its_planes`, `test_junk_members_are_not_probed` (a zip whose first entry is `__MACOSX/._A01_...tif` and a `.DS_Store`, then the real stack: the answer is the stack's count, not a failure or 1), `test_the_acquisition_record_is_read_first` (a record saying `max_projection` with 11 planes over single-page members gives the import sentence), `test_mixed_depths_are_flagged`. `tests/test_run_detect.py` (or the file covering `resolve_detection`; find it with `grep -l resolve_detection tests/`): `test_detection_defaults_a_stack_job_to_max`, `test_detection_keeps_a_job_s_own_z_handling`, `test_detection_leaves_a_flat_job_alone`. One Qt test in `tests/test_zstack_input_probe.py` that drives the real Analyze tab's input field (the builder the app calls, CLAUDE.md §7.8 rule 3) on a stack folder and waits for the label to contain `Z stacks: 3 planes`.

**Wrong implementation.** (a) Probing on the GUI thread: the Qt test must assert the probe runs off it (record `threading.current_thread()` inside a patched `page_count`). (b) Probing the first zip entry rather than the first image member: the junk-member fixture rejects it. (c) `as_opts` always adding `z_handling` (`None` for a flat plate), which moves no digest but overwrites a job's choice — the keep test rejects the overwrite.

**Break it.** Drop the `if "z_handling" not in opts` check in `resolve_detection`: `test_detection_keeps_a_job_s_own_z_handling` fails with `max` where `mean` was set.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_input_probe.py <the run_detect test file> tests/test_analyze_preflight.py`; the probe touches the Analyze tab's input path, so also `scripts/test.sh --ui` if the label's length changes the form's layout tests.

**Docs.** ARCHITECTURE.md: the Analyze input section (the probe, why it runs on a worker, what it samples) and run-time detection's Z default. README_WellViewer.md: the input readout's new sentence, and that a queued job meeting stacks measures the max projection unless it was given a handling.

**Review.** That the probe can never block the GUI thread and that a stale answer is dropped. That the filter deciding which member to probe is the pipeline's own grouping filter, imported, not a re-implementation. That a `ZProbe` for a folder with no well archive answers "no stacks" rather than raising.

**Files.** `services/input_resolution_service.py`, `analyze/domain/input.py`, `services/run_detect.py`, new `tests/test_zstack_input_probe.py`, the existing run-detect test file, `_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

#### P5 — The Analyze form's Z stack card

Must land first: **P1** (the flags the card emits, `z_options_from_args`' rules, which the card's validation
mirrors) and **P4** (`self._z_probe`, which decides whether the card is shown). P3 for the Home receipt's
reading of the `z` block; if P3 has not landed the receipt row reads `execution_options` only (below).

**Reproduce first.**

1. `analyze/form.py` `_build_form` builds the Channels card (about line 111) and then Segmentation; there is no Z card, and `_collect_run_options` (233–303) ends with `**self._nanowell_option_values(), **self._tracking_option_values()` and has no `z_` key. `services/pipeline_service.py` `build_pipeline_args` calls the `_emit_*_flags` helpers at 412–417; none emits a Z flag.
2. The pattern to copy is the tracking card: `analyze/tracking_controls.py` (88 lines: the specs, `k.card("Track cells")` at 42, `disabled=` predicates at 45–66, the rows at 67–80), `analyze/tracking_section.py` (106 lines: `_build_tracking_section` 41, `_tracking_option_values` 63, `_tracking_validation_error` 71, `_apply_tracking_settings` 88), its hook `analyze/tracking_hook.py` (73 lines, the removable-feature hook), its problems row `analyze/run_problems.py:132`, its restore call `analyze/pinfo.py:333`, its state `analyze/form_state.py:124–129`.
3. **The tracker's "five values" is wrong for this row's stage.** §6.13 lists `Whole volume (3-D)` under the `Every plane` caption, but P1 refuses `volume` until the V rows land, and V10 ("The Analyze card offers *Whole volume (3-D)*…, the `Z step (µm)` row…") owns that value and that row. P5 offers the four values of the `One image per stack` family; V10 adds the second caption, `Whole volume (3-D)` and `Z step (µm)`. `Each plane separately` is deferred and appears nowhere.
4. The restore path: `analyze/pinfo.py` applies a sidecar's flattened `execution_options` (written as `vars(args)` at `process_microscopy.py:2703`), so after P1 a sidecar carries `z_handling`, `z_plane_index`, `z_range_index` (the canonical `"A:B"` string) and `z_step_every` under those names.

**Change.**

1. New `analyze/z_stack_controls.py` (specs only, Qt-free like `tracking_controls.py`):
   - `_Z = k.card("Z stack")`.
   - `MEASURE_ON = row_choice("analyze_z_handling", "Measure on", "analyze.z_handling", _Z, (heading("One image per stack"), Option("max", "Max projection"), Option("mean", "Mean projection"), Option("best_focus", "Best-focus plane"), Option("plane", "One plane")), disabled=_no_stacks)`, with the best-focus tooltip of §6.13 on that option (or on the row if the spec's option carries no tooltip; check `ui/controls/spec.py` `Option`).
   - `PLANE = row_text("analyze_z_plane", "Plane", "analyze.z_plane", _Z, placeholder="1 to 11", visible=_one_plane, disabled=_no_stacks)` — the placeholder's `11` is the probe's depth, set by the section when the probe lands; the spec carries the shape. No fixed width: `replace(..., max_width=theme.Metrics.form_column_w)` as tracking's interval row does.
   - `PLANES`: a `k.RANGE` spec (§6.8: a spec range control, not `widgets/range_slider.py`), bound to `analyze.z_range`, low and high as plane numbers, empty meaning all and shown as `1 to 11 (all)`, `visible=_not_one_plane`.
   - `STEP = row_text("analyze_z_step_every", "Use every nth plane", "analyze.z_step_every", _Z, placeholder="all", tooltip=<§6.13>, visible=_not_one_plane)`.
   - Predicates read the store only: `_no_stacks(store)` returns `This input has no Z stacks.` or, when the probe read an import projection, `This dataset was projected when it was converted.`; `z_setting_dropped(store)` is the `focus_cut_dropped` (`analyze/qc_controls.py:92`) counterpart: a non-default restored setting on an input with no stacks.
2. New `analyze/z_stack_section.py`, a mixin `ZStackSection` with `_build_z_stack_section(parent)`, `_z_option_values() -> dict`, `_z_validation_error(*, check_input, for_run=True) -> str | None`, `_apply_z_settings(d)`, and `_on_z_probe_changed(probe)` (called by P4's `_on_z_probe`):
   - The card is hidden when the probe says no stacks, **except** when `z_setting_dropped` — then it is shown with every row disabled and the reason (§6.6's one exception). While the probe has not answered, the card stays as it was (no flicker on a path change).
   - Help-role labels at the foot, as the tracking section's notes are made: the planes readout (`6 of 11 planes: 1, 3, 5, 7, 9, 11`, plane numbers via `pipeline.zstack.plane_number`; with an import stride from the acquisition record, §6.13's second form), shown when range or stride narrows the set; the phase note `The phase channel uses its own best-focus plane.` for Max, Mean and Best-focus when the form has a phase channel; and the projection note P11 adds if it is not declined.
   - `_z_option_values`: `{}` when the card is hidden for no stacks (so a flat plate's argv and digest do not change); otherwise `z_handling`, `z_plane_index` (`plane_index(number)` for One plane, else `None`), `z_range_index` (`"A:B"` in indices only when it narrows the probe's depth, else `None`), `z_step_every` (an int > 1, else `None`). The default on a stack input is `max` (§2).
   - `_z_validation_error`: a Plane outside `1 to depth`, an empty Plane under One plane, a range outside the stack or reversed, a stride below 1 or not a whole number, and P1's `Z_NOT_YET_WITH` sentence while tracking or nanowell mode is on and a handling is set (deleted with the constant by K0 and N1). Registered in `analyze/run_problems.py` beside line 132 as `("Z stack", "Z stack Error", self._z_validation_error)`.
   - `_apply_z_settings(d)`: absent `z_handling` leaves the card alone (a sidecar from before this work); a value sets it; `z_plane_index` restores as `plane_number(index)`; a plane beyond the probed depth is clamped to the last plane and the card says `Plane 14 is not in this stack (11 planes). Using 11.`; `z_range_index` and `z_step_every` restore when present. Called from `analyze/pinfo.py` beside `_apply_tracking_settings` (333).
3. `analyze/form_state.py`: `z_handling: str = "max"`, `z_plane: str = ""`, `z_range: tuple[int, int] | None = None` (plane numbers), `z_step_every: str = ""`, `z_stacks: int | None = None` (the probe's depth, not a setting), beside the tracking fields with the same kind of comment.
4. `analyze/form.py`: the mixin joins the list; `_build_z_stack_section(parent)` is called between the Channels and Segmentation builders; `_collect_run_options` adds `**self._z_option_values()`.
5. `analyze/section_summaries.py`: the folded summary for `Z stack`: `Max projection · 11 planes`, `One plane · 6 of 11`, `Best-focus plane · planes 3 to 9` (the strings the user approved in §6.3), falling back to `_changed_summary` only for the not-shown case.
6. `services/pipeline_service.py`: `_emit_z_flags(args, opts)` modelled on `_emit_tracking_flags` (52): nothing when `z_handling` is absent or empty (an opts dict from before this work builds the argv it always did), otherwise `--z_handling`, and each of the other three when set. Called after `_emit_tracking_flags` at about 417.
7. `review/features/home/collect.py:628 run_parameters`: a `Measured on` row from the sidecar's `z` block (P3), falling back to `execution_options["z_handling"]`; the value in words (`Max projection`, `One plane (plane 6)`, `Best-focus plane`), with the planes used when narrowed; no row at all when neither holds a handling and the block says no stacks; `not recorded` per `text_roles.NOT_RECORDED` when the dataset predates the record but stacks are known. R12 owns the Pipeline Info rows and the `measured on plane 1 (earlier version)` wording; this row only adds the receipt line and must use the same words (coordinate through §10.1 if R12 has not landed).
8. Presets: `analyze/presets.py` carries the form's option values, so the four keys travel without code; the parity tests below hold that.
9. The hook: if the tracking card's removable-feature pattern is the convention for every optional card, add `analyze/z_stack_hook.py` on the model of `analyze/tracking_hook.py`; if the hook exists only because tracking is a build-profile feature, do not — Z handling is not a profile feature. Decide by reading `tracking_hook.py`'s docstring and `profiles/*.toml`, and say which in the PR body.

**Tests.** New `tests/test_zstack_card.py` (drives the real Analyze tab through its builder; it builds an AnalyzeTab, not a ReviewApp):
- `test_the_card_is_hidden_on_a_flat_input` and `test_the_card_shows_on_a_stack_input_at_max` (a stack fixture folder, wait for the probe);
- `test_one_plane_shows_plane_and_hides_planes_and_step` (drive the combo, CLAUDE.md §7.6 #1: the rows' visibility, not the spec's predicate);
- `test_the_card_emits_the_flags` (each value driven on the widget reaches `build_pipeline_args`' argv exactly: `["--z_handling", "plane", "--z_plane_index", "5"]` for Plane 6 — the number/index conversion is the point, so a fixture with Plane 1 would let an off-by-one pass and is not allowed);
- `test_a_range_of_all_planes_emits_no_range_flag` and `test_a_narrowed_range_emits_indices`;
- `test_a_flat_input_emits_no_z_flag` (argv equal to the pre-row argv for the same form);
- `test_the_readout_names_the_planes` (`6 of 11 planes: 1, 3, 5, 7, 9, 11`);
- `test_the_phase_note_follows_the_handling` (shown for max with a phase channel, hidden under One plane);
- `test_restore_onto_a_stack_input` (sidecar with `plane`, index 5 → Plane reads 6), `test_restore_beyond_the_stack_clamps_and_says_so`, `test_restore_onto_a_flat_input_shows_the_row_disabled_with_its_reason`;
- `test_z_with_tracking_is_a_run_problem` (until K0/N1);
- `test_the_folded_summary`;
- `test_the_card_fits_a_phone` (the Plane row and the Planes range at phone size through the page's real builder, §6.7 and CLAUDE.md §7.10 #1; this one goes in `tests/_lanes.py::UI_LANE_FILES` only if it is purely layout — keep it in its own file `tests/test_zstack_card_phone.py` so the behaviour tests above stay in CI).

`tests/test_analyze_job_edit.py`: `_OPTS` (27) gains non-default Z values (`z_handling: "plane"`, `z_plane_index: 4`, `z_range_index: "1:9"`, `z_step_every: 2`) so `test_the_fixture_is_all_non_default` keeps holding. `tests/test_analyze_presets.py`: the round-trip fixture likewise. The Home receipt: one test in the existing `run_parameters` test file asserting the `Measured on` row for a block with `best_focus` and range `[2, 8]` (`Best-focus plane · planes 3 to 9`).

**Wrong implementation.** (a) Emitting `--z_plane_index 6` for Plane 6 (no conversion): `test_the_card_emits_the_flags` rejects it. (b) Always emitting `--z_handling max`, including on flat plates: harmless to the pixels, but it moves every flat plate's digest and recomputes every flat plate on its next run; `test_a_flat_input_emits_no_z_flag` rejects it. (c) Hiding the card on a flat input even when a restored setting would be dropped: the disabled-with-reason test rejects it.

**Break it.** In `_z_option_values`, drop the `plane_index()` call: `test_the_card_emits_the_flags` fails with `'6' != '5'`. Separately, return `{"z_handling": "max"}` unconditionally: `test_a_flat_input_emits_no_z_flag` fails.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_card.py tests/test_zstack_card_phone.py tests/test_analyze_job_edit.py tests/test_analyze_presets.py tests/test_analyze_preflight.py tests/test_a_menu_button_draws_one_arrow.py`, the `run_parameters` test file, and `ALLWELL_TEST_WORKERS=1 scripts/test.sh --ui` (a new card changes the form's layout). Under the CI font as well (CLAUDE.md §2, the fontconfig without Inter) for the phone test, because a help label's wrap is font-dependent.

**Docs.** README_WellViewer.md: the Z stack card, each value in words, Planes, Use every nth plane, the phase note, what is restored and what a disabled row means. ARCHITECTURE.md: the Analyze form's card list and the run-options roster gain the card; the argv section gains `_emit_z_flags`.

**Review.** No fixed widths; no "Force" anywhere; strings exactly as §6.3/§6.13; the plane number/index conversion done only through `plane_number` / `plane_index`; a flat input's argv and digest unchanged; the card's position between Channels and Segmentation; the disabled reasons shown, not only computed.

**Files.** new `analyze/z_stack_controls.py`, new `analyze/z_stack_section.py`, `analyze/form_state.py`, `analyze/form.py`, `analyze/section_summaries.py`, `analyze/pinfo.py`, `analyze/run_problems.py`, `analyze/domain/input.py` (only the one call from P4's `_on_z_probe` into `_on_z_probe_changed`), `services/pipeline_service.py`, `review/features/home/collect.py`, possibly new `analyze/z_stack_hook.py`, new `tests/test_zstack_card.py`, new `tests/test_zstack_card_phone.py`, `tests/test_analyze_job_edit.py`, `tests/test_analyze_presets.py`, the `run_parameters` test file, `tests/_lanes.py` (if the phone file joins the UI roster), `_Docs/Markdowns/README_WellViewer.md`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### P6 — A remote run carries the Z option

Must land first: **P1** (the flags, `z_conflict`, the page-0 rule in `services/remote_finished_wells.py`, which
P1 itself edits) and **H6** (staging keeps a member by its channel slot; a larger member does not change that
rule, but H6 rewrites `_member_matches`, so this row must not touch it). P2 for the post-batch auto-threshold
reading the right plane (point 2 below).

**Reproduce first.**

1. **The argv digest needs no change.** `services/remote_run_id.py:pipeline_argv_digest` hashes every flag not in `_DIGEST_SKIP_VALUE`, `_DIGEST_SKIP_FLAG` or `_DIGEST_SKIP_MULTI` (137–164), so the four Z flags are hashed as soon as the GUI emits them: a run with `--z_handling max` gets another run directory than one without, and never re-attaches to it. `EARLIER_ARGV_DEFINITIONS` is untouched: an earlier build's address had no Z flags, which is exactly the address of a run with none. This row only pins that with a test.
2. **The single-flag whitelist.** `services/remote_process.py:307 _auto_threshold_args_from_argv` rebuilds the parsed args for the local auto-threshold pass after a batched run from a fixed `single={...}` set (about 328–332) and returns a `SimpleNamespace` with a fixed list of attributes. None of the Z flags is in it, so after P2 the local pass would call `ZSpec.from_args` on a namespace with no `z_handling` and read the referenced phase frame at page 0 while the host measured its best-focus plane. Reproduce after P2: call the function on an argv holding `--z_handling max` and print `getattr(ns, "z_handling", None)`.
3. **The upload estimate needs no change.** `services/remote_runner.py:309 estimate` sums the staged archives' sizes, and a stack member's size already includes every plane. Only a test pins it.
4. **Staging needs no Z rule.** `services/remote_staging.py:341 _plan_staging` plans by member name (`_is_image_member` 659, `_member_matches` 674), and a stack is one member per (channel, field, timepoint) (§2), so nothing about the member set changes. `services/remote_batch_staging.py` slices wells into batches and passes the same argv to every batch (`services/remote_commands.py:662 batch_pipeline_argv` only appends `--no_auto_threshold` and `--only_wells_absent_ok`), so every batch carries the Z flags. No edit is expected in either file; the tracker lists them because they had to be checked.
5. **An incremental remote run bypasses P1's refusal.** The remote runner strips `--incremental` from the host's argv (`RemoteRunner._build_remote_argv`, as `services/remote_run_state.py:66 refuse_remote_tracked_incremental`'s docstring records), and the client's incremental split (`services/remote_staging.py:642 _done_here`) takes finished groups "whatever settings it was made under" (`settings_key=None`). So an incremental remote run with a changed Z handling would upload only new fields, the host would measure them under the new handling, and `services/remote_fetch._materialize_incremental` would merge them beside the old rows: the mixing P1 forbids, with no guard on either side. The guards for tracking and nanowells (`refuse_remote_tracked_incremental`, `refuse_remote_nanowell_incremental`, `services/remote_run_state.py:66–90`) are called in `services/pipeline_runner.py` at about 2574–2575 "before anything is staged or sent"; this row adds the Z one beside them.

**Change.**

1. `services/remote_process.py:_auto_threshold_args_from_argv`: add `--z_handling`, `--z_plane_index`, `--z_range_index`, `--z_step_every` to `single`, and the four attributes to the namespace (`int` for the index and stride, `None` when absent, the range string as given — P1's parser already canonicalised it on the way in, and `ZSpec.from_args` parses it). Update the docstring's sentence about what the namespace carries.
2. `services/remote_run_state.py`: `refuse_remote_z_incremental(argv, output_dir: Path) -> None`, raising `ValueError` with the same sentence P1's local refusal prints (share the constant from `pipeline/zstack_record.py`, which is stdlib-only and importable here) when `--incremental` is in *argv* and `pipeline.zstack_record.z_conflict` of the output's recorded block against the argv's Z options answers. `input_has_stacks` is decided with `pipeline.zstack.page_count` on the first image member of the first local well archive, imported lazily inside the function. Called in `services/pipeline_runner.py` beside the two existing refusals.
3. No change to `services/remote_run_id.py`, `services/remote_staging.py`, `services/remote_batch_staging.py` or `services/remote_runner.py` beyond tests, unless a test below fails; if one does, the fix goes in the file it names and the row's Files line is updated before the row is handed back.

**Tests.** New `tests/test_zstack_remote.py` (remote lane; join `tests/_lanes.py`'s remote roster):
- `test_the_argv_digest_moves_with_each_z_flag` (each of the four flags alone changes `pipeline_argv_digest`; a default argv's digest equals the digest computed at HEAD `3ea9067`, written in as a literal with that provenance);
- `test_the_post_batch_threshold_args_carry_the_z_options` (every flag set to a non-default value — `plane`, index 4, `1:9`, stride 2 — comes back on the namespace with that value; a fixture of `max` alone would let a whitelist missing the other three pass);
- `test_a_batched_argv_keeps_the_z_flags` (`batch_pipeline_argv`);
- `test_the_estimate_counts_every_plane` (two staged archives, one holding a 3-page member and one a 1-page member of the same frame size: the estimate's bytes differ by roughly the two extra pages' compressed size, which a page-0-only estimate cannot produce);
- `test_an_incremental_remote_run_with_another_handling_is_refused` and `test_an_incremental_remote_run_with_the_same_handling_is_not` (output sidecar with `z.handling` `max`, argv with `mean` and `--incremental`), with the `offline_transport` fixture (CLAUDE.md §2 rule 3);
- `test_the_refusal_comes_before_staging` (through `PipelineRunner`'s remote path with staging patched to record calls: no call).

**Wrong implementation.** (a) Adding the flags to `single` but not to the namespace: the namespace test rejects it. (b) A refusal that reads the *host's* sidecar (empty, since the host output is cleaned) rather than the local one: the refusal test, whose only record is local, rejects it. (c) Refusing every incremental remote run that has any Z flag: the "same handling" test rejects it.

**Break it.** Remove `"--z_plane_index"` from `single`: `test_the_post_batch_threshold_args_carry_the_z_options` fails naming `z_plane_index`. Remove the call in `pipeline_runner.py`: the refusal test fails because staging was reached.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh --remote` (it selects what these modules reach, including the new file once it is in the roster) and `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_remote.py`.

**Docs.** ARCHITECTURE.md: the remote section's list of incremental refusals gains the Z one, and the post-batch auto-threshold paragraph names the Z flags among those it rebuilds. README_WellViewer.md: the remote section says an incremental remote run refuses a changed Z handling, as a local one does.

**Review.** That `_member_matches` is untouched (H6's). That the refusal imports nothing heavy at module scope of `remote_run_state.py`. That the sentence is the one P1 prints, from one constant.

**Files.** `services/remote_process.py`, `services/remote_run_state.py`, `services/pipeline_runner.py`, new `tests/test_zstack_remote.py`, `tests/_lanes.py`, `_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`; `services/remote_run_id.py`, `services/remote_staging.py`, `services/remote_batch_staging.py`, `services/remote_runner.py` only if a test above fails against them.

#### P7 — The Playground and the frame preview reduce a stack as a run would

Must land first: **P2** (`pipeline.io.load_2d_reduced`), **P3** (the recorded `z` block and each field's
`best_focus_plane_index` / `phase_plane_index`, which the "as the run did" frame is rebuilt from — the tracker
lists only P2 and R1, and omits this) and **R1** (the decode door taking a `ZView`, through which the
Playground's dataset frames are read). The nanowell *Test detection…* half belongs to **N6**, not here.

**Reproduce first.**

1. Loose image: `review/features/image_browser/playground/controller.py:447 _load_loose_frame` calls `load_2d_gray(Path(path))` and caches by path; on a multi-page TIF that is page 0 (`pipeline/io.py:85`). Reproduce with a three-page TIF opened as a loose image: the frame's mean is page 0's.
2. Dataset frame: `_resolve_frame` (475) reads through `_load_array(ctx, st.image_cache, well, channel, tp, fov, use_tophat=False)` (498), from `review/data/frame_load.py`, which R1 changes to take a `ZView`; today it decodes page 0 like every other reader.
3. `services/frame_preview.py:81 segment_frame` and `:251 sweep_frame` take an array and never read a file, so they reduce nothing; what they need is a guard: a 3-D array reaching `prepare_stardist_input` is today read as a `(Z, H, W)` image by StarDist's 2-D model or fails deep inside it, far from the cause.
4. Nanowell *Test detection…* (`analyze/nanowell_preview.py`, `pipeline/nanowell_preview.py`, `review/features/image_browser/playground/nanowell_compute.py:184`, which squeezes an `imread`) is N6's row by its own text (`*Test detection…* and the Playground in a stack run`), which depends on P7. **The tracker gives it to both; this spec leaves it to N6** and lists the overlap.

**Change.**

1. `review/features/image_browser/playground/controller.py`:
   - `_resolve_frame`'s dataset branch asks R1's door for `ZView.MEASURED` (the default the Z bar opens on, §6), passing nothing else: R1's door turns "measured" into the run's reduction from the dataset's `z` block (`dataset.pipeline_info["z"]`, P3) and the field record's plane indices. If R1 exposes the view as a parameter of `_load_array`, pass it; the cache key must include it (R1 keys the decode cache on it).
   - `_load_loose_frame(ctx, path)`: a loose file has no run, so it is read with `load_2d_reduced(path, ZSpec("max", None, None), phase=False)` when it has more than one page (§2's default whenever a stack is met), and the status line the caller writes names it: `<name>: max projection of 11 planes`. A single-page file reads exactly as today. The cache key becomes `("loose", path, "max")` so a later view choice (R2's Z bar) cannot be served the projection.
   - The live preview's "run" mask comparison (`st.mask_arr`) is unaffected: it is the run's own mask.
2. `services/frame_preview.py`: `segment_frame` and `sweep_frame` refuse an array with `ndim != 2` with `ValueError("The preview segments one 2-D frame; this one has shape (Z, H, W).")`, raised before the model lock is taken, so a missed reduction anywhere upstream says so rather than segmenting a stack as an image.
3. Nothing in `pipeline/` changes.

**Tests.** New `tests/test_zstack_playground.py` (Qt-free where possible; the controller functions take a `ctx` — build it with the real `ViewerContext` accessors the playground tests already use, not a `SimpleNamespace` invented here, CLAUDE.md §7.8 face one):
- `test_a_loose_stack_is_read_as_its_max_projection` (planes holding 1, 5, 3 → the frame is 5 everywhere; page 0 would be 1);
- `test_a_loose_single_page_file_reads_as_before` (byte-equal to `load_2d_gray`);
- `test_the_status_names_the_projection`;
- `test_a_dataset_frame_is_the_run_s_measured_frame` (a dataset written by a real 64×64 `best_focus` run from P3's fixture, sharp at plane 2: the Playground's raw frame equals plane 2 of the input member; a page-0 or max read gives a different array);
- `test_the_preview_refuses_a_stack` (`segment_frame(np.zeros((3, 64, 64)))` raises before importing StarDist — run it with StarDist absent, where the missing-deps error would otherwise come first: order the guard before `missing_stardist_deps()`).

**Wrong implementation.** (a) Reducing the dataset frame in the Playground itself with `load_2d_reduced` and the run's spec but without the field's recorded plane: under `best_focus` it re-chooses the plane on whatever channel is shown, not on the segmentation channel — the dataset test, whose fluor channel is sharp on a different plane than its nuclear channel, rejects it. (b) A loose-file cache key without the view.

**Break it.** Replace the dataset branch's view with a page-0 read: `test_a_dataset_frame_is_the_run_s_measured_frame` fails with the plane it read. Remove the `ndim` guard: the refusal test fails with the missing-deps error or a shape error from inside the model.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_playground.py` and the playground test files `python scripts/lane_needed.py fast` names for `controller.py` and `frame_preview.py` (one or two at a time if any builds a `ReviewApp`, per CLAUDE.md §2).

**Docs.** README_WellViewer.md: the Playground on a stack dataset shows and tunes on the image the run measured, and a loose stack is opened as its max projection, which the status line says. ARCHITECTURE.md: the Playground's frame sources and the preview's 2-D guard.

**Review.** That the dataset path goes through R1's door and nothing in the Playground re-implements the reduction for dataset frames. That the loose path says it projected. That the guard runs before any model import.

**Files.** `review/features/image_browser/playground/controller.py`, `services/frame_preview.py`, new `tests/test_zstack_playground.py`, `_Docs/Markdowns/README_WellViewer.md`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### P8 — Best focus on an end plane is flagged per field, counted, and shown in QC Triage

Must land first: **P3** (the per-field `best_focus_plane_index` it is derived from, and the `z` block's
`plane_indices`). **R12** ("Home ▸ Pipeline Info and QC Triage", depends on P3 and P8) edits the same triage
package; P8 must land before R12 is handed out, and R12 builds on P8's row kind rather than adding its own.

**Reproduce first.**

1. After P2/P3 each field record under `best_focus` holds `best_focus_plane_index`; nothing compares it with the planes considered. A stack that missed focus (the sharpest plane is the top or bottom of the range) is measured on that end plane and nothing says so.
2. **The tracker puts the count in `pipeline/run_report.py`; the code says it belongs elsewhere.** `pipeline/run_report.py:531 summarize` composes the coverage line from the run report and holds no field data. The field-level end-of-run line is `pipeline/field_quality_record.py:220 summarize`, called from `finalize_field_quality` (296) at the end of the run, and its docstring says the Analyze pre-flight strip *quotes* it rather than deriving a sentence of its own. The count goes there, so the run log and the pre-flight strip say it once, the same way.
3. QC Triage: `review/features/home/triage/collect.py` builds rows from kinds (`KIND_*`, 61–74), `TriageRow` (103) with `key` built from identity only, `_field_quality_rows` (371) for fields the scorer flags, and `triage_rows` (431) concatenates them. The `Problem` column (`tab_view.COLUMNS`) shows `detail`. There is no row for focus position.

**Change.**

1. `pipeline/field_quality.py`: `focus_on_end_plane(plane_index: int | None, plane_indices: list[int]) -> bool | None` — `None` when either is missing (no best-focus run, or a single plane), otherwise whether the index is `plane_indices[0]` or `plane_indices[-1]`. With a stride the ends are the strided set's ends, which are the range's first and the last plane the stride reaches, consistent with §10.1's "the range's first or last" (they coincide whenever the range length is a multiple of the stride plus one; say in the docstring which one is used and why: the plane that was actually measured is what can have missed focus).
2. Where P2 fills `acquisition["best_focus_plane_index"]` in `process_microscopy._load_image_group`, also set `acquisition["best_focus_edge"] = focus_on_end_plane(focus, planes)` when not `None`, so it reaches the field record by the same `group_record` update (`pipeline/field_quality.py:482`).
3. `pipeline/field_quality_record.py:summarize`: when any record carries `best_focus_edge`, append `7 of 96 fields focused on an end plane.` (§6.3's string; counted over records that carry the key, not over all measured fields, so a mixed plate's single-page fields are not in the denominator). The sentence is added to both the partial and the normal branch. Remove nothing else.
4. `review/features/home/triage/collect.py`: `KIND_FOCUS_EDGE = "focus_end_plane"`; `_focus_edge_rows(ctx)` reads the field-quality block (`review.data.field_quality_cache.field_quality_block`, as `_field_quality_rows` does) and makes one `TriageRow` per record with `best_focus_edge` true: `stage=STAGE_ACQUISITION`, `severity="warn"`, `can_exclude` as `_field_quality_rows` decides it (the same untrusted-well refusal), `detail` = `Best focus on the first plane (1 of 11). The stack may have missed focus.` — or `the last plane (11 of 11)` — in plane *numbers* through `pipeline.zstack.plane_number`, with the depth from the `z` block's `planes_total`. Joined in `triage_rows`. `row_state` treats the kind like `KIND_FIELD_QUALITY` for exclusion (an excluded field reads excluded).

**Tests.** New `tests/test_zstack_focus_edge.py`:
- `test_the_edge_is_the_measured_set_s_ends` (`focus_on_end_plane(0, [0..10])` true, `(5, …)` false, `(8, [2, 4, 6, 8])` true, `(None, …)` None, a one-plane set None);
- `test_the_run_marks_an_end_plane_field` (end-to-end 64×64 `best_focus` run whose field 1 is sharpest at plane 0 and field 2 at plane 2 of 5: only field 1's record has `best_focus_edge: true`; a fixture where every field is sharp at an end would let "always true" pass, and one where none is would let "never" pass);
- `test_the_summary_counts_end_plane_fields` (a block of three records, one edge: `1 of 3 fields focused on an end plane.`; a block without the key: no such sentence);
- `test_triage_shows_an_end_plane_field` (through `triage_rows` with the real `ctx` accessors the triage tests use: one row, the exact `detail` above with `(1 of 5)`), `test_triage_names_the_last_plane`, and `test_excluding_it_marks_it_excluded`.

**Wrong implementation.** (a) Comparing against `0` and `planes_total - 1` instead of the measured set's ends: the `[2, 4, 6, 8]` case rejects it. (b) A Problem text in indices (`plane 0`): the exact-string test rejects it. (c) Counting over every measured field: the denominator test with a key-less record rejects it.

**Break it.** Make `focus_on_end_plane` compare with `plane_indices[0]` only: `test_triage_names_the_last_plane` fails with no row.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_focus_edge.py` plus the existing triage test files and field-quality-record test files that `python scripts/lane_needed.py fast` names (one or two at a time if any builds an app).

**Docs.** README_WellViewer.md: QC Triage's new finding and what to do about it (re-acquire, or choose a range), and the run summary's sentence. ARCHITECTURE.md: the field-quality record's two new keys and the triage kind.

**Review.** One sentence, one place: the pre-flight strip shows the count because it quotes `summarize`, not because a second sentence was added. The row's `key` uses identity only (`_key(KIND_FOCUS_EDGE, well, fov, tp)`), never the plane number.

**Files.** `pipeline/field_quality.py`, `process_microscopy.py` (the one line beside P2's), `pipeline/field_quality_record.py`, `review/features/home/triage/collect.py`, new `tests/test_zstack_focus_edge.py`, `_Docs/Markdowns/README_WellViewer.md`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### P9 — A re-run with another Z handling says which saved settings were set on another intensity scale

Must land first: **P3** (the recorded `z` block, the only way to know the handling changed). **This row has a
decision gate**: by CLAUDE.md §7.11 #2, whether each saved setting is re-estimated, kept and warned about, or
reset is the user's decision, and the row text itself says "decided per item and written down". The orchestrator
puts the table below to the user before the row is handed to an implementer; the implementer builds only what the
answers choose. Everything below the table is specified for the recommended answers and changes with them.

**Reproduce first.**

1. **A stale automatic threshold is kept and the new estimate thrown away.** `pipeline/auto_threshold_pass.py:40 _apply_thresholds_to_pipeline_info` skips every channel already in `cell_gating.thresh_frac_on` (line 70, "never overwrite a user-set value"). The block does not record who set a value, so a value the *previous auto pass* wrote is indistinguishable from one the user typed. After a re-run under another handling the new Otsu estimate, made on the new intensities, is discarded and the old one, made on page-0 intensities, keeps gating every cell. Reproduce with a scratchpad script: write a sidecar holding `thresh_frac_on: {"gfp": 100.0}`, call the function with `{"gfp": 250.0}`, and print the file (still 100.0) and the return (`{}`). This is the one item in this row that is a defect today rather than a missing warning, and the user's §8 decisions do not cover it.
2. User-set thresholds and gates (`pipeline/sidecar.USER_SIDE_BLOCKS` = `cell_gating`, `sample_definitions`, `ratios`, `notes`; `review/persistence/cell_gating.py`), the focus cut (`review/persistence/qc_params.py`, the `focus_min` override, and the run's `--focus_min`, which is outside the reuse key, as `qc_params.py:54` notes), and colour ranges (`review/persistence/heatmap_layouts.py`'s saved settings; the Image Table / Segmentation LUTs are session-only, `ImageViewState`) are all carried across a re-run unchanged and say nothing.
3. `analyze/preflight.py` (793 lines) reports, before a run, what the output folder already holds (`_start_coverage_scan` at 451); it says nothing about a handling change. P1 refuses a mixed incremental run, but a whole re-run with *Redo it* under another handling is allowed and is exactly the case here.

**The decision table** (to the user; the recommendation is marked, and each option says what it computes):

| Item | Options | Recommended |
|---|---|---|
| Automatic thresholds the run wrote itself | (a) re-estimate on a handling change and replace the auto value, recording which handling it was estimated on; (b) keep the old value and warn; (c) clear it and leave the channel ungated until the user sets one | (a): the value was the software's, the new one is the same procedure on the measured pixels, and keeping a number made on other pixels is the silent substitution CLAUDE.md §7 forbids |
| Thresholds the user typed, and gates | (a) keep and warn; (b) clear | (a): a user's number is never changed by the software |
| The focus cut (`focus_min`) | (a) keep and warn; (b) drop with a note | (a), and coordinate with P10, which may change whether the column exists at all |
| Colour ranges saved with heat-map layouts | (a) warn with the others; (b) say nothing (they are display, not measurement) | (b): no number changes, and a fourth item in the sentence weakens the three that matter |
| Where the warning appears | (a) Analyze pre-flight only; (b) pre-flight and a Home notice after the run; (c) Home only | (b): before the run is when the user can still choose; after it is when they look at the plots |

**Change** (for the recommended answers).

1. `pipeline/auto_threshold_pass.py`: the pass records its own values with their provenance in a sibling key `cell_gating.thresh_frac_on_auto: {channel: {"value": float, "z_handling": str | None}}` (an unruled name, below). `_apply_thresholds_to_pipeline_info` writes a channel when it is absent from `thresh_frac_on`, **or** when `thresh_frac_on[ch]` equals `thresh_frac_on_auto[ch]["value"]` (the user has not changed it since the pass wrote it) and `thresh_frac_on_auto[ch]["z_handling"]` differs from this run's. A value with no auto record is the user's and is never touched, which keeps today's behaviour for every existing sidecar. The log line says which channels were replaced and why.
2. `review/persistence/cell_gating.py` (or wherever the Review side writes `thresh_frac_on` — find the writer with a grep for `thresh_frac_on`): a user edit of a channel's threshold removes that channel from `thresh_frac_on_auto`, so the value becomes the user's. Without this, (1) would overwrite a value the user had accepted by leaving it.
3. `pipeline/zstack_record.py`: `handling_changed(prior_block, current_opts) -> str | None` returning the prior handling's words when it differs (the same words as P5's receipt), used by both surfaces below.
4. `analyze/preflight.py`: when the output folder's `z` block names a handling other than the form's, one line in the pre-flight strip: `This output was measured on <Max projection>. Thresholds you set, gates and the focus cut were set on those intensities; check them after this run. Automatic thresholds are estimated again.` The wording is proposed, and is put to the user with the table (§6 wording discipline).
5. `review/features/home/`: a notice on Home when the dataset's `z` block's handling differs from the handling recorded when the user last saved a gate or threshold. That needs the handling stamped beside the user's settings when they are saved; if the user chooses (a) for the warning surfaces only, the Home notice is dropped and this step with it. The stamp, if built, is a key inside `cell_gating` (`z_handling_at_save`, unruled), written by the same writer as (2).

**Tests.** New `tests/test_zstack_rescale_warning.py`:
- `test_an_auto_threshold_is_re_estimated_after_a_handling_change` (sidecar with `thresh_frac_on {"gfp": 100}` and `thresh_frac_on_auto {"gfp": {"value": 100, "z_handling": null}}`, run's handling `max`, estimate 250 → 250 written);
- `test_a_user_threshold_is_never_replaced` (no auto record → stays 100; and an auto record whose value differs from the current one, i.e. the user edited it → stays);
- `test_the_same_handling_keeps_the_auto_value` (auto record with `max`, run `max` → unchanged: re-estimating on every run would make the value drift run to run);
- `test_editing_a_threshold_in_review_makes_it_the_user_s`;
- `test_preflight_says_the_handling_changed` and `test_preflight_says_nothing_when_it_did_not` (through the real Analyze tab's pre-flight path, the exact sentence).

**Wrong implementation.** (a) Overwriting every channel whenever the handling changed: `test_a_user_threshold_is_never_replaced` rejects it. (b) Re-estimating on every run: `test_the_same_handling_keeps_the_auto_value` rejects it. (c) Deciding "auto" from equality with the new estimate.

**Break it.** Drop the equality check against `thresh_frac_on_auto[ch]["value"]`: the edited-value case of `test_a_user_threshold_is_never_replaced` fails with 250.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_rescale_warning.py tests/test_analyze_preflight.py` and the auto-threshold-pass and cell-gating persistence test files `lane_needed.py fast` names; `scripts/test.sh --remote` if `services/remote_process.py`'s post-batch pass is reached (it calls the same function).

**Docs.** README_WellViewer.md: what happens to thresholds, gates, the focus cut and colour ranges when the Z handling changes, item by item, as decided. ARCHITECTURE.md: `thresh_frac_on_auto` and the rule for when the pass may replace a value.

**Review.** That the answers to the table are recorded in the tracker's §8a before the code, with the date; that no existing sidecar's thresholds change on the first run after this lands (no auto record means the user's); that the strings are the approved ones.

**Files.** `pipeline/auto_threshold_pass.py`, `pipeline/zstack_record.py`, `review/persistence/cell_gating.py` (or the writer the grep finds), `analyze/preflight.py`, a file under `review/features/home/` for the notice (only under option (b) of the last item), new `tests/test_zstack_rescale_warning.py`, `_Docs/Markdowns/README_WellViewer.md`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### P10 — The per-cell focus column on a projection: qualified or not offered, decided by a measurement

Must land first: **P2** (a run that can measure on a projection at all). **This row has a measurement and a
decision gate**: the tracker says "decided with the measurement in hand", so the implementer's first task is the
measurement, whose result goes into the tracker's §4 as a new row (`M10`, or the next free number) and is put to
the user with the options below. No product code is written before the answer.

**Reproduce first.**

1. `pipeline/field_quality.py:160 edge_focus(image, mask)` measures the width of the intensity transition at a nucleus's own outline on the frame that was segmented and corrected. Its docstring's table shows it is independent of brightness and size on a single plane. Nothing measured it on a max or mean projection, where each pixel comes from a different plane: under **max**, the brightest plane near each pixel wins, which tends to take the in-focus rim for some of the outline and a blurred halo for the rest; under **mean**, every out-of-focus plane widens the edge, so a perfectly focused stack still reads soft. Under **best_focus** and **plane** the frame is a real plane and the column means what it always meant.
2. The column is offered by `analyze/qc_controls.py:200 MEASURE_FOCUS` (`--no_focus_metric` off by default), its cut by `FOCUS_MIN` (209), and it is applied in Review by `review/data/focus_gate.py`, whose docstring says the cut is absolute and comparable across plates. On a projection that claim is unmeasured.

**The measurement.** A scratchpad script (not a test; its numbers go into the tracker): render synthetic nuclei (the same disc-with-shot-noise fixture `edge_focus`'s docstring table was made with, 20 px across) into stacks of 11 planes with a Gaussian blur growing with the distance from a focal plane z0, for three focus states (z0 at the middle, z0 at plane 1, z0 outside the stack), and with nuclei at different depths in one field (a tilted coverslip). Report, for each of `max`, `mean`, best-focus plane and the true in-focus plane: the median `edge_focus` per state, and whether the ordering "in focus > slightly off > far off" holds. If the public `Fluo-N3DH-CHO` data (§4a) is readable in this container (it needs `imagecodecs`, row E0), repeat on one of its fields with the silver-truth labels as masks. State which numbers are synthetic.

**The decision** (to the user, with the table):

| Option | What a run computes | When it is right |
|---|---|---|
| (a) Keep the column under every handling; say what it was measured on (the Cell Gating focus row reads `Focus (measured on the max projection)` and the `z` block is the record) | the same column, qualified | the measurement shows the ordering holds on projections and the values are in the same range |
| (b) Keep it under `best_focus` and `plane` only; under `max` / `mean` the *Measure per-cell focus* box is disabled with a reason (`Measured on one plane only. Choose Best-focus plane or One plane.`, wording to be approved) and the run writes no column | no column on projections | the measurement shows a projection's value does not order focus states, or sits on another scale so that a cut set on one plane would misjudge |
| (c) Measure it on the best-focus plane even when the frame measured is a projection | a column from a frame other than the measured one | only if the user wants focus evidence under a projection and accepts that it describes another frame; the column name or description must then say so |

**Change** (specified for both (a) and (b); build the chosen one).

- (a): `review/data/focus_gate.py` and the Cell Gating focus row read `dataset.pipeline_info["z"]["handling"]` (P3) and qualify the label; `pipeline/field_quality.py` unchanged; README says the cut is not comparable between a projection run and a plane run.
- (b): `analyze/qc_controls.py`: `MEASURE_FOCUS` and `FOCUS_MIN` gain a `disabled=` predicate reading `analyze.z_handling` in (`max`, `mean`) with the reason; `services/pipeline_service.py` emits `--no_focus_metric` in that case (the box's value is ignored, as the nanowell tooltip already describes for nanowell runs); `pipeline/cli_args.z_options_from_args` (P1) sets `args.no_focus_metric = True` under `max` / `mean` so a command-line run agrees, and that normalisation happens **before** the settings digest is computed, so it is one digest; `review/data/focus_gate.py` says `Not measured: this run measured a projection.` where it now says the column is absent.

**Tests.** New `tests/test_zstack_focus_column.py`, after the decision: for (a), `test_the_focus_label_names_the_projection` and `test_a_plane_run_s_label_is_unchanged`; for (b), `test_measure_focus_is_disabled_under_a_projection` (drive the Z card's combo to Max and read the box's enabled state and its reason, CLAUDE.md §7.6 #1), `test_the_argv_carries_no_focus_metric_under_max`, `test_the_cli_drops_the_column_under_max` (the CSV of a 64×64 `--z_handling max` run has no `qc_edge_focus`), `test_best_focus_keeps_the_column`.

**Wrong implementation.** For (b): disabling the box on the form while the CLI still writes the column — `test_the_cli_drops_the_column_under_max` rejects it. For (a): qualifying the label from the form's current setting instead of the dataset's record — a test with a dataset recorded `max` and a form at `plane` rejects it.

**Break it.** (b): remove the normalisation in `z_options_from_args`: `test_the_cli_drops_the_column_under_max` fails finding the column.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_focus_column.py` and the focus-gate and QC-controls test files `lane_needed.py fast` names.

**Docs.** The tracker's §4 gains the measurement row with its numbers and method; §8a gains the user's answer. README_WellViewer.md: the focus column under each handling. ARCHITECTURE.md: the rule, wherever the focus column is described.

**Review.** That the measurement's numbers are in the tracker with their method and the word "synthetic" where they are; that the decision was the user's; that a projection run and a plane run cannot silently share a focus cut.

**Files.** (a): `review/data/focus_gate.py`, the Cell Gating focus row's view file (find with a grep for `qc_edge_focus` under `review/features/qc/`); (b): `analyze/qc_controls.py`, `services/pipeline_service.py`, `pipeline/cli_args.py`, `review/data/focus_gate.py`. Either: new `tests/test_zstack_focus_column.py`, `_Docs/Markdowns/Z_STACK_TRACKER.md` (§4 and §8a rows only), `_Docs/Markdowns/README_WellViewer.md`, `_Docs/Markdowns/ARCHITECTURE.md`. `pipeline/field_quality.py` is in the tracker's list but neither option changes it.

#### P11 — The smFISH-and-projection note (optional)

Must land first: **P5** (the card and its help-label mechanism). **Decision gate**: the tracker marks this row
as added without being asked and to be declined if unwanted. The orchestrator asks the user once; if declined,
the row is `declined` with that reason and nothing is built.

**Reproduce first.**

1. The note's claim is that spots at different depths merge in a projection, so a dense cell's spot count is low. smFISH counting is `<token>_smfish_count`, the above-threshold count after the LoG filter on the measured frame (§10.1's CSV paragraph). Under `max`, two spots at the same (y, x) on different planes become one; under `mean` both are dimmed by the out-of-focus planes, so some fall below threshold. Under `plane` and `best_focus` spots off that plane are simply absent. So the sentence is true of `max` and `mean`; under `plane` / `best_focus` a different sentence is true (spots on other planes are not counted). Confirm both with a scratchpad script on a two-plane stack with two spots stacked in z, before writing either sentence.
2. **The tracker says "the smFISH tab's Details"; the smFISH tab has no Details surface.** The only status surface is `_smfish_status_label` (`review/features/smfish/tab_view.py:258`), whose text the controller sets (about lines 456 and 734 of the smFISH controller). The note goes there, or in the tab's existing help text if it has one; no new disclosure is built for one sentence.

**Change.**

1. `analyze/z_stack_section.py`: a help-role label at the card's foot, shown when the form's channels include an smFISH channel (the form state's smFISH token list) and the handling is `max` or `mean`: `Spots at different depths merge in a projection, so dense cells are undercounted. Best-focus plane or One plane counts the spots on one plane only.` (proposed wording; put it to the user with the gate question).
2. `review/features/smfish/`: when `dataset.pipeline_info["z"]["handling"]` is `max` or `mean`, the controller's status text gains `Counted on the max projection: spots at different depths merge.` (or `mean projection`); under `plane` / `best_focus`, `Counted on one plane: spots on other planes are not counted.`; nothing for a dataset with `handling: None` unless its `z` block says the input had stacks, in which case `Counted on plane 1 of each stack (earlier version).` — H2's wording family, coordinated with R12.

**Tests.** New `tests/test_zstack_smfish_note.py`: `test_the_card_note_shows_for_smfish_under_max`, `..._is_hidden_without_smfish`, `..._is_hidden_under_one_plane` (driving the real controls); `test_the_smfish_status_names_the_projection` (a dataset whose block says `mean`: the exact sentence), `test_the_smfish_status_is_silent_on_a_flat_dataset`.

**Wrong implementation.** Showing the note whenever smFISH is on, whatever the handling: `..._is_hidden_under_one_plane` rejects it. Reading the handling from the Analyze form in Review instead of the dataset's record.

**Break it.** Drop the handling condition from the card note's visibility: `..._is_hidden_under_one_plane` fails.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_smfish_note.py` and the smFISH test files `lane_needed.py fast` names (one or two at a time if any builds an app).

**Docs.** README_WellViewer.md: one sentence in the smFISH section and one in the Z stack card's description.

**Review.** That the sentences are the approved ones and that each is true of the handling it appears under (the scratchpad confirmation).

**Files.** `analyze/z_stack_section.py`, `review/features/smfish/controller.py` (or the controller module that sets `_smfish_status_label`'s text), new `tests/test_zstack_smfish_note.py`, `_Docs/Markdowns/README_WellViewer.md`.

## Names this section needs that §10.1 does not rule

| Proposed name | Where | Why |
|---|---|---|
| `pipeline/zstack_record.py`, with `Z_KEYS`, `page0_settings_key`, `read_z_block`, `z_conflict`, `merge_z_block`, `z_block_for_run`, `merge_fetched_z_block`, `handling_changed` | P1, P3, P6, P9 | The `z` block is read and written by the pipeline, the remote client (`services/remote_fetch.py`, `services/remote_finished_wells.py`, `services/remote_run_state.py`) and Review. `pipeline/zstack.py` imports numpy and tifffile at module scope (§10.1), which the remote client must not need; a standard-library-only sibling is the one place for the block's rules. Must join `services/remote_manifest.py` |
| `z_options_from_args(args, error)` | P1, `pipeline/cli_args.py` | The validation and normalisation of the four flags, called by `main` and by `settings_key_from_argv`, after the pattern of `tracking_options_from_args` / `nanowell_options_from_args` |
| `Z_NOT_YET_WITH` (constant), `Z_VOLUME_NOT_BUILT` (constant) | P1, P5 | The two temporary refusals' sentences, shared by the CLI and the card, and deleted by K0/N1 and V1 respectively |
| `load_2d_reduced(source, z_spec, *, phase, focus_index, name)` and its result `ReducedFrame(image, ceiling, sat_frac_planes, plane_index, planes_total)` | P2, P7, `pipeline/io.py` | One load-and-reduce for every 2-D reader (image group, blanks, auto-threshold, the Playground's loose file), so saturation-before-reduction and the phase rule are written once. It wraps S1's `read_stack` / `reduce_stack` / `best_focus_index` |
| Field-record keys `z_planes` and `phase_plane_index` | P2, P3 | `z_planes` is the measured member's depth per field (a mixed plate's depth varies by field; `planes_total` is the plate's). `phase_plane_index` is the plane a phase channel took under max / mean / best_focus (§8 Q9), which Review must show for a `--phase_output reference` channel and the auto-threshold pass must read; §10.1 records only the segmentation channel's `best_focus_plane_index` |
| `FOCUS_PLANE_KEY` and `focus_planes(block)` | P3, `pipeline/field_quality_record.py` | One spelling of the key and one reader, used by P8 and R1 |
| `ZProbe(planes, sampled, mixed, z_step_um, z_import)` and `probe_z_stacks(input_dir, *, sample_wells=3)` | P4, `services/input_resolution_service.py` | The Analyze input's stack detection, run on a worker; P5 reads it |
| `DetectedLayout.z_planes` | P4, `services/run_detect.py` | Run-time detection's default of `max` for a stack input |
| AnalyzeFormState fields `z_handling`, `z_plane`, `z_range`, `z_step_every`, `z_stacks`; store binds `analyze.z_handling`, `analyze.z_plane`, `analyze.z_range`, `analyze.z_step_every`; spec ids `analyze_z_handling`, `analyze_z_plane`, `analyze_z_range`, `analyze_z_step_every` | P5 | The card's state, in the form's existing naming pattern (`track_*`, `analyze.track_*`) |
| `_emit_z_flags(args, opts)` | P5, `services/pipeline_service.py` | Pattern of `_emit_tracking_flags` |
| `ZStackSection` mixin with `_build_z_stack_section`, `_z_option_values`, `_z_validation_error`, `_apply_z_settings`, `_on_z_probe_changed`; predicate `z_setting_dropped` | P5 | Pattern of the tracking section |
| `refuse_remote_z_incremental(argv, output_dir)` | P6, `services/remote_run_state.py` | Beside the two existing remote incremental refusals; the host never sees `--incremental`, so only the client can refuse |
| `focus_on_end_plane(plane_index, plane_indices)` | P8, `pipeline/field_quality.py` | The one derivation of `best_focus_edge` |
| Triage kind `KIND_FOCUS_EDGE = "focus_end_plane"` | P8, `review/features/home/triage/collect.py` | A new finding kind; R12 should build on it, not add another |
| `cell_gating.thresh_frac_on_auto` (`{channel: {"value", "z_handling"}}`) and, only if the Home notice is chosen, `cell_gating.z_handling_at_save` | P9 | The provenance that lets the auto-threshold pass tell its own value from the user's; without it the stale-threshold defect cannot be fixed without overwriting user values |
| Tracker measurement row `M10` (focus on projections) | P10 | The measurement the row says the decision needs |
| Test files `tests/test_zstack_cli.py`, `test_zstack_reuse.py`, `test_zstack_reduce_run.py`, `test_zstack_record.py`, `test_zstack_input_probe.py`, `test_zstack_card.py`, `test_zstack_card_phone.py`, `test_zstack_remote.py`, `test_zstack_playground.py`, `test_zstack_focus_edge.py`, `test_zstack_rescale_warning.py`, `test_zstack_focus_column.py`, `test_zstack_smfish_note.py` | all | Within §10.1's `tests/test_zstack_*.py` rule; listed so the orchestrator can see no two rows claim one file |

## Contradictions with §7 or §8 found while reading the code

| Row | What the tracker says | What the code shows |
|---|---|---|
| P1 | "an incremental run whose handling differs from a recorded one refuses or redoes, never mixes" — written as though mixing were the special risk of Z | Mixing is what an incremental run does today for **any** changed setting: `process_microscopy.py` 2050–2075 sets `prior=None` and recomputes, and `pipeline/io.py:858–970 merge_records_into_gz_csv` keeps the existing row on `(well, fov, timepoint, nucleus_id)`, so old and new rows end up in one CSV recorded under the new digest. The remote path is worse: `services/remote_staging.py:642 _done_here` takes finished fields "whatever settings it was made under" and the host never sees `--incremental`. P1 and P6 refuse it for the Z keys only; the general defect needs its own row |
| P1 | "keeps its numbers until it is re-run with Redo it" | Holds only if the reuse check gains a second key: adding the flags to `KEYED_ON` makes every page-0 well's digest differ, and `finished_output` recomputes it. The page-0 key must be confined to the whole-well skip, or it becomes a per-field reuse that mixes (above) |
| P1 / H2 | H2: "a count in `pipeline_info.json`" of multi-page inputs; §10.1: `z.page0_wells` lists wells kept from page 0 | Two records of overlapping facts. P1 writes `page0_wells`; H2 should read and count from it rather than add a second key, or the two will disagree on a plate with some wells re-run |
| P2 | Files include `pipeline/tracking.py`, `pipeline/nanowell_task.py`, `nanowell_tiles.py`, `nanowell_preview.py` | K0 ("the raw nuclear image is read through the shared reader and reduced as the run reduced it") and N1 ("this is also where a nanowell run reduces a stack in the 2-D modes") claim the same readers and depend on P2. Specified here as theirs; P1 refuses `--z_handling` with `--track` or `--nanowell_format` until they land. That refusal contradicts §6.13's "Disabled reasons removed: Nanowell runs measure a projection. · Tracked runs measure a projection." for the interval only, and must be gone before the integration branch reaches `main` |
| P2 | §8 Q9 and §10.1 rule the phase channel and best focus for measured fields | Nothing decides a **blank** (empty-well) frame under `best_focus`: it has no nuclei for "the sharpest plane of the segmentation channel". Specified as the mean of the considered planes; the user should confirm |
| P2 | (silent) | `--phase_output reference` (the default) archives no phase `_tophat` on the ground that the phase frame *is* the input member (`pipeline/output_images.py:201–217`). Under a reduction the measured phase frame is one chosen plane of a stack member, so every reader of the referenced member (Review through R1, the auto-threshold pass) must know which plane; hence the unruled `phase_plane_index` |
| P5 | "the five values offered under two captions" | P1 refuses `volume` until the V rows land, and V10 owns `Whole volume (3-D)` and the `Z step (µm)` row. P5 can offer only the four values of *One image per stack*; the second caption arrives with V10 |
| P6 | Files: `services/remote_run_id.py`, `services/remote_staging.py`, `services/remote_batch_staging.py`; "upload estimate" | None needs a change: `pipeline_argv_digest` already hashes every unlisted flag (137–164), the estimate (`services/remote_runner.py:309`) sums archive sizes that already include every plane, staging is per member name, and `batch_pipeline_argv` passes the run's argv to every batch. What does need a change is not listed: `services/remote_process.py`'s whitelist (listed) and a client-side incremental refusal in `services/remote_run_state.py` and `services/pipeline_runner.py` (not listed) |
| P7 | Depends on P2 and R1 | Also needs P3: the Playground can only show "the frame a run would measure" for a dataset from the run's recorded `z` block and the per-field plane indices |
| P7 / N6 | P7: "the nanowell *Test detection…*"; N6: "*Test detection…* and the Playground in a stack run" (depends on P7) | Two rows own the same surface. Specified as N6's |
| P8 | "counted in the run summary", files `pipeline/run_report.py` | `pipeline/run_report.py:531 summarize` is the coverage line and holds no field data; the field-level end-of-run sentence is `pipeline/field_quality_record.py:220 summarize`, which the Analyze pre-flight quotes. The count goes there |
| P8 / R12 | R12: "Home ▸ Pipeline Info and QC Triage", depends on P3 and P8 | Both edit `review/features/home/triage/`; P8 must land first and R12 must build on its kind |
| P9 | "says that saved thresholds … were set on a different intensity scale" — a warning | One item is a defect, not a missing warning: `pipeline/auto_threshold_pass.py:70` never overwrites a channel already in `thresh_frac_on`, and the block does not record whether the pass or the user wrote it, so after a handling change the new automatic estimate is discarded and the old one (made on other pixels) keeps gating. Fixing it needs provenance the sidecar does not carry |
| P10 | Files include `pipeline/field_quality.py` | Neither option (qualify the column, or withhold it under a projection) changes `edge_focus`; the edits are in `analyze/qc_controls.py`, `services/pipeline_service.py`, `pipeline/cli_args.py` and `review/data/focus_gate.py` |
| P11 | "the smFISH tab's Details" | The smFISH tab has no Details surface; its only status text is `_smfish_status_label` (`review/features/smfish/tab_view.py:258`), set by `review/features/smfish/controller.py`. Also, the note's sentence is true of `max` and `mean` only; under `plane` and `best_focus` a different sentence is true |
| §3.3 (as used by P1) | "every non-underscore key of shared kwargs is forwarded" | True, but `shared_kwargs` in `process_microscopy.main` (2733–2790) is a hand-written dict: a new option is forwarded only when someone adds it there, which is why P1 names that edit explicitly |
