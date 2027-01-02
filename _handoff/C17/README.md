# Hand-off for row C17

Built 2027-01-02T08:46:18Z from branch `claude/quality-c17` at `ffdc1af5b9ff91a3f6580851c2c82205b12118d4`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| C17 | `review/persistence` and `review/domain` import upward; a widget in `review/data` |  | review | Imports upward, counted by script at any nesting with late-import strings: 35 from `review/persistence` and 4 from `review/domain` before, 0 and 0 after, with no exception. Saving and loading that shows something is in `review/core`; `crop_tool.py` is `review/core/crop_view.py`; `RENDERER_IMPORT_EXCEPTIONS` is empty. `tests/test_layering.py` holds the three rules, with samples in `tests/test_guards_bite.py`. The `ctx`-taking functions of `review/domain` stay. A driver that saves and loads every persisted block on a dataset folder gave the same files, state, messages and gating figures on the base and on the head. |
| C17 | `build_template`'s fallback handed back the earliest template object unchanged — still `source="own"`, with the earliest timepoint's crop indices — so `_pooled_template` read those indices as this timepoint's empty nanowells: an `IndexError` with fewer crops here, the wrong nanowells silently otherwise. Reachable in any run with a sparse later timepoint | `pipeline/nanowell_measure.py` | `done` | Found while testing C16 (the crash). `as_fallback` returns the pixels labelled `earliest` with no `used`; `test_template_falls_back_to_the_earliest_and_says_so` now asserts the label (it asserted identity, which the defect satisfied) and fails under the mutation, as does the C16 CLI test |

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
