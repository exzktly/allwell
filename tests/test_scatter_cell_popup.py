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
    assert viewer._title_label.text() == "Cell · A01 · F001 · 0h · #2"
    crops = viewer._crops
    assert not crops.problem
    gfp = crops.crops[next(c for c in crops.crops if c.lower() == "gfp")]
    # Nucleus 2 is rows 36:54, cols 30:50 of a 64-pixel field, padded and clipped.
    assert gfp.shape == (min(64, 54 + CELL_PAD_PX) - (36 - CELL_PAD_PX),
                         min(64, 50 + CELL_PAD_PX) - (30 - CELL_PAD_PX))
    assert gfp.max() == 900.0
    assert not viewer._img_label.pixmap().isNull()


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
    from review.data.cell_crop import display_window

    viewer = _open(qtbot, plate_ctx, "A01", 2)
    viewer._channel_dropdown.setCurrentText(next(c for c in viewer._crops.crops if c.lower() == "gfp"))
    channel = viewer._channel_dropdown.currentText()
    # No shared window yet: the crop's own percentile window, said so.
    auto, _ = display_window(viewer._crops.crops[channel], None)
    assert viewer._lut_max_edit.text() == f"{auto[1]:.1f}"
    assert viewer._window_note.text().startswith("Brightness: automatic for this cell")

    viewer._lut_min_edit.setText("0")
    viewer._lut_max_edit.setText("2000")
    viewer._on_lut_typed()
    assert plate_ctx.state.image_view.get_lut(channel) == (0.0, 2000.0)
    assert viewer._window_note.text().startswith(f"Brightness: the shared {channel} window")

    viewer._auto_lut()
    assert plate_ctx.state.image_view.get_lut(channel) is None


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

    from review.features.scatter import cell_viewer_view as mod

    assert not hasattr(mod.ScatterCellViewer, "_debug")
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
    assert first._title_label.text() == "Cell · A01 · F001 · 0h · #2"
    assert surf.depth(window) == 0, surf.describe(surf.open_transients(window))

    second = _open(qtbot, ctx, "A01", 1)
    assert second is first, "a second viewer was built instead of updating the first"
    assert insp.tabWidget("detail") is first
    assert first._title_label.text() == "Cell · A01 · F001 · 0h · #1"

    first._close_dock()
    assert insp.tabWidget("detail") is None and not svc.is_open(ctx)

    leaf = {"name": "Scatter Plot"}
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: leaf["name"])

    def visit(name):
        leaf["name"] = name
        svc.sync(ctx)

    visit("Scatter Plot")
    _open(qtbot, ctx, "A01", 2)
    visit("Line Graphs")                                    # the viewer closed while its page is off screen
    first._close_dock()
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
    viewer._channel_dropdown.setCurrentText(next(c for c in viewer._crops.crops if c.lower() == "gfp"))
    channel = viewer._channel_dropdown.currentText()
    slider = viewer._lut_slider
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
    from review.features.scatter import cell_viewer_view as V
    drawn = []
    real = V.grey_with_outline
    monkeypatch.setattr(V, "grey_with_outline",
                        lambda crop, window, outline, ink: drawn.append(tuple(window)) or real(crop, window, outline, ink))
    qtbot.mousePress(slider, Qt.LeftButton, pos=QPoint(round(right), y))
    qtbot.mouseMove(slider, QPoint(round(left + 0.7 * (right - left)), y))
    dragged = slider.values()
    assert dragged[1] < float(crop.max()), dragged                         # the high handle really moved
    assert plate_ctx.state.image_view.get_lut(channel) is None            # nothing shared while dragging
    assert viewer._lut_max_edit.text() == f"{dragged[1]:.1f}"
    assert drawn and drawn[-1] == dragged                                  # the cell was redrawn with the drag
    qtbot.mouseRelease(slider, Qt.LeftButton, pos=QPoint(round(left + 0.7 * (right - left)), y))
    assert plate_ctx.state.image_view.get_lut(channel) == dragged
    assert viewer._window_note.text().startswith(f"Brightness: the shared {channel} window")
