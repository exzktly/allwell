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
  - **`trackastra[ilp]==0.5.3` with `motile==1.0.0`** resolves to numpy 1.24.4,
    geff 1.3.1, zarr 2.18.x, pydantic 2.14, ilpy 0.6.1, PySCIPOpt 6.3.0 and
    **no gurobipy**. This is the pin the plan uses.
  - 0.5.5 and 0.5.6 make `motile[gurobi]>=1.0` a hard requirement, which
    installs gurobipy. Its pip wheel carries a size-limited licence, so an ILP
    over a real field could fail or be silently restricted on a host with no
    Gurobi licence. 0.5.3 is the newest release where ILP is an optional extra
    (`motile>=0.3; extra == "ilp"`) and the solver is SCIP alone.
  - `motile` must be pinned to 1.0.0: 1.0.1 requires numpy>=2.0, and pip would
    then move numpy under conda's scipy and scikit-image — the failure
    `requirements-remote-cellpose.txt`'s header already describes for opencv.
  - Caveats: the dry run used Python 3.11, not the hosts' 3.10.14 (zarr's
    newest 2.18 releases need 3.11; 2.18.3 is the last for 3.10), and it did not
    start from the packages conda had already placed in the env. Row A1 repeats
    it on 3.10 against a real env.
- **Trackastra's API (read from the 0.5.2 and 0.5.6 wheels; to be confirmed by
  running 0.5.3):** `Trackastra.from_pretrained(name, device=...,
  download_dir=...)` with `name` in `{"general_2d", "ctc"}`; weights are
  downloaded from `github.com/weigertlab/trackastra-models` (release `v0.3.0`)
  into `platformdirs.user_data_dir("trackastra")/models` unless `download_dir`
  is given, and the download is skipped when the model's folder already exists.
  `model.track(imgs, masks, mode="greedy"|"greedy_nodiv"|"ilp")` takes
  `(T, Y, X)` numpy or dask arrays and returns
  `(networkx.DiGraph, relabelled_masks)`; graph nodes carry `time` and the
  original `label`. `trackastra.tracking.utils` has `graph_to_ctc`,
  `ctc_tracklets` and `write_to_geff`. No per-frame object limit was found in
  the inference path, which means a dense field's cost is unbounded rather than
  refused — row P0 measures it.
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

**Row P0 comes first and gates everything else.** It is a standalone script,
run by hand in an `allwell-cellpose` env on a real host against one plate the
user already has, with no change to the app and no pull request. The rest of
the plan is only worth building if it shows that links on the user's own data
are good, that a dense field fits in memory, and how long each mode takes. Its
numbers also settle three things the plan would otherwise guess: whether `ilp`
is fast enough under SCIP to offer, whether drift correction is needed, and
whether long movies need lazy loading.

After P0 the work lands as **one pull request**, labelled `minor`, pushed to
the branch as it goes and opened at the end (CLAUDE.md §6). CI is billed per
push to an open PR, so the phases below are groups of commits, not PRs.

## 5. Design

### 5.1 Environment

- Add to `requirements-remote-cellpose.txt`: `trackastra[ilp]==0.5.3` and
  `motile==1.0.0`, each with its reason beside it (§3), as the file's other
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
  the only place the installed stack is exercised before a real plate.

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
   long movie the stack is opened lazily (a dask array over extracted members)
   if P0 shows that holding it whole does not fit.
2. **Check for gaps** against the timepoints the plate holds
   (`pipeline_info.json`'s `available_timepoints`). A field with a missing
   timepoint is **not linked across the gap** (open question Q3 decides
   between splitting there and skipping the field), and the sidecar records
   which, per field. A track must never silently jump a missing frame.
3. **Correct whole-field drift.** A plate imager returns to each field with a
   small positioning error at every timepoint, which moves every cell together
   and is indistinguishable, to a linker, from motion. Estimate one integer
   translation per frame from the nuclear images
   (`skimage.registration.phase_cross_correlation` against the previous frame),
   apply it to image and labels by shifting, never by interpolating (label
   values must survive), and record the shift per frame in the sidecar. The
   correction is on by default and can be turned off; P0 measures what it
   changes.
4. **Link** with `model.track(...)`, the model loaded once for the whole batch
   rather than once per well.
5. **Map back.** Each graph node `(time, label)` becomes
   `(fov, timepoint, nucleus_id)`. Every cell in the field gets a row,
   including a cell linked to nothing (a track of length one), so "not linked"
   and "not tracked" stay distinguishable.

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
untracked. **This is a design choice made while planning, not one the user has
made**: the user's answer said "track_id / parent_track_id in the per-cell
CSV". Confirm it with the user before row C1 (open question Q1).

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

The last five are cheap to derive while the graph is in hand and are what make
the first version useful without a Tracking tab: with them the existing scatter,
distribution and line plots can already restrict to whole-movie tracks, colour
by generation, or plot step size, through the filters that exist today.

The sidecar's header block records, per field: status (`tracked`, `split at
gap`, `skipped` with the reason, `failed` with the error), the drift per frame,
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
`ilp` if P0 keeps it), model (`general_2d` default, `ctc`), drift correction
(on), and the frame interval in minutes, prefilled from the timepoint tokens
when they parse as hours. When the tokens show uneven spacing the form says so:
Trackastra links by frame index, so a movie with one long gap links worse
across it. The section is enabled only when the run's target is a remote host;
on a local target it is disabled and says why, and a local run spec that
somehow carries it is refused by the spec, not ignored. Nanowell runs are
excluded in the first version (open question Q2).

### 5.7 Export

GEFF (via `write_to_geff`) and the Cell Tracking Challenge track table
(`man_track.txt` per field) written beside the sidecar on the remote and
fetched with it. Exporting relabelled CTC mask stacks is left out of the first
version: they duplicate the `_labels` images and are large.

## 6. Rows

States: `todo`, `doing`, `done` (with the evidence named), `declined` (with the
reason, here and at the site).

| Row | Item | State | Evidence / notes |
|---|---|---|---|
| P0 | **Gate.** Standalone probe on one real ≤30-minute plate, in an `allwell-cellpose` env on a real host: track the sparsest and the densest field with `greedy` and `ilp`, with and without drift correction; view the result in napari; record link quality, runtime, and peak CPU and GPU memory. Decide from it: is tracking good enough to build, does `ilp` ship, is drift correction needed, do long movies need lazy loading | todo | needs the user's data and host; no app change, no PR |
| A1 | Dry-run the install of `trackastra[ilp]==0.5.3`, `motile==1.0.0` on Python 3.10.14 starting from a real `allwell-cellpose` env; record what pip changes and how much disk it adds (home-directory quotas have broken env creation on clusters before) | todo | |
| A2 | Pin both in `requirements-remote-cellpose.txt`, with reasons, and nothing that installs gurobipy | todo | |
| A3 | `CELLPOSE_REQUIRED_IMPORTS` gains the new modules; `CELLPOSE_IMPORTS` does not; a separate tracking probe in `services/remote_conda.py` | todo | |
| A4 | Bootstrap pre-fetches the weights into `~/.allwell-models/trackastra/`; the step refuses to download | todo | |
| A5 | `--self_test`, run by the bootstrap and reported by the probe | todo | |
| A6 | Rewrite the stale ARCHITECTURE paragraph ("Feature-stack dependencies", which says `requirements-remote.txt` pins trackastra and btrack; it does not) | todo | |
| B1 | Read the label stack from `<well>_out.zip` and the raw nuclear channel from the staged input archive, for both segmenters | todo | |
| B2 | Whole-field drift correction: integer shifts, labels never interpolated, shift recorded | todo | |
| B3 | Link, and map graph nodes back to `nucleus_id`; one model load per batch | todo | |
| B4 | Gap handling, per Q3 | todo | |
| B5 | Lazy stack for long movies, if P0 says it is needed; otherwise `declined` with P0's number | todo | |
| B6 | Remote manifest and `test_pipeline_is_self_sufficient` cover the module | todo | |
| C1 | Sidecar: per-cell columns of §5.3, per-field status, atomic write (after Q1) | todo | |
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
| E1 | Analyze form section, remote-only enablement, run spec refuses it locally | todo | |
| F1 | GEFF and CTC track-table export | todo | |
| G1 | README_WellViewer: turning tracking on, what the host needs, what each column means, what tracking does not do (cross-field, editing) | todo | |
| G2 | ARCHITECTURE: the module, the sidecar and its key, the step, the env rule | todo | |

### How the rows are proved

- B3's mapping, C1's columns and C2's key are pure logic: test them with a
  synthetic `networkx` graph whose node labels are deliberately **not** in
  timepoint or label order, so a mapping that ignores `label` produces
  different ids (CLAUDE.md §7.8 rule 2). Include a division (for
  `parent_track_id`, `root_track_id`, `generation`) and a field with a missing
  timepoint, asserting no track crosses it.
- B2: shift a synthetic stack by known integer offsets and assert the recovered
  shifts exactly, and that the set of label values is unchanged after the
  correction.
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

- **Q1.** Sidecar file joined on load (§5.3) instead of writing the columns into
  the per-cell CSV. Recommended; needs the user's yes.
- **Q2.** Nanowell runs: excluded from tracking in the first version (cells
  confined in nanowells are already followed by the per-nanowell counts, and
  the tile geometry is different). Confirm.
- **Q3.** Fields with a missing timepoint: split the tracks at the gap, or skip
  the field. Recommended: split, and mark the gap in the sidecar.
- **Q4.** Which plate and host to use for P0.

## 8. Later work, not in this tracker

- **Tracking a dataset that was analysed earlier**, without re-segmenting: the
  module already takes directories, so this is a remote job kind that uploads
  or re-uses a dataset's archives and runs only the step.
- A Tracking tab in Review (per-track plots, lineage view, speed and
  displacement, time to division, with the well as the statistical unit).
- Track-quality flags and an exclude filter.
- Importing tracks corrected in TrackMate or Mastodon.

Each gets its own plan.

## Counts

Derived from the rows above: 30 rows, 30 `todo`, 0 `doing`, 0 `done`,
0 `declined`.
