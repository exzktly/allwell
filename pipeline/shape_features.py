"""pipeline.shape_features — shared, Qt-free catalog of per-cell shape features.

Single source of truth for the optional morphology features the pipeline can
emit per cell and that the Review GUI surfaces in the channel dropdowns.
Imported by BOTH ``process_microscopy.py`` (to compute / emit) and
``review`` (to detect / label) so the two sides cannot drift — the same
role ``pipeline.auto_threshold`` and ``util.well_token`` play (shared Qt-free
``core`` modules importable by the headless pipeline).

Design notes
------------
* Per-cell shape columns are emitted with a ``shape_`` prefix and are
  **channel-independent** (they describe the segmentation mask, not a
  fluorescence channel), so they do NOT follow the ``<channel>_<metric>``
  convention used by intensity / smFISH columns.
* ``centroid_row`` / ``centroid_col`` are in :data:`ALWAYS_ON_KEYS`: the pipeline
  emits them regardless of the user's selection because they are the per-cell
  positions the cell-tracking feature links across timepoints.
* This module is pure data + tiny helpers. It does **not** import skimage,
  numpy, pandas, or Qt at module load — the actual ``regionprops`` computation
  lives in the pipeline, keyed off :func:`regionprops_properties`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

COLUMN_PREFIX = "shape_"


@dataclass(frozen=True)
class ShapeFeature:
    """One selectable morphology feature.

    key        selection token (Analyze chip / ``--shape_features`` value),
               e.g. ``"eccentricity"``.
    column     emitted CSV column, e.g. ``"shape_eccentricity"``.
    label      friendly dropdown label, e.g. ``"Eccentricity"``.
    regionprop ``skimage.measure.regionprops`` base property required to derive
               this feature (``""`` for purely-derived features).
    kind       value family — ``"ratio"`` / ``"length_px"`` / ``"area_px"`` /
               ``"angle_rad"`` / ``"coord"`` — for axis labelling and so the GUI
               knows a shape metric has no gating threshold.
    derived    True when computed from other props rather than read directly
               (e.g. circularity = 4*pi*area / perimeter**2).
    """

    key: str
    column: str
    label: str
    regionprop: str
    kind: str
    derived: bool = False


# Emitted unconditionally (not user-selectable).
#   centroids — required by cell tracking (cross-timepoint linking);
#   circularity — always available so the Segmentation tab's QC debris gate can
#                 filter on it without depending on a per-run feature selection.
ALWAYS_ON_KEYS: tuple[str, ...] = ("centroid_row", "centroid_col", "circularity")

#: The keys of the columns only a whole-volume run writes, always on there and never offered in the 2-D selector.
#: ``volume`` / ``volume_vox`` are alternatives (the volume in µm³ when the voxel's size is known, else its voxel count,
#: never both and never a zero for "unknown"), as are ``centroid_z`` / ``centroid_z_index`` (the Z position in µm when the
#: Z step is known, else in planes).
VOLUME_KEYS: tuple[str, ...] = ("volume", "volume_vox", "centroid_z", "centroid_z_index", "z_extent")


_FEATURES: tuple[ShapeFeature, ...] = (
    ShapeFeature("area",              "shape_area",              "Area",              "area",              "area_px"),
    ShapeFeature("perimeter",         "shape_perimeter",         "Perimeter",         "perimeter",         "length_px"),
    ShapeFeature("eccentricity",      "shape_eccentricity",      "Eccentricity",      "eccentricity",      "ratio"),
    ShapeFeature("solidity",          "shape_solidity",          "Solidity",          "solidity",          "ratio"),
    ShapeFeature("extent",            "shape_extent",            "Extent",            "extent",            "ratio"),
    ShapeFeature("major_axis_length", "shape_major_axis_length", "Major Axis Length", "major_axis_length", "length_px"),
    ShapeFeature("minor_axis_length", "shape_minor_axis_length", "Minor Axis Length", "minor_axis_length", "length_px"),
    ShapeFeature("orientation",       "shape_orientation",       "Orientation",       "orientation",       "angle_rad"),
    # Derived: 4*pi*area / perimeter**2 (1.0 = perfect circle).
    ShapeFeature("circularity",       "shape_circularity",       "Circularity",       "",                  "ratio", True),
    # Always-on (centroid maps to two scalar columns).
    ShapeFeature("centroid_row",      "shape_centroid_row",      "Centroid (row)",    "centroid",          "coord"),
    ShapeFeature("centroid_col",      "shape_centroid_col",      "Centroid (col)",    "centroid",          "coord"),
    # The whole-volume columns (see VOLUME_KEYS): not regionprops properties, so no ``regionprop``; the volume path writes
    # them from the cells' voxels (``pipeline.zstack_quantify``). They carry no ``shape_`` prefix (their names were chosen
    # for the whole-volume dataset), which :func:`is_shape_column` therefore answers by membership.
    ShapeFeature("volume",            "volume_um3",              "Volume (µm³)",      "",                  "volume_um3"),
    ShapeFeature("volume_vox",        "volume_vox",              "Volume (voxels)",   "",                  "count"),
    ShapeFeature("centroid_z",        "centroid_z_um",           "Centroid (Z, µm)",  "",                  "coord"),
    ShapeFeature("centroid_z_index",  "centroid_z_index",        "Centroid (Z, plane)", "",                "coord"),
    ShapeFeature("z_extent",          "z_extent_planes",         "Z extent (planes)", "",                  "count"),
)

#: Public, ordered view of the catalog (use instead of the private ``_FEATURES``).
FEATURES: tuple[ShapeFeature, ...] = _FEATURES
#: All emitted shape columns, in catalog order (incl. always-on centroids).
ALL_COLUMNS: tuple[str, ...] = tuple(f.column for f in _FEATURES)

BY_KEY: dict[str, ShapeFeature] = {f.key: f for f in _FEATURES}
BY_COLUMN: dict[str, ShapeFeature] = {f.column: f for f in _FEATURES}

# Keys offered in the Analyze "Shape Metrics" selector (excludes always-on
# centroids, which are emitted unconditionally).
SELECTABLE_KEYS: tuple[str, ...] = tuple(
    f.key for f in _FEATURES if f.key not in ALWAYS_ON_KEYS and f.key not in VOLUME_KEYS
)

#: The whole-volume columns, in catalogue order (they have no ``shape_`` prefix, so :func:`is_shape_column` knows them by
#: membership here).
VOLUME_COLUMNS: tuple[str, ...] = tuple(BY_KEY[k].column for k in VOLUME_KEYS)


def is_shape_column(col: str) -> bool:
    """True if *col* is a shape-feature column: the ``shape_`` prefix, or one of :data:`VOLUME_COLUMNS`. The widening is
    additive: every column the prefix test answered for it still answers for, and the others (``qc_*``, class shares) are
    not in the catalogue."""
    return isinstance(col, str) and (col.startswith(COLUMN_PREFIX) or col in VOLUME_COLUMNS)


def column_for(key: str) -> str | None:
    """CSV column for a selection *key* (``"eccentricity"`` → ``"shape_eccentricity"``)."""
    feat = BY_KEY.get(key)
    return feat.column if feat else None


def label_for(column: str) -> str | None:
    """Friendly dropdown label for a shape *column* (``None`` if not a shape column)."""
    feat = BY_COLUMN.get(column)
    return feat.label if feat else None


def has_threshold(column: str) -> bool:
    """Shape metrics have no cell-gating threshold (continuous morphology).

    Mirrors the smFISH-count rule: callers should aggregate every cell
    (``threshold=-1.0``) rather than gate on a fluorescence floor.
    """
    return not is_shape_column(column)


def normalize_selection(keys) -> list[str]:
    """Filter *keys* to known selectable feature keys, preserving catalog order."""
    requested = {str(k).strip().lower() for k in (keys or [])}
    return [k for k in SELECTABLE_KEYS if k in requested]


def emitted_columns(selected_keys) -> list[str]:
    """Columns the pipeline emits for *selected_keys* plus the always-on centroids."""
    cols = [column_for(k) for k in normalize_selection(selected_keys)]
    cols += [column_for(k) for k in ALWAYS_ON_KEYS]
    return [c for c in cols if c]


def regionprops_properties(selected_keys) -> tuple[str, ...]:
    """``skimage.measure.regionprops_table`` ``properties`` needed for the selection.

    Collects the base regionprop names for the selected features plus the
    always-on centroids, expanding derived features to their inputs
    (circularity → area + perimeter). Deduped, deterministic order.
    """
    keys = list(normalize_selection(selected_keys)) + list(ALWAYS_ON_KEYS)
    props: list[str] = []
    for k in keys:
        feat = BY_KEY.get(k)
        if feat is None:
            continue
        if feat.derived:
            if k == "circularity":
                props += ["area", "perimeter"]
            continue
        if feat.regionprop:
            props.append(feat.regionprop)
    # dedupe, preserve first-seen order
    seen: set[str] = set()
    ordered: list[str] = []
    for p in props:
        if p not in seen:
            seen.add(p)
            ordered.append(p)
    return tuple(ordered)


def qc_shape_keys(selected_keys) -> list[str]:
    """*selected_keys* as a list with ``solidity`` always among them: the post-run QC debris gate reads it, so it is emitted
    whether or not the user selected it and the gate stays editable without re-segmenting."""
    keys = list(selected_keys or [])
    if "solidity" not in keys:
        keys.append("solidity")
    return keys


def records_from_table(table, selected_keys) -> dict[int, dict]:
    """``{label_id: {shape column: value}}`` from a ``regionprops_table`` that holds the ``label`` column and
    :func:`regionprops_properties` of *selected_keys*: the selected features plus the always-on centroids, circularity
    derived from area and perimeter (``None``, never ``0.0``, where the perimeter is 0). The one place a table row becomes
    a record, shared by the 2-D pass (``process_microscopy.compute_shape_features``) and the volume pass, which reads each
    cell's footprint through the same table."""
    emit_keys = list(normalize_selection(selected_keys)) + list(ALWAYS_ON_KEYS)
    out: dict[int, dict] = {}
    for i, lab in enumerate(table["label"]):
        rec: dict = {}
        for key in emit_keys:
            feat = BY_KEY.get(key)
            if feat is None:
                continue
            if key == "circularity":
                area = float(table["area"][i])
                per = float(table["perimeter"][i])
                rec[feat.column] = float(4.0 * math.pi * area / (per * per)) if per > 0 else None  # no perimeter: no value, not 0.0
            elif key == "centroid_row":
                rec[feat.column] = float(table["centroid-0"][i])
            elif key == "centroid_col":
                rec[feat.column] = float(table["centroid-1"][i])
            else:
                rec[feat.column] = float(table[feat.regionprop][i])
        out[int(lab)] = rec
    return out


#: Per-cell flag: 1 when the cell's mask reaches the image's outermost row or
#: column, else 0. Emitted unconditionally, like ``qc_region_area``, so the
#: Review QC gate can drop partial cells post-hoc without re-segmenting. Not a
#: ``shape_`` column: it is a fact about where the cell sits in the frame, not
#: about its morphology, and it has no business in the shape-metric dropdowns.
BORDER_COLUMN = "qc_touches_border"


#: Per-cell flag of a whole-volume run: 1 when the cell has a voxel on the first or last **measured** plane. Such a cell is
#: cut by the stack, not by the field, so it is kept apart from :data:`BORDER_COLUMN` (whose meaning, a cut at the edge of
#: the image in XY, does not change) and the user can gate on either.
Z_END_COLUMN = "qc_touches_z_end"


def labels_touching_border(labels) -> set[int]:
    """Label ids with at least one pixel on the image's outermost row/column.

    The same rule as MATLAB's ``imclearborder`` (and skimage's
    ``clear_border`` with ``buffer_size=0``) applied to a label image: a cell
    cut by the field of view is partial, so its area, intensity totals and
    shape describe the visible fragment rather than the cell. Only the four
    edge strips are read, so the cost is O(perimeter), not O(image).

    A ``ZYX`` label image is read the same way on **every plane at once**: a cell with a voxel on the outermost row or
    column of any plane is cut by the field (the four strips of each plane, ``labels[:, 0, :]`` and so on, are
    concatenated; ``labels.any(axis=0)`` would lose the ids). The stack's own ends are :func:`labels_touching_z_end`.

    Returns an empty set for an empty or degenerate (< 1 px on an axis)
    image, or one that is neither 2-D nor 3-D. Background (label 0) is never
    reported.
    """
    import numpy as np

    lab = np.asarray(labels)
    if lab.ndim not in (2, 3) or lab.size == 0:
        return set()
    if lab.ndim == 3:
        edges = np.concatenate((lab[:, 0, :].ravel(), lab[:, -1, :].ravel(), lab[:, :, 0].ravel(), lab[:, :, -1].ravel()))
    else:
        edges = np.concatenate((lab[0, :], lab[-1, :], lab[:, 0], lab[:, -1]))
    return {int(v) for v in np.unique(edges) if v != 0}


def labels_touching_z_end(labels) -> set[int]:
    """Label ids of a ``ZYX`` label image with a voxel on its first or last plane (:data:`Z_END_COLUMN`); empty for any
    other shape. A stack of one plane has both ends in the same plane, so every cell in it touches."""
    import numpy as np

    lab = np.asarray(labels)
    if lab.ndim != 3 or lab.size == 0:
        return set()
    return {int(v) for v in np.unique(np.concatenate((lab[0].ravel(), lab[-1].ravel()))) if v != 0}
