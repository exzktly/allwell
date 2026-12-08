# Single-cell tracking on remote hosts — the rows owed on a real host

This is a tracker in the sense of CLAUDE.md §6.1. Cell tracking is built: the
pipeline step, the remote run, the Analyze form, the Tracking page and its
viewer, the Motile Tracker round trip, the Datasets tools, removability, and
the documents (`_Docs/Markdowns/ARCHITECTURE.md` §6.2m and the manual's
*Cell tracking* section describe it as it is). Every row that could be closed
in a container is closed. What is left needs things no container here has: a
remote host with a GPU and a bootstrapped `allwell-cellpose` env, one real
plate, and a desktop with a display and Motile Tracker installed.

The full plan these rows came from (the design, the measurements, the
decisions and every closed row with its evidence) is this file as it stood in
the parent of the commit that cut it down to these rows:
`git log --follow -- _Docs/Markdowns/CELL_TRACKING_TRACKER.md`. References
below to sections such as §3, §5.8, §9.2 or rows such as B5 and B8 are to that
version.

The pull request that closes the last row deletes this file and says so in its
body. Counts are derived from the rows at the end; no total is typed anywhere.

---

## 1. Rows

States: `todo`, `doing`, `done` (with the evidence named), `declined` (with the
reason, here and at the site).

| Row | Item | State | Evidence / notes |
|---|---|---|---|
| P1 | On the first real tracked run on a host: GPU time and peak GPU memory per tile and per field at the user's own densities, the real cells-per-field figure (decision 10 is an assumption), and a look at the links on All-Well's own masks. May raise B5's threshold. Does not gate the build | todo | needs a host with a GPU and one real plate |
| A1 | Install `trackastra[ilp]==0.5.3`, `motile==0.4.0` on top of a real `allwell-cellpose` env (Python 3.10.14, conda's scipy and scikit-image already in place); record what pip changes | todo | from an empty env it adds about 300 MB (§3); needs a host |
| L4 | The launcher script that runs inside Motile Tracker's environment, and its `--self-check` | doing | `tests/test_tracking_launcher.py` (12 cases: `test_graph_rows_adds_the_division_and_the_link_that_skips_a_timepoint`, `test_returned_rows_gives_a_root_an_empty_parent_and_a_two_parent_node_two_rows`, exit 2 for no bundle and for format 2, exit 3 with stage `import`, the AST import guard, no `"pos"`); each Break it edit seen to fail its test. **Not run:** the window and `--self-check` (no `motile-tracker` and no display with OpenGL in this container): the recorded run on a host that has them is still owed, and the calls rest on §3's scratch launcher. A failed export keeps the window open with the error shown (a napari notification) and `launcher_error.json` written, so the person's edits are not lost and they can try again or close; closing after a failure exits 1. `done` waits for the recorded `--self-check` run on a host with `motile-tracker`, per the row's spec |

## 2. The decisions these rows rest on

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

What the scratch install of the plan's §3 measured, which A1 replaces with a
real host's figures:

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

## 3. What A1 has to confirm

These are the places in the code's specification marked **to confirm in A1**,
copied as they stood:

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

*One layout rule.* The weights root is one folder; each model's weights are
in the sub-folder named after the model; `download_dir` is **always the
root**, in the fetch and in linking alike. That Trackastra puts a model in
`<download_dir>/<model name>` and skips the download when that folder
exists is what §3 measured as "the download is skipped when the model's
folder already exists"; the folder's exact name is **to confirm in A1**,
and if it differs A1 changes `weights_path` alone.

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

Trackastra cannot be imported in any lane here. So the step is small
functions that take arrays, tables or paths, each tested without
Trackastra, and one function, `link_stack`, that calls it. Nothing below
about Trackastra's behaviour goes beyond what §3 measured; each further
assumption is marked **to confirm in A1**. Test file:
`tests/test_track_step.py`, fast lane, in no roster of `tests/_lanes.py`.
`networkx` reaches the test environment only as a dependency of
scikit-image, so a test that builds a graph starts with
`pytest.importorskip("networkx")`.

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

## 4. Row specifications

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

## Counts

Derived from the rows of §1: 3 rows, 2 `todo`, 1 `doing`, 0 `done`,
0 `declined`.
