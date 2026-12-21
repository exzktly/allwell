"""The Cell Inspector's surface bar goes through the shared rule (``review/domain/scale_bar.py``): the largest length within
half the surface's extent."""

from __future__ import annotations

import pytest

from review.features.cell_inspector import inspector_compute as ic


@pytest.mark.parametrize(("extent", "want"), [(1.0, 1), (3.9, 1), (4.0, 2), (25.0, 10), (99.9, 20), (250.0, 100), (2400.0, 1000)])
def test_the_surfaces_bar_is_the_largest_within_half_its_extent(extent, want):
    assert ic.scale_bar_um(extent) == want
