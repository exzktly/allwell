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
  original `label` (plus `coords` and a `weight` that is the constant 1 on every node: the link probability is the **edge's** `weight`), and every node's label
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
  - **Then run as one launcher.** A script doing all of L4's steps (read
    `links.csv`, write the GEFF, import it, open the window, cut one link
    through `UserDeleteEdge`, press the button, turn the export into
    `returned/links.csv` and `returned/labels.tif`, write `done.json`) ran
    on the same virtual display against a small bundle: 11 nodes, 6 links
    sent, 5 returned, and every returned label decoded to the label that
    was sent (decision 7).
  - **Positions are not passed to the editor.** With a position column
    named in the import's name map, `import_from_geff` tests that a
    node's position lies inside its mask and raised `ValueError("Error
    testing seg id: …")` on a ring-shaped cell, whose centroid lies in
    its hole. With only the time axis and the label id named, the same
    bundle imported, opened, was edited and exported; the editor computes
    positions from the masks.
  - **Still not verified:** a person editing by hand in the window;
    Windows and macOS; a frozen build starting the launcher; and whether
    TrackMate and Mastodon round-trip the same way, which nothing here
    tested.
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
in (§9.1a decision 20). **This section is the one place order is stated.**
No row uses anything made by a row after it; where one test of a row
needs a later row, that test, and only it, is written in the later row's
commit, both specifications say so ("this test lands with X"), and the
earlier row is `done` without it. Those tests are listed after the phases.

1. **The tables** — `pipeline/track_tables.py`, pure logic, fast lane:
   C7 + the first part of B6 (the manifest entry for this module; B6's
   entry for each later file lands in the commit that creates that file,
   and B6 is marked done when the last is in), C9,
   H1 + H2 + H3 + C8 (one function), C1 + C10 (one writer), C2 (the
   primitive and its contract; its `DECISION_SITES` entry waits for B8),
   F2. Everything after reads what this writes.
2. **Review reads tracks, and the page** — no Trackastra, no host:
   J13 (the test dataset, written by phase 1's writers), C3 + C4 (the
   store applies no edits until L2), C5, H4, J1, J2 + the first part of
   G1 (the README heading and its help topic, §9.10; J2's profile entry
   lists only paths that exist at that commit, and each later row adds
   its own), J3, J4, the first part of J10 (the focus state and
   `set_focus`, which is all J5 needs), J5, J6, J7, J8, J9, J11, K1, the
   rest of J10 (picking and Saved Plots, which need the viewer; J10 is
   marked done here), K2, K3, K4, K5.
3. **Corrections** — L1, L2, B1 + its part of B6 (the bundle reads pixels
   with the step's own reader, so `pipeline/tracking.py` starts here, and
   `well_timepoints` is defined in this commit), L3, L4 + L9, L5, L6,
   L10, L7 + L8, then J12 (its phone test covers the viewer, the Controls
   sheet and the corrections notice, so it follows all three).
4. **The step and its environment** — B4, B2, B5, A2 + its part of B6
   (the tracking requirements file), A3, A4 (`weights_path` and the
   download, which need no linking), B3 + B7, A5, B8 + C2's decision
   site, F1 (it adds the exchange callable B8 calls), A6. After this
   phase `python -m pipeline.tracking` runs on a host by hand, which is
   what P1 uses.
5. **The remote run, the form, the Datasets tools** — D1 + D8 + its part
   of B6 (`pipeline/tracking_launch.py`), C11, D2, D3 (with the manifest
   entry of any `pipeline/` file it creates), D7, D4, D5, E3 + E1 (the
   section is written in `analyze/tracking_section.py` and reached
   through the hook from its first commit), D6 (its existing-output rule
   reads E1's form state), E2, J14 (it needs J1, J2, C3, E3 and J13, and
   is the last row that changes code under the feature's paths), C6 (it
   carries the edits file, so it follows L).
6. **Host, documents, closing** — A1 and P1 on a real host (or left
   `todo` and said so), the rest of G1, G2, then G3, which deletes this
   file. The pull request is opened after G3.

**Tests that land with a later row** (§9.1a decision 20). Each is
written in the later row's commit and named in both rows' Evidence
cells:

| Test | Belongs to | Lands with | Because it needs |
|---|---|---|---|
| the gap placeholder after a correction | K2 | L2 | the edits file applied by the store |
| the send action's sentences 5 and 6 (a session is open; a return is waiting) | L5 | L6 | the session's states |
| pressing the send action with an unapplied return in the folder shows the notice (L6 asserts the state and the status line) | L6 | L7 | the notice |
| the *Discard corrections* menu action, and its test | L5 | L10 | `withdraw_track_ops` |
| no link crosses a gap, through `track_field` | B4 | B8 | `track_field` |
| a cell walking across a tile boundary has one `track_id` after `stitch`, `edges_to_links` and C7's `derive_track_columns` | B5 | B7 | `edges_to_links` |
| the `--fetch_weights` command | A4 | B8 | the command's `main` |
| the `--self_test` command | A5 | B8 | the command's `main` |
| the drawn Traces line `gid` `track:A01:1`, y 101 to 211, on `min_steps` 0 | J1 | J4 | the Traces view |
| the drawn figure on A01, A02, B01 with `failed=("B01",)`: the first caption text exactly "1 of 3 selected wells are not drawn: B01 (tracking failed (out of memory))." (drawn first, before the Traces caption lines), `_tr_status`'s text starting "2 of 3 selected wells in 3 groups", and no line's `gid` naming B01; break it: drop the caption's warning line | J3 | J4 | the Traces view's draw, caption and status line |
| `tracking.show_track` and `tracking.track_of` declared on the descriptor and resolvable (`test_feature_services_partition.py::test_every_declared_service_is_called`) | J1 | K5 | the controller functions K5 writes; a declared service whose function is missing fails that guard |
| `colour_limits` moved from `lacks` to `has` in `_style_facets.py`, with `"_tr_fig": "tracking"` added to `tests/test_colour_limits.py::_FEATURE_OF` | J1 | J5 | the Lineage view's colour bar (J11 keeps the facet answer in step) |
| `SPEC_PAGES` entry `review.features.tracking.controls` (`_tracking_page`, `_tracking_views`, the `_tr_binder` lambda, `_tracking_quiet`) | J2 | J4 | the first `ControlSpec` in `controls.py`; an entry for a module with none fails `test_every_spec_module_is_walked` |

§9 gives each row's files, signatures, tests and the edit that must break
it.

## 5. Design

### 5.1 Environment

- A new file, `requirements-remote-tracking.txt`, holds
  `trackastra[ilp]==0.5.3` and `motile==0.4.0`, each with its reason beside
  it (§3), constrained by `requirements-remote-cellpose.txt` so that
  installing it cannot move that file's pins. It is installed into the
  `allwell-cellpose` env by its own bootstrap step with its own markers, so
  a failure leaves Cellpose ready and tracking unavailable (§9.1a decision
  13).
- Two rosters must not be confused. `TRACKING_REQUIRED_IMPORTS` (what the
  bootstrap's tracking step installs and probes) names `trackastra` and
  `motile`, so the next bootstrap of a host installs them;
  `CELLPOSE_REQUIRED_IMPORTS` is unchanged. `CELLPOSE_IMPORTS` in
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
2. **Check for gaps** against the well's timepoints: the union of the
   timepoints of the nuclear images in the input archive and of the label
   images in the output archive (§9.1a decision 1; `pipeline_info.json`
   describes the input folder the run was handed, which in a batched run is
   one batch). A field with a missing
   timepoint is **not linked across the gap**: its tracks are split there
   (decision 8), each side linked on its own, and the record (§5.3) lists the gap
   per field. A track must never silently jump a missing frame.
3. **Correct whole-field drift.** A plate imager returns to each field with a
   small positioning error at every timepoint, which moves every cell together
   and is indistinguishable, to a linker, from motion. Estimate one translation
   per frame, a number of pixels and not a whole pixel, by phase correlation
   (`skimage.registration.phase_cross_correlation`, upsampled twenty times) of
   each **binary mask** (`labels > 0`) against the masks 1, 2, 4, 8, 16 and 32
   frames earlier, and solve for all the frames' drifts together by reweighted
   least squares (row B2). Registering each frame only against the one before
   it never sees a drift of under half a pixel a frame and adds each step's
   error to the next, which measured 123 px of error on static cells over 200
   frames. Never the raw image, which the probe showed fails on a camera
   offset (§3). The recorded drift, and so the corrected positions, are the
   numbers; the label and image stacks the linker reads are shifted by the
   drift rounded to whole pixels, by shifting and never by interpolating
   (label values must survive). The shift is recorded per frame in the
   record. On by default; it can be turned off.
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
| `out/tracks/<WELL>_edits.json` | Review: written only by `append_ops` and `remove_ops` in `review/persistence/track_edits.py`, which only the controller's `apply_track_ops` and `withdraw_track_ops` call (§5.12) | The corrections. The tracking step never reads or writes it. `track_edited` is derived from it in Review and stored in no file |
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
| `step_px` | derived | Distance from the cell's predecessor (the cell its link names), on the corrected positions; empty where the cell has no link. A daughter's first cell therefore has one, measured from its mother, and it counts towards no track's path |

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
- `provenance`: mode, model, hash of the weights file, Trackastra version
  (each of those two null when it could not be read), drift correction on
  or off, frame interval in minutes, and the `nuclear_token` the nuclear
  images were named with.
- `parameters`: `edge_margin_px`, `tile_max_cells`, `node_id_base`, the
  sign convention of the drift shifts (`drift_sign`), and the
  `filename_schema` and `filename_sep` the names in the archives were
  read with, so a reader can recompute a field's digest from
  the record alone.
- `columns`: for each column of the two tables, whether it is stored or
  derived, its unit, and one sentence.
- `fields`: per field, `status` (`tracked`, `skipped` or `failed`, the
  last two with a `reason`; a field linked in more than one run is known
  by its `gaps` and a tiled one by its `tiling`), its `timepoints`,
  `gaps`, the image shape, the cumulative drift per timepoint and the
  timepoints where it could not be estimated, the tiling grid and overlap,
  the counts of cells, of unlinked cells, of two-parent conflicts and of
  cells the drift shift pushed out of the frame, and **`labels_digest`**. The exact keys are
  in §9.3 (C10).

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
  fetched; the launcher writes a record with no fields and a `not_tracked`
  object, `{"status": "skipped", "reason": "the tracking environment is
  not ready on this host (run Bootstrap)"}`. There is no fallback env.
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
sealed, so the resumed run processes it again; a suspend during tracking
ends the subprocess, removes the well's tracking files and returns without
sealing (row D3). On a resume where the files
are still on the host, a field whose key matches is skipped.

**Progress.** The subprocess prints `Well <id>: tracking field <i> of <n>`,
which the launcher passes through to the pipeline's log.
`services/pipeline_runner.py::ProgressTracker.parse` turns it into the
run-level stage `track` and a per-well field count, and the step's closing
line `Well <id>: tracked <k> of <n> fields` into that well's `track` stage.
For a run with tracking on, the run dashboard's rail shows *Tracking*
between *Process* and *Threshold* (`widgets/run_dashboard.py`), counting
the wells with at least one tracked field; a run without tracking has no
such row, and a well's dial is unchanged by it. Without it a well would sit
at "processing" for minutes after its last image.

**Failure.** A tracking failure is the well's record saying `failed` with the
error, a WARNING line in the run log naming the well, and nothing else: the
well is still sealed and fetched, the run's exit code does not change, and the
well is complete in the run report, because its measurements are whole.

**Fetch and delete.** `Fetcher._fetch_one` also pulls the well's four step
files from `out/tracks/`, the way `fetch_nanowell_tables` pulls a nanowell
well's tables, and the batched run's delete list gains them.

**Incremental runs are not tracked** (decision 11). With tracking ticked,
"Fill in what's missing" is a run problem on the form, and the pipeline's
parser refuses `--track` with `--incremental`. A resume that the app itself
would make incremental is run by whole wells instead when tracking is on
(row D6): wells finished here are skipped and keep their tracks, and every
other well is sent whole, analysed again and tracked. To track a well that
gained timepoints, run it again with "Redo it".

**A well that was already analysed is not tracked by ticking the box.** The
tracking options are deliberately not part of the settings digest
(`util.settings_digest.KEYED_ON`): if they were, turning tracking on would
re-segment the whole plate. The cost is that a finished well is skipped by the
run and so never reaches the tracking call. The run log says how many wells that
is before anything is uploaded, and that choosing "Redo it" (or naming them
under Force these wells) re-runs them; the form section carries the same rule as a
fixed sentence (row E2). Tracking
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
- **Stale tracks are not joined.** `load_well_tracks` compares each field's
  recorded digest with the archive on disk first and drops the rows of a
  field that differs. The track columns are always added, and are empty for
  those cells; the store records, per field, why, and the Tracking page and
  a load notification show it.
- **Corrections are applied in the same place** (§5.8): tracker links plus the
  edits give the final links, and the track columns are derived from them.
- **Time.** The per-cell CSV already carries `timepoint_hours`, parsed from
  the timepoint token. The frame interval is taken from the acquisition record's
  `started_at` when every timepoint has one (`util/acquisition_record.py`,
  found in the dataset's `in/` folder or beside the output folder), else
  from the timepoint tokens when every one parses as a time, else from the
  value typed on the Analyze form, which the tracking record stores as
  `provenance.frame_interval_min`. Uneven spacing is reported.
- **Datasets tools.** None of them carries a file it does not know, so today
  each would silently drop `out/tracks/`. Row C6: Merge plates carries a
  well's tracking files, corrections included, under its new well name; Subset carries them only when the
  subset filters by wells alone (no timepoint, field or channel filter), and
  otherwise drops them and says so in its log; Concatenate drops them and says so, because joining
  two movies makes a new movie nobody tracked; Validate & Repair reports each
  well's tracking state and treats neither absence nor staleness as damage.

### 5.6 Analyze form

A **Track cells** section: on/off, mode (`greedy` default, `greedy_nodiv`,
`ilp`), model (`general_2d` default, `ctc`), drift correction
(on), and the frame interval in minutes, blank by default; a blank field
sends no interval and Review takes it from the data (decision 14, row C5),
where uneven spacing is also reported. The section is enabled only when
the run's target is a remote host; on a local target it is disabled and
says why. A restored job or preset that carries tracking with a local
target, with a nanowell format, or with "Fill in what's missing" is a run
problem that blocks the run and names the way out (decision 11, row E1).
For a nanowell run the section is unavailable and says that nanowell runs
are not tracked (decision 7).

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
  `derive_track_columns`, a `track_edited` column marks every cell of a
  track an operation touched and every cell a `delete` took out of
  tracking, and the per-track table is recomputed from the final links
  (0.9 s for a dense well, §3). The frame checksums are read once per
  load, from the archive's directory, however many operations there are.
- **Re-tracking keeps the edits.** An operation that no longer applies to the
  new links, or whose frames changed, is left out and counted, each kind
  separately; the page's caption and the viewer state both counts (L2).
  Nothing is removed from the file, so a correction applies again when
  its frames and links return.

**Out.** The *Correct tracks* menu button on the Tracking page sends **one
field of one well**: the focused track's field, or with no track focused
the first field of the first selected well that has tracks. The action's
text names the well and field. It writes a bundle folder,
`out/.aw_roundtrip/<WELL>_<fov>/` — a hidden working folder, named like
the dataset's other `.aw_*` entries, which no Datasets tool carries and no
fetch touches; only the edits file is kept. One correction session runs at
a time:

| File | Holds |
|---|---|
| `nuclear.tif` | The field's raw nuclear frames, `(T, Y, X)` |
| `labels.tif` | The field's label stack, `(T, Y, X)`, the `_labels` images unchanged |
| `links.csv` | One row per tracked cell: `node_id`, `t`, `y`, `x` (image coordinates, drift removed), `nucleus_id`, `parent_node_id`, with the current links (tracker plus edits). A cell a correction deleted has no row; its mask is still in `labels.tif` |
| `bundle.json` | `format_version`, well, field, the well's timepoint tokens in order, each frame's checksum, and `node_id_base` |

and starts Motile Tracker with All-Well's launcher script and the bundle path.
`node_id` is `timepoint index × 1,000,000 + nucleus_id` (§5.7), so every node
that comes back names its cell.

The bundle is CSV and TIFF on purpose. The local app's environment cannot hold
`geff` (the same pin conflict as Trackastra, decision 1), so All-Well never
reads or writes GEFF on the user's machine. **The launcher**, which runs
inside Motile Tracker's own environment where `geff` and `funtracks` exist,
turns `links.csv` into a GEFF holding each node's time and label id and
no position (§3), opens it with `funtracks.import_export.
import_from_geff` beside the two image stacks, shows the window in editing
mode, and adds one button, **Send back to All-Well**.

**Back.** That button exports what the editor now holds
(`export_to_geff(seg_relabel=None)`), and the launcher turns it into
`returned/links.csv` and `returned/labels.tif`, then writes
`returned/done.json` last and closes the window: one session sends back
once. All-Well looks for `done.json` once a second while the process
runs, reads the two files, and compares them with what it sent: links
removed, links added, cells missing, cells whose mask differs, and nodes
whose id names no cell it sent. It shows that summary in a notice on the
Tracking page and writes nothing until the user presses *Apply*, which
hands the operations to `apply_track_ops` (§5.12); closing the notice
discards the return. A window closed without sending back changes
nothing, and the page says so.

**When the editor changed a mask.** A cell whose mask changed and a cell the
editor added are detected exactly (the prototype found one reshaped cell among
1,069, §3). Neither mask is imported: its measurements would not describe
it. A cell the editor added is listed and otherwise ignored. A cell whose
mask changed takes its whole track out of tracking (§9.1a decision 8a):
every cell of that track is written as a `delete`, its daughters start
lineages of their own, and the notice states how many tracks that is
before anything is applied. Link corrections and deletions from the same
session are imported. Accepting edited masks needs the pipeline to
re-measure them, which is later work (§8).

**Where Motile Tracker comes from.** It cannot share All-Well's environment
(Python ≥ 3.11, numpy ≥ 2, its own Qt), so it is a separate install on the
user's machine. All-Well stores the path of that environment's Python
(the menu's *Set Motile Tracker location…*, decision 10), checks it by
asking that Python for the installed versions of `motile-tracker`,
`funtracks`, `geff` and `napari`, and the manual gives the install
command. The send action is disabled, with that reason, until the check
passes; a version other than the one verified warns and does not block.
Installing it for the user is later work.

**What was run before planning this** is in §3: the round trip through
`funtracks` across the two environments, and the launcher against a real
Motile Tracker window.

### 5.9 The Tracking page

**Where it lives.** A page of its own, `Tracking`, in the rail's **Assays**
group beside Nanowells: like that page it means something only on a dataset
with a particular kind of result. The package is `review/features/tracking/`,
registered by one `FeatureDescriptor` in `review/features/registry.py` with the
keywords the Nanowells descriptor uses (row J1 lists them in full). The
Nanowells package is the template: a view tab bar, one control band whose
controls are shown per view, a status line, one plot card and a widget in the
inspector's Detail tab. The file split is in §9.7. It is its own page, not a
Plotting leaf, so the *Adding a Plotting leaf* rosters do not apply; row J2
lists, with the exact entry, every roster that does. The page's settings are
not written to the dataset's persistence file; they travel with a Saved Plot.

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
| `straightness` | `net_px / path_px`; empty when the track did not move, and when it has a step across a skipped timepoint |

Lengths are stored in pixels and frames, because those are what the step
knows. Review converts to µm when the dataset's acquisition record carries a
pixel size (`util/acquisition_record.py`, `pixel_size_um`) and to hours when
the frame interval is recorded (row C5), and labels the axis with the unit it
actually used; a figure never mixes the two. A duration (a cycle, a track's length) is the hours of its last timepoint
minus the hours of its first, with the hours of each timepoint resolved once
per well as row C5 resolves them (the acquisition record's times, else the
timepoint labels, else the typed interval), so an unevenly spaced movie gives
true hours. The per-cell CSV's `timepoint_hours` column is not used by the
page.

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

1. **Traces.** A chosen measurement and channel (the pair Scatter's axes
   offer, resolved to one per-cell column) against time, one thin line per track with the well and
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
   columns above in display units. Share ▸ **Save track table…** writes what it
   shows; Share ▸ **Save cell data…** writes every included cell that is in a
   track, at every timepoint, of the selected wells that have usable tracks.

**Scale.** The per-track table is small (the probe field: 725 tracks from
25,378 cells; §3). The plate-wide views read only it. Traces and Lineage need
per-cell rows; they read them one well at a time through
`review.data.data_loading.get_rows`, as Spatial's collector does, because the
row cache is bounded and a tracked plate need not fit in it, and they run off
the GUI thread.

**Picking.** A click on a line in Traces, a branch in Lineage, a small point
in Divisions or Motility, a path in Motility or a row in the Table focuses
that track: it is highlighted in every view, its lineage becomes the Lineage
view's subject, and the track viewer opens on it (§5.10). The nearest track
within 6 px is taken and the focused one preferred; a click on empty figure
area does nothing. The focus is `(well, track_id)` on the page's state object
and goes into a Saved Plot with the rest of the view state. No event-bus
signal carries it (decision 19), and it is not the app-wide focused cell.

**Phone layout.** The page adds no phone code beyond the declarations its
widgets already make (the band declares itself `controls`, the plot card
builds its canvas with `make_canvas`): controls in the ⚙ Controls sheet, the
figure full width, and the track viewer in the inspector's Detail tab, which
on a phone is the Detail tab of the same sheet (decision 17).

**What the page does not do**: edit tracks itself (it sends them out, §5.8),
classify death, follow a cell across fields, or estimate cycle length under
censoring.

### 5.10 The track viewer

Clicking a track shows that cell's own images over time, in the app.

- **What it shows.** A scrubber over the track's timepoints with play and
  step, the current frame's crop with the nucleus outlined, and a filmstrip of
  thumbnails across the whole track. Channel and raw/corrected source are
  chosen as in Scatter's cell viewer (`review/features/scatter/cell_viewer_view.py`).
  Frames are read whole through `review.data.frame_load.load_frame_array` and
  `load_mask_array` (the resolver that refuses an ambiguous file rather than
  guessing one) and cut by the viewer; Scatter's `load_cell` is not used,
  because it returns a box around the mask whose size changes with the cell.
- **The crop does not jump and the brightness does not lie.** Every frame is
  cut to one square window, sized from the track's largest cell area (twice
  its equivalent diameter plus the usual padding; the per-cell table has no
  bounding boxes) and centred on the cell's centroid in image coordinates,
  zero-filled past the field's edge, so the cell stays put while its
  surroundings move. One display range (the 1st to 99.9th percentile of the
  track's frames) is used for the whole track, so a cell
  that gets brighter looks brighter; a per-frame auto range would hide exactly
  the change a timecourse is looked at for.
- **Divisions and ancestry.** A track's parent and daughters are thumbnail
  cards that are always present when the track has them, and lit when they
  are the next thing to look at: the parent at the first frame, the daughters
  at the last (decision 17). Clicking one focuses that track, so following
  them walks the lineage. A frame the track has no cell in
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
  a sentence naming the archive that was not found and its folder, in place
  of the frame; the figures still work, because they need only the tables.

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
| `analyze/tracking_section.py`, `analyze/tracking_controls.py` | the Analyze form's tracking section and its control specs (E1, E2) |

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
  delete (D: `pipeline/file_lock.py`, `services/remote_fetch_tracks.py`,
  the `track*` fields of `analyze/form_state.py` and
  `services/pipeline_service.py::_emit_tracking_flags`), and the
  `tracking` block of `pipeline_info.json` (C11);
- `review/domain/acquisition_time.py`, the acquisition-clock helpers the
  Nanowells and Tracking features both use (C5);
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
   the track columns for that well, and calls the page's one refresh
   (`tr_refresh_well`), which redraws every Tracking view and the viewer.
   `append_ops` and `remove_ops` are called by nothing but this function
   and `withdraw_track_ops`. The Motile Tracker return (L7) is one caller:
   it turns a returned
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
   file, by id: the controller's `withdraw_track_ops(ctx, well, ids)`,
   which calls `remove_ops(out_dir, well, ids)` in the persistence module
   and then the same refresh. That is what an undo in the app will call,
   and it is used in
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
8. Track ids are not stable across an edit: they are numbered well-wide in field order (decision 5), so a cut in field 001 shifts every id in field 002 by one. Anything that holds a track across a refresh (the viewer's `focused_track()`, a selection, a pending operation) holds a cell address `(fov, timepoint, nucleus_id)` and finds its track again after the refresh; it never holds a track id.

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
| A2 | Pin both in a file of their own, `requirements-remote-tracking.txt`, constrained by the Cellpose file, with reasons, and nothing that installs gurobipy | done | `tests/test_track_env.py`: `test_the_tracking_file_pins_exactly_what_the_roster_names`, `test_no_requirement_line_installs_gurobi`, `test_the_tracking_file_is_constrained_by_the_cellpose_file`, `test_the_cellpose_rosters_do_not_name_trackastra`, `test_the_tracking_file_is_sent_and_bundled`. Break it seen: `motile==1.0.0` failed the first with an AssertionError naming `motile`; the `-c` line commented out failed the third. B6 entry for this file is in the manifest; B6 itself waits for the other four files |
| A3 | A tracking install step with its own rosters, probe lines and markers, leaving every Cellpose roster as it is; a tracking readiness helper in `services/remote_conda.py` | done | `tests/test_track_env.py`: `test_a_complete_tracking_install_is_left_alone`, `test_a_missing_trackastra_is_installed_with_its_own_markers`, `test_a_failed_tracking_install_is_said_and_returns_false`, `test_tracking_is_not_installed_into_an_incomplete_cellpose_env`, `test_the_probe_parses_the_tracking_lines`, `test_the_probe_script_carries_the_tracking_roster`; `tests/test_track_env_readiness.py` (7 cases, including decision 13: a failed tracking install leaves `aw_cellpose_env_ready` true); the step-list test in `tests/test_bootstrap_cellpose_env.py` lists `install_tracking_deps`. Break it seen: removing the marker call from `aw_track_env_ready` failed the no-marker and wrong-version cases (`rc=0` against `rc=1`); passing `pip_cellpose` as the install step's tag failed `test_a_missing_trackastra_is_installed_with_its_own_markers` (the install-step test, not a readiness case, because the readiness cases write marker files and never call the install). `prepare_tracking` and its call are A4's |
| A4 | Bootstrap pre-fetches the weights into `~/.allwell-models/trackastra/`; the step refuses to download | done | `tests/test_track_step.py`: `test_weights_path_refuses_an_empty_folder`, `test_weights_path_refuses_a_missing_folder_and_creates_nothing`, `test_weights_path_returns_the_model_s_folder`, `test_weights_path_refuses_an_unknown_model_with_a_value_error`, `test_weights_path_imports_nothing_heavy`, `test_the_environment_variable_wins_over_the_home_folder`, `test_the_weights_hash_reads_names_sizes_and_bytes`, three `test_fetch_weights_*` cases against a `trackastra.model` stand-in, `test_only_fetch_weights_may_download`; `tests/test_track_env.py`: `test_the_prepare_script_fetches_then_self_tests`, `test_the_prepare_script_stops_at_the_first_failing_line` (the script run under bash against a temp HOME and a stub `python`), `test_the_prepare_step_sends_its_script_to_bash_logged_not_captured`, `test_a_failed_prepare_is_said_and_does_not_stop_the_bootstrap`, `test_the_weights_are_not_prepared_when_the_tracking_install_declined_or_failed`, `test_the_prepare_script_touches_no_cellpose_marker_and_is_not_in_the_every_run_helpers` (nothing tracking-related in `CONDA_ENV_SHELL_HELPERS` or the inlined guard); the step-list tests in `test_track_env.py` and `test_bootstrap_cellpose_env.py` list `prepare_tracking` after `install_tracking_deps`. Break it seen: dropping the emptiness check failed `test_weights_path_refuses_an_empty_folder`; passing the model folder as `download_dir` failed `test_fetch_weights_downloads_into_the_root_and_returns_each_hash`; sorting by path parts failed the hash test; calling `prepare_tracking` whatever the install returned failed the declined/failed test; `|| true` on the fetch line or activating `allwell` failed the script tests. `link_stack`'s two A4 tests land with B3, and the `--fetch_weights` flag with B8; second round: **weights hash definition** is the first 20 hex digits of a SHA-256 over, for each regular file under the model's folder in ascending order of its POSIX relative path (names or folders starting with `.` skipped, symbolic links followed, a link loop walked once), the bytes of `<n>\n` (n = byte length of the UTF-8 relative path), the relative path, `\n<size>\n`, and the file's bytes, so `{"p": b"q\n0\n"}` and `{"p\n4\nq": b""}` differ (`test_the_hash_cannot_be_forged_by_a_file_name`); `test_a_dot_file_is_not_a_weight`; `test_a_linked_sub_folder_s_files_are_included`; `fetch_weights` skips a model whose folder is complete (`test_a_complete_model_is_not_downloaded_again`) and removes a folder with no weights before downloading, since the downloader skips an existing folder (`test_an_empty_model_folder_is_removed_before_the_download`), and `weights_path`'s refusal for an empty folder names it (`... run Bootstrap (the folder <path> holds no weights; delete it)`, `test_weights_path_refuses_an_empty_folder`); `pipeline/tracking.py` has `build_parser()` and `main()` with `--fetch_weights` (prints `weights folder: <root>` and `<model>: <hash>`, exit 0; any failure printed to stderr, exit 1), `--self_test` declared and failing with exit 1 and `the tracking self-test is not built yet` until A5, an unknown flag exit 2, no flag usage and exit 2 (`test_fetch_weights_command_*`, `test_the_self_test_flag_fails_loudly_until_it_is_built`, `test_an_unknown_flag_is_argparse_s_exit_2`, `test_no_flag_prints_usage_and_exits_2`), and every flag the prepare script passes is an option of the parser (`test_every_flag_the_prepare_script_passes_is_an_option_of_the_parser`); `test_prepare_reports_any_nonzero_exit_of_either_line` runs the real script under bash for exit 1, 2 and 3 on each line, with the active env recorded by the stub `python` (always `allwell-cellpose`). Break it seen: `not in (0, 1)` in `prepare_tracking`, an extra `conda activate allwell`, always downloading, no removal of an empty folder, a hash without the length prefix, counting dot files, not following links, a passing `--self_test`, and a swallowed fetch failure each failed the named test; `test_link_stack_passes_the_root_as_download_dir` and `test_link_stack_asks_for_weights_before_importing_trackastra` landed with B3; review round: `weights_path` requires `config.yaml`, `model.pt` and `train_config.yaml` directly in the folder (`REQUIRED_WEIGHT_FILES`; `test_weights_path_refuses_a_folder_that_lacks_one_of_the_three_files[3 files]`, `test_a_required_file_must_be_a_file_in_the_model_s_own_folder`), and `fetch_weights` removes a partly filled folder before it downloads (`test_a_partly_downloaded_model_folder_is_removed_and_fetched_again`); every fixture that builds a fake model folder now writes all three files; B8 landed the command's tests: `test_fetch_weights_command_prints_an_unavailable_host_and_exits_1` and the flipped self-test flag test (`test_the_self_test_flag_runs_the_self_test_and_no_longer_says_it_is_not_built`, which replaces `test_the_self_test_flag_fails_loudly_until_it_is_built`) |
| A5 | `--self_test` covering `greedy` and `ilp`, run by the bootstrap, its result kept as a marker the readiness helper reads | done | `selftest_frames`, `self_test`, `linker_versions` and `write_selftest_marker` in `pipeline/tracking.py` (`SELFTEST_MODES`). `tests/test_track_step.py`: `test_the_self_test_frames_are_what_the_spec_says` (shapes, dtypes, labels, the disc centres and the `expected` map), `test_the_self_test_frames_cannot_be_paired_by_label` (no label pairs with itself; nearest centroid equals `expected` exactly), `test_self_test_passes_a_linker_that_pairs_by_position`, `test_self_test_names_the_pairs_of_a_linker_that_pairs_by_label` (`wrong pairing: [(1, 1), ...]`), `test_self_test_reports_a_failing_mode_without_raising`, `test_self_test_asks_for_each_mode_with_the_general_model_on_the_given_device`, `test_the_marker_is_not_written_when_a_mode_fails` (a marker already there is gone), `test_the_marker_is_not_written_for_no_results_at_all`, `test_the_marker_holds_the_versions_the_readiness_helper_reads`, `test_linker_versions_are_empty_for_what_is_not_installed`, and `test_the_real_linker_passes_the_self_test`, which skips here (no Trackastra, Torch, motile or weights) and was never run. Break it seen: the marker written whatever the results failed the not-written test and the no-results test; no removal of an earlier marker failed the not-written test; `"ok"` whatever was found failed the wrong-pairing test; frame-1 labels equal to frame-0's failed the cannot-be-paired-by-label test; an empty `versions` in the marker failed the versions test. `main`'s `--self_test` is still A4's failing stub (`test_the_self_test_flag_fails_loudly_until_it_is_built`), so the bootstrap's self-test line fails on a real host until B8 wires it to these functions (marker path `Path(sys.prefix) / SELFTEST_MARKER_NAME`); `test_the_self_test_command_exits_1_and_leaves_no_marker` lands with B8; review round: the failure text is `wrong pairing: <found> (t_prev, id_prev, t_next, id_next), wanted <wanted>` (extends the spec's format), and the comparison is of the whole four-column edge list, so an extra edge or a wrong frame is not `ok` (`test_self_test_refuses_a_linker_that_adds_an_edge_beyond_the_right_six`, `test_self_test_refuses_a_right_pairing_in_the_wrong_frames`); `device` reaches `link_stack` (`test_self_test_asks_for_each_mode_...` runs it with `cuda`) and `write_selftest_marker(..., *, device="cpu")` writes it: **a green CPU self-test says nothing about a CUDA run**; `SELFTEST_MARKER_NAME` and `SELFTEST_DISTS` are the pipeline's side of the marker contract and `tests/test_track_env_readiness.py::test_the_pipeline_and_the_readiness_helper_agree_on_the_marker` writes a marker with the writer and requires `aw_track_env_ready` to accept it; `greedy_nodiv` is not self-tested (it runs the same `track_greedy` with `allow_divisions=False`) and only `general_2d` is, although `ctc` is offered; B8's `--self_test` removes the marker before linking (B8's spec); B8 landed `main`'s `--self_test` (marker removed first, `self-test <mode>: <result>` per mode, `write_selftest_marker`, exit 0 or 1) and `test_the_self_test_command_exits_1_and_leaves_no_marker`, `test_the_self_test_command_removes_the_marker_before_linking`, `test_the_self_test_command_exits_1_when_a_mode_pairs_wrongly` |
| A6 | Rewrite the stale ARCHITECTURE paragraph ("Feature-stack dependencies", which says `requirements-remote.txt` pins trackastra and btrack; it does not) | done | The paragraph now names the three remote files and the env each goes into (`requirements-remote.txt` into `allwell`, the other two into `allwell-cellpose`), `-c requirements-remote-cellpose.txt` as the tracking file's first line, `install_tracking_deps` with its own `pip_tracking` markers and never a `pip_cellpose` one, `aw_track_env_ready` beside the unchanged `aw_cellpose_env_ready`, and the weights and self-test steps. Each claim was checked against `requirements-remote*.txt`, `services/remote_bootstrap.py`, `services/remote_conda.py` and `pipeline/tracking.py`; the old claim that `requirements-remote.txt` pins trackastra and btrack is false (`grep` finds neither in any requirements file). Test: `tests/test_doc_version_sync.py` (no version literal outside the third-party pin allowlist, no "introduced in" marker) |
| B1 | Read a field's label stack from `<WELL>_out.zip` and its raw nuclear frames from `in/<WELL>.zip`, for both segmenters | done | `tests/test_track_step.py`: `test_two_fields_interleaved_read_in_timepoint_order`, `test_the_raw_frame_is_found_by_the_label_s_own_name`, `test_a_missing_raw_frame_skips_the_field_and_names_the_file`, `test_frames_of_two_shapes_skip_the_field`, `test_a_frame_that_is_not_two_dimensional_skips_the_field`, `test_a_stack_over_the_limit_is_refused_with_both_sizes`, `test_the_limit_is_the_smaller_of_the_setting_and_half_the_memory`, `test_the_moved_helpers_answer_as_before`, `test_the_well_s_timepoints_are_the_union_of_raw_and_labels`. Break it seen: sorting timepoints as strings failed the first with `('T10', 'T2') == ('T2', 'T10')`; finding the raw frame by field and timepoint among every input image failed it with `[5000, 5100] == [1100, 1200]` (the second channel's frame); treating every input member as nuclear failed the union test (`T10` appeared). Review fixes, each with its mutation seen: a member whose name has no token in a well, field or timepoint slot the schema declares (`notes_DAPI_thing.tif`) is not an image of the plate and adds no timepoint, field or gap (`test_a_messy_archive_contributes_only_the_plate_s_own_images`); two spellings of one timepoint (`T05` beside `T5`, which `util.timepoint.parse_hours` reads as one index and `sort_key` keeps as two tokens) raise `TrackFormatError` naming a member of each rather than becoming two timepoints (`test_two_spellings_of_one_timepoint_are_refused_naming_both_members`); the first of two members with one base name wins (`test_the_first_of_two_members_with_one_base_name_wins`); a label value that does not fit int32 raises naming the member (`test_labels_that_do_not_fit_int32_are_refused_naming_the_member`); the memory estimate uses the widest raw frame (`test_the_memory_a_field_needs_uses_the_widest_raw_frame`). B6 entry for `pipeline/tracking.py` is in; review round: `field_memory_bytes` is `n * rows * cols * (2 * (4 + itemsize) + 4 + 4)`, adding what `Trackastra.track` allocates beyond the arrays it is given (a `zeros_like` of the labels and a `float32` copy of the images; `test_the_memory_a_field_needs_counts_both_stacks_and_what_track_adds`, and the limit and widest-frame tests at the new figures). Break it seen: the old `2 * n * px * (4 + itemsize)` failed all three |
| B2 | Whole-field drift correction estimated from the binary masks against frames 1 to 32 earlier, solved together by reweighted least squares: drift in pixels to 3 decimals, stacks shifted by whole pixels only, labels never interpolated, shift recorded | done | `tests/test_track_step.py`: `test_a_drift_of_a_fifth_of_a_pixel_a_frame_is_followed_for_forty_frames`, `test_a_drift_of_six_tenths_of_a_pixel_a_frame_is_followed`, `test_a_diagonal_drift_is_followed_on_both_axes`, `test_a_twenty_pixel_jump_does_not_disturb_the_frames_around_it`, `test_a_few_frames_of_mostly_other_cells_are_reported_and_do_not_drag_the_frames_around_them`, `test_a_replaced_frame_is_reported_and_carries_the_previous_drift`, `test_a_drift_of_a_few_hundredths_of_a_pixel_a_frame_is_followed_by_the_long_lags`, `test_the_banded_solve_matches_the_dense_least_squares_on_noisy_outlier_ridden_measurements`, `test_the_banded_solve_matches_the_dense_one_on_the_measurements_of_a_real_stack`, `test_two_thousand_frames_are_solved_in_a_bounded_time`, `test_a_measurement_a_few_pixels_off_is_down_weighted_from_one_pixel_on`, `test_the_stacks_are_shifted_by_the_drift_rounded_not_truncated`, `test_the_transforms_held_in_the_window_are_single_precision`, `test_an_empty_frame_in_the_middle_is_reported_and_the_lags_span_it`, `test_a_field_that_starts_empty_has_its_first_cell_frame_as_the_origin`, `test_the_documented_sign_and_independent_jitter_are_recovered_within_a_pixel`, `test_one_cell_frame_is_the_origin_and_two_are_measured_by_one_lag`, `test_the_drift_is_stored_to_three_decimals_and_not_as_whole_pixels`, `test_no_more_than_thirty_three_frames_transforms_are_held_at_once`, `test_the_image_is_never_read`, `test_a_shift_keeps_every_label_value`, `test_a_cell_pushed_off_the_frame_is_counted`, `test_correct_stacks_refuses_a_drift_of_the_wrong_length`; `tests/test_track_tables.py`: `test_a_drift_that_is_not_a_whole_number_of_pixels_is_added_as_it_is`, `test_a_drift_that_is_not_finite_is_refused_naming_its_field_and_timepoint`. Benchmark that chose it: worst error on static cells, 512², 200 frames: 123 px for the previous-frame estimator, 1.6 px for this one. Worst error on the test fixtures (320², 40 discs): 0.124 px (0.2 px/frame), 0.118 (0.6), 0.171 (diagonal), 0.098 (jump), 0.126 (empty frame), 0.127 (empty start), 0.662 px over ten independent-jitter seeds. Break it seen: the previous-frame rounded estimator failed the 0.2 px fixture with 7.8 px, 0.6 with 13.6, the diagonal with 10.9, the jump with 5.8 and the mostly-other-cells test with 166.9 (AssertionError each); lag 1 only failed the same five (1.6, 1.3, 2.14, 1.75 and 0.9 px); integer-rounded drift failed the 0.2 px fixture with 0.6 px; the sign flipped failed nine tests (15.6 px on the first); no reweighting failed only the mostly-other-cells test (22.8 px; the jump fixture alone did not need it); transforms kept for every frame failed the memory test with `60 == 33`. Review round: banded normal-equation solve (0.04 s for 2,000 frames, matching a dense `lstsq` oracle to 1e-9), unrelated frames listed by correlation error (the residual test the review proposed cannot see a replaced frame: measured, its measurements agree with one another), the half-field wrap stated as a limit, strict drift entries in `track_tables`, `complex64` transforms, and tests for upsampling, truncation, the 5 px threshold and short lags. Deviation from the earlier text: a field starting with empty frames has its first cell frame as the origin, and the empty frames before it are listed. |
| B3 | Link, and map graph nodes back to `nucleus_id` | done | `MODES`, `DEVICES`, `graph_to_edges` and `link_stack` in `pipeline/tracking.py` (the model cache is `_LOADED_MODELS`, keyed `(model, device)`; `from_pretrained` is now in exactly `fetch_weights` and `link_stack`, which `test_only_fetch_weights_may_download` allows). `tests/test_track_step.py`: `test_a_graph_is_read_by_time_and_label_never_by_node_order` (`importorskip("networkx")`, and the same through a stand-in graph), `test_an_edge_s_weight_is_its_own_and_a_missing_one_is_nan_never_the_node_s` (every node weight 1, as the real library has it), `test_a_graph_with_no_edges_is_an_empty_edge_table`, `test_an_edge_that_does_not_run_forward_in_time_is_refused`, `test_link_stack_passes_the_root_as_download_dir`, `test_link_stack_resolves_auto_to_the_device_torch_reports`, `test_link_stack_asks_for_weights_before_importing_trackastra` (A4's, landing here; the stand-in modules raise on any attribute access), `test_a_package_that_cannot_be_imported_is_tracking_unavailable[torch/trackastra]`, `test_an_unknown_mode_is_refused_before_anything_is_imported` (mode and device, with every package set to `None` in `sys.modules`), and `test_link_stack_links_synthetic_discs_with_the_real_trackastra`, which skips here (no Trackastra, Torch or weights) and was never run, using its own two-frame discs because A5's frames do not exist yet. Break it seen: reading `id_prev` / `id_next` from the node ids failed the node-order test; `download_dir` the model's folder and an uncached model each failed `test_link_stack_passes_the_root_as_download_dir`; a node-weight fallback (put back in review) failed the weight test (`1.0` for `nan`); `auto` always `cpu` failed the auto test; asking for the weights after the imports failed `test_link_stack_asks_for_weights_before_importing_trackastra`. Assumptions still **to confirm in A1**: that a node's `time` is the frame index in the stack passed, and the image dtype it accepts (the weight is the edge's: read from the 0.5.3 source); review round: `ilp` imports `motile` inside the same unavailable guard (`test_ilp_without_motile_is_tracking_unavailable_and_greedy_does_not_need_it`), `cuda` without a GPU raises (`test_cuda_is_refused_on_a_host_without_a_gpu`), the weights test uses a `sys.meta_path` finder that records any import of torch, trackastra or motile before `weights_path` has answered, and the real-library test is parametrised over `greedy` and `ilp` and skips on a malformed folder; A4's two `link_stack` tests (`test_link_stack_passes_the_root_as_download_dir`, `test_link_stack_asks_for_weights_before_importing_trackastra`) landed with this row. Break it seen: `ilp` with no motile guard (DID NOT RAISE), no cuda check (DID NOT RAISE), `import torch` before `weights_path` (the finder's list was `['torch']`) |
| B4 | Split tracks at a missing timepoint and mark the gap | done | `tests/test_track_step.py`: `test_runs_are_cut_at_every_missing_timepoint`, `test_a_timepoint_that_failed_in_every_field_is_still_a_gap`, `test_a_timepoint_the_well_does_not_list_is_named`; `well_timepoints`' own test landed with B1. `test_no_link_crosses_a_gap` lands with B8 (§4). Break it seen: one run from `split_at_gaps` failed the runs test (`['T1', 'T2', 'T3', 'T5', 'T6'] != ['T1', 'T2', 'T3']`); a union over label frames only failed the failed-everywhere test (`['T4'] == ['T4', 'T5']`); B8 landed `test_no_link_crosses_a_gap` (through `track_field`; with one run from `split_at_gaps` the linker is called once with five frames and `[5] == [3, 2]` fails) |
| B5 | Dense fields: overlapping spatial tiles above 400 cells per frame per tile, stitched by the earlier cell's owner tile, two-parent conflicts resolved by weight and counted; grid and overlap recorded | done | `TilePlan`, `cell_centroids`, `overlap_px`, `plan_tiles`, `tile_labels`, `stitch` and `EDGE_COLUMNS` in `pipeline/tracking.py` (which now imports pandas at module scope, as `pipeline/track_tables.py` already does; no new file, so B6 has no new entry). `tests/test_track_step.py`: `test_tile_cores_partition_the_field`, `test_a_window_is_the_core_widened_and_clipped_to_the_image`, `test_a_field_under_the_threshold_is_not_tiled`, `test_the_grid_grows_in_the_documented_order_until_every_window_fits[<six limits>]`, `test_the_grids_the_limits_pick_are_every_one_of_the_sequence`, `test_the_longer_side_of_the_image_gets_the_larger_count`, `test_counts_use_the_window_not_the_core`, `test_a_field_too_dense_to_tile_is_skipped_with_the_numbers`, `test_a_core_too_narrow_on_either_side_stops_the_search`, `test_the_overlap_is_three_diameters_or_64`, `test_cell_centroids_counts_each_frame_with_its_own_pixels`, `test_a_tile_s_labels_drop_cells_centred_outside_its_window`, `test_a_cell_walking_across_a_boundary_is_one_chain`, `test_a_link_from_a_tile_that_does_not_own_the_earlier_cell_is_dropped`, `test_two_parents_keep_the_heavier_link_and_are_counted[<four weight cases>]`, `test_equal_weights_go_to_the_later_cell_s_owner`, `test_with_no_other_reason_the_lowest_tile_wins`, `test_a_division_is_not_a_conflict`, `test_an_edge_naming_a_cell_with_no_centroid_is_refused_with_the_cell`. The chain test's clause that the cell has one `track_id` through B7 and C7 lands with B7 (§4's table). Recording the grid and the overlap in the field's record lands with B8 (`track_field`), which calls `plan_tiles`. Review round: `stitch` refuses a tile list whose length is not the plan's tile count (`test_stitch_refuses_a_tile_list_that_does_not_match_the_plan`), a link one tile lists twice is one link (`test_a_link_one_tile_lists_twice_is_one_link_and_no_conflict`), `plan_tiles`' default is `tt.TILE_MAX_CELLS` (`test_the_default_threshold_is_the_tracking_constant`), a core of exactly twice the overlap is accepted (`test_a_core_of_exactly_twice_the_overlap_is_accepted`), a cell on a window's upper edge is outside it (`test_a_cell_on_a_window_s_upper_edge_is_not_in_it[False/True]`), and the window predicate is one helper, `_in_window`, shared by the count and `tile_labels`. Break-it edits watched failing: keeping edges from every tile (`test_a_cell_walking_across_a_boundary_is_one_chain` and the dropped-link test), conflicts by tile order (`test_two_parents_keep_the_heavier_link_and_are_counted[0.2-0.8-2]`, `[nan-0.1-2]` and the equal-weights test), counting by core (`test_counts_use_the_window_not_the_core` and the too-dense message test); also a NaN weight ranked highest, the later-owner key dropped, the overlap taken from the mean, a shared edge given to the earlier tile, a window without its overlap, a grid order that skips `(2, 3)`, a tile that keeps every cell, the longer side ignored, no conflict count, and a row-only narrowness check (that one fails with `DID NOT RAISE FieldSkipped`); `test_a_cell_walking_across_a_tile_boundary_has_one_track_id` landed with B7 (§4's table) and is the clause deferred above; B8 landed the recording of the grid and the overlap in the field's entry (`test_a_dense_field_is_tiled_and_the_grid_is_recorded`: `{'rows': 1, 'cols': 2, 'overlap_px': 64}`, two windows of 214 columns; without it `tiling` is `None`) |
| B6 | Remote manifest and `test_pipeline_is_self_sufficient` cover the new pipeline modules | done | second of five in: `pipeline/track_tables.py` (with C7) and `pipeline/tracking.py` (with B1), in `services/remote_manifest.py`, `tests/test_remote_runner.py::test_required_files_list_is_what_we_promised` (which lists the manifest literally) and `tests/test_remote_manifest.py::test_the_tracking_modules_are_sent`; removing the entry failed `test_manifest_includes_all_pipeline_and_util_files` and `test_the_tracking_modules_are_sent`. `pipeline/tracking_launch.py` (D1) is in, in the same two files. `pipeline/file_lock.py` (D3) is in, in `services/remote_manifest.py`, `tests/test_remote_runner.py::test_required_files_list_is_what_we_promised` and `tests/test_remote_manifest.py::test_the_tracking_modules_are_sent`, which now names `pipeline/tracking_launch.py` and `pipeline/file_lock.py` as well (D1 had added the launcher to the manifest but not to that assertion); removing `pipeline/file_lock.py` from the manifest failed `test_manifest_includes_all_pipeline_and_util_files`, `test_the_tracking_modules_are_sent` and `test_required_files_list_is_what_we_promised`. `requirements-remote-tracking.txt` (A2) is in. All five are in |
| B7 | Cells Trackastra leaves out of its graph get their rows from the masks, as tracks of length one | done | `edges_to_links` in `pipeline/tracking.py` (returns the key columns and the two link columns, `string` / `string` / `Int64` / `string` / `Int64`, one row per cell of `cell_ids` in frame then id order; the caller adds the corrected positions before C7). `tests/test_track_step.py`: `test_every_cell_gets_a_row` (the graph leaves cell 3 out; its two rows have both link columns missing and, through `derive_track_columns`, a `track_id` each, `track_n_cells` 1, shared with no linked cell), `test_a_division_gives_two_rows_one_predecessor`, `test_an_edge_to_a_cell_that_is_not_in_the_masks_is_refused` (later and earlier cell, naming `('A', 'T2', 7)`), `test_a_cell_that_is_the_later_cell_of_two_edges_is_refused`, `test_no_edges_still_gives_every_cell_a_row`, and, landing here from B5 (§4's table), `test_a_cell_walking_across_a_tile_boundary_has_one_track_id` (B5's walking cell and a second cell that stays in tile 0, through `stitch`, `edges_to_links` and `derive_track_columns`, which is what §4 calls C7's `assign_tracks`: no function of that name exists; track ids `{(T1..T3, cell 1): 1, (T1..T3, cell 2): 2}`). Break it seen: rows from the edges only failed `test_every_cell_gets_a_row` (first row `('A', 'T2', 1, 'T1', 1)` against `('A', 'T1', 1, None, None)`); the earlier cell's frame used as the token failed the same test (`'T2'` for `'T1'`); dropping the later-cell-of-two check failed with DID NOT RAISE; keeping only the links from frame 0 failed the walking-cell test (`(3, 1): 3` against `1`); review round: `edges_to_links` takes each frame's ids through `np.unique` and refuses one that is not positive (`test_unsorted_cell_ids_are_read_as_the_sorted_set_they_are`, `test_a_cell_id_that_is_not_positive_is_refused[0/-4]`); break it seen: no `np.unique` failed the first (wrong row order), no positivity check failed the second with DID NOT RAISE |
| B8 | `python -m pipeline.tracking`: the command line for one well, its exit codes and its progress lines | done | `track_field`, `track_well`, `linked`, `NoProgress`, `PROGRESS_FIELD` / `PROGRESS_DONE`, the full `build_parser` and `main` in `pipeline/tracking.py`; `tests/_track_well_fixture.py` (a two-field well, a nearest-centroid stand-in linker that names its field by the first disc's row, and the stubs for `weights_hash` / `linker_versions`). `tests/test_track_step.py`: `test_the_three_files_are_written_and_read_back`, `test_the_record_holds_what_the_step_was_asked_and_what_it_found`, `test_the_printed_lines_are_the_two_formats`, `test_what_the_linker_prints_does_not_reach_standard_output`, `test_standard_output_is_restored_when_the_linker_raises`, `test_link_stack_gives_trackastra_a_progress_bar_that_draws_nothing`, `test_a_second_run_with_nothing_changed_links_nothing`, `test_changing_one_field_s_labels_relinks_that_field_only`, `test_changing_the_mode_relinks_everything`, `test_carried_and_new_fields_are_numbered_as_one_well`, `test_a_field_that_raises_is_failed_and_the_well_goes_on`, `test_missing_weights_write_a_skipped_record_and_exit_3`, `test_a_linker_that_is_unavailable_ends_the_well_with_every_field_skipped`, `test_tile_max_cells_reaches_the_key_and_the_record`, `test_a_field_with_an_id_over_the_base_is_failed_with_the_sentence`, `test_every_field_skipped_for_memory_exits_3`, `test_a_skipped_field_beside_a_tracked_one_still_exits_0`, `test_an_unreadable_old_record_is_replaced`, `test_a_record_whose_links_file_is_gone_is_tracked_whole`, `test_the_edits_file_is_never_touched`, `test_the_exchange_callable_is_given_its_path_the_links_and_the_record`, `test_an_archive_that_cannot_be_opened_exits_1_before_anything_is_written`, `test_a_missing_required_flag_is_argparse_s_error`, `test_a_tile_limit_below_one_is_argparse_s_error`, `test_the_flags_have_the_documented_defaults_and_choices`, `test_no_link_crosses_a_gap` (B4's, through `track_field`), `test_a_dense_field_is_tiled_and_the_grid_is_recorded` (B5's recording of grid and overlap), `test_a_field_with_no_cell_is_skipped_not_tracked_empty`, `test_drift_is_removed_before_linking_and_added_back_to_the_recorded_position`, `test_the_self_test_command_exits_1_and_leaves_no_marker` (A5's), `test_the_self_test_command_removes_the_marker_before_linking`, `test_the_self_test_command_exits_1_when_a_mode_pairs_wrongly`, `test_fetch_weights_command_prints_an_unavailable_host_and_exits_1` (A4's), and `test_the_self_test_flag_runs_the_self_test_and_no_longer_says_it_is_not_built` (the flip of `test_the_self_test_flag_fails_loudly_until_it_is_built`, renamed because its old name would now lie); `tests/test_reuse_is_keyed_completely.py`: `test_a_timepoint_another_field_added_makes_the_stored_gaps_stale` and `test_a_record_of_another_format_is_never_current` (the two checks `track_well` makes beside the primitive's seven keys, driven through `track_well`), and the `DECISION_SITES` entry for `pipeline/tracking.py::track_well` (C2's, committed here). Review round: the fields are the ones `list_well_frames` names (`sorted(frames.labels)`), so a stray `overview_labels.tif` is no field (`test_stray_members_of_the_output_archive_are_no_field`; the fixture's output archive now carries it, an AppleDouble twin, a directory entry and a `.DS_Store`); `install_stubs` pins `stack_limit_bytes` so no test reads the host's memory; the memory refusal names each figure in MB below 1 GB and in GB with one decimal from 1 GB up (`_size_text`; `test_a_size_in_a_message_is_megabytes_below_a_gigabyte_and_gigabytes_above`, `test_the_refusal_names_each_figure_in_the_unit_that_does_not_round_it_to_zero`); `tests/test_reuse_is_keyed_completely.py` also drives `--model ctc`, drift correction switched on, other weights and another Trackastra version through `track_well` (`test_another_model_relinks_every_field`, `test_switching_drift_correction_on_relinks_every_field`, `test_other_weights_relink_every_field`, `test_another_trackastra_version_relinks_every_field`), each relinking all three runs; exit codes: `test_every_field_failed_still_exits_0`, `test_an_output_archive_with_no_label_image_writes_an_empty_record_and_exits_0`; gaps and tiling: `test_a_run_of_one_frame_is_never_handed_to_the_linker` (a stand-in that refuses fewer than two frames, as Trackastra 0.5.3 does), `test_a_tiled_field_with_a_gap_offsets_the_second_run_s_edges`, `test_a_tiled_field_counts_the_cells_two_tiles_gave_two_parents`; drift: `test_a_cell_the_drift_pushes_out_of_the_frame_keeps_its_row_and_the_plan_follows_the_corrected_cells`; `test_carried_rows_are_declined_when_the_stored_links_disagree_with_the_entry`. Break it seen: the digests' fields joined to the listed ones (`['', '1', '2'] == ['1', '2']`); sizes always GB (`'0.0 GB' == '12 MB'`) and always MB; the model constant, the drift flag, the weights hash or the version read from the old record (each reuse test: no linker call); `!= "tracked"` for exit 3 and dropping `statuses and` (`3 == 0` each); a run of one frame linked (`Need at least 2 frames`); the tiled run's edges not offset by the run's first frame; conflicts not counted (`0 == 1`); cell ids from the corrected stack (the shifted-out cell has no row); the tile plan from raw centroids (`{'rows': 1, 'cols': 2, ...} is None`); the carried-row count unchecked; run centroids not re-based to the run (a `TypeError` in the test, not an `AssertionError`). D6's test 3 (running the step twice, then after one `_labels` member changes) is `test_a_second_run_with_nothing_changed_links_nothing` and `test_changing_one_field_s_labels_relinks_that_field_only`, which D6's row may cite. Break it seen, each failing with an `AssertionError`: always re-link (the nothing-changed test, `6 == 3` linker calls); deriving per field and concatenating (the numbered-as-one-well test: field 2's ids `[1..6]` for `[5..10]`); `TrackingUnavailable` caught per field (the unavailable-linker test, exit 0 for 3); the constant `TILE_MAX_CELLS` passed to `field_is_current` (the tile-max-cells test, the third run links three fields); dropping `check_ids_fit` (field 1 `tracked` for `failed`); no stdout redirect (the progress-lines-only test, `'already downloaded, skipping.'` at index 1); restore outside a `finally`; the marker not removed before linking (`[False, False] == [True, True]`); one run from `split_at_gaps` (`[5] == [3, 2]`); no gaps check and no format check in `track_well` (each of the two reuse tests, no linker call); no `progbar_class`; exit 0 for an all-skipped record; no recorded tiling; `max_cells` not passed on; edge frames not offset by the run's first frame; drift not added to the recorded positions (`[10, 13, 16, 19, 22, 25]`); no field progress line; the weights hash kept in the all-skipped record; the carried entry's `n_cells` altered (the record bytes differ). Choices recorded: `main([])` with no argument at all still prints the usage and returns 2 (A4's test stands), while any other missing required flag is argparse's own `SystemExit(2)` through `parser.error`; stdout is moved at the Python level only (`sys.stdout` and root-logger handlers on it), so native solver output written straight to file descriptor 1 (motile / ilpy / SCIP) is **not** redirected, and A1 must check on a real host that `--mode ilp` leaves stdout as the progress lines alone; the redirect sits in `linked`, the one caller of `link_stack` for both `track_field` and `self_test`, so the tracked well and the self-test both keep stdout clean; a field with no cell in any frame is `skipped` ("has no cell in any of its frames") because a `tracked` field must have rows, so a well whose every field is empty exits 3 (`test_a_well_whose_every_field_is_empty_exits_3`); this is a choice the user may change; a tile whose window holds no cell in a run is not linked; stitching is per run, and the conflict count is summed over runs; the record's `trackastra_version` is read before the weights so an all-skipped record still names it; reuse also needs the old links file to read and to hold exactly the entry's `n_cells` rows for the field, else the field is linked again; the two extra checks beside `field_is_current` are tested through `track_well` and are not keys of its roster, which `test_the_tracking_roster_names_every_key_the_decision_takes` holds to its seven |
| C7 | `derive_track_columns`: every derived column, `step_px` included, from the stored link and corrected position | done | `tests/test_track_tables.py`: `test_named_cells_get_their_exact_track_ids`, `test_changing_one_link_changes_the_ids_on_both_sides`, `test_step_px_is_the_distance_to_the_predecessor`, `test_the_result_does_not_depend_on_row_order`, `test_spans_movie_uses_the_record_s_timepoints_when_given`, `test_four_hundred_thousand_cells_derive_in_bounded_time`, and one test per `TrackFormatError` case. Break-it edits watched failing: numbering from 1 per field (`test_named_cells_get_their_exact_track_ids`: `assert 1 == 8`, and the 400,000-cell track count), resolving the predecessor without its timepoint (`assert 3 == 1` on `(10, T2, 1)`), ordering fields numerically (the `"10"`/`"9"` ids swap: `assert 3 == 1`) |
| C1 | `<WELL>_links.csv.gz`: columns of §5.3, atomic write, exact round trip | done | `tests/test_track_tables.py`: `test_a_write_then_a_read_gives_equal_frames` (fields `"001"` and `""`, a link two timepoints back, a NaN `step_px`, position 12.346, `check_dtype=True`), `test_two_writes_are_the_same_bytes`, `test_the_links_file_has_exactly_the_documented_columns_in_order`, `test_nothing_is_published_under_its_final_name_when_a_write_fails`, `test_a_table_that_does_not_match_the_documented_columns_is_refused_before_anything_is_written`, `test_unreadable_tables_are_format_errors`, `test_a_later_version_s_extra_column_is_kept_as_text`. Break-it edits watched failing: reading with pandas' default missing-value handling (`test_a_write_then_a_read_gives_equal_frames`: the `fov` NA mask differs), putting the file name in the gzip header (`test_two_writes_are_the_same_bytes`: `b'A' != b'B'` at index 10) |
| C9 | `corrected_row_px` / `corrected_col_px`: the raw centroid plus the field's cumulative drift | done | `tests/test_track_tables.py`: `test_corrected_is_raw_plus_cumulative_drift`, `test_drift_is_cumulative_not_per_frame`, `test_a_cell_with_no_centroid_is_named`, `test_a_cell_with_no_drift_entry_is_named`, `test_positions_are_rounded_and_follow_the_link_table_s_row_order`. Break-it edits watched failing: subtracting the drift (`[10.0, 7.0, 4.0] == [10.0, 13.0, 16.0]`), ignoring it (`[10.0, 10.0, 10.0] == [10.0, 13.0, 16.0]`) |
| C8 | `<WELL>_tracks.csv.gz`, the per-track table, from the same module | done | `track_table` and `TRACK_COLUMNS`, proved by the H1 to H3 tests below (`test_the_hand_built_table_columns_and_dtypes`, `test_a_cells_field_the_record_lacks_is_refused`, `test_an_empty_cells_table_gives_an_empty_per_track_table`); the file itself is written by C1's `write_well_tracks`, which landed in the next commit and is proved by the C1 tests |
| C10 | `<WELL>_record.json`: per-field status, drift, grid, counts, provenance; written last | done | `test_the_record_is_written_after_the_exchange`, `test_a_failed_record_write_leaves_no_record_even_over_an_old_one`, `test_a_well_with_no_tracked_field_has_a_record_and_no_tables`, `test_a_newer_record_is_refused_by_name`, `test_an_unreadable_record_is_a_format_error`, `test_every_column_is_described_and_nothing_else_is`, `test_build_record_names_a_missing_key`, `test_the_record_has_exactly_the_documented_keys`, `test_an_untracked_field_has_every_key_and_the_stated_values`. Break-it edits watched failing: writing the record before the exchange (`test_the_record_is_written_after_the_exchange`), not removing the old record at step 1 (`test_a_failed_record_write_leaves_no_record_even_over_an_old_one`: `assert not True`) |
| C2 | The key: a per-field digest of `timepoint:CRC-32:size` from the zip directory, no member name, plus the provenance; registered as a reuse decision | done | The primitive and its contract only: `field_is_current` is in `REUSE_PRIMITIVES` and `REUSE_CONTRACTS["track_tables.field_is_current"]` has its seven keys with reasons; its `DECISION_SITES` entry (`pipeline/tracking.py::track_well`) landed with B8, as §4 says, and `test_every_reuse_decision_is_registered` passes with it. `tests/test_track_tables.py`: `test_frames_are_listed_per_field_in_timepoint_order`, `test_the_suffix_is_removed_before_the_name_is_parsed`, `test_a_checksum_is_timepoint_crc_size`, `test_the_digest_is_the_documented_hash`, `test_changing_one_frame_s_bytes_changes_its_field_only`, `test_removing_a_timepoint_changes_the_digest_with_the_rest_untouched`, `test_a_copied_archive_matches`, `test_members_renamed_to_another_well_match`, `test_two_label_images_for_one_frame_are_refused`, `test_no_member_is_opened`; `tests/test_reuse_is_keyed_completely.py`: `test_changing_one_tracking_key_alone_declines_the_reuse[<each of the seven>]`, `test_a_matching_tracking_key_reuses`, `test_a_failed_or_skipped_field_is_never_current`, `test_the_tracking_roster_names_every_key_the_decision_takes`. Break-it edits watched failing: hashing the member name (`test_members_renamed_to_another_well_match` and `test_the_digest_is_the_documented_hash`), hashing timepoints only (`test_changing_one_frame_s_bytes_changes_its_field_only`), dropping `weights_hash` from the comparison (`test_changing_one_tracking_key_alone_declines_the_reuse[weights_hash]`: `field_is_current still reused a field's tracks with 'weights_hash' changed alone`) |
| C11 | `tracking` block in `pipeline_info.json` | done | `pipeline/tracking_launch.py` (`TRACKING_BLOCK`, `TRACKING_BLOCK_FORMAT_VERSION`, `tracking_block`, `tracking_block_from_options`, `read_tracking_block`, `carry_tracking_block`, `carry_tracking_block_into`, and `set_tracking_block`, the one call `write_pipeline_info` makes: it sets the block when given one and carries the earlier one otherwise), `process_microscopy.py` (`write_pipeline_info`'s `tracking` keyword, `main` passing `tracking_block_from_options(tracking)`; a net zero lines, the `cli_args` import was folded to pay for it), `services/remote_fetch.py::FetchedOutputVerifier.verify` (reads the prior block on the line that reads the user blocks, carries it after the restore), `datasets/merge_plates/merge_plates_compute.py::_UNMERGEABLE_BLOCKS`, `review/domain/viewer_state.py::read_pipeline_info`. `tests/test_track_pipeline_info.py` (fast lane): `test_a_tracking_run_writes_the_block`, `test_a_run_without_tracking_writes_none`, `test_the_block_is_kept_while_a_record_exists`, `test_the_block_is_dropped_when_no_record_exists`, `test_a_tracking_run_replaces_an_older_block`, `test_review_reads_the_block`, and `test_main_writes_the_block_before_any_well_is_processed` (through `main`: the block is on disk when the first well starts); `tests/test_track_tracking_block_fetch.py` (joins `REMOTE_FILES`): `test_a_later_remote_run_without_tracking_keeps_the_block`, `test_it_is_dropped_when_no_record_is_here`, `test_a_remote_run_that_tracked_brings_its_own_block`. `tests/test_sidecar_blocks_are_merge_rostered.py` passes with the new entry. Break it edits watched failing with an `AssertionError`: the record check dropped from `carry_tracking_block` (`'tracking' not in {...}`, the dropped test), the block set unconditionally (the none test, the kept test and the dropped test), the fetch's `carry_tracking_block_into` call skipped (`KeyError: 'tracking'`, the keep test), the roster entry removed (the merge guard names `tracking`), the viewer's entry replaced by `None` (`None == {...}`). The row's *Review* line holds: `process_microscopy.py` does not name `track_tables` (`test_nothing_here_imports_the_table_module_into_the_pipeline_entry_point`). `services/remote_fetch.py` was one line over its budget after the change, so the log message is one line. ARCHITECTURE.md and the README are rows G1 and G2. **Review round:** the merge roster no longer lists `tracking` as dropped: `datasets/merge_plates/apply.py::_carry_plate_tracks` keeps the first plate's block that has one, so the false warning "tracking settings are not carried over" is gone and `tracking_merge_note` says what the merge did, in `tests/test_track_merge_note.py` (no block plus a block, two equal blocks, two different blocks, each sentence exactly, and the reviewer's `_dropped_blocks_warning` repro; `tests/test_sidecar_blocks_are_merge_rostered.py` holds `tracking` as mergeable with its reason). Break it edits watched failing with an `AssertionError`: `tracking` back on the unmergeable roster (the old `Note: ds2's tracking settings are not carried over ...` text appears), the differing-settings test always true (`'The plates were tracked with different settings...' == 'Both plates were tracked with the same settings...'`). The fetch carry moved out of `services/remote_fetch.py` (which was at its 2028-line budget) into `services/remote_fetch_sidecar.py` (`read_prior_blocks`, `restore_prior_blocks`, which also restore the user-edited blocks, so the fetch holds one read and one restore for both), a name that does not clash with D5's `remote_fetch_tracks.py`; `process_microscopy.py` holds its 3005-line budget with the folded lines un-folded by moving the schema index entries into `pipeline/pipeline_info_schema.py` (`schema_index_block`, in the remote manifest). |
| C3 | Review joins the tracks through a cache projector that only merges; `load_well_tracks` does the work once per well and memoises it | done | `review/data/track_store.py` (`load_well_tracks`, `WellTracks`, `well_kind`, `problems`, `take_unreported`, `invalidate`, `clear_memo`, `MEMO_MAX_ROWS`) and `review/data/track_join.py` (`load_for`, `apply_tracks_to_cache`, `summary`, `TRACK_COLUMNS`), registered by `review/features/registry.py::_register_cache_projectors(registry)` only when `registry.get("Tracking")` is not `None`. Proved by `tests/test_tracking_join.py` (41 tests): `test_a_named_cell_has_the_track_the_fixture_gives_it` (track 6, parent 2, generation 1, step 4.0 in field `001`; track 15, parent 11 in field `002`; lazy `get_rows` path and a second open on the parquet cache), `test_the_columns_and_dtypes_every_page_relies_on`, `test_a_cell_the_links_lack_changes_neither_length_nor_order` (non-default index), `test_a_narrow_read_carries_the_track_columns`, `test_a_well_is_read_once_until_a_file_changes`, `test_a_changed_archive_rebuilds_the_entry`, `test_the_memo_is_bounded_by_rows_and_keeps_the_newest`, `test_a_recently_used_entry_outlives_an_older_one`, `test_clear_memo_keeps_only_the_named_folder`, `test_the_field_tokens_the_store_holds_are_the_raw_ones`, `test_files_named_a1_join_a01_and_the_neighbour_a10_gets_nothing`, `test_a_dataset_without_a_schema_uses_the_one_the_record_was_made_with`, `test_the_projector_is_registered_only_when_the_registry_has_tracking`; and J13's `test_the_store_reads_the_wells_as_tracked_stale_untracked_and_failed` in `tests/test_tracking_fixture.py`. Assertion (12), which calls `tr_on_dataset_loaded`, is `tests/test_tracking_page.py::test_a_second_dataset_frees_the_first_one_s_tracks_but_keeps_its_own` (written with row J1: with `clear_memo()` given no folder to keep the second dataset's entry is gone, with the call removed the first one's stays; both watched failing); the memo half alone is held by `test_clear_memo_keeps_only_the_named_folder`. Break-it edits watched failing: the field left out of the join key (`assert (6, 2, 2, 1) == (15, 11, 11, 1)`; with the uniqueness guard left in, the whole well comes back empty and `assert ['A01'] == []` fails first); `reset_index` on the projected frame, which is what `merge` does (`frame.index.equals(before_index)` is `False`); the digest comparison removed (`{'001': 'tracked', ...} == {'001': 'stale', ...}`); the memo never hitting (`two is one` fails); `entry.reported` never set (the toast is sent twice); the edits file left out of the signature (`three is not one` fails); the registration made unconditional (`'apply_tracks_to_cache' not in [...]`). Added after review (second commit): the projector no longer notifies (a worker thread may run it); `track_join.report_unreported(ctx)` does, on the window thread, once per memo entry (`test_a_projector_run_on_a_worker_says_nothing_and_leaves_the_sentence_for_the_window`); wiring it is J1's. The memo key is the resolved folder (`test_a_relative_path_and_the_absolute_one_share_an_entry`); a hit stats the files and lists no folder (`test_a_warm_call_lists_no_folder_and_a_cold_one_does`); the record and the edits file are in the signature by content as well as size and time, and **the links file and the archive by size and modification time only**, so a same-size rewrite of either within one clock tick is not seen (`test_a_same_size_same_time_rewrite_of_the_record_is_seen`, `..._of_the_edits_file_is_seen`, `test_a_touched_links_file_is_read_again`, `test_another_schema_is_another_entry_with_other_digests`). Mutations that survived the first commit are killed by `test_a_field_with_no_label_image_in_the_archive_is_stale_not_tracked`, `test_a_cell_with_no_nucleus_id_is_joined_to_nothing`, `test_load_for_passes_the_datasets_own_schema`, `test_colliding_link_keys_are_refused_by_the_join_itself`. The exact-spelling preference in `_listing` was dead code (for a canonical label its own spelling sorts first) and is removed; `test_with_two_spellings_of_a_well_on_disk_its_own_is_the_one_read` pins the outcome. Deviations: see C4 |
| C4 | A stale field is not joined, an unreadable or newer file is named, and a well whose archive is absent is joined as unverified | done | Proved with C3 (they land in one commit): `test_a_stale_field_is_not_joined_and_is_said_once` (field `002` empty, field `001` keeps its ids, `field_states` `{'001': 'tracked', '002': 'stale'}`, the toast exactly `Tracks: 1 well(s) have fields whose tracks are out of date and are not shown (A01).` once across the load and two projector calls, status line the same), `test_a_stale_earlier_field_leaves_the_later_fields_ids_as_written`, `test_without_the_archive_every_field_is_unverified_and_joined`, `test_a_newer_record_is_unreadable_and_named` (`('unreadable', 'made by a newer All-Well')`, the projector returns `['A01']`), `test_a_missing_links_file_and_a_broken_one_are_unreadable_with_their_reason`, `test_a_not_tracked_record_is_untracked_with_its_reason_and_no_toast`, `test_a_well_with_no_record_is_untracked_with_no_reason`, `test_summary_on_the_worked_examples`, `test_summary_names_five_wells_and_counts_the_rest`, `test_take_unreported_speaks_once_per_entry_and_again_after_a_rebuild`. `tests/test_narrow_rows.py` passes unchanged. **Deviations (the most conservative reading, recorded here):** (1) `_build` derives the columns over every field and drops the stale fields' rows afterwards, not before: dropping first would renumber a later field's tracks from 1 whenever an earlier field is stale, and no file on disk (tracks table, exchange, edits) agrees with that numbering. (2) An archive that exists and cannot be opened is `unreadable` with the error's text, not `unverified`, whose sentence says the archive is not here. (3) `load_well_tracks(schema=None, sep=None)` takes the record's own `parameters["filename_schema"]` / `["filename_sep"]`, and `load_for` passes `None` when `pipeline_info` lacks them, instead of raising `KeyError`. (4) `take_unreported` returns the full `summary` sentence for the one well, `Tracks: ` prefix included. (5) `WellTracks.edit_report` is annotated `object | None` because `review/domain/track_edits.py` (L1) does not exist yet. (6) Two cells whose field token collides once normalised (`001` and `1`) make the well `failed` in the projector's return and give it empty columns with a log warning, rather than letting `get_indexer` raise on a non-unique key. (7) The memo signature also holds the schema and separator passed. (8) Field tokens that are one field once normalised (`001` and `1`) make the well `unreadable` in the store, with a reason naming both (`test_two_field_tokens_that_normalise_alike_make_the_well_unreadable_naming_both`); deviation 6 is now that check, and the join keeps its own refusal as a guard. (9) A per-cell frame with no `fov` column is joined only when the well has one tracked or unverified field; with more, every cell gets empty columns, the well is returned as failed and the reason is logged (`test_a_frame_without_fov_is_not_joined_when_the_well_has_two_fields`, `test_a_frame_without_fov_is_joined_when_the_well_has_one_field`). (10) An image archive that cannot be opened gives `unverified` (the spec's table has no kind for it) with a logged warning "the image archive cannot be opened", so the sentence names the image archive (`test_a_broken_image_archive_leaves_the_tracks_unverified_and_says_so`). (11) A field the archive has no label image for is `stale`, never `tracked`. |
| C5 | Frame interval: from the acquisition record's clock, else the timepoint tokens, else the form; uneven spacing reported | done | `tests/test_tracking_time.py` (11 test functions, 15 cases): `test_the_acquisition_clock_beats_the_labels_and_the_form`, `test_a_record_missing_one_token_falls_to_the_labels`, `test_the_typed_value_is_the_last_resort`, `test_nothing_gives_none`, `test_the_interval_is_the_median_step_and_a_far_step_makes_it_uneven`, `test_a_small_wobble_is_not_uneven`, `test_a_non_increasing_dict_is_not_used`, `test_one_timepoint_gives_none_from_the_dict_sources`, `test_the_steps_follow_the_token_order_not_the_dict_order`, `test_a_typed_value_that_is_not_a_positive_number_is_ignored`, `test_read_acquisition_record_looks_beside_the_output_folder_too`. `tests/test_acquisition_time.py` (the shared helpers; stays in every build; mutation `read_acquisition_record` returning `None` on a found record fails its two found-record tests); the 10% uneven tolerance is pinned at 9% and 11% in `tests/test_tracking_units.py::test_the_uneven_tolerance_is_ten_percent_of_the_median_step` (0.12 and 0.08 both fail it). Break it seen: median replaced by mean failed the `0, 0.5, 1.0, 4.0` test with `1.333 == 0.5` and the wobble test with `0.5067 == 0.5`; `labels` tried before `recorded` failed the first test (1.0 h against 0.5 h). `scripts/test.sh --nanowell-features` passes unchanged (1252 tests). The module is `review/domain/track_time.py`, as the row's Files line says |
| C6 | Subset, Concatenate, Merge plates and Validate & Repair with `out/tracks/` present | done | `tests/test_track_files.py` (43 tests, fast lane, every build), through each tool's own apply or report entry point on J13's dataset. Merge plates: `test_merge_plates_carries_a_renamed_wells_tracks_inside_the_files_and_in_their_names` (`A01` to `C05`: links, tracks and edits byte-equal, no `A01_*`, no exchange archive and the log sentence "The exchange files of 1 renamed well(s) were not carried; export them again from the Tracking page.", record `well` `C05`, `field_is_current` for both fields), `test_merge_plates_carries_the_first_datasets_tracks_unrenamed_and_logs_each_plate` (an unrenamed well keeps its exchange archive byte for byte), the three `tracking`-block tests (first plate with a carried tracked well supplies it, the first plate's when both did, none when nothing was carried), `test_orphan_track_files_are_dropped_with_one_sentence_by_merge_and_by_subset`. Subset: wells only carries (`..._byte_for_byte`), a cut of one timepoint or one field does not and says so for each tracked well, a filter naming every timepoint and field is not a cut (`test_a_subset_naming_every_timepoint_and_field_cuts_nothing_and_carries_the_tracks`; compared with the dataset's own full set, so a subset missing one timepoint or one field is still a cut), the `tracking` block is the source's or absent. Concatenate, every mode traced from `datasets/concatenate/worker.py`: `execute_plan` (analysed plus analysed, analysed plus raw, raw plus raw, which holds no tracks) never carries, names each tracked well once and writes no `tracking` block; the add-in-place mode (`append_in_place`) removes the tracks of each well it changes, names it once with the same sentence, leaves untouched wells' tracks, and removes the `tracking` block with the last record (`test_concatenate_in_place_*`). Validate: `tracks_ok` (including `n` over all the record's fields), `tracks_stale` (also for a field with no label image left), `tracks_unverified` (archive absent, corrupt, or holding two label images for one frame: info, and the report still comes back, also when `field_digests` raises any `TrackError`), `tracks_newer`, `tracks_unreadable`, `tracks_links_missing`, `tracks_not_run`, `tracks_orphan` (with or without a record), `tracks_record_missing` ("<W>: tracks/ holds <files> and no tracking record.", warning), `tracks_none` ("<W>: tracking did not produce tracks for this well (<n> field(s): <a> failed, <b> skipped).", warning, for a record naming no tracked field); `is_clean` equals the untracked baseline. Unit tests: `A1_*` carried to `B02` with `A10` left alone, an unparseable record copied as it is, both spellings on disk (`A01` wins), the label archive found under `A1_out.zip`, a copy staged beside its destination and a failed copy leaving nothing, the AST check that the module imports nothing from `review`. Break-it edits watched failing (assertion unless noted): Subset carrying unconditionally, the field filter ignored, the full-list comparison replaced by a `None` test, the record's `well` not rewritten, the edits file left out, the exchange archive carried under a rename, `with_tracking_block` keeping the block, the in-place removal disabled, `tracks_unverified` catching only `BadZipFile` and `OSError` (not an assertion: the scan raises `TrackFormatError` or the injected `TrackError`, which is the regression), the stale check skipping a field missing from the archive, `n` taken from the tracked fields, the `tracked and` guard on links-missing removed, `_out_zip_of` matching only the canonical spelling, the spelling that wins on disk, the copy written directly to its final name. The existing tests of the four tools pass unchanged |
| D1 | The pipeline tracks each well before sealing it, through `pipeline/tracking_launch.py`, in a subprocess | done | `pipeline/tracking_launch.py` (`track_finished_well`, `track_file_names`, `write_not_tracked_record`), `pipeline/cli_args.py::tracking_options_from_args` and the Tracking argument group, `process_microscopy.py` (`_track` in the shared template, the call before `record_well_settings`), `services/remote_manifest.py` (the launcher joins `_REQUIRED_REMOTE_FILES`), `tests/_pipeline_plate.py` (`run_main`, lifted out of `tests/test_a_part_way_well_is_not_sealed.py`). `tests/test_track_launch.py`: `test_the_step_is_started_with_exactly_the_documented_argument_list` (test 1), `test_drift_on_and_no_interval_add_neither_optional_flag`, `test_the_step_runs_in_the_repository_root_with_it_first_on_pythonpath` (2), `test_through_main_the_record_exists_before_the_well_is_sealed` (3), `test_the_well_s_csv_is_the_same_with_tracking_on_and_off`, `test_without_options_nothing_is_started` (4), `test_without_track_there_are_no_options`, `test_the_options_are_the_documented_dict`, `test_each_refusal_calls_error_with_its_sentence` (5), `test_importing_the_launcher_loads_nothing_heavy` (6), `test_the_file_names_are_the_ones_track_tables_writes` (7), `test_an_unavailable_step_is_skipped_keeps_its_record_and_the_well_is_sealed` (8), `test_a_failed_step_replaces_an_earlier_run_s_record` (9), `test_the_flags_survive_the_form_the_remote_command_and_the_pipeline_s_parser` (the app's call order, `_collect_run_spec` to the parsed flags; the form's own tracking control and `_emit_tracking_flags` are E1, so that test appends the flags by hand). Break it edits watched failing with an `AssertionError`: the call moved after `seal_well_complete` (`the well was sealed before its record existed`), `cwd=` and `PYTHONPATH` dropped (`'failed' == 'tracked'` and the `PYTHONPATH` value), the old tables kept on failure (`the earlier run's tables were kept`), the record never parsed (`'tracked' == 'failed'`), the tail of 25 lines (`25 == 20`), the `records` guard removed (`['C01'] == []`). Also built here because test 9 needs them, and not claimed by D2 or D7: `write_not_tracked_record` (D2's) and the failure path of D7 (the reason, the WARNING, the status), with D7's own stub tests; the interpreter-empty case, the lock and the suspend (D2, D3) are not built, and `"suspended"` is never returned yet. A user-visible choice: a non-finite `--track_interval_min` (`inf`, `nan`) is refused with the zero and the negatives. Review round: `tests/test_remote_runner.py::test_required_files_list_is_what_we_promised` lists the launcher; `tests/test_track_launch.py` joins `REMOTE_FILES` in `tests/_lanes.py` (it drives `RemoteRunner._build_remote_argv`); the `--incremental` refusal says its reason in plain words instead of citing a decision, and this row's sentence matches; the stub prints what the real step prints on exit 3 (`tracked 0 of 1 fields`); the test of the order now also asserts the record exists before `record_well_settings`. **Part of D2 landed here:** with `options["python"]` empty or not a file nothing is spawned, the launcher writes the not-tracked record with status `skipped` and the reason "the tracking environment is not ready on this host (run Bootstrap)", logs D2's two lines, and returns `"skipped"` (`test_without_an_interpreter_nothing_is_spawned_and_the_well_is_marked_skipped`, with `Popen` made to raise); without it a tracked remote run, which sends no `--track_python` until D2, marked every well failed with `Permission denied: ''`. D2 stays `todo`. `write_not_tracked_record` also removes the step's staging files for the well's four names (`__aw_tmp_<name>.*`, whole name in the pattern so A1 never matches A10: `test_a_failure_removes_the_staging_files_of_this_well_and_no_other`). Break it edits watched failing with an `AssertionError`: the interpreter guard off (`'failed' == 'skipped'`), the staging glob off (the folder listing differs), the refusal sentence reworded (the sentence assertion), the call moved between `record_well_settings` and the seal (`the well's settings were recorded before its record existed`); `_OVER_THE_LIMIT` now has `raises=AssertionError`, shown by making that case raise a `ValueError`, which fails the test instead of counting as the expected failure. **Since D3:** a suspend stops the step (row D3). The step still has no time bound, so a step that hangs without a suspend stalls its worker. |
| D2 | `--track_python` resolved by the launch guard; an unready env leaves the well measured and marked skipped | done | `services/remote_transport.py` (`AW_TRACK_PY_ARG`, passed through `_remote_quote` unquoted), `services/remote_conda.py` (`runs_tracking`, `_conda_env_guard(selector, *, track=False)` and `_TRACK_RESOLVE`, which names the Cellpose env by `CELLPOSE_CONDA_ENV`), `services/remote_commands.py` (`track` threaded through `_compose_remote_cmd`, `_compose_driver_cmd`, `_handover_prefix`, `_handover_job_body`, `_handover_driver_body`), `services/remote_runner.py` (`track_requested` set beside `env_selector` in `_build_remote_argv`, which appends the one word `--track_python="$AW_TRACK_PY"` to the host's list only; passed at `_compose_launch` and `_hand_over`), `services/remote_process.py` (passed at the launch and the hand-over). The empty-interpreter skip had landed with D1. `tests/test_track_remote_guard.py` (joins `REMOTE_FILES`, 40 tests): the guard run in bash for the default, `name`, `prefix` and `prefer` selectors with the readiness helper answering 0 (`AW_TRACK_PY` is `<cellpose prefix>/bin/python`) and 1 (empty, the note, exit status 0, and the run goes on), the guard's failure and stderr unchanged for a host with no env, the helper asked about the Cellpose env's prefix, the default guard free of `AW_TRACK_PY`, `runs_tracking`, `--track_python="$AW_TRACK_PY"` in the joined remote command and neither it nor the variable without `--track`, the flag absent from the local list, the argument reaching a program as the found interpreter or as `--track_python=` (also through `bash -lc` of the packed composed command with a stub `conda.sh` and `conda`, and with the real `_build_remote_argv` inside `_start_driver`), an empty `--track_python=` parsing and ending in a skipped record, the note naming the reason, and each of the six compositions and four call sites (driven through `_compose_launch`, `_hand_over`, and the batched `_launch` with and without a reservation) with and without tracking. `tests/test_the_launch_command_survives_the_command_line.py` now uses the real guard (the emulation is gone) and passes `track=` to `_compose_driver_cmd`: the batched launch script is 20,906 to 24,591 bytes, the line is the same 834 characters, and the single-shot launch packs to 6,472 plain and 7,128 with every tracking flag and the guard, against 8,000. Break it edits watched failing with an `AssertionError`: the `_remote_quote` exemption removed (the argument arrives single-quoted); `track=` dropped at each of the four call sites (`export AW_TRACK_PY` missing from the composed text); an `exit 9` in the unready branch (the run stops); the flag sent as a literal interpreter; `runs_tracking` always false. Stubs of the runner in seven existing test files gained `track_requested=False`. |
| D3 | One well tracked at a time, with the GPU cache released first; a stopped or suspended run leaves the well unsealed with whole tracking files or none | done | `pipeline/file_lock.py` (`exclusive_file_lock`, `fcntl` imported inside `__enter__`, `held`, `give_up`, `poll_s`), `pipeline/nanowell_tiles.py` (`_one_copy_at_a_time` deleted, no alias; its two uses take `exclusive_file_lock(Path(folder) / ".allwell_archive_copy.lock")`), `pipeline/tracking_launch.py` (the order: `release_cellpose_gpu_cache`, the lock on `<output>/.aw_tracking.lock` with `give_up=suspend.is_suspended`, the step polled every `POLL_S` = 1 s, `terminate` then after `TERMINATE_GRACE_S` = 10 s `kill`, `remove_well_files` for the four exact names and each name's staging files, and `"suspended"` also for a step that ended with any exit code while a suspend stood), `services/remote_manifest.py` (`pipeline/file_lock.py`), `tests/_pipeline_plate.py::run_main` (a `suspended_when` callable, for a suspend at a moment a group count cannot name). `tests/test_track_launch_lock.py` (fast lane, POSIX only): `test_two_processes_never_run_the_step_at_the_same_time` (test 1, two `spawn`ed processes behind a barrier, the shared file reads start, end, start, end), `test_a_suspend_stops_the_step_and_leaves_none_of_the_well_s_files` (2, through the request-file route, the stub's pid is gone, `tracks/` is empty), `test_a_suspend_through_main_leaves_the_well_unsealed_and_unrecorded` (2, `process_well_zip_task` returned the records, `seal_well_complete` and `record_well_settings` never called, no done line), `test_another_well_s_files_survive_a_suspended_well` (3), `test_the_gpu_cache_is_released_before_the_step_is_started` (4), `test_a_run_suspended_while_waiting_for_its_turn_starts_nothing` and `test_the_lock_reports_whether_it_was_taken` (the lock's own contract); `tests/test_nanowell_tiles.py::test_workers_on_one_node_copy_one_at_a_time` (5) now enters `exclusive_file_lock` on the same lock file and passes (run by name). `tests/test_remote_manifest.py::test_the_tracking_modules_are_sent` names `pipeline/tracking_launch.py` and `pipeline/file_lock.py`, and `tests/test_remote_runner.py::test_required_files_list_is_what_we_promised` lists the lock module. Break it edits watched failing with an `AssertionError`: the lock and its `held` check replaced by a no-op (test 1 `the steps overlapped: ['start', 'start', 'end', 'end']`, and the waiting test, which saw the step started), the suspended branch turned off (`'failed' == 'suspended'` in the direct test, `['C01'] == []` in the through-main test), the removal globbed on the label alone (`test_another_well_s_files_survive_a_suspended_well` and `test_a_failure_removes_the_staging_files_of_this_well_and_no_other`), the staging file matched by a name computed from a pid the launcher does not have (`__aw_tmp_A1_tracks.csv.gz.pid<N>` left), the GPU release removed (`['popen'] == ['release', 'popen']`), `pipeline/file_lock.py` removed from the manifest (the completeness guard, `test_the_tracking_modules_are_sent` and the literal list). Found by writing the tests: the launcher now creates `output_dir` before taking the lock in it, since a lock file in a folder that does not exist failed the well as `FileNotFoundError` (in a real run the folder exists). `remove_well_files` is `write_not_tracked_record`'s removal, lifted out so a suspend can remove the files without writing a record. ARCHITECTURE.md and the README are rows G1 and G2. **Review round:** the lock sits on the node's own disk (`tracking_lock_path`: `<local temp>/.allwell_tracking_<uid>.lock`, the place `nanowell_tiles` keeps its copy lock, else the output folder), and `pipeline/file_lock.py` treats `ENOLCK`, `ENOSYS`, `EOPNOTSUPP` and `EINVAL` as "this filesystem cannot lock": one WARNING per process, the lock reports itself held, the workers do not take turns. Any other `OSError` still raises (and closes the file). `nanowell_tiles` is improved by this and not otherwise changed: its copy lock used to propagate such an error into the copy-failed path and now degrades the same way. `tests/test_track_launch_robustness.py`: `test_a_filesystem_that_cannot_lock_still_tracks_every_well_and_warns_once` (flock patched to raise `ENOLCK`: three wells `tracked`, one WARNING), one case per errno, `test_an_error_that_is_not_about_locking_still_raises_and_closes_the_file`, `test_the_nanowell_copy_lock_degrades_the_same_way`. A step whose launcher was killed outright (SIGKILL) ends itself: the launcher sets `ALLWELL_TRACK_PARENT_PID`, and `pipeline.tracking.exit_with_launcher` (called from `main` before any work) polls `os.getppid()` and calls `os._exit(4)` when it changes. `PR_SET_PDEATHSIG` was rejected: the kernel delivers it when the spawning *thread* dies, not the process, and `preexec_fn` is unsafe in the threaded workers; the step stays in its launcher's process group, so Stop's group-wide SIGTERM still reaches it (`test_the_group_wide_sigterm_of_stop_still_reaches_the_step`). `test_a_step_ends_when_the_process_that_launched_it_is_killed` SIGKILLs a real parent that ran the real `_run_step` and requires the step to be gone within 15 s (skipped off Linux: it reads `/proc`). A suspend is decided before `reader.join` and the tail is read through `_snapshot`, which retries a `deque mutated during iteration`, so a grandchild holding stdout cannot turn a suspend into `failed` (`test_a_suspend_is_reported_even_when_the_tail_cannot_be_read_and_a_grandchild_holds_stdout`). `_stop`'s kill after the grace period is proved with a step that ignores SIGTERM and `TERMINATE_GRACE_S = 0.5`. The exchange writer's scratch folder is now `__aw_tmp_<archive name>.geff-<random>` beside the archive, so `remove_well_files` (which now removes staging folders as well as files) clears what a killed step leaves (`tests/test_track_export.py::test_the_scratch_folder_is_staging_the_launcher_removes_with_the_well`, `test_the_exchange_writers_scratch_folder_is_removed_with_the_well_and_a_neighbours_is_not`). `<well>_edits.json` is deliberately not removed (the user's corrections; the staleness check declines edits recorded against frames that have since changed), said at `remove_well_files` and tested. Break it edits watched failing with an `AssertionError`: `LOCKING_UNAVAILABLE` emptied (`['failed', 'failed', 'failed'] == ['tracked', ...]`), the warning every time (`3 == 1`), the lock beside the output again (the path assertion), the exit-with-launcher call removed (`['track'] == ['watch', 'track']`), the pid env var wrong (`the step outlived its launcher`), the suspend decided after the join with `list(tail)` (`'failed' == 'suspended'`), the kill removed (`None == -SIGKILL`), the scratch prefix changed (the folder listing is empty), the staging folder not removed, `_edits.json` removed with the well's files. The suspend that discards a well already finished by tracking, and the GPU cache release, are unchanged and go to the user as design questions. **User decisions, same round:** the linker runs on the CPU (`--device cpu`) whenever this worker's Cellpose is on a GPU, and the pre-step Torch cache release is dropped (`tests/test_track_launch.py::test_a_run_that_segments_on_a_gpu_tracks_on_the_cpu` and `test_the_gpu_decision_is_the_workers_own_not_a_setting`, the exact argv for a GPU-segmenting and a CPU-segmenting run; not measured on a real host); a suspend keeps the well's per-field checkpoints so the resume only re-tracks it (`test_a_resume_after_a_suspend_in_tracking_tracks_the_well_without_segmenting_it_again`, through `run_main` twice: no group segmented on the resume, tracking run, the well sealed). Break it edits watched failing with an `AssertionError`: the `--device cpu` branch removed or always on (the argv assertions), `release_staging` back to the whole-record rule (`the resume segmented fields again`). Both are in section 7. |
| D4 | Progress lines, and a *Tracking* row on the run dashboard of a run with tracking on | done | `services/pipeline_runner.py` (`_RE_TRACK_FIELD`, `_RE_TRACK_WELL`, `_tracking_events`; the well line is in `_STATE_PATTERNS`, so a full queue never drops it, the field line is a sample and may be dropped), `widgets/run_dashboard.py` (`reset(..., tracking=)`, `_rail_rows`, `set_well_tracking`, the hover text; `track` in `_STAGE_KEYS` and `_LABELS`, not in `_COMPUTED_STAGES`), `analyze/progress.py` (`well_track` handled and in `_COMPUTE_PHASE_EVENTS`), `analyze/tab.py` (`_set_running_ui_state(tracking=)`), `analyze/run_spec.py` (its one call). `tests/test_track_progress.py` (18 tests, fast lane, not in `UI_LANE_FILES`): the field line parses to `[("stage", "track"), ("well_track", ("B03", 2, 5))]` with `PROGRESS_FIELD` imported from `pipeline.tracking`; the well line with `k=5` and `k=1` to `[("well_stage", ("B03", "track"))]` and with `k=0` to `[("well_untracked", ("B03", 5))]` (the line is a state line and is never dropped from a full queue); both lines built with the pipeline's own `logging` format (with `(errors/failed/x.tif)` after the field line) classify INFO and parse; the rail keys of a tracking run (remote `["group", "upload", "process", "track", "threshold", "download"]`, local `["group", "process", "track", "threshold"]`) and of one without; `track` counts 1 of 4 and A01's dial fraction stays 0.25 (read from the plate's own fractions, with the well part-way through its fields so a full dial would differ); `track` then the done event counts the well once under each and not active; the hover text says `tracking field 2/5` until the `track` stage arrives and `reset` forgets it; through the real `AnalyzeTab.start_run` (runner stubbed) a spec with `track="greedy"` gives the rail a `track` row and one with no `track` or a blank one does not; the form's `well_track` event reaches the dashboard and retracts the transfer label. Break-it edits watched failing with an `AssertionError`: `PROGRESS_FIELD` reworded without the regex (three parser tests: `[] == [('stage', 'track'), ...]`), `track` added to `_COMPUTED_STAGES` (`1.0 == 0.25`), the `tracking=` argument dropped from the `run_spec.py` call (the rail lacks `track`), the `k >= 1` guard removed (`[('well_stage', ('B03', 'track'))] == []`), `well_track` removed from `_COMPUTE_PHASE_EVENTS` (`0.92 is None`). **Fix round (review of D4).** A well the step ended with `k=0` and a step that died used to leave the hover text at `tracking field 5/5` for good. Now `k=0` emits `well_untracked`, which `RunDashboard.set_well_not_tracked` stores, and the hover reads `A01: ... — not tracked (0 of 7 fields)`; a `process` or `error` stage for a well forgets its `_tracking_field`, so a step that died mid-well leaves `A01: processed` and nothing after it. Tests assert the exact tooltip text, through the form's own event handler. Break-it edits watched failing with an `AssertionError`: the `process`/`error` clearing disabled (`'A01: processed — tracking field 3/5' == 'A01: processed'`), the not-tracked branch of the hover disabled (`'A01: pending'.endswith('not tracked (0 of 7 fields)')` false, two tests). No pipeline-side change was needed: the launcher already passes the step's lines through `log.info` unchanged. |
| D5 | Fetch the well's tracking files with the well, and delete them with it in a batched run | done | `services/remote_fetch_tracks.py` (new: `track_file_names`, `track_paths_to_delete`, `fetch_track_files`, `fetch_tracks_of`, `pull_tracks_again`), `services/remote_run_state.py::_RemoteRun.tracked`, set as `tracked="--track" in pipeline_argv` at the three places a run is built (`remote_runner.py`, `remote_process.py`, `remote_recover.py`), `services/remote_fetch.py` (`_WELL_IN_MESSAGE` built from `util.well_token.WELL_LABEL_PATTERN`, so a one-digit label such as `A1` is read back and `A1` is never found inside `A10`; one call in `_fetch_one`, `keep_tracks=` in `_delete_well_files_on_remote`, `pull_tracks_again` called in `_retry_one_well` before the shortfall check), `services/remote_fetch_nanowells.py::well_files_to_delete(..., keep_tracks=False)`, `services/remote_run_state.py::_RemoteRun.tracks_unfetched`, `services/remote_fetch_verify.py::well_shortfall` (names a well in that set), `services/remote_reuse.py::_all_brought_home` (an earlier attempt's directory holding a tracking record not here is kept). `tests/test_track_remote_fetch.py` (22 tests, joins `REMOTE_FILES`), over `FakeRemote`, which runs the host's commands under bash and moves files for real. Only what a test below drives is claimed. With `A1_*` and `A10_*` on the host, fetching A1 makes ONE listing whose argument is the four exact space-separated paths in order (links, tracks, exchange, record) and ONE rsync with four sources, and leaves exactly A1's four files in `out/tracks/`. A well with no tracking files returns 0 and logs nothing; an untracked run makes no tracking listing call. A record with a tracked field and no links file logs the decision-15 sentence once; a record of skipped and failed fields and the launcher's not-tracked record log nothing; an unreadable record logs `its tracking record cannot be read (...)`. `tracked` is true for a run built by `RemoteRunner.spawn`, by the batched process and by `_recover_from` with `--track`, false without it. The end-of-run retry of A10 leaves its four files locally and A01's not; the names equal the launcher's and the tables module's. **Fix round (review of D5).** (a) A failed listing: `_fetch_one` records the well in `_RemoteRun.tracks_unfetched`, keeps its tracking paths out of the batched delete, logs `Well A1: its tracking files could not be listed, so they stay on the remote`, and `well_shortfall` names `A1: its tracking files could not be fetched`, so verification fails. End to end on the fake host: `verify_and_cleanup(True, cleanup_mode="all")` is False, all four tracking files and the run directory are still on the host, the log names the well; the listing then works, the next verification pulls the four, clears the well and cleanup proceeds (True, the run directory gone). The earlier-attempt cleanup and `mark_fetched` are reached only after `verdict.passed`, so they wait too. (b) A listing that worked but a pull that did not land: `_fetch` returns `None` when fewer landed than listed, the batched delete (`batch_size=2`) holds none of the four paths, the four stay on the host, the well is marked, verification fails; the retry's pull of one file failing (`A1_links`) leaves the well marked and verification failing, and once the link recovers verification passes. (c) `pull_tracks_again` runs before the shortfall check, lists the four exact names in one call, pulls only what was listed (a well with three of four lands three, no rc=23 note), writes nothing for a well with none, and discards the well from the set only when the listing succeeded and every pull landed. (d) An unpadded `A1` in a verification message is read back for the retry and does not match inside `A10`. (e) `_all_brought_home` keeps an earlier attempt's output directory that holds a tracking record not in `out/tracks/` (CSVs alone could not see it). Break-it edits watched failing with an `AssertionError`: `well_shortfall`'s naming disabled (three tests), the record of an unfetched well removed (three tests), a failed pull returned as landed (`'A1'` missing from the set), `keep_tracks=` dropped (a `/tracks/` path is deleted, two tests), the retry's credit made unconditional (verification passes against `is False`), the retry's call removed (five tests), `_WELL_IN_MESSAGE` limited to two digits (four tests), the earlier-attempt check disabled (`True is False`), and from the first round the delete paths left out, the listing as `tracks/{well}*`, the fetch call removed, `tracked=` replaced with `False` at each of the three sites, the record first. **Deviations and open points.** (1) `_fetch_one` calls `fetch_tracks_of`, a wrapper, because `services/remote_fetch.py` is held to `REMOTE_FETCH_BUDGET` (2028, not raised). (2) The first round's claim that a record never lands without its tables was wrong for a failed pull (a batched delete could remove the remote copies) and is replaced by (b); the claim is now only that a listing that fails pulls nothing, and that a pull that does not complete leaves the well marked. (3) `services/remote_process.py` has one added line, `tracked="--track" in pipeline_argv,`; row D8's worker owns that file, and its line 1064 still says `Force wells` in its own message. (4) `_all_brought_home` still checks CSVs by `*_<well>.csv*`; the tracking check is separate and runs only on a tracked run. |
| D6 | Resume skips a field whose key matches; a resumed tracked run goes by whole wells, and an incremental run is never tracked | done | `analyze/run_spec.py::_tracked_remote_resume_by_well(spec, remote)`, called on the line after `_nanowell_remote_resume_by_well` in `start_run`, which now logs each non-empty note. It reads `opts["track"]` directly, so it stays in every build. Both situations of the row's rule 1 and rule 2 reach it, because `resume_aware_spec` and `_resume_suspended` both end in `start_run`: no separate decline-or-refuse code was needed. `tests/test_track_resume.py` (fast lane): `test_a_tracked_remote_incremental_run_goes_by_whole_wells_with_that_note` and `test_anything_else_is_returned_unchanged_with_no_note` (test 1: `track=""`, no key, a blank key, `remote=None` and `incremental` false each return the same spec object and `""`), `test_a_resume_the_app_makes_incremental_reaches_the_runner_by_whole_wells` (test 2: `tab.start_run(tab._collect_run_spec())` with `resume_aware_spec` patched, `tab._runner.start` recording the options it is handed, the `[resume]` note logged once), `test_the_resume_banner_reaches_the_runner_by_whole_wells` (the same through `_resume_suspended` with a recorded spec, which sets `incremental` itself), `test_an_untracked_resume_stays_incremental`. Test 3 already existed with B8 and is cited, not rebuilt: `tests/test_track_step.py::test_a_second_run_with_nothing_changed_links_nothing` and `::test_changing_one_field_s_labels_relinks_that_field_only` (all three linker calls the first time, none the second, field 1 only after its labels change). Test 4, `tests/test_track_launch.py::test_a_sealed_well_is_skipped_before_the_launcher_is_reached`: a first run seals C01, a second run with `--track` keeps the real well pool (`tests/_pipeline_plate.py::run_main(serial_pool=False)`), logs `SKIP well C01` and never calls `track_finished_well`, and writes no `tracks/` folder. Rule 3 (a well killed after tracking and before its seal is not linked twice) is the step's per-field skip above; a well suspended during tracking has no tracking files (D3, `test_a_suspend_stops_the_step_and_leaves_none_of_the_well_s_files`). Rule 4 (Force) is the same per-field rule and needed no code. Break it edits watched failing: `field_is_current` returning false at once (`assert 6 == 3` calls and `[10, 12, 12] == [10]`, the two step tests), the new function's call deleted (`the runner was handed --incremental beside --track` for the app's resume, and `... and not True` for the banner), the pool's skip turned off (the test fails with `RuntimeError: Missing required StarDist dependency package(s)`, because the well is then handed to a real worker in an environment without StarDist, not with an `AssertionError`; the `SKIP well C01` assertion is what holds the skip in an environment that has it). A difference from the row's text: the skip of a sealed well is in the pool driver, `_run_well_worker_pool`, before any task is submitted, and not in `process_well_zip_task`; the shared harness replaces the pool by a serial loop over the task, which bypasses the skip, so test 4 keeps the real pool. ARCHITECTURE.md and the README are rows G1 and G2. **Review round:** `--track` beside `--incremental` is refused by the pipeline's parser on this computer only: `RemoteRunner._build_remote_argv` strips `--incremental` before the host's command is built, so the parser's refusal never fires remotely. `services/remote_run_state.py::refuse_remote_tracked_incremental` (called in `PipelineRunner._run_pipeline_remote` beside the nanowell refusal, before anything is staged or sent) now refuses it, tested through the real remote branch with nothing spawned or claimed (`test_the_runner_refuses_an_incremental_tracked_remote_run_before_staging_anything`); `_recover_remote_outputs` no longer makes a tracked run incremental after it pulls wells and says so instead (`test_recovering_wells_does_not_make_a_tracked_remote_run_incremental`), and the docstrings of `_tracked_remote_resume_by_well` and `remote_finished_wells.nanowell_forced` say what is true. `resume_aware_spec` and `_resume_suspended` do not turn a tracked spec incremental any more: the log says the run goes well by well once (it said "processing incrementally" and then "goes well by well"), and the form is not filled with Incremental ticked beside tracking (`tests/test_track_resume.py`). The Resume banner's own text is still the incremental sentence; that is a known limit. `scripts/allwell_remote.py::_args_to_opts` dropped `--track`, so the flag parsed and the plate came back untracked with nothing said: it now passes `--track`, `--track_model`, `--track_no_drift` and `--track_interval_min` through (`test_allwell_remote_passes_the_tracking_flags_on`). Break it edits watched failing with an `AssertionError`: the refusal call removed (`the run reached the host before it was refused`), the recovered-wells branch removed (the incremental line is logged), `_args_to_opts` without `track` (`'--track' is not in list`), the resume spec still made incremental (`assert not True` on `incremental`), the banner still ticking Incremental, the banner headline unchanged. |
| D7 | Failure is per well: in the record and the log, not in the seal, the exit code or the run report's completeness | done | Most of the code was built with D1, because D1's test 9 needs it: `pipeline/tracking_launch.py::_fail`, `write_not_tracked_record` (D2's), the reason text (`exit code <n>: ` and the last 20 lines, each cut to 300 characters; the `OSError` text; `<type>: <message>` for a launcher exception), the WARNING with the last output line, the `"failed"` status, and the caller sealing a failed well. D1's tests already covered the exit-code-1 and exit-2 cases, the 20-line tail and the removal of what the step wrote, the exit-0-with-no-record case, the non-executable interpreter, the seal after a failure through `main`, and the staging files of one well and not another. This commit added what was still unproven, in `tests/test_track_launch.py`: `test_the_warning_is_a_warning_and_the_step_s_line_naming_errors_is_info` (the WARNING and the pass-through line naming `errors/failed/x.tif`, each formatted in the pipeline's own log format, through `classify_log_line`: WARNING and INFO, and the same sentence without its level, which reads ERROR, so the stated level is what is being tested), `test_a_failed_step_through_main_does_not_change_the_exit_code_or_the_run_report` (`main` returns 0 and `pipeline_info.json`'s `run_report` holds the well as whole, with no incomplete well; `tests/_pipeline_plate.py::run_main` now returns the exit code), `test_an_exit_of_three_without_a_record_is_a_failure`, `test_a_step_that_cannot_be_started_carries_the_oserror_text`, `test_an_exception_in_the_launcher_itself_is_a_failure_that_names_it`, `test_a_failure_record_that_cannot_be_written_is_logged_and_the_status_is_still_failed` (the `util.aw_safe` log line, and the WARNING still written). Break it edits watched failing with an `AssertionError` or the exception it names: the outer `except Exception` narrowed (`RuntimeError: odd` escapes the launcher; the does-not-raise case of the spec), the WARNING logged at ERROR (`'ERROR' == 'WARNING'` and the one-warning assertion of D1's test), the record-write guard narrowed (`OSError: no space left (test)` escapes), and the caller leaving a failed well unsealed (`test_a_failure_through_main_still_seals_the_well_and_the_run_exits_cleanly`, the seal file is not there). Not shown to bite: the exit-code-0 assertion of the through-main test, for which no one-line edit makes a tracking failure count as a failed well. A step that exits while a suspend stands is `"suspended"` and not a failure (D3 decides that first, `test_a_suspend_through_main_leaves_the_well_unsealed_and_unrecorded`). ARCHITECTURE.md and the README are rows G1 and G2. **Review round:** `tests/_pipeline_plate.py::_serial` returned `[]` whatever the wells did, so "the run exits 0 after a failed step" could not fail. It now catches each well's exception as the real pool does and returns the failing labels (`test_the_shared_harness_reports_a_well_that_raised_instead_of_returning_no_failures`; no other user of `run_main` relied on an exception propagating, and the track, part-way, resume and nanowell files that use it pass). The through-main tests also assert `complete_seal_path(...).is_file()`. Break it edits watched failing with an `AssertionError`: the caller leaving a failed well unsealed (`a well whose tracking failed was left unsealed`), an exception raised inside the well after a failed step (`assert 1 == 0` on the exit code, which could not fail before), and the harness swallowing the exception (`assert 0 != 0`). This closes "Not shown to bite: the exit-code-0 assertion". |
| D8 | Tracking options are not in the settings digest; the launch command stays inside its length limit with every flag set | done | The five destinations are in `NOT_KEYED_ON` (`util/settings_digest.py`) with a reason each, and `--track_python` is in `_DIGEST_SKIP_VALUE` (`services/remote_run_id.py`); `tests/test_reuse_is_keyed_on_the_settings.py`, `tests/test_reuse_is_keyed_completely.py` and `tests/test_remote_manifest.py` pass. `tests/test_track_digest.py`: `test_a_tracking_option_changes_the_run_address_and_not_the_settings_key`, `test_the_hosts_own_interpreter_changes_neither`, `test_each_option_is_its_own_address`. Break it edits watched failing with an `AssertionError`: `track` moved to `KEYED_ON` (the settings-key-equal assertion), `"--track"` added to `_DIGEST_SKIP_VALUE` (`'badc356d67a50c27' != 'badc356d67a50c27'`). **The length bar (the user's decision, §7): the launch is a script in the run directory.** `services/remote_launch_script.py` writes the composed command, byte for byte, to `<run dir>/launch.sh` over one non-TTY ssh with the content on stdin (`ssh_control`, so no length limit), via a temporary name renamed into place; `_launch_driver` then spawns the PTY launch as a short fixed command (588 characters) that checks the file's POSIX `cksum` against the text written and then sources it in the login shell (`$$`, `exec`, `exit` mean what they did under `eval`), or exits 98 saying nothing was started when the file is absent or is not the one written (a resume reuses the run directory and a login node behind a round-robin alias can show an earlier launch's file). A failed write raises `LaunchScriptError`, `_launch` logs `[remote] ERROR could not write the launch script ... nothing was launched`, sets the return code to 1 and spawns nothing. The file is read only on the login node (the allocation gets its text inline through `srun ... bash -lc`), and the run directory is where the `.slurm` sidecar already goes. The early-reservation hand-over already writes its command file through `ssh_control`'s stdin fallback and needed no code change; `tests/test_launch_script.py::test_the_hand_over_writes_the_longest_driver_to_the_command_file` holds it for the longest driver. `tests/test_the_launch_command_survives_the_command_line.py` is rewritten around the new bound (the xfail is gone): each of the six cases builds the script it would write (0/1/21 aliases, with and without tracking and D2's guard text emulated) and measures the whole Windows ssh line: 834 characters, 588 of them the command, bound 1,000, and within 12 characters of the command for a script that says `true`, so a launch that puts the script back on the line fails; the command does not vary with the script's size by construction; the old composition at 21 aliases tracked raises `CommandTooLong` (gz+b64 8,344 > 8,000); scripts of 20,906 to 24,553 bytes. The single-shot launch is still one packed line, and `test_the_single_shot_launch_with_tracking_still_packs_under_the_cap` holds it under `MAX_COMMAND_LINE` with the tracking flags and the emulated guard (6,532 and 7,112 against 8,000), which is what "every flag set" in this row's title is backed by there. `tests/test_launch_script.py` (19 tests): script equals the old composition byte for byte, written before the spawn, a failed write launches nothing, a Stop set during the write launches nothing, sourcing keeps `$$`, the exit status and `exec` (the printed PID is the process started), a missing or different file exits 98 and starts nothing, `cksum` equals the utility's, and the packed write command in a real shell with a failing `cat` leaves no cut file in place. Fix round on review: `launch_command` is named a packer in `tests/test_every_ssh_command_is_packed.py` (by function name, with a liveness test, and bite cases in `tests/test_guards_bite.py`); `ARCHITECTURE.md` describes the file launch. Break-it edits, each reverted, each failing with an `AssertionError`: `launch_command` dropped from the packers (the guard names `_launch_driver`); the source in a subshell `( . file )` (printed PID 28557 against 28550); `set -e` removed from the write; the write straight to `launch.sh` without the rename; the digest check replaced by `true`; the old packed composition spawned after the write (the `launch_script_written` fixture's teardown and the argv assertion in `test_a_run_reserves_its_node.py`); the Stop re-check removed; the script text put back on the line (length test, 1,014 against 1,000); `MAX_COMMAND_LINE` lowered (the single-shot test). First round, same kind: the script written after the launch (`test_the_script_is_written_before_the_driver_is_launched`, `['spawn', 'write'] == ['write', 'spawn']`, and the failed-write test); the hand-over's write dropped (`test_hand_over_writes_the_command_file_before_it_returns_the_run`, `hand_over returned the run without writing its command file`; the older end-to-end reservation tests only time out under it); the body put back on the line (`test_the_script_is_written_before_the_driver_is_launched`, the launch line has no sourced script path; and the 21-alias case raises `CommandTooLong`). D2 has since added the `track=` keyword and the guard text, and the length tests use the real guard. Not run against a real cluster: the sourcing is proven in real bash against a local file and end to end through `FakeRemote` (`test_a_queued_granted_node_overlaps_the_upload.py`), the compute-node side is inferred from the code. |
| E1 | Analyze form section, remote-only, unavailable for nanowell runs; a local, nanowell or fill-in run with tracking is a run problem | done | `tests/test_tracking_analyze_form.py` (drives the real `AnalyzeTab` through its widgets and a remote chosen in *Run on*): `test_ticking_track_cells_on_a_remote_sends_the_default_flags`, `test_typing_an_interval_unticking_drift_and_choosing_a_mode_reach_the_argument_list`, `test_with_a_local_target_the_check_is_disabled_with_its_reason_and_no_track_option_is_sent`, `test_nanowell_mode_disables_the_whole_section_and_sends_nothing`, the run-problem tests (remote, nanowell, incremental, interval `abc`/`0`/`-5`/`nan`/`inf`), the restore, preset and whole-spec round-trip tests; `tests/test_analyze_job_edit.py::_OPTS` carries the four keys; `tests/test_track_form_removable.py` now also runs the real-section signature tests and holds that a stand-in option reaches the spec. Break-it edits watched failing: dropping the `_emit_tracking_flags` call (`AssertionError: --track is not in [...]`), returning `None` for `incremental` (`assert {} == {'Track cells': ...}`). A tracked run cannot start from the form until row D1 adds the `--track*` flags to `process_microscopy.py`; today it fails at argparse on the host. Further tests: `test_ticking_on_a_remote_then_switching_to_local_leaves_a_box_that_can_be_unticked`, `test_ticking_on_a_remote_then_choosing_nanowell_leaves_a_box_that_can_be_unticked`, `test_a_restored_job_with_tracking_on_and_no_remote_configured_can_be_unticked` (a ticked box stays enabled and clears the problem), `test_each_label_of_the_section_appears_once`, `test_the_interval_placeholder_fits_its_field_at_desk_size`; mutations watched failing: the check back on `_unavailable` (`assert (True and False)`), the interval back to a fixed width (`assert 80 < 80`), a labelled row around the check (`assert 2 == 1`) |
| E2 | The run log says, before uploading, how many already-analysed wells will not be tracked and that "Redo it" re-runs them; the form states the rule | done | `services/remote_finished_wells.py::tracking_skip_note(n, tracked)` (pure; `""` for no finished well or a run that does not track) and `services/pipeline_runner.py::PipelineRunner._finished_here`, which enqueues it right after the existing "already finished here" line when `--track` is in the run's arguments, with the count of `remote_finished_wells.untracked_finished_wells(...)`: the finished wells that are in the run's scope (`--only_wells`, when given) and have no `tracks/<well>_record.json` in the output folder (compared by canonical label). `tests/test_track_finished_note.py` (11 tests, joins `REMOTE_FILES`), through the real `PipelineRunner._run_pipeline_remote` and real staging on `tests/test_a_remote_rerun_skips_finished_wells.py`'s harness: four wells with A01 and B02 sealed, `--track` in the argument list the host is handed, the log holds the sentence with 2 exactly once, as the line directly after the "2 well(s) already finished here" line and before the scanning, planning and staged lines (the test asserts those markers exist), and the host is sent C03 and D04; the same plate under Force sends all four and says nothing; with no `track` the finished line is there and the note is not; with no well finished (A01 and B02 recorded under another setting) there is no note; the form's own sentence `SECTION_NOTE` (row E1) is on the real `AnalyzeTab`. Break-it edits watched failing with an `AssertionError`: the count of all wells passed (`these 4 well(s)` against `these 2 well(s)`), the `--track` test replaced by `True` (the untracked run's note list is not empty), the `not tracked` guard removed in the builder (`'[remote] Tracking: these 2 ...' == ''`), the enqueue removed (`[] == [sentence]`). **Fix round (review of E2), a section 7 choice.** The note used to count every finished well. A finished well that already has its tracking record was tracked by an earlier run, so telling the user it "will not be tracked" is false for it; a finished well outside `--only_wells` is not part of the run at all. Both are now left out, and when none is left the note is not written. The reason is that the sentence is a claim about each counted well, and it must hold for each. Tests: a well with a record is not counted (1 of 2, and none when both have records); `only_wells=[A01, C03]` counts A01 only and not B02; the finished line names `Force these wells`, the label at `analyze/advanced_controls.py:158`, and no longer `Force wells`. Break-it edits watched failing with an `AssertionError`: the record exclusion removed (counts of 2 against 1, two tests), the scope test removed (`these 2 well(s)` against `these 1 well(s)`). The sentence of `tracking_skip_note` itself now says `name them under Force these wells`. No change was needed in `analyze/tracking_section.py`: row E1 already states the rule in `SECTION_NOTE`. |
| E3 | The form reaches its tracking controls only through `analyze/tracking_hook.py`, with a stand-in for a build without the feature | done | `tests/test_track_form_removable.py`: `test_the_stand_in_offers_what_the_form_calls_with_the_real_signatures` (against a reference class transcribing 5.11 point 5; `test_the_real_section_keeps_the_same_signatures_once_it_exists` skips until E1 writes the module and then holds the real one to it), `test_the_form_reaches_the_section_only_through_the_hook`, `test_the_hook_picks_the_section_by_profile_and_presence` (a stand-in module under the section's name for the real-mixin case until E1), `test_the_analyze_form_opens_and_runs_without_the_section` (subprocess, thin profile, remote target, no `track*` option, no `--track` argv element). Break-it edit watched failing: importing `analyze.tracking_section` from `analyze/run_spec.py` (`test_the_form_reaches_the_section_only_through_the_hook`: `assert ['analyze/run_spec.py: analyze.tracking_section'] == []`); also dropping the mixin from the form's bases fails the subprocess test, and ignoring the profile fails the hook's `thin` case |
| F1 | `<WELL>_exchange.zip`: GEFF per field and CTC track tables, no mask copy | done | `tests/test_track_export.py`: `test_ctc_rows_are_the_well_s_indices_with_the_hole_kept_and_the_parent_or_zero` (literal tuples, a hole token between two present ones, a track across it, a daughter with its mother's `track_id`, roots with 0, rows out of order), `test_ctc_rows_count_in_the_well_s_list_not_the_field_s_own`, the two refusal tests, `test_the_archive_holds_three_things_per_field_in_ascending_field_order_and_no_mask` (J13's two fields, exact member list, exact `man_track.txt` and `timepoints.txt`, no `.tif`; the literals were derived by hand from the fixture's script), `test_the_geff_graph_has_a_node_per_cell_with_an_id_that_encodes_it_and_the_corrected_position` (node ids, and field 002's nucleus 1 at index 5 at corrected (8, 18) where the raw is (8, 23)), `test_the_geff_edges_are_the_links_and_none_crosses_the_gap`, `test_the_geff_metadata_carries_the_base_the_timepoints_the_well_and_the_field`, `test_the_base_is_read_from_the_record_not_from_the_constant`, `test_a_field_that_failed_or_has_no_rows_gets_no_folder`, `test_a_failed_field_s_stray_rows_are_not_exported`, `test_an_empty_field_token_is_the_folder_underscore`, `test_the_same_links_give_the_same_bytes_and_every_member_has_the_fixed_time`, `test_a_failure_part_way_leaves_no_file_and_no_staging_file`, `test_a_failure_leaves_the_earlier_archive_as_it_was`, `test_a_link_to_a_cell_that_is_not_in_the_table_is_refused`, `test_the_module_and_ctc_rows_import_without_geff_or_networkx` (subprocess with both blocked), `test_the_command_writes_the_exchange_archive_between_the_tables_and_the_record` (`main` end to end, the archive exists and the record does not at the moment the exchange returns), `test_a_failed_export_leaves_no_record_and_no_staging_file`; `tests/test_track_step.py::test_the_three_files_are_written_and_read_back` now lists the exchange archive. The fast tests replace `_write_geff` (the one place `geff` is imported) with `tests/_track_well_fixture.stub_write_geff`, which `install_stubs` now installs, so `main` runs without geff; networkx is imported for real and arrives with scikit-image in the test stack. `test_the_real_store_reads_back_with_geff` has `importorskip("geff")` and **skips in CI and in the default local environment**: it was run by hand with geff 1.3.1 (distribution 1.3.1.1.3), zarr 2.18.3, numcodecs 0.15.2, networkx 3.4.2 and numpy 1.24.4 on the path, and passed: it extracts field 002's `tracks.geff`, reads it with `geff.read`, and holds the node set, `decode_node_id` against each node's `t` and `nucleus_id`, the corrected `y`, `x`, an edge, and `metadata.extra["allwell"]` equal to the dict of the spec. Verified against the real library, not memory: the recipe of the spec (`geff.write(..., zarr_format=2)`, then `geff.read` and `model_copy(update={"extra": ...}).write`) writes a zarr v2 store with integer node ids and int, float and string node properties that read back, with the `extra` block intact; `geff` takes no pin here because it arrives with Trackastra and is already in `TRACKING_IMPORTS`. The CTC format is the spec's own four-column text, written and read back against its literal text. The archive's members carry a fixed 1980-01-01 time so the same links give the same bytes (the step's second-run byte-identity test covers it). `main` now passes `exchange=write_export`. Break-it edits watched failing, each with an `AssertionError`: track id as the node id, here a consistent wrong encoding `t * (base + 1) + nucleus` (`test_the_geff_graph_has_a_node_per_cell_with_an_id_that_encodes_it_and_the_corrected_position`, and the real-store test: `assert {1, 2, 7, 8, ...} == ...`); the position written raw (the same test: `x` 23.0 against 18.0; the real-store test likewise); the CTC index taken from the field's own tokens (the `ctc_rows` test); writing the archive without `atomic_zip` (`test_a_failure_part_way_leaves_no_file_and_no_staging_file`: `[...exchange.zip] == []`); members with the current time (the fixed-time test); a failed field exported (`{'001', '002'} == {'001'}`); `main` without the exchange (`test_the_command_writes_the_exchange_archive...`: `{} == {'archive_then': True, ...}`); the empty token not mapped to `_`; the base from the constant; edges reversed; `extra` without the field; `timepoints.txt` out of order. Review round: `test_write_geff_calls_geff_with_the_spec_s_axes_zarr_2_and_rewrites_the_metadata_with_extra` runs the real `_write_geff` against a fake `geff` module and pins the axis names, types, units, `zarr_format=2` and the `model_copy(update={"extra": ...}).write(store_path)` call; the real-store test also asserts the axes `(t, time, None)`, `(y, space, pixel)`, `(x, space, pixel)` and the `.zgroup` of a zarr v2 store; `test_fields_are_in_ascending_string_order_whatever_the_record_s_insertion_order` (fields "9" and "10") and `test_members_are_deflated_and_the_geff_files_are_added_in_sorted_order`; watched failing: axes `t, x, y`, the `extra` rewrite deleted, record order instead of `sorted()`, unsorted store members. **Open question for the user:** the store declares no `track_node_props`; should each node carry a `track_id` property with `track_node_props={"tracklet": "track_id"}`? Not done, because the spec does not ask for it. **Known behaviour:** when the export fails, the earlier exchange archive stays beside the new links and no record is written (the spec allows it; a reader ignores a well with no record). `write_export` raises `ZipWriteError` when no field has rows |
| F2 | Node ids encode `(well timepoint index, nucleus_id)` with the base recorded in every file that uses it, and decode back exactly; a field whose ids would not fit is refused | done | `tests/test_track_tables.py`: `test_ids_round_trip` (timepoint 0 and 500, ids 1 and 999,999, literal `500_999_999`), `test_an_id_that_does_not_fit_is_refused_by_field` (the exact message), `test_decode_uses_the_base_it_is_given`, `test_the_editor_limit`. The pure arithmetic only; the base recorded in every file that uses it, and the GEFF round trip, belong to the rows that write those files (B8, F1, L3). Break-it edit watched failing: decoding with the constant instead of the argument (`test_decode_uses_the_base_it_is_given`: `assert (30, 7) == (3, 7)`) |
| H1 | `start` and `fate` for every track, from the links, the gap marks and the field's edge | done | `test_every_start_and_every_fate` (all four starts, all five fates, the strict edge cases 14.0/15.0/184.0/185.0 on columns and 14.0/84.0/85.0 on rows, drift of 3 px at the edge cells), `test_precedence`, `test_a_field_without_a_shape_never_leaves_the_field`. Break-it edits watched failing: dropping the `left_field` branch and not removing the drift each failed `test_every_start_and_every_fate` on the differing track ids |
| H2 | Path, net displacement, mean step, straightness and mean squared displacement, on corrected positions, consecutive frames only, vectorised | done | `test_a_three_four_five_path` (7.0 / 5.0 / 3.5 / 0.714286, and the drifting field's 11.71 / 10.63 / 5.855 / 0.907784), `test_a_step_across_a_skipped_timepoint_is_not_path`, `test_a_daughter_s_path_excludes_the_jump_from_its_mother`, `test_msd_of_a_straight_walk_is_lag_squared`, `test_msd_counts_no_pair_across_a_skip`, `test_msd_is_the_mean_of_the_tracks_means_and_honours_min_cells`. Break-it edits watched failing: counting every step into the path (the skip test, the daughter test and the dtypes test fail, e.g. `53.712 != 0.0`), positions without the drift (`test_a_three_four_five_path` fails with the uncorrected literals) |
| H3 | `cycle_frames` only for a track that is born and divides; counts of complete and incomplete cycles | done | `test_cycle_frames_only_for_born_and_divided` (a lineage derived from links), `test_cycle_counts_come_from_a_hand_written_per_track_table` (`{"complete": 1, "born": 2}`). Break-it edit watched failing: filling `cycle_frames` from the span alone failed the first test (`[False, False, False, False] == [True, True, True, True]`) |
| H4 | Display units: µm from the acquisition record's pixel size, hours from the frame interval, else pixels and frames, the axis naming whichever was used | done | `tests/test_tracking_units.py` (25 cases): `test_speed_is_converted_by_whichever_of_the_two_are_known` (the four spec cases plus 0.4 µm/px), `test_every_display_column_and_label_in_the_two_known_case`, `test_every_display_column_and_label_in_the_neither_known_case`, `test_a_length_in_micrometres_with_durations_in_frames_and_the_reverse`, `test_the_stored_columns_are_untouched_and_the_input_is_not_changed`, `test_header_unit_in_every_case`, `test_msd_and_lag_labels_and_scaling`, `test_pixel_size_for_an_agreeing_record`, `test_pixel_size_refusals_name_their_reason`, `test_a_pixel_size_that_changes_is_not_called_non_square`, `test_the_notes_carry_the_pixel_reason_and_the_uneven_sentence`, `test_a_record_that_exists_but_cannot_give_a_size_is_still_in_pixels`. Also `test_no_timepoints_says_so_and_not_that_the_pixel_size_is_missing`, `test_an_unreadable_record_is_not_silent_and_a_missing_one_adds_no_note` (`pixel_size_um(..., record_why=)` carries `read_acquisition_record`'s reason, so an unreadable record gets a note and an absent one none) and `test_the_pixel_size_tolerance_is_a_tenth_of_a_percent_of_the_larger` (0.2% and 0.05% both fail it). Break it seen: labelling µm whenever a record exists (`length` from `pixel_why != NO_RECORD`) failed five tests, among them `test_a_record_that_exists_but_cannot_give_a_size_is_still_in_pixels` with `'Speed (µm/h)' == 'Speed (px/h)'`. `review/features/tracking/__init__.py` is created here as a bare package so the file has a home; J1 owns the rest of the package |
| J13 | A synthetic tracked dataset for tests (`in/` and `out/` with real label images), written by the real writers from a hand-built link table, with optional images, stale, untracked and failed wells, and an edits file | done | `tests/fixtures/tracked_dataset.py` (`build_tracked_dataset`, `TrackedDataset`, the `tracked_dataset` fixture in `tests/conftest.py`), pinned by `tests/test_tracking_fixture.py`: `test_the_nine_tracks_of_the_first_field` (starts, fates, cycle 4, parents, straightness 1.0 for tracks 1 and 3), `test_every_cell_is_on_its_track_and_numbers_follow_the_rule`, `test_the_gap_field_splits_nucleus_one_into_two_tracks` (tracks 10 and 17, `before_gap` / `after_gap`, no link across the gap), `test_a_well_with_ten_copies_has_ten_times_the_tracks` (21 and 210), `test_expected_agrees_with_what_the_real_writers_produced`, `test_the_digest_makes_a_tracked_well_current_and_a_stale_well_not`, `test_a_failed_well_has_a_record_of_failures_and_no_links`, `test_corrected_is_the_raw_centroid_plus_the_drift`, `test_the_label_images_hold_each_nucleus_at_its_raw_position`, `test_the_wells_means_at_index_zero` (104.5, 304.5, 286.32), `test_images_calibration_and_edits_are_written_when_asked`. Added after review: `test_the_acquisition_record_agrees_with_every_archive` (`validate_against_archives` returns no issue, 72 tiles), `test_more_timepoints_than_the_script_has_is_refused`, `test_every_well_has_its_own_gfp_base` (100, 300, 200, 400, 500, 600), `test_the_raw_dapi_images_hold_what_the_viewer_crops` (1400, 1600, 1500, background 100), `test_the_tophat_images_hold_the_same_squares`, `test_the_gap_frame_has_cells_in_its_raw_image_and_no_label`, `test_ten_copies_sit_side_by_side_without_touching`, `test_every_row_has_its_hours_and_its_centroid` (every row of `A01` and `A02`, `shape_circularity` 0.785). The assertions through `review.data.track_store.load_well_tracks` (every field `tracked`, a stale well every field `stale`, an untracked well `record is None`, a failed well every field `failed`) are `test_the_store_reads_the_wells_as_tracked_stale_untracked_and_failed`, landed with C3 and C4; the `labels_match` versions stay beside it. Break-it edit watched failing: rewriting every well's label members after the digest was taken (`{'001': 'stale', '002': 'stale'} == {'001': 'tracked', '002': 'tracked'}`). Break-it edits watched failing: rewriting the labels of every well after the digest was taken (`assert {'001': False, '002': False} == {'001': True, '002': True}`), and flipping the sign of the drift in the CSV centroids (`assert 13.0 == 23.0`) |
| J14 | Tracking is removable by profile and by deletion: the app, a tracked dataset and the Analyze form all work without it | done | `tests/test_track_feature_removable.py` (10 tests; named `test_track_` so a build without the feature still runs it), `tests/_track_removal_scenario.py` (what a `ReviewApp` does with J13's dataset, as plain data) and `tests/_track_removal_child.py` (the same in a fresh interpreter). Fast lane: `test_nothing_that_stays_imports_what_goes` (every module under `PACKAGE_ROOTS` plus root modules, imports in each spelling and strings naming an owned module, each failure naming file, line and module; read from the `Tracking` entry of `profiles/full.toml`, never a second list), `test_each_allowed_reach_is_alive_and_is_made_where_it_is_safe` (roster `ALLOWED_REACHES`: `review/features/registry.py` and `analyze/tracking_hook.py`, a reason each; neither imports at module level, the hook only inside its `ModuleNotFoundError` handler), `test_the_scan_names_each_way_of_reaching_the_feature_and_passes_a_clean_file`, `test_a_profile_without_tracking_excludes_exactly_the_owned_paths_and_nothing_the_rest_needs` (`compute_exclusions`: features `['Tracking']`, `repo_paths` equal to the owned paths, the launcher excluded, the pipeline step, `services/remote_fetch_tracks.py`, `datasets/core/track_files.py`, `review/domain/acquisition_time.py`, `requirements-remote-tracking.txt` and every `_REQUIRED_REMOTE_FILES` entry kept), `test_the_tests_the_feature_takes_with_it_are_the_tracking_glob_and_these_stay`, `test_a_test_that_stays_never_imports_what_goes`. Full app, one `ReviewApp` each, loading J13's dataset with images and driving every page and sub-tab: files blocked by a `sys.meta_path` finder over every owned module with the descriptor removed and the projectors re-registered against what is left; a profile without Tracking with nothing blocked (the owned modules stay out of `sys.modules`); and the full profile, where the columns are present with the cell's own `track_id` 6, both services answer, Scatter offers *Show track* and `tracking.show_track` for nucleus 3 of `A01` field `001` at `02h30m` leaves `_notebook.currentName() == "Tracking"`. In each absent case: no feature, no slice, no `track_*` column, both services `None`, no Scatter button, `out/tracks/` byte-identical with its six files. Deleted from disk: `test_a_tree_with_the_feature_deleted_runs_the_app_the_form_and_the_tools_and_keeps_its_tests_green` copies the tree to a temp folder, runs `scripts/derive_profile.py --apply` there (the deleted set is exactly the owned paths plus the `test_tracking_*` files), then in a fresh interpreter runs the app, the Analyze form (stand-in section, no `track*` option, no `--track` flag), `carry_track_files`, Validate's `tracks_ok` findings and the remote file-name lists, once with the profile as the gate and once with the descriptor cut out of the copy's `registry.py` under the full profile (the hook meets the missing section module itself); it then runs this file's fast tests and the form tests in the copy. Also added: `test_feature_removal.py` gains `("tracking", "Tracking")`, `test_feature_profile.py` lists Tracking among the features the thin build drops, and three tests in `test_track_form_removable.py` and one in `test_track_finished_note.py` now skip when `analyze.tracking_section` is absent (they failed in the deleted copy, which is how the copy test found them). Break-it edits watched failing with an `AssertionError`: the track projector registered unconditionally (profile case: `assert 6 is None`; the blocked case still passes, because a projector that cannot import is swallowed by the loader, so the profile case is what holds this); `from review.data import track_store` in `datasets/validate/validate_compute.py` (`'datasets/validate/validate_compute.py:44: review.data.track_store'` named); Scatter's button built without asking for the service (`assert False is None`); the hook re-raising every `ModuleNotFoundError` (the by-hand copy: `ModuleNotFoundError: No module named 'analyze.tracking_section'` surfaced through the copy test's assertion). **Review fix round (Opus review, items 1-10):** the static scan resolves relative imports against the file's own package, matches `module:attr` and `.py`-less and backslash path strings, folds `'a.' + 'b'`, flags Attribute chains and `import_module('.x', 'pkg')`, and counts as module-level any import not inside a function or lambda (try/if/class bodies); bite cases in `tests/test_guards_bite.py` (`TRACKING_REACHES`, `TRACKING_IMPORTS_AT_MODULE_LEVEL`, one clean case), and the docstring says a name built at run time is undecidable and left to the app tests. The blocker is no longer bypassed: `_forget_the_feature` delattrs every owned module off its parent package, `_Deleted.tried` records each lookup and the blocked case asserts `blocker.tried == []` (which also covers the projector swallow noted above); `test_the_blocker_is_not_bypassed_by_a_module_an_earlier_test_imported` pins it. `tests/_track_section.py::require_section` skips only when `find_spec('analyze.tracking_section')` is None, so a typo'd inner import fails (6 failed + 6 errors, none skipped). Surviving tests that failed in the deleted copy are fixed: rosters made conditional through `tests/_track_build.keep` / `in_this_build` (page, save-menu, export-menu, properties, rail, surface-depth, help-topics, pixel-budget, delete-layer EXEMPT, timepoint, job-edit, row-cache, spec pages), the menu-button case moved to `tests/test_tracking_menu_button_draws_one_arrow.py`, the L10 bite cases to `tests/test_tracking_edit_path_guard_bites.py`; `TESTS_THAT_NAME_THE_FEATURE` plus a fast check that a surviving test or helper names the feature only if rostered. The copy test is `test_a_tree_with_the_feature_deleted_runs_the_app_the_form_the_tools_and_every_surviving_test_that_could_name_it`: it runs every surviving fast file that mentions the feature plus the guard family and spec-walk guards, parses the copy's pytest summary for exact passed and skipped counts, and accepts only the missing-section skip and two environmental ones (torch, geff, band-sheet). Last run: 2228 passed, 35 skipped, 0 failed. The form check applies the tracked settings before collecting, with a present-build control showing `--track`. `ALLOWED_REACHES` is keyed by enclosing function with a reason each and has a liveness test. Weak assertions strengthened (`track_file_names` by value, exact page list, `current_page`). Harness: `pytest.mark.timeout(1800)`, `dist`/`build` skipped in the copy, `PYTEST_XDIST_WORKER` and `PYTEST_CURRENT_TEST` scrubbed from the child env. Two failures that predate J14 were fixed because the copy exposed them: `test_remote_runner` required-files list lacked `pipeline/pipeline_info_schema.py`, and `pipeline/tracking_launch.py::remove_well_files` had no EXEMPT entry in the delete-layer guard (D2's file, entry added in the test only). Break-it edits, each an AssertionError and reverted: relative-import resolution off (4 bite cases); delattr loop off (the bypass test's outcomes); lazy flag forced (4 module-level cases); typo'd inner import in the section (fails, not skips); an extra registry function importing `review.data.track_join` (`registry.py:390: review.data.track_join (import in _extra_reach)` named); `tracking_section_mixin` always `NoTrackingSection` (`assert True is False` on the stand-in flag); the `PLOT_TAB_VIEWS` `keep` line removed (copy test fails, 4 failed in the copy). Known and not J14's: `tests/test_tracking_edit_path.py` fails on `pipeline/tracking_launch.py:100` (`remove_well_files` names `_edits.json`), unchanged by this branch. Not done: no frozen build was made, so the spec was checked by `compute_exclusions` and the manifest floor, not by PyInstaller; ARCHITECTURE and README are G1 and G2's. |
| J1 | `review/features/tracking/` package and its descriptor in the Assays group; the page builds through the real registry hook | done | `review/features/tracking/` (`state.py`, `controls.py`, `collect.py`, `controller.py`, `tab_view.py`, `view_state_io.py`, `_style_facets.py`, `cell_scope_compute.py`), the descriptor in `review/features/registry.py` between Nanowells and smFISH, and `review/core/group_names.py` (`named_groups`, `well_names`, `_with_well`, `_untaken` moved from the Nanowells controller, bodies unchanged). Proved by `tests/test_tracking_page.py` (39 tests; the page is built by `build_page`, which calls the registry's own `build`): `test_the_descriptor_is_the_one_the_row_lists`, `test_the_page_is_built_by_the_registry_and_registers_what_the_row_names`, `test_choosing_a_view_tab_writes_the_view_and_shows_the_table_or_the_card`, `test_a_plate_opened_without_its_rows_reads_no_well_s_tracks_and_neither_does_the_hook` (the spy on `load_well_tracks` sees nothing from the load or the hook and exactly the selected well when the page first needs it), `test_building_the_page_and_the_dataset_hook_add_no_read_to_an_eagerly_opened_plate`, `test_a_dataset_load_starts_the_settings_again_and_keeps_the_slice_object`, `test_a_collection_started_for_the_old_dataset_is_dropped_when_it_lands`, `test_a_second_dataset_frees_the_first_one_s_tracks_but_keeps_its_own` (C3 assertion 12), `test_the_hook_says_which_wells_are_out_of_date_once_and_on_the_window_thread`, `test_activating_collects_the_selected_wells_and_a_hidden_page_collects_nothing`, the empty-state tests (no record, reading, no wells, stale, stale beside untracked, untracked, three wells and `And 2 more.`, usable, a well being read), `test_well_status_of_each_kind` and the state and Saved Plot round-trip tests; `tests/test_tracking_cell_scope.py` (`required_columns == ("track_id",)`, `timepoints == ()`, `A02` untracked leaves `(("A01", "A01"), ("B01", "B01"))`); `tests/test_tracking_groups.py` (`nanowell.controller.named_groups is review.core.group_names.named_groups`, and the other three). Break-it edits watched failing: the hook reading every well (`assert ['A01', 'A02', 'B01'] == []`), `clear_memo()` without the folder to keep and the call removed (the memo set differs), `report_unreported` removed (the toast list is empty), `state.request` not raised by the hook (`assert 0 > 0`, and the stale result lands), the stale case returning `None` (title `None of the selected wells has tracks`), the stack never showing the table, the card's figure not registered (`AssertionError: _tr_fig`), `timepoints=(0.0,)` in the scope (`(0.0,) == ()`); raising inside `build_tracking_tab` fails every page test with the `RuntimeError` itself, because `build_page` calls the builder directly. **Review round (the fixes after the first commit):** the descriptor declares no `services=` (they land with K5, §4's table, K5's spec), `_tr_card` is in `review/core/plot_card_actions.py::_CARDS` (`("_tr_card", "tracking.png")`), `_tr_fig` has its `_EXPECTED_SECTIONS` entry in `tests/test_properties_follow_the_plot.py` (`Profile & format`, `Axes`, `Legend`, `Lines & markers`, `Grid`, `Limits & scale`, `Layout`), `colour_limits` is in `lacks` until J5 draws a colour bar (§4's table) (**carried test, landed with J5:** `colour_limits` moved to `has` and `"_tr_fig": "tracking"` added to `tests/test_colour_limits.py::_FEATURE_OF`; `test_the_row_is_offered_exactly_where_a_colour_bar_is_drawn` passes with it and fails with the facet moved back), the Table view's `log_axes` and `colour_limits` reason is `The Table view draws no figure.`. `tests/test_tracking_page_app.py::test_choosing_the_tracking_page_builds_it_and_logs_no_builder_error` builds the page in a real `ReviewApp` the way a person does (`setCurrentByName("Tracking")`, since the startup drain skips `lazy_only` pages) and fails with `assert ["Deferred build for 'Tracking' failed"] == []` when the builder raises. `test_a_well_with_one_tracked_field_and_one_stale_is_usable` (stale tested before usable gives `('stale', …) == ('usable', '')`). The no-rows test now drives the loader's own `_open_wells` over a one-kilobyte row-cache budget and spies `load_well_tracks` and `track_join.load_for` (reads only for the two wells whose rows were read, none for `B01`, none from the hook). `test_record_wells_lists_the_directory_and_reads_nothing` spies `load_well_tracks`, `Path.read_text` and the memo (a `record_wells` that loads each well fails on `['A01', 'B01'] == []`); `test_record_wells_are_in_plate_order_with_a_name_it_cannot_read_last` (plate order, a name that is no well last; without the key it fails at index 3, `'A_extra' != 'B02'`). `cell_scope` reads `state.data`'s statuses and loads only a well the page has not collected (`test_a_well_the_page_has_already_judged_is_not_read_again_for_the_scope`; with the statuses ignored it fails on `['A01', 'A02', 'B01'] == []`). The "Reading tracks…" case is kept, because J3's spec has it (`EmptyReason("Reading tracks…", busy=True)`); its two tests fail on the value, not a KeyError, when the branch is removed. **Not written here, and why:** the drawn-line assertion (`track:A01:1`, y 101 to 211) needs the Traces view, so it lands with J4; the row's claim that `test_app_smoke.py::test_no_tab_builder_raised_while_draining` covers the page is wrong, because that test drains only the pages that are not `lazy_only` and passes with a builder that raises, so the registry-built page test above is the coverage; a dataset load of a plate whose rows are read calls `load_well_tracks` once per well through the projector (C3), so the "no well" assertion is made on the hook and on a plate opened without its rows. Stubs for later rows: `collect_wells` returns each well's status only (J3, J4), `tr_redraw` draws nothing, the band has no controls (`SPECS` is empty), the Table is an empty `QTableWidget`, `export_track_table` says there is no table yet (J8), no click is wired (J10), and `tracking.show_track` and `tracking.track_of` are not declared at all (K5 declares them with their functions). Roster entries made early because their guards fail without them: `_FEATURE_STATE_OWNERS`, `_FIG_PREF_KEY_MAP`, `_FIGURE_OWNING_FEATURES`, the Properties scope map in `review/features/export/style.py`, `_CARDS` in `review/core/plot_card_actions.py`, `_EXPECTED_SECTIONS` in `tests/test_properties_follow_the_plot.py`, and the page lists of `tests/test_rail_nav_groups.py` and `tests/test_surface_depth.py` (J2 keeps the rest) **Carried test, landed:** the drawn-line test (`track:A01:1`, y 101 to 211) landed with J4 in `tests/test_tracking_page.py::test_the_page_draws_track_one_as_a_line_of_its_twelve_values` |
| J2 | Every roster a page with a figure, a state slice and a spec module joins carries Tracking, with the exact entry, or a written exemption | done | `tests/test_tracking_is_wired_everywhere.py`: `test_every_roster_carries_the_tracking_page_with_the_exact_entry` (name and slice from the registry descriptor, widget keys read from `tab_view.py`; nine production rosters, each failure naming the roster), `test_the_full_profile_has_a_tracking_entry_that_names_the_page_s_files_and_tests`, `test_the_readme_has_the_one_heading_the_help_topic_names`. Already present from J1: `_FEATURE_STATE_OWNERS`, `_FIG_PREF_KEY_MAP`, `_CARDS`, `_FIGURE_OWNING_FEATURES`, the Properties scope mapping in `features/export/style.py`, and the expected listings of `test_rail_nav_groups.py` and `test_surface_depth.py::PAGES`. Added here: `_EXTRA_REP_MIRROR_TABS`, `_GROUP_EDIT_FOLLOWERS`, `SECTION_BY_PAGE`, `README_SECTION_FEATURES`, the `Tracking` entry of `profiles/full.toml` (only paths that exist), and the rows of `test_a_page_has_the_three_fixed_actions`, `test_plot_save_menu`, `test_export_menu_acts_on_its_own_card`, `test_labels_are_sentence_case`, `test_rail_sections_are_declared`, `test_properties_panel_redraws`, `tests/visual/render_views.py` (`27-tracking`), and the written reason at `test_review_bands_fit_one_row`'s list. The heading is `### Cell tracking` and the help topic maps to it, as G1 and J2's table now both say. Break-it edits watched failing: the `_CARDS` entry deleted (`AssertionError: review.core.plot_card_actions._CARDS holds False, not True`); the README mapping deleted from `README_SECTION_FEATURES` (`... holds None, not 'Tracking'`); the heading renamed (`test_help_topics`: `SECTION_BY_PAGE['Tracking']: 'Cell tracking'`). Not done, and why: the `SPEC_PAGES` entry for `review.features.tracking.controls`. `controls.py` holds `SPECS = ()` and builds no `ControlSpec`, so `test_every_spec_module_is_walked` fails with `listed but gone: ['review.features.tracking.controls']` for an entry in `SPEC_PAGES` or in `WALK_EXEMPT`; the entry (with its page, views and quiet helpers) joins in J4's commit, the first row that makes a `ControlSpec` there (§4's table, J4's spec). Rows of J14 (`test_feature_removal`, `test_feature_profile`) are not touched **Carried test, landed:** the `SPEC_PAGES` entry for `review.features.tracking.controls` landed with J4 in `tests/_spec_pages.py` |
| J3 | Untracked, stale and partly tracked datasets: the page says which, and a figure names the wells it could not include | done | `review/features/tracking/caption_compute.py` (`coverage`, `notice_lead`, `notice_text`, `wells_clause`, `partial_caption`, `group_label_line`) and `controller.page_coverage` / `_refresh_notice`, run by `tr_redraw`. The empty-state cases 1 to 5 and `well_status` were written in J1 and stay proved by `tests/test_tracking_page.py` (`test_a_well_whose_tracks_are_stale_gets_the_out_of_date_state_and_no_figure`, `test_a_stale_well_beside_an_untracked_one_is_not_the_out_of_date_state`, `test_no_selected_well_usable_names_the_tracked_wells_and_each_selected_one_s_reason`, `test_well_status_of_each_kind`). `tests/test_tracking_states.py` (11 tests): the notice lead singular and plural, five wells then `And 2 more.`, the caption line `1 of 3 selected wells are not drawn: B01 (tracking failed (out of memory)).`, a group clause only for a group drawn from some but not all of its wells (and `<a> of <b> wells` for the label), the status clause `2 of 3 selected wells in 3 groups`, and, through `build_page` with `failed=("B01",)`, the notice's severity, absent button, lead and text, hidden before a collection, with every well drawn, with none drawn, and while a selected well is still being read (`page_coverage` is `None`, so a well not yet read is never reported as having no tracks). Break-it edits watched failing: `partial_caption` returning `None` (`assert None == '1 of 3 selected wells are not drawn: B01 (…)'`), the notice shown whenever a well is left out (`test_the_notice_follows_the_selection`, `assert False` on `isHidden()`), `tr_redraw` not refreshing the notice (`assert not True`), the group clause for a group with none drawn (`… B01 is drawn from 0 of its 1 wells.`), lead always `have`, the five-well cut at four. **Not written here:** three assertions about a drawn figure (its first caption text exactly `1 of 3 selected wells are not drawn: B01 (tracking failed (out of memory)).`, `_tr_status` starting `2 of 3 selected wells in 3 groups`, and no line's `gid` naming `B01`), and the break-it that drops the caption's warning line, need the Traces view: they land with J4 (§4's table, J4's spec). The status line, the figure's caption line and the group label are built here as functions and drawn by J4 to J9 and J11, so J3 itself sets only the notice **Carried test, landed:** the drawn-figure test landed with J4 as `tests/test_tracking_states.py::test_the_drawn_figure_names_the_well_it_left_out_first` |
| J4 | Traces view | done | `review/features/tracking/traces_compute.py` (`collect_traces`, `selection_totals`), `renderer.py` (`draw_traces`, `Hit`), `time_compute.py`, `controls.py` (the first `ControlSpec`s and `TrackingStore`/`chosen`), `caption_compute.py` (`traces_caption`, `traces_status`, `panel_sub`), `collect.collect_wells(ctx, wells, column)` completed (it was status-only; J4's spec needs it), `controller` (`_draw_traces`, `refresh_status`, `state.summary`). Proved by `tests/test_tracking_traces.py` (the pure cases of the spec on a shuffled cells frame, counts, sampling, since-birth mean threshold, group mean and SD, captions, the page's four `gid`s and status text, collect-versus-redraw) and the carried tests: J1's `track:A01:1` y 101 to 211 in `test_tracking_page.py`, J3's drawn caption/status/gid test in `test_tracking_states.py`, J2's `SPEC_PAGES` entry in `tests/_spec_pages.py`. Break-it edits watched failing: the caption's warning line dropped (`'All 44 tracks drawn.' == '1 of 3 selec…'`), the track's first frame-order row taken as birth (`[3.0, 2.5, 2.0, 3.5] == [2.0, 2.5, 3.0, 3.5]`), a one-frame track counted as short (`(4, 0, 5) == (4, 1, 4)`), a mean at one track in since-birth (`8 == 0`), SD with ddof 0, the line gid renamed (`KeyError: 'track:A01:1'`), the summary never set (`'' == '1 well in 1 …'`), the `SPEC_PAGES` entry removed (`neither walked nor exempt`). Fix round after review: a movie with no interval is drawn in frames (`Frame` / `Frames since birth`, `12 frames`, the shortest-track box in frames); the caption follows the Display switches (no "Thin lines" or band clause for a mark that is off, and "No track is drawn." in place of "All 0 tracks drawn."); the status line is emptied on every early return; a deselected well leaves the figure at once; since-birth group means match wells on the integer step the means were binned by, not on a clock that differs by seconds; only `refresh_status` writes the status label (`test_only_refresh_status_writes_the_status_line`); every control other than Channel and Property redraws without reading the wells; the caption wraps by the figure's width (a 432 px phone). The cursor is K5's: `draw_traces` accepts `cursor_x` and draws nothing until K5. On a phone the panels stack, one under another (DESIGN.md section 3.1), which is J12's to measure. Open caption choices, to be decided by the owner: a group of one well says "One well: no spread." and a band over one to three wells says "Band: ± SD across wells; one well: no spread." (the sentence as written for n = 1 to 3 wells). New mutations watched failing with the test named: Panels ignored (`test_the_panels_control_puts_every_group_in_one_panel_or_one_each`), band drawn regardless of its switch (`test_the_band_is_drawn_for_a_group_of_several_wells_and_only_while_it_is_on`), well means regardless (`test_the_well_means_switch_removes_the_well_means_and_nothing_else`), single tracks regardless, `set.intersection` to `set.union` (`test_a_group_mean_exists_only_where_every_well_has_one`), excluded checked before short (`test_a_track_that_is_short_and_excluded_is_counted_as_short`), wells matched on x (`test_wells_on_a_real_clock_are_averaged_at_the_same_step_not_the_same_second`), the arange `float` TypeError (`test_a_movie_with_no_interval_is_drawn_in_frames`), the caption wrapped at 120 characters (`test_the_caption_wraps_to_the_figure_it_is_drawn_in`), the status kept on the empty state | **Length rule (owner decision, §7 "Length in steps"):** the *Shortest track* filter counts frames seen, `steps + 1` (`time_compute.frames_seen`), as a cell cycle's `cycle_frames` does; `traces_compute._kind` and `motility_compute.kept_tracks` use it (so *Shortest track for displacement* does too). Proved by `tests/test_tracking_traces.py::test_a_track_and_a_cycle_seen_in_the_same_frames_have_one_length_and_one_verdict_at_the_boundary` (track 6 and its cycle are four frames, `span` and `cycle` both 2.0 h; box 3 and 4 keep the track and the cycle, 5 leaves out both, in Traces, Motility and Divisions). Mutation watched failing: `frames_seen` returning `steps` fails that test (`AssertionError` at box 4) and the default-box, box-in-hours and motility tests that pin which tracks are kept. Existing tests that pinned the old rule were moved by one frame (explicit `4` became `5`, the box's `3.0 h` became `3.5 h`) because they were about which tracks a box keeps, not about the one-fewer count.
| J5 | Lineage view | done | `review/features/tracking/lineage_compute.py` (`layout_lineage`, `LineageLayout`, `branch_values`, `branch_timepoints`, `colour_range`, `lineage_entries`, `choose_entry`, `lineage_caption`, `lineage_status`), `_lineage_reads.py` (the control's options and value), `_lineage_page.py` (`plan_lineage`: the subject, layout, values, range, words and height of one drawing), `renderer.py` (`draw_lineage`, `LineageLabels`, `figure_height`, `PITCH_IN`), `controller.py` (`_draw_lineage`, `_fit_height`), `controls.py` (`LINEAGE_SPECS`: `Lineage` and `Color by`; Channel and Property are visible in both views; the store parses the `Lineage` choice), `_style_facets.py` (`colour_limits` moved from `lacks` to `has`, withheld from the Traces, Divisions, Motility and Table views) and `tests/test_colour_limits.py::_FEATURE_OF` (`"_tr_fig": "tracking"`). Proved by `tests/test_tracking_lineage.py` (24 tests): the pure values of the spec on `A01` field `001` (`test_leaves_take_consecutive_rows_in_a_depth_first_walk_and_a_fork_sits_between_its_daughters`: `leaf_order == [8, 9, 7]`, y of 8, 9, 6, 7, 2 = 0, 1, 0.5, 2, 1.25, branch 6 from x 2.0 to 3.5, the two verticals and the horizontal, `generations == 3`, `divisions == 2`, `ends == {"present_at_end": 3}`), `test_the_branch_values_are_the_cells_values_in_timepoint_order_whatever_the_row_order` (`[143, 153, 163, 173]` from a shuffled frame), `test_the_colour_range_is_the_second_to_the_ninety_eighth_percentile_of_what_is_present` (`(3.0, 99.0)`), the exact caption (`test_the_caption_says_what_the_lineage_holds_how_it_ends_and_what_the_colour_means`), the list order (`test_lineages_are_listed_largest_first_ties_by_well_order_then_root`, on two wells), the subject rule, the tracks with no included cell (`test_a_track_with_no_included_cell_keeps_its_place_and_is_left_out_of_every_count`), a root of a later generation, and the page: with no focus the drawn subject is root 2 and the figure has five artists whose `gid` is `branch:A01:<id>` (`test_with_no_focus_the_view_draws_the_largest_lineage_one_artist_per_branch`, which also reads the hits, the title, the x label and the status line), the focused track choosing its lineage until one is chosen from the list, the colored strips (`[148.0, 158.0, 168.0]` for track 6, one shared norm over the lineage's 2nd and 98th percentile, one color bar, Properties' `_apply_colour_limits` moving every branch), `Color by` None (no array, no color bar, no sentence), a one-cell branch drawn as a dot, the end marks (and that the style pass leaves them alone), the card pinned to the figure's height and let go on leaving the view, and that only Channel and Property collect again. The §4 carried test is landed: `colour_limits` is in `has` (`tests/test_colour_limits.py::test_the_row_is_offered_exactly_where_a_colour_bar_is_drawn`, which fails when the facet is moved back). Break-it edits watched failing: daughters walked in descending id order (the leaf order and y assertions), the fork at the daughters' x0 (the connector assertion), the range over min and max, lineages not largest first, the focus not used to choose, excluded tracks counted, generations not offset by the root's (failed only after a hand-built table with a root of generation 2 was added, because the fixture's root is generation 0), leaf ends counted over every track, `Color by` None still coloring, strips colored by the earlier cell only, one norm per branch, the end marks restyled, the card never let go, the facet moved back, Channel hidden in this view, the store not parsing the lineage choice, the status always naming the focused track. **Carried to J10:** the artist `focus:A01:6` in the Lineage view after a click on track 6 (the highlight is drawn here, as rails above and below the branch over a dark casing and a bold id, and has no test of its own until the click exists). **Choices:** the band's order is Channel, Property, Time axis, Tracks, Shortest track, Lineage, Color by (the Traces controls are hidden in this view); the figure's top and bottom margins are in inches so the row pitch is 0.32 in at any height, with a chrome of 2.6 in, the page's 6.4 in as the base, and the card's minimum height pinned through `PlotCard.pinFigureHeight`; the first leaf is the top row; `Of the focused track` with no track focused (or one in no listed lineage) draws the largest lineage and the status line then reads `Lineage <root> in <WELL> · Click a branch to open that track`, not `The lineage of the focused track`; a lineage none of whose tracks has an included cell is not listed, and a track with none is drawn grey and counted nowhere (tracks, generations, divisions, ends); a branch is colored by the mean of each pair of neighbouring cells, grey where either is missing; the sentences `Lineage …` and `Color runs over…` are in `lineage_compute.py` and not in `caption_compute.py`, to keep the two views' additions apart; the figure has no y axis. **Review round.** The spec's user-visible text in §9.7 (`Color by`, the `Color runs over…` sentence) now says "color" and is what ships. Changed: a branch is one segment per cell, from half a step before the cell to half a step after it (`LineageLayout.step`, the median distance between timepoints), colored by that cell's own value, so an excluded cell greys only its own segment (`test_an_excluded_cell_greys_its_own_segment_and_no_other`, which reads the segment's color and fails with `cmap.set_bad` removed); a branch is 5 pt wide; the color bar is made in its own room in inches (`BAR_ROOM_IN`) and is headed by the measurement, not labelled at its side; the legend takes as many rows as keep it inside the figure and the top margin grows with them (`test_the_legend_and_the_color_bar_stay_inside_a_432_pixel_figure`, the renderer alone at 432 px with the focus on and `Before a gap`); the card's height is the canvas's minimum height in logical pixels, the figure's dpi divided by the device pixel ratio (`test_the_pin_is_in_logical_pixels_on_a_screen_with_a_device_pixel_ratio`), and every path that draws nothing lets it go (`test_a_view_with_nothing_to_draw_lets_the_pinned_card_go`); when Properties holds color limits the caption states them, `Color runs over <low> to <high>, the limits set in Properties.`, with an end left blank keeping the percentile and a pair that is no range ignored as the style pass ignores it (`test_a_typed_color_limit_is_drawn_and_is_what_the_caption_says`, through `figure_prefs`); the focused branch's name is `<WELL> · #<track_id>` in `theme.Colors.focused_cell`, bold (drawn here; its test lands with J10); the band's order is `Lineage`, `Channel`, `Property`, then the Traces view's controls, then `Color by`, and the Lineage view shows `Lineage`, `Channel`, `Property`, `Color by`. Tests added on realistic and hand-built data: the default dataset's second field (`11 in A01`, the `end:before_gap` mark, the `Before a gap` legend entry and the title naming field 002), a table whose two daughters start at different timepoints and whose internal fork and deepest leaf are excluded, a focus in another well drawing no rails. Break-it edits watched failing for each of these. **Where the code and the sentences live, which the file table of §9.7 does not say:** the Lineage sentences are in `lineage_compute.py` (`lineage_caption`, `colour_sentence`, `lineage_status`), the chosen lineage and its words are planned in `_lineage_page.py` and the control's list and value are read in `_lineage_reads.py`. The `Focused track` legend entry is drawn only when a track of this lineage is focused, and a lineage none of whose tracks has an included cell is not listed. |
| J6 | Divisions view, with *n* complete of *m* born and the bias sentence | done | `review/features/tracking/divisions_compute.py` (`cycles`, `well_cycle_median`, `fraction_divided`, `divisions_over_time`, `group_value`, `group_curve`, `collect_divisions`), `renderer.py` (`draw_divisions`, `DivisionsLabels`), `caption_compute.py` (`divisions_caption`, `divisions_status`, `cycle_note`, `fraction_note`), `controls.py` (the `min_cycle_steps` steps box, `Shortest cycle counted (h)`), `_page_reads.py` (`min_cycle_steps`), `controller._draw_divisions`. Proved by `tests/test_tracking_divisions.py` (22 tests: the spec's cases on the J13 dataset, hand-made `WellData` for three-complete-of-four and for the well being the unit, the page built through `build_page` reading back each artist's `gid`, tick labels, caption and status, and the shortest-cycle box driven as a widget). Choices: a cycle's length is `cycle_frames` times the interval, so the dataset's cycle is 2.0 h and not the 1.5 h the spec's test line says (4 frames, H4's "N consecutive frames count as N intervals"; 1.5 is last index minus first and the same row says a length is never that); the box's label ends in its unit as every steps box's does; `One well: no spread.` is appended when any drawn group has one usable well; `group_curve` matches wells by timepoint position (the clock's hours differ by seconds from well to well); `divisions_over_time` counts every dividing track, born or starting, over the starting cells; the small points come back as `Hit`s (one vertex, the cycle's first timepoint) for row J10's picking, whose test lands with J10; the column notes are broken to two lines in the figure (`10 complete` / `of 10 born`). No part of J6 needed J10's focus functions or J5. Review fix round: the counts are `pipeline.track_tables.cycle_counts` (H3: nothing else counts cycles) and a length is `units_compute.to_display(...)["cycle"]` (H4), with the hours dropped in frames mode; the y label is H4's `Cell cycle (h)` / `Cell cycle (frames)`; `One well: no spread.` keys on the drawn groups' `n == 1` in either panel (`DivisionsData.one_well`), so a group of two usable wells with one complete cycle says it; `divisions_over_time` returns the timepoint tokens and `group_curve` keeps only the tokens every well has. **Owner decisions** (each is a choice made here, not one the spec made): (1) the cycle's y label is H4's `Cell cycle (h)`, which DESIGN §3.3 words `Cell-cycle length (h)`; the panel title still reads `Cell-cycle length`. (2) `n_short` compares the table's `cycle_frames` with `min_cycle_steps`, not the `steps` column, which is `span_frames − 1`: the two differ by one (a four-frame cycle has `steps` 3), and J4's *Shortest track* filter used to count one fewer and now counts frames spanned too (§7, "Length in steps"); the filter and the shown length use `cycle_frames`, so a cycle of exactly the box's value is kept. (3) The column notes are two lines in the figure (`10 complete` / `of 10 born`), where DESIGN §3.3 writes one, to keep neighbouring columns from overlapping at 8 inches. (4) `divisions_over_time` counts the divisions of every dividing track, including `appeared` and `after_gap` ones, over the starting cells, so a curve can pass 1. Break-it edits watched failing, each an `AssertionError` (first round): a first-frame track that divides counted complete (`2 == 1`), an empty median of 0 (`0.0 is None`), the filter applied before `n_complete` is counted (the caption reads `0 of 4`), a length of last minus first (`1.5 == 2.0`), the bias sentence at exactly half, the group fraction pooled (`pooled cells would give 3/22`), divisions counted only for starting cells, the group curve's x taken from the first well, a well with no cycle drawn as a point at 0, a zero SD for one well (a whisker), the box collecting again, the box writing hours as steps, a short cycle not counted as short; and in the fix round: the group curve, `n_born` or `starting` from the first well only, `one_well` keyed on the number of usable wells, the group curve matched by position, the no-start line dropped, frames mode keeping the hours, the axis label always in hours, `n_complete` counted by fate instead of `cycle_counts` |
| J7 | Motility view | done | `review/features/tracking/motility_compute.py` (`collect_motility`, `track_speeds`, `track_straightness`, `counted_steps`, `well_msd`, `paths`, `effective_lag`, `page_units`), `_motility_page.py` (`plan_motility`), `renderer.draw_motility`, `caption_compute.motility_caption` / `motility_status` / `lag_note`, the two new boxes `msd_min_steps` and `max_lag_steps` and the shared `min_steps` box in `controls.py`, `controller._draw_motility`, and `traces_compute.sample_keys` (extracted from `collect_traces`, behaviour unchanged, so Motility samples its paths as Traces samples its lines). Proved by `tests/test_tracking_motility.py` (30 tests, each guarded behaviour seen red under a mutation): the J13 well's speeds, straightness, displacement and a path, a daughter that does not carry its mother's jump, a step across a skipped timepoint, an excluded cell, a group's value as the mean of its wells' medians, a lag capped at half the movie, a group curve matched on the lags every well has, the one-well clause keyed on the drawn value's n, units that are page-wide (px when one well has no pixel size, frames when one well has no interval), path sampling and the focus path, the hits, the height pinned in logical pixels and released when nothing is drawn, a record that did not correct drift, the boxes in hours as steps without re-collecting, and the page built by the real `build_page`. Choices the spec is silent on: a well with no speed shows the words "no speed" / "no straightness" in its column, not a point at 0; `Shortest track` is the one spec shared with Traces; the Longest-lag box's minimum is one frame in its unit and the compute clamps to at least 1; the lag sentence is its own caption line and X is the shortest lag drawn across wells; a zero "shorter than X left out" clause is omitted; the all-paths variant adds "Positions are not drift-corrected." only when they are not; "No path is drawn." when no track is kept; the bar line's n is the group's well count, or "low to high" when groups differ; units are page-wide; the focus is drawn in the paths panel only; a one-cell kept track is a one-vertex path and counts in "N of M paths"; the column panels stack under 7.5 in (J12 owns the phone tests). Fix round after review, each following DESIGN or §7 and pinned in `tests/test_tracking_motility.py`: below 7.5 in the path panels are one column of squares sized to their equal-aspect box (a path panel is never wider than 3.2 in), and every text of the figure is inside it at 432 px and at 1000 px with three 20-character group names and no two texts touch; `_column_label` wraps the group name to the column (Divisions shares it), the Displacement end labels are wrapped, kept inside the axes and spread apart, and its note sits clear of them; a well with no displacement is named in the panel ("<WELL>: no displacement") and a group curve made from fewer wells says "mean of k of n wells"; the focused track is drawn last in the focus colour in the Speed and Straightness panels too; a path starts at its first included cell; the lag sentence says "drawn to a lag of X" only when every well reached X, else "drawn up to a lag of <max>; shorter in k wells whose movies are shorter"; the bar line's n is the number of wells the bars are made from; a one-cell path or a one-cell piece of a broken path is drawn as a mark; the boxes' unit follows the figure's rule (hours only when every usable well has hours, in `TrackingReads.interval_hours`); a track whose `steps` is not known is neither kept nor counted as shorter than the box. |
| J8 | Table view, its filters, and Share ▸ Save track table… | done | `review/features/tracking/table_compute.py` (`table_rows`, `page_units`, `status_text`; Qt-free), `table_view.py` (the `QTableWidget`: whole-row selection, a `QTableWidgetItem` subclass that sorts by a number kept under `Qt.UserRole` while it shows its formatted text, the user's sort kept when the rows are made again, `sync_selection` with the table's signals blocked), `_table_page.py` (`plan_table`, the one place the page asks which tracks the table holds, for the view and for the file), the three specs in `controls.py` (`table_start`, `table_fate`, `table_search`, registered `_tr_table_start_cb`, `_tr_table_fate_cb`, `_tr_table_search`; Search writes on each edit), `TABLE_STARTS` and `TABLE_FATES` in `state.py` (`from_config` takes only a value its combo can show), `controller._draw_table` and `controller.export_track_table` (through `review.core.csv_export.write_csv_rows(ctx, "tracks", …)`), and the real table built in `tab_view.py`. Proved by `tests/test_tracking_table.py` (22 tests): `test_a_track_is_a_row_under_the_header_of_the_units_the_page_uses` (nine rows, the header, track 6 `["A01", "001", "6", "2", "2", "1", "2.0", "3.5", "4", "born", "divided", "2.0", "0.00", "0.0", "0.0", ""]`), `test_a_value_that_was_not_computed_is_an_empty_cell_and_never_a_zero` (track 5), `test_a_cycle_is_its_frames_times_the_interval_and_not_the_hours_between_its_first_and_last_cell`, the start, fate and search tests (`born` keeps 6, 7, 8, 9; `a01` keeps nine; `7` keeps track 7), `test_a_track_with_an_excluded_cell_keeps_its_row_without_the_numbers_the_exclusion_spoils`, `test_two_fields_and_a_gap_are_ordered_by_well_then_field_then_track_number`, `test_rows_are_ordered_by_well_field_and_track_whatever_order_the_tracks_were_read_in`, `test_no_interval_is_a_table_in_frames_and_a_pixel_size_one_in_micrometres`, `test_one_well_without_an_interval_puts_the_whole_table_in_frames`, `test_the_corrected_column_appears_only_when_a_track_holds_a_corrected_cell`, `test_the_status_line_counts_tracks_wells_and_one_frame_tracks`, and, through the real builder with the controls and the Share menu driven as a person does, `test_the_table_view_lists_the_nine_tracks_of_the_well_and_says_so`, `test_the_filters_are_controls_of_the_table_view_only_and_each_one_changes_the_rows`, `test_share_saves_the_table_as_the_view_lists_it_and_with_its_filters` (the written file's header and rows, four rows under `Born`, from the Traces view too), `test_share_says_so_and_opens_no_dialog_when_there_is_nothing_to_save`, `test_a_row_the_user_selects_focuses_its_track_once_and_a_focus_elsewhere_selects_its_row`, `test_the_focus_set_in_another_view_is_selected_in_the_table_when_it_is_opened`, `test_a_number_column_sorts_as_numbers_with_the_empty_cells_last_and_the_sort_survives_a_filter`, `test_the_status_line_and_the_table_are_emptied_when_the_empty_state_takes_the_page`, `test_the_table_keeps_its_own_width_on_a_phone_and_scrolls_sideways_inside_itself`. **Break-it edits watched failing (each an `AssertionError` that says what the row claims):** a missing value written as `0.00` (track 5's cells); the cycle made from the last minus the first hour (`('2.0', '3.5', '1.5') == ('2.0', '3.5', '2.0')`); the start filter ignored; the search case-sensitive; numeric cells sorted as text (track 18 after 9); the file written without the filters (nine rows under `Born`); the focused row not selected; net, path and straightness shown for a track with an excluded cell; speed gated on every cell being included again; hours or micrometres decided by "any" well in the helper, in the boxes' labels, in the captions and in the table's plan; the units taken from the first well only; the Corrected column always present; a picked row not focusing; the filtered status line counting `n_all`; rows not sorted; the sort not kept when the rows are made again; empty cells sorted first; frames written as hours; tracks with no included cell kept; the dialog opened with nothing the filters keep. Removing the table's signal block alone, or the page's `_pick_row` guard alone, passes, because each protects the same loop (a row selected by the page re-focusing its own track and resetting the frame to the first timepoint); removing both fails `test_the_focus_set_in_another_view_is_selected_in_the_table_when_it_is_opened`. **Choices the row is silent on, recorded:** (1) Track 6's `Cell cycle (h)` is `2.0`, not the `1.5` this row's test line gave: four frames at 0.5 h, and `1.5` is the last hour minus the first, which H4 forbids; `tests/test_tracking_divisions.py` says the same of the same cycle. (2) One header serves every well, so the units are the page's, and there is one definition of them for every view, `review/features/tracking/_units_page.py` (`hours_known`, `um_known`, `page_units`): hours only when every usable well has hours, micrometres only when every usable well has a pixel size, never "any"; a well's values use its own pixel size and interval when the page is in those units, and one well lacking an interval puts the whole view in frames. The Table, Motility (`motility_compute.page_units` is that function), the Traces and Divisions captions (`controller._hours_known`) and the boxes' labels (`TrackingReads.interval_hours`) all ask it, and `test_the_table_motility_the_captions_and_the_boxes_agree_on_the_units_of_a_mixed_selection` holds the four together. (3) `Net displacement`, `Path` and `Straightness` are written only for a track every one of whose cells is included, because the stored values count the steps of cells the page has since excluded; with one excluded they are empty. `Speed` is Motility's `motility_compute.track_speeds(well, 0)` converted through the same units, so a track with an excluded cell keeps the speed over the steps between its included cells (track 1 with a cell excluded: `4.00`), and a track with no counted step has none (`test_the_speed_is_motilitys_for_every_track_including_those_with_an_excluded_cell`). (4) The Corrected column is present when some track of the usable wells holds a cell a correction touched (the collected links always carry `track_edited`, false everywhere without corrections, so "present when the links carry it" would add a column to every table, against this row's own 16-column test). (5) In hours and micrometres times and lengths have one decimal and speed and straightness two; in frames a frame index and a cycle are whole numbers (`First (frame)` `4`, `Cell cycle (frames)` `4`). (6) `Frames` is `n_cells`; `Gen.` is `generation`; a track with no included cell is not counted in `n_all`. (7) `TrackTable` has three more fields than the row names, `n_wells`, `filtered` and `numeric`; the status line says `track` and `well` in the singular for one. (8) The search text is stripped of its spaces before it is matched; a filter value no combo offers is read as no filter. (9) Sort: an empty cell sorts after every number when ascending; the Table starts in the order the rows are made in with no sort indicator, and the user's column and order survive the rows being made again. (10) The Share action with no usable well says `There are no tracks to save: none of the selected wells has tracks that are read.`, and with filters that keep nothing `No track matches the Table's filters, so there is no track table to save.`, in each case with no dialog and no file. (11) Search uses `commit="change"` (each edit) and `extra["sample"]` for `test_every_spec_shows_its_state.py`. (12) J10's `set_focus` needs no call of its own to select the Table's row: it redraws the open view, and the Table's draw selects the focused track's row (`table_view.sync_selection`), as it does when the Table is opened with a focus already set; a click on a row focuses through `tab_view._pick_row` with the track's first timepoint. **Open user choices (the specification is silent, and the user may want them the other way):** (a) *Search* matches the well's text as the row says, so `1` keeps every row of `A01`, `A10` and every other well whose name contains a 1, as well as the tracks and lineages whose numbers do; (b) the *Corrected* column appears only when a track on the page holds a corrected cell, because the collected links always carry `track_edited` and so "present when the links carry it" would put the column on every table. **Review round, tests added:** each well converted with its own pixel size (`B01` at 0.5 µm/px gives `Path (µm)` 11.0, not `A01`'s 14.3) and one well with no pixel size putting every well in pixels; a track with an excluded cell keeps its `2.0` cycle; First and Last read the well's hours when recorded times are uneven; a corrected track shows the `Corrected` column with `yes` in the widget; the focused row is scrolled to in a table of ninety tracks; the sort survives a filter that drops rows; frames are whole numbers. Break-it edits watched failing: the page's pixel size for every well, the first available pixel size, the cycle gated on every cell being included, time as index times the interval, edited tracks never found, the sort reset on refill, frames and cycle written with a decimal. Removing `scrollToItem` alone passes, because `selectRow` already scrolls the row into view. The text columns are now found by header name, not position. **Not run here:** the every-page render test and `scripts/test.sh --ui` (J12 and the end of phase 2); the phone test covers the table widget alone, and the page-level phone test is J12's. |
| J9 | The well is the unit in every group statistic | done | `tests/test_tracking_well_is_the_unit.py` (14 tests, no new production code: the rule was already `divisions_compute.group_value` and `traces_compute._group_mean`). Every case keeps the row's two-well numbers and adds a third, skewed well, because two wells cannot tell a mean of wells from a median of wells. Traces on J13's dataset (`A02` with `B01`, `fovs=("001",)`, `min_steps=0`): the group mean at `x = 0` is 254.5, with the pooled 295.41 (measured from the tracks' own values at timepoint 0) and the three-well 204.5 asserted as the real alternatives; J13's three wells are symmetric (their mean and median always coincide), so a second Traces test uses hand-made wells reading 100, 200 and 600 over 1, 10 and 3 tracks (mean 300, median 200, pooled 278.57). Divisions: `X` 1 of 2 and `Y` 2 of 20 give 0.3, not 3/22; with `Z` 0 of 4 the mean is 0.2, the median 0.1, the pool 3/26; `group_value([1, 2, 6])` is 3.0. Motility: one track at 2 px a step and ten at mixed speeds (seven at 6, three at 20) give 4.0, not the pooled median 6.0 or the mean of means 6.1, and with a third well at 16 the mean of medians is 8.0 and their median 6.0; straightness 0.2 over one track and 1.0 over ten gives 0.6, not 1.0. An AST check over every module of `review/features/tracking/` through `parse_source` for `mean`, `median`, `nanmean`, `nanmedian`, `fmean`, `average`, `std`, `nanstd`, `stdev`, `percentile`, `nanpercentile`, `quantile` and `agg`, allowing only the functions in a roster with a written reason each, a liveness test that every roster entry still makes such a call (it dropped `_mean_over`, which uses `bincount`), and a bite test for each shape. `sum(...)/len(...)` is not decidable and is not covered. Break-it edits watched failing with an `AssertionError`: the Traces group mean as the median across wells, the Divisions `group_value` as a median, the Divisions fraction pooled, the Motility speed pooled and as a mean of means, the Motility straightness pooled, `np.mean` appended to `_motility_page.py` and to `renderer.py` |
| J10 | Picking: a click in any view focuses the track everywhere; focus and view state go into a Saved Plot and come back | done | **Built; the viewer items were built by row K1.** First part, built earlier: `controller.set_focus(ctx, well, track_id, *, timepoint=None)` (sets `state.focus` and `state.frame`, the given timepoint else the track's first timepoint token read from the collected per-track table, `None` when the well is not collected or has no such track, then `tr_redraw`), `controller.clear_focus(ctx)` (both `None`, redraw) and the private `_drop_focus`, which `tr_on_selection_changed` now calls when the focused well leaves the page's wells and which row K1 extends to close the viewer; `tr_on_dataset_loaded` clears the focus and the frame through `TrackingState.adopt`. Nothing is emitted on `ctx.bus` and `review.core.cell_focus` is untouched. Proved by `tests/test_tracking_focus.py` (8 tests): `test_set_focus_records_the_track_and_its_first_timepoint_and_draws_it_last` (focus `("A01", 6)`, frame `02h00m`, the line with `gid` `focus:A01:6` has y 143, 153, 163, 173), `test_set_focus_takes_the_given_timepoint_over_the_track_s_first`, `test_clear_focus_forgets_the_track_the_frame_and_the_drawing`, `test_focus_is_not_a_signal_on_the_bus_and_not_a_focused_cell` (the bus has exactly its five signals, a spy on each hears nothing, and no function of `review.core.cell_focus` is called), `test_changing_the_view_keeps_the_focus`, `test_set_focus_reads_the_first_timepoint_from_the_focused_well_not_another` (a second well's table differs), `test_selecting_wells_that_leave_the_focused_well_out_clears_the_focus_and_its_drawing` and `test_loading_a_dataset_clears_the_focus_and_the_frame`. Break-it edits watched failing, one test file each: `set_focus` without the redraw, the frame taken only from the argument, `_drop_focus` leaving the frame, the selection hook not dropping the focus, `clear_focus` without the redraw, `tr_on_dataset_loaded` without `adopt`, `set_view` clearing the focus. **Second part, built here.** *Picking:* `pick_compute.nearest_track(candidates, x, y, *, focus=None, radius=6.0)` (pixel distance to each candidate's nearest finite vertex, the radius inclusive, the focused candidate wins, else the nearest, ties by key; the returned timepoint is that vertex's), `controller.on_press(ctx, event)` (a left press on a non-Table view; builds the candidates as `[(hit.key, hit.ax.transData.transform(hit.xy_data), hit.timepoints) ...]` over `state.hits` at the click; a hit calls `set_focus(ctx, *key, timepoint=timepoint)`, a miss does nothing) connected in `tab_view.build_tracking_tab` as `card.canvas.mpl_connect("button_press_event", ...)`. Every draw function already returned hits (Traces, Lineage, Motility paths, the Divisions and Motility points); `test_every_view_that_draws_tracks_leaves_hits_a_press_can_pick` presses the first vertex of the first hit in each of the four figure views and watches the focus land. *Saved Plots:* `view_state_io.snapshot_tracking` and `apply_tracking` existed from J1; `apply_tracking` now also calls `controller.show_view` (formerly private `_show_view`, renamed) so that a restored Table view shows the table and not the figure, and `controller._forget_missing_focus`, called when a collection lands, clears a focus whose track the well's table does not hold and says `The saved track <WELL> · #<id> is not in this dataset's tracks.` through `ctx.notify.set_status`. **Table row selection (row J8 built it): verified against this spec, not rebuilt.** `table_view.build_table` reports a row the user selects through `on_pick`, `tab_view._pick_row` calls `set_focus` once, `_draw_table` calls `table_view.sync_selection` (signals blocked, so no second focus) and the view selects the focused track's row when opened; J8's `test_a_row_the_user_selects_focuses_its_track_once_and_a_focus_elsewhere_selects_its_row`, `test_the_focus_set_in_another_view_is_selected_in_the_table_when_it_is_opened` and `test_the_focused_row_is_scrolled_to_when_the_table_has_more_rows_than_it_shows` in `tests/test_tracking_table.py` meet the spec's "clicking the Table's row for track 7 gives `state.focus == ("A01", 7)`" (that test selects the row for track 7 and reads `("A01", 7)` and frame `02h00m`). Proved by 13 new tests in `tests/test_tracking_focus.py` (21 in the file): pure `test_a_click_within_six_pixels_of_a_vertex_picks_it_and_one_beyond_picks_nothing` (5 px picks, 6 px picks, 7 px is `None`, the nearest vertex's timepoint), `test_the_nearer_of_two_tracks_wins_and_the_focused_one_wins_over_a_nearer_neighbour` (2 px against 4 px, the farther when focused, a focus that is no candidate, a tie to the smaller key), `test_a_vertex_that_is_not_a_number_is_never_nearest`; the real click: `test_a_press_on_a_drawn_track_focuses_it_at_the_vertex_it_hit_and_every_view_shows_it` (a `MouseEvent("button_press_event", canvas, x, y, button=1)` at track 6's second vertex, found by `ax.transData.transform((2.5, 153))` on the axes of the hit keyed `("A01", 6)`, sent through `canvas.callbacks.process`; asserts `focus == ("A01", 6)`, `frame == "02h30m"`, and after switching to Lineage the artist `focus:A01:6` and the label `A01 · #6` bold in `theme.Colors.focused_cell`, the lineage titled `Lineage 2 · A01`), `test_a_press_far_from_every_line_or_with_another_button_changes_nothing` (a corner of the axes keeps the focus and frame; a right press on track 7 does nothing; a left press focuses it), `test_a_press_on_the_focused_track_keeps_the_focus_where_two_tracks_overlap` (a hit 1 px from the click beats track 6 at 2 px until track 6 is focused), `test_a_press_sends_nothing_over_the_bus`, `test_every_view_that_draws_tracks_leaves_hits_a_press_can_pick`; Saved Plots through the app's own save and restore: `test_a_saved_plot_restores_through_the_apps_own_save_and_restore` (`view_state.snapshot` to JSON, `restore`, `apply_pending_tab_state`: the view, focus, frame, `max_lines` and `show_band` return and the tab bar shows Motility), `test_a_saved_plot_block_round_trips_every_stored_field_through_json` (every stored field set to a non-default and asserted so), `test_a_snapshot_reads_only_the_state_so_a_page_that_was_never_built_can_be_saved`, `test_restoring_the_table_view_shows_the_table_not_the_figure`, `test_a_restored_focus_that_names_no_track_is_cleared_when_the_collection_lands_and_the_user_is_told` (focus `("A01", 99)` cleared with the sentence; a restored `("A01", 6)` stays and says nothing). Break-it edits watched failing: the focused-candidate preference dropped (the pure test and the overlap test), a miss clearing the focus (the corner press), the pixel transform left out of `on_press` (five press tests), the timepoint not passed (frame `02h00m` for `02h30m`), the button check removed (the right press), the radius made exclusive (the 6 px assertion), `focus` made a non-stored field (the Saved Plot tests and the dataset-load test), `_forget_missing_focus` not called (the notice test), `show_view` not called by `apply_tracking` (the Table restore test). **Still owed (the row stays `doing`), all of it row K1's because it names the viewer:** `set_focus`'s call to `show_viewer` on that track and timepoint and the revealing of the inspector only when the focused track changed; `clear_focus` and `_drop_focus` closing the viewer (so that every way the focus is lost closes it); the test that the widget registered as `_tr_viewer` reports `focused_track() == ("A01", 6)` after the click; the selection test's "and the viewer is closed"; the viewer's *Clear focus* button. No K1 code existed on this row's base. **Choices:** `snapshot_tracking` returns the page's configuration (`state.to_config()`) and not `{"tracking": ...}` as the spec writes it, because `view_state._snapshot_tabs` already stores a feature's block under its own name (`tabs["Tracking"]`) and every other feature's `snapshot_*` returns its block flat; wrapping it would nest the name twice; `apply_tracking` correspondingly takes the flat block. The restored-focus check judges only a well whose tracks were read (a usable status), so a focus waits for a well still being collected and for a well that could not be read; it runs on every landing, so a focus set on a track the table does not hold (a choice recorded under the first part) is cleared with the same sentence when the next collection lands. A press does not clear the focus on empty figure area, as the spec says; a right or middle press is ignored; the Table view ignores presses (its figure is hidden). **Fix round (review).** A press while the toolbar has Pan or Zoom on is the toolbar's: `toolbar_owns` moved from `nanowell/controller.py` to `review/core/figure_toolbar.py`, which Nanowells (which imports it under the same name) and Tracking both use, and `on_press` returns early on it (`test_a_press_while_pan_is_on_is_the_toolbars_and_focuses_nothing`; without the guard the press focuses track 6). The pick radius is six logical pixels, `PICK_RADIUS_PX` times the canvas's `device_pixel_ratio` (`test_the_pick_radius_is_six_logical_pixels_on_a_screen_with_a_device_pixel_ratio_of_two`: 5 logical pixels picks and 7 does not at ratio 2, and the same 10 physical pixels does not at ratio 1; with the scaling removed it fails). A lost focus is worded by where it came from: `TrackingState.restored` (not stored; set by `apply_tracking`, cleared by the first judgement and by any `set_focus` or `_drop_focus`) chooses `The saved track <WELL> · #<id> is not in this dataset's tracks.`, and any other loss says `Track <WELL> · #<id> is no longer in this dataset's tracks.` (two tests; with the flag ignored both fail). **A defect that predates J10, found by the review:** `snapshot_tracking` returned the live default slice while a restored block still waited in `view_state.pending`, and `view_state._snapshot_tabs` lays a live block over a pending one, so saving again before Tracking was visited replaced the restored view and focus with `traces` and no focus; it now returns nothing while `pending` holds the page's block, which `apply_pending_tab_state` removes on the first visit, so a deliberate return to defaults after a visit is still saved (`test_saving_again_before_the_tracking_page_is_visited_keeps_the_restored_block` runs the restore, the second save, the visit and a save of defaults through the real `view_state` functions; with the check removed it fails with `traces`). The pending presence is the signal, not "the state equals the defaults", which would drop a user's deliberate defaults. The Nanowells `snapshot_nanowell` has the same pattern and was not changed. The claim in `pick_compute._nearest_vertex` that the first of equally near vertices wins is pinned (`test_equally_near_vertices_of_one_track_pick_the_first`, which fails with `<=`). Two questions about picking are in §7. **The items that needed the viewer, built by row K1 and proved in `tests/test_tracking_focus.py`:** `set_focus` shows the viewer and reveals the inspector only when the focused track changed (`test_set_focus_shows_the_viewer_and_reveals_the_inspector_only_when_the_focused_track_changes`); `clear_focus` and `_drop_focus` close the viewer and empty the Detail tab that held it (`test_clear_focus_closes_the_viewer_and_empties_the_detail_tab_it_held`); the viewer's Clear focus button is `clear_focus` (`test_the_viewer_s_clear_focus_button_is_the_controllers_clear_focus`); after a click `_tr_viewer.focused_track()` is asserted (`test_a_press_on_a_drawn_track_focuses_it_at_the_vertex_it_hit_and_every_view_shows_it`); the selection test asserts the viewer is closed; and `test_loading_a_dataset_clears_the_focus_and_the_frame` now asserts the viewer is closed, the Detail tab empty and the pop-out closed, because `tr_on_dataset_loaded` drops the focus through `_drop_focus` before it adopts the default state. Each was watched failing: the `show_viewer` call removed, `viewer.clear()` removed, the Clear focus button left unconnected, and the dataset load not dropping the focus. |
| J11 | Properties sidebar, export style and theme apply to the page's figures | done | `review/features/tracking/renderer.py` (`_publication`, `_focus_ink`, `_paired`, `_paired_focus`, `_paired_name`, `_weighted`, `_caption_text`, `_legend_ink`, `WARNING_LEAD`, `mark_column_names`), `controller.py` (`mark_style_view` in `tr_redraw`), `_motility_page.py`, and the shared `widgets/plot_card.py` (`theme_paired_colours` takes a Text and an optional text pair; `theme_paired_ticklabels`; `repaint_theme_pairs` reaches `ax.texts`; `repaint_theme_pairs_on_figure` reaches `fig.texts` and `fig.legends`; `repaint_theme_ink` reaches the texts of `fig.legends`) and `review/core/plot_style.py` (`DEFAULT_LINE_WIDTH`, `_aw_line_weight`, paired tick labels survive the style pass). What is drawn: on the publication theme the focus line, Lineage rails, Lineage id label and legend focus swatch are the foreground colour (the marks stay yellow in a dark casing); the first caption line is the amber on screen and `Warning: ` plus the foreground on publication, wrapped with the lead on both themes so the line count and `motility_height` agree; group names at line ends and under columns are the foreground on publication and the group colour (line ends) or tick ink (columns) on screen; legend text is the plot's ink. Each is a pair, so `PlotCard._publication_capture` (Save figure, Copy, Saved Plots) gets the same, and the column names survive a Properties style pass with no redraw. The focus line and its casing are fixed at 2.2 pt over 3.8 pt; Line width scales the track, well-mean and group-mean lines (0.6 / 1.0 / 2.6 pt at the default); both choices are in §7. `tests/test_tracking_style.py` (24 tests, through `build_page` and `tr_redraw`, the capture ones through the real `card._publication_capture()`), also a spy for one `apply_export_style_to_current` per `tr_redraw` for each of the four figure views, the view stamp for all five, **Grid ▸ show**, and `style_facets()["_tr_fig"].problems() == []`. Break-it edits each watched failing with an `AssertionError`: the style pass dropped from `_draw_lineage` or `_draw_traces`, the focus yellow on both themes, no `Warning: ` lead, the amber kept on publication, no `mark_style_view`, marks restylable, Lineage id label unpaired, Motility end names unpaired, Motility column names not marked, end names always the foreground, column names inked on screen, casing restyled, Motility focus point restyled, `motility_height` ignoring the lead, caption not paired, rails not paired, legend text colour not set, legend swatch hard-coded yellow, style pass ignoring paired tick labels, line weight ignored, focus line restyled, capture skipping the figure's pairs. **Choices the spec is silent on:** a bare figure with no card reads its theme from its ground, as the rest of the module does. **Second capture round:** the legend's own copies of a handle carry no ink tag, so `_legend_ink` copies it and `repaint_theme_ink` walks `legend.get_lines()`, `legend.get_patches()` (the "± SD of wells" band swatch) and `legend.get_title()` as well as the texts of `fig.legends` (Traces' Single track / Well mean / Group mean swatches and Lineage's fate markers repaint in a capture). **This reaches Nanowells figure legends** (`nanowell/renderer.py` value key, `_qc_render.py`, `_composite_render.py`): their tagged entries and title now repaint in a capture, pinned by `tests/test_theme_ink_artists_are_tagged.py::test_a_nanowells_figure_legend_s_entries_and_title_are_repainted_for_the_capture`. Break-it: the tag copy removed, the lines walk removed, the patch walk and the patch tag copy removed, the title walk removed, the figure-legend walk removed, each failing with an `AssertionError`. |
| J12 | Phone layout, and the page joins the every-page render test with a tracked dataset | done | `tests/_page_datasets.py` (`DATASETS` gains `tracked`: `build_tracked_dataset(root, wells=("A01", "A02"), copies={}, with_images=True)`; `prepare` focuses `("A01", 6)` on every `Tracking/` page once the wells are read), `tests/_page_tour.py` (`INSPECTOR_PAGES_OF` is a dict of prefix to the registry key of one control of the page's band, `Nanowells/` to `_nw_metric_cb` and `Tracking/` to `_tr_channel_cb`; the walk's `seen` titles are kept per top-level page, because Nanowells had used `Display` and the Tracking page's was never opened; `_offered` accepts the band's parked Display and Style buttons, which `band_fixed_actions` keeps in a hidden holder; the gate is `kind in ("nanowell", "tracked")`), `tests/test_every_page_renders.py` (`EMPTY` gains the five `Tracking/*` pages for mini, nanowell and images, and the Nanowells, smFISH and Image Browser pages for `tracked`; one `DESIGN_PENDING` row holds the Traces band's two rows at 916 px, with its measured reason), `tests/_lanes.py` (`UI_LANE_FILES["test_tracking_fits_a_phone.py"]`), and the new `tests/test_tracking_fits_a_phone.py`. The every-page run yields `Tracking/Traces ▸ Display` on the desk and on every phone screen. **Defects the run found, all fixed in the page (nothing of Tracking's own is recorded as known).** (1) A page opened over a selection stayed on "Reading tracks…"; K3's `tr_recompute(activating=True)` now covers this, and the `_ReadWhenFirstShown` filter this row first added was removed in its favour (`test_a_page_opened_with_wells_already_selected_reads_them_when_it_is_first_shown` still pins it). (2) Traces on a phone: panels side by side, head text squeezing the axes to 2 px; `draw_traces` stacks one column in inches, with the legend under the panels. (3) Table headers and the Search placeholder wider than their widgets: `table_view.fit_headers` gives each column at least its header's size hint (the table is marked `scrollsSideways`, which `wide_tables` honours), and `ControlSpec.extra["fit_placeholder"]` makes the field ask for `ui.metrics.text_width` of its placeholder, measured again on font and style changes. (4) Lineage's colour-bar title past the right edge: the bar is an axes divided off the plot (`make_axes_locatable`), so its title has room by construction. (5) Divisions stacked three panels on a phone: now one column in inches (`divisions_height`), names broken at `DIVISIONS_NARROW_CHARS` characters. (6) Motility labels and notes overlapping: every Tracking figure decides narrowness with `_narrow(width)` (the figure's width under `NARROW_IN`, or phone layout on), titles carry the units, and the figure keeps its own layout (`plot_style.OWN_LAYOUT`) rather than the phone's constrained engine; `figure_fit.fit_text_inside` now measures a left- or right-aligned sentence's room to the figure's edge. (7) The sideways Traces caption overlapping in the full app, found by running the full app (the minimal shell was clean): the container's site matplotlibrc sets `figure.dpi: 200` and the app pins 100, so the tests now draw under `matplotlib.rc_context(mpl_rc.APP_RC)`; and `PhoneShell.size_canvas` overwrote a page's own `setMinimumHeight` with the rows rule, so a page now pins its height with `widgets.canvas.pin_min_height` / `release_min_height` (`PINNED_MIN_HEIGHT`), which `size_canvas` reads as a floor. (8) The status label at 0 px: a left margin of `theme.Metrics.page_inset`. (9) The unfolded Duo: the viewer needed 514 px in a 350 px slot. Its heading wraps, Channel and Source are pairs in a `FlowLayout`, the position label sits under the scrubber on a phone, the actions are an `OverflowRow` (Pop out in the ⋯ menu when narrow), brightness is a flow row, a phone viewer has no side margins (it needs exactly 334 px, no slack, and the test says so), the viewer is no longer lent `fill=True` (which gave it exactly the viewport's height and so hid its height-for-width), thumbnails are `max(PHONE_THUMB_PX, TOUCH_MIN_PT x unit)` so they reach the 66 px floor, a segmented control that collapses to a combo elides its entry, and the relatives' picture cards are a gallery (`galleryCard`, which `wrapped_buttons` lets wrap and nothing else). **Break-it edits watched failing**, each an `AssertionError`: `fit_headers` a no-op (`('Well', 57, 84)`); the status margin removed (`0 == 12`); `_narrow` ignoring phone layout (panels side by side); `OWN_LAYOUT` removed (`'Lag (h)' overlaps 'x (px)'`); the Lineage bar hand-placed (`'GFP Mean Intensity' spans 302..392 of 388`); a thumbnail at 56 px (`56 px wide (floor 66 px)`); the heading's word wrap off (viewer 492 > 374); Channel/Source back in one row (474 > 374); the position label back in the scrubber row (`QSlider: 15 px wide (floor 66 px)`); `fill=True` back (`801 >= 997`); `pin_min_height` as a plain `setMinimumHeight` (`774 >= 1534`); `size_canvas` ignoring the pin (`1320 == 1656`); `elide_text` removed (`combo text 166px wide in 118px`); the anchor-aware room in `fit_text_inside` removed (`('left', 132.0, 348.09, 240.0)`); the placeholder fit removed (`(0, 129)`). Weak mutation, said plainly: changing only the Lineage figure's right margin left the tests green, so it is not a guard gap, and the hand-placed bar above is the mutation that covers it. **The Search break-it as worded did not bite:** `setFixedWidth(300)` or 500 on the field leaves the Table's sheet case green, because the sheet builds the field again from its spec and its form clamps a fixed width, so a fixed width cannot overflow the sheet. A minimum width bites (`QLineEdit '': 500 px wide, right edge 640 of the sheet's 432`), and that is the mutation used. **The shortened-names break-it for the notice test** (`caption_compute.notice_text` returning `f"{well}: x."`) failed upright, on the label-squeeze assertion (`63 >= (84 - 2)`) and not on the two-line one, and passed sideways: the two-line assertion does not by itself notice a notice that lost its names. **The Traces band question was answered by the user (narrower control, nothing collapsed, no second row):** the Time axis choice reads *Real time* and *Since birth* with the full wording in its tooltip (219 px wide before, 180 now) and the Tracks choice reads *Whole movie* and *Born in movie* (the mini dataset, which has no frame interval, is wider by 33 px and was 8 px short with the Time axis alone; the band is one row, 64 px, at the desk's 916 px, with about 25 px to spare), and both `DESIGN_PENDING` rows are removed. The one-row assertion lives in the every-page run (`band_is_one_row` at the desk), because the minimal shell's fonts and docked-inspector tabs are not the app's (its band measured 112 px for the same controls) and a phone moves the band into the Controls sheet; `test_the_traces_time_axis_choice_is_short_and_its_tooltip_says_what_each_choice_is` pins the labels and the tooltip. **Still recorded, with the reason:** the Image Browser, Nanowells and smFISH pages are empty on the tracked dataset (`EMPTY`, `_NO_TRACKED_IMAGES`: measured, the dataset has no images those pages read, not traced further, and not Tracking's). Not touched: the nanowell page's `fit_canvas_height` sets its own `setMinimumHeight` and could be overwritten by `size_canvas` the way Tracking's was; it was not measured. **Review round (surfaces added since, and what the review found).** `tests/test_tracking_fits_a_phone.py` is in `UI_LANE_FILES` (it had been placed in `NANOWELL_FEATURE_FILES`, so neither `--ui` nor the fast lane ran it); `--ui --collect-only` lists its 28-odd cases and `--no-ui` and `--nanowell-features` list none. Row K4's sentence for missing images ("The images for A01 were not found: A01.zip is not in <folder>.") has no space inside the folder's path, so a label broke it nowhere: 765 px of it in a 334 px frame on the Duo, past the edge, and no check saw it because `clipped_text` compared the label's wrapped height, which is the height of the lines Qt could make. `tests/_layout_checks.clipped_text` now also flags a word-wrapped label whose widest word (split at spaces, after a hyphen or a slash, and at a zero-width space, the only places a label breaks) is wider than the label's contents (bite test in `test_guards_bite.py`), and `viewer_view._FrameLabel.set_message` shows the sentence with a zero-width space after each separator inside a word of more than 20 characters (`_breakable`) while `message()` and the tooltip carry it whole. Rows L7 and L10's surfaces are measured upright and sideways: the return notice (sentence and buttons, the window not widened), and the Correct menu with its Discard entry (no wider than the screen). The nanowell Rare responders page had the same overwritten-height defect (`_rare_controller.fit_canvas_height` used a plain `setMinimumHeight`) and pins now. A Tracking figure's narrowness is decided by the controller (`controller.narrow_figure`: under `NARROW_IN` wide, or phone layout on) and passed to the renderer as `narrow`, which reads no global state; `_narrow_watch.NarrowWatch` draws the page again when its canvas is resized across `NARROW_IN` or phone layout is switched under it (`tests/test_tracking_narrow_follows_the_page.py`). `fit_text_inside` had a second defect behind the first: a sentence anchored past three quarters of the way across (or under a quarter, right aligned) was held to a quarter of the figure's width and ran 31 px off it; it now grows the other way, from the renderer's own alignment each draw. The `fit_placeholder` extra is `size_to_placeholder` (ARCHITECTURE already used the name for the Home page's phone fit). **Mutations of this round, each an AssertionError:** `_breakable` returning the text (`word 1022px wide in 398px and a label breaks only at spaces`); the widest-word test of `clipped_text` off (`assert [] == ['text']`); the notice label given a 700 px minimum (`(895, 432, 895)`: the window widened); the Correct menu's first entry lengthened (`the menu is 708 px, the screen 432`); `pin_min_height` replaced by `setMinimumHeight` on the Rare page (`440 >= 4795`); the watch not following phone layout and not following resizes (`(False, 2) == (True, 1)` in each); the renderer asking phone layout (`the renderer asked phone layout`); the floor kept in `fit_text_inside` with no flip (`('left', 204.0, 271.03, 240.0)`); the placeholder measure off (`(0, 210)`); the status margin off (`(0, 0, 0)`). |
| K1 | Track viewer in the Detail tab: scrubber, play, filmstrip, one window size centred on the image centroid, one display range for the track; `current_cell()`, `focused_track()` and the empty edit row of §5.12; `controller.tr_refresh_well`, which L10 calls | done | `review/features/tracking/viewer_view.py` (`TrackViewer`, `TrackViewerWindow`), `film_compute.py` (Qt-free: frames, window side, centred crop, track range, facts phrases), `_film_load.py`, `_viewer_phone.py`, `controller.py` (`show_viewer`, `tr_refresh_well`, `_refocus`; `set_focus` shows the viewer, `_drop_focus` empties the Detail tab it holds), `state.py` (`refocus`, not stored), `widgets/icons.py` (play, pause). Proved by `tests/test_tracking_film.py` (11 tests) and `tests/test_tracking_viewer.py` (42 tests, the viewer built through the page's real `set_focus` and its buttons). Each of these was made to fail with an `AssertionError` by one edit: a window per frame, centring on the first position, `current_cell` at a gap returning the previous cell, a refresh that finds the track by its old id, no request check on batches, a fresh dict for the mask loader, an anchor that is gone keeping the focus, the edit row shown, Clear focus doing nothing, no `positionChanged`, a gap drawing the previous frame, the inspector always revealed, the Detail tab not emptied, no frame cache, `reload` ignored for the track on show, the outline never drawn, a window sized from the first cell rather than the largest, the phone order unchanged. Loading rules built here early, each with the test that pins it: batches of eight (`test_a_batch_is_eight_frames`), a request counter that drops an abandoned batch (`test_an_abandoned_load_never_paints_and_its_track_keeps_the_loading_text`, and after Clear focus `test_a_batch_arriving_after_clear_focus_paints_nothing`), a frame stepped to read next (`test_a_frame_stepped_to_while_loading_is_read_next`), the cache bound (`test_the_frame_cache_keeps_at_most_its_bound`), every thumbnail redrawn once with the final range (`test_the_last_frame_to_land_redraws_every_thumbnail_with_the_final_range`), the cache emptied when a dataset loads (`test_loading_a_dataset_empties_the_image_cache_so_the_same_key_reads_again`), and the images-missing sentences. Also proved: the refresh follows a cell whose track id moved down (`test_a_refresh_whose_renumber_removes_the_focused_id_follows_the_cell_down`) and two refreshes in a row keep the first anchor (`test_two_refreshes_before_the_first_lands_keep_the_first_anchor`); the phone arrangement through `phone_layout` at 432 px (`test_on_a_432_px_phone_the_viewer_set_focus_opened_fits_and_follows_phone_layout`); the brightness line says `no frames to read` when there are none; a typed range is dropped on a change of track or Source; text that is no range puts the current range back. Choices: K4's loading rules and K2's gap placeholder were written here because K1's tests need them; the relatives box is an empty hidden placeholder, and K2, K3 and K4 are not claimed. `track_frames` returns the table's normalised field and the viewer maps it to the record's raw token. `FlowLayout.removeWidget` raises, so thumbnails are rebuilt when the phone layout switches. The refresh test's cut renumbers track 6 to 7. The J10 viewer items are in the J10 row. **Departure from the spec, found by row K2:** the spec writes `<t>` as hours with one decimal and ` h` (`3.0 h`); the viewer writes every time through `util.timepoint.hours_label` (`3 h`, `1.5 h`), which `tests/test_a_timepoint_is_written_one_way.py` requires of every place the app names a timepoint, so a `.0` is never written. The facts line, the position label and the gap placeholder all say `3 h`; see §7, *3 h or 3.0 h in the viewer*. | timing §3 |
| K2 | Relatives as cards, lit at the track's ends, and gap placeholders in the viewer | done | `film_compute.relatives` and `Relatives(parent, daughters)` (the table's `parent_track_id` and nothing else; daughters ascending; no column, no track or `None` is no relatives); in `viewer_view.py` the empty hidden relatives box K1 left is now the row: one `TrackRelativeCard` (`buttons.tool_button`, text `Parent #<id>` / `Daughter #<id>`, a thumbnail) per relative, `lit` set and re-polished in `_light_relatives` from `_go` (the parent's at position 0, the daughters' at the last), and the two sentences under the row (the label is hidden when it has none); a press emits `TrackViewer.relativeRequested(track, timepoint)` and `controller._open_relative` (connected in `show_viewer`) calls `set_focus(ctx, well, track, timepoint=...)` with the parent's last or the daughter's first timepoint. Tab order is the scrubber, the filmstrip, the cards, *Pop out*, then the brightness fields (`_chain_tab_order`, made again whenever the thumbnails are). `ui/theme.py` has four `QToolButton#TrackRelativeCard` rules: the resting edge is `c.button_edge` (the neighbouring buttons' edge; `c.border` does not exist and `c.border_subtle` is the near-invisible divider), `:hover` is `c.field_edge` and `:disabled` is `c.hairline` because the id selector outranks the shared button rules, and `[lit="true"]`, last, is `c.accent`; the width is 2 px lit and unlit, so nothing moves when the light changes. The gap placeholder, its dashed border, the hatched thumbnail and the `Hatched:` line were built by K1 and are not rebuilt. **The cards' pictures:** one job through `run_off_thread` per request (a channel or Source change is a new request), with a dictionary of its own shared by the job's frames and their masks; each card is cut at its **relative's own window** (`window_side` of the relative's largest cell, not the track on show's) and every card is drawn in one display range over the cards' own frames; results are kept in the viewer's bounded cache under the window they were cut at (`_remember`), so a return to a track whose cards were read starts no read; a read abandoned by a later request paints nothing; `_paint` is the one place a frame becomes pixels and `_compose` (the track on show's) wraps it. A card whose frame has no image, whose read failed, whose images are missing, or whose relative has no cell shows a hatched tile and says why in its tooltip, so it never looks like a card still loading; the button stays enabled when the track can be opened. Cards are resized when phone layout comes and goes. Proved by `tests/test_tracking_film.py` (2 new tests) and `tests/test_tracking_viewer.py` (17 new, and the mask test, the `worker` and `composed` fixtures and the assertions that mean the track reworked, through `controller.set_focus` and the real buttons). The `worker` fixture now tells jobs apart by what they load (each is run once with `_film_load.load_frames` patched to capture its frames: a job whose frames are all the track's own is the fixture's list, any other is `worker.cards`), so K1's counting and delivery tests count the track's jobs and no card read is a real thread; the `composed` spy is on `_paint`, with `composed.of(viewer)` for assertions that mean the track. Each test was made to fail with an `AssertionError` by one edit: the parent's card lit at every frame, no re-polish, the daughters' sentence without daughters, the sentence label never hidden, `clear()` not clearing the cards, no tab link from the scrubber or to *Pop out*, the cards not resized, a card cut at the track's window, drawn in the track's range, never remembered, never read from the cache, an abandoned read allowed to paint, no card read on a channel or Source change, a failed read, a frame with no image or missing images left looking like loading, the edge `border_subtle`, no hover rule and a lit border 3 px. **Choices and what the row does not do:** (1) the gap line reads `No image at 03h00m (3 h).`, not the row's `(3.0 h)`, for the reason in K1's row and §7. K1's `test_a_track_with_a_gap_has_no_cell_there_and_draws_a_placeholder_not_a_frame` already drives the gap (through `ops=` and `_write_ops`, not the fixture's `edits=`), and the row says the applied-edits gap test lands with L2, so no second one was written. (2) *Open in Segmentation* does not exist yet (row K3 builds it), so "disabled at a gap" is K3's to meet; `current_cell()` already returns `None` at a gap. (3) A card's tile is the filmstrip's thumbnail size (38 px at a desk, 56 on a phone). (4) The card of a relative with no cell is disabled and hatched; the table alone cannot produce one. ARCHITECTURE.md has no section on the viewer yet, so it was not edited. |
| K3 | *Open in Segmentation* at the current timepoint; `tracking.show_track` service; *Show track* in Scatter's cell viewer | done | `review/features/tracking/viewer_view.py` (`_open_btn`, built only when `ctx.features.service("image_browser.show_cell")` is not `None`; `open_in_segmentation`; `_update_open_button`, which disables it at a gap, with no track and with the images missing, and says which in its tooltip), `review/features/scatter/cell_viewer_view.py` (`_show_track_btn` beside *Show in Segmentation*, built only when `tracking.show_track` is offered, shown by `_refresh_show_track` from `tracking.track_of` on each `show_cell`; Scatter imports nothing from the Tracking package). `show_track` and `track_of` came with row K5. Proved by `tests/test_tracking_show_track.py` (13 tests): `test_track_of_names_the_track_of_a_cell_and_none_for_a_nucleus_that_is_not_there` (6 and `None`), `test_open_in_segmentation_sends_the_cell_under_the_scrubber_not_the_track_s_first` (the real button at position 1 of track 6: `("A01", "001", "02h30m", "3")`), `test_a_service_that_declines_leaves_the_sentence_on_the_status_line`, `test_without_the_segmentation_service_the_button_does_not_exist` (Image Browser pruned from the registry), `test_the_button_is_disabled_at_a_gap_and_comes_back_on_a_cell`, `test_the_button_is_disabled_when_the_images_are_missing`, `test_show_track_switches_the_notebook_and_focuses_the_track_at_the_cell_s_timepoint`, `test_show_track_for_a_well_that_is_not_selected_changes_nothing_and_says_so`, `test_show_track_reaches_a_tracking_page_nobody_has_opened` (state set with nothing built; the viewer shows the track once the page is built and its tracks land), `test_scatter_s_show_track_is_offered_for_a_tracked_cell_and_calls_the_service_with_its_address`, `test_scatter_s_show_track_is_hidden_for_a_cell_in_no_track`, `test_scatter_builds_without_the_tracking_feature_and_has_no_show_track_button` (Tracking pruned), `test_pressing_scatter_s_show_track_lands_on_the_tracking_page_with_the_viewer_on_the_track` (the real Scatter control, the real services, the built page; only the notebook is a stand-in). Break-it edits watched failing with an `AssertionError`: the first timepoint passed in place of the current one (the spy sees `02h00m`), *Show track* built unconditionally (the pruned case fails), *Show track* always visible (the no-track case fails), *Open in Segmentation* built unconditionally, enabled at a gap, enabled with the images missing, the declined sentence removed, `show_track` not calling `set_focus`, not switching the notebook, and `_landed` not showing the viewer (the unvisited-page test fails). Choices the row is silent on: Scatter's address carries the row's own field, which J13's CSV writes as `1`, so the service receives `"1"` (the viewer's *Open in Segmentation* sends the raw `"001"` from `current_cell()`); the tooltip of a disabled *Open in Segmentation* names the reason; *Show track* is refreshed on each `show_cell` only, as specified. The no-track test uses a delete correction, which leaves the well tracked and one cell in no track; a links file with a row removed makes the whole well unreadable only when a child still names the removed row as its parent (a dangling parent reference), which is correct and is not what that test is about. `tests/test_scatter_cell_popup.py::test_opening_a_cell_focuses_it_and_the_button_shows_it_in_segmentation` now records only `image_browser.show_cell`, because opening a cell also asks `tracking.track_of`. **Fix round.** Three defects the row's buttons led into, all older than K3. (1) The first visit to the lazy Tracking page collected nothing: `tr_on_activate` called `tr_recompute`, which returns early while `_tr_page_visible` (`plot_area.isVisible`) is false, and on a first visit the centre view's lazy builder frame is shown only after the activation hook has run, so it was false at that moment and nothing collected until the page was left and chosen again (found by printing the ancestor chain at the call: the builder's frame is hidden then and visible afterwards, which is also why `isVisibleTo(window)` did not help). It is in rows J1 and J4's activation code; Nanowells' `nw_on_activate` does not gate on visibility. `tr_recompute(ctx, *, activating=False)` now takes the activation as its reason to collect. (2) `show_in_segmentation` (`review_image/_navigate.py`) and `_on_review_csv_row_double_click_impl` (`review_image/controller.py`) read the field combo as `ctx.window._preview_fov_cb`, which nothing registers, so a jump to field `002` left the menu on `1` and said "cell #n is not in the segmentation shown"; both now use the registered `_review_image_fov_menu`. This is on `main` and affects Scatter's existing Show in Segmentation and every other jump into Segmentation. Not changed, and the same kind of stale name: `review_image/controller.py:141`, `review_image/callbacks.py:266` and `core/frame_scope.py:156` read `ctx.runtime.review_image.fov_menu`, which nothing assigns, then `_preview_fov_cb`. (3) The no-track Scatter test deletes the cell with a delete correction, and the tooltips of *Open in Segmentation* are pinned. Proved by `tests/test_tracking_first_visit_app.py` (full app, run alone with `-m ""`; 4 cases, all failing before the fixes): the first `setCurrentByName("Tracking")` collects the selected well; Scatter's real Show track into an unvisited page lands `focused_track() == ("A01", 6)` at `02h30m`; a `show_cell` to field `002`, and to `2`, switches the menu to `2` with no "not in the segmentation shown" sentence. Break-it edits: `tr_on_activate` calling `tr_recompute` without `activating` (the first two fail), the combo read through `_preview_fov_cb` again (the two jumps fail), and Show track's visibility decided by "the well has any track id" (`test_scatter_s_show_track_follows_the_cell_not_the_well` fails). |
| K4 | Loading off the GUI thread, bounded cache, an abandoned load never paints; missing images named | done | `_film_load.py` and `viewer_view.py`. **Already met by K1 and K2, checked against the row's text and kept:** `load_frames` with the row's signature, the frame loader then the mask loader with one dictionary (`test_the_mask_is_read_with_the_dictionary_the_frame_loader_was_given`); `load_order(5, 2) == [2, 3, 1, 4, 0]` (`tests/test_tracking_film.py::test_load_order_goes_outward_from_the_frame_on_show_and_skips_what_it_is_told`); batches of `LOAD_BATCH = 8` (`test_a_batch_is_eight_frames`); the request counter, with track 6 then 7 never painted (`test_an_abandoned_load_never_paints_and_its_track_keeps_the_loading_text`), after Clear focus (`test_a_batch_arriving_after_clear_focus_paints_nothing`), on a channel or Source change (`test_a_change_of_channel_or_source_abandons_the_load_and_reads_again`), and not bumped for the track on show without `reload` (`test_a_track_whose_frames_were_loaded_starts_no_load_and_reload_starts_one`); a stepped-to frame read next (`test_a_frame_stepped_to_while_loading_is_read_next`); the 512-entry LRU bound (`test_the_frame_cache_keeps_at_most_its_bound`) and its emptying on a dataset load (`test_loading_a_dataset_empties_the_image_cache_so_the_same_key_reads_again`); the two images-missing sentences with the buttons off (`test_without_images_the_frame_says_where_they_were_looked_for_and_the_buttons_are_off`, `test_with_the_archive_missing_the_sentence_names_the_file_and_the_folder`); K2's card reads as a separate job (`test_a_request_starts_one_card_read_and_a_change_of_channel_or_source_starts_another`). **Built here:** (a) a result that is not `final` is shown with its sentence and not kept: `Loaded` has a `final` flag, `_film_load.load_frames` passes `scan_misses`, `partial_scans` and a new backwards-compatible `decode_errors` out-parameter of `frame_load.load_frame_array` and marks a `None` final only when all three stayed empty, otherwise it says `The images for <WELL> could not be read just now; they are read again on the next visit.`; `_remember` keeps final results only, for the track's frames and the cards alike; before, a failed scan or decode was shown as `No image was found` and answered from the cache for the session. (b) `load_frames` catches per frame, so one raising frame fails only itself. (c) `on_failed` is now reached only when a job raises outside a frame; it fails the whole batch with `The frame could not be read (<message>).`, not cached. **Tests added** (nine, in `tests/test_tracking_viewer.py`, through `controller.set_focus` and the recorded worker seam): `load_frames` against the row (channel upper-cased, `use_tophat` only for Corrected, no mask read for a missing image, the exact no-image sentence, an image without a mask kept without an outline, every crop one shape, `load_cell` never called); the first batch is the frame on show and the next go outward; the exact `Loading frames: k of n.` note and its going; stepping while loading starts nothing and shows `Loading…`; a cache hit is most recently used; the cache is keyed on the source in both directions; each request has a dictionary of its own; a failed batch's sentence and its re-read on the next visit; with images missing no job of either kind is started, every thumbnail is the plain tile and *Open in Segmentation* and *Pop out* are off. Each was made to fail with an `AssertionError` by one edit: no `move_to_end` on a hit, failures remembered, one dictionary kept across requests, a key without the source, `use_tophat` never, the channel not upper-cased, the no-image sentence reworded, the load order started at 0, the note reworded, loading despite missing images, stepping starting a load. **Choices the row is silent on:** (1) a failed batch's sentence is `The frame could not be read (<message>).`, the card's wording; (2) a no-image result is cached only when definitive (no scan failed or was cut short and no image failed to decode); a failed read or an unreadable image is not; (3) the images-missing sentence is for `Raw` only, as the row says, so Corrected with no `in_dir` still reads (`test_with_no_images_folder_the_corrected_source_still_reads`); (4) the window side is in the cache key but no test varies it alone (it changes only with a corrections reload, which drops the track's entries). **Second round tests** (eight more, same file): a discovery that raises and then recovers shows the could-not-be-read sentence on the track and the cards, keeps nothing, and the revisit starts a job and paints; an image that will not decode likewise; a frame the folders positively lack is kept and a revisit starts no job; one raising frame among eight good ones; a failed first batch of track 1 still starts the second job, the second job's frames are kept, and the revisit reads only the uncached eight; a failed later batch leaves earlier batches cached; the cache keyed on the channel in both directions; Corrected with no `in_dir` reads. Mutations, each an `AssertionError`: the scan-miss set ignored, the decode error not reported, `_remember` keeping everything, every `None` non-final, no per-frame catch, a failure clearing the cache, a failure stopping the later batches, the key without the channel, the images-missing sentence applied to Corrected. The `_on_batch` request check, the bridge the viewer keeps (`self._bridge`) and the `_in_flight` flag are not pinned by a test of their own. | |
| K5 | Scrubber and Traces view follow each other | done | `review/features/tracking/renderer.py` (`draw_traces` draws the cursor, `move_cursor`), `traces_compute.py` (`cursor_x`), `controller.py` (`on_frame_changed`, `track_of`, `show_track`; `show_viewer` connects the viewer's `positionChanged`), `review/features/registry.py` (`services={"tracking.show_track": …, "tracking.track_of": …}`). Proved by `tests/test_tracking_focus.py` (12 new tests) and the descriptor assertion restored in `tests/test_tracking_page.py::test_the_descriptor_is_the_one_the_row_lists`: `test_the_scrubber_moves_the_cursor_and_the_ring_on_the_focused_line_without_a_redraw` (the real `QSlider` to 2: `cursor` x `[3.0, 3.0]`, ring at `(3.0, 163)`, no `tr_redraw`), `test_play_steps_the_cursor_and_the_step_button_moves_it_back`, `test_since_birth_puts_the_cursor_at_the_hours_since_the_track_s_first_timepoint` (the band's real `_tr_x_seg`: 1.0), `test_a_track_the_view_does_not_draw_has_no_cursor_and_moving_the_scrubber_changes_nothing` (track 1 in `since_birth`), `test_a_click_on_the_focused_line_moves_the_scrubber_without_loading_the_track_again` (slider 3, `03h30m`, request number unchanged), `test_the_ring_is_hidden_where_the_track_has_no_value_and_back_where_it_has`, `test_the_lineage_view_shows_the_focus_and_no_cursor`, `test_the_cursor_is_the_plot_s_foreground_on_each_theme_and_keeps_its_ring_through_the_style_pass` (screen foreground, publication foreground, a capture, Line width and Marker size preferences), the pure `cursor_x` case, `track_of` and `show_track`. Break-it edits watched failing with an `AssertionError`: `positionChanged` not connected (`[2.0, 2.0] == [3.0, 3.0]`), the acquisition-time x in `since_birth` (`[3.0, 3.0] == [1.0, 1.0]`), `set_track` ignoring the timepoint of the track on show (the click leaves the slider: `(0, '03h30m') == (3, '03h30m')`), `cursor_x` not passed to `draw_traces` (`cursor: 0 artists`), the ring always visible, the ring's `_aw_no_style_override` removed (marker size 3.0, face `#E6E9EF`), the cursor not a theme pair (the publication colour is not the foreground), the ring's y not read from the focused line (`[0.0] == [163]`). Not bitten: the Lineage view's no-cursor test passes with the view check removed in `on_frame_changed`, because `move_cursor` finds no cursor in that figure either; it pins the absence. **Callers (row K3):** `tests/test_feature_services_partition.py::test_every_declared_service_is_called` passes now that Scatter's cell viewer calls `tracking.track_of` and `tracking.show_track`; `tests/test_tracking_show_track.py` drives the real Scatter button through to the viewer. Choices the row is silent on: the cursor is the plot's foreground on each theme (white on the screen's dark ground; a white line on the publication theme would vanish); `track_of` and `show_track` take K3's signatures `(ctx, well, fov, timepoint, nucleus_id)` and `show_track` returns a bool as K3 specifies, so K3 adds the callers and its tests only; `test_set_focus_reads_the_first_timepoint_from_the_focused_well_not_another` uses `03h00m`, a timepoint the well has, in place of `09h00m`, which it has not, and now also asserts `st.frame == viewer.current_timepoint()`. This refines J10's "the given timepoint, else the track's first": `set_focus`'s frame follows the viewer's landing position when the requested timepoint is not one of the track's frames. **Review round:** `move_cursor` moves every panel's cursor and sets each ring from its own panel's focus line (a well in two groups is focused in each group's panel; `test_a_well_in_two_groups_has_a_cursor_and_a_ring_in_each_panel_and_the_scrubber_moves_them_all` fails with only the first axes moved: `[2.0, 2.0] != [3.0, 3.0]`); `track_of` is tested across fields and timepoints (`15` for field `002`, `None` at `00h00m`, `6` for field `1`; it fails with the field filter removed, `6 == 15`, and with the timepoint filter removed, `6 is None`); the scrubber test spies `canvas.draw_idle` and expects one call (fails without it: `[] == [1]`); the Lineage test spies `renderer.move_cursor` and expects none (fails with the view check removed: `[3.0] == []`); `on_frame_changed` has the `_page_built` and `_page_deleted` guards `tr_redraw` has, `show_track` returns `False` without the sentence when the page has no state, and uses `collect.page_wells`. **For K3, fixed here:** `show_track` reaching a page whose wells are not collected yet showed no viewer once the collection landed, because `_landed` re-showed the viewer only for a pending refocus; `_landed` now calls `show_viewer` when a focus is set and the viewer is not on that track (`test_a_focus_set_before_its_well_was_collected_shows_the_viewer_when_the_collection_lands`; fails with the call removed: `(None, None, ('A01', 6))`). K3's own test of `show_track` on an unvisited page is still K3's. |
| L1 | The edits file: format, the three operations with per-operation frame checksums, applying them to a link table | done | `tests/test_tracking_edits.py` (63 cases: `test_cut_then_link_ends_linked_and_the_reverse_ends_unlinked`, `test_every_reason_leaves_the_table_exactly_as_it_was`, `test_touched_after_a_cut_is_exactly_the_child_and_its_former_parent`, `test_an_op_on_a_changed_frame_is_stale_and_one_on_an_unchanged_frame_applies`, `test_without_checksums_nothing_is_stale_and_everything_applies`, `test_a_kind_this_version_does_not_know_is_unknown_and_changes_nothing`, `test_the_input_frame_is_not_mutated_and_the_dtypes_are_kept`, `test_the_same_op_applied_twice_applies_once_and_is_reported_the_second_time`, `test_an_op_whose_frames_miss_one_of_its_two_timepoints_is_malformed_and_never_applied_unchecked`, `test_deleting_a_daughter_frees_its_place_under_the_mother`, `test_two_ops_on_two_fields_with_the_same_nucleus_id_touch_only_their_own_field`, `test_deleting_a_divisions_mother_leaves_both_daughters_as_new_tracks`) and `tests/test_tracking_edits_file.py` (47 cases: `test_append_then_read_returns_the_same_dictionaries`, `test_resending_the_same_operations_with_the_same_ids_writes_them_once`, `test_a_repeated_correction_is_a_new_act_cut_link_cut_ends_unlinked`, `test_link_a_b_then_link_c_b_then_link_a_b_writes_three_ops_and_ends_linked_to_a`, `test_two_unknown_operations_with_different_notes_are_both_kept`, `test_an_id_that_is_not_32_lower_case_hex_digits_raises_and_writes_nothing`, `test_a_numpy_nucleus_id_is_written_as_a_plain_int_and_the_file_is_valid_json`, `test_remove_ops_refuses_a_bare_string_of_ids`, `test_the_folder_is_synced_after_the_replace`, `test_an_operation_of_a_later_version_is_kept_whole_through_append_and_remove`, `test_removing_the_last_operation_keeps_the_file_with_an_empty_list`, `test_a_newer_format_is_refused_by_every_function_and_the_file_is_not_touched`, `test_a_suspended_write_raises_and_writes_nothing`). `tests/test_reset_scopes.py` and `tests/test_review_provenance.py` still pass. Break it seen: applying the list reversed failed `test_cut_then_link_ends_linked_and_the_reverse_ends_unlinked` (`None == ('T2', 7)`); one stale verdict for the whole list failed `test_an_op_on_a_changed_frame_is_stale_and_one_on_an_unchanged_frame_applies` (`stale` held both ids); touching only the child of a cut failed the touched-set test (`('001', 'T2', 5)` missing); rebuilding the file from the three known kinds failed `test_an_operation_of_a_later_version_is_kept_whole_through_append_and_remove` (the `annotate` op gone). Review fixes, each mutation seen: de-duplicating on content failed the cut, link, cut test (`AssertionError`); dropping the frames-cover rule failed the half-frames test (`AssertionError`); dropping the id check, the bare-string check and the directory sync each failed their test; leaving a deleted daughter counted under its mother failed `test_deleting_a_daughter_frees_its_place_under_the_mother` (`AssertionError`); not coercing numpy ids failed with `TypeError: Object of type int64 is not JSON serializable`. Specification choices: a missing or non-mapping `frames`, or one that does not cover every timepoint the operation names, is `REASON_MALFORMED`; `append_ops` returns only the ids it wrote; the exceptions live in the persistence module; unknown top-level keys of the file are kept on rewrite |
| L2 | `load_well_tracks` applies edits, marks `track_edited`, recomputes the per-track table, and counts edits that no longer apply or are stale | done | `tests/test_tracking_edits_store.py` (cut: 22 rows, tracks 4/5; delete; gap link: track 10 path 18.0, step 4.0; stale, declined, unreadable, newer-format, untracked and stale wells; two fields; memo; archive opened twice for 1 or 50 ops), each watched failing under mutation. Deviations: `ops` is a tuple; the per-track table is always rebuilt from the links, never read from `<WELL>_tracks.csv.gz`; a rewritten label member makes its whole field stale (its ops are stale and the field shows no tracks), so the "link stays as tracked" case is a wrong checksum on a live field. Not done: K2's gap-placeholder viewer test (the viewer does not exist yet) |
| L3 | Bundle writer: `nuclear.tif`, `labels.tif`, `links.csv`, `bundle.json` for one field | done | `tests/test_tracking_bundle.py` (47 cases, on J13 with images, `A02` three blocks wide so a field is 64 x 192, plus a hand-built well for string-order tokens and the limit: `test_the_folder_holds_exactly_the_four_files`, `test_the_nuclear_stack_is_the_raw_uint16_frames_in_time_row_column_order`, `test_the_label_stack_is_int32_with_the_images_label_values_unchanged`, `test_both_stacks_have_one_frame_per_well_timepoint_and_the_gap_is_zero`, `test_named_cells_have_the_exact_node_id_parent_and_image_position`, `test_every_row_agrees_with_the_per_cell_csv_and_the_store`, `test_bundle_json_is_the_expected_dictionary`, `test_a_record_on_another_base_gives_ids_on_that_base`, `test_applied_corrections_are_in_the_links_and_a_deleted_cell_has_no_row_but_keeps_its_mask`, `test_a_record_without_the_nuclear_token_is_refused_with_that_sentence_and_writes_nothing`, `test_a_field_the_reader_skips_is_refused_with_the_readers_own_sentence`, `test_frames_are_placed_by_timepoint_not_by_string_order_or_by_position`, `test_the_largest_node_id_the_editor_can_hold_is_written_and_one_more_is_refused`, `test_nothing_is_returned_until_done_json_exists`, `test_a_return_of_another_session_is_rejected_with_that_sentence`, `test_a_returned_stack_of_another_shape_is_rejected_even_when_it_has_as_many_pixels`). Break it seen, each an `AssertionError` for the stated reason: track id written as `node_id` failed the named-cell and per-cell-CSV tests (`'5000001,5,8.000,23.000,1,4000001' in [...'28,0,...']`); the corrected position written as `y`, `x` failed the same (`'...8.000,23.000...' in [...'8.000,18.000'...]`); a background-corrected nuclear frame failed the pixel test (`1400 == 1500`); stacks indexed by the field's own frame count failed the shape test (`(11, 64, 192) == (12, 64, 192)`); labels written as node ids failed the label test (`7000001 == 1`); `>=` for the limit failed the exact-limit test (`a node id of exactly 2147483647 fits and was refused`); placing frames by string order or by position failed the T2/T10 test. Deviations: J13 named its images `DAPI` but wrote `nuclear_token` `dapi`; the pipeline matches the token exactly and records it verbatim, so the fixture (and its tests and spec text) now say `DAPI` and `GFP`. `BundleRefused`, `ReturnRejected`, `BundleInfo` and `Returned` are defined in `bundle_compute.py`. A return with a missing or unreadable file raises `ReturnRejected("The returned files are incomplete and were not read.")`, a sentence the row does not name, and so does a `links.csv` whose header is not exactly `node_id,t,parent_node_id`, a label file that is not a TIFF and a `bundle.json` with no usable `shape_px`. A `session` that is not 32 lower-case hex digits, a frame with no checksum, a cell with no drift entry, a timepoint outside the well's list and a parent that is not in the field's rows are `BundleRefused`, never zero or a guess, each tested with its exact sentence and an empty folder; a test spies that `bundle.json` is written after the other three files. An unopenable archive raises `TrackFormatError` unchanged. Not in this row: removing old bundle folders (L6 makes `dest`, L7 removes it) |
| L4 | The launcher script that runs inside Motile Tracker's environment, and its `--self-check` | doing | `tests/test_tracking_launcher.py` (12 cases: `test_graph_rows_adds_the_division_and_the_link_that_skips_a_timepoint`, `test_returned_rows_gives_a_root_an_empty_parent_and_a_two_parent_node_two_rows`, exit 2 for no bundle and for format 2, exit 3 with stage `import`, the AST import guard, no `"pos"`); each Break it edit seen to fail its test. **Not run:** the window and `--self-check` (no `motile-tracker` and no display with OpenGL in this container): the recorded run on a host that has them is still owed, and the calls rest on §3's scratch launcher. A failed export keeps the window open with the error shown (a napari notification) and `launcher_error.json` written, so the person's edits are not lost and they can try again or close; closing after a failure exits 1. `done` waits for the recorded `--self-check` run on a host with `motile-tracker`, per the row's spec |
| L5 | The *Correct tracks* menu: Motile Tracker's Python and its check, the child's environment, which field is sent, and why sending is disabled | done | `tests/test_tracking_motile_env.py` (17 cases: each exact `message` and `ok` for the verified version, another version, empty path, missing file, exit 1, no output, not JSON, a package missing, no motile version, a timeout of 0.5 s against a stub that `exec`s `sleep`, and the default's `60 s`; `child_environment` as an exact mapping, no bundle, no saved library path, `/frozen2` kept beside `/frozen`, the input left unchanged, `QT_QPA_PLATFORM` gone from `child_environment()`) and `tests/test_tracking_correct_button.py` (24 cases through `build_page`, among them the hover tooltip, the check given `child_environment()` (a stub that echoes `$QT_QPA_PLATFORM` and `$PYTHONPATH`), a replaced path's late answer thrown away, and the enabled action sending the field it names (L6 replaced the status-line stub): the menu's entries, the Cancel action when `state` is `open`, no-focus naming `A02` with `A01` untracked, a focus on `B01` field `002`, a focus the table does not hold, causes 1, 2, 3 (input, output, both, no `in_dir`), 4 (the record's `node_id_base` raised), 7 (the check says no; the check running, which holds the GUI thread for nothing and runs once), all clear, first match wins, *Set Motile Tracker location…* storing, checking and saying the message, a cancelled dialog, the check re-run when the file time changes) and a case in `tests/test_a_menu_button_draws_one_arrow.py`. Break-it edits seen to fail: timeout ok (`ok: True != False`), `QT_` kept (`'QT_QPA_PLATFORM' not in ...`), first selected well whether tracked or not (`Correct A01 ... == Correct A02 ...`), the check run on the GUI thread (`'slow answer' == 'Checking Motile Tracker…'`), the output archive named before the input (`(in/A02.zip was not found)` not in the sentence). **Sentences 5 and 6 landed with L6, asserted in `tests/test_tracking_roundtrip_session.py` (§4); the Discard action lands with L10.** Deviations: the send action's slot, until L6, only says in the status line that sending is not available; a field with no tracks (record `failed` or `skipped`) is not picked as the target, so the target is the well's first field in ascending order that has tracks; a record that cannot say its `node_id_base` disables the action with the bundle writer's own sentence; the button is first in the band, as §5.9 orders it; the button's own tooltip is computed when it is hovered (an event filter on `QEvent.ToolTip`), when its menu is opened and when a check lands, never when the page collects, because J1's test holds that a repeated activation reads no well; *Motile* and *Tracker* join the sentence-case test's names |
| L6 | The round trip's process: bundle, launcher, states, cancel, quit, and a return found after a restart, without blocking the app | done | `tests/test_tracking_roundtrip_session.py` (42 cases, the page through `build_page`, the real menu action pressed, `process_factory` a `FakeProcess` QObject that records `start`, the environment and the output file and emits `started`, `errorOccurred` and `finished` on the test's word, `run_off_thread` synchronous, `motile_python` stubbed: `test_pressing_the_action_starts_the_process_with_the_exact_arguments_after_the_bundle_is_written`, `test_the_status_line_says_preparing_while_starting_and_open_once_started`, `test_a_stale_bundle_folder_is_emptied_before_the_new_bundle_is_written`, `test_a_second_press_while_the_session_is_open_starts_nothing`, `test_a_return_waiting_in_the_folder_is_offered_again_and_nothing_is_written`, each `failed` text (`test_a_bundle_the_writer_refuses_fails_with_the_writers_sentence_and_starts_nothing`, `test_a_process_that_cannot_start_fails_with_its_path_and_the_systems_reason`, `test_a_window_closed_with_exit_code_0_and_no_return_says_nothing_was_sent`, `test_another_exit_shows_the_launchers_own_error_and_the_log_path`, `test_with_no_error_file_the_notice_holds_the_last_ten_lines_of_the_log_and_not_the_first_two`, `test_a_return_of_another_session_fails_with_the_readers_sentence`), the timer and `finished` each finding a return, `cancel()` terminating then killing after the patched delay and keeping the folder, the dataset change and `aboutToQuit` terminating and waiting, a page built on a folder that already holds a return, L5's sentences 5 and 6, and three cases on a real `QProcess` (a stub script that writes the return and exits 0, one that exits 1, a path that cannot start)). Break-it edits seen to fail, each an `AssertionError` for the stated reason: the process started before the bundle was written (`assert False is True` on `bundle_json_when_started`); the folder cleared before looking for a return (a process was started: `[<FakeProcess>] == []`); the `finished` handler dropped (`'open' == 'failed'` in the exit-code-0, error-file, log-tail and wrong-session cases); and two of my own: `kill` never scheduled after `terminate` (`['terminate'] == ['terminate', 'kill']`), and the child's environment taken from `os.environ` (`QT_QPA_PLATFORM` present in the process's environment). Deviations: the status line says `Corrections for <WELL> · field <fov> came back from Motile Tracker.` when a return is waiting, because the notice that offers it is L7's; the failed text of an unreadable return has the lead `The corrections could not be read.` (the row names none); a return found by a press or after a restart is recognised by `returned/done.json` existing and by `bundle.json` naming a well and a field, not by reading the whole return, so a corrupt one is shown as waiting and L7's read reports it, with *Discard* as the way out (a live session's return is read in full, off the GUI thread, before `returned` is entered); a folder in the restart scan whose `bundle.json` names no field is logged and skipped; the failed notice is `_tr_session_notice`, built the first time it is needed and placed under the band, because `_tr_notice` is J3's; `send_field(self, well, fov)` takes no `ctx` (the object holds it), unlike the spec's `send_field(ctx, well, fov)`; the status line has one owner (`controller.refresh_status`, `TrackingState.summary`, `RoundTrip.status_text()` and its `status_changed` signal), so a failure blanks only the session's sentence; a failed or cancelled session terminates a process that is still running and a press is refused with `The previous Motile Tracker window is still closing. Try again in a moment.` while any earlier process runs; the bundle job looks for `returned/done.json` again just before it removes the folder and offers that return instead; `RoundTrip.destroyed` kills the processes, and the handlers check that the controller still exists; `bundle_compute.naming` is public; a live read of a return is kept as `RoundTrip.returned`; `dataset_changed()` is also called at the end of `build_tracking_tab`, once the status line exists, and not from `build_correct_button`; a `finished` with a crash status counts as a failure whatever its code; the failed text joins the launcher's message (or log tail) and `The full log is <path>.` with a newline. Added after review, each seen to fail by an `AssertionError`: a rejected live return ends a real `sleep` process (the process was still running), a press while a cancelled process runs starts nothing, a return that lands between the press and the bundle job is not removed, the job bridge is dropped when it lands, a return gone when read after the process ended fails, the live read is kept, the next waiting return is offered, the status line joins summary and session sentence, and deleting the page with a real process running raises nothing (only both guards removed together raise the `QTimer already deleted` error, so each is redundant with the other). Not run: a real Motile Tracker (L4 and L9 are still waiting for a host). |
| L7 | The return: compare, show the summary, write edits only on *Apply*, through `apply_track_ops` | done | `review/features/tracking/roundtrip_compute.py` (Qt-free: `compare`, `to_ops`, `summary`, `is_empty`, `load_and_compare`), `_return_controller.py` (`ReturnOffer`: the notice `_tr_return_notice`, *Apply*, *Discard*), and `_roundtrip_controller.py` (`_enter_returned` calls `ReturnOffer.offer`; `_set_state` hides the notice when the state leaves `returned`). Proved by `tests/test_tracking_return.py` (31 cases, pure: the worked example as the whole `Comparison`, the five ops with ids from a counter and the exact `summary` text; an identical graph; a re-parented child is one `link` and no `cut`; a child whose parent was deleted and not bridged is only the `delete`; two rows for one node raise with the exact sentence; the summary at 0, 1 and 2 of every clause and the all-zero text) and `tests/test_tracking_return_notice.py` (24 cases, the page through `build_page` and the real menu action, `FakeProcess`, the return written to the bundle the controller wrote: the notice's `lead()`/`text()` are the worked summary, `action_button().text() == "Apply"`, `close_button().toolTip() == "Discard"`, no edits file and the same Traces lines while it is shown, *Discard* leaves no edits file and no folder, *Apply* writes exactly nine operations (compared without ids and times) with one 32-hex `batch`, `source` `motile` and removes the folder, status `9 corrections applied to A01 · field 001.`, the store holds the cut, the bridge and the deleted cells, an operation that no longer applies gives `8 corrections applied ... 1 could not be applied.`, a `PermissionError` is said and notice and folder stay, pressing the send action with an unapplied return shows the notice and writes nothing, a return of another bundle and a two-parent return show their sentences with no *Apply*, an unchanged return has no *Apply*, the next waiting return is offered after *Apply* and after *Discard*, the read and the comparison are two `run_off_thread` jobs, and a spy shows `append_ops` was reached only from `apply_track_ops`). Break-it edits, each seen to fail by an `AssertionError` for the stated reason: a `cut` emitted beside a re-parenting `link` (four tests: the worked example and the re-parent case); deletions taken from the returned label stack and not from `links.csv` (`(('001', 'T2', 1),) == ()` in the erased-label case); a `delete` emitted for an added node (the worked example, three tests); *Apply* calling `append_ops` directly (`['apply'] == ['apply_track_ops']`, the nine-operation test, the unwritable-file test); the comparison applying the operations as soon as the notice is shown (eight tests, `assert not True` on the edits file); the bundle folder not removed (eight tests, `'returned' == 'idle'`); `offer_waiting_return` not called after *Apply* and *Discard* (`('idle', None, None) == ('returned', 'A01', '002')`); the comparison run on the GUI thread (the two-job test); *Apply* shown on an all-zero return. Deviations and choices, the user-visible ones also in section 7: `compare` takes a keyword `well` (the two-parents sentence names it, and the spec's signature has none); a rejected or unreadable return is a failure-severity notice with the lead `The corrections could not be read.`; `<n> correction applied` is singular at one; a write that raises is said in the status line and leaves the notice; a link whose parent is not earlier than its child is written and declined by the write path, but left out of the track derivation for decision 8a; `mask_tracks` is ordered by each track's first cell; the folder is removed on the GUI thread (`safe_rmtree`); before that the return is consumed (`returned/done.json` is renamed to `returned/consumed.json`), so a folder that cannot be removed (on Windows the launcher's log may still be open) is named in the status sentence and is never offered again, by the next offer, a press or a restart. **Fix round after review**, each seen to fail by an `AssertionError`: (1) an Apply that applied none of its operations keeps the notice and the folder and says why (`A01_out.zip cannot be read (boom), so corrections to A01 cannot be checked.` through the real button with `frame_checksums` raising; `None of the 9 corrections for A01 · field 001 could be applied, so nothing was written: the images may have changed since they were sent. Discard the return to dismiss it.` when every checksum differs); the guard replaced by `if False` gives `'0 correction...t be applied.' == ...` in both; (2) the consumed marker (`pass` for the rename: `'returned' == 'idle'`, the return offered again after the failed removal, both buttons); (3) the result sentence is joined with the next offer's (`9 corrections applied to A01 · field 001. Corrections for A01 · field 002 came back from Motile Tracker.`; without the join the status is only the second half); (4) a `cut` of each re-parented child is written before the links (`to_ops` without it: the swap and the three-way rotation apply 0 of 4 and 0 of 6, both declined as `the parent already has two daughters`; the same two links alone are declined in `test_without_the_cuts_the_engine_declines_both_links_of_a_swap`); (5) a read that lands after the offer ended is dropped (deferred `run_off_thread` stub; with the `current()` check removed from `landed` three tests show a notice, from `failed` one does); (6) `compare` is called inside the job (its precomputation on the GUI thread fails the test), the two rebuilt daughters have `start` `appeared` in the per-track table, and the changed tracks are listed by first cell (sorted by last cell: `T2... == T1...`); (7) a refresh that raises after a successful write is said as `9 corrections written to A01 · field 001, but the page could not be refreshed: boom.` and the return is done (`written = 0` gives `The corrections of ... could not be applied: boom.`). Not run: a real Motile Tracker (L4 and L9 wait for a host). |
| L8 | A changed mask deletes its track (decision 8a); an added cell is listed and not imported | done | `roundtrip_compute._masks_changed` (one pass per frame; a returned pixel counts for a cell only when it holds that cell's **node id**, never after `% base` on the frame) and `_mask_tracks` (`pipeline.track_tables.derive_track_columns` over the returned graph restricted to the cells that were sent; every cell of each track holding a changed mask), `to_ops` (those cells as `delete` with `why` `mask_changed`, after the cuts and links, skipping cells already deleted; nothing for an added node). Proved in `tests/test_tracking_return.py`: the three-generation lineage (P dividing into M and N, M into M1 and M2, one pixel removed from M at the middle timepoint): `mask_changed` is that one cell and `mask_tracks` is exactly M's three cells; after `apply_edits` with the ops and `derive_track_columns`, no cell of M is left, N carries P's `track_id`, M1 and M2 are tracked with an empty `parent_track_id`, and `report.deleted` is M's cells; an added node whose id's remainder equals a sent `nucleus_id` in its frame changes no mask; an added cell painted over a pixel of a sent cell does change that cell's mask; and in `tests/test_tracking_return_notice.py` the notice's `1 track (6 cells) will be deleted because a mask was changed.` and the six `mask_changed` deletes written on *Apply* (cell 7 of the fixture, indices 0 to 5) and `1 cell added in Motile Tracker is not imported.` with no operation for it. Break-it edits, each an `AssertionError` for the stated reason: the changed masks compared after `% base` on the whole frame (`(('001', 'T2', 3),) == ()` in the added-node case and `() == (('001', 'T2', 1),)` in the painted-over case); only the changed cell deleted (the lineage cases and the worked example: M's other cells are in `mask_tracks`' place as one-cell tracks); every track deleted, standing for deleting the changed track's relatives with it (the lineage cases fail on the exact tuple); an operation emitted for an added node (the worked example). Choices: the track derivation drops a returned link that does not go forward in time (writing it is declined by the write path); a child whose new parent is an added cell loses its old link and the new link is counted as not importable (section 7). |
| L9 | The launcher script is found as a file in a frozen app and from source | done | `tests/test_tracking_launcher_ships.py` (`test_in_a_frozen_app_the_path_is_under_meipass_not_under_the_module_file` fails with the `__file__`-only resolver; the spec loop names `review`; `test_the_full_profile_s_tracking_entry_contains_the_launcher`, which lands with J2: the `Tracking` entry of `profiles/full.toml` has exactly one path that contains the launcher, `review/features/tracking`; dropping that path fails it with `assert [] == ['review/features/tracking']`). No frozen build was made |
| L10 | One write path for corrections, usable by a future in-app editor: `apply_track_ops`, `remove_ops`, operation `id`/`source`/`batch`, and the viewer's handles | done | `review/features/tracking/controller.py` (`preview_track_ops`, `apply_track_ops`, `withdraw_track_ops`; the only callers of `append_ops` and `remove_ops`), `review/persistence/track_edits.py` (`edits_path` now finds the existing edits file under any spelling of the well label, as the store does, so a write lands in the file the store reads; `op_problem` shares the writer's own refusal rule with the preview), `_roundtrip_controller.py` (`field_ops`, `field_op_ids`, `RoundTrip.discard_corrections`, the menu's *Discard corrections of <WELL> · field <fov>* between *Cancel* and *Set Motile Tracker location…*). No refresh routine, store function or viewer method was added: the writers call `track_store.invalidate`, `track_join.apply_tracks_to_cache` (only when the well's frame is in the cache) and K1's `tr_refresh_well`. `id`, `source` and `batch` were already L1's (`append_ops` fills `id` and `written_at` and keeps the caller's `source` and `batch`); a test pins that they reach the file. Proved by `tests/test_tracking_edit_path.py` (21 tests), written as an editor would use it with no bundle, through the page's real `set_focus` and viewer: a cut of the cell under the scrubber (two Traces lines with the exact x-ranges, the Table listing `{1, <focused id>}` and one more track, the cache frame's `track_id` changed, the edits file holding one `app` op with a 32-hex `id`, `report.applied` that id), the withdrawal restoring the lines and leaving `{"format_version": 1, "ops": []}`, a `link` forking the Lineage view, a mid-track `delete`, a `delete` of every cell closing the viewer, a `link` whose parent is later declined with nothing written and no refresh, a mixed list saving only what applies, an id the writer would refuse (`my-op-1`, `""`) declined by the preview and never raising, `source`/`batch`/caller `id` kept, the menu's Discard removing every operation of one field (cuts and a `link`) with the exact sentence, the sentence counting what was removed (`1 of 2 corrections of A01 · field 001 could not be removed.`; `1 correction ... was discarded.`; an operation with no id named as left), a `PermissionError` and a too-new file said in the status line and never raised, Discard hidden for the field a Motile session has open, an archive spelled `A1_out.zip` still judging staleness, an unreadable archive declining everything with a problem, an `A1_edits.json` dataset where an apply and a discard use that file and no second file appears, the call order (write, `invalidate`, `apply_tracks_to_cache`, `tr_refresh_well`) for an apply and for a withdraw with the viewer still on its cell, two calls before the first refresh landed, and the AST guard over `PACKAGE_ROOTS` (any load of `append_ops`, `remove_ops`, `edits_path`, an import under an alias, a reference stored in a tuple, a string holding `_edits.json`; the two writers allowed by function name; a roster of allowed uses, each with its reason, one of them for `datasets/core/track_files.py`, which copies the file between datasets and writes no correction; a liveness test for the roster; six bite cases in `tests/test_guards_bite.py`). Each was made to fail with an `AssertionError` by one edit: the projection skipped (seven tests), save before preview (nine), `tr_recompute` in place of `tr_refresh_well` (four, the focus stays on track 1), the first anchor not kept for a second call, the discard taking every field's operations, `field_op_ids` reading only `cell`, the archive named `<WELL>_out.zip` by hand, `edits_path` returning only the canonical name, the writer's id rule not shared, the discard's `except` removed, the session gate removed, the sentence counting the ids asked for, and the plural fixed; an `append_ops` call in another module (the guard names the file and line). **`invalidate` is observable only through the call-order test.** Skipping it leaves every other test green, including the `A1_edits.json` ones: the store's signature reads the edits file by content, size and time, at the path it found, so the memo misses after any write that lands in that file. It is kept because that signature is the store's business and the write path should not depend on it. **Departures:** (1) `preview_track_ops` finds the archive by listing `*_out.zip` and comparing `canonical_well_label` of each stem, as `datasets/core/track_files._out_zip_of` does, not by `find_out_well_zips_in_dir`, whose pattern misses 384-well rows; an archive the store cannot read marks the whole well unreadable there, and the preview answers with every operation declined and `problem` set. (2) The Discard sentence is not singular-blind: `1 correction ... was discarded.`, `2 corrections ... were discarded.`; `<n> corrections applied` of L7 is its own row's. It is given to `RoundTrip` as its status sentence. A choice recorded in section 7: Discard is not offered for the field a Motile Tracker session has open. ARCHITECTURE.md has no Tracking section yet (row G2 writes it), so it is not touched here. |
| G1 | README_WellViewer: turning tracking on, what the host needs, the files, the Tracking page and viewer, correcting tracks with Motile Tracker and installing it, what tracking does not do | done | first part (heading `### Cell tracking`, its Contents line, `SECTION_BY_PAGE['Tracking']`, `README_SECTION_FEATURES['Cell tracking']`) landed with J2; the body is phase 6. The Analyze heading `### 11. Track cells` is not in `README_SECTION_FEATURES`, so a thin build's manual keeps it; the later part must map it. **Body written.** `README_WellViewer.md`: `### Cell tracking` now holds `#### What tracking is, and what the host needs`, `#### The tracking files` (the two column tables are `pipeline.track_tables.describe_columns()` pasted, held equal by `tests/test_track_tables.py::test_the_manual_s_column_tables_are_what_describe_columns_says`, watched failing when a meaning was reworded), `#### The Tracking page`, `#### The track viewer`, `#### Correcting tracks with Motile Tracker`, `#### The Datasets tools and tracks` and `#### What tracking does not do`; `### 11. Track cells` was rewritten from `analyze/tracking_controls.py` and `analyze/tracking_section.py` (every label and tooltip); `#### Tracking cells over time (remote runs)` sits under Install before `### Windows (from source)`; `tracks/` is in the output tree; `scripts/profile_build.py::README_SECTION_FEATURES` maps `11. Track cells` to Tracking, so a thin build drops it. Not documented because not measured: A1's install size and P1's GPU figures (the manual says so). The Python 3.11 requirement of Motile Tracker comes from §5.8 of this file, not from code. Tests: `scripts/test.sh tests/test_track_tables.py tests/test_help_topics.py tests/test_doc_version_sync.py tests/test_profile_build.py tests/test_tracking_is_wired_everywhere.py` and the docs lane **Review fixes.** Frame-interval order stated as clock, then labels, then typed value (manual and the form's tooltip); Merge Plates' exchange-file and log sentence corrected; in-place Concatenate's deletions stated; `README_H4_FEATURES` in `scripts/profile_build.py` drops the Install subsection from a build without Tracking (`tests/test_profile_build.py::test_a_build_without_tracking_keeps_no_reference_to_the_tracking_section`); round-trip folders, empty wells, button labels and disabled-state rules corrected; the manual-table test now reads every table row (watched failing on a non-word column name); dead first `SPECS` in `review/features/tracking/controls.py` removed |
| G2 | ARCHITECTURE: the pipeline modules, the files and their key, the per-well call, the env rule, the Tracking feature package, its services, the projector, the round trip | done | `_Docs/Markdowns/ARCHITECTURE.md`: new section 6.2m *Cell tracking* (pipeline modules, files and key, the per-well call, the env rule, wiring, fetch, store and projector, the page and viewer, the one write path, the Motile Tracker round trip, Datasets tools, removability); layout tree entries for `pipeline/`, `analyze/`, `datasets/core/` and the Review packages; the section 5.2 page table; section 5.6 rows for `track_store` and `track_join`; section 6.4 rows for `remote_fetch_tracks` and `remote_fetch_sidecar`; a section 6.6 paragraph on `aw_track_env_ready` and `TRACK_ENV_SHELL_HELPERS`; the 9.6 flow; five section 16 guard rows. Every named symbol and path was opened in the tree. Row D2 is described as the row states it (the launch guard supplies `--track_python`; an unready env leaves the well measured and marked skipped), without a symbol, because the guard's change is not in the tree. A1, P1 and L4's `--self-check` run are not claimed. *Tests:* `scripts/test.sh` with `ALLWELL_TEST_WORKERS=2`, files named in batches of at most ten, on the tree after the review fixes: `test_doc_version_sync`, `test_one_word_per_concept`, `test_docs_carry_no_conflict_markers`, `test_architecture_contracts`, `test_analyze_run_failure_visible`, `test_band_panels_open_in_the_inspector`, `test_change_scope` and `test_colour_and_split_by_variable`: 199 passed; `test_focus_claims_stay_measured`, `test_guards_bite`, `test_nanowell_display_page`, `test_no_dataset_copy`, `test_profile_build`, `test_shortcut_advertising`, `test_the_load_path_stays_small`, `test_validate_page`, `test_phone_mode_stays_in_views` and `test_track_step`: 1,138 passed, 3 skipped. The 177-file docs lane was not run to the end (it passes the 30-minute background limit). |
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
- B2: move static synthetic cells by known fractional drifts, slow, fast, with
  a jump and with empty frames, and assert every frame's estimate within half
  a pixel, and that the set of label values is unchanged after the
  correction. Give the synthetic image a large constant offset, as a camera
  does, so an estimator that reads the raw image fails the test the way it
  failed the probe.
- B5: the stitching rule is pure logic over per-tile edge tables, so it is
  tested without Trackastra: hand-built edge tables in which a cell walks across a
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
- J10 and K5 drive the real control (a mouse press sent to the canvas, the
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
  place of the tracking env; D2, D5 and E2 go in the remote lane against
  `tests/_fake_remote.py`, and D6 is tested in the fast lane through the
  form and the step. Assert the argv of the
  subprocess (the boundary, §7.4 #1), that a not-ready env leaves the well
  measured, sealed and marked skipped, that a stop mid-tracking leaves no
  record, and that a resumed run with nothing changed does not run the
  linker.
- E1 drives the real form control, not a seam beneath it (§7.6), and asserts
  the flag reaches the remote argv, and that a local target with tracking
  carried by a restored job is a run problem.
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

Choices made while building, each recorded in its row with the reason; the
build follows them unless the user says otherwise:

- **Length in steps (J4 against H4 and J6). Decided: a track and a cycle both
  count frames spanned.** A cell cycle's length counts every frame it spans, first
  to last inclusive (`cycle_frames`, H4; a correction linking across a gap makes
  it exceed `n_cells`), so a cycle spanning four frames 0.5 h apart lasts
  2.0 h, and J6's *Shortest cycle counted* compares that count. J4's
  *Shortest track* filter compared last index minus first, one fewer. The user
  decided that both count frames seen (N frames are N intervals, H4's rule), so
  the track side changed: `time_compute.frames_seen(steps)` is `steps + 1` (the
  value `span_frames` stores), `traces_compute._kind` and
  `motility_compute.kept_tracks` compare it with the box (`kept_tracks` leaves out a one-frame track for any box of 1 or more, and keeps it only at 0, where Motility draws a lone cell as a mark), and *Shortest track
  for displacement* goes through `kept_tracks`, so it counts the same way (it
  is a track's length, not a lag; *Longest lag* is a lag and is unchanged). The
  `steps` column, `span_frames`, the pipeline's columns and the files' schema
  are unchanged. The hours conversion (`steps * hours`) is the one the cycle
  box uses and stays, so a value in hours means the same duration for a track
  and a cycle. The defaults stay (4 frames, 2.0 h; 10 frames, 5.0 h for
  displacement), so a default box now keeps tracks of exactly four frames, which
  it left out before. A saved plot's stored `min_steps` (or `msd_min_steps`)
  loads as it was written and now keeps tracks one frame shorter than it did.
- **The cell-cycle axis label (J6).** `Cell cycle (h)`, word for word J8's
  column header as H4 rules, against DESIGN §3.3's `Cell-cycle length (h)`.
- **Divisions column notes (J6)** are on two lines (`10 complete` / `of 10
  born`) so neighbouring columns do not overlap; DESIGN shows one line.
- **Divisions per starting cell (J6)** counts the divisions of every track,
  including tracks that appeared after the first timepoint, over the cells
  present at the start, so the curve can pass 1.
- **An empty field (B8).** A field with no cell in any frame is `skipped`, so
  a well whose every field is empty exits 3 (the reasons for exit 3 now say
  so).
- **Lineage property in the exchange archive (F1).** The GEFF metadata
  declares no `track_node_props`; adding a `track_id` node property and
  `track_node_props={"tracklet": "track_id"}` would let GEFF tools read
  lineages. Not built, because the spec does not ask for it.
- **The re-export Merge plates points to (C6, F1).** Merge plates logs "export
  them again from the Tracking page" for a renamed well's exchange archive,
  and F1's specification says it provides that re-export, but no row builds a
  Tracking-page export, and the desktop application does not install geff,
  zarr or networkx, so `write_export` cannot run on the desktop as it stands.
  Either a row gains the action and the desktop dependency, or C6's sentence
  is reworded (for instance, to running tracking for the well again).
- **Lineage view (J5).** With no focused track the largest lineage is drawn
  and the status names it; a lineage with no included track is not listed; a
  track with no included cell keeps its place, drawn grey, and is counted
  nowhere; typed Properties color limits survive a change of lineage and the
  caption states them.
- **Line width and the line hierarchy (J11).** The style pass gave every
  Traces line the one Properties ▸ Line width (1.8 pt by default), so the
  caption's "Thick line … thin lines" was false. Built: the track, well-mean
  and group-mean lines of the Traces, Divisions and Motility figures carry a
  weight (`_aw_line_weight`, their DESIGN §3.1 width over the default 1.8),
  and the style pass multiplies Line width by it. At the default the widths
  are exactly DESIGN's (0.6, 1.0, 2.6 pt); Line width at twice the default
  doubles all three. This reads "Line width sets the single-track width" as
  "scales the hierarchy": at the default a single track is 0.6 pt, not 1.8.
  The alternative, tagging those lines no-override and listing `line_marks`
  under `lacks`, was not built.
- **The focused track does not follow Line width or Line style (J11).** Its
  line (2.2 pt) is drawn over a dark casing (3.8 pt), so both are fixed, as
  the Lineage rails are; changing Line width leaves the focus and its casing as
  they are while the other lines scale.
- **Picking is vertex-only (J10).** As the spec says, a click picks a track only within six logical pixels of one of
  its vertices, so a click between two vertices picks nothing; on the fixture the vertices are about 73 to 92 px
  apart, so most of a line is not clickable. The alternative is the distance to the nearest point on each segment,
  which would make the whole line clickable (the timepoint would then be the nearer end's). The spec's "6 px" is read
  as logical pixels: the radius is scaled by the canvas's device pixel ratio, since matplotlib's Qt events and
  `transData` are in physical ones.
- **A focus click redraws the figure (J10).** The redraw loses a zoom or pan the user made with the toolbar (a press
  while Pan or Zoom is on is left to the toolbar, but a click made after zooming still redraws). The alternative is to
  keep the axes limits across a focus-only redraw.
- **The scrubber's cursor is the plot's foreground colour, not white (K5).** The spec says a white dashed line; white on the publication theme's white ground would not show, so the line and its ring are the plot's foreground on each theme (light on the screen's dark ground, dark on publication), a screen/publication pair that a capture repaints.
- **The cursor ring ignores Properties' line and marker settings (K5).** The ring is a mark of the scrubber's position, not a series, so its marker, size and edge stay fixed whatever Marker style, Marker size or Line width say, as the focus marks do; the dashed line is not in data coordinates and is left alone by the style pass for that reason.
- **The viewer's frame cache is keyed without the dataset, and emptied when one loads (K1).** The key K4 states is `(well, field, timepoint, nucleus, channel, source, side)`, which names no dataset, so two datasets with the same well and field would share entries. Rather than widen the key, `tr_on_dataset_loaded` calls `TrackViewer.forget_images()`, which empties the cache and the loaders' dictionary, after it closes the viewer. The alternative is a dataset token in the key, which would keep entries of a dataset that is no longer open.
- **A no-image result is cached only when it is definitive (K4).** The spec says a frame with no image shows "No image was
  found". `frame_load` returns `None` for a missing frame and also for a scan that raised, a scan cut short and an image that
  would not decode, and those are not permanent (`frame_load` itself declines to cache them). The viewer passes `scan_misses`,
  `partial_scans` and a new `decode_errors` set to `load_frame_array`, keeps a `None` only when all three stayed empty (the
  folders are there, the walk finished, none holds the frame), and otherwise shows "The images for <WELL> could not be read just
  now; they are read again on the next visit." and keeps nothing; the relatives' cards do the same. The alternative is the
  spec's reading, one sentence and one cache for every `None`, which pins a share that dropped for the session and names it a
  missing image. The mask is covered the same way: `frame_load.load_mask_array` takes the same optional `decode_errors` set, and a mask that was
  found and would not decode leaves the frame's picture drawn without an outline, says "The cell's outline could not be read just now." in
  the note under the filmstrip while that frame is on show, and is not kept; a mask the folders do not hold stays kept and says nothing.
- **One bad frame no longer fails its batch (K4).** The spec has a batch as one job; a frame that raised used to fail all eight of
  its batch. `load_frames` now catches per frame, so the others paint and are cached and only the bad one shows "The frame could
  not be read (<message>)." and is not cached. A job that raises outside a frame still fails its whole batch the old way.
- **A typed brightness range is dropped on a change of track, Channel or Source (K1).** The spec does not say. The range was typed against one track's pixels in one channel, and a range that silently stays would be wrong for the next; Auto and a new typed range are the way back. A refresh of the same track keeps it. The alternative is to keep the typed range until Auto is pressed.

- **`3 h` or `3.0 h` in the viewer (K1, K2).** Two sites of the spec write a time with one decimal: K1's `<t>` in the facts line and the position label (`hours with one decimal and h`), and K2's gap placeholder `No image at 03h00m (3.0 h).` and its test line. The viewer writes `3 h` and `1.5 h` through `util.timepoint.hours_label`, the interface's one spelling, which `tests/test_a_timepoint_is_written_one_way.py` holds app-wide; writing `3.0 h` would need an exemption for the viewer, and the viewer would then be the one place that spells a whole number of hours differently from every other page. The alternative is that exemption, and the change is one function in `film_compute.time_text`.
- **Scatter's Show track is decided once, on each `show_cell` (K3).** As the spec says, the button is shown or hidden
  when a cell is shown and not again, so while the popup stays open it can be stale after a Tracking edit, a new
  dataset load or a change of tracks: a button offered for a cell that has since left its track presses into the
  sentence "This cell is in no track.", and one hidden for a cell that has since joined a track stays hidden until
  another cell is picked. The alternative is to ask `tracking.track_of` again on the dataset-loaded and tracks-edited
  events.
- **Scatter sends the CSV's spelling of the field (K3).** The popup's address carries the row's own `fov` text, which
  a CSV may hold as `1` where the image names say `001`; `show_track` and `track_of` normalise it, so the track is
  found either way, but a service that compared the text literally would not match. The viewer's *Open in
  Segmentation* sends the raw `001` from `current_cell()`.
- **Discard is not offered for the field a Motile Tracker session has open (L10).** While the session is
  `starting`, `open` or `returned` for a field, the menu does not list *Discard corrections* for that field: L7 judges a
  returned operation against the bundle's base, and withdrawing saved operations underneath would change what
  "unchanged" means. Other fields' corrections can still be discarded. The user may prefer to allow it and let L7 compare
  against the corrected links.
- **What the return's notice says where the spec is silent (L7, L8).** (a) A return that cannot be read or that is
  rejected (another bundle's files, a node with two parents) is shown in the same notice strip as a *failure* notice
  (red) with the lead `The corrections could not be read.` and its sentence, and no *Apply*; *Discard* removes the
  folder. The spec gives the text and no lead or colour. (b) A return whose every count is 0 is shown as an
  information notice, `<WELL> · field <fov>: nothing was changed.`, with *Discard* only. A return that only adds cells
  still offers *Apply*, which writes nothing and says `0 corrections applied to <WELL> · field <fov>.`, because the
  spec removes *Apply* only when every count is 0. (c) The status sentence after *Apply* is singular at one:
  `1 correction applied to ...`. (d) When writing fails (a file a newer All-Well wrote, a folder that cannot be written)
  the status line says `The corrections of <WELL> · field <fov> could not be applied: <reason>.`; the notice and the
  folder stay, so the user can try again or discard. (e) A returned link that goes to a cell no earlier than its child
  is not an error of the whole return: it is written as the `link` it is and is counted under `could not be applied`
  when the write path declines it. (f) A child whose new parent is a cell the editor added loses its old link (a `cut`)
  and the new link is counted as not importable: the user did remove the old link, and the new one cannot be imported.
  (g) An *Apply* that applies none of its operations (the pipeline was re-run after the field was sent so every frame
  differs, or the images cannot be read to check them) writes nothing and keeps the notice and the folder, with the reason
  in the status line; *Discard* is the way out. A return with nothing to write (only added cells) is still finished.
  (h) After *Apply* or *Discard* the status line keeps the result sentence, and when another return is waiting it is
  followed by that return's own sentence. (i) A finished return is marked by renaming `returned/done.json` to
  `returned/consumed.json` before the folder is removed, so a folder that cannot be removed is not offered again.
  (j) Departure from the spec's "one `link`, no `cut` beside it": a child moved from one surviving parent to another is
  written as a `cut` of its old link and then the `link`. The edit engine declines a link to a parent that already has two
  daughters, so two dividing parents swapping a daughter would each decline the other's link in either order; the cut
  breaks that cycle. The notice still counts one link added, and the corrections count in the status sentence counts
  operations, so a re-parent is two of them.

The Traces band is one row at the desk's 916 px, by the user's decision (row J12). Its five controls and the Correct
tracks button asked for about 930 px and the window gives 916, so the band wrapped to a second row. The user chose a narrower
control over collapsing one or accepting a second row. The Time axis choice reads *Real time* and *Since birth* (180 px
where *Acquisition time* made it 219, measured in the app's own fonts), and the Tracks choice *All tracks*, *Whole movie* and *Born in movie*
(a dataset with no frame interval labels its Shortest track box in frames, which is 33 px wider than in hours, and the Time axis alone left
that band 8 px short), and the Time axis tooltip keeps the full wording: *Real
time: x is the acquisition time of the timepoint. Since birth: each track starts at the division that made it, so only tracks born in the
movie are drawn.* Channel, Property, Tracks and Shortest track keep their labels and widths. `DESIGN_PENDING` no longer
holds the band (`tests/test_every_page_renders.py` runs `band_is_one_row` on `Tracking/Traces` and its Display page at the
desk), and `_Docs/design/tracking/DESIGN.md` still names the option *Acquisition time*; the control's tooltip is the place
that wording lives now.

The command-length problem (row D8) was closed by the user's decision: the composed batched launch is written to
`<run dir>/launch.sh` over ssh stdin and the PTY launch is a short fixed command that sources it, instead of cutting
text out of the launch or raising the transport's cap. The launch text, the driver and its behaviour are unchanged.

Two design questions raised by the review of rows D3 and D7 were put to the user and answered:

1. **GPU memory between the segmenter and the linker: the linker runs on the CPU.** Whenever this worker's Cellpose is
   on a GPU (`pipeline.nanowell_parallel.gpu_in_use`, the worker's own loaded model, not a setting), the launcher adds
   `--device cpu` to the step's argument list (`pipeline/tracking_launch.py::_step_argv`); a run whose segmentation is
   not on a GPU (StarDist on Linux, or no GPU) leaves `--device` at `auto`. The Torch cache release that D3 made before
   the step (`release_cellpose_gpu_cache`) is dropped: it acted only when a Cellpose model was on a GPU, which is the
   case that now runs the linker on the CPU, so it freed memory nothing was going to use. The caller's own release in
   the `finally` of `process_well_zip_task` stays, for the next Cellpose load. **Not measured on a real GPU host**: how
   much slower the CPU linker is than the GPU's is row P1's measurement, taken on a host whose Cellpose is on the GPU.
2. **A suspend does not discard a well's segmentation: checkpoints are kept.** A well a suspend leaves unsealed because
   its tracking was cut off (stopped in the step, waiting for the lock, or just finished) keeps its per-field
   checkpoints (`pipeline/fov_checkpoint.py::release_staging` now removes staging only for a well that is whole *and*
   sealed), so the resume re-tracks it and does not segment its fields again
   (`tests/test_track_launch_lock.py::test_a_resume_after_a_suspend_in_tracking_tracks_the_well_without_segmenting_it_again`).
   The staging stays only for a run suspended through a request file (the remote paths), as before.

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
   "implemented" is not `done`. A test that §4's table says lands with a
   later row is not part of this: the row is `done` without it, and the
   later row's commit adds the test and its name to both Evidence cells.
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
  of timepoints (§9.1a decision 1: the union of the timepoints of the
  nuclear images in `in/<WELL>.zip` and of the `_labels` members of
  `<WELL>_out.zip`), counted from zero. It is the only frame number used
  anywhere.
- **Link table.** A `pandas.DataFrame` with columns `fov, timepoint,
  nucleus_id, prev_timepoint, prev_nucleus_id, corrected_row_px,
  corrected_col_px` (`prev_nucleus_id` nullable `Int64`, `prev_timepoint` a
  nullable string, the two positions `float64`), one row per cell. Dtypes,
  row order and the on-disk form are in §9.3.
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
  (`test_track_tables.py`, `test_track_step.py`, `test_track_env.py`,
  `test_track_env_readiness.py`, `test_track_pipeline_info.py`,
  `test_track_launch.py`, `test_track_launch_lock.py`,
  `test_track_progress.py`, `test_track_remote_guard.py`,
  `test_track_remote_fetch.py`, `test_track_resume.py`,
  `test_track_digest.py`, `test_track_finished_note.py`,
  `test_track_export.py`, `test_track_files.py`,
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
found the choices below unstated or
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
   image that was sent. It was run against `funtracks` 2.2.1 (§3): the
   exported labels were the node ids, as int32, and a mask with no node
   came back as 0. The launcher's self-check asserts the decoding on an
   unedited frame, so a later `funtracks` that relabels differently is
   caught on the user's machine.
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
   the bundle folder. The stripping is a new function,
   `child_environment` (L5); the app has none, since everything it
   spawns today is its own interpreter. States: idle, starting, open,
   returned, failed. It is `failed` when the process ends without
   `returned/done.json`: after exit code 0 the page says the window was
   closed without sending anything back, and after any other it shows
   the launcher's own error or the log's last lines. *Cancel* terminates
   it. Changing dataset or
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

### 9.1b Rulings on names and shapes shared between sections

The row specifications cite these as "(ruling N)". They fix the names,
shapes and conventions that more than one section uses, so that rows written
by different people meet.

1. **Field token.** On disk (links, tracks, record keys, edit operations,
   bundle, frame checksums) and in `WellTracks`, `fov` is the raw token exactly
   as the pipeline writes it in the per-cell CSV (for example "001"). The join
   normalises both sides only inside the merge, on a temporary key; nothing
   stored or returned holds a normalised field. Operations, previews and
   "field 001" in user text use the raw token.
2. **`WellTracks`** is a frozen dataclass with exactly: `well`, `record` (the
   parsed record dict), `links`, `table`, `field_states` (fov -> state),
   `deleted` (frame of addresses removed by edits), `ops` (the operations read
   from the edits file), `edit_report` (`EditReport` from
   `review/domain/track_edits.py`: `applied`, `not_applicable` with reasons,
   `stale`, `unknown`, `problem`). There is no `edit_counts` and no separate
   state object; counts are read from `edit_report`. `apply_track_ops` and
   `withdraw_track_ops` return the `edit_report` of the store's rebuilt entry.
3. **Field status in the record** is one of `tracked`, `skipped`, `failed`
   only. Whether a field was split at gaps is its `gaps` list; whether it was
   tiled is its `tiling` object. A failed or skipped field carries `reason`
   (never `error`). In a failed or skipped field: `timepoints` is the list
   found if frames were listed, else `[]`; `gaps` `[]`; `shape_px` null;
   `labels_digest` the digest if the labels were readable, else null; `drift`
   `{}`; `tiling` null; counts 0. In provenance, `weights_hash` and
   `trackastra_version` are null when they could not be read. Review adds the
   derived states `stale` and `unverified` to `tracked`; "usable" means
   `tracked` or `unverified`.
4. **Provenance keys** are C10's: `mode`, `model`, `drift_correction`,
   `weights_hash`, `trackastra_version`, `frame_interval_min`,
   `nuclear_token`. Modes are `greedy`, `greedy_nodiv`, `ilp`.
5. **Signatures used across sections** are the defining row's:
   `track_table(cells, *, well_timepoints, fields, edge_margin_px)` (C8);
   `field_digests(out_zip, *, schema, sep)` (C2);
   `load_well_tracks(out_dir, well, *, schema, sep)` (C3), whose Review callers
   read `ctx.state.dataset.pipeline_info["schema"]` and `["separator"]`.
   `ctc_rows(links, timepoints)` takes the well's ordered timepoints.
6. **The synthetic dataset (J13)** is built with those signatures and keys;
   its second field has non-zero cumulative drift; its raw frames are uint16;
   `append_ops` is not used to build its optional edits file with incomplete
   operations: the builder writes complete operations (id, source,
   written_at).
7. **`append_ops`** fills a missing `id` and `written_at` itself and rejects
   an operation with no kind or address; callers need not complete them.
8. **Viewer handles.** `current_cell() -> tuple[str, str, int] | None` is
   `(fov, timepoint, nucleus_id)`; `focused_track() -> tuple[str, int] | None`
   is `(well, track_id)`. The edit row is registered as
   `_tr_viewer_edit_row`, object name `TrackViewerEditRow`. The viewer has no
   `reload()`.
9. **One refresh path.** `apply_track_ops` and `withdraw_track_ops` (L10) do,
   in order: write through the persistence module;
   `track_store.invalidate(out_dir, well)` (defined in C3);
   re-project the well's track columns; call
   `controller.tr_refresh_well(ctx, well)` (defined in section 9.7), which
   recomputes the page's data for the well, keeps the focus if the focused
   track still exists (calling `set_track` again) and clears it otherwise, and
   redraws. L10 defines no second refresh routine.
10. **A step across a skipped timepoint is not counted** in `path_px` or
    `mean_step_px` (C8), before and after an edit. A `link` across a gap joins
    the tracks and leaves the path length the sum of the counted steps.
11. **Exit codes of `python -m pipeline.tracking`.** 0: finished; 3: wrote a
    record in which every field is skipped; anything else, including
    argparse's 2: failure. The launcher reads the record as this run's only
    after 0 or 3.
12. **The edits file** is written only by `append_ops` and `remove_ops` in
    the persistence module, which only `apply_track_ops` and
    `withdraw_track_ops` call. Section 5 wording follows this.
13. **Deterministic files.** The gzip tables are written with an empty header
    filename and zero mtime so the same table gives the same bytes from any
    process.
14. **Moved helpers keep their signatures.** `_is_nuclear_filename` moves
    with its positional signature unchanged.
15. **`--tile_max_cells`** reaches `track_well` and `track_field(max_cells=)`,
    the key, and the record's `parameters["tile_max_cells"]`.
16. **`check_ids_fit`** is called in `track_field` after the labels are read;
    a field that fails it is `failed` with the message as `reason`. There is
    no `export_refused` key.
17. **Order.** Section 4 is the one place order is stated. A test that needs
    a later row lands with the later row, and each specification says so
    ("this test lands with X"). L10 comes before L7; L5's tests of the
    discard action and of the session states land with L6 and L10; the
    command-line tests of A4 and A5 land with B8; B4's no-link-across-a-gap
    test lands with B8; `weights_path` is defined in A4 with no dependency on
    B3; `well_timepoints` is defined in B1's commit; K2's gap test lands with
    L2; D6 follows E1; J10 is split so that J5 depends only on the focus
    state, not on the viewer.
18. **Design conflicts.** *Correct tracks…* is in the page's band, not in the
    viewer. Hover tooltips and hover thickening are not part of this work.
    The rail icon is `move`. DESIGN.md says the same.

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
This row's commit adds `install_tracking_deps` and its call only; the call
to `prepare_tracking`, and that name in the step-list test below, are added
by A4's commit, which is the one that defines the function.

*Readiness.* In `services/remote_conda.py`: `TRACKING_IMPORTS: tuple[str,
...] = ("trackastra", "motile", "geff")` (what the step imports beyond what
`PIPELINE_IMPORTS` and `CELLPOSE_IMPORTS` already probe; `geff` is the
module F1 writes with, and that it imports under that name is **to confirm
in A1**. `geff` is deliberately in this tuple and not in
`TRACKING_REQUIRED_IMPORTS`: it has no requirement line of its own and
arrives as a dependency of Trackastra (§3), so the install probe, which
checks what the requirements file pins, does not name it, while readiness
checks everything the step imports. A host can therefore be complete by
the probe and not ready by this helper, and the helper's `AW_NOT_READY`
sentence is what says which import failed), `TRACK_SELFTEST_MARKER = ".allwell_track_selftest"`,
`TRACK_MARKER_DISTS: tuple[str, ...] = ("trackastra", "motile", "torch")`,
and a shell helper in a new constant `TRACK_ENV_SHELL_HELPERS`, not part of
`CONDA_ENV_SHELL_HELPERS` (which `_conda_env_guard` inlines into every run's
command, where the Windows command-line limit leaves no room for it):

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
step by name and asserts the exact list: this row adds
`install_tracking_deps` to its stub loop and its expected list, and A4 adds
`prepare_tracking` after it. The existing stub returns `None`; the stub for
`install_tracking_deps` must return `True`, or `prepare_tracking` is never
reached and never listed.

`tests/test_track_env_readiness.py` (remote lane; skipped without `bash`),
with the `remote` fixture of `tests/test_remote_env_readiness.py` copied
and its `make_env` given two more arguments: `modules` defaulting to
`PIPELINE_IMPORTS + CELLPOSE_IMPORTS + TRACKING_IMPORTS`, and `dists:
dict[str, str]`, each written into the env's `stubs` folder as
`<name>-<version>.dist-info/METADATA` with the three lines
`Metadata-Version: 2.1`, `Name: <name>`, `Version: <version>`. The stub
`python` puts that folder on `PYTHONPATH`, so `importlib.metadata` finds
the versions and no real package is needed. A helper runs `bash -c` on
`TRACK_ENV_SHELL_HELPERS + 'aw_track_env_ready "<prefix>"; echo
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

**A4 — weights.** *Depends on:* B1 (the module exists), A3. It uses
nothing of B3; B3's `link_stack` uses this row's `weights_path` and
`weights_root`, so this row is committed before B3. *Files:*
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
  holding `config.yaml`, `model.pt` and `train_config.yaml` as regular
  files directly inside it (`from_pretrained` skips its download for an
  existing folder and then reads all three, so a folder with only some of
  them would fail at the first tracked well); otherwise raises
  `TrackingUnavailable(f"weights for {model} are not on this host: run
  Bootstrap")`, with `(the folder <path> lacks <names>; delete it)` added
  for a folder holding some weights but not all three, and `(... holds no
  weights; delete it)` for an empty one; `fetch_weights` removes either
  kind of folder before it downloads. It never creates anything and imports nothing heavy.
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
  1. The flag is dispatched by B8's `main`, so the flag, and any test
  that runs the command, land with B8; `fetch_weights` itself lands here.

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
elsewhere); and, landing with B3 because it calls `link_stack`,
`test_link_stack_asks_for_weights_before_importing_trackastra`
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
patched to a temp folder); this test lands with B8, as does the
`--self_test` flag, and this row's commit adds the functions above. One
test, `test_the_real_linker_passes_the_
self_test`, starts with `pytest.importorskip("trackastra")` and asserts
`self_test() == {"greedy": "ok", "ilp": "ok"}`; it skips in every lane
here, and the PR body says so. *Break it:* write the marker
unconditionally; the second test fails. *Review:* both modes run; the
bootstrap runs the self-test after the fetch. `build_parser` and `main` already exist from row A4 with `--fetch_weights` and a failing `--self_test`; extend them.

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
and no other third-party package (the repository's own standard-library-only
helpers in `util/` and `pipeline/incremental_keys.py` are imported as the
rows name them); it is Qt-free, is imported by the step, by Review and by
the Datasets tools, and is **not** imported by `process_microscopy.py` (so
the pipeline process does not import pandas for it). It joins
`_REQUIRED_REMOTE_FILES` in the commit that creates it (B6, decision 20).
All of this runs in the fast lane, and no test file of this section joins
a roster in `tests/_lanes.py`, with one exception: C11's
`tests/test_track_remote_fetch.py` drives the remote fetch and joins the
remote roster. Test file: `tests/test_track_tables.py` unless a row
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
`TILE_MAX_CELLS = 400`, `TRACKS_DIR = "tracks"`, `FIELD_STATUSES =
("tracked", "skipped", "failed")` (the only values a field's `status`
takes in a record), and the column tuples below.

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
what makes a read equal a write), compressed with gzip at level 6 with a
header that holds no file name and a modification time of 0, so one table
gives the same bytes from any process and under any file name. pandas'
own `compression=` argument cannot do this: it writes the name of the file
it was handed into the gzip header, and that file is the staging file,
whose name carries the process id. So the writer opens the staging file
itself and writes through `gzip.GzipFile(filename="", mode="wb",
compresslevel=6, mtime=0, fileobj=<the staging file, opened "wb">)`
wrapped in `io.TextIOWrapper(…, encoding="utf-8", newline="")`, and calls
`frame.to_csv(<the text wrapper>, index=False, lineterminator="\n")`
(checked here with pandas 2.2: two names, equal bytes, header flag byte 0). A reader reads every column as text with `keep_default_na=False` and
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
  It is also NaN for a track with a step across a skipped timepoint: its path
  leaves that step out while its net distance spans it, so the ratio could pass
  1, and it is never clipped.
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
that table is `{"complete": 1, "born": 2}`. The table for this test is a
per-track frame written by hand with exactly those three rows, not one
derived from links, because a link table that contains a division always
yields the daughters as further born tracks. *Break it:* H1: drop the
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
| `provenance` | object | `mode` (str: `greedy`, `greedy_nodiv` or `ilp`), `model` (str), `weights_hash` (str, or null when the weights could not be read), `trackastra_version` (str, or null when it could not be read), `drift_correction` (bool), `frame_interval_min` (number or null), `nuclear_token` (str) |
| `parameters` | object | `edge_margin_px` (int), `tile_max_cells` (int, the value the step was run with), `node_id_base` (int), `drift_sign` (the string `"corrected = raw + drift"`), `filename_schema` (str), `filename_sep` (str) |
| `columns` | object | `describe_columns()` |
| `fields` | object | field token to the object below |

Each value of `fields`:

| Key | Type | Holds |
|---|---|---|
| `status` | str | `tracked`, `skipped` or `failed`, and no other value (`FIELD_STATUSES`). A `tracked` field has rows. That it was linked as more than one run is read from `gaps` (not empty), and that a tile plan was used from `tiling` (not null); neither is a status |
| `reason` | str or null | why, for `skipped` and `failed`; null otherwise |
| `timepoints` | list of str | the timepoints the field has a label image for, in order |
| `gaps` | list of str | every well timepoint not in `timepoints`, in order |
| `shape_px` | `[rows, cols]` or null | the field's image shape (decision 4) |
| `drift` | object | timepoint token to `[row, col]`, numbers rounded to 3 decimals (an integer-valued entry is as good as any), cumulative, one entry per item of `timepoints`; all `[0, 0]` with drift correction off. A reader accepts any finite number and refuses one that is not finite, naming the field and timepoint |
| `drift_not_estimated` | list of str | timepoints whose shift was carried from the previous frame because a frame held no cell (B2) |
| `tiling` | object or null | `{"rows": int, "cols": int, "overlap_px": int}` when tiled |
| `n_cells`, `n_unlinked`, `n_two_parent_conflicts`, `n_cells_shifted_out` | int | cells with a row; cells with no link in either direction; cells the stitch gave two parents (B5); cells whose mask the drift shift pushed wholly outside the frame (B2) |
| `labels_digest` | str or null | C2; null only when the field's label members could not be read |

A `skipped` or `failed` field carries every key, with these values:
`reason` the sentence (the key is `reason` for both statuses; there is no
`error` key); `timepoints` the field's listed timepoints when its frames
were listed, else `[]`; `gaps` `[]`; `shape_px` null; `drift` `{}`;
`drift_not_estimated` `[]`; `tiling` null; the four counts 0; and
`labels_digest` the field's digest when its labels were readable, else
null. One function builds such an entry, so the step writes it one way:
`untracked_field(status: str, reason: str, *, timepoints: Sequence[str] =
(), labels_digest: str | None = None) -> dict`, raising `ValueError` for a
status other than `skipped` or `failed`. Its test,
`test_an_untracked_field_has_every_key_and_the_stated_values`, compares
the result with the literal dictionary for both statuses, and passes the
entry through `build_record`.

One optional top-level key is written only by the launcher
(`pipeline/tracking_launch.py::write_not_tracked_record`, rows D2 and D7),
which knows no field: `not_tracked`, `{"status": "skipped" | "failed",
"reason": str}`, in a record whose `timepoints` is `[]` and whose
`provenance`, `parameters`, `columns` and `fields` are `{}`. `build_record`
never writes it. A reader that finds it treats the well as having no
tracks, for that reason. `RECORD_FORMAT_VERSION` is duplicated as a
literal in the launcher, which may not import this module;
`tests/test_track_launch.py` holds the two equal.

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
position `12.346`); `test_two_writes_are_the_same_bytes` (one links frame
written as well `A01` and as well `B02`, so through two file names: the
two files' bytes are equal, and in each the header's flag byte, at offset
3, is 0 and the four bytes at offsets 4 to 7 are zero);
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
no such frame (for a caller that needs one frame; L2 and L3 take the
whole mapping from `frame_checksums`, once). `field_digests(out_zip, *,
schema, sep) ->
dict[str, str]` maps each field to the first 20 hex digits of the SHA-256
of its frames' checksum strings joined by `"\n"`, encoded as UTF-8, in
timepoint order (decision 3). The member's name is not hashed.

`labels_match(record: Mapping, fov: str, labels_digest: str) -> bool`: the
record has the field, its status is `tracked`, and its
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
`provenance["nuclear_token"]` is not a key either, and the roster gives
the reason: the labels are segmented from the nuclear images, so a run
with another token writes other label images and `labels_digest` already
differs. A record whose `weights_hash` or `trackastra_version` is null
matches no value passed, so its fields are never current.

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

The Datasets tools already keep or drop the block by this rule (row C6,
`datasets/core/track_files.py`); C11 does not repeat it.

*The fetch side.* A remote run ends with the app pulling the host's
`pipeline_info.json` over the local one, in
`services/remote_fetch.py::FetchedOutputVerifier.verify`: `info_path =
run.local_output_dir / "pipeline_info.json"`, then `prior_user_blocks =
read_user_blocks(info_path)` before the pull and
`restore_user_blocks(info_path, prior_user_blocks)` after it.
(`verify_and_cleanup` is a method of `RemoteRunner` in
`services/remote_runner.py` and is not edited.) The host wrote that file in a run
directory that holds only this run's wells, so its own
`carry_tracking_block` had nothing to carry. Decision 16 is therefore
applied again here: on the line that reads the prior user blocks, also
read the prior `tracking` block (`read_tracking_block(info_path) -> dict |
None`, in `pipeline/tracking_launch.py`, `None` for a missing or
unreadable file); after the pull and the user-block restore, call
`carry_tracking_block_into(info_path, prior, run.local_output_dir /
"tracks")`,
which writes `prior` into the pulled file when that file has no `tracking`
key, `prior` is not `None` and the folder holds at least one
`*_record.json`, and otherwise leaves the file alone. The provisional
sidecar pulled early in the run is replaced by this one and needs no
handling of its own. Add to the tests, in
`tests/test_track_remote_fetch.py` (remote roster):
`test_a_later_remote_run_without_tracking_keeps_the_block` (local file
with a block and a local `tracks/A01_record.json`; the pulled file has
none; after verification the local file's `tracking` equals the earlier
block) and `test_it_is_dropped_when_no_record_is_here`. *Break it:* skip
the call; the first fails.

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
`max_nucleus_id >= base`. `track_field` (B8) calls it with the largest
value in the field's label stack, after the labels are read and before
anything is estimated or linked, and `track_well` makes that field
`failed` with the message, alone, as its `reason`. Such a field has no
rows in the tables or in the exchange archive, and the record says why;
there is no separate key for it. `fits_editor(max_timepoint_index: int,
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

The module imports the standard library, numpy, pandas and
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
list[str]) -> int | None` and `is_nuclear_filename(name: str, stem: str,
nuclear_token: str, channel_idx: int | None, sep: str) -> bool`, with
their signatures (positional, `stem` included) and bodies unchanged.
`process_microscopy.py` keeps its two private names as one-line bindings
(`_grouping_channel_idx = channel_slot`, `_is_nuclear_filename =
is_nuclear_filename`), so its positional calls do not change.

§4 states the order the rows are committed in, and this section does not
restate it. Where a test named in a row needs a later row, the row says
which row the test lands with. B6 is not a commit of its own (decision
20).

**B1 — reading.** *Depends on:* C2. *Files:* `pipeline/tracking.py`,
`util/schema.py`, `process_microscopy.py` (the move above).

`list_well_frames(in_zip: Path, out_zip: Path, *, schema, sep,
nuclear_token: str) -> WellFrames`, a frozen dataclass with `timepoints:
tuple[str, ...]` (the well's, decision 1: `well_timepoints`, specified
under B4 and written in this row's commit), `labels:
dict[str, list[LabelFrame]]` (`track_tables.label_frames`), and `raw:
dict[str, str]` mapping the base name of each nuclear image in `in_zip` to
its member name. An input member counts when
`util.image_exts.is_run_input_member(name)` is true (which leaves out
directory entries, `.DS_Store`, AppleDouble `._*` files and `__MACOSX/`)
and `util.schema.is_nuclear_filename(base, Path(base).stem, nuclear_token,
channel_slot(<the parsed schema>), sep)` is true; members may sit in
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
image_itemsize: int) -> int` returns `n_frames * rows * cols * (2 * (4 +
image_itemsize) + 4 + 4)`: the label and image stacks, each held raw and
drift-corrected, plus what `Trackastra.track` allocates on top of the
arrays it is given (Trackastra 0.5.3: an `np.zeros_like` of the label
stack, 4 bytes a pixel, and a `float32` copy of the image stack, 4 bytes a
pixel). `stack_limit_bytes() -> int` returns the smaller of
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
(`process_microscopy._is_nuclear_filename is
util.schema.is_nuclear_filename` and `process_microscopy.
_grouping_channel_idx is util.schema.channel_slot`; and, called
positionally as `find_image_groups_in_zip` calls it, the function answers
one literal true and one literal false case with a channel-slot schema,
and one of each with `channel_idx=None`, the substring fallback).
*Break it:* sort timepoints as strings (the `T2`, `T10` order fails);
find the raw frame by field and timepoint among every input image (the
second channel's image is read and the pixel assertion fails). *Review:*
no predicate judges a member it is not entitled to (CLAUDE.md §7.1).

**B4 — timepoints and gaps.** *Depends on:* B1. `well_timepoints` is
specified here and **written in B1's commit**, because B1's
`list_well_frames` calls it; its test,
`test_the_well_s_timepoints_are_the_union_of_raw_and_labels`, lands with
B1 too. This row's commit adds `field_gaps`, `split_at_gaps` and the
other tests.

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
`test_no_link_crosses_a_gap`, which lands with B8 (through B8's
`track_field` with a linker
that links every cell to the nearest cell of the previous frame it is
given: no row at `T5` has a `prev_timepoint`, and the cells at `T5` and
`T6` carry timepoint indices 4 and 5 when encoded with `node_id`, not 3
and 4). *Break it:* return one run from `split_at_gaps`; the
runs-are-cut test fails at this row's commit, and the no-link test once
B8 is in. Take the union over label frames only; the failed-everywhere test
fails.

**B2 — drift.** *Depends on:* B1.

`estimate_drift(labels: np.ndarray) -> tuple[np.ndarray, list[int]]`:
`labels` is a field's `(T, Y, X)` stack over **all** its timepoints in
order, gaps ignored, so one field has one coordinate system and a
correction that links across a gap measures a real distance. Returns
`drift`, `(T, 2)` `float64` rounded to 3 decimals, and the list of frame
indices whose shift was not estimated. `drift[t]` is the **cumulative**
`(row, col)` shift, a number of pixels, that registers frame `t` onto the
first frame that holds a cell. Sign (decision 4): the content of frame `t`
is moved by `+drift[t]` to line up with it, so `corrected position = raw
position + drift[t]`. The image is never read. The estimator, exactly:

- *Input.* The binary masks `labels > 0`. Each mask's Fourier transform is
  computed once (`np.fft.fft2` of the mask as `float32`) and reused by every
  lag that measures against it; the library is called with
  `space="fourier"`.
- *Frames used.* Only frames that hold a cell, taken in order, `k = 0 …
  n−1`. The first such frame is the origin, drift `(0.0, 0.0)`.
- *Measurements.* For each `k` and each lag `L` in `(1, 2, 4, 8, 16, 32)`
  with `k − L ≥ 0`, `s(k, L) = d[k] − d[k − L]` is the first return value of
  `skimage.registration.phase_cross_correlation(ref, mov, upsample_factor=20,
  normalization=None, space="fourier")` with `ref` the transform of cell
  frame `k − L` and `mov` that of cell frame `k`. `normalization=None` is
  required: the library's default (`"phase"`) recovered none of five known
  shifts on discs with cell jitter.
- *Solve.* A linear least-squares solution for `d[1 … n−1]`, per axis,
  from all the measurements, then 3 reweighting passes: each measurement is
  weighted 1 when its residual (the Euclidean norm over the two axes) is at
  most 1 px and `1 / residual` otherwise, and the system is solved again. A
  lag whose two frames share few cells is then an outlier and is
  down-weighted. Each solve is of the normal equations `AᵀWAx = AᵀWs`, `W`
  the squared row weights, which are symmetric and banded (the bandwidth is
  the largest lag), solved with `scipy.linalg.solveh_banded` for both axes at
  once, so the cost is linear in the number of frames: 2,000 frames took 43
  to 70 s and 420 MB with a dense `lstsq`, and 0.04 s here. `scipy` is
  already in every environment this runs in (scikit-image, which the
  correlation needs, requires it, and `pipeline/background.py` imports it).
- *Empty frames* are outside the system: the lags span them. An empty frame
  takes the previous frame's drift and its index is returned in the list; an
  empty frame before the first cell frame takes `(0.0, 0.0)` and is listed.
  A field with no cell frame is all `(0.0, 0.0)` and every index is listed.
  One cell frame is the origin and nothing else; two use only lag 1.
- *Unrelated frames.* A cell frame every one of whose measurements has a
  correlation error (`phase_cross_correlation`'s second return value) above
  0.9 (`DRIFT_UNRELATED_ERROR`) shares almost no cells with the frames it was
  measured against, and is treated as an empty frame: it takes the previous
  frame's drift and is listed. The error is about 0.25 between two views of
  the same cells, 0.4 to 0.65 with 1 to 3 px of per-cell jitter or a third of
  the cells replaced, 0.94 with 12 of 40 cells kept and 0.98 between unrelated
  fields. The fit's residuals cannot find such a frame: its measurements all
  agree with one another, because its neighbours are copies of one another,
  so a replaced frame came back 148 px wrong and unlisted before this.
- *Memory.* At most the last 33 frames' transforms are held (the largest lag
  plus the frame being measured), never the whole stack's, as `complex64`
  (264 MB at 1024 × 1024 against 528 MB as `complex128`).
- *Limit.* Phase correlation is circular, so a shift of more than half the
  field between two frames wraps: on a 320 px field a true shift of 170 px is
  returned as the other way round (−150), with the wrong sign, and nothing
  here can tell. Plate-imager drift is a few pixels; a stage that jumps by
  more than half a field is not corrected, and this is a stated limit and not
  a defect to fix.
- *Precision.* The drift is a float rounded to 3 decimals in the record and
  everywhere it is carried (`add_positions` adds it to the raw centroid).
  It is rounded to whole pixels only where the label and image stacks are
  shifted for the linker, in `correct_stacks`.

Why not each frame against the previous one: a step of under half a pixel
rounds to zero and is never seen, every step's error is added to the next,
and on 200 static-cell frames at 512 × 512 the worst error was 123 px for
that estimator and 1.6 px for this one.

`apply_shift(a: np.ndarray, d_row: int, d_col: int) -> np.ndarray`: a new
array of the same shape and dtype with the content moved by `(d_row,
d_col)` and zeros where nothing moved in; integer slicing only, no
interpolation, so every surviving label value is unchanged.
`correct_stacks(stacks: FieldStacks, drift: np.ndarray) ->
tuple[np.ndarray, np.ndarray, int]` rounds each frame's drift to whole
pixels, applies it to labels and images and returns them with the number of
cells whose mask no longer has any pixel in the frame (the record's
`n_cells_shifted_out`). Such a cell still gets a row (B7 builds rows from
the **uncorrected** masks) with no link. With drift correction off the step
uses a zero `drift` and the stacks as read. A cell's recorded position is
its raw centroid plus the float drift; the stacks the linker and the tiler
read are shifted by the rounded one, so the two differ by under half a pixel.

`pipeline/track_tables.py` reads a record's drift entries as numbers
(`add_positions`, `track_table`) and refuses one that is not finite, naming
the field and timepoint.

*Tests.* Cells are 40 discs of radius 7 on a 320 × 320 field, static, seen
by a camera that moves; each test asserts that **every** cell frame's
estimate is within 0.5 px per axis of the true cumulative drift:
`test_a_drift_of_a_fifth_of_a_pixel_a_frame_is_followed_for_forty_frames`,
`test_a_drift_of_six_tenths_of_a_pixel_a_frame_is_followed`,
`test_a_diagonal_drift_is_followed_on_both_axes` (0.35 px a frame along
(0.6, 0.8)), `test_a_twenty_pixel_jump_does_not_disturb_the_frames_around_it`
(0.2 px a frame plus a jump at frame 15, 30 frames),
`test_a_few_frames_of_mostly_other_cells_are_reported_and_do_not_drag_the_frames_around_them`
(three frames whose masks are mostly other cells: listed, carrying the
previous drift, the rest within 0.5 px),
`test_a_replaced_frame_is_reported_and_carries_the_previous_drift`,
`test_a_drift_of_a_few_hundredths_of_a_pixel_a_frame_is_followed_by_the_long_lags`
(0.03 px a frame for 80 frames, 0.2 px with lags to 32 and 0.69 px to 8),
`test_the_banded_solve_matches_the_dense_least_squares_on_noisy_outlier_ridden_measurements`
and `test_the_banded_solve_matches_the_dense_one_on_the_measurements_of_a_real_stack`
(a dense `lstsq` oracle, 1e-9), `test_two_thousand_frames_are_solved_in_a_bounded_time`,
`test_a_measurement_a_few_pixels_off_is_down_weighted_from_one_pixel_on`,
`test_the_stacks_are_shifted_by_the_drift_rounded_not_truncated`,
`test_the_transforms_held_in_the_window_are_single_precision`,
`test_an_empty_frame_in_the_middle_is_reported_and_the_lags_span_it` (frame 8
of 20 empty; the list is exactly `[8]`),
`test_a_field_that_starts_empty_has_its_first_cell_frame_as_the_origin`
(frames 0 to 2 empty: `(0.0, 0.0)` and listed),
`test_the_documented_sign_and_independent_jitter_are_recovered_within_a_pixel`
(the shifts `(3, −5)`, `(−7, 2)`, `(12, 9)` with independent, not balanced,
±2 px jitter per cell, seeds 0 to 9, 1 px),
`test_one_cell_frame_is_the_origin_and_two_are_measured_by_one_lag`,
`test_the_drift_is_stored_to_three_decimals_and_not_as_whole_pixels`,
`test_no_more_than_thirty_three_frames_transforms_are_held_at_once` (a spy on
the transform sees 60 transforms made and at most 33 alive at once),
`test_the_image_is_never_read` (the function takes no image; `correct_stacks`
on an image with a constant offset of 30,000 returns that image shifted,
values intact), `test_a_shift_keeps_every_label_value`,
`test_a_cell_pushed_off_the_frame_is_counted`, and in
`tests/test_track_tables.py` the float, non-finite and not-a-pair-of-numbers
drift tests (`"1.5"` and an entry of three numbers are refused).
*Break it:* the previous-frame rounded estimator (the first five fail);
only lag 1 (the same five fail); rounded integer drift (the 0.2 px fixture's
0.5 px tolerance fails); the sign flipped (every fixture fails); no
reweighting passes (the mostly-other-cells test and the solver tests fail);
the transforms kept for the whole stack (the memory test fails);
`DRIFT_UPSAMPLE = 1` (the diagonal fixture's 0.25 px bound fails); truncating
in `correct_stacks` (the rounded-not-truncated test fails); the full-weight
threshold at 5 px (the down-weighting test fails); lags `(1, 2, 4, 8)` (the
slow-drift test fails); a dense `lstsq` solve (the 2,000-frame test fails);
`complex128` transforms (the precision test fails). *Review:* no interpolation
anywhere; the masks, not the image, are what is registered.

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

`cell_centroids(labels: np.ndarray) -> pd.DataFrame` with columns `t` (the
frame's index in the stack passed, `int64`), `nucleus_id` (`int64`), `row`
and `col` (`float64`, the mean row and column of the mask's pixels) and
`area` (`int64`, pixels): one row per label present in a frame, label 0
left out, ordered by `t` then `nucleus_id`, by `np.bincount` per frame, no
per-cell loop. It takes no timepoints, since `t` indexes the stack. It is
the one centroid function of the step. Called on the corrected stack it
feeds tiling, which reads `t` as it is. Called on the uncorrected stack it
feeds C9 after `track_field` converts it: `fov` is `stacks.fov` in every
row, `timepoint` is `stacks.timepoints[t]`, and the frame handed to
`add_positions` holds `fov`, `timepoint`, `nucleus_id`, `row`, `col`.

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
once; the clause that, through B7 and C7, the cell has one `track_id` is a
test that lands with B7);
`test_a_link_from_a_tile_that_does_not_own_the_earlier_cell_is_dropped`
(offered only by the non-owner: absent from the result);
`test_two_parents_keep_the_heavier_link_and_are_counted` (the lighter
link is in the tile listed **first**, so "first tile wins" keeps the wrong
one; count is 1); `test_equal_weights_go_to_the_later_cell_s_owner`;
`test_a_division_is_not_a_conflict` (count 0, both children kept).
*Break it:* keep edges from every tile (the dropped-link test fails);
resolve conflicts by tile order (the heavier-link test fails); count by
core (the window test fails).

**B3, B7 — linking and mapping.** *Depends on:* B5 (the edge table) and
A4 (`weights_path` and `weights_root`, which A4 defines without needing
this row). A4's `test_link_stack_asks_for_weights_before_importing_
trackastra` lands with this row.

`graph_to_edges(graph) -> pd.DataFrame`: an edge table from the graph
`model.track` returns. For each graph edge `(u, v)`, `t_prev` and
`id_prev` are node `u`'s `time` and `label` attributes and `t_next`,
`id_next` node `v`'s; node ids and node order are never used. Trackastra
0.5.3's nodes carry `time`, `label`, `coords` and a `weight` that is the
constant 1 (it is not a score); the link probability is the **edge's**
`weight` (its own reader uses only that). So `weight` is the edge's `weight`
attribute when it has one, else NaN, and a node's weight is never read.
That `time` is the frame's index in the stack passed is **to confirm in
A1**. An edge whose `time` values are not
`t_next > t_prev` raises `TrackFormatError`.

`link_stack(images: np.ndarray, labels: np.ndarray, *, mode: str, model:
str, device: str = "auto") -> pd.DataFrame` is the only function that
imports Trackastra and Torch to link; the other import of Trackastra in the
module is A4's `fetch_weights`. The frame indices it returns are positions in
the stack it was given: when the step links one run of a field split at a
gap (B4), it adds the run's first frame's position in the field to every
index before the links meet `cell_centroids`, `tile_labels` or the table,
which all count frames from the field's first. In order: `ValueError` for a `mode` not in
`MODES = ("greedy", "greedy_nodiv", "ilp")` or a `device` not in `("auto",
"cpu", "cuda")`; `weights_path(model)` (raising `TrackingUnavailable`
before any import); import `torch` and `trackastra`, an `ImportError`
becoming `TrackingUnavailable(f"the tracking environment cannot import
{name}: run Bootstrap")`; for `mode == "ilp"` import `motile` in the same
way (`model.track` imports its ILP module lazily, so without this a missing
`motile` or a broken solver escapes as a bare `ModuleNotFoundError`),
naming motile; a `device` of `"cuda"` when `torch.cuda.is_available()` is
false raises `TrackingUnavailable("cuda was asked for but this host has no
usable GPU")` (Trackastra would fall back to the CPU by itself while the
cache key and the record said cuda); resolve `auto` to `"cuda"` when
`torch.cuda.is_available()` and `"cpu"` otherwise;
`Trackastra.from_pretrained(model, device=device,
download_dir=str(weights_root()))`; `model.track(images, labels,
mode=mode)`, taking the first element of the returned pair; return
`graph_to_edges(graph)`. The loaded model is cached in a module-level
dictionary keyed `(model, device)`, so a well loads it once.

`edges_to_links(edges: pd.DataFrame, cell_ids: Sequence[np.ndarray],
timepoints: Sequence[str], fov: str) -> pd.DataFrame` (B7): `cell_ids[t]`
is the array of label values present in the **uncorrected**
`labels[t]` (de-duplicated and sorted by the function, so an unsorted
caller gets the same rows; an id that is not positive raises
`TrackFormatError` naming the frame and field); `timepoints[t]` is that frame's token. Returns a frame with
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
`test_an_edge_s_weight_is_its_own_and_a_missing_one_is_nan_never_the_node_s`
(every node has weight 1; one edge with a weight and one without: `[0.9,
NaN]`); `test_a_cell_walking_across_a_tile_boundary_has_one_track_id` (B5's
clause; this test lands with B7: the edge table `stitch` returns for B5's
walking cell, mapped by `edges_to_links` and given its `track_id` by C7,
has one id for all three frames); `test_every_cell_gets_a_row` (edges that leave out one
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
    [--tile_max_cells INT]
python -m pipeline.tracking --self_test
python -m pipeline.tracking --fetch_weights
```

`--filename_schema`, `--filename_sep` and `--nuclear_token` are the
pipeline's own spellings (`pipeline/cli_args.py`) and take the values the
pipeline used after its own normalisation, so D1 passes them through.
`--mode` defaults to `greedy`, `--model` to `general_2d`, `--device` to
`auto`, and `--tile_max_cells` to `TILE_MAX_CELLS` (an integer of at
least 1: the cell count in one frame above which a field is tiled, B5);
the first seven are required unless `--self_test` or
`--fetch_weights` is given, and argparse's own error (exit 2) reports a
missing one; like every exit code other than 0 and 3 (below) it is a
failure, after which a record on disk is not this run's. `MODES` and `MODELS` are the `choices`.

`PROGRESS_FIELD = "Well {well}: tracking field {i} of {n}"` and
`PROGRESS_DONE = "Well {well}: tracked {k} of {n} fields"` are module
constants; D4 imports them. `i` counts from 1 over the well's fields in
ascending string order (decision 5), and the field line is printed, and
flushed, before each field whether it is linked or carried. `k` is the
number of fields whose status is `tracked`.

*Trackastra is not quiet, and stdout is the progress channel.* In 0.5.3 it
prints to stdout (`"already downloaded, skipping."` when a model is loaded,
and ILP statistics during `ilp`), calls `logging.basicConfig(level=INFO)` at
import, and its tqdm bars write to stderr. So that "stdout equals the
progress lines" holds, `main` redirects stdout (and the root logger's
handlers' stream) around the model load and `track`, to stderr or to the
log, and the linker is given a no-op `progbar_class`; the redirect covers
exactly the call into Trackastra and is restored in a `finally`. A test
patches `link_stack` with a stand-in that prints, and asserts stdout still
equals the progress lines. (`link_stack`, B3, does not pass `progbar_class`
today: B8 adds it with this redirect.)

`track_field(stacks: FieldStacks, well_timepoints: Sequence[str], *, mode:
str, model: str, drift_correction: bool, device: str = "auto", max_cells:
int = TILE_MAX_CELLS) -> tuple[pd.DataFrame, dict]` returns the field's
link table with corrected positions and its record entry without
`labels_digest`. In order: `check_ids_fit(int(stacks.labels.max()),
NODE_ID_BASE, fov=stacks.fov)` (F2), whose `TrackingRefused` propagates;
`estimate_drift` on the whole stack (or zeros);
`correct_stacks`; `cell_centroids` on the uncorrected stack (for C9) and
on the corrected one (for tiling); `split_at_gaps`; `plan_tiles(…,
max_cells=max_cells)` on the corrected centroids of the whole field, so
one plan serves every run; for
each run of two or more frames, `link_stack` on the corrected run, whole
or per tile through `tile_labels` and the image window, with each tile's
edges moved to whole-stack frame indices and then `stitch`; concatenate
the runs' edges; `edges_to_links`; `add_positions` (with the uncorrected
centroids converted as B5 states). The entry's `status` is `tracked`, its
`gaps` are `field_gaps`' and its `tiling` is the plan's grid and overlap,
or null with no plan. `FieldSkipped` and `TrackingRefused` propagate to
the caller.

`track_well(*, in_zip: Path, out_zip: Path, tracks_dir: Path, well: str,
schema: str, sep: str, nuclear_token: str, mode: str, model: str,
drift_correction: bool, interval_min: float | None, device: str = "auto",
tile_max_cells: int = TILE_MAX_CELLS, exchange: Callable | None = None) ->
dict` does the well and returns the record it wrote; `main` passes the
`--tile_max_cells` value. It raises only for a fault outside any field:

1. `list_well_frames`, `field_digests`, and the existing record through
   `read_record` when there is one. An existing record that raises
   `TrackFormatError` or `TrackFormatTooNew` is logged in one line and
   treated as absent, so the well is tracked whole and the unreadable
   record is replaced. An archive that cannot be opened raises here, before
   anything is written.
2. `weights_hash(model)` and `linker_versions()`; the record's
   `trackastra_version` is `linker_versions()["trackastra"]`, or null when
   that is `""`. `TrackingUnavailable` here is caught and ends the well
   with the **all-skipped record**: every listed field's entry is
   `untracked_field("skipped", <the exception's message>, timepoints=<the
   field's listed timepoints>, labels_digest=<its digest>)` (C10), the
   links and the table are empty (so `write_well_tracks` removes any
   tables), and `provenance["weights_hash"]` is null when `weights_hash`
   is what raised. The record is written and returned; nothing is
   re-raised.
3. For each field, in order, after its progress line: when
   `field_is_current(old_record, fov, labels_digest=…, mode=…, model=…,
   weights_hash=…, trackastra_version=…, drift_correction=…,
   tile_max_cells=tile_max_cells)` holds and the old links file reads, the
   field's **stored** columns are taken from the old links file and its
   record entry is copied as it is; otherwise `read_field_stacks` and
   `track_field(…, max_cells=tile_max_cells)`, whose entry gains the
   field's `labels_digest`. `TrackingUnavailable` (from `link_stack`) is
   handled first and is not per field: it ends the well with the
   all-skipped record of step 2, fields already linked in this run
   included. `FieldSkipped` makes the entry `untracked_field("skipped",
   <its message>, timepoints=…, labels_digest=…)`. `TrackingRefused`
   (F2's check) makes it `untracked_field("failed", <its message>, …)`,
   the message alone. Any other exception from one field makes it
   `untracked_field("failed", "<ExceptionType>: <message>", …)`, the
   traceback goes to the log, and the well goes on.

   Reuse also declines when the stored record's `format_version` differs from the current one, and when the field's gaps recomputed against the well's current timepoint list differ from the gaps stored in its entry: a timepoint added to the well by another field leaves this field's label digest unchanged while making its stored gaps and links stale. Both are keys in `tests/test_reuse_is_keyed_completely.py`.
4. Concatenate every field's link table and run `derive_track_columns` on
   the **whole well** with the record's `field_timepoints`, then
   `track_table`. Track ids are thus renumbered across carried and new
   fields by the one rule; a carried field's ids can change when another
   field's track count does, which is why ids are never stored anywhere
   but these files.
5. `build_record`, with `parameters["tile_max_cells"]` the value this
   function was passed and `provenance["nuclear_token"]` the token it was
   passed, and `write_well_tracks(…, exchange=(lambda path:
   exchange(path, well=well, links=links, record=record)) if exchange is
   not None else None)`, so the exchange callable `main` passes has F1's
   signature `write_export(path, *, well, links, record)`.

`main(argv: Sequence[str] | None = None) -> int` parses, dispatches
`--self_test` (A5) and `--fetch_weights` (A4), else calls `track_well` and
prints the done line. Exit codes, read from the record `track_well`
returned: **3** when it has at least one field and every field's status
is `skipped` (missing weights, an environment that cannot import,
every field refused, or every field empty: a field with no cell in any
frame is `skipped`), so the record on disk is this run's and the well
has no tracks; **0** for every other record written, with `failed` or
`skipped` fields or none; **1** on any exception, after printing it.
Argparse exits 2 by itself. The launcher (D1) reads the record as this
run's only after 0 or 3. `if __name__ == "__main__": raise SystemExit(main())`. `build_parser` and `main` already exist from row A4 with `--fetch_weights` and a failing `--self_test`; extend them.

*`--self_test` (A5's functions).* It first does `marker.unlink(missing_ok=True)` with `marker = Path(sys.prefix) / SELFTEST_MARKER_NAME`, so a self-test killed by the out-of-memory killer, a segmentation fault or SIGKILL never leaves an old marker saying the environment is ready; then runs `self_test(device="cpu")`, prints `self-test <mode>: <result>` per mode, and calls `write_selftest_marker(marker, results, linker_versions(), device="cpu")`, exiting 0 when it returned True and 1 otherwise. `--self_test` has no device option. B8 adds `test_the_self_test_command_removes_the_marker_before_linking` (`link_stack` patched to assert the marker is already gone, with `sys.prefix` patched to a temp folder holding an old marker), and flips `test_the_self_test_flag_fails_loudly_until_it_is_built`, which pins A4's stub.

*Tests.* `main([...])` run in-process on zips the test builds (two fields,
`"1"` and `"2"`, six timepoints, field `"2"` missing one), with
`link_stack` patched to a nearest-centroid linker that returns an edge
table and counts its calls, and `weights_hash` and `linker_versions`
patched to constants: `test_the_three_files_are_written_and_read_back`
(the links file has one row per mask of both fields and the literal
`track_id` of two named cells; the record's field `"2"` has status
`tracked`, a null `tiling` and the literal `gaps`);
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
`test_missing_weights_write_a_skipped_record_and_exit_3`
(`weights_hash` raising `TrackingUnavailable`: exit 3, every field's
entry equal to the literal dictionary, with `status` `skipped`, `reason`
that sentence, `timepoints` the field's own, `gaps` `[]`, `shape_px`
null, `drift` `{}`, `tiling` null, the counts 0 and `labels_digest` the
field's digest; `provenance["weights_hash"]` null; no links file);
`test_tile_max_cells_reaches_the_key_and_the_record` (a run with
`--tile_max_cells 5000`: the record's `parameters["tile_max_cells"]` is
5000; a second run with 4000 calls the linker for every field again and
writes 4000; a third with 4000 calls it for none; and `track_field`,
wrapped by the test, received `max_cells=4000`);
`test_a_field_with_an_id_over_the_base_is_failed_with_the_sentence` (one
label of 1,000,000 in field `"1"`: exit 0, field `"1"` is `failed` with
`reason` equal to F2's message exactly, the linker is never called for
it, field `"2"` has rows);
`test_every_field_skipped_for_memory_exits_3` (`read_field_stacks`
patched to raise `FieldSkipped` for both fields);
`test_an_unreadable_old_record_is_replaced`;
`test_a_missing_required_flag_is_argparse_s_error`. Three tests specified
in earlier rows land with this commit, because they run `main` or
`track_field`: A5's `test_the_self_test_command_exits_1_and_leaves_no_
marker`, a test of `main(["--fetch_weights"])` for A4 (`fetch_weights`
patched to raise `TrackingUnavailable`: the error is printed and the exit
code is 1), and B4's `test_no_link_crosses_a_gap`. This commit also adds
`"pipeline/tracking.py::track_well": "track_tables.field_is_current"` to
`DECISION_SITES` (decision 20), and
`tests/test_reuse_is_keyed_completely.py::test_every_reuse_decision_is_
registered` passes with it. *Break it:* always re-link (the call-count
test fails); derive per field and concatenate (the numbered-as-one-well
test fails with colliding ids); catch `TrackingUnavailable` per field (the
exit-3 test fails); pass the constant to `field_is_current` (the
tile-max-cells test's second run links nothing); drop the `check_ids_fit`
call (the over-the-base field gets rows). *Review:* the step never writes or reads the edits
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
`pipeline/tracking.py` with B1, which creates it,
`pipeline/tracking_launch.py` with D1, `pipeline/file_lock.py` with D3,
which creates it, and `requirements-remote-tracking.txt` with A2. The row
is `done` when the last of the five is in. *Tests:* that guard,
`test_architecture_contracts.py::test_pipeline_is_self_sufficient`, and
one assertion added to `tests/test_remote_manifest.py`,
`test_the_tracking_modules_are_sent`, naming the four modules and the
requirements file literally (each name is added to the assertion in the
commit that adds the file). *Break it:* remove
`pipeline/track_tables.py` from the manifest; both the guard and the named
assertion fail.

### 9.5 The remote run (D), the form (E), export (F1)

These rows share a few facts that are stated once here.

- **The step and the launcher.** "The step" is `python -m pipeline.tracking`
  (row B8), which runs in the `allwell-cellpose` environment and is the only
  code that imports Trackastra. "The launcher" is
  `pipeline/tracking_launch.py`, which the pipeline's own interpreter imports;
  it imports nothing heavier than the standard library,
  `pipeline.suspend`, `pipeline.file_lock`, `util.json_write` and, lazily
  and inside the one function that needs it,
  `pipeline.nanowell_parallel.release_cellpose_gpu_cache`. It does **not**
  import `pipeline.track_tables`, at module scope or lazily: that module
  imports pandas, and the pipeline process imports neither (§9.3). The
  launcher therefore reads a record with `json` and builds the four file
  names itself, and a test holds its names equal to
  `pipeline.track_tables`' path functions.
- **Where the files go.** `tracks_dir` is `output_dir / "tracks"`. Every file
  is named with the well label exactly as `process_well_zip_task` receives it,
  which is the spelling `<well_label>_out.zip` already uses, so a well's
  archive and its tracking files always agree on the spelling. Readers on the
  Review and Datasets side find a well's files under any spelling by
  canonicalising the stem (C3, C6).
- **The option keys.** The run options the form collects, the argparse
  destinations and the keys Review restores from `pipeline_info.json`'s
  `execution_options` are the same four names: `track` (the linking mode, or
  the empty string when tracking is off), `track_model`, `track_no_drift`
  (a boolean) and `track_interval_min` (a string on the form, a float or
  `None` in the parser). `track_python` exists only on the host's command
  line.
- **Lanes.** A test file named here is in the fast lane unless the row says it
  joins a roster in `tests/_lanes.py`. Files that drive `services/remote_*`
  join `REMOTE_FILES`. No test in these rows spawns `ssh` or `rsync`; they
  use the `offline_transport` fixture or `tests/_fake_remote.py`.

**D1 — the call.** *Depends on:* B8 (the step and its flags), C1 (the record
writer), D8 (committed together, decision 20). *Files:* `pipeline/cli_args.py`,
`process_microscopy.py` (`main`, `process_well_zip_task`),
`pipeline/tracking_launch.py` (new).

*Flags* (`pipeline/cli_args.py::build_parser`, in their own argument group
"Tracking"): `--track` with choices `greedy`, `greedy_nodiv`, `ilp` and
default `None` (absent means off); `--track_model` with choices `general_2d`,
`ctc` and default `general_2d`; `--track_no_drift` (`store_true`);
`--track_interval_min` (`type=float`, default `None`); `--track_python`
(`default=""`). Beside `nanowell_options_from_args`, add
`tracking_options_from_args(args, error) -> dict | None`. It returns `None`
when `args.track` is `None`. It calls `error(...)` (the parser's `error`, as
the nanowell function does) when `--track` is combined with
`--nanowell_format` ("--track cannot be combined with --nanowell_format:
nanowell runs are not tracked") or with `--incremental` ("--track cannot be
combined with --incremental: a run that fills in what is missing adds to wells
without running them again, and a well that gained timepoints can only be
tracked whole. Choose a full re-run (Redo it), or leave tracking off."), and when `--track_interval_min` is given and is not greater than
zero. Otherwise it returns a plain dict of picklable values:
`{"mode": str, "model": str, "drift": bool, "interval_min": float | None,
"python": str, "nuclear_token": str, "schema": str, "sep": str}`, where
`schema`, `sep` and `nuclear_token` are the filename schema string, the
separator and the nuclear token as the pipeline uses them after its own
normalisation (decision 2; the values `main` passes to
`write_pipeline_info`), and `drift` is `not args.track_no_drift`.

*How the options reach the worker.* `process_well_zip_task`'s signature does
not change. `main` puts the dict into the shared keyword template under the
private key `_track`, on the line that sets `_nanowell`, and
`process_well_zip_task` reads it with `shared_kwargs_template.get("_track")`,
exactly as it reads `_nanowell`. Keys that start with an underscore are
already filtered out before the template reaches `process_image_group`.

*The call site.* In `process_well_zip_task`, on the path that is not
nanowell and not incremental, after `compress_images_to_zip` has written
`<well_label>_out.zip` and immediately before `record_well_settings`:

```
status = track_finished_well(well=well_label, in_zip=zip_path,
                             out_zip=out_zip, output_dir=output_dir,
                             options=shared_kwargs_template.get("_track"),
                             log=log)
if status == "suspended":
    return records, failed
```

The call is made only when `records` is non-empty; a well that produced no
cells has no label images worth linking, and the launcher is not called and
logs nothing. The nanowell branch returns before this point and never
reaches it. The incremental branch never reaches it either: the parser
refuses the combination, and the remote runner strips `--incremental` from
the host's command line anyway.

*The launcher.* `track_finished_well(*, well, in_zip, out_zip, output_dir,
options, log) -> str` returns one of `"off"`, `"tracked"`, `"skipped"`,
`"failed"`, `"suspended"` and never raises: its whole body is inside one
`try`, and an unexpected exception is handled as D7's failure. With
`options` `None` it returns `"off"` and touches nothing. Otherwise it builds
this argument list, in this order, and nothing else:

```
[options["python"], "-m", "pipeline.tracking",
 "--in_zip", str(in_zip), "--out_zip", str(out_zip),
 "--tracks_dir", str(output_dir / "tracks"), "--well", well,
 "--filename_schema", options["schema"],
 "--filename_sep", options["sep"],
 "--nuclear_token", options["nuclear_token"],
 "--mode", options["mode"], "--model", options["model"]]
+ (["--no_drift"] if not options["drift"] else [])
+ (["--interval_min", repr(options["interval_min"])]
   if options["interval_min"] is not None else [])
```

These are the step's flags as row B8 defines them. `--device` is not
passed; the step's default `auto` applies.
The subprocess is started with `subprocess.Popen(argv, cwd=CODE_DIR, env=env,
stdout=PIPE, stderr=STDOUT, text=True, encoding="utf-8", errors="replace")`,
where `CODE_DIR = Path(__file__).resolve().parent.parent` (the folder that
holds `process_microscopy.py` and the `pipeline` package, which is what makes
`-m pipeline.tracking` importable on a host where the pipeline was started
by path), and `env` is a copy of `os.environ` with `PYTHONPATH` set to
`CODE_DIR` followed by any existing value, and `PYTHONUNBUFFERED=1`. A reader
thread passes every output line to `log.info` unchanged and keeps the last
20 lines, each cut to 300 characters, for D7. The return status follows the step's exit
codes (B8): exit 0 with `<well>_record.json` present and parsing as a JSON
object is `"tracked"`, whatever the per-field statuses inside it; exit 3
with a record present is `"skipped"` (the step found Trackastra or its
weights unavailable and has already written a record whose every field is
`skipped`), logged as D2 logs an unready environment; D3 and D7 define the
others. The record on disk is read as this run's only after exit 0 or 3
(ruling 11): after any other exit code, argparse's 2 included, a record
that is there may be an earlier run's, is not read, and is replaced by
D7's. The launcher does not remove an existing record before the spawn,
because the step's per-field skip (B8) reads it. `subprocess` is imported
inside `track_finished_well`, after the `"off"` return, never at module
scope: on POSIX it imports `fcntl`, which this module must not load on
import. `track_file_names(well) -> tuple[str, str, str, str]` returns the
four names (links, tracks, exchange, record) and is what D3 and D7 remove
by.

*Tests:* `tests/test_track_launch.py` (fast lane; no Torch, no Trackastra).
Fixture: a stub step, a Python file in `tmp_path` whose path's interpreter is
`sys.executable`, reached by pointing `options["python"]` at a small wrapper
script that ignores `-m pipeline.tracking`, records its own `sys.argv`, `cwd`
and `PYTHONPATH` to a JSON file, prints the two progress lines of D4, and
writes the four files through `pipeline.track_tables` (links, tracks,
exchange, then record; the stub may import it, the launcher may not). (1) The recorded argument list after the interpreter
equals the list above, element for element, for options with drift off and
an interval of 30.0, and has neither optional element for drift on and no
interval. (2) The recorded `cwd` is the repository root and `PYTHONPATH`
starts with it. (3) Through the real `main` and `process_well_zip_task`, with the
harness `tests/test_a_part_way_well_is_not_sealed.py::_main` uses (a small
plate, the per-group function patched to return one record, the pool
replaced by a serial loop over `process_well_zip_task`); lift that helper
into a shared `tests/_pipeline_plate.py` rather than copying it, and pass
`--track greedy --track_python <wrapper>`: patch
`process_microscopy.seal_well_complete` (the name `process_microscopy`
binds at import and calls; patching `pipeline.run_report` changes
nothing the pipeline runs) with a spy that
asserts `<well>_record.json` exists when it is called, and assert the spy
was called once. (4) With `_track` absent, `subprocess.Popen` patched to
raise is never called and the status is `"off"`. (5)
`tracking_options_from_args` returns `None` without `--track`, the exact
dict with it, and calls `error` for each of the three refusals. (6)
`import pipeline.tracking_launch` in a subprocess leaves `torch`,
`trackastra`, `pandas`, `pipeline.track_tables` and `fcntl` out of
`sys.modules`, and they are still absent after a call that returns
`"off"`. (7) `track_file_names("A1")` equals the `.name` of
`pipeline.track_tables`' `links_path`, `tracks_path`, `exchange_path` and
`record_path` for `A1`. (8) A stub exiting 3 after writing an all-skipped
record gives `"skipped"`, the record is kept, and the well is sealed. (9)
With an earlier run's record already on disk, a stub exiting 2 without
writing anything gives `"failed"`, and the record on disk afterwards is
the launcher's not-tracked one, not the earlier one.
*Break it:* move the call after `seal_well_complete`; test 3's spy
assertion fails. Separately, drop `cwd=` and `PYTHONPATH`; test 2 fails.
*Review:* the `Well … done.` line still prints last; the well's CSV and
archive are byte-identical with tracking on and off.

**D2 — the interpreter.** *Depends on:* A3 (`aw_track_env_ready` in
`services/remote_conda.py::TRACK_ENV_SHELL_HELPERS`), D1. *Files:*
`services/remote_transport.py`, `services/remote_conda.py`,
`services/remote_commands.py`, `services/remote_runner.py`,
`services/remote_process.py`, `pipeline/tracking_launch.py`.

*The argument.* `services/remote_transport.py` gains
`AW_TRACK_PY_ARG = '"$AW_TRACK_PY"'` beside `AW_PREFIX_ARG`, and
`_remote_quote` passes it through unquoted exactly as it passes
`AW_PREFIX_ARG`; without that exemption it would arrive single-quoted and
the host would look for an interpreter literally named `$AW_TRACK_PY`.
`services/remote_conda.py` gains `runs_tracking(argv) -> bool` beside
`runs_cellpose` (true when `--track` is in the list).
`RemoteRunner._build_remote_argv` sets `self.track_requested =
runs_tracking(local_argv)` on the line after it sets `self.env_selector`,
and when it is true appends `["--track_python", AW_TRACK_PY_ARG]` to the
host's argument list. The flag is never in the local argument list, which is
what the run address is computed from (decision 12).

*The guard.* `_conda_env_guard(selector, *, track=False)`. With `track=True` the guard appends `TRACK_ENV_SHELL_HELPERS`; `tests/test_the_launch_command_survives_the_command_line.py` must be extended to cover a tracking run and stay under the limit. The keyword is
threaded, defaulting to false, through `_compose_remote_cmd`,
`_compose_driver_cmd`, `_handover_prefix`, `_handover_job_body` and
`_handover_driver_body` in `services/remote_commands.py`, and passed as
`track=self.track_requested` at the two call sites in
`services/remote_runner.py` and as `track=self._runner.track_requested` (or
whichever attribute those sites already read `env_selector` from) at the two
in `services/remote_process.py`. `services/scheduler_probe.py` leaves the
default. With `track=True` the guard appends, after its existing checks and
for every selector kind (not only the one that prefers the Cellpose
environment):

```
AW_TRACK_PY=""
_aw_tp="$(aw_env_prefix allwell-cellpose)"
if aw_track_env_ready "$_aw_tp"; then AW_TRACK_PY="$_aw_tp/bin/python"
else echo "[remote] note: tracking is not available on $(hostname):
wells will be measured and not tracked. Run Analyze, Remotes, Bootstrap."
fi
export AW_TRACK_PY
```

(the `echo` is one line in the code; the guard's text is embedded in a
double-quoted string by its callers, so the message uses no double quote of
its own and the implementer writes it the way the guard's existing messages
are written). It must not set `AW_NOT_READY` and must not exit: an unready
tracking environment never stops a run. The environment name comes from
`CELLPOSE_CONDA_ENV`, not a second literal.

*An empty interpreter.* In `track_finished_well`, when `options["python"]`
is empty or names no existing file, nothing is spawned. The launcher
cannot write the record the step would (it never opens the archives, so
it knows no field or timepoint, and it may not import the record builder),
so it writes a **not-tracked record** itself:
`write_not_tracked_record(tracks_dir, well, *, status, reason)` in
`pipeline/tracking_launch.py` removes the well's four files, then writes,
with `util.json_write.write_json_atomic`,

```
{"format_version": 1, "well": <well>, "timepoints": [],
 "provenance": {}, "parameters": {}, "columns": {}, "fields": {},
 "not_tracked": {"status": "skipped" | "failed", "reason": <str>}}
```

`not_tracked` is an optional top-level key of the record that only the
launcher writes; `read_record` tolerates keys it does not know, and every
reader on this side (C3's store, C6's Validate, D5's fetch) treats a
record that has it as a well with no tracks and that reason. Row C1
documents the key. The launcher
calls it with `status="skipped"` and `reason="the tracking environment is
not ready on this host (run Bootstrap)"`, returns `"skipped"`, and the
caller seals the well. It logs `log.warning("Tracking is not available on
this host: wells are measured and not tracked. Run Bootstrap from Analyze,
Remotes.")` once per worker process (a module-level flag; the pipeline's
workers are separate processes, so once per run is not available without a
shared file, and the guard's own note already says it once per run), and
`log.info("Well %s: not tracked (the tracking environment is not ready).",
well)` for each well. The step's exit 3 (D1) logs the same two lines, with
the step's last output line in place of the bracketed reason.

*Tests:* `tests/test_track_remote_guard.py` (joins `REMOTE_FILES`), modelled
on `tests/test_remote_cellpose_env.py`: run the guard text with `track=True`
in `bash` against a stub `conda` and stub helper functions, once with
`aw_track_env_ready` returning 0 and once returning 1, and assert the value
of `AW_TRACK_PY` printed afterwards is `<prefix>/bin/python` and the empty
string, that the second prints the note, and that both leave the guard's
exit status and `AW_NOT_READY` as they are with `track=False`; assert
`_conda_env_guard(sel)` with the default contains no `AW_TRACK_PY` for each
selector kind. Through `RemoteRunner._build_remote_argv` with a local
argument list carrying `--track greedy`: the joined remote command contains
the literal `--track_python "$AW_TRACK_PY"` and not
`'"$AW_TRACK_PY"'`; without `--track` it contains neither `--track_python`
nor `AW_TRACK_PY`. `tests/test_track_launch.py`: with `options["python"]`
empty, `Popen` is not called, the record reads back through
`pipeline.track_tables.read_record` with `format_version` equal to
`RECORD_FORMAT_VERSION`, `fields` empty and `not_tracked` equal to
`{"status": "skipped", "reason": <that sentence>}`, no links file exists,
the status is `"skipped"`, the
well is sealed (test 3's harness), and two wells in one process log the
WARNING once. *Break it:* fall back to `sys.executable` when the
interpreter is empty; the no-`Popen` assertion fails. Separately, remove
the `_remote_quote` exemption; the remote-command assertion fails.

**D3 — one at a time, whole or nothing.** *Depends on:* D1. *Files:*
`pipeline/file_lock.py` (new), `pipeline/nanowell_tiles.py`,
`pipeline/tracking_launch.py`, `process_microscopy.py`,
`services/remote_manifest.py`. `pipeline/file_lock.py` joins
`_REQUIRED_REMOTE_FILES` in this row's commit, beside
`pipeline/nanowell_tiles.py`, with a comment naming its two importers:
`tests/test_remote_manifest.py` fails for any `pipeline/*.py` the
manifest lacks, and a host without the file could not import
`nanowell_tiles`. Row B6's list of four gains it.

*The lock.* Move `pipeline/nanowell_tiles.py::_one_copy_at_a_time` into
`pipeline/file_lock.py` as the context-manager class
`exclusive_file_lock(path, *, give_up=None, poll_s=0.5)`. It takes the lock
file's full path. `pipeline/nanowell_tiles.py` imports it and its two
`with _one_copy_at_a_time(folder):` uses become
`with exclusive_file_lock(Path(folder) / ".allwell_archive_copy.lock"):`,
the same lock file as now; the old class is deleted, with no alias left
behind. `fcntl` is
imported inside `__enter__`, never at module level, and where the import
fails the class does nothing and reports the lock as held, as the existing
helper does. With `give_up=None` it blocks on `flock(LOCK_EX)`, which is the
nanowell caller's behaviour unchanged. With a callable it tries
`LOCK_EX | LOCK_NB` every `poll_s` seconds and stops trying when
`give_up()` returns true. After `__enter__` the attribute `held` says
whether the lock was taken. `__exit__` unlocks and closes.

*The order inside `track_finished_well`*, after D2's interpreter check:
(a) no GPU release (section 7 records why: the step runs on the CPU
when this worker's Cellpose is on a GPU, so nothing of the segmenter's
memory meets the linker); (b) enter
`exclusive_file_lock(output_dir / ".aw_tracking.lock",
give_up=suspend.is_suspended)`; if `held` is false the run was suspended
while waiting, so return `"suspended"`; (c) start the subprocess and wait
with `proc.wait(timeout=1.0)` in a loop, checking
`pipeline.suspend.is_suspended()` after each timeout; (d) on a suspend,
call `proc.terminate()`, wait up to 10 seconds, then `proc.kill()` and wait
again; remove the four files `track_file_names(well)` names, by exact
name, and every staging file of each. A staging name cannot be computed
here, because it carries the pid of the process that wrote it, which was
the step: `util.zip_write.staging_path` gives
`__aw_tmp_<name>.pid<pid>` and `util.json_write` gives
`__aw_tmp_<name>.<random>.tmp`. So for each of the four exact names the
launcher removes `tracks_dir.glob("__aw_tmp_" + glob.escape(name) +
".*")`. The pattern holds the whole file name, so `A1`'s cannot match
`A10`'s. Never glob on the well label alone. Then log
`log.info("Well %s: tracking stopped by a suspend; the well will be
processed again on resume.", well)`; return `"suspended"`; (e) also treat
as `"suspended"` a subprocess that ended, with any exit code, while
`is_suspended()` is true. Suspension is decided before failure (D7).

*The caller.* On `"suspended"`, `process_well_zip_task` returns
`records, failed` without calling `record_well_settings` or
`seal_well_complete` and without the `done.` line. The well's CSV and
archive are already on disk; with no seal the resumed run reports the well
as left part way and runs it again in full
(`pipeline/well_skip.py::finished_output`). This discards a segmented
well's seal on a suspend during tracking, but not its segmentation:
`pipeline/fov_checkpoint.py::release_staging` keeps the staging of a well
that is not both whole and sealed (section 7), so the resume re-tracks it
without segmenting it again.

*Tests:* `tests/test_track_launch_lock.py` (fast lane; POSIX only,
`pytest.importorskip("fcntl")`). (1) Two real processes
(`multiprocessing.get_context("spawn")`, because the real callers are pool
workers and a thread test proves nothing about `flock`) each call
`track_finished_well` on its own well with a stub step that appends
`start <pid> <time.monotonic()>` and `end …` lines to one shared file and
sleeps 0.5 s between them; the file's lines strictly alternate start, end.
(2) With the stub sleeping 30 s after it has written
`__aw_tmp_A1_links.csv.gz.pid<its own pid>` into `tracks/`, the test asks
for a suspend the way a remote run is asked: `monkeypatch.setenv(
"ALLWELL_SUSPEND_FILE", str(request))` before the call, and a
`threading.Timer` that creates `request` once the stub's start line has
appeared (`is_suspended()` reads that variable and the file's existence;
`request_suspend()` would also work in-process but is not the route a
host uses). The fixture replaces `pipeline.suspend._SUSPENDED` with a
fresh `threading.Event` so the flag does not leak into other tests. The
call returns `"suspended"` within 15 s, the stub's process is gone,
`tracks/` holds none of the well's four files and no name starting
`__aw_tmp_A1_`, and, through the D1 test's harness with
`process_microscopy.record_well_settings` and
`process_microscopy.seal_well_complete` patched to spies, neither was
called and `process_well_zip_task` returned the records. (3)
A second well's files and a staging file of its own in `tracks/`
(`A10_*` and `__aw_tmp_A10_links.csv.gz.pid1` beside `A1`) survive a
suspended `A1`. (4) Spies on `release_cellpose_gpu_cache` and
`subprocess.Popen` record the release first. (5)
`tests/test_nanowell_tiles.py`, which enters `tiles._one_copy_at_a_time`
directly, is changed to enter
`pipeline.file_lock.exclusive_file_lock(folder / ".allwell_archive_copy.lock")`
and still passes (run it by name; it is in a
nanowell roster). *Break
it:* remove the lock, test 1 interleaves; return `"failed"` for a
subprocess terminated by a suspend, test 2's no-seal assertion fails;
remove with the glob `f"*{well}*"`, test 3 fails; compute the staging
name with `staging_path` in the launcher, test 2 finds the stub's
staging file still there.

**D4 — progress.** *Depends on:* B8, D1. *Files:* `services/pipeline_runner.py`
(`ProgressTracker.parse`), `analyze/progress.py`
(`_apply_progress_event`), `analyze/tab.py` (`_set_running_ui_state`),
`analyze/run_spec.py` (its one call), `widgets/run_dashboard.py`.

*The lines.* `pipeline/tracking.py` defines, as module constants,
`PROGRESS_FIELD = "Well {well}: tracking field {i} of {n}"` and
`PROGRESS_DONE = "Well {well}: tracked {k} of {n} fields"` (row B8), and
prints them with `.format`; the step prints the second once, last, with
`k` the number of fields whose status is `tracked` (ruling 3). The
launcher passes them through `log.info`, so they carry the pipeline's own
INFO level and `classify_log_line`, which trusts a line's stated level
first, never colours them.

*The parser.* Beside `_RE_WELL_DONE_ID`:
`_RE_TRACK_FIELD = re.compile(r"Well (\S+?): tracking field (\d+) of (\d+)")`
and `_RE_TRACK_WELL = re.compile(r"Well (\S+?): tracked (\d+) of (\d+)
fields")`. A field line yields `[("stage", "track"), ("well_track", (well,
i, n))]`. A well line yields `[("well_stage", (well, "track"))]` when `k`
is at least 1 and nothing otherwise, so a well whose tracking was skipped
or failed is never counted as tracked. `("stage", name)` is the existing
run-level event and carries no well; the per-well events are the two
above.

*The dashboard.* The stage key is `"track"`. `_STAGE_KEYS` gains it after
`"process"`; `_LABELS["track"] = "tracked"`. It is **not** added to
`_COMPUTED_STAGES`, so a well's dial fullness is unchanged by tracking, and
**not** to `analyze/progress.py::_STAGE_PHASES`, for the reason `download`
is not there: it overlaps the wells still being processed.
`RunDashboard.reset(self, *, remote=False, total=0, tracking=False)` stores
the flag, and `_build_rail` / `_refresh_rail` insert the row
`("track", "Tracking")` immediately after the Process row when it is set;
with it unset the rail is exactly today's. The row's denominator is the
dashboard's existing fallback total, the wells this run processes, which
is right because finished wells are neither processed nor tracked; no
`set_stage_total` call is added. `set_well_tracking(well, i, n)` records
the field in progress so the well's hover text gains " — tracking field
i/n" until its `track` stage arrives.
`AnalyzeTab._set_running_ui_state(self, *, remote=None, tracking=False)`
passes it to `reset`, and its caller in `analyze/run_spec.py` passes
`tracking=bool(str(spec.opts.get("track") or "").strip())`.
`_apply_progress_event` handles `well_track` by calling
`set_well_tracking`, and `well_track` joins `_COMPUTE_PHASE_EVENTS` in
`analyze/progress.py`, since a tracking tick is the run computing.
`("stage", "track")` and `("well_stage", (well, "track"))` need no new
branch: `set_well_stage` treats `track` as it treats every completed stage,
which includes dropping the well from the active set
(`widgets/run_dashboard.py::set_well_stage`); the well's done line follows
at once and settles it. A test asserts that sequence on the real dashboard:
after `set_well_stage("A1", "active")`, `set_well_stage("A1", "track")` and
the done event, the well is counted once under Tracking, once under
Process, and is not in the active set.

*Tests:* `tests/test_track_progress.py` (fast lane; these assert what
reached state, so they are behaviour and do not join `UI_LANE_FILES`). (1)
`ProgressTracker().parse(PROGRESS_FIELD.format(well="B03", i=2, n=5))`,
with the constant imported from `pipeline.tracking`, equals
`[("stage", "track"), ("well_track", ("B03", 2, 5))]`; the well line with
`k=5` equals `[("well_stage", ("B03", "track"))]` and with `k=0` equals
`[]`; the line
`"… INFO Well B03: tracking field 1 of 5 (errors/failed/x.tif)"`, built
with the pipeline's own log format, classifies as INFO. (2) A `RunDashboard` after
`reset(remote=True, total=4, tracking=True)` has rail keys
`["group", "upload", "process", "track", "threshold", "download"]`; after
`set_well_stage("A1", "track")` its count for `track` is 1 of 4 and A1's
dial fraction equals what it was before the call; after
`reset(remote=True, total=4)` the keys have no `"track"`. Read these
through the dashboard's own accessors the existing dashboard tests use,
not by searching labels. (3) `set_well_tracking("A1", 2, 5)` puts
"tracking field 2/5" in A1's hover text and the `track` stage removes it.
(4) With `tests/_analyze_tab.py::tab`, a run spec whose opts carry
`track="greedy"` makes the form's dashboard rail include `"track"`, and one
without does not. *Break it:* change the wording of `PROGRESS_FIELD` in the
step without touching the regex, test 1 fails; add `"track"` to
`_COMPUTED_STAGES`, the dial assertion in test 2 fails.

**D5 — fetch and delete.** *Depends on:* C1, D1. *Files:*
`services/remote_fetch_tracks.py` (new, beside
`services/remote_fetch_nanowells.py`), `services/remote_fetch.py`
(`_fetch_one`, `FetchedOutputVerifier._retry_one_well`),
`services/remote_fetch_nanowells.py` (`well_files_to_delete`),
`services/remote_run_state.py` (`_RemoteRun`), `services/remote_runner.py`.

*The run's flag.* `_RemoteRun` holds no argument list; what it knows of
one is the boolean `nanowell`. It gains `tracked: bool = False` beside
that field, with a comment saying it means `--track` was on the run's
arguments, and it is set at each of the three places a `_RemoteRun` is
built, beside `nanowell=` and in the same call, as
`tracked="--track" in pipeline_argv`: `services/remote_runner.py`,
`services/remote_process.py` (batched runs) and
`services/remote_recover.py` (recovered runs). A test builds a run through
each of the three paths with `--track` in the arguments and asserts
`run.tracked`; missing one would leave that kind of run never fetching or
deleting its track files. Every
"the run is tracked" below is `run.tracked`.

`track_file_names(well) -> tuple[str, str, str, str]` returns the names of
the links, tracks, exchange and record files, in that order, as the
`.name` of `pipeline.track_tables`' path functions (imported inside the
function, so importing the fetcher does not import pandas); the record is
last so a local record never exists before its tables. `fetch_track_files(fetcher,
well) -> int | None` has the contract of `fetch_nanowell_tables`: the
number of files pulled, or `None` when a remote listing failed and the
caller must treat the well's fetch as incomplete. It returns 0 at once
when `fetcher.run.tracked` is false. It lists the four
exact names `f"{alias}:{run.remote_output_dir}/tracks/{name}"` with
`fetcher._list_remote_glob` (exact names, never a pattern built on the well
label, so `A1` cannot match `A10`) and pulls what exists with
`fetcher._pull_listed` into `run.local_output_dir / "tracks"`, creating
it. A well with no tracking files returns 0 and logs nothing. After the
pull it reads the local record through `pipeline.track_tables.read_record`
and logs one WARNING, `"[fetch] Well <W>: its tracking record names tracked
fields but the links file did not arrive; Review will show the well as
untracked."`, only when some field's status is `tracked` and the links
file is absent locally (decision 15); a record whose fields are all
skipped or failed, or the launcher's not-tracked record (D2), is silent,
and a record that cannot be read logs `"[fetch] Well <W>: its tracking
record cannot be read (<error>)."`. There are no transit directories: those exist for incremental
fetches, and a tracked run is never incremental (decision 11).

*In `_fetch_one`.* Call `fetch_track_files(self, well)` on the line after
the `fetch_nanowell_tables(self, well)` call. That existing call discards
its return value; this one does not. On `None` it adds the well to
`self._track_fetch_failed` (a set created in the fetcher's constructor) and
logs the WARNING `"[fetch] Well <W>: its tracking files could not be
listed, so they stay on the remote; the well is shown as untracked until
they are fetched."`

*Delete.* `track_paths_to_delete(run, well) -> list[str]` returns the four
exact remote paths. `well_files_to_delete(run, well, *, keep_tracks=False)`
appends them when `run.tracked` is true and `run.nanowell` is false, unless
`keep_tracks` is true; `_delete_well_files_on_remote` passes
`keep_tracks=well in self._track_fetch_failed`. They are deleted with the
well's other files, after the fetch, which is the existing order.

*The end-of-run retry.* `_retry_one_well` pulls a missing well's CSV and
archive and no side file. Give it the tracks too: when it has pulled the
well's CSV or archive and the run is tracked, pull the four exact names
with the optional-pull call `pull_nanowell_results` uses
(`_rsync_optional`, for which an absent source is not an error) into
`out/tracks/`, record last. Both `_retry_one_well` and `_rsync_optional`
are methods of `FetchedOutputVerifier` (`services/remote_fetch.py`), so
the call is `self._rsync_optional(src, dest, log_fn=log)` once per name,
and the run is `self._run`.

*Tests:* `tests/test_track_remote_fetch.py` (joins `REMOTE_FILES`; uses
`tests/_fake_remote.py::FakeRemote` and `offline_transport`). A fake run
directory holding `tracks/A1_*` (four files) and `tracks/A10_*` (four
files): after A1's done line, exactly A1's four files are in the local
`out/tracks/` and none of A10's, and the names passed to
`_list_remote_glob` (a spy) are exactly the four strings ending
`tracks/A1_links.csv.gz`, `tracks/A1_tracks.csv.gz`,
`tracks/A1_exchange.zip`, `tracks/A1_record.json`, in that order; the
delete list for A1 in a batched run equals the existing four paths plus
those four; a well with no tracking files returns 0 with no WARNING in the
captured log; a record with one `tracked` field and no links file logs the
decision-15 WARNING once; a D2-style record logs none; a run whose
`tracked` is false makes no listing call; `RemoteRunner` given an
argument list with `--track` builds a run whose `tracked` is true, and
false without it; a failed listing returns `None`, logs the
second WARNING, and the delete list for that well has no tracking path; a
well recovered by the end-of-run retry has its four files locally. *Break
it:* leave the paths out of `well_files_to_delete`, the delete assertion
fails; list `f"tracks/{well}*"`, the exact-names assertion fails and A10's
files arrive.

**D6 — resume, re-attach and existing output.** *Depends on:* B8, D1, D3,
E1; it is committed after E1 (ruling 17), and its test 3 lands with B8.
*Files:* `analyze/run_spec.py`. There are four situations, and each has
one rule.

1. *"Fill in what's missing" with tracking ticked* is a run problem on the
   form (E1, decision 11). Nothing here for the form's own checks, but
   `resume_aware_spec` and `_resume_suspended` can set `incremental` on a
   tracked spec after the form's checks have passed; D6 must make that path
   decline tracking or refuse the resume with the incremental sentence, and
   test it through those two functions.
2. *A Resume the app itself makes incremental*
   (`resume_aware_spec`, or a resume after a suspend) would otherwise
   reach the parser's refusal. Beside `_nanowell_remote_resume_by_well`, and
   called on the line after it, add `_tracked_remote_resume_by_well(spec,
   remote) -> tuple` with the same shape: when `remote` is not `None`,
   `str(spec.opts.get("track") or "").strip()` is non-empty and
   `spec.opts.get("incremental")` is true, it returns the spec with
   `incremental` false and the note `"[resume] A tracked run cannot add to
   a well part-way, so this one goes well by well: every well finished
   here under these settings is skipped, and every other well is sent
   whole, analysed again in full and tracked.\n"`; otherwise it returns
   the spec and an empty note. The caller logs a non-empty note as it logs
   the nanowell one. It reads the opts key directly and stays in every
   build. The wells finished here are then skipped by the existing
   `finished_here` rule and keep the tracks they were fetched with.
3. *A re-attached run directory on the host* (same run address, decision
   12) may still hold a well's archive and tracking files. A well with a
   seal is skipped by the pipeline as it is today and is not tracked again.
   A well without a seal is processed again and the step is started for
   it; the step skips each field for which `field_is_current` holds (B8),
   so a well that was killed after tracking and before its seal is not
   linked twice. A well suspended during tracking has no tracking files
   (D3) and is tracked in full.
4. *Force* re-runs the well and the step re-tracks every field whose
   digest changed; a field whose label images came out identical is
   skipped by the same rule.

*Tests:* `tests/test_track_resume.py` (fast lane). (1)
`_tracked_remote_resume_by_well` on a spec with `track="greedy"`,
`incremental=True` and a remote returns `incremental` false and that exact
note; with `track=""`, with `remote=None`, and with `incremental` false it
returns the spec object unchanged and `""`. (2) Through
`tests/_analyze_tab.py::tab` with a remote target, tracking ticked and
`resume_aware_spec` patched to return the spec with `incremental` set:
call `tab.start_run(tab._collect_run_spec())`, because
`resume_aware_spec` and the two resume functions run only inside
`start_run`, never in `_collect_run_spec`. The seam is the one
`tests/test_a_subset_run_resumes_only_its_wells.py` uses:
`tab._set_running_ui_state` patched to do nothing and
`tab._runner.start` patched to record the options it is handed and
stop. The assertion is on those options, the boundary the run crosses:
`opts["track"] == "greedy"` and `opts.get("incremental")` is false; and
the log pane (spy `tab._log_line`) received the `[resume]` note once.
(3) In `tests/test_track_step.py` (B8's file): running the step twice on
J13's well calls the linker (the injected stub) for no field the second
time, and after one field's `_labels` member is replaced, for that field
only. (4) In `tests/test_track_launch.py`: a sealed well is skipped by
`process_well_zip_task` before the launcher is reached (spy
`track_finished_well`, assert not called). *Break it:* make
`field_is_current` always false, test 3 fails; delete the new function's
call, test 2 finds `--incremental`.

**D7 — failure.** *Depends on:* D1, D2, D3. *File:*
`pipeline/tracking_launch.py`. Evaluated only when the run is not suspended
(D3 decides that first). The well's tracking has failed when the subprocess
could not be started (`OSError`), exited with a code other than 0 or 3
(argparse's 2 is a failure, ruling 11), exited 0 or 3 without leaving a
record that parses as a JSON object, or
the launcher itself raised. The launcher then calls
`write_not_tracked_record(tracks_dir, well, status="failed", reason=…)`
(D2), which removes the well's four files first. The reason is `"exit code
<n>: "` followed by the last 20 output lines joined by `" | "` (each
already cut to 300 characters); for a start failure, the `OSError`'s
text; for a launcher exception, its type and message. It logs
`log.warning("Well %s: tracking failed (%s). Measurements are complete.",
well, last_line)`, with `last_line` the last output line only, and returns
`"failed"`. If writing that record itself fails, the failure is logged
through `util.aw_safe` and the status is still `"failed"`. The caller
treats `"failed"` as it treats `"tracked"`: it records the settings, seals
the well and prints the done line. A step that exits 0 having recorded
some fields as `failed` is `"tracked"` here; the per-field reasons are in
its record and Review reports them (J3).

*Tests:* `tests/test_track_launch.py`, stub exiting 1 after printing 25
numbered lines, the last containing the path `errors/failed/x.tif`: the
status is `"failed"`; the record's `not_tracked` has status `failed` and
a reason that starts `exit code 1: `, holds lines 6 to 25 and not line 5;
no links file remains, although the stub wrote one before exiting;
`seal_well_complete` was called; the WARNING was logged once and
`classify_log_line` gives a line built from it in the pipeline's log
format the warning level, not error; the INFO pass-through line naming
`errors/failed/` classifies as INFO. A stub that exits 0 and writes
nothing gives `"failed"` with a reason naming the missing record.
`options["python"]` pointing at an existing file that is not executable
gives `"failed"` and does not raise. Through the D1 harness on a one-well
plate with the failing stub, `main` returns exit code 0 and
`pipeline_info.json`'s run report lists the well as complete. *Break it:*
let the exception propagate out of `track_finished_well`; the
does-not-raise test fails and the well is unsealed.

**D8 — digests and command length.** *Depends on:* committed with D1
(decision 20). *Files:* `util/settings_digest.py`,
`services/remote_run_id.py`,
`tests/test_the_launch_command_survives_the_command_line.py`.

*The per-well settings digest.* All five destinations go into
`NOT_KEYED_ON`, each with its own reason string: `track`, `track_model`,
`track_no_drift` ("how cells are linked changes no measurement; keying on
it would segment a plate again to change its linking"),
`track_interval_min` ("a label for durations; changes no measurement"),
`track_python` ("the host's own interpreter path").

*The remote run address* (decision 12). `--track`, `--track_model`,
`--track_no_drift` and `--track_interval_min` are hashed by
`pipeline_argv_digest` as any flag is: nothing is added to
`_DIGEST_SKIP_FLAG` or `_DIGEST_SKIP_MULTI`, so a run with tracking never
re-attaches to a finished run without it. `--track_python` is added to
`_DIGEST_SKIP_VALUE`; the address is computed from the local argument list,
which never carries it, so this only makes the rule hold if that ever
changes. Adding a name to that set needs no entry in
`EARLIER_ARGV_DEFINITIONS`, because no recorded argument list ever carried
the flag; confirm by running
`tests/test_reuse_is_keyed_completely.py`.

*Tests:* the existing liveness test in
`tests/test_reuse_is_keyed_on_the_settings.py` (the one that holds
`KEYED_ON` and `NOT_KEYED_ON` against the parser) passes;
it fails on D1 alone, which is why the two rows are one commit. In
`tests/test_track_digest.py` (fast lane): for a base argument list, adding
each of `--track greedy`, `--track_model ctc`, `--track_no_drift`,
`--track_interval_min 30` alone leaves `settings_key_from_argv` equal and
makes `pipeline_argv_digest` differ; adding `--track_python /x/python`
leaves both equal.
`tests/test_the_launch_command_survives_the_command_line.py`:
`_the_reported_batched_launch` gains a `track=False` parameter that, when
true, appends `["--track", "greedy_nodiv", "--track_model", "general_2d",
"--track_no_drift", "--track_interval_min", "30", "--track_python",
'"$AW_TRACK_PY"']` to the argument list and passes `track=True` to
`rc._compose_driver_cmd`; the Windows command-line test is parametrised
over `track` as well as `aliases`, keeps its bar of 8,191, and its
docstring's measured figures gain the tracked ones. *Break it:* move
`track` to `KEYED_ON`, the settings-key-equal assertion fails; add
`"--track"` to `_DIGEST_SKIP_VALUE`, the address-differs assertion fails.

**E1 — the form.** *Depends on:* E3 (the hook; E1's controls live in the
section E3 defines), D1 (the flags). *Files:* `analyze/form_state.py`,
`analyze/form_controls.py`, `analyze/tracking_controls.py` (new,
feature-owned), `analyze/tracking_section.py` (new, feature-owned),
`analyze/form.py`, `analyze/pinfo.py`, `analyze/run_problems.py`,
`services/pipeline_service.py`, `tests/_spec_pages.py`,
`tests/test_analyze_job_edit.py`.

*State.* `AnalyzeFormState` gains, in every build, `track_on: bool =
False`, `track_mode: str = "greedy"`, `track_model: str = "general_2d"`,
`track_drift: bool = True`, `track_interval_min: str = ""`. They are plain
fields, so `AnalyzeFormStore` reads and writes them as `analyze.track_on`
and so on with no special case.

*Controls.* `analyze/tracking_controls.py` follows
`analyze/nanowell_controls.py`: a card `k.card("Track cells")` and a
`SPECS` tuple built with `row_check`, `row_choice` and `row_text` from
`analyze.form_controls`:

| Control | Kind | Binds | Values and labels |
|---|---|---|---|
| *Track cells* | check | `analyze.track_on` | off by default |
| *Linking* | choice | `analyze.track_mode` | `greedy` "Greedy" (default), `greedy_nodiv` "Greedy, no divisions", `ilp` "Optimised (ILP)" |
| *Model* | choice | `analyze.track_model` | `general_2d` "General 2D" (default), `ctc` "Cell Tracking Challenge" |
| *Correct stage drift* | check | `analyze.track_drift` | on by default |
| *Frame interval (min)* | text | `analyze.track_interval_min` | blank by default, placeholder "from the data" |

Nothing is prefilled (decision 14). Every spec is built with
`place=_TRACK`, where `_TRACK = k.card("Track cells")` is the module's
one card (the positional `place` argument of `row_check`, `row_choice`
and `row_text`), and with ids `analyze_track_on`, `analyze_track_mode`,
`analyze_track_model`, `analyze_track_drift` and
`analyze_track_interval`. A `disabled=` callable takes the form's
`store`, as `analyze/nanowell_controls.py::_off` does, and reads state
only through it: `_unavailable(store)` returns "Tracking runs on a
remote host" when `store.read("analyze.remote_name") is None`,
"Nanowell runs are not tracked" when `store.read("analyze.nanowell_on")`
is true, and `None` otherwise; `_off(store)` returns that reason when
there is one, else "Tick Track cells first" when
`store.read("analyze.track_on")` is false, else `None`. The four controls
under the check use `_off`. The check itself is disabled only while it is
unticked and tracking cannot apply: its rule returns `None` when
`store.read("analyze.track_on")` is true and `_unavailable(store)`
otherwise, so a ticked box always stays enabled and can always be unticked
(a person who ticks it on a remote and then chooses Local or nanowell mode,
or a restored job or preset that ticks it where no remote is configured,
must never be left with a run problem whose remedy is a box that cannot be
cleared).

*Rendering.* `_build_tracking_section(parent)` in
`analyze/tracking_section.py` builds the section as
`analyze/nanowell_section.py` builds its rows: `sec =
self._section(parent, "Track cells", info=<the fixed sentence below>)`;
then one row per control with `row = self._row(sec, <label>,
tooltip=<tip>)`, the control from `self._spec_control(row, spec)` for
the two checks and the two choices and `self._spec_entry(row, spec)` for
the text box, and `row.layout().addStretch(1)`. Each widget is kept as
`self._track_on_cb`, `self._track_mode_combo`, `self._track_model_combo`,
`self._track_drift_cb` and `self._track_interval_edit`, which is what the
tests drive. The binder those two helpers use applies each spec's
`disabled` rule and shows its reason, so the section sets no enabled
state by hand.
The module is added to the exemption roster in `tests/_spec_pages.py`
beside `"analyze.nanowell_controls"`, with the same reason. The section is
built by `_build_tracking_section(parent)`, which `analyze/form.py::
_build_form` calls on the line after `_build_nanowell_section`. Below the
controls the section shows one fixed sentence: "Wells that are already
analysed are not tracked; choose Redo it under If a well already has
output to track them."

*Options.* `_tracking_option_values()` returns `{"track": mode if
track_on and remote and not nanowell else "", "track_model": …,
"track_no_drift": not track_drift, "track_interval_min":
track_interval_min.strip()}`; `_collect_run_options` ends with
`**self._tracking_option_values()` after the nanowell values.
`services/pipeline_service.py` gains `_emit_tracking_flags(args, opts)`
beside `_emit_nanowell_flags`, called on the line after it in
`build_pipeline_args`: when `str(opts.get("track") or "").strip()` is
non-empty it appends `--track <mode>`, `--track_model <model>`,
`--track_no_drift` when the option is true, and `--track_interval_min
<text>` when the text is non-empty; otherwise it appends nothing. It stays
in every build and reads only the opts keys.

*Run problems.* `_tracking_validation_error(*, check_input, for_run=True)
-> str | None` is added to the roster in `analyze/run_problems.py` as
`("Track cells", "Tracking Error", self._tracking_validation_error)`,
after the nanowell entry. With tracking unticked it returns `None`. With
it ticked it returns the first of: "Tracking runs on a remote host. Choose
a remote under Run on, or untick Track cells." (no remote); "Nanowell runs
are not tracked. Untick Track cells." (nanowell on); "A run that fills in
what is missing is not tracked. Choose Redo it under If a well already has
output, or untick Track cells." (`existing_output == "incremental"`,
decision 11); "Frame interval (min) must be a number greater than 0, or
blank." (the text is non-empty and does not parse to a positive finite
float). Each sentence names only actions that are possible in that state
(the box stays enabled while ticked, and a remote can be chosen under Run
on). The first two are reachable by hand (tick on a remote, then switch to
Local or to nanowell mode) as well as by a restored job or preset; the
problem is reported from form state, not from a spec.

*Restore, presets, copy from a run.* `_apply_tracking_settings(d)` reads
the four keys from `d` with the argparse-destination names; an absent
`track` key leaves the section untouched (as `_apply_nanowell_settings`
does), an empty or `None` `track` unticks it, and a known mode ticks it and
sets the mode. `analyze/pinfo.py::_apply_pipeline_info` calls it on the
line after `_apply_nanowell_settings(d)`. Presets are
`_collect_run_options()` minus `PER_RUN_KEYS`; the four keys are not
added to `PER_RUN_KEYS`, so a preset carries them. `RunSpec` already
persists `opts` whole. `tests/test_analyze_job_edit.py::_OPTS` gains the
four keys with non-default values, because it is a whole-dict round trip
and would otherwise fail.

*Tests:* `tests/test_tracking_analyze_form.py` (fast lane, feature-owned;
`tests/_analyze_tab.py::tab`). With a remote chosen through the form's own
target control and *Track cells* ticked through its widget: the argument
list built from `_collect_run_spec()`'s spec (through
`services.pipeline_service.build_pipeline_args`, the call the runner
makes) contains the consecutive
elements `--track greedy --track_model general_2d` and no element
`--track_interval_min` or `--track_no_drift`; typing `30` into the
interval field adds `--track_interval_min 30`; unticking drift adds
`--track_no_drift`; choosing "Greedy, no divisions" gives `--track
greedy_nodiv`. With the target local, the check is disabled and its
tooltip or reason text is "Tracking runs on a remote host", and
`_collect_run_options()["track"] == ""`. With `track_on` set directly on
the form state and no remote (the restored-job case),
`_run_problems(check_input=False)` contains a `RunProblem` whose section
is "Track cells" and whose message is the first sentence above; likewise
the nanowell sentence, the incremental sentence with a remote chosen, and
the interval sentence for `"abc"`, `"0"` and `"-5"`. Restore:
`_apply_pipeline_info({"execution_options": {"track": "ilp",
"track_model": "ctc", "track_no_drift": True, "track_interval_min":
20.0}})` leaves the state `track_on` true, mode `ilp`, model `ctc`, drift
false, interval `"20.0"` or `"20"` (pin whichever the restore produces
and assert the argument list round-trips to `--track_interval_min` with a
value equal to 20 as a float); the same call without a `track` key leaves
an already ticked section ticked. A preset saved with tracking on and
re-applied restores all four. *Break it:* drop the `_emit_tracking_flags`
call, the first assertion fails; return `None` from the validation for
`incremental`, that problem assertion fails.
*Review:* labels in sentence case; the section has no menu button.

**E2 — wells that will not be tracked.** *Depends on:* E1, D8. *Files:*
`services/pipeline_runner.py` (`PipelineRunner._finished_here` and the
line it enqueues), `analyze/tracking_section.py` (the fixed sentence in
E1). The existing-output choice is a three-way control ("Skip it", "Fill
in what's missing", "Redo it"), not a Force tick, and the form has no
pre-run summary that knows which wells are finished; the one place that
knows, before anything is uploaded, is the remote runner's own
`finished_here` call. When the run's arguments carry `--track` and that
call returns `n >= 1` wells, the runner enqueues, immediately after its
existing "already finished here" line:
`"[remote] Tracking: these <n> well(s) are already analysed and will not
be tracked. To track them, choose Redo it under If a well already has
output, or name them under Force these wells."` With no finished wells, without
`--track`, or under Force (when `finished_here` returns none) it adds
nothing. The sentence builder is a module-level pure function
`tracking_skip_note(n: int, tracked: bool) -> str` in
`services/remote_finished_wells.py`, returning `""` when nothing is to be
said. *Tests:* `tests/test_track_finished_note.py` (joins `REMOTE_FILES`):
`tracking_skip_note(2, True)` is the sentence with 2;
`tracking_skip_note(0, True)` and `tracking_skip_note(2, False)` are
`""`; through `PipelineRunner` with `offline_transport`, an output folder
holding two sealed wells of four under the same settings and an argument
list with `--track`, the queued log lines contain the sentence with 2
exactly once and before any staging line; the same with Force contains
none. *Break it:* pass the count of all wells; the "2" assertion fails
with 4.

**E3 — the form's hook.** *Depends on:* nothing; E1 builds on it. *Files:*
`analyze/tracking_hook.py` (new, stays in every build; copy the shape of
`analyze/nanowell_hook.py`: `FEATURE = "Tracking"`, `NoTrackingSection`,
`tracking_in_build()`, `tracking_section_mixin()`),
`analyze/tracking_section.py` (the real `AnalyzeTrackingSectionMixin`),
and `analyze/form.py`, which binds `AnalyzeTrackingSectionMixin =
tracking_section_mixin()` beside the line that does the same for the
nanowell section and lists it among the form's bases. The four methods
and their signatures are in §5.11 point 5. `NoTrackingSection` builds
nothing, returns `{}` from `_tracking_option_values()`, `None` from
`_tracking_validation_error(...)` and does nothing in
`_apply_tracking_settings(d)`. `_tracking_option_values()` is the only
source of the `track*` run options, so with the stand-in the options have
no `track` key, `_emit_tracking_flags` emits nothing, and the argument
list has no `--track` flag. The form-state fields of E1 stay in every
build and are simply unused there. `profiles/full.toml`'s Tracking entry
(row J14) lists `analyze/tracking_section.py`,
`analyze/tracking_controls.py` and the glob `tests/test_tracking_*.py`.
*Tests:* `tests/test_track_form_removable.py` (fast lane), modelled test
for test on `tests/test_nanowell_removable.py`: the stand-in offers each
of the four methods with the real section's signature (compared with
`inspect.signature`); no module under `analyze/` other than the hook
imports `analyze.tracking_section` or `analyze.tracking_controls`
(through `tests/_repo_scan.parse_source`); the hook returns the stand-in
for the `thin` profile and for a blocked import, and the real mixin
otherwise; and, in a subprocess, the real `AnalyzeTab` built with the
stand-in opens, collects a run spec for a remote target, and its argument
list contains no element starting `--track`. *Break it:* import
`analyze.tracking_section` from `analyze/run_spec.py`; the second test
names it.

**F1 — export.** *Depends on:* F2 (node ids), C7 (derived columns), B8
(the caller). *File:* `pipeline/tracking.py`. `networkx` is imported
inside `write_export` and `geff` only inside `_write_geff(graph,
store_path, *, extra)`, whose body is the two geff calls of item 1
below, so the module and `ctc_rows` import without either.

Merge plates does not carry an exchange archive under a renamed well (row C6); F1
provides the re-export the sentence points to.

`write_export(path: Path, *, well: str, links: pd.DataFrame, record:
Mapping) -> None` writes the exchange archive at `path`. Its caller is
the step (decision 15): `main` passes `exchange=write_export` to
`track_well`, and `track_well`'s last step hands
`write_well_tracks` the callable `lambda path: exchange(path, well=well,
links=links, record=record)`, which that writer calls with
`exchange_path(tracks_dir, well)` after the links and tracks tables are
written and before the record (C1). That fixes the call shape of
`track_well`'s `exchange` parameter, which B8 leaves as `Callable`.
`links` is the well's link table with its derived columns (`track_id`,
`parent_track_id`, corrected positions); the well's ordered timepoints
are `record["timepoints"]` (decision 1) and the base is
`record["parameters"]["node_id_base"]`. The archive is published
atomically through `util/zip_write.py::atomic_zip`. A field is exported
when its status is `tracked` (ruling 3; a field whose ids do not fit is
`failed` in the record, ruling 16, so there is no separate refusal to
check). Per field, in
ascending string order of `fov`, the archive holds three things under
the folder `<fov>/` (the folder is named `_` when the field token is the
empty string):

1. `<fov>/tracks.geff/…`, a GEFF store in zarr format 2. Build a
   `networkx.DiGraph` with one node per cell, whose id is F2's
   `node_id(timepoint_index, nucleus_id, node_id_base)` and whose
   attributes are `t` (the timepoint index, int), `y` and `x` (the
   **corrected** row and column in pixels, floats; a raw position is
   corrected minus the record's drift, decision 4), `nucleus_id` (int),
   `fov` (str) and `timepoint` (the token, str), and one edge per link
   from the predecessor's node to the cell's. Write it to a directory
   inside a `tempfile.TemporaryDirectory()` with `geff.write(graph,
   store_path, axis_names=["t", "y", "x"], axis_types=["time", "space",
   "space"], axis_units=[None, "pixel", "pixel"], zarr_format=2)`. Then
   add All-Well's own values to the store's metadata: `_, md =
   geff.read(store_path)`, `md.model_copy(update={"extra": {"allwell":
   {"node_id_base": node_id_base, "timepoints": list(timepoints),
   "well": well, "fov": fov}}}).write(store_path)`. `geff.write` does
   not accept an `extra` keyword. This recipe was run against geff 1.3.1
   with zarr 2.18.3 and networkx 3.4.2: the `extra` block, the integer
   node ids and the string and integer node attributes all read back.
   Finally add every file under the store directory to the archive
   under `<fov>/tracks.geff/<relative path>`, in sorted order, and let
   the temporary directory go.
2. `<fov>/man_track.txt`, the Cell Tracking Challenge table: one line
   per track of the field, `"<track_id> <start> <end> <parent>\n"`,
   single spaces, ascending `track_id`, where `start` and `end` are the
   well's timepoint indices of the track's first and last cell (so a
   field with a missing timepoint keeps the hole) and `parent` is the
   parent's `track_id` or `0`. `ctc_rows(links, timepoints) ->
   list[tuple[int, int, int, int]]` is pure (ruling 5): it takes one
   field's rows of the link table with derived columns and the well's
   ordered timepoint tokens, turns each row's `timepoint` token into its
   index in that list (the link table holds tokens, not indices), and
   returns those tuples in that order. `write_export` passes
   `record["timepoints"]`.
3. `<fov>/timepoints.txt`, the well's tokens one per line in index
   order.

No mask is copied. A field with no rows in the link table gets no
folder.

*Tests:* `tests/test_track_export.py` (fast lane). `ctc_rows` on C7's
hand-built fixture, with a timepoint list in which one token no cell of
the field has sits between two that it has, equals the exact tuples
(so a track spanning the hole has `end - start` one more than its cell
count less one), including a daughter whose
parent is its mother's `track_id` and a root with parent 0;
`write_export`, with the one function that writes the GEFF store
(`_write_geff(graph, store_path, *, extra)`, the only place `geff` is
imported) patched to a stub, still produces
`man_track.txt` with the exact text and `timepoints.txt`, for J13's two
fields, and no member whose name ends `.tif`. A second test starts with
`pytest.importorskip("geff")` — the test stack does not install geff, so
it skips in CI and in the default local environment; say so in the row's
notes and run it once by hand in an environment with geff when the row
is closed — and writes J13's well, extracts one field's
`tracks.geff`, reads it with `geff.read`, and asserts: the node set
equals `{node_id(t, n, 1_000_000)}` for the fixture's cells;
`decode_node_id` of every node recovers `(timepoint_index, nucleus_id)`
equal to the node's own `t` and `nucleus_id`; a named cell's `y`, `x`
equal its corrected position, on a field whose drift is not zero so
that raw and corrected differ; and `metadata.extra["allwell"]` equals
the dict above. *Break it:* use `track_id` as the node id, the
node-set assertion fails; write raw centroids, the position assertion
fails.

### 9.6 Review: the join, time and units (C3–C6, H4)

Three facts hold for every row here.

- **The folder.** Review's dataset folder is the output folder:
  `out_dir = Path(ctx.state.dataset.data_dir)`. The tracking files are in
  `out_dir / "tracks"` and the well's archive is `out_dir /
  "<well>_out.zip"`.
- **Spelling.** A cache label is the canonical well label. A file is found
  for a well under any spelling by listing the folder once and matching
  `util.well_token.canonical_well_label(stem) or stem`, where `stem` is the
  file name with its known suffix removed, exactly as
  `datasets/core/nanowell_tables.py` finds a source well. Never build a
  pattern from the label: `A1*` matches `A10`.
- **Field tokens.** The loader normalises the per-cell frame's `fov` column
  (`domain.image_identity.normalize_fov`: empty and `-1` become `1`,
  numeric tokens lose leading zeros). The links file, the record's keys
  and everything `WellTracks` holds carry the raw token exactly as the
  pipeline wrote it, for example `001` (ruling 1). The join normalises
  both sides only inside the merge, on a temporary key that is dropped
  before anything is returned; nothing stored, returned or shown to the
  user holds a normalised field.

**C3, C4 — the store and the projector.** *Depends on:* C1, C7, J13.
(L1 and L2 later add the edits to the store; until they land it applies
none.) *Files:*
`review/data/track_store.py`, `review/data/track_join.py` (both
feature-owned), `review/features/registry.py`.

*The store.* `track_store.load_well_tracks(out_dir, well, *, schema, sep)
-> WellTracks` does everything once, in this order: (1) find the well's record under
`tracks/`; none gives the well kind `untracked`; (2) read it with
`pipeline.track_tables.read_record`: `TrackFormatTooNew` gives
`unreadable` with the reason "made by a newer All-Well", any other error
`unreadable` with the error's text, and a record that carries the
launcher's `not_tracked` object (D2, D7) gives `untracked` with that
object's reason; (3) read the links file; a record that names a tracked field with
no links file gives `unreadable` with "the links file is missing"; (4)
when `<well>_out.zip` is present, compute each field's digest from it
(decision 3, with `pipeline.track_tables.field_digests(out_zip, *,
schema, sep)`; every Review caller passes
`schema=ctx.state.dataset.pipeline_info["schema"]` and
`sep=ctx.state.dataset.pipeline_info["separator"]`, ruling 5, and
`track_join.load_for(ctx, well) -> WellTracks` is the one helper that
does so, which the projector, the page and the viewer call instead of
repeating the lookup) and drop the rows of
every field whose digest differs from the record's: those fields are
`stale`; when the archive is absent every field is `unverified` and its
rows are kept; (5) apply the edits file (L2); (6) derive the columns
(C7's `derive_track_columns`) and build the per-track table. `WellTracks`
is a frozen dataclass with exactly these fields (ruling 2): `well`
(str); `record` (the dict `read_record` returned; `None` when the well
has no record; `{"unreadable": <reason>}` when the record or the links
file could not be read, the one case in which the dict is not a
record); `links` (a DataFrame with the derived columns and the raw
`fov`); `table`; `field_states` (`dict[str, str]`, raw field token to
`"tracked" | "stale" | "unverified" | "skipped" | "failed"`: the
record's status, ruling 3, with `stale` and `unverified` replacing
`tracked` as step 4 finds); `deleted` (a frame of the cell addresses
edits removed); `ops` (the operations read from the edits file); and
`edit_report` (`review.domain.track_edits.EditReport`). There is no
state object and no count field. Until rows L1 and L2 land, `deleted`
is an empty frame with the three address columns, `ops` is `()` and
`edit_report` is `None`; L2 fills them. `track_store.well_kind(tracks)
-> tuple[str, str]` is the one reading of the well as a whole, `(kind,
reason)`: `("untracked", "")` for `record is None`; `("untracked",
<reason>)` for a record with the launcher's `not_tracked` object;
`("unreadable", <reason>)` for the unreadable form; otherwise
`("tracked", "")`. J3's `well_status` builds on it.

*The memo.* A module-level `OrderedDict` keyed on `(str(out_dir), well)`
holds each result with the signature it was built from: for each of the
record, the links file, the edits file and the archive, `(size,
st_mtime_ns)` or `None` when absent. A call whose signature matches
returns the held object and moves it to the end; otherwise it rebuilds.
The memo is bounded by rows: after an insert, entries are dropped from the
front while the total `len(links)` over all entries exceeds
`MEMO_MAX_ROWS = 2_000_000` and more than one entry remains.
`clear_memo(keep=None)` drops every entry whose folder is not `keep`
(all of them for `None`). Core code may not import this module, which
leaves with the feature, so the caller is the feature's own
dataset-loaded hook: `controller.tr_on_dataset_loaded` (section 9.7)
calls `track_store.clear_memo(keep=str(ctx.state.dataset.data_dir))`,
which frees the previous dataset's tracks and keeps what the load just
built. Nothing else needs it for correctness, because the key holds the
folder. `invalidate(out_dir, well)` drops one well's entry; the one
refresh path of ruling 9 (`apply_track_ops` and `withdraw_track_ops`)
calls it after writing the edits file, because two writes within one
clock tick can leave a file's size and time unchanged.

*The projector.* `track_join.apply_tracks_to_cache(ctx, label=None) ->
list[str]` has the shape of
`review/data/field_exclusions.py::apply_field_exclusions_to_cache`: with
`label` `None` it runs over every well in `ctx.state.dataset.cache`,
otherwise over that one; it mutates each frame in place; it returns the
labels of the wells it could not join (`unreadable`), which is what the
projector contract uses the return for. For a well it calls
`load_for(ctx, well)` and assigns the track columns of §5.3 onto the frame by
the key `(fov, timepoint, nucleus_id)`, resolving each of the three
columns in the frame with `domain.image_identity.resolve_identity_column`
and comparing `fov` and `timepoint` as text
(`domain.text_columns.text_column`, `timepoint_text`) and `nucleus_id` as
an integer. The `fov` key on both sides is
`domain.image_identity.normalize_fov` of the token, computed into
temporary arrays for the lookup only (ruling 1); the `fov` column of
`WellTracks.links` is not changed, and the frame's own `fov` column is
left as the loader made it. It is a left join that never changes the frame's row count or
order: build the columns with `Index.get_indexer` on a `MultiIndex` of the
links, not with `DataFrame.merge`. Cells with no row get empty values
(`pd.NA` in nullable integer columns for the ids, `NaN` for floats, the
empty string for text). An `untracked` or `unreadable` well gets the same
columns, all empty, so every page can rely on the columns existing. The
projector does no file reading of its own.

*Registration and its test seam.* This row lands before J1 creates the
`Tracking` descriptor, so its tests do not rely on one existing: they
build the registry with `build_feature_registry()` and call
`_register_cache_projectors(registry)` with a stand-in whose
`get("Tracking")` returns a non-`None` object for the registered case and
`None` for the absent case, then assert the projector list. Until J1
lands, the app itself therefore registers no track projector, which is
correct: there is no page yet. `_register_cache_projectors` gains a `registry` parameter
(its one call site, inside `build_feature_registry`, has the registry in
scope) and registers the projector only when `registry.get("Tracking")`
is not `None`, through `_lazy_projector("review.data.track_join",
"apply_tracks_to_cache")` and with `columns=lambda ctx, label: ()`: the
declaration names the numeric columns a projector needs beyond the
identity columns, and this one needs none. The function's docstring
sentence "Every registration here is unconditional" is rewritten to say
that every registration is unconditional except those owned by a
removable feature, which are made only when the feature is in the build.

*Telling the user.* The projector never speaks: projectors also run on
workers (a QC re-projection, a narrow read), and a worker may not touch a
widget, so it only leaves what is new on the store, the way `population_gate`
leaves `released_wells` for the window's thread. The store decides what is new:
`track_store.take_unreported(out_dir, well) -> str | None` returns a
one-line description the first time a well's state is seen stale,
unverified or unreadable for the memo entry that holds it and `None`
afterwards, so a narrow re-read of the same well says nothing and a
rebuilt entry (the files changed) speaks again. The window's thread says it:
`track_join.report_unreported(ctx) -> str` takes the lines for the dataset's
wells and, when there are any, calls `ctx.notify.set_status(...)` with the
first and `ctx.notify.toast(..., kind="warn", msec=9000)` with a summary
built by the pure `track_join.summary(stale, unverified, unreadable) -> str`
from three sorted lists of well labels. No existing window-thread path can
call it without core importing the feature, so row J1's
`controller.tr_on_dataset_loaded` calls it after a dataset load and after a
re-projection on the window thread. It is `"Tracks: "` followed by one
sentence for each non-empty list, in this order, joined by single
spaces:

- stale: `"<n> well(s) have fields whose tracks are out of date and are
  not shown (<wells>)."`
- unverified: `"<n> well(s) cannot be checked because the image archive
  is not here (<wells>)."`
- unreadable: `"<n> well(s) have tracking files that cannot be read
  (<wells>)."`

`<wells>` is the labels joined by `", "`; with more than five it is the
first five followed by `", and <k> more"`. A well is in the stale list
when any of its fields is `stale`, in the unverified list when any is
`unverified`, and in the unreadable list by `well_kind`. So one stale
well alone gives "Tracks: 1 well(s) have fields whose tracks are out of
date and are not shown (A01)."; two stale and one unverified give
"Tracks: 2 well(s) have fields whose tracks are out of date and are not
shown (A01, B03). 1 well(s) cannot be checked because the image archive
is not here (C02)."; one unreadable gives "Tracks: 1 well(s) have
tracking files that cannot be read (A01).". The line
`take_unreported` returns for a well, used for the status bar, is that
well's own sentence with `n` 1. This is the manner of
`load_controller._report_incomplete_wells`. The page's own account of
each well is J3.

*Tests:* `tests/test_tracking_join.py` (fast lane, feature-owned), on
J13's dataset loaded through `tests/_minimal_shell.py::load_dataset`.
(1) A named cell of field 1 has the exact `track_id`, `parent_track_id`
and `generation` the fixture's hand-built table gives it, on the lazy
path (`get_rows`) and after a second open that hits the parquet cache.
(2) The frame's length and row order are unchanged by the projector
when the links file lacks a cell (compare the index before and after).
(3) Replace one `_labels` member of one field in the archive: that
field's cells have empty track columns, the well's other field keeps its
ids, `field_states` names the field `stale` under its raw token, and the
toast text (spy `ctx.notify.toast`) is exactly "Tracks: 1 well(s) have
fields whose tracks are out of date and are not shown (A01).", once
across two projector calls. `summary` is also tested alone on the three
worked examples above and on seven stale wells ("…, and 2 more"). (4) Delete the archive: the columns are
present, every field is `unverified`, and the toast is the unverified
sentence. (5) A record with a higher `format_version`: `well_kind` is
`("unreadable", "made by a newer All-Well")`, the projector returns
`[well]`, the columns exist and are empty, and the toast is the
unreadable sentence. (6) A D2-style record: `well_kind` is
`("untracked", <the record's reason>)` and there is no toast. (7) A dataset whose files are named `A1_*` joins onto the
cache label `A01`, and a neighbour `A10` does not receive A1's tracks.
(8) A copy of the dataset whose links file, record keys and archive
members name the fields `001` and `002`, which the loader normalises to
`1` and `2` in the frame: the named cell still has its `track_id`, and
`WellTracks.links["fov"]` and the keys of `field_states` are still
`001` and `002`. (12) After loading a second dataset and calling
`tr_on_dataset_loaded`, the memo holds no entry for the first folder
and still holds the second's. (9)
`load_well_tracks` called twice reads the links once (spy
`pipeline.track_tables.read_links`); touching the edits file makes the
next call read again; with `MEMO_MAX_ROWS` patched to 1 and two wells
loaded, the first well's entry is gone and the second remains. (10)
`tests/test_narrow_rows.py` still passes with the projector registered.
(11) With a registry that has no `Tracking` entry, the projector list
does not contain `apply_tracks_to_cache` (assert through
`review/data/cache_projectors`' own accessor). J13's two fields reuse the
same `nucleus_id`s at the same timepoints, so *Break it:* join on
`(timepoint, nucleus_id)` without `fov`; assertion 1 fails with the
other field's id. Separately, use `DataFrame.merge`; assertion 2's
order check fails on a frame with a non-default index. *Review:* nothing
is written into the parquet cache; neither module imports
`review.features.tracking`.

**C5 — frame interval.** *Depends on:* nothing. *Files:*
`review/domain/acquisition_time.py` (new, not feature-owned),
`review/features/nanowell/collect.py`, `review/domain/track_time.py`
(feature-owned).

*The shared helpers.* Review already turns an acquisition record and
timepoint labels into hours, inside the Nanowells feature
(`review/features/nanowell/collect.py`). Tracking may not import another
removable feature, so the four Qt-free helpers move to
`review/domain/acquisition_time.py` under public names —
`record_candidates` (today `_record_candidates`: the record at
`data_dir/in/` and at `data_dir.parent/in/`), `parse_start` (today
`_start`), and `recorded_hours` and `label_hours` under the names they
already have — each with its signature and body unchanged, read from the
file rather than from this row. The nanowell module imports the four and
binds `_record_candidates` to the moved function (the one private name
anything reads) so none of its callers or tests change. Add
`read_acquisition_record(data_dir) -> (record | None, why)`, which tries
the candidates in order with `util.acquisition_record.read_record_file`
and turns `AcquisitionRecordError` into `(None, "the acquisition record
cannot be read (<error>)")`; the nanowell `_times` uses it.

*The interval.* `track_time.frame_interval(timepoints, *, recorded=None,
labels=None, typed_min=None) -> Interval | None`. `timepoints` is the
well's ordered token list (decision 1); `recorded` and `labels` are
`token -> hours` dicts as the helpers return them; `typed_min` is the
tracking record's `provenance["frame_interval_min"]`, or `None`.
`Interval` is a frozen dataclass `(hours: float, source: str, uneven:
bool)` with `source` one of `"acquisition"`, `"timepoints"`, `"form"`.
The sources are tried in that order (decision 14 names the first two;
the measured clock is preferred to the label, as the Nanowells page
already does, and the typed value is the fallback for data that says
nothing). A dict is usable only when it has a value for every token, at
least two tokens, and strictly increasing hours in token order. From a
usable dict, the steps are the differences between consecutive tokens,
`hours` is their median, and `uneven` is true when any step differs from
the median by more than 10% of it. `typed_min` gives `hours = typed_min /
60`, `uneven` false. No usable source gives `None`, and the page then
works in frames. A bare number token such as `1`, `2`, `3` parses as
hours under All-Well's existing convention; that is accepted here, and
the acquisition clock overrides it when there is one.

*Tests:* `tests/test_tracking_time.py` (fast lane, feature-owned): with
all three sources given and disagreeing (0.5 h, 1 h, 2 h) the result is
the acquisition one; with `recorded` missing one token it is the label
one; with neither usable it is `Interval(0.25, "form", False)` for
`typed_min=15`; with nothing, `None`. Hours `0, 0.5, 1.0, 4.0` give
`hours == 0.5` and `uneven` true; `0, 0.5, 1.0, 1.52` give `uneven`
false. A non-increasing dict is not used. One timepoint gives `None`
from the dict sources. `tests/test_nanowell_*`'s existing time tests
pass unchanged (run `scripts/test.sh --nanowell-features`).
`tests/test_layering.py` already holds that
`review/domain/` imports nothing from `review/features/`, which covers
the new shared module. *Break it:* use the mean step, the `0, 0.5, 1.0,
4.0` case gives 1.33; try `labels` before `recorded`, the first case
gives 1 h.

**H4 — units.** *Depends on:* C5. *File:*
`review/features/tracking/units_compute.py` (pure, no Qt).

`pixel_size_um(record, timepoints) -> (float | None, why)`: reads
`record["timepoints"][token]["pixel_size_um"]` for every token. It
returns a size only when every token has finite `x` and `y` greater than
zero, all tokens agree within a relative 0.1%, and `x` and `y` agree
within a relative 0.1%; the size is then `x` of the first token.
Otherwise `None` with one of: "there is no acquisition record", "the
acquisition record has no pixel size for timepoint <tp>", "the pixel
size changes between timepoints", "the pixels are not square". The
record comes from C5's `read_acquisition_record(data_dir)`, which looks
beside the output folder as well as in it;
`util.acquisition_record.read_record(dataset_dir)` alone would look only
under the output folder's own `in/`.

`Units` is a frozen dataclass `(um_per_px: float | None, hours_per_frame:
float | None, length: str, time: str, notes: tuple[str, ...])`, built by
`make_units(pixel, pixel_why, interval)`: `length` is `"µm"` or `"px"`,
`time` is `"h"` or `"frame"`. `header_unit(units, kind) -> str` gives
the unit a table header or caption puts in brackets, for `kind` one of
`"length"` (`µm` or `px`), `"time"` (`h` or `frame`) and `"speed"`
(`µm/h`, `px/h`, `µm/frame` or `px/frame`); row J8 uses it for its `First (…)` and `Last (…)` headers and the captions use
it for their units. The labels in the table below are both the axis labels and
row J8's headers for those four quantities, word for word (`Net displacement
(px)`, `Cell cycle (h)`), so a table and a figure name a quantity the same
way. `notes` carries the pixel reason when
there is no size and a record exists, and, when the interval is uneven,
"Frames are unevenly spaced; times use the median interval of <m> min."
The two are independent, so `µm` with frames and `px` with hours both
occur.

`to_display(table, units) -> (DataFrame, dict[str, str])` returns a copy
of the per-track table with display columns added and a label for each,
leaving the stored columns untouched:

| Display column | From | Conversion | Label |
|---|---|---|---|
| `path` | `path_px` | × `um_per_px` when known | `Path (µm)` or `Path (px)` |
| `net` | `net_px` | the same | `Net displacement (µm)` or `(px)` |
| `speed` | `mean_step_px` | × `um_per_px` when known, ÷ `hours_per_frame` when known | `Speed (µm/h)`, `Speed (px/h)`, `Speed (µm/frame)` or `Speed (px/frame)` |
| `span` | `span_frames` | × `hours_per_frame` when known | `Track length (h)` or `Track length (frames)` |
| `cycle` | `cycle_frames` | the same | `Cell cycle (h)` or `Cell cycle (frames)` |

`straightness` is a ratio and is not converted. `msd_label(units)`
returns `MSD (µm²)` or `MSD (px²)` and `lag_label(units)` `Lag (h)` or
`Lag (frames)`, with `scale_msd(values, units)` and `scale_lag(lags,
units)` beside them for H2's curve. A duration on the page (a track's length, a cycle) is always read from
the table's `span_frames` (track length) or `cycle_frames` (cell cycle) column
times the frame interval (`hours_per_frame`, C5), and is that frame count when
there is no interval: a cell seen in N consecutive frames counts as N
intervals. It is never recomputed from the hours of the first and last
timepoints. Rows J6 and J8 use `to_display`'s `span` and `cycle` columns and
labels for it. The per-cell CSV's `timepoint_hours` column is not read by the
page.

*Tests:* `tests/test_tracking_units.py` (fast lane): a track with
`mean_step_px` 10 at 0.5 µm/px and 0.5 h per frame has `speed` 10.0 and
the label `Speed (µm/h)`; with no pixel size, 20.0 and `Speed (px/h)`;
with a pixel size and no interval, 5.0 and `Speed (µm/frame)`; with
neither, 10.0 and `Speed (px/frame)`. `header_unit` returns `µm/h`,
`px/h`, `µm/frame` and `px/frame` for `"speed"` in those four cases,
`h` and `frame` for `"time"`, and `µm` and `px` for `"length"`. `pixel_size_um` returns the size
for an agreeing record and each of the four reasons for its case (`x`
0.5 and `y` 0.6 is "the pixels are not square"; 0.5 then 0.65 is "the
pixel size changes between timepoints"). An uneven interval puts the
sentence in `notes` with the median in minutes. The stored `*_px`
columns of the returned frame equal the input's. *Break it:* label µm
whenever a record exists; the not-square case reports `Speed (µm/h)`.

**C6 — Datasets tools.** *Depends on:* C1, J13. *Files:*
`datasets/core/track_files.py` (new; stays in every build; imports
`pipeline.track_tables` and `util`, never `review/`),
`datasets/merge_plates/apply.py`, `datasets/subset/apply.py`,
`datasets/concatenate/apply.py`,
`datasets/validate/validate_compute.py`.

The five file names of a well come from `pipeline.track_tables`' path
functions (`links_path`, `tracks_path`, `exchange_path`, `edits_path`,
`record_path`), handled in that order, the record last.
`wells_with_track_files(out_dir) -> dict[str, str]` maps each canonical
well that has a record under `out_dir/tracks/` to the stem spelling on
disk. `has_track_files(out_dir, well) -> bool` is membership in it.
`carry_track_files(src_out, dest_out, well_map) -> list[str]` takes a
map of canonical source well to canonical destination well, as
`carry_nanowell_tables` does, and returns the destination wells it
carried, sorted. A source well the map does not name is not carried. For
each carried well it copies the five files that exist, each written
beside its destination and renamed into place, the record last, named
with the destination well; the record is read as JSON and written with
`util.json_write.write_json_atomic` with its `well` set to the
destination well and nothing else changed (a record that does not parse
is copied as it is, and Validate reports it); the edits file addresses cells by field,
timepoint and nucleus and names no well (L1), so it is copied as it is.
`out/.aw_roundtrip/` is never carried. The digests still match after a
rename because member names are not hashed (decision 3).

- **Merge plates** (`datasets/merge_plates/apply.py`): beside each of its
  two `carry_nanowell_tables` calls, call `carry_track_files` with the
  same source, destination and well map, and log "Carried cell tracks
  for <n> well(s)." when `n` is at least 1. A renamed well's exchange
  archive names its well inside, so it is not carried; the log says once
  per plate "The exchange files of <n> renamed well(s) were not carried;
  export them again from the Tracking page." The output's `tracking`
  block is the first plate's, in plate order, that had a tracked well
  carried, and none when neither did. Track files for a well the plate
  does not hold are dropped with one sentence.
- **Subset** (`datasets/subset/apply.py`): beside its
  `carry_nanowell_tables` call, after `_verify`. Tracks are carried only
  when the subset removes nothing from inside a well: `plan.filt.
  timepoint_labels is None and plan.filt.fovs is None and
  plan.filt.channels is None`. Then call `carry_track_files` with
  `{well: well for well in plan.wells_kept}`. Otherwise, for every kept
  well for which `has_track_files(source_out, well)` is true, log
  "<WELL>: tracks not carried, the subset changes its timepoints,
  fields or channels." A subset by wells alone carries, and so does one
  whose timepoint and field lists name every timepoint and field the
  dataset has: each axis is compared with the dataset's own full set, not
  tested for `None`. The `tracking` block is kept only when tracks were
  carried. Track files for a well the source does not hold are dropped
  with one sentence.
- **Concatenate** (`datasets/concatenate/apply.py`): never carries, in
  any of its modes, including the one that keeps the first dataset's
  outputs and adds raw timepoints (the well's timepoint indices change,
  decision 1). Two sites log it, one per way the worker runs a
  concatenation. A new `_note_tracks_not_carried(plan, emit)` called from `execute_plan` on
  the line after its `_carry_nanowell_results(plan, emit)` call, which
  every mode reaches once. For each well, in sorted order, of the union
  of the two source datasets' `wells_with_track_files`, it emits
  "<WELL>: tracks not carried, concatenation makes a new movie. Run the
  result with Track cells to track it." A well both datasets tracked is
  named once. `_keep_nanowell_tables` and `_carry_nanowell_results` are
  not changed. The second site is the add-in-place mode, which the worker
  runs through `append_in_place` and which never reaches the first:
  `datasets/concatenate/in_place.py::_drop_tracks`, called from
  `_finish`, removes every tracking file of each well the append
  changed (a well it did not touch keeps its tracks), emits the same
  sentence once for each, and removes the `tracking` block of dataset 1's
  `pipeline_info.json` when no record is left. The output of the other
  modes has no `tracking` block.
- **Validate & Repair** (`datasets/validate/validate_compute.py`):
  beside the line that extends the findings with `nanowell_findings`,
  extend them with `Finding(*f) for f in track_findings(out_dir, wells,
  schema, sep)`. `track_findings(out_dir, wells, schema, sep) ->
  list[tuple[str, str, str]]` reports state and repairs nothing; no
  finding is an `error`, so tracking never makes a dataset unclean. In
  this order per well with a record:

| Severity | Code | Message |
|---|---|---|
| warning | `tracks_unreadable` | `<W>: the tracking record cannot be read (<error>).` |
| warning | `tracks_newer` | `<W>: the tracking files were made by a newer All-Well.` |
| info | `tracks_not_run` | `<W>: not tracked (<the reason in the record's not_tracked object>).` |
| warning | `tracks_links_missing` | `<W>: the tracking record names tracked fields and the links file is missing.` |
| info | `tracks_unverified` | `<W>: tracks present; they cannot be checked because <W>_out.zip is not here.` |
| warning | `tracks_stale` | `<W>: the tracks of field(s) <f1, f2> were made from other label images than this dataset holds and are not shown. Run the well again with Track cells.` |
| info | `tracks_ok` | `<W>: tracks present for <k> of <n> field(s).` |

  The first that applies among the first five ends the well's report;
  `tracks_stale` and `tracks_ok` can both be reported for a well with
  some stale and some current fields (`k` counts current fields with
  status `tracked`, ruling 3). A record for a well that
  is not in `wells` gives the warning `tracks_orphan`, "`tracks/` holds
  files for <W>, a well this dataset does not have." A dataset with no
  `tracks/` folder gives no finding. Staleness uses the same digest
  function the step and Review use (`pipeline.track_tables`, decision
  3).

*Tests:* `tests/test_track_files.py` (fast lane; stays in every build),
on J13's dataset through each tool's own apply entry point. Merge plates
with a well renamed (`A01` to `C05`): the destination holds
`tracks/C05_*` for every source file including the edits file, no
`A01_*`, its record's `well` is `C05`,
`pipeline.track_tables.field_is_current` holds for each field against
the destination archive, and the log holds "Carried cell tracks for 1
well(s)."; `.aw_roundtrip/` placed in the source is absent from the
destination. Subset by wells: carried. Subset by one timepoint, by one
field, each: no `tracks/` file for the well and the exact sentence in
the log. Concatenate of two tracked datasets that share a well: no `tracks/`
folder content in the result and the sentence exactly once for each
well, the shared well included (count the log lines). Validate: J13
untouched gives exactly one `tracks_ok` per tracked well with the exact
message and no warning; with one field's `_labels` member replaced,
`tracks_stale` naming that field and `tracks_ok` with `k` one lower;
with the archive removed, `tracks_unverified`; with a higher
`format_version`, `tracks_newer`; `is_clean` is unchanged by any of
them. A unit test of `carry_track_files` with files spelled `A1_*`
carried to `B02` and a neighbouring `A10` left alone. An AST check
(`tests/_repo_scan.parse_source`) that `datasets/core/track_files.py`
imports nothing from `review`. *Break it:* carry unconditionally in
Subset, the timepoint-subset test finds tracks; copy the record without
rewriting `well`, the Merge assertion on the record fails.

**Choices made in §9.5 and §9.6.** These close gaps where the tree
allowed more than one answer. Each is the conservative one; the user may
change any of them, and the row named is where the change would land.

1. A well whose tracking is cut off by a suspend is left unsealed and is
   segmented again on resume (D3).
2. The dashboard's *Tracking* row counts wells with at least one tracked
   field, over the wells this run processes, and does not change a
   well's dial (D4).
3. A well that produced no cells is not tracked and gets no record (D1).
4. "Tracking is not available" is warned once per worker process and
   once per run by the launch guard, not once per well (D2).
5. When a well's tracking files cannot be listed during the fetch they
   are kept on the host and the well is fetched without them (D5).
6. A resumed tracked run goes by whole wells; wells already finished
   here are not tracked again (D6, E2).
7. The notice about finished wells that will not be tracked is a line in
   the run log, written before anything is uploaded, plus a fixed
   sentence in the form section; the form has no count before the run
   (E2).
8. The form-state fields for tracking stay in every build; only the
   controls and the section are feature-owned (E1, E3).
9. The exchange file's node positions are the drift-corrected ones
   (F1).
10. The frame interval is taken from the acquisition clock first, then
    the timepoint labels, then the value typed on the form (C5).
11. A pixel size is used only when every timepoint has one, they agree
    to 0.1%, and the pixels are square to 0.1% (H4).
12. Review's memo of loaded tracks is bounded at two million link rows
    (C3).
13. Concatenate never carries tracks, in any mode; Subset carries them
    only for a subset by wells (C6).
14. Validate reports tracking state as information and warnings, never
    as an error, and repairs nothing (C6).

### 9.7 The Tracking page (J) — `review/features/tracking/`

The visual design, with renders, is `_Docs/design/tracking/DESIGN.md` (row
U1). The tracker decides behaviour and data and the design document decides
appearance (decision 17). Every sentence, label and caption quoted in this
section is the text to ship; where the design document words one differently,
this section is correct, because the design document's wording was written
before decisions 8a, 17, 18 and 19.

**The template is the Nanowells page**, not Spatial: a page with a view tab
bar, one control band whose controls are shown or hidden per view, a status
line, one plot card inside an empty-state wrapper, and a widget in the
inspector's Detail tab
(`review/features/nanowell/tab_view.py::build_nanowell_tab`, `build_view_bar`
and `_detail_tab`). The band has no slots: a control belongs to a view through
its `ControlSpec`'s `visible` predicate, as every Nanowells control does.

**Package files** (names follow ARCHITECTURE §3's suffix table and §9.1's
naming rule):

| File | Holds |
|---|---|
| `state.py` | `TrackingState` (dataclass only) |
| `controls.py` | `TrackingStore`, `SPECS`, the option lists |
| `tab_view.py` | `build_tracking_tab(ctx, parent)`, `build_view_bar(ctx, view)`, the status label, the notice, the table widget |
| `controller.py` | the hooks and setters named below, `tracking_empty_reason`, `set_focus`, `clear_focus`, `show_track`, `track_of`; and, from row L10, `apply_track_ops` and `withdraw_track_ops` |
| `collect.py` | Qt-free: `collect_wells`, `well_status`, `WellData`, `WellStatus` |
| `time_compute.py` | hours per timepoint, steps from hours, the defaults |
| `traces_compute.py`, `lineage_compute.py`, `divisions_compute.py`, `motility_compute.py`, `table_compute.py` | one per view |
| `pick_compute.py` | nearest track to a click |
| `caption_compute.py` | every caption and status sentence, as functions of counts |
| `renderer.py` | pure matplotlib: `draw_traces`, `draw_lineage`, `draw_divisions`, `draw_motility`, `move_cursor` |
| `cell_scope_compute.py` | `cell_scope(ctx)` for Share ▸ Save cell data… |
| `view_state_io.py` | `snapshot_tracking`, `apply_tracking` |
| `_style_facets.py` | `style_facets` |
| `units_compute.py` | row H4 |
| `film_compute.py`, `_film_load.py`, `viewer_view.py`, `_viewer_phone.py` | the track viewer (§9.8) |
| the round-trip files | §9.9 |

**Names used by every row.**

- *Widget keys*, registered with `ctx.widgets.register`: `_tr_view_bar`,
  `_tr_binder`, `_tr_card`, `_tr_fig`, `_tr_canvas`, `_tr_table`,
  `_tr_status`, `_tr_notice`, `_tr_refresh_controls`, `_tr_page_visible`,
  `_tr_viewer`, `_tr_viewer_edit_row`.
- *Views.* `VIEWS = ("traces", "lineage", "divisions", "motility", "table")`,
  shown as the tabs `Traces`, `Lineage`, `Divisions`, `Motility`, `Table`.
- *State.* `ctx.state.feature_slice("tracking")` is a `TrackingState`. Stored
  fields, with defaults: `view: str = "traces"`; `channel: str = ""` (a Channel entry: the `value` of one enabled option of
  `controls.channel_options(ctx)`; empty, or no longer offered, means the
  first enabled option) and `metric: str = ""` (a Property label: one enabled
  option of `review.core.channel_state_controller.metric_options(ctx,
  channel_entry=<the channel>, smfish_channel=<the channel>)`; empty, or no
  longer offered, means `metric_choice(ctx, metric, options)`). This is the
  app's own model, and it is the reverse of the design document's table:
  fluorescence channels **and shape features** are Channel entries
  (`plot_channel_options` lists the shape features under a `— Shape Features
  —` header that cannot be chosen), and Property is what is measured in a
  channel (`Mean Intensity` and the rest of `METRIC_ORDER`); a shape feature
  has the single Property `Calculated Val`, and `metric_disabled_reason(ctx,
  channel_entry=…)` then greys the whole Property control with its own
  sentence. `controls.channel_options(ctx)` is `plot_channel_options(ctx)`
  without the ratio entries (an option whose
  `ctx.state.channel.label_to_channel_key.get(option.value)` satisfies
  `review.domain.ratio_models.is_ratio_key`): a ratio is not a column of the
  per-cell rows, and this page reads columns. The per-cell column is `column =
  col_for_scatter_axis(ctx, channel,
  review.data.metric_labels.METRIC_LABEL_TO_KEY.get(metric,
  "mean_intensity"))`, which returns the `shape_*` column itself for a shape
  feature and `<channel>_<metric key>` for a channel; the axis label is
  `review.data.metric_labels.value_column_label(column)`; `x_mode: str =
  "time"` (`"time"` or `"since_birth"`); `tracks: str = "all"` (`"all"`,
  `"whole_movie"`, `"born"`); `min_steps: int | None = None`; `panels: str =
  "per_group"` (`"per_group"`, `"together"`); `max_lines: int = 300`;
  `show_tracks: bool = True`; `show_well_means: bool = True`; `show_band: bool
  = True`; `lineage: tuple[str, int] | None = None` (a well and a
  `root_track_id`; `None` means the focused track's lineage); `colour_by: str
  = "measurement"` (`"measurement"` or `"none"`); `min_cycle_steps: int | None
  = None`; `msd_min_steps: int | None = None`; `max_lag_steps: int | None =
  None`; `table_start: str = ""`; `table_fate: str = ""`; `table_search: str =
  ""`; `focus: tuple[str, int] | None = None` (a well and a `track_id`);
  `frame: str | None = None` (the timepoint token under the viewer's
  scrubber). `to_config()` returns exactly these as JSON types and
  `from_config(d)` reads them, ignoring unknown keys and falling back to the
  default for a missing or mistyped one. Four more fields are not stored and are left out of `to_config`: `data:
  dict[str, WellData] | None = None` (what the last collection returned),
  `hits: list = []` (what the last draw left for picking), `request: int = 0`
  (the collection counter) and `bridge: object | None = None` (the
  `WorkerBridge` of the collection in flight, kept here so it is not
  garbage-collected: `ctx.runtime` has a fixed set of namespaces,
  `review/core/app_runtime.py`, and Tracking adds none).
- *Steps.* Every length of time the user enters is stored as a whole number of
  *steps*, per decision 17. A track's or a cycle's length in steps is the frames
  it spans, first to last inclusive (`span_frames`: its last timepoint index
  minus its first, plus one, §9.1's timepoint index); only a lag (`max_lag_steps`)
  counts frame intervals elapsed. `time_compute.py` holds `DEFAULT_HOURS =
  {"min_steps": 2.0, "msd_min_steps": 5.0, "max_lag_steps": 10.0,
  "min_cycle_steps": 4.0}` and `DEFAULT_STEPS = {"min_steps": 4,
  "msd_min_steps": 10, "max_lag_steps": 20, "min_cycle_steps": 8}`;
  `steps_from_hours(hours, interval_hours) -> int` is `max(0, round(hours /
  interval_hours))`; `resolve_steps(stored, key, interval) -> int` returns
  `stored` when it is not `None`, else `steps_from_hours(DEFAULT_HOURS[key],
  interval.hours)` when the interval is known, else `DEFAULT_STEPS[key]`. A *steps box* is an ordinary `ControlSpec` of kind `NUMBER`
  (`ui/controls/spec.py`), with no suffix inside the box, as the Nanowells
  page's number boxes have none. Its `label` is a function of the store that
  ends in the unit, `Shortest track (h)` or `Shortest track (frames)`; `bind`
  names a `TrackingStore` property that does the conversion (the getter
  returns `resolve_steps(...) * interval.hours` rounded to one decimal when
  the interval is known and the step count otherwise; the setter stores
  `steps_from_hours(value, interval.hours)`, or `round(value)` without an
  interval, and calls `tr_recompute`); `minimum=0`, `maximum=9999`,
  `step=lambda s: s.interval_hours or 1` and `decimals=lambda s: 1 if
  s.interval_hours else 0`, both being functions of the store, which that kind
  allows. `TrackingStore.interval_hours` is the median of the usable wells'
  `interval.hours` in `state.data`, or `None` when no well has one. No custom
  widget is written.
- *Hours.* `time_compute.py::well_hours(timepoints, *, recorded, labels,
  interval) -> list[float] | None` gives, for the well's ordered timepoint
  list, the hours since the well's first timepoint, from the sources row C5
  uses and in its order: the `recorded` dictionary
  (`review.domain.acquisition_time.recorded_hours`) when it is usable by C5's
  rule, else the `labels` dictionary (`label_hours`) when usable, each as
  `d[t] − d[timepoints[0]]`; else `index × interval.hours` when C5 returned an
  interval (the typed one); else `None`. `collect_wells` reads the acquisition
  record once per collection with C5's
  `read_acquisition_record(ctx.state.dataset.data_dir)` and passes the
  tracking record's `provenance["frame_interval_min"]` to `frame_interval` as
  `typed_min`. The per-cell `timepoint_hours` column is not used for the axis. With `None` the page works in
  frames: x is the timepoint index, the axis says `Frame`, durations are steps
  and their axes say `frames`. A duration (a track's length, a cycle) is
  always the hours of its last timepoint minus the hours of its first.
- *Groups and wells.* `collect.py::selection_groups(ctx) -> list[Group]` is
  the one place the page asks which wells it is about. It walks
  `review.data.data_loading.plot_group_well_lists(ctx,
  fallback_to_all=False)`, which returns `[(name, [well, …], rset)]` and is
  the rule every plot uses: with replicate sets defined, every group that is
  not hidden plus the solo wells toggled on, and the plate selection is
  ignored; with none defined, the plate's selected wells, each its own group.
  `fallback_to_all=False`, as the Nanowells page's `active_wells` passes it:
  with nothing chosen the page says so (row J3) and never draws every well.
  **"The selected wells" and "the page's wells" in this section always mean
  the wells of that list.** `Group` is a frozen dataclass `(name, colour, wells)`. The groups are built as
  the Nanowells page's `replicate_groups` builds its own
  (`review/features/nanowell/controller.py::replicate_groups`), from the
  page's wells and not from the list's triples: `have` is the set of wells of
  that list; `sets = [(rset, [w for w in rset.wells if w in have]) for rset in
  review.domain.plot_members.plot_replicate_sets(ctx) or []]`, keeping the
  pairs whose member list is not empty; `solo_wells = sorted(have − <every
  well placed in a set>)`; and `names =
  review.core.group_names.named_groups(ctx, sets, solo_wells)`, a dictionary
  from display name to wells whose order is the sets in order and then the
  solo wells, so its items pair off with `[*sets, *solo_wells]` one for one. A
  group's `name` is that display name (a replicate set by
  `replicate_display_label`, a solo set or a lone well by `well_names`). Its
  `colour` is `review.data.data_loading.plot_group_color(ctx, rset.name,
  rset)` for a set and `plot_group_color(ctx, well, None)` for a lone well.
  Row J1 owns moving `named_groups`, `well_names` and their two private
  helpers to `review/core/group_names.py`. Share ▸ Save cell data… uses the list's raw `name`, as
  `review.features.export.cell_scope_compute.plotted_wells` does.
- *Well status.* `collect.py::well_status(well_tracks) -> WellStatus(kind,
  reason)` builds on row C3's `track_store.well_kind(tracks) -> (kind,
  reason)` and `WellTracks.field_states` (a field's state is `tracked`,
  `stale`, `unverified`, `skipped` or `failed`, and a field is *usable* when
  it is `tracked` or `unverified`). When `well_kind` says `untracked` or
  `unreadable`, that is the kind (an unreadable well's `record` is
  `{"unreadable": reason}` and is never read as a record here). Otherwise
  `kind` is `"usable"` when one or more fields are usable; `"stale"` when no
  field is usable and one or more are `stale`; `"failed"` when every field is
  `failed` or `skipped`. `reason` is the phrase used in notices and captions:
  `not tracked in this run` (untracked, when `well_kind`'s reason is empty),
  else `well_kind`'s reason (the launcher's `not_tracked` reason, or why the
  well is unreadable); `tracks are out of date` (stale); for failed, `tracking
  failed (<text>)` or `tracking skipped (<text>)`, where `<text>` is the first
  line, cut at 80 characters, of `record["fields"][fov]["reason"]` of the
  first field whose status is `failed`, else `skipped`. A *usable well* is one
  whose kind is `usable`; only usable wells are drawn, and only their usable
  fields.
- *Inclusion* (decision 18). `collect_wells` computes, per cell, `included =
  review.data.data_loading.df_included_mask(rows, include_gate=True)`, the
  mask the sibling pages use. An excluded cell keeps its row, so every track
  keeps its structure. Its measurement is not drawn (Traces and Lineage treat
  it as missing). A step is used for speed, paths and displacement only when
  the cell and its predecessor are both included. A track's straightness, path
  and net distance are read from the per-track table only when all its cells
  are included, and are empty otherwise. A track none of whose cells is
  included is left out of every count on the page. Cycle length and divisions
  are structure and are not changed by exclusion, apart from that last rule.
- *Cells of no track.* After corrections a cell can be in the per-cell table
  and in no track (a deleted cell, or a cell of a track deleted under decision
  8a). `collect_wells` drops rows whose `track_id` is empty, so such a cell is
  in no view, no count and no caption; it is still in Share ▸ Save cell
  data…'s file only if it has a `track_id`, by that export's
  `required_columns`. A daughter that became a start under decision 8a is an
  ordinary track whose `start` is `appeared`.
- *Redraw entry points.* `controller.tr_recompute(ctx)` collects again off the
  GUI thread and then draws; every band control and every hook calls it.
  `controller.tr_redraw(ctx)` draws the current view from `state.data` without
  collecting; the Appearance controls, the plot-theme change and the
  descriptor's `redraw` hook call it. `controller.tr_refresh_well(ctx, well)`
  is built by row K1 (it needs the viewer's `set_track(..., reload=True)`
  and `current_cell()`; its spec and tests are in K1's paragraph *Refreshing
  a well after an edit*, §9.8), and is what row L10's `apply_track_ops` and `withdraw_track_ops` call after they
  have written the file, dropped the store's memo for the well and
  re-projected its columns: it removes `well` from `state.data`, calls
  `tr_recompute(ctx)`, and when that collection lands it finds the focused
  track again by an anchor cell taken before the refresh (track ids shift
  across an edit), clears the focus when no track holds that cell any more
  (closing the viewer), and otherwise calls the viewer's `set_track(well,
  <the track holding the cell>, timepoint=<its timepoint>, reload=True)`, so
  its frames are rebuilt from the edited links. Nothing else refreshes the page after
  an edit.

**Test conventions for this section.** Tests of the feature are
`tests/test_tracking_*.py`. They run in the fast lane and join no gated roster
in `tests/_lanes.py`; only `test_tracking_fits_a_phone.py` joins
`UI_LANE_FILES` (row J12), because every other file asserts what was computed
or drawn, which is behaviour CI must run. Page tests build through
`tests/_minimal_shell.py::build_page(qtbot, "Tracking", tracked.out_dir)`,
which calls the registry's real `build(ctx, frame)`. `build_page` selects no
well, and J13's dataset defines no replicate sets, so a page test chooses its
wells with `ctx.state.selection.selected_wells = {"A01"}` (as
`tests/test_nanowell_page.py` does) and then calls
`controller.tr_on_selection_changed(ctx)`; "with `A01` selected" below means
that. Collection is off the GUI thread, so a page test then waits with
`qtbot.waitUntil(lambda: ctx.state.feature_slice("tracking").data is not
None)` before asserting. **Every test that asserts a number derived from
`gfp_mean_intensity` chooses the channel itself** and never relies on the
default, which on J13's dataset is `DAPI`: a page test sets `state.channel =
"GFP"` and `state.metric =
review.data.metric_labels.METRIC_KEY_TO_LABEL["mean_intensity"]` before the
collection it waits for (set them, then call `tr_recompute(ctx)`), and a pure
test passes `column="gfp_mean_intensity"` to `collect_wells`. That covers the
value assertions of rows J1, J4, J5, J9, J10 and K5 (101 to 211, 143 to 173,
254.5, 163). A
test that needs images sets `ctx.state.dataset.in_dir = tracked.root / "in"`
by hand, as `tests/test_scatter_cell_popup.py::plate_ctx` does, because the
minimal shell's `load_dataset` leaves it `None`. Every "Break it" is made on
HEAD and must produce an `AssertionError` whose message shows the wrong value
(CLAUDE.md §7.7 #2); `scripts/prove_guard.sh` cannot be used, because the
feature does not exist on the base branch.

**J13 — the test dataset (do this first).** *Depends on:* C1, C2, C7, C9, C10,
H1 (the writers and derivers it calls; signatures as those rows define them). *File:*
`tests/fixtures/tracked_dataset.py`. It does not build on
`tests/fixtures/mini_dataset.py` or `dataset_builder.py`: neither writes an
`in/` and `out/` layout, real label images, positions or more than three
timepoints. The layout it writes is the one
`tests/_page_datasets.py::image_plate` writes, which Review is known to load.

`build_tracked_dataset(dest, *, wells=("A01", "A02", "B01"), fovs=("001",
"002"), n_timepoints=12, gap_fov="002", gap_index=6, copies=None, stale=(),
untracked=(), failed=(), with_images=False, pixel_size_um=None, edits=None) ->
TrackedDataset`; `n_timepoints` above 12, the length of the script, or below 1
raises `ValueError`. `dest` is the dataset's root; Review loads `dest / "out"`.
`TrackedDataset` is a frozen dataclass with `root`, `out_dir` (`root /
"out"`), `in_dir` (`root / "in"`), `wells`, `timepoints` and `expected` (the
dictionary described below). `copies` defaults to `{"A02": 10}`.

*Timepoints.* `n_timepoints` tokens thirty minutes apart, `f"{i // 2:02d}h{(i
% 2) * 30:02d}m"`: `00h00m`, `00h30m`, … `05h30m` for twelve.
`util.timepoint.parse_hours` reads them as 0.0, 0.5, … 5.5, and the per-cell
`timepoint_hours` column holds those numbers.

*The script.* One block of 64 rows by 64 columns holds nine nuclei; a well
with `copies[well] = k` repeats the block `k` times side by side (field shape
`(64, 64 * k)`), copy `c` shifted `64 * c` columns and its nucleus ids raised
by `10 * c`. Each nucleus is a 5 × 5 square of its id in the label image
(`area_px` 25), centred on the position given. Timepoint indices are
inclusive.

| Nucleus | Indices | Centre (row, col) at index `i` | Linked from | What it is |
|---|---|---|---|---|
| 1 | 0 to 11 | `(8, 8 + 2 * i)` | itself | whole movie, straight line, 2 px a step |
| 2 | 0 to 3 | `(24, 12)` | itself | divides after index 3 |
| 3 | 4 to 7 | `(20, 12)` | 2 at index 3 | born, divides after index 7 |
| 4 | 4 to 11 | `(30, 12)` | 2 at index 3 | born, present at the end |
| 5 | 8 to 11 | `(17, 12)` | 3 at index 7 | born, present at the end |
| 6 | 8 to 11 | `(23, 12)` | 3 at index 7 | born, present at the end |
| 7 | 0 to 5 | `(40 − 7 * i, 40)` | itself | ends at row 5, inside the edge margin of 15: left the field |
| 8 | 0 to 6 | `(44, 24)` | itself | stationary, ends mid-field: lost |
| 9 | 3 only | `(44, 44)` | nothing | a track of one cell |

In a field with no gap, decision 5's numbering gives, for the first field of a
well with one copy: nucleus 1 is track 1, nucleus 2 track 2, nucleus 7 track
3, nucleus 8 track 4, nucleus 9 track 5, nucleus 3 track 6, nucleus 4 track 7,
nucleus 5 track 8, nucleus 6 track 9. Track 2's lineage is tracks 2, 6, 7, 8
and 9: three generations, two divisions; tracks 6, 7, 8 and 9 are born and
only track 6 is a complete cycle (one of four). The field named by `gap_fov`
has no label image, no cells and no rows at index `gap_index`, so the step's
rule (decision 8) splits its tracks there: the link table the fixture builds
has no link across the gap, and its record lists the gap. `gap_fov=None`
writes no gap.

*Values.* `gfp_mean_intensity` of a cell is `base(well) + 10 * index + n`,
with `n` the script's nucleus number (1 to 9, the same in every copy) and
`base` 100 for the first well, 300 for the second and 200 for the third, then
`100 * (position + 1)` from the fourth on (400, 500, 600, ...), so that no two
wells share a base. `dapi_mean_intensity` is 50. With the default
wells, at index 0 the nuclei present are 1, 2, 7 and 8 (mean `n` 4.5), so the
mean over tracks of `A01` is 104.5 and of `A02` 304.5; the mean of those two
wells is 204.5, and the mean over their pooled tracks, `A02` having ten times
as many, is 286.32 (to two decimals). `B01`, with one copy, has 4 tracks at
index 0 and a mean of 204.5, which is also the mean of the three wells' means,
so a test that must tell a right grouping from one that ignores membership
does not use `A01` and `A02` alone: Row J9 uses `A02` and `B01`, whose group
mean is 254.5 and whose pooled mean is 295.41.

*Files written, per well not in `untracked`:* the per-cell CSV
`out/measurements_<WELL>.csv` with the columns `image_plate` writes plus
`shape_centroid_row`, `shape_centroid_col` (the centres above, raw), `area_px`
and `shape_circularity` (0.785, the circularity of a square, for every
nucleus, because the real pipeline always writes it beside the centroids);
`out/<WELL>_out.zip` holding one real label TIF per field and timepoint, named
as `image_plate` names them (`exp_DAPI_<WELL>_<FOV>_<TP>_labels.tif`), always,
because the key (decision 3) is computed from those members;
`out/pipeline_info.json` with the keys `image_plate` writes (`schema`,
`separator`, `schema_fields`, `well_index`, `channel_index`, `fov_index`,
`tp_index`, `nuclear_token`, `fluor_tokens`, `available_timepoints`,
`available_fovs`), with the values `image_plate` gives the channels:
`nuclear_token` `"DAPI"` and `fluor_tokens` `["DAPI", "GFP"]`, in that order.
So the dataset's fluorescence channels are `DAPI` and `GFP` (the shape
columns above are present too, so a page that lists a Shape Features section
lists it here), and the default channel is `DAPI`, whose mean is 50 for every
cell. The dataset writes no `<WELL>_exchange.zip`: that file belongs to row F1,
which does not exist yet, and `write_well_tracks` removes a stale one when it
is given no exchange callable, so the dataset has the folder a run that
exported nothing would leave; and `out/tracks/` written by
`pipeline.track_tables.write_well_tracks(tracks_dir, well, links, table,
record)`, where `links` is the hand-built link table passed through
`derive_track_columns` and `add_positions`, `table` is `track_table(links,
well_timepoints=timepoints, fields=record["fields"])` with its default
`edge_margin_px`, and `record` is `pipeline.track_tables.build_record(well=…,
well_timepoints=…, provenance=…, parameters=…, fields=…)` (row C10; the
fixture writes no record by hand). `provenance` is `mode` `"greedy"`, `model`
`"fixture"`, `weights_hash` `"0" * 20`, `trackastra_version` `"0"`,
`drift_correction` true, `frame_interval_min` 30 and `nuclear_token` `"DAPI"`;
`parameters` holds C10's keys with the module's defaults and the dataset's
schema and separator; each field has `status` `"tracked"` (a field with a gap
is still `tracked`: the gap is its `gaps` list), `reason` null, its
`timepoints`, its `gaps`, its `drift`, `shape_px`, `tiling` null, its counts
and its `labels_digest` from `field_digests(out_zip_path, schema=…, sep=…)`.
*Drift.* The first field has zero drift at every timepoint. Every later field
has the cumulative drift `[0, -i]` at timepoint index `i`: the script's
centres are that field's **corrected** positions, and its label and raw
images, and its `shape_centroid_row` and `shape_centroid_col`, hold each
nucleus at `(row, col + i)`, so corrected equals raw plus drift (decision 4)
and a test that reads the wrong pair of columns sees a different number. Untracked wells
get the CSV and zip and no `out/tracks/` files. For a well in `stale`, one
label member of every field is rewritten with different bytes after the tracks
are written. For a well in `failed`, the record's fields all have `status` `"failed"` with
`reason` `"out of memory"`, `timepoints` as listed, `gaps` `[]`, `shape_px`
null, `drift` `{}`, `tiling` null and counts 0, and no links file is written
(decision 15). `with_images=True` adds `in/<WELL>.zip` with one raw TIF per
channel, field and timepoint, and `_tophat` members in the out zip, as
`image_plate` does; each image is `uint16`, 100 everywhere and `1000 + 100 * index` inside each
nucleus's square, so a cell brightens by a known amount (1400 at nucleus 3's
centre at index 4, 1600 at index 6, 1500 at nucleus 1's centre at index 5, which
row K1 reads). The image of the gap timepoint is written too, for every field
and channel, and shows the script's nuclei of that index (nucleus 1, 3, 4 and 8
for field `002` at index 6): the segmentation failed, the cells did not go away,
so it has a raw image and a tophat image, no label image and no per-cell row.
`pixel_size_um` writes an acquisition record with
`util.acquisition_record.new_record` and `write_record(root, payload)`:
`write_record` takes the dataset folder and writes
`<folder>/in/acquisition.json` itself (`record_path`), so it is given `root`,
never `root / "in"`, and the file lands at `root/in/acquisition.json`, one of
the two places row C5's `read_acquisition_record(out_dir)` looks; each timepoint made
with `new_timepoint()` (no start time, so hours still come from the tokens)
and carrying `pixel_size_um` with equal `x` and `y`, the shape row H4's
`pixel_size_um` reads; the record has a tile (null positions) for every well,
field and timepoint of the dataset, the gap's included, so that
`util.acquisition_record.validate_against_archives` finds nothing to report on
a dataset built with images. `edits` maps a well to a list of **complete** operations (each with its `id`,
`source` and `written_at`, as row L1 defines an operation) and the fixture
writes `<WELL>_edits.json` itself, in L1's file layout, with
`util.json_write.write_json_atomic`; it does not call `append_ops`, which
belongs to the one write path of decision 21. Rows K2 and L use it, and the
fixture's own test does not.

*`expected`* holds, per well, what the tests assert without recomputing it:
the track id of each `(fov, nucleus)` for copy 0, the lineage of track 2, each
track's `start` and `fate`, the well's track count, and the number of born and
complete tracks.

A `tracked_dataset` fixture in `tests/conftest.py` calls the builder with
`tmp_path` (a plain, non-autouse fixture may; CLAUDE.md §2 rule 4 is about
autouse fixtures) and returns the `TrackedDataset`.

*Tests* (`tests/test_tracking_fixture.py`): read the files back with
`read_links`, `read_table` and `read_record` and assert, for `A01` field
`001`, the nine track ids above, `start` and `fate` of each
(`first_frame`/`present_at_end` for track 1, `first_frame`/`divided` for 2,
`first_frame`/`left_field` for 3, `first_frame`/`lost` for 4,
`appeared`/`lost` for 5, `born`/`divided` for 6, `born`/`present_at_end` for
7, 8 and 9), `cycle_frames` 4 for track 6 and empty elsewhere; for field
`002`, that nucleus 1 is two tracks whose fate and start are `before_gap` and
`after_gap`; that `A02` has ten times the tracks of `A01`; that `review.data.track_store.load_well_tracks(out_dir, "A01", schema=…,
sep=…)` (the two values the fixture wrote into `pipeline_info.json`) reports
every field `tracked`, a `stale` well every field `stale`, an `untracked` well
as untracked; and that a cell of field `002` at index 5 has `corrected_col_px`
equal to its `shape_centroid_col` minus 5. *Break it:* write the label members after computing the digest
from different bytes; the `tracked` assertion fails with `stale`.

**J1 — the page exists.** *Depends on:* J13, C3, C4, C5, H4. *Files:* the
package; `review/features/registry.py`; `widgets/icons.py` only if the icon
below is refused.

Loading a well's tracks costs about 30 ms cold; J1 must not load every well's tracks synchronously on the window thread at dataset load (about 3 s for 96 wells) — tracks load per well when a page first needs them, and `tests/test_tracking_page.py` asserts that a dataset load calls `load_well_tracks` for no well. `tr_on_dataset_loaded` calls `track_join.report_unreported(ctx)` (C4), on the window thread, for the wells already loaded; the projector itself never notifies.

The descriptor, in full, beside the Nanowells one and built with that file's helpers (`_lazy_build`, `_lazy_hook`, `_lazy_state`,
`_MAIN`) and, for `redraw`, `view_state_io` and `services`, three module-level
factories written beside the Nanowells ones (`_redraw_nanowell`,
`_nanowell_view_state_io`, `_svc_nanowell_plot_link`), because each of those
three keywords takes a function of no arguments that returns the callable,
which none of the four helpers makes: `def _redraw_tracking(): from
review.features.tracking.controller import tr_redraw; return tr_redraw`; `def
_tracking_view_state_io(): from review.features.tracking.view_state_io import
apply_tracking, snapshot_tracking; return snapshot_tracking, apply_tracking`;
`def _svc_tracking(name): def factory(): from review.features.tracking import
controller; return getattr(controller, name); return factory`; every target
named as a string so the registry imports nothing of the package at module
scope:

```
FeatureDescriptor(
    name="Tracking", group="Assays", on_phone=True, icon="move",
    style_facets=_lazy_state("review.features.tracking._style_facets", "style_facets"),
    rail_sections=_MAIN,
    build=<lazy: review.features.tracking.tab_view.build_tracking_tab>,
    lazy_only=True,
    states=(StateSpec("tracking", <lazy: review.features.tracking.state.TrackingState>),),
    on_activate=<lazy: controller.tr_on_activate>,
    on_dataset_loaded=<lazy: controller.tr_on_dataset_loaded>,
    on_selection_changed=<lazy: controller.tr_on_selection_changed>,
    on_channel_changed=<lazy: controller.tr_on_channel_changed>,
        redraw=_redraw_tracking,
    view_state_io=_tracking_view_state_io,
    per_well_selection=True,
    # services={"tracking.show_track": …, "tracking.track_of": …} are written by K5, with their functions
)
```

It passes no `persistence`, `parent`, `plate_drag_source`,
`fold_change_scope_factory`, `plot_card_decorator`, `observations`,
`single_well_selection`, `subtab_inset` or `sheet`, and leaves `removable` at
its default of true. `rail_sections=_MAIN` is what gives the page the rail's
plate. `"move"` is a glyph `widgets/icons.py::_GLYPHS` already has and no rail
page uses; `tests/test_rail_sections_are_declared.py` requires a top-level
page's icon to be one of that dictionary's glyphs.

*The page's settings are not written to the dataset's persistence file.* There
is no `review/persistence/tracking.py`, no `persistence=` on the descriptor
and no entry in `review/persistence/reset_scopes.py`. `TrackingState` starts
at its defaults on every dataset load (`tr_on_dataset_loaded` first calls
`review.data.track_store.clear_memo(keep=str(ctx.state.dataset.data_dir))`,
which frees the previous dataset's tracks, row C3, and then replaces the
slice's stored fields with a fresh `TrackingState`'s and empties `data`,
`hits` and `bridge`) and travels only with a
Saved Plot, through `view_state_io` (row J10). There is no `reset_tracking`:
`review/persistence/view_state.py` has no place to register one.

`build_tracking_tab(ctx, parent)` follows `build_nanowell_tab` in this order:
`make_plot_area(parent)`; `build_view_bar(ctx, state.view)` (a `QTabBar` with
object name `PlottingSubTabs`, one tab per view with the view key as its tab
data, registered as `_tr_view_bar` and with
`review.core.app_shell_view.register_page_tabs(ctx.window, "Tracking", bar)`;
changing tab calls `controller.set_view(ctx, view)`, which, when the view
differs, sets `state.view`, calls `_tr_refresh_controls` (so the band shows
that view's controls), switches the stacked widget to the table for `table`
and to the card otherwise, and calls `tr_redraw(ctx)`: every view is drawn
from the same collected data, so changing view collects nothing); `ControlBand(plot_area)`;
`Binder(controls.TrackingStore(ctx))` registered as `_tr_binder`;
`render_band(band, SPECS, binder, …)`; the Display page, made with
`review.core.inspector_panels.make_popover_button("Display", band, ctx=ctx,
root=True)` as Nanowells makes its own, holding the Appearance controls of row J4, laid out in it the way
`build_nanowell_tab` lays out its own Display page; the band's actions, in
this order: *Correct tracks…* (built and wired by rows L5 and L6; row J1
builds nothing for it), then the Share button from `build_plot_save_menu(ctx,
band, card_key="_tr_card", data_label="Save track table…", data_cb=<row J8's
export>, data_tooltip="Save the table of tracks for the selected wells, as the
Table view lists it.", cells_cb=lambda: export_cell_data_from(ctx, cell_scope,
unavailable="There are no tracked cells in the selected wells."))` added with
`band.add_action`, then `band.add_action(display_btn)` (the Display button
must be an action of the band: `finish_band` takes it out of the row and finds
the Appearance tab through it, and without it the Display page cannot be
reached), then `band.add_action(make_style_button(ctx, band, "tracking"))`,
then `review.core.band_fixed_actions.finish_band(band)`; a
`widgets.notice.Notice` built hidden and registered as `_tr_notice` (row J3
fills it); the status label, a word-wrapped `QLabel` with the property
`textRole` set to `"help"`, registered as `_tr_status`; a `PlotCard`
registered as `_tr_card`, its figure as `_tr_fig` and its canvas as
`_tr_canvas`; `apply_plot_card_decorators(ctx, card, "Tracking")`;
`card.plotThemeChanged` connected to `tr_redraw`;
`card.canvas.mpl_connect("button_press_event", …)` (row J10); the table widget
of row J8, registered as `_tr_table`; a `QStackedWidget` holding the card and
the table, which is what `wrap_with_empty_state(ctx.window, host, icon="move",
reason=controller.tracking_empty_reason)` wraps; and the registrations
`_tr_refresh_controls` and `_tr_page_visible` (`plot_area.isVisible`), as
Nanowells registers its own.

*The hooks*, following the Nanowells controller's (`nw_on_activate`,
`nw_on_selection_changed`, `nw_on_channel_changed`, `nw_on_dataset_loaded`).
`tr_recompute(ctx)` does nothing while the page is not built (`_tr_canvas` is
not registered) or not visible (`_tr_page_visible()` is false): a hidden page
collects when it is next shown, which is what `tr_on_activate` is for. When it
runs it adds one to `state.request`, starts the collection and keeps the
bridge. `tr_on_activate(ctx)`: return when the page is not built; else
`_tr_refresh_controls`, then `tr_recompute(ctx)` when `state.data` is `None`
or its wells are not the page's wells, else `tr_redraw(ctx)`.
`tr_on_selection_changed(ctx)`: return when the page is not built; clear the
focus when the focused well is no longer among the page's wells (row J10);
`_tr_refresh_controls`; `tr_redraw(ctx)` at once from the wells already
collected (wells no longer chosen are not drawn); then `tr_recompute(ctx)`,
which a hidden page skips. `tr_on_channel_changed(ctx)`: the dataset's
channels changed, so call `_tr_refresh_controls` (the Channel and Property
lists are re-read, and a stored channel no longer offered falls back to the
first) and then `tr_recompute(ctx)`. The page's tests show the window
(`window.show()` and `qtbot.waitExposed(window)`) before they call a hook, so
the page is visible.

*Group names.* This row also makes the move the *Groups and wells* paragraph
relies on: `named_groups`, `well_names`, `_with_well` and `_untaken` go,
bodies unchanged, from `review/features/nanowell/controller.py` to
`review/core/group_names.py` (which is not feature-owned and is not in the
Tracking entry of `profiles/full.toml`), and the Nanowells controller does
`from review.core.group_names import _untaken, _with_well, named_groups,
well_names`, so every caller and test of `nanowell.controller.named_groups`
and the rest is unchanged. `scripts/test.sh --nanowell-features` passes after
the move, and `tests/test_tracking_groups.py` asserts
`review.features.nanowell.controller.named_groups is
review.core.group_names.named_groups`.

`cell_scope_compute.py::cell_scope(ctx)` is modelled on
`review/features/nanowell/cell_scope_compute.py::cell_scope` and returns
`scope_from_ctx(ctx, plot="tracking", wells=<a tuple of `(group name, well)`
pairs, the shape `CellScope.wells` has: for each `(name, wells, rset)` of
`plot_group_well_lists(ctx, fallback_to_all=False)`, `(name, well)` for each
of its wells that is usable>, timepoints=(), include_gate=True, tp_fallback=False,
required_columns=("track_id",), notes=(…))`. The `plot` name is lower case, as every other page's is (`"bar"`, `"line"`,
`"heatmap"`, `"multivariate"`); it is written into the file's `# plot:` line
and makes the default file name `tracking_cells.csv`
(`review/features/export/service.py` builds
`f"{scope.plot}_cells{tp_tag}.csv"`, and the tag is empty with
`timepoints=()`). So Share ▸ Save cell data… writes every included cell that
is in a track, at every timepoint, of the selected
wells that have usable tracks, with every column of the loaded rows, the
joined track columns among them. It does not follow the view's filters
(shortest track and the rest); its note says so: `Every cell that is in a
track, at every timepoint. The page's track filters do not apply to this
file.`

*Tests* (`tests/test_tracking_page.py`): build through `build_page(qtbot,
"Tracking", tracked.out_dir)` on `build_tracked_dataset(dest, wells=("A01",),
fovs=("001",), gap_fov=None)` with `min_steps` set to 0, wait for the
collection, and assert that the figure registered as `_tr_fig` holds a line
whose `gid` is `"track:A01:1"` and whose y data are `[101, 111, 121, …, 211]`
(track 1's twelve values), and that the tab bar's texts are the five view
names in order. Through the real `ReviewApp`, the page is covered by
`tests/test_app_smoke.py::test_no_tab_builder_raised_while_draining` (slow
lane; run that one file with `scripts/test.sh tests/test_app_smoke.py -m ""`).
In `tests/test_tracking_cell_scope.py`: `cell_scope(ctx).required_columns == ("track_id",)` and, with `A01`, `A02` and
`B01` selected on a dataset built with `untracked=("A02",)`,
`cell_scope(ctx).wells == (("A01", "A01"), ("B01", "B01"))`. *Break it:* raise inside `build_tracking_tab`; the page
test fails on the missing figure, and the smoke test on its log line. Pass
`timepoints=("00h00m",)` in the scope; the scope test fails.

**J2 — rosters.** *Depends on:* J1; the README heading of row G1 is committed
with this row (decision 20). Each roster below gains the entry shown, exactly.
Two existing tests pin the list of pages and must change in this row's
commit: `tests/test_rail_nav_groups.py::
test_each_group_after_home_opens_with_its_caption`, whose expected listing
gains `"Tracking"` after `"Nanowells"` in the `# Assays` group (the order is
the registry's, so place the descriptor between Nanowells and smFISH); and
`tests/test_surface_depth.py::PAGES`, which gains `"Tracking"` beside
`"Nanowells"` so `test_the_page_list_is_the_registry_s` still holds. Before
committing, run `grep -rn '"Nanowells"' tests/` and account for every hit:
either it is in the table below, or it is a nanowell-only test.

| Roster | Entry |
|---|---|
| `review/core/app_state.py::_FEATURE_STATE_OWNERS` | `"tracking": "Tracking"` |
| `review/core/plot_style.py::_FIG_PREF_KEY_MAP` | `("_tr_fig", "tracking")` |
| `review/core/selection_controller.py::_EXTRA_REP_MIRROR_TABS` | `"Tracking"` added to the frozenset |
| `review/core/selection_controller.py::_GROUP_EDIT_FOLLOWERS` | `"Tracking"` appended |
| `review/core/plot_card_actions.py::_CARDS` | `("_tr_card", "tracking.png")` |
| `review/features/export/properties_view.py::_FIGURE_OWNING_FEATURES` | `("_tr_fig", "Tracking")` (the tuple is widget key, then feature name) |
| `review/features/export/style.py`, the scope mapping that holds `"nanowell": ("_nw_fig", "_nw_canvas", "nanowell_figure")` | `"tracking": ("_tr_fig", "_tr_canvas", "tracking_figure")` |
| `ui/help_topics.py::SECTION_BY_PAGE` | `"Tracking": "Cell tracking"`, with the heading `### Cell tracking` added to `_Docs/Markdowns/README_WellViewer.md` under `## Review mode — exploring results` in the same commit |
| `scripts/profile_build.py::README_SECTION_FEATURES` | `"Cell tracking": "Tracking"` |
| `profiles/full.toml` | a `[[feature]]` table with `name = "Tracking"`, `paths` listing every path in §5.11's first table, `tests = ["tests/test_tracking_*.py"]`, and a comment above it saying what stays in every build and why, as the Nanowells entry has |
| `tests/_spec_pages.py::SPEC_PAGES` | `"review.features.tracking.controls": (_tracking_page, _tracking_views, lambda ctx: ctx.widgets.get("_tr_binder"), _tracking_quiet)`, the four helpers written beside the Nanowells ones and doing for Tracking what `_nanowell_page`, `_nanowell_views` and `_nanowell_quiet` do for Nanowells, on J13's dataset |
| `tests/test_a_page_has_the_three_fixed_actions.py::PAGES` | `"Tracking": ((False, True, False), True)`, the row Spatial has; read that file's docstring for what each flag asserts and correct the row to what the built page has if the test says otherwise |
| `tests/test_plot_save_menu.py::PLOT_TAB_VIEWS` | `"tracking/tab_view.py"` |
| `tests/test_export_menu_acts_on_its_own_card.py::_TAB_VIEWS` | `"review/features/tracking/tab_view.py"` |
| `tests/test_labels_are_sentence_case.py`, the list of pages that names `"Nanowells"` | `"Tracking"` |
| `tests/test_rail_sections_are_declared.py`, the parametrised rows that hold `("Nanowells", {"_sidebar_main_frame"}, 1)` | `("Tracking", {"_sidebar_main_frame"}, 1)` |
| `tests/test_properties_panel_redraws.py`, the list `["Spatial", "Multivariate", "Response Curves"]` | `"Tracking"`, if that test's fixture can build the page on its dataset; otherwise row J11's own test stands in for it and the reason is written at the list |
| `tests/visual/render_views.py` | after the Spatial block, `if goto(app, rev, "Tracking"): grab(w, "27-tracking", "…")` with that file's caption convention |
| `tests/test_feature_removal.py`, `tests/test_feature_profile.py` | row J14 |

`tests/test_review_bands_fit_one_row.py` is **not** joined, and the reason is
written as a comment at its list: the Traces band holds five controls and
wraps to two rows at 1440 px, which the design accepts (`DESIGN.md` §11.11),
and the Nanowells page is not in that list either. `review/persistence/` gains
nothing (row J1), so the profile's `paths` name no persistence module.

*Tests:* the existing guards over those rosters
(`test_feature_slice_names.py`, `test_figure_pref_keys.py`,
`test_properties_panel_keys.py`,
`test_every_properties_figure_declares_its_facets.py`,
`test_every_spec_module_is_walked` in the spec-pages tests,
`test_a_page_has_the_three_fixed_actions.py`, `test_plot_save_menu.py`,
`test_export_menu_acts_on_its_own_card.py`,
`test_labels_are_sentence_case.py`, `test_rail_sections_are_declared.py`) pass
with Tracking present. One test is added,
`tests/test_tracking_is_wired_everywhere.py`: it takes the page's name, state
slice and widget keys from the feature registry's `Tracking` descriptor and
from `tab_view.py` (never from a second list), imports each production roster
in the table above, and asserts the exact entry is in it, failing with the
roster's qualified name. *Break it:* delete the `_CARDS` entry; the test fails
naming `review.core.plot_card_actions._CARDS`.

*Also in this commit (row L9):* the test that the `Tracking` entry of `profiles/full.toml` has a path that contains `review/features/tracking/_motile_launcher.py` (so a build without the feature does not ship the launcher), written in `tests/test_tracking_launcher_ships.py`; with it, row L9 moves to `done`. *Break it:* drop the launcher's folder from the entry's `paths`.

**J3 — states.** *Depends on:* J1, C3. *Files:* `controller.py`, `collect.py`,
`caption_compute.py`, `tab_view.py`.

`tracking_empty_reason(ctx) -> EmptyReason | None`
(`review.core.ui_helpers.EmptyReason(title, hint)`; the wrapper shows "No
dataset" itself and does not consult this function without one). It returns,
first match:

1. No file matches `out/tracks/*_record.json` in the dataset:
   `EmptyReason("This dataset has no tracks", "Tracks are made by a remote run
   with Track cells ticked on the Analyze form. Nanowell runs are not
   tracked.")`. This is a directory listing and loads nothing.
2. `state.data` is `None` (no collection has landed): `EmptyReason("Reading
   tracks…", busy=True)`.
3. No selected well is usable, one or more selected wells are `stale`, and no
   selected well is `failed`, `unreadable` or `untracked`: `EmptyReason("The
   tracks are out of date", "These tracks were made from earlier segmentation
   masks, so they no longer describe the plate's cells. Run the plate again
   with Track cells ticked to draw this page.")`. The hint carries no date:
   nothing on disk records when the plate was segmented again.
4. No selected well is usable, otherwise: `EmptyReason("None of the selected
   wells has tracks", hint)`, where `hint` is `Tracked wells in this dataset:
   <names>.` followed by one sentence per selected well, at most three,
   `<WELL>: <reason>.` (the reasons of *Well status* above), and `And <k>
   more.` when there are more. `<names>` is the wells that have a record file,
   in plate order, joined with `, `, cut after twelve with ` and <k> more`.
5. Otherwise `None`: the page draws.

With no well in the page's list at all (nothing selected, or every group
hidden), case 4 applies with the title `No wells selected` and the hint
`Select wells on the plate to see their tracks.`

Stale tracks draw nothing in any state: a stale field's rows are already
dropped by the store, and a stale well is never usable.

**Partly tracked.** When the page draws and `k` of the `n` selected wells are
not usable, four things say so, each built by a function in
`caption_compute.py`:

- the notice (`_tr_notice`, severity `widgets.notice.ATTENTION`, a module-level constant,
  no action button,
  shown; hidden when `k` is 0): lead `<k> of <n> selected wells have no
  tracks.` (`1 of <n> selected wells has no tracks.` for one), text `<WELL>:
  <reason>.` for each, at most five, then `And <j> more.`, then `The figures
  are drawn from the other <n − k>, and say so.` The design's *Show the run
  log* action is not built: Review has no record of which run log belongs to a
  loaded dataset.
- the status line starts `<n − k> of <n> selected wells in <g> groups` in
  place of `<n> wells in <g> groups` (`<g>` counts the groups of the selected wells, drawn or not, since the
  clause describes the selection; `caption_compute.wells_clause(cover)` derives it from the coverage);
- the figure's first caption line, drawn in the warning colour (row J11): `<k>
  of <n> selected wells are not drawn: <WELL> (<reason>), ….` followed, for each group that is drawn (one or more usable wells) from fewer
  wells than it has, by ` <group> is drawn from <a> of its <b> wells.`; a
  group with no usable well is not drawn and gets no clause, its wells being
  named already;
- the group's own label under its column or at its panel head gains the line
  `<a> of <b> wells` (a group with nothing drawn is not drawn and gets no label, never `0 of <b> wells`).

The corrections notice (returned edits, with *Apply* and *Discard*) is row
L7's and is a separate widget: `widgets.notice.Notice` has one action button,
so it cannot carry two.

*Tests* (`tests/test_tracking_states.py`): pure tests of `well_status` on
hand-made `WellTracks` for each kind, asserting `reason` exactly, with the
failed case reading `tracking failed (out of memory)` from J13's `failed=`
record. Page tests through `build_page`: `untracked=` every well gives title
and hint 1 exactly; `stale=("A01",)` with `A01` selected gives 3; `A01`
selected with `untracked=("A01",)` and `B01` tracked gives `None of the
selected wells has tracks` and the hint `Tracked wells in this dataset: A02,
B01. A01: not tracked in this run.`; with `A01`, `A02`, `B01` selected and
`failed=("B01",)`, the notice's lead is `1 of 3 selected wells has no
tracks.`, its text names `B01: tracking failed (out of memory).`, the figure's first caption text is exactly `1 of 3 selected wells are not
drawn: B01 (tracking failed (out of memory)).` (`B01` is a group of its own
with no usable well, so there is no group clause), the status label starts `2 of
3 selected wells`, and no drawn line's `gid` names `B01`. *Break it:* return
`None` from case 3 (the stale test finds a figure); drop the caption's warning
line (the partial test fails on the caption text).

**What `collect_wells` returns (used by J4 to J9).**
`collect.py::collect_wells(ctx, wells, column) -> dict[str, WellData]`, called
through `core.worker_bridge.run_off_thread` by `tr_recompute` (the returned bridge is kept on `state.bridge`; a result whose request number
is not `state.request` is dropped). For each well it calls `review.data.track_join.load_for(ctx, well)` (row C3's
one helper, which passes the dataset's schema and separator to
`load_well_tracks`) and, for a usable well, reads the rows with `review.data.data_loading.get_rows(ctx, well)`, one
well at a time. `WellData` is a frozen dataclass: `status` (`WellStatus`);
`timepoints` (the well's ordered tokens); `hours` (`well_hours(...)`, or
`None`); `interval` (row C5's result, or `None`); `units` (row H4's `Units`);
`drift_corrected` (the record's `provenance["drift_correction"]`); `table` (the store's per-track table with `first_index`, `last_index` and
`steps` added, `all_included` and `any_included` per track, and `spans_movie`
per track: `spans_movie` is a column of the links, not of `TRACK_COLUMNS`, the
same for every cell of a track, so the per-track value is the first cell's); `cells` (one row per cell that
has a `track_id`, with `fov`, `timepoint`, `index`, `nucleus_id`, `track_id`,
`parent_track_id`, `root_track_id`, `corrected_row_px`, `corrected_col_px`,
`step_px`, `shape_centroid_row`, `shape_centroid_col`, `area_px`, `included`,
`track_edited` when the links carry it, and `value`, the chosen column,
missing where `included` is false or the column is absent). A well that is not
usable has `status` and nothing else. `column` is `col_for_scatter_axis(ctx,
state.channel, state.metric)` after the empty defaults are resolved to the
first options.

**J4 — Traces.** *Depends on:* J1, J3. *Files:* `traces_compute.py`,
`renderer.py`, `controls.py`, `caption_compute.py`.

*Test carried from J3 (§4's table).* In `tests/test_tracking_states.py`, through `build_page` on `build_tracked_dataset(..., wells=("A01", "A02", "B01"), fovs=("001",), gap_fov=None, failed=("B01",))` with all three wells selected and after the collection: the figure's first caption text is exactly `1 of 3 selected wells are not drawn: B01 (tracking failed (out of memory)).`, `_tr_status` starts `2 of 3 selected wells in 3 groups`, and no drawn line's `gid` names `B01`. `traces_caption` puts `caption_compute.partial_caption(controller.page_coverage(ctx))` first, and the status line opens with `caption_compute.wells_clause(...)`; J4 calls these and does not rewrite them. *Break it:* drop the caption's warning line.

*The status line has one owner.* J4 sets `TrackingState.summary` (the page's
sentence, `""` until a view fills it) and calls `controller.refresh_status(ctx)`;
it never sets `_tr_status` directly. `refresh_status` joins the summary with
`RoundTrip.status_text()` by `" · "` when both are present, so a redraw never
removes the session's sentence and a session never removes the summary
(`RoundTrip` emits `status_changed`, connected to `refresh_status`, and
never calls `setText`).

*Test carried from J1 (§4's table).* In `tests/test_tracking_page.py`, build through `build_page(qtbot, "Tracking",
tracked.out_dir)` on `build_tracked_dataset(dest, wells=("A01",), fovs=("001",), gap_fov=None)` with `min_steps` 0,
wait for the collection, and assert the figure registered as `_tr_fig` holds a line whose `gid` is `"track:A01:1"` and
whose y data are `[101, 111, 121, …, 211]`. J1 could not write it: nothing draws before this row.

*Test carried from J2 (§4's table).* This row adds the first `ControlSpec` to `controls.py`, so it adds the `SPEC_PAGES` entry
`"review.features.tracking.controls"` in `tests/_spec_pages.py`, with `_tracking_page`, `_tracking_views` (one view per entry of
`state.VIEWS`), `lambda ctx: ctx.widgets.get("_tr_binder")` and `_tracking_quiet`, in this row's commit. It is a `SPEC_PAGES`
entry and never a `WALK_EXEMPT` one: the page's controls are exactly what the walk exists to measure.

*Controls* (band, `place=k.band()`, visible when the view is `traces`; labels
exactly; `k` is `ui.controls.spec`): `Channel` (kind `CHOICE`; options
`controls.channel_options(ctx)`; `registry="_tr_channel_cb"`); `Property`
(kind `CHOICE`; options `metric_options(ctx, channel_entry=<the channel>,
smfish_channel=<the channel>)`, the shown value `metric_choice`;
`disabled=lambda s: metric_disabled_reason(s.ctx, channel_entry=s.channel)`,
which greys the whole control for a shape feature with the app's own
sentence); `Time axis` (kind `SEGMENTED`: `Acquisition time`, `Since birth`);
`Tracks` (kind `CHOICE`: `All tracks`, `Whole movie only`, `Born in the
movie`); `Shortest track (h)` (a steps box as defined under *Steps*, key
`min_steps`). The control is called Property, the word every other page uses
for it, where the design document's table says Measurement. Display page (Appearance, row J1):
`Panels` (segmented: `One per group`, `Together`); `Lines drawn at most` (spin
box, 0 to 5000, default 300); the toggles `Single tracks`, `Well means`,
`Band: ± SD across wells`, each on by default.

*Compute.* `collect_traces(wells: dict[str, WellData], groups, *, x_mode,
tracks, min_steps, max_lines, focus=None, min_tracks_for_mean=5) ->
TracesData`. `groups` is a list of `(name, [wells])`. Per well, each track is
classified in this order and counted once: `one_frame` (`steps == 0`); `short`
(`steps + 1 < min_steps`: the frames the track spans, as a cell cycle's `cycle_frames` is); `no_birth` (`x_mode == "since_birth"` or `tracks ==
"born"`, and `start != "born"`); `not_whole_movie` (`tracks == "whole_movie"` and the track's `spans_movie`, a
column `WellData.table` carries, is false); `excluded` (`any_included` is false);
else kept. A kept track's points are its cells in timepoint-index order (sort
by `index`; never rely on the frame's row order): `x` is the well's hours at
the cell's index (the index itself when hours are `None`), minus, in
`since_birth`, the hours at the track's first index; `y` is `value` (missing
stays missing, so the line breaks there). The **well mean** at an `x` is the
mean of the kept tracks' values present at that `x`; in `time` mode it is
defined where one or more tracks have a value, in `since_birth` where
`min_tracks_for_mean` or more do. The **group mean** at an `x` is the mean of
its usable wells' well means, defined only where every one of those wells'
means is defined; its spread is the sample standard deviation (`ddof=1`) of
those well means, and `None` for a group of one well. The **drawn sample**:
when the kept tracks of the selection outnumber `max_lines`, `max_lines` keys
are chosen from the sorted list of `(well, track_id)` with
`numpy.random.default_rng(zlib.crc32("|".join(f"{w}:{t}" for w, t in
keys).encode()))`, so the same selection draws the same lines; the focused
track is always drawn in addition. Means use every kept track. `TracesData`
holds `tracks: dict[(well, track_id), (x, y)]`, `drawn: list`, `well_means:
dict[well, (x, y)]`, `group_means: dict[name, (x, mean, sd_or_None,
n_wells)]`, and `counts` with `kept`, `drawn`, `one_frame`, `short`,
`no_birth`, `not_whole_movie`, `excluded`.

*Draw.* `renderer.draw_traces(fig, data, groups, *, colours, labels, options,
focus, cursor_x) -> list[Hit]`: one panel per group sharing y, or one panel
when `panels == "together"`; each drawn track a line with `gid`
`"track:<WELL>:<track_id>"`, each well mean a line with `gid` `"well:<WELL>"`,
each group mean a line with `gid` `"group:<name>"` and its band a
`fill_between` at 30% opacity; widths and the legend entries as `DESIGN.md`
§3.1; the panel head `<group>` and under it `<w> wells · <t> tracks` (`1
well`, `1 track`); x label `Time (h)`, `Time since birth (h)`, `Frame` or
`Frames since birth`; y label `value_column_label(column)`. It returns one `Hit(key, ax, xy_data, timepoints)` per drawn track for row J10
(`xy_data` an `(n, 2)` array of the vertices in data coordinates, `ax` the
axes they were drawn in) and ends, as every draw function here does, with the
caption and `apply_export_style_to_current` (row J11). A hit holds no pixel
position, because the style pass, a tick adjustment or a resize after the draw
would move every pixel: positions are turned into pixels at the moment of the
click.

*Caption* (`caption_compute.traces_caption(counts, …) -> list[str]`, drawn
inside the figure, warning lines of row J3 first): `All <kept> tracks drawn.`
or `<drawn> of <kept> tracks drawn: a random sample that stays the same on a
redraw. The means use all <kept>.`; when anything was left out, `<n> tracks
left out: <a> one frame long, <b> shorter than <X>, <c> with no birth in the
movie, <d> not spanning the whole movie, <e> with no included cell.` with zero
parts omitted and `<X>` written as the box shows it (`2.0 h` or `4 frames`);
`Thick line: the mean of the group's well means (n = <w> wells). Band: ± SD
across wells. Thin lines: single tracks.`, with `one well: no spread` in place
of the band sentence for a group of one; in `since_birth`, `Time since birth
starts each track at the division that made it. A mean stops where fewer than
5 tracks of a well remain.` *Status line:* `<n> wells in <g> groups · <T>
timepoints, 0 to <H> h · <t> tracks in <l> lineages · Click a line to follow
that cell` (`<T> frames` in place of the hours clause when hours are unknown).

*Tests* (`tests/test_tracking_traces.py`), on `wells=("A01",), fovs=("001",),
gap_fov=None` unless stated. Pure, on `collect_wells`' output: with
`min_steps=0`, track 6 is `x = [2.0, 2.5, 3.0, 3.5]`, `y = [143, 153, 163,
173]` in `time` and `x = [0, 0.5, 1.0, 1.5]` with the same `y` in
`since_birth`, on a `cells` frame shuffled out of time order first; with the
default `min_steps` of 4 the kept tracks are 1, 3, 4 and 7 and the counts are
`one_frame` 1, `short` 4; in `since_birth` with `min_steps=0` the counts are
`one_frame` 1, `no_birth` 4; `max_lines=3` on the nine tracks of
`min_steps=0`, one of them excluded as one frame, draws three, the same three
on a second call, and `counts` says 3 of 8; with `min_tracks_for_mean=5` in
`since_birth`, `A01` (four born tracks) has no well mean and a well built with
`copies={"A01": 2}` has one over `x = 0 to 1.5`; a cell with `included` false
gives a missing `y` at its index and the well mean there is the mean of the
others. Captions: the two sentences for the default case read exactly `All 4
tracks drawn.` and `5 tracks left out: 1 one frame long, 4 shorter than 2.0
h.` Page: after `build_page`, the lines' `gid`s are exactly the four kept
tracks' and the status label's text is `1 well in 1 group · 12 timepoints, 0
to 5.5 h · 9 tracks in 5 lineages · Click a line to follow that cell`. *Break
it:* take the track's first row in the frame as its birth instead of its first
index (the shuffled since-birth case fails); count a one-frame track under
`short` (the caption fails); draw the well mean where one track remains in
`since_birth` (the `min_tracks_for_mean` case fails).

**J5 — Lineage.** *Depends on:* J4 (the collected data). *Facet carried from J1:* J1 declares `colour_limits` in
`_style_facets.py::lacks` because nothing draws a colour bar yet (Properties would offer a row that does nothing, which
`tests/test_colour_limits.py` refuses); this row, which draws the Lineage view's colour bar, moves it to `has`, withholds
it from the other views again, and adds `"_tr_fig": "tracking"` to that test's `_FEATURE_OF`. It reads
`state.focus`, a field row J1's state already has, and needs neither row J10's
picking nor the viewer; the test of a focused lineage's highlight lands with
J10. *Files:* `lineage_compute.py`, `renderer.py`, `controls.py`.

*Controls* (band, view `lineage`): `Lineage` (combo: `Of the focused track`,
then every lineage of the usable selected wells, largest first, ties by well
order then root id, each as `<root> in <WELL> (<n> tracks)`, `(1 track)` for
one); `Channel` and `Property` (the two specs of Traces, visible in this view too,
and the same two state fields); `Color by` (kind `SEGMENTED`: `Property`,
`None`, stored as `colour_by` `"measurement"` or `"none"`). With `Of the focused track` chosen and no track focused, the subject
is the first entry of that list (the largest lineage).

*Compute.* `layout_lineage(table, root_track_id, x_of_index) ->
LineageLayout`, on one well's per-track table. Tracks of the lineage are those
whose `root_track_id` is the root. A track's daughters are the tracks whose
`parent_track_id` is it, in ascending `track_id`. Leaves (tracks with no
daughters) take `y = 0, 1, 2, …` in the order of a depth-first walk from the
root that visits daughters in that order; a track with daughters has the mean
of its daughters' `y`. `x0` and `x1` are `x_of_index(first_index)` and
`x_of_index(last_index)`. For each track with daughters there is one
connector: a vertical segment at the parent's `x1` from the lowest to the
highest daughter `y`, and for each daughter a horizontal segment at the
daughter's `y` from the parent's `x1` to the daughter's `x0`. `LineageLayout`
holds `branches: dict[track_id, (x0, x1, y)]`, `connectors: list[((xa, ya),
(xb, yb))]`, `leaf_order: list[track_id]`, `generations` (highest `generation`
minus the root's, plus one), `divisions` (tracks with two or more daughters),
and `ends` (a count per `fate` of the leaves). `branch_values(cells, layout)
-> dict[track_id, (x, value)]` gives each branch its cells' values in index
order; `colour_range(values) -> (lo, hi)` is the 2nd and 98th percentile of
the lineage's present values (`numpy.nanpercentile`), and `None` when none is
present.

*Draw.* A branch is a strip coloured per cell by `value` with the map
Nanowells uses (`MAP_CMAP`; copy the constant's value, do not import the
package) over `colour_range`, grey where the value is missing or `Color by`
is `None`; its id (`#<track_id>`) above its start; the mark at a leaf's end by
`fate`: `>` for `present_at_end`, a square for `left_field`, `x` for `lost`, a
short vertical bar for `before_gap`; a dividing branch ends in its connector.
Legend: `Present at end`, `Left the field`, `Lost`, `Before a gap` (only when
one is drawn), `Focused track`. The lineage is never compressed (decision 17):
the row pitch is fixed and the figure's height is `max(base, top + PITCH_IN *
len(leaf_order))` inches with `PITCH_IN = 0.32`, set through the plot card as
the Nanowells page sets a taller figure. Title in the figure: `Lineage <root>
· <WELL> · field <fov>`, the field written as its token.

*Caption:* `Lineage <root> in <WELL> · field <fov>: <n> tracks over <g>
generations, <d> divisions. Ends: <a> present at end, <b> lost, <c> left the
field.` (with `, <e> before a gap` when not zero); `A branch is one track; it
forks where the cell divided. Lost means the link ends: a missed link, a
missed segmentation, or death, which tracking cannot tell apart.`; `Color
runs over the 2nd to 98th percentile of this lineage's values.` (omitted for
`None`). *Status line:* `The lineage of the focused track · Click a branch to
open that track`, or `Lineage <root> in <WELL> · Click a branch to open that
track` when it was chosen from the list.

*Tests* (`tests/test_tracking_lineage.py`): on `A01` field `001`, root 2 with
`x_of_index = hours`: `leaf_order == [8, 9, 7]`; branch `y` of 8, 9, 6, 7 and
2 are `0, 1, 0.5, 2, 1.25`; branch 6 is `x0 = 2.0`, `x1 = 3.5`; the connectors
contain the vertical `((1.5, 0.5), (1.5, 2))` and `((3.5, 0), (3.5, 1))` and
the horizontal `((1.5, 0.5), (2.0, 0.5))`; `generations == 3`, `divisions ==
2`, `ends == {"present_at_end": 3}`; `branch_values` of track 6 is `[143, 153,
163, 173]`; `colour_range` of `[1, 2, …, 101]` is `(3.0, 99.0)`. Caption
exactly `Lineage 2 in A01 · field 001: 5 tracks over 3 generations, 2
divisions. Ends: 3 present at end, 0 lost, 0 left the field.` Page: with the
view set to `lineage` and no focus, the drawn subject is root 2 (the largest
lineage) and the figure has five artists whose `gid` is `"branch:A01:<id>"`.
*Break it:* assign `y` in track-id order (the `y` assertions fail); put the
fork at the daughters' `x0` (the connector assertion fails).

**J6 — Divisions.** *Depends on:* J4. *Files:* `divisions_compute.py`,
`renderer.py`, `controls.py`.

*Control* (band, view `divisions`): `Shortest cycle counted` (a steps box, key
`min_cycle_steps`).

*Compute*, each on one well's `WellData`, tracks with `any_included` false
left out first:

- `cycles(well, min_cycle_steps) -> Cycles(lengths, n_born, n_complete,
  n_short)`. A *born* track has `start == "born"`. A *complete* cycle is a
  born track whose `fate` is `divided` (the tracks that have a
  `cycle_frames`). Its length is its `cycle_frames` times the frame interval
  (`hours_per_frame`), or `cycle_frames` itself (steps) when there is no
  interval; it is never recomputed from the hours of its first and last
  timepoints. `n_complete` counts
  complete cycles **before** the shortest-cycle filter; `n_short` those with
  `steps < min_cycle_steps`, where `steps` is the cycle's `cycle_frames` (not the table's `steps` column, which is
  one less); `lengths` holds the rest.
- `well_cycle_median(cycles) -> float | None`: the median of `lengths`, and
  `None`, never 0, when `lengths` is empty.
- `fraction_divided(well) -> (divided, starting) `: `starting` counts tracks
  whose `start` is `first_frame`, `divided` those of them whose `fate` is
  `divided`. The fraction is `None` when `starting` is 0.
- `divisions_over_time(well) -> (x, y) | None`: a division happens at the
  dividing track's last timepoint. `y` at each of the well's timepoints is the
  number of divisions at or before it, divided by `starting`; `x` is the
  well's hours (or indices). `None` when `starting` is 0.
- `group_value(values) -> (mean, sd_or_None, n)`: over the wells whose value
  is not `None`; `sd` is the sample standard deviation, and `None` when `n` is
  1. This one function is what every bar on the page calls (row J9).
  `group_curve(curves)` is the mean at each `x` common to all the group's
  curves.

*Draw.* Three panels, as `DESIGN.md` §3.3. A well with no cycle after the
filter is drawn as the text `no complete cycle` at its place in the column,
not as a point; a well with no starting cell is left out of the other two
panels and named in the caption. Under each group, `<n − short> complete of
<m> born` and `<divided> of <starting> starting cells`; a group with one
usable well has no whisker.

*Caption:* `Cell-cycle length counts only cycles seen from one division to the
next: <n_complete> of <n_born> cells born.` followed, when `n_complete <
n_born / 2`, by ` Most cycles were cut off by the end of the movie, so this
estimate is biased short.`; when `n_short` is not 0, `<n_short> cycles shorter
than <X> left out (most often one division linked as two).` (`1 cycle shorter
than`); `Bar: the mean of the wells' values, ± SD across wells. Large points:
wells (cycle length: each well's median). Small points: single cycles.`; `one
well: no spread` appended for a group of one; `<WELL>: no cell at the first
timepoint.` for each such well. *Status line:* `<n> wells in <g> groups · <d>
divisions · The well is the unit: each group's value is taken across its
wells`.

*Tests* (`tests/test_tracking_divisions.py`): on `A01` field `001`:
`cycles(well, 0)` gives `lengths == [2.0]` (the cycle is 4 frames, `cycle_frames` times 0.5 h; an earlier
version of this line said 1.5, which is last index minus first and contradicts the rule above), `n_born == 4`, `n_complete == 1`,
`n_short == 0`; with the default 8 steps, `lengths == []`, `n_short == 1`,
`well_cycle_median` is `None`, and the drawn figure holds a text artist `no
complete cycle` and no point at 0 in that panel; `fraction_divided` is `(1,
4)`; `divisions_over_time` is 0 before 1.5 h, 0.25 from 1.5 h and 0.5 from 3.5
h. Caption with the default filter: `Cell-cycle length counts only cycles seen
from one division to the next: 1 of 4 cells born. Most cycles were cut off by
the end of the movie, so this estimate is biased short.` and `1 cycle shorter
than 4.0 h left out (most often one division linked as two).`; on a hand-made
table with three complete of four born the bias sentence is absent.
`group_value([2.0, 4.0])` is `(3.0, 1.4142…, 2)` and `group_value([2.0,
None])` is `(2.0, None, 1)`. *Break it:* count a track present at the first
frame that divides as a complete cycle (`n_complete` becomes 2); return 0 for
an empty median (the `no complete cycle` assertion fails); apply the filter
before counting `n_complete` (the caption reads `0 of 4`).

**J7 — Motility.** *Depends on:* J4, H2, H4. *Files:* `motility_compute.py`,
`renderer.py`, `controls.py`.

*Controls* (band, view `motility`): `Shortest track` (the same `min_steps` as
Traces); `Shortest track for displacement` (key `msd_min_steps`); `Longest lag (h)` (a steps box, key `max_lag_steps`, `minimum=1`; its
`maximum` is the fixed 9999 of every steps box, because `ControlSpec.maximum`
is a plain number and cannot follow the data). The limit of half the movie is
applied where the curve is computed: `well_msd` uses `min(max_lag_steps,
(len(well.timepoints) − 1) // 2)`, at least 1, and when that is smaller than
what the box holds for any drawn well the caption gains `Displacement is drawn
to a lag of <X>, half the movie, not the <Y> asked for.` with both written as
the box writes them.

*Compute*, per well, tracks with `any_included` false left out first:

- `track_speeds(well, min_steps) -> Series` by `track_id`: over the track's
  cells whose `step_px` is present, whose predecessor is **in the same
  track** and at the previous timepoint index, and which are included
  together with that predecessor, the mean `step_px`. A track's first cell
  is therefore never counted: for a daughter its step is the jump from its
  mother, which is no part of the daughter's path (the rule of H2 and
  §5.3). A daughter that does not move after birth has speed 0.00, not the
  jump averaged over its steps; tracks spanning fewer than `min_steps` frames (`steps + 1 < min_steps`) are left out and counted, a one-frame track too unless the box is 0; a
  kept track with no such step has no speed. Converted for display by row H4
  (`px/frame`, `px/h`, `µm/h`).
- `track_straightness(well, min_steps) -> Series`: the table's `straightness`
  for kept tracks with `all_included`, empty otherwise.
- `well_msd(well, msd_min_steps, max_lag_steps) -> DataFrame`:
  `pipeline.track_tables.mean_squared_displacement(cells, max_lag_steps)` on
  the included cells of tracks spanning at least `msd_min_steps` frames (`steps + 1 >= msd_min_steps`); its `n_tracks`
  column is kept in the data and is **not** drawn (`DESIGN.md` §11.9). The
  group curve is the mean of its wells' `msd` at each lag where every well has
  one.
- `paths(wells, groups, max_paths=60, focus=None)`: per group, at most 60 kept
  tracks, sampled as Traces samples lines (the same seed rule over the group's
  keys), the focused path added; each path is `(corrected_col_px − its first,
  corrected_row_px − its first)`, converted for display, broken at a step the
  rules above do not allow.
- Group values of speed and straightness are `group_value` (row J6) over the
  wells' **medians**.

*Draw.* As `DESIGN.md` §3.4: y of the paths panels runs down; each paths
panel's corner says `<drawn> of <kept> paths`; each path has `gid`
`"path:<WELL>:<track_id>"`, each small point `gid`
`"point:<WELL>:<track_id>"`.

*Caption:* `Speed and straightness: <kept> of <all> tracks; <left> shorter
than <X> left out.`, then ` Displacement: <k2> tracks; <left2> shorter than
<X2> left out.`; `Paths: 60 per group, each drawn from its own start at the
cross: a random sample that stays the same on a redraw. y runs down, as in the
image. Positions are drift-corrected.` (`All paths drawn, each from its own
start at the cross. y runs down, as in the image.` when none was sampled out);
`Bar: the mean of the wells' medians, ± SD across wells (n = <w>). Large
points: wells. Small points: single tracks; n is the number of tracks.` When
any drawn well's `drift_corrected` is false the caption's and the status
line's clause is `Positions are not drift-corrected` / `positions are not
drift-corrected` instead. *Status line:* `<n> wells in <g> groups · positions
are drift-corrected · Click a path to follow that cell`.

*Tests* (`tests/test_tracking_motility.py`): on `A01` field `001` with the
default 4 steps: speeds in `px/frame` are `{1: 2.0, 3: 7.0, 4: 0.0, 7: 0.0}`,
the well's median 1.0, shown as `2.0` under the label `Speed (px/h)`;
straightness of tracks 1 and 3 is 1.0 and of 4 and 7 empty; with
`msd_min_steps=10` only track 1 is used and `msd` at lags 1, 2 and 3 is 4, 16
and 36 px²; track 1's path ends at `(22, 0)`; marking track 1's cell at index
5 as not included gives it a speed over nine steps (still 2.0), no
straightness, and a path broken into two pieces. Caption exactly `Speed and
straightness: 4 of 9 tracks; 5 shorter than 2.0 h left out. Displacement: 1
track; 8 shorter than 5.0 h left out.` With a record whose `provenance["drift_correction"]` is false the status label contains `positions are not drift-corrected`. *Break
it:* keep the tracks shorter than `min_steps` (the speeds dictionary gains
tracks 2, 6, 8 and 9 and the caption reads `8 of 9`); do not move a path to
its own start (track 1's path ends at `(30, 8)`); read `straightness` from the
table without asking `all_included` (the excluded-cell case finds 1.0).

**J8 — Table.** *Depends on:* J4, H4. *Files:* `table_compute.py`,
`tab_view.py`, `controls.py`.

*Controls* (band, view `table`): `Start` (combo: `Any start`, `First frame`,
`Born`, `After gap`, `Appeared`); `Fate` (combo: `Any fate`, `Divided`,
`Present at end`, `Before gap`, `Left the field`, `Lost`); `Search` (a search
field with the placeholder `Well, track or lineage…`).

*Compute.* `table_rows(wells, units, *, start="", fate="", search="") ->
TrackTable(header, rows, keys, n_all, n_one_frame)`. One row per track of the
usable wells (tracks with no included cell left out), ordered by well, then
field, then `track_id`. Columns, in order: `Well`, `Field`, `Track`, `Parent`, `Lineage`, `Gen.`,
first, last, `Frames` (`n_cells`), `Start`, `Fate`, cycle, speed, net, path,
`Straightness`, and `Corrected` (`yes` when any cell of the track has
`track_edited`, else empty; the column is present only when the collected
links carry `track_edited`). The headers that carry a unit come from row H4,
so the page and the table cannot disagree: with `display, labels =
units_compute.to_display(table, units)`, the cycle, speed, net and path
headers are `labels["cycle"]`, `labels["speed"]`, `labels["net"]` and
`labels["path"]` (`Cell cycle (h)`, `Speed (µm/h)`, `Net displacement (µm)`,
`Path (µm)` and their `frames` and `px` forms), and first and last are `First (<u>)` and `Last (<u>)` with `<u> =
units_compute.header_unit(units, "time")` (`h` or `frame`). Net and path are `display["net"]` and `display["path"]`, for
tracks with `all_included`. Speed and cycle are the page's own numbers under
H4's labels, as H4 allows: speed is row J7's value in px per frame times
`units.um_per_px or 1` divided by `units.hours_per_frame or 1`, and cycle is
the `cycle` column of H4's `to_display` (`cycle_frames` times `hours_per_frame`,
the same duration as row J6's). `Start` and
`Fate` are words: `first frame`, `born`, `after gap`, `appeared`; `divided`,
`present at end`, `before gap`, `left the field`, `lost`. Times and lengths
have one decimal, speed and straightness two. A value that was not computed is
the empty string, never `0`. `Cycle` is the duration of row J6, for complete
cycles only; `Speed` is row J7's `track_speeds` with `min_steps=0`. `search`
keeps a row when the text, case-folded, is contained in its well, its track id
or its lineage id written as text. `keys` is the `(well, track_id)` of each
row.

*View.* A `QTableWidget` built as Review CSV builds its table
(`review/features/review_csv/tab_view.py`: `SelectRows`, `NoEditTriggers`,
alternating rows), with sorting enabled and numeric cells sorting as numbers
(set the number as the item's `Qt.EditRole` data and the formatted text as its
display). The app has no `QTableView` in `review/` or `widgets/`, so none is
introduced. Clicking a row focuses its track (row J10); when the focus changes
elsewhere the row is selected and scrolled to. On a phone the table is the
same widget and scrolls sideways inside itself; that is the one surface of the
page that may, and row J12's test says so.

*Share ▸ Save track table…* (`data_cb`, on every view) writes `header` and
`rows` as the Table view would show them with its current filters, through
`review.core.csv_export.write_csv_rows(ctx, "tracks", header, rows)`, the
helper the other pages' CSV exports use. *Status line:* `<n_all> tracks in <w>
wells · <n_one_frame> are one frame long · Click a row to follow that cell`
(`1 is one frame long`); with a filter on, `<shown> of <n_all> tracks shown`
in place of the first clause.

*Tests* (`tests/test_tracking_table.py`): on `A01` field `001`: nine rows; the
row of track 6 is `["A01", "001", "6", "2", "2", "1", "2.0", "3.5", "4", "born", "divided",
"1.5", "0.00", "0.0", "0.0", ""]` under the header `["Well", "Field", "Track",
"Parent", "Lineage", "Gen.", "First (h)", "Last (h)", "Frames", "Start",
"Fate", "Cell cycle (h)", "Speed (px/h)", "Net displacement (px)", "Path
(px)", "Straightness"]`; the row of track 5 has empty `Parent`, `Cycle`,
`Speed` and `Straightness` cells, not `0`; `start="born"` keeps tracks 6, 7, 8
and 9; `search="a01"` keeps all nine and `search="7"` keeps track 7. Through
the page: trigger the menu's data action with
`review.core.csv_export.ask_save_csv` monkeypatched to return a path in
`tmp_path`, read the file back, and assert its header and the row of track 6
equal the above; with `Start` set to `Born` the file has four rows. The status
label reads `9 tracks in 1 well · 1 is one frame long · Click a row to follow
that cell`. *Break it:* export the unconverted table (the header reads
`mean_step_px`); write `0` for a missing value (the track 5 assertion fails).

**J9 — the well is the unit.** *Depends on:* J4, J6, J7. *Files:* none of its
own: the rule is `divisions_compute.group_value` and `traces_compute`'s group
mean, and no view computes a group value any other way. *Tests*
(`tests/test_tracking_well_is_the_unit.py`): (1) Traces, through
`collect_wells` and `collect_traces` on the default J13 dataset with
`fovs=("001",)`, `gap_fov=None`, `min_steps=0` and one group holding `A02` and
`B01`: the group mean at `x = 0` is 254.5 (the mean of 304.5 and 204.5), and
the test states in its failure message that the pooled value would be 295.41
and that a grouping which ignored membership, taking all three wells, would
give 204.5. (2) Divisions, on two hand-made
`WellData`: well X with 2 starting cells of which 1 divided, well Y with 20 of
which 2 divided; the group's fraction is 0.3, not 3/22. (3) Motility,
hand-made: well X one track at 2 px a step, well Y ten tracks at 6; the
group's speed is 4.0, not 6.0. (4) An AST check of
`review/features/tracking/renderer.py` through
`tests/_repo_scan.parse_source`: it calls no `mean`, `median`, `nanmean` or
`nanmedian`, so every summary it draws was made by a compute module, where the
three cases above hold it. *Break it:* pool in any one of the three; that case
fails with the pooled number.

**J10 — focus, picking and Saved Plots.** *Depends on:* J4 to J8. The focus
state, `set_focus`, `clear_focus`, picking and Saved Plots land here;
`set_focus`'s call to `show_viewer` and every assertion below that names the
viewer (`_tr_viewer`, the viewer closing) land with row K1. *Files:*
`controller.py`, `pick_compute.py`, `view_state_io.py`, `tab_view.py`.

*Focus without a bus signal* (decision 19). `controller.set_focus(ctx, well,
track_id, *, timepoint=None) -> None` sets `state.focus = (well, track_id)`
and `state.frame` (the given timepoint, else the track's first), calls
`tr_redraw(ctx)`, selects the Table's row, and shows the viewer (row K1's
`show_viewer(ctx)`) on that track and timepoint; the inspector is revealed
only when the focused track changed, so a redraw never re-opens an inspector
the user closed (the rule of
`review/features/nanowell/tab_view.py::_detail_tab`).
`controller.clear_focus(ctx)` sets both to `None`, redraws and closes the
viewer. Nothing is emitted on `ctx.bus`, and the app-wide focused cell
(`review.core.cell_focus`) is neither read nor written by the page: a focused
track is not a focused cell. Changing view keeps the focus.
`tr_on_selection_changed` clears the focus when the focused well is no longer
among the page's wells (*Groups and wells*). `tr_on_dataset_loaded` clears it.

*Picking.* The page listens to matplotlib's `button_press_event` on the card's
canvas (not to pick events, which cannot prefer one artist).
`pick_compute.nearest_track(candidates, x, y, *, focus=None, radius=6.0) ->
(key, timepoint) | None`, where the press handler builds `candidates` at the
click as `[(hit.key, hit.ax.transData.transform(hit.xy_data), hit.timepoints)
for hit in state.hits]` (so the pixels are those of the canvas as it is drawn
now) and `x`, `y` are the event's: for each candidate the distance in pixels from the click to
its nearest vertex; candidates are hits within `radius`; when the focused
track is a candidate it wins, else the nearest, ties by key; the returned
timepoint is that vertex's. A left click that returns a hit calls
`set_focus(ctx, *key, timepoint=timepoint)`; a click that returns `None` does
nothing. Every draw function returns hits for what it drew: Traces lines,
Lineage branches (the vertices are the branch's cells), Motility paths (vertex
timepoints likewise), and the small points of Divisions and Motility (one
vertex, with the track's first timepoint). A Table row gives the track's first
timepoint. The focus is cleared by the viewer's *Clear focus* button (row K1),
never by a click on empty figure area and never by the inspector's own Close,
which hides the tab and leaves the focus as it is, as it leaves a selected
nanowell.

*How each view shows the focus.* Drawn last, in `theme.Colors.focused_cell`
over a dark casing, labelled `<WELL> · #<track_id>` (row J11 gives the
publication-theme form); in Lineage as rails above and below the branch and a
bold id.

*Saved Plots.* `view_state_io.snapshot_tracking(ctx) -> dict` returns
`{"tracking": state.to_config()}`; it reads only the state slice, so it works
when the page was never built. `apply_tracking(ctx, payload) -> None` replaces
the stored fields from `payload["tracking"]` with `from_config`, and then, if
the page is built, refreshes the controls (`_tr_refresh_controls`), selects
the view's tab and calls `tr_recompute`; if it is not built the state waits
for the page's first build. When the collection lands and the restored focus
names a track that is not in its well's table, the focus is cleared and
`ctx.notify.set_status("The saved track <WELL> · #<id> is not in this
dataset's tracks.")` is called.

*Tests* (`tests/test_tracking_focus.py`): pure: `nearest_track` returns the
hit at 5 px and `None` at 7 px; with two hits at 2 px and 4 px it returns the
nearer, and the farther when that one is the focus. Page, on `A01` field `001`
with `min_steps=0`: call `canvas.draw()` so the layout is final, take the display coordinates of
track 6's second vertex with `ax.transData.transform((2.5, 153))` on the axes
of the hit whose key is `("A01", 6)`, build
`matplotlib.backend_bases.MouseEvent("button_press_event", canvas, x, y,
button=1)` and send it with `canvas.callbacks.process("button_press_event",
event)`; assert `state.focus == ("A01", 6)`, `state.frame == "02h30m"`, that
the widget registered as `_tr_viewer` reports `focused_track() == ("A01", 6)`,
and, after switching the tab bar to Lineage, that the drawn subject is root 2
and the artist with `gid` `"focus:A01:6"` exists; a second event sent at a
corner of the axes far from any line leaves the focus unchanged; clicking the
Table's row for track 7 gives `state.focus == ("A01", 7)`. Selection: with the focus on `A01`, set `ctx.state.selection.selected_wells =
{"B01"}` and call `tr_on_selection_changed(ctx)`; the focus is `None` and the viewer is closed. Saved Plot: set every
stored field to a non-default value, `snapshot_tracking`, reset the slice to a
fresh `TrackingState`, `apply_tracking`, and assert `to_config()` equals the
snapshot's; apply a payload whose focus is `("A01", 99)` and assert the focus
is `None` after the collection and the status sentence was sent. The bus:
`ctx.bus` has exactly the five signals it had (`channel_changed`,
`selection_changed`, `dataset_loaded`, `plot_options_changed`,
`focused_cell_changed`), and a spy on `focused_cell_changed` sees nothing
during the click. *Break it:* leave `focus` out of `to_config` (the round trip
fails); drop the focused-candidate preference (the pure test fails); clear the
focus on a miss (the corner click fails).

**J11 — style and theme.** *Depends on:* J4 to J7. *Files:* `renderer.py`,
`_style_facets.py`, `controller.py`. (J1 wrote `_style_facets.py` early with `colour_limits` in `lacks` and `_tr_fig`'s
section list in `tests/test_properties_follow_the_plot.py`; J5 moves `colour_limits` to `has`, as it states, and the
paragraph below describes the finished declaration.) Every draw function ends with
`review.core.plot_style.apply_export_style_to_current(ctx, fig, canvas)`.
`_style_facets.py::style_facets()` returns `{"_tr_fig": FigureFacets(has=…,
lacks=…, views=…, default_view="traces")}` (`review/domain/style_facets.py`),
answering for every one of the 23 facets of `FACETS`, as
`tests/test_every_properties_figure_declares_its_facets.py` requires. `has =
UNIVERSAL | {"axis_limits", "legend", "line_marks", "point_marks",
"colour_limits", "log_axes"}` (`UNIVERSAL` is `profile`, `typography`, `grid`,
`layout_engine`). `lacks`, each with this reason: `scatter_density` (`Density
colouring and gates belong to the per-cell scatter alone.`); `cell_values`
(`The cell number format is the heat map's; this figure prints no cell
values.`); `colour_mode` (`The Colours modes are the Line, Bar and Response
renderers'; a track takes its group's colour.`); `bar_geometry` (`Bar width
and group spacing are read by the bar renderer alone.`); `beeswarm` (`The
points of a column are placed by the page's own jitter; nothing here reads the
point spacing.`); `group_labels` (`The group label size is the bar plot's;
nothing here reads it.`); `error_bars` and `error_kinds` (`The spread is
always the SD across wells, which is the page's rule and not a choice.`);
`bar_show_mode` (`Read by the bar renderer alone.`); `threshold_line` (`This
figure draws no threshold line.`); `value_labels` (`This figure draws no value
labels.`); `time_axis` (`Times come from the acquisition record or the
timepoint labels; the time rescale is not applied here.`); `draw_order`
(`Groups are drawn in the order Sample Definitions gives; there is no per-well
order to change.`). Those thirteen are every facet that writes `PlotState`
plus four others; that guard also holds each `PlotState` facet to the packages
that name its field, so the package must not contain any name in the guard's
`_READ_BY` table (`use_sem`, `swarm_spacing`, `time_scale`, `rescale_for`,
`bar_width`, `show_threshold_line`, `show_value_labels` and the rest), not
even as a string. `views` withholds `colour_limits` from `traces`,
`divisions`, `motility` and `table` (`Only the Lineage view draws a colour
bar.`), `log_axes` from `lineage` and `table` (`This view's axes are time and
branch position.`), and `legend`, `line_marks`, `point_marks`, `axis_limits`,
`log_axes` and `colour_limits` from `table` (`The Table view draws no
figure.`); each draw function stamps its view on the figure the way the
Nanowells renderer stamps its own, so the panel knows which view it is looking
at. Colours come from `ui.theme` only: groups from `sel_color`;
the focus `theme.Colors.focused_cell`; the warning caption line
`theme.Colors.warn`; no colour literal in the package. On the plot card's
white publication plot theme (read from the card as the Nanowells page's
`plotThemeChanged` handler reads it) three things change, per `DESIGN.md` §9:
the focused track is drawn in the foreground colour, with the focus yellow as
the fill of its start and end marks inside a dark casing; the warning caption
line is drawn in the foreground colour and begins `Warning: `; group names at
line ends and under columns take the foreground colour. *Tests*
(`tests/test_tracking_style.py`): on the built page with a focus set, the
artist `focus:A01:6` has the colour `theme.Colors.focused_cell` on the screen
theme and the figure's foreground colour after the card is switched to the
publication theme, where the partial-state caption's first line starts
`Warning: 1 of 3`; a spy on `apply_export_style_to_current` is called once per
`tr_redraw` for each of the four figure views; the Properties option under test is **Grid ▸ show** (`grid_show`, default on):
after `review.core.plot_style.figure_prefs(ctx, fig)["grid_show"] = False` and
`tr_redraw(ctx)`, no gridline of the first Traces panel is visible (`not
any(line.get_visible() for line in ax.get_xgridlines())`), and with it set
back to `True` they are; `style_facets()["_tr_fig"].problems() == []`. *Break it:*
remove the call from `draw_lineage` (the spy count fails for that view); use
the yellow on both themes (the publication assertion fails).

**J12 — phone and the every-page test.** *Depends on:* J1 to J11, K1. *Files:*
`tests/_page_datasets.py`, `tests/_page_tour.py`,
`tests/test_every_page_renders.py`, `tests/_lanes.py`, a new
`tests/test_tracking_fits_a_phone.py`.

*Carried from J4.* On a phone the panels stack, one under another (DESIGN.md section 3.1 "On a phone the panels stack"), and the caption is wrapped by the figure's own width. The J12 test measures a Traces figure with two groups on a 432 px screen: every panel inside the figure, every caption text inside it, with Panels set to both One per group and Together.

*Phone form.* The page writes no phone code and makes no
`form_registry.declare` call of its own: the `ControlBand` declares itself
`controls`, the `PlotCard` builds its canvas with
`widgets.canvas.make_canvas`, and the shell does the rest. The status label
stays in the page and wraps. The band's controls move to the Controls sheet
and read downward. The track viewer is in the inspector's Detail tab on every
screen (decision 17), which on a phone is the Detail tab of the same sheet; it
is never a panel below the figure. In phone layout the viewer orders its parts
as `DESIGN.md` §7 gives, the filmstrip as one sideways-scrolling row of 56 px
thumbnails; that reordering lives in `_viewer_phone.py` beside the view
(CLAUDE.md §3), whose docstring says the interaction differs because a contact
sheet would push the scrubber off the sheet. No control on the page has a
fixed width; a field's width at the desk is a `setMaximumWidth`.

*Every-page test.* `DATASETS` becomes `("mini", "nanowell", "images",
"tracked")`; `build("tracked", root)` calls `build_tracked_dataset(root,
wells=("A01", "A02"), copies={}, with_images=True)` and returns its `out_dir`
and wells. `prepare(win, qapp, "tracked", page, wells)` for a page whose name
starts `Tracking/` sets the focus to `("A01", 6)` through
`controller.set_focus`, so the viewer is on screen.
`tests/_page_tour.py::_inspector_pages` finds a page's band by walking up from
a widget it names, and names only the Nanowells page's (`_nw_metric_cb`), so
adding a prefix alone would find no band and silently walk nothing.
`INSPECTOR_PAGES_OF` becomes a dictionary from page prefix to the registry key
of a control in that page's band, `{"Nanowells/": "_nw_metric_cb",
"Tracking/": "_tr_channel_cb"}`; `_inspector_pages` takes the key for the
prefix that `name` starts with, and its `startswith` test becomes one over the
dictionary's keys. The gate in `tour` (the function in `tests/_page_tour.py`
that yields each stop) that walks inspector pages only when
`kind == "nanowell"` becomes `kind in ("nanowell", "tracked")`. The every-page
run must then yield a page named `Tracking/Traces ▸ Display`; say in the PR
body that it did. In `EMPTY`, each of the keys `("mini", "desk")`, `("mini",
"phone")`, `("nanowell", "desk")`, `("nanowell", "phone")`, `("images",
"desk")` and `("images", "phone")` gains the five entries `"Tracking/Traces"`,
`"Tracking/Lineage"`, `"Tracking/Divisions"`, `"Tracking/Motility"` and
`"Tracking/Table"`, each with the reason `the dataset has no tracks, so the
page shows its empty state`. The keys `("tracked", "desk")` and `("tracked",
"phone")` are added holding what the `images` dataset's entries hold for the
pages that have nothing to draw on a plate without nanowells; that list is
settled by running the test and reading what it reports, not by copying, and
each entry carries its reason. *Run:* `scripts/test.sh
tests/test_every_page_renders.py -m ""` locally (about nineteen minutes before
this row, longer with a fourth dataset; it never runs in CI), and say in the
PR body which commit it ran on.

*What appears only after a press* (CLAUDE.md §7.10 #1).
`tests/test_tracking_fits_a_phone.py` builds the page through
`build_page(qtbot, "Tracking", tracked.out_dir, size=(432, 900))` and again at
`(900, 432)`, in phone layout as `tests/test_nanowell_subset_fits_a_phone.py`
enters it, and measures, with `tests/_layout_checks.py`'s helpers: the
Controls sheet's form for each of the five views (no widget wider than the
sheet, no sideways scroll bar); the viewer in the Detail tab with a track
focused (no part wider than the tab; the step and play buttons and the
thumbnails at least 44 px); the notice of row J3 with five wells named; row
L7's corrections strip when that row has landed. It joins
`tests/_lanes.py::UI_LANE_FILES` as `"test_tracking_fits_a_phone.py": "The
Tracking page's Controls sheet, track viewer and notices at a phone's size,
upright and sideways, in a minimal shell"`. *Break it:* give the `Search`
field `setFixedWidth(300)`; the Table view's Controls-sheet case fails with
the field's width.

**J14 — removable.** *Depends on:* J1, J2, C3, E3, J13. *Files:*
`tests/test_feature_removal.py` (add `("tracking", "Tracking")` to
`test_app_tolerates_feature_deletion`'s parameters),
`tests/test_feature_profile.py` (`"Tracking"` joins the thin build's dropped
list), `review/features/registry.py::_register_cache_projectors` (the
conditional registration of §5.11 point 2), and
`tests/test_track_feature_removable.py` — named `test_track_`, not
`test_tracking_`, so that a build without the feature still runs it. That file
reads the `Tracking` entry's `paths` from `profiles/full.toml` (never a second
list) and holds four things:

1. *Nothing that stays imports what goes.* Using `tests/_repo_scan`, every
   module outside those paths is parsed and none imports a module inside them,
   at any nesting, except `review/features/registry.py` (lazily, by string)
   and `analyze/tracking_hook.py` (inside its `try`). The failure names the
   importer and the line.
2. *Deleted from disk.* With a `sys.meta_path` blocker raising
   `ModuleNotFoundError` for **every** module under those paths (the existing
   blocker covers only `review.features.<pkg>`, which would leave the join and
   the form section importable) and the descriptor pruned, build a real
   `ReviewApp`, load J13's tracked dataset
   (`app._load_path(tracked.out_dir)`), run `test_feature_removal._exercise`,
   and assert: no `Tracking` feature; the loaded frame has none of the track
   columns (`track_id`, `root_track_id`, `track_edited` and the rest of §5.3's
   list); `ctx.features.service("tracking.show_track")` and
   `ctx.features.service("tracking.track_of")` are `None` and Scatter's viewer
   has no *Show track* button; the dataset's `out/tracks/` files are
   byte-identical afterwards. This is a full-app test (`loaded_app`-style), so
   it is `slow` and runs with `scripts/test.sh
   tests/test_track_feature_removable.py -m ""`.
3. *Profiled out.* The same assertions under a `Profile` whose features omit
   `Tracking`, with nothing blocked, so the gate is the profile and not the
   missing files.
4. *Present.* With the full profile the same dataset does carry the track
   columns and both services, and calling the `tracking.show_track` service
   for nucleus 3 of `A01` field `001` at `02h30m` (with `A01` selected) leaves
   `app._notebook.currentName() == "Tracking"`, which is the one place the
   real notebook is switched by a test (row K3), so the assertions above are not passing on an
   empty fixture (CLAUDE.md §7.8 rule 2).

*Break it:* (a) register the track projector unconditionally; case 2 fails on
the import blocker. (b) import `review.data.track_store` from
`datasets/validate/validate_compute.py`; case 1 names it. (c) build the *Show
track* button without asking for the service; case 2 fails.

### 9.8 The track viewer (K)

The viewer is one widget, `viewer_view.py::TrackViewer(QWidget)`, shown in the
inspector's Detail tab on every screen (decision 17). Its appearance is
`DESIGN.md` §4; what it loads, computes and exposes is below. It has no
editing tools, and it is built so that an editor can be added without changing
it (§5.12 point 5, decision 21): it knows the cell under the scrubber, and it
holds an empty row for an editor's buttons.

**The interface other rows rely on.**

- `TrackViewer(parent, ctx)`; `set_track(well, track_id, timepoint=None, *,
  reload=False) -> None`; `clear() -> None`. `set_track` for a track that is
  not the one on show adds one to the request number, rebuilds the frames and
  loads them. For the track already on show with `reload=False` it only moves
  the position to `timepoint` (when given) and leaves the request number and
  the loaded frames alone. With `reload=True` it adds one to the request
  number, drops that track's entries from the frame cache, rebuilds the frames
  from the collected data and loads them again, whichever track is on show; it
  is what the refresh after an edit uses.
- `focused_track() -> tuple[str, int] | None`: the `(well, track_id)` on show.
- `current_cell() -> tuple[str, str, int] | None`: the cell address of §9.1,
  `(fov, timepoint, nucleus_id)`, of the cell under the scrubber; `None` when
  no track is on show and `None` when the position is a gap placeholder, which
  has no cell.
- `current_timepoint() -> str | None`: the token under the scrubber, a gap
  included.
- `set_position(index) -> None` and the signal `positionChanged(str)` (the
  timepoint token), emitted when the position changes by any means.
- The *edit row*: a `QWidget` with a `widgets.flow_layout` layout and no
  children, hidden, directly beneath the filmstrip and above the relatives,
  with the object name `TrackViewerEditRow`, registered as
  `_tr_viewer_edit_row`. Nothing in this pull request puts a button in it or
  shows it.
- `controller.show_viewer(ctx)` creates the viewer on first use, registers it
  as `_tr_viewer` (and its edit row), calls `set_track` from `state.focus` and
  `state.frame`, and shows it with
  `review.core.inspector_service.show_detail(ctx, viewer, "Track", anchor=<the
  card>, fill=True, reveal=<the focused track changed>)`.
  `controller.clear_focus` empties the tab with
  `inspector_service.clear_detail(ctx)` only when
  `inspector_service.inspector(ctx).tabWidget("detail") is viewer`, so another
  page's Detail tab is never cleared.

**K1 — the viewer.** *Depends on:* J1, J4 (the collected `WellData`), J13 with
images. *Files:* `film_compute.py` (Qt-free), `_film_load.py`,
`viewer_view.py`, `_viewer_phone.py`, `widgets/icons.py`.

Track ids are not stable across an edit: they are numbered well-wide in field order (decision 5), so a cut in field 001 shifts every id in field 002 by one. Anything that holds a track across a refresh (the viewer's `focused_track()`, a selection, a pending operation) holds a cell address `(fov, timepoint, nucleus_id)` and finds its track again after the refresh; it never holds a track id.

*Refreshing a well after an edit.* K1 builds `controller.tr_refresh_well(ctx,
well) -> None`, which §9.7 describes and L10 calls; nothing else refreshes
the page after an edit. Because track ids shift across an edit (the
paragraph above), it holds the focus by a cell address, never by the id:
when `state.focus` is on `well`, it first takes an anchor cell
`(fov, timepoint, nucleus_id)` — the viewer's `current_cell()` when that
cell belongs to the focused track, otherwise the focused track's first cell
in `state.data` — then removes `well` from `state.data` and calls
`tr_recompute(ctx)`. When that collection lands it looks up the track that
holds the anchor cell in the well's new rows: when there is one, it sets
`state.focus = (well, <that track_id>)` and calls the viewer's
`set_track(well, <that track_id>, timepoint=<anchor timepoint>,
reload=True)`; when there is none (the cell was deleted, or its track was
deleted), it clears the focus, which closes the viewer. A focus on another
well is left as it is, and the well is still re-collected. Tests in
`tests/test_tracking_viewer.py`:
`test_refreshing_a_well_keeps_the_focus_on_the_track_that_holds_the_anchor_cell`
(the edited table renumbers the focused track from 7 to 6; after the refresh
`state.focus == ("A01", 6)` and a spy on `set_track` saw exactly one call,
`("A01", 6, timepoint=<anchor timepoint>, reload=True)`);
`test_refreshing_a_well_clears_the_focus_when_the_anchor_cell_is_gone`
(`state.focus is None`, the viewer is closed, `set_track` not called);
`test_refreshing_another_well_leaves_the_focus_alone`. Mutation to watch
fail: re-find the track by its old id instead of by the anchor cell.

*Frames of a track.* `film_compute.track_frames(cells, track_id,
well_timepoints) -> list[Frame | None]`: one entry for every timepoint of the
well from the track's first to its last, inclusive, in order; `Frame(fov,
timepoint, index, nucleus_id, centre_rc, area_px)` where the track has a cell,
`None` where it has none (a gap, which arises only when a correction linked
across a missing timepoint). `centre_rc` is the cell's `(shape_centroid_row,
shape_centroid_col)`, which are image coordinates; the drift-corrected columns
are **not** used to place a crop, because they are shifted off the image. The
viewer needs the timepoint of a `None` entry, so `track_frames` is used
together with `well_timepoints[first_index + i]`.

*One window for the track.* `film_compute.window_side(max_area_px,
pad=review.data.cell_crop.CELL_PAD_PX) -> int` is `2 * ceil(sqrt(4 *
max_area_px / pi)) + 2 * pad + 1`: twice the equivalent diameter of the
track's largest cell, plus the app's usual padding on each side, made odd so
there is a centre pixel. It is computed from the `area_px` of the track's
rows, which are already in memory, so the size is known before any image is
read; the per-cell table has no bounding-box columns. A cell longer than twice
its equivalent diameter is cut by the window, and the viewer's docstring says
so. `film_compute.centred_crop(image, centre_rc, side, fill=0) -> ndarray`
returns a `side × side` array whose pixel `[side // 2, side // 2]` is the
image pixel at `(round(row), round(col))`, with `fill` wherever the window
leaves the image: the cell is never shifted to fit.
`film_compute.valid_mask(shape, centre_rc, side) -> ndarray[bool]` marks the
pixels that came from the image.

*One display range for the track.* `film_compute.track_window(crops, valids,
lo=1.0, hi=99.9) -> (float, float) | None`: the `lo`th and `hi`th percentiles
of every valid pixel of every loaded frame of the channel on show, taken
together; `None` when nothing is loaded. This is the design's 1st to 99.9th
percentile of the track, not `review.data.cell_crop.display_window`'s per-crop
1st to 99th. While frames are still arriving, the frame on show is drawn with
the range of the frames loaded so far; when the last frame lands the range is
final and every thumbnail is redrawn with it once. The brightness sentence
reads `Brightness: one range for the whole track (<lo> to <hi>), so a brighter
frame is a brighter cell.` with the final integers, and `Brightness: reading
the track…` before that. `min` and `max` fields (`QLineEdit`) override the
range and `Auto` (`buttons.default("Auto")`) returns to it, as in Scatter's
viewer.

*Loading* is row K4. *Composing.* A frame is normalised with
`review.data.cell_crop.normalise(crop, window)` and the nucleus outlined with
`review.data.cell_crop.outline(mask_crop, nucleus_id)` in
`theme.Colors.cell_outline`, both on the centred crops;
`viewer_view._compose(frame, crop, mask_crop, window)` is the one function
that turns them into a pixmap, so a test can spy on it.

*Parts*, top to bottom at the desk (the phone order is `DESIGN.md` §7's, in
`_viewer_phone.py`): the heading `Track · <WELL> · field <fov> · #<track_id>`
with a *Clear focus* button at its right (`buttons.default("Clear focus")`,
tooltip `Stop following this track: its highlight and this viewer go`), which
calls `controller.clear_focus`; the facts line, `<start phrase> · <fate
phrase> · <n> frames (<duration>) · generation <g>`, with ` · corrected`
appended when any cell of the track has `track_edited`, the start phrase one
of `First frame`, `Born <t> from #<parent>`, `After a gap at <t>`, `Appeared
<t>` and the fate phrase one of `divided <t>`, `present at end`, `before a gap
at <t>`, `left the field <t>`, `lost after <t>` (`<t>` is hours with one
decimal and ` h`, or `frame <index + 1>` without hours); the `Channel` combo
(`review.features.scatter.cell_viewer_view.popup_channels`' list, reached by
copying that function's short body into the viewer, since one feature may not
import another; default the page's channel) and the `Source` combo (`Raw`,
`Corrected`); the frame, square, 300 px at the default dock width and never
under 240 px, with `<timepoint> · <t>` at its top left and a scale bar with
its length at the bottom right when row H4 has a pixel size; the scrubber row (step back, play or pause, step forward, a `QSlider` over the
frames, and the position `<t> · <k> of <n>`, shortened to `<k> / <n>` under
320 px of width); the filmstrip (one thumbnail per entry of `track_frames`, 38
px, wrapping, the current one bordered in the accent colour; clicking one
calls `set_position`); the edit row; the relatives (row K2); the actions (row
K3's *Open in Segmentation*, and *Pop out*; *Correct tracks…* is in the page's
band only, ruling 18, and is not built here); the
brightness sentence and fields.

*Stepping.* The slider, the step buttons, a thumbnail click, the keys and
`set_position` all end in one private `_go(index)`, which clamps, repaints the
frame and the border, and emits `positionChanged`. Keys, when the viewer has
focus: Left and Right step one frame; Home and End go to the ends; Space plays
and pauses; Page Up and Page Down step one filmstrip row. Play is a `QTimer`
at 250 ms that stops at the last frame. The play and pause glyphs do not exist
in `widgets/icons.py`; add `"play"` and `"pause"` to `_GLYPHS` the way that
file adds any glyph, and draw the button from them. *Pop out* moves the viewer
into a non-modal top-level window and back into the Detail tab when that
window closes; the window is `viewer_view.TrackViewerWindow(QDialog)`, built as the Nanowells
page's `_PopoutWindow` is (`review/features/nanowell/tab_view.py`;
`popout_view.py` there holds only that window's control rows): a non-modal
dialog owned by `ctx.window` (`setModal(False)`, the window flags with
`Qt.WindowMinMaxButtonsHint` added), shown with `show()`, never `exec()`. A
plain `QWidget` with the `Qt.Window` flag is not used: that class's docstring
records that such a window dropped behind the app on Windows.

*Tests.* `tests/test_tracking_film.py` (pure): `track_frames` of track 6 on
`A01` field `001` is four `Frame`s with timepoints `02h00m` to `03h30m`,
nucleus 3 and centre `(20, 12)`; on a track built with a link across index 6
the entry at that index is `None` and the list's length is the span;
`window_side(25)` is 49; `centred_crop` of a 64 × 64 ramp at `(20, 12)` with
side 49 has the image's `[20, 12]` at `[24, 24]`, its first 4 rows and first
12 columns equal to `fill`, and shape `(49, 49)`, and at `(0, 0)` the image's
`[0, 0]` is still at `[24, 24]`; `track_window` of two arrays holding 0 to 999
and 1000 to 1999, all valid, is `(19.99, 1997.001)`, and with the second
array's `valid` all false it is the first array's own percentiles.
`tests/test_tracking_viewer.py` (widget, on `with_images=True`,
`wells=("A01",)`, `fovs=("001",)`, `gap_fov=None`, with `in_dir` set as the
conventions say): build the page, `set_focus(ctx, "A01", 6)`, wait until the
viewer reports four loaded frames; a spy on `viewer_view._compose` saw, for
the frame on show, a crop of shape `(49, 49)` whose `[24, 24]` is 1400;
`set_position(2)` makes the next `_compose` call's crop have 1600 there; every
`_compose` call after the last frame landed received the same `window`; with
track 1 focused (it moves 2 px a step) the crop at position 5 has 1500 at
`[24, 24]`; `current_cell()` is `("001", "03h00m", 3)` at position 2 and
`focused_track()` is `("A01", 6)`; the widget registered as
`_tr_viewer_edit_row` is a child of the viewer, is hidden, has no child
widgets, and sits between the filmstrip and the relatives in the viewer's
layout; pressing the real step-forward button emits
`positionChanged("03h30m")`; pressing *Clear focus* leaves `state.focus`
`None`. On a track with a gap (row K2's fixture) `current_cell()` is `None` at
the gap's position and `current_timepoint()` is the gap's token. *Break it:*
compute the window per frame (the same-window assertion fails); centre every
crop on the track's first position (track 1's centre value at position 5 is
the background's 100); return the previous frame's address from
`current_cell()` on a gap (the `None` assertion fails).

**K2 — relatives and gaps.** *Depends on:* K1. The gap test below needs
applied edits and lands with row L2.
*Files:* `viewer_view.py`, `film_compute.py`.

*Relatives.* `film_compute.relatives(table, track_id) -> Relatives(parent,
daughters)`: `parent` is the track's `parent_track_id` or `None`; `daughters`
the tracks whose `parent_track_id` is it, ascending. The relatives row is
absent when both are empty. Otherwise it holds one card per relative, always
present (decision 17): a `QToolButton` with a thumbnail and the text `Parent
#<id>` (the parent's last frame) or `Daughter #<id>` (the daughter's first
frame). A card has the object name `TrackRelativeCard` and the dynamic
property `lit` set to true, which the theme draws as an accent border,
through a rule this row adds to `ui/theme.py` beside the other
property-driven button rules, written with the theme's own tokens and no
literal colour: `QToolButton#TrackRelativeCard {{ border: 1px solid
{c.border}; }}` and `QToolButton#TrackRelativeCard[lit="true"] {{ border:
2px solid {c.accent}; }}` (use the border token the neighbouring rules use
if it is named differently). After changing `lit` the card is re-polished
(`style().unpolish(card); style().polish(card)`), or the border does not
change. The card is lit when it is the next thing to look at: the parent's card at the
track's first frame, the daughters' cards at its last. Under the row, at the
first frame of a born track, `The track starts here, at the division of
#<parent>.`; at the last frame of a divided track, `The cell divides after
this frame. Open a daughter to follow it.` Clicking the parent's card calls
`controller.set_focus(ctx, well, parent, timepoint=<the parent's last
timepoint>)`; a daughter's, `set_focus(ctx, well, daughter, timepoint=<its
first timepoint>)`. The cards are ordinary buttons in tab order after the
filmstrip. After a deletion under decision 8a a track can have a parent and a
single sibling, or daughters that are no longer its daughters; the row shows
what the table says and nothing else.

*Gaps.* A `None` entry of `track_frames` is drawn as a placeholder panel with
a dashed border reading `No image at <timepoint> (<t>).` and `This field has
no frame at this timepoint. The track continues after it.`; its thumbnail is
hatched; a line under the filmstrip reads `Hatched: <timepoint> has no image
for this field.` (the tokens joined with `, ` when several). The placeholder
is never a black image and never the previous frame. At a gap *Open in
Segmentation* is disabled.

*Tests* (in `tests/test_tracking_viewer.py`): on `A01` field `001`, focus
track 6 at its first frame: the cards' texts are `Parent #2`, `Daughter #8`,
`Daughter #9`, only the parent's has `lit` true, and the sentence is `The
track starts here, at the division of #2.`; at the last frame only the
daughters' are lit; clicking the real `Daughter #8` button gives `state.focus
== ("A01", 8)` and `state.frame == "04h00m"`; clicking `Parent #2` from track
6 gives `("A01", 2)` and `"01h30m"`; track 1 has no relatives row. Gap:
`build_tracked_dataset(..., edits={"A01": [<one complete `link` operation in row L1's form, with `id`,
`source` `"app"` and `written_at`, whose parent is nucleus 1 of field `002` at
index 5 and whose child is nucleus 1 of field `002` at index 7, each address
carrying the raw field token>]})`; the track that holds nucleus
1 of field `002` then spans index 6, the viewer at that position shows a label
with the text `No image at 03h00m (3.0 h).`, `_compose` is not called for it,
and the line under the filmstrip reads `Hatched: 03h00m has no image for this
field.` *Break it:* light the parent's card at every frame; show the previous
frame at a gap (`_compose` is called).

**K3 — in and out.** *Depends on:* K1, J10. *Files:* `viewer_view.py`,
`controller.py`, `review/features/scatter/cell_viewer_view.py`.

*Out.* *Open in Segmentation* is built only when
`ctx.features.service("image_browser.show_cell")` is not `None`. Pressed, it
takes `current_cell()` and calls
`ctx.features.query("image_browser.show_cell", ctx, well, fov, timepoint,
str(nucleus_id), default=False)`; on a falsy result it calls
`ctx.notify.set_status("The cell could not be opened in Segmentation.")` (the
service has already reported its own error). It is disabled at a gap and when
the images are missing (row K4).

*In.* `controller.track_of(ctx, well, fov, timepoint, nucleus_id) -> int |
None` reads the well's rows with `get_rows` and returns the `track_id` of that
cell, or `None` when the cell is in no track or the well has no usable tracks.
`controller.show_track(ctx, well, fov, timepoint, nucleus_id) -> bool`:
`track_of`; with `None`, `ctx.notify.set_status("This cell is in no track.")`
and `False`; when `well` is not among the page's wells (§9.7, *Groups and wells*),
`ctx.notify.set_status("Select <WELL> on the plate to see its track.")` and
`False` (focusing a track never changes the selection); otherwise it shows the page as
`review/features/image_browser/controller.py::show_image_browser_subtab` shows
its own, `nb = getattr(ctx.window, "_notebook", None)` and, when `nb` is not
`None`, `nb.setCurrentByName("Tracking")` (a window with no notebook, the
minimal shell's, is not an error), calls `set_focus(ctx, well, track_id,
timepoint=timepoint)` and returns `True`. The state is set whether or not the
lazy page has been built; a page built by that activation draws the focus from
the state.

*Scatter's button.* `ScatterCellViewer` gains a *Show track* button (`self._show_track_btn =
buttons.default("Show track")`) in the row that holds its existing **Show in
Segmentation** button (`_show_in_seg_btn`); that existing button and its
failure sentence are not changed. It is built only when
`ctx.features.service("tracking.show_track")` is not `None`, and on each
`show_cell` it is shown only when the viewer has an address (`a = self.address`, the
`CellAddress` its `show_cell(well, row_idx, nuclear_id)` resolved) and
`ctx.features.query("tracking.track_of", ctx, a.well, a.fov, a.tp,
a.nucleus_id, default=None)` is not `None`. Pressed,
it calls `ctx.features.query("tracking.show_track", ctx, a.well, a.fov, a.tp,
a.nucleus_id, default=False)`. Scatter imports nothing from the Tracking
package.

*Tests* (`tests/test_tracking_show_track.py`): `track_of(ctx, "A01", "001",
"02h30m", 3)` is 6 and is `None` for nucleus 99; press the viewer's real *Open
in Segmentation* at position 1 of track 6 with the `image_browser.show_cell`
service replaced by a spy, and assert it received `("A01", "001", "02h30m",
"3")` after `ctx`; with the service absent from the registry the button does
not exist; with `A01` selected and `window._notebook` set to a small stand-in object
whose `setCurrentByName` records its argument (the minimal shell has no
notebook; the real one is switched in `tests/test_track_feature_removable.py`,
case 4), `show_track(ctx, "A01", "001", "02h30m", 3)` returns `True`, the
stand-in recorded `"Tracking"`, `state.focus == ("A01", 6)` and
`state.frame == "02h30m"`; for a well that is not selected it returns `False`,
the focus is unchanged and the status sentence was sent. Scatter: on J13's dataset with images, in the minimal shell set up as
`tests/test_scatter_cell_popup.py::plate_ctx` sets it up, find the row index
of the cell `("A01", "001", "02h30m", 3)` in `get_rows(ctx, "A01")` (match
`fov`, `timepoint` and `nucleus_id`), open it as that file's `_open` does,
with `open_scatter_cell_viewer(ctx, "A01", "", "3", row_idx)`, take the viewer
from `ctx.runtime.scatter.cell_viewer`, and the *Show track* button is visible and,
pressed, calls a spy on the service with those four values; shown a cell with
no `track_id` (delete its row from the links before loading), the button is
hidden; with the `Tracking` descriptor pruned from the registry the button
does not exist and the viewer still builds. *Break it:* pass the track's first
timepoint to `show_cell` instead of the current one (the spy sees `02h00m`);
build *Show track* unconditionally (the pruned case fails).

**K4 — loading.** *Depends on:* K1. *Files:* `_film_load.py`,
`viewer_view.py`.

`_film_load.load_frames(ctx, cache, well, frames, channel, source, side) ->
list[Loaded]`, run off the GUI thread. For each `Frame` it calls
`review.data.frame_load.load_frame_array(ctx, cache, well, channel.upper(),
frame.timepoint, frame.fov, use_tophat=(source == "Corrected"))`, which
returns the whole field or `None`, and then
`review.data.frame_load.load_mask_array(ctx, cache, well, frame.timepoint,
frame.fov)` with the **same** `cache` dictionary (the mask loader relies on
what the frame loader left in it). `review.data.cell_crop.load_cell` is not
used: it returns a box around the mask, clipped to the field, whose shape
changes from frame to frame. `Loaded(frame, crop, mask_crop, valid, problem)`
holds `centred_crop` of each and `valid_mask`; when the image is `None`,
`crop` is `None` and `problem` is `No image was found for <WELL>, field <fov>,
<timepoint> (<channel>).`; when the mask is `None` the crop is shown without
an outline.

*Order and batches.* The viewer loads the frame on show first, then outward
from it, alternating later and earlier (`film_compute.load_order(n, start) ->
list[int]`: `start, start + 1, start − 1, start + 2, …`, skipping indices
outside the track and gap entries), in batches of `LOAD_BATCH = 8` frames,
each batch one `core.worker_bridge.run_off_thread(fn, on_done=…, on_failed=…)`
whose bridge the viewer keeps; a batch's `on_done` paints its frames and
starts the next. Stepping is never blocked by loading; stepping to a frame not
yet loaded moves it to the front of what remains. Under the filmstrip while
loading: `Loading frames: <k> of <n>. The frame on show loads first, then its
neighbours.`

*An abandoned load never paints.* `set_track` for another track or with
`reload=True`, a change of `Channel` or `Source`, and `clear` each add one to
`self._request` (`set_track` for the track on show with `reload=False` does
not); every batch carries the
number it was started with, and `on_done` returns at once when it differs.

*The cache.* Loaded crops are kept in an `OrderedDict` used as a
least-recently-used cache of at most `FRAME_CACHE_MAX = 512` entries, keyed
`(well, fov, timepoint, nucleus_id, channel, source, side)`; a frame found
there is painted without a load. The `cache` dictionary handed to `frame_load`
belongs to one `set_track` and is dropped with it.

*Images missing.* When `source` is `Raw` and `ctx.state.dataset.in_dir` is
`None`, or `in_dir / f"{well}.zip"` does not exist, nothing is loaded and the
frame area reads `The images for <WELL> were not found: <WELL>.zip is not in
<in_dir>.` (`The images for <WELL> were not found: this dataset was opened
without its images.` when `in_dir` is `None`) and `The figures still work;
they need only the tables.`; every thumbnail is a plain tile, and *Open in
Segmentation* and *Pop out* are disabled. *Correct tracks…* in this state is
row L5's.

*Tests* (in `tests/test_tracking_viewer.py`): `load_order(5, 2) == [2, 3, 1,
4, 0]`; with `run_off_thread` replaced in `viewer_view` by a stand-in that
records `fn` and `on_done` without running them, `set_track("A01", 6)` then
`set_track("A01", 7)`, then run the first recorded `fn` and deliver its result
to its `on_done`: `_compose` is never called with a frame of track 6 and the
frame label still shows track 7's loading text; delivering the second's result
paints track 7; a second `set_track("A01", 6)` after its frames were loaded starts no load
(the stand-in records nothing, the frames coming from the cache);
`set_track("A01", 6, reload=True)` on the track on show adds one to the
request number and the stand-in records a load. With `in_dir` left `None` the
frame area's text is the opened-without-images sentence exactly and the two
buttons are disabled; with `in_dir` set and `A01.zip` deleted it names the
file and folder. The same-`cache` rule: a spy on `load_mask_array` receives
the dictionary object `load_frame_array` received. *Break it:* drop the
request check (track 6 is painted); pass a fresh dictionary to
`load_mask_array` (the identity assertion fails, and with real files the
outline is missing).

**K5 — linked to Traces.** *Depends on:* K1, J4, J10. *Files:*
`controller.py`, `renderer.py`, `review/features/registry.py`. The scrubber is linked to the Traces view only
(decision 17); the Lineage view shows the focus and no cursor.

*Services (carried from J1).* This row writes `controller.show_track` and `controller.track_of` and adds
`services={"tracking.show_track": _svc_tracking("show_track"), "tracking.track_of": _svc_tracking("track_of")}` to the
descriptor in the same commit. J1 declares neither: `registry.service(...)` resolves the name when asked, and a
declared service with no function fails `test_feature_services_partition.py::test_every_declared_service_is_called`.
The descriptor assertion `sorted(d.services) == ["tracking.show_track", "tracking.track_of"]` that J1 dropped from
`tests/test_tracking_page.py::test_the_descriptor_is_the_one_the_row_lists` is put back here.

*Viewer to figure.* The viewer's `positionChanged(timepoint)` is connected to
`controller.on_frame_changed(ctx, timepoint)`, which sets `state.frame` and,
when the view is `traces`, calls `renderer.move_cursor(fig, x)` and
`canvas.draw_idle()`; it does not redraw the figure. The cursor is two artists
made by `draw_traces`: a white dashed vertical line with `gid` `"cursor"` in
the focused track's panel, and an open ring with `gid` `"cursor_ring"` on the
focused line. `x` is the well's hours at the timepoint in `time` mode (the
index without hours), and that minus the hours of the track's first timepoint
in `since_birth`; the ring's `y` is the track's value there, and the ring is
hidden where the value is missing. When the focused track is not among the
lines the view can draw (in `since_birth`, a track that was not born in the
movie; or one the filters leave out), there is no cursor and `move_cursor`
does nothing.

*Figure to viewer.* A click on the focused line is row J10's pick: `set_focus`
with the nearest vertex's timepoint, which calls the viewer's `set_track` with
that timepoint; for the track already on show `set_track` (with its default `reload=False`)
only moves the position and does not change the request number.

*Tests* (in `tests/test_tracking_focus.py`): on the built page with track 6
focused and `min_steps=0`, drive the viewer's real `QSlider` to 2 and assert
the `"cursor"` line's x data are `[3.0, 3.0]` and the ring is at `(3.0, 163)`;
switch `Time axis` to `Since birth` through the band's real control and assert
the cursor is at `1.0`; send a `button_press_event` at the display coordinates
of track 6's last vertex and assert the slider's value is 3 and `state.frame
== "03h30m"`, with the viewer's request number unchanged (no reload); with
track 1 focused in `since_birth` the figure has no artist with `gid`
`"cursor"`. *Break it:* connect only the viewer's signal (the click leaves the
slider at its value); use the acquisition-time x in `since_birth` (the cursor
is at 3.0).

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
  tuple `(fov, timepoint, nucleus_id)`. The field is the **raw token**
  (`"001"`, never `normalize_fov`'s `"1"`) everywhere in this section:
  in an operation, in the keys of `frame_checksums` and of
  `record["fields"]`, in `WellTracks.links`, `.table` and `.deleted`, in
  the bundle, in a bundle folder's name, and in every sentence shown
  (`field 001`). Only the projector's merge normalises, on a temporary
  key (C3). A row here that compares a field compares raw tokens.
- A *frame checksum* is decision 3's string
  `"<timepoint>:<crc32, 8 lower-case hex digits>:<uncompressed size>"` of
  one `_labels` member. All of a well's are read in one pass by
  `pipeline.track_tables.frame_checksums(out_zip, *, schema, sep) ->
  dict[tuple[str, str], str]` (C2), keyed `(fov, timepoint)`, from the
  archive's directory with no member opened. Inside the store it is
  called with the `schema` and `sep` that `load_well_tracks(out_dir,
  well, *, schema, sep)` was given, which every Review caller reads from
  `ctx.state.dataset.pipeline_info["schema"]` and `["separator"]` (C3);
  the bundle writer, which is handed the record and no `ctx`, uses the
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
  ids written, in order. It completes what a caller left out: an
  operation with no `id` gets `uuid4().hex`, and one with no
  `written_at` gets the present UTC time as ISO 8601 to the second with
  a `Z`; the caller's dictionaries are not mutated. It raises
  `ValueError("an operation needs an op and the cells it addresses")`,
  writing nothing, when any operation has no string `op`, or is a `cut`
  or `delete` with no `cell`, or a `link` without both `parent` and
  `child`; `source` and `frames` are the caller's to give and are not
  checked here. The persistence test adds: two operations appended with
  no `id` come back with two different 32-hex ids and a `written_at`
  each, and a dictionary with no `op` raises and leaves no file.
  De-duplication is by `id` only: an operation whose `id` the file already
  holds with the same content is skipped, so re-sending one return is
  idempotent; an `id` the file holds with different content raises
  `ValueError` before anything is written; two operations with different ids
  are both written whatever their content, because a repeated correction
  (cut, link, cut again) is a different act each time and the last one must
  win. Applying one return twice is already refused upstream by the preview
  (`REASON_NO_LINK`, `REASON_ALREADY`). An `id` that is present must be 32
  lower-case hex digits (what `uuid4().hex` is), or `ValueError`. A nucleus id
  that is a numpy integer (any `numbers.Integral`) is written as a plain
  `int`. Raises `EditsFormatTooNew` rather than rewrite a newer file, and
  syncs the folder after the replace where the platform allows.
- `remove_ops(out_dir, well, ids) -> int`: removes the operations with
  those ids (an iterable of ids; a bare string raises `TypeError`) and returns how many it removed; an id not in the file is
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
    problem: str | None = None                  # set by the store, L2
```

`apply_edits` always returns `problem=None`; only `load_well_tracks`
sets it, when the edits file could not be read. `WellTracks.edit_report`
(C3) is this class, and there is no other object holding edit counts: a
count is the length of one of these tuples.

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
3. *Frames cover the cells:* `frames` must hold an entry for every
   distinct timepoint of the cells the operation names, or it is
   `not_applicable`, `REASON_MALFORMED` (whether or not checksums are given),
   because staleness could not be judged for the rest.
4. *Stale:* with `frame_checksums` given, any entry of `frames` whose
   value differs from `frame_checksums[(fov, timepoint)]`, or whose frame
   is no longer in the mapping: `stale`.
5. Otherwise applied or declined:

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
   `EditsUnreadable` leaves the tracker's links in place, with `ops`
   `[]`, and sets `edit_report.problem` to `"The corrections file for
   <WELL> was written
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
7. The `WellTracks` C3 defines is built with `deleted` (a frame with the
   columns `fov`, `timepoint`, `nucleus_id` holding `report.deleted`,
   sorted; no rows when nothing was deleted), `ops` (the list read, `[]`
   with no file) and `edit_report` (`report`, or with step 1's sentence
   `dataclasses.replace(EditReport((), (), (), (), frozenset(),
   frozenset()), problem=<sentence>)`). C3 names the other fields; this
   row adds none, and nothing here is called `state` or `edit_counts`.

The projector (C3) gives a cell in `deleted` empty track columns and
`track_edited` true, so a cell taken out of tracking is distinguishable from
one the tracker never saw (decision 8a: "`track_edited` marks the cells
afterwards"; 8a concerns returns from the outside editor and is
implemented by row L7, not by the store). `track_edited` is derived in Review and written to no file;
it is one of the track columns J14 requires to be absent without the
feature. The page reports `"<n> of <m> corrections no longer apply"` (n =
not applicable + stale, m = all known ops) in the status line whenever n is
not 0.

Nothing about the corrections is invisible. `correction_notes(tracks)` gives
one sentence per way they were not applied, in this order: the edits file's
own (`The corrections file for A01 was written by a newer All-Well and is
not applied.`, or `The corrections file for A01 could not be read and is not
applied: <reason>`), then `1 correction(s) for A01 were made on images that
have since changed and are not applied.` (counting stale ops, those in a
stale field included), then `1 correction(s) for A01 no longer fit its
tracks and are not applied.` (counting declined ops). Building the well logs
each at WARNING through the `review` logger, naming the well and
`A01_edits.json`; `problems()` gains `corrections`; and `take_unreported`
yields `Tracks: 1 well(s) have corrections that are not applied (A01).`
once per memo entry, which `report_unreported` says on the window thread. A
well whose fields all failed or were skipped reads its edits file too, so a
broken file is reported there; nothing is applied to it.

*Tests:* `tests/test_tracking_edits_store.py`, on J13's dataset with an
edits file written by `append_ops`. A `cut` of the one link into
cell `("001", "01h30m", 8)` of `A01` (nucleus 8, track 4, which has seven
cells from `00h00m` to `03h00m`; nucleus 8 ends at `(44, 24)`, clear of the
15 px edge margin, so it is the one track whose first half can end `lost`; a
cut in nuclei 1 to 6 would end the first half `left_field`): the halves have
the exact `track_id`s the numbering rule of decision 5 gives, track 4
(`00h00m` to `01h00m`, 3 cells) and track 5 (`01h30m` to `03h00m`, 4 cells),
and the tracks after them renumber (nucleus 9 is track 6, nucleus 3 track 7,
nucleus 4 track 8, nuclei 5 and 6 tracks 9 and 10, the field's parent
ids following), every cell of both halves is `track_edited`, track 2 is not,
`WellTracks.table` has exactly one more row than the step's file (22 for
`A01`, 21 in the file), the first half's `fate` is `lost` and the second
half's `start` is `appeared`. A `delete` of a mid-track cell: the
cell is in `WellTracks.deleted`, the cell after it starts a track whose
`start` is `appeared`, and the joined frame shows the deleted cell with
empty `track_id` and `track_edited` true. In a field with non-zero drift
(J13's second field), a `link` from the last cell before the gap to the
first cell after it joins the two tracks into one: every cell of both has
the earlier track's exact `track_id`, the rebuilt table has one row
fewer than the step's file, and the child's `step_px` is the distance
between the two corrected positions (an exact number from the fixture).
That step is across a skipped timepoint, so it is **not counted** (C8):
the joined track's `path_px` equals the two former tracks' `path_px`
added together, an exact number that differs from that sum plus the
child's `step_px`, and its `mean_step_px` is that path over the number of
counted steps. A
rewritten `_labels` member makes its whole field stale (C4): the field
shows no tracks and every op that names a cell of it is in
`edit_report.stale`, not in `not_applicable`, while the other field's ops
still apply and its track ids stay as unedited. An op with a wrong frame
checksum on a live field is stale while the field's tracks stay as the step
wrote them. One inapplicable op is in `edit_report.not_applicable` with its
reason. K2's gap test lands in this row's commit (§4): with that same
`link` applied, the viewer on the joined track shows K2's gap
placeholder at the skipped timepoint, as K2 specifies it. With the out
zip removed the
ops apply and the fields are `unverified`. A `format_version` 2 file gives
the first sentence above and the tracker's links. A spy on
`zipfile.ZipFile` counts the same number of openings of the out zip, at
most two, for an edits file of one operation and of fifty, and
`ZipFile.open` and `ZipFile.read` patched to raise are never reached.
*Break it:* take `WellTracks.table`
from the step's file when edits applied (the one-more-row assertion
fails); skip the re-derive of `step_px` (the gap-link number fails);
count the step across the gap in `path_px` (the joined track's path
fails); call `frame_checksum` per operation (the spy's two counts
differ).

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
`record["provenance"]["nuclear_token"]` (C10), which the step wrote from its own flags; they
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

It runs `[path, "-c", CHECK_SNIPPET]` with
`util.bounded_run.run_bounded(…, capture_output=True, text=True, encoding="utf-8", errors="replace",
timeout=timeout_s, env=child_environment())` (never a bare
`subprocess.run` with a timeout, which
`tests/test_subprocess_timeouts_return_on_windows.py` rejects), called through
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
| `Discard corrections of <WELL> · field <fov>` | when that field has operations in its edits file. **This action and its test land with L10** (§4); L5's commit builds the other three | L10's `withdraw_track_ops` for all of them |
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
`build_page`, with the check stubbed by assigning a `MotileCheck` to
`ctx.widgets.get("_tr_roundtrip").check`, the attribute the menu reads;
L6 says where that object lives): for causes 1 to 4 and 7, built so that
only that cause holds, the action is disabled and its `toolTip()` is the
exact sentence. The same assertion for causes 5 and 6 **lands with L6**
(§4), in `tests/test_tracking_roundtrip_session.py`, because the states
they read are L6's; in L5's commit the session is always `idle`;
with all clear it is enabled; with no focus, on a selection of `A01`
(built untracked) and `A02`, the action's text is `Correct A02 · field
001 in Motile Tracker`, and after focusing a track of `B01` field `002`
it names that; removing
`in/A02.zip` gives sentence 3 naming `in/A02.zip`. *Break it:* treat a
timeout as ok; keep `QT_QPA_PLATFORM` in the child's environment; take the
first selected well whether or not it is tracked (the no-focus text then
names `A01`).

**L6 — the session.** *File:* `_roundtrip_controller.py`:
`class RoundTrip(QObject)`, one per page. The class, its `check`
attribute and its registration land with L5, which needs them for the
menu; this row adds the session.

*Where it lives.* The function that builds the *Correct tracks* button
(L5) constructs `RoundTrip(ctx, parent=<the page's widget>)` and keeps
it with `ctx.widgets.register("_tr_roundtrip", round_trip)`; everything
else, tests included, reaches it as `ctx.widgets.get("_tr_roundtrip")`.
That is how the Nanowells page keeps its own non-widget objects
(`_nw_binder` in `review/features/nanowell/tab_view.py`, `_nw_blink_timer`
in `review/features/nanowell/identity_view.py`), and it works under
`tests/_minimal_shell.py::build_page`. It is not put on `ctx.runtime`:
`review/core/app_runtime.py::AppRuntime` has fixed `__slots__` with no
namespace for Nanowells or for Tracking, and a core class is not given
a slot for a removable feature. The page's widget is its Qt parent,
so it is destroyed with the page.

*The seam for a fake process.* `RoundTrip` has four public attributes a
test may assign after `build_page`: `launcher` (the path of the script the
process is started with; default `launcher_path()`, read each time a
session starts); `process_factory` (a callable taking
the parent and returning the process object; default `QProcess`), read
each time a session starts and never copied; `check` (`MotileCheck |
None`, the last result of L5's check, `None` while it runs); and
`motile_python` (a property reading the setting of L5). A session test
does `rt = ctx.widgets.get("_tr_roundtrip"); rt.process_factory =
FakeProcess; rt.check = MotileCheck(True, "", {})` and then presses the
real menu action. Nothing is patched by module path.

`send_field(ctx, well, fov)` is the menu action's slot.

*States and what the page shows.* The status line is the page's muted
line (`textRole="help"`); the notice strip is DESIGN.md §2's. The line has one
writer, `controller.refresh_status`: `RoundTrip` keeps the session's sentence
(`status_text()`), emits `status_changed` when it changes, and never calls
`setText`; the page's views set `TrackingState.summary` and call the same
function (J4). The sentences below are the session's part of the line, and a
failure removes only that part.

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
descriptor's `on_dataset_loaded` hook, `controller.tr_on_dataset_loaded`
(section 9.7), ends with `rt = ctx.widgets.get("_tr_roundtrip")` and, when
that is not `None`, `rt.dataset_changed()`; this row adds those two lines to
`controller.py`. The page is built lazily, so before its first build there
is no `RoundTrip` and nothing to call; building the page calls
`dataset_changed()` once itself, which is how a return left by an earlier
session is found whenever the page is first opened,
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
`build_page`, `process_factory` assigned as above to a `FakeProcess`
that records `start(program, arguments)`, the environment and the output
file, and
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
without a press. L5's sentences 5 and 6 are asserted here (§4): with the
fake `open`, the send action is disabled with sentence 5 naming the open
field, whichever field is the target; with a return waiting, sentence 6.
One test uses a real `QProcess`: it assigns `rt.launcher` the path of
a stub script written to the test's scratch directory, which writes the
`returned/` files and exits 0, and stubs the setting so `motile_python` is
`sys.executable`, to prove the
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

*What L6 leaves to this row.* (i) `RoundTrip.offer_waiting_return()` is the
scan of `.aw_roundtrip/` for the first waiting return, in name order, split
out of `dataset_changed()`; Apply and Discard both call it once the state is
`idle`, and that is what "the others follow as each is applied or discarded"
means. (ii) L6 does **not** read a return found by a press or after a
restart: it only sees `returned/done.json` and a `bundle.json` that names the
field. The full read this row does on entering `returned` is what makes that
safe, and a corrupt return is shown with its sentence and *Discard*. (iii) A
live session's corrupt return becomes `failed` and, once dismissed, `idle`,
but the folder still holds `done.json`, so the next press or dataset load
shows it as `returned` with this row's notice. A live session's return that
was read is kept as `RoundTrip.returned` (a `bundle_compute.Returned`), which
this row may use instead of reading again; it is `None` for one found by a
press or after a restart, and then this row reads it off the GUI thread.

- *Apply* (`actionTriggered`): `ops = to_ops(…, batch=uuid4().hex,
  written_at=<now>, new_id=lambda: uuid4().hex)`, then
  `report = apply_track_ops(ctx, well, ops)` (L10, which is committed
  before this row), and nothing else touches the edits file or the
  views. The bundle folder is then removed, the state is `idle`, and the
  status line reads `<n> corrections applied to <WELL> · field <fov>.`,
  with `n` the number of these operations' ids in `report.applied`,
  followed by ` <m> could not be applied.` when `m = len(ops) − n` is
  not 0. The sentence is given to `RoundTrip` (its status sentence, which
  `controller.refresh_status` joins with the page's summary); L7 never
  sets `_tr_status`. After the folder is removed, `RoundTrip.
  offer_waiting_return()` is called, so the next waiting return is offered.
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
page, with a returned folder written by the test and `FakeProcess`;
pressing the send action with an unapplied return in the folder starts nothing,
writes nothing and shows the notice, which L6 could only assert as the state
and the status line, §4): the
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
decision 21). *Depends on:* L1, L2 (the store applies edits), C3
(`track_store.invalidate`), §9.7's `controller.tr_refresh_well`, K1 (the
viewer's handles), L5 (the menu the discard action joins). It is
committed before L7, whose *Apply* calls it. *File:*
`review/features/tracking/controller.py`, and the menu of L5 for the
discard action. This row defines no refresh routine, no store function
and no viewer method: it calls C3's, §9.7's and K1's.

Track ids are not stable across an edit: they are numbered well-wide in field order (decision 5), so a cut in field 001 shifts every id in field 002 by one. Anything that holds a track across a refresh (the viewer's `focused_track()`, a selection, a pending operation) holds a cell address `(fov, timepoint, nucleus_id)` and finds its track again after the refresh; it never holds a track id.

```python
def preview_track_ops(ctx, well: str, ops: list[dict]) -> EditReport: ...
def apply_track_ops(ctx, well: str, ops: list[dict]) -> EditReport: ...
def withdraw_track_ops(ctx, well: str, ids: Iterable[str]) -> EditReport: ...
```

`preview_track_ops` touches no file and no widget: it takes
`tracks = load_well_tracks(out_dir, well, schema=…, sep=…)` (the
arguments as C3 gives them), whose `links` already have every saved
operation applied, reads the frame checksums as L2 step 2 does, and
returns the report of `apply_edits(tracks.links, ops, checksums)`. An
operation with no `id` is reported as `"#<index>"` (L1). It is what an
editor calls to refuse an operation before saving it (§5.12 item 4).

`apply_track_ops`, in this order and with nothing else (ruling 9):

1. `preview = preview_track_ops(ctx, well, ops)`; the operations to save
   are those whose id, or `"#<index>"`, is in `preview.applied`. A
   declined, stale or unknown operation is never saved.
2. `review.persistence.track_edits.append_ops(out_dir, well, <those>)`,
   skipped when there are none. `append_ops` fills a missing `id` and
   `written_at` (L1); `source` is the caller's.
3. `review.data.track_store.invalidate(out_dir, well)` (C3).
4. `review.data.track_join.apply_tracks_to_cache(ctx, well)` when the
   well's frame is held in `ctx.state.dataset.cache`, so the track
   columns on the loaded cells are the corrected ones; a well not held
   is projected when it is next read.
5. `controller.tr_refresh_well(ctx, well)` (§9.7), which recomputes the
   page's data for the well, keeps the focus when the focused track
   still exists (calling the viewer's `set_track` with `reload=True`), clears it
   otherwise, and redraws.
6. Returns `load_well_tracks(out_dir, well, schema=…, sep=…)
   .edit_report`, the report of the store's rebuilt entry. A caller that
   gave its operations ids counts how many of them are in `applied`.

`withdraw_track_ops`: `remove_ops(out_dir, well, ids)`, then steps 3 to
6. When step 1 saves nothing, steps 3 to 5 are skipped and the present
entry's report is returned.

*The viewer's handles* are K1's, used as §9.8 defines them:
`current_cell() -> tuple[str, str, int] | None`, the `(fov, timepoint,
nucleus_id)` under the scrubber; `focused_track() -> tuple[str, int] |
None`, `(well, track_id)`; and the empty hidden edit row registered as
`_tr_viewer_edit_row` with object name `TrackViewerEditRow`. An
operation's cell is `list(current_cell())`, and its well is
`focused_track()[0]`. The viewer has no `reload()` method; the frames
of the track on show are rebuilt only by `tr_refresh_well`, which calls the
viewer's `set_track(well, track_id, timepoint, reload=True)` when the
focused track still exists and clears the focus when it does not.

Callers in this pull request: L7's *Apply* (`apply_track_ops`) and the
menu's *Discard corrections of <WELL> · field <fov>*, which this row
adds to L5's menu: it calls `withdraw_track_ops` with the id of every
operation in `WellTracks.ops` whose cells are in that field (raw token)
and then shows `<n> corrections of <WELL> · field <fov> were discarded.`
in the status line. It asks no question first: a modal dialog cannot be
driven in a test (CLAUDE.md §4), and the operations remain recoverable
only by correcting again, which the manual says (G1).

*Tests:* `tests/test_tracking_edit_path.py`, written as an editor would
use the feature, with no Motile Tracker and no bundle. On J13's dataset
through `build_page`, a whole-movie track focused: (1) set the viewer's
position to a mid-track frame, read `current_cell()` and
`focused_track()`, call `apply_track_ops` with one `cut` of that cell
with `source="app"`, the cell's `frames`, and no `id`: the Traces view
now holds two lines for that lineage where it held one, with the exact
x-ranges of the two halves; the Table view lists both `track_id`s; the
focus follows the cut cell (the cell under the scrubber, which is the first cell of the second half, §9.8's
anchor rule) and the viewer's track runs from the cut to the old last frame;
the edits file holds exactly one op, with that cell, `source` `"app"`,
a 32-hex `id` and a `written_at`; that id is the returned report's
`applied`; the held cache frame's `track_id` for the cut cell changed.
(2) `withdraw_track_ops` with that id restores the first drawing (same
line data as before step 1) and leaves `{"format_version": 1, "ops":
[]}`. (3) A `link` making a second cell a daughter of one parent turns
the Lineage view's branch into a fork at that timepoint, and a `delete`
of one mid-track cell removes exactly that cell's segment, as
decision 8 defines; a `delete` of every cell of the
focused track clears the focus and closes the viewer. (4) A `link`
whose parent is later than its child: `preview_track_ops` returns
`not_applicable == (("#0", REASON_NOT_EARLIER),)`, and
`apply_track_ops` with it returns a report whose `applied` is `()`,
writes no edits file, and a spy shows `tr_refresh_well` was not called.
(5) The menu action *Discard corrections of A01 · field 001*, with ops
in two fields of `A01`, removes only field `001`'s and the status line
has the exact sentence; with no op in the field the action is absent.
(6) Spies on `invalidate`, `apply_tracks_to_cache` and
`tr_refresh_well` record one call each, in that order, after the write,
for an apply and for a withdraw. (7) An AST guard over `review/` and
`analyze/` built on `tests/_repo_scan.parse_source`: a call to
`append_ops` or `remove_ops` appears only in
`review/features/tracking/controller.py`; `edits_path` is called only in
`review/persistence/track_edits.py` and `review/data/track_store.py`; a
case in `tests/test_guards_bite.py` hands the guard a synthetic module
that calls `append_ops` and requires it to fire. *Break it:* have L7's
*Apply* call `append_ops` directly (the guard names the file); skip
`invalidate` (test 1 still draws one line); skip the re-projection (the
cache-frame assertion of test 1 fails); save before previewing (test 4
finds an edits file); call `tr_recompute` in place of `tr_refresh_well`
(test 1's viewer still holds the whole twelve-frame track).

### 9.10 Design, documents, closing (U, G, P1)

**U1 — design (done).** `_Docs/design/tracking/DESIGN.md`, `renders/*.png`,
`render_mockups.py`. The implementer of J and K reads it first. It ends with
nine choices that are the user's; until the user says otherwise the build
follows its recommendation for each. One thing it found changes rows outside
§9.7 and §9.8, whose rows state the rest themselves:

- **L5.** The bundle needs the field's images, so the send action is also
  disabled, with its own sentence, when the dataset's images are not on
  this machine (L5, sentence 3, and how it is detected).

Where DESIGN.md and §9.9 differ, §9.9 is what is built (decision 17): the
band's button is a menu button labelled *Correct tracks*; returned
corrections are a notice with *Apply* and a *Discard* close symbol and no
dialog; and its counts are the five of L7, which have no "division set".

**G1 — manual.** *File:* `_Docs/Markdowns/README_WellViewer.md`. Two
headings, in two commits.

*With J2 (decision 20), so the help-topic guard never fails:* add the
heading `### Cell tracking` under `## Review mode — exploring results`,
immediately after the `### Nanowells` section and before `### Image
Browser`, with one paragraph saying what the page is. In `## Contents`
the Nanowells section has no entry, so there is nothing to put it
beside: under item 5, insert a line of its own, `   - [Cell
tracking](#cell-tracking)`, directly above the line that begins `   -
[Image Browser](#image-browser)`, which is the order of the sections.
`ui/help_topics.py::SECTION_BY_PAGE`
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
Tracker* and *What tracking does not do*; and, under `## Install`,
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
this file in the last commit and
say so in the PR body. The PR is labelled `minor`. The body states: which
lanes ran on which commit; that the real linker, the GEFF writer and the
Motile Tracker window run in no CI lane and how each was exercised (the
self-test, the `importorskip` tests, L4's recorded `--self-check`);
whether A1 and P1 were done on a host; and that a frozen build was not
made, so L9 rests on reading the spec.

## Counts

Derived from the rows of §6: 77 rows, 5 `todo`, 1 `doing`, 71 `done`,
0 `declined`.
