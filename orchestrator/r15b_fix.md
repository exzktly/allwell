# R15b round 2 fixes (review REJECT of zstack/r15b 104e015e6)

First merge origin/claude/kind-hypatia-zqnzam (now at 220785630 or later).

1. Blocking: the Plotting band line, the saved-plot note (saved_plots/collect.py) and the per-cell CSV export header
   must carry the clause only for the wells the figure draws, as R15 Change 4 and §6.16 say: a figure including an
   earlier-version well says so; a figure of re-run wells only shows nothing. The source of "wells a figure draws" is
   review/data/data_loading.plot_group_well_lists(ctx) (its docstring: decided there and nowhere else; the per-cell
   export already uses it via export/cell_scope_compute.plotted_wells). Call mixed_line / the clause with those
   wells. refresh_z_line (observation_band.py ~159) currently runs only on load and leaf switch: also refresh when
   the well selection or group visibility changes (find the existing signal the plots redraw on). Heat Map and
   Nanowells draw wells by other rules: for those leaves use the dataset-wide clause and say so in a comment.
   Tests: fixture with A02, B03 old; a figure of {A01, A03} -> no clause on band, saved note and CSV header; a figure
   including A02 -> "1 well on plane 1 (earlier version)". Drive the saved note through saved_plots/collect.py's
   capture, not build_summary by hand.
2. Docs: ARCHITECTURE and README name all four surfaces (Pipeline info, band, saved note, per-cell CSV header).

ALLWELL_TEST_WORKERS=1: test_zstack_mixed_wells.py, test_zstack_pipeline_info.py, test_zstack_plot_note.py,
test_saved_plots.py, test_cell_export_round_trip.py (-m ""), guard family, ruff. Commit on zstack/r15b, push it,
hand back.
