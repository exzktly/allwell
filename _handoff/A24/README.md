# Hand-off for row A24

Built 2027-01-02T08:44:44Z from branch `claude/quality-a-gating` at `4efc95930d772244d9f94be723713872e48c7ba8`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A24 | A gating pass run on the UI thread does not wait for the pass it cancels | A23 | review | Reproduced: with the old pass held in the first, a middle or the last well, that well ended with the old gates' verdict. `GatingWorker` now checks for a cancel and writes under one lock that `cancel` takes. `tests/test_a_gating_pass_on_the_ui_thread_outranks_the_one_it_cancels.py`. |
| A24 | Mutation: `MAD == 0` returns `0.0` instead of `None`; a named test must fail | `done` | worktree of HEAD | `test_a_metric_with_no_spread_reports_nothing_rather_than_zero`. Fourteen mutations in total across this section, each watched to fail |
| A24 | **Planes-differ sentences** | `pipeline/zstack_record.py:350` `PLANES_DIFFER` (its comment says "Analyze's card says it too") · `analyze/z_stack_section.py:60` `differ_note` (a different sentence for the same state) | P13/P17 · P17 | Wording differs (read) | one constant pair in `zstack_record` | ~5 |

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
