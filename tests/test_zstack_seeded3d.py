"""The seeded watershed of a volume (tracker row V1d): linked 3-D nuclei seed one 3-D watershed of the cytoplasm.

StarDist is not installed in the test stack, so the nuclei of each plane come through the seam the other seeded-watershed
tests use: ``pipeline.stardist._segment_stardist_nuclei`` is replaced with the canned label image of the plane being
segmented. The watershed, the thresholds, the linking, the dispatch and the field record are the real ones, and the groups
run through ``process_microscopy.process_image_group`` the way a run's do. Nothing here proves anything about
``predict_instances``.
"""
from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile
from scipy import ndimage as ndi

import pipeline.stardist as sd
import process_microscopy as pm
from pipeline import zstack_volume
from pipeline.cli_args import build_parser, z_options_from_args
from pipeline.zstack import ZSpec
from pipeline.zstack_link import link_planes
from pipeline.zstack_volume import BUILT_3D, SEEDED_ENGINE, VolumePlan, VolumeScale, plan_volume
from util.acquisition_record import new_record, new_timepoint

SIZE = 64
SCALE = VolumeScale(z_um=1.0, y_um=1.0, x_um=1.0)


def _nuclei_per_plane(monkeypatch, planes):
    """Stub StarDist: the k-th call (planes are segmented in order) returns ``planes[k]``."""
    calls = iter(planes)
    monkeypatch.setattr(sd, "_segment_stardist_nuclei", lambda _img: next(calls).copy())


def _disc(cy, cx, r, shape=(SIZE, SIZE)):
    yy, xx = np.mgrid[:shape[0], :shape[1]]
    return (yy - cy) ** 2 + (xx - cx) ** 2 < r ** 2


# -- the marker builder -------------------------------------------------------------------------------------------------


def _markers_the_old_way(labels, min_area):
    """The 2-D implementation as it was before it took any number of axes, copied here as the oracle."""
    ids, areas = sd._label_areas(labels)
    keep = ids[areas >= int(min_area)]
    markers = np.zeros(labels.shape, dtype=np.int32)
    if keep.size == 0:
        return markers, 0, int(ids.size)
    centres = np.asarray(ndi.center_of_mass(np.ones(labels.shape, dtype=np.uint8), labels, keep),
                         dtype=float).reshape(-1, 2)
    centres = centres[np.isfinite(centres).all(axis=1)]
    ys = np.clip(np.rint(centres[:, 0]).astype(np.int64), 0, labels.shape[0] - 1)
    xs = np.clip(np.rint(centres[:, 1]).astype(np.int64), 0, labels.shape[1] - 1)
    markers[ys, xs] = np.arange(1, ys.size + 1, dtype=np.int32)
    return markers, int(ys.size), int(ids.size) - int(keep.size)


def test_nucleus_seed_markers_is_unchanged_in_2d():
    rng = np.random.default_rng(3)
    labels = np.zeros((48, 52), np.int32)
    for i in range(1, 9):
        cy, cx, r = rng.integers(4, 44), rng.integers(4, 48), rng.integers(1, 5)
        labels[_disc(cy, cx, r, labels.shape)] = i * 3          # non-contiguous ids, overlaps overwrite
    labels[0, 0] = 99                                            # a one-pixel nucleus on the border
    for min_area in (1, 8, 30):
        want = _markers_the_old_way(labels, min_area)
        got = sd.nucleus_seed_markers(labels, min_area)
        assert got[0].dtype == want[0].dtype and np.array_equal(got[0], want[0])
        assert got[1:] == want[1:]


def _two_nuclei_3d():
    labels = np.zeros((4, 16, 40), np.int32)
    labels[1:4, 10:13, 20:23] = 1            # centroid (z, y, x) = (2, 11, 21), 9 px per plane
    labels[0, 4:7, 29:32] = 2                # centroid (0, 5, 30), 9 px, one plane
    return labels


def test_seed_markers_in_3d_sit_at_each_nucleus_voxel_centroid():
    markers, n, small = sd.nucleus_seed_markers(_two_nuclei_3d(), 9)
    assert (n, small) == (2, 0)
    assert np.argwhere(markers == 1).tolist() == [[2, 11, 21]]
    assert np.argwhere(markers == 2).tolist() == [[0, 5, 30]]
    assert int(np.count_nonzero(markers)) == 2


def test_a_nucleus_is_kept_by_its_largest_plane_not_its_voxel_count():
    labels = np.zeros((4, 10, 10), np.int32)
    labels[:, 3:5, 3:5] = 1                  # 4 px on each of 4 planes: 16 voxels
    labels[1, 6:9, 6:9] = 2                  # 9 px on one plane
    markers, n, small = sd.nucleus_seed_markers(labels, 5)
    assert (n, small) == (1, 1), "the deep nucleus has 16 voxels but never more than 4 px on a plane"
    assert np.argwhere(markers == 1).tolist() == [[1, 7, 7]]
    assert sd.seed_nucleus_labels(labels, 5).tolist() == np.where(labels == 2, 1, 0).tolist()


# -- the touching-in-Z fixture: where the options differ ----------------------------------------------------------------


def _write_stack(path: Path, stack) -> None:
    tifffile.imwrite(path, np.asarray(stack, np.uint16), photometric="minisblack")


def _group(tmp_path: Path, nir, cyto, *, min_area=5):
    nuc, gfp = tmp_path / "exp_DAPI_C01_F001_0h.tif", tmp_path / "exp_GFP_C01_F001_0h.tif"
    _write_stack(nuc, nir)
    _write_stack(gfp, cyto)
    return nuc, [gfp], ["GFP"], min_area


def _run(tmp_path, nir, cyto, method, *, scale=SCALE, min_area=5):
    nuc, fluor, tokens, min_area = _group(tmp_path, nir, cyto, min_area=min_area)
    return pm.process_image_group(
        nuc, fluor, tokens, tmp_path, "DAPI", False, 50, [False], [30], schema=["experiment", "channel", "well", "fov", "timepoint"],
        sep="_", segmentation_method=SEEDED_ENGINE, cytoplasm_token="GFP", min_nucleus_area_px=min_area,
        z_spec=ZSpec("volume"), volume_plan=VolumePlan(method, "per_plane", scale), background_method="none",
        save_tophat_images=False)


def _touching():
    """Two cells whose nuclei are disjoint (A on plane 0 at x=24, B on plane 1 at x=40) and whose cytoplasm is a slab on each
    plane, the second shifted 6 px: the two slabs overlap by IoU 34/46 = 0.74, so linking the cytoplasm by overlap joins them."""
    nuclei = np.zeros((2, SIZE, SIZE), np.int32)
    nuclei[0][_disc(32, 24, 4)] = 1
    nuclei[1][_disc(32, 40, 4)] = 1
    cyto = np.zeros((2, SIZE, SIZE), np.float32)
    cyto[0, 20:44, 10:50] = 900
    cyto[1, 20:44, 16:56] = 900
    return nuclei, cyto


def test_two_cells_touching_in_z_stay_two_with_3d_seeds(tmp_path, monkeypatch):
    nuclei, cyto = _touching()
    _nuclei_per_plane(monkeypatch, nuclei)
    records, _ = _run(tmp_path, np.zeros_like(cyto), cyto, "3d")
    assert len(records) == 2, "one row per nucleus's cell: the cytoplasm slabs were not linked by overlap"
    # The reason this is the default: seeding each plane's own watershed and linking its cytoplasm labels merges the cells.
    _nuclei_per_plane(monkeypatch, nuclei)
    per_plane = [sd._segment_stardist_seeded_watershed_cell(
        np.zeros((SIZE, SIZE), np.float32), cyto[z], 30, 5)[0] for z in range(2)]
    assert np.unique(link_planes(per_plane)).tolist() == [0, 1], "plane linking of the cytoplasm gives one merged id"


def test_the_linked_option_links_nuclei_only_so_touching_cytoplasm_does_not_merge(tmp_path, monkeypatch):
    nuclei, cyto = _touching()
    _nuclei_per_plane(monkeypatch, nuclei)
    records, _ = _run(tmp_path, np.zeros_like(cyto), cyto, "linked")
    assert len(records) == 2


def test_the_3d_watershed_labels_each_cell_with_its_nucleus_number(monkeypatch):
    nuclei, cyto = _touching()
    _nuclei_per_plane(monkeypatch, nuclei)
    labels, points, _, mask, seeds = sd.segment_seeded_volume(np.zeros_like(cyto), cyto, 30, 5, SCALE)
    assert np.argwhere(points == 1).tolist() == [[0, 32, 24]] and np.argwhere(points == 2).tolist() == [[1, 32, 40]]
    assert sorted(np.unique(labels[mask]).tolist()) == [1, 2]
    assert int(labels[0, 32, 12]) == 1 and int(labels[1, 32, 54]) == 2
    assert np.array_equal(seeds > 0, nuclei > 0) and set(np.unique(seeds)) == {0, 1, 2}


# -- one threshold over the stack ---------------------------------------------------------------------------------------


def _dim_plane():
    nuclei = np.zeros((2, SIZE, SIZE), np.int32)
    nuclei[0][_disc(32, 32, 5)] = 1
    nuclei[1][_disc(32, 32, 5)] = 1
    cyto = np.zeros((2, SIZE, SIZE), np.float32)
    cyto[0][_disc(32, 32, 10)] = 1000.0
    cyto[1][_disc(32, 32, 10)] = 40.0
    return nuclei, cyto


def test_one_threshold_over_the_stack(monkeypatch):
    nuclei, cyto = _dim_plane()
    disc = int(_disc(32, 32, 10).sum())
    _nuclei_per_plane(monkeypatch, nuclei)
    labels, _, _, mask, _ = sd.segment_seeded_volume(np.zeros_like(cyto), cyto, 30, 5, SCALE)
    assert (int(mask[0].sum()), int(mask[1].sum())) == (disc, 0), "the stack's one threshold drops the dim plane"
    assert not labels[1].any()
    _nuclei_per_plane(monkeypatch, nuclei)
    labels, _, _, mask, _ = sd.segment_seeded_linked(np.zeros_like(cyto), cyto, 30, 5)
    assert (int(mask[0].sum()), int(mask[1].sum())) == (disc, disc), "each plane keeps its own threshold when linked"
    assert labels[0, 32, 32] == labels[1, 32, 32] == 1


# -- the shortfall is in the record -------------------------------------------------------------------------------------


def _one_inside_one_outside():
    nuclei = np.zeros((2, SIZE, SIZE), np.int32)
    for z in range(2):
        nuclei[z][_disc(20, 20, 4)] = 1          # in the cytoplasm
        nuclei[z][_disc(48, 48, 4)] = 2          # where there is none
    cyto = np.zeros((2, SIZE, SIZE), np.float32)
    for z in range(2):
        cyto[z][_disc(20, 20, 12)] = 900
    return nuclei, cyto


def test_seeds_outside_the_mask_are_counted_in_the_field_record(tmp_path, monkeypatch, caplog):
    nuclei, cyto = _one_inside_one_outside()
    _nuclei_per_plane(monkeypatch, nuclei)
    with caplog.at_level(logging.WARNING):
        records, quality = _run(tmp_path, np.zeros_like(cyto), cyto, "3d")
    assert len(records) == 1 and quality["seeds_outside_mask"] == 1
    assert "1 of 2 watershed seed voxel(s) fall outside the cytoplasm mask" in caplog.text
    caplog.clear()
    _nuclei_per_plane(monkeypatch, nuclei)
    with caplog.at_level(logging.WARNING):
        _, quality = _run(tmp_path, np.zeros_like(cyto), cyto, "linked")
    assert quality["seeds_outside_mask"] == 1, "a per-nucleus count: one nucleus grew no cell, on either of its two planes"
    assert "1 of 2 watershed seed(s) fall outside the cytoplasm mask" in caplog.text, caplog.text


def test_the_2d_path_records_seeds_outside_the_mask_and_other_engines_record_none(tmp_path, monkeypatch):
    nuclei, cyto = _one_inside_one_outside()
    monkeypatch.setattr(sd, "_segment_stardist_nuclei", lambda _img: nuclei[0].copy())
    monkeypatch.setattr(pm, "_segment_stardist_nuclei", lambda _img: nuclei[0].copy())    # the orchestrator's own import
    _write_stack(tmp_path / "exp_DAPI_C01_F001_0h.tif", np.zeros((SIZE, SIZE)))
    _write_stack(tmp_path / "exp_GFP_C01_F001_0h.tif", cyto[0])
    common = dict(schema=["experiment", "channel", "well", "fov", "timepoint"], sep="_", background_method="none",
                  save_tophat_images=False, min_nucleus_area_px=5)
    nuc, gfp = tmp_path / "exp_DAPI_C01_F001_0h.tif", tmp_path / "exp_GFP_C01_F001_0h.tif"
    _, quality = pm.process_image_group(nuc, [gfp], ["GFP"], tmp_path, "DAPI", False, 50, [False], [30],
                                        segmentation_method=SEEDED_ENGINE, cytoplasm_token="GFP", **common)
    assert quality["seeds_outside_mask"] == 1
    _, quality = pm.process_image_group(nuc, [gfp], ["GFP"], tmp_path, "DAPI", False, 50, [False], [30],
                                        segmentation_method="stardist_nuclei", **common)
    assert quality["seeds_outside_mask"] is None


# -- the default ---------------------------------------------------------------------------------------------------------


def _args(**kw):
    base = dict(segmentation_method=SEEDED_ENGINE, z_handling="volume", z_plane_index=None, z_range_index=None,
                z_step_every=None, z_volume_method=None, z_step_um=None, pixel_size_um=None)
    return SimpleNamespace(**{**base, **kw})


def _record(step):
    record = new_record()
    tp = new_timepoint()
    tp.update(z_step_um=step, z_planes=5, z_import="kept", z_plane_indices_kept=None, pixel_size_um={"x": 0.65, "y": 0.65})
    record["timepoints"]["0h"] = tp
    record["tiles"].append({"well": "C01", "field": "F001", "timepoint": "0h", "mosaic_xy_px": None, "stage_xy_um": None,
                            "source_file": None})
    return record


def test_seeded_default_is_3d_and_falls_back_without_a_z_step():
    assert SEEDED_ENGINE in BUILT_3D
    plan = plan_volume(_args(), _record(0.5), depth=5)
    assert (plan.volume_method, plan.fallbacks) == ("3d", ())
    plan = plan_volume(_args(), _record(None), depth=5)
    assert plan.volume_method == "linked"
    assert plan.fallbacks == ({"option": "volume_method", "asked": "3d", "used": "linked", "reason": "no Z step"},)
    assert plan_volume(_args(z_volume_method="linked"), _record(0.5), depth=5).volume_method == "linked"


def test_asking_3d_of_the_seeded_watershed_is_accepted_at_the_command_line():
    args = build_parser().parse_args(["--input_dir", "a", "--output_dir", "b", "--z_handling", "volume",
                                      "--segmentation_method", SEEDED_ENGINE, "--z_volume_method", "3d"])
    z_options_from_args(args, pytest.fail)
    assert args.z_volume_method == "3d"
    assert zstack_volume.DEFAULT_VOLUME_METHOD[SEEDED_ENGINE] == "3d"


# -- 3d and linked told apart by structure, through the group -----------------------------------------------------------


def test_the_group_under_3d_uses_the_stacks_one_threshold_and_under_linked_each_planes_own(tmp_path, monkeypatch):
    nuclei, cyto = _dim_plane()
    disc = int(_disc(32, 32, 10).sum())
    _nuclei_per_plane(monkeypatch, nuclei)
    records, _ = _run(tmp_path, np.zeros_like(cyto), cyto, "3d")
    assert [r["gfp_total_intensity"] for r in records] == [1000.0 * disc], "the dim plane has no voxel under one threshold"
    _nuclei_per_plane(monkeypatch, nuclei)
    records, _ = _run(tmp_path, np.zeros_like(cyto), cyto, "linked")
    assert [r["gfp_total_intensity"] for r in records] == [1040.0 * disc], "linked keeps the dim plane's own threshold"


# -- the distance is measured in micrometres ----------------------------------------------------------------------------


def _slab_fixture():
    """A fat middle plane and two narrow outer planes, one seed at each end of the middle plane. With the plane step 7.7
    pixels deep (5 um over 0.65 um) the outer planes are far from the middle one, so the split between the seeds falls at
    a different place than it does when a plane step is taken to be one pixel."""
    nuclei = np.zeros((3, 24, 60), np.int32)
    nuclei[1, 11:14, 11:14] = 1
    nuclei[1, 11:14, 46:49] = 2
    cyto = np.zeros((3, 24, 60), np.float32)
    cyto[1, 6:18, 2:58] = 900
    cyto[0, 9:15, 2:32] = 900
    cyto[2, 9:15, 2:32] = 900
    return nuclei, cyto


def test_the_3d_distance_is_sampled_in_micrometres_not_voxels(monkeypatch):
    nuclei, cyto = _slab_fixture()
    for scale, left in ((VolumeScale(5.0, 0.65, 0.65), 672), (VolumeScale(0.65, 0.65, 0.65), 825)):
        _nuclei_per_plane(monkeypatch, nuclei)
        labels, _, _, mask, _ = sd.segment_seeded_volume(np.zeros_like(cyto), cyto, 40, 5, scale)
        assert (int((labels == 1).sum()), int((labels == 2).sum())) == (left, int(mask.sum()) - left), scale


# -- the 2-D seeded function says what it said ---------------------------------------------------------------------------


def test_the_2d_seeded_function_logs_its_two_sentences_unchanged(monkeypatch, caplog):
    labels = np.zeros((SIZE, SIZE), np.int32)
    labels[_disc(20, 20, 4)] = 1
    labels[_disc(48, 48, 4)] = 2
    labels[2, 2] = 3
    cyto = np.zeros((SIZE, SIZE), np.float32)
    cyto[_disc(20, 20, 12)] = 900
    monkeypatch.setattr(sd, "_segment_stardist_nuclei", lambda _img: labels.copy())
    sd.set_fov_label("A01_f1_t0")
    with caplog.at_level(logging.INFO, logger="process_microscopy"):
        sd._segment_stardist_seeded_watershed_cell(np.zeros_like(cyto), cyto, 30, 5)
    lines = [r.getMessage() for r in caplog.records]
    assert "  seg A01_f1_t0: 1 nucleus/nuclei below min_nucleus_area_px=5 were not seeded (2 seed(s) planted)." in lines
    assert ("  seg A01_f1_t0: 1 of 2 watershed seed(s) fall outside the cytoplasm mask and are dropped — "
            "those nuclei produce no cell.") in lines
