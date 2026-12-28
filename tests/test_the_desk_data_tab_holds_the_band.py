"""At the desk the inspector opens by default on its Data tab, and the Data tab is the page's controls band.

While the inspector is open at a desk, ``review/core/desk_data_band`` lays the page's band out as a one-column form
(``ControlBand.setForm`` with a page the inspector owns) and lends that page as the Data tab, hiding the band on its
page; closing the inspector, changing page or leaving the desk puts every control back in the row. A window's
inspector starts *wanted*, so ``inspector_service.sync`` opens it, on the Data tab, on the first page that has
anything for it.

The widget halves are driven bare; the decision is driven through the real Nanowells page builder in the minimal shell
of ``test_nanowell_page.py``, pressing the band's tab group as a user does.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QComboBox, QPushButton, QWidget  # noqa: E402

from review.core import desk_data_band  # noqa: E402
from review.core import inspector_service as svc  # noqa: E402
from review.core.band_fixed_actions import group_of  # noqa: E402
from tests.test_nanowell_page import _loaded, page  # noqa: E402,F401
from widgets.control_band import ControlBand  # noqa: E402
from widgets.inspector import Inspector  # noqa: E402


def _bare(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    band = ControlBand(host)
    first, second = QComboBox(), QComboBox()
    first.addItem("GFP")
    second.addItem("Mean")
    band.add_scope("Channel", first)
    band.add_scope("Property", second)
    run = QPushButton("Run")
    band.add_action(run)
    insp = Inspector()
    insp.setTabs([("data", "Data"), ("appearance", "Appearance"), ("detail", "Detail")])
    qtbot.addWidget(insp)
    return host, band, first, second, run, insp


def test_a_held_band_is_the_data_tab_and_goes_back_to_its_row_in_order(qtbot):
    """Wrong implementations: the controls copied rather than moved (the page's connections no longer land), the band
    left shown (an empty row above the plot), the page the inspector owns never dropped, or the controls put back out
    of order."""
    host, band, first, second, run, insp = _bare(qtbot)
    host.show()
    before = band.scopeItems()
    assert desk_data_band.hold(insp, band)
    page = insp.tabWidget("data")
    assert page is not None and page.objectName() == "ControlBandForm"
    assert page.isAncestorOf(first) and page.isAncestorOf(second) and page.isAncestorOf(run)
    assert not band.isAncestorOf(first)
    assert band.isHidden() and desk_data_band.is_held(band)
    assert not desk_data_band.hold(insp, band), "held twice"
    desk_data_band.release(insp, band)
    assert insp.tabWidget("data") is None
    assert band.scopeItems() == before and band.actions() == [run]
    assert band.isAncestorOf(first) and band.isAncestorOf(run)
    assert not band.isHidden() and not desk_data_band.is_held(band)


def test_a_band_its_page_had_hidden_stays_hidden_when_it_comes_back(qtbot):
    _host, band, *_rest, insp = _bare(qtbot)
    band.hide()
    assert desk_data_band.hold(insp, band)
    desk_data_band.release(insp, band)
    assert band.isHidden()


def test_a_band_with_nothing_but_its_buttons_or_only_hidden_controls_is_not_a_data_tab(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    band = ControlBand(host)
    band.add_action(QPushButton("Share"))
    assert not desk_data_band.can_hold(band)
    combo = QComboBox()
    band.add_scope("Channel", combo)
    assert desk_data_band.can_hold(band)
    for w in band.scopeItems():
        w.hide()                                    # another leaf's control of a shared band
    assert not desk_data_band.can_hold(band)
    insp = Inspector()
    qtbot.addWidget(insp)
    assert not desk_data_band.hold(insp, band) and insp.tabWidget("data") is None
    assert not desk_data_band.can_hold(None)


def test_a_window_s_inspector_starts_wanted(page):  # noqa: F811
    """The default the user asked for: nothing has opened it, and it is wanted, so ``sync`` opens it."""
    assert svc.host(page).wanted is True


def _band(page):  # noqa: F811
    band = page.widgets.get("_nw_metric_cb").parentWidget()
    while not isinstance(band, ControlBand):
        band = band.parentWidget()
    return band


def test_the_inspector_opens_on_its_own_on_the_data_tab_holding_the_band(page, qtbot, monkeypatch):  # noqa: F811
    """A page change at the desk, with nothing pressed: the inspector opens on the Data tab and the page's Metric
    combo is in it. Wrong implementations: the inspector left closed until a tab is pressed (the old default), opened
    on Appearance, or opened with the band still in its row and the Data tab greyed."""
    _loaded(qtbot, page)
    band = _band(page)
    metric = page.widgets.get("_nw_metric_cb")
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Nanowells")
    assert not svc.is_open(page)
    svc.sync(page)                                  # the page change that brings Nanowells on screen
    insp = svc.inspector(page)
    assert svc.is_open(page) and insp.currentTab() == "data"
    assert insp.tabWidget("data").isAncestorOf(metric) and band.isHidden()
    assert group_of(band).current() == "data"


def test_pressing_the_tab_group_moves_the_band_into_the_data_tab_and_closing_puts_it_back(page, qtbot):  # noqa: F811
    """The real control: the group's Data segment. Closed, the controls are in the row and the Data page's Settings
    button is hidden at the desk; open, they are rows of the Data tab and Settings is one of them."""
    _loaded(qtbot, page)
    band = _band(page)
    group = group_of(band)
    metric = page.widgets.get("_nw_metric_cb")
    settings = page.widgets.get("_nw_data_btn")
    svc.close(page)
    assert not svc.is_open(page) and band.isAncestorOf(metric) and not band.isHidden()
    assert settings.isHidden() and svc.host(page).wanted is False
    group.segment("data").click()
    insp = svc.inspector(page)
    assert svc.is_open(page) and insp.currentTab() == "data"
    form_page = insp.tabWidget("data")
    assert form_page.isAncestorOf(metric) and form_page.isAncestorOf(settings)
    assert not settings.isHidden(), "the Data page's button is not a row of the form"
    assert band.isHidden() and group in insp.headerActions()
    settings.click()                                 # the Data page opens on top of the form
    assert insp.depth() == 1 and insp.currentWidget() is page.widgets.get("_nw_data_panel")
    insp.back_button.click()                         # back to the form
    assert insp.depth() == 0 and insp.currentWidget() is form_page
    group.segment("data").click()                    # the lit one closes it
    assert not svc.is_open(page)
    assert not svc.is_open(page)
    assert band.isAncestorOf(metric) and not band.isHidden() and band.isAncestorOf(group)
    assert settings.isHidden()


def test_a_page_change_keeps_the_tab_the_user_is_on(page, qtbot, monkeypatch):  # noqa: F811
    """The Data tab is the default, not a reset: on Appearance, a page change keeps Appearance, though the band goes
    home and comes back (taking the Data tab with it) on the way."""
    _loaded(qtbot, page)
    group = group_of(_band(page))
    group.segment("appearance").click()
    insp = svc.inspector(page)
    assert insp.currentTab() == "appearance"
    leaf = {"name": "Nanowells"}
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: leaf["name"])
    svc.host(page).leaf = ""                         # as on a page change back to this page
    svc.sync(page)
    assert svc.is_open(page) and insp.currentTab() == "appearance"
    assert insp.isTabEnabled("data")


def test_a_page_change_keeps_the_data_tab_though_the_band_takes_it_away_on_the_way(page, qtbot, monkeypatch):  # noqa: F811
    """On Data, a page change releases the band (the tab goes, and the inspector falls to Appearance) and holds the
    next page's (the tab comes back): the user must still be on Data, not left on the tab the fall landed on."""
    _loaded(qtbot, page)
    group = group_of(_band(page))
    svc.close(page)
    group.segment("data").click()
    insp = svc.inspector(page)
    assert insp.currentTab() == "data"
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Nanowells")
    svc.host(page).leaf = ""                         # as on a page change back to this page
    svc.sync(page)
    assert svc.is_open(page) and insp.currentTab() == "data"


def test_closing_from_the_header_keeps_every_control_alive_and_in_its_row(page, qtbot):  # noqa: F811
    """✕ gives back everything the inspector was lent, and the form's page is the inspector's own, which it deletes:
    the band must be released first, or the page goes with the page's controls still in it."""
    import shiboken6
    from PySide6.QtWidgets import QApplication

    _loaded(qtbot, page)
    band = _band(page)
    metric = page.widgets.get("_nw_metric_cb")
    svc.close(page)
    group_of(band).segment("data").click()
    assert svc.inspector(page).tabWidget("data").isAncestorOf(metric)
    svc.inspector(page).close_button.click()
    for _ in range(3):
        QApplication.processEvents()                 # a deleteLater runs here
    assert shiboken6.isValid(metric) and band.isAncestorOf(metric) and not band.isHidden()


def test_a_page_with_no_data_page_of_its_own_opens_on_data_from_the_group(qtbot, mini_dataset):
    """Bar Plots has no Data page (only Nanowells does), so its Data tab is empty until the band is lent as the
    inspector opens: the group's Data segment must open it rather than refuse a tab that is not filled yet."""
    from tests._minimal_shell import build_page

    ctx, _window, _frame, bands = build_page(qtbot, "Bar Plots", mini_dataset)
    band = bands[0]
    svc.close(ctx)
    assert band.isVisible() and svc.inspector(ctx).tabWidget("data") is None
    group = group_of(band)
    assert group.segment("data").isEnabled()
    group.segment("data").click()
    insp = svc.inspector(ctx)
    assert svc.is_open(ctx) and insp.currentTab() == "data"
    assert desk_data_band.is_held(band) and insp.tabWidget("data") is band.form().host


def test_a_segmented_control_wider_than_the_column_gives_way_and_gets_its_segments_back(qtbot):
    """Spatial's *Level* (Cell · Colony · Intra-colony · Surface) is wider than the inspector's column: held, the
    band lets each segmented control collapse to a pop-up of its choices, as an inspector row's do; released, each
    gets back what it had (a control already collapsible stays so)."""
    from widgets.segmented_control import SegmentedControl

    host, band, *_rest, insp = _bare(qtbot)
    level, already = SegmentedControl(), SegmentedControl()
    for seg in (level, already):
        for text in ("Cell", "Colony", "Intra-colony", "Surface"):
            seg.addSegment(text)
    already.setCollapsible(True)
    band.add_scope("Level", level)
    band.add_scope("Other", already)
    assert desk_data_band.hold(insp, band)
    assert level.isCollapsible() and already.isCollapsible()
    desk_data_band.release(insp, band)
    assert not level.isCollapsible(), "the row's control was left collapsible"
    assert already.isCollapsible()


def test_the_walk_s_keys_still_step_it_while_the_resolve_guide_covers_the_band(page, qtbot):  # noqa: F811
    """During a Resolve walk the Data tab shows the walk's guide over the band's form, so the band's Queue group is not
    on screen. ← → Esc are the walk's keys and must still act: they are most of a fifty-click walk."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from review.features.nanowell import _anchor_queue as aq
    from review.features.nanowell import anchor_queue_compute as aqc
    from review.features.nanowell import controller as nwc

    _loaded(qtbot, page)
    st = page.state.feature_slice("nanowell")
    queue = aqc.AnchorQueue([aqc.QueueItem("A01", "t_a"), aqc.QueueItem("A01", "t_c")], index=0,
                            data_dir=str(page.state.dataset.data_dir))
    st.anchor_queue = queue
    nwc.set_view(page, aq.current_view(page))
    page.widgets.get("_nw_refresh_controls")()
    assert svc.is_showing(page, page.widgets.get("_nw_resolve_guide"))
    assert not page.widgets.get("_nw_queue_skip_btn").isVisibleTo(page.window), "the case this test is for"
    window = page.window
    window.show()
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow, timeout=5000)
    QTest.keyClick(window, Qt.Key_Right)
    assert queue.index == 1
    QTest.keyClick(window, Qt.Key_Escape)
    assert aq.active_queue(page) is None
