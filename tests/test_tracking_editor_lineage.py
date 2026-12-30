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

import math

import pytest
from PySide6.QtCore import QPointF, Qt

from review.features.tracking import editor_lineage_compute as lc
from review.features.tracking import strip_compute as sc
from review.features.tracking.editor_lineage_view import PITCH, TICK
from review.features.tracking.viewer_view import link_ink
from tests.test_tracking_editor_tools import size_editor, TP, Page, clean_memo, desk  # noqa: F401 — fixtures
from ui import theme
from widgets.styled_slider import handle_color

pytest.importorskip("tifffile")

PLAYHEAD = theme.Colors.text_primary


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
    """The x, in the editor's coordinates, of the band's current-frame line as painted: the playhead's column (the primary
    text ink) at the band's foot, under every branch row."""
    band = page.editor.lineage_band()
    image = band.grab().toImage()
    y = int(band.y_of(lc.VISIBLE_ROWS - 0.5)) - 2
    bar = band.scroll_bar()
    found = [x for x in _columns(image, y, PLAYHEAD) if not (bar.isVisible() and x >= bar.x())]   # not the scroll bar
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
    for width in (1368, 1100):                                         # 1100, or as narrow as the toolbar row allows
        size_editor(editor, width, 855)
        page.qtbot.waitUntil(lambda w=width: editor.width() == max(w, editor.minimumSizeHint().width()), timeout=5000)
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
        editor.body().band_handle.click()
        assert not editor.lineage_band().isVisible()
        editor.body().band_handle.click()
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
    page.editor.header().color_actions()[1].trigger()
    assert page.editor.colour_by_track()
    palette = theme.Colors.trace
    assert drawn() == palette[track % len(palette)].upper() == page.editor.outline_ink_at(6, 6)
    page.editor.header().color_actions()[0].trigger()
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
    assert editor.position_text() == "02h30m · 6 / 12" and editor.focus_label() == 3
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


def _ring_at(band, x: float, y: float, ink: str) -> bool:
    """Whether the edited ring is drawn round ``(x, y)``: a ring of *ink* a ring's radius above the point (within
    antialiasing) and the canvas inside it, where a bare branch leaves its own ink at the point and the canvas above it."""
    image = band.grab().toImage()
    top = int(y - PITCH / 4.0)
    rim = any(_distance(image.pixelColor(int(x) + dx, top + dy), ink) <= 120 for dx in (-1, 0, 1) for dy in (-1, 0, 1))
    return rim and image.pixelColor(int(x), int(y)).name().upper() == theme.Colors.canvas.upper()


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
    page.goto(8)                                                              # the playhead away from the mark
    top = lc.scroll_to_show(band.band_layout(), cut, band.top_row(), lc.VISIBLE_ROWS)   # eight rows now: bring the cut one in
    band.scroll_bar().setValue(round(top * PITCH))
    page.qtbot.wait(20)
    assert 0 < band.point_of(cut, 4).y() < band.height()
    # a ring in its line's own ink with the canvas inside: a bead on the line at frame 4 (the cut cell has no parent now)
    y = band.y_of(band.band_layout().branches[cut].row)
    ink = band.ink_of(cut, 4)
    assert ink in (link_ink("no_parent").upper(), theme.Colors.accent.upper())
    assert _ring_at(band, band.x_of(4), y, ink)
    for position in (5, 6, 7):                                                # the same branch's other cells carry no mark
        assert not _ring_at(band, band.x_of(position), y, band.ink_of(cut, position))
    assert band.tooltip_at(QPointF(band.point_of(cut, 4))).endswith("· edited here")
    assert "edited here" not in band.tooltip_at(QPointF(band.point_of(cut, 6)))
    assert page.tools.undo()
    page.qtbot.waitUntil(lambda: band.band_layout().edits == {}, timeout=10000)


# ── two columns: the band and the bar span the strip's column (row U39) ─────────────────────────────────────


def _box(widget, editor):
    from PySide6.QtCore import QRect

    return QRect(widget.mapTo(editor, widget.rect().topLeft()), widget.size())


def test_the_band_and_the_slider_span_the_strip_s_column_and_the_inspector_runs_the_full_height(page):
    """The strip, the band and the frame bar are one column of one width; the slider runs to its right edge; the inspector runs
    the body's full height beside them (row U68), its *Jump to* row the last line of its footer."""
    from review.features.tracking import editor_layout_view as lv

    editor = page.editor
    for width in (1368, 1100):                                         # 1100, or as narrow as the toolbar row allows
        size_editor(editor, width, 855)
        page.qtbot.waitUntil(lambda w=width: editor.width() == max(w, editor.minimumSizeHint().width()), timeout=5000)
        page.qtbot.wait(20)
        strip, band, bar = _box(editor.strip(), editor), _box(editor.lineage_band(), editor), _box(editor.frame_bar(), editor)
        column = _box(editor.findChild(lv.InspectorColumn, lv.INSPECTOR_COLUMN_NAME), editor)
        jumps = _box(editor.frame_bar().jump_row, editor)
        assert band.left() == strip.left() == bar.left() and band.right() == strip.right() == bar.right(), (width, strip, band)
        # the slider stops where the band's last frame, its end glyph and its scroll bar still fit inside the column
        band_widget = editor.lineage_band()
        last = band_widget.x_of(len(TP) - 0.5) + band_widget.end_room()
        assert band_widget.width() - 2 <= last <= band_widget.width() + 1, (width, last, band_widget.width())
        # the inspector (with its fold handle, 8 px) runs from the strip's top to the bar's bottom
        assert column.left() == strip.right() + 1 and column.width() == 280 + 8
        assert (column.top(), column.bottom()) == (strip.top(), bar.bottom()), (width, column, strip, bar)
        # the jump row is one line, the last of the column, inside it
        row = editor.frame_bar().jump_row
        assert not editor.frame_bar().jumps_inline() and row.isVisibleTo(editor)
        assert jumps.height() == row.sizeHint().height() <= 2 * theme.Metrics.control_h
        assert column.left() + 8 <= jumps.left() and jumps.right() <= column.right()
        assert column.bottom() - jumps.bottom() == theme.Spacing.sm                 # the footer's own margin under it
        for kind in ("no_parent", "no_daughter", "division"):
            button = page.tools.nav.jump_button(kind)
            if button.isVisibleTo(editor):
                box = _box(button, editor)
                assert jumps.left() <= box.left() and box.right() <= jumps.right()


def test_with_the_inspector_folded_the_strip_band_and_bar_take_its_room_and_the_jumps_go_to_the_bar(page):
    from review.features.tracking import editor_layout_view as lv

    editor = page.editor
    band_before = _box(editor.lineage_band(), editor)
    bar = editor.frame_bar()
    try:
        editor.cell_inspector.set_open(False)
        page.qtbot.waitUntil(lambda: bar.jumps_inline(), timeout=5000)
        page.qtbot.wait(20)
        strip, band, column = _box(editor.strip(), editor), _box(editor.lineage_band(), editor), _box(
            editor.findChild(lv.InspectorColumn, lv.INSPECTOR_COLUMN_NAME), editor)
        assert column.width() == 8 and column.left() == strip.right() + 1
        assert band.left() == strip.left() and band.right() == strip.right() == band_before.right() + 280
        # the jumps are on the bar's own line, right of the slider, never out of sight
        assert bar.jump_row.parentWidget() is bar and bar.jump_row.isVisibleTo(editor)
        assert _box(bar.jump_row, editor).left() > _box(bar.slider, editor).right()
        # the band folded too: the jumps stay there
        editor.lineage_band().set_open(False)
        page.qtbot.wait(20)
        assert bar.jumps_inline() and bar.jump_row.isVisibleTo(editor)
    finally:
        editor.lineage_band().set_open(True)
        editor.cell_inspector.set_open(True)
    page.qtbot.waitUntil(lambda: not bar.jumps_inline(), timeout=5000)
    assert bar.jump_row.parentWidget() is editor.cell_inspector.footer()


# ── the head line, the time axis at the foot, and the rows' look (row U38, with the user's decisions) ────────


def _blend(ink: str, cover: float) -> tuple[int, int, int]:
    """The colour a pixel *cover* of which is *ink* reads over the canvas."""
    from PySide6.QtGui import QColor

    a, b = QColor(ink), QColor(theme.Colors.canvas)
    return tuple(round(cover * x + (1 - cover) * y) for x, y in ((a.red(), b.red()), (a.green(), b.green()),
                                                                 (a.blue(), b.blue())))


def _rgb(image, x: float, y: float) -> tuple[int, int, int]:
    c = image.pixelColor(int(x), int(y))
    return c.red(), c.green(), c.blue()


def _close(got, want, tolerance: int = 10) -> bool:
    return all(abs(g - w) <= tolerance for g, w in zip(got, want))


def test_the_key_is_the_band_s_head_line_from_the_gutter_s_left_edge(page):
    band = page.editor.lineage_band()
    page.qtbot.wait(20)
    band.grab()
    places = band.key_places()
    assert [shape for shape, _rect in places] == [shape for shape, _words in band.key_entries()]
    assert places[0][0] == "title" and places[-1][0] == "edited" and band.key_entries()[0][1] == "5 lineages"
    assert places[0][1].left() == theme.Spacing.sm and places[0][1].left() < band.gutter_right()
    assert all(rect.bottom() <= band.head_height() for _shape, rect in places)
    assert all(a[1].right() < b[1].left() for a, b in zip(places, places[1:]))        # on one line, in order
    edited = places[-1][1]
    assert _ring_at(band, edited.left() + PITCH / 2.0, edited.center().y(), theme.Colors.text_secondary)


def test_a_row_is_14_px_and_the_band_is_the_head_six_rows_and_the_axis(page):
    band = page.editor.lineage_band()
    assert PITCH == 14
    assert band.y_of(0) == band.head_height() + 7.5 and band.y_of(1) - band.y_of(0) == 14
    assert band.height() == round(band.head_height() + 6 * 14 + band.foot_height())
    assert band.axis_y() == band.head_height() + 84.5


def test_the_time_axis_is_at_the_band_s_foot_right_over_the_slider_its_times_centred_under_their_ticks(page):
    editor, band = page.editor, page.editor.lineage_band()
    page.qtbot.wait(20)
    image = band.grab().toImage()
    ticks = band.tick_places()
    assert [p for p, _r in ticks] == [0, 5, 10]                               # twelve frames: every fifth (lc.time_ticks)
    slider = editor.frame_bar().slider
    for position, rect in ticks:
        x = band.x_of(position)
        handle = band.mapFrom(editor, slider.mapTo(editor, QPointF(slider.value_x(position), 0).toPoint())).x()
        assert abs(x - handle) <= 1 and abs(rect.center().x() - x) <= 1
        assert rect.top() >= band.axis_y() + 3 and rect.bottom() <= band.height()
        assert image.pixelColor(int(x), int(band.axis_y()) + 2).name().upper() != theme.Colors.canvas.upper()   # its tick
    # the axis is the band's foot, and the slider is right under it
    gap = slider.mapTo(editor, slider.rect().topLeft()).y() - band.mapTo(editor, band.rect().bottomLeft()).y()
    assert 0 <= gap <= theme.Spacing.sm


def test_the_previous_and_next_frames_are_marked_on_the_axis_and_no_shade_lies_over_the_rows(page):
    page.goto(7)
    band = page.editor.lineage_band()
    page.qtbot.wait(20)
    image = band.grab().toImage()
    y = int(band.axis_y() + TICK - 1)
    for position in (6, 8):
        assert _distance(image.pixelColor(int(band.x_of(position)), y), theme.Colors.text_secondary) <= 60
    for position in (5, 9, 7):                                                # nothing marks the frames outside the window
        assert image.pixelColor(int(band.x_of(position)), y).name().upper() != theme.Colors.text_secondary.upper()
    between = int(band.y_of(0.25))
    for position in (6.3, 2.3):
        assert image.pixelColor(int(band.x_of(position)), between).name().upper() == theme.Colors.canvas.upper()


def test_lines_are_1_5_px_and_the_picked_track_2_5_px_in_the_accent(page):
    """A line centred on a pixel's middle: 1.5 px covers that pixel and a quarter of each neighbour, 2.5 px three quarters."""
    band = page.editor.lineage_band()
    page.goto(9)
    page.qtbot.wait(20)
    image = band.grab().toImage()
    linked = link_ink("linked")
    y = band.y_of(band.band_layout().branches[_track_at(page, 3, 1)].row)       # track 1, row 0, nothing picked
    assert _rgb(image, band.x_of(3), y) == _blend(linked, 1.0)
    assert _close(_rgb(image, band.x_of(3), y - 1), _blend(linked, 0.25))
    assert _close(_rgb(image, band.x_of(3), y + 1), _blend(linked, 0.25))
    track = _track_at(page, 9, 5)
    page.tools.nav.go_to(TP[9], 5, "picked")
    page.qtbot.waitUntil(lambda: band.picked_track() == track, timeout=5000)
    page.qtbot.wait(20)
    image = band.grab().toImage()
    y = band.y_of(band.band_layout().branches[track].row)
    assert _rgb(image, band.x_of(10), y) == _blend(theme.Colors.accent, 1.0)
    assert _close(_rgb(image, band.x_of(10), y - 1), _blend(theme.Colors.accent, 0.75))
    assert _close(_rgb(image, band.x_of(10), y + 1), _blend(theme.Colors.accent, 0.75))


def test_each_end_mark_is_drawn_in_its_line_s_own_ink(page):
    band = page.editor.lineage_band()
    page.goto(0)
    page.qtbot.wait(20)
    image = band.grab().toImage()
    r = PITCH * 0.3
    lost = band.band_layout().branches[_track_at(page, 6, 8)]                   # lost after frame 6, no daughter: yellow x
    x, y = band.x_of(lost.last + 0.5), band.y_of(lost.row)
    assert lost.fate == "lost" and _distance(image.pixelColor(int(x + r * 0.7), int(y - r * 0.7)),
                                            theme.Colors.track_no_daughter) <= 150
    present = band.band_layout().branches[_track_at(page, 3, 1)]               # present at the end, linked: a red triangle
    x, y = band.x_of(present.last + 0.5), band.y_of(present.row)
    assert present.fate == "present_at_end" and _rgb(image, x - r / 2.0, y - 1) == _blend(link_ink("linked"), 1.0)


def test_each_row_s_id_is_in_the_gutter_and_the_picked_one_on_a_selected_chip_with_no_box_over_its_lineage(page):
    band = page.editor.lineage_band()
    page.goto(9)
    track = _track_at(page, 9, 5)                       # cell 5's track (8): a leaf on row 1 of root 2's three rows
    page.tools.nav.go_to(TP[9], 5, "picked")
    page.qtbot.waitUntil(lambda: band.picked_track() == track, timeout=5000)
    page.qtbot.wait(20)
    image = band.grab().toImage()
    gutter = band.gutter_right()
    ids = lc.row_ids(band.band_layout())
    places = band.id_places()
    assert set(places) == set(ids.values())
    for row, other in ids.items():
        if other != track:
            assert abs(places[other].right() - (gutter - theme.Spacing.xs)) <= 0.01
            assert places[other].center().y() == band.y_of(row)
    chip = band.chip()
    row = band.band_layout().branches[track].row
    assert places[track] == chip and chip.right() == gutter and chip.height() == PITCH and chip.center().y() == band.y_of(row)
    selected = theme.Colors.selected.upper()
    assert image.pixelColor(int(chip.left()) + 2, int(chip.center().y())).name().upper() == selected
    inside = (math.ceil(chip.left()), math.ceil(chip.top()))                 # the chip's own top-left pixel
    assert image.pixelColor(inside[0] + theme.Radii.sm, inside[1]).name().upper() == selected        # its top edge
    assert image.pixelColor(*inside).name().upper() != selected               # but its corner is rounded off
    assert any(_distance(image.pixelColor(x, yy), theme.Colors.selected_fg) <= 60
               for x in range(int(chip.left()), int(chip.right())) for yy in range(int(chip.top()), int(chip.bottom())))
    assert image.pixelColor(int(chip.left()) - 2, int(chip.center().y())).name().upper() != selected  # a chip, not a strip
    # no box fill over the picked lineage's rows: on its row before its branch starts, the canvas
    assert image.pixelColor(int(band.x_of(1)), int(band.y_of(row))).name().upper() == theme.Colors.canvas.upper()


def test_the_guides_between_lineages_are_a_light_seam_in_the_card_ink(page):
    """``card`` is lighter than ``canvas`` in every palette, so the guide reads as a seam; ``border_subtle`` is darker than the
    canvas in grey, the palette the app starts in, and would draw a groove."""
    from tests.test_theme_contrast import _luminance

    band = page.editor.lineage_band()
    page.goto(0)
    page.qtbot.wait(20)
    image = band.grab().toImage()
    _root, first, _rows = band.band_layout().lineages[1]
    y = int(band.y_of(first - 0.5))
    found = {image.pixelColor(int(band.x_of(position)), y).name().upper() for position in (3.3, 9.3)}
    assert found == {theme.Colors.card.upper()}
    for name in theme.available_themes():
        theme.apply_theme(name)
        try:
            assert _luminance(theme.Colors.card) > _luminance(theme.Colors.canvas), name
        finally:
            theme.apply_theme("blue")


# ── fold ─────────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_fold_handle_folds_the_band_gives_the_strip_its_height_and_keeps_the_choice(page):
    from review.features.tracking import editor_lineage_view as lv

    editor = page.editor
    band, toggle = editor.lineage_band(), editor.body().band_handle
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
