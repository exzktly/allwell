"""While the inspector is open at a desk, a page's Display, Style and Share sit above it, not at the end of the page's
band (the user's decision: at 916 px, the page's width with the inspector open, Bar Plots' and Response Curves' bands
wrapped to two rows).

The band lends them (``ControlBand.lendActions``) and the inspector holds them in a row above its header
(``Inspector.setHeaderActions``); ``inspector_service`` decides when — open at a desk — and gives them back when it
closes. The widget halves are tested bare; the decision is driven through the real Nanowells page builder in the
minimal shell of ``test_nanowell_page.py``, pressing the band's own Display button.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QComboBox, QPushButton  # noqa: E402

from review.core import inspector_service as svc  # noqa: E402
from review.core.band_fixed_actions import fixed_actions  # noqa: E402
from tests.test_nanowell_page import _loaded, page  # noqa: E402,F401
from widgets.control_band import ControlBand  # noqa: E402
from widgets.inspector import Inspector  # noqa: E402


def test_a_band_lends_the_actions_asked_for_and_any_added_while_lending_and_takes_them_back(qtbot):
    band = ControlBand()
    qtbot.addWidget(band)
    band.add_scope("Channel", QComboBox())
    keep, a, b = QPushButton("Run"), QPushButton("Display"), QPushButton("Share")
    for w in (keep, a, b):
        band.add_action(w)
    b.hide()
    insp = Inspector()
    qtbot.addWidget(insp)
    fixed = lambda w: w.text() in ("Display", "Style", "Share")  # noqa: E731
    lent = band.lendActions(fixed, insp.setHeaderActions)
    assert lent == [a, b] and band.actions() == [keep] and band.lentActions() == [a, b]
    assert band.lendActions(lambda w: True, insp.setHeaderActions) == []      # lent once until taken back
    assert insp.headerActions() == [a, b] and insp.isAncestorOf(a) and b.isHidden()
    # A leaf built after the band lent (Plotting's are built lazily): its button goes where its siblings are.
    late, other = QPushButton("Style"), QPushButton("Run 2")
    band.add_action(late)
    band.add_action(other)
    assert insp.headerActions() == [a, b, late] and band.actions() == [keep, other]
    b.show()                                               # the page shows one meanwhile
    assert insp.takeHeaderActions() == [a, b, late] and insp.headerActions() == []
    band.reclaimActions()
    assert band.actions() == [keep, other, a, b, late] and band.lentActions() == []
    assert band.isAncestorOf(a) and not b.isHidden()
    band.add_action(QPushButton("After"))                  # no longer lending: it stays in the row
    assert insp.headerActions() == []


def test_the_open_inspector_holds_the_page_s_display_style_and_share_and_gives_them_back(page, qtbot):  # noqa: F811
    _loaded(qtbot, page)
    display = page.widgets.get("_nw_display_btn")
    band = display.parentWidget()
    assert isinstance(band, ControlBand)
    three = fixed_actions(band)
    assert [w.text() for w in three] == ["Display", "Style", "Share ▾"]
    assert band.actions()[-3:] == three
    qtbot.mouseClick(display, Qt.LeftButton)
    insp = svc.inspector(page)
    assert svc.is_open(page)
    assert insp.headerActions() == three and all(not band.isAncestorOf(w) for w in three)
    assert not any(w in band.actions() for w in three)
    assert fixed_actions(band) == three                     # still the band's, lent
    qtbot.mouseClick(display, Qt.LeftButton)                # the same button, now above the inspector, closes it
    assert not svc.is_open(page)
    assert insp.headerActions() == [] and band.actions()[-3:] == three
    assert all(band.isAncestorOf(w) for w in three)


def test_a_page_change_gives_the_last_page_s_buttons_back_before_the_tabs_are_filled(page, qtbot, monkeypatch):  # noqa: F811
    """Lent, the last page's buttons sit in the inspector, where a finder asking whether a button belongs to the page
    on screen says yes: the Style tab was filled from Bar Plots' Style button on Statistics, which held the
    inspector open there and narrowed the page. Every finder runs after they are home."""
    _loaded(qtbot, page)
    qtbot.mouseClick(page.widgets.get("_nw_display_btn"), Qt.LeftButton)
    insp = svc.inspector(page)
    assert insp.headerActions()
    seen = []

    def finder(ctx, _leaf):
        seen.append(list(insp.headerActions()))
        return {}

    monkeypatch.setattr(svc, "_root_finders", [finder, *svc._root_finders])
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Another page")
    svc.sync(page)
    assert seen and seen[0] == []
