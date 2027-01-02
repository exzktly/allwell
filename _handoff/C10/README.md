# Hand-off for row C10

Built 2027-01-02T08:46:00Z from branch `claude/quality-c9` at `603184a87db75c942ee1ccfde75151233ba3d284`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| C10 | `PipelineRunner` resets its per-run state field by field |  | review | The thirty per-run attributes are the fields of `_RunState`, replaced by `start()` on the caller's thread; `RunEventQueue(on_error=…)` replaces the assignment to a private attribute. `tests/test_a_second_run_starts_from_a_fresh_state.py` dirties every field and checks each default on the next run, checks that a remote run holds its host, runner, batch note and check callback, and that an earlier run's late suspend answer is ignored; `tests/test_a_stop_in_the_scheduling_gap_is_kept.py` holds the order. |
| C10 | **UX review against the rendered PNGs** — both hosts, detection and refusal states | `done` | subagent, reading the PNGs | fourteen findings, five of them blocking. Rows C10a–C10h below |
| C10 | Real data: Cellpose `cyto3` on rim-suppressed versus raw phase, counts against hand counts on 50 sites per format | — | `blocked` | Q7 |
| C10 | The nanowell + tracking refusal through the real entry (audit gap 6): `process_microscopy.py` with `--nanowell_format … --track greedy`, 2-D and `--z_handling volume`, exits 2 with the exact sentence and writes nothing | `tests/test_track_launch.py` or a nanowell-features file; done at zstack/c8 (merged): the script run as a subprocess with --nanowell_format and --track, 2-D and volume, exits 2 with the exact sentence and writes nothing; mutations: refusal disabled, refusal limited to 2-D | — | done |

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
