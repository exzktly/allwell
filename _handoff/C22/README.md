# Hand-off for row C22

Built 2027-01-02T08:45:18Z from branch `claude/quality-c22` at `e3035b68bd295aeb0871ba41512f3cf69f917605`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| C22 | `BatchExportPanel` is one class of 2,892 lines | C16 | review | The class is 1,176 lines (2,827 at the start, measured by `ast`) and `base_panel.py` 1,267 (3,144), held by `test_monolith_budgets.py`; `files_over_2000_lines` is 16. Line Graphs is `line_panel.py`; `_rows_compute`, `_saved_groups`, `_run`, `_group_editor`, `_axes_block`, `_output`, `_fold_change_row` and `_scopes` hold the rest. Every mode driven through the real panel writes the same files, messages, widgets and saved groups before and after. Hand mutations of the moved line export are caught by `test_batch_export_line_rows.py` and the persistence tests. |

## The last commits on this branch

- e3035b68b C22: the tracker row has base_panel.py's current length
- dd4475f4f C22: the line job keeps its guard and tests; tidy the panel
- 090d57f8d C22: the tracker row is in review, with its figures
- 5a0c77081 C22: tests for the line export's CSV rows and its per-group job
- d37f43c41 C22: the destinations, fold change row and app scopes get modules; budget
- d5cf60073 C22: the Axes block moves to _axes_block.py
- c212898a5 C22: the Groups card moves to _group_editor.py
- 9d05cd2bd C22 step 4: the Line Graphs mode is a subclass of the panel
- e89b58686 C22 step 3: the line export's job is functions in _run.py, not a closure
- 9ec09a70f C22 step 2: the saved export groups get a module of their own
- 9db7256fd C22 step 1: assemble the batch line CSV's rows in a Qt-free module
- 32a741229 Merge claude/quality-c16: imports stand at the top of their module, or say why not
- 3d774806f C16: the roster of path-started files copes with a build that leaves a feature out
- 4a61b9459 C16: three messages drawn on an empty plot follow the theme
- 3ed87a496 C16: follow an archive writer called as module.name, and read relative imports

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
