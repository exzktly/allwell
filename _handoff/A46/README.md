# Hand-off for row A46

Built 2027-01-02T08:46:42Z from branch `claude/quality-a46` at `a871bc9267e791c39587323c572584e54df1b720`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A46 | Batch Export's scatter per-cell CSV does not use the axes chosen for the export | C22 | review | Found by the C22 review at `090d57f8d`, and the same at `32a741229` and on `main`: `_run_scatter_axes` is set to `None` and read, and never assigned. With X = DAPI on the scatter page and X = GFP in the batch, the per-cell file held `dapi_mean_intensity` beside a GFP figure. Fixed: the run's `ScatterAxes` is handed to the per-cell writer (`run_scope`) and the attribute is gone; the bar per-cell file's overlay note now follows the export's display, not the Bar tab's. `tests/test_batch_export_scatter_cell_file_uses_the_run_s_axes.py` (8 failed before the fix). Data checked: the mini dataset's GFP (101 to 126 at 0 h) and mCherry (50.5 to 63) columns differ in every cell, and each floor and cutoff splits them; measured 2027-01-01. |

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
