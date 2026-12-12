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

## Names this section needs that §10.1 does not rule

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

## Contradictions with §7 or §8 found while reading the code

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
