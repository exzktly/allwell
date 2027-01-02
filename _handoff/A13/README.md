# Hand-off for row A13

Built 2027-01-02T08:44:26Z from branch `claude/quality-a-tests` at `4148a1a1bbe13ff74bcc0b9f86b0b5086344b4b2`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A13 | `tests/test_home_plate_colors.py` builds a widget with no `QApplication`, so it aborts its worker when it runs first |  | review | Reproduced at `91bbbe872`: `scripts/test.sh tests/test_home_plate_colors.py` three times gave 5 failed, 12 passed each time (the five are one crash repeated); after the fix 13 passed, three times. A syntax-tree scan followed by running each of its 103 candidates alone found 10 other such tests, in 8 other files, which crashed in the same way; all 11 now take `qapp` and pass alone. No guard: deciding from the syntax tree gave 103 candidates of which 92 build no widget. The scan follows calls through imported names only, so a widget built by a method on an object is not covered. |
| A13 | `merge_plates`: both blocks added, **and the guard that roster never had** | `done` | `merge_plates_compute.py`, `tests/test_sidecar_blocks_are_merge_rostered.py` | stated against the `*_BLOCK` constants the pipeline declares, not against a second hand-written list (§3). Mutation on HEAD — remove `field_quality` from the roster and the parametrised case fails |
| A13 | **A Z setting in words** (handling + range + stride, and "earlier version" for page 0) | `pipeline/zstack_record.py:129` `setting_words` · `review/features/home/collect.py:708` `_measured_on_row` (Home receipt) · `review/domain/z_view.py:576` `_measured_on_row` (Home ▸ Pipeline info) · `datasets/subset/subset_compute.py:271` `analysed_plane_refusal` · `datasets/core/dataset_paths.py:608/627` `z_measurement_phrase`/`_description` · `analyze/z_stack_section.py:297` `_z_folded_summary` | P9 · P5 · R12 · I11b · I8 · P5 | **DIFFER (run).** Two rows both labelled "Measured on", for the same block: a plane run reads `One plane (plane 6)` against `Plane 6`; a volume run reads `volume` against `Whole volume (3-D)`; a max over planes 3–9 every 2nd reads `Max projection · planes 3 to 9, every 2nd` against `Max projection`; a dataset projected at import reads *(no row)* against `max projection at import (11 planes)`. `setting_words` gives `Best-focus plane of planes 3 to 9, every 2nd plane` while the Subset refusal gives `the best-focus plane of planes 3 to 9, every 2nd`. The page-0 wells are named with `PAGE0_WELLS_NAMED` in both `dataset_paths.z_measurement_description` and `subset_compute` (two copies) | `pipeline/zstack_record.setting_words` (with volume), and one "named page-0 wells" helper; the Home receipt row calls Pipeline info's | ~70 |

## The last commits on this branch

- 4148a1a1b Delete a dashboard with its last reference, not at the next collection (tracker A14)
- 75ec6e68f Give the eleven tests that build a widget the application fixture (tracker A13)
- 91bbbe872 Merge the B1c sweep of the quality tracker: getattr defaults on declared fields in review/features
- da46c2d12 Add tracker rows A18 to A22, C23 and C24 for gaps found by fix rounds and reviews
- 1b25a881f Record the user's ruling on tracker row A17
- e73b34dd0 Add tracker rows A15 to A17, and narrow the tool-default guard's None exemption
- 8351eccab Merge the c-shell batch of the quality tracker: rows C6, C7, C19, C20 and part of C8
- 49e1a0668 Close the review's follow-ups to the declared-field conversion
- 0a9e36fd4 Bring the quality tracker up to date: three new rows, the C8 batch and where each batch stands
- 9d69c40b4 Test the run wells' transitions and the held toast, and remove what nothing reaches
- a02f0486d Read the remaining agent tool defaults from the protocol, and widen the guard that holds them
- 15691a954 Add the unquoted rsync remote path to the quality tracker as row A11
- 4ac8adbb0 Record in the quality tracker what the second review of row A5 found
- d7d82ef67 Move tracker row B1c to review with its measured counts
- d1d84dba5 Give the Z-stack, scatter, tracking and shortfall stand-ins their declared fields

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
