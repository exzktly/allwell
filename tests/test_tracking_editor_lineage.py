"""Row U37: the lineage band along the bottom of the editor, through the real ``TrackEditor``.

The page is J13's tracked dataset in field 001 (``tests/test_tracking_editor_tools.py``'s script): five lineages. Root 1 is
cell 1 at every frame; root 2 is cell 2 (frames 0 to 3), which divides into track 6 (cell 3, frames 4 to 7) and track 7 (cell
4, frames 4 to 11), and track 6 divides into tracks 8 and 9 (cells 5 and 6, frames 8 to 11); track 3 (cell 7) leaves the
field after frame 5, track 4 (cell 8) is lost after frame 6, and track 5 is one cell at frame 3.

What is measured is what leaves the band: its pixels, compared with the slider's own pixels (the handle is found in the
slider's rendering, never asked of the mapping the band uses), the frame and cell the editor shows after a click, and the
layout the band draws after a saved edit.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, Qt

from review.features.tracking import editor_lineage_compute as lc
from review.features.tracking import strip_compute as sc
from review.features.tracking.editor_lineage_view import PITCH
from review.features.tracking.viewer_view import link_ink
from tests.test_tracking_editor_tools import TP, Page, clean_memo, desk  # noqa: F401 — fixtures
from ui import theme
from widgets.styled_slider import handle_color

pytest.importorskip("tifffile")

ACCENT = theme.Colors.accent


def _distance(colour, ink: str) -> float:
    from PySide6.QtGui import QColor

    other = QColor(ink)
    return abs(colour.red() - other.red()) + abs(colour.green() - other.green()) + abs(colour.blue() - other.blue())


def _columns(image, y: int, ink: str, tolerance: float = 40) -> list[int]:
    return [x for x in range(image.width()) if _distance(image.pixelColor(x, y), ink) <= tolerance]


def _handle_x(page) -> float:
    """The x, in the editor's coordinates, of the centre of the slider's handle as the slider paints it (the handle's fill)."""
    slider = page.editor.frame_bar().slider
    image = slider.grab().toImage()
    found = _columns(image, image.height() // 2, handle_color(), tolerance=6)
    assert found, "no handle fill found in the slider's rendering"
    return slider.mapTo(page.editor, slider.rect().topLeft()).x() + (min(found) + max(found) + 1) / 2.0


def _line_x(page) -> float:
    """The x, in the editor's coordinates, of the band's current-frame line as painted: the accent column at the band's foot,
    under every branch row."""
    band = page.editor.lineage_band()
    image = band.grab().toImage()
    y = int(band.y_of(lc.VISIBLE_ROWS - 0.5)) - 2
    found = _columns(image, y, ACCENT)
    assert found, "no current-frame line found in the band's rendering"
    return band.mapTo(page.editor, band.rect().topLeft()).x() + (min(found) + max(found) + 1) / 2.0


@pytest.fixture
def page(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    page.editor.show()
    qtbot.waitUntil(lambda: page.editor.pane(sc.NEXT).timepoint() == TP[1], timeout=10000)
    return page


def _track_at(page, index: int, label: int) -> int:
    return page.editor.lineage_band().band_layout().track_of[(index, label)]


# ── the time axis is the slider's ────────────────────────────────────────────────────────────────────────────


def test_the_current_frame_line_stands_over_the_slider_handle_at_every_frame_and_width(page):
    editor = page.editor
    for width in (1368, 1100):
        editor.resize(width, 855)
        page.qtbot.waitUntil(lambda w=width: editor.width() == w, timeout=5000)
        for index in (0, 4, 11):
            page.goto(index)
            page.qtbot.wait(20)
            handle, line = _handle_x(page), _line_x(page)
            assert abs(handle - line) <= 2, (width, index, handle, line)


def test_the_axis_follows_the_slider_when_the_inspector_folds_and_when_the_band_is_folded_and_opened(page):
    editor = page.editor
    page.goto(7)
    try:
        editor.cell_inspector.set_open(False)
        page.qtbot.wait(50)
        assert abs(_handle_x(page) - _line_x(page)) <= 2
        editor.header().band_toggle().click()
        assert not editor.lineage_band().isVisible()
        editor.header().band_toggle().click()
        page.qtbot.waitUntil(editor.lineage_band().isVisible, timeout=5000)
        page.qtbot.wait(50)
        assert abs(_handle_x(page) - _line_x(page)) <= 2
    finally:
        editor.cell_inspector.set_open(True)


def test_a_step_moves_the_current_frame_line_one_frame_along_the_slider(page):
    page.goto(4)
    before = _line_x(page)
    page.qtbot.keyClick(page.editor, Qt.Key_Right)
    page.settle(5)
    page.qtbot.wait(20)
    after = _line_x(page)
    slider = page.editor.frame_bar().slider
    assert abs((after - before) - (slider.value_x(5) - slider.value_x(4))) <= 2
    assert abs(after - _handle_x(page)) <= 2


# ── what it draws ────────────────────────────────────────────────────────────────────────────────────────────


def test_it_draws_every_lineage_of_the_field_from_the_editor_s_links(page):
    layout = page.editor.lineage_band().band_layout()
    assert [n for _root, _first, n in layout.lineages] == [1, 3, 1, 1, 1] and layout.rows == 7
    mother, daughter = _track_at(page, 3, 2), _track_at(page, 4, 3)
    assert layout.branches[daughter].root == mother and layout.branches[mother].fate == "divided"
    assert layout.branches[_track_at(page, 5, 7)].fate == "left_field"       # from the loaded track table, not the links
    assert layout.branches[_track_at(page, 6, 8)].fate == "lost"


def test_the_color_mode_switches_the_band_s_inks_with_the_pictures(page):
    band = page.editor.lineage_band()
    track = _track_at(page, 3, 1)
    point = band.point_of(track, 3)

    def drawn() -> str:
        return band.grab().toImage().pixelColor(point.x(), point.y()).name().upper()

    assert drawn() == link_ink("linked").upper() == band.ink_of(track, 3)
    page.editor.header().color_mode().setCurrentIndex(1)
    assert page.editor.colour_by_track()
    palette = theme.Colors.trace
    assert drawn() == palette[track % len(palette)].upper() == page.editor.outline_ink_at(6, 6)
    page.editor.header().color_mode().setCurrentIndex(0)
    assert drawn() == link_ink("linked").upper()


def test_a_loose_end_is_drawn_in_the_ink_of_its_link_state(page):
    band = page.editor.lineage_band()
    track = _track_at(page, 6, 8)                                             # lost after frame 6: no daughter there
    point = band.point_of(track, 6)
    assert band.grab().toImage().pixelColor(point.x(), point.y()).name().upper() == theme.Colors.track_no_daughter.upper()


# ── navigation by click ──────────────────────────────────────────────────────────────────────────────────────


def test_a_click_on_a_branch_steps_to_that_frame_and_focuses_that_cell_as_a_jump_does(page):
    editor, band = page.editor, page.editor.lineage_band()
    track = _track_at(page, 5, 3)
    slider = editor.frame_bar().slider
    # x from the slider's own handle place for frame 5, y from the branch's row: the click a person aims at the band
    x = band.mapFrom(editor, slider.mapTo(editor, QPointF(slider.value_x(5), 0).toPoint())).x()
    y = round(band.y_of(band.band_layout().branches[track].row))
    assert band.tooltip_at(QPointF(x, y)) == f"Cell 3 · track {track} · {TP[5]}"
    page.qtbot.mouseClick(band, Qt.LeftButton, pos=QPointF(x, y).toPoint())
    page.settle(5)
    page.qtbot.waitUntil(lambda: page.tools.selected_label() == 3, timeout=5000)
    assert editor.position_text() == "frame 6 of 12" and editor.focus_label() == 3
    assert band.picked_track() == track
    page.qtbot.waitUntil(lambda: editor.cell_inspector.heading_text() == "Cell 3", timeout=10000)
    assert page.track_ops() == [] and page.mask_ops() == []


def test_with_link_armed_a_click_on_the_band_only_navigates_and_saves_nothing(page):
    editor, band = page.editor, page.editor.lineage_band()
    page.goto(4)
    page.tool("Link")
    page.cell(30, 12)                                                         # cell 4 picked as a Link's child
    track = _track_at(page, 6, 1)
    page.qtbot.mouseClick(band, Qt.LeftButton, pos=band.point_of(track, 6))
    page.settle(6)
    assert page.track_ops() == [] and editor.shown_timepoint() == TP[6]


def test_the_band_takes_no_keyboard_focus_so_the_arrows_keep_stepping(page):
    band = page.editor.lineage_band()
    assert band.focusPolicy() == Qt.NoFocus and band.scroll_bar().focusPolicy() == Qt.NoFocus
    page.qtbot.mouseClick(band, Qt.LeftButton, pos=band.rect().center())
    assert not band.hasFocus()


# ── an edit redraws it ───────────────────────────────────────────────────────────────────────────────────────


def test_a_cut_through_the_real_tool_splits_the_branch_off_its_lineage_at_once(page):
    band = page.editor.lineage_band()
    root = _track_at(page, 3, 2)
    assert band.band_layout().branches[_track_at(page, 4, 3)].root == root and len(band.band_layout().lineages) == 5
    page.goto(4)
    page.tool("Cut")
    page.cell(20, 12)                                                         # cell 3, the daughter of 2
    page.settle(4)
    page.qtbot.waitUntil(lambda: page.editor.cell_states().get(3) == "no_parent", timeout=10000)   # the picture has it
    layout = band.band_layout()
    assert len(layout.lineages) == 6
    cut = _track_at(page, 4, 3)
    assert layout.branches[cut].root == cut and layout.branches[cut].edited
    assert layout.branches[root].fate != "divided"                            # one daughter left: no longer a fork
    assert layout.lineage(root)[1] == 1                                       # root 2 is now 2 -> 7, a single row


def _pixel(band, point) -> str:
    return band.grab().toImage().pixelColor(round(point.x()), round(point.y())).name().upper()


def test_an_edit_marks_the_cell_it_names_at_its_own_frame_on_its_branch_and_nowhere_else(page):
    """A Cut of cell 3 at frame 4 names that one cell (``inspector_compute.op_cells``): the band marks frame 4 of the branch
    the cut started, and no other cell of any track; Undo takes the mark away with the edit."""
    band = page.editor.lineage_band()
    assert band.band_layout().edits == {}
    page.goto(4)
    page.tool("Cut")
    page.cell(20, 12)
    page.settle(4)
    page.qtbot.waitUntil(lambda: page.editor.cell_states().get(3) == "no_parent", timeout=10000)   # the picture has it
    cut = _track_at(page, 4, 3)
    assert band.band_layout().edits == {cut: (4,)}
    page.goto(8)                                                              # off the shaded window, so the dot is on canvas ink
    top = lc.scroll_to_show(band.band_layout(), cut, band.top_row(), lc.VISIBLE_ROWS)   # eight rows now: bring the cut one in
    band.scroll_bar().setValue(round(top * PITCH))
    page.qtbot.wait(20)
    assert 0 < band.point_of(cut, 4).y() < band.height()
    mark = theme.Colors.accent2.upper()
    assert _pixel(band, band.point_of(cut, 4)) == mark
    for position in (5, 6, 7):                                                # the same branch's other cells carry no mark
        assert _pixel(band, band.point_of(cut, position)) != mark
    assert band.tooltip_at(QPointF(band.point_of(cut, 4))).endswith("· edited here")
    assert "edited here" not in band.tooltip_at(QPointF(band.point_of(cut, 6)))
    assert page.tools.undo()
    page.qtbot.waitUntil(lambda: band.band_layout().edits == {}, timeout=10000)


# ── full width: the axis and the key ─────────────────────────────────────────────────────────────────────────


def test_the_slider_and_so_the_band_s_axis_run_nearly_the_whole_window_width(page):
    """The jumps and the auto-advance switch are on a row of their own under the slider, so the slider's first and last frame
    are nearly at the window's edges: the axis loses only the step buttons and the readout."""
    editor = page.editor
    for width in (1368, 1100):
        editor.resize(width, 855)
        page.qtbot.waitUntil(lambda w=width: editor.width() == w, timeout=5000)
        page.qtbot.wait(20)
        bar = editor.frame_bar()
        slider = bar.slider
        left = slider.mapTo(editor, slider.rect().topLeft()).x()
        span = slider.value_x(slider.maximum()) - slider.value_x(0)
        assert span >= 0.8 * width, (width, span)
        assert left + slider.value_x(slider.maximum()) <= width
        jumps = page.tools.nav.jump_button("no_parent")
        assert jumps.mapTo(editor, jumps.rect().topLeft()).y() >= slider.mapTo(editor, slider.rect().bottomLeft()).y()
        switch = bar.auto_switch
        assert switch.mapTo(editor, switch.rect().topLeft()).y() >= slider.mapTo(editor, slider.rect().bottomLeft()).y()
        band = editor.lineage_band()
        assert band.mapTo(editor, band.rect().bottomLeft()).y() <= slider.mapTo(editor, slider.rect().topLeft()).y()


def test_the_key_is_at_the_right_of_the_row_under_the_slider_whole_and_folds_with_the_band(page):
    """The key takes no band height and no axis width: it is in the frame bar's second row, right of the switch, every entry
    painted on one line, its edited mark the band's; folding the band hides it."""
    editor = page.editor
    band, bar = editor.lineage_band(), editor.frame_bar()
    key = band.key
    assert key.parentWidget() is bar.jump_row and key.isVisible()
    switch = bar.auto_switch
    assert key.geometry().left() >= switch.geometry().right()
    assert key.geometry().right() <= bar.jump_row.width()
    image = key.grab().toImage()
    places = key.places()
    assert [shape for shape, _rect in places] == [shape for shape, _words in band.key_entries()]
    assert places[0][0] == "title" and places[-1][0] == "edited" and band.key_entries()[0][1] == "5 lineages"
    assert all(rect.right() <= key.width() + 1 for _shape, rect in places)
    edited = places[-1][1]
    centre = QPointF(edited.left() + PITCH / 2.0, edited.center().y())
    assert image.pixelColor(round(centre.x()), round(centre.y())).name().upper() == theme.Colors.accent2.upper()
    try:
        band.set_open(False)
        assert not key.isVisible()
    finally:
        band.set_open(True)
    page.qtbot.waitUntil(key.isVisible, timeout=5000)


# ── fold ─────────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_header_toggle_folds_the_band_gives_the_strip_its_height_and_keeps_the_choice(page):
    from review.features.tracking import editor_lineage_view as lv

    editor = page.editor
    band, toggle = editor.lineage_band(), editor.header().band_toggle()
    strip = editor.strip().height()
    try:
        toggle.click()
        page.qtbot.waitUntil(lambda: editor.strip().height() > strip, timeout=5000)
        assert not band.isVisible() and not band.is_open() and not lv.band_open()
        assert editor.strip().height() >= strip + band.height()
    finally:
        band.set_open(True)
    assert lv.band_open()


# ── scrolling a field of many lineages ───────────────────────────────────────────────────────────────────────


def _many(lineages: int = 40, frames: int = 20):
    """A field of *lineages* single tracks over *frames* frames, track ``k`` starting at frame ``k % 5``."""
    import pandas as pd

    tps = [f"t{i:02d}" for i in range(frames)]
    rows = []
    for k in range(1, lineages + 1):
        for i in range(k % 5, frames):
            rows.append({"fov": "1", "timepoint": tps[i], "nucleus_id": k,
                         "prev_timepoint": tps[i - 1] if i > k % 5 else None, "prev_nucleus_id": k if i > k % 5 else None,
                         "track_id": k, "parent_track_id": None, "root_track_id": k, "generation": 0, "track_edited": False})
    return pd.DataFrame(rows), tps


def test_the_wheel_scrolls_the_lineages_and_a_pick_scrolls_its_lineage_into_view(qtbot):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.features.tracking.editor_lineage_view import LineageBand
    from widgets.styled_slider import StyledSlider

    window = QWidget()
    lay = QVBoxLayout(window)
    band, slider = LineageBand(window), StyledSlider(Qt.Horizontal, window)
    band.set_open(True)
    lay.addWidget(band)
    lay.addWidget(slider)
    qtbot.addWidget(window)
    window.resize(900, 200)
    window.show()
    qtbot.waitExposed(window)
    links, tps = _many()
    slider.setRange(0, len(tps) - 1)
    band.follow_slider(slider)
    band.set_links(("A01", "1"), links, tps, {"1": (tps[0], tps[-1])}, {})
    assert band.band_layout().rows == 40 and band.top_row() == 0 and band.scroll_bar().isVisible()
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication

    centre = QPointF(band.rect().center())
    QApplication.sendEvent(band, QWheelEvent(centre, QPointF(band.mapToGlobal(centre.toPoint())), QPoint(0, 0),
                                             QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
    assert band.top_row() == 3                                                # one notch is three rows
    # lineages are stacked by the frame they start at, then by root: track 39 starts at frame 4, so it is row 39
    assert band.band_layout().branches[39].row == 39.0
    band.set_picked(tps[10], 39)
    assert band.picked_track() == 39 and band.top_row() == 34                 # the last six rows: 34 to 39
    point = band.point_of(39, 10)
    assert 0 < point.y() < band.height() and band.tooltip_at(QPointF(point)) == f"Cell 39 · track 39 · {tps[10]}"
    top = band.top_row()
    band.set_links(("A01", "1"), links, tps, {"1": (tps[0], tps[-1])}, {})    # an edit in the same field keeps the scroll
    assert band.top_row() == top
    band.set_links(("A01", "2"), links, tps, {"1": (tps[0], tps[-1])}, {})    # another field starts at the top
    assert band.top_row() == 0 and PITCH > 0
