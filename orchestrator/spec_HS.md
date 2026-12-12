# Specifications for sections H and S, and measurements M1, M3, M5

Written against HEAD `3ea9067` on `claude/kind-hypatia-zqnzam`, from `_Docs/Markdowns/Z_STACK_TRACKER.md` §7
and §4. File and line references are to that commit. Every fact marked "checked" was checked with a short
script in the scratchpad against tifffile 2023.9.26 (the pinned version in this container; imagecodecs is not
installed) on Python 3.11. Nothing in the repository was edited and no test suite was run.

Two facts found while checking, which several rows below rest on:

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

Rows that must land first, overall: M1 before S1; H1 before H2, S1 and H7; S1 before H7 and S5; H3 before S2;
S2 before S3; M5 before S4. H4, H5 and H6 have no dependency.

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

### 10.14a Measurements M1, M3, M5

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

## Names this section needs that §10.1 does not rule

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

## Contradictions with §7 or §8 found while reading the code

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
