REJECT

R18 (3-D View), final review r18rev7. Reviewed commit 836104a52 (origin/zstack/r18 e6a76efb9 merged with origin/main 492e6347f + the bump 3b5eabea0), detached, in /home/user/allwell/.claude/worktrees/r18rev7. Mutations were made in a second worktree of the same commit (/tmp/claude-0/s/965629431244/scratchpad/r18rev7/mut, removed afterwards) so the fast lane never read a mutated tree. Nothing pushed, nothing committed.

## Blocking

**N1. In the Cell Browser's *Side view* tile mode the focused cell's ring is still not drawn: the r18rev6 B2 fix sets the property but nothing visible changes (Q173).**
- Where: `review/features/image_browser/cell_browser/tiles_view.py:252-262`, `SideTileWidget.paintEvent`. It draws `self._xy` at (0, 0) and `self._xz` under it, and both are as wide as the tile (`natural_width` = the wider pixmap; `fit_width` sets the tile's height to exactly xy + gap + xz). So the two pictures cover the whole area where the theme's `#CellThumb[focused="true"] { border: 2px solid accent }` (`ui/component_qss.py:78`) draws the border. The border shows only in the `Spacing.xs` gap rows between the two pictures, on the left and right edges.
- Measured (probe `/tmp/claude-0/s/965629431244/scratchpad/r18rev7/probe_side_tile_ring.py`, run through `scripts/test.sh` with the app's sheet applied; output in `probe_out.txt`):
  - Side tile (110×142): accent pixels in the 2-px edge band are **0 before and 16 of 1,008 after** `focus_cell`. The left, top, right and bottom mid-points stay `#1e1e1e` (the picture). `property("focused")` is True.
  - Strip tile, same probe: 0 → 1,252 of 1,268. The strip tile's ring works, because its squares sit inside `_pad`.
- Why the tests missed it: `tests/test_cell_browser_rings_the_focused_cell.py::test_a_planes_strip_or_side_view_tile_is_ringed_when_its_cell_is_focused_and_when_it_lands` asserts the Qt property, not pixels (CLAUDE.md §7.4 #1, §7.8 face two). The pixel test `test_the_ring_is_drawn_in_the_accent_on_the_tile_itself` covers only the Centre plane `_CellThumb`. A wrong implementation that passes the parametrized test is the current code: the property is set and nothing is drawn.
- Fix direction: paint the ring in `SideTileWidget.paintEvent` after the pictures (or inset the pictures by the border width). Then extend the pixel test to `strip` and `side`, which would have caught this.
- Severity: r18rev6 rated "the strip and side tiles are not ringed" blocking (B2). This is the same requirement, still unmet in one of the three *Tiles show* modes, so it is rated the same way. The fix is small, about three lines in R31's widget plus a parametrized pixel test.

## Low (not blocking; listed for completeness)

- L-a. README_WellViewer.md:10111 still says "Selecting a cell elsewhere paints it yellow here". Two lines above (:10108) the fix changed the colour to "the theme's accent colour (blue in the default theme)", and the code uses `theme.Colors.accent`. This is r18rev6 L2 half-swept.
- L-b. `review/domain/side_views.py::uneven_planes`'s docstring gives "…this dataset keeps 3, 5, 8.". The function returns "…this dataset keeps planes 3, 5, 8." (checked by calling it).
- L-c. No test holds that a closed shell with an *open* 3-D window is freed. I probed it: build the Segmentation page, open a `View3dWindow` with the controller's callbacks, then use the closed-shell harness. The probe passes, so this is coverage only, not a defect.
- L-d. `View3dWindow._frame` rebuilds every line under the canvas on each drawn frame (`lines()` calls `dataset_scale`, `source_planes` and `focused_cell`, then `setText`). It is cheap today, but the cost recurs while the user turns the view.
- L-e. `canvas_view.py` uses `bgcolor="black"`, a literal colour in UI code. It is functional (the additive MIP needs black) and commented, so this is noted only.
- r18rev6 L6–L11 are recorded in the tracker row as follow-ups and were not re-reviewed.

## r18rev6 blocking fixes, each verified by mutation

| Fix | Mutation (in the mut worktree, undone) | Result |
|---|---|---|
| B1 no-stack channel drops the target | `drop_target` keeps `self.src` | 3 failed in `test_view_3d_window_reads.py` (read in flight / held flat build / graphics check), each `AssertionError: the old channel's picture was drawn while CY5 is chosen`. 27 passed. |
| B2 ring walks every tile kind | `kinds = (_CellThumb,)` | 2 failed (`[strip]`, `[side]`): `assert [] == [('A01', '2')]` |
| B2 ringed as it lands | `make_cell_thumb` no longer sets `focused` on composed tiles | 2 failed (`[strip]`, `[side]`): `property('focused')` is None. **But** see N1: the property is not a ring on the side tile. |
| B4 weak ctx in `_view_3d_entry` | `_phone_form` registered as `lambda phone: _phone_form(ctx, phone)` | `test_a_closed_shell_is_freed.py::…segmentation_page_and_its_side_views…` failed: "a closed shell with the Segmentation page (side views built) is still alive" |
| L4 per-channel flat field | `_flat_plan` uses the page channel, not `f.channel` | `test_on_the_flat_field_stage_another_channel_is_divided_by_its_own_field` failed: `assert 'mcherry' in ['gfp']` |
| Spec Break-it: FACE_BUDGET ignored | `if used + len(faces) > budget:` → `if False:` | 2 failed in `test_view_3d_compute.py` (the budget test, and the small-focused-cell test) |
| Spec Break-it: vispy imported at the top of window_view | `import vispy` added at module top | `test_vispy_is_imported_in_one_place.py` failed: `review/features/view_3d/window_view.py:21 imports vispy` |

B3 (two stale sentences) passes in the lane, and both tests now assert that the inspector is in the build.

## Checked and found sound

- B1 siblings, read in `controller.py` and `window_view.py`:
  - every async landing (`read_landed`, `prepared_landed`, `_when_flat_is_ready`, `_apply_verdict → load`) checks `win.src is src` or a None `src`;
  - `frame` is kept for the next channel change, and is cleared by `drop_dataset`;
  - the title names the new channel;
  - `picked` and `_elsewhere` are safe with `src=None`.
- B4: the window's own registrations are `connect_for_window_life` and a `form_registry` bound method (held as `WeakMethod`). The track viewer's button lives and dies with its widget.
- Duplication: `popup_channels` delegates to `channel_roles.image_channels`, so there is one list. The uneven-plane rule is `side_views.uneven_plane_list` for both side views and 3-D, built on `effective_z_step` as K9 is. `NO_FLAT` appears in both `volume_compute` and `_side_views_page` with a written reason (the feature is removable). The 3-D view reads stacks only through the side views' services. No other duplication found.
- The GL lane gate: `scripts/lane_needed.py gl` resolves (the whole lane, because ci.yml changed). The ci.yml GL job installs Xvfb through `install_qt_system_libs.sh` and fails on a missing package with `ALLWELL_GL_REQUIRED`.
- `ruff check .`: clean.

## Runs, all at 836104a52

- **Fast lane**: `ALLWELL_TEST_WORKERS=1 gate.sh --heavy scripts/test.sh`, no file arguments, one run, finished. **22,182 passed, 47 skipped, 0 failed**, 4,196 s. Results: `/tmp/allwell-test-reports/fast-836104a52-20261221T234925Z.results`. This includes the guard family, the six ratchets, `test_deferred_imports`, `test_monolith_budgets` and the whole-tree `_repo_scan` guards.
- **GL lane**: `PYTHONPATH=<glpath> ALLWELL_GL_REQUIRED=1 ALLWELL_FULL_LANE=1 scripts/test.sh --gl`, under Xvfb and llvmpipe. **6 passed, 2 skipped**, 36 s. The 2 skips are collection skips of `test_incremental_e2e` and `test_pipeline_e2e`, not GL tests.
- **Every-page**: `-m "" -k "stacks-desk or stacks-phone-upright or tracked-volume-desk or tracked-volume-phone-upright"`, 4 cases × 4 tests. **16 passed**, 391 s.
- Mutation runs: the table above. The side-tile pixel probe: the measurements under N1.
- Every bt-* folder was deleted, and the mut worktree was removed.
