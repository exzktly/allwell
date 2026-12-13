"""Per-cell intensity statistics over a label image of any dimension, and the whole-volume rows built on them (Qt-free).

The per-channel sum, mean, maximum, minimum and standard deviation that ``process_microscopy._quantify_image_group``
writes for a 2-D label image are computed here by :func:`cell_intensity_stats` and written into a record by
:func:`add_intensity_columns`, so the 2-D path and :func:`quantify_volume` share one definition of a cell's intensity:
the statistics run over every voxel a label covers, and ``scipy.ndimage`` does not care whether the label image has two
axes or three.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi


def cell_intensity_stats(labels: np.ndarray, ids: np.ndarray, images, tokens):
    """``(count, stats)`` for the cells *ids* of *labels*: how many pixels (voxels) each covers, and for each image its
    ``(total, mean, max, min, std, prefix)`` per cell, the prefix being the lower-cased channel token.

    ``scipy.ndimage``'s centered statistics (``standard_deviation`` / ``variance``) internally compute ``sums / counts``
    over the *full* label histogram — every integer from 0 to ``labels.max()`` — before selecting the ``index`` entries
    (scipy ``_measurements.py:646``). The seeded-watershed method routinely emits *non-contiguous* label ids (a marker
    whose basin lands entirely outside the cytoplasm mask leaves a gap), so those gap ids have a zero count and scipy hits
    0/0 and logs a stream of "invalid value encountered in divide" RuntimeWarnings. The per-cell results for the ids
    passed in are unaffected (they always have count >= 1), so this is pure log noise; just the numpy FP flags are
    silenced around the measurement calls rather than relabelling, which would renumber every cell's ``nucleus_id``.
    """
    count = ndi.sum(np.ones_like(labels, dtype=np.float32), labels=labels, index=ids)
    stats: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, str]] = []
    with np.errstate(invalid="ignore", divide="ignore"):
        for image, token in zip(images, tokens):
            stats.append((
                ndi.sum(image, labels=labels, index=ids),
                ndi.mean(image, labels=labels, index=ids),
                ndi.maximum(image, labels=labels, index=ids),
                ndi.minimum(image, labels=labels, index=ids),
                ndi.standard_deviation(image, labels=labels, index=ids),
                token.lower(),
            ))
    return count, stats


def add_intensity_columns(record: dict, i: int, stats) -> None:
    """Write the *i*-th cell's ``<token>_total_intensity`` … ``<token>_std_intensity`` from :func:`cell_intensity_stats`."""
    for total, mean, maxv, minv, stdv, prefix in stats:
        record[f"{prefix}_total_intensity"] = float(total[i])
        record[f"{prefix}_mean_intensity"] = float(mean[i])
        record[f"{prefix}_max_intensity"] = float(maxv[i])
        record[f"{prefix}_min_intensity"] = float(minv[i])
        record[f"{prefix}_std_intensity"] = float(stdv[i])


def quantify_volume(labels: np.ndarray, fluor_stacks, fluor_tokens, *, meta: dict) -> list[dict]:
    """One record per 3-D cell of *labels* (``ZYX``): *meta* (well, fov, timepoint …), ``nucleus_id`` and each channel's
    intensity columns, computed over every voxel of the cell (*fluor_stacks* are ``ZYX`` like *labels*).

    **Intensity columns only.** No shape, region, border or focus column is written: ``regionprops_table`` raises
    ``NotImplementedError`` for ``perimeter``, ``eccentricity`` and ``orientation`` on three axes,
    ``labels_touching_border`` answers "touches nothing" for a 3-D image, and the edge-focus measure reads a 2-D outline.
    Those columns are tracker row V3's. A volume row therefore has no ``area_px`` either: its voxel count is V3's
    ``volume_vox``.
    """
    ids = np.asarray(np.unique(labels), dtype=np.int32)
    ids = ids[ids != 0]
    _, stats = cell_intensity_stats(labels, ids, fluor_stacks, fluor_tokens)
    records: list[dict] = []
    for i, nid in enumerate(ids):
        record: dict = {**meta, "nucleus_id": int(nid)}
        add_intensity_columns(record, i, stats)
        records.append(record)
    return records
