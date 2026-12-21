"""The Tracking film's scale bar goes through the shared rule (``review/domain/scale_bar.py``) and draws the length it did
before the rule moved there: the old loop is kept here as the oracle, over a grid of pixel sizes and window sides."""

from __future__ import annotations

import itertools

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
