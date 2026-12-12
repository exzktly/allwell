# R16 round-1 fix list (Opus review REJECT) and the user's rulings

Branch zstack/r16 at 1950e5114. Merge the integration branch claude/kind-hypatia-zqnzam (now 208f025eb or later) in first.

## User rulings (tracker §8a Q75, Q76; Q77 is a separate row P17, not yours)
- Q75: in a `plane` or `best_focus` run, a plane the run did not use is NOT measured (no outlines) AND the chip names where the cells are:
  `Plane 6 of 11 · not measured (measured on best-focus plane 4)`; for a One plane run `Raw · plane 3 of 5 · not measured (measured on plane 2)`.
  When best focus has no record for the field, keep the fallback (dashed look-only, chip names the handling) inside plane_indices.
- Q76: a stacked legacy dataset (no z block) always shows the chip, with the bar's depth as the total:
  plane 1 -> `As measured · plane 1 of 11`; other planes -> `Plane 6 of 11 · not measured`.
  Update R4's CHIP_CASES accordingly.

## Reviewer fixes
1. best_focus with range/stride: planes outside `plane_indices` are not measured in every field, record or not. Fix `review/domain/z_view.py::measured_planes` (best_focus branch) and `dataset_dims.plane_options` (mark planes outside plane_indices for best focus). Repro block: {"handling":"best_focus","planes_total":11,"plane_indices":[2,4,6,8],"range_index":[2,8],"step_every":2}: plane_options must mark 1,2,4,6,8,10,11 (1-based: indices 0,1,3,5,7,9,10) "(not measured)"; is_measured_plane(0, block) False. Add both to IS_MEASURED and the plane-list tests.
2. On a cut file, chip_text and label_token must use source numbers and source total (ZFrame.numbers/total), matching the readout (`3 / 11` -> chip `plane 3 of 11`, label `Z:3/11`). Add a test on the cut-file _World: chip, label and readout agree at page 0. Remove the ARCHITECTURE sentence documenting the contradiction.
3. Restore a test of R1's file-depth fallback in tests/test_zstack_decode_door.py: a no-z-block case reaching `_first_image_depth`, asserting the legacy marking [("1",0),("2 (not measured)",1),...]. Prove it: deleting the `if depth is None: depth = _first_image_depth(ctx)` fallback must fail it.
4. tests/test_zstack_unmeasured.py:118-119: assert the one exact string, not an `or`.
5. README: qualify "every other plane of that field reads `not measured`" — until P16 merges the best-focus record is dropped by the loader; or better, word it as true once P16 lands and note the dependency in your hand-back (P16 is in review; do not edit read_pipeline_info).
6. R6 (in review) must store the plane index, never the label: check nothing in R16 persists or parses plane_options labels.

Mutate each fix and record the failing test + message. Run tests with ALLWELL_TEST_WORKERS=1 via scripts/test.sh. Follow impl_brief.md's hand-back format.
