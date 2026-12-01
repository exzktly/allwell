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
| W4 | Home ▸ Cell Gating | Auto-threshold all channels / Optimize ON cutoff… on 2 lines | todo | |
| W5 | Home ▸ QC Triage | Open in Segmentation / Exclude field… / Accept / Reopen / Re-run wells… / Set anchor… on 2 lines | todo | |
| W6 | Image Browser ▸ Image Table, builder shelf | Plate A–H × 1–12 / Clear builder on 2 lines | todo | |
| W7 | Image Browser ▸ Image Table, toolbar | Table / Crop view / Generate / Share / Cell › / Appearance / 100% on 3 lines | todo | |
| W8 | Image Browser ▸ Segmentation | Delete cell / Delete scope › / Crop cells / Crop scope › / Edit ▾ on 3 lines | todo | |
| W9 | Nanowells ▸ QC | Problem: not addressed › / Re-run anchored wells… on 2 lines | todo | |
| W10 | Saved Plots | Restore settings / Rename / Export… / Delete on 2 lines | todo | |
| W11 | Statistics | Add group / Clear all / Load from replicates on 2 lines | todo | |
| W12 | Datasets ▸ Automation | Recipes / Clear completed / Clear all / Add job / Start queue on 2 lines | todo | |
| W13 | Datasets ▸ Convert OME-TIFF, foot | Add to queue / Convert on 2 lines | todo | |
| W14 | Datasets ▸ Convert OME-TIFF, wells | All 96 / Invert / Clear on 3 lines | todo | |
| W15 | Datasets ▸ Validate & Repair, foot | Add to queue / Apply repairs / Check on 3 lines | todo | |
| W16 | The check itself: `wrapped buttons` in the layout checks, so a new wrapping row fails the every-page render | — | todo | |

## Counts

<!-- counts -->
done: 3
doing: 0
todo: 13
declined: 0
<!-- /counts -->
