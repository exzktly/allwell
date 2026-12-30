"""``qc_region_area`` is not a number when it could not be computed, never a measured zero.

A frame whose shape differs from its labels' cannot say which bright region a cell sits in. Zero would read as a real
area in the results file; ``NaN`` reads as unmeasured, and the max-region-area gate keeps such a cell, as it did.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

import process_microscopy as pm
from pipeline.region_areas import compute_region_areas
from review.domain.qc_params import QCParams, compute_qc_pass


def _labels() -> np.ndarray:
    labels = np.zeros((20, 20), np.int32)
    labels[2:6, 2:6] = 1
    labels[10:16, 10:16] = 2
    return labels


def test_an_image_of_another_shape_gives_no_area():
    areas = compute_region_areas(np.ones((10, 10), np.float32), _labels())
    assert sorted(areas) == [1, 2]
    assert [math.isnan(areas[n]) for n in (1, 2)] == [True, True], f"an area that was not computed reads as {areas}"


def test_a_cell_with_no_area_is_written_as_nan(monkeypatch):
    monkeypatch.setattr(pm, "compute_region_areas", lambda image, labels: {1: 16.0})
    labels = _labels()
    records = pm._quantify_image_group(
        labels=labels, fluor_tophat=[], fluor_tokens=[], nir_corr=np.ones(labels.shape, np.float32),
        nuclear_path=Path("exp_DAPI_A01_F001_0h.tif"), schema=None, sep="_", shape_features=None, measure_focus=False)
    areas = {r["nucleus_id"]: r["qc_region_area"] for r in records}
    assert areas[1] == 16.0
    assert math.isnan(areas[2]), f"a cell with no computed area is written as {areas[2]}"


def test_the_region_gate_keeps_a_cell_with_no_area():
    frame = pd.DataFrame({"area_px": [16, 36, 25], "qc_region_area": [16.0, float("nan"), 400.0]})
    result = compute_qc_pass(frame, QCParams(enabled=True, max_region_area=100))
    assert list(result) == [1, 1, 0]
