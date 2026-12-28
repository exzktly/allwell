"""While the inspector is open at a desk, the page's tab group — Data | Appearance | Detail | Share — sits in a cap
across the inspector's top, the inspector's width and level with the band, instead of at the end of the page's band
(the user's choice of the designer's option 1, #1375).

The band lends the group (``ControlBand.lendActions``) and the inspector holds it in its cap
(``Inspector.setHeaderActions``), hiding its own tab row while it does; ``inspector_service`` decides when — open at a
desk — and gives it back when it closes or the page changes. The widget halves are tested bare; the decision is driven
through the real Nanowells page builder in the minimal shell of ``test_nanowell_page.py``, pressing the group.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QComboBox, QPushButton  # noqa: E402

from review.core import inspector_service as svc  # noqa: E402
from review.core.band_fixed_actions import group_of  # noqa: E402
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


def _group(page):
    band = page.widgets.get("_nw_metric_cb").parentWidget()
    while not isinstance(band, ControlBand):
        band = band.parentWidget()
    return band, group_of(band)


def test_the_open_inspector_holds_the_page_s_tab_group_across_its_top_and_gives_it_back(page, qtbot):  # noqa: F811
    """Wrong implementations: the group left in the band (the row keeps its width), the inspector's own tab row
    still shown under it (two controls choosing one tab), the group not stretched to the inspector, or never given
    back."""
    _loaded(qtbot, page)
    band, group = _group(page)
    assert band.actions()[-1] is group
    group.segment("appearance").click()
    insp = svc.inspector(page)
    assert svc.is_open(page) and insp.currentTab() == "appearance" and group.current() == "appearance"
    assert insp.headerActions() == [group] and not band.isAncestorOf(group) and group not in band.actions()
    assert insp._tab_row.isHidden(), "the inspector's own tab row is shown under the group"
    assert group.sizePolicy().horizontalPolicy() == group.sizePolicy().Policy.Expanding
    group.segment("data").click()                         # another tab: switches, stays open
    assert svc.is_open(page) and insp.currentTab() == "data" and group.current() == "data"
    group.segment("data").click()                         # the lit one closes it
    assert not svc.is_open(page) and group.current() is None
    assert insp.headerActions() == [] and band.actions()[-1] is group and band.isAncestorOf(group)
    assert group.sizePolicy().horizontalPolicy() != group.sizePolicy().Policy.Expanding


def test_a_page_change_gives_the_last_page_s_buttons_back_before_the_tabs_are_filled(page, qtbot, monkeypatch):  # noqa: F811
    """Lent, the last page's group sits in the inspector, where a finder asking whether a button belongs to the page
    on screen says yes: the Style tab was filled from Bar Plots' Style button on Statistics, which held the
    inspector open there and narrowed the page. Every finder runs after it is home."""
    _loaded(qtbot, page)
    _band, group = _group(page)
    group.segment("appearance").click()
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


def test_the_cap_follows_the_band_as_it_wraps(page, qtbot):  # noqa: F811
    """The cap across the inspector's top is as tall as the band while the band stays in its row. It was sized once,
    as the inspector opened, so a band that wrapped to a second row as the page narrowed stood taller than its cap
    (#1385 review row C3). A band stays in its row when it has no control of its own to be the Data tab with, so its
    controls are hidden here, as another leaf's are on a shared band."""
    _loaded(qtbot, page)
    band, group = _group(page)
    svc.close(page)
    hidden = [w for w in band.scopeItems() if not w.isHidden()]
    for w in hidden:
        w.hide()
    group.segment("appearance").click()
    insp = svc.inspector(page)
    assert svc.is_open(page) and not band.isHidden(), "a band with nothing to show was made the Data tab"
    for _ in range(3):
        QApplication.processEvents()                       # the opening's own re-level, a turn of the loop later
    assert insp._actions_row.minimumHeight() == band.height()
    band.setFixedHeight(band.height() + 36)                # what a second row of controls does to it
    QApplication.processEvents()
    assert insp._actions_row.minimumHeight() == band.height(), "the cap kept the band's height from when it opened"
    group.segment("appearance").click()                    # closed: the band's buttons go home, the cap is not held
    assert svc.host(page).relevel is None


def test_the_cap_is_one_row_while_the_band_is_the_data_tab(page, qtbot):  # noqa: F811
    """With the band held as the Data tab and hidden on its page there is no row to stand level with; the band's last
    height (two or three rows wrapped at the page's width) left that much empty cap above the Data tab."""
    from ui import theme

    _loaded(qtbot, page)
    band, group = _group(page)
    svc.close(page)
    band.setFixedHeight(band.height() + 36)                # wrapped to a second row before it left
    group.segment("data").click()
    for _ in range(3):
        QApplication.processEvents()
    insp = svc.inspector(page)
    assert band.isHidden()
    assert insp._actions_row.minimumHeight() == ControlBand.ROW_H + 2 * theme.Spacing.sm
