# Cells tab tracker

Browsing cells by their image on the Tracking page. Before this work the only whole-field view in which a cell could
be clicked was the track editor, a separate window titled "Correct tracks", reached only through correction menus, and
a click there pinned the cell inside the editor without following its track anywhere else. This tracker turns the
editor into a **Cells** view tab of the Tracking page, with editing behind an **Edit** switch that is off by default,
and makes a cell chosen there, on the page's figures, or on the Segmentation page one and the same focus.

This file is deleted by the pull request that closes its last row.

## Scope

- Smallest: about 1.5 hours of wall time. Keep the editor window, open it in a read-only state from a "View cells"
  entry, and make a click in it follow the track on the page (and a focused track point the window at its cell).
- Full: about 10 hours of wall time (8 to 12). The editor embedded as a Cells view tab with an Edit switch, two-way
  focus sync, the Segmentation page's focused cell unified with the tracking focus, a view-only Cells tab on a phone,
  the docs and the tests.
- Choice: Full (user, 2026-12-30).

Estimate: 8 to 12 hours of wall time, worked inline in one session.

## User rulings (2026-12-30)

1. Full version.
2. The tab is named **Cells**.
3. One click on a cell follows its track (the plots, the Table and the track viewer jump to it).
4. Edit turns itself off when the user leaves the Cells tab.
5. No pop-out window for the Cells view.
6. A cell focused on the Segmentation page (the app-wide focused cell) also follows its track: the two focuses are one.
7. The Cells tab is kept on a phone, for viewing only.

## Rows

| Row | Item | What | Depends | State | Evidence |
|---|---|---|---|---|---|
| C1 | Editor becomes an embeddable widget | `TrackEditor` is a `QWidget`, not a `QDialog`: no window title, no resize to the screen, the key filter scoped to the panel while it is visible rather than to a top-level window, Esc handled inside it. Still registered as `_tr_editor`. | — | done | `editor_view.TrackEditor(QWidget)` in the page's stack; `tests/test_tracking_editor_layout.py::test_the_cells_view_fills_the_tracking_page_s_view_area` (parent is the Cells host, not a window, fills it). The key filter is scoped by `isAncestorOf`; the 383 editor tests pass embedded, their window sizes now set through `size_editor`. |
| C2 | Cells view tab | `cells` joins `TrackingState.VIEWS` after Traces, labelled Cells; the page's stack holds the embedded editor; `set_view` / `show_view` / `_draw_view` handle it (no figure, its own status sentence); the band shows none of the figure views' controls; Style facets, the agent page and saved views accept it. Opening the tab shows the focused track's field at the page's frame, else the first tracked field of the selected wells. | C1 | done | `tests/test_tracking_cells_view.py::test_the_cells_tab_shows_the_first_tracked_field_of_the_selection_with_every_cell_outlined`, `tests/test_tracking_page.py` (the tab's place and label, the editor not built until Cells is shown), `tests/test_tracking_agent_draw.py` (an agent cannot ask for Cells). |
| C3 | Edit switch | A checkable **Edit** button on the editor's toolbar, off by default and every time the tab is entered. Off: the tool row and Undo/Redo are hidden, the tools' keys do nothing, the notice says how to follow a cell. On: the tools show and the notice says edits are saved to the dataset. Leaving the Cells tab turns it off and drops a half-drawn shape. *Correct tracks ▸ Correct … in All-Well…* and the viewer's *Edit in All-Well…* open the Cells tab with Edit on. | C2 | done | Data checked: the row reads and writes no dataset contents of its own; its tests run on J13's tracked dataset (`tests/fixtures/tracked_dataset.py`, 12 frames, nuclei 1 to 8), checked 2026-12-30. `tests/test_tracking_cells_view.py`: `..._opens_with_editing_off_no_tools_shown_and_the_tool_keys_arming_nothing`, `test_the_edit_switch_shows_the_tools_...`, `test_leaving_the_tab_turns_editing_off_...`, `test_correct_tracks_in_all_well_opens_the_cells_tab_with_editing_on`; `tests/test_tracking_editor_tools.py::test_loading_another_dataset_closes_the_editor_...` (Edit off, back on Traces). |
| C4 | A click follows the cell's track | A click on a cell with no tool armed pins it and calls `controller.set_focus` for the track that holds it, at the frame on show; a cell in no track is pinned and the status line says it is in no track. | C2 | done | `tests/test_tracking_cells_view.py::test_one_click_on_a_cell_with_editing_off_focuses_its_track_...`, `test_a_click_on_another_cell_moves_the_focus_to_its_track`, `test_on_cells_a_click_keeps_the_inspector_on_the_page_s_controls`, `test_a_cell_no_track_holds_is_said_on_the_status_line_...`; `tests/test_tracking_editor_strip.py::test_with_no_tool_armed_a_click_on_a_cell_in_a_pane_goes_to_that_cell_...`. Measured: the click's echo re-pinned the cell and the Detail tab took the inspector, shrinking the picture (zoom 8.77 -> 7.58); both fixed (`follow` is a no-op on the pinned cell, `show_viewer` does not reveal on Cells). |
| C5 | The page's focus drives the Cells view | `set_focus`, the viewer's scrubber (`on_frame_changed`) and a relative's card point the Cells view at the focused cell's field and frame, ringed; a hidden Cells view catches up when it is shown, not before. | C2 | done | `tests/test_tracking_cells_view.py::test_a_focus_set_elsewhere_on_the_page_moves_the_view_to_the_track_s_cell_at_the_page_s_frame` (`set_focus`, then the scrubber's `on_frame_changed`). |
| C6 | One focus with the Segmentation page | Tracking listens to `focused_cell_changed`: a focused cell that a collected track holds becomes the tracking focus (the inspector is revealed only while the Tracking page is on screen). A tracking focus writes the app-wide focused cell at its frame. No loop between the two. | C4, C5 | done | `tests/test_tracking_cells_view.py::test_a_cell_focused_on_the_segmentation_page_becomes_the_page_s_focus_...`, `test_with_the_page_hidden_a_segmentation_focus_is_kept_and_nothing_is_drawn`, `test_a_segmentation_focus_on_a_cell_no_track_holds_changes_nothing`; `tests/test_tracking_focus.py::test_a_focus_names_its_cell_as_the_app_s_focused_cell_...` (exactly one `focused_cell_changed`, none on a repeat: no loop). |
| C7 | Cells on a phone, view only | The Cells tab is on the phone's view bar; the Edit switch is disabled with `EDITING_NEEDS_DESK`; the strip shows the middle frame alone; tapping a cell follows it. `open_editor` in phone layout still refuses and says why. | C3 | done | `tests/test_tracking_editor_is_desk_only.py::test_on_a_phone_the_cells_view_is_for_looking_at_the_middle_frame_alone_...` (Edit disabled with the reason and held off against a call, neighbours and band hidden, fits the phone, a tap follows, the desk gives it all back) and the first test there (entering phone layout with Edit on turns it off; `open_editor` still refuses). |
| C8 | Docs and the page tour | README's Tracking page, track viewer and editor sections rewritten for the Cells tab; ARCHITECTURE's tracking map updated; the every-page tour visits Cells. | C3, C6, C7 | done | README_WellViewer (the Tracking page's Cells view, one focused cell, the editor section rewritten for the Cells tab and the phone) and ARCHITECTURE (the Cells view and the editor, one focus with the app's focused cell) updated. The every-page tour walks the Tracking page's tabs, so it reaches Cells on its own: `scripts/test.sh tests/test_every_page_renders.py -m "" -k "tracked and not volume"` passed 28 of 28 at `53f4bc1`, after its first run found the phone's Cells view clipped and under the touch floor on all six phone screens (fixed in that commit and the one before). |

Critical path: C1 -> C2 -> C4 -> C6 -> C8
