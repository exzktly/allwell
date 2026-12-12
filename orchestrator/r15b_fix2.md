# R15b round 3 (tests only; review REJECT of zstack/r15b 1b22fac6c — behaviour correct, wiring unguarded)

Each of these edits currently leaves every row test green; add a test that fails on each (watch it fail, then undo):
1. `review/core/plotting_band.py:256` selection_changed -> refresh_z_line replaced with `pass`.
2. `review/core/selection_controller.py:1642-1646` refresh_z_line call in note_group_visibility_changed replaced with `pass`.
3. `review/core/observation_band.py:161` `refresh_z_line(ctx, title)` -> `refresh_z_line(ctx)`.
4. `review/features/saved_plots/collect.py:69` `figure_wells(ctx, tab)` -> `figure_wells(ctx)`.
Shape (the reviewer ran this probe and it passed on 1b22fac6c): on `shell_ctx`, `build_z_line` with a z block
marking A02 in page0_wells; select {A01}, emit ctx.bus.selection_changed -> no clause; select {A01, A02}, emit ->
'; 1 well on plane 1 (earlier version)'; two groups, hide A02's, drive `rebuild_all(ctx, invalidate=False)` ->
clause gone. `observation_band.refresh(ctx, "Heat Map")` with only re-run wells selected -> dataset-wide clause,
`refresh(ctx, "Bar Plots")` -> none. `capture_params(ctx, "Nanowells")` with a re-run-only selection ->
dataset-wide clause.
5. Liveness: a test that every DATASET_WIDE_LEAVES entry is a registered feature name.
6. `z_note.mixed_line` and `z_view.mixed_figure_sentence` have no production caller: delete them (and the tests
   that only test them), and correct the ARCHITECTURE sentence (~line 24370) that describes mixed_line as live.
One commit, push origin zstack/r15b, report with per-file counts and each mutation's failure message.
