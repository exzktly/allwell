# Hand-off for row A18

Built 2027-01-02T08:45:55Z from branch `claude/quality-a18` at `4709f5c4da2c2aba45362aee9369e19a5b82c151`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A18 | After a curation file fails to load, a later save can overwrite the unreadable file with the new, nearly empty state | A2 | review | Named by the A2 fixer at `8dc79b98e` for `cell_overrides.json` and `cell_sets.json`, by reading; not reproduced. The fresh review of A2 was asked to drive the real save path. Reproduced through `load_directory`, each layer's save call and `flush_all`; close is `save_before_close`, switch a second `load_directory`. A file cut mid-record, after *edit / close / switch*: `cell_overrides.json` **lost** / kept / kept; `cell_sets.json` **lost** / kept / kept; `persistence.json` holding field exclusions, triage decisions, QC thresholds or the crop region, kept as `persistence.unreadable-1.json` / kept / kept; a truncated legacy `qc_params.json` kept / kept / kept. A malformed section in a readable `persistence.json`, for each of those four layers: **replaced** by the edit / kept / kept. The same results at `f7ad97952`, before A2. The user ruled that a renamed copy is kept. Built: a refused edit of gates, ON cutoffs or fields of view with `pipeline_info.json` there now shows the warning sample definitions show (`registry.say_not_saved`), pinned by `test_a_refused_gating_edit_is_said_on_screen` and `test_a_gating_edit_that_is_not_refused_says_nothing`. Built: before the first save over `cell_overrides.json`, `cell_sets.json` or a damaged section of `persistence.json`, the file is copied to `<name>.unreadable-<n>.json` (`persistence/keep_copy.py`, the names an unreadable `persistence.json` already took) and the status line says so; with no copy, nothing is written and the refused-save warning says why. Also covers a saved view that did not come back, a section of the wrong type, and curation files a failed load had not read. Pinned by `tests/test_a_damaged_curation_file_is_kept.py`, through `load_directory`, each layer's edit handler, `flush_all`, a second load and `save_before_close`. Not covered: blocks of `pipeline_info.json`, and files written by the Datasets tools. |
| A18 | Cell Gating panel, exclusion toggle **off by default** | `done` | `QCParams.exclude_flagged_fields` + the panel's own row | Three tests build the panel through its real constructor and press the real box; mutations that disconnect it, never refill it, or leave it enabled with nothing to apply each fail one. The sentence has four states and only two wear amber — a finding is a result, not a failure, and the first render had them dressed alike |
| A18 | **Chip and label assembly for a field** (`z_block` → handling gate → `field_record` → phase → depth → `source_numbering` → `chip_text`/`label_token`, `except ValueError`) | `review/core/z_bar_view.py:75` `update_chip` · `review/features/scatter/cell_viewer_view.py:130-170` · `review/features/smfish/tab_view.py:802` · `review/features/image_browser/image_table/image_compose.py:1620` `cell_z_token` · r10 `review/features/tracking/_film_load.measured_z_note` · r8 `playground/zbar_view._sync_chip` (through `update_chip`) | R4 · R7b · R9 · R16 · R10 · R8 | **DIFFER (read).** (1) smfish (`tab_view.py:802`) and r10 pass no `numbers`/`source_total`/`depth`, so a cut dataset reads "plane 7 of 5" (H9 c). (2) `update_chip` and the Scatter popup catch only `ValueError`; smfish and r10 also catch `NotImplementedError`, which `chip_text` raises for a volume run, so the Segmentation and Scatter chips will raise once V1b writes `handling: volume`. (3) Gate: Scatter treats a stacked dataset with no handling (legacy) as chipped (`dataset_has_stacks`); `cell_z_token` returns `""` for it, so the Image Table shows no Z token where Segmentation shows "As measured · plane 1 of 11". This contradicts the token docstring's "an unmarked image only ever means no stack". (4) `cell_z_token` uses `planes_total` as depth; the others use the member's page count | `review/data/z_frame.field_chip(ctx, well, fov, tp, channel, view) -> str` (H9 c's wrapper, widened to the whole sequence) | ~60 |

## The last commits on this branch

- 4709f5c4d Give the stand-ins the real dataset state, and put the agent's note where its saves are made
- a1be21881 Drop two redundant heat-map clears and pin what is emptied
- 9f4f8fb98 Note every unread saved section, guard the agent's writer, and keep repairs made while open
- 51bf9d372 Say what data the A36 tests use
- 8a3a770c0 Merge batch c4 and the integration branch into batch a18
- 614793858 Keep a copy of a curation file that could not be read before saving over it
- b42651fb2 Merge the integration branch into batch c4
- 87902102d C4: hold the unlike-range swarm on a column it fits, and let the renderer guard see late imports
- c057b2095 Record the C4 review and the start of batch a22
- d2eee2ced Record the renderer row for review
- e3dd2a669 Point the agent's field image at the renamed Segmentation module
- ec81de571 Merge batches a-report and c9: load reports and gating messages that stay true, and declared run state in Analyze
- e4c9e7845 Check that a feature's renderer.py imports neither Qt nor a controller
- 6e3d0e659 Name the two image drawing modules for what they are
- 377f7d169 Record how this work overlaps with the inspector branch

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
