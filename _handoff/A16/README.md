# Hand-off for row A16

Built 2027-01-02T08:47:20Z from branch `claude/quality-a-datasets` at `fb323611eb1791ab903225c7cb1c1b2f364d4423`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A16 | Subset copies the source plate's `field_quality` totals without narrowing them to the wells it keeps | A4 | review | Reproduced at `2982cda70` through `execute_plan`: keeping 2 of 6 wells wrote 12 of 12 fields across 6 wells, 6 uncorrected DAPI frames, and Review scored all 6 wells. `field_quality_record.narrow_block` now cuts the block to the kept wells, timepoints and fields; one with no per-field entries keeps no totals and says `NOT NARROWED`. Pinned by `tests/test_subset_field_quality.py`. Fix round after review of `cb89e5697`: a part-measured well left with no field is no longer reported as analysed before field quality was recorded, its missing count is what the kept images lack (else called an upper bound), and the subset warns of notes, kept uncorrected frames and partly measured wells. Data checked: the inputs are synthetic sidecars built by the tests, whose field-quality blocks were read back before and after (no public dataset bears on it), 2026-12-31. |
| A16 | **`Field_Pass` consults `dataset.fov_integrity` and refuses on a degenerate-FOV well** | `done` | `review/data/field_quality_cache.py` | The refusal is per well and is **named on screen**, because a well silently exempt from a filter and a well that passed it look identical in a plot. Mutation: `skip = set()` and `test_a_well_whose_fov_labels_are_untrusted_is_refused_not_joined` fails |
| A16 | **"N Z-plane(s)" plural** | `util/acquisition_record.py:562` `_planes_phrase` (public `planes_phrase` on i12a) · `datasets/validate/validate_compute.py:504` `_planes_noun` · `:1529` `_plane_count` ("plane") · `datasets/merge_plates/merge_plates_compute.py:356` (inline; removed on i12a) · `datasets/ome_import/ome_import_compute.py:802` `z_planes_phrase` · `pipeline/explode_common.py:509` · `datasets/import_loose/import_loose_compute.py:229` `_depth_phrase` · run-log notes with a literal "(s)": `pipeline/ome_explode.py:1389`, `pipeline/nd2_explode.py:250`, `pipeline/czi_read.py:1480-1489`, `pipeline/czi_set.py:244` | I12b · I13a · I8 · I12b · I4 · I6 · I7 · I4 · I2 · I3 · I6 | DIFFER in wording only (read): the converters' logs write "11 Z-plane(s)"; everything else pluralises properly. The three converter run-log notes (`{depth} Z-plane(s) {'kept' if … else 'max-projected'}`) are one clause written three times | `planes_phrase(count, shallowest=None)` in `util/acquisition_record`, plus one `explode_common.z_log_note` | ~30 |

## The last commits on this branch

- fb323611e Test that a run keeps a field-quality note when it is all the block holds
- 266498b84 Leave the fetched sidecar alone when the merge changes neither wells nor notes
- d23e95fd3 Keep field-quality records true through concatenate, merge and subset
- cb89e5697 Move Merge plates' field-quality join into its own function
- 5b0b5df7d Record in the tracker what data rows A15 and A16 were checked against
- 1f4dc9401 Cut a subset's field-quality record to the wells, timepoints and fields kept
- 8cbfa6ea4 Combine both datasets' field-quality records in Concatenate and Merge plates
- 2982cda70 Merge the a-pipeline batch of the quality tracker: rows A1, A3, A4, A6 and A7
- 7a4a85d8c Merge the c-tools batch of the quality tracker: rows C10, C11 and C13
- 91bbbe872 Merge the B1c sweep of the quality tracker: getattr defaults on declared fields in review/features
- da46c2d12 Add tracker rows A18 to A22, C23 and C24 for gaps found by fix rounds and reviews
- 52de00b06 Merge the c-tools batch of the quality tracker: rows C10, C11 and C13
- b7d79e7c6 Test what the review's mutations left unheld, and record the rows' figures.
- 1b25a881f Record the user's ruling on tracker row A17
- d0d4558b4 Keep queueing to the tools that can queue, and hold the typed stop with guards.

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
