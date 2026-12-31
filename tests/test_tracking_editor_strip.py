"""Row U9: the editor's three-frame strip (previous | current | next), driven by real mouse events on the real editor.

J13's tracked dataset (``tests/fixtures/tracked_dataset.py``) in field 001, opened through the page's real *Correct tracks*
menu with ``tests.test_tracking_editor_tools.Page``. Every expectation is read off the fixture's script: nucleus 1 lives the
whole movie at ``(8, 8 + 2i)``; 2 lives indices 0-3 at ``(24, 12)`` and divides at index 4 into 3 at ``(20, 12)`` (indices 4-7)
and 4 at ``(30, 12)`` (indices 4-11); 3 divides at index 8 into 5 at ``(17, 12)`` and 6 at ``(23, 12)``; 9 lives at index 3
alone at ``(44, 44)``. A cell is a 5 x 5 square of its own label, so its top-left outline pixel is two rows and two columns
before its centre: cell 2 at index 3 has its on ``(22, 10)``.
"""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from review.features.tracking import strip_compute as sc
from tests.test_tracking_editor import _shown
from tests.test_tracking_editor_tools import TP, Page, clean_memo, desk, page  # noqa: F401 — fixtures
from ui import theme

pytest.importorskip("tifffile")

ACCENT = theme.Colors.accent.upper()


# ── how a person drives the strip ───────────────────────────────────────────────────────────────────────────


def hover(page, row: int, col: int) -> None:
    """Move the pointer over the pixel ``(row, col)`` of the middle frame: a real mouse-move event on its viewport (the
    offscreen platform does not deliver ``QTest.mouseMove`` to a widget)."""
    spot = QPointF(page.at(col + 0.5, row + 0.5))
    QApplication.sendEvent(page.canvas.viewport(), QMouseEvent(QEvent.MouseMove, spot, spot, Qt.NoButton, Qt.NoButton, Qt.NoModifier))


def said(pane) -> str:
    """A neighbour's caption less where it is centred (``· around cell 3``, row U71, which ``test_tracking_editor_side_zoom``
    holds): what these tests read is which relatives the caption names."""
    return pane.caption_text().split(sc.SEP + "around ")[0]


def pane_click(page, side: str, row: int, col: int) -> None:
    view = page.editor.pane(side).view()
    page.qtbot.mouseClick(view.viewport(), Qt.LeftButton, pos=view.mapFromScene(QPointF(col + 0.5, row + 0.5)))


def shown(page, side: str) -> tuple[int, ...]:
    return page.editor.pane(side).shown_labels()


def pane_ring_colour(page, side: str, label: int, outside: int = 2) -> str:
    """The ``#RRGGBB`` the pane draws *outside* screen pixels left of cell *label*'s left edge at mid-height, read from the
    pane's rendered viewport: the ring when the cell is ringed, else whatever is under it."""
    pane = page.editor.pane(side)
    rows, cols = np.nonzero(pane.mask() == label)
    view = pane.view()
    middle = view.mapFromScene(QPointF(float(cols.min()), float(rows.mean()) + 0.5))
    return view.viewport().grab().toImage().pixelColor(middle.x() - outside, middle.y()).name().upper()


def pane_at(page, side: str, timepoint: str) -> None:
    page.qtbot.waitUntil(lambda: page.editor.pane(side).timepoint() == timepoint, timeout=10000)


# ── what is outlined ────────────────────────────────────────────────────────────────────────────────────────


def test_hovering_a_cell_rings_its_parent_before_and_its_continuation_after_in_the_accent_and_dims_the_rest(page):
    page.goto(4)                                                   # 3 and 4 have just come from 2
    pane_at(page, sc.PREVIOUS, TP[3])
    pane_at(page, sc.NEXT, TP[5])
    hover(page, 20, 12)                                            # inside cell 3
    before, after = page.editor.pane(sc.PREVIOUS), page.editor.pane(sc.NEXT)
    assert (shown(page, sc.PREVIOUS), shown(page, sc.NEXT)) == ((2,), (3,))
    assert before.id_texts() == {} and after.id_texts() == {}     # a relative read alone: its id is in the caption, no pill
    linked = theme.Colors.track_linked.upper()
    division = theme.Colors.track_division.upper()
    assert before.outline_at(22, 10) == (division, 255)            # cell 2's corner at 01h30m, where it divides: its own ink
    assert before.outline_at(6, 12) == (linked, 255)               # cell 1 there: its own ink, full hue too (the veil dims it)
    assert after.outline_at(18, 10) == (linked, 255)               # cell 3's corner at 02h30m
    assert pane_ring_colour(page, sc.PREVIOUS, 2) == ACCENT        # ringed outside its edge, as the middle frame rings a pick
    assert pane_ring_colour(page, sc.NEXT, 3) == ACCENT
    assert pane_ring_colour(page, sc.PREVIOUS, 1) != ACCENT        # cell 1 is no relative
    assert said(before) == f"Previous · {TP[3]} · parent 2"       # 2 divides into 3 and 4
    assert said(after) == f"Next · {TP[5]} · cell 3"              # 3 goes on: the same track, no daughter
    assert page.editor.outline_ink_at(0, 0) is None
    hover(page, 0, 0)                                              # background: nothing is read
    assert (shown(page, sc.PREVIOUS), shown(page, sc.NEXT)) == ((), ())
    assert before.ring().is_empty() and pane_ring_colour(page, sc.PREVIOUS, 2) != ACCENT
    assert said(before) == f"Previous · {TP[3]}"


def test_the_cell_being_read_is_ringed_in_the_accent_in_the_middle_frame_too(page):
    page.goto(4)
    hover(page, 20, 12)
    assert page.editor.focus_labels() == [3]
    assert page.ring_colour(3) == ACCENT                           # two screen pixels outside cell 3's left edge, as drawn
    assert page.ring_colour(1) != ACCENT                           # cell 1 is not read
    hover(page, 0, 0)
    assert page.editor.focus_labels() == [] and page.ring_colour(3) != ACCENT


def test_a_picked_cell_outlines_its_daughters_and_keeps_doing_so_while_the_pointer_moves_over_other_cells(page):
    page.goto(3)                                                   # 01h30m: 2 is about to divide
    page.tool("Link")
    page.cell(24, 12)                                              # pick cell 2
    assert page.tools.link_child == ("001", TP[3], 2)
    assert shown(page, sc.NEXT) == (3, 4) and shown(page, sc.PREVIOUS) == (2,)      # 2 came from 2 at 01h00m
    assert page.editor.pane(sc.NEXT).id_texts() == {}
    assert pane_ring_colour(page, sc.NEXT, 3) == ACCENT and pane_ring_colour(page, sc.NEXT, 4) == ACCENT
    assert said(page.editor.pane(sc.NEXT)) == f"Next · {TP[4]} · daughters 3, 4"
    assert said(page.editor.pane(sc.PREVIOUS)) == f"Previous · {TP[2]} · cell 2"      # before it divides
    page.editor.set_colour_by_track(True)                          # redraws the outlines; the words stay
    assert said(page.editor.pane(sc.NEXT)) == f"Next · {TP[4]} · daughters 3, 4"
    page.editor.set_colour_by_track(False)
    hover(page, 8, 14)                                             # cell 1: the pick still wins over the pointer
    assert shown(page, sc.NEXT) == (3, 4)


def test_a_cell_in_one_frame_only_outlines_nothing_in_either_neighbour(page):
    page.goto(3)
    hover(page, 44, 44)                                            # cell 9
    assert page.editor.mask()[44, 44] == 9
    assert (shown(page, sc.PREVIOUS), shown(page, sc.NEXT)) == ((), ())
    assert page.editor.pane(sc.PREVIOUS).outline_at(22, 10) == (theme.Colors.track_linked.upper(), 255)   # there, full hue
    assert page.editor.pane(sc.PREVIOUS).ring().is_empty()


def test_the_first_and_last_frames_have_a_labelled_blank_not_a_picture(page):
    assert page.editor.position() == 0
    before, after = page.editor.pane(sc.PREVIOUS), page.editor.pane(sc.NEXT)
    # the words once, in the blank; the caption names the side alone (row U59: it used to repeat them)
    assert (before.blank_text(), said(before)) == ("No earlier frame", "Previous")
    assert after.blank_text() is None and after.timepoint() == TP[1]
    page.goto(11)
    pane_at(page, sc.PREVIOUS, TP[10])
    assert (after.blank_text(), said(after)) == ("No later frame", "Next")
    assert before.blank_text() is None and before.timepoint() == TP[10]
    assert after.mask() is None                                    # nothing stretched to fill the pane


def test_stepping_moves_the_whole_strip(page):
    page.goto(4)
    pane_at(page, sc.PREVIOUS, TP[3])
    page.key(Qt.Key_Right)
    _shown(page.qtbot, page.editor, TP[5])
    pane_at(page, sc.PREVIOUS, TP[4])
    pane_at(page, sc.NEXT, TP[6])
    assert said(page.editor.pane(sc.PREVIOUS)) == f"Previous · {TP[4]}"
    assert page.editor._current_caption.text() == f"Editing · {TP[5]}"


def test_the_outline_follows_the_effective_links_so_a_saved_cut_takes_the_parent_away_and_a_saved_link_gives_it_back(page):
    page.goto(4)
    hover(page, 20, 12)
    assert shown(page, sc.PREVIOUS) == (2,)                       # the pipeline's own table says 3 came from 2
    page.tool("Cut")
    page.cell(20, 12)
    (cut,) = page.track_ops()
    assert (cut["op"], cut["cell"]) == ("cut", ["001", TP[4], 3])
    page.settle(4)
    page.qtbot.waitUntil(lambda: page.editor.cell_states().get(3) == "no_parent", timeout=10000)
    hover(page, 0, 0)
    hover(page, 20, 12)
    assert shown(page, sc.PREVIOUS) == ()                         # the raw table still names 2; the corrected one does not
    page.tool("Link")
    page.cell(20, 12)
    pane_click(page, sc.PREVIOUS, 24, 12)
    page.settle(4)
    page.qtbot.waitUntil(lambda: page.editor.cell_states().get(3) == "division", timeout=10000)   # 2's daughter again
    hover(page, 0, 0)
    hover(page, 20, 12)
    assert shown(page, sc.PREVIOUS) == (2,)


# ── linking across panes ────────────────────────────────────────────────────────────────────────────────────


def _link_ops(page) -> list[dict]:
    return [{k: v for k, v in op.items() if k not in ("id", "batch", "written_at")}
            for op in page.track_ops() if op["op"] == "link"]


def test_clicking_the_parent_in_the_previous_pane_saves_the_link_the_step_back_flow_saves(page):
    page.goto(4)
    page.tool("Cut")
    page.cell(20, 12)                                              # 3 loses its parent
    page.settle(4)
    page.qtbot.waitUntil(lambda: page.editor.cell_states().get(3) == "no_parent", timeout=10000)
    page.tool("Link")
    page.cell(20, 12)                                              # the picked cell
    pane_click(page, sc.PREVIOUS, 24, 12)                          # its parent, cell 2, in the pane before it
    (across,) = _link_ops(page)
    assert {k: v for k, v in across.items() if k != "frames"} == {
        "op": "link", "parent": ["001", TP[3], 2], "child": ["001", TP[4], 3], "source": "all-well"}
    assert set(across["frames"]) == {TP[3], TP[4]}
    assert page.editor.message_text() == f"Linked cell 2 at {TP[3]} to its daughter 3 at {TP[4]}."
    assert page.tools.link_child is None
    page.settle(4)
    page.qtbot.waitUntil(lambda: page.editor.cell_states().get(3) == "division", timeout=10000)   # 2's daughter again
    # the same two cells by the step-back flow: undo, then pick 3, step back, click 2
    assert page.tools.undo()
    page.settle(4)
    page.qtbot.waitUntil(lambda: page.editor.cell_states().get(3) == "no_parent", timeout=10000)
    assert _link_ops(page) == [] and page.tools.tool == "Link"      # still armed: undo does not put the tool down
    page.cell(20, 12)
    page.key(Qt.Key_Left)
    _shown(page.qtbot, page.editor, TP[3])
    page.cell(24, 12)
    assert _link_ops(page) == [across]


def test_clicking_a_daughter_in_the_next_pane_links_it_to_the_picked_cell(page):
    page.goto(8)
    page.tool("Cut")
    page.cell(17, 12)                                              # 5 loses its parent, 3
    page.settle(8)
    page.qtbot.waitUntil(lambda: page.editor.cell_states().get(5) == "no_parent", timeout=10000)
    page.goto(7)
    page.tool("Link")
    page.cell(20, 12)                                              # pick 3 at 03h30m
    assert shown(page, sc.NEXT) == (6,)                            # 5's link was cut, so only 6 is 3's daughter now
    pane_click(page, sc.NEXT, 17, 12)                              # click cell 5 in the next pane
    (op,) = _link_ops(page)
    assert op["parent"] == ["001", TP[7], 3] and op["child"] == ["001", TP[8], 5] and set(op["frames"]) == {TP[7], TP[8]}
    assert page.editor.message_text() == f"Linked cell 3 at {TP[7]} to its daughter 5 at {TP[8]}."
    page.settle(7)
    hover(page, 0, 0)
    page.qtbot.waitUntil(lambda: shown(page, sc.NEXT) == (), timeout=10000)
    assert page.tools.tool == "Link"
    page.cell(20, 12)
    page.qtbot.waitUntil(lambda: shown(page, sc.NEXT) == (5, 6), timeout=10000)      # the saved link is read back


def test_link_with_nothing_picked_or_a_click_on_background_in_a_pane_writes_nothing_and_says_why(page):
    page.goto(4)
    page.tool("Link")
    pane_click(page, sc.PREVIOUS, 24, 12)
    assert page.editor.message_text() == (
        "Link: click a cell in the middle frame first, then its parent in the previous frame or its daughter in the next.")
    page.cell(20, 12)
    pane_click(page, sc.PREVIOUS, 60, 60)                          # background of the previous pane
    assert page.editor.message_text() == "There is no cell there."
    assert page.track_ops() == [] and page.tools.link_child == ("001", TP[4], 3)


def test_a_link_the_store_refuses_is_refused_across_panes_too_with_its_reason_and_nothing_is_written(page):
    page.goto(4)
    page.tool("Link")
    page.cell(20, 12)                                              # cell 3 at 02h00m
    pane_click(page, sc.PREVIOUS, 24, 12)                          # cell 2 at 01h30m: the pipeline already linked them
    assert page.editor.message_text() == "Not saved: The link is already there."
    assert page.track_ops() == [] and page.tools.link_child == ("001", TP[4], 3)      # the pick stays for another try


# ── read-only ───────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("tool", ["Draw", "Redraw", "Erase cell", "Merge", "Cut", "Remove from tracks"])
@pytest.mark.parametrize("side,row,col", [(sc.PREVIOUS, 24, 12), (sc.NEXT, 20, 12)])
def test_a_click_in_a_neighbouring_pane_does_nothing_but_say_why_for_every_tool_but_link(page, tool, side, row, col):
    page.goto(4)
    pane_at(page, sc.PREVIOUS, TP[3])
    pane_at(page, sc.NEXT, TP[5])
    page.tool(tool)
    pane_click(page, side, row, col)
    assert page.editor.message_text() == f"The {side} frame is read-only for {tool}: click the middle frame to use it."
    assert page.mask_ops() == [] and page.track_ops() == []
    assert page.tools.vertices() == [] and page.tools.picked() == [] and page.tools.link_child is None
    assert page.editor.mask()[20, 12] == 3                         # the picture is untouched


def test_with_no_tool_armed_a_click_on_a_cell_in_a_pane_goes_to_that_cell_and_follows_it_and_writes_nothing(page):
    """The Cells view's browsing: a daughter in the next pane (or a parent in the previous) is the cell to look at next. Its
    frame becomes the middle one with that cell pinned, and the page follows the track that holds it."""
    page.goto(4)
    pane_at(page, sc.NEXT, TP[5])
    pane_click(page, sc.NEXT, 20, 12)                              # nucleus 3 at 02h30m
    page.settle(5)
    assert page.editor.focus_label() == 3
    st = page.ctx.state.feature_slice("tracking")
    cells = st.data["A01"].cells
    track = int(cells[(cells["timepoint"] == TP[5]) & (cells["nucleus_id"] == 3)].iloc[0]["track_id"])
    assert (st.focus, st.frame) == (("A01", track), TP[5])
    assert page.mask_ops() == [] and page.track_ops() == []


# ── one zoom and one pan ────────────────────────────────────────────────────────────────────────────────────


def _centre(view) -> QPointF:
    return view.mapToScene(view.viewport().rect().center())


def test_zooming_and_panning_the_middle_frame_moves_the_neighbours_with_it(page):
    """Row U71: a neighbour is drawn at the middle frame's own scale (never below its own fit), centred, with no cell read, on
    the point the middle frame is centred on; so a pan of the middle frame pans both neighbours."""
    page.editor.show()
    page.goto(4)
    pane_at(page, sc.PREVIOUS, TP[3])
    canvas, panes = page.canvas, [page.editor.pane(s) for s in sc.SIDES]
    hover(page, 63, 63)                                            # no cell is read
    wheel = QWheelEvent(QPointF(canvas.viewport().rect().center()), QPointF(canvas.viewport().rect().center()), QPoint(0, 0),
                        QPoint(0, 240), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(canvas.viewport(), wheel)               # two notches in, as a wheel does
    assert not canvas.fitted
    for pane in panes:
        assert pane.view().transform().m11() == pytest.approx(canvas.transform().m11(), rel=1e-6)
        assert pane.around() == sc.AROUND_VIEW
    canvas.zoom_by(2)
    canvas.horizontalScrollBar().setValue(canvas.horizontalScrollBar().maximum())      # pan to the right edge
    canvas.verticalScrollBar().setValue(0)                                              # and the top
    want = _centre(canvas)
    assert want.x() > 40 and want.y() < 20                         # it did move, to the right and up
    for pane in panes:
        view = pane.view()
        got = _centre(view)
        half_wide = view.viewport().width() / view.transform().m11() / 2.0
        half_tall = view.viewport().height() / view.transform().m11() / 2.0
        # a pane cannot centre nearer the field's edge than half its own size: it stops there
        assert got.x() == pytest.approx(min(want.x(), 64 - half_wide), abs=1.0)
        assert got.y() == pytest.approx(max(want.y(), half_tall), abs=1.0)


def test_a_wheel_over_a_neighbouring_pane_zooms_the_middle_frame(page):
    page.editor.show()
    page.goto(4)
    pane_at(page, sc.NEXT, TP[5])
    view = page.editor.pane(sc.NEXT).view()
    before = page.canvas.transform().m11()
    wheel = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, 120), Qt.NoButton, Qt.NoModifier,
                        Qt.NoScrollPhase, False)
    QApplication.sendEvent(view.viewport(), wheel)
    assert page.canvas.transform().m11() == pytest.approx(before * 1.25, rel=1e-6) and not page.canvas.fitted


def test_fit_scale_is_what_fit_in_view_leaves_the_transform_at(page):
    page.editor.show()
    for view in (page.canvas, page.editor.pane(sc.PREVIOUS).view()):
        rect = view.sceneRect()
        view.fitInView(rect, Qt.KeepAspectRatio)
        assert view.transform().m11() == pytest.approx(
            sc.fit_scale(view.viewport().width(), view.viewport().height(), int(rect.width()), int(rect.height())))
