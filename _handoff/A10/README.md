# Hand-off for row A10

Built 2027-01-02T08:45:28Z from branch `claude/quality-a-review` at `8dc79b98ec7740a5399a3f92f2348ab915e60f3c`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A10 | Docstrings pushed below a statement are no longer docstrings |  | review | An AST scan found 22 (20 functions under `review/core` and `review/persistence` plus `build_image_table_tab`, and the class `PackedConverterController`); all moved first, and `tests/test_a_docstring_comes_first.py` holds it, with bite cases in `tests/test_guards_bite.py`. |
| A10 | `process_image_group` return-contract change **with** the `_FOV_CHECKPOINT_SCHEMA` bump | `done` | returns `(records, quality)`; schema 1 → 2 | a version-1 checkpoint carries records and no quality, so a resume accepting it would produce a well whose block silently covered fewer fields than the well holds. Refused, at the cost of one FOV reprocessed. `test_per_fov_checkpoint.py::test_save_then_load_round_trip` also pins that a `None` metric survives the round trip rather than collapsing to 0.0 |
| A10 | Decoy square: the correlation peak must sit on the square the run accepted | done | mutation removing the agreement test fails `test_a_decoy_square_the_run_accepted_is_contradicted` |
| A10 | **A `ZSpec` rebuilt from a recorded block** | `pipeline/tracking.py:1551` `z_spec_from_record` · `review/features/home/triage/collect.py:416` (inline `ZSpec(...)`) · `pipeline/zstack_record.py:401` (`ZSpec.from_args(_namespace(opts))`) · r10 `pipeline/zstack.py` `ZSpec.from_block` (the same body as `z_spec_from_record`) | K0 · P8 · P3 · R10 | Agree (read) | `ZSpec.from_block`, as r10 adds it; `z_spec_from_record` becomes `from_block(record["provenance"]["z"])` | ~20 |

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
