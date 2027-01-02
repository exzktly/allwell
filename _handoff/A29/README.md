# Hand-off for row A29

Built 2027-01-02T08:46:08Z from branch `claude/quality-a29` at `d5cfc2a18fed9d2be456d803be0da8bf819dc90a`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A29 | Three remote defects the A11 review confirmed: several rsync sources on rsync 2.6.9, a Delete that does nothing, a `~user` folder | A11 | done | Reproduced at `f5a2c9b05` with the real functions and rsync reported as 2.6.9: one command with four remote sources; `delete_remote` returned False for dotted keys and for an inline table, the file unchanged; a `~bo/s` staging folder loaded and was quoted `'~bo/s'`; `Submitted batch job 4002` lost its record. Now one command per file below 3.0 (the only rsync command in `services/` with several remote sources: the uploads, the code sync and the record copies name several local ones), a refusal for each form of Delete, `~user` refused by the form and the entry left out of the file's servers, and the record kept for any whole number with `scancel N` only for `sbatch`'s own line or a number that nothing else in the answer competes with (the first review found four answers that named a wrong one). Pinned in `tests/test_track_remote_fetch.py`, `tests/test_remote_config_writer.py`, `tests/test_remote_dialog.py`, `tests/test_remote_hold_request.py`. |

## The last commits on this branch

- d5cfc2a18 Merge batch d into the combined batch
- 4a88a6c0f Merge batch a30 into batch a29
- cc26c9de2 Record the acceptance of A29 and A31 in the tracker
- 4dac4767e A29, A31: name a job's number only when nothing else in the answer could be it, and keep the cutoffs of a run whose input folder is gone
- a17178791 Merge batch b1a into batch a30
- 43da8aaa9 Set the queue wait of the test's host by replacing the frozen host
- 340706401 A31: give the threshold pass after a batched run the run's own options
- c25f9420e D1: drop the roster entry for the toolbar class that was deleted
- 03d4505f2 A29: fetch one remote file at a time below rsync 3.0, and say what Delete, a '~user' folder and a lost job id did
- cb1c51af3 Merge batch b1a into batch a30
- 44c98199d A30: prove that each worker ran, and widen what the thread test records
- 4da586e1b D2: update ARCHITECTURE and mark tracker rows D1 and D2 for review
- 96c014490 D2: delete definitions only tests reference in widgets, with their tests
- 991b0f830 D2: delete definitions only tests reference in util, with their tests
- cd9bd7041 D2: delete definitions only tests reference in ui, with their tests

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
