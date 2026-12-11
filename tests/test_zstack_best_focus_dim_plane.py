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


def test_phase_keeps_the_earlier_score():
    """Phase and brightfield are measured separately; until then they use gradient energy over mean squared."""
    stack = _stack()
    floorless = np.clip(stack - 5, 0, None)
    assert zstack.best_focus_index(floorless, ALL, phase=True) == 4  # the earlier score, floor removed
    assert zstack.best_focus_index(floorless, ALL) == 0


def test_a_pedestal_on_the_sharpest_plane_alone_does_not_change_the_choice():
    """Dividing by mean squared would punish that plane for its offset (its mean grows, its structure does not); dividing by variance does not."""
    stack = _stack()
    lifted = stack.copy()
    lifted[0] += 300
    assert _winner(lifted, lambda p: ndimage.gaussian_laplace(p, 3).var() / p.mean() ** 2) != 0
    assert zstack.best_focus_index(lifted, ALL) == 0


def _floorless_uint16() -> np.ndarray:
    return np.clip(_stack() - 5, 0, None).astype(np.uint16)


def test_the_phase_flag_reaches_the_score_through_the_loader(tmp_path):
    """``load_2d_reduced(phase=True)`` must score with the phase rule: on this stack the two rules disagree
    (phase picks the dim plane 4, fluorescence plane 0), so dropping ``phase=phase`` at the call fails it."""
    import tifffile

    from pipeline.io import load_2d_reduced
    from pipeline.zstack import ZSpec

    path = tmp_path / "bf.tif"
    tifffile.imwrite(str(path), _floorless_uint16(), photometric="minisblack")
    for handling in ("max", "best_focus"):
        spec = ZSpec(handling=handling)
        assert load_2d_reduced(path, spec, phase=True).plane_index == 4, handling
    assert load_2d_reduced(path, ZSpec(handling="best_focus")).plane_index == 0  # fluorescence: the other rule


def test_a_phase_plane_with_no_positive_mean_scores_zero():
    """Gradient energy over mean squared is scale-free, so a negative-mean plane would tie a positive one of the
    same sharpness; the guard is what stops a negative plane winning on a sharper pattern."""
    sharp = _stack()[0] - 5
    blurred = ndimage.gaussian_filter(sharp, 3.0)
    stack = np.stack([blurred, -sharp])
    assert stack[1].mean() < 0
    assert zstack.best_focus_index(stack, [0, 1], phase=True) == 0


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
