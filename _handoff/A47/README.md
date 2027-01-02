# Hand-off for row A47

Built 2027-01-02T08:46:44Z from branch `claude/quality-a46` at `a871bc9267e791c39587323c572584e54df1b720`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A47 | Changing Channel while Batch Export runs puts the new channel's name on figures drawn from the old one | C22 | review | Found by the C22 recheck, the same at `32a741229` and `e3035b68b`: two groups exported on GFP through the real line panel, Channel changed to MCHERRY after the first figure. The second figure's title and axis say MCHERRY over GFP values; its CSV is right. Fixed: line, bar and response renderers take the run's `ExportColumn`, and the line title takes the run's control; the response title dropped or kept "(above threshold)" from the live column. `tests/test_batch_export_titles_name_the_run_s_channel.py` (6 failed before the fix) and the guard in `tests/test_batch_export_run_snapshot.py`, which now follows every call a job makes. Data checked: the same mini dataset, both groups on the same wells so their files must be identical; measured 2027-01-01. |

## The last commits on this branch

- a871bc926 Batch export tests: the aggregate file over all timepoints, and the response title's column
- ce4cbefa2 Merge branch 'claude/practical-pasteur-2vdl78' into HEAD
- d97478d48 Correct the test counts in the evidence of rows A46 and A47
- 8178ce673 Keep Batch Export figures on the Channel and Property the run started with
- b43cef686 Merge claude/quality-c22: the Batch Export panel is split into modules with one job each
- f89df55d9 Cut the Batch Export scatter per-cell CSV on the run's own axes
- c2eb4d366 Merge remote-tracking branch 'origin/claude/practical-pasteur-2vdl78' into claude/quality-a46
- d4a4b8f90 Tracker row A47: a figure's title follows the Channel menu during a batch export
- 534a43729 Merge remote-tracking branch 'origin/claude/practical-pasteur-2vdl78' into claude/quality-a46
- e3035b68b C22: the tracker row has base_panel.py's current length
- dd4475f4f C22: the line job keeps its guard and tests; tidy the panel
- 8cadf1e43 Tracker row A46: the scatter per-cell CSV ignores the export's own axes
- 090d57f8d C22: the tracker row is in review, with its figures
- 5a0c77081 C22: tests for the line export's CSV rows and its per-group job
- d37f43c41 C22: the destinations, fold change row and app scopes get modules; budget

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
