# Hand-off for row C8

Built 2027-01-02T08:47:01Z from branch `claude/quality-c-shell` at `9d69c40b4cddf6f4a157c1f1059c90be3dfc35f1`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| C8 | `allwell.py` reaches into the panes' private attributes |  | open | Partly done on claude/quality-c-shell. Made public: Toast.hold_opaque(); figure export goes through card.toolbar.save(); the popup-widener flag is aw_popup_widened; _sync_mode_bar is sync_mode_bar (tests/test_export_active_figure.py, tests/test_mode_bar_collapse.py). Not done: about 88 private reads remain in allwell.py, because they need public members (and the hand-off method and dataset-loaded signal) in review/runtime_app.py and analyze/tab.py, which another worker finishes later. _nb has test users. |
| C8 | Refusal wording for each refusal, surfaced rather than swallowed | `done` | both hosts — empty field, unreadable folder, no layout detected, and (Import Loose only) a layout with no well slot. Each is styled as a problem so a refusal cannot read as a quieter success, and each states that the schema below is unchanged | `test_an_empty_input_field_is_answered_rather_than_scanned`, `test_a_folder_with_no_detectable_layout_says_so_and_changes_nothing` |
| C8 | Per-site record for every state in §3.5. Test: an empty site (0) and an occluded site (empty) can never be confused | `pipeline/nanowell_measure.py` | `done` | `site_state`: occluded and clipped carry `n_cells=None` and `confluence=None` whatever was passed; empty is `0` and `0.0`; a seen site with no count is `None`; partial visibility and unaddressed keep their metrics. Mutations caught: occluded and clipped keeping the count; the no-count case turned into a crash |
| C8 | Nanowell whole volume: linked (stitched) and 3-D are told apart end to end (audit gap 4): the nanowell e2e run's stand-in sits at `pipeline.cellpose.segment_volume` and behaves differently for `native_3d` True and False, so `--z_volume_method linked` and `3d` give different counts on the P1/P2 and leaning cells; `pipeline_info` records `z.volume_method`, and a run with no Z step records the `3d` to `linked` fallback | `tests/test_zstack_nanowell_volume_run.py`; done at zstack/c8 (merged): the stand-in at pipeline.cellpose.segment_volume labels in 3-D for native_3d and stitches 2-D planes with the app's link_planes otherwise (refusing native 3-D with no scale, as Cellpose does); linked and 3d counts differ exactly (seam 3 vs 1, leaning 5 vs 1), z.volume_method and the no-Z-step fallback asserted; mutations: native_3d forced True, fallback dropped, method left 3d after the fallback | — | done |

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
