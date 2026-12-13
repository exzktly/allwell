## Summary

The slow lane (the full-app tests CI does not run on a pull request) failed nine tests on `main` at 810f2f35f, in run 48917290987 on 2026-12-12. This branch fixes all nine. Two were defects in the app; six were tests left behind by deliberate changes that had already merged; one was a phone-layout baseline that had not been retaken since several layout changes landed.

## The two app defects

- **A Review window closed while its tabs were still being built stayed alive.** `review/core/centre_view.py::_build_pending` queued `QTimer.singleShot(0, win, lambda: inspector_service.retry(win._ctx))`, and the lambda held a strong reference to the window. The retry now goes through a module-level `_retry_inspector_of` that holds the window by `weakref.ref`, so the deferred call no longer keeps a closed window (and its `WidgetRegistry`) in memory. Reverting the fix brings back CI's failure in `tests/test_a_closed_review_app_is_freed.py` word for word.
- **The inspector's Data tab counted controls on pages not on screen as "current".** `widgets/control_band.py::ControlBand.slotNameOf` matched only the item a slot holds. Since the band chips gained a caption wrapper (`SummaryGroup`, design tracker P12), most panel buttons sit one level inside that item, so `slotNameOf` answered `None` ("shared by the whole band") and `review/core/inspector_panels.py::_is_current` treated them as current. It now looks through the widget's parents up to the band. The reported symptom was Scatter's Timepoints page staying under Points after a mode change, but the defect was general: on every Plotting leaf, the other leaves' Data buttons (10–13 per leaf) answered "current". With the fix every one of those answers changes from current to not current, and no button of the leaf on screen changes its answer. `slotNameOf` has one caller.

## Tests brought up to date with changes already on `main`

- `test_stats_groups_need_no_focus`: the Statistics rail picker was removed on purpose in a81fc2850 (P7). The test now asserts there is none and that the Statistics plate is shown.
- `test_playground` (two tests): the ON threshold row became a summary button whose text is the value and a chevron (P12, 98796630e). The tests now assert both the row's read-out, `ON threshold: 123 ›`, and its text, `123 ›` — stricter than the old prefix check.
- `test_nanowell_page_app`: the full app now has two "Color & split" rows (the Plotting band's and the Nanowells page's own), so the helper's single-row unpack failed. It now opens the page's own row; the assertions are unchanged.
- `test_cell_browser_tab`: the jump to Segmentation sets the FOV on `_review_image_fov_menu`; the test recorded on `_preview_fov_cb`, which nothing registers any more. It now records on the real control and still asserts the value. (`_preview_fov_cb` is still read as a fallback in three places — `review_image/controller.py:141`, `callbacks.py:267`, `review/core/frame_scope.py:157` — dead reads worth removing separately.)
- `test_track_feature_removable`: CI's jobs have no `ruff` on their path, so six `tests/test_guards_bite.py` cases skip with "no ruff binary (CI runs it as its own job)"; that exact sentence joins the expected skips.

## The phone-layout baseline

`tests/test_phone_layout_snapshot.py`'s baseline was retaken. Its scenario-name check fails before any geometry is compared, so once #1408 added the Tracking pages it hid every later change, and phone geometry had not been compared since #1398. The new baseline is exactly what `main` at 810f2f35f produces. Every one of the 59 drifted scenarios was traced, by capturing the snapshot at each merge since the old baseline, to a merged change: #1398 (UX review U16 touch sizes, U20 page inset, U24 Datasets help folded away), #1408 (Tracking: centre tab indices, Analyze's Tracking section), #1409 (P19/P22/P23), #1412 (small-screen fit: page-stack class renames, Analyze's run column, CZI/ND2's empty ETA row). Two small residuals were not pinned to a single commit: one Cell Gating label one line taller after #1411, and a uniform −3 px on OverflowRow pages after #1412. Neither was established as a regression.

## Documentation

ARCHITECTURE.md and the README describe neither `slotNameOf` nor the retry's reference, so neither changes.

## Testing

Each changed full-app file was run on its own or in pairs (`ALLWELL_TEST_WORKERS=1 scripts/test.sh <file> -m ""`): `test_a_closed_review_app_is_freed` + `test_scatter_modes_fill_the_inspector` 7 passed; `test_stats_groups_need_no_focus` + `test_nanowell_page_app` 15 passed; `test_cell_browser_tab` 9 passed; `test_playground` 33 passed; `test_phone_layout_snapshot` 2 passed; `test_track_feature_removable` 12 passed. The fast-lane band, control-band and inspector tests (29 files) 218 passed, 18 skipped; the guard family as a set 63 passed; `ruff check .` clean. Not run locally: the whole fast lane and the every-page render test. A reviewer checked each test change for a weakened assertion and found none.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm
