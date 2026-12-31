"""The Nanowells page's site detail — the inspector's Detail tab — through the page's real builder in a minimal
shell, at a desk and in phone layout.

Rendered at phone size, selecting one nanowell squeezed the Distribution figure into a strip a few pixels wide beside
the site detail, the detail's heading still said "Selected nanowells", the row of crop controls was cut to "Crops ove",
"Cel", "op ou", twelve crops sat in one row a few pixels each with their notes run together, and the figure's footer
was drawn over its lowest dots because phone layout's constrained layout ignored the room the renderer reserved.
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QLabel

from core import phone_layout
from tests.test_nanowell_page import _click_dot, _loaded, _page, _write_nanowell_dataset


@pytest.fixture
def phone():
    phone_layout.set_on(True)
    yield
    phone_layout.set_on(False)


@pytest.fixture
def page(qtbot, tmp_path):
    ctx = _page(qtbot, _write_nanowell_dataset(tmp_path))
    ctx.state.selection.selected_wells = {"A01", "B01"}
    return ctx


def test_on_a_phone_the_detail_is_in_the_controls_sheet_and_the_figure_keeps_the_page(qtbot, page, phone):
    """The detail used to take the page from the figure on a phone. It is the inspector's Detail tab now, and on a
    phone the inspector is the Controls sheet: the figure stays where it is, with its dots still there to tap."""
    from review.core import inspector_service as svc
    from tests.test_nanowell_subset_fits_a_phone import _Sheet

    sheet = _Sheet(qtbot, page, (432, 818))
    svc.set_phone_host(page, sheet)
    st = _loaded(qtbot, page)
    card, detail = page.widgets.get("_nw_card"), page.widgets.get("_nw_detail_pane")
    _click_dot(qtbot, page, ("A01", 1, 0))
    assert st.selected_sites == [["A01", 1, 0]]
    insp = svc.inspector(page)
    assert sheet.inspector_is_open() and insp.currentTab() == "detail" and insp.tabWidget("detail") is detail
    assert sheet.holder.isAncestorOf(detail) and detail.isVisibleTo(sheet.holder)
    assert insp.wantedSize() == "half", "the detail asks for the whole sheet, covering the plot it describes"
    assert not card.isHidden() and card.isVisibleTo(page.window), "the figure left the page for the detail"
    page.widgets.get("_nw_detail_clear_btn").click()
    assert st.selected_sites == [] and insp.tabWidget("detail") is None
    assert not card.isHidden()


def _window_rect(widget):
    from PySide6.QtCore import QRect

    return QRect(widget.mapTo(widget.window(), widget.rect().topLeft()), widget.size())


def test_at_a_desk_the_detail_is_the_inspector_s_tab_beside_the_whole_page(qtbot, page):
    """The site detail is the inspector's Detail tab: beside the page from its top to its bottom, with the band, the
    figure and its footer all to its left. Wrong implementation: the detail still a column of the page's own — then
    it is not inside the inspector, and Style opened beside it makes a second panel."""
    from review.core import inspector_service as svc
    from widgets.control_band import ControlBand

    _loaded(qtbot, page)
    _click_dot(qtbot, page, ("A01", 1, 0))
    detail, card = page.widgets.get("_nw_detail_pane"), page.widgets.get("_nw_card")
    insp = svc.inspector(page)
    assert svc.is_open(page) and insp.currentTab() == "detail" and insp.tabWidget("detail") is detail
    # The band is the inspector's Data tab while the inspector is open (``desk_data_band``), so its row is hidden; the
    # page's column is still where the band was built, and the figure must sit left of the inspector.
    band = next(b for b in page.window.findChildren(ControlBand) if b.isAncestorOf(card) or b.parentWidget().isAncestorOf(card))
    qtbot.waitUntil(lambda: detail.isVisible() and detail.width() > 0)
    d, i, c = _window_rect(detail), _window_rect(insp), _window_rect(card)
    column = _window_rect(band.parentWidget())       # the page's column: band, figure and footer
    assert i.top() <= column.top(), f"the inspector starts at y={i.top()}, below the page's top at y={column.top()}"
    assert i.bottom() >= column.bottom(), f"the inspector ends at y={i.bottom()}, above the page's at {column.bottom()}"
    assert c.right() < i.left(), "the figure runs under the inspector"
    if band.isVisible():
        assert _window_rect(band).right() < i.left(), "the band runs under the inspector"
    # The detail has exactly the tab's height: a figure asks for none of its own, and given its preferred height
    # instead it was 1,547 px in an 820 px tab, scrolled, its crops under the fold.
    slot = insp.slotOf(detail)
    qtbot.waitUntil(lambda: slot.verticalScrollBar().maximum() == 0, timeout=2000)
    assert d.bottom() <= i.bottom(), f"the detail runs to y={d.bottom()}, past the inspector's {i.bottom()}"
    assert d.height() >= i.height() * 0.6, f"the detail is {d.height()} px of the inspector's {i.height()}"
    strip = page.widgets.get("_nw_strip_canvas")
    assert _window_rect(strip).bottom() <= i.bottom() and strip.height() > 40, "the crop strip is under the fold"


@pytest.mark.parametrize("gate", [False, True], ids=["nothing", "window in the subset"])
def test_a_nanowell_deselected_while_its_page_is_off_screen_is_not_given_back(qtbot, page, monkeypatch, gate):
    from review.core import inspector_service as svc

    st = _loaded(qtbot, page)
    _click_dot(qtbot, page, ("A01", 1, 0))
    detail = page.widgets.get("_nw_detail_pane")
    insp = svc.inspector(page)
    real = svc.current_leaf(page)
    leaf = {"name": real}
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: leaf["name"])
    svc.sync(page)
    assert insp.tabWidget("detail") is detail
    leaf["name"] = "Bar Plots"
    svc.sync(page)
    if gate:
        page.widgets.register("_nw_gate_refresh", lambda: True)     # the Subset holds a window condition
    page.widgets.get("_nw_card").hide()                              # the page is off screen
    st.selected_sites = []
    page.widgets.get("_nw_show_detail")(False)
    leaf["name"] = real
    svc.sync(page)
    assert insp.tabWidget("detail") is None


def test_a_window_removed_from_the_subset_while_the_page_is_off_screen_is_not_given_back(qtbot, page, monkeypatch):
    from review.core import inspector_service as svc

    _loaded(qtbot, page)
    held = [True]
    page.widgets.register("_nw_gate_refresh", lambda: held[0])          # the Subset holds a window condition
    real = svc.current_leaf(page)
    leaf = {"name": real}
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: leaf["name"])
    svc.open_tab(page, "data")
    page.widgets.get("_nw_show_detail")(False)
    insp = svc.inspector(page)
    gate_page = page.widgets.get("_nw_gate_page")
    assert insp.tabWidget("detail") is gate_page
    leaf["name"] = "Bar Plots"
    svc.sync(page)
    page.widgets.get("_nw_card").hide()                                  # the page is off screen
    held[0] = False
    page.widgets.get("_nw_show_detail")(False)
    leaf["name"] = real
    svc.sync(page)
    assert insp.tabWidget("detail") is None


def test_picking_another_nanowell_updates_the_same_detail_in_place(qtbot, page):
    from review.core import inspector_service as svc

    st = _loaded(qtbot, page)
    _click_dot(qtbot, page, ("A01", 1, 0))
    detail = page.widgets.get("_nw_detail_pane")
    fig = page.widgets.get("_nw_detail_fig")
    named = lambda: [t.get_text().split(" — ")[0] for t in fig.texts if " — " in t.get_text()]   # noqa: E731
    first = named()
    assert len(first) == 1 and first[0].startswith("A01"), first
    _click_dot(qtbot, page, ("B01", 0, 0))
    assert st.selected_sites == [["B01", 0, 0]]
    assert svc.inspector(page).tabWidget("detail") is detail, "a second detail was built for the second pick"
    second = named()
    assert len(second) == 1 and second[0].startswith("B01"), f"the detail names {second}, not the nanowell just picked"


def test_a_redraw_never_reopens_a_detail_the_user_closed_but_a_new_pick_does(qtbot, page):
    """The detail is redrawn on every redraw of the page (a setting changed, its crops arriving). Wrong
    implementation: opening the inspector on each of those — it could then not be closed at all while a nanowell
    stayed selected."""
    from review.core import inspector_service as svc
    from review.features.nanowell import controller as nwc

    st = _loaded(qtbot, page)
    _click_dot(qtbot, page, ("A01", 1, 0))
    assert svc.is_open(page)
    svc.close(page)
    nwc.redraw(page)
    nwc.redraw_detail(page)
    qtbot.wait(50)
    assert st.selected_sites == [["A01", 1, 0]], "closing the inspector is not clearing the selection"
    assert not svc.is_open(page), "a redraw re-opened the inspector the user closed"
    # The tab is still the selected nanowell's: opening the inspector again finds it there.
    assert svc.inspector(page).tabWidget("detail") is page.widgets.get("_nw_detail_pane")
    _click_dot(qtbot, page, ("B01", 0, 0))
    assert svc.is_open(page) and svc.inspector(page).currentTab() == "detail"


def test_a_nanowell_the_page_comes_back_to_opens_nothing(qtbot, page):
    """Its well selected again, or a selection the dataset was left with: the detail is on the tab, the inspector closed."""
    from review.core import inspector_service as svc
    from review.features.nanowell import controller as nwc

    st = _loaded(qtbot, page)
    _click_dot(qtbot, page, ("A01", 1, 0))
    detail, insp = page.widgets.get("_nw_detail_pane"), svc.inspector(page)
    svc.close(page)
    for wells in ({"B01"}, {"A01", "B01"}):
        page.state.selection.selected_wells = set(wells)
        nwc.nw_on_selection_changed(page)
        qtbot.waitUntil(lambda: not st.computing, timeout=20000)
        nwc.redraw(page)
        assert not svc.is_open(page), wells
    page.widgets.get("_nw_show_detail")(False)                      # as when its series is not read yet
    page.widgets.get("_nw_show_detail")(True)
    assert not svc.is_open(page) and insp.tabWidget("detail") is detail
    st.selected_sites, st.site_asked = [["B01", 0, 0]], ("A01", 1, 0)    # restored, not the one asked for
    nwc.redraw(page)
    assert not svc.is_open(page) and insp.tabWidget("detail") is detail and st.site_asked is None


@pytest.mark.parametrize("how", ["go to", "scatter's link"])
def test_a_nanowell_asked_for_by_name_opens_its_detail_once(qtbot, page, monkeypatch, how):
    from types import SimpleNamespace

    from review.core import inspector_service as svc
    from review.features.nanowell import _goto_controller, _plot_links
    from review.features.nanowell import controller as nwc

    st = _loaded(qtbot, page)
    svc.host(page)
    svc.close(page)
    if how == "go to":
        monkeypatch.setattr(_goto_controller.gtc, "resolve", lambda *_a: SimpleNamespace(
            well="A01", address="1,0", site=("A01", 1, 0)))
        _goto_controller.go_to_nanowell(page, "1,0")
    else:
        page.window._notebook = SimpleNamespace(setCurrentByName=lambda _name: True)
        assert _plot_links.show_nanowell(page, "A01", 1, 0)
    assert st.selected_sites == [["A01", 1, 0]] and svc.is_open(page)
    assert svc.inspector(page).currentTab() == "detail" and st.site_asked is None
    svc.close(page)
    nwc.redraw(page)
    assert not svc.is_open(page)


def _link_then(page, monkeypatch, leave):
    """Scatter's link to a nanowell on a page whose tables are not read, then *leave()* before they land. Returns
    ``(state, leaf)``, *leaf* naming the page on screen."""
    from types import SimpleNamespace

    from review.core import inspector_service as svc
    from review.features.nanowell import _plot_links
    from review.features.nanowell import controller as nwc

    leaf = {"name": "Scatter Plot"}
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: leaf["name"])
    svc.host(page)
    svc.close(page)

    def show(name):
        leaf["name"] = name
        svc.sync(page)
        nwc.nw_on_activate(page)
        return True

    page.window._notebook = SimpleNamespace(setCurrentByName=show)
    assert _plot_links.show_nanowell(page, "A01", 1, 0)
    st = page.state.feature_slice("nanowell")
    assert st.metrics is None and st.computing and st.site_asked == ("A01", 1, 0)
    leave(leaf)
    return st, leaf


def test_a_nanowell_that_lands_after_the_page_was_left_is_nanowells_and_opens_nothing(qtbot, page, monkeypatch):
    from review.core import inspector_service as svc
    from review.features.nanowell import controller as nwc

    whole_page = page.window._h_pane.widget(0)

    def leave(leaf):
        leaf["name"] = "Scatter Plot"
        whole_page.hide()
        svc.sync(page)

    st, leaf = _link_then(page, monkeypatch, leave)
    qtbot.waitUntil(lambda: st.metrics is not None and not st.computing, timeout=20000)
    insp = svc.inspector(page)
    assert not svc.is_open(page) and insp.tabWidget("detail") is None and st.site_asked is None
    assert svc.remembered_pick(page, "Scatter Plot") is None
    leaf["name"] = "Nanowells"                                       # and back: lent, not opened
    whole_page.show()
    svc.sync(page)
    nwc.nw_on_activate(page)
    detail = page.widgets.get("_nw_detail_pane")
    assert not svc.is_open(page) and svc.remembered_pick(page, "Nanowells") is detail
    assert svc.open_tab(page, "detail") and insp.currentWidget() is detail


def test_a_nanowell_that_lands_in_split_view_s_other_pane_takes_no_focus(qtbot, page, monkeypatch):
    from PySide6.QtWidgets import QWidget

    from review.core import inspector_service as svc
    from review.core import split_view, tab_controller

    split = page.runtime.split
    other = QWidget()
    page.window._h_pane.addWidget(other)
    other.show()
    focused = []
    monkeypatch.setattr(split_view, "focus_split", lambda _ctx, top: focused.append(top))
    monkeypatch.setattr(tab_controller, "_resolve_leaf", lambda _ctx, top: top)

    def leave(leaf):
        leaf["name"] = "Scatter Plot"
        split.active, split.focused = True, "Scatter Plot"
        split.pane_widgets = {"Nanowells": page.window._h_pane.widget(0), "Scatter Plot": other}
        svc.sync(page)

    st, _leaf = _link_then(page, monkeypatch, leave)
    try:
        qtbot.waitUntil(lambda: st.metrics is not None and not st.computing, timeout=20000)
        assert focused == [] and not svc.is_open(page) and st.site_asked is None
        assert svc.inspector(page).tabWidget("detail") is None and svc.remembered_pick(page, "Scatter Plot") is None
        assert svc.remembered_pick(page, "Nanowells") is page.widgets.get("_nw_detail_pane")
    finally:
        split.active = False


def _link_to_a_well_not_read(qtbot, page, monkeypatch, *, view="distribution", site=("A01", 1, 0)):
    """The page read with B01 alone selected; then, from Scatter Plot, A01 selected and *site* of it asked for. Returns
    ``(state, leaf)``, on Nanowells with A01's table still being read."""
    from types import SimpleNamespace

    from review.core import inspector_service as svc
    from review.features.nanowell import _plot_links
    from review.features.nanowell import controller as nwc

    whole_page, leaf = page.window._h_pane.widget(0), {"name": "Nanowells"}
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: leaf["name"])
    page.state.selection.selected_wells = {"B01"}
    st = _loaded(qtbot, page)
    nwc.set_view(page, view)
    svc.close(page)

    def show(name):
        leaf["name"] = name
        whole_page.setVisible(name == "Nanowells")
        svc.sync(page)
        if name == "Nanowells":
            nwc.nw_on_activate(page)
        return True

    page.window._notebook = SimpleNamespace(setCurrentByName=show)
    show("Scatter Plot")
    page.state.selection.selected_wells = {"A01", "B01"}
    assert _plot_links.show_nanowell(page, *site)
    assert st.metrics is not None and st.computing and "A01" not in st.loaded_wells and st.site_asked == site
    assert not svc.is_open(page)
    return st, show


def _landed(qtbot, page, st):
    qtbot.waitUntil(lambda: not st.computing and "A01" in st.loaded_wells, timeout=20000)
    qtbot.wait(20)


def test_a_link_to_a_well_the_page_has_not_read_opens_when_it_lands(qtbot, page, monkeypatch):
    """The page holds other wells' tables, so it is redrawn from those while this one is read, without this nanowell."""
    from review.core import inspector_service as svc
    from review.features.nanowell import controller as nwc

    st, _show = _link_to_a_well_not_read(qtbot, page, monkeypatch)
    nwc.redraw(page)
    _landed(qtbot, page, st)
    assert svc.is_open(page) and svc.inspector(page).currentTab() == "detail" and st.site_asked is None
    assert svc.inspector(page).currentWidget() is page.widgets.get("_nw_detail_pane")


def _drop_nanowell(page, _show):
    from review.features.nanowell import controller as nwc

    nwc.clear_selection(page)
    page.state.feature_slice("nanowell").selected_sites = [["A01", 1, 0]]


def _drop_well(page, _show):
    from review.features.nanowell import controller as nwc

    for wells in ({"B01"}, {"A01", "B01"}):
        page.state.selection.selected_wells = wells
        nwc.nw_on_selection_changed(page)


def _drop_excluded(page, _show):
    from review.features.nanowell import controller as nwc

    nwc.set_well_excluded(page, "A01", True)
    nwc.set_well_excluded(page, "A01", False)


def _leave_and_return(_page, show):
    show("Scatter Plot")
    show("Nanowells")


def _review_hidden(page, _show):
    whole_page = page.window._h_pane.widget(0)            # Analyze and back: no page change follows its return
    whole_page.hide()
    whole_page.show()


def _other_pane_and_back(page, _show):
    from review.features.nanowell import controller as nwc

    nwc.nw_on_activate(page)                             # Split View's focus moved: every pane on screen is activated


@pytest.mark.parametrize("drop", [_drop_nanowell, _drop_well, _drop_excluded, _leave_and_return, _review_hidden,
                                  _other_pane_and_back], ids=lambda fn: fn.__name__.strip("_"))
def test_a_nanowell_let_go_before_its_well_lands_is_forgotten_not_postponed(qtbot, page, monkeypatch, drop):
    """Each is undone before the well lands, so the page then stands exactly as it did when the nanowell was asked for."""
    from review.core import inspector_service as svc

    st, show = _link_to_a_well_not_read(qtbot, page, monkeypatch)
    drop(page, show)
    assert st.site_asked is None and st.selected_sites == [["A01", 1, 0]]
    _landed(qtbot, page, st)
    assert not svc.is_open(page) and svc.inspector(page).tabWidget("detail") is page.widgets.get("_nw_detail_pane")


@pytest.mark.parametrize("case", ["qc", "never measured", "failed"])
def test_a_well_that_lands_with_no_detail_drawn_leaves_nothing_to_open_later(qtbot, page, monkeypatch, case):
    from review.core import inspector_service as svc
    from review.features.nanowell import controller as nwc

    if case == "failed":
        real = nwc.load_nanowell_data

        def load(*args, wells=(), **kwargs):
            if "A01" in wells:
                raise OSError("no")
            return real(*args, wells=wells, **kwargs)
        monkeypatch.setattr(nwc, "load_nanowell_data", load)
    st, _show = _link_to_a_well_not_read(qtbot, page, monkeypatch, view="qc" if case == "qc" else "distribution",
                                         site=("A01", 77 if case == "never measured" else 1, 0))
    qtbot.waitUntil(lambda: not st.computing, timeout=20000)
    assert st.site_asked is None and not svc.is_open(page)
    if case == "qc":
        nwc.set_view(page, "distribution")
        assert not svc.is_open(page) and svc.inspector(page).tabWidget("detail") is page.widgets.get("_nw_detail_pane")


def test_a_link_to_a_nanowell_the_read_well_never_measured_waits_for_nothing(qtbot, page):
    from types import SimpleNamespace

    from review.core import inspector_service as svc
    from review.features.nanowell import _plot_links

    st = _loaded(qtbot, page)
    svc.host(page)
    svc.close(page)
    page.window._notebook = SimpleNamespace(setCurrentByName=lambda _name: True)
    assert _plot_links.show_nanowell(page, "A01", 77, 0)
    assert st.selected_sites == [["A01", 77, 0]] and st.site_asked is None and not svc.is_open(page)


@pytest.mark.parametrize("by", ["click", "go to", "link"])
def test_another_nanowell_asked_for_replaces_the_one_waiting(qtbot, page, monkeypatch, by):
    from review.core import inspector_service as svc
    from review.features.nanowell import _goto_controller, _plot_links
    from review.features.nanowell import controller as nwc

    st, _show = _link_to_a_well_not_read(qtbot, page, monkeypatch)
    if by == "click":
        nwc._select(page, ("B01", 0, 0))
    elif by == "go to":
        _goto_controller.go_to_nanowell(page, "B01 0,0")
    else:
        _plot_links.show_nanowell(page, "B01", 0, 0)
    assert st.selected_sites == [["B01", 0, 0]] and st.site_asked is None and svc.is_open(page)
    svc.close(page)
    _landed(qtbot, page, st)
    assert not svc.is_open(page) and st.selected_sites == [["B01", 0, 0]]


def test_go_to_a_well_not_read_is_refused_and_opens_nothing_later(qtbot, page):
    from review.core import inspector_service as svc
    from review.features.nanowell import _goto_controller
    from review.features.nanowell import controller as nwc

    page.state.selection.selected_wells = {"B01"}
    st = _loaded(qtbot, page)
    svc.host(page)
    svc.close(page)
    page.state.selection.selected_wells = {"A01", "B01"}
    nwc.nw_on_selection_changed(page)
    _goto_controller.go_to_nanowell(page, "A01 1,0")
    assert st.selected_sites == [] and st.site_asked is None
    _landed(qtbot, page, st)
    assert not svc.is_open(page) and st.selected_sites == []


def test_the_nanowell_waiting_opened_by_go_to_is_not_opened_again_when_it_lands(qtbot, page):
    """Its well is read, and is being computed again from another baseline."""
    from types import SimpleNamespace

    from review.core import inspector_service as svc
    from review.features.nanowell import _goto_controller, _plot_links
    from review.features.nanowell import controller as nwc

    st = _loaded(qtbot, page)
    svc.host(page)
    svc.close(page)
    page.window._notebook = SimpleNamespace(setCurrentByName=lambda _name: True)
    nwc.set_page_baseline(page, "first_measurable")
    assert _plot_links.show_nanowell(page, "A01", 1, 0)
    assert st.computing and st.site_asked == ("A01", 1, 0) and not svc.is_open(page)
    _goto_controller.go_to_nanowell(page, "A01 1,0")
    assert svc.is_open(page)
    svc.close(page)
    qtbot.waitUntil(lambda: not st.computing, timeout=20000)
    qtbot.wait(20)
    assert not svc.is_open(page) and st.site_asked is None


def _press_point(page, view):
    from PySide6.QtCore import QPoint

    st, canvas = page.state.feature_slice("nanowell"), page.widgets.get("_nw_canvas")
    if view == "extremes":
        ax, site = next(iter(st.extreme_axes.items()))
        x, y = (ax.bbox.x0 + ax.bbox.x1) / 2, (ax.bbox.y0 + ax.bbox.y1) / 2
    else:
        ax, xs, ys, sites = next(entry for entry in st.hits.entries if len(entry[3]))
        (x, y), site = ax.transData.transform((xs[0], ys[0])), sites[0]
    ratio = canvas.devicePixelRatioF()
    return QPoint(round(x / ratio), round(canvas.height() - y / ratio)), [str(site[0]), int(site[1]), int(site[2])]


@pytest.mark.parametrize("view", ["extremes", "distribution"])
def test_a_press_in_split_view_s_unserved_pane_opens_the_nanowell_and_serves_the_pane(qtbot, page, monkeypatch, view):
    """The figure has the keyboard already, so no focus change tells Split View of the press: the click serves its pane."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QWidget

    from review.core import inspector_service as svc
    from review.core import split_view, tab_controller
    from review.features.nanowell import controller as nwc

    st = _loaded(qtbot, page)
    nwc.set_view(page, view)
    split, other = page.runtime.split, QWidget()
    monkeypatch.setattr(tab_controller, "_resolve_leaf", lambda _ctx, top: top)
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: split.focused)

    def focus(_ctx, top):
        split.focused = top
        svc.sync(page)

    monkeypatch.setattr(split_view, "focus_split", focus)
    split.pane_widgets = {"Nanowells": page.window._h_pane.widget(0), "Multivariate": other}
    split.active, split.focused = True, "Multivariate"
    try:
        svc.sync(page)
        svc.close(page)
        canvas = page.widgets.get("_nw_canvas")
        canvas.setFocus()
        qtbot.wait(50)
        point, site = _press_point(page, view)
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, point)
        assert st.selected_sites == [site] and split.focused == "Nanowells"
        assert svc.is_open(page) and svc.inspector(page).currentWidget() is page.widgets.get("_nw_detail_pane")
    finally:
        split.active = False


def test_a_nanowell_picked_on_the_qc_view_opens_on_its_own_detail(qtbot, page):
    """From the window's page or the pop-out: QC's redraw draws no detail, so the pick draws it."""
    from review.core import inspector_service as svc
    from review.features.nanowell import controller as nwc

    _loaded(qtbot, page)
    _click_dot(qtbot, page, ("A01", 1, 0))
    nwc.set_view(page, "qc")
    svc.close(page)
    nwc._select(page, ("B01", 0, 0), in_popout=True)
    assert svc.is_open(page) and svc.inspector(page).currentWidget() is page.widgets.get("_nw_detail_pane")
    named = [t.get_text() for t in page.widgets.get("_nw_detail_fig").texts if " — " in t.get_text()]
    assert len(named) == 1 and named[0].startswith("B01"), named


def test_a_nanowell_of_a_well_not_read_never_opens_another_one_s_detail(qtbot, page):
    """The window's list in Detail names nanowells of wells that may not be read. Picking one of those used to open
    the detail last drawn, which is another nanowell's, under *Selected nanowell*."""
    from review.core import inspector_service as svc
    from review.features.nanowell import controller as nwc

    page.state.selection.selected_wells = {"B01"}
    st = _loaded(qtbot, page)
    _click_dot(qtbot, page, ("B01", 0, 0))
    detail = page.widgets.get("_nw_detail_pane")
    assert svc.inspector(page).currentWidget() is detail
    nwc.clear_selection(page)
    nwc._select(page, ("A01", 1, 0))
    assert st.selected_sites == [["A01", 1, 0]] and "A01" not in st.loaded_wells
    assert svc.inspector(page).currentWidget() is not detail
    page.state.selection.selected_wells = {"A01", "B01"}
    nwc.nw_on_activate(page)
    _landed(qtbot, page, st)
    named = [t.get_text() for t in page.widgets.get("_nw_detail_fig").texts if "nanowell" in t.get_text()]
    assert named and named[0].startswith("A01"), named
    nwc._select(page, ("A01", 1, 0))
    assert svc.inspector(page).currentWidget() is detail


def test_a_window_minimised_while_the_well_is_read_still_opens_the_nanowell(qtbot, page, monkeypatch):
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtGui import QHideEvent

    from review.core import inspector_service as svc

    class Minimised(QHideEvent):
        def spontaneous(self):
            return True

    st, _show = _link_to_a_well_not_read(qtbot, page, monkeypatch)
    column = next(w for w in _ancestors(page.widgets.get("_nw_card")) if type(w).__name__ == "_Page")
    column.hideEvent(Minimised())
    assert st.site_asked == ("A01", 1, 0)
    _landed(qtbot, page, st)
    QCoreApplication.processEvents()
    assert svc.is_open(page) and svc.inspector(page).currentTab() == "detail"


def _ancestors(widget):
    while widget is not None:
        yield widget
        widget = widget.parentWidget()


def test_a_load_waiting_for_the_selection_to_settle_keeps_the_nanowell_asked_for(qtbot, page):
    from review.features.nanowell import controller as nwc

    page.state.selection.selected_wells = {"B01"}
    st = _loaded(qtbot, page)
    page.state.selection.selected_wells = {"A01", "B01"}
    nwc.queue_load(page)
    assert nwc.load_queued(page) and not st.computing
    st.selected_sites, st.site_asked = [["A01", 1, 0]], ("A01", 1, 0)
    nwc.settle_ask(page, drawn=False)
    assert st.site_asked == ("A01", 1, 0)


def test_a_nanowell_picked_in_the_pop_out_over_another_page_opens_nothing_there(qtbot, page, monkeypatch):
    from review.core import inspector_service as svc
    from review.features.nanowell import controller as nwc

    st = _loaded(qtbot, page)
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Bar Plots")
    page.window._h_pane.widget(0).hide()
    svc.sync(page)
    svc.close(page)
    nwc._select(page, ("B01", 0, 0), in_popout=True)
    assert st.selected_sites == [["B01", 0, 0]] and not svc.is_open(page)
    assert svc.inspector(page).tabWidget("detail") is None and svc.remembered_pick(page, "Bar Plots") is None


def test_another_dataset_forgets_the_nanowell_asked_for(qtbot, page, monkeypatch):
    """The dataset was left with the nanowell of the same name selected, which opens nothing."""
    from review.features.nanowell import controller as nwc

    st = _loaded(qtbot, page)
    st.site_asked = ("A01", 1, 0)
    monkeypatch.setattr(nwc, "_load_config", lambda _ctx: setattr(st, "selected_sites", [["A01", 1, 0]]))
    nwc.nw_on_dataset_loaded(page)
    assert st.computing and st.selected_sites == [["A01", 1, 0]] and st.site_asked is None


def test_the_heading_names_one_nanowell(qtbot, page):
    titles = [w.text() for w in page.widgets.get("_nw_detail_pane").findChildren(QLabel)]
    assert "Selected nanowell" in titles and "Selected nanowells" not in titles


def test_the_crop_controls_wrap_rather_than_being_cut(qtbot, page, phone):
    """The row above the crops must not hold the detail pane wider than a phone: a fixed row of five controls asked
    for 491 px and cut every control to a few letters once squeezed. It wraps instead."""
    _loaded(qtbot, page)
    _click_dot(qtbot, page, ("A01", 1, 0))
    detail = page.widgets.get("_nw_detail_pane")
    host = page.widgets.get("_nw_popout_btn").parentWidget()
    assert host.minimumSizeHint().width() <= 360, f"the crop controls ask for {host.minimumSizeHint().width()} px"
    assert detail.minimumSizeHint().width() <= 360, f"the detail pane asks for {detail.minimumSizeHint().width()} px"
    host.resize(360, host.heightForWidth(360) if host.hasHeightForWidth() else host.height())
    host.layout().setGeometry(host.rect())
    for name in ("_nw_strip_cells_box", "_nw_strip_image_channel_cb", "_nw_strip_go_to_btn", "_nw_popout_btn"):
        w = page.widgets.get(name)
        assert w.geometry().right() <= 360 and w.width() >= w.minimumSizeHint().width(), (
            f"{name}: {w.width()} px wide, right edge at {w.geometry().right()}")


def test_the_strip_wraps_its_crops_to_its_shape():
    from review.features.nanowell.crop_grid_compute import strip_columns

    assert strip_columns(12, 3.6, 3.6) == 4             # a phone's square strip: three rows of four
    assert strip_columns(12, 12.0, 1.0) == 12           # a desk's wide strip: one row
    assert strip_columns(1, 1.0, 1.0) == 1 and strip_columns(0, 1.0, 1.0) == 1


def test_a_missing_crop_s_reason_is_said_once_in_the_caption():
    from matplotlib.figure import Figure

    from review.features.nanowell.image_compute import Crop
    from review.features.nanowell.renderer import render_crop_strip

    fig = Figure(figsize=(4, 4))
    crops = {tp: Crop(None, "", f"The grid record has no montage for A02 at {tp} (ok).") for tp in ("t00", "t01")}
    render_crop_strip(fig, crops, ("A02", 0, 0), cols=2)
    panels = [t.get_text() for ax in fig.axes for t in ax.texts if t.get_gid() == "nw-crop-missing"]
    assert panels == ["no crop", "no crop"]
    caption = next(t.get_text() for t in fig.texts if t.get_gid() == "nw-crop-caption")
    assert caption.endswith("; no crop at every timepoint: The grid record has no montage for A02 (ok).")
    assert {ax.get_subplotspec().rowspan.start for ax in fig.axes} == {0}, "two crops in two columns are one row"


def test_on_a_phone_the_panels_keep_clear_of_the_footer(phone):
    """Constrained layout ignores text written on the figure; ``plot_style._figure_text_band`` keeps it out."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    from review.core.plot_style import _apply_layout_engine

    fig = Figure(figsize=(3, 6))
    FigureCanvasAgg(fig)
    fig.subplots_adjust(bottom=0.4)
    ax = fig.add_subplot(111)
    ax.plot([0, 1], [0, 1])
    texts = [fig.text(0.07, 0.035 + i * 0.03, f"footer line {i}") for i in range(8)]
    _apply_layout_engine(fig, {})
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    footer_top = max(t.get_window_extent(renderer).y1 for t in texts)
    axes_bottom = ax.get_tightbbox(renderer).y0
    assert axes_bottom >= footer_top, (axes_bottom, footer_top)


def test_on_a_narrow_figure_no_swarm_count_runs_into_another():
    """Twelve timepoints of 2,025 nanowells on a phone-narrow figure: the screenshot showed "2,025" run into "2,025"
    across each panel's top. Where the numbers do not fit their slots they are left out and the footer says so."""
    import numpy as np
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    from review.features.nanowell import distribution_compute as dc
    from review.features.nanowell.renderer import render_distribution

    rng = np.random.default_rng(0)
    swarms = [dc.Swarm(f"t{k:02d}", "A01", float(k), rng.integers(0, 12, 2025).astype(float),
                       [("A01", j, 0) for j in range(2025)], ["1"] * 2025, 2025) for k in range(12)]
    model = dc.DistributionModel("n", "n", "Cell count", dc.TIME, True,
                                 [dc.Panel("A01", swarms, [(float(k), f"{k}") for k in range(12)])])
    fig = Figure(figsize=(2.6, 6))
    FigureCanvasAgg(fig)
    render_distribution(fig, model)
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    boxes = sorted((t.get_window_extent(renderer) for ax in fig.axes for t in ax.texts if t.get_gid() == "nw-used"),
                   key=lambda b: b.x0)
    assert all(a.x1 <= b.x0 for a, b in zip(boxes, boxes[1:])), "two swarm counts overlap"
    if not boxes:
        # The footer is broken to the figure's width, so the sentence is read across its lines.
        assert "Too narrow to write each swarm's count" in " ".join(
            t.get_text() for t in sorted(fig.texts, key=lambda t: -t.get_position()[1]))


def _footer_extents(width_in: float) -> tuple[int, list[float]]:
    """How many footer lines the distribution figure draws, and how far right each ends as a fraction of the
    figure's width, on a figure *width_in* inches wide."""
    import numpy as np
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    from review.features.nanowell import distribution_compute as dc
    from review.features.nanowell.renderer import render_distribution

    rng = np.random.default_rng(0)
    swarms = [dc.Swarm(f"t{k:02d}", "A01", float(k), rng.integers(0, 12, 2025).astype(float),
                       [("A01", j, 0) for j in range(2025)], ["1"] * 2025, 2025) for k in range(12)]
    model = dc.DistributionModel("n", "n", "Cell count", dc.TIME, True,
                                 [dc.Panel("A01", swarms, [(float(k), f"{k}") for k in range(12)])])
    fig = Figure(figsize=(width_in, 6))
    FigureCanvasAgg(fig)
    render_distribution(fig, model)
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    texts = [t for t in fig.texts if (t.get_gid() or "").startswith("nw-footer")]
    return len(texts), [t.get_window_extent(renderer).x1 / fig.bbox.width for t in texts]


def test_the_footer_is_broken_to_the_figure_s_width_whatever_the_mode(phone):
    """The footer wraps because the figure is narrow, not because the renderer looked at phone layout: phone layout is
    ON here (the ``phone`` fixture) and a figure wide enough for its footer still leaves every line whole. Wrong
    implementation: a renderer that wraps on the mode would break the wide figure's lines too; one that never wraps
    would run the narrow figure's off its edge."""
    wide_lines, wide_ends = _footer_extents(12.0)
    narrow_lines, narrow_ends = _footer_extents(2.6)
    assert max(wide_ends) <= 1.0 and narrow_lines > wide_lines, (wide_lines, narrow_lines)
    assert max(narrow_ends) <= 1.0, narrow_ends
    phone_layout.set_on(False)
    assert _footer_extents(2.6) == (narrow_lines, narrow_ends), "the mode changed what the renderer drew"
