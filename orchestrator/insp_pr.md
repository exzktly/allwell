## Summary

The tracking inspector could keep showing a cell's withdrawn area after Undo. After an Undo of a Redraw, two workers run at once: the inspector re-reads the frame's rows, and the re-measurement that follows the withdrawal (`controller._reach_every_page`, then `_land`) runs beside it. When the inspector's read won the race, it found no mask plan (no edit applies any more) and read the well's held frame, which still carried the area the redraw had projected onto it (36 rather than the file's 25). That read was stored under the current epoch, and nothing dropped it when `_land` re-read the held frame, so the stale area stayed on screen for as long as the frame was shown.

This is the intermittent CI failure of `test_tracking_editor_inspector.py::test_the_undo_link_beside_an_edit_to_a_cell_withdraws_that_cells_operations_and_no_others` (`'36' == '25'`). It fails on `main` as well as on the Z-stack branch, and a user reaches the same state by the same route.

## The fix

- The controller records that a landing is pending (`controller.mask_landing_pending`), and the landing itself emits `inspectionChanged`, so the inspector reads again once the re-measured rows are in place.
- The rows' version joins the inspector's sync epoch, so a read taken before the landing is dropped instead of being kept under the current epoch.
- Two new tests force each interleaving (inspector read before the landing, and after it) and assert the area shown is the file's.

## Tests

- `tests/test_tracking_editor_inspector.py` and the tracking editor tests on this branch, based on `main` at `e0cfbe7a5`: 166 passed; `ruff check .` clean.
- The same fix was cherry-picked from the Z-stack integration branch (PR #1415), with one conflict resolved by keeping `main`'s call arguments in `editor_inspector_view.py`.

## Docs

No user-visible behaviour changes beyond the inspector showing the right number, and no structure changes, so neither ARCHITECTURE.md nor README_WellViewer.md is touched.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm
