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
#: The whole volume, measured: 6 of 10 and 4 of 4. 3-D quality on CHO is under investigation (tracker row P22): these are pinned as
#: they are now so that a change in what the 3-D watershed does is noticed, not because 6 of 10 is the quality aimed at.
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
