"""The classical segmenter on the public CHO stacks, seeded in micrometres (public-data lane).

``Fluo-N3DH-CHO`` sequences 01 and 02, first timepoint: 0.202 um pixels (the dataset page's voxel size, 0.202 x 0.202 x 1.0
um, and the TIFF's own resolution tag, 49,505 pixels per cm), nuclei about 14,000 voxels and 130 pixels across. The challenge's
silver truth (``01_ST/SEG/man_seg000.tif``) holds 10 and 4 nuclei, on the maximum projection too. Five-pixel seeding with an Otsu
threshold gave 188 and 64 objects there and 1,562 over the whole linked volume; at 0.202 um the micrometre rule gives 9 and 5 with
the Li threshold the segmenter uses now (it gave 10 and 5 with Otsu; ``MATCHED_2D`` says which of them are the truth's nuclei).

The tolerance is one nucleus on the maximum projection. Both the projection and the whole volume are pinned on the number of
the truth's nuclei matched at an intersection over union above 0.5 (``MATCHED_2D``, ``MATCHED_3D``): the volume's 10 of 10 and
4 of 4 are measured (6 of 10 and 4 of 4 with Otsu; the comment beside the numbers says why).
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
    found = _count(segment_classical(raw.max(0), PIXEL_UM, seeds="spacing"))
    assert abs(found - TRUTH[seq]) <= 1, f"{found} objects against {TRUTH[seq]} nuclei"
    assert {"01": found == 9, "02": found == 5}[seq], "measured with Li and the spacing rule: exactly 9 and 5 (10 and 5 with Otsu)"


#: The default seed rule (h-maxima on the distance map, ``classical_segment.SEED_H_FRACTION`` of a 10 um nucleus's radius, 1 um) on the
#: maximum projection, measured: 10 objects on sequence 01 (10 nuclei, all matched) and 8 on sequence 02 (4 nuclei, all matched: the
#: textured tall nuclei split into extra small objects beside them). The spacing rule gives 9 and 5. Neither is the truth's count.
#: Before the plane's seeds were taken from the distance map cropped by the spacing rule's border band (the rule ``peak_local_max``
#: applies, which seeds a nucleus cut by the border at the band's inner edge) the counts were 11 and 12: the markers in that band were
#: extra objects at the border, and 12 on sequence 02 was the worst of the cases. Dropping instead every marker that touches the band
#: gave 7 and 7 and matched 7 of sequence 01's 10, because the spacing rule does not leave a border-cut nucleus unlabelled.
#: Sequence 02 was 8 while equal distance peaks were seeded apart whatever the dip between them (``_join_equal_tops``): two of its four
#: nuclei were each cut in two. The 5 are its 4 nuclei and one piece cut by the image edge.
PROJECTION_OBJECTS_DEFAULT_SEEDS = {"01": 10, "02": 5}


@pytest.mark.parametrize("seq", sorted(TRUTH))
def test_the_default_seed_rule_on_the_max_projection_as_measured(stacks, seq):
    raw, _truth = stacks[seq]
    assert _count(segment_classical(raw.max(0), PIXEL_UM)) == PROJECTION_OBJECTS_DEFAULT_SEEDS[seq]


#: Nuclei matched at IoU > 0.5 against the truth labels, measured with Li's threshold: the maximum projection finds 9 of sequence 01's
#: 10 and all 4 of 02's (9 and 4 with Otsu too: the projection has no depth fade to lose).
MATCHED_2D = {"01": 9, "02": 4}
#: The same under the default seed rule (h-maxima): the one nucleus the spacing rule merged with its neighbour is found (10 of 10).
MATCHED_2D_DEFAULT_SEEDS = {"01": 10, "02": 4}
#: The whole volume, measured with Li's threshold: 10 of 10 and 4 of 4. With Otsu it was 6 of 10 and 4 of 4: the
#: nuclei fade with depth (mean 73 on plane 0 to 24 on plane 4 of sequence 01, the background staying at about 7) and one Otsu
#: threshold, 39.7 on sequence 01, lies above most of a deep nucleus (an intersection over union of 0.06 on plane 4); Li's lies in
#: the 12 to 20 band where every nucleus is whole. The cost is a wider foreground (``VOLUME_LI_PLANE_IOU``).
MATCHED_3D = {"01": 10, "02": 4}


@pytest.mark.parametrize("seq", sorted(TRUTH))
def test_the_max_projection_objects_are_the_truths_nuclei_not_only_as_many(stacks, seq):
    raw, truth = stacks[seq]
    assert _matched(segment_classical(raw.max(0), PIXEL_UM, seeds="spacing"), truth.max(0)) == MATCHED_2D[seq]
    assert _matched(segment_classical(raw.max(0), PIXEL_UM), truth.max(0)) == MATCHED_2D_DEFAULT_SEEDS[seq]


@pytest.mark.parametrize("seq", sorted(TRUTH))
def test_the_volume_matches_the_truth_as_measured_today(stacks, seq):
    raw, truth = stacks[seq]
    labels = segment_classical_3d(raw, VolumeScale(Z_UM, PIXEL_UM, PIXEL_UM))
    assert _matched(labels, truth) == MATCHED_3D[seq]


#: The same volumes seeded and grown on the truth's own foreground instead of the segmenter's: every nucleus is found (the seeding and
#: the watershed are not what loses nuclei), sequence 01's two touching nuclei and sequence 02's tall one being the only splits.
MATCHED_3D_ON_THE_TRUTH_MASK = {"01": 10, "02": 4}
#: The intersection over union, on plane 0 and on the deepest plane (4), of the volume-wide Li foreground (smoothed as the segmenter
#: smooths) with the truth's foreground on that plane, measured. The deep plane is kept (0.60 and 0.44 where Otsu gave 0.06 and
#: 0.24), and the foreground is wider than the truth's on every plane (0.90 and 0.66 on plane 0 where Otsu gave 0.85 and 0.71):
#: Li's threshold takes in dim diffuse signal around a nucleus, which is what keeps the dim ones.
VOLUME_LI_PLANE_IOU = {"01": (0.90, 0.60), "02": (0.66, 0.44)}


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
def test_the_volume_wide_li_threshold_keeps_the_deep_planes_at_the_cost_of_a_wider_foreground(stacks, seq):
    from scipy import ndimage as ndi

    from pipeline.classical_segment import _foreground, _px

    raw, truth = stacks[seq]
    smoothed = ndi.gaussian_filter(raw.astype(np.float32), tuple(_px(um).sigma for um in (Z_UM, PIXEL_UM, PIXEL_UM)), mode="nearest")
    found = _foreground(smoothed)
    want = (truth > 0)

    def iou(z):
        return float((found[z] & want[z]).sum() / (found[z] | want[z]).sum())

    assert (round(iou(0), 2), round(iou(raw.shape[0] - 1), 2)) == VOLUME_LI_PLANE_IOU[seq]


@pytest.mark.parametrize("seq", sorted(TRUTH))
def test_without_the_pixel_size_it_is_the_old_over_segmentation(stacks, seq):
    """Five pixels and no smoothing, with Li's threshold: 91 and 36 objects (188 and 64 with Otsu), against 10 and 4 nuclei."""
    raw, _truth = stacks[seq]
    assert _count(segment_classical(raw.max(0), seeds="spacing")) == {"01": 91, "02": 36}[seq]
    # Without a pixel size the default rule is the spacing rule, because a depth in micrometres cannot be scaled ...
    assert np.array_equal(segment_classical(raw.max(0)), segment_classical(raw.max(0), seeds="spacing"))
    # ... and asking for the depth of the dip anyway uses a depth of one pixel, which texture exceeds: 40 and 18 objects (145 and 46
    # while equal distance peaks were seeded apart whatever the dip, ``_join_equal_tops``).
    assert _count(segment_classical(raw.max(0), seeds="h_maxima")) == {"01": 40, "02": 18}[seq]


@pytest.mark.parametrize("seq", sorted(TRUTH))
def test_the_whole_volume_is_a_few_nuclei_not_hundreds(stacks, seq):
    raw, _truth = stacks[seq]
    found = _count(segment_classical_3d(raw, VolumeScale(Z_UM, PIXEL_UM, PIXEL_UM)))
    assert found <= 3 * TRUTH[seq] + 3, f"{found} objects over the volume"
    assert found >= TRUTH[seq]
