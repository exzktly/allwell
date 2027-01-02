# Hand-off for row C9

Built 2027-01-02T08:46:05Z from branch `claude/quality-c9` at `603184a87db75c942ee1ccfde75151233ba3d284`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| C9 | The Analyze mixins share state through undeclared attributes | B1a | review | claude/quality-c9: run state is `analyze/domain/run_progress.RunProgress` (replaced per run by `_reset_run_phase`, carrying `zipper_done`), the run window's runner is `IdleRunner`, and the state one form mixin writes for another is `analyze/domain/form_shared.FormShared`; `tests/test_a_second_analyze_run_starts_fresh.py`. `getattr(self, …)` in `analyze/` 159 to 112, `progress.py` 37 to 2 (the Slurm indicator, which the run window lacks). Not done: the reads left are mostly widgets and attributes one mixin alone sets lazily; `_z_probe*`, `_detection_note`, `_on_run_checked` and `_starting_from_queue` stay declared class attributes of their owner. Accepted at `5951ca10a`; 573 further states compared with the base. One visible difference: after a run that ended during a scheduler wait, the next run's status line keeps "Running…" where it used to go blank. The reads of attributes the page always has are left to B2. |
| C9 | Extend `render_views.py` to enter the **Datasets pane**, which it has never rendered (§0.7) | `done` | `tests/visual/render_views.py` | eleven new PNGs: seven Datasets tool pages the audit had never covered, plus three detection states on the two hosts. Rendered holding a **real result**, not the resting state — the readout is the whole feature, and an empty-state grab shows nothing a grab from before it existed would not |
| C9 | Mutation: remove the ownership filter — a test counting cells in a synthetic overlap must fail on the double count | `tests/test_nanowell_contents.py` | `done` | `test_a_cell_in_an_overlap_is_counted_by_the_owning_tile_only`: a cell seen by two tiles is counted once with the filter and twice without. Mutation caught: ownership filter removed, one failure on the double count |
| C9 | Review reads a pipeline-produced nanowell volume run (audit gap 5): the run's output read through Review's nanowell collect: per-nanowell counts, the cell-volume metric's value, the Z bar's located plane | `tests/test_zstack_nanowell_volume_review_load.py`; done at zstack/c8 (merged): tests/test_zstack_nanowell_volume_review_load.py reads the run through load_nanowell_data, site_metrics, tile_read and the Z bar's opening view: counts equal EXPECTED_COUNTS, A's volume 3808.94 µm³, the stacked pair's mean 2736.52, tiles read on located plane 3 (and on a planes-2-to-6 run where the bar opens on 4); mutations: mean to sum, the located plane ignored, the kept position written for the acquisition index | C8 | done |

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
