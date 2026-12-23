"""The Nanowells page's saved beeswarm: every word and mark in dark ink on the white page, and a heading that says when.

The heading is a title set to the left of its axes, an artist of its own that the switch to the publication look passed
over, so it was saved in the dark card's near-white. The diamonds of the wells' medians kept theirs too.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from matplotlib.colors import to_hex  # noqa: E402

from review.features.nanowell import distribution_compute as dc  # noqa: E402
from tests.test_nanowell_page import _loaded, page  # noqa: E402,F401
from widgets.plot_card import plot_tokens  # noqa: E402


def _colours(page) -> tuple[list, list]:  # noqa: F811
    axes = [ax for ax in page.widgets.get("_nw_fig").axes if ax._left_title.get_text()]
    diamonds = [ln for ax in axes for ln in ax.lines if ln.get_marker() == "D"]
    return ([(ax._left_title.get_text(), to_hex(ax._left_title.get_color())) for ax in axes],
            [to_hex(c) for ln in diamonds for c in (ln.get_markerfacecolor(), ln.get_markeredgecolor())])


@pytest.mark.parametrize("axis", [dc.WELLS, dc.TIME])
def test_the_picture_is_taken_in_dark_ink_and_the_page_gets_its_own_back(page, qtbot, monkeypatch, axis):  # noqa: F811
    from review.features.nanowell.tab_view import VIEWS

    st = _loaded(qtbot, page)
    page.widgets.get("_nw_view_bar").setCurrentIndex([k for k, _l in VIEWS].index("distribution"))
    combo = page.widgets.get("_nw_tp_cb")
    combo.setCurrentIndex(combo.findData("t_a"))
    page.widgets.get("_nw_axis_seg").setCurrentByData(axis)
    qtbot.waitUntil(lambda: st.axis == axis and bool(_colours(page)[0]))
    qtbot.wait(50)
    titles, diamonds = _colours(page)
    screen = to_hex(plot_tokens("screen")[1])
    assert {c for _t, c in titles} == {screen} and set(diamonds) <= {screen}
    if axis == dc.WELLS:
        assert [t for t, _c in titles] == ["At 5 h"]          # the Timepoint as its control names it, not "t_a · 5 h"
    else:
        assert diamonds                                       # one a well a timepoint: the wells' medians

    card = page.widgets.get("_nw_card")
    taken = []
    real = card.figure.savefig
    monkeypatch.setattr(card.figure, "savefig", lambda *a, **k: (taken.append(_colours(page)), real(*a, **k)))
    card.saveFigureToGallery()
    assert taken
    ink = to_hex(plot_tokens("publication")[1])
    assert ink != screen
    for titles, diamonds in taken:
        assert {c for _t, c in titles} == {ink} and set(diamonds) <= {ink}
    assert {c for _t, c in _colours(page)[0]} == {screen} and set(_colours(page)[1]) <= {screen}
