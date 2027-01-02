# Hand-off for row C6

Built 2027-01-02T08:46:56Z from branch `claude/quality-c-shell` at `9d69c40b4cddf6f4a157c1f1059c90be3dfc35f1`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| C6 | `widgets/run_dashboard.py` is Analyze's run state machine |  | review | claude/quality-c-shell: widget moved to `analyze/run_dashboard.py`, per-well state to the Qt-free `analyze/domain/run_wells.py` (`Well`, `RunWells`, `Reanchor`, `Tone`); `tests/test_run_wells.py`, two new cases in `tests/test_run_dashboard.py`. Not done: sharing the identical `set_wells` of the Concatenate and Import Loose dashboards (`datasets/` belongs to batch c-tools), and three docstrings in `datasets/` and `analyze/progress.py` still name `widgets.run_dashboard`. |
| C6 | Analyze host: the button calls **the same scan browsing calls**, so the two cannot disagree. Left synchronous to match it — the scan is capped at 400 sampled names, and giving the button a worker the browse path does not have would be two behaviours, not one | `done` | `analyze/schema_section.py` | `test_the_browse_path_writes_the_same_readout_as_the_button` |
| C6 | Per-cell records through the existing quantification, plus address and well-frame columns | `pipeline/nanowell_measure.py` | `done` | `cell_table`: site, address (`None` kept as `None`), well-frame position from the tile origin, area, mean intensity. The 'existing quantification' columns are not wired in (that is the pipeline integration, later); this is the record builder. Mutations caught: origin dropped, `None` address as 0 |
| C6 | The real tracking linker runs somewhere (audit gap 2): every real-Trackastra test (`test_track_step.py` real cases, `test_zstack_tracking_link.py` Z-apart case, `test_zstack_public_tracking.py`) skips in CI and in this container. Run them here in a separate tracking interpreter (`ALLWELL_TRACK_PYTHON`, never the test venv) with the weights fetched, record the results and give the public tracking tests a pinned floor; whether CI gains a job with Torch and the weights is Q158 | `tests/test_zstack_public_tracking.py`, `.github/workflows/` | C5; done here at the commit below: a tracking interpreter at /root/.allwell-track-venv (Torch 2.4.1 CPU, trackastra[ilp] 0.5.3, motile 0.4.0, both models' weights) ran every real-linker test (214 passed; the 4 in-process ones need Torch in the test venv and skip); it found the public volume case refusing to track (the test gave no voxel size, fixed in c6d with a fast-lane guard); the short public runs now assert floors under their measured scores (max: 31/48 matched, links 15/37, 15/15 correct; volume: 48/48, 35/37, 35/35); mutation: linker ids ignored, both fail their floors. Whether CI runs them is Q158 | done |

## The last commits on this branch

- 9d69c40b4 Test the run wells' transitions and the held toast, and remove what nothing reaches
- a02f0486d Read the remaining agent tool defaults from the protocol, and widen the guard that holds them
- 7261e406d Drop the phone shell's spacing roster entry, which the flow-spacing call replaced.
- aee715bbd Record what c-shell left of C8 and C19 in the quality tracker.
- 82a700f9f Cover the two window launches and report a detach failure cleanly.
- 5362efe48 Write each agent tool default once, in the protocol, and the detach keywords in one helper.
- 9af73a629 Remove the guards for an optional matplotlib from PlotCard and MplToolbar.
- 22186b46e Move the run dashboard into the Analyze pane and its per-well state into a Qt-free module.
- 1240346c2 Have the phone shell ask widgets what they declare instead of testing their class or duck-typing them.
- 200bdc61e Give allwell.py public calls for the toast, figure export and mode bar instead of reaching into private members.
- 7ca00aaf4 Cut the quality tracker's waiting: builders test what they touched, sweeps are scripted, and two batches get sessions of their own
- 67338fcd5 Let the backup loop save a transcript that names a host under a reserved example domain
- 991012571 Record in the quality tracker what the first review found, so later briefs name it
- 0ba874268 Give each session's test records a branch of their own, and recognise a live backup loop by its command line
- d4c01891e Start the backup loop from the session-start hook, so a container restart brings it back

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
