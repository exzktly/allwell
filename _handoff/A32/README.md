# Hand-off for row A32

Built 2027-01-02T08:47:05Z from branch `claude/quality-a-report` at `9586baa4c00a977cb05f17aee95ee5725daade2e`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A32 | The main window replaces the load report on its status line at once | A20 | review | Confirmed in the real `AllWellApp` by the A20 review, the same at `7a2d30e2f` and `079ad347b`: after a load with one bad override and one bad threshold the line read `Loaded: d1`; only the 12-second toast carried the report. The load now records in `DatasetState.reported_for` that its line holds a report, and the window leaves the line alone for that folder. A toast also writes the status line, so a refused save of the dataset left no longer replaces `Could not finish loading …`; a load that raises puts the replicate unit back to wells and refreshes the controls. Pinned by `tests/test_the_load_report_stays_on_the_main_window.py` (full-app; all of its first five tests failed before the change). Data checked: 2026-12-31, the mini dataset with a `cell_overrides.json` cut short, loaded in the real `AllWellApp`. |

## The last commits on this branch

- 9586baa4c Merge batch c9 into a-report
- 682368374 Merge batch b1b into a-report
- da1b12898 A33: an edit after the file came and went, or after a reset without it, is not called saved
- adf2e7355 Hold a gate edit the file refuses, and say every edit that is not saved
- 603184a87 C9: record the review, and name the remote flag where it now lives
- 5951ca10a Comments name the run's outcome latch where it now lives.
- 0c051b467 The windowless form states a dataset still being converted through its shared form state.
- 49beccb0b Merge the integration branch into batch b1b
- 27b1513d5 Merge batches a29, a30 and d: remote defects, a gating pass that leaves the window alone, and unused definitions removed
- 57e36b222 Record the user's rulings on rows A18, A22 and A28
- 1d314b993 The pre-run report reads the running flag without a default, and the run window's test asserts its runner's values.
- 807a451d4 Record the acceptance of B1b, and add row A39 for the flat-field preview's plane
- 1cb694239 B1b: drop the comments that promise a tolerance the reads no longer have, and give two tests the right state class
- 97ac350ff A test holds that a second Analyze run starts from a fresh RunProgress.
- c6b2200d4 What the Analyze form's mixins tell one another is one declared object.

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
