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
| H01 | `review/core/band_fixed_actions.py` | `#BandTabSources` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H02 | `review/core/fold_change_controls_view.py` | `#FoldChangePairsRow` | exempt | done | Lookup handle: three tests find the fold-change pairs row by it. In `UNSTYLED_NAMES` under that reason |
| H03 | `review/core/fold_change_pairing_view.py` | `#PairingEditor` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H04 | `review/core/fold_change_variable_pairing_view.py` | `#fcPairByVariable` | exempt | done | Lookup handle: `tests/test_fold_change_variable_pairing_view.py` presses it by name. In `UNSTYLED_NAMES` under that reason |
| H05 | `review/core/fold_change_variable_pairing_view.py` | `#fcPairValue` | exempt | done | Lookup handle: `tests/test_fold_change_variable_pairing_view.py` drives the value combo by it. In `UNSTYLED_NAMES` under that reason |
| H06 | `review/core/fold_change_variable_pairing_view.py` | `#fcPairVariable` | exempt | done | Lookup handle: `tests/test_fold_change_variable_pairing_view.py` drives the variable combo by it. In `UNSTYLED_NAMES` under that reason |
| H07 | `review/core/inspector_panels.py` | `#InspectorPanel` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H08 | `review/features/barplot/ratio_baseline_view.py` | `#barRelValue` | exempt | done | Lookup handle: the Bar relative-to tests drive the value combo by it. In `UNSTYLED_NAMES` under that reason |
| H09 | `review/features/barplot/ratio_baseline_view.py` | `#barRelVariable` | exempt | done | Lookup handle: the Bar relative-to tests drive the variable combo by it. In `UNSTYLED_NAMES` under that reason |
| H10 | `review/features/export/style.py` | `#StylePark` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H11 | `review/features/home/groups/tab_view.py` | `#QuickReplicatesField` | exempt | done | Lookup handle: `home/groups/tab_view.py` finds each Quick Replicates field pair by it (`findChildren`). In `UNSTYLED_NAMES` under that reason |
| H12 | `review/features/home/sample_map/_phone.py` | `#SampleMapScroll` | exempt | done | Named in the phone layout snapshot's widget paths (`tests/fixtures/phone_snapshot_baseline.json`); dropping it changes a recorded key only a full re-record can verify. In `UNSTYLED_NAMES` under that reason |
| H13 | `review/features/home/triage/tab_view.py` | `#TriageTable` | exempt | done | Named in the phone layout snapshot's widget paths (`tests/fixtures/phone_snapshot_baseline.json`); dropping it changes a recorded key only a full re-record can verify. In `UNSTYLED_NAMES` under that reason |
| H14 | `review/features/image_browser/image_table/builder_view.py` | `#ITBLutCentre` | exempt | done | Lookup handle: `tests/test_image_table_nanowell_frames_ux.py` finds the centre box by it. In `UNSTYLED_NAMES` under that reason |
| H15 | `review/features/image_browser/image_table/builder_view.py` | `#ITBLutPerCell` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H16 | `review/features/image_browser/image_table/builder_view.py` | `#ImageTableChannelPage` | exempt | done | Lookup handle: `tests/test_image_table_builder_shelf.py` reads it to identify the shelf's channel page. In `UNSTYLED_NAMES` under that reason |
| H17 | `review/features/image_browser/image_table/colour_key_view.py` | `#ImageTableColourKey` | exempt | done | Lookup handle: `tests/test_image_table_nanowell_frames_app.py` tells the colour key from the cell pictures by it. In `UNSTYLED_NAMES` under that reason |
| H18 | `review/features/image_browser/image_table/tab_view.py` | `#ImageTableControls` | exempt | done | Lookup handle: `tests/test_phone_layout_app.py` finds the Image Table's controls by it. In `UNSTYLED_NAMES` under that reason |
| H19 | `review/features/nanowell/anchor_queue_view.py` | `#NanowellQueueLabel` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H20 | `review/features/nanowell/details_view.py` | `#NanowellDetails` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H21 | `review/features/nanowell/sections_panel.py` | `#NanowellDisplaySection` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H22 | `review/features/nanowell/status_view.py` | `#NanowellStatusLine` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H23 | `review/features/nanowell/subset_view.py` | `#NanowellSubsetEditor` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H24 | `review/features/nanowell/tab_view.py` | `#NanowellPopoutControls` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H25 | `review/features/nanowell/tab_view.py` | `#NanowellZoomLabel` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H26 | `review/features/nanowell/tab_view.py` | `#_nw_display_range_btn` | exempt | done | Lookup handle: `nanowell/tab_view.py` says the page's same-button check reads it. In `UNSTYLED_NAMES` under that reason |
| H27 | `review/features/nanowell/window_view.py` | `#NanowellWindowStrip` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H28 | `review/features/preview/panel_view.py` | `#ReviewImageRange` | exempt | done | Lookup handle: `tests/test_review_image_lut.py` finds the Review image's range page by it. In `UNSTYLED_NAMES` under that reason |
| H29 | `widgets/card.py` | `#CardBody` | exempt | done | Named in the phone layout snapshot's widget paths (`tests/fixtures/phone_snapshot_baseline.json`); dropping it changes a recorded key only a full re-record can verify. In `UNSTYLED_NAMES` under that reason |
| H30 | `widgets/color_mark.py` | `#ColorButton` | exempt | done | Painted in code: paints its swatch in `paintEvent`. In `UNSTYLED_NAMES` under that reason |
| H31 | `widgets/color_mark.py` | `#ColorMark` | exempt | done | Painted in code: paints its mark in `paintEvent`. In `UNSTYLED_NAMES` under that reason |
| H32 | `widgets/colour_page.py` | `#ColourPage` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H33 | `widgets/flow_layout.py` | `#FlowBreak` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H34 | `widgets/form_grid.py` | `#FormGrid` | exempt | done | Named in the phone layout snapshot's widget paths (`tests/fixtures/phone_snapshot_baseline.json`); dropping it changes a recorded key only a full re-record can verify. In `UNSTYLED_NAMES` under that reason |
| H35 | `widgets/inspector.py` | `#InspectorCrumb` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H36 | `widgets/inspector.py` | `#InspectorHeader` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H37 | `widgets/inspector.py` | `#InspectorPage` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H38 | `widgets/inspector.py` | `#InspectorPageBody` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H39 | `widgets/inspector.py` | `#InspectorTabs` | exempt | done | Lookup handle: `tests/test_segmented_control_is_styled.py` holds that naming the control changes nothing it draws; a rule keyed on it would break that. In `UNSTYLED_NAMES` under that reason |
| H40 | `widgets/inspector.py` | `#InspectorTitle` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H41 | `widgets/labelled_field.py` | `#LabelledField` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H42 | `widgets/lut_selector.py` | `#LutList` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H43 | `widgets/mpl_toolbar.py` | `#MplToolbarGroup` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H44 | `widgets/multi_select.py` | `#MultiSelect` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H45 | `widgets/notice_badge.py` | `#NoticeBadge` | exempt | done | Painted in code: paints its pip in `paintEvent` (its tone is painted, not a sheet). In `UNSTYLED_NAMES` under that reason |
| H46 | `widgets/plate_progress.py` | `#PlateLegendChips` | exempt | done | Named in the phone layout snapshot's widget paths (`tests/fixtures/phone_snapshot_baseline.json`); dropping it changes a recorded key only a full re-record can verify. In `UNSTYLED_NAMES` under that reason |
| H47 | `widgets/range_page.py` | `#RangePage` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H48 | `widgets/run_dashboard.py` | `#StageRailHead` | exempt | done | Lookup handle: `widgets/plate_progress.py` finds the rail's stage headings by it (`findChildren`). In `UNSTYLED_NAMES` under that reason |
| H49 | `widgets/saved_selections_list.py` | `#RowDot` | exempt | done | Painted in code: a `ColorButton`, painted in `paintEvent`. In `UNSTYLED_NAMES` under that reason |
| H50 | `widgets/saved_selections_list.py` | `#SavedSelectionsPage` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |
| H51 | `widgets/selection_footer.py` | `#SelectionFooter` | drop | done | Nothing reads the name and nothing styles it: the widget is styled by a property, a role or the theme's defaults, or is a structural holder. Dropped: the `setObjectName` line removed |

With all 51 resolved, `UNRESOLVED_WHEN_REVIVED` and its liveness test are removed: the guard passes with no roster,
and still fails on a new unstyled name (`setObjectName("ZzUnstyledProbe")` added to `widgets/selection_footer.py`:
`AssertionError … #ZzUnstyledProbe`). The 448 test files that name a changed module pass (6,145 passed, 18 skipped).
None of the dropped names appears in the phone layout snapshot's baseline or in any other file.

## Mutations no test caught

Each row is `done` when a test fails on the mutation with an `AssertionError` naming the problem, shown by making the
mutation and running the test.

| # | Site | Mutation | Action | State | Evidence |
|---|---|---|---|---|---|
| M06 | `services/remote_config.py::_parse_entry` | A whitespace-only `ssh_alias` is accepted (drop `or not alias.strip()`) | test | done | `test_remote_config.py::test_load_remotes_refuses_a_bad_config[blank_alias]` (`ssh_alias = "   "`); fails on the mutation with `Failed: DID NOT RAISE ValueError` |
| M12 | `review/features/image_browser/cell_browser/collect.py` | The natural-key sort ignores its direction (`reverse=not sk.ascending` → `reverse=sk.ascending`) | test | done | `test_cell_browser_sort.py::test_sort_by_fov_is_natural_and_follows_its_direction`, fields of view 2, 10, 1 both ways; fails on the mutation with `AssertionError: fields of view in the order […], not […]`, both cases |
| M19 | `datasets/czi_import/czi_import_compute.py::strip_czi_suffix` | Its fallback for a name without the suffix (`Path(name).stem or name` → `name`) | test | done | A `("Plate7.tif", "Plate7")` case in both converters' suffix tests; fails on the mutation with `AssertionError: assert 'Plate7.tif' == 'Plate7'`, CZI and ND2 alike. The docstrings said any other name came back unchanged; `default_dest` depends on the extension going (unchanged, the destination would be the source file), so the docstrings were corrected rather than the code |
| M21 | `review/domain/size_classes.py::_bound` | A zero bound counts as a bound (`f > 0` → `f >= 0`) | test | done | A `("DCs", 0, 0)` case in `test_nanowell_size_classes.py::test_an_incomplete_rule_says_what_is_missing_and_classifies_nothing`; fails on the mutation with `AssertionError: assert '' == 'DCs needs a minimum or a maximum area.'` |
| M30 | `util/schema_infer.py` | A single-value numeric slot is claimed as the FOV (`len(set(col)) < 2` → `< 1`) | test | done | A `single_value_slot_is_not_claimed_as_fov` case in `test_schema_and_gating_domains.py::test_the_inferred_schema`; fails on the mutation with `AssertionError` (`…fov:timepoint` against `…ignore:timepoint`) |

## Counts

Derived from the rows.

- Rows: 56 — 56 done
- Hooks: 27 drop, 24 exempt
