# Hand-off for row B3

Built 2027-01-02T08:46:14Z from branch `claude/quality-c17` at `ffdc1af5b9ff91a3f6580851c2c82205b12118d4`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| B3 | Handlers tagged `# was: pass` were never decided | A2 | open |  |
| B3 | Is count-vs-threshold monotone? **On the frames measured, yes** — every step delta ≤ 0 across 19 thresholds. That is one frame shape, not a proof: NMS can in principle let two suppressed polygons survive when a dominant one is removed. So nothing in the shipped code *relies* on monotonicity, which is the safe response to a property observed but not guaranteed | `done` | probe against a real model | deltas `[0×12, -1, -4, -23, -43, -30, -12]` |
| B3 | Offline audit: `python -m pipeline.nanowell_identity <output_dir>` over an existing dataset | done | `test_the_audit_command_writes_sidecars_and_exits_by_the_worst_verdict` |
| B3 | `review/features/batch_export/_run.py` (`_call_gui`, `_GuiCall.run`) | Medium. A Cancel seen while the GUI thread is already inside `begin` leaves a `.batch_export_tmp_*` staging folder in the output folder, while the label says nothing was kept. | Once a GUI call has started, wait for it before raising, and discard whatever it made. | done | `tests/test_batch_export_run_cancel_during_a_window_call.py` (four tests). A cancel while the call is queued abandons it; while it runs, orphans it and the GUI thread undoes its result when it ends (the worker does not wait, which could deadlock against `cancel_and_wait` during a dialog); after it ends, the worker discards the result. One edge remains untested: on a dataset load during `begin`'s error dialog, the staging folder is removed but `begin` leaves its run fields set until the next run. |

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
