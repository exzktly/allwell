## Summary

This pull request fixes what the slow lane found on `main` after #1419 merged. The run was 50921880537, at `492e6347f`, and five of its jobs failed. Each failure was a defect in the stage 3 Z-stack work that the pre-merge checks did not reach. Four of the five are phone layouts, which only the every-page tour measures. The fifth is a full-app test that only the slow lane runs.

- **The Cell Browser's Planes strip tiles on the dual-screen phone cases (tracked-volume).** The tile's caption is a word-wrapped label whose font is set by the style sheet and by touch scaling. The tile measured itself before either arrived, so it stayed one line tall (15 px) while the caption wrapped to 52 px. `StripTileWidget` now re-measures its header when the header is polished, restyled or given a new font (`tiles_view.py`).
- **Side views on a sideways phone (stacks, cho).** On the Segmentation and Playground pages, the side-views figure sat in a column that did not scroll. The page was either forced taller than the screen or the figure was squeezed to about 120 px. The canvas now sits in a vertical scroll frame (`widgets/canvas.scroll_host`), and `review/core/side_views_canvas.hold_readable` keeps the figure at least as tall as a figure half as wide, on every redraw. On a short screen the figure scrolls rather than shrinking; on a tall one nothing scrolls. A phone's form draws only the XZ strip under the image, so its floor is the height of a figure 0.35 as wide rather than 0.5. At 0.5 an upright phone's Playground made the scroll frame a 274 px sliver of a 936 px window, which this branch's own slow-lane run found.
- **The Tracking film's Side views on the dual-screen phone cases.** The *Side views show* choice was as wide as its longest entry, so the Detail tab scrolled sideways (534 px in a 374 px sheet). The choice now fits its row (`_film_side_view.py`). Its test measures the Detail tab before and after Side views is ticked and holds that ticking adds no width and no sideways scroll, in Inter and in CI's DejaVu Sans; with the fit removed it fails in both.
- **`tests/test_batch_export_page.py::test_every_mode_is_a_title_two_cards_and_no_band`.** This test was stale; the code was right. *Cancel export* is on the title line at rest, disabled until an export runs, as ARCHITECTURE.md and the manual describe. The test now expects it, and asserts that it is the panel's cancel button and that it is disabled at rest.
- **`tests/test_track_feature_removable.py`.** `tests/test_cell_inspector_track.py` skipped without the "Tracking feature is not in this build" reason that the removal test requires. Both of its `importorskip` calls now give that reason.

## Test plan

All runs are local.

- **New tests, shown failing without their fix:**
  - `tests/test_cell_browser_strip_header_after_polish.py` (2 tests);
  - `tests/test_side_views_fit_a_short_screen.py` (3 tests; removing `hold_readable`, or taking the canvas out of its scroll frame, fails both short-screen tests);
  - `tests/test_tracking_film_side_views_fit_a_phone.py` (3 tests);
  - the updated Batch Export page test, which fails when *Cancel export* is enabled at rest.
- **Every every-page case for stacks, cho and tracked-volume**, on desk and every phone screen, at `a216610a5`: 84 passed.
- **The side-views and film test files** (11 files): 230 passed in Inter and 230 in DejaVu Sans.
- **The every-page cases that failed on GitHub:** `stacks-phone-sideways` (4 cases), and `tracked-volume-phone-duo-upright`, `-sideways`, `-folded` with `cho-phone-sideways` (16 cases). All pass.
- **`tests/test_track_feature_removable.py -m ""`:** 1 failed and 11 passed before the reason was added; 12 passed after.
- **The fast lane** at `86a9ad5ca` (before the last two commits, whose changes the runs above cover): 13,103 passed, 27 skipped, 0 failed. This run does not include `c7c72017e`, the skip-reason change, which the removal test covers.
- **The guard family as a set:** 1,201 passed. `ruff check .` is clean.
- **Not run:** the every-page tour for the other datasets and screens. A slow-lane run is dispatched on this branch so that GitHub checks the whole lane.

ARCHITECTURE.md describes the new scroll frame, the readable floor, the strip header's re-measure and the film choice's width. The manual says that side views scroll on a screen too short for the figure.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm
