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

All runs below are local, through `scripts/test.sh`, at `7842f453f` unless stated otherwise. The branch head, `811c4d921`, adds to that only the rare-donor test's longer wait (see *Known issues*); that file's nine sibling files pass at it, 168 tests.

| Run | Result |
|---|---|
| **Fast lane, whole** | Every test settled across three runs at `3e7b8f614`, `81f96bd1a` and `7842f453f`; the last two were resumes. Last run: 4,468 passed, 8 skipped. |
| **Remote lane** | 2,164 passed |
| **Nanowell end-to-end lane** | 447 passed |
| **Nanowell features lane** | 2,541 passed, 5 skipped. One test timed out at 30 s; see below. |
| **Public-data lane** (`ALLWELL_PUBLIC_DATA_REQUIRED=1`) | 31 passed. The slow full E3 case (kept and projected tubhiswt stacks give byte-identical results across all 43 timepoints) passed earlier in 23 minutes. |
| **Every-page render test** | Every page, on every screen, for six datasets including the public CHO stacks: 169 passed in 80 min |
| **Guard family, as a set** | Green, together with ruff. |

About the fast lane:
- The first whole run found nine failures. All came from integrating the rows: stale test setup, the help-line limit, a hand-written timepoint, an inline pixel multiplier, and a style hook with no rule. They are fixed in `1a5df1368` and `7842f453f`.
- Six other failures in those runs were xdist workers killed by the container's memory limit (`dmesg`: a worker at 4.5–5.9 GB). They pass alone. The lane now runs with two workers on this container.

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

Thirteen stage-2 rows, each built and adversarially reviewed on its own branch, were merged in this order (merge commits `789834ff5` onwards):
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

Conflicts with stage-1 work were resolved by hand in `ARCHITECTURE.md`, `pipeline/zstack_volume.py`, `pipeline/cli_args.py` and the volume tests. Two semantic points from the merge are worth a reviewer's eye:
- A volume run no longer writes an `_smfish` image: after V2 the volume path does not filter smFISH, so writing V4's fifth correction result under that name would have stored the unfiltered top-hat as if it were filtered.
- The peak-memory factor for plane linking is 20 (V3's measurement), kept in the per-method table from V1c. The test's lower bound on it is a quarter of the factor rather than V3's two-thirds; the ceiling, which is what protects a run from running out of memory, is unchanged.

Four fix commits followed the merges (`123b9d92c`, `a96d5d2f8`, `ca43f18f8`, `80331b0b4`): stage-1 sentences that still said a whole-volume run is not built, two tests that assumed the classical segmenter defaults to linking, two fast-lane guards that did not yet know the new seams and controls, and an import that broke the build without the Tracking feature. `8b6c6d102` makes two Z-stack test files survive that build as well (a page fixture imported from a Tracking test, and the session hook the removal test's copy left out).

## Brought up to date with `main`

`main` now carries #1416, which fixed the nine slow-lane failures `main` had and the test-only style-sheet crash; it is merged in (`397080ae2`). The slow lane of this branch's previous head failed only on those nine, plus two causes of this branch's own in `tests/test_track_feature_removable.py` (the copy of the tree with Tracking deleted): a Z-card test that ticks *Track cells* now skips itself when the Tracking section is absent, and the removal test accepts `tests/test_zstack_public_tracking.py`'s "no tracking interpreter" skip, which holds in every build. `tests/fixtures/phone_snapshot_baseline.json` was taken again on this tree: `main`'s copy, taken by #1416, has none of this branch's surfaces, and every difference is one of them (the Z-plane fields on Convert ND2 and Convert CZI, the Z-planes list on Subset, the depth note on Concatenate, the Z bar on the Playground, and the *Measured on* line under each plot page's band). Locally on `12818f649`: the guard family with the removal, mask-plane and Z-card tests, 163 passed; the phone snapshot, 2 passed; the shard-6 slow-lane failures (`test_nanowell_page_app`'s group-by test, the scatter inspector tests) pass; `ruff` clean. The full fast lane was not run locally for this round; CI runs it.

## Fixes in this round

- **The tracking inspector could keep a withdrawn edit's area after Undo** (`1a40e5f6e`). This was the fast-lane failure `tests/test_tracking_editor_inspector.py::test_the_undo_link_beside_an_edit_to_a_cell_withdraws_that_cells_operations_and_no_others` (`'36' == '25'`), which also fails on `main`'s CI. It is an app bug a user can reach, not a test race. After Undo, the inspector's re-read of the frame and the re-measurement of the withdrawn edit race; when the read won, it stored the held frame's stale area under the current epoch and nothing ever told the inspector the re-measurement had landed. The inspector now waits while a re-measurement for its well is pending, the landing emits the editor's `inspectionChanged`, and the read's epoch includes the dataset's `rows_version`. Two new tests force the interleaving and fail without the fix.
- **The removal test's deleted-tree run** found two more things: the Z-card test that ticks *Track cells* skipped only when the section could not be imported, but a profile without Tracking keeps the file and builds the form without it, so it now skips when the profile leaves Tracking out or the file is gone; and `tests/test_track_launch_robustness.py` read the step's pid file before the step had written into it (1 failed, 3,347 passed inside that run), and now waits for the pid.

Locally on this round's head: the inspector, tracking page and Z-stack tracking files with the guard family, 163 passed; the K1 files with the guard family, 654 passed; `test_track_launch_robustness.py`, 23 passed; `ruff` clean. The deleted-tree removal test was run before the pid fix (only the pid race failed), not after it. The full fast lane was not run locally; CI runs it.

## What follows

The remaining V rows (V6 and V9 are in review), the K rows from K2 on (3-D tracking; K2 and K10 are in review), the N rows (nanowell volumes) and G2 are still open in `_Docs/Markdowns/Z_STACK_TRACKER.md`. Until they land, a whole-volume run with Cellpose, nanowell mode or tracking is refused with the reason.

Label: `minor`. It is a new workflow users must learn. `version.py` is untouched; the version-bump workflow sets it after merge.

https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm


---
_Generated by [Claude Code](https://claude.ai/code)_

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm
