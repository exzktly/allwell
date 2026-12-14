"""The classical segmenter on the public CHO stacks, seeded in micrometres (public-data lane, tracker row P21).

``Fluo-N3DH-CHO`` sequences 01 and 02, first timepoint: 0.202 um pixels (the dataset page's voxel size, 0.202 x 0.202 x 1.0
um, and the TIFF's own resolution tag, 49,505 pixels per cm), nuclei about 14,000 voxels and 130 pixels across. The challenge's
silver truth (``01_ST/SEG/man_seg000.tif``) holds 10 and 4 nuclei, on the maximum projection too. Five-pixel seeding gave 188 and
64 objects there and 1,562 over the whole linked volume; at 0.202 um the micrometre rule gives 10 and 5.

The tolerance is one nucleus on the maximum projection. Both the projection and the whole volume are pinned on the number of
the truth's nuclei matched at an intersection over union above 0.5 (``MATCHED_2D``, ``MATCHED_3D``): the volume's 6 of 10 and
4 of 4 are measured, a long way from 1,562 objects and not claimed to be right (3-D quality on CHO is tracker row P22, whose
comment sits beside the numbers).
"""
from __future__ import annotations

import numpy as np
import pytest
import tifffile

from pipeline.classical_segment import segment_classical, segment_classical_3d
from pipeline.zstack_volume import VolumeScale
from tests._public_data import extract, require

PIXEL_UM = 0.202
Z_UM = 1.0
TRUTH = {"01": 10, "02": 4}


def _matched(found: np.ndarray, truth: np.ndarray) -> int:
    """How many of the truth's nuclei have a found object at an intersection over union above 0.5 (the best one of each)."""
    n = 0
    for t in np.unique(truth)[1:]:
        inside = truth == t
        ids, hits = np.unique(found[inside], return_counts=True)
        best = max((k / (inside.sum() + (found == i).sum() - k) for i, k in zip(ids, hits) if i != 0), default=0.0)
        n += best > 0.5
    return int(n)


def _count(labels: np.ndarray) -> int:
    return len(np.unique(labels)) - 1


@pytest.fixture(scope="module")
def stacks():
    archive = require("cho")
    out = {}
    for seq in TRUTH:
        raw, truth = extract(archive, [f"Fluo-N3DH-CHO/{seq}/t000.tif", f"Fluo-N3DH-CHO/{seq}_ST/SEG/man_seg000.tif"])
        out[seq] = (tifffile.imread(raw), tifffile.imread(truth))
    return out


@pytest.mark.parametrize("seq", sorted(TRUTH))
def test_the_max_projection_gives_the_truths_nuclei_within_one(stacks, seq):
    raw, truth = stacks[seq]
    assert _count(truth.max(0)) == TRUTH[seq] == _count(truth), "the truth's nuclei, projected or not"
    found = _count(segment_classical(raw.max(0), PIXEL_UM))
    assert abs(found - TRUTH[seq]) <= 1, f"{found} objects against {TRUTH[seq]} nuclei"
    assert {"01": found == 10, "02": found == 5}[seq], "measured: exactly 10 and 5"


#: Nuclei matched at IoU > 0.5 against the truth labels, measured: the maximum projection finds 9 of sequence 01's 10 and all 4 of 02's.
MATCHED_2D = {"01": 9, "02": 4}
#: The whole volume, measured: 6 of 10 and 4 of 4. The cause is measured (tracker row P22, the tests below): the seeding and the
#: watershed are right (on the truth's own foreground they match 10 of 10 and 4 of 4), and the foreground is not. The nuclei fade with
#: depth (mean 73 on plane 0 to 24 on plane 4 of sequence 01, the background staying at about 7) and one Otsu threshold over the whole
#: volume gives an intersection over union with the truth of 0.06 on plane 4 (0.85 on plane 0). No threshold rule measured fixes it without an
#: arbitrary constant, so these are pinned as they are, not because 6 of 10 is the quality aimed at.
MATCHED_3D = {"01": 6, "02": 4}


@pytest.mark.parametrize("seq", sorted(TRUTH))
def test_the_max_projection_objects_are_the_truths_nuclei_not_only_as_many(stacks, seq):
    raw, truth = stacks[seq]
    assert _matched(segment_classical(raw.max(0), PIXEL_UM), truth.max(0)) == MATCHED_2D[seq]


@pytest.mark.parametrize("seq", sorted(TRUTH))
def test_the_volume_matches_the_truth_as_measured_today(stacks, seq):
    raw, truth = stacks[seq]
    labels = segment_classical_3d(raw, VolumeScale(Z_UM, PIXEL_UM, PIXEL_UM))
    assert _matched(labels, truth) == MATCHED_3D[seq]


#: The same volumes seeded and grown on the truth's own foreground instead of Otsu's: every nucleus is found (the seeding and
#: the watershed are not what loses nuclei), sequence 01's two touching nuclei and sequence 02's tall one being the only splits.
MATCHED_3D_ON_THE_TRUTH_MASK = {"01": 10, "02": 4}
#: The intersection over union, on plane 0 and on the deepest plane (4), of the volume-wide Otsu foreground (smoothed as the
#: segmenter smooths) with the truth's foreground on that plane, measured: the deep planes are lost to one global threshold.
VOLUME_OTSU_PLANE_IOU = {"01": (0.85, 0.06), "02": (0.71, 0.24)}


@pytest.mark.parametrize("seq", sorted(TRUTH))
def test_the_watershed_finds_every_nucleus_on_the_truths_own_foreground(stacks, seq):
    from scipy import ndimage as ndi

    from pipeline.classical_segment import _seeds, _watershed_from_seeds

    raw, truth = stacks[seq]
    scale = VolumeScale(Z_UM, PIXEL_UM, PIXEL_UM)
    mask = truth > 0
    distance = ndi.distance_transform_edt(mask, sampling=(Z_UM, PIXEL_UM, PIXEL_UM))
    labels = _watershed_from_seeds(distance, _seeds(distance, mask, scale), mask)
    assert _matched(labels, truth) == MATCHED_3D_ON_THE_TRUTH_MASK[seq]


@pytest.mark.parametrize("seq", sorted(TRUTH))
def test_the_volume_wide_threshold_loses_the_deep_planes(stacks, seq):
    from scipy import ndimage as ndi

    from pipeline.classical_segment import _foreground, _px

    raw, truth = stacks[seq]
    smoothed = ndi.gaussian_filter(raw.astype(np.float32), tuple(_px(um).sigma for um in (Z_UM, PIXEL_UM, PIXEL_UM)), mode="nearest")
    found = _foreground(smoothed)
    want = (truth > 0)

    def iou(z):
        return float((found[z] & want[z]).sum() / (found[z] | want[z]).sum())

    assert (round(iou(0), 2), round(iou(raw.shape[0] - 1), 2)) == VOLUME_OTSU_PLANE_IOU[seq]


@pytest.mark.parametrize("seq", sorted(TRUTH))
def test_without_the_pixel_size_it_is_the_old_over_segmentation(stacks, seq):
    raw, _truth = stacks[seq]
    assert _count(segment_classical(raw.max(0))) == {"01": 188, "02": 64}[seq]


@pytest.mark.parametrize("seq", sorted(TRUTH))
def test_the_whole_volume_is_a_few_nuclei_not_hundreds(stacks, seq):
    raw, _truth = stacks[seq]
    found = _count(segment_classical_3d(raw, VolumeScale(Z_UM, PIXEL_UM, PIXEL_UM)))
    assert found <= 3 * TRUTH[seq] + 3, f"{found} objects over the volume"
    assert found >= TRUTH[seq]
