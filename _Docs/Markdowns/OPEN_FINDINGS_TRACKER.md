# Open findings tracker

A remediation tracker (CLAUDE.md §6.1) for what the test suite reduction (PR #1387) left open: the style hooks the
revived `tests/test_theme_selectors.py` guard holds in `UNRESOLVED_WHEN_REVIVED`, and the five mutations of its
thirty-mutation sample that no test caught. Every row changes in the commit that closes it; the file is deleted by the
pull request that closes its last row.

## Style hooks

A hook nothing styles is resolved one of two ways. **exempt**: the name is a handle code or a test reads, or the
widget paints itself, so it goes into `UNSTYLED_NAMES` with its reason. **drop**: nothing reads it, so the
`setObjectName` call goes. A row is `done` when its hook is out of `UNRESOLVED_WHEN_REVIVED` and the guard passes.
Method: each name was searched for across every `.py` file (quoted, and as `#Name`) other than the call that sets it,
and across the repository's other files.

| # | Module | Hook | Action | State | Reason |
|---|---|---|---|---|---|
| H01 | `review/core/band_fixed_actions.py` | `#BandTabSources` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H02 | `review/core/fold_change_controls_view.py` | `#FoldChangePairsRow` | exempt | open | Lookup handle: three tests find the fold-change pairs row by it |
| H03 | `review/core/fold_change_pairing_view.py` | `#PairingEditor` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H04 | `review/core/fold_change_variable_pairing_view.py` | `#fcPairByVariable` | exempt | open | Lookup handle: `tests/test_fold_change_variable_pairing_view.py` presses it by name |
| H05 | `review/core/fold_change_variable_pairing_view.py` | `#fcPairValue` | exempt | open | Lookup handle: `tests/test_fold_change_variable_pairing_view.py` drives the value combo by it |
| H06 | `review/core/fold_change_variable_pairing_view.py` | `#fcPairVariable` | exempt | open | Lookup handle: `tests/test_fold_change_variable_pairing_view.py` drives the variable combo by it |
| H07 | `review/core/inspector_panels.py` | `#InspectorPanel` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H08 | `review/features/barplot/ratio_baseline_view.py` | `#barRelValue` | exempt | open | Lookup handle: the Bar relative-to tests drive the value combo by it |
| H09 | `review/features/barplot/ratio_baseline_view.py` | `#barRelVariable` | exempt | open | Lookup handle: the Bar relative-to tests drive the variable combo by it |
| H10 | `review/features/export/style.py` | `#StylePark` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H11 | `review/features/home/groups/tab_view.py` | `#QuickReplicatesField` | exempt | open | Lookup handle: `home/groups/tab_view.py` finds each Quick Replicates field pair by it (`findChildren`) |
| H12 | `review/features/home/sample_map/_phone.py` | `#SampleMapScroll` | exempt | open | Named in the phone layout snapshot's widget paths (`tests/fixtures/phone_snapshot_baseline.json`); dropping it changes a recorded key only a full re-record can verify |
| H13 | `review/features/home/triage/tab_view.py` | `#TriageTable` | exempt | open | Named in the phone layout snapshot's widget paths (`tests/fixtures/phone_snapshot_baseline.json`); dropping it changes a recorded key only a full re-record can verify |
| H14 | `review/features/image_browser/image_table/builder_view.py` | `#ITBLutCentre` | exempt | open | Lookup handle: `tests/test_image_table_nanowell_frames_ux.py` finds the centre box by it |
| H15 | `review/features/image_browser/image_table/builder_view.py` | `#ITBLutPerCell` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H16 | `review/features/image_browser/image_table/builder_view.py` | `#ImageTableChannelPage` | exempt | open | Lookup handle: `tests/test_image_table_builder_shelf.py` reads it to identify the shelf's channel page |
| H17 | `review/features/image_browser/image_table/colour_key_view.py` | `#ImageTableColourKey` | exempt | open | Lookup handle: `tests/test_image_table_nanowell_frames_app.py` tells the colour key from the cell pictures by it |
| H18 | `review/features/image_browser/image_table/tab_view.py` | `#ImageTableControls` | exempt | open | Lookup handle: `tests/test_phone_layout_app.py` finds the Image Table's controls by it |
| H19 | `review/features/nanowell/anchor_queue_view.py` | `#NanowellQueueLabel` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H20 | `review/features/nanowell/details_view.py` | `#NanowellDetails` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H21 | `review/features/nanowell/sections_panel.py` | `#NanowellDisplaySection` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H22 | `review/features/nanowell/status_view.py` | `#NanowellStatusLine` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H23 | `review/features/nanowell/subset_view.py` | `#NanowellSubsetEditor` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H24 | `review/features/nanowell/tab_view.py` | `#NanowellPopoutControls` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H25 | `review/features/nanowell/tab_view.py` | `#NanowellZoomLabel` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H26 | `review/features/nanowell/tab_view.py` | `#_nw_display_range_btn` | exempt | open | Lookup handle: `nanowell/tab_view.py` says the page's same-button check reads it |
| H27 | `review/features/nanowell/window_view.py` | `#NanowellWindowStrip` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H28 | `review/features/preview/panel_view.py` | `#ReviewImageRange` | exempt | open | Lookup handle: `tests/test_review_image_lut.py` finds the Review image's range page by it |
| H29 | `widgets/card.py` | `#CardBody` | exempt | open | Named in the phone layout snapshot's widget paths (`tests/fixtures/phone_snapshot_baseline.json`); dropping it changes a recorded key only a full re-record can verify |
| H30 | `widgets/color_mark.py` | `#ColorButton` | exempt | open | Painted in code: paints its swatch in `paintEvent` |
| H31 | `widgets/color_mark.py` | `#ColorMark` | exempt | open | Painted in code: paints its mark in `paintEvent` |
| H32 | `widgets/colour_page.py` | `#ColourPage` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H33 | `widgets/flow_layout.py` | `#FlowBreak` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H34 | `widgets/form_grid.py` | `#FormGrid` | exempt | open | Named in the phone layout snapshot's widget paths (`tests/fixtures/phone_snapshot_baseline.json`); dropping it changes a recorded key only a full re-record can verify |
| H35 | `widgets/inspector.py` | `#InspectorCrumb` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H36 | `widgets/inspector.py` | `#InspectorHeader` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H37 | `widgets/inspector.py` | `#InspectorPage` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H38 | `widgets/inspector.py` | `#InspectorPageBody` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H39 | `widgets/inspector.py` | `#InspectorTabs` | exempt | open | Lookup handle: `tests/test_segmented_control_is_styled.py` holds that naming the control changes nothing it draws; a rule keyed on it would break that |
| H40 | `widgets/inspector.py` | `#InspectorTitle` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H41 | `widgets/labelled_field.py` | `#LabelledField` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H42 | `widgets/lut_selector.py` | `#LutList` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H43 | `widgets/mpl_toolbar.py` | `#MplToolbarGroup` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H44 | `widgets/multi_select.py` | `#MultiSelect` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H45 | `widgets/notice_badge.py` | `#NoticeBadge` | exempt | open | Painted in code: paints its pip in `paintEvent` (its tone is painted, not a sheet) |
| H46 | `widgets/plate_progress.py` | `#PlateLegendChips` | exempt | open | Named in the phone layout snapshot's widget paths (`tests/fixtures/phone_snapshot_baseline.json`); dropping it changes a recorded key only a full re-record can verify |
| H47 | `widgets/range_page.py` | `#RangePage` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H48 | `widgets/run_dashboard.py` | `#StageRailHead` | exempt | open | Lookup handle: `widgets/plate_progress.py` finds the rail's stage headings by it (`findChildren`) |
| H49 | `widgets/saved_selections_list.py` | `#RowDot` | exempt | open | Painted in code: a `ColorButton`, painted in `paintEvent` |
| H50 | `widgets/saved_selections_list.py` | `#SavedSelectionsPage` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |
| H51 | `widgets/selection_footer.py` | `#SelectionFooter` | drop | open | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder |

## Mutations no test caught

Each row is `done` when a test fails on the mutation with an `AssertionError` naming the problem, shown by making the
mutation and running the test.

| # | Site | Mutation | Action | State | Evidence |
|---|---|---|---|---|---|
| M06 | `services/remote_config.py::_parse_entry` | A whitespace-only `ssh_alias` is accepted (drop `or not alias.strip()`) | test | open | — |
| M12 | `review/features/image_browser/cell_browser/collect.py` | The natural-key sort ignores its direction (`reverse=not sk.ascending` → `reverse=sk.ascending`) | test | open | — |
| M19 | `datasets/czi_import/czi_import_compute.py::strip_czi_suffix` | Its fallback for a name without the suffix (`Path(name).stem or name` → `name`) | test | open | — |
| M21 | `review/domain/size_classes.py::_bound` | A zero bound counts as a bound (`f > 0` → `f >= 0`) | test | open | — |
| M30 | `util/schema_infer.py` | A single-value numeric slot is claimed as the FOV (`len(set(col)) < 2` → `< 1`) | test | open | — |

## Counts

Derived from the rows.

- Rows: 56 — 56 open
- Hooks: 27 drop, 24 exempt
