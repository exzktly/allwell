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
tool by round trip (§6, later work).

## 2. Decisions already made with the user

Settled; do not reopen. If implementation shows one cannot be met, stop and
report rather than substituting something else.

1. **Remote only.** Tracking runs on a remote host, never in a local run. The
   local app's environment holds TensorFlow 2.13, which caps
   `typing-extensions` below 4.6, and every Trackastra from 0.4 needs
   `geff → pydantic>=2.11 → typing-extensions>=4.12.2` (measured, §3). The GUI
   bundle keeps excluding `trackastra` (`_Docs/_Installation/all_well.spec`,
   `_dead_ml_excludes`).
2. **Frames are at most 30 minutes apart** in the timecourses to be tracked, so
   linking is expected to work and no feasibility gate on the interval is
   required. The interval is still recorded (row C4), because speeds and
   durations need it and an ordinal timepoint token (`T01`) does not carry it.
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

## 3. What was measured before planning

Each of these was run, not read. Re-run them when picking the work up; versions
on PyPI move.

- **Trackastra cannot join the `allwell` env.** `pip install --dry-run` with
  `torch==2.0.1`, `typing-extensions==4.5.0`, `numpy>=1.24,<1.25`,
  `pandas==2.2.3`: Trackastra 0.4.2 and 0.5.6 fail with `ResolutionImpossible`
  on the pydantic → typing-extensions chain. Only 0.3.2 resolves, and it hard-
  requires the training stack (lightning, kornia, wandb, tensorboard).
- **Trackastra resolves in the `allwell-cellpose` env.** Dry run against that
  env's pins (`requirements-remote-cellpose.txt`: numpy 1.24, torch 2.4.1,
  torchvision 0.19.1, cellpose 4.1.1, tifffile, imagecodecs, pandas 2.2.3):
  - 0.5.6 resolves to numpy 1.24.4, geff 1.3.1, zarr 2.18.x, pydantic 2.14,
    **motile 1.0.0**, ilpy 0.6.1, PySCIPOpt 6.3.0, gurobipy 14.0.0.
  - 0.5.2 resolves without motile / ilpy / solvers.
  - Caveats: the dry run used Python 3.11, not the hosts' 3.10.14 (zarr's
    newest 2.18 releases need 3.11; 2.18.3 is the last for 3.10), and it did not
    start from the packages conda had already placed in the env. Row A1 repeats
    it on 3.10 against a real env.
- **motile 1.0.1 needs numpy>=2.0**; motile 1.0.0 has no numpy bound. Trackastra
  0.5.6 requires `motile[gurobi]>=1.0`, so `motile==1.0.0` must be pinned
  explicitly or pip will try to take numpy to 2.x under conda's scipy and
  scikit-image (the failure `requirements-remote-cellpose.txt`'s header already
  describes for opencv).
- **Trackastra's API (0.5.2 wheel, read and to be confirmed by running):**
  `Trackastra.from_pretrained(name, device=..., download_dir=...)` with
  `name` in `{"general_2d", "ctc"}`; weights are downloaded from
  `github.com/weigertlab/trackastra-models` on first use into
  `platformdirs.user_data_dir("trackastra")/models` unless `download_dir` is
  given. `model.track(imgs, masks, mode="greedy"|"greedy_nodiv"|"ilp")` takes
  `(T, Y, X)` arrays and returns `(networkx.DiGraph, relabelled_masks)`; graph
  nodes carry `time` and the original `label`. `trackastra.tracking.utils` has
  `graph_to_ctc`, `ctc_tracklets` and `write_to_geff`.
- **What the pipeline leaves to track from.** Every processed `(fov, timepoint)`
  writes `<input stem>_labels.tif` (`pipeline/output_images.py`, the
  `suffix="_labels"` write) into `<well>_out.zip`, and the per-cell CSV's
  `nucleus_id` is the label value in that image (`process_microscopy.py`, the
  record built from `nuc_ids`). The merge key for per-cell rows is
  `(well, fov, timepoint, nucleus_id)` (`pipeline/io.py::_MERGE_KEY_FIELDS`).
- **How a Cellpose run picks its env.**
  `services/remote_conda.py::cellpose_env_selector` returns a `prefer` selector
  (`allwell-cellpose`, else `allwell`), resolved on the remote by
  `_conda_env_guard`, whose readiness probe imports `PIPELINE_IMPORTS` plus
  `CELLPOSE_IMPORTS`. Cellpose's own weights are fetched on first use and that
  fails on an offline node (`pipeline/cellpose.py`, the comment at the model
  load); nothing pre-fetches them.

## 4. Design

### 4.1 Environment

- Add to `requirements-remote-cellpose.txt`: `trackastra==0.5.6`,
  `motile==1.0.0` (with the numpy reason beside it), and whichever solver
  backend row A2 settles on. Each pin carries its reason, as the file's other
  pins do.
- The tracking step's readiness probe imports `trackastra` (and, for `ilp`,
  `motile` and the solver) in addition to `PIPELINE_IMPORTS`. It must not be
  folded into `CELLPOSE_IMPORTS`: that would make a host without Trackastra
  stop running Cellpose in its bfloat16 env, which is a regression for every
  Cellpose user who never tracks.
- **The tracking step has no fallback env.** Unlike Cellpose's `prefer`
  selector, `allwell` cannot run it at all, so a host whose `allwell-cellpose`
  is missing or not ready fails the tracking step with the guard's own message
  (bootstrap the host) — and the measurements the pipeline already wrote are
  kept and fetched, with the well marked *not tracked*, not failed.
- **Weights are pre-fetched by the bootstrap**, on the login node, into a fixed
  folder (`~/.allwell-models/trackastra/`), and the step passes that folder as
  `download_dir`. Compute nodes are often offline; a tracking step that tries to
  download there fails after the whole plate has been segmented. The step must
  refuse to download on its own, so an offline node says *weights missing, run
  Bootstrap* rather than timing out.

### 4.2 The tracking module

`pipeline/tracking.py`, Qt-free, importable without Torch (Trackastra is
imported inside the function that links), added to the remote upload manifest
(`services/remote_manifest.py`) and to the architecture contracts
(`test_pipeline_is_self_sufficient`). Run as
`python -m pipeline.tracking --output_dir … --wells … --mode … --model …`.

Per well, per field of view:

1. List the field's `_labels` members in `<well>_out.zip`, order timepoints with
   `util.timepoint.sort_key`, and read them into a `(T, Y, X)` stack. Read the
   intensity image Trackastra wants for its features from the same archive
   (row B2 decides which: the background-corrected nuclear channel is the
   candidate).
2. Check the stack is gap-free against the timepoints the plate holds
   (`pipeline_info.json`'s `available_timepoints`). A field with a missing
   timepoint (a failed group, §7 of CLAUDE.md) is **not linked across the gap**:
   either split at the gap or skip the field, and record which, per field. A
   track must never silently jump a missing frame.
3. `model.track(...)`, then map each graph node `(time, label)` back to
   `(fov, timepoint, nucleus_id)`. Derive `track_id` per tracklet and
   `parent_track_id` for each division's daughters. Every cell in the field gets
   a row, including untracked singletons (a track of length one), so "not
   linked" and "not tracked" stay distinguishable.

### 4.3 Where the results live

A per-well sidecar, `<well>_tracks.csv.gz`, keyed
`(well, fov, timepoint, nucleus_id)` with `track_id`, `parent_track_id`, and a
per-field status. Review's per-cell loader joins it, so to every plot and filter
the columns look like part of the per-cell table.

Why a sidecar rather than new columns written into the per-cell CSV: re-tracking
(a new mode, or an incremental run that added timepoints) rewrites every
`track_id` in a field, and doing that in the measurements file would mean
rewriting measurements to change linking. The measurements stay immutable, the
tracks can be replaced on their own, and a dataset with no sidecar is plainly
untracked. **This is a design choice made while planning, not one the user has
made**: the user's answer said "track_id / parent_track_id in the per-cell
CSV". Confirm it with the user before row C1 (open question Q1).

The sidecar also records, per field, what it was made from: the hashes of the
`_labels` members it read, the mode, the model name and the Trackastra
version. Review compares the hashes with the current archive and shows the
tracks as **stale** when segmentation has been re-run since — never applied to
labels they were not computed on (CLAUDE.md §7.7 #3).

### 4.4 Wiring into a remote run

The step runs after the pipeline and before the fetch, per batch where the run
is batched, so each batch's wells are fetched with their tracks. Rows D1–D4
read `services/remote_commands.py` (the batch driver snippet) and
`services/remote_process.py` first; `services/remote_final_pass.py` is the
precedent for an extra step a run performs after its data batches. The step's
failure is reported per well, does not fail the run's exit code
(measurements are complete without it), and is visible in the run log and in
the completeness record.

Incremental runs (`--incremental`, §9.7) add timepoints to a field, so a well
with any new group is re-tracked whole for that field; a well with nothing new
keeps its sidecar. That decision is keyed on the label hashes, not on whether
the pipeline wrote anything.

### 4.5 Analyze form

A **Track cells** section: on/off, mode (`greedy` default, `greedy_nodiv`,
`ilp`), model (`general_2d` default, `ctc`), and the frame interval in minutes
(prefilled from the timepoint tokens when they parse as hours). It is enabled
only when the run's target is a remote host; on a local target it is disabled
and says why, and a local run spec that somehow carries it is refused by the
spec, not ignored. Nanowell runs are excluded in the first version (open
question Q2).

### 4.6 Export

GEFF (via `write_to_geff`) and the Cell Tracking Challenge track table
(`man_track.txt` per field) written beside the sidecar on the remote and
fetched with it. Exporting relabelled CTC mask stacks is left out of the first
version: they duplicate the `_labels` images and are large.

## 5. Rows

States: `todo`, `doing`, `done` (with the evidence named), `declined` (with the
reason, here and at the site).

| Row | Item | State | Evidence / notes |
|---|---|---|---|
| A1 | Dry-run the cellpose-env install with `trackastra==0.5.6`, `motile==1.0.0` on Python 3.10.14, starting from a real `allwell-cellpose` env (or the stand-in cluster's), and record what pip changes | todo | |
| A2 | Choose the ILP solver backend: confirm whether Trackastra/motile can use SCIP (PySCIPOpt) instead of Gurobi, and what Gurobi's pip licence limits mean for a field's problem size | todo | |
| A3 | Pin Trackastra and its solver stack in `requirements-remote-cellpose.txt`, with reasons | todo | |
| A4 | Tracking readiness probe in `services/remote_conda.py`, separate from `CELLPOSE_IMPORTS` | todo | |
| A5 | Bootstrap pre-fetches Trackastra weights into `~/.allwell-models/trackastra/` and the probe reports them present | todo | |
| A6 | Rewrite the stale ARCHITECTURE paragraph ("Feature-stack dependencies", which says `requirements-remote.txt` pins trackastra and btrack; it does not) | todo | |
| B1 | Feasibility probe: track one field of one real ≤30-minute plate with `greedy` and `ilp`, look at the result in napari, and record link quality and runtime | todo | needs the user's data or host |
| B2 | Decide which intensity image Trackastra reads (nuclear background-corrected vs raw) and confirm it is in `<well>_out.zip` for both segmenters | todo | |
| B3 | `pipeline/tracking.py`: read stacks, gap check, link, map nodes back to `nucleus_id` | todo | |
| B4 | Manifest, `test_pipeline_is_self_sufficient`, `PACKAGE_ROOTS` unaffected (module in an existing package) | todo | |
| C1 | `<well>_tracks.csv.gz` sidecar with per-field status and provenance (after Q1) | todo | |
| C2 | Review's per-cell loader joins the sidecar; columns visible to existing plots and filters | todo | |
| C3 | Stale detection against label hashes, shown in Review | todo | |
| C4 | Frame interval recorded in `pipeline_info.json` | todo | |
| D1 | Read the batch driver and decide where the step goes, per batch | todo | |
| D2 | Run the step in `allwell-cellpose` with no fallback; guard message when not ready | todo | |
| D3 | Fetch the sidecar and exports with the well's CSV | todo | |
| D4 | Incremental runs re-track a field when its label hashes changed, and only then | todo | |
| D5 | Step failure is per well, visible in log and completeness record, not in the exit code | todo | |
| E1 | Analyze form section, remote-only enablement, run spec refuses it locally | todo | |
| F1 | GEFF and CTC track-table export | todo | |
| G1 | README_WellViewer: how to turn tracking on, what it needs on the host, what the columns mean | todo | |
| G2 | ARCHITECTURE: the module, the sidecar, the step, the env rule | todo | |

### How the rows are proved

- B3's mapping and C1's sidecar are pure logic: test them with a synthetic
  `networkx` graph whose node labels are deliberately **not** in timepoint or
  label order, so a mapping that ignores `label` produces different ids
  (CLAUDE.md §7.8 rule 2). Include a field with a missing timepoint and assert
  no track crosses it.
- The real Trackastra call cannot run in the fast lane (no Torch there): one
  `importorskip("trackastra")` test on two synthetic frames of moved discs,
  asserting the exact `track_id` pairing.
- D1–D5 go in the remote lane against `tests/_fake_remote.py` /
  the stand-in cluster: assert the argv and env of the step (the boundary,
  §7.4 #1), that a not-ready env leaves measurements fetched and wells marked
  *not tracked*, and that an incremental run with no new groups does not re-run
  the step.
- E1 drives the real form control, not a seam beneath it (§7.6), and asserts
  the flag reaches the remote argv and is refused on a local spec.
- Each feature row names the edit that would break it and shows a test failing
  under that edit (§7.7 #2).

## 6. Open questions for the user

- **Q1.** Sidecar file joined on load (§4.3) instead of writing the columns into
  the per-cell CSV. Recommended; needs the user's yes.
- **Q2.** Nanowell runs: excluded from tracking in the first version (cells
  confined in nanowells are already followed by the per-nanowell counts, and
  the tile geometry is different). Confirm.
- **Q3.** Fields with a missing timepoint: split the tracks at the gap, or skip
  the field. Recommended: split, and mark the gap in the sidecar.

## 7. Later work, not in this tracker

A Tracking tab in Review (per-track plots, lineage view, speed and
displacement, time to division, with the well as the statistical unit);
track-quality flags and an exclude filter; importing tracks corrected in
TrackMate or Mastodon. Each gets its own plan.

## Counts

Derived from the rows above: 23 rows, 23 `todo`, 0 `doing`, 0 `done`,
0 `declined`.
