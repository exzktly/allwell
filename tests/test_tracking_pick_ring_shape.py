"""Row U85: the editor's accent rings (the pinned cell, the cells a tool picked, a relative ringed in a side frame) are told
from a link-state outline by their shape, not by their colour alone.

The pick accent and the violet of *No parent, no daughter* are CIEDE2000 1.4 apart under deuteranopia (blue theme) and 4.5
(grey theme), and no violet clears 18 from them while keeping the other bars (the row's search). So a ring is a *double*
line (``editor_items_view.RingItem``) and a state outline is one band; this file measures both on what the canvas shows,
with colour ignored: the pixels an item changes are found by grabbing the viewport with the item shown and hidden, and a
scan outward from the cell's left edge counts the separate runs of changed pixels. That is the reason the ink guard
(``tests/test_tracking_link_inks_are_colour_blind_safe.py``) may exempt the violet from the pick accents.

J13's tracked dataset at index 4 (``02h00m``): cell 3 is rows 18-22, columns 10-14 and has parent 2 in the previous pane.
"""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import QPointF

from review.features.tracking import strip_compute as sc
from tests.test_tracking_editor_overlays import _ready
from tests.test_tracking_editor_strip import hover, pane_at
from tests.test_tracking_editor_tools import size_editor, TP, Page, clean_memo  # noqa: F401 — fixtures

pytest.importorskip("tifffile")

#: Screen pixels scanned outward from the cell's left edge: past both lines of a ring at any zoom the tests use.
SCAN = 14


@pytest.fixture
def page(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    size_editor(page.editor, 1368, 855)
    _ready(page)
    return page


def _grab(view) -> np.ndarray:
    image = view.viewport().grab().toImage().convertToFormat(view.viewport().grab().toImage().Format.Format_RGB32)
    width, height = image.width(), image.height()
    return np.frombuffer(image.constBits(), np.uint8, image.bytesPerLine() * height).reshape(height, -1)[:, :width * 4].copy()


def _runs(view, item, mask: np.ndarray, label: int, qapp) -> list[int]:
    """The lengths of the separate runs of screen pixels that *item* changes on the scan line leftward from cell *label*'s
    left edge at mid-height, nearest first: colour ignored, only whether a pixel differs with the item shown and hidden."""
    rows, cols = np.nonzero(mask == label)
    edge = view.mapFromScene(QPointF(float(cols.min()), float(rows.mean()) + 0.5))
    item.setVisible(True)
    qapp.processEvents()
    shown = _grab(view)
    item.setVisible(False)
    qapp.processEvents()
    hidden = _grab(view)
    item.setVisible(True)
    qapp.processEvents()
    y = edge.y()
    xs = range(edge.x() + 1, edge.x() - SCAN, -1)                      # from just inside the edge outward
    changed = [bool(np.any(shown[y, 4 * x:4 * x + 3] != hidden[y, 4 * x:4 * x + 3])) for x in xs]
    runs, n = [], 0
    for c in changed:
        if c:
            n += 1
        elif n:
            runs.append(n)
            n = 0
    if n:
        runs.append(n)
    return runs


def test_the_pinned_cell_s_ring_is_two_lines_and_its_state_outline_is_one(page, qapp):
    editor = page.editor
    page.cell(20, 12)                                                  # pins cell 3
    assert editor.focus_label() == 3
    mask = editor.mask()
    ring = _runs(editor.canvas(), editor._focus_ring, mask, 3, qapp)
    outline = _runs(editor.canvas(), editor._outlines, mask, 3, qapp)
    assert len(ring) == 2, ring
    assert len(outline) == 1, outline


def test_the_cells_a_tool_picked_are_ringed_with_two_lines(page, qapp):
    page.tool("Merge")
    page.cell(20, 12)                                                  # Merge picks cell 3
    tools = page.editor.tools()
    assert not tools.picked_ring_is_empty()
    page.editor._focus_ring.setVisible(False)        # the strip reads the picked cell too; its own ring would hide this one
    assert len(_runs(page.editor.canvas(), tools._pick_ring, page.editor.mask(), 3, qapp)) == 2


def test_a_relative_ringed_in_a_side_frame_is_ringed_with_two_lines(page, qapp):
    pane_at(page, sc.PREVIOUS, TP[3])
    hover(page, 20, 12)                                                # cell 3's parent 2 is ringed before
    pane = page.editor.pane(sc.PREVIOUS)
    assert not pane.ring().is_empty()
    assert len(_runs(pane.view(), pane.ring(), pane.mask(), 2, qapp)) == 2
