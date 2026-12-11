"""``best_focus_index`` must not be won by a dim, near-empty, noise-dominated plane.

The shape is the public CHO stack's: a sharp bright plane, progressively defocused
dimmer planes, and a last plane that holds almost nothing, all on a camera floor of
about 5 grey levels. Dividing gradient energy by the plane's variance scores the
near-empty plane highest (its variance is mostly noise); dividing by the squared
mean picks the sharp plane.
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage

from pipeline import zstack


def _cho_shaped_stack() -> np.ndarray:
    rng = np.random.default_rng(1)
    r = np.random.default_rng(0)
    cells = np.zeros((128, 128))
    for _ in range(40):
        y, x = r.integers(8, 120, 2)
        cells[y, x] = r.uniform(0.6, 1.0)
    base = ndimage.gaussian_filter(cells, 3.0)
    base /= base.max()
    planes = []
    for k in range(4):
        blurred = ndimage.gaussian_filter(base, 1.2 * k) if k else base
        planes.append(blurred * 3000 * 0.55 ** k)
    stack = np.array(planes) + 5 + rng.normal(0, 1.5, (4, 128, 128))
    dim = 5 + rng.normal(0, 1.5, (128, 128)) + ndimage.gaussian_filter(base, 2) * 15
    return np.concatenate([stack, dim[None]])


def _variance_winner(stack: np.ndarray) -> int:
    """The old rule: gradient energy over the plane's variance."""
    scores = []
    for p in stack:
        g = np.mean(ndimage.sobel(p, axis=1) ** 2 + ndimage.sobel(p, axis=0) ** 2)
        scores.append(g / p.var())
    return int(np.argmax(scores))


def test_the_dim_noisy_plane_does_not_win():
    stack = _cho_shaped_stack()
    assert _variance_winner(stack) == 4  # the old score is won by the near-empty last plane
    assert zstack.best_focus_index(stack, [0, 1, 2, 3, 4]) == 0


def test_scaling_the_whole_stack_keeps_the_winner():
    stack = _cho_shaped_stack()
    assert zstack.best_focus_index(stack * 7.5, [0, 1, 2, 3, 4]) == 0
    assert zstack.best_focus_index(stack * 0.01, [0, 1, 2, 3, 4]) == 0


def test_a_plane_with_no_positive_mean_scores_zero():
    textured = np.random.default_rng(2).random((16, 16)) * 100 + 1
    negative = -textured  # strong gradients, but mean <= 0
    assert zstack.best_focus_index(np.stack([negative, textured]), [0, 1]) == 1
    assert zstack.best_focus_index(np.stack([negative, negative * 2]), [0, 1]) == 0
