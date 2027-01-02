# Hand-off for row A27

Built 2027-01-02T08:45:13Z from branch `claude/quality-a-gating-2` at `18585ad165cba9863456f3e5b33cc6f5f8e58d0f`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A27 | A cancelled gating pass writes the previous dataset's hand exclusions onto the next one | A24 | review | Reproduced before the fix: with X's pass held in its last step and Y opened and re-gated, Y's A02 had 5 cells with `Curation_Pass == 0` (expected 0); with the exclusions cleared during the step, A02 and B02 each kept 5. The step now takes and writes each well's frame under the pass's lock and reads each override after taking the frame; on two 3,000,000-row wells with 400,000 exclusions the longest hold was 11.1 ms of a 16.2 s step. `tests/test_a_cancelled_gating_pass_writes_no_curation.py`, `tests/test_quitting_with_a_pass_still_running_ends_cleanly.py`. Data checked: 2026-12-31, two synthetic datasets with the same well names, five cells excluded by hand in each of the first one's two wells and none in the second. |
| A27 | **Scientific-Python review of the section diff** | `done` | two subagent passes | The first found the defect §D.2e records and §D.2f answers: `edge_focus` was not brightness-invariant under photon-limited noise — 2.1x at constant focus with a cross-over — and **every test missed it because the fixture used spatially uniform additive noise and one amplitude per nucleus** (§7.5 #8, my own differential on my own fixtures). The second pressure-tested the whole feature including its controls and returned twelve findings, which are rows D17–D28 rather than rows under this one, because by then the work had a section of its own |
| A27 | **Converter views and plans, pre-existing copies the Z rows extended in both** | `datasets/czi_import/view.py:255` / `datasets/nd2_import/view.py:223` `_build_params` (identical at `810f2f35f`, 83 → 95 lines each) · `czi_import_compute.py:389` / `nd2_import_compute.py:323` `problems` (23 → 28) · `_plane_fields` ×3 (CZI 573, ND2 466, OME 857) · `_set_z_offered`, `_set_reading` ×2 | I3/I6/I10a/I10c each edited both copies | Identical (hash) | a shared converter-view mixin in `datasets/core/` | ~130 |

## The last commits on this branch

- 18585ad16 Give the curation projection's frame helper a name no test uses
- 9abf2eb07 Merge the integration branch into batch a-gating-2
- 7a2d30e2f Merge batch a21 of the quality tracker
- 31b31ffaa Add tracker row A30: a gating pass changes widgets from its worker thread
- a3fa035e9 A27: a cancelled gating pass writes no hand exclusion onto a frame
- 21f29b597 Add tracker row A29 and record A11's first review
- c969b7026 Merge batch a-gating of the quality tracker
- 17db7d986 Merge the gating batch into batch a21
- 4aea8c012 Record batch a21's acceptance and two test gaps in the tracker
- 4ea2dfad6 Record the three merged batches in the tracker
- 4efc95930 Merge the integration branch into the gating batch
- 4dffeee94 Merge batches a12, a17 and a-review of the quality tracker
- af89925d6 Add tracker rows A27 and A28 from the review of the gating batch
- d94e15326 Close the review's findings on the typed save and the text-decided outcomes
- 10c231bf8 A25: quitting with a thread still running ends the process, not aborts it

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
