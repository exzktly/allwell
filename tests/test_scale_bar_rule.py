"""The one scale-bar rule (``review/domain/scale_bar.py``), shared by the Tracking film and the Cell Inspector's surface.

The film's bar is checked against its own rule as it stood before the move (the old loop, kept here as the oracle) over a
grid of pixel sizes and window sides, so the move changed no length; the inspector's against half the surface's extent."""

from __future__ import annotations

import itertools

import pytest

from review.domain import scale_bar as sb
from review.features.cell_inspector import inspector_compute as ic
from review.features.tracking import film_compute


def _film_bar_before_the_move(um_per_px, side_px):
    if not um_per_px or um_per_px <= 0 or side_px <= 0:
        return None
    best = None
    for um in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000):
        if um / um_per_px <= side_px / 3.0:
            best = (um, um / um_per_px)
    return best


def test_the_films_bar_is_what_it_was_before_the_rule_moved():
    sizes = (None, 0, -1.0, 0.05, 0.1083, 0.325, 0.65, 1.0, 2.6, 13.0, 400.0)
    sides = (0, 1, 2, 3, 7, 30, 96, 160, 512, 2048, 100000)
    for um_per_px, side in itertools.product(sizes, sides):
        assert film_compute.scale_bar(um_per_px, side) == _film_bar_before_the_move(um_per_px, side), (um_per_px, side)


def test_the_largest_length_that_fits_is_chosen_and_none_when_nothing_fits():
    assert sb.largest_bar(lambda um: um <= 7) == 5
    assert sb.largest_bar(lambda um: um <= 1000) == 1000
    assert sb.largest_bar(lambda um: um < 1) is None
    assert sb.largest_bar(lambda um: um in (2, 50)) == 50                   # the largest, not the first or the last tried


@pytest.mark.parametrize(("extent", "want"), [(1.0, 1), (3.9, 1), (4.0, 2), (25.0, 10), (99.9, 20), (250.0, 100), (2400.0, 1000)])
def test_the_surfaces_bar_is_the_largest_within_half_its_extent(extent, want):
    assert ic.scale_bar_um(extent) == want


def test_a_bar_is_labelled_with_its_length():
    assert sb.bar_label(5) == "Scale bar: 5 µm" and sb.bar_label(20.0) == "Scale bar: 20 µm"
