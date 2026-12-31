"""On screen a figure's title, axis labels and ticks are drawn at ``SCREEN_TYPE_SHARE`` of the Properties sizes;
an export keeps the sizes themselves.

Tracker row P1 (``_Docs/Markdowns/DESIGN_CRITIQUE_TRACKER.md``): the style pass applied the export's 18 pt to the
live card, so at 100 dpi a bar plot's ticks were 25 px — twice the page's own type — beside notes and counts drawn at
``PlotType.caption`` (7 pt) in the same figure. The Nanowells page already drew its figures at 0.62 of the Properties
sizes, and the other pages now do the same on screen.

The capture half matters as much as the screen half: Copy, Save figure and the gallery switch the card to
publication and save with no redraw, so the publication sizes have to come back through the theme switch itself.
Measured through the real ``PlotCard`` and the real style pass.
"""

from __future__ import annotations

import pytest
from widgets.outcome import Outcome

pytest.importorskip("PySide6")

PREF = 18.0


def _styled_card(qtbot, *, mode: str = "screen", type_scale: float | None = None):
    from review.core.plot_style import DEFAULT_EXPORT_STYLE_PREFS, apply_export_style_prefs
    from widgets.plot_card import PlotCard

    card = PlotCard()
    qtbot.addWidget(card)
    card.setPlotTheme(mode)
    ax = card.figure.add_subplot(1, 1, 1)
    if type_scale is not None:
        ax._aw_type_scale = type_scale
    ax.bar([0, 1, 2], [3, 1, 2])
    ax.set_xlabel("Well")
    ax.set_ylabel("Mean intensity")
    ax.set_title("Mean intensity")
    prefs = dict(DEFAULT_EXPORT_STYLE_PREFS)
    assert prefs["title_size"] == prefs["axis_label_size"] == prefs["tick_label_size"] == PREF
    apply_export_style_prefs(card.figure, prefs)
    return card, ax


def _sizes(ax) -> tuple[float, float, set[float]]:
    ticks = {round(t.get_fontsize(), 3) for t in ax.get_xticklabels() + ax.get_yticklabels()}
    return round(ax.title.get_fontsize(), 3), round(ax.yaxis.label.get_fontsize(), 3), ticks


@pytest.mark.qt
def test_a_screen_figure_draws_its_type_at_the_screen_share(qtbot):
    from review.core.plot_style import SCREEN_TYPE_SHARE

    _card, ax = _styled_card(qtbot)
    on_screen = round(PREF * SCREEN_TYPE_SHARE, 3)
    assert SCREEN_TYPE_SHARE == pytest.approx(0.62)
    assert _sizes(ax) == (on_screen, on_screen, {on_screen})


@pytest.mark.qt
def test_the_largest_text_on_screen_stays_within_twice_the_caption(qtbot):
    """The ratio the finding measured: 18 pt against the 7 pt caption was 2.6 to 1."""
    from ui import theme

    _card, ax = _styled_card(qtbot)
    title, label, ticks = _sizes(ax)
    assert max(title, label, *ticks) / theme.PlotType.caption <= 2.0


@pytest.mark.qt
def test_a_publication_figure_keeps_the_properties_sizes(qtbot):
    _card, ax = _styled_card(qtbot, mode="publication")
    assert _sizes(ax) == (PREF, PREF, {PREF})


@pytest.mark.qt
def test_a_theme_switch_moves_between_the_two_sets_of_sizes(qtbot):
    from review.core.plot_style import SCREEN_TYPE_SHARE

    card, ax = _styled_card(qtbot)
    card.setPlotTheme("publication")
    assert _sizes(ax) == (PREF, PREF, {PREF})
    card.setPlotTheme("screen")
    on_screen = round(PREF * SCREEN_TYPE_SHARE, 3)
    assert _sizes(ax) == (on_screen, on_screen, {on_screen})


@pytest.mark.qt
def test_a_capture_saves_the_publication_sizes_and_leaves_the_screen_ones(qtbot):
    from review.core.plot_style import SCREEN_TYPE_SHARE

    card, ax = _styled_card(qtbot)
    at_capture: list[tuple] = []
    real = card.figure.savefig

    def _spy(*a, **k):
        at_capture.append(_sizes(ax))
        return real(*a, **k)

    card.figure.savefig = _spy
    card._save_handler = lambda *a: Outcome(True, "Saved plot")
    card.saveFigureToGallery()
    on_screen = round(PREF * SCREEN_TYPE_SHARE, 3)
    assert at_capture and at_capture[0] == (PREF, PREF, {PREF}), "the saved image carries the Properties sizes"
    assert _sizes(ax) == (on_screen, on_screen, {on_screen}), "and the card returns to the screen's"


@pytest.mark.qt
def test_a_panel_with_a_smaller_share_of_its_own_keeps_it(qtbot):
    """The Nanowells grid draws at 0.5; the screen share must not shrink it further."""
    card, ax = _styled_card(qtbot, type_scale=0.5)
    assert _sizes(ax) == (9.0, 9.0, {9.0})
    card.setPlotTheme("publication")
    assert _sizes(ax) == (9.0, 9.0, {9.0})


@pytest.mark.qt
def test_a_title_shrunk_to_fit_keeps_its_fitted_size_across_a_switch(qtbot):
    from review.core.plot_style import SCREEN_TYPE_SHARE

    card, ax = _styled_card(qtbot)
    ax.title.set_fontsize(8.0)                      # what a fit to a narrow room wrote
    card.setPlotTheme("publication")
    assert ax.title.get_fontsize() == pytest.approx(8.0)
    card.setPlotTheme("screen")
    assert ax.title.get_fontsize() == pytest.approx(min(8.0, PREF * SCREEN_TYPE_SHARE))
