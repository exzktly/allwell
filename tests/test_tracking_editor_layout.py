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


def test_the_window_is_nine_tenths_and_more_of_a_desk_screen(qtbot, tmp_path):
    from tests._screens import FakeScreen

    with FakeScreen(QRect(0, 0, 1440, 900)):
        page = Page(qtbot, tmp_path)
        page.editor.show()
        assert page.editor.height() >= 0.9 * 900 - 1


def test_a_caption_that_grows_a_line_with_a_pending_link_is_shown_whole_above_its_picture(page):
    from PySide6.QtCore import Qt

    from tests.test_tracking_editor_links import at_strip
    from tests.test_tracking_editor_proposals import click_cell, click_in_pane

    at_strip(page, 4)
    page.tool("Link")
    click_cell(page, 4, 3)
    click_in_pane(page, sc.PREVIOUS, 3, 1)                                      # "parent 2 -> 1 (pending)" wraps in a narrow pane
    pane = page.editor.pane(sc.PREVIOUS)
    caption = pane._caption
    assert caption.text() == f"Previous · {TP[3]} · parent 2 → 1 (pending)"
    assert caption.height() >= caption.heightForWidth(caption.width())          # every line has room
    from PySide6.QtCore import QPoint

    caption_bottom = caption.mapTo(pane, QPoint(0, caption.height())).y()
    assert caption_bottom <= pane.view().mapTo(pane, QPoint(0, 0)).y()          # and none runs onto the picture
    page.key(Qt.Key_Escape)


def test_the_body_puts_the_band_and_bar_in_the_strip_s_column_and_the_jumps_in_the_inspector_s_width():
    """Rows U39 and U66, worked by hand on a 1000 x 600 body (bar 23, band 96, jumps 68, gaps 8 and 4). Under the inspector the
    jumps take the band's and the bar's height, 96 + 4 + 23 = 123 (more than their own 68), from the band's top at 477; the
    column ends with the strip, 600 - 123 - 4 = 473."""
    common = dict(side_w=280, bar_h=23, jumps_h=68, gap_x=8, gap_y=4)
    assert lv.jumps_place(280, 280, True) == lv.jumps_place(280, 280, False) == lv.UNDER_INSPECTOR
    assert lv.jumps_place(44, 280, True) == lv.jumps_place(0, 280, True) == lv.BESIDE_BAND
    assert lv.jumps_place(44, 280, False) == lv.jumps_place(0, 280, False) == lv.INLINE
    opened = lv.body_rects(1000, 600, place=lv.UNDER_INSPECTOR, column_w=280, band_h=96, **common)
    assert opened == lv.BodyRects(strip=(0, 0, 712, 473), column=(720, 0, 280, 473), band=(0, 477, 712, 96),
                                  bar=(0, 577, 712, 23), jumps=(720, 477, 280, 123))
    # the inspector folded to 44: the strip takes the width, the band, the bar and the jumps keep theirs
    folded = lv.body_rects(1000, 600, place=lv.BESIDE_BAND, column_w=44, band_h=96, **common)
    assert folded == lv.BodyRects(strip=(0, 0, 948, 473), column=(956, 0, 44, 473), band=opened.band, bar=opened.bar,
                                  jumps=opened.jumps)
    # the band folded too: the jumps are on the bar's own row, which spans the body
    inline = lv.body_rects(1000, 600, place=lv.INLINE, column_w=44, band_h=0, **common)
    assert inline == lv.BodyRects(strip=(0, 0, 948, 573), column=(956, 0, 44, 573), band=None, bar=(0, 577, 1000, 23),
                                  jumps=None)
