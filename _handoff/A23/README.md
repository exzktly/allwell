# Hand-off for row A23

Built 2027-01-02T08:45:36Z from branch `claude/quality-a-review` at `8dc79b98ec7740a5399a3f92f2348ab915e60f3c`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A23 | Mutation: delete the `Field_Pass` AND at the chokepoint; a named test must fail | `done` | worktree of HEAD | `test_the_chokepoint_honours_the_column` |
| A23 | **Best-focus field-record lookup** | `review/data/frame_load.py:590` `field_record` (exact well key, `norm_token` for fov/tp) · r10 `_remeasure_reads._recorded_focus_plane` (`canonical_well_label` + `_same_token` over `focus_planes`) | R1 · R10 | **DIFFER (read):** a record keyed `A01` looked up as `A1` is found by r10 and missed by `field_record`, so the chip says "best-focus plane not recorded" for a field that re-measure reads | `frame_load.field_record` with canonical well matching; r10 calls it | ~15 |

## The last commits on this branch

- 8dc79b98e Record in the tracker what row A2 now does about unreadable files.
- 4e4f00ae5 Assert that the arriving dataset's view gaps go to the loader, which says them with its own.
- 7a2b76575 Drop a section-type check the loader's first read of the section already makes.
- 7b83f21b8 Cover the reset of the last dataset's QC thresholds when the new ones are never read.
- 648ea6123 Cover each branch of the load's report with a test that fails without it.
- 8a8c2064d Name every saved layer a load could not restore, and carry nothing of the last dataset over.
- 276a8f0b1 Cover the docstring guard's clean case and the real app's load report.
- fdd73c6fe Load each curation layer on its own, and name the ones that fail.
- f7ad97952 Close the load's progress scope on every path.
- dffad572a Move the displaced docstrings back to the first statement, and guard the rule.
- 2b54d6135 Add the code quality tracker and the scorecard script that measures it
- 52a4b1a97 Version 11.18.1 (#1452)
- 922fea54b Merge pull request #1452 from exzktly/claude/lane-selector-round-2
- 88fd75de6 CLAUDE.md: the lane times as measured on this branch
- 76f9568b3 Two whole-tree guards the narrower runs had not included

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
