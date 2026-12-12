### How sections 10.3 to 10.14 were written, and how to read them

Each section below was written by a separate specification writer, reading the code at the commit it names
(`3ea9067` to `cf93496`); its file and line references are to that commit, and the worker re-reads them before
changing anything (§10.0, step 0 and "Reproduce first"). Where two writers needed the same new name they read each
other's lists and reused it; the names no section of §10.1 rules are gathered in §10.15, and the places where a
writer found the tracker's own rows wrong against the code are gathered in §10.16. Where a specification and a row
of §7 disagree about files, dependencies or scope, **the specification is the newer reading of the code and
governs**, and the row's text is corrected when the row is assigned. Decisions the specifications leave to the user
are listed in §10.17; a row with an open decision is not assigned until it is answered.

Two facts found while checking, which several sections rest on (from the writer of sections H and S):

- **tifffile writes a `(3, H, W)` or `(4, H, W)` array as one planar-RGB page by default.** A three-plane
  uint16 stack written with `tifffile.imwrite(path, stack)` is stored as a single page with
  `photometric=RGB`, `planarconfig=SEPARATE`, and series axes `SYX`. Passing `metadata={'axes': 'ZYX'}` does
  not prevent it: the series then reports axes `ZYX` while the page is still photometric RGB. Only
  `photometric='minisblack'` writes three pages (series axes `QYX` without metadata, `ZYX` with ImageJ, OME or
  the tifffile shaped metadata). Without metadata, a 5-page minisblack file reads axes `IYX`. So any writer of
  a stack in this work (S1's `write_stack`, every test fixture) must pass `photometric='minisblack'`, and any
  reader must treat a planar-RGB page as colour, not as three planes.
- **The pipeline measures a planar-RGB page at its red plane, silently.** `pipeline.io.first_2d_plane`
  (`pipeline/io.py:85`) moves a leading axis of 3 or 4 to the end and then takes the trailing-colour rule;
  a test image whose only signal was a green square measured a maximum of 0.0. Today's single-page RGB inputs
  are refused by `ColourImageError` (`pipeline/io.py:79`) only when the channels differ; a planar page whose
  channels differ goes the same way. This is pre-existing and is recorded here because H1's rule has to keep
  it refused.

### 10.3 Section H

#### H1 — One "colour or stack" rule, and Review stops averaging a stack

**Depends on:** nothing. Lands before H2, H7 and S1 (S1 moves the rule's function into `pipeline/zstack.py`).

**Reproduce first.** `review/data/zip_members.py::open_imgref_as_array` (lines 318–410) reads the whole member
with `tifffile.imread` (line 354), drops leading axes while `ndim > 3` (355–356), moves a leading axis of 1, 3
or 4 to the end as colour (357–358), and for greyscale takes the mean over that axis (359–361). Checked with
minisblack multi-page fixtures whose pages each hold a different constant:

| Pages | Review, greyscale | Review, colour | Pipeline (`load_2d_gray_with_ceiling`) |
|---|---|---|---|
| 3 | `(H, W)`, the mean of the three pages | `(H, W, 3)` | page 0 |
| 4 | `(H, W)`, the mean of the four pages | `(H, W, 4)` | page 0 |
| 5 | `(5, H)` — the mean over the image's width, a strip | `(5, H, W)` | page 0 |
| 10 | `(10, H)` | `(10, H, W)` | page 0 |

So Review shows a different image from the one the pipeline measured for every depth, and for depth ≥ 5 shows
a strip. The tracker's description is right. The pipeline side reads with `imread` (`pipeline/io.py:154`) and
then `first_2d_plane` (85–120): `ndim == 3` with `min(shape[:2]) > 4` and a trailing axis of 3 or 4 is colour;
otherwise index 0 is taken until 2-D. A `(3, H, W)` array therefore becomes `(H, W, 3)` and is colour, which is
right for a planar RGB page and wrong for a 3-plane stack read without its axes.

**Change.**

- `pipeline/io.py`: new public
  `colour_or_stack(arr: np.ndarray, axes: str | None = None) -> tuple[str, np.ndarray]`, returning
  `("plane", YX)`, `("colour", YXS)` or `("stack", ZYX)`. Rule, metadata first and shape second:
  - When `axes` is given (the series axes from tifffile) and contains `S`: colour, with `S` moved last.
  - When `axes` is given and has exactly one non-`YX` axis longer than 1 that is not `S` (`Z`, `Q`, `I`, `C`
    with a minisblack page, `T`): a stack along that axis, moved first. Two such axes raise
    `ValueError("This image has more than one axis besides Y and X (axes <axes>); it cannot be read as one plane or one stack.")`.
  - When `axes` is `None`: today's shape rule, unchanged, so a caller that has only an array (a decoded PNG,
    an array from `imageio`) behaves as before.
  - When `axes` names colour but the array's shape cannot be colour (an `S` axis longer than 4), raise
    `ValueError` with the §6.3 sentence `Cannot tell a 3-plane stack from a color image. Re-convert this dataset.`
- `first_2d_plane(arr, *, axes=None)`: gains the keyword; with `axes` it calls `colour_or_stack` and returns
  page 0 of a stack, the plane itself, or applies today's colour handling (grey-equal channels collapse,
  differing channels raise `ColourImageError`). With no `axes`, byte-identical behaviour to today.
- `load_2d_gray_with_ceiling` (128–161): reads through `tifffile.TiffFile(src)`, takes `series[0]`, reads
  `series[0].asarray()` and `series[0].axes`, and passes both to `first_2d_plane`. Non-TIFF inputs keep the
  `imageio` path with `axes=None`. (S1 later replaces the whole-series read with `zstack.read_plane(src, 0)`;
  H1 does not stream.)
- `review/data/zip_members.py::open_imgref_as_array`: replace lines 354–358 with a read through
  `tifffile.TiffFile` that takes `series[0]` and its axes, then `pipeline.io.colour_or_stack`. A `"stack"` result
  decodes to plane 0 (the plane the pipeline measures until R1 lands); `"colour"` is returned as today
  (greyscale: mean over the colour axis, as today; that is a colour image, not a stack); `"plane"` as today.
  The `while ndim > 3` loop goes: it is replaced by the rule's refusal of two extra axes, which the decoder
  catches and returns `None` for, as it does for every other unreadable member (its existing `swallow` path).
- `review/data/image_discovery.py` (284–315) needs no change: its LRU key `(path, greyscale, mtime)` still
  identifies the decoded array.

**Tests.** New `tests/test_zstack_decode_rule.py` (fast lane, no app). Fixtures are written with
`photometric='minisblack'` and `metadata={'axes': 'ZYX'}` and each page holds a different constant (page *k* =
`100 * (k + 1)`), so page 0, the mean, the max and a strip all give different answers:

- `test_review_decodes_a_stack_to_the_measured_plane[depth]` for depth 2, 3, 4, 5, 11: greyscale decode is
  `(H, W)` and equals page 0 (value 100 everywhere). Depth 3 rejects the mean (200), depth 5 rejects the strip.
- `test_review_and_pipeline_read_the_same_plane[depth]`: `open_imgref_as_array(..., greyscale=True)` equals
  `load_2d_gray_with_ceiling(...)[0]` element for element, for a loose file and for a zip member.
- `test_a_planar_rgb_page_is_still_colour`: a single planar-RGB page (tifffile's default for `(3, H, W)`) with
  differing channels decodes to `(H, W, 3)` in Review and raises `ColourImageError` in the pipeline.
- `test_an_rgb_page_with_equal_channels_is_still_grey`: today's grey-RGB behaviour is unchanged on both sides.
- `test_two_extra_axes_are_refused`: a `(2, 3, H, W)` `CZYX` file returns `None` from the decoder and raises
  `ValueError` naming the axes from `colour_or_stack`.
- `test_no_axes_keeps_todays_shape_rule`: `first_2d_plane(arr)` without `axes` returns today's answer for
  `(H, W)`, `(H, W, 3)`, `(3, H, W)` (the `(3, H, W)` case is the existing colour reading, pinned so H1 does not
  change array-only callers).

**Wrong implementation.** Keeping the shape rule and only removing the greyscale mean: depth 3 and 4 then come
back as colour `(H, W, 3)` and `(H, W, 4)` in the non-greyscale decode, and the greyscale decode still averages
— `test_review_decodes_a_stack_to_the_measured_plane[3]` reads 200, not 100. Taking `arr[0]` whenever
`ndim == 3`: the planar-RGB test fails because a colour image becomes its red plane.

**Break it.** Put back `if arr.ndim == 3 and arr.shape[0] in (1, 3, 4): arr = np_module.moveaxis(arr, 0, -1)`
ahead of the new rule in `open_imgref_as_array`. `test_review_decodes_a_stack_to_the_measured_plane[3]` must
fail with `AssertionError` showing the decoded maximum 200.0 against the expected 100.0.

**Run.** `scripts/test.sh tests/test_zstack_decode_rule.py tests/test_pipeline_io.py tests/test_image_discovery_decode_cache.py tests/test_frame_load_errors.py tests/test_image_table_decode_cache.py`
(the new file and the existing reader and decoder tests), the guard family (CLAUDE.md §2), `ruff check .`. Prove the new test bites with
`scripts/prove_guard.sh tests/test_zstack_decode_rule.py` only for the cases whose symbols exist on the base
(`open_imgref_as_array`, `load_2d_gray_with_ceiling`); `colour_or_stack` is new, so its cases are proven by the
mutation above on HEAD.

**Docs.** ARCHITECTURE.md §6.7 (the `first_2d_plane` paragraph, ~line 23791): state the rule, metadata first
and shape second, and the planar-RGB default. The `image_repository` / decode-door row (~7275): Review decodes
a stack to the plane the pipeline measures. README_WellViewer.md: one sentence in the Image Table / image
viewer section that a multi-page image shows its first plane until Z viewing exists.

**Review.** Check the decoder reads `series[0].axes`, not `pages[0]` (a page has no Z axis). Check the
non-TIFF path is untouched. Check the `(3, H, W)` array-only case still reads as colour (several callers pass
arrays, not files). Check the LRU still keys on what it decodes.

**Files.** `pipeline/io.py`, `review/data/zip_members.py`, `tests/test_zstack_decode_rule.py`,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

#### H2 — A run that reads page 0 of a stack says so, per well and in `pipeline_info.json`

**Depends on:** H1 (the recorder is fed from the reader H1 rewrites, and the "is this a stack" decision is H1's
rule; noting page counts with today's shape rule would count a planar-RGB page as three planes). The tracker
lists H2 with no dependency; that is a contradiction, recorded at the end.

**Reproduce first.** Build a zip whose `C01` holds one 2-D field and two 3-page minisblack stacks, run the
pipeline through `tests/_pipeline_plate.py::run_main` with the `stubbed_segmenter` fixture, and read the run
log and `pipeline_info.json`: the log is silent and the sidecar has no record that any member held more than
one page. `load_2d_gray_with_ceiling` (`pipeline/io.py:128`) reads the whole member and keeps page 0; nothing
counts it. `review/domain/viewer_state.py::read_pipeline_info` (66–196) builds a whitelist dict (107–163) with
no `z` key, so even a written block would not reach Review.

**Change.**

- `pipeline/run_report.py` (stdlib only, as now): a process-local recorder.
  - `begin_page0_reads() -> None`: clears the recorder. Called once per well.
  - `note_page0_read(member_name: str, pages: int) -> None`: records a member read at page 0 that held
    `pages > 1` planes. Guarded by a `threading.Lock`, because `_process_groups_in_worker`
    (`process_microscopy.py:1647`) loads groups on a `ThreadPoolExecutor` (line 1831) in the same process.
  - `write_well_report` (379) drains the recorder and adds `page0_members: int` and `page0_pages: int` (the
    largest page count seen) to the well's record only when at least one member was noted, so the records of
    every 2-D run are byte-identical to today's.
  - The same call logs one warning per well, at WARNING so the run log colours it:
    `Well C01: 2 images hold 3 Z-planes each; this run measured plane 1 of each and ignored the rest.`
    (when page counts differ: `hold 3 to 11 Z-planes`). Plane numbers in the sentence are 1-based (§10.1).
  - `finalize_run_report` (677) and `merge_fetched_run_report` (738) derive
    `page0_wells = sorted(well for well, rec in wells.items() if rec.get("page0_members"))` and write it into
    the `z` block: they read the existing `z` block from the sidecar (P3 will write one at the start of a run;
    today there is none), set `page0_wells`, default `handling` to `None` when absent, and merge the whole
    block. `merge_into_pipeline_info` (654) replaces top-level keys, so writing `{"z": {"page0_wells": …}}`
    alone would erase P3's block — the read-modify-write is the point. The `only_wells` path keeps the
    `prior_block` rule: wells outside `ran_wells` keep their previous `page0_members`.
- `pipeline/io.py::load_2d_gray_with_ceiling`: after H1's series read, when the rule says `"stack"`, calls
  `run_report.note_page0_read(name, depth)`. `pipeline.io` already imports nothing from `run_report`; the
  import is of a stdlib-only module, so the layering is unchanged.
- `process_microscopy.py::process_well_zip_task` (1953): one line, `begin_page0_reads()` directly after
  `prepare_staging_dir(tmp_images, well_label)` (2008). The file is at 3004 lines against
  `PROCESS_MICROSCOPY_BUDGET = 3005` (`tests/test_monolith_budgets.py:124`); the import goes on an existing
  `from pipeline.run_report import …` line, so the net is +1 and the budget is met with 0 lines left. If any
  row lands first and uses the last line, this call moves into a helper in `pipeline/run_report.py` called
  from an existing line, never a budget raise.
- `review/domain/viewer_state.py::read_pipeline_info`: whitelist
  `"z": dict(data["z"]) if isinstance(data.get("z"), dict) else {"handling": None}` (§10.1's legacy reading).
- `review/features/home/pipeline_info/tab_view.py`: in the Acquisition section (162–166) add a row
  `("Measured on", …)` shown only when `info["z"].get("page0_wells")` is non-empty, reading
  `plane 1 (earlier version) — wells C01, C02`. This is §8 Q5's record. The raw catch-all (216–238) already
  shows unknown keys; the `z` key joins its known-keys set so it is not shown twice.

**Scope to state in the code and the docs.** The record covers what `run_report` covers: a well whose groups
were all skipped by an incremental run re-reads nothing and so notes nothing, and keeps its previous record
through the `prior_block` rule only on an `only_wells` run. A nanowell run reads through
`pipeline/nanowell_task.py:327::_read_tif`, not `load_2d_gray_with_ceiling`, and is recorded only once H7
routes that reader; until then its wells are not listed. Both are written in the docstring, not left silent.

**Tests.** New `tests/test_zstack_page0_record.py`, through `run_main(monkeypatch, plate, …)` with
`stubbed_segmenter`, so the real loader runs. Fixture: `C01` with `F001` a 2-D image, `F002` and `F003` 3-page
stacks; `C02` all 2-D. The members are ordered so that an implementation sampling the first member, or the
first well, sees only 2-D.

- `test_the_run_log_names_the_well_and_the_plane_count`: the log holds exactly one warning for C01, naming
  `2 images` and `3 Z-planes`, and none for C02.
- `test_pipeline_info_lists_the_page0_wells`: `z.page0_wells == ["C01"]`, `z.handling is None`; the C01 well
  record has `page0_members == 2`, `page0_pages == 3`; the C02 record has neither key.
- `test_a_2d_run_writes_no_page0_keys`: an all-2-D plate's well records equal today's key set exactly.
- `test_an_existing_z_block_survives_the_merge`: pre-seed the sidecar with `{"z": {"handling": "max",
  "planes_total": 3}}`; after the run both keys are still there beside `page0_wells`.
- `test_review_reads_a_legacy_sidecar_as_handling_none`: `read_pipeline_info` on a sidecar with no `z` returns
  `{"handling": None}`.
- `test_pipeline_info_shows_measured_on`: the existing `SimpleNamespace` ctx pattern of
  `tests/test_pipeline_info_view.py` builds the view; the Acquisition section has the row with the wells, and
  a sidecar with an empty list has no such row.

**Wrong implementation.** Writing `page0_wells` with `merge_into_pipeline_info({"z": {...}})`: the
pre-seeded-block test fails. Counting in `_load_image_group` from the first member only: C01 is missed. Noting
every read with its page count, including 1: the 2-D test fails on extra keys.

**Break it.** Delete the `note_page0_read` call in `load_2d_gray_with_ceiling`.
`test_pipeline_info_lists_the_page0_wells` must fail with `AssertionError: assert [] == ['C01']`.

**Run.** `scripts/test.sh tests/test_zstack_page0_record.py tests/test_pipeline_info_view.py tests/test_only_wells_run.py tests/test_a_part_way_well_is_not_sealed.py tests/test_reuse_is_keyed_completely.py tests/test_monolith_budgets.py`,
then `python scripts/lane_needed.py remote` and `scripts/test.sh --remote` if it names files
(`merge_fetched_run_report` is on the remote path), the guard family, `ruff check .`.

**Docs.** ARCHITECTURE.md: the run-report paragraph (the per-well record's keys) and the `pipeline_info.json`
`z` block, stating `page0_wells` and the scope above. README_WellViewer.md: Home ▸ Pipeline Info's *Measured
on* row, and the run-log warning, in the run-log section.

**Review.** The recorder is per process and per well: check `begin_page0_reads` is called before any group of
the well loads, and that nothing else runs between it and `write_well_report` in that process. Check the
warning is WARNING, not INFO. Check the key set of a 2-D record is unchanged (an extra key changes digests some
tests read).

**Files.** `pipeline/io.py`, `pipeline/run_report.py`, `process_microscopy.py`, `review/domain/viewer_state.py`,
`review/features/home/pipeline_info/tab_view.py`, `tests/test_zstack_page0_record.py`,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

#### H3 — The schema guesser does not offer a Z slot as the channel

**Depends on:** nothing. Lands before S2, which turns the claimed slot into a `z` field.

**Reproduce first.** `util/schema_infer.py::_pick_channel_slot` (385–415) takes an alphabetic slot with 2–12
distinct values, preferring one that varies within a tile, then the fewest distinct values. `z00`, `z01` are
alphabetic-leading, so they qualify. Checked with `infer_schema` on generated names `<exp>_<well>_<fov>_<ch>_<z>`
and permutations:

| Names | Guessed channel slot |
|---|---|
| 3 channels × 2 planes | the z slot (`['z00', 'z01']`) — fewer distinct values wins |
| 1 channel × 5 planes | the z slot (the real channel has 1 value and is not eligible) |
| 4 channels × 3 planes, channel last | the z slot |
| 2 channels × 11 planes | the real channel |
| 2 channels × 3 planes | the real channel |

So the tracker's finding holds, and it is decided by the count rule, not by order.

**Change.** In `util/schema_infer.py`:

- `_Z_RE = re.compile(r"(?i)^z\d+$")` beside `_TP_RE` (58) and `_FOV_RE` (59), and
  `_is_z_plane(values: set[str]) -> bool`: every value matches and there are at least two.
- `_classify_slots` (430–493): before the experiment and channel passes, claim the first slot whose values are
  all Z-looking: `z_i`, added to `used`, field left as `ignore` (S2 makes it `z`). It returns
  `fields, well_i, chan_i, checks, z_i` (`z_i` may be `None`); its one caller, `infer_schema` (556), is
  updated.
- `InferredSchema` (64) gains `z_slot: int | None = None` and `z_tokens: tuple[str, ...] = ()` (sorted
  natural order). `summary` adds: `Position 5 reads as a Z-plane (z00 to z10), not a channel.` (1-based
  position, as the summary already counts).

**Tests.** New `tests/test_zstack_schema_guess.py`, pure, from generated name lists:

- `test_a_z_slot_is_never_the_channel[case]` over the five reproduced cases: `chan_i` is the real channel's
  position and `z_slot` the z position. The first three fail today.
- `test_the_summary_names_the_z_tokens`: the exact sentence, first and last token.
- `test_a_channel_starting_with_z_is_still_a_channel`: channels `Az488`, `Zs488`, `z488x` with no Z slot — the
  anchored regex must not claim them (an unanchored `z\d+` claims `Az488`).
- `test_no_z_slot_leaves_the_guess_unchanged`: for every case in `tests/test_schema_infer.py`'s fixtures the
  result is the same as on the base (parametrise over the existing examples by importing them, or copy three).

**Wrong implementation.** Excluding a slot from the channel pass when any value matches `z\d+`: a channel slot
named `z1`, `GFP` (one odd value) would be dropped; the `_is_z_plane` all-values rule is what the
`test_a_channel_starting_with_z_is_still_a_channel` fixture plus a mixed slot rejects. Sorting the tokens
lexically gives `z1, z10, z2`; the summary test with 11 planes named `z1`…`z11` rejects that.

**Break it.** Remove `used.add(z_i)` in `_classify_slots`. `test_a_z_slot_is_never_the_channel[3ch_2z]` must fail
with `AssertionError` showing the guessed channel index equal to the z slot's index.

**Run.** `scripts/test.sh tests/test_zstack_schema_guess.py tests/test_schema_infer.py tests/test_analyze_schema_detect.py tests/test_import_loose_schema_detect.py`,
the guard family, `ruff check .`.

**Docs.** ARCHITECTURE.md, the `schema_infer` paragraph (~9691): the Z slot is claimed before the channel pass,
and why (the fewest-distinct rule prefers it). README_WellViewer.md, Filename schema (~1138): the detector
says when it sees Z-plane tokens.

**Review.** `util/` is rsynced to the remote worker: no new import. The regex is anchored at both ends.
`_classify_slots`'s return change is caught by every caller (there is one).

**Files.** `util/schema_infer.py`, `tests/test_zstack_schema_guess.py`, `_Docs/Markdowns/ARCHITECTURE.md`,
`_Docs/Markdowns/README_WellViewer.md`.

#### H4 — Auto-threshold reads one plane, and a shape mismatch is counted

**Depends on:** nothing (uses today's `first_2d_plane`; picks up H1's axes when H1 lands, without change here).

**Reproduce first.** `pipeline/auto_threshold.py::_sample_one_well` (273–318) already passes the input frames
through `first_2d_plane` (298–303) — the tracker's wording ("stops slicing the last axis") is out of date for
that half. The labels and tophat are still sliced `[..., 0]` at 309–312, which for a `(Z, H, W)` array gives
`(Z, H)`. `sample_cell_and_bg` (76) then sees `labels.shape != fluor.shape` and returns `[], []` at line 91,
silently: the well contributes nothing, and `decode_failed` is not incremented, so the run reports a clean
sample that is short. Today's pipeline writes 2-D labels and tophat, so this is latent until a volume run
writes 3-D outputs (V-rows) or someone points the pass at third-party outputs. The Review side,
`review/data/auto_threshold.py::_open_image_at` (70–89), slices `[..., 0]` at line 88 the same way.

**Change.**

- `pipeline/auto_threshold.py::_sample_one_well`: the labels and tophat go through `first_2d_plane` (labels
  with integer dtype preserved; `first_2d_plane` returns the plane unchanged for integers). A
  `ColourImageError` counts in `decode_failed[ch]` and is logged at debug, like the read failure above it.
- `sample_cell_and_bg` (76): the shape mismatch at 91 stays a `[], []` return (the function is pure and has
  other callers), but `_sample_one_well` checks the shapes first and, on mismatch, increments
  `decode_failed[ch]` and logs `Auto-threshold: skipping <label> / <fluor>: shapes (Z, H, W) and (H, W) differ`.
- `review/data/auto_threshold.py::_open_image_at`: `[..., 0]` becomes `first_2d_plane(arr)`; a
  `ColourImageError` returns `None`, which its callers already treat as unreadable.

**Tests.** New `tests/test_zstack_auto_threshold_planes.py`, pure, writing small TIFs:

- `test_a_stacked_tophat_is_sampled_at_plane_one`: labels 2-D, tophat a 3-page stack whose pages hold 10, 50,
  90 inside the labelled cell; the sampled mean is 10. `[..., 0]` gives a shape mismatch and no samples; a
  max gives 90.
- `test_a_grey_rgb_tophat_reads_as_grey`: tophat `(H, W, 3)` with equal channels; the mean equals the channel
  value. An `arr[0]` implementation reads a row and fails the shape check.
- `test_a_shape_mismatch_counts_as_a_decode_failure`: labels `(64, 64)`, tophat `(32, 32)`;
  `decode_failed[ch] == 1` and a debug record names both shapes.
- `test_review_opens_one_plane`: `_open_image_at` on a 3-page stack returns `(H, W)` equal to page 0.

**Wrong implementation.** `np.squeeze` then `[..., 0]`: still slices the last axis of a stack. Returning `[]`
without counting: the decode-failure test fails.

**Break it.** Revert line 312 to `fluor_arr = fluor_arr[..., 0]` (and drop the `first_2d_plane` call for it).
`test_a_stacked_tophat_is_sampled_at_plane_one` must fail with `AssertionError` on an empty sample list.

**Run.** `scripts/test.sh tests/test_zstack_auto_threshold_planes.py tests/test_auto_threshold_pass.py tests/test_auto_threshold_decode_skip.py tests/test_tracking_auto_threshold_follows_mask_edits.py`,
the guard family, `ruff check .`.

**Docs.** ARCHITECTURE.md, the auto-threshold paragraph: every image it reads goes through `first_2d_plane`, and
a shape mismatch is a counted decode failure. README: none (no visible change on 2-D data); say so in the PR.

**Review.** Integer labels must not be cast to float. The count goes into the same `decode_failed` that the
existing decode-skip test reads, so its message wording is consistent.

**Files.** `pipeline/auto_threshold.py`, `review/data/auto_threshold.py`,
`tests/test_zstack_auto_threshold_planes.py`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### H5 — Cellpose's "3D stack used" warning is muted only for the deliberate 2-D batch

**Depends on:** nothing.

**Reproduce first.** `pipeline/cellpose.py::_CellposeChatter` (288–310) drops every record containing
`3D stack used, but stitch_threshold=0 and do_3D=False` (EXPECTED, line 297), and the filter is installed on
Cellpose's loggers for the whole worker by the loop at 126–135 inside `_cellpose_model`. So a real 3-D array
passed to a 2-D model by mistake — exactly the volume-run defect the warning exists for — is silent. The
intended case is `_segment_cellpose_many` (465–520), which stacks 2-D crops into one batch, and the
`_network_batch` probe (588/606), which does the same.

**Change.** In `pipeline/cellpose.py`:

- `_BATCHING = threading.local()`, and a context manager `_deliberate_batch()` that sets
  `_BATCHING.active = True` for its body.
- `_segment_cellpose_many` and the `_network_batch` probe call the model inside `with _deliberate_batch():`.
- `_CellposeChatter.filter`: the "3D stack used" text is dropped only when `getattr(_BATCHING, "active",
  False)`; the "no seeds" text is dropped always, as now. EXPECTED becomes two names,
  `BATCH_ONLY = ("3D stack used, but stitch_threshold=0 and do_3D=False",)` and
  `ALWAYS = ("no seeds found in get_masks_torch",)`.
- Extract the install loop (126–135) as `_install_chatter() -> None` (idempotent: it checks for an existing
  `_CellposeChatter` on each logger, as the loop does now). No behaviour change; it makes the filter testable
  without building a model.

The thread-local is right because Cellpose logs synchronously from the calling thread; the fov
`ThreadPoolExecutor` may run a deliberate batch and a single call at once, and a module flag would mute both.

**Tests.** New `tests/test_zstack_cellpose_warning.py`, with stub models in the style of
`tests/test_cellpose_versions.py` (no Cellpose installed), and `caplog`:

- `test_the_warning_is_muted_inside_a_batch`: a stub `eval` logs the 3D message to `cellpose.models`; called
  through `_segment_cellpose_many`, no record reaches caplog.
- `test_the_warning_passes_outside_a_batch`: the same stub called through `_segment_cellpose` with a 3-D
  array: exactly one WARNING record with the text.
- `test_the_warning_passes_on_another_thread_during_a_batch`: one thread holds `_deliberate_batch()` open
  (an `Event`), another logs the message; it is recorded. A module-level flag fails this.
- `test_no_seeds_is_always_muted`.

**Wrong implementation.** Removing the text from EXPECTED: the batch test fails (the user sees the warning on
every deliberate batch). A global flag: the other-thread test fails.

**Break it.** Put the 3D string back into the always-dropped tuple. `test_the_warning_passes_outside_a_batch`
must fail with `AssertionError: assert 0 == 1` on the count of records.

**Run.** `scripts/test.sh tests/test_zstack_cellpose_warning.py tests/test_cellpose_versions.py tests/test_cellpose_batched_masks.py tests/test_cellpose_network_batch.py tests/test_cellpose_load_oom.py`,
the guard family, `ruff check .`.

**Docs.** ARCHITECTURE.md, the Cellpose chatter paragraph (~13145): which messages are muted and where.

**Review.** The flag is reset in a `finally`. `_install_chatter` is still called from the same place, once per
model build. Check no other caller batches crops without the context manager (grep `eval(` in `pipeline/`).

**Files.** `pipeline/cellpose.py`, `tests/test_zstack_cellpose_warning.py`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### H6 — Remote staging keeps a member by its channel slot

**Depends on:** nothing.

**Reproduce first.** `services/remote_staging.py::_member_matches` (674–679) keeps a member when any keep token
is a *substring* of its basename. `_plan_staging` (341, filter at 407–415) applies it. So with channels `GFP`
and `DAPI`, a member `GFPscreen_C01_F001_mCherry.tif` (experiment `GFPscreen`, channel `mCherry`) is uploaded,
and a member `exp_C01_F001_eGFP.tif` is uploaded as if it were GFP; the pipeline groups by the schema's channel
slot (`util/schema.py::channel_slot`, 83) and nuclear test (`is_nuclear_filename`, 88), so the remote run then
measures a different set from the local one. `_plan_staging` already receives `filename_schema` and
`filename_sep`.

**Change.**

- `_member_matches(member: str, keep_tokens: set[str], *, channel_idx: int | None, sep: str) -> bool`: kept
  when `util.schema.is_nuclear_filename(base, stem, tok, channel_idx, sep)` holds for any keep token. That
  function (`util/schema.py:88`) is the predicate the pipeline's dir and zip scanners classify with: with a
  channel slot it compares the token at that slot exactly; with `channel_idx is None` it is today's substring
  test, so a run with no schema is unchanged. Despite its name it is a slot-equality test for any token, and
  reusing it is the point — the two sides cannot then drift.
- `_plan_staging`: `channel_idx = channel_slot(parse_schema(filename_schema))` once, passed to every call.
- The zero-match branch (410–415) is unchanged: a well whose members match nothing under the slot rule is
  listed in `zero_match` and fails after the pass, as today — but now a well that only matched by substring
  (the `eGFP` case) lands there instead of being uploaded with the wrong channel.

**Tests.** New `tests/test_zstack_remote_channel_slot.py`, added to `REMOTE_FILES` in `tests/_lanes.py` with
the reason "Remote staging keeps a member by the schema's channel slot". Fixtures, schema
`experiment_well_fov_channel`:

- `test_an_experiment_named_like_a_channel_is_not_kept`: `GFPscreen_C01_F001_mCherry.tif` with keep `{GFP,
  DAPI}` is dropped; `GFPscreen_C01_F001_GFP.tif` kept.
- `test_a_channel_containing_the_token_is_not_kept`: `exp_C01_F001_eGFP.tif` is dropped.
- `test_staging_keeps_what_the_pipeline_groups`: for a mixed well, the kept list equals the members
  `process_microscopy.find_image_groups_in_zip` (1363) puts in a group for those channels, compared as sets.
- `test_an_experiment_token_equal_to_a_channel_is_not_the_channel`: experiment `GFP`, channel `mCherry` —
  `GFP_C01_F001_mCherry.tif` dropped. The substring rule and a "token anywhere in the name" rule both keep it.
- `test_a_well_matching_only_by_substring_is_zero_match`: a well holding only `eGFP` members is in
  `zero_match`.
- `test_no_schema_keeps_the_substring_rule`.

**Wrong implementation.** Splitting on `sep` and testing every token for membership: the
experiment-equals-channel fixture keeps it.

**Break it.** Restore `return any(tok in base for tok in keep_tokens)` as the whole body.
`test_an_experiment_named_like_a_channel_is_not_kept` must fail with `AssertionError` on the member being in the
kept list.

**Run.** `scripts/test.sh tests/test_zstack_remote_channel_slot.py`, then `scripts/test.sh --remote` (it selects
the staging tests: `test_remote_incremental`, `test_staging_rewrite_reasons`, `test_remote_runner`,
`test_batched_empty_well_correction`), the guard family, `ruff check .`. `services/remote_staging.py` is 796
lines against `REMOTE_STAGING_BUDGET = 1348`.

**Docs.** ARCHITECTURE.md, the `remote_staging` row (~18735): members are kept by the schema's channel slot.
README: the remote run section, one sentence that the uploaded channels are chosen exactly as the run groups
them.

**Review.** `services/` stays Qt-free; `util.schema` is already importable there. The `sep` default must be the
same one the pipeline uses when the form leaves it empty.

**Files.** `services/remote_staging.py`, `tests/test_zstack_remote_channel_slot.py`, `tests/_lanes.py`,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

#### H7 — Every input and output image reader goes through one function, held by a roster guard

**Depends on:** H1, H4 and S1. The tracker lists H1 only; but the function every site is to call is
`pipeline.zstack.read_plane`, which §10.1 rules and S1 creates, so H7 cannot land before S1 (contradiction
recorded at the end). H4 lands first because it edits the same lines of `pipeline/auto_threshold.py`.

**Reproduce first.** Grep on HEAD (`tifffile.imread`, `from tifffile import imread`, `skimage.io.imread`) finds
these readers of an image member that take whatever array tifffile returns:

| Site | Reads | Today with a 3-page member |
|---|---|---|
| `pipeline/io.py:154` `load_2d_gray_with_ceiling` | input | page 0 via `first_2d_plane` |
| `pipeline/auto_threshold.py:297–298` `_sample_one_well` | labels, input | input via `first_2d_plane`; labels H4 |
| `pipeline/nanowell_task.py:327` `_read_tif` | input tile | a `(3, H, W)` float array reaches detection |
| `pipeline/nanowell_tiles.py:205` `read_native` | input tile | the same |
| `pipeline/tracking.py:506` `_read_2d`, called at 571 (labels) and 572 (raw) | labels, input | refused: "is not a 2-D image" (§3.2 j) |
| `review/features/nanowell/image_compute.py:369` `_owner_tile` | input tile | 3-D array to the renderer |
| `review/features/nanowell/full_montage_compute.py:193` `TileStore._read` | input tile | the same (its `_tile_shape` at 140 reads the header only, and is fine) |
| `review/features/image_browser/playground/nanowell_compute.py:184` `_read_member` | input tile | `np.squeeze`, then refuses non-2-D |
| `review/features/smfish/controller.py:34–35` `read_image_arrays` | output LoG, labels | 3-D array |
| `review/features/smfish/worker.py:67, 73` `_process_well` | output LoG, labels | 3-D array |
| `review/features/tracking/_smfish_overlay.py:119` `count` | output | 3-D array |
| `review/data/effective_mask.py:145` `read_label_frame` | labels | refuses non-2-D itself |
| `review/data/zip_members.py:354` `open_imgref_as_array` | everything Review shows | H1's rule |
| `pipeline/zstack_measure.py:210, 212` `load_cho` | the measurement tool's own volumes | whole `ZYX` stacks, on purpose |
| `review/features/tracking/bundle_compute.py:408`, `roundtrip_compute.py:483`, `_motile_launcher.py:329–330, 374` | the tracking bundle's own `labels.tif` / `nuclear.tif` (a `TYX` stack by design) | whole stack, on purpose |
| `pipeline/nanowell_identity.py:1068, 1090` (`skimage.io.imread`) | the run's own montage PNGs | 2-D by construction |
| `pipeline/ome_explode.py` (`TiffFile` page reads at ~1273–1275 and `series.asarray()` at ~1553) | OME-TIFF *source* files in the converter | reads planes by index already |

§3.2 row k's list is right and incomplete: it omits `_smfish_overlay.py`, `effective_mask.py`, and the
`pipeline/io.py` and `auto_threshold.py` imports, which bind `imread` by `from tifffile import imread`
(`pipeline/io.py:41`, `pipeline/auto_threshold.py:28`) so a grep for `tifffile.imread` misses them. The existing
`tests/test_image_repo_bypass.py` forbids importing Review's facade names only; it sees none of these.

**Change.**

- Each input or output site in the table, other than the allowed ones below, reads with
  `pipeline.zstack.read_plane(source, 0)` (the plane the pipeline measures when no handling is set) and, where
  a colour image is possible (the nanowell tile readers, the playground), passes the result through
  `pipeline.io.first_2d_plane`. When P-rows give a run a handling, these sites take the run's `ZSpec` instead;
  that is those rows' change, not this one.
- `pipeline/io.py::load_2d_gray_with_ceiling` reads `read_plane(src, 0)` for a TIFF (H2's note moves with it:
  `read_plane` cannot know it was asked for page 0 of a stack, so the caller calls `page_count` first —
  `page_count` reads no pixels).
- `pipeline/tracking.py`: the raw members (line 572) go through a new `_read_raw_plane(archive, member,
  shape)` that calls `read_plane(..., 0)` and keeps the shape check, so a plate measured from page 0 can be
  tracked on the same plane (resolves §3.2 j for raw images). The labels (571) keep `_read_2d` and its
  refusal: a 3-D label image is a volume run's output and tracking in 3-D is section K's.
- `review/features/image_browser/playground/nanowell_compute.py::_read_member`: `np.squeeze` goes; a
  singleton axis is handled by the rule, and a real stack reads its plane instead of being refused.
- New guard `tests/test_one_image_reader.py`:
  - Walks `tests/_repo_scan.PACKAGE_ROOTS` with `parse_source` (CLAUDE.md §2 rule 2).
  - Flags a call to `imread` bound from `tifffile`, `skimage.io` or `imageio` (by import alias, by attribute
    `tifffile.imread`, and by a module alias such as `libs.tifffile.imread` or `tifffile_module.imread`), and a
    function that both calls `TiffFile(` and `.asarray(`.
  - Keyed `"<path>::<qualname>"`. `ALLOWED` is a dict from key to written reason:
    `pipeline/zstack.py::*` (the reader itself), `pipeline/zstack_measure.py::load_cho` (reads whole
    volumes for the GPU measurement tool), `review/data/zip_members.py::open_imgref_as_array` (Review's decode
    door; R1 reroutes it through `read_stack`/`read_plane`, and removes this entry),
    `review/data/effective_mask.py::read_label_frame` (labels only, refuses non-2-D, which is the right answer
    for a 2-D run's mask), the four tracking-bundle functions (the bundle's own `TYX` files, which are stacks by
    design), `pipeline/ome_explode.py::*` (the converter reads source planes by index), and
    `pipeline/nanowell_identity.py::*` (montage PNGs the run wrote).
  - `test_the_allowed_roster_is_live`: every `ALLOWED` key still names a function that makes such a call
    (§7.5 #10), so an entry cannot outlive its site.
  - A case in `tests/test_guards_bite.py`: a synthetic module with `from tifffile import imread as r` and a
    call `r(x)` must fire; the same module calling `pipeline.zstack.read_plane` must not.

**Tests.** New `tests/test_zstack_readers_read_one_plane.py`: one test per rerouted site, each given a 3-page
minisblack member whose pages hold 100, 200, 300, asserting the array the site hands on is `(H, W)` and equals
100 (`_read_tif`, `read_native`, `_owner_tile`, `TileStore._read`, `_read_member`, `read_image_arrays`,
`_process_well`'s read helper, `count`, tracking's `_read_raw_plane`). A max (300), a mean (200) or a squeeze
that refuses all fail it. Plus `tests/test_one_image_reader.py` as above.

**Wrong implementation.** Adding the sites to `ALLOWED` without rerouting them: the per-site tests fail. A guard
that matches only the text `tifffile.imread`: the guards-bite case with an aliased import fails, and
`pipeline/io.py:154` is invisible.

**Break it.** Put `tifffile.imread(fileobj …)` back into `pipeline/nanowell_tiles.py::read_native`.
`tests/test_one_image_reader.py::test_every_image_read_goes_through_zstack` must fail with an `AssertionError`
naming `pipeline/nanowell_tiles.py::read_native`; and
`test_zstack_readers_read_one_plane.py::test_read_native_reads_plane_one` with the shape `(3, H, W)`. Prove the
guard with `scripts/prove_guard.sh tests/test_one_image_reader.py`: on the base it must fail naming the site
count of the table above minus the allowed rows (eleven functions); a different count is a finding (§7.5 #1).

**Run.** `scripts/test.sh tests/test_one_image_reader.py tests/test_zstack_readers_read_one_plane.py tests/test_guards_bite.py tests/test_image_repo_bypass.py`;
`python scripts/lane_needed.py nanowell-e2e` and `nanowell-features`, and run what they name (the nanowell tile
readers are reached by both); the tracking and smFISH test files the import graph names
(`python scripts/lane_needed.py fast`); the guard family; `ruff check .`.

**Docs.** ARCHITECTURE.md: a paragraph beside §6.7 naming the one reader and the guard; the image_repository row
(~7275) says Review's decode door is the remaining allowed reader until R1.

**Review.** Each `ALLOWED` reason is specific to its site (§7.5 #10), not "legacy". The guard's scan surface is
`PACKAGE_ROOTS` plus the root entry points (`process_microscopy.py`, `allwell_report.py`). No Qt module gains a
pipeline import it did not have — `review/` importing `pipeline.zstack` is the same direction as today's
`pipeline.io` imports.

**Files.** `pipeline/io.py`, `pipeline/auto_threshold.py`, `pipeline/nanowell_task.py`,
`pipeline/nanowell_tiles.py`, `pipeline/tracking.py`, `review/features/nanowell/image_compute.py`,
`review/features/nanowell/full_montage_compute.py`,
`review/features/image_browser/playground/nanowell_compute.py`, `review/features/smfish/controller.py`,
`review/features/smfish/worker.py`, `review/features/tracking/_smfish_overlay.py`,
`tests/test_one_image_reader.py`, `tests/test_zstack_readers_read_one_plane.py`, `tests/test_guards_bite.py`,
`_Docs/Markdowns/ARCHITECTURE.md`.

### 10.4 Section S

#### S1 — `pipeline/zstack.py`: count, read, reduce and write a stack

**Depends on:** M1 (decides the writer's compression and whether streaming over a zip member is worth
building) and H1 (whose `colour_or_stack` moves here). Lands before H7, S5 and every P-, R- and V-row.

**Reproduce first.** There is no `pipeline/zstack.py` (only `pipeline/zstack_measure.py`, the measurement tool).
Two facts the module must be written against, both checked:

- `tifffile.imwrite(path, stack)` of a `(3, H, W)` or `(4, H, W)` uint16 array writes one planar-RGB page
  (axes `SYX`), and adding `metadata={'axes': 'ZYX'}` does not stop it. `photometric='minisblack'` is required.
  zlib compression works without imagecodecs, and also needs `photometric='minisblack'` to avoid the same.
- `pipeline/zip_members.py::ZipMemberReader.open` (110–112) reads a whole member into `BytesIO`, and Python
  3.11's `ZipExtFile.seek` has no fast path for a stored member: it rewinds and reads forward. So "read one
  plane of a zip member without reading the member" is not free even for `ZIP_STORED`; M1 measures what it
  costs.
- §10.1 says `best_focus_index` uses "the measure `pipeline/field_quality.py` already uses for edge focus".
  `field_quality.edge_focus` (160) needs a nucleus mask — it measures the width of a cell's own outline — and
  best focus is chosen before segmentation, where there is no mask. The measure this spec rules instead is the
  normalised Tenengrad (gradient energy over variance) that `field_quality`'s module docstring (40–80) tables
  as gain- and pedestal-invariant and rejects *between fields* because it moves with cell count and nucleus
  size. Between the planes of one field the cells are the same cells, so neither confound applies, and the
  docstring's defocus column (27.47 → 4.19) is the signal wanted. `zstack_measure._sharpest_plane` (348) uses
  Laplacian variance, which the same docstring shows is not gain-invariant; it is not reused. Recorded as a
  contradiction for the orchestrator to rule.

**Change.** New `pipeline/zstack.py`, Qt-free, numpy and tifffile at module scope; scipy imported inside
`best_focus_index` only. Names exactly as §10.1:

- `plane_number(index: int) -> int` (`index + 1`), `plane_index(number: int) -> int` (`number - 1`), each
  raising `ValueError` below its floor.
- `REDUCTIONS = ("max", "mean", "best_focus", "plane")`, `EVERY_PLANE = ("volume",)`.
- `ZSpec` frozen dataclass `(handling, plane_index, range_index, step_every=1)`:
  - `from_args(args)` reads `z_handling`, `z_plane_index`, `z_range_index` (parsed from `"A:B"`) and
    `z_step_every` with `getattr(..., None)` so a namespace from before the CLI rows reads as all-`None`.
  - `__post_init__` refuses `plane` without `plane_index`, `plane_index` without `plane`, `step_every < 1`,
    a range with `A > B` or a negative end, and `handling == "planes"` ("reserved; not built").
  - `planes(depth) -> list[int]`: `range(A, B + 1, step_every)` over the range or the whole depth. A range or a
    plane index past `depth - 1` raises `ValueError("Plane 12 is not in this stack (11 planes).")` with plane
    *numbers*, never clips — clipping silently measures a different set from the one asked for (§7).
- `colour_or_stack(arr, axes=None)` moves here from `pipeline/io.py` (H1); `pipeline/io.py` re-imports it so
  H1's callers are unchanged.
- `open_stack(source)` (a context manager, the one new name beyond §10.1 — reported at the end): opens a path,
  a file object or bytes with `tifffile.TiffFile`, yields an object with `axes`, `depth`, `shape` and
  `plane(i)`, deciding colour against stack by `colour_or_stack` on the series axes and the first page's
  photometric. It is what `page_count`, `read_plane` and the streamed `reduce_stack` share.
- `page_count(source) -> int`: from `series[0].shape` and axes; decodes no pixels. 1 for a 2-D member and for a
  colour image.
- `read_stack(source) -> np.ndarray`: `ZYX`, or `YX` for a 2-D member. Refusals (`ValueError`):
  - more than one non-`YXS` axis longer than 1 (a `CZYX` hyperstack): `This image has a Z axis and a channel
    axis (axes CZYX). Split the channels into separate files.`;
  - an undecidable page (metadata says `Z` while the page is photometric RGB, which is what tifffile writes for
    a 3- or 4-plane stack without `photometric='minisblack'`): the §6.3 text, `Cannot tell a 3-plane stack from a
    color image. Re-convert this dataset.`;
  - a colour image is never returned as a stack: it is returned `YXS` only from `read_plane(src, 0)`'s colour
    path, and `read_stack` raises `ColourImageError` for it (re-exported from `pipeline.io`).
- `read_plane(source, index) -> np.ndarray`: one page, decoded alone (`series[0].pages[index].asarray()`).
  `IndexError("Plane 4 is not in this stack (3 planes).")` with plane numbers.
- `reduce_stack(stack, spec, *, focus_index=None) -> np.ndarray` (`YX`). `stack` is an ndarray or an
  `open_stack` source; for a source, `max` and `mean` stream plane by plane (one plane plus the accumulator in
  memory). `max` keeps the dtype; `mean` returns float32; `plane` returns `stack[spec.plane_index]`;
  `best_focus` returns `stack[focus_index]` and raises when `focus_index` is `None` (the caller records the
  index, P3); `handling is None` returns plane 0 (today's behaviour); `volume` raises
  `ValueError("volume keeps every plane; it is not a reduction")`. A depth-1 stack returns its one plane for
  every reduction.
- `best_focus_index(stack, planes) -> int`: argmax over `planes` of `mean(sobel_x² + sobel_y²) / var(plane)`,
  computed in float64; a flat plane (variance 0) scores 0. Ties go to the lowest index.
- `write_stack(path_or_buffer, stack, *, z_step_um)`: `tifffile.imwrite(..., photometric='minisblack',
  metadata={'axes': 'ZYX', 'z_step_um': z_step_um}, compression=MEMBER_COMPRESSION)`. A 2-D array is refused
  (`write_stack` writes stacks). `MEMBER_COMPRESSION` is a module constant whose value M1 decides: `None` if
  M1 shows a stored member's pages are cheap to reach, `"zlib"` if not. The zip member that holds it is
  written `ZIP_STORED`, as every converter already writes (`nd2_explode.py:324`, `czi_explode.py:500`,
  `ome_explode.py:1547`).
- `services/remote_manifest.py`: add `"pipeline/zstack.py"` to the upload list beside the other `pipeline/`
  modules (140–149), so the remote worker can import it (CLAUDE.md §4's manifest contract).

**Tests.** New `tests/test_zstack_reader.py`, pure, fixtures written in the test (each plane different):

- `test_plane_number_and_index_round_trip`; `test_zspec_refuses_contradictions[case]`;
  `test_planes_honours_range_and_stride` (range `2:8`, every 2 → `[2, 4, 6, 8]`);
  `test_a_range_past_the_stack_is_refused_not_clipped` (asserts the message with plane numbers).
- `test_write_stack_writes_one_page_per_plane[depth]` for 2, 3, 4, 5: `len(TiffFile.pages) == depth` and series
  axes `ZYX`. Depth 3 and 4 are the cases tifffile writes as RGB without `photometric`.
- `test_page_count_reads_no_pixels`: monkeypatch `TiffPage.asarray` to raise; `page_count` still answers.
- `test_read_plane_reads_that_plane` and `test_read_stack_round_trips`.
- `test_a_planar_rgb_page_is_not_a_stack` and `test_a_contradictory_file_is_refused_with_the_sentence`.
- `test_a_hyperstack_is_refused`.
- `test_max_and_mean_stream_equal_the_array_answer`: the streamed result equals the ndarray result exactly, and
  `max` keeps uint16.
- `test_best_focus_prefers_sharp_over_bright`: plane 0 sharp at low gain, plane 1 the same image Gaussian-blurred
  (sigma 3) and scaled ×4 — the brightest and highest-variance plane is the blurred one; the answer is 0. A raw
  Tenengrad, a Laplacian variance (`_sharpest_plane`) or a max-intensity rule picks plane 1.
- `test_best_focus_honours_the_planes_given`: the sharpest plane outside `planes` is never returned.
- `test_the_module_is_in_the_remote_manifest`.

**Wrong implementation.** `write_stack` without `photometric`: the depth-3 test fails. `ZSpec.planes` clipping:
the past-the-stack test fails. `best_focus_index` as gradient energy without the variance: the sharp-over-bright
test fails. `read_stack` returning `(H, W, 3)` colour as a 3-plane stack: the planar-RGB test fails.

**Break it.** Remove `photometric='minisblack'` from `write_stack`.
`test_write_stack_writes_one_page_per_plane[3]` must fail with `AssertionError: assert 1 == 3`.

**Run.** `scripts/test.sh tests/test_zstack_reader.py tests/test_zstack_decode_rule.py tests/test_remote_manifest.py tests/test_pipeline_io.py`;
`tests/test_architecture_contracts.py::test_pipeline_is_self_sufficient` (in the guard family) checks the new
module imports nothing above it; `python scripts/lane_needed.py remote` and run what it names (the manifest);
`ruff check .`.

**Docs.** ARCHITECTURE.md: the module tree (~1956/1995) gains `pipeline/zstack.py` with one line; a section in
the pipeline chapter stating the rule, the refusals with their sentences, the writer's `photometric` and why,
the best-focus measure with the reason it is valid between planes and not between fields, and the M1 result
that chose `MEMBER_COMPRESSION`. README: none until a control uses it; say so in the PR.

**Review.** Every name matches §10.1 character for character. No scipy at module scope (the remote worker's
import cost and the `pipeline` import-time budget). `read_plane` decodes one page, not the series (check with
the monkeypatch test's pattern). The refusal sentences are the §6.3 ones verbatim.

**Files.** `pipeline/zstack.py`, `pipeline/io.py`, `services/remote_manifest.py`, `tests/test_zstack_reader.py`,
`_Docs/Markdowns/ARCHITECTURE.md`.

#### S2 — The filename schema gains a `z` field

**Depends on:** H3 (the guesser's claimed slot becomes the `z` field here). Lands before S3 and I7.

**Reproduce first.** `util/schema.py:30` has
`SCHEMA_FIELDS = ("experiment", "channel", "well", "fov", "timepoint", "ignore")`; `parse_schema` maps an
unknown field to `ignore` (§3.2 d), so `experiment:well:fov:channel:z` parses today with the last slot
silently ignored. `widgets/schema_picker.py:47` pairs `FIELD_LABELS` with `SCHEMA_FIELDS` positionally under
`strict=True` zips (50–51), so adding a field without a label fails at import — which is the guard working.
`POSITIONS = len(DEFAULT_SCHEMA.split(":"))` (57) is 5: a sixth slot can be typed into the string edit and is
kept, but has no dropdown. `pipeline/cli_args.py:172–181` builds `--filename_schema`'s help from
`SCHEMA_FIELDS` (176), so the field list in the help follows automatically; its prose sentence about what each
field means does not. `domain/image_identity.py::PipelineSchema` (264) has `well_idx`, `channel_idx`,
`fov_idx`, `tp_idx` (290). `pipeline/pipeline_info_schema.py::schema_index_block` (12–19) writes four
`*_index` entries for every run. `process_microscopy.py::parse_filename` (400–477) skips `ignore` (460) and
writes every other field into the result with `result[field] = token` (475), and that dict becomes the CSV row.

Two items of the tracker's row are wrong against the code and its own later rows, recorded at the end:

- **`TEXT_COLUMNS`** (`domain/text_columns.py:44`) lists the CSV's text columns. A `z` field never reaches the
  CSV under this design: the plane column is L2a's numeric `z_plane`, which L2a says is "outside
  `TIMEPOINT_COLUMN_NAMES` and `TEXT_COLUMNS`". Adding `z` there types a column no CSV has. Not changed.
- **`parse_filename`'s defaults.** Adding `"z": ""` to the defaults (or letting the `else` branch at 475 write
  it) adds a `z` column to every per-cell CSV whose schema names `z`, and if added to the defaults, to every
  CSV of every run. That breaks T4's byte-for-byte oracle and every downstream reader of the column set.
  `parse_filename` must *skip* `z` as it skips `ignore`.

**Change.**

- `util/schema.py`: `SCHEMA_FIELDS = ("experiment", "channel", "well", "fov", "timepoint", "z", "ignore")`.
  `validate_schema` (59): `z` may appear at most once — `'"z" may appear at most once in the schema (found
  2).'` — added as a check beside the required-field loop, applied for every `required` tuple.
- `widgets/schema_picker.py`: `FIELD_LABELS` gains `"Z plane"` before `"— ignore —"`. `POSITIONS` stays 5 (the
  default schema's length); a sixth slot for `z` is typed into the string edit, as today for any sixth field.
  Widening the picker is I7's or P5's call, not this row's — noted in the README text.
- `pipeline/cli_args.py` (172–181): the help gains one sentence: `"z" marks a slot that numbers Z-planes of
  one image; the run refuses such files (Datasets → Zip loose folder stacks them).` (the refusal is S3's).
- `domain/image_identity.py::PipelineSchema`: `z_idx` property beside `tp_idx` (290), from `z_index` in
  `pipeline_info`, `-1` → `None`, same pattern.
- `pipeline/pipeline_info_schema.py::schema_index_block`: writes `z_index` **only when the schema names `z`**,
  so every existing run's sidecar is unchanged (several tests read its key set).
- `process_microscopy.py::parse_filename`: line 460 becomes `if field in ("ignore", "z"):` — no new lines.
- `util/schema_infer.py`: H3's claimed slot is labelled `z` in `fields` instead of `ignore`; `summary` keeps H3's
  sentence. `InferredSchema.fields`' comment ("SCHEMA_FIELDS vocab", 69) stays true.

**Tests.** New `tests/test_zstack_schema_field.py`, pure:

- `test_z_parses_as_a_field`: `parse_schema("experiment:well:fov:channel:z")[-1] == "z"` (today `"ignore"`).
- `test_two_z_slots_are_refused` (the message exact); `test_one_z_slot_is_valid`.
- `test_every_field_has_a_picker_label`: `FIELD_TO_LABEL["z"] == "Z plane"`.
- `test_parse_filename_writes_no_z_column`: a schema with `z` and a filename with `z03`; the result has no `z`
  key and every other key equals the result for the same schema with `ignore` in that slot. A default-dict
  implementation adds the key; an `else` branch implementation adds the token.
- `test_a_schema_without_z_writes_the_same_index_block`: `schema_index_block(DEFAULT_SCHEMA)` equals the
  four-key dict exactly; with `z` it gains `z_index` at the right position.
- `test_pipeline_schema_reads_z_idx`, including `-1` and absent → `None`.
- `test_the_guesser_labels_the_z_slot`: H3's 3-channel × 2-plane case gives `fields[z_slot] == "z"`.
- `test_the_cli_help_names_z`.

**Wrong implementation.** Following the tracker literally — `z` in `parse_filename`'s defaults and in
`TEXT_COLUMNS`: `test_parse_filename_writes_no_z_column` fails. Writing `z_index: -1` always: the index-block
test fails.

**Break it.** Change line 460 back to `if field == "ignore":`. `test_parse_filename_writes_no_z_column` must fail
with `AssertionError` showing the extra `'z': 'z03'` key.

**Run.** `scripts/test.sh tests/test_zstack_schema_field.py tests/test_zstack_schema_guess.py tests/test_schema_picker.py tests/test_schema_infer.py tests/test_schema_and_gating_domains.py tests/test_analyze_schema_detect.py`,
`python scripts/lane_needed.py fast` and the files it names (`SCHEMA_FIELDS` is imported by `analyze/form.py`
and `pipeline/cli_args.py`), the guard family (`test_monolith_budgets` for `process_microscopy.py`: net 0 lines),
`ruff check .`. `scripts/test.sh --ui` for the schema picker (its widget tests are UI-lane).

**Docs.** README_WellViewer.md, Filename schema (~1138 and ~12855): the `z` field, what it is for, that a run
refuses per-plane files and where to stack them, and that a sixth position is typed. ARCHITECTURE.md: the
schema paragraph and the `pipeline_info_schema` row (~17785, `z_index` only when named).

**Review.** `util/` is rsynced: no import added. The CSV column set of a run is unchanged for every schema
(the one hard invariant here). `validate_schema`'s required-field messages are unchanged.

**Files.** `util/schema.py`, `util/schema_infer.py`, `widgets/schema_picker.py`, `pipeline/cli_args.py`,
`domain/image_identity.py`, `pipeline/pipeline_info_schema.py`, `process_microscopy.py`,
`tests/test_zstack_schema_field.py`, `_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

#### S3 — An archive of per-plane files is refused, by the pipeline and by Analyze's planner

**Depends on:** S2 (the `z` field) and H3 (`_Z_RE`, to see a Z slot the schema did not name). I7 should land
before or with S3: the refusal names Zip Loose Folder as the remedy, and until I7 Zip Loose Folder does not
stack planes (contradiction recorded at the end).

**Reproduce first.** §3.2 f: with per-plane members (`exp_C01_F001_GFP_z00.tif` … `z10`), the grouping in
`process_microscopy.py::find_image_groups_in_zip` (1363) keys a group by (fov, timepoint) and channel by the
channel slot, so the eleven members collide and one is kept per channel, silently; completeness and Validate
read the well as complete. Check by building such a zip and calling `find_image_groups_in_zip` with schema
`experiment:well:fov:channel:ignore`: one group, one member per channel, ten members dropped, nothing logged.

**Change.**

- `pipeline/input_layout.py`: new
  `planes_as_members(names: list[str], schema: list[str], sep: str) -> dict[tuple[str, str, str], list[str]]`
  — pure, over a namelist (no zip opened here). It groups image members by (channel, fov, timepoint) as the
  pipeline does and returns the keys with more than one member **whose members differ in the schema's `z`
  slot, or in a slot whose values all match H3's `_Z_RE`**. Other collisions (members that differ only in an
  `ignore` slot holding, say, a date) are today's first-wins behaviour and are not this row's: refusing them
  would stop plates that run today. The tracker's wording ("several members for one (channel, field,
  timepoint)") is wider; recorded at the end for the orchestrator.
- `refuse_non_zip_input(input_dir, well_zips, *, schema=None, sep="_")` (291): when `schema` is given, reads
  each well zip's namelist (central directory only) and raises `SystemExit` with, for the first three wells
  found and a count of the rest:
  `Well C01 holds one file per Z-plane (11 files for GFP, field F001). The pipeline reads one multi-page image
  per channel and field. Stack them with Datasets → Zip loose folder, then run on its output.`
  The call in `process_microscopy.py::main` (2825) becomes
  `refuse_non_zip_input(input_dir, well_zips, schema=schema, sep=sep)`: the same line, so the file's line
  count is unchanged (it is at 3004 of 3005, and H2 spends the last line). No new line in `main`.
- `services/input_resolution_service.py`: a new action constant `PLANES_AS_FILES = "planes_as_files"` beside
  the others (66–89), with its message constant. `plan_input_layout(raw, *, schema: str | None = None,
  sep: str = "_")` (266): after a `GROUPED` verdict, when `schema` is given, runs `planes_as_members` over each
  well zip's namelist and returns `PLANES_AS_FILES` with the same sentence. Without `schema` (its callers at
  412 and 511 inside the service, `analyze/run_spec.py:576`, `analyze/suspend.py:626`), behaviour is
  unchanged.
- `analyze/domain/input.py:290`: the readout's call passes the form's `filename_schema` and `filename_sep`
  (`analyze/form_state.py:67–69`), so the verdict shows under the input field before Run. `run_spec.py:576`
  passes them too, so Run refuses with the same plan the readout showed (the module comment at 60–64 is the
  rule: one planner, two consumers).
- `services/remote_staging.py::_plan_staging`: a well whose namelist `planes_as_members` flags is refused with
  the same sentence before upload (a remote run would otherwise upload eleven times the data and then refuse).

**Tests.** New `tests/test_zstack_stacked_planes_refused.py`:

- `test_planes_as_members_finds_a_z_slot_the_schema_names` and `…_a_z_slot_the_schema_ignores` (schema
  `…:ignore` over `z00…z10`).
- `test_a_date_slot_collision_is_not_refused`: members differing only in an `ignore` slot `20240101` /
  `20240102` are not flagged (today's behaviour kept).
- `test_a_2d_plate_is_not_refused`.
- `test_the_pipeline_refuses_with_the_sentence`: `run_main` on a plate with one per-plane well and one 2-D well
  exits with `SystemExit` whose text is the sentence, naming C01, before any group loads (patch the loader to
  raise if called).
- `test_the_planner_shows_the_same_verdict`: `plan_input_layout(raw, schema=…)` returns `PLANES_AS_FILES`; the
  same folder without `schema` returns `GROUPED`.
- `test_staging_refuses_before_upload`: `_plan_staging` with the per-plane well raises (or lists it) with the
  sentence, and `offline_transport` records no upload. This test is remote-lane: it joins `REMOTE_FILES`, or
  the staging case moves to `tests/test_zstack_remote_channel_slot.py` (H6's remote file) — the implementer
  picks one and says which.

**Wrong implementation.** Refusing every (channel, fov, timepoint) collision: the date-slot test fails. Checking
only the schema's `z` slot: the schema-ignores test fails. Opening each member to count pages: the "before any
group loads" test does not catch it, but the review does (namelist only).

**Break it.** Make `planes_as_members` return `{}`. `test_the_pipeline_refuses_with_the_sentence` must fail with
`Failed: DID NOT RAISE <class 'SystemExit'>`.

**Run.** `scripts/test.sh tests/test_zstack_stacked_planes_refused.py tests/test_input_layout_plan.py tests/test_monolith_budgets.py`
plus the Analyze input-readout tests `scripts/lane_needed.py fast` names, `scripts/test.sh --remote`, the guard
family, `ruff check .`.

**Docs.** README_WellViewer.md: the Analyze input readout's new verdict and the run refusal, beside Zip Loose
Folder (~11439). ARCHITECTURE.md: the input layout section (~4300 / ~9762 / ~26609) gains the verdict, and the
`input_resolution_service` paragraph names the schema parameter.

**Review.** Namelist only, no member decode. The planner and the pipeline call one predicate. The sentence is
identical in all three places (one constant in `pipeline/input_layout.py`, imported by the service and the
staging module — `services/` importing `pipeline/` is the existing direction).

**Files.** `pipeline/input_layout.py`, `process_microscopy.py`, `services/input_resolution_service.py`,
`analyze/domain/input.py`, `analyze/run_spec.py`, `services/remote_staging.py`,
`tests/test_zstack_stacked_planes_refused.py`, `tests/_lanes.py`, `_Docs/Markdowns/ARCHITECTURE.md`,
`_Docs/Markdowns/README_WellViewer.md`.

#### S4 — The acquisition record carries the Z step and the plane count

**Depends on:** M5 (whether the public files carry a usable Z step, and whether depth is ragged, decides what
"agreed" means below and which source field each reader trusts). Independent of S1.

**Reproduce first.** `util/acquisition_record.py::new_timepoint` (55–65) holds `pixel_size_um: {x, y}` and no
Z; `validate_record` (168) and `_timepoints` (95) validate only what is there; `_CALIBRATION_KEYS` (372) and
`merge_plate_records` (375) merge calibration per timepoint. The three readers each read the X/Y calibration
and drop Z:

- CZI: `pipeline/czi_read.py::_pixel_size_um` (470) collects `Scaling/Items/Distance` for `X` and `Y` only
  (metres, per libCZI); the `Id="Z"` Distance in the same element is skipped. `CziLayout.size_z` exists (1146).
  The CZI record is assembled in `pipeline/czi_acquisition.py::_assemble` (~340–356), not through
  `converter_record.build_record` — so the tracker's file list for S4 misses `czi_acquisition.py`.
- ND2: `pipeline/nd2_read.py::read_stage_calibration` (416) returns `axesCalibration[:2]` when both are flagged
  calibrated; `axesCalibration[2]` (Z) is dropped. `Nd2Layout.size_z` exists (104). The record goes through
  `nd2_explode.py:402` → `TileSource(stage, pixel, size)` → `converter_record.build_record` (67).
- OME: `pipeline/ome_acquisition.py::_image_calibration` (43–56) reads `PhysicalSizeX/Y` and `SizeX/Y`, not
  `PhysicalSizeZ` or `SizeZ`; it builds `TileSource` at 97 and `UNKNOWN` at 101. The layout's `size_z` exists
  (`ome` layout, 116).

`pipeline/scan_cache.py` caches the CZI layout with `PARSER_VERSION = 2` (62) and `FORMAT_VERSION = 2` (67);
`tests/test_the_scan_is_remembered_on_disk.py:546` pins `(2, "b4b45fb062a5496f")` over a digest whose material
includes `czi_read._pixel_size_um`, `CziLayout` and `_PlateMetadata` (529–540). Changing any of them fails that
test until `PARSER_VERSION` is bumped and the digest replaced — which is the test doing its job, and must be
done in this row (the tracker names `PARSER_VERSION` but not the test file).

**Change.**

- `util/acquisition_record.py`: `new_timepoint` gains `"z_step_um": None` and `"z_planes": None`. Validation:
  each is `None` or a finite positive number (`z_planes` an `int ≥ 1`). `FORMAT_VERSION` stays 1: the keys are
  optional and a record without them is valid, so every record on disk still validates. `z_import` and
  `z_plane_indices_kept` (§10.1) are I10b's and I11a's, not this row's. `_CALIBRATION_KEYS` (372) is not
  changed here: whether two plates with different Z steps can merge is I12b's decision, and adding the keys to
  the merge without it would make a merge refuse plates it accepts today.
- `pipeline/converter_record.py`: `TileSource` gains `z_step_um: float | None = None` and
  `z_planes: int | None = None` (defaulted, so the existing three-argument constructions at
  `ome_acquisition.py:97, 101` and `nd2_explode.py:402` still work). `build_record` agrees them per timepoint
  with `_agreed` exactly as it does `pixel_size_um` (81–84): a value every tile states, `None` when any is
  unknown or two disagree. Ragged depth across tiles is therefore `z_planes: None` — the record never states a
  depth one tile does not have (§7: not computed is not zero). M5 says whether that is ever hit on real data.
- `pipeline/czi_read.py`: `_pixel_size_um` reads the `Z` Distance too and returns it under `"z"` (metres → µm);
  `_PlateMetadata` and `CziLayout` gain `z_step_um`. A Z step stated on a file with `size_z == 1` is kept as
  read (the record's `z_planes` says 1).
- `pipeline/czi_acquisition.py::_assemble`: writes `z_step_um` and `z_planes` (from `size_z`) into each
  timepoint.
- `pipeline/nd2_read.py::read_stage_calibration`: returns the Z calibration as a third item,
  `axesCalibration[2]` when the file flags it calibrated, else the Z-stack loop's step
  (`ZStackLoop.parameters.stepUm`) when present, else `None`; the uncalibrated `1.0` placeholder is never
  recorded (the same rule as X/Y, 422–424). Its callers in `nd2_explode.py` unpack three values and pass
  `z_step_um` and `size_z` into `TileSource`.
- `pipeline/ome_acquisition.py::_image_calibration`: also returns `PhysicalSizeZ` (through `_um` with its
  unit) and `SizeZ`; `TileSource` at 97 is built with them.
- `pipeline/scan_cache.py`: `PARSER_VERSION = 3`; `FORMAT_VERSION = 3` if the cached body serialises the
  layout's fields by name (read `scan_cache.py:379` — if it does, an old body would load without the key);
  the pinned pair in `tests/test_the_scan_is_remembered_on_disk.py:546` becomes `(3, "<new digest>")` with the
  digest the failing test prints.

**Tests.** New `tests/test_zstack_acquisition_record.py`:

- `test_a_timepoint_has_z_keys_defaulting_to_none` and `test_a_record_without_z_keys_still_validates` (an
  old record from `tests/test_acquisition_record.py`'s fixtures).
- `test_invalid_z_values_are_refused[case]`: `0`, `-1`, `nan`, `"0.5"`, `z_planes=0`.
- `test_build_record_agrees_z_like_pixel_size`: three tiles at 0.5 µm → 0.5; one at 0.6 → `None`; one unknown
  → `None`. Depth 11, 11, 9 → `None`.
- `test_czi_reads_the_z_distance`: an XML `Scaling` with X, Y = 1.6e-7 and Z = 5e-7 → `z_step_um == 0.5`; with
  no Z item → `None`. Built from a hand-written XML string in the style of `tests/test_czi_read.py`.
- `test_nd2_uses_the_z_calibration_only_when_flagged` with the stub handle pattern of `tests/test_nd2_read.py`
  (or `_nd2_fixture.py`): calibrated 0.3 → 0.3; uncalibrated 1.0 with a ZStackLoop step 0.5 → 0.5; neither →
  `None`.
- `test_ome_reads_physical_size_z_with_its_unit`: `PhysicalSizeZ="500" PhysicalSizeZUnit="nm"` → 0.5.
- `test_the_written_record_carries_z` for each converter's record path.

**Wrong implementation.** Taking the first tile's depth: the ragged test fails. Recording ND2's `1.0`
placeholder: the uncalibrated test fails. Reading the CZI Z Distance as µm (no metres conversion): 5e-7 is not
0.5. Adding the keys to `_CALIBRATION_KEYS`: `tests/test_acquisition_record.py`'s merge tests change result.

**Break it.** In `_pixel_size_um`, drop `"z"` from the readings dict. `test_czi_reads_the_z_distance` must fail
with `AssertionError: assert None == 0.5`.

**Run.** `scripts/test.sh tests/test_zstack_acquisition_record.py tests/test_acquisition_record.py tests/test_converter_acquisition_record.py tests/test_czi_acquisition_record.py tests/test_czi_read.py tests/test_nd2_read.py tests/test_nd2_explode.py tests/test_the_scan_is_remembered_on_disk.py`
plus the OME acquisition tests `scripts/lane_needed.py fast` names; the guard family; `ruff check .`.

**Docs.** ARCHITECTURE.md, the `acquisition.json` section (~10959): the two keys, their source per format, the
agreement rule, and that ragged depth reads `null`. README: the Datasets import readouts are I-rows'; say in the
PR that no user-visible text changes here.

**Review.** Units: CZI metres, OME with its unit attribute, ND2 µm. The placeholder rule. The scan-cache bump
is a real bump (the cached layout changes), not a digest-only update, and the commit says so.

**Files.** `util/acquisition_record.py`, `pipeline/converter_record.py`, `pipeline/czi_read.py`,
`pipeline/czi_acquisition.py`, `pipeline/nd2_read.py`, `pipeline/nd2_explode.py`, `pipeline/ome_acquisition.py`,
`pipeline/scan_cache.py`, `tests/test_the_scan_is_remembered_on_disk.py`, `tests/test_zstack_acquisition_record.py`,
`_Docs/Markdowns/ARCHITECTURE.md`.

#### S5 — Scratch and output estimates count planes correctly for a stack input

**Depends on:** S1 (`zstack.page_count`).

**Reproduce first.** `pipeline/capacity.py::sample_image_bytes` (76) takes the largest member's uncompressed
`file_size` from the central directory. For an 11-plane stack that is eleven planes. `estimate_group_scratch_bytes`
(173) charges `sample × n_channels` for inputs (right: the whole member is staged) and
`sample × _INTERMEDIATE_WIDENING × _INTERMEDIATES_PER_GROUP` for intermediates (wrong by ×11: tophat, labels
and corrected images are one plane each under every reduction). `estimate_well_output_bytes` (181) has the
same ×11, and `_scratch_needs` (218) multiplies it out per well and per run. So a stack plate is
over-estimated about tenfold on the intermediate half, and `preflight_scratch_for_run` (357) can refuse a run
that fits ("not room for a single well"). The group count comes from the run's own enumeration (`count_groups`),
which with stacks as members is unchanged; the tracker's "the run's group count is unchanged" is a property to
pin, not a change. No `process_microscopy.py` edit is needed: the handling is not passed to the preflight until
P1 exists, and the tracker's file list naming `process_microscopy.py` is recorded at the end.

**Change.** In `pipeline/capacity.py`:

- `sample_image_planes(input_dir, image_exts) -> int`: the page count of the same member
  `sample_image_bytes` chose (factor the member choice into one private `_largest_member(...)` both use, so
  they cannot pick different members), through `zstack.page_count`, reading the zip member's header and IFDs
  only; 1 for a loose 2-D image, a non-TIFF, or on any read error (logged at debug, never raised: the preflight
  is best-effort).
- `estimate_group_scratch_bytes(sample_image_bytes, n_channels, *, planes=1, keeps_planes=False)`: inputs stay
  `sample × n_channels`; intermediates are sized from `sample // planes` unless `keeps_planes` (a volume run,
  whose intermediates are whole volumes). `estimate_well_output_bytes` gains the same two keywords.
- `_scratch_needs` and `preflight_scratch_for_run` take `planes` (computed once in the preflight from
  `sample_image_planes`) and `z_handling: str | None = None`; `keeps_planes = z_handling in zstack.EVERY_PLANE`.
  P1 passes `z_handling` later; until then every run is a reduction (page 0).
- The log line that reports the estimate names the planes when `planes > 1`: `Sized from an 11-plane stack
  (one plane per intermediate).`

**Tests.** New `tests/test_zstack_capacity.py`, pure, with zips written in the test:

- `test_a_stack_is_sized_per_plane_for_intermediates`: an 11-plane member of P bytes per plane; the group
  estimate is `11P × channels + P × widening × intermediates`. Today's code gives `11P × widening × …`.
- `test_a_volume_run_keeps_whole_volumes`: with `z_handling="volume"` the intermediates are `11P × …`.
- `test_a_2d_plate_is_estimated_exactly_as_today`: equality with the base formula for planes = 1.
- `test_planes_come_from_the_member_the_bytes_came_from`: the archive holds a small 20-page thumbnail stack and
  a large 3-page stack; planes is 3. An implementation that takes the most pages, or the first member, gives 20.
- `test_an_unreadable_member_counts_one_plane`.
- `test_the_group_count_is_unchanged`: `count_groups` on a stack plate equals the 2-D plate's.

**Wrong implementation.** Dividing the whole estimate by planes (inputs too): the stack test fails on the input
half. Taking the page count from a different member: the thumbnail test fails.

**Break it.** Make `sample_image_planes` return 1. `test_a_stack_is_sized_per_plane_for_intermediates` must fail
with `AssertionError` showing the eleven-fold intermediate figure.

**Run.** `scripts/test.sh tests/test_zstack_capacity.py tests/test_capacity.py tests/test_node_local_scratch.py tests/test_two_runs_share_one_scratch.py tests/test_remote_scratch_dir.py`,
`scripts/lane_needed.py remote` (capacity runs on the host too), the guard family, `ruff check .`.

**Docs.** ARCHITECTURE.md §6.2 (`sample_image_bytes`, ~17253): the planes rule and the volume exception.

**Review.** The member choice is shared, not duplicated. `capacity` keeps no Qt and no heavy import at module
scope (`zstack` is numpy and tifffile only). Reading IFDs from a stored zip member reads forward through it
(Python 3.11's `ZipExtFile.seek`): for one member this is acceptable; check it is called once per preflight,
not per well.

**Files.** `pipeline/capacity.py`, `tests/test_zstack_capacity.py`, `_Docs/Markdowns/ARCHITECTURE.md`.


### 10.5 Section I

Specifications for every open row of section I: the three converters (I1–I6, I10a–I10d), Zip Loose Folder (I7),
and the Datasets tools Subset, Concatenate, Merge Plates and Validate (I8, I11a–I11c, I12a, I12b, I13a). Row I9
is `done` (it is §3.6.4, the inventory these rows come from) and has no specification.

Written against `3ea9067` on `claude/kind-hypatia-zqnzam`. Line numbers are as printed at that commit and will
move; find each symbol by name. Every claim about the code below was read at that commit, not taken from §3.

**Assumptions every row in this section makes about rows outside it.** These are the seams to other sections'
specifications; if those specifications decide differently, the orchestrator corrects these before the row starts.

- **S1** provides `pipeline/zstack.py` with §10.1's API. Section I needs two things §10.1 does not rule, both
  listed at the end: `write_stack(..., plane_indices=None)` (the original indices of the planes a stack holds,
  written into its TIFF metadata) and `read_plane_indices(source) -> list[int] | None`. I11a adds them if S1 does not.
- **S4** puts `z_step_um` and `z_planes` in **each timepoint's metadata** of `in/acquisition.json`, beside
  `pixel_size_um` (`util/acquisition_record.py::new_timepoint`, line 55), not at the record's top level. Section I
  adds `z_import`, `z_plane_indices_kept` and `z_step_reason` there too (I5, I10b). The reason this placement
  matters to section I: `concatenate_records` (line 423) keeps each timepoint's metadata and drops the top level,
  and `merge_plate_records` (line 375) compares timepoint metadata key by key; per-timepoint keys make "the merged
  record carries both Z records" (I12a) true by construction and make Merge Plates' comparison see the Z step (I12b).
  `validate_record` refuses top-level calibration keys (line 187), which is a second reason.
- **P3** writes the `z` block of §10.1 into `pipeline_info.json`; I8, I11b and I13a read it, and read its absence as
  `{"handling": None}` exactly as `read_pipeline_info` will.

**Meanings section I fixes, so the rows agree with one another** (each also listed at the end, since §10.1 does not
rule them):

- `z_planes` in the acquisition record is the depth **the acquisition had** for that timepoint (the deepest channel's),
  never the number stored after a stride or a cut; `z_plane_indices_kept` lists the original indices stored, `null`
  meaning all of them. So nothing renumbers (§2), and "9 of 11" is always computable.
- `z_step_um` is the spacing **between adjacent stored planes**: the acquisition's step times the stride after an
  import stride, `null` with `z_step_reason` set when a pick leaves the spacing uneven. A consumer that needs
  anisotropy (Whole volume) can then use the number as it stands.
- A **unit of conversion progress is an image**: one written member, a stack counting once (§6.11, *Conversion
  progress*; §6.13 `1,240 of 5,280 images`). §7's I1 text says "reports progress per plane"; this section follows §6,
  which is the later decision, and records the disagreement at the end.


**Shorthand used in every Run block.** "The guard family" means, as one command and always as a set (§2 of
CLAUDE.md, §10.0):

```bash
ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_optional_returns_declared.py tests/test_no_unbound_names.py \
  tests/test_no_silent_except.py tests/test_safe_helpers_used_right.py tests/test_architecture_contracts.py \
  tests/test_layering.py tests/test_guardrails.py tests/test_complexity_ratchet.py tests/test_monolith_budgets.py \
  tests/test_stale_app_attrs.py tests/test_doc_version_sync.py tests/test_ctx_app_burndown.py
```

`ruff check .` runs with it every time. `scripts/test.sh --ui` is added wherever a row touches a widget.

**One design choice shared by I1, I2–I4, I6 and I10b: how the Z choice enters the resume signature.** The tracker
says "omitted when empty, so older markers still match". Read against the code, "empty" is not enough:
`convert_marker.OMITTED_WHEN_EMPTY` (`datasets/core/convert_marker.py:50`) drops a value only when it is falsy
(line 72), and the Z choice is never falsy. What an old marker means is fixed: every marker written before this work
describes a run that **max-projected** any stack. So:

- `ConversionParams.z_import: str | None = None` in all three tools. `None` means "the source has one plane, or no
  one was asked" (the form sets the field only when the scan found more than one plane, which is when §6.13's Z rows
  are visible). `"kept"` and `"max_projection"` are the two answers.
- `explode_common.resolve_z_import(z_import, size_z) -> str`: `None` with `size_z > 1` resolves to `"kept"` (§8 Q3,
  Keep all planes is the default); `None` with `size_z <= 1` resolves to `"kept"` too, which writes the same bytes
  as a projection of one plane. Each tool's `apply.convert` calls it after reading the layout and **before** writing
  the run marker, so the marker of a stacked source always carries the key.
- `OMITTED_WHEN_EMPTY` becomes `OMITTED_AT: dict[str, tuple]`, the values a key is left out at because an older
  marker meant exactly that: `{"timepoint_subset": ((),), "z_import": (None, "max_projection")}`. I10b adds
  `"z_plane_stride": (1,)` and `"z_plane_indices": ((),)`.

The consequence, case by case: an old marker (no `z_import`) matches a new run that projects (same bytes) and a run
of a 2-D source (`None`, same bytes); it does **not** match a new run that keeps stacks, which writes different
archives under the same filenames. That last case is what the tests must hold.

#### I1 — Shared explode code: a stack member, its plane count, and the Z choice in the resume signature

**Reproduce first.**
- `pipeline/explode_common.py:317` `encode_tiff(plane)` encodes one 2-D plane; there is no way to write a stack
  member. `ExplodeResult` (`explode_common.py:65–85`) has `wells`, `channels`, `timepoints`, `fovs_per_well`,
  `images_written`, `wells_resumed`, `images_missing` and nothing about Z.
- `datasets/core/convert_marker.py:50` `OMITTED_WHEN_EMPTY = frozenset({"timepoint_subset"})`; `mapping_signature`
  (line 53) drops only falsy values of those names (line 72). `_MAPPING_FIELDS` in
  `datasets/nd2_import/nd2_import_compute.py:50`, `datasets/czi_import/czi_import_compute.py:63` and
  `datasets/ome_import/ome_import_compute.py:647` contain no Z field.
- To see the hazard on today's tree: write a run marker with `nd2_import_compute.write_run_marker`, then call
  `resume_state` with the same params; it is resumable. After this row, the same marker against params with
  `z_import="kept"` on a stacked source must be `mismatched` once a well exists.
- **The tracker is wrong on one point.** It says the shared code "reports progress per plane". §6.11 and §6.13
  (`1,240 of 5,280 images`) make the unit an **image**, one written member, a stack counting once; and the visible
  counters already say images (`nd2_import/view.py:492` "{done:,} of {total:,} image(s)"; OME shows a percentage at
  `ome_import/view.py:760`). What says "plane" today is `publishing_total(planes_per_well)` (line 44), its callers'
  `planes_per_well` variables, and the logs' "planes/s" (`nd2_explode.py:379`, `czi_explode.py:587`,
  `ome_explode.py:1612`). This row keeps the unit as images and leaves the renaming to I10c.

**Change.**
- `pipeline/explode_common.py`:
  - `encode_stack(stack: np.ndarray, *, z_step_um: float | None = None, plane_indices: list[int] | None = None)
    -> bytes`: a 2-D array, or a 3-D array of one plane with no metadata, returns bytes **identical** to
    `encode_tiff` (so a projected or 2-D conversion's archives do not change by one byte); a 3-D array of more than
    one plane is written through `pipeline.zstack.write_stack(buffer, stack, z_step_um=z_step_um,
    plane_indices=plane_indices)` (S1; the `plane_indices` keyword is section I's, see the end list).
  - `resolve_z_import(z_import, size_z) -> str` as described above. `Z_IMPORT_CHOICES = ("kept", "max_projection")`.
  - `ExplodeResult` gains `z_planes: int = 1` (planes per stored member, the deepest channel's) and
    `z_planes_by_channel: dict[str, int] = field(default_factory=dict)` (filled only when channels differ; I3).
  - `publishing_total(planes_per_well)` keeps its name and meaning (images per well + 1) in this row; its docstring
    says "images". I10c renames the parameter.
- `datasets/core/convert_marker.py`: `OMITTED_AT` replaces `OMITTED_WHEN_EMPTY`; `mapping_signature` leaves a field
  out when `value in OMITTED_AT.get(name, ())` (tuple values compared after the list conversion: compare
  `tuple(value)` for tuple-typed fields). The docstring of `datasets/core/timepoint_picker.py:8`, which names
  `OMITTED_WHEN_EMPTY`, is updated in the same commit.
- The three `*_compute.py`: `ConversionParams.z_import: str | None = None` (ND2 `ConversionParams` at
  `nd2_import_compute.py:68`, CZI at `czi_import_compute.py:81`, OME at `ome_import_compute.py:68`), and
  `"z_import"` appended to each `_MAPPING_FIELDS`. `RawFields` is not touched here (I6).

**Tests.** `tests/test_zstack_explode_common.py`:
- `test_encode_stack_of_one_plane_is_byte_identical_to_encode_tiff` — a 2-D `uint16` array and the same array as
  `(1, Y, X)`, both equal to `encode_tiff`'s bytes.
- `test_encode_stack_writes_every_plane_in_order` — an 11-plane stack whose plane `k` is filled with `k * 100 + 7`;
  read back with `pipeline.zstack.read_stack`, plane `k` equals the original, and `page_count` is 11. Distinct
  values per plane are what make a reversed or deduplicated writer fail.
- `test_resolve_z_import` — `(None, 11) -> "kept"`, `(None, 1) -> "kept"`, `("max_projection", 11) ->
  "max_projection"`, and an unknown string raises `ValueError`.
- `test_an_old_marker_matches_a_projecting_run`, `test_an_old_marker_matches_a_two_d_run`,
  `test_a_kept_run_does_not_resume_a_projected_one` — for each of the three tools: write a marker dictionary the
  way the code at HEAD writes it (the signature built with `z_import` absent from `_MAPPING_FIELDS`, which the test
  reproduces by filtering the key out), put one `.zip` under `in/`, then call the tool's `resume_state` with params
  `z_import="max_projection"`, `None`, and `"kept"`. Expected: resumable, resumable, mismatched. The fixture must
  hold a well on disk, because a marker with no wells behind it is never mismatched (`convert_marker.py:257–263`).
- `test_the_omitted_values_are_the_legacy_ones` — `OMITTED_AT["z_import"] == (None, "max_projection")` asserted as
  a value, not as "contains".

**Wrong implementation.** Omitting `z_import` at the new **default** (`"kept"`) because "omitted at the default" is
how the timepoint pick works. An old projected marker then matches a kept run, the run resumes, and half the plate is
projected while the other half is kept, all under one set of filenames. A second wrong one: an `encode_stack` that
always goes through `write_stack`, which changes every 2-D archive's bytes (new metadata) and breaks the done-marker
top-up and Validate's size comparison of a re-converted plate.

**Break it.** In `datasets/core/convert_marker.py`, change `OMITTED_AT["z_import"]` to `(None, "kept")`.
`test_zstack_explode_common.py::test_a_kept_run_does_not_resume_a_projected_one` must fail with an
`AssertionError` whose message names the tool and says "an old (projected) marker resumed a kept run".

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_explode_common.py
tests/test_nd2_import_compute.py tests/test_czi_import_compute.py tests/test_ome_import_compute.py
tests/test_convert_a_timepoint_subset.py tests/test_nd2_explode.py`; the guard family.

**Docs.** ARCHITECTURE.md, the converters' shared section (line 10936): the resume signature's `OMITTED_AT` rule
and why the legacy value is "max_projection"; the module-tree line for `explode_common.py` (line 1933) adds
`encode_stack`. README: none in this row (no visible change).

**Review.** That `encode_stack` of a 2-D plane is byte-identical (the test, not a reading). That every tool's
`_MAPPING_FIELDS` gained the key, the CZI `_signature` (`czi_import_compute.py:539`) included. That `OMITTED_AT`
compares tuples correctly after the list conversion at `convert_marker.py:73`. That no visible string says "plane"
for a unit of progress.

**Files.** `pipeline/explode_common.py`, `datasets/core/convert_marker.py`, `datasets/core/timepoint_picker.py`
(docstring only), `datasets/nd2_import/nd2_import_compute.py`, `datasets/czi_import/czi_import_compute.py`,
`datasets/ome_import/ome_import_compute.py`, `tests/test_zstack_explode_common.py`,
`_Docs/Markdowns/ARCHITECTURE.md`. Lands after S1.

#### I2 — Convert ND2 keeps every plane

**Reproduce first.** `tests/_nd2_fixture.write_nd2(..., n_z=3)` (line 126) builds a stacked ND2. Converting it with
`explode_nd2` (`pipeline/nd2_explode.py:146`) writes 2-D members: the loop at `nd2_explode.py:323–343` calls
`reader.read_projection(position, t_index, channel)` (`pipeline/nd2_read.py:558`), which reduces the Z frames with
`np.maximum` (line 582–606), and `encode_tiff(plane)`. The run log says "N Z-plane(s) max-projected"
(`nd2_explode.py:252`). There is no parameter to keep the stack. A quick check: open a member of the resulting
archive with `tifffile.TiffFile` and count pages; it is 1.

**Change.**
- `pipeline/nd2_read.py`: `Nd2Reader.read_stack(position, t, channel) -> np.ndarray` of shape `(Z, Y, X)`, built by
  the same frame loop as `read_projection` (one `read_frame` per Z through `frame_index(position, t, z)`, line 611),
  each plane **copied** out of the memory map for the reason the comment at line 595–603 gives (a view into the map
  dies with the handle). `read_projection` is reimplemented as `zstack.reduce_stack(self.read_stack(...), "max")`
  only if S1's `reduce_stack` reduces without holding a second copy; otherwise it keeps its two-plane loop. Peak
  memory for a kept stack is one stack, which the docstring states.
- `pipeline/nd2_explode.py`: `explode_nd2(..., z_import: str = "kept")`. The write loop calls `read_stack` and
  `encode_stack(stack, z_step_um=...)` when `resolve_z_import(z_import, layout.size_z) == "kept"`, and
  `read_projection` + `encode_tiff` otherwise. The log line at 252 says "11 Z-planes, kept" or "11 Z-planes,
  max-projected" (I10c rewrites it into the kept-planes note). `ExplodeResult.z_planes = layout.size_z` when kept,
  `1` when projected. The progress unit stays one image per member (`planes_per_well` at line 279 is a count of
  images; I10c renames it).
- `datasets/nd2_import/apply.py`: passes `z_import=resolve_z_import(params.z_import, layout.size_z)` to
  `explode_nd2` (call at line 102–121) and writes that resolved value into the params it hands to
  `write_run_marker` and `write_done_marker`, so the marker records what was done.
- Every existing caller and test that relied on projection passes `z_import="max_projection"` explicitly; the
  tests that build `n_z > 1` fixtures are in `tests/test_nd2_explode.py` and `tests/test_nd2_import_compute.py`.

**Tests.** `tests/test_zstack_nd2_convert.py`, on a `write_nd2(n_z=5)` fixture whose plane `z` of every frame is
filled with `1000 * (z + 1) + channel`:
- `test_kept_members_hold_every_plane_in_source_order` — each member has 5 pages, page `z` equals the source plane
  `z` exactly. The per-plane fill is what rejects a writer that repeats the projection five times or reverses Z.
- `test_max_projection_writes_the_maximum` — with `z_import="max_projection"` the member is 2-D and equals the
  plane of value `5000 + channel`.
- `test_a_two_d_nd2_is_byte_identical_either_way` — an `n_z=1` source converted with both choices gives archives
  whose members are byte-identical.
- `test_kept_planes_survive_the_reader_closing` — read the stack, close the reader, then sum it (the segfault
  case at line 595 for the stacked path).
- `test_the_marker_records_the_resolved_choice` — `apply.convert` with `params.z_import=None` on a stacked source
  leaves a done marker holding `"z_import": "kept"`.

**Wrong implementation.** Writing `read_stack` with `frame[...]` views instead of copies: the archive is written
while the handle is open, so every pixel assertion passes, and the crash arrives only in a caller that keeps the
array past the `with`. `test_kept_planes_survive_the_reader_closing` is the guard. A second wrong one: keeping when
`z_import is None` but leaving `None` in the marker, so the marker of a kept run matches a legacy projected marker
(I1's rule).

**Break it.** In `Nd2Reader.read_stack`, change the loop to `range(1, size_z)` (drop the first plane).
`test_kept_members_hold_every_plane_in_source_order` must fail with "member … holds 4 planes, expected 5".

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_nd2_convert.py
tests/test_nd2_explode.py tests/test_nd2_import_compute.py tests/test_nd2_import_page.py`; the guard family.

**Docs.** ARCHITECTURE.md §6.2b (the ND2 converter, line 11781): the reader's two paths and the memory bound.
README: the ND2 converter section (the "maximum-intensity projected" sentence near line 10394) is rewritten in I6
together with the form; this row changes no visible text beyond the log line.

**Review.** That `read_stack` copies each plane. That the 2-D byte-identity test drives both choices. That
`apply.py` writes the resolved choice to both markers, not `None`. That no test still asserts a 2-D member from a
stacked fixture without saying `max_projection`.

**Files.** `pipeline/nd2_read.py`, `pipeline/nd2_explode.py`, `datasets/nd2_import/apply.py`,
`tests/test_zstack_nd2_convert.py`, `tests/test_nd2_explode.py`, `tests/test_nd2_import_compute.py`,
`_Docs/Markdowns/ARCHITECTURE.md`. Lands after I1. The tracker's file list omits `apply.py`; it is needed (end list).

#### I3 — Convert CZI keeps every plane; ragged depth per channel is recorded; `size_z` joins the set check when kept

**Reproduce first.**
- `explode_czi` (`pipeline/czi_explode.py:280`) calls `reader.read_projection(scene, tile, t, c)` at line 512;
  `CziReader.read_projection` (`pipeline/czi_read.py:1968`) reads the Z indices that coordinate has
  (`self._z_planes`, line 1825), stacks them and takes the maximum. The log (line 426), `CziLayout.describe`
  (line 1421) and `CziSet.describe` (`pipeline/czi_set.py:237`) all say "N Z-plane(s) max-projected".
- `size_z = max(start Z) + 1` (`czi_read.py:1484`); `total_images` and `missing_images` (line 1494–1496) are counted
  per `(S, M, T, C)` with Z collapsed, and the docstring at line 1175–1186 explains why: a 3-plane fluorescent
  channel beside a 1-plane brightfield is an ordinary acquisition. That stays true when kept; what changes is that
  a kept conversion then writes members of different depth per channel, and nothing records it.
- `czi_set._MUST_AGREE` (line 508) leaves Z out on purpose (comment at line 501–507: "it is projected away"). That
  reason holds only for a projected conversion.
- A `CziReadError` on read is a skipped image counted in `missing` (line 514–527).
- **The tracker's "`missing_images` is redefined for kept stacks" is half right against the code.** An image with
  **no** plane is still missing whichever way Z is handled; the count need not change. What a kept conversion adds
  is a second shortfall that projection hid: a coordinate holding fewer planes than its own channel holds elsewhere
  (`_z_planes[key]` shorter than the channel's depth, or with a gap). That is a **short stack**, and it is counted
  separately rather than folded into `missing_images`. Building a fixture to see it: `tests/_czi_fixture.write_czi`
  with a z per tile, one tile given planes 0, 1, 3 of a 4-deep channel.

**Change.**
- `pipeline/czi_read.py`:
  - `CziLayout` gains `z_planes_by_channel: dict[int, int]` (channel index → its deepest stack, `max Z + 1` over
    that channel's blocks) and `short_stacks: int` (coordinates whose Z set is not `range(depth of their channel)`),
    both filled where `missing_images` is (line 1494–1496). `missing_images` keeps its meaning, and its docstring
    says so in the kept case too.
  - `CziReader.read_stack(scene, tile, t, c) -> np.ndarray` `(Z, Y, X)` of the planes that coordinate has, in Z
    order, plus `CziReader.z_indices(scene, tile, t, c) -> list[int]` (the original indices). `read_projection`
    becomes the maximum of `read_stack`.
  - `describe` (line 1421) takes `z_import` and says "11 Z-planes, kept" or "11 Z-planes, max-projected"; per
    channel when they differ ("GFP 11 Z-planes, BF 1").
- `pipeline/czi_explode.py`: `explode_czi(..., z_import: str = "kept")`. When kept, each member is
  `encode_stack(reader.read_stack(...), plane_indices=reader.z_indices(...))` when the coordinate has more than one
  plane, and a plain 2-D `encode_tiff` when it has one (a single-plane coordinate is written 2-D whatever the plan,
  so a brightfield beside a stack is not a one-page stack with stack metadata). A short stack is written with the
  planes it has and its `plane_indices`, counted on `ExplodeResult` as `z_short: dict[str, int]` per well, and
  logged per coordinate (the wording of line 523–526: "  A03: field 2, 4 h, GFP holds 3 of 4 Z-planes — kept as
  is"). It is never padded. `ExplodeResult.z_planes = layout.size_z` and `z_planes_by_channel` holds channel names
  → depth when the depths differ.
- `pipeline/czi_set.py`: `_disagreement(first, first_path, other, other_path, *, z_import="kept")` adds
  `("size_z", "number of Z-planes")` to the comparison when `z_import == "kept"` and leaves it out when projected,
  with the comment at line 501–507 rewritten to say exactly that. `describe` (line 216) follows `CziLayout.describe`.
- `pipeline/czi_acquisition.py`: `_assemble` (line 317) is left to I5 (the record keys); this row only passes the
  per-coordinate depth through to the builder so I5 can write it. If I5 lands first, this row fills its fields.
- `datasets/czi_import/apply.py`: passes the resolved `z_import` to `explode_czi` and to both markers (as I2).

**Tests.** `tests/test_zstack_czi_convert.py`, on `write_czi` fixtures:
- `test_kept_members_hold_every_plane` — a 4-plane, 2-channel file, plane `z` filled `100 * (z + 1) + c`; each
  member has 4 pages equal to the source.
- `test_a_single_plane_channel_beside_a_stack_is_two_d` — GFP 4 planes, BF 1: the BF member has one page and is
  byte-identical to `encode_tiff` of its plane; the readout names both depths; `layout.missing_images == 0`.
- `test_a_short_stack_is_kept_and_counted_not_missing` — one coordinate with planes 0, 1, 3 of 4: its member has 3
  pages whose stored `plane_indices` read back `[0, 1, 3]`; `result.z_short == {"A01": 1}`; `missing_images` is
  unchanged. The gap at index 2 is what rejects a writer that records `range(3)`.
- `test_a_split_set_of_different_depth_is_refused_when_kept_and_joined_when_projected` — two single-scene files,
  depth 4 and 3: `kept` gives the `_disagreement` sentence naming "number of Z-planes"; `max_projection` gives `""`.
- `test_max_projection_is_unchanged` — `z_import="max_projection"` archives are byte-identical to today's (compare
  against the bytes `read_projection` + `encode_tiff` produce).

**Wrong implementation.** Padding a short stack with zero planes so every member has the same page count: every
depth assertion on a regular fixture passes, and a zero-filled plane is the silent substitution CLAUDE.md §7 forbids.
`test_a_short_stack_is_kept_and_counted_not_missing` rejects it through both the page count and the indices. A second
wrong one: adding `size_z` to `_MUST_AGREE` unconditionally, which refuses split sets that convert fine projected.

**Break it.** In `CziReader.read_stack`, iterate `range(len(depths))` instead of `depths`.
`test_a_short_stack_is_kept_and_counted_not_missing` must fail with "stored plane indices [0, 1, 2], expected
[0, 1, 3]".

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_czi_convert.py
tests/test_czi_explode.py tests/test_czi_import_compute.py tests/test_czi_timepoint_stride.py`; any `test_czi_set*`
file present; the guard family.

**Docs.** ARCHITECTURE.md §6.2a (the CZI converter, line 10955): kept stacks, per-channel depth, short stacks, and
the conditional Z agreement in a split set. README's CZI section is rewritten in I6.

**Review.** That no plane is padded or invented. That a one-plane coordinate stays 2-D. That `_disagreement` reads
the resolved choice, not `None`. That `missing_images`' docstring still matches its arithmetic.

**Files.** `pipeline/czi_read.py`, `pipeline/czi_explode.py`, `pipeline/czi_set.py`, `pipeline/czi_acquisition.py`
(pass-through only), `pipeline/explode_common.py` (`ExplodeResult.z_short`, shared with I4), `datasets/czi_import/apply.py`,
`tests/test_zstack_czi_convert.py`, `tests/test_czi_explode.py`, `_Docs/Markdowns/ARCHITECTURE.md`. Lands after I1.

#### I4 — Convert OME-TIFF keeps every plane on both paths, without loading a whole position series

**Reproduce first.**
- Multi-image path: the per-well loop (`pipeline/ome_explode.py:1519`) loads each position whole,
  `arr = tf.series[pos].asarray()` (line 1553), then `_extract_plane` (line 1179) slices T and C and takes
  `np.max` over Z (line 1228–1230). On a 120-plane, 4-channel, 2048² 16-bit position over 10 timepoints that is
  about 40 GB for one field: kept or projected, the whole-series read is the defect, and keeping the stack makes it
  reachable more often (§6.15's 120 planes).
- Packed single-image path: `_packed_plane` (line 1238) already reads page by page through a mixed-radix
  `_page_index` over the series' leading axes, then maxes.
- `OmeLayout.size_z` is series 0's; `sizes_per_series` holds each position's sizes; `_ragged_positions` (line 241)
  checks T and C only and its docstring says Z is left out because it is projected. Kept, a position of another
  depth produces a member of another depth, which is sound (per-position autofocus) but must be recorded.
- The log at line 1469 says "max-projected"; the "planes/s" log is at line 1612.

**Change.**
- `pipeline/ome_explode.py`:
  - Generalise `_packed_plane`'s page addressing into `_series_page(series, axes, idx: dict[str, int])` (the
    mixed-radix ravel at line 1250–1254, extracted), used by both paths. Multi-image positions are then read a page
    at a time too: `_series_stack(series, axes, t, c) -> np.ndarray` `(Z, Y, X)` reads the `Z` pages for `(t, c)`,
    and `_series_plane(series, axes, t, c)` is its maximum. Neither calls `series.asarray()`. A series whose pages
    cannot be addressed (tifffile reports no `pages` for it, or a page is `None`) raises the stated failure
    `_page` raises today, never a silent gap.
  - `explode_ome(..., z_import: str = "kept")` with `resolve_z_import(z_import, depth)` per position, where depth
    is that position's `sizes_per_series[pos].get("Z", 1)`. Kept: `encode_stack(_series_stack(...))`; projected:
    `encode_tiff(_series_plane(...))`. `_extract_plane` survives only if another caller needs it (search before
    deleting; at HEAD the explode loop is its only production caller).
  - `ExplodeResult.z_planes = max depth`, `z_planes_by_position` is **not** added: positions of differing depth are
    stated in the log and in the layout's readout ("positions hold 9 to 11 Z-planes") and recorded per well by I5.
  - `_ragged_positions` keeps T and C only; its docstring is rewritten: a differing Z depth is not refused because
    each member records its own depth, and it is reported, not hidden.
- `datasets/ome_import/apply.py`: passes the resolved choice to `explode_ome` and the markers (as I2).

**Tests.** `tests/test_zstack_ome_convert.py`, with the OME writer the existing tests use (axes `"TCZYX"`):
- `test_multi_image_kept_planes_match_the_source` — 2 positions, 2 timepoints, 2 channels, 5 planes, plane
  `(t, c, z)` filled `t * 1000 + c * 100 + z`; each member equals the source stack exactly.
- `test_packed_kept_planes_match_the_source` — the same values in a single-image packed file with a
  `DimensionOrder` of `XYZCT` and one of `XYCZT`, so a page index computed in a fixed order fails one of them.
- `test_a_position_is_never_loaded_whole` — monkeypatch `tifffile.TiffPageSeries.asarray` to raise; a conversion
  of each path still succeeds. This is the test that rejects the whole-series read.
- `test_positions_of_different_depth_convert_and_are_stated` — position 0 has 5 planes, position 1 has 3: both
  convert kept, member depths are 5 and 3, the readout names "3 to 5 Z-planes", `validation_report` is `""`.
- `test_projection_is_unchanged` — `max_projection` members equal the `np.max` of the source stack.

**Wrong implementation.** Keeping `tf.series[pos].asarray()` and slicing the stack out of it: every pixel assertion
passes on a small fixture and the 120-plane case exhausts memory. `test_a_position_is_never_loaded_whole` is what
rejects it. A second wrong one: a page index that assumes `TCZ` order, which the `XYCZT` fixture catches.

**Break it.** In `_series_page`, swap the loop to `for a in reversed(leading)`.
`test_packed_kept_planes_match_the_source[XYCZT]` must fail with "member A01 … plane 1 holds the values of channel 1".

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_ome_convert.py
tests/test_ome_explode.py tests/test_ome_import_compute.py`; the guard family.

**Docs.** ARCHITECTURE.md: the **Single packed OME-TIFF input** paragraph (line 10332) and §6b's **Convert OME-TIFF**
paragraph (line 20537): page-at-a-time reading on both paths, per-position depth. README's OME
section is rewritten in I6.

**Review.** That no path calls `asarray()` on a series (grep the module). That the page index honours the file's own
order. That per-position depth is stated, not refused.

**Files.** `pipeline/ome_explode.py`, `datasets/ome_import/apply.py`, `tests/test_zstack_ome_convert.py`,
`tests/test_ome_explode.py`, `_Docs/Markdowns/ARCHITECTURE.md`. Lands after I1.

#### I5 — The dataset records what was done to Z at import

**Reproduce first.**
- `util/acquisition_record.new_timepoint` (line 55) holds started_at, start_reason, tiles_without_time,
  source_timepoint_index, pixel_size_um, tile_size_px, objective and declared_overlap_percent; nothing about Z.
  S4 adds `z_step_um` and `z_planes` there; nothing anywhere says whether the stored images are stacks or
  projections. A converted plate from today's converters and a 2-D plate are indistinguishable once converted,
  and an Analyze run cannot tell "this folder holds projections the converter made" from "this microscope took one
  plane" (§7 and §8 read that as the difference between "Max projection at import" and "no Z").
- Two record writers exist, not one: `pipeline/converter_record.build_record` (line 67, used by ND2 and OME through
  `publish_record`, line 89) and the CZI builder `pipeline/czi_acquisition.py` (`_assemble`, line 317), which builds
  its own per-timepoint metadata at line 344–353. **The tracker's file list omits `czi_acquisition.py`**; the row
  cannot be done without it.
- `publish_record` withholds the record when an archive is not this conversion's (line 116–123), so a converted
  folder can lack a record. The done marker (`.aw_converted`, `convert_marker.py:107`) is then the only place the
  choice survives, and after I1 it carries `z_import` for a stacked source.

**Change.**
- `util/acquisition_record.py`:
  - `new_timepoint` gains `z_import: None`, `z_plane_indices_kept: None`, `z_step_reason: None` and
    `z_step_acquired_um: None` beside S4's `z_step_um` and `z_planes`. `z_step_acquired_um` is the source's own
    spacing, kept so that a later cut (I11a) can recompute the effective step when the stored one is undefined. `z_import` is `"kept"`, `"max_projection"` or `None` (§10.1's set; `None` = "no Z
    stack was seen", including every record written before this work). `z_plane_indices_kept` is a sorted list of
    0-based original indices, or `None` for all (written by I10b; this row only validates it). `z_step_reason` is a
    non-empty string or `None` (set by I10b when a pick leaves the spacing uneven).
  - `_timepoints` (line 95) validates them: `z_import` in `{None, "kept", "max_projection"}`;
    `z_plane_indices_kept` `None` or a strictly increasing list of non-negative ints each below `z_planes` when
    `z_planes` is set; `z_step_reason` `None` or non-empty text, and set only when `z_step_um` is `None`.
  - `dataset_z(record) -> dict`: the dataset-level reading every consumer uses (Analyze, Review, I8, I12, I13),
    `{"z_import", "z_planes", "z_step_um", "z_plane_indices_kept", "agreed": bool}` — the value every timepoint
    states, or `None` with `agreed=False` where timepoints disagree. A record that predates this work reads
    `{"z_import": None, ...}`. Qt-free, in `util/` because the remote worker reads the record too.
  - `FORMAT_VERSION` stays 1: every new key is optional on read (`.get`), so an older reader ignores them and a
    newer one reads their absence as `None`. Bumping it would make every existing record "from a newer version" to
    an older app, which is the opposite of what is wanted.
- `pipeline/converter_record.py`: `TileSource` gains `z_planes: int | None = None`, `z_step_um: float | None = None`
  and `z_import: str | None = None`; `build_record` sets each timepoint's values through `_agreed` (line 61), the
  same rule as the pixel size: a value every tile states, else `None`. `publish_record`'s closing log line adds
  "Z: 11 planes kept" / "Z: max projection of 11 planes" / nothing for 2-D.
- `pipeline/nd2_explode._publish_record` (line 387) and `pipeline/ome_explode._publish_record` (line 1620) pass
  the depth, step and resolved choice into each `TileSource`. The Z step reader is S4's; if S4 has not added one,
  this row reads it: ND2 `volume.axesCalibration[2]` beside the X/Y calibration at `nd2_read.py:438`, OME
  `PhysicalSizeZ` of the `<Pixels>` element, CZI the `Scaling/Items/Distance[@Id='Z']` value.
- `pipeline/czi_acquisition.py`: `_assemble` (line 317) sets the same three keys per timepoint, per-channel depth
  aside: `z_planes` is the deepest channel's (I3's `z_planes_by_channel` gives the rest, recorded as a per-timepoint
  `z_planes_by_channel: {channel name: depth}` only when they differ).
- `datasets/core/convert_marker.py`: `z_import_of(dest) -> str | None`, the `z_import` of the done marker in *dest*.
  A done marker without the key was written either before this work or for a 2-D source; both mean "nothing was
  kept", so it returns `None` and the caller reads depth from the images. Used by I8 when a folder has no record.

**Tests.** `tests/test_zstack_import_record.py`:
- `test_new_keys_validate_and_round_trip` — a record with `z_import="kept"`, `z_planes=11`, `z_step_um=0.5`,
  `z_plane_indices_kept=None` validates and reads back identically through `write_record_file` / the reader.
- `test_bad_values_are_refused` — `z_import="kept "`, indices `[0, 0, 2]`, an index 11 with `z_planes=11`, and
  `z_step_reason` set beside a number, each refused with its own issue text.
- `test_an_old_record_reads_as_no_z` — a record dict with none of the keys validates; `dataset_z` gives
  `z_import=None`.
- `test_nd2_and_ome_records_state_the_choice` — convert a 3-plane ND2 kept and projected; `dataset_z(record)` is
  `("kept", 3)` and `("max_projection", 3)`. The projected case is the one that matters: a record saying `None`
  for a projection is indistinguishable from a 2-D source, which is the defect.
- `test_czi_record_states_per_channel_depth` — GFP 4 planes, BF 1: `z_planes == 4`, `z_planes_by_channel ==
  {"GFP": 4, "BF": 1}`.
- `test_disagreeing_timepoints_read_as_not_agreed` — two timepoints, steps 0.5 and 1.0: `dataset_z` gives
  `z_step_um=None`, `agreed=False`.

**Wrong implementation.** Writing `z_import` only when stacks are kept (leaving it `None` for a projection, "because
the images are 2-D anyway"). The record then cannot tell a projected plate from a 2-D plate, and I8's
measurement-compatibility key and Analyze's "already projected at import" notice both read wrong.
`test_nd2_and_ome_records_state_the_choice[max_projection]` rejects it.

**Break it.** In `converter_record.build_record`, skip setting `z_import` when it equals `"max_projection"`.
`test_nd2_and_ome_records_state_the_choice` must fail with "record says z_import=None for a projected stack".

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_import_record.py` plus every
`tests/test_acquisition_record*.py` and `tests/test_converter_record*.py` present; the guard family.

**Docs.** ARCHITECTURE.md: **The OME-TIFF and ND2 acquisition records** (line 12026) and the CZI record paragraphs in
§6.2a: the new keys, their meaning, `dataset_z`. README: the paragraph on what a converted folder holds states that
it records whether stacks were kept.

**Review.** That both writers set the keys (the CZI one is the easy miss). That an old record validates. That
`FORMAT_VERSION` did not move. That `dataset_z` is the only reader the later rows use.

**Files.** `util/acquisition_record.py`, `pipeline/converter_record.py`, `pipeline/czi_acquisition.py`,
`pipeline/nd2_explode.py` (`_publish_record` only), `pipeline/ome_explode.py` (`_publish_record` only),
`pipeline/nd2_read.py` / `pipeline/czi_read.py` / `pipeline/ome_explode.py` (Z step readers, only if S4 has not),
`datasets/core/convert_marker.py`, `tests/test_zstack_import_record.py`, `_Docs/Markdowns/ARCHITECTURE.md`,
`_Docs/Markdowns/README_WellViewer.md`. Lands after S4; shares `nd2_explode.py`, `ome_explode.py` and
`czi_acquisition.py` with I2–I4, so it is serialised after them (or before, the edits are in separate functions).

#### I6 — The converters' forms offer `Z stacks`, state the cost, stop promising a projection, and a queued job keeps the choice

**Reproduce first.**
- The ND2 and CZI pages are built from `datasets/core/packed_form.packed_specs` (line 51): `PackedFormState`
  (line 26) has no Z field, and the options grid in `datasets/nd2_import/view.py:276–292` (CZI
  `datasets/czi_import/view.py` around line 315–319) holds Experiment name, FOVs per well, Keep every nth timepoint,
  Timepoints and Worker threads. OME's specs are in `datasets/ome_import/controls.py` (stride at line 63) with its
  own state (`datasets/ome_import/state.py`).
- Help text: ND2 `view.py:193` "Z stacks are max-projected…", CZI `view.py:199` the same; OME's help
  (`ome_import/view.py:186–188`) says the file packs z-planes and nothing about what happens to them.
- Readouts: ND2's `_describe` (`view.py:784`) says "N Z-plane(s)" in the shape line and `plan.summary()`
  (`nd2_import_compute.py:189`) ends "— N image(s)."; CZI uses `czi_set.describe()` ("max-projected", I3 changes the
  wording) plus `metadata_readout.source_metadata_summary`; OME's head is built in `refresh_readout`
  (`ome_import/view.py:811`, head at 862–868).
- Queue: `datasets/core/packed_convert.collect_spec` (line 320) is `asdict(params)`, so a new `ConversionParams`
  field travels into a job spec and back through `show_job` (line 378, `params_cls(**params)`) with no further code.
  `services/job_recipes.DROPPED["converter"]` (line 88) lists what a recipe drops; the Z choice must **not** be added
  there. So "a queued job keeps the choice" holds once the field exists; the test is what makes it a fact.

**Change.**
- `datasets/core/packed_form.py`: `PackedFormState.z_import: str = "kept"` and `z_offered: bool = False`. A spec
  `packed_z_import` (CHOICE, label `Z stacks`, options `Option("kept", "Keep all planes")`,
  `Option("max_projection", "Max projection only")`, place `options`, bind `packed.z_import`, `disabled=_locked`,
  `visible=lambda store: bool(store.read("packed.z_offered"))`, tooltip the §6.13 sentence: "Keep all planes stores
  the whole stack, so Analyze can choose how to combine it. Max projection only keeps one image per stack and cannot
  be undone.").
- `datasets/ome_import/controls.py` and `datasets/ome_import/state.py`: the same as `ome_z_import`, bound to
  `ome.z_import`, visible on `ome.z_offered`, placed directly after `ome_stride`.
- The three `view.py`:
  - add the `Z stacks` row to the options grid **before** the timepoint rows' end, with the order §6.13 fixes:
    `Z stacks`, then (I10a) `Keep every nth Z-plane`, then (I10a) `Z-planes`. Keep the `QLabel` `FormGrid.add_row`
    returns and set it and the control hidden together; `FormGrid._arrange` (`widgets/form_grid.py:142`) preserves
    each widget's hidden state across a phone re-layout, so no `FormGrid` change is needed.
  - on a scan (`_on_scanned`, ND2 `view.py:630`, and the CZI and OME equivalents) set `z_offered = layout.size_z > 1`
    (OME: the deepest position).
  - `raw_fields()` passes `z_import=self._state.z_import if self._state.z_offered else None`; `set_params` puts
    `params.z_import or "kept"`.
  - help text: the `more=` of ND2 and CZI drops "Z stacks are max-projected" and says "Z stacks are kept whole unless
    you choose Max projection only, and each stage position is kept as its own field, never stitched." (CZI:
    "mosaic tiles are kept as separate fields"). OME adds the same first clause.
- The three `*_compute.py`: `RawFields` gains `z_import: str | None = None`; `to_params` copies it (no problem
  text: a choice cannot be invalid). `ConversionPlan` gains `z_planes: int` and `z_import`; `summary()` appends the
  readout tail of §6.13 when `z_planes > 1`: `11 Z-planes, kept · about 11× the size` or `11 Z-planes, max
  projection` (I10c extends it with the stride and step). "About N× the size" is `z_planes` against a projection,
  stated as the multiple only, since that is what the user is choosing between.
- `datasets/nd2_import/view.py::_describe` stops saying "Z-plane(s)" in the shape line when the summary already
  states it (one sentence, not two that can disagree).
- README: the three converter sections lose "maximum-intensity projected" (lines 10119, 10394, 10782) and gain the
  `Z stacks` control and what each choice stores.

**Tests.** `tests/test_zstack_converter_form.py`, through each page's real builder (§7.8 rule 3):
- `test_z_rows_are_hidden_for_a_two_d_source_and_shown_for_a_stack` — scan a 1-plane and a 3-plane fixture of each
  format; the `Z stacks` label and combo are hidden then shown.
- `test_the_choice_reaches_the_params` — select `Max projection only` through the combo widget
  (`setCurrentIndex`, which fires the binding), then `page.params().z_import == "max_projection"`; and on a 2-D
  source `params().z_import is None` whatever the stored state says.
- `test_the_readout_states_planes_and_cost` — the readout text for a kept 11-plane fixture ends with
  `11 Z-planes, kept · about 11× the size`, asserted as the exact tail.
- `test_the_help_no_longer_promises_a_projection` — none of the three pages' help text contains "max-projected".
- `test_a_queued_job_keeps_the_choice` — `collect_spec()` after choosing `Max projection only`, then `show_job` on a
  fresh page: the combo reads `Max projection only`. Also `job_recipes` round-trip keeps `z_import`.
- `test_locked_while_converting` — with `packed.running` set, the combo is disabled.

**Wrong implementation.** Passing the stored `z_import` unconditionally, so a 2-D source's params carry `"kept"`:
harmless to the pixels, but its marker gains a key no older marker has and every interrupted 2-D run stops resuming
(I1). `test_the_choice_reaches_the_params[2-D]` rejects it. A second wrong one: a test that calls `set_params` and
reads `params()` back, which never drives the combo and passes with the binding unwired.

**Break it.** In `packed_form.packed_specs`, bind `packed_z_import` to `packed.z_imports` (a typo'd key).
`test_the_choice_reaches_the_params` must fail with "params().z_import is 'kept' after choosing Max projection only".

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_converter_form.py
tests/test_nd2_import_page.py tests/test_czi_import_page.py tests/test_ome_import_page.py tests/test_job_recipes.py`;
`ALLWELL_TEST_WORKERS=1 scripts/test.sh --ui`; the guard family. The Z rows appear only after a scan, which the
every-page render test never performs (§7.10 #1): the new test measures the page at phone width with the rows shown.

**Docs.** ARCHITECTURE.md converters' shared section (line 10936) and `packed_form`'s description; README's three
converter sections.

**Review.** That the rows are hidden, not disabled, for a 2-D source. That the tooltip and help are §6.13's words
exactly. That no recipe drops `z_import`.

**Files.** `datasets/core/packed_form.py`, `datasets/ome_import/controls.py`, `datasets/ome_import/state.py`,
`datasets/nd2_import/view.py`, `datasets/czi_import/view.py`, `datasets/ome_import/view.py`,
`datasets/nd2_import/nd2_import_compute.py`, `datasets/czi_import/czi_import_compute.py`,
`datasets/ome_import/ome_import_compute.py`, `tests/test_zstack_converter_form.py`, `_Docs/Markdowns/ARCHITECTURE.md`,
`_Docs/Markdowns/README_WellViewer.md`. `services/job_recipes.py` is **not** edited (the tracker lists it; nothing
there needs to change for this row). Lands after I1, and after I2–I4 for the readout's depth.

#### I7 — Zip Loose Folder understands `z`, assembles per-plane files into stacks, and counts multi-page files

**Reproduce first.**
- `util/schema.SCHEMA_FIELDS` (line 30) has no `z`; S2 adds it. Until then `parse_schema` (line 36) maps a `z`
  token to `ignore`, so a folder of `exp_GFP_A01_f0_t0_z03.tif` files groups by well and every plane becomes its own
  member: `convert_to_new_destination` (`datasets/import_loose/apply.py:108`) writes `zf.write(path,
  arcname=path.name)` (line 176) per file. The archive then holds eleven members per (channel, field, timepoint),
  which S3 makes the pipeline refuse, naming this tool as the remedy. So this tool must do the stacking.
- Two modes, two writers: the new-destination mode above, and the in-place mode `convert_in_place` (line 339), which
  runs `pipeline/well_plate_zipper.py` as a subprocess to move files into `<well>/` folders
  (`group_by_well`, `well_plate_zipper.py:131`, by well only) and then `_zip_well_folders` (line 212), which zips each
  folder **with no schema at all**. Both need the schema to stack.
- `archive_falls_short` (line 193) verifies by member name and size before the originals are deleted; a stack is
  one member whose name no source file has, so as written it would report every stacked well as short and refuse to
  delete, or (if bypassed) delete originals with no check. The verification must change with the writer.
- `ImportPreview.summary` (`import_loose_compute.py:73`) reports only the dimensions the schema names (line
  100–106), so a `z` dimension needs its own phrase; nothing today counts multi-page TIFs.
- `atomic_zip` writes deflated by default here, where the converters write `ZIP_STORED`. Whether a stack member is
  stored or deflated is M1's ruling (pending); this row uses `ZIP_STORED` for stack members, the converters' choice,
  and records the dependency.

**Change.**
- `datasets/import_loose/import_loose_compute.py`:
  - `stack_groups(paths, schema, sep) -> dict[str, list[Path]]`: member name → its plane files in plane order. The
    member name is the file name with the `z` slot and its separator removed (`exp_GFP_A01_f0_t0_z03.tif` →
    `exp_GFP_A01_f0_t0.tif`); plane order is the natural sort of the `z` tokens (`z2` before `z10`). A file whose
    `z` slot is empty or unparseable is not a plane and is reported, not guessed into a stack.
  - `ImportPreview` gains `z_planes: tuple[int, ...]` (the distinct depths found), `short_stacks: int`,
    `multipage_files: int` and `schema_without_z: str`. `summary()` adds, when the schema names `z`, `11 Z-planes per
    image, stacked into one file each` (or "9 to 11 Z-planes per image…" when depths differ), and, whatever the
    schema, `Multi-page TIFs: 11 planes each` when the walk found multi-page files (`zstack.page_count`, read from
    the header only; counted on the files the preview already opens, with the cap the preview's walk already has).
  - A multi-page file under a schema that names `z` is a problem the page shows and the run refuses: "exp_GFP_A01…
    already holds 11 planes, and the schema names a z slot. Remove z from the schema to keep these files as they
    are." (a stack of stacks has no meaning).
- `datasets/import_loose/apply.py`:
  - `convert_to_new_destination` writes, per well, one member per `stack_groups` entry: a group of one file is
    written as today (`zf.write`, byte-identical); a group of more is read plane by plane and written with
    `zstack.write_stack(buffer, stack, z_step_um=None, plane_indices=[original z numbers − 1])` into the archive
    with `ZIP_STORED`. The z step is unknown from file names, and stated as such in the log.
  - `_zip_well_folders(folder, *, filename_schema=None, filename_sep="_", ...)`: given a schema with `z`, it zips
    through the same `stack_groups`. `convert_in_place` passes it the schema. `well_plate_zipper.group_by_well`
    needs no change: it moves files by well, which is still right.
  - `archive_falls_short(archive, tifs, *, groups=None)`: with `groups`, each stack member is verified by reading it
    back and comparing every plane's pixels with its source file (`np.array_equal`), and its page count with the
    group's length. Without, as today. Originals are deleted only after this passes.
  - A group missing planes (`z01, z02, z04` where others have four) is written with the planes it has and
    `plane_indices` `[0, 1, 3]`, logged ("A01 GFP f0 t0: 3 of 4 Z-planes") and counted in the closing summary. It is
    never padded.
  - The closing summary and the log name the schema the archives now follow: "Archives follow
    experiment:channel:well:fov:timepoint (the z slot is now inside each file)."
- `pipeline/well_plate_zipper.py`: only its CLI help mentions `z` (the grouping is by well); if S2 already edited
  the help, no change.

**Tests.** `tests/test_zstack_zip_loose.py`, on a scratch folder of per-plane TIFs (2 wells, 2 channels, 1 field, 1
timepoint, planes `z1`…`z11`, plane `k` filled with `k * 10 + channel`):
- `test_planes_become_one_stack_member_in_plane_order` — each well's archive holds 2 members named without the `z`
  token; each has 11 pages and page `k` equals source `z{k+1}`. Using `z1`…`z11` (not zero-padded) is what rejects a
  lexical sort, which puts `z10` before `z2`.
- `test_both_modes_stack` — the same assertions for `convert_in_place`.
- `test_a_missing_plane_is_written_short_and_counted` — remove `z4` from one group: that member has 10 pages with
  `plane_indices` lacking 3, and the summary names it.
- `test_originals_are_deleted_only_after_pixel_verification` — monkeypatch `write_stack` to write plane 0 twice;
  `archive_falls_short(..., groups=...)` returns a reason and every source file is still on disk.
- `test_multipage_files_are_counted_and_refused_under_a_z_schema` — a folder holding 11-page TIFs: the preview says
  `Multi-page TIFs: 11 planes each`; with a `z` schema the run is refused with the sentence above.
- `test_a_schema_without_z_is_unchanged` — a 2-D folder's archives are byte-identical to today's.

**Wrong implementation.** Sorting planes lexically (`sorted(paths)`): on zero-padded fixtures every test passes and
on `z1`…`z11` plane 10 lands second. A second wrong one: keeping the name-and-size check for stacks by comparing the
stack member's size to the sum of its sources, which passes a stack with two planes swapped and deletes the
originals.

**Break it.** In `stack_groups`, replace the natural sort with `sorted(..., key=lambda p: p.name)`.
`test_planes_become_one_stack_member_in_plane_order` must fail with "page 1 holds plane z10, expected z2".

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_zip_loose.py` and every
`tests/test_import_loose*.py`; `--ui` if the preview label's width changes; the guard family. The in-place test spawns
`well_plate_zipper.py` as the existing in-place tests do; it spawns no ssh or rsync.

**Docs.** ARCHITECTURE.md §6b **Zip Loose Folder** (line 22202): stacking, the name without `z`, the pixel
verification before deletion. README: the Zip Loose Folder section gains the `Z plane` field and the two readouts.

**Review.** That originals are never deleted on a name check alone for a stack. That both modes go through one
grouping function. That the multi-page count reads headers only.

**Files.** `datasets/import_loose/import_loose_compute.py`, `datasets/import_loose/apply.py`,
`datasets/import_loose/view.py` (only if the readout needs a second line), `pipeline/well_plate_zipper.py` (help only),
`tests/test_zstack_zip_loose.py`, `_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`. Lands
after S1 and S2 (and M1 for the compression ruling, else ZIP_STORED as here).

#### I8 — Combining datasets: refuse results measured with different Z handling; Validate states the Z record; Subset copies stacks intact

**Reproduce first.**
- `datasets/core/dataset_paths.COMPAT_KEYS` (line 562) lists schema, separator, schema_fields, the four indices,
  nuclear_token and segmentation_method; `check_compatible` (line 575) compares each top-level key. P3's `z` block
  is a nested dict holding both what decides the measurement (handling, plane_index, volume_method) and what only
  narrows it (planes_total, plane_indices, range_index, step_every, z_step_um, fallbacks, page0_wells). **Adding
  `"z"` to `COMPAT_KEYS`, as the tracker's wording suggests, is wrong against the code:** it would refuse two plates
  measured on the max projection of planes 1–11 and of planes 1–9, which §8a Q29's spirit (join, with a warning)
  and §6.13's warnings (`Dataset 1 has 11 Z-planes and dataset 2 has 9.`) both say to allow. The comparison needs a
  derived key.
- Callers: Concatenate's `check_compatible` (`concatenate_compute.py:213`, used at line 949 for analysed pairs) and
  Merge Plates (`merge_plates_compute.py:404`). Raw pairs go through `raw_dataset.check_raw_compatible` (line 177,
  `RAW_COMPAT_KEYS` line 36), which has no measurement and needs none (I12a handles raw depth).
- Validate's `_acquisition_findings` (`validate_compute.py:1175`) reports the record matching the archives or not,
  and nothing about Z.
- Subset: `copy_container_members` (`datasets/core/containers.py:350`) copies whole archives (tier 1) or members'
  raw bytes (tier 2), so a stack member is already copied intact; nothing proves it. This row adds the test, not
  code.

**Change.**
- `datasets/core/dataset_paths.py`:
  - `z_measurement(info: dict) -> tuple` — the key two results must share: `("none",)` when the `z` block is absent
    or `handling` is `None` and `page0_wells` is empty (2-D input, or any dataset analysed before this work);
    `("page0",)` when `page0_wells` is non-empty; `("max",)`, `("mean",)`, `("best_focus",)`;
    `("plane", plane_index)`; `("volume", volume_method)`.
  - `z_measurement_phrase(key) -> str` in §6.3's words: "max projection", "mean projection", "best focus", "plane 3"
    (through `zstack.plane_number`), "whole volume (3-D)", "whole volume (linked planes)", "one plane per image",
    "the first plane of each stack (earlier version)".
  - `check_compatible` keeps `COMPAT_KEYS` as is and, after its loop, compares `z_measurement` of both; a difference
    raises the §6.13 sentence: "These datasets were measured differently: A on max projection, B on mean projection.
    Re-run one so they match." (A and B are the two datasets' folder names, as the tool's other messages name them).
    A difference in range, stride or depth with the same key is **not** raised here; I12a and I12b warn about it.
- `datasets/validate/validate_compute.py`: `_acquisition_findings` adds one `info` finding `z_record` when
  `dataset_z(record)` (I5) or the `z` block says anything: "Z: 11 planes kept at import, 0.5 µm apart; measured on
  max projection of planes 1 to 11." Depths differing per channel are stated in the same sentence ("GFP 11 planes,
  BF 1"), as information, since that is an ordinary acquisition. The disk probe is I13a's.
- `datasets/concatenate/concatenate_compute.py` and `datasets/merge_plates/merge_plates_compute.py`: no code change
  (they call the shared function); their error class wraps the new sentence as today.
- `datasets/subset/`: no code change.

**Tests.** `tests/test_zstack_datasets_compat.py`:
- `test_the_same_handling_with_different_ranges_is_compatible` — two infos, `max` over `[0, 10]` and `[0, 8]`:
  `check_compatible` does not raise.
- `test_different_handling_is_refused_in_the_users_words` — `max` against `mean`: the message equals the §6.13
  sentence with the two names, asserted whole.
- `test_plane_differs_by_index` — `("plane", 2)` against `("plane", 3)` refused, naming "plane 3" and "plane 4".
- `test_an_old_dataset_against_a_new_two_d_one_is_compatible` — no `z` block against `{"handling": None}`.
- `test_page0_is_refused_against_max` — `page0_wells=["A01"]` against `max`.
- `test_concatenate_and_merge_both_refuse` — through `concatenate_compute.plan_pair` and
  `merge_plates_compute.build_plate_merge_plan` on two analysed fixture datasets whose sidecars differ only in the
  `z` block, so the refusal can come from nothing else.
- `test_validate_states_the_z_record` — the `z_record` finding's message, asserted whole.
- `test_subset_copies_a_stack_member_intact` — a raw dataset whose members are 5-plane stacks, subset by wells and
  then by channels: each kept member's bytes equal the source member's.

**Wrong implementation.** `COMPAT_KEYS += ("z",)`: every refusal test passes, and
`test_the_same_handling_with_different_ranges_is_compatible` fails, which is why that test exists. A second wrong
one: comparing `handling` alone, which joins `plane 3` with `plane 4`.

**Break it.** In `z_measurement`, return `(handling,)` for `"plane"` (drop the index).
`test_plane_differs_by_index` must fail with "plane 3 and plane 4 were joined".

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_datasets_compat.py`, every
`tests/test_concatenate_*.py`, `tests/test_merge_plates_*.py`, `tests/test_validate*.py`, `tests/test_subset_*.py`
that exists and is fast-lane; the guard family.

**Docs.** ARCHITECTURE.md §6b (line 20425): the compatibility rule's derived Z key, in the paragraph that describes
`COMPAT_KEYS`. README: Concatenate's and Merge Plates' refusal list gains the Z handling sentence.

**Review.** That `COMPAT_KEYS` itself did not grow. That the phrase uses plane numbers. That the Subset test drives
`copy_container_members` through the tool, not the helper alone.

**Files.** `datasets/core/dataset_paths.py`, `datasets/validate/validate_compute.py`,
`tests/test_zstack_datasets_compat.py`, `_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.
Lands after I5 and P3.

#### I10a — The converters' Z-plane picker, on a base extracted from the timepoint picker, and the plane stride box

**Reproduce first.** `datasets/core/timepoint_picker.TimepointPicker` (line 30) subclasses
`widgets.multi_select.MultiSelectButton` and adds the three rules the tracker names: `subset()` is `()` when every
item is ticked, `None` when none is (`_on_ticks_changed`, line 159), and a restored token the source lacks is kept
and listed with `_MISSING_SUFFIX` " (not in this source)" (line 25, applied in `_rebuild` line 132–144). Its items are
strings (tokens) and its noun, empty text and reading text (`_READING_MENU`, line 27) are timepoint words. Nothing
in it knows a plane, and a plane needs two things a timepoint does not: its item **data** is an index while its
**label** is the plane number (§10.1), and a plane can be present in some channels and not others (§6.13's
`9 (not in every channel)`). The three converter pages construct it at `nd2_import/view.py:288`,
`czi_import/view.py:319` and `ome_import/view.py:387`. **The tracker says I10a depends on I6 only; it also depends on
I10b**, because the picker's selection is only meaningful once `ConversionParams` carries `z_plane_indices` and the
plan checks it, and its stride box binds a field I10b adds.

**Change.**
- `datasets/core/timepoint_picker.py`: extract `TokenPicker(MultiSelectButton)` holding the three rules over
  generic keys: `__init__(parent, *, noun, empty_text, reading_text, missing_suffix, label=str)`, `subset()`,
  `set_subset(keys)`, `set_source_keys(keys, *, partial=())`, `set_reading`, `is_reading`, `_set_all`, `_rebuild`,
  `_on_ticks_changed`. `label` turns a key into its visible text; `partial` lists keys present in only part of the
  source, labelled with a second suffix. `TimepointPicker` becomes `TokenPicker` with the timepoint words, its
  public API and object name unchanged (`set_source_tokens` stays as an alias of `set_source_keys`).
- New `datasets/core/z_plane_picker.py`: `ZPlanePicker(TokenPicker)`, object name `"ZPlanePicker"`, noun
  `"Z-planes"`, empty text `No Z-planes ticked`, reading text `Reading the Z-planes… they are listed here once the
  source has been read`, missing suffix ` (not in this source)`, partial suffix ` (not in every channel)`,
  `label=lambda index: str(zstack.plane_number(index))`. Keys are 0-based indices (ints); `subset()` returns
  `tuple[int, ...] | None`. The list must scroll at 120 items: `MultiSelectButton`'s page already uses a
  `QScrollArea` (`widgets/multi_select.py:41`); the test proves it at 120.
- `datasets/core/packed_form.py`: `PackedFormState.z_stride: str = ""`; spec `packed_z_stride` (TEXT, label `Keep
  every nth Z-plane`, placeholder `all`, `disabled=_locked`, visible on `packed.z_offered`, tooltip "Leave blank to
  keep every plane. Set 2 to keep the first and every second plane after it; the planes keep their own numbers.").
  `datasets/ome_import/controls.py` / `state.py`: `ome_z_stride` the same.
- The three `view.py`: rows in §6.13's order after `Z stacks`: `Keep every nth Z-plane`, then `Z-planes` (the
  `ZPlanePicker`), hidden with the `Z stacks` row. On a scan: `set_source_keys(range(depth), partial=...)` where
  `partial` is the planes some channel lacks (CZI: from I3's `z_planes_by_channel`; OME: the planes beyond the
  shallowest position; ND2: none). `set_reading(True)` while scanning. `raw_fields()` passes `z_plane_stride=
  self._state.z_stride`, `z_plane_indices=self._plane_pick.subset() or ()`, `z_planes_ticked=self._plane_pick.subset()
  is not None` (fields I10b adds to `RawFields`); `set_params` restores both. **Under Max projection only, nothing
  hides** (§6.13): the stride and the pick choose which planes are projected.
- Locked while converting, like every other row (`_locked`).

**Tests.** `tests/test_zstack_plane_picker.py`:
- `test_labels_are_plane_numbers_and_data_are_indices` — `set_source_keys(range(11))`: the labels read `1` … `11`;
  tick plane labelled `3` through the widget's own checkbox; `subset() == (2,)`. A picker that labels indices, or
  returns numbers, fails one side.
- `test_everything_ticked_is_no_selection_and_nothing_is_refused` — all ticked → `()`; none → `None`; the face reads
  `No Z-planes ticked`.
- `test_a_restored_plane_the_source_lacks_is_kept_and_marked` — `set_subset((6,))` then `set_source_keys(range(5))`:
  an item labelled `7 (not in this source)` is listed and ticked; `subset() == (6,)`.
- `test_a_plane_not_in_every_channel_is_marked` — `partial=(8,)` → `9 (not in every channel)`.
- `test_reading_text` — while reading, the empty page says the §6.13 sentence.
- `test_120_planes_scroll` — 120 keys, open the list at the phone height the existing multi-select tests use: the
  list's scroll area has a vertical range > 0 and the last checkbox is reachable by `ensureWidgetVisible`.
- `test_the_timepoint_picker_is_unchanged` — `tests/test_timepoint_picker.py` runs green untouched (named in Run).
- `test_rows_order_and_visibility` — on each page's real builder with a 3-plane scan: `Z stacks`, `Keep every nth
  Z-plane`, `Z-planes` appear in that order, all visible; with `Max projection only` chosen, all three still visible.

**Wrong implementation.** Using plane numbers as the keys ("simpler, the labels and keys agree"): every label test
passes, and `params.z_plane_indices` then holds 1-based numbers in a field §10.1's suffix rule says is 0-based, so the
converter keeps the wrong planes, off by one, with nothing failing. `test_labels_are_plane_numbers_and_data_are_indices`
rejects it by asserting the index. A second wrong one: hiding the stride and pick under Max projection only.

**Break it.** In `ZPlanePicker`, set `label=str` (drop `plane_number`).
`test_labels_are_plane_numbers_and_data_are_indices` must fail with "first item labelled '0', expected '1'".

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_plane_picker.py
tests/test_timepoint_picker.py tests/test_multi_select.py tests/test_nd2_import_page.py tests/test_czi_import_page.py
tests/test_ome_import_page.py`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh --ui`; the guard family.

**Docs.** ARCHITECTURE.md §6.2c (**Converting part of a plate**, line 12058): the shared `TokenPicker`, the
Z-plane picker, labels versus data. README: the converter sections gain `Keep every nth Z-plane` and `Z-planes`.

**Review.** That `TimepointPicker`'s public API is unchanged (its tests untouched). That the picker's data are
indices. That nothing hides under Max projection only. That the scroll test uses 120 items.

**Files.** `datasets/core/timepoint_picker.py`, `datasets/core/z_plane_picker.py` (new), `datasets/core/packed_form.py`,
`datasets/ome_import/controls.py`, `datasets/ome_import/state.py`, `datasets/nd2_import/view.py`,
`datasets/czi_import/view.py`, `datasets/ome_import/view.py`, `tests/test_zstack_plane_picker.py`,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`. Lands after I6 and I10b.

#### I10b — The plane plan: stride and pick on `ConversionParams`, the form's problems, the signature, and the record's effective Z step

**Reproduce first.** `pipeline/explode_common.timepoint_plan(timepoints, stride, subset)` (line 193) is the model:
the stride is applied within the selection, the first is always kept, a token the source lacks raises, the tokens are
never renumbered. `kept_timepoints_note` (line 254) and `stride_note` (line 176) state what was kept in the log.
`RawFields.problems` (`nd2_import_compute.py:274`; CZI `czi_import_compute.py:305`; OME `ome_import_compute.py:268`)
holds "Keep every nth timepoint must be a positive whole number, or blank to convert every timepoint." and "Tick at
least one timepoint to convert." Nothing equivalent exists for planes; there is no plane stride, no plane pick, and
I5's record has no effective step.

**Change.**
- `pipeline/explode_common.py`:
  - `plane_plan(depth: int, stride: int = 1, subset=()) -> list[int]` — the 0-based indices kept, in Z order. The
    pick (`subset`, indices) narrows first, then the stride is applied within it counting from its first member;
    the first is always kept. An index ≥ `depth` raises `ValueError` naming **plane numbers**: "The Z-planes to
    convert include 12, which this source does not hold. It has planes 1 to 11. Clear the selection to convert every
    plane." A stride < 1 raises as `timepoint_plan` does.
  - `kept_planes_note(depth, stride, n_picked, kept) -> str` — the log's parenthesis in plane numbers: `""` when all
    are kept; " (every 2nd of 11: planes 1, 3, 5, … 11)"; " (4 of 11 picked: planes 2, 3, 4, 5)".
  - `effective_z_step(acquired_um, kept) -> tuple[float | None, str | None]`, defined in `util/acquisition_record.py`
    (so that I11a's record cut, which runs on the Datasets side, uses the same rule; `pipeline` imports `util`) — `(acquired × d, None)` when the
    kept indices are evenly spaced by `d` (a single kept plane: `(None, "one plane kept")`); `(None, "the kept planes
    are not evenly spaced (planes 1, 2, 5)")` otherwise; `(None, "the source states no Z step")` when `acquired_um`
    is `None`.
- `ConversionParams` in the three `*_compute.py`: `z_plane_stride: int = 1`, `z_plane_indices: tuple[int, ...] =
  ()`; both appended to `_MAPPING_FIELDS`. `convert_marker.OMITTED_AT` gains `"z_plane_stride": (1,)` and
  `"z_plane_indices": ((),)`, so a marker written before this work (and every run at the defaults) still matches.
- `RawFields` gains `z_plane_stride: str = ""`, `z_plane_indices: tuple[int, ...] = ()`, `z_planes_ticked: bool =
  True`. `problems()` adds, only when `z_import is not None`: "Keep every nth Z-plane must be a positive whole
  number, or blank to keep every plane." and "Tick at least one Z-plane to convert." `to_params` copies them.
- `plan_conversion` in each tool (ND2 line 366, CZI and OME equivalents; OME at `ome_import_compute.py:733`) calls
  `plane_plan` with the layout's depth and returns its refusal as the plan's problem, so the page shows it before
  Convert (the timepoint refusal's route). CZI: a plan that leaves a coordinate holding planes with none of them
  kept is refused naming the channel: "GFP holds planes 1 to 4 only; none of the ticked planes (5, 6) are in it."
  A single-plane channel (brightfield) is always kept whole, whatever the pick, and the plan says so.
- `pipeline/nd2_explode.py`, `czi_explode.py`, `ome_explode.py`: `explode_*(..., z_plane_stride=1,
  z_plane_indices=())`; the readers' `read_stack` takes the kept indices (ND2 reads only those frames; CZI and OME
  only those pages). Kept members are written with `plane_indices=kept`. Projected members are the maximum of the
  kept planes. The log line carries `kept_planes_note`.
- Record (I5's keys): each timepoint's `z_plane_indices_kept` is `None` when all were kept and the list otherwise;
  `z_step_um` and `z_step_reason` from `effective_z_step`; `z_planes` stays the acquired depth.
- Each tool's `apply.py` passes the two fields through.

**Tests.** `tests/test_zstack_plane_plan.py`:
- `test_plane_plan_cases` — `(11, 1, ()) → 0..10`; `(11, 2, ()) → [0, 2, 4, 6, 8, 10]`; `(11, 2, (1, 2, 3, 4)) →
  [1, 3]`; `(11, 1, (4, 2)) → [2, 4]` (Z order, not pick order).
- `test_an_unheld_plane_is_refused_by_number` — `plane_plan(11, 1, (11,))` raises with "include 12" and "planes 1 to
  11", asserted as substrings of the exact sentence.
- `test_effective_step` — `(0.5, [0, 2, 4]) → (1.0, None)`; `(0.5, [0, 1, 4])` → `None` with the reason naming
  planes 1, 2, 5; `(None, …)` → the no-step reason.
- `test_the_form_states_both_problems` — `RawFields(z_import="kept", z_plane_stride="0")` and `z_planes_ticked=False`
  give the two sentences exactly; with `z_import=None` neither appears.
- `test_default_plane_settings_resume_an_old_marker` and `test_a_plane_pick_does_not_resume_an_unpicked_run` — as
  I1's marker tests, for the two new fields.
- `test_nd2_keeps_only_the_picked_planes_with_their_indices` — a 6-plane ND2, stride 2: members have 3 pages equal to
  source planes 0, 2, 4; `read_plane_indices` gives `[0, 2, 4]`; the record says `z_plane_indices_kept == [0, 2, 4]`
  and `z_step_um == 2 × the fixture's step`. The fixture's step must not be 1.0 µm, or a record that forgot to
  multiply would equal one that did at stride 1; use 0.3 µm and stride 2.
- `test_czi_a_pick_that_empties_a_channel_is_refused` — GFP depth 4, pick planes 5 and 6 of a 6-deep RFP: the plan's
  problem names GFP.

**Wrong implementation.** Applying the stride before the pick (stride over the source, then intersect): for pick
`(1, 2, 3, 4)` and stride 2 it keeps `[2, 4]`, which drops the first picked plane, against the rule that the first is
always kept. `test_plane_plan_cases` rejects it. A second wrong one: writing the acquired step into the record
after a stride.

**Break it.** In `plane_plan`, return `indices[1::stride]` when `stride > 1`.
`test_plane_plan_cases` must fail with "plane_plan(11, 2, ()) == [1, 3, 5, 7, 9], expected [0, 2, 4, 6, 8, 10]".

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_plane_plan.py
tests/test_zstack_explode_common.py tests/test_nd2_import_compute.py tests/test_czi_import_compute.py
tests/test_ome_import_compute.py tests/test_convert_a_timepoint_subset.py`; the guard family.

**Docs.** ARCHITECTURE.md §6.2c (line 12058): the plane plan beside the timepoint plan, and the effective step.
README: the converter sections explain what stride and pick keep and that planes keep their numbers.

**Review.** That every refusal names plane numbers, never indices. That `OMITTED_AT` holds the two defaults. That
the record's step is the effective one with a reason when undefined. That a single-plane channel is never refused.

**Files.** `pipeline/explode_common.py`, `datasets/core/convert_marker.py`, `datasets/nd2_import/nd2_import_compute.py`,
`datasets/czi_import/czi_import_compute.py`, `datasets/ome_import/ome_import_compute.py`, `pipeline/nd2_explode.py`,
`pipeline/nd2_read.py`, `pipeline/czi_explode.py`, `pipeline/czi_read.py`, `pipeline/ome_explode.py`,
`pipeline/converter_record.py`, `pipeline/czi_acquisition.py`, `util/acquisition_record.py`, the three `apply.py`,
`tests/test_zstack_plane_plan.py`,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`. Lands after I1–I5.

#### I10c — The converters' readouts: a plane phrase everywhere, Z in the OME header, the Z step in the CZI metadata line, and progress counted in images

**Reproduce first.**
- Summaries: ND2 `ConversionPlan.summary` (`nd2_import_compute.py:189`) ends "— N image(s)."; CZI's
  (`czi_import_compute.py:201`) and OME's (`ome_import_compute.py:156`, with "· channels:") likewise; none states
  planes (I6 adds the base tail; this row completes it with stride and step).
- OME header (`ome_import/view.py:862–868`): "N position(s) · C channel(s)" with no Z.
- CZI metadata readout `datasets/czi_import/metadata_readout.source_metadata_summary` (line 6): "Pixel size: X … µm/px,
  Y …" and no Z; `recorded_metadata_summary` (line 17) the same for a converted folder.
- Progress: ND2 `set_progress` (`nd2_import/view.py:491`) and CZI (`czi_import/view.py:~606`) write "{done:,} of
  {total:,} image(s)" but their docstrings say the worker reports "planes"; `packed_convert.py:143` declares
  `progress = Signal(int, int)    # (planes_written, total_planes)` and line 109/144 say "writes no planes". OME's
  `set_progress` (`ome_import/view.py:760`) drives a `QProgressBar` showing a percentage only. The explode modules'
  `planes_per_well`, `planes_in` and the "planes/s" log lines name a written image a plane. **The tracker's "the
  progress counter that calls a written image a 'plane' is renamed" is correct, but the visible ND2 and CZI text
  already says images**; what is wrong is the internal names, the docstrings, the logs, and OME's count-less bar.

**Change.**
- The three `ConversionPlan`s gain `z_plane_stride`, `z_kept: list[int]`, `z_step_um`, `z_step_reason` (from I10b's
  plan) and their `summary()` tail becomes §6.13's, exactly:
  - all kept: `11 Z-planes, kept · about 11× the size`
  - strided and kept: `11 Z-planes, every 2nd kept (6) · about 6× the size · planes 1 µm apart`
  - projected: `11 Z-planes, max projection of 6 (every 2nd)` (all planes: `11 Z-planes, max projection`)
  - picked: `11 Z-planes, 4 picked, kept · about 4× the size`
  The "planes N µm apart" clause appears when the effective step is known; when it is not, the note is "Z step not
  recorded in the source" or the `z_step_reason`, said once.
- `datasets/ome_import/view.py`: the header adds " · 11 Z-planes" (or "9 to 11 Z-planes" across positions) after
  channels. `set_progress` also sets the bar's text to `1,240 of 5,280 images` (`setFormat` with the pre-formatted
  string each update, since Qt's `%v` does not group digits).
- `datasets/czi_import/metadata_readout.py`: `source_metadata_summary` adds ", Z 0.5 µm" or ", Z step unknown" when
  any layout has `size_z > 1`; `recorded_metadata_summary` adds the record's Z through `dataset_z` (I5).
- `datasets/nd2_import/view.py`: ND2 has no metadata readout; its summary carries the step.
- Units: ND2 and CZI `set_progress` text changes from `image(s)` to `images` (§6.13; the count is never 1 of 1 in
  practice, and §6.13 writes the plural) and their docstrings say images. `packed_convert.py`: the signal's comment
  becomes `(images_written, total_images)` and "writes no images". In the explode modules, `planes_per_well` →
  `images_per_well`, `planes_in` → `images_in`, and `publishing_total(planes_per_well)` → `publishing_total(images_per_well)`;
  the logs' "planes/s" → "images/s". The log lines carry `kept_planes_note` (I10b).

**Tests.** `tests/test_zstack_converter_readouts.py`:
- `test_summary_tails` — parametrised over the four §6.13 shapes and the three tools' `ConversionPlan`s, each
  asserting the exact tail string. The strided fixture uses an acquired step of 0.5 µm and stride 2 so the readout's
  "1 µm" is a product and not the acquired step.
- `test_ome_header_states_z` and `test_ome_progress_states_images` — through the OME page's real builder, after
  `set_progress(1240, 5280)` the bar's text is `1,240 of 5,280 images`.
- `test_czi_metadata_readout_states_the_step` — `Z 0.5 µm` and `Z step unknown`.
- `test_no_visible_text_calls_an_image_a_plane` — the three pages' progress text after `set_progress` contains
  "images" and not "plane".
- `test_logs_say_images_per_second` — an ND2 conversion's log contains "images/s" and no "planes/s".

**Wrong implementation.** Stating the acquired depth as the kept count ("11 Z-planes, kept · about 11× the size"
for a stride-2 run): it reads complete while the dataset holds half the stack (§7's degraded-looks-good). The strided
case of `test_summary_tails` rejects it.

**Break it.** In ND2's `ConversionPlan.summary`, use `len(self.z_kept)` only when no stride is set (fall back to the
depth otherwise). `test_summary_tails[nd2-strided]` must fail with "expected '… every 2nd kept (6) …'".

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_converter_readouts.py
tests/test_nd2_import_page.py tests/test_czi_import_page.py tests/test_ome_import_page.py tests/test_nd2_explode.py
tests/test_czi_explode.py tests/test_ome_explode.py`; `--ui`; the guard family. Any existing test asserting
"image(s)" in progress text is updated in the same commit, and named in the commit message.

**Docs.** ARCHITECTURE.md converters' shared section (line 10936) on the unit of progress; README's three converter
sections quote the readout.

**Review.** That every readout string is §6.13's to the character. That no remaining identifier or visible string
calls an image a plane (grep `planes_per_well`, `planes/s`, `planes_written`).

**Files.** `datasets/nd2_import/nd2_import_compute.py`, `datasets/czi_import/czi_import_compute.py`,
`datasets/ome_import/ome_import_compute.py`, `datasets/nd2_import/view.py`, `datasets/czi_import/view.py`,
`datasets/ome_import/view.py`, `datasets/czi_import/metadata_readout.py`, `datasets/core/packed_convert.py`,
`pipeline/explode_common.py`, `pipeline/nd2_explode.py`, `pipeline/czi_explode.py`, `pipeline/ome_explode.py`,
`tests/test_zstack_converter_readouts.py`, existing page tests that assert the progress text,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`. Lands after I10b.

#### I10d — A queued job and a recipe keep the plane stride and the Z choice; a recipe drops the plane pick

**Reproduce first.** A queued converter job is `asdict(params)` (`datasets/core/packed_convert.collect_spec`, line
320, tuples as lists) and is restored through `show_job` (line 378, `params_cls(**params)` with listed tuple fields
turned back into tuples), so once I10b adds `z_plane_stride` and `z_plane_indices` a queued job keeps both with no
code. A **recipe** (`services/job_recipes.py`) resets the keys in `DROPPED["converter"]` (line 88–92: `experiment`,
`timepoint_subset`) through `_drop_run_specific` (line 275), which empties a list to `[]` and anything else to `""`.
`tests/test_job_recipes.py:73–81` (`test_what_belongs_to_one_acquisition_is_left_out_and_said`) asserts the timepoint
pick is dropped and the stride kept. §8a Q30: a recipe drops the plane pick (planes are named by the acquisition, and
the next file may be shallower) and keeps the stride (a protocol setting).

**Change.**
- `services/job_recipes.py`: `DROPPED["converter"]["z_plane_indices"] = "the Z-planes picked, which each file holds
  for itself"`. Nothing else: `z_import` and `z_plane_stride` are kept by not being listed. Note on the reset value:
  `_drop_run_specific` writes `[]` for a list, which `show_job` turns into `()`, the "every plane" default; the test
  pins that, because writing `""` would reach `ConversionParams(z_plane_indices="")` and iterate a string.
- `tests/test_job_recipes.py`: the `_chain()` fixture's converter params gain `"z_import": "max_projection"`,
  `"z_plane_stride": 2`, `"z_plane_indices": [0, 2]`; the existing test asserts the pick is `[]` and the stride
  and choice are kept.

**Tests.** `tests/test_zstack_recipes.py`:
- `test_a_recipe_drops_the_plane_pick_and_says_so` — `recipe_from_chain` on a converter job with a pick: the step's
  `z_plane_indices == []`, and the recipe's notes contain the sentence above.
- `test_a_recipe_keeps_the_stride_and_the_z_choice` — `z_plane_stride == 2`, `z_import == "max_projection"`.
- `test_a_queued_job_keeps_all_three` — `collect_spec` then `show_job` on a fresh ND2 page (the real builder): the
  page's `params()` carries the same three values. Pick values `(0, 2)` rather than `(0, 1)`, so a restore that fills
  a contiguous range from a count is caught.
- `test_a_dropped_pick_restores_as_every_plane` — a recipe-made spec restored by `show_job`: `params().z_plane_indices
  == ()`.

**Wrong implementation.** Listing `z_plane_stride` in `DROPPED` beside the pick, "for symmetry with the timepoints'
pair": the stride then resets to `""`, which `show_job` passes as `ConversionParams(z_plane_stride="")`. The second
test rejects it.

**Break it.** Remove the `z_plane_indices` entry from `DROPPED["converter"]`.
`test_a_recipe_drops_the_plane_pick_and_says_so` must fail with "z_plane_indices == [0, 2], expected []".

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_recipes.py tests/test_job_recipes.py
tests/test_nd2_import_page.py`; the guard family.

**Docs.** ARCHITECTURE.md, the recipes paragraph that lists what a recipe drops. README: the recipe section's list of
dropped settings.

**Review.** That only the pick is dropped. That the reset value restores as the default.

**Files.** `services/job_recipes.py`, `tests/test_job_recipes.py`, `tests/test_zstack_recipes.py`,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`. Lands after I10b (and I6 for `z_import`).

#### I11a — Subset cuts Z-planes on a dataset that has not been analysed

**Reproduce first.**
- `SubsetFilter` (`datasets/subset/subset_compute.py:78`) has `wells`, `timepoint_labels`, `fovs`, `channels` and
  their derived sets; `axes` (line 135) is "the schema fields it needs"; `as_json` (line 140) writes four keys and
  `from_json` (line 147) is exact: `set(data) != set(names)` refuses (line 155–156). Every filter decides **which
  members** to keep (`member_matches`, line 450; `_keep_fn`, `apply_raw.py:63`); none rewrites a member.
- `copy_container_members` (`datasets/core/containers.py:350`) moves members as whole bytes (tier 1 copies an archive
  whole when nothing is filtered; tier 2 copies raw member bytes); there is no hook to transform a member.
- `execute_raw_plan` (`apply_raw.py:140`) writes `IN_PLACE_MARKER` with `plan.filt.as_json()` and removes the done
  marker when `filt.axes` (line ~218–223); `_carry_sidecars` (line 112) cuts the acquisition record with
  `filter_record_to_archives` (`util/acquisition_record.py:341`), which knows tiles, not planes.
- `raw_compute._info` (line 92) lists available timepoints, FOVs and channels from member names; planes are not in a
  name, so nothing lists them.
- **The tracker names the field `SubsetFilter.planes`.** §10.1's suffix rule puts 0-based indices under a name ending
  `_index`/`_indices`; this spec uses `plane_indices` (end list).

**Change.**
- `pipeline/zstack.py` (S1's module; this row adds to it if S1 did not): `write_stack(..., plane_indices=None)` writes
  the original indices into the TIFF's metadata (an ImageJ-style `Labels`-free JSON `ImageDescription` key
  `"aw_plane_indices"`, whatever S1 uses for `z_step_um`), and `read_plane_indices(source) -> list[int] | None`
  reads it back (`None` when absent: every plane is its own index).
- `datasets/subset/subset_compute.py`:
  - `SubsetFilter.plane_indices: frozenset[int] | None = None` (original 0-based indices to keep). `axes` is
    unchanged (planes need no schema field); a new property `cuts_planes`.
  - `as_json` writes `"plane_indices"` **only when not `None`**; `from_json` accepts the four names, or the four plus
    `plane_indices` (a sorted list of non-negative ints). So an in-place marker written before this work is still
    read exactly, and an unknown key is still refused.
  - `build_subset_plan` (line 231): `_build_raw_plan` (line 340) checks a plane is kept (the "each axis has a kept
    value" check at line 372–379 gains planes: "Tick at least one Z-plane.") and that the source holds the planes
    named (`missing_from_source`, line 406, gains planes, named by plane number).
  - `member_planes(container, name) -> list[int] | None`: the original indices a member holds
    (`read_plane_indices`, else `range(page_count)`), `None` for a 2-D member.
- `datasets/subset/raw_compute.py`: `_info` gains `"available_plane_indices"` from `dataset_z(record)` when a record
  exists (`z_plane_indices_kept` or `range(z_planes)`), else from `member_planes` of the first member of each
  channel in the first archive (bounded: one header read per channel), stated as sampled.
- `datasets/core/containers.py`: `copy_container_members(..., rewrite: Callable[[Path, str, bytes], bytes] | None =
  None)`. With `rewrite`, tier 1 (whole-archive copy) is skipped and every kept member's bytes pass through it;
  without, unchanged.
- `datasets/subset/apply_raw.py`: when `filt.cuts_planes`, `_copy_well` and `_cut_in_place` pass
  `rewrite=_cut_planes(plan)`, which for a stack member reads its planes, keeps those whose original index is in the
  filter (by `member_planes`, never by position), and writes `zstack.write_stack(..., plane_indices=kept,
  z_step_um=effective)` with `ZIP_STORED`; a 2-D member is returned unchanged (a brightfield is always kept); a stack
  left holding no kept plane is a refusal at plan time, naming the channel. Cutting a member already holding exactly
  the kept set returns its bytes unchanged, so a second identical cut is a no-op byte for byte. The done marker is
  removed when `filt.axes or filt.cuts_planes`.
- `util/acquisition_record.py`: `filter_record_to_planes(record, kept: set[int]) -> dict` sets each timepoint's
  `z_plane_indices_kept` (intersection with what it held; `None` stays meaning "all"), and recomputes `z_step_um` /
  `z_step_reason` through `effective_z_step` from `z_step_acquired_um` (I10b defines that rule in
  `util/acquisition_record.py`, since `util/` may not import `pipeline`). `_carry_sidecars` applies it after `filter_record_to_archives`.

**Tests.** `tests/test_zstack_subset_raw.py`, on a raw dataset built with `zstack.write_stack` members (2 wells, GFP 6
planes filled `10 * index + 1`, BF 2-D), and a record with `z_step_acquired_um=0.3`:
- `test_cutting_keeps_the_named_planes_by_original_index` — keep `{1, 3, 5}`: each GFP member has 3 pages equal to
  source planes 1, 3, 5; `read_plane_indices == [1, 3, 5]`; BF members byte-identical.
- `test_cutting_a_cut_stack_again_changes_nothing` — subset the result with `{1, 3, 5}` again: archives byte-identical.
  Then with `{3, 5}`: pages equal source planes 3 and 5 (by original index; a positional cut would keep source 3 and
  5's *positions* 3 and 5, which do not exist, or 5 and nothing).
- `test_the_record_follows` — `z_plane_indices_kept == [1, 3, 5]`, `z_step_um == 0.6`; keep `{1, 2, 5}` →
  `z_step_um is None` and `z_step_reason` names planes 2, 3, 6.
- `test_an_old_in_place_marker_still_reads` — `from_json` of a four-key dict returns the same filter; a five-key dict
  with a bad `plane_indices` returns `None`.
- `test_an_interrupted_in_place_plane_cut_finishes` — the in-place path with the marker left behind, resumed.
- `test_a_plane_the_source_lacks_is_refused_by_number` — keep `{7}` on a 6-plane source: "plane 8".

**Wrong implementation.** Selecting pages by position (`stack[sorted(kept)]`) instead of by stored original index:
the first cut is right, so every single-cut test passes, and the second cut of `{3, 5}` reads positions 3 and 5 of a
3-page stack. `test_cutting_a_cut_stack_again_changes_nothing` rejects it. A second wrong one: always writing
`plane_indices` into `as_json`, which turns every older in-place marker unreadable.

**Break it.** In `_cut_planes`, replace the index lookup with `stack[sorted(kept)]`.
`test_cutting_a_cut_stack_again_changes_nothing` must fail with "IndexError" caught as a failed subset, or with
"plane 2 holds source plane 5"; the test asserts the latter on a fixture where the positional read is in range
(keep `{0, 2}` of the `{1, 3, 5}` cut).

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_subset_raw.py` and every fast-lane
`tests/test_subset_*.py` and `tests/test_containers*.py`; the guard family.

**Docs.** ARCHITECTURE.md §6b **Subset / Split Dataset** (line 21917) and **Editing in place** (line 21956): plane
cuts, the rewrite hook, recorded original indices, the marker's optional key. README: Subset's section (strings in
I11c).

**Review.** That planes are selected by stored index. That a 2-D member is never rewritten. That tier 1 is skipped
only with a rewrite. That an old marker reads.

**Files.** `pipeline/zstack.py` (only the two section-I helpers, if S1 lacks them), `datasets/subset/subset_compute.py`,
`datasets/subset/raw_compute.py`, `datasets/subset/apply_raw.py`, `datasets/core/containers.py`,
`util/acquisition_record.py`, `tests/test_zstack_subset_raw.py`,
`_Docs/Markdowns/ARCHITECTURE.md`. Lands after S1, I5 and I10b.

#### I11b — Subset refuses to cut Z-planes from an analysed dataset, and says why

**Reproduce first.** `build_subset_plan` (`subset_compute.py:231`) sends an in-only source to `_build_raw_plan` and
refuses, for an analysed one, editing in place (line 245–249), channels (line 250–253) and FOVs when nanowell tables
exist (line 257–262). After I11a a filter can carry `plane_indices`, and nothing stops an analysed dataset from
having its input stacks cut under measurement tables computed from every plane. §8a Q28 rules it refused. Filtering
per-plane results is deferred with section L, so `datasets/subset/apply.py` and `datasets/core/inclusion_carry.py`
(both in the tracker's file list) **need no change**: the refusal is at plan time, before either runs.

**Change.**
- `datasets/subset/subset_compute.py`: in `build_subset_plan`, after the channels refusal, `if filt.cuts_planes:`
  raise `SubsetError(analysed_plane_refusal(info))`, where `analysed_plane_refusal(info) -> str` reads the `z` block
  (P3) and writes §6.13's sentence: "These results were measured on {what}. Planes cannot be removed from under them.
  Subset the unanalysed dataset, or re-run after cutting." `{what}` by handling, with planes as numbers
  (`zstack.plane_number`) over `range_index` (else `1` to `planes_total`):
  - `max` / `mean`: "a max projection of planes 1 to 11" / "a mean projection of planes 1 to 11"
  - `best_focus`: "the best-focus plane of planes 1 to 11"
  - `plane`: "plane 3"
  - `volume`: "as a whole volume" replaces "on …" ("These results were measured as a whole volume.")
  - `handling None` with `page0_wells`: "the first plane of each stack (earlier version)"
  - `handling None` otherwise (2-D input, or analysed before this work): "one plane per image"
  - a `step_every` > 1 appends ", every 2nd" after the range.
  The same check runs in `missing_from_source`'s queue path (I11c), so a queued job is refused the same way.

**Tests.** `tests/test_zstack_subset_analysed.py`, on an analysed fixture dataset (the one the existing
`test_subset_*` analysed tests build, with a `z` block written into its `pipeline_info.json`):
- `test_cutting_planes_from_an_analysed_dataset_is_refused` parametrised over the seven handlings, each asserting
  the whole sentence.
- `test_other_cuts_are_unaffected` — the same dataset subset by wells with `plane_indices=None` plans as today.
- `test_the_raw_path_is_not_refused` — an in-only dataset with a plane cut plans (I11a's path).

**Wrong implementation.** Refusing only when the `z` block's handling is not `None` ("no Z handling, nothing to
protect"): a dataset analysed before this work on page 0 of its stacks, or one whose `z` block is absent, would have
its stacks cut under its tables. The `handling None` cases reject it.

**Break it.** Guard the refusal with `if filt.cuts_planes and info.get("z", {}).get("handling"):`.
`test_cutting_planes_from_an_analysed_dataset_is_refused[legacy]` must fail with "DID NOT RAISE SubsetError".

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_subset_analysed.py` and the fast-lane
`tests/test_subset_*.py`; the guard family.

**Docs.** ARCHITECTURE.md §6b **Subset / Split Dataset** (line 21917): the refusal and why. README: Subset's list of
what an analysed dataset can be cut by.

**Review.** That the sentence is §6.13's. That planes are numbers. That `apply.py` and `inclusion_carry.py` are
untouched.

**Files.** `datasets/subset/subset_compute.py`, `tests/test_zstack_subset_analysed.py`, `_Docs/Markdowns/ARCHITECTURE.md`,
`_Docs/Markdowns/README_WellViewer.md`. Lands after I11a and P3.

#### I11c — Subset's page and queue: the Z-planes list, the run gate, the in-place warning, the job spec, and the pending-input hint

**Reproduce first.** `datasets/subset/view.py` builds Timepoints, FOVs and Channels as a heading, a hint label and a
`FlowLayout` of checkboxes (lines 190–218), with hint constants at lines 59–76 (`_TP_PICK_SOURCE`, `_TP_UNKNOWN`,
`_ONLY_THESE_TIMEPOINTS`, `_IN_PLACE_WARNING` naming "well, timepoint, FOV and channel"). The blurb (line 160–162)
says "chosen wells, timepoints and/or FOVs … Timepoints keep their original hours; nothing is relabelled." The run
gate is `_refresh_run_enabled` (line 803). The controller builds the filter in `_launch` (`controller.py:69–77`),
the job spec in `collect_spec` (line 123; keys `timepoint_labels`, `fovs`, `channels`), restores it in `show_job`
(line 145), and `start_from_queue` (line 162) refuses a job naming what its source lacks through
`missing_from_source` (`subset_compute.py:406`). `datasets/job_queue/projection.Projection` (line 43) carries wells,
timepoints, FOVs and a layout for a pending input. **The tracker lists `projection.py`; this spec leaves it
unchanged**: no queued job's output depth is knowable before it runs (a converter's depth is the source file's, read
when the job starts), so a projected plane list would be a guess. The page says that instead, the way `_TP_UNKNOWN`
does.

**Change.**
- `datasets/subset/view.py`:
  - A `Z-planes` section after FOVs, same construction: heading `Z-planes`, hint `_Z_PICK_SOURCE = "Pick a source
    dataset to preview Z-planes."`, a `FlowLayout` of checkboxes labelled by plane number with the index as data.
    Shown only when the source lists more than one plane (`available_plane_indices`, I11a); hidden for a 2-D source.
    On an analysed source with stacks the checkboxes are not built and the hint is I11b's refusal sentence, so the
    reason is on the page before anything is pressed. On a pending input: `_Z_UNKNOWN = "All Z-planes — how many the
    earlier job writes is known only when it runs."` and no checkboxes (a restored selection is kept and listed as
    for timepoints, `_ONLY_THESE_PLANES`, with plane numbers).
  - API: `available_plane_indices()`, `selected_plane_indices()`, `all_planes_selected()`,
    `set_selected_plane_indices(indices | None)`.
  - `_refresh_run_enabled`: none ticked blocks the run with "Tick at least one Z-plane." (the timepoints' gate shape).
  - `_IN_PLACE_WARNING` becomes "… removes every unticked well, timepoint, FOV, channel and Z-plane from this
    dataset's own archives. …".
  - Blurb: "Copy a filtered slice of a dataset — chosen wells, timepoints, FOVs and/or Z-planes — into a new folder,
    leaving the source untouched. Timepoints keep their original hours and planes their original numbers; nothing is
    relabelled."
- `datasets/subset/controller.py`: `_launch` passes `plane_indices=None if all_planes_selected() else
  frozenset(selected_plane_indices())`; `collect_spec` adds `"plane_indices"` (a sorted list or `None`);
  `show_job` calls `set_selected_plane_indices(spec.get("plane_indices"))` (absent in an older spec → `None`, all);
  `start_from_queue` passes `plane_indices` / `source_plane_indices` to `missing_from_source`, which gains them
  (phrase: "Z-planes 7, 8 (the source has planes 1 to 6)"), and refuses an analysed source with a plane cut with
  I11b's sentence.
- `datasets/subset/subset_compute.missing_from_source`: the two keyword arguments, plane numbers in the phrase.

**Tests.** `tests/test_zstack_subset_page.py`, through the page's real builder and controller:
- `test_the_planes_section_appears_for_a_stacked_source_only` — raw 2-D source: hidden; raw 6-plane source: six
  checkboxes labelled `1` … `6`.
- `test_unticking_a_plane_reaches_the_filter` — untick the box labelled `2` by clicking it, press Subset with the
  worker stubbed at its constructor: the `SubsetFilter` it received has `plane_indices == frozenset({0, 2, 3, 4,
  5})`. Asserting the filter the worker got, not the page's getter, is the boundary (§7.4 #1).
- `test_none_ticked_blocks_the_run` — the run button disabled, the reason text exact.
- `test_an_analysed_source_states_the_refusal` — the hint reads I11b's sentence; no checkboxes.
- `test_a_pending_input_says_planes_are_unknown` — `set_pending_inputs` with a projection: the hint is `_Z_UNKNOWN`.
- `test_the_job_spec_round_trips` and `test_an_older_spec_without_planes_restores_all`.
- `test_a_queued_job_naming_planes_its_input_lacks_is_refused` — spec `plane_indices=[6, 7]`, source of 6 planes:
  the refusal names "Z-planes 7, 8".
- `test_the_blurb_and_warning` — the two strings exact.

**Wrong implementation.** Building `plane_indices` from the checkbox **labels** (`int(box.text())`): every page
test that reads labels passes, and the filter holds plane numbers, cutting the wrong planes by one.
`test_unticking_a_plane_reaches_the_filter` rejects it because it asserts the indices the worker received.

**Break it.** In `_launch`, build `plane_indices` from `int(box.text())`.
`test_unticking_a_plane_reaches_the_filter` must fail with "filter kept {1, 3, 4, 5, 6}, expected {0, 2, 3, 4, 5}".

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_subset_page.py` and the fast-lane
`tests/test_subset_*.py` page and queue tests; `ALLWELL_TEST_WORKERS=1 scripts/test.sh --ui`; the guard family. The
section appears only once a stacked source is chosen, which the every-page render test never does (§7.10 #1): the
page test measures it at phone width.

**Docs.** ARCHITECTURE.md §6b **Subset / Split Dataset** (line 21917): the Z-planes section and its job key.
README: Subset's section gains `Z-planes`.

**Review.** That indices, not numbers, travel in the filter and the spec. That an older spec restores as all. That
`projection.py` was left alone and the hint says why.

**Files.** `datasets/subset/view.py`, `datasets/subset/controller.py`, `datasets/subset/subset_compute.py`
(`missing_from_source` only), `tests/test_zstack_subset_page.py`, `_Docs/Markdowns/ARCHITECTURE.md`,
`_Docs/Markdowns/README_WellViewer.md`. Lands after I11a and I11b. Shares `subset_compute.py` with them, so it is
serialised after both.

#### I12a — Concatenate: the Z step joins the scale warning, depth differences warn, raw depth is read, and the merged record carries both

**Reproduce first.**
- `scale_warning` (`concatenate_compute.py:511`) compares dataset 1's last timepoint's `pixel_size_um` with dataset
  2's first, from the acquisition records, with a 1% tolerance, and returns one sentence; `gap_preview` (line 696)
  joins it into `GapPreview.warning` (line 720); `MergePlan.scale_warning` (line 868) carries it to the run, where
  `apply.py:836–842` and `in_place.py:406` emit it as a "Note:". There is no Z in any of it.
- Analysed pairs are checked by `check_compatible` (line 213, through I8's measurement key after I8); raw pairs by
  `raw_dataset.check_raw_compatible` (`RAW_COMPAT_KEYS = ("separator", "schema_fields")`, line 36), which cannot see
  depth because it is not in a name. §8a Q29: raw datasets of different depth are joined, with a warning naming both.
- `util/acquisition_record.concatenate_records` (line 423) keeps each timepoint's metadata, so once I5 puts the Z
  keys there the merged record carries both datasets' Z records **by construction**; the row's part is the test.
- The merged analysed `pipeline_info.json` is `MergePlan.merged_info`; its `z` block, after P3, is dataset 1's,
  which misdescribes dataset 2's timepoints if their ranges differ.
- **The tracker's file list omits `datasets/concatenate/view.py`**, which is where the per-source line is shown.

**Change.**
- `datasets/concatenate/concatenate_compute.py`:
  - `z_summary(ds: DatasetPaths, info: dict) -> str`, defined in `datasets/core/dataset_paths.py` beside I8's
    `z_measurement` because Merge Plates needs it too (I12b) and one tool may not import another — one line per source in §6.13's words: `11 Z-planes, 0.5 µm
    apart, measured on max projection` (the last clause only for an analysed dataset, through I8's
    `z_measurement_phrase`; "Z step not recorded" when the step is `None`). Depth and step from `dataset_z(record)`
    (I5); a dataset with no record reads its depth from the first stack member's page count (one header) and says
    "(read from the images)". `""` for a dataset with no stacks.
  - `z_warnings(ds1, ds2, info1, info2) -> tuple[str, ...]`: `Z step differs: 0.5 µm in dataset 1, 1 µm in dataset
    2.` (dataset 1's last timepoint against dataset 2's first, the same pair and 1% tolerance as `scale_warning`), and
    `Dataset 1 has 11 Z-planes and dataset 2 has 9.` (kept planes, so a cut dataset compares by what it holds). Both
    for analysed and raw pairs; for a raw pair this is §8a Q29's warning, and the pair is joined.
  - `GapPreview` gains `z_lines: tuple[str, str]` and its `warning` joins the Z warnings after the scale one.
    `MergePlan` gains `z_warnings: tuple[str, ...]`, filled in `plan_pair` (line 935).
  - `merged_info`'s `z` block: dataset 1's, with each field that differs from dataset 2's (`planes_total`,
    `plane_indices`, `range_index`, `step_every`, `z_step_um`) set to `None`, so the merged sidecar never claims one
    dataset's range for the other's timepoints. (The measurement key cannot differ; I8 refused that.)
- `datasets/concatenate/apply.py` (notes at 836–842) and `in_place.py` (line 406): emit each `z_warnings` entry as a
  "Note:".
- `datasets/concatenate/view.py`: under the two dataset rows, a help label showing `Dataset 1: <z_lines[0]>` and
  `Dataset 2: <z_lines[1]>`, hidden when both are empty; the warnings arrive through the existing gap-hint path
  (line 524–539).

**Tests.** `tests/test_zstack_concatenate.py`, on fixture datasets with acquisition records carrying I5's keys:
- `test_the_z_step_difference_is_warned` — steps 0.5 and 1.0: the warning exact; steps 0.5 and 0.502: none.
- `test_a_depth_difference_is_warned_and_raw_pairs_join` — raw pair, 11 and 9 planes: `plan_pair` succeeds and
  `z_warnings` holds the depth sentence exactly.
- `test_the_per_source_lines` — analysed max over 11 planes at 0.5 µm: `11 Z-planes, 0.5 µm apart, measured on max
  projection`; a raw dataset without a record: the "(read from the images)" form.
- `test_the_merged_record_carries_both_z_records` — after the run, the merged record's timepoints from dataset 1 say
  11 planes and those from dataset 2 say 9.
- `test_the_merged_sidecar_does_not_claim_one_range` — ranges `[0, 10]` and `[0, 8]`: merged `z.range_index is None`,
  `z.handling == "max"`.
- `test_the_notes_are_logged` — the run's log holds both notes.
- `test_the_page_shows_both_lines` — through the page's real builder, with two datasets set.

**Wrong implementation.** Comparing dataset 1's **first** timepoint with dataset 2's first (the obvious "compare the
two records"): on a dataset 1 whose step changed mid-timelapse it warns about a difference that is not at the join,
or misses one that is. The fixture gives dataset 1 steps 1.0 then 0.5 across its two timepoints and dataset 2 0.5:
no warning is right, and the wrong implementation warns.

**Break it.** In `z_warnings`, take dataset 1's first timepoint. `test_the_z_step_difference_is_warned[changed-mid-
timelapse]` must fail with "warned 'Z step differs: 1 µm in dataset 1, 0.5 µm in dataset 2.' at a join where both are
0.5 µm".

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_concatenate.py` and the fast-lane
`tests/test_concatenate_*.py`; `--ui`; the guard family.

**Docs.** ARCHITECTURE.md §6b **Concatenate Datasets** (line 20695): the Z warnings, the raw depth read, the merged
sidecar's `z` block. README: Concatenate's section quotes the per-source line and the two warnings.

**Review.** That raw pairs of different depth join. That the join compares dataset 1's last with dataset 2's first.
That the merged `z` block nulls only fields that differ.

**Files.** `datasets/core/dataset_paths.py` (`z_summary`), `datasets/concatenate/concatenate_compute.py`, `datasets/concatenate/apply.py`,
`datasets/concatenate/in_place.py`, `datasets/concatenate/view.py`, `tests/test_zstack_concatenate.py`,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`. Lands after I5 and I8.

#### I12b — Merge Plates: the Z step is calibration, a depth difference warns, and the page states each source's Z before the run

**Reproduce first.**
- `util/acquisition_record.merge_plate_records` (line 375) refuses **any** per-timepoint key that differs between
  the two records other than `source_timepoint_index`: a difference confined to `_CALIBRATION_KEYS` (line 372:
  pixel_size_um, tile_size_px, objective, declared_overlap_percent) gets the calibration sentence, anything else
  "acquisition metadata conflicts at …: … Use Concatenate for successive acquisitions of the same wells." It is
  called at plan time (`merge_plates_compute.py:513`), so its refusal is the plan's.
- **Consequence the tracker does not state:** the moment I5 adds `z_planes`, `z_import` and `z_plane_indices_kept`
  per timepoint, two plates of 11 and 9 planes, or one kept and one projected, are refused by that generic branch
  with a message telling the user to use Concatenate, which is wrong advice for two plates. So "differing plane count
  warns" requires exempting those keys from the conflict, not only adding a warning.
- `_calibration_conflict` (`merge_plates_compute.py:315`) compares the sidecars' `acquisition` blocks whole, so if
  S4 or P3 puts the Z step in that block it is already compared; if not, the records' comparison is what sees it.
- The page's preview is `_update_status_preview` (`merge_plates/view.py:294`): wells and a headline, nothing about Z.

**Change.**
- `util/acquisition_record.py`:
  - `_CALIBRATION_KEYS` gains `z_step_um` and `z_step_acquired_um` (a different spacing is a different calibration;
    the merged record can state one per timepoint).
  - `_Z_RECORD_KEYS = frozenset({"z_planes", "z_planes_by_channel", "z_import", "z_plane_indices_kept",
    "z_step_reason"})`, excluded from the conflict. In the merged timepoint metadata each of them that differs is set
    to `None` (unknown for the merged plate as a whole); `source_records` (already kept at line ~403) holds both
    originals, so nothing is lost.
  - `z_record_differences(first, second) -> list[str]`: the sentences the plan shows, in dataset terms:
    `Dataset 1 has 11 Z-planes and dataset 2 has 9.` (§6.13's Concatenate wording, reused), and, when `z_import`
    differs, "Dataset 1's stacks were kept and dataset 2's were max-projected at import, so dataset 2's wells will
    be measured on projections whatever Analyze is asked."
- `datasets/merge_plates/merge_plates_compute.py`: `PlateMergePlan.z_warning: str | None`, set from
  `z_record_differences` in `build_plate_merge_plan` (beside `merge_plate_records` at line 513) and joined into the
  run's notes where `timepoint_warning` and `blocks_warning` are emitted. Measurement differences of analysed plates
  are refused by I8's `check_compatible` (line 404).
- `datasets/merge_plates/view.py`: `_update_status_preview` adds, under the headline, `Dataset 1: <z_summary>` and
  `Dataset 2: <z_summary>` (I12a's `dataset_paths.z_summary`, which includes the handling for an analysed dataset),
  and the `z_warning` in the attention tone, before the run.

**Tests.** `tests/test_zstack_merge_plates.py`:
- `test_a_z_step_difference_is_a_calibration_conflict` — records identical but `z_step_um` 0.5 and 1.0 at one
  timepoint: the calibration sentence, naming `z_step_um`.
- `test_a_depth_difference_merges_and_warns` — 11 and 9 planes: the plan builds, `z_warning` is the depth sentence,
  the merged record's timepoint has `z_planes is None` and `source_records[0]` says 11. This test fails at HEAD +
  I5 without this row, with the "Use Concatenate" message, which is the defect.
- `test_kept_and_projected_merge_and_warn` — the `z_import` sentence exact.
- `test_identical_z_records_merge_silently` — no warning, merged values kept, not nulled.
- `test_the_page_states_each_source` — through the page's real builder: both lines and the warning shown.

**Wrong implementation.** Adding the Z keys to `_CALIBRATION_KEYS` wholesale: two plates of different depth are then
refused as a calibration conflict, the opposite of the row. `test_a_depth_difference_merges_and_warns` rejects it.
A second wrong one: keeping dataset 1's `z_planes` in the merged timepoint, which states 11 planes for wells that
hold 9.

**Break it.** Drop `"z_planes"` from `_Z_RECORD_KEYS`. `test_a_depth_difference_merges_and_warns` must fail with
`MergePlatesError: Merge Plates: acquisition metadata conflicts at '0h': z_planes`.

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_merge_plates.py` and the fast-lane
`tests/test_merge_plates_*.py` and `tests/test_acquisition_record*.py`; `--ui`; the guard family.

**Docs.** ARCHITECTURE.md §6b **Merge Plates** (line 22426): which Z differences refuse and which warn, and the
nulled merged keys. README: Merge Plates' section.

**Review.** That the step refuses and the depth warns. That `source_records` keeps both. That the warning names
datasets in the page's words.

**Files.** `util/acquisition_record.py`, `datasets/merge_plates/merge_plates_compute.py`, `datasets/merge_plates/view.py`,
`tests/test_zstack_merge_plates.py`, `_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`. Lands
after I5, I8 and I12a (for `z_summary`). Shares `util/acquisition_record.py` with I5, I10b and I11a.

#### I13a — Validate: short stacks against the recorded depth, the Z record against disk, a bounded probe, and no automatic repair of Z

**Reproduce first.**
- `_member_names` (`validate_compute.py:309`) lists names only; `_scan_one_well` (line 747) diffs intent (names in
  the input container) against done (CSV rows, out archives) and emits `missing_fov_tp`-style findings;
  `_scan_wells` (line 910) runs it on a thread pool; `build_report` (line 1095) assembles the report;
  `_acquisition_findings` (line 1175) checks the record against archive **names**. Nothing opens a member, so a
  member holding 9 planes where the record says 11 passes every check; it is a §7 "complete-looking" dataset.
- `Finding(severity, code, message, well)` (line 97). The dashboard (`datasets/validate/dashboard.py`) colours wells
  by `set_well_state` (line 65) and its tooltip (line 100) states the missing pair count.
- `apply_repairs` (`datasets/validate/apply.py:110`) rebuilds `available_timepoints` / `available_fovs` from disk
  (line 138–152). The row's "the Z record is never repaired automatically" means no repair touches the record's Z
  keys or the `z` block, even though Validate now measures both.
- **§6.13's Validate string `A03 FOV 2, 4 h: 9 of 11 Z-planes` omits the channel**, while the row asks for a finding
  per well, field, timepoint **and channel**, and channels routinely differ in depth (I3). This spec adds the channel:
  `A03 FOV 2, 4 h, GFP: 9 of 11 Z-planes`, and records the disagreement at the end.
- Cost: reading a page count means opening the member. For a `ZIP_STORED` member (every converter's archives,
  `nd2_explode.py:315`, and I7's stacks) `zipfile` seeks without decompressing, so tifffile reads the IFD chain only:
  a few KB per member. For a deflated member, seeking means decompressing from the start, i.e. the whole member.

**Change.**
- `datasets/validate/validate_compute.py`:
  - `SHORT_STACK_DEFLATED_PROBES = 64`: the most deflated members probed per dataset.
  - `_member_depths(container, names) -> dict[str, int | None]`: page count per stack-capable member through
    `zstack.page_count` on the open member; stored members all; deflated members up to the remaining budget (shared
    across wells through a lock-guarded counter passed into `_scan_one_well`); `None` for a member not probed.
  - `_expected_depth(record, z_block, channel, timepoint)`: the record's per-timepoint `z_planes_by_channel[channel]`,
    else its `z_planes` (narrowed by `z_plane_indices_kept` when set: the expected depth of a cut dataset is the kept
    count), else the channel's modal probed depth, which the finding then says is inferred ("expected 11, the most
    common depth for GFP; no Z record").
  - In `_scan_one_well`: for each probed member shallower than expected, a `warning` finding `short_stack`, message
    `A03 FOV 2, 4 h, GFP: 9 of 11 Z-planes`, `well="A03"`. One finding per member; `WellReport` gains
    `short_stacks: int`.
  - `_z_record_findings(root, record, depths)`: `error` `z_record_mismatch` when probed depths exceed the record's
    `z_planes` or a recorded "kept" dataset holds only 2-D members ("The record says 11 Z-planes were kept; the
    archives hold one plane per image."); `info` `z_probe_coverage` stating the cost honestly when any member was
    not probed: "Checked the depth of 1,280 of 5,280 images; the rest are compressed and were not opened."
  - `build_report` collects both.
- `datasets/validate/dashboard.py`: the tooltip appends "· 3 short Z-stacks" for a well with `short_stacks > 0`, and
  the well is marked `!` (the existing `_NEEDS_ATTENTION` marker) through a new state `short_stack` only if the well
  is otherwise complete; a partial well stays partial. `_WELL_STATES` and `_well_color` gain the state (`warn`).
- `datasets/validate/apply.py`: `apply_repairs` is unchanged in behaviour; a docstring line and a test pin that it
  never writes the record's Z keys or the `z` block, and the page lists `short_stack` and `z_record_mismatch` among
  findings it does not repair ("Re-convert or re-zip the source; Validate does not invent planes").

**Tests.** `tests/test_zstack_validate.py`, on a raw dataset of `write_stack` members stored (`ZIP_STORED`) with a
record saying `z_planes=11`, GFP 11 planes and BF 2-D (`z_planes_by_channel` says so), and one GFP member at A03, FOV 2,
4 h written with 9 planes:
- `test_a_short_stack_is_found_with_its_coordinates` — exactly one `short_stack` finding, message exact, well A03.
  BF members produce none (rejects an implementation comparing every channel to `z_planes`).
- `test_a_cut_dataset_expects_its_kept_count` — record `z_plane_indices_kept=[0, 2, 4]` and members of 3 planes: no
  finding.
- `test_without_a_record_the_depth_is_inferred_and_said` — the message includes "the most common depth".
- `test_a_kept_record_over_two_d_archives_is_a_mismatch` — `z_record_mismatch`, error.
- `test_the_deflated_probe_is_bounded_and_stated` — 100 deflated members, cap patched to 10: `zstack.page_count`
  called 10 times (spy), and the coverage finding says "10 of 100".
- `test_stored_members_are_all_probed` — 100 stored members: 100 calls, no coverage finding.
- `test_repairs_never_touch_z` — run `apply_repairs` on a dataset with a mismatch: the record file and the `z` block
  are byte-identical after.
- `test_the_dashboard_marks_a_short_well` — through the page's real builder: tooltip text and marker.

**Wrong implementation.** Expecting every member to have `z_planes` pages: the GFP case passes and every brightfield
member is reported short, burying the one real finding under hundreds. The BF half of the first test rejects it.
A second: probing every deflated member, which is correct and unbounded (a full decompression of the plate); the
spy test rejects it.

**Break it.** In `_expected_depth`, ignore `z_planes_by_channel`. `test_a_short_stack_is_found_with_its_coordinates`
must fail with "expected 1 short_stack finding, got N", N being one more than the fixture's BF member count.

**Run.** `ruff check .`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_validate.py` and the fast-lane
`tests/test_validate*.py`; `--ui`; the guard family.

**Docs.** ARCHITECTURE.md §6b **Validate & Repair Dataset** (line 21051): the probe, its bound and why stored members
are cheap, and the findings Validate does not repair. README: Validate's findings list.

**Review.** That the probe cap is shared across the thread pool. That the coverage is stated. That repairs never
write Z. That the message carries the channel.

**Files.** `datasets/validate/validate_compute.py`, `datasets/validate/dashboard.py`, `datasets/validate/apply.py`
(docstring only), `datasets/validate/controller.py` (passing `short_stacks` to the dashboard), `tests/test_zstack_validate.py`,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`. Lands after I5, I8 (shares
`validate_compute.py`), P3 and S1.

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

### 10.7 Section R (with N9 and G3)

Written against HEAD `3ea9067` on `claude/kind-hypatia-zqnzam`; every file:line below is as of that commit, and a
worker re-reads the site before editing because earlier rows (S1, H1, H7, P3, P8) will have moved lines by the time
this section is worked. Names follow §10.1 and the section-P specification (`pipeline.io.load_2d_reduced`,
`ReducedFrame`, `pipeline/zstack_record.read_z_block`, `pipeline.field_quality_record.FOCUS_PLANE_KEY` and
`focus_planes`, the field-record keys `z_planes` and `phase_plane_index`, triage kind `KIND_FOCUS_EDGE`). Where this
section needs a name neither rules, it proposes one and lists it at the end.

Every row below shares one **Run** baseline, stated once here and referred to as "the baseline":

- the guard family of CLAUDE.md §2 as a set (`test_optional_returns_declared`, `test_no_unbound_names`,
  `test_no_silent_except`, `test_safe_helpers_used_right`, `test_architecture_contracts`, `test_layering`,
  `test_guardrails`, `test_complexity_ratchet`, `test_monolith_budgets`, `test_stale_app_attrs`,
  `test_doc_version_sync`, `test_ctx_app_burndown`), plus `tests/test_image_repo_bypass.py` and
  `tests/test_one_image_reader.py` (H7) for any row that touches a reader;
- `ruff check .`;
- the files `python scripts/lane_needed.py fast` selects for the change;
- always through `scripts/test.sh` with `ALLWELL_TEST_WORKERS=1`, because workers share the container (§6.1 #8);
  never a bare `pytest`. A full-app file (`loaded_app`, `viewer_app`, `image_table_app`) is run alone with
  `-m ""`, at most two files per invocation.

A fixture rule shared by every row: a stack fixture is written with
`tifffile.imwrite(path, arr, photometric="minisblack", metadata={"axes": "ZYX"})` — without it tifffile writes a
`(3, H, W)` array as planar RGB and the test measures a colour image (H1). Plane *k* of every fixture holds a value
that names it (10·(k+1) in a disc, a different background per plane) so that every wrong plane, and a max, a mean
and page 0, give different numbers. A depth of 5 or more is used wherever "first", "middle", "last", "max" and
"mean" must all differ.

#### R1 — The decode door takes a Z view; the cache is keyed on it; `dataset_dims` offers the plane list

Must land first: **S1** (`pipeline.zstack.read_stack`, `read_plane`, `reduce_stack`, `page_count`,
`plane_number`), **H1** (`colour_or_stack`, and Review decoding a stack to plane 0 until this row), **H7** (the
roster in `tests/test_one_image_reader.py::ALLOWED`, from which this row removes
`review/data/zip_members.py::open_imgref_as_array`), **P3** (the `z` block reaches `pipeline_info` through the
`read_pipeline_info` whitelist, and `pipeline.field_quality_record.focus_planes`), and **M1** (the measured decode
cost of one plane from a deflated zip member; see Change point 4). The tracker lists S1, H1, M1; H7 and P3 are added
because this row edits H7's roster and reads P3's keys.

**Reproduce first.**

1. Every image Review shows is decoded by one function: `review/data/image_repository.py:89–104`
   `ImageRepository.array(ref, *, greyscale=False)` → `review/data/image_discovery.py:284–315`
   `open_imgref_as_array(ref, greyscale)` (cached in `_DECODED_CACHE`/`_DECODE_CACHE`, class `_DecodedArrayCache`
   at 196–255, key `(ref.full_path_str, bool(greyscale), mtime_ns)`) → `review/data/zip_members.py:318–410`
   `open_imgref_as_array`, which calls `tifffile.imread` (354) and then `while arr.ndim > 3: arr = arr[0]`
   (355–356), moves a leading axis of length 1, 3 or 4 to the end (357–358) and, when `greyscale`, means over the
   last axis (359–361). On today's tree a 3-page `ZYX` member is therefore read as a 3-channel colour image and
   greyscaled to the **mean of the three planes** — not page 0, and not what the run measured. After H1 it is page
   0. Show it with a scratchpad script: write a 3-page minisblack member holding 10, 20, 30, call
   `ImageRepository.array(ImgRef(disk_path=p), greyscale=True)`, print the mean (20.0 today, 10.0 after H1).
2. Nothing in the door can ask for a plane: the signature has no Z argument and the cache key has no Z element, so
   two views of one member would collide in the cache even if a caller could ask.
3. `review/data/frame_load.py:447–557` `load_frame_array(ctx, cache, well, chan_upper, tp, fov, *, use_tophat,
   raw_fallbacks, scan_misses, partial_scans, decode_errors)` decodes at 546–550 with
   `open_imgref_as_array(ref, greyscale=not is_nuc_seg)`. It is the door for Tracking, the Image Table, the Cell
   Browser and the Scatter cell popup. The phase channel is served from the raw member (508–514), which under
   `--phase_output reference` is the input stack itself (section P, P2 Reproduce point 6). The mask path
   `load_mask_array` (603–649) is 2-D in stage 1 and does not change.
4. `review/data/dataset_dims.py` (169 lines) offers channels, timepoints (142), FOVs (156) and wells; no plane list.
5. The pixel share of the memory budget is `review/data/memory_budget.py:47` `SHARES["pixels"] = 0.10`;
   `_DecodedArrayCache.put` skips an array larger than the whole budget. A 2048×2048×11 `uint16` stack is 92 MiB,
   inside the 512 MiB floor, so the existing share holds a few stacks; the tracker's listing of
   `memory_budget.py` is therefore probably not needed (contradiction at the end) unless M1 says otherwise.

**Change.**

1. `review/domain/z_view.py` (new, Qt-free; §10.1 rules the module and `ZView`):
   - `ZView` exactly as §10.1: frozen dataclass `(kind: Literal["measured", "plane", "max", "mean"],
     plane_index: int | None = None)`, `ZView.MEASURED = ZView("measured")`; `__post_init__` refuses
     `kind == "plane"` without an index and any other kind with one.
   - `ZRead` (proposed, unruled): the concrete, hashable read the door performs — frozen dataclass
     `(kind: Literal["plane", "max", "mean"], plane_index: int | None = None, planes: tuple[int, ...] | None =
     None)`. `ZRead("plane", 0)` is page 0. `planes=None` under max/mean means every plane in the member.
   - `resolve(view: ZView, *, z_block: dict, field_record: dict | None, phase: bool, well: str) -> ZRead`
     (proposed): `plane` → `ZRead("plane", view.plane_index)`; `max`/`mean` → `ZRead(kind)` over every plane in
     the file (§6.5: the display projections are of the file, not of the run's range); `measured` →
     - `z_block["handling"] is None`, or `well in z_block.get("page0_wells", [])` → `ZRead("plane", 0)`;
     - `"plane"` → `ZRead("plane", z_block["plane_index"])`;
     - `"best_focus"` → the field record's `best_focus_plane_index` (`FOCUS_PLANE_KEY`), or its
       `phase_plane_index` when `phase`; a field with no record → `ZRead("plane", 0)` **and** the caller is told
       (the returned value carries no flag; `resolve` returns `None` instead, and the caller shows the
       `missing_frame_note` route with the sentence `No best-focus plane is recorded for this field.` — never a
       silent page 0, CLAUDE.md §7);
     - `"max"`/`"mean"` → `ZRead(handling, planes=tuple(z_block["plane_indices"]))`, except `phase`, which takes
       `ZRead("plane", field_record["phase_plane_index"])` (§8 Q9, P2 point 2);
     - `"volume"` is stage 2 (§6.14) and raises `NotImplementedError` naming V-rows, so a stage-2 block reaching
       stage-1 code fails loudly.
2. `review/data/zip_members.py:318` `open_imgref_as_array(ref, greyscale, z: ZRead | None = None)`: when the member
   is a TIFF, `pipeline.zstack.page_count` first; a 1-page member ignores `z` entirely (a 2-D dataset is
   byte-identical to today); otherwise `ZRead("plane", i)` → `read_plane(src, i)`, `ZRead("max"|"mean")` →
   `reduce_stack(read_stack(src), ZSpec(kind, …planes))` — or, if S1 provides a streamed reduction, that — and
   `z=None` on a stack keeps H1's page 0. The `while ndim > 3` loop and the leading-axis move stay for colour
   images only (H1's `colour_or_stack` decides which). The `tifffile.imread` call goes, and this row deletes
   `zip_members.py::open_imgref_as_array` from `tests/test_one_image_reader.py::ALLOWED`.
3. `review/data/image_discovery.py:284` `open_imgref_as_array(ref, greyscale, z=None, *, cache=True)`; the cache key
   becomes `(full_path_str, bool(greyscale), mtime_ns, z)` (a `ZRead` is hashable; `None` keeps today's key shape
   for the 2-D case). `cache=False` decodes without storing: the nanowell tile readers (R11, G3) hold their own
   stores and must not evict Review's frames.
4. **Planes cached.** A stack read for a projection is reduced once and the reduced `YX` frame cached under its
   `ZRead`; a plane read caches that plane only. Stepping through planes (R3's ±2 prefetch) therefore caches up to
   five `YX` frames per field, inside the existing pixel share. Do **not** cache whole `ZYX` stacks unless M1 shows a
   single-plane decode from a deflated member costs as much as the whole stack (a deflated zip member cannot be
   seeked, so `read_plane` may inflate the member up to that page); if it does, cache the inflated member bytes
   (not the decoded stack) under a key without `z`, bounded by the same pixel share, and say so in ARCHITECTURE.
   The implementer reads M1's row in §4 first; if M1 is still unmeasured, implement the per-frame cache only and
   report that the stack-bytes cache is pending M1, rather than inventing a constant.
5. `review/data/image_repository.py`: `array(ref, *, greyscale=False, z: ZRead | None = None, cache=True)` and a new
   `page_count(ref) -> int` (no pixels decoded; through `pipeline.zstack.page_count` on the member's bytes or path).
   Both are the facade; `tests/test_image_repo_bypass.py`'s `_FACADE_ONLY` is unchanged because the names it
   forbids are unchanged.
6. `review/data/frame_load.py:447` `load_frame_array(..., z_view: ZView = ZView.MEASURED)`: resolves with
   `resolve(z_view, z_block=read from ctx.state.dataset.pipeline_info.get("z") or {"handling": None},
   field_record=focus_planes(field_quality_block(ctx)) lookup, phase=<chan is the phase channel, as 508–514
   decide>, well=well)` and passes the `ZRead` to the decode at 546–550. A tophat (`_tophat`) member written by the
   run is 2-D (the run's output is the reduced frame) and ignores the request by point 2's 1-page rule — which is
   exactly right under `measured` and wrong under any other view: under a non-measured view `load_frame_array`
   must read the **raw input member** (the corrected image exists only as measured, §6.4 rule 4), so `use_tophat`
   is forced false whenever `z_view.kind != "measured"`. `_load_nanowell_frame` (564) is untouched here (R11).
7. `review/data/dataset_dims.py`: `plane_options(ctx) -> list[tuple[str, int]]` (label = plane *number* as text,
   value = plane index; from `z.planes_total`, or from `ImageRepository.page_count` of the first image member when
   the block is absent) and `dataset_has_stacks(ctx) -> bool`. Both proposed names. A legacy dataset with no `z`
   block and 1-page members returns `[]` / `False`.

**Tests.** New `tests/test_zstack_decode_door.py` (Qt-free where possible, no app construction):

- `test_a_two_d_member_ignores_the_view` — a 1-page member under every `ZRead` returns the same array, byte for
  byte, as `z=None`.
- `test_plane_reads_that_plane[0|2|4]`, `test_max_and_mean_of_the_file` — on the 5-plane fixture (10, 20, 30, 40,
  50): plane 2 → 30, max → 50, mean → 30 **with a non-uniform background per plane** so that mean ≠ plane 2 at the
  background pixels (otherwise the mean and the middle plane are the same bytes, §7.8 rule 2).
- `test_the_cache_is_keyed_on_the_read` — decode plane 1, then plane 3, of the same member: different arrays; and
  a second plane-1 decode returns the cached object (`is`).
- `test_cache_false_stores_nothing` — the cache's entry count is unchanged after a `cache=False` decode.
- `test_measured_resolves_to_what_the_run_measured[handling]` — table over `None`, `plane` (index 3), `best_focus`
  (record says 1, phase record says 4), `max` with `plane_indices=[1, 2, 3]` (so a max over every plane, 50, differs
  from the run's, 40), `mean`; and `page0_wells=["A01"]` → plane 0 for A01 and the handling for B01.
- `test_a_best_focus_field_without_a_record_says_so` — `resolve` returns `None`, and `load_frame_array` records the
  sentence in its notes rather than returning page 0.
- `test_a_non_measured_view_reads_the_raw_member` — a dataset with a `_tophat` output and a raw stack: under
  `ZView("plane", 2)` the returned array is the raw plane 2, not the tophat frame.
- `test_plane_options_are_numbers_from_one` — `[("1", 0), …, ("5", 4)]`; `[]` on the 2-D `image_plate`.
- `test_page_count_reads_no_pixels` through the facade (monkeypatch `TiffPage.asarray` to raise).

**Wrong implementation.** (a) Keying the cache on `(path, grey, mtime)` only: the plane-1/plane-3 test returns the
same array twice. (b) Resolving `measured` + `max` to a max over every plane in the file: the `plane_indices`
fixture gives 50 instead of 40. (c) Falling back to page 0 for a best-focus field with no record: the "says so"
test fails. (d) Serving the tophat member under a plane view: the raw-member test fails.

**Break it.** In `image_discovery.open_imgref_as_array`, drop `z` from the cache key.
`test_the_cache_is_keyed_on_the_read` must fail with an `AssertionError` showing plane 1's value (20) where plane
3's (40) was expected.

**Run.** `scripts/test.sh tests/test_zstack_decode_door.py tests/test_image_repo_bypass.py tests/test_one_image_reader.py`
plus every existing test of `image_discovery`, `zip_members`, `frame_load`, `dataset_dims` and `image_repository`
(`ls tests | grep -E 'image_discovery|zip_member|frame_load|dataset_dims|image_repo|decode'`), and the baseline.

**Docs.** ARCHITECTURE.md: the image_repository / decode-door row (Review's one reader takes a `ZRead`; the cache key;
what is cached; that a non-measured view reads the raw member) and a short `review/domain/z_view.py` entry (`ZView`,
`ZRead`, `resolve`). README: nothing visible yet (R5 onward); say so in the PR body.

**Review.** That a 2-D dataset is byte-identical through every path (the first test, and the unchanged image tests).
That `resolve` is the only place that turns a `z` block into a plane, and no caller reads `plane_indices` itself.
That the `ALLOWED` entry is gone and the roster's liveness test still passes. That nothing caches a whole stack
without M1's number.

**Files.** `review/domain/z_view.py` (new), `review/data/zip_members.py`, `review/data/image_discovery.py`,
`review/data/image_repository.py`, `review/data/frame_load.py`, `review/data/dataset_dims.py`,
`review/data/memory_budget.py` (only if M1 requires a stack-bytes share), `tests/test_one_image_reader.py`,
`tests/test_zstack_decode_door.py` (new), `_Docs/Markdowns/ARCHITECTURE.md`.

#### R2 — One Z view on `ImageViewState`, for the session only

Must land first: **R1** (`ZView`).

**Reproduce first.**

1. `review/core/image_view_state.py` (75 lines) holds `lut_by_channel` and `tint_by_channel` with getters and
   setters, and `reset_for_new_dataset` (64–75) clears both because carried-over display state "reads as the data
   rather than as a stale setting". It sits on `AppState.image_view` (`review/core/app_state.py:73`); the reset is
   called at `review/core/load_controller.py:591`, and `tests/test_state_lifecycle.py::test_the_load_path_calls_every_per_dataset_reset`
   (104–112) checks that call by source text. Nothing persists the slice (`review/persistence/` never names
   `image_view`).
2. **The tracker's "announced on `plot_options_changed`" is wrong against the code and against §6.11 point 1.**
   `plot_options_changed` (`review/core/event_bus.py:51`) is connected in `review/core/redraw_coordinator.py:42` to
   `_on_redraw_signal`, which calls `redraw_scopes_or_defer` (41–48): it redraws the visible scope and marks every
   other plot scope dirty. A Z step is not a plot option; emitting it on each `,` / `.` press marks every plot dirty
   for a value no plot reads in stage 1, which is the cost §6.11 point 1 names ("every `,` or `.` key press
   re-aggregates every visible plot"). The bus is also capped at five signals (`test_guardrails`), so a new
   `z_view_changed` signal is not available either. This spec therefore announces the change to the three viewers
   only (below) and records the contradiction at the end. If the orchestrator rules for the tracker's text, the
   change is one line in `set_z_view` and the test `test_a_step_dirties_no_plot` is deleted.

**Change.**

1. `ImageViewState.z_view: ZView = ZView.MEASURED` (§10.1) and a listener list that is not state:
   `add_z_view_listener(fn) -> None` and `set_z_view(view: ZView) -> None`, which stores, and calls each listener
   once when the value changed (no call when equal; a listener raising is reported through `core.safe.swallow`,
   never silently, and the others still run). `reset_for_new_dataset` sets `z_view = ZView.MEASURED` and does **not**
   clear listeners (they are the three viewers, built once per window). Its docstring gains one sentence: the view
   is session display state, cleared like the LUTs because a plane index means nothing on another plate.
2. The three single-frame viewers (§6.1: Segmentation, Playground, smFISH) register a listener when their tab is
   built (R5, R8, R9 add those calls; this row adds none). A listener refreshes its own viewer if visible, otherwise
   sets its own "stale" flag and refreshes on show — the pattern the Segmentation renderer already has for a frame
   that changed while hidden.
3. Nothing writes `z_view` to disk. `review/persistence/view_state.py` is not touched; a test reads that.

**Tests.** New `tests/test_zstack_view_state.py`:

- `test_the_view_opens_as_measured` and `test_reset_returns_to_as_measured` (set `ZView("plane", 3)`, reset, read
  `MEASURED`).
- `test_a_listener_hears_a_change_once_and_not_a_repeat` — set the same view twice: one call.
- `test_a_failing_listener_does_not_stop_the_others` — the second listener still runs and the failure is logged
  (caplog), not swallowed silently.
- `test_a_step_dirties_no_plot` — build a `RedrawCoordinator` with a stub bus and two registered plot scopes (the
  fixture shape `tests/test_redraw_coordinator*.py` uses; `ls tests | grep redraw` first), call `set_z_view` ten
  times: no scope is marked dirty and `plot_options_changed` is never emitted.
- `test_the_view_is_never_saved` — `view_state.capture`/`save` (whichever the persistence module exposes) on a ctx
  whose `z_view` is a plane: the written JSON has no `z_view`, `plane`, or `ZView` key anywhere (walk the dict).
- Extend `tests/test_state_lifecycle.py::test_image_view_reset_clears_luts_and_tints` with `z_view`.

**Wrong implementation.** (a) Emitting `plot_options_changed` from `set_z_view` — `test_a_step_dirties_no_plot`
fails. (b) Clearing listeners on reset — the viewers stop hearing steps after the first dataset swap; the reset test
asserts a listener registered before the reset still fires after it. (c) Persisting the view with the LUT-free
view-state block.

**Break it.** Delete `self.z_view = ZView.MEASURED` from `reset_for_new_dataset`:
`test_reset_returns_to_as_measured` fails with `ZView(kind='plane', plane_index=3) != ZView(kind='measured', …)`.

**Run.** `scripts/test.sh tests/test_zstack_view_state.py tests/test_state_lifecycle.py tests/test_review_image_state.py tests/test_image_table_shared_lut.py`, the baseline.

**Docs.** ARCHITECTURE.md: the `ImageViewState` row gains `z_view` (session-only, cleared on dataset swap, never
saved, heard by the three viewers through its own listeners rather than the bus, and why).

**Review.** That no plot or bus signal hears a Z step. That the listener mechanism is not a disguised sixth bus
signal on another object (it lives on the state slice and has three users).

**Files.** `review/core/image_view_state.py`, `tests/test_zstack_view_state.py` (new),
`tests/test_state_lifecycle.py`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### R3 — The Z bar: the frame bar's parts as one app-free widget, and the Tracking frame bar rebuilt on them

Must land first: **R1** (`ZView`) and **R2** (`ImageViewState.set_z_view`), for `ZBar` only. The tracker says "—",
which holds for `StepScrubber` and the Tracking rebuild (Change 1–2), which read no Z data; if the orchestrator wants
them earlier, Change 1–2 can land alone and Change 3–4 after R2. R5, R8, R9 and N9 put the bar on pages.

**Reproduce first.**

1. The pattern §6.5 asks for exists once, inside Tracking: `review/features/tracking/editor_frame_bar_view.py`
   (213 lines) `FrameBar(QWidget)` (64) builds two `ui.buttons.icon_button("chevron-left"|"chevron-right", …)`
   (76–79) squared with `fit_square` (imported from `editor_toolbar_view.py:46–59`, which fixes the height and width
   to `Metrics.control_h`), a `widgets.styled_slider.StyledSlider` (80), a `text_roles.number` readout (84), the
   slider with stretch 1 (89), an end spacer, and a jump `OverflowRow` with the auto-advance switch. `set_position`
   (198–210) pins the readout's minimum width to the widest value by measuring `re.sub(r"\d", "8", widest)`. Signals
   `stepRequested(int)` and `positionChosen(int)` are connected at `editor_view.py:506–507`. Nothing outside
   Tracking can reuse it: it lives in a feature package and carries the jumps and the auto-advance switch.
2. No module binds the `,` or `.` keys (grep `Key_Comma`, `Key_Period`, `"."` shortcuts: none).
3. `widgets/` may import `ui` (e.g. `widgets/notice.py` imports `ui.buttons`), so the generic widget can use
   `ui.buttons.icon_button` without breaking `test_architecture_contracts`' widgets rule (no `review`, `analyze`,
   `allwell` import).
4. Phone: `widgets/form_registry.py` has `declare(widget, kind)` and `register(widget, apply)` for kind `CUSTOM`;
   `widgets/touch_glyph.mark(button)` gives a button the 44 pt floor (`core/phone_layout.TOUCH_MIN_PT = 44`).
   `ui/phone_shell.py` recognises widgets by declaration only (`tests/test_phone_mode_stays_in_views.py`), so the
   tracker's listing of `ui/phone_shell.py` should not be needed: the bar declares itself.

**Change.**

1. New `widgets/step_scrubber.py::StepScrubber(QWidget)` (proposed name; generic, no Z or frame words): back and
   forward chevrons (`ui.buttons.icon_button`, tooltips passed in), a number readout, a `StyledSlider` with stretch
   and a maximum width set by the caller (`set_slider_max_width(px)`; the Z bar passes a theme metric, never a
   literal), signals `stepRequested(int)` and `positionChosen(int)`, and `set_position(index, count, text)` with the
   readout's minimum width pinned to the widest value exactly as `FrameBar.set_position` does now (move that code,
   do not copy it). **Ends clamp:** at index 0 the back chevron is disabled, at `count - 1` the forward one; no wrap.
   `set_slider_enabled(bool, reason="")` greys the slider only. The chevrons are **not** squared here: squaring is
   the caller's choice (Tracking squares to `control_h`; the Z bar marks them for touch).
   `wheelEvent` over the slider scrubs one step per notch, reading **both** `angleDelta().y()` and `.x()` (a
   trackpad's horizontal scroll and a Shift-swapped wheel deliver `x`).
2. `editor_frame_bar_view.FrameBar` composes a `StepScrubber` (the jump row, auto-advance and end-room logic stay in
   Tracking); its public attributes `back_button`, `forward_button`, `slider`, `readout_text()` and both signals
   remain, forwarding to the scrubber, so `editor_view.py:506–507` and the eight tracking-editor test files are
   untouched. `fit_square` is applied by `FrameBar` to the scrubber's buttons as today. Tracking's frame bar does
   **not** gain end clamping if it does not have it today — check `editor_view.step` first; if Tracking wraps or
   clamps on its own, keep its behaviour by giving `StepScrubber` a `clamp_ends=True` keyword that Tracking sets as
   it needs.
3. New `review/core/z_bar_view.py::ZBar(QWidget)` (proposed; app-level because it names Show options and reads
   `ImageViewState`, so it cannot live in `widgets/`): `[Show ▾] [‹] [›] 6 / 11 ━━●━━` (§6.5). The Show combo's items
   are the §6.3 strings `As measured`, `One plane`, `Max projection`, `Mean projection`. Behaviour (§6.5):
   - stepping or dragging switches Show to `One plane`; choosing `As measured` greys the slider and **keeps its
     position** (§6.5); the chevrons still step, and a step enters `One plane` at the next or previous plane from the
     slider's kept position. The slider opens at the measured plane of a `plane` or `best_focus` run (the field's
     own, from R1's `resolve`) and at plane 1 for a projection run or a legacy dataset (§6.10: `.` from
     `As measured` on a default run reads `2 / 11`). §6.5 does not say what the slider does under `Max projection` / `Mean projection`; this
     spec greys it there too, by the same reasoning (no single plane is shown), and lists that as a proposal;
   - during a drag the last image stays and only the readout moves, drawn in the secondary ink
     (`text_roles` secondary role) until the throttled render lands, then back to the normal ink (§6.5 *Latency*);
   - a channel switch clamps the plane to the new channel's depth and updates the count (§6.5 *Ragged depth*);
   - keys `,` (back) and `.` (forward) as `QShortcut`s with `Qt.WidgetWithChildrenShortcut` on the bar's host page
     (`ZBar.install_keys(page_widget)`), so they do not fire on other pages;
   - **Shift+wheel over the image scrubs**: `ZBar.scrub_from_wheel(event) -> bool` for the host's image wheel
     handler to call first; it acts only with Shift held and reads both delta axes (Qt swaps y into x under Shift on
     some platforms). The plain wheel over the image keeps zooming (`review/features/preview/panel_view.py:427–433`);
   - ragged depth: when the shown channel has fewer planes than the index, the image area shows the placeholder
     `(no plane 9 · GFP has 7)` — `ZBar` exposes the sentence through a Qt-free helper in `review/domain/z_view.py`
     (`ragged_text(number, channel, depth)`, proposed) so viewers draw it the same way;
   - disabled with a reason, through `set_unavailable(reason)`: `This field has one plane.` and
     `Planes need the dataset's in/ folder.` (§6.5);
   - decode off the UI thread with a 100 ms throttle and a ±2 prefetch: `ZBar` emits `viewChosen(ZView)` at most
     once per 100 ms of continuous stepping (a `QTimer` single-shot coalescer); the host decodes through R1's door on
     its existing worker path and calls `ZBar.set_loading(True)` while the first decode of a field runs, which shows
     `Loading planes…` once per field, not per step. Prefetch is the host's call to the door for `index ± 2` with the
     result discarded into the cache;
   - it writes the choice to `ctx.state.image_view.set_z_view` (R2) — one view shared by the three viewers (§6.1),
     except where a host passes `shared=False` (N9's page-local view).
4. Phone (§6.7): `ZBar` registers with `widgets.form_registry.register(self, apply)` as `CUSTOM`; `apply(phone)`
   puts the slider on its own full-width row under the chevrons, marks both chevrons with `touch_glyph.mark`, and
   hides the Show combo from the bar. Show itself is offered in the page's Controls sheet by the host (R5/R8/R9 add
   it to their band as a `ControlSpec` with the same options and a `phone_only`-style visibility, if their band
   supports one). **Unverified:** whether a band item can be shown on phone only — `widgets/control_band.ControlBand`
   has `add_scope`, `add_action` and `setForm` and no phone-only item API. The implementer checks how another page
   puts a control in the Controls sheet only, and reports back rather than inventing an API if none exists; the
   fallback is Show both on the bar (desk) and in the band (both), with the bar's combo hidden on phone. No swipe.
5. No fixed sizes in `ZBar` or `StepScrubber`: every width from `theme.Metrics` or from measured text (CLAUDE.md §5).

**Tests.** New `tests/test_zstack_bar.py` (UI-free behaviour, joins the fast lane and CI — not the UI roster,
because it drives controls and asserts state, CLAUDE.md §2):

- `test_the_ends_clamp_and_disable_the_chevron` — `set_position(0, 11)`: back disabled, forward enabled; at 10 the
  reverse; a `stepRequested(-1)` at 0 changes nothing.
- `test_a_step_switches_show_to_one_plane` — the §6.10 acceptance case: an 11-plane dataset run at the default
  (`max`) opens on `As measured` with the slider at plane 1; press `.`: the readout reads `2 / 11`, Show reads
  `One plane` and the state's view is `ZView("plane", 1)`. A second case, a `plane` run measured at index 3: the
  slider opens at the measured plane and `.` gives `ZView("plane", 4)` — so the two cases differ and a bar that
  always starts from plane 1, or always from the measured plane, fails one of them.
- `test_the_keys_step_only_on_their_page` — two pages, keys installed on one; `.` sent to the other does nothing.
- `test_shift_wheel_reads_both_axes` — a synthetic `QWheelEvent` with `angleDelta=(120, 0)` and Shift scrubs; with
  `(0, 120)` and Shift scrubs; without Shift returns `False`.
- `test_steps_are_throttled` — ten steps within 100 ms emit `viewChosen` once with the last value (drive the timer
  with `qtbot.wait` or by calling the coalescer's timeout slot).
- `test_the_readout_width_is_pinned_to_the_widest` — moved from Tracking's equivalent, if one exists; else new:
  stepping from `9 / 11` to `10 / 11` leaves the slider's `geometry().left()` unchanged (§6.10).
- `test_unavailable_says_why` — the two §6.5 sentences reach the tooltip and the bar is disabled.
- `test_tracking_frame_bar_still_steps` — the existing tracking-editor tests run unchanged (listed in Run); this
  file adds one that `FrameBar().back_button` is the scrubber's button (`is`).

New `tests/test_zstack_bar_phone.py` (UI roster, `tests/_lanes.py::UI_LANE_FILES` with its reason): through
`form_registry`'s apply, the chevrons are at least `TOUCH_MIN_PT` in logical size, the slider's row spans the bar's
width, and the Show combo is hidden.

**Wrong implementation.** (a) Wrapping at the ends — the clamp test fails. (b) Reading only `angleDelta().y()` —
the `(120, 0)` case fails. (c) Binding `,`/`.` as application shortcuts — the other-page test fails. (d) A copy of
the readout-pinning code instead of a move — review catches it (`FrameBar` must not contain `re.sub`).

**Break it.** Replace the clamp with `index % count`: `test_the_ends_clamp_and_disable_the_chevron` fails with the
forward chevron enabled at 10 / 11.

**Run.** `scripts/test.sh tests/test_zstack_bar.py tests/test_zstack_bar_phone.py tests/test_tracking_editor.py tests/test_tracking_editor_header.py tests/test_tracking_editor_toolbar.py tests/test_tracking_editor_layout_faults.py tests/test_tracking_editor_keys_notice.py tests/test_tracking_editor_inspector_key.py tests/test_tracking_editor_messages.py tests/test_phone_mode_stays_in_views.py tests/test_architecture_contracts.py`
(check which of these are full-app files with `grep -l 'loaded_app\|viewer_app' <file>` and run those two at a
time with `-m ""`), `scripts/test.sh --ui` for the frame bar's appearance tests, the baseline.

**Docs.** ARCHITECTURE.md: `widgets/step_scrubber.py` in the widgets list, `review/core/z_bar_view.py` beside the
other shared shell views, and the Tracking frame bar's composition. README_WellViewer.md: the Z bar (Show options,
keys `,` `.`, Shift+wheel, what greys and why) — one subsection, referenced from each viewer's section in R5/R8/R9.

**Review.** That `widgets/step_scrubber.py` imports nothing from `review`. That Tracking looks and behaves the same
(the tracking-editor files unchanged and green; one screenshot before and after under `ALLWELL_PAGE_SHOTS`). That
no fixed pixel number appears. That `ui/phone_shell.py` is untouched (declaration only).

**Files.** `widgets/step_scrubber.py` (new), `review/core/z_bar_view.py` (new), `review/domain/z_view.py`
(`ragged_text` only), `review/features/tracking/editor_frame_bar_view.py`, `tests/test_zstack_bar.py` (new),
`tests/test_zstack_bar_phone.py` (new), `tests/_lanes.py` (UI roster entry),
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`. Not `ui/phone_shell.py` unless the
implementer reports that a declaration cannot express the layout.

#### R4 — Displayed against measured: the chip, the look-only rules, Stage coupled to Show, the `Z:` token

Must land first: **R2** (the shared view), **P3** (the `z` block and per-field focus planes the chip states), and
therefore R1. R5 puts these rules on the Segmentation page; R6 and R8 reuse them. §6.14's *Whole volume* variant
(Show with three values, a plane view being the measured data) is stage 2 and is **not** built here: `chip_text`
raises on `handling == "volume"` exactly as `resolve` does, so the stage-2 row has one place to extend.

**Reproduce first.**

1. Word collisions, checked first as the row asks:
   - "Stage" is already the Segmentation band button and Data page (`review/features/preview/controls.py:152`,
     options `STAGES = {"raw": "Raw", "flatfield": "Flat-field", "corrected": "Corrected"}` at 30), the Playground's
     `Correct up to` card titled `Stage` (`playground/controls.py:265`) and its status line `Stage: {stage}`, the QC
     Triage column `Stage` (`home/triage/` `COLUMNS`), and the nanowell identity "Stage cross-check". §6.4 rule 4
     couples *this* Stage (the image stage) to Show; no new use of the word is added, and the disabled reason
     `Corrected images exist only as measured.` names images, not the control, so it reads correctly on both pages.
   - "projection" is already on screen in Multivariate (`"2-D projection"`, `"Clusters (PCA projection)"`) and
     Saved Cells (`"Multivariate projection"`). §6.3's strings always say `Max projection` / `Mean projection` or
     `max of 11 planes`, never a bare "projection", so a reader cannot confuse a Z projection with a PCA one. The
     spec forbids a bare "Projection" label anywhere this section adds text; a test greps for it (below).
2. Nothing on any image surface says what image is shown relative to what was measured: the Segmentation status
   line (`review/features/image_browser/review_image/renderer.py:749–781`) names channel, frame and counts only.
3. Outlines are painted solid: `renderer.py:702–707` sets `rgb[draw_boundary] = boundary_color`. A dashed band
   already exists for the out-of-scope crop rectangle (`_draw_crop_outline`, 813–866, dash logic 844–864), so the
   app has a dashed-outline vocabulary to reuse; it is per-band, not per-boundary-pixel.
4. The hover tooltip is `f"x={x}  y={y}  {channel_label}:{val:.1f}{extra}"`
   (`review/features/image_browser/review_image/controller.py:490–522`, shown with `QToolTip.showText`); the cell
   part of `extra` reports the label map's values, which are the measured cell's.
5. Edit tools: `set_cell_editing(ctx, enabled)` (`renderer.py:483–498`) disables `Delete cell`, `Crop cells` and
   `Edit ▾` with one fixed reason (`This frame has no label map, …`), restoring `enabledToolTip`. It is called with
   `not no_mask` at 471. It cannot carry a second reason.
6. The Binary switch (`preview/controls.py:158`, `review_image.binary_mask`) and the ON-threshold stepper
   (`preview/panel_view.py:335–361`) render a threshold map against the shown pixels (`renderer.py:440–456`,
   671–681); on a plane the run did not measure, the binary map is of numbers no gate was set on.
7. The identity label every image export burns in is one function: `image_compose.py:1537–1555`
   `cell_identity_label(ctx, cell, overlay_chans)` → `"{well}  {chan}  {tp}  FOV:{fov}"`, used at
   `image_compose.py:1637` (burned in), `image_table/controller.py:684`, and `image_table/export.py:297, 316`
   (PNG and pptx). **The tracker's file list for this row names `review/features/export/` and
   `review/features/batch_export/`; neither renders an image** (grep `cell_identity_label`, `imsave`,
   `draw_review_image` there: none), so neither is edited (contradiction at the end).

**Change.**

1. `review/domain/z_view.py` gains the Qt-free text helpers (proposed names), each returning the exact §6.3 string:
   - `chip_text(view: ZView, *, z_block, field_record, stage: str | None) -> str`:
     `As measured · max of 11 planes`, `As measured · best-focus plane 4 of 11`, `As measured · plane 6 of 11` (a
     `plane` run), `Plane 6 of 11 · measured on max projection`, `Mean of 11 planes · measured on max projection`,
     and with a Stage other than the default prefix `Raw · plane 6 of 11 · measured on max projection`. Numbers go
     through `pipeline.zstack.plane_number`. A legacy or 2-D dataset returns `""` (no chip). A run whose max/mean
     used a subset of planes says `max of planes 3–9 of 11` — **this exact wording is not in §6.3**; it is proposed
     and listed at the end.
   - `label_token(view, *, z_block, field_record) -> str`: `Z:max`, `Z:mean`, `Z:6/11`, `Z:focus 4/11`, and `""` for
     a 2-D dataset. Under `measured` the token is the run's handling (`Z:max` for a max run, `Z:focus 4/11` for best
     focus); under a display view it is that view.
   - `is_look_only(view) -> bool`: `view.kind != "measured"`.
2. The chip: a `widgets.status_chip.StatusChip(text, parent, tone="neutral")` over the image's top-left corner,
   placed by each viewer (R5 places Segmentation's; R8 Playground's; R9 smFISH's). This row adds a helper
   `review/core/z_bar_view.py::update_chip(chip, ctx, field_record)` beside `ZBar` that sets the text and hides the
   chip when it is `""`.
3. Look-only rules (§6.4 rules 3–4) on the Segmentation renderer, which R5 then exposes:
   - **Dashed outlines**: in `draw_review_image`, when `is_look_only`, paint `draw_boundary` only where
     `((yy + xx) // d) % 2 == 0` for a dash `d` derived as `_draw_crop_outline` derives its dash (from the image size,
     never a literal pixel count); the excluded-cell outlines (708 onward) follow the same rule.
   - **Hover prefix**: the tooltip's cell values are prefixed `measured: ` when look-only (the pixel value stays
     unprefixed — it is the shown pixel). One string change in `controller.py:490–522`, read from the state.
   - **Binary and threshold disabled**: the `binary` `ControlSpec` gains `disabled=` returning
     `Switch Show to As measured to use the binary mask.` when look-only, and the renderer ignores
     `binary_mask` while look-only (a stale `True` must not draw); the ON-threshold stepper is disabled with the same
     sentence's threshold form, `Switch Show to As measured to set the threshold.`. **Both sentences are proposed**;
     §6.4 rule 3 gives only the edit-tools sentence. Listed at the end.
   - **Edit tools disabled**: `set_cell_editing(ctx, enabled, why=None)` — the fixed reason becomes the default;
     `_refresh_review_image_impl` passes `why="Switch Show to As measured to edit."` (§6.4 rule 3, exact) when
     look-only, and keeps today's reason when there is no label map. When both hold, the label-map reason wins (it
     is the one switching Show cannot fix).
4. **Stage coupled to Show** (§6.4 rule 4): the `stage` `ControlSpec` (`preview/controls.py:152`) takes `options` as a
   function of the store: under a look-only view `Flat-field` and `Corrected` are `Option(..., enabled=False,
   tip="Corrected images exist only as measured.")` and the value is forced to `raw` by the Z bar's handler
   (`ZBar.viewChosen` → the host sets `review_image.image_source = "raw"` before refreshing); returning to
   `As measured` restores the user's previous Stage (held on `ReviewImageState` as `stage_before_look`, proposed,
   session-only, cleared by its `clear_caches`). R1 already forces the raw member under a non-measured view, so the
   two agree by construction; this point makes the control say so.
5. **The `Z:` token** in `cell_identity_label`: append `f"  {token}"` when `cell.get("z_token")` is non-empty; the
   Image Table's compose path fills `z_token` from `label_token` for the view the cell was drawn with (R6 sets the
   view; until R6 it is always `MEASURED`, so a stack dataset's exports already carry `Z:max` etc. — the run's
   handling — which is right). One function, so PNG, pptx, burned-in and on-screen labels agree.
6. Cell tiles always as measured (§6.4 rule 6) is R7's; plots' Details and figure note (§6.4 rule 7) are R13's.

**Tests.** New `tests/test_zstack_segmentation.py` (shared with R5; this row writes the Qt-free and renderer half):

- `test_chip_text_matches_the_design[case]` — a table over the five §6.3 chip strings and the legacy `""`; the
  fixture's measured plane (best focus at index 3 → "4 of 11") and display plane (index 5 → "6 of 11") differ, so
  an off-by-one in either direction fails.
- `test_label_token[case]` — `Z:max`, `Z:mean`, `Z:6/11`, `Z:focus 4/11`, `""`.
- `test_look_only_outlines_are_dashed` — call `draw_review_image` on a 64×64 frame with one square cell whose
  perimeter is 120 px: under `MEASURED` every boundary pixel has the boundary colour; under `ZView("plane", 1)`
  between 30 % and 70 % do, and at least one run of boundary pixels is interrupted. Assert the counts, not "differs".
- `test_the_hover_says_measured_for_cell_values` — the tooltip string for a look-only view contains
  `measured: ` before the cell value and not before the pixel value.
- `test_binary_is_not_drawn_while_look_only` — `binary_mask=True` under a plane view: the rendered RGB equals the
  non-binary render byte for byte.
- `test_edit_tools_say_switch_show` — through `set_cell_editing` with registered stub buttons (the registry stub
  pattern of `tests/test_review_image*`); and the no-label-map reason wins when both hold.
- `test_stage_options_disable_under_a_plane` — the stage spec's `options(store)` under a plane view: `Flat-field` and
  `Corrected` disabled with the exact tip; `Raw` enabled. And the restore: Corrected → plane → As measured reads
  Corrected again.
- `test_the_identity_label_carries_the_token` — `cell_identity_label` with `z_token="Z:6/11"` ends with it, and with
  `""` equals today's string exactly.
- `test_no_bare_projection_label` — every string this section adds (`chip_text` outputs over the case table, the
  Show options) matches `projection` only as `Max projection`, `Mean projection` or `… projection` preceded by
  `max`/`mean`.

**Wrong implementation.** (a) A chip that states the shown view but not the measured one — the
`Plane 6 of 11 · measured on max projection` case fails. (b) Dimming outlines instead of dashing them — the
fraction test fails (every boundary pixel painted). (c) Disabling the Binary switch but letting a stale `True`
render — the byte-equality test fails. (d) Disabling Stage options without forcing `raw` — the view would read the
raw plane while the control says Corrected; the restore test asserts the stored value is `raw` while look-only.

**Break it.** In `draw_review_image`, drop the dash mask (paint `draw_boundary` whole):
`test_look_only_outlines_are_dashed` fails with `120 of 120 boundary pixels painted under a plane view`.

**Run.** `scripts/test.sh tests/test_zstack_segmentation.py`, every `tests/test_review_image*.py` and
`tests/test_image_table*export*.py` / `*identity*` file (`ls tests | grep -E 'review_image|identity_label|image_table_export'`),
`tests/test_preview*.py`, the baseline. The Segmentation full-app tests that touch the stage (`grep -l image_source tests/*.py`
then `grep -l loaded_app` on those) two at a time with `-m ""`.

**Docs.** ARCHITECTURE.md: the displayed-against-measured rules and where each lives (`z_view` text helpers, the
renderer's dash, the stage options function). README_WellViewer.md: what the chip says, why outlines are dashed and
editing is off on a plane or projection, and what `Z:` means in an exported label.

**Review.** Every string against §6.3/§6.4 character for character (the middle dot `·`, not a hyphen). That a 2-D
dataset renders byte-identically (no chip, solid outlines, today's label). That no Stage option is hidden — disabled
with its reason (§6.4 rule 4).

**Files.** `review/domain/z_view.py`, `review/core/z_bar_view.py` (`update_chip` only),
`review/features/image_browser/review_image/renderer.py`, `review/features/image_browser/review_image/controller.py`,
`review/features/image_browser/review_image/state.py`, `review/features/preview/controls.py`,
`review/features/preview/panel_view.py` (threshold stepper's disabled reason), 
`review/features/image_browser/image_table/image_compose.py`, `tests/test_zstack_segmentation.py` (new),
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

#### R5 — Segmentation: the Z bar under the image

Must land first: **R2**, **R3**, **R4** (and so R1, P3).

**Reproduce first.**

1. The Segmentation page is built by `review/features/preview/panel_view.py:75 build_review_image_panel`. Under the
   band (`finish_band` at 394) sit the canvas — a `QScrollArea` holding a `QLabel` (396–407), added with stretch at
   408 — and the tool row, `il.addWidget(tools_row)` at 409. The tool row is a `widgets.overflow_row.OverflowRow`
   (152–155) holding the zoom group (kept), `Delete cell` (162), its scope, `Crop cells` (192) and `Edit ▾` (216);
   whatever does not fit goes to a `⋯` menu.
2. **Placement against the tracker's words.** The tracker says "the Z bar in the tool row". An `OverflowRow` moves
   what does not fit into its `⋯` menu, and a stretching slider inside it would either be the first thing moved or
   would squeeze the tools out; §6.5 asks for one row "at control-row height" with a stretching slider, and §6.7 a
   full-width slider row on a phone. This spec puts the `ZBar` on **its own row directly under the image, above the
   tool row** — still "under the image", still one row — and records the reading at the end. If the orchestrator
   rules for inside the `OverflowRow`, the bar goes in as a `keep=True` item and the phone test below changes.
3. The plain wheel over the image zooms (`_wheel`, 427–433, `angleDelta().y()` only). §6.5 leaves the plain wheel to
   the implementer after reading this; it stays zoom, and Shift+wheel scrubs.
4. The renderer's frame cache key (`renderer.py:359–366`: fluor path, mask path, `image_source`, mask signature) has
   no Z element, so after R1 two planes of one field would hit the same cached frame.
5. `review/features/image_browser/review_image/collect.py:60–95 review_resolve_image_refs` resolves raw-first for
   `raw`/`flatfield` and tophat-first otherwise; R4 forces `raw` under a look-only view, so the refs are already the
   raw member there. `_load_arrays_from_refs` (104–120) loads the blank-well frames for the flat-field view through
   `ImageRepository.array`; blank wells are not shown under a look-only view (Stage is Raw), so they take no Z.

**Change.**

1. `panel_view.build_review_image_panel`: build `ZBar(ctx, parent=inner)` and `il.insertWidget` it between the canvas
   and `tools_row`; register it (`reg.register("_review_image_z_bar", bar)`); `bar.install_keys(page)`; the chip
   (`StatusChip`, R4 point 2) as a child of the canvas's viewport anchored top-left, re-placed in the existing
   `_on_review_image_canvas_resize`. Register the viewer as a `z_view` listener (R2) whose callback is the existing
   refresh entry point (`refresh_review_image` or whichever `_refresh_review_image_impl` is reached from — the
   implementer names it from `renderer.py:300`'s callers).
2. `_wheel` (427): `if bar.scrub_from_wheel(event): return` first.
3. `renderer._refresh_review_image_impl` (300–473): read `ctx.state.image_view.z_view`; pass it to the decode at
   373–375 as `state.images.array(fluor_ref, greyscale=True, z=resolve(...))` (R1); add the resolved `ZRead` to
   `cache_key` (359–366); set the bar's position and availability from `ImageRepository.page_count(fluor_ref)` and
   `dataset_has_stacks(ctx)`:
   - no stacks in the dataset → bar hidden (a 2-D dataset looks exactly as today);
   - stacks in the dataset, 1-page member here → `set_unavailable("This field has one plane.")` (§6.5, never hidden);
   - stacks recorded in the `z` block but the `in/` member missing (an output-only copy of a dataset) →
     `set_unavailable("Planes need the dataset's in/ folder.")`;
   - the shown channel has fewer planes than the view's index → the ragged placeholder in the image area
     (`ragged_text`, R3) instead of a frame, and the readout clamps.
   The chip text from `chip_text` with the field record from `focus_planes` (P3).
4. Decode off the UI thread: the renderer today decodes on the UI thread inside `_refresh_review_image_impl`. A Z step
   goes through a worker using the existing worker bridge (`core/worker_bridge.py`; the smFISH worker is the
   pattern) that calls `ImageRepository.array` for the target plane, then `index ± 2` with results discarded (cache
   warm-up), and posts the frame back through a queued signal; the UI-thread refresh then hits the cache. The first
   decode of a field sets `bar.set_loading(True)` → `Loading planes…` once. Initial loads (not steps) keep today's
   synchronous path so nothing about opening a field changes.
5. Phone (§6.7): the bar's own `form_registry` apply does the layout (R3); this row adds the Show choice to the
   Segmentation band's Controls sheet as R3 point 4 describes, or reports that no phone-only band item exists.

**Tests.** In `tests/test_zstack_segmentation.py` (R4 created it), a section driving the real builder, not a stub
(§7.8 rule 3) — this is a full-app file if it needs `loaded_app`; prefer building the panel with the light ctx the
existing `tests/test_review_image*` files use (`grep -l build_review_image_panel tests/*.py` and copy that fixture):

- `test_the_bar_sits_under_the_image` — the panel's layout index of the bar is the canvas's + 1 and the tool row's
  − 1.
- `test_pressing_period_shows_the_next_plane` — on a 5-plane stack dataset measured with `plane` index 1: press `.`
  on the page; after the worker posts (wait on the signal), the rendered `QLabel` pixmap's centre pixel corresponds
  to plane 2's value (30 → its LUT-mapped grey), and the chip reads `Plane 3 of 5 · measured on plane 2 of 5`.
  Assert the **pixel**, not the state (§7.4 #1).
- `test_planes_do_not_share_a_cached_frame` — plane 1 then plane 3: two different pixmaps; plane 1 again: no new
  decode (count `ImageRepository.array` calls with a spy).
- `test_a_single_page_field_disables_the_bar_and_says_why` and `test_no_stacks_hides_the_bar` (the 2-D
  `image_plate`).
- `test_shift_wheel_scrubs_and_the_plain_wheel_zooms` — through the label's `wheelEvent`.
- `test_a_missing_in_folder_says_planes_need_it` — delete `in/` after building the fixture.
- `test_ragged_channel_shows_the_placeholder` — nuclear 5 planes, GFP 3: at plane 5 on GFP the image area's text is
  `(no plane 5 · GFP has 3)`.

**Wrong implementation.** (a) Leaving the Z element out of `cache_key`: plane 3 shows plane 1's pixels. (b)
Decoding the step on the UI thread: correct pixels, but the throttle/prefetch test (R3) and a spy asserting the
decode ran off the main thread (`QThread.currentThread() is not app.thread()` recorded inside the spy) fail. (c)
Hiding the bar on a 1-page field of a stack dataset: the disabled-reason test fails.

**Break it.** Remove the `ZRead` from `cache_key`: `test_planes_do_not_share_a_cached_frame` fails with
`plane 3's pixmap equals plane 1's`.

**Run.** `scripts/test.sh tests/test_zstack_segmentation.py tests/test_zstack_bar.py`, the `tests/test_review_image*`
and `tests/test_preview*` files, `scripts/test.sh --ui` (the panel's layout tests), and — because the page's layout
changes — `scripts/test.sh tests/test_every_page_renders.py -m ""` once R14's stack dataset exists (until then, the
every-page run on the existing datasets confirms nothing moved on a 2-D dataset). The baseline.

**Docs.** README_WellViewer.md: the Segmentation section points at the Z bar subsection (R3) and says editing is on
only under `As measured`. ARCHITECTURE.md: the Segmentation page's layout (canvas, Z bar, tool row) and the worker
path for a Z step.

**Review.** That a 2-D dataset's Segmentation page is pixel-identical (no bar, no chip). That the first opening of a
field still renders synchronously. That the worker posts through a queued signal (CLAUDE.md §5: a worker has no
event loop for `QTimer.singleShot`).

**Files.** `review/features/preview/panel_view.py`, `review/features/preview/controls.py` (the Show choice on
phone, if the band allows it), `review/features/image_browser/review_image/renderer.py`,
`review/features/image_browser/review_image/controller.py`, `review/features/image_browser/review_image/state.py`,
`review/features/image_browser/review_image/worker.py` (new, if the step decode needs its own worker),
`tests/test_zstack_segmentation.py`, `_Docs/Markdowns/README_WellViewer.md`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### R6 — Image Table: `Plane` as a Fixed chip; one `_ROOT_DIMS`

Must land first: **R1** (the door and `plane_options`), **R4** (`label_token`, the `Z:` token in
`cell_identity_label`). The tracker lists R2 and R3; the Image Table holds its **own** plane (it is not one of the
three viewers that share `z_view`, §6.1) and has no Z bar (§6.2: a Fixed chip only), so it needs neither, and R4 is
added because the token is R4's.

**Reproduce first.**

1. `_ROOT_DIMS = ("well", "timepoint", "fov")` is defined twice: `review/features/image_browser/image_table/state.py:285`
   (used by `spec_from_state`'s `axis_from`, 530) and `builder_view.py:74` (used at 178, 184 `_fixed_dims`, 398, 530,
   809, 813, 1060), with `_ROOT_LABEL` (75) beside it. The state module's comment says it stays stdlib-only so the
   shelf mapping is importable without numpy; the builder can import from it.
2. The Fixed area is `builder_view.py:1320–1373 _build_fixed`: one `_Chip` per `_fixed_dims(spec)` with a `QComboBox`
   of `_root_values(ctx, dim)` (117–127); `_changed` writes `spec.fixed[d]`, sets `builder_dirty` and schedules the
   apply. `spec.fixed` flattens to `ctx.state.image_table.fixed_vals` (`state.py:154`, `build_layout.py:346`), which
   `view_state_io.py:177–179` saves with the table's layout and 262 restores — so a Fixed value is, today, saved with
   the table's own layout, as the tracker says.
3. Frames are loaded through `image_compose.py:55 _load_array` → `load_frame_array`; `grid_layout._fixed_off_axis`
   (214–240) reads `fixed_vals` for the off-axis held values.
4. **Saving the plane contradicts two other decisions, and the tracker resolves it only by its row text.** §9 lists
   "A saved display plane" as later work and §6.1 makes the display view session-only — both written for the shared
   viewers' `z_view`. The Image Table's Fixed values are layout, and the tracker's row and §6.2 ("unchanged in
   placement") put `Plane` among them, so this spec saves it with the layout and records the tension at the end. A
   restored plane beyond the depth of the current dataset uses the §6.3 sentence
   `Plane 14 is not in this stack (11 planes). Using 11.`

**Change.**

1. `state.py`: keep `_ROOT_DIMS` there as the one definition, add `FIXED_ONLY_DIMS = ("plane",)` (a dim that can be
   pinned and never put on an axis — rows, columns and a Z movie are §9) and `ROOT_LABEL` moved from the builder
   with `"plane": "Plane"` (§6.2: the chip is named `Plane`, so the application has one word).
   `builder_view.py` imports `_ROOT_DIMS`, `FIXED_ONLY_DIMS` and `ROOT_LABEL` from `state.py` and deletes its own
   copies; every use at 178, 184, 398, 530, 809, 813, 1060, 1154, 1161, 1214, 1222, 1304, 1345 keeps its meaning.
   `_is_pinnable` (813, "only roots pin under Fixed") is unchanged: plane is never dragged.
2. `_fixed_dims(spec)` appends `"plane"` when `dataset_has_stacks(ctx)` (it needs `ctx`: pass it, or compute the
   flag once in `builder_spec` and store it on the runtime record — the implementer picks the smaller change and
   says which). On a 2-D dataset the Fixed area is byte-identical to today.
3. `_root_values(ctx, "plane")` → `["As measured", "Max projection", "Mean projection", "1", …, "N"]` (the Show
   strings of §6.3 and plane *numbers*, from `plane_options`). The stored value is a token, not the label:
   `"measured"`, `"max"`, `"mean"` or `"plane:<index>"` (0-based, §10.1's rule for JSON); `_changed` maps label →
   token, the combo maps token → label. Proposed token format, listed at the end. `_default_value("plane")` is
   `"measured"` (§6.4 rule 1).
4. `image_compose._load_array` takes the pinned value (`fixed_vals.get("plane", "measured")`) as a `ZView` and
   passes `z_view=` to `load_frame_array` (R1); each composed cell carries `z_token = label_token(view, …)` so the
   burned-in label, the tooltip, the PNG and the pptx (`export.py:297, 316`) and every movie frame show `Z:…`
   — **for As measured too** (§6.6 *Image Table*: "for *As measured* too"; `label_token` under `measured` gives the
   run's handling).
5. Look-only (§6.4 rule 3) in the Image Table: under a non-measured pin, outlines the table draws (if the table draws
   label outlines — `grep -n outline image_compose.py`; draw them dashed through the same helper R4 adds) and the
   cell's `measured:` hover prefix; the table has no edit tools.
6. Restore (`view_state_io.py:262`): a `plane:<index>` beyond the current dataset's depth is clamped to the last
   plane and the §6.3 sentence is shown where the table shows its other restore notes (the implementer finds that
   surface: `grep -n 'restore' view_state_io.py`). On a 2-D dataset a stored plane is dropped silently from the
   live spec — not an error, since there is nothing to pin — and kept in the saved layout.

**Tests.** New `tests/test_zstack_image_table.py`:

- `test_one_root_dims` — `builder_view._ROOT_DIMS is state._ROOT_DIMS` (identity, not equality).
- `test_plane_is_offered_only_on_a_stack_dataset` — `_fixed_dims` with and without stacks (the 2-D `image_plate` and a
  5-plane fixture).
- `test_plane_never_goes_on_an_axis` — `spec_from_state` with `row_dims=["plane"]` yields no plane root.
- `test_the_pinned_plane_reaches_the_pixels` — compose one cell of the 5-plane fixture with `fixed_vals["plane"] =
  "plane:3"`: the composed array's disc equals plane 3's value (40) after the LUT is undone (or compare to
  `ImageRepository.array(..., z=ZRead("plane", 3))` directly); `"max"` → 50 with the per-plane background varied so
  that max, mean and plane 3 differ everywhere.
- `test_every_export_label_carries_the_token` — `cell_identity_label` for a composed cell under `"measured"` on a max
  run ends `Z:max`; under `"plane:5"` of 11 ends `Z:6/11`; the PNG export path's title string (export.py 297) and the
  pptx path's (316) are the same string (call both helpers, or spy on `cell_identity_label`'s callers).
- `test_a_saved_plane_round_trips_and_clamps` — save with `plane:3`, restore on a 3-plane dataset: the pin reads
  `plane:2` and the note is `Plane 4 is not in this stack (3 planes). Using 3.`.

**Wrong implementation.** (a) Adding `"plane"` to `_ROOT_DIMS` — it becomes draggable onto Rows; the axis test
fails. (b) Storing the label (`"6"`) instead of an index token — a restore on a dataset where the combo's labels
shift (e.g. a localised Show string) mis-pins; the round-trip test stores and asserts the token. (c) Adding the token
only when the view is not measured — the `Z:max` case fails.

**Break it.** In `image_compose._load_array`, drop the `z_view=` argument: `test_the_pinned_plane_reaches_the_pixels`
fails with the page-0/measured value where 40 was expected.

**Run.** `scripts/test.sh tests/test_zstack_image_table.py`, every `tests/test_image_table*.py` file (several are
full-app with `image_table_app`: `grep -l image_table_app tests/test_image_table*.py`, run those two at a time with
`-m ""`), `scripts/test.sh --ui` for the builder's layout tests, the baseline.

**Docs.** README_WellViewer.md: Image Table's Fixed area offers `Plane` on a stack dataset, what each value shows,
that exports carry `Z:`. ARCHITECTURE.md: the Image Table row (one `_ROOT_DIMS`, `FIXED_ONLY_DIMS`, the token, that a
pinned plane is saved with the layout and why the shared viewers' is not).

**Review.** The builder at 1,878 lines is under a monolith budget: the change must not grow it past
`test_monolith_budgets`' number (moving `_ROOT_LABEL` out helps). That no Image Table movie path pins plane per frame
(the Z movie is §9).

**Files.** `review/features/image_browser/image_table/state.py`, `builder_view.py`, `image_compose.py`,
`view_state_io.py`, `grid_layout.py` (only if `_fixed_off_axis` must read plane), `tests/test_zstack_image_table.py`
(new), `_Docs/Markdowns/README_WellViewer.md`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### R7 — Cell tiles always show the measured image, and say so

Must land first: **R1** (`load_frame_array(..., z_view=)`), **R4** (`chip_text`). The tracker lists R2; these
surfaces never read the shared view, so R2 is not needed, but nothing is lost by landing after it.

**Reproduce first.**

1. `review/data/cell_crop.py:112–154 load_cell(ctx, *, well, fov, tp, nucleus_id, channels, use_tophat)` calls
   `load_frame_array` per channel and `load_mask_array`, and refuses an array with `ndim != 2` or a shape that does
   not match the mask (about 148). It is called by the Scatter cell popup
   (`review/features/scatter/cell_viewer_view.py:282–295`, `reload`, off the GUI thread through
   `core.worker_bridge.run_off_thread`, with a `_window_note` help label at 176–179).
2. The Cell Browser does **not** go through `cell_crop`: `review/features/image_browser/cell_browser/worker.py:24
   compose_cell_rgb` calls `load_frame_array` (63) and `load_mask_array` (67) itself. Its tab shows a count label
   `Showing 0 / 0 cells` (`tab_view.py:112`).
3. **Saved Cells has no thumbnails.** `review/features/saved_cells/` (`collect.py`, `controller.py`, `controls.py`,
   `tab_view.py`) shows tables and text; nothing there decodes an image (grep `load_cell`, `compose_cell_rgb`,
   `QPixmap`, `load_frame_array`: none). The tracker's listing of it is wrong (contradiction at the end); it is not
   edited.
4. After R1 every one of these calls gets `ZView.MEASURED` by default already, so the pixels are right without a
   change here. The row is then two things: make the choice **explicit** at each call (so a later change to the
   default cannot silently move them, and §9's "a plane choice on cell tiles" has one place to start), and **say so**
   on screen.
5. §6.14's *Whole volume* centre plane is stage 2 and is not built here.

**Change.**

1. `cell_crop.load_cell(..., z_view: ZView = ZView.MEASURED)` passes it to every `load_frame_array`; its docstring
   says cell tiles are always as measured (§6.4 rule 6) and why (the outline and the measurement belong to that
   image). The scatter popup and `compose_cell_rgb` pass `z_view=ZView.MEASURED` **explicitly**; this row does not
   move the Cell Browser onto `cell_crop` (a separate refactor, out of scope; the implementer says so in the PR).
2. The Scatter popup's `_window_note`: on a stack dataset, prefix the note with the chip sentence for this cell's
   field — `chip_text(ZView.MEASURED, z_block=…, field_record=…, stage=None)` gives `As measured · max of 11 planes`
   or `As measured · best-focus plane 4 of 11` — on a line of its own, kept when the window note is otherwise
   empty. 2-D datasets: unchanged.
3. The Cell Browser's count label: on a stack dataset, a second line under the count, in the help text role:
   `Tiles show the measured image (max of 11 planes).` or, for a best-focus or one-plane run whose plane differs by
   field, `Tiles show the measured image (each field's best-focus plane).` / `(plane 6 of 11).` — **proposed
   strings**, listed at the end; they reuse §6.3's words. A Qt-free `tiles_note(z_block) -> str` in
   `review/domain/z_view.py` builds it (empty for 2-D).
4. No Z control on any of these surfaces.

**Tests.** New `tests/test_zstack_cell_tiles.py`:

- `test_load_cell_reads_the_measured_plane` — a best-focus dataset whose field record says index 3 on a 5-plane
  stack with a cell disc whose intensity differs per plane: the crop's disc mean equals plane 3's value, and with the
  shared view set to `ZView("plane", 1)` on `ImageViewState` it **still** equals plane 3's (the tiles ignore the
  shared view).
- `test_the_cell_browser_reads_the_measured_plane` — the same through `compose_cell_rgb`.
- `test_tiles_note[case]` — max, mean, best focus, plane, legacy `""`.
- `test_the_popup_says_as_measured` — build the popup (the existing scatter cell-viewer test fixture:
  `ls tests | grep cell_viewer`), load the stack cell, wait for `_done`: `_window_note.text()` starts with
  `As measured · best-focus plane 4 of 5`.

**Wrong implementation.** (a) Passing `ctx.state.image_view.z_view` instead of `MEASURED` — the "still equals"
half fails once the shared view is set. (b) A note naming the dataset's handling for a best-focus run without the
field's plane — the popup test asserts `plane 4 of 5`.

**Break it.** In `compose_cell_rgb`, pass `z_view=ctx.state.image_view.z_view`:
`test_the_cell_browser_reads_the_measured_plane` fails with plane 1's value where plane 3's was expected.

**Run.** `scripts/test.sh tests/test_zstack_cell_tiles.py` and the Cell Browser / scatter cell-viewer test files
(`ls tests | grep -E 'cell_browser|cell_viewer|cell_crop'`), the baseline.

**Docs.** README_WellViewer.md: Cell Browser and the Scatter cell popup show the measured image on a stack dataset
and say which. ARCHITECTURE.md: `cell_crop`'s row states tiles are measured-only and where a future plane choice
would enter.

**Review.** That no tile surface gained a Z control. That Saved Cells is untouched and the PR says why.

**Files.** `review/data/cell_crop.py`, `review/domain/z_view.py` (`tiles_note`),
`review/features/scatter/cell_viewer_view.py`, `review/features/image_browser/cell_browser/worker.py`,
`review/features/image_browser/cell_browser/tab_view.py`, `tests/test_zstack_cell_tiles.py` (new),
`_Docs/Markdowns/README_WellViewer.md`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### R8 — Playground: the Z bar under its canvas

Must land first: **P7** (the dataset branch through R1's door with `ZView.MEASURED`, the loose stack read as max with
cache key `("loose", path, "max")`, the preview's 2-D guard), **R2**, **R3**, **R4**. And one **question for the
user** before the row is handed out (below, Change point 4), per CLAUDE.md §7.11: whether the Playground's live
correction and live segmentation apply to a plane or projection the run did not measure.

**Reproduce first.**

1. `review/features/image_browser/playground/tab_view.py:187 build_playground_tab`: the canvas is a `QScrollArea`
   holding a `QLabel` (482–490), added to `body.layout()` beside the dock (the dock is on the right; the dock holds
   zoom at 436–458 and the "What you're looking at" status at 474–480, stored as `app._playground_status`). There is
   no row under the canvas today, so the bar needs a vertical container around the canvas.
2. `controller.py:475–509 _resolve_frame` returns `(raw, label, frame_key)` with `frame_key = (well, channel, tp,
   fov)` for a dataset frame and `("loose", path)` for a loose one (P7 makes it `("loose", path, "max")`), and sets
   `st.mask_arr` to the run's mask — the "pipeline mask" the live segmentation is compared against.
3. The Playground's own Stage is `Correct up to` (`controls.py:265`, `playground.source`, card `Stage`): it
   recomputes the correction **live** from the raw frame, unlike Segmentation's Stage, which picks a saved image. So
   §6.4 rule 4's reason ("Corrected images exist only as measured") is about saved images and does not decide the
   Playground: a live correction of plane 6 can be computed. Whether it should be shown is the question in point 4.

**Change.**

1. `tab_view.build_playground_tab`: wrap the canvas in a `QWidget` with a `QVBoxLayout` (canvas stretch 1, then a
   `ZBar`), add the wrapper where the canvas was added; `bar.install_keys(page)`; the chip over the canvas's
   viewport (R4 point 2); a Shift+wheel hook on the label (`bar.scrub_from_wheel` first, then whatever the label's
   wheel does today — read `controller.py`/`tab_view.py` for a `wheelEvent` binding; none was found by grep at HEAD,
   in which case Shift+wheel is the only binding). Register a `z_view` listener (R2) that re-runs the frame refresh.
2. `controller._resolve_frame`: the dataset branch passes `ctx.state.image_view.z_view` instead of P7's
   `ZView.MEASURED`, and `frame_key` gains the resolved `ZRead` so the live-preview cache and the segmentation
   comparison are per view. The loose branch maps the shared view to a read of the loose file: `measured` → max
   (P7's rule: a loose file has no run), `plane`/`max`/`mean` → as named; the key becomes `("loose", path, zread)`.
   For a loose file the Show option `As measured` is disabled with `A loose file has no run; it opens as its max
   projection.` (proposed string) and the chip reads `Max of 11 planes · loose file, not measured` (proposed).
3. Look-only, as Segmentation (R4): under a non-measured view the pipeline-mask comparison draws dashed, and the
   status line in the dock gains the chip sentence. The bar's availability reasons as in R5 point 3.
4. **The question for the user** (to be answered before the row is handed out; both outcomes are specified so the
   worker builds the answered one):
   - (a) *Correction and live segmentation apply to the shown plane or projection* — `Correct up to` stays enabled;
     the live segmentation runs on the shown frame; the status says `Tuning on plane 6 of 11; the run measured on max
     projection.` (proposed) so a user does not carry plane-tuned parameters into a max run unknowingly.
   - (b) *They apply only as measured* — under a non-measured view `Correct up to` is forced to `Raw` and its other
     two segments disabled with `Corrections are tuned on the measured image.` (proposed), and the live segmentation
     is disabled with the same reason, exactly the Segmentation coupling.
   The recommended answer, for the question, is (a): the Playground exists to try things, and stating the mismatch is
   enough; (b) is the conservative reading of §6.4. This spec does not choose.

**Tests.** New `tests/test_zstack_playground_bar.py` (P7 owns `tests/test_zstack_playground.py`; a separate file
keeps the two rows' files disjoint):

- `test_the_bar_sits_under_the_canvas` — the wrapper's layout holds the canvas then the bar.
- `test_a_step_shows_that_plane` — a 5-plane dataset (per-plane disc values): press `.` from `As measured` on a max
  run → the frame passed to the renderer has plane 1's value (index 1, `2 / 5`) — assert the array handed to the
  canvas, through a spy on the function that turns the frame into the pixmap.
- `test_the_frame_key_carries_the_view` — two views of one field: two keys; the live-preview cache does not return
  plane 1's segmentation for plane 3.
- `test_a_loose_stack_cannot_be_as_measured` — the Show option is disabled with the reason, and the read is max.
- `test_the_pipeline_mask_is_dashed_off_measured` — as R4's dash-fraction test, on the comparison overlay.
- One of `test_correction_applies_to_a_plane` (answer a: the corrected frame of plane 3 differs from the raw plane 3
  and from the corrected measured frame) or `test_correction_is_raw_off_measured` (answer b: the source is `raw` and
  the options disabled with the reason).

**Wrong implementation.** (a) Keeping P7's `ZView.MEASURED` in the dataset branch — the step test reads the
measured frame. (b) A frame key without the view — a stale live segmentation is shown for a new plane. (c) For a
loose file, honouring `As measured` as page 0 — the loose test fails.

**Break it.** Drop the `ZRead` from `frame_key`: `test_the_frame_key_carries_the_view` fails with plane 1's
segmentation served for plane 3.

**Run.** `scripts/test.sh tests/test_zstack_playground_bar.py tests/test_zstack_playground.py` and the playground
files `python scripts/lane_needed.py fast` names (one or two at a time if full-app), `scripts/test.sh --ui` for the
Playground's layout tests, the baseline.

**Docs.** README_WellViewer.md: the Playground's Z bar, what a loose stack shows, and the answer to point 4.
ARCHITECTURE.md: the Playground's frame key includes the view.

**Review.** That the answer the user gave is the one built, and the other outcome's strings are not left behind.
That no new loose `app._*` attribute is added (`test_guardrails`): register the bar through `ctx.widgets.register`.

**Files.** `review/features/image_browser/playground/tab_view.py`, `review/features/image_browser/playground/controller.py`,
`review/features/image_browser/playground/controls.py` (answer b only), `review/features/image_browser/playground/state.py`
(if the frame key's type is declared there), `tests/test_zstack_playground_bar.py` (new),
`_Docs/Markdowns/README_WellViewer.md`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### R9 — smFISH, and the Tracking page's smFISH overlay

Must land first: **H7** (the smFISH readers go through `pipeline.zstack.read_plane(…, 0)` and leave
`tifffile.imread`), **R1**, **R2**, **R3**, **R4**. The overlay half needs only H7.

**Reproduce first.**

1. The smFISH page shows the run's **LoG-filtered output** (`<chan>_smfish` member in the output archive), not the
   input: `review/features/smfish/tab_view.py:701–737 _smfish_load_selected_images` resolves a `(smFISH, mask)` pair
   and calls `controller.py:22–38 read_image_arrays`, which reads both with `tifffile.imread` (34–35) into
   `ctx.runtime.smfish.current_log_img` / `current_labels`; `_smfish_redraw` (762) draws them on a matplotlib canvas
   (`_smfish_canvas_img`, 265) with the spot threshold. `worker.py:57–73` reads the same pair for *Apply to all*.
2. That output exists **only as measured**: in a stage-1 run the pipeline reduces the smFISH channel before the LoG
   (P2), so `_smfish` is one 2-D frame per field. There is no LoG image of plane 6. So under a non-measured view the
   page cannot show "the same thing on another plane"; what it can show is the **raw input** plane or projection of
   the smFISH channel, with the spot overlay, threshold and counts (which belong to the measured LoG image)
   disabled. That is §6.4 rule 3 applied to this page; it is the only design that does not draw measured spots on
   pixels that were not measured.
3. The plain scroll over the image zooms (`_smfish_on_img_scroll`, 856–873, matplotlib `scroll_event`). Shift is
   readable from `event.key == "shift"` or `event.guiEvent.modifiers()`.
4. The Tracking overlay `review/features/tracking/_smfish_overlay.py:104–124 count` reads the smFISH output with
   `tifffile.imread` (119) and refuses a shape that does not match the labels. After H7 it reads plane 0 of the
   output, which in stage 1 is the only plane — the measured one. It needs no view and no control; this row adds
   only the explicit statement (Change point 4).

**Change.**

1. `controller.read_image_arrays(sm_ref, mk_ref)` is unchanged in meaning (the measured LoG and labels, through
   H7's reader). New `read_input_view(ctx, well, channel, tp, fov, view: ZView) -> np.ndarray | None` in
   `review/features/smfish/controller.py`: the smFISH channel's **raw input** member through
   `load_frame_array(ctx, cache, well, channel.upper(), tp, fov, use_tophat=False, z_view=view)` (R1), which reads
   the in/ member. The implementer checks that `load_frame_array` resolves an smFISH channel token (smFISH tokens
   are carried separately from fluor tokens at `load_controller.py:186`); if it does not, it says so and adds the
   smallest resolution in `frame_load`, not a second reader in smFISH.
2. `tab_view.build_smfish_tab`: a `ZBar` under the canvas (and its toolbar), `install_keys`, a `z_view` listener that
   calls `_smfish_load_selected_images`. In `_smfish_load_selected_images`: under `MEASURED` exactly today's path;
   otherwise draw `read_input_view`'s array, keep the mask outlines dashed (R4's rule, drawn by matplotlib with
   `linestyles="dashed"` on the contour, since this canvas is matplotlib), and disable the threshold control, the
   spot overlay toggle, the CDF popup and *Apply to all* with `Switch Show to As measured to count spots.`
   (proposed string, the §6.4 rule 3 form). The status line carries the chip sentence (`chip_text`).
3. `_smfish_on_img_scroll`: with Shift, scrub (one step per notch through the bar) and return; without, zoom as today.
4. `_smfish_overlay.count`: no reader change beyond H7. Its docstring gains one sentence: the smFISH image counted is
   the run's measured output; there is one per field in a stage-1 run. If a 3-D output ever reaches it (a stage-2
   *Whole volume* run), the existing shape refusal already names it — add a test that it does, so stage 2 cannot
   count plane 0 silently.
5. `review/data/smfish_frames.py` (`scan_well_zip`, `spot_counts`) needs no change: it indexes members and counts on
   arrays handed to it. The tracker lists it; this spec does not edit it.

**Tests.** New `tests/test_zstack_smfish.py`:

- `test_as_measured_reads_the_log_output` — a dataset with a 2-D `_smfish` output whose values differ from every
  input plane: under `MEASURED` the drawn array is the output's.
- `test_a_plane_view_reads_the_input_plane` — under `ZView("plane", 2)` the drawn array equals input plane 2 (the
  5-plane per-plane fixture), not the LoG output and not page 0.
- `test_spot_tools_are_disabled_off_measured` — threshold, overlay toggle, CDF and *Apply to all* disabled with the
  reason; re-enabled under `MEASURED`.
- `test_shift_scroll_scrubs_and_plain_scroll_zooms` — synthetic matplotlib `MouseEvent`s with and without
  `key="shift"`.
- `test_the_tracking_overlay_refuses_a_volume_output` — `count` with a `(3, H, W)` output against `(H, W)` labels
  puts the column in `reasons` with the shape, and in `counts` nothing.

**Wrong implementation.** (a) Drawing the LoG output under every view (the page "steps" but nothing changes) — the
plane test fails. (b) Keeping spot counts on while showing an input plane — the disabled test fails. (c) Reading the
input with a second smFISH-local reader instead of `load_frame_array` — `tests/test_one_image_reader.py` fails.

**Break it.** In `_smfish_load_selected_images`, ignore the view (always the measured path):
`test_a_plane_view_reads_the_input_plane` fails with the LoG output's value where plane 2's was expected.

**Run.** `scripts/test.sh tests/test_zstack_smfish.py tests/test_one_image_reader.py`, the smFISH and tracking-overlay
test files (`ls tests | grep -E 'smfish'`), `scripts/test.sh --ui` for the smFISH page's layout, the baseline.

**Docs.** README_WellViewer.md: smFISH on a stack dataset — spots are counted on the measured image; other views
show the input and turn counting off. ARCHITECTURE.md: the smFISH page's two sources.

**Review.** That the smFISH page never draws measured spots or a threshold over an unmeasured image. That the
matplotlib dashed contour is the R4 rule in matplotlib form, not a new look.

**Files.** `review/features/smfish/controller.py`, `review/features/smfish/tab_view.py`,
`review/features/tracking/_smfish_overlay.py` (docstring only), `review/data/frame_load.py` (only if the smFISH token
does not resolve), `tests/test_zstack_smfish.py` (new), `_Docs/Markdowns/README_WellViewer.md`,
`_Docs/Markdowns/ARCHITECTURE.md`. Not `review/features/smfish/worker.py` (H7 owns its reader; *Apply to all* stays
measured) and not `review/data/smfish_frames.py`.

#### R10 — Tracking: films and the editor show the run's image and say so; re-measure reads as the run read

Must land first: **R1** (`load_frame_array(..., z_view=)`), **P2** (`pipeline.io.load_2d_reduced`, `ReducedFrame`),
**P3** (the `z` block and `focus_planes`), **R4** (`chip_text`), and **K0** for consistency (the tracking step itself
reads stacks as the run did; until K0 a tracked stack run is refused by P1, so this row cannot meet a tracked stack
dataset in practice before K0). The tracker lists R2 and P2; R2 is not needed (no Tracking surface follows the shared
view, §6.1 names only three viewers).

**Reproduce first.**

1. Films: `review/features/tracking/_film_load.py:66–68` calls `frame_load.load_frame_array(ctx, cache, well,
   channel.upper(), frame.timepoint, frame.fov, use_tophat=…, …)` and crops around the track (`film_compute.centred_crop`).
2. Editor: `editor_view.py:158–168 read_frame` calls `frame_load.load_frame_array(..., use_tophat=False)` (164) and
   scales to 8-bit grey; its header's frame chip is `editor_header_compute.frame_chip` (42).
3. After R1 both get `ZView.MEASURED` by default and therefore the run's image; the row makes that explicit and says
   it on screen, as R7 does for cell tiles. There is no Z control in Tracking (the arrow keys and the frame bar mean
   frames, §6.5).
4. Re-measure: `_remeasure_reads.py:70–108 _corrected_frames` reads the raw frames of `in/<WELL>.zip` with
   `load_2d_gray_with_ceiling(members.open(nuc))` (98) and each fluor member (101), then corrects them "as the run
   did" (`rc.correct_frames`). After H7 that is page 0 of a stack; under a max run it re-measures a different image
   from the one the run measured, and writes the result as the run's — §7's silent substitution. It reads
   `settings_from_pipeline_info(read_pipeline_info(out_dir))` (78), which does not carry the Z handling.
5. The Motile bundle reader (`bundle_compute.py:327`) is K0's (K0 Change point 6), not this row's.

**Change.**

1. `_film_load` and `editor_view.read_frame` pass `z_view=ZView.MEASURED` explicitly, with a one-line comment citing
   §6.4 rule 6 (the track and the outlines belong to the measured image).
2. Say so: `editor_header_compute.frame_chip(timepoint, index, count, z_note: str = "")` appends ` · ` + `z_note`
   when non-empty; the editor passes `chip_text(ZView.MEASURED, z_block=…, field_record=…, stage=None)` for the
   field shown (`As measured · max of 11 planes`). The film panel's caption (the implementer finds where the film
   page writes its per-film note — `grep -n 'Loaded(' _film_load.py` and the page that renders `Loaded.note`) gains
   the same sentence once per page, not per film. 2-D datasets: unchanged text, byte for byte.
3. `_corrected_frames`: read `z_block = read_z_block(out_dir / "pipeline_info.json")` (P1/P3's
   `pipeline/zstack_record.py`), build the run's `ZSpec` from it (proposed `pipeline.zstack.ZSpec.from_block(block)
   -> ZSpec | None`, the reading twin of P3's `z_block_for_run`; listed at the end), take the field's focus plane
   from `focus_planes(read field-quality block)` under `best_focus`, and read every member with
   `load_2d_reduced(members.open(path), z_spec, phase=<is phase token>, focus_index=focus)`. A well in `page0_wells`
   reads with `z_spec=None` (page 0, what that well's numbers came from). A best-focus field with no recorded plane
   refuses: `rc.refused("no best-focus plane is recorded for field {fov}, timepoint {timepoint}")` — never a
   recomputed choice, which could differ from the run's.

**Tests.** New `tests/test_zstack_tracking.py`:

- `test_the_editor_reads_the_measured_frame` — `read_frame` on the per-plane 5-plane fixture with a `plane` run at
  index 2: the grey frame's disc is plane 2's (scaled), not page 0's; and with `ImageViewState.z_view` set to plane 4
  it is still plane 2's.
- `test_films_read_the_measured_frame` — the same through `_film_load`.
- `test_the_header_says_as_measured` — `frame_chip(..., z_note="As measured · plane 3 of 5")` ends with it; `""`
  gives today's string exactly.
- `test_remeasure_reads_what_the_run_read[handling]` — max (`plane_indices=[1, 2, 3]`, so a max over every plane
  differs), mean, plane, best focus (record index 3): the corrected nuclear frame equals `rc.correct_frames` applied
  to the expected reduction; and `page0_wells=["A01"]` reads page 0.
- `test_remeasure_refuses_a_best_focus_field_without_a_record`.

**Wrong implementation.** (a) Re-measuring with a max over every plane in the file instead of the run's
`plane_indices` — the max case fails. (b) Re-choosing best focus in Review — on the fixture, whose sharpest plane by
`best_focus_index` (2) differs from the recorded one (3; the record is written by hand to differ), the best-focus case
fails. (c) Following the shared view in the editor — the "still plane 2" half fails.

**Break it.** In `_corrected_frames`, pass `z_spec=None` always: `test_remeasure_reads_what_the_run_read[max]` fails
with the page-0 frame's sum where the max frame's was expected.

**Run.** `scripts/test.sh tests/test_zstack_tracking.py`, the tracking editor, film and re-measure files
(`ls tests | grep -E 'tracking_editor|film|remeasure'`), the baseline. `python scripts/lane_needed.py remote` is not
reached by these files; check and say so.

**Docs.** README_WellViewer.md: Tracking shows and re-measures the image the run measured, and says which.
ARCHITECTURE.md: re-measure's read path.

**Review.** That re-measure and the run agree on the image for every handling (the parametrised test). That
Tracking gained no Z control.

**Files.** `review/features/tracking/_film_load.py`, `review/features/tracking/editor_view.py`,
`review/features/tracking/editor_header_compute.py`, `review/features/tracking/editor_header_view.py` (if the chip's
text is set there), the film page module that renders `Loaded` notes, `review/features/tracking/_remeasure_reads.py`,
`pipeline/zstack.py` (`ZSpec.from_block` only, if S1 did not add a reader of the block),
`tests/test_zstack_tracking.py` (new), `_Docs/Markdowns/README_WellViewer.md`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### R11 — Nanowells: its image readers through the decode door, and the Z handling stated in each view

Must land first: **H7** (the two tile readers leave `tifffile.imread` for `read_plane(…, 0)`), **R1** (the door with
`z=` and `cache=False`), **P3** (the `z` block). **N1** for the phase rule (point 2): until N1 lands, P1 refuses
`--z_handling` with `--nanowell_format`, so every nanowell dataset has `handling: None` and the phase rule reduces to
page 0, which is correct; the row may land before N1 with the phase branch reading N1's per-tile key when it is
present and refusing loudly when a handling is set and the key is absent.

**Reproduce first.**

1. Two readers of raw input tiles on the Nanowells page, both listed in §3.2 row k:
   - `review/features/nanowell/image_compute.py:362–372 _owner_tile` — `tifffile.imread(io.BytesIO(zf.read(member)))`
     inside `_cut_well` (284–349), which holds `in/<well>.zip` open and cuts crops for `crops_for_sites` (255), used by
     the Extremes view (`controller.py:2121`) and the window view (`_window_controller.py:641`);
   - `full_montage_compute.py:189–193 TileStore._read` — the same, per placed tile, feeding `pyramid` and the
     full-resolution Array layer (`controller.py:1457–1462`) and `table_frame_compute.py:194–223 channel_frame` (a
     `MONTAGE <CH>` frame in the Image Table). `_tile_shape` (135–144) reads `pages[0].shape` (header only; it is
     correct for a stack, giving `YX`).
   With a 3-page member both hand a `(3, H, W)` array onward today; H7 makes them read page 0.
2. Phase crops and the phase montage show the image the wells were **located on**. In a stage-1 nanowell stack run
   that is each tile's best-focus phase plane, chosen per tile and timepoint (§8a Q15, N1), recorded by N1 in the grid
   block. Fluorescence crops show the channel **as measured** (the run's handling, R1's `resolve`).
3. The run's montage PNGs (`review/data/nanowell_images.py`, `read_montage_array`) are 2-D pictures the run wrote; they
   need no Z (H7 already exempts `nanowell_identity`'s PNG reads for the same reason). The tracker lists
   `nanowell_images.py`; this spec edits it only if the Details text needs a montage token helper.
4. **"Each view's Details" does not exist.** `details_view.py` (the Details page, `DETAILS_TITLE`) is offered on the
   Distribution view and on Statistics while it draws Rare responders only (`_footer`, 59–70). The image views
   (Array with the full-resolution layer, Extremes and window crops, Identity) state what they draw on the figure's
   own status sentence (`controller.py:1466–1470`, the `said` list: `Full resolution, GFP, from the raw tiles in …`).
   So this row states the Z handling as a **note in the Details footer** on the two views that have Details, and in
   the **status sentence** on the image views. Contradiction recorded at the end.

**Change.**

1. `image_compute._owner_tile(...)` and `TileStore._read(tile)` read through
   `ImageRepository.array(ImgRef(zip_path=archive, zip_member=member), greyscale=False, z=zread, cache=False)`
   (`cache=False`: the tile store and the crop cut hold their own pixels and must not evict Review's frames). The
   `tifffile` imports and the `TiffFileError` catch stay only where `_tile_shape` needs them; the catch list keeps
   working because the door raises the same errors (the implementer confirms by reading the door's exceptions).
   `_cut_well` holds the zip open for many crops; if the door reopens the archive per member and that measurably
   slows a crop page (time one Extremes page on the nanowell test dataset before and after; report the numbers), add
   an optional `zf=` argument to the door's zip path rather than keep a second reader.
2. The `ZRead` per tile: `review/features/nanowell/image_compute.py` gains `tile_read(data, well, tp, tile, channel,
   view: ZView) -> ZRead | None`:
   - `view.kind != "measured"` → `resolve(view, …)` (N9 and G3 pass the page's view; this row passes `MEASURED`);
   - phase (channel `""`) under `measured` → the tile's recorded geometry plane, `ZRead("plane", geometry_plane_index)`
     read from the grid block's tile entry (`data.grids[well][tp]["tiles"][i]`); the key name is N1's to rule — this
     spec proposes `geometry_plane_index` and lists it at the end;
   - phase with `handling` set and no per-tile key → `None`, and the caller draws the existing "could not be read"
     path with `the plane the wells were located on is not recorded for tile {tile}` — never page 0 silently;
   - fluorescence under `measured` → `resolve(MEASURED, z_block, field_record, phase=False, well=well)` with the tile
     as the field.
   `TileStore` takes `view` in its constructor (`TileStore(source, view=ZView.MEASURED)`) and `MontageSource`
   carries nothing new.
3. Saying it: a Qt-free `nanowell_z_sentence(z_block, channel) -> str` in `review/domain/z_view.py` (proposed):
   `Wells located on each tile's best-focus phase plane; GFP measured on max projection (11 planes).` — §6.3's words;
   `""` for a dataset with no handling. Appended to the `said` list of the full-resolution layer (`controller.py`
   ~1466), to the Extremes/window crop page's note, and as one `notes` entry of the Distribution footer
   (`renderer.py:851`, `Footer(...)`) and of the Rare responders footer (`_rare_controller.footer_of`).

**Tests.** New `tests/test_zstack_nanowell_reads.py` (joins the **nanowell-features** roster in `tests/_lanes.py`,
with its reason, since it builds nanowell data):

- `test_the_owner_tile_reads_the_located_plane` — a nanowell-shaped dataset whose two tiles are 5-plane phase stacks
  with geometry planes 1 and 3 recorded: the crop from tile A holds plane 1's values, from tile B plane 3's.
- `test_a_fluorescence_crop_is_as_measured` — max run over `plane_indices=[0, 1, 2]`: the crop equals the max over
  planes 0–2, not over all five.
- `test_the_tile_store_reads_through_the_door_without_caching` — the decode cache's entry count is unchanged after a
  `TileStore.load`, and the coarse level's pixel values are the located plane's.
- `test_an_unrecorded_located_plane_says_so` — handling set, key absent: the failure note names the tile.
- `test_the_status_and_details_name_the_handling` — the full-resolution `said` sentence and the Distribution
  footer's notes contain `nanowell_z_sentence`'s string; a 2-D dataset's are byte-identical to today.

**Wrong implementation.** (a) Reading every phase tile at the dataset's one handling — the two-tile test (planes 1 and
3) fails. (b) `cache=True` in the tile store — the cache-count test fails. (c) Falling back to page 0 when the key is
absent — the "says so" test fails.

**Break it.** In `tile_read`, return `ZRead("plane", 0)` for phase: `test_the_owner_tile_reads_the_located_plane`
fails with plane 0's value for tile B.

**Run.** `scripts/test.sh tests/test_zstack_nanowell_reads.py`, then `python scripts/lane_needed.py nanowell-features`
and `scripts/test.sh --nanowell-features` (it selects the files this change reaches), `tests/test_one_image_reader.py`,
the baseline.

**Docs.** ARCHITECTURE.md: the Nanowells page's two tile readers go through the door, phase on the located plane,
fluorescence as measured. README_WellViewer.md: what the Nanowells status line and Details say on a stack dataset.

**Review.** That nanowell tiles never populate Review's decode cache. That a 2-D nanowell dataset's pages are
unchanged (the existing nanowell-features lane).

**Files.** `review/features/nanowell/image_compute.py`, `review/features/nanowell/full_montage_compute.py`,
`review/features/nanowell/table_frame_compute.py` (passes the view to `TileStore`), `review/features/nanowell/controller.py`
(the `said` sentence), `review/features/nanowell/renderer.py` (a footer note), `review/features/nanowell/_rare_controller.py`
(a footer note), `review/domain/z_view.py` (`nanowell_z_sentence`), `review/data/image_repository.py` and
`review/data/zip_members.py` (only if an open `zf` must be accepted), `tests/test_zstack_nanowell_reads.py` (new),
`tests/_lanes.py`, `_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

#### N9 — The Nanowells page on a stack dataset: the Z bar, and what the wells were located on

Must land first: **N1** (the per-tile geometry plane), **R1**, **R3** (`ZBar`), **R11** (the readers take a view).
**N9 and G3 edit the same files and should go to one worker, N9 first.** §8a Q38 makes both stage 1.

**Reproduce first.**

1. The row's text says "its plane control is deferred with N8", and §8a Q38 says "The Z bar on the Nanowells page
   and its registered views (N9, G3) … Stage 1". These are two different controls: N8's deferred `Plane` is the
   *data* plane (per-plane results, a band choice with Well and Timepoint, §6.12 table); Q38's is the *display* Z bar
   of §6.5, looking through the stack the wells were located on. This spec builds the display Z bar and not the data
   `Plane`, and records the reading at the end.
2. The Nanowells page's images are the full-resolution Array layer (`controller.py:1440–1470`, `TileStore`), the run
   montage PNG layer (2-D, no Z), and the crop pages (Extremes, window). Nothing on the page names a plane.
3. The page holds its own state (`NanowellState`, `state.py`), including `tile_key`/`tile_store`/`tile_why` and
   `release_tiles` (430–434) which drops the store when the well, timepoint or dataset changes. §6.11 point 2: the
   Nanowells page holds its own timepoint; by the same rule its Z view is its own, not `ImageViewState.z_view`.

**Change.**

1. `NanowellState.z_view: ZView = ZView.MEASURED`, session-only, reset where the state is reset on a dataset swap
   (the implementer finds that reset — `grep -n 'def reset' state.py`), never written by `view_state_io.py` (§9: a
   saved display plane is later work).
2. A `ZBar(ctx, shared=False, on_view=…)` under the Array figure, shown only while the full-resolution (`tiles`) layer
   or a crop page is drawn on a stack dataset; hidden on the run-montage layer with no reason needed (that layer is a
   2-D picture), and disabled with `This field has one plane.` on a 1-page tile set. `install_keys` on the page; on
   phone the bar's own apply (R3). The Show choice on phone goes where R3 point 4 decides.
3. A view change calls `st.release_tiles()` and redraws, so `TileStore` is rebuilt with the new view (R11's
   constructor argument); `st.tile_key` gains the view: `(well, timepoint, channel, view)`.
4. The chip over the figure (`StatusChip`, neutral): `Located on phase, best-focus plane · showing GFP, plane 6 of 11`
   (§6.12's string, marked † there — adapted, not reviewed); under `As measured`:
   `Located on phase, best-focus plane · showing GFP as measured (max of 11 planes)` (proposed). Built by a Qt-free
   `nanowell_chip_text(view, z_block, channel)` in `review/domain/z_view.py` (proposed).
5. Look-only: the overlay (rims, points) is drawn at the registered positions regardless of view (it is 2-D geometry,
   G3); under a non-measured view it is drawn dashed where it is an outline (R4's rule) and its hover values carry the
   `measured: ` prefix.
6. `controls.py` and `observation_compute.py` (listed by the tracker) are not edited: the Z bar is not a
   `ControlSpec` band item on desk, and the observations service does not depend on the display view.

**Tests.** New `tests/test_zstack_nanowell_bar.py` (nanowell-features roster):

- `test_the_bar_shows_on_the_tiles_layer_only` — tiles layer: visible; run-montage layer: hidden.
- `test_a_step_rebuilds_the_store_at_that_plane` — press `.` from `As measured`: `st.tile_store` is a new object
  whose view is `ZView("plane", 1)`, and the coarse level of tile A holds plane 1's values.
- `test_the_view_is_the_page_s_own` — setting the page's view leaves `ImageViewState.z_view` at `MEASURED`, and
  vice versa.
- `test_the_chip_names_the_located_and_shown_images` — the two strings exactly.
- `test_the_view_is_never_saved` — `view_state_io`'s capture of the nanowell state holds no Z key.

**Wrong implementation.** (a) Using the shared `ImageViewState.z_view` — the page's-own test fails. (b) Keeping the
old `TileStore` across a view change — the rebuild test reads the old plane.

**Break it.** Leave `release_tiles()` out of the view-change handler: `test_a_step_rebuilds_the_store_at_that_plane`
fails with the store identity unchanged.

**Run.** `scripts/test.sh tests/test_zstack_nanowell_bar.py tests/test_zstack_nanowell_reads.py`,
`scripts/test.sh --nanowell-features` (selected), `scripts/test.sh --ui` for the page's layout, the baseline.

**Docs.** README_WellViewer.md: the Nanowells page's Z bar, the chip, and that counts do not change with it.
ARCHITECTURE.md: the page's own Z view and why it is not the shared one.

**Review.** That no count, metric or table on the page changes with the bar (they are N8's, deferred). That the bar
is absent on a 2-D nanowell dataset (pixel-identical page).

**Files.** `review/features/nanowell/state.py`, `review/features/nanowell/controller.py`,
`review/features/nanowell/tab_view.py` (placing the bar), `review/domain/z_view.py` (`nanowell_chip_text`),
`tests/test_zstack_nanowell_bar.py` (new), `tests/_lanes.py`, `_Docs/Markdowns/README_WellViewer.md`,
`_Docs/Markdowns/ARCHITECTURE.md`.

#### G3 — The registered views read a chosen plane at the registered positions

Must land first: **G1** (registration on N1's geometry image), **R1**, **R11**, **N9** (the page's view that chooses
the plane). Same worker as N9.

**Reproduce first.**

1. The full-resolution montage places each tile at its registered position (`MontageSource.tiles`, `PlacedTile`
   `left_um`/`top_um`, from the grid record) and reads its pixels with `TileStore`; the owner crops cut around each
   site from its owner tile (`_tile_crop`, `image_compute.py:375`); the overlay (`overlay_compute.py`) draws points and
   rims from the site table and reads no image.
2. After G1, positions were found on the geometry plane of each tile. A different plane of the same tile is in the
   same frame (a stack is acquired without lateral motion between planes, the premise of §2), so the registered
   positions apply to every plane. This row's whole change is that the readers read the chosen plane while the
   positions are left as they are — which R11 and N9 already arrange for `TileStore`; what remains is the crop path
   and `channel_frame`, and a test that the positions do not move.
3. `overlay_compute.py` needs no change (the tracker lists it): it reads positions only.

**Change.**

1. `image_compute.crops_for_sites(..., view: ZView = ZView.MEASURED)` and `_cut_well(..., view)` pass the view to
   `tile_read` (R11) for each owner tile; the Extremes and window callers (`controller.py:2121`,
   `_window_controller.py:641`) pass `st.z_view`. The crop cache, if keyed (`crop_cache_compute.py`; read it), gains
   the view in its key.
2. `table_frame_compute.channel_frame(..., view: ZView = ZView.MEASURED)` passes it to `TileStore`; the Image Table's
   `MONTAGE <CH>` frame passes R6's pinned plane (`fixed_vals["plane"]` as a `ZView`), so a pinned plane in the Image
   Table shows that plane of the montage too.
3. No position, scale or extent is recomputed per plane.

**Tests.** In `tests/test_zstack_nanowell_reads.py` (R11's file; same worker):

- `test_a_chosen_plane_keeps_the_registered_positions` — render the full-resolution montage region at plane 1 and
  plane 3 for a two-tile well whose tiles are offset by a known registered shift: the covered mask (`out.covered`)
  is identical, and the pixel values differ by the per-plane value only.
- `test_crops_follow_the_page_view` — `crops_for_sites` with `ZView("plane", 3)` gives plane 3's values for both
  tiles, regardless of their geometry planes (1 and 3).
- `test_the_image_table_montage_follows_a_pinned_plane` — `channel_frame` with the pinned view.

**Wrong implementation.** (a) Re-registering per plane, or reading the geometry plane's positions from a per-plane
record — the covered-mask test fails if the fixture's planes differ in content enough to move a registration. (b)
Crops that ignore the view and keep the located plane — the crop test fails for tile A.

**Break it.** In `_cut_well`, call `tile_read(..., ZView.MEASURED)` instead of the passed view:
`test_crops_follow_the_page_view` fails with tile A's plane 1 value where plane 3's was expected.

**Run.** As N9, plus `ls tests | grep -E 'nanowell_.*crop|full_montage|table_frame'` named explicitly.

**Docs.** ARCHITECTURE.md: the registered views read any plane at the positions found on the geometry plane, and why
that is valid.

**Review.** That nothing recomputes registration in Review. That the Image Table's montage frame and the page agree
for the same plane.

**Files.** `review/features/nanowell/image_compute.py`, `review/features/nanowell/table_frame_compute.py`,
`review/features/nanowell/controller.py`, `review/features/nanowell/_window_controller.py`,
`review/features/nanowell/crop_cache_compute.py` (if keyed), `review/features/image_browser/image_table/image_compose.py`
(passing the pinned view to the montage frame, after R6), `tests/test_zstack_nanowell_reads.py`.

#### R12 — Home ▸ Pipeline Info and QC Triage

Must land first: **P3** (the `z` block, with `read_pipeline_info`'s whitelist admitting `"z"`), **P8** (the triage
kind `KIND_FOCUS_EDGE` and its row; this row edits the same `triage/collect.py` and must come after it), **I5** for
the import projection (`z_import` in the acquisition record's timepoint metadata — section I's placement, not the
record's top level), **N1** for the `Nanowells located on` row (the row is shown only when N1's grid record is
there, so the row can land before N1 with that branch tested on a hand-written grid block), and **H2** for the
`Plane 1 (earlier version)` value (R15 shares it).

**Reproduce first.**

1. `review/features/home/pipeline_info/tab_view.py:106 build_pipeline_info_subtab` → `_refresh` (145) builds sections
   with `section(name, rows)` (154–160): `Acquisition` (162–166: schema version, filename schema, separator),
   `Channels`, `Segmentation`, QC, Shape, Execution, Dataset, and the raw tree (216–235). A value of `None` renders
   `ui.text_roles.NOT_RECORDED` in the unset ink (`_value_row`, 97–103). Nothing names Z.
2. QC Triage (`review/features/home/triage/collect.py`): field-quality rows are `_field_quality_rows` (371), whose
   detail reads `Flagged by the run: {verdict.describe()}.` (about 398). P8 adds `KIND_FOCUS_EDGE` rows with the §6.3
   Problem text `Best focus on the first plane (1 of 11). The stack may have missed focus.` — that is the whole of
   the Triage half of the tracker's row; this row adds nothing to Triage beyond what P8 does **unless** P8 has not
   landed when R12 is handed out, in which case R12 waits (the tracker's own dependency).

**Change.**

1. A Qt-free `pipeline_info_z_rows(z_block, acquisition, grids=None) -> list[tuple[str, object]]` in
   `review/domain/z_view.py` (proposed name), returning §6.3's four rows in order, plus the fifth when it applies:
   - `Z planes`: `planes_total` (an int), or `None` (→ `not recorded`) for a dataset with no `z` block — **never 1**
     (§6.3: "never '1'"; a 2-D dataset written after this work has a block only if the input had stacks, P3 point 2,
     so a 2-D dataset also reads `not recorded` — the implementer checks that P3's rule leaves it so and reports if
     a 2-D run writes `planes_total: 1`);
   - `Measured on`: `Max projection` / `Mean projection` / `Best-focus plane` / `Plane 6` (number, not index) /
     `max projection at import (11 planes)` when the run's handling is `None` and the acquisition record's
     timepoint metadata says `z_import: "max_projection"` / `Plane 1 (earlier version)` when `page0_wells` covers
     every well (the mixed case is R15's sentence) / `None`;
   - `Planes used`: `3, 5, 7, 9 of 11` from `plane_indices` (numbers), `all 11` when every plane, `None` when no
     handling;
   - `Z step`: `0.5 µm` from `z_step_um`, else `None`;
   - `Nanowells located on`: `each tile's best-focus phase plane` when the grid record carries N1's rule (§6.12 row);
     absent otherwise.
2. `_refresh`: a `Z stack` section after `Acquisition` (or the four rows appended to `Acquisition` — §6.3 calls them
   "Pipeline info rows" without a section; the implementer appends to `Acquisition`, the smaller change, and says
   so). The acquisition record is read with `review.domain.acquisition_time.read_acquisition_record(data_dir)`,
   the reader Tracking already uses.
3. Triage: no change beyond P8, except that P8's row detail and the R15 notice use the same number formatting
   (`plane_number`); the reviewer checks it.

**Tests.** New `tests/test_zstack_pipeline_info.py`:

- `test_z_rows[case]` — max over planes 2–8 every 2nd of 11 (`Planes used: 3, 5, 7, 9 of 11`, `Measured on: Max
  projection`), best focus, plane index 5 (`Plane 6`), import projection (`max projection at import (11 planes)`), a
  legacy dataset (`Z planes` → `None`, never 1), a `page0_wells` dataset covering all wells
  (`Plane 1 (earlier version)`), with a Z step and without.
- `test_located_on_row_only_with_the_rule` — a grid block with and without N1's rule key.
- `test_the_tree_shows_not_recorded_for_a_legacy_dataset` — through `build_pipeline_info_subtab` on the 2-D
  `image_plate`: the `Z planes` item's text is `NOT_RECORDED` and its foreground is the unset ink.

**Wrong implementation.** (a) `Z planes: 1` for a legacy dataset — the legacy case fails. (b) `Planes used` in
indices (`2, 4, 6, 8`) — the stride case fails. (c) Reading `z_import` from the record's top level — the import case
writes it per timepoint (section I's placement) and fails.

**Break it.** Make `Planes used` format indices instead of numbers: `test_z_rows[stride]` fails with `2, 4, 6, 8 of
11`.

**Run.** `scripts/test.sh tests/test_zstack_pipeline_info.py`, the Pipeline info and triage test files
(`ls tests | grep -E 'pipeline_info|triage'`), the baseline.

**Docs.** README_WellViewer.md: the four Pipeline info rows and what each value means.

**Review.** Every string against §6.3. That no row reads `1` where nothing was recorded.

**Files.** `review/domain/z_view.py` (`pipeline_info_z_rows`), `review/features/home/pipeline_info/tab_view.py`,
`tests/test_zstack_pipeline_info.py` (new), `_Docs/Markdowns/README_WellViewer.md`. Not `triage/` (P8's), unless the
reviewer finds the number formatting differs.

#### R13 — Every plot names the Z handling, off the canvas, derived from the feature registry

Must land first: **P3** (the `z` block), **R12** (`pipeline_info_z_rows`' `Measured on` wording, which this row
reuses so Pipeline info and plots say one thing). And a **decision by the orchestrator** on where "Details" is for a
plot (Reproduce point 2).

**Reproduce first.**

1. §6.4 rule 7: plots carry the handling "in Details and in the saved figure note, not on the canvas".
2. **There is no plot Details surface.** The only Details page is the Nanowells page's (`details_view.py`, offered on
   two views). The inspector's "Detail" tab (`review/core/inspector_service.show_detail`, 552) shows a *cell's*
   detail for the Scatter cell viewer, Tracking and Nanowells. What every cell plot does have is an **on-canvas**
   footer: `review/core/observation_band.stamp_cells_footer(ctx, fig, wells)` (213–249, `FOOTER_GID`,
   `write_footer`), called by Bar Plots, Distribution, Heat Map, Line Graphs, Response, Scatter and Batch Export's
   `finish_cell_figure` — and the canvas is exactly where rule 7 says not to put it. The saved figure note exists:
   `review/features/saved_plots/collect.py:35 capture_params(ctx, tab)` and `:251 build_summary(tab, params,
   thresholds)` → `SavedPlot.summary`.
3. The Plotting leaves are enumerable from the registry: `review/core/feature_registry.py:396 sub_leaves("Plotting")`.
   CLAUDE.md §3 asks shared chrome to derive its roster from it.

**Change.** (default; the alternative is in the closing note)

1. New `review/core/z_note.py::measured_on_line(ctx) -> str` (proposed): `Measured on: max projection (11 planes)` /
   `Measured on: best-focus plane of each field (11 planes)` / `Measured on: plane 6 of 11` /
   `Measured on: max projection at import (11 planes)` — R12's `Measured on` value in sentence form; `""` for a 2-D or
   legacy dataset. Qt-free except for reading `ctx.state.dataset.pipeline_info`; it lives in `review/core/` because
   it reads ctx, with the text built by `review/domain/z_view.py`.
2. **The in-app statement**: one static, read-only line on the Plotting band's Data page — the inspector page every
   plotting leaf shares — added once in `review/core/plotting_band.py` (the module that builds the band for every
   leaf), shown when `measured_on_line` is non-empty. Because it is built by the shared band, every leaf in
   `sub_leaves("Plotting")` has it by construction; no list of tabs is written. If the band's Data page has no
   static-row primitive, the implementer uses the same static-text mechanism the observation band uses for
   `CELLS_ONLY_TEXT`, and reports which.
3. **The saved figure note**: `capture_params` stores `params["z_measured_on"] = measured_on_line(ctx)` and
   `build_summary` adds the line when present — so a saved plot restored on another dataset still says what it was
   measured on when saved. Batch Export's saved records go through the same `capture_params` (check:
   `grep -n capture_params review/features/batch_export`); if they do not, add the key on their save path too.
4. Not on the canvas: `stamp_cells_footer` is **not** changed.
5. The mixed-wells sentence (R15) goes on the same two surfaces, after this line.

**Tests.** New `tests/test_zstack_plot_note.py`:

- `test_measured_on_line[case]` — the four sentences and `""`.
- `test_every_plotting_leaf_shows_the_line` — for each title in `features.sub_leaves("Plotting")` (the real registry,
  not a list written here), build the leaf's band through its real builder on a light ctx (or the slow lane: then the
  test is a full-app file, run alone) and find the line's text; a leaf whose band lacks it fails with its title. Add
  a case to `tests/test_a_plot_leaf_is_wired_everywhere.py`'s table if that guard holds per-leaf chrome.
- `test_the_saved_note_carries_the_line` — `build_summary("Heat Map", params_with_z, {})` contains it, and without the
  key it does not.
- `test_the_canvas_is_untouched` — after a redraw of one leaf on a stack dataset, no `fig.texts` entry contains
  `Measured on`.

**Wrong implementation.** (a) A roster of plot tab names — a new leaf would be missed; the registry-driven test
catches a leaf that is not built by the shared band only if one exists, so the reviewer also checks there is no
literal list. (b) Writing it into `stamp_cells_footer` — the canvas test fails.

**Break it.** Remove the line from `plotting_band`'s Data page: `test_every_plotting_leaf_shows_the_line` fails
naming every leaf.

**Run.** `scripts/test.sh tests/test_zstack_plot_note.py tests/test_a_plot_leaf_is_wired_everywhere.py`, the saved
plots files (`ls tests | grep saved_plot`), the baseline.

**Docs.** ARCHITECTURE.md: the plot leaves' shared statement and its registry derivation (the *Adding a Plotting
leaf* table gains no row, since the band adds it). README_WellViewer.md: where a plot says what it was measured on.

**Review.** That no plot canvas carries the line (rule 7). That it is derived, not listed.

**Closing note for the orchestrator.** The alternative reading of "Details" is the on-canvas footer — it is the one
statement every cell plot and every export already carries, so an exported PNG would say it too. It contradicts
§6.4 rule 7's "not on the canvas" and is not built here; if chosen, the change is one line in `stamp_cells_footer`
and the canvas test is inverted.

**Files.** `review/core/z_note.py` (new), `review/core/plotting_band.py`, `review/domain/z_view.py` (sentence text),
`review/features/saved_plots/collect.py`, `review/features/batch_export/` (only if it saves records by another path),
`tests/test_zstack_plot_note.py` (new), `tests/test_a_plot_leaf_is_wired_everywhere.py` (if it holds per-leaf chrome),
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`. Not `review/features/registry.py` (the
tracker lists it; reading `sub_leaves` needs no edit there).

#### R14 — The every-page tour on a stack dataset, and phone tests for what appears only once pressed

Must land first: **R5, R6, R7, R8, R9** (the surfaces), and **N9** if the Nanowells bar is to be toured on a stack
nanowell dataset (otherwise that stop is added by N9's follow-up and this row says so).

**Reproduce first.**

1. `tests/test_every_page_renders.py:105 CASES = [(dataset, screen) for dataset in DATASETS for screen in SCREENS]`:
   `tests/_page_datasets.py:33 DATASETS = ("mini", "nanowell", "images") + ("tracked",)` and seven screens
   (`tests/_screens.py:38`). No dataset has a stack, so no Z bar, chip or disabled reason is ever measured.
2. `tests/_page_datasets.py:74 image_plate(root, *, size=64, boxes=…)` writes 2-D `in/` and `out/` TIFFs and a
   `pipeline_info.json` for two wells × DAPI/GFP.
3. `tests/_page_tour.py:19 tour(...)` yields each page once it is on screen and walks each Controls sheet
   (`SHEET_SUFFIX = " ▸ Controls"`); it presses nothing inside a page. A look-only state (Stage disabled, dashed
   outlines, the chip's long string) appears only after `.` is pressed — CLAUDE.md §7.10 #1.

**Change.**

1. `image_plate(..., planes: int = 1, handling: str | None = None)`: with `planes > 1`, every `in/` member is a
   minisblack `ZYX` stack (per-plane values as the section fixture rule), the `out/` frames are the reduction the
   handling names (max by default), and `pipeline_info.json` carries a `z` block (§10.1 keys) and per-field
   `best_focus_plane_index` when the handling is `best_focus`. Default `planes=1` keeps every existing caller
   byte-identical.
2. `DATASETS` gains `"stacks"` (`build("stacks", root)` → `image_plate(root / "stacks", planes=11, handling="max")`):
   seven more cases. At ~50 minutes for the current 28 cases with two workers, that is about +12 minutes; the
   implementer re-measures and updates CLAUDE.md §2's figure in the same commit.
3. `_page_tour.tour`: on the `stacks` dataset, after the Segmentation, Playground and smFISH pages are measured as
   opened, a second stop each, named `"<page> ▸ plane 2"`, reached by sending `.` to the page and pumping until the
   bar's readout reads `2 / 11` — so the look-only state (chip, disabled Stage options, dashed outlines, the disabled
   edit tools' tooltips) is measured at every screen. On phone screens, also open the Controls sheet at that stop
   (Show is there, R3 point 4).
4. Phone-size tests for what the tour cannot reach (§7.10 #1): new `tests/test_zstack_bar_phone.py` is R3's;
   this row adds to it, through each page's **real builder** at the phone-upright screen (`tests/_screens.py`), that
   after `.` the page has no horizontal scroll (§7.10 #4: "wider than its viewport" is a defect on a phone), the
   chip's text is not elided past its first `·` segment, and a vertical drag on the image does not change the plane
   (§6.10 *Phone*).

**Tests.** The above are the tests. Plus `test_image_plate_with_planes_writes_stacks` in a small Qt-free file
(`tests/test_zstack_page_dataset.py`, proposed): `page_count` of an `in/` member is 11, `read_pipeline_info` shows
the `z` block.

**Wrong implementation.** (a) A `stacks` dataset whose `in/` members are written without
`photometric="minisblack"` — 3-plane fixtures become RGB; the dataset test asserts `page_count == 11` and the axes.
(b) A tour stop that sets `z_view` directly instead of pressing `.` — the key binding goes untested; the stop must go
through the key.

**Break it.** Remove `install_keys` from the Segmentation page: the tour's `"Segmentation ▸ plane 2"` stop fails
waiting for `2 / 11`, naming the page and screen.

**Run.** `scripts/test.sh tests/test_zstack_page_dataset.py tests/test_zstack_bar_phone.py`, then
`scripts/test.sh tests/test_every_page_renders.py -m ""` in the background with a `send_later` check-in at ~90
minutes (CLAUDE.md §2 *Waiting on a long run*), `ALLWELL_PAGE_SHOTS=<scratch dir>` to keep one PNG per new stop for
the reviewer. The UI lane (`scripts/test.sh --ui`).

**Docs.** ARCHITECTURE.md §10.4 (the page-render mechanism): the `stacks` dataset and the pressed stops. CLAUDE.md
§2's timing for the every-page test, re-measured.

**Review.** The PNGs of the new stops at desk and phone-upright, read by eye against §6.5/§6.7. That the existing 28
cases are unchanged (same names, same pass).

**Files.** `tests/_page_datasets.py`, `tests/_page_tour.py`, `tests/test_every_page_renders.py` (only if the case
count or timeout bound is written there), `tests/test_zstack_bar_phone.py`, `tests/test_zstack_page_dataset.py`
(new), `_Docs/Markdowns/ARCHITECTURE.md`, `CLAUDE.md` (the timing line).

#### R15 — A dataset mixing page-0 wells with re-run wells says so

Must land first: **H2** (the record that an earlier version read page 0), **P1/P3** (`z.page0_wells`), **R4**
(`chip_text`), **R12** (the `Measured on` row), **R13** (the plot statement this sentence joins).

**Reproduce first.**

1. P1 keeps a well an earlier version measured at page 0 of a stack (§8 Q5) and lists it in `z.page0_wells`
   (`pipeline/zstack_record.merge_z_block`). Nothing in Review reads that list today, and after R1 such a well's
   image is already shown at page 0 under `As measured` (R1's `resolve`), but no surface says the dataset is mixed.
2. Home's single notice is the `next_step` ladder: `review/features/home/collect.py:971–1050` returns
   `{"severity", "lead", "text", "action", "label"}`; `home/controller.py:903–919 run_home_action` dispatches the
   action (`open`, `reload`, a pane, `validate`, a subtab, `complete`, a page); `tab_view.py:295–307` shows it as
   `_home_next_step`. There is no action that selects wells. Wells are selected with
   `review/core/selection_controller.set_selected_wells(ctx, new_set, *, commit=True)` (1377).
3. §6.12's strings (line 961 of the tracker): notice `12 of 96 wells were measured on plane 1 by an earlier version;
   the rest on max projection. To re-measure them, run again with Redo it.`, action `Show wells`, tone `attention`;
   chip for an old well `Plane 1 of 11 · measured by an earlier version`; Pipeline info `Measured on` →
   `Plane 1 (earlier version)`. §6.13 (phone): the notice wraps and `Show wells` is a 44 pt button under the
   sentence. Acceptance (§6.16, tracker line 1065): `Show wells` selects exactly those wells; a figure including one
   says so; a figure of re-run wells only does not.
4. The ladder's tones are `danger`/`warn`/`accent`/`ok`; "attention" is not one of them. The implementer maps it to
   the existing tone the theme calls attention (`grep -n attention ui/theme.py`); if none exists, `warn`, and says so.

**Change.**

1. `review/domain/z_view.py`: `mixed_wells(z_block, wells_with_results) -> tuple[str, ...]` (page-0 wells that have
   results, when at least one other well with results is not page-0; `()` otherwise), and
   `mixed_sentence(n_old, n_total, handling_words) -> str` (the §6.12 notice text exactly). `chip_text` gains the
   old-well case: a well in `page0_wells` under `As measured` reads `Plane 1 of 11 · measured by an earlier version`.
2. Home: a rung in `next_step`, placed **after** the failure and partial rungs (they are about a run that did not
   finish) and **before** the sample-label rungs: `{"severity": <attention tone>, "lead": "Wells measured two ways.",
   "text": mixed_sentence(...), "action": "show_wells", "label": "Show wells"}` (the lead is proposed). `run_home_action`
   handles `"show_wells"` by `set_selected_wells(ctx, set(mixed_wells(...)))`. The wells list is not carried in the
   dict (the ladder's dicts are plain text); the action recomputes it.
3. Pipeline info: R12's `Measured on` already reads `Plane 1 (earlier version)` when every well is page-0; for a mixed
   dataset it reads the handling followed by `; 12 wells on plane 1 (earlier version)` (proposed form, keeping §6.12's
   words), in `pipeline_info_z_rows`.
4. Plots: `review/core/z_note.py` gains `mixed_line(ctx, wells) -> str` — the notice's first clause, restricted to
   the wells the figure draws (`12 of 96 wells … earlier version` becomes `3 of the 8 wells shown were measured on
   plane 1 by an earlier version.`, proposed) — and the Plotting band line of R13 shows it under `Measured on` when the
   figure's wells include one; the saved-plot note stores it too. A figure of re-run wells only shows nothing.

**Tests.** New `tests/test_zstack_mixed_wells.py`:

- `test_mixed_wells[case]` — all page-0 (not mixed: `()`), none page-0, 12 of 96, a page-0 well with no results (not
  counted).
- `test_the_home_notice_says_the_count` — `next_step` on a mixed dataset returns the §6.12 sentence exactly, the
  `show_wells` action and label; on an unmixed dataset the rung is absent.
- `test_show_wells_selects_exactly_those_wells` — through `run_home_action(ctx, "show_wells")` with the real selection
  controller: the selection equals the page-0 wells, not a superset (the fixture's page-0 wells are A02, B03 —
  not a prefix of the plate, so "the first N wells" fails).
- `test_a_figure_says_so_only_when_it_includes_an_old_well` — `mixed_line` for wells `{A01, A02}` → a sentence; for
  `{A01, A03}` → `""`.
- `test_the_old_well_chip` — `chip_text` for A02 under `As measured`.

**Wrong implementation.** (a) Selecting every well in `page0_wells` including ones with no results — the case with a
result-less page-0 well fails. (b) A figure sentence computed on the whole dataset — the `{A01, A03}` case fails.

**Break it.** Make `run_home_action`'s `show_wells` select `mixed_wells(...)[:1]`:
`test_show_wells_selects_exactly_those_wells` fails with `{'A02'} != {'A02', 'B03'}`.

**Run.** `scripts/test.sh tests/test_zstack_mixed_wells.py`, the Home test files (`ls tests | grep -E 'home_(collect|next|notice|controller)'`),
`tests/test_zstack_plot_note.py`, the baseline; the Home phone layout test that covers the notice
(`grep -l _home_next_step tests/*.py`) for the wrapped 44 pt button.

**Docs.** README_WellViewer.md: what the notice means and how to re-measure (`Redo it`). ARCHITECTURE.md: the rung
and the action.

**Review.** The ladder order (a finished-run notice must not hide a failure). That the sentence's numbers come from
the same list the action selects.

**Files.** `review/domain/z_view.py`, `review/core/z_note.py`, `review/features/home/collect.py`,
`review/features/home/controller.py`, `review/features/home/tab_view.py` (only if the 44 pt button needs a phone
declaration), `tests/test_zstack_mixed_wells.py` (new), `_Docs/Markdowns/README_WellViewer.md`,
`_Docs/Markdowns/ARCHITECTURE.md`.

#### R16 — A plane the run did not measure can be shown, look-only, and plane lists use original numbers

Must land first: **R4** (look-only rules), **R5** (the bar on Segmentation), **P3** (`plane_indices`). The plot tabs'
plane lists are deferred with section X.

**Reproduce first.**

1. A run with a range or a stride measures `plane_indices` (e.g. 2, 4, 6, 8 of 11); every other plane is in the file
   and was not measured. After R5 the Z bar steps through every plane of the file (§6.5's range is the displayed
   channel's plane count), so the user can land on plane 1 — an image with no measurement at all, not even a
   different reduction. §6.16 risk 1: it is viewable, with the `not measured` chip and **no outlines** (the outlines
   belong to measured planes; under a range run, even the dashed look-only outline of R4 would suggest the plane was
   segmented).
2. Plane lists on screen: R1's `plane_options` returns every plane of the file with numbers from 1; R6's Image Table
   chip lists them. Under a stride run with `step_every > 1`, nothing distinguishes measured from unmeasured entries.
   §6.14/§6.16 ask that plane lists offer **original** plane numbers (never renumbered 1..k after a stride) — which
   they do by construction, since they number from the file. What is missing is marking which are measured.
3. A dataset converted with a plane cut (I11) has stacks holding a subset of the source's planes; the original numbers
   are `z_plane_indices_kept` in the acquisition record (section I's names; `pipeline.zstack.read_plane_indices`
   proposed there). Plane lists must show those numbers, not 1..k of the cut file.

**Change.**

1. `review/domain/z_view.py`: `is_measured_plane(index, z_block) -> bool` (`handling` is `plane` → equals
   `plane_index`; `best_focus` → equals the field's; max/mean → in `plane_indices`; legacy → index 0 only) and the
   chip case `Plane 1 of 11 · not measured` (§6.16's `not measured` chip; the exact string is proposed in that form).
2. Segmentation and Playground (R5, R8 renderers): when the shown plane is not measured, outlines are not drawn at all
   (neither solid nor dashed), the hover has no cell values, and the edit tools stay disabled with R4's reason.
3. `dataset_dims.plane_options(ctx)`: labels use original numbers — from `z_plane_indices_kept` when the acquisition
   record has them (a cut dataset), else from 1 — and an unmeasured plane's label gains ` (not measured)` (proposed).
   R6's chip and the Z bar's readout use the same numbers: the readout of a cut file holding source planes 3–9 reads
   `3 / 11` at its first plane, not `1 / 7` (the total is the source's plane count, from the acquisition record's
   `z_planes`).
4. Not here: plot plane lists (section X, deferred).

**Tests.** New `tests/test_zstack_unmeasured.py`:

- `test_is_measured_plane[case]` — a stride run with `plane_indices=[1, 3, 5, 7]` (plane numbers 2, 4, 6, 8): index
  3 is measured and index 2 is not; a `plane` run; a best-focus field; a legacy dataset (index 0 only).
- `test_an_unmeasured_plane_draws_no_outlines` — `draw_review_image` at an unmeasured plane: zero boundary-coloured
  pixels; at a measured non-shown-as-measured plane (look-only): the dashed fraction of R4.
- `test_the_chip_says_not_measured`.
- `test_plane_lists_use_original_numbers` — a cut dataset keeping source indices 2–8 of 11: `plane_options` labels
  start `3`, the readout at the first plane is `3 / 11`; a stride run marks `(not measured)` on 1, 3, 5, … and not on
  2, 4, 6, 8 (numbers).

**Wrong implementation.** (a) Drawing R4's dashed outlines on an unmeasured plane — the zero-pixels test fails. (b)
Numbering a cut file's planes from 1 — the cut-dataset test fails.

**Break it.** Make `is_measured_plane` return `True` always: `test_an_unmeasured_plane_draws_no_outlines` fails with
the dashed pixel count where 0 was expected.

**Run.** `scripts/test.sh tests/test_zstack_unmeasured.py tests/test_zstack_segmentation.py tests/test_zstack_decode_door.py tests/test_zstack_image_table.py`, the baseline.

**Docs.** README_WellViewer.md: what `not measured` means and why outlines vanish there; original plane numbers after
a cut.

**Review.** That a stride run's measured planes are exactly `plane_indices`. That the readout's total is the
source's plane count on a cut dataset, and the file's on an uncut one.

**Files.** `review/domain/z_view.py`, `review/data/dataset_dims.py`, `review/core/z_bar_view.py` (readout numbers),
`review/features/image_browser/review_image/renderer.py`, `review/features/image_browser/playground/controller.py`,
`review/features/image_browser/image_table/builder_view.py` (labels), `tests/test_zstack_unmeasured.py` (new),
`_Docs/Markdowns/README_WellViewer.md`.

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

### 10.10 Sections N and G

Read against HEAD `cf93496` (branch `claude/kind-hypatia-zqnzam`). The open rows of sections N and G that are
specified here are N1, N2, N5, N6, N7, N10, N12, G1, G2 and G4; N9 and G3 are specified in section R's file, and
N3, N4, N8, N11 and N13 are deferred with *Each plane separately*. Line numbers are as of that commit.
`pipeline/zstack.py` does not exist yet (S1 is open), so every reference to `ZSpec`, `page_count`, `read_plane`,
`reduce_stack`, `best_focus_index` and `plane_index` is to the names §10.1 rules, which S1 builds; every reference
to `pipeline.io.load_2d_reduced` and `ReducedFrame` is to P2's function as section P's specification defines it
(`load_2d_reduced(source, z_spec, *, phase=False, focus_index=None, name="") -> ReducedFrame(image, ceiling,
sat_frac_planes, plane_index, planes_total)`: under `max`, `mean` and `best_focus` a phase read takes the phase
stack's own best-focus plane, under `plane` the named plane; a named plane the stack does not have raises
`ValueError`).

**Stages.** Stage 1 (§5, §8a Q38): N1, N6 (its 2-D half), G1, G4, and N2. Stage 2 (§8a Q37): N5, N7, N10, N12,
G2, and N6's volume half. N5 waits on M10, which needs a GPU host; it is written in two branches below, as
section K's specification writes K4 and K9.

**What every row here shares.** In nanowell mode the phase channel is the segmentation channel:
`pipeline/cli_args.py:728–800 nanowell_options_from_args` sets the nuclear token to the phase token and the
segmentation method to `cellpose_labelfree`. A nanowell *tile* is a field. So §8 Q10 (best focus is chosen per
field and timepoint on the segmentation channel) and §8a Q15 (wells are located on the phase best-focus plane per
tile) name the same plane, and that plane is the one every row below calls the **geometry plane** of a tile.

**Common checks.** Every test runs through `scripts/test.sh` only, with `ALLWELL_TEST_WORKERS=1` because several
workers share the container (§10.0). Before a row is handed back, the guard family runs as a set:

`ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_optional_returns_declared.py tests/test_no_unbound_names.py
tests/test_no_silent_except.py tests/test_safe_helpers_used_right.py tests/test_architecture_contracts.py
tests/test_layering.py tests/test_guardrails.py tests/test_complexity_ratchet.py tests/test_monolith_budgets.py
tests/test_stale_app_attrs.py tests/test_doc_version_sync.py tests/test_ctx_app_burndown.py` and `ruff check .`

A new test file that renders tiles and runs the real detection joins `tests/_lanes.py::NANOWELL_E2E_FILES`
(line 165) with its measured cost; any other nanowell test file joins `NANOWELL_FEATURE_FILES` (line 202). A test
file in a gated roster is run by naming it (`scripts/test.sh <file>` runs it whichever lane it belongs to). Each
spec's **Run** line names only what it adds to the above. None of the nanowell pipeline modules carries a line
budget in `tests/test_monolith_budgets.py` (only `process_microscopy.py`, 3,004 lines against 3,005, which no row
here edits); `tests/test_complexity_ratchet.py`'s threshold of 40 per function does apply, and
`nanowell_run.run_well` (2810–3007) and `nanowell_task.process_well_zip` (838–936) are already long, so new logic
goes into named helpers rather than into their bodies.

**Rendered stacks.** No public nanowell Z stack is known (§3.6.2), so every test here renders one. The renderer is
the rendered 2-D tile set the nanowell lanes already use (`tests/_nanowell_run_fixture.build_well`, line 12, over
`tests/_nanowell_synth.render_tiles`, line 300) turned into a stack by one new helper,
`tests/_nanowell_stack.py`, which M11 builds first and every later row reuses (its contract is in M11's
specification, §10.14b): each tile's in-focus image is placed on a chosen plane, and each other plane is that image
defocused by a Gaussian whose sigma grows with the distance from the focus plane, with the contrast scaled down
by the same distance, plus seeded noise. Because the in-focus plane differs **by tile**, a run that locates on page
0, on one plane for the whole well, or on a projection, gives different pixels from one that locates on each tile's
own best-focus plane, which is what lets the tests below tell right from wrong.

#### N1 — Geometry split from measurement: each tile located on its phase best-focus plane

Must land first: **S1** (`ZSpec`, `read_plane`, `best_focus_index`), **P1** (the flags, `z_spec` in
`shared_kwargs`, `Z_NOT_YET_WITH`), **P2** (`load_2d_reduced`), and **H7**, which the tracker does not list but
which owns the two readers this row changes (`nanowell_tiles.read_native`, `nanowell_task._read_tif`) and their
entry in `tests/test_one_image_reader.py::ALLOWED`. If P5 (the Analyze card) has landed, this row also edits its
`_z_validation_error`.

**Reproduce first.**

1. Today every nanowell read is a whole-file decode. `pipeline/nanowell_task.py:898–900 load_phase` and
   `902–908 channel_loader` call `WellTiles.tile((tp, basename), member, read_native)`
   (`pipeline/nanowell_tiles.py:148–167`), and `read_native` (201–205) is `tifffile.imread`, which returns a
   `(Z, Y, X)` array for a multi-page member. `nanowell_run._images_for` (1990–1998) casts it to float32 and hands
   it to registration. After H7 the same call reads page 0 (`read_plane(src, 0)` and `first_2d_plane`), so the
   reproduction below is of the state before H7, and H7's own test holds page 0 afterwards.
2. What registration does with the stack today, measured with a scratchpad probe on two `(3, 64, 64)` tiles:
   `tile_register.correlate_overlap` returns `OverlapShift(ok=False, 'Tiles must be 2-D images')` (check at 631);
   `_AperiodicTiles.get` returns `None` (402); `register_tiles` (819–844) **returns both tiles placed `recorded`
   with no warning at all**; and `build_montage` (908) **raises** `ValueError: cannot reshape array of size 12288
   into shape (3,1,64,1)`. So a stack reaching geometry today is either silently unregistered or a crash; G1 makes
   both loud, and this row stops a stack reaching geometry at all.
3. There is one image per tile today, used for both geometry and measurement: `run_well`'s `located_for`
   (2866–2873) and `prepare` (2957–2958) both call `_images_for(record, well, tp, load_phase)` with the same
   loader. The split this row makes is between those two calls.
4. Reuse of a located well bypasses the settings key on purpose: `--nanowell_registration_from` gives every
   timepoint's located result "taken as it is", checked only by
   `pipeline/nanowell_located.py:196–230 refuse_unfitting_folder`, which compares the timepoints and the tile set
   and nothing about the image the wells were found on.
5. A stored placement (`nanowell_run.registration_key`, 408–442, and `stored_placement`, 445) is keyed on a hash
   of every tile's pixels, so a placement solved on page-0 images is already not reused for a run that locates on
   other pixels. Confirm this with the test below rather than adding a key; nothing needs to change there.

**Change.**

1. `pipeline/nanowell_tiles.py` (Qt-free, as now):
   - Constants: `GEOMETRY_IMAGE_KEY = "geometry_image"`, its two values `GEOMETRY_PAGE0 = "page0"` and
     `GEOMETRY_PHASE_BEST_FOCUS = "phase_best_focus"`, the per-tile row key `GEOMETRY_PLANE_KEY =
     "geometry_plane_index"` (this rules section R's proposed spelling), and `GEOMETRY_EDGE_KEY =
     "geometry_plane_edge"`.
   - `geometry_rule(z_spec) -> str`: `GEOMETRY_PAGE0` when `z_spec` is `None` or its handling is `None`, else
     `GEOMETRY_PHASE_BEST_FOCUS`. Every handling locates on the phase best-focus plane, `plane` included (see the
     contradictions list: §8a Q15 was asked for the every-plane modes; this applies it to all of them, because one
     geometry rule for every handling is what lets a located well be compared and reused at all).
   - `geometry_spec(z_spec) -> ZSpec | None`: `None` for no handling, otherwise `ZSpec("best_focus", None,
     z_spec.range_index, z_spec.step_every)`. The range and the stride apply: the geometry plane is chosen among the
     planes the person asked the run to consider.
   - `tile_read_key(z_spec, *, phase: bool, focus_index: int | None) -> tuple`: the third element of a cache key,
     so that two reads that produce the same image share one entry and two that do not never collide. The key of a
     phase read under `max`, `mean` and `best_focus` is the key of the geometry read, by construction.
   - `class TileReads` (new): built as `TileReads(tiles: WellTiles, index: dict, z_spec, phase_names=...)` from the
     `_tile_index` map (`nanowell_task.py:382`). Methods:
     - `geometry(tp, tile) -> np.ndarray | None`: under no handling, exactly today's read (H7's page 0, same cache
       key `(tp, basename)` shape extended with a constant third element). Otherwise
       `load_2d_reduced(fileobj, geometry_spec(z_spec), phase=True, name=member)`; it records
       `self.planes[(tp, tile)] = frame.plane_index` and whether that index is the first or last of
       `geometry_spec(z_spec).planes(frame.planes_total)` (the edge flag, as §10.1's field-record
       `best_focus_edge` records for a field).
     - `phase(tp, tile)`: the measurement phase image, §8 Q9. Under `max`, `mean` and `best_focus` it returns
       `geometry(tp, tile)` (the same cache entry: one read). Under `plane` it is
       `load_2d_reduced(fileobj, z_spec, phase=True, name=member)`, the named plane.
     - `channel(position) -> Callable[[str, str], np.ndarray | None]`: the fluorescence loader that replaces
       `channel_loader` (902–908). Under `best_focus` it reads with `focus_index=self.plane_of(tp, tile)` (§8 Q10:
       the plane is chosen on the segmentation channel, which is the phase), calling `geometry(tp, tile)` first if
       the plane is not yet known; under `max` and `mean` it reduces; under `plane` it reads the named plane; under
       no handling it is today's read.
     - `plane_of(tp, tile) -> int | None`, and `stamp(tp, grid: dict) -> dict`: returns `grid` with
       `GEOMETRY_IMAGE_KEY` at block level and, on each row of `grid["tiles"]` (rows are keyed `"tile"`, see
       `Placement.positions`, `nanowell_run.py:404–405`), `GEOMETRY_PLANE_KEY` and `GEOMETRY_EDGE_KEY`. Under no
       handling `stamp` returns `grid` unchanged, so a 2-D run's grid record is byte-for-byte what it is today and
       an absent key means `page0` (which is how section R's R11 reads it: with a handling set and the key absent,
       Review refuses rather than reading page 0). `stamp` returns an empty grid unchanged too, because `adopt`
       relies on `dict(located.grid) or {...}` (`nanowell_run.py:2878`) to recognise a timepoint that was not
       located.
     - `geometry_source() -> GeometrySource`: a frozen dataclass `GeometrySource(load, stamp)` handed to the run.
   - A named plane the stack does not have: `load_2d_reduced` raises `ValueError`. `TileReads` lets it propagate
     with the member's name in the message, so the well fails through the nanowell task's existing failure path
     (a traceback in `errors/`, CLAUDE.md §7 #1) rather than leaving the tile out as if it had not been acquired.
     A silently missing tile would be a degraded output indistinguishable from an acquisition gap.
2. `pipeline/nanowell_run.py`:
   - `run_well` (2810) gains a keyword `geometry: GeometrySource | None = None`. `located_for` (2866) reads
     `_images_for(record, well, tp, geometry.load if geometry else load_phase)` and, after `_given_or_located`,
     sets `located.grid = geometry.stamp(tp, located.grid)` when `geometry` is given. Because `adopt` (2875–2880)
     copies `located.grid` into `outcome.timepoints[tp]` and `keep_located` encodes the same object into
     `located.npz` (`nanowell_task._KeptLocated`, 787–798), both records carry the rule without a second write.
     `prepare` (2957) keeps `load_phase`, which the task now binds to `TileReads.phase`. With `geometry=None`
     every existing caller and test is unchanged.
   - A located result taken from a named folder (`_rebuilt`, 693–710) has its montage rebuilt from this run's
     images; stamping it with this run's planes is right, because those are the pixels the rebuilt montage shows.
3. `pipeline/nanowell_task.py`:
   - `process_well_zip` (838–936): build `reads = TileReads(tiles, index, shared_kwargs_template.get("z_spec"))`
     after `tiles` (916); `load_phase = reads.phase`; `channels = {t: reads.channel(k) ...}`; pass
     `geometry=reads.geometry_source()` through `_run_with_prior` (114–142) to `nr.run_well`. Keep the closures
     short (the function is long; put the wiring in a helper `_tile_reads(...)` beside it).
   - `prepare_nanowell_run` (1182–1190) passes the run's rule to `refuse_unfitting_folder`:
     `geometry_rule(ZSpec.from_args(args))`.
   - `_read_tif` (322–327) is not this row's: it serves *Test detection…*, which N6 reroutes.
4. `pipeline/nanowell_located.py:196 refuse_unfitting_folder(folder, well_zips, record_for, error, *,
   geometry_image: str = GEOMETRY_PAGE0)`: for each timepoint it already decodes, read
   `decoded.get(GEOMETRY_IMAGE_KEY, GEOMETRY_PAGE0)` (an absent key is a folder made before this row, which located
   on page 0) and add a problem when it differs from `geometry_image`: `"{well} at {tp}: the folder's wells were
   located on {theirs}, this run locates them on {ours}"`, the two rules worded as `page 0` and `the phase channel's
   best-focus plane of each tile`. The existing one-sentence `error(...)` then names it with the others.
5. `pipeline/cli_args.py`: `z_options_from_args` stops refusing `--z_handling` with `--nanowell_format`. If K0 has
   already removed the tracking half, delete `Z_NOT_YET_WITH` and its condition entirely; otherwise reword the
   constant to its tracking half (`Z handling is not yet available with tracking runs.`), which K0 deletes. The
   `volume` refusal is untouched (V10's interim `Whole volume is not yet available in nanowell mode.` is N7's).
6. If P5 has landed: `analyze/z_stack_section.py::_z_validation_error` stops reporting `Z_NOT_YET_WITH` while
   nanowell mode is on, under the same rule.
7. `tests/test_one_image_reader.py::ALLOWED`: no new caller of `tifffile.imread` is added; `TileReads` reads
   through `load_2d_reduced`. If H7 listed `read_native` as an allowed site, it stays (it is the no-handling path).

**Tests.** New `tests/test_zstack_nanowell_geometry.py` (renders tiles and runs detection: joins
`NANOWELL_E2E_FILES` with its measured cost). Fixture: a 2 × 2 well from `build_well` with cells painted, made a
five-plane stack by `tests/_nanowell_stack.py` with **different focus planes per tile** (for example tiles
`(0,0)` and `(1,1)` in focus on plane 1, `(0,1)` on plane 3, `(1,0)` on plane 2), page 0 strongly defocused; a
fluorescence stack whose value on plane *z* is a known constant `10 × (z + 1)` inside each nanowell, so the plane
read can be read off the fluorescence columns. Driven through the real entry, `nanowell_task.process_well_zip`,
with a threshold segmenter (`tests/_nanowell_run_fixture.threshold_segmenter`) so no Cellpose is needed.

- `test_each_tile_is_located_on_its_own_phase_best_focus_plane`: under `best_focus`, the grid record's tile rows
  carry `geometry_plane_index` 1, 3, 2, 1 for the four tiles. Rejects one plane for the whole well and page 0.
- `test_projection_runs_locate_on_the_best_focus_planes_not_the_projection`: under `max`, the timepoint's
  `registration["key"]` equals the key of a run on a **2-D** archive built from each tile's focus plane (the
  oracle); and differs from the key of a run whose geometry reads the max projection. The key hashes the
  geometry pixels, so this is byte-level.
- `test_the_rule_is_recorded_in_the_grid_record_and_in_located_npz`: `geometry_image == "phase_best_focus"` in
  `<well>` grid JSON (`write_grid_json`, 492–502) and in `read_located(...)` decoded per timepoint; the per-tile
  plane indices match in both.
- `test_a_two_d_run_records_nothing_new`: with no handling the grid JSON has no `geometry_image` key and no tile row
  carries `geometry_plane_index` (the 2-D output is unchanged).
- `test_fluorescence_under_best_focus_reads_the_phase_tiles_plane`: per site, `<t>_mean` equals `10 × (plane_of(tile)
  + 1)` minus the background, tile by tile. Rejects a fluorescence channel choosing its own sharpest plane (the
  fixture makes the fluorescence stack's own Tenengrad maximum plane 4 in every tile) and rejects page 0.
- `test_fluorescence_under_max_and_mean_is_reduced`: the same fixture under `max` gives the plane-4 value, under
  `mean` the mean of the considered planes, and with `--z_range_index 1:3` the mean of planes 1 to 3 only.
- `test_phase_under_plane_measures_the_named_plane_and_locates_on_best_focus`: under `plane` with index 4, the
  tile rows still carry the best-focus planes, and each site's `focus` equals `nanowell_sites.rim_focus` computed
  directly on plane 4 of its owner tile (not on its best-focus plane, which gives a different number in this
  fixture because plane 4 is defocused in every tile).
- `test_one_read_serves_geometry_and_phase_under_a_projection`: a counting `read` stub around `WellTiles.tile`
  shows each phase member decoded once per timepoint under `max` (geometry and measurement share the key).
- `test_a_short_stack_fails_the_well_naming_the_member`: one tile with three planes under `plane` 4 fails the well
  with an error naming the member, and writes no site rows for it.

New `tests/test_zstack_nanowell_reuse_rule.py` (no rendering: `NANOWELL_FEATURE_FILES`). It writes `located.npz`
files with `nanowell_located`'s own encoder:

- `test_a_folder_located_under_another_rule_is_refused_naming_both`: a `page0` folder (key absent) against a
  `phase_best_focus` run calls `error` once, naming both rules; the reverse also refuses.
- `test_a_folder_from_before_the_rule_fits_a_two_d_run`: the key absent, the run's rule `page0`: no problem.
- `test_a_stored_placement_from_page0_is_not_reused_by_a_best_focus_run`: `registration_key` of the page-0 images
  differs from that of the best-focus images of the same stacks (confirms point 5 of *Reproduce first*).

In `tests/test_zstack_cli.py` (P1's file): `test_nanowell_with_a_z_handling_is_accepted` (`--z_handling max
--nanowell_format …` parses and `z_options_from_args` does not call `error`), and the `volume` refusal stays.

**Wrong implementation.** Locating on the run's own reduction (the max projection under `max`), or on one plane
chosen for the whole well (the median of the tiles' planes), or on page 0; a fluorescence channel under
`best_focus` choosing its own sharpest plane; recording the rule in the grid JSON but not in `located.npz`, so
the reuse check cannot see it.

**Break it.** In `TileReads.geometry`, pass `z_spec` instead of `geometry_spec(z_spec)` to `load_2d_reduced`:
`test_projection_runs_locate_on_the_best_focus_planes_not_the_projection` fails with the two registration keys
in its message. Second edit: in `stamp`, write `self.planes[(tp, first_tile)]` on every row;
`test_each_tile_is_located_on_its_own_phase_best_focus_plane` fails listing `[1, 1, 1, 1]` against `[1, 3, 2, 1]`.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_nanowell_geometry.py
tests/test_zstack_nanowell_reuse_rule.py tests/test_zstack_cli.py tests/test_nanowell_tiles.py
tests/test_nanowell_located_reuse.py tests/test_nanowell_run.py tests/test_one_image_reader.py`, then
`scripts/test.sh --nanowell` and `scripts/test.sh --nanowell-features` (each selects the files this change
reaches).

**Docs.** ARCHITECTURE.md §6.2i (*The nanowell run*): the geometry/measurement split, `TileReads`, the rule keys
and where they are written; §6.2f (*Tile placement and registration*): registration runs on the geometry image.
README_WellViewer.md, *Nanowell arrays* (line 216): in a Z-stack run the wells are located on each tile's sharpest
phase plane, whatever *Measure on* says, and a *Reuse registration* folder located on another kind of image is
refused with the reason.

**Review.** That geometry and measurement share one cache entry under the three projections (no second decode);
that `stamp` leaves an empty grid empty; that the plane indices recorded are stored-page indices (§10.1: `_index`
is 0-based); that no `swallow` hides the short-stack `ValueError`; that the 2-D path's grid JSON is unchanged.

**Files.** `pipeline/nanowell_tiles.py`, `pipeline/nanowell_task.py`, `pipeline/nanowell_run.py`,
`pipeline/nanowell_located.py`, `pipeline/cli_args.py`, `analyze/z_stack_section.py` (only if P5 has landed),
`tests/_nanowell_stack.py` (only if M11 has not built it), `tests/test_zstack_nanowell_geometry.py`,
`tests/test_zstack_nanowell_reuse_rule.py`, `tests/test_zstack_cli.py`, `tests/_lanes.py`,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

#### N2 — The tile cache decodes a stack once; memory constants count planes; preflight says so

Must land first: **N1** (`TileReads`, the read keys), **M1** (whether a stack member's pages can be reached without
reading the whole member, which decides how much "decode once" saves; S1's `MEMBER_COMPRESSION`).

**Reproduce first.**

1. `pipeline/zip_members.py::ZipMemberReader.open` reads a whole member into `BytesIO` (section S's
   specification, S1 notes), and `WellTiles.tile` (`nanowell_tiles.py:148–167`) calls `read(self.reader.open(member))`
   once per *key*. After N1 a member that serves two different reads is opened and read twice: under `plane`, a
   phase member gives the geometry image (its best-focus plane) and the named plane; under `best_focus`, a
   fluorescence read needs the phase tile's plane first, which is a read of another member (that one is fine), but
   under `plane` with a phase stack the two keys of one member are two whole-member reads. Count it with a scratchpad
   script: a counting wrapper around `ZipMemberReader.open`, a two-tile five-plane well, `TileReads` under `plane`:
   two opens per phase member per timepoint.
2. `WellTiles.estimate` is `_phase_bytes` (72–76): the **uncompressed size of every member**, which for a stack is
   planes × tile bytes. The cache holds 2-D reductions after N1, so the estimate overstates what the cache needs by
   the plane count. It feeds `_copy_pays` (111–117), so a well is copied to node-local disk when it need not be,
   and `summary` (176–185) prints "about X GB of tiles" that is N times what was ever kept. Show it with the same
   script: `estimate` against the sum of the kept arrays' `nbytes`.
3. `WellTiles.tile` keeps the decoded array in its **native dtype** (a `uint16` tile is 2 bytes a pixel) and
   returns float32. `load_2d_reduced` returns float32 always, so after N1 every kept tile doubles in size even when
   the read is one plane whose values are exactly the stored integers.
4. The thread limits count one 2-D tile. `nanowell_run._locate_threads_why` (1919–1941) sizes a timepoint as
   `tile_size_px × 4 × LOCATE_TILE_COPIES` (1874) per tile plus `MONTAGE_WORK_BYTES` (1879);
   `_tile_threads_why` (1949–1970) as `TILE_WORK_BYTES_PER_PX` (1883) per pixel of the largest tile. Neither counts
   the transient whole-stack decode each thread makes while it reads (geometry under locating; fluorescence under
   measuring, since `_tile_contents` calls each channel loader inside the tile thread, `nanowell_run.py:1395`), nor
   the best-focus workspace.
5. `analyze/nanowell_preflight.py:87 nanowell_input_report` reads the acquisition record and no image; it says
   nothing about stacks.

**Change.**

1. `pipeline/nanowell_tiles.py`:
   - `WellTiles.tiles(member, reads: dict) -> dict`: `reads` maps a cache key to a function of an open stack
     (S1's `open_stack(source)`); the member is opened once, each read applied to the open stack, each result kept
     under its key when there is room, and every result returned as float32. `tile(...)` stays as the one-key form,
     implemented through it. `TileReads` asks for every read it will need of a member together: under `plane`, the
     geometry read and the named-plane read of a phase member; under no handling and the three projections, one.
   - What is kept: a read whose `ReducedFrame.plane_index` is not `None` (one stored plane) is kept in the
     member's own dtype (`astype` back from float32 is exact for an integer plane, which the test checks byte for
     byte); a `max` is kept in the native dtype for the same reason; a `mean` is kept as float32.
   - `_phase_bytes` becomes `_kept_bytes(zip_path, names, planes_kept_per_member)`: the uncompressed size divided by
     the member's page count, times the number of 2-D reads kept of it (1, or 2 under `plane` for a phase member).
     The page count comes from the acquisition record's per-timepoint `z_planes` (S4) when it states one, and
     otherwise from S1's `page_count` on one member (a header read). `summary` names the planes:
     `"... about 0.4 GB of tiles (each a reduction of 11 planes)"`.
2. `pipeline/nanowell_run.py`:
   - New constants beside the three existing ones, each with the measurement that set it written beside it, as
     the existing ones are: `STACK_DECODE_COPIES` (how many whole-stack copies a read holds at its peak: the
     decoded member, plus the float working copy `reduce_stack` or `best_focus_index` makes) and
     `FOCUS_WORK_BYTES_PER_PX` (the Tenengrad workspace per pixel of one plane). Measure both with `tracemalloc`
     over `load_2d_reduced` on an 11 × 2048 × 2048 `uint16` member under each handling, in this container; write
     the figures and the date into the comment.
   - `_stack_read_bytes(record, tp) -> int`: `z_planes × tile pixels × itemsize × STACK_DECODE_COPIES +
     tile pixels × FOCUS_WORK_BYTES_PER_PX`, 0 when the record states no planes or one plane (a 2-D run is
     unchanged).
   - `_locate_threads_why` adds `_stack_read_bytes` to each timepoint's size; `_tile_threads_why` adds it to each
     tile thread's working memory (`pixels × TILE_WORK_BYTES_PER_PX + _stack_read_bytes`). Each reason sentence
     names the planes when they decided it: `"memory: 6.0 GB for the worker's threads holds 2 at about 2.7 GB a
     timepoint (tiles of 11 planes)"`.
   - Both functions are in the complexity ratchet's view; put the new term in the helper, not inline.
3. `pipeline/nanowell_parallel.py`: no constant changes; if M8 has measured the segmentation side, its figures
   belong to N7, not here.
4. `analyze/nanowell_preflight.py`: `nanowell_input_report` adds one warning when the record's `z_planes` is above 1
   for any timepoint and a Z handling is set (`opts["z_handling"]`, P5's form field): `"Each tile is a stack of 11
   planes: every tile is read whole to take its sharpest phase plane, so a well reads about 11× the data of a 2-D
   run."` With no handling set and stacks present, the sentence H2 or P4 already gives (page 0) stands, and this
   row adds nothing.

**Tests.** New `tests/test_zstack_nanowell_tiles.py` (no detection: `NANOWELL_FEATURE_FILES`), on an archive of
five-plane `uint16` members written with S1's `write_stack`:

- `test_a_member_serving_two_reads_is_opened_once`: a counting reader; under `plane`, one open per phase member per
  timepoint. Rejects calling `tile` twice.
- `test_a_single_plane_read_is_kept_in_the_members_dtype`: the kept array is `uint16` and equals the stored page
  byte for byte; a `mean` is kept as float32. Rejects keeping everything as float32 (the held bytes double) and
  rejects keeping a mean as `uint16` (values truncated: the fixture's mean is not an integer).
- `test_the_estimate_counts_the_reductions_not_the_planes`: `estimate` equals the sum of kept `nbytes` within one
  tile, on a well whose whole archive would fit and whose reductions would fit at a fifth of it, and `_copy_pays`
  is `False` there with a budget between the two. Rejects `_phase_bytes` unchanged.
- `test_the_summary_names_the_planes`.

A new `tests/test_zstack_nanowell_threads.py`
(`NANOWELL_FEATURE_FILES`, no rendering):

- `test_locating_threads_fall_with_the_plane_count`: a record with `tile_size_px` 2048 and `z_planes` 11, a
  patched `_thread_share`; `_locate_threads_why` gives fewer threads than with `z_planes` 1, and its reason names
  11 planes. The share is chosen so that the 2-D count is 4 and the stack count is 1 (so a term too small by a
  factor of the plane count still gives 4 and fails).
- `test_tile_threads_count_the_stack_read`: the same for `_tile_threads_why` with a `_Prepared` stub.
- `test_a_two_d_record_is_unchanged`: `z_planes` absent or 1 gives today's numbers and today's sentences exactly.

`nanowell_input_report` is tested today in `tests/test_nanowell_form.py` and `tests/test_converter_acquisition_record.py`;
the new cases go in a new `tests/test_zstack_nanowell_preflight.py` (`NANOWELL_FEATURE_FILES`):
`test_a_stack_record_warns_with_the_plane_count` and `test_no_handling_adds_no_stack_warning`.

**Wrong implementation.** A cache that keys the geometry and named-plane reads separately and opens the member for
each (correct pixels, twice the reading); an estimate left at the whole members; a thread term of one stack copy
rather than the measured peak; a preflight warning that reads an image to count planes (the function's contract is
that it reads none).

**Break it.** In `WellTiles.tiles`, open the member inside the loop over `reads`:
`test_a_member_serving_two_reads_is_opened_once` fails with `2 opens of A01_T0_f0_phase.tif, expected 1`. Delete
`_stack_read_bytes` from `_locate_threads_why`: `test_locating_threads_fall_with_the_plane_count` fails (4 threads
against 1).

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_nanowell_tiles.py
tests/test_zstack_nanowell_threads.py tests/test_nanowell_tiles.py tests/test_nanowell_threads_change_nothing.py
tests/test_zstack_nanowell_preflight.py tests/test_nanowell_form.py`, then `scripts/test.sh --nanowell-features`.

**Docs.** ARCHITECTURE.md §6.2i: the cache's one decode per member, what is kept in which dtype, the estimate, the
two new constants with their measurements. README_WellViewer.md, *Nanowell arrays*: the preflight sentence and that
a stack run reads each tile whole.

**Review.** That every new constant carries its measurement and date; that the dtype round trip is exact only where
claimed; that a 2-D run's numbers and sentences are unchanged; that no preflight path opens an archive member.

**Files.** `pipeline/nanowell_tiles.py`, `pipeline/nanowell_run.py`, `analyze/nanowell_preflight.py`,
`tests/test_zstack_nanowell_tiles.py`, `tests/test_zstack_nanowell_threads.py`, `tests/test_zstack_nanowell_preflight.py`,
`tests/_lanes.py`, `_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

#### N6 — *Test detection…* and the Playground on a stack: the run's geometry image, and crops of the run's plane

Must land first: **N1** (the geometry rule and `TileReads`), **P7** (the Playground and frame preview reduce as a
run does; P7 leaves the nanowell preview to this row, `spec_P.md` P7 point 4), **P5** (the form's Z values, which
the preview job must carry), and **H7** (it reroutes `_read_tif` and `_read_member` to page 0 first). This
specification is the **stage-1 half**; the volume crops are a stage-2 part that waits on N5 and is written at
the end of this spec (see the contradictions list: the tracker has one row for both).

**Reproduce first.**

1. `pipeline/nanowell_preview.py:125 preview_timepoint` extracts the timepoint's phase members to scratch (158) and
   reads each with `nanowell_task._read_tif` (159; `nanowell_task.py:322–327`, a float32 `tifffile.imread`), then
   locates (`nr.locate_timepoint`, 163) and measures (`nr.measure_timepoint`, 191) on the **same** images. Before H7
   a stack reaches registration whole (the failures listed in N1's *Reproduce first*); after H7 it is page 0. In
   neither case is it the image a Z run locates on after N1, so *Test detection…* would show wells the run does not
   find.
2. The job the Analyze dialog sends, `analyze/nanowell_preview.py:266–275 _job`, carries `zip, well, timepoint,
   settings, pattern, schema, sep, phase_token` and nothing about Z; `services/nanowell_preview_job.py:95–106
   compute` passes the same to `preview_timepoint`. So even with a reader that could reduce, the preview cannot know
   the form's handling.
3. `review/features/image_browser/playground/nanowell_compute.py:181–187 _read_member` squeezes an `imread` and
   refuses anything not 2-D: `"<name> is not a single 2-D plane (shape (5, 700, 700))"`. So the Playground's array
   search refuses a stack outright today (H7 changes it to page 0). `montage_from_archive` (190–267) then calls
   `locate_timepoint` with inferred settings.
4. The preview's crops (`_sample_crops`, `_crop_for` 106, `_tile_segmented` 85) are cut from `images`, the
   measurement phase image; after this row that is the run's measurement phase image (the named plane under
   `plane`, the best-focus plane otherwise, §8 Q9).

**Change.**

1. `pipeline/nanowell_tiles.py`: lift the two reads out of `TileReads` as module functions, so that a preview that
   reads files rather than a `WellTiles` cache uses the same code: `geometry_frame(source, z_spec, *, name="") ->
   ReducedFrame` and `measure_phase_frame(source, z_spec, *, geometry: ReducedFrame | None, name="") ->
   ReducedFrame`. `TileReads` calls them. Under no handling both are H7's page-0 read.
2. `pipeline/nanowell_preview.py`: `preview_timepoint(..., z_spec=None)`. Read each phase member once with
   `geometry_frame` (locate on its `.image`), then `measure_phase_frame` (measure on its `.image`; under the
   projections this returns the geometry frame itself). `PreviewResult` gains `geometry_planes: dict[str, int]`
   (tile to stored-page index, empty under no handling) and `geometry_image: str` (N1's rule value). A note is
   added when a handling is set: `"Located on each tile's sharpest phase plane (planes 2 to 4 of 11)"`, with
   `"; cells counted on plane 6"` appended under `plane` (plane *numbers*, as a person reads them, §10.1). A short
   stack under `plane` is a refusal in `result.reason`, naming the member, as `preview_timepoint` never raises on
   bad data (its docstring, 128).
3. `services/nanowell_preview_job.py::compute`: the job dict gains `"z"`: `{"handling", "plane_index",
   "range_index", "step_every"}` (JSON-plain, the §10.1 key names), turned into a `ZSpec` and passed as `z_spec`.
   An absent key is no handling, so an older job file still runs.
4. `analyze/nanowell_preview.py::_job`: adds `"z"` from P5's `_z_option_values()` on the tab. The dialog's existing
   notes area shows the new note; no new widget.
5. `review/features/image_browser/playground/nanowell_compute.py`: `montage_from_archive(..., z_spec=None)` reads
   each tile through `geometry_frame`; `_read_member` keeps its refusal only for an array that is neither one plane
   nor a stack (a colour image). The caller passes the dataset's own Z block when the Playground has one
   (`ZSpec.from_block`, section R's proposal) and otherwise, for an input archive whose members are stacks,
   `ZSpec("best_focus", None, None, 1)`, with the montage's caption saying `"located on each tile's sharpest phase
   plane, as a Z-stack run locates them"`: every handling locates there after N1, so the search agrees with any Z
   run (this is a choice; it is listed in the Review line).
6. `pipeline/nanowell_task._read_tif` loses its preview caller; if nothing else calls it, delete it and its entry in
   `tests/test_one_image_reader.py::ALLOWED`.

**Tests.** New `tests/test_zstack_nanowell_preview.py` (renders and detects: `NANOWELL_E2E_FILES`), on N1's
rendered stack well (focus planes differing by tile):

- `test_preview_locates_on_the_runs_geometry_images`: under `max`, `result.montage` equals, byte for byte, the
  montage `nr.locate_timepoint` makes from `TileReads.geometry` images of the same archive (the run's path); and
  `result.geometry_planes` equals the per-tile focus planes. Rejects page 0, the max projection and one plane per
  well.
- `test_preview_counts_on_the_named_plane_under_plane`: under `plane` 4, each crop's `rim` equals the segmenter's
  input cut from plane 4 of its tile (computed directly), not from the best-focus plane.
- `test_preview_names_the_planes`: the note's text exactly, under `best_focus` and under `plane`.
- `test_a_short_stack_is_a_refusal_not_a_crash`.

New `tests/test_zstack_nanowell_preview_job.py` (no rendering: `NANOWELL_FEATURE_FILES`):

- `test_the_job_carries_the_forms_z_values`: `_job()` on a tab stub whose `_z_option_values` returns a `plane`
  setting; the dict's `"z"` holds the index, not the number. Drive it through the real dialog builder if
  `tests/test_nanowell_preview_job.py` already builds one; otherwise this test is the one that does (§7.8 rule 3).
- `test_compute_passes_a_zspec_and_an_old_job_runs`: a monkeypatched `preview_timepoint` records its `z_spec`;
  a job without `"z"` gives `None`.
- `test_playground_montage_of_a_stack_uses_best_focus_and_says_so`: `montage_from_archive` on a two-tile stack
  archive returns a montage (not the `is not a single 2-D plane` refusal) whose caption is the sentence above.

**Wrong implementation.** A preview that reads the member with the run's reduction (a max projection) for both
locating and counting: plausible, and different from the run in every stack. A job that carries the handling but
not the range or the stride.

**Break it.** In `preview_timepoint`, locate on `measure_phase_frame(...).image` instead of the geometry frame's:
under `plane` 4, `test_preview_locates_on_the_runs_geometry_images` (run with `plane` as a second parametrisation)
fails on the montage bytes. Drop `"range_index"` from `_job`'s `"z"`: `test_the_job_carries_the_forms_z_values`
fails naming the key.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_nanowell_preview.py
tests/test_zstack_nanowell_preview_job.py tests/test_nanowell_preview.py tests/test_nanowell_preview_job.py
tests/test_playground_nanowell_compute.py tests/test_one_image_reader.py`.

**Docs.** ARCHITECTURE.md §6.2i (*Test detection*'s reads) and the Playground's nanowell search (§6.2k or wherever
`montage_from_archive` is described). README_WellViewer.md: *Test detection…* on a Z stack shows the wells where
the run will find them and says which planes it used.

**Review.** That the preview and the run share the two read functions rather than two copies; that the preview's
plane numbers are 1-based in text and 0-based in data; the Playground's default for a stack archive with no run
(best focus) is a choice the reviewer should confirm against §8a Q15.

**Files.** `pipeline/nanowell_tiles.py`, `pipeline/nanowell_preview.py`, `pipeline/nanowell_task.py` (only the
`_read_tif` removal), `services/nanowell_preview_job.py`, `analyze/nanowell_preview.py`,
`review/features/image_browser/playground/nanowell_compute.py`, `tests/test_one_image_reader.py`,
`tests/test_zstack_nanowell_preview.py`, `tests/test_zstack_nanowell_preview_job.py`, `tests/_lanes.py`,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

**Stage-2 part (after N5; a separate pull request).** Under `volume`, `preview_timepoint` measures with N5's 3-D
path on the measurement stack (`TileReads`' volume read, N5) and each crop carries `labels` as the cell
**footprints** (V3's `cell_footprints`) over the **locating plane**'s rim image, with `"plane": "locating"` in the
crop dict; the note says `"Cells segmented in 3-D over planes 2 to 9; outlines are each cell's footprint"`. Test:
`test_volume_preview_crops_show_footprints` in `tests/test_zstack_nanowell_preview.py`, against N12's rendered
volume (a cell spanning planes 3–5 shows one outline, not three). Files: the same as above, plus nothing new.

#### G1 — Registration runs on the geometry image, and a non-2-D tile raises

Must land first: **N1** (the geometry image exists, so nothing legitimate passes a stack any more).

**Reproduce first.** The scratchpad probe of N1's *Reproduce first* point 2, on `(3, 64, 64)` tiles:
`correlate_overlap` (`pipeline/tile_register.py:613`; check at 631–632) returns `OverlapShift(False, "Tiles must be
2-D images")`; `_AperiodicTiles.get` (399–404) returns `None` for `np.ndim(image) != 2`, the same value it returns for
a tile with no image; `register_tiles` (819–844) therefore places every tile `recorded` and returns **no warning**;
`build_montage` (908) raises `ValueError: cannot reshape array of size 12288 into shape (3,1,64,1)`, a message that
names neither the tile nor the cause. **The tracker says all four "return `None` or `ok=False`"; `build_montage`
raises, and `register_tiles` is the silent one** (contradictions list). In `nanowell_run.locate_timepoint`
(538–677) the images are also read before registration by `_contrast_lattice`, `working_pitch`, `_tile_diameter`
and `_tile_fit` (575–585), each of which would fail its own way on a stack. The only non-test callers are
`nanowell_run.py:588` (`register_tiles`), `595` and `704` (`build_montage`), `tile_register.py:201`
(`_AperiodicTiles`), `695` (`correlate_overlap`) and `nanowell_seams.py:98` (`fused_crop`).

**Change.**

1. `pipeline/tile_register.py`: `_require_2d(tile_id, image) -> None` raising `ValueError(f"Tile {tile_id} is a
   {ndim}-D array of shape {shape}; registration takes one 2-D image per tile, the tile's geometry image.")`.
   Called by `correlate_overlap` (replacing the `ok=False` return; the function has no tile ids, so it names
   `"i"` and `"j"`, and `overlap_constraints` (679) checks with real ids before calling it), by
   `_AperiodicTiles.get` (a missing image stays `None`; a non-2-D one raises), by `register_tiles` over every image
   at entry when `images` is given, and by `build_montage` over every image. `fused_crop` (967) is G2's: it stays
   2-D in stage 1, and gets the same check now so a stack cannot reach it silently before G2.
2. `pipeline/nanowell_run.py`: `locate_timepoint` checks its `images` at entry with the same helper (imported), so
   the first failure names the tile before `_contrast_lattice` runs; `_rebuilt` (693) too, before `build_montage`.
   No `try` turns it into a status: a stack reaching geometry is a programming error after N1, and the well's
   traceback in `errors/` is the right record of it.
3. `pipeline/nanowell_located.py`: nothing. The tracker lists it for this row, but the refusal of a located result
   made under another geometry rule is N1's (`refuse_unfitting_folder`'s new keyword).
4. "Registration runs on the geometry image of N1" needs no code here beyond N1: `located_for` hands
   `locate_timepoint` the geometry images. The test below holds it.

**Tests.** In `tests/test_tile_register.py` (`NANOWELL_FEATURE_FILES`; already there), new cases:

- `test_a_stack_passed_to_registration_raises_naming_the_tile[fn]`, parametrised over `register_tiles`,
  `build_montage`, `correlate_overlap`, `fused_crop` and `_AperiodicTiles.get`: each raises `ValueError` whose message
  contains the tile id (or `i`/`j`) and the shape. Rejects the current `ok=False`/`None`/silent `recorded`.
- `test_a_missing_tile_is_still_none`: `_AperiodicTiles.get` for a tile with no image returns `None` (the change must
  not turn an acquisition gap into an error).

In `tests/test_zstack_nanowell_geometry.py` (N1's file): `test_locating_receives_two_d_geometry_images`: a spy on
`nr.locate_timepoint` through `process_well_zip` sees only 2-D arrays, each equal to its tile's focus plane.

**Wrong implementation.** Raising only in `register_tiles` (the montage still crashes with numpy's message, and a
direct `correlate_overlap` caller still gets `ok=False`); turning `_AperiodicTiles`' missing-image `None` into an
error as well.

**Break it.** Restore `correlate_overlap`'s `return OverlapShift(False, "Tiles must be 2-D images")`:
`test_a_stack_passed_to_registration_raises_naming_the_tile[correlate_overlap]` fails with `DID NOT RAISE`.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_tile_register.py tests/test_zstack_nanowell_geometry.py
tests/test_nanowell_run.py`.

**Docs.** ARCHITECTURE.md §6.2f: registration takes one 2-D image per tile and raises otherwise.

**Review.** That every entry point raises with the tile named; that no caller catches the new `ValueError` into a
status; that the existing 2-D tests are untouched.

**Files.** `pipeline/tile_register.py`, `pipeline/nanowell_run.py`, `tests/test_tile_register.py`,
`tests/test_zstack_nanowell_geometry.py`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### G4 — A rendered stack registers where its geometry plane alone registers; a raw stack is refused

Must land first: **G1**, **N1**, and **M11** (it builds `tests/_nanowell_stack.py`).

**Reproduce first.** Nothing tests registration on anything but a 2-D tile set today: `tests/test_tile_register.py`
renders tiles "from a known array" (its roster line, `tests/_lanes.py:355`). After G1 the raw-stack refusal exists
but is pinned only at the function level; this row pins both halves against a rendered stack through the run's
geometry path.

**Change.** Tests only.

**Tests.** In `tests/test_tile_register.py`:

- `test_a_rendered_stack_registers_where_its_geometry_planes_register`: a 3 × 3 rendered well made a seven-plane
  stack with focus planes differing by tile and a sub-pixel lateral drift of a few tenths of a pixel between planes
  (M11's model); the geometry images taken with N1's `geometry_frame` under `best_focus`; `register_tiles` on them
  gives positions equal (to 1e-6 µm) to `register_tiles` on a 2-D tile set made of each tile's focus plane, and
  within a tenth of a pixel of the rendered truth. Rejects geometry taken from page 0 or a projection: the fixture's
  page 0 is defocused enough that at least one pair falls to `recorded` there, so the positions differ.
- `test_a_raw_stack_is_refused_loudly`: the same stacks passed raw to `register_tiles` raise G1's `ValueError`
  naming the first tile.

**Wrong implementation.** A geometry read that projects (`max`) instead of picking a plane: on this fixture the
max projection keeps the overlap correlation working, so the positions may agree to a pixel; the first test asserts
equality with the per-tile focus planes to 1e-6, which a projection does not meet.

**Break it.** Make `geometry_frame` use `ZSpec("max", ...)`: the first test fails with the largest position
difference in its message.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_tile_register.py`.

**Docs.** None beyond G1's.

**Review.** That the fixture really does make page 0 fail (assert it inside the test, so a renderer change that
makes page 0 sharp fails loudly instead of making the test vacuous).

**Files.** `tests/test_tile_register.py`, `tests/_lanes.py` (only if the file's roster description changes).

#### N5 — *Whole volume* in nanowell mode: 3-D objects counted once, §8a Q17's site measures

Must land first: **N1**, **G1**, **V1b** (the volume path: `pipeline/zstack_volume.py`'s `VolumeScale`,
`load_volume`; `pipeline/zstack_quantify.py`'s `cell_footprints`), **V1** (`pipeline.cellpose.segment_volume`,
`Z_VOLUME_NEEDS_STEP`), **V3** (the volume columns and their rules), and **M10** (a GPU host: is 3-D Cellpose usable
on label-free phase crops of a nanowell at all). **G2** lands with or just after it (fused sites). Stage 2.

The row is written in two branches, chosen by M10's result as it is written into §4. **Branch A** if M10 shows 3-D
Cellpose finds the rendered phase cells (its record's per-crop matching score at or above the threshold §4's M10
row states once it is run; if the row states none, the orchestrator asks the user before handing this out).
**Branch B** if it does not.

**Questions for the user before any code (CLAUDE.md §7.11: every control on the page is a requirement until
the user says otherwise).** The nanowell segmenter has four controls that mean something different on a volume,
and none of §8 or §8a decides them. Each goes to the user with what each answer computes:

1. **`--nanowell_segment_on rim`** (the default, `cli_args.py:596`): the rim-divided input is built from the
   template, which exists on the locating plane only (§8a Q16a's template per plane is deferred with N4). Choices:
   (a) divide every plane of the stack by the locating plane's template (out-of-focus planes are divided by an
   in-focus rim, which leaves a ring artefact away from focus); (b) give the 3-D segmenter the stack as imaged
   (`raw`) whatever the setting says, and say so in the run log and Details; (c) refuse `rim` with *Whole volume*.
2. **`--nanowell_segment_scale`** (`levelled` default, 619): the range a crop is scaled by is measured on one 2-D
   image today (`segmenter_scale`, `nanowell_measure.py:844`). Choices: the locating plane's range for every plane,
   or the whole stack's range.
3. **`--nanowell_segment_scope tile`** (615): a whole 3-D tile is a much larger Cellpose input than a crop stack.
   Choices: allow it, with N7's memory line; or refuse it with *Whole volume*.
4. **`--nanowell_resize cell`** (628): the 3-D model's resize to the cell diameter in XY with the anisotropy in Z,
   or no resize.

The specification below assumes (a), the locating plane's range, scope allowed, and resize as in 2-D, so that a
worker has a complete design; it changes only where the user answers otherwise, and the tests named for each
control (point *Tests*, last group) are written against whichever answer is given.

**Reproduce first.**

1. Today the measurement is 2-D throughout: `segment_sites` (`nanowell_measure.py:1037–1085`) takes `h, w =
   image.shape` (1052) and builds a 2-D `out`; `crop_window` (1105) returns a 2-D window; `segment_tile` (1116) is
   2-D; `_label_sums` (1127) and `_label_centroids` (1153) compute 2-D centroids; `count_cells` (1196) assigns a
   label to a site by its centroid; `area_estimate` (1281) sums label pixels; `cell_table` (1313) writes `area_um2`
   and `mean_<channel>` from 2-D images; `site_floor_levels` (1367) and `site_fluorescence` (1380–1405) read the
   interior of a 2-D image; `nanowell_run._tile_contents` (1363–1425) wires all of these for one tile and computes
   `rim_suppress`, confluence (`_tile_confluence`, 1316), `rim_focus` (`nanowell_sites.py:241`) and
   `interior_imaged` (726) on `images[owner]`.
2. `cellpose_segmenter` (951–1013) wraps 2-D Cellpose: `accepts_range`, `accepts_size_cap`, `segment_many`,
   `cache_identity`. There is no 3-D segmenter for nanowell crops.
3. `MaskStore` (`nanowell_masks.py`) keys on the input's bytes, dtype and shape, so it already keeps a 3-D label
   image apart from a 2-D one; no change needed there.
4. `encode_outlines` (`nanowell_outlines.py:61`) encodes each cell from one 2-D label image; two cells stacked in Z
   at one XY overlap in their footprints, which one 2-D label image cannot hold.

**Change (branch A).**

1. Reads. `TileReads` (N1) gains `volume_stack(tp, tile, position=None) -> np.ndarray | None`: the stack of the
   run's planes (`z_spec.planes(depth)`, range and stride applied) for the phase (position `None`) or fluorescence
   channel at *position*, through S1's `read_stack`, float32 `(Z, Y, X)`. The geometry image (N1) is unchanged and
   remains the **locating plane**: its index is the tile's `geometry_plane_index`, and its position in the run's
   planes is `locating_position = z_spec.planes(depth).index(geometry_plane_index)`.
2. `pipeline/nanowell_measure.py`:
   - `cellpose_volume_segmenter(diameter_px, scale: VolumeScale, **options)`: the 3-D counterpart of
     `cellpose_segmenter`, built on `pipeline.cellpose.segment_volume(stack, scale=..., model=..., diameter=...,
     flow_threshold=..., cellprob_threshold=...)`; it carries `accepts_range` and `accepts_size_cap` as the 2-D one
     does, `segment_many` over crop stacks, and `cache_identity` including the anisotropy, so `MaskStore` never
     returns 2-D or other-scale masks for it. `is_volume = True` marks it.
   - `crop_window(g, px, shape, reach)` accepts a 3-D `shape` and returns `(slice(None), ys, xs)` for it (a nanowell
     is cropped in XY only; every run plane is kept).
   - `segment_sites` and `segment_tile` accept a `(Z, Y, X)` image when the segmenter `is_volume`; `out` is
     `(Z, Y, X)`; `_own_labels` (1088) judges ownership from each label's **XY** centroid; the shape check (1076)
     compares the 3-D shapes. A 2-D image with a volume segmenter, or a 3-D image with a 2-D segmenter, raises.
   - `_label_sums` and `_label_centroids` accept 3-D labels and return the voxel-mean **(y, x)** (and a separate
     `z` array for the volume columns): **a cell is counted once, at its XY centroid**, so `count_cells` (1196)
     assigns it to exactly one site whatever planes it spans. Two cells one above the other at the same XY are two
     3-D objects and count as two (§8a Q17: counts from the 3-D objects).
   - `area_estimate(labels, ..., plane: int | None = None)`: on 3-D labels it reads the slice at `plane` (the
     locating position) — §8a Q17 puts the area estimate on the locating plane.
   - `cell_table` with 3-D labels: `area_um2` is the cell's **footprint** area (V3's rule: 2-D shape on the
     projected footprint, via `zstack_quantify.cell_footprints`), `mean_<channel>` the mean over the cell's voxels
     of that channel's stack, and the volume columns of §10.1 added through V3's helper (`volume_um3` /
     `volume_vox`, `centroid_z_um` / `centroid_z_index` — the stored-page index, by V3's `np.interp` over the run's
     planes — and `z_extent_planes`, plus V3's `qc_touches_z_end`). `_um` columns only when the Z step is known
     (V1 refuses a Cellpose volume run without it, so in nanowell mode they are always present).
   - `site_fluorescence(stack, ...)` and `site_floor_levels(stack, ...)` on a `(Z, Y, X)` stack: the floor level is
     found **per plane** (the existing 2-D function on each plane; defocus changes the floor), and the site's
     integrated fluorescence is the sum over planes of each plane's interior sum less that plane's floor times the
     interior pixel count: §8a Q17's "integrated fluorescence over the whole volume". The mean is the integrated
     value over the interior voxels. A plane on which the interior is not usable makes the whole site `None` (it
     would otherwise be a sum over fewer planes, reported as if over all of them: CLAUDE.md §7's computed-as-zero
     against not-computed).
3. `pipeline/nanowell_run.py::_tile_contents` (1363–1425), with `images[owner]` the **locating plane** and a new
   `stacks` argument (`{tile: (Z, Y, X)}` measurement stacks, `None` in a 2-D run):
   - unchanged on the locating plane: `rim_suppress`, `_reference_rim`, `_tile_confluence` (confluence),
     `rim_focus` (focus), `interior_imaged`;
   - the segmenter input under answer (a): every plane of `stacks[owner]` divided as `_segmenter_rim` divides the
     locating plane, with the locating plane's template; scaled by the locating plane's `lowhigh`;
   - `counts`, `_keep_crops` (the kept crop is the locating plane's slice of the input and of the labels, so the
     Review crop is 2-D as now), `area_estimate(..., plane=locating_position)`, `_cell_rows` with the channel
     **stacks**;
   - fluorescence through the stack forms above. Keep the volume branch in a helper
     (`_tile_contents_volume`) so the function stays under the complexity threshold.
   - `_cell_rows` (1476) passes footprints to the new `nanowell_outlines.encode_footprint_outlines(footprints,
     cell_labels, px, origin)`, which encodes each cell's footprint mask as `encode_outlines` encodes a label's
     pixels (same text format, so Review reads it unchanged); `OUTLINES_VERSION` stays 1 because the format does
     not change, only what the pixels are.
4. `pipeline/nanowell_task.py`: `cell_columns` (460) appends the volume columns when the run is a volume run;
   `process_well_zip` builds the volume segmenter when `z_spec.handling == "volume"` and passes the stacks loader.
   The `VolumeScale` comes from `zstack_volume.plan_volume(args, record)` (V1b), through the `_nanowell` options.
5. `MEASURE_VERSION` (116) is **not** bumped: a volume run is already a different settings key (P1 keys
   `z_handling`; V1b keys `z_step_um`), and a bump would recompute every 2-D dataset's wells on their next
   incremental run.
6. Seam tiles under *Whole volume* need G2's 3-D blend; until G2 lands, a fused site in a volume run is unmeasured
   with the note `"fused sites are not yet measured in a Whole volume run"`, never measured on one tile's part.

**Change (branch B).** No measurement code. `z_options_from_args` and the card keep refusing *Whole volume* with
nanowell mode, and V10's interim sentence is replaced by a permanent one stating the measured reason (proposed:
`Whole volume is not offered in nanowell mode: 3-D Cellpose did not find label-free cells reliably in nanowell
crops.`); README states it with M10's figure. N7, N10, N12 and G2 are then `declined` with that reason in their
rows. Whether plane linking (V1b's other path) should be offered for nanowell volumes instead is a question for
the user; V1 refuses linking for Cellpose (`Cellpose segments the whole volume in 3-D; plane linking is not offered
for it.`), so offering it here would contradict that rule.

**Tests (branch A).** New `tests/test_zstack_nanowell_volume.py` (`NANOWELL_FEATURE_FILES`: small arrays, no
rendering, no Cellpose; a 3-D threshold segmenter stand-in with `is_volume = True` built in the file):

- `test_a_cell_spanning_three_planes_is_counted_once`: one ellipsoid over planes 2–4 in one nanowell; `count_cells`
  gives `n_cells == 1`. Rejects counting per plane (3) and per footprint pixel.
- `test_two_cells_stacked_in_z_count_as_two`: two separate objects at the same XY on planes 0–1 and 4–5: 2. Rejects
  counting footprints (1).
- `test_a_cell_is_assigned_by_its_xy_centroid`: an object whose voxels lean into the neighbouring site on one
  plane but whose voxel-mean XY lies in site A: counted in A only.
- `test_area_estimate_reads_the_locating_plane`: the area on a fixture where the locating plane's slice and the
  footprint differ by a known amount.
- `test_integrated_fluorescence_sums_every_plane_less_each_planes_floor`: a stack whose floor differs by plane and
  whose interior holds a known excess per plane; the integrated value equals the hand sum. Rejects one floor for
  all planes, and rejects the locating plane alone.
- `test_an_unusable_plane_leaves_the_site_undefined`: a NaN interior on one plane gives `None`, not a sum over
  the rest.
- `test_confluence_and_focus_are_measured_on_the_locating_plane`: `_tile_contents` with a stack in which every plane
  but the locating one is blank; confluence and focus equal those of a 2-D run on the locating plane.
- `test_cell_rows_carry_the_volume_columns`: `volume_vox`, `centroid_z_index` (stored-page index, with a stride of 2
  so index and position differ), `z_extent_planes`, and `area_um2` equal to the footprint area.
- `test_footprint_outlines_decode_to_the_footprint`: `encode_footprint_outlines` then `nanowell_outlines`' decoder
  gives the footprint mask, including for two cells whose footprints overlap.
- `test_a_volume_segmenter_refuses_a_plane_and_a_plane_segmenter_refuses_a_stack`.
- `test_the_masks_store_keeps_volume_masks_apart`: one `MaskStore`, a 2-D and a 3-D input of the same tile, two
  entries.
- One test per user answer on the four controls (for example
  `test_rim_divides_every_plane_by_the_locating_template` under answer (a)), each with a fixture in which the other
  answers give a different input.

The end-to-end run on rendered volumes with known answers is N12's.

**Tests (branch B).** In `tests/test_zstack_cli.py`: `test_whole_volume_with_nanowell_is_refused_with_the_reason`,
and the card's same sentence in V10's card test file.

**Wrong implementation.** Counting each plane's 2-D objects and summing (a cell counted once per plane it spans);
counting footprints (two stacked cells counted once); integrated fluorescence on the locating plane only, or over the
volume with one floor; the area estimate over the whole volume; `centroid_z_index` as the position in the run's
planes rather than the stored-page index.

**Break it.** In `_label_centroids`, return the centroid of the label on the locating plane instead of the voxel
mean: `test_a_cell_is_assigned_by_its_xy_centroid` fails (counted in B). In `site_fluorescence`, use plane 0's floor
for every plane: `test_integrated_fluorescence_sums_every_plane_less_each_planes_floor` fails with both sums in the
message.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_nanowell_volume.py tests/test_nanowell_run.py
tests/test_zstack_nanowell_geometry.py`, then `scripts/test.sh --nanowell` and `--nanowell-features`. The Cellpose
3-D path itself is exercised only on a GPU host, through M10's measurement tool; say so in the PR.

**Docs.** ARCHITECTURE.md §6.2h (*What is inside each nanowell*): the volume measures and which plane each comes
from; §6.2i: the reads; §6.2j: the new columns. README_WellViewer.md, *Nanowells*: what a *Whole volume* nanowell run
measures, in §8a Q17's words, and the four controls' answers.

**Review.** That every Q17 measure reads the plane Q17 names; that 2-D runs' rows and columns are byte-identical
(the volume columns only in a volume run); that the user's answers to the four questions are what the code does;
that no fused site is measured on part of its pixels.

**Files (branch A).** `pipeline/nanowell_measure.py`, `pipeline/nanowell_run.py`, `pipeline/nanowell_task.py`,
`pipeline/nanowell_tiles.py`, `pipeline/nanowell_outlines.py`, `pipeline/cellpose.py` (only if V1's `segment_volume`
needs a batch form for crop stacks), `tests/test_zstack_nanowell_volume.py`, `tests/_lanes.py`,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`. **Files (branch B).**
`pipeline/cli_args.py`, `analyze/z_stack_section.py`, `tests/test_zstack_cli.py`, V10's card test file,
`_Docs/Markdowns/README_WellViewer.md`, `_Docs/Markdowns/Z_STACK_TRACKER.md` (the declined rows).

#### N7 — Analyze and the CLI allow nanowell mode with *Whole volume*; preflight states time and memory

Must land first: **N5 (branch A)**, **V10** (the card's *Whole volume* value, its interim nanowell sentence, and
`analyze/z_volume_preflight.py::volume_cost_report`), **N2** (the stack terms), and **M8** (segmentation time and GPU
memory of one nanowell well in a volume run, on a GPU host). Under N5 branch B this row is `declined`.

**Reproduce first.**

1. After V10, `z_options_from_args` and P5/V10's `_z_validation_error` refuse `volume` with nanowell mode with
   `Whole volume is not yet available in nanowell mode.` (`spec_V.md` V10). Nothing else stands between the card
   and N5's measurement.
2. `analyze/nanowell_section.py:496 _nanowell_validation_error` calls `nanowell_input_report` (520) and logs each
   warning once (`_nanowell_log_once`, 527); nothing there knows the Z handling. `volume_cost_report` (V10) states
   the volume cost of a per-field run and knows nothing of nanowell crops, which are the unit of nanowell work
   (`CROP_BATCH = 32`, `nanowell_measure.py:1034`).
3. `analyze/nanowell_controls.py` builds the segmenter controls (`segment_on`, `segment_scope`, `segment_scale`,
   `resize`); none is aware of the handling, so whatever the user decided for N5's four questions has no card
   side yet.

**Change.**

1. `pipeline/cli_args.py`: delete the nanowell half of V10's interim refusal (`z_options_from_args`); add the CLI
   side of N5's answers (for example, under answer (c) to question 1, refuse `--nanowell_segment_on rim` with
   `--z_handling volume`, with the sentence the user approves). `nanowell_options_from_args` (728–800) passes the
   handling into the `_nanowell` options so `nanowell_task` can build the volume segmenter.
2. `util/settings_digest.py`: every flag N5's answers add is keyed in `KEYED_ON` with its reason. `z_handling`,
   `z_step_um` and the range keys already are (P1, V1b). Add a test that a nanowell run's settings key changes with
   `z_handling` (the nanowell task uses the run's digest, `nanowell_task.py:_prior_state` 524 keyed on
   `settings_key`).
3. `pipeline/nanowell_parallel.py`: two constants set from M8's record, each with the figure, host, GPU and date
   beside it: `VOLUME_SECONDS_PER_CROP_PLANE` and `VOLUME_GPU_BYTES_PER_CROP_VOXEL`; and
   `nanowell_volume_cost(record, opts, *, planes) -> NanowellVolumeCost(seconds, gpu_bytes, host_bytes)`, Qt-free,
   from the record's tiles, `z_planes`, `tile_size_px` and the format's pitch (nanowells per tile). The run's
   `_tile_threads_why` uses the same `gpu_bytes` for its GPU limit, so the run and the form cannot disagree (the
   rule V1b states for `volume_worker_cap`).
4. `analyze/nanowell_preflight.py`: `nanowell_input_report` adds the volume line when the handling is `volume`:
   proposed `"Whole volume: about 3 h 10 min for 96 wells (30 tiles × 11 planes each), and about 6.2 GB of GPU
   memory per batch of 32 nanowells; without a GPU it is not practical."` The figures come from
   `nanowell_volume_cost`. It reads no image (the function's contract).
5. `analyze/nanowell_section.py`: `_nanowell_validation_error` passes the handling to the report; the card side of
   N5's answers (a refused combination as a run problem with the same sentence as the CLI).
6. `analyze/nanowell_controls.py`: a control the user's answers make unavailable under *Whole volume* is disabled
   with its reason in its tooltip (the pattern the form already uses for disabled values), never hidden.
7. `analyze/z_stack_section.py`: the nanowell half of V10's interim sentence is deleted from `_z_validation_error`.

**Tests.** New `tests/test_zstack_nanowell_card.py` (`NANOWELL_FEATURE_FILES`), through the real Analyze tab builder
(`tests/_analyze_tab.py`), with nanowell mode on and *Whole volume* chosen:

- `test_whole_volume_with_nanowell_is_offered_and_runs_the_flags`: no run problem; the argv carries `--z_handling
  volume` and `--nanowell_format`. Rejects V10's interim refusal left in place.
- `test_the_preflight_states_time_and_gpu_memory`: on an acquisition record of 2 wells × 4 tiles × 11 planes, the
  logged line is the sentence above with the numbers `nanowell_volume_cost` gives for that record (computed in the
  test from the constants, so a change of constant does not break the test, but a formula that ignores the planes
  does: the fixture is chosen so 1 plane and 11 planes give different minutes).
- one test per control N5's answers disable: the control is disabled with its reason, and choosing it from the CLI
  is refused with the same sentence.

In `tests/test_zstack_cli.py`: `test_nanowell_with_whole_volume_is_accepted`. In the digest's test file:
`test_the_nanowell_settings_key_changes_with_the_handling`.

**Wrong implementation.** A preflight line from V10's per-field cost (it counts fields, not nanowell crops, and is
off by the crops per tile); constants typed without M8's record; a control hidden rather than disabled.

**Break it.** In `nanowell_volume_cost`, drop the plane factor: `test_the_preflight_states_time_and_gpu_memory` fails
with both minute figures in its message.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_nanowell_card.py tests/test_zstack_cli.py
tests/test_nanowell_form.py` plus the digest test file; this touches the form, so also `scripts/test.sh --ui` if any
row is added to the card (CLAUDE.md §2: UI tests run only locally).

**Docs.** README_WellViewer.md, *Nanowell arrays*: *Whole volume* with nanowell mode, the preflight line, the
controls that change meaning. ARCHITECTURE.md §6.2i: `nanowell_volume_cost` and its two constants.

**Review.** That M8's numbers and provenance are in the comments; that the form and the run use one cost function;
that the card's and the CLI's sentences are one constant each.

**Files.** `pipeline/cli_args.py`, `util/settings_digest.py`, `pipeline/nanowell_parallel.py`,
`pipeline/nanowell_run.py` (only `_tile_threads_why`'s GPU term), `analyze/nanowell_preflight.py`,
`analyze/nanowell_section.py`, `analyze/nanowell_controls.py`, `analyze/z_stack_section.py`,
`tests/test_zstack_nanowell_card.py`, `tests/test_zstack_cli.py`, the settings-digest test file, `tests/_lanes.py`,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

#### N10 — The Nanowells page on a volume run: the new columns, the labels, the crops

Must land first: **N5 (branch A)**, **V8** (the volume columns reach the pickers, size classes and debris gate;
its `qc_params.size_column`), and **N9** (the page reads stacks through the Z view). Under N5 branch B this row is
`declined`.

**Reproduce first.**

1. The page's metrics are `distribution_compute.METRICS` (38–52), a static dict; `series_compute.site_metrics`
   (246–331) derives `n`, `c`, `brightness_<ch>` and `signal_<ch>` from the site and cell tables;
   `series_compute.metric_kinds` (421–433) types them; `observation_compute._metric_specs` (40–66) turns them into
   the plot tools' observations; `subset_compute.py:81, 163–240` and `controller.py:32, 819–832` read `METRICS` too.
   None knows a volume column.
2. `collect._cell_brightness` (240–276) averages `<token>_mean_intensity` per nanowell and reads nothing else per
   cell for the page's metrics; `collect.CELL_AREA_COLUMNS = AREA_COLS` (564) feeds the size classes with an area.
3. `metric_label` (55) says "Cell fluorescence (mean per cell)" and "Nanowell fluorescence (total)"; in a volume run
   those are a mean over a cell's voxels and a total over the volume, and confluence is measured on the locating
   plane (§8a Q17), none of which the label says.
4. `cell_outline_compute.py` (89 lines: `well_outlines` 33, `outline_in_crop` 64, `crop_outlines` 79) draws the
   stored outlines on a crop; after N5 those are footprints, which it would draw as if they were a cell's outline
   on the shown plane.

**Change.**

1. `review/features/nanowell/collect.py`: `_cell_brightness` also averages `volume_um3` per nanowell into
   `cell_volume` when the column is present (one pass, the same groupby); the data object gains `is_volume: bool`
   from the dataset's `z` block (`handling == "volume"`, read through `domain/viewer_state.read_pipeline_info`).
   The size classes read `qc_params.size_column(columns)` (V8) instead of `AREA_COLS`.
2. `distribution_compute.py`: `METRICS` gains `"volume": ("Cell volume (mean per cell)", False)`; a function
   `available_metrics(data) -> tuple[str, ...]` drops `volume` when `not data.is_volume`. Every reader listed in
   point 1 of *Reproduce first* takes its keys from `available_metrics` rather than from `METRICS` directly
   (subset, controller, observations, the page's Metric list). `metric_label(..., volume: bool = False)`:
   `"Cell fluorescence (mean per cell, over its volume)"`, `"Nanowell fluorescence (total over the volume)"`,
   `"Confluence (on the locating plane)"`, `"Cell volume (mean per cell, µm³)"`.
3. `series_compute.py`: `site_metrics` carries `volume` like `brightness_<ch>` (masked by `measurable`, a baseline,
   a fold change `volume_fc` through `_ratio`); `metric_kinds` types `volume` as `("value", "volume")` and
   `volume_fc` as `("fc", "volume")`. Every control the sibling value metrics honour (moving average, baseline,
   the fixed cohort, the statistics tests) is honoured by passing `volume` through the same calls (CLAUDE.md §7.11
   #1); no exclusion.
4. `observation_compute._metric_specs`: the `volume` spec with the mean as its well statistic.
5. `cell_outline_compute.py`: in a volume dataset, `crop_outlines` returns each outline marked as a footprint, and
   the drawing code (the page's crop renderer) draws it dashed with the crop's caption `"outlines are each cell's
   footprint over its planes"`. This is the rule §6.14 gives for a projection view; in nanowell mode it applies on
   a plane view too, because the run stores footprints, not each plane's slice (contradictions list).

**Tests.** New `tests/test_zstack_nanowell_volume_page.py` (`NANOWELL_FEATURE_FILES`), on a synthetic volume
dataset written by hand (a site table, a cell table with the volume columns, a `pipeline_info.json` with `z.handling
= "volume"`), and a 2-D twin without them:

- `test_cell_volume_is_offered_only_on_a_volume_dataset`: `available_metrics` and the page's Metric list contain
  `volume` there and not on the twin.
- `test_cell_volume_is_the_mean_of_the_cells_volumes_per_nanowell`: two cells of 100 and 300 µm³ give 200.
  Rejects a sum, and rejects a median (the fixture has three cells where the median differs).
- `test_volume_honours_the_moving_average`: with the page's moving average on, `volume` changes as `brightness`
  does over the same timepoints (§7.11 #6's shape: `tests/test_nanowell_rare_moving_average.py`).
- `test_the_labels_say_where_each_measure_comes_from`: the four label strings exactly, and the twin's unchanged.
- `test_footprints_are_drawn_dashed_with_the_caption`: through the real page builder (§7.8 rule 3), the crop's
  outline artists have a dashed linestyle on the volume dataset and a solid one on the twin.
- `test_size_classes_use_the_volume_column` (with V8's `size_column`).

**Wrong implementation.** `volume` added to `METRICS` with no availability filter (offered on every 2-D dataset,
drawing nothing); labels changed for every dataset; footprints drawn solid on a plane view.

**Break it.** Return `METRICS` keys unfiltered from `available_metrics`:
`test_cell_volume_is_offered_only_on_a_volume_dataset` fails on the twin.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_nanowell_volume_page.py
tests/test_nanowell_rare_moving_average.py`, then `scripts/test.sh --nanowell-features`; the page's layout tests
locally (`scripts/test.sh --ui`), since a longer label can change a control's fit.

**Docs.** ARCHITECTURE.md §6.2j and §6.2l (the metric and its availability); README_WellViewer.md, *Nanowells* and
*What is measured*: the volume metric and the three changed labels.

**Review.** That every `METRICS` reader goes through `available_metrics` (grep `METRICS` under
`review/features/nanowell/`); that the 2-D page is unchanged; that the label strings are said once.

**Files.** `review/features/nanowell/collect.py`, `distribution_compute.py`, `series_compute.py`,
`observation_compute.py`, `cell_outline_compute.py`, `subset_compute.py`, `controller.py`, the page's crop renderer
module (the caller of `crop_outlines`), `tests/test_zstack_nanowell_volume_page.py`, `tests/_lanes.py`,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

#### N12 — Rendered nanowell stacks with known answers, end to end

Must land first: **N5 (branch A)**, **G2** (fused sites), **M11** (`tests/_nanowell_stack.py`). Under N5 branch B
this row is `declined`.

**Reproduce first.** `tests/test_nanowell_test_helpers_stay_cheap.py` holds the 2-D painter (`paint_cell`,
`tests/_nanowell_run_fixture.py:57`) and the tile renderer to an oracle and to a time bound (0.03 s measured for
painting against 1 s allowed; ~2 ms for a remembered render against 0.3 s). There is no 3-D painter and no
end-to-end nanowell test on a stack.

**Change.**

1. `tests/_nanowell_stack.py` gains `paint_cell_3d(stack_tiles, site_um, *, z_centre, z_radius_planes, dx_um=0.0,
   dy_um=0.0, radius_px=4.0, amount=0.35, channel="phase")`: an ellipsoid painted only into the bounding box of each
   tile it touches (the 2-D painter's cost rule), into the phase stack and, given `channel`, a fluorescence stack
   with a known per-voxel excess, returning the voxel count it painted per tile.
2. The cheapness file gains the 3-D painter's oracle (a whole-stack painter, as the 2-D file keeps its whole-tile
   one) and a time bound set from a measured figure, with both numbers in its docstring.
3. New `tests/test_zstack_nanowell_volume_run.py` (`NANOWELL_E2E_FILES`, with its measured cost), through
   `nanowell_task.process_well_zip` under `--z_handling volume` with a 3-D threshold segmenter stand-in (no Cellpose
   in CI; `pytest.importorskip("cellpose")` for one optional test that uses the real 3-D model):
   - `test_known_counts_per_nanowell`: a 2 × 2 well, seven planes, cells painted with known XY and Z: one cell over
     three planes, two cells stacked in Z, one cell on a tile seam (counted once, by G2's fused site), empty
     nanowells; the site table's `n_cells` equals the painted counts exactly.
   - `test_known_integrated_fluorescence_over_the_volume`: the site table's integrated fluorescence equals the
     painted excess summed over voxels, within the painter's anti-aliasing (stated in the test).
   - `test_known_cell_volumes_and_z_centres`: `volume_vox` and `centroid_z_index` per cell row against the painter's
     return values, with a stride of 2 so index and position differ.
   - `test_confluence_and_focus_follow_the_locating_plane`: the site values equal a 2-D run on an archive of each
     tile's locating plane.
   - `test_two_d_run_of_the_same_plate_is_unchanged`: the same plate's page-0 archive run without a handling gives
     today's site table byte for byte (a guard on the 2-D path).

**Tests.** As above; each asserts values, not properties (§7.8 rule 1), and the fixture places the stacked pair
where a per-plane count gives 4 and a footprint count gives 1, so both wrong counts fail.

**Wrong implementation.** A fixture in which every cell sits on one plane (a per-plane count and a 3-D count then
agree, and the test measures nothing); a painter that paints whole tiles (correct, and the lane slows).

**Break it.** In N5's `_label_centroids`, take the centroid of the first plane: `test_known_counts_per_nanowell`
fails on the nanowell whose cell leans across a site border on its first plane.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_nanowell_volume_run.py
tests/test_nanowell_test_helpers_stay_cheap.py`, then `scripts/test.sh --nanowell`. Record the new file's cost in its
roster line.

**Docs.** ARCHITECTURE.md §10.4 (or wherever the nanowell lanes' fixtures are described): the 3-D painter and its
cost rule. Z_STACK_TRACKER D3's wording ("rendered data only") stands.

**Review.** That the painter's oracle and bound are in the cheapness file; that the roster entry carries a measured
cost; that every number asserted is derived from the painter's own return values, not typed.

**Files.** `tests/_nanowell_stack.py`, `tests/test_nanowell_test_helpers_stay_cheap.py`,
`tests/test_zstack_nanowell_volume_run.py`, `tests/_lanes.py`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### G2 — Seam tiles and fused crops of a volume, at the registered positions

Must land first: **G1**, **N5 (branch A)**, **M11** (it decides that one registration serves every plane). Per-plane
blending for *Each plane separately* is deferred with N3. Under N5 branch B this row is `declined`.

**Reproduce first.** `pipeline/nanowell_seams.py::_blend` (90–108) calls `tile_register.fused_crop` (967–1016),
which samples each covering tile with `ndimage.map_coordinates(image, [v, u], order=1)` (998) on a 2-D image and
weights by distance from the tile's edge; after G1 it refuses a 3-D tile. `_blended_loader` (63–76) blends a channel
onto a seam tile's pixels and caches it; `_blend` fills uncovered pixels with the image's median (104–106).
`SeamTiles.channels` (55–60) wraps each channel loader. In a volume run the channel loaders return stacks (N5), so
every fused site is unmeasurable until this row (N5 point 6 marks them).

**Change.**

1. `pipeline/tile_register.py::fused_crop`: accepts tiles whose images are all 2-D or all `(Z, Y, X)` with one depth;
   a 3-D tile set is blended plane by plane with **the same** sampling coordinates and weights (computed once, applied
   to each plane), returning a `(Z, n, n)` crop; `FusedCrop`'s attribution, fractions and coverage are computed once
   (they are geometric). Mixed depths raise naming the tiles and depths. G1's `_require_2d` becomes
   `_require_2d_or_volume` for this function only.
2. `pipeline/nanowell_seams.py::_blend`: the median fill is per plane; the origin arithmetic is unchanged.
   `_blended_loader` needs no change beyond passing the stacks through.
3. The seam tile's **locating plane** (for N5's confluence, focus and area estimate) is that of the tile the site is
   reported under (`SeamTiles.reported`); its geometry image is blended in 2-D as now. Say this in the docstring:
   neighbouring tiles' locating planes can differ (M12 measures how often), and a fused locating image blends two
   focus planes.

**Tests.** In `tests/test_tile_register.py`:

- `test_a_fused_crop_of_stacks_is_each_planes_fused_crop`: three planes of two overlapping tiles; the 3-D crop's
  plane k equals `fused_crop` of the two tiles' plane k exactly. Rejects blending a projection, and rejects
  recomputing positions per plane.
- `test_mixed_depths_are_refused_naming_the_tiles`.

In `tests/test_zstack_nanowell_volume.py` (N5's file): `test_a_fused_site_in_a_volume_run_is_measured_once`: a cell
on a seam counted once and its fluorescence summed over the blended volume.

**Wrong implementation.** Blending each plane with its own call to `fused_crop` (same result, Z times the geometric
work, and an attribution that could differ by plane if a future change made it content-dependent); blending the max
projection.

**Break it.** In the 3-D branch, compute the weights once but sample only plane 0 and broadcast:
`test_a_fused_crop_of_stacks_is_each_planes_fused_crop` fails on plane 1.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_tile_register.py tests/test_zstack_nanowell_volume.py`.

**Docs.** ARCHITECTURE.md §6.2f (fused crops of a volume) and §6.2i (seam tiles in a volume run).

**Review.** That geometry is computed once per crop; that 2-D behaviour is byte-identical.

**Files.** `pipeline/tile_register.py`, `pipeline/nanowell_seams.py`, `tests/test_tile_register.py`,
`tests/test_zstack_nanowell_volume.py`, `_Docs/Markdowns/ARCHITECTURE.md`.


### 10.11 Section E

Written against HEAD `cf93496` on `claude/kind-hypatia-zqnzam`; every file:line below is as of that commit. Names
follow §10.1 and the specifications of sections H/S (`spec_HS`), P, I, R, K and V: `pipeline.zstack.read_stack`,
`read_plane`, `page_count`, `reduce_stack`, `write_stack`, `ZSpec`; `pipeline.zstack.colour_or_stack` (H1, moved by
S1); `pipeline.io.load_2d_reduced` and `ReducedFrame` (P2); `pipeline/zstack_record.read_z_block` (P1/P3);
`pipeline.field_quality_record.FOCUS_PLANE_KEY` (P3); `util.acquisition_record.dataset_z` (I5);
`datasets/import_loose/import_loose_compute.stack_groups` (I7); `review/domain/z_view.ZView` (R1);
`tests/_page_datasets.image_plate(..., planes=)` and the `stacks` page dataset (R14); `tests/fixtures/tracked_dataset`
(K11). Where this section needs a name nobody rules, it proposes one and lists it at the end.

**A lane for the public data, used by every E row.** E1 creates it; E2, E3, E6 and E7 put their files in it. It is
designed to sit beside the three gated lanes of CLAUDE.md §2 and to behave like them in every respect except one
(the cache):

- **Roster** `tests/_lanes.py::PUBLIC_DATA_FILES` (dict file name → reason), **marker** `public_data` (registered in
  `pyproject.toml`'s `markers`, applied by `tests/conftest.py::pytest_collection_modifyitems` from the roster, as the
  other three are), **flag** `scripts/test.sh --public-data` (`MARK="public_data and not slow"`), **gate**
  `GATES["public-data"]` in `tests/_lanes.py`, so `scripts/lane_needed.py public-data` selects the reached files the
  same way it does for `remote`. The fast lane's `FAST` marker gains `and not public_data`.
- **What is in it.** Only the *short forms*: three timepoints of `Fluo-N3DH-CHO`, three of `tubhiswt-4D`. The full
  forms (92 and 43 timepoints) are marked `slow` as well, so the lane never runs them; they are run by hand,
  `scripts/test.sh tests/<file> -m ""`, a file at a time, before a stage closes.
- **The cache.** Downloads land in `ALLWELL_PUBLIC_DATA_DIR`, default `~/.cache/allwell-zstack-data` (the location
  `spec_HS` M5 already uses), outside the tree. A test asks for a dataset through `tests/_public_data.require(name)`;
  a dataset that is cached and verified is returned without touching the network; one that is not is fetched once;
  a fetch the network refuses **skips** the test with the reason (the host and the error), except when
  `ALLWELL_PUBLIC_DATA_REQUIRED=1`, which turns the skip into a failure. CI sets that variable, because a lane that
  skips silently in CI is a guard that reads as run and is not (CLAUDE.md §2, `requirements-dev.txt`'s Parquet note).
- **CI.** One job, `public-data`, written like the `features` job in `.github/workflows/ci.yml` (about line 225): it
  asks `python scripts/lane_needed.py public-data --base origin/<base>` on a pull request and runs only what is
  reached, or nothing; it runs whole on a push to `main` and under the `full-ci` label. Before the run it restores
  `actions/cache@v4` at `~/.cache/allwell-zstack-data` keyed on `hashFiles('scripts/fetch_public_data.py')` (the file
  that holds the URLs, sizes and hashes), so a cache hit fetches nothing and a miss fetches about 217 MB once per
  change to the manifest. `timeout-minutes: 20`. Its test step is `scripts/test.sh --public-data
  --junitxml=.pytest-report.xml || true` followed by `python scripts/junit_gate.py .pytest-report.xml`, as every other
  job. That is the "no 200 MB on every run" rule: a pull request that reaches no public-data test starts no
  download, and one that does reads the cache.
- **Why a gated lane and not `slow`.** `slow` means "never in CI" here, and a pipeline change that broke a real
  file's decode would then reach `main` unseen. The short forms take seconds of pipeline time each with the
  classical segmenter (below), so gating them on reach is the right cost.

**The segmenter every E run uses.** `--segmentation_method classical_threshold` (`pipeline/cli_args.py:96–110`), which
needs nothing beyond scipy and scikit-image (`tests/test_segmentation_e2e.py:18–23` says the same), so the E tests run
on the test stack. StarDist and Cellpose variants are separate tests that `importorskip` their stack, exactly as
`tests/test_pipeline_e2e.py:22–25` does, and are run where that stack exists.

#### E0 — A compressed TIF the app cannot decode: established on each install path, made loud, and decodable in the test stack

Must land first: nothing. Lands before H1, H2, H7 and P2 if possible, because it edits `pipeline/io.py`'s read line
(`load_2d_gray_with_ceiling`, line 154) that each of them moves; if one of them has landed, the edit moves with the
read (into `pipeline.zstack.read_plane` / `read_stack` once S1 exists) and the test below is unchanged.

**Reproduce first.**

1. In the test venv (`~/.allwell-test-venv`, tifffile 2023.9.26) `python -c "import imagecodecs"` raises
   `ModuleNotFoundError`, and `tifffile.imread` on an LZW file raises
   `ValueError: <COMPRESSION.LZW: 5> requires the 'imagecodecs' package` (reproduced on a 5-page LZW file; tifffile
   turns the codec lookup's `AttributeError`/`ImportError` into a `KeyError` and then that `ValueError`).
2. **The tracker's account of the GUI path is wrong.** §4a says "no line of `requirements.txt` begins with it".
   True, but `requirements.txt:168` is `-r requirements-remote.txt`, and `requirements-remote.txt:39` pins
   `imagecodecs==2023.9.18`; `requirements-remote-cellpose.txt:29` pins the same; the PyInstaller spec lists
   `imagecodecs` as a hidden import (`_Docs/_Installation/all_well.spec:455`) and bundles every compiled codec with
   `collect_all("imagecodecs")` (line 719), with a comment naming exactly the `lzw_decode` failure that bundling the
   shim alone produced. So the GUI install and the remote install have it; the built app has it by construction of
   the spec (read, not run: no macOS build here). Only the **test stack** lacks it:
   `tests/requirements-dev.txt:49` pins `tifffile==2023.9.26` and nothing else.
3. **What the app does without it, per surface** (run each in a subprocess with `sys.modules["imagecodecs"] = None`
   set before tifffile is imported, which is how a missing package looks to tifffile):
   - Pipeline: `pipeline/io.py:154` raises the `ValueError` above inside the image group; the run records it in
     `<output_dir>/errors/<well>_<fov>_pid<N>.txt` and the run log's PARTIAL warning. Not silent, but the sentence
     names an enum and a package, not what the user should do.
   - Review: `review/data/zip_members.py:318–410 open_imgref_as_array` catches everything at 408–410, logs
     `open_imgref_as_array failed for <name>: <exc>` at WARNING, and returns `None`; the frame then shows
     `missing_frame_note` (`review/data/frame_load.py:145`), which is **"(no image)"**. On screen, a frame that
     exists and could not be decoded is indistinguishable from a frame that does not exist (CLAUDE.md §7's rule).
   - Analyze's input scan reads names only and says nothing.
4. `tests/_standin_remote.py:615–618` writes an **empty stand-in** `imagecodecs.py` into the stand-in cluster's site
   directory, with the docstring "the harness env has no imagecodecs". Once the test stack has the real package, that
   stub shadows it inside the stand-in host. Its fixtures are uncompressed, so nothing breaks, but the stated reason
   becomes false.
5. `.claude/hooks/session-start.sh:68` skips the install whenever `import pytest, PySide6` succeeds, so a session
   whose venv was built before this row never gains a new pin. A pin added to `requirements-dev.txt` alone reaches
   CI and fresh containers, and not this one.

**Change.**

1. New Qt-free, standard-library-only module `pipeline/tiff_codecs.py`:
   - `class MissingCodecError(ValueError)` with attributes `codec` (e.g. `"LZW"`) and `name` (the image).
   - `missing_codec(exc: BaseException) -> str | None`: the codec name when *exc* is tifffile's "requires the
     'imagecodecs' package" error (match the pinned tifffile's message with one anchored regular expression,
     `<COMPRESSION\.(\w+): \d+> requires the 'imagecodecs' package`), else `None`. The pin makes the message stable;
     the subprocess test below fails if a tifffile upgrade changes it, which is the point.
   - `codec_error(exc, name) -> MissingCodecError | None`, whose message is exactly
     `"{name} is stored with {codec} compression, which needs the imagecodecs package, and it is not installed in this Python ({sys.executable}). Install the version requirements-remote.txt pins."`
   - It joins `services/remote_manifest.py::_REQUIRED_REMOTE_FILES` with a one-line reason (`tests/test_remote_manifest.py`
     requires every new `pipeline/` module there).
   It is a module of its own, not part of `pipeline/io.py`, because S1's `pipeline/zstack.py` must call it too and
   `pipeline/io.py` imports `pipeline/zstack.py` once H1/S1 land (a helper in `io` would be a cycle).
2. `pipeline/io.py:154`: the `imread` call is wrapped; a `ValueError` for which `codec_error` returns an error is
   re-raised as that `MissingCodecError` (`raise err from exc`). Nothing else in the function changes. **S1's
   `read_stack`/`read_plane`/`page_count` must apply the same wrapper** (named in the end list); when S1 has already
   landed, this row puts the wrapper there instead, at the one place tifffile decodes pixels.
3. `review/data/zip_members.py:408–410`: before the existing `logger.warning`, a `MissingCodecError` (or a
   `ValueError` that `codec_error` recognises) is logged at ERROR with the same sentence, **once per codec per
   process** (a module-level set), so a plate of 900 frames logs one line, not 900. The function still returns
   `None`; putting the sentence on the frame itself is R1's (its door returns a reason the caller shows; see the end
   list). This row does not change what the frame shows.
4. `tests/requirements-dev.txt`: `imagecodecs==2023.9.18` beside `tifffile==2023.9.26`, with a comment: the
   end-to-end tests read `Fluo-N3DH-CHO`, which is LZW-compressed, and the pin is the remote one so the test stack
   decodes exactly what a run decodes.
5. `.claude/hooks/session-start.sh:68`: the presence check becomes `import pytest, PySide6, imagecodecs`, so a venv
   built before the pin is rebuilt once. Its header comment's "NOT installed here" paragraph is unchanged
   (imagecodecs is not the ML stack).
6. `tests/_standin_remote.py:615–618`: write the stand-in only when `importlib.util.find_spec("imagecodecs") is
   None`, and say so in the docstring at 590–591. This is a remote-lane helper: `scripts/test.sh --remote` reaches it.
7. Record in this file's §4a (the orchestrator's edit, from the worker's report): the three install paths and what
   each has, with the line numbers above, replacing the sentence that `requirements.txt` lacks it.

**Tests.** New `tests/test_zstack_codecs.py` (fast lane, Qt-free):

- `test_every_install_path_pins_the_same_imagecodecs` — parse `requirements.txt` following `-r` includes,
  `requirements-remote.txt`, `requirements-remote-cellpose.txt` and `tests/requirements-dev.txt`; each resolves to
  `imagecodecs==2023.9.18` (assert the string, read from `requirements-remote.txt`, not a literal in the test); and
  `_Docs/_Installation/all_well.spec` contains `collect_all("imagecodecs")`.
- `test_the_test_stack_decodes_lzw` — write a 2-page `uint16` LZW TIF (`tifffile.imwrite(..., compression="lzw",
  photometric="minisblack")`) with page values 100 and 200 and read it through `pipeline.io.load_2d_gray_with_ceiling`
  (page 0 today, 100.0, ceiling 65535.0); after S1, through `pipeline.zstack.read_plane(src, 1)` too (200).
- `test_a_missing_codec_is_named_in_the_pipeline` — a subprocess (`sys.executable -I -c …` with
  `sys.modules["imagecodecs"] = None` before any import) calls `load_2d_gray_with_ceiling` on that file and prints
  the exception type and message; the test asserts `MissingCodecError` and the exact sentence with `LZW` and the
  file name.
- `test_review_logs_a_missing_codec_once` — the same subprocess shape calls `open_imgref_as_array` on two members
  of one LZW archive and captures the log: exactly one ERROR line carrying the sentence, and the return value `None`
  twice.
- `test_the_session_hook_rebuilds_a_venv_without_imagecodecs` — the hook's presence check line reads
  `import pytest, PySide6, imagecodecs` (a harness pin, asserted as the exact text, because the failure it prevents —
  a session that never installs the pin — is otherwise invisible).

**Wrong implementation.** (a) Catching every `ValueError` from `imread` and calling it a missing codec: the colour
refusal (`ColourImageError` is a `ValueError` raised later, but a malformed TIF raises `ValueError` from `imread`
too) would then be reported as a codec problem; the pipeline test must also feed a truncated TIF and assert the
original exception type survives (`test_a_broken_tif_is_not_called_a_codec_problem`). (b) Pinning imagecodecs in
`requirements-dev.txt` without touching the hook: every test passes in CI and in a fresh container, and this
container goes on lacking it; the hook test rejects it.

**Break it.** Remove the wrapper from `pipeline/io.py:154`. `test_a_missing_codec_is_named_in_the_pipeline` must fail
with an `AssertionError` showing `ValueError: <COMPRESSION.LZW: 5> requires the 'imagecodecs' package` where
`MissingCodecError` and the sentence were expected.

**Run.** Install the pin into the venv first (`pip install -r tests/requirements-dev.txt`); then
`ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_codecs.py tests/test_remote_manifest.py
tests/test_a_scan_worker_imports_no_pixels.py`; the guard family; `ruff check .`. `tests/requirements-dev.txt` and
the hook are harness files: every gated lane runs whole on this branch, so run `scripts/test.sh --remote` (the
stand-in edit is in it) and let CI run the nanowell lanes; do not run them locally in a worker (CLAUDE.md §6.1 #8).

**Docs.** ARCHITECTURE.md §10.6 (environment bootstrap): the test stack now includes imagecodecs and why, and the
hook's presence check. §6.2 (`process_microscopy.py`) or the image-reading paragraph beside §6.7: a TIF whose codec
is missing fails its group with `MissingCodecError`, and the sentence. §10.8 (the stand-in cluster): the stub is
written only when the package is absent. README_WellViewer.md §17-equivalent troubleshooting ("Troubleshooting" in
the manual, if it has one; else the Data section): what the sentence means and that the app's own installs include
the package.

**Review.** That the regular expression is anchored and matches the pinned tifffile's text exactly. That a
`ValueError` that is not the codec error passes through unchanged. That `pipeline/tiff_codecs.py` imports nothing
beyond the standard library (it must stay importable by the remote client). That the Review log line is once per
codec, not once per frame.

**Files.** new `pipeline/tiff_codecs.py`, `pipeline/io.py` (one call), `review/data/zip_members.py` (the `except`
clause), `services/remote_manifest.py`, `tests/requirements-dev.txt`, `.claude/hooks/session-start.sh`,
`tests/_standin_remote.py`, new `tests/test_zstack_codecs.py`, `_Docs/Markdowns/ARCHITECTURE.md`,
`_Docs/Markdowns/README_WellViewer.md`. (`requirements.txt` from the tracker's list needs no change.)

#### E1 — Fetch and verify the two public datasets; the public-data lane

Must land first: nothing (E0 is independent; the CHO pixels need E0 only for the tests of E2 that decode them).

**Reproduce first.** No test reaches the network today and none should by accident: `tests/conftest.py:751–820`
refuses real `ssh`/`rsync` binaries, and nothing reads a URL. Both datasets were downloaded by hand into the
scratchpad and their sizes and SHA-256 match §4a (`Fluo-N3DH-CHO.zip` 108,592,002 bytes, 796 entries under a top
folder `Fluo-N3DH-CHO/`: `01/` and `02/` with `t000.tif`–`t091.tif` each, `01_GT/SEG` 19 files, `02_GT/SEG` 24,
`0x_GT/TRA` 93 each (92 marker stacks and `man_track.txt`), `0x_ST/SEG` 92 each, and `0x_ERR_SEG` 92 each, which §4a
does not mention; `tubhiswt-4D.zip` 108,469,270 bytes, 87 entries under `tubhiswt-4D/`). Both hosts answered over the
session's HTTPS proxy on 2026-12-10. Read the existing gated-lane plumbing the new lane copies: `tests/_lanes.py:391`
`GATES`, `tests/conftest.py:1122` the roster hook, `scripts/test.sh:91–101` the marker switch,
`scripts/preflight.sh:106–126` `gated_lane`, `.github/workflows/ci.yml` the `features` job, and the harness checks
that enumerate the lanes by hand: `tests/test_the_fast_lane_stays_fast.py:416` `_ROSTER_MARKS`, `:526`, `:539`,
`:553`, `:563`.

**Change.**

1. New `scripts/fetch_public_data.py`, standard library only (it is under `PACKAGE_ROOTS`, so every guard reads it):
   - `PublicDataset` frozen dataclass `(name, url, filename, size, sha256)`; `DATASETS = {"cho": …, "tubhiswt": …}`
     with §4a's URLs, sizes and hashes.
   - `cache_dir() -> Path`: `ALLWELL_PUBLIC_DATA_DIR`, else `~/.cache/allwell-zstack-data`.
   - `class PublicDataUnavailable(Exception)` (the network refused, timed out, or the host answered non-200: the
     reason names the host and the error) and `class PublicDataCorrupt(Exception)` (size or hash differ: names both
     values; the partial or wrong file is deleted).
   - `fetch(name, *, timeout=60) -> Path`: when `<cache>/<filename>` exists with the right size and a stamp
     `<filename>.verified` holding `"<sha256> <size> <mtime_ns>"` that still matches, return it without hashing.
     Otherwise download to `<filename>.part` with `urllib.request` (which honours the proxy variables;
     `ssl.create_default_context()` honours `SSL_CERT_FILE`; verification is never disabled), check size, then
     SHA-256 while streaming, rename atomically, write the stamp. A corrupt result raises `PublicDataCorrupt`; it is
     never returned.
   - `main(argv)`: `python scripts/fetch_public_data.py [cho|tubhiswt|all] [--check]` prints one line per dataset
     (path, size, "verified" or the reason) and exits 0 / 1. `--check` downloads nothing.
   - No silent `except` (the guard reads `scripts/`); every caught exception becomes one of the two errors with its
     cause chained.
2. New `tests/_public_data.py` (test helper, not a test file):
   - loads the script with `importlib.util.spec_from_file_location`, as
     `tests/test_the_fast_lane_stays_fast.py:430 _lane_needed_module` loads `scripts/lane_needed.py`;
   - `require(name) -> Path`: calls `fetch`; on `PublicDataUnavailable` calls `pytest.skip(f"{name} not cached and
     the download failed: {reason}")`, or `pytest.fail` with the same text when `ALLWELL_PUBLIC_DATA_REQUIRED=1`;
     `PublicDataCorrupt` always fails;
   - `extract(zip_path, members, dest) -> list[Path]`: extracts only the named members (never the whole archive)
     into a per-test scratch directory taken from `conftest._scratch_dir` (CLAUDE.md §2 rule 4: no numbered temp
     directory per test). Session-scoped extraction for a lane run lives in a module-scoped fixture of each test
     file, keyed by the worker's `ALLWELL_SCRATCH_DIR`.
3. The lane, exactly as the section preamble says: `PUBLIC_DATA_FILES` in `tests/_lanes.py` (with
   `tests/test_zstack_public_data.py` as its first entry, so the roster is never empty — the harness tests take
   `next(iter(roster))`), the module docstring's roster list gains it; `GATES["public-data"] =
   ((PUBLIC_DATA_FILES,), _HARNESS + (r"^scripts/fetch_public_data\.py$",))`; `pyproject.toml` marker
   `public_data: test that reads the public datasets of the Z-stack work; own lane (scripts/test.sh --public-data),
   gated — see tests/_lanes.py`; `tests/conftest.py` rosters tuple gains `(PUBLIC_DATA_FILES,
   pytest.mark.public_data)`; `scripts/test.sh`: `FAST` gains `and not public_data`, a `--public-data)` case, and
   the gate switch gains `"public_data and not slow") GATE=public-data`; `scripts/preflight.sh` gains
   `gated_lane "public data lane" --public-data public-data`; `.github/workflows/ci.yml` gains the `public-data`
   job with the cache step and `ALLWELL_PUBLIC_DATA_REQUIRED: "1"` in the test step's `env`.
4. The harness tests that list lanes by hand are extended, not loosened:
   `tests/test_the_fast_lane_stays_fast.py` `_ROSTER_MARKS` gains `"PUBLIC_DATA_FILES": ("public_data",
   "--public-data")`; the loops at 530 (`for mark in (...)`), 544–547 (flags and gates), 557 (preflight) and 584
   (`for gate in (...)`) gain the new entry; `workflow.count("full-ci") >= 4` and the junit-gate count become `>= 5`.
5. `tests/_page_datasets.py` is not touched here (E5's).

**Tests.**

- New `tests/test_zstack_public_fetch.py` (fast lane, offline): a local "dataset" served by a `file://` URL into a
  scratch cache: `test_a_good_download_is_verified_and_stamped` (stamp contents asserted), `test_a_cached_file_is_not_hashed_again`
  (monkeypatch `hashlib.sha256` to raise after the first fetch: the second `fetch` returns), `test_a_wrong_hash_is_deleted_and_named`
  (message holds both hashes; no file left), `test_a_short_file_is_corrupt_not_unavailable`, `test_a_refused_url_is_unavailable_and_names_the_host`
  (an `http://127.0.0.1:9/` URL, nothing listening), `test_require_skips_with_the_reason` and
  `test_require_fails_when_the_data_is_required` (through `tests/_public_data.require`, the env var set and unset).
- New `tests/test_zstack_public_data.py` (public-data lane): `test_the_cho_archive_is_the_one_section_4a_describes` —
  `require("cho")`; 92 `t###.tif` under each of `01/` and `02/`; `01/t000.tif` has 5 pages, 443 × 512, `uint8`, LZW,
  and tifffile reports axes `IYX` (read with tifffile directly, not the app's reader); 92 files under `01_ST/SEG`.
  `test_the_tubhiswt_archive_is_the_one_section_4a_describes` — 86 `.ome.tif`, `tubhiswt_C0_TP0.ome.tif` 10 pages
  512 × 512 `uint8`, OME `SizeC=2 SizeT=43 SizeZ=10`.
- The lane plumbing is covered by the extended `tests/test_the_fast_lane_stays_fast.py`.

**Wrong implementation.** (a) A `require` that skips on every exception: a corrupt download would then read as "not
cached" and the lane would go green over a broken cache; `test_a_wrong_hash_is_deleted_and_named` and the
required-mode test reject it. (b) A fetch that returns the `.part` file when the size matches but before the hash is
checked: `test_a_wrong_hash…` (same size, different bytes) rejects it. (c) A lane added to `_lanes.py` and
`conftest.py` but not to `FAST` in `scripts/test.sh`: the fast lane would download 217 MB; the extended
`test_the_script_runs_each_roster_in_its_own_lane_only` rejects it.

**Break it.** In `fetch`, skip the SHA-256 comparison. `test_a_wrong_hash_is_deleted_and_named` must fail with an
`AssertionError` that no exception was raised and the file exists.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_public_fetch.py tests/test_the_fast_lane_stays_fast.py
tests/test_a_gated_lane_runs_on_what_changed.py tests/test_change_scope.py`; `scripts/test.sh --public-data` once
(downloads into the cache here; about 217 MB); `python scripts/fetch_public_data.py all --check`; the guard family;
`ruff check .`. The change touches `scripts/test.sh` and `ci.yml`: every lane runs whole on this branch in CI; locally
run only the files above.

**Docs.** CLAUDE.md §1 (the command list gains `scripts/test.sh --public-data` and `python scripts/fetch_public_data.py`)
and §2 (a fourth gated lane, one paragraph: what is in it, the cache, the required-mode switch, its timing once
measured). ARCHITECTURE.md §10.4 (the lanes) and a new subsection §10.9 *The public datasets* (the manifest, the
cache, the stamp, the CI cache key, and the challenge's terms noted beside the URL: the data are fetched, never
committed or redistributed). The CLAUDE.md edit is a change to the project's instructions: the reviewer and the
orchestrator check it is limited to describing the lane.

**Review.** That the lane is excluded from `FAST`. That no test outside `PUBLIC_DATA_FILES` calls `require`
(grep). That the CI job runs under its gate and with the cache. That no download happens at import time or during
collection.

**Files.** new `scripts/fetch_public_data.py`, new `tests/_public_data.py`, `tests/_lanes.py`, `tests/conftest.py`
(the rosters tuple only), `pyproject.toml` (the marker only), `scripts/test.sh`, `scripts/preflight.sh`,
`.github/workflows/ci.yml`, `tests/test_the_fast_lane_stays_fast.py`, new `tests/test_zstack_public_fetch.py`, new
`tests/test_zstack_public_data.py`, `CLAUDE.md`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### E2 — `Fluo-N3DH-CHO` as an All-Well dataset, run end to end at each 2-D handling

Must land first: **E0** (the pixels are LZW), **E1** (the data and the lane), **S1** (`write_stack`, `read_plane`,
`page_count`), **H1** (a 5-page file with no axes metadata is a stack, not colour), **S2** (the `z` schema field, for
the per-plane form below), **I7** (Zip Loose stacks per-plane files and keeps multi-page files), **P1** (the flags),
**P2** (the reduction), **P3** (the `z` block and `best_focus_plane_index`). The tracker lists E0, E1, I7, P2; S1, H1,
S2, P1 and P3 are what the assertions read. The *Whole volume* case is not part of this row: it is E7's (which needs
V1b and V4), so this row closes in stage 1.

**Reproduce first.**

1. `Fluo-N3DH-CHO/01/t000.tif` is a bare 5-page `uint8` LZW TIF, 443 × 512, axes `IYX` (E1's test). Its depth is 5,
   which is outside H1's colour lengths (3 and 4), so it reads as a stack by shape; confirm with
   `pipeline.zstack.colour_or_stack(tifffile.imread(p))` on the integration branch before writing the test. If it
   reads as anything else, stop and report: that is an H1 or S1 defect, not this row's to work around.
2. The CHO data have one channel. A run needs `--nuclear_token` and `--fluor_tokens`; with both set to the same
   token, `process_microscopy._derive_fluor_filename` (1305–1317) derives the nuclear file's own name, so the
   channel is measured under its own mask. Confirm on a 2-D plate that this runs and produces one intensity column
   set for the token; if the pipeline refuses equal tokens, use a second channel token whose files are byte copies
   (`nucb`), and say so in the test's docstring.
3. The archive layout (E1's Reproduce): sequences `01/` and `02/` are two fields of one well.

**Change.** Tests only (and E1's lane roster). Two ways into the same plate, because the tracker makes this row
I7's test on real data and the world has both shapes:

- **Multi-page form** (the shape the CHO files already have): extract `01/t000…` and `02/t000…` (three timepoints in
  the short form, 92 in the full form) into a loose folder as `ctc_nuc_A01_f0_t000.tif`, `ctc_nuc_A01_f1_t000.tif`,
  … (schema `experiment:channel:well:fov:timepoint`, separator `_`), and build the dataset with
  `datasets/import_loose/apply.convert_to_new_destination` (line 108). Assert I7's readout on the preview
  (`Multi-page TIFs: 5 planes each`) and that each archive member is the source file's bytes (no re-encode: Zip
  Loose writes a single-file group as `zf.write`, I7).
- **Per-plane form** (the shape I7 stacks): write each page of each source file as its own uncompressed TIF,
  `ctc_nuc_A01_f0_t000_z1.tif` … `_z5.tif` (unpadded, so a lexical sort would fail), schema with a `z` slot, build
  with the same function. Assert each stacked member has 5 pages and page *k* equals page *k* of the source file,
  pixel for pixel (read the source with tifffile, the member with `pipeline.zstack.read_plane`).

For each form, run the pipeline as a subprocess (`sys.executable process_microscopy.py --input_dir … --output_dir …
--segmentation_method classical_threshold --nuclear_token nuc --fluor_tokens nuc --filename_schema …
--workers 1 --no_run_check`), once per handling: `max`, `mean`, `best_focus`, `plane` with `--z_plane_index 2`.
A subprocess, not `pm.main()` in-process, because the pipeline imports its decoders at module scope and the point
is the decode path a user's run takes. Short form only in the lane; each handling's run is a few seconds with the
classical segmenter on 2 fields × 3 timepoints of 443 × 512.

**The oracles** — each built by the test from the source pixels with numpy, never through the app's reducer, so the
test does not agree with the code by construction (CLAUDE.md §7.8 face one):

- `max`: a second plate of 2-D members, each `stack.max(axis=0)` of the source, run as today (no Z flag). The two
  runs' per-well CSVs, decompressed, are equal byte for byte (gzip headers carry a time; compare the decompressed
  text), and so are the `_labels` members of their output archives. This is T4's oracle on real, LZW-compressed,
  metadata-free data.
- `plane` index 2: the same with page 2 of each source.
- `mean`: the same with the mean written as `float32` TIFs. Read P2's arithmetic first (S1's `reduce_stack`: the
  dtype the mean is taken in and the cast); write the oracle with the same documented definition in plain numpy. If
  the CSVs differ, that is a finding to report with the first differing row, not a tolerance to add.
- `best_focus`: the plane the run records per field and timepoint (`FOCUS_PLANE_KEY` in the field-quality record,
  P3) equals the argmax, over the five planes, of the normalised Tenengrad computed **in the test** from §8a Q50's
  definition, on the nuclear channel. See the end list: §8a Q50 says "divided by mean intensity", while S1's
  specification and `pipeline/field_quality.py:51–62` say "over image variance". The test follows whatever the
  orchestrator rules; until then the worker reports the two definitions' choices side by side on the six fields of
  the short form (they may agree, which would make the fixture unable to tell them apart: say so).
- For every handling: `pipeline_info.json`'s `z` block has `handling` as run, `planes_total == 5`, `plane_indices ==
  [0, 1, 2, 3, 4]`, `fallbacks == []`, `page0_wells == []`; there is no `errors/` directory; both fields and all
  timepoints have rows.

**Tests.** New `tests/test_zstack_public_cho.py` (public-data lane), module-scoped extraction per worker:

- `test_multipage_files_become_a_stack_dataset`, `test_per_plane_files_are_stacked_in_plane_order`;
- `test_max_run_equals_a_pre_projected_plate`, `test_plane_run_equals_a_plate_of_that_plane`,
  `test_mean_run_equals_a_pre_averaged_plate`, `test_best_focus_picks_the_sharpest_plane_per_field`;
- `test_each_run_records_what_it_did[max|mean|best_focus|plane]`;
- the full form: the same file's `test_full_sequence[...]` cases marked `slow` (92 timepoints, the `max` and
  `best_focus` handlings), run by hand with `-m ""`.

**Wrong implementation.** (a) A reducer that takes page 0 under every handling (today's behaviour): the `max` oracle
fails on the first field, because CHO nuclei sit at different depths. (b) Best focus chosen once per well rather
than per field and timepoint (§8 Q10): the per-field assertion fails if any two fields pick different planes; the
worker reports whether the short form's six fields do pick more than one plane, and if they all pick the same one
the fixture cannot reject (b) and the full form's assertion is the one that does (state which).

**Break it.** In P2's reducer, replace the max with page 0 for `max`. `test_max_run_equals_a_pre_projected_plate`
must fail with an `AssertionError` naming the first differing CSV line.

**Run.** `python scripts/fetch_public_data.py cho`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_public_cho.py`;
once before the stage closes, `scripts/test.sh tests/test_zstack_public_cho.py -m ""` (the full form; minutes); the
guard family; `ruff check .`.

**Docs.** ARCHITECTURE.md §10.9 (from E1): what the CHO tests prove and the oracles they use. The tracker's §4a gains
a line: the short form's run times and the best-focus planes chosen (the orchestrator writes it from the report).

**Review.** That every oracle is built from source pixels with numpy, not through `pipeline.zstack`. That the CSV
comparison is of decompressed text. That no test extracts the whole 108 MB archive.

**Files.** new `tests/test_zstack_public_cho.py`, `tests/_lanes.py` (one roster line).

#### E3 — `tubhiswt-4D` through Convert OME-TIFF, kept and projected, then the oracle

Must land first: **E1**, **I1**, **I4** (the OME converter keeps planes), **I5** (the record says what was done),
**P2**, and **T4** (its run helper, `tests/_zstack_oracle.py`, which this row reuses).

**Reproduce first — whether the converter takes a multi-file OME dataset at all.** The tracker leaves this open and
the row must answer it before anything else.

1. Extract the 86 files into one folder. `pipeline/ome_explode.py:1088 read_ome_layout` on
   `tubhiswt_C0_TP0.ome.tif`: record `SizeC`, `SizeT`, `SizeZ`, positions, and whether
   `_missing_companion_files` (1078) is empty (it should be: all 86 are beside it).
2. Call `explode_ome_tiff` (1318; I4's specification calls it `explode_ome`, which is not its name) on that one file
   with I4's `z_import="kept"` into a scratch `in/`, and list the members.
3. Read how the Convert OME-TIFF page (`datasets/ome_import/`) chooses its input: one file, or every `.ome.tif` in a
   folder. If it would convert all 86 files as 86 datasets (the same image 86 times), that is a defect to report
   with the evidence, and the test drives the converter the way a user who picks the first file would.
4. Write the answer into the row's report: **accepted** (one well, one field, 2 channels, 43 timepoints, 10-plane
   members), **refused with a sentence** (quote it), or **wrong without a word** (what it produced). Only the first
   continues to the tests below. The second and third stop the row; the orchestrator decides with the user whether
   the converter gains multi-file support (a new row, `pipeline/ome_explode.py`) or the limit is documented.

**Change.** Tests only, assuming *accepted*:

- Convert twice: `z_import="kept"` and `z_import="max_projection"`, into two datasets (short form: `timepoint_subset`
  of the first three timepoints, which the converter already offers).
- Read OME's channel names to choose the nuclear channel (histone; §4a says C0 and C1 are tubulin and histone
  without saying which is which: the test reads the `Channel@Name` values and fails with them if neither names a
  histone, rather than guessing).
- Run each through T4's helper: kept with `--z_handling max`, projected with no Z flag. The decompressed per-well
  CSVs and the `_labels` members are equal byte for byte. This is T4's oracle on a file another program wrote, with
  real OME axes and two channels — the case CHO cannot cover (a fluorescence channel measured under a nuclear mask).
- The kept dataset's acquisition record: `dataset_z(record)` gives `z_import == "kept"`, `z_planes == 10`, and the Z
  step the OME says (`PhysicalSizeZ` in µm, or `None` with a reason if absent; M5 measures which). The projected
  one gives `"max_projection"`, 10.

**Tests.** New `tests/test_zstack_public_ome.py` (public-data lane): `test_the_multi_file_dataset_converts_as_one_image`,
`test_kept_and_projected_runs_agree_byte_for_byte`, `test_the_record_states_the_z_import_and_step`; the full form (43
timepoints) as a `slow` case.

**Wrong implementation.** A kept conversion that writes the 10 planes in file order rather than `Z` order (the OME is
`XYZTC`; a converter that walks pages without the `TiffData` mapping can interleave channels): the oracle fails,
because the max of a mis-ordered stack mixes channels. State in the report whether the converter maps pages by
`TiffData` (`ome_explode.py`'s `_frame_index`, 1308).

**Break it.** In I4's kept path, drop the last plane (`stack[:-1]`). A reversed stack would not do: a max is
order-free, so the oracle cannot see it. `test_kept_and_projected_runs_agree_byte_for_byte` must fail with an
`AssertionError` naming the first differing CSV line (the dropped plane is the brightest for some nuclei; the worker
confirms on the short form that at least one field's max changes, and if none does, drops the plane that holds the
most maxima instead and says so).

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_public_ome.py`; the full form by hand with
`-m ""`; the guard family; `ruff check .`.

**Docs.** ARCHITECTURE.md §10.9: what the OME test proves. README_WellViewer.md, Convert OME-TIFF: whether a
multi-file OME dataset is accepted and how to pick it (one sentence, from the finding).

**Review.** That the Reproduce question was answered with evidence before the tests were written. That the
nuclear channel was read, not assumed.

**Files.** new `tests/test_zstack_public_ome.py`, `tests/_lanes.py` (one roster line), `_Docs/Markdowns/ARCHITECTURE.md`,
`_Docs/Markdowns/README_WellViewer.md`. Not `pipeline/ome_explode.py`: a converter change is a new row.

#### E4 — The public ND2 and CZI samples: which are multi-position with Z and T

Must land first: **E1** (the cache and the fetch helper). Runs **together with M5** (`spec_HS` §10.14a): one download,
one script, two records. E4 records what the files *are* (§4a); M5 records their Z calibration and raggedness (§4).

**Reproduce first.** §4a names two ND2 candidates (`ND2/aryeh/multipoint.nd2`, 277,604,034 bytes;
`ND2/karl/sample_image.nd2`, 218,652,672 bytes) and "every CZI under `Zeiss-CZI/`", none inspected. The host answered
over the proxy on 2026-12-10. List `https://downloads.openmicroscopy.org/images/ND2/` and `…/Zeiss-CZI/` first.

**Change.** No repository code. A scratchpad script (not committed), `m5_e4_public_samples.py`, which for every ND2
and every CZI under about 500 MB (record what was skipped and why) downloads into `ALLWELL_PUBLIC_DATA_DIR` with
`scripts/fetch_public_data.fetch`-style verification (record size and SHA-256 as computed, since none is published),
and opens each with the app's own readers only: `pipeline.nd2_read` (the layout: positions, `size_t`, `size_z`,
channels, dtype, frame shape) and `pipeline.czi_read` (scenes, tiles, `T`, `Z`, `C`). It records which files are
multi-position **and** Z **and** T.

**Record.** In this file's §4a, under *Native ND2 and CZI*: one table row per file opened (URL, bytes, SHA-256,
positions, T, Z, C, dtype, frame size), and a sentence naming the files that qualify, or "none does" (§8 Q7: then T4
runs for ND2 and CZI on synthetic files only, and D3 lists that). If a qualifying file is under about 300 MB, the
report proposes adding it to `scripts/fetch_public_data.DATASETS` and a T4 case on it, as a new row for the
orchestrator; this row adds neither.

**Tests.** None (a measurement row). **Wrong implementation.** Recording a file as "Z" from its file name or
listing; only the reader's `size_z > 1` counts. **Break it.** Not applicable.

**Run.** The script, once; its output is the record. **Docs.** §4a only. **Review.** That the reader used is the
app's, and that every file opened has a size and hash recorded.

**Files.** `_Docs/Markdowns/Z_STACK_TRACKER.md` (§4a; the orchestrator writes it from the report).

#### E5 — The every-page tour on the CHO dataset

Must land first: **E2** (how the CHO dataset is built and run), **R14** (the tour's stack stops and the `stacks`
synthetic dataset, `tests/_page_datasets.py`, `tests/_page_tour.py`).

**Reproduce first.** After R14, `tests/_page_datasets.py:33 DATASETS` holds `("mini", "nanowell", "images",
"tracked", "stacks")`, and `tests/test_every_page_renders.py:105` builds `CASES` as every dataset × the seven screens
of `tests/_screens.py:38`, each case in a subprocess. R14's `stacks` dataset is synthetic (64 × 64, 11 planes). No
case has a real stack or a real time lapse.

**Change.**

1. `tests/_page_datasets.py`: a builder `cho_plate(root)` that takes the CHO short form (E2's extraction: 1 well, 2
   fields, 3 timepoints, 5 planes) through Zip Loose and runs the pipeline with `--z_handling max`, the classical
   segmenter and the same arguments as E2, writing a complete analysed dataset. The builder calls
   `tests/_public_data.require("cho")`.
2. `DATASETS` gains `"cho"` **only when** `require` can return the data without a network fetch failing: the case
   list is built at collection, so the case is added always and **skipped** at run time with `require`'s reason when
   the data are absent (failing when `ALLWELL_PUBLIC_DATA_REQUIRED=1`). Seven more cases.
3. The pressed stops of R14 (`"<page> ▸ plane 2"`) apply to `cho` as to `stacks`, reading `2 / 5`.

**Tests.** The every-page test's new cases. Plus, in `tests/test_zstack_public_cho.py` (fast to run, public-data
lane), `test_the_page_dataset_builder_writes_an_analysed_stack_dataset` — the builder's output has a `z` block with
`planes_total == 5`, both fields' rows, and `out/` archives — so a broken builder is caught in the lane rather than
after a 50-minute tour.

**Wrong implementation.** A `cho` case that is silently dropped from `CASES` when the data are missing: the case count
then differs between machines and nothing says so; the case must exist and skip with the reason.

**Break it.** In `cho_plate`, omit `--z_handling max`: the run measures page 0 (H2's record), and the builder test
must fail on `handling` being `None`.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_public_cho.py`; then
`scripts/test.sh tests/test_every_page_renders.py -m "" -k cho` in the background with a `send_later` check-in at
about 25 minutes (CLAUDE.md §2 *Waiting on a long run*), `ALLWELL_PAGE_SHOTS=<scratch dir>` for the reviewer.

**Docs.** ARCHITECTURE.md §10.4 (the page-render mechanism): the `cho` dataset and its skip rule. CLAUDE.md §2's
every-page sentence ("four datasets × …") and its timing, re-measured.

**Review.** The PNGs of the `cho` stops at desk and phone-upright. That the 35 existing cases are unchanged.

**Files.** `tests/_page_datasets.py`, `tests/test_every_page_renders.py` (only if the case list or the timeout is
written there), `tests/test_zstack_public_cho.py`, `_Docs/Markdowns/ARCHITECTURE.md`, `CLAUDE.md` (the timing line).

#### E6 — Tracking on the CHO dataset at the default Z handling, scored against the challenge's tracks

Must land first: **E2**, **K0** (tracking reads a stack input in the 2-D modes; without it a stack input's raw
member is read at page 0 or refused, §3.2 j). The tracker lists E2 only. The *volume* case of this score is K11's
(stage 2), which extends this file.

**Reproduce first.** `tests/test_track_step.py:1883–1890` is the gated real-Trackastra test (`importorskip("torch")`,
`importorskip("trackastra")`, and `trk.weights_path("general_2d")` skipping with its reason); it is the pattern.
The challenge's tracking truth is `0x_GT/TRA/man_track###.tif` (a 3-D marker stack per timepoint, one label per
cell) and `0x_GT/TRA/man_track.txt` (`label begin end parent`). The run's own tracks are exported as a CTC table by
`pipeline/tracking.py:1587 ctc_rows` and written beside a GEFF store (1678–1711).

**Change.**

1. New `tests/_ctc_score.py` (Qt-free test helper, numpy only), written from the challenge's published definitions,
   not from the app's track tables:
   - `detection_matches(markers_2d, labels_2d) -> dict[int, int]`: a truth marker is matched to the run's nucleus
     whose label covers the marker's XY centroid (markers are projected by taking each label's centroid over its
     voxels, so a projection's overlapping markers do not merge);
   - `link_scores(truth_tracks, run_links, matches_by_t) -> dict`: the fraction of truth links (t → t+1 within a
     track, and parent → first frame of a child) that the run reproduces between matched cells (recall), and the
     fraction of the run's links between matched cells that the truth has (precision), plus the counts;
   - `seg_score(truth_labels, run_labels) -> float` (used by E7): the challenge's SEG — for each truth object, the
     Jaccard index with the run object covering more than half of it, else 0; the mean over truth objects.
   Each function has a hand-built test in `tests/test_zstack_ctc_score.py` (fast lane): two-frame tables whose
   answers are worked by hand in the docstring (one perfect, one missed link, one swapped identity, one division).
2. New `tests/test_zstack_public_tracking.py` (public-data lane): build E2's dataset (short form is too short to
   track meaningfully: this test uses the first **20** timepoints of `01/`, `slow`-marked, and a 5-timepoint
   `importorskip` case for the lane), run the pipeline with `--z_handling max --track greedy` (`pipeline/cli_args.py:659`; `--track_model general_2d`, the
   default), read the run's links, score them against `01_GT/TRA`, and **print** the
   numbers. The test asserts only that scoring ran over every truth timepoint used and that the counts are
   non-zero; the score is a measurement, not a pass mark (the tracker says so).
3. The orchestrator records the numbers in this file's §7 E6 row and §4a: detection recall, link recall, link
   precision, the Trackastra model and mode, the handling, timepoints used.

**Tests.** As above. `tests/test_zstack_ctc_score.py` is what makes the scorer trustworthy; the public test is the
measurement.

**Wrong implementation.** A scorer that reads the run's tracks through `pipeline.track_tables` to build its answer
(K11's warning: then score and code agree by construction); the review checks `tests/_ctc_score.py` imports nothing
from `pipeline` or `review`.

**Break it.** In `link_scores`, count a link as reproduced when either end is matched (instead of both): the
"missed link" hand-built case must fail with recall 1.0 where 0.5 was worked out.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_ctc_score.py`; on a host with Trackastra (a
bootstrapped remote, or a local tracking environment), `scripts/test.sh tests/test_zstack_public_tracking.py -m ""`.
This container has no Trackastra: the public test skips here with its reason, and the row is `blocked` on a host
with the tracking environment until the numbers are recorded.

**Docs.** §4a / §7 (numbers). ARCHITECTURE.md §10.9: the scorer and that the score is recorded, not asserted.

**Review.** The hand-worked cases in the scorer's tests. That the scorer is independent of the app.

**Files.** new `tests/_ctc_score.py`, new `tests/test_zstack_ctc_score.py`, new `tests/test_zstack_public_tracking.py`,
`tests/_lanes.py` (one roster line), `_Docs/Markdowns/ARCHITECTURE.md`; the tracker's numbers are the orchestrator's.

#### E7 — 3-D segmentation of CHO scored against the challenge's segmentations

Stage 2. Must land first: **E2**, **E6** (the scorer's `seg_score`), **V1b** (linked plane masks), **V4** (volume
outputs as stacks), and for the Cellpose case **V1** (native 3-D). The tracker lists E2, V4, V1b.

**Reproduce first.** `0x_ST/SEG/man_seg###.tif` are 3-D `uint16` label stacks for every timepoint (the challenge's
silver truth, machine-made); `0x_GT/SEG/` hold human-annotated segmentations of selected planes or timepoints (19
files for `01`, 24 for `02`). Read one of each with tifffile to confirm their shapes match the 5 × 443 × 512 raw
stack before scoring (a GT/SEG file may be a single plane; then score that plane of the run's volume only).

**Change.** New `tests/test_zstack_public_volume.py` (public-data lane; the StarDist and Cellpose cases
`importorskip` their stacks, so in CI only the classical segmenter's two methods run):

- For each method available — classical `--z_volume_method linked`, classical `3d` (V1c), StarDist (linked, V1b),
  Cellpose (`3d`, V1) — run `--z_handling volume` on the first three timepoints of both fields, read the run's 3-D
  `_labels` members (V4), and compute `seg_score` against `ST/SEG` for every timepoint and against `GT/SEG` where a
  truth file exists. Print a table: method, field, timepoint, SEG vs ST, SEG vs GT.
- Assert only that every method that ran produced a score for every timepoint; the numbers are recorded, not passed.
  CHO has no Z step in its metadata (§4a), so the `3d` methods fall back per §8a Q36 unless the test supplies one:
  run them with the Z step the challenge's own page gives for this dataset if the worker can cite it, else record
  the fallback (`z.fallbacks`) as the result for those methods.

**Record.** The orchestrator writes the table into this file's E7 row and §4a: the scores per method, separately for
Cellpose and for linked masks, as §8 Q6 asks.

**Wrong implementation.** Scoring each plane's 2-D masks against the truth's planes and averaging: a linker that
splits one cell into two objects across planes scores perfectly that way. `seg_score` takes the 3-D label stacks
whole; the review checks the call.

**Break it.** Not a pass mark, so the break is in the scorer: E6's.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_public_volume.py`; the Cellpose case on a GPU host
with `-m ""`.

**Docs.** §4a / §7 (numbers); ARCHITECTURE.md §10.9 one sentence.

**Review.** That the Z step used, or the fallback, is stated beside each number.

**Files.** new `tests/test_zstack_public_volume.py`, `tests/_lanes.py` (one roster line), `_Docs/Markdowns/ARCHITECTURE.md`.

### 10.12 Section T

Written against HEAD `cf93496`. The fixture rule of section R holds here too and is the reason T1 exists: a stack
fixture is written with `photometric="minisblack"` (tifffile writes a `(3, H, W)` or `(4, H, W)` array as planar
RGB otherwise, even with `metadata={"axes": "ZYX"}` — `spec_HS`'s first contradiction), and plane *k* holds a value
that names it, so that page 0, any wrong plane, a max and a mean all give different numbers.

#### T1 — Stack fixtures that carry the mess of real data, and a rendered plate with known answers

Must land first: **S1** (`pipeline.zstack.write_stack` exists, so the fixtures can be checked against it; the
fixtures themselves write with tifffile directly) and **E0** (the LZW variant needs imagecodecs in the test stack).
Land it in the round right after S1: rows specified after that point should take their stacks from here, and rows
already specified with local fixtures (R's, H1's, I7's) keep them — this row does not rewrite other rows' tests.

**Reproduce first.** `tests/fixtures/` holds `dataset_builder.py`, `mini_dataset.py`, `nanowell_dataset.py`,
`synthetic_pipeline.py`, `tracked_dataset.py` and `legacy_dataset/`; none writes a file with more than one page.
`tests/fixtures/synthetic_pipeline.py` (`DEFAULT_CENTERS`, `write_synthetic_fov`, `write_synthetic_well_zip`) is the
2-D model this row follows for the plate. Confirm each trap's behaviour with tifffile 2023.9.26 in a scratch script
before writing its assertion: what `tifffile.TiffFile(p).series[0].axes` reports and how many pages there are.

**Change.**

1. New `tests/fixtures/zstack_stacks.py` — one small function per shape, each returning a frozen
   `StackFile(path, pages, shape, dtype, axes_reported, photometric, plane_values)` that states what tifffile must
   report and what each plane holds (the self-test checks the first five against tifffile, never against the app):
   - `minisblack_stack(path, depth, *, dtype="uint16", size=(16, 24))` — `axes="ZYX"` in the metadata.
   - `bare_stack(path, depth, …)` — `metadata=None`, so the file carries no shape description: tifffile reports
     `IYX`, as for the CHO files (§4a).
   - `imagej_hyperstack(path, depth, *, z_step_um=0.5)` — `imagej=True`, `metadata={"axes": "ZYX", "spacing": …,
     "unit": "um"}`.
   - `ome_stack(path, depth, *, z_step_um=0.5)` — `ome=True`, `PhysicalSizeZ`.
   - `lzw_bare_stack(path, depth)` — `bare_stack` with `compression="lzw"` (E0).
   - The colour traps: `rgb_interleaved(path)` `(H, W, 3)` `photometric="rgb"`; `rgb_planar(path)` `(3, H, W)`
     `photometric="rgb", planarconfig="separate"`; `three_plane_stack(path)` and `four_plane_stack(path)`
     (minisblack, the stacks that look like colour by shape); `one_page(path)` (2-D) and `one_plane_stack(path)`
     (`(1, H, W)` minisblack).
   - Dtypes through a `dtype=` keyword on each: `uint8`, `uint16`, `float32`.
   - Plane values: plane *k* is `10 * (k + 1)` inside a centred disc and `k` outside it, so the background differs per
     plane too (otherwise the mean and the middle plane coincide at the background, R1's note).
   - `well_archive(path, members: dict[str, np.ndarray], *, compression=zipfile.ZIP_STORED)` — a well zip of stack
     members, with **ragged depth across channels** expressed by the caller (`{"exp_GFP_A01_f0_t0.tif": 5-plane,
     "exp_DAPI_A01_f0_t0.tif": 3-plane}`), plus the junk real archives carry (CLAUDE.md §7.1 #4): a directory entry,
     a `.DS_Store`, a `__MACOSX/._exp_GFP_A01_f0_t0.tif` AppleDouble sidecar, and a `notes.txt`; `junk=False` leaves
     them out.
   - `per_plane_files(folder, *, wells, channels, fovs, timepoints, depth, pad=False, missing=())` — loose files
     `exp_<ch>_<well>_f<fov>_t<tp>_z<k+1>.tif`, unpadded by default (`z10` sorts before `z2` lexically), `missing`
     naming planes to leave out (a short stack).
2. New `tests/fixtures/zstack_plate.py` — `render_plate(dest, *, wells=("A01", "B02"), fovs=2, timepoints=2,
   depths={"DAPI": 5, "GFP": 5, "BF": 3}, size=96, z_step_um=0.5) -> PlateAnswers`, writing `dest/in/<well>.zip`
   (minisblack `ZYX` members, `ZIP_STORED`) and an acquisition record through `util.acquisition_record`'s writer
   with I5's keys if I5 has landed (`z_import: "kept"`, `z_planes`, `z_step_um`), else without them:
   - Four nuclei per field at known centres, radius 6 px, well apart.
   - **DAPI** (the nuclear channel) is sharp at a focal plane `z0` and blurred with `scipy.ndimage.gaussian_filter`
     at `sigma = 0.5 + 1.5 * |k - z0|` on the other planes; `z0` differs between the two fields **and** moves by one
     plane between the two timepoints, so best focus per well (wrong, §8 Q10) and per field and timepoint (right)
     give different planes.
   - **GFP** is a flat disc of radius 9 px (wider than any nuclear mask the classical segmenter can draw on a 6 px
     nucleus), value `g_cell * f(k)` with `f = (1, 3, 7, 4, 2)` and `g_cell` different per nucleus. Because the
     region is flat and covers the mask, the per-cell GFP mean is exact whatever the mask's edge: `max` →
     `7 g`, `mean` → `3.4 g`, `plane` *j* → `f(j) g`, best focus → `f(z0) g`, page 0 → `1 g` — five different
     numbers.
   - **BF** has 3 planes (ragged against the other two) and the phase-like contrast of `tests/fixtures/nanowell_dataset.py`'s
     phase render, so §8 Q9's rule (a phase channel takes its own best-focus plane) has something to act on.
   - `PlateAnswers`: for each (well, fov, timepoint) the nuclei (centre, `z0`, `g_cell`) and, per handling, each
     nucleus's expected GFP mean and the expected best-focus index; computed in the fixture with numpy from the
     values above, never by calling `pipeline` or `review`. The docstring states the run flags the answers hold under
     (`--background none --flatfield none` and whichever of `--no_tophat_fluor` / `--no_tophat_nir` makes the
     measured intensity the raw one: read `process_microscopy.process_image_group` and name the flags; a top-hat of
     radius 100 on a 96 px image is not a no-op).
3. `tests/fixtures/__init__.py` needs no change (it exists).

**Tests.** New `tests/test_zstack_fixtures.py` (fast lane, Qt-free):

- `test_each_trap_reads_as_declared[...]` — for every builder × dtype, tifffile reports the declared pages, axes and
  photometric, and plane *k* holds `10 (k + 1)` at the centre and `k` at a corner.
- `test_the_three_plane_stack_is_not_written_as_colour` — `three_plane_stack` reports `photometric=MINISBLACK` and 3
  pages; `rgb_planar` reports `RGB` and 1 page. The pair is H1's undecidable-by-shape case, held apart by metadata.
- `test_the_archive_carries_its_junk` — the member list includes the four junk entries; `junk=False` removes exactly
  them.
- `test_per_plane_files_are_unpadded_and_can_be_short` — names and the `missing` plane.
- `test_the_plate_answers_match_a_hand_table` — for two nuclei, every handling's expected GFP mean and best-focus
  index equal a table written by hand in the test (the arithmetic above).
- `test_the_plate_answers_differ_by_handling` — for every nucleus, the five numbers (page 0, plane 2, max, mean, best
  focus) are pairwise different, and the best-focus index differs between the two fields of a well and between the
  two timepoints of a field. This is what makes the plate able to reject a wrong handling.
- `test_the_fixtures_import_no_app_code` — the two modules' ASTs import nothing from `pipeline`, `review`,
  `analyze`, `datasets`, `services` (except `util.acquisition_record`'s writer, named).

The run of the plate through the pipeline is T4's (`test_zstack_known_answers.py`), because it needs P1–P3.

**Wrong implementation.** (a) `three_plane_stack` written without `photometric="minisblack"`: the trap test fails
with `RGB` and 1 page — and every downstream test using it would silently test a colour image. (b) Answers computed
by running the reducer from `pipeline.zstack`: the import test fails. (c) A plate whose `z0` is the same in every
field: the "differ by handling" test fails on the field pair.

**Break it.** In `zstack_plate.render_plate`, use one `z0` for every field. `test_the_plate_answers_differ_by_handling`
must fail with an `AssertionError` naming the well and the two fields with the same best-focus index.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_fixtures.py`; the guard family; `ruff check .`.

**Docs.** ARCHITECTURE.md §10 (the test-fixtures paragraph, beside `tracked_dataset`): the two modules, the traps,
and the plate's answers and the flags they hold under.

**Review.** The independence of the answers. That every colour trap is confirmed against tifffile, not assumed.

**Files.** new `tests/fixtures/zstack_stacks.py`, new `tests/fixtures/zstack_plate.py`, new
`tests/test_zstack_fixtures.py`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### T2 — The one-reader guard (resolved: folded into H7)

**Resolution.** `spec_HS` H7 already specifies all of T2: the guard `tests/test_one_image_reader.py` with
`test_every_image_read_goes_through_zstack`, the `ALLOWED` roster with a reason per entry, the liveness test
`test_the_allowed_roster_is_live`, and the `tests/test_guards_bite.py` case (an aliased `from tifffile import imread as
r`). Writing it twice would give two workers the same file. So **T2 has no worker of its own**:

- It becomes `done` in the same merge as H7, with H7's evidence, and its row text says "specified and delivered
  under H7".
- What H7 does not cover, and T2 keeps as a **closing check** at the end of each stage (the orchestrator runs it,
  no code change unless it fails): after R1 has removed `review/data/zip_members.py::open_imgref_as_array` from
  `ALLOWED`, and after every later row that reads an image member (I7's `archive_falls_short`, I13a's depth probe,
  K1's `read_field_stacks`, V4's outputs), `scripts/prove_guard.sh tests/test_one_image_reader.py` is re-run and the
  roster is read entry by entry: no entry was added without a site-specific reason (CLAUDE.md §7.5 #10), and the
  roster holds exactly H7's allowed set minus R1's entry plus any entry a later row justified in its own review. A
  difference is a finding for the row that made it.

**Files.** none (H7's). **Run.** `scripts/test.sh tests/test_one_image_reader.py`; `scripts/prove_guard.sh
tests/test_one_image_reader.py` at each stage close.

#### T3 — A guard: every frame a Review feature decodes names its Z view

Must land first: **R1** (`load_frame_array(..., z_view=)`, `ImageRepository.array(..., z=)`), and the reader rows
that add the argument at each site: **R5–R11**, **N9**, **G3**. The tracker lists R2 only; landing the guard before
the reader rows would fail on every unconverted site, or need an exemption per site that each reader row then
removes — more churn than waiting. If the orchestrator wants it earlier, it lands with a roster of the unconverted
sites, each entry naming the row that removes it, and the liveness test then holds the rows to it.

**Reproduce first.** The doors a Review feature decodes a frame through today, found by grep on HEAD:
`review/data/frame_load.load_frame_array` (called at `image_table/image_compose.py:64`,
`cell_browser/worker.py:82`, `tracking/_film_load.py:66`, `tracking/editor_view.py:164`),
`review/data/image_repository.ImageRepository.array` (`review_image/collect.py:118`, `playground/worker.py:61`),
`review/data/frame_load.load_well_channel` (`playground/worker.py:48`), `review/data/cell_crop.load_cell`
(`scatter/cell_viewer_view.py:282`), and the direct member reads that H7 and R9/R11 reroute
(`smfish/controller.py:28–35`, `smfish/worker.py:63–73`, `tracking/_smfish_overlay.py:115–119`, the nanowell tile
readers). After R1 every door has a Z keyword with a default (`ZView.MEASURED` / `None`), and a default is exactly
how a reader silently shows the measured frame while the user's Z bar says plane 6. Section R already passes the
keyword **explicitly** at every site it touches (R7 point 1, R10 point 1, R6's `image_compose`); nothing holds the
next site to it.

**Change.** New guard `tests/test_zstack_frame_reads_name_a_view.py`:

- **The scan surface, from the registry.** Parse `review/features/registry.py` with `tests/_repo_scan.parse_source`
  and collect every string literal of the form `review.features.<package>…` (the lazy builders, hooks, state
  factories and services name their modules that way, `registry.py:51–82`); the set of `<package>` directories is
  the guard's scan surface. A companion assertion: every directory under `review/features/` that has an
  `__init__.py` is in that set, or in `_NOT_A_FEATURE` with a reason (so a package the registry does not name is a
  decision, not an omission).
- **The doors**: `DOORS = {"load_frame_array": "z_view", "load_well_channel": "z_view", "load_cell": "z_view",
  "array": "z", "open_imgref_as_array": "z"}`, matched by the called name whether reached as a bare name, as
  `frame_load.load_frame_array`, or as `ImageRepository.array` (the `array` entry only when the receiver's name is
  `ImageRepository`, so a numpy `np.array` is not a door). Use the R1 keyword names exactly; if R1 named them
  otherwise, follow R1.
- **The rule**: every call to a door from a scanned package passes its keyword explicitly. A call to
  `pipeline.zstack.read_plane` / `read_stack` from a scanned package is also flagged (a feature reads through the
  door, R1/R11), unless allowed.
- **The shared view**: the three single-frame viewers of §6.1 (Segmentation, Playground, smFISH) must pass a value
  that reads `z_view` from the shared state. `SHARED_VIEW_SITES = {"<path>::<qualname>": "<reason>"}` lists their
  door calls; for each, the keyword's value expression must contain an `Attribute` or `Name` whose identifier is
  `z_view` (e.g. `ctx.state.image_view.z_view`, or a local bound from it in the same function). Every other site
  may pass any explicit value (`ZView.MEASURED` for cell tiles, R7; the Image Table's own pinned plane, R6).
- **Exemptions** `ALLOWED = {"<path>::<qualname>": "<reason>"}`, each site-specific, with
  `test_the_allowed_roster_is_live` (every key still names a function that calls a door without its keyword, so an
  entry cannot outlive its site, §7.5 #10) and the same liveness for `SHARED_VIEW_SITES` (every key still calls a
  door).
- A case in `tests/test_guards_bite.py` (through `_run_scan`, as the existing cases do): a synthetic feature module
  calling `load_frame_array(ctx, cache, well, ch, tp, fov)` fires; the same call with `z_view=ZView.MEASURED` does
  not; a synthetic Segmentation site passing `z_view=ZView.MEASURED` where `SHARED_VIEW_SITES` requires the shared
  view fires.

**Tests.** The guard file: `test_every_feature_package_is_named_by_the_registry`,
`test_every_door_call_names_its_view`, `test_the_single_frame_viewers_pass_the_shared_view`,
`test_the_allowed_roster_is_live`, `test_the_shared_view_roster_is_live`; and the guards-bite case.

**Wrong implementation.** (a) A guard that walks `review/features/` by glob instead of from the registry: it passes
today and also passes when a new feature package is mounted from elsewhere; `test_every_feature_package_is_named…`
holds the two to each other. (b) A guard that only checks `load_frame_array`: R7's `load_cell` and the Playground's
`ImageRepository.array` slip past; the bite cases include one of each. (c) Accepting any explicit value at the three
viewers: a Segmentation that passes `ZView.MEASURED` forever passes (b) but not the shared-view test.

**Break it.** In `review/features/image_browser/image_table/image_compose.py`, drop the `z_view=` argument R6 added.
`test_every_door_call_names_its_view` must fail with an `AssertionError` naming
`review/features/image_browser/image_table/image_compose.py::_load_array` (or the function R6 edited). Prove it with
`scripts/prove_guard.sh tests/test_zstack_frame_reads_name_a_view.py` **only if** R1 has merged to the base ref the
script uses; otherwise mutate HEAD (CLAUDE.md §7.5 #1, "it cannot prove a guard over code that is new on this
branch"), and compare the site count it prints with the grep count above.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_frame_reads_name_a_view.py tests/test_guards_bite.py`;
the guard family; `ruff check .`.

**Docs.** ARCHITECTURE.md §5.6 (the data layer): the doors, that each takes a Z view and every feature names it, and
the guard. Beside CLAUDE.md §3's "derive the list from the registry" this is an instance, not a new rule; no
CLAUDE.md edit.

**Review.** That the scan surface comes from the registry. That each `ALLOWED` and `SHARED_VIEW_SITES` reason is
specific. That the guard is not in any lane roster (`test_no_guard_is_in_a_lane`).

**Files.** new `tests/test_zstack_frame_reads_name_a_view.py`, `tests/test_guards_bite.py`,
`_Docs/Markdowns/ARCHITECTURE.md`.

#### T4 — The oracle: kept stacks run with `max` equal import-projected plates run as today, for ND2, CZI and OME; and the rendered plate's known answers

Must land first: **I2**, **I3**, **I4** (each converter keeps planes and can still project), **I5** (the record),
**P1**, **P2**, **P3**, **T1** (the plate), and **S2** only if a converter's member names change (they should not:
§2, Z never enters a member name).

**Reproduce first.**

1. The synthetic writers exist: `tests/_nd2_fixture.write_nd2(path, *, n_pos=2, n_t=2, n_c=1, n_z=1, width=8,
   height=8, …)` (line 126; `plate_value(pos, t, c, z)` at 104 gives each plane its value), `tests/_czi_fixture.write_czi`
   (182) with `plate_tiles` (227), and the OME writer the OME tests use (`tests/test_ome_explode.py`; I4's spec says
   axes `"TCZYX"`). The converters: `pipeline/nd2_explode.explode_nd2` (146), `pipeline/czi_explode.explode_czi`
   (280), `pipeline/ome_explode.explode_ome_tiff` (1318), each gaining `z_import` in I2–I4.
2. The in-process run harness pattern: `tests/_pipeline_plate.run_main` (lines 24–83) runs `process_microscopy.main`
   serially with the well pool replaced by a loop over `process_well_zip_task`; but it wraps
   `process_image_group` and is used with a stub segmenter. This row needs the real group and the real classical
   segmenter, so it gets a helper of its own rather than a flag on that one.
3. 8 × 8 frames (the ND2 fixture's default) are too small to segment. The oracle needs frames with objects:
   check that each writer accepts a pixel array or a value function for its planes; where it only writes
   `plate_value` constants, extend the call (not the writer) with a size of 64 × 64 and paint discs by plane through
   the writer's existing per-plane hook, or report that the writer has none (then the oracle compares CSVs whose
   rows are a single whole-frame object, which still compares the reduction but measures less).
4. Under `max`, §8 Q9 makes a phase or brightfield channel take its own best-focus plane: the oracle's fixtures
   carry **no phase channel**, and one separate test shows the phase channel differs, as decided.

**Change.**

1. New `tests/_zstack_oracle.py` (test helper): `run_plate(input_dir, output_dir, *, nuclear, fluor, extra=()) ->
   Path` — `process_microscopy.main` in process, serial pool (as `_pipeline_plate`), the real
   `process_image_group`, `--segmentation_method classical_threshold --workers 1`. It must not pass `--no_auto_threshold`: keep the
   auto-threshold pass on (it is one of the three readers §2 says need the
   reduction themselves), and pass `--background none --flatfield none` only where T1's answers require it.
   `csv_text(output_dir, well) -> str` (the per-well CSV, decompressed, through `util.csv_gz.open_csv_text`) and
   `label_members(output_dir, well) -> dict[str, bytes]`.
2. New `tests/test_zstack_oracle.py` (fast lane if each run is under a few seconds in process; measure, and move it
   to a gated roster with its cost if not):
   - `test_kept_max_equals_projected[nd2|czi|ome]` — convert the same synthetic file twice, `z_import="kept"` and
     `z_import="max_projection"`; run the first with `--z_handling max`, the second with no Z flag; assert the
     decompressed per-well CSVs are equal **byte for byte**, the `_labels` and `_tophat` members are equal byte for
     byte, and the field-quality records are equal after removing the keys P3 adds (`best_focus_plane_index`,
     `z_planes`, `phase_plane_index`), listed by name in the test — any other differing key is a failure to report
     (P2's saturation-before-reduction rule is the likely candidate: a pixel saturated in any plane is saturated in
     the max, so the fraction should agree; if it does not, that is a finding, not a key to drop).
   - `test_ragged_czi_channels_agree_too` — a CZI fixture whose GFP has 5 planes and DAPI 3 (I3's ragged case).
   - `test_a_phase_channel_does_not_follow_max` — the ND2 fixture with a brightfield channel named as
     `--phase_token`: the kept run's phase measurements differ from the projected run's, and the kept run's field
     record names the plane it took (`phase_plane_index`), per §8 Q9. Asserting the difference, with the plane, is
     what stops a later change from "fixing" the oracle by projecting the phase channel.
3. New `tests/test_zstack_known_answers.py` (same lane decision): T1's `render_plate` through `run_plate` at each
   handling (`max`, `mean`, `best_focus`, `plane --z_plane_index 2`) and with no Z flag (page 0, H2's record), with the
   flags T1's docstring names; for every nucleus the CSV's GFP mean equals `PlateAnswers` exactly, matched by
   centroid; the field-quality record's best-focus index per field and timepoint equals the answer; `z.plane_indices`
   and `z.planes_total` are as run. This is §8 Q11's rendered multi-well, multi-field, multi-channel Z time lapse.

**Wrong implementation.** (a) A `max` reduction done after the float cast with a different rounding than the
converter's projection (for instance a mean of the top two planes, or a max over float32 of a `uint16` stack
converted with an offset): the byte-for-byte CSV fails. (b) A reduction that skips the auto-threshold reader (§2's
"three readers do not go through `_load_image_group`"): the thresholds differ, and with them the CSV's above-threshold
columns, so (a)'s test catches it only because the pass is left on — which is why `run_plate` must not pass
`--no_auto_threshold`. (c) Best focus chosen per well: the known-answers test fails on the field pair.

**Break it.** In P2's reducer, make `max` read page 0. `test_kept_max_equals_projected[nd2]` must fail with an
`AssertionError` naming the first differing CSV line; `test_zstack_known_answers.py`'s `max` case must fail naming
the nucleus and `7 g` against `1 g`.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_oracle.py tests/test_zstack_known_answers.py`;
`ALLWELL_TEST_WORKERS=0 scripts/test.sh tests/test_zstack_oracle.py --durations=0` once, to decide the lane (§2:
a fast-lane file that costs tens of seconds is a harness cost); the converter test files the I rows name; the guard
family; `ruff check .`.

**Docs.** ARCHITECTURE.md §6.2a/§6.2b and the OME converter paragraph: one sentence each, that a kept plate run with
`max` measures what the projected plate measured, and the test that holds it. §10.4: the two files' lane.

**Review.** That the oracle compares decompressed CSV text, whole, not a selection of columns. That the list of
field-record keys dropped from the comparison is exactly P3's additions. That no phase channel is in the oracle's
fixtures, and the phase test asserts the difference.

**Files.** new `tests/_zstack_oracle.py`, new `tests/test_zstack_oracle.py`, new `tests/test_zstack_known_answers.py`,
`tests/_lanes.py` (only if the timing moves them to a roster), `_Docs/Markdowns/ARCHITECTURE.md`.

#### T5 — New test files are placed in their lanes, and every new guard has a bite case

Must land first: **T3** and **H7** (the two guards this work adds that read the whole tree), **E1** (the public-data
roster). Lands at the end of stage 1; its rules then hold every stage-2 file as it is written.

**Reproduce first.** Two placement rules exist today and neither reaches this work's files:

1. `tests/test_the_fast_lane_stays_fast.py:474 test_a_nanowell_test_file_joins_a_nanowell_roster` globs
   `test_nanowell*.py` only. Section R's `tests/test_zstack_nanowell_reads.py` and `test_zstack_nanowell_bar.py`
   (R11, N9) are nanowell tests under another prefix: they fall into the fast lane unseen, which is how the fast
   lane once came to spend a third of its time on nanowell tests. (Measured on HEAD: widening that glob to
   `test_*nanowell*.py` finds 15 loose files today — Scatter, Image Table, Multivariate tests that read nanowell
   observations — so widening it is a separate decision, not this row's.)
2. Nothing requires a test that imports the remote test hosts (`tests._fake_remote`, `tests._standin_remote`,
   `tests._hold_cluster`) to be in a gated roster. Measured on HEAD: the two that do and are not in `REMOTE_FILES`
   are both in `NANOWELL_E2E_FILES`/`NANOWELL_FEATURE_FILES`, i.e. in *a* gated roster. `tests/test_zstack_remote.py`
   (P6) and `test_zstack_remote_channel_slot.py` (H6) are this work's candidates.
3. Nothing checks that a guard has a case in `tests/test_guards_bite.py`; its docstring asks for one (lines 1–20).

**Change.** New guard `tests/test_zstack_tests_are_placed.py`, stated over the files this work names
(`tests/test_zstack_*.py` and `tests/test_one_image_reader.py`), decided from their imports and source, not from a
list:

- `test_a_zstack_test_that_reaches_a_remote_host_is_in_a_gated_roster` — a file importing one of the three remote
  helpers is in `REMOTE_FILES` or a nanowell roster.
- `test_a_zstack_nanowell_test_is_in_a_nanowell_roster` — a file that imports `tests._nanowell_synth`, or anything
  under `review.features.nanowell` or `pipeline.nanowell_`, is in `NANOWELL_E2E_FILES` (it renders tiles and
  detects) or `NANOWELL_FEATURE_FILES`, unless it is a full-app file (same exemption regex as line 485).
- `test_a_public_data_test_is_in_its_lane` — a file that calls `tests._public_data.require` is in
  `PUBLIC_DATA_FILES`, and every file in that roster calls it.
- `test_every_zstack_guard_has_a_bite_case` — a file in the set that reads the whole tree (the regex of
  `test_no_guard_is_in_a_lane`, line 497: `python_sources|parsed_sources|root_modules`, plus `parse_source`) is named,
  as a module string, in `tests/test_guards_bite.py`.
- Each rule gets a bite case in `tests/test_guards_bite.py` (a synthetic `test_zstack_x.py` importing
  `tests._fake_remote` and in no roster must fire), so the meta-guard is itself held.

**Tests.** As above.

**Wrong implementation.** (a) A hand list of this work's test files with their lanes: every new file escapes it until
someone edits the list. The rules read imports. (b) A rule that only checks the `test_zstack_` prefix for a roster
entry: a nanowell test named `test_zstack_x.py` is in no roster and passes; the import rule rejects it.

**Break it.** Remove `test_zstack_public_cho.py` from `PUBLIC_DATA_FILES`. `test_a_public_data_test_is_in_its_lane`
must fail naming the file.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_tests_are_placed.py tests/test_guards_bite.py
tests/test_the_fast_lane_stays_fast.py`; the guard family; `ruff check .`.

**Docs.** ARCHITECTURE.md §10.4: the placement rules for this work's test files. `tests/_lanes.py`'s module docstring
gains one sentence pointing at the guard.

**Review.** That the rules decide from imports. That the guard is in no roster.

**Files.** new `tests/test_zstack_tests_are_placed.py`, `tests/test_guards_bite.py`, `tests/_lanes.py` (docstring;
and roster lines for any file the guard finds misplaced, each a finding named in the report), `_Docs/Markdowns/ARCHITECTURE.md`.

#### T6 — Datasets written before this work load and run unchanged

Must land first: **P3** (the `z` block and `read_pipeline_info`'s default), **I5** (the record's Z keys and
`dataset_z`), **I1** (the marker's `OMITTED_AT`, so an old done marker still resumes), **P1** (the settings digest
with Z flags that default to `None`), **R1** (`dataset_has_stacks`, `plane_options`).

**Reproduce first.** `tests/test_backwards_compat.py` (129 lines) reads `tests/fixtures/legacy_dataset/`
(`pipeline_info.json`, `measurements_A01.csv`) and asserts the sidecar's defaults
(`test_legacy_pipeline_info_defaults_new_keys`, line 28). It has no `in/` folder, no acquisition record, no
converter marker, no output archive. A dataset **projected at import** by today's converters is indistinguishable
from a 2-D dataset (`spec_I`'s last contradiction): its record and marker have no Z keys. That is the shape every
user's existing converted plate has, and nothing tests it.

**Change.**

1. A committed fixture `tests/fixtures/legacy_projected_dataset/`, generated **once from code before I2 landed**
   (the integration branch at the commit before I2's merge, or `origin/main`): a `write_nd2(n_pos=2, n_t=2, n_c=2,
   n_z=3, width=32, height=32)` file converted by `explode_nd2` as it then was (which projects), then run by
   `process_microscopy.main` as it then was, keeping `in/<well>.zip`, `in/acquisition.json`, the `.aw_converted`
   marker, `out/<well>.zip`, the per-well CSV and `pipeline_info.json`. Keep it small (a few hundred kB). The
   generating commands go in the test module's docstring with the commit used, so it can be regenerated. It is a
   binary fixture committed on purpose: it must be what the old code wrote, which no current code can produce.
2. `tests/test_backwards_compat.py` gains:
   - `test_a_legacy_sidecar_reads_as_no_z_handling` — `read_pipeline_info(LEGACY)` gives `info["z"] ==
     {"handling": None}`, and the same for the projected fixture.
   - `test_a_projected_import_reads_as_two_d` — on the projected fixture: `dataset_z(read_record(in/))` gives
     `z_import is None` (not `"max_projection"`: the old record cannot say so, and nothing may claim it did);
     `convert_marker.z_import_of(dest)` is `None`; `dataset_has_stacks` is `False` and `plane_options` is `[]`; every
     `in/` member has one page.
   - `test_an_old_conversion_still_resumes` — the converter, re-run on the fixture's source with
     `z_import="max_projection"`, reads the old done marker as matching and skips every well (I1's `OMITTED_AT`); with
     `z_import="kept"` it does not.
   - `test_an_old_run_is_reused_by_a_run_without_z_flags` — the settings digest the current code computes for the
     fixture's recorded arguments equals the digest stored in its `pipeline_info.json` / completion seal, so a plain
     re-run reuses every well (P1: flags that default to `None` do not join the digest).
   - `test_an_old_dataset_opens_without_a_z_surface` — through R1's `dataset_dims`, and (Qt-free) `ZView.MEASURED`
     resolving to plane 0 for every well via `resolve` with the default block.

**Wrong implementation.** (a) `read_pipeline_info` returning `None` for an absent block (P3's own wrong
implementation): the first test fails. (b) Reading an old record's missing `z_import` as `"max_projection"`
("it must have been projected"): the record does not say so, and a 2-D source would read the same; the second test
fails. (c) Adding the Z flags to the digest with their `None` defaults spelled out: every old well is re-run; the
reuse test fails.

**Break it.** In P1's digest, include `z_handling=None` explicitly. `test_an_old_run_is_reused_by_a_run_without_z_flags`
must fail with the two digests in the message.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_backwards_compat.py`; the I-row and P-row test files that
`python scripts/lane_needed.py fast` names; the guard family; `ruff check .`.

**Docs.** ARCHITECTURE.md §5.7 (persistence) or the sidecar section: datasets from before the work read as "no
handling", and a projected-at-import plate reads as 2-D, with the reason. README_WellViewer.md, the converters'
section: an older converted plate cannot say it was projected (one sentence; `spec_I` puts it there too — whichever
row lands second checks the sentence is not duplicated).

**Review.** That the fixture was generated from pre-I2 code (the commit in the docstring is an ancestor of I2's
merge). That nothing in the tests regenerates it.

**Files.** new `tests/fixtures/legacy_projected_dataset/` (files), `tests/test_backwards_compat.py`,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

### 10.13 Section D and W1

These rows change documents and close the work. None of them changes behaviour, so none has a "Break it" in the
mutation sense; each has instead the check that would fail if the document said something the tree does not do.

#### D1 — ARCHITECTURE.md describes the Z work as it now is, in one pass at each stage's close

Must land first: every row of the stage being closed. The rows themselves each carry a **Docs** line and edit the
section they touch as they land; D1 is the reconciliation of those edits, not their substitute. It runs once at the
close of stage 1 and once at the close of stage 2, and is `done` only after the second.

**Reproduce first.** ARCHITECTURE.md is about 28,600 lines (CLAUDE.md says ~8,700: stale, see the contradictions).
Before writing, list every heading the stage's rows edited (`git log --format= -p <stage base>..HEAD --
_Docs/Markdowns/ARCHITECTURE.md | grep '^@@'`) and every new module the stage added (`git diff --name-status --diff-filter=A
<stage base>..HEAD -- '*.py'`).

**Change.**

1. **The module map (§3).** Every new module appears in its package's row with one line of purpose: as the sibling
   specs name them, `pipeline/zstack.py`, `pipeline/zstack_record.py`, `pipeline/zstack_link.py`,
   `pipeline/tiff_codecs.py` (E0), `review/domain/z_view.py`, the Analyze Z-stack controls module and section (P5's
   names), `widgets/step_scrubber.py` and `review/core/z_bar_view.py` (R's names), `datasets/core/z_plane_picker.py`
   (I's name) — use the names the merged rows actually used, read from the tree, not from this list.
2. **The data flow.** One place states the whole chain once — kept at import (§6.2a–c), read and reduced at
   `_load_image_group` and the three readers that bypass it (§2), recorded in the `z` block (§6b), resolved through
   `ZView` in Review (§6.1) — and the other sections point at it rather than restating it.
3. **No history.** Each section describes the code as it is: no "now", "no longer", "was", "new"; `python -m pytest`
   is not run for this but `tests/test_doc_version_sync.py` is, and its `test_no_introduced_in_version_markers`.
4. **Renamed and moved things.** For each rename the stage made, `scripts/rename_sweep_check.sh <old> <new>`; and
   the concept sweep CLAUDE.md §7.5 #6 asks for: grep the document for "max projection", "projected at import",
   "first page", "page 0", "Z planes are dropped" and read each hit against the code (before the work, the docs
   correctly said converters project; after it, a sentence saying so is false unless it names `z_import`).
5. **References to the tracker.** ARCHITECTURE.md:18759 cites `Z_STACK_TRACKER.md`, which D3 deletes: rewrite each
   such sentence to state the fact it pointed at.

**Tests.** No new test. `tests/test_doc_version_sync.py`, the docs lane (`scripts/test.sh` on a docs-only change
runs it), and the guards that read ARCHITECTURE.md (`python scripts/change_scope.py` names them).

**Wrong implementation.** Appending a "Z stacks" chapter that restates what each section should say, leaving the old
sentences about projection in place: two descriptions of one behaviour, one of them false.

**Check.** For every module in step 1's list, `grep -c` its path in ARCHITECTURE.md is at least 1; every grep hit
of step 4's concept words has been read and either matches the code or was rewritten; `grep -n Z_STACK_TRACKER
_Docs/Markdowns/ARCHITECTURE.md` is empty after stage 2's pass.

**Run.** `scripts/test.sh` (docs lane); `ruff check .` is not needed (no code).

**Review.** A reviewer reads the data-flow section against the code path, from `analyze.run_spec._collect_run_spec`
inward, and names any sentence the code contradicts.

**Files.** `_Docs/Markdowns/ARCHITECTURE.md`; `CLAUDE.md` only for the stale line count (one figure).

#### D2 — The manual explains Z stacks, and the help topics point at it

Must land first: P5 (the Analyze card), I8/I9-equivalent rows that add the converters' Z choice (the I rows' names),
R2/R3 (the Z bar), and, at stage 2's close, K's and V's user-visible rows. Same two-pass rhythm as D1.

**Reproduce first.** `_Docs/Markdowns/README_WellViewer.md` has sections "1. Data", "2. Filename schema",
"5. Image correction", "Convert OME/CZI/ND2", "Zip Loose Folder", "CSV output format", the Review pages. No section
mentions Z. `ui/help_topics.py` maps each Analyze section and each page to a manual heading;
`tests/test_help_topics.py::test_every_analyze_section_has_a_topic` fails when an Analyze section has no entry in
`ANALYZE_SECTION_HELP`, so **P5's card fails that test unless P5 adds the entry** (P5's Files omit
`ui/help_topics.py`: a contradiction; P5's worker should add it, and D2 only checks it).

**Change.**

1. A manual section "Z stacks" placed after "2. Filename schema" and before image correction, covering: what a
   stack is in All-Well's terms (one multi-page file per channel, or per-plane files joined at import); the
   choices in the Analyze card and what each measures (`max`, `mean`, `plane`, `range`, `best_focus`, `volume`
   in stage 2), with the rule that best focus is chosen per field and timepoint and that a phase channel takes its
   own plane; the converters' keep-or-project choice and what an older converted plate can and cannot say (T6);
   the Z bar in Review and which pages follow it; what the CSV records (the `z` block keys a user sees, by the
   §10.1 names); the missing-codec message (E0) and what to install.
2. Each section the Z work changed gains its sentence in place (Convert OME/CZI/ND2, Zip Loose Folder, CSV output
   format, Tracking at stage 2), not a pointer only.
3. `ui/help_topics.py`: the Z-stack card's entry names the new heading; any page whose Z bar the manual describes
   names it too if it has a topic entry.
4. Numbering: inserting a numbered section renumbers the ones after it. Check `ui/help_topics.py` and
   `tests/test_help_topics.py` for headings matched by number ("3. Channels", "4. Segmentation" are the first ones
   at risk) and change the topic strings with the headings in the same commit; an unnumbered heading avoids it.

**Tests.** `tests/test_help_topics.py` (every topic resolves to a heading that exists); the docs lane.

**Wrong implementation.** A Z section that lists the CLI flags and nothing about what each choice measures: the
manual is for a person choosing between max and best focus, and the choice changes their numbers.

**Check.** Every value of `--z_handling` in `cli_args.py` and every label in the Analyze card appears in the
section; every help topic resolves.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_help_topics.py`; the docs lane.

**Review.** A reviewer who has not read the tracker reads the section and says what `max` and `best_focus` would
each give on a plate with cells in different planes; a wrong answer is a finding against the prose.

**Files.** `_Docs/Markdowns/README_WellViewer.md`, `ui/help_topics.py`, `tests/test_help_topics.py` (only if
headings are matched by number).

#### D3 — Reconcile the tracker against the tree, give its deferred decisions a home, and delete it

Must land first: every other row `done` or `declined`, D1's and D2's second pass, and the stage-2 measurements the
tracker waits on (M6, M7, M10).

**Reproduce first.** The tracker is a live document (CLAUDE.md §6.1 #7) and is deleted by the PR that closes its
last row. Three things in it outlive the work and are lost with the file: §9 (deferred rows and the decisions
behind them), the M-row results (M2, M6, M8, M10: measurements that justified choices; D4, which would have
retired the measurement tool, is declined, so the tool stays and its results need a place), and §8's answered
questions that the code now encodes. References to the file outside it, found on HEAD:
`services/zstack_measure.py:4`, `pipeline/zstack_measure.py:3`, `_Docs/Markdowns/ARCHITECTURE.md:18759`; and every
code comment or docstring that cites a row id (`grep -rn "Z_STACK_TRACKER\|tracker row\|row [A-Z][0-9]" --include=*.py`
at the time of D3, read by hand: a bare "E2" can also be a well id).

**Change.**

1. **Reconcile (CLAUDE.md §6.1 #6).** For every item of §3 (the findings) and every row of §7, re-read it against
   the tree — not against the row's state and not against its line numbers — and record in the row: the test that
   holds it, or the reason it is declined. Counts in the header are derived from the rows (rule 3). Any item found
   not done reopens; D3 waits for it.
2. **A home for §9.** The deferred items are decisions with reasons, not history: each goes either into
   ARCHITECTURE.md as a statement of what is not built and why, beside the section it concerns ("volume measurement
   is not offered for … because …"), or into a GitHub issue that the ARCHITECTURE sentence links. Which of the two is
   the user's choice; the spec's default is the ARCHITECTURE statement, with an issue only for items someone means to
   build.
3. **The measurement results.** M2/M6/M8/M10's numbers go into the module docstring of the measurement tool
   (`pipeline/zstack_measure.py`), each with the dataset and the command, since the tool stays.
4. **References.** Rewrite each reference found in "Reproduce first" to state the fact it pointed at; no code or doc
   names the tracker or a tracker row afterwards (`grep -rn Z_STACK_TRACKER` over the tree is empty).
5. **Delete** `_Docs/Markdowns/Z_STACK_TRACKER.md` in the PR that closes the last row, and say so in its body.

**Tests.** The guard family and the docs lane; `tests/test_doc_version_sync.py`. If any test reads the tracker by
path (check with grep before deleting), it is removed or repointed in the same commit.

**Wrong implementation.** Deleting the file with §9 in it: the next person to ask "why is there no volume mode for
the nanowell tab" finds nothing, and the decision is re-made from zero.

**Check.** The grep in step 4 is empty; every §9 item names where it now lives; the reconciliation table in the PR
body has one line per §3 item with its test or reason.

**Run.** The guard family; the docs lane; `scripts/rename_sweep_check.sh Z_STACK_TRACKER ARCHITECTURE`.

**Review.** A reviewer takes ten §3 items at random and finds each one's test in the tree.

**Files.** `_Docs/Markdowns/Z_STACK_TRACKER.md` (deleted), `_Docs/Markdowns/ARCHITECTURE.md`,
`pipeline/zstack_measure.py`, `services/zstack_measure.py`, any file citing a row.

#### W1 — Each row is built by one implementer and accepted by a different reviewer

This is a process row (§10.0); it has no code. It stays open until the last stage's PR is opened.

**What done means for each other row.** A row goes to `done` only when its line in §7 carries `reviewed: accepted
(round N)` written by the orchestrator after the reviewer's acceptance, together with the evidence the row's spec
asks for: the test that fails under the spec's **Break it** mutation, with its failure message quoted. A reviewer's
acceptance without that evidence is not acceptance.

**The rounds.** The implementer works from the row's spec in this file and its siblings; it runs only the files the
spec's **Run** line names (with `ALLWELL_TEST_WORKERS=1` when several implementers share the container, CLAUDE.md
§6.1 #8); it does not run the whole lane. The reviewer is a different agent, given the diff, the spec, and the
instruction to be adversarial: check the **Wrong implementation** named in the spec is rejected by a test, make the
**Break it** edit itself on a scratch worktree, and read every new roster entry's reason. A rejection returns to the
same implementer with the reviewer's findings; after a third rejected round the orchestrator decides the row with
the user rather than starting a fourth.

**What the orchestrator does between rounds.** Merges accepted rows in dependency order (each spec's "Must land
first"); runs the guard family and the lanes the merged rows reach once per round, on the merged commit, and records
which commit the result belongs to (CLAUDE.md §2: a run is evidence only for its tree); starts the next round on rows
that are unblocked and share no files.

**Naming.** No model, vendor or product name appears in the tracker, the specs, commit messages or PR bodies for this
work; the two roles are "implementer" and "reviewer".

**Check for closing W1.** Every `done` row in §7 has its `reviewed:` line; the count of such lines equals the count
of `done` rows; the last stage's PR is open.

**Files.** `_Docs/Markdowns/Z_STACK_TRACKER.md` (row lines only).

### 10.14 Measurement specifications

#### 10.14a Measurements M1, M3, M5

These are run before the rows they gate and write their numbers into the tracker; none changes product code.
Scripts live outside the repository tree (the scratchpad or `/tmp`) unless stated, because a measurement script
is not a test and is not shipped. Each run's command, machine and tree state are written beside its numbers.

#### M1 — The cost of showing one plane of a stack held in a zip member

**Question (tracker §4).** How long does Review take to show one plane of an 11 × 2048 × 2048 uint16 stack stored
as a zip member, and how much memory does it hold? The answer decides S1's `MEMBER_COMPRESSION` and whether
members stay `ZIP_STORED`, R1's cache (cache decoded stacks under `review/data/memory_budget.py`, or decode one
plane per request), and N2's tile cache.

**What is already known (checked, not yet measured).** `ZipMemberReader.open` (`pipeline/zip_members.py:110–112`)
reads the whole member into memory before tifffile sees it, so today one plane costs the whole member whatever
the member's compression. Python 3.11's `ZipExtFile.seek` has no fast path for a stored member: a backward seek
rewinds and reads forward again, so handing tifffile a `ZipExtFile` does not give it random access either, and
tifffile reads every IFD to build the series (the IFDs sit after each page's data). The converters already
write `ZIP_STORED` (`nd2_explode.py:324`, `czi_explode.py:500`, `ome_explode.py:1547`); Datasets containers write
`ZIP_DEFLATED` at level 1 (`datasets/core/containers.py`). imagecodecs is not installed here; zlib TIFF
compression works without it (with `photometric='minisblack'`); LZW does not.

**Script.** `scratchpad/m1_plane_cost.py` (the session's scratchpad), not
committed. It:

1. Builds one realistic stack: 11 planes of 2048 × 2048 uint16, each plane a field of Gaussian nuclei over a
   noisy background with defocus that varies by plane (so deflate and zlib achieve a realistic ratio — a
   constant or random array gives a ratio that says nothing). Fixed seed.
2. Writes it six ways: (a) `tifffile.imwrite(photometric='minisblack', metadata={'axes': 'ZYX'})` into a zip as
   a `ZIP_DEFLATED` level-1 member (Datasets' setting); (b) the same TIF as a `ZIP_STORED` member; (c) a
   zlib-compressed TIF (`compression='zlib'`) as a `ZIP_STORED` member; (d) the uncompressed TIF as a loose file;
   (e) (a) at deflate level 6 (the zipfile default); (f) a 2-D 2048² member, the baseline of today.
3. For each, in a **fresh subprocess per case and per plane** (so neither the page cache of Python objects nor
   tifffile's caches carry over), times and records peak memory for:
   - *today's Review path*: `ZipFile.read` → `BytesIO` → `tifffile.imread` (the whole series) → plane k;
   - *one page from bytes*: `ZipFile.read` → `TiffFile(BytesIO).pages[k].asarray()`;
   - *one page through the archive*: `TiffFile(zf.open(member)).pages[k].asarray()` (only meaningful for
     stored members; deflated members are included to show the cost of the forward read);
   - *page count only*: `len(TiffFile(...).series[0])` / `series[0].shape[0]`, decoding nothing;
   for k = 0, 5, 10.
   Timing is `time.perf_counter` around the call, median of 5 subprocess runs. Peak memory is
   `tracemalloc` peak (Python-side allocations, which numpy's buffers report to since numpy 1.13) **and**
   `resource.getrusage(RUSAGE_SELF).ru_maxrss` at exit, minus the same figure for a subprocess that imports
   the same modules and does nothing.
4. Cache state: try `sync; echo 3 > /proc/sys/vm/drop_caches` before each cold run; in this container that is
   expected to be refused (no privilege), in which case every figure is a warm-cache figure and the result
   says so. Cold-disk cost on a user's spinning or network volume is then not measured, and the row says
   that rather than implying it.
5. Prints one JSON record per case and a table, and writes them to the scratchpad.

**Record.** In the tracker's §4 M1 row: the table (case × method × plane → ms, peak MB), the machine
(`nproc`, RAM, Python and tifffile versions), the cache state, the commit, and the script's path and seed —
the method beside the number (§7.5 #7). Then the decision it supports, stated with its threshold: if one plane
of a stored member through the archive costs under about 100 ms and holds about one plane of memory,
`MEMBER_COMPRESSION = None`, members stay `ZIP_STORED`, and R1 decodes per plane with a small LRU; if every
path costs the whole member, R1 caches decoded stacks under the memory budget and N2 decodes a stack once per
tile. The numbers decide; this spec does not pre-empt them.

**Unblocks.** S1 (the writer's compression; whether `open_stack` over a zip member is worth streaming), R1
(the decode cache), N2 (the tile cache).

#### M3 — Peak memory of one pipeline worker on an 11-plane group

**Question.** Peak memory of one pipeline worker loading an 11-plane group with a streamed projection, against
today's 2-D group. Confirms (or refutes) that the reduction modes need no change to
`pipeline/parallelism.py::plan_parallelism` (187), which sizes workers by CPU only.

**Depends on:** S1 for the streamed path (`zstack.open_stack` + `reduce_stack`). Before S1 lands, the script
carries a 20-line local stand-in for the streamed max and mean (one plane plus the accumulator), and the
record says which was measured; the measurement is repeated against S1's code before P2 closes.

**Script.** `scratchpad/m3_worker_memory.py`, not committed. It builds a two-channel group (nuclear and one
fluorescence channel), 11 planes of 2048² uint16 each, written per S1 (minisblack, ZYX) as `ZIP_STORED`
members of a well zip, and the matching 2-D group. In a fresh subprocess per case it runs the worker's real
load path as far as the pipeline does it — `ZipMemberReader.open` (which reads the whole member into
`BytesIO`, `pipeline/zip_members.py:110–112`), then (i) today's `load_2d_gray_with_ceiling` (page 0),
(ii) a whole-stack read followed by `np.max(axis=0)`, (iii) the streamed max, (iv) the streamed mean (float32
accumulator) — and records `ru_maxrss` minus an import-only baseline, and `tracemalloc` peak. It repeats with
`fov_threads = 1, 2, 4` threads loading groups at once in one process (the `ThreadPoolExecutor` of
`_process_groups_in_worker`, `process_microscopy.py:1831`), because the worker's peak is the per-group peak
times concurrent groups. Segmentation is not run (its memory is per plane and unchanged by Z); the record says
so.

**Record.** In §4 M3: per case and thread count, peak MB; the ratio to the 2-D group; the arithmetic for a
default plan on this machine (workers × fov threads × per-group peak against 15 GB). The decision: if the
streamed modes stay within about the 2-D peak plus one member's bytes (the `BytesIO` copy), `plan_parallelism`
is unchanged for reductions and only `volume` needs a memory term (P2/V-rows); if the `BytesIO` copy dominates,
S1's `open_stack` should read from the archive rather than from `ZipMemberReader.open`, which then becomes an
S1 or P2 change, raised with the orchestrator before either is worked.

**Unblocks.** P2 (whether `plan_parallelism` changes for reductions), and S1's streaming decision together with
M1.

#### M5 — Do public ND2, CZI and OME files carry a usable Z step, and is depth ragged?

**Question.** Do public ND2, CZI and OME sample files carry a usable Z step, and is depth ragged across channels
or positions? Decides S4 (which source field each reader trusts; how often "agreed" yields `None`) and whether
best focus and the volume rows can use physical units.

**Depends on:** network access to `downloads.openmicroscopy.org` (and, for the CTC file, to
`data.celltrackingchallenge.net`); run together with E4, which opens the same ND2 and CZI candidates for their
dimensions — one download serves both. If the proxy refuses the host, the row is blocked on that host, said so,
and S4 is specified against synthetic files only (it already is; M5 then only fails to confirm it).

**Script.** `scratchpad/m5_z_calibration.py`, not committed; data downloaded into a cache outside the
repository (`~/.cache/allwell-zstack-data/`, the location E1 will formalise), each file checked against its
size, and its SHA-256 recorded. Files: `tubhiswt-4D.zip` (§4a, OME, 86 files, `SizeZ=10`), the ND2 candidates
`ND2/aryeh/multipoint.nd2` and `ND2/karl/sample_image.nd2`, every CZI under `Zeiss-CZI/` whose listing size is
under about 500 MB (list the directory first; record what was skipped and why), and `Fluo-N3DH-CHO` (no
metadata — its result is "no Z step", which is itself the case S4's `None` exists for). For each file, with the
app's own readers only (so the measurement is of what the app can see, not of what another library can):

- ND2: `pipeline.nd2_read` (the `nd2` package is installed here) — the layout's `size_z`, the
  `axesCalibration` triple and its calibrated flags, the `ZStackLoop` step if any, and depth per position and
  per channel.
- CZI: `pipeline.czi_read` (pure Python; metadata needs no codec) — `Scaling/Items/Distance` for X, Y and Z in
  metres, `size_z`, and depth per scene and channel from the subblock directory.
- OME: `pipeline.ome_acquisition` / `ome_explode`'s metadata reader — `PhysicalSizeZ` and its unit, `SizeZ`,
  per `Image`, and whether the multi-file dataset is read as one image.

For each file, it records: Z step and unit as stored and in µm; whether the step is flagged calibrated (ND2) or
stated at all; plane count; whether depth is the same for every channel and every position (ragged or not);
and whether X/Y calibration is present (S4's "agreed" rule needs both).

**Record.** §4 M5 (one table, file × the fields above) and §4a (each file's URL, size and SHA-256 under its
format's heading, replacing "candidates, not inspected" for the files opened). Say plainly which files had no
usable Z step.

**Unblocks.** S4, I10c (the converters' readouts of the Z step and the not-calibrated note), V3 (3-D
measurement in µm), K5 (3-D track distances in µm).

#### 10.14b Measurements M11, M12

Both are run in this container on rendered stacks, because no public nanowell Z stack is known (§3.6.2). A
measurement is not a feature: its deliverable is a number written into its §4 row, with the method beside it, and
the one piece of code later rows need (`tests/_nanowell_stack.py`). The measuring script itself lives in the
session's scratchpad; its full text, the seeds and the raw table go in the body of the pull request that writes the
numbers into §4, so the figure can be reproduced without the script being part of the tree. The conclusion is
reported with what it can and cannot show: a rendered stack has exactly the lateral drift between planes that the
renderer put in, so these measurements test the **registration's** consistency across planes, never a real
microscope's.

#### M11 — Do per-plane registrations of one stack agree to well under a pitch?

Must land first: nothing (it uses today's 2-D registration on one plane at a time). It is needed by G2 and G4, and
builds the helper N1, N12 and G4 use.

**Reproduce first.** Nothing to reproduce: the question is open. What exists to measure with:
`nanowell_run.locate_timepoint` (538–677, the run's own path from images to positions, including lattice phase and
the whole-vector step choice), `tile_register.pair_offsets` (847), `agreed_offsets` (852) and `disagreeing_pairs`
(878) with `LAYOUT_DISAGREES_PITCHES = 0.5` — the tools the run already uses to make a well's **timepoints** agree on
its tile layout (`_agree_tile_layouts`, 2740), which is the same question asked across planes.

**Change.**

1. `tests/_nanowell_stack.py` (committed; the only code this row adds):
   `stack_tiles(rendered, *, planes: int, focus_plane, sigma_px_per_plane: float = 1.5, contrast_per_plane: float =
   0.15, drift_px_per_plane=(0.0, 0.0), invert_beyond: int | None = None, noise: float = 0.01, seed: int = 0) ->
   dict[str, np.ndarray]`: each tile of a `render_tiles` result made a `(Z, Y, X)` float32 stack. `focus_plane` is
   an int or a per-tile dict; plane *z* of a tile is its image blurred by a Gaussian of sigma
   `sigma_px_per_plane × |z − focus|`, its contrast about the mean scaled by `max(0, 1 − contrast_per_plane × |z −
   focus|)` (and its sign flipped beyond `invert_beyond` planes, phase contrast's halo inversion), shifted by `z ×
   drift_px_per_plane` with sub-pixel interpolation, plus seeded noise. `focus_plane_of(stacks)` returns the true
   focus plane per tile. `write_stack_archive(stacks, path, record)` writes an archive and acquisition record once S1's
   `write_stack` exists (until then it is absent, and M11 does not need it). Cost: one `ndimage.gaussian_filter` per
   plane per tile; held to a time bound in `tests/test_nanowell_test_helpers_stay_cheap.py`
   (`test_stack_tiles_is_cheap` with the measured figure) and to an oracle (`test_stack_tiles_focus_plane_is_the_
   rendered_tile`: plane `focus` equals the rendered tile exactly when noise is 0).
2. The measuring script (scratchpad): for seeds 0–9, grids 3 × 3 and 2 × 4, overlaps 10 % and 5 %, 11 planes, focus
   planes per tile drawn from a tilted surface (true focus 3 to 7), and two drift settings (none; 0.3 px a plane in
   X): for each plane *k* run `locate_timepoint` on that plane's images and keep `positions`, the registration's tile
   `source`s and its `steps`. Then per pair: `pair_offsets` per plane, `agreed_offsets` across planes, the largest
   departure of any plane from the focus plane's offset (µm and pitches), and `disagreeing_pairs`.

**Report (into §4's M11 row).** Per distance from focus (0, 1, 2, 3, 4+ planes): the median and largest departure
of a pair's offset from its focus-plane offset, in pitches and in pixels; the share of tiles placed `recorded`
(registration gave up on that plane); the number of pairs in `disagreeing_pairs`. With drift: the same, with the
expected departure (`|Δz| × 0.3 px`) beside the measured one.

**Decision rule, written into the row.** One registration serves every plane (G2 as specified) if, on every plane
where a pair registers by content, the departure without drift is under 0.05 pitch and under 1 px, and with drift
it matches the rendered drift to within 0.2 px. If planes far from focus fail to register (`recorded`), that says
the geometry image must be the focus plane (N1), not that the planes' geometry differs. If the drift case is
**not** recovered, real drift between planes would be invisible to one registration; G2 then gains a question for
the user (register each plane, or measure and state drift).

**Tests.** Only the helper's two tests above; the measurement is not a test.

**Wrong implementation.** Registering each plane through `register_tiles` alone (skipping the lattice phase and the
step choice the run uses), so the measurement measures a different registration from the run's; reporting a
departure averaged over pairs (a single pair a whole step off is the failure that matters, and `disagreeing_pairs`
is what the run acts on).

**Break it.** Set `contrast_per_plane = 0` and `sigma_px_per_plane = 0` in the script: every plane is the focus
plane and the departures must be exactly 0; if they are not, the script is measuring its own noise or a
nondeterminism, and the run is void.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_nanowell_test_helpers_stay_cheap.py` for the helper;
the script with `python -I` from the scratchpad.

**Docs.** §4's M11 row (the numbers, the method in one sentence, the PR); nothing in ARCHITECTURE or README.

**Review.** That the script calls the run's own locating function; that the report states what rendered data
cannot show (a real stage's drift between planes).

**Files.** `tests/_nanowell_stack.py`, `tests/test_nanowell_test_helpers_stay_cheap.py`,
`_Docs/Markdowns/Z_STACK_TRACKER.md` (the M11 row only).

#### M12 — With a best-focus plane per tile, how often do neighbours differ, and does registration degrade?

Must land first: **S1** (`best_focus_index`, the normalised Tenengrad of §8 Q50: the measurement must use the
function the run will use) and **M11** (the helper). It informs §8a Q15, which is decided; a result against it is
reported to the user, not acted on.

**Reproduce first.** Nothing to reproduce. §8a Q15 chose the phase best-focus plane per tile; M12 measures the
consequence: two neighbouring tiles located on different planes overlap in pixels that were imaged at different
focus, which is exactly what the overlap correlation (`correlate_overlap`, 613) and the content-decided step
choice (`choose_step`, 489) compare.

**Change.** None to the tree beyond M11's helper. The measuring script (scratchpad):

1. Plates: 3 × 3 and 4 × 4 wells; focus surfaces flat (every tile on one plane), tilted (neighbours differ by 0 or
   1), steeply tilted (neighbours differ by up to 3), and curved (a bowl); 11 planes; seeds 0–9; `invert_beyond` off
   and at 4.
2. Per tile: `best_focus_index(stack, planes)` against the true focus plane (exact, within ±1, further).
3. Three geometry strategies, each through `locate_timepoint`: **A** per-tile best focus (Q15, N1's rule); **B**
   one plane for the whole well (the median of the tiles' best-focus planes); **C** page 0 (what a run with no
   handling locates on). For each: the share of neighbouring pairs whose geometry planes differ and by how many;
   tile `source`s (lattice, overlap, recorded); `steps` by `from` (content, pairs, timepoints, stage); position
   error against the rendered truth (median, largest, in µm and pitches); the sites found and the share correctly
   addressed against the rendered lattice.

**Report (into §4's M12 row).** A table per focus surface: best-focus accuracy; the share of neighbouring pairs on
different planes under A; and the three strategies' position errors, recorded-tile shares, step choices by source,
and site counts.

**Decision rule.** Q15 is confirmed if A's largest position error is no worse than B's by more than 0.1 pitch on
every surface and A falls back to `recorded` or `stage` no more often than B. If A is worse on the steep or curved
surfaces, the result goes to the user as a question on Q15 (for example: one plane per well, or per-tile focus only
within ±1 plane of the well's median), with the numbers; the code is not changed on the measurement's authority.

**Tests.** None (M11's helper tests cover the renderer).

**Wrong implementation.** Using the tiles' true focus planes for strategy A instead of `best_focus_index` (measures
an oracle, not the run); counting differing planes over all tile pairs rather than registered neighbours
(`neighbour_pairs`, 151).

**Break it.** Run strategy A on the flat surface: every pair is on one plane and A must equal B exactly; any
difference is the script's error.

**Run.** The script with `python -I` from the scratchpad. No test command.

**Docs.** §4's M12 row, and a sentence in §8a Q15's consequences column if the user changes the answer.

**Review.** That `best_focus_index` is S1's, not a re-implementation; that the three strategies share every other
setting.

**Files.** `_Docs/Markdowns/Z_STACK_TRACKER.md` (the M12 row only).

### 10.15 Names the specifications use that §10.1 does not rule

These are adopted as written unless §10.1 is amended to say otherwise; a worker uses them exactly. Where two sections proposed different names for one thing, §10.16 says which is used.

#### Sections H and S, and M1, M3, M5

- `pipeline.io.colour_or_stack(arr, axes=None) -> tuple[str, np.ndarray]` (H1), moved by S1 to
  `pipeline.zstack.colour_or_stack` and re-imported by `pipeline.io`. §10.1 describes the behaviour ("tell
  colour from stack by metadata first and shape second") without a name.
- `pipeline.io.first_2d_plane(arr, *, axes=None)` — a new keyword on an existing function (H1).
- `pipeline.zstack.open_stack(source)` (S1): the context manager that `page_count`, `read_plane` and the streamed
  `reduce_stack` share; `reduce_stack`'s `stack` argument accepts it.
- `pipeline.zstack.MEMBER_COMPRESSION` (S1): the writer's TIFF compression, its value set by M1.
- `pipeline.run_report.begin_page0_reads()` and `note_page0_read(member_name, pages)` (H2), and the per-well
  record keys `page0_members` and `page0_pages`.
- `util.schema_infer._Z_RE`, `_is_z_plane`, `InferredSchema.z_slot` and `InferredSchema.z_tokens` (H3). §10.1's
  S2 list names `_Z_RE` only.
- `pipeline.cellpose._deliberate_batch()`, `_BATCHING`, `_install_chatter()`, and the split of `EXPECTED` into
  `BATCH_ONLY` and `ALWAYS` (H5).
- `services.remote_staging._member_matches(member, keep_tokens, *, channel_idx, sep)` — new keywords (H6).
- `pipeline.tracking._read_raw_plane(archive, member, shape)` (H7).
- `tests/test_one_image_reader.py::test_every_image_read_goes_through_zstack` and
  `::test_the_allowed_roster_is_live` (H7; §10.1 names only the file and `ALLOWED`).
- `PipelineSchema.z_idx` and the `pipeline_info.json` key `z_index` (S2), written only when the schema names `z`.
- The picker label `"Z plane"` (S2).
- `pipeline.input_layout.planes_as_members(names, schema, sep)`, the sentence constant it shares with the
  planner and staging, `refuse_non_zip_input(..., *, schema=None, sep="_")`, and
  `services.input_resolution_service.PLANES_AS_FILES` (S3).
- `TileSource.z_step_um` and `TileSource.z_planes`; `CziLayout.z_step_um` and `_PlateMetadata.z_step_um`; the
  third return value of `nd2_read.read_stage_calibration` (S4).
- `pipeline.capacity.sample_image_planes`, `_largest_member`, and the `planes` / `keeps_planes` / `z_handling`
  keywords on the estimators and the preflight (S5).
- Test files: `test_zstack_decode_rule.py`, `test_zstack_page0_record.py`, `test_zstack_schema_guess.py`,
  `test_zstack_auto_threshold_planes.py`, `test_zstack_cellpose_warning.py`, `test_zstack_remote_channel_slot.py`,
  `test_zstack_readers_read_one_plane.py`, `test_one_image_reader.py` (§10.1's name), `test_zstack_reader.py`,
  `test_zstack_schema_field.py`, `test_zstack_stacked_planes_refused.py`, `test_zstack_acquisition_record.py`,
  `test_zstack_capacity.py`.

#### Section I

Each is a proposal; the orchestrator rules it once, and every row above uses it as written.

- `ConversionParams.z_import: str | None` (all three converters), values `"kept"`, `"max_projection"`, `None` —
  the import choice, using §10.1's acquisition-record value set; `None` means "the source has one plane or no one was
  asked", which is what lets an old marker keep resuming (I1).
- `ConversionParams.z_plane_stride: int = 1` and `ConversionParams.z_plane_indices: tuple[int, ...] = ()` — the plane
  stride and pick, named after the timepoint pair (`timepoint_stride`, `timepoint_subset`) but with §10.1's `_indices`
  suffix because they hold 0-based indices (I10b).
- `RawFields.z_import`, `z_plane_stride`, `z_plane_indices`, `z_planes_ticked` — the typed form, mirroring
  `timepoint_stride` / `timepoint_subset` / `timepoints_ticked` (I6, I10b).
- `convert_marker.OMITTED_AT: dict[str, tuple]` replacing `OMITTED_WHEN_EMPTY` — the values a signature key is left
  out at, because a marker written before the key existed meant exactly that (I1, I10b).
- `explode_common.resolve_z_import(z_import, size_z)` and `explode_common.Z_IMPORT_CHOICES` (I1).
- `explode_common.encode_stack(stack, *, z_step_um=None, plane_indices=None)` — the stack sibling of `encode_tiff`,
  byte-identical to it for one plane (I1).
- `ExplodeResult.z_planes`, `ExplodeResult.z_planes_by_channel`, `ExplodeResult.z_short` (I1, I3).
- `explode_common.plane_plan(depth, stride, subset)` and `explode_common.kept_planes_note(...)` — the plane
  siblings of `timepoint_plan` and `kept_timepoints_note` (I10b).
- `util.acquisition_record.effective_z_step(acquired_um, kept) -> (float | None, str | None)` (I10b, I11a).
- Acquisition-record per-timepoint keys beyond S4's: `z_import`, `z_plane_indices_kept` (the tracker names it),
  `z_step_reason`, `z_step_acquired_um`, `z_planes_by_channel`. Meanings: `z_planes` is the acquired depth (deepest
  channel), `z_step_um` the spacing between adjacent **stored** planes, `z_step_acquired_um` the source's own (I5).
- `util.acquisition_record.dataset_z(record) -> dict` — the one reader of the record's Z for every consumer (I5).
- `util.acquisition_record.filter_record_to_planes(record, kept)` (I11a), `z_record_differences(first, second)` and
  `_Z_RECORD_KEYS` (I12b).
- `convert_marker.z_import_of(dest)` (I5).
- `pipeline.zstack.write_stack(..., plane_indices=None)` and `pipeline.zstack.read_plane_indices(source)` — a stack
  records the original indices of the planes it holds, which makes a cut idempotent and lets Validate and Subset read
  depth without renumbering (I3, I7, I10b, I11a). S1 owns the module; if its specification adds these under other
  names, section I follows them.
- Reader methods: `Nd2Reader.read_stack`, `CziReader.read_stack`, `CziReader.z_indices`, OME `_series_page`,
  `_series_stack`, `_series_plane` (I2–I4); `CziLayout.z_planes_by_channel`, `CziLayout.short_stacks` (I3).
- `datasets/core/timepoint_picker.TokenPicker` (the extracted base) and `datasets/core/z_plane_picker.ZPlanePicker`
  (new module), object name `"ZPlanePicker"` (I10a).
- Form state and control ids: `PackedFormState.z_import`, `z_offered`, `z_stride`; specs `packed_z_import`,
  `packed_z_stride`; OME `ome.z_import`, `ome.z_offered`, `ome.z_stride`, specs `ome_z_import`, `ome_z_stride`
  (I6, I10a).
- `SubsetFilter.plane_indices: frozenset[int] | None` and `SubsetFilter.cuts_planes` — the tracker's text says
  `SubsetFilter.planes`; the suffix rule asks for `_indices` (I11a). The in-place marker's optional key and the job
  spec's key are both `plane_indices`.
- `copy_container_members(..., rewrite=None)` — a per-member byte transform, which skips the whole-archive copy (I11a).
- Subset view API: `available_plane_indices`, `selected_plane_indices`, `all_planes_selected`,
  `set_selected_plane_indices`; hint constants `_Z_PICK_SOURCE`, `_Z_UNKNOWN`, `_ONLY_THESE_PLANES` (I11c).
- `subset_compute.analysed_plane_refusal(info)` (I11b).
- `datasets/core/dataset_paths.z_measurement(info)`, `z_measurement_phrase(key)`, `z_summary(ds, info)` (I8, I12a).
- Concatenate: `z_warnings(...)`, `GapPreview.z_lines`, `MergePlan.z_warnings`; Merge Plates:
  `PlateMergePlan.z_warning` (I12a, I12b).
- Zip Loose: `import_loose_compute.stack_groups(paths, schema, sep)`, `ImportPreview.z_planes`, `short_stacks`,
  `multipage_files`, `schema_without_z`; `archive_falls_short(..., groups=None)` (I7).
- Validate finding codes `short_stack`, `z_record_mismatch`, `z_probe_coverage`, `z_record`; constant
  `SHORT_STACK_DEFLATED_PROBES`; dashboard state `short_stack`; `WellReport.short_stacks` (I8, I13a).
- Renames of existing identifiers to say "images": `planes_per_well` → `images_per_well`, `planes_in` → `images_in`,
  `publishing_total(images_per_well)`, the `progress` signal comment `(images_written, total_images)`, and log
  "images/s" (I10c).

#### Section P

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

#### Section R, N9, G3

| Proposed name | Row(s) | Why |
|---|---|---|
| `review.domain.z_view.ZRead(kind, plane_index=None, planes=None)` | R1, every reader row | `ZView` is what the user chose (`measured` included); the door needs the concrete, hashable read that `measured` resolves to per field (a plane, or a max/mean over the run's `plane_indices`). It is also the decode cache's Z key |
| `review.domain.z_view.resolve(view, *, z_block, field_record, phase, well) -> ZRead \| None` | R1 | The one place a `z` block, a field record and a phase flag become a plane; `None` when a best-focus field has no record, so no caller falls back to page 0 silently |
| `ImageRepository.array(ref, *, greyscale=False, z=None, cache=True)` and `ImageRepository.page_count(ref)` | R1, R5, R11 | The facade's Z argument; `cache=False` for the nanowell tile stores; a page count that decodes no pixels |
| `frame_load.load_frame_array(..., z_view=ZView.MEASURED)` | R1, R6, R7, R9, R10 | The keyword every frame reader passes |
| `dataset_dims.plane_options(ctx)`, `dataset_dims.dataset_has_stacks(ctx)` | R1, R5, R6, R16 | The plane list for Image Table and the bar, and the flag that hides every Z surface on a 2-D dataset |
| `widgets/step_scrubber.py::StepScrubber` | R3 | The app-free chevrons + readout + slider §6.5 asks to extract; shared by Tracking's frame bar and the Z bar |
| `review/core/z_bar_view.py::ZBar` (+ `update_chip`) | R3, R4, R5, R8, R9, N9 | The app-level Z bar: Show, the scrubber, keys, Shift+wheel, throttle, reasons, phone apply |
| `ImageViewState.set_z_view` / `add_z_view_listener` | R2 | How the three viewers hear a change without a bus signal (see the R2 contradiction) |
| `review.domain.z_view.chip_text`, `label_token`, `is_look_only`, `ragged_text`, `tiles_note`, `pipeline_info_z_rows`, `nanowell_z_sentence`, `nanowell_chip_text`, `mixed_wells`, `mixed_sentence`, `is_measured_plane` | R3–R16 | Every on-screen Z string built in one Qt-free module so §6.3's wording is held in one place and tested as text |
| `review/core/z_note.py::measured_on_line(ctx)`, `mixed_line(ctx, wells)` | R13, R15 | The plot statement, read from ctx |
| `ReviewImageState.stage_before_look` | R4 | Restores the user's Stage when Show returns to `As measured` (session-only) |
| Image Table `fixed_vals["plane"]` with tokens `"measured"`, `"max"`, `"mean"`, `"plane:<index>"`; `state.FIXED_ONLY_DIMS = ("plane",)`; `state.ROOT_LABEL` | R6 | A pinned plane saved with the table's layout, as an index (§10.1's rule for JSON) rather than a label |
| `NanowellState.z_view` | N9, G3 | The Nanowells page's own view (§6.11 point 2: the page holds its own timepoint, and so its own plane) |
| Grid-block tile key `geometry_plane_index` | R11, N9, G3 | N1 records each tile's best-focus phase plane (§8a Q15); its key is N1's to rule, and Review needs the spelling. Section N's specification should rule it; this is the proposal |
| `pipeline.zstack.ZSpec.from_block(z_block) -> ZSpec \| None` | R10 | The reading twin of P3's `z_block_for_run`, for re-measure (and usable by K0's `z_spec_from_record` if the two agree) |
| `tests/test_zstack_decode_door.py`, `test_zstack_view_state.py`, `test_zstack_bar.py`, `test_zstack_bar_phone.py`, `test_zstack_segmentation.py`, `test_zstack_image_table.py`, `test_zstack_cell_tiles.py`, `test_zstack_playground_bar.py`, `test_zstack_smfish.py`, `test_zstack_tracking.py`, `test_zstack_nanowell_reads.py`, `test_zstack_nanowell_bar.py`, `test_zstack_pipeline_info.py`, `test_zstack_plot_note.py`, `test_zstack_mixed_wells.py`, `test_zstack_unmeasured.py`, `test_zstack_page_dataset.py` | all | §10.1's `tests/test_zstack_*.py` rule; none clashes with section P's names (P7 owns `test_zstack_playground.py`, so R8 takes `_playground_bar`) |
| Strings not in §6.3: `As measured · plane 6 of 11` (a `plane` run); `max of planes 3–9 of 11` (a measured max over a subset); `Switch Show to As measured to use the binary mask.` / `… to set the threshold.` / `… to count spots.`; `Tiles show the measured image (…)`; `A loose file has no run; it opens as its max projection.`; `Max of 11 planes · loose file, not measured`; `Located on phase, best-focus plane · showing GFP as measured (max of 11 planes)`; `Wells measured two ways.`; `; 12 wells on plane 1 (earlier version)`; `3 of the 8 wells shown were measured on plane 1 by an earlier version.`; `Plane 1 of 11 · not measured`; ` (not measured)`; the R8 question's two sentences | R4–R16 | Each extends a §6.3 pattern to a case §6.3 does not list; the reviewer of each row checks them as a set |
| Slider greyed under `Max projection` / `Mean projection` | R3 | §6.5 says only that `As measured` greys it |

#### Section V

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

#### Section K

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

#### Sections N and G, and M11, M12

| Proposed name | Row(s) | Why |
|---|---|---|
| Grid-block keys `geometry_image` (values `"page0"`, `"phase_best_focus"`), per-tile `geometry_plane_index` and `geometry_plane_edge`; constants `GEOMETRY_IMAGE_KEY`, `GEOMETRY_PAGE0`, `GEOMETRY_PHASE_BEST_FOCUS`, `GEOMETRY_PLANE_KEY`, `GEOMETRY_EDGE_KEY` in `pipeline/nanowell_tiles.py` | N1, N6, R11, N9, G3 | The rule and each tile's plane, in the grid JSON and `located.npz`; rules section R's proposed `geometry_plane_index`. Written only when a handling is set, so a 2-D run's record is unchanged and an absent key means page 0 |
| `nanowell_tiles.geometry_rule(z_spec)`, `geometry_spec(z_spec)`, `tile_read_key(...)`, `TileReads` (`geometry`, `phase`, `channel`, `plane_of`, `stamp`, `geometry_source`, and N5's `volume_stack`), `GeometrySource(load, stamp)`, `geometry_frame`, `measure_phase_frame` | N1, N2, N5, N6 | One place that decides which plane each read takes, shared by the run, *Test detection…* and the Playground |
| `run_well(..., geometry=None)` | N1 | Locating reads the geometry image while measuring reads the measurement image, without changing any existing caller |
| `refuse_unfitting_folder(..., *, geometry_image=GEOMETRY_PAGE0)` and its sentence `"{well} at {tp}: the folder's wells were located on {theirs}, this run locates them on {ours}"` | N1 | The reuse refusal names both rules |
| `WellTiles.tiles(member, reads)`, `_kept_bytes`, and the summary's `"(each a reduction of 11 planes)"` | N2 | One decode serving several reads; an estimate of what the cache keeps |
| `nanowell_run.STACK_DECODE_COPIES`, `FOCUS_WORK_BYTES_PER_PX`, `_stack_read_bytes` | N2 | Thread limits that count the transient whole-stack decode; values set by a `tracemalloc` measurement |
| Preflight sentence `"Each tile is a stack of 11 planes: every tile is read whole to take its sharpest phase plane, so a well reads about 11× the data of a 2-D run."` | N2 | Not in §6.13 |
| `PreviewResult.geometry_planes`, `.geometry_image`; the note `"Located on each tile's sharpest phase plane (planes 2 to 4 of 11)"` (`"; cells counted on plane 6"` under One plane); the job key `"z"` | N6 | *Test detection…* says which planes it used, as the run records them |
| Playground caption `"located on each tile's sharpest phase plane, as a Z-stack run locates them"` | N6 | The Playground's default for a stack archive with no run |
| `tile_register._require_2d(tile_id, image)` and its message; `_require_2d_or_volume` for `fused_crop` (G2) | G1, G2 | One loud refusal for every registration entry point |
| `nanowell_measure.cellpose_volume_segmenter(diameter_px, scale, **options)` with `is_volume = True`; `area_estimate(..., plane=None)`; `nanowell_outlines.encode_footprint_outlines(footprints, cell_labels, px, origin)`; `_tile_contents_volume` | N5 | The 3-D counterparts of the 2-D measurement functions |
| Interim note `"fused sites are not yet measured in a Whole volume run"` (N5 before G2) and the branch-B refusal `"Whole volume is not offered in nanowell mode: 3-D Cellpose did not find label-free cells reliably in nanowell crops."` | N5 | Not in §6.13; the second depends on M10 |
| `nanowell_parallel.VOLUME_SECONDS_PER_CROP_PLANE`, `VOLUME_GPU_BYTES_PER_CROP_VOXEL`, `nanowell_volume_cost(record, opts, *, planes) -> NanowellVolumeCost(seconds, gpu_bytes, host_bytes)` and the preflight sentence of N7 | N7 | Set from M8's record; one cost function for the form and the run |
| Metric key `"volume"` ("Cell volume (mean per cell)"), `volume_fc`, `distribution_compute.available_metrics(data)`, `NanowellData.is_volume`, `collect` column `cell_volume`; labels `"Cell fluorescence (mean per cell, over its volume)"`, `"Nanowell fluorescence (total over the volume)"`, `"Confluence (on the locating plane)"`, `"Cell volume (mean per cell, µm³)"`; crop caption `"outlines are each cell's footprint over its planes"` | N10 | The page's volume metric, offered only on a volume dataset, and labels that say which plane or volume each measure comes from |
| `tests/_nanowell_stack.py` (`stack_tiles`, `focus_plane_of`, `write_stack_archive`, `paint_cell_3d`) | M11, N1, N12, G4 | One stack renderer for every rendered-stack test |
| Test files `tests/test_zstack_nanowell_geometry.py` (e2e), `test_zstack_nanowell_reuse_rule.py`, `test_zstack_nanowell_tiles.py`, `test_zstack_nanowell_threads.py`, `test_zstack_nanowell_preflight.py`, `test_zstack_nanowell_preview.py` (e2e), `test_zstack_nanowell_preview_job.py`, `test_zstack_nanowell_volume.py`, `test_zstack_nanowell_card.py`, `test_zstack_nanowell_volume_page.py`, `test_zstack_nanowell_volume_run.py` (e2e) | all | §10.1's naming rule, with each file's roster stated |

#### Sections E, T, D and W1

- `pipeline/tiff_codecs.py` with `MissingCodecError(ValueError)`, `missing_codec(exc)`, `codec_error(exc, name)` (E0):
  stdlib-only, joins the remote manifest; S1's `read_stack`/`read_plane` and `pipeline/io.py:154` must route decode
  failures through it, and R1's door should surface it on the frame instead of "(no image)".
- `scripts/fetch_public_data.py` with `PublicDataset`, `DATASETS`, `cache_dir()`, `fetch()`, `PublicDataUnavailable`,
  `PublicDataCorrupt` (E1); `tests/_public_data.py` with `require()` and `extract()`.
- Environment variables `ALLWELL_PUBLIC_DATA_DIR` (default `~/.cache/allwell-zstack-data`, the same path M5 uses) and
  `ALLWELL_PUBLIC_DATA_REQUIRED` (CI sets it, turning skip into failure).
- The lane: roster `PUBLIC_DATA_FILES` in `tests/_lanes.py`, marker `public_data`, flag `scripts/test.sh
  --public-data`, gate `public-data` in `scripts/lane_needed.py`, CI job `public-data` with a cache keyed on
  `hashFiles('scripts/fetch_public_data.py')`; `tests/test_the_fast_lane_stays_fast.py`'s hand-enumerated lane
  checks gain the fifth lane.
- `tests/_ctc_score.py` with `detection_matches`, `link_scores`, `seg_score` (E6).
- `tests/_zstack_oracle.py` with `run_plate`, `csv_text`, `label_members` (T4).
- Fixtures `tests/fixtures/zstack_stacks.py` (`StackFile` and the builders), `tests/fixtures/zstack_plate.py`
  (`render_plate`, `PlateAnswers`), `tests/fixtures/legacy_projected_dataset/` (T1, T6).
- The page dataset `"cho"` and builder `cho_plate` in `tests/_page_datasets.py` (E5), beside R14's `stacks`.
- Test files: `test_zstack_codecs`, `test_zstack_public_fetch`, `test_zstack_public_data`, `test_zstack_public_cho`,
  `test_zstack_public_ome`, `test_zstack_public_tracking`, `test_zstack_public_volume`, `test_zstack_ctc_score`,
  `test_zstack_fixtures`, `test_zstack_frame_reads_name_a_view`, `test_zstack_oracle`, `test_zstack_known_answers`,
  `test_zstack_tests_are_placed`.
- T3's rosters `DOORS`, `SHARED_VIEW_SITES`, `ALLOWED`, `_NOT_A_FEATURE`.
- An ARCHITECTURE.md subsection under §10 for the public datasets and their lane (proposed §10.9, "The public
  datasets"; renumber if §10.9 is taken when it lands).

### 10.16 Where the specifications found the tracker wrong against the code

Each list is the writer's, reconciled by the orchestrator where noted in §10.17.

#### Sections H and S, and M1, M3, M5

| Row | What the tracker says | What the code shows |
|---|---|---|
| (all writers) | §10.1: `write_stack` writes a `ZYX` TIF "with `axes='ZYX'` in its metadata" | tifffile 2023.9.26 writes a `(3, H, W)` or `(4, H, W)` array as one planar-RGB page even with `metadata={'axes': 'ZYX'}`; only `photometric='minisblack'` writes planes. The metadata alone produces exactly the undecidable file §6.3's refusal is for. S1 and every fixture must pass `photometric='minisblack'` |
| (pre-existing) | §3.2 a lists `first_2d_plane` as reading page 0 | A planar-RGB page (`(3, H, W)` decoded) is moved to colour and, when its channels differ, refused; but a planar page whose signal is in one channel is measured at its red plane only (a green square measured max 0.0). H1's rule keeps colour refused; the red-plane case is pre-existing and not in any row |
| H2 | Depends on nothing; files `pipeline/io.py`, `process_microscopy.py`, `review/domain/viewer_state.py` | Needs H1's stack/colour decision (counting pages by today's shape rule counts a planar RGB page as 3 planes). Showing the record in Home ▸ Pipeline Info needs `review/features/home/pipeline_info/tab_view.py`, and `pipeline/run_report.py` is where per-well records are written; neither is in the list. A nanowell run reads through `nanowell_task._read_tif` and is not recorded until H7 |
| H4 | "`auto_threshold` stops slicing the last axis of a 3-D array" (§3.2 g, ≈309–312) | Half done already: the input frames go through `first_2d_plane` (298–303). Labels and tophat are still sliced (309–312), and the defect is latent today because the pipeline writes 2-D outputs. The shape mismatch it causes is silent (`sample_cell_and_bg` returns `[], []` at line 91 without counting). `review/data/auto_threshold.py:88` has the same slice and is not in the row's file list |
| H6 | §3.2 i: the substring rule "while its docstring claims to mirror the pipeline" | Confirmed. `util.schema.is_nuclear_filename` (88) is the pipeline's slot-equality predicate and already falls back to the substring rule with no schema, so the fix is to call it |
| H7 | Depends on H1; every reader "goes through one function" | The one function §10.1 names is `pipeline.zstack.read_plane`, which S1 creates: H7 depends on S1 too. §3.2 k's list omits `review/features/tracking/_smfish_overlay.py:119`, `review/data/effective_mask.py:145`, and the `from tifffile import imread` bindings in `pipeline/io.py:41` and `pipeline/auto_threshold.py:28` that a grep for `tifffile.imread` cannot see |
| H7 / T2 | T2: "A guard: input and output image members are read through one function (H7's roster, with a liveness test)" | H7's specification already writes that guard and its liveness test (`tests/test_one_image_reader.py`, as §10.1 places it under H7, T2). T2 is the same work; it should be closed by H7 or redefined (for instance as the T1 fixtures run through the guard's allowed sites) |
| S1 | §10.1: `best_focus_index` uses "the measure `pipeline/field_quality.py` already uses for edge focus" | `field_quality.edge_focus` (160) needs a nucleus mask and best focus is chosen before segmentation. The spec rules the normalised Tenengrad, which the module docstring (40–80) tables as gain- and pedestal-invariant and rejects only *between fields* (cell count, nucleus size) — confounds that do not exist between planes of one field. For the orchestrator to confirm |
| S1 | "plane count without decoding; read one plane" from a zip member | `ZipMemberReader.open` reads the whole member into memory (110–112), and Python 3.11's `ZipExtFile.seek` rewinds and reads forward, so neither is free through today's archive access; M1 measures what it costs |
| S2 | Files include `domain/text_columns.py` (`TEXT_COLUMNS`) and "`parse_filename`'s defaults" | A `z` text column contradicts L2a (the plane column is the numeric `z_plane`, "outside `TEXT_COLUMNS`"), and a `z` key in `parse_filename`'s result adds a column to every per-cell CSV whose schema names `z` (with a default, to every CSV), breaking T4's byte-for-byte oracle. The spec skips `z` in `parse_filename` and leaves `TEXT_COLUMNS` alone. `pipeline/cli_args.py` (the help text) is missing from the row's files; `POSITIONS = 5` in the picker means a sixth slot is typed, not picked |
| S3 | Refuses "an archive holding several members for one (channel, field, timepoint)"; remedy is Zip Loose Folder; depends on S2 | Refusing every such collision would stop plates that run today with a differing `ignore` slot (first-wins is today's behaviour, §3.2 f); the spec refuses only collisions that differ in a `z` slot or a Z-looking slot. Zip Loose Folder cannot stack planes until I7, so the remedy the message names does not work until then: I7 should land with or before S3. The row's file list misses `analyze/domain/input.py`, `analyze/run_spec.py` and `services/remote_staging.py`, which must refuse identically |
| S4 | Files: `util/acquisition_record.py`, `converter_record.py`, the three readers, `scan_cache.py` | The CZI record is assembled in `pipeline/czi_acquisition.py::_assemble`, not `build_record`; ND2's `TileSource` is built in `pipeline/nd2_explode.py:402`; and bumping `PARSER_VERSION` requires updating the pinned digest in `tests/test_the_scan_is_remembered_on_disk.py:546`. All three are missing from the row |
| S5 | Files: `pipeline/capacity.py`, `process_microscopy.py` | No `process_microscopy.py` change is needed (the handling is not passed to the preflight until P1). The group count is already unchanged by stacks-as-members; it is pinned, not changed |
| H2, S3, (P-rows) | — | `process_microscopy.py` is 3004 lines against `PROCESS_MICROSCOPY_BUDGET = 3005`. H2 spends the last line; S3 is specified to change an existing line only. Every later row touching the file must extract first, never raise the budget |
| M5 | "the public samples of E4" | E4 and M5 open the same files with the same readers; they are one download and should be one run. `Fluo-N3DH-CHO` is LZW-compressed and unreadable here without imagecodecs (E0), but its metadata (none) is readable, which is all M5 needs from it |

#### Section I

- **I1, "reports progress per plane".** §6.11 and §6.13 (`1,240 of 5,280 images`) make the unit an image, one member,
  a stack counting once; ND2 and CZI already show "{done} of {total} image(s)" (`nd2_import/view.py:491`), OME a
  percentage (`ome_import/view.py:760`). Only internal names, docstrings and the "planes/s" logs say plane. This
  section follows §6 and renames the internals (I10c).
- **I1, "omitted when empty, so older markers still match".** "Empty" is not the right test for the Z choice, which
  is never empty: an old marker means "projected", so the key must be omitted at `"max_projection"` (and at `None`),
  not at the new default `"kept"`. Omitting it at the default would resume a projected run as a kept one.
- **I2, I3, I4 file lists omit each tool's `apply.py`**, which is where params reach the explode function and the
  markers; the resolved Z choice must be written there.
- **I3, "`missing_images` is redefined for kept stacks".** The code's definition (an image with no plane at all,
  `czi_read.py:1494–1496`) stays right when kept. What kept stacks add is a different shortfall, a short stack, which
  this section counts separately (`CziLayout.short_stacks`, `ExplodeResult.z_short`). And "`size_z` joins the
  multi-file agreement check" holds only for a kept conversion; the comment at `czi_set.py:501–507` is right for a
  projected one.
- **I4, "Z depth is checked per position".** Read as "refused when it differs", it would refuse sound files
  (per-position autofocus), which `_ragged_positions`' docstring (`ome_explode.py:241`) already argues against. This
  section records and states differing depth and refuses only a pick naming a plane a position lacks.
- **I5's file list omits `pipeline/czi_acquisition.py`**, the CZI converter's own record builder (`_assemble`, line
  317), which does not go through `converter_record.build_record`.
- **I6's file list includes `services/job_recipes.py`**, which needs no change for `z_import` (a recipe keeps
  whatever `DROPPED` does not list); the queue keeps it through `asdict`. Only I10d edits that file.
- **I8, "refuse … with different Z handling (`COMPAT_KEYS`)".** Adding the `z` block to `COMPAT_KEYS` would also
  refuse two plates measured the same way over different ranges, which §6.13's Concatenate warnings and §8a Q29's
  spirit say to join. The comparison is a derived measurement key; range and depth differences warn (I12a, I12b).
- **I8 overlaps I13a on "Validate reports ragged depth".** This section splits it: I8 states the record (no disk
  read), I13a measures the disk.
- **I10a depends on I10b as well as I6**: its picker and stride box bind `RawFields` fields I10b adds.
- **I11a names the field `SubsetFilter.planes`**; §10.1's suffix rule asks for `plane_indices`.
- **I11b's file list includes `datasets/subset/apply.py` and `datasets/core/inclusion_carry.py`**; the refusal is at
  plan time and neither file changes.
- **I11c's file list includes `datasets/job_queue/projection.py`**; a queued job's output depth is not knowable
  before it runs, so the page says so rather than projecting a guess, and the file is not edited.
- **I12a's file list omits `datasets/concatenate/view.py`**, where the per-source Z line is shown, and
  `datasets/core/dataset_paths.py`, where `z_summary` must live so Merge Plates can use it without importing
  Concatenate.
- **I12b: "differing plane count warns" is impossible without changing `merge_plate_records`**, which refuses any
  differing per-timepoint key (`util/acquisition_record.py:375`) with advice to use Concatenate. Once I5 adds the Z
  keys, two plates of different depth would be refused with the wrong advice; I12b must exempt those keys.
- **I13a and §6.13: the Validate string `A03 FOV 2, 4 h: 9 of 11 Z-planes` has no channel**, while the row asks for a
  finding per channel and channels routinely differ in depth. This section writes `A03 FOV 2, 4 h, GFP: 9 of 11
  Z-planes`.
- **I7 and M1: Zip Loose writes deflated archives** (`atomic_zip` default, `import_loose/apply.py:176`) where the
  converters write `ZIP_STORED`. Stack members here are specified `ZIP_STORED` pending M1; a deflated stack would make
  I13a's depth probe and any per-plane read decompress the whole member.
- **A plate projected by a converter before this work cannot be told from a 2-D plate.** Neither its record nor its
  done marker says it was projected, so I8's measurement key and Concatenate's per-source line read it as "one plane
  per image". This is not fixable after the fact and is stated, not hidden, in the README's converter section.

#### Section P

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

#### Section R, N9, G3

| Row | What the tracker says | What the code (or another decision) shows |
|---|---|---|
| R1 | Depends on S1, H1, M1; files include `memory_budget.py` | It also edits H7's roster (`tests/test_one_image_reader.py::ALLOWED`, removing `zip_members.py::open_imgref_as_array`) and reads P3's keys, so H7 and P3 must land first. M1 is unmeasured; R1 caches reduced frames under the existing pixel share and needs a stack-bytes cache (and a `memory_budget.py` change) only if M1 shows a single plane of a deflated member costs as much as the whole stack. Today's door, given a 3-page member, greyscales it to the **mean** of the three pages (it reads `(3, H, W)` as colour, `zip_members.py:357–361`), not page 0 — §3.2's account is H1's to fix |
| R2 | The view is "announced on `plot_options_changed`" (§6.1) | That signal marks every plot dirty (`redraw_coordinator.py:41–48`) — the cost §6.11 point 1 names ("every `,` or `.` press re-aggregates every visible plot") — and no plot reads the view in stage 1. The spec uses listeners on the state slice instead; the bus is also at its five-signal cap |
| R3 | No dependencies; files include `ui/phone_shell.py` | `ZBar` needs R1/R2 (StepScrubber and the Tracking rebuild do not). `ui/phone_shell.py` should not change: the bar declares itself through `widgets/form_registry` (`test_phone_mode_stays_in_views.py`). §6.7's "only Show goes into the Controls sheet" has no band API for a phone-only item (`widgets/control_band.ControlBand`); the implementer reports rather than invents |
| R4 | Files include `review/features/export/` and `review/features/batch_export/` | Neither renders an image; the `Z:` token lives in the one identity label, `image_table/image_compose.py:1537 cell_identity_label`, which the Image Table's PNG and pptx exports already use (`image_table/export.py:297, 316`). §6.14's *Whole volume* variant is stage 2 and not built |
| R5 | "The Z bar in the tool row" | The tool row is an `OverflowRow` that moves what does not fit into a `⋯` menu; a stretching slider inside it contradicts §6.5's one stretching row and §6.7's full-width phone row. The spec puts the bar on its own row directly under the image, above the tool row. §6.5 left the plain wheel to the implementer: it zooms today (`panel_view.py:427–433`) and stays zoom |
| R6 | Depends on R2, R3; the plane is "saved with the table's own layout" | The Image Table holds its own plane and has no bar, so it needs neither R2 nor R3, but needs R4 (the token). Saving the pinned plane follows the row and the existing `fixed_vals` persistence (`view_state_io.py:177–179, 262`) but sits against §9's "a saved display plane" (later work) and §6.1's session-only view; the spec reads §9/§6.1 as about the shared viewers' view |
| R7 | Saved Cells thumbnails; depends on R2 | `review/features/saved_cells/` decodes no image and has no thumbnails. The Cell Browser does not use `cell_crop` (`cell_browser/worker.py:24 compose_cell_rgb` reads frames itself). No tile reads the shared view, so R2 is not needed. The volume centre plane (§6.14) is stage 2 |
| R8 | Depends on R2, R3, P7 | Whether the Playground's live correction and live segmentation apply to an unmeasured plane is a user decision (CLAUDE.md §7.11): its *Correct up to* recomputes from raw, so §6.4 rule 4's reason (saved corrected images exist only as measured) does not decide it |
| R9 | Files include `review/data/smfish_frames.py` | It indexes members and counts on arrays it is handed; no change. smFISH's LoG output exists only as measured, so other views show the raw input plane with counting disabled. The Tracking overlay needs only H7 |
| R10 | Depends on R2, P2 | Tracking reads no shared view; R4 (the chip text) and P3 (the `z` block, focus planes) are needed. K0 owns the Motile bundle reader (`bundle_compute.py:327`). Re-measure (`_remeasure_reads.py:98, 101`) silently reads page 0 of a stack after H7, a §7 substitution this row fixes |
| R11 | "The Z handling in each view's Details" | Details exists on two Nanowells views only (Distribution, Rare responders; `details_view.py:59–70`); the image views state what they draw in a status sentence (`controller.py:1466–1470`). The spec uses both. The phase reads need N1's per-tile geometry plane, which no ruled name records |
| R11 / N9 / G3 | Three rows over the same readers | They edit the same files (`image_compute.py`, `full_montage_compute.py`, `table_frame_compute.py`, `controller.py`). The spec splits them as: R11 the readers through the door at `MEASURED`; N9 the page's own view, bar and chip; G3 the crops and the Image Table montage frame at the chosen plane. N9 and G3 should be one worker |
| N9 | "Its plane control is deferred with N8" | §8a Q38 makes "the Z bar on the Nanowells page" stage 1. Read together: N8's deferred `Plane` is the data plane of per-plane results; Q38's is the display bar. The spec builds the display bar. N9's listed `controls.py` and `observation_compute.py` need no change |
| G3 | Files include `overlay_compute.py` | The overlay reads positions only; no change |
| R12 | Triage | P8 adds the `KIND_FOCUS_EDGE` triage row with the §6.3 Problem text; nothing is left for R12 in Triage, and R12 must follow P8 because both would edit `triage/collect.py`. `Z planes: not recorded` (never 1) depends on P3 not writing a `z` block for a 2-D input |
| R13 | "Every plot's Details"; files `review/core/`, `review/features/registry.py` | No plot has a Details surface; the only per-figure statement is the on-canvas footer (`observation_band.stamp_cells_footer`), which §6.4 rule 7 rules out. The spec puts the line on the Plotting band's Data page (built once for every leaf, so derived from the registry by construction) and in the saved-plot note; `registry.py` needs no edit. The orchestrator should confirm the placement |
| R14 | Depends on R5–R9 | Seven more every-page cases (one dataset × seven screens), about +12 minutes on a 50-minute test; CLAUDE.md §2's figure must be re-measured |
| R15 | A notice in an `attention` tone | The Home ladder's tones are `danger`/`warn`/`accent`/`ok` (`home/collect.py:971–1050`); the implementer maps "attention" to an existing tone. No Home action selects wells today; `show_wells` is new |
| R16 | Plane lists "offer original plane numbers" | They do by construction when numbered from the file; what is missing is a measured/unmeasured mark, and, for a cut dataset (I11), the source's numbers from `z_plane_indices_kept`, which only the acquisition record holds |

#### Section V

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

#### Section K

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

#### Sections N and G, and M11, M12

| Row | What the tracker says | What the code shows |
|---|---|---|
| G1 (and §3.6.2) | `register_tiles`, `build_montage`, `correlate_overlap` and `_AperiodicTiles` "return `None` or `ok=False` rather than raising" | Measured on `(3, 64, 64)` tiles: `correlate_overlap` returns `ok=False` and `_AperiodicTiles.get` returns `None` as stated, but `register_tiles` silently places every tile `recorded` **with no warning**, and `build_montage` **raises** numpy's `cannot reshape array of size 12288 into shape (3,1,64,1)`, naming neither tile nor cause |
| G1 | Edits `pipeline/nanowell_located.py` | Nothing in G1 belongs there; the refusal of a located result made under another geometry rule is N1's (`refuse_unfitting_folder`'s new keyword) |
| N1 | Depends on S1, P1, P2 | Also needs **H7**, which reroutes the two readers N1 changes (`nanowell_tiles.read_native`, `nanowell_task._read_tif`) and owns their `ALLOWED` entries, and edits **P5**'s `_z_validation_error` when P5 is in; P1's `Z_NOT_YET_WITH` is deleted half by N1 and half by K0 |
| N1 / §8a Q15 | Q15 decides the locating image "in the every-plane modes" | N1's row applies it to the 2-D modes too ("this is also where a nanowell run reduces a stack in the 2-D modes"). Under *One plane* this means locating on the best-focus plane and measuring the phase on the named plane, so the rim template and the counts come from different planes. The specification follows the row (one rule for every handling, so reuse can be compared); the orchestrator should confirm it with the user, since Q15 as asked did not cover it |
| N6 | One row, stage 1 (§5), "crops of a chosen plane or of the volume" | The volume crops need N5 (stage 2); the specification splits the row into a stage-1 pull request and a stage-2 part |
| N5 | Lists the site measures of §8a Q17 and nothing about the segmenter's controls | `--nanowell_segment_on rim` (default), `--nanowell_segment_scale`, `--nanowell_segment_scope` and `--nanowell_resize` all mean something different on a volume (the template exists on the locating plane only), and §8/§8a decide none of them; they are the user's to answer before N5 is built (CLAUDE.md §7.11) |
| N10 / §6.14 rule 3 | In a *Whole volume* run a plane view's outlines are solid, the object's slice | A nanowell run stores one outline per cell (`nanowell_outlines`, keyed `(timepoint, fov, nucleus_id)`), no per-plane slice and no label stack; after N5 that outline is the footprint. The Nanowells page can draw only the footprint, dashed, on any view, unless N5 also stores per-plane outlines (a new format) — a question for the user |
| N2 | Constants "scale with the plane count" | The cache's `estimate` (`_phase_bytes`) already counts whole stacks (uncompressed member sizes) while after N1 the cache keeps 2-D reductions, so it **over**-states memory by the plane count; and the kept dtype becomes float32 for every read, doubling a single-plane tile. The fix is to count less, not more, for the cache, and more only for the transient decode |
| N5 / §8a Q17 | "Counts from the 3-D objects" | `count_cells` assigns a cell by its centroid; with 3-D labels the specification uses the voxel-mean XY centroid (a cell counted once), and two cells stacked in Z count as two. Q17 does not say which; the reading here is the literal one |
| N7 | Files `util/settings_digest.py` | `z_handling` and `z_step_um` are already keyed by P1 and V1b; N7 edits the digest only for flags N5's answers add |

#### Sections E, T, D and W1

| Row | Tracker says | Code shows |
|---|---|---|
| E0 | `requirements.txt` lacks `imagecodecs` | It includes it through `-r requirements-remote.txt` (line 168; pinned `imagecodecs==2023.9.18` at `requirements-remote.txt:39`), and `all_well.spec:455/719` bundles it. Only the test stack (`tests/requirements-dev.txt`) lacks it; the session hook's presence check (`.claude/hooks/session-start.sh:68`) will not reinstall a cached venv; `tests/_standin_remote.py:615–618` writes a stub `imagecodecs.py`. A decode failure in Review today shows "(no image)" (`review/data/zip_members.py:318–410` → `frame_load.py:145`) with a warning in the log. |
| §4a | CHO zip contents | The zip also holds `01_ERR_SEG`/`02_ERR_SEG` (92 files each), not listed. |
| E2 | Depends on I7 (and earlier rows) | Also needs S1, H1, S2, P1, P3. |
| E3 | I4's converter is `explode_ome` | The function is `explode_ome_tiff` (`pipeline/ome_explode.py:1318`); E3 also needs I1, I5, T4. |
| E6 | Depends on E2 | Also needs K0 (tracking on a reduced field); blocked in this container (no Trackastra; `--track` choices greedy/greedy_nodiv/ilp, `cli_args.py:659`). |
| E7 | Depends on V-rows | Also needs E6 and V1 (Cellpose 3-D). |
| T2 | A separate guard row | Duplicates H7 (`spec_HS`), which writes the same file, liveness test and bite case. Resolved: T2 is delivered under H7 plus a stage-close roster check. |
| T3 | Depends on R2 | Needs R1 and every reader row (R5–R11, N9, G3), or it fails on unconverted sites. |
| T4 | Depends on I2–I4, P2 | Also P3, I5, T1; the synthetic ND2 frames (8 × 8 default) are too small to segment. |
| T5 | — | `test_a_nanowell_test_file_joins_a_nanowell_roster` (`tests/test_the_fast_lane_stays_fast.py:474`) globs `test_nanowell*.py`, so `test_zstack_nanowell_*.py` escapes it; widening the glob catches 15 existing fast-lane files. |
| T6 | Extend backwards-compat tests | A projected-at-import plate cannot be produced by current code once I2 lands: needs a committed fixture generated from pre-I2 code. |
| §8a Q50 | Normalised Tenengrad divides by mean intensity | `pipeline/field_quality.py:51–62` and `spec_HS` S1 divide by image variance. |
| P5 | Files list | Omits `ui/help_topics.py`; `tests/test_help_topics.py::test_every_analyze_section_has_a_topic` fails on the new card without it. |
| D3 | Delete the tracker | Deleting it deletes §9 and the M-row results; references at `services/zstack_measure.py:4`, `pipeline/zstack_measure.py:3`, `ARCHITECTURE.md:18759` must be rewritten first. |
| (CLAUDE.md) | ARCHITECTURE.md is ~8,700 lines | It is ~28,600 lines. |
