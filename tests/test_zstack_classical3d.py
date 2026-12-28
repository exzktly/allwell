"""The classical segmenter as one 3-D watershed.

The fixtures are balls drawn in physical units, so a test can say what the scale should do: the right answer and the
isotropic wrong one differ in ``test_anisotropy_changes_the_split``.
"""
from __future__ import annotations

import numpy as np
import pytest

from pipeline import zstack_volume
from pipeline import classical_segment
from pipeline.classical_segment import peak_footprint, segment_classical, segment_classical_3d
from pipeline.zstack_volume import (
    BUILT_3D, DEFAULT_VOLUME_METHOD, PEAK_KEY_3D, VOLUME_PEAK_FACTOR, VolumeScale, peak_key, plan_volume, segment_volume)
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
    from scipy import ndimage as ndi
    inside = volume > 0                    # the smoothing moves the foreground edge by under a voxel, never further
    assert (labels[~ndi.binary_dilation(inside)] == 0).all() and (labels[ndi.binary_erosion(inside)] > 0).all()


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
    assert labels[7, 15, 10] != labels[7, 15, 30]
    # Li's threshold on the smoothed volume (10.2 of 100) lies low on the blobs' blurred edge: every voxel of a blob is labelled
    # and the labels extend a voxel or so beyond it (1,598 voxels for 1,030; Otsu's 33 labelled exactly the 1,030).
    assert ((volume > 0) <= (labels > 0)).all() and (labels > 0).sum() == 1598


def test_one_threshold_judges_a_dim_cell_against_the_whole_volume():
    # Li's threshold over the smoothed volume is 12.9 when two balls at 100 sit beside one at 10: that ball is background, though
    # alone it would be a cell (Otsu's 33 also lost a ball at 30, which Li, at 9.3, keeps).
    shape = (14, 40, 40)
    bright = _balls(shape, [(7, 10, 10), (7, 10, 26)], 5, z_um=1)
    dim = _balls(shape, [(7, 30, 30)], 5, z_um=1)
    labels = segment_classical_3d(bright + dim * 0.10, VolumeScale(1.0, 1.0, 1.0))
    assert _ids(labels) == {1, 2} and labels[7, 30, 30] == 0
    assert _ids(segment_classical_3d((bright + dim * 0.10)[:, 20:, 20:], VolumeScale(1.0, 1.0, 1.0))) == {1}, "alone it is a cell"
    kept = segment_classical_3d(bright + dim * 0.30, VolumeScale(1.0, 1.0, 1.0))
    assert _ids(kept) == {1, 2, 3} and kept[7, 30, 30] > 0, "a ball at 30 % is a cell beside two at 100"


def test_the_footprint_reaches_eight_micrometres_in_plane_and_in_z():
    assert peak_footprint(VolumeScale(1.0, 1.0, 1.0)).shape == (17, 17, 17)
    assert peak_footprint(VolumeScale(2.5, 1.0, 1.0)).shape == (7, 17, 17)         # round(8 / 2.5) = 3 planes each way
    assert peak_footprint(VolumeScale(0.5, 1.0, 1.0)).shape == (33, 17, 17)        # a finer Z reaches more planes
    assert peak_footprint(VolumeScale(50.0, 1.0, 1.0)).shape == (3, 17, 17)        # never under one plane
    assert peak_footprint(VolumeScale(1.0, 0.202, 0.202)).shape == (17, 81, 81)    # a fine pixel reaches more of them: 40 px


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
    assert set(VOLUME_PEAK_FACTOR) >= {"linked", "classical_3d_spacing", "classical_3d_h_maxima"}
    assert (VOLUME_PEAK_FACTOR["classical_3d_spacing"], VOLUME_PEAK_FACTOR["classical_3d_h_maxima"]) == (24.0, 40.0)
    three_d = plan_volume(_args(), _record(), depth=11)
    linked = plan_volume(_args(z_volume_method="linked"), _record(), depth=11)
    assert peak_key(three_d, "classical_threshold") == "classical_3d_h_maxima" == peak_key(three_d, "classical_threshold", "h_maxima")
    assert peak_key(three_d, "classical_threshold", "spacing") == "classical_3d_spacing", "the worker planner reads the seed rule"
    assert peak_key(linked, "classical_threshold") == "linked" and peak_key(linked, "stardist_nuclei") == "linked"
    assert zstack_volume.fit_workers(8, 100, 10_000, "classical_3d_h_maxima")[0] != zstack_volume.fit_workers(8, 100, 10_000)[0]
    assert (zstack_volume.fit_workers(8, 100, 10_000, "classical_3d_spacing")[0]
            > zstack_volume.fit_workers(8, 100, 10_000, "classical_3d_h_maxima")[0]), "a spacing run fits more wells than an h_maxima one"


def test_a_cylinder_through_every_plane_is_one_cell():
    # A nucleus taller than the stack has a distance that is flat along Z; one seed per voxel of that plateau cut it into one
    # cell per plane (peak_local_max, minimum spacing one voxel: 11 cells here).
    yy, xx = np.indices((64, 64))
    volume = np.zeros((11, 64, 64), np.float32)
    volume[:, (yy - 32) ** 2 + (xx - 32) ** 2 <= 100] = 100
    labels = segment_classical_3d(volume, VolumeScale(0.5, 0.65, 0.65))
    assert _ids(labels) == {1} and ((volume > 0) <= (labels > 0)).all() and (labels > 0).sum() == 4147, "the 3,487 voxels and a rim"
    # The same cylinder with its brightness varying 10 % voxel to voxel (the mask is the same; a wrong seed rule that read the
    # image and not the distance would split it) and with a speckle of dropped voxels on its rim: 20 % of them, which moves Li's
    # mask by 20 voxels of 4,147 and leaves one cell. A larger speckle can split it: `_seeds` has a fragility of its own, tied
    # distance maxima that are not joined, which depends on the seed and on how much of the rim is dropped, and it is the same
    # under Otsu (measured over seeds 0-5 and a dropped fraction of 0.10 to 0.40: Otsu splits 6 of 36 and Li 7 of 36; at 20 % Otsu
    # splits this test's own seed into two). The fixture uses a value at which this seed does not split under Li.
    rng = np.random.default_rng(1)
    noisy = volume * (1 + 0.1 * rng.random(volume.shape)).astype(np.float32)
    rim = (volume > 0) & ((yy - 32) ** 2 + (xx - 32) ** 2 >= 90) & (rng.random(volume.shape) < 0.2)
    noisy[rim] = 0
    assert _ids(segment_classical_3d(noisy, VolumeScale(0.5, 0.65, 0.65))) == {1}


def test_a_box_is_one_cell():
    volume = np.zeros((15, 60, 60), np.float32)
    volume[3:12, 20:40, 15:45] = 100                      # 9 x 20 x 30: a flat-topped ridge of distance maxima
    assert _ids(segment_classical_3d(volume, VolumeScale(1.0, 1.0, 1.0))) == {1}


def test_a_plateau_is_joined_diagonally():
    # A box 16 px wide and 50 long turned 45 degrees in XY, through 11 planes: its distance ridge is a staircase of voxels
    # touching only at their corners. 26-connected it is one seed; with face connectivity only (the default structure) 25.
    yy, xx = np.indices((90, 90)).astype(float)
    along, across = (xx - 45 + yy - 45) / 2 ** 0.5, (xx - 45 - (yy - 45)) / 2 ** 0.5
    volume = np.zeros((11, 90, 90), np.float32)
    volume[:, (np.abs(along) <= 25) & (np.abs(across) <= 8)] = 100
    scale = VolumeScale(1.0, 1.0, 1.0)
    mask = volume > 0
    from scipy import ndimage as ndi
    distance = ndi.distance_transform_edt(mask, sampling=(1.0, 1.0, 1.0))
    assert _ids(classical_segment._seeds(distance, mask, scale)) == {1}
    assert _ids(segment_classical_3d(volume, scale)) == {1}


def test_a_nucleus_cut_by_the_first_plane_keeps_its_seed():
    # Half a ball (its centre is on plane 0) beside a whole one. With the border excluded the whole ball alone is seeded and the
    # watershed, limited to the mask, leaves the half ball unlabelled; with no seed anywhere it would fall back to connected
    # components and a border rule would pass unseen, which is why the second ball is here.
    volume = _balls((24, 40, 70), [(0, 20, 15), (12, 20, 52)], 8, z_um=1)
    labels = segment_classical_3d(volume, VolumeScale(1.0, 1.0, 1.0))
    assert _ids(labels) == {1, 2}
    assert labels[0, 20, 15] > 0 and labels[12, 20, 52] > 0 and labels[0, 20, 15] != labels[12, 20, 52]
    assert (labels[volume > 0] > 0).all(), "every foreground voxel is in some cell"


def _dumbbell():
    """A ball of 18 um across and one of 12 um, their centres 14 um apart along Z (planes 2 um apart, pixels 1 um), joined by a
    4 um neck: the small ball's distance peak (6) is the largest within 8 um of it, and the large ball's (9) is 14 um away."""
    zz, yy, xx = np.indices((36, 48, 48)).astype(float)
    volume = np.zeros(zz.shape, np.float32)
    for cz, radius in ((10, 9), (17, 6)):
        volume[((zz - cz) * 2) ** 2 + (yy - 24) ** 2 + (xx - 24) ** 2 <= radius ** 2] = 100
    volume[10:18][:, (yy[0] - 24) ** 2 + (xx[0] - 24) ** 2 <= 4] = 100
    return volume


def test_the_segmenter_uses_the_anisotropic_footprint():
    # (the footprint is the ``spacing`` seed rule's, so that rule is asked for)
    # Planes 2 um apart: the footprint reaches 4 planes (8 um) in Z, so the small ball's peak, 14 um from the large one's, stands
    # alone: two cells. A footprint of the same XY radius that reaches 8 planes (16 um, the isotropic one) contains the large
    # ball's higher peak and removes the small one: one cell.
    assert len(_ids(segment_classical_3d(_dumbbell(), VolumeScale(2.0, 1.0, 1.0), seeds="spacing"))) == 2
    assert peak_footprint(VolumeScale(2.0, 1.0, 1.0)).shape == (9, 17, 17)


def test_an_isotropic_footprint_would_have_removed_that_peak(monkeypatch):
    """The partner of the test above, so that it cannot pass for the wrong reason: the same volume with the footprint swapped
    for the isotropic one is one cell."""
    real = classical_segment.peak_footprint
    monkeypatch.setattr(classical_segment, "peak_footprint", lambda scale: real(VolumeScale(1.0, 1.0, 1.0)))
    assert len(_ids(segment_classical_3d(_dumbbell(), VolumeScale(2.0, 1.0, 1.0), seeds="spacing"))) == 1
    # The default rule needs no footprint: it splits the dumbbell at its neck whichever footprint is in force.
    assert len(_ids(segment_classical_3d(_dumbbell(), VolumeScale(2.0, 1.0, 1.0)))) == 2


def _the_base_segment_classical(image):
    """``segment_classical`` as it was before the shared tail was extracted (copied from the V1b tree), the oracle; its threshold is
    Li's, which the segmenter moved to from Otsu, so that what it pins is still the extraction and nothing else."""
    from scipy import ndimage as ndi
    from skimage.feature import peak_local_max
    from skimage.filters import threshold_li
    from skimage.measure import label as _label
    from skimage.segmentation import watershed

    img = np.asarray(image, dtype=np.float32)
    try:
        thresh = threshold_li(img)
    except ValueError:
        thresh = float(np.mean(img))
    mask = img > thresh
    if not np.any(mask):
        return np.zeros(img.shape, dtype=np.int32)
    distance = ndi.distance_transform_edt(mask)
    coords = peak_local_max(distance, min_distance=5, labels=mask)
    markers = np.zeros(distance.shape, dtype=np.int32)
    for i, (y, x) in enumerate(coords, start=1):
        markers[y, x] = i
    if markers.max() == 0:
        return _label(mask).astype(np.int32)
    return np.asarray(watershed(-distance, markers=markers, mask=mask), dtype=np.int32)


def test_the_two_d_segmenter_is_byte_identical_to_the_base():
    rng = np.random.default_rng(3)
    yy, xx = np.indices((90, 120))
    image = rng.random((90, 120)).astype(np.float32) * 20
    for cy, cx, r in ((30, 30, 14), (30, 50, 14), (60, 90, 18), (70, 30, 6)):      # two touching, a large, a small
        image[(yy - cy) ** 2 + (xx - cx) ** 2 <= r * r] += 100
    for cy, cx in ((15, 95), (75, 55)):          # a pair of disks 4 px apart (one seed at min_distance 5) and one 5 px apart (two)
        for shift in (0, 4 if cy == 15 else 5):
            image[(yy - cy) ** 2 + (xx - cx - shift) ** 2 <= 64] += 100
    single = np.zeros((40, 40), np.float32)
    single[10:30, 10:30] = 5                                   # one blob
    edge = np.zeros((40, 40), np.float32)
    edge[1:5, 1:5] = 5
    edge[1:5, 30:34] = 5                           # two blobs within 5 px of the edge: no seed, so connected components
    assert _ids(_the_base_segment_classical(edge)) == {1, 2}
    for case in (image, single, edge, np.zeros((20, 20), np.float32), np.full((20, 20), 3, np.float32)):
        got, want = segment_classical(case, None, seeds="spacing"), _the_base_segment_classical(case)
        assert got.dtype == want.dtype == np.int32 and np.array_equal(got, want)
    assert len(_ids(segment_classical(image, None, seeds="spacing"))) >= 5, "the fixture splits, so the watershed path is the one compared"


def test_a_3d_plan_for_an_engine_with_no_measured_factor_is_refused():
    three_d = plan_volume(_args(), _record(), depth=11)
    with pytest.raises(ValueError, match="stardist_nuclei"):
        peak_key(three_d, "stardist_nuclei")
    assert peak_key(three_d, "stardist_seeded_watershed_cell") == "seeded_3d"
    assert peak_key(plan_volume(_args(z_volume_method="linked"), _record(), depth=11), "stardist_nuclei") == "linked"


def test_every_engine_with_a_3d_path_has_a_measured_peak_factor():
    assert set(PEAK_KEY_3D) == set(BUILT_3D)
    assert all(key in VOLUME_PEAK_FACTOR for key in PEAK_KEY_3D.values())


@pytest.mark.parametrize("rule", ["spacing", "h_maxima"])
@pytest.mark.parametrize("depth, z_um", [(4, 3.0), (7, 1.5)])
def test_a_column_touching_the_edge_is_one_seed_at_any_depth(depth, z_um, rule):
    """Two 6 x 6 columns through every plane, pixels 0.5 um, one touching the left edge, brighter with depth (800 + 20 per plane:
    the smoothed mask is then a little wider at the last plane, and without the ramp the old footprint happened to hold).
    The volume's border makes the distance higher there, so the edge column has a higher voxel at the last plane (x = 0) and a
    plateau of lower, level distance along the rest of its depth. Depth 4 at 3 um (``--z_step_every 2`` over 1.5 um planes,
    a reach of 3 planes) and depth 7 at 1.5 um (reach 5 planes): the far end of the plateau lay outside the ellipsoidal
    footprint of the high voxel, was the largest within its own, and became a second seed, so the one column became two
    overlapping cells: 3 labels for 2 columns. The wrong answer here is 3, never 2 by luck."""
    volume = np.zeros((depth, 40, 40), np.float32)
    rising = (800 + 20 * np.arange(depth, dtype=np.float32))[:, None, None]     # a nucleus brighter with depth, as the pipeline's fixture
    volume[:, 10:16, 0:6] = 1.0                                             # touches the left edge
    volume[:, 24:30, 20:26] = 1.0
    volume *= rising
    labels = segment_classical_3d(volume, VolumeScale(z_um, 0.5, 0.5), seeds=rule)       # the h_maxima rule too: one seed, never two
    assert _ids(labels) == {1, 2}
    for sl in ((slice(None), slice(10, 16), slice(0, 6)), (slice(None), slice(24, 30), slice(20, 26))):
        assert len(set(np.unique(labels[sl]).tolist()) - {0}) == 1, "one column, one id, through every plane"


def _per_plane(labels, label_id):
    return [int((labels[k] == label_id).sum()) for k in range(labels.shape[0])]


def _two_cylinders(dim=None):
    """Two cylinders (radius 5 px) with one footprint, on planes 0-1 and 3-4 of five, 1000 on a background of 100. With *dim*, a second
    footprint 25 px away carries a cylinder of that brightness on plane 2 only."""
    yy, xx = np.indices((64, 64))
    disc = (yy - 32) ** 2 + (xx - 32) ** 2 <= 25
    volume = np.full((5, 64, 64), 100, np.uint16)
    for k in (0, 1, 3, 4):
        volume[k][disc] = 1000
    if dim is not None:
        volume[2][(yy - 32) ** 2 + (xx - 57) ** 2 <= 25] = dim
    return volume


def test_a_plane_with_no_signal_between_two_cylinders_is_not_labelled():
    # The Z smoothing (0.6 um at 1 um planes) lifts the empty plane 2 to 402, above Li's 160, so without the gate the lower cylinder owned
    # 109 voxels of it (the lower one wins the watershed tie). The unsmoothed truth is 81 voxels a plane; XY blur makes 137 and 145.
    labels = segment_classical_3d(_two_cylinders(), VolumeScale(1.0, 0.5, 0.5))
    assert _ids(labels) == {1, 2}
    assert _per_plane(labels, 1) == [145, 137, 0, 0, 0]
    assert _per_plane(labels, 2) == [0, 0, 0, 137, 145]


def test_a_dim_objects_halo_on_a_plane_another_object_occupies_is_kept():
    # The limit of the plane gate: it judges a whole plane. A dim object (300) on plane 2 only makes the plane pass the raw threshold,
    # and the bright cylinders' blur on that plane is labelled (109 voxels). Measured today; a rule per object and plane would zero it.
    # That halo bridges the two cylinders with a waist far shallower than h (1 um), so by the depth-of-dip rule the column is one
    # object. It was once three labels only because the two cylinders are identical, so their tops were of equal height and each
    # kept as a seed whatever the dip (``_join_equal_tops``); a lower cylinder one pixel wider was one object then too.
    labels = segment_classical_3d(_two_cylinders(dim=300), VolumeScale(1.0, 0.5, 0.5))
    counts = {i: _per_plane(labels, i) for i in sorted(_ids(labels))}
    assert counts == {1: [145, 137, 109, 137, 145], 2: [0, 0, 77, 0, 0]}


def _discs(depth, planes_values, background, noise, seed=0):
    """A ``(depth, 256, 256)`` stack of four discs of radius 25 px, each plane's discs at ``planes_values[z]`` over *background*
    with Gaussian *noise*."""
    yy, xx = np.mgrid[:256, :256]
    vol = np.full((depth, 256, 256), background, np.float32)
    for cy, cx in ((64, 64), (64, 192), (192, 64), (192, 192)):
        disc = (yy - cy) ** 2 + (xx - cx) ** 2 < 25 ** 2
        for z, value in planes_values.items():
            vol[z][disc] = value
    return vol + np.random.default_rng(seed).normal(0, noise, vol.shape).astype(np.float32)


def test_camera_noise_on_an_empty_plane_does_not_let_two_nuclei_grow_into_it():
    # nuclei on planes 0-1 and 3-4 with plane 2 empty, noise at a tenth of the signal: a gate that judged a plane by any one raw
    # voxel against a raw threshold kept plane 2 (three noise voxels passed) and both nuclei grew into it
    from pipeline.classical_segment import segment_classical_3d
    from pipeline.zstack_volume import VolumeScale

    vol = _discs(5, {0: 110, 1: 110, 3: 110, 4: 110}, 10, 10)
    lab = segment_classical_3d(vol, VolumeScale(1.0, 0.2, 0.2))
    assert int((lab[2] > 0).sum()) == 0
    assert all(int((lab[z] > 0).sum()) > 0 for z in (0, 1, 3, 4))


def test_a_nucleus_that_fades_with_depth_keeps_its_dim_planes():
    # bright (100) on planes 0-2, dim (30) on 3-5, background 7: the raw volume's Li threshold (38) lies above the dim half, the
    # smoothed one (19) below it, and a gate on the raw threshold deleted planes 3-5 of every nucleus
    from pipeline.classical_segment import segment_classical_3d
    from pipeline.zstack_volume import VolumeScale

    vol = _discs(6, {0: 100, 1: 100, 2: 100, 3: 30, 4: 30, 5: 30}, 7, 2)
    lab = segment_classical_3d(vol, VolumeScale(1.0, 0.2, 0.2))
    assert all(int((lab[z] > 0).sum()) > 5000 for z in range(6)), [int((lab[z] > 0).sum()) for z in range(6)]
    assert len(np.unique(lab[lab > 0])) == 4



#: The capped nucleus's planes, brightest at the top: a nucleus fading with depth, as the CHO stacks' nuclei do (73 on plane 0
#: and 24 on plane 4 in sequence 01).
_FADING = (100.0, 50.0, 20.0)


def _capped_nucleus(hole: bool) -> np.ndarray:
    """One convex nucleus, an ellipse 16 um by 10 um (pixels 0.5 um) on planes 0 to 2 of five (planes 1 um apart), fading with
    depth (:data:`_FADING`), as a nucleus at the top of a shallow stack is: its distance is capped by its depth, so its top is the
    flat 3.0 um of every column that holds all three planes. With *hole*, a band of nine columns across its middle is missing
    from plane 2 (a dim deep plane is patchy), which breaks that flat top into two islands of the same height."""
    zz, yy, xx = np.indices((5, 40, 60)).astype(float)
    inside = ((yy[0] - 20) / 10.0) ** 2 + ((xx[0] - 30) / 16.0) ** 2 <= 1.0       # semi-axes 5 um and 8 um at 0.5 um pixels
    volume = np.zeros(zz.shape, np.float32)
    for plane, level in enumerate(_FADING):
        volume[plane][inside] = level
    if hole:
        volume[2, :, 26:35] = 0.0
    return volume


def _top_islands(volume: np.ndarray, scale) -> int:
    """How many separate patches ``h_maxima`` answers at h = 1 um on the distance of the mask the 3-D segmenter cuts."""
    from scipy import ndimage as ndi
    from skimage.morphology import h_maxima

    sigma = tuple(classical_segment._px(um).sigma for um in (scale.z_um, scale.y_um, scale.x_um))
    smoothed = ndi.gaussian_filter(volume, sigma, mode="nearest")
    mask = classical_segment._foreground(smoothed, classical_segment.DEFAULT_FOREGROUND, scale)
    mask &= classical_segment._planes_with_signal(volume, smoothed, mask, sigma)[:, None, None]
    distance = ndi.distance_transform_edt(mask, sampling=(scale.z_um, scale.y_um, scale.x_um)).astype(np.float32)
    return ndi.label(h_maxima(distance, 1.0).astype(bool) & mask, structure=np.ones((3, 3, 3)))[1]


@pytest.mark.parametrize("hole", [False, True])
def test_a_flat_topped_nucleus_whose_top_is_two_equal_islands_is_one_cell(hole):
    # ``h_maxima`` answers both islands, each standing h above the reconstruction; numbering them one by one seeded two cells and
    # the watershed cut a convex nucleus in two with a straight line (11 of 137 nuclei on the public CHO stacks with the sample's
    # preset). One dome is one marker however many patches its top has.
    volume, scale = _capped_nucleus(hole), VolumeScale(1.0, 0.5, 0.5)
    assert _top_islands(volume, scale) == (2 if hole else 1), "the fixture is the case: with the hole the top is two islands"
    assert _ids(segment_classical_3d(volume, scale, seeds="h_maxima", nucleus_um=10.0)) == {1}
