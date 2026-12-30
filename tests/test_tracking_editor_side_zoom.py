"""Rows U71, U72, U73 and U75 on the real editor: the neighbours' zoom, *All equal*'s frame size, the middle frame's tags and
the neighbours' captions.

On six real HeLa frames (a 520 x 400 field of about fifty nuclei) the neighbours, about 200 pixels wide in the *Middle large*
layout, showed the whole field, so the relatives they outlined were a few pixels across; *All equal* left three 340-pixel
frames in a 1050-pixel column; the tags covered each other; and a caption was cut inside a list (``parent 6 (of 1,…``).

J13's tracked movie (``tests/fixtures/tracked_dataset.py``) is the fixture here: at index 4 nucleus 3 sits at ``(20, 12)``
and its parent 2 sat at ``(24, 12)`` at index 3. Density is ``test_tracking_tag_placement``'s job, whose fixture is shaped
like the HeLa field.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRect

from review.features.tracking import strip_compute as sc
from tests.test_tracking_editor_strip import hover, pane_at
from tests.test_tracking_editor_tools import size_editor, TP, Page, clean_memo, desk, page  # noqa: F401 — fixtures

pytest.importorskip("tifffile")


def _visible(view):
    return view.mapToScene(view.viewport().rect()).boundingRect()


def _cell_rect(pane, label: int):
    top, left, bottom, right = pane._boxes[label]
    return top, left, bottom, right


# ── U71: a neighbour follows the middle frame's zoom and centres on the cell read ─────────────────────────────────


def test_a_pinned_cell_s_parent_is_drawn_at_the_middle_frame_s_scale_and_centred_in_the_previous_frame(page):
    page.editor.show()
    page.goto(4)
    pane_at(page, sc.PREVIOUS, TP[3])
    page.click(12.5, 20.5)                                         # no tool armed: pins cell 3
    pane = page.editor.pane(sc.PREVIOUS)
    page.qtbot.waitUntil(lambda: page.tools.nav.focus_label() == 3, timeout=5000)
    assert pane.around() == "around cell 3"
    view, canvas = pane.view(), page.canvas
    assert view.transform().m11() == pytest.approx(canvas.transform().m11(), rel=1e-6)
    seen = _visible(view)
    assert seen.width() < 64 - 1                                    # a region, not the whole field
    top, left, bottom, right = _cell_rect(pane, 2)                  # the parent, outlined in this pane
    assert seen.left() <= left and right <= seen.right() and seen.top() <= top and bottom <= seen.bottom(), (seen, pane._boxes[2])
    centre = seen.center()
    assert abs(centre.x() - 12.5) <= 1.5 and abs(centre.y() - 22.5) <= 1.5, centre   # cells 3 (here) and 2 (there) together
    assert pane.caption_text().endswith(sc.SEP + "around cell 3")


def test_with_no_cell_read_a_neighbour_is_centred_where_the_middle_frame_is_and_says_so(page):
    page.editor.show()
    page.goto(4)
    pane_at(page, sc.NEXT, TP[5])
    hover(page, 63, 63)                                             # over no cell
    pane = page.editor.pane(sc.NEXT)
    assert pane.around() == sc.AROUND_VIEW
    assert pane.caption_text().endswith(sc.SEP + sc.AROUND_VIEW)
    middle = page.canvas.mapToScene(page.canvas.viewport().rect().center())
    got = _visible(pane.view()).center()
    half = _visible(pane.view()).width() / 2.0
    assert got.x() == pytest.approx(min(max(middle.x(), half), 64 - half), abs=1.0)


def test_in_all_equal_the_neighbours_show_the_whole_field_and_name_no_centre(page):
    page.editor.show()
    page.goto(4)
    pane_at(page, sc.PREVIOUS, TP[3])
    page.click(12.5, 20.5)
    page.editor.set_equal_frames(True)
    pane = page.editor.pane(sc.PREVIOUS)
    page.qtbot.waitUntil(lambda: pane.around() == "", timeout=5000)
    assert _visible(pane.view()).width() >= 64 - 1
    assert sc.SEP + "around" not in pane.caption_text()


# ── U72: All equal is as large as the height and the width allow ──────────────────────────────────────────────


def test_all_equal_takes_two_rows_when_that_draws_each_frame_larger_than_a_row_of_three():
    """The HeLa window with the lineage band folded: a strip 1060 x 760, a 1.3 field, 74 pixels of caption and 52 of notice.
    A row of three is 345 wide; previous | current over next is larger, and each frame keeps the field's shape inside the
    strip and over no other."""
    width, height, aspect, extra, gap, notice = 1060, 760, 1.3, 74, 8, 52
    row = int((width - 2 * gap) / 3)
    side, stacked = sc.equal_side(width, height, aspect, extra, gap, notice)
    assert stacked and side > row + 50, (side, row)
    lay = sc.strip_geometry(width, height, aspect, extra, gap, equal=True, notice=notice)
    rects = [lay.previous, lay.current, lay.following]
    assert lay.stacked and {r[2] for r in rects} == {side}
    qrects = [QRect(*r) for r in rects]
    for i, r in enumerate(qrects):
        assert QRect(0, 0, width, height).contains(r), r
        assert all(not r.intersects(o) for o in qrects[i + 1:]), rects
    assert lay.following[1] > lay.previous[1] and lay.following[0] == lay.previous[0]     # next goes under previous


def test_all_equal_keeps_one_row_when_that_is_larger():
    width, height, aspect, extra, gap = 1060, 420, 1.3, 74, 8
    side, stacked = sc.equal_side(width, height, aspect, extra, gap, 52)
    assert not stacked and side == int(min((width - 2 * gap) / 3, (height - extra) * aspect))
    assert not sc.strip_geometry(width, height, aspect, extra, gap, equal=True, notice=52).stacked


# ── U79: two rows whenever they draw the larger frame, the lineage band open or folded ────────────────────────────


def test_with_the_lineage_band_open_the_hela_window_takes_two_rows_because_they_draw_the_larger_frame():
    """The HeLa window at 1440 x 900 with the lineage band open: a strip 1048 x 629, the 520 x 400 field, 92 pixels over the
    middle frame's picture of which the notice is 70 (measured themed). A row of three is 344 wide. Two rows with the notice
    held over the top row were 329, so the row was kept; with the notice in the cell beside next they are 375, and win."""
    width, height, aspect, extra, gap, notice = 1048, 629, 1.3, 92, 8, 70
    row = int((width - 2 * gap) / 3)
    side, stacked = sc.equal_side(width, height, aspect, extra, gap, notice)
    assert row == 344 and stacked and side == 375, (side, stacked)
    lay = sc.strip_geometry(width, height, aspect, extra, gap, equal=True, notice=notice)
    cap = extra - notice
    assert lay.stacked and [r[2] for r in (lay.previous, lay.current, lay.following)] == [375] * 3
    assert all(r[3] == int(375 / 1.3) + cap for r in (lay.previous, lay.current, lay.following))   # a caption, no notice room
    x, y, w, h = lay.notice
    assert (x, w) == (lay.current[0], lay.current[2]) and y == lay.following[1] and h == notice   # under current, beside next
    rects = [QRect(*r) for r in (lay.previous, lay.current, lay.following, lay.notice)]
    for i, r in enumerate(rects):
        assert QRect(0, 0, width, height).contains(r), r
        assert all(not r.intersects(o) for o in rects[i + 1:]), rects


def test_two_rows_are_not_taken_when_the_notice_does_not_fit_beside_next():
    """A wide, short strip: two rows would draw each frame 136 wide against the row's 112, but a frame is then 34 tall and
    the notice's cell 56, under the notice's 70, so the row is kept rather than a notice cut off."""
    rows = sc._two_rows(1200, 120, 4.0, 92, 8, 70)
    assert rows.previous[2] == 136 and rows.following[3] == 56
    side, stacked = sc.equal_side(1200, 120, 4.0, 92, 8, 70)
    assert not stacked and side == int((120 - 92) * 4.0) == 112


def test_in_the_real_editor_two_rows_put_the_notice_beside_the_next_frame_and_one_row_puts_it_back(page, qapp):
    """Themed, as the app runs. J13's square field with the band folded stacks (a row of three is bound by the width);
    the notice is then in the strip, under the middle frame and beside next, the same height and shown; back in *Middle
    large* it is over the middle frame's caption again."""
    from ui import theme

    before = qapp.styleSheet()
    qapp.setStyleSheet(theme.qss())
    try:
        editor = page.editor
        size_editor(editor, 1368, 855)
        editor.show()
        page.goto(4)
        editor.lineage_band().set_open(False)
        editor.set_equal_frames(True)
        strip, middle = editor.strip(), editor.middle_frame()
        page.qtbot.waitUntil(strip.is_stacked, timeout=5000)
        notice, nxt = middle.notice, editor.pane(sc.NEXT)
        assert middle.notice_floats() and notice.parent() is strip and notice.isVisible()
        assert notice.geometry().left() == middle.geometry().left() and notice.width() == middle.width()
        assert notice.geometry().top() == nxt.geometry().top()
        row = (strip.width() - 2 * theme.Spacing.sm) // 3
        assert middle.width() == nxt.width() > row, (middle.width(), row)
        for part in (editor.pane(sc.PREVIOUS), middle, nxt):
            assert not notice.geometry().intersects(part.geometry()), (notice.geometry(), part.geometry())
        assert strip.rect().contains(notice.geometry())
        editor.set_equal_frames(False)
        page.qtbot.waitUntil(lambda: not strip.is_stacked(), timeout=5000)
        assert not middle.notice_floats() and notice.parent() is middle and notice.isVisible()
        assert notice.geometry().bottom() < middle.caption.geometry().top()
    finally:
        qapp.setStyleSheet(before)


# ── U73: the middle frame's tags ──────────────────────────────────────────────────────────────────────────────


def test_zoomed_out_the_middle_frame_s_tags_never_overlap_and_the_hovered_cell_keeps_its_own(page):
    page.editor.show()
    page.goto(4)
    page.canvas.zoom_by(-14)                                        # the field a few dozen screen pixels across: no room
    hover(page, 20, 12)                                             # cell 3
    page.qtbot.waitUntil(lambda: 3 in page.editor.shown_ids(), timeout=5000)
    shown = page.editor.shown_ids()
    assert len(shown) < len(page.editor.id_texts())                # some gave way
    view, rects = page.canvas, {}
    for label, item in page.editor._texts.items():
        if item.isVisible():
            corner = view.mapFromScene(item.pos())
            rects[label] = QRect(corner, item.boundingRect().size().toSize())
    for a in rects:
        for b in rects:
            assert a == b or not rects[a].intersects(rects[b]), (a, b, rects)


# ── U75: a neighbour's caption is shortened by whole words ────────────────────────────────────────────────────


def test_a_narrow_caption_drops_whole_words_and_keeps_the_whole_caption_in_its_tooltip(qtbot):
    from review.features.tracking.editor_strip_view import PaneCaption

    label = PaneCaption()
    qtbot.addWidget(label)
    parts = ["Previous", "01h30m", "parent 6 (of 1, 7)", "around cell 1"]
    label.set_parts(parts)
    full = sc.SEP.join(parts)
    # Measure in the font and margins the label has once polished, at the moment of sizing: a style sheet another
    # test left on the application can change either, so a fixed allowance over metrics read before polishing fitted
    # the words here and cut them in CI's fast lane.

    def fit(words: str) -> None:
        label.ensurePolished()
        metrics = label.fontMetrics()
        label.resize(metrics.horizontalAdvance(words) + 400, label.sizeHint().height())
        margins = label.width() - label.contentsRect().width()
        label.resize(metrics.horizontalAdvance(words) + margins + 1, label.sizeHint().height())
        assert label.contentsRect().width() == metrics.horizontalAdvance(words) + 1

    fit("01h30m · parent 6 (of 1, 7)")
    assert label.text() == full and label.toolTip() == full
    assert label.shown_text() == "01h30m · parent 6 (of 1, 7)"
    fit("01h30m · parent 6")
    assert label.shown_text() == "01h30m · parent 6"               # never "parent 6 (of 1,…"
    assert label.is_elided()


def test_the_caption_s_shorter_forms_drop_the_side_then_the_centre_then_what_each_relative_belongs_to():
    variants = sc.caption_variants(["Next", "02h30m", "3 → 4", "around cell 3"])
    assert variants == [
        "Next · 02h30m · 3 → 4 · around cell 3",
        "02h30m · 3 → 4 · around cell 3",
        "Next · 02h30m · 3 → 4",
        "02h30m · 3 → 4",
        "02h30m · 3",
        "02h30m",
    ]


def test_a_pill_in_a_neighbour_is_placed_beside_its_cell_on_the_picture(page):
    page.editor.show()
    page.goto(4)
    pane_at(page, sc.PREVIOUS, TP[3])
    page.click(12.5, 20.5)
    pane = page.editor.pane(sc.PREVIOUS)
    page.qtbot.waitUntil(lambda: page.tools.nav.focus_label() == 3, timeout=5000)
    assert pane.around() == "around cell 3"
    for label, item in pane._texts.items():
        if not item.isVisible():
            continue
        scale = pane.view().transform().m11()
        w, h = item.boundingRect().width() / scale, item.boundingRect().height() / scale
        assert item.pos().x() >= 0 and item.pos().y() >= 0 and item.pos().x() + w <= 64 + 1e-6 and item.pos().y() + h <= 64 + 1e-6
        top, left, bottom, right = pane._boxes[label]
        overlap_w = min(right, item.pos().x() + w) - max(left, item.pos().x())
        overlap_h = min(bottom, item.pos().y() + h) - max(top, item.pos().y())
        assert overlap_w <= 0 or overlap_h <= 0, (label, item.pos(), pane._boxes[label])   # beside its cell, not over it


def test_each_spot_lies_outside_the_cell():
    from review.features.tracking import overlay_compute as oc

    box = (10.0, 40.0, 30.0, 60.0)
    for where in oc.TAG_SPOTS:
        x, y = oc._spot(where, box, (17.0, 13.5), 1.0)
        assert oc._overlap((y, x, y + 13.5, x + 17.0), box) == 0, where
