"""The Cell Browser rings the focused cell's tile, however the cell was focused (Q173: the 3-D view, a plot or Segmentation), so a
cell picked in the 3-D view is marked here too. Through the page's real builder; the tiles arrive as the worker delivers them."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6")

from review.features.image_browser.cell_browser import controller
from review.features.image_browser.cell_browser.collect import CellDescriptor
from tests._minimal_shell import build_page


def _desc(well, fov, tp, nid, spot=None):
    return CellDescriptor(well, fov, tp, float(tp), "f.tif", str(nid), 0, None, None, spot)


def _thumbs(ctx):
    host = ctx.runtime.cell_browser.grid.parentWidget()
    return {(t.desc.well, t.desc.fov, t.desc.tp_token, t.desc.nucleus_id): t for t in host.findChildren(controller._CellThumb)}


def test_focusing_a_cell_anywhere_rings_its_tile_and_only_its_tile(qtbot):
    from review.core.cell_focus import focus_cell, set_focused_cell

    ctx, _window, _frame, _bands = build_page(qtbot, "Cell Browser")
    gen = ctx.runtime.cell_browser.gen or 0
    rgb = np.zeros((8, 8, 3), np.uint8)
    # Same nucleus id in two fields, and a tile with a caption (nested in a container): a ring by id alone would mark two.
    for i, d in enumerate([_desc("A01", "1", "0", 3), _desc("A01", "2", "0", 3), _desc("B02", "1", "12", 5, spot=4)]):
        controller.on_cell_ready(ctx, {"gen": gen, "index": i, "rgb": rgb, "desc": d})
    thumbs = _thumbs(ctx)
    assert len(thumbs) == 3 and not any(t.property("focused") for t in thumbs.values())

    focus_cell(ctx, "A01", "2", "0", 3)               # what the 3-D view's click calls
    assert [k for k, t in thumbs.items() if t.property("focused")] == [("A01", "2", "0", "3")]
    focus_cell(ctx, "B02", "1", "12", 5)
    assert [k for k, t in thumbs.items() if t.property("focused")] == [("B02", "1", "12", "5")]
    set_focused_cell(ctx, None)
    assert not any(t.property("focused") for t in thumbs.values())


def test_a_tile_made_after_the_focus_arrives_ringed(qtbot):
    from review.core.cell_focus import focus_cell

    ctx, _window, _frame, _bands = build_page(qtbot, "Cell Browser")
    focus_cell(ctx, "A01", "1", "0", 3)
    controller.on_cell_ready(ctx, {"gen": ctx.runtime.cell_browser.gen or 0, "index": 0, "rgb": None,
                                   "desc": _desc("A01", "1", "0", 3)})
    assert _thumbs(ctx)[("A01", "1", "0", "3")].property("focused") is True


def test_the_ring_is_drawn_in_the_accent_on_the_tile_itself(qtbot):
    """Read the tile's own pixels: its edge is the theme's accent while it is the focused cell, and not once another cell is.
    Wrong implementations: the ``focused`` property set but no rule drawing it, a rule in another colour, or a tile never
    re-polished so the ring stays after the focus has moved on."""
    from PySide6.QtGui import QColor

    from review.core.cell_focus import focus_cell
    from ui import theme

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    sheet = app.styleSheet()
    app.setStyleSheet(theme.qss())                     # the app's own sheet, as the running app applies it
    ctx, _window, _frame, _bands = build_page(qtbot, "Cell Browser")
    gen = ctx.runtime.cell_browser.gen or 0
    controller.on_cell_ready(ctx, {"gen": gen, "index": 0, "rgb": np.zeros((24, 24, 3), np.uint8),
                                   "desc": _desc("A01", "1", "0", 3)})
    tile = _thumbs(ctx)[("A01", "1", "0", "3")]
    tile.show()

    def edge() -> str:
        image = tile.grab().toImage()
        return image.pixelColor(0, image.height() // 2).name()

    accent = QColor(theme.Colors.accent).name()
    try:
        assert edge() != accent, "an unfocused tile carries no ring"
        focus_cell(ctx, "A01", "1", "0", 3)
        assert edge() == accent
        focus_cell(ctx, "A01", "1", "0", 4)
        assert edge() != accent, "the ring goes when the focus moves to another cell"
    finally:
        app.setStyleSheet(sheet)
