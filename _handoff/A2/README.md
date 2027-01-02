# Hand-off for row A2

Built 2027-01-02T08:45:33Z from branch `claude/quality-a-review` at `8dc79b98ec7740a5399a3f92f2348ab915e60f3c`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A2 | Six curation loads share one `try`, so one failure skips the rest unseen |  | review | Confirmed: a failing `load("cell_overrides")` left saved cells, field exclusions and triage unread with nothing on screen, and a corrupt file never raised at all because each loader caught its own read error. Loaders now answer `False` for a file or section that is there and unreadable; the previous dataset's QC thresholds and saved cells are reset before the wells open; one `Restored with N setting(s) missing: …` line and toast covers curation and saved-view gaps and is posted again after the load's gating pass; a load that raises hides its bar and says so. Pinned by `tests/test_a_dataset_load_that_fails_part_way.py` with real corrupt files; each new branch was broken by hand and a test died. |
| A2 | Fix the normaliser | `done`, then **superseded** | `pipeline/field_quality.edge_focus` (`focus_score` is deleted — see §D.2-2 and row D5) | The normalised Tenengrad this row shipped was measured on the axis it was fixed for and was sound there: gain 0.25/1/4 → 27.34/27.47/27.48; pedestal 0/100/1000 → 27.48/27.47/27.43; cell count 20→600 → 27.37–27.55 (**1.4 %**); defocus σ 0/1/2/4 → 27.47/19.60/10.43/4.19; across three seeds at five cell counts, sharp (27.27–27.64) and σ=2 (10.16–11.84) **do not overlap**. The rejected `var(laplace)/mean²` spans 30× on gain, 707× on pedestal and 6.7× on cell count alone. What this row never measured is nucleus **size**, where the same statistic moves 7.8× against a 3.7× defocus signal (§D.2-1) — which is what deleted it |
| A2 | Square registration: NCC of the reference's residual patch, turned and scaled, over the other's residual; peak, margin, surface | done | `test_a_moved_and_turned_plate_with_moved_cells_is_confirmed`, `test_a_plate_moved_two_pitches_is_still_found` |
| A2 | Run-spec wiring, tested through `analyze.run_spec._collect_run_spec` down to the argv | `analyze/run_spec.py` | `done` | `tests/test_nanowell_form.py` drives the checkbox and fields to `build_pipeline_args` and the sidecar round trip; `tests/test_analyze_job_edit.py` carries the six option keys. Found and fixed on the way: `square_edge_deg` was never passed to `check_orientation` (a dead setting), and the occlusion / clipping thresholds were not settings at all; both now flow form → argv → `site_state` / `check_orientation`, pinned by `tests/test_nanowell_form_settings.py` |
| A2 | **"Some timepoint is cut, but no one list describes the dataset"** | `pipeline/zstack_record.py:363` `recorded_planes_differ` · `services/input_resolution_service.py:248` (`subset` flag → Analyze's `z_kept_unknown`) | P13/P17 · P5 | Agree (read) | `dataset_z(...)["kept_differs"]` | ~10 |

## The last commits on this branch

- 8dc79b98e Record in the tracker what row A2 now does about unreadable files.
- 4e4f00ae5 Assert that the arriving dataset's view gaps go to the loader, which says them with its own.
- 7a2b76575 Drop a section-type check the loader's first read of the section already makes.
- 7b83f21b8 Cover the reset of the last dataset's QC thresholds when the new ones are never read.
- 648ea6123 Cover each branch of the load's report with a test that fails without it.
- 8a8c2064d Name every saved layer a load could not restore, and carry nothing of the last dataset over.
- 276a8f0b1 Cover the docstring guard's clean case and the real app's load report.
- fdd73c6fe Load each curation layer on its own, and name the ones that fail.
- f7ad97952 Close the load's progress scope on every path.
- dffad572a Move the displaced docstrings back to the first statement, and guard the rule.
- 2b54d6135 Add the code quality tracker and the scorecard script that measures it
- 52a4b1a97 Version 11.18.1 (#1452)
- 922fea54b Merge pull request #1452 from exzktly/claude/lane-selector-round-2
- 88fd75de6 CLAUDE.md: the lane times as measured on this branch
- 76f9568b3 Two whole-tree guards the narrower runs had not included

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
