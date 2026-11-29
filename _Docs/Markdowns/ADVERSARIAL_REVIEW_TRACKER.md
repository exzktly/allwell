# Adversarial review of #1374, #1375 and the design-language follow-up

A remediation tracker (CLAUDE.md §6.1): the adversarial pass over pull requests #1374 (one inspector in place of
the app's pop-ups) and #1375 (the design language), and over the branch that finished the design language. Six
reviewers took one slice each:

- A: the inspector machinery of #1374.
- B: the feature pages #1374 moved.
- C: the shared chrome of #1375.
- D: the tokens, palettes, widgets and guards of #1375.
- E: the feature and pane restyles of #1375, and CI.
- F: the follow-up branch.

A row is `done` only with a test that fails without its fix. A row that turns out not to be a defect is `declined`,
with the reason. This file is deleted by the pull request that closes its last row.

| ID | Severity | Where | Defect | State | Evidence |
|---|---|---|---|---|---|
| E1 | high | `review/features/stats/controller.py` | Statistics folds its text report away. A declined run's reason, and the whole result of Dunnett, paired and two-way ANOVA (prose only, with no Comparisons rows), are invisible | done | `open_the_report_when_it_holds_the_result` after every run; `test_stats_h_tests_are_wired.py::test_a_test_whose_result_is_prose_shows_it` and the declined-run test fail without it |
| E2 | high | `analyze/remote_dialog.py`, `ui/dialog_chrome.py` | In Add/Edit remote server, Enter runs Test SSH instead of Add/Save: the footer's primary is not the dialog's default | done | `dialog_chrome.footer` makes its primary the default; `test_enter_in_the_form_adds_the_server_and_tests_nothing` fails without it |
| E3 | low | `review/features/barplot/controller.py` | Pool replicates' tooltip refresh is under the reset button's branch, not the pool button's | done | the tooltip refresh is back under the pool button's branch; `test_pool_replicates_says_why_it_is_off_even_without_a_reset_button` fails without it |
| E4 | low | `datasets/job_queue/view.py` | The empty state's Add job opens its menu under the toolbar's Add job | done | `JobQueuePage.add_menu_anchor` opens under the button pressed; `test_the_empty_state_s_add_job_opens_its_menu_under_itself` fails without it |
| A1 | high | `review/features/scatter/tp_selector_view.py` | Scatter's Timepoints page writes to the dict it was opened with; a well click replaces that dict (`update_scatter_menus`), so every later tick changes nothing the plot reads. Also found by B (B1) | done | `open_timepoint_selector` reads the dict through a getter at each change; `test_scatter_timepoints_page_writes_the_live_state.py` fails without it, on both modes |
| A2 | high | `review/core/inspector_service.py`, `review/core/load_controller.py` | A page pushed in the inspector survives a dataset load onto the same page and applies the old dataset's list (timepoints) to the new one | declined | not reachable: a dataset load always lands on Home (`view_state.restore`, `prefer_home`; Home is in every profile), so the page changes and `sync` gives the pushed page back. Measured in the real app: with a Timepoints page open on Bar Plots, `_load_path` gave it back with or without a fix. The reviewer's probe simulated the load without the restore |
| A3 | medium | `review/core/inspector_service.py` `show_detail`, `review/features/nanowell/tab_view.py` | A Nanowells redraw off screen (`reveal=False`) puts its detail in whatever page's Detail tab is on show | done | `show_detail(reveal=False)` does nothing while its anchor is off screen, and Nanowells clears only its own detail; `test_a_redraw_of_a_page_off_screen_leaves_the_detail_tab_to_the_page_on_screen` fails without it |
| A4 | medium | `widgets/inspector.py` | A page whose owner is deleted while it is lent stays on show, then leaks as a top-level window (Image Table channel ⚙ page after its channel is removed) | done | the inspector deletes a lent widget when the widget it was lent from is destroyed, and one with no home to go back to, instead of making it a window; `test_a_page_goes_with_the_widget_it_was_lent_from` fails without the connection |
| A5 | low | `widgets/inspector.py` `_lend` | A widget lent from a nested layout comes back hidden and out of its layout; no live site found | done | `_place_in` finds the widget's box layout among its home's nested layouts; `test_a_widget_from_a_nested_row_goes_back_to_its_row_shown` fails asking only the top layout |
| A6 | low | `review/core/inspector_service.py` docstrings, `tests/test_properties_panel_keys.py` | Docstrings still describe four tabs and Display and Style buttons; a test cites the deleted `style_tab.py` | todo | |
| B2 | medium | `review/features/preview/panel_view.py`, `widgets/range_page.py` | Segmentation Brightness: changing only one bound (the other blank or `auto`) applies nothing, though the renderer is built to take one bound | done | a field edited with the other left open (blank or `auto`) commits the bound; `test_segmentation_brightness_takes_one_bound.py` fails without it (3 of 4) |
| B3 | low | `review/features/multivariate/feature_picker_view.py` | The Features row keeps its old "N of M" after a load or channel change | todo | |
| B4 | low | `README_WellViewer.md` | The manual names Problem ▾, Style › Export and old Share entries | todo | |
| C1 | high | `review/features/scatter/tab_view.py` `_set_mode` | Switching Scatter's mode leaves the other mode's Appearance page in the inspector; style edits go to a figure not on screen | done | `inspector_service.page_mode_changed`, called by Scatter's `_set_mode`, replaces the Appearance and Detail tabs and keeps the Data page; `test_scatter_modes_fill_the_inspector.py::test_a_mode_change_swaps_the_appearance_page_and_keeps_the_data_page` fails without it |
| C2 | high | `review/core/inspector_panels._is_current`, `tab_controller` order | Arriving on Scatter in One-per-well mode shows the Cells page's Appearance; a test pins the ambiguity | done | a page declares its mode (`inspector_panels.set_page_mode`) and `_is_current` answers by it; `::test_arriving_in_one_per_well_mode_shows_that_mode_s_appearance` (reads the decision as the inspector is filled) and `test_a_page_that_says_its_mode_is_answered_by_its_mode_before_the_band_shows_it` fail without it |
| C3 | medium | `review/core/inspector_service._level_page_actions` | The inspector's cap keeps the band's height from when it opened; a band that wraps later is taller than its cap | todo | |
| C4 | low | `review/core/channel_state_controller.py` | The Plotting band's ON threshold row never says "ON spots" when the caption does | todo | |
| F1 | high | `widgets/toggle_switch.py` | A switch set with its signals blocked keeps painting its old state; Distribution's log and pool syncs do exactly that | done | `ToggleSwitch.checkStateSet` puts the knob where a blocked `setChecked` left the state; `test_a_switch_synced_with_its_signals_blocked_paints_its_state` fails without it |
| F2 | medium | `datasets/concatenate/dashboard.py` | Concatenate's legend paints "merged — no CSV" in the accent, its wells are amber; two stale comments say the reverse | done | the legend row is amber like its wells, and the two stale comments are rewritten; `test_concatenate_s_legend_names_its_wells_colours` fails without it. `test_dashboard_legends.py`, which still pinned in-progress amber and failed on the follow-up's tree, now pins the accent |
| F3 | medium | `review/features/stats/controller.py` `_show_picker` | On a phone the picker's caption has moved into the form row, so it is never renamed and comes back to the desk stale | done | the caption label is registered when it is built (`_stats_<key>_caption`) and renamed by name; `test_the_caption_is_renamed_in_the_phone_form_too` fails with the old search |
| F4 | medium | `tests/test_stats_pickers_hide_with_their_captions.py` | The caption test asserts the caption the group was built with, so it cannot fail | done | the caption test now goes Paired → Two-way ("Factor") → Paired; making the rename a no-op fails it |
| F5 | low | `tests/test_inspector_rows_that_act_at_once_are_switches.py` | Checks type and text only, never presses or syncs a switch | done | the switches test now syncs one through `_sync_log_checkbox` and presses two through to the state; disconnecting Log y axis fails it |
| F6 | low | README, ARCHITECTURE | Still name Distribution's log x / log y boxes | todo | |
| F7 | low | 38 citations | Citations of the tracker's per-page redraws now point at *The page skeleton*, which states none of them; leftover row ids | todo | |
| F8 | low | ARCHITECTURE, README, 13 tab comments, tests | Still say a band ends in Display · Style · Share | todo | |
| F9 | low | `widgets/run_dashboard.py` | The run plate's Processing (plum) and Uploaded (gold) colours do not follow the accent-for-progress rule: needs the user's decision | todo | |
| F10 | low | `datasets/{ome,nd2,czi}_import/view.py` | The converters' "auto" placeholder is elided from UI scale 1.25 up (fixed width 48) | todo | |
| F11a | low | `review/features/multivariate/tab_view.py` | Mode is a segmented control for views, where the rules say tabs; "Dim. Reduction" is not sentence case: needs the user's decision for the tabs | todo | |
| F11b | low | `review/features/batch_export/base_panel.py` | Fold change Control and Baseline offer "—" for "no fold change": needs the user's decision on the words | todo | |
| F11c | low | `review/features/image_browser/review_image/renderer.py` | Segmentation FOV and Timepoint show "—" for nothing available, read back as a sentinel | todo | |
| F11d | low | `review/features/stats/tab_view.py` | Statistics has a band and no tab group: needs the user's decision on what its Share is | todo | |
| F11e | low | `review/features/home/pipeline_info/tab_view.py` | Pipeline Info keeps its own NOT_SET and draws it in the value ink, not the disabled ink | todo | |
| D1 | high | `ui/component_qss.py` `register_pane_sheet` | Opening Image Table or Batch Export the first time freezes the window about 5 s: a pane sheet registered at lazy import re-applies the whole application sheet | done | each page's rules are in a module its descriptor names (`FeatureDescriptor.sheet`), imported by `registry.register_pane_sheets` before the first sheet; opening Image Table now takes 0.02 s and sets no sheet (was 5.0 s). `test_pane_sheets_join_before_the_first_sheet.py` fails without the descriptor entry |
| D2 | low | `ui/palette_setting.py` | The Palette menu marks Grey while a blue-baked build runs blue | todo | |
| D3 | medium | `tests/test_spacing_comes_from_tokens.py` | The spacing guard misses literals held in module constants; 12 such calls are off the scale | todo | |
| D4 | low | `tests/test_no_style_sheet_outside_the_theme.py` | The style-sheet guard exempts any bare `qss()` call, so a widget's own `setStyleSheet(qss())` passes | todo | |
| D5 | low | `ui/component_qss.py` `WIDGET_SHEETS` | A hand-written roster nothing tests; a widget left out loses its rules silently | todo | |
| D6 | low | `widgets/color_mark.py` | The app sheet's font size overrides ColorMark's `point_size` | todo | |
| D7 | low | `ui/palettes.py`, `tests/test_theme_contrast.py` | Pressed primary label 3.43:1 and accent as small text 4.33 / 3.77:1 in grey, under 4.5:1; the floors check neither | todo | |
| D8 | low | `README_WellViewer.md` | Names the palette entries as a submenu, Palette ▸ Grey | todo | |
