"""Row U23: outlines are hard-edged when zoomed in, ghost dashes are measured in screen pixels, a pick is a ring outside the
cell, and an id is a pill at the cell's top right. Every assertion reads what the view *draws* (the rendered viewport), because
the pixel arrays behind it are the same before and after the change.

J13's tracked dataset in field 001 (see ``tests/test_tracking_editor_overlays.py``): at index 4 (``02h00m``) cell 3 is a 5 x 5
square at rows 18 to 22 and columns 10 to 14, cell 4 at rows 28 to 32 and columns 10 to 14, and cell 9 of the frame before
(rows and columns 42 to 46) is a lost cell, a ghost. The 64 x 64 frame is shown at several screen pixels per image pixel, so
every outline pixel is magnified.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, Qt

from review.features.tracking import editor_items_view as items
from review.features.tracking import strip_compute as sc
from tests.test_tracking_editor_overlays import _ready
from tests.test_tracking_editor_strip import hover
from tests.test_tracking_editor_tools import TP, Page, clean_memo, desk, page  # noqa: F401 — fixtures
from ui import theme

pytest.importorskip("tifffile")

WARN = theme.Colors.warn.upper()
ACCENT = theme.Colors.accent.upper()


def _row(page, label: int, before: int = 12, after: int = 30) -> list[str]:
    """The rendered colours along the horizontal line through the middle of cell *label*, from *before* screen pixels left of
    its left edge to *after* pixels right of it."""
    x, y, _top = page.screen_edge(label)
    image = page.rendered()
    return [image.pixelColor(x + dx, y).name().upper() for dx in range(-before, after)]


def test_a_zoomed_in_outline_has_hard_edges_with_nothing_between_the_picture_and_the_ink(page):
    _ready(page)
    assert page.canvas.transform().m11() >= 4              # the whole 64 px frame in a view several times larger
    ink = theme.Colors.track_division.upper()
    row = _row(page, 4)                                     # cell 4, a daughter where she appears: the division ink
    assert ink in row
    known = {row[0], ink, "#FFFFFF", "#000000"}             # the dark ground, the ink, the cell's own bright inside
    between = [colour for colour in row if colour not in known]
    assert len(between) <= 2, f"{len(between)} pixels of the edge are neither ground, ink nor cell: {between}"
    assert len(set(row)) <= 4, set(row)                     # smooth scaling gives a ramp of dozens of colours


def test_a_zoomed_out_picture_is_still_smooth_so_a_thin_line_survives(page):
    _ready(page)
    items.set_sampling(page.editor._sampled, 0.3)
    assert {item.transformationMode() for item in page.editor._sampled} == {Qt.SmoothTransformation}
    items.set_sampling(page.editor._sampled, 4.0)
    assert {item.transformationMode() for item in page.editor._sampled} == {Qt.FastTransformation}
    page.canvas.zoom_by(-12)                                # far enough out that the frame is smaller than itself: below 1:1
    assert page.canvas.transform().m11() < 1
    assert {item.transformationMode() for item in page.editor._sampled} == {Qt.SmoothTransformation}


def _dash_runs(page, zoom_notches: float) -> list[int]:
    """The lengths, in screen pixels, of the runs of the warning ink along the ghost of cell 9's left edge after zooming by
    *zoom_notches* about the ghost."""
    page.canvas.centerOn(QPointF(44.5, 44.5))
    if zoom_notches:
        page.canvas.zoom_by(zoom_notches, about_centre=True)
    x, _middle, top = page.screen_edge(9, 3)                # the ghost is cell 9 of the frame before (index 3)
    bottom = page.canvas.mapFromScene(QPointF(42.0, 47.0)).y()
    image = page.rendered()
    runs, run = [], 0
    for y in range(top - 3, bottom + 3):
        lit = WARN in (image.pixelColor(x - 1, y).name().upper(), image.pixelColor(x, y).name().upper())
        if lit:
            run += 1
        elif run:
            runs.append(run)
            run = 0
    return runs + ([run] if run else [])


def test_a_ghost_s_dashes_are_the_same_length_on_screen_at_every_zoom(page):
    _ready(page)
    assert page.editor.ghost_labels() == [9]
    near = _dash_runs(page, 0)
    far = _dash_runs(page, 3)                               # about twice as large again
    # Interior runs (the first and last may be clipped by the edge of the cell's outline): dashes of one length, gaps between.
    inner_near, inner_far = near[1:-1] or near, far[1:-1] or far
    assert len(near) >= 2 and len(far) >= 2, (near, far)
    assert max(inner_near) - min(inner_near) <= 1 and max(inner_far) - min(inner_far) <= 1
    assert abs(inner_near[0] - inner_far[0]) <= 1, f"a dash was {inner_near[0]} px and then {inner_far[0]} px: it scales with the zoom"
    assert 4 <= inner_near[0] <= 12                         # a pen dash, not a label pixel (which is about 8 to 16 px here)


def test_the_pen_that_dashes_a_ghost_is_cosmetic_and_dashed():
    from PySide6.QtCore import Qt

    from review.features.tracking.editor_items_view import DashedOutline

    item = DashedOutline(WARN, 1.0)
    assert item.pen().isCosmetic() and item.pen().style() == Qt.DashLine and item.pen().color().name().upper() == WARN


def test_a_picked_cell_is_ringed_outside_its_edge_and_its_own_pixels_are_left_alone(page):
    _ready(page)
    page.tool("Link")
    page.cell(20, 12)
    assert page.tools.link_child == ("001", TP[4], 3)
    assert page.ring_colour(3) == ACCENT                    # two screen pixels outside the left edge
    x, y, _top = page.screen_edge(3)
    inside = page.rendered().pixelColor(x + 2, y).name().upper()
    assert inside != ACCENT                                 # the first pixels of the cell are its outline ink, not a fill
    page.canvas.zoom_by(3, about_centre=True)
    page.canvas.centerOn(QPointF(12.5, 20.5))
    assert page.ring_colour(3) == ACCENT                    # the same distance away at another zoom, not a label pixel away
    assert page.ring_colour(3, outside=5) != ACCENT


def test_an_id_is_a_pill_beside_its_cell_edged_in_the_cell_s_ink(page):
    _ready(page)
    editor = page.editor
    pill = editor._texts[3]                                 # cell 3 at 02h00m: rows 18 to 22, columns 10 to 14
    scale = page.canvas.transform().m11()
    # beside the cell, not over it (row U73): its top-left a screen pixel right of the box's right edge, level with its top
    assert pill.pos().x() == pytest.approx(15.0 + items.PILL_GAP / scale) and pill.pos().y() == pytest.approx(18.0)
    assert pill.isVisible() and pill.rect().left() == 0 and pill.rect().top() == 0
    assert pill.text() == "3" and editor.id_ink(3) == theme.Colors.track_division.upper()     # a daughter, where she appears
    assert pill.brush().color().name().upper() == theme.Colors.ink_dark.upper()
    (text,) = pill.childItems()
    assert text.brush().color().name().upper() == theme.Colors.text_primary.upper()
    editor.set_colour_by_track(True)
    assert editor.id_ink(3) == theme.Colors.trace[6].upper() and text.brush().color().name().upper() == theme.Colors.text_primary.upper()


def test_the_rubber_band_never_starts_inside_the_cell_it_leaves(page):
    _ready(page)
    page.tool("Link")
    page.cell(20, 12)
    hover(page, 40, 40)
    view = page.editor.pane(sc.PREVIOUS).view()
    from tests.test_tracking_editor_overlays import pane_move

    pane_move(page, sc.PREVIOUS, 24, 12)
    start, _end = page.editor.rubber_line()
    top_left = page.canvas.viewport().mapTo(page.editor, page.canvas.mapFromScene(QPointF(10.0, 18.0)))
    bottom_right = page.canvas.viewport().mapTo(page.editor, page.canvas.mapFromScene(QPointF(15.0, 23.0)))
    on_edge = min(abs(start.x() - top_left.x()), abs(start.x() - bottom_right.x()), abs(start.y() - top_left.y()), abs(start.y() - bottom_right.y())) <= 1
    assert on_edge and top_left.x() - 1 <= start.x() <= bottom_right.x() + 1 and top_left.y() - 1 <= start.y() <= bottom_right.y() + 1
    assert view is not None
