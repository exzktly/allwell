# Hand-off for row A1

Built 2027-01-02T08:46:22Z from branch `claude/quality-a-pipeline` at `4af34356f4d205f4018e08b307f05d8693b409b4`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A1 | Install `trackastra[ilp]==0.5.3`, `motile==0.4.0` on top of a real `allwell-cellpose` env (Python 3.10.14, conda's scipy and scikit-image already in place); record what pip changes | todo | from an empty env it adds about 300 MB (§3); needs a host |
| A1 | `process_image_group` hands its arguments to `process_volume_group` with `**locals()` |  | review | `process_image_group` names every argument and `**_not_used` is gone. `tests/test_volume_path_is_passed_every_argument.py` failed before the fix with `AssertionError: ['_not_used'] == []`; it asserts each value arrives as itself. The patched binding is listed in `BINDING_SEAMS`. |
| A1 | **Discriminative-power gate.** On real plates: does the focus metric separate a defocused field from an in-focus one by more than biology separates two legitimate wells? The section does not proceed if it does not. (The first draft's A1 measured metric *cost*, which a `laplace` on a 2048² array passes trivially — a gate that cannot fail, §0.9 broken in row 1.) | `blocked` | needs real plates | the measured separation, written into this row |
| A1 | Lattice residual image (image minus mean of its nearest-neighbour lattice shifts) | done | `test_nanowell_identity.py::test_the_square_is_told_from_its_neighbours_only_after_the_lattice_is_cancelled` |
| A1 | Nanowells section as its own mixin, Qt-free fields and validation beside it; extraction to pay for the `analyze/tab.py` hook (headroom 0) | `analyze/nanowell_section.py`, `analyze/domain/nanowell_fields.py` | `done` | `analyze/nanowell_section.py`, `analyze/domain/nanowell_fields.py`, `analyze/nanowell_preflight.py`; pinned by `tests/test_nanowell_form.py` and `tests/test_nanowell_form_review.py` (segmentation pinned to label-free while on and restored after; hydrate resets stale numbers and names an unknown format; mode disabled in a build with no label-free method). Mutation-proved: each of the six section mutations caught by an AssertionError |
| A1 | **Kept planes, normalised** ("a non-empty list of ints, else None") | `pipeline/zstack_record.py:310` `recorded_plane_kept` · `review/data/dataset_dims.py:191` `source_planes` · `review/features/nanowell/collect.py:527` · `services/input_resolution_service.py:245` · `datasets/subset/raw_compute.py:200` · `datasets/merge_plates/merge_plates_compute.py:351` · `util/acquisition_record.py:566` `_kept_depth` · `util/acquisition_record.py:642` (`merge_plate_records`, inline) · `review/domain/z_view.py:625` (`pipeline_info_z_rows`) · i12a `datasets/core/dataset_paths.py` `dataset_depth` | P13 · R16 · R11 · P5 · I11a · I12b · I12b · I12b · P13/P17 · I12a | **DIFFER (run).** Take a record whose timepoints agree on `z_plane_indices_kept=[2,4,6]` but state `z_planes` 11 and 12. A Concatenate of two cut datasets writes exactly this. `recorded_plane_kept` gives `(2,4,6)`, Nanowells gives `(2,4,6)`, and Analyze's `_record_z` gives kept `(2,4,6)`. Review's `source_planes` gives `(None, None)`, because it also requires `z_planes` to be an int. Segmentation, the smFISH page, the Scatter popup, the Image Table, and `frame_load.read_for_field`'s `kept` (line 621) therefore number pages 1–3 and map acquisition plane 4 to page 4, while the run and Nanowells map it to page 1. The other sites also normalise differently: `recorded_plane_kept` refuses non-int entries, while `input_resolution`/Nanowells cast with `int()` | `util/acquisition_record.dataset_z` returns `kept` (tuple or None) and `kept_depth`; `source_planes` takes `total` separately and may be None | ~60 lines over 10 sites |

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
