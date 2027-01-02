# Hand-off for row A15

Built 2027-01-02T08:47:17Z from branch `claude/quality-a-datasets` at `fb323611eb1791ab903225c7cb1c1b2f364d4423`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A15 | Concatenate drops or misreports the uncorrected-frames record (`field_quality`) of the second dataset | A4 | review | Reproduced at `2982cda70`: a block only in dataset 2 was absent; a clean dataset 1 with an uncorrected dataset 2 read with no shortfall; Merge plates kept dataset 1's block (silent when only dataset 1 had one). `field_quality_record.combine_blocks` now adds both blocks for Concatenate and Merge plates and names a dataset with no usable record in `record_notes`; both tools warn. Pinned by `tests/test_concatenate_field_quality.py`. Fix round after review of `cb89e5697`: each block is cut to the wells and timepoints its dataset holds before combining (a stale well erased the other plate's uncorrected frames); notes state what they cover and are retired once measured or cut; Merge plates tags each field's plate and Review scores plate-relative metrics within it (48/12 wells at focus 0.43/0.36 flag 0/0, one soft field per plate 1/1); the status line no longer reads clean over gaps. Data checked: the inputs are synthetic sidecars built by the tests, whose field-quality blocks were read back before and after (no public dataset bears on it), 2026-12-31. |
| A15 | `review/domain/field_quality_scores.py` — the split scoring and its refusals | `done` | new module | 16 tests. **The headline test initially passed against the mutation it exists to catch**: every control field reported exactly 300 nuclei, so the pooled MAD was zero and a plate-wide scorer *refused* rather than flagging. The fixture now varies every metric and asserts its own premise first |
| A15 | **A plane list as text** | `pipeline/zstack.py:82` `numbers_text` · `datasets/subset/raw_compute.py:210` `_plane_words` · `datasets/validate/validate_compute.py:1519` `_planes_text` · `datasets/subset/apply_raw.py:137` `zstack_planes` · `review/domain/z_view.py:138` `_subset_text` · `pipeline/explode_common.py:363` `kept_planes_note` (truncates after 4) · `analyze/z_stack_section.py:66` `planes_readout` (truncates at `_READOUT_LIST_MAX`) · `util/acquisition_record.py:165` · `review/data/zip_members.py:367` | P13 · I11a · I8 · I11a · R7 · I10b · P17 · I10b · P13/P17 | **DIFFER (run).** For indices [2,3]: `3, 4` / `planes 3 to 4` / `planes 3 to 4` / `planes 3, 4` / `planes 3–4` (en dash). For [2,3,4]: `zstack_planes` gives `planes 3, 4, 5`, the rest give a range. For [0,2]: `_subset_text` gives `max of 2 of 11 planes` (it never names the planes) | `numbers_text(indices, *, noun=False, limit=None)` | ~40 |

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
