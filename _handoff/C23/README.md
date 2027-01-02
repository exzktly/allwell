# Hand-off for row C23

Built 2027-01-02T08:47:34Z from branch `claude/quality-a21` at `17db7d9860579db71b4ccac11da4830e0f8277e4`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| C23 | The tracking editor decides a refused save by `startswith("Not saved")` | C11 | review | `is_refusal` is gone: `EditorTools._report` marks the save chip for an `Outcome` that is not `ok`, at the four sites that refused or failed a save; a Redo that is written clears it, and a refused Redo leaves it as it was (`tests/test_tracking_editor_header.py`). The queue journals the jobs `JobQueue._repair_after_load` found stored as *running* (`interrupted_by_restart`; `tests/test_recipe_journal.py`). Also converted: the montage frame's note about missing tiles (`MontageSource.tiles_without_image`), the Cell Inspector's *no longer in the segmentation* (`cell_crop.NotInMaskText`), the omnibus left out under three groups (`Omnibus.too_few_groups`), and both readers of the scheduler's *allocation granted* line (`ALLOCATION_GRANTED`); `tests/test_outcomes_are_not_read_from_sentences.py`, `tests/test_cell_inspector_app.py`, `tests/test_stats_report_blocks.py`, `tests/test_agent_connection.py`. Still read from a sentence, none of them a save: `analyze/run_problems.py::_numeric_section` (`startswith` on the field label picks the form section; the messages come from six builders in `analyze/domain/fields.py`, each of which would have to return its section with its text); `review/features/nanowell/_array_key.py` (`'baseline: '` / `'baseline '` on an exclusion reason), `distribution_compute.py` (the same, and `'Fixed cohort'` in the figure's alerts), `identity_compute.py` (`'fewer than two'`), `qc_compute.py::_addresses_agree` and `full_montage_compute.py` (`'The anchor set by hand'`), the last three reading reasons the pipeline stored as text in `pipeline_info.json`; `array_compute.py` (the tone of lines the same function builds), `controller.py` (`_STATS_NOTES`), `rare_export_compute.py` (`'p capped'`, `'it needs '`, `'beta-binomial'`, the undefined-statistic reason); `review/domain/plate_map.py` (`named_by.startswith('the title above')`, a description the same module wrote); `review/domain/z_view.py` (`used.startswith('all ')`, the words of the recorded plane count); `datasets/job_queue/row.py` (a prefix only to avoid writing *Failed* or *Cancelled* twice); `review/features/agent/compare.py` (`endswith(NOT_ON)`, its own constant), `suggest_cutoff.py` (capitalisation only); `review/features/scatter/collect.py` (axis titles); `analyze/z_volume_rule.py` (`UNEVEN_KEPT_PLANES`, a reason from `util/acquisition_record.py`) and `analyze/domain/run_wells.py` (the note it wrote itself). Prefixes of codes, ids, column names, file names and paths are not listed. |

## The last commits on this branch

- 17db7d986 Merge the gating batch into batch a21
- 4efc95930 Merge the integration branch into the gating batch
- 4dffeee94 Merge batches a12, a17 and a-review of the quality tracker
- af89925d6 Add tracker rows A27 and A28 from the review of the gating batch
- d94e15326 Close the review's findings on the typed save and the text-decided outcomes
- 10c231bf8 A25: quitting with a thread still running ends the process, not aborts it
- 59598ef78 A24: a cancelled gating pass writes nothing after its cancel
- 707ce36a4 Name saved selections in the load report, and bring two tests up to the merged batches
- f62893a00 Record batch a21's first review and the start of a-gating in the tracker
- 177d23907 Decide a refused track save and an interrupted job without reading their messages
- 58f480f73 Return a typed result from the save to Saved Plots
- 9770207e1 Add tracker rows A25 and A26, and record that A24 is reproduced
- 08c770df5 trial: a-review-r5
- 8bb6d7370 trial: a17-r3
- bfd0a5484 trial: a12

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
