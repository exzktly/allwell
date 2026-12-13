"""The classical segmenter as one 3-D watershed (tracker row V1c).

The fixtures are balls drawn in physical units, so a test can say what the scale should do: the right answer and the
isotropic wrong one differ in ``test_anisotropy_changes_the_split``.
"""
from __future__ import annotations

import numpy as np
import pytest

from pipeline import zstack_volume
from pipeline.classical_segment import peak_footprint, segment_classical, segment_classical_3d
from pipeline.zstack_volume import (
    BUILT_3D, DEFAULT_VOLUME_METHOD, VOLUME_PEAK_FACTOR, VolumeScale, peak_key, plan_volume, segment_volume)
from tests.test_zstack_volume import _args, _record


def _balls(shape, centres, radius_um, z_um, x_um=1.0):
    """A ``ZYX`` volume, 100 inside any ball of *radius_um* about a centre given in voxels, 0 outside; the planes are *z_um*
    apart and the pixels *x_um*."""
    zz, yy, xx = np.indices(shape).astype(float)
    volume = np.zeros(shape, np.float32)
    for cz, cy, cx in centres:
        volume[((zz - cz) * z_um) ** 2 + ((yy - cy) * x_um) ** 2 + ((xx - cx) * x_um) ** 2 <= radius_um ** 2] = 100
    return volume


def _ids(labels):
    return set(np.unique(labels).tolist()) - {0}


def test_two_touching_spheres_are_two_cells():
    volume = _balls((24, 40, 54), [(12, 20, 19), (12, 20, 33)], 8, z_um=1)        # radius 8, centres 14 apart
    labels = segment_classical_3d(volume, VolumeScale(1.0, 1.0, 1.0))
    assert labels.dtype == np.int32 and labels.shape == volume.shape
    assert _ids(labels) == {1, 2}
    for centre in ((12, 20, 19), (12, 20, 33)):
        ball = _balls(volume.shape, [centre], 5, z_um=1) > 0               # the core of each ball, clear of the neck
        assert len(set(np.unique(labels[ball]).tolist())) == 1, "a ball's voxels carry one id"
    assert labels[12, 20, 19] != labels[12, 20, 33]
    assert (labels[volume == 0] == 0).all() and (labels[volume > 0] > 0).all()


def test_anisotropy_changes_the_split():
    # Two balls of radius 10 um, centres 12 um apart along Z, planes 2 um apart: with the scale they are two seeds. Read
    # as isotropic (one plane = one pixel) the same voxels are two flat ellipsoids overlapping into one peak.
    volume = _balls((26, 48, 48), [(10, 24, 24), (16, 24, 24)], 10, z_um=2)
    assert len(_ids(segment_classical_3d(volume, VolumeScale(2.0, 1.0, 1.0)))) == 2
    assert len(_ids(segment_classical_3d(volume, VolumeScale(1.0, 1.0, 1.0)))) == 1


def test_an_empty_volume_is_all_zero():
    labels = segment_classical_3d(np.zeros((5, 16, 16), np.float32), VolumeScale(1.0, 1.0, 1.0))
    assert labels.dtype == np.int32 and labels.shape == (5, 16, 16) and not labels.any()
    assert not segment_classical_3d(np.full((5, 16, 16), 7.0, np.float32), VolumeScale(1.0, 1.0, 1.0)).any()


def test_a_single_blob_without_peaks_falls_back_to_connected_components(monkeypatch):
    import skimage.feature

    monkeypatch.setattr(skimage.feature, "peak_local_max", lambda *a, **k: np.zeros((0, 3), dtype=int))
    volume = _balls((14, 30, 40), [(7, 15, 10), (7, 15, 30)], 5, z_um=1)           # two separate blobs
    labels = segment_classical_3d(volume, VolumeScale(1.0, 1.0, 1.0))
    assert _ids(labels) == {1, 2} and labels.dtype == np.int32
    assert labels[7, 15, 10] != labels[7, 15, 30] and (labels > 0).sum() == (volume > 0).sum()


def test_one_threshold_judges_a_dim_cell_against_the_whole_volume():
    # Otsu over this volume falls at 45.1: the ball at 45 is background beside two at 100, though alone it would be a cell.
    shape = (14, 40, 40)
    volume = _balls(shape, [(7, 10, 10), (7, 10, 26)], 5, z_um=1) + _balls(shape, [(7, 30, 30)], 5, z_um=1) * 0.45
    labels = segment_classical_3d(volume, VolumeScale(1.0, 1.0, 1.0))
    assert _ids(labels) == {1, 2} and labels[7, 30, 30] == 0
    assert _ids(segment_classical_3d(volume[:, 20:, 20:], VolumeScale(1.0, 1.0, 1.0))) == {1}, "alone it is a cell"


def test_the_footprint_reaches_five_pixels_in_plane_and_the_same_distance_in_z():
    assert peak_footprint(VolumeScale(1.0, 1.0, 1.0)).shape == (11, 11, 11)
    assert peak_footprint(VolumeScale(2.5, 1.0, 1.0)).shape == (5, 11, 11)         # round(5 / 2.5) = 2 planes each way
    assert peak_footprint(VolumeScale(0.5, 1.0, 1.0)).shape == (21, 11, 11)        # a finer Z reaches more planes
    assert peak_footprint(VolumeScale(50.0, 1.0, 1.0)).shape == (3, 11, 11)        # never under one plane


def test_a_scale_with_an_unknown_length_is_refused():
    with pytest.raises(ValueError, match="Z step and the pixel size"):
        segment_classical_3d(np.ones((3, 8, 8), np.float32), VolumeScale(None, 1.0, 1.0))


def test_classical_default_is_3d_and_falls_back_without_a_z_step():
    assert DEFAULT_VOLUME_METHOD["classical_threshold"] == "3d" and "classical_threshold" in BUILT_3D
    plan = plan_volume(_args(), _record(), depth=11)
    assert plan.volume_method == "3d" and plan.fallbacks == ()
    plan = plan_volume(_args(), _record(step=None), depth=11)
    assert plan.volume_method == "linked"
    assert plan.fallbacks == ({"option": "volume_method", "asked": "3d", "used": "linked", "reason": "no Z step"},)
    assert plan_volume(_args(z_volume_method="linked"), _record(), depth=11).volume_method == "linked"
    assert plan_volume(_args(segmentation_method="stardist_nuclei"), _record(), depth=11).volume_method == "linked"


def test_segment_volume_runs_the_3d_watershed_and_never_the_per_plane_segmenter():
    volume = _balls((26, 48, 48), [(10, 24, 24), (16, 24, 24)], 10, z_um=2)
    plan = plan_volume(_args(), _record(step=2.0, pixel=1.0, planes=26), depth=26)
    assert plan.volume_method == "3d"

    def per_plane(**_):
        raise AssertionError("a 3-D run segmented a plane in 2-D")

    labels = segment_volume(per_plane, plan, "classical_threshold", volume, [])
    assert np.array_equal(labels, segment_classical_3d(volume, plan.scale)) and len(_ids(labels)) == 2
    linked = plan_volume(_args(z_volume_method="linked"), _record(step=2.0, pixel=1.0, planes=26), depth=26)
    assert len(_ids(segment_volume(lambda **k: (segment_classical(k["nir_corr"]),), linked, "classical_threshold", volume,
                                   []))) != 0


def test_the_resolved_method_is_in_the_digest(tmp_path, monkeypatch):
    """The same plate and record, once with no ``--z_volume_method`` (resolved to this row's default, ``3d``) and once with
    ``linked`` typed: the key each well is computed under differs, so ``main`` wrote the resolved method before the digest and
    an incremental run cannot merge two segmenters. A key made before resolving would be one key for both."""
    import process_microscopy as pm
    from tests._pipeline_plate import run_main
    from tests.test_zstack_volume import _RUN, _plate

    keys, real = [], pm.process_well_zip_task

    def spy(*args, **kwargs):
        keys.append(args[11])                      # settings_key, the twelfth positional argument
        return real(*args, **kwargs)

    monkeypatch.setattr(pm, "process_well_zip_task", spy)
    for name, extra in (("default", ()), ("linked", ("--z_volume_method", "linked"))):
        run = tmp_path / name
        run.mkdir()
        assert run_main(monkeypatch, _plate(run, _record(step=0.5, pixel=0.65, planes=5)), extra=(*_RUN, *extra)) == 0
    assert len(keys) == 2 and all(keys) and keys[0] != keys[1]


def test_each_method_has_a_peak_factor_and_the_run_is_held_to_its_own():
    assert set(VOLUME_PEAK_FACTOR) >= {"linked", "classical_3d"}
    three_d = plan_volume(_args(), _record(), depth=11)
    linked = plan_volume(_args(z_volume_method="linked"), _record(), depth=11)
    assert peak_key(three_d, "classical_threshold") == "classical_3d"
    assert peak_key(linked, "classical_threshold") == "linked" and peak_key(three_d, "stardist_nuclei") == "linked"
    assert zstack_volume.fit_workers(8, 100, 10_000, "classical_3d")[0] != zstack_volume.fit_workers(8, 100, 10_000)[0]
