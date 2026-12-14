"""The dashed-outline rule is one function (``domain.dash_mask.look_only_dash_mask``) and it selects what Review's look-only
overlays always selected: the pixels on every other diagonal band, the band's width derived from the image size."""
from __future__ import annotations

import numpy as np
import pytest

from domain.dash_mask import look_only_dash_mask


def _the_review_renderers_original(h: int, w: int):
    """The function as ``review_image.renderer`` defined it before it moved (the oracle, kept verbatim)."""
    t = max(2, int(round(min(h, w) / 200)))
    dash = max(2 * t, int(round(min(h, w) / 25)))
    yy, xx = np.indices((h, w))
    return ((yy + xx) // dash) % 2 == 0


@pytest.mark.parametrize("h, w", [(20, 20), (64, 100), (400, 300), (700, 700), (2048, 2048), (5, 1000)])
def test_the_shared_mask_is_the_one_review_drew_with_before(h, w):
    got = look_only_dash_mask(h, w)
    assert got.dtype == bool and got.shape == (h, w)
    assert np.array_equal(got, _the_review_renderers_original(h, w))
