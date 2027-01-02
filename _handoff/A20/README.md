# Hand-off for row A20

Built 2027-01-02T08:44:59Z from branch `claude/quality-a-curation` at `a1daecf31f9822cb08a4b781f496420cfd971432`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A20 | A single bad record or value inside a readable curation file is dropped without being named | A2 | review | Named by the A2 fixer: a dropped row, or `"min_area": "large"` becoming unset; only whole files and sections are reported. Reporting half built: each of cell overrides, saved cell sets and their cells, field exclusions, triage decisions and QC thresholds counts what it could not use, and a saved view of schema 999 and a wrong-typed block of a readable `pipeline_info.json` are named; the good records load (tests at the end of `tests/test_a_dataset_load_that_fails_part_way.py`). The half about keeping a copy of the file before a later save waits for A18. Not covered, because none of them is one of the six curation loaders: a single wrong-typed value inside the gating block (`cell_gating._write_gating_block_to_slice` skips `"high"` and coerces `"5"`), bad entries inside sample definitions and sample variables, and the other view sections. Data checked: 2026-12-31, each bad record was written into the mini dataset the test builds and loaded through `load_directory`. |
| A20 | End-of-run + preflight line, composed by a pipeline-side summariser and **quoted** by preflight (§0.3) | `done` | `field_quality.summarize`, quoted by `analyze.preflight._field_quality_line` | the pre-flight test asserts equality with `summarize`'s own output rather than against a copy of the words, so a second composition fails it. Mutation: give the pre-flight a sentence of its own and two tests fail |
| A20 | **Z-bar state sync** (hidden / depth 0 → reason / depth 1 → `ONE_PLANE` / else `set_planes`) | `review/features/image_browser/review_image/renderer.py:716` `sync_z_bar` · `review/features/smfish/zbar_view.py:39` `sync_z_bar` · r8 `playground/zbar_view.sync_z` | R5 · R9 · R8 | **DIFFER (read).** smfish calls `set_planes(depth, measured_index=…)` with **no `numbers`/`total`**, so on a cut dataset its bar reads page numbers from 1 while Segmentation's reads the acquisition's. r8 calls `set_planes(1)` before `set_unavailable(ONE_PLANE)` so that the bar hears a dataset swap's view reset; the other two do not. Not in H9 | `ZBar.sync(stacks, depth, measured_index, numbers, total, no_input_reason)` | ~35 |

## The last commits on this branch

- a1daecf31 A20, A26: say a lost change only when one was made, and refuse an infinite QC bound
- 079ad347b A26: a section write on a minimal dataset state does not require the new flags
- 6d11fee6e A20: count the records and values a load could not use
- 758c3d976 Record what row A26 was measured on
- 08e3f780d A26: say a refused save only where it is true, and name the dataset it is about
- d908cd363 A18: reproduce the overwrite, and say a refused gating edit on screen
- 7a2d30e2f Merge batch a21 of the quality tracker
- 31b31ffaa Add tracker row A30: a gating pass changes widgets from its worker thread
- 21f29b597 Add tracker row A29 and record A11's first review
- c969b7026 Merge batch a-gating of the quality tracker
- 17db7d986 Merge the gating batch into batch a21
- 4aea8c012 Record batch a21's acceptance and two test gaps in the tracker
- 4ea2dfad6 Record the three merged batches in the tracker
- 4efc95930 Merge the integration branch into the gating batch
- 4dffeee94 Merge batches a12, a17 and a-review of the quality tracker

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
