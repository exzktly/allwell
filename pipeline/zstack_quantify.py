"""Per-cell intensity statistics over a label image of any dimension, and the whole-volume rows built on them (Qt-free).

:func:`quantify_volume` adds, beside the intensities, the footprint shape columns, the volume, Z centroid and Z extent, the
region area, the XY-border and Z-end flags and the centre-plane focus; each rule is stated on it. The per-cell geometry they
share (footprints, voxel-mean centroids, the centre plane) lives in ``pipeline.zstack_cells``.

The per-channel sum, mean, maximum, minimum and standard deviation that ``process_microscopy._quantify_image_group``
writes for a 2-D label image are computed here by :func:`cell_intensity_stats` and written into a record by
:func:`add_intensity_columns`, so the 2-D path and :func:`quantify_volume` share one definition of a cell's intensity:
the statistics run over every voxel a label covers, and ``scipy.ndimage`` does not care whether the label image has two
axes or three.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi

from pipeline.zstack_cells import (
    cell_centroids_3d, cell_footprints, footprint_union, measured_centre_plane, acquisition_position, z_extents)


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


def footprint_shapes(footprints, selected_keys) -> dict[int, dict]:
    """``{cell id: {shape column: value}}`` of each cell's **footprint**: the same properties, columns and meaning as the 2-D
    pass (``process_microscopy.compute_shape_features``, "as seen from above"), read per cell on its own crop because
    footprints overlap in projection. ``shape_area`` is therefore the footprint's pixel count, and the centroid is the
    footprint's, in the crop's own coordinates (the caller replaces it with the voxel mean on the frame)."""
    import pipeline.shape_features as sfc
    from skimage.measure import regionprops_table

    keys = sfc.qc_shape_keys(selected_keys)
    props = ("label",) + tuple(sfc.regionprops_properties(keys))
    out: dict[int, dict] = {}
    for nid, (_, _, footprint) in footprints.items():
        out[nid] = sfc.records_from_table(regionprops_table(footprint.astype(np.uint8), properties=props), keys)[1]
    return out


def region_areas_of_footprints(nir_corr: np.ndarray, labels: np.ndarray, footprints) -> dict[int, float]:
    """``{cell id: region area in pixels}``: the connected bright region of the **maximum projection** of the corrected
    nuclear stack (``pipeline.region_areas.region_components``, anchored by the union of the footprints) that holds most of
    the cell's footprint. A cell with no region is absent, and the caller writes ``None``: a computed-as-zero default would
    pass the QC gate's "region too large" test as a measurement."""
    from pipeline.region_areas import dominant_component_areas, region_components

    components, areas = region_components(nir_corr.max(axis=0), footprint_union(labels))
    ids, comps = [], []
    for nid, (ys, xs, footprint) in footprints.items():
        inside = components[ys, xs][footprint]
        ids.append(np.full(len(inside), nid, dtype=np.int64))
        comps.append(inside)
    if not ids:
        return {}
    return dominant_component_areas(np.concatenate(ids), np.concatenate(comps), areas)


def centre_plane_focus(nir_corr: np.ndarray, labels: np.ndarray, ids: np.ndarray, centre_planes) -> dict[int, float | None]:
    """``{cell id: edge focus}`` read in 2-D on each cell's **centre plane** (*centre_planes*, a measured plane per entry of
    *ids*): the corrected nuclear plane and that plane's mask of the cell, by ``pipeline.field_quality.cell_focus_by_label``.

    Not a 3-D edge width: the axial point-spread is several times the lateral one, so a width measured across Z would mix
    the Z step into a number the plate-wide focus score compares across wells (a rule the plate-wide score shares across wells). A cell that has
    no voxel on its own centre plane (a cell with a gap in Z) is ``None``, not a neighbouring plane's reading."""
    from pipeline.field_quality import cell_focus_by_label

    out: dict[int, float | None] = {}
    centre_planes = np.asarray(centre_planes)
    for z in np.unique(centre_planes):
        here = ids[centre_planes == z]
        plane = np.where(np.isin(labels[z], here), labels[z], 0)
        values = cell_focus_by_label(nir_corr[z], plane)
        out.update({int(n): values.get(int(n)) for n in here})
    return out


def volume_column_names(scale, z_index_um: float | None) -> tuple[str, str, str]:
    """``(volume, Z position, Z extent)`` column names a whole-volume run writes for *scale* and *z_index_um*: the volume in
    µm³ only when all three lengths are known (else in voxels), the Z position in µm only when the physical spacing of one
    acquisition plane index is (else as that index). The one rule :func:`voxel_geometry_columns` and every header that must
    name the columns before a row exists (an empty well's CSV) share."""
    import pipeline.shape_features as sfc

    by_key = sfc.BY_KEY
    sized = scale is not None and None not in (scale.z_um, scale.y_um, scale.x_um)
    return (by_key["volume" if sized else "volume_vox"].column,
            by_key["centroid_z" if z_index_um is not None else "centroid_z_index"].column, by_key["z_extent"].column)


def voxel_geometry_columns(labels: np.ndarray, ids: np.ndarray, voxels, *, scale, z_index_um: float | None,
                           indices) -> list[dict]:
    """One ``{column: value}`` per entry of *ids* (sorted cell ids of the ``ZYX`` *labels*): the volume, the Z position and
    the Z extent, named and valued by the rules :func:`quantify_volume` states for them. *voxels* is each cell's voxel
    count; *indices* the acquisition index of each measured plane. Shared by the per-field volume rows and a nanowell
    run's cell rows, so a cell's volume and Z are one definition."""
    import pipeline.shape_features as sfc

    volume, position, extent = volume_column_names(scale, z_index_um)
    in_um3 = volume == sfc.BY_KEY["volume"].column
    z_position = acquisition_position(labels, ids, indices)
    extents = z_extents(labels, ids)
    out = []
    for i in range(len(ids)):
        n = int(round(float(voxels[i])))
        out.append({volume: n * scale.y_um * scale.x_um * scale.z_um if in_um3 else n,
                    position: float(z_position[i]) * z_index_um if z_index_um is not None else float(z_position[i]),
                    extent: int(extents[i])})
    return out


def quantify_volume(labels: np.ndarray, fluor_stacks, fluor_tokens, *, meta: dict, nir_corr: np.ndarray,
                    shape_features=None, measure_focus: bool = True, scale=None, z_index_um: float | None = None,
                    indices=None) -> list[dict]:
    """One record per 3-D cell of *labels* (``ZYX``): *meta* (well, fov, timepoint ...), ``nucleus_id``, ``area_px``, each
    channel's intensity columns, the shape, volume, region, border and focus columns, each by the rule below.

    *nir_corr* is the corrected nuclear stack (``ZYX``); *scale* the run's ``VolumeScale`` (effective Z spacing, Y and X
    pixel size, each ``None`` when not stated); *z_index_um* the physical spacing of one **acquisition** plane index
    (:func:`util.acquisition_record.um_per_plane_index`, the record's acquired step else a typed one divided by the kept planes'
    gap: ``VolumePlan.z_index_um``); *indices* the
    acquisition index of each measured plane (default the planes' own positions).

    * intensity: every voxel of the cell, as in 2-D (:func:`cell_intensity_stats`).
    * ``area_px`` and the ``shape_*`` columns: the cell's **footprint** (the pixels any plane covers), so a 2-D size gate
      keeps its meaning (:func:`footprint_shapes`); ``shape_centroid_row`` / ``shape_centroid_col`` are the voxel-mean Y and
      X, not the footprint's centroid.
    * ``volume_um3`` = voxels x ``y_um`` x ``x_um`` x ``z_um`` (the effective spacing, so a stride is counted), or
      ``volume_vox`` when any of the three is unknown: never both, never a zero for "unknown".
    * ``centroid_z_index`` = the voxel-mean Z on the **acquisition** axis (the measured axis interpolated over *indices*,
      the axis the written label stack's plane tag is on, so a cell's CSV index names its plane in ``_labels`` even in a
      cut dataset); ``centroid_z_um`` = that x *z_index_um* instead when the spacing is known, which is the same micrometres
      for the same cell whether or not the dataset was cut (the stored-plane step times stored pages would put a cut
      dataset's origin at its first kept plane). ``z_extent_planes`` = measured
      planes the cell occupies.
    * ``qc_touches_border`` = a voxel on the XY edge of any plane; ``qc_touches_z_end`` = a voxel on the first or last
      measured plane (the stack cut it, not the field).
    * ``qc_region_area``: :func:`region_areas_of_footprints`, ``None`` where no region was found.
    * ``qc_edge_focus`` (only with *measure_focus*): :func:`centre_plane_focus`, ``None`` where it could not be read.
    """
    import pipeline.shape_features as sfc
    from pipeline.field_quality_record import FOCUS_COLUMN

    ids = np.asarray(np.unique(labels), dtype=np.int32)
    ids = ids[ids != 0]
    if len(ids) == 0:
        return []
    count, stats = cell_intensity_stats(labels, ids, fluor_stacks, fluor_tokens)
    footprints = cell_footprints(labels)
    shape_by_id = footprint_shapes(footprints, shape_features)
    region_by_id = region_areas_of_footprints(nir_corr, labels, footprints)
    centroids = cell_centroids_3d(labels, ids)
    centre = np.array([measured_centre_plane(z) for z in centroids[:, 0]])
    geometry = voxel_geometry_columns(labels, ids, count, scale=scale, z_index_um=z_index_um,
                                      indices=np.arange(len(labels)) if indices is None else indices)
    border_ids, z_end_ids = sfc.labels_touching_border(labels), sfc.labels_touching_z_end(labels)
    focus_by_id = centre_plane_focus(nir_corr, labels, ids, centre) if measure_focus else {}
    by_key = sfc.BY_KEY

    records: list[dict] = []
    for i, nid in enumerate(ids):
        nid = int(nid)
        _, _, footprint = footprints[nid]
        record: dict = {**meta, "nucleus_id": nid, "area_px": int(footprint.sum())}
        add_intensity_columns(record, i, stats)
        shape = shape_by_id[nid]
        shape[by_key["centroid_row"].column], shape[by_key["centroid_col"].column] = float(centroids[i, 1]), float(centroids[i, 2])
        record.update(shape)
        record.update(geometry[i])
        record["qc_region_area"] = region_by_id.get(nid)
        record[sfc.BORDER_COLUMN] = int(nid in border_ids)
        record[sfc.Z_END_COLUMN] = int(nid in z_end_ids)
        if measure_focus:
            focus = focus_by_id.get(nid)
            record[FOCUS_COLUMN] = None if focus is None else float(focus)
        records.append(record)
    return records
