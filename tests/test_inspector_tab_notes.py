"""The line each inspector tab says about itself: Data is about the whole figure, Detail about what was clicked.

The words are written out here rather than read from the service, so that a change to either is seen.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QSplitter, QVBoxLayout, QWidget  # noqa: E402

from review.core import inspector_service as svc  # noqa: E402
from tests._minimal_shell import build_page, minimal_shell  # noqa: E402
from tests.test_cell_inspector_app import _open, world  # noqa: E402,F401
from widgets.inspector import Inspector  # noqa: E402

DATA = "What this page shows, and what changes its numbers."
SHORT = "Only what you clicked."
DETAIL = "Only what you clicked. Changing the picture here does not change the figure."


def _shown(insp, tab: str) -> str:
    """The line on tab *tab* as it reads: ``""`` when there is none on show."""
    note = insp._notes[tab]
    return "" if note.isHidden() else note.text()


# ── the widget ────────────────────────────────────────────────────────────────

def _inspector(qtbot, width: int = 300) -> Inspector:
    insp = Inspector()
    qtbot.addWidget(insp)
    insp.setTabs([("a", "A"), ("b", "B")])
    insp.resize(width, 500)
    insp.show()
    return insp


@pytest.mark.parametrize("fill", [False, True])
def test_a_note_stands_above_the_tab_s_page_whichever_was_given_first(qtbot, fill):
    insp = _inspector(qtbot)
    first, second = QLabel("first"), QLabel("second")
    insp.setTabWidget("a", first, fill=fill)
    insp.setTabNote("a", "About A.")
    QApplication.processEvents()
    note = insp._notes["a"]
    top = lambda w: w.mapTo(insp, w.rect().topLeft()).y()  # noqa: E731
    assert _shown(insp, "a") == "About A." and note.wordWrap() and note.property("textRole") == "help"
    assert note.textFormat() == Qt.PlainText
    assert top(note) + note.height() <= top(first)
    insp.setTabWidget("a", second, fill=fill)                  # lent after the note was written
    QApplication.processEvents()
    assert top(note) + note.height() <= top(second)


def test_a_note_shows_only_with_a_page_of_the_tab_and_not_on_a_pushed_one(qtbot):
    insp = _inspector(qtbot)
    insp.setTabNote("a", "About A.")
    assert _shown(insp, "a") == ""                             # nothing on the tab to be about
    page = QLabel("page")
    insp.setTabWidget("a", page)
    assert insp._notes["a"].isVisible()
    insp.pushPage("sub", "Sub", QLabel("sub"), tab="a")
    assert not insp._notes["a"].isVisible()
    insp.popPage()
    assert insp._notes["a"].isVisible()
    insp.setTabNote("a", "")
    assert insp._notes["a"].isHidden()
    insp.setTabNote("a", "About A.")
    insp.giveBackAll()
    assert insp._notes["a"].isHidden()


def test_a_note_the_owner_deleted_the_page_of_goes_with_it(qtbot):
    import shiboken6

    insp = _inspector(qtbot)
    page = QLabel("page")
    insp.setTabWidget("a", page)
    insp.setTabNote("a", "About A.")
    shiboken6.delete(page)
    assert insp._notes["a"].isHidden()


def test_the_height_of_the_content_counts_the_note_as_it_wraps(qtbot):
    insp = _inspector(qtbot, 280)
    insp.setTabWidget("a", QLabel("page"))
    bare = insp.contentHeight(280)
    insp.setTabNote("a", "word " * 40)
    QApplication.processEvents()
    note = insp._notes["a"]
    assert note.height() > 2 * note.fontMetrics().height()     # it wrapped
    assert insp.contentHeight(280) >= bare + note.height()
    assert insp.contentHeight(280) > insp.contentHeight(640) + note.fontMetrics().height()     # wider, it wraps less


def test_new_tabs_start_with_no_note(qtbot):
    insp = _inspector(qtbot)
    insp.setTabNote("a", "About A.")
    insp.setTabs([("a", "A")])
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)    # the old tabs' labels are gone
    insp.setTabWidget("a", QLabel("page"))
    assert _shown(insp, "a") == ""


# ── the service's words ───────────────────────────────────────────────────────

class _Desk:
    """A minimal shell at the desk whose every page has a Data page, served as the page named ``leaf``."""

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
        self.leaf = "Scatter Plot"
        monkeypatch.setattr(svc, "current_leaf", lambda _ctx: self.leaf)
        monkeypatch.setattr(svc, "_detail_hints", {})
        monkeypatch.setattr(svc, "_root_finders", [lambda _ctx, _leaf: {"data": self.data}])
        svc.set_detail_hint("Scatter Plot", "Click a point.")
        self.insp = svc.inspector(self.ctx)
        svc.sync(self.ctx)

    def visit(self, leaf: str) -> None:
        self.leaf = leaf
        svc.sync(self.ctx)


@pytest.fixture
def desk(qtbot, monkeypatch):
    return _Desk(qtbot, monkeypatch)


def test_data_says_what_it_is_about_and_appearance_says_nothing(desk):
    assert _shown(desk.insp, "data") == DATA
    desk.insp.setTabWidget("appearance", desk.other)
    assert _shown(desk.insp, "appearance") == ""


def test_the_detail_line_comes_with_a_real_pick_and_goes_with_it(desk):
    assert desk.insp.tabWidget("detail").text() == "Click a point."
    assert _shown(desk.insp, "detail") == ""                   # the hint is not something clicked
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    assert _shown(desk.insp, "detail") == SHORT                # a widget that declares nothing
    svc.clear_detail(desk.ctx)
    assert _shown(desk.insp, "detail") == ""
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    desk.visit("Bar Plots")
    assert _shown(desk.insp, "detail") == "" and _shown(desk.insp, "data") == DATA
    desk.visit("Scatter Plot")
    assert desk.insp.tabWidget("detail") is desk.thing and _shown(desk.insp, "detail") == SHORT


def test_the_longer_line_is_said_on_the_page_the_widget_names_and_nowhere_else(desk):
    desk.thing.setProperty("detailNote", "Scatter Plot")
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    assert _shown(desk.insp, "detail") == DETAIL
    desk.visit("Segmentation")
    svc.show_detail(desk.ctx, desk.thing, "Thing")             # the same widget, picked on another page
    assert _shown(desk.insp, "detail") == SHORT


def test_a_widget_that_is_no_one_thing_has_no_line(desk):
    desk.thing.setProperty("detailNote", "none")
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    assert _shown(desk.insp, "detail") == ""
    svc.show_detail(desk.ctx, desk.other, "Other")
    assert _shown(desk.insp, "detail") == SHORT


def test_neither_line_is_on_a_phone_s_sheet_and_both_come_back_at_the_desk(desk):
    from core import phone_layout

    class Sheet:
        def open_inspector(self):
            return True

        def close_inspector(self):
            pass

        def inspector_is_open(self):
            return True

    svc.set_phone_host(desk.ctx, Sheet())
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    for _turn in range(2):
        phone_layout.set_on(True)
        try:
            svc.fill(desk.ctx)
            assert desk.insp.tabWidget("data") is desk.data and desk.insp.tabWidget("detail") is desk.thing
            assert _shown(desk.insp, "data") == "" and _shown(desk.insp, "detail") == ""
        finally:
            phone_layout.set_on(False)
        svc.sync(desk.ctx)
        assert _shown(desk.insp, "data") == DATA and _shown(desk.insp, "detail") == SHORT


# ── the real pages ────────────────────────────────────────────────────────────

def test_the_scatter_plot_s_cell_carries_the_line_wrapped_in_the_narrowest_inspector(qtbot, tmp_path, monkeypatch):
    from review.features.scatter.cell_viewer_view import open_scatter_cell_viewer
    from review.data.data_loading import get_rows
    from tests._page_datasets import image_plate
    from ui import theme

    monkeypatch.setattr(svc, "_detail_hints", {})
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Scatter Plot")    # the shell has no rail to ask
    root = image_plate(tmp_path / "plate")
    ctx, window, _frame, _bands = build_page(qtbot, "Scatter Plot", root / "out")
    ctx.state.dataset.data_dir = root / "out"
    ctx.state.dataset.in_dir = root / "in"
    window.setStyleSheet(theme.qss())
    row = int((get_rows(ctx, "A01")["nucleus_id"].astype(int) == 2).to_numpy().argmax())
    open_scatter_cell_viewer(ctx, "A01", "", "2", row)
    viewer = ctx.runtime.scatter.cell_viewer
    qtbot.waitUntil(lambda: viewer._img_label.text() != "Loading…", timeout=10000)
    insp, host, split = svc.inspector(ctx), svc.host(ctx), window._h_pane
    assert insp.tabWidget("detail") is viewer and _shown(insp, "detail") == DETAIL

    sizes, at = split.sizes(), split.indexOf(host.dock)
    sizes[1] += sizes[at] - svc.MIN_WIDTH
    sizes[at] = svc.MIN_WIDTH
    split.setSizes(sizes)
    for _ in range(20):
        QApplication.processEvents()
    slot, note = insp.tabSlot("detail"), insp._notes["detail"]
    assert host.dock.width() == 280
    assert slot.widget().width() <= slot.viewport().width()                  # nothing to scroll sideways
    assert note.width() <= slot.viewport().width()
    assert note.height() > 1.5 * note.fontMetrics().height()                  # wrapped onto more than one line


def test_scatter_s_viewer_the_3d_card_and_back_each_say_their_own_line(world, monkeypatch):  # noqa: F811
    from review.features.scatter.cell_viewer_view import new_viewer

    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Scatter Plot")
    viewer = new_viewer(world.window, world.ctx)
    svc.show_detail(world.ctx, viewer, "Cell")
    insp = svc.inspector(world.ctx)
    assert _shown(insp, "detail") == DETAIL
    card = _open(world)
    assert insp.tabWidget("detail") is card and _shown(insp, "detail") == SHORT
    card.back_btn.click()
    assert insp.tabWidget("detail") is viewer and _shown(insp, "detail") == DETAIL


def test_the_track_viewer_says_only_what_was_clicked(qtbot, tmp_path, monkeypatch):
    pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")
    from tests.test_tracking_viewer import _focus
    from tests.test_tracking_viewer import _open as open_tracking

    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Tracking")
    ctx = open_tracking(qtbot, tmp_path)[0]
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    svc.show_detail(ctx, viewer, "Track")
    insp = svc.inspector(ctx)
    assert insp.tabWidget("detail") is viewer and _shown(insp, "detail") == SHORT


def test_a_nanowell_s_detail_has_the_short_line_and_the_window_page_none(qtbot, monkeypatch, tmp_path):
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Nanowells")
    ctx = build_page(qtbot, "Nanowells")[0]
    insp = svc.inspector(ctx)
    svc.show_detail(ctx, ctx.widgets.get("_nw_detail_pane"), "Selected nanowell", fill=True)
    assert _shown(insp, "detail") == SHORT
    svc.show_detail(ctx, ctx.widgets.get("_nw_gate_page"), "Window")
    assert insp.tabWidget("detail") is ctx.widgets.get("_nw_gate_page") and _shown(insp, "detail") == ""
