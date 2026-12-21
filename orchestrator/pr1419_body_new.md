## Summary

Stages 2 and 3 of Z-stack support. Stage 1 (PR #1415, merged) let a run keep a plate's Z stacks and choose how each field is reduced to one image (a projection, one plane, or the best-focus plane). Stage 2 adds the modes that measure the stack itself, and carries them through tracking, nanowell mode, registration and every Review page. Stage 3 adds ways to look at a stack in Review: side views, a per-cell 3-D inspector, plane-strip tiles in the Cell Browser, and a Batch Export that runs in the background. `_Docs/Markdowns/Z_STACK_TRACKER.md` is the full record: each row's specification, the evidence it was accepted on, and every decision made with the user (§8 and §8a).

The tracker stands at 197 rows done, 47 deferred and 5 declined, with no open row. It is kept rather than deleted, because it is the record of the deferred rows: the rotatable 3-D volume window (R18) continues in its own pull request, stacked on this one, and the tracker's final reconciliation (D3) runs in the pull request that closes the last open row.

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
- **Stage 3: looking at a stack in Review (rows R and H21).**
  - **Side views (R17).** An XZ strip under the image and a YZ strip beside it, cut through a crosshair you place or showing the brightest value over the region. Available on the Segmentation page, the Playground and the Tracking film, and as a Batch Export mode with one figure per field. Z is stretched only when a true-scale strip would be too thin, and the stretch and the true plane spacing are printed on the figure. The strips follow the page's Stage: on the flat-field Stage each plane is divided by the field the run used.
  - **Per-cell 3-D inspector (R30).** For a selected cell: XY, XZ and YZ cuts of its crop at true scale, a rotatable surface drawn from its mask, its area on each plane, and the run's values for it. Opened with *Inspect cell* from the Cell Browser or the Scatter popup. It can be saved to Saved Plots, which the headless report redraws.
  - **Planes strip tiles (R31).** The Cell Browser's *Tiles show* can show each cell's planes side by side; the default stays the centre-plane tile.
  - **Batch Export in the background (H21).** Every mode runs on a worker thread, so the window stays usable. Progress is shown per figure, and *Cancel* stops after the figure in hand and keeps nothing. Loading another dataset or closing the window cancels a running export first. The export keeps its own statistics and population stores and a snapshot of its settings, so nothing it computes reaches the window's caches and nothing the window changes mid-run reaches the export. One lock guards matplotlib's global settings across export, Save figure and copy to clipboard.
- **Fixes found along the way**, among them:
  - Signals connected weakly so a closed window is released.
  - A guard that every test releases the buttons it presses.
  - A forced well under `--incremental` now replaces its old rows.

### Behaviour that changes for existing users

- Classical segmentation now defaults to the Li foreground and the depth-of-the-dip split, so 2-D classical masks differ from before.
- The default background is the robust mesh.
- Batch Export no longer freezes the window. A run can be cancelled, and loading a dataset or closing the window cancels it first.
- The tile-brightness ceiling in `tests/test_nanowell_tile_brightness.py` moves from 0.05 to 0.06, because G5's registration shifts nanowells by about 0.1 µm. The reason is written at the site.

### Docs

- `_Docs/Markdowns/ARCHITECTURE.md` describes the new modules, contracts and guardrails.
- `_Docs/Markdowns/README_WellViewer.md` describes every new control and output.
- `CLAUDE.md` gains the session rules added during this work, among them:
  - the usage-limit restart;
  - pushing unfinished agent work, and a hand-off branch per open row, every ten minutes, and when those backup branches are deleted;
  - one shape for status updates;
  - never interrupting a test lane;
  - a container-wide test gate and a temp directory per run.

## Test plan

All runs below are local, at the commits named. `ALLWELL_RESUME=1` was used to finish runs that were cut short, so each lane is settled across runs, as `scripts/lane_status.py` reports. The container's disk filled twice during the day. Those runs' errors were "No space left on device" and truncated files; the runs were finished with resume runs, never counted as passes.

- **Fast lane:**
  - Whole, at `f56cc6de2` (stage 3 with H21 merged, the same code as this branch apart from documentation): 22,042 passed, 46 skipped, 0 failed.
  - At `8b481889b` (stage 3 before H21): 22,008 passed, 0 failed.
  - The tests that read the documents changed since then: 66 passed at `61a0ec048`.
- **Gated lanes at `60cd906f7`, finished at `727845db1`:**
  - remote: 2,226 passed
  - public-data: 51 passed
  - nanowell: 481 passed, then the 26 left by the full disk passed at `727845db1`
  - nanowell-features: 2,748 passed and 1 failed: the full-page control walk test found the Playground's new Side views controls offered on no view of its 2-D dataset. `727845db1` records them as offered only on a Z-stack frame, with the test that drives them through the real page; then 29 passed.
- **Every row** was accepted by a fresh Opus review that re-ran mutations of each fix and the whole fast lane on the row merged with the integration branch (evidence in each tracker row).
- **The real linker:** 214 passed and 4 skipped with the tracking interpreter (`ALLWELL_TRACK_PYTHON`), at `34b78a6cd`.

The intermittent `test_a_double_click_leaves_no_button_down.py::test_a_window_shown_after_a_double_click_still_sees_the_pointer_arrive` failure is explained and fixed. A module fixture in `tests/test_analyze_help_section.py` left an Analyze window visible after its file. The harness now hides any window a test file leaves visible and names it in a warning, and the fixture closes its window.

The GitHub slow lane runs after this pull request merges, as its own follow-up.

Label: `minor` (new analysis modes and Analyze controls that users must learn).

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm
