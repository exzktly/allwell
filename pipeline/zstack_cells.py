"""Per-cell geometry of a ``ZYX`` label image: footprints, voxel-mean centroids, Z extent and the centre plane (Qt-free).

A whole-volume run's cells are 3-D objects, and everything about where one sits and how much of the frame it covers is
asked of the same few facts, so they are answered here once and imported by the measurement (``pipeline.zstack_quantify``)
and, in later rows, by Review's tiles and masks and by tracking:

* the **footprint** of a cell is the set of XY pixels any of its planes covers, kept with its bounding slices
  (:func:`cell_footprints`). Footprints of different cells overlap in projection (two nuclei stacked in Z), so no 2-D label
  image can hold them all; whatever is measured "as seen from above" is measured per cell, on its own crop.
* the **centroid** is the mean of the cell's voxel coordinates (:func:`cell_centroids_3d`), not the footprint's centroid:
  a cell leaning in Z has its mass elsewhere.
* the **centre plane** is that centroid's Z rounded half up on the *measured* axis (:func:`measured_centre_plane`), and its
  stored page (:func:`cell_centre_plane`). The plane a tile shows is the plane the cell's focus was measured on because both
  ask this one rule.

Planes are positions on the **measured** axis (0 .. n-1 of the label stack) unless a function says it takes or returns stored
pages or acquisition indices; ``pages[k]`` is the stored page and ``indices[k]`` the acquisition index of measured plane ``k``.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from scipy import ndimage as ndi


def cell_footprints(labels: np.ndarray) -> dict[int, tuple[slice, slice, np.ndarray]]:
    """``{cell id: (y slice, x slice, footprint)}`` for each label of a ``ZYX`` image: the cell's YX bounding box and the
    boolean footprint inside it, ``(labels[:, y, x] == id).any(axis=0)``, found with one ``scipy.ndimage.find_objects``.

    Cost, measured on 1,500 cells (discs 20 px across, three planes deep) in an 11 x 2048 x 2048 ``int32`` label stack: 0.44 s
    for this function; the whole of ``quantify_volume`` over the same stack (footprint shapes, region areas, centre-plane
    focus, intensities) took 18.5 s, of which the per-cell ``regionprops_table`` and ``edge_focus`` reads are most.
    ``tests/test_zstack_volume_measure.py`` re-measures the footprint step.
    """
    out: dict[int, tuple[slice, slice, np.ndarray]] = {}
    for i, sl in enumerate(ndi.find_objects(labels), start=1):
        if sl is None:
            continue
        out[i] = (sl[1], sl[2], (labels[sl] == i).any(axis=0))
    return out


def footprint_outlines(labels: np.ndarray) -> np.ndarray:
    """The union, over every cell of a ``ZYX`` *labels*, of the outer boundary of that cell's **footprint**, as a boolean ``YX``
    image: two cells stacked in Z whose footprints overlap are both outlined, which the boundaries of the maximum-projected
    labels (one id per pixel) would not give. Each boundary is found on the cell's own crop (:func:`cell_footprints`), padded by
    one pixel because ``mode="outer"`` draws outside the footprint, and OR-ed into the frame."""
    from skimage.segmentation import find_boundaries

    height, width = labels.shape[1:]
    outline = np.zeros((height, width), dtype=bool)
    for ys, xs, footprint in cell_footprints(labels).values():
        y0, y1, x0, x1 = max(ys.start - 1, 0), min(ys.stop + 1, height), max(xs.start - 1, 0), min(xs.stop + 1, width)
        padded = np.zeros((y1 - y0, x1 - x0), dtype=bool)
        padded[ys.start - y0:ys.stop - y0, xs.start - x0:xs.stop - x0] = footprint
        outline[y0:y1, x0:x1] |= find_boundaries(padded, mode="outer")
    return outline


def footprint_union(labels: np.ndarray) -> np.ndarray:
    """The XY pixels any plane of any cell covers, as a boolean ``YX`` image."""
    return (np.asarray(labels) > 0).any(axis=0)


def _voxels_of(labels: np.ndarray, ids: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """``(z, y, x, row)`` of every voxel of *labels* that belongs to one of *ids* (sorted, as ``np.unique`` gives), ``row`` being
    the voxel's index into *ids*. The one place that maps voxels to rows: a label that is not in *ids* belongs to no row, because
    without the membership test a subset of the stack's labels sends the others past the last row (or onto a neighbour's) and
    the per-cell numbers are wrong or the call raises."""
    z, y, x = np.nonzero(labels)
    found = labels[z, y, x]
    row = np.searchsorted(ids, found)
    ours = (row < len(ids)) & (ids[np.minimum(row, len(ids) - 1)] == found)
    return z[ours], y[ours], x[ours], row[ours]


def cell_centroids_3d(labels: np.ndarray, ids: np.ndarray) -> np.ndarray:
    """``(len(ids), 3)`` float64: each cell's voxel-mean ``(z, y, x)``, row ``i`` for ``ids[i]`` (*ids* sorted, as ``np.unique``
    gives; the other cells of *labels* are left out, and an id with no voxel is NaN). ``z`` is on the measured axis."""
    ids = np.asarray(ids)
    out = np.full((len(ids), 3), np.nan)
    if len(ids) == 0:
        return out
    z, y, x, row = _voxels_of(labels, ids)
    counts = np.bincount(row, minlength=len(ids))
    for axis, coordinate in enumerate((z, y, x)):
        out[:, axis] = np.bincount(row, weights=coordinate, minlength=len(ids)) / np.maximum(counts, 1)
    out[counts == 0] = np.nan                # no voxel is no position, not position 0
    return out


def z_extents(labels: np.ndarray, ids: np.ndarray) -> np.ndarray:
    """How many measured planes each of *ids* occupies: planes holding at least one of its voxels, which is not the span
    between its first and last plane when a cell has a gap. An id with no voxel occupies 0 planes."""
    ids = np.asarray(ids)
    counts = np.zeros(len(ids), dtype=np.int64)
    if len(ids) == 0:
        return counts
    z, _y, _x, row = _voxels_of(labels, ids)
    pairs = np.unique(row.astype(np.int64) * max(len(labels), 1) + z)         # one entry per (cell, plane) it occupies
    return np.bincount(pairs // max(len(labels), 1), minlength=len(ids)).astype(np.int64)


def measured_centre_plane(z_mean: float) -> int:
    """The measured plane a cell whose voxel-mean Z is *z_mean* is centred on: the mean rounded half up (1.5 -> 2), because
    ``round`` would send 0.5 and 2.5 to the even neighbour and the plane would then depend on the cell's parity."""
    return int(np.floor(z_mean + 0.5))


def cell_centre_plane(labels_stack: np.ndarray, label: int, plane_indices: Sequence[int]) -> int:
    """The plane cell *label* is centred on: its voxel-mean Z on the measured axis (:func:`measured_centre_plane`) mapped through
    *plane_indices*, the number each measured plane goes by (the acquisition plane index the stacks a run writes are tagged with,
    or a stored page when that is what the caller passes). The one rule Review's tiles and the per-cell focus of a volume run
    share."""
    z_mean = float(cell_centroids_3d(labels_stack, np.array([label]))[0, 0])
    if np.isnan(z_mean):
        raise ValueError(f"Label {label} is not in this stack.")
    return int(plane_indices[measured_centre_plane(z_mean)])


def cell_centre_planes(labels_stack: np.ndarray, plane_indices: Sequence[int]) -> dict[int, int]:
    """:func:`cell_centre_plane` of **every** cell of *labels_stack*, ``{label: plane}``, from one pass over the voxels. A caller
    that asks about many cells of one field (a page of tiles) takes this, since the per-cell function reads the whole stack
    each call."""
    ids = np.unique(labels_stack[labels_stack > 0])        # the labelled voxels only: sorting every voxel of the stack takes seconds
    z_means = cell_centroids_3d(labels_stack, ids)[:, 0]
    return {int(i): int(plane_indices[measured_centre_plane(float(z))]) for i, z in zip(ids, z_means)}


def acquisition_position(labels: np.ndarray, ids: np.ndarray, indices: Sequence[int]) -> np.ndarray:
    """Each of *ids*' voxel-mean Z on the **acquisition** plane axis: the mean of ``indices[z]`` over the cell's voxels, where
    ``indices`` holds the acquisition index of each measured plane. With a stride, or a cut dataset whose stored pages are
    acquisition planes ``[0, 2, 4, 6, 8]``, a cell evenly on measured planes 1 and 2 (indices 2 and 4) is at index 3, not 1.5;
    on an uneven cut ``[1, 2, 5]`` a cell evenly on all three is at 2.667 (a linear map of the measured-axis mean would give
    2.0). An uncut, unstrided run has ``indices == range(n)`` and is the plain voxel-mean Z. This is the axis the stacks a run
    writes are tagged with (``pipeline.zstack.read_plane_indices``), so a cell's CSV Z index and its plane in the label stack
    are the same number."""
    ids = np.asarray(ids)
    out = np.full(len(ids), np.nan)
    if len(ids) == 0:
        return out
    z, _y, _x, row = _voxels_of(labels, ids)
    counts = np.bincount(row, minlength=len(ids))
    acquired = np.asarray(indices, dtype=np.float64)[z]
    out = np.bincount(row, weights=acquired, minlength=len(ids)) / np.maximum(counts, 1)
    out[counts == 0] = np.nan                # an id with no voxel has no position, not index 0
    return out
