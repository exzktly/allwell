"""The Scatter cell popup reads the cell through the shared image path (tracker V3–V6).

It used to guess a zip member from the row's ``filename`` and take the first
match when several fitted, stretch each crop to its own min/max while the Cell
Browser used the shared per-channel window, keep a diagnostics box in front of
the user, and load on the GUI thread. These drive the real popup on a plate of
real TIFFs (``tests/_page_datasets.image_plate``: wells A01/A02, nuclei 1 and 2,
DAPI 3000 and GFP 900 inside each nucleus, 100 outside).
"""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from tests._brightness_typing import type_box  # noqa: E402
from tests._track_build import in_this_build  # noqa: E402


@pytest.fixture
def plate_ctx(qtbot, tmp_path):
    from tests._minimal_shell import load_dataset, minimal_shell
    from tests._page_datasets import image_plate

    root = image_plate(tmp_path / "plate")
    ctx, window = minimal_shell(qtbot)
    load_dataset(ctx, root / "out")
    ctx.state.dataset.data_dir = root / "out"
    ctx.state.dataset.in_dir = root / "in"
    return ctx


def _row_of(ctx, well, nid):
    from review.data.data_loading import get_rows

    rows = get_rows(ctx, well)
    return int(np.flatnonzero(rows["nucleus_id"].astype(int).to_numpy() == nid)[0])


def _open(qtbot, ctx, well, nid, *, nuclear_id=None):
    from review.features.scatter.cell_viewer_view import open_scatter_cell_viewer

    open_scatter_cell_viewer(ctx, well, "", str(nid if nuclear_id is None else nuclear_id),
                             _row_of(ctx, well, nid))
    viewer = ctx.runtime.scatter.cell_viewer
    qtbot.waitUntil(lambda: viewer._img_label.text() != "Loading…", timeout=10000)
    return viewer


def test_the_popup_shows_the_cell_it_was_asked_for(qtbot, plate_ctx):
    from review.data.cell_crop import CELL_PAD_PX

    viewer = _open(qtbot, plate_ctx, "A01", 2)
    assert viewer._title_label.text() == "Cell 2 · A01 · F001 · 0h"
    crops = viewer._crops
    assert not crops.problem
    gfp = crops.crops[next(c for c in crops.crops if c.lower() == "gfp")]
    # Nucleus 2 is rows 36:54, cols 30:50 of a 64-pixel field, padded and clipped.
    assert gfp.shape == (min(64, 54 + CELL_PAD_PX) - (36 - CELL_PAD_PX),
                         min(64, 50 + CELL_PAD_PX) - (30 - CELL_PAD_PX))
    assert gfp.max() == 900.0
    assert not viewer._img_label.pixmap().isNull()


def test_the_heading_of_a_cell_without_a_field_or_time_leaves_no_gap():
    from review.core.cell_viewer_view import CellAddress

    assert CellAddress("A01", "", "", 7).caption == "Cell 7 · A01"


def test_a_point_whose_row_no_longer_holds_its_nucleus_says_so(qtbot, plate_ctx):
    viewer = _open(qtbot, plate_ctx, "A01", 1, nuclear_id=2)
    assert viewer._crops is None
    assert "redraw the plot" in viewer._img_label.text()


def test_a_cell_missing_from_its_mask_is_a_sentence_not_an_empty_frame(qtbot, plate_ctx):
    from review.data.cell_crop import load_cell

    got = load_cell(plate_ctx, well="A01", fov="F001", tp="0h", nucleus_id=7, channels=["GFP"])
    assert got.problem == ("Nucleus 7 is not in the segmentation mask of A01, field F001, "
                           "timepoint 0h.")


def test_brightness_follows_the_shared_window_and_typing_writes_it(qtbot, plate_ctx):
    from PySide6.QtCore import Qt

    from review.data.cell_crop import display_window

    viewer = _open(qtbot, plate_ctx, "A01", 2)
    viewer._channel_dropdown.setCurrentIndex(viewer._channel_dropdown.findData("gfp"))
    channel = viewer._channel_dropdown.currentData()
    # No shared window yet: the crop's own percentile window, said so.
    auto, _ = display_window(viewer._crops.crops[channel], None)
    assert viewer._brightness.high.text() == f"{auto[1]:.1f}"
    assert viewer._brightness.sentence().startswith("Brightness: automatic for this cell")

    # Through the boxes and the button themselves: each one's connection is what is under test.
    def type_into(box, text):
        box.selectAll()
        qtbot.keyClicks(box, text)
        qtbot.keyClick(box, Qt.Key_Return)

    type_into(viewer._brightness.high, "2000")
    assert plate_ctx.state.image_view.get_lut(channel) == (auto[0], 2000.0)     # the untouched end, not its rounded text
    type_into(viewer._brightness.low, "7")
    assert plate_ctx.state.image_view.get_lut(channel) == (7.0, 2000.0)
    assert viewer._brightness.sentence().startswith(f"Brightness: the shared {channel} window")

    qtbot.mouseClick(viewer._brightness.auto_button, Qt.LeftButton)
    assert plate_ctx.state.image_view.get_lut(channel) is None

    before = viewer._request
    viewer._source_dropdown.setCurrentIndex(1)                 # Corrected: the cell is read again
    assert viewer._request == before + 1
    qtbot.waitUntil(lambda: viewer._img_label.text() != "Loading…", timeout=10000)


def test_a_load_that_finishes_after_another_click_is_dropped(qtbot, plate_ctx, monkeypatch):
    """Two clicks, the first load finishing last: the second cell stays on screen."""
    import core.worker_bridge as wb
    from review.data.cell_crop import CellCrops

    viewer = _open(qtbot, plate_ctx, "A01", 2)
    pending = []
    monkeypatch.setattr(wb, "run_off_thread",
                        lambda fn, *, on_done, on_failed=None, **_k: pending.append((fn, on_done)))
    viewer.reload()                           # the first click's load
    viewer.reload()                           # the second click's load
    first, second = pending
    second[1]((CellCrops(problem="second"), {}))
    first[1]((CellCrops(problem="first"), {}))      # finishes late
    assert viewer._img_label.text() == "second"


def test_the_popup_has_no_diagnostics_box():
    from PySide6.QtWidgets import QTextEdit

    from review.core import cell_viewer_view as mod

    assert not hasattr(mod.CellViewer, "_debug")
    assert "QTextEdit" not in vars(mod) and QTextEdit is not None


def test_opening_a_cell_focuses_it_and_the_button_shows_it_in_segmentation(qtbot, plate_ctx, monkeypatch):
    from review.core.cell_focus import focused_cell

    calls = []
    # Only this button's own call is recorded: opening a cell also asks the Tracking page whether it is in a track.

    def query(key, *args, default=None, **kwargs):
        if key == "image_browser.show_cell":
            calls.append((key, args[1:]))
        return True

    monkeypatch.setattr(plate_ctx.features, "query", query)
    viewer = _open(qtbot, plate_ctx, "A02", 1)
    cell = focused_cell(plate_ctx)
    assert (cell.well, cell.fov, cell.tp, cell.nucleus_id) == ("A02", "F001", "0h", 1)
    viewer._show_in_seg_btn.click()
    assert calls == [("image_browser.show_cell", ("A02", "F001", "0h", "1"))]


def test_a_picked_cell_is_the_inspector_s_detail_tab_and_picking_another_updates_it_in_place(qtbot, tmp_path,
                                                                                             monkeypatch):
    """Two cells, so "the first one picked" and "the one just picked" differ:
    the Detail tab must show *that* one — in the same viewer, not a second
    panel — and the plot's column is the docked inspector, not a surface over
    the page. Clearing the pick empties the tab and closes an inspector that
    has nothing else to show."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QSplitter, QWidget

    from review.core import inspector_service as svc
    from tests import _surface_checks as surf
    from tests._minimal_shell import load_dataset, minimal_shell
    from tests._page_datasets import image_plate

    root = image_plate(tmp_path / "plate")
    ctx, window = minimal_shell(qtbot)
    split = QSplitter(Qt.Horizontal)
    split.addWidget(QWidget())
    split.addWidget(QWidget())
    window.setCentralWidget(split)
    window._h_pane = split                       # where the desk inspector docks
    window.resize(1300, 800)
    window.show()
    load_dataset(ctx, root / "out")
    ctx.state.dataset.data_dir = root / "out"
    ctx.state.dataset.in_dir = root / "in"

    first = _open(qtbot, ctx, "A01", 2)
    insp = svc.inspector(ctx)
    assert svc.is_open(ctx) and insp.currentTab() == "detail"
    assert insp.tabWidget("detail") is first and first.isVisibleTo(window)
    assert first._title_label.text() == "Cell 2 · A01 · F001 · 0h"
    assert surf.depth(window) == 0, surf.describe(surf.open_transients(window))

    second = _open(qtbot, ctx, "A01", 1)
    assert second is first, "a second viewer was built instead of updating the first"
    assert insp.tabWidget("detail") is first
    assert first._title_label.text() == "Cell 1 · A01 · F001 · 0h"

    svc.clear_detail(ctx)
    assert insp.tabWidget("detail") is None and not svc.is_open(ctx)

    leaf = {"name": "Scatter Plot"}
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: leaf["name"])

    def visit(name):
        leaf["name"] = name
        svc.sync(ctx)

    visit("Scatter Plot")
    _open(qtbot, ctx, "A01", 2)
    visit("Line Graphs")                                    # the viewer closed while its page is off screen
    svc.forget_detail(ctx, first)
    visit("Scatter Plot")
    assert svc.picked_detail(ctx) is None


def test_scatter_gets_its_cell_back_only_while_it_is_the_one_the_plot_rings(qtbot, plate_ctx, monkeypatch):
    from dataclasses import replace

    from review.core import inspector_service as svc
    from review.core.cell_focus import set_focused_cell
    from review.core.cell_picking import PlottedCells
    from review.core.focus_state import FocusedCell

    leaf = {"name": "Scatter Plot"}
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: leaf["name"])

    def visit(name):
        leaf["name"] = name
        svc.sync(plate_ctx)

    # The plot the point was clicked on: points drawn at a timepoint (the viewer is current only while it rings one).
    plate_ctx.runtime.scatter.tp_selections = {"0.0": True}
    plate_ctx.runtime.scatter.interaction_cache = {"points": [object()]}
    viewer = _open(qtbot, plate_ctx, "A01", 2)
    insp, a = svc.inspector(plate_ctx), viewer.address
    held = FocusedCell(well=a.well, fov=a.fov, tp=a.tp, nucleus_id=a.nucleus_id)
    others = (replace(held, nucleus_id=a.nucleus_id + 1), replace(held, well="A02"), replace(held, tp="99h"),
              replace(held, fov="F099"))
    # Every cell the focus moves to is on the plot too, so it is ringed: the viewer leaves because it is another cell's.
    on_plot = (held, *others)
    drawn = PlottedCells(xs=np.zeros(5), ys=np.zeros(5), wells=np.array([c.well for c in on_plot]),
                         fovs=np.array([c.fov for c in on_plot]), tps=np.array([c.tp for c in on_plot]),
                         nids=np.array([c.nucleus_id for c in on_plot]))
    plate_ctx.runtime.scatter.interaction_cache["cells"] = [(None, drawn)]
    for moved in (None, *others):
        visit("Line Graphs")
        set_focused_cell(plate_ctx, moved)
        visit("Scatter Plot")
        assert svc.picked_detail(plate_ctx) is None and svc.remembered_pick(plate_ctx, "Scatter Plot") is None, moved
        set_focused_cell(plate_ctx, held)                       # back on the cell: the plot rings it again
        told = []
        svc.add_listener(told.append)
        try:
            set_focused_cell(plate_ctx, None)
            set_focused_cell(plate_ctx, held)
        finally:
            svc._listeners.remove(told.append)
        assert told == [plate_ctx, plate_ctx], "the Detail button is not told"
        visit("Line Graphs")
        visit("Scatter Plot")
        assert insp.tabWidget("detail") is viewer, moved


def test_a_click_with_no_cell_to_show_is_not_given_back(qtbot, plate_ctx, monkeypatch):
    from review.core import inspector_service as svc
    from review.core.cell_focus import set_focused_cell
    from review.core.focus_state import FocusedCell
    from review.features.scatter.cell_viewer_view import open_scatter_cell_viewer

    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Scatter Plot")
    open_scatter_cell_viewer(plate_ctx, "A01", "", "1", 10_000)
    viewer = plate_ctx.runtime.scatter.cell_viewer
    assert viewer.address is None and svc.inspector(plate_ctx).tabWidget("detail") is viewer     # it says why
    set_focused_cell(plate_ctx, FocusedCell(well="A01", fov="F001", tp="0h", nucleus_id=1))
    assert svc.remembered_pick(plate_ctx, "Scatter Plot") is None


def test_the_mode_set_while_scatter_is_off_screen_drops_the_other_mode_s_pick(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QLabel

    from review.core import inspector_service as svc
    from tests._minimal_shell import build_page
    from tests._page_datasets import image_plate

    ctx, _window, _frame, _bands = build_page(qtbot, "Scatter Plot", image_plate(tmp_path / "plate") / "out")
    leaf = {"name": "Line Graphs"}
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: leaf["name"])
    pick = QLabel("a cell", ctx.window)
    svc.file_detail(ctx, "Scatter Plot", pick)
    ctx.runtime.scatter.set_mode("cells")                   # the mode it is in: the pick stands
    assert svc.remembered_pick(ctx, "Scatter Plot") is pick
    ctx.runtime.scatter.set_mode("aggregate")
    assert svc.remembered_pick(ctx, "Scatter Plot") is None


def test_dragging_the_brightness_slider_previews_and_letting_go_shares_it(qtbot, plate_ctx, monkeypatch):
    """Design tracker P3: the window as two handles along the cell's own pixels. A drag redraws the cell with the
    dragged window and shares nothing; letting go makes it the channel's shared window, as typing does."""
    from PySide6.QtCore import QPoint, Qt

    viewer = _open(qtbot, plate_ctx, "A01", 2)
    viewer._channel_dropdown.setCurrentIndex(viewer._channel_dropdown.findData("gfp"))
    channel = viewer._channel_dropdown.currentData()
    slider = viewer._brightness.slider
    crop = viewer._crops.crops[channel]
    assert slider.isEnabled() and slider.extent() == (float(crop.min()), float(crop.max()))

    from PySide6.QtWidgets import QStackedWidget
    page, stack = viewer, viewer.parentWidget()                # the inspector's tab that holds the viewer, made current
    while stack is not None and not isinstance(stack, QStackedWidget):
        page, stack = stack, stack.parentWidget()
    if stack is not None:
        stack.setCurrentWidget(page)
    window = viewer.window()
    window.resize(max(window.width(), 520), max(window.height(), 600))
    window.show()
    qtbot.waitExposed(window)
    assert slider.isVisible() and slider.width() > 100, slider.width()
    left, right = slider._track()
    y = slider.height() // 2
    from review.core import cell_viewer_view as V
    drawn = []
    real = V.grey_with_outline
    monkeypatch.setattr(V, "grey_with_outline",
                        lambda crop, window, outline, ink: drawn.append(tuple(window)) or real(crop, window, outline, ink))
    qtbot.mousePress(slider, Qt.LeftButton, pos=QPoint(round(right), y))
    qtbot.mouseMove(slider, QPoint(round(left + 0.7 * (right - left)), y))
    dragged = slider.values()
    assert dragged[1] < float(crop.max()), dragged                         # the high handle really moved
    assert plate_ctx.state.image_view.get_lut(channel) is None            # nothing shared while dragging
    assert viewer._brightness.high.text() == f"{dragged[1]:.1f}"
    assert drawn and drawn[-1] == dragged                                  # the cell was redrawn with the drag
    qtbot.mouseRelease(slider, Qt.LeftButton, pos=QPoint(round(left + 0.7 * (right - left)), y))
    assert plate_ctx.state.image_view.get_lut(channel) == dragged
    assert viewer._brightness.sentence().startswith(f"Brightness: the shared {channel} window")


# ── the viewer fits the inspector it is in (tracker T4) ─────────────────────────────────────────────────────
#
# Measured before this row: the viewer's least width was 425 px in an inspector of 360 (280 at the narrowest), and the
# inspector never scrolls sideways, so the picture, the max box and Auto lay past its edge. Every assertion here is made
# from geometry with a picture loaded: an empty picture label asked for none of that width.


def _settle(qapp):
    for _ in range(20):
        qapp.processEvents()


@pytest.fixture
def page(qtbot, tmp_path, qapp):
    """The Scatter Plot page from its real builder, a cell of it open in the docked inspector."""
    from review.core import inspector_service as svc
    from tests._minimal_shell import build_page
    from tests._page_datasets import image_plate
    from ui import theme

    root = image_plate(tmp_path / "plate")
    ctx, window, _frame, _bands = build_page(qtbot, "Scatter Plot", root / "out")
    ctx.state.dataset.data_dir = root / "out"
    ctx.state.dataset.in_dir = root / "in"
    window.setStyleSheet(theme.qss())
    viewer = _open(qtbot, ctx, "A01", 2)
    host, split = svc.host(ctx), window._h_pane

    def set_width(width):
        sizes = split.sizes()
        at = split.indexOf(host.dock)
        sizes[1] += sizes[at] - width
        sizes[at] = width
        split.setSizes(sizes)
        _settle(qapp)
        assert host.dock.width() == width, host.dock.width()

    return ctx, viewer, set_width


def _parts(viewer):
    """Every part of the viewer that is read or pressed, by name."""
    return {"title": viewer._title_label, "channel": viewer._channel_dropdown, "source": viewer._source_dropdown,
            "picture": viewer._img_label, "note": viewer._brightness.note, "slider": viewer._brightness.slider,
            "min": viewer._brightness.low, "max": viewer._brightness.high, "auto": viewer._brightness.auto_button,
            "show in segmentation": viewer._show_in_seg_btn}


def _outside(viewer) -> list[str]:
    """Each part that is not wholly inside the viewer, or whose caption is not, and the viewer itself if it is wider
    than the room the tab gives it."""
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtWidgets import QLabel, QScrollArea

    area = viewer.parentWidget()
    while not isinstance(area, QScrollArea):
        area = area.parentWidget()
    room = area.viewport()
    found = []
    if QRect(viewer.mapTo(room, QPoint(0, 0)), viewer.size()).right() > room.rect().right():
        found.append(f"viewer {viewer.width()} px in {room.width()}")
    parts = list(_parts(viewer).items())
    parts += [(label.text(), label) for label in viewer.findChildren(QLabel) if label.isVisible()]
    for name, w in parts:
        assert w.isVisibleTo(viewer), name
        rect = QRect(w.mapTo(viewer, QPoint(0, 0)), w.size())
        if not viewer.rect().contains(rect):
            found.append(f"{name}: {rect.left()}..{rect.right()} of {viewer.width()}")
    return found


def _outside_shown(viewer) -> list[str]:
    """The action buttons on show that are not wholly inside the viewer."""
    from PySide6.QtCore import QPoint, QRect

    return [b.text() for b in (viewer._show_in_seg_btn, viewer._show_track_btn) if b is not None and b.isVisibleTo(viewer)
            and not viewer.rect().contains(QRect(b.mapTo(viewer, QPoint(0, 0)), b.size()))]


def _picture_height(viewer):
    """The height the picture's box has: the crop's own shape at the box's width, from 120 to 300 px."""
    rows, cols = viewer._crops.crops[viewer._channel_dropdown.currentData()].shape
    return max(120, min(300, round(viewer._img_label.width() * rows / cols)))


def _picture_fits(viewer):
    """The pixmap lies inside its label and fills one side of it, so it was scaled to the label as it is now, and it keeps
    the shape of the cell's crop."""
    label = viewer._img_label
    assert not label.pixmap().isNull()
    pm = label.pixmap().deviceIndependentSize()
    assert pm.width() <= label.width() and pm.height() <= label.height(), (pm, label.size())
    assert abs(pm.width() - label.width()) <= 1 or abs(pm.height() - label.height()) <= 1, (pm, label.size())
    rows, cols = viewer._crops.crops[viewer._channel_dropdown.currentData()].shape
    off = min(abs(pm.width() - pm.height() * cols / rows), abs(pm.height() - pm.width() * rows / cols))
    assert off <= 1, (pm, (cols, rows))


def test_handles_let_go_on_each_other_leave_the_window_that_was_in_force(page):
    _ctx, viewer, _set_width = page
    row = viewer._brightness
    shown = (row.low.text(), row.high.text())
    row.slider.rangeChanged.emit(10.0, 50.0)           # previewed while the handle moves
    assert (row.low.text(), row.high.text()) == ("10.0", "50.0")
    row.slider.rangeCommitted.emit(10.0, 10.0)         # and let go on top of the other one
    assert (row.low.text(), row.high.text()) == shown


def _channel_on_show(viewer):
    return viewer._channel_dropdown.currentData()


def test_tabbing_through_the_boxes_leaves_the_window_automatic(page, qapp):
    ctx, viewer, _set_width = page
    row = viewer._brightness
    viewer.window().activateWindow()
    row.low.setFocus()
    for _ in range(2):
        QTest.keyClick(qapp.focusWidget(), Qt.Key_Tab)
    _settle(qapp)
    assert row.auto_button.hasFocus() and ctx.state.image_view.get_lut(_channel_on_show(viewer)) is None
    assert row.sentence().startswith("Brightness: automatic for this cell")


def test_a_window_set_elsewhere_is_not_overwritten_by_the_box_nobody_typed_in(page):
    ctx, viewer, _set_width = page
    ctx.state.image_view.set_lut(_channel_on_show(viewer), 5.0, 60.0)          # by the Image Table, the viewer not told
    type_box(viewer._brightness.high, "2000")
    assert ctx.state.image_view.get_lut(_channel_on_show(viewer)) == (5.0, 2000.0)


def test_auto_after_a_drag_brings_back_the_automatic_window(page):
    ctx, viewer, _set_width = page
    row = viewer._brightness
    boxes, handles = (row.low.text(), row.high.text()), row.slider.values()
    slider = row.slider
    at = lambda value: QPoint(round(slider._x_of(value)), slider.height() // 2)  # noqa: E731
    QTest.mousePress(slider, Qt.LeftButton, pos=at(handles[1]))
    QTest.mouseMove(slider, at((handles[0] + handles[1]) / 2))
    QTest.mouseRelease(slider, Qt.LeftButton, pos=at((handles[0] + handles[1]) / 2))
    assert (row.low.text(), row.high.text()) != boxes and ctx.state.image_view.get_lut(_channel_on_show(viewer))
    QTest.mouseClick(row.auto_button, Qt.LeftButton)
    assert (row.low.text(), row.high.text()) == boxes and row.slider.values() == handles
    assert ctx.state.image_view.get_lut(_channel_on_show(viewer)) is None


@pytest.mark.parametrize("text", ("abc", "0"))
def test_text_that_is_no_range_puts_the_window_in_force_back(page, text):
    ctx, viewer, _set_width = page
    row = viewer._brightness
    shown = (row.low.text(), row.high.text())
    type_box(row.high, text)                           # not a number; a maximum under the minimum
    assert (row.low.text(), row.high.text()) == shown
    assert ctx.state.image_view.get_lut(viewer._channel_dropdown.currentData()) is None


def test_every_part_of_the_viewer_is_inside_it_at_each_inspector_width_and_back(page):
    import itertools

    from PySide6.QtCore import QPoint, QRect, Qt

    _ctx, viewer, set_width = page
    for width in (360, 640, 280, 640, 360):
        set_width(width)
        assert not _outside(viewer), (width, _outside(viewer))
        _picture_fits(viewer)
        assert viewer._img_label.alignment() == Qt.AlignCenter
        # As tall as the crop is at this width, so a narrow inspector keeps the brightness close under the picture.
        assert viewer._img_label.height() == _picture_height(viewer), (width, viewer._img_label.size())
        # A ceiling, not a fixed width: a number box gives way in a row too narrow for it.
        for box in (viewer._brightness.low, viewer._brightness.high):
            assert box.minimumWidth() < box.maximumWidth()
        # The slider has a line of its own, at full width, and each caption keeps to its control's line.
        assert viewer._brightness.slider.width() == viewer._img_label.width()
        fields = (viewer._channel_dropdown, viewer._source_dropdown, viewer._brightness.low, viewer._brightness.high)
        for field, words in zip(fields, ("Image channel", "Image source", "min", "max")):
            caption = field.parentWidget().layout().itemAt(0).widget()
            assert caption.text() == words and caption.parentWidget() is field.parentWidget()
            assert caption.width() >= caption.sizeHint().width(), (width, words)        # whole, not squeezed
            assert abs(caption.geometry().center().y() - field.geometry().center().y()) <= 2
        # A caption that starts a line starts where the picture does.
        for field in (viewer._channel_dropdown, viewer._brightness.low):
            caption = field.parentWidget().layout().itemAt(0).widget()
            assert caption.mapTo(viewer, QPoint(0, 0)).x() == viewer._img_label.x()
        # No part lies over another: each one has its own place in the layout.
        boxes = {name: QRect(w.mapTo(viewer, QPoint(0, 0)), w.size()) for name, w in _parts(viewer).items()}
        assert not [(a, b) for a, b in itertools.combinations(boxes, 2) if boxes[a].intersects(boxes[b])], (width, boxes)


def test_long_names_and_another_cell_do_not_widen_the_viewer(page, qtbot, qapp):
    from review.data.cell_crop import CellCrops

    ctx, viewer, set_width = page
    set_width(280)
    crop = viewer._crops.crops[viewer._channel_dropdown.currentData()]
    long_channel = "mCherry_" + "nucleoporin" * 6
    viewer._on_loaded(CellCrops(crops={long_channel: crop}, outline=viewer._crops.outline,
                                missing={"gfp": "A01_" + "x" * 120 + ".tif is gone."}))
    viewer._title_label.setText("Cell 2 · A01 · " + "field_" * 4 + "001 · 04h30m")
    # A restyle (a change of UI scale or of layout) makes a list measure its names again.
    viewer.window().setStyleSheet(viewer.window().styleSheet() + " ")
    _settle(qapp)
    assert viewer._channel_dropdown.currentData() == long_channel
    assert not _outside(viewer), _outside(viewer)
    _picture_fits(viewer)

    # The sentence in the picture's place wraps in the same room, and grows the label rather than losing its end.
    viewer._show_problem("The cell could not be loaded: " + "the archive of this well is unreadable. " * 40)
    _settle(qapp)
    label = viewer._img_label
    assert not _outside(viewer) and label.height() > 300 and label.height() >= label.heightForWidth(label.width())
    assert label.pixmap().isNull()

    second = _open(qtbot, ctx, "A01", 1)
    _settle(qapp)
    assert second is viewer and viewer._title_label.text().startswith("Cell 1 · ")
    assert not _outside(viewer), _outside(viewer)
    _picture_fits(viewer)
    assert viewer._img_label.height() == _picture_height(viewer)


def _actions(viewer):
    return [b for b in (viewer._show_in_seg_btn, viewer._show_track_btn) if b is not None]


def _brightness_stands_where_it_should(slot, viewer, sideways: bool) -> None:
    """Held sideways the picture and the whole brightness row are side by side and fit the sheet's height together;
    upright, and unfolded, the row is under the picture."""
    from PySide6.QtCore import QPoint, QRect

    content = slot.widget()
    picture, row = (QRect(w.mapTo(content, QPoint(0, 0)), w.size()) for w in (viewer._img_label, viewer._brightness))
    if not sideways:
        assert viewer._brightness.parentWidget() is viewer and row.top() > picture.bottom()
        return
    assert row.left() > picture.right() and row.top() == picture.top()
    assert picture.united(row).height() <= slot.viewport().height(), (picture, row, slot.viewport().size())
    assert picture.width() >= 120
    assert _layout_requests(viewer._brightness.parentWidget()) == 0, "the pair goes on laying itself out"
    brightness = viewer._brightness
    for part in (brightness.note, brightness.auto_button):
        assert brightness.rect().contains(QRect(part.mapTo(brightness, QPoint(0, 0)), part.size()))


def _layout_requests(widget) -> int:
    """How often *widget* is asked to lay out again over a short while, once it has settled."""
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QApplication

    class _Count(QObject):
        seen = 0

        def eventFilter(self, _obj, event):
            self.seen += event.type() == QEvent.LayoutRequest
            return False

    count = _Count()
    widget.installEventFilter(count)
    for _ in range(20):
        QApplication.processEvents()
    widget.removeEventFilter(count)
    return count.seen


def _tab_follows_sight(viewer) -> list[str]:
    """Walk the focus chain from the channel list and return the names it passes, having checked that they are every
    control on show, taken from the top line down and along each line."""
    from PySide6.QtCore import QPoint, Qt

    controls = {"channel": viewer._channel_dropdown, "source": viewer._source_dropdown, "slider": viewer._brightness.slider,
                "min": viewer._brightness.low, "max": viewer._brightness.high, "auto": viewer._brightness.auto_button,
                "segmentation": viewer._show_in_seg_btn, "track": viewer._show_track_btn}
    names = {w: n for n, w in controls.items()}
    reached, w = [], viewer._channel_dropdown
    for _ in range(300):
        if w in names:
            reached.append(names[w])
        w = w.nextInFocusChain()
        if w is viewer._channel_dropdown:
            break
    assert sorted(reached) == sorted(controls) and all(c.isVisibleTo(viewer) for c in controls.values()), reached
    assert all(c.focusPolicy() & Qt.TabFocus for c in controls.values())
    at = [controls[n].mapTo(viewer, QPoint(0, 0)) for n in reached]
    for a, b in zip(at, at[1:]):
        assert b.y() > a.y() + 4 or (abs(b.y() - a.y()) <= 4 and b.x() > a.x()), (reached, [p.toTuple() for p in at])
    return reached


def test_tab_takes_the_viewers_controls_in_the_order_they_are_seen(page, qapp):
    pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")
    _ctx, viewer, set_width = page
    viewer._jump_row.set_offered(viewer._show_track_btn, True)
    set_width(280)
    _settle(qapp)
    assert _tab_follows_sight(viewer)[-2:] == ["segmentation", "track"]
    # A label too long to share its line with the ⋯ takes a line under Show track: Tab goes with it, and back again.
    usual = viewer._show_in_seg_btn.text()
    for extra in range(1, 12):                                 # just too long, in whatever font this runs in
        viewer._show_in_seg_btn.setText(usual + " and" * extra)
        viewer._jump_row.fit()                                 # a new label alone asks the row for nothing
        _settle(qapp)
        if viewer._show_track_btn.isVisibleTo(viewer) and viewer._show_in_seg_btn.y() > viewer._show_track_btn.y():
            break
    assert viewer._show_in_seg_btn.y() > viewer._show_track_btn.y()
    assert _tab_follows_sight(viewer)[-2:] == ["track", "segmentation"]
    viewer._show_in_seg_btn.setText(usual)
    viewer._jump_row.fit()
    set_width(640)
    _settle(qapp)
    assert _tab_follows_sight(viewer)[-2:] == ["segmentation", "track"]


def test_show_track_is_in_sight_at_the_narrowest_inspector_beside_its_scroll_bar(page, qapp):
    pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")
    from PySide6.QtWidgets import QScrollArea

    _ctx, viewer, set_width = page
    viewer.window().resize(1400, 420)
    _settle(qapp)
    set_width(280)
    viewer._jump_row.set_offered(viewer._show_track_btn, True)
    _settle(qapp)
    area = viewer.parentWidget()
    while not isinstance(area, QScrollArea):
        area = area.parentWidget()
    assert area.verticalScrollBar().isVisible()
    assert viewer._show_track_btn.isVisibleTo(viewer) and viewer._show_in_seg_btn.isVisibleTo(viewer)
    assert viewer._jump_row.hidden_items() == [] and not _outside(viewer), _outside(viewer)
    # No side margin of the viewer's own: the tab's is the one margin.
    assert viewer._img_label.x() == 0 and viewer._img_label.width() == viewer.width()


def test_with_no_picture_there_is_no_brightness_to_read_or_set(qtbot, plate_ctx):
    viewer = _open(qtbot, plate_ctx, "A01", 2)
    boxes = (viewer._brightness.low, viewer._brightness.high, viewer._brightness.auto_button, viewer._brightness.slider)
    assert all(w.isEnabledTo(viewer) for w in boxes) and viewer._brightness.high.text()

    viewer._show_problem("The cell could not be loaded: the archive is unreadable.")
    assert viewer._brightness.sentence() == "Brightness: no image to read."
    assert viewer._brightness.low.text() == "" and viewer._brightness.high.text() == ""
    assert not any(w.isEnabledTo(viewer) for w in boxes)

    viewer.reload()                                            # while it loads: nothing to set, and no verdict yet
    assert viewer._img_label.text() == "Loading…" and viewer._brightness.sentence() == ""
    assert not any(w.isEnabledTo(viewer) for w in boxes)
    qtbot.waitUntil(lambda: viewer._img_label.text() != "Loading…", timeout=10000)
    assert all(w.isEnabledTo(viewer) for w in boxes) and viewer._brightness.high.text()


def _show_crop(viewer, qapp, rows, cols):
    """The viewer showing a checkerboard crop of this shape."""
    import numpy as np

    from review.data.cell_crop import CellCrops

    crop = (np.indices((rows, cols)).sum(axis=0) % 2) * 1000.0
    viewer._on_loaded(CellCrops(crops={"dapi": crop}))
    _settle(qapp)


@pytest.mark.parametrize("shape", [(60, 60), (40, 60), (90, 30), (3, 200)], ids=["square", "wide", "tall", "sliver"])
def test_the_pictures_box_takes_the_crops_shape(page, qapp, shape):
    _ctx, viewer, set_width = page
    set_width(360)
    _show_crop(viewer, qapp, *shape)
    label = viewer._img_label
    assert label.height() == _picture_height(viewer), (label.size(), shape)
    assert label.height() == {"(60, 60)": 300, "(40, 60)": round(label.width() * 40 / 60), "(90, 30)": 300,
                              "(3, 200)": 120}[str(shape)]
    _picture_fits(viewer)
    assert viewer._brightness.slider.mapTo(viewer, viewer._brightness.slider.rect().topLeft()).y() < label.geometry().bottom() + 80


@pytest.mark.parametrize("window_h", (420, 600, 640, 900))
def test_every_width_from_the_narrowest_up_and_back_settles(page, qapp, window_h):
    """A height that follows the width must not chase the tab's scroll bar: at each width the box is what that width
    gives, it was laid out a few times at most, and it stays so."""
    from PySide6.QtCore import QEvent, QObject

    _ctx, viewer, set_width = page
    viewer.window().resize(1400, window_h)
    _show_crop(viewer, qapp, 50, 60)

    class _Count(QObject):
        n = 0

        def eventFilter(self, obj, event):
            self.n += event.type() == QEvent.Resize
            return False

    count = _Count()
    viewer._img_label.installEventFilter(count)
    for width in [*range(280, 401), *range(399, 279, -1)]:
        count.n = 0
        set_width(width)
        assert count.n <= 4, (width, count.n)
        assert viewer._img_label.height() == _picture_height(viewer), (width, viewer._img_label.size())
        count.n = 0
        _settle(qapp)
        assert count.n == 0, width


def test_the_picture_is_drawn_at_the_screens_resolution_and_smoothly(page, qapp):
    _ctx, viewer, set_width = page
    label = viewer._img_label
    label.devicePixelRatioF = lambda: 2.0                       # a high-density screen
    set_width(360)
    _show_crop(viewer, qapp, 40, 40)
    picture = label.pixmap()
    assert picture.devicePixelRatio() == 2.0
    assert picture.width() == 2 * picture.deviceIndependentSize().width() == 2 * min(label.width(), label.height())
    _picture_fits(viewer)
    # Smoothly: between the checkerboard's two greys there are others, where nearest-pixel scaling keeps only the two.
    image = picture.toImage()
    greys = {image.pixelColor(x, image.height() // 2).red() for x in range(image.width())}
    assert len(greys) > 2, greys


@pytest.mark.parametrize("held", ("upright", "sideways", "duo"))
def test_on_a_phone_the_viewer_fits_the_controls_sheet_and_the_desk_again(held, qtbot, qapp, tmp_path):
    from PySide6.QtWidgets import QAbstractScrollArea, QWidget

    from core import phone_layout
    from review.core import inspector_service as svc
    from tests import _layout_checks as lc
    from tests._minimal_shell import build_page
    from tests._page_datasets import image_plate
    from tests._screens import DUO_UPRIGHT, PHONE_SIDEWAYS, PHONE_UPRIGHT, FakeScreen
    from tests._touch_sizes import touch_sizes
    from tests.test_a_spec_page_fits_once_its_row_is_pressed import _sideways_sheet
    from tests.test_nanowell_subset_fits_a_phone import _Sheet
    from ui import theme

    screen, window_size, sheet_size = {
        "upright": (PHONE_UPRIGHT, (432, 900), (432, 818)),
        "sideways": (PHONE_SIDEWAYS, (900, 432), _sideways_sheet()),
        "duo": (DUO_UPRIGHT, (514, 1250), (374, 1250)),
    }[held]
    phone_layout.set_on(True)
    try:
        with FakeScreen(screen):
            root = image_plate(tmp_path / "plate")
            ctx, window, _frame, bands = build_page(qtbot, "Scatter Plot", root / "out", size=window_size)
            ctx.state.dataset.data_dir = root / "out"
            ctx.state.dataset.in_dir = root / "in"
            window._h_pane.widget(0).hide()
            for band in bands:
                band.hide()
            window.setStyleSheet(theme.qss())
            sheet = _Sheet(qtbot, ctx, sheet_size)
            sheet.holder.setStyleSheet(theme.qss())
            svc.set_phone_host(ctx, sheet)
            viewer = _open(qtbot, ctx, "A01", 2)
            tops = (window, sheet.holder, svc.inspector(ctx))
            with touch_sizes(qapp, screen, [w for top in tops for w in (top, *top.findChildren(QWidget))]):
                sheet.holder.setStyleSheet(theme.qss())
                _settle(qapp)
                assert sheet.holder.isAncestorOf(viewer) and viewer.width() <= sheet_size[0]
                assert not _outside(viewer), _outside(viewer)
                _picture_fits(viewer)
                _brightness_stands_where_it_should(svc.inspector(ctx).tabSlot("detail"), viewer, held == "sideways")
                if in_this_build():          # a build without Tracking has no Show track to offer
                    viewer._jump_row.set_offered(viewer._show_track_btn, True)
                _settle(qapp)
                assert not _outside_shown(viewer), _outside_shown(viewer)
                seen = [b for b in _actions(viewer) if b.isVisibleTo(viewer)]
                assert viewer._show_in_seg_btn in seen
                if len(seen) == 2:
                    _tab_follows_sight(viewer)
                if in_this_build():
                    viewer._jump_row.set_offered(viewer._show_track_btn, False)
                assert not [a for a in sheet.holder.findChildren(QAbstractScrollArea)
                            if a.isVisibleTo(sheet.holder) and a.horizontalScrollBar().maximum() > 0]
                # A field at the touch type still shows its number, which a desk-pixel ceiling would cut.
                for edit in (viewer._brightness.low, viewer._brightness.high):
                    need = edit.fontMetrics().horizontalAdvance(edit.text())
                    assert edit.maximumWidth() == theme.desk_ceiling(theme.Metrics.num_field_w)
                    assert edit.width() >= need, (edit.width(), need, edit.text())
                findings = [f for check in (lc.clipped_text, lc.cut_off_controls, lc.small_touch_targets)
                            for f in check(sheet.holder)]
                assert not findings, "\n".join(f"{f.check}: {f.widget}: {f.detail}" for f in findings)
            # Back at the desk: the same viewer, docked beside the page again, at desk sizes.
            phone_layout.set_on(False)
            svc.set_phone_host(ctx, None)
            window._h_pane.widget(0).show()
            window.resize(1400, 900)
            window.setStyleSheet(theme.qss())
            assert _open(qtbot, ctx, "A01", 2) is viewer
            _settle(qapp)
    finally:
        phone_layout.set_on(False)
    _settle(qapp)
    assert viewer._brightness.parentWidget() is viewer              # the desk has the brightness under the picture again
    assert viewer._img_label.hold(None) == 0 and viewer._img_label._most == 300
    assert window.isAncestorOf(viewer) and not sheet.holder.isAncestorOf(viewer)
    assert viewer._brightness.low.maximumWidth() == theme.desk_ceiling(theme.Metrics.num_field_w)
    assert not _outside(viewer), _outside(viewer)
    _picture_fits(viewer)


def test_a_jump_button_the_narrow_inspector_has_no_room_for_is_in_the_rows_menu(page, qapp):
    """Show track is offered by the page: where it does not fit beside Show in Segmentation it goes into the row's ⋯,
    where it can still be pressed, and it comes back to the line when there is room."""
    from PySide6.QtWidgets import QPushButton

    _ctx, viewer, set_width = page
    other = QPushButton("A second jump button that is too long for this line")
    viewer._jump_row.add(other)
    set_width(280)
    assert viewer._jump_row.hidden_items() == [other]
    assert viewer._show_in_seg_btn.isVisibleTo(viewer) and viewer._jump_row.more.isVisibleTo(viewer)
    assert not _outside(viewer), _outside(viewer)
    set_width(640)
    assert viewer._jump_row.hidden_items() == [] and other.isVisibleTo(viewer)


@pytest.mark.parametrize("ending", ["done", "failed"])
def test_a_cell_that_finishes_loading_after_its_viewer_is_gone_is_dropped(qtbot, plate_ctx, monkeypatch, ending):
    import shiboken6

    import core.worker_bridge as bridge

    viewer = _open(qtbot, plate_ctx, "A01", 2)
    loaded, asked = viewer._crops, {}
    monkeypatch.setattr(bridge, "run_off_thread", lambda fn, **callbacks: asked.update(callbacks))
    viewer.reload()
    asked["on_failed"]("no file")                                      # while the viewer is there, an ending is shown
    assert "no file" in viewer._img_label.text()
    shiboken6.delete(viewer)
    asked[f"on_{ending}"]((loaded, {}) if ending == "done" else "no file")
