# Hand-off for row B4

Built 2027-01-02T08:46:16Z from branch `claude/quality-c17` at `ffdc1af5b9ff91a3f6580851c2c82205b12118d4`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| B4 | `try`/`except` around code that cannot raise | B3 | open |  |
| B4 | Curve rendering: count vs threshold, current value marked, **no suggestion** | `done` | `playground/sweep_curve_view.py` (new) — a non-modal popup modelled on the Cell Gating optimizer's, so the app's two threshold curves look like one idea | `test_the_figure_carries_the_curve_and_the_users_own_threshold` asserts the **drawn lines**, and `test_nothing_in_the_figure_recommends_a_threshold` names the thing a later reader will try to add back |
| B4 | Remote manifest lists the module | done | `services/remote_manifest.py`; `test_remote_manifest.py` |
| B4 | `review/features/batch_export/_run.py` (`_GuiCall.run`) | Medium–low. Every GUI call made for the worker runs under the run's thread-scoped stores, including the nested event loop of the side-views "Large export" question, so a window handler that invalidates the statistics cache during it clears the export's cache and leaves the window's stale. | Let GUI calls that need none of the run's layers run without adopting them. | done | `::test_the_large_export_question_runs_with_the_window_s_statistics_stores`, `::test_begin_runs_with_the_window_s_statistics_stores`, `::test_a_call_made_for_the_worker_still_sees_the_run_s_stores_and_one_made_without_adoption_does_not` (`RunControl.gui(fn, adopt=False)`). |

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
