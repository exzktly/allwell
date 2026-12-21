## Summary

Stage 2 of Z-stack support. Stage 1 (PR #1415, merged) let a run keep a plate's Z stacks and choose how each field is reduced to one image (a projection, one plane, or the best-focus plane). This branch adds the modes that measure the stack itself, and carries them through tracking, nanowell mode, registration and every Review page. `_Docs/Markdowns/Z_STACK_TRACKER.md` is the full record: each row's specification, the evidence it was accepted on, and every decision made with the user (§8 and §8a).

The tracker stands at 184 rows done, 48 deferred and 5 declined. Four rows remain open:
- **H19:** one-time parse and import costs in the test harness.
- **K9:** blocked on measurement M7.
- **W1:** not yet started.
- **D3:** the final reconciliation, which deletes the tracker.

### What it adds

- **Whole volume (3-D), rows V.** Cells are segmented in 3-D.
  - The classical engine uses a 3-D watershed scaled by the Z step and pixel size.
  - Cellpose defaults to native 3-D; stitching each plane into 3-D cells is the alternative, and the fallback when the Z step is missing.
  - "Each plane, linked" is a plane-by-plane alternative.
  - The Analyze form gains rows for the volume method, the Z step and the pixel size.
  - Volume measurements (voxel count, µm³, centre plane, 3-D smFISH spot counts with their own Cell Gating cutoff) reach the cell table, Cell Browser tiles, the Scatter popup and Pipeline info.
  - A run that falls back states why, in plain words, in the run log and in Pipeline info.
- **Tracking on stacks, rows K.**
  - Tracks are linked in 3-D with the Z distance in micrometres.
  - The Z step comes from the acquisition record, and a typed pixel size wins.
  - The exchange archive carries Z.
  - The Tracking page reads the pixel size the tracking step recorded.
- **Nanowell mode on stacks (rows N) and tile registration (rows G).**
  - Tiles are registered once, on the focus plane, and each plane's common drift is recorded.
  - Whole-volume nanowell runs state their cost before running.
  - The Nanowells page offers cell volume and its fold change.
- **Classical segmenter.** These changes reach 2-D runs too.
  - The foreground method can be swapped at runtime: Li, falling back to Otsu on sparse fields, is the default.
  - Touching nuclei are split by the depth of the dip, scaled to the nucleus diameter; splitting by minimum spacing is the alternative.
  - Seeds and smoothing follow the pixel size.
  - In 3-D, a plane that holds no foreground of its own gets no mask.
  - The default background is the robust mesh, with its radius set in µm.
- **End to end on public data (rows E) and slow-lane coverage (rows C).**
  - The public CHO and tubhiswt stacks are fetched by `scripts/fetch_public_data.py` and checked against recorded hashes.
  - New end-to-end tests cover single-cell tracking and 3-D cells (by slice and by whole cell), in regular and nanowell runs.
  - The tracking floors are measured on CHO.
- **Fixes found along the way**, among them:
  - Signals connected weakly so a closed window is released.
  - A guard that every test releases the buttons it presses.
  - A forced well under `--incremental` now replaces its old rows.

### Behaviour that changes for existing users

- Classical segmentation now defaults to the Li foreground and the depth-of-the-dip split, so 2-D classical masks differ from before.
- The default background is the robust mesh.
- The tile-brightness ceiling in `tests/test_nanowell_tile_brightness.py` moves from 0.05 to 0.06, because G5's registration shifts nanowells by about 0.1 µm. The reason is written at the site.

### Docs

- `_Docs/Markdowns/ARCHITECTURE.md` describes the new modules, contracts and guardrails.
- `_Docs/Markdowns/README_WellViewer.md` describes every new control and output.
- `CLAUDE.md` gains the session rules added during this work: the usage-limit restart, and pushing unfinished agent work every ten minutes.

## Test plan

All runs below are local, at the commits named. `ALLWELL_RESUME=1` was used to finish runs, so each lane is settled across runs at that commit, as `scripts/lane_status.py` reports.

- **Fast lane:** passed at `b4efdfaf7`. This run re-ran the 4,526 tests the earlier runs at `52ba7f3fb` and `675093b93` had not settled; 4,519 passed and 7 were skipped.
- **Gated lanes at `34b78a6cd`:**
  - remote: 2,223 passed
  - nanowell-features: 2,747 passed
  - nanowell: 500 passed; its one failure (tile brightness) was fixed and passes at `b4efdfaf7`
  - public-data: 54 passed
- **The real linker:** 214 passed and 4 skipped with the tracking interpreter (`ALLWELL_TRACK_PYTHON`). The public CHO tracking test also passes.

Two tests failed once each in a full lane and pass whenever they are run alone:
- `test_a_double_click_leaves_no_button_down.py::test_a_window_shown_after_a_double_click_still_sees_the_pointer_arrive`
- `test_playground_controls_are_specs.py::test_a_frame_choice_writes_the_state_and_renders`

Both now report Qt's pointer state or the page's inputs when they fail, so the next failure names its cause. Their cause is not yet known.

The GitHub slow lane runs on this branch after CI; its findings will be fixed on this PR.

Label: `minor` (new analysis modes and Analyze controls that users must learn).

---
_Generated by [Claude Code](https://claude.ai/code)_
