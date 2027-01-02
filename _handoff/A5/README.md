# Hand-off for row A5

Built 2027-01-02T08:44:52Z from branch `claude/quality-a-remote` at `dfefe34d86bbe7a2d9cf95456d8c70746dd91ab9`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A5 | Remote shell scripts interpolate paths without quoting |  | review | Confirmed at every named site (`_log_would_delete`, upload verification, `_remote_file_size`, cache GC `listing_script`) and at more: the `glob_script` callers (CSV, finished-wells, tracking and nanowell listings), the hold log header, a `$VAR` scratch folder and the env name echoed by the conda guard. `tests/test_remote_scripts_quote_paths.py`, 15 of its 16 cases failing before the fix; remote lane 2245 passed, 57 skipped. An `ssh_alias` starting with `-` is refused. Review round at 8844fdd fixed: `release_batch`'s two listings quote the output folder, and `tests/test_remote_listings_are_quoted.py` holds every listing path in `services/` (red on those two sites first); `alias_refusal` is used by the loader (which leaves out only the bad entry), `write_remote`, the form, Test SSH and the bootstrap; the checkpoint probe reads a scratch folder by the export's rule; three listing scripts run in a local bash. |
| A5 | Extract a cohesive module from `services/remote_runner.py` to create headroom (§0.6) | `done` | `services/remote_conda.py` — how a command is built to run inside the remote's conda environment | one job asked in four places (single-run launch, batched driver, scheduler handoff, pre-flight probe) and needing the identical answer in all four: which env a host's `remote_python` resolves to, named or absolute prefix, what `conda run` argv that is, and the shell guard that proves it exists. 7326 → 7141, ratcheted down. Every name re-exported, so no call site and no test moved |
| A5 | Diagnosis: step, rotation / reflection, tile, scattered | done | step / symmetry / tile tests assert the diagnosis by name |
| A5 | A test that presses the real controls (enable → argv; plate format → argv; preview → worker started) — CLAUDE.md §7.6 | `tests/` | `done` | `tests/test_nanowell_form.py` and `tests/test_nanowell_form_review.py` press the checkbox, format combo, fields, Run validation and the Test detection button (§7.6); worker started and result drawn, failure surfaced, Run button recovers |
| A5 | **Depth of a dataset's first image member** | `pipeline/zstack_record.py:240` `first_member_depth` (`sorted(namelist())`; 1 on failure) · `services/input_resolution_service.py:255` `_archive_depth` (`infolist()` order, TIFF only; 0 on failure, None with no TIFF) · `review/data/dataset_dims.py:264` `_first_image_depth` (first well × channel through the Review repository) · `pipeline/capacity.py:153` `sample_image_planes` (the *largest* member) · `review/features/image_browser/playground/controller.py:455` `_loose_stack_depth` · i12a `datasets/core/dataset_paths.py` `_first_member_depth` (`namelist()` unsorted; None on failure) · `pipeline/zstack_record.py:333` `first_member_kept` (same walk) | P1 · P4 · R1 · S5 · P7 · I12a · P13 | **DIFFER (run).** An archive written GFP (5 pages) first, then BF (1 page): the run's `plate_depth` (`planes_total`) gives **1**, and Analyze's probe gives **5**. The run's block is mostly corrected afterwards by `recorded_depth` (`zstack_record.py:548`), so the effect is limited to the fallback path. Each site also signals a failure differently (1 / 0 / None) | `pipeline/zstack.first_image_member(zip_or_dir) -> (handle, name)`, plus one failure convention | ~40 |

## The last commits on this branch

- dfefe34d8 Set tracker row A5 to review with the evidence of its second round.
- 16e6aca2f Read a configured scratch folder in the checkpoint probe as the pipeline's export does.
- 85f68c7b7 Refuse an ssh alias that reads as an option everywhere it can be saved or used.
- 048733799 Quote the folder in the re-anchored well's listing, and guard every remote listing path.
- 8844fdd52 Require the experiment name in explode_ome_tiff instead of defaulting it to a constant.
- 547e90011 Quote every path the remote shell scripts interpolate, and refuse an ssh alias that reads as an option.
- 2b54d6135 Add the code quality tracker and the scorecard script that measures it
- 52a4b1a97 Version 11.18.1 (#1452)
- 922fea54b Merge pull request #1452 from exzktly/claude/lane-selector-round-2
- 88fd75de6 CLAUDE.md: the lane times as measured on this branch
- 76f9568b3 Two whole-tree guards the narrower runs had not included
- 23ab7e0e8 Close the lane selector tracker
- cf9bc6d24 A version set by hand has a run of its own, and it counts
- feb0db0f2 CI plan job: say what the fast lane really runs, keep each log line one line
- c27b9d193 Merge branch 'claude/lane-l3' into claude/lane-selector-round-2

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
