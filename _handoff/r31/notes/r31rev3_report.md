REJECT — R31 at efeabd474 (origin/zstack/r31), reviewed against merge-base d9e9e4048 (zstack/stage3)

Two real defects, both in the round's Q209 work (the one Gaussian field per stack), not in the tile modes. The tile modes, the tests and the docs are otherwise sound.

## Findings

1. **Regression: side views of a `plane`-handling Z dataset with the `gaussian` flat field can no longer be divided.** (blocking)
   - Where: `review/features/image_browser/review_image/collect.py:240` `_stack_gaussian_key` makes a key for any dataset whose z block has a `handling` and a member of more than one page. `_side_views_page._flat_plan` passes `stack_ref` whatever the handling. That sends every Z dataset to `_stack_gaussian_field`, which calls `side_views.considered_pages` (`review/domain/side_views.py:193`). That function rebuilds the block as `{**block, "handling": "mean"}`, and `ZSpec` refuses a `plane_index` under `mean`.
   - Input: the z block `{"handling": "plane", "planes_total": 5, "plane_index": 1, "plane_indices": [1]}` (the tests' `PLANE_RUN`), `qc_options.flatfield = "gaussian"`, a 5-page raw stack. On HEAD, `_stack_gaussian_key` returns a key and `_estimate_flatfield` returns `(None, "ValueError: A plane index is only for Z handling 'plane'.")`, with the traceback logged. On the base the side views divided each plane by its own estimate, so this worked before.
   - Second half: with `max` and `best_focus` handling the side views now divide by a field built from the mean of the planes. Those runs estimated their field on the projection or best-focus frame, not on a mean, so "the run's rule" does not hold for them. No test covers a Z dataset that is not whole-volume.
   - Fix: limit `_stack_gaussian_key` (or `flatfield_for_strips`'s stack path) to `handling == "volume"`, or have `considered_pages` drop the keys that belong to other handlings. Ask the user what a projection run's side views should divide by, then add a `PLANE_RUN` (and a `max`) side-views test.

2. **Silent "No image" tile when the Cell Browser's Gaussian estimate raises.** (blocking: §7, a shortfall that says nothing)
   - Where: `review/features/image_browser/cell_browser/_tiles_load.py:108` `sv.gaussian_field(entry[0], sv.considered_pages(z_block, tuple(entry[1])))` is not guarded. `considered_pages` raises `ValueError` when the run's range names a plane the channel member does not hold. The loader (`worker.py:272`) catches the error, logs it at debug level, and emits `rgb=tile=None`. No frame note, no `flat_refused`, nothing on the count line.
   - Input: the tests' `_gappy_world` (the GFP member holds planes 0–3, 6, 8–10, which is the Q198(b) case), `range_index=[4, 8]`, flat plan `{("A01","0","gfp"): (None, True)}`. `compose_cell_strip` raises `ValueError: Plane 5 was not kept in this dataset. It holds planes 1 to 4, 7, 9 to 11.` Without the flat plan the same cell's strip is drawn.
   - Fix: catch the `ValueError` there, set `FLAT_REFUSED` (or a "could not be estimated" flag that the count line says), and draw the planes undivided. Alternatively, work out the considered pages from the label stack's planes intersected with `held`. Add a test on `_gappy_world` with a range.

3. **The "one field's channel stacks at a time" memory bound is untested.** Mutation M3 replaced the `_HELD` single slot with a cache entry per field that is never evicted. `test_cell_browser_tile_modes.py` and `test_cell_browser_tiles_compute.py` stayed 78/78 green.
   - Fix: a test that composes cells of field A, then field B, then asserts the cache holds only B's stacks. Or spy on the cache's size across a 3-field page.

4. **Duplication: the Gaussian-field-from-a-stack steps exist twice.** `_tiles_load.py:104-108` (z block → `considered_pages(held)` → `gaussian_field`) repeats `collect._stack_gaussian_field` (`collect.py:224-237`: `held_planes` fallback → `considered_pages` → `gaussian_field`). It is three lines, but it is the step where finding 2 bites, so the fix would otherwise be needed in two places.
   - Fix: one helper `(stack, held, z_block) -> field | None` that both callers use.

5. **Two whole-stack `find_objects` passes per field.** `_locate` calls `volume_site`, which goes through `cell_crop._field_sites`/`_build_sites` (`cell_crop.py:190`, one `StackObjects`). `_field_table` (`_tiles_load.py:134`) then builds a second `StackObjects` on the same edited label stack. It is correct but repeats a full-stack pass on every field of every page.
   - Fix: keep the `StackObjects` (or the occupied pages and box) in the field table `_field_sites` already builds.

6. **The Cell Browser's Gaussian field is not cached between pages.** Each Load next and each redraw estimates it again, about 1 s per field and channel by the row's own figure, because `_HELD` lives in the per-page cache. The XY image's cached field for the same stack (`_stack_gaussian_key`) is not reused either. This is said on the count line (`FLAT_ESTIMATING`), so it is not silent.
   - Fix (optional): plan with `stack_ref` through `flatfield_field_async`, as the side views do, so the field is built once and cached.

7. **Minor:**
   - `_tiles_load._locate` returns `None` without a note when `nid not in table[2]`. Today this cannot happen, because `_field_sites` and `StackObjects` find the same ids.
   - The local `field` in `_channel_stacks` is first the field key and then the flat array, which is confusing to read.
   - The tour stop `"Image Browser/Cell Browser ▸ Planes strip"` measures an empty gallery: by its own docstring, no tour dataset has cells the Image Browser can find.
   - The phone test (`test_a_strip_wraps_to_the_phones_width_and_nothing_overflows`) narrows the gallery host by `setFixedWidth`, not on a `FakeScreen` phone. Strip tiles at a real phone size in the whole page are therefore covered only through that host width.

## Tests I ran (all at efeabd474, ALLWELL_TEST_WORKERS=1, through gate.sh + scripts/test.sh)

- **Fast-lane selection, no file arguments:** 21,800 collected, **21,754 passed, 2 failed, 46 skipped** (65 min). The 2 failures:
  - `tests/test_zz_scratch_rev.py`: my own scratch file. It was in the worktree, untracked, when the lane collected, and was deleted before it ran. It is not R31's.
  - `tests/test_a_double_click_leaves_no_button_down.py::test_a_window_shown_after_a_double_click_still_sees_the_pointer_arrive` (`AssertionError: pointer state on entry: buttons held=NoButton … visible top-level windows=['AnalyzeTab']`). Alone the file passes 4/4. It is order-dependent in the lane, as the worker reported. I did not check it against the base.
  - The selection included every guard and ratchet in the brief: the guard family, `test_deferred_imports`, `test_monolith_budgets`, `test_hand_built_inputs_only_move_down`, `test_pixel_constants_only_move_down`, `test_hardcoded_tokens`, `test_manual_render`, `test_text_has_a_role`, `test_zstack_shared_helpers`. It also ran the row's files: `test_cell_browser_tile_modes` (62), `test_cell_browser_tiles_compute` (16), `test_side_views_compute`, `test_side_views_page`, `test_zstack_reference_frames`, `test_zstack_cell_crop`, `test_zstack_cell_tiles`. All passed.
- `tests/test_review_image_flatfield.py -m ""`: 5 passed.
- **Every-page tour,** `stacks-desk`, `stacks-phone-upright`, `tracked-volume-desk`, `tracked-volume-phone-upright` (both tests each): **16 passed** (6 min 49 s).
- `ruff check .`: clean.
- I did not run `scripts/test.sh --ui`, the CI-font header check, or the cho cases.

## Mutations (each undone with `git checkout -- .`, tree clean after)

- **M1 (Break it):** `strip_planes` returns only the occupied planes → 21 failed (`test_a_strip_holds_the_skipped_plane_between_two_occupied_ones`, `test_a_strip_stops_at_the_ends_of_the_field`, the page and gaussian strip tests, …).
- **M2 (Break it):** `apply_filters` keeps the old `tile_mode` instead of copying `want_tile_mode` → 18 failed (including `test_load_next_and_redraw_keep_the_mode_the_gallery_was_drawn_with` and the flat-field page tests).
- **M3:** never evict a field's channel stacks → 0 failed (finding 3).

## Checked and found sound

- **Q170:** a square click focuses only the cell (test with a real mouse click).
- **Q197:** one brightness window per strip.
- **Q198(b):** the gap sentence uses `util.z_words.plane_list`.
- **Q198(c):** the control is hidden on 2-D, through the spec's `visible` hook.
- **Q199 wording:** matches what the user approved.
- **Q209 oracle tests:** byte-for-byte against `pipeline.zstack_volume._gaussian_fields` on the run's own `load_volume` read, for both whole-volume blocks (every plane, and a range). The float32 plane-by-plane mean equals `ndarray.mean(axis=0)` of the run's float32 stack.
- **`reference_read`:** reads a whole-volume run as `mean`, matching `pipeline.empty_well._load_image_source`.
- **Staging:** the control is a `ControlSpec` CHOICE, so one arrow.
- **Other:** `resolve_member_ref` is shared with `load_frame_array`. No pixel literals: the square size comes from `theme.Metrics.cell_square`. No silent `except` was added. The FlowLayout items are Python-owned (§7.10 #7 is fine). ARCHITECTURE and README are updated in present tense.
