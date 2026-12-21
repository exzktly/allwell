"""The one scale-bar rule (``review/domain/scale_bar.py``), shared by the Tracking film and the Cell Inspector's surface.

The rule itself is checked here, importing only the domain module, so the file survives a build without either page. Each
page's use of it is checked in that page's own files, which go with the page when it is removed:
``tests/test_tracking_film_scale_bar.py`` (the film's bar against its rule as it stood before the move) and
``tests/test_cell_inspector_scale_bar.py`` (the surface's bar against half its extent)."""

from __future__ import annotations

from review.domain import scale_bar as sb


def test_the_largest_length_that_fits_is_chosen_and_none_when_nothing_fits():
    assert sb.largest_bar(lambda um: um <= 7) == 5
    assert sb.largest_bar(lambda um: um <= 1000) == 1000
    assert sb.largest_bar(lambda um: um < 1) is None
    assert sb.largest_bar(lambda um: um in (2, 50)) == 50                   # the largest, not the first or the last tried


def test_a_bar_is_labelled_with_its_length():
    assert sb.bar_label(5) == "Scale bar: 5 µm" and sb.bar_label(20.0) == "Scale bar: 20 µm"
