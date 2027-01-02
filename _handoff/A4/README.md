# Hand-off for row A4

Built 2027-01-02T08:46:27Z from branch `claude/quality-a-pipeline` at `4af34356f4d205f4018e08b307f05d8693b409b4`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A4 | A frame whose flat-field is missing is saved as if corrected |  | review | Built as ruled: `pipeline/correction_shortfall.py` warns once per kind and channel per process and adds `uncorrected` to each field's quality record; `pipeline_info.json` totals it under `field_quality.uncorrected`. `test_a_correction_the_run_could_not_apply_is_named_in_pipeline_info` failed before the fix with `AssertionError: GFP was written uncorrected twice and the record says None`. A combined `empty_well` run also records the flat-field a channel with its background step disabled does not get (`test_a_disabled_top_hat_in_combined_mode_leaves_the_flatfield_unapplied_and_says_so`, failed first with `assert None == {'flatfield': {'GFP': 3}}`); which correction applies there is unchanged. The FOV checkpoint schema is 3, so fields saved by an older build are reprocessed once on resume. Not covered: `fft_bandpass` with no usable cutoff and `fov_median` / `robust_mesh` with no finite pixels warn per frame, name no channel and are not in the record, because they use no field. |
| A4 | Extract a cohesive module from `process_microscopy.py` | `done` | `pipeline/stardist_cache.py` — the pkg_resources shim, Keras cache lookup, cross-process download lock, dead-holder reclaim and corrupt-cache purge | 4048 → 3828, budget ratcheted down. Two module constants could not follow the re-export (a re-export is a binding); the recovery tests now patch the module that owns them |
| A4 | Address test: distance and nearest-address, tolerance 0.25 pitch | done | mutation `if d > TOLERANCE_PITCHES or landed != a` → `if False` fails the step, all four hexagonal symmetry cases, the square-lattice turn and the audit test |
| A4 | Test detection preview in a worker: montage, labelled sites, occluded / clipped / fused marks, origin method, measured overlap, sample crops with segmentation | `analyze/nanowell_preview.py` | `done` | `analyze/nanowell_preview.py` + Qt-free `pipeline/nanowell_preview.py`; worker owned by a module-level set until it finishes (a window closed mid-run cannot abort the process), marks in continuous µm/scale coordinates, theme-token colours, capped pixmap, Fit follows the window, window reloads on reopen. Tested in `tests/test_nanowell_preview.py`, `tests/test_nanowell_form.py`, `tests/test_nanowell_form_review.py` |
| A4 | **TIFF header** (rows, columns, dtype, depth) | `pipeline/tracking.py:510` `_header` (`page.shape`) · `pipeline/tracking.py:620` `_raw_header` (`page.shape`) · **`pipeline/tracking.py:580` (dtype only, inside `_read_raw_plane`)** · `pipeline/nanowell_task.py:375` (`imagelength`) · `review/features/nanowell/full_montage_compute.py:144` (`imagelength`) | pre-existing (`_header`) · K0 · K0 · H7 · H7 | **DIFFER (run).** On a planar-RGB page `(3,16,20)`, `tracking._header` gives `(3,16,20)` and `_tile_shape` gives `(16,20)` | `pipeline/zstack.stack_header(data) -> (rows, cols, dtype, depth)` | ~35 |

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
