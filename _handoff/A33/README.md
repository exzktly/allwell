# Hand-off for row A33

Built 2027-01-02T08:47:07Z from branch `claude/quality-a-report` at `9586baa4c00a977cb05f17aee95ee5725daade2e`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A33 | Bad gates and cutoffs vanish without a word, and a gating reload says what is not true | A20 | review | Confirmed by the A20 review at `079ad347b`: gates `"high"`, `"5"` and `true` load as nothing, 5.0 and 1.0; when `pipeline_info.json` becomes unreadable during a session, gates of 500 and a cutoff of 12 become empty and the screen says "Review now shows the saved values". `persistence/cell_gating.usable_block` now leaves unset, and the load report counts, what is of the wrong type. A sidecar that cannot be read takes nothing off the screen and the save says so; the first save after a repair says it is saved, or that the file's other values replaced the edits. A reset the file refuses is reported as `FAILED: gating`. Pinned by `tests/test_gates_and_cutoffs_that_cannot_be_used.py` (45 of its first 48 cases failed before the change). Data checked: 2026-12-31, the mini dataset with one bad entry of each kind, and with `pipeline_info.json` cut short, removed, and holding a number in the block's place. After review: an edit the file refuses to take is held through a channel switch until a save lands, one not saved because the file is gone is said, one reading of the file serves each check, and a load that fails after its view is restored leaves the dataset's replicate unit. |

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
