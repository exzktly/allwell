# Hand-off for row A19

Built 2027-01-02T08:45:31Z from branch `claude/quality-a-review` at `8dc79b98ec7740a5399a3f92f2348ab915e60f3c`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A19 | Plate-map indication within the closed colour vocabulary (§A.5) | `done` | `plate_panel.FLAGGED_FIELD_GLYPH` + `paint_field_quality` | A **marker**, not a ninth colour: the palette is closed under a written invariant, `accent2` is reserved and forbidden for anomaly use, and `threshold` was measured indistinguishable from `warn`. Orthogonal on its own terms too — a well can be complete and out of focus, and a colour says one thing at a time. The render showed the glyph had **no legend row**, which breaks that plate's own invariant that no well is left without a row to explain it; it has one now, and only when the plate carries a mark |
| A19 | **Per-viewer frame-Z resolution** (depth, record, phase, measured index, numbers) | `review/features/image_browser/review_image/renderer.py:665-714` (`ZFrame`) · `review/features/smfish/controller.py:101` `z_field` (`ZField`) · r8 `playground/zbar_view.dataset_z` (`PlaygroundZ`) | R5/P13 · R9/P13 · R8 | **DIFFER (read).** The measured-page mapping as in A6(b). The "stacks" test also differs three ways: `_has_stacks(ctx)`, `bool(handling) or depth>1`, and `depth>1 or (ref and handling)` | one `review/data/z_frame.resolve_frame(...)` returning a single dataclass | ~70 |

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
