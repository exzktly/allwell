"""Row U26: the editor's strip is three square pictures and nothing else (the key is the inspector's, row U47), and a 280 px column on the
right that a cell inspector is added to. Driven through the real editor (``Page`` builds the dialog the way the app does)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QLabel, QWidget

from review.features.tracking import editor_layout_view as lv
from review.features.tracking import strip_compute as sc
from ui import theme
from tests.test_tracking_editor_tools import TP, Page, clean_memo, desk  # noqa: F401 — fixtures

pytest.importorskip("tifffile")


@pytest.fixture
def page(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    page.editor.show()
    qtbot.waitUntil(lambda: page.editor.pane(sc.NEXT).timepoint() == TP[1], timeout=10000)
    return page


def test_the_inspector_fills_the_reserved_column_at_its_own_width_and_the_column_follows_what_it_holds(page):
    editor = page.editor
    column = editor.findChild(lv.InspectorColumn, lv.INSPECTOR_COLUMN_NAME)
    assert column is editor.inspector_slot().parent() and editor.cell_inspector.parent() is editor.inspector_slot()
    assert column.isVisibleTo(editor) and column.width() == theme.Metrics.cell_inspector_w + theme.Spacing.sm   # the inspector and its fold handle
    column.set_wanted(False)
    assert not column.isVisibleTo(editor)
    column.set_wanted(True)
    editor.inspector_slot().layout().removeWidget(editor.cell_inspector)
    editor.cell_inspector.setParent(None)                                        # an empty slot hides the column
    assert not column.isVisibleTo(editor)
    holder = QLabel("another widget", editor.inspector_slot())
    editor.inspector_slot().layout().addWidget(holder)
    assert column.isVisibleTo(editor)


def test_the_strip_holds_only_the_three_pictures_centred_in_its_height_and_no_legend(page):
    strip = page.editor.strip()
    children = [w for w in strip.findChildren(QWidget, options=Qt.FindDirectChildrenOnly) if w.isVisibleTo(strip)]
    assert sorted(children, key=lambda w: w.x()) == [page.editor.pane(sc.PREVIOUS), page.editor._middle, page.editor.pane(sc.NEXT)]
    assert page.editor.legend().parent() is not strip and not strip.isAncestorOf(page.editor.legend())
    for part in children:                                                       # each on the strip's centre line, to a pixel
        middle = part.y() + part.height() / 2                                   # QRect.center() rounds down half a pixel more
        assert abs(middle - strip.height() / 2) <= 1, (part.objectName(), middle, strip.height())


def test_the_strip_gives_each_picture_the_shape_of_the_image(page):
    strip = page.editor.strip()
    strip.set_aspect(2.0)                                                       # a wide image: the panes are wider than tall
    view = page.canvas
    assert view.width() > view.height() * 1.8
    strip.set_aspect(1.0)
    assert abs(view.width() - view.height()) <= 4


def test_the_cells_view_fills_the_tracking_page_s_view_area(page):
    """The editor is the Cells tab's body, laid out in the page's stack: it fills the host the stack shows, edge to edge, and
    is no window of its own."""
    from review.features.tracking import cells_view

    host = page.ctx.widgets.get(cells_view.HOST_KEY)
    assert page.editor.parent() is host and not page.editor.isWindow()
    assert page.ctx.widgets.get("_tr_card_scroll").parentWidget().currentWidget() is host
    page.qtbot.waitUntil(lambda: page.editor.geometry() == host.rect(), timeout=5000)


def test_a_caption_that_grows_a_line_with_a_pending_link_is_shown_whole_above_its_picture(page):
    from PySide6.QtCore import Qt

    from tests.test_tracking_editor_links import at_strip
    from tests.test_tracking_editor_proposals import click_cell, click_in_pane
    from tests.test_tracking_editor_strip import said

    at_strip(page, 4)
    page.tool("Link")
    click_cell(page, 4, 3)
    click_in_pane(page, sc.PREVIOUS, 3, 1)                                      # "parent 2 -> 1 (pending)" wraps in a narrow pane
    pane = page.editor.pane(sc.PREVIOUS)
    caption = pane._caption
    assert said(pane) == f"Previous · {TP[3]} · parent 2 → 1 (pending)"
    assert caption.height() >= caption.heightForWidth(caption.width())          # every line has room
    from PySide6.QtCore import QPoint

    caption_bottom = caption.mapTo(pane, QPoint(0, caption.height())).y()
    assert caption_bottom <= pane.view().mapTo(pane, QPoint(0, 0)).y()          # and none runs onto the picture
    page.key(Qt.Key_Escape)


def test_the_body_runs_the_inspector_full_height_and_puts_the_band_and_bar_in_the_strip_s_column():
    """Rows U39 and U68, worked by hand on a 1000 x 600 body (the column 280 + its 8 px handle, bar 23, band 96, the band's
    handle 8, gap 4). Below the strip: 23 + 4 + 96 + 8 = 131, so the strip is 600 - 131 - 4 = 465 tall; the column is the
    body's full 600; the band, its handle and the bar are the strip's 712."""
    common = dict(bar_h=23, gap_y=4, handle_h=8)
    opened = lv.body_rects(1000, 600, column_w=288, band_h=96, **common)
    assert opened == lv.BodyRects(strip=(0, 0, 712, 465), column=(712, 0, 288, 600), band=(0, 477, 712, 96),
                                  bar=(0, 577, 712, 23), handle=(0, 469, 712, 8))
    # the inspector folded to its 8 px handle: the strip's column, band and bar with it, takes the width
    folded = lv.body_rects(1000, 600, column_w=8, band_h=96, **common)
    assert folded == lv.BodyRects(strip=(0, 0, 992, 465), column=(992, 0, 8, 600), band=(0, 477, 992, 96),
                                  bar=(0, 577, 992, 23), handle=(0, 469, 992, 8))
    # the band folded: its handle stays over the bar, 23 + 4 + 8 = 35 below the strip
    shut = lv.body_rects(1000, 600, column_w=288, band_h=0, **common)
    assert shut == lv.BodyRects(strip=(0, 0, 712, 561), column=(712, 0, 288, 600), band=None, bar=(0, 577, 712, 23),
                                handle=(0, 565, 712, 8))


def test_the_columns_fold_handle_names_the_panel_cell_details(page):
    """The panel is titled *Cell details* to the user (Q206): Review's per-cell 3-D view is the *Cell Inspector*."""
    column = page.editor.findChild(lv.InspectorColumn, lv.INSPECTOR_COLUMN_NAME)
    handle = column.handle
    handle.set_open(True)
    assert handle.toolTip() == "Fold the Cell details panel to the right."
    handle.set_open(False)
    assert handle.toolTip() == "Open the Cell details panel."
