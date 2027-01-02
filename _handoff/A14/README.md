# Hand-off for row A14

Built 2027-01-02T08:44:30Z from branch `claude/quality-a-tests` at `4148a1a1bbe13ff74bcc0b9f86b0b5086344b4b2`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A14 | `test_the_rail_reaches_n_of_n` fails with "OverflowRow already deleted" after two other files in the same process |  | review | Reproduced at `91bbbe872`: the three-file command failed 4 of 5; either of the first two files with the third passed 3 of 3, so no earlier test leaves a widget behind. The stale reference was application code: `widgets/plate_progress.py` stored the bound method `self._well_tooltip` on its own child plate (dashboard -> plate -> grid -> `_tooltip_provider` -> dashboard), so a dropped dashboard lived until the cyclic collector ran, which could be inside `OverflowRow.event` of the dashboard's own plate row. The plate now holds it weakly. No path in the application today drops a parentless dashboard (each is built with a parent), so a user could not reach the error. After: the command passed 10 of 10. `tests/test_a_dashboard_dies_with_its_last_reference.py`: 6 of its 7 failed before the fix. The converter, CZI and ND2 dashboards are never freed at all (signal lambdas), which is a leak and not this error. |
| A14 | Merge across a remote fetch | `done` | `field_quality.merge_fetched_field_quality` + `read_field_quality_block`, called at the same site as the run-report pair | The same defect one block over with a worse consequence: losing coverage records loses history, but losing quality records produces a **wrong number** — the acquisition metrics are robust z against the plate, so a block reduced to the wells one remote incremental run touched gives each of them a z against its own tiny median, and the shortfall accounting cannot catch it because each of those wells is individually complete. Three tests, all mutated: drop the prior wells, carry the derived fields over instead of recomputing them, and capture the block after the rsync rather than before |
| A14 | **"N wells on plane 1 (earlier version)"** | `review/domain/z_view.py:189` `tiles_note` · `review/domain/z_view.py:454` `nanowell_z_sentence` (the identical f-string) · r15b `review/domain/z_view.mixed_clause` (whose docstring calls itself "the one place") | R7 · R11 · R15b | **DIFFER (read).** The two HEAD copies count every listed `page0_wells`; `mixed_clause` counts only wells with results in a mixed dataset. A name left in `page0_wells` for a well with no results is counted by the tile and Nanowells notes and not by Pipeline info or the plots | `mixed_clause` (r15b), used by the other two | ~8 |

## The last commits on this branch

- 4148a1a1b Delete a dashboard with its last reference, not at the next collection (tracker A14)
- 75ec6e68f Give the eleven tests that build a widget the application fixture (tracker A13)
- 91bbbe872 Merge the B1c sweep of the quality tracker: getattr defaults on declared fields in review/features
- da46c2d12 Add tracker rows A18 to A22, C23 and C24 for gaps found by fix rounds and reviews
- 1b25a881f Record the user's ruling on tracker row A17
- e73b34dd0 Add tracker rows A15 to A17, and narrow the tool-default guard's None exemption
- 8351eccab Merge the c-shell batch of the quality tracker: rows C6, C7, C19, C20 and part of C8
- 49e1a0668 Close the review's follow-ups to the declared-field conversion
- 0a9e36fd4 Bring the quality tracker up to date: three new rows, the C8 batch and where each batch stands
- 9d69c40b4 Test the run wells' transitions and the held toast, and remove what nothing reaches
- a02f0486d Read the remaining agent tool defaults from the protocol, and widen the guard that holds them
- 15691a954 Add the unquoted rsync remote path to the quality tracker as row A11
- 4ac8adbb0 Record in the quality tracker what the second review of row A5 found
- d7d82ef67 Move tracker row B1c to review with its measured counts
- d1d84dba5 Give the Z-stack, scatter, tracking and shortfall stand-ins their declared fields

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
