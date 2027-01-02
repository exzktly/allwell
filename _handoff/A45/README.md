# Hand-off for row A45

Built 2027-01-02T08:45:25Z from branch `claude/quality-a45` at `67a21e308204905ffbe02d2f77e2f6398f4fce31`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A45 | Two windows on one dataset: a window that opened a good `persistence.json` writes its older copy over what the other window has saved since | A18 | review | Reproduced by the fifth A18 review at `1cb4a1404`: window 1 saves, window 2 opens, window 1 excludes a field, window 2 saves its line order, and the exclusion is gone from the file with no copy and no message until window 1 saves again. Built: `persistence/as_read.py`; each section and cell file counts as read at its value when read or last saved, unchanged is carried on, changed by both is copied as `<name>.replaced-<n>.json`. Pinned by `tests/test_two_windows_on_one_dataset.py` (one window alone in random sequences: no copy, no message). Data checked: 2027-01-02, two real shells on one folder (exclusion lost before, kept after); 2.30 MB document, save of one large section 95 ms before, 172 ms after, of a small one 105 and 118 ms, load 236 and 248 ms. |

## The last commits on this branch

- 67a21e308 Pin that a queued write goes by its own dataset's notes (A45, test)
- 4b83b6dff Drop the put-back special case, pin what a queued or repeated reading goes by, and document the rule (A45)
- a6fd709b4 A copy made after a dataset switch names its dataset (A45, test)
- 1ef58a2c1 Tests for resets, a copied-in setup and the fetched sidecar (A45)
- c194c70a7 Tests for saves overtaken between two windows, and say a removal only where something was removed (A45)
- 674a45873 Look again just before the replace, take a reset as an edit, and keep the local sidecar when the fetched one cannot land (A45)
- 381091c24 Decide a save of persistence.json and the cell files where it is written (A45, work in progress)
- ecfa7706c Mark the two rows for review
- 206957533 Move an arrived sidecar into place only when there is one
- 65d0d2682 Test a save that did not land
- 512ec2c6a Keep a repair made after a save that did not land
- d6d09303c Mark what was just parsed without parsing it again
- 13fb4d82b Cover each record a save rests on
- d51dc8de1 Test what a lone save reads, and what a loader read
- 7dc288060 Describe what a save does with another window's work

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
