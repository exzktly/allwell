"""Row U25: the picture is shown on the canvas color, not on a button's fill, and has a one-pixel edge of its own.

Read from the rendered viewports of the real editor (J13, field 001): zoomed out so there is ground all round the 64 x 64 frame.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, Qt

from review.features.tracking import strip_compute as sc
from tests.test_tracking_editor_overlays import _ready
from tests.test_tracking_editor_tools import Page, clean_memo, desk, page  # noqa: F401 — fixtures
from ui import theme

pytest.importorskip("tifffile")

CANVAS = theme.Colors.canvas.upper()
HAIRLINE = theme.Colors.hairline.upper()


def _ground_and_edge(view, width: int, height: int):
    image = view.viewport().grab().toImage()
    ground = image.pixelColor(2, 2).name().upper()                      # the viewport's corner: outside the picture once zoomed out
    left = view.mapFromScene(QPointF(0.0, height / 2.0))
    edge = {image.pixelColor(left.x() + dx, left.y()).name().upper() for dx in (-1, 0)}
    return ground, edge


def test_the_ground_round_the_middle_frame_is_the_canvas_and_the_picture_has_a_hairline_edge(page):
    _ready(page)
    page.canvas.zoom_by(-4, about_centre=True)
    page.canvas.centerOn(QPointF(32.0, 32.0))
    ground, edge = _ground_and_edge(page.canvas, 64, 64)
    assert ground == CANVAS != theme.Colors.control.upper()
    assert HAIRLINE in edge


def test_the_neighbouring_panes_have_the_same_ground_and_edge(page):
    _ready(page)
    pane = page.editor.pane(sc.PREVIOUS).view()
    pane.fitInView(pane.sceneRect(), Qt.KeepAspectRatio)                # the whole field (row U71 draws it larger)
    pane.scale(0.5, 0.5)                                                # and smaller, to show ground
    ground, edge = _ground_and_edge(pane, 64, 64)
    assert ground == CANVAS and HAIRLINE in edge
