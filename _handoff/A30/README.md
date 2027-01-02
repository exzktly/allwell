# Hand-off for row A30

Built 2027-01-02T08:44:41Z from branch `claude/quality-a30` at `a171787915ef8f302c9b3baeac06592b25122bb0`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A30 | A gating pass changes widgets from its worker thread | A27 | review | `GatingWorker` calls `drop_cached_statistics`; `refresh_inclusion_controls` runs on the interface thread when a pass ends, and raises anywhere else. Measured on the mini dataset with every page built: one pass made 269 widget calls off the interface thread before, 0 after; no other worker pass measured made any. Pinned by `tests/test_a_gating_pass_touches_no_widget.py` and `tests/test_a_curation_write_goes_to_the_frame_it_read.py`. |

## The last commits on this branch

- a17178791 Merge batch b1a into batch a30
- 43da8aaa9 Set the queue wait of the test's host by replacing the frozen host
- cb1c51af3 Merge batch b1a into batch a30
- 44c98199d A30: prove that each worker ran, and widen what the thread test records
- 6377cb0fe Build the remote-script tests on the real host and staged input
- f5a2c9b05 Merge batch a-curation into batch b1a
- e5385b4b0 Merge claude/practical-pasteur-2vdl78 into batch b1a
- a1daecf31 A20, A26: say a lost change only when one was made, and refuse an infinite QC bound
- 7b75010dc Merge batch a11: typed failures and cancelled passes (row A11)
- c6f71d3c5 Keep a gating pass's worker thread away from widgets
- a5e21f51f Record the batches in flight in the tracker
- 079ad347b A26: a section write on a minimal dataset state does not require the new flags
- 6d11fee6e A20: count the records and values a load could not use
- b1a7ad7d2 Build the upload test on the real staged input
- 1e79066e3 Merge batch a11 into batch b1a, and correct a comment on attribute reads

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
