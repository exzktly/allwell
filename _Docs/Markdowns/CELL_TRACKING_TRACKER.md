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
5. **The first pull request carries the whole feature a user needs to read
   tracks**: the remote tracking step, `track_id` / `parent_track_id` available
   per cell, export to the standard exchange formats, **a Tracking page in
   Review** (§5.9), and **a track viewer** that shows a clicked track's own
   cells over time (§5.10). The user asked for the page and the viewer to be in
   the first PR. Editing tracks stays later work (§5.8).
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

### Prototype of the Tracking page's calculations

Run on the probe's sequence 02 (92 frames, 124 cells growing to 363), linked
with `greedy`, to check that the per-track table of §5.9 can be derived from
the links alone and what it costs. The prototype is a scratch script, not
repository code; the numbers are from the 4-core container.

| What | Result |
|---|---|
| Cells, tracks, lineages, deepest generation | 25,378 cells; 725 tracks; 259 lineages; generation 4 |
| Fates | 363 `present at end`, 233 `divided` (each with exactly two daughters), 60 `left the field`, 69 `lost` |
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

1. `pipeline/track_tables.py` and the two files (C1, C2, C7–C9, H1–H3). Pure
   logic, fast lane. Everything after reads what this writes.
2. The synthetic tracked dataset (J13), then Review's join (C3–C5) and the
   Tracking page and viewer (J, K, H4). These need no Trackastra and no host,
   so the page is built and tested against files the real writer produced.
3. The tracking module around the linker (B), the environment (A), the remote
   step (D), the form (E), export (F), the Datasets tools (C6).
4. P1 on a real host, then the documents (G).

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
| `track_row`, `track_col` | The cell's centroid with the field's drift shift applied; what motility is computed from (§5.9) |
| `prev_nucleus_id` | **The link itself**: the `nucleus_id`, in the field's previous timepoint, of the cell this one came from; empty where a track starts. Two cells sharing one value are the daughters of a division |

`prev_nucleus_id` is the only column that is data; every other column in the
table is derived from it. It is stored so that the tracks can be rebuilt from
the file alone — after an edit, on a machine with no Trackastra — and the
writer derives the other columns from it through the same function Review will
later use to apply edits, so the two cannot drift apart.

The derived columns are cheap to compute while the graph is in hand, and they
reach beyond the Tracking page (§5.9): with them the existing scatter,
distribution and line plots can restrict to whole-movie tracks, colour by
generation, or plot step size, through the filters that exist today.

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
not one per cell. A second file, `<well>_track_table.csv.gz`, holds it. It is
written by the tracking step and by nothing else in the first version, from
`pipeline/track_tables.py`, a Qt-free module (numpy and pandas only) that the
step and Review both import; Review already imports `pipeline.*` in the
Playground and Segmentation. The same module holds the function that derives
the track columns from `prev_nucleus_id` (row C7), so the per-cell columns, the
per-track table and, later, the result of an edit all come from one place. It
shares the tracks file's key (§5.3): one comparison decides whether both are
current.

| Column | Meaning |
|---|---|
| `well`, `fov`, `track_id`, `parent_track_id`, `root_track_id`, `generation` | As in the per-cell file |
| `first_timepoint`, `last_timepoint`, `n_frames` | The track's span |
| `start` | Why the track begins: `first frame`, `born` (a daughter of a division), `after gap` (decision 8), or `appeared` (anything else: entered the field, or a missed link) |
| `fate` | Why the track ends: `divided` (two daughters), `present at end`, `before gap`, `left the field` (its last position is within a margin of the field's edge), or `lost` (anything else: a missed link, a missed segmentation, or death, which the first version cannot tell apart and does not claim to) |
| `cycle_frames` | The track's length, **only** when `start` is `born` and `fate` is `divided`: a whole cell cycle seen from one division to the next. Empty otherwise |
| `path_px`, `net_px` | Distance travelled along the track and from its first position to its last, on drift-corrected positions |
| `mean_step_px` | Mean distance per frame, over consecutive frames only |
| `straightness` | `net_px / path_px`; empty when the track did not move |

Lengths are stored in pixels and frames, because those are what the step
knows. Review converts to µm when the dataset's acquisition record carries a
pixel size (`util/acquisition_record.py`, `pixel_size_um`) and to hours when
the frame interval is recorded (row C5), and labels the axis with the unit it
actually used; a figure never mixes the two.

**Positions are drift-corrected.** The centroids in the per-cell CSV are in
image coordinates, so a path or a displacement computed from them would
include the stage's drift. The tracks file therefore carries, per cell, the
corrected position (`track_row`, `track_col`: the centroid with the field's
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

**What the page does not do in the first version**: edit tracks (§5.8),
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
| C8 | Per-track table `<well>_track_table.csv.gz`, written by the step from `pipeline/track_tables.py`, sharing the tracks file's key; fetched, and handled by the Datasets tools, with the tracks file | todo | columns in §5.9; prototype §3 |
| C9 | Per-cell `track_row` / `track_col`: drift-corrected positions in the tracks file | todo | |
| E1 | Analyze form section, remote-only enablement, unavailable for nanowell runs, run spec refuses it locally | todo | |
| F1 | GEFF and CTC track-table export, one archive per well, no mask copy | todo | |
| F2 | GEFF node ids encode `(timepoint index, nucleus_id)` and decode back exactly; a field whose ids would not fit is refused | todo | reserved for edits, §5.8; prototype §3 |
| H1 | `start` and `fate` for every track, from the links, the gap marks and the field's edge | todo | prototype §3 |
| H2 | Path, net displacement, mean step, straightness and mean squared displacement, on corrected positions, consecutive frames only, vectorised | todo | prototype §3 |
| H3 | `cycle_frames` only for a track that is born and divides; counts of complete and incomplete cycles | todo | prototype §3 |
| H4 | Display units: µm from the acquisition record's pixel size, hours from the frame interval, else pixels and frames, the axis naming whichever was used | todo | |
| J1 | `review/features/tracking/` package and its descriptor in the Assays group; the page builds through the real registry hook | todo | |
| J2 | Every roster that names Spatial also carries Tracking, or a written exemption: `app_state._FEATURE_STATE_OWNERS`, `plot_style.FIGURE_PLOT_KEYS`, `properties_view._FIGURE_OWNING_FEATURES`, `export/style.py`, `selection_controller`, `ui/help_topics.py`, `profiles/full.toml`, `scripts/profile_build.py`, `tests/_spec_pages.py`, `tests/visual/render_views.py` | todo | |
| J3 | Untracked, stale and partly tracked datasets: the page says which, and a figure names the wells it could not include | todo | |
| J4 | Traces view: per-track lines, well and group means, time or time since birth, filters with their counts, seeded sampling above the line cap | todo | |
| J5 | Lineage view | todo | |
| J6 | Divisions view, with *n* complete of *m* born and the bias sentence | todo | |
| J7 | Motility view | todo | |
| J8 | Table view and Save ▸ Data | todo | |
| J9 | The well is the unit in every group statistic | todo | |
| J10 | Picking: a click in any view focuses the track everywhere; focus and view state go into a Saved Plot and come back | todo | |
| J11 | Properties sidebar, export style and theme apply to the page's figures; every redraw ends with `apply_export_style_to_current` | todo | |
| J12 | Phone layout, and the page (with a tracked dataset and with its Controls sheet open) joins the every-page render test | todo | |
| J13 | A synthetic tracked dataset for tests: tracks file and per-track table written by the real writer from a hand-built graph | todo | |
| K1 | Track viewer: scrubber, play, filmstrip, fixed window on the centroid, one display range for the track | todo | timing §3 |
| K2 | Daughters, parent and gap placeholders in the viewer | todo | |
| K3 | *Open in Segmentation* at the current timepoint; `tracking.show_track` service; *Show track* in Scatter's cell viewer | todo | |
| K4 | Loading off the GUI thread, bounded cache, an abandoned load never paints; missing images named | todo | |
| K5 | Scrubber and Traces view follow each other | todo | |
| G1 | README_WellViewer: turning tracking on, what the host needs, what each column means, the Tracking page and its views, the track viewer, what tracking does not do (cross-field, editing, death) | todo | |
| G2 | ARCHITECTURE: the module, the two files and their key, the step, the env rule, the Tracking feature package and its services | todo | |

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
- H1–H3 are pure logic on hand-built link tables, in the fast lane. H1: one
  track of each `start` and each `fate`, with the `left the field` track ending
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
- On the Tracking page: a cycle-length estimate that accounts for cycles the
  movie cut off, telling death from a lost link, and a statistical test
  between groups on the per-well values.
- Track and mask edits, as designed in §5.8: track-quality flags and an
  exclude filter; the one-click round trip with Motile Tracker, links first;
  then accepting edited masks through a re-measuring pipeline mode. The first
  task of that plan is to run the launcher script against a real Motile
  Tracker window, the one part of the round trip the prototype did not run.

Each gets its own plan.

## Counts

Derived from the rows above: 58 rows, 57 `todo`, 0 `doing`, 1 `done`,
0 `declined`.
