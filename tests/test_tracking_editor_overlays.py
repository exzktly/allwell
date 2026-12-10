"""Rows U10, U12 to U16: what the editor lays over and does with its three frames, driven by real events on the real editor.

J13's tracked dataset in field 001, opened through the page's real *Correct tracks* menu (``tests.test_tracking_editor_tools.Page``).
The script (see ``tests/test_tracking_editor_strip.py``): index ``i`` is ``i`` half hours; cell 1 lives the whole movie at
``(8, 8 + 2i)``; 2 lives indices 0 to 3 at ``(24, 12)`` and divides at index 4 into 3 at ``(20, 12)`` and 4 at ``(30, 12)``; 8 lives
indices 0 to 7 at ``(44, 24)``; 9 lives at index 3 alone at ``(44, 44)``, so at index 4 it is a cell the links lost. A cell is a
5 x 5 square of its own label, so its top-left outline pixel is two rows and two columns before its centre. The raw picture is
bright (1000 + 100 i) inside every cell and dark (100) outside, which the editor scales to 255 and 0.

Tracks (from the effective links): cell 1 is track 1, cell 2 track 2, cell 8 track 4; 3 and 4 are tracks 6 and 7.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QFocusEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from review.features.tracking import editor_tools_compute as tc
from review.features.tracking import overlay_compute as oc
from review.features.tracking import strip_compute as sc
from tests.test_tracking_editor import _shown
from tests.test_tracking_editor_strip import _link_ops, hover, pane_at, pane_click, shown  # noqa: F401
from tests.test_tracking_editor_tools import TP, Page, clean_memo, desk, page  # noqa: F401 — fixtures
from ui import theme
from widgets.menu_marks import is_current

pytest.importorskip("tifffile")

ACCENT2 = theme.Colors.accent2.upper()   # the old peek ink; see PEEK for the one in use
PEEK = theme.Colors.peek_outline.upper()
WARN = theme.Colors.warn.upper()
SUCCESS = theme.Colors.success.upper()
PALETTE = [c.upper() for c in theme.Colors.trace]


def _ready(page, index: int = 4) -> None:
    """The editor on show at frame *index*, its two neighbours drawn."""
    page.editor.show()
    page.goto(index)
    pane_at(page, sc.PREVIOUS, TP[index - 1])
    pane_at(page, sc.NEXT, TP[index + 1])
    page.qtbot.waitUntil(lambda: page.editor.pane(sc.NEXT).view().viewport().width() > 100, timeout=10000)


def _mouse(widget, kind, pos, buttons=Qt.NoButton) -> None:
    point = QPointF(pos)
    button = Qt.LeftButton if kind != QEvent.MouseMove else Qt.NoButton
    QApplication.sendEvent(widget, QMouseEvent(kind, point, point, button, buttons, Qt.NoModifier))


def drag(page, start: QPoint, delta: QPoint, release: bool = True) -> None:
    """A left press at *start* on the middle frame, the pointer moved by *delta* (in two moves, as a hand does), and released."""
    view = page.canvas.viewport()
    _mouse(view, QEvent.MouseButtonPress, start, Qt.LeftButton)
    for share in (0.5, 1.0):
        _mouse(view, QEvent.MouseMove, start + QPoint(int(delta.x() * share), int(delta.y() * share)), Qt.LeftButton)
    if release:
        _mouse(view, QEvent.MouseButtonRelease, start + delta, Qt.NoButton)


def pane_move(page, side: str, row: int, col: int) -> None:
    view = page.editor.pane(side).view()
    _mouse(view.viewport(), QEvent.MouseMove, view.mapFromScene(QPointF(col + 0.5, row + 0.5)))


def _centre(view) -> QPointF:
    return view.mapToScene(view.viewport().rect().center())


def _brightness(view, row: int, col: int) -> int:
    """The red channel of the rendered viewport at the middle of pixel ``(row, col)`` of the label image."""
    spot = view.mapFromScene(QPointF(col + 0.5, row + 0.5))
    assert view.viewport().rect().contains(spot), "the sampled pixel is outside the pane"
    return view.viewport().grab().toImage().pixelColor(spot).red()


# ── U10: dim properly ───────────────────────────────────────────────────────────────────────────────────────


def test_a_neighbouring_cell_that_is_not_a_relative_is_darkened_in_the_picture_and_a_relative_is_not(page):
    _ready(page)
    pane = page.editor.pane(sc.PREVIOUS)
    # Three frames of one size, fitted: each neighbour shows the whole field (row U71: beside a large middle frame it shows
    # only the region around the cell read), at about five screen pixels to a pixel, so a cell's middle is neither outline nor id.
    page.editor.set_equal_frames(True)
    page.qtbot.wait(50)
    view = pane.view()
    want_dim = round(255 * (1 - oc.veil_alpha() / 255))            # black at the veil's opacity over a 255 cell
    assert want_dim == 89
    hover(page, 0, 0)                                              # nothing is read: every cell of the pane is dimmed
    assert pane.shown_labels() == () and pane.veil_at(23, 11) == oc.veil_alpha()
    assert abs(_brightness(view, 23, 11) - 89) <= 2
    hover(page, 20, 12)                                            # cell 3 is read: its parent, 2, is a relative
    assert pane.shown_labels() == (2,) and pane.veil_at(23, 11) == 0
    assert _brightness(view, 23, 11) >= 253                        # the picture itself, undimmed
    hover(page, 8, 16)                                             # cell 1 is read: cell 2 is no relative any more
    assert pane.shown_labels() == (1,)
    assert abs(_brightness(view, 23, 11) - 89) <= 2


def test_the_background_of_a_neighbour_is_left_as_it_is_and_the_next_pane_dims_too(page):
    _ready(page)
    page.editor.set_equal_frames(True)                             # the whole field in the pane (see the test above)
    page.qtbot.wait(50)
    after = page.editor.pane(sc.NEXT)
    hover(page, 20, 12)                                            # 3 at 02h00m: its continuation 3 is the relative at 02h30m
    assert after.shown_labels() == (3,)
    assert after.veil_at(8, 18) == oc.veil_alpha()                 # cell 1 at 02h30m, not a relative
    assert after.veil_at(20, 12) == 0                              # cell 3: the relative
    assert after.veil_at(60, 60) == 0                              # background
    assert _brightness(after.view(), 60, 60) == 0
    assert abs(_brightness(after.view(), 8, 18) - 89) <= 2         # cell 1's middle, dimmed in what is drawn


# ── U11: bigger neighbours ──────────────────────────────────────────────────────────────────────────────────


def test_the_strip_is_laid_out_one_to_three_to_one(page):
    _ready(page)
    # 1 : 3 : 1 is the strip's layout when its width binds; with the lineage band open this screen's strip is bound by its height
    # and the neighbours grow toward NEIGHBOUR_MAX (``test_tracking_editor_strip_fits_a_desk.py``), so the band is folded here.
    band = page.editor.lineage_band()
    try:
        band.set_open(False)
        page.qtbot.waitUntil(lambda: not band.isVisible(), timeout=5000)
        page.qtbot.wait(50)
        left, middle, right = page.editor.pane(sc.PREVIOUS).width(), page.canvas.width(), page.editor.pane(sc.NEXT).width()
        assert middle / left == pytest.approx(3.0, rel=0.02) and middle / right == pytest.approx(3.0, rel=0.02)
    finally:
        band.set_open(True)


# ── U12: drag to pan ────────────────────────────────────────────────────────────────────────────────────────


def test_a_drag_past_the_threshold_pans_the_middle_frame_by_the_distance_dragged_and_the_neighbours_follow(page):
    _ready(page)
    page.canvas.zoom_by(6, about_centre=True)
    canvas = page.canvas
    scale = canvas.transform().m11()
    before = _centre(canvas)
    start = canvas.viewport().rect().center()
    drag(page, start, QPoint(60, 0))
    assert canvas.panning() is False                               # released
    after = _centre(canvas)
    assert after.x() - before.x() == pytest.approx(-60 / scale, abs=1.5 / scale)    # the picture follows the hand: centre goes left
    assert after.y() == pytest.approx(before.y(), abs=1.5 / scale)
    for side in sc.SIDES:
        assert _centre(page.editor.pane(side).view()).x() == pytest.approx(after.x(), abs=1.0)
    drag(page, start, QPoint(0, 40))                               # and down: the centre goes up
    assert _centre(canvas).y() - after.y() == pytest.approx(-40 / scale, abs=1.5 / scale)
    assert page.track_ops() == [] and page.mask_ops() == []


def test_the_threshold_is_the_platforms_drag_distance_and_the_pointer_counts_straight_line_travel(page):
    _ready(page)
    t = page.canvas.drag_threshold()
    assert t == QApplication.startDragDistance() and t >= 4
    page.canvas.zoom_by(6, about_centre=True)
    start = page.canvas.viewport().rect().center()
    before = _centre(page.canvas)
    drag(page, start, QPoint(t - 1, 0))                            # one pixel short: a click
    assert _centre(page.canvas).x() == pytest.approx(before.x(), abs=1e-6)
    drag(page, start, QPoint(t, 0))                                # the threshold: a drag
    assert _centre(page.canvas).x() < before.x() - 0.5 * t / page.canvas.transform().m11()


def test_a_click_with_a_few_pixels_of_wobble_still_lands_its_draw_vertex_where_the_button_went_down(page):
    _ready(page)                                                   # fitted: about 7 pixels to a pixel of the label image
    page.tool("Draw")
    press = page.at(30.0, 30.0)
    t = page.canvas.drag_threshold()
    drag(page, press, QPoint(t - 1, 0))                            # released a pixel and more of the label image to the right
    assert page.tools.vertices() == [[30, 30]]                     # where it went down, not where it came up
    drag(page, page.at(40.0, 40.0), QPoint(t, 0))                  # a drag with Draw armed places nothing
    assert page.tools.vertices() == [[30, 30]]
    page.click(38, 30)                                             # and the ordinary click still places its vertex
    assert page.tools.vertices() == [[30, 30], [38, 30]]


def test_a_drag_never_picks_a_cell_and_a_click_with_a_tool_armed_still_does(page):
    _ready(page)
    page.tool("Redraw")
    drag(page, page.at(12.5, 20.5), QPoint(page.canvas.drag_threshold() + 5, 0))      # starts on cell 3
    assert page.tools.picked() == []
    page.cell(20, 12)
    assert page.tools.picked() == [3]


# ── U13: ghosts of lost cells ───────────────────────────────────────────────────────────────────────────────


def test_a_cell_of_the_previous_frame_with_no_daughter_here_is_a_dashed_question_mark_ghost_at_its_old_place(page):
    _ready(page)
    assert page.editor.ghost_labels() == [9]
    assert page.editor.ghost_texts() == {9: "?"}
    assert page.editor.ghost_outline_at(42, 42) == (WARN, 255)     # cell 9's corner at 01h30m
    assert page.editor.ghost_outline_at(42, 44) == (WARN, 255)     # its edge is whole here: the dashes are the view's, in screen pixels (test_tracking_editor_crisp.py)
    assert page.editor.ghost_outline_at(44, 44) is None            # the inside is not outlined
    assert page.editor.outline_ink_at(42, 42) is None              # it is no cell of this frame
    assert 9 not in page.editor.cell_states() and page.editor.mask()[44, 44] == 0
    page.goto(5)                                                   # every cell of 02h00m has a daughter at 02h30m
    assert page.editor.ghost_labels() == [] and page.editor.ghost_texts() == {}
    page.goto(0)
    assert page.editor.ghost_labels() == []                        # nothing before the first frame


def test_a_ghost_is_no_cell_for_any_tool_to_pick(page):
    _ready(page)
    page.tool("Draw")
    page.cell(44, 44)                                              # Draw places its vertex on a ghost as anywhere else
    assert page.tools.vertices() in ([[44, 44]], [[45, 45]])        # the corner of pixel 44 the zoom rounds the click to
    for tool in ("Redraw", "Erase cell", "Merge", "Cut", "Remove from tracks"):
        page.tool(tool)
        page.cell(44, 44)
        assert page.editor.message_text() == "There is no cell there."
        assert page.tools.picked() == [] and page.tools.link_child is None
        assert page.mask_ops() == [] and page.track_ops() == []


def test_with_link_armed_and_no_child_picked_a_click_on_a_ghost_says_what_to_do_first(page):
    _ready(page)
    page.tool("Link")
    page.cell(44, 44)
    assert page.editor.message_text() == "Link: click a cell in this frame first, then the dashed outline of the cell it came from."
    assert page.track_ops() == [] and page.tools.link_child is None


def test_clicking_a_ghost_with_a_child_picked_saves_the_link_the_previous_pane_click_saves_and_the_ghost_goes(page):
    _ready(page)
    page.tool("Cut")
    page.cell(44, 24)                                              # 8 loses its parent: cell 8 of 01h30m has lost its daughter too
    page.settle(4)
    page.qtbot.waitUntil(lambda: page.editor.cell_states().get(8) == "no_parent", timeout=10000)
    assert page.editor.ghost_labels() == [8, 9]                    # the cut made cell 8 of 01h30m a lost cell as well
    page.tool("Link")
    page.cell(44, 24)                                              # pick 8 at 02h00m
    assert page.tools.link_child == ("001", TP[4], 8)
    page.cell(44, 44)                                              # the dashed ghost of cell 9
    (op,) = _link_ops(page)
    assert {k: v for k, v in op.items() if k != "frames"} == {
        "op": "link", "parent": ["001", TP[3], 9], "child": ["001", TP[4], 8], "source": "all-well"}
    assert set(op["frames"]) == {TP[3], TP[4]}
    assert page.editor.message_text() == f"Linked cell 9 at {TP[3]} to its daughter 8 at {TP[4]}."
    page.settle(4)
    page.qtbot.waitUntil(lambda: page.editor.cell_states().get(8) == "linked", timeout=10000)
    assert page.editor.ghost_labels() == [8]                       # 9 has a daughter now; 8 of 01h30m is still lost
    assert page.tools.undo()                                       # the same link a click in the previous pane writes
    page.settle(4)
    page.qtbot.waitUntil(lambda: page.editor.ghost_labels() == [8, 9], timeout=10000)
    page.cell(44, 24)
    pane_click(page, sc.PREVIOUS, 44, 44)
    (again,) = _link_ops(page)
    assert {k: v for k, v in again.items() if k not in ("id", "batch", "written_at")} == {
        k: v for k, v in op.items() if k not in ("id", "batch", "written_at")}


def test_a_ghost_never_covers_a_real_cell(page):
    _ready(page)
    page.editor._ghosts, page.editor._previous_mask = [3], page.editor.mask()      # a ghost drawn where cell 3 is
    assert page.editor.ghost_at(12.5, 20.5) == 0                   # the cell wins
    page.editor._previous_mask = page.editor.mask().copy()
    page.editor._previous_mask[0:4, 0:4] = 3
    assert page.editor.ghost_at(1.5, 1.5) == 3                     # over background it is the ghost


# ── U14: the rubber band ────────────────────────────────────────────────────────────────────────────────────


def _armed(page) -> QPoint:
    """Link armed and cell 3 of 02h00m picked: where its rubber band starts in the editor's coordinates."""
    _ready(page)
    page.tool("Link")
    page.cell(20, 12)
    assert page.tools.link_child == ("001", TP[4], 3)
    return page.canvas.viewport().mapTo(page.editor, page.canvas.mapFromScene(QPointF(12.5, 20.5)))


def test_a_line_runs_from_the_picked_cell_to_the_pointer_and_the_cell_a_click_would_name_is_outlined(page):
    start = _armed(page)
    assert page.editor.rubber_line() is None                       # nothing until the pointer moves
    pane_move(page, sc.PREVIOUS, 24, 12)                           # over cell 2 of 01h30m
    view = page.editor.pane(sc.PREVIOUS).view()
    end = view.viewport().mapTo(page.editor, view.mapFromScene(QPointF(12.5, 24.5)))
    line = page.editor.rubber_line()
    assert line[1] == end
    left = page.canvas.viewport().mapTo(page.editor, page.canvas.mapFromScene(QPointF(10.0, 20.5)))    # cell 3's left edge, 5 px wide at 02h00m
    assert abs(line[0].x() - left.x()) <= 1 and line[0].x() < start.x()      # to the pixel the view rounds the edge to
    assert line[0] != start                                        # it leaves the cell at its edge and does not run through its id
    assert end.x() < start.x()                                     # it reaches into the previous pane
    assert page.editor.rubber_target() == ("previous", 2)
    before = page.editor.pane(sc.PREVIOUS)
    assert before.target_label() == 2 and before.target_outline_at(22, 10) == (SUCCESS, 255)
    assert before.target_outline_at(24, 12) is None
    assert page.editor.pane(sc.NEXT).target_label() == 0
    pane_move(page, sc.PREVIOUS, 60, 60)                           # background of the pane: the line follows, no cell is named
    assert page.editor.rubber_target() is None and before.target_label() == 0 and page.editor.rubber_line() is not None
    pane_move(page, sc.NEXT, 20, 12)                               # the pane after: 3 at 02h30m would be the daughter
    assert page.editor.rubber_target() == ("next", 3) and page.editor.pane(sc.NEXT).target_label() == 3
    assert before.target_label() == 0
    hover(page, 44, 44)                                            # the ghost of 9 in the middle frame
    assert page.editor.rubber_target() == ("ghost", 9)
    hit = page.editor._ghost_hit.pixmap().toImage()
    assert hit.pixelColor(42, 42).name().upper() == SUCCESS and hit.pixelColor(42, 42).alpha() == 255
    hover(page, 0, 0)
    assert page.editor.rubber_target() is None and page.editor._ghost_hit.pixmap().isNull()


@pytest.mark.parametrize("how", ["escape", "tool", "step", "zoom"])
def test_the_line_is_cleared_by_escape_by_another_tool_by_stepping_and_by_zooming(page, how):
    _armed(page)
    pane_move(page, sc.PREVIOUS, 24, 12)
    assert page.editor.rubber_line() is not None and page.editor.rubber_target() == ("previous", 2)
    if how == "escape":
        page.key(Qt.Key_Escape)
    elif how == "tool":
        page.tool("Cut")
    elif how == "zoom":
        page.canvas.zoom_by(1, about_centre=True)                  # the cell it started from is somewhere else now
    else:
        page.key(Qt.Key_Right)
        _shown(page.qtbot, page.editor, TP[5])
    assert page.editor.rubber_line() is None and page.editor.rubber_target() is None
    assert page.editor.pane(sc.PREVIOUS).target_label() == 0
    if how != "zoom":
        pane_move(page, sc.PREVIOUS, 24, 12)                       # and it does not come back by itself
        assert page.editor.rubber_line() is None


def test_the_line_is_drawn_only_while_link_is_armed_with_a_child_picked_on_this_frame(page):
    _ready(page)
    pane_move(page, sc.PREVIOUS, 24, 12)
    assert page.editor.rubber_line() is None                       # no tool
    page.tool("Link")
    pane_move(page, sc.PREVIOUS, 24, 12)
    assert page.editor.rubber_line() is None                       # Link, nothing picked
    page.cell(20, 12)
    page.key(Qt.Key_Left)                                          # the step-back flow: the child stays picked, on another frame
    _shown(page.qtbot, page.editor, TP[3])
    pane_move(page, sc.PREVIOUS, 24, 12)
    assert page.tools.link_child == ("001", TP[4], 3) and page.editor.rubber_line() is None
    page.key(Qt.Key_Right)
    _shown(page.qtbot, page.editor, TP[4])
    pane_at(page, sc.PREVIOUS, TP[3])
    pane_move(page, sc.PREVIOUS, 24, 12)
    assert page.editor.rubber_line() is not None                   # back on the child's frame


# ── U15: colour by track ────────────────────────────────────────────────────────────────────────────────────


def test_the_t_key_colours_every_cell_by_its_track_the_same_in_all_three_panes_and_back(page):
    _ready(page)
    editor = page.editor
    assert not editor.colour_by_track() and editor.outline_ink_at(6, 14) == theme.Colors.track_linked.upper()
    by_state, by_track = editor.header().color_actions()
    assert is_current(by_state) and "Hold P" in by_state.toolTip()
    page.key(Qt.Key_T)
    assert editor.colour_by_track() and is_current(by_track)
    before, after = editor.pane(sc.PREVIOUS), editor.pane(sc.NEXT)
    # cell 1 is track 1 in all three frames: one colour, the palette's second entry, at full opacity in the neighbours too
    assert editor.outline_ink_at(6, 14) == PALETTE[1]
    assert before.outline_at(6, 12) == (PALETTE[1], 255)
    assert after.outline_at(6, 16) == (PALETTE[1], 255)
    assert editor.id_ink(1) == PALETTE[1]
    # cell 4 is track 7: another colour, again the same in the middle frame and the next
    assert editor.outline_ink_at(28, 10) == PALETTE[7] != PALETTE[1]
    assert after.outline_at(28, 10) == (PALETTE[7], 255)
    assert editor.id_ink(4) == PALETTE[7]
    assert len({PALETTE[1], PALETTE[7], editor.outline_ink_at(18, 10)}) == 3     # cell 3 (track 6) is a third colour
    assert editor.outline_ink_at(18, 10) == PALETTE[6]
    page.key(Qt.Key_Right)                                         # the choice survives a step, and the colours follow the tracks
    _shown(page.qtbot, editor, TP[5])
    assert editor.colour_by_track() and editor.outline_ink_at(6, 16) == PALETTE[1] and editor.outline_ink_at(28, 10) == PALETTE[7]
    page.key(Qt.Key_T)
    assert not editor.colour_by_track() and is_current(by_state)
    assert editor.outline_ink_at(6, 16) == theme.Colors.track_linked.upper()


def test_the_view_menu_entry_does_what_the_key_does(page):
    _ready(page)
    link_state, track = page.editor.header().color_actions()
    track.trigger()
    assert page.editor.colour_by_track() and page.editor.outline_ink_at(6, 14) == PALETTE[1]
    assert page.editor.pane(sc.PREVIOUS).outline_at(6, 12) == (PALETTE[1], 255)
    link_state.trigger()
    assert page.editor.outline_ink_at(6, 14) == theme.Colors.track_linked.upper()


def test_t_is_not_a_tool_key_and_a_tool_key_still_arms_its_tool(page):
    assert Qt.Key_T not in [getattr(Qt, f"Key_{letter}") for letter in tc.SHORTCUTS.values()]
    assert Qt.Key_P not in [getattr(Qt, f"Key_{letter}") for letter in tc.SHORTCUTS.values()]
    _ready(page)
    page.key(Qt.Key_T)
    page.key(Qt.Key_L)
    assert page.tools.tool == "Link" and page.editor.colour_by_track()


# ── U16: hold to peek ───────────────────────────────────────────────────────────────────────────────────────


def test_the_previous_frames_outlines_are_on_the_middle_frame_while_p_is_held_and_gone_when_it_is_released(page):
    _ready(page)
    editor = page.editor
    assert editor.onion_outline_at(26, 10) is None and not editor.peeking()
    page.qtbot.keyPress(page.canvas, Qt.Key_P)
    assert editor.peeking()
    assert editor.onion_outline_at(26, 10) == (PEEK, oc.ONION_ALPHA)       # cell 2's bottom-left corner at 01h30m, where 02h00m has no cell
    assert editor.onion_outline_at(42, 42) == (PEEK, oc.ONION_ALPHA)       # and the lost cell 9's
    assert editor.onion_outline_at(24, 12) is None                            # outlines only
    assert editor.outline_ink_at(26, 10) is None and editor.outline_ink_at(6, 14) == theme.Colors.track_linked.upper()
    assert not editor._onion_item.pixmap().isNull()
    page.qtbot.keyRelease(page.canvas, Qt.Key_P)
    assert not editor.peeking() and editor.onion_outline_at(26, 10) is None and editor._onion_item.pixmap().isNull()


def test_the_overlay_follows_a_step_made_while_the_key_is_held_and_has_no_effect_on_picking(page):
    _ready(page)
    page.qtbot.keyPress(page.canvas, Qt.Key_P)
    page.tool("Redraw")
    page.cell(20, 12)
    assert page.tools.picked() == [3]                              # the click went to the cell under it, overlay or no
    page.key(Qt.Key_Escape)
    page.key(Qt.Key_Right)
    _shown(page.qtbot, page.editor, TP[5])
    assert page.editor.peeking()
    assert page.editor.onion_outline_at(18, 10) == (PEEK, oc.ONION_ALPHA)  # cell 3 of 02h00m is the previous frame's now
    assert page.editor.onion_outline_at(26, 10) is None                       # and cell 2 of 01h30m is not
    page.qtbot.keyRelease(page.canvas, Qt.Key_P)
    assert page.editor.onion_outline_at(18, 10) is None
    assert page.track_ops() == [] and page.mask_ops() == []


def test_a_key_still_held_when_the_canvas_loses_focus_does_not_leave_the_overlay_on(page):
    _ready(page)
    page.qtbot.keyPress(page.canvas, Qt.Key_P)
    assert page.editor.peeking()
    QApplication.sendEvent(page.canvas, QFocusEvent(QEvent.FocusOut))
    assert not page.editor.peeking() and page.editor.onion_outline_at(26, 10) is None


def test_the_first_frame_has_nothing_to_peek_at(page):
    page.editor.show()
    page.qtbot.keyPress(page.canvas, Qt.Key_P)
    assert page.editor.peeking() and page.editor.onion_outline_at(26, 10) is None
    page.qtbot.keyRelease(page.canvas, Qt.Key_P)
