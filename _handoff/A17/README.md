# Hand-off for row A17

Built 2027-01-02T08:44:33Z from branch `claude/quality-a17` at `e73608d47eef86730d70d15ffd94909e0f009d06`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A17 | With flat-field and background both `empty_well` and nothing disabled, the fluorescence frames given to the seeded watershed and to Cellpose are raw, and nothing records it | A4 | review | Reproduced first on an unevenly lit synthetic 128×128 plate with nine cells (StarDist stood in for; the watershed real): in combined mode the returned frames equalled the raw input, and the seeded-watershed outlines differed from a flat-field-only run by 756 of 16,384 label pixels (same 9 cells; 4,725 against 5,481 cell pixels; three cells 364, 361 and 346 px against 609), so area, every intensity column, region area, focus and the shape columns differed. After the fix: 0 pixels. Cellpose is not installed, so it was not run; its nuclei-channel image is checked by stubbing the model call. `_correct_image_group` returns the flat-fielded frames in combined mode and corrects the saved images from the unmodified raw. A missing field for a frame segmentation reads, the segmentation channel's included in either mode, is `segmentation_unflatfielded`; A4's disabled-step case keeps `segmentation_input`, so no stored record changes meaning. `qc_options.segmentation_frames_flatfielded` is written only while true of every well with output in the folder: carried from a sidecar that had it or set for an empty folder before the run, otherwise added at its end if the run rewrote every such well whole (`test_the_command_line_states_the_claim_only_once_every_well_was_measured_again`, `test_a_run_killed_part_way_leaves_no_untrue_claim`). A forced run that was stopped and then finished without force leaves it out although it may by then be true. The remote fetch, Merge plates and Concatenate follow the same rule. Checkpoint schema 4. `tests/test_combined_mode_flatfields_segmentation_input.py` pins it; its first form passed against the old behaviour and documented the difference. |
| A17 | Register the projector in `registry.py` (the one module allowed to import a feature) | `done` | `registry._register_cache_projectors`, fourth in the list | `load_and_project` runs the list without naming anything, so the projector is reached the same way the other three are. `test_feature_removal.py` and `test_feature_profile.py` green |
| A17 | **Ordinal "2nd"** | `pipeline/explode_common.py:186` `_ordinal_suffix` (pre-existing) · `pipeline/zstack_record.py:125` · `review/features/home/collect.py:744` · `datasets/subset/subset_compute.py:265` | — · P9 · P5 · I11b | Agree (`10≤n%100≤20` and `{11,12,13}` give the same suffix for every n) | `util/` (an ordinal helper next to the text helpers) | ~12 |

## The last commits on this branch

- e73608d47 Keep the mark's failure message off the per-well marker roster, and expect the nuclear record
- 00b3de279 Read the host's flat-fielded claim before scanning the local output
- ba35f8d77 Claim flat-fielded segmentation frames only when true of every well in the folder
- 3a1b486ba Describe the remote sidecar restore as it is called, in ARCHITECTURE
- d944076c3 Pass the remote run to restore_prior_blocks, keeping remote_fetch within its line budget
- c9e327d52 Test which frames are recorded as segmentation input, and set tracker row A17 to review
- 2d37e8585 Flat-field the frames given to segmentation in combined empty-well mode
- b7e956b4c Record that combined empty-well mode hands raw frames to the seeded watershed
- 2982cda70 Merge the a-pipeline batch of the quality tracker: rows A1, A3, A4, A6 and A7
- 7a4a85d8c Merge the c-tools batch of the quality tracker: rows C10, C11 and C13
- 91bbbe872 Merge the B1c sweep of the quality tracker: getattr defaults on declared fields in review/features
- da46c2d12 Add tracker rows A18 to A22, C23 and C24 for gaps found by fix rounds and reviews
- 52de00b06 Merge the c-tools batch of the quality tracker: rows C10, C11 and C13
- b7d79e7c6 Test what the review's mutations left unheld, and record the rows' figures.
- 1b25a881f Record the user's ruling on tracker row A17

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
