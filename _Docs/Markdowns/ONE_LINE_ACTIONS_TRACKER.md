# One-line action rows — tracker

Reported by the user: on a phone, buttons are larger (rightly) but a row of them that does not fit on one line wraps
or stacks, which breaks usability and a clear UI; Manage remote servers with a server selected and Remote storage were
the examples. **The user's decision:** a row of actions stays on one line — the buttons that fit stay as buttons, in
order of importance, and the rest go into a ⋯ menu at the row's end, a destructive command (Delete) the first to go
there; at a width with room for all of them every button shows and there is no ⋯ (`widgets/overflow_row.OverflowRow`).

Found by a measured check (`wrapped buttons`: two or more sibling push or tool buttons — not check boxes, list rows or
segments — whose tops lie on more than one line), run over every page and sheet tab the page tour opens on an upright
phone (432 px) for the three tour datasets, and over the Analyze and app dialogs opened on a phone.

State: `todo`, `doing`, `done` (with the test that holds it, seen red without the fix), `declined` (with the reason,
written at the site too).

## Rows

| # | Surface | Buttons | State | Evidence / note |
|---|---|---|---|---|
| W1 | Manage remote servers, a server selected | Edit… / Test / Bootstrap… / Storage… / Delete on 2 lines | done | `OverflowRow` (`analyze/remote_dialog.py`): Edit… / Test / Bootstrap… / ⋯ on a phone, Delete in the menu. `tests/test_phone_remote_windows.py::test_on_a_phone_manage_remotes_fits_…` (one line, Delete in the menu), `tests/test_overflow_row.py`; red with the row never overflowing |
| W2 | Manage remote servers ▸ Granted node | Request a node / Release / Test the node / Show log on 2 lines | done | `OverflowRow` (`analyze/granted_node_panel.py`): Request a node / Release / ⋯ on a phone. The same Manage remotes test checks its row is one line |
| W3 | Remote storage, a folder selected | Keep forever / Expire in [N] days / Use host rule / Delete on 3 lines | done | `OverflowRow` (`analyze/remote_storage_dialog.py`): Keep forever / ⋯ on a phone; *Expire in…* from the menu asks for the days (`_expire_from_menu`) and expires. `tests/test_phone_remote_windows.py::test_remote_storage_s_expire_from_the_more_menu_…` |
| W4 | Home ▸ Cell Gating | Auto-threshold all channels / Optimize ON cutoff… on 2 lines | done | `OverflowRow` (`home/cell_gating/tab_view.py`); the `wrapped buttons` sweep (every page and sheet tab, three datasets, upright phone) reported it before the change and reports nothing after it |
| W5 | Home ▸ QC Triage | Open in Segmentation / Exclude field… / Accept / Reopen / Re-run wells… / Set anchor… on 2 lines | done | `OverflowRow` (`home/triage/tab_view.py`); the `wrapped buttons` sweep (every page and sheet tab, three datasets, upright phone) reported it before the change and reports nothing after it; `tests/test_narrow_page_widgets.py::test_triage_buttons_…` checks the shown buttons are whole and on one line |
| W6 | Image Browser ▸ Image Table, builder shelf | Plate A–H × 1–12 / Clear builder on 2 lines | done | Plate / Wrap cols / Clear builder one `OverflowRow` inside the shelf header (`image_table/builder_view.py`), Clear builder the one to overflow; the `wrapped buttons` sweep (every page and sheet tab, three datasets, upright phone) reported it before the change and reports nothing after it |
| W7 | Image Browser ▸ Image Table, toolbar | Table / Crop view / Generate / Share / Cell › / Appearance / 100% on 3 lines | done | `OverflowRow` (`image_table/tab_view.py`): Generate and the zoom kept, Table ▾ / Crop view ▾ / Share ▾ submenus when they overflow; the ON threshold a line of its own beneath (pinned on the strip it held the Controls sheet 557 px wide in 414). the `wrapped buttons` sweep (every page and sheet tab, three datasets, upright phone) reported it before the change and reports nothing after it |
| W8 | Image Browser ▸ Segmentation | Delete cell / Delete scope › / Crop cells / Crop scope › / Edit ▾ on 3 lines | done | `OverflowRow` (`preview/panel_view.py`): the zoom kept, Edit ▾ a submenu; the `wrapped buttons` sweep (every page and sheet tab, three datasets, upright phone) reported it before the change and reports nothing after it |
| W9 | Nanowells ▸ QC | Problem: not addressed › / Re-run anchored wells… on 2 lines | done | Not an overflow: Problem, One per well and Re-run anchored wells… are three rows (`nanowell/tab_view.py`), a list row, a switch and a button, the Problem row shown with the QC view's settings. the `wrapped buttons` sweep (every page and sheet tab, three datasets, upright phone) reported it before the change and reports nothing after it; the 154 QC tests pass |
| W10 | Saved Plots | Restore settings / Rename / Export… / Delete on 2 lines | done | `OverflowRow` (`saved_plots/tab_view.py`): Move up and down kept, Delete the first into the menu; the `wrapped buttons` sweep (every page and sheet tab, three datasets, upright phone) reported it before the change and reports nothing after it |
| W11 | Statistics | Add group / Clear all / Load from replicates on 2 lines | done | `OverflowRow` (`stats/tab_view.py`); the `wrapped buttons` sweep (every page and sheet tab, three datasets, upright phone) reported it before the change and reports nothing after it |
| W12 | Datasets ▸ Automation | Recipes / Clear completed / Clear all / Add job / Start queue on 2 lines | done | `OverflowRow` (`job_queue/view.py`): Start and Stop kept, Clear all the first into the menu; `tests/test_job_queue_view.py` reads its order through `items()`. the `wrapped buttons` sweep (every page and sheet tab, three datasets, upright phone) reported it before the change and reports nothing after it |
| W13 | Datasets ▸ Convert OME-TIFF, foot | Add to queue / Convert on 2 lines | done | `ui/page_chrome.ActionRow` is an `OverflowRow` (the primary kept, its neighbours into the menu), so every Datasets foot keeps one line; OME's Workers is a line of its own above its foot (with a setting in it the foot needed 386 px of 382). `tests/test_datasets_tool_pages.py`, `tests/test_phone_fit.py::test_every_datasets_tool_fits_a_phone` (red at 386 px before Workers moved). the `wrapped buttons` sweep (every page and sheet tab, three datasets, upright phone) reported it before the change and reports nothing after it |
| W14 | Datasets ▸ Convert OME-TIFF, wells | All 96 / Invert / Clear on 3 lines | done | The well plate's All 96 / Invert / Clear are an `OverflowRow` (`widgets/well_plate_selector.py`); the `wrapped buttons` sweep (every page and sheet tab, three datasets, upright phone) reported it before the change and reports nothing after it |
| W15 | Datasets ▸ Validate & Repair, foot | Add to queue / Apply repairs / Check on 3 lines | done | The same `ActionRow` change as W13; `tests/test_validate_page.py` reads the foot's order through `items()`. the `wrapped buttons` sweep (every page and sheet tab, three datasets, upright phone) reported it before the change and reports nothing after it |
| W16 | The check itself: `wrapped buttons` in the layout checks, so a new wrapping row fails the every-page render | — | done | `tests/_layout_checks.wrapped_buttons` is in `CHECKS`, so the every-page render fails on a row of buttons over two lines; `tests/test_guards_bite.py::test_wrapped_buttons_check_catches_a_row_of_buttons_on_two_lines` (a ButtonRow over two lines fires; the same buttons in an OverflowRow, and check boxes, do not) |

## Counts

<!-- counts -->
done: 16
doing: 0
todo: 0
declined: 0
<!-- /counts -->
