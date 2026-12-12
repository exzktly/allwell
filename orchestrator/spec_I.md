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

## Names this section needs that §10.1 does not rule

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

## Contradictions with §7 or §8 found while reading the code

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
