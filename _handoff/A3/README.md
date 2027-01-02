# Hand-off for row A3

Built 2027-01-02T08:46:24Z from branch `claude/quality-a-pipeline` at `4af34356f4d205f4018e08b307f05d8693b409b4`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A3 | `qc_region_area` is written as `0.0` when it could not be computed |  | review | Built as ruled: `compute_region_areas` and the record writer give `NaN`, and `compute_qc_pass` already passes a `NaN` row, so no gate code changed. `tests/test_uncomputed_region_area_is_not_zero.py` failed before the fix with `AssertionError: an area that was not computed reads as {1: 0.0, 2: 0.0}`; its gate test passed before and after (it pins the unchanged behaviour). |
| A3 | Per-metric justification for "deviation from the plate implies artifact", and the split it produces | `done` | `field_quality.ACQUISITION_METRICS` / `BIOLOGICAL_METRICS`, justified in both module docstrings | three of six survived: focus, saturation, dynamic range. Nucleus count, median area and background are scored **within a well across its fields** and never plate-wide |
| A3 | Rotation from folded lattice angles, scale from pitch ratio, mirror mismatch | done | `test_a_mirrored_lattice_is_contradicted` (mutation: removing the mirror test fails it); rotation asserted 2.0° in the clean pair |
| A3 | Preflight: missing tiles, missing acquisition record, overlap smaller than a nanowell (with the seam-site count), no phase channel | `analyze/preflight.py` | `done` | `nanowell_input_report` in `analyze/nanowell_preflight.py`: missing record, tile missing from record / archive, unplaceable grid, overlap shorter than a nanowell with the seam-site count (mean over 8 lattice phases, capped at 5 estimates; 96 wells × 10 timepoints × 9 tiles measured 0.9 s, was 18 s). Phase check is the form's own Segmentation Error when auto-detect is off. Tested in `tests/test_nanowell_form.py` |
| A3 | **Kept depth per timepoint and per channel** (kept indices below the channel's own depth) | `datasets/validate/validate_compute.py:484` `_expected_depth` · `datasets/subset/raw_compute.py:202` (`by_channel`) | I13a · I11a | Agree (read) | `util/acquisition_record.timepoint_depth(meta, channel=None)`. A3 is the per-timepoint form of A1 | ~20 |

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
