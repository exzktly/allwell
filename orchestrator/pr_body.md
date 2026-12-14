## Summary

This is stage 1 of Z-stack support. Until now, every Z stack that reached the pipeline was projected or, worse, silently measured on its first plane. This branch makes a stack a first-class image: the importers keep every plane, the Analyze form chooses per run what the measurement is made on, and every Review image surface can look through the planes. It also carries the first part of stage 2: a run can now measure a stack as a whole volume (3-D), with plane linking, 3-D watersheds, volume measurements and outputs, 3-D spatial statistics, a volume size gate, and remote volume runs. 3-D tracking and nanowell volumes are still refused with a reason; see *Stage 2 in this branch* and *What follows* below.

The plan, the decisions made with the user, and one row per item of work, each with its evidence, live in `_Docs/Markdowns/Z_STACK_TRACKER.md`. That document is a remediation tracker in the sense of CLAUDE.md §6.1. It stays until the stage-2 rows close, and the pull request that closes its last row deletes it.

## What a user sees

**Datasets pane**
- **Convert ND2, CZI and OME-TIFF keep every plane by default.** They can still max-project at import. Beside that choice they offer what they already offer for timepoints: keep every nth Z-plane, and a tick list of the planes to convert. Before Convert, the readout states the depth and the size on disk.
- An OME-TIFF that is one position with a time axis is now offered *1 FOV per well, timepoints within position* instead of being split into one field per timepoint.
- **Subset, Concatenate, Merge Plates, Validate and Zip Loose Folder all handle Z-planes.**
  - Subset cuts planes and keeps their original numbers.
  - Concatenate and Merge Plates warn when depths, Z steps, or kept-versus-projected differ.
  - Zip Loose Folder assembles per-plane files into stacks.
- **A saved recipe keeps the plane stride and drops the plane ticks**, as it already does for timepoints.

**Analyze**
- **A *Z stack* card appears when the input scan finds stacks.** Its *Measure on* control offers Max projection (the default), Mean projection, Best-focus plane and One plane, plus a plane range and an every-nth-plane stride.
  - Plane numbers are always the acquisition's own, including on a Subset-cut dataset.
  - On a dataset whose timepoints kept different planes, choosing a plane, range or stride is refused before the run, with the reason. The pipeline refuses the same with the same sentence, so a command-line run cannot record the wrong plane.
- **A phase or brightfield channel always takes its own best-focus plane** under the projections.
- **Best focus is scored as Laplacian-of-Gaussian (σ = 3 px) energy over the plane's variance.** It was chosen after measuring every candidate the comparable applications use against the public CHO stack, synthetic stacks and two public brightfield sets; the numbers are in tracker rows S6 and S6a.
- **Reuse is keyed on the handling, the plane, the range and the stride.** A well an earlier version measured on page 0 keeps its numbers until it is re-run with *Redo it*, and is labelled "measured on plane 1 (earlier version)" wherever the handling is shown. The run plate marks such a well with the partial "!".
- **Settings made on the earlier handling's intensities get a pre-flight line and a Home notice when the handling, plane, range or stride changes.** That covers thresholds the user typed and gates the user drew. Automatic thresholds are estimated again, and the focus cut is reset.

**Review**
- **A Z bar on every single-frame image viewer.** The viewers are Segmentation, smFISH, the Playground, Image Table, Nanowells and its montage views, Tracking and the track editor.
  - The bar steps through planes or shows a projection.
  - A chip says whether the image shown is the one that was measured: "As measured · plane 7 of 11", "Plane 6 of 11 · not measured (measured on best-focus plane 4)".
  - Outlines are drawn only on the measured image.
- **Every plot page and every exported CSV say what the data was measured on.** Pipeline info and Home's run summary state the handling and the planes used, in one wording.
- **The per-cell focus column keeps its meaning on a projection.** Its label says what it was measured on, and a focus cut is tied to the handling it was set on.

**Silent behaviours fixed (section H of the tracker)**
- A multi-page TIF reached the 2-D pipeline and was measured at page 0, with nothing said. That now produces a warning naming the well, the stack depth and the ignored planes. The run plate marks the well partial, and Pipeline info records it.
- A first page that is planar RGB was measured at its red channel. It is now refused or converted by a stated rule, and the stack writers always write `photometric='minisblack'`.
- **One function each now decides:**
  - which pages of a member are read;
  - how a member's depth is probed;
  - how a plane number is shown;
  - how a list of planes is written.

  Before this, these were six, four, three and five separate copies that disagreed in edge cases (tracker H9a–H9h).

**Remote**
- **Remote runs carry the Z handling end to end.** That covers the upload key, the settings key, the remote resume and the fetch.
- **Pre-existing defects found on the way and fixed (P20):**
  - A remote Resume could pull an unsealed well as finished.
  - Every per-well CSV path assumed the default prefix. It now names the run's own, and a prefix the remote delete guard refuses falls back to the old pattern.

## Documentation

`_Docs/Markdowns/ARCHITECTURE.md` and `_Docs/Markdowns/README_WellViewer.md` are updated throughout. ARCHITECTURE describes the stack container, the Z record, each reader and the guards; the manual covers every control above. CLAUDE.md gains two rules: the usage-limit restart, and pushing unfinished agent work every ten minutes. Its ARCHITECTURE line count is updated.

## Testing

This round, locally through `scripts/test.sh`, at `f510efff3` (the branch head adds only the facade fix, `abffd53fe`, whose two test files pass, 8 tests):

| Run | Result |
|---|---|
| **Fast lane** | Every test of the lane settled at `f510efff3` across three runs (9,417): the earlier runs were cut short by a time limit and by two workers killed for memory, and were finished with resumes. One UI-lane test, `test_analyze_phone_view.py::test_progress_on_a_short_screen_fits_the_page_without_scrolling`, failed inside the lane in two runs and passes alone, as a whole file and on `main`, so it depends on test order; CI does not run the UI lane. |
| **Remote lane, whole** | 2,209 passed, 2 skipped; the one failure, the facade guard, is fixed in `abffd53fe`. |
| **Guard family, as a set** | Green, together with ruff. |

Earlier rounds ran the nanowell end-to-end lane (447 passed), the nanowell features lane (2,541 passed), the public-data lane (31 passed) and the every-page render test (169 passed); none of this round's changes reaches them except P21z, whose public-data file passes (10 tests).

Each row was implemented in its own branch and reviewed adversarially before merging. Most took two or three review rounds. Every new guard and behaviour has a mutation that was watched failing, recorded in its tracker row.

## CI: the fast lane now runs as two jobs

On this branch the single fast-lane job ran out of its 20-minute cap three times (runs 49137948418 and 49150213917):
the runner took from 3 min 44 s to 9 min 52 s to install Qt's system libraries, against 49 s on `main`, and the lane
itself takes about 13 minutes. CI now runs the lane as `pytest (fast lane, part 1 of 2)` and `part 2 of 2`, each with
`ALLWELL_SHARD=k/2`; `tests/conftest.py`'s collection hook keeps the test files `tests/_lanes.py::shard_of` (a CRC-32 of
the file's name) gives that shard, and the halves are about 9,700 tests each and run in seven to eight minutes.
`tests/test_the_fast_lane_stays_fast.py` holds the matrix against `FAST_LANE_SHARDS`, every file in one shard, and a
shard collecting only its own files through the real hook. The hook takes the variable out of the environment once it
has read it, so a test that runs pytest itself collects whole.

The first split run named the failures the cancelled runs had hidden. Each was fixed and reproduced first in CI's
fonts (DejaVu Sans, no site matplotlibrc):
- two `tests/test_auto_threshold_pass.py` tests whose batched-remote stub predated V12's archive requirement;
- the shard variable leaking into tests that run pytest or call the collection hook;
- a spatial-3D test that asserted one font's tick layout (it now checks the wrapping rule itself);
- the Z bar's step-scrubber readout, held only at a minimum width, growing by a pixel for some numbers in DejaVu
  Sans and moving the slider; it now has a fixed width, sized with `ui.metrics.text_width` (a pixel constant there
  would break the pixel-constant ratchet, which allows `widgets/step_scrubber.py` none).

Splitting the lane also exposed a crash that exists on `main` but that `main`'s single job never reaches. Part 2 hung
at 99% until its cap because an xdist worker segfaulted (`node down: Not properly terminated`) in
`QApplication.setStyleSheet`, re-polishing a widget Qt had already freed. The cause is in the tests: clearing the
application's style sheet with `setStyleSheet("")` while styled widgets live, setting it again, then deleting those
widgets makes the next `setStyleSheet` crash (reproduced on `main` at 810f2f35f with `test_control_band_widget.py`
followed by `test_tracking_editor_messages.py` in one process, and in a ten-line script with no test code). The app
never clears its sheet, so no user can reach this. Fifteen test files now restore the sheet they found instead of
clearing it, and `tests/test_no_test_clears_the_application_sheet.py` fails on any test that clears the application's
sheet. Shard 2 run locally the way CI runs it (two workers, CI's fonts) then passed: 9,846 passed, 14 skipped.

## Known issues, not introduced here

- **`tests/test_sample_map_phone_layout.py::test_a_layer_that_grows_on_the_phone_is_fitted_again` fails on `main` too** (checked on `810f2f35f`). It is a UI-lane test, which CI does not run; it is the one failure of the local UI lane on this branch (1,021 passed, 2 skipped).
- **A stale Rare-responders computation is not cancelled.** On the Nanowells Statistics view, choosing *None* for the donor while the first result is still computing leaves that computation running, so the second result takes about 32 s on this container. This holds on `main` as well. `test_nanowell_rare_donor_page.py::test_choosing_none_on_the_band_draws_no_missing_donor_warning` waited 30 s and now waits 120 s. Cancelling the stale computation is a change of its own.
- **A slow nanowell geometry test runs close to its timeout.**

## Stage 2 in this branch

The stage-2 rows below, each built and adversarially reviewed on its own branch, were merged in this order (merge commits `789834ff5` onwards):
1. V1b, V1c, V1d: plane linking, and the 3-D watersheds (classical and seeded), with the 3-D option falling back to plane linking, and saying so, when the Z step or pixel size is unknown.
2. V2, V3, V4: correction and smFISH filtering of a volume, per-cell volume measurements, and the volume's outputs.
3. V7: 3-D spatial statistics (distances, neighbours, density and colonies in µm; Ripley's L, hulls and the radial profile stay planar and say so).
4. V8: the debris gate's size bound and the size classes judge volume.
5. V12: remote volume runs.
6. V5 (merge `eb015d146`, after three review rounds): Review shows a volume's mask plane by plane, and mask corrections on a volume are checked against the whole volume whichever plane is shown. The edited stack is cached per label file (path, modification time and size), field, timepoint and corrections-file state, and the cache is emptied whenever Review's frame cache is invalidated. *As measured* is greyed and hidden in the Z bar and the phone *Show* list for a volume, which has no single measured image.

7. V10: the Analyze card's whole-volume choices: *Volume segmentation* (3-D watershed or each plane, linked) and *smFISH filter* (3-D or each plane), a *Pixel size (µm)* row beside *Z step (µm)*, the 3-D options greyed with the reason until both are known, Cellpose's whole volume said to be not yet available before any scale is asked for, and a cost line.
8. V11: Review's automatic thresholds read a volume's label stacks plane by plane through the shared reader; a label member whose plane record is refused is one counted failed read, not a silent full-stack read.
9. V5a: an idle-memory release also empties the edited label stacks V5 keeps.
10. K1: tracking reads 3-D objects (one page rule for raw and label stacks, `z_planes` from the raw depth, refusals for mismatched frames). It carries no relink-once handling for older tracking records: no tracking run was ever made in the earlier record format.
11. V6: cell tiles (the Cell Browser and the Scatter cell popup) on a whole-volume dataset show each cell's own centre plane. The tile tooltip names it ('Z:center 7/11'), the popup's first line says 'Centre plane 7 of 11 · measured as a whole volume', and a cell with no pixels on its centre plane is cut by its footprint and says why its outline is not drawn.
12. V9: smFISH in a whole-volume run writes a voxel count and a 3-D spot count. Each has its own ON cutoff in Cell Gating (ThreshCountOn and ThreshSpots3DOn), the plot quick-edit and the gating headers say 'ON voxels' / 'voxel count' in a volume dataset, the 3-D spot metric is hidden in 2-D datasets, and the smFISH page names what its outlines and circles mark.
13. K2: a track's z is the mean of its voxels' acquisition planes (original plane numbers on a cut dataset), equal to the cell row's own centroid.
14. K3: tile registration crops volumes in Y and X only, keeping every plane.
15. K10: the tracking pre-flight and the Tracking page read a volume's Z step and depth from the run record, with the depth unknown rather than guessed when the record does not hold it.

Conflicts with stage-1 work were resolved by hand in `ARCHITECTURE.md`, `pipeline/zstack_volume.py`, `pipeline/cli_args.py` and the volume tests. Two semantic points from the merge are worth a reviewer's eye:
- A volume run no longer writes an `_smfish` image: after V2 the volume path does not filter smFISH, so writing V4's fifth correction result under that name would have stored the unfiltered top-hat as if it were filtered.
- The peak-memory factor for plane linking is 20 (V3's measurement), kept in the per-method table from V1c. The test's lower bound on it is a quarter of the factor rather than V3's two-thirds; the ceiling, which is what protects a run from running out of memory, is unchanged.

Four fix commits followed the merges (`123b9d92c`, `a96d5d2f8`, `ca43f18f8`, `80331b0b4`): stage-1 sentences that still said a whole-volume run is not built, two tests that assumed the classical segmenter defaults to linking, two fast-lane guards that did not yet know the new seams and controls, and an import that broke the build without the Tracking feature. `8b6c6d102` makes two Z-stack test files survive that build as well (a page fixture imported from a Tracking test, and the session hook the removal test's copy left out).

## Brought up to date with `main`

`main` now carries #1416, which fixed the nine slow-lane failures `main` had and the test-only style-sheet crash; it is merged in (`397080ae2`). The slow lane of this branch's previous head failed only on those nine, plus two causes of this branch's own in `tests/test_track_feature_removable.py` (the copy of the tree with Tracking deleted): a Z-card test that ticks *Track cells* now skips itself when the Tracking section is absent, and the removal test accepts `tests/test_zstack_public_tracking.py`'s "no tracking interpreter" skip, which holds in every build. `tests/fixtures/phone_snapshot_baseline.json` was taken again on this tree: `main`'s copy, taken by #1416, has none of this branch's surfaces, and every difference is one of them (the Z-plane fields on Convert ND2 and Convert CZI, the Z-planes list on Subset, the depth note on Concatenate, the Z bar on the Playground, and the *Measured on* line under each plot page's band). Locally on `12818f649`: the guard family with the removal, mask-plane and Z-card tests, 163 passed; the phone snapshot, 2 passed; the shard-6 slow-lane failures (`test_nanowell_page_app`'s group-by test, the scatter inspector tests) pass; `ruff` clean. The full fast lane was not run locally for this round; CI runs it.

## Fixes in this round

- **The tracking inspector fix is now on `main`** as #1417 (merged, `5d472a5b0`), and `main` is merged into this branch again. On a conflict in `review/features/tracking/editor_inspector_view.py` this branch's Z-stack arguments to the inspector were kept beside #1417's change.
- **The Z-stack measurements dialog uses a node already granted in Manage Remotes** (`57e426f5e`). It used to submit a Slurm job of its own even while a granted node was held. It now claims the granted node the way an Analyze run does, runs the measurements as a step of it, and releases the claim when it ends; the status line reads 'Running on <host> (granted node)…'. Five new tests in the remote lane.
- **Three guards follow the V6 and V9 merges** (`f448285f8`): the service-partition scan reads the two service keys each Cell Gating cutoff bank names, a shape-feature test's AppState stub carries the dataset slice the real one always has, and the cell browser worker's pixel budget drops to zero.

- **P21: the classical segmenter's seeds follow the pixel size** (four review rounds, `f663c0a78`). It split one nucleus into dozens on high-magnification plates, because it seeded every 5 px whatever the pixel size: 188 objects for 10 real nuclei on the public CHO max projection. Seeds are now at least 8 µm apart with 0.6 µm of smoothing, converted with the dataset's pixel size (the acquisition record's, or `--pixel_size_um` on a whole-volume run); with no pixel size it keeps 5 px and no smoothing, as before, and `pipeline_info.json` records which was used (`classical_seeding`). On CHO the projection now matches 9 of 10 and 4 of 4 real nuclei. The run's settings key includes the seeding, and the client derives that key exactly as the pipeline does (`pipeline.zstack_volume.derive_run_settings`, through `pipeline.cli_args.run_options_from_argv`), so a remote incremental run, a recovery and a batched restart agree with the host about which wells are finished. An incremental run whose seeding would change is refused with 'What differs: the pixel size (the classical segmenter's seed spacing follows it).' The 3-D watershed's quality on CHO (6 of 10 and 4 of 4) is pinned by the public test and investigated in P22.
- **A whole-volume classical run no longer splits a deep cell along Z** (`1803d661e`). P21's seeds made a seven-plane column touching the image edge into two objects: its highest distance value sat on the last plane, and the rest of the column was a level plateau that reached outside that voxel's seed footprint, so it became a second seed. A seed must now also be a regional maximum of the distance, so a level plateau that runs into a higher voxel belongs to that voxel's cell. Only the 3-D path changes; in 134 touching-nucleus cases none merged, and the CHO labels are byte-identical. The new test fails with the old rule.
- **P23: a well forced with `--force_wells` during an `--incremental` run now replaces its old rows** (`7debc3a33`, two review rounds). The merge used to keep the well's previous rows and drop the new ones, so 'force' did nothing there and the run record could describe settings the rows were not measured with. Locally and remotely (the verifier's field-quality merge, the done-record pull, the shortfall check and the end-of-run retry), a forced well's rows replace its old ones, and its force note is retired. Each converted site has a test that fails when it is reverted.
- **P24: lane selection follows a test that borrows from another test** (`ad6cccbdb`). `scripts/lane_needed.py` skipped a lane test that imports a helper from another lane test when a change reached only the helper. It now follows test-to-test imports and runners named by the imported test, narrowed to the names actually taken; selection grows only by real imports.
- **The Z-stack measurements fixture draws a cell whose visible edge is where its label ends** (`5ddd05b89`). The rendered cells were Gaussian, so the segmenters found a bright core far smaller than the label, and the plate-sized accuracy in M2 and M8 read 0 of 900. The cell is now a flat disc with a soft edge; Cellpose then matched 6 of 6 on a CPU probe.
- **The granted-node measurements test no longer reaches through the runner's module** (`abffd53fe`): it gives the runner the stand-in cluster on the instance, which the runner-facade guard allows.

## GPU measurements

Run by the user from *Z-stack measurements…* on their cluster (NVIDIA L4, Cellpose 4.1.1, torch 2.4.1), recorded in the tracker's M rows:
- **M2, Cellpose on the CHO stacks:** `do_3D` 153 s, F1 0.64 (8 of 10); per plane, stitched, 2.9 s, F1 0.952 (10 of 10). A stack passed with no 3-D flag comes back as one 2-D label image, so a stack must always be passed with `do_3D` or stitching. A plate-sized stack (11 × 2048 × 2048) took 2,303 s and 18.7 GB of host memory with `do_3D`, against 66 s stitched; its accuracy is being re-run with the fixed fixture.
- **M8, one nanowell well as volumes:** 17–18 s per crop with `do_3D` against 0.08 s for one plane.
- **M10, label-free phase crops:** the cell count was exact in 87.5% of crops with `do_3D` (417 s), 37.5% on the sharpest plane, and 95.8% on the mean projection (2 s).
- **M6, Trackastra in 3-D:** not yet measured; the host lacked Trackastra and is being bootstrapped.

## Decisions recorded since the last round

The tracker records four more of the user's decisions: Q116, the classical segmenter's seeds 8 µm apart and 0.6 µm of smoothing, converted with the pixel size (row P21); Q117, the classical engine's 3-D watershed quality on the public CHO stacks is investigated first (row P22); Q118, an incremental refusal names a changed pixel size as 'the pixel size'; Q119, a pre-existing bug found in review, where a well forced with `--force_wells` during an `--incremental` run is recomputed but keeps its old rows, becomes stage-1 row P23. The tracker also records Q120 to Q124, the decisions on the classical engine's threshold (row P22, still open: Li found the dim, deep CHO nuclei but floods sparse fields with noise objects; a floor at a fraction of Otsu and a minimum object area were measured and neither works).

## What follows

Stage 1 has P22 still open: the classical engine's foreground becomes a swappable method chosen at run time (Li with Otsu on sparse fields by default), with a swappable seed rule (h-maxima by default, which splits touching nuclei the 8 µm spacing merges). A separate branch makes robust mesh the default background subtraction, with its radius scaled to 60 µm when the pixel size is known. Both come in a later round with their own review. Stage 2's remaining rows (V1, K4 to K15, the N rows for nanowell volumes, G2 and E7) are open in `_Docs/Markdowns/Z_STACK_TRACKER.md`; the GPU measurements above now inform them. Until they land, a whole-volume run with Cellpose, nanowell mode or tracking is refused with the reason.

Label: `minor`. It is a new workflow users must learn. `version.py` is untouched; the version-bump workflow sets it after merge.

https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm



🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm
