# Hand-off for row C7

Built 2027-01-02T08:46:58Z from branch `claude/quality-c-shell` at `9d69c40b4cddf6f4a157c1f1059c90be3dfc35f1`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| C7 | `ui/phone_shell.py` recognises widgets by class and by duck type |  | review | claude/quality-c-shell: the shell has no `hasattr` and no `isinstance` against an app widget (guard `widget_probes` in `tests/test_phone_mode_stays_in_views.py`); `ControlBand` declares `declare_sheet_form`; `set_flow_spacing`, `RailNav.rowWidget`; one `_form_host`. Not done: `_handles_own_drag` still walks the MRO for `mouseMoveEvent`, because replacing it needs `declare_drag_owner` in three `review/features` widgets outside this batch. |
| C7 | Import Loose host: the same inference, **a different verdict**. Analyze applies a guess only when it is `confident` (a well *and* a channel slot), because it must name the channels it quantifies. This page only groups by well, and a single-channel plate carries a constant channel token so no channel slot can be placed — copying Analyze's rule would decline a layout that groups perfectly well. The rule lives in `import_loose_compute.detection_for_grouping`, pure and tested without the page | `done` | `datasets/import_loose/` | `tests/test_import_loose_schema_detect.py` — seven tests, four of them pressing the real button |
| C7 | Fluorescence when present: per-cell (existing) and per-site integrated and mean minus empty-site background; empty, not zero, at a timepoint without the channel | `pipeline/nanowell_measure.py` | `done` | `site_fluorescence`: background is the empty sites' median interior mean; integrated over a 6 px disk of +50 within 5 %; no image gives all `None`, no empty site gives `None`. Mutations caught: `None` as zero, background not subtracted |
| C7 | Review loads a pipeline-produced regular whole-volume dataset (audit gap 3): `run_main` on a stacked plate with `--z_volume_method linked` and `3d`, then Review's dataset loader and readers: the z block's `volume_method` and empty `fallbacks`, the volume columns' values (3d `[603, 363]` voxels; linked differs), `effective_mask.read_label_frame` per plane matching the CSV's ids, the volume columns offered | `tests/test_zstack_volume_review_load.py`; done at 1dbb7e5ec + d7e3c00ae: 8 tests (linked [595, 149] vs 3d [603, 363] voxels with every second plane kept, labels per acquisition plane match the CSV ids, the no-Z-step fallback record); found that Pipeline info showed no fallback, fixed with a Volume segmentation row in the approved words (was a strict xfail, now passes); mutations: page-as-plane, fallbacks dropped, methods swapped, row removed | — | done |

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
