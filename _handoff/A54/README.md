# Hand-off for row A54

Built 2027-01-02T08:47:43Z from branch `claude/quality-a54` at `10d91de2be0c831bf0da1ee905a2cbae4c408917`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A54 | A pipeline re-run drops the saved sample variables and spot thresholds from `pipeline_info.json` | A40 | review | Both are in `USER_SIDE_BLOCKS`; `tests/test_saved_sidecar_blocks_survive_a_rerun.py` runs the real writer and the remote fetch over every saved block, and fails with either entry removed. Data checked: 2027-01-02, a file holding all seven blocks through `write_pipeline_info`: `variables` and `smfish_thresholds` lost before, all kept after; Subset, Merge plates, Concatenate and Validate keep dataset 1's. |

## The last commits on this branch

- 10d91de2b Fail the sidecar guard for a mutation it cannot read
- a3152fb07 Say truly what a saved smFISH threshold has counted
- 6559bee55 Say what a re-run keeps, and set row A54 to review
- d50cd390e Keep sample variables and spot thresholds across a re-run
- db8316ff6 Tracker: A40, A41, A43, A48 and A49 done; rows A53 to A55
- e6b398d21 Merge remote-tracking branch 'origin/claude/quality-a-saves' into HEAD
- 4b6a895a4 Run each cache projector, guarded, inside run_projectors itself
- 98b95b82d Test that every writer of a saved block is known by what it wrote
- 14dc1abc2 Name the unread settings of a restore in a function of its own
- 9989a2f6b Know this session's own blocks in pipeline_info.json after any other writer
- c667b5b9d Merge branch 'claude/practical-pasteur-2vdl78' into HEAD
- a8b65ad2b Batch export: count cells as the window does while a run draws, and hold the Response tab's variables
- ff36f98df Tracker: the standing rules for parallel work apply again after the weekly reset
- 291bf40f5 Merge branch 'claude/practical-pasteur-2vdl78' into HEAD
- 17d96a27d Count a sidecar read only once for gates, keep the focus gap said, and describe the kept copies

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
