# Hand-off for row A6

Built 2027-01-02T08:46:29Z from branch `claude/quality-a-pipeline` at `4af34356f4d205f4018e08b307f05d8693b409b4`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A6 | The field name for crash diagnostics is a module global shared by threads |  | review | `pipeline/stardist.py`: the label is held in a `threading.local` and read through `fov_label()`. `tests/test_seg_fov_label_is_per_thread.py` failed before the fix with `AssertionError: {'A01_f1': 'B02_f7'} != {'A01_f1': 'A01_f1'}`. |
| A6 | `sat_frac` + `dyn_range` inside `load_2d_gray`, where the source dtype still exists | `done` | `pipeline/io.load_2d_gray_with_ceiling` — the old function is now a wrapper over the new one, so the array cannot drift | `test_field_quality_is_wired_into_a_run.py::test_saturation_is_measured_rather_than_defeated_by_the_float_cast` writes a **clipped** `uint16` frame, reads it through the loader, and asserts the exact fraction. Mutation: compare against the float array's own dtype max and it reports 0.0 — the defeated metric, indistinguishable from a plate with no clipping |
| A6 | Verdicts and reasons; reference selection | done | `test_a_well_with_no_accepted_square_is_inconclusive_throughout`, `test_an_unaddressed_timepoint_is_inconclusive_not_confirmed` |
| A6 | Close-out: README Analyze section, rendering reviewed, version | — | `done` | README "Nanowell arrays" section (segmentation lock, what Run refuses and what it does not check, legend colours); ARCHITECTURE §6.2i and file tree; version bumped |
| A6 | **Acquisition index → page of a member** | `pipeline/zstack.py:168-180` `ZSpec.held`/`page_of` · `pipeline/io.py:281,294` (own `plane_indices` → `with_kept`, `held.index`) · `review/data/zip_members.py:351-369` `_page_finder`/`_held_page` · `review/data/dataset_dims.py:198` `original_numbers` · `review/features/smfish/controller.py:122` · `review/features/image_browser/review_image/renderer.py:696` (`numbers.index(measured+1)`) · r8 `review/data/dataset_dims.measured_page` | P13 · P13 · P13/P17 · R16 · P13/P17 · P13/P17 · R8 | **DIFFER (read).** (a) Only `io.py` and `zip_members.py` consult the member's own `plane_indices` first; `ZSpec.page_of` alone does not. (b) For a plane that is not held: `ZSpec` raises "Plane N was not kept in this dataset. It holds planes 3 to 9"; `zip_members` raises "is not held by this file (it holds planes 3, 4, …)"; smfish and renderer silently keep the acquisition index as the page; r8's `measured_page` returns None. So on Segmentation and smFISH, a recorded plane that the file does not hold, or that lies past a shallower channel's depth, points the bar at a page that does not exist. R8 round 2 fixed this for the Playground only | `ZSpec.page_of`, plus a `pipeline.zstack.page_for(index, depth, own=None, kept=None) -> int | None` that the Review sites call | ~40 |

## The last commits on this branch

- 4af34356f Return row A4 to review with the findings of its first review answered.
- f04c2ad8b Test that the pre-flight strip and the report cover quote the uncorrected-frame sentence, and only then.
- 2f4bee958 State the uncorrected-frame record accurately in the manual, the architecture map and the docstrings.
- d9fb0032d Bump the FOV checkpoint schema so a field saved without the uncorrected record is measured again.
- 8ac0f7963 Record the flat-field a disabled channel loses in combined empty-well mode, and pin the record's threading, totals and process hand-off.
- 44f60cf9e Record which channels a run could not correct
- f9a76410a Write an uncomputed region area as NaN, not zero
- baedaa428 Name every argument the volume path is given
- 8a9704d72 Hold the segmented-FOV label per thread
- f70026f5c Correct the return annotation of the per-well group loop to its four values
- 2b54d6135 Add the code quality tracker and the scorecard script that measures it
- 52a4b1a97 Version 11.18.1 (#1452)
- 922fea54b Merge pull request #1452 from exzktly/claude/lane-selector-round-2
- 88fd75de6 CLAUDE.md: the lane times as measured on this branch
- 76f9568b3 Two whole-tree guards the narrower runs had not included

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
