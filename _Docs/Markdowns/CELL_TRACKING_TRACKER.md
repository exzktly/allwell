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

**Rows P0 (the probe) and U1 (the design) are done** (§3, §9.10). The probe
settled the pin, that `ilp` ships, that drift correction is needed and how
to estimate it, and that dense fields need a design answer. Two things it
could not show are left to **row P1**, on a real host: GPU time and memory
at the user's own cell densities, and link quality on masks All-Well itself
produced. P1 does not gate the build (decision 9 of §2). It needs only the
tracking command and a bootstrapped host, so it is done as soon as phase 4
is in and a host is available, before the remote run and the form are
wired, so that a surprise there changes the step and not the whole
feature; with no host it waits until phase 6.

The work lands as **one pull request**, labelled `minor`. Commits go to the
branch as they are made; the pull request is opened after the last row
(CLAUDE.md §6). CI is billed per push to an open pull request, so the
phases below are groups of commits, not pull requests.

Within a phase the rows are worked in the order written. A `+` joins rows
that land in one commit, because one makes a guard fail until the other is
in (§9.1a decision 20). No row uses anything made by a row after it.

1. **The tables** — `pipeline/track_tables.py`, pure logic, fast lane:
   C7 + the first part of B6 (the manifest entry for this module; B6's
   entry for each later file lands in the commit that creates the file,
   and B6 is marked done with the last of its four), C9,
   H1 + H2 + H3 + C8 (one function), C1 + C10 (one writer), C2 (the
   primitive and its contract; its `DECISION_SITES` entry waits for B8),
   F2. Everything after reads what this writes.
2. **Review reads tracks, and the page** — no Trackastra, no host:
   J13 (the test dataset, written by phase 1's writers), C3 + C4, C5, H4,
   J1, J2 + the first part of G1 (the README heading and its help topic,
   §9.10; J2's profile entry lists only paths that exist at that commit,
   and each later row adds its own), J3, J4, J5, J6, J7, J8, J9, J10,
   J11, K1, K2, K3, K4, K5.
3. **Corrections** — L1, L2, B1 + its part of B6 (the bundle reads pixels
   with the step's own reader, so `pipeline/tracking.py` starts here),
   L3, L4 + L9, L5, L6, L7 + L8, L10, then J12 (its phone test covers the
   viewer, the Controls sheet and the corrections notice, so it follows
   all three).
4. **The step and its environment** — B4, B2, B5, A2 + its part of B6
   (the tracking requirements file), A3, B3 + B7, A4, A5, B8 + C2's
   decision site, F1, A6. After this phase
   `python -m pipeline.tracking` runs on a host by hand, which is what P1
   uses.
5. **The remote run, the form, the Datasets tools** — D1 + D8 + the last
   part of B6 (`pipeline/tracking_launch.py`), C11, D2, D3, D7, D4, D5,
   D6, E1 + E3 (the section is written in `analyze/tracking_section.py`
   and reached through the hook from its first commit), E2, J14 (it needs
   J1, J2, C3, E3 and J13, and is the last row that changes code under
   the feature's paths), C6 (it carries the edits file, so it follows L).
6. **Host, documents, closing** — A1 and P1 on a real host (or left
   `todo` and said so), the rest of G1, G2, then G3, which deletes this
   file. The pull request is opened after G3.

§9 gives each row's files, signatures, tests and the edit that must break
it.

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

1. Work rows in the order of §4. Read the row here, the part of §5 it
   cites, the decisions of §9.1a it names, and the code it names, before
   writing anything. A row's claims about the code are hypotheses about a
   tree that has moved (CLAUDE.md §6.1): confirm each seam exists as
   described, and if one does not, stop and write what you found in the
   row's notes rather than improvising a different design. At the start of
   each phase, `git fetch origin main` and read `git log origin/main --
   <the files the phase touches>`.
2. One row, or one group §4 joins with `+`, per commit. The same commit
   changes that row's cell in §6's table from `todo` to `done` and puts
   the names of the tests that prove it in its Evidence cell. **No number
   is typed anywhere**: the line under `## Counts` is regenerated from the
   table in that same commit, with

   ```bash
   python - <<'EOF'
   import re, collections
   rows = re.findall(r"^\| [A-Z]\d+ \|[^|]*\| (\w+) \|",
                     open("_Docs/Markdowns/CELL_TRACKING_TRACKER.md").read(),
                     re.M)
   c = collections.Counter(rows)
   print(f"Derived from the rows of §6: {len(rows)} rows, {c['todo']} "
         f"`todo`, {c['doing']} `doing`, {c['done']} `done`,\n"
         f"{c['declined']} `declined`.")
   EOF
   ```

   and its output pasted over the old line. A row is `done` only when its
   **Break it** edit has been seen to fail the named test (rule 4);
   "implemented" is not `done`.
3. Before each commit run, always through `scripts/test.sh` and never a
   bare `pytest` (CLAUDE.md §2):
   - the row's own test files: `scripts/test.sh tests/<file> [tests/<file>
     …]`;
   - the guard family, as a set: `scripts/test.sh
     tests/test_optional_returns_declared.py
     tests/test_no_unbound_names.py tests/test_no_silent_except.py
     tests/test_safe_helpers_used_right.py
     tests/test_architecture_contracts.py tests/test_layering.py
     tests/test_guardrails.py tests/test_complexity_ratchet.py
     tests/test_monolith_budgets.py tests/test_stale_app_attrs.py
     tests/test_doc_version_sync.py tests/test_ctx_app_burndown.py`;
   - `ruff check .`;
   - for a row whose tests are in the remote lane, `scripts/test.sh
     --remote`; for a nanowell roster file, the lane that holds it;
   - a full-app file (one that builds a `ReviewApp`), one or two at a
     time: `scripts/test.sh tests/<file> -m ""`;
   - UI appearance tests, whenever the row touches a widget:
     `scripts/test.sh --ui`. They never run in CI.
4. Every row has a **Break it** line: the one edit that must make a named
   test fail. Make that edit, watch the test fail with an
   `AssertionError` that says what the row claims (not an `ImportError`
   or a `NameError`), and undo it. A test that stays green under that edit
   is not finished (CLAUDE.md §7.7 #2, §7.8). The code is new on this
   branch, so the mutation is made on the branch's own tree;
   `scripts/prove_guard.sh` cannot prove a guard over a symbol the base
   does not have. A new AST guard also gets a case in
   `tests/test_guards_bite.py`.
5. Assert values, not properties, and build each fixture so the right and
   the wrong answer differ (CLAUDE.md §7.8). The cases named here were
   chosen for that; do not simplify them.
6. Never raise a budget or a ratchet, never add a module at the repository
   root, never write a version number into a document, never touch
   `version.py`, never open the pull request before the last row
   (CLAUDE.md §4, §3, §6).
7. New pipeline-side modules are Qt-free and import nothing from `review/`,
   `widgets/`, `ui/`, `analyze/` or `datasets/`. Heavy imports (`torch`,
   `trackastra`, `skimage`, `geff`) happen inside the functions that need
   them.
8. Commit messages are full prose and end with the attribution lines the
   session supplies, exactly as given and with nothing added to them.
9. Push after every commit with `git push -u origin <branch>`: with no
   pull request open a push starts no CI and costs nothing, and the work
   survives the container. Read `git status` before staging; scratch
   output (JUnit XML, renders, bundles) stays out of the repository.
10. At the end of each phase of §4, and again before the pull request is
    opened, run `scripts/preflight.sh` on the last commit and nothing
    else at the same time: lint, the fast lane, the gated lanes the change
    reaches, and the working-tree check. Before the pull request also run
    `scripts/test.sh tests/test_every_page_renders.py -m ""` (about 19
    minutes, local only) and the full-app files the rows name. Then open
    the pull request, subscribe to its activity, and from then on push
    once per round of work, not once per commit (CLAUDE.md §2, §6).
11. Report what you ran and what you did not, by commit. A lane's result
    belongs to the commit it ran against; a result from before a later
    commit is not evidence for that commit.

**Reviewer.** For each row marked `done`:

1. Read the row's spec, then the diff, then the tests. Do not start from
   the implementer's summary.
2. Run the named tests yourself, through `scripts/test.sh`. Then make the
   **Break it** edit in a `git worktree` of the commit and confirm the
   named test fails for the stated reason; confirm it passes again undone.
3. For each test, name a wrong implementation that would still pass it. If
   you can, the row is not done; say which implementation.
4. Check the things listed under **Review** in the row, and these always: no
   silent `except`; nothing swallowed with the wrong helper (`swallow` is the
   context manager, `swallowed` is for inside an `except`); a shortfall is
   visible in the output and not only in a log; no colour or pixel size
   hardcoded in UI code; no new roster where the feature registry could be
   asked; a menu button draws one arrow.
5. Check that §6's table and the Counts line agree by running rule 2's
   script, and that the row's Evidence cell names tests that exist.
6. Report findings as: row, file and line, what is wrong, the input that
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

Everything Trackastra needs on a host is separate from what Cellpose needs
(decision 13): its own requirements file, its own install step with its own
markers, its own readiness helper. A host where any of it fails still runs
Cellpose in `allwell-cellpose` exactly as before, and tracking is
unavailable there. The names below are used by every row of this section.

| Thing | Name |
|---|---|
| Requirements file (repository root) | `requirements-remote-tracking.txt` |
| Constants in `services/remote_bootstrap.py` | `TRACKING_REQUIREMENTS`, `TRACKING_REQUIRED_IMPORTS`, `TRACKING_VERSION_PINS` |
| Install markers in `~/.allwell-staging/` | `.pip_tracking_running`, `.pip_tracking_done`, `.pip_tracking_failed`, `.pip_tracking_install.log` (tag `pip_tracking`) |
| Bootstrap steps | `install_tracking_deps`, then `prepare_tracking` |
| Self-test marker | `<allwell-cellpose prefix>/.allwell_track_selftest` |
| Readiness helper (shell) | `aw_track_env_ready <prefix>` |
| Weights folder | `~/.allwell-models/trackastra/`, one sub-folder per model |

Two existing tests are in the remote lane and so are the new ones that copy
them: `tests/test_bootstrap_cellpose_env.py` and
`tests/test_remote_env_readiness.py` are both in
`tests/_lanes.py::REMOTE_FILES`. The new files `tests/test_track_env.py`
and `tests/test_track_env_readiness.py` join `REMOTE_FILES` in the commit
that creates them, each with a one-line reason, and are run with
`scripts/test.sh --remote` or by naming them.

**A2 — pins.** *Depends on:* nothing. *Files:*
`requirements-remote-tracking.txt` (new, repository root),
`services/remote_manifest.py` (`_REQUIRED_REMOTE_FILES`),
`_Docs/_Installation/all_well.spec` (the data list, beside the entry for
`requirements-remote-cellpose.txt`), `services/remote_bootstrap.py`.
`requirements-remote-cellpose.txt` is **not** edited. The new file holds, in
this order, a header comment saying which env it is installed into and why
it is a file of its own (decision 13), then three lines:

```
-c requirements-remote-cellpose.txt
trackastra[ilp]==0.5.3
motile==0.4.0
```

The `-c` line makes every pin of the Cellpose file a constraint on this
install, so pip cannot move numpy, Torch or pandas while adding Trackastra
(§3: an unpinned `motile` takes a release that needs numpy 2). pip resolves a
`-c` path inside a requirements file relative to that file, and both files
are synced to `~/allwell/`. That a constraints file may carry the Cellpose
file's `tomli ; python_version < "3.11"` line is **to confirm in A1**; if pip
refuses it, A1 replaces the `-c` line with the four pins that matter
(`numpy>=1.24,<1.25`, `torch==2.4.1`, `torchvision==0.19.1`,
`pandas==2.2.3`) written out as constraints in a comment-explained block,
and says so in its notes. Each pin carries its reason from §3 in a comment
above it: releases after the pinned Trackastra hard-require
`motile[gurobi]`; the next major `motile` breaks `ilp` with
`AttributeError: module 'motile.costs' has no attribute 'NodeSelection'`,
and the release after that needs numpy 2. Comments may name `gurobi`; no
requirement line may.

In `services/remote_bootstrap.py`, beside the Cellpose constants:
`TRACKING_REQUIREMENTS = "requirements-remote-tracking.txt"`,
`TRACKING_REQUIRED_IMPORTS: dict[str, str] = {"trackastra": "trackastra",
"motile": "motile"}` (distribution to module), `TRACKING_VERSION_PINS:
dict[str, str] = {"trackastra": "0.5.3", "motile": "0.4.0"}`.
`CELLPOSE_REQUIRED_IMPORTS`, `CELLPOSE_VERSION_PINS` and
`services/remote_conda.py::CELLPOSE_IMPORTS` are unchanged: the existing
test `test_every_requirement_of_the_cellpose_env_is_probed_and_its_pins_
are_the_file_s` holds the Cellpose roster equal to the Cellpose file, so
adding Trackastra to either would fail it. The file joins
`_REQUIRED_REMOTE_FILES` and the spec's data list in this commit, because
`tests/test_remote_manifest.py::test_frozen_bundle_ships_the_remote_manifest`
requires every manifest entry outside a bundled package to be a spec data
tuple with destination `"."`; `tests/test_remote_runner.py` holds a literal
copy of the manifest's tail (find `"requirements-remote-cellpose.txt"` in
it) and gains the new name after it.

*Tests:* `tests/test_track_env.py` (remote lane), with a `_requirements()`
helper copied from `tests/test_bootstrap_cellpose_env.py` (it strips
comments and skips lines that start with `-`):
`test_the_tracking_file_pins_exactly_what_the_roster_names` asserts the
parsed names equal `set(TRACKING_REQUIRED_IMPORTS)` and the parsed pins
equal `TRACKING_VERSION_PINS`, with the literal expectations
`{"trackastra": "0.5.3", "motile": "0.4.0"}` written in the test;
`test_no_requirement_line_installs_gurobi` asserts no comment-stripped
line of either remote Cellpose-env file contains `gurobi`;
`test_the_tracking_file_is_constrained_by_the_cellpose_file` asserts the
first non-comment line is exactly `-c requirements-remote-cellpose.txt`;
`test_the_cellpose_rosters_do_not_name_trackastra` asserts `trackastra` and
`motile` are in none of `CELLPOSE_REQUIRED_IMPORTS`, `CELLPOSE_VERSION_PINS`
and `CELLPOSE_IMPORTS`; `test_the_tracking_file_is_sent_and_bundled` asserts
the name is in `_REQUIRED_REMOTE_FILES`. *Break it:* change `0.4.0` to
`1.0.0` in the file; the first test fails naming `motile`. Separately,
delete the `-c` line; the third fails. *Review:* nothing in
`requirements-remote-cellpose.txt` moved; the guard family and
`tests/test_remote_manifest.py` pass.

**A3 — install step, probe and readiness.** *Depends on:* A2. *Files:*
`services/remote_bootstrap.py`, `services/remote_conda.py`.

*The probe.* `_PROBE_SCRIPT` gains, inside the block that has already
activated the Cellpose env, two lines built like `CP_ABSENT` and `CP_OFF`
from `TRACKING_REQUIRED_IMPORTS.values()` and `TRACKING_VERSION_PINS`
(placeholders `__TR_REQUIRED_MODULES__`, `__TR_VERSION_PINS__`, filled where
the Cellpose placeholders are), and after the Cellpose marker lines the two
marker lines for tag `pip_tracking`. It prints
`tracking_missing_modules=`, `tracking_off_pin=`, `tracking_pip_failed=`
and `tracking_pip_in_progress=`. `HostProbe` gains, with defaults so every
existing construction still works, `tracking_missing_modules: tuple[str,
...] = ()`, `tracking_off_pin: tuple[str, ...] = ()`,
`tracking_pip_in_progress: bool = False`, `tracking_pip_failed: bool =
False`, parsed in `probe_host` exactly as their Cellpose twins are. On a
host with no Cellpose env the two list fields are `("?",)`.

*The install step.* `install_tracking_deps(alias: str, probe: HostProbe, *,
ssh_key_path: str = "") -> bool`. It returns `False`, having said why,
when `probe.cellpose_env` is false, when `probe.cellpose_missing_modules`
or `probe.cellpose_off_pin` is non-empty, or when
`probe.cellpose_pip_failed` is true ("the Cellpose environment is not
complete, so cell tracking was not installed"). It returns `True` without
running anything when `tracking_missing_modules`, `tracking_off_pin` and
`tracking_pip_failed` are all empty or false. Otherwise it runs
`pip_install_script(CELLPOSE_ENV_NAME, TRACKING_REQUIREMENTS,
"pip_tracking")` through `_ssh_run(alias, ["bash", "-s"], input=…,
check=False, capture=False, ssh_key_path=…)`, the call
`install_cellpose_deps` makes, and returns whether the exit code was 0. A
failure is said and is not the bootstrap's: `WARNING: installing
requirements-remote-tracking.txt failed (exit <n>); the log is
~/.allwell-staging/.pip_tracking_install.log on the remote. Cellpose runs
are unaffected; cell tracking is unavailable on this host until a bootstrap
installs it.` The step never raises on a failed install and never touches a
`pip_cellpose` marker, which is what keeps `aw_cellpose_env_ready` true
(decision 13).

*Where it runs.* In `main`, step 6 keeps its second probe in a variable
(`after`, `None` when that probe raised) instead of using it only for the
GPU note, then calls `install_tracking_deps(ssh_target, after, …)` when
`after` is not `None`, and `prepare_tracking` (A4, A5) when that returned
`True`. When `after` is `None` it says `cell tracking was not installed:
the host could not be probed after the Cellpose install` and goes on. The
order of steps is therefore `install_pip_deps`, `install_cellpose_deps`,
probe, `install_tracking_deps`, `prepare_tracking`, `measure_bandwidth`.

*Readiness.* In `services/remote_conda.py`: `TRACKING_IMPORTS: tuple[str,
...] = ("trackastra", "motile", "geff")` (what the step imports beyond what
`PIPELINE_IMPORTS` and `CELLPOSE_IMPORTS` already probe; `geff` is the
module F1 writes with, and that it imports under that name is **to confirm
in A1**), `TRACK_SELFTEST_MARKER = ".allwell_track_selftest"`,
`TRACK_MARKER_DISTS: tuple[str, ...] = ("trackastra", "motile", "torch")`,
and a shell helper in `CONDA_ENV_SHELL_HELPERS` after
`aw_cellpose_env_ready`:

```
aw_track_env_ready() {
    aw_cellpose_env_ready "$1" || return 1
    aw_env_ready "$1" pip_tracking __TRACKING_IMPORTS__ || return 1
    _aw_why="$("$1/bin/python" -c "__TRACK_MARKER_PY__" \
        "$1/__TRACK_MARKER__" versions __TRACK_MARKER_DISTS__ 2>/dev/null)"
    if [ $? -ne 0 ]; then
        AW_NOT_READY="the tracking self-test has not passed for what is installed (${_aw_why:-no answer})"
        return 1
    fi
    return 0
}
```

So the helper applies, in order: everything a Cellpose run needs, including
the `pip_cellpose` markers; the `pip_tracking` failed and running markers
and the three imports; and the self-test marker. `_TRACK_MARKER_PY` is a
module constant written under the rule `_IMPORT_PROBE_PY` states (no
quotes, dollar signs or backslashes, because it is embedded in a
double-quoted shell string inside a single-quoted one), which is why the
JSON key name `versions` reaches it as an argument. It takes `argv[1]` the
marker path, `argv[2]` the key, `argv[3:]` distribution names; it loads the
marker as JSON, and for each distribution compares
`importlib.metadata.version(dist)` (the call `_OFF_PIN_PY` already uses)
with `marker[key][dist]`. It prints one reason and exits 1 when the marker
is missing or unreadable (`no self-test marker`), when a distribution is
not installed, or on the first mismatch (`<dist> is <installed>, the
self-test passed on <recorded>`); it exits 0 otherwise. The marker is
compared with what is installed, never with another marker's age, so a
reinstall that changes Trackastra, motile or Torch makes the env not ready
until the self-test passes again. The marker's keys are A5's.

*Tests.* `tests/test_track_env.py` (remote lane), with `_probe` and an
`_install` helper copied from `tests/test_bootstrap_cellpose_env.py` and
pointed at `install_tracking_deps`:
`test_a_complete_tracking_install_is_left_alone` (probe with
`cellpose_env=True` and the tracking fields empty: `_ssh_run` not called,
returns `True`);
`test_a_missing_trackastra_is_installed_with_its_own_markers` (probe with
`tracking_missing_modules=("trackastra",)`: exactly one `_ssh_run` call
whose `input` contains `conda activate allwell-cellpose\n`,
`requirements-remote-tracking.txt`, `.pip_tracking_running` and
`.pip_tracking_failed`, and contains neither `.pip_cellpose_` nor
`.pip_running`);
`test_a_failed_tracking_install_is_said_and_returns_false` (return code 1:
returns `False`, and one said line contains both `Cellpose runs are
unaffected` and `.pip_tracking_install.log`);
`test_tracking_is_not_installed_into_an_incomplete_cellpose_env` (probe
with `cellpose_off_pin=("torch==2.4.1",)`: no call, `False`);
`test_the_probe_parses_the_tracking_lines` (stdout as in the Cellpose
parse test plus the four new lines; assert each field's exact value);
`test_the_probe_script_carries_the_tracking_roster` (no
`__[A-Z][A-Z_]*__` placeholder left, and the joined modules and
`trackastra==0.5.3 motile==0.4.0` are in the script). The existing
`test_a_bootstrap_installs_the_cellpose_env_after_allwell_s_…` stubs every
step by name and asserts the exact list: add the two new step names to its
stub loop and its expected list, in the order above.

`tests/test_track_env_readiness.py` (remote lane; skipped without `bash`),
with the `remote` fixture of `tests/test_remote_env_readiness.py` copied
and its `make_env` given two more arguments: `modules` defaulting to
`PIPELINE_IMPORTS + CELLPOSE_IMPORTS + TRACKING_IMPORTS`, and `dists:
dict[str, str]`, each written into the env's `stubs` folder as
`<name>-<version>.dist-info/METADATA` with the three lines
`Metadata-Version: 2.1`, `Name: <name>`, `Version: <version>`. The stub
`python` puts that folder on `PYTHONPATH`, so `importlib.metadata` finds
the versions and no real package is needed. A helper runs `bash -c` on
`CONDA_ENV_SHELL_HELPERS + 'aw_track_env_ready "<prefix>"; echo
"rc=$? why=$AW_NOT_READY"'`. Cases, each asserting the exact `rc` and, when
not ready, the exact reason text: ready (imports, dists `trackastra 0.5.3`,
`motile 0.4.0`, `torch 2.4.1`, and a marker naming those three); no marker
(`rc=1`, reason ends `(no self-test marker)`); marker naming Trackastra
`0.5.2` (`rc=1`, reason contains `trackastra is 0.5.3, the self-test passed
on 0.5.2`); `.pip_tracking_failed` present with a matching marker (`rc=1`,
the `aw_env_ready` sentence naming `.pip_tracking_install.log`);
`.pip_cellpose_failed` present (`rc=1`); `trackastra` stub raising on
import (`rc=1`, the module named); and, in the same fixture state as the
`.pip_tracking_failed` case, `aw_cellpose_env_ready "<prefix>"` returns 0,
which is decision 13 measured. *Break it:* delete the marker call from
`aw_track_env_ready`; the no-marker and wrong-version cases fail.
Separately, pass `pip_cellpose` as the tag of the install step; the
Cellpose-still-ready case fails. *Review:* `_conda_env_guard` and
`aw_cellpose_env_ready` are byte-identical to before; a host bootstrapped
before this change still runs Cellpose.

**A4 — weights.** *Depends on:* B3 (the module exists), A3. *Files:*
`pipeline/tracking.py`, `services/remote_bootstrap.py`.

*One layout rule.* The weights root is one folder; each model's weights are
in the sub-folder named after the model; `download_dir` is **always the
root**, in the fetch and in linking alike. That Trackastra puts a model in
`<download_dir>/<model name>` and skips the download when that folder
exists is what §3 measured as "the download is skipped when the model's
folder already exists"; the folder's exact name is **to confirm in A1**,
and if it differs A1 changes `weights_path` alone.

In `pipeline/tracking.py`: `WEIGHTS_DIR = "~/.allwell-models/trackastra"`,
`WEIGHTS_ENV = "ALLWELL_TRACK_WEIGHTS"`, `MODELS: tuple[str, ...] =
("general_2d", "ctc")`, `class TrackingUnavailable(RuntimeError)` (this
module is its home), and:

- `weights_root() -> Path`: `os.environ[WEIGHTS_ENV]` when it is set and
  not blank, else `WEIGHTS_DIR`; either way passed through
  `os.path.expanduser` and returned as given otherwise (not resolved, not
  created).
- `weights_path(model: str) -> Path`: raises `ValueError` for a model not
  in `MODELS`; returns `weights_root() / model` when that is a folder
  holding at least one regular file at any depth; otherwise raises
  `TrackingUnavailable(f"weights for {model} are not on this host: run
  Bootstrap")`. It never creates anything and imports nothing heavy.
- `weights_hash(model: str) -> str`: the first 20 hex digits of a SHA-256
  over the model's folder: for each regular file under `weights_path(model)`
  in ascending order of its POSIX relative path, the bytes of
  `f"{relative_path}\n{size}\n"` and then the file's bytes. Twenty digits is
  the length `pipeline/nanowell_identity.py::inputs_digest` uses.
- `fetch_weights(models: Sequence[str] = MODELS) -> dict[str, str]`: the
  only function that may download. It creates the root, calls
  `Trackastra.from_pretrained(name, device="cpu",
  download_dir=str(weights_root()))` for each model, then returns
  `{model: weights_hash(model)}`, raising `TrackingUnavailable` when a
  model's folder is still missing afterwards. `python -m pipeline.tracking
  --fetch_weights` prints `weights folder: <root>` and one line
  `<model>: <hash>` per model, and exits 0, or prints the error and exits
  2.

`link_stack` (B3) calls `weights_path(model)` **before** importing
Trackastra, so a compute node with no weights raises without opening a
socket.

*The bootstrap step.* `tracking_prepare_script() -> str` returns `"set -euo
pipefail\n" + _LOCATE_CONDA_SH` followed by `conda activate
allwell-cellpose`, `cd "$HOME/allwell"` (where `sync_required_files` puts
the manifest with `versioned=False`, so `-m pipeline.tracking` resolves),
`python -m pipeline.tracking --fetch_weights` and `python -m
pipeline.tracking --self_test` (A5), one per line, so the first failure
ends the script. `prepare_tracking(alias: str, *, ssh_key_path: str = "")
-> bool` runs it with `_ssh_run(alias, ["bash", "-s"], input=…,
check=False, capture=False, ssh_key_path=…)`, so the lines land in the
bootstrap log, and returns whether it exited 0. On failure it says
`WARNING: cell tracking is not ready on this host (exit <n>): the weights
could not be fetched or the self-test failed; see the lines above.
Cellpose runs are unaffected.` and the bootstrap goes on. The login node is
where this runs; a host whose compute nodes do not share the login node's
home folder cannot use the weights, and `weights_path` then says so at the
first tracked well. Nothing here was run against a real host: A1 does.

*Tests.* `tests/test_track_step.py` (fast lane; no Trackastra):
`test_weights_path_refuses_an_empty_folder` (set `ALLWELL_TRACK_WEIGHTS` to
a temp folder holding an empty `general_2d/`; `pytest.raises
(TrackingUnavailable)` with `str(exc) == "weights for general_2d are not on
this host: run Bootstrap"`); `test_weights_path_returns_the_model_s_folder`
(one file inside; the return value equals `<tmp>/general_2d`);
`test_the_environment_variable_wins_over_the_home_folder` (variable set to
`~/x` with `HOME` patched: `weights_root()` is `<home>/x`; variable blank:
`<home>/.allwell-models/trackastra`);
`test_the_weights_hash_reads_names_sizes_and_bytes` (two files; the hash
equals a value the test computes by the stated rule, and changes when one
byte changes, when a file is renamed, and not when the folder is copied
elsewhere); `test_link_stack_asks_for_weights_before_importing_trackastra`
(empty weights folder, a `trackastra` entry in `sys.modules` that raises on
attribute access: `link_stack` raises `TrackingUnavailable`, not the
stand-in's error). In `tests/test_track_env.py`:
`test_the_prepare_script_fetches_then_self_tests` (the script text contains
`conda activate allwell-cellpose`, `cd "$HOME/allwell"`, and the fetch line
before the self-test line) and
`test_a_failed_prepare_is_said_and_does_not_stop_the_bootstrap`. *Break
it:* remove the emptiness check from `weights_path`; the first test fails.
Separately, pass `weights_path(model)` as `download_dir` in `fetch_weights`
or `link_stack`; `test_link_stack_passes_the_root_as_download_dir` (B3)
fails. *Review:* `from_pretrained` appears in exactly two functions and the
download can happen only in `fetch_weights`.

**A5 — self-test.** *Depends on:* B3, A4. *File:* `pipeline/tracking.py`.

- `selftest_frames() -> tuple[np.ndarray, np.ndarray, dict[int, int]]`:
  `(images, labels, expected)`. Two frames of 128 × 128. Frame 0 holds six
  discs of radius 6 centred at `(20, 20)`, `(20, 64)`, `(20, 108)`, `(64,
  30)`, `(64, 98)`, `(108, 64)` (row, column), labelled 1 to 6 in that
  order. Frame 1 holds the same six moved by `(+3, 0)`, `(0, +4)`, `(-2,
  +2)`, `(+5, 0)`, `(0, -5)`, `(-3, -3)` and labelled, in the same order,
  `4, 6, 1, 5, 2, 3`. `labels` is `int32`; `images` is `float32`, 1000
  inside a disc and 100 outside. `expected` maps each frame-1 label to its
  frame-0 label: `{4: 1, 6: 2, 1: 3, 5: 4, 2: 5, 3: 6}`. That Trackastra
  links a stack of two frames is **to confirm in A1**; if it needs more,
  A1 adds a third frame by the same construction and extends `expected`.
- `self_test(modes: Sequence[str] = ("greedy", "ilp"), *, device: str =
  "cpu") -> dict[str, str]`: for each mode, `link_stack(images, labels,
  mode=mode, model="general_2d", device=device)` and compare the returned
  edges with `expected`; the value is `"ok"`, or `"wrong pairing: <the
  pairs found>"`, or `"<ExceptionType>: <message>"`. It never raises for a
  failing mode.
- `linker_versions() -> dict[str, str]`: `importlib.metadata.version` of
  `trackastra`, `motile` and `torch`, each `""` when the distribution is
  not installed (`PackageNotFoundError`), never raising.
- `write_selftest_marker(path: Path, results: Mapping[str, str], versions:
  Mapping[str, str]) -> bool`: removes an existing file at `path` first;
  returns `False` and writes nothing unless every value of `results` is
  `"ok"`; otherwise writes, with `util.json_write.write_json_atomic`,
  `{"format_version": 1, "result": "ok", "modes": {"greedy": "ok", "ilp":
  "ok"}, "versions": {"trackastra": str, "motile": str, "torch": str},
  "device": "cpu", "written_at": "<UTC time, ISO 8601, seconds>"}` and
  returns `True`. `versions` is the key A3's helper reads.
- `python -m pipeline.tracking --self_test` prints `self-test <mode>:
  <result>` per mode, calls the writer with `Path(sys.prefix) /
  ".allwell_track_selftest"`, and exits 0 when the marker was written and 1
  otherwise. The marker is in the env's prefix, not the home folder, so
  removing the env removes it.

*Tests.* `tests/test_track_step.py` (fast lane):
`test_the_self_test_frames_cannot_be_paired_by_label` (pairing frame-1
label `k` with frame-0 label `k` agrees with `expected` for no label, and
pairing each frame-1 disc with the nearest frame-0 centroid equals
`expected` exactly: the fixture's right and wrong answers differ);
`test_the_marker_is_not_written_when_a_mode_fails` (results `{"greedy":
"ok", "ilp": "AttributeError: x"}`: returns `False`, no file, and a file
that was there before is gone);
`test_the_marker_holds_the_versions_the_readiness_helper_reads` (all ok:
the file parses, `versions` equals what was passed, `result == "ok"`);
`test_self_test_reports_a_failing_mode_without_raising` (`link_stack`
patched to raise for `ilp` only: `{"greedy": "ok", "ilp": "RuntimeError:
boom"}`); `test_the_self_test_command_exits_1_and_leaves_no_marker` (B8's
`main(["--self_test"])` with `link_stack` patched to raise and `sys.prefix`
patched to a temp folder). One test, `test_the_real_linker_passes_the_
self_test`, starts with `pytest.importorskip("trackastra")` and asserts
`self_test() == {"greedy": "ok", "ilp": "ok"}`; it skips in every lane
here, and the PR body says so. *Break it:* write the marker
unconditionally; the second test fails. *Review:* both modes run; the
bootstrap runs the self-test after the fetch.

**A1 — real install.** *Depends on:* A2 to A5. On a host: bootstrap, then
record in this row's notes: what `pip` changed in a real `allwell-cellpose`
env (numpy, torch, scipy, scikit-image before and after); the self-test's
lines; and each item marked **to confirm in A1** in §9.2 to §9.4, with what
was found: the `-c` line (A2); `geff`'s import name (A3); the model's
folder name under `download_dir` (A4); a two-frame stack (A5); and, for
B3, which graph attribute holds a link's score, whether a node's `time` is
the frame's index in the stack passed, and what image dtype Trackastra
accepts. No code unless one of those is wrong. Needs a host; if none is
available when the rest is done, leave it `todo`, say so in the PR body,
and do not mark it done from the scratch install of §3.

**A6 — stale paragraph.** *Depends on:* A2. *File:*
`_Docs/Markdowns/ARCHITECTURE.md`, the "Feature-stack dependencies"
paragraph (it says `requirements-remote.txt` pins trackastra and btrack; it
does not). Rewrite it to say what is true: the three remote requirements
files, which conda env each is installed into, and that the tracking file
is installed by its own step so that its failure cannot make the Cellpose
env unready. *Tests:* `scripts/test.sh tests/test_doc_version_sync.py`.
*Review:* no version literal, no "previously".

### 9.3 Tables, files and key (C, H) — `pipeline/track_tables.py`

The module imports the standard library, numpy and pandas at module scope
and nothing else; it is Qt-free, is imported by the step, by Review and by
the Datasets tools, and is **not** imported by `process_microscopy.py` (so
the pipeline process does not import pandas for it). It joins
`_REQUIRED_REMOTE_FILES` in the commit that creates it (B6, decision 20).
All of this runs in the fast lane; none of these test files joins a roster
in `tests/_lanes.py`. Test file: `tests/test_track_tables.py` unless a row
names another.

**What every row here shares.**

*Exceptions*, all defined in this module: `class TrackError(Exception)`;
`class TrackFormatError(TrackError)` (a file or table that cannot be read
as what it claims to be, or a link table that contradicts itself); `class
TrackFormatTooNew(TrackError)` with attributes `found: int` and `supported:
int` (deliberately not a subclass of `TrackFormatError`, so a reader can
catch the two apart in either order); `class TrackingRefused(TrackError)`
(an input the format cannot represent). `TrackingUnavailable` and
`FieldSkipped` belong to the step and live in `pipeline/tracking.py`.

*Constants:* `RECORD_FORMAT_VERSION = 1`, `NODE_ID_BASE = 1_000_000`,
`MAX_EDITOR_NODE_ID = 2_147_483_647`, `EDGE_MARGIN_PX = 15`,
`TILE_MAX_CELLS = 400`, `TRACKS_DIR = "tracks"`, `TRACKED_STATUSES =
("tracked", "split_at_gap", "tiled")`, and the column tuples below.

*Paths:* `links_path(tracks_dir, well)`, `tracks_path(tracks_dir, well)`,
`record_path(tracks_dir, well)`, `exchange_path(tracks_dir, well)`,
`edits_path(tracks_dir, well)`, each `-> Path`, returning
`<tracks_dir>/<WELL>_links.csv.gz`, `_tracks.csv.gz`, `_record.json`,
`_exchange.zip`, `_edits.json`. Every other module builds these names
through these functions.

*The links table.* `LINK_KEY_COLUMNS = ("fov", "timepoint", "nucleus_id")`,
`LINK_STORED_COLUMNS = ("prev_timepoint", "prev_nucleus_id",
"corrected_row_px", "corrected_col_px")`, `LINK_DERIVED_COLUMNS =
("track_id", "parent_track_id", "root_track_id", "generation",
"track_n_cells", "spans_movie", "step_px")`, and `LINK_COLUMNS` their
concatenation, which is the file's column order. A *link table* (§9.1) is a
frame with the key and stored columns. Dtypes, in memory and after a read:

| Column | pandas dtype | Missing |
|---|---|---|
| `fov`, `timepoint` | `string` | never (the empty string is a value) |
| `nucleus_id` | `Int64` | never |
| `prev_timepoint` | `string` | `<NA>` exactly where `prev_nucleus_id` is |
| `prev_nucleus_id` | `Int64` | `<NA>` where the cell has no link |
| `corrected_row_px`, `corrected_col_px` | `float64`, rounded to 3 decimals | never |
| `track_id`, `root_track_id`, `generation`, `track_n_cells` | `Int64` | never |
| `parent_track_id` | `Int64` | `<NA>` for a track with no parent |
| `spans_movie` | `boolean` | never |
| `step_px` | `float64`, rounded to 3 decimals | NaN where the cell has no link |

Rows are ordered by `fov` (ascending string), then timepoint index, then
`nucleus_id`, with a fresh `RangeIndex`.

*The per-track table.* `TRACK_COLUMNS = ("fov", "track_id",
"parent_track_id", "root_track_id", "generation", "first_timepoint",
"last_timepoint", "n_cells", "span_frames", "start", "fate",
"cycle_frames", "path_px", "net_px", "mean_step_px", "straightness")`, in
that order. `fov`, `first_timepoint`, `last_timepoint`, `start`, `fate` are
`string`; `track_id`, `root_track_id`, `generation`, `n_cells`,
`span_frames` are `Int64`; `parent_track_id` and `cycle_frames` are `Int64`
with `<NA>`; the four lengths are `float64` rounded to 3 decimals
(`straightness` to 6), NaN where §5.9 says empty. Rows are ordered by
`track_id`. Neither table has a `well` column.

*On disk.* Both tables are CSV, UTF-8, `\n` line ends, a header row, no
index column, a missing value written as an empty field, booleans as `True`
and `False`, floats as pandas writes them by default (the rounding above is
what makes a read equal a write), compressed with gzip at level 6 with the
header's modification time set to 0 (`compression={"method": "gzip",
"compresslevel": 6, "mtime": 0}`), so two writes of one table are the same
bytes. A reader reads every column as text with `keep_default_na=False` and
converts each column to the dtype above, an empty field becoming missing
only in the columns the table allows it in; so an empty `fov` (a schema
with no field slot) survives and `"001"` stays `"001"`.

**C7 — `derive_track_columns(links: pd.DataFrame, well_timepoints:
Sequence[str], *, field_timepoints: Mapping[str, Sequence[str]] | None =
None) -> pd.DataFrame`.** *Depends on:* nothing; B6 is committed with it
(decision 20). Input: a link table and the well's ordered timepoints
(decision 1). Output: a new frame with all of `LINK_COLUMNS`, the dtypes
and row order above; the input is not modified, and derived columns already
present in it are recomputed, not trusted. It is the one function that
derives, used by the step and by Review alike (decision 4).

Rules. The timepoint index of a row is the position of its `timepoint` in
`well_timepoints`. A cell's predecessor is the row with its `fov`, its
`prev_timepoint` and its `prev_nucleus_id`. A cell continues its
predecessor's track when the predecessor has exactly one successor;
otherwise it starts a track, whose parent is the predecessor's track when
there is a predecessor. A link across a missing timepoint follows the same
rules. Tracks are numbered from 1 across the whole well in ascending order
of `(fov as a string, timepoint index of the track's first cell, that
cell's nucleus_id)` (decision 5): the order is a plain string comparison of
`fov`, not `util.fov.sort_key`, and never the order of the rows. A root's
`root_track_id` is its own `track_id` and its `generation` is 0; a
daughter's `generation` is its parent's plus 1. `track_n_cells` is the
number of rows in the track. `spans_movie` is true when the track's first
and last timepoints are its field's first and last, the field's being
`field_timepoints[fov]` when that argument is given (the step and Review
pass the record's lists) and otherwise the first and last timepoints among
the field's rows. `step_px` is the Euclidean distance between a cell's
corrected position and its predecessor's, for **every** cell that has a
link, a daughter's first cell included (decision 4), computed from the
rounded stored positions and rounded to 3 decimals.

Raises `TrackFormatError`, the message naming the cell as `(fov, timepoint,
nucleus_id)`: a required column missing; two rows with one cell address; a
`timepoint` or `prev_timepoint` not in `well_timepoints`; exactly one of
`prev_timepoint` and `prev_nucleus_id` missing; a link whose predecessor is
not a row of the table (decision 5); a link whose predecessor's timepoint
index is not smaller than the cell's. An empty table returns an empty frame
with all columns.

*Tests.* One hand-built table whose rows are deliberately **not** in time,
field or id order, with `well_timepoints = ["T1", …, "T6"]`, containing: a
simple track; a division (two cells sharing a link) whose daughters divide
again (generation 2, `root_track_id` of the first ancestor); fields
`"10"` and `"9"` (so string order, `"10"` first, differs from numeric
order) that reuse the same `nucleus_id`s **at the same timepoints** and
hold **different numbers of tracks, the larger in `"10"`**; the same
`nucleus_id` at two timepoints of one field belonging to different tracks;
a cell with no link; a link that skips a timepoint; and non-zero corrected
positions. `test_named_cells_get_their_exact_track_ids` asserts the
`track_id`, `parent_track_id`, `root_track_id` and `generation` of named
cells against literals worked out by hand from the numbering rule;
`test_changing_one_link_changes_the_ids_on_both_sides` re-derives after
clearing one link and asserts the new literal ids of the cell before and
the cell after it; `test_step_px_is_the_distance_to_the_predecessor`
asserts 5.0 for a 3-4-5 step, NaN for an unlinked cell, and 5.0 on a
daughter's first cell; `test_the_result_does_not_depend_on_row_order`
shuffles the rows with a fixed seed and asserts equal output;
`test_a_link_to_a_cell_that_is_not_there_is_refused` and one test per
other `TrackFormatError` case, each asserting the cell named in the
message; `test_spans_movie_uses_the_record_s_timepoints_when_given` (a
field whose first frame holds no cell: a track from the first row's
timepoint to the last spans with `field_timepoints=None` and does not when
the record's list starts one timepoint earlier);
`test_four_hundred_thousand_cells_derive_in_bounded_time` builds 400,000
rows (chains with divisions, seeded) and asserts under 30 s. That bound is
a tripwire for a quadratic loop, which takes minutes; §3 measured under a
second, and the test is not a benchmark. *Break it:* number tracks per
field from 1 (the two-field case fails with the colliding id); resolve the
predecessor by `prev_nucleus_id` alone (the reused-id case fails); order
fields with `util.fov.sort_key` (the `"10"`/`"9"` ids swap). *Review:* no
Python loop over tracks or cells; the function reads no file.

**C9 — corrected positions.** `add_positions(links: pd.DataFrame,
centroids: pd.DataFrame, drift: Mapping[str, Mapping[str,
Sequence[float]]]) -> pd.DataFrame`. *Depends on:* nothing. `links` has
the key columns and the two link columns; `centroids` is a frame with
columns `fov, timepoint, nucleus_id, row, col`, the **raw** centroid of
each mask in image pixels (the mean row and column of the mask's pixels,
which is what the per-cell CSV's `shape_centroid_row` and
`shape_centroid_col` hold); `drift` maps a field to a map from timepoint
token to `[row, col]`, the field's **cumulative** drift at that timepoint
in the sign of decision 4, which is exactly the shape of the record's
`fields[fov]["drift"]`. Returns the link table with `corrected_row_px =
round(row + drift_row, 3)` and `corrected_col_px = round(col + drift_col,
3)`, by a merge, not a per-row lookup. It writes no `step_px`: that is
C7's. Raises `TrackFormatError` naming the first cell that has no centroid
or whose field and timepoint have no drift entry; a field with drift
correction off has an entry of `[0, 0]` for every timepoint, written by the
step. *Tests:* `test_corrected_is_raw_plus_cumulative_drift` (a cell at
raw `(10.0, 20.0)` at three timepoints with drift `[0, 0]`, `[3, -1]`, `[6,
-2]`: corrected `(10, 20)`, `(13, 19)`, `(16, 18)`, and after
`derive_track_columns` its `step_px` are NaN, 3.162, 3.162; with zero drift
they are NaN, 0.0, 0.0); `test_drift_is_cumulative_not_per_frame` (the same
drift read as per-frame increments would give `(19, 17)` at the third
timepoint; assert `(16, 18)`);
`test_a_cell_with_no_centroid_is_named`. *Break it:* ignore `drift`; the
first test's corrected positions and steps fail. Subtract instead of add;
the first test fails with `(7, 21)`.

**H1, H2, H3, C8 — the per-track table.** *Depends on:* C7, C9.

`track_table(cells: pd.DataFrame, *, well_timepoints: Sequence[str],
fields: Mapping[str, Mapping], edge_margin_px: int = EDGE_MARGIN_PX) ->
pd.DataFrame`. `cells` is the output of `derive_track_columns`; `fields`
is the record's `fields` object (C10), from which each field's
`timepoints`, `gaps`, `drift` and `shape_px` are read, so Review can call
it with a record it read and the step with one it is building. Returns one
row per track with `TRACK_COLUMNS`. Raises `TrackFormatError` when `cells`
names a field that `fields` lacks. With `i0` and `i1` the timepoint indices
of the track's first and last cells:

- `first_timepoint`, `last_timepoint`: those cells' tokens. `n_cells`: the
  track's rows. `span_frames`: `i1 − i0 + 1`.
- `start`, first rule that holds: `first_frame` when the first timepoint is
  the first of `fields[fov]["timepoints"]`; `born` when `parent_track_id`
  is not missing; `after_gap` when the well timepoint at index `i0 − 1` is
  in `fields[fov]["gaps"]`; else `appeared`.
- `fate`, first rule that holds: `divided` when two or more tracks have
  this one as parent; `present_at_end` when the last timepoint is the last
  of `fields[fov]["timepoints"]`; `before_gap` when the well timepoint at
  index `i1 + 1` is in `fields[fov]["gaps"]`; `left_field` by the edge
  test below; else `lost`.
- The edge test (decision 4): the last cell's raw position is `(r, c) =
  corrected − fields[fov]["drift"][last_timepoint]`; with `[rows, cols] =
  fields[fov]["shape_px"]` and `m = edge_margin_px`, the track left the
  field when `r < m` or `c < m` or `r > rows − 1 − m` or `c > cols − 1 −
  m`. Pixel centres are at integer coordinates from 0 to `rows − 1`, the
  comparisons are strict, and a field whose `shape_px` is null never
  yields `left_field`.
- `cycle_frames`: `span_frames` when `start == "born"` and `fate ==
  "divided"`, else `<NA>`.
- `path_px`: the sum of `step_px` over the track's cells **after its
  first** whose predecessor is exactly one timepoint index earlier. The
  first cell's step, which for a daughter is the distance from its mother,
  belongs to no track's path, and a step across a skipped timepoint is not
  counted. `mean_step_px`: the mean of those same steps, NaN when there are
  none. `net_px`: the distance from the first cell's corrected position to
  the last's. `straightness`: `net_px / path_px`, NaN when `path_px` is 0.
  A track of one cell has `path_px` and `net_px` of 0.0.

`mean_squared_displacement(cells: pd.DataFrame, *, well_timepoints:
Sequence[str], max_lag: int, min_cells: int = 2) -> pd.DataFrame` with
columns `lag` (`Int64`, 1 to `max_lag`, every lag present), `msd_px2`
(`float64`) and `n_tracks` (`Int64`). For each track with at least
`min_cells` cells and each lag, the squared displacements of every pair of
its cells exactly `lag` timepoint indices apart are averaged within the
track; `msd_px2` is the mean of those per-track values and `n_tracks` how
many tracks gave one; a lag with none has NaN and 0. There is no Python
loop over tracks (a self-merge on `track_id` with the index shifted by the
lag, once per lag). `cells` may be a filtered subset, which is how a view
applies its own minimum length.

`cycle_counts(table: pd.DataFrame) -> dict[str, int]` returns `{"complete":
<rows with cycle_frames present>, "born": <rows with start == "born">}`,
the two numbers of the Divisions caption; nothing else counts cycles.

*Tests* (hand-built link tables through `add_positions`,
`derive_track_columns` and `track_table`, with a hand-built `fields`
object; exact expected values throughout). H1,
`test_every_start_and_every_fate`: field shape `[100, 200]`, well `T1` to
`T6`, the field missing `T4`, non-zero drift at the last timepoints, and
one track for each of the four starts and five fates, including a track
whose last raw column is 14.0 (`left_field`), one at exactly 15.0 (`lost`,
the comparison is strict), one at 185.0 (`left_field`, since `200 − 1 − 15
= 184`) and one at 184.0 (`lost`); the corrected columns of those cells
differ from the raw ones by the drift, so a test that forgets to remove the
drift classifies them differently. `test_precedence` asserts that a track
dividing at the field's last timepoint is `divided`, not
`present_at_end`, and that a track whose last cell is 3 px from the edge
at the field's last timepoint is `present_at_end`, not `left_field`. H2,
`test_a_three_four_five_path`: a track through corrected `(0, 0)`, `(3,
0)`, `(3, 4)` has `path_px` 7.0, `net_px` 5.0, `mean_step_px` 3.5,
`straightness` 0.714286; the same raw positions in a field drifting 2 px a
frame give different literals, asserted;
`test_a_step_across_a_skipped_timepoint_is_not_path` (three cells at
indices 0, 1, 3: one step counted); `test_a_daughter_s_path_excludes_the_
jump_from_its_mother`; `test_msd_of_a_straight_walk_is_lag_squared` (1 px
a frame for six frames: `msd_px2` equals `lag²` exactly for lags 1 to 5,
`n_tracks` 1); `test_msd_counts_no_pair_across_a_skip`. H3,
`test_cycle_frames_only_for_born_and_divided`: a track born and still
present at the end, and one present at the first frame that divides, both
have `<NA>`; a born-and-divided track of span 7 has 7; `cycle_counts` on
that table is `{"complete": 1, "born": 2}`. *Break it:* H1: drop the
`left_field` branch (the 14.0 and 185.0 tracks become `lost`); skip the
drift removal (the 184.0 track flips). H2: compute from the raw centroids
(the drifting field's literals change); count every step into `path_px`
(the daughter and skip tests fail). H3: fill `cycle_frames` from
`span_frames` alone. *Review:* the per-track MSD loop of the prototype is
gone; the counts of complete and incomplete cycles come from
`cycle_counts`.

**C1, C8, C10 — the files.** *Depends on:* C7, H1 to H3.

`describe_columns() -> dict[str, dict[str, dict[str, str]]]` returns
`{"links": {column: {"kind": "key" | "stored" | "derived", "unit": "px" |
"frames" | "", "meaning": <one sentence>}}, "tracks": {column: {…}}}` with
one entry per name in `LINK_COLUMNS` and `TRACK_COLUMNS` and no other. It
is the single place a column's kind, unit and sentence are written, used by
the record and by G1's manual table.

`build_record(*, well: str, well_timepoints: Sequence[str], provenance:
Mapping, parameters: Mapping, fields: Mapping[str, Mapping]) -> dict`
returns the record: it adds `format_version` and `columns` itself and
checks the rest, raising `TrackFormatError` naming the first missing or
extra key. The record is one JSON object with exactly these keys:

| Key | Type | Holds |
|---|---|---|
| `format_version` | int | `RECORD_FORMAT_VERSION`; covers the two tables written with it |
| `well` | str | the well label |
| `timepoints` | list of str | the well's ordered timepoints (decision 1) |
| `provenance` | object | `mode` (str), `model` (str), `weights_hash` (str), `trackastra_version` (str, `""` when it could not be read), `drift_correction` (bool), `frame_interval_min` (number or null) |
| `parameters` | object | `edge_margin_px` (int), `tile_max_cells` (int), `node_id_base` (int), `drift_sign` (the string `"corrected = raw + drift"`), `filename_schema` (str), `filename_sep` (str), `nuclear_token` (str) |
| `columns` | object | `describe_columns()` |
| `fields` | object | field token to the object below |

Each value of `fields`:

| Key | Type | Holds |
|---|---|---|
| `status` | str | `tracked`, `split_at_gap`, `tiled`, `skipped` or `failed`. One value: `failed`, else `skipped`, else `tiled` when a tile plan was used, else `split_at_gap` when the field was linked as more than one run, else `tracked`. The first three of `TRACKED_STATUSES` mean the field has rows |
| `reason` | str or null | why, for `skipped` and `failed`; null otherwise |
| `timepoints` | list of str | the timepoints the field has a label image for, in order |
| `gaps` | list of str | every well timepoint not in `timepoints`, in order |
| `shape_px` | `[rows, cols]` or null | the field's image shape (decision 4) |
| `drift` | object | timepoint token to `[row, col]` integers, cumulative, one entry per item of `timepoints`; all `[0, 0]` with drift correction off |
| `drift_not_estimated` | list of str | timepoints whose shift was carried from the previous frame because a frame held no cell (B2) |
| `tiling` | object or null | `{"rows": int, "cols": int, "overlap_px": int}` when tiled |
| `n_cells`, `n_unlinked`, `n_two_parent_conflicts`, `n_cells_shifted_out` | int | cells with a row; cells with no link in either direction; cells the stitch gave two parents (B5); cells whose mask the drift shift pushed wholly outside the frame (B2) |
| `labels_digest` | str or null | C2; null only when the field's label members could not be listed |
| `export_refused` | str or null | `check_ids_fit`'s message when the field was left out of the exchange archive (F2) |

A `skipped` or `failed` field carries every key, with `drift` `{}`,
`tiling` null and the counts 0.

`write_well_tracks(tracks_dir: Path, well: str, links: pd.DataFrame, table:
pd.DataFrame, record: Mapping, *, exchange: Callable[[Path], None] | None =
None) -> None` is the only writer and owns the order (decision 15):

1. Create `tracks_dir`. **Remove the existing record**, if there is one.
   From here until step 5 the well has no record, so a reader treats it as
   untracked; this is what keeps a re-track that is stopped, or whose
   record write fails, from leaving an old record beside new tables.
2. When `links` has no rows (every field `skipped` or `failed`), remove
   any existing links, tracks and exchange files and go to step 5.
3. Write the links file, then the tracks file, each to
   `util.zip_write.staging_path(target)` in the same folder and then
   `os.replace`; a failure removes the staging file and re-raises.
4. When `exchange` is given, call it with `exchange_path(tracks_dir,
   well)`; the callable publishes that file atomically itself (F1). When it
   is `None`, remove an existing exchange file, so no archive describes
   older links.
5. Write the record with `util.json_write.write_json_atomic`, last.

It raises `TrackFormatError` before touching the folder when `links` or
`table` lacks a column, has one too many, or names a field the record does
not; `OSError` from the file system propagates. The edits file is never
read, written or removed here.

`read_links(path: Path) -> pd.DataFrame`, `read_table(path: Path) ->
pd.DataFrame`: the dtypes and conversion above; `TrackFormatError` when the
file is missing, is not gzip, or lacks a column (extra columns are kept as
`string`, so a later version's column does not break this one).
`read_record(path: Path) -> dict`: `TrackFormatError` when the file is
missing, is not a JSON object, or has no integer `format_version`;
`TrackFormatTooNew(found, supported)` when `format_version >
RECORD_FORMAT_VERSION`; no other validation, so a reader tolerates keys it
does not know.

*Tests.* `test_a_write_then_a_read_gives_equal_frames`
(`pandas.testing.assert_frame_equal` with `check_dtype=True`, on tables
holding a field `"001"`, a field `""`, an empty `parent_track_id`, a link
whose `prev_timepoint` is two timepoints earlier, a NaN `step_px` and a
position `12.346`); `test_two_writes_are_the_same_bytes`;
`test_the_links_file_has_exactly_the_documented_columns_in_order` (the
header line of the decompressed file equals `",".join(LINK_COLUMNS)`, and
the same for the tracks file);
`test_a_failed_record_write_leaves_no_record_even_over_an_old_one` (write
a well, then write it again with `write_json_atomic` patched to raise:
`record_path` does not exist, although it did before the second call);
`test_the_record_is_written_after_the_exchange` (an `exchange` callable
that asserts the two CSVs exist and the record does not);
`test_a_well_with_no_tracked_field_has_a_record_and_no_tables` (and tables
that were there before are gone); `test_a_newer_record_is_refused_by_name`
(`format_version` 2: `TrackFormatTooNew` with `found == 2`, `supported ==
1`); `test_an_unreadable_record_is_a_format_error` (truncated JSON; a JSON
list); `test_every_column_is_described_and_nothing_else_is` (the key sets
of `describe_columns()` equal `set(LINK_COLUMNS)` and
`set(TRACK_COLUMNS)`, and the headers of freshly written files equal them
too); `test_build_record_names_a_missing_key` (drop
`provenance["weights_hash"]`); `test_the_record_has_exactly_the_documented_
keys` (top level, `provenance`, `parameters` and one field entry compared
with literal sets). *Break it:* write the record first (the exchange-order
test fails); do not remove the old record at step 1 (the failed-write test
fails); read with pandas' default missing-value handling (the `""` field
comes back missing). *Review:* nothing writes a partial file under its
final name; neither CSV has a `well` column.

**C2 — the key.** *Depends on:* C10.

`label_frames(out_zip: Path, *, schema: str | Sequence[str], sep: str) ->
dict[str, list[LabelFrame]]`, with `LabelFrame` a frozen dataclass
`(fov: str, timepoint: str, member: str, crc: int, size: int)`. It reads
`zipfile.ZipFile(out_zip).infolist()` and opens no member. A member is a
label image when its name has no `/` and no leading `.`, its suffix passes
`util.image_exts.is_group_image`, and its name without the suffix ends in
`_labels` — the rule `pipeline/auto_threshold.py::_index_members` applies
to the same archive. Its field and timepoint are
`pipeline.incremental_keys.fov_tp_from_name(<name with "_labels" removed>,
schema=schema, sep=sep)` (decision 2): the suffix is removed **first**,
because with a separator other than `_` and the timepoint in the last slot
the suffix would otherwise be read as part of the token. An absent field or
timepoint is the empty string, as the per-cell CSV has it; this is not
`_SchemaReader.group_key`, which substitutes `"0"`. The result maps each
field to its frames in `util.timepoint.sort_key` order. Raises
`TrackFormatError` when the archive cannot be opened, and when two label
members give the same `(fov, timepoint)`, naming both.

`frame_checksum_text(timepoint: str, crc: int, size: int) -> str` returns
`f"{timepoint}:{crc:08x}:{size}"` (decision 3). `frame_checksums(out_zip,
*, schema, sep) -> dict[tuple[str, str], str]` maps `(fov, timepoint)` to
that string. `frame_checksum(out_zip, fov: str, timepoint: str, *, schema,
sep) -> str` returns one, raising `TrackFormatError` when the archive has
no such frame (L1 calls it). `field_digests(out_zip, *, schema, sep) ->
dict[str, str]` maps each field to the first 20 hex digits of the SHA-256
of its frames' checksum strings joined by `"\n"`, encoded as UTF-8, in
timepoint order (decision 3). The member's name is not hashed.

`labels_match(record: Mapping, fov: str, labels_digest: str) -> bool`: the
record has the field, its status is in `TRACKED_STATUSES`, and its
`labels_digest` equals the argument. Review's staleness check (C4) is this
and nothing more.

`field_is_current(record: Mapping, fov: str, *, labels_digest: str, mode:
str, model: str, weights_hash: str, trackastra_version: str,
drift_correction: bool, tile_max_cells: int) -> bool`: `labels_match`, and
each of the five provenance values equals the record's `provenance` entry
of the same name, and `tile_max_cells` equals the record's
`parameters["tile_max_cells"]`. A key missing from the record is a
mismatch. A `failed` or `skipped` field is therefore never current, so it
is tried again on the next run, which is what lets a host whose weights
were missing recover after a bootstrap. Three recorded values are
deliberately **not** keys, each for a reason the roster states:
`frame_interval_min` (no link depends on it; the record of a re-written
well takes the new value), `edge_margin_px` (it decides `fate` only, and
the per-track table is rebuilt from the links on every write), and
`node_id_base` (the exchange archive is rewritten on every write).

Because `field_is_current` decides reuse, register it in
`tests/test_reuse_is_keyed_completely.py`: add `"field_is_current"` to
`REUSE_PRIMITIVES` and a `REUSE_CONTRACTS["track_tables.field_is_current"]`
entry whose keys are the seven keyword names, each with its reason. The
`DECISION_SITES` entry `"pipeline/tracking.py::track_well":
"track_tables.field_is_current"` is added by B8's commit, not this one:
the site scan fails on a rostered site that calls no primitive (decision
20). A primitive with no caller yet passes that scan.

*Tests.* In `tests/test_track_tables.py`, on zips the test builds with
`zipfile` (stored members with real bytes, plus a `.DS_Store`, an
`__MACOSX/._x_labels.tif`, a directory entry, an `_overlay` member and a
`_tophat` member, none of which may appear in the result):
`test_frames_are_listed_per_field_in_timepoint_order` (tokens `T2` and
`T10`, members added in the other order);
`test_the_suffix_is_removed_before_the_name_is_parsed` (separator `-`,
schema ending in `timepoint`: the token is `T01`, not `T01_labels`);
`test_a_checksum_is_timepoint_crc_size` (the literal string for known
bytes, the CRC from `zlib.crc32`);
`test_the_digest_is_the_documented_hash` (equal to a value the test
computes from the rule); `test_changing_one_frame_s_bytes_changes_its_
field_only`; `test_removing_a_timepoint_changes_the_digest_with_the_rest_
untouched`; `test_a_copied_archive_matches` (through
`datasets.core.containers.copy_container_members`);
`test_members_renamed_to_another_well_match` (every member renamed as
Merge plates renames them, same bytes);
`test_two_label_images_for_one_frame_are_refused`;
`test_no_member_is_opened` (`ZipFile.open` and `ZipFile.read` patched to
raise). In `tests/test_reuse_is_keyed_completely.py`: a parametrised
`test_changing_one_tracking_key_alone_declines_the_reuse` over the seven
contract keys (each mutated alone on a record that is current, with a
`_track_case(key)` helper that raises `AssertionError` for a key it has no
mutation for, as the file's other helpers do),
`test_a_matching_tracking_key_reuses`,
`test_a_failed_or_skipped_field_is_never_current`, and
`test_the_tracking_roster_names_every_key_the_decision_takes` (the
keyword-only parameters of `field_is_current`, read with `inspect`, equal
the contract's keys). *Break it:* hash the member name too (the
renamed-well test fails); hash timepoints only (the changed-bytes test
fails); drop `weights_hash` from the comparison (its parametrised case
fails). *Review:* no member is decompressed; no second filename parser.

**C11 — the plate block.** *Depends on:* D1 (the flags are its source);
committed with or after D1. *Files:* `pipeline/tracking_launch.py`,
`process_microscopy.py` (`write_pipeline_info` and its one call in
`main`), `review/domain/viewer_state.py` (`read_pipeline_info`),
`datasets/merge_plates/merge_plates_compute.py` (`_UNMERGEABLE_BLOCKS`).
The helpers live in `pipeline/tracking_launch.py` and not in
`pipeline/track_tables.py`, because `process_microscopy.py` imports them
and must not import pandas for it.

`TRACKING_BLOCK = "tracking"`, `TRACKING_BLOCK_FORMAT_VERSION = 1`.
`tracking_block(*, mode: str, model: str, drift_correction: bool,
frame_interval_min: float | None) -> dict` returns `{"format_version": 1,
"mode": …, "model": …, "drift_correction": …, "frame_interval_min": …}`,
the same key names as the record's `provenance`. It states what the run
asked for; per-well outcome is the record's. `carry_tracking_block(info:
dict, info_path: Path, tracks_dir: Path) -> None` implements decision 16
for a run that does not track: when `info` has no `tracking` key, the
existing file at `info_path` parses to an object holding one, and
`tracks_dir` holds at least one `*_record.json`, it copies that block into
`info`; otherwise it does nothing, so the rewrite drops the block. An
unreadable existing file carries nothing and raises nothing.
`write_pipeline_info` gains a keyword `tracking: dict | None = None` and,
after `preserve_existing_user_blocks`, sets `info["tracking"] = tracking`
when it is given and calls `carry_tracking_block(info, p, output_dir /
"tracks")` when it is not. `main` passes `tracking_block(…)` built from
D1's flags when `--track` is set. The file is written before any well is
processed (`main` calls `write_pipeline_info` before the image work), so
the block is on disk for the whole run. The key is not added to
`pipeline.sidecar.USER_SIDE_BLOCKS`: it is the run's, not the user's.

`tests/test_sidecar_blocks_are_merge_rostered.py` finds every `*_BLOCK`
string constant under `pipeline/` and requires it on the plate-merge
roster, so the same commit adds `("tracking", "tracking settings")` to
`_UNMERGEABLE_BLOCKS`. `read_pipeline_info` returns a whitelisted
dictionary as its fourth element; add `"tracking":
(dict(data["tracking"]) if isinstance(data.get("tracking"), dict) else
None)` beside the `nanowell` entry.

*Tests.* `tests/test_track_pipeline_info.py` (fast lane):
`test_a_tracking_run_writes_the_block` (call `write_pipeline_info` with
`tracking=tracking_block(mode="ilp", model="ctc", drift_correction=False,
frame_interval_min=None)`; the file's `tracking` equals the literal
dictionary); `test_a_run_without_tracking_writes_none`;
`test_the_block_is_kept_while_a_record_exists` (file with a block, a
`tracks/A01_record.json` present, rewrite with `tracking=None`: the block
is unchanged); `test_the_block_is_dropped_when_no_record_exists` (same,
with `tracks/` empty or absent: no `tracking` key);
`test_a_tracking_run_replaces_an_older_block`;
`test_review_reads_the_block` (`read_pipeline_info` on a folder with the
block: the fourth element's `tracking` equals it, and is `None` for a
folder without). *Break it:* carry the block unconditionally (the dropped
test fails); write it unconditionally (the none test fails). *Review:*
nothing here imports `pipeline.track_tables` into `process_microscopy.py`.

**F2 — node ids.** *Depends on:* nothing. `node_id(timepoint_index: int,
nucleus_id: int, base: int = NODE_ID_BASE) -> int` returns
`timepoint_index * base + nucleus_id`, raising `TrackingRefused` when
`timepoint_index < 0` or `nucleus_id` is not in `1 … base − 1`.
`decode_node_id(node_id: int, base: int) -> tuple[int, int]` returns
`divmod(node_id, base)` as `(timepoint_index, nucleus_id)`; `base` is
required, with no default, so a decoder must read it from the file
(§9.1). `check_ids_fit(max_nucleus_id: int, base: int, *, fov: str) ->
None` raises `TrackingRefused(f"field {fov} has a nucleus id of
{max_nucleus_id}, above the {base − 1} an exported id can hold")` when
`max_nucleus_id >= base`; the step catches it per field, tracks the field
normally, leaves it out of the exchange archive and writes the message to
the field's `export_refused`. `fits_editor(max_timepoint_index: int,
max_nucleus_id: int, base: int) -> bool` is `max_timepoint_index * base +
max_nucleus_id <= MAX_EDITOR_NODE_ID` (decision 6); L5's button asks it.
`timepoint_index` is the well's, zero-based (decision 1). *Tests:*
`test_ids_round_trip` at timepoint 0 and 500 with ids 1 and 999,999 (and
the literal `500_999_999`); `test_an_id_that_does_not_fit_is_refused_by_
field` (id 1,000,000, field `"003"`: the exact message);
`test_decode_uses_the_base_it_is_given` (an id made with base 10,000,000
decodes to its parts with that base and to different ones with the
constant); `test_the_editor_limit` (index 2147 with id 483,647 fits, id
483,648 does not). *Break it:* decode with the constant instead of the
argument.

### 9.4 The step (B) — `pipeline/tracking.py`

Trackastra cannot be imported in any lane here. So the step is small
functions that take arrays, tables or paths, each tested without
Trackastra, and one function, `link_stack`, that calls it. Nothing below
about Trackastra's behaviour goes beyond what §3 measured; each further
assumption is marked **to confirm in A1**. Test file:
`tests/test_track_step.py`, fast lane, in no roster of `tests/_lanes.py`.
`networkx` reaches the test environment only as a dependency of
scikit-image, so a test that builds a graph starts with
`pytest.importorskip("networkx")`.

The module imports the standard library, numpy and
`pipeline.track_tables` at module scope; `tifffile`, `skimage`, `torch`,
`trackastra`, `networkx` and `geff` are imported inside the functions that
use them (§9.0 rule 7). It defines `class FieldSkipped(Exception)` (a
field that cannot be tracked for a reason that is not a fault; its message
becomes the field's `reason`) and `TrackingUnavailable` (A4). It does not
import `process_microscopy.py`: a module under `pipeline/` never imports
the orchestrator (`pipeline/nanowell_task.py` has its helpers passed in
for that reason), and this one runs in another process, so nothing can be
passed in. The one helper it needs from there is therefore moved: B1 moves
`_grouping_channel_idx` and `_is_nuclear_filename` from
`process_microscopy.py` to `util/schema.py` as `channel_slot(schema:
Sequence[str]) -> int | None` and `is_nuclear_name(name: str, *,
nuclear_token: str, channel_idx: int | None, sep: str) -> bool`, bodies
unchanged, and `process_microscopy.py` keeps its two private names as
one-line bindings to them, so no caller there changes.

Row order within this section: B1, B4, B2, B5, B3 with B7, B8; B6 is not
a commit of its own (decision 20).

**B1 — reading.** *Depends on:* C2. *Files:* `pipeline/tracking.py`,
`util/schema.py`, `process_microscopy.py` (the move above).

`list_well_frames(in_zip: Path, out_zip: Path, *, schema, sep,
nuclear_token: str) -> WellFrames`, a frozen dataclass with `timepoints:
tuple[str, ...]` (the well's, decision 1; B4 defines it), `labels:
dict[str, list[LabelFrame]]` (`track_tables.label_frames`), and `raw:
dict[str, str]` mapping the base name of each nuclear image in `in_zip` to
its member name. An input member counts when
`util.image_exts.is_run_input_member(name)` is true (which leaves out
directory entries, `.DS_Store`, AppleDouble `._*` files and `__MACOSX/`)
and `util.schema.is_nuclear_name(base, …)` is true; members may sit in
sub-folders and are judged by base name, the first occurrence of a base
name winning, as `find_image_groups_in_zip` does. It reads names only.

`read_field_stacks(in_zip: Path, out_zip: Path, frames: WellFrames, fov:
str, *, max_bytes: int | None = None) -> FieldStacks`, a dataclass with
`fov: str`, `timepoints: tuple[str, ...]` (the field's, in order),
`labels: np.ndarray` `(T, Y, X)` `int32`, `images: np.ndarray` `(T, Y,
X)`, and `shape_px: tuple[int, int]`. The raw frame of a label member
`<stem>_labels<ext>` is the input member whose base name is
`<stem><ext>`: the pipeline names the label image after the nuclear image
it segmented (`pipeline/output_images.py::build_processed_output_path`),
so the pairing needs no channel list and cannot pick up a group the
pipeline skipped. Frames are read with `tifffile` from the archives, never
from a sibling folder. `images` keeps the frames' own dtype when they all
share one and is `float32` otherwise; what dtype Trackastra accepts is
**to confirm in A1**. Raises `FieldSkipped`, before reading any pixel
where it can, with these messages: `no raw image <stem><ext> in
<in_zip name> for <label member>`; `<member> is <shape>, the field's
other frames are <shape>` (labels or raw); `<member> is not a 2-D image`;
and the memory refusal below. A label member that cannot be decoded
raises its own error, which B8 records as `failed`.

`field_memory_bytes(n_frames: int, shape_px: tuple[int, int],
image_itemsize: int) -> int` returns `2 * n_frames * rows * cols * (4 +
image_itemsize)`: the label and image stacks, each held raw and
drift-corrected. `stack_limit_bytes() -> int` returns the smaller of
`float(os.environ.get("ALLWELL_TRACK_MAX_STACK_GB", "8")) * 2**30` and
half of `pipeline.nanowell_parallel.memory_available()` when that is not
`None`, which is how "would not fit the node's memory" (§5.2) and a fixed
ceiling are one rule. `read_field_stacks` reads each archive's first frame
header for the shape and dtype, and raises `FieldSkipped(f"the field's
stacks need {need_gb:.1f} GB and the limit here is {limit_gb:.1f} GB
(ALLWELL_TRACK_MAX_STACK_GB)")` when `field_memory_bytes` exceeds
`max_bytes` (default `stack_limit_bytes()`).

*Tests.* Zips built by the test with `tifffile` and `zipfile`, which also
hold a `.DS_Store`, a `._` sidecar with a `.tif` suffix, a `__MACOSX/`
member, a directory entry, a second channel's images and an `_overlay`
output: `test_two_fields_interleaved_read_in_timepoint_order` (tokens
`T2`, `T10`; members written in another order; assert `timepoints ==
("T2", "T10")` and a distinguishing pixel value of each named frame, for
labels and images); `test_the_raw_frame_is_found_by_the_label_s_own_name`
(the nuclear image sits in a sub-folder of the input archive);
`test_a_missing_raw_frame_skips_the_field_and_names_the_file` (exact
message); `test_frames_of_two_shapes_skip_the_field`;
`test_a_stack_over_the_limit_is_refused_with_both_sizes` (`max_bytes=1`);
`test_the_limit_is_the_smaller_of_the_setting_and_half_the_memory`
(`memory_available` patched to 4 GiB with the variable at 8: 2 GiB;
patched to `None`: 8 GiB); `test_the_moved_helpers_answer_as_before`
(`process_microscopy._is_nuclear_filename` and `util.schema.is_nuclear_
name` agree on a channel-slot schema and on the substring fallback).
*Break it:* sort timepoints as strings (the `T2`, `T10` order fails);
find the raw frame by field and timepoint among every input image (the
second channel's image is read and the pixel assertion fails). *Review:*
no predicate judges a member it is not entitled to (CLAUDE.md §7.1).

**B4 — timepoints and gaps.** *Depends on:* B1.

`well_timepoints(in_zip: Path, out_zip: Path, *, schema, sep,
nuclear_token: str) -> list[str]` (decision 1): the union of the
timepoints of the nuclear images in `in_zip` (B1's rule, parsed with
`fov_tp_from_name`) and of the label frames in `out_zip`, ordered with
`util.timepoint.sort_key`, which is the order the pipeline lists
timepoints in. The index of a token in this list is the zero-based
timepoint index. It is computed from the two archives and not read from
`pipeline_info.json`: that file is written from the input folder the run
was handed, which in a batched run is one batch. A timepoint with a raw
image and no label image in a field is a gap in that field, so a timepoint
whose segmentation failed in every field is still in the list.
`list_well_frames` fills `WellFrames.timepoints` with it.

`field_gaps(field_timepoints: Sequence[str], well_timepoints:
Sequence[str]) -> list[str]`: every well timepoint the field lacks, in
order (the record's `gaps`). `split_at_gaps(field_timepoints,
well_timepoints) -> list[list[str]]`: the field's timepoints cut into runs
of consecutive well indices. Each run is linked on its own; no link is
made between runs. A run of one timepoint is not linked and gives tracks
of one cell.

*Tests.* `test_the_well_s_timepoints_are_the_union_of_raw_and_labels`
(field 1 has labels for `T1` to `T3`, field 2 for `T2` to `T4`, raw images
exist for `T5` in both with no labels: the list is `T1` to `T5`);
`test_a_timepoint_that_failed_in_every_field_is_still_a_gap` (the same
fixture: `field_gaps` of field 1 is `["T4", "T5"]`);
`test_runs_are_cut_at_every_missing_timepoint` (well `T1` to `T6`, field
missing `T4`: `[["T1", "T2", "T3"], ["T5", "T6"]]`);
`test_no_link_crosses_a_gap` (through B8's `track_field` with a linker
that links every cell to the nearest cell of the previous frame it is
given: no row at `T5` has a `prev_timepoint`, and the cells at `T5` and
`T6` carry timepoint indices 4 and 5 when encoded with `node_id`, not 3
and 4). *Break it:* return one run from `split_at_gaps`; the no-link test
fails. Take the union over label frames only; the failed-everywhere test
fails.

**B2 — drift.** *Depends on:* B1.

`estimate_drift(labels: np.ndarray) -> tuple[np.ndarray, list[int]]`:
`labels` is a field's `(T, Y, X)` stack over **all** its timepoints in
order, gaps ignored, so one field has one coordinate system and a
correction that links across a gap measures a real distance. Returns
`drift`, `(T, 2)` `int64`, and the list of frame indices whose shift was
not estimated. `drift[t]` is the **cumulative** `(row, col)` shift that
registers frame `t` onto frame 0; `drift[0]` is `(0, 0)`. Sign (decision
4): the content of frame `t` is moved by `+drift[t]` to line up with frame
0, so `corrected position = raw position + drift[t]`. For `t ≥ 1` the
shift is the rounded first return value of
`skimage.registration.phase_cross_correlation(reference, moving,
upsample_factor=1, normalization=None)`, with `moving = labels[t] > 0` and
`reference` the corrected mask of the latest earlier frame that held a
cell; because the reference is already in frame 0's coordinates, the value
returned is cumulative and is not added to the previous one.
`normalization=None` is required: on synthetic discs with cell jitter, the
library's default (`"phase"`) recovered none of five known shifts and
`None` recovered all five (run while writing this row, scikit-image 0.24;
the probe's own setting was not recorded). When `labels[t]` holds no cell,
or no earlier frame held one, the frame is not estimated: it takes
`drift[t − 1]`, its index is returned in the list, and it is not used as a
reference. The image is never read.

`apply_shift(a: np.ndarray, d_row: int, d_col: int) -> np.ndarray`: a new
array of the same shape and dtype with the content moved by `(d_row,
d_col)` and zeros where nothing moved in; integer slicing only, no
interpolation, so every surviving label value is unchanged.
`correct_stacks(stacks: FieldStacks, drift: np.ndarray) ->
tuple[np.ndarray, np.ndarray, int]` applies each frame's shift to labels
and images and returns them with the number of cells whose mask no longer
has any pixel in the frame (the record's `n_cells_shifted_out`). Such a
cell still gets a row (B7 builds rows from the **uncorrected** masks) with
no link. With drift correction off the step uses a zero `drift` and the
stacks as read.

*Tests.* `test_known_shifts_are_recovered_with_the_documented_sign` (a
stack of 40 discs, seeded, each frame's discs moved together by `(3, −5)`,
`(−7, 2)`, `(12, 9)` relative to frame 0 **plus** an independent jitter of
up to 2 px per cell: `drift` equals `[[0, 0], [−3, 5], [7, −2], [−12,
−9]]` exactly); `test_drift_is_cumulative` (frames moved by `(2, 0)` each
relative to the previous one: `[[0, 0], [−2, 0], [−4, 0], [−6, 0]]`);
`test_the_image_is_never_read` (the function takes no image; and
`correct_stacks` on an image with a constant offset of 30,000 returns
that image shifted, values intact);
`test_an_empty_frame_carries_the_previous_shift_and_is_reported` (frame 2
all zero: `drift[2] == drift[1]`, the list is `[2]`, and frame 3 is still
recovered exactly); `test_a_shift_keeps_every_label_value` (the set of
label values after `apply_shift` is a subset of before, and the pixel
count of an interior label is unchanged);
`test_a_cell_pushed_off_the_frame_is_counted`. *Break it:* use the
default normalisation (the jitter case fails); accumulate the returned
shifts (the cumulative case doubles); flip the sign (every literal
fails). *Review:* no interpolation anywhere; the masks, not the image,
are what is registered.

**B5 — tiling.** *Depends on:* B2.

`TilePlan`, a frozen dataclass: `rows: int`, `cols: int`, `overlap_px:
int`, `shape_px: tuple[int, int]`, `row_edges: tuple[int, ...]` (`rows +
1` values), `col_edges: tuple[int, ...]` (`cols + 1` values), with
`row_edges[i] = (i * H) // rows` and `col_edges[j] = (j * W) // cols`.
Tile `(i, j)` has index `i * cols + j`. Its **core** is rows
`[row_edges[i], row_edges[i + 1])` by columns `[col_edges[j], col_edges[j
+ 1])`: the cores partition the field, so every point is in exactly one.
Its **window** is the core widened by `overlap_px` on each side and
clipped to the image. Methods: `core(index) -> tuple[int, int, int, int]`
and `window(index)` (`row0, row1, col0, col1`, half-open), and
`owner(row: float, col: float) -> int`, the tile whose core contains the
point.

`cell_centroids(labels: np.ndarray, timepoint_indices: Sequence[int]) ->
pd.DataFrame` with columns `t` (frame index in the stack), `nucleus_id`,
`row`, `col`, `area`, by `np.bincount` per frame, no per-cell loop. It is
the one centroid function of the step: called on the uncorrected stack it
feeds C9, and on the corrected stack it feeds tiling.

`overlap_px(centroids: pd.DataFrame) -> int`: `max(64, ceil(3 * median
diameter))`, the diameter of a cell being `2 * sqrt(area / π)` and the
median taken over every cell of every frame.

`plan_tiles(centroids: pd.DataFrame, shape_px: tuple[int, int], *,
max_cells: int = TILE_MAX_CELLS) -> TilePlan | None`. `None` when no frame
of the field holds more than `max_cells` cells. Otherwise grids are tried
in the order `(1, 2), (2, 2), (2, 3), (3, 3), (3, 4), …`: `(a, b)` with
`a ≤ b`, `b` growing when `a == b` and `a` otherwise, `b` being the number
of tiles along the image's longer side (columns when `W ≥ H`). A tile's
count in a frame is the number of cells whose corrected centroid lies in
its **window**, because the window is what the linker is given. The first
grid whose every tile's busiest frame is at or under `max_cells` is
returned. The search stops with `FieldSkipped(f"too dense to tile: a
{a} × {b} grid still has {n} cells in one tile, and smaller tiles would
be narrower than twice the {overlap} px overlap")` when the next grid
would make a core narrower than `2 * overlap_px` on either side. A field
is therefore never linked whole above the threshold and never dropped
without a reason.

`tile_labels(labels: np.ndarray, centroids: pd.DataFrame, plan: TilePlan,
index: int) -> np.ndarray`: the window's crop of the label stack, with
every cell whose centroid is outside the window set to 0. A cell whose
centroid is inside the window keeps the pixels that fall inside it, cut at
the window's edge; a sliver of a cell that belongs to a neighbouring
window is not offered to the linker.

*Edges.* Every link, from a whole field or a tile, is a row of an *edge
table*: a frame with columns `t_prev, id_prev, t_next, id_next` (`int64`;
`t` is the frame index in the stack that was linked, `id` the label
value, which is the `nucleus_id`) and `weight` (`float64`, NaN when the
linker gave none). `link_stack` (B3) returns one; this is where a
Trackastra node's `time` and `label` become `(frame index, nucleus_id)`,
and B7 turns the frame index into a timepoint token.

`stitch(tile_edges: Sequence[pd.DataFrame], centroids: pd.DataFrame, plan:
TilePlan) -> tuple[pd.DataFrame, int]`: `tile_edges[k]` is tile `k`'s edge
table, in whole-stack frame indices and field label values (labels are
never relabelled, so tiles agree on them). An edge is kept only from the
tile `k` for which `plan.owner(centroid of (t_prev, id_prev)) == k` (the
rule §3 scored). After that, a cell `(t_next, id_next)` with more than one
kept edge keeps one: the highest `weight`, NaN counting as lowest; then
the edge from the tile that owns the **later** cell's centroid; then the
lowest tile index. Returns the stitched edge table, sorted by `t_next`,
`id_next`, and the number of cells that had more than one kept edge (the
record's `n_two_parent_conflicts`). A cell with two **children** is a
division and is untouched.

*Tests.* `test_tile_cores_partition_the_field` (for a 3 × 4 plan on a
1000 × 1300 field, every pixel of a coarse grid has exactly one owner, and
the edges are the literals the formula gives);
`test_a_field_under_the_threshold_is_not_tiled`;
`test_the_grid_grows_in_the_documented_order_until_every_window_fits`
(1,000 seeded centroids on a 2048 × 2048 field, `max_cells=400`: the
returned `(rows, cols)` equals the first grid of the sequence that the
test's own count accepts, and the test asserts by its own count that the
grid before it does not fit);
`test_counts_use_the_window_not_the_core` (cells packed along a core
boundary: counted by core the grid would be `(1, 2)`, by window it is
`(2, 2)`); `test_a_field_too_dense_to_tile_is_skipped_with_the_numbers`;
`test_the_overlap_is_three_diameters_or_64` (cells of area 1,256: 120;
cells of area 79: 64); `test_a_tile_s_labels_drop_cells_centred_outside_
its_window`; and for `stitch`, hand-built edge tables with no Trackastra
and no networkx: `test_a_cell_walking_across_a_boundary_is_one_chain`
(each of its links is offered by both tiles; the stitched table has each
once, and through B7 and C7 the cell has one `track_id`);
`test_a_link_from_a_tile_that_does_not_own_the_earlier_cell_is_dropped`
(offered only by the non-owner: absent from the result);
`test_two_parents_keep_the_heavier_link_and_are_counted` (the lighter
link is in the tile listed **first**, so "first tile wins" keeps the wrong
one; count is 1); `test_equal_weights_go_to_the_later_cell_s_owner`;
`test_a_division_is_not_a_conflict` (count 0, both children kept).
*Break it:* keep edges from every tile (the dropped-link test fails);
resolve conflicts by tile order (the heavier-link test fails); count by
core (the window test fails).

**B3, B7 — linking and mapping.** *Depends on:* B5 (the edge table), A4's
`weights_path` (written in this row's commit if A4 has not landed).

`graph_to_edges(graph) -> pd.DataFrame`: an edge table from the graph
`model.track` returns. For each graph edge `(u, v)`, `t_prev` and
`id_prev` are node `u`'s `time` and `label` attributes and `t_next`,
`id_next` node `v`'s; node ids and node order are never used. §3 measured
that nodes carry `time`, `label`, `coords` and `weight`; it did not record
whether edges carry a score. So `weight` is the edge's `weight` attribute
when it has one, else node `v`'s `weight`, else NaN; which of the three
Trackastra provides is **to confirm in A1**, as is that `time` is the
frame's index in the stack passed. An edge whose `time` values are not
`t_next > t_prev` raises `TrackFormatError`.

`link_stack(images: np.ndarray, labels: np.ndarray, *, mode: str, model:
str, device: str = "auto") -> pd.DataFrame` is the only function that
imports Trackastra and Torch. In order: `ValueError` for a `mode` not in
`MODES = ("greedy", "greedy_nodiv", "ilp")` or a `device` not in `("auto",
"cpu", "cuda")`; `weights_path(model)` (raising `TrackingUnavailable`
before any import); import `torch` and `trackastra`, an `ImportError`
becoming `TrackingUnavailable(f"the tracking environment cannot import
{name}: run Bootstrap")`; resolve `auto` to `"cuda"` when
`torch.cuda.is_available()` and `"cpu"` otherwise;
`Trackastra.from_pretrained(model, device=device,
download_dir=str(weights_root()))`; `model.track(images, labels,
mode=mode)`, taking the first element of the returned pair; return
`graph_to_edges(graph)`. The loaded model is cached in a module-level
dictionary keyed `(model, device)`, so a well loads it once.

`edges_to_links(edges: pd.DataFrame, cell_ids: Sequence[np.ndarray],
timepoints: Sequence[str], fov: str) -> pd.DataFrame` (B7): `cell_ids[t]`
is the sorted array of label values present in the **uncorrected**
`labels[t]`; `timepoints[t]` is that frame's token. Returns a frame with
the key columns and the two link columns, one row for **every** cell of
`cell_ids`, whether or not any edge names it: `prev_timepoint =
timepoints[t_prev]` and `prev_nucleus_id = id_prev` for a cell that is
some edge's `(t_next, id_next)`, both missing otherwise. Raises
`TrackFormatError` when an edge names a cell that `cell_ids` does not hold
or when a cell is the `next` of two edges.

*Tests.* `test_a_graph_is_read_by_time_and_label_never_by_node_order`
(`importorskip("networkx")`; node ids are shuffled integers and labels are
not in id order, so a mapper that uses node ids yields other pairs; the
expected edge table is a literal);
`test_an_edge_s_weight_falls_back_to_the_later_node` (three edges: one
with an edge weight, one with only a node weight, one with neither:
`[0.9, 0.4, NaN]`); `test_every_cell_gets_a_row` (edges that leave out one
cell the masks hold: its row exists with both link columns missing, and
after C7 it has its own `track_id` and `track_n_cells` 1);
`test_a_division_gives_two_rows_one_predecessor`;
`test_an_edge_to_a_cell_that_is_not_in_the_masks_is_refused`;
`test_link_stack_passes_the_root_as_download_dir` (a stand-in
`trackastra` module in `sys.modules` whose `from_pretrained` records its
arguments and whose `track` returns a small graph, with a stand-in
`torch`: `download_dir == str(weights_root())`, `device == "cpu"` when
asked, and the model is constructed once across two calls);
`test_an_unknown_mode_is_refused_before_anything_is_imported`. One test
with `pytest.importorskip("trackastra")` runs `link_stack` on A5's frames
and compares with `expected`; it skips in every lane here. *Break it:*
build rows from the edges only (the every-cell test fails); read
`id_prev` from the node id (the node-order test fails).

**B8 — the command.** *Depends on:* everything above in §9.3 and §9.4;
F1 adds the exchange callable later. *File:* `pipeline/tracking.py`.

```
python -m pipeline.tracking
    --in_zip PATH --out_zip PATH --tracks_dir PATH --well WELL
    --filename_schema SCHEMA --filename_sep SEP --nuclear_token TOKEN
    --mode {greedy,greedy_nodiv,ilp} --model {general_2d,ctc}
    [--no_drift] [--interval_min FLOAT] [--device {auto,cpu,cuda}]
python -m pipeline.tracking --self_test
python -m pipeline.tracking --fetch_weights
```

`--filename_schema`, `--filename_sep` and `--nuclear_token` are the
pipeline's own spellings (`pipeline/cli_args.py`) and take the values the
pipeline used after its own normalisation, so D1 passes them through.
`--mode` defaults to `greedy`, `--model` to `general_2d`, `--device` to
`auto`; the first seven are required unless `--self_test` or
`--fetch_weights` is given, and argparse's own error (exit 2) reports a
missing one. `MODES` and `MODELS` are the `choices`.

`PROGRESS_FIELD = "Well {well}: tracking field {i} of {n}"` and
`PROGRESS_DONE = "Well {well}: tracked {k} of {n} fields"` are module
constants; D4 imports them. `i` counts from 1 over the well's fields in
ascending string order (decision 5), and the field line is printed, and
flushed, before each field whether it is linked or carried. `k` is the
number of fields whose status is in `TRACKED_STATUSES`.

`track_field(stacks: FieldStacks, well_timepoints: Sequence[str], *, mode:
str, model: str, drift_correction: bool, device: str = "auto", max_cells:
int = TILE_MAX_CELLS) -> tuple[pd.DataFrame, dict]` returns the field's
link table with corrected positions and its record entry without
`labels_digest`. In order: `estimate_drift` on the whole stack (or zeros);
`correct_stacks`; `cell_centroids` on the uncorrected stack (for C9) and
on the corrected one (for tiling); `split_at_gaps`; `plan_tiles` on the
corrected centroids of the whole field, so one plan serves every run; for
each run of two or more frames, `link_stack` on the corrected run, whole
or per tile through `tile_labels` and the image window, with each tile's
edges moved to whole-stack frame indices and then `stitch`; concatenate
the runs' edges; `edges_to_links`; `add_positions`. `FieldSkipped`
propagates to the caller.

`track_well(*, in_zip: Path, out_zip: Path, tracks_dir: Path, well: str,
schema: str, sep: str, nuclear_token: str, mode: str, model: str,
drift_correction: bool, interval_min: float | None, device: str = "auto",
exchange: Callable | None = None) -> dict` does the well and returns the
record it wrote:

1. `weights_hash(model)` and `linker_versions()`. `TrackingUnavailable`
   here is caught: a record whose every field is `skipped` with the
   exception's message is written (no tables), and the exception is
   re-raised for `main`.
2. `list_well_frames`, `field_digests`, and the existing record through
   `read_record` when there is one. An existing record that raises
   `TrackFormatError` or `TrackFormatTooNew` is logged in one line and
   treated as absent, so the well is tracked whole and the unreadable
   record is replaced.
3. For each field, in order, after its progress line: when
   `field_is_current(old_record, fov, labels_digest=…, mode=…, model=…,
   weights_hash=…, trackastra_version=…, drift_correction=…,
   tile_max_cells=TILE_MAX_CELLS)` holds and the old links file reads, the
   field's **stored** columns are taken from the old links file and its
   record entry is copied as it is; otherwise `read_field_stacks` and
   `track_field`. `FieldSkipped` makes the entry `skipped` with its
   message; any other exception from one field makes it `failed` with
   `"<ExceptionType>: <message>"`, the traceback goes to the log, and the
   well goes on. `TrackingUnavailable` from `link_stack` is not caught per
   field: it ends the well as in step 1.
4. Concatenate every field's link table and run `derive_track_columns` on
   the **whole well** with the record's `field_timepoints`, then
   `track_table`. Track ids are thus renumbered across carried and new
   fields by the one rule; a carried field's ids can change when another
   field's track count does, which is why ids are never stored anywhere
   but these files.
5. `build_record` and `write_well_tracks(…, exchange=exchange)`.

`main(argv: Sequence[str] | None = None) -> int` parses, dispatches
`--self_test` (A5) and `--fetch_weights` (A4), else calls `track_well` and
prints the done line. Exit codes: 0 when a record was written by a normal
finish, even with `failed` or `skipped` fields; 2 on `TrackingUnavailable`
(the all-skipped record is on disk); 1 on any other exception, after
printing it. `if __name__ == "__main__": raise SystemExit(main())`.

*Tests.* `main([...])` run in-process on zips the test builds (two fields,
`"1"` and `"2"`, six timepoints, field `"2"` missing one), with
`link_stack` patched to a nearest-centroid linker that returns an edge
table and counts its calls, and `weights_hash` and `linker_versions`
patched to constants: `test_the_three_files_are_written_and_read_back`
(the links file has one row per mask of both fields and the literal
`track_id` of two named cells; the record's field `"2"` has status
`split_at_gap` and the literal `gaps`);
`test_the_printed_lines_are_the_two_formats` (stdout equals the lines
built from `PROGRESS_FIELD` and `PROGRESS_DONE`, exactly, in order);
`test_a_second_run_with_nothing_changed_links_nothing` (the linker's call
count is unchanged and the three files' bytes are equal);
`test_changing_one_field_s_labels_relinks_that_field_only` (rewrite one
label member of field `"1"`: the linker is called for field `"1"`'s runs
only, and field `"2"`'s rows are equal in every stored column);
`test_changing_the_mode_relinks_everything`;
`test_carried_and_new_fields_are_numbered_as_one_well` (after the
previous case, `track_id` is unique across the well and equals what a
fresh run of the changed archive writes);
`test_a_field_that_raises_is_failed_and_the_well_goes_on` (the linker
raises for field `"1"`: exit 0, field `"1"` is `failed` with the
exception's text, field `"2"` has rows);
`test_missing_weights_write_a_skipped_record_and_exit_2`
(`weights_hash` raising `TrackingUnavailable`: exit 2, every field
`skipped` with that sentence, no links file);
`test_an_unreadable_old_record_is_replaced`;
`test_a_missing_required_flag_is_argparse_s_error`. This commit also adds
`"pipeline/tracking.py::track_well": "track_tables.field_is_current"` to
`DECISION_SITES` (decision 20), and
`tests/test_reuse_is_keyed_completely.py::test_every_reuse_decision_is_
registered` passes with it. *Break it:* always re-link (the call-count
test fails); derive per field and concatenate (the numbered-as-one-well
test fails with colliding ids); catch `TrackingUnavailable` per field (the
exit-2 test fails). *Review:* the step never writes or reads the edits
file; nothing is printed between the field lines that D4's parser could
mistake for one.

**B6 — manifest.** *Depends on:* nothing; it is not a commit of its own
(decision 20). *File:* `services/remote_manifest.py`
(`_REQUIRED_REMOTE_FILES`).
`tests/test_remote_manifest.py::test_manifest_includes_all_pipeline_and_
util_files` fails the moment a `.py` file exists under `pipeline/` or
`util/` that the manifest lacks, so each new module is added to the
manifest, with a comment saying what runs it on the host, **in the commit
that creates the file**: `pipeline/track_tables.py` with C7,
`pipeline/tracking.py` with the first row of §9.4 to be committed,
`pipeline/tracking_launch.py` with D1, and
`requirements-remote-tracking.txt` with A2. The row is `done` when the
last of the four is in. *Tests:* that guard,
`test_architecture_contracts.py::test_pipeline_is_self_sufficient`, and
one assertion added to `tests/test_remote_manifest.py`,
`test_the_tracking_modules_are_sent`, naming the three modules and the
requirements file literally. *Break it:* remove
`pipeline/track_tables.py` from the manifest; both the guard and the named
assertion fail.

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

Decisions 3, 4, 6 to 10, 8a, 17 and 21 govern this section. The library
facts below were read in the installed source of Motile Tracker 5.0.1,
funtracks 2.2.1 and geff 1.4 (§3's editor environment) and then run; where
something was read and not run, the row says so.

**Names used by every row here.**

- `out_dir` is the folder that holds the well's per-cell CSV and
  `<WELL>_out.zip`: `ctx.state.dataset.data_dir`. The tracks folder is
  `out_dir / "tracks"` and the round-trip folder is
  `out_dir / ".aw_roundtrip"`. No function in this section takes the
  dataset's root.
- A *cell* in JSON is the three-element list `[fov, timepoint,
  nucleus_id]`: two strings exactly as the per-cell CSV writes them (an
  absent field is `""`, decision 2) and an integer. In Python it is the
  tuple `(fov, timepoint, nucleus_id)`.
- A *frame checksum* is decision 3's string
  `"<timepoint>:<crc32, 8 lower-case hex digits>:<uncompressed size>"` of
  one `_labels` member. All of a well's are read in one pass by
  `pipeline.track_tables.frame_checksums(out_zip, *, schema, sep) ->
  dict[tuple[str, str], str]` (C2), keyed `(fov, timepoint)`, from the
  archive's directory with no member opened. Review calls it with the
  record's `parameters["filename_schema"]` and
  `parameters["filename_sep"]`. The single-frame `frame_checksum` of C2
  is not used here: it would list the archive once per operation.
- Test files are `tests/test_tracking_*.py` (§5.11), all in the fast lane
  with no entry in any roster of `tests/_lanes.py` unless a row says
  otherwise. A test that builds the page uses
  `tests/_minimal_shell.py::build_page`, as J1 does; none builds a full
  app.

**L1 — the edits file and applying it.** *Files:*
`review/domain/track_edits.py` (pure: pandas only, no Qt, no file),
`review/persistence/track_edits.py` (the file).

*The file* is `out_dir/tracks/<WELL>_edits.json`:

```json
{"format_version": 1,
 "ops": [
  {"id": "5f0c…", "op": "cut", "cell": ["001", "T03", 5],
   "frames": {"T03": "T03:0a1b2c3d:4194432"},
   "source": "motile", "written_at": "2026-12-06T19:18:53Z",
   "batch": "9e41…"},
  {"id": "…", "op": "link", "parent": ["001", "T03", 5],
   "child": ["001", "T05", 5],
   "frames": {"T03": "T03:…", "T05": "T05:…"},
   "source": "motile", "written_at": "…", "batch": "9e41…"},
  {"id": "…", "op": "delete", "cell": ["001", "T04", 5],
   "frames": {"T04": "T04:…"}, "why": "mask_changed",
   "source": "motile", "written_at": "…", "batch": "9e41…"}]}
```

| Key | Type | Meaning |
|---|---|---|
| `format_version` | int | `EDITS_FORMAT_VERSION = 1`. A higher number raises `EditsFormatTooNew(found, supported)`; the file is then neither applied nor rewritten |
| `ops` | list | The operations, applied in list order |
| `id` | str | 32 lower-case hex digits (`uuid.uuid4().hex`), unique in the file |
| `op` | str | `"cut"`, `"link"` or `"delete"`; any other value is an unknown operation |
| `cell` | cell | `cut`: the child whose link is removed. `delete`: the cell taken out of tracking |
| `parent`, `child` | cell | `link` only: `child` now comes from `parent` |
| `frames` | object | Timepoint token to frame checksum, one entry per distinct timepoint of the operation's cells. The field is the cells' own, which is why the key is the timepoint alone: both cells of a `link` are in one field |
| `source` | str | `"motile"` for a returned bundle; `"app"` is reserved for an in-app editor (§5.12) |
| `written_at` | str | UTC, ISO-8601 to the second with a `Z` |
| `batch` | str, optional | 32 hex digits shared by the operations one return wrote together |
| `why` | str, optional | `"mask_changed"` on a `delete` written under decision 8a; absent otherwise |

There is no `well` key: the file name carries the well, so Merge plates
carries the file under a new name without rewriting it (C6). A key or an
`op` this version does not know is kept: the file is held as the parsed
dictionaries, and every rewrite writes each dictionary back unchanged and in
order, so an operation written by a later All-Well survives an earlier
one's append or removal.

*Persistence* (`review/persistence/track_edits.py`):

- `edits_path(out_dir, well) -> Path`: `pipeline.track_tables.edits_path(
  out_dir / TRACKS_DIR, well)`, so the name is spelled in one place.
- `read_edits(out_dir, well) -> list[dict]`: the `ops` list; `[]` when
  the file is absent; `EditsFormatTooNew` as above; `EditsUnreadable(path,
  reason)` for anything that is not that JSON shape.
- `append_ops(out_dir, well, ops) -> list[str]`: appends and returns the
  ids written. An operation whose `(op, cell or parent and child,
  frames)` equals one already in the file is not appended a second time, so
  applying one return twice writes it once. Raises `EditsFormatTooNew`
  rather than rewrite a newer file.
- `remove_ops(out_dir, well, ids) -> int`: removes the operations with
  those ids and returns how many it removed; an id not in the file is
  ignored. A file left with no operation is kept, with `"ops": []`.
- Both write through `review.persistence._io.atomic_write_json`, the
  writer every Review file uses, because it honours
  `writes_suspended` (a headless report must not write into a dataset) and
  retries a Windows `PermissionError`. They are called by the feature
  controller's `apply_track_ops` and `withdraw_track_ops` and by nothing
  else (decision 21, row L10).

*What the file does not join, decided here and written as a comment at the
top of the persistence module:* (a) the persistence registry
(`review/persistence/registry.py::build_persistence_registry`), which holds
debounced whole-dataset state saved from live state objects; this file is
per well and is written only by an explicit action; (b)
`review/persistence/provenance.py::STORED_AT`, whose keys are fixed file
names matched by `path.name`, which a per-well name cannot be; with no row
there `before_write` returns `None` and the write is not logged, and adding
a provenance event of its own is not done in this pull request, because a
new event kind also joins `util/provenance_log.py::EVENT_FIELDS` and the
Saved Plots cover's roster of events; (c) `reset_scopes.py`, whose
partition guard (`tests/test_reset_scopes.py`) covers registry names and
`SIDECAR_DOMAINS` only: corrections are dataset results like
`out/tracks/` itself, no reset clears them, and the way to withdraw them is
the page's own *Discard corrections* (L10). None of the three guards
changes, and the row's test asserts that
`tests/test_reset_scopes.py` and `tests/test_review_provenance.py` still
pass with the module present.

*Domain* (`review/domain/track_edits.py`):

```python
def apply_edits(links: pd.DataFrame, ops: list[dict],
                frame_checksums: Mapping[tuple[str, str], str] | None,
                ) -> tuple[pd.DataFrame, EditReport]: ...

@dataclass(frozen=True)
class EditReport:
    applied: tuple[str, ...]                    # ids, in order
    not_applicable: tuple[tuple[str, str], ...] # (id, reason)
    stale: tuple[str, ...]
    unknown: tuple[str, ...]
    touched: frozenset[tuple[str, str, int]]    # cells still in the table
    deleted: frozenset[tuple[str, str, int]]    # cells removed from it
```

`links` is a link table (§9.1) and may carry `corrected_row_px` /
`corrected_col_px`, which pass through untouched; the input frame is never
mutated. `frame_checksums` is the mapping above, or `None` when the well's
archive is not on this machine: then no operation can be checked, none is
stale, and the well is already `unverified` (C4). An operation with no
`id` is reported under the id `"#<its index in the list>"`.

Each operation, in list order, against the table as the operations before
it left it:

1. An `op` that is not one of the three: `unknown`, nothing else happens.
2. A missing key, or a cell that is not `[str, str, int]`:
   `not_applicable`, `REASON_MALFORMED`.
3. *Stale:* with `frame_checksums` given, any entry of `frames` whose
   value differs from `frame_checksums[(fov, timepoint)]`, or whose frame
   is no longer in the mapping: `stale`.
4. Otherwise applied or declined:

| Op | Applied as | Declined when (reason constant, exact text) |
|---|---|---|
| `cut` | the child's `prev_timepoint` and `prev_nucleus_id` become empty | `REASON_NO_CELL` = `"the cell is not in the tracks"`; `REASON_NO_LINK` = `"the cell has no link to cut"` |
| `link` | the child's link is set to the parent, replacing any link it had | `REASON_NO_CELL` for either cell; `REASON_OTHER_FIELD` = `"the two cells are in different fields"`; `REASON_NOT_EARLIER` = `"the parent is not at an earlier timepoint than the child"` (by `util.timepoint.sort_key`); `REASON_ALREADY` = `"the link is already there"`; `REASON_THIRD_DAUGHTER` = `"the parent already has two daughters"` (counted without the child's own present link) |
| `delete` | the cell's row is removed, and the link of every cell that pointed to it becomes empty | `REASON_NO_CELL` |

`REASON_MALFORMED` = `"the operation is missing a key or has a value of
the wrong type"`. A declined or stale operation leaves the table exactly as
it was.

*Touched cells* (what `track_edited` is built from, L2). `cut`: the child
**and the cell it was linked to**, so both halves of a cut track are
marked. `link`: the child, the new parent, and the child's former parent
when it had one. `delete`: the deleted cell's former parent and each cell
that pointed to it; the cell itself goes into `deleted`. A cell touched
earlier and deleted later moves from `touched` to `deleted`.

`apply_edits` reads no file and builds no widget, so an editor can call it
on a proposed operation to preview it or to refuse it (§5.12 point 4).

*Tests:* `tests/test_tracking_edits.py`. Fixture: a hand-built link table
for field `"001"` over `T1..T5` with a track of five cells (`nucleus_id`
5), a track that divides at `T3` into two daughters, and a second field
`"002"` reusing the same ids. Assert, each with the exact resulting
`prev_*` values of named cells: each op alone; `cut` then `link` to the
same child ends linked to the new parent, and the reverse order ends
unlinked (so order matters and reversed application differs); every reason
in the table by its constant, the table unchanged after it (frame
equality); `touched` after a cut is exactly `{child, former parent}`; a
file with one op whose `frames` entry differs and one on an unchanged
frame gives `stale == (first id,)` and `applied == (second id,)`;
`frame_checksums=None` applies both; `{"op": "annotate", …}` is `unknown`
and the table is unchanged; the input frame is not mutated. Persistence, on
a scratch folder: `append_ops` then `read_edits` returns the same
dictionaries; appending the same list again leaves the file's length
unchanged; a file holding an `annotate` op with an extra key `"note"` still
holds that dictionary, equal and in the same position, after an append and
after a `remove_ops` of another id; `remove_ops` of the last id leaves
`{"format_version": 1, "ops": []}`; a file with `format_version` 2 raises
`EditsFormatTooNew` from both readers and writers and is byte-identical
afterwards; inside `review.persistence._io.writes_suspended(out_dir)`
`append_ops` raises `WritesSuspended` and writes nothing. *Break it:*
apply the list reversed (the order test fails); compare one whole-field
digest instead of each op's frames (the mixed stale-and-applied test
fails); record only the child as touched by a cut (the touched-set test
fails); rebuild the file from the three known ops on rewrite (the
`annotate` test fails).

**L2 — the store applies them.** *File:* `review/data/track_store.py`
(`load_well_tracks`, C3). After the record and the links are read and stale
fields dropped:

1. `ops = read_edits(out_dir, well)`. `EditsFormatTooNew` or
   `EditsUnreadable` leaves the tracker's links in place and sets
   `state.edits_problem` to `"The corrections file for <WELL> was written
   by a newer All-Well and is not applied."` or `"The corrections file for
   <WELL> could not be read and is not applied: <reason>"`.
2. `checksums = frame_checksums(out_zip, schema=…, sep=…)`, once per
   load and only when the edits file holds an operation, or `None`
   without the archive. With C4's `field_digests` that is at most two
   listings of the archive's directory per load, however many operations
   there are, and no member is read.
3. `links, report = apply_edits(links, ops, checksums)`.
4. `cells = derive_track_columns(links, record["timepoints"],
   field_timepoints={fov: entry["timepoints"] for fov, entry in
   record["fields"].items()})`. By decision 4 that also recomputes
   `step_px` from the stored corrected positions, so nothing from the
   per-cell CSV is needed.
5. `cells["track_edited"]` is true for every cell whose `track_id` is the
   track of a cell in `report.touched`, false otherwise.
6. When `report.applied` is not empty, the per-track table is rebuilt:
   `track_table(cells, well_timepoints=record["timepoints"],
   fields=record["fields"],
   edge_margin_px=record["parameters"]["edge_margin_px"])` (C8), which
   reads each field's `gaps`, `drift` and `shape_px` from the record and
   so judges `left_field` at `corrected − drift` (decision 4). Everything
   it needs is in the record and the links file. When
   nothing was applied the step's `<WELL>_tracks.csv.gz` is used as read.
7. `WellTracks` gains `deleted` (a frame of the addresses in
   `report.deleted`) and `ops` (the list read), and its state gains
   `edits_applied`, `edits_not_applicable` (id and reason), `edits_stale`,
   `edits_unknown` (counts and ids) and `edits_problem`.

The projector (C3) gives a cell in `deleted` empty track columns and
`track_edited` true, so a cell taken out of tracking is distinguishable from
one the tracker never saw (decision 8a: "`track_edited` marks the cells
afterwards"). `track_edited` is derived in Review and written to no file;
it is one of the track columns J14 requires to be absent without the
feature. The page reports `"<n> of <m> corrections no longer apply"` (n =
not applicable + stale, m = all known ops) in the status line whenever n is
not 0.

*Tests:* `tests/test_tracking_edits_store.py`, on J13's dataset with an
edits file written by `append_ops`. A `cut` of one named link: the two
halves have the exact `track_id`s the numbering rule of decision 5 gives,
every cell of both halves is `track_edited`, a named untouched track is
not, `WellTracks.table` has exactly one more row than the step's file and
the first half's `fate` is `lost`. A `delete` of a mid-track cell: the
cell is in `WellTracks.deleted`, the cell after it starts a track whose
`start` is `appeared`, and the joined frame shows the deleted cell with
empty `track_id` and `track_edited` true. In a field with non-zero drift
(J13's), a `link` across the gap makes the child's `step_px` the distance
between the two corrected positions (an exact number from the fixture),
and the edited track's `path_px` in the rebuilt table includes it. An op
whose frame's `_labels` member was rewritten with other bytes is counted in
`edits_stale` and the link it names is still as the tracker wrote it. One
inapplicable op is counted with its reason. With the out zip removed the
ops apply and the fields are `unverified`. A `format_version` 2 file gives
the first sentence above and the tracker's links. A spy on
`zipfile.ZipFile` counts the same number of openings of the out zip, at
most two, for an edits file of one operation and of fifty, and
`ZipFile.open` and `ZipFile.read` patched to raise are never reached.
*Break it:* take `WellTracks.table`
from the step's file when edits applied (the one-more-row assertion
fails); skip the re-derive of `step_px` (the gap-link number fails); call
`frame_checksum` per operation (the spy's two counts differ).

**L3 — the bundle.** *File:* `review/features/tracking/bundle_compute.py`
(Qt-free: numpy, pandas, `tifffile` imported inside the functions, and
`pipeline.tracking` / `pipeline.track_tables`).

```python
def write_bundle(dest: Path, *, well: str, fov: str,
                 in_zip: Path, out_zip: Path, record: dict,
                 cells: pd.DataFrame,
                 frame_checksums: Mapping[tuple[str, str], str],
                 session: str, created_at: str) -> BundleInfo: ...
def read_returned(dest: Path) -> Returned | None: ...
def max_node_id(cells: pd.DataFrame, record: dict, fov: str) -> int: ...
```

`dest` exists and is empty (L6 makes it). `record` is the well's parsed
`<WELL>_record.json`; `cells` is `WellTracks.links`, the links **after**
corrections with the derived columns; `frame_checksums` is the store's
mapping. `BundleInfo` is `(n_nodes, n_links, shape_px)`.

*Reading the pixels.* The bundle does not go through
`review.data.frame_load`, whose loaders return display arrays (float32,
possibly background-corrected; masks rounded) and need a context and a
warmed cache. It calls the step's own readers (B1): `frames =
pipeline.tracking.list_well_frames(in_zip, out_zip, schema=…, sep=…,
nuclear_token=…)` and `stacks = pipeline.tracking.read_field_stacks(
in_zip, out_zip, frames, fov)`, which read the raw nuclear members
straight from `in/<WELL>.zip` and the `_labels` members from
`<WELL>_out.zip`. The three naming arguments come from the record:
`record["parameters"]["filename_schema"]`, `["filename_sep"]` and
`["nuclear_token"]` (C10), which the step wrote from its own flags; they
are per well, so a well Merge plates brought from another plate is still
read with its own naming. A record without them raises `BundleRefused(
"The tracking record of <WELL> does not say how its images are named, so
the field cannot be sent.")`, and a `FieldSkipped` from the reader raises
`BundleRefused` with the reader's own sentence. `pipeline.tracking` imports
nothing heavy at module level (§5.2), so this adds no Torch import to
Review.

*The four files, and nothing else:*

| File | Exactly |
|---|---|
| `nuclear.tif` | `(T, Y, X)`, `T` = the number of the **well's** timepoints (`record["timepoints"]`), in the dtype of `stacks.images` (the raw frames' own dtype when they share one, B1; not corrected); a timepoint the field lacks is an all-zero frame, so the stack index is the timepoint index. Written `tifffile.imwrite(dest / "nuclear.tif", stack)` |
| `labels.tif` | `(T, Y, X)` `int32`, each frame the `_labels` image with its label values unchanged (a label is a `nucleus_id`); all-zero where the field has no frame. Written the same way |
| `links.csv` | UTF-8, `\n` line ends, header `node_id,t,y,x,nucleus_id,parent_node_id`, one row per cell of the field in `cells`, sorted by `node_id`. `node_id` = `t * node_id_base + nucleus_id`; `t` is the well timepoint index; `y`, `x` are the cell's **image** coordinates, `corrected_row_px − drift_row` and `corrected_col_px − drift_col` with the field's drift at that timepoint from the record (decision 4), written with three decimals; `parent_node_id` is the node id of the cell's predecessor, or the empty string when it has none. A cell an earlier correction deleted has no row (its mask is still in `labels.tif`) |
| `bundle.json` | the keys below, written last, with `util.json_write.write_json_atomic` |

| `bundle.json` key | Value |
|---|---|
| `format_version` | `BUNDLE_FORMAT_VERSION = 1` |
| `session` | 32 hex digits, new for every bundle; `done.json` must repeat it |
| `well`, `fov` | strings |
| `timepoints` | the well's tokens in index order |
| `frames` | a list aligned with `timepoints`: the frame checksum, or `null` where the field has no frame |
| `node_id_base` | `record["parameters"]["node_id_base"]`, never the constant |
| `shape_px` | `[rows, cols]` |
| `n_nodes`, `n_links` | rows of `links.csv`, and rows with a parent |
| `nuclear_dtype`, `labels_dtype` | numpy dtype names of the two stacks |
| `nuclear_token` | from the record |
| `created_at` | UTC ISO-8601 |

*The int32 limit (decision 6).* `max_node_id` is `(T − 1) * base +` the
field's largest `nucleus_id`. `write_bundle` raises `BundleRefused` when it
exceeds `pipeline.track_tables.MAX_EDITOR_NODE_ID` (2,147,483,647), and
L5 uses the same function to disable the action
beforehand. The limit is real and silent in the library: funtracks' TIFF
export ends with `.astype(np.int32)` (`funtracks/import_export/
_export_segmentation.py`), which wraps a larger id without an error.

`read_returned(dest)` returns `None` until `dest/returned/done.json`
exists; then `Returned(done: dict, links: DataFrame, labels: ndarray)` from
`returned/done.json`, `returned/links.csv` (columns as L4 writes them,
integer ids, an empty parent as `<NA>`) and `returned/labels.tif`. It
raises `ReturnRejected("The returned files do not belong to this bundle and
were not read.")` when `done["session"]` differs from `bundle.json`'s, and
`ReturnRejected("The returned label stack has a different size from the one
that was sent and was not read.")` on a shape mismatch.

The stacks are held whole in memory (48 frames of 2048 × 2048 are about
1.2 GB for the two); L6 runs the writer off the GUI thread, and B1's own
size refusal applies.

*Tests:* `tests/test_tracking_bundle.py`, on J13 built
`with_images=True`, whose raw nuclear frames are `uint16` with a constant
offset and whose second field has a gap and non-zero drift, with a
`.DS_Store` and a `._` sidecar added to the input zip. Assert: the folder
holds exactly the four names; `nuclear.tif` is `uint16` and one named
pixel equals the raw member's (not a corrected value); `labels.tif` is
`int32` and `np.unique` of a named frame equals the `nucleus_id`s the
per-cell CSV has for it; both stacks have `len(record["timepoints"])`
frames and the gap's index is all zero; the `links.csv` row of a named
cell in the drifting field has the exact `node_id`, `parent_node_id` and
`y`, `x` (the fixture's raw centroid, which differs from the corrected one
by the known drift); a track's first cell has an empty parent field in the
raw text; with an edits file that cuts a link and deletes a cell, the cut
child's parent is empty and the deleted cell has no row;
`bundle.json` equals an expected dictionary except `created_at`;
`frames` has `None` at the gap; a record whose `node_id_base` is
10,000,000 produces ids on that base; a field whose `max_node_id` is
2,147,483,648 raises `BundleRefused` and writes no file; a record without
`nuclear_token` raises `BundleRefused` with that sentence.
`read_returned`: `None` without
`done.json`; the two rejections by their sentences. *Break it:* write
`track_id` as `node_id`; write the corrected position as `y`, `x` (the
drifting-field assertion fails); read the nuclear frame through a
background-corrected loader (the pixel assertion fails); index the stack
by the field's own frame count (the gap assertion fails).

**L4 — the launcher.** *File:*
`review/features/tracking/_motile_launcher.py`: a script run **by path**
with Motile Tracker's Python. It imports nothing from All-Well, and its
docstring says so and that the app never imports it. Standard-library
imports at module level; `numpy`, `networkx`, `tifffile`, `geff`,
`napari`, `qtpy`, `funtracks` and `motile_tracker` inside `main`, so the
pure helpers import in the fast lane.

*Command line:* `<python> _motile_launcher.py <bundle_dir>
[--self-check]`.

*Exit codes:* 0, the window was closed, whether or not anything was sent
back (L6 tells the two apart by `returned/done.json`); 2, the bundle is
missing, unreadable or of a newer `format_version`; 3, a library failed to
import; 4, `--self-check` failed; 1, any other exception. On every
non-zero exit the script first writes `<bundle_dir>/launcher_error.json`,
`{"stage": "<bundle|import|build|window|export|self-check>", "message":
"<one line>", "traceback": "<text>"}`; the traceback also goes to stderr,
which L6 redirects into `launcher.log`.

*What it does,* with the calls as they were read and run:

```python
# 1. the graph, from links.csv — positions are NOT passed (see below)
G = networkx.DiGraph()
G.add_node(node_id, t=t, nucleus_id=nucleus_id)        # every row
G.add_edge(parent_node_id, node_id)                    # rows with a parent
geff.write(G, bundle / "work" / "sent.geff",
           axis_names=["t"], axis_types=["time"], zarr_format=2)

# 2. the window
viewer = napari.Viewer()
StartupWidget(viewer, mode="editing")
viewer.add_image(tifffile.imread(bundle / "nuclear.tif"), name="nuclear")
tracks = import_from_geff(
    bundle / "work" / "sent.geff",
    node_name_map={"time": "t", "seg_id": "nucleus_id"},
    segmentation_path=bundle / "labels.tif")
tv = TracksViewer.get_instance(viewer)
tv.tracks_list.add_tracks(tracks, f"All-Well {well} field {fov}")
button = QPushButton("Send back to All-Well")
viewer.window.add_dock_widget(button, name="All-Well", area="bottom")
napari.run()

# 3. on click
export_to_geff(tv.tracks, returned / "export", seg_relabel=None,
               save_segmentation=True, seg_file_format="tiff",
               overwrite=True)
R, _metadata = geff.read(returned / "export" / "tracks.geff")
```

with `from funtracks.import_export import import_from_geff,
export_to_geff`, `from motile_tracker.application_menus.main_app import
StartupWidget`, `from motile_tracker.data_views.views_coordinator.
tracks_viewer import TracksViewer`, `from qtpy.QtWidgets import
QPushButton`. The signatures, as installed:

- `geff.write(graph, store, metadata=None, axis_names=None,
  axis_units=None, axis_types=None, axis_scales=None, scaled_units=None,
  axis_offset=None, zarr_format=3, structure_validation=True,
  metadata_validation=True, overwrite=False, …)`. The default format is 3,
  so `zarr_format=2` is passed. `bundle/work/` is removed and recreated
  before the write and left in place afterwards (the bundle folder is
  removed as a whole by L7).
- `geff.read(store, structure_validation=True, node_props=None,
  edge_props=None, data_validation=None, *, backend="networkx",
  **backend_kwargs) -> tuple[graph, GeffMetadata]`: a `networkx.DiGraph`
  whose nodes are Python ints.
- `import_from_geff(directory, node_name_map=None,
  segmentation_path=None, scale=None, edge_name_map=None, database=None,
  backend="memory") -> Tracks`.
- `export_to_geff(tracks, directory, overwrite=False, node_ids=None,
  zarr_format=2, save_segmentation=True, seg_relabel="tracklet",
  seg_file_format="zarr")`.
- `StartupWidget(napari_viewer, mode="all")`;
  `TracksViewer.get_instance(viewer=None)`;
  `TracksList.add_tracks(tracks, name, select=True)`, which wraps the
  tracks in a new object, so what the editor holds afterwards is
  `tv.tracks`, not the `tracks` that was passed.

Four facts the rest of the design rests on:

1. **Positions are left out of the import on purpose.** With `"pos"` in
   the name map the import checks that the label image at the last node's
   position holds that node's label, and raises `ValueError("Error testing
   seg id: …")` when it does not. A centroid can lie outside its own mask
   (a ring-shaped or strongly concave nucleus), and it did in a run made
   for this row. Without `"pos"` funtracks computes each position from the
   segmentation, and the import, the window and the export all worked.
   `links.csv` keeps `y` and `x` for a person and for other tools; the
   launcher does not read them.
2. **Where the export writes.** The graph goes to
   `<directory>/tracks.geff` and, for `seg_file_format="tiff"`, the
   segmentation to `<directory>.parent/segmentation.tif`: a sibling of the
   export folder, not inside it. Exporting to `returned/export` therefore
   puts the labels at `returned/segmentation.tif`.
3. **Label values (decision 7).** With `seg_relabel=None` every exported
   label is its cell's node id, `int32`: the import relabels each
   `seg_id` to its node id, and the export writes that array. A mask whose
   cell has no row in `links.csv` is dropped by the import and is zero in
   the export. This was run, not only read: on an unedited bundle,
   `where(returned > 0, returned % base, 0)` equalled the sent frame with
   the unlisted masks zeroed, on every frame.
4. **Deleting a cell bridges it.** `UserDeleteNode` removed the cell's two
   links and added one from its predecessor to its successor, as §3 found.

*Sending back.* The click handler: removes `returned/` if present and
creates it; exports as above; reads the graph back; writes
`returned/links.csv`; renames `returned/segmentation.tif` to
`returned/labels.tif` with `os.replace`; writes `returned/done.json` to a
temporary name and renames it, **last**; then closes the viewer, which
ends `napari.run()` and the process with exit code 0. One window sends
back once; to correct further, the user presses *Correct tracks* again and
gets a bundle that includes what was applied.

- `returned/links.csv`: header `node_id,t,parent_node_id`, `\n` line
  ends, sorted by `node_id` then `parent_node_id`. One row per node and
  parent: a node with no parent has one row with an empty
  `parent_node_id`, and a node with two parents has **two rows**, so the
  case decision 8 rejects is representable and reaches All-Well rather
  than being lost here. `t` is the node's `t` attribute as an integer.
- `returned/done.json`: `{"format_version": 1, "session": <from
  bundle.json>, "n_nodes": int, "n_links": int, "labels_dtype": "int32",
  "sent_at": <UTC ISO-8601>, "versions": {"motile-tracker": …,
  "funtracks": …, "geff": …, "napari": …}}`, the versions from
  `importlib.metadata.version`.

*`--self-check`* does everything above without a person, 1.5 s after the
window is up (`QTimer.singleShot`), and is how the installed libraries are
proved against a bundle:

1. assert the editor holds `bundle.json`'s `n_nodes` nodes and `n_links`
   links (`len(list(tv.tracks.graph_solution.node_ids()))` and
   `edge_ids()`; the object is not a `networkx` graph, and `Tracks.graph`
   is a deprecated alias of `graph_solution`);
2. take the row of `links.csv` with the smallest `node_id` that has a
   parent and cut that link: `funtracks.user_actions.UserDeleteEdge(
   tv.tracks, (parent_node_id, node_id))`;
3. click the button (`button.click()`);
4. assert `returned/links.csv` has exactly one link fewer and not that
   one; `returned/labels.tif` is `int32` with the sent shape; and, for
   every frame, `where(returned > 0, returned % node_id_base, 0)` equals
   the sent frame with every label that has no row in `links.csv` set to
   zero (decision 7);
5. print `self-check ok: nodes <n>, links sent <m>, links returned
   <m − 1>` and exit 0; on any failed assertion write
   `launcher_error.json` with stage `self-check`, quit the application and
   exit 4.

*Pure helpers* at module level, importable without any of the libraries:
`read_links_csv(path) -> list[dict]`, `graph_rows(rows) -> (nodes,
edges)` (the node tuples and edge pairs step 1 adds),
`returned_rows(nodes_with_t, edges) -> list[tuple]` (the rows of
`returned/links.csv`), `decode_labels(frame, base)`, and `parse_args(argv)
-> (bundle_dir, self_check)`.

*Tests:* `tests/test_tracking_launcher.py`. The module is loaded by path
with `importlib.util.spec_from_file_location` (the app never imports it).
Assert: importing it imports none of `napari`, `geff`, `funtracks`,
`motile_tracker`, `qtpy` (check `sys.modules` in a subprocess-free way:
the names are absent before and after); `graph_rows` on a hand-built
`links.csv` with a division and a link that skips a timepoint returns the
exact node and edge lists, the skipping edge included; `returned_rows`
gives two rows for a node with two parents and an empty parent for a root;
`parse_args` on `[script, dir, "--self-check"]`; `main` on a folder with
no `bundle.json` returns 2 and writes `launcher_error.json` with stage
`bundle`; with `bundle.json` at `format_version` 2, the same; with the
libraries absent (they are, in every lane) `main` on a valid bundle
returns 3 with stage `import`. An AST test asserts the module has no
import whose top-level name is a first-party package
(`tests/_repo_scan.PACKAGE_ROOTS`) and no heavy import at module level.
*The window cannot run in any lane.* Its proof is a recorded run, in this
row's notes: in an environment holding `motile-tracker` at the version §3
names, on a display (`LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a` works; Qt's
offscreen platform has no OpenGL and napari fails on it), run `python
_motile_launcher.py <bundle> --self-check` on a bundle L3 wrote from J13
and record the printed line and exit code 0. A scratch launcher with
exactly the calls above was run that way while this row was written
(11 nodes, one of them ring-shaped; 6 links sent, 5 returned; exit 0); the
row is not `done` until the repository's own file has been. *Break it:*
drop the edge for a link that skips a timepoint in `graph_rows`; collapse
a two-parent node to one row in `returned_rows`. *Review:* nothing
first-party imported; `test_first_party_imports_resolve` and
`test_no_unbound_names` pass with the file present; `"pos"` is not in the
name map.

**L9 — the frozen app (lands in L4's commit).** Nothing is added to
`_Docs/_Installation/all_well.spec`. Its package loop already ships the
whole `review` package as files (`sibling_scripts.append((str(_pkg_path),
_pkg))`, or per file through `_pkg_datas` under a profile), so
`review/features/tracking/_motile_launcher.py` is on disk at
`<bundle root>/review/features/tracking/` in a frozen build, and a second
data entry would ship it twice, which
`tests/test_spec_ships_every_first_party_module.py` exists to prevent.
What the row adds is the path resolver, in
`review/features/tracking/_motile_env.py`:

```python
def launcher_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS",
                        Path(__file__).resolve().parents[3]))
    return base / "review" / "features" / "tracking" / "_motile_launcher.py"
```

the rule `startup/app_fonts.py` and `core/profile.py` use: `__file__` of a
module loaded from the frozen archive is not a promise about where data
files sit, `_MEIPASS` is. *Tests:* `tests/test_tracking_launcher_ships.py`:
`launcher_path()` is an existing file from source; with `sys._MEIPASS`
monkeypatched to a scratch folder it returns `<scratch>/review/features/
tracking/_motile_launcher.py`; the spec's package loop (parsed from the
spec's syntax tree, as `test_spec_ships_every_first_party_module.py` does)
names `"review"`; the `Tracking` entry of `profiles/full.toml` has a path
that contains the launcher, so a build without the feature does not ship
it. *Break it:* resolve from `Path(__file__).parent` only; the `_MEIPASS`
test fails. Not verified here: a frozen build was not made, so that the
file is present in a built bundle rests on reading the spec.

**L5 — finding Motile Tracker, and the button.** *Files:*
`review/features/tracking/_motile_env.py` (Qt-free),
`review/features/tracking/_roundtrip_controller.py`, `tab_view.py`.

*The setting.* `core.app_settings.app_settings()` key
`tracking/motile_python`, a string path, empty when unset. There is no
settings dialog (decision 10).

*The check.*

```python
VERIFIED_MOTILE_TRACKER = "5.0.1"
def check_motile_python(path: str, *, timeout_s: float = 60.0) -> MotileCheck
# MotileCheck(ok: bool, message: str, versions: dict[str, str])
```

It runs `[path, "-c", CHECK_SNIPPET]` with `subprocess.run(…,
capture_output=True, text=True, encoding="utf-8", errors="replace",
timeout=timeout_s, env=child_environment())`, called through
`core.worker_bridge.run_off_thread`, never on the GUI thread.
`CHECK_SNIPPET` prints one JSON object: `importlib.metadata.version` of
`motile-tracker`, `funtracks`, `geff` and `napari`, and whether
`importlib.util.find_spec` finds `motile_tracker`, `funtracks`, `geff` and
`napari`. It does not read `motile_tracker.__version__`, which that
package does not define (its `__init__` exports only `StartupWidget`), and
it does not import napari, which takes seconds. Results, exact text:

| Case | `ok` | `message` |
|---|---|---|
| empty path | false | `Motile Tracker is not set up. Choose its Python with Set Motile Tracker location…` |
| no file at the path | false | `There is no file at <path>.` |
| timeout | false | `<path> did not answer within 60 s.` |
| non-zero exit, a package missing, or output that is not the JSON | false | `Motile Tracker is not installed in <path>. Install it there with: <path> -m pip install motile-tracker` |
| found, version equals `VERIFIED_MOTILE_TRACKER` | true | `Motile Tracker <version> found.` |
| found, another version | true | `Motile Tracker <version> found. The round trip was checked with <VERIFIED_MOTILE_TRACKER>; if a session fails, install that version.` |

Another version does not disable the button: the launcher's own failure
report (L6) is what says a version does not work. The result is kept on
the controller for the path and the Python file's modification time, and
re-run when either changes and when the user sets the location.

*The child's environment.* `child_environment(environ=os.environ,
meipass=getattr(sys, "_MEIPASS", None)) -> dict[str, str]` returns a copy
without: `PYTHONHOME`, `PYTHONPATH`, `PYTHONEXECUTABLE`,
`PYTHONNOUSERSITE`; every variable starting `QT_`, `QML`, `PYSIDE`,
`_PYI` or `ALLWELL_`, and `_MEIPASS2`; `MPLCONFIGDIR` and `MPLBACKEND`
(the app sets the first in `startup/mpl_bootstrap.py`);
`DYLD_LIBRARY_PATH`, `DYLD_FRAMEWORK_PATH`, `DYLD_FALLBACK_LIBRARY_PATH`;
`TCL_LIBRARY`, `TK_LIBRARY`. `LD_LIBRARY_PATH` is set to
`LD_LIBRARY_PATH_ORIG` when that exists and removed otherwise, when
`meipass` is set. Every entry of `PATH` that is `meipass` or under it is
removed. `PYTHONUNBUFFERED=1` is added. The repository has no such
function to reuse: every helper the app spawns today is its own
interpreter (`services/pipeline_service.py::spawn_pipeline`, the frozen
`--run-*` dispatch of `all_well_launcher.py`) and is given `{**os.environ,
…}`, which is right for them and wrong for another Python. Which of these
variables a frozen build actually sets was not measured (no frozen build
was made); the list is every variable that would point a foreign Python or
its Qt at All-Well's files, and `QT_QPA_PLATFORM` is in it because the
test suite sets it to `offscreen`, on which napari cannot start.

*The button.* In the band's actions, before the fixed group:
`button, menu = review.core.ui_helpers.make_action_menu_button("Correct
tracks", band, tooltip)`, added with `band.add_action(button)` before
`finish_band`, and registered as `ctx.widgets.register("_tr_correct_btn",
button)`. That factory puts the one caret in the label (CLAUDE.md §7.12);
a case for the button joins
`tests/test_a_menu_button_draws_one_arrow.py`. The menu, rebuilt on
`aboutToShow`:

| Action | Shown | Does |
|---|---|---|
| `Correct <WELL> · field <fov> in Motile Tracker` | always; disabled with one of the sentences below as its tooltip and as the button's | L6 |
| `Cancel the Motile Tracker session` | while a session is `starting` or `open` | L6 |
| `Discard corrections of <WELL> · field <fov>` | when that field has operations in its edits file | L10's `withdraw_track_ops` for all of them |
| `Set Motile Tracker location…` | always | `QFileDialog.getOpenFileName` for the Python, stores it, runs the check, shows its message in the page's status line |

*Which field.* The focused track's well and field. With no track focused:
the first well of the plate selection, in well-id order, that has tracks,
and that well's first field in ascending string order. The action's text
always names the target, so what will be sent is read before it is
pressed.

*Why the send action is disabled,* first match wins, exact text:

1. `There are no tracks to correct in the selected wells.`
2. `The tracks of <WELL> · field <fov> are out of date and cannot be
   corrected.` (the field is `stale`, C4)
3. `The images of <WELL> are not on this machine, so its tracks cannot be
   sent for correction (<name> was not found).` Detected by
   `bundle_sources(ctx, well) -> (in_zip | None, out_zip | None)`:
   `review.data.image_discovery.find_plain_well_zips_in_dir(
   ctx.state.dataset.in_dir, well)` and `find_out_well_zips_in_dir(
   ctx.state.dataset.data_dir, well)`, the finders the frame loader uses;
   `in_dir` being `None` counts as not found. `<name>` is `in/<WELL>.zip`
   or `<WELL>_out.zip`, the input first.
4. `This field cannot be sent for correction: its movie has more
   timepoints than Motile Tracker can number.` (`max_node_id` above
   2,147,483,647, decision 6)
5. `<WELL> · field <fov> is open in Motile Tracker. Send it back from
   there, or cancel the session.` (a session is `starting` or `open`,
   for any field)
6. `Corrections for <WELL> · field <fov> came back and are waiting. Apply
   or discard them first.` (state `returned`)
7. the check's `message` when `ok` is false, or `Checking Motile
   Tracker…` while the check runs.

*Tests:* `tests/test_tracking_motile_env.py` (pure): `check_motile_python`
against stub scripts made executable in a scratch folder that print the
JSON for the verified version, print it for another version, exit 1, print
nothing, and sleep past a `timeout_s` of 0.5: each exact `message` and
`ok`; an empty path and a missing file; no test starts an interpreter
other than the stub. `child_environment` on a hand-built mapping holding
one variable of each kind above plus `HOME` and a `PATH` of three entries,
one under a fake `meipass`: the result is exactly the expected mapping
(`HOME` kept, the `PATH` entry gone, `LD_LIBRARY_PATH` restored from
`_ORIG`). `tests/test_tracking_correct_button.py` (the page through
`build_page`, with the check stubbed by setting the controller's cached
result): for each of the seven causes, built so that only that cause
holds, the action is disabled and its `toolTip()` is the exact sentence;
with all clear it is enabled; with no focus, on a selection of `A01`
(built untracked) and `A02`, the action's text is `Correct A02 · field
001 in Motile Tracker`, and after focusing a track of `B01` field `002`
it names that; removing
`in/A02.zip` gives sentence 3 naming `in/A02.zip`. *Break it:* treat a
timeout as ok; keep `QT_QPA_PLATFORM` in the child's environment; take the
first selected well whether or not it is tracked (the no-focus text then
names `A01`).

**L6 — the session.** *File:* `_roundtrip_controller.py`:
`class RoundTrip(QObject)`, one per page, kept on the feature's runtime
slot, constructed with `process_factory=QProcess` so tests can pass a
fake. `send_field(ctx, well, fov)` is the menu action's slot.

*States and what the page shows.* The status line is the page's muted
line (`textRole="help"`); the notice strip is DESIGN.md §2's.

| State | Entered when | Shown |
|---|---|---|
| `idle` | at start; after *Apply*, *Discard* or *Cancel* | nothing of its own |
| `starting` | the action is pressed | status: `Preparing <WELL> · field <fov> for Motile Tracker…` |
| `open` | `QProcess.started` | status: `<WELL> · field <fov> is open in Motile Tracker. Press Send back to All-Well there when you are done.` |
| `returned` | `returned/done.json` is present and reads | the notice of L7 |
| `failed` | see below | a `Notice` of severity `failure` with a close symbol (`close_tip="Dismiss"`), which returns to `idle` and leaves the folder |

`failed` texts, lead then text:

- the bundle writer raised: `The field could not be prepared for Motile
  Tracker.` then the exception's sentence;
- `QProcess.errorOccurred` before `started`: `Motile Tracker could not be
  started.` then `<path>: <QProcess.errorString()>`;
- the process finished with exit code 0 and no `done.json`: `Motile
  Tracker was closed without sending anything back.` then `Nothing was
  changed.`;
- any other finish without `done.json`: `The Motile Tracker session
  failed.` then the `message` of `launcher_error.json` when that file
  reads, else the last 10 lines of `launcher.log`, then `The full log is
  <bundle>/launcher.log.`

*Sending.* (1) The bundle folder is
`out_dir/.aw_roundtrip/<WELL>_<fov or "nofov">/`. If it holds
`returned/done.json` the session goes straight to `returned` and nothing
is written (decision 9: an unapplied return is never overwritten).
Otherwise the folder is removed and recreated. (2) The bundle is written
off the GUI thread: `run_off_thread(lambda: write_bundle(…), on_done=…,
on_failed=…)`, with the bridge kept on the controller. (3) On done, on the
GUI thread:

```python
proc = self._process_factory(self)
env = QProcessEnvironment()
for k, v in child_environment().items(): env.insert(k, v)
proc.setProcessEnvironment(env)
proc.setWorkingDirectory(str(bundle))
proc.setProcessChannelMode(QProcess.MergedChannels)
proc.setStandardOutputFile(str(bundle / "launcher.log"))
proc.started.connect(…); proc.errorOccurred.connect(…)
proc.finished.connect(…)
proc.start(motile_python, [str(launcher_path()), str(bundle)])
```

A `QProcess` and not `subprocess.Popen`, so that start, error and exit
arrive as queued signals on the GUI thread with no reader thread
(decision 9). (4) While `open`, a `QTimer` of
`POLL_INTERVAL_MS = 1000` checks for `returned/done.json`; `finished`
runs the same check once more. Whichever sees the file first moves to
`returned` and stops the timer; a `done.json` that fails
`read_returned`'s checks moves to `failed` with that sentence.

*Ending a session.* `cancel()`: `proc.terminate()`, and `proc.kill()`
from a single-shot timer `KILL_AFTER_MS = 3000` later if it is still
running; state `idle`; status `The Motile Tracker session for <WELL> ·
field <fov> was cancelled. Nothing was changed.`; the folder is kept. The
descriptor's `on_dataset_loaded` hook calls `RoundTrip.dataset_changed()`,
and `QApplication.instance().aboutToQuit` is connected to
`RoundTrip.shutdown()` when the controller is built: both terminate a
running process the same way (`shutdown` waits up to 3 s with
`waitForFinished` and then kills) and keep the folder.

*Starting again.* `dataset_changed()` then looks under the new dataset's
`out_dir/.aw_roundtrip/` for folders whose `returned/done.json` exists and
reads, in name order, and enters `returned` for the first; the others
follow as each is applied or discarded. So a return that arrived while
All-Well was closed, or was left unapplied, is offered again. A folder
with no return is left where it is until its field is sent again.

*Tests:* `tests/test_tracking_roundtrip_session.py`, the page through
`build_page`, `process_factory` a `FakeProcess` that records
`start(program, arguments)`, the environment and the output file, and
whose `started`, `errorOccurred` and `finished` the test emits;
`run_off_thread` made synchronous as the feature's other tests do. Assert:
after pressing the real menu action, `start` was called with exactly
`(motile_python, [str(launcher_path()), str(bundle)])`, `bundle.json`
existed at that moment (the fake checks in `start`), the environment has
no `QT_QPA_PLATFORM`, and the output file is `<bundle>/launcher.log`; the
status line's exact text in `starting` and `open`; each `failed` text,
the fourth with a `launcher_error.json` written by the test and again
with only a 12-line `launcher.log` (the notice holds its last 10 lines
and not the first two); writing `returned/done.json` and advancing the
timer (`qtbot.wait` on `POLL_INTERVAL_MS` patched to 10) enters `returned`
with no `finished`; `cancel()` calls `terminate`, then `kill` after the
patched delay when the fake stays running, and the folder still exists; a
second press while `open` starts nothing; pressing with an unapplied
return in the folder starts nothing, writes nothing (the folder's listing
and `bundle.json`'s `session` are unchanged) and shows the notice;
`dataset_changed()` with a running fake terminates it; a controller built
on a dataset whose folder already holds a return enters `returned`
without a press. One test uses a real `QProcess` with `sys.executable` and
a stub script that writes `returned/` files and exits 0, to prove the
wiring of the real class: the state reaches `returned` and
`launcher.log` holds the stub's printed line. *Break it:* start the
process before the bundle is written; clear the folder before looking for
a return; drop the `finished` handler (the closed-without-sending test
waits forever on `open` and fails its state assertion).

**L7, L8 — the return.** *Files:*
`review/features/tracking/roundtrip_compute.py` (Qt-free),
`_roundtrip_controller.py`.

```python
def compare(sent: pd.DataFrame, returned: pd.DataFrame,
            sent_labels: np.ndarray, returned_labels: np.ndarray, *,
            fov: str, timepoints: Sequence[str],
            node_id_base: int) -> Comparison: ...

@dataclass(frozen=True)
class Comparison:
    deletes: tuple[Cell, ...]              # decision 8
    cuts: tuple[Cell, ...]                 # the child of each
    links: tuple[tuple[Cell, Cell], ...]   # (parent, child)
    mask_changed: tuple[Cell, ...]
    mask_tracks: tuple[tuple[Cell, ...], ...]  # decision 8a, one per track
    added_nodes: tuple[int, ...]           # never imported
    links_not_importable: int

def to_ops(c: Comparison, frames: Mapping[str, str], *, batch: str,
           written_at: str, new_id: Callable[[], str]) -> list[dict]: ...
def summary(c: Comparison, well: str, fov: str) -> tuple[str, str]: ...
```

`sent` and `returned` are the two `links.csv` tables; `frames` maps
timepoint token to checksum (from `bundle.json`); a `Cell` is
`(fov, timepoints[node_id // base], node_id % base)`.

*The comparison,* in this order:

1. A node of `returned` with more than one row raises
   `ReturnRejected("The returned tracks give <WELL> · field <fov>,
   <timepoint>, cell <nucleus_id> two parents, which All-Well cannot
   hold. Nothing was imported.")`.
2. `N_S`, `N_R` are the node sets; `S`, `R` the child-to-parent maps
   (decision 8). `added_nodes = sorted(N_R − N_S)`.
   `links_not_importable` counts links of `R` with either end in
   `added_nodes`; such a link is treated as absent below.
3. `deletes`: every node of `N_S − N_R`.
4. For each child in both sets, with `p = S.get(child)`, `q =
   R.get(child)`: `q == p`, nothing; `q is None` and `p` in `N_R`, a
   `cut`; `q is None` and `p` deleted, nothing (the delete already clears
   the link); `q` given and different, a `link (q, child)`. That one rule
   covers a re-parented cell (one `link`, no `cut` beside it), the bridge
   the editor draws over a deleted cell, and a division the user set.
5. `mask_changed`: for each node `n` in both sets, at frame `t = n //
   base` with `id = n % base`: changed unless
   `np.array_equal(returned_labels[t] == n, sent_labels[t] == id)`. The
   returned label is compared **by node id**, not after `% base` on the
   whole frame: a cell the editor added has an id of the editor's
   choosing, and its remainder could equal a real `nucleus_id`.
6. `mask_tracks` (decision 8a): build the link table of the returned
   graph over `N_S ∩ N_R` (the links of step 2, added nodes left out),
   run `pipeline.track_tables.derive_track_columns(table, timepoints)`
   on it, and for each
   distinct track that contains a `mask_changed` cell take all of that
   track's cells, sorted. Using the same function is what makes "the
   track, as the returned links define it" mean what it means everywhere
   else: the unbroken run between one division or start and the next
   division or end.
7. Every tuple is sorted by timepoint index, then `nucleus_id`.

`to_ops` writes, in order: a `delete` for each of `deletes`; a `cut` for
each of `cuts`; a `link` for each of `links`; then, for each cell of
`mask_tracks` not already deleted, a `delete` with `"why":
"mask_changed"`. Every op gets `id = new_id()`, `source = "motile"`,
`written_at`, `batch`, and `frames` for its cells' timepoints. Nothing is
written for `added_nodes` or for a changed mask as such (L8): All-Well
never imports a mask.

*Worked example.* Field `001`, base 1,000,000, timepoints `T1..T5`
(indices 0 to 4). Sent: track *a*, cell 1 at `T1`, `T2`, `T3`, dividing
into cell 2 and cell 3 at `T4`, each continuing to `T5`; track *b*, cell
5 at `T1` to `T5`. In Motile Tracker the user cuts `T2`→`T3` of *b*,
deletes cell 5 at `T4` (the editor bridges `T3`→`T5`), paints over cell 2
at `T5`, and adds a cell that receives id 4,000,777 with a link from
cell 3 at `T4`.

| Returned | Becomes |
|---|---|
| node 3,000,005 gone | `delete ["001","T4",5]` |
| 2,000,005 has no parent; its sent parent 1,000,005 survives | `cut ["001","T3",5]` |
| 4,000,005's parent was the deleted 3,000,005 and is now 2,000,005 | `link ["001","T3",5] → ["001","T5",5]` |
| node 4,000,777 not sent; its link from 3,000,003 | `added_nodes = (4000777,)`, `links_not_importable = 1`, no op |
| mask of 4,000,002 differs | `mask_changed = (("001","T5",2),)`; its track in the returned links is cell 2 at `T4` and `T5`, so `delete ["001","T4",2]` and `delete ["001","T5",2]`, each with `why` |

Five ops, in that order. After they are applied, cell 1 has one successor
left, cell 3 at `T4`, so by C7's rule cell 3 continues cell 1's track
(the parent's fate is recomputed from the links that remain, decision 8a),
and the two cells numbered 2 are in the per-cell table with no track.
`summary` gives the lead `Corrections came back from Motile Tracker.` and
the text `A01 · field 001: 1 link removed, 1 link added, 1 cell deleted.
1 track (2 cells) will be deleted because a mask was changed. 1 cell
added in Motile Tracker is not imported.`

*The count wording (decision 17).* The text is `<WELL> · field <fov>: `
followed by these clauses, each left out when its count is 0, numbers
written as digits, nouns singular at 1:

| Count | Clause |
|---|---|
| `len(cuts)` | `<n> link removed` / `<n> links removed` |
| `len(links)` | `<n> link added` / `<n> links added` |
| `len(deletes)` | `<n> cell deleted` / `<n> cells deleted` |
| `len(mask_tracks)`, with the cells they hold | `<n> track (<k> cell[s]) will be deleted because a mask was changed.` / `<n> tracks (<k> cells) will be deleted because a mask was changed.` |
| `len(added_nodes)` | `<n> cell added in Motile Tracker is not imported.` / `<n> cells added in Motile Tracker are not imported.` |

The first three are joined by `, ` and closed with a full stop; the last
two are sentences of their own. With every count 0 the text is `<WELL> ·
field <fov>: nothing was changed.` and the notice has no *Apply*.

*The notice (decision 17).* On entering `returned` the controller reads
the bundle and the return off the GUI thread, runs `compare`, and shows
in the notice strip `widgets.notice.Notice(lead, text,
severity="information", action_text="Apply", close_tip="Discard")`,
registered as `_tr_return_notice`. There is no dialog, and DESIGN.md §5's
*Review and apply…* is this notice's *Apply*. A `ReturnRejected` shows
its sentence as the text, with no *Apply*. Nothing is written until
*Apply*: the figures stay as they were and the notice stays.

- *Apply* (`actionTriggered`): `ops = to_ops(…, batch=uuid4().hex,
  written_at=<now>, new_id=lambda: uuid4().hex)`, then
  `report = apply_track_ops(ctx, well, ops)` (L10), and nothing else
  touches the edits file or the views. The bundle folder is then removed,
  the state is `idle`, and the status line reads `<n> corrections applied
  to <WELL> · field <fov>.`, followed by ` <m> could not be applied.`
  when the report declined any.
- *Discard* (`closed`): the bundle folder is removed, state `idle`,
  status `The returned corrections for <WELL> · field <fov> were
  discarded.` No edits file is written or changed.

*Tests:* `tests/test_tracking_return.py` (pure). `compare` on hand-built
tables and small label stacks, one case per rule with exact cells: the
worked example, asserted as the whole `Comparison` and the whole op list
(ids from a counter); a returned graph identical to the sent one, in
which the tracker left two cells unlinked, yields an empty `Comparison`
(unlinked cells are rows of `links.csv`, so they are not deletions); a
re-parented child yields one `link` and no `cut`; a child whose parent
was deleted and that was not bridged yields only the `delete`; two rows
for one node raises with the sentence; an added node whose id's remainder
equals a sent `nucleus_id` at that frame, with pixels elsewhere, changes
no mask. **Decision 8a's case:** a lineage of three generations — parent
track *P* dividing into *M* and *N*, *M* dividing into *M1* and *M2* —
with one pixel removed from one cell in the middle of *M*: `mask_tracks`
is exactly *M*'s cells; after `apply_edits` with the ops and
`derive_track_columns`, no cell of *M* is in the table, *N*'s cells are
still tracked and, being now *P*'s only successor, carry *P*'s
`track_id`, *M1* and *M2* are each tracked with an empty
`parent_track_id` and `start` `appeared` in the rebuilt table, and
`report.deleted` equals *M*'s cells. `summary`: every clause at 0, 1 and
2, and the all-zero text. `tests/test_tracking_return_notice.py` (the
page, with a returned folder written by the test and `FakeProcess`): the
notice's `lead()` and `text()` are the worked example's;
`action_button().text() == "Apply"` and `close_button().toolTip() ==
"Discard"`; the edits file does not exist while the notice is shown and
the Traces view's line count is unchanged; *Discard* leaves no edits
file and no bundle folder; delivered again, *Apply* writes exactly the
five ops (compared without ids and times) with one shared `batch` and
`source` `"motile"`, removes the folder, and the status line reads `5
corrections applied to A01 · field 001.`; a spy shows `append_ops` was
reached only through `apply_track_ops`. *Break it:* derive deletions from
the returned label stack instead of `links.csv` (the identical-graph case
reports deletions wherever a mask has no node); emit a `cut` beside a
re-parenting `link`; compare masks after `% base` on the whole frame (the
added-node case reports a changed mask); delete only the changed cell
under decision 8a (the three-generation case leaves *M*'s other cells
tracked); delete the changed track's daughters with it (*M1* and *M2*
vanish); emit an op for an added node.

**L10 — one write path, ready for an in-app editor** (§5.12,
decision 21). *Depends on:* L1, L2, L7, K1. *Files:*
`review/features/tracking/controller.py`,
`review/features/tracking/viewer_view.py`,
`review/data/track_store.py`.

```python
def apply_track_ops(ctx, well: str, ops: list[dict]) -> EditReport: ...
def withdraw_track_ops(ctx, well: str, ids: Iterable[str]) -> EditReport: ...
```

`apply_track_ops`: (1) completes each op that lacks them with `id`
(`uuid4().hex`) and `written_at`; `source` must be present and is not
defaulted; (2) previews: `apply_edits(links, ops, checksums)` on the
well's present corrected link table (the link columns of
`load_well_tracks(out_dir, well).links`, which already has every saved
operation applied), touching no file; (3) calls
`append_ops` with only the ops the preview applied, so a declined, stale
or unknown operation is never saved and its reason is in the returned
report; (4) refreshes. `withdraw_track_ops`: `remove_ops`, then the same
refresh; its report is the one `load_well_tracks` produces afterwards.
*The refresh,* one private function `_refresh_well(ctx, well)` and the
only place that does any of this: `review.data.track_store.invalidate(
out_dir, well)` (new: drops that well's memo entry);
`review.data.track_join.apply_tracks_to_cache(ctx, well)` when the well's
frame is held in `ctx.state.dataset.cache`, so the track columns on the
loaded cells are the corrected ones (a well not held is projected when it
is next read); if the focused track's cell no longer has a track, the
focus is cleared; `tr_recompute(ctx)`; and the viewer's `reload()`.

The viewer (`TrackViewer`) gains `current_cell() -> tuple[str, str, str,
int] | None` (`well, fov, timepoint, nucleus_id` of the frame under the
scrubber, `None` on a gap placeholder or with no track),
`focused_track() -> tuple[str, int] | None`, and an empty `QWidget` row
beneath the filmstrip, hidden, registered as
`ctx.widgets.register("_tr_viewer_actions", row)`.

Callers in this pull request: L7's *Apply* (`apply_track_ops`) and the
menu's *Discard corrections of <WELL> · field <fov>* (L5), which calls
`withdraw_track_ops` with the id of every op in the well's file whose
cells are in that field and then shows `<n> corrections of <WELL> · field
<fov> were discarded.` in the status line. It asks no question first: a
modal dialog cannot be driven in a test (CLAUDE.md §4), and the
operations remain recoverable only by correcting again, which the manual
says (G1).

*Tests:* `tests/test_tracking_edit_path.py`, written as an editor would
use the feature, with no Motile Tracker and no bundle. On J13's dataset
through `build_page`, a whole-movie track focused: (1) set the scrubber
to a mid-track frame, read `current_cell()`, call `apply_track_ops` with
one `cut` of that cell with `source="app"` and no `id`: the Traces view
now holds two lines for that lineage where it held one, with the exact
x-ranges of the two halves; the Table view lists both `track_id`s; the
viewer's track ends at the frame before the cut; the edits file holds
exactly one op, with that cell, `source` `"app"`, a 32-hex `id` and a
`written_at`; the held cache frame's `track_id` for the cut cell changed.
(2) `withdraw_track_ops` with that id restores the first drawing (same
line data as before step 1) and leaves `{"format_version": 1, "ops":
[]}`. (3) A `link` making a second cell a daughter of one parent turns
the Lineage view's branch into a fork at that timepoint, and a `delete`
removes exactly that cell's segment, as decision 8 defines. (4) A `link`
whose parent is later than its child returns a report with
`REASON_NOT_EARLIER`, and the edits file is absent. (5) The menu action
*Discard corrections of A01 · field 001*, with ops in two fields of
`A01`, removes only field `001`'s and the status line has the exact
sentence. (6) An AST guard over `review/` and `analyze/` built on
`tests/_repo_scan.parse_source`: a call to `append_ops` or `remove_ops`
appears only in `review/features/tracking/controller.py`;
`edits_path` is called only in `review/persistence/track_edits.py` and
`review/data/track_store.py`; a case in `tests/test_guards_bite.py` hands
the guard a synthetic module that calls `append_ops` and requires it to
fire. *Break it:* have L7's *Apply* call `append_ops` directly (the guard
names the file); skip `invalidate` in `_refresh_well` (test 1 still draws
one line); skip the re-projection (the cache-frame assertion of test 1
fails); save before previewing (test 4 finds an edits file).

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
- **L5.** The bundle needs the field's images, so the send action is also
  disabled, with its own sentence, when the dataset's images are not on
  this machine (L5, sentence 3, and how it is detected).
- **J11.** On the white publication plot theme the focus yellow and the
  warning amber fall below readable contrast; `DESIGN.md` §9 gives the
  fallback colours, taken from `ui.theme`, and J11's test asserts the
  focused line's colour under both themes.
- **K1.** `widgets/icons.py` has no play or pause glyph; add them there, in
  the way that file adds an icon, not as a painted shape in the viewer.

Where DESIGN.md and §9.9 differ, §9.9 is what is built (decision 17): the
band's button is a menu button labelled *Correct tracks*; returned
corrections are a notice with *Apply* and a *Discard* close symbol and no
dialog; and its counts are the five of L7, which have no "division set".

**G1 — manual.** *File:* `_Docs/Markdowns/README_WellViewer.md`. Two
headings, in two commits.

*With J2 (decision 20), so the help-topic guard never fails:* add the
heading `### Cell tracking` under `## Review mode — exploring results`,
immediately after the `### Nanowells` section and before `### Image
Browser`, with one paragraph saying what the page is; add its line to the
`## Contents` list beside Nanowells; `ui/help_topics.py::SECTION_BY_PAGE`
gains `"Tracking": "Cell tracking"`; and `scripts/profile_build.py::
README_SECTION_FEATURES` gains `"Cell tracking": "Tracking"`, so a build
without the feature drops the section. The heading text is unique in the
manual (`tests/test_help_topics.py::test_headings_are_unique`).
If E1's card is built by a `self._section(parent, "Track cells", …)`
call, `test_every_analyze_section_has_a_topic` also demands
`ANALYZE_SECTION_HELP["Track cells"]`; it maps to the second heading
below, which then lands in E1's commit instead.

*In phase 6:* the body of `### Cell tracking`, with `####` sub-headings
*The Tracking page*, *The track viewer*, *Correcting tracks with Motile
Tracker* and *What tracking does not do*; and, in the Analyze chapter,
`#### Tracking cells over time (remote runs)` placed after `#### Nanowell
arrays (Analyze ▸ Plate type, or the command line)`. Content: the form
section and what each option means; what the host needs and that
Bootstrap installs it; that only wells the run processes are tracked, and
Force; the files in `out/tracks/` with a table of every column generated
from `pipeline.track_tables.describe_columns()` (pasted, and held equal
by a test in `tests/test_track_tables.py` that compares the manual's
table rows with that function's output); the page's views, counts and
captions; the viewer; the round trip: installing with `python -m pip
install motile-tracker` into an environment of its own with Python 3.11
or later, *Set Motile Tracker location…*, what is sent, *Send back to
All-Well*, the notice and its five counts, that a changed mask deletes
its track and why, that added cells are not imported, *Discard
corrections* and that it cannot be undone except by correcting again,
that a session's files are in `out/.aw_roundtrip/`; and the limits: no
cross-field tracks, no death calls, nanowell runs not tracked, movies
longer than 2,147 timepoints cannot be sent for correction. *Tests:*
`scripts/test.sh tests/test_help_topics.py tests/test_doc_version_sync.py
tests/test_profile_build.py`. *Break it:* rename the heading; the
help-topic test names `SECTION_BY_PAGE['Tracking']`. No version literal:
the install line names no version, and `tests/test_doc_version_sync.py`
would fail on one unless its line also held an allow-listed name.

**G2 — architecture.** `_Docs/Markdowns/ARCHITECTURE.md`, in the sections
that already cover each area: the pipeline modules and the per-well call
(§6.2, §9.6), the env rule and readiness (§6.6), the files and key (§5.6's
list of what Review reads, and a dataset-layout entry beside §6.2i), the
projector, the feature package and its services, and the round trip: the
edits file and its one write path, the bundle, the launcher as a script
that is shipped and never imported, the session's states, and that the
child process gets a cleaned environment and why. Present tense, no
"new", no version. *Tests:* `scripts/test.sh
tests/test_doc_version_sync.py` and the docs lane.

**P1 — the host measurement.** Needs a GPU host that has been
bootstrapped with A2 to A5 in place, and one real plate already analysed
there or uploaded. It needs nothing of D or E: it runs B8's command by
hand. It does not gate the build (decision 9).

1. *Pick three fields:* from the plate's per-cell CSVs, the field with
   the most cells in any one frame, the median one and the sparsest.
   Record each one's cells per frame (minimum, median, maximum) and the
   image size. The densest figure replaces decision 10's assumption.
2. *Run,* in the `allwell-cellpose` env on a compute node with the GPU,
   for the well of each field, once per value of `N` in 400, 800, 1600,
   3200, and once with `N` = 1000000, which no field reaches, so the
   field is linked whole:

   ```bash
   nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader -l 1 \
       > gpu_$N.csv &  SMI=$!
   /usr/bin/time -v python -m pipeline.tracking --in_zip in/$W.zip \
       --out_zip out/${W}_out.zip --tracks_dir p1/$N --well $W \
       --filename_schema "$SCHEMA" --filename_sep "$SEP" \
       --nuclear_token $TOK \
       --mode greedy --model general_2d --tile_max_cells $N 2> time_$N.txt
   kill $SMI
   ```

   `--tile_max_cells` is the one option B8 has for this row; without it
   the step uses `TILE_MAX_CELLS`. Each `N` writes to its own folder, so
   nothing is reused between runs. Repeat `N = 400` with
   `--mode ilp`. A run that is killed or exceeds 30 minutes for one well
   is recorded as such, not repeated.
3. *Record,* per field and `N`: wall seconds for the well ("Elapsed" in
   `time_$N.txt`) and for the field (the gap between its progress line
   and the next, from the output), peak host memory ("Maximum resident
   set size"), peak GPU memory (the largest `memory.used` in
   `gpu_$N.csv`) and the GPU's total, the grid the record reports, and
   the record's counts of two-parent conflicts and unlinked cells.
4. *Agreement:* for each `N` above 400, the fraction of the links of the
   `N = 400` result (pairs of `(fov, timepoint, nucleus_id)` and its
   `prev_*`) that are identical in the `N` result, computed from the two
   `_links.csv.gz` files.
5. *Look at the links:* fetch one well, open it in Review, and in the
   Tracking page's viewer step through 20 tracks of the densest field
   chosen with a fixed seed from the Table view; record how many have a
   visibly wrong link and what kind (swap, missed division, false
   division).
6. *Decide the threshold.* `pipeline.track_tables.TILE_MAX_CELLS`
   becomes the
   largest tested `N` up to 3200 for which, on the densest field: peak
   GPU memory is
   at most half the GPU's total; the field's wall time is no longer than
   at `N = 400`; and agreement with `N = 400` is at least 99.5%. If no `N`
   above 400 meets all three, it stays 400. If the run with 400 itself
   fails or exceeds half the GPU, stop and report: that is a design
   problem, not a threshold.
7. *Where it is written.* While this tracker exists: a table in this
   row's notes with the host, GPU model and the numbers of steps 1 to 5,
   and the decision. Durably: the constant, changed in one commit with
   B5's test (which reads the constant, so only its fixture count moves)
   and the manual's sentence about dense fields; and the PR body, which
   states the measured densities, times and memory. ARCHITECTURE states
   the threshold as it is, with no history. If no host is available when
   the rest is done, the row stays `todo`, the threshold stays 400, and
   the PR body says so.

**G3 — closing.** Re-read every row against the tree (not against this
file), list anything owed, fix or decline it with the reason, then delete
this file and `_Docs/design/tracking/SPEC_GAPS.md` in the last commit and
say so in the PR body. The PR is labelled `minor`. The body states: which
lanes ran on which commit; that the real linker, the GEFF writer and the
Motile Tracker window run in no CI lane and how each was exercised (the
self-test, the `importorskip` tests, L4's recorded `--self-check`);
whether A1 and P1 were done on a host; and that a frozen build was not
made, so L9 rests on reading the spec.

## Counts

Derived from the rows of §6: 77 rows, 75 `todo`, 0 `doing`, 2 `done`,
0 `declined`.
