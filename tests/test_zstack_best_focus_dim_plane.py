"""``best_focus_index`` must not be won by a dim, near-empty, noise-dominated plane.

The synthetic stack has the *shape* of the public CHO stack's problem: a sharp bright plane, defocused dimmer
planes, and a last plane holding almost nothing, all on a camera floor of 5 grey levels, quantised to integers.
It does not reproduce CHO's statistics (the real stack is checked, 19 of 20 frames, in
the public-data lane's CHO test). On it, gradient energy over variance and gradient energy over mean squared
(after the floor is removed) both pick the dim plane; the score under test picks the sharp one, and a smaller
scale (sigma 1) picks the dim plane again, which is what the scale is for.
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage

from pipeline import zstack

ALL = [0, 1, 2, 3, 4]


def _stack() -> np.ndarray:
    r = np.random.default_rng(0)
    cells = np.zeros((128, 128))
    for _ in range(40):
        cells[r.integers(8, 120), r.integers(8, 120)] = r.uniform(0.6, 1.0)
    base = ndimage.gaussian_filter(cells, 3.0)
    base /= base.max()
    planes = [(ndimage.gaussian_filter(base, 1.2 * k) if k else base) * 60 * 0.6 ** k for k in range(4)]
    planes.append(ndimage.gaussian_filter(base, 2) * 3.0)  # near-empty and dim
    noisy = np.array(planes) + 5 + np.random.default_rng(1).normal(0, 1.5, (5, 128, 128))
    return np.clip(np.round(noisy), 0, 255)


def _grad(p):
    return np.mean(ndimage.sobel(p, axis=1) ** 2 + ndimage.sobel(p, axis=0) ** 2)


def _winner(stack, score) -> int:
    return int(np.argmax([score(p.astype(float)) for p in stack]))


def test_the_rules_this_replaces_pick_the_dim_plane_and_the_new_one_does_not():
    stack = _stack()
    assert _winner(stack, lambda p: _grad(p) / p.var()) == 4  # the original rule
    floorless = np.clip(stack - 5, 0, None)
    assert _winner(floorless, lambda p: _grad(p) / p.mean() ** 2) == 4  # mean-squared rule once the floor is gone
    assert zstack.best_focus_index(stack, ALL) == 0


def test_the_scale_matters_sigma_one_picks_the_dim_plane():
    stack = _stack()
    assert _winner(stack, lambda p: ndimage.gaussian_laplace(p, 1).var() / p.var()) == 4
    assert _winner(stack, lambda p: ndimage.gaussian_laplace(p, zstack.FOCUS_LOG_SIGMA).var() / p.var()) == 0


def test_scaling_one_plane_by_two_does_not_change_the_choice():
    stack = _stack()
    doubled = stack.copy()
    doubled[1] *= 2
    # Raw gradient energy is moved by a gain: it would now pick plane 1.
    assert _winner(doubled, _grad) == 1
    assert zstack.best_focus_index(doubled, ALL) == 0
    assert zstack.best_focus_index(stack * 7.5, ALL) == 0


def test_removing_the_camera_floor_does_not_change_the_choice():
    stack = _stack()
    assert zstack.best_focus_index(np.clip(stack - 5, 0, None), ALL) == 0
    assert zstack.best_focus_index(stack + 1000, ALL) == 0


def test_a_flat_plane_scores_zero_and_ties_go_to_the_lowest_index():
    flat = np.full((32, 32), 50.0)
    assert zstack.best_focus_index(np.stack([flat, flat, flat]), [0, 1, 2]) == 0
    assert zstack.best_focus_index(np.stack([flat, flat, flat]), [2, 1]) == 1


def _brightfield_stack() -> np.ndarray:
    """Five planes of a bright brightfield field: cells of contrast about 8% on a 1,000 grey-level background,
    sharpest on plane 2, defocused either side by Gaussian blur; plane 4 is a dim plane (mean about 30, an
    obscured or out-of-range plane) holding a blurred copy of the pattern."""
    cells = _stack()[0] - 5
    cells = cells / cells.max()
    planes = [1000 + 80 * ndimage.gaussian_filter(cells, 1.5 * abs(k - 2)) * (1 + 0.5 * (abs(k - 2) == 0)) for k in range(4)]
    planes.append(30 + 6 * ndimage.gaussian_filter(cells, 3.0))
    noisy = np.array(planes) + np.random.default_rng(5).normal(0, 1.0, (5, 128, 128))
    return noisy


def test_phase_and_brightfield_use_the_fluorescence_score():
    """A phase or brightfield stack is scored by the same LoG-variance score as fluorescence, with no ``phase``
    argument. On this stack the earlier phase score (gradient energy over mean squared) picks the dim plane 4;
    the LoG score picks plane 2, the sharp one, and so does every channel kind."""
    stack = _brightfield_stack()
    assert _winner(stack, lambda p: _grad(p) / p.mean() ** 2) == 4
    assert zstack.best_focus_index(stack, ALL) == 2


def test_the_loader_scores_a_phase_channel_with_the_same_score_as_a_fluorescence_one(tmp_path):
    """``load_2d_reduced(phase=True)`` takes the plane the one score picks, under max and best_focus alike; the
    earlier phase score would have taken plane 4 on this stack."""
    import tifffile

    from pipeline.io import load_2d_reduced
    from pipeline.zstack import ZSpec

    path = tmp_path / "bf.tif"
    tifffile.imwrite(str(path), _brightfield_stack().astype(np.float32), photometric="minisblack")
    for handling in ("max", "best_focus"):
        assert load_2d_reduced(path, ZSpec(handling=handling), phase=True).plane_index == 2, handling
    assert load_2d_reduced(path, ZSpec(handling="best_focus")).plane_index == 2


def test_a_pedestal_on_the_sharpest_plane_alone_does_not_change_the_choice():
    """Dividing by mean squared would punish that plane for its offset (its mean grows, its structure does not); dividing by variance does not."""
    stack = _stack()
    lifted = stack.copy()
    lifted[0] += 300
    assert _winner(lifted, lambda p: ndimage.gaussian_laplace(p, 3).var() / p.mean() ** 2) != 0
    assert zstack.best_focus_index(lifted, ALL) == 0


def test_nuclei_sixteen_pixels_across_pick_the_true_plane():
    """The smallest nuclei the app targets (10 um on a 0.625 um pixel) are about 16 px across; the scale is
    documented as unreliable only under about 10 px."""
    yy, xx = np.mgrid[0:128, 0:128]
    rng = np.random.default_rng(3)
    centres = [(rng.integers(20, 108), rng.integers(20, 108)) for _ in range(12)]
    discs = np.zeros((128, 128))
    for cy, cx in centres:
        discs[(yy - cy) ** 2 + (xx - cx) ** 2 < 8 ** 2] = 1.0  # radius 8: 16 px across
    true = 2
    planes = [ndimage.gaussian_filter(discs, 0.7 + 1.5 * abs(k - true)) * 800 for k in range(5)]
    stack = np.array(planes) + 5 + np.random.default_rng(4).normal(0, 2, (5, 128, 128))
    assert zstack.best_focus_index(stack, ALL) == true
