REJECT

R18 (3-D View) fresh review r18rev6. Reviewed commit: c3b20d28a merged with origin/zstack/pr-next-wip 60cd906f7, giving local merge commit 86a2a4775 in /home/user/allwell/.claude/worktrees/r18rev6. Nothing was pushed.

## Merge: 8 conflicts, how each was resolved

1. `_Docs/Markdowns/Z_STACK_TRACKER.md` (one hunk covering rows R17b/R18/R30/R31): kept the base's rows and used HEAD's row only for R18.
2. `review/features/registry.py`, Image Browser services: kept both sides. That is HEAD's four `image_browser.stack_source/read_stack/flat_plan/included_ids` and the base's `image_browser.flatfield_for_strips`.
3. `review/features/image_browser/review_image/_side_views_page.py`: HEAD added `_fields_for_channel`, `_flat_plan(ctx, f, on_ready=None, owner=None)` using `f.channel`, and `_flat_failure`. The base added `stack_ref=`/`measured=` to `flatfield_for_strips` (the whole-volume Gaussian, Q209) and `_measured_read`. The merged `_flat_plan` has both: it keeps HEAD's signature and `f.channel or page channel`, and passes `stack_ref=f.stack_ref, measured=_measured_read(ctx, f, channel)`. The tuple's third element is now `estimate`, not `per_plane`, so I renamed it in `_flat_failure` and the `flat_plan` docstring.
4. `review/features/scatter/cell_viewer_view.py` and 5. `review/features/tracking/_frame_masks.py`: the base moved `popup_channels` and `_grey_with_outline` into `review/data/cell_crop.py`, and R18 had added `review.domain.channel_roles.image_channels`. I took the base's removal in both files and dropped R18's now-unused imports. To keep one list, `cell_crop.popup_channels` now delegates to `image_channels` (a module-level import). I added a `Cell Inspector / review.data.cell_crop.popup_channels` case to `tests/test_image_channels_are_one_list.py`.
6. `tests/_spec_pages.py`: kept both `_drop_the_entries_of_a_feature_that_is_not_in_the_build` lines (view_3d and cell_inspector).
7. `tests/test_feature_removal.py`: kept both rows (cell_inspector, view_3d).
8. `tests/test_track_feature_removable.py`: kept both roster entries.

`ruff check .` is clean on the merge.

## Findings

### Blocking

**B1. A channel with no stack, picked while the previous channel is still in flight, leaves the old channel drawn under the new name.** This is the race the stopped review was probing; running the probes settled it.
- Where: `review/features/view_3d/controller.py:131-134` (`set_channel`) and `window_view.py:195-200` (`drop_target`).
- Cause: when `source(ctx, channel, here)` is None, `set_channel` calls `win.drop_target()` and `show_message(no_channel_line)` but never replaces `win.src`. Everything still pending for the old `src` passes its `win.src is src` check, and so does a graphics verdict that lands later: the old read's `read_landed`/`prepared_landed`, the flat-field waiter `_when_flat_is_ready`, and `_apply_verdict → load()`. `show_prepared` then clears `_message` (`window_view.py:243`).
- Result: the combo reads CY5, the "CY5 has no stack…" line is wiped, and the GFP picture is drawn. The title still says GFP, so the window contradicts itself and nothing says why.
- Probes (scratch `/tmp/claude-0/s/965629431244/scratchpad/r18rev6/probe/test_r18rev6_probe.py`, log `probe1.log`). All three fail on 86a2a4775:
  - (1) GFP read held in flight, then CY5 picked → `PROBE1 combo: cy5 | title: … GFP | drawn: True`, and the CY5 line is gone.
  - (2) the same while GFP's flat-field build is held (basic) → GFP drawn.
  - (3) CY5 picked while the graphics check is still running; the verdict lands → GFP read and drawn.
- Fix direction: the no-stack path must make every pending job for the old target stale. For example, keep the window's frame separately from `src` (so a later channel change still knows the field) and set `src = None`, or set a new sentinel target. Add the three probes as tests.

**B2. The Cell Browser does not ring the window's cell in *Planes strip* or *Side view* tile modes (Q172). This is a semantic merge defect with R31.**
- Where: `review/features/image_browser/cell_browser/controller.py` `ring_focused` (≈511-526) walks only `findChildren(_CellThumb)`, and only `_CellThumb.__init__` sets the `focused` property.
- R31's `StripTileWidget` and `SideTileWidget` (`cell_browser/tiles_view.py:60` `_Tile`, objectName `CellThumb`, built at `controller.py:89-90`) are never ringed: not when they are built, and not on `focused_cell_changed`.
- Probe 4: a StripTile tile, `focus_cell(ctx,"A01","1","0",3)` → `property("focused")` is None and `ring_focused` returns 0.
- Fix: ring any tile with `objectName CellThumb` / `_Tile`, set `focused` at construction for strip and side tiles too, and extend `test_cell_browser_rings_the_focused_cell.py` to the strip and side modes.

**B3. Two R18 tests fail on the merged tree (CI red).** Both assume a build with no Cell Inspector. R30 is now in every build, so `inspector_in_build` is True.
- `tests/test_view_3d_window.py::test_pressing_it_with_no_opengl_opens_a_window_that_says_why_and_never_imports_vispy`: the label ends "…without it. So does the cell inspector." and the test expects "…without it." (assert near :129-131).
- `tests/test_view_3d_window.py::test_phone_layout_offers_no_button_and_says_why_and_closes_an_open_window`: the phone note is now "Side views and the cell inspector show…", so the test's `said` list is empty (`len(said) == 1` fails, near :264).
- Fix: assert the sentence that matches whether the inspector is in the build (or both forms). The code is right; the tests are stale.

**B4. R18's Segmentation entry keeps a closed shell alive (a leak). It fails the base's new guard `tests/test_a_closed_shell_is_freed.py::test_a_closed_shell_with_the_segmentation_page_and_its_side_views_is_collected`.**
- The guard passes on origin/zstack/pr-next-wip and fails deterministically on the merge (twice alone): "a closed shell with the Segmentation page (side views built) is still alive".
- Cause: `review/features/image_browser/review_image/_view_3d_entry.py:59` `form_registry.register(note_item, phone_form, adapt_on_register=True)`, whose `phone_form` closes over `ctx`. Replacing that one line with `pass` makes the guard pass.
- Fix: register a callback that holds no strong reference to ctx (the base's fix `4b0bd16f9` is the pattern). Also check `pressed` and the window's own `form_registry.register(self, self._phone_form)` the same way.

### Low

- L1. README_WellViewer.md:10120 (phone sentence) and :10165 (fallback sentence) quote the no-inspector wording. With R30 merged, every build says "Side views and the cell inspector show…" and "…So does the cell inspector." ARCHITECTURE should be checked for the same quotes.
- L2. README:10108 says "The selected cell's surface is yellow". The code uses `theme.Colors.accent`, which is `#6B8AFD` (blue) in the default theme. Say "the accent colour", or check each theme.
- L3. After the no-stack path, the window title keeps the old channel (`target` was not called). The title is truthful today only because the picture is wrong; once B1 is fixed, decide what the title says.
- L4. Mutation M4 survived: `_flat_plan` using `f.channel` (the window's own channel) instead of the page's channel is untested. `test_a_window_re_targeted_while_the_flat_field_is_built…` patches `_estimate_flatfield` to return one field for every channel, so a window that divides mCherry by GFP's basic or empty-well field passes it. Use a per-channel field in the fixture.
- L5. No 3-D view test covers the base's new Gaussian semantics: one stack field for a whole volume, or the measured frame's field for other runs. M3, which dropped `stack_ref`/`measured`, was caught only by the side-views tests, never by `test_view_3d_window_reads.py`. Add one window test on the Gaussian Stage, whole-volume and best-focus, with another channel picked.
- L6. `set_data` calls `reset_view` on every upload, so a channel change loses the angle the user turned to. A stretch change keeps it. Decide which is wanted.
- L7. `prepare(... focused=src.focused)` uses the focus captured at target time. If the user focuses another cell while the field is being read, the face-budget order still centres on the old cell; colours are right because they come from `_focused_here` at show time.
- L8. The window does not follow a Stage change (raw → flat-field) made after it opens. Its RAW/flat lines describe the Stage at open time. Acceptable as a snapshot, but the window says nothing about it.
- L9. `scale_line(None, None, k)` reports only "Z spacing unknown" when the pixel size is unknown too.
- L10. `_update_open_button` (track viewer) re-reads `view_3d.can_open` only when the open button updates, so on a desk/phone switch the 3-D button's offered state can lag until the next scrub. The window itself closes on phone, which limits the effect.
- L11. Brief §8.2 asked for a slow-lane `tests/test_view_3d_app.py`; none exists. The real-Segmentation-builder tests stand in, which §7.8 #3 accepts. Noted only.

No duplication found beyond what the merge itself resolved: `popup_channels` and `image_channels` are now one body.

## Mutations (on 86a2a4775, each undone with `git checkout -- .`)

| # | Edit | Result |
|---|---|---|
| M1 | `read_landed` stale check removed | killed by `test_a_field_prepared_after_the_window_moved_on…` |
| M2 | `cell_crop.popup_channels` drops the nuclear stain | killed by 3 cases of `test_image_channels_are_one_list.py` |
| M3 | merged `_flat_plan` without `stack_ref`/`measured` | killed by 4 `test_side_views_page.py` tests; no 3-D view test noticed (L5) |
| M4 | `_flat_plan` ignores `f.channel` | **survived**: 25/25 of `test_view_3d_window_reads.py` passed (L4) |
| M5 | `_view_3d_entry.py:59` form_registry registration removed | the closed-shell guard passes: confirms the cause of B4 |
| — | B1/B2 probes | 4 fail as described |

## Runs (all at 86a2a4775 unless stated)

- **Fast lane** (`gate.sh --heavy scripts/test.sh`, ALLWELL_TEST_WORKERS=1, no file arguments): 22,217 of 22,220 settled across two runs.
  - Run 1 stopped at 55% on "No space left on device"; the shared disk filled, and the F/E there were the disk.
  - Finished with ALLWELL_RESUME=1: 3 failed, 9,969 passed, 10 skipped. The 3 failures are B3 (two) and B4 (one).
  - The guard family, the ratchets and the whole-tree `_repo_scan` guards were in the lane and passed.
- **GL lane** (`PYTHONPATH=<glpath> ALLWELL_GL_REQUIRED=1 ALLWELL_FULL_LANE=1 scripts/test.sh --gl`, Xvfb + llvmpipe): 6 passed, 2 skipped (8 collected, 6 reported as items), 39.9 s.
- **Every-page** `-m ""`, stacks-desk, stacks-phone-upright, tracked-volume-desk, tracked-volume-phone-upright: 16 passed, 377.6 s.
- **Closed-shell guard**: passes on origin/zstack/pr-next-wip, fails at 86a2a4775 (twice). It does not exist at c3b20d28a.
- **`ruff check .`**: clean.
