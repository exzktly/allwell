# Hand-off for row A44

Built 2027-01-02T08:47:11Z from branch `claude/quality-a44` at `ecde54817c3f7e392d67047074eb620a9131a4ca`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A44 | The Tracking editor jumps to the first frame after a mask edit lands, and loads leave smaller things unsaid | A34, A35 | review | Items 1, 4, 5, 6 and 7 reproduced and fixed, each with a test; items 2 and 3 do not happen (2 has a sibling that did, the recent-dataset list, fixed). Data checked: the tracked-dataset fixtures, 2-D and whole-volume, where each case was reproduced (2027-01-02). |

## The last commits on this branch

- ecde54817 Keep the view restore's branches in its reporter
- 9043d7149 Record the editor and load-note row as ready for review
- 83df6b379 Cover an edit made before the viewer has read the track
- 57714e3f6 Cover the return's failure sentences, a replay's restore line and an edit before the viewer has read
- 096d74066 Say what a volume merge re-measured and what a return's mask edits orphaned
- 3b8c9771a Say no restore while an export redraws saved plots
- 6d5aefd94 Keep the load's note when a gating pass replaces one not yet heard
- 4b29cd60d Keep every note of a load on the status line
- 9de43ed3e Do not remember a folder with no wells as a recent dataset
- d4a92fd20 Keep the Tracking editor on its frame when an edit is re-measured
- ecfa7706c Mark the two rows for review
- 206957533 Move an arrived sidecar into place only when there is one
- 65d0d2682 Test a save that did not land
- 512ec2c6a Keep a repair made after a save that did not land
- d6d09303c Mark what was just parsed without parsing it again

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
