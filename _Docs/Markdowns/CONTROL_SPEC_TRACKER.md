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
| I4 | Phone Controls sheet builds its own widgets from a spec-driven page's specs instead of borrowing the band | todo | The pilot keeps the band lent to the sheet as every other page does (`ui/phone_inspector.py`); the band's spec-built controls are not individually lent. Needs a page-level spec roster the shell can ask for |
| I5 | Inspector pages of spec-driven pages are built for the inspector (owned, deleted on leave) instead of lent | todo | The pilot's Data page is still a `make_data_page` panel lent to the inspector; only the controls in it are spec-built |
| I6 | Retire lending (`widgets/inspector.py` `_lend` / `_give_back`) once no page lends | todo | Blocked on I4, I5 and every page row |

### 4.2 Measured checks (step 5)

| # | Check | State | Evidence / note |
|---|---|---|---|
| M1 | Every spec-built control's label is shown and not clipped | done | `tests/_layout_checks.py::spec_labels_clipped`; bite case in `tests/test_guards_bite.py` |
| M2 | Each spec-built control shows its bound state's value (a switch's knob, a choice's text, a number, a summary row's count) | done | `tests/_layout_checks.py::spec_values_wrong` (reads a switch's knob); bite cases in `tests/test_guards_bite.py` |
| M3 | A disabled spec-built control shows its reason | done | `tests/_layout_checks.py::spec_disabled_without_reason`; bite case in `tests/test_guards_bite.py` |
| M4 | One primary per page or dialog, and it is the default | doing | One primary per page was already measured (`one_primary`). `dialog_primary_is_default` (bite case in `tests/test_guards_bite.py`) measures "and it is the default" for a dialog window; the page tour visits no dialog, so it bites only where a test opens one — each dialog row (§4.6) adds its case |
| M5 | A band fits one row at the desk; nothing overflows a phone | done | `band_is_one_row` and `off_window` / `clipped_scroll_content` in `tests/_layout_checks.py`, run by `tests/test_every_page_renders.py`; unchanged by this work |
| M6 | Spec-walking test: every page's specs, each control's bound state set, the rendered control checked in each home | doing | `tests/test_every_spec_shows_its_state.py` walks every module defining `SPECS` (`tests/_spec_pages.py`, held complete by `test_every_spec_module_is_walked`) through its real builder, for the band and inspector-section homes. The phone sheet home joins with I4 |
| M7 | Surfaces that appear only after a control is pressed get their own measured cases (§7.10 #1) | todo | Per page, as each page with such a surface converts |

### 4.3 Review pages (step 6.1; the pilot first)

| # | Page | State | Evidence / note |
|---|---|---|---|
| R1 | Nanowells — band (Metric, Channel, Well, Timepoint, Along x) and the Data page's Baseline, Cohort and Smoothing rows | done | `tests/test_nanowell_controls_are_specs.py` through `build_nanowell_tab`, and the page's walk in `tests/test_every_spec_shows_its_state.py`. Greyed Metric, Channel, Baseline and Timepoint now say why in their tooltip (the manual already said they did). The views' other controls are R1b |
| R1b | Nanowells — every other control on its band and on its Data and Appearance pages | todo | |
| R2 | Plotting › Distribution | done | `tests/test_distribution_controls_are_specs.py` through the registry's builder, and the page's walk in `tests/test_every_spec_shows_its_state.py`. Mode and Layout became `DistributionState` fields (they lived only in their combos); the renderer, the export (through the `distribution.shown_timepoint` service), the cell export and the saved view (`features/distribution/view_state_io.py`) read state, never the controls; `sync_pool_checkbox`, `_sync_log_checkbox` and `_sync_distribution_tp_to_focus` are deleted. A greyed Pool replicates says why; Timepoint with nothing loaded reads *not set* |
| R3 | Plotting › Scatter Plot (two modes sharing a page: a mode is a predicate) | done | `tests/test_scatter_controls_are_specs.py` and the page's walk in `tests/test_every_spec_shows_its_state.py` (both modes). Layout (now `ScatterState.layout`), Color by time and *Cells: All \| In gates* are specs offered by the mode predicate `ScatterStore.in_mode`; every redraw re-reads them. *Apply gates* was a switch on the band, which the design language allows only in an inspector row; decided (on the user's instruction to make the most informed choice): it narrows the cloud, so it stays on the band as a segmented control, *Cells: All \| In gates*. Hand-built: the axis pickers, timepoint pickers and Highlight saved cells — row R3b |
| R4 | Plotting › Heat Map | done | `tests/test_heatmap_controls_are_specs.py` and the page's walk. Timepoint (band), Aggregation and Rep-set avg (Data › Statistics), Scale, vmin, vmax, Transpose, Log scale, Show ± error, Label ticks from sample map (Appearance), Auto-populate, Clear, Empty cell (Layout) are specs; `HeatmapState.aggregation` is new state; the timepoint is the shared focus timepoint (`controller.shown_timepoint`, the `heatmap.shown_timepoint` service). Checkboxes in popovers became switches (they act at once in an inspector row). Reset now resets the aggregation; the grid-size spins, the colour-map picker and the labels page are hand-built |
| R5 | Plotting › Bar Plots | done | `tests/test_barplot_controls_are_specs.py` and the page's walk. Group by, Show, Bins, Show significance, Bracket label, Reset order (Display) and Pool replicates (Statistics) are specs; the violin's Smooth value became `BarPlotState.violin_smooth`; the saved view moved to `barplot/view_state_io.py` behind the hook (`barplot.reset_view`, `barplot.refresh_controls`). Hand-built: the Timepoints picker, the Smooth slider (can now be adopted), Then relative to |
| R6 | Plotting › Line Graphs | declined | The page builds no control of its own: Fold change, Statistics, Save and Style are shared code (rows R27–R29 when those are converted), and its two hidden combos are legacy shims other code reads by name. Nothing to convert here |
| R7 | Plotting › Response Curves | done | `tests/test_response_controls_are_specs.py` and the page's walk. X and the Fit page's Model, Top, Bottom and Compare EC50 to are specs; X is read from the slice (`reconcile_x_variable`), the Compare series are `ResponseState.compare_offered`; Compare says why it is greyed. Hand-built: Channel and Property (filled by shared `channel_state_controller`), Series and Timepoints (multi-select pages with All/None and pick order) |
| R8 | Statistics | todo | |
| R9 | Multivariate | done | `tests/test_multivariate_controls_are_specs.py` and the page's walk (each mode). Each mode's controls are `visible` predicates of `state.mode`; `_sync_controls`, `_refresh_timepoints`, `_refresh_facet_values` deleted; Standardize became a switch and says why it is greyed in Correlation. Hand-built: the mode tabs (page tabs), the Features picker |
| R10 | Spatial | done | `tests/test_spatial_controls_are_specs.py` and the page's walk (each level). Level, Viz, Metric, Timepoint, the colony method, Min. samples, the Summary metric and Summary as, and Recompute are specs; five refresh closures deleted; greyed Metric and Timepoint say why. ε × median NND and Boundary % are being converted with the new decimal number (in progress on a worker) |
| R11 | smFISH | todo | |
| R12 | Image Browser › Segmentation | todo | |
| R13 | Image Browser › Image Table | todo | |
| R14 | Image Browser › Cell Browser | todo | |
| R15 | Image Browser › Playground | todo | |
| R16 | Home › Overview | todo | |
| R17 | Home › Cell Gating | todo | |
| R18 | Home › Sample Map | todo | |
| R19 | Home › Ratios | todo | |
| R20 | Home › Pipeline Info | todo | |
| R21 | Home › QC Triage | todo | |
| R22 | Review CSV | todo | |
| R23 | Saved Cells | todo | |
| R24 | Saved Plots | todo | |
| R25 | Batch Export | todo | |
| R26 | Export style sidebar (the Appearance tab's figure style) | todo | |
| R27 | Shared: the Plotting band's channel and property, and the per-page channel/property pairs filled by `review/core/channel_state_controller.py` | todo | Blocks Scatter's and Response's pickers (R3b, R7): needs helpers returning `Option` lists |
| R28 | Shared: Fold change and Statistics panels (`install_fold_change_controls`, `make_statistics_panel`) | todo | On every plot page |
| R29 | Shared: the multi-select pickers (`open_multi_select`: Timepoints, Series) | todo | The `multi` kind lacks All/None, pick order and the page's readout |

### 4.4 Analyze (step 6.2)

| # | Page | State | Evidence / note |
|---|---|---|---|
| A1 | Analyze form — Input card | todo | `analyze/run_spec._collect_run_spec` reads the bound state, not the widgets |
| A2 | Analyze form — Channels | todo | |
| A3 | Analyze form — Segmentation | todo | |
| A4 | Analyze form — Nanowells section | todo | |
| A5 | Analyze form — QC section | todo | |
| A6 | Analyze form — Advanced, schema and storage options | todo | |
| A7 | Analyze form — foot (Run pipeline, its reason) and Presets / Copy from a run | todo | Preflight and validation read the same state |
| A8 | Analyze Run card | todo | |

### 4.5 Datasets (step 6.3)

| # | Page | State | Evidence / note |
|---|---|---|---|
| D1 | Concatenate | todo | |
| D2 | Subset | todo | |
| D3 | Merge plates | todo | |
| D4 | Validate | done | `tests/test_validate_controls_are_specs.py` and the page's walk. Apply repairs and Complete this run are action specs on `ValidateState`, placed in `tool_page`'s foot row; Apply repairs says why it is greyed. The dataset PathField is being converted now that PATH is a PathField |
| D5 | OME import | todo | |
| D6 | CZI import | todo | |
| D7 | ND2 import | todo | |
| D8 | Import loose files | todo | |
| D9 | Watch folder | doing | `tests/test_watch_folder_controls_are_specs.py` and the page's walk. Settings are `WatchFolderState`; the checkbox is a spec, greyed with a reason while a watch runs. The two decimal spin boxes and the folder field are being converted with the new decimal NUMBER and PathField PATH |
| D10 | Job Queue | todo | |

### 4.6 Dialogs (step 6.4)

| # | Dialog | State | Evidence / note |
|---|---|---|---|
| G1 | Add / edit remote server (`analyze/remote_dialog.RemoteFormDialog`) | todo | |
| G2 | SSH key wizard (`SSHKeyWizardDialog`, also shown as a page) | todo | |
| G3 | Bootstrap log (`BootstrapLogDialog`) | todo | |
| G4 | Manage remotes (`ManageRemotesDialog`) | todo | |
| G5 | Remote storage (`analyze/remote_storage_dialog.RemoteStorageDialog`) | todo | |
| G6 | Granted node log (`analyze/granted_node_log_dialog.GrantedNodeLogDialog`) | todo | |
| G7 | Scheduler test (`analyze/scheduler_test_dialog.SchedulerTestDialog`) | todo | |
| G8 | Background map (`analyze/bg_map.py`) | todo | |
| G9 | Copy analysis (`review/core/recipe_view.CopyAnalysisDialog`) | todo | |
| G10 | Reset analysis (`review/core/reset_scopes_view.ResetAnalysisDialog`) | todo | |
| G11 | Dataset tools list (`ui/dataset_tools.DatasetToolsList`) | todo | |
| G12 | Local storage (`ui/local_storage_view.StorageDialog`) | todo | |
| G13 | Nanowells pop-out (`review/features/nanowell/tab_view._PopoutWindow`) | todo | |
| G14 | Cell Gating optimizer (`review/features/home/cell_gating/optimizer_view.py`) | todo | |
| G15 | Quick replicates (`review/features/home/groups/controller.py`) | todo | |
| G16 | Playground nanowell window (`review/features/image_browser/playground/nanowell_view.py`) | todo | |
| G17 | smFISH dialog (`review/features/smfish/tab_view.py`) | todo | |
| G18 | Multi-select (`widgets/multi_select.py`) and saved selections (`widgets/saved_selections_list.py`) | todo | Bare widgets with no app knowledge: may be declined if a spec would add app coupling to `widgets/` |
| G19 | Curve windows (`ui/dialog_chrome.curve_window`) | todo | |

### 4.7 Shell (ask the user first)

| # | Item | State | Evidence / note |
|---|---|---|---|
| S1 | Title bar, rail, Review / Analyze / Datasets switch, phone shell chrome | todo | Not to be started without the user's go-ahead |

### 4.8 Ratchets

| # | Item | State | Evidence / note |
|---|---|---|---|
| X1 | Lower `test_monolith_budgets` / `test_complexity_ratchet` entries as hand-written builders go | todo | Lowered per page row; never raised |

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
done: 16
doing: 3
todo: 66
declined: 1
<!-- /counts -->
