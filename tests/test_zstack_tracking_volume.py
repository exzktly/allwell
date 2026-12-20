"""The tracking step reads a whole-volume run's stacks: ``FieldStacks`` carries ``(T, Z, Y, X)`` (row K1).

The fixture is ``tests/_track_well_fixture.build_well``: raw members of five planes whose plane *k* holds
``1000 * (k + 1)`` inside every disc, and label members that are stacks (as a ``--z_handling volume`` run writes them)
holding each disc on some of their pages. Every raw plane differs, so taking the wrong planes, or the right ones in the
wrong order, changes the array.
"""

from __future__ import annotations

import io
import os
import re
import zipfile

import numpy as np
import pytest

from pipeline import tracking as trk
from pipeline.zstack import ZSpec, write_stack
from pipeline.zstack_quantify import quantify_volume
from tests import _track_well_fixture as wf

VOLUME = ZSpec("volume")
FIRST_DISC = (10, 10)          # field "1", T1: the centre of disc 1


def _frames(in_zip, out_zip):
    return trk.list_well_frames(in_zip, out_zip, schema=wf.SCHEMA, sep=wf.SEP, nuclear_token=wf.TOKEN)


def _read(well, z_spec=VOLUME, *, fov="1", **kwargs):
    in_zip, out_zip = well
    return trk.read_field_stacks(in_zip, out_zip, _frames(in_zip, out_zip), fov, z_spec=z_spec, **kwargs)


def _rewrite(zip_path, member, data):
    """*zip_path* with *member* replaced by *data*."""
    with zipfile.ZipFile(zip_path) as source:
        kept = {name: source.read(name) for name in source.namelist()}
    kept[member] = data
    with zipfile.ZipFile(zip_path, "w") as target:
        for name, content in kept.items():
            target.writestr(name, content)


def _stack_bytes(planes: int, **kwargs) -> bytes:
    buffer = io.BytesIO()
    write_stack(buffer, np.ones((planes, *wf.SHAPE), dtype=np.uint16), z_step_um=None, **kwargs)
    return buffer.getvalue()


def test_a_volume_field_reads_as_t_z_y_x(tmp_path):
    well = wf.build_well(tmp_path, stack_planes=5, label_planes=5, label_extent=(1, 3))
    stacks = _read(well)
    r, c = FIRST_DISC
    assert stacks.is_volume
    assert stacks.labels.shape == stacks.images.shape == (6, 5, 48, 48)
    assert stacks.labels.dtype == np.int32
    assert stacks.shape_px == (48, 48)
    assert stacks.z_planes == 5
    assert stacks.z_plane_indices == (0, 1, 2, 3, 4)
    assert stacks.images[0, :, r, c].tolist() == [1000, 2000, 3000, 4000, 5000]
    assert stacks.labels[0, :, r, c].tolist() == [0, 1, 1, 1, 0]       # the disc spans planes 1 to 3 only


def test_a_range_reads_the_raw_planes_the_labels_hold(tmp_path):
    well = wf.build_well(tmp_path, stack_planes=5, label_planes=3)
    stacks = _read(well, ZSpec("volume", range_index=(1, 3)))
    r, c = FIRST_DISC
    assert stacks.images.shape == (6, 3, 48, 48)
    assert stacks.images[0, :, r, c].tolist() == [2000, 3000, 4000]
    assert stacks.z_plane_indices == (1, 2, 3)


def test_a_label_stack_that_names_its_planes_is_paired_by_those_indices(tmp_path):
    well = wf.build_well(tmp_path, stack_planes=5, label_planes=2, label_indices=(2, 4))
    stacks = _read(well)
    r, c = FIRST_DISC
    assert stacks.z_plane_indices == (2, 4)
    assert stacks.images[0, :, r, c].tolist() == [3000, 5000]


def test_a_cut_raw_member_is_read_at_the_pages_that_hold_the_label_planes(tmp_path):
    # The raw members kept acquisition planes 1, 3 and 5, in pages 0, 1 and 2. The labels are planes 3 and 5: pages 1, 2.
    well = wf.build_well(tmp_path, stack_planes=3, raw_indices=(1, 3, 5), label_planes=2, label_indices=(3, 5))
    stacks = _read(well)
    r, c = FIRST_DISC
    assert stacks.z_plane_indices == (3, 5)
    assert stacks.images[0, :, r, c].tolist() == [2000, 3000]


def _refused(well, pattern: str) -> str:
    """The message of the ``FieldSkipped`` reading *well* raises, which must match *pattern*.

    Anything else is an ``AssertionError`` saying what happened instead: a check that was removed lets the read go on
    until numpy refuses the shapes with a ``ValueError``, and that must read as the missing refusal, not as an error
    in the test.
    """
    try:
        _read(well)
    except trk.FieldSkipped as exc:
        assert re.search(pattern, str(exc)), f"the refusal says {str(exc)!r}, which does not match {pattern!r}"
        return str(exc)
    except Exception as exc:  # noqa: BLE001 - reported as the failure it is
        raise AssertionError(f"expected the field to be skipped, but reading it raised {type(exc).__name__}: {exc}") from exc
    raise AssertionError("expected the field to be skipped, but reading it succeeded")


def test_labels_and_raw_of_different_depth_skip_the_field_with_both_numbers(tmp_path):
    well = wf.build_well(tmp_path, stack_planes=5, label_planes=3)
    with pytest.raises(trk.FieldSkipped, match=r"holds 3 planes.*names 5 planes.*5 planes"):
        _read(well)


def test_a_raw_member_that_lacks_a_label_plane_skips_the_field(tmp_path):
    well = wf.build_well(tmp_path, stack_planes=3, label_planes=2, label_indices=(1, 4))
    with pytest.raises(trk.FieldSkipped, match=r"Plane 5 is not in this stack \(3 planes\)"):
        _read(well)


def test_a_frame_of_another_depth_skips_the_field(tmp_path):
    in_zip, out_zip = wf.build_well(tmp_path, stack_planes=5, label_planes=5)
    _rewrite(out_zip, wf.label_member("1", "T3"), _stack_bytes(4, plane_indices=[0, 1, 2, 3]))
    with pytest.raises(trk.FieldSkipped, match=r"T3_labels.tif holds 4 planes, the field's other frames hold 5"):
        _read((in_zip, out_zip))


def test_a_single_page_label_in_a_volume_run_skips_the_field(tmp_path):
    well = wf.build_well(tmp_path, stack_planes=5)
    with pytest.raises(trk.FieldSkipped, match=r"is a single plane"):
        _read(well)


def test_a_frame_whose_label_planes_are_other_planes_skips_the_field_naming_both_sets(tmp_path):
    in_zip, out_zip = wf.build_well(tmp_path, stack_planes=5, label_planes=2, label_indices=(2, 4))
    _rewrite(out_zip, wf.label_member("1", "T3"), _stack_bytes(2, plane_indices=[0, 1]))
    _refused((in_zip, out_zip), r"T3_labels.tif has the planes \(0, 1\), the field's other frames have \(2, 4\)")


def test_a_frame_of_another_shape_skips_the_field_naming_both_shapes(tmp_path):
    in_zip, out_zip = wf.build_well(tmp_path, stack_planes=5, label_planes=2, label_indices=(2, 4))
    other = (wf.SHAPE[0] + 4, wf.SHAPE[1])
    buffer = io.BytesIO()
    write_stack(buffer, np.ones((2, *other), dtype=np.uint16), z_step_um=None, plane_indices=[2, 4])
    _rewrite(out_zip, wf.label_member("1", "T3"), buffer.getvalue())
    _rewrite(in_zip, wf.raw_member("1", "T3"), wf.stack_tif(np.ones((5, *other), dtype=np.uint16)))
    _refused((in_zip, out_zip), re.escape(f"T3_labels.tif is {other}, the field's other frames are {wf.SHAPE}"))


def test_a_raw_member_of_another_shape_than_its_labels_skips_the_field(tmp_path):
    in_zip, out_zip = wf.build_well(tmp_path, stack_planes=5, label_planes=2, label_indices=(2, 4))
    other = (wf.SHAPE[0] + 4, wf.SHAPE[1])
    _rewrite(in_zip, wf.raw_member("1", "T3"), wf.stack_tif(np.ones((5, *other), dtype=np.uint16)))
    _refused((in_zip, out_zip), re.escape(f"T3.tif is {other}, ") + ".*" + re.escape(f"T3_labels.tif is {wf.SHAPE}"))


def test_z_planes_of_a_volume_field_is_the_deepest_raw_member_not_the_label_depth(tmp_path):
    stacks = _read(wf.build_well(tmp_path, stack_planes=5, label_planes=3, label_indices=(0, 2, 4)))
    assert stacks.labels.shape[1] == 3
    assert stacks.z_planes == 5


def test_the_memory_check_multiplies_by_the_depth(tmp_path, monkeypatch):
    flat = trk.field_memory_bytes(2, (100, 100), 2)
    assert trk.field_memory_bytes(2, (100, 100), 2, depth=5) == 5 * flat
    well = wf.build_well(tmp_path, stack_planes=5, label_planes=5)
    need = trk.field_memory_bytes(6, wf.SHAPE, 2, depth=5)

    def forbidden(*args, **kwargs):
        raise AssertionError("a pixel was read before the memory check refused the field")

    monkeypatch.setattr("pipeline.zstack.read_stack", forbidden)
    monkeypatch.setattr("pipeline.zstack.StackSource.plane", forbidden)
    with pytest.raises(trk.FieldSkipped, match="the field's stacks need"):
        _read(well, max_bytes=need - 1)
    monkeypatch.undo()
    assert _read(well, max_bytes=need).images.shape == (6, 5, 48, 48)


def test_a_2d_run_still_refuses_a_stack_of_labels(tmp_path):
    well = wf.build_well(tmp_path, stack_planes=5, label_planes=5)
    with pytest.raises(trk.FieldSkipped, match="is not a 2-D image"):
        _read(well, ZSpec("max"))


# --- K2: centroids in three dimensions, drift in XY on the projected masks, Z never corrected -------------------------

def _cube_and_cap() -> np.ndarray:
    """One frame ``(1, 5, 12, 12)``: object 1 a 3 x 3 x 3 cube on planes 1-3 (rows 2-4, cols 2-4); object 2 a 3 x 2
    slab on plane 4 (rows 3-5, cols 3-4), directly above part of the cube's footprint and with the higher id and plane,
    so the maximum of the ids down Z hides 4 of the cube's 9 footprint pixels."""
    frame = np.zeros((1, 5, 12, 12), dtype=np.int32)
    frame[0, 1:4, 2:5, 2:5] = 1
    frame[0, 4, 3:6, 3:5] = 2
    return frame


def test_centroids_in_three_dimensions():
    table = trk.cell_centroids(_cube_and_cap())
    assert list(table.columns) == ["t", "nucleus_id", "row", "col", "area", "z", "volume_vox"]
    cube, cap = (table[table["nucleus_id"] == i].iloc[0] for i in (1, 2))
    assert (cube["z"], cube["row"], cube["col"], cube["volume_vox"], cube["area"]) == (2.0, 3.0, 3.0, 27, 9)
    assert (cap["z"], cap["row"], cap["col"], cap["volume_vox"], cap["area"]) == (4.0, 4.0, 3.5, 6, 6)
    # the maximum of the ids down Z is what a footprint taken that way would count: the cube loses the 4 pixels the cap hides
    assert int((np.bincount(_cube_and_cap()[0].max(axis=0).ravel()))[1]) == 5


def test_a_2d_stack_has_no_z_or_volume_column_and_a_volume_without_cells_has_them_empty():
    flat = np.zeros((2, 6, 6), dtype=np.int32)
    flat[1, 1:3, 1:3] = 7
    assert list(trk.cell_centroids(flat).columns) == ["t", "nucleus_id", "row", "col", "area"]
    empty = trk.cell_centroids(np.zeros((2, 3, 6, 6), dtype=np.int32))
    assert list(empty.columns) == ["t", "nucleus_id", "row", "col", "area", "z", "volume_vox"] and len(empty) == 0


def test_a_volume_centroid_is_the_mean_over_a_cell_with_an_id_gap_and_a_leaning_cell():
    frame = np.zeros((2, 4, 10, 10), dtype=np.int32)
    frame[0, 0, 1, 1] = 9                       # a lone voxel with a high id; ids 1-8 are absent
    frame[0, 2, 5, 5] = 9
    frame[0, 3, 5, 5] = 9
    frame[0, 3, 7, 5] = 9                       # leans: planes 0, 2, 3, 3 of one cell
    table = trk.cell_centroids(frame)
    assert table["nucleus_id"].tolist() == [9] and table["t"].tolist() == [0]
    row = table.iloc[0]
    assert (row["z"], row["row"], row["col"], row["volume_vox"], row["area"]) == (2.0, 4.5, 4.0, 4, 3)


def _blobs(n_frames: int, planes: int = 7, shape=(48, 48), step=(2, -3), z_step=1) -> np.ndarray:
    """``(T, planes, Y, X)``: three differently shaped objects that all move by *step* in XY and *z_step* planes a frame."""
    out = np.zeros((n_frames, planes, *shape), dtype=np.int32)
    for t in range(n_frames):
        dr, dc, dz = step[0] * t, step[1] * t, z_step * t
        out[t, dz:dz + 2, 10 + dr:14 + dr, 25 + dc:30 + dc] = 1
        out[t, dz:dz + 2, 22 + dr:25 + dr, 28 + dc:36 + dc] = 2
        out[t, dz:dz + 2, 18 + dr:21 + dr, 10 + dc + 8:13 + dc + 8] = 3
    return out


def _stack_of(labels: np.ndarray) -> trk.FieldStacks:
    n = labels.shape[0]
    return trk.FieldStacks(
        fov="1", timepoints=tuple(f"T{k + 1}" for k in range(n)), labels=labels,
        images=(labels > 0).astype(np.uint16) * 100, shape_px=labels.shape[-2:],
        plane_indices=(None,) * n, z_planes=labels.shape[1], z_plane_indices=tuple(range(labels.shape[1])),
    )


def _track_with_no_linking(monkeypatch, stacks, drift_correction=True):
    seen = {}

    def fake_link_runs(stacks, corrected_labels, corrected_images, runs, plan, corrected_centroids, **kwargs):
        seen.update(labels=corrected_labels, images=corrected_images, centroids=corrected_centroids)
        return trk._empty_edges(), 0

    monkeypatch.setattr(trk, "_link_runs", fake_link_runs)
    links, entry = trk.track_field(
        stacks, tuple(stacks.timepoints), mode="greedy", model="general_2d", drift_correction=drift_correction
    )
    return links, entry, seen


def test_drift_is_estimated_on_the_projected_masks(monkeypatch):
    labels = _blobs(5)
    _links, entry, seen = _track_with_no_linking(monkeypatch, _stack_of(labels))
    # the content moves by (+2, -3) a frame, so the drift that registers frame t onto frame 0 is the opposite
    for t in range(5):
        assert entry["drift"][f"T{t + 1}"] == pytest.approx([-2.0 * t, 3.0 * t], abs=0.25)
    assert entry["drift_not_estimated"] == []
    table = seen["centroids"]
    for t in range(5):
        at = table[table["t"] == t].set_index("nucleus_id")
        # XY is registered: every object is where it was in frame 0 ...
        assert at["row"].tolist() == pytest.approx(table[table["t"] == 0].set_index("nucleus_id")["row"].tolist(), abs=0.6)
        assert at["col"].tolist() == pytest.approx(table[table["t"] == 0].set_index("nucleus_id")["col"].tolist(), abs=0.6)
        # ... and Z is untouched: the objects still climb one plane a frame (planes t and t + 1, so a mean of t + 0.5)
        assert at["z"].tolist() == [t + 0.5] * 3


def test_on_an_uneven_cut_a_track_s_z_is_the_mean_of_the_voxels_acquisition_planes(monkeypatch):
    """Kept planes [1, 2, 5]. Cell 1 has 4 voxels on stack plane 0 (acquisition 1) and 8 on stack plane 2 (acquisition 5),
    so its z is (4 x 1 + 8 x 5) / 12 = 44/12; cell 2 is on stack plane 1 only, so 2.0. Each wrong rule gives another number:
    the stack position (cell 1 at 16/12), np.interp of it, the unweighted mean of the planes it occupies (3.0), or the
    values handed to the wrong cell. The number is the per-cell CSV's ``centroid_z_index`` for the same labels."""
    labels = np.zeros((2, 3, 20, 20), dtype=np.int32)
    labels[:, 0, 2:4, 2:4] = 1
    labels[:, 2, 2:6, 2:4] = 1
    labels[:, 1, 10:13, 10:13] = 2
    stacks = trk.FieldStacks(
        fov="1", timepoints=("T1", "T2"), labels=labels, images=(labels > 0).astype(np.uint16) * 100,
        shape_px=(20, 20), plane_indices=(None, None), z_planes=3, z_plane_indices=(1, 2, 5),
    )
    _links, _entry, seen = _track_with_no_linking(monkeypatch, stacks, drift_correction=False)
    table = seen["centroids"].sort_values(["t", "nucleus_id"])
    assert table["nucleus_id"].tolist() == [1, 2, 1, 2]
    assert table["z"].tolist() == pytest.approx([44 / 12, 2.0, 44 / 12, 2.0])
    records = quantify_volume(labels[0], {}, [], meta={}, nir_corr=labels[0].astype(np.float32),
                              measure_focus=False, indices=(1, 2, 5))
    csv_z = {int(r["nucleus_id"]): r["centroid_z_index"] for r in records}
    assert table[table["t"] == 0]["z"].tolist() == pytest.approx([csv_z[1], csv_z[2]])


def test_the_drift_masks_are_projected_over_every_plane_where_a_middle_plane_sees_two_frames():
    masks = trk._drift_masks(_blobs(5))
    assert masks.shape == (5, 48, 48) and masks.dtype == bool
    assert [int(m.sum()) for m in masks] == [int(((_blobs(5)[t] > 0).any(axis=0)).sum()) for t in range(5)]
    middle = _blobs(5)[:, 3]
    assert [bool(m.any()) for m in middle] == [False, False, True, True, False]   # plane 3 holds the cells at two frames of five


def test_estimate_drift_still_refuses_a_four_dimensional_stack():
    with pytest.raises(ValueError, match=r"the label stack must be \(T, Y, X\), not \(5, 7, 48, 48\)"):
        trk.estimate_drift(_blobs(5))


def test_correct_stacks_shifts_every_plane_of_a_frame():
    labels = np.zeros((2, 4, 10, 10), dtype=np.int32)
    labels[:, 0:3, 3:5, 4:6] = 1
    images = np.arange(labels.size, dtype=np.uint16).reshape(labels.shape)
    stacks = trk.FieldStacks("1", ("T1", "T2"), labels, images, (10, 10))
    shifted_labels, shifted_images, out = trk.correct_stacks(stacks, np.array([[0.0, 0.0], [2.0, -1.0]]))
    assert out == 0
    assert shifted_labels[0].tolist() == labels[0].tolist()
    for plane in range(4):
        got = np.argwhere(shifted_labels[1, plane])
        assert (got.tolist() == [[r, c] for r in (5, 6) for c in (3, 4)]) == (plane < 3)
        assert shifted_images[1, plane, 5:, :9].tolist() == images[1, plane, 3:8, 1:].tolist()   # the plane keeps its own pixels
    assert shifted_labels.shape == labels.shape and shifted_images.shape == images.shape


def test_shifted_out_counts_objects_not_voxels():
    labels = np.zeros((2, 4, 10, 10), dtype=np.int32)
    labels[:, :, 8:10, 2:4] = 1            # object 1: four planes of four pixels, at the bottom edge
    labels[:, :, 1:3, 6:8] = 2
    stacks = trk.FieldStacks("1", ("T1", "T2"), labels, labels.astype(np.uint16), (10, 10))
    _l, _i, out = trk.correct_stacks(stacks, np.array([[0.0, 0.0], [5.0, 0.0]]))
    assert out == 1                         # object 1 left in every plane: once, where its 16 voxels would have said 16


def test_correct_stacks_refuses_labels_and_images_of_different_shapes():
    labels = np.zeros((2, 4, 10, 10), dtype=np.int32)
    with pytest.raises(ValueError, match=r"\(T, Y, X\) or \(T, Z, Y, X\) shape, not \(2, 4, 10, 10\) and \(2, 10, 10\)"):
        trk.correct_stacks(trk.FieldStacks("1", ("T1", "T2"), labels, np.zeros((2, 10, 10)), (10, 10)), np.zeros((2, 2)))


def test_the_record_says_drift_is_xy_only(tmp_path, monkeypatch):
    import json

    def parameters(folder, *extra, **well):
        wf.install_stubs(monkeypatch)
        in_zip, out_zip = wf.build_well(folder / "well", **well)
        trk.main(wf.argv(in_zip, out_zip, folder / "tracks", *extra))
        record = json.loads(next((folder / "tracks").rglob("*record*.json")).read_text())
        return record["parameters"]["drift_axes"], record["fields"]

    flat, _ = parameters(tmp_path / "flat")
    volume, fields = parameters(tmp_path / "volume", "--z_handling", "volume", stack_planes=5, label_planes=5)
    assert flat == ["y", "x"] and volume == ["y", "x"]
    assert {e["status"] for e in fields.values()} == {"tracked"}      # the volume run is linked and recorded


# ---------------------------------------------------------------------------------------------------------------
# K3: tiles are cut in XY and keep their depth; the overlap is read from the XY footprint
# ---------------------------------------------------------------------------------------------------------------


def _two_tile_volume() -> tuple[np.ndarray, "trk.TilePlan"]:
    """``(2, 5, 64, 64)`` labels and a 1 x 2 plan with an 8 px overlap, whose windows are cols 0-40 and 24-64.

    Object 1 is a 2 x 2 column on planes 1-3 in tile 0's core (cols 4-5); object 2 the same in tile 1's core (cols
    58-59). Object 3, in frame 1 only, spans planes 0-4 at cols 36-43: its centroid, col 39.5, is inside tile 0's
    window, though cols 40-43 are cut off by its edge."""
    labels = np.zeros((2, 5, 64, 64), dtype=np.int32)
    labels[:, 1:4, 10:12, 4:6] = 1
    labels[:, 1:4, 30:32, 58:60] = 2
    labels[1, 0:5, 20:22, 36:44] = 3
    return labels, trk._make_plan(1, 2, 8, (64, 64))


def test_a_volume_tile_keeps_every_plane():
    labels, plan = _two_tile_volume()
    assert plan.window(0) == (0, 64, 0, 40) and plan.window(1) == (0, 64, 24, 64)
    cells = trk.cell_centroids(labels)
    left, right = trk.tile_labels(labels, cells, plan, 0), trk.tile_labels(labels, cells, plan, 1)
    assert left.shape == (2, 5, 64, 40) and right.shape == (2, 5, 64, 40)
    # a tile holds its own core's object on every plane it has, and none of the other tile's
    assert np.array_equal(left[:, 1:4, 10:12, 4:6], np.full((2, 3, 2, 2), 1))
    assert not (left == 2).any()
    assert np.array_equal(right[:, 1:4, 30:32, 34:36], np.full((2, 3, 2, 2), 2))
    assert not (right == 1).any()


def test_an_object_whose_centroid_is_outside_is_cleared_on_every_plane():
    labels, plan = _two_tile_volume()
    # move object 3 right so that its centroid leaves tile 0's window while part of it stays inside
    labels[1][labels[1] == 3] = 0
    labels[1, 0:5, 20:22, 38:46] = 3  # centroid col 41.5: outside tile 0's window [0, 40), though cols 38, 39 are inside
    cells = trk.cell_centroids(labels)
    left = trk.tile_labels(labels, cells, plan, 0)
    assert not (left == 3).any()                       # none of its pixels, on any of the five planes
    assert (labels[1, :, :, 38:40] == 3).sum() == 5 * 2 * 2   # the sliver the old crop would have offered
    right = trk.tile_labels(labels, cells, plan, 1)
    assert (right == 3).sum() == 5 * 2 * 8             # all of it, every plane, in the window that owns it


def test_the_overlap_uses_the_footprint():
    # 3 x 3 in XY and 200 planes deep: 1800 voxels, a sphere-equivalent diameter of ~47.9 px, so 3 x that is 144
    labels = np.zeros((1, 200, 10, 10), dtype=np.int32)
    labels[0, :, 2:5, 2:5] = 1
    cells = trk.cell_centroids(labels)
    assert int(cells["volume_vox"].iloc[0]) == 1800 and int(cells["area"].iloc[0]) == 9
    assert int(np.ceil(3 * 2 * np.sqrt(1800 / np.pi))) == 144        # what the voxel count would give
    assert trk.overlap_px(cells) == 64                               # the floor: the footprint is 3 px across
    # the same cell in a 2-D run is the same number
    assert trk.overlap_px(trk.cell_centroids(labels[:, 0])) == 64


def test_link_runs_crops_images_and_labels_to_the_same_window(monkeypatch):
    labels, plan = _two_tile_volume()
    images = np.arange(labels.size, dtype=np.float32).reshape(labels.shape)
    stacks = trk.FieldStacks(
        fov="1", timepoints=("T1", "T2"), labels=labels, images=images, shape_px=(64, 64), z_plane_indices=(0, 1, 2, 3, 4)
    )
    seen = []

    def stub(img, lab, **kwargs):
        assert img.shape == lab.shape, (img.shape, lab.shape)    # a crop of one and not the other
        seen.append((img.copy(), lab.copy()))
        return trk._empty_edges()

    monkeypatch.setattr(trk, "linked", stub)
    trk._link_runs(stacks, labels, images, [["T1", "T2"]], plan, trk.cell_centroids(labels), mode="greedy", model="m", device="cpu")
    assert len(seen) == 2
    assert np.array_equal(seen[0][0], images[..., 0:40]) and np.array_equal(seen[1][0], images[..., 24:64])
    assert seen[0][1].shape == (2, 5, 64, 40)


# --- Streaming a field above the in-memory limit from the node's disk (row K15) -----------------------------------

SCRATCH_PREFIX = "allwell_track_"
#: Between the whole fixture field's linker cost (6 frames x 5 planes x 48 x 48 x 12 B = 829,440 B) and its
#: ``field_memory_bytes`` figure (1,382,400 B), so the field is read from disk and linked whole.
STREAM_LIMIT_BYTES = 1_000_000


class _Watching:
    """Wraps the stub linker: what each call was given, and whether it was given a file-backed array."""

    def __init__(self, inner):
        self.inner = inner
        self.seen: list[tuple[bool, np.ndarray, np.ndarray]] = []

    def __call__(self, images, labels, **kwargs):
        self.seen.append((isinstance(images, np.memmap) and isinstance(labels, np.memmap), np.array(images), np.array(labels)))
        return self.inner(images, labels, **kwargs)


def _run_volume(tmp_path, monkeypatch, *, limit: int, fail: bool = False, name: str = "run"):
    """The real command (``trk.main``) on the volume fixture under a stack limit of *limit* bytes; the scratch root is
    ``tmp_path/<name>_scratch``. Returns ``(exit code, watcher, scratch root, record)``."""
    linker = wf.install_stubs(monkeypatch)
    monkeypatch.setattr(trk, "stack_limit_bytes", lambda: limit)
    watcher = _Watching(linker)
    monkeypatch.setattr(trk, "link_stack", watcher)
    if fail:
        linker.raises[10] = RuntimeError("linker blew up")
    scratch_root = tmp_path / f"{name}_scratch"
    scratch_root.mkdir()
    monkeypatch.setattr("pipeline.nanowell_tiles.local_temp_dir", lambda environ=None: scratch_root)
    in_zip, out_zip = wf.build_well(tmp_path / f"{name}_well", stack_planes=5, label_planes=5, label_extent=(1, 3))
    tracks = tmp_path / f"{name}_well" / "tracks"
    code = trk.main(wf.argv(in_zip, out_zip, tracks, "--z_handling", "volume"))
    import json

    return code, watcher, scratch_root, json.loads(next(tracks.rglob("*record*.json")).read_text())


def test_the_fixture_field_sits_between_the_two_figures_the_limit_is_chosen_from():
    assert trk.field_memory_bytes(6, wf.SHAPE, 2, depth=5) == 1_382_400 > STREAM_LIMIT_BYTES
    assert 6 * 5 * 48 * 48 * trk.LINK_BYTES_PER_VOXEL == 829_440 < STREAM_LIMIT_BYTES


def test_a_field_over_the_limit_streams_from_disk(tmp_path, monkeypatch):
    in_memory = _run_volume(tmp_path, monkeypatch, limit=1 << 40, name="memory")
    monkeypatch.undo()
    streamed = _run_volume(tmp_path, monkeypatch, limit=STREAM_LIMIT_BYTES, name="stream")
    code, watcher, scratch_root, record = streamed
    assert code == 0 and {e["status"] for e in record["fields"].values()} == {"tracked"}
    # the linker received file-backed arrays, never a copy made in memory first (np.asarray(memmap) is not one)
    assert watcher.seen and all(is_file_backed for is_file_backed, _, _ in watcher.seen)
    assert not any(is_file_backed for is_file_backed, _, _ in in_memory[1].seen)
    # and the same arrays the in-memory run gave it: streaming changes nothing tracked
    assert len(watcher.seen) == len(in_memory[1].seen)
    for (_, images, labels), (_, want_images, want_labels) in zip(watcher.seen, in_memory[1].seen):
        assert images.shape == (6, 5, 48, 48) or images.shape[0] <= 6
        assert np.array_equal(images, want_images) and np.array_equal(labels, want_labels)
    assert {f: e["n_cells"] for f, e in record["fields"].items()} == {f: e["n_cells"] for f, e in in_memory[3]["fields"].items()}
    assert list(scratch_root.iterdir()) == []                      # the disk is given back


def test_the_disk_is_given_back_when_the_linker_raises(tmp_path, monkeypatch):
    code, watcher, scratch_root, record = _run_volume(tmp_path, monkeypatch, limit=STREAM_LIMIT_BYTES, fail=True)
    assert watcher.seen and record["fields"]["1"]["status"] == "failed"
    assert record["fields"]["1"]["reason"] == "RuntimeError: linker blew up"
    assert list(scratch_root.iterdir()) == []


def test_a_field_whose_tile_cannot_fit_is_skipped_with_the_figure_and_the_page_says_why(tmp_path, monkeypatch, capsys):
    limit = 100_000                        # one 5-plane, 6-frame window of the whole 48 x 48 field costs 829,440 B
    code, watcher, scratch_root, record = _run_volume(tmp_path, monkeypatch, limit=limit)
    reason = (
        "too large to track: even uncut it needs "
        f"{trk._size_text(829_440)} to be linked and the limit here is {trk._size_text(limit)} (ALLWELL_TRACK_MAX_STACK_GB)"
    )
    assert reason.startswith("too large to track: even uncut it needs 1 MB")
    assert watcher.seen == []              # nothing was linked
    assert {f: (e["status"], e["reason"]) for f, e in record["fields"].items()}["1"] == ("skipped", reason)
    # the step says nothing of it on its own streams: the launcher reads the record and says it once, as one line that
    # is not a partial well's (tests/test_track_untracked_fields.py)
    assert "PARTIAL" not in capsys.readouterr().err
    assert list(scratch_root.iterdir()) == []
    # the page: a well none of whose fields could be tracked says why, in the sentence the step wrote
    well_status = pytest.importorskip("review.features.tracking.collect", reason="the Tracking feature is not in this build").well_status
    from review.data import track_store

    tracks = track_store.load_well_tracks(tmp_path / "run_well", "A01", schema=wf.SCHEMA, sep=wf.SEP)
    shown = well_status(tracks)
    assert shown.kind == "failed" and shown.reason.startswith("tracking skipped (too large to track: ")


def test_the_grid_of_a_streamed_field_is_made_fine_enough_for_one_window_to_fit_the_limit():
    """The limit counts what is resident: one window of a streamed field, not the field."""
    labels = np.zeros((2, 5, 400, 400), dtype=np.int32)
    labels[:, :, 190:210, 190:210] = 1
    centroids = trk.cell_centroids(labels)
    per_px = 2 * 5 * trk.LINK_BYTES_PER_VOXEL
    budget = trk.WindowBudget(limit=90_000 * per_px, bytes_per_px=per_px)
    plan = trk.plan_tiles(centroids, (400, 400), budget=budget)
    assert (plan.rows, plan.cols) == (2, 2)                            # (1, 2)'s 268 x 400 windows are 107,200 px
    assert trk._largest_window_px(plan) == 268 * 268 <= budget.max_px
    assert trk.plan_tiles(centroids, (400, 400)) is None               # with no budget the field is linked whole


def test_the_corrected_stacks_of_a_streamed_field_are_files_with_the_same_pixels(tmp_path, monkeypatch):
    labels = _blobs(3)
    images = (labels * 7).astype(np.uint16)
    drift = np.array([[0.0, 0.0], [2.0, -3.0], [-1.0, 4.0]])
    stacks = trk.FieldStacks(fov="1", timepoints=("T1", "T2", "T3"), labels=labels, images=images, shape_px=(48, 48))
    want = trk.correct_stacks(stacks, drift)
    monkeypatch.setattr("pipeline.nanowell_tiles.local_temp_dir", lambda environ=None: tmp_path)
    scratch = trk.FieldScratch()
    try:
        got = trk.correct_stacks(stacks, drift, scratch)
        assert isinstance(got[0], np.memmap) and isinstance(got[1], np.memmap)
        assert np.array_equal(got[0], want[0]) and np.array_equal(got[1], want[1]) and got[2] == want[2]
        assert got[1].dtype == np.uint16
        del got
    finally:
        scratch.close()
    assert list(tmp_path.iterdir()) == []


# --- K15, round two: the maps, the figures and the budget ---------------------------------------------------------


def _mapped_under(folder) -> list[str]:
    """The lines of ``/proc/self/maps`` that name a file under *folder* (a file unlinked while mapped reads ``(deleted)``)."""
    with open("/proc/self/maps") as maps:
        return [line.strip() for line in maps if str(folder) in line]


needs_proc = pytest.mark.skipif(not os.path.exists("/proc/self/maps"), reason="the maps of this process are read from /proc")


@needs_proc
def test_nothing_is_still_mapped_when_a_streamed_fields_folder_is_removed(tmp_path, monkeypatch):
    """Windows cannot delete a mapped file, and on POSIX a map held past ``close`` is a field's disk held for the next
    field's read. Read at the moment ``close`` runs, with drift correction on so the corrected pair exists too."""
    seen: list[tuple[str, list[str], list[str]]] = []
    real_close = trk.FieldScratch.close

    def close(self):
        folder = self._folder
        seen.append((str(folder), _mapped_under(folder) if folder is not None else [], os.listdir(folder) if folder else []))
        real_close(self)

    monkeypatch.setattr(trk.FieldScratch, "close", close)
    linker = wf.install_stubs(monkeypatch)
    monkeypatch.setattr(trk, "stack_limit_bytes", lambda: STREAM_LIMIT_BYTES)
    scratch_root = tmp_path / "scratch"
    scratch_root.mkdir()
    monkeypatch.setattr("pipeline.nanowell_tiles.local_temp_dir", lambda environ=None: scratch_root)
    in_zip, out_zip = wf.build_well(tmp_path / "well", stack_planes=5, label_planes=5, label_extent=(1, 3))
    drifting = [a for a in wf.argv(in_zip, out_zip, tmp_path / "well" / "tracks", "--z_handling", "volume") if a != "--no_drift"]
    assert trk.main(drifting) == 0
    streamed = [entry for entry in seen if entry[0] != "None"]
    assert streamed and linker.calls, "no field was streamed, so nothing below was measured"
    for folder, mapped, _files in streamed:
        assert mapped == [], f"{len(mapped)} map(s) of {folder} were still held when it was removed: {mapped[:2]}"
    assert list(scratch_root.iterdir()) == []


@needs_proc
def test_the_check_sees_a_map_that_is_held(tmp_path, monkeypatch):
    """The shape of a0056e91c: the field's stacks a local of the caller, so they are mapped when ``close`` runs."""
    monkeypatch.setattr("pipeline.nanowell_tiles.local_temp_dir", lambda environ=None: tmp_path)
    scratch = trk.FieldScratch()
    held = scratch.empty((2, 4, 4), np.uint16)
    assert _mapped_under(scratch._folder), "a live map is not seen, so the test above could not fail"
    del held
    assert _mapped_under(scratch._folder) == []
    scratch.close()


def test_the_scratch_disk_is_asked_for_what_will_be_written(tmp_path, monkeypatch):
    """Without drift correction one pair (labels int32 + images uint16) is written; with it, a second pair is asked for
    when the corrected stacks are about to be."""
    asked: list[int] = []
    real = trk.FieldScratch.require
    monkeypatch.setattr(trk.FieldScratch, "require", lambda self, n: (asked.append(n), real(self, n))[1])
    pair, short_pair = 6 * 5 * 48 * 48 * (4 + 2), 5 * 5 * 48 * 48 * (4 + 2)         # the fixture's fields of 6 and 5 frames
    assert _run_volume(tmp_path, monkeypatch, limit=STREAM_LIMIT_BYTES, name="nodrift")[0] == 0
    assert asked == [pair, short_pair]
    monkeypatch.undo()
    asked.clear()
    monkeypatch.setattr(trk.FieldScratch, "require", lambda self, n: (asked.append(n), real(self, n))[1])
    wf.install_stubs(monkeypatch)
    monkeypatch.setattr(trk, "stack_limit_bytes", lambda: STREAM_LIMIT_BYTES)
    monkeypatch.setattr("pipeline.nanowell_tiles.local_temp_dir", lambda environ=None: tmp_path)
    in_zip, out_zip = wf.build_well(tmp_path / "drift", stack_planes=5, label_planes=5, label_extent=(1, 3))
    drifting = [a for a in wf.argv(in_zip, out_zip, tmp_path / "drift" / "tracks", "--z_handling", "volume") if a != "--no_drift"]
    assert trk.main(drifting) == 0
    assert asked == [pair, pair, short_pair, short_pair]


def test_the_figures_the_streaming_is_sized_by_are_named_once():
    assert trk.TRACKASTRA_BYTES_PER_VOXEL == 8 and trk.LINK_BYTES_PER_VOXEL == 4 + trk.TRACKASTRA_BYTES_PER_VOXEL
    # the figure of the field the plan names: 50 frames of 2048 x 2048, 30 planes, 16-bit
    assert trk.field_memory_bytes(50, (2048, 2048), 2, depth=30) == 125_829_120_000
    assert trk.field_memory_bytes(1, (1, 1), 2) == 2 * (4 + 2) + trk.TRACKASTRA_BYTES_PER_VOXEL


def test_frames_of_one_dtype_keep_it_and_of_two_become_float32_in_both_readings():
    same = [np.zeros((2, 2), np.uint16), np.ones((2, 2), np.uint16)]
    mixed = [np.zeros((2, 2), np.uint16), np.ones((2, 2), np.uint8)]
    assert trk._stack_images(same).dtype == np.uint16 and trk._stack_images(mixed).dtype == np.float32
    assert trk._common_dtype(a.dtype for a in same) == np.uint16 and trk._common_dtype(a.dtype for a in mixed) == np.float32
    assert np.array_equal(trk._stack_images(mixed)[1], np.ones((2, 2), np.float32))


def _streamed(tmp_path, monkeypatch, timepoints=("T1", "T2", "T3"), depth=2, size=48):
    """A streamed volume field of *timepoints* frames (a cell on every plane) whose stacks are real memmap files."""
    monkeypatch.setattr("pipeline.nanowell_tiles.local_temp_dir", lambda environ=None: tmp_path)
    scratch = trk.FieldScratch()
    labels = scratch.empty((len(timepoints), depth, size, size), np.int32)
    images = scratch.empty((len(timepoints), depth, size, size), np.uint16)
    labels[:, :, 10:20, 10:20] = 1
    stacks = trk.FieldStacks(
        fov="1", timepoints=tuple(timepoints), labels=labels, images=images, shape_px=(size, size),
        z_planes=depth, z_plane_indices=tuple(range(depth)), streamed=True,
    )
    return scratch, stacks


class _Stop(Exception):
    pass


def _budget_given(stacks, scratch, monkeypatch, *, drift: bool, limit: int, well=("T1", "T2", "T3", "T4", "T5", "T6")):
    """The ``WindowBudget`` ``track_field`` hands ``plan_tiles`` (the run stops there), or the ``FieldSkipped`` it raised."""
    got = {}

    def plan(centroids, shape_px, *, max_cells, budget):
        got["budget"] = budget
        raise _Stop

    monkeypatch.setattr(trk, "plan_tiles", plan)
    with pytest.raises((_Stop, trk.FieldSkipped)) as caught:
        trk.track_field(stacks, well, mode="greedy", model="ctc", drift_correction=drift, scratch=scratch, limit=limit)
    return got.get("budget"), caught.value


def test_the_window_is_sized_after_the_masks_drift_correction_holds(tmp_path, monkeypatch):
    scratch, stacks = _streamed(tmp_path, monkeypatch)
    try:
        limit = 10_000_000
        resident = (3 + 2) * 48 * 48                  # the (T, Y, X) masks and one frame's (Z, Y, X) copy, a byte each
        assert trk.resident_bytes(stacks, True) == resident == 11_520 and trk.resident_bytes(stacks, False) == 0
        with_drift, _ = _budget_given(stacks, scratch, monkeypatch, drift=True, limit=limit)
        without, _ = _budget_given(stacks, scratch, monkeypatch, drift=False, limit=limit)
        assert without.limit == limit and with_drift.limit == limit - resident
        assert with_drift.bytes_per_px == without.bytes_per_px == 3 * 2 * trk.LINK_BYTES_PER_VOXEL
        assert with_drift.max_px < without.max_px
        # a limit the masks alone use up is a skipped field, in the figure's own words, not a window of nothing, and
        # it is skipped before any mask is built: the drift is never estimated, a frame never corrected
        called: list[str] = []
        for name in ("_drift_masks", "estimate_drift", "correct_stacks", "cell_centroids"):
            real = getattr(trk, name)
            monkeypatch.setattr(trk, name, lambda *a, _n=name, _r=real, **k: (called.append(_n), _r(*a, **k))[1])
        _, skipped = _budget_given(stacks, scratch, monkeypatch, drift=True, limit=resident)
        assert isinstance(skipped, trk.FieldSkipped)
        assert str(skipped) == (
            f"too large to track: the masks drift correction needs come to {trk._size_text(resident)} alone, and the "
            f"limit here is {trk._size_text(resident)} (ALLWELL_TRACK_MAX_STACK_GB); with drift correction off those masks are not built"
        )
        assert called == []
    finally:
        del stacks
        scratch.close()


def test_a_field_split_at_a_gap_is_sized_by_its_longest_run_and_not_by_its_frames(tmp_path, monkeypatch):
    """Four frames in two runs of two (T3 is missing): a window holds two frames, so a reading of the field's four
    frames, or of the well's six, would price the window at twice or three times what it costs."""
    scratch, stacks = _streamed(tmp_path, monkeypatch, timepoints=("T1", "T2", "T4", "T5"))
    try:
        assert [len(run) for run in trk.split_at_gaps(stacks.timepoints, ("T1", "T2", "T3", "T4", "T5", "T6"))] == [2, 2]
        budget, _ = _budget_given(stacks, scratch, monkeypatch, drift=False, limit=10_000_000)
        assert budget.bytes_per_px == 2 * 2 * trk.LINK_BYTES_PER_VOXEL            # 2 frames x 2 planes, not 4 or 6
    finally:
        del stacks
        scratch.close()
