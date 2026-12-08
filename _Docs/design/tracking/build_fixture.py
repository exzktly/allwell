"""Build ``fixture.npz``, the reduced data the Tracking page mockups are drawn from.

This is a record of where the fixture came from, not something a render needs: ``render_mockups.py`` reads
only the committed ``fixture.npz``. The inputs are one field of the Cell Tracking Challenge's public
``Fluo-N2DL-HeLa`` sequence 02 (92 frames at 30 minutes, 0.645 µm per pixel, 700 x 1100 px) and the per-cell
table the tracking plan's prototype made from it with Trackastra's ``greedy`` linking (columns ``t``,
``nucleus_id``, ``prev_nucleus_id``, ``y``, ``x``, ``mean_int``, ``area_px``)::

    python build_fixture.py cells.csv <dir of t###.tif> <dir of man_seg###.tif> fixture.npz

Needs numpy, pandas, tifffile and scipy. What it keeps, so the file stays small:

* every cell's position and mean intensity, sorted by track and timepoint and stored as differences;
* one row per track: parent, root, generation, span, fate, path and net distance;
* the crops of one track (``FOCUS``), cut to one window and one display range, with the cell's outline, and the
  crop of its parent's last frame and of each daughter's first frame.

Wells do not exist in the source: it is one field. The fixture deals whole lineages out to nine made-up wells
(seeded), and ``render_mockups.py`` scales three of every nine as a second and a third sample group.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import tifffile
from scipy import ndimage as ndi

FOCUS = 224                 # born at frame 12, divides after frame 38; its lineage (root 44) has eleven tracks
N_WELLS = 9
CAMERA_OFFSET = 32768       # the sequence's intensities sit on this offset
EDGE_PX = 15
PAD_PX = 10
FATES = ("divided", "present at end", "left the field", "lost")


def derive(cells: pd.DataFrame) -> pd.DataFrame:
    """Track, parent, root and generation for every cell, from each cell's link to the frame before."""
    c = cells.sort_values(["t", "nucleus_id"]).reset_index(drop=True)
    key = {(t, n): i for i, (t, n) in enumerate(zip(c.t, c.nucleus_id))}
    prev = np.array([key.get((t - 1, int(p)), -1) if p == p else -1 for t, p in zip(c.t, c.prev_nucleus_id)])
    n_child = np.bincount(prev[prev >= 0], minlength=len(c))
    track = np.zeros(len(c), int)
    parent = np.zeros(len(c), int)
    root = np.zeros(len(c), int)
    gen = np.zeros(len(c), int)
    nxt = 1
    for i in range(len(c)):
        p = prev[i]
        if p >= 0 and n_child[p] == 1:
            track[i], parent[i], root[i], gen[i] = track[p], parent[p], root[p], gen[p]
            continue
        track[i] = nxt
        nxt += 1
        if p >= 0:
            parent[i], root[i], gen[i] = track[p], root[p], gen[p] + 1
        else:
            root[i] = track[i]
    c["track"], c["parent"], c["root"], c["gen"] = track, parent, root, gen
    return c


def track_table(c: pd.DataFrame, n_frames: int, shape: tuple[int, int]) -> pd.DataFrame:
    g = c.groupby("track", sort=True)
    s = g.agg(start=("t", "min"), end=("t", "max"), parent=("parent", "first"), root=("root", "first"),
              gen=("gen", "first"), y_last=("y", "last"), x_last=("x", "last"),
              y_first=("y", "first"), x_first=("x", "first")).reset_index()
    kids = s.groupby("parent").size()
    n_kids = s.track.map(kids).fillna(0)
    h, w = shape
    near = ((s.y_last < EDGE_PX) | (s.x_last < EDGE_PX) | (s.y_last > h - EDGE_PX) | (s.x_last > w - EDGE_PX))
    s["fate"] = np.select([n_kids >= 2, s.end == n_frames - 1, near], [0, 1, 2], 3)
    step = np.hypot(g.y.diff(), g.x.diff())
    s["path"] = step.groupby(c.track).sum().reindex(s.track).to_numpy()
    s["net"] = np.hypot(s.y_last - s.y_first, s.x_last - s.x_first)
    return s


def crop(frame: np.ndarray, cy: float, cx: float, half: int) -> np.ndarray:
    """A (2*half) square of *frame* centred on (cy, cx); outside the field is zero."""
    out = np.zeros((2 * half, 2 * half), frame.dtype)
    y0, x0 = int(round(cy)) - half, int(round(cx)) - half
    ys, xs = max(y0, 0), max(x0, 0)
    ye, xe = min(y0 + 2 * half, frame.shape[0]), min(x0 + 2 * half, frame.shape[1])
    out[ys - y0:ye - y0, xs - x0:xe - x0] = frame[ys:ye, xs:xe]
    return out


def main(cells_csv: str, frames_dir: str, masks_dir: str, out: str) -> None:
    c = derive(pd.read_csv(cells_csv)).sort_values(["track", "t"]).reset_index(drop=True)
    first = tifffile.imread(sorted(Path(frames_dir).glob("t*.tif"))[0])
    n_frames = int(c.t.max()) + 1
    s = track_table(c, n_frames, first.shape)

    rng = np.random.default_rng(7)
    roots = np.sort(s.root.unique())
    well_of_root = dict(zip(roots, rng.integers(0, N_WELLS, len(roots))))
    well_of_root[int(s.loc[s.track == FOCUS, "root"].iloc[0])] = 0
    s["well"] = s.root.map(well_of_root)

    def frame(t: int) -> np.ndarray:
        return tifffile.imread(Path(frames_dir) / f"t{t:03d}.tif")

    def mask(t: int) -> np.ndarray:
        return tifffile.imread(Path(masks_dir) / f"man_seg{t:03d}.tif")

    rows = c[c.track == FOCUS]
    half = 0
    for t, nid in zip(rows.t, rows.nucleus_id):
        ys, xs = np.nonzero(mask(t) == nid)
        half = max(half, (ys.max() - ys.min() + 1) // 2 + PAD_PX, (xs.max() - xs.min() + 1) // 2 + PAD_PX)

    def cut(t: int, nid: int, y: float, x: float) -> tuple[np.ndarray, np.ndarray]:
        cell = crop(mask(t), y, x, half) == nid
        return crop(frame(t), y, x, half), cell & ~ndi.binary_erosion(cell)

    raw, outline = zip(*(cut(t, n, y, x) for t, n, y, x in zip(rows.t, rows.nucleus_id, rows.y, rows.x)))
    raw = np.stack(raw).astype(np.float32)
    lo, hi = np.percentile(raw[raw > 0], [1.0, 99.9])

    def to8(a: np.ndarray) -> np.ndarray:
        return (np.clip((a - lo) / (hi - lo), 0, 1) * 255).astype(np.uint8)

    kin_ids, kin_raw, kin_outline = [], [], []
    me = s[s.track == FOCUS].iloc[0]
    relatives = [(int(me.parent), "last")] + [(int(k), "first") for k in s.track[s.parent == FOCUS]]
    for track, which in relatives:
        r = c[c.track == track].iloc[-1 if which == "last" else 0]
        img, line = cut(int(r.t), int(r.nucleus_id), r.y, r.x)
        kin_ids.append(track)
        kin_raw.append(to8(img.astype(np.float32)))
        kin_outline.append(line)

    np.savez_compressed(
        out,
        d_y=np.diff(np.round(c.y * 4), prepend=0).astype(np.int16),          # quarter pixels, as differences
        d_x=np.diff(np.round(c.x * 4), prepend=0).astype(np.int16),
        d_int=np.diff(np.round(c.mean_int - CAMERA_OFFSET), prepend=0).astype(np.int16),
        t_id=s.track.to_numpy(np.uint16), t_parent=s.parent.to_numpy(np.uint16),
        t_root=s.root.to_numpy(np.uint16), t_gen=s.gen.to_numpy(np.uint8),
        t_start=s.start.to_numpy(np.uint8), t_end=s.end.to_numpy(np.uint8),
        t_fate=s.fate.to_numpy(np.uint8), t_well=s.well.to_numpy(np.uint8),
        t_path=s.path.to_numpy(np.float32), t_net=s.net.to_numpy(np.float32),
        v_frames=to8(raw), v_outline=np.packbits(np.stack(outline)), v_shape=np.array(raw.shape),
        v_range=np.array([lo - CAMERA_OFFSET, hi - CAMERA_OFFSET], np.float32),
        k_ids=np.array(kin_ids, np.uint16), k_frames=np.stack(kin_raw), k_outline=np.packbits(np.stack(kin_outline)),
        meta=np.array([n_frames, first.shape[0], first.shape[1], FOCUS]),
    )
    print(f"{out}: {Path(out).stat().st_size / 1024:.0f} KB, window {2 * half} px, range {lo:.0f}-{hi:.0f}")


if __name__ == "__main__":
    main(*sys.argv[1:5])
