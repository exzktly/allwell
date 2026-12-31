"""Segmentation's clicked cell opens on the inspector's Detail tab (tracker T15).

The real panel, the real pickers and real mouse clicks on the picture, on the two-field plate of
``tests.fixtures.field_image_dataset``: field 1 holds four cells and field 2 two, of different sizes, and the clicks take them
out of their number order, so a viewer that read the wrong nucleus draws a crop of another shape."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QSplitter, QVBoxLayout, QWidget  # noqa: E402

from review.core import appearance_tab, inspector_panels  # noqa: E402,F401  (register the root finders first)
from review.core import inspector_service as svc  # noqa: E402
from review.features.image_browser.review_image import _cell_detail  # noqa: E402
from review.features.image_browser.review_image import controller as ri  # noqa: E402
from review.features.image_browser.review_image import renderer as R  # noqa: E402
from tests._minimal_shell import load_dataset, minimal_shell  # noqa: E402
from tests.fixtures.field_image_dataset import BOXES, build_field_image_dataset  # noqa: E402

LEAF = "Segmentation"
PAD = 18      # ``cell_crop.CELL_PAD_PX``


def _crop_shape(field: str, cell: int) -> tuple[int, int]:
    y0, y1, x0, x1 = BOXES[field][cell]
    return (min(96, y1 + PAD) - max(0, y0 - PAD), min(144, x1 + PAD) - max(0, x0 - PAD))


class _Page:
    def __init__(self, qtbot, tmp_path, monkeypatch) -> None:
        from review.features.preview.panel_view import build_review_image_panel

        root = build_field_image_dataset(tmp_path / "plate")
        self.ctx, self.window = minimal_shell(qtbot)
        ctx = self.ctx
        self.window._ctx, self.window._app_state, self.window._features = ctx, ctx.state, ctx.features
        load_dataset(ctx, root / "out")
        ctx.state.dataset.in_dir = root / "in"
        ctx.state.dataset.well_paths = {"A01": root / "out", "B02": root / "out"}
        ctx.state.channel.active_image_channel = "gfp"
        self.leaf = LEAF
        monkeypatch.setattr(svc, "current_leaf", lambda _ctx: self.leaf)
        monkeypatch.setattr(svc, "_detail_hints", {})        # the builder must declare it, not an earlier test
        split = QSplitter(Qt.Horizontal)
        frame = QWidget()
        QVBoxLayout(frame)
        split.addWidget(frame)
        self.window.setCentralWidget(split)
        self.window._h_pane = split
        build_review_image_panel(ctx, frame)
        self.window.resize(1500, 900)
        self.window.show()
        qtbot.waitExposed(self.window)
        self.qtbot = qtbot
        self.well("A01")
        svc.sync(ctx)
        self.insp = svc.inspector(ctx)

    def well(self, well: str | None) -> None:
        self.ctx.state.preview.selected_well = well
        R.update_preview_ctx(self.ctx, well)

    def field(self, fov: str) -> None:
        self.ctx.widgets.get("_review_image_fov_menu").setCurrentText(fov)
        R.refresh_review_image_ctx(self.ctx)

    def timepoint(self, index: int) -> None:
        self.ctx.widgets.get("_review_image_tp_menu").setCurrentIndex(index)
        R.refresh_review_image_ctx(self.ctx)

    @property
    def label(self):
        return self.ctx.runtime.review_image.label

    def point(self, cell: int) -> QPoint:
        """The label's pixel over the middle of nucleus *cell* (0: background)."""
        QApplication.processEvents()
        label, scale = self.label, float(self.ctx.runtime.review_image.scale)
        pm = label.pixmap()
        ys, xs = np.nonzero(label._mask_arr == cell)
        if cell == 0:
            y, x = 2, 2
        else:
            y, x = (ys.min() + ys.max()) // 2, (xs.min() + xs.max()) // 2
        return QPoint(int((x + 0.5) * scale) + max(0, (label.width() - pm.width()) // 2),
                      int((y + 0.5) * scale) + max(0, (label.height() - pm.height()) // 2))

    def click(self, cell: int) -> None:
        QTest.mouseClick(self.label, Qt.LeftButton, Qt.NoModifier, self.point(cell))
        QApplication.processEvents()

    @property
    def viewer(self):
        return self.ctx.runtime.review_image.cell_viewer

    def hint(self) -> str | None:
        w = self.insp.tabWidget("detail")
        return w.text() if w is not None and w.property("detailHint") else None

    def shows(self, field: str, cell: int) -> None:
        """Detail holds the viewer, and its picture is nucleus *cell* of *field*."""
        assert self.insp.tabWidget("detail") is self.viewer
        assert self.viewer.title.startswith(f"Cell {cell} · A01 · {field} · ")
        self.qtbot.waitUntil(lambda: self.viewer._crops is not None, timeout=10000)
        assert self.viewer._crops.crops["gfp"].shape == _crop_shape(field, cell)


@pytest.fixture
def page(qtbot, tmp_path, monkeypatch):
    return _Page(qtbot, tmp_path, monkeypatch)


@pytest.fixture
def csv_jumps(monkeypatch):
    calls = []
    monkeypatch.setattr(ri, "select_review_csv_row_for_cell", lambda _ctx, *a: calls.append(a[:3]))
    return calls


def test_an_empty_tab_says_to_click_and_a_click_fills_it_and_a_second_replaces_it(page, csv_jumps, monkeypatch):
    assert page.hint() == "No cell selected. Click a cell to see it here."
    served = []
    monkeypatch.setattr(svc, "serve_widget", lambda _ctx, widget: served.append(widget))
    page.click(4)
    assert page.insp.currentTab() == "detail" and svc.is_open(page.ctx)
    page.shows("1", 4)
    assert served == [page.label]                            # Split View: the clicked picture's pane is the one served
    first = page.viewer
    page.click(2)
    assert page.viewer is first
    page.shows("1", 2)
    assert csv_jumps == []                                   # the click stays on the page; the button goes to the row


def test_the_viewer_has_the_page_s_own_buttons_and_the_short_line(page, csv_jumps):
    from PySide6.QtWidgets import QPushButton

    page.click(3)
    page.shows("1", 3)
    buttons = {b.text(): b for b in page.viewer.findChildren(QPushButton) if not b.isHidden()}
    assert "Show in Segmentation" not in buttons
    assert buttons["Show in Review CSV"].isEnabled() and buttons["Show in Review CSV"].toolTip() == "Open Review CSV on this cell's row"
    assert csv_jumps == []
    QTest.mouseClick(buttons["Show in Review CSV"], Qt.LeftButton)
    assert csv_jumps == [("1", page.viewer.address.tp, "3")]
    assert page.insp._notes["detail"].text() == svc.DETAIL_NOTE          # its brightness does change this picture


def test_a_click_on_background_empties_the_tab_to_its_hint(page):
    page.click(4)
    page.click(0)
    assert page.hint() == _cell_detail.NO_CELL_CLICK and page.insp.currentTab() != "detail"
    page.ctx.bus.focused_cell_changed.emit(None)
    assert page.hint() is not None                           # forgotten, though cell 4 is still ringed
    page.click(2)
    page.shows("1", 2)
    QTest.mouseClick(page.label, Qt.LeftButton, Qt.NoModifier, QPoint(1, 1))      # beside the picture
    assert page.hint() is not None


def test_edit_and_crop_clicks_leave_detail_alone_and_offer_nothing(page):
    R.set_review_image_include_mode(page.ctx, True)
    assert page.hint() is None and not page.insp.isTabEnabled("detail")
    page.click(4)
    assert page.viewer is None
    R.set_review_image_include_mode(page.ctx, False)
    assert page.hint() == _cell_detail.NO_CELL_CLICK
    page.click(3)
    page.shows("1", 3)
    R.set_review_image_include_mode(page.ctx, True)
    page.click(2)
    page.click(0)
    page.shows("1", 3)                                       # neither replaced nor cleared by an edit
    R.set_review_image_include_mode(page.ctx, False)

    from review.features.crop.controller import set_crop_edit_mode

    page.click(0)
    set_crop_edit_mode(page.ctx, True)
    assert page.hint() is None
    page.click(4)
    assert page.insp.tabWidget("detail") is None
    set_crop_edit_mode(page.ctx, False)
    assert page.hint() == _cell_detail.NO_CELL_CLICK


def test_the_side_views_offer_no_cell(qtbot, tmp_path):
    """A stack dataset, which alone has the button: the views stand in for the picture, and a click there moves a crosshair."""
    from review.features.image_browser.review_image import _side_views_page as side
    from tests.test_zstack_segmentation import _World

    w = _World(qtbot, tmp_path)
    _cell_detail.declare_hint()
    assert _cell_detail.a_click_finds_a_cell(w.ctx)
    seen = []
    svc.add_listener(seen.append)
    try:
        button = w.ctx.widgets.get(side.BUTTON_KEY)
        button.setChecked(True)
        assert not _cell_detail.a_click_finds_a_cell(w.ctx) and seen
    finally:
        svc._listeners.remove(seen.append)
    button.setChecked(False)
    assert _cell_detail.a_click_finds_a_cell(w.ctx)


def test_another_field_timepoint_or_well_takes_the_cell_off_and_coming_back_returns_it(page):
    page.click(4)
    page.shows("1", 4)
    for leave, back in ((lambda: page.field("2"), lambda: page.field("1")),
                        (lambda: page.timepoint(1), lambda: page.timepoint(0)),
                        (lambda: page.well("B02"), lambda: page.well("A01"))):
        leave()
        assert page.hint() == _cell_detail.NO_CELL_CLICK
        back()
        assert page.insp.tabWidget("detail") is page.viewer
    page.well(None)
    assert page.hint() is None and page.insp.tabWidget("detail") is None


def test_a_picture_left_over_from_another_field_offers_and_fills_nothing(page, csv_jumps):
    page.ctx.state.preview.fluor = {k: v for k, v in page.ctx.state.preview.fluor.items() if k[0] != "2"}
    page.ctx.state.preview.tophat_fluor = {k: v for k, v in page.ctx.state.preview.tophat_fluor.items() if k[0] != "2"}
    page.field("2")                                          # no image: field 1's picture stays up
    assert page.label.pixmap() is not None and page.label._mask_arr is not None
    assert page.hint() is None
    page.click(4)
    assert page.viewer is None


def test_a_field_with_no_cells_offers_nothing(page):
    page.label._mask_arr = np.zeros_like(page.label._mask_arr)
    _cell_detail.sync(page.ctx)
    assert page.hint() is None


def test_a_cell_focused_elsewhere_is_ringed_but_not_put_on_detail(page):
    from review.core.cell_focus import focus_cell, set_focused_cell

    fov, tp = page.ctx.widgets.get("_review_image_fov_menu").currentText(), \
        page.ctx.widgets.get("_review_image_tp_menu").currentText()
    svc.close(page.ctx)
    focus_cell(page.ctx, "A01", fov, tp, 2)
    R.refresh_review_image_ctx(page.ctx)
    assert page.viewer is None and not svc.is_open(page.ctx)
    svc.open_tab(page.ctx, "detail")
    assert page.hint() == _cell_detail.NO_CELL_CLICK
    page.click(4)
    page.shows("1", 4)
    set_focused_cell(page.ctx, None)                         # the status bar's ✕: no ring, so no cell on Detail
    assert page.hint() == _cell_detail.NO_CELL_CLICK
    focus_cell(page.ctx, "A01", fov, tp, 2)                  # another page's cell
    assert page.hint() == _cell_detail.NO_CELL_CLICK
    focus_cell(page.ctx, "A01", fov, tp, 4)
    assert page.insp.tabWidget("detail") is page.viewer


def test_a_redraw_never_opens_the_inspector(page):
    page.click(4)
    svc.close(page.ctx)
    R.refresh_review_image_ctx(page.ctx)
    page.field("2")
    page.field("1")
    assert not svc.is_open(page.ctx)


def test_a_slow_load_of_the_first_click_is_dropped(page, monkeypatch):
    import core.worker_bridge as wb

    pending = []
    monkeypatch.setattr(wb, "run_off_thread",
                        lambda fn, *, on_done, on_failed=None, **_k: pending.append((fn, on_done)))
    page.click(4)
    page.click(2)
    (first_load, first_done), (second_load, second_done) = pending
    second_done(second_load())
    first_done(first_load())
    assert page.viewer._crops.crops["gfp"].shape == _crop_shape("1", 2)


def test_the_scatter_plot_keeps_its_own_pick(page):
    from review.features.scatter.cell_viewer_view import new_viewer

    theirs = new_viewer(page.window, page.ctx)
    theirs.pick_is_current = lambda: True
    page.leaf = "Scatter Plot"
    svc.sync(page.ctx)
    svc.show_detail(page.ctx, theirs, "Cell")
    page.leaf = LEAF
    svc.sync(page.ctx)
    page.click(4)
    assert page.viewer is not theirs and page.insp.tabWidget("detail") is page.viewer
    assert svc.remembered_pick(page.ctx, "Scatter Plot") is theirs


def test_setting_or_clearing_a_brightness_redraws_the_picture_beside_it(page):
    page.click(4)
    page.shows("1", 4)
    dropdown = page.viewer._channel_dropdown
    dropdown.setCurrentIndex(dropdown.findData("gfp"))       # the channel the picture shows
    before = page.ctx.runtime.review_image.base_rgb.copy()
    page.viewer._brightness.low.setText("0")
    page.viewer._brightness.high.setText("60000")
    page.viewer._brightness.high.editingFinished.emit()
    assert (page.viewer._brightness.low.text(), page.viewer._brightness.high.text()) == ("0.0", "60000.0")
    assert not np.array_equal(page.ctx.runtime.review_image.base_rgb, before)
    QTest.mouseClick(page.viewer._brightness.auto_button, Qt.LeftButton)
    assert np.array_equal(page.ctx.runtime.review_image.base_rgb, before)
    page.viewer._brightness.slider.rangeCommitted.emit(0.0, 60000.0)          # letting go of a handle
    assert not np.array_equal(page.ctx.runtime.review_image.base_rgb, before)
    assert (page.viewer._brightness.low.text(), page.viewer._brightness.high.text()) == ("0.0", "60000.0")
    assert "shared gfp window" in page.viewer._brightness.sentence()


# ── the viewer agrees with the page ────────────────────────────────────────────────────────────────────────────────

def _loads(monkeypatch) -> list:
    """The ``use_tophat`` each cell load asked for."""
    from review.data import cell_crop

    asked, real = [], cell_crop.load_cell

    def spy(ctx, **kw):
        asked.append(kw["use_tophat"])
        return real(ctx, **kw)

    monkeypatch.setattr(cell_crop, "load_cell", spy)
    return asked


def _wait(page) -> None:
    page.qtbot.waitUntil(lambda: page.viewer._crops is not None, timeout=10000)


def _channel(page, name: str) -> None:
    page.ctx.state.channel.active_image_channel = name
    R.refresh_review_image_ctx(page.ctx)


def _window(page) -> tuple[str, str]:
    return page.viewer._brightness.low.text(), page.viewer._brightness.high.text()


def test_a_click_takes_the_page_s_channel_and_stage_and_follows_their_changes(page, monkeypatch):
    asked = _loads(monkeypatch)
    _channel(page, "gfp")
    page.click(4)
    _wait(page)
    v = page.viewer
    assert (v._channel_dropdown.currentData(), v._source_dropdown.currentData(), asked) == ("gfp", "corrected", [True])
    v._channel_dropdown.setCurrentIndex(v._channel_dropdown.findData("dapi"))       # the user's own choice
    v._source_dropdown.setCurrentIndex(0)
    _wait(page)
    R.refresh_review_image_ctx(page.ctx)                     # the page drew again with nothing new: the choice stays
    _wait(page)
    assert (v._channel_dropdown.currentData(), v._source_dropdown.currentData()) == ("dapi", "raw")
    page.click(2)                                            # a click takes the page's again
    _wait(page)
    assert (v._channel_dropdown.currentData(), v._source_dropdown.currentData(), asked[-1]) == ("gfp", "corrected", True)
    _channel(page, "dapi")
    assert v._channel_dropdown.currentData() == "dapi"
    R.set_review_image_source(page.ctx, "raw")
    _wait(page)
    assert (v._source_dropdown.currentText(), asked[-1]) == ("Raw", False)
    R.set_review_image_source(page.ctx, "flatfield")
    assert (v._source_dropdown.currentText(), v._source_dropdown.currentData()) == ("Raw (not Flat-field)", "raw")
    R.set_review_image_source(page.ctx, "corrected")
    _wait(page)
    assert (v._source_dropdown.currentText(), asked[-1]) == ("Corrected", True)


def test_the_first_load_shows_the_page_s_channel_though_it_is_not_listed_first(page):
    _channel(page, "gfp")
    page.click(1)
    _wait(page)
    assert page.viewer._channel_dropdown.currentData() == "gfp" and page.viewer._channel_dropdown.itemData(0) == "dapi"


def test_the_page_s_own_brightness_reaches_the_viewer_so_a_typed_end_keeps_the_other(page):
    _channel(page, "gfp")
    page.click(4)
    _wait(page)
    R.review_image_set_lut(page.ctx, 50.0, 300.0)            # the page's own box
    assert _window(page) == ("50.0", "300.0")
    page.viewer._brightness.low.setText("60")
    page.viewer._brightness.low.editingFinished.emit()
    assert page.ctx.state.image_view.get_lut("gfp") == (60.0, 300.0) and _window(page) == ("60.0", "300.0")


def test_auto_in_the_viewer_is_the_page_s_auto_and_says_what_drew_it(page):
    _channel(page, "gfp")
    page.click(4)
    _wait(page)
    R.review_image_set_lut(page.ctx, 50.0, 300.0)
    QTest.mouseClick(page.viewer._brightness.auto_button, Qt.LeftButton)
    arr = np.asarray(page.ctx.state.review_image.last_fluor_arr, dtype=np.float32)
    assert page.ctx.state.image_view.get_lut("gfp") == (float(arr.min()), float(arr.max()))
    assert _window(page) == (f"{arr.min():.1f}", f"{arr.max():.1f}")
    assert "Brightness: the shared gfp window" in page.viewer._brightness.sentence()
    assert page.viewer._brightness.auto_button.toolTip() == _cell_detail.AUTO_TIP
    page.viewer._channel_dropdown.setCurrentIndex(page.viewer._channel_dropdown.findData("dapi"))
    page.ctx.state.image_view.set_lut("dapi", 1.0, 2.0)
    QTest.mouseClick(page.viewer._brightness.auto_button, Qt.LeftButton)   # not the page's channel: the window is forgotten
    assert page.ctx.state.image_view.get_lut("dapi") is None
    assert "automatic for this cell" in page.viewer._brightness.sentence()
    assert page.ctx.state.image_view.get_lut("gfp") == (float(arr.min()), float(arr.max()))


def test_a_corrected_mask_cuts_the_cell_again(page, monkeypatch):
    from review.data import mask_source

    gen = [0]

    def edit(_ctx, _well, _fov, _tp, mask, **_k):
        out = np.array(mask)
        if gen[0]:                       # the correction: the id now belongs to a smaller region
            out[out == 4] = 0
            out[2:8, 2:10] = 4
        return out

    monkeypatch.setattr(mask_source, "_SOURCE", mask_source.MaskSource(edit, lambda _ctx, _well: (gen[0],)))
    page.click(4)
    _wait(page)
    page.shows("1", 4)
    gen[0] = 1
    R.refresh_review_image_ctx(page.ctx)
    _wait(page)
    assert page.viewer._crops.crops["gfp"].shape == (8 + PAD, 10 + PAD)
    reloads = _reloads(monkeypatch)
    R.refresh_review_image_ctx(page.ctx)                      # nothing changed since the cut: nothing is read
    assert reloads == []


def _reloads(monkeypatch) -> list:
    """The cell number of each load the viewer starts."""
    from review.core.cell_viewer_view import CellViewer

    started, real = [], CellViewer.reload

    def spy(viewer):
        started.append(viewer.address.nucleus_id)
        real(viewer)

    monkeypatch.setattr(CellViewer, "reload", spy)
    return started


def test_a_stage_change_reads_nothing_for_a_cell_that_is_not_on_show(page, monkeypatch):
    asked = _loads(monkeypatch)
    page.click(4)
    _wait(page)
    reloads = _reloads(monkeypatch)
    page.timepoint(1)
    R.set_review_image_source(page.ctx, "raw")
    assert reloads == []
    page.timepoint(0)                                         # back on show: read once, at the Stage now chosen
    _wait(page)
    assert reloads == [4] and asked[-1] is False


def test_a_click_after_a_mask_correction_loads_the_clicked_cell_alone(page, monkeypatch):
    from review.data import mask_source

    gen = [0]
    monkeypatch.setattr(mask_source, "_SOURCE",
                        mask_source.MaskSource(lambda _c, _w, _f, _t, mask, **_k: mask, lambda _c, _w: (gen[0],)))
    page.click(4)
    _wait(page)
    reloads = _reloads(monkeypatch)
    gen[0] = 1
    page.click(2)
    assert reloads == [2]


def test_a_number_that_left_the_label_image_takes_the_cell_off(page):
    page.click(4)
    mask = np.array(page.label._mask_arr)
    mask[mask == 4] = 0
    page.label._mask_arr = mask
    _cell_detail.sync(page.ctx)
    assert page.hint() == _cell_detail.NO_CELL_CLICK


def test_a_click_keeps_zoom_and_pan_and_so_does_a_brightness_set_in_the_viewer(page):
    _channel(page, "gfp")
    ri = page.ctx.state.review_image
    ri.zoom, ri.pan_x, ri.pan_y = 3.0, 20.0, 10.0
    R.render_review_image_display(page.ctx)
    page.click(4)
    assert page.viewer.address.nucleus_id == 4 and (ri.zoom, ri.pan_x, ri.pan_y) == (3.0, 20.0, 10.0)
    _wait(page)
    page.viewer._brightness.low.setText("3")
    page.viewer._brightness.low.editingFinished.emit()
    assert (ri.zoom, ri.pan_x, ri.pan_y) == (3.0, 20.0, 10.0)


def test_a_click_rings_the_cell_and_the_status_line_names_it(page):
    page.click(3)
    assert page.ctx.state.focus.cell.nucleus_id == 3
    assert page.ctx.widgets.get("_review_image_status").text().endswith("highlighted nucleus 3")
    ring = np.asarray(page.ctx.state.review_image.selected_color, dtype=np.uint8)
    inked = np.all(page.ctx.runtime.review_image.base_rgb == ring, axis=2)
    ys, xs = np.nonzero(inked)
    y0, y1, x0, x1 = BOXES["1"][3]
    assert inked.any() and ys.min() >= y0 - 2 and ys.max() <= y1 + 1 and xs.min() >= x0 - 2 and xs.max() <= x1 + 1


def test_a_picture_centred_up_and_down_is_clicked_where_it_is(page):
    page.window.resize(700, 1100)
    QApplication.processEvents()
    R.render_review_image_display(page.ctx)
    QApplication.processEvents()
    assert page.label.height() - page.label.pixmap().height() > 40
    page.click(4)
    page.shows("1", 4)


def test_a_failed_load_of_the_first_click_does_not_replace_the_second(page, monkeypatch):
    import core.worker_bridge as wb

    pending = []
    monkeypatch.setattr(wb, "run_off_thread", lambda fn, *, on_done, on_failed=None, **_k: pending.append((fn, on_done, on_failed)))
    page.click(4)
    page.click(2)
    pending[1][1](pending[1][0]())
    note = page.viewer._brightness.sentence()
    pending[0][2]("disk went away")
    assert page.viewer._brightness.sentence() == note and not page.viewer._img_label.text()
    assert page.viewer._crops.crops["gfp"].shape == _crop_shape("1", 2)


def test_a_build_without_review_csv_has_no_button_for_it(page, monkeypatch):
    from PySide6.QtWidgets import QPushButton

    real = page.ctx.features.get
    monkeypatch.setattr(page.ctx.features, "get", lambda name: None if name == "Review CSV" else real(name))
    page.click(4)
    assert "Show in Review CSV" not in [b.text() for b in page.viewer.findChildren(QPushButton)]


def test_a_phone_is_not_offered_review_csv_and_follows_the_switch(page):
    from PySide6.QtWidgets import QPushButton

    from core import phone_layout

    def offered() -> bool:
        QApplication.processEvents()
        return any(b.text() == "Show in Review CSV" and not b.isHidden() for b in page.viewer.findChildren(QPushButton))

    was = phone_layout.is_on()
    try:
        phone_layout.set_on(True)
        page.click(4)
        assert not offered()
        phone_layout.set_on(False)
        assert offered()
        phone_layout.set_on(True)
        assert not offered()
    finally:
        phone_layout.set_on(was)


# ── a whole-volume dataset, and the Cell Browser ───────────────────────────────────────────────────────────────────

from tests.test_cell_inspector_app import world  # noqa: E402,F401


def test_on_a_whole_volume_the_hint_says_right_click_and_a_left_click_goes_where_it_went(world, csv_jumps):  # noqa: F811
    ctx = world.ctx
    _cell_detail.declare_hint()
    _cell_detail.sync(ctx)
    assert svc.hint_for(ctx, LEAF) == "No cell selected. Right-click a cell to see it here."
    label = ctx.runtime.review_image.label
    scale = float(ctx.runtime.review_image.scale)
    pm = label.pixmap()
    ys, xs = np.nonzero(label._mask_arr == 1)
    pos = QPoint(int((xs[0] + 0.5) * scale) + max(0, (label.width() - pm.width()) // 2),
                 int((ys[0] + 0.5) * scale) + max(0, (label.height() - pm.height()) // 2))
    QTest.mouseClick(label, Qt.LeftButton, Qt.NoModifier, pos)
    assert [c[2] for c in csv_jumps] == ["1"]
    assert ctx.runtime.review_image.cell_viewer is None
    from core import phone_layout

    phone_layout.set_on(True)                                 # no ordinary right-click there
    try:
        assert svc.hint_for(ctx, LEAF) is None
    finally:
        phone_layout.set_on(False)
    ctx.features.query = lambda name, *_a, default=None: default       # a build without the Cell Inspector
    assert svc.hint_for(ctx, LEAF) is None


def test_the_cell_browser_says_how_to_inspect_on_a_whole_volume_only(world, monkeypatch):  # noqa: F811
    from review.core.cell_focus import focus_cell, set_focused_cell
    from review.features.image_browser.cell_browser import controller as cb
    from review.features.image_browser.cell_browser.collect import CellDescriptor
    from review.features.image_browser.cell_browser.tab_view import build_cell_browser_tab

    ctx = world.ctx
    monkeypatch.setattr(svc, "_detail_hints", {})
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Cell Browser")
    host = QWidget(world.window)
    build_cell_browser_tab(ctx, host)
    st, grid = ctx.runtime.cell_browser.state, ctx.runtime.cell_browser.grid
    svc.sync(ctx)
    insp = svc.inspector(ctx)

    def shown() -> str | None:
        w = insp.tabWidget("detail")
        return w.text() if w is not None and w.property("detailHint") else None

    desc = CellDescriptor(well="A01", fov="F001", tp_token="0", timepoint_h=0.0, filename="f", nucleus_id="2", row_idx=1,
                          centroid_row=5.0, centroid_col=5.0)
    set_focused_cell(ctx, None)
    assert shown() is None                                    # nothing on show and no cell focused
    st.tile_mode = cb.CENTRE
    cb.place_tile(ctx, grid, cb.make_cell_thumb(ctx, None, desc), 0)
    assert shown() == "No cell selected. Right-click a tile and choose Inspect cell to see it here."
    cb._clear_grid(ctx)
    assert shown() is None
    st.tile_mode = cb.PLANES                                  # strips have no right-click menu
    cb.place_tile(ctx, grid, cb.make_cell_thumb(ctx, None, desc), 0)
    assert shown() is None
    focus_cell(ctx, "A01", "F001", "0", 1)
    assert shown() == "No cell selected. Press Inspect cell to see the focused cell here."
    from core import phone_layout

    cb._clear_grid(ctx)
    st.tile_mode = cb.CENTRE
    cb.place_tile(ctx, grid, cb.make_cell_thumb(ctx, None, desc), 0)
    phone_layout.set_on(True)                                 # a tile's menu is a right-click: not said to a phone
    try:
        assert svc.hint_for(ctx, "Cell Browser") == "No cell selected. Press Inspect cell to see the focused cell here."
        set_focused_cell(ctx, None)
        assert svc.hint_for(ctx, "Cell Browser") is None
    finally:
        phone_layout.set_on(False)
    focus_cell(ctx, "A01", "F001", "0", 1)
    ctx.state.dataset.pipeline_info = {**ctx.state.dataset.pipeline_info, "z": {"handling": "plane", "planes_total": 5}}
    assert svc.hint_for(ctx, "Cell Browser") is None          # a 2-D run's tile has no menu
