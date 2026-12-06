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
also out of scope for this body of work; correcting tracks happens in another
tool by round trip (§7, later work).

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
   `allwell-cellpose` env does not have, so tracking is **its own step**, run
   after the pipeline in the `allwell-cellpose` env, whatever segmented the
   plate. It is not a pass inside the pipeline process.
4. **Both linking modes are offered**: Trackastra's `greedy` (with divisions;
   the default) and `ilp` (more accurate, slower, needs a solver). `greedy_nodiv`
   may also be exposed, since it costs nothing extra.
5. **First pull request: pipeline step and columns.** The remote tracking step,
   `track_id` / `parent_track_id` available per cell, and export to the standard
   exchange formats. Existing plots then work on the tracked data. A Tracking
   tab in Review is later work, in its own PR.
6. **Tracks live in a separate per-well file** that Review joins when it loads
   the per-cell table (§5.3), not in new columns written into the per-cell CSV.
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
11. **Track edits are a later body of work, and the first version is built so
    they need no format change** (§5.8). Two things go into the first version
    for that reason: the tracks file stores each cell's link
    (`prev_nucleus_id`), and every node in the GEFF export has an id that
    encodes its timepoint and `nucleus_id`. The round trip this serves was
    prototyped before being planned (§3).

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
  - **Not verified:** the same calls driven from Motile Tracker's window. Its
    stock launcher (`motile_tracker.__main__`) takes no file argument; the
    calls a launcher script would use to open it with a field loaded —
    `StartupWidget(viewer, mode="editing")`, `import_from_geff`,
    `TracksViewer.get_instance(viewer).tracks_list.add_tracks` — were read in
    its source and not run, because this container has no display. Whether
    TrackMate and Mastodon round-trip the same way is also unverified: the
    GEFF paper says both read and write the format, and nothing here tested
    them.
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
`python -m pipeline.tracking --input_dir … --output_dir … --wells … --mode …
--model …`. It takes directories, not a run object, so the same command can
later track a dataset that was analysed earlier (§7).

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
   (decision 8), each side linked on its own, and the sidecar records the gap
   per field. A track must never silently jump a missing frame.
3. **Correct whole-field drift.** A plate imager returns to each field with a
   small positioning error at every timepoint, which moves every cell together
   and is indistinguishable, to a linker, from motion. Estimate one integer
   translation per frame by phase correlation
   (`skimage.registration.phase_cross_correlation`) of each frame's **binary
   mask** (`labels > 0`) against the corrected previous frame — not of the raw
   image, which the probe showed fails on a camera offset (§3). Apply it to
   image and labels by shifting, never by interpolating (label values must
   survive), and record the shift per frame in the sidecar. On by default; it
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
   - The sidecar records the grid and overlap used, per field. A field is
     never attempted whole above the threshold and never silently skipped.
5. **Link** with `model.track(...)`, the model loaded once for the whole batch
   rather than once per well.
6. **Map back.** Each graph node `(time, label)` becomes
   `(fov, timepoint, nucleus_id)`. Every cell in the field gets a row,
   including a cell linked to nothing (a track of length one), so "not linked"
   and "not tracked" stay distinguishable. Those rows come from the **masks**,
   not from the graph: Trackastra leaves an unlinked cell out of its graph
   altogether (§3).

Tracks do not cross fields of view: a cell that leaves one field and enters
its neighbour ends one track and starts another. The manual says so.

### 5.3 The sidecar

A per-well `<well>_tracks.csv.gz`, keyed `(well, fov, timepoint, nucleus_id)`.
Review's per-cell loader joins it, so to every plot and filter the columns look
like part of the per-cell table.

Why a sidecar rather than new columns written into the per-cell CSV: re-tracking
(a new mode, or an incremental run that added timepoints) rewrites every
`track_id` in a field, and doing that in the measurements file would mean
rewriting measurements to change linking. The measurements stay immutable, the
tracks can be replaced on their own, and a dataset with no sidecar is plainly
untracked. The user chose this (decision 6).

Columns, per cell:

| Column | Meaning |
|---|---|
| `track_id` | The cell's track. **Unique within the well**, numbered across its fields, so `(well, track_id)` identifies a track and a plot grouped by well and track never merges two fields' cells |
| `parent_track_id` | The track this one divided from; empty for a track with no parent |
| `root_track_id` | The first ancestor's track: one value per lineage |
| `generation` | Divisions between the root and this track |
| `track_n_frames` | How many timepoints the track covers |
| `track_complete` | Whether the track runs from the field's first timepoint to its last |
| `step_px` | Distance moved since the track's previous frame, after drift correction; empty on a track's first frame |
| `prev_nucleus_id` | **The link itself**: the `nucleus_id`, in the field's previous timepoint, of the cell this one came from; empty where a track starts. Two cells sharing one value are the daughters of a division |

`prev_nucleus_id` is the only column that is data; every other column in the
table is derived from it. It is stored so that the tracks can be rebuilt from
the file alone — after an edit, on a machine with no Trackastra — and the
writer derives the other columns from it through the same function Review will
later use to apply edits, so the two cannot drift apart.

The last five are cheap to derive while the graph is in hand and are what make
the first version useful without a Tracking tab: with them the existing scatter,
distribution and line plots can already restrict to whole-movie tracks, colour
by generation, or plot step size, through the filters that exist today.

The sidecar's header block records, per field: status (`tracked`, `split at
gap`, `tiled`, `skipped` with the reason, `failed` with the error), the drift per frame,
and the **key** the tracks were made under — the ordered list of
`(timepoint, hash of its _labels member)`, the mode, the model name, the hash
of the weights file, the Trackastra version and whether drift correction was
on. That one key answers three questions with one comparison:

- *Is this field up to date?* (a resume, an incremental run, a second run with
  nothing changed) — the key matches, so the step skips it.
- *Are these tracks stale?* — Review recomputes the label part of the key from
  the archive and, on a mismatch, shows the tracks as stale and does not apply
  them (CLAUDE.md §7.7 #3). The list is ordered and complete on purpose: a
  Subset that removes timepoints leaves every remaining hash unchanged, and
  only the list itself shows that the tracks now describe a different movie.
- *What made these tracks?* — provenance for the methods section.

### 5.4 Wiring into a remote run

- **Where.** After the pipeline and before the fetch, per batch where the run
  is batched, and **before the batch's staged input is released**, because the
  step reads the raw nuclear channel from it. Row D1 reads
  `services/remote_commands.py` (the batch driver snippet) and
  `services/remote_process.py` first; `services/remote_final_pass.py` is the
  precedent for a step a run performs beyond its data batches.
- **Stop, suspend, resume.** Each well's sidecar is written atomically when the
  well is finished, so a stopped or suspended step leaves whole sidecars and
  missing ones, never half of one, and a resumed run skips the wells whose key
  still matches.
- **Progress.** The step prints per-well lines that
  `services/pipeline_runner.py::ProgressTracker` understands, and the run
  dashboard shows a *Tracking* phase. Without it the plate reads finished while
  the run sits silent for minutes, which is how a healthy run gets stopped.
- **Failure.** Reported per well, visible in the run log, and recorded in the
  completeness record as its own field (`tracking`), not as a sixth health
  state: a well whose measurements are whole is complete whether or not it was
  tracked. A tracking failure does not change the run's exit code.
- **Incremental runs** (`--incremental`, §9.7) add timepoints to a field, which
  changes its key, so that field is re-tracked whole; a field with nothing new
  keeps its tracks. The decision is the key comparison, not whether the
  pipeline wrote anything.

### 5.5 Review, the cache, and the Datasets tools

- The join happens where the per-cell table is built, and the parquet cache
  (`review/data/parquet_cache.py`) is keyed on the sidecar as well as the CSV.
  Otherwise a dataset opened before tracking keeps serving its untracked cache
  after the tracks arrive — the reuse-keyed-incompletely defect, in the place a
  user would see it first.
- Subset, Concatenate, Merge plates and Validate & Repair each rewrite or
  inspect a dataset's files. Row C6 decides, per tool, whether the sidecar is
  carried (and then judged by its key, so it reads stale where the timepoints
  changed) or dropped, and Validate reports a sidecar's state without treating
  its absence as damage.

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
written beside the sidecar on the remote and fetched with it. Exporting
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

### 5.8 Track and mask edits (later work; what the first version reserves for it)

Not built in this tracker. Recorded here because it decides things the first
version does, and because the round trip it depends on was prototyped (§3), so
the later work starts from a tested design rather than a sketch.

**The edits file.**

- **The tracker's file is never edited.** Corrections live in a second per-well
  file, `<well>_track_edits.json`: an ordered list of operations — cut a link,
  join two cells (the two may be more than one timepoint apart; the prototype
  showed an editor creating such links), set or clear a division, delete a
  cell, and, once mask edits are accepted, add a cell and reshape a cell.
- **Operations address cells, not tracks**: `(fov, timepoint, nucleus_id)`.
  `track_id` is derived from the links and changes whenever a link does; a
  cell's identity does not.
- **Review applies the edits on load.** Tracker links (`prev_nucleus_id`) plus
  the operations give the final links, and the derived columns are recomputed
  from them by the function the tracking step itself uses (row C7). A
  `track_edited` column marks tracks an operation touched. No remote step and
  no Trackastra are involved.
- **Re-tracking keeps the edits.** After tracking is re-run on the same masks
  each operation is checked against the new links; one that no longer applies
  is left out and counted, and Review reports "n of m edits no longer apply".
- **Re-segmenting by the pipeline makes them stale.** The edits file carries
  the label part of the sidecar's key (§5.3); when a run rewrites the masks the
  edits are shown as stale and not applied.

**One click each way, with Motile Tracker.**

- *Out.* **Open in Motile Tracker** on one field writes a bundle — the field's
  raw nuclear frames, its label stack, and the GEFF of §5.7 with the current
  links (tracker plus edits) — and starts Motile Tracker through a launcher
  script All-Well ships. The script opens the window in editing mode with the
  bundle loaded and adds one button, **Send back to All-Well**, which calls
  `export_to_geff(seg_relabel=None)` into the bundle's return folder.
- *Back.* All-Well sees the return folder appear, reads it, and turns the
  difference between what it sent and what came back into operations: links
  removed, links added, cells missing, cells whose mask differs, cells whose
  id decodes to no cell it sent. It shows that summary before applying it.
- Motile Tracker cannot share All-Well's environment (Python ≥ 3.11,
  numpy ≥ 2, its own Qt), so it runs as a separate program from an env of its
  own on the user's machine, which All-Well installs on request. The bundle is
  the whole interface between the two; the prototype crossed exactly that
  version boundary in both directions.
- TrackMate and Mastodon can be offered the same bundle if they prove to
  round-trip node ids; that is to be tested, not assumed.

**When the editor changes a mask.** The prototype detects this per cell and
exactly, so it is never applied silently, and it is built in two steps.

1. *Links first.* Link edits and deletions are imported. A cell whose mask
   changed, and a cell the editor added, are listed by name in the import
   summary and not imported: their measurements would no longer describe their
   masks. A deleted cell needs no re-measuring; its rows are excluded.
2. *Then accept and re-measure.* The pipeline gains a mode that takes label
   images for named `(fov, timepoint)` groups instead of segmenting them
   (`_segment_image_group` is the one call replaced), runs with the settings
   the dataset was made with, and **replaces** those groups' rows in the
   per-cell CSV instead of appending to them. It needs neither TensorFlow nor
   Torch, so it runs as a local job. For those groups:
   - a reshaped cell keeps its `nucleus_id`, so every link to it still holds;
     an added cell gets the next free id in its frame;
   - the group's `_labels` image in `<well>_out.zip` is replaced by the edited
     one, so every reader of masks (overlays, the Cell Browser, the tracking
     step) sees what was measured, and the run's own image is kept beside it
     as `_labels_auto`, which is what makes the edit reversible and what the
     tracker sidecar's key is compared against, so hand-edited masks do not
     mark the tracker's links stale;
   - each re-measured cell carries a `mask_edited` flag, and the dataset
     records which groups were edited, so a hand-drawn mask is never
     indistinguishable from the segmenter's.

   This second step is also the answer to correcting segmentation in general,
   with or without tracking, and gets its own plan.

## 6. Rows

States: `todo`, `doing`, `done` (with the evidence named), `declined` (with the
reason, here and at the site).

| Row | Item | State | Evidence / notes |
|---|---|---|---|
| P0 | Probe on a public dataset: install the pins for real, run `greedy` and `ilp`, score links against ground truth, measure time and memory against cell density, and test drift correction | done | §3: `Fluo-N2DL-HeLa`, Trackastra 0.5.3, CPU. Both modes above 99.7% link recall; `motile` 1.0 breaks `ilp`, 0.4.0 works; cost superlinear in cells; drift must be estimated from masks. The probe script is not in the repository; §3 states its method |
| P1 | On the first real tracked run on a host: GPU time and peak GPU memory per tile and per field at the user's own densities, the real cells-per-field figure (decision 10 is an assumption), and a look at the links on All-Well's own masks. May raise B5's threshold. Does not gate the build | todo | needs a host with a GPU and one real plate |
| A1 | Install `trackastra[ilp]==0.5.3`, `motile==0.4.0` on top of a real `allwell-cellpose` env (Python 3.10.14, conda's scipy and scikit-image already in place); record what pip changes | todo | from an empty env it adds about 300 MB (§3) |
| A2 | Pin both in `requirements-remote-cellpose.txt`, with reasons, and nothing that installs gurobipy | todo | |
| A3 | `CELLPOSE_REQUIRED_IMPORTS` gains the new modules; `CELLPOSE_IMPORTS` does not; a separate tracking probe in `services/remote_conda.py` | todo | |
| A4 | Bootstrap pre-fetches the weights into `~/.allwell-models/trackastra/`; the step refuses to download | todo | |
| A5 | `--self_test` covering `greedy` and `ilp`, run by the bootstrap and reported by the probe | todo | |
| A6 | Rewrite the stale ARCHITECTURE paragraph ("Feature-stack dependencies", which says `requirements-remote.txt` pins trackastra and btrack; it does not) | todo | |
| B1 | Read the label stack from `<well>_out.zip` and the raw nuclear channel from the staged input archive, for both segmenters | todo | |
| B2 | Whole-field drift correction estimated from the binary masks: integer shifts, labels never interpolated, shift recorded | todo | |
| B3 | Link, and map graph nodes back to `nucleus_id`; one model load per batch | todo | |
| B4 | Split tracks at a missing timepoint and mark the gap | todo | |
| B5 | Dense fields: overlapping spatial tiles above 400 cells per frame per tile, stitched by the earlier cell's owner tile, two-parent conflicts resolved by weight and counted; grid and overlap recorded | todo | probe: 2 × 2 at 64 px overlap scores 99.69% against 99.74% whole (§3) |
| B6 | Remote manifest and `test_pipeline_is_self_sufficient` cover the module | todo | |
| B7 | Cells Trackastra leaves out of its graph get their rows from the masks, as tracks of length one | todo | probe: 3 of 1,069 cells on 20 frames (§3) |
| C1 | Sidecar: per-cell columns of §5.3, per-field status, atomic write | todo | |
| C7 | `prev_nucleus_id` is stored, and one Qt-free function derives every other track column from the links; the writer uses it | todo | reserved for edits, §5.8 |
| C2 | The key: ordered `(timepoint, label hash)` list, mode, model, weights hash, version, drift setting; one comparison for up-to-date and stale | todo | |
| C3 | Review's per-cell loader joins the sidecar; the parquet cache is keyed on it | todo | |
| C4 | Stale tracks are shown as stale in Review and not applied | todo | |
| C5 | Frame interval recorded in `pipeline_info.json`; uneven spacing reported | todo | |
| C6 | Subset, Concatenate, Merge plates and Validate & Repair with a sidecar present | todo | |
| D1 | Place the step: per batch, after the pipeline, before input release and fetch | todo | |
| D2 | Run it in `allwell-cellpose` with no fallback; the guard's message when not ready | todo | |
| D3 | Stop, suspend and resume leave whole sidecars and skip up-to-date wells | todo | |
| D4 | Progress lines and a *Tracking* phase on the run dashboard | todo | |
| D5 | Fetch the sidecar and exports with the well's CSV | todo | |
| D6 | Incremental runs re-track a field when its key changed, and only then | todo | |
| D7 | Failure is per well, in the log and in the completeness record's own field, not in the exit code or the health state | todo | |
| E1 | Analyze form section, remote-only enablement, unavailable for nanowell runs, run spec refuses it locally | todo | |
| F1 | GEFF and CTC track-table export, one archive per well, no mask copy | todo | |
| F2 | GEFF node ids encode `(timepoint index, nucleus_id)` and decode back exactly; a field whose ids would not fit is refused | todo | reserved for edits, §5.8; prototype §3 |
| G1 | README_WellViewer: turning tracking on, what the host needs, what each column means, what tracking does not do (cross-field, editing) | todo | |
| G2 | ARCHITECTURE: the module, the sidecar and its key, the step, the env rule | todo | |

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
- C2: mutate each part of the key alone — one label hash, the timepoint list
  with hashes unchanged, the mode, the weights hash — and require each to read
  as not up to date (the shape of `tests/test_reuse_is_keyed_completely.py`).
- C3: open a dataset, add a sidecar, reopen, and assert the columns are there —
  through the cache, not around it.
- The real Trackastra call cannot run in any CI lane (no Torch there). It is
  covered by one `importorskip("trackastra")` test and, on every host, by the
  self-test (A5). Say so in the PR body rather than letting a green lane imply
  the linker was exercised.
- D1–D7 go in the remote lane against `tests/_fake_remote.py` and the stand-in
  cluster: assert the argv and env of the step (the boundary, §7.4 #1), that a
  not-ready env leaves measurements fetched and wells marked *not tracked*,
  that a stop mid-step leaves no partial sidecar, and that a second run with
  nothing changed does not run the linker.
- E1 drives the real form control, not a seam beneath it (§7.6), and asserts
  the flag reaches the remote argv and is refused on a local spec.
- Each feature row names the edit that would break it and shows a test failing
  under that edit (§7.7 #2).

## 7. Open questions for the user

None open. Decision 10's density is an assumption the user gave in place of a
measured figure; row P1 replaces it with one.

## 8. Later work, not in this tracker

- **Tracking a dataset that was analysed earlier**, without re-segmenting: the
  module already takes directories, so this is a remote job kind that uploads
  or re-uses a dataset's archives and runs only the step.
- A Tracking tab in Review (per-track plots, lineage view, speed and
  displacement, time to division, with the well as the statistical unit).
- Track and mask edits, as designed in §5.8: track-quality flags and an
  exclude filter; the one-click round trip with Motile Tracker, links first;
  then accepting edited masks through a re-measuring pipeline mode. The first
  task of that plan is to run the launcher script against a real Motile
  Tracker window, the one part of the round trip the prototype did not run.

Each gets its own plan.

## Counts

Derived from the rows above: 34 rows, 33 `todo`, 0 `doing`, 1 `done`,
0 `declined`.
