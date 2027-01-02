# Hand-off for row A25

Built 2027-01-02T08:44:46Z from branch `claude/quality-a-gating` at `4efc95930d772244d9f94be723713872e48c7ba8`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A25 | Quitting while a gating pass is still inside a well aborts the process | A23 | review | Reproduced through `allwell.main()`: exit code -6 with a pass held in a well. Quitting now waits at most 5 s in all for kept threads after the window has gone, then flushes the log and ends with the event loop's exit code without destroying a thread (`core/worker_bridge.py::exit_past_running_threads`); an ordinary quit waits for nothing. `tests/test_quitting_with_a_pass_still_running_ends_cleanly.py`; the review measured 5.6 s and exit codes 0 and 7 through the real `main`. The Datasets workers are row A28. |
| A25 | ARCHITECTURE.md + README_WellViewer.md | `done` | `_Docs/Markdowns/` | a new §6.7 carrying the measurements behind the focus statistic and the acquisition/biological split, because those are the decisions a later reader will want to reverse; the pipeline tree, the remote-fetch section and the conda section updated in place; the manual gains the control, the three refusals and the plate marker |
| A25 | **Two Z-step comparisons for a join** | `util/acquisition_record.z_record_differences` (Merge Plates: compares agreed `dataset_z`; warns on known/unknown; two different known steps are refused upstream) · i12a `concatenate_compute.z_warnings` (raw per-timepoint `z_step_um` at the join, 1% tolerance) | I12b · I12a | **DIFFER (read).** On a join of a kept dataset with one projected at import, Merge Plates warns "will be measured on projections"; Concatenate gives only the depth sentence. The depth sentence `Dataset 1 has … and dataset 2 has …` is copied verbatim | `z_record_differences(first, second, *, step_at=None)` used by both | ~20 |

## The last commits on this branch

- 4efc95930 Merge the integration branch into the gating batch
- 4dffeee94 Merge batches a12, a17 and a-review of the quality tracker
- af89925d6 Add tracker rows A27 and A28 from the review of the gating batch
- 10c231bf8 A25: quitting with a thread still running ends the process, not aborts it
- 59598ef78 A24: a cancelled gating pass writes nothing after its cancel
- 707ce36a4 Name saved selections in the load report, and bring two tests up to the merged batches
- f62893a00 Record batch a21's first review and the start of a-gating in the tracker
- 9770207e1 Add tracker rows A25 and A26, and record that A24 is reproduced
- 08c770df5 trial: a-review-r5
- 8bb6d7370 trial: a17-r3
- bfd0a5484 trial: a12
- ab1e52c7e Record A17's acceptance and the start of batch a21 in the tracker
- bdfe1291d Install a fetched settings record only once it is true of the rows here
- 37271e319 Add tracker row A24 and bring the batches in flight up to date
- c7f05a2e2 Read the document's flags as the rest of the module does

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
