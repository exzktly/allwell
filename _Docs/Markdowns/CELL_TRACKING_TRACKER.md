# Single-cell tracking on remote hosts — plan and tracker

This is a tracker in the sense of CLAUDE.md §6.1, for one body of work: linking
segmented cells across timepoints into tracks, with Trackastra, as an optional
step of a **remote** run. It is written to be handed to an assistant session
that has not seen the conversation that produced it, so it states the decisions,
the reasons for them, the code each part touches, and how each part is proved.

The pull request that closes the last row deletes this file and says so in its
body. Counts are derived from the rows at the end; no total is typed anywhere.

Read before starting: `CLAUDE.md` (all of it — §2 on test lanes, §6 on PR
cadence, §7.5–§7.8 on proving tests), `_Docs/Markdowns/ARCHITECTURE.md` §6.2
(`process_microscopy.py`), §6.6 (the remote conda environments), §9.6 (running
the pipeline) and §9.7 (incremental runs), and `README_WellViewer.md` §10
(running on a remote host). Line numbers below were read on the tree this plan
was written against (`origin/main` at `a3bf49a`); the tree moves, so re-find
each by its symbol before editing.

---

## 1. Why

All-Well quantifies every `(well, fov, timepoint)` independently. For live-cell
timecourses with frames at most 30 minutes apart, the user wants each cell
followed through time — so per-cell trajectories, divisions and lineages can be
analysed inside All-Well, with the plate's wells, conditions, gating and
statistics, rather than in a separate tool whose CSVs have to be merged back by
hand.

Writing a tracker is out of scope: Trackastra (transformer-based linking from
masks, with division handling) is used as a library. Building a track editor is
also out of scope: correcting tracks is the one thing that happens outside
All-Well, in Motile Tracker, reached by one button out and one button back
(§5.8). Everything else — running the tracker, reading tracks, plotting them,
looking at a track's cells — happens in the app.

## 2. Decisions already made with the user

Settled; do not reopen. If implementation shows one cannot be met, stop and
report rather than substituting something else.

1. **Remote only.** Tracking runs on a remote host, never in a local run. The
   local app's environment holds TensorFlow 2.13, which caps
   `typing-extensions` below 4.6, and every Trackastra from 0.4 needs
   `geff → pydantic>=2.11 → typing-extensions>=4.12.2` (measured, §3). The GUI
   bundle keeps excluding `trackastra` (`_Docs/_Installation/all_well.spec`,
   `_dead_ml_excludes`). Review only ever reads the finished tracks, with
   pandas, so a tracked dataset opens on any machine.
2. **Frames are at most 30 minutes apart** in the timecourses to be tracked, so
   linking is expected to work. The interval is still recorded (row C5),
   because speeds and durations need it and an ordinal timepoint token (`T01`)
   does not carry it.
3. **Both segmenters.** Plates segmented with StarDist as well as Cellpose must
   be trackable. A StarDist run's pipeline needs TensorFlow, which the
   `allwell-cellpose` env does not have, so tracking is **its own process**, run
   in the `allwell-cellpose` env whatever segmented the plate. The pipeline
   starts it for each well as the well finishes (§5.4); it is not a pass
   inside the pipeline process.
4. **Both linking modes are offered**: Trackastra's `greedy` (with divisions;
   the default) and `ilp` (more accurate, slower, needs a solver). `greedy_nodiv`
   may also be exposed, since it costs nothing extra.
5. **The first pull request carries the whole feature a user needs to read
   tracks**: the remote tracking step, `track_id` / `parent_track_id` available
   per cell, export to the standard exchange formats, **a Tracking page in
   Review** (§5.9), and **a track viewer** that shows a clicked track's own
   cells over time (§5.10). The user asked for the page and the viewer to be in
   the first PR, and for track correction to be the only thing done outside
   the app: a one-button round trip to an outside editor (§5.8), also in this
   PR.
6. **Tracks live in separate per-well files**, in `out/tracks/`, that Review
   joins when it loads the per-cell table (§5.3), not in new columns written
   into the per-cell CSV.
7. **Nanowell runs are left out of the first version.** The Analyze form's
   tracking section is unavailable for a nanowell run and says so.
8. **A field with a missing timepoint has its tracks split at the gap**; the
   field is still tracked on both sides, and the gap is marked in the file.
9. **No probe on the user's own plates is required before building.** The user
   knows what their images need to be for analysis. The probe was run on a
   public dataset instead (§3, row P0), and the two things only a real host can
   show are measured on the first real tracked run (row P1), without gating.
10. **Assumed field density.** The user does not have a measured figure and
    gave the working assumption: a standard sCMOS camera (2048 × 2048 px,
    6.5 µm pixels) at 10×, cells plated at 50,000 per cm². That field is about
    1.33 mm across, 0.0177 cm², so it holds about **890 cells at plating**,
    about 1,800 after one doubling and about 3,500 after two. Whole-field
    linking is already slow at 1,456 cells per frame and ran out of memory near
    3,300 (§3), so **spatial tiling is part of the first version**, not a
    follow-up.
11. **Track correction is a round trip to Motile Tracker, in this PR**
    (§5.8). The tracks file stores each cell's link (`prev_nucleus_id`), and
    every node sent out has an id that encodes its timepoint and `nucleus_id`,
    so what comes back names All-Well's own cells. Corrections to links and
    deletions are imported; a mask the editor changed is reported and not
    imported, because accepting it means re-measuring the cell (§8). The round
    trip was run before being planned, including against a real Motile Tracker
    window (§3).

## 3. What was measured before planning

Each of these was run, not read, unless it says otherwise. Re-run them when
picking the work up; versions on PyPI move.

- **Trackastra cannot join the `allwell` env.** `pip install --dry-run` with
  `torch==2.0.1`, `typing-extensions==4.5.0`, `numpy>=1.24,<1.25`,
  `pandas==2.2.3`: Trackastra 0.4.2 and 0.5.6 fail with `ResolutionImpossible`
  on the pydantic → typing-extensions chain. Only 0.3.2 resolves, and it hard-
  requires the training stack (lightning, kornia, wandb, tensorboard).
- **Trackastra resolves in the `allwell-cellpose` env**, dry-run against that
  env's pins (`requirements-remote-cellpose.txt`: numpy 1.24, torch 2.4.1,
  torchvision 0.19.1, cellpose 4.1.1, tifffile, imagecodecs, pandas 2.2.3):
  - **`trackastra[ilp]==0.5.3` with `motile==0.4.0`** is the pin the plan
    uses. It was installed for real, not dry-run, into a Python 3.10 env
    alongside every pin of `requirements-remote-cellpose.txt` (CPU Torch
    wheels): numpy stays 1.24.4, with geff 1.3.1, zarr 2.18.3, pydantic 2.14,
    ilpy 0.6.1, PySCIPOpt 6.3.0, numba 0.68.1 and **no gurobipy**. Both
    `greedy` and `ilp` then ran (below).
  - **`motile==1.0.0` resolves but does not work.** Trackastra 0.5.3's ILP code
    calls `motile.costs.NodeSelection`, which motile 1.0 renamed, and `ilp`
    fails with `AttributeError` at the first field. motile 0.4.0 and 0.3.0 both
    work. A dry run could not show this; only running the mode did.
  - 0.5.5 and 0.5.6 make `motile[gurobi]>=1.0` a hard requirement, which
    installs gurobipy. Its pip wheel carries a size-limited licence, so an ILP
    over a real field could fail or be silently restricted on a host with no
    Gurobi licence. 0.5.3 is the newest release where ILP is an optional extra
    (`motile>=0.3; extra == "ilp"`) and the solver is SCIP alone.
  - `motile` must be pinned, not left to the extra's `>=0.3`: unpinned, pip
    takes 1.0.1, which requires numpy>=2.0 and would move numpy under conda's
    scipy and scikit-image — the failure `requirements-remote-cellpose.txt`'s
    header already describes for opencv — besides breaking `ilp` as above.
  - Caveat: the install started from an empty env, so pip chose scipy 1.15.3
    and scikit-image 0.25.2 itself; on a host those come from conda. Row A1
    repeats the install on top of a real `allwell-cellpose` env. The Trackastra
    stack adds roughly 300 MB to the env, most of it llvmlite (172 MB),
    Trackastra (49 MB) and PySCIPOpt (33 MB).
- **Trackastra's API (confirmed by running 0.5.3):** `Trackastra.from_pretrained(name, device=...,
  download_dir=...)` with `name` in `{"general_2d", "ctc"}`; weights are
  downloaded from `github.com/weigertlab/trackastra-models` (release `v0.3.0`)
  into `platformdirs.user_data_dir("trackastra")/models` unless `download_dir`
  is given, and the download is skipped when the model's folder already exists.
  `model.track(imgs, masks, mode="greedy"|"greedy_nodiv"|"ilp")` takes
  `(T, Y, X)` numpy or dask arrays and returns
  `(networkx.DiGraph, relabelled_masks)`; graph nodes carry `time` and the
  original `label` (plus `coords` and `weight`), and every node's label
  was found in its frame's mask. `trackastra.tracking.utils` has
  `graph_to_ctc`, `ctc_tracklets` and `write_to_geff`. There is no per-frame
  object limit in the inference path, so a dense field's cost is unbounded
  rather than refused (measured below).
- **The probe (row P0).** Run in this repository's cloud container: 4 CPUs,
  15 GB, no GPU, Trackastra 0.5.3 with the `general_2d` weights. Data: the Cell
  Tracking Challenge's `Fluo-N2DL-HeLa` training set — HeLa nuclei, 92 frames
  30 minutes apart, 1100 × 700 px, two sequences. The challenge's silver-truth
  segmentation stood in for All-Well's `_labels` images, and predicted links
  were scored against the gold-truth tracks (a ground-truth link counts when
  both its cells have a mask and the predicted graph joins those two masks).

  | Sequence | Cells per frame | Mode | Link recall | Link precision | Division-link recall | Time | Peak memory |
  |---|---|---|---|---|---|---|---|
  | 01 | 43–136 | greedy | 99.88% | 99.79% | 100% (188) | 10.6 s | 1.6 GB |
  | 01 | 43–136 | ilp | 99.92% | 99.77% | 100% (188) | 12.5 s | 1.9 GB |
  | 02 | 124–364 | greedy | 99.74% | 99.72% | 97.4% (420) | 33.6 s | 1.8 GB |
  | 02 | 124–364 | ilp | 99.82% | 99.69% | 97.6% (420) | 44.2 s | 2.5 GB |

  What this does and does not show:
  - **Both modes work, and `ilp` under SCIP is not slow** at this size: about a
    third longer than `greedy`, for a gain in recall of under 0.1 point. `ilp`
    ships.
  - **The link quality is an upper bound, not a forecast.** Trackastra's
    published models were trained on Cell Tracking Challenge data, which
    includes this set, and the masks were the challenge's curated segmentation,
    cleaner than a StarDist or Cellpose run produces.
  - **Cost grows much faster than cell count.** Sequence 02 tiled 2 × 2 into
    one field (496–1,456 cells per frame, 2200 × 1400 px) took 515.6 s and
    6.8 GB with `greedy`: four times the cells for fifteen times the time and
    3.7 times the memory. Tiled 3 × 3 (about 3,300 cells per frame) the process
    was killed for lack of memory in the 15 GB container while a second script
    of about 1–2 GB ran beside it; it was not re-run alone, so the exact
    requirement is not known, only that it is above roughly 13 GB on the CPU.
    A field of a few thousand nuclei is therefore tiled (§5.2, row B5), and GPU
    time and memory per tile are unmeasured (row P1).
  - **Tiled linking matches whole-field linking.** Sequence 02 was linked as
    overlapping tiles and the tiles' graphs stitched by one rule — a link is
    taken from the tile whose core (the tile without its overlap margin)
    contains the centroid of the link's earlier cell — then scored against the
    same ground truth (whole field: 99.74% link recall, 97.4% division-link):

    | Tiles | Overlap | Link recall | Link precision | Division-link recall | Cells with two parents after stitching | Time |
    |---|---|---|---|---|---|---|
    | 2 × 2 | 0 px | 99.60% | 99.69% | 96.4% | 3 | 34.7 s |
    | 2 × 2 | 32 px | 99.62% | 99.71% | 97.1% | 1 | 36.8 s |
    | 2 × 2 | 64 px | 99.69% | 99.72% | 97.1% | 0 | 41.9 s |
    | 3 × 3 | 64 px | 99.62% | 99.72% | 97.4% | 0 | 57.0 s |

    An overlap of 64 px, about three nucleus diameters there, loses 0.05 to
    0.12 points of recall and leaves no cell with two parents; no overlap
    loses more and leaves conflicts. Tiling this small field buys no time
    (its tiles hold only 30 to 90 cells each); the saving is at density, where
    four tiles of 364 cells cost about 4 × 34 s against 516 s for the same
    1,456 cells linked whole.
  - **Whole-field drift matters, and correcting it works when estimated from
    the masks.** Shifting each frame of sequence 01 by an independent random
    offset of up to ±30 px (a nucleus there is about 20–25 px across) cut
    `greedy` link recall from 99.9% to 81.8% and division-link recall to 69.5%;
    ±10 px cost almost nothing (99.6%). Estimating the shift by phase
    correlation on the **raw image** failed on most frames — the camera's
    offset (about 33,000 counts) makes the zero-filled border dominate — and
    left recall at 96.6%. Estimating it on the **binary masks**
    (`labels > 0`) recovered every one of 91 frames to within 2 px at both
    ±10 and ±30 px; a background-subtracted image did nearly as well (one
    frame at 3 px). Drift correction takes about 5 s for 92 frames.
- **Trackastra leaves cells it links to nothing out of its graph.** On 20
  frames of sequence 01 the masks hold 1,069 cells and the `greedy` graph
  1,066 nodes; the three missing are cells with no link in either direction.
  All-Well has to add their rows from the masks itself (row B7), or "linked to
  nothing" and "never seen by the tracker" become the same absence.
- **The edit round trip, prototyped end to end without a GUI.** Motile Tracker
  (a napari application for viewing and correcting tracks and masks; PyPI
  `motile-tracker` 5.0.1) keeps its data in the `funtracks` library, which has
  the import, the export and every edit as a Python API. The prototype:
  1. *Send*, in the Trackastra env (Python 3.10, numpy 1.24, geff 1.3.1,
     zarr 2): tracked 20 frames, wrote a GEFF whose node ids are
     `timepoint index × 100000 + nucleus_id` with `nucleus_id`, `fov` and
     `timepoint` also set as node attributes, and the label stack as a TIFF.
  2. *Edit*, in a separate env (Python 3.11, numpy 2.4, funtracks 2.2.1,
     geff 1.4, zarr 3): `import_from_geff` with the label stack, then five
     edits through Motile Tracker's own actions — `UserDeleteEdge` (cut),
     `UserAddEdge` (join), `UserDeleteNode` (delete a cell),
     `UserUpdateSegmentation` (erase half of one cell's mask), `UserAddNode`
     (a new cell) — then `export_to_geff(seg_relabel=None)`.
  3. *Receive*, back in the first env: read the returned GEFF and compared it
     with what was sent.

  What it showed:
  - **The old stack reads what the new stack writes**, and the reverse:
    `export_to_geff` defaults to zarr format 2.
  - **Node ids survive; custom attributes do not.** The import kept only the
    attributes it has a slot for (`t`, position, `seg_id`); `fov` and
    `timepoint` were gone from the returned file. Identity therefore travels
    in the node id, and attributes are a convenience nothing may depend on.
  - **Link edits come back exactly.** The diff of sent against returned links
    gave the cut `(8, 1) → (9, 1)` and the join `(8, 363) → (9, 1)` as made.
  - **Deleting a cell also bridges the gap it leaves.** The returned file had
    the deletion of `(12, 1)` and a new link `(11, 1) → (13, 1)` that skips a
    frame, added by the editor. A link that skips a timepoint is therefore a
    thing the edits format must be able to hold.
  - **A mask change is detectable per cell, exactly.** The returned file
    carries every cell's mask and bounding box as node properties; comparing
    each with the sent label image flagged one cell and no other:
    `(15, 1)`, 847 px before, 441 after.
  - **A cell the editor added is recognisable**: its node id (`1900376`,
    issued by the editor) decodes to a `nucleus_id` the sent masks do not hold.
  - **Then run against a real Motile Tracker window.** `motile-tracker`
    5.0.1 was installed into the editor env and a launcher script was run on
    a virtual display (`xvfb-run`, software OpenGL; Qt's offscreen platform
    has no OpenGL and napari fails on it). The script opened the window in
    editing mode (`StartupWidget(viewer, mode="editing")`), loaded the
    20-frame bundle (`import_from_geff`, then
    `TracksViewer.get_instance(viewer).tracks_list.add_tracks`), which
    appeared as four layers (the nuclear image, and Motile Tracker's own
    track graph, points and labels layers), and docked a **Send back to
    All-Well** button. One link was cut through `UserDeleteEdge` and the
    button was clicked: the export held 1,066 nodes and 1,019 links against
    1,020 sent. A screenshot of that window is
    `_Docs/design/tracking/renders/motile_tracker_launcher_check.png`. One
    thing learnt: the graph the window holds is not a `networkx` graph
    (`node_ids()` and `edge_ids()`, not `number_of_nodes()`).
  - **Still not verified:** building the GEFF from a CSV *inside* the
    launcher and turning the export back into a CSV there (each half was run,
    in separate scripts, but not in the launcher); a person editing by hand in
    the window; Windows and macOS; and whether TrackMate and Mastodon
    round-trip the same way, which nothing here tested.
- **Where a "use these masks" pipeline mode would go.**
  `process_microscopy.process_image_group` runs load → correct → segment →
  write → measure, and the labels come from exactly one call,
  `_segment_image_group`; `_quantify_image_group` then measures whatever
  labels it is handed. Corrections depend on models built once per run
  (`flatfield_models`, `background_models`), so a cell cannot be re-measured
  correctly by a helper outside the pipeline: it has to be the pipeline, with
  the run's own settings, with the segmentation call replaced. That path
  imports neither TensorFlow nor Torch.
- **What the pipeline leaves to track from.** Every processed `(fov, timepoint)`
  writes `<input stem>_labels.tif` (`pipeline/output_images.py`, the
  `suffix="_labels"` write, unconditional) into `<well>_out.zip`. The per-cell
  CSV has one row per label value in that image
  (`process_microscopy.py`: `nuc_ids = np.unique(labels)`, zero dropped, and
  `"nucleus_id": int(nid)`), so every mask has a row and every row a mask. The
  merge key for per-cell rows is `(well, fov, timepoint, nucleus_id)`
  (`pipeline/io.py::_MERGE_KEY_FIELDS`).
- **The background-corrected nuclear image is not always saved.** The
  `_tophat` writes in `pipeline/output_images.py` sit under
  `if save_tophat_images:`. So the intensity image Trackastra reads for its
  features cannot be taken from `<well>_out.zip` in general; the raw nuclear
  channel in the staged input archive is the only image every run has.
- **How a Cellpose run picks its env.**
  `services/remote_conda.py::cellpose_env_selector` returns a `prefer` selector
  (`allwell-cellpose`, else `allwell`), resolved on the remote by
  `_conda_env_guard`, whose run-time readiness probe imports `PIPELINE_IMPORTS`
  plus `CELLPOSE_IMPORTS`. Separately, the bootstrap decides whether to
  pip-install from `services/remote_bootstrap.py::CELLPOSE_REQUIRED_IMPORTS`,
  which a test holds against the requirements file. Cellpose's own weights are
  fetched on first use and that fails on an offline node (`pipeline/cellpose.py`,
  the comment at the model load); nothing pre-fetches them.

### Prototype of the Tracking page's calculations

Run on the probe's sequence 02 (92 frames, 124 cells growing to 363), linked
with `greedy`, to check that the per-track table of §5.9 can be derived from
the links alone and what it costs. The prototype is a scratch script, not
repository code; the numbers are from the 4-core container.

| What | Result |
|---|---|
| Cells, tracks, lineages, deepest generation | 25,378 cells; 725 tracks; 259 lineages; generation 4 |
| Fates | 363 `present_at_end`, 233 `divided` (each with exactly two daughters), 60 `left_field`, 69 `lost` |
| Whole cell cycles (born and divided inside the movie) | 119, median 34 frames, quartiles 29.5 and 42 |
| Tracks one frame long | 34 of 725 |
| Deriving the track columns and the per-track table | 0.12 s for this field; 0.9 s for 406,048 cells (16 copies), about one well of nine dense fields over 48 timepoints |
| Mean squared displacement, 20 lags, written as a per-track Python loop | 1.6 s for one field: to be vectorised (row H2) |
| Reading a 48-frame track's crops: one channel plus the mask, zipped 2048 × 2048 frames | 1.3 s in all, 27 ms a frame (synthetic frames, local disk) |

What this changed in the plan: deriving a per-track table in Review for a
whole plate would be about a second a well, so the tracking step writes it
(§5.9) and Review only reads it; one track in twenty is a single frame, so
every view states how many tracks its minimum-length filter removed; and the
69 `lost` tracks are why `fate` has that value and the page does not call it
death. Not shown by the prototype: none of this ran inside the app, and the
crop timing used synthetic frames on a local disk, not a real dataset on a
network share.

## 4. Order of work, and the one pull request

**Row P0, the probe, is done** (§3). It settled the pin, that `ilp` ships,
that drift correction is needed and how to estimate it, and that dense fields
need a design answer. Two things it could not show are left to **row P1**, on
the first real tracked run on a host: GPU time and memory at the user's own
cell densities, and link quality on masks All-Well itself produced. P1 does not
gate the build (decision 9); it is done once the module and self-test exist and
before the form is wired, so that a surprise there changes the step and not the
whole feature.

The work lands as **one pull request**, labelled `minor`, pushed to
the branch as it goes and opened at the end (CLAUDE.md §6). CI is billed per
push to an open PR, so the phases below are groups of commits, not PRs.

Order, each phase usable by the next and none waiting on a host:

1. `pipeline/track_tables.py`: the tables, the files, the key, node ids
   (C7, C9, H1–H3, C8, C1, C10, C2, F2). Pure logic, fast lane. Everything
   after reads what this writes.
2. The synthetic tracked dataset (J13), then Review's join and time
   (C3–C5, H4), the Tracking page (J) and the viewer (K), built to the design
   of row U1. These need no Trackastra and no host.
3. Corrections (L): edits, bundle, launcher, the return.
4. The step around the linker (B), the environment (A2–A6), the per-well
   call and the remote run (D), the form (E), export (F1), the Datasets
   tools (C6).
5. A1 and P1 on a real host, then the documents (G1, G2) and the closing
   reconciliation (G3).

§9 gives each row's files, signatures, tests and the edit that must break it.

## 5. Design

### 5.1 Environment

- Add to `requirements-remote-cellpose.txt`: `trackastra[ilp]==0.5.3` and
  `motile==0.4.0`, each with its reason beside it (§3), as the file's other
  pins have.
- Two rosters must not be confused. `CELLPOSE_REQUIRED_IMPORTS` (what the
  bootstrap installs and probes) gains `trackastra` and `motile`, so the next
  bootstrap of a host installs them. `CELLPOSE_IMPORTS` in
  `services/remote_conda.py` (what a **Cellpose run** needs at launch) does
  not: adding Trackastra there would make a host that has not been
  re-bootstrapped stop running Cellpose in its bfloat16 env, a regression for
  every Cellpose user who never tracks. The tracking step has its own probe.
- **The tracking step has no fallback env.** Unlike Cellpose's `prefer`
  selector, `allwell` cannot run it at all, so a host whose `allwell-cellpose`
  is missing or not ready fails the tracking step with the guard's own message
  (bootstrap the host) — and the measurements the pipeline already wrote are
  kept and fetched, with the well marked *not tracked*, not failed.
- **Weights are pre-fetched by the bootstrap**, on the login node, into a fixed
  folder (`~/.allwell-models/trackastra/`), and the step passes that folder as
  `download_dir`. Compute nodes are often offline; a tracking step that tries to
  download there fails after the whole plate has been segmented. The step
  checks the folder itself and refuses to call into a download, so an offline
  node says *weights missing, run Bootstrap* rather than hanging on a socket.
- **Readiness is a self-test, not an import.** `python -m pipeline.tracking
  --self_test` builds two synthetic frames of a few moved discs, links them on
  the CPU and checks the exact pairing; it takes seconds. The bootstrap runs it
  after the install and the tracking probe reports its result. This repository
  has already been bitten by a package that imported and did not work
  (`imagecodecs` after numpy moved); Trackastra sits on a deeper stack (Torch,
  numba, zarr, pydantic, SCIP), and no CI lane can ever run it, so the host is
  the only place the installed stack is exercised before a real plate. The
  self-test runs **both** `greedy` and `ilp`: the probe's one real failure was
  a solver package that installed, imported, and broke only when `ilp` ran.

### 5.2 The tracking module

`pipeline/tracking.py`, Qt-free, importable without Torch (Trackastra is
imported inside the function that links), added to the remote upload manifest
(`services/remote_manifest.py`) and covered by
`test_pipeline_is_self_sufficient`. Run as
`python -m pipeline.tracking --in_zip … --out_zip … --tracks_dir … --well …
--mode … --model …`, once per well (§5.4; the full command is row B8). It
takes paths, not a run object, so the same command can later track a dataset
that was analysed earlier (§8).

Per well, per field of view:

1. **Read the stack.** List the field's `_labels` members in `<well>_out.zip`,
   order timepoints with `util.timepoint.sort_key`, and stack them as
   `(T, Y, X)`. Read the raw nuclear channel for the same groups from the
   staged input archive (§3: the corrected image is not always saved). For a
   movie of 92 frames at 1100 × 700 the whole stack and the linker fit in
   under 2 GB, so the stack is read whole; a field is refused, with its size in
   the message, only where the arrays alone would not fit the node's memory.
2. **Check for gaps** against the timepoints the plate holds
   (`pipeline_info.json`'s `available_timepoints`). A field with a missing
   timepoint is **not linked across the gap**: its tracks are split there
   (decision 8), each side linked on its own, and the record (§5.3) lists the gap
   per field. A track must never silently jump a missing frame.
3. **Correct whole-field drift.** A plate imager returns to each field with a
   small positioning error at every timepoint, which moves every cell together
   and is indistinguishable, to a linker, from motion. Estimate one integer
   translation per frame by phase correlation
   (`skimage.registration.phase_cross_correlation`) of each frame's **binary
   mask** (`labels > 0`) against the corrected previous frame — not of the raw
   image, which the probe showed fails on a camera offset (§3). Apply it to
   image and labels by shifting, never by interpolating (label values must
   survive), and record the shift per frame in the record. On by default; it
   can be turned off.
4. **Tile a dense field.** Linking cost grows far faster than the cell count
   (§3: four times the cells, fifteen times the time), nothing in Trackastra
   refuses a field it cannot finish, and the assumed field (decision 10) holds
   890 to 3,500 cells. So a field whose busiest frame holds more cells than a
   threshold is cut into a grid of tiles, each tile widened by an overlap
   margin and linked on its own, and the tiles' graphs are stitched by the
   rule the probe scored: a link is kept from the tile whose core contains the
   centroid of the link's earlier cell. Nodes are `(timepoint, nucleus_id)`
   in every tile, so stitching is a union of links, with no relabelling. A
   cell left with two parents after stitching keeps the link with the higher
   weight, and the count of such cells is recorded per field.
   - The grid is chosen so that no tile's busiest frame exceeds the threshold.
     The starting threshold is **400 cells per frame per tile**, the densest
     case the probe scored whole (364); P1 may raise it on a GPU.
   - The overlap is the larger of 64 px and three times the field's median
     nucleus diameter, measured from the masks, because the margin has to
     exceed how far a cell moves between frames, in pixels, at whatever
     magnification the plate was imaged.
   - Drift correction (step 3) runs on the whole field before tiling, so a
     tile's margin only has to cover cell motion, not stage error.
   - The record holds the grid and overlap used, per field. A field is
     never attempted whole above the threshold and never silently skipped.
5. **Link** with `model.track(...)`, the model loaded once per well (0.1 s
   with the weights on disk, §3).
6. **Map back.** Each graph node `(time, label)` becomes
   `(fov, timepoint, nucleus_id)`. Every cell in the field gets a row,
   including a cell linked to nothing (a track of length one), so "not linked"
   and "not tracked" stay distinguishable. Those rows come from the **masks**,
   not from the graph: Trackastra leaves an unlinked cell out of its graph
   altogether (§3).

Tracks do not cross fields of view: a cell that leaves one field and enters
its neighbour ends one track and starts another. The manual says so.

### 5.3 The files

Everything tracking writes for a well lives in one folder, `out/tracks/`,
beside the per-cell CSV, the way a nanowell run keeps its tables in
`out/nanowells/`. The names do not end in `_<WELL>.csv.gz`, so nothing that
lists a dataset's measurement files (`util.csv_gz.glob_csvs`, the remote
fetcher's `remote_csv_globs`, `datasets.core.dataset_paths.out_csvs`) can take
one for a well's measurements.

`_Docs/design/tracking/data_structure.png` (source beside it, `.html`) draws
this layout next to a standard dataset's and a nanowell run's.

| File | Written by | Holds |
|---|---|---|
| `out/tracks/<WELL>_links.csv.gz` | the tracking step | One row per cell, keyed `(fov, timepoint, nucleus_id)`: the link and the track columns below |
| `out/tracks/<WELL>_tracks.csv.gz` | the tracking step | One row per track (§5.9) |
| `out/tracks/<WELL>_record.json` | the tracking step | What made the tracks, per-field status and digests, and what every column means (below) |
| `out/tracks/<WELL>_exchange.zip` | the tracking step | The exchange formats for other tools (§5.7) |
| `out/tracks/<WELL>_edits.json` | Review, when corrections come back (§5.8) | The corrections. The tracking step never reads or writes it |
| `pipeline_info.json`, block `tracking` | the pipeline | For the plate: format version, mode, model, drift setting, frame interval. Lets a reader tell a tracked dataset from an untracked one without listing a folder, as the `nanowell` block does |

Why separate files rather than new columns in the per-cell CSV: re-tracking
or a correction rewrites every `track_id` in a field, and doing that in the
measurements file would mean rewriting measurements to change linking. The
measurements stay untouched, the tracks can be replaced on their own, and a
dataset with no `out/tracks/` is plainly untracked. The user chose this
(decision 6). A nanowell run does the opposite for its `nw_q`, `nw_r`
columns, and is right to: a cell's nanowell is fixed when it is measured.

The files follow conventions the dataset already has, so nothing here is a
new idea to learn: compressed CSV as the per-cell table is (`util/csv_gz`);
`format_version` as `util/acquisition_record.py` names it; JSON written with
`util/json_write.write_json_atomic`; staleness by a digest of
`CRC-32:size` read from the zip directory, as
`pipeline/nanowell_identity.py::inputs_digest` does; no `well` column, the
file name carries the well, so Merge plates can rename a well without
rewriting rows. `out/tracks/<WELL>_*` is **the current result** for the
well; keeping several results side by side is not supported and would be a
subfolder per result if it ever were.

Columns of `<WELL>_links.csv.gz`:

| Column | Stored or derived | Meaning |
|---|---|---|
| `fov`, `timepoint`, `nucleus_id` | key | The cell, exactly as the per-cell CSV names it (strings for `fov` and `timepoint`, integer `nucleus_id`) |
| `prev_timepoint`, `prev_nucleus_id` | **stored** | **The link**: the cell this one came from, in the same field. Both empty where a track starts. `nucleus_id` is only unique within one frame, so the timepoint is part of the link; it is normally the previous timepoint and may be earlier after a correction. Two cells sharing one link are the daughters of a division |
| `corrected_row_px`, `corrected_col_px` | **stored** | The cell's centroid with the field's drift shift applied; what motility is computed from (§5.9) |
| `track_id` | derived | The cell's track. **Unique within the well**, numbered across its fields, so `(well, track_id)` identifies a track |
| `parent_track_id` | derived | The track this one divided from; empty for a track with no parent |
| `root_track_id` | derived | The first ancestor's track: one value per lineage |
| `generation` | derived | Divisions between the root and this track |
| `track_n_cells` | derived | How many cells (timepoints with a cell) the track has |
| `spans_movie` | derived | Whether the track runs from the field's first timepoint to its last |
| `step_px` | derived | Distance from the track's previous cell, on the corrected positions; empty on a track's first cell |

Empty means missing: `<NA>` for ids, NaN for numbers, never 0. Every derived
column comes from the stored ones through one function,
`pipeline.track_tables.derive_track_columns` (row C7). The step uses it to
write the file and Review uses it to re-derive after corrections, so the two
cannot drift apart. A track has one parent: merges are not representable,
and the plan does not pretend otherwise.

**One timepoint index.** Wherever a frame number is needed (spans, lags,
exported `t`, node ids) it is the timepoint's position in **the well's**
ordered list of timepoints, the union over its fields. A field missing a
timepoint keeps the hole, so a span or a lag means the same thing in every
field, nothing downstream silently closes a gap, and a timepoint added later
does not renumber the ones before it.

`<WELL>_record.json` is written so the folder explains itself:

- `format_version`, `well`, and `timepoints` (the well's ordered list).
- `provenance`: mode, model, hash of the weights file, Trackastra version,
  drift correction on or off, frame interval in minutes.
- `parameters`: `edge_margin_px`, `tile_max_cells`, `node_id_base`, and the
  sign convention of the drift shifts, the numbers that decide `fate`,
  tiling and exported ids.
- `columns`: for each column of the two tables, whether it is stored or
  derived, its unit, and one sentence.
- `fields`: per field, `status` (`tracked`, `split_at_gap`, `tiled`,
  `skipped` with the reason, `failed` with the error), its `timepoints`,
  `gaps`, the drift shift per frame, the tiling grid and overlap, the counts
  of two-parent conflicts and of unlinked cells, and **`labels_digest`**.

**The key.** A field's `labels_digest` is a short hash of, for each of its
`_labels` members in timepoint order, `timepoint:CRC-32:size`, read from the
zip directory with nothing decompressed. The member's *name* is left out on
purpose: Merge plates renames every member when it moves a well, and the
pixels are what the tracks describe. The digest, with the provenance,
answers three questions (`pipeline.track_tables.field_is_current`):

- *Is this field up to date?* On a resumed run, the step skips it.
- *Are these tracks stale?* Review recomputes each field's digest from the
  archive it has. A field that does not match is not joined, and Review says
  why (CLAUDE.md §7.7 #3). Staleness is per field, so one re-segmented field
  does not hide a well's other tracks. The digest covers the ordered list:
  a Subset that removes timepoints changes it even though every remaining
  image is untouched.
- *What made these tracks?* Provenance for a methods section.

When the archive is not on this machine the tracks cannot be checked. They
are joined and marked **unverified**, which the page shows; absence of
evidence is not staleness.

### 5.4 Wiring into a remote run

**A well is tracked before it is announced done.** The remote fetcher
downloads a well the moment the pipeline prints `Well <id> — done.`
(`services/remote_fetch.py::Fetcher.observe`), while the batch is still
running, and in a batched run it then deletes that well's input archive,
output archive and CSV from the host (`_delete_well_files_on_remote`). A step
placed after the pipeline would find most of its wells already gone. So the
pipeline itself calls tracking for each well, in `process_well_zip_task`, after
the CSV and `<WELL>_out.zip` are written and **before** `record_well_settings`,
`seal_well_complete` and the done line. Everything that already keys on that
line and that seal (fetch, delete, resume, adoption of finished wells) then
sees a well whose tracks are already on disk, and needs no new ordering rule.

**It runs in another process, in another environment.** A StarDist run's
pipeline is in the `allwell` env, which cannot hold Trackastra (decision 3).
The pipeline therefore starts `python -m pipeline.tracking` as a subprocess
with the `allwell-cellpose` env's interpreter, whatever env the pipeline
itself is in. `pipeline/tracking_launch.py` does this: it is Qt-free, imports
nothing heavy, and never raises into the pipeline.

- The interpreter's path reaches the pipeline as `--track_python`. The launch
  guard in `services/remote_conda.py` resolves it on the host: the
  `allwell-cellpose` env's `bin/python` when that env passes the tracking
  readiness check (row A3), otherwise empty.
- With an empty or missing interpreter the well is still measured, sealed and
  fetched; its record says `skipped: the tracking environment is not ready on
  this host (run Bootstrap)`. There is no fallback env.
- One well is tracked at a time. The pipeline's workers finish wells
  concurrently, and two linkers on one GPU is how a run dies of memory, so the
  launcher holds a file lock in the output folder for the length of the
  subprocess.
- The model loads once per well. With the weights already on disk that took
  0.1 s in the probe (§3); the cost of a process per well is Torch's import, a
  few seconds, against minutes of segmentation.

**Stop, suspend, resume.** Each of the well's files is written to a temporary
name and renamed, the record last, so a stopped run leaves a well either with
whole tracking files or with none. A well stopped mid-tracking was never
sealed, so the resumed run processes it again. On a resume where the files
are still on the host, a field whose key matches is skipped.

**Progress.** The subprocess prints `Well <id>: tracking field <i> of <n>`,
which the launcher passes through to the pipeline's log.
`services/pipeline_runner.py::ProgressTracker.parse` turns it into a
`tracking` stage, and the run dashboard's per-well rail shows *Tracking*
between *Process* and *Threshold* (`widgets/run_dashboard.py`). Without it a
well would sit at "processing" for minutes after its last image.

**Failure.** A tracking failure is the well's record saying `failed` with the
error, a WARNING line in the run log naming the well, and nothing else: the
well is still sealed and fetched, the run's exit code does not change, and the
well is complete in the run report, because its measurements are whole.

**Fetch and delete.** `Fetcher._fetch_one` also pulls the well's four step
files from `out/tracks/`, the way `fetch_nanowell_tables` pulls a nanowell
well's tables, and the batched run's delete list gains them.

**Incremental runs.** When an incremental run processes a well again (new
timepoints), the well is tracked again as part of finishing, and its key has
changed, so it is re-tracked whole. A well the run does not process is not
touched.

**A well that was already analysed is not tracked by ticking the box.** The
tracking options are deliberately not part of the settings digest
(`util.settings_digest.KEYED_ON`): if they were, turning tracking on would
re-segment the whole plate. The cost is that a finished well is skipped by the
run and so never reaches the tracking call. The form says how many wells that
is before the run starts, and that **Force** re-runs them (row E2). Tracking
an existing dataset without re-running it is later work (§8).

**The launch command is near its length limit** (`MAX_COMMAND_LINE` is 8,000
and the longest measured launch was 8,268 before it was shortened), so
tracking adds at most five short flags, and
`tests/test_the_launch_command_survives_the_command_line.py` gains a case with
all of them set.

### 5.5 Review, the cache, and the Datasets tools

- **The join is a cache projector.** Review's parquet cache stores the raw
  parse of the per-cell CSV, taken before any projector runs, and every well's
  frame, lazily or bulk loaded, passes through the projector registry
  (`review/data/cache_projectors.py`, registered in
  `review/features/registry.py::_register_cache_projectors`). The tracks are
  joined there, by a projector in `review/data/track_join.py`, so both load
  paths get them and **the parquet cache needs no new key**: it never holds a
  track column.
- **The projector only merges.** Projectors also run on every narrow read,
  on frames nothing caches (`review/data/narrow_rows.py`), so reading and
  deriving inside one would repeat for every plate-wide aggregate. The work
  is done once per well by `review/data/track_store.py::load_well_tracks`,
  which reads the files, checks the digests, applies corrections, derives
  the columns and the per-track table, and keeps the result in a memo keyed
  on the size and modification time of the files it read. The projector, the
  Tracking page and the viewer all read that one object, so the page's
  per-track table is the corrected one wherever corrections exist.
- The projector declares the columns it reads (`columns=`), because an
  undeclared projector makes every narrow read fall back to the whole frame
  (`tests/test_narrow_rows.py`).
- **Stale tracks are not joined.** The projector compares the record's key
  with the archive on disk first. On a mismatch it adds no column and records,
  per well, why; the Tracking page and the load status line show it.
- **Corrections are applied in the same place** (§5.8): tracker links plus the
  edits give the final links, and the track columns are derived from them.
- **Time.** The per-cell CSV already carries `timepoint_hours`, parsed from
  the timepoint token. The frame interval is taken from it when every
  timepoint parses, else from the acquisition record's `started_at`
  (`util/acquisition_record.py`), else from the value typed on the Analyze
  form, which the record stores. Uneven spacing is reported.
- **Datasets tools.** None of them carries a file it does not know, so today
  each would silently drop `out/tracks/`. Row C6: Merge plates carries a
  well's tracking files, corrections included, under its new well name; Subset carries them only when the
  subset keeps every field and timepoint of the well, and otherwise drops them
  and says so in its log; Concatenate drops them and says so, because joining
  two movies makes a new movie nobody tracked; Validate & Repair reports each
  well's tracking state and treats neither absence nor staleness as damage.

### 5.6 Analyze form

A **Track cells** section: on/off, mode (`greedy` default, `greedy_nodiv`,
`ilp`), model (`general_2d` default, `ctc`), drift correction
(on), and the frame interval in minutes, prefilled from the timepoint tokens
when they parse as hours. When the tokens show uneven spacing the form says so:
Trackastra links by frame index, so a movie with one long gap links worse
across it. The section is enabled only when the run's target is a remote host;
on a local target it is disabled and says why, and a local run spec that
somehow carries it is refused by the spec, not ignored. For a nanowell run the
section is unavailable and says that nanowell runs are not tracked
(decision 7).

### 5.7 Export

GEFF and the Cell Tracking Challenge track table (`man_track.txt` per field),
written as `out/tracks/<WELL>_exchange.zip` on the remote and fetched with the
well's other tracking files. Exporting
relabelled CTC mask stacks is left out of the first version: they duplicate the
`_labels` images and are large.

**Every GEFF node's id encodes its cell**: `timepoint index × 1,000,000 +
nucleus_id`, with the export refusing a field whose largest `nucleus_id` does
not fit. A graph corrected in another tool then maps back to All-Well's cells
exactly, with no matching by position. `nucleus_id`, field and timepoint token
are also written as node attributes for a person reading the file, but nothing
depends on them: the prototype showed an editor's import dropping every
attribute it has no slot for, while keeping the ids (§3).

Trackastra's own `write_to_geff` (read in the 0.5.3 install) is not used as it
stands: it writes a zarr **directory**, copies the whole mask stack into it,
and takes the relabelled masks. The export calls `geff.write` on the graph
directly, with the attributes above and without a mask copy, and packs the
result as one archive per well so the fetch moves a file, not a directory
tree.

### 5.8 Correcting tracks: one button out, one button back

Track correction is the one part of this feature that does not happen inside
All-Well. It happens in Motile Tracker, a napari application built for editing
tracks, and All-Well's side is a button that sends a field there and takes the
corrections back. All-Well has no editing tools of its own.

**The edits file.**

- **The tracker's files are never edited.** Corrections live in
  `out/tracks/<WELL>_edits.json`: a `format_version` and an ordered list of
  operations. Reading and writing it is `review/persistence/track_edits.py`,
  as every file Review writes into a dataset has its module there; applying
  it is pure and lives in `review/domain/track_edits.py`.
- **Three operations, each addressing cells, not tracks**, as
  `(fov, timepoint, nucleus_id)`: `cut` (remove the link into a cell), `link`
  (make one cell the predecessor of another; the two may be more than one
  timepoint apart, which the prototype showed an editor producing), and
  `delete` (take a cell out of tracking). A division is two `link`s to one
  parent. `track_id` is never stored: it is derived and changes whenever a
  link does. The same addressing is where a later per-track note or label
  would go (an `annotate` operation on a cell of the track); none is built
  now, and a reader ignores an operation it does not know and counts it.
- **Each operation carries the checksum of the frames its cells are in**
  (the `CRC-32:size` of those `_labels` images). It is applied only while
  those frames are unchanged. So adding timepoints to a movie keeps every
  correction, and re-segmenting one frame drops only the corrections that
  touch it.
- **Review applies them on load**, in `load_well_tracks` (§5.5): tracker
  links plus operations give the final links, the columns are derived by
  `derive_track_columns`, a `track_edited` column marks every track an
  operation touched, and the per-track table is recomputed from the final
  links (0.9 s for a dense well, §3).
- **Re-tracking keeps the edits.** An operation that no longer applies to the
  new links, or whose frames changed, is left out and counted; Review reports
  "*n* of *m* corrections no longer apply".

**Out.** *Correct tracks…* on the Tracking page sends **one field of one
well**, the focused track's field. It writes a bundle folder under
`out/.aw_roundtrip/` — a hidden working folder like the dataset's other
`.aw_*` folders, which no Datasets tool carries and no fetch touches; only
the edits file is kept:

| File | Holds |
|---|---|
| `nuclear.tif` | The field's raw nuclear frames, `(T, Y, X)` |
| `labels.tif` | The field's label stack, `(T, Y, X)`, the `_labels` images unchanged |
| `links.csv` | One row per cell: `node_id`, `t`, `y`, `x`, `nucleus_id`, `parent_node_id`, with the current links (tracker plus edits) |
| `bundle.json` | `format_version`, well, field, the well's timepoint tokens in order, each frame's checksum, and `node_id_base` |

and starts Motile Tracker with All-Well's launcher script and the bundle path.
`node_id` is `timepoint index × 1,000,000 + nucleus_id` (§5.7), so every node
that comes back names its cell.

The bundle is CSV and TIFF on purpose. The local app's environment cannot hold
`geff` (the same pin conflict as Trackastra, decision 1), so All-Well never
reads or writes GEFF on the user's machine. **The launcher**, which runs
inside Motile Tracker's own environment where `geff` and `funtracks` exist,
turns `links.csv` into a GEFF, opens it with `funtracks.import_export.
import_from_geff` beside the two image stacks, shows the window in editing
mode, and adds one button, **Send back to All-Well**.

**Back.** That button exports what the editor now holds
(`export_to_geff(seg_relabel=None)`), and the launcher turns it into
`returned/links.csv` and `returned/labels.tif`, then writes
`returned/done.json` last. All-Well watches for `done.json`, reads the two
files, and compares them with what it sent: links removed, links added, cells
missing, cells whose mask differs, and nodes whose id names no cell it sent.
It shows that summary on the Tracking page and writes nothing until the user
accepts it; accepting appends the operations to the edits file.

**When the editor changed a mask.** A cell whose mask changed and a cell the
editor added are detected exactly (the prototype found one reshaped cell among
1,069, §3). They are listed by name in the summary and **not imported**: their
measurements would no longer describe their masks. Link corrections and
deletions from the same session are still imported. Accepting edited masks
needs the pipeline to re-measure them, which is later work (§8).

**Where Motile Tracker comes from.** It cannot share All-Well's environment
(Python ≥ 3.11, numpy ≥ 2, its own Qt), so it is a separate install on the
user's machine. All-Well stores the path of that environment's Python
(Settings), checks it by importing `motile_tracker` and `funtracks` with it,
and the manual gives the install command. *Correct tracks…* is disabled, with
that reason, until the check passes. Installing it for the user is later work.

**What was run before planning this** is in §3: the round trip through
`funtracks` across the two environments, and the launcher against a real
Motile Tracker window.

### 5.9 The Tracking page

**Where it lives.** A page of its own, `Tracking`, in the rail's **Assays**
group beside Nanowells: like that page it means something only on a dataset
with a particular kind of result. The package is `review/features/tracking/`,
registered by one `FeatureDescriptor` in `review/features/registry.py` with the
shape Nanowells and Spatial use (`lazy_only`, `on_phone`, `per_well_selection`,
`states`, `style_facets`, `redraw`, `on_activate`, `on_dataset_loaded`,
`on_selection_changed`, `on_channel_changed`, `view_state_io`, `services`).
Spatial's package is the template for the file split: `tab_view.py`,
`controls.py`, `controller.py`, `collect.py`, `renderer.py`, `state.py`,
`_style_facets.py`, `view_state_io.py`, and one Qt-free `*_compute.py` per
view. It is its own page, not a Plotting leaf, so the *Adding a Plotting leaf*
rosters do not apply; the rosters that name Spatial do, and row J2 lists them.

**What the page shows when there is nothing to show.** A dataset with no tracks
file gets a page that says so and says how tracks are made (a remote run with
tracking ticked). A dataset whose tracks are stale (row C4) gets the reason and
no figure. A well in the selection that was not tracked, or whose tracking
failed, is named in the figure's caption with the count of such wells, so a
figure drawn from five of six wells does not look like six (CLAUDE.md §7).

**The per-track table.** The page's plate-wide views need one row per track,
not one per cell. A second file, `out/tracks/<WELL>_tracks.csv.gz`, holds it. It is
written by the tracking step and by nothing else in the first version, from
`pipeline/track_tables.py`, a Qt-free module (numpy and pandas only) that the
step and Review both import; Review already imports `pipeline.*` in the
Playground and Segmentation. The same module holds the function that derives
the track columns from `prev_nucleus_id` (row C7), so the per-cell columns, the
per-track table and the result of a correction all come from one place. It
shares the tracks file's key (§5.3): one comparison decides whether both are
current.

| Column | Meaning |
|---|---|
| `fov`, `track_id`, `parent_track_id`, `root_track_id`, `generation` | As in the links file. The key is `track_id`, unique in the well |
| `first_timepoint`, `last_timepoint` | The tokens of the track's first and last cell |
| `n_cells`, `span_frames` | How many cells the track has, and how many timepoints of the well it spans (last index minus first, plus one). They differ only when a correction linked across a missing frame |
| `start` | Why the track begins: `first_frame`, `born` (a daughter of a division), `after_gap` (decision 8), or `appeared` (anything else: entered the field, or a missed link) |
| `fate` | Why the track ends: `divided` (two daughters), `present_at_end`, `before_gap`, `left_field` (its last position is within a margin of the field's edge), or `lost` (anything else: a missed link, a missed segmentation, or death, which the first version cannot tell apart and does not claim to) |
| `cycle_frames` | The track's `span_frames`, **only** when `start` is `born` and `fate` is `divided`: a whole cell cycle seen from one division to the next. Empty otherwise |
| `path_px`, `net_px` | Distance travelled along the track and from its first position to its last, on drift-corrected positions |
| `mean_step_px` | Mean distance per frame, over consecutive frames only |
| `straightness` | `net_px / path_px`; empty when the track did not move |

Lengths are stored in pixels and frames, because those are what the step
knows. Review converts to µm when the dataset's acquisition record carries a
pixel size (`util/acquisition_record.py`, `pixel_size_um`) and to hours when
the frame interval is recorded (row C5), and labels the axis with the unit it
actually used; a figure never mixes the two. A duration (a cycle, a track's
length) is the difference between its last and first cells'
`timepoint_hours` whenever the per-cell CSV has them, so an unevenly spaced
movie gives true hours; the single interval is used only when it does not.

**Positions are drift-corrected.** The centroids in the per-cell CSV are in
image coordinates, so a path or a displacement computed from them would
include the stage's drift. The tracks file therefore carries, per cell, the
corrected position (`corrected_row_px`, `corrected_col_px`: the centroid with the field's
recorded shift applied). Motility is computed from those two columns and from
nothing else.

**Views.** One page, one view selector, as the Nanowells page does it. In
every view the wells come from the plate selection and are grouped and
coloured by Sample Definitions, and **the well is the unit**: a group's value
is taken across its wells' values (each well's median or fraction), with the
tracks shown as points or thin lines beneath it. A statistic over pooled
tracks would treat a few thousand cells from one well as a few thousand
replicates.

1. **Traces.** A chosen measurement (any numeric per-cell column, under the
   page's channel) against time, one thin line per track with the well and
   group means over them. The x axis is acquisition time or **time since
   birth**, which aligns every track that starts `born` on its division.
   Filters: minimum track length, whole-movie tracks only, tracks with a known
   birth only. The number of tracks drawn and the number filtered out are in
   the caption. Above a cap on drawn lines the view draws a random sample of
   tracks (seeded, so a redraw draws the same ones) and says how many of how
   many; the means always use every track.
2. **Lineage.** The family tree of one lineage (`root_track_id`): time along
   x, one horizontal branch per track, forks at divisions, the branch coloured
   by the chosen measurement. The lineage is the one containing the focused
   track, or is chosen from a list sorted by size.
3. **Divisions.** Cell-cycle length (the distribution of `cycle_frames` per
   group, wells as points), divisions over time (cumulative, per starting
   cell), and the fraction of tracks present at the first frame that divided.
   Cycle length is only observable for a cycle that both started and ended
   inside the movie, which favours short cycles, more strongly the shorter the
   movie. The figure states *n* complete cycles of *m* cells born, and the
   caption says the estimate is biased short when most are incomplete. A
   censoring-aware estimate is later work, not silently substituted.
4. **Motility.** Speed and straightness per group, mean squared displacement
   against lag, and the paths themselves drawn from a common origin. Tracks
   shorter than a stated minimum are left out of the displacement curve and
   counted.
5. **Table.** The per-track table for the selection, sortable, with the
   columns above in display units. It is also what **Save ▸ Data** exports.

**Scale.** The per-track table is small (the probe field: 725 tracks from
25,378 cells; §3). The plate-wide views read only it. Traces and Lineage need
per-cell rows; they read them one well at a time through
`review.data.data_loading.get_rows`, as Spatial's collector does, because the
row cache is bounded and a tracked plate need not fit in it, and they run off
the GUI thread.

**Picking.** A click on a line in Traces, a branch in Lineage, a path in
Motility or a row in the Table focuses that track: it is highlighted in every
view, its lineage becomes the Lineage view's subject, and the track viewer
opens on it (§5.10). The focus is `(well, track_id)` on the page's state
object, and goes into a Saved Plot with the rest of the view state.

**Phone layout.** The page declares its phone form where it is built
(CLAUDE.md §3): controls in the ⚙ Controls sheet, the figure full width, the
track viewer as a panel below the figure rather than beside it.

**What the page does not do**: edit tracks itself (it sends them out, §5.8),
classify death, follow a cell across fields, or estimate cycle length under
censoring.

### 5.10 The track viewer

Clicking a track shows that cell's own images over time, in the app.

- **What it shows.** A scrubber over the track's timepoints with play and
  step, the current frame's crop with the nucleus outlined, and a filmstrip of
  thumbnails across the whole track. Channel and raw/corrected source are
  chosen as in Scatter's cell viewer (`review/features/scatter/cell_viewer_view.py`),
  whose crop loader it reuses (`review.data.cell_crop.load_cell`, which reads
  every frame through `review.data.frame_load`, the resolver that refuses an
  ambiguous file rather than guessing one).
- **The crop does not jump and the brightness does not lie.** Every frame is
  cut to one window size (the track's largest bounding box plus the usual
  padding) centred on the cell's centroid, so the cell stays put while its
  surroundings move. One display range is used for the whole track, so a cell
  that gets brighter looks brighter; a per-frame auto range would hide exactly
  the change a timecourse is looked at for.
- **Divisions and ancestry.** At a track's last frame, when it divided, the
  viewer offers its two daughters; at its first frame, when it was born, its
  parent. Following them walks the lineage. A frame the track has no cell in
  (a gap) is a named placeholder in the filmstrip, not a missing tile.
- **Out to the field.** *Open in Segmentation* opens the current timepoint's
  whole field with the cell outlined, through the existing
  `image_browser.show_cell` service; the button is absent in a build without
  that service.
- **In from other pages.** The page publishes a `tracking.show_track` service.
  Scatter's cell viewer gains a *Show track* button that calls it for the cell
  on show, present only when the dataset is tracked and the service exists, so
  the Tracking feature stays removable in one line (`test_feature_removal.py`).
- **Linked to the figure.** Scrubbing marks the current timepoint on the
  Traces view, and clicking a point on a track's line moves the scrubber
  there.
- **Loading.** Off the GUI thread: the current frame first, then outward from
  it, into a bounded cache, with a request counter so a second click abandons
  the first load (the pattern in `ScatterCellViewer.reload`). Measured (§3):
  one channel plus the mask for a 48-frame track from zipped 2048 × 2048
  frames is 1.3 s in all, 27 ms a frame.
- **When the images are not there.** A dataset opened without its images shows
  the loader's own sentence saying which file was not found, in place of the
  frame; the figures still work, because they need only the tables.

### 5.11 Tracking is a removable feature

Tracking is removed the way every other removable feature is: by leaving its
name out of a profile, or by deleting its files from disk. Either way the app
starts, opens a tracked dataset as an ordinary one, and runs the pipeline
exactly as it did before tracking existed. Nanowells is the precedent this
follows, including for the Analyze form (`analyze/nanowell_hook.py`,
`tests/test_nanowell_removable.py`). Where this section and an earlier one
disagree about where a module lives or how it is reached, this section is
correct.

**What the feature owns** (the `Tracking` entry of `profiles/full.toml`;
a build without the feature may delete all of it):

| Path | What it is |
|---|---|
| `review/features/tracking/` | the page, the track viewer, the round trip and its launcher script |
| `review/data/track_store.py`, `review/data/track_join.py` | reading a well's track files and projecting the track columns onto the cells |
| `review/domain/track_edits.py`, `review/domain/track_time.py` | applying corrections; frame interval and units |
| `review/persistence/track_edits.py` | reading and writing `<WELL>_edits.json` |
| `analyze/tracking_section.py` | the Analyze form's tracking controls (E1, E2) |

Its tests are `tests/test_tracking_*.py`, and only those. A test of any file
in the table is named `tests/test_tracking_*.py` so that it leaves with the
feature; a test of anything in the next list is named `tests/test_track_*.py`
so that it stays.

**What stays in every build**, because it is Qt-free, runs on a remote host
from the upload manifest, or keeps a tracked dataset whole when a build
without the page copies it:

- `pipeline/tracking.py`, `pipeline/tracking_launch.py`,
  `pipeline/track_tables.py` (which holds the file readers and writers),
  the export F1 adds, and the `--track*` flags of
  `process_microscopy.py`;
- the bootstrap and environment steps (A), the remote wiring, fetch and
  delete (D), and the `tracking` block of `pipeline_info.json` (C11);
- `datasets/core/track_files.py::carry_track_files` and Validate's checks
  (C6), which read the record through `pipeline/track_tables.py` and never
  through `review/`.

None of these may import a path in the first table. The pipeline's own
contract already forbids it for `pipeline/` and `services/`; J14 holds it for
the rest.

**The five places the rest of the app meets the feature**, each of which
must find nothing and carry on:

1. **The page.** One descriptor in `review/features/registry.py`
   (`removable` left at its default), so a profile drops it and
   `build_feature_registry` never imports the package.
2. **The join.** The track projector is the one cache projector that is not
   an inclusion layer, so unlike the others it is registered **only when the
   `Tracking` descriptor is in the registry being built**:
   `_register_cache_projectors` takes the built registry and skips the track
   projector when `registry.get("Tracking") is None`. The docstring's
   sentence "every registration here is unconditional" is rewritten to say
   which one is not and why: dropping a tab must not change which cells
   count, and track columns do not. In a build without the feature a tracked
   dataset therefore loads with no track columns, and its `out/tracks/`
   folder is left untouched.
3. **Scatter's *Show track* button.** Reached through the
   `tracking.show_track` service and built only when the service is
   registered (§5.10).
4. **The shared rosters J2 joins** (`_FIG_PREF_KEY_MAP`, `_CARDS`, the
   Properties scope map and the rest). Each names the page's widgets by
   string and already tolerates an unbuilt page, as it does for every other
   removable tab; J2 adds no import of the feature to any of them.
5. **The Analyze form.** The form reaches its tracking controls only through
   `analyze/tracking_hook.py`, a copy of the nanowell hook's shape:
   `tracking_section_mixin()` returns the real
   `AnalyzeTrackingSectionMixin` when the profile includes `Tracking` and
   the module imports, and otherwise `NoTrackingSection`, whose methods
   build nothing, contribute no run options, validate nothing and restore
   nothing. The four methods mirror the nanowell four:
   `_build_tracking_section(parent)`, `_tracking_option_values() -> dict`,
   `_tracking_validation_error(*, check_input, for_run=True) -> str | None`,
   `_apply_tracking_settings(d) -> None`. With no option values the argv
   carries no `--track` flag, so the run is the run it was before.

`profiles/thin.toml` and `profiles/plotting_only.toml` do not list
`Tracking`, and `tests/test_feature_profile.py::
test_thin_profile_matches_this_branch` gains `"Tracking"` in its list of
features the thin build leaves out. The feature pulls in no third-party
package on the user's machine (Motile Tracker runs in its own environment),
so its `full.toml` entry has no `deps`.

### 5.12 Built so that editing inside the app can be added

Editing tracks inside All-Well is not in this pull request (§8), but it is
the expected next addition, so the pieces built here are shaped for it. The
test is concrete: an in-app editor must be a new piece of interface that
calls what already exists, with no change to the edits file, to how
corrections are applied, or to how the page refreshes.

1. **One write path.** Every correction, whatever made it, reaches disk
   through `review/persistence/track_edits.py::append_ops(out_dir, well,
   ops)` and reaches the screen through one controller call,
   `apply_track_ops(ctx, well, ops)` in the feature's controller, which
   appends, drops the well's entry from the track store's memo, re-projects
   the track columns for that well, and redraws every Tracking view and the
   viewer. The Motile Tracker return (L7) is one caller: it turns a returned
   bundle into a list of operations and calls this. An in-app editor is a
   second caller. Nothing else writes the file or refreshes after an edit.
2. **Operations are the vocabulary, and they are complete for linking.**
   `cut`, `link` and `delete` addressed by cell (decision 8) express every
   change to who a cell came from: break a link, join two cells, set or
   unset a division, drop a cell from tracking. An editor in the app needs
   no new operation for linking work. The file ignores-but-keeps operation
   kinds it does not know (§5.8), so a later kind, such as a note on a
   track, is added without a format change.
3. **Each operation records where it came from and can be withdrawn.** An
   operation carries an `id` unique in the file, a `source` (`"motile"` in
   this pull request; `"app"` is reserved for the editor), and the time it
   was written. Withdrawing a correction is removing its operation from the
   file, by id, through `remove_ops(out_dir, well, ids)` and the same
   refresh. That is what an undo in the app will call, and it is used in
   this pull request by *Discard corrections* on the page, so it is tested
   rather than reserved. Operations returned together by one round trip
   share a `batch` id, so they can be withdrawn together.
4. **Applying is pure and incremental-safe.** `apply_edits` (L1) takes the
   stored links and a list of operations and returns new links plus a
   report, touching no file and no widget. An editor can call it on a
   proposed operation to show the result, or to refuse an operation that
   would not apply (decision 8's named reasons), before anything is saved.
5. **The viewer is where editing will happen, and has the handles for it.**
   The track viewer (§5.10) already shows one track frame by frame with its
   parent and daughters, and identifies the cell under the scrubber by
   `(fov, timepoint, nucleus_id)`: exactly the address an operation needs.
   It exposes `current_cell()` and `focused_track()` and is built with an
   empty, hidden action row beneath the filmstrip that an editor fills; no
   layout change is needed to add *Cut here*, *Link to…* or *Remove from
   track*.
6. **Staleness is per operation** (§5.8), so an edit made in the app and an
   edit made outside age the same way when a field is re-segmented.
7. **What stays outside.** Changing a mask is not an edit All-Well can hold:
   its measurements come from its own segmentation (decision 8a, and §8's
   mask-acceptance item). An in-app editor edits links only.

Row L10 holds this with a test that plays the editor's part.

## 6. Rows

States: `todo`, `doing`, `done` (with the evidence named), `declined` (with the
reason, here and at the site).

| Row | Item | State | Evidence / notes |
|---|---|---|---|
| P0 | Probe on a public dataset: install the pins for real, run `greedy` and `ilp`, score links against ground truth, measure time and memory against cell density, and test drift correction | done | §3: `Fluo-N2DL-HeLa`, Trackastra 0.5.3, CPU. Both modes above 99.7% link recall; `motile` 1.0 breaks `ilp`, 0.4.0 works; cost superlinear in cells; drift must be estimated from masks. The probe script is not in the repository; §3 states its method |
| P1 | On the first real tracked run on a host: GPU time and peak GPU memory per tile and per field at the user's own densities, the real cells-per-field figure (decision 10 is an assumption), and a look at the links on All-Well's own masks. May raise B5's threshold. Does not gate the build | todo | needs a host with a GPU and one real plate |
| U1 | Visual design of the Tracking page and track viewer, with renders, in `_Docs/design/tracking/` | done | `DESIGN.md`, 15 renders, `render_mockups.py` (regenerates them from `fixture.npz`; `ruff` clean). Page chrome in the renders is the real app's; figures, the viewer and all numbers are mock-ups on fabricated wells, as `DESIGN.md` §1 says |
| A1 | Install `trackastra[ilp]==0.5.3`, `motile==0.4.0` on top of a real `allwell-cellpose` env (Python 3.10.14, conda's scipy and scikit-image already in place); record what pip changes | todo | from an empty env it adds about 300 MB (§3); needs a host |
| A2 | Pin both in `requirements-remote-cellpose.txt`, with reasons, and nothing that installs gurobipy | todo | |
| A3 | `CELLPOSE_REQUIRED_IMPORTS` gains the new modules; `CELLPOSE_IMPORTS` does not; a tracking readiness helper in `services/remote_conda.py` | todo | |
| A4 | Bootstrap pre-fetches the weights into `~/.allwell-models/trackastra/`; the step refuses to download | todo | |
| A5 | `--self_test` covering `greedy` and `ilp`, run by the bootstrap, its result kept as a marker the readiness helper reads | todo | |
| A6 | Rewrite the stale ARCHITECTURE paragraph ("Feature-stack dependencies", which says `requirements-remote.txt` pins trackastra and btrack; it does not) | todo | |
| B1 | Read a field's label stack from `<WELL>_out.zip` and its raw nuclear frames from `in/<WELL>.zip`, for both segmenters | todo | |
| B2 | Whole-field drift correction estimated from the binary masks: integer shifts, labels never interpolated, shift recorded | todo | probe §3 |
| B3 | Link, and map graph nodes back to `nucleus_id` | todo | |
| B4 | Split tracks at a missing timepoint and mark the gap | todo | |
| B5 | Dense fields: overlapping spatial tiles above 400 cells per frame per tile, stitched by the earlier cell's owner tile, two-parent conflicts resolved by weight and counted; grid and overlap recorded | todo | probe: 2 × 2 at 64 px overlap scores 99.69% against 99.74% whole (§3) |
| B6 | Remote manifest and `test_pipeline_is_self_sufficient` cover the new pipeline modules | todo | |
| B7 | Cells Trackastra leaves out of its graph get their rows from the masks, as tracks of length one | todo | probe: 3 of 1,069 cells on 20 frames (§3) |
| B8 | `python -m pipeline.tracking`: the command line for one well, its exit codes and its progress lines | todo | |
| C7 | `derive_track_columns`: every track column from `prev_nucleus_id` alone | todo | prototype §3 |
| C1 | `<WELL>_links.csv.gz`: columns of §5.3, atomic write, exact round trip | todo | |
| C9 | `corrected_row_px` / `corrected_col_px` / `step_px` from drift-corrected positions | todo | |
| C8 | `<WELL>_tracks.csv.gz`, the per-track table, from the same module | todo | columns in §5.9; prototype §3 |
| C10 | `<WELL>_record.json`: per-field status, drift, grid, counts, provenance; written last | todo | |
| C2 | The key: a per-field digest of `timepoint:CRC-32:size` from the zip directory, no member name, plus the provenance; registered as a reuse decision | todo | |
| C11 | `tracking` block in `pipeline_info.json` | todo | |
| C3 | Review joins the tracks through a cache projector that only merges; `load_well_tracks` does the work once per well and memoises it | todo | |
| C4 | A stale field is not joined, an unreadable or newer file is named, and a well whose archive is absent is joined as unverified | todo | |
| C5 | Frame interval: from `timepoint_hours`, else the acquisition record, else the form; uneven spacing reported | todo | |
| C6 | Subset, Concatenate, Merge plates and Validate & Repair with `out/tracks/` present | todo | |
| D1 | The pipeline tracks each well before sealing it, through `pipeline/tracking_launch.py`, in a subprocess | todo | |
| D2 | `--track_python` resolved by the launch guard; an unready env leaves the well measured and marked skipped | todo | |
| D3 | One well tracked at a time, with the GPU cache released first; a stopped or suspended run leaves the well unsealed with whole tracking files or none | todo | |
| D4 | Progress lines and a *Tracking* stage on the run dashboard | todo | |
| D5 | Fetch the well's tracking files with the well, and delete them with it in a batched run | todo | |
| D6 | Resume skips a field whose key matches; an incremental run re-tracks the wells it processes | todo | |
| D7 | Failure is per well: in the record and the log, not in the seal, the exit code or the run report's completeness | todo | |
| D8 | Tracking options are not in the settings digest; the launch command stays inside its length limit with every flag set | todo | |
| E1 | Analyze form section, remote-only, unavailable for nanowell runs, refused on a local run | todo | |
| E2 | The form says how many already-analysed wells will not be tracked, and that Force re-runs them | todo | |
| E3 | The form reaches its tracking controls only through `analyze/tracking_hook.py`, with a stand-in for a build without the feature | todo | |
| F1 | `<WELL>_exchange.zip`: GEFF per field and CTC track tables, no mask copy | todo | |
| F2 | Node ids encode `(well timepoint index, nucleus_id)` with the base recorded in every file that uses it, and decode back exactly; a field whose ids would not fit is refused | todo | prototype §3 |
| H1 | `start` and `fate` for every track, from the links, the gap marks and the field's edge | todo | prototype §3 |
| H2 | Path, net displacement, mean step, straightness and mean squared displacement, on corrected positions, consecutive frames only, vectorised | todo | prototype §3 |
| H3 | `cycle_frames` only for a track that is born and divides; counts of complete and incomplete cycles | todo | prototype §3 |
| H4 | Display units: µm from the acquisition record's pixel size, hours from the frame interval, else pixels and frames, the axis naming whichever was used | todo | |
| J13 | A synthetic tracked dataset for tests, written by the real writers from a hand-built link table | todo | |
| J14 | Tracking is removable by profile and by deletion: the app, a tracked dataset and the Analyze form all work without it | todo | |
| J1 | `review/features/tracking/` package and its descriptor in the Assays group; the page builds through the real registry hook | todo | |
| J2 | Every roster that names Spatial also carries Tracking, or a written exemption | todo | list in §9 |
| J3 | Untracked, stale and partly tracked datasets: the page says which, and a figure names the wells it could not include | todo | |
| J4 | Traces view | todo | |
| J5 | Lineage view | todo | |
| J6 | Divisions view, with *n* complete of *m* born and the bias sentence | todo | |
| J7 | Motility view | todo | |
| J8 | Table view and Save ▸ Data | todo | |
| J9 | The well is the unit in every group statistic | todo | |
| J10 | Picking: a click in any view focuses the track everywhere; focus and view state go into a Saved Plot and come back | todo | |
| J11 | Properties sidebar, export style and theme apply to the page's figures | todo | |
| J12 | Phone layout, and the page joins the every-page render test with a tracked dataset | todo | |
| K1 | Track viewer: scrubber, play, filmstrip, fixed window on the centroid, one display range for the track | todo | timing §3 |
| K2 | Daughters, parent and gap placeholders in the viewer | todo | |
| K3 | *Open in Segmentation* at the current timepoint; `tracking.show_track` service; *Show track* in Scatter's cell viewer | todo | |
| K4 | Loading off the GUI thread, bounded cache, an abandoned load never paints; missing images named | todo | |
| K5 | Scrubber and Traces view follow each other | todo | |
| L1 | The edits file: format, the three operations with per-operation frame checksums, applying them to a link table | todo | |
| L2 | The projector applies edits, marks `track_edited`, recomputes the per-track table, and counts edits that no longer apply or are stale | todo | |
| L3 | Bundle writer: `nuclear.tif`, `labels.tif`, `links.csv`, `bundle.json` for one field | todo | |
| L4 | The launcher script that runs inside Motile Tracker's environment | todo | calls verified §3 |
| L5 | Setting for Motile Tracker's Python, its check, and the disabled state of *Correct tracks…* | todo | |
| L6 | *Correct tracks…* writes the bundle and starts the launcher without blocking the app | todo | |
| L7 | The return: watch for `done.json`, compare, show the summary, write edits only on accept | todo | prototype §3 |
| L8 | Changed masks and added cells are listed and not imported | todo | prototype §3 |
| L9 | The frozen app ships the launcher script as a file | todo | |
| L10 | One write path for corrections, usable by a future in-app editor: `apply_track_ops`, `remove_ops`, operation `id`/`source`/`batch`, and the viewer's handles | todo | |
| G1 | README_WellViewer: turning tracking on, what the host needs, the files, the Tracking page and viewer, correcting tracks with Motile Tracker and installing it, what tracking does not do | todo | |
| G2 | ARCHITECTURE: the pipeline modules, the files and their key, the per-well call, the env rule, the Tracking feature package, its services, the projector, the round trip | todo | |
| G3 | Reconcile every row against the tree, delete this tracker, and say so in the PR body | todo | |

### How the rows are proved

- B3's mapping, C1's columns and C2's key are pure logic: test them with a
  synthetic `networkx` graph whose node labels are deliberately **not** in
  timepoint or label order, so a mapping that ignores `label` produces
  different ids (CLAUDE.md §7.8 rule 2). Include a division (for
  `parent_track_id`, `root_track_id`, `generation`) and a field with a missing
  timepoint, asserting no track crosses it.
- C7: rebuild the derived columns from `prev_nucleus_id` alone and require them
  to equal what the writer stored, on a graph with a division and a gap; then
  change one link by hand and require the `track_id`s on both sides of it to
  change, which a function that ignores the links would not do.
- F2: the id encoding is pure arithmetic and is tested in the fast lane:
  encode and decode at the first and last timepoint and at the largest
  `nucleus_id` that fits, and require a refusal one above it. Writing and
  reading a real GEFF needs `geff`, which the fast lane lacks; that test skips
  there, and the PR body says so.
- B7: hand the mapper a graph that omits one cell present in the masks and
  require a row for it with an empty `prev_nucleus_id` and its own `track_id`;
  a mapper that walks only the graph produces no such row.
- B2: shift a synthetic stack by known integer offsets and assert the recovered
  shifts exactly, and that the set of label values is unchanged after the
  correction. Give the synthetic image a large constant offset, as a camera
  does, so an estimator that reads the raw image fails the test the way it
  failed the probe.
- B5: the stitching rule is pure logic over per-tile graphs, so it is tested
  without Trackastra: hand-built tile graphs in which a cell walks across a
  tile boundary must give one `track_id`, a link offered by a tile that does
  not own its earlier cell must be dropped, and a cell offered two parents must
  keep the heavier link and be counted. Order the tiles so that "keep whichever
  tile came first" gives a different answer (CLAUDE.md §7.8 rule 2).
- C2: mutate each part of the key alone — one member's bytes, the timepoint
  list with the remaining members unchanged, the mode, the weights hash — and
  require each to read as not up to date (the shape of
  `tests/test_reuse_is_keyed_completely.py`).
- C3: open a tracked dataset twice, so the second open is served by the
  parquet cache, and assert the track columns are there both times.
- H1–H3 are pure logic on hand-built link tables, in the fast lane. H1: one
  track of each `start` and each `fate`, with the `left_field` track ending
  one pixel inside the margin and a `lost` track one pixel outside it. H2: a
  track along a known path (a 3-4-5 triangle) so path, net and straightness
  have exact values, a field with a non-zero drift shift so that reading the
  uncorrected centroids gives a different number, and a gap so that a step
  across it is not counted. H3: a track that is born but still present at the
  end, and one that divides but was present at the first frame, must both have
  an empty `cycle_frames`; a rule that uses track length alone fills them.
- J9: two wells in one group, one with ten times the tracks of the other and a
  different value, so the mean over wells and the mean over pooled tracks are
  different numbers; assert the drawn value is the first.
- J1 and J2: one test builds the page through the registry's real build hook
  on the synthetic tracked dataset (CLAUDE.md §7.8 rule 3), and the roster test
  is written against the feature registry, not against a second list. The page
  joins `test_feature_removal.py` and `test_feature_profile.py`: removing the
  descriptor must leave the app building and Scatter's *Show track* absent.
- J4–J8 assert what was drawn, not that something was: the line data of a
  named track, the tree's fork times, the caption's counts, the exported
  table's values (§7.4 #1, §7.8 rule 1).
- J10 and K5 drive the real control (a pick event on the canvas, the
  scrubber) and assert what reached the other view (§7.6).
- K1: a synthetic track whose cell brightens and moves; assert the crop window
  is the same size on every frame, the cell's centroid is at its centre, and
  the display range is one pair for the track. K4: start a second load before
  the first returns and assert the first never paints.
- J12: the every-page render test is the slow lane and runs locally, not in CI;
  run it for the page before the PR opens and say so in the body.
- The real Trackastra call cannot run in any CI lane (no Torch there). It is
  covered by one `importorskip("trackastra")` test and, on every host, by the
  self-test (A5). Say so in the PR body rather than letting a green lane imply
  the linker was exercised.
- D1, D3 and D7 are tested on the pipeline side with a stub interpreter in
  place of the tracking env; D2, D5 and D6 go in the remote lane against
  `tests/_fake_remote.py` and the stand-in cluster. Assert the argv of the
  subprocess (the boundary, §7.4 #1), that a not-ready env leaves the well
  measured, sealed and marked skipped, that a stop mid-tracking leaves no
  record, and that a resumed run with nothing changed does not run the
  linker.
- E1 drives the real form control, not a seam beneath it (§7.6), and asserts
  the flag reaches the remote argv and is refused on a local spec.
- Each row names the edit that would break it and shows a test failing under
  that edit (§7.7 #2). §9 gives that edit, the files and the signatures, row
  by row.

## 7. Open questions for the user

None blocks the build. Decision 10's density is an assumption the user gave
in place of a measured figure; row P1 replaces it with one. The design
document (row U1) ends with the visual choices that are the user's to make,
each with a recommendation the build follows unless told otherwise.

Two choices in this plan were made on the user's behalf and are the user's to
change: that excluded cells contribute no value on the Tracking page while a
track's structure is unchanged (§9.1a decision 18), and that the track columns
leave a build together with the Tracking feature rather than staying on every
cell in every build (§5.11).

## 8. Later work, not in this tracker

- **Tracking a dataset that was analysed earlier**, without re-running it:
  the command already takes paths, so this is a remote job kind that uploads
  a dataset's archives and runs only tracking. Until then a finished well is
  tracked only by re-running it with Force (§5.4, row E2).
- **Editing tracks inside the app.** Cut, link and remove actions in the
  track viewer, with undo. §5.12 lists what this pull request builds so that
  the editor is interface only: the operations, the single write path, the
  withdrawal call and the viewer's handles all exist and are tested.
- **Accepting masks the editor changed.** The pipeline gains a mode that
  takes label images for named `(fov, timepoint)` groups instead of
  segmenting them (`_segment_image_group` is the one call replaced, §3) and
  replaces those groups' rows; the run's own masks are kept beside the edited
  ones so the change can be undone.
- **Installing Motile Tracker for the user**, and offering the bundle to
  TrackMate or Mastodon once they are shown to keep node ids.
- On the Tracking page: a cycle-length estimate that accounts for cycles the
  movie cut off, telling death from a lost link, and a statistical test
  between groups on the per-well values.

Each gets its own plan.

## 9. Row specifications

Written so that one assistant can implement a row and another can review it
without either having seen the conversation behind this plan. §5 says what
and why; this section says where, with what signature, and how it is proved.
Line numbers are from the tree this was written against and will have moved:
find each symbol by name.

### 9.0 Rules for the implementer and the reviewer

**Implementer.**

1. Work rows in the order of §4. Read the row here, the part of §5 it cites,
   and the code it names, before writing anything. A row's claims about the
   code are hypotheses about a tree that has moved (CLAUDE.md §6.1): confirm
   each seam exists as described, and if one does not, stop and write what you
   found in the row's notes rather than improvising a different design.
2. One row, or one small group named together here, per commit. The same
   commit sets the row to `done` with its evidence (the test names) and
   updates the counts line at the end of this file.
3. Before each commit run, through `scripts/test.sh` and never bare `pytest`:
   the test files the row names, the guard family of CLAUDE.md §2, and
   `ruff check .`. Remote-lane files run with `scripts/test.sh --remote` or by
   naming them. Full-app files run one or two at a time with `-m ""`.
4. Every row has a **Break it** line: the one edit that must make a named test
   fail. Make that edit, watch the test fail with an `AssertionError` that
   says what the row claims, and undo it. A test that stays green under that
   edit is not finished (CLAUDE.md §7.7 #2, §7.8).
5. Assert values, not properties, and build each fixture so the right and the
   wrong answer differ (CLAUDE.md §7.8). The cases named here were chosen for
   that; do not simplify them.
6. Never raise a budget or a ratchet, never add a module at the repository
   root, never write a version number into a document, never open the pull
   request before the last row (CLAUDE.md §4, §3, §6).
7. New pipeline-side modules are Qt-free and import nothing from `review/`,
   `widgets/`, `ui/`, `analyze/` or `datasets/`. Heavy imports (`torch`,
   `trackastra`, `skimage`, `geff`) happen inside the functions that need
   them.
8. Report what you ran and what you did not, by commit.

**Reviewer.** For each row marked `done`:

1. Read the row's spec, then the diff, then the tests. Do not start from the
   implementer's summary.
2. Run the named tests yourself. Then make the **Break it** edit in a
   `git worktree` of the commit and confirm the named test fails for the
   stated reason; confirm it passes again undone.
3. For each test, name a wrong implementation that would still pass it. If
   you can, the row is not done; say which implementation.
4. Check the things listed under **Review** in the row, and these always: no
   silent `except`; nothing swallowed with the wrong helper (`swallow` is the
   context manager, `swallowed` is for inside an `except`); a shortfall is
   visible in the output and not only in a log; no colour or pixel size
   hardcoded in UI code; no new roster where the feature registry could be
   asked.
5. Report findings as: row, file and line, what is wrong, the input that
   shows it. Say separately what you checked and found sound.

### 9.1 Shared definitions

- **Cell address.** `(fov: str, timepoint: str, nucleus_id: int)` within a
  well, the same values as the per-cell CSV's columns.
- **Timepoint order.** `util.timepoint.sort_key` on the token. The *timepoint
  index* of a cell is its timepoint's position in **the well's** ordered list
  of timepoints (the union, over the well's fields, of timepoints that have a
  `_labels` image). It is the only frame number used anywhere.
- **Link table.** A `pandas.DataFrame` with columns `fov, timepoint,
  nucleus_id, prev_timepoint, prev_nucleus_id` (the last nullable `Int64`,
  `prev_timepoint` a nullable string), one row per cell.
- **Node id.** `timepoint_index * node_id_base + nucleus_id`, with
  `pipeline.track_tables.NODE_ID_BASE = 1_000_000` as the base written today.
  The base is recorded in the record, in `bundle.json` and in the GEFF's
  metadata, and every decoder reads it from the file, never from the
  constant.
- **Naming in a feature package.** `test_architecture_contracts.py::
  test_feature_module_naming` accepts `controller.py`, `renderer.py`,
  `collect.py`, `state.py`, `worker.py`, `callbacks.py`, `controls.py`,
  `*_view.py`, `*_panel.py`, `*_compute.py`, `view_state_io.py`, or a leading
  underscore. Any other helper in `review/features/tracking/` starts with an
  underscore.
- **Test file names.** Tests of the feature package are
  `tests/test_tracking_*.py`, which is the glob the build profile removes
  with the feature; that covers everything the feature owns (§5.11), so the
  join and the edits are `test_tracking_join.py` and `test_tracking_edits.py`.
  Tests of code that stays in every build are `tests/test_track_*.py`
  (`test_track_tables.py`, `test_track_step.py`, `test_track_launch.py`,
  `test_track_feature_removable.py`, `test_track_form_removable.py`) and
  must survive the feature's removal.
- **Module homes.** `pipeline/track_tables.py` (pure tables: derive, per-track
  table, key, node ids, file readers and writers; numpy and pandas only),
  `pipeline/tracking.py` (the step: reading stacks, drift, tiling, linking;
  the `-m` entry point), `pipeline/tracking_launch.py` (what the pipeline
  calls), `review/data/track_store.py` (load, check, correct, derive, memo),
  `review/data/track_join.py` (the projector), `review/domain/track_edits.py`
  (applying edits, pure), `review/persistence/track_edits.py` (reading and
  writing the edits file), `review/features/tracking/` (the page, the viewer,
  the round trip).

### 9.1a Decisions that close the dry-run gaps

A dry run of every row by readers with no other context
(`_Docs/design/tracking/SPEC_GAPS.md`) found the choices below unstated or
contradictory. They are stated once here; a row's specification names the
decision it relies on as "(decision N)". Where §5 words something
differently, this list is correct.

1. **Timepoint index.** Zero-based position of a timepoint token in the
   well's ordered timepoints. The well's timepoints are the union of the
   timepoints of the nuclear-channel images in `in/<WELL>.zip` and of the
   `_labels` members of `out/<WELL>_out.zip`, ordered as the pipeline orders
   timepoints. A timepoint that has a raw image for a field and no label
   image for it is a gap in that field, so a timepoint whose segmentation
   failed in every field is still a gap and is never closed silently.
2. **Names are parsed with** `pipeline/incremental_keys.py::
   fov_tp_from_name(name, schema=, sep=)`; an absent field or timepoint is
   the empty string, exactly as the per-cell CSV writes it. Every function
   that reads member names takes `schema` and `sep`.
3. **Checksums.** A frame's checksum is the string
   `"<timepoint>:<crc32 as 8 lower-case hex digits>:<uncompressed size>"`,
   read from the zip directory. A field's `labels_digest` is the first 20
   hex digits of the SHA-256 of its frame checksums joined by `"\n"` in
   timepoint-index order.
4. **Positions.** `corrected_row_px` / `corrected_col_px` are the raw
   centroid plus the field's cumulative drift at that timepoint; the record
   stores that drift per field and timepoint as `[row, col]` and the field's
   image shape as `shape_px: [rows, cols]`. A raw position is therefore
   `corrected − drift`, which is what `left_field` and the round-trip bundle
   use. `step_px` is the distance between a cell's corrected position and
   its predecessor's, so it is derived from the links file alone, in
   `derive_track_columns`, in the pipeline and in Review alike.
5. **Track numbering.** Fields in ascending string order; within a field,
   tracks by the timepoint index of their first cell, then by that cell's
   `nucleus_id`; ids start at 1 and are unique in the well. A root's
   `root_track_id` is its own id and its `generation` is 0. A link whose
   predecessor is not in the table raises `TrackFormatError`.
6. **Node ids** are `timepoint_index * node_id_base + nucleus_id` with
   `node_id_base = 1_000_000`. A field whose largest node id exceeds
   2,147,483,647 (int32, which Motile Tracker's label export uses) is
   tracked normally but cannot be sent for correction; the button says so.
   That is a movie of more than 2,147 timepoints.
7. **Returned labels.** Motile Tracker's export writes each cell's label as
   its node id. The comparison decodes a returned label as
   `label % node_id_base` at its frame and compares that with the label
   image that was sent. The launcher's self-check asserts this decoding on
   an unedited frame, because it rests on reading the library and was not
   run here.
8. **From returned links to edit operations.** With `S` the sent
   `(child → parent)` map, `R` the returned one, and `N_S`, `N_R` the node
   sets: every node in `N_S − N_R` is a `delete`; nodes in `N_R − N_S` are
   added cells, counted and reported and never imported, and a returned
   link that touches one is counted as not importable. For each child in
   both sets: same parent, nothing; parent now absent and the old parent
   not deleted, a `cut`; parent now a different surviving node, a `link`
   (which replaces the old parent, so no `cut` is written beside it, and
   which covers the bridging link the editor draws when a cell is deleted).
   A child listed with two parents rejects the whole return with a message.
   Operations are written deletes first, then cuts, then links, each sorted
   by timepoint index and `nucleus_id`. `apply_edits` declines, with a
   named reason, a link whose parent is not earlier than its child or that
   would give a cell a third daughter.
8a. **A changed mask deletes its track.** All-Well never imports a mask from
   the outside editor: every measurement it holds was made on its own
   segmentation. A cell whose returned mask differs from the one sent
   (decision 7) is therefore a cell the user has rejected, and a track
   through it can no longer be trusted. On *Apply*, every cell of the track
   that contains such a cell — the unbroken run between one division or
   start and the next division or end, as the returned links define it — is
   written as a `delete`, after the operations of decision 8. The cells stay
   in the per-cell table with their measurements and belong to no track.
   The track's daughters, if it had any, become the starts of their own
   lineages, with `start` `appeared`; its parent's other daughter is
   unaffected, and the parent's `fate` is recomputed from the links that
   remain. The notice says how many tracks will be deleted for this reason
   before the user applies, and `track_edited` marks the cells afterwards.
   A mask added for a cell All-Well never segmented is still only reported.
9. **The outside process** is a `QProcess` the round-trip controller owns,
   started with an environment stripped of the variables a frozen app sets
   for its own interpreter, with its output written to `launcher.log` in
   the bundle folder. States: idle, starting, open, returned, failed. It
   is `failed` when the process ends without `returned/done.json`, with the
   log's last lines shown. *Cancel* terminates it. Changing dataset or
   quitting terminates it and keeps the bundle. A bundle that already holds
   an unapplied return is never overwritten: the button offers that return
   until it is applied or discarded.
10. **Where Motile Tracker is found.** The *Correct tracks* button's menu
    has *Set Motile Tracker location…*, which stores the chosen Python in
    `core.app_settings` under `tracking/motile_python`. Its version is read
    by running `importlib.metadata.version("motile-tracker")` in that
    Python. There is no settings dialog.
11. **Incremental runs are not tracked.** With tracking ticked and the
    existing-output choice set to add to a dataset, the form reports a run
    problem naming the two ways out (re-run with Force, or untick
    tracking). A local run with tracking ticked is refused the same way, in
    `analyze/run_problems.py`; nothing is "refused by the spec".
12. **The run address.** `--track`, `--track_model`, `--track_no_drift` and
    `--track_interval_min` are part of the remote run address, so a run with
    tracking never re-attaches to a finished run without it. `--track_python`
    is not, because it is the host's own path. All five stay out of the
    per-well settings digest (`NOT_KEYED_ON`), which is why a well that is
    already analysed is not tracked without Force (E2).
13. **Installing Trackastra cannot break Cellpose.** Its pins live in their
    own requirements file and install in their own bootstrap step with their
    own failure marker; a failure leaves the Cellpose environment ready and
    tracking unavailable.
14. **The frame interval field** on the form is blank by default, which
    omits `--track_interval_min`; Review then takes the interval from the
    acquisition times or the timepoint tokens (C5). Nothing is prefilled.
15. **The step writes all four files** (`_links`, `_tracks`, `_exchange`,
    then `_record` last). A record whose fields are all `skipped` or
    `failed` has no links file, and that is not a fault; the fetch warns
    only when a record names a `tracked` field and the links file is absent.
16. **`pipeline_info.json`'s `tracking` block** describes the last run that
    tracked. A later run that does not track keeps it while `out/tracks/`
    holds a record, and drops it otherwise.
17. **Tracker and DESIGN.md.** The tracker decides behaviour and data;
    DESIGN.md decides appearance. Resolved so: the track viewer is in the
    inspector's Detail tab on every screen; returned corrections are shown
    as a notice with *Apply* and *Discard* in the page, with no dialog, and
    their counts are links removed, links added, cells deleted, cells
    added (not imported), tracks deleted because a mask was changed
    (decision 8a); the lineage view is
    not compressed (branch pitch is fixed and the card grows); a track's
    relatives are the thumbnail cards DESIGN.md draws; the scrubber is
    linked to the Traces view only; *Shortest track* is entered in hours
    when the interval is known and in frames otherwise, and stored in
    frames.
18. **Inclusion.** The Tracking page honours the same inclusion layers its
    sibling pages do (curation, QC, Cell Gating, field exclusions): an
    excluded cell contributes no value to a trace, a cycle or a step, and a
    track's structure is unchanged by it. This is listed in §7 for the user
    to confirm.
19. **No new event-bus signal.** The page's focused track is state on
    `TrackingState`; views and the viewer are told through the feature's own
    controller, and other pages reach it through the `tracking.show_track`
    service.
20. **Order.** A row that makes a guard fail until another row lands is
    committed with that row: B6 with C7; the reuse roster's decision site
    with B8; the README heading and its help topic with J2; D8 with D1.
21. **Corrections have one write path, built for an in-app editor**
    (§5.12). Every operation has `id`, `source`, `written_at` and, where it
    came with others, `batch`. `append_ops`, `remove_ops` and the
    controller's `apply_track_ops` are the only way a correction is written,
    withdrawn or shown; the Motile Tracker return goes through them.

### 9.2 Environment (A)

**A2 — pins.** *File:* `requirements-remote-cellpose.txt`. Add
`trackastra[ilp]==0.5.3` and `motile==0.4.0`, each with a comment giving its
reason from §3 (0.5.5 and later hard-require `motile[gurobi]`; `motile` 1.0.0
breaks `ilp` with `AttributeError: module 'motile.costs' has no attribute
'NodeSelection'`; 1.0.1 needs numpy 2). *Tests:* extend
`tests/test_bootstrap_cellpose_env.py` (or the file that holds the roster
against the requirements file): the two pins are present with those exact
versions, and no line of the file names `gurobi`. *Break it:* change `0.4.0`
to `1.0.0`; the pin test fails. *Review:* nothing else in the file moved.

**A3 — rosters and readiness.** *Files:* `services/remote_bootstrap.py`
(`CELLPOSE_REQUIRED_IMPORTS`, `CELLPOSE_VERSION_PINS`),
`services/remote_conda.py`. Add `trackastra` and `motile` to
`CELLPOSE_REQUIRED_IMPORTS` and `{"trackastra": "0.5.3", "motile": "0.4.0"}`
to the version pins. Do **not** add them to `CELLPOSE_IMPORTS`. Add
`TRACKING_IMPORTS = ("trackastra", "motile", "torch", "pandas", "skimage")`
and a shell helper `aw_track_env_ready <prefix>` in `CONDA_ENV_SHELL_HELPERS`
(beside `aw_env_ready` and `aw_cellpose_env_ready`; read how those use the
markers under `~/.allwell-staging/`) that succeeds only when
`<prefix>/bin/python` imports all of them **and** the self-test marker of row
A5 exists and names the Trackastra and Torch versions that interpreter
imports now. The marker is compared with what is installed, not with another
marker's age, so a reinstall that changes either version makes the env not
ready until the self-test has passed again. *Tests:*
`tests/test_remote_env_readiness.py` pattern (run the helper in bash against
stub pythons and marker files): ready with imports and a matching marker; not
ready without the marker; not ready when the marker names another Trackastra
version; and a test that `CELLPOSE_IMPORTS` contains neither module. *Break
it:* make the helper ignore the marker; the "no marker" case fails. *Review:*
a host bootstrapped before this change still runs Cellpose (the Cellpose
readiness helper is untouched).

**A4 — weights.** *Files:* `services/remote_bootstrap.py` (a step after
`install_cellpose_deps`), `pipeline/tracking.py`. Constants in
`pipeline/tracking.py`: `WEIGHTS_DIR = "~/.allwell-models/trackastra"`,
`MODELS = ("general_2d", "ctc")`. The bootstrap step runs, in the
`allwell-cellpose` env on the login node, `python -m pipeline.tracking
--fetch_weights`, which calls `Trackastra.from_pretrained(name, device="cpu",
download_dir=WEIGHTS_DIR)` for each model and prints the folder and each
model's weights hash. `pipeline.tracking.weights_path(model) -> Path` returns
the model's folder or raises `TrackingUnavailable("weights for <model> are
not on this host: run Bootstrap")` when it is missing or empty; the linking
function calls it **before** importing Trackastra and passes the folder as
`download_dir`, so a compute node never opens a socket. *Tests:* fast lane,
no Trackastra needed: `weights_path` raises with that sentence on an empty
temp folder (point `WEIGHTS_DIR` at it through an env var
`ALLWELL_TRACK_WEIGHTS`), and returns the folder when a file is in it; the
bootstrap's command list contains the fetch step after the Cellpose install
(assert on the composed script text, as the Cellpose step's tests do).
*Break it:* remove the emptiness check; the first test fails. *Review:* the
download happens only in `--fetch_weights`.

**A5 — self-test.** *File:* `pipeline/tracking.py`. `self_test(modes=
("greedy", "ilp")) -> dict`: build two 128 × 128 frames with six discs of
radius 6 at fixed positions, the second frame's discs moved by known offsets
of at most 5 px and **relabelled in a different order**, link on the CPU with
each mode, and require the exact pairing; return `{"greedy": "ok", "ilp":
"ok"}` or the error text per mode. `python -m pipeline.tracking --self_test`
prints one line per mode, writes the marker
`<env prefix>/.allwell_track_selftest` (JSON: result, Trackastra version,
time) only when both pass, and exits 0 or 1. The bootstrap runs it after A4
and prints its lines into the bootstrap log. *Tests:* one
`pytest.importorskip("trackastra")` test calling `self_test()` (skips in
every CI lane; say so in the PR body); fast-lane tests for the marker writer
(not written when a mode fails) and for the synthetic frames (the second
frame's label order differs from the first's, so a linker that pairs by label
value fails the pairing check: assert that pairing by label gives the wrong
answer on the fixture). *Break it:* make the marker written unconditionally.
*Review:* both modes run; the marker goes in the env's prefix, not the home
folder.

**A1 — real install.** On a host: bootstrap, then record in this row's notes
what `pip` changed in a real `allwell-cellpose` env (versions of numpy, torch,
scipy, scikit-image before and after) and the self-test's output. No code.
Needs a host; if none is available when the rest is done, leave it `todo`,
say so in the PR body, and do not mark it done from the scratch install of §3.

**A6 — stale paragraph.** *File:* `_Docs/Markdowns/ARCHITECTURE.md`, the
"Feature-stack dependencies" paragraph (near the remote requirements
description; it says `requirements-remote.txt` pins trackastra and btrack).
Rewrite it to say what is true: which file pins what, and which env each
serves. *Tests:* `scripts/test.sh tests/test_doc_version_sync.py`. *Review:*
no version literal, no "previously".

### 9.3 Tables, files and key (C, H) — `pipeline/track_tables.py`

All of this is pure and runs in the fast lane. Test file:
`tests/test_track_tables.py` unless a row names another.

**C7 — `derive_track_columns(links, well_timepoints) -> DataFrame`.**
Input: a link table (§9.1) and the well's ordered timepoint list. Output: the
input rows with `track_id, parent_track_id, root_track_id, generation,
track_n_cells, spans_movie` added. A cell's predecessor is the row with its
`fov`, `prev_timepoint` and `prev_nucleus_id`; a link naming a cell that is
not in the table is an error that names the cell. Rules: a cell continues
its predecessor's track when the predecessor has exactly one successor;
otherwise it starts a track, whose parent is the predecessor's track when
there is a predecessor. A link across a missing timepoint follows the same
rules. `track_id` is numbered from 1 in order of `(fov order, first
timepoint index, nucleus_id)`, across all fields of the well. Empty parent
is `<NA>`, not 0. `spans_movie` is true when the track's first and last
timepoints are its **field's** first and last. *Tests:* a hand-built table
with rows deliberately **not** in time or id order, containing: a simple
track; a division (two cells sharing a link) whose daughters divide again
(generation 2, `root_track_id` of the first ancestor); two fields that reuse
the same `nucleus_id`s **at the same timepoints** and hold **different
numbers of tracks, the larger first** (so per-field numbering collides and
is detected); the same `nucleus_id` at two different timepoints of one field
belonging to different tracks (so a link read without its timepoint picks the
wrong cell); a cell with no link (a track of one cell); a link that skips a
timepoint. Assert the exact `track_id` of named cells. Then change one link
and assert the ids on both sides of it change. *Break it:* number tracks per
field from 1 (the two-field case fails); and separately, resolve the
predecessor by `prev_nucleus_id` alone (the reused-id case fails). *Review:*
no Python loop over tracks that is quadratic; 400,000 rows take about a
second (a timing test with a bound of 10 s on 400,000 synthetic rows; §3
measured 0.7 s).

**C9 — corrected positions.** `add_positions(cells, centroids, drift)`:
`centroids` maps cell address to `(row, col)` (from the masks, by the step),
`drift` maps `(fov, timepoint)` to the integer `(dy, dx)` that was applied
(the record states the sign: corrected = centroid + shift). Writes `corrected_row_px`, `corrected_col_px` (centroid plus shift) and `step_px` (distance
to the track's previous cell; empty at a track's first cell). *Tests:* a
track standing still in image coordinates in a field that drifts 3 px a frame
must have `step_px` of 3; the same track with zero drift, 0. A step across a
skipped timepoint is still the distance between the two cells. *Break it:*
ignore `drift`; the first case gives 0 and fails.

**H1, H2, H3, C8 — `track_table(cells, *, field_shape_by_fov, gaps_by_fov,
edge_margin_px=15) -> DataFrame`.** One row per track with the columns of
§5.9. `start`: `first_frame` if the track's first timepoint is the field's
first; `born` if it has a parent track and that parent has two or more
daughters; `after_gap` if its first timepoint is the first after a recorded
gap; else `appeared`. `fate`: `divided` if it has two or more daughters;
`present_at_end` if its last timepoint is the field's last; `before_gap`;
`left_field` if its last `(corrected_row_px, corrected_col_px)`, with the drift removed
again so it is in image coordinates, is within `edge_margin_px` of an edge;
else `lost`. Precedence is that order. `n_cells` counts the track's cells;
`span_frames` is last well timepoint index minus first, plus one;
`cycle_frames` is `span_frames` only when `start == "born"` and
`fate == "divided"`. The table has no `well` column. `path_px` sums `step_px` over consecutive timepoints
only; `net_px` is first to last position; `mean_step_px`; `straightness` is
`net_px / path_px`, empty when `path_px` is 0. `mean_squared_displacement(
cells, max_lag) -> DataFrame` (`lag, msd_px2, n_tracks`), time-averaged
within each track and then averaged over tracks, pairs counted only when
exactly `lag` well timepoint indices apart, with no Python loop over tracks,
and `n_tracks` (how many tracks stand behind each lag) returned so the view
can show it. *Tests:* the
cases listed under "How the rows are proved" for H1 to H3 in §6, with exact
expected values; MSD on a track moving 1 px a frame in a straight line is
`lag²` exactly; a track with a skipped timepoint contributes no pair that
spans the skip. *Break it:* H1: drop the `left_field` branch (the edge
case becomes `lost`); H2: compute from `shape_centroid_*` instead of
`corrected_row_px/col_px` (the drifting field's numbers change); H3: fill
`cycle_frames` from length alone. *Review:* the per-track MSD loop of the
prototype is gone; counts of complete and incomplete cycles come from this
table and nowhere else.

**C1, C8, C10 — files.** `write_well_tracks(tracks_dir, well, links, table,
record) -> None` writes `<WELL>_links.csv.gz`, `<WELL>_tracks.csv.gz` and
`<WELL>_record.json`, the CSVs to a temporary name in the same folder
followed by `os.replace` and the record with
`util.json_write.write_json_atomic`, **the record last**. `read_links(path)`,
`read_table(path)`, `read_record(path)` read them back with fixed dtypes
(`fov`, `timepoint` and `prev_timepoint` as strings so `"001"` survives,
`nucleus_id` and the id columns as nullable integers). `RECORD_FORMAT_VERSION
= 1`; the record's version covers the two tables written with it. The
record's keys are those of §5.3, including `parameters` and `columns`;
`describe_columns()` returns the `columns` map and is the single place a
column's stored-or-derived flag, unit and sentence are written, used by the
writer and by G1's manual table. `read_record` raises
`TrackFormatTooNew(found, supported)` on a higher `format_version` and
`TrackFormatError` on anything unreadable. *Tests:* write then read gives
equal frames, including a field named `"001"`, an empty `parent_track_id`
and a link with an earlier `prev_timepoint`; kill the writer between files
(monkeypatch the record's write to raise) and assert the folder has no
record, so a reader treats the well as untracked; a record with
`format_version` 2 raises `TrackFormatTooNew`; every column of both tables
has an entry in `columns` and no entry names a column that is not written.
*Break it:* write the record first. *Review:* nothing writes a partial file
under its final name; neither CSV has a `well` column.

**C2 — the key.** `field_digests(out_zip_path, schema) -> dict[fov, str]`:
for each field, the first 20 hex characters of the SHA-256 of
`timepoint:CRC:file_size` joined over its `_labels` members in timepoint
order, read from `zipfile.ZipFile(...).infolist()` with no member opened
(the method of `pipeline/nanowell_identity.py::inputs_digest`). The member's
name is used only to find its field and timepoint, through the dataset's
schema exactly as the pipeline's own readers do (the helper
`find_image_groups_in_zip` uses; do not write a second parser), and is not
hashed. `frame_checksum(out_zip_path, fov, timepoint) -> str` returns one
frame's `CRC:size`, for edits (L1). `field_is_current(record, fov, digest,
provenance) -> bool` is the one comparison. Because it decides reuse,
register it: add `field_is_current` to
`tests/test_reuse_is_keyed_completely.py::REUSE_PRIMITIVES`, a
`REUSE_CONTRACTS` entry naming each key (the digest, mode, model, weights
hash, Trackastra version, drift) with the reason beside it, and the calling
function in `DECISION_SITES`. *Tests:* build a zip with real stored members;
mutate, one at a time, one member's bytes, the set of timepoints with the
remaining members untouched, the mode, the model, the weights hash, the
version, the drift flag, and require each to read as not current; a copy
made with `datasets.core.containers.copy_container_members` matches; **a
copy whose members were renamed to another well, as Merge plates does,
matches**; changing a field leaves another field's digest equal. *Break it:*
hash the member name too; the renamed-well case fails. And: drop the size
and CRC (hash timepoints only); the changed-bytes case fails. *Review:* no
member is decompressed.

**C11 — the plate block.** *Files:* `process_microscopy.py`
(`write_pipeline_info`) or the helper the nanowell block uses
(`merge_into_pipeline_info`, called from
`pipeline/nanowell_task.py::record_nanowell_info`; follow that precedent).
When the run asks for tracking, `pipeline_info.json` gains `"tracking":
{"format_version": 1, "mode", "model", "drift", "frame_interval_min"}`. It
states what the run asked for, not what succeeded; per-well outcome is the
record's. The block must survive a later run that does not track only if
`out/tracks/` still exists: read how `pipeline/sidecar.py` preserves blocks
across a rewrite and say in the row's notes which rule this block follows.
*Tests:* a run with tracking on writes the block with those values; a run
without it writes none; Review's `read_pipeline_info` returns it in `data`.
*Break it:* write the block unconditionally.

**F2 — node ids.** `node_id(timepoint_index, nucleus_id, base=NODE_ID_BASE)`,
`decode_node_id(node_id, base) -> (timepoint_index, nucleus_id)` with `base`
a required argument, and `check_ids_fit(max_nucleus_id, base)` raising
`TrackingRefused("field <fov> has a nucleus id of <n>, above the <base − 1>
an exported id can hold")`. `timepoint_index` is the well's (§9.1). *Tests:*
round trip at timepoint 0 and 500 with id 1 and 999,999; refusal at
1,000,000; a decode with base 10,000,000 of an id made with that base. *Break
it:* decode with the constant instead of the passed base.

### 9.4 The step (B) — `pipeline/tracking.py`

Trackastra cannot be imported in any CI lane. So the step is written as small
functions that take arrays or a graph, each tested without Trackastra, and one
function, `link_stack`, that calls it. Test file: `tests/test_track_step.py`.

**B1 — reading.** `read_field_stacks(in_zip, out_zip, *, schema, nuclear_token,
fov) -> FieldStacks` with `labels (T, Y, X) int32`, `images (T, Y, X)`,
`timepoints` (ordered tokens). Labels come from the field's `_labels` members
of `out_zip`; images from the nuclear-channel members of `in_zip`, grouped by
the pipeline's own grouping (`find_image_groups_in_zip`, the function
`process_well_zip_task` uses), never from the sibling folder. A timepoint
with labels and no raw image, or the reverse, or frames of differing shape,
makes the field `skipped` with the reason naming the file. Members that are
not images (`.DS_Store`, AppleDouble `._*`, directory entries) are ignored,
not judged (CLAUDE.md §7.1 #4). `field_memory_bytes(shape, dtype)` and a
refusal above a limit (`ALLWELL_TRACK_MAX_STACK_GB`, default 8), the message
giving the size. *Tests:* zips built by the test that also hold a
`.DS_Store`, a `._` sidecar and a directory entry; two fields with members
interleaved and timepoints out of name order; a field with one raw frame
missing reads as skipped with the file named. Assert pixel values of named
frames. *Break it:* sort timepoints lexically instead of with
`util.timepoint.sort_key`, on tokens `T2, T10`; the order test fails.

**B4 — gaps.** `well_timepoints(out_zip, schema) -> list` is the ordered
union of the timepoints of the well's fields; the step computes it itself
from the archive (the pipeline's `pipeline_info.json` is written after the
wells and, in a batched run, describes one batch, so it cannot be the
source). `split_at_gaps(field_timepoints, well_timepoints) -> list[list]`
returns the field's runs of consecutive well timepoints; each run is linked
on its own and the record's `gaps` lists the missing tokens. *Tests:* well
`T1..T6`, field missing `T4` gives `[T1..T3], [T5, T6]`; no link in the
resulting table joins `T3` to `T5`; a run of one timepoint yields tracks of
one cell; the cells after the gap have well timepoint indices 4 and 5, not 3
and 4. *Break it:* return one run; the no-link assertion fails.

**B2 — drift.** `estimate_drift(labels) -> ndarray (T, 2) int` by
`skimage.registration.phase_cross_correlation` of each frame's `labels > 0`
against the already-corrected previous frame; `apply_shift(a, dy, dx)` shifts
with zero fill and no interpolation. *Tests:* the case under "How the rows
are proved" in §6 (known integer shifts recovered exactly; the set of label
values unchanged; an image with a constant offset of 30,000 that the
estimator must not read). *Break it:* estimate from the image; the offset
case fails as the probe did.

**B5 — tiling.** `plan_tiles(labels, *, max_cells=400) -> TilePlan | None`
(None when no frame of the whole field exceeds `max_cells`); the grid grows
(1×2, 2×2, 2×3, …) until no tile's busiest frame exceeds `max_cells`; overlap
is `max(64, 3 × median nucleus diameter)` with diameter `2·sqrt(area/π)`.
`stitch(tile_graphs, plan) -> (edges, conflicts)`: an edge is kept from the
tile whose **core** contains the centroid of its earlier cell; a cell left
with two parents keeps the edge of higher weight and is counted. Nodes are
`(timepoint_index, nucleus_id)` in every tile. *Tests:* hand-built per-tile
graphs (plain `networkx`, no Trackastra): a cell walking across a tile
boundary yields one chain; an edge offered only by a non-owner tile is
dropped; two parents resolved by weight, with the tiles ordered so
"first tile wins" picks the other; `plan_tiles` on a synthetic stack of 1,000
cells returns a grid whose every tile is at or under 400. *Break it:* keep
edges from every tile; the dropped-edge case fails.

**B3, B7 — linking and mapping.** `link_stack(images, labels, *, mode, model)
-> networkx.DiGraph` is the only function that imports Trackastra
(`Trackastra.from_pretrained(model, device=<cuda if available else cpu>,
download_dir=weights_path(model))`, `model.track(images, labels, mode=mode)`;
it returns `(graph, masks)` or a graph, node attributes `time`, `label`,
`weight` on edges). `graph_to_links(graph, labels, timepoints, fov) ->
link table` maps each edge to `prev_nucleus_id` by the nodes' `time` and
`label`, and adds a row for **every** label present in `labels`, whether or
not it is in the graph. *Tests:* a synthetic graph whose node ids are
shuffled and whose labels are not in order (a mapper using node order gives
different ids); a graph omitting one cell that the masks hold must still
yield that cell's row with an empty link; a division. One
`importorskip("trackastra")` test runs `link_stack` on A5's frames. *Break
it:* build rows from graph nodes only; the omitted-cell case fails.

**B8 — the command.** `python -m pipeline.tracking --in_zip P --out_zip P
--tracks_dir P --well W --schema S --sep S --nuclear_token T --mode M
--model N [--no_drift] [--interval_min F]`, plus
`--self_test` and `--fetch_weights`. It prints `Well <W>: tracking field <i>
of <n>` before each field and `Well <W>: tracked <k> of <n> fields` at the
end; exits 0 when the record was written (even with failed fields), 2 on
`TrackingUnavailable` (weights or imports), 1 on anything else. A field
for which `field_is_current` holds against an existing record is skipped and
its rows carried from the existing files. *Tests:* run `main([...])` in-process with `link_stack`
monkeypatched to a nearest-centroid linker, on zips built by the test: the
three files exist and read back; the printed lines match the two patterns
exactly; a second run with nothing changed does not call the linker
(count the calls); `--self_test` with the linker patched to raise exits 1 and
writes no marker. *Break it:* always re-link; the call count test fails.

**B6 — manifest.** *File:* `services/remote_manifest.py`
(`_REQUIRED_REMOTE_FILES`). The three new `pipeline/` modules must be sent.
*Tests:* `tests/test_remote_manifest.py` and
`test_architecture_contracts.py::test_pipeline_is_self_sufficient` pass with
them; add an assertion naming the three files. *Break it:* remove one from
the manifest.

### 9.5 The remote run (D), the form (E), export (F1)

**D1 — the call.** *Files:* `pipeline/tracking_launch.py`,
`process_microscopy.py` (`process_well_zip_task`), `pipeline/cli_args.py`.
New flags: `--track <mode>` (absent means off), `--track_model`,
`--track_no_drift`, `--track_interval_min`, `--track_python`.
`track_finished_well(*, well, in_zip, out_zip, output_dir, options, log) ->
str` returns the status it recorded and never raises. It is called in
`process_well_zip_task` after the CSV and `<WELL>_out.zip` are written and
immediately before `record_well_settings`. It builds the B8 command with
`options.track_python`, runs it with `subprocess.Popen` (stdout and stderr
merged, each line passed to `log.info`), and waits. Nanowell wells
(`pipeline/nanowell_task.py`) never call it. *Tests:*
`tests/test_track_launch.py`: with `track_python` pointing at a stub
script that writes the three files and prints the progress lines, the files
exist **before** the seal (patch `seal_well_complete` to assert the record is
on disk when it is called); the argv is asserted in full; with tracking off
nothing is spawned (patch `Popen` to fail). *Break it:* move the call after
`seal_well_complete`; the ordering test fails. *Review:* the done line still
prints last; the hook adds no import of Torch to the pipeline.

**D2 — the interpreter.** *Files:* `services/remote_conda.py`
(`_conda_env_guard`), `services/remote_runner.py` (`_build_remote_argv`).
When the run asks for tracking the guard sets `AW_TRACK_PY` to
`<allwell-cellpose prefix>/bin/python` if `aw_track_env_ready` passes, else
to empty, and the argv carries `--track_python "$AW_TRACK_PY"`. In
`track_finished_well`, an empty or non-existent interpreter writes a record
whose every field is `skipped`, reason `the tracking environment is not
ready on this host (run Bootstrap)`, and logs one WARNING per run, not per
well. *Tests* (remote lane): `tests/test_remote_cellpose_env.py` pattern —
run the guard in bash against a stub conda and assert `AW_TRACK_PY` in both
cases; assert the launched command string contains `--track_python
"$AW_TRACK_PY"` only when tracking is on; the launch test: empty interpreter
gives the skipped record and the well is still sealed. *Break it:* fall back
to the pipeline's own interpreter when `AW_TRACK_PY` is empty.

**D3 — one at a time, whole or nothing.** The pipeline already has a
cross-process lock holder that imports `fcntl` lazily and does nothing where
it is missing (`pipeline/nanowell_tiles.py::_one_copy_at_a_time`). Move it to
a small shared module in `pipeline/` (say `pipeline/file_lock.py`,
`exclusive_file_lock(path)`), use it in both places, and never import `fcntl`
at module level, which would break importing the pipeline on Windows.
`track_finished_well` (a) calls `release_cellpose_gpu_cache()` first — today
it runs in the caller's `finally`, after the point where tracking is called,
so without this the worker's own Torch cache sits on the GPU beside the
linker; (b) holds the lock on `<output_dir>/.aw_tracking.lock` for the length
of the subprocess; (c) checks `_suspend.is_suspended()` after acquiring the
lock and again after the subprocess returns. When suspended it terminates
the subprocess if still running, removes any tracking files written for the
well in this call, and returns the status `suspended`;
`process_well_zip_task` then returns **without** calling
`record_well_settings` or `seal_well_complete`, exactly as its existing
suspend exits do, so the resumed run processes the well again. This discards
a segmented well's work on suspend; that is the price of never sealing a
well whose tracking was cut off, and the row's notes say so. *Tests:* **two
processes** (the real callers are `ProcessPoolExecutor` workers, and a
thread test proves nothing about `flock`) calling `track_finished_well` with
a stub that records its start and end times never overlap; a suspend raised
while the stub runs returns `suspended`, leaves no `_record.json`, and the
seal is not written; the GPU cache release is called before `Popen` (spy
both, assert the order). *Break it:* remove the lock; and separately, treat
a suspended subprocess as a failure (D7), which seals the well and fails the
no-seal assertion.

**D4 — progress.** *Files:* `services/pipeline_runner.py`
(`ProgressTracker.parse`, a regex beside `_RE_WELL_DONE_ID`),
`analyze/progress.py` (`_STAGE_PHASES`), `widgets/run_dashboard.py`
(`_STAGE_KEYS`, `_LABELS`, `_RAIL_REMOTE`, `_COMPUTED_STAGES`). The line
`Well <W>: tracking field <i> of <n>` emits `("stage", "tracking")` for that
well; the rail shows *Tracking* after *Process*, only for a run with tracking
on. `classify_log_line` leaves the lines at INFO. *Tests:* the parser on the
exact strings B8 prints (import the format string from `pipeline.tracking`
so the two cannot drift); the dashboard given a tracking stage event sets
that well's active stage (assert through `set_active_stage`'s effect, not
that a label exists); a run without tracking has no such rail entry. UI
appearance tests join `tests/_lanes.py::UI_LANE_FILES` only if they assert
geometry or colour. *Break it:* change the printed wording in the step; the
shared-format test fails.

**D5 — fetch and delete.** *Files:* `services/remote_fetch.py`
(`_fetch_one`), a helper beside `services/remote_fetch_nanowells.py`
(`fetch_track_files`, modelled on `fetch_nanowell_tables`),
`_per_well_remote_paths` / `well_files_to_delete`. Fetch
`tracks/<WELL>_{links.csv.gz,tracks.csv.gz,record.json,exchange.zip}` into the
local `out/tracks/`; a missing file is not an error (the well may be
untracked) but a record without its links file is reported as a WARNING.
*Tests* (remote lane, `tests/_fake_remote.py`): after a done line the four
files are local; in batched mode the delete command names them; a well with
no tracking files fetches cleanly. Use `offline_transport`; spawn no real
`rsync`. *Break it:* leave the files out of the delete list; the batched
test fails.

**D6 — resume and incremental.** Covered by B8's skip and D1's placement.
*Tests* (remote lane or stand-in cluster): a resumed run whose well files
are still on the host does not call the linker for an up-to-date field; an
incremental run that adds a timepoint to a well re-tracks it (the record's
timepoint list grows). *Break it:* make `field_is_current` always true.

**D7 — failure.** In `track_finished_well`, **when the run is not
suspended** (D3 decides that first): a non-zero exit, or a missing record
afterwards, writes a record with every field `failed` and the last lines of
the subprocess output as the reason, logs `WARNING Well <W>: tracking failed
— <reason>. Measurements are complete.`, and returns `failed`; the caller
seals the well. *Tests:* a stub that exits 1: the well is sealed, the
pipeline's exit code is 0, the run report lists the well as complete, the
WARNING line is logged once, the record says `failed`. *Break it:* let the
exception propagate. *Review:* `classify_log_line` must not paint a clean
run's tracking lines red; check a line containing the word "failed" in a
path.

**D8 — digest and command length.** *File:* `util/settings_digest.py`. The
parser's destinations must each be in `KEYED_ON` or `NOT_KEYED_ON`, and a
liveness test holds the two against the parser. Add all five tracking
destinations (`track`, `track_model`, `track_no_drift`, `track_interval_min`,
`track_python`) to `NOT_KEYED_ON`, each with its reason: measurements do not
depend on them, and keying on them would re-segment a plate to change how it
is linked. *Tests:* that liveness test passes; changing each tracking option
alone leaves the settings digest equal;
`tests/test_the_launch_command_survives_the_command_line.py` gains a case
with every tracking flag set. *Break it:* move `track` to `KEYED_ON`; the
digest-equal test fails.

**E1 — the form.** *Files:* `analyze/` — a card `k.card("Track cells")`
declared with `ControlSpec`s like `advanced_controls._REMOTE`; opts carried
by `analyze/form.py::_collect_run_options`; flags emitted by
`services/pipeline_service.py::build_pipeline_args`; refusal in
`analyze/run_problems.py::_run_problems`. Controls: *Track cells* (check),
*Linking* (`Greedy` default, `Greedy, no divisions`, `Optimised (ILP)`),
*Model* (`General 2D` default, `Cell Tracking Challenge`), *Correct stage
drift* (check, on), *Frame interval (min)* (text; prefilled from the
timepoint tokens when they parse as hours, and a note when spacing is
uneven). Disabled with the reason "Tracking runs on a remote host" when the
run target is local, and with "Nanowell runs are not tracked" in nanowell
mode. A run spec with tracking on and no remote is a run problem that blocks
the run. *Tests:* `tests/test_analyze_tracking.py` using `tests/_analyze_tab.py::tab`:
tick the real control on a remote target and assert the argv from
`_collect_run_spec` contains `--track greedy --track_model general_2d
--track_interval_min 30`; untick drift and assert `--track_no_drift`; switch
the target to local and assert the control is disabled with that sentence
and that a spec forced to carry tracking produces the run problem; nanowell
mode likewise. *Break it:* drop the flag mapping in `build_pipeline_args`.
*Review:* labels in sentence case; no menu button with two arrows.

**E2 — wells that will not be tracked.** When tracking is on, the run's
plan already knows which wells are finished and will be skipped
(`finished_here` / the remote preflight). The form's pre-run summary adds
"*n* wells are already analysed and will not be tracked. Tick Force to
re-run and track them." *Tests:* a plan with two finished wells yields that
sentence with 2; none finished yields no sentence; Force ticked yields none.
*Break it:* count all wells.

**F1 — export.** *File:* `pipeline/tracking.py` (`write_export`), using
`util/zip_write.py::atomic_zip`. `<WELL>_exchange.zip` holds, per field,
`<fov>/tracks.geff/…` written with `geff.write(graph, store, axis_names=["t",
"y", "x"], axis_types=["time", "space", "space"], zarr_format=2)` on a
`networkx.DiGraph` whose node ids are F2's and whose nodes carry `t, y, x,
nucleus_id, fov, timepoint`, and `<fov>/man_track.txt` (CTC: `track_id start
end parent`, 0 for no parent, in well timepoint indices, so a field with a
missing timepoint keeps the hole) and `<fov>/timepoints.txt` (the tokens, in
index order). The GEFF's metadata carries `node_id_base` and the tokens. No mask is copied.
`ctc_rows(table)` is pure. *Tests:* `ctc_rows` on C7's fixture, exact lines;
an `importorskip("geff")` test that writes and reads back and recovers every
cell address from the node ids (skips in CI; say so). *Break it:* write
`track_id`s as node ids.

**E3 — the form's hook.** *Depends on:* E1. *Files:*
`analyze/tracking_hook.py` (new; copy the shape of
`analyze/nanowell_hook.py`: `FEATURE = "Tracking"`, `NoTrackingSection`,
`tracking_in_build()`, `tracking_section_mixin()`),
`analyze/tracking_section.py` (the real `AnalyzeTrackingSectionMixin`, which
is where E1 and E2 put their controls), and `analyze/form.py`, which binds
`AnalyzeTrackingSectionMixin = tracking_section_mixin()` beside the line that
does the same for the nanowell section and lists it among the form's bases. The four methods and their signatures are
in §5.11 point 5. `_tracking_option_values()` is the only source of the
`track*` run options, so a stand-in returning `{}` yields an argv with no
`--track` flag. *Tests:* `tests/test_track_form_removable.py`, modelled test
for test on `tests/test_nanowell_removable.py`: the stand-in offers each
method with the real section's signature (compared with `inspect.signature`);
no module under `analyze/` other than the hook imports
`analyze.tracking_section`; the hook returns the stand-in for the `thin`
profile and for a blocked import, and the real mixin otherwise; and the real
`AnalyzeTab` built with the stand-in opens, collects a run spec for a remote
target, and its argv contains no element starting `--track`. *Break it:*
import `analyze.tracking_section` from `analyze/run_spec.py`; the second test
names it.

### 9.6 Review: the join, time and units (C3–C6, H4)

**C3, C4 — the store and the projector.** *Files:*
`review/data/track_store.py`, `review/data/track_join.py`,
`review/features/registry.py::_register_cache_projectors`.

`track_store.load_well_tracks(out_dir, well) -> WellTracks` does everything
once: finds `out/tracks/<WELL>_record.json`; reads the record (a
`TrackFormatTooNew` becomes state `unreadable` with "made by a newer
All-Well", any other read error `unreadable` with the error); reads the
links; computes `field_digests` from `<WELL>_out.zip` when it is present and
drops the rows of every field whose digest differs (those fields are
`stale`); applies edits (L2); derives the columns; builds the per-track
table. `WellTracks` holds `links` (with derived columns), `table`, and
`state`: per field `tracked | stale | unverified`, the well-level
`untracked | unreadable` with its reason, and the edit counts. An absent
archive makes every field `unverified`, and the rows are kept. The result is
memoised in a module-level dict keyed on `(out_dir, well)` and invalidated
when the size or modification time of any file it read (record, links,
edits, out zip) changes; bound the memo by total rows with the same budget
idea as `review/data/row_cache.py`.

`track_join.apply_tracks_to_cache(ctx, label) -> None` — a projector takes
`(ctx, label)` and mutates `ctx.state.dataset.cache[label]` in place (read
`review/data/cache_projectors.py` and
`field_exclusions.apply_field_exclusions_to_cache`). It calls
`load_well_tracks` and assigns the track columns onto the frame by
`(fov, timepoint, nucleus_id)`: a left join that never changes the frame's
row count or order; cells with no row get empty values. Registered with
`columns=lambda ctx, label: ()`: the declaration is a callable naming the
numeric columns the projector needs beyond the identity columns, and this
one needs none. Stale, unverified and unreadable wells are reported once per
load through `ctx.notify`, in the manner of
`load_controller._report_incomplete_wells`.

*Tests:* `tests/test_tracking_join.py`: a dataset from J13 loaded through
`tests/_minimal_shell.py::load_dataset` has the columns with the exact
`track_id` of a named cell, on the lazy path (`get_rows`) **and** after a
second open that hits the parquet cache; the frame's length is unchanged
when the links file lacks a row; change one `_labels` member of one field
and that field's cells have empty track columns while the well's other
field keeps its ids, and the state names the stale field; delete the out
zip and the columns are present with state `unverified`; a record with a
higher `format_version` gives `unreadable` with that sentence; calling
`load_well_tracks` twice reads the files once (spy the reader), and touching
the edits file makes the next call read again; `tests/test_narrow_rows.py`
still narrows with the projector registered. J13's two fields reuse the
same `nucleus_id`s at the same timepoints, so *Break it:* join on
`(timepoint, nucleus_id)` without `fov`; the named-cell assertion fails with
the other field's id. *Review:* nothing is written into the parquet cache;
neither module imports the Tracking feature; the projector does no file
I/O of its own.

**C5 — frame interval.** `review/domain/track_time.py::frame_interval(
timepoint_hours, started_at, recorded_min) -> Interval(hours, source,
uneven)`: from `timepoint_hours` when every timepoint has one (the median
step; `uneven` when any step differs from it by more than 10%); else from
the acquisition record's `started_at`; else from the record's
`frame_interval_min`; else none. *Tests:* each source in turn, with the
earlier ones absent; steps `0, 0.5, 1.0, 4.0` are uneven; no source gives
`None` and the page then uses frames. *Break it:* use the mean step.

**H4 — units.** `review/features/tracking/units_compute.py`: `Units(length,
time)` built from the acquisition record's `pixel_size_um`
(`util.acquisition_record.read_record`) and C5; `to_display(table, units)`
converts the per-track columns and returns the axis labels (`Speed (µm/h)`,
or `Speed (px/frame)`). Non-square pixels (x ≠ y) fall back to pixels with a
note. *Tests:* with both known, a 10 px step at 0.5 µm/px and 0.5 h is
10 µm/h with that label; with pixel size missing the label says `px/h`;
neither, `px/frame`. *Break it:* always label µm.

**C6 — Datasets tools.** *Files:* `datasets/core/track_files.py`
(`has_track_files(out_dir, well)`, `carry_track_files(src_out, dest_out,
well_map)`, with the signature and behaviour of
`datasets/core/nanowell_tables.py::carry_nanowell_tables`: both wells
canonical, the record's `well` rewritten to the destination well, a source
well the map does not name not carried). It carries the links, the tracks
table, the record, the exchange archive **and the edits file**; it never
carries `out/.aw_roundtrip/`. Called from `merge_plates/apply.py` (carry;
the digests still match because member names are not hashed),
`subset/apply.py::_copy_one_well` (carry only when the well keeps all its
fields and timepoints, else log "<WELL>: tracks not carried, the subset
changes its timepoints or fields"), `concatenate/apply.py` (log "<WELL>:
tracks not carried, concatenation makes a new movie"),
`validate/validate_compute.py::_scan_one_well` (report state; no repair).
*Tests:* one per tool on J13's dataset through each tool's entry point:
files present or absent as specified, the log sentence asserted exactly;
for Merge plates **with a well renamed**, the carried well loads through
`load_well_tracks` as `tracked`, not stale, and its record names the new
well. *Break it:* carry unconditionally in Subset; a timepoint subset then
has tracks, and the test fails.

### 9.7 The Tracking page (J) — `review/features/tracking/`

The visual design, with renders, is `_Docs/design/tracking/DESIGN.md` (row
U1). Where it and §5.9 disagree about appearance, the design document wins;
where they disagree about what is computed, §5.9 wins and the disagreement
is reported.

Package files (names follow ARCHITECTURE §3's suffix table): `state.py`
(`TrackingState` dataclass with `to_config`/`from_config`), `controls.py`
(`TrackingStore`, `SPECS` of `ControlSpec`, as `spatial/controls.py`),
`tab_view.py` (`build_tracking_tab(ctx)`), `controller.py` (hooks:
`tr_on_activate`, `tr_on_dataset_loaded`, `tr_on_selection_changed`,
`tr_on_channel_changed`, `tr_recompute`, `tracking_empty_reason`),
`collect.py` (Qt-free data collection), one `<view>_compute.py` per view,
`renderer.py` (pure matplotlib), `view_state_io.py`, `_style_facets.py`,
`viewer_view.py` and `film_compute.py` (K), `units_compute.py` (H4), and the
round-trip files of §9.9.

**J13 — the test dataset (do this first).** *File:*
`tests/fixtures/tracked_dataset.py::build_tracked_dataset(dest, *, wells=("A01",
"A02", "B01"), fovs=("001", "002"), n_timepoints=12, stale=(), untracked=(),
with_images=False)`. Builds on `tests/fixtures/mini_dataset.py` /
`dataset_builder.py` for the per-cell CSVs and zips, and writes
`out/tracks/` **with `pipeline.track_tables.write_well_tracks`** from a
hand-built link table whose shape is documented in the module docstring: per
field, one whole-movie track, one division at a known timepoint whose
daughters divide again, one track that leaves at the edge, one lost
mid-field, one single-frame cell, and one field with a gap. Values of one
measurement column are assigned so that track means differ by a known
amount, and `A02` has ten times the tracks of `A01` with a different value
(for J9). `with_images=True` writes real small TIFs into the zips so the
viewer can load crops. A `tracked_dataset` fixture in `tests/conftest.py`
uses `_scratch_dir`, never `tmp_path` in an autouse fixture. *Tests:* the
builder's own test asserts the documented counts by reading the files back.

**J1 — the page exists.** *Files:* the package; `review/features/registry.py`
(lazy helpers and one `FeatureDescriptor(name="Tracking", group="Assays",
on_phone=True, icon=<an icon that exists in assets/icons>, lazy_only=True,
per_well_selection=True, states=(StateSpec("tracking", …),), build=…,
on_activate=…, on_dataset_loaded=…, on_selection_changed=…,
on_channel_changed=…, redraw=…, view_state_io=…, style_facets=…,
services={"tracking.show_track": …})`). `build_tracking_tab` follows
`spatial/tab_view.py::build_spatial_tab` step for step: `Binder(store)`,
`render_band`, `build_plot_save_menu(…, data_cb=…, cells_cb=…)` (`cells_cb`
is required), `make_style_button`, `finish_band`, `PlotCard`,
`apply_plot_card_decorators(ctx, card, "Tracking")`,
`wrap_with_empty_state(reason=tracking_empty_reason)`; canvases through
`widgets.canvas.make_canvas`. *Tests:* `tests/test_tracking_page.py`: build
through `tests/_minimal_shell.py::build_page(qtbot, "Tracking",
tracked_dataset)` — the registry's real hook, not `build_tracking_tab`
called directly — and assert the figure has drawn the Traces view's lines
for the selected well. The page also passes
`test_app_smoke.py::test_no_tab_builder_raised_while_draining` (slow lane;
run that one file with `-m ""`). *Break it:* raise inside
`build_tracking_tab`; the page test fails (and so does the smoke test).

**J2 — rosters.** Add Tracking, or a written exemption at the roster, to
each of: `review/core/app_state.py::_FEATURE_STATE_OWNERS`
(`"tracking": "Tracking"`); `review/core/plot_style.py::_FIG_PREF_KEY_MAP`
(`("_tr_fig", "tracking")`); `review/core/selection_controller.py::
_EXTRA_REP_MIRROR_TABS` and `_GROUP_EDIT_FOLLOWERS`;
`review/core/plot_card_actions.py::_CARDS` (`("_tr_card", "tracking.png")`);
`review/features/export/properties_view.py::_FIGURE_OWNING_FEATURES`;
`review/features/export/style.py`'s scope mapping (`"tracking": ("_tr_fig",
"_tr_canvas", "tracking_figure")`); `ui/help_topics.py::SECTION_BY_PAGE`
(the README heading G1 adds); `scripts/profile_build.py::
README_SECTION_FEATURES`; `profiles/full.toml` (`[[feature]]` with `paths =
[…]` listing every path in §5.11's first table, `tests =
["tests/test_tracking_*.py"]` only, and a comment above it saying what stays
in every build and why, as the Nanowells entry does; the
`tests/test_track_*.py` files test code that stays, §5.11); `tests/_spec_pages.py::
SPEC_PAGES`; `tests/visual/render_views.py`. *Tests:* the existing roster
guards (`test_feature_slice_names.py`, `test_figure_pref_keys.py`,
`test_properties_panel_redraws.py`, `test_properties_panel_keys.py`,
`test_feature_removal.py`, `test_feature_profile.py`,
`test_a_page_has_the_three_fixed_actions.py`,
`test_labels_are_sentence_case.py`) pass with Tracking present, and
`test_feature_removal.py` passes with it removed. Add one test,
`tests/test_tracking_is_wired_everywhere.py`, that walks those rosters for
the name and fails naming the roster that lacks it. *Break it:* delete the
`_CARDS` entry; the new test names `_CARDS`.

**J3 — states.** `tracking_empty_reason(ctx) -> str | None` returns, in
order: no dataset; "This dataset has no tracks. Tracks are made by a remote
run with Track cells ticked." when no selected well is tracked; "The tracks
for <wells> were made for different segmentation masks and are not shown.
Re-run tracking." when all selected are stale. When some selected wells are
tracked and some are not, the figure is drawn and its caption ends
"*k* of *n* selected wells have no usable tracks: <wells>." (exact wording
from DESIGN.md if it differs). *Tests:* `build_tracked_dataset(untracked=…,
stale=…)` in each combination; assert the sentence, and for the partial case
assert the caption text on the figure and that the excluded well's tracks
are not in the drawn data. *Break it:* drop the caption clause.

**J4 — Traces.** `traces_compute.py::collect_traces(frames_by_well, *,
column, x_mode ("time" | "since_birth"), min_frames, whole_movie_only,
born_only, max_lines, seed) -> TracesData` with per-track `(x, y)` arrays
keyed `(well, track_id)`, per-well mean curves, per-group mean-of-wells
curves, and counts `n_tracks, n_drawn, n_filtered_short, n_filtered_other`.
`since_birth` uses each track's first timepoint index and only tracks whose
`start` is `born`. Sampling above `max_lines` is seeded and stable for a
given selection; means use every track. `collect.py` reads rows one well at
a time through `review.data.data_loading.get_rows` off the GUI thread
(`core.worker_bridge.run_off_thread`). *Tests:* pure: exact `(x, y)` of a
named track in both x modes; the group curve equals the mean of the two
wells' curves, not of the pooled tracks (J9's fixture); `max_lines=3` on ten
tracks draws three, the same three twice, and the counts say 3 of 10; a
filter's count equals the tracks it removed. Page: the renderer drew one
line per returned track (assert line data). *Break it:* align
`since_birth` on the track's first row in the frame instead of its first
timepoint, on a frame that is not time-sorted.

**J5 — Lineage.** `lineage_compute.py::layout_lineage(table, root_track_id)
-> LineageLayout` with, per track, `y` (leaf order by depth-first walk,
parents centred over daughters), `x0, x1` (first and last timepoint) and the
fork connectors. Colour values per cell come from the chosen column. A
lineage with more leaves than a limit is drawn compressed with a note, per
DESIGN.md. *Tests:* J13's two-generation lineage: exact leaf order, parent
`y` equal to the mean of its daughters', fork at the division timepoint.
*Break it:* assign `y` in track-id order.

**J6 — Divisions.** `divisions_compute.py`: `cycle_lengths(table, units) ->
per-well arrays`, `divisions_over_time(table, cells) -> per-well cumulative
divisions per starting cell`, `fraction_divided(table) -> per-well`, and
`cycle_counts(table) -> (n_complete, n_born)`. The caption reads
"*n* complete cycles of *m* cells born" and, when `n < m/2`, "Most cycles
were cut off by the end of the movie, so these lengths are biased short."
*Tests:* exact values on J13; the bias sentence appears at 1 of 4 and not at
3 of 4; a well with no complete cycle is drawn as "no complete cycle", never
as zero (CLAUDE.md §7 #3). *Break it:* include tracks present at the first
frame in cycle lengths.

**J7 — Motility.** `motility_compute.py` wraps H2 for the selection: per-well
medians of speed and straightness, MSD per group as the mean of wells' MSD
curves, and origin-centred paths (sampled as Traces). Tracks under
`min_frames` are excluded from MSD and counted in the caption. *Tests:*
exact values on a straight-line and a stationary track; the caption count.
*Break it:* pool tracks across wells for the group curve.

**J8 — Table.** A sortable table of the per-track table in display units for
the selection, through the app's existing table widget for such views (find
the one Nanowells' or Stats' table view uses; do not build a new widget).
Save ▸ Data writes exactly those rows as CSV through the helper the other
pages use. *Tests:* export to a temp file and read it back: row count equals
tracks in the selection, values in display units with unit-bearing headers.
*Break it:* export the unconverted table.

**J9 — the well is the unit.** Enforced in each `*_compute.py` by taking
group values over per-well values. *Tests:* the J13 `A01`/`A02` case in
Traces, Divisions and Motility: the drawn group value equals the mean of the
two wells' values and differs from the pooled value by a stated amount.
*Break it:* pool in any one of the three.

**J10 — picking and Saved Plots.** A pick on a Traces line, Lineage branch,
Motility path or Table row sets `state.focus = (well, track_id)`, emits one
bus event, and every view highlights it. `view_state_io.py`
(`snapshot_tracking`, `apply_tracking`, `reset_tracking`, as Scatter's)
carries view, column, x mode, filters, focus. *Tests:* fire a real
matplotlib pick event on the canvas of the built page and assert the state
and that the Lineage view's root changed; snapshot, reset, apply, and assert
every field came back. *Break it:* leave `focus` out of the snapshot.

**J11 — style.** Every redraw ends with
`core.plot_style.apply_export_style_to_current(ctx, fig, canvas)`;
`_style_facets.py` as Spatial's. *Tests:* the properties-panel tests named
in J2, plus one that toggles a Properties option and asserts the Tracking
figure changed. *Break it:* remove the call.

**J12 — phone and every-page.** Declare the phone form where built
(`widgets.form_registry.declare`); the viewer goes below the figure on a
phone. Add a `"tracked"` dataset to `tests/_page_datasets.py::DATASETS`
built by J13 with images, and a `prepare` step that focuses a track so the
viewer is on screen; untracked datasets list Tracking in the `EMPTY` dict of
`tests/test_every_page_renders.py`. Add
`tests/test_tracking_fits_a_phone.py` for what appears only after a press:
the viewer panel, the Controls sheet, the corrections summary (CLAUDE.md
§7.10). *Run:* `scripts/test.sh tests/test_every_page_renders.py -m ""`
locally (about 19 minutes; it never runs in CI) and say so in the PR body.
*Break it:* give a control a fixed width of 300 px; the phone test fails.

**J14 — removable.** *Depends on:* J1, J2, C3, E3, J13. *Files:*
`tests/test_feature_removal.py` (add `("tracking", "Tracking")` to
`test_app_tolerates_feature_deletion`'s parameters),
`tests/test_feature_profile.py` (`"Tracking"` joins the thin build's dropped
list), `review/features/registry.py::_register_cache_projectors` (the
conditional registration of §5.11 point 2), and a new
`tests/test_track_feature_removable.py` — named `test_track_`, not
`test_tracking_`, so that a build without the feature still runs it. The new
file reads the `Tracking` entry's `paths` from `profiles/full.toml` (never a
second list) and holds four things:

1. *Nothing that stays imports what goes.* Using `tests/_repo_scan`, every
   module outside those paths is parsed and none imports a module inside
   them, at any nesting, except `review/features/registry.py` (lazily, by
   string) and `analyze/tracking_hook.py` (inside its `try`). The failure
   names the importer and the line.
2. *Deleted from disk.* With a `sys.meta_path` blocker raising
   `ModuleNotFoundError` for **every** module under those paths (the
   existing blocker covers only `review.features.<pkg>`, which would leave
   the join and the form section importable) and the descriptor pruned,
   build a real `ReviewApp`, load J13's tracked dataset, run
   `test_feature_removal._exercise`, and assert: no `Tracking` feature; the
   loaded frame has none of the track columns (`track_id`, `root_track_id`,
   `track_edited` and the rest of §5.3's list); the `tracking.show_track`
   service is absent and Scatter's viewer has no *Show track* button; the
   dataset's `out/tracks/` files are byte-identical afterwards. This is a
   full-app test (`loaded_app`-style), so it is `slow` and runs with
   `scripts/test.sh tests/test_track_feature_removable.py -m ""`.
3. *Profiled out.* The same assertions under a `Profile` whose features
   omit `Tracking`, with nothing blocked, so the gate is the profile and not
   the missing files.
4. *Present.* With the full profile the same dataset does carry the track
   columns and the service, so the assertions above are not passing on an
   empty fixture (CLAUDE.md §7.8 rule 2).

*Break it:* (a) register the track projector unconditionally; case 2 fails
on the import blocker. (b) import `review.data.track_store` from
`datasets/validate/validate_compute.py`; case 1 names it. (c) build the
*Show track* button without asking for the service; case 2 fails.

### 9.8 The track viewer (K)

**K1 — the viewer.** `film_compute.py` (Qt-free): `track_cells(frame,
track_id) -> list[CellAddress]` in timepoint order with gaps as `None`
entries; `crop_window(boxes, pad) -> (h, w)` from the largest bounding box;
`centred_crop(image, centre_rc, size)` (zero-filled at the image edge);
`shared_window(crops) -> (lo, hi)` using the percentile rule
`review.data.cell_crop.display_window` uses. `viewer_view.py::TrackViewer(
QWidget)`: scrubber (`QSlider`), play/step buttons, current-frame label,
filmstrip, channel and source dropdowns as `ScatterCellViewer` has. *Tests:*
pure: every crop of a track has the same shape; the cell's centroid is the
centre pixel; a cell at the image corner is zero-padded, not shifted;
`shared_window` is one pair. Widget: setting the scrubber to frame *k* shows
frame *k*'s crop (assert the pixmap came from that frame's array via a spy
on the composing function). *Break it:* use a per-frame window.

**K2 — family and gaps.** Buttons *Parent* (enabled when the track has one)
and *Daughter 1* / *Daughter 2* (enabled at a divided track) switch the
viewer to that track; a `None` entry renders the placeholder "No image at
<timepoint>". *Tests:* on J13's lineage, pressing the real button changes
`state.focus` to the expected `track_id`; the gap field shows the
placeholder text at the right index. *Break it:* enable *Parent* always.

**K3 — in and out.** *Open in Segmentation* calls
`ctx.features.query("image_browser.show_cell", ctx, well, fov, tp, str(nid),
default=False)` for the current frame and sets a status line when it returns
falsy. The descriptor's `"tracking.show_track"` service takes `(ctx, well,
fov, tp, nucleus_id)`, resolves the cell's `track_id` from the joined frame,
activates the page and focuses the track. `review/features/scatter/
cell_viewer_view.py` gains a *Show track* button, visible only when
`ctx.features.service("tracking.show_track")` is not None and the cell has a
`track_id`. *Tests:* press each real button with the service spied and
assert the arguments; with the Tracking feature removed from the registry
the Scatter button is absent and Scatter's viewer still builds. *Break it:*
pass the first frame's timepoint instead of the current one.

**K4 — loading.** Crops load through `review.data.cell_crop.load_cell` on
`core.worker_bridge.run_off_thread`, current frame first, then outward,
into an LRU of bounded size keyed `(well, fov, tp, nucleus_id, channel,
source)`, with a request counter as `ScatterCellViewer.reload` has. A
`CellCrops.problem` or `missing` sentence is shown in place of the frame.
*Tests:* start a load, focus another track before it returns, deliver the
first result, and assert nothing of the first track is painted; a dataset
without images shows the loader's sentence. *Break it:* drop the request
check.

**K5 — linked.** Moving the scrubber draws a marker at that timepoint on
the focused line in Traces; a pick on the focused line sets the scrubber.
*Tests:* drive the real slider and assert the marker's x data; fire a pick
at a known timepoint and assert the slider value. *Break it:* connect only
one direction.

### 9.9 Corrections with Motile Tracker (L)

**L1 — edits.** *Files:* `review/domain/track_edits.py` (pure) and
`review/persistence/track_edits.py` (the file). `EDITS_FORMAT_VERSION = 1`.
File: `{"format_version": 1, "ops": [{"op": "cut", "cell": [fov, tp, nid],
"frames": {tp: "crc:size"}}, {"op": "link", "parent": […], "child": […],
"frames": {…}}, {"op": "delete", "cell": […], "frames": {…}}]}`, where
`frames` holds the checksum (`pipeline.track_tables.frame_checksum`) of each
frame an addressed cell is in. Persistence: `read_edits(out_dir, well)`,
`write_edits(out_dir, well, edits)` with `write_json_atomic`,
`append_ops(out_dir, well, ops)`. Decide, and write the decision at the
site, whether the file joins `review/persistence/provenance.py::STORED_AT`,
the persistence registry and `reset_scopes.py`; it is per-well data inside
the dataset like `cell_overrides.json`, so follow what that file does in
each of the three. Domain: `apply_edits(links, edits, frame_checksums) ->
(links, report)` where `report` has `applied`, `not_applicable` (each op and
why), `stale` (ops whose frames changed), `unknown` (ops with an `op` this
version does not know: counted, never an error), and the set of touched
cells. `cut` clears the child's link; `link` sets `prev_timepoint` and
`prev_nucleus_id`, after checking both cells exist, are in one field, and
the parent's timepoint is earlier; `delete` removes the cell's row and
clears the link of any cell that pointed to it. A `link` whose parent would
then have three successors is not applicable. *Tests:*
`tests/test_tracking_edits.py`: each op on a small table with exact resulting
links; ops applied in order (cut then link to the same child ends linked);
each not-applicable case reported with its reason and leaving the table
unchanged; an op whose frame checksum differs is `stale` while another op in
the same file, on an unchanged frame, applies; an op `{"op": "annotate", …}`
is counted `unknown` and nothing else changes; a round trip through the
file. *Break it:* apply ops in reverse order; and separately, compare one
whole-well digest instead of per-op frames (the mixed stale-and-applied case
fails).

**L2 — applying them.** In `track_store.load_well_tracks` (C3): when
`<WELL>_edits.json` exists, apply it with the current frame checksums,
re-derive with `derive_track_columns`, set `track_edited` true on every cell
of a track that contains a touched cell, and build the per-track table from
the result; the state gains `edits_applied`, `edits_not_applicable`,
`edits_stale`, `edits_unknown`. The page, the viewer and the projector all
read `WellTracks`, so none of them can see the uncorrected table. *Tests:*
J13 plus an edits file that cuts one named link: the two halves have
different `track_id`s, both are `track_edited`, an untouched track is not,
and `WellTracks.table` has one more track than the step's file; an op on a
frame whose image was changed is counted stale and not applied; one
inapplicable op is counted. *Break it:* build `WellTracks.table` from the
step's file when edits exist.

**L3 — the bundle.** *File:* `review/features/tracking/bundle_compute.py`
(Qt-free; `tifffile`, numpy, pandas). `write_bundle(dest, *, well, fov,
labels, images, well_timepoints, links, frame_checksums) -> None` writes the four files
of §5.8 and nothing else; `read_returned(dest) -> (links, labels) | None`
returns None until `returned/done.json` exists. Labels and images are read
with the Review-side frame loaders (`review.data.frame_load`), one frame at
a time. *Tests:* write a bundle from J13 (with images) and assert
`links.csv`'s `node_id` and `parent_node_id` for a named cell, the stacks'
shapes and a pixel of each, and `bundle.json`'s contents. The stacks have
one frame per **well** timepoint; a timepoint the field lacks is an all-zero
frame, so the stack index is the timepoint index; `read_returned`
is None without `done.json`. *Break it:* write `track_id` as `node_id`.

**L4 — the launcher.** *File:* `review/features/tracking/_motile_launcher.py`,
a script run **by path** with Motile Tracker's Python, importing nothing
from All-Well. Its docstring says so and that the app never imports it. The
calls below were run against Motile Tracker 5.0.1 and funtracks 2.2.1 (§3):

```python
viewer = napari.Viewer()
StartupWidget(viewer, mode="editing")           # motile_tracker.application_menus.main_app
viewer.add_image(tifffile.imread(bundle / "nuclear.tif"), name="nuclear")
tracks = import_from_geff(                       # funtracks.import_export
    geff_dir, node_name_map={"time": "t", "pos": ["y", "x"], "seg_id": "nucleus_id"},
    segmentation_path=bundle / "labels.tif")
tv = TracksViewer.get_instance(viewer)           # motile_tracker.data_views.views_coordinator.tracks_viewer
tv.tracks_list.add_tracks(tracks, name)
button = QPushButton("Send back to All-Well")    # qtpy
viewer.window.add_dock_widget(button, name="All-Well", area="bottom")
# on click:
export_to_geff(tv.tracks, out_dir, seg_relabel=None, save_segmentation=True,
               seg_file_format="tiff", overwrite=True)
napari.run()
```

Around them the script (a) builds `geff_dir` from `links.csv` with
`geff.write` on a `networkx.DiGraph` (node id = `node_id`; attributes `t, y,
x, nucleus_id`), in a temporary folder; (b) on click, reads the exported
GEFF's nodes and edges back into `returned/links.csv`
(`node_id, t, parent_node_id`) and copies the exported segmentation to
`returned/labels.tif`, then writes `returned/done.json` last; (c) with
`--self-check`, performs load, one edit and send-back without user input
and exits, printing counts — the mode the proof below uses. `tv.tracks.graph`
is not a `networkx` graph (it has `node_ids()` / `edge_ids()`, not
`number_of_nodes()`). *Tests:* the pure helpers in the script (CSV to graph
description, graph description to CSV) are importable without napari
(imports of `napari`, `funtracks`, `motile_tracker`, `geff`, `qtpy` inside
`main`) and are tested in the fast lane on a hand-built table, including a
division and a link that skips a timepoint. The window itself cannot run in
any lane; its proof is manual and recorded in this row's notes: in an env
with `motile-tracker==5.0.1`, on a display (`xvfb-run` with
`LIBGL_ALWAYS_SOFTWARE=1` works; the offscreen platform has no OpenGL and
fails), run `python _motile_launcher.py <bundle> --self-check` on a bundle
L3 wrote and confirm `returned/links.csv` has one link fewer than was sent.
*Break it:* for the helpers, drop `parent_node_id` for skipped-timepoint
links. *Review:* the script imports nothing first-party; every guard that
scans the tree still passes with it present (`test_first_party_imports_resolve`,
`test_no_unbound_names`).

**L5 — finding Motile Tracker.** A setting `tracking/motile_python` in
`core/app_settings.py`'s store; `review/features/tracking/_motile_env.py::
check_motile_python(path) -> (ok, message)` runs `<path> -c "import
motile_tracker, funtracks, geff; print(motile_tracker.__version__)"` with a
timeout, off the GUI thread. The page's *Correct tracks…* button is enabled
only after a passing check; otherwise its tooltip and a line beside it say
"Motile Tracker is not set up. Choose its Python in Settings ▸ Tracking."
*Tests:* `check_motile_python` against a stub script that exits 0, exits 1,
and hangs (timeout), asserting each message; the button's enabled state and
sentence in each case. No test spawns a real interpreter other than the
stub. *Break it:* treat a timeout as ok.

**L6 — sending.** `_roundtrip_controller.py::send_field(ctx, well, fov)`:
writes the bundle (off the GUI thread) into
`<dataset>/out/.aw_roundtrip/<WELL>_<fov>/` (cleared first; a hidden working
folder that no Datasets tool carries), then
`subprocess.Popen([motile_python, launcher_path, bundle_dir])` detached, and
starts watching (L7). The app stays usable. One round trip per field at a
time; a second press while one is open says so. *Tests:* with `Popen`
spied: the argv is `[python, <path ending _motile_launcher.py>, <bundle>]`,
the bundle exists when it is called, and nothing was spawned when the check
of L5 fails. *Break it:* spawn before the bundle is written.

**L7 — coming back.** `roundtrip_compute.py::compare(sent_links,
returned_links, sent_labels, returned_labels) -> Comparison` with
`links_removed`, `links_added`, `cells_deleted`, `cells_changed` (mask
differs), `cells_added` (ids naming no sent cell), each as cell addresses;
`to_ops(comparison) -> list` gives `cut`, `link`, `delete` ops only. A
`QTimer` (not a thread) polls for `returned/done.json`; on arrival the page
shows a summary panel ("3 links removed, 2 added, 1 cell deleted; 1 cell's
outline changed and 1 cell was added — these are not imported") with
*Apply* and *Discard*. Nothing is written until *Apply*, which appends the
ops to the edits file and reloads the well's tracks. *Tests:* `compare` on
hand-built tables for each category, with exact addresses; a returned graph
identical to the sent one yields no ops (in particular, cells the tracker
left unlinked must not read as deletions — the defect the prototype hit);
the panel: deliver a returned folder, assert the summary text, press
*Discard* and assert no edits file, deliver again, press *Apply* and assert
the file's ops. *Break it:* derive `cells_deleted` from the graph's nodes
instead of from `links.csv` rows.

**L8 — masks.** Covered by L7's `cells_changed` and `cells_added`: listed by
address in the summary, never turned into ops. *Tests:* a returned
`labels.tif` in which one cell lost pixels and one new label appears: both
are named in the summary, `to_ops` contains nothing for them, and the link
edits of the same session are still returned. *Break it:* emit a `delete`
for a changed cell.

**L9 — packaging.** *File:* `_Docs/_Installation/all_well.spec`: ship
`review/features/tracking/_motile_launcher.py` as a data file, and resolve
its path at run time through the helper the app uses for bundled resources
(find how `assets/` paths are resolved in a frozen build). *Tests:* a test
beside the existing spec tests asserts the launcher is in the spec's data
list, and `launcher_path()` returns an existing file from source.
*Break it:* remove the data entry.

**L10 — one write path, ready for an in-app editor.** *Depends on:* L1,
L2, L7, K1. *Files:* `review/persistence/track_edits.py` (`append_ops`,
`remove_ops`; each operation gains `id`, `source`, `written_at`, `batch`),
the feature's controller (`apply_track_ops(ctx, well, ops) -> EditReport`
and `withdraw_track_ops(ctx, well, ids) -> EditReport`, the only callers of
those two and the only place that invalidates the store's memo for a well,
re-projects and redraws), `review/features/tracking/viewer_view.py`
(`current_cell()`, `focused_track()`, and the hidden action row, registered
as a widget so a later editor finds it). L7's *Apply* and *Discard
corrections* call the controller functions and nothing else. *Tests*
(`tests/test_tracking_edit_path.py`), written as the editor would use the
feature, with no Motile Tracker involved: (1) on J13's dataset through the
real page, read `current_cell()` at a mid-track frame, call
`apply_track_ops` with one `cut` there with `source="app"`, and assert the
Traces view now draws two tracks where it drew one, the Table lists both,
the viewer's track ends at that frame, and the edits file holds exactly
that operation with an `id`; (2) `withdraw_track_ops` with that id restores
the original drawing and leaves the file with no operations; (3) a `link`
that sets a division and a `delete` each change the lineage view as
decision 8 defines; (4) an operation `apply_edits` declines is not written
and the report carries the reason; (5) an AST guard over the feature and
the rest of `review/`: nothing but the controller calls `append_ops` or
`remove_ops`, and nothing but the persistence module opens an edits file
for writing. *Break it:* have L7's Apply call `append_ops` directly; the
guard names it. Skip the memo invalidation in `apply_track_ops`; test (1)
still draws one track.

### 9.10 Design, documents, closing (U, G, P1)

**U1 — design (done).** `_Docs/design/tracking/DESIGN.md`, `renders/*.png`,
`render_mockups.py`. The implementer of J and K reads it first. It ends with
nine choices that are the user's; until the user says otherwise the build
follows its recommendation for each. Five things it found change rows here:

- **J6, H3.** One division linked as two produces "cycles" of one to three
  frames (7 of the complete cycles in the renders were under 4 h). The
  Divisions view gets a *Shortest cycle counted* control, default 4 h, and
  the caption states how many complete cycles it left out. `cycle_frames` in
  the file is unchanged; the filter is the view's.
- **K2.** A gap inside a track cannot occur from the step, which splits
  tracks at a missing timepoint. It arises only when a correction links
  across one, so the placeholder's test builds that track with an edits file.
- **L5, L6.** The bundle needs the field's images, so *Correct tracks…* is
  also disabled, with its own sentence, when the dataset's images are not on
  this machine.
- **J11.** On the white publication plot theme the focus yellow and the
  warning amber fall below readable contrast; `DESIGN.md` §9 gives the
  fallback colours, taken from `ui.theme`, and J11's test asserts the
  focused line's colour under both themes.
- **K1.** `widgets/icons.py` has no play or pause glyph; add them there, in
  the way that file adds an icon, not as a painted shape in the viewer.

**G1 — manual.** `_Docs/Markdowns/README_WellViewer.md`: a section on
tracking (the form section and what each option means; what the host needs
and that Bootstrap installs it; that only wells the run processes are
tracked; the files in `out/tracks/` and each column; the Tracking page's
views, counts and captions; the track viewer; correcting tracks with Motile
Tracker, including the install command `pip install motile-tracker` into
its own Python ≥ 3.11 environment and the Settings entry; limits: no
cross-field tracks, no death calls, edited masks not imported, nanowell
runs not tracked). The heading must be the one `ui/help_topics.py` names.
No version literal.

**G2 — architecture.** `_Docs/Markdowns/ARCHITECTURE.md`, in the sections
that already cover each area: the pipeline modules and the per-well call
(§6.2, §9.6), the env rule and readiness (§6.6), the files and key (§5.6's
list of what Review reads, and a dataset-layout entry beside §6.2i), the
projector, the feature package and its services, the round trip. Present
tense, no "new", no version.

**G3 — closing.** Re-read every row against the tree (not against this
file), list anything owed, fix or decline it with the reason, then delete
this file in the last commit and say so in the PR body. The PR is labelled
`minor`. The body states: which lanes ran on which commit; that the real
linker, the GEFF writer and the Motile Tracker window run in no CI lane and
how each was exercised; whether A1 and P1 were done on a host.

**P1** needs a host and a plate; see its row.

## Counts

Derived from the rows of §6: 77 rows, 75 `todo`, 0 `doing`, 2 `done`,
0 `declined`.
