# Hand-off for row B1a

Built 2027-01-02T08:45:43Z from branch `claude/quality-b1a` at `f5a2c9b054e7d80d5f838ed1c15c0c11f9c664c1`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| B1a | `getattr` with a default on declared fields: `pipeline`, `process_microscopy.py`, `services`, `analyze` | A1, A5 | review | PARTIAL. `getattr_with_default`: 2450 to 2291 app-wide, 159 converted (`process_microscopy.py` 4, `pipeline` 32, `services` 106, `analyze` 17); `hasattr_calls` 249, unchanged. Left in these packages: 170 on `self` in `analyze` (C9), 21 in the files other batches hold (`remote_transport` 8, `remote_fetch` 4, `remote_fetch_nanowells` 3, `remote_hold` 3, `remote_plate_grids` 2, `remote_upload` 1), and 169, by reason: 41 object may be `None`, 38 third-party object, 29 union, optional protocol or introspection, 17 platform attribute, 16 `args` built by a producer that can lack the flag, 15 computed name, 8 attribute set only later or by an optional section, 4 stand-in runner of `RunWindow`, 1 identity-rules digest (`Timepoint._loader`: declaring it would change the digest `IDENTITY_VERSION` pins). A classical-threshold plate run through `process_microscopy.py` in two settings gives identical CSVs and archives, and the same JSON apart from times and paths; the argument list from three Analyze form states is identical. |
| B1a | Stage cross-check at the end of the plate (`nanowell_endgame`) | done | runs after the plate diameters; exercised by the same end-to-end run (one well: reference none, nothing flagged) |

## The last commits on this branch

- f5a2c9b05 Merge batch a-curation into batch b1a
- e5385b4b0 Merge claude/practical-pasteur-2vdl78 into batch b1a
- a1daecf31 A20, A26: say a lost change only when one was made, and refuse an infinite QC bound
- 7b75010dc Merge batch a11: typed failures and cancelled passes (row A11)
- a5e21f51f Record the batches in flight in the tracker
- 079ad347b A26: a section write on a minimal dataset state does not require the new flags
- 6d11fee6e A20: count the records and values a load could not use
- b1a7ad7d2 Build the upload test on the real staged input
- 1e79066e3 Merge batch a11 into batch b1a, and correct a comment on attribute reads
- 30a85b49c Add tracker row A31 and record B1a's acceptance
- ea4a2f9f4 Record the batches in flight in the tracker
- 9fcebd00b Record row B1a in the code-quality tracker
- f917d7ec6 Keep the read of Timepoint._loader with its default
- dd8d2d889 Merge the integration branch into batch a11
- f5f5066fb Record that batch a-gating-2's last commit is already merged

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
