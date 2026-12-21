# M7 — Motile Tracker on a 4-D (t, z, y, x) segmentation, measured headlessly

Date: 2026-12-20. Code read from `/home/user/allwell/.claude/worktrees/m7` (detached at `origin/zstack/pr-next`, `1cbc00c69`).
Nothing committed or pushed. All scratch files are under `/tmp/claude-0/s/965629431244/scratchpad/m7work/`.

## Verdict

**K9 is a round trip (branch A).** Motile Tracker 5.0.1 (the app's `VERIFIED_MOTILE_TRACKER`, `_motile_env.py:24`)
imports a `(3, 5, 64, 64)` int32 label stack and a `(3, 5, 64, 64)` uint16 image with scale `[1, 2.0, 0.65, 0.65]`
(t, z, y, x), holds the 12 sent node ids unchanged, accepts a link cut, a node delete and a brush paint into a new
plane, exports a `tracks.geff` whose nodes carry `z`, and writes back a `(3, 5, 64, 64)` int32 `labels.tif` whose
values are the same node ids. With the app's own `roundtrip_compute` run on that export (and `_sent_shape` extended),
the comparison is right: `1 link removed, 1 cell deleted. Masks: 1 cell redrawn.` The display requirement was met
by `xvfb-run` plus Mesa (see Environment), so "needs a host with a display" no longer applies to M7.

Three things K9 must do beyond the tracker row's branch A text (each measured below):
1. `write_bundle` today **crashes** on a volume with a raw `ValueError`, not a `BundleRefused` (Reproduce).
2. The shipped `read_returned` rejects every 4-D return with `SENTENCE_WRONG_SIZE`, because `_sent_shape` returns
   `(T, Y, X)`.
3. `roundtrip_compute.to_ops` writes a volume's `paint` as one RLE over the flattened `ZYX` stack with no
   `plane_index`; V5's `apply_mask_edits` refuses it (`the shape names no plane, and this frame is a stack of
   planes`). Splitting it into one `paint` per touched plane with `plane_index` applies cleanly and reproduces the
   returned cell exactly. So `_diff_masks` / `to_ops` need a per-plane split, not just `ndim in (2, 3)`.

## Environment

- Scratch venv `m7venv` from `/usr/bin/python3.12` (Python 3.12.3): `pip install motile-tracker==5.0.1` (the README's
  own install line, `README_WellViewer.md:9072`) then `pip install pyqt5` (motile-tracker 5.0.1 does not pull in a Qt
  binding unless `[all]`). Resolved: motile-tracker 5.0.1, **funtracks 2.2.1**, geff 1.4.0.1.3, napari 0.7.1,
  tracksdata 0.1.0rc14, vispy 0.16.2, PyQt5 5.15.11, numpy 2.5.5, tifffile 2026.12.12, zarr 3.4.2. No host refused
  anything (PyPI and Ubuntu's apt mirror both reachable).
- The app side (bundle writing, `roundtrip_compute`) ran in `~/.allwell-test-venv` (numpy 1.24.4, pandas 2.2.3,
  tifffile 2023.9.26), used read-only; nothing installed there. `/root/.allwell-track-venv` was not touched.
- **Offscreen does not work**: `QT_QPA_PLATFORM=offscreen` fails when napari adds the image layer —
  `AttributeError: 'NoneType' object has no attribute 'decode'` in `vispy/gloo/gl/_pyopengl2.py:148`
  (`glGetParameter(GL_EXTENSIONS)`; no GL context). This is the reason `_motile_env` strips `QT_*`.
- **xvfb works** once the xcb/GL system libraries are present. First attempt aborted with
  `Could not load the Qt platform plugin "xcb"` (`libxcb-icccm.so.4: cannot open shared object file`). Installed into
  this container (system apt, not any venv): `libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0
  libxcb-render-util0 libxcb-xinerama0 libxkbcommon-x11-0 libxcb-xkb1 libxcb-shape0 libxcb-xfixes0 libxcb-cursor0
  libgl1-mesa-dri libglx-mesa0 libgl1`. xvfb 2:21.1.12. Every launcher run below is
  `env -u QT_QPA_PLATFORM xvfb-run -a -s "-screen 0 1600x1000x24" m7venv/bin/python <launcher> <bundle> [--self-check]`.

## Reproduce first (shipped code)

`m7work/repro_k11.py`: K11's fixture `build_tracked_dataset(..., wells=("A02",), copies={"A02": 1}, with_images=True,
n_timepoints=3, depth=5, z_step_um=2.0, pixel_size_um=0.65)`, then the shipped `bundle_compute.write_bundle` on
field 001:

```
File ".../bundle_compute.py", line 344, in write_bundle
    nuclear, labels = _scatter(stacks, well_timepoints, edited)
File ".../bundle_compute.py", line 256, in _scatter
    nuclear[index_of[token]] = stacks.images[position]
ValueError: could not broadcast input array from shape (5,64,64) into shape (64,64)
```

An uncaught `ValueError` (not `BundleRefused`), so today the action fails with no sentence on a volume run.

## The synthetic volume

K11's fixture (the real `(T, Z, Y, X)` tracked fixture) rather than a hand-made one, so the bundle came through the
app's own readers (`tracking.read_field_stacks`, `effective_mask.effective_frame`): 3 timepoints × 5 planes × 64 × 64,
field 001 of A02. It holds **4 cells**, not 2 (the fixture's script): cells 1 and 7 move in XY (cell 1 x 8→10→12,
cell 7 y 40→33→26), cells 2 and 8 stay; occupied planes are 1: {0,1,2}, 2: {1,2,3}, 7 and 8: {2,3,4}, constant over
time (no cell moves in Z). 12 nodes, 8 links, `node_id_base` 1,000,000.

## What I changed, in scratch copies only

`m7work/bundle_compute_v2.py` (diff: `m7work/bundle_compute_v2.diff`):
- `_scatter` allocates `(T, *frame_shape)` from the label stack instead of `(T, rows, cols)`.
- A 4-D label stack writes `format_version: 2` plus `shape_vox: [Z, Y, X]`, `axis_names: [t, z, y, x]` and
  `scale: [1.0, z_um, y_um, x_um]`. The scale is **hard-coded** from the fixture (2.0, 0.65, 0.65) through a module
  constant; K9 would take it from the record (`util.acquisition_record.um_per_plane_index`, Q150).
- `_sent_shape` returns `(T, Z, Y, X)` when `shape_vox` is present.

`m7work/motile_launcher_v2.py` (diff: `m7work/motile_launcher_v2.diff`):
- `SUPPORTED_BUNDLE_FORMAT = 2`.
- `viewer.add_image(nuclear, scale=scale)` and `import_from_geff(..., scale=scale)` when the manifest has a scale.
  funtracks 2.2.1's `import_from_geff(directory, node_name_map, segmentation_path, scale, ...)` takes `scale`
  per axis **including time**; `ndim` is read from the segmentation, so no other argument is needed for 3-D.
- Instrumentation only: `m7_import.json` / `m7_layers.json` (what the editor holds), and an `M7_EDITS=1` mode that
  makes three edits through the editor's own API and presses *Send back*.

## Runs and results

| Run | Launcher | Bundle | Exit | Result |
|---|---|---|---|---|
| baseline | shipped | 2-D, format 1 | 0 | `self-check ok: nodes 12, links sent 8, links returned 7` |
| A1 | shipped | 4-D, format 2 | 2 | `bundle BundleError: the bundle is format 2, newer than this script reads (1)` |
| A2 | shipped | 4-D relabelled format 1, no scale | 0 | `self-check ok: nodes 12, links sent 8, links returned 7` |
| B | v2 | 4-D, format 2, scale | 0 | `self-check ok: nodes 12, links sent 8, links returned 7` |
| C | v2, `M7_EDITS=1` | 4-D, format 2, scale | 0 | cut, delete and 3-D paint all exported |

So even the **unchanged** launcher handles a 4-D stack (A2): the self-check's frame-by-frame decode
(`decode_labels(labels[t], base)` against the sent frame) passed on ZYX frames. The only 3-D gaps in the launcher are
the format gate and the scale.

**Run B, what the editor held** (`bB/m7_import.json`, `bB/m7_layers.json`):
- `Tracks.ndim` 4, `Tracks.scale` `[1.0, 2.0, 0.65, 0.65]`, segmentation `(3, 5, 64, 64)`.
- Node ids exactly the sent ones: `[1, 2, 7, 8, 1000001, 1000002, 1000007, 1000008, 2000001, 2000002, 2000007, 2000008]`.
- Positions computed from the masks in µm, z included: node 1 `(2.0, 5.2, 5.2)` = planes {0,1,2} centre 1 × 2.0, and
  (8, 8) × 0.65; node 7 at t1 `(6.0, 21.45, 26.0)` = y 33 × 0.65.
- Layers: `nuclear` Image scale `[1, 2, 0.65, 0.65]`; `_seg` TrackLabels scale `[1, 2, 0.65, 0.65]`; `_tracks`
  TrackGraph and `_points` TrackPoints scale `[1, 1, 1, 1]`, ndim 4 (their data are already in µm). Not checked by eye:
  no screenshot was taken, so whether the points visibly sit on the cells is inferred from the numbers, not seen.

**The export** (`bB/returned/export/tracks.geff`, read with `geff.read`):
- Node props `t, z, y, x, seg_id, bbox (6 values for 3-D), mask (3, 5, 5), tracklet_id, lineage_id, solution`;
  `z` kept, in µm (node 1 `z: 2.0`). Axes `t, z, y, x` with `scale: None` on each axis; the voxel scale is recorded
  instead in `extra.tracksdata.scale: [2.0, 0.65, 0.65]` (spatial only) with `segmentation_shape [3, 5, 64, 64]`.
- Without a scale (A2) z is in voxels (node 1 `z: 1.0`).
- `returned/labels.tif` `(3, 5, 64, 64)` int32, values the node ids (`t1: 1000001, 1000002, 1000007, 1000008`);
  `done.json` versions `motile-tracker 5.0.1, funtracks 2.2.1, geff 1.4.0.1.3, napari 0.7.1`.

**Run C, edits** (`bC/m7_edits.json`): `UserDeleteEdge(tracks, (1, 1000001))`; `UserDeleteNode(tracks, 2000008)`;
and a brush paint the way the brush does it — the TrackLabels layer's `mode = "paint"`, `selected_label = 1000002`,
`data_setitem(idx, 1000002)` with 25 voxels of cell 2's footprint on plane 4 (it held planes 1–3). The layer's
`_on_paint` turned it into `UserUpdateSegmentation`; the node's z moved 4.0 → 5.0 µm (planes 1–4). Writing straight
into `tracks.segmentation` is refused (`TypeError: 'GraphArrayView' object does not support item assignment`), so
the layer path is the one to use. Returned `links.csv` has 11 nodes, `1000001` parentless, no `2000008`. The deleted
node's pixels stay in the returned labels (t2 values still include 2000008), which `roundtrip_compute` already
treats as a track `delete`.

**`roundtrip_compute` on the export** (`m7work/compare.py`, test venv):

| Bundle | `bundle_compute` | Result |
|---|---|---|
| 2-D baseline | shipped | `A02 · field 001: 1 link removed.`; op `cut ['001','00h30m',1]` |
| B (4-D) | shipped | rejected: `The returned label stack has a different size from the one that was sent and was not read.` |
| B (4-D) | v2 | `1 link removed.`; op `cut ['001','00h30m',1]` (same as 2-D) |
| C (4-D) | shipped | rejected: the same sentence |
| C (4-D) | v2 | `1 link removed, 1 cell deleted. Masks: 1 cell redrawn.`; ops `paint (001, 00h30m, 2)`, `delete ['001','01h00m',8]`, `cut ['001','00h30m',1]` |

`_diff_masks` needed no change to compare ZYX frames: it never assumes 2-D except through what it hands `to_ops`. The
`paint`'s RLE covers 100 voxels on planes [1, 2, 3, 4] with flat indices up to 18,063 (a 64 × 64 frame has 4,096):
`mask_edits.decode_rle(rle, (64, 64))` returns `None`, and `apply_mask_edits(sent[1], [paint])` reports it
not applicable — `the shape names no plane, and this frame is a stack of planes` (REASON_NO_PLANE). Four
per-plane paints (`plane_index` 1–4, each page's own RLE) applied, and the cell afterwards equals the returned cell
voxel for voxel (`np.array_equal` True).

## What K9 still has to settle (not measured here)

- **Scale on an uneven cut.** napari/funtracks take one Z scale; an uneven cut has no single step (the record states
  none, K5/Q150). Either send no Z scale there (A2 shows that works, in voxel units) or refuse; a user decision.
- **funtracks drift.** `motile-tracker==5.0.1` allows `funtracks>=2,<3`; today it resolved to 2.2.1. Which funtracks
  the 2-D round trip was first verified with is not recorded; `done.json` records it per session.
- The 3-D paint was driven through the layer's API, not with a mouse; a real brush stroke goes through the same
  `data_setitem` → paint event → `_on_paint`, but painting in Motile's 3-D view by hand was not tried.
- Cells moving in Z were not in the fixture (only the paint moved one in Z).

## Files

- `m7work/repro_k11.py`, `m7work/make_bundle.py`, `m7work/compare.py` — the scripts.
- `m7work/bundle_compute_v2.py` / `.diff`, `m7work/motile_launcher_v2.py` / `.diff` — the scratch changes.
- `m7work/b2d_orig`, `bA1`, `bA2`, `bB`, `bC` (+ `.log`) — each run's bundle, return and log.
- `pip_install.log`, `apt.log` — the installs.
