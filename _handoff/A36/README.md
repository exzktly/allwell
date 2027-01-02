# Hand-off for row A36

Built 2027-01-02T08:45:57Z from branch `claude/quality-a18` at `4709f5c4da2c2aba45362aee9369e19a5b82c151`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A36 | A dataset whose load failed is saved over when it is left | A32 | review | Fixed at `53d65a29a` (`review/persistence/failed_load.py`): after a load that failed in any phase, leaving saves only what was set since. Pinned by `tests/test_a_failed_load_is_not_saved_over.py` (14 phases, by switching and by closing, every file compared) and its `_app.py` partner. Data checked: 2026-12-31, the tests write their own datasets, each with a saved view that differs from the reset one. |

## The last commits on this branch

- 4709f5c4d Give the stand-ins the real dataset state, and put the agent's note where its saves are made
- a1be21881 Drop two redundant heat-map clears and pin what is emptied
- 9f4f8fb98 Note every unread saved section, guard the agent's writer, and keep repairs made while open
- 51bf9d372 Say what data the A36 tests use
- 8a3a770c0 Merge batch c4 and the integration branch into batch a18
- 614793858 Keep a copy of a curation file that could not be read before saving over it
- b42651fb2 Merge the integration branch into batch c4
- 87902102d C4: hold the unlike-range swarm on a column it fits, and let the renderer guard see late imports
- c057b2095 Record the C4 review and the start of batch a22
- d2eee2ced Record the renderer row for review
- e3dd2a669 Point the agent's field image at the renamed Segmentation module
- ec81de571 Merge batches a-report and c9: load reports and gating messages that stay true, and declared run state in Analyze
- e4c9e7845 Check that a feature's renderer.py imports neither Qt nor a controller
- 6e3d0e659 Name the two image drawing modules for what they are
- 377f7d169 Record how this work overlaps with the inspector branch

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
