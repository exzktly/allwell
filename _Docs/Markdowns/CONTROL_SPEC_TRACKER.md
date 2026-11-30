# Declarative control specs, then QML — plan and tracker

This is a tracker in the sense of CLAUDE.md §6.1, for one body of work: moving every control in All-Well —
Review, Analyze, Datasets and the dialogs — from hand-built widgets to **declarative control specs** rendered by one
builder and bound to state by one binding layer (phase 1), and then, if a spike passes, rendering those specs in QML
beside the matplotlib canvases (phase 2). It is written to be handed to another assistant session that has not seen
the conversation that produced it.

The pull request that closes the last row deletes this file and says so in its body. Counts are derived from the
rows (§6); no total is typed anywhere else.

Read before starting a row: `CLAUDE.md` (§2 test lanes, §6.1 trackers, §7–§7.12 diagnosis and verification),
`_Docs/Markdowns/ARCHITECTURE.md` §8 *The design language* (with *The pages* and *Stated exceptions*), the
inspector, `ControlBand`, form page, dialog and phone layout sections of §2 and §5, and *The control specs* in §8,
which describes the machinery this tracker builds. Line numbers are deliberately absent: re-find each site by its
symbol.

---

## 1. Why

Layout changes are slow and bug-prone because every page builds its controls by hand (Review's `tab_view.py`
files, Analyze's form mixins, each Datasets tool's `view.py`, each dialog): each one creates, parents, connects and
registers its widgets; moving a control between homes means reparenting live Qt widgets (the inspector *lends*
widgets and gives them back); and values are pushed in and read back by hand under `blockSignals`. The adversarial
review closed in #1375's branch found defects of exactly these classes: stale captured state, pages outliving their
owner, a widget lent from a nested layout coming back hidden, a switch synced with its signals blocked showing the
opposite of its state, captions lost when the phone form moved them, Enter going to the wrong button in a dialog.

The goal: "move this control", "add a field", "restyle this page" is a data change, verified by the measured
layout checks on every page and screen.

## 2. Decisions already made with the user

- The pipeline (`process_microscopy.py`, `pipeline/`, `services/`, `util/`) is untouched and stays Qt-free.
- Ask the user before changing what any control computes, offers or is labelled.
- No reference screenshots, no image diffs. `ALLWELL_PAGE_SHOTS` PNGs are for a person to look at.
- Commit per coherent step; push as you go; a PR (labelled `full-ci`) only at the end of a step that stands on its
  own: the pilot, each area of the migration, the spike decision. Never rebase or force-push; merge `origin/main`.
- The shell (title bar, rail, the Review / Analyze / Datasets switch, the phone shell's chrome) is last, and only
  after asking the user.
- Phase 2's spike is a go / no-go gate: its measurements go in §5 and work stops for the user's decision.
- Matplotlib canvases stay `FigureCanvasQTAgg` widgets in phase 2; the plate selectors and image viewers stay
  widgets unless the spike shows a reason. A QML-painted matplotlib canvas is out of scope unless asked for.

- The user-visible changes listed in PR #1386 (Enter and default buttons in the Background map, Reset analysis, the
  optimizer and New replicate set; segmented controls, switches and check rows in place of radios, checkboxes and
  highlight lists; greyed controls stating their reason; Quick replicates saved as they change) are accepted.
- Order after PR #1386: the phone sheet and the end of lending (I4–I6) next; then the shell (S1), which the user has
  agreed to once Phase 1's other rows are closed; then Phase 2's spike, after Phase 1.

## 3. States

`todo` — not started. `doing` — started on the branch, not yet proven. `done` — converted, the hand-written
builder / sync / lending code it replaces deleted, and a test through the real page builder that fails when the
spec-built control is broken (§7.7 #2), named in the row. `declined` — not a defect / not converted, with the
reason in the row and at the site.

## 4. Phase 1 — rows

### 4.1 Infrastructure

| # | Item | State | Evidence / note |
|---|---|---|---|
| I1 | `ui/controls/spec.py`: `ControlSpec`, `Option`, `Placement`, the eleven kinds, the four button kinds; validation of the design language's control-choice rules at construction | done | `tests/test_control_specs.py` |
| I2 | `ui/controls/binding.py`: `Binder` over a page `Store`; writes on user change, re-reads every bound value, option list, enabled state and reason, visibility and summary on any state change; owns signal suppression | done | `tests/test_control_specs.py` (switch knob after a quiet sync; no write-back during refresh) |
| I3 | `ui/controls/build.py`: one builder per kind, and the homes — band, inspector page section, form card (`FormGrid`), dialog body and foot | done | `tests/test_control_specs.py` (every kind built and bound; a foot row's Enter goes to its primary; decimal numbers; `render_actions` for a foot row a page owns; `adopt` for a hand-built widget with a `bindingAdapter`) |
| I4 | Phone Controls sheet builds its own widgets from a spec-driven page's specs instead of borrowing the band | done | `tests/test_phone_layout.py::test_the_controls_sheet_holds_the_inspector_with_the_band_as_its_data_tab` (the Data tab is a form page the inspector owns, the band stays on its page and gets its controls back, the page is deleted; fails with the band lent), `tests/test_phone_sheet_rebuilds_spec_controls.py` (a spec control is built again on the page's binder). The three steps of §4.9: the form's host is the sheet's own page (`ControlBand.setForm(…, host=…)`, `PhoneShell.open_controls`); a spec control is rebuilt; what still moves is the hand-built items, which I6 lists. A page's own block of controls (declared as `controls`) has no form and is still lent |
| I5 | Inspector pages of spec-driven pages are built for the inspector (owned, deleted on leave) instead of lent | doing | Design in §4.9. Step 1: `widgets.inspector.Inspector` takes an *owned* page (`setTabWidget` / `pushPage` with `owned=True`), which it deletes on leave instead of giving back; step 2: `inspector_panels.make_spec_panel` declares a panel by a builder, and pressing its button pushes a page built fresh from the page's specs on the page's binder; step 3: the pilot, Distribution's two panels (measured all-spec: 7 bound controls, 0 hand-built); step 4: every other panel the probe finds all-spec. Steps 1–2 are in (`tests/test_inspector.py::test_an_owned_page_is_deleted_when_it_leaves_and_a_lent_one_goes_home`); step 3 has Distribution's *Replicates ›* panel (`tests/test_distribution_controls_are_specs.py::test_the_replicates_panel_is_built_for_the_inspector_and_deleted_when_it_leaves`, which fails if the page is lent instead). Step 4, by the probe of every page's panels (§4.9): Scatter's two *Axes* pages; Response Curves' *Curves* and *Fit* (`tests/test_response_controls_are_specs.py::test_every_spec_is_rendered_once`, which fails with both lent, and `::test_a_redraw_after_the_curves_page_left_repaints_the_row_and_touches_no_deleted_picker`, which raises `RuntimeError` on the deleted picker without the controller's liveness check); the Segmentation page's *Stage* (`tests/test_segmentation_controls_are_specs.py::test_the_stage_is_chosen_through_the_renderer_and_read_from_the_state`, whose page must be deleted on leave), with the renderer's hand sync of the stage control (`refresh_review_image_source_btn`, `runtime.review_image.source_seg`) deleted. Every other non-root panel holds hand-built widgets (the probe's table). Left: the tab roots — the Appearance tab is the figure's style panel, which keeps the hand-built controls R26 names by kind (Profile, the two log bases, Density, the value format, the draw-order and gate lists), so it stays lent and joins I6's list. **Further panels (the user approved converting the rest):** the Plotting band's *Observations* and *Points* (`review/core/plotting_band.py`, `make_mode_row`; `tests/test_plotting_mode_rows_are_specs.py`), *Colour & split* on the band and on the Nanowells page (`review/core/decoration_specs.py`, shared; `tests/test_decoration_specs.py`, `tests/test_the_band_controls_are_wired.py`, `tests/test_nanowell_page_variables.py`), the Heat Map's Statistics page (*Aggregation*, *Rep-set avg*; `persistence/heatmap_layouts` reads the state's markers, not the widget) and Multivariate's *Features* (the column picker, with `Option.heading` for its families; `tests/test_control_specs.py` and `tests/test_guards_bite.py` hold the heading, `tests/test_band_panels_open_in_the_inspector.py` presses the real row). Not converted: the Heat Map's Layout page, whose controls are specs but whose grid editor is a drag-and-drop table (stays lent, I6) |
| I6 | Retire lending (`widgets/inspector.py` `_lend` / `_give_back`) once no page lends | todo | Lending stays for hand-built content until that content is a spec or declined. Measured by the probe in §4.9 (before R28's Statistics half): Scatter's panels held the shared SEM/SD bank, which is now specs; the Heat Map's Statistics page is owned now, so what stays lent is the Heat Map's Layout page (its grid editor is no control a spec can state), the nanowell panels and the Image Table / Cell Browser panels. The row closes as `declined` for whatever is declined hand-built at the end, with the list |

### 4.2 Measured checks (step 5)

| # | Check | State | Evidence / note |
|---|---|---|---|
| M1 | Every spec-built control's label is shown and not clipped | done | `tests/_layout_checks.py::spec_labels_clipped`; bite case in `tests/test_guards_bite.py` |
| M2 | Each spec-built control shows its bound state's value (a switch's knob, a choice's text, a number, a summary row's count) | done | `tests/_layout_checks.py::spec_values_wrong` (reads a switch's knob); bite cases in `tests/test_guards_bite.py` |
| M3 | A disabled spec-built control shows its reason | done | `tests/_layout_checks.py::spec_disabled_without_reason`; bite case in `tests/test_guards_bite.py` |
| M4 | One primary per page or dialog, and it is the default | done | One primary per page was already measured (`one_primary`). `dialog_primary_is_default` (bite case in `tests/test_guards_bite.py`) measures "and it is the default" for a dialog window; the page tour visits no dialog, so it bites only where a test opens one — each dialog row (§4.6) adds its case. Cases added: `tests/test_every_converted_dialog_has_its_primary_as_the_default.py` opens G1–G8, G11–G13, G15 and G16 and runs the check (G9 and G10 are in the spec walk; G14, the optimizer, needs `loaded_app` and stays in the slow lane's own `isDefault` test, which does not run the measured check; G17 and G19 have no control). Before it, none of G1–G8, G11–G13, G15, G16 had a case running `dialog_primary_is_default`. Awaiting a test run before `done` The Cell Gating optimizer, which needs a loaded app, is asked in `tests/test_review_dialogs_are_specs.py::test_optimizer_window_optimize_is_the_default_and_typed_fields_reach_state` (slow lane), which also asserts it is a `QDialog` so the check is not vacuous |
| M5 | A band fits one row at the desk; nothing overflows a phone | done | `band_is_one_row` and `off_window` / `clipped_scroll_content` in `tests/_layout_checks.py`, run by `tests/test_every_page_renders.py`; unchanged by this work |
| M6 | Spec-walking test: every page's specs, each control's bound state set, the rendered control checked in each home | done | `tests/test_every_spec_shows_its_state.py` walks every module defining `SPECS` (`tests/_spec_pages.py`, held complete by `test_every_spec_module_is_walked`) through its real builder, for the band and inspector homes; `tests/test_every_band_spec_shows_its_state_in_the_phone_sheet.py` walks the third, the phone Controls sheet: each page's bands laid out as the sheet lays them out, every copy the sheet builds again walked against the state (10 pages; a page whose band holds no spec the sheet rebuilds is skipped by name). Copies built off the binder fail all ten |
| M7 | Surfaces that appear only after a control is pressed get their own measured cases (§7.10 #1) | doing | `tests/test_a_spec_page_fits_once_its_row_is_pressed.py` presses the row of every `make_spec_panel` page through the page's real builder on the minimal shell, with the app's style sheet, at the desk and in a phone's Controls sheet held upright (432 x 818) and sideways (the right-hand panel), and runs `SPEC_CHECKS` plus the page tour's clipping and overflow checks on the open page: Distribution Replicates, Scatter Axes (both modes), Response Curves / Fit / Fold change / Statistics, Segmentation Stage, Line Statistics and Fold change, and the aggregate Scatter's Statistics; 33 cases, green. Without the style sheet the double-caret check fires on every desk case. The pages I5 makes owned join it as they land |

### 4.3 Review pages (step 6.1; the pilot first)

| # | Page | State | Evidence / note |
|---|---|---|---|
| R1 | Nanowells — band (Metric, Channel, Well, Timepoint, Along x) and the Data page's Baseline, Cohort and Smoothing rows | done | `tests/test_nanowell_controls_are_specs.py` through `build_nanowell_tab`, and the page's walk in `tests/test_every_spec_shows_its_state.py`. Greyed Metric, Channel, Baseline and Timepoint now say why in their tooltip (the manual already said they did). The views' other controls are R1b |
| R1b | Nanowells — every other control on its band and on its Data and Appearance pages | done | `tests/test_nanowell_controls_are_specs.py` (every spec rendered under its registry name, the shared crop settings once per home) and the page's walk, which now opens the pop-out and walks the violin, histogram, distance-colour, full-resolution Array and rare-responders states. `_section_controls.py` holds Plot, Statistics, Rim focus, Exclude, QC, Identity, Go to, the crop and image-channel settings, the Array section, the anchor walk's commands, Subset's preset, Display range (a page row) and the pop-out window's controls (G13). Stays hand-built, each with its reason at the site: Set anchor (a pressed-in tool that arms a pointer mode, never a setting), the Excluded (n) and Layers menus (menus of commands), the Subset draft editor |
| R2 | Plotting › Distribution | done | `tests/test_distribution_controls_are_specs.py` through the registry's builder, and the page's walk in `tests/test_every_spec_shows_its_state.py`. Mode and Layout became `DistributionState` fields (they lived only in their combos); the renderer, the export (through the `distribution.shown_timepoint` service), the cell export and the saved view (`features/distribution/view_state_io.py`) read state, never the controls; `sync_pool_checkbox`, `_sync_log_checkbox` and `_sync_distribution_tp_to_focus` are deleted. A greyed Pool replicates says why; Timepoint with nothing loaded reads *not set* |
| R3 | Plotting › Scatter Plot (two modes sharing a page: a mode is a predicate) | done | `tests/test_scatter_controls_are_specs.py` and the page's walk in `tests/test_every_spec_shows_its_state.py` (both modes). Layout (now `ScatterState.layout`), Color by time and *Cells: All \| In gates* are specs offered by the mode predicate `ScatterStore.in_mode`; every redraw re-reads them. *Apply gates* was a switch on the band, which the design language allows only in an inspector row; decided (on the user's instruction to make the most informed choice): it narrows the cloud, so it stays on the band as a segmented control, *Cells: All \| In gates*. Hand-built: the axis pickers, timepoint pickers and Highlight saved cells — row R3b |
| R3b | Scatter Plot — its axis pickers | done | `tests/test_scatter_controls_are_specs.py`. The eight per-cell and per-well pickers are specs over `ScatterState.ch_x` … `agg_metric_y` (`scatter/_axes.py`); every reader reads state; the saved view is behind `view_state_io` (`scatter/view_state_io.py`). Hand-built: the nanowell X/Y pair and Subset/Baseline, the timepoint pickers, Highlight saved cells |
| R4 | Plotting › Heat Map | done | `tests/test_heatmap_controls_are_specs.py` and the page's walk. Timepoint (band), Aggregation and Rep-set avg (Data › Statistics), Scale, vmin, vmax, Transpose, Log scale, Show ± error, Label ticks from sample map (Appearance), Auto-populate, Clear, Empty cell (Layout) are specs; `HeatmapState.aggregation` is new state; the timepoint is the shared focus timepoint (`controller.shown_timepoint`, the `heatmap.shown_timepoint` service). Checkboxes in popovers became switches (they act at once in an inspector row). Reset now resets the aggregation; the grid-size spins, the colour-map picker and the labels page are hand-built |
| R5 | Plotting › Bar Plots | done | `tests/test_barplot_controls_are_specs.py` and the page's walk. Group by, Show, Bins, Show significance, Bracket label, Reset order (Display) and Pool replicates (Statistics) are specs; the violin's Smooth value became `BarPlotState.violin_smooth`; the saved view moved to `barplot/view_state_io.py` behind the hook (`barplot.reset_view`, `barplot.refresh_controls`). Hand-built: the Timepoints picker, the Smooth slider (can now be adopted), Then relative to |
| R6 | Plotting › Line Graphs | declined | The page builds no control of its own: Fold change, Statistics, Save and Style are shared code (rows R27–R29 when those are converted), and its two hidden combos are legacy shims other code reads by name. Nothing to convert here |
| R7 | Plotting › Response Curves | done | `tests/test_response_controls_are_specs.py`, the page's walk, and `tests/test_review_dialogs_are_specs.py::test_response_series_write_keeps_the_pick_order_the_list_does_not`. X and the Fit page's Model, Top, Bottom and Compare EC50 to are specs; Series and Timepoints are `multi` specs on plain `MultiSelectButton`s adopted into the binder (`review/core/multi_pickers.py`), the Series pick-order rule in the controller's write path. Channel and Property are the Plotting band's (R27) |
| R8 | Statistics | done | `tests/test_stats_controls_are_specs.py` and the page's walk. Channel, Property, Statistic, Timepoint, Test, Control, Pair by / Factor (a callable label) and *and*, and Run test (a band action) are specs on `StatsState`; the hand relabel is deleted. Hand-built: the comparison-group editor |
| R9 | Multivariate | done | `tests/test_multivariate_controls_are_specs.py` and the page's walk (each mode). Each mode's controls are `visible` predicates of `state.mode`; `_sync_controls`, `_refresh_timepoints`, `_refresh_facet_values` deleted; Standardize became a switch and says why it is greyed in Correlation. Hand-built: the mode tabs (page tabs), the Features picker |
| R10 | Spatial | done | `tests/test_spatial_controls_are_specs.py` and the page's walk (each level). Level, Viz, Metric, Timepoint, the colony method, Min. samples, the Summary metric and Summary as, and Recompute are specs; five refresh closures deleted; greyed Metric and Timepoint say why. ε × median NND and Boundary % are being converted with the new decimal number (in progress on a worker) |
| R11 | smFISH | done | `tests/test_smfish_controls_are_specs.py` and the page's walk. Channel, FOV, Timepoint, Threshold (trailing), LUT min / max, Show overlays, Apply global threshold and Refresh are specs on `SmfishState`; persistence writes state. Hand-built: This frame CDF, the status row |
| R12 | Image Browser › Segmentation | done | `tests/test_segmentation_controls_are_specs.py` and the page's walk. Stage and the three overlay switches are specs. Hand-built: the Channel, FOV and Timepoint pickers (read by text by shared `core/frame_scope`), the ON-threshold stepper, brightness, swatches, the image tools |
| R13 | Image Browser › Image Table | done | `tests/test_image_table_controls_are_specs.py` and the page's walk. The Appearance page's 28 rows are specs; `build_export_settings` deleted; a restored view refreshes them. Hand-built: the builder shelf (its band by a stated exception), Generate, the Cell page, the ON threshold |
| R14 | Image Browser › Cell Browser | done | `tests/test_cell_browser_controls_are_specs.py` and the page's walk. Image, Per page, Boundaries, Spot counts (staged `want_*` fields Generate applies) and Load next (says why it is greyed). Hand-built: the channel chips, brightness rows, Generate, the sidebar |
| R15 | Image Browser › Playground | done | `tests/test_playground_controls_are_specs.py` and the page's walk. Frame selectors, Open image / Use dataset, the stage, every correction parameter, StarDist and LUT fields, the threshold and QC fields are specs; the controller reads no widget but the colormap picker |
| R16 | Home › Overview | done | `tests/test_home_controls_are_specs.py`. Reload and Check this dataset now are action specs; the rest of the page is a report (exempt from the walk with that reason) |
| R17 | Home › Cell Gating | done | `tests/test_cell_gating_controls_are_specs.py` (slow lane: 2 passed), `tests/test_qc_gate_controls_are_specs.py`, `tests/test_cell_gating_edits_run_behind_a_progress_popup.py` (15 passed). Jump to the CDFs, Optimize ON cutoff… and Auto-threshold (a callable label that says it is running, greyed with its reason) are specs; the QC gate's checkboxes, six debris bounds, focus cut and Distribution… are specs on `review/features/qc/controls.QcGateStore`. Stays hand-built, with the reason at the site: the two source radios (their labels are a sentence each, which a segment cannot wrap on a phone, and the gate picker sits in the second one's row), the per-channel tables (rows of cell widgets), the nanowell switch and its percentage, the size-class rows (a list the user grows) |
| R18 | Home › Sample Map | done | `tests/test_sample_map_controls_are_specs.py` (through the real Sample Map builder and its Variables layer) and the page's walk. The layer switch, the Variables definition (Name, Type, Unit, Add variable, the value commands ▲ ▼ Remove, each greyed with its reason) are specs on `home/variables/controls.VariablesStore`; Quick Replicates is the Groups tab's own specs (G15). Stays hand-built: the variable rail and its × buttons (list rows), the value entry, the Well Labels grid (a plate-shaped table of one cell per well) |
| R19 | Home › Ratios | done | `tests/test_ratios_controls_are_specs.py`. Add ratio and Remove selected are specs (Remove says why it is greyed). Hand-built: the ratio table (rows of cell widgets) and Apply |
| R20 | Home › Pipeline Info | declined | The page builds no control: a title, labels, rows of values and a table |
| R21 | Home › QC Triage | done | `tests/test_triage_controls_are_specs.py`. Its six commands are action specs, each offered by the selected findings and saying what to select |
| R22 | Review CSV | done | `tests/test_review_csv_controls_are_specs.py`. Refresh and Open in Segmentation are specs. Hand-built: the Well label and the FOV and Timepoint pickers (read by text, as on Segmentation), the table |
| R23 | Saved Cells | done | `tests/test_saved_cells_controls_are_specs.py` and the page's walk. Every command and the Highlight / Exclude checkboxes (were checkable buttons) and Rename are specs saying what to select |
| R24 | Saved Plots | done | `tests/test_saved_plots_controls_are_specs.py`. Clear all is a spec, greyed while the gallery is empty. Each card's buttons belong to the card |
| R25 | Batch Export | done | `tests/test_batch_export_controls_are_specs.py` (each mode's rows driven into the state the run reads, Export greyed with its reason during a run), `test_batch_export_nanowell_mode`, `test_batch_export_bar_histogram`. Sync from app, Clear all, Add group, the Output form, Channel / Property, Fold change, Axes, Timepoints, the Bar, Scatter, Response and Nanowells rows, and Export (the page's one primary) are specs on typed state in `batch_export/state.py`. The Spread rows (Error band, Points) are the shared Statistics specs of R28 on the panel's binder. Declined, with the reason at the site: Quick setup (a menu of commands) |
| R26 | Export style sidebar (the Appearance tab's figure style) | done | `tests/test_export_style_controls_are_specs.py`. Every control that writes `PlotState` is a spec on one binder (`features/export/controls.py`), and every figure-style preference — Axes, Legend, Grid, Lines & markers, Limits & scale, Layout — is a spec bound to `pref.<key>` over a store that routes by axis target (`features/export/_pref_controls.py`, `PrefStore.route`; `_persist` calls the same rule). Declined, hand-built with the reasons in that module's docstring: the Profile combo, the two editable log-base combos, Density, the heat map's value format, the draw-order lists, the gate buttons and list. **Open question for the user:** choosing 95% CI while `use_sem` is off flips `use_sem` through `_toggle_sem`, whose observer then sees kind "ci95" differ from "sem" and writes `bar_err_kind = "sem"`, so the choice appears to revert to SEM; kept as it was, not measured on the real app |
| R27 | Shared: the Plotting band's channel and property, and the per-page channel/property pairs filled by `review/core/channel_state_controller.py` | done | `tests/test_plotting_band_controls_are_specs.py` (slow lane: 6 passed). The band's Channel and Property are specs in `review/core/plotting_band.py` on `_plotting_binder`, re-read by `refresh_plotting_band`; the hand sync in `update_channel_selector`, `set_active_channel`, `sync_metric_combos` and `refresh_metric_combo_for_channel` is gone. The per-page pairs use the same `Option` helpers. Line Graphs' two hidden legacy combos stay (R6) |
| R28 | Shared: Fold change and Statistics panels (`install_fold_change_controls`, `make_statistics_panel`) | done | `tests/test_fold_change_specs.py`. **Fold change half:** the Control and Baseline choices, the two operators, Order, the render choice and the *Per-sample control ›* row are specs in `review/core/fold_change_specs.py`, held by each host's binder (`_fc_binder_<scope>`); the sync refreshes the binders and reads no combo by name. Two spec features were added for it: `Option.separator` (the rule under the per-sample entry; `tests/test_control_specs.py`) and `ControlSpec.refresh_on_open` (both choices re-list when their popup opens). The per-sample entry does its two steps (mode on, open the editor) in one store write, tested by choosing it on the real combo (`tests/test_fold_change_editor_opens.py`, `tests/test_fold_change_specs.py::test_the_line_pages_fold_change_page_is_built_for_the_inspector_and_chooses_through_its_real_combo`). The summary line (shortfall and *Edit…* link) is not an input: the page builds the label and the binder\'s after-refresh fills it. Line Graphs, Response Curves and Bar build the page for the inspector (`make_fold_change_panel`). Bar's *Then relative to* row is three specs (`bar.rel_variable`, `bar.rel_value`, `bar.rel_within`, `ratio_baseline_view.specs`) on the Bar binder, `within each` a check-box row adopted into its spec; `tests/test_bar_relative_to_control.py` (each choice reaches `BarPlotState`, defaults tick what the reference bars differ on, a state set elsewhere is shown), `tests/test_bar_relative_to_popover_fit.py`, `tests/test_bar_relative_to_in_the_tab.py` (slow lane) and `tests/test_barplot_controls_are_specs.py::test_every_spec_is_rendered_once` (each page renders its specs once, Bar's Statistics page including *Pool replicates*) hold it. Bar's Statistics page is owned too (`make_statistics_panel(lead=…)`); only the Heat Map's stays lent, for its registered widgets read by `persistence/heatmap_layouts` (I6). **Statistics half** (`tests/test_the_statistics_controls_are_specs.py`, `tests/test_data_controls_are_not_on_display.py::test_choosing_sd_on_one_page_is_shown_by_every_other_pages_statistics_page`): the Error band (a segmented control, *SEM* | *SD*) and *Spread across FOVs* (a switch) are specs in `review/core/statistics_specs.py` (`stat.spread`, `stat.fov` over `use_sem` and `use_fov_replicates`), held by the binders of Bar, Line, Response, Heat Map, the aggregate Scatter and Batch Export's Plot form, which `statistics_specs.follow`; `plot_toggles.toggle_sem` / `toggle_fov_replicates` / `refresh_fov_btn_state` refresh them all (`refresh_all`). Line, Response and the aggregate Scatter build their Statistics page for the inspector (`make_statistics_panel`, owned); Bar and Heat Map keep theirs lent (`make_kept_statistics_panel`) because their own rows there are registered widgets other code and tests read (`_bar_pool_reps_btn`, `_heatmap_repset_avg_cb`, `_heatmap_metric_cb`). Deleted: `runtime.sem.btns`, `fov.btns`, `sem.btn`, `fov.btn`, `register_fov_button`, `make_spread_choice`, `make_fov_switch`, `make_band_controls`, `_live_buttons`, the `blockSignals` mirror, and the dead `attach_plot_toolbar` SEM embedding. Kept on purpose: `runtime.sem.observers` / `fov.observers` (the Properties sidebar's own Statistics segment, `features/export/controls.py`, still listens there and writes through `app._toggle_sem` / `_toggle_fov_replicates`). **FOV greying (the user's decision):** `stat_fov` has a `disabled` rule, the reason "Turn off replicate sets to choose per-FOV spread", greyed exactly while `plot_members.plot_replicate_sets(ctx)` is non-empty (the predicate Bar's Pool replicates uses); presentation only, the stored `use_fov_replicates` and every computation are unchanged. Group changes reach it through `invalidate_stats_cache` (via `rebuild_all`) and `note_group_visibility_changed`, which call `refresh_fov_btn_state`. Evidence: `tests/test_the_statistics_controls_are_specs.py::test_the_fov_switch_is_greyed_with_its_reason_while_replicate_sets_are_active` (a hidden set separates "any selection" from "a set is active"). Nothing in R28's scope is hand-built any more: the Heat Map's Statistics page is lent for its two registered specs (I6), not for a hand-built control |
| R29 | Shared: the multi-select pickers (`open_multi_select`: Timepoints, Series) | done | `tests/test_review_dialogs_are_specs.py::test_bar_timepoint_picker_is_bound_and_keeps_its_face` and the Response / Bar / Scatter walks. `MultiSelectButton` has a `bindingAdapter` and `bindingSetOptions`; `adopt` lists a spec's options on it (`tests/test_control_specs.py::test_adopt_lists_a_spec_s_options_on_a_widget_that_offers_them`); Response, Bar and both Scatter tabs bind their pickers through `review/core/multi_pickers.py` with every face unchanged |

### 4.4 Analyze (step 6.2)

| # | Page | State | Evidence / note |
|---|---|---|---|
| A1 | Analyze form — Input card | done | `tests/test_analyze_form_controls_are_specs.py`. `AnalyzeFormState.input_dir` is read everywhere the folder was; Browse… is a spec. Declined: the full-path display stays a read-only field (a PATH spec shows the folder's name and a hint, and the user-facing text must not change) |
| A2 | Analyze form — Channels | done | `tests/test_analyze_form_controls_are_specs.py::test_each_channel_row_is_two_specs_over_its_own_state` and the role tests. Each row's name box and Role dropdown are specs over `AnalyzeFormState.channels`, keyed by a stable uid; Add channel is a spec. Hand-built: the remove icon button and the hidden smFISH / Phase boxes the exclusivity rules and the sidecar restore read |
| A3 | Analyze form — Segmentation | done | `tests/test_analyze_form_controls_are_specs.py` (method, channel, and the nine method-page boxes with their widths, defaults and tooltips; a restore that sets a box from code reaches the state). The method picker, the channel `TextCombo` and every method page's boxes are specs (`commit="set"`) |
| A4 | Analyze form — Nanowells section | done | `tests/test_nanowell_form_controls_are_specs.py`. Plate type, the mode's hidden check box, the seven pop-ups, every numeric box, Reuse registration with its Browse… and Test detection… are specs (`analyze/nanowell_controls.py`, in the Nanowells feature's files) over `AnalyzeFormState.nanowell` / `nanowell_on`, read and written as `analyze.nanowell.<key>`. Deleted: `follow_nanowell_text` / `follow_nanowell_choice`, the toggled hooks that mirrored the mode between the segmented control, the check box and the state, every `setEnabled(on)` in `_refresh_nanowell_enabled`, `_sync_cell_diameter_to_resize`, and the widget reads of `_nanowell_cb` (`seg_params`) and the cell-diameter boxes (`_carry_cellpose_diameter`). What the mode shows and pins still runs as `_refresh_nanowell_enabled`, now from an after-refresh hook on a change of `nanowell_on`; the custom-format rows follow the same hook rather than a `visible` rule, because a spec hidden by its own rule is enabled by the binder and these have always been disabled with the section. Green in the fast, nanowell features and remote lanes at `61c5e96`; the deleted-remote test fails with the state's fallback removed. The Presets menu stays hand-built (a command menu rebuilt on each opening, which no kind is) |
| A5 | Analyze form — QC section | done | `tests/test_analyze_qc_controls_are_specs.py`. Every box of Image correction and Measurements & filters is a spec over `AnalyzeFormState` (`analyze/qc_controls.py`): the flat-field and background pop-ups, the radii and their *Disable* boxes, the FFT and mesh boxes, the Background well, the shape metrics, the debris gate and the focus measurement, bound with `_spec_entry` / `_spec_control` or `adopt` (`WrapCheckBox` gained a `bindingAdapter`). The `follow_*` mirror and the `_sync_bg` / `_sync_debris` / `_sync_focus` handlers are deleted: each row's `visible` rule is on its spec, the Background well greys with a reason, and `sync_hints` shows the help notes after each refresh. Green in the fast, nanowell features and remote lanes at `61c5e96`; the deleted-remote test fails with the state's fallback removed. The Presets menu stays hand-built (a command menu rebuilt on each opening, which no kind is) |
| A6 | Analyze form — Advanced, schema and storage options | done | `tests/test_analyze_advanced_controls_are_specs.py`. The CSV prefix and completeness check, the two storage boxes, the thread / worker / tile / CPU / low-disk boxes, the scratch folder and its Browse… (an action spec), the existing-output choice, the three well lists, the Auto-threshold switch, method and control wells, and the two run-time detection boxes are specs (`analyze/advanced_controls.py`) over `AnalyzeFormState`, bound with `_spec_entry` / `_spec_control` / `adopt`. The `follow_*` mirrors for them and `_sync_auto_threshold` are deleted; the Auto-threshold rows are offered by their specs' `visible` rules. `test_skip_these_wells.py` and `test_well_ranges_in_the_scope_fields.py` built a stub form without a binder and now give it one. The Remote options are A7. Green in the fast, nanowell features and remote lanes at `61c5e96`; the deleted-remote test fails with the state's fallback removed. The Presets menu stays hand-built (a command menu rebuilt on each opening, which no kind is) |
| A7 | Analyze form — foot (Run pipeline, its reason) and Presets / Copy from a run | done | `tests/test_analyze_advanced_controls_are_specs.py` (the Remote options tests). The four Remote options boxes (batch size, upload ahead, auto-delete, dry-run cleanup) are specs (`analyze/advanced_controls.py`); Dry-run cleanup is greyed by the state's `remote_name` and `cleanup_remote` (the state's `remote_name`, which the *Run on* spec writes), and the last `follow_*` mirrors and `_FOLLOWED` are deleted. Copy from a run…, Manage… and the Run row were already specs. **Left hand-built, with the reason in each module's docstring:** the *Presets* menu (a menu of commands rebuilt on each opening; no menu-button kind). *Run on* is a CHOICE spec (`form_controls.RUN_ON`) over `remote_name`, its options Local and `AnalyzeFormState.remotes`; `_reload_remotes_combo` refreshes the list and sends a deleted remote back to Local in the state (`test_analyze_run_target_is_the_users_choice.py`), `follow_remote` is deleted, and the tests that added a remote to the pop-up by hand use `tests/_remotes.add_remote`. Dry-run cleanup and every Nanowells box carry the reasons "Turn on Auto-delete remote files when done to dry-run it" and "Turn on Nanowells mode to set this". Green in the fast, nanowell features and remote lanes at `61c5e96`; the deleted-remote test fails with the state's fallback removed. The Presets menu stays hand-built (a command menu rebuilt on each opening, which no kind is) |
| A8 | Analyze Run card | done | `tests/test_analyze_form_controls_are_specs.py` (the run row), `test_run_button_cannot_start_a_second_run.py`. Add to queue, Suspend, Stop and Run pipeline are action specs on `_run_binder`, greyed with their reasons from `AnalyzeFormState.running` / `input_pending` / `queue_sink`; `AnalyzeTab._running` is a view of the state's flag. The page decides which are on screen, because the binder evaluates `disabled` only for a shown control |

### 4.5 Datasets (step 6.3)

| # | Page | State | Evidence / note |
|---|---|---|---|
| D1 | Concatenate | done | `tests/test_concatenate_controls_are_specs.py` and the page's walk. Folders, gap, Undo and Open are specs on `ConcatenateState`. Hand-built: the mode radios, the equation row's Swap |
| D2 | Subset | done | `tests/test_subset_controls_are_specs.py` and the page's walk. Source, schema, separator, Edit in place, destination and Open are specs on `SubsetState`. Hand-built: the plate and the timepoint / FOV / channel checkbox flows, which follow the source |
| D3 | Merge plates | done | `tests/test_merge_plates_controls_are_specs.py` and the page's walk. The three folders, remap, origin and Open are specs on `MergePlatesState`. Hand-built: the Swap button |
| D4 | Validate | done | `tests/test_validate_controls_are_specs.py` and the page's walk. The dataset folder (a PathField spec) and the follow-up actions (`render_actions`) on `ValidateState` |
| D5 | OME import | done | `tests/test_ome_import_controls_are_specs.py` and the page's walk. 14 specs on `OmeImportState`. Hand-built: the timepoint picker, the acquisition plate, the stage path view, the well picker and the channel roles, which follow the file |
| D6 | CZI import | done | `tests/test_packed_converter_controls_are_specs.py` and the page's walk (`datasets/core/packed_form.py`). Hand-built: Convert the whole folder, the timepoint and well pickers |
| D7 | ND2 import | done | `tests/test_packed_converter_controls_are_specs.py`, parametrised over CZI and ND2 (one shared spec module) |
| D8 | Import loose files | done | `tests/test_import_loose_controls_are_specs.py` and the page's walk. Hand-built: the schema picker (no `bindingAdapter` yet) |
| D9 | Watch folder | done | `tests/test_watch_folder_controls_are_specs.py` and the page's walk. The folder, the two decimal fields and the checkbox are specs on `WatchFolderState` |
| D10 | Job Queue | done | `tests/test_job_queue_controls_are_specs.py` and the page's walk. The header's commands (Start/Pause and Stop job/Stop both jobs as callable labels), the Recipes checkbox and the Runs filter are specs. Hand-built: the per-job rows |

### 4.6 Dialogs (step 6.4)

| # | Dialog | State | Evidence / note |
|---|---|---|---|
| G1 | Add / edit remote server (`analyze/remote_dialog.RemoteFormDialog`) | done | `tests/test_remote_dialogs_controls_are_specs.py` (the foot, the saved remote written from the state, Test SSH / Set up SSH key / Fetch / Test waiting for their answer). Hand-built: the Remote paths disclosure (an arrow toggle with no menu, its state on `RemoteFormState.advanced_open`) and the profile picker |
| G2 | SSH key wizard (`SSHKeyWizardDialog`, also shown as a page) | done | `tests/test_remote_dialogs_controls_are_specs.py::test_the_key_wizard_s_steps_are_specs_that_open_in_order_with_their_reasons` |
| G3 | Bootstrap log (`BootstrapLogDialog`) | done | `tests/test_remote_dialogs_controls_are_specs.py::test_the_bootstrap_buttons_are_specs_and_take_turns_with_their_reasons` |
| G4 | Manage remotes (`ManageRemotesDialog`) | done | `tests/test_remote_dialogs_controls_are_specs.py::test_manage_remotes_buttons_are_specs_that_wait_for_a_selection` |
| G5 | Remote storage (`analyze/remote_storage_dialog.RemoteStorageDialog`) | done | `tests/test_remote_dialogs_controls_are_specs.py::test_remote_storage_buttons_are_specs_that_say_why_they_are_greyed`, `::test_remote_storage_expire_in_uses_the_days_the_box_shows` |
| G6 | Granted node log (`analyze/granted_node_log_dialog.GrantedNodeLogDialog`) | done | `tests/test_remote_dialogs_controls_are_specs.py::test_the_granted_node_log_buttons_are_specs_that_press_their_commands` |
| G7 | Scheduler test (`analyze/scheduler_test_dialog.SchedulerTestDialog`) | done | `tests/test_remote_dialogs_controls_are_specs.py::test_the_scheduler_test_s_one_button_is_a_spec_that_reads_cancel_then_close` |
| G8 | Background map (`analyze/bg_map.py`) | done | `tests/test_bg_map_and_curve_windows_are_specs.py`, `tests/test_analyze_background_map.py`. Pair blanks…, the Blanks / Blocks mode (a segmented control, replacing two radios with the same labels and tips), Undo (greyed with its reason), Clear pairing and Close (the primary: Enter closes) are specs in `analyze/bg_map_controls.py`. Hand-built: the plate, the blank rows, Split plate… (a menu worded from the plate) |
| G9 | Copy analysis (`review/core/recipe_view.CopyAnalysisDialog`) | done | `tests/test_review_dialogs_are_specs.py` (Copy is the default, the ticks reach the state, nothing ticked greys Copy with its reason) and its walk |
| G10 | Reset analysis (`review/core/reset_scopes_view.ResetAnalysisDialog`) | done | `tests/test_review_dialogs_are_specs.py` (Reset is destructive and never the default: Enter discards nothing) and its walk |
| G11 | Dataset tools list (`ui/dataset_tools.DatasetToolsList`) | done | `tests/test_review_dialogs_are_specs.py::test_dataset_tools_buttons_are_action_specs_and_none_is_the_default` |
| G12 | Local storage (`ui/local_storage_view.StorageDialog`) | done | `tests/test_review_dialogs_are_specs.py::test_storage_ticks_live_in_state_and_clear_is_destructive_and_not_the_default` |
| G13 | Nanowells pop-out (`review/features/nanowell/tab_view._PopoutWindow`) | done | `tests/test_review_dialogs_are_specs.py` (the pop-out's choices reach the page state; the Timepoints / Channels pickers follow the store's None, all-as-`[]` and image-channel rules) and the Nanowells walk, which opens it. Hand-built: the Grid and Share menus, the page ◀ ▶ icon buttons, Hide controls |
| G14 | Cell Gating optimizer (`review/features/home/cell_gating/optimizer_view.py`) | done | `tests/test_review_dialogs_are_specs.py` (slow lane: Optimize is the default, typed fields reach the state, the controller lists the pickers on the window state), `tests/test_cell_gating_edits_run_behind_a_progress_popup.py::test_the_optimizer` |
| G15 | Quick replicates and New replicate set (`review/features/home/groups/`) | done | `tests/test_review_dialogs_are_specs.py::test_quick_replicates_apply_is_the_primary_and_the_settings_reach_runtime_state`, `tests/test_group_names_from_variables.py` (the dialog's name, filled from the wells picked, reaches Create) |
| G16 | Playground nanowell window (`review/features/image_browser/playground/nanowell_view.py`) | done | `tests/test_review_dialogs_are_specs.py::test_playground_nanowell_window_copy_is_the_default_and_follows_the_suggestion` |
| G17 | smFISH dialog (`review/features/smfish/tab_view.py`) | declined | A figure-only popup with no control of its own: nothing to convert |
| G18 | Multi-select (`widgets/multi_select.py`) and saved selections (`widgets/saved_selections_list.py`) | declined | `tests/test_the_multi_select_and_saved_selection_widgets_stay_bare.py`. A spec would add app knowledge to `widgets/`, and neither widget needs one. `MultiSelectButton` already offers `bindingAdapter()` / `bindingSetOptions()`, which is what `adopt` binds (R29; the Analyze shape metrics, Response, Bar, Scatter and the Nanowells pop-out are bound that way). `SavedSelectionsList` holds no single value: it is a list of entries edited by nine entry-level signals, each answered by its own controller command (`selections_view.wire_selections_list`), with composing pages of its own, and its one consumer is the Groups tab. Still hand-synced uses of `MultiSelect`, kept as they are and recorded where they belong: the Segmentation frame-scope pickers (R12: read by text by the shared `core/frame_scope`), the Multivariate feature list (a heading per feature family, which options cannot express without changing what it offers) and the `inspector_pages.open_multi_select` pages that other rows' hand-built pickers open |
| G19 | Curve windows (`ui/dialog_chrome.curve_window`) | declined | A title, a figure on a card and the matplotlib toolbar, and no control of its own; `tests/test_bg_map_and_curve_windows_are_specs.py::test_a_curve_window_holds_a_figure_and_its_toolbar_and_no_control_of_its_own` fails if one is added by hand |

### 4.7 Shell (ask the user first)

| # | Item | State | Evidence / note |
|---|---|---|---|
| S1 | Title bar, rail, Review / Analyze / Datasets switch, phone shell chrome | todo | Not to be started without the user's go-ahead |

### 4.8 Ratchets

| # | Item | State | Evidence / note |
|---|---|---|---|
| X1 | Lower `test_monolith_budgets` / `test_complexity_ratchet` entries as hand-written builders go | done | `tests/test_monolith_budgets.py`, `tests/test_complexity_ratchet.py`. Lowered for the files this branch shrank: `analyze/form.py` 453 → 406, `barplot/controller.py` 472 → 470, `scatter/controller.py` 808 → 738, `analyze/tab.py` 583 → 568; the allowlisted complexity total 671 → 600 with `centre_view._build_plotting` removed. Files this branch does not touch (the pipeline, the remote services, two image controllers) keep their budgets: cutting another branch's slack to zero is not this branch's change to make. The complexity total is exact, with no stale entry |

### 4.9 Design: owned inspector pages (I4–I6)

**What exists.** A page builds each inspector panel once, at page build, through
`review/core/inspector_panels.make_popover_button` / `make_data_page`: a hidden `content` widget parented to its
button, filled by the page (spec rows through `render_rows`, and hand-built widgets beside them). The inspector
*lends* it: `widgets/inspector.Inspector._lend` re-parents it into a page and `_give_back` returns it to its home
on leave. On a phone the sheet's Data tab is the page's band itself, lent and laid out as a form.

**What changes.** A panel whose content is only specs is declared by a *builder* instead
(`make_spec_panel(text, parent, *, ctx, tab, specs, binder, registry)`). Pressing its button builds a fresh content
widget — `render_rows` of the specs on the page's own binder — and pushes it as an **owned** page: the inspector
deletes it when it leaves, instead of giving it back. The binder holds a record for each home a spec is rendered
in and prunes the dead ones on refresh, so building per open costs a render and leaks nothing; the state lives on
the store, so a fresh page shows exactly what a kept one would.

**What does not change.** A panel with hand-built content keeps lending. Converting it is the hand-built control's
own row (R28's SEM/SD bank, the nanowell combos), or a decline with its reason.

**Measured.** A probe over the plot pages' panels (bound spec controls against hand-built interactive widgets):
Distribution's Display and Data panels 7 bound / 0 hand-built; Scatter's Display 2 / 1 (the saved-set highlight
combo), its Data panels 4 / 4 and 0 / 2 (the SEM/SD bank). Re-run it per page as each is converted.

**The Appearance tab is the style panel.** A page's display options (its Appearance root) are placed once into the
figure's `ExportStyleSidebar` (`setLeading`, which keeps them for the panel's life), and the sidebar is the page the
inspector lends. Building the display options for each opening buys nothing while the sidebar around them is lent,
so the Appearance tab becomes an owned page only once the sidebar is specs throughout — R26's per-figure preference
keys.

**Probed, per panel** (bound spec controls / hand-built interactive widgets, on the minimal shell):

| Page | Panel | Bound | Hand-built | What blocks it |
|---|---|---|---|---|
| Distribution | Display (Appearance root) | 6 | 0 | the sidebar (R26) |
| Distribution | Replicates (Data) | 1 | 0 | — converted |
| Scatter | Display (Appearance root) | 2 | 1 | the saved-set highlight combo; the sidebar (R26) |
| Scatter | Axes (Data, cells and aggregate) | 4 | 4 | the nanowell X/Y and Subset/Baseline combos (R3b) |
| Scatter | Statistics (Data) | 0 | 2 | the SEM/SD bank (R28: probed before it became specs; now an owned spec page) |
| Heat Map | Layout (Data) | 3 | 5 | the grid-size spins and a button |
| Heat Map | Statistics (Data) | 2 | 3 | the SEM/SD bank and the FOV switch (R28: probed before they became specs; the page stays lent for its own rows) |
| Heat Map | Display (Appearance root) | 7 | 4 | the colour-map picker, Reset, Labels ›; the sidebar (R26) |

Re-probed over every page of the mini dataset at the desk (`ip._items()` after a tour; bound spec controls against
hand-built interactive widgets outside them). The non-root panels with only specs were Response Curves' *Curves*
(2 / 0) and *Fit* (4 / 0) and the Segmentation page's *Stage* (1 / 0), now spec panels. Every other non-root panel
holds hand-built widgets (as probed; since then the SEM/SD bank and FOV switch of every Statistics panel, the
fold-change Control and Baseline choices, the *Per-sample control ›* row and Bar's *Then relative to* row and *Pool
replicates* are specs, and the Statistics and Fold change pages of Line Graphs, Response Curves and Bar are owned; only
the Heat Map's Statistics page is owned too, once `persistence/heatmap_layouts` stopped reading *Rep-set avg*
by name; the Plotting band's *Observations* and *Points* switches, *Colour & split* (the band's and the Nanowells
page's), and Multivariate's *Features* are specs on owned pages as well). What stays hand-built: Heat Map Layout's
grid editor (a drag-and-drop table; every control on that page is a spec already, so the page stays lent), Image
Table's brightness, colours, scope and cell panels, Cell Browser's brightness, and the Nanowells Layers, Conditions
and Problem panels.

**I4, the phone sheet's Data tab.** The sheet used to lend the page's whole band as the inspector's Data tab
(`PhoneShell.open_controls`: `insp.setTabWidget("data", band)`) and re-lay it in place as a form
(`band.setForm(True)` → `widgets/control_band_form.py`), moving each item into a labelled row and undoing it all on
close. Owning it takes three steps, each measured by `tests/test_phone_layout_app.py` and
`tests/test_every_page_renders.py` (every page, every phone screen):
1. The form's host is the sheet's own widget, an owned Data page, and the band stays where it is; items still move.
2. An item the band rendered from a spec (it carries its `Bound` record: the spec and the page's binder) is rendered
   fresh into its row on the same binder instead of moved — the shell needs no page import, since the record names
   both. The band's own copy stays in the band.
3. What is left moving is the hand-built items (panel rows, actions, a page's own block of controls); I6 lists them.
The form's rules — label column, Data / Display / Actions sections, value-only painting, hints — are unchanged.

**Order.** I5 step 1 (owned pages in the inspector, with a machinery test that the page is deleted, not returned),
step 2 (`make_spec_panel`), step 3 (Distribution), then each all-spec panel; then I4 on the same mechanism; I6 last.

## 5. Phase 2 — QML (after phase 1, and only on the spike's go)

| # | Item | State | Evidence / note |
|---|---|---|---|
| Q1 | Spike: one Review page and one Datasets tool with their controls in a `QQuickWidget` beside the canvas; measure focus and Tab order across QML and widgets, Enter and defaults, the inspector cap against the band, phone layout and touch scale, palette tokens reaching QML, redraw latency and memory, a matplotlib event round-trip with QML focused, file dialogs and native menus from QML | todo | Measurements written here; then stop for the user's decision |
| Q2 | QML token module generated from `ui/theme.py` and `ui/palettes.py` | todo | Only on a go |
| Q3 | QML components per kind and per home; layout checks read QML items' geometry and state | todo | Only on a go |
| Q4 | Pages to the QML renderer one at a time behind a profile / settings switch; parity = the same checks and spec walk for both renderers | todo | Only on a go |

## 6. Counts

Derived from the rows above by `tests/test_control_spec_tracker_counts.py`, which fails when this section disagrees
with them. Written as `state: n` per state.

<!-- counts -->
done: 74
doing: 2
todo: 6
declined: 5
<!-- /counts -->
