"""Frames handed to segmentation in a combined empty-well run.

The seeded watershed reads its cytoplasm frame, and Cellpose its nuclei channel, from the frames
``_correct_image_group`` returns beside the corrected images. The plate here is unevenly lit, so whether those frames
are flat-fielded changes the outlines.
"""

from __future__ import annotations

import itertools
from pathlib import Path

import numpy as np

import process_microscopy as pm
from pipeline import stardist
from pipeline.empty_well import _POOLED_TP

_CENTRES = tuple(itertools.product((22, 64, 106), repeat=2))
_YY, _XX = np.mgrid[:128, :128]
#: A left-to-right illumination steep enough that the cells on the dim side are outlined differently uncorrected.
_RAMP = 0.4 + 1.2 * _XX / 127
_SCHEMA = ["experiment", "channel", "well", "fov", "timepoint"]
_PATH = Path("exp_DAPI_A01_F001_0h.tif")


def _disks(radius):
    mask = np.zeros(_YY.shape, bool)
    for cy, cx in _CENTRES:
        mask |= (_YY - cy) ** 2 + (_XX - cx) ** 2 < radius * radius
    return mask


def _frame(radius, peak, seed=0):
    noise = np.random.default_rng(seed).normal(0, 5, _YY.shape)
    return ((300 + noise + peak * _disks(radius)) * _RAMP).astype(np.float32)


def _nuclei():
    labels = np.zeros(_YY.shape, np.int32)
    for number, (cy, cx) in enumerate(_CENTRES, start=1):
        labels[(_YY - cy) ** 2 + (_XX - cx) ** 2 < 36] = number
    return labels


_DAPI, _GFP = _frame(6, 800), _frame(14, 500, seed=1)
_FLATFIELDS = {token: {_POOLED_TP: (_RAMP / _RAMP.mean()).astype(np.float32)} for token in ("dapi", "gfp")}
_BACKGROUNDS = {token: {_POOLED_TP: (300 * _RAMP).astype(np.float32)} for token in ("dapi", "gfp")}


def _correct(background_method):
    return pm._correct_image_group(
        _DAPI.copy(), [_GFP.copy()], nuclear_path=_PATH, nuclear_token="DAPI", fluor_tokens=["GFP"], tophat_nir=True,
        tophat_radius_nir=20, tophat_fluor=[True], tophat_radius_fluor=[30], fft_small_nir=0, fft_small_fluor=None,
        flatfield_mode="empty_well", flatfield_models=_FLATFIELDS, background_method=background_method,
        background_models=_BACKGROUNDS, smfish_tokens=[], mesh_ratio=3.0, mesh_sigma=3.0, schema=_SCHEMA, sep="_")


def _watershed(corrected, monkeypatch):
    monkeypatch.setattr(stardist, "_segment_stardist_nuclei", lambda _img: _nuclei())
    _raw, fluor_raws, nir_corr, _tophat, _corr = corrected
    return pm._segment_image_group(
        segmentation_method="stardist_seeded_watershed_cell", nir_corr=nir_corr, fluor_raws=fluor_raws,
        fluor_tokens=["GFP"], cytoplasm_token="GFP", tophat_radius_fluor=[30], min_nucleus_area_px=20,
        cellpose_model="", cellpose_diameter=0, cellpose_flow_threshold=0, cellpose_cellprob_threshold=0,
        cellpose_nuclei_channel="")[0]


def test_combined_mode_hands_the_raw_frames_to_the_watershed(monkeypatch):
    combined, flatfield_only = _correct("empty_well"), _correct("none")
    assert np.array_equal(combined[1][0], _GFP) and np.array_equal(combined[0], _DAPI)
    assert np.array_equal(flatfield_only[1][0], _GFP / _FLATFIELDS["gfp"][_POOLED_TP])
    differing = int((_watershed(combined, monkeypatch) != _watershed(flatfield_only, monkeypatch)).sum())
    assert differing > 500, differing
