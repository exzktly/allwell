# Hand-off for row A26

Built 2027-01-02T08:45:02Z from branch `claude/quality-a-curation` at `a1daecf31f9822cb08a4b781f496420cfd971432`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A26 | A refused save is announced on the very reopen that repairs it, or over another dataset | A19 | review | Reproduced by the A19 review at `c7f05a2e2`: nothing is lost, but the notice tells the user to do what they have just done, or says "this dataset" of the one they left. Reproduced through the real load: after a repair, reopening the folder and opening another one both showed `persistence.json could not be read when this dataset was opened …`, raised by the outgoing view's save, with no edit made. Now a reopening with no edit says nothing; one after an edit says `Changes to <name> made before it was reopened were not saved; make them again.`; opening another folder names the dataset left. Both follow the load's own lines, after its gating pass too, and are said when the new load raises. Pinned by `test_the_refused_save_is_said_only_where_it_is_true` and its neighbours (12 fail without the change), and the `section in doc` sites by the two `test_a_null_section_*` tests. Data checked: 2026-12-31, the mini dataset with a `persistence.json` cut short and then restored, opened through the real load; the outgoing save refused it. |
| A26 | Guard family + affected files + full fast lane; version bump; PR | `done` | — | Full fast lane at `239914e`: **9,532 passed, 8 skipped, 0 failed, 7m56s**, run after the last commit rather than across the work. The run before it, at `4049b76`, came back **1 failed** — `test_every_layer_the_chokepoint_ands_is_named` read `inspect.getsource(df_included_mask)` for column literals a `VERDICT_LAYERS` refactor had moved out of the function body, and it is recorded here because the lane caught what the guard family and the touched files did not. `ruff check .` clean. Version 9.7.17 → 9.7.18, one increment over this branch's **actual** base (`claude/inference-b-threshold-curve`); `scripts/preflight.sh` measures against `origin/main` unconditionally and so reads three increments on any stacked branch, which nearly cost this one a collapse to 9.7.16 and a collision with #917 |
| A26 | **The run's `z` block joined for two datasets** | HEAD `datasets/merge_plates/merge_plates_compute.py:323` `_merge_z_block` (unions `page0_wells`, keeps dataset 1's `planes_total`/`plane_indices`) · i12a round 1 had a second copy in Concatenate | I12b · I12a | **DIFFER on HEAD (read):** Merge Plates of a 5-plane and an 11-plane analysed plate states `planes_total: 5` for both plates' wells. **Fixed on i12a round 2** (`dataset_paths.merge_z_blocks`, one join, extent fields nulled where they differ) | done on i12a | — |

## The last commits on this branch

- a1daecf31 A20, A26: say a lost change only when one was made, and refuse an infinite QC bound
- 079ad347b A26: a section write on a minimal dataset state does not require the new flags
- 6d11fee6e A20: count the records and values a load could not use
- 758c3d976 Record what row A26 was measured on
- 08e3f780d A26: say a refused save only where it is true, and name the dataset it is about
- d908cd363 A18: reproduce the overwrite, and say a refused gating edit on screen
- 7a2d30e2f Merge batch a21 of the quality tracker
- 31b31ffaa Add tracker row A30: a gating pass changes widgets from its worker thread
- 21f29b597 Add tracker row A29 and record A11's first review
- c969b7026 Merge batch a-gating of the quality tracker
- 17db7d986 Merge the gating batch into batch a21
- 4aea8c012 Record batch a21's acceptance and two test gaps in the tracker
- 4ea2dfad6 Record the three merged batches in the tracker
- 4efc95930 Merge the integration branch into the gating batch
- 4dffeee94 Merge batches a12, a17 and a-review of the quality tracker

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
