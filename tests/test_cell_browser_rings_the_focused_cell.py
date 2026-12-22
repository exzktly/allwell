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


def _composed_tile(kind: str):
    """A *Planes strip* or *Side view* tile's content (``tiles_compute``), the tiles drawn in place of the Centre plane thumbnail."""
    from review.domain import side_views as sv
    from review.features.image_browser.cell_browser.tiles_compute import SideTile, StripTile

    if kind == "strip":
        return StripTile("A01 · f1 · cell 3 · planes 1–3", ())
    rgb = np.zeros((8, 8, 3), np.uint8)
    return SideTile(rgb, np.zeros((4, 8, 3), np.uint8), sv.StretchPlan(1.0, 1, False, None), ())


@pytest.mark.parametrize("kind", ["strip", "side"])
def test_a_planes_strip_or_side_view_tile_is_ringed_when_its_cell_is_focused_and_when_it_lands(qtbot, kind):
    """Q172 holds in every *Tiles show* mode. Wrong implementations: a ring that looks only for the Centre plane thumbnail (the
    Planes strip and Side view tiles are other widgets), or a composed tile that is not ringed when it lands on a focused cell."""
    from review.core.cell_focus import focus_cell, set_focused_cell
    from review.features.image_browser.cell_browser.tiles_view import SideTileWidget, StripTileWidget

    widget = StripTileWidget if kind == "strip" else SideTileWidget
    ctx, _window, _frame, _bands = build_page(qtbot, "Cell Browser")
    gen = ctx.runtime.cell_browser.gen or 0
    for i, d in enumerate([_desc("A01", "1", "0", 3), _desc("A01", "2", "0", 3)]):
        controller.on_cell_ready(ctx, {"gen": gen, "index": i, "rgb": None, "desc": d, "tile": _composed_tile(kind)})
    host = ctx.runtime.cell_browser.grid.parentWidget()
    tiles = {(t.desc.well, t.desc.fov): t for t in host.findChildren(widget)}
    assert len(tiles) == 2 and not any(t.property("focused") for t in tiles.values())

    focus_cell(ctx, "A01", "2", "0", 3)                 # what the 3-D view's click calls
    assert [k for k, t in tiles.items() if t.property("focused")] == [("A01", "2")]
    set_focused_cell(ctx, None)
    assert not any(t.property("focused") for t in tiles.values())

    focus_cell(ctx, "B02", "1", "12", 5)
    controller.on_cell_ready(ctx, {"gen": gen, "index": 2, "rgb": None, "desc": _desc("B02", "1", "12", 5),
                                   "tile": _composed_tile(kind)})
    landed = [t for t in host.findChildren(widget) if t.desc.well == "B02"]
    assert len(landed) == 1 and landed[0].property("focused") is True


def _pictured_tile(kind: str):
    """A *Planes strip* or *Side view* tile with real pictures in it: a side tile's XY crop and XZ cut fill it edge to edge, so a ring
    the style sheet draws first is covered by them unless the tile paints it again over its pictures."""
    from review.domain import side_views as sv
    from review.features.image_browser.cell_browser.tiles_compute import OCCUPIED, SideTile, StripSquare, StripTile

    grey = lambda h, w: np.full((h, w, 3), 30, np.uint8)  # noqa: E731
    if kind == "strip":
        squares = tuple(StripSquare(grey(20, 20), n, OCCUPIED, n == 2) for n in (1, 2, 3))
        return StripTile("A01 · f1 · cell 3 · planes 1–3", squares)
    return SideTile(grey(40, 40), grey(10, 40), sv.StretchPlan(1.0, 1, False, None), ())


@pytest.mark.parametrize("kind", ["strip", "side"])
def test_a_planes_strip_or_side_view_tile_shows_the_ring_in_its_own_pixels(qtbot, kind):
    """The ring is read off the tile's pixels in every *Tiles show* mode, not off the ``focused`` property. Wrong implementation:
    the property set and the style sheet's border drawn, then painted over by the tile's pictures (a *Side view* tile's XY crop
    and XZ cut fill it from edge to edge), so the user sees no ring at all."""
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication

    from review.core.cell_focus import focus_cell
    from review.features.image_browser.cell_browser.tiles_view import SideTileWidget, StripTileWidget
    from ui import theme

    widget = StripTileWidget if kind == "strip" else SideTileWidget
    app = QApplication.instance()
    sheet = app.styleSheet()
    app.setStyleSheet(theme.qss())                     # the app's own sheet, as the running app applies it
    try:
        ctx, _window, _frame, _bands = build_page(qtbot, "Cell Browser")
        controller.on_cell_ready(ctx, {"gen": ctx.runtime.cell_browser.gen or 0, "index": 0, "rgb": None,
                                       "desc": _desc("A01", "1", "0", 3), "tile": _pictured_tile(kind)})
        tile = ctx.runtime.cell_browser.grid.parentWidget().findChildren(widget)[0]
        tile.show()
        accent = QColor(theme.Colors.accent).name()

        def edges() -> dict:
            image = tile.grab().toImage()
            w, h = image.width(), image.height()
            points = {"left": (0, h // 4), "top": (w // 2, 0), "right": (w - 1, h // 4), "bottom": (w // 2, h - 1)}
            return {side: image.pixelColor(x, y).name() for side, (x, y) in points.items()}

        assert accent not in edges().values(), "an unfocused tile carries no ring"
        focus_cell(ctx, "A01", "1", "0", 3)
        assert edges() == dict.fromkeys(("left", "top", "right", "bottom"), accent)
        focus_cell(ctx, "A01", "1", "0", 4)
        assert accent not in edges().values(), "the ring goes when the focus moves to another cell"
    finally:
        app.setStyleSheet(sheet)
