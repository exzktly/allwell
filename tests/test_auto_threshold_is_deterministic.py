"""The no-control automatic ON threshold is the same on every run of one plate.

The estimate samples (up to a cap of cell means per image, one random background pixel per cell). It used to start its
generator from the operating system's entropy, so two runs of one plate, whose measurement CSVs were byte-identical,
wrote GFP thresholds 964 and 965. Each archive's generator is now seeded from the seed and the archive's name.
"""
from __future__ import annotations

import io
import logging
import random
import zipfile

import numpy as np
import tifffile

from pipeline.auto_threshold import _well_rng, estimate_thresholds_from_outputs

LOG = logging.getLogger("test_auto_threshold_is_deterministic")


def _tif(arr) -> bytes:
    buf = io.BytesIO()
    tifffile.imwrite(buf, arr)
    return buf.getvalue()


def _plate(path, wells=("a1", "b2")):
    """Wells of noisy images with far more cells than the cap, so the estimate depends on which are sampled."""
    rng = np.random.default_rng(7)
    side = 96
    for well in wells:
        with zipfile.ZipFile(path / f"{well}_out.zip", "w") as zf:
            for fov in range(3):
                labels = np.zeros((side, side), np.uint16)
                n = 0
                for y in range(4, side - 6, 8):
                    for x in range(4, side - 6, 8):
                        n += 1
                        labels[y:y + 4, x:x + 4] = n
                fluor = rng.normal(300, 90, (side, side)).clip(0, None)
                fluor[labels > 0] += rng.uniform(0, 1500, int((labels > 0).sum()))
                stem = f"{well}_f{fov}_0_gfp"
                zf.writestr(f"{stem}_labels.tif", _tif(labels))
                zf.writestr(f"{stem}_tophat.tif", _tif(fluor.astype(np.uint16)))


def _estimate(path, **kw):
    return estimate_thresholds_from_outputs(
        path, fluor_channels=["gfp"], filename_schema="well:fov:timepoint:channel", filename_sep="_",
        log=LOG, cells_per_image_cap=20, **kw)


def test_two_runs_of_one_plate_give_the_same_threshold(tmp_path):
    _plate(tmp_path)
    runs = [_estimate(tmp_path) for _ in range(6)]
    assert runs[0] and runs[0]["gfp"] > 0, runs
    assert all(r == runs[0] for r in runs), runs


def test_the_seed_still_steers_the_sample(tmp_path):
    """Guards the guard: the fixture is sensitive to sampling, so equal runs above are not equal for want of a sample."""
    _plate(tmp_path)
    seen = {_estimate(tmp_path, rng_seed=s)["gfp"] for s in range(12)}
    assert len(seen) > 1, seen


def test_a_well_is_sampled_the_same_whatever_else_is_on_the_plate(tmp_path):
    """Per-archive generators: the draws for b2 do not depend on a1 having been sampled first."""
    assert _well_rng(0, "b2_out.zip").random() == _well_rng(0, "b2_out.zip").random()
    assert _well_rng(0, "b2_out.zip").random() != _well_rng(0, "a1_out.zip").random()
    assert _well_rng(0, "a1_out.zip").random() != _well_rng(1, "a1_out.zip").random()
    assert isinstance(_well_rng(0, "a1_out.zip"), random.Random)


# ── The Cell Gating button (review.data.auto_threshold) ──────────────────────────────────────────
def test_the_cell_gating_button_gives_the_same_threshold_every_press(tmp_path):
    """The viewer's estimator had the same unseeded default; it must not move between presses."""
    import pytest
    pytest.importorskip("skimage")
    from review.data import auto_threshold as vat

    _plate(tmp_path)
    runs = [vat.compute_auto_thresholds(tmp_path, fluor_channels=["gfp"], cells_per_image_cap=20)
            for _ in range(6)]
    assert runs[0] and runs[0]["gfp"] > 0, runs
    assert all(r == runs[0] for r in runs), runs
    seen = {vat.compute_auto_thresholds(tmp_path, fluor_channels=["gfp"], cells_per_image_cap=20, rng_seed=s)["gfp"]
            for s in range(12)}
    assert len(seen) > 1, seen
