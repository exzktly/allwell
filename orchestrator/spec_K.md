### 10.9 Section K

Read against HEAD `eebd013` (branch `claude/kind-hypatia-zqnzam`). Line numbers are as of that commit and will
have moved by the time a row starts: find each symbol by name. `pipeline/zstack.py` does not exist yet (S1 is
open), nor do the names sections H, S, P and V add; every reference to them is to the name §10.1 rules or to the
name the specification of that section proposes (`spec_HS.md`, `spec_P.md`), and is marked as such where it
matters. K12–K14 are `deferred` and have no specification.

Section K is in two stages (§5). **K0 belongs to stage 1**: it makes the tracking step work on a stack input
under the four 2-D values of *Measure on*. **K1–K11 and K15 belong to stage 2**: they track the 3-D objects of a
*Whole volume* run, and they are written against code that V1b, V3 and V4 have not built yet, so each of them
names the seam it expects V4 to have left and says what to do if it is not there (stop and report, §10.0
*Implementer* 1). K4 is gated on measurement M6 and K9 on M7; both specifications have two branches, one per
outcome, and the orchestrator hands out the branch the measurement chose.

Common to every row: tests run through `scripts/test.sh` only, with `ALLWELL_TEST_WORKERS=1` (§10.0), and the
guard family runs as a set before the row is handed back:

`ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_optional_returns_declared.py tests/test_no_unbound_names.py
tests/test_no_silent_except.py tests/test_safe_helpers_used_right.py tests/test_architecture_contracts.py
tests/test_layering.py tests/test_guardrails.py tests/test_complexity_ratchet.py tests/test_monolith_budgets.py
tests/test_stale_app_attrs.py tests/test_doc_version_sync.py tests/test_ctx_app_burndown.py` and `ruff check .`

Each specification's **Run** line names only what it adds to that. Tracking's own test files are in the fast lane
except where a row says otherwise; `tests/test_tracking_page_app.py` and `tests/test_tracking_first_visit_app.py`
build a `ReviewApp` and run one at a time with `-m ""`.

Three facts about the tracking step hold for every row, and a worker who forgets one will build the wrong thing:

1. **The step runs in its own process and its own environment** (`pipeline/tracking_launch.py:1–30`,
   `_step_argv` 164). It receives nothing from the pipeline but its argv. Whatever the step needs to know about the
   run (the Z handling, the phase channel, the Z step) must be a flag of `python -m pipeline.tracking`
   (`pipeline/tracking.py:1734 build_parser`), added to `_step_argv`, and present in
   `tests/test_track_step.py`'s check that every flag the launcher passes is one the parser knows.
2. **`pipeline/tracking.py` imports no heavy package at module scope** — `tests/test_track_step.py:1135
   test_the_module_imports_no_heavy_package_at_module_scope` forbids `tifffile`, `skimage`, `torch`, `trackastra`,
   `networkx` and `geff` there. `pipeline.zstack` imports `tifffile` at module scope (§10.1) and `pipeline.io`
   imports `skimage` and `imageio`, so both are imported **inside** the functions that use them, as `_header` and
   `_read_2d` import `tifffile` today.
3. **`pipeline/track_tables.py` imports only the standard library, numpy and pandas** (its docstring, lines 1–16),
   because Review and the Datasets tools import it. Nothing in section K adds a first-party imaging import to it.

#### K0 — The tracking step on a stack input in the 2-D modes

Must land first: **P2** (`pipeline.io.load_2d_reduced` and `ReducedFrame`, `spec_P.md` P2), **H7**
(`pipeline.tracking._read_raw_plane`, `spec_HS.md` H7), and through them **S1** and **P1**. Lands before **P5**
is handed out if possible; if P5 is already in, this row also edits its run-problem check (below).

**Reproduce first.**

1. Today a stack input is never tracked. `pipeline/tracking.py:494 _header` returns `tif.pages[0].shape`, so a
   three-page raw member reports `(H, W)` and passes the 2-D check in `read_field_stacks` (533; the raw loop is
   551–557); `field_memory_bytes` (456) is then given the itemsize of one page; and `_read_2d` (503, called at 572
   for every raw member) decodes the whole member with `tifffile.imread`, gets `(3, H, W)` and raises
   `FieldSkipped("… is not a 2-D image")`, so the field's record entry is `skipped`. Show it with a scratchpad
   script on the fixture of `tests/test_track_step.py:68 build_well`, with one raw member replaced by
   `tif(np.stack([frame(1), frame(2), frame(3)]), photometric="minisblack")` (the `photometric` keyword matters:
   `spec_HS.md`'s first contradiction records that tifffile writes a three-plane array as one planar-RGB page
   without it). After H7 lands the same script reads page 0 instead (H7 routes 572 through `_read_raw_plane`,
   which reads plane 0). Either way the step never reduces the stack as the run did.
2. Today a tracked run cannot be asked for a Z handling at all: P1 refuses `--z_handling` with `--track`
   (`Z_NOT_YET_WITH`, `spec_P.md` P1 change 2), and P5's card reports the same sentence as a run problem while
   *Track cells* is on. Both halves are this row's to remove (the nanowell half is N1's).
3. The reuse key has no Z: `pipeline/track_tables.py:1373 field_is_current` compares `labels_digest`, `mode`,
   `model`, `weights_hash`, `trackastra_version`, `drift_correction` and `tile_max_cells`, and
   `pipeline/tracking.py:1522–1533` adds the record's format and the field's gaps. In a 2-D mode the label images
   can be byte-identical under two handlings (a sparse field segments the same under max and best focus) while the
   raw images handed to the linker differ, so the stored links would be kept for an input the linker never saw.
4. The record cannot carry it: `build_record` (`track_tables.py:942`) checks `provenance` and every field entry
   against the exact key tuples `_PROVENANCE_KEYS` (919) and `_FIELD_KEYS` (926), and `RECORD_FORMAT_VERSION` is
   1 in two places that `tests/test_track_launch.py` holds equal (`track_tables.py:96`,
   `tracking_launch.py:71`).
5. The step never learns which channel is phase. Under `cellpose_labelfree` (`pipeline/cli_args.py:877
   apply_labelfree_preset`) the nuclear slot *is* the phase channel, and §8 Q9 has a phase channel take its own
   best-focus plane under max, mean and best focus. `tracking_options_from_args` (`cli_args.py:678`) passes the
   nuclear token, the schema and the separator, and no phase token.

**Change.**

1. `pipeline/cli_args.py`:
   - Remove the tracking half of P1's refusal: `z_options_from_args` refuses `--z_handling` with `--nanowell_format`
     only, and the constant's sentence loses "tracking" (`Z handling is not yet available with nanowell runs.`).
     If N1 has already removed its half, delete `Z_NOT_YET_WITH` and its condition entirely.
   - `tracking_options_from_args` (678) adds two keys to the options it returns: `"z"`, the run's Z request as
     `{"handling": args.z_handling, "plane_index": args.z_plane_index, "range_index": args.z_range_index,
     "step_every": args.z_step_every}` (the values exactly as P1's `z_options_from_args` left them on *args*, so
     the range is P1's canonical `"A:B"` string and a stride of 1 is already `None`), and `"phase_token"`,
     `str(args.phase_token or "")`. Its docstring gains that it must be called after `z_options_from_args`;
     check in `process_microscopy.main` (the calls at about 2668–2669) that P1 placed the Z call before it, and move
     it if not.
2. `pipeline/tracking_launch.py:164 _step_argv` appends `--z_handling`, `--z_plane_index`, `--z_range_index` and
   `--z_step_every` for each value of `options["z"]` that is not `None`, and `--phase_token <token>` when the token
   is not empty. An options dict without `"z"` (a test's, or one built before this row) adds nothing. Raise
   `RECORD_FORMAT_VERSION` at line 71 to 2 with `track_tables`' (below).
3. `pipeline/tracking.py`:
   - `build_parser` (1734): the four flags with the pipeline's own names and meanings (`--z_handling` with
     `choices=pipeline.zstack.REDUCTIONS` — hard-code the tuple `("max", "mean", "best_focus", "plane")` with a
     comment naming `REDUCTIONS`, because importing `pipeline.zstack` here would import `tifffile` at module scope —
     `--z_plane_index` int, `--z_range_index` str, `--z_step_every` `_positive_int`), and `--phase_token`
     (default `""`). `volume` is not a choice here; K1 adds it.
   - The raw read. H7's `_read_raw_plane(archive, member, shape)` becomes
     `_read_raw_plane(archive, member, shape, z_spec=None, *, phase: bool = False) -> tuple[np.ndarray, int | None]`,
     returning the frame and the plane index it took (`None` for a projection or a 2-D member):
     - `z_spec is None` or its `handling is None`: exactly H7's behaviour, plane 0, in the member's dtype — the
       frame a run without a handling measured (H2's page-0 run). The returned index is `0` for a stack, `None`
       for a 2-D member.
     - otherwise: `pipeline.io.load_2d_reduced(io.BytesIO(archive.read(member)), z_spec, phase=phase,
       name=member)`, imported inside the function. Under `max`, `plane`, `best_focus` and the phase rule every
       value of the result is a value of one integer plane, so the frame is cast back to the member's dtype
       (`ReducedFrame.image.astype(dtype)`, after checking `np.array_equal(cast.astype(np.float32), image)`, which
       must hold; if it does not, keep `float32`). Under `mean` it stays `float32`. Why: the stacks handed to the
       linker are then byte-identical to those of a plate projected at import and tracked with no handling, which
       is the oracle the tests below rest on (T4's rule applied to tracking).
     - Best focus is **not** passed in. `load_2d_reduced` computes `best_focus_index` on the nuclear stack itself
       when no `focus_index` is given; the run chose its plane on the same member (the segmentation channel,
       §10.1, `spec_P.md` P2 change 2) with the same function over the same planes, so the two choices agree by
       construction. A test holds that (below); reading the field-quality record instead would give the step a
       file it does not otherwise read and a second source of the same fact.
     - A `ValueError` from the reduction (a range or plane beyond the member's depth, `spec_P.md` P2 change 1) is
       re-raised as `FieldSkipped` with its own message: the field is named in its record entry with the member
       and the depth, never measured on another plane.
     - The shape check H7 keeps (`pixels.shape != shape`) applies to the reduced frame.
   - `read_field_stacks(in_zip, out_zip, frames, fov, *, max_bytes=None, z_spec=None, phase=False)` (533):
     - The raw header loop (551–557) reads, per raw member, its page shape and dtype (`_header`, unchanged) and its
       depth (`pipeline.zstack.page_count`, inside the function; it decodes no pixel). A page that is not 2-D is
       refused as today. The labels' header check (548–550) is unchanged: a label member must be 2-D in a 2-D
       mode, and a 3-D label image is K1's.
     - The memory check counts planes: `field_memory_bytes(n_frames, shape_px, image_itemsize, *,
       stack_planes: int = 1, stack_itemsize: int = 0) -> int` returns today's figure plus
       `stack_planes * rows * cols * (stack_itemsize + 4)` when `stack_planes > 1` — one raw stack decoded at a time
       and its `float32` working copy, which is the transient peak of a per-frame reduction. `image_itemsize` is the
       itemsize of the frame kept (4 under `mean`, the member's otherwise). `stack_planes` is the deepest raw
       member of the field.
     - Each raw member is read with `_read_raw_plane(raw_zip, member, shape, z_spec, phase=phase)`; the stacked
       images keep today's dtype rule (one dtype kept, two become `float32`).
     - `FieldStacks` gains `plane_indices: tuple[int | None, ...]` (one per frame, the index `_read_raw_plane`
       returned) and `z_planes: int` (the deepest raw member, 1 for 2-D input). The dataclass's docstring says
       what each holds.
   - `track_well` (1453) and `main` (1800): `track_well(..., z_spec=None, phase_token="")`; `main` builds
     `z_spec = ZSpec.from_args(args)` (imported inside `main`) only when `args.z_handling` is set, else `None`, and
     passes `phase=is_phase_token(nuclear_token, phase_token)` down (`pipeline/output_images.py:121`, imported
     inside the function; the same comparison the pipeline uses).
   - The record: `_well_record` (1392) passes `provenance["z"]` (below), and `track_field` (1317) adds the two new
     field keys to its entry from `stacks`.
4. `pipeline/track_tables.py`:
   - `RECORD_FORMAT_VERSION = 2` (96), with the comment saying what 2 added.
   - `_PROVENANCE_KEYS` gains `"z"`; `_FIELD_KEYS` gains `"z_planes"` and `"plane_index_by_timepoint"`.
     `untracked_field` (975) writes `z_planes: None` and `plane_index_by_timepoint: None`.
   - `provenance["z"]` is always a dict, never `null` (so `_recorded_equals` can compare it):
     `{"handling": str | None, "plane_index": int | None, "range_index": [A, B] | None, "step_every": int,
     "phase_plane": bool}`. `step_every` is 1 when unset (the form of P1's `z` block in `pipeline_info.json`,
     §10.1). `phase_plane` says whether the nuclear frame took the phase channel's own plane (§8 Q9). A run with no
     handling records `{"handling": None, "plane_index": None, "range_index": None, "step_every": 1,
     "phase_plane": False}`. One helper builds it, `z_provenance(z_options: Mapping | None, *, phase: bool) ->
     dict`, so the step and the reuse check spell it once.
   - `plane_index_by_timepoint` per field: `{timepoint: index}` for the frames where one plane was taken
     (`plane`, `best_focus`, the phase rule, and plane 0 of a stack read with no handling), `null` when every frame
     is a projection or the input is 2-D. It is what R10 reads to say which plane a film shows.
   - `field_is_current(..., z: Mapping)` — a new keyword-only key, compared as `_recorded_equals(provenance.get("z"),
     dict(z))`. Its reason, for `tests/test_reuse_is_keyed_completely.py`: *the raw frame handed to the linker is
     the run's reduction of the nuclear stack; under another handling, plane, range or stride, or with the phase
     rule on or off, the linker is given other pixels even where the label images are byte-identical, and
     Trackastra's association uses the image, so the links can differ.* The docstring's list of deliberate
     non-keys is unchanged.
   - `read_record` (1178) is unchanged: it already reads every version up to the current one, so Review reads a
     format-1 record, in which `provenance` has no `"z"` and fields have no `z_planes`. Every new reader of these
     keys uses `.get` with the format-1 meaning (`z` absent = no handling; `z_planes` absent = not recorded, never
     1).
5. Reuse across the version change: `track_well`'s gate (1526) keeps `old_record.get("format_version") ==
   tt.RECORD_FORMAT_VERSION`, so every format-1 record is relinked once on the next tracked run of its well. That is
   deliberate and costs linker time only: a format-1 record carries no handling, and reading its absence as "no
   handling" is right for a 2-D input but cannot be told apart from a record an earlier build wrote for a stack
   read at page 0. Say so in ARCHITECTURE.
6. The Motile Tracker bundle reads the step's frames through the step's own reader
   (`review/features/tracking/bundle_compute.py:327 write_bundle` → `tracking.read_field_stacks(in_zip, out_zip,
   frames, fov)`, the module docstring's "so what the editor shows is what the step saw"). Left alone, a bundle of a
   stack plate tracked under `max` would send page 0 as `nuclear.tif`: a silent substitution of exactly the kind
   CLAUDE.md §7 forbids. So `pipeline/tracking.py` gains `z_spec_from_record(record: Mapping) -> tuple[ZSpec | None,
   bool]` (the spec and the phase flag a record's `provenance["z"]` describes; `(None, False)` for a format-1 record
   or a run with no handling), and `write_bundle` passes both to `read_field_stacks`. The bundle's format does not
   change: `nuclear.tif` is still `(T, Y, X)`, now the frames the linker saw. K9 owns the bundle's 3-D form.
7. If P5 is in: `analyze/z_stack_section.py`'s `_z_validation_error` stops reporting `Z_NOT_YET_WITH` while
   *Track cells* is on (it keeps the nanowell half until N1), and P5's `test_z_with_tracking_is_a_run_problem` is
   replaced by `test_z_with_tracking_is_not_a_run_problem`. If P5 is not in yet, tell the orchestrator so P5's
   specification is corrected before it is handed out.

**Tests.** New `tests/test_zstack_tracking_reads.py`. The fixture is `tests/test_track_step.py`'s two-field well
with the nuclear raw members replaced by five-plane stacks written with `photometric="minisblack"`, whose planes
differ by design so that every wrong plane gives a different frame: plane *k* holds the frame's disc mask times
`100 * (k + 1)` plus a background of `k`, and plane 2 (not 0, not 4) is the sharp one — the others are the same
disc blurred with a Gaussian of sigma 2 — so page 0, the brightest plane and the sharpest plane are three different
frames.

- `test_no_handling_reads_plane_zero_as_before`: `read_field_stacks(..., z_spec=None)` gives plane 0 in the
  member's dtype, and `plane_indices` is `(0, 0)`.
- `test_max_reads_the_brightest_plane`, `test_mean_reads_the_mean_in_float32`,
  `test_plane_reads_the_named_plane` (`plane_index=3`: the values of plane 3), each asserting the arrays and the
  dtype, not a property of them.
- `test_best_focus_takes_the_plane_the_run_measured`: on the same member, `_read_raw_plane` under `best_focus`
  returns index 2, and P2's `process_microscopy._load_image_group` on the same member records
  `acquisition["best_focus_plane_index"] == 2`. The test imports both; this is the test that fails if either side
  changes how it chooses.
- `test_range_and_stride_choose_the_planes`: range `1:3`, stride 2 under `max` gives plane 3's values (planes 1
  and 3 considered); plane 4, the brightest, never reaches it.
- `test_a_labelfree_run_takes_the_phase_plane_under_max`: with `phase=True` and `max`, the frame is plane 2 (the
  sharp one), not plane 4.
- `test_a_kept_stack_under_max_tracks_like_a_plate_projected_at_import`: two wells built side by side, one holding
  the stacks and one holding `stack.max(axis=0)` as 2-D members of the same dtype; `read_field_stacks` with `max`
  on the first and with `None` on the second give identical `labels` and `images` arrays, dtype included. This is
  the oracle; a reduction that returned `float32` under `max` fails it on the dtype.
- `test_a_range_beyond_the_stack_skips_the_field_with_the_reason`: `plane_index=7` on five planes raises
  `FieldSkipped` whose message names the member and the depth.
- `test_the_memory_check_counts_the_planes`: `field_memory_bytes(2, (100, 100), 2, stack_planes=5,
  stack_itemsize=2)` equals today's figure plus `5 * 100 * 100 * 6`; and a field whose 2-D figure is under a limit
  and whose stack figure is over it is refused before any pixel is read (the monkeypatch pattern of
  `tests/test_track_step.py:200`, applied to `pipeline.zstack.read_stack`).
- `test_the_step_tracks_a_stack_well_end_to_end`: `tests/_track_well_fixture.build_well` gains a keyword
  `stack_planes: int = 1`; with 5 it writes each raw member as a five-plane `minisblack` stack whose plane *k* is
  today's frame times `k + 1` (plane 4 brightest). `trk.main` on that well with `--z_handling max`, through
  `install_stubs`, exits 0; every field is `tracked`; the record's `provenance["z"]` is
  the dict above with `"handling": "max"`; each field has `z_planes == 5` and `plane_index_by_timepoint is None`;
  and the stub linker's first call received the max frames (assert the first pixel of a disc equals the plane-4
  value).
- `test_best_focus_records_the_plane_per_timepoint`: the step on the first fixture's well (planes sharp at 2) with
  `best_focus`: each field's `plane_index_by_timepoint` is `{"T2": 2, "T10": 2}`.

`tests/test_reuse_is_keyed_completely.py`: `REUSE_CONTRACTS["track_tables.field_is_current"]` gains `"z"` with
the reason above; `_TRACK_BASE` and `_track_record` gain a `z` value; `_track_case`'s `changed` gains a `z` with
another handling. Add one `track_well`-driven test beside `test_another_model_relinks_every_field`:
`test_another_z_handling_relinks_every_field` (`--z_handling max` then `--z_handling best_focus` on a stack well
whose label images are unchanged between the two runs: every field is linked again).

`tests/test_tracking_bundle.py`: `test_the_bundle_sends_the_frames_the_step_linked`: a well tracked under `max`
on the stack fixture; `write_bundle` writes a `nuclear.tif` whose frames equal the max frames (not plane 0).

`tests/test_track_launch.py`: `_step_argv` with `options["z"]` set emits the four flags and `--phase_token`; with no
`"z"` key emits the argv it always did (a literal list). `tests/test_track_step.py`'s parser check then covers the
new flags. `tests/test_zstack_cli.py` (P1's): `test_z_with_track_or_nanowell_is_refused` becomes
`test_z_with_nanowell_is_refused` and `test_z_with_track_is_accepted`. `tests/test_track_tables.py`: a record built
by `build_record` without `"z"` is refused naming the key, and a format-1 record read with `read_record` still
reads.

**Wrong implementation.** (a) Reducing every stack with `max` whatever the handling — the `mean`, `plane` and
`best_focus` tests reject it. (b) Recording the handling and not keying on it — the reuse mutation and
`test_another_z_handling_relinks_every_field` reject it. (c) Choosing best focus on plane 0's neighbourhood, on a
different measure, or over all planes when a range is set — `test_best_focus_takes_the_plane_the_run_measured` and
the range test reject it. (d) Forgetting the phase rule (the step never told which channel is phase) —
`test_a_labelfree_run_takes_the_phase_plane_under_max` rejects it. (e) Returning `float32` under `max` — the
oracle test rejects it on the dtype.

**Break it.** In `_read_raw_plane`, call `load_2d_reduced(..., z_spec=None, ...)` in place of the run's spec:
`test_max_reads_the_brightest_plane` must fail with an `AssertionError` whose message shows the plane-0 values where
plane 4's were expected. Separately, drop `z` from `field_is_current`'s comparison:
`test_changing_one_tracking_key_alone_declines_the_reuse[z]` must fail with its own message naming `'z'`.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_tracking_reads.py tests/test_track_step.py
tests/test_track_tables.py tests/test_track_launch.py tests/test_track_files.py tests/test_reuse_is_keyed_completely.py
tests/test_zstack_cli.py tests/test_tracking_analyze_form.py tests/test_tracking_bundle.py`, plus `tests/test_zstack_card.py` if P5 is in;
`python scripts/lane_needed.py remote` and run what it names (`tracking_launch` and `cli_args` reach the remote
tests).

**Docs.** ARCHITECTURE.md: the tracking step's section — the step reads the nuclear frame through the run's
reduction, the flags the launcher passes, the record's format 2 (`provenance.z`, `z_planes`,
`plane_index_by_timepoint`), the new reuse key and why format-1 records are relinked once. README_WellViewer.md:
the tracking section says a tracked run with a Z stack follows the cells in the image *Measure on* produced, and
which plane under *Best-focus plane* and *One plane*.

**Review.** That `pipeline/tracking.py` still imports nothing heavy at module scope (the existing test). That the
2-D path with no handling is byte-identical to H7's (the first test, and `tests/test_track_step.py` unchanged
except where named). That the phase rule reaches the step through argv and is keyed. That no stored value says
`plane 1` where it means index 0. That a format-1 record still reads in Review.

**Files.** `pipeline/cli_args.py`, `pipeline/tracking.py`, `pipeline/tracking_launch.py`, `pipeline/track_tables.py`,
`process_microscopy.py` (only if the call order must move), `review/features/tracking/bundle_compute.py`, `tests/test_tracking_bundle.py`, `analyze/z_stack_section.py` (only if P5 is in), new
`tests/test_zstack_tracking_reads.py`, `tests/test_reuse_is_keyed_completely.py`, `tests/test_track_launch.py`,
`tests/test_track_tables.py`, `tests/test_track_step.py` (only the memory-figure test, if its literal moves), `tests/_track_well_fixture.py`,
`tests/test_zstack_cli.py`, `tests/test_zstack_card.py` (only if P5 is in), `_Docs/Markdowns/ARCHITECTURE.md`,
`_Docs/Markdowns/README_WellViewer.md`.

#### Stage 2: what V4 is expected to have left, and what every K row assumes about it

K1–K11 and K15 consume a *Whole volume* run's outputs, which V1b, V3 and V4 build and which are not specified at
the time of writing. Each K row below assumes exactly the following of them; a worker who finds the tree different
stops and reports (§10.0 *Implementer* 1), and the orchestrator corrects this paragraph before any K row continues.

- **The label member is a stack.** In a volume run each `<stem>_labels.tif` of `<WELL>_out.zip` is one `ZYX`
  multi-page TIF (`pipeline.zstack.write_stack`, `photometric="minisblack"`), one id per 3-D object, with the same
  member name a 2-D run writes (§2, §10.1). V4's row text says so ("`_labels` and `_tophat` as stacks").
- **Its planes are known by their original indices.** The label stack holds only the planes the run considered
  (`ZSpec.planes(depth)`: the range and the stride), and their original acquisition indices are recoverable: from
  the member itself if S1 or I3 add `pipeline.zstack.read_plane_indices(source)` (`spec_I.md`'s proposal, with
  `write_stack(..., plane_indices=...)`), otherwise from the run's `pipeline_info.json` `z.plane_indices` (§10.1).
  K1 reads them through one helper (below) so the choice is made once.
- **`track_tables.label_frames` needs no change**: it reads names and CRCs only (`pipeline/track_tables.py:1269`),
  so a stack member is listed, digested and keyed exactly like a 2-D one. `field_digests` therefore already keys
  reuse on the 3-D labels.
- **`review/data/effective_mask.read_label_frame` (140) accepts a stack** after V4 ("`label_frames` and
  `read_label_frame` accept them"), returning `ZYX`; and V5 has made mask edits addressable by plane with a
  versioned persisted format. K7 and K8 build on V5's API and do not redefine it.
- **The Z step.** §10.1's `pipeline_info.json` `z.z_step_um` and S4's acquisition-record `z_step_um` (with
  `spec_I.md`'s `dataset_z(record)` as the one reader) are where a Z step is found. **What its unit is per index is
  not ruled**: `spec_I.md` defines S4's `z_step_um` as the spacing between adjacent *stored* planes (after an import
  stride), while track distances need micrometres per *original* plane index. K5 states the conversion once
  (`um_per_plane_index`, below) and the closing list raises it.

#### K1 — The step reads stacks: `read_field_stacks` and `FieldStacks` carry `(T, Z, Y, X)`

Must land first: **K0**, **V4** (and through it V1b, V3).

**Reproduce first.** Build a volume-shaped well by hand (no V row needed): `tests/_track_well_fixture.build_well`
with K0's `stack_planes=5`, and its label members replaced by five-plane stacks in which each disc spans planes 1
to 3. `read_field_stacks(in_zip, out_zip, frames, "1")` raises `FieldSkipped("… is not a 2-D image")` from the label
header check (`pipeline/tracking.py:548–550`), and `trk.main([... "--z_handling", "volume"])` exits 2 (argparse:
K0's `choices` stop at the four reductions). `FieldStacks` (96) documents `(T, Y, X)`; `field_memory_bytes` (456)
has no depth.

**Change.** All in `pipeline/tracking.py`.

1. `build_parser`: `--z_handling` accepts `volume`. `main` builds the `ZSpec` as K0 does.
2. `FieldStacks`: `labels` and `images` are `(T, Y, X)` in a 2-D run and `(T, Z, Y, X)` in a volume run; new
   field `z_plane_indices: tuple[int, ...] | None` (the original index of each `Z` position, `None` in a 2-D run);
   `shape_px` stays `(Y, X)`. K0's `z_planes` is the label stack's depth (`Z`) in a volume run. A property
   `is_volume` (`labels.ndim == 4`). The docstring states both shapes; every function that takes a `FieldStacks`
   and is not yet volume-aware (until K2–K4) raises `ValueError("… takes a (T, Y, X) stack; volume tracking is
   rows K2–K4")` rather than misreading an axis. Name each such function in the commit.
3. New `_label_plane_indices(out_zip_member_source, depth, z_spec, run_info) -> tuple[int, ...]` — the one place
   the label stack's planes are named: `pipeline.zstack.read_plane_indices` when S1/I3 provide it and the member
   carries them; else `z_spec.planes(raw_depth)`, which is the rule V4 wrote the stack under. Refuse (as
   `FieldSkipped`, naming the member) when the count differs from the label stack's depth: the raw planes could
   not be matched to the label planes, and guessing would pair a mask with the wrong optical section.
4. `read_field_stacks(..., z_spec)` when `z_spec.handling == "volume"`:
   - the label header: every label member's page shape is `(Y, X)` and its depth (`pipeline.zstack.page_count`) is
     `> 1` and equal across the field's frames; a frame of another depth skips the field naming both depths;
   - the raw header: each raw member's depth covers the label planes (the largest original index is below it);
   - the memory check, before any pixel: `field_memory_bytes(n_frames, shape_px, itemsize, *, depth=Z)` — today's
     per-pixel figure multiplied by `Z` (both stacks, raw and corrected, and Trackastra's two copies, all scale with
     the voxel count). K0's `stack_planes` / `stack_itemsize` terms stay for the 2-D modes. Until M6 measures
     Trackastra on 4-D input, the formula assumes its allocations scale with voxels; K4 corrects the constant if M6
     says otherwise, and K15 changes what is held at all;
   - labels: each member read with `pipeline.zstack.read_stack` into `int32` via `_as_int32`; images: each raw member
     read with `read_stack`, and the planes at the label planes' original indices taken
     (`stack[list(indices)]`), in the member's dtype.
   - `_read_2d`'s refusal of a 3-D label image stays for every 2-D handling: a stack of labels in a 2-D run is not a
     run this build wrote.
5. `track_field` refuses a volume stack (point 2) until K2–K4 land; `track_well` therefore records such a field as
   `failed` with that sentence, which is honest while V10 refuses `--z_handling volume` with `--track` at the CLI.

**Tests.** New `tests/test_zstack_tracking_volume.py`, on the hand-built volume well of *Reproduce first*, whose
planes are distinguishable: raw plane *k* of a frame holds `1000 * (k + 1)` inside each disc, so taking the wrong
planes, or the planes in the wrong order, changes the array.

- `test_a_volume_field_reads_as_t_z_y_x`: shapes `(6, 5, 48, 48)` for both stacks of field `"1"`, `labels.dtype ==
  int32`, `z_plane_indices == (0, 1, 2, 3, 4)`, and `images[0, :, r, c]` at a disc centre equals
  `[1000, 2000, 3000, 4000, 5000]`.
- `test_a_range_reads_the_raw_planes_the_labels_hold`: labels of three planes written for a run with range `1:3`;
  `images[0, :, r, c] == [2000, 3000, 4000]` and `z_plane_indices == (1, 2, 3)`.
- `test_labels_and_raw_of_different_depth_skip_the_field_with_both_numbers`.
- `test_a_frame_of_another_depth_skips_the_field`.
- `test_the_memory_check_multiplies_by_the_depth`: `field_memory_bytes(2, (100, 100), 2, depth=5)` is five times
  the 2-D figure, and a field over the limit is refused before `read_stack` is called (monkeypatched to fail).
- `test_a_2d_run_still_refuses_a_stack_of_labels`: the same well read with `z_spec` max raises the K0-era
  `FieldSkipped("… is not a 2-D image")`.
- `test_track_field_refuses_a_volume_until_linking_is_built` (deleted by K4).

**Wrong implementation.** (a) Reading every raw plane while the labels hold a range — the range test rejects it.
(b) A memory figure that ignores depth — the memory test rejects it. (c) Squeezing or max-projecting the labels to
get a `(T, Y, X)` stack that the rest of the step accepts — the shape test rejects it.

**Break it.** In `read_field_stacks`, take `stack[: len(indices)]` instead of `stack[list(indices)]`:
`test_a_range_reads_the_raw_planes_the_labels_hold` must fail showing `[1000, 2000, 3000]` against `[2000, 3000,
4000]`.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_tracking_volume.py tests/test_zstack_tracking_reads.py
tests/test_track_step.py`.

**Docs.** ARCHITECTURE.md: the step's reading half — the two shapes of `FieldStacks`, how the raw planes are paired
with the label planes, and the memory figure. README: nothing until K4 makes it usable.

**Review.** That nothing downstream of `read_field_stacks` silently accepts a 4-D array (each refusal is there,
named). That the plane pairing is by original index, never by position. That the 2-D path is untouched.

**Files.** `pipeline/tracking.py`, new `tests/test_zstack_tracking_volume.py`, `tests/_track_well_fixture.py`
(a `label_planes=` keyword beside K0's `stack_planes=`), `_Docs/Markdowns/ARCHITECTURE.md`.

#### K2 — Centroids in three dimensions; drift in XY on the projected masks; Z drift not corrected

Must land first: **K1**.

**Reproduce first.** `cell_centroids` (`pipeline/tracking.py:660`) raises `ValueError` for anything but `(T, Y,
X)` (668–669); `estimate_drift` (351) raises for the same (402–403). `correct_stacks` (429) loops over frames and
calls `apply_shift` (265), which already shifts the last two axes (`out[..., dst_r, dst_c]`, 282), so a `(Z, Y, X)`
frame is shifted whole — but its `shifted_out` count (`np.unique` before and after, 450–452) has never been run on
one, and its `drift.shape` check is on `labels.shape[0]` only. Confirm with a two-line call on a `(2, 3, 8, 8)`
array before changing anything, and record what it returned.

**Change.** `pipeline/tracking.py`:

1. `cell_centroids(labels)` accepts `(T, Y, X)` and `(T, Z, Y, X)`. For a volume it adds a column `z` (the mean
   `Z` position of the object's voxels, in **label-stack** coordinates, float) and a column `volume_vox` (its voxel
   count); `row` and `col` are the means over its voxels; `area` is the object's **XY footprint** in pixels (the
   number of `(y, x)` with any voxel of it), which is what `overlap_px` (693) and the tiling are in. Still one
   `np.bincount` per frame (on the flattened volume for `z`, `row`, `col`, `volume_vox`; on the projected
   `labels.max(axis=1)`-style footprint for `area` — careful: the max of ids is not a footprint when two objects
   overlap in XY at different depths; count the footprint per id with `np.unique` over `(id, y, x)` triples, and
   say in the docstring why the max is wrong). For a 2-D stack the frame is unchanged: no `z`, no `volume_vox`.
2. `estimate_drift(labels)` keeps its contract and is given, for a volume, the projected masks
   `(labels > 0).any(axis=1)` — a `(T, Y, X)` boolean stack — by `track_field`, never a 4-D array: the function's
   own `ndim != 3` refusal stays, so a caller that forgets the projection fails loudly.
3. `correct_stacks` works on `(T, Z, Y, X)` unchanged in principle; make the `shifted_out` count and the shape check
   explicit for both shapes, with a test. Z is never shifted.
4. `track_field` (1317): for a volume, project for drift (point 2), correct, and compute centroids on the 4-D stacks;
   the recorded positions stay `row`/`col` plus drift; `z` is carried to `edges_to_links`' caller for K5 to store
   (until K5 it is computed and not written).
5. The record says Z drift is not corrected (§8a Q18a): `track_tables._PARAMETER_KEYS` gains `"drift_axes"`,
   written `["y", "x"]` by every run (a 2-D run's drift is XY too, so the value is true of both). A record of format 2
   from stage 1 lacks the key, and every reader treats its absence as `["y", "x"]`. No format change: the key is
   descriptive, not part of reuse.
6. The page half of §8a Q18a ("Drift is corrected in X and Y only.", §6.13) is shown by K7, which reads
   `drift_axes` (the tracker lists no Review file here; see the closing list).

**Tests.** `tests/test_zstack_tracking_volume.py` gains:

- `test_centroids_in_three_dimensions`: two objects in one frame, one a 3 × 3 × 3 cube at planes 1–3 and one a
  single plane at plane 4 directly above part of it in XY; the table gives each object's `z` (2.0 and 4.0),
  `volume_vox` (27 and its count), `row`/`col`, and `area` equal to each object's own footprint (9 for the cube),
  which a max-projection footprint would get wrong for the cube (the other object hides part of it).
- `test_drift_is_estimated_on_the_projected_masks`: a volume field whose objects all move by `(+2, -3)` in XY per
  frame and by one plane in Z per frame: the recorded drift is the XY shift (within the existing tolerance) and the
  `z` centroids still move by one plane a frame after correction (Z untouched).
- `test_correct_stacks_shifts_every_plane_of_a_frame` and `test_shifted_out_counts_objects_not_voxels` (an object
  that leaves the frame in every plane counts once).
- `test_the_record_says_drift_is_xy_only`: `record["parameters"]["drift_axes"] == ["y", "x"]` for a 2-D and a volume
  run.

**Wrong implementation.** (a) `area` from `labels.max(axis=1)` — the occlusion fixture rejects it. (b) Drift
estimated on the middle plane only — the moving-in-Z fixture rejects it (objects leave the middle plane). (c)
Correcting Z by the objects' mean Z shift — `test_drift_is_estimated_on_the_projected_masks` rejects it.

**Break it.** Compute `area` as `np.bincount(labels[t].max(axis=0).ravel())`: `test_centroids_in_three_dimensions`
must fail with the cube's area 6 against 9 (or the number the fixture gives).

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_tracking_volume.py tests/test_track_step.py
tests/test_track_tables.py`.

**Docs.** ARCHITECTURE.md: the centroid function's two shapes, the footprint area, drift on the projected masks,
`drift_axes`.

**Review.** That `estimate_drift` still refuses 4-D input. That `area` means the same thing (XY pixels) in both runs,
so `overlap_px` and the tiling read it unchanged. That `drift_axes` is written by 2-D runs too.

**Files.** `pipeline/tracking.py`, `pipeline/track_tables.py` (`_PARAMETER_KEYS` and the record builder only),
`tests/test_zstack_tracking_volume.py`, `tests/test_track_tables.py`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### K3 — Tiling in XY with each tile keeping its full depth; the overlap from an equivalent diameter

Must land first: **K2**.

**Reproduce first.** `tile_labels` (`pipeline/tracking.py:763`) crops `labels[:, row0:row1, col0:col1]` (775): on a
`(T, Z, Y, X)` stack that slices **Z and Y**, silently. `_link_runs` (1265) crops the images the same way
(`corrected_images[first:last, row0:row1, col0:col1]`, 1302). `overlap_px` (693) reads `area` as a disc's area.
Show the slice with a scratchpad call on a `(2, 5, 64, 64)` stack and a two-tile plan, and record the shape it
returned.

**Change.** `pipeline/tracking.py`:

1. `tile_labels`: crop `labels[..., row0:row1, col0:col1]`, so a volume tile keeps every plane; the per-frame
   zeroing of cells outside the window (`frame[~np.isin(frame, keep)] = 0`, 779) works on a `(Z, Y, X)` frame
   unchanged — test it.
2. `_link_runs`: the image crop becomes `corrected_images[first:last, ..., row0:row1, col0:col1]`.
3. `overlap_px`: the diameter is `2 * sqrt(area / pi)` of the **XY footprint** K2 put in `area`. That is the
   "equivalent diameter" of the row for both runs, and it is in the unit the tiling is in (XY pixels). Say in the
   docstring why a sphere-equivalent diameter from `volume_vox` would be wrong: the voxels are not cubes (the Z step
   is not the pixel size), and the margin must cover XY motion.
4. `plan_tiles` and `_busiest_window` count cells per frame by centroid; unchanged. `TILE_MAX_CELLS` (400,
   `track_tables.py:100`) is unchanged here: whether a 3-D tile of 400 objects fits the linker is M6's to say, and
   K4 changes the constant (or a volume's own constant) with the measured figure.

**Tests.** `tests/test_zstack_tracking_volume.py` gains `test_a_volume_tile_keeps_every_plane` (a two-tile plan
on `(2, 5, 64, 64)`: each crop is `(2, 5, 64, overlap + 32)` or as the plan says, and an object entirely in the
other tile's core is zero on every plane of this one), `test_an_object_whose_centroid_is_outside_is_cleared_on_every_plane`,
and `test_the_overlap_uses_the_footprint` (a field of tall thin objects — 3 × 3 in XY, 10 planes deep — gives the
64 px floor, where a sphere from `volume_vox` would give more).

**Wrong implementation.** `labels[:, :, row0:row1, col0:col1]` hard-coded for 4-D — the 2-D tests in
`tests/test_track_step.py` (tiling, about line 1553) reject it. Cropping only labels and not images — a stub linker
that asserts its two arguments have the same shape rejects it.

**Break it.** Revert `tile_labels` to `labels[:, row0:row1, col0:col1]`: `test_a_volume_tile_keeps_every_plane`
must fail on the shape.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_tracking_volume.py tests/test_track_step.py`.

**Docs.** ARCHITECTURE.md: the tiling paragraph says tiles are cut in XY and keep their depth.

**Review.** That `_link_runs` and `tile_labels` agree on the crop. That `TILE_MAX_CELLS` was not changed without a
measurement.

**Files.** `pipeline/tracking.py`, `tests/test_zstack_tracking_volume.py`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### K4 — The linker on 4-D input, or its refusal; a 3-D case in the self-test

Must land first: **K3** and **measurement M6**, recorded in §4 with its numbers. **The orchestrator hands out branch A
or branch B, by what M6 found**, and the tracker's §8a records it if the answer needs the user (it does if no
offered model accepts 4-D).

**Reproduce first.** `link_stack` (`pipeline/tracking.py:1021`) is documented for `(T, Y, X)` and passes the arrays
to `Trackastra.track` (1063). `MODELS` is `("general_2d", "ctc")` (72) and `SELFTEST_MODES` link
`selftest_frames()` (1148), a 2-D pair, with `general_2d` only. V10 refuses `--z_handling volume` with `--track` at
the CLI and disables *Whole volume* on the card while *Track cells* is on (V10's text: "K4 and N7 lift the
refusals"). What Trackastra 0.5.3 does with `(T, Z, Y, X)` is not known in this container (§3.6.1): read the M6
record first, and quote it in the commit.

**Change, branch A — M6 found a model that links `(T, Z, Y, X)`** (call it *M*; it may be one of `MODELS`, or a
model M6 names that the bootstrap must fetch):

1. `pipeline/tracking.py`: `MODELS` gains *M* if it is new (and `fetch_weights` and the bootstrap's
   `tracking_prepare_script`, which pass `--fetch_weights`, fetch it — `tests/test_track_step.py:1130` holds the
   flags). New constant `VOLUME_MODELS: tuple[str, ...]`, the models M6 showed accept 4-D. `link_stack` accepts a
   4-D stack only with a model in `VOLUME_MODELS`, and raises `TrackingRefused` naming the model otherwise (the
   CLI already refused it; this is the step's own guard). If M6 measured that Trackastra needs another argument for
   4-D input (an `ndim`, a scale for anisotropic voxels), it is passed here and nowhere else, with M6 cited.
2. `field_memory_bytes`: the constant for 4-D replaced by M6's measured allocation, cited.
3. `track_field`: the volume refusal K1 added goes; a volume field is linked whole or in K3's tiles.
4. The self-test: `selftest_frames_3d()` — two `(T=2, Z=5, Y, X)` frames of six balls, moved and relabelled as
   `selftest_frames` does (a permutation, so pairing by label is wrong for every ball and pairing by position right);
   `self_test` gains a mode key `"volume"` linked with *M*; `SELFTEST_MODES` is unchanged and the volume case is run
   beside it. The marker (`write_selftest_marker`, 1203) then records `"volume": "ok"` among its modes.
5. `services/remote_conda.py`: a volume-tracked run's readiness also requires the marker's `modes` to hold
   `"volume": "ok"` (a host whose self-test predates this row is not ready for it, and says so: `the tracking self-test
   has no 3-D case; run Bootstrap`). Extend `_TRACK_MARKER_PY` (280) with an optional mode argument, used only by the
   volume path, so the 2-D readiness check is unchanged.
6. `pipeline/cli_args.py`: lift V10's refusal of `--z_handling volume` with `--track` for `--track_model` in
   `VOLUME_MODELS`; for any other model refuse with `Whole volume tracking needs the <label> model. Choose it in
   Model.` (the label from `analyze/tracking_controls.TRACK_MODELS`). `analyze/tracking_controls.py`: the *Model*
   choice, while *Measure on* is *Whole volume*, disables each model not in `VOLUME_MODELS` with the same reason
   (`Option(enabled=False, tip=…)`, the pattern of `heatmap/controls.py:202–212`), and V10's card-level disable of
   *Whole volume* while tracking is on is removed. If the form's current model is disabled by the change of *Measure
   on*, the run problem names it (the existing `run_problems` pattern); the form never switches the user's model
   silently.

**Change, branch B — M6 found that no offered model links `(T, Z, Y, X)`**:

1. Ask the user first (§8a): track the volume's objects on their **XY footprints** with a 2-D model (a degraded
   answer: two objects stacked in Z become one footprint), or keep the refusal. Without an answer, branch B is the
   refusal, and the stage closes with it standing only because a measurement forced it (§2, last paragraph).
2. The refusal: V10's CLI refusal stays, its sentence names the reason M6 found (`Trackastra <version> has no model
   for 3-D stacks.`); `analyze/tracking_controls.py` and the Z stack card show it as the disabled reason; `link_stack`
   raises `TrackingRefused` for 4-D input with the same sentence; the self-test gains no 3-D case. K5–K11 and K15
   then shrink to what the footprint answer needs, or are declined with this reason; the orchestrator rewrites them.

**Tests.** New `tests/test_zstack_tracking_link.py` (fast lane; Trackastra is stubbed as `tests/test_track_step.py`
stubs it, around line 1748):

- Branch A: `test_a_volume_model_receives_the_four_dimensional_stack` (the stub records the shapes it was given: `(T,
  Z, Y, X)` for both arguments); `test_a_2d_model_is_refused_on_a_volume` (the step's guard, with the model named);
  `test_the_cli_refuses_a_2d_model_with_whole_volume` and `test_the_cli_accepts_the_volume_model`;
  `test_the_model_choice_disables_2d_models_under_whole_volume`, through the real tracking section builder
  (`analyze/tracking_section.py:41 _build_tracking_section`) and the real store: set *Measure on* to *Whole volume*,
  read the *Model* combo's item flags; `test_the_self_test_links_the_3d_frames` (the stub is a nearest-centroid
  linker in 3-D, as the 2-D self-test's stub is); `test_readiness_needs_the_volume_case` (`_TRACK_MARKER_PY` run with
  `python -c` on a marker with and without `"volume"`).
- Branch B: `test_a_volume_is_refused_with_the_reason` at the CLI, the step and the card, each with the exact
  sentence.

**Wrong implementation.** Branch A: accepting any model on 4-D input (the stub can not tell, so
`test_a_2d_model_is_refused_on_a_volume` must exist); lifting the CLI refusal and leaving the card disabled (or the
reverse) — the two tests are separate for that reason; a readiness check that does not look at the volume case.

**Break it.** Branch A: remove the `VOLUME_MODELS` check from the CLI: `test_the_cli_refuses_a_2d_model_with_whole_volume`
must fail on the exit status. Branch B: delete the step's 4-D guard: `test_a_volume_is_refused_with_the_reason`
(step half) must fail.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_tracking_link.py tests/test_track_step.py
tests/test_track_env_readiness.py tests/test_tracking_analyze_form.py`; `python scripts/lane_needed.py remote` and
run what it names (`remote_conda` reaches the remote lane); `scripts/test.sh --ui` if the model control's look
changed.

**Docs.** ARCHITECTURE.md: the linker on 4-D input, `VOLUME_MODELS`, the self-test's 3-D case and the readiness rule;
§4's M6 row is the evidence. README_WellViewer.md: tracking a *Whole volume* run — which model, why the others are
disabled (branch A); or why it is refused (branch B).

**Review.** That every number and claim about Trackastra's 4-D behaviour cites M6's record, and none is from memory.
That the refusal is in the CLI, the step and the card alike. That no model is switched for the user.

**Files.** `pipeline/tracking.py`, `pipeline/cli_args.py`, `analyze/tracking_controls.py`,
`analyze/z_stack_controls.py` (V10's disable, if V10 put it there), `services/remote_conda.py`,
`services/remote_bootstrap.py` (only if a new model must be fetched), new `tests/test_zstack_tracking_link.py`,
`tests/test_zstack_tracking_volume.py` (delete K1's interim refusal test), `tests/test_track_env_readiness.py`,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`, `_Docs/Markdowns/Z_STACK_TRACKER.md`
(§8a only, branch B's question).

#### K5 — Z positions stored on every link; distances in micrometres when the run is calibrated, XY only when it is not

Must land first: **K4** (branch A). Under branch B this row is rewritten by the orchestrator.

**Reproduce first.** `track_tables.LINK_STORED_COLUMNS` holds `corrected_row_px` and `corrected_col_px` only;
`add_positions` (`pipeline/track_tables.py:478`), `track_table` (594, `np.hypot` of row and col steps) and
`mean_squared_displacement` (758) are 2-D. The step has no pixel size: `review/features/tracking/units_compute.pixel_size_um`
(51) reads it from the acquisition record in Review, per timepoint, and `make_units` (82) converts at display. Confirm
by reading `_well_record` (`pipeline/tracking.py:1392`): no unit is recorded. `_read_table_file` (`track_tables.py:1144`)
**requires every column in its kinds**, so a column added to `_LINK_KINDS` as required breaks every links file a format-1
or stage-1 format-2 run wrote.

**Change.**

1. `pipeline/track_tables.py`:
   - New optional stored link column `z_index` (float): the object's Z centroid expressed as an **original plane index**
     (K2's label-stack `z` mapped through the field's `z_plane_indices` with `np.interp`; with a stride of 2 and planes
     `(0, 2, 4)`, a centroid at stack position 1.5 is index 3.0). Written only by volume runs. `_read_table_file` gains
     an `optional` set of kinds — a column read and typed when present and not required — and `z_index` is the first
     member. A 2-D run's file is byte-identical to today's.
   - New derived columns, computed by `derive_track_columns` / `track_table` only when given the scales:
     `step_um` on links, and `path_um`, `net_um`, `mean_step_um` on tracks, each in 3-D when `z_index` is present and
     both scales are known, in XY when the Z scale is missing (`step_xy_um` would be a second name for the same
     quantity; the record says which, point 3). The pixel columns stay as they are, in XY pixels, in every run: they are
     what the editor, the film and every existing reader use. `mean_squared_displacement` gains the same `um_per_px` /
     `um_per_plane_index` keywords and reports `msd_um2` in 3-D under the same rule.
   - `_LINK_UNITS` / `_MEANING` (855–897) and `describe_columns` (899) describe the new columns, including that `z_index`
     is in original plane indices so it reads against the Z bar.
2. `pipeline/tracking.py`:
   - `track_field` writes `z_index` for a volume field.
   - The step reads its scales once per well from `Path(in_zip).parent / "acquisition.json"` through
     `util.acquisition_record.read_record_file` — the precedent is `pipeline/nanowell_task.py:857` and `:1204` — and
     `spec_I.md`'s `dataset_z(record)`. The pixel size through a new `util.acquisition_record.dataset_pixel_size_um(record)`
     which `units_compute.pixel_size_um` is changed to delegate to (one reader of one field, §10.1's rule). The Z scale:
     `um_per_plane_index = dataset_z(record)["z_step_um"] / g`, where `g` is the gap between adjacent kept original
     indices in the record's `z_plane_indices_kept` (1 when nothing was dropped at import) — because `spec_I.md` rules
     `z_step_um` as the spacing between **stored** planes, while `z_index` counts **original** planes. If `dataset_z`
     reports `agreed: False` (the wells disagree), the Z scale is treated as unknown.
   - `_well_record` writes `parameters["um_per_px"]` (float or `None`), `parameters["um_per_plane_index"]` (float or
     `None`) and `parameters["distances_3d_reason"]`: `None` when 3-D distances were computed, else the §6.13 sentence
     `3-D distances need the Z step, which is not recorded.` (only in a volume run; a 2-D run writes `None`). Each field
     entry of a volume run gains `shape_vox` `(Z, Y, X)`. `_PARAMETER_KEYS` and `_FIELD_KEYS` gain them; `build_record`'s
     exact-key check makes a forgotten key fail at once.
   - Reuse: the scales are **not** reuse keys. Stored columns (`corrected_*`, `z_index`) do not depend on them, and the
     µm columns are derived on read (the store re-derives through `tt.derive_track_columns` and `tt.track_table`,
     `review/data/track_store.py:789–800`), so a corrected pixel size takes effect without relinking. Write that
     reason in `REUSE_CONTRACTS`' roster for `field_is_current` as an explicit non-key, so the next reader sees it was
     decided.
3. Q18b's other half: XY distances are always computed. The page (K7) reads `distances_3d_reason` and shows it.
4. `pipeline/tracking_launch.py`: nothing, if the step reads `acquisition.json` itself (point 2). The tracker lists the
   launcher for this row; see the closing list.

**Tests.** New `tests/test_zstack_tracking_units.py`:

- `test_z_index_is_in_original_plane_indices`: a volume field with planes `(0, 2, 4)` and an object centred on stack
  position 1 records `z_index == 2.0`.
- `test_a_2d_run_writes_the_links_file_unchanged`: the links CSV of the 2-D fixture is byte-identical to a golden
  written before this change (taken from `origin/main` in the commit that adds it).
- `test_an_older_links_file_without_z_index_still_reads`.
- `test_three_d_steps_in_micrometres`: one object moving 3 px in X and 2 original planes in Z per frame, with
  `um_per_px = 0.5` and `um_per_plane_index = 2.0`: `step_um == hypot(1.5, 4.0)` exactly, and `path_um` its sum. A
  fixture where a 2-D answer would give `1.5` and a pixel-only 3-D answer would give `hypot(3, 2)` — three different
  numbers, so each wrong formula is told apart.
- `test_the_stride_is_divided_out_of_the_z_step`: the record's `z_step_um = 4.0` with kept indices `(0, 2, 4)` gives
  `um_per_plane_index == 2.0`.
- `test_without_a_z_step_distances_are_xy_and_the_record_says_why`: `distances_3d_reason` is the exact sentence,
  `step_um` is the XY distance.
- `test_without_a_pixel_size_no_micrometre_columns`: they are absent, not zero (§7 #3).
- `test_units_and_the_step_read_one_pixel_size`: `units_compute.pixel_size_um` and `dataset_pixel_size_um` agree on a
  record with a per-timepoint pixel size.

**Wrong implementation.** (a) `z_index` stored in label-stack positions — the stride test rejects it. (b) `z_step_um`
used per original index without dividing the gap — the stride test rejects it. (c) Zero for an uncomputable distance —
the absent-column test rejects it. (d) `z_index` made a required column — the older-file test rejects it.

**Break it.** Drop the `/ g` in the Z-scale helper: `test_the_stride_is_divided_out_of_the_z_step` and
`test_three_d_steps_in_micrometres` (whose fixture has a gap of 2) must both fail with the doubled figure.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_tracking_units.py tests/test_track_tables.py
tests/test_track_step.py tests/test_reuse_is_keyed_completely.py tests/test_tracking_units.py` (the units tests'
file, whatever its name at the time — `grep -l units_compute tests/`).

**Docs.** ARCHITECTURE.md: the new columns, which are stored and which derived, the scales' source and the division by
the kept-index gap, why the scales are not reuse keys. README_WellViewer.md: the units of the track table in a volume
run and when distances are XY only.

**Review.** That `z_index` and the Z bar speak the same index. That no µm column is ever zero-filled. That a 2-D run's
files are unchanged.

**Files.** `pipeline/track_tables.py`, `pipeline/tracking.py`, `util/acquisition_record.py`
(`dataset_pixel_size_um`), `review/features/tracking/units_compute.py` (delegate), `tests/test_reuse_is_keyed_completely.py`
(the non-key note), new `tests/test_zstack_tracking_units.py`, `tests/test_track_tables.py`,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

#### K6 — The GEFF and CTC exports carry Z

Must land first: **K5**.

**Reproduce first.** `_write_geff` (`pipeline/tracking.py:1653`) passes `axis_names=["t", "y", "x"]` and
`axis_units=[None, "pixel", "pixel"]`; `_field_graph` (1619) sets node attributes `t`, `y`, `x`; `ctc_rows` (1587)
writes the CTC `res_track.txt` (id, begin, end, parent), which is dimension-free, and the step copies masks per frame.

**Change.** `pipeline/tracking.py`:

1. `_field_graph`: a volume field's nodes gain `z` (the link's `z_index`).
2. `_write_geff`: for a volume, `axis_names=["t", "z", "y", "x"]`, units `[None, "plane", "pixel", "pixel"]`, or
   `"micrometer"` on each spatial axis when K5's scales are known — with the node coordinates then scaled to match,
   because GEFF's units describe the stored values. Pick one: **the stored values stay in pixels and planes, and the
   scales go into the axis metadata** if the pinned `geff` version has an axis scale (check the installed version's
   `write` signature in the remote environment record, §3.6.1; this container may not have it). If it has none, units
   stay `plane`/`pixel` and the scales go in the file's extra metadata under `allwell_um_per_px` /
   `allwell_um_per_plane_index`. Say which in the docstring.
3. CTC: a volume's mask files (`man_track*.tif` / `mask*.tif` as the export writes them today) are written as `ZYX`
   stacks, which the CTC format allows for 3-D datasets; `res_track.txt` is unchanged.

**Tests.** `tests/test_zstack_tracking_units.py` (or a new `tests/test_zstack_tracking_export.py` if that file
passes a few hundred lines): `test_the_geff_of_a_volume_has_four_axes` (read back with `geff`, importorskip — the
fast lane may skip it, so also `test_the_volume_graph_carries_z` on `_field_graph` alone, which needs no `geff`), and
`test_a_volume_ctc_mask_is_a_stack`.

**Wrong implementation.** Axis names with `z` and node attributes without — the graph test rejects it.

**Break it.** Drop `z` from `_field_graph`: `test_the_volume_graph_carries_z` must fail.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_tracking_export.py tests/test_track_step.py`.

**Docs.** ARCHITECTURE.md: the export section. README: the exports' axes in a volume run.

**Review.** That the unit labels match the stored values.

**Files.** `pipeline/tracking.py`, new `tests/test_zstack_tracking_export.py`, `_Docs/Markdowns/ARCHITECTURE.md`,
`_Docs/Markdowns/README_WellViewer.md`.

#### K7 — Review's track store and units on a volume run: Z position, the table's Planes, the honest notes

Must land first: **K5**, **V4**, **V5** (the plane-addressed mask edits), and R3's Z bar for the film (K8 uses it).

**Reproduce first.** Build a tracked volume dataset with K11's fixture (or by hand until K11 lands) and open it in
the store: `review/data/track_store._pixel_centre` (464) computes a 2-D centre; `_edited_frame` (502) calls
`effective_mask.read_label_frame` (140), which refuses non-2-D until V4; `units_compute.make_units` (82) has no Z
note. Record what the store returns for one cell before the change.

**Change.**

1. `review/data/track_store.py`: `_pixel_centre` returns `(row, col, z_index)` for a stack (the centroid of the
   object's voxels, mapped to original indices as K5 does — through one shared helper in `pipeline/track_tables.py`,
   `z_index_from_stack_position(position, plane_indices)`, so the step and the store cannot disagree). A row the
   editor creates (a split, a new object) carries `z_index`. `problems` (196) gains nothing new except that a volume
   links file without `z_index` is a problem named as such.
2. `review/features/tracking/units_compute.py`: `make_units` takes the record's `um_per_plane_index` and
   `distances_3d_reason` and `drift_axes`; its notes gain, verbatim from §6.13, `3-D distances need the Z step, which
   is not recorded.` when the reason is set, and `Drift is corrected in X and Y only.` for a volume run whose drift was
   corrected (the K2 half of §8a Q18a). The display picks `step_um` etc. when present (K5) and the pixel columns
   otherwise, as today.
3. The track table: a `Planes` column (§6.13 `4 to 8`), the range of `z_index` over the track's links rounded to
   plane numbers through `pipeline.zstack.plane_number` (one-based, §10.1). The inspector: a `Z position` row, `12.5 µm
   (plane 6 of 11)` when calibrated, `plane 6 of 11 · Z step not recorded` when not; "of 11" is the run's depth from
   the record's `shape_vox`. Find the table and inspector builders by their existing column and row rosters (`grep -n
   "mean_step" review/features/tracking/`) and add one row each; the strings live once, in the tracking feature's
   strings module if there is one, else beside `make_units`.
4. In a 2-D run nothing on the page changes.

**Tests.** New `tests/test_zstack_tracking_review.py` on K11's fixture:

- `test_the_store_reads_a_volume_cell_in_three_dimensions` — the value of `_pixel_centre` against the fixture's
  `expected`.
- `test_an_edited_split_carries_z_index`.
- `test_the_planes_column_reads_four_to_eight` for a track the fixture places on planes 4 to 8 (original indices 3 to
  7).
- `test_the_inspector_states_the_z_position_in_micrometres` and `…_without_a_z_step` — the exact strings.
- `test_the_page_says_drift_is_xy_only` and `test_the_page_says_why_distances_are_xy` — through the real tab builder
  (`build_tracking_tab` or its current name, §7.8 rule 3), reading the notes the page shows.
- `test_a_2d_run_shows_no_planes_column`.

**Wrong implementation.** (a) `Planes` from stack positions — the fixture's stride rejects it. (b) A note shown in
every run — the 2-D test rejects it. (c) The store and the step each mapping positions their own way — only the shared
helper and a test that calls both on the same input catch it (`test_the_store_and_the_step_agree_on_z_index`).

**Break it.** Make `plane_number` zero-based in the Planes formatter only: `test_the_planes_column_reads_four_to_eight`
must fail with `3 to 7`.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_tracking_review.py tests/test_track_store.py
tests/test_tracking_units.py`; the full-app tracking file, one at a time, with `-m ""` if the builder test is marked
slow; `scripts/test.sh --ui` if the table's layout changed.

**Docs.** README_WellViewer.md: the Tracking page in a volume run (the Planes column, Z position, the two notes).
ARCHITECTURE.md: the store's 3-D centre and the shared helper.

**Review.** Every string against §6.13 character for character. That the 2-D page is untouched.

**Files.** `review/data/track_store.py`, `review/features/tracking/units_compute.py`, the tracking table and inspector
modules under `review/features/tracking/`, `pipeline/track_tables.py` (the shared helper), new
`tests/test_zstack_tracking_review.py`, `_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

#### K8 — The film and the mask editor on a volume: a plane by default, projections look-only

Must land first: **K7**, **R3** (the Z bar), **R4**/**R10** (the projection views and their look-only rule) and **V5**.

**Reproduce first.** `review/features/tracking/_film_load.load_frames` reads frames with `frame_load.load_frame_array`
and `load_effective_mask`; `film_compute.enlarge` and `outline_and_halo` are 2-D; `_frame_masks.original_mask` /
`frame_mask` return 2-D masks. On K11's fixture, opening the film shows nothing or raises: record which, with the log
line.

**Change.**

1. The film reads, per frame, the plane the Z bar names (§6.12, §6.14: the default view is `Plane` on the **middle
   measured plane**, i.e. the middle of `z_plane_indices`), or the projection the bar's view names; masks are the
   label stack's plane at that original index, and a plane the run did not measure (between strided planes) shows
   **no outlines** (§6.14). In a projection view the footprints are drawn **dashed** and the mask tools are disabled
   with the §6.13 sentence `Edit masks on a plane, in Image Browser ▸ Segmentation.`
2. The track overlay places each cell at its XY position on every plane, drawn solid on planes its object occupies
   and faint elsewhere (the store's per-cell `z` range from K7 decides).
3. The mask editor in a volume run edits the shown plane through V5's API; the disabled reason
   `Tracked runs measure a projection.` (§6.13 "removed") is deleted everywhere it is shown, since after K0 a tracked
   run's masks are a plane's and after this row a volume's plane is editable.
4. `film_compute.enlarge` / `outline_and_halo` stay 2-D: they are given a plane.

**Tests.** New `tests/test_zstack_tracking_film.py`: the default plane is the middle measured one; an unmeasured
plane draws no outlines; a projection view draws dashed footprints and disables the mask tools with the exact
sentence; an edit on plane 5 changes plane 5 of the effective stack only (through V5); the removed sentence appears
nowhere in the source (`grep` via `tests/_repo_scan`, a guard written as §7.5 #1 says, with a case in
`tests/test_guards_bite.py`). One test drives the Z bar's real control and asserts the film's drawn frame changed
(§7.6).

**Wrong implementation.** Middle *index* of the whole depth rather than of the measured planes — a fixture with planes
`(0, 2, 4, 6)` of depth 8 tells them apart. Outlines borrowed from the nearest measured plane — the unmeasured-plane
test rejects it.

**Break it.** Default to `len(depth) // 2`: the default-plane test must fail.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_tracking_film.py tests/test_guards_bite.py`; the
tracking full-app file with `-m ""`; `scripts/test.sh --ui`; the every-page render test for the Tracking page
(`scripts/test.sh tests/test_every_page_renders.py -m ""`), since the page gains a bar.

**Docs.** README_WellViewer.md: the film on a volume run. ARCHITECTURE.md: the film's plane source.

**Review.** That the film and Image Browser show the same plane for the same index. That a projection is never
editable.

**Files.** `review/features/tracking/_film_load.py`, `review/features/tracking/_frame_masks.py`,
`review/features/tracking/film_compute.py` (docstring only, if 2-D-only is now its contract), the tracking film and
editor views, new `tests/test_zstack_tracking_film.py`, `tests/test_guards_bite.py`, `_Docs/Markdowns/ARCHITECTURE.md`,
`_Docs/Markdowns/README_WellViewer.md`.

#### K9 — Motile Tracker on a volume, or its refusal

Must land first: **K5** and **measurement M7**. **The orchestrator hands out branch A or B by M7's record.**

**Reproduce first.** `review/features/tracking/bundle_compute.write_bundle` (280) writes `nuclear.tif` and
`labels.tif` as `(T, Y, X)` (341–342), `BUNDLE_FORMAT_VERSION = 1`; `_sent_shape` (418) returns `(T, rows, cols)`;
`_motile_launcher._run_window` (368) calls `viewer.add_image(nuclear)` and `import_from_geff`;
`roundtrip_compute._diff_masks` (168) loops over T, with an `ndim == 2` check at 484. Run `write_bundle` on K11's
fixture and record the refusal or the wrong shape.

**Change, branch A — M7 found that Motile Tracker opens and returns a `(T, Z, Y, X)` session.**

1. `bundle_compute`: `BUNDLE_FORMAT_VERSION = 2`; a volume bundle writes both stacks `(T, Z, Y, X)` with the Z and XY
   scales (K5) in the bundle's manifest; `_sent_shape` returns four numbers; `read_returned` checks the returned
   shape against it. A 2-D bundle is still written as format 1, so an older launcher keeps working on 2-D runs.
2. `_motile_launcher`: `SUPPORTED_BUNDLE_FORMAT` becomes the set `{1, 2}`; `_run_window` passes `scale=` to
   `add_image` (napari takes it) when the manifest has one, and whatever M7 recorded that `import_from_geff` needs for
   3-D. Module scope stays standard library only.
3. `roundtrip_compute._diff_masks` compares `ZYX` frames; the `ndim == 2` check becomes `ndim in (2, 3)` matched to
   the run.

**Change, branch B — M7 found it cannot.** The *Open in Motile Tracker* action is disabled in a volume run with the
reason M7 names (`Motile Tracker <version> cannot open 3-D stacks.` or M7's own wording); `write_bundle` raises the
same sentence for a 4-D stack so no caller writes a bundle the launcher would reject.

**Tests.** `tests/test_tracking_bundle.py` gains `test_a_volume_bundle_is_four_dimensional_with_its_scale` and
`test_a_2d_bundle_is_still_format_1` (branch A) or `test_a_volume_refuses_the_bundle_with_the_reason` (branch B);
`tests/test_zstack_tracking_review.py` gains the action's disabled state through the real control (branch B) or a
round-trip diff test on a 3-D frame (branch A). The launcher's own tests run it with stubbed napari as they do now.

**Wrong implementation.** Bumping the format for 2-D bundles too — the format-1 test rejects it.

**Break it.** Branch A: write the bundle without the scale: the scale test must fail. Branch B: remove the refusal in
`write_bundle`: the refusal test must fail.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_tracking_bundle.py tests/test_zstack_tracking_review.py`
and the launcher's test file (`grep -l _motile_launcher tests/`).

**Docs.** README_WellViewer.md: Motile Tracker on a volume run. ARCHITECTURE.md: the bundle format 2.

**Review.** That every claim about Motile Tracker cites M7.

**Files.** `review/features/tracking/bundle_compute.py`, `review/features/tracking/_motile_launcher.py`,
`review/features/tracking/roundtrip_compute.py`, `tests/test_tracking_bundle.py`, the launcher's test file,
`tests/test_zstack_tracking_review.py`, `_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

#### K10 — Re-measuring after edits on a volume, or its refusal

Must land first: **K8**, **V3** (the 3-D measurement).

**Reproduce first.** `remeasure_compute.settings_from_pipeline_info` (91) refuses nanowell only;
`_remeasure_reads._corrected_frames` (70) reads with `load_2d_gray_with_ceiling` (page 0), and `remeasure` (182)
calls `pm._quantify_image_group`, which is 2-D. On a volume run with one edited mask, re-measure computes intensities
from raw plane 0 against a 3-D mask, or raises: record which.

**Change.** If V3 exposes a per-object 3-D measurement callable on in-memory stacks (`spec_V`'s name, which K10 uses
verbatim), `_remeasure_reads` reads the field's raw stacks through K1's reader (`tracking.read_field_stacks` with the
run's `ZSpec`, `tracking.z_spec_from_record` from K0) and `remeasure` calls V3's measurement. If V3 offers only the
whole-pipeline path, `settings_from_pipeline_info` refuses a volume run with `Re-measuring a Whole volume run is not
yet available; run the analysis again.` — written into V3's or K10's row as the reason — and the page's *Re-measure*
is disabled with it. Under the 2-D handlings K0 already makes `_corrected_frames` wrong (it reads page 0): fix that
here too, through `load_2d_reduced` with the run's spec, which is a stage-1 defect and should land with K0 if found
first (see the closing list).

**Tests.** `tests/test_zstack_tracking_review.py`: a re-measure of a volume cell after an edit equals V3's
measurement of the edited mask on the fixture (expected from K11's independent derivation), or the refusal with the
exact sentence; and `test_remeasure_under_max_reads_the_projection` on a 2-D max run of a stack.

**Wrong implementation.** Reading plane 0 under max — the projection test rejects it.

**Break it.** Revert `_corrected_frames` to page 0: the projection test must fail.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_tracking_review.py` and the re-measure test file
(`grep -l remeasure_compute tests/`).

**Docs.** README: re-measuring a volume (or why not). ARCHITECTURE.md: the re-measure reader.

**Review.** That the 2-D-handling fix reads the same plane the run measured (best focus recomputed deterministically,
as K0 does).

**Files.** `review/features/tracking/remeasure_compute.py`, `review/features/tracking/_remeasure_reads.py`,
`tests/test_zstack_tracking_review.py`, the re-measure test file, `_Docs/Markdowns/ARCHITECTURE.md`,
`_Docs/Markdowns/README_WellViewer.md`.

#### K11 — A tracked volume fixture with independently derived answers, and E6's gated score

Must land first: **K1** for the reading half; the fixture is used by K5–K10, so it lands before them (it can land
with K1).

**Reproduce first.** `tests/fixtures/tracked_dataset.build_tracked_dataset(dest, wells, fovs, n_timepoints, gap_fov,
gap_index, copies, stale, untracked, failed, with_images, pixel_size_um, edits)` builds a 64 × 64 block of nine 5 × 5
nuclei in `(T, Y, X)`, with `expected` derived without the app's code. Nothing builds a volume.

**Change.** `tests/fixtures/tracked_dataset.py`: a `depth=` keyword (default `None`, today's output byte-identical)
and `z_step_um=` / `plane_indices=`; with a depth the nuclei are 5 × 5 × 3 boxes at known planes, moving in X, Y
**and** Z on known paths, labels and raw written as stacks through `pipeline.zstack.write_stack`, the acquisition
record holding the Z step, and the tracked outputs (links with `z_index`, record of format 2 with K5's parameters)
written by the fixture itself. `expected` gains each cell's `z_index`, `Planes` text, 3-D `step_um` and `path_um`,
computed with plain arithmetic in the fixture, never through `track_tables`. E6's volume score: the gated
end-to-end tracking test (the one that runs Trackastra, `importorskip`) gains a volume case scored against this
fixture's ground truth when K4 is branch A, with the threshold M6 measured.

**Tests.** `tests/test_tracked_dataset_fixture.py` (or the fixture's existing self-test file): the volume fixture's
`expected` agrees with a hand-written table for two cells; `depth=None` output is byte-identical to before (a hash
recorded in the commit).

**Wrong implementation.** `expected` computed by calling `tt.track_table` — then every K test agrees with the code by
construction (§7.8 face one). The review checks the fixture imports nothing from `pipeline.track_tables` for its
answers.

**Break it.** Shift one nucleus's Z path by a plane in the writer only: the fixture's self-test must fail.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_tracked_dataset_fixture.py`; the E6 test by name with
`-m ""` where Trackastra is installed (not this container).

**Docs.** ARCHITECTURE.md §10 (test fixtures): the volume variant.

**Review.** The independence of `expected`.

**Files.** `tests/fixtures/tracked_dataset.py`, its self-test file, the gated E6 tracking test,
`_Docs/Markdowns/ARCHITECTURE.md`.

#### K15 — Streaming stacks from disk, and a field still too large named where the user looks

Must land first: **K4** (branch A) and **M6**'s memory measurement.

**Reproduce first.** `read_field_stacks` holds the field's raw, corrected and label stacks in memory, and refuses a
field over `stack_limit_bytes` (465: `ALLWELL_TRACK_MAX_STACK_GB`, default 8, capped at half the available memory).
With K1's depth term a 30-plane 2048² field of 50 frames is ~30 times a 2-D field's figure. Compute it with
`field_memory_bytes(50, (2048, 2048), 2, depth=30)` and record the number.

**Change.**

1. `pipeline/tracking.py`: when a volume field's figure exceeds the limit, the raw and label stacks are written once
   to `np.memmap` files under node-local scratch (`pipeline.nanowell_tiles.local_temp_dir`, the existing choice for
   large temporaries on a cluster node) and read from there; drift correction writes the corrected stack to a second
   memmap. Files are removed in a `finally`. The memory check then counts what is still resident: one frame at a time
   for the reads, and the linker's own copies, which M6 measured.
2. Two branches on M6, because Trackastra allocates whole-stack copies (masks as `zeros_like`, images as float32):
   **(A)** if the linker's copies of one *tile* fit, the field is linked tile by tile (K3) with each tile's arrays
   sliced from the memmaps, and the limit applies to the largest tile; **(B)** if they do not, a field whose linker
   input cannot fit is skipped as today. 
3. A skipped field is named in the run log, in the run summary's PARTIAL list, and on the Tracking page as an untracked
   field with the reason sentence the step wrote (the record's `reason`, `untracked_field` at
   `track_tables.py:975`), which the page already shows for other skip reasons — check that it does on a volume run.

**Tests.** `tests/test_zstack_tracking_volume.py`: `test_a_field_over_the_limit_streams_from_disk` with the limit
set low through the environment variable, asserting the linker stub received the same arrays as the in-memory run
(equal arrays, so streaming changes nothing tracked) and that the memmap files are gone afterwards, also after a
raising stub; `test_a_field_whose_tile_cannot_fit_is_named_in_the_summary` (branch B).

**Wrong implementation.** Streaming the reads but materialising `np.asarray(memmap)` before linking — a stub that
asserts it receives a `np.memmap` (or a slice of one) rejects it.

**Break it.** Remove the `finally` cleanup: the raising-stub test must find the files left behind.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_tracking_volume.py tests/test_track_step.py`.

**Docs.** ARCHITECTURE.md: the step's memory rule for volumes. README: what happens to a field too large to track.

**Review.** That scratch files cannot leak. That the limit is applied to what is resident.

**Files.** `pipeline/tracking.py`, `tests/test_zstack_tracking_volume.py`, `_Docs/Markdowns/ARCHITECTURE.md`,
`_Docs/Markdowns/README_WellViewer.md`.

## Names this section needs that §10.1 does not rule

- `pipeline.tracking._read_raw_plane(archive, member, shape, z_spec=None, *, phase=False) -> (frame, plane_index)`
  — H7's name, extended by K0 to take a `ZSpec` and return the plane used.
- `pipeline.tracking.z_spec_from_record(record)` and `pipeline.tracking.z_provenance(z_spec, phase_plane)` (K0).
- The track record's `provenance["z"]` dict `{handling, plane_index, range_index, step_every, phase_plane}` and
  field keys `z_planes`, `plane_index_by_timepoint` (K0); `RECORD_FORMAT_VERSION = 2` in `track_tables` and
  `tracking_launch`.
- `field_memory_bytes(..., stack_planes, stack_itemsize)` (K0) and `depth=` (K1); `FieldStacks.plane_indices`,
  `z_planes` (K0), `z_plane_indices`, `is_volume` (K1); `_label_plane_indices` (K1).
- The tracking step's own `--z_handling`, `--z_plane_index`, `--z_range_index`, `--z_step_every` and `--phase_token`
  flags, passed by `tracking_launch._step_argv` (K0).
- `parameters["drift_axes"]` (K2); `parameters["um_per_px"]`, `["um_per_plane_index"]`, `["distances_3d_reason"]` and
  field key `shape_vox` (K5).
- The optional link column `z_index` in original plane indices, `_read_table_file`'s optional kinds, the derived
  `step_um`, `path_um`, `net_um`, `mean_step_um`, `msd_um2` (K5).
- `pipeline.track_tables.z_index_from_stack_position(position, plane_indices)` (K5, K7).
- `util.acquisition_record.dataset_pixel_size_um(record)` (K5), which `units_compute.pixel_size_um` delegates to.
- `pipeline.tracking.VOLUME_MODELS` and `selftest_frames_3d`, the self-test mode key `"volume"` (K4 branch A).
- `BUNDLE_FORMAT_VERSION = 2` for volume bundles only; `SUPPORTED_BUNDLE_FORMAT` as a set (K9 branch A).
- The refusal sentences K4 and K9 need under branch B, and K10's `Re-measuring a Whole volume run is not yet
  available; run the analysis again.` — none is in §6.13.
- Test files `tests/test_zstack_tracking_reads.py`, `…_volume.py`, `…_link.py`, `…_units.py`, `…_export.py`,
  `…_review.py`, `…_film.py`.

## Contradictions with §7 or §8 found while reading the code

1. **The bundle path is missing from K0's files.** `review/features/tracking/bundle_compute.write_bundle` reads raw
   frames through `tracking.read_field_stacks` (about line 327), so a stack run's Motile bundle is wrong or refused
   unless K0 passes it the run's `ZSpec`. K0's spec adds it; the tracker's row does not list it.
2. **Re-measure is a stage-1 defect too.** `_remeasure_reads._corrected_frames` (70) reads page 0 through
   `load_2d_gray_with_ceiling`, so after K0 a tracked max run re-measures plane 0 against masks made on the
   projection. The tracker puts re-measure only under K10 (stage 2); it belongs with K0 or a stage-1 row.
3. **Format 2 relinks every existing tracked well once.** The tracker says bump the record format; `track_well`'s
   reuse gate requires an equal `format_version` (about lines 1522–1533), so every format-1 record is relinked on
   its next run. That is the intended consequence of a reuse key widening, but §7 does not say it, and users will see
   a full relink.
4. **K2 says "the page says so" with no Review file.** The page sentence needs K7's `units_compute` change; K2's row
   lists only pipeline files. This spec puts the sentence in K7.
5. **K5 lists `pipeline/tracking_launch.py`, which is probably not needed.** The step can read
   `acquisition.json` beside `in_zip` itself, as `pipeline/nanowell_task.py:857` and `:1204` do. Today the step has no
   pixel size at all (only Review's `units_compute` reads it), which §7 does not mention.
6. **The unit of the Z step is not ruled for tracking.** `spec_I.md` makes `z_step_um` the spacing between stored
   planes; a track's `z_index` counts original planes. K5 divides by the kept-index gap. §10.1 should say which
   quantity `z.z_step_um` is in `pipeline_info.json` too, or two readers will disagree.
7. **A new required link column would break every older file.** `_read_table_file` (`track_tables.py:1144`) requires
   every column in its kinds, so `z_index` must be optional (K5); §7's wording ("Z positions in the tables") does not
   warn of it.
8. **K4's and K15's refusals depend on V10's unspecified names.** V10 owns the CLI and card refusal of volume with
   tracking; K4 lifts or rewords it without a name to edit. V10's spec should name the constant.
9. **V's Z-step and pixel-size flags are not in §10.1.** K5 reads them from the acquisition record, not from flags;
   if V adds `--z_step_um`, the step and Review would then have two sources.
