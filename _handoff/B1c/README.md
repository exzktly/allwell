# Hand-off for row B1c

Built 2027-01-02T08:45:52Z from branch `claude/quality-b1c` at `49e1a06685800a1a9ed090aa522bc6631e149062`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| B1c | `getattr` with a default on declared fields: `review/features` |  | review | PARTIAL. `getattr_with_default`: 3041 to 2452 app-wide, 1396 to 807 in `review/features` (589 converted). The 807 left, by reason: 612 untyped receiver, 55 computed name, 49 `ctx` may be `None`, 47 field not declared on the class, 31 `data` may be `None`, 9 feature slice (absent when its feature is disabled), 3 facade may be `None`, 1 not on `AppState`; they carry no per-site comment. A reviewer's sample of 30 untyped sites suggests about 490 of the 612 could be typed in a later round. Test stand-ins carry the fields the real classes declare, and `tests/_real_state.py` refuses a name a class does not declare. |

## The last commits on this branch

- 49e1a0668 Close the review's follow-ups to the declared-field conversion
- d7d82ef67 Move tracker row B1c to review with its measured counts
- d1d84dba5 Give the Z-stack, scatter, tracking and shortfall stand-ins their declared fields
- b793e3909 Give the playground, saved-plot, hover and Review Image stand-ins their declared fields
- 55bb32745 Build test stand-ins from the real state classes where the converted reads need their fields
- fffebfc27 Give the Cell Browser, Cell Gating and dataset-name stand-ins their declared fields
- 2b6d98bf9 Give the stand-ins of the barplot, Batch Export, response and pipeline-info tests their declared fields
- 8be320406 Give the agent's cell picture the real Cell Browser namespace
- 4e4d97ff8 Read declared fields of records and state objects by attribute in review/features/tracking
- ac7240cfb Read declared fields of records and state objects by attribute in review/features/stats
- 63bb0a521 Read declared fields of records and state objects by attribute in review/features/spatial
- caf044d58 Read declared fields of records and state objects by attribute in review/features/saved_plots
- 7894b20b0 Read declared fields of records and state objects by attribute in review/features/response
- b9d5d5a44 Read declared fields of records and state objects by attribute in review/features/nanowell
- 77c2f3530 Read declared fields of records and state objects by attribute in review/features/image_browser

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
