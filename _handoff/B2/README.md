# Hand-off for row B2

Built 2027-01-02T08:46:11Z from branch `claude/quality-c17` at `ffdc1af5b9ff91a3f6580851c2c82205b12118d4`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| B2 | `hasattr` checks that are always true | B1a, B1b, B1c | open |  |
| B2 | Measure the speedup rather than promise it. The first numbers (10.1× and 5.1×) were taken on a **probe**, not on the shipped function, and did not survive contact with it: the probe normalised its own fixture, and the shipped path both prepares the frame and no longer borrows the model with a discarded full segmentation. Re-measured end to end on the shipped `sweep_frame` against nineteen `segment_nuclei` calls on the same frame and grid: 2.73 s → 0.31 s, **8.8×**, identical counts at every threshold. That one number is what the docstring and ARCHITECTURE now carry. Clean synthetic frames, so the resolve cost is a **floor** — a noisy frame emits more candidates at the low-threshold end where NMS works hardest | `done` | `services/frame_preview.py` | the shipped function timed against the shipped comparison, after B13a |
| B2 | Remote fetch and batch-resume carry `<well>_identity.json` | done | `test_remote_fetch_nanowells.py` lists and pulls it |
| B2 | `review/features/batch_export/base_panel.py` (`_groups_for_export`) | Medium. The run's groups are a shallow copy of the editor's groups, which the Groups card edits in place and does not lock: removing a well mid-run made a group that was waiting export as "no data". | Copy the groups deeply for the run. | done | `::test_a_well_taken_out_of_a_group_mid_run_is_still_drawn_by_that_run` and `::test_a_well_taken_out_of_a_replicate_set_mid_run_is_still_drawn_by_that_run` (the second shows the copy must be deep). |

## The last commits on this branch

- ffdc1af5b Test that the saved Heat Map settings reach the page, and widen the lower layers' import guard
- 5befc395e Test that a load read through review/persistence is put on screen by its caller
- 9a934da0d Import COUNT_BANK where it is defined in the smFISH full-app test, and record the row
- a754fe87d Describe the layering of Review's lower layers
- d985adaa6 Test that Review's lower layers import nothing above them
- 84dd19ea6 Move the crop tool out of review/data
- b15c3e019 Move saving and loading that shows something out of review/persistence
- f5e8cd66e Draw the cell area card without importing the QC controller
- c4e8352ce Keep heat map persistence to the saved section, and apply it from the feature
- a0f69c7b6 Move what follows from reading the cell gating block out of review/persistence
- b37ed6ec1 Move the thread overrides, the group names and CellSet down, and the redraw registry up
- 3c758a724 Move the gate and ON-cutoff readers from the channel controller into review/domain
- 51bf9d372 Say what data the A36 tests use
- 8a3a770c0 Merge batch c4 and the integration branch into batch a18
- 614793858 Keep a copy of a curation file that could not be read before saving over it

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
