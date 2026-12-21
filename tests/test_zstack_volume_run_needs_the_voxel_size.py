"""A whole-volume run states its voxel size, or it is not a 3-D run (fast lane; the public tracking test's volume case depends on it).

``tests/test_zstack_public_tracking.py`` runs the public CHO stacks as a whole volume and tracks them. Its plate, built from
loose TIFFs, carries no acquisition record, so the run must be *told* the dataset's voxel size
(``VOLUME_VOXEL_ARGS``). Without it, ``plan_volume`` falls back to plane linking (the recorded ``no Z step`` fallback) and the
pixel-less 5-pixel seed rule segments the stacks into thousands of specks per frame, which the tracker refuses as too dense
(measured on CHO 01: about 3,400 objects per frame without the voxel size, 12 to 15 with it). The public test needs the dataset
and the lane that has it is gated, so this file holds the same contract on a synthetic volume: the arguments the public test
passes make the plan a ``3d`` plan with no fallback and segment three well-separated nuclei as three objects, and the same
arguments left out make the plan fall back for the reason the tracking test's comment gives.
"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import scipy.ndimage as ndi

from pipeline.classical_segment import segment_classical_3d
from pipeline.zstack_volume import plan_volume
from tests.test_zstack_public_tracking import VOLUME_VOXEL_ARGS


def _args(*flags: str, **extra) -> SimpleNamespace:
    """The namespace ``plan_volume`` reads, from the command-line flags the public test passes (``--name value`` pairs)."""
    given = {flags[i].lstrip("-"): float(flags[i + 1]) for i in range(0, len(flags), 2)}
    base = dict(segmentation_method="classical_threshold", z_volume_method=None, smfish_tokens=None, z_handling="volume",
                z_plane_index=None, z_range_index=None, z_step_every=None, z_step_um=None, pixel_size_um=None)
    return SimpleNamespace(**{**base, **given, **extra})


def _nuclei() -> np.ndarray:
    """Five planes of three blurred discs (radius 22 px, centres far apart) on a noisy floor, like a stack of dim nuclei."""
    rng = np.random.default_rng(7)
    yy, xx = np.mgrid[:200, :260]
    plane = np.zeros((200, 260), np.float32)
    for cy, cx in ((60, 50), (130, 130), (60, 210)):
        plane += 90.0 * (((yy - cy) ** 2 + (xx - cx) ** 2) < 22 ** 2)
    volume = np.stack([ndi.gaussian_filter(plane, 2.0) * f for f in (1.0, 0.9, 0.8, 0.7, 0.6)])
    return (volume + rng.normal(8.0, 3.0, volume.shape)).astype(np.float32)


def test_the_public_tests_voxel_size_makes_a_three_d_plan():
    plan = plan_volume(_args(*VOLUME_VOXEL_ARGS), None, depth=5)
    assert (plan.volume_method, list(plan.fallbacks)) == ("3d", [])
    assert (plan.scale.z_um, plan.scale.x_um, plan.scale.y_um) == (1.0, 0.202, 0.202)


def test_a_volume_run_with_no_voxel_size_falls_back_to_plane_linking():
    plan = plan_volume(_args(), None, depth=5)
    assert plan.volume_method == "linked"
    assert list(plan.fallbacks) == [{"option": "volume_method", "asked": "3d", "used": "linked", "reason": "no Z step"}]


def test_the_planned_scale_segments_three_separated_nuclei_as_three_objects():
    plan = plan_volume(_args(*VOLUME_VOXEL_ARGS), None, depth=5)
    labels = segment_classical_3d(_nuclei(), plan.scale)
    sizes = np.bincount(labels.ravel())[1:]
    assert len(sizes) == 3, f"{len(sizes)} objects: sizes {sorted(sizes.tolist())}"
    assert sizes.min() > 5000
