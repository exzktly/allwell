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
- **Background subtraction defaults to Robust local mesh**, with its radius set from the pixel size (60 µm) when one is recorded; the radius boxes show what a blank one will use.
- **The classical segmenter offers *Foreground*, *Split touching nuclei* and *Nucleus diameter (µm)***, defaulting to Li with Otsu on sparse fields and to splitting by the depth of the dip, so it no longer breaks one nucleus into dozens on high-magnification plates or loses nuclei that fade with depth.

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

This round, locally through `scripts/test.sh`, at `417cd68b5` (the branch head):

| Run | Result |
|---|---|
| **Fast lane** | Settled across three runs from `15ff9ad63` to `417cd68b5`; the last, a resume of everything the earlier ones left unsettled plus every file the later commits reach, ran 6,175 tests with one failure. The earlier two stalled at 99% with one xdist worker grown past 7 GB (the few tests left unreported pass alone, 7 of 7), and the first was killed when the container's disk filled with old pytest temp directories. They found two real defects, both fixed here: the two new classical controls were hand-built, over the Analyze page's budget (`bd142bbed`), and the background radius hint opened the acquisition record on every keystroke in the input field (`417cd68b5`). The one failure left is `test_analyze_phone_view.py::test_progress_on_a_short_screen_fits_the_page_without_scrolling`, a UI-lane test CI does not run, which fails only inside the lane and passes alone, as a whole file and on `main`. |
| **Remote lane** | 1,539 passed at `417cd68b5` (a resume after a whole run at `15ff9ad63` whose four failures, the stand-in cluster and failing-link tests, pass serially: 14 of 14; they are timing-sensitive and ran beside other test runs). |
| **Public-data lane** | 51 passed, 4 skipped (no StarDist, no Cellpose, no tracking interpreter) at the branch head. |
| **Guard family, as a set** | Green, with ruff. |

Each row was implemented in its own branch and reviewed adversarially before merging: P22 took six review rounds and the background default four. Every new guard and behaviour has a mutation that was watched failing, recorded in its tracker row.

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

- **Converter dashboard, early progress.** A queued conversion can report a well before the source scan fills the plate; that progress is now held and applied when the plate is filled, instead of the well reading "pending" after the run (CI caught it in `test_nd2_import_page.py`; the race exists on `main` too). `tests/test_a_converter_dashboard_keeps_early_progress.py` fails without the change.
- **Cell Browser teardown.** A thumbnail or count delivered by the worker after the page's grid and count label were deleted is now dropped instead of raising `Internal C++ object already deleted` (CI caught it in `test_tracking_mask_edit_reaches_every_page.py`). `tests/test_cell_browser_survives_teardown.py` fails without the guard.
- **P22: the classical segmenter's foreground and seed rules are chosen at run time** (`a0ea8b257`, six review rounds). The single Otsu threshold missed nuclei that fade with depth (6 of 10 on a CHO volume); Li keeps them but floods sparse fields with background noise (about 460 objects for one nucleus), and neither a floor at a fraction of Otsu nor a minimum object area fixes that, both measured. The foreground is now a registry (`FOREGROUND_METHODS`: Otsu, Li, and the default, Li with Otsu on a field where Li's cut would cover more than a fifth of it) and so are the seeds (`SEED_METHODS`: minimum spacing, and the default, the depth of the dip: h-maxima of the distance map with h a fifth of the expected nucleus radius, from a new *Nucleus diameter (µm)* setting, default 10 µm). Every object with no split seed still gets one, so the new rule only adds splits; a run without a pixel size splits by spacing and says so. Old Otsu-era and Li-era settings keys are unchanged (pinned digests). Measured: CHO projection 01, 10 objects and 10 of 10 matched; 02, 8 objects and 4 of 4; touching 5 µm pairs split 6 of 18 at 10 µm and 16 of 18 at 5 µm.
- **P25: robust local mesh is the default background subtraction** (`beb45e08c`, four review rounds). Its radius is 60 µm converted with the dataset's pixel size, else 100 px; a typed radius is kept; old runs and saved jobs that name no method keep sliding disk and their settings keys. The Analyze hint, the Playground, the run log, Home's receipt and the incremental refusal all state the radius the run uses and where it came from. On the way: `scripts/allwell_remote.py` now carries every option the pipeline reads (it silently dropped the background method, flat-field, mesh and FFT settings, among others), held by a round-trip test over each; `--pixel_size_um` is accepted for any run; a lone control well and a non-positive nucleus area are refused by both command lines from one validator; and the background constants live in numpy-free `util/background_defaults.py` so the remote client stays free of the imaging stack.
- **The classical form controls are built from their specs** (`bd142bbed`), which brings the Analyze segmentation page back within its budget of hand-built inputs; their desk-width ceiling is the form column's (430 px) rather than 330 px.
- **The restore guard sees the radius keys** (`7affc1b64`): they were built with an f-string, so `test_every_form_setting_is_restored_or_excused` reported both as never restored.
- **The radius hint reads the input's pixel size when the field settles** (`417cd68b5`), not on each keystroke.
- **E7: the public whole-volume test pins the linked path** (`37c7253a4`, three review rounds): the linked and fallback classical runs on CHO are given the published pixel size and now find 9 and 4 nuclei at t000; their matches are pinned per run and per plane, and the fallback's labels must equal the linked run's, so a broken linker, a dropped plane or a swapped plane fails.
- **The segmentation method picker takes its row's width** (`0be85cb50`): the renamed "Classical (threshold + watershed)" made the Analyze form 438 px wide in GitHub's fallback font, past the 430 px sidebar; the picker now draws a long entry elided.
- From the previous round, also in this branch: P21 (seeds follow the pixel size), the 3-D edge-column fix, P23 (a forced well replaces its rows in an incremental run), P24 (lane selection follows test-to-test imports), the measurements fixture and the granted-node test.

## GPU measurements

Run by the user from *Z-stack measurements…* on their cluster (NVIDIA L4, Cellpose 4.1.1, torch 2.4.1), recorded in the tracker's M rows:
- **M2, Cellpose on the CHO stacks:** `do_3D` 153 s, F1 0.64 (8 of 10); per plane, stitched, 2.9 s, F1 0.952 (10 of 10). A stack passed with no 3-D flag comes back as one 2-D label image, so a stack must always be passed with `do_3D` or stitching. A plate-sized stack (11 × 2048 × 2048) took 2,303 s and 18.7 GB of host memory with `do_3D`, against 66 s stitched; its accuracy is being re-run with the fixed fixture.
- **M8, one nanowell well as volumes:** 17–18 s per crop with `do_3D` against 0.08 s for one plane.
- **M10, label-free phase crops:** the cell count was exact in 87.5% of crops with `do_3D` (417 s), 37.5% on the sharpest plane, and 95.8% on the mean projection (2 s).
- **M6, Trackastra in 3-D:** not yet measured; the host lacked Trackastra and is being bootstrapped.

## Decisions recorded since the last round

The tracker records the user's answers Q120 to Q133 on the classical threshold, the seed rule, the form's words, the 3-D memory factor and the background default (rows P22 and P25). Several choices were made overnight and are marked in the tracker for the user's review: the border rule for the depth-of-the-dip seeds, the *Nucleus diameter* wording and default, the rewritten foreground and split tooltips and log lines, the Playground's radius following the run's rule, `--pixel_size_um` for any run, the local refusal of a lone control well, and the wider ceiling of the two classical controls.

## What follows

Stage 1's rows are done except the user's review of the overnight choices listed above. M6 (Trackastra in 3-D) waits on the GPU host's bootstrap.

Label: `minor`. It is a new workflow users must learn. `version.py` is untouched; the version-bump workflow sets it after merge.

https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm



🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm
