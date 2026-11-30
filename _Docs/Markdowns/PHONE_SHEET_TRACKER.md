# Phone Controls sheet: fit and the design — tracker

A remediation tracker (CLAUDE.md §6.1), deleted by the PR that closes its last row.

**The report.** On a phone, the user found that many panels do not fit, that buttons and descriptions wrap over
several lines, and that controls do not look like the design renders. The Nanowells pages are the worst.

**The design** is `_Docs/design/surfaces_mockup.html` (the phone sheet: a header with a grab handle, ‹, a crumb
above the title and **Close**; rows with the caption on the left and the control or the value and › on the right,
divided by hairlines) and `_Docs/design/design_language_mockup.html` (a segmented control is one track with the
chosen segment filled; a switch in an inspector row; controls 28 high, radius 4).

**How it is measured.** `scratchpad/phone_pages.py` (session tooling) runs the every-page harness on a phone held
upright, opens every page's Controls sheet, shows each of its tabs and presses every row that opens a page, saving
the window and the sheet's content at full length, and runs the harness's checks on each stop. Before this, the tour
opened the sheet's pages on the Nanowells page only, and found few of them there (the band lent to the closed sheet
is hidden, so its rows were skipped); the pressed-open fit test opens them all but without phone layout's touch
sizes. No check saw a control running off the sheet's right edge inside a scroll area.

## Decisions (the user's)

- **On/off rows:** a single setting is its caption on the left and a switch on the right; a list of several (Layers,
  Timepoints) is its items each with a small checkbox on the right, under All / None. Same choices, different control.
- **Presets with descriptions** (Layers' *Show as*): each a two-line list row, the name and its description in small
  grey text beneath, pressed as a whole; no button box.
- **Nanowells Conditions:** a row *Match* with a pop-up *All conditions* / *Any condition* in place of the sentence
  "Use the nanowells that meet … of these conditions"; the Saved row gets a ⋯ menu holding Save, Rename and Delete;
  *Add condition* is a row; Reset and Apply sit at the foot, Apply the primary.
- **Close and Back stay ✕ and ‹** (ARCHITECTURE.md §8), flat.

## Rows

| # | Item | State | Evidence / note |
|---|---|---|---|
| P1 | The sheet's Data · Appearance · Detail (and the plot card's theme toggle) draw as separate bordered buttons: the segmented control's rules select `#SegmentedControl`, which the inspector (`InspectorTabs`) and the plot card (`PlotCardThemeToggle`) rename; and a chosen segment is filled `Colors.control`, not the design language's selected fill | done | The rules select the class; the chosen segment takes `Colors.selected` (the mode switch, the rail and segmented controls share the fill). `tests/test_segmented_control_is_styled.py`: on main the renamed control draws differently from an unrenamed one, and the chosen segment is `#1d2633` |
| P2 | The phone tour opens no page's Controls-sheet tabs or the pages behind its rows, except two Nanowells pages | todo | `tests/_page_tour.py::_controls_sheet` / `INSPECTOR_PAGES_OF` |
| P3 | The pressed-open fit test measures desk-sized controls in a phone-sized sheet (no `theme.set_touch_unit`, no UI scale) | todo | `tests/test_a_spec_page_fits_once_its_row_is_pressed.py::test_the_page_fits_a_phone` |
| P4 | No check sees a control cut off at a scroll area's right edge (the *Show* segmented control on every plot's Appearance tab) | todo | `tests/_layout_checks.py` |
| P5 | The sheet's header: a boxed ‹ and a tall boxed ✕ | done | Close was an `IconButton` renamed `InspectorClose`, which matched none of the rules that make an icon button flat; Back was a plain `QToolButton` under the generic boxed rule. Close keeps its own name (identified by the `inspectorClose` property), and Back has a flat rule in `ui/shell_frame.py`, its chevron in the accent. The ✕ and ‹ stay symbols: ARCHITECTURE.md §8, *Revised against the published guidance*, chose them over the mock-up's **Close**. `tests/test_inspector_header_is_flat.py`, at the desk and at touch sizes; on main Back draws a `#1d2633` face |
| P6 | A row that opens a page is a large boxed button, often with no value (*Color & split ›*, *Fold change ›*); the design's is a list row: caption, value, › | doing | `widgets/list_row.make_list_row` paints such a button as a list row (title left, value right in the secondary ink, ›, no face); `inspector_panels.as_display_row` and a `PAGE_ROW` spec on an inspector page use it, and the phone sheet's form (`BandForm`) draws every `bandPanel=row` button as the row's value and › with its title in the label column, the row's label pressing it (`_PressThrough`). The desk band keeps band buttons. `tests/test_inspector_rows_follow_the_design.py::test_a_row_that_opens_a_page_on_an_inspector_page_is_a_list_row_with_no_button_face`, `::test_a_row_that_opens_a_page_in_the_phone_sheet_is_pressed_by_its_label`. Not yet seen red against the old code (the parent runs the tests). `MultiSelectButton` faces (*Timepoints: none*) and hand-built `… ›` buttons are not converted |
| P7 | The Nanowells Data and Display pages stack each caption above a half-width control (`sections_panel.PageSection.add_scope`); the design's rows put the caption beside the control | todo | *SUBSET* above *Subset*; the *Rim focus* percentage and the *Smoothing* window as bare number boxes on lines of their own |
| P8 | The Nanowells *Conditions* page: its sentence wraps round a combo, and *Save / Rename / Delete* and *Add condition / Clear / Reset / Apply* wrap or crowd | todo | Decisions: *Match* row, ⋯ menu, *Add condition* row, Reset and Apply at the foot |
| P9 | Every plot's Appearance tab gives its settings a 96–273 px sliver of the sheet (114 px on most); the *Reset / Save preset / Export…* row and the "N settings not offered" line take the rest | todo | `sliver` finding on 19 pages (mini dataset) |
| P10 | A segmented control wider than the sheet (*Show*: Bars, Beeswarm, Violin, Histogram) is cut off rather than given another form | todo | |
| P11 | Response Curves ▸ Curves: the X field needs 513 px in a 432 px sheet and its placeholder is cut off | todo | `scroll` / `sheet` findings |
| P14 | A combo or field takes the width of its longest entry: Scatter ▸ Axes needs 838 px of a 432 px sheet, Image Table ▸ Cell 771, Correlation ▸ Features 751, Response Curves ▸ Curves 513 | doing | `ui.controls.build.ColumnRows` rows: caption (`widgets/elided_label.ElidedLabel`, one line, elided, tooltip) left in a shared column, the control right; `fit_to_row` gives every pop-up `AdjustToMinimumContentsLengthWithIcon` / 8 characters. At the source: Scatter's Axes page dropped its `LabelledField` host and `AdjustToContents`; Response Curves ▸ Curves moved from a `FormGrid` to `ColumnRows`; Correlation ▸ Features' list rows (`CheckRow`) give way. Measured on the mini dataset at the desk: Axes 171 px minimum, Cell 175, Features 94, Curves 152. `tests/test_inspector_rows_follow_the_design.py::test_scatter_axes_rows_…`, `::test_a_long_caption_is_cut_short_…`. Not yet seen red against the old code |
| P15 | Single on/off settings are left-hand checkboxes; the decision is a switch on the right | doing | `build_control(inspector_row=True)` builds a CHECKBOX (and a SWITCH) as `ToggleSwitch(trailing=True)`: caption left, track at the right edge, the row's width, the same adapter; `render_rows` passes it for an `inspector` host (`ColumnRows`), and `ui/controls/sheet.rebuild_for_sheet` for the phone sheet's copy. A form card, a dialog and a band keep check boxes; Analyze's background map passes `ColumnRows(inspector=False)`. `tests/test_inspector_rows_follow_the_design.py::test_a_checkbox_on_an_inspector_page_is_a_switch_…`, `::test_a_checkbox_in_a_form_stays_a_checkbox_…`. Not yet seen red against the old code |
| P16 | Lists of on/off items (Layers) are left-hand checkboxes with large boxes; the decision is items with a small checkbox on the right, under All / None | doing | `widgets/check_row.CheckRow` (label left, small box right, the row pressable) is every `MultiSelect` row; `ui.controls.build.render_check_list` renders check-box specs as a `CheckList` (All / None over a `CheckRow` each), and `render_rows` uses it for a group made only of check boxes on an inspector page. Layers is hand-built (`nanowell/tab_view._layers_button`, `put` → `build_control`), so it is left to the Nanowells worker: it should call `render_check_list(page, [layer_spec(...) …], binder, registry=reg)` and add the returned list to its layout. `tests/test_inspector_rows_follow_the_design.py::test_correlation_features_are_check_rows_…`, `::test_a_group_of_checkbox_specs_…`. Not yet seen red against the old code |
| P17 | Layers' *Show as* presets are boxed buttons with a description line under each; the decision is two-line rows | todo | Decisions |
| P13 | Other self-naming widgets renamed by a host, which then match none of their class's rules: `PlotGroupsDrawer` (a `CollapsibleSection`, its frame rule `#CollapsibleSection`). `DatasetButton` and `RailToggle` (renamed `IconButton`s) and `InspectorDock` carry full rules of their own; `ReviewImageRange`, `RemoteNodeDot` and `RowDot` paint themselves | todo | Found by scanning for classes that set their own object name in `__init__` and instances renamed after; outside the phone sheet |
| P12 | Nanowells Array ▸ Appearance: *Image* is shown with no label; Extremes ▸ Appearance: *Largest & smallest* the same | todo | `spec label` findings |

## Counts

<!-- counts -->
done: 2
doing: 4
todo: 11
declined: 0
<!-- /counts -->
