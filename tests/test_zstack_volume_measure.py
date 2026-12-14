"""What a whole-volume run measures of each cell beyond its intensities (tracker row V3): volume, Z centroid and extent, the
2-D shape columns on the footprint, the XY-border and Z-end flags, the region area and the focus on the centre plane.

Pure numpy through ``pipeline.zstack_quantify.quantify_volume``: no segmentation, no files, no app.

The cost of the per-cell footprint read on 1,500 cells in an 11 x 2048 x 2048 label stack is measured by
``test_footprints_of_a_large_volume_stay_cheap`` (0.44 s where it was written; the bound is generous, for a loaded machine).
"""
from __future__ import annotations

import time

import numpy as np
import pytest

import pipeline.shape_features as sfc
from pipeline import zstack_quantify
from pipeline.field_quality import edge_focus
from pipeline.zstack_cells import cell_centre_plane, cell_centroids_3d, cell_footprints, z_extents
from pipeline.zstack_quantify import quantify_volume
from pipeline.zstack_volume import VolumeScale

SIZE = 64


def _disc(cy, cx, radius, size=SIZE):
    yy, xx = np.mgrid[:size, :size]
    return (yy - cy) ** 2 + (xx - cx) ** 2 < radius ** 2


def _labels(depth: int, cells: dict[int, tuple[np.ndarray, tuple[int, ...]]]) -> np.ndarray:
    out = np.zeros((depth, SIZE, SIZE), np.int32)
    for nid, (mask, planes) in cells.items():
        for k in planes:
            out[k][mask] = nid
    return out


def _measure(labels, *, scale=None, z_index_um=None, indices=None, focus=False, nir=None, shape_features=None):
    nir = (labels > 0).astype(np.float32) * 1000.0 if nir is None else nir
    return {r["nucleus_id"]: r for r in quantify_volume(
        labels, [], [], meta={}, nir_corr=nir, shape_features=shape_features, measure_focus=focus, scale=scale,
        z_index_um=z_index_um, indices=indices)}


def _box(depth, planes, ys, xs, nid=1):
    labels = np.zeros((depth, SIZE, SIZE), np.int32)
    labels[planes[0]:planes[1], ys[0]:ys[1], xs[0]:xs[1]] = nid
    return labels


# ── volume ───────────────────────────────────────────────────────────────────────────────────────────────────────────


def test_volume_is_voxels_times_the_effective_voxel_size():
    # A 3 x 4 x 5 box measured with every second stored plane: the effective spacing is 2 x the stored 1.0.
    labels = _box(5, (1, 4), (10, 14), (20, 25))
    row = _measure(labels, scale=VolumeScale(2.0, 0.2, 0.2), z_index_um=1.0)[1]
    assert row["volume_um3"] == pytest.approx(60 * 0.2 * 0.2 * 2.0)
    assert "volume_vox" not in row


def test_volume_vox_without_a_scale_and_never_both():
    labels = _box(5, (1, 4), (10, 14), (20, 25))
    for scale in (None, VolumeScale(None, 0.2, 0.2), VolumeScale(1.0, None, None), VolumeScale(1.0, 0.2, None)):
        row = _measure(labels, scale=scale)[1]
        assert row["volume_vox"] == 60, scale
        assert "volume_um3" not in row, scale


# ── centroids ────────────────────────────────────────────────────────────────────────────────────────────────────────


def test_centroid_z_is_on_the_stacks_own_axis_with_a_stride():
    # Measured planes 1 and 2 of a run over acquisition planes [0, 2, 4, 6]: the cell sits at plane 3, not at 1.5.
    labels = _box(4, (1, 3), (10, 14), (20, 25))
    row = _measure(labels, indices=[0, 2, 4, 6])[1]
    assert row["centroid_z_index"] == 3.0
    assert "centroid_z_um" not in row
    row = _measure(labels, indices=[0, 2, 4, 6], z_index_um=0.5)[1]
    assert row["centroid_z_um"] == 1.5 and "centroid_z_index" not in row


def _z_of(labels, kept, stored_um):
    """The Z centroid columns of a run over a stack whose pages are the acquisition planes *kept*, planned from a record that
    states *stored_um* between adjacent stored pages: the plan's own unit and the run's own indices."""
    from types import SimpleNamespace

    from pipeline.zstack import ZSpec
    from pipeline.zstack_volume import plan_volume
    from util.acquisition_record import new_record, new_timepoint

    record = new_record()
    tp = new_timepoint()
    tp.update(z_step_um=stored_um, z_planes=max(kept) + 1, z_import="kept", z_plane_indices_kept=None if kept == list(range(len(kept))) else kept,
              pixel_size_um={"x": 0.65, "y": 0.65})
    record["timepoints"]["0h"] = tp
    args = SimpleNamespace(segmentation_method="classical_threshold", z_handling="volume", z_plane_index=None,
                           z_range_index=None, z_step_every=None, z_volume_method=None, z_step_um=None, pixel_size_um=None)
    plan = plan_volume(args, record, depth=len(kept))
    indices = list(ZSpec("volume").with_kept(kept).planes(len(kept)))
    return _measure(labels, indices=indices, z_index_um=plan.z_index_um)[1]


def test_a_cut_datasets_cell_has_the_same_z_index_as_its_plane_in_the_label_stack_and_the_same_um_as_uncut():
    """Pages 1 and 2 of a dataset cut to acquisition planes [0, 2, 4, 6, 8] are planes 2 and 4: a cell on both is at
    plane 3.0, which is the number the written label stack's plane tag is on (page 1.5 is a position in the file, not a plane
    of the acquisition). Its micrometres are those of the same cell in the uncut acquisition (planes 2-4 of nine, 0.5 um
    apart): 3 x 0.5, whatever origin the kept planes start from."""
    cut = _z_of(_box(5, (1, 3), (10, 14), (20, 25)), [0, 2, 4, 6, 8], stored_um=1.0)
    assert cut["centroid_z_um"] == pytest.approx(1.5) and "centroid_z_index" not in cut
    uncut = _z_of(_box(9, (2, 5), (10, 14), (20, 25)), list(range(9)), stored_um=0.5)
    assert uncut["centroid_z_um"] == pytest.approx(1.5), "the cell at planes 2-4 of the uncut run"
    offset = _z_of(_box(5, (1, 3), (10, 14), (20, 25)), [1, 3, 5, 7, 9], stored_um=1.0)
    assert offset["centroid_z_um"] == pytest.approx(2.0), "planes 3 and 5 of an acquisition kept from plane 1: 4 x 0.5, not 1.5 x 1.0"
    # Without a step the column is the index, on the acquisition axis.
    labels = _box(5, (1, 3), (10, 14), (20, 25))
    assert _measure(labels, indices=[0, 2, 4, 6, 8])[1]["centroid_z_index"] == 3.0
    assert _measure(labels, indices=[1, 3, 5, 7, 9])[1]["centroid_z_index"] == 4.0


def test_on_an_uneven_cut_the_z_index_is_the_mean_of_the_voxels_acquisition_planes():
    """A dataset cut to acquisition planes [1, 2, 5]: a cell with the same voxels on all three is at (1 + 2 + 5) / 3, the
    voxel mean on the acquisition axis. A linear map of its measured-axis mean (page 1.0) onto [1, 2, 5] would say 2.0."""
    labels = _box(3, (0, 3), (10, 14), (20, 25))
    assert _measure(labels, indices=[1, 2, 5])[1]["centroid_z_index"] == pytest.approx(8 / 3)


def test_centroid_row_and_col_are_y_and_x_not_z_and_y():
    # One thin blob on plane 0 and one broad block on planes 1-2: the voxel mean is neither's centroid, and all three axes
    # differ so a Z-into-row mapping cannot agree with it.
    labels = np.zeros((4, SIZE, SIZE), np.int32)
    labels[0, 5:7, 5:7] = 1
    labels[1:3, 20:26, 30:36] = 1
    row = _measure(labels)[1]
    assert row["shape_centroid_row"] == pytest.approx((4 * 5.5 + 72 * 22.5) / 76)
    assert row["shape_centroid_col"] == pytest.approx((4 * 5.5 + 72 * 32.5) / 76)
    assert row["centroid_z_index"] == pytest.approx((4 * 0 + 72 * 1.5) / 76)


# ── shape on the footprint ───────────────────────────────────────────────────────────────────────────────────────────


def test_shape_columns_are_measured_on_the_footprint():
    small, large = _disc(30, 30, 3), _disc(30, 30, 8)
    labels = _labels(3, {1: (large, (1,))})
    labels[0][small] = 1                      # the small disc on plane 0 sits inside the large one on plane 1
    row = _measure(labels, shape_features=["area", "perimeter"])[1]
    assert row["shape_area"] == int(large.sum()) == row["area_px"], "the large disc's pixel count, not the voxel count"
    assert np.isfinite(row["shape_perimeter"]) and row["shape_perimeter"] > 0
    assert row["volume_vox"] == int(small.sum()) + int(large.sum())


def test_overlapping_footprints_are_measured_separately():
    # Two cells whose footprints overlap in the projection but sit on different planes, and whose discs differ in position so a
    # projected label image (where the later cell overwrites the overlap) gives each a different area from its own.
    d1, d2 = _disc(30, 30, 6), _disc(30, 36, 6)
    assert (d1 & d2).any(), "the footprints must overlap for a projection to tell them apart"
    rows = _measure(_labels(4, {1: (d1, (0, 1)), 2: (d2, (2, 3))}), shape_features=["area"])
    assert sorted(rows) == [1, 2]
    assert [rows[i]["shape_area"] for i in (1, 2)] == [int(d1.sum()), int(d2.sum())]
    assert [rows[i]["area_px"] for i in (1, 2)] == [int(d1.sum()), int(d2.sum())]
    assert [rows[i]["volume_vox"] for i in (1, 2)] == [2 * int(d1.sum()), 2 * int(d2.sum())]


# ── border rules ─────────────────────────────────────────────────────────────────────────────────────────────────────


def test_border_is_xy_on_any_plane():
    # Cell 1 reaches the left edge on plane 3 only; cell 2 reaches the top edge on plane 1 only; cell 3 is inside. Two cells
    # touch an edge, so a border read off labels.any(axis=0) (which keeps no ids) cannot report them one by one.
    labels = np.zeros((5, SIZE, SIZE), np.int32)
    labels[1:4, 20:24, 10:14] = 1
    labels[3, 20:24, 0:4] = 1
    labels[1:4, 40:44, 30:34] = 2
    labels[1, 0:3, 30:34] = 2
    labels[1:4, 50:54, 50:54] = 3
    labels[2, 20:24, 10:14] = 1
    rows = _measure(labels)
    assert [rows[i]["qc_touches_border"] for i in (1, 2, 3)] == [1, 1, 0]


def test_z_end_is_its_own_column():
    labels = np.zeros((4, SIZE, SIZE), np.int32)
    labels[0:2, 10:14, 10:14] = 1          # first plane: cut by the stack, inside the field
    labels[1:3, 30:34, 0:4] = 2            # touches the XY edge, in the middle of the stack
    labels[3, 50:54, 50:54] = 3            # last plane
    labels[1:3, 50:54, 10:14] = 4
    rows = _measure(labels)
    assert [rows[i]["qc_touches_z_end"] for i in (1, 2, 3, 4)] == [1, 0, 1, 0]
    assert [rows[i]["qc_touches_border"] for i in (1, 2, 3, 4)] == [0, 1, 0, 0]
    assert sfc.labels_touching_border(labels[:, :, :]) == {2}
    assert sfc.labels_touching_z_end(labels) == {1, 3}
    assert sfc.labels_touching_z_end(labels[0]) == set(), "a 2-D image has no Z end"


# ── region area ──────────────────────────────────────────────────────────────────────────────────────────────────────


def test_region_areas_are_read_on_the_projection_and_assigned_by_footprint():
    # Cells 1 and 2 are neighbours in the projection but on different planes: per plane neither would meet the other.
    a, b, far = _disc(10, 10, 4), _disc(10, 18, 4), _disc(50, 50, 4)
    labels = _labels(4, {1: (a, (0,)), 2: (b, (3,)), 3: (far, (1, 2))})
    rows = _measure(labels)
    assert rows[1]["qc_region_area"] == rows[2]["qc_region_area"] >= int(a.sum()) + int(b.sum())
    assert rows[3]["qc_region_area"] == float(far.sum())


def test_region_area_is_never_a_silent_zero(monkeypatch):
    labels = _box(3, (0, 2), (10, 14), (10, 14))
    monkeypatch.setattr(zstack_quantify, "region_areas_of_footprints", lambda *a, **k: {})
    row = _measure(labels)[1]
    assert row["qc_region_area"] is None, "a cell with no region has no area; 0.0 would pass a size gate as a measurement"


# ── focus ────────────────────────────────────────────────────────────────────────────────────────────────────────────


def _blurred_scene():
    from scipy.ndimage import gaussian_filter

    mask = _disc(32, 32, 10)
    sharp = mask.astype(np.float32) * 1000.0 + 100.0
    soft = gaussian_filter(sharp, 2.5)
    return mask, sharp, soft


def test_focus_is_read_on_the_centre_plane():
    mask, sharp, soft = _blurred_scene()
    labels = _labels(3, {1: (mask, (0, 1, 2))})
    nir = np.stack([soft, sharp, soft])
    row = _measure(labels, focus=True, nir=nir)[1]
    want = edge_focus(sharp, mask)
    assert want is not None and edge_focus(soft, mask) != want, "the fixture must tell the planes apart"
    assert row["qc_edge_focus"] == want
    assert _measure(labels, focus=False, nir=nir)[1].get("qc_edge_focus", "absent") == "absent"


def test_focus_of_a_cell_with_no_voxel_on_its_centre_plane_is_none():
    mask, sharp, soft = _blurred_scene()
    labels = _labels(3, {1: (mask, (0, 2))})      # mean Z is 1.0 and the cell is not on plane 1
    row = _measure(labels, focus=True, nir=np.stack([sharp, sharp, sharp]))[1]
    assert row["qc_edge_focus"] is None


def test_focus_is_read_on_the_centre_plane_when_the_mean_z_is_a_half():
    # Mean Z 0.5 and 2.5: Python's round() would send them to the even planes 0 and 2, half up sends them to 1 and 3. The sharp
    # plane is the half-up one in each cell.
    mask, sharp, soft = _blurred_scene()
    want, wrong = edge_focus(sharp, mask), edge_focus(soft, mask)
    assert want is not None and wrong != want
    for planes, sharp_plane in (((0, 1), 1), ((2, 3), 3)):
        nir = np.stack([sharp if k == sharp_plane else soft for k in range(5)])
        row = _measure(_labels(5, {1: (mask, planes)}), focus=True, nir=nir)[1]
        assert row["qc_edge_focus"] == want, planes


# ── the geometry helpers and the catalogue ───────────────────────────────────────────────────────────────────────────


def test_centre_plane_rounds_half_up_and_maps_through_the_pages():
    labels = _box(4, (1, 3), (10, 14), (20, 25))        # mean Z 1.5 -> measured plane 2
    assert cell_centre_plane(labels, 1, [0, 2, 4, 6]) == 4
    assert cell_centre_plane(_box(4, (0, 2), (10, 14), (20, 25)), 1, [0, 2, 4, 6]) == 2   # 0.5 -> 1, never the even 0


def test_z_extent_counts_occupied_planes_not_the_span():
    labels = _labels(5, {1: (_disc(20, 20, 4), (0, 4))})
    assert z_extents(labels, np.array([1])).tolist() == [2]
    assert cell_centroids_3d(labels, np.array([1]))[0].tolist()[0] == 2.0


def test_new_columns_are_shape_columns_and_class_shares_are_not():
    assert sfc.VOLUME_COLUMNS == ("volume_um3", "volume_vox", "centroid_z_um", "centroid_z_index", "z_extent_planes")
    assert all(sfc.is_shape_column(c) for c in sfc.VOLUME_COLUMNS)
    assert all(c in sfc.ALL_COLUMNS for c in sfc.VOLUME_COLUMNS)
    assert not set(sfc.VOLUME_KEYS) & set(sfc.SELECTABLE_KEYS), "never offered in the 2-D selector"
    assert sfc.regionprops_properties(["area"]) == ("area", "centroid", "perimeter")
    for column in ("qc_touches_z_end", "qc_touches_border", "area_px", "volume", "centroid_z"):
        assert not sfc.is_shape_column(column), column
    from review.domain.size_classes import is_class_ratio_column, is_share_column, share_column
    assert is_share_column(share_column("Small")) and sfc.is_shape_column(share_column("Small")), "the prefix answer is unchanged"
    assert not is_class_ratio_column("volume_um3") and not is_share_column("volume_um3")


def test_footprints_of_a_large_volume_stay_cheap():
    rng = np.random.default_rng(0)
    labels = np.zeros((11, 2048, 2048), np.int32)
    yy, xx = np.mgrid[:20, :20]
    disc = (yy - 9.5) ** 2 + (xx - 9.5) ** 2 < 100
    spots = rng.permutation(100 * 100)[:1500]
    for n, spot in enumerate(spots, start=1):
        y, x = (spot // 100) * 20, (spot % 100) * 20
        k = int(rng.integers(0, 9))
        labels[k:k + 3, y:y + 20, x:x + 20][:, disc] = n
    start = time.perf_counter()
    footprints = cell_footprints(labels)
    elapsed = time.perf_counter() - start
    print(f"cell_footprints: 1500 cells in an 11 x 2048 x 2048 volume took {elapsed:.2f} s")
    assert len(footprints) == 1500 and all(int(fp.sum()) == int(disc.sum()) for _, _, fp in footprints.values())
    assert elapsed < 30


def _three_cells() -> np.ndarray:
    """Cell 1 on planes 0 and 2 (a gap), cell 3 on plane 1, cell 7 on planes 1 to 3; ids 2 and 5 do not exist."""
    labels = np.zeros((4, 6, 6), dtype=np.int32)
    labels[0, 0:2, 0:2] = 1
    labels[2, 0:2, 0:2] = 1
    labels[1, 3:5, 3:5] = 3
    labels[1:4, 0:2, 4:6] = 7
    return labels


def test_a_subset_of_ids_gets_each_ones_own_numbers_and_a_missing_id_is_nan_never_zero():
    """The three per-cell functions map voxels to rows alike: ids that are not all of the stack's labels (one with no voxel in
    it, the stack's other cells left out) must not shift a neighbour's numbers or raise. A wrong mapping puts cell 7's voxels on
    the row of id 5 or past the last row."""
    from pipeline.zstack_cells import acquisition_position

    labels = _three_cells()
    ids = np.array([1, 5, 7])                                  # 3 is left out, 5 is not in the stack
    indices = [0, 2, 4, 6]                                     # a stride: measured plane k is acquisition plane 2k
    centroid = cell_centroids_3d(labels, ids)[:, 0]
    position = acquisition_position(labels, ids, indices)
    extents = z_extents(labels, ids)
    assert centroid[0] == 1.0 and centroid[2] == 2.0 and np.isnan(centroid[1])
    assert position[0] == 2.0 and position[2] == 4.0 and np.isnan(position[1])
    assert list(extents) == [2, 0, 3]
