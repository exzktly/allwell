# Hand-off for row C11

Built 2027-01-02T08:46:02Z from branch `claude/quality-c9` at `603184a87db75c942ee1ccfde75151233ba3d284`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| C11 | Progress events and cancellation are decided by strings |  | review | Cancellation is a type (`datasets/core/cancellation.py::CancelledText`; `tests/test_a_stop_is_a_type.py`), and `tests/test_stop_signals_are_declared_object.py` requires `Signal(object)` of every Datasets `failed` and `jobFinished` that can carry a stop (`ValidateWorker` and `SampleWorker` exempt by name). Progress events are frozen dataclasses (`services/progress_events.py`) drawn through `analyze/progress.py::_EVENT_HANDLERS`; they also read as `(kind, payload)` pairs, so `analyze/tab.py`, `agent_run.py` and `run_window.py` are unchanged. A figure copy returns `widgets.outcome.Outcome`, read by the plot card, the Image Table and `review/core/plot_card_actions.py` (`tests/test_a_failed_copy_is_typed.py`). `type_ignores` is 58, fallen 15 from the baseline 73; `analyze/progress.py` has none. No `startswith("Cancelled")` decides an outcome (`datasets/job_queue/row.py` uses a prefix only to avoid writing the word twice). Status strings read by their words that are outside this row, and the save to Saved Plots, are rows C23 and A21. |
| C11 | Mutations on HEAD (not `prove_guard.sh` — the inference is on `main`, so a base-ref proof measures nothing, §0.9). Four run, all biting with real `AssertionError`s: count token agreement only → 3 fail; look the slot predicate up by field name → the bare-number FOV test fails reporting `0` matched on a well-formed plate; leave the detect button unconnected → **all 6** host tests fail; silence the refusal → its test fails; count the layout readout with a glob → 2 fail | `done` | worktrees of HEAD | named in each test's docstring |
| C11 | Close-out (as G13) | — | `done` | Close-out. Full fast lane on `bbe11695` (the last code commit): 11354 passed, 10 skipped, 530 deselected in 10 min 34 s; ruff and the guard family green. ARCHITECTURE §6.2h written; version 9.11.16. Two independent reviews run; findings fixed (C13) or recorded open (C12, C14, C15). C10 stays blocked on Q7 |
| C11 | A typed pixel size reaches the tracking step (found by C5): `--pixel_size_um` reaches the run's measurements but the tracking step reads the pixel size only from the acquisition record, so a plate with the size typed and no record is tracked with `um_per_px` null. The step resolves the pixel size by the run's own rule (a typed size wins over the record, as the approved Analyze tooltip says and `stated_scale` does), through one shared reading, and the Tracking page uses the size the tracks were computed with; C5's strict xfail then passes | `pipeline/tracking.py`, `pipeline/tracking_launch.py`, `tests/test_track_end_to_end.py`; done at zstack/c11 (merged): one reading of the record's pixel size (recorded_pixel_size_um, the run's existing dataset_pixel_size_um x) for stated_scale, the tracking step, Analyze's radius hint, the Playground and Spatial; a typed size wins everywhere (pixel_size_um_in_force); the Tracking page uses the tracks' own um_per_px; no run moved (x-only and non-square records keep plan 3d and micrometre seeding, pinned); --public-data 51 passed; mutations: page reads the acquisition record only, square reading restored, flag dropped from the step's argv | C5 | done |

## The last commits on this branch

- 603184a87 C9: record the review, and name the remote flag where it now lives
- 5951ca10a Comments name the run's outcome latch where it now lives.
- 0c051b467 The windowless form states a dataset still being converted through its shared form state.
- 1d314b993 The pre-run report reads the running flag without a default, and the run window's test asserts its runner's values.
- 97ac350ff A test holds that a second Analyze run starts from a fresh RunProgress.
- c6b2200d4 What the Analyze form's mixins tell one another is one declared object.
- 06ea1babb The run window gives the progress mixin a declared runner in place of a SimpleNamespace.
- b218693a1 The Analyze run's counters, clocks and outcome latch are one object.
- d5cfc2a18 Merge batch d into the combined batch
- 4a88a6c0f Merge batch a30 into batch a29
- cc26c9de2 Record the acceptance of A29 and A31 in the tracker
- 4dac4767e A29, A31: name a job's number only when nothing else in the answer could be it, and keep the cutoffs of a run whose input folder is gone
- a17178791 Merge batch b1a into batch a30
- 43da8aaa9 Set the queue wait of the test's host by replacing the frozen host
- 340706401 A31: give the threshold pass after a batched run the run's own options

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
