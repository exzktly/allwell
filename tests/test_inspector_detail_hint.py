"""An empty Detail tab says how to fill it, on the pages a click fills it on.

A page declares its words (``inspector_service.set_detail_hint``); the service shows them while nothing is picked there.
The hint is not a pick: it gives way to one, it neither opens nor keeps open an inspector, and it does not keep a user
on the Detail tab.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QSplitter, QVBoxLayout, QWidget  # noqa: E402

# The two that register the inspector's root finders, imported before any test swaps the list for its own: a first import
# during a swap would register into the stand-in, and leave the real pages of this worker with no Appearance tab.
from review.core import appearance_tab, inspector_panels  # noqa: E402,F401
from review.core import band_fixed_actions  # noqa: E402
from review.core import inspector_service as svc  # noqa: E402
from tests._minimal_shell import build_page, minimal_shell  # noqa: E402
from tests._track_build import in_this_build  # noqa: E402
from tests.fixtures.mini_dataset import TIMEPOINTS  # noqa: E402

TRACKING_TEXT = "No track selected. Click a line, branch, point, cell or table row to see its images."
SCATTER_TEXT = "Click a point to see its cell."
NANOWELL_TEXT = "No nanowell selected. Click one on Distribution, Array or Extremes to see its cells."
HINT = "Click a thing to see it."


class _Desk:
    """A minimal shell at the desk: ``Hinted`` declares a hint (while ``offers``), ``Plain`` none, ``Bare`` a hint and no
    Data or Appearance page."""

    def __init__(self, qtbot, monkeypatch) -> None:
        self.ctx, window = minimal_shell(qtbot)
        split = QSplitter(Qt.Horizontal)
        page = QWidget()
        lay = QVBoxLayout(page)
        self.data, self.thing, self.other = (QLabel(n, page) for n in ("data", "thing", "other"))
        for w in (self.data, self.thing, self.other):
            lay.addWidget(w)
        split.addWidget(QWidget())
        split.addWidget(page)
        window.setCentralWidget(split)
        window._h_pane = split
        window.resize(1280, 800)
        window.show()
        self.leaf = "Hinted"
        self.offers = True
        monkeypatch.setattr(svc, "current_leaf", lambda _ctx: self.leaf)
        monkeypatch.setattr(svc, "_detail_hints", {})
        monkeypatch.setattr(svc, "_root_finders", [
            lambda _ctx, leaf: {} if leaf == "Bare" else {"data": self.data}])
        svc.set_detail_hint("Hinted", HINT, when=lambda _ctx: self.offers)
        svc.set_detail_hint("Bare", HINT)
        self.insp = svc.inspector(self.ctx)
        svc.sync(self.ctx)

    def visit(self, leaf: str) -> None:
        self.leaf = leaf
        svc.sync(self.ctx)

    def hint(self) -> str | None:
        """The words on the Detail tab, when they are the hint."""
        w = self.insp.tabWidget("detail")
        return w.text() if w is not None and w.property("detailHint") else None


@pytest.fixture
def desk(qtbot, monkeypatch):
    return _Desk(qtbot, monkeypatch)


def test_an_empty_detail_tab_is_enabled_and_says_how_to_fill_it(desk):
    label = desk.insp.tabWidget("detail")
    assert desk.hint() == HINT and desk.insp.isTabEnabled("detail")
    assert isinstance(label, QLabel) and label.wordWrap() and label.property("textRole") == "help"
    assert desk.insp.currentTab() == "data"                       # it was not brought forward
    assert svc.picked_detail(desk.ctx) is None
    desk.visit("Plain")
    assert desk.insp.tabWidget("detail") is None and not desk.insp.isTabEnabled("detail")


def test_a_pick_replaces_the_hint_and_clearing_it_puts_the_hint_back_and_leaves_the_tab(desk):
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    assert desk.insp.tabWidget("detail") is desk.thing and svc.picked_detail(desk.ctx) is desk.thing
    assert desk.insp.currentTab() == "detail"
    svc.clear_detail(desk.ctx)
    assert desk.hint() == HINT and desk.insp.currentTab() == "data"
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    svc.forget_detail(desk.ctx, desk.thing)
    assert desk.hint() == HINT and desk.insp.currentTab() == "data"


def test_clearing_when_nothing_is_picked_leaves_the_user_reading_the_hint(desk):
    desk.insp.showTab("detail")
    svc.clear_detail(desk.ctx)
    assert desk.insp.currentTab() == "detail" and desk.hint() == HINT


def test_changing_page_on_detail_goes_to_data_unless_the_new_page_has_a_pick(desk):
    desk.visit("Plain")
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    desk.visit("Hinted")
    assert desk.hint() == HINT and desk.insp.currentTab() == "data"
    desk.insp.showTab("detail")                                   # reading the hint
    desk.visit("Plain")
    desk.visit("Hinted")
    assert desk.insp.currentTab() == "data"
    svc.show_detail(desk.ctx, desk.other, "Other")
    desk.visit("Plain")                                           # which has its own pick: stays on Detail
    assert desk.insp.currentTab() == "detail" and desk.insp.tabWidget("detail") is desk.thing
    desk.visit("Hinted")
    assert desk.insp.currentTab() == "detail" and desk.insp.tabWidget("detail") is desk.other


def test_leaving_a_pick_for_a_page_with_a_hint_goes_to_data(desk):
    desk.visit("Plain")
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    assert desk.insp.currentTab() == "detail"
    desk.visit("Hinted")
    assert desk.insp.currentTab() == "data" and desk.hint() == HINT


def test_the_hint_never_opens_or_keeps_open_an_inspector(desk):
    desk.visit("Bare")
    assert not svc.is_open(desk.ctx)
    desk.visit("Hinted")
    assert svc.is_open(desk.ctx) and desk.insp.currentTab() == "data"
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    desk.leaf = "Bare"
    svc.sync(desk.ctx)
    assert not svc.is_open(desk.ctx)


def test_the_hint_is_on_the_tab_again_after_close_and_open_without_opening_by_itself(desk):
    svc.close(desk.ctx)
    desk.visit("Plain")
    desk.visit("Hinted")
    assert not svc.is_open(desk.ctx)
    assert band_fixed_actions._available(desk.ctx, "detail")      # the Detail button offers it
    assert svc.toggle_tab(desk.ctx, "detail")
    assert desk.insp.currentTab() == "detail" and desk.hint() == HINT


def test_a_page_s_live_pick_comes_back_over_the_hint(desk):
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    desk.visit("Plain")
    desk.visit("Hinted")
    assert desk.insp.tabWidget("detail") is desk.thing


def test_a_pick_that_is_current_again_replaces_the_hint_without_changing_tab(desk):
    live = {"on": False}
    desk.thing.pick_is_current = lambda: live["on"]
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    desk.visit("Plain")
    desk.visit("Hinted")
    assert desk.hint() == HINT
    live["on"] = True
    desk.ctx.bus.focused_cell_changed.emit(None)
    assert desk.insp.tabWidget("detail") is desk.thing and desk.insp.currentTab() == "data"


def test_opening_detail_lends_a_pick_that_became_current_with_no_word_from_the_focus(desk):
    live = {"on": False}
    desk.thing.pick_is_current = lambda: live["on"]
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    desk.visit("Plain")
    desk.visit("Hinted")
    live["on"] = True
    assert svc.open_tab(desk.ctx, "detail")
    assert desk.insp.tabWidget("detail") is desk.thing


def test_switching_mode_with_no_data_page_left_still_leaves_detail(desk, monkeypatch):
    monkeypatch.setattr(svc, "_root_finders", [lambda _ctx, _leaf: {"appearance": desk.data}])
    desk.visit("Plain")
    desk.visit("Hinted")
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    svc.page_mode_changed(desk.ctx)
    assert desk.hint() == HINT and desk.insp.currentTab() == "appearance"


def test_another_dataset_leaves_the_hint_and_no_pick(desk):
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    desk.ctx.bus.dataset_loaded.emit(None)
    assert desk.hint() == HINT and svc.picked_detail(desk.ctx) is None and desk.insp.currentTab() == "data"


def test_a_hint_that_stops_applying_goes_and_comes_back(desk):
    desk.insp.showTab("detail")
    desk.offers = False
    svc.sync_hint(desk.ctx)
    assert desk.insp.tabWidget("detail") is None and desk.insp.currentTab() == "data"
    assert not band_fixed_actions._available(desk.ctx, "detail")
    desk.offers = True
    svc.sync_hint(desk.ctx)
    assert desk.hint() == HINT and desk.insp.currentTab() == "data"


def test_a_page_that_declares_its_hint_after_the_page_change_still_shows_it(desk):
    """A section is built on its first visit, after ``sync`` has filled the inspector: ``retry``, which the build asks
    for, puts the hint on."""
    desk.visit("Late")
    assert desk.insp.tabWidget("detail") is None
    svc.set_detail_hint("Late", HINT)
    svc.retry(desk.ctx)
    assert desk.hint() == HINT


def test_switching_mode_on_detail_goes_to_data(desk):
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    svc.page_mode_changed(desk.ctx)
    assert desk.hint() == HINT and desk.insp.currentTab() == "data"


def test_the_inspector_cell_viewer_offers_no_back_to_the_hint(desk, monkeypatch):
    from review.features.cell_inspector import controller as ci

    told = []

    class Card(QLabel):
        cell = None

        class st:
            request = 0

        def set_replaced(self, widget):
            told.append(widget)

        def show_cell(self, _cell):
            pass

    card = Card(desk.ctx.window)
    monkeypatch.setattr(ci, "can_inspect", lambda _ctx: True)
    monkeypatch.setattr(ci, "_card", lambda _ctx: card)
    monkeypatch.setattr("review.core.cell_focus.set_focused_cell", lambda _ctx, _cell: None)
    assert desk.hint() == HINT
    from review.core.focus_state import FocusedCell

    ci.open_inspector(desk.ctx, FocusedCell(well="A01", fov="001", tp="0", nucleus_id=1))
    assert told == [None] and desk.insp.tabWidget("detail") is card


def test_the_phone_s_sheet_shows_the_hint_wrapped_inside_it(qtbot, monkeypatch):
    from core import phone_layout

    desk = _Desk(qtbot, monkeypatch)

    class Sheet:
        def open_inspector(self):
            return True

        def close_inspector(self):
            pass

        def inspector_is_open(self):
            return True

    svc.set_phone_host(desk.ctx, Sheet())
    phone_layout.set_on(True)
    try:
        holder = QWidget()
        qtbot.addWidget(holder)
        holder.resize(300, 600)
        lay = QVBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(desk.insp)
        holder.show()
        svc.set_detail_hint("Hinted", TRACKING_TEXT)
        svc.fill(desk.ctx)
        assert desk.insp.showTab("detail")
        QApplication.processEvents()
        label = desk.insp.tabWidget("detail")
        assert label.text() == TRACKING_TEXT
        right = label.mapTo(holder, label.rect().topRight()).x()
        assert right < holder.width() and label.height() > label.fontMetrics().height() * 1.5   # more than one line
        lay.removeWidget(desk.insp)
        desk.insp.setParent(None)
    finally:
        phone_layout.set_on(False)


# ── the three pages ─────────────────────────────────────────────────────────

def _built(pages):
    """*pages*, without the Tracking page in a build that left the feature out."""
    return [p for p in pages if in_this_build() or "Tracking" not in (p if isinstance(p, str) else p[0])]


@pytest.mark.parametrize("page, text", _built(
    [("Tracking", TRACKING_TEXT), ("Scatter Plot", SCATTER_TEXT), ("Nanowells", NANOWELL_TEXT)]))
def test_each_page_declares_its_hint_under_its_own_name(qtbot, monkeypatch, page, text):
    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx = build_page(qtbot, page)[0]
    assert page in ctx.features.sub_leaves("Plotting") or ctx.features.get(page) is not None
    assert list(svc._detail_hints) == [page]
    assert svc._detail_hints[page][0] == text


def _scatter(qtbot, monkeypatch, dataset):
    """The Scatter Plot's real page with well ``A01`` drawn, served by a desk inspector."""
    from review.features.scatter.controller import redraw_scatter_orchestrate

    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx = build_page(qtbot, "Scatter Plot", dataset)[0]
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Scatter Plot")
    ctx.state.selection.selected_wells = {"A01"}
    ctx.runtime.scatter.tp_selections = {f"{h:.1f}": True for _label, h in TIMEPOINTS}   # a window's load fills these
    redraw_scatter_orchestrate(ctx)
    svc.sync(ctx)
    return ctx, redraw_scatter_orchestrate


def _detail(ctx):
    w = svc.inspector(ctx).tabWidget("detail")
    return w.text() if w is not None and w.property("detailHint") else w


def test_scatter_offers_the_hint_only_where_a_point_is_a_cell(qtbot, monkeypatch, mini_dataset):
    ctx, redraw = _scatter(qtbot, monkeypatch, mini_dataset)
    assert _detail(ctx) == SCATTER_TEXT
    ctx.state.scatter.mode = "aggregate"
    assert svc.hint_for(ctx, "Scatter Plot") is None
    ctx.state.scatter.mode = "cells"
    monkeypatch.setattr("review.core.observation_band.effective_observations", lambda _ctx, _leaf: "nanowells")
    redraw(ctx)
    assert _detail(ctx) is None


@pytest.mark.parametrize("nothing", ["wells", "timepoints off", "no timepoints"])
def test_scatter_offers_no_hint_with_no_point_drawn(qtbot, monkeypatch, mini_dataset, nothing):
    ctx, redraw = _scatter(qtbot, monkeypatch, mini_dataset)
    tps = dict(ctx.runtime.scatter.tp_selections)
    assert _detail(ctx) == SCATTER_TEXT and tps
    if nothing == "wells":
        ctx.state.selection.selected_wells = set()
    else:
        ctx.runtime.scatter.tp_selections = {} if nothing == "no timepoints" else {t: False for t in tps}
    redraw(ctx)
    assert _detail(ctx) is None
    ctx.state.selection.selected_wells = {"A01"}
    ctx.runtime.scatter.tp_selections = tps
    redraw(ctx)
    assert _detail(ctx) == SCATTER_TEXT


@pytest.mark.parametrize("unmarked", ["focus cleared", "nanowells", "timepoints off", "its well deselected"])
def test_a_scatter_pick_the_plot_marks_no_more_leaves_detail_and_comes_back(qtbot, monkeypatch, mini_dataset, unmarked):
    from review.core import cell_focus
    from review.features.scatter.cell_viewer_view import open_scatter_cell_viewer

    ctx, redraw = _scatter(qtbot, monkeypatch, mini_dataset)
    ctx.state.selection.selected_wells = {"A01", "B01"}
    redraw(ctx)
    open_scatter_cell_viewer(ctx, "A01", "", "1", 0)
    viewer = ctx.runtime.scatter.cell_viewer
    assert _detail(ctx) is viewer and svc.inspector(ctx).currentTab() == "detail"
    focus, tps = cell_focus.focused_cell(ctx), dict(ctx.runtime.scatter.tp_selections)
    assert focus is not None
    with monkeypatch.context() as m:
        if unmarked == "focus cleared":
            cell_focus.set_focused_cell(ctx, None)
            assert _detail(ctx) == SCATTER_TEXT and svc.inspector(ctx).currentTab() == "detail"
        elif unmarked == "its well deselected":
            ctx.state.selection.selected_wells = {"B01"}
            redraw(ctx)
            assert _detail(ctx) == SCATTER_TEXT
            ctx.state.selection.selected_wells = {"A01", "B01"}
        else:
            if unmarked == "nanowells":
                m.setattr("review.core.observation_band.effective_observations", lambda _ctx, _leaf: "nanowells")
            else:
                ctx.runtime.scatter.tp_selections = {t: False for t in tps}
            redraw(ctx)
            assert _detail(ctx) is None
    ctx.runtime.scatter.tp_selections = tps
    cell_focus.set_focused_cell(ctx, focus)
    redraw(ctx)
    assert _detail(ctx) is viewer


def test_a_closed_inspector_is_not_lent_a_pick_that_becomes_current(desk):
    """An owner's redraw (``reveal=False``) can fill a closed inspector; what is current again later waits for it to open."""
    live = {"on": True}
    desk.thing.pick_is_current = lambda: live["on"]
    svc.close(desk.ctx)
    desk.offers = False
    svc.show_detail(desk.ctx, desk.thing, "Thing", reveal=False)
    live["on"] = False
    svc.sync_hint(desk.ctx)
    assert desk.insp.tabWidget("detail") is None
    live["on"] = True
    svc.sync_hint(desk.ctx)
    assert desk.insp.tabWidget("detail") is None and not svc.is_open(desk.ctx)
    assert svc.open_tab(desk.ctx, "detail") and desk.insp.tabWidget("detail") is desk.thing


def test_a_pick_with_no_mark_of_its_own_stays_when_the_focus_moves(desk):
    """A nanowell's detail: a cell focus is nothing to it."""
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    desk.ctx.bus.focused_cell_changed.emit(None)
    assert desk.insp.tabWidget("detail") is desk.thing


def test_a_page_with_no_hint_keeps_a_card_its_focus_left(desk):
    desk.visit("Plain")
    desk.thing.pick_is_current = lambda: False
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    desk.ctx.bus.focused_cell_changed.emit(None)
    assert desk.insp.tabWidget("detail") is desk.thing and desk.insp.currentTab() == "detail"


@pytest.mark.parametrize("page", _built(["Tracking", "Scatter Plot", "Nanowells"]))
def test_no_page_offers_the_hint_without_a_dataset(qtbot, monkeypatch, page):
    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx = build_page(qtbot, page)[0]
    assert svc.hint_for(ctx, page) is None


@pytest.mark.parametrize("view", ["distribution", "qc"])
def test_nanowells_offers_no_hint_on_a_dataset_it_draws_nothing_of(qtbot, monkeypatch, mini_dataset, view):
    from review.features.nanowell import controller as nwc

    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx = build_page(qtbot, "Nanowells", mini_dataset)[0]
    st = ctx.state.feature_slice("nanowell")
    st.view = view
    ctx.state.selection.selected_wells = {"A01"}
    nwc.ensure_loaded(ctx)
    qtbot.waitUntil(lambda: st.loaded_for is not None and not st.computing, timeout=20000)
    assert svc.hint_for(ctx, "Nanowells") is None


@pytest.mark.parametrize("view", ["distribution", "qc"])
def test_nanowells_keeps_the_hint_while_it_reads_its_tables(qtbot, monkeypatch, tmp_path, view):
    from review.features.nanowell import controller as nwc
    from tests.test_nanowell_page import _page, _write_nanowell_dataset

    ctx = _page(qtbot, _write_nanowell_dataset(tmp_path))
    st = ctx.state.feature_slice("nanowell")
    st.view, st.data, st.loaded_for, st.computing = view, None, None, True
    assert nwc.offers_pick(ctx)


@pytest.mark.parametrize("unusable", [dict(load_error="scheme 9"), dict(data="no usable well")])
def test_nanowells_qc_view_offers_no_hint_over_tables_no_nanowell_can_be_read_from(qtbot, monkeypatch, tmp_path, unusable):
    """The QC view draws from the plate's records, so it has no reason to give for unusable tables."""
    from review.features.nanowell import controller as nwc
    from tests.test_nanowell_page import _loaded, _page, _write_nanowell_dataset

    ctx = _page(qtbot, _write_nanowell_dataset(tmp_path))
    ctx.state.selection.selected_wells = {"A01"}
    st = _loaded(qtbot, ctx)
    st.view = "qc"
    assert nwc.offers_pick(ctx)
    if "data" in unusable:
        monkeypatch.setattr(st.data, "available", [])
    else:
        st.load_error = unusable["load_error"]
    assert nwc.nanowell_empty_reason(ctx) is None and not nwc.offers_pick(ctx)


@pytest.mark.parametrize("view", ["distribution", "qc"])
def test_nanowells_offers_no_hint_with_no_well_selected(qtbot, monkeypatch, tmp_path, view):
    from review.features.nanowell import controller as nwc
    from tests.test_nanowell_page import _loaded, _page, _write_nanowell_dataset

    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx = _page(qtbot, _write_nanowell_dataset(tmp_path))
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Nanowells")
    ctx.state.selection.selected_wells = {"A01"}
    st = _loaded(qtbot, ctx)
    st.view = view
    svc.sync(ctx)
    nwc.redraw(ctx)
    assert _detail(ctx) == NANOWELL_TEXT
    ctx.state.selection.selected_wells = set()
    nwc.nw_on_selection_changed(ctx)
    assert _detail(ctx) is None


@pytest.mark.parametrize("view", ["distribution", "array", "extremes"])
def test_a_click_on_each_view_the_nanowell_hint_names_fills_detail(qtbot, monkeypatch, tmp_path, view):
    """The hint's sentence is true: a click on a nanowell on each view it names fills Detail."""
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest

    from tests.test_nanowell_page import _click_dot, _loaded, _page, _write_nanowell_dataset
    from tests.test_nanowell_page_views_ui import _choose_view, _click_site, _with_grids

    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx = _page(qtbot, _with_grids(_write_nanowell_dataset(tmp_path)))     # grid records with a pitch, for the map
    ctx.state.selection.selected_wells = {"A01", "B01"}
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Nanowells")
    st = _loaded(qtbot, ctx)
    _choose_view(ctx, view, "map" if view == "array" else None)
    svc.sync(ctx)
    assert _detail(ctx) == NANOWELL_TEXT and svc.picked_detail(ctx) is None
    qtbot.waitUntil(lambda: not st.computing and (st.hits is not None or bool(st.extreme_axes)), timeout=20000)
    if view == "distribution":
        _click_dot(qtbot, ctx, ("A01", 1, 0))
    elif view == "array":
        _click_site(qtbot, ctx, ("A01", 1, 0))
    else:
        canvas = ctx.widgets.get("_nw_canvas")
        ax = next(iter(st.extreme_axes))
        px, py = ax.transAxes.transform((0.5, 0.5))
        ratio = canvas.devicePixelRatioF()
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier,
                         QPoint(int(px / ratio), int(canvas.height() - py / ratio)))
    qtbot.waitUntil(lambda: svc.picked_detail(ctx) is not None, timeout=20000)


def _tracking(qtbot, tmp_path, monkeypatch, view):
    """``(ctx, state)``: the Tracking page on its fixture's data, on *view*, served by a desk inspector."""
    pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")
    pytest.importorskip("tifffile")
    from tests.test_tracking_viewer import _open

    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx, st, _ds = _open(qtbot, tmp_path)
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Tracking")
    svc.sync(ctx)
    from review.features.tracking.state import VIEWS

    ctx.widgets.get("_tr_view_bar").setCurrentIndex(VIEWS.index(view))
    assert st.view == view
    return ctx, st


def _no_tracking_case(*names):
    """The one case of a parametrised Tracking test in a build without the feature: skipped, and saying why."""
    return pytest.param(*[None] * len(names), marks=pytest.mark.skip(reason="the Tracking feature is not in this build"))


@pytest.mark.parametrize("view, setting", [
    ("traces", {"show_tracks": False}), ("traces", {"min_steps": 1000}), ("motility", {"min_steps": 1000}),
    ("divisions", {}), ("table", {"table_search": "zzz"})] if in_this_build() else [_no_tracking_case("view", "setting")])
def test_tracking_offers_no_hint_over_a_view_with_nothing_to_click(qtbot, tmp_path, monkeypatch, view, setting):
    """Divisions as it opens: the fixture's well has two divisions, but its one cycle is shorter than the page counts."""
    from review.features.tracking import controller

    ctx, st = _tracking(qtbot, tmp_path, monkeypatch, view)
    if view == "divisions":
        assert (st.drawn.data.divisions, st.drawn.data.n_complete, st.drawn.data.n_short) == (2, 1, 1)
    else:
        assert _detail(ctx) == TRACKING_TEXT
    for name, value in setting.items():
        setattr(st, name, value)
    controller.tr_redraw(ctx)
    assert controller.tracking_empty_reason(ctx) is None            # the page draws; there is only nothing to pick
    assert _detail(ctx) is None
    if view == "table":                                             # a view restored before its page is built has no table yet
        with monkeypatch.context() as m:
            m.setattr(ctx.widgets, "get_or_none", lambda _key: None)
            assert not controller.offers_pick(ctx)
    st.data = None                                                  # its tracks are read again: the hint stays meanwhile
    controller.tr_redraw(ctx)
    assert controller.tracking_empty_reason(ctx).busy and _detail(ctx) == TRACKING_TEXT


@pytest.mark.parametrize("view", ["traces", "cells", "lineage", "divisions", "motility", "table"]
                         if in_this_build() else [_no_tracking_case("view")])
def test_a_click_on_each_tracking_view_that_offers_the_hint_fills_detail(qtbot, tmp_path, monkeypatch, view):
    from review.features.tracking import controller

    ctx, st = _tracking(qtbot, tmp_path, monkeypatch, view)
    if view == "divisions":
        st.min_cycle_steps = 0                                      # the fixture's short cycle counts: one point to click
        controller.tr_redraw(ctx)
    assert _detail(ctx) == TRACKING_TEXT and svc.picked_detail(ctx) is None
    if view == "table":
        ctx.widgets.get("_tr_table").selectRow(0)
    elif view == "cells":
        from PySide6.QtCore import QPointF

        editor = ctx.widgets.get("_tr_editor")
        qtbot.waitUntil(lambda: editor.shown_timepoint() is not None and editor.mask() is not None, timeout=10000)
        canvas = editor.canvas()                                    # nucleus 1 of the first frame is centred on (8, 8)
        qtbot.mouseClick(canvas.viewport(), Qt.LeftButton, pos=canvas.mapFromScene(QPointF(8.5, 8.5)))
    else:
        from matplotlib.backend_bases import MouseEvent

        canvas, hit = ctx.widgets.get("_tr_canvas"), st.hits[0]
        x, y = hit.ax.transData.transform(hit.xy_data)[0]
        canvas.callbacks.process("button_press_event", MouseEvent("button_press_event", canvas, x, y, button=1))
    assert st.focus is not None and svc.picked_detail(ctx) is ctx.widgets.get("_tr_viewer")


def test_tracking_s_hint_follows_what_there_is_to_click(qtbot, tmp_path, monkeypatch):
    pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")
    pytest.importorskip("tifffile")
    from tests.test_tracking_viewer import _focus, _open

    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx, _st, _ds = _open(qtbot, tmp_path)
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Tracking")
    insp = svc.inspector(ctx)
    svc.sync(ctx)
    assert insp.tabWidget("detail").text() == TRACKING_TEXT and svc.picked_detail(ctx) is None
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert insp.tabWidget("detail") is viewer
    viewer._pop_btn.click()                                        # popped out: "No track selected" would be untrue
    assert insp.tabWidget("detail") is None and svc.hint_for(ctx, "Tracking") is None
    viewer._popout.close()
    assert insp.tabWidget("detail") is viewer
    from review.features.tracking import controller

    controller.clear_focus(ctx)
    assert insp.tabWidget("detail").text() == TRACKING_TEXT
    ctx.state.selection.selected_wells = set()
    controller.tr_on_selection_changed(ctx)
    assert insp.tabWidget("detail") is None                        # no wells: nothing to click


def test_tracking_s_hint_is_back_after_clearing_a_popped_out_track(qtbot, tmp_path, monkeypatch):
    pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")
    pytest.importorskip("tifffile")
    from tests.test_tracking_viewer import _focus, _open

    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx, _st, _ds = _open(qtbot, tmp_path)
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Tracking")
    svc.sync(ctx)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer._pop_btn.click()
    from review.features.tracking import controller

    controller.clear_focus(ctx)
    qtbot.waitUntil(lambda: not viewer.popped_out(), timeout=5000)
    assert svc.inspector(ctx).tabWidget("detail").text() == TRACKING_TEXT


def test_a_greyed_detail_button_says_nothing_here_opens_in_detail(qtbot, mini_dataset):
    ctx, window, _frame, _bands = build_page(qtbot, "Bar Plots", mini_dataset)
    window.show()
    qtbot.waitExposed(window)
    group = band_fixed_actions.group_of(band_fixed_actions.page_actions(ctx))
    band_fixed_actions.refresh(ctx)
    assert not group.segment("detail").isEnabled()
    assert group.segment("detail").toolTip() == "Nothing on this page opens in Detail."


def test_tracking_s_hint_is_back_when_a_popped_out_viewer_is_emptied_by_an_unread_well(qtbot, tmp_path, monkeypatch):
    pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")
    pytest.importorskip("tifffile")
    from review.features.tracking import controller
    from tests.test_tracking_viewer import _focus, _open

    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx, _st, _ds = _open(qtbot, tmp_path, wells=("A01", "B01"), shown=("A01",))
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Tracking")
    svc.sync(ctx)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer._pop_btn.click()
    controller.set_focus(ctx, "B01", 6)                            # not read: the viewer empties and its window closes
    assert not viewer.popped_out()
    assert svc.inspector(ctx).tabWidget("detail").text() == TRACKING_TEXT


def test_nanowells_hint_comes_once_the_tables_are_read(qtbot, tmp_path, monkeypatch):
    from review.features.nanowell import controller as nwc
    from tests._page_datasets import build

    monkeypatch.setattr(svc, "_detail_hints", {})
    data, wells = build("nanowell", tmp_path)
    ctx, window, _frame, _bands = build_page(qtbot, "Nanowells", data)
    window.show()
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Nanowells")
    ctx.state.selection.selected_wells = set(wells)
    svc.sync(ctx)
    nwc.ensure_loaded(ctx)
    qtbot.waitUntil(lambda: nwc.nanowell_empty_reason(ctx) is None, timeout=20000)
    qtbot.waitUntil(lambda: svc.inspector(ctx).tabWidget("detail") is not None, timeout=5000)
    assert svc.inspector(ctx).tabWidget("detail").text() == NANOWELL_TEXT


def test_switching_scatter_s_mode_keeps_a_user_on_data_both_ways(qtbot, monkeypatch, mini_dataset):
    ctx, _redraw = _scatter(qtbot, monkeypatch, mini_dataset)
    assert svc.open_tab(ctx, "data")
    insp = svc.inspector(ctx)
    assert insp.isTabEnabled("appearance")          # without it there is nowhere for the user to be moved to
    for mode in ("aggregate", "cells", "aggregate"):
        ctx.runtime.scatter.set_mode(mode)
        QApplication.processEvents()
        assert ctx.state.scatter.mode == mode and insp.isTabEnabled("data")
        assert insp.currentTab() == "data", mode
