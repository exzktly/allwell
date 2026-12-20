Common rules for C rows (slow-lane coverage, user request 2026-12-20: real-app tests for the cell-tracking and 3-D work, built before the GitHub slow-lane run).
- These are full-app tests (they build a real ReviewApp, so conftest marks them slow). Each file is run with `scripts/test.sh <file> -m ""` alone, ALLWELL_TEST_WORKERS=1. Budget ≲15 app constructions per file; prefer one app per file with several asserts.
- Assert literal values a user sees (cell text, labels, chip text, notes), at the boundary (what the widget shows), with a fixture where right and wrong answers differ (CLAUDE.md §7.8). For each test, name a wrong implementation and run that mutation to watch it fail.
- Drive real controls (combos, buttons, shortcuts via QTest / QShortcut activation), not internal setters, except where a modal would block offscreen (stub those the way existing tests do).
- No modal dialogs reachable (autouse guard). No new user-visible wording.
- If the test finds an app defect: do not paper over it. Write the failing assertion, mark it with pytest.xfail(strict=True, reason=<the defect>) only if fixing it is outside the row, and report it with file:line and a reproduction; otherwise fix it and say so.
- Register new files where the rosters require (tests/test_zstack_tests_are_placed.py; tests/test_track_feature_removable.py TESTS_THAT_NAME_THE_FEATURE + importorskip for anything naming review.features.tracking).
- Run: the new file alone (-m ""), the files whose fixtures you changed, test_zstack_tests_are_placed, test_track_feature_removable is NOT to be run whole (7 min) unless you changed the roster — then run it once, alone. Guard family as a set; ruff.
- Never edit version.py or the tracker. Commit with full prose ending with the two trailer lines; push after every commit.
