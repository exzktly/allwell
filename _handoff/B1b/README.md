# Hand-off for row B1b

Built 2027-01-02T08:45:47Z from branch `claude/quality-b1b` at `49beccb0bc9ac0bc0175c6efdef5f21ddac7745a`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| B1b | `getattr` with a default on declared fields: `review` outside `features` | A2 | review | PARTIAL. `getattr_with_default`: 2280 to 2078 app-wide, 202 converted (`review/core` 75, `review/data` 70, `review/domain` 42, `review/persistence` 15). 520 left in these packages: 88 are chains that start at the bare context, written for a caller that passes none or a partial one (commented); 16 read a runtime namespace a stand-in page may not carry; 1 is read by the flat-field preview's worker on a snapshot without the field (`dataset_dims.source_planes`); 11 name a field the class does not declare (feature slices); 130 are third-party objects and `_aw_` marks; 95 are on the window, application or a panel; 179 are on receivers whose class was not established. 38 more are in the files other batches hold (`load_controller.py`, `cell_gating.py`, `_doc.py`). A real window over the mini dataset draws the same figure data, warnings and dataset files (apart from the summary fingerprints' file times) at base and head. |

## The last commits on this branch

- 49beccb0b Merge the integration branch into batch b1b
- 27b1513d5 Merge batches a29, a30 and d: remote defects, a gating pass that leaves the window alone, and unused definitions removed
- 57e36b222 Record the user's rulings on rows A18, A22 and A28
- 807a451d4 Record the acceptance of B1b, and add row A39 for the flat-field preview's plane
- 1cb694239 B1b: drop the comments that promise a tolerance the reads no longer have, and give two tests the right state class
- f12cc46a6 Give the remaining test stand-ins the real state classes
- 460d96ae4 Add tracker rows A35 to A38 for what the A32 and A33 review confirmed
- c51b2dfac Record the batches in flight in the tracker
- 549cd1007 Record the state of row B1b
- 25728d251 Keep the defaults a partial context relies on, and give test stand-ins the real classes
- d792da448 Replace the tracker's planned estimate with a measured range
- ca63cf76b Merge batches b1a and a-curation: declared fields read directly, and curation files that cannot be read named and kept apart
- 061e690c3 Mark the merged rows of the tracker as done, and record the combined test run
- d5cfc2a18 Merge batch d into the combined batch
- 4a88a6c0f Merge batch a30 into batch a29

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
