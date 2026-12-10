# Tracker: the Distribution window's undo and Detail page, and pinning the inspector on a phone

A remediation tracker (CLAUDE.md §6.1): live state for one body of work, deleted by the pull request that closes its
last row. Counts below are derived from the rows; recount them rather than editing the numbers by hand.

## The report

From a phone, on the Nanowells page's Distribution view:

1. After a box is drawn around points and turned into a subset with **Use as subset**, there is no visible way to undo
   it.
2. Nothing shows on the inspector's **Detail** tab for that subset.
3. Asked for: a way, on a phone, to pin the right-hand inspector.

What was measured before anything was built (full app, `ReviewApp`, desk and phone widths):

- *Use as subset* clears the box and its Window chip. The Subset chip that replaces them lives on the status line
  under the figure, an `OverflowRow` that moves what does not fit into a ⋯ menu. At a 1100 px window the Subset chip
  was already in the ⋯ and only `⋯` and `Details · ⚠ 3` showed; on a phone the line is in the bottom strip and the
  chip is always in the ⋯. So the only undo — Subset chip, Conditions editor, remove the row, Apply — was invisible.
- The Detail tab is filled only while a nanowell is selected (`st.selected_sites`), which a window never sets, so it
  was greyed out.
- Sideways, the phone's inspector is an overlay panel (`widgets.drawer.Drawer`, edge right) that closes on every page
  change; an unfolded foldable already docks it as a column (`widgets.docked_panel.DockedPanel`).

## Design decisions taken with the user

| Question | Answer | Source |
|---|---|---|
| What should Detail show for a window subset? | A summary of the window and its member nanowells; tapping one opens that nanowell's usual detail. | User, in chat |
| What should the undo be? | Not chosen directly: the user's answer was that the Subset chip is not visible at all on a phone. The undo was put on the Detail page, which is on screen after *Use as subset* on a desk and a phone alike. | User's observation; the choice of location is Claude's and is open to the design review below |
| Pin on a phone | Pin docks the sideways inspector as a column right of the page. | User, in chat; the sideways-only scope is Claude's and is open to the design review below |

## Rows

States: `open`, `in progress`, `done` (with the test that pins it, seen failing without the fix), `declined` (with
the reason, here and at the site).

| # | Item | State | Where | Evidence |
|---|---|---|---|---|
| B1 | Detail tab shows the window held in the Subset: name, count per well, where its box was drawn, member list | done | `review/features/nanowell/gate_view.py`, `gate_compute.py`, `tab_view._detail_tab` | `tests/test_nanowell_window_gate_detail.py`; fails with the Detail hook disabled |
| B2 | *Use as subset* opens that page | done | `_window_controller.use_window_as_subset` → `_nw_reveal_gate` | same file, `test_use_as_subset_opens_the_window_s_page_on_the_detail_tab`; fails with the reveal removed (`'data' == 'detail'`) |
| B3 | **Remove from subset** takes the condition out and redraws the very box that was frozen | done | `_window_controller.remove_window_gate`, `NanowellState.gate_windows` | `test_remove_from_subset_takes_it_out_and_draws_the_box_again_as_it_was`; fails with the restore removed |
| B4 | Tapping a member shows its site detail; Clear selection returns to the window page | done | `gate_view` list → `controller._select` | `test_tapping_a_member_shows_its_detail_and_clear_selection_comes_back` |
| B5 | Pin in the inspector header, sideways on a phone: docks the inspector right of the page, keeps what it shows, saved | done | `widgets/inspector.py` (`setPinOffered`, `pinToggled`), `ui/phone_shell.py` (`set_pinned`, `_move_sheet`) | `tests/test_phone_inspector_pin.py`; fails with the side forced left and with the move closing the sheet |
| B6 | The figure's subset label is drawn over the occupancy key's title ("Cells at baseline") | done | `renderer.stamp_subset` vs `renderer._occupancy_key` | Fixed with D1: `tests/test_nanowell_subset_label_beside_key.py` |

Build rows: 6 done, 0 open. Design rows (below): 9 done, 1 declined, 0 open.

## Design review

Requested from a UX, UI and design reviewer: the planned and built design above, judged against the app's design
language (ARCHITECTURE.md §8, `_Docs/design/`), phone guidance, and the user's report. Its guidance is recorded here
as rows, each with what it asks and what was done about it.

The review was made by a reviewing agent briefed as a UX, UI and visual-design expert, from the code and from
screenshots rendered in the test harness without the app's theme (so colours and button chrome were not judged). It
edited nothing. Its findings, most severe first, each as a row; *must* / *should* / *could* is its rating.

| # | Rating | Guidance | Where | State | Verify by |
|---|---|---|---|---|---|
| D1 | must | The figure's "Subset: …" label must not be drawn over the occupancy key's title (B6). Do not cut it: it is the figure's only record that nanowells were dropped. Fit it to the room left of the key (`renderer._fitted_text_class`, as the key's title is fitted) or give it its own row above the key's. Shorten a window condition's wording to `Subset: inside “Window 1” · 2 nanowells` on the figure and the chip; "Distribution window: inside" says the same thing twice. | `renderer.stamp_subset`, `_occupancy_key`; `subset_compute` label of a `WINDOW` condition | done | A test that the label's and the key's boxes do not intersect at a desk, a phone upright and sideways; `test_every_page_renders.py` on the Distribution with a subset. **Done:** the label and the key title are fitted to each other as drawn (`renderer._subset_label_room`, `_key_title_room`); a window condition reads `inside “Window 1” · 2 nanowells`. `tests/test_nanowell_subset_label_beside_key.py` at a desk, a phone upright and sideways; with the fitting removed it fails on the overlap at 3.4 in |
| D2 | must | The member list's rows are about 16 px on a phone, below touch size, and tapping one is the page's second action. Give the list the phone touch floor other sheet rows get. | `gate_view.build_gate_page` (`_nw_gate_list`) | done | At phone size, each item's `visualItemRect` height is at least the touch floor. **Done:** the list keeps the theme touch floor (QListView::item min-height TOUCH_ROW_PT); test_the_member_rows_meet_the_touch_floor_on_a_phone fails ([24,24] < 48) with both item selectors removed from ui/theme.py |
| D3 | should | Reorder the page so the undo is not buried. Heading in the section-heading role (`Window 1 · in the Subset`); body `2 nanowells kept: 1 in A01, 1 in B01`; then **Remove from subset** with one help line under it, `Its box is drawn on the plot again.`; then help `Drawn on Cell count, 1.5–4.5, at 0 h and 5 h; inside at every one.` (timepoints as the axis names them, not raw keys; drop "covered timepoint"); then an eyebrow `NANOWELLS KEPT` over the list with `Tap one to see its detail.` Separate labels rather than one label joined with line breaks. On screen, not in tooltips: tooltips never show on touch. | `gate_view`, `gate_compute.summarise` / `_drawn_sentence` | done | Rendered at 432 pt, the button sits in the sheet's top third; the sentence names hours. **Done:** gate_view lays out heading (section heading), kept sentence, Remove from subset, what removing does, drawn-on line with timepoints as hours, then the list with an on-screen hint; test_the_page_reads_top_down_with_the_undo_first pins the order |
| D4 | should | The default button kind is right: the action is reversible, so neither destructive nor primary. Use one spelling of the noun: the page treats Subset as a named control, so `Remove from Subset`, if the sentence-case guard allows the noun. | `gate_view` button text | declined | `test_labels_are_sentence_case.py` passes with the new text. **Done:** kept "Remove from subset": labels are sentence case and Subset is not a proper name on tests/test_labels_are_sentence_case.py roster, which fails on the capital S; it matches its partner Use as subset. Reason written at gate_view.REMOVE_TEXT |
| D5 | should | Offer the undo where the action happened too. After *Use as subset*, a toast `Window 1 is now the Subset` with an **Undo** action calling `remove_window_gate`, for about six seconds (the toast takes no action today, so it needs one). And rank the Subset chip ahead of *Details* in the status line's overflow, since a subset changes what every view shows and the footer only annotates. | `ctx.toast` / notify; `status_view`, `widgets.overflow_row` | done | On a phone-sized strip with a subset applied, the Subset chip is visible and not in the ⋯; the toast's Undo restores the box. **Done:** Use as subset raises a toast "“Window 1” is now the Subset" with Undo for 6 s (widgets.toast action=, notify.toast action=), calling remove_window_gate(ctx, name), which leaves a Subset no longer holding that window alone; the Subset chip is held on the status line (OverflowRow hold=/short_text=) and reads "Subset ›" after Excluded and Details have gone into the ⋯ (visible down to ~150 px). Tests: test_use_as_subset_offers_undo_in_a_toast_that_draws_the_box_again, test_undo_for_another_window_leaves_the_one_in_the_subset, test_narrow_the_subset_chip_outlasts_details_and_reads_short; each fails with its part removed |
| D6 | should | Pinned on a small phone held sideways (667 pt across, an iPhone SE) the column would be 307 pt, narrower than the 390 pt the sideways panel was widened to because controls overflowed at 360. Offer Pin only when the screen leaves the column a measured floor; otherwise keep the overlay. | `PhoneShell.pin_offered`, `_docked_width` | done | A pinned 667 × 375 case in the page tour, with no sideways scrolling in the column. **Done:** Pin is offered only at PIN_MIN_ACROSS_PT (LANDSCAPE_SHEET_PT + DOCKED_PAGE_MIN_PT = 750 pt) across or more, so a pinned column is never narrower than the sideways panel; at 667 × 375 the panel stays over the page and a saved pin waits. No pinned 667 × 375 case exists to add to the page tour, since there is no column there. Test: test_a_phone_too_narrow_for_the_column_offers_no_pin, fails with the floor removed |
| D7 | should | ✕ on a pinned column hides it while it stays pinned, which can read as Unpin. Keep ⚙ Controls checked exactly while the column shows (it is in the screenshot) and hold that in a test; optionally name ✕ `Hide controls (stays pinned)` while pinned. | `PhoneShell._on_inspector_close`, the strip's Controls button; `Inspector.close_button` | done | A test that Controls reads checked while the pinned column shows and unchecked after ✕. **Done:** Controls was already checked exactly while the column shows (the chrome binder); now held by test_controls_reads_pressed_exactly_while_the_pinned_column_shows. While pinned, ✕ is named and tipped "Hide (stays pinned)" (inspector.HIDE_PINNED_NAME); the test fails with that naming removed |
| D8 | should | The member list stretches into a large empty box. Size it to its rows up to the room there is; add the plotted value per row (e.g. `A01 · q 1, r 0 · 2 → 4`) so a member can be judged without a tap; name the nanowell as the site detail's heading does. | `gate_view`, `gate_compute.site_text` | done | Two members leave no empty box below them; a row carries its value. **Done:** the list is sized to its rows (_FittedList) and each row carries the plotted values (A01 · nanowell 1,0 · 2 → 4); test fails when the size hint is the QListWidget default |
| D9 | could | While a nanowell is selected the window page, and its undo, are replaced: add a row at the top of the site detail, `In Window 1 · Remove from Subset`. Check whether removing the window row in Data ▸ Subset ▸ Conditions restores its box; if not, route it through `remove_window_gate`. | `tab_view` site detail header; `subset_view` editor remove / apply | done | A test that removing the row in the editor redraws the box, or the row is declined with the reason. **Done:** removing the window row in the editor did not restore the box (set_subset only replaced the Subset); controller.set_subset now calls _window_controller.release_gate_boxes, so any way the window leaves the Subset draws its box again (the window controller passes release_boxes=False). A selected member's detail carries gate_view.build_gate_row: In “Window 1” · Remove from subset. Tests: test_removing_the_window_in_the_subset_editor_draws_its_box_again, test_a_selected_member_s_detail_keeps_the_undo_one_tap_away; each fails with its part removed |
| D10 | could | The pin and ✕ take a header row of their own sideways, which is acceptable. The pushpin glyph and the names *Pin beside the page* / *Unpin* are fine. Check that the themed pressed state of the pin uses the accent, which the unthemed screenshots could not show. | `widgets.icon_button`, theme | done | A themed screenshot of the pinned header. **Done:** under theme.qss() the pressed pin is drawn with the accent edge and glyph on the selected fill (IconButton:checked) and the loose one with no accent at all; screenshot checked by eye. test_the_pressed_pin_is_drawn_in_the_accent_under_the_theme counts accent pixels and fails with the checked rule's accent edge removed |

**What the review judged sound.** The undo restores the very box and keeps the Subset's other conditions, rolling
back if the Subset refuses, so a default button rather than a destructive one is right. Opening Detail on *Use as
subset* mirrors drawing a box opening the Window page. The list → site detail → Clear selection loop reuses a route
the page already has. Pin only on a phone held sideways is right: upright there is no width for a column, and a desk
and an unfolded foldable dock already. A pinned column on the right keeps the panel where the overlay was, so it does
not jump. The 360 pt page floor holds every page to the widths it is fitted to. The pin is saved, and `setPinned`
sets it without emitting `pinToggled`.
