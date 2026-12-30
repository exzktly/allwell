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
| C1 | Editor becomes an embeddable widget | `TrackEditor` is a `QWidget`, not a `QDialog`: no window title, no resize to the screen, the key filter scoped to the panel while it is visible rather than to a top-level window, Esc handled inside it. Still registered as `_tr_editor`. | — | open | |
| C2 | Cells view tab | `cells` joins `TrackingState.VIEWS` after Traces, labelled Cells; the page's stack holds the embedded editor; `set_view` / `show_view` / `_draw_view` handle it (no figure, its own status sentence); the band shows none of the figure views' controls; Style facets, the agent page and saved views accept it. Opening the tab shows the focused track's field at the page's frame, else the first tracked field of the selected wells. | C1 | open | |
| C3 | Edit switch | A checkable **Edit** button on the editor's toolbar, off by default and every time the tab is entered. Off: the tool row and Undo/Redo are hidden, the tools' keys do nothing, the notice says how to follow a cell. On: the tools show and the notice says edits are saved to the dataset. Leaving the Cells tab turns it off and drops a half-drawn shape. *Correct tracks ▸ Correct … in All-Well…* and the viewer's *Edit in All-Well…* open the Cells tab with Edit on. | C2 | open | |
| C4 | A click follows the cell's track | A click on a cell with no tool armed pins it and calls `controller.set_focus` for the track that holds it, at the frame on show; a cell in no track is pinned and the status line says it is in no track. | C2 | open | |
| C5 | The page's focus drives the Cells view | `set_focus`, the viewer's scrubber (`on_frame_changed`) and a relative's card point the Cells view at the focused cell's field and frame, ringed; a hidden Cells view catches up when it is shown, not before. | C2 | open | |
| C6 | One focus with the Segmentation page | Tracking listens to `focused_cell_changed`: a focused cell that a collected track holds becomes the tracking focus (the inspector is revealed only while the Tracking page is on screen). A tracking focus writes the app-wide focused cell at its frame. No loop between the two. | C4, C5 | open | |
| C7 | Cells on a phone, view only | The Cells tab is on the phone's view bar; the Edit switch is disabled with `EDITING_NEEDS_DESK`; the strip shows the middle frame alone; tapping a cell follows it. `open_editor` in phone layout still refuses and says why. | C3 | open | |
| C8 | Docs and the page tour | README's Tracking page, track viewer and editor sections rewritten for the Cells tab; ARCHITECTURE's tracking map updated; the every-page tour visits Cells. | C3, C6, C7 | open | |

Critical path: C1 -> C2 -> C4 -> C6 -> C8
