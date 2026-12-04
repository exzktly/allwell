"""No text on a Nanowells figure is drawn smaller than the smallest size a figure in this app is read at.

The UX review read the Statistics report as ~10 px grey monospace, Extremes' crop metrics at 6.5 pt, and the Array's
nanowell addresses shrunk to 5 pt to fit a small nanowell — each below ``theme.PlotType.caption``, the size the app's
figures use for their smallest running text. Where a label cannot fit at that size the views already have a way to
say so (Array leaves an address out and counts it in the footer; the report counts the lines it left out), so
shrinking past it trades a word nobody can read for one the figure could have accounted for.

Every view is drawn through the real page, at the desk and on a figure a phone's width, and every visible text artist
on the figure is measured: titles, tick labels, legends, footers, notes and labels drawn in the data.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from ui import theme  # noqa: E402
from review.features.nanowell import controller as nwc  # noqa: E402
from review.features.nanowell.controls import VIEWS  # noqa: E402
from tests.test_nanowell_page import _loaded  # noqa: E402
from tests.test_nanowell_page_views_ui import _choose_view, page  # noqa: E402,F401  (fixture)

FLOOR_PT = theme.PlotType.caption
#: A phone's figure: 406 px across, the width the every-page tour measures a phone's Nanowells card at.
PHONE_PX = (406, 720)


def _texts(fig):
    found = list(fig.texts)
    for ax in fig.axes:
        found += list(ax.texts) + [ax.title, ax._left_title, ax._right_title, ax.xaxis.label, ax.yaxis.label]
        found += list(ax.get_xticklabels()) + list(ax.get_yticklabels())
        legend = ax.get_legend()
        if legend is not None:
            found += list(legend.get_texts()) + [legend.get_title()]
    for legend in fig.legends:
        found += list(legend.get_texts()) + [legend.get_title()]
    return [t for t in found if t.get_visible() and t.get_text().strip()]


def _too_small(ctx, qtbot):
    st = ctx.state.feature_slice("nanowell")
    out = []
    for key, _label in VIEWS:
        _choose_view(ctx, key)
        qtbot.waitUntil(lambda: not st.computing, timeout=20000)
        nwc.redraw(ctx)
        fig = ctx.widgets.get("_nw_fig")
        fig.canvas.draw()
        out += sorted({(key, str(t.get_gid()), round(t.get_fontsize(), 2), t.get_text()[:40].replace("\n", " "))
                       for t in _texts(fig) if t.get_fontsize() < FLOOR_PT - 1e-6})
    return out


def test_no_nanowell_text_is_drawn_below_the_caption_size_at_the_desk(page, qtbot):
    _loaded(qtbot, page)
    assert _too_small(page, qtbot) == []


def test_no_nanowell_text_is_drawn_below_the_caption_size_on_a_phone(page, qtbot):
    _loaded(qtbot, page)
    canvas = page.widgets.get("_nw_canvas")
    canvas.setFixedSize(*PHONE_PX)
    qtbot.waitUntil(lambda: abs(page.widgets.get("_nw_fig").get_figwidth() * page.widgets.get("_nw_fig").dpi
                                - PHONE_PX[0]) < 2, timeout=5000)
    assert _too_small(page, qtbot) == []
