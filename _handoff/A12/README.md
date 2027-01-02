# Hand-off for row A12

Built 2027-01-02T08:45:10Z from branch `claude/quality-a12` at `699ec0d55e496e8e23a9f6123ae1dc296c0cef24`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A12 | The per-channel "Disable" boxes are hidden when background is `empty_well`, and a box ticked earlier still applies | A4 | review | Reproduced through the real form: ticked under Top-hat, the flag reached `_collect_run_spec` under *From blank well(s)* **and under *Field median*** with both boxes hidden. The boxes now show under every method but None (where a tick has no effect), with the note under blank wells, and the pre-run strip names the channels a tick leaves uncorrected. The sentence says, per segmentation method, what runs on the uncorrected copy (StarDist and classical: the nuclei; seeded watershed: the nuclei only, cells grown on the cytoplasm image; Cellpose: the cell outlines, nucleus channel unchanged; Label-free: nothing). Pinned by `tests/test_analyze_disable_boxes.py`, whole sentences. |
| A12 | **Incremental runs produce a partial block, and the block says so** | `done` | at well granularity the gap is a **missing well**, not a partial one — and that is the remote fetch's problem, closed by A14 | An incremental local run skips whole wells, whose per-well records from the previous run are still in the sidecar and are not overwritten, so the block stays whole. It is the remote path that loses them, because a remote output directory starts empty and its sidecar replaces the local one. Measured against the code rather than assumed: `well_skip.incremental_for_well` skips at well granularity, and the local orchestrator merges into the existing `pipeline_info.json` rather than rewriting it |
| A12 | **Handling labels** | `pipeline/zstack_record.py:85` `HANDLING_WORDS` · `analyze/z_stack_controls.py:34` `HANDLINGS` and `:128` `MEASURE_ON` options (the same four labels twice in one file) · `review/core/z_bar_view.py:60` `SHOW_OPTIONS` · `review/features/image_browser/image_table/builder_view.py:135` · `datasets/core/dataset_paths.py:617-624` (lower-case dict) · `review/domain/z_view.py:307-319` `_measured_on` | P9 · P5 · P5 · R3 · R6 · I8 · R4 | **DIFFER (run):** best focus reads "best focus" in Merge Plates/Concatenate and "Best-focus plane" / "best-focus plane" elsewhere. Volume reads "volume" (`HANDLING_WORDS` has no entry), "whole volume (3-D)", and "Whole volume (3-D)" | `HANDLING_WORDS` with a `volume` entry; the other sites derive from it | ~25 |

## The last commits on this branch

- 699ec0d55 Shorten the Disable note and say what each box covers in every text
- 1323e3e59 Expect the radius rows to stay for Field median in the form's spec test
- b46b0d210 Say what each segmentation method does with an uncorrected segmentation copy
- df18ef3da Show the Disable boxes wherever a tick applies, and name what runs uncorrected
- a8ca17b4b Add tracker row C25: widgets that keep themselves alive
- 4916f3215 Record the ruling on tracker row A12: the Disable boxes stay visible under blank wells
- 2982cda70 Merge the a-pipeline batch of the quality tracker: rows A1, A3, A4, A6 and A7
- 7a4a85d8c Merge the c-tools batch of the quality tracker: rows C10, C11 and C13
- 91bbbe872 Merge the B1c sweep of the quality tracker: getattr defaults on declared fields in review/features
- da46c2d12 Add tracker rows A18 to A22, C23 and C24 for gaps found by fix rounds and reviews
- 52de00b06 Merge the c-tools batch of the quality tracker: rows C10, C11 and C13
- b7d79e7c6 Test what the review's mutations left unheld, and record the rows' figures.
- 1b25a881f Record the user's ruling on tracker row A17
- d0d4558b4 Keep queueing to the tools that can queue, and hold the typed stop with guards.
- 81d3cbaf5 Wrap the manual's paragraph on an uncorrected segmentation input.

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
