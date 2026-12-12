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

### 10.14b Measurements M11, M12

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

## Names this section needs that §10.1 does not rule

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

## Contradictions with §7 or §8 found while reading the code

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
