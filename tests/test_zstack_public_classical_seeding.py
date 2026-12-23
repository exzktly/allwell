"""The classical segmenter on the public CHO stacks, seeded in micrometres (public-data lane, tracker row P21).

``Fluo-N3DH-CHO`` sequences 01 and 02, first timepoint: 0.202 um pixels (the dataset page's voxel size, 0.202 x 0.202 x 1.0
um, and the TIFF's own resolution tag, 49,505 pixels per cm), nuclei about 14,000 voxels and 130 pixels across. The challenge's
silver truth (``01_ST/SEG/man_seg000.tif``) holds 10 and 4 nuclei, on the maximum projection too. Five-pixel seeding gave 188 and
64 objects there and 1,562 over the whole linked volume; at 0.202 um the micrometre rule gives 10 and 5.

The tolerance is one nucleus on the maximum projection. A whole volume is held to three times the truth: it measured 13 and 11
(sequence 02's four nuclei are cut into more pieces than the projection's), which is a long way from 1,562 and is not claimed
to be right, so it is bounded and not pinned.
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
