# Hand-off for row A8

Built 2027-01-02T08:45:39Z from branch `claude/quality-a-review` at `8dc79b98ec7740a5399a3f92f2348ab915e60f3c`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A8 | `LoadProgress` is entered by hand with no `try`/`finally` |  | review | Confirmed: an unguarded `load("sample_variables")` that raised left the progress bar on screen. The span is now `_restore_loaded_dataset` inside `with LoadProgress`; `_load_directory_held` went from complexity 48 to 22. Pinned by `tests/test_a_dataset_load_that_fails_part_way.py`. |
| A8 | `pipeline/field_quality.py` — metrics + per-well JSON drop/collect | `done` | new module | `tests/test_field_quality.py`, 24 tests |
| A8 | Stage cross-check across wells | done | `test_the_stage_cross_check_flags_the_well_off_the_plate_s_motion` |
| A8 | Record-less fields (grid, scan, overlap, pixel size) for a dataset with no `acquisition.json` | `analyze/nanowell_section.py`, `analyze/nanowell_preflight.py`, `analyze/nanowell_preview.py` | `done` | The form's *Tile grid*, *Scan order*, *Tile overlap*, *Pixel size*; all or none; a missing record without them is refused naming them; with them the run goes on and logs how the tiles will be placed, refusing a well with more fields than the grid holds (the phase channel read by the schema, so a channel last in the name is still found: `test_the_too_many_fields_check_reads_a_channel_last_in_the_name`); a hidden custom number does not refuse a known format; Test detection places from the grid. `tests/test_nanowell_form_grid.py`, through the real AnalyzeTab and the preview worker |
| A8 | **Page 0 as a 2-D plane in its own dtype** (`read_plane(…,0)`, colour → `first_2d_plane`) | `pipeline/nanowell_tiles.py:211` `read_native` · `pipeline/auto_threshold.py:281` `_read_one_plane` · `pipeline/tracking.py:573` · `pipeline/io.py:181` `_load_page0` (float32 variant) | H7 · H7 · K0 · H2 | Agree (read) | `pipeline/zstack.read_page0_2d(source, name)` | ~15 |

## The last commits on this branch

- 8dc79b98e Record in the tracker what row A2 now does about unreadable files.
- 4e4f00ae5 Assert that the arriving dataset's view gaps go to the loader, which says them with its own.
- 7a2b76575 Drop a section-type check the loader's first read of the section already makes.
- 7b83f21b8 Cover the reset of the last dataset's QC thresholds when the new ones are never read.
- 648ea6123 Cover each branch of the load's report with a test that fails without it.
- 8a8c2064d Name every saved layer a load could not restore, and carry nothing of the last dataset over.
- 276a8f0b1 Cover the docstring guard's clean case and the real app's load report.
- fdd73c6fe Load each curation layer on its own, and name the ones that fail.
- f7ad97952 Close the load's progress scope on every path.
- dffad572a Move the displaced docstrings back to the first statement, and guard the rule.
- 2b54d6135 Add the code quality tracker and the scorecard script that measures it
- 52a4b1a97 Version 11.18.1 (#1452)
- 922fea54b Merge pull request #1452 from exzktly/claude/lane-selector-round-2
- 88fd75de6 CLAUDE.md: the lane times as measured on this branch
- 76f9568b3 Two whole-tree guards the narrower runs had not included

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
