"""The Tracking page's Cells view (the view tab, the Edit switch, one-click following, one focus with the Segmentation
page), driven through the page's real builder and the view's real controls.

The page is J13's tracked dataset (``tests/fixtures/tracked_dataset.py``), opened with ``tests.test_tracking_viewer._open``,
and the Cells view is reached the way a person reaches it: its tab on the page's view bar. What is asserted is what leaves
the view: the page's focus (``state.focus`` / ``state.frame``), the app's focused cell, the status line, the tools a key arms
and the widgets on show.

The script (nuclei are 5 x 5 squares of their own label, centre ``(row, col)``): 2 at ``(24, 12)`` for frames 0 to 3,
dividing into 3 at ``(20, 12)`` (frames 4 to 7) and 4 at ``(30, 12)`` (frames 4 to 11). Frame ``i`` is ``i`` half hours.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, Qt

from tests.test_tracking_editor_tools import TP, clean_memo, desk  # noqa: F401 — fixtures
from tests.test_tracking_viewer import _open

pytest.importorskip("tifffile")


class Cells:
    """The page with its Cells tab chosen, and the ways a person drives it."""

    def __init__(self, qtbot, tmp_path) -> None:
        from review.features.tracking.state import VIEWS

        self.qtbot = qtbot
        self.ctx, self.st, self.ds = _open(qtbot, tmp_path)
        bar = self.ctx.widgets.get("_tr_view_bar")
        bar.setCurrentIndex(VIEWS.index("cells"))
        self.editor = self.ctx.widgets.get("_tr_editor")
        qtbot.waitUntil(lambda: self.editor.shown_timepoint() is not None and self.editor.mask() is not None,
                        timeout=10000)
        self.canvas = self.editor.canvas()

    def goto(self, index: int) -> None:
        self.editor.set_position(index)
        self.qtbot.waitUntil(lambda: self.editor.shown_timepoint() == TP[index] and self.editor.mask() is not None,
                             timeout=10000)

    def cell(self, row: int, col: int) -> None:
        """Click the centre of the middle frame's pixel at ``(row, col)``."""
        self.qtbot.mouseClick(self.canvas.viewport(), Qt.LeftButton,
                              pos=self.canvas.mapFromScene(QPointF(col + 0.5, row + 0.5)))

    def key(self, key) -> None:
        self.qtbot.keyClick(self.canvas, key)

    def view(self, name: str) -> None:
        from review.features.tracking.state import VIEWS

        self.ctx.widgets.get("_tr_view_bar").setCurrentIndex(VIEWS.index(name))

    def track_of(self, timepoint: str, nucleus: int) -> int:
        cells = self.st.data["A01"].cells
        return int(cells[(cells["timepoint"] == timepoint) & (cells["nucleus_id"] == nucleus)].iloc[0]["track_id"])


@pytest.fixture
def cells(qtbot, tmp_path):
    return Cells(qtbot, tmp_path)


def _tool_row(editor) -> list:
    header = editor.header()
    return [*(editor.tools().button(t) for t in ("Draw", "Link")), header.undo_button, header.redo_button,
            header.save_chip()]


# ── the view is a tab of the page ───────────────────────────────────────────────────────────────────────


def test_the_cells_tab_shows_the_first_tracked_field_of_the_selection_with_every_cell_outlined(cells):
    from review.features.tracking import cells_view

    assert cells.editor is not None and cells.editor.parent() is cells.ctx.widgets.get(cells_view.HOST_KEY)
    assert (cells.editor.well, cells.editor.fov) == ("A01", "001") and cells.editor.shown_timepoint() == TP[0]
    assert cells.editor.isVisible() and cells.st.view == "cells"


# ── the Edit switch ─────────────────────────────────────────────────────────────────────────────────────


def test_the_view_opens_with_editing_off_no_tools_shown_and_the_tool_keys_arming_nothing(cells):
    from review.features.tracking import editor_view

    editor = cells.editor
    assert not editor.editing() and not editor.header().edit_button().isChecked()
    assert [w.isVisible() for w in _tool_row(editor)] == [False] * 5
    assert editor.notice_text() == editor_view.VIEW_HINT
    for key in (Qt.Key_D, Qt.Key_L, Qt.Key_X, Qt.Key_M):
        cells.key(key)
        assert editor.tools().tool is None
    editor.tools().select("Draw")                                     # nor does a call from anywhere else
    assert editor.tools().tool is None


def test_the_edit_switch_shows_the_tools_and_lets_the_keys_arm_them_and_turning_it_off_drops_the_armed_tool(cells):
    editor = cells.editor
    cells.qtbot.mouseClick(editor.header().edit_button(), Qt.LeftButton)
    assert editor.editing() and [w.isVisible() for w in _tool_row(editor)] == [True] * 5
    cells.key(Qt.Key_D)
    assert editor.tools().tool == "Draw"
    cells.qtbot.mouseClick(editor.header().edit_button(), Qt.LeftButton)
    assert not editor.editing() and editor.tools().tool is None
    assert [w.isVisible() for w in _tool_row(editor)] == [False] * 5


def test_leaving_the_tab_turns_editing_off_and_coming_back_finds_it_off(cells):
    editor = cells.editor
    cells.qtbot.mouseClick(editor.header().edit_button(), Qt.LeftButton)
    cells.key(Qt.Key_D)
    assert editor.editing() and editor.tools().tool == "Draw"
    cells.view("traces")
    assert not editor.editing() and editor.tools().tool is None
    cells.view("cells")
    assert not editor.editing() and not editor.header().edit_button().isChecked()


def test_correct_tracks_in_all_well_opens_the_cells_tab_with_editing_on(cells):
    from review.features.tracking.editor_view import open_editor

    cells.view("traces")
    body = open_editor(cells.ctx, "A01", "001", TP[2])
    assert body is cells.editor and cells.st.view == "cells" and body.editing()
    cells.qtbot.waitUntil(lambda: body.shown_timepoint() == TP[2], timeout=10000)


# ── a click follows the cell's track ────────────────────────────────────────────────────────────────────


def test_one_click_on_a_cell_with_editing_off_focuses_its_track_at_that_frame_and_names_the_app_s_focused_cell(cells):
    from domain.image_identity import normalize_fov
    from review.core import cell_focus
    from review.features.tracking import editor_view

    cells.goto(4)
    cells.cell(30, 12)                                                # nucleus 4, the second daughter
    track = cells.track_of(TP[4], 4)
    assert cells.st.focus == ("A01", track) and cells.st.frame == TP[4]
    held = cell_focus.focused_cell(cells.ctx)
    assert (held.well, normalize_fov(held.fov), held.tp, held.nucleus_id) == ("A01", normalize_fov("001"), TP[4], 4)
    assert cells.editor.focus_label() == 4
    assert cells.ctx.widgets.get("_tr_viewer").focused_track() == ("A01", track)
    assert cells.editor.notice_text() == editor_view.VIEW_PINNED_HINT.format(label=4)


def test_a_click_on_another_cell_moves_the_focus_to_its_track(cells):
    cells.goto(4)
    cells.cell(30, 12)
    cells.cell(20, 12)                                                # nucleus 3, the other daughter
    assert cells.st.focus == ("A01", cells.track_of(TP[4], 3))
    assert cells.track_of(TP[4], 3) != cells.track_of(TP[4], 4)


def test_on_cells_a_click_keeps_the_inspector_on_the_page_s_controls(cells):
    """The field shows the followed cell already, so the track viewer follows in the Detail tab without taking the
    inspector from the Data tab (the Channel the field is drawn in) at every click."""
    from review.core import inspector_service

    if not cells.ctx.widgets.has(inspector_service.KEY):
        pytest.skip("this shell has no inspector")
    insp = inspector_service.inspector(cells.ctx)
    before = insp.currentTab()
    cells.goto(4)
    cells.cell(30, 12)
    assert insp.currentTab() == before
    assert insp.tabWidget("detail") is cells.ctx.widgets.get("_tr_viewer")


def test_a_cell_no_track_holds_is_said_on_the_status_line_and_the_focus_is_unchanged(cells, monkeypatch):
    from review.features.tracking import cells_view
    from review.features.tracking import controller as trc

    said: list[str] = []
    monkeypatch.setattr(cells.ctx.notify, "set_status", said.append)
    monkeypatch.setattr(trc, "_track_of_cell", lambda *_a: None)     # as for a cell drawn after the tracks were made
    cells.goto(4)
    cells.cell(30, 12)
    assert said == [cells_view.NO_TRACK.format(label=4, timepoint=TP[4])]
    assert cells.st.focus is None


# ── the page's focus drives the view ────────────────────────────────────────────────────────────────────


def test_a_focus_set_elsewhere_on_the_page_moves_the_view_to_the_track_s_cell_at_the_page_s_frame(cells):
    from review.features.tracking import controller as trc

    track = cells.track_of(TP[6], 4)
    trc.set_focus(cells.ctx, "A01", track, timepoint=TP[6])
    cells.qtbot.waitUntil(lambda: cells.editor.shown_timepoint() == TP[6], timeout=10000)
    cells.qtbot.waitUntil(lambda: cells.editor.focus_label() == 4, timeout=5000)
    trc.on_frame_changed(cells.ctx, TP[8])                            # the viewer's scrubber
    cells.qtbot.waitUntil(lambda: cells.editor.shown_timepoint() == TP[8], timeout=10000)


# ── one focus with the Segmentation page ────────────────────────────────────────────────────────────────


def test_a_cell_focused_on_the_segmentation_page_becomes_the_page_s_focus_and_the_view_follows(cells):
    from review.core import cell_focus
    from review.core.focus_state import FocusedCell

    cell_focus.set_focused_cell(cells.ctx, FocusedCell(well="A01", fov="001", tp=TP[5], nucleus_id=3))
    assert cells.st.focus == ("A01", cells.track_of(TP[5], 3)) and cells.st.frame == TP[5]
    cells.qtbot.waitUntil(lambda: cells.editor.shown_timepoint() == TP[5] and cells.editor.focus_label() == 3,
                          timeout=10000)


def test_with_the_page_hidden_a_segmentation_focus_is_kept_and_nothing_is_drawn(cells, monkeypatch):
    from review.core import cell_focus
    from review.core.focus_state import FocusedCell
    from review.features.tracking import controller as trc

    drawn: list = []
    monkeypatch.setattr(trc, "_page_visible", lambda _ctx: False)
    monkeypatch.setattr(trc, "tr_redraw", lambda *a, **k: drawn.append(a))
    cell_focus.set_focused_cell(cells.ctx, FocusedCell(well="A01", fov="001", tp=TP[5], nucleus_id=3))
    assert cells.st.focus == ("A01", cells.track_of(TP[5], 3)) and cells.st.frame == TP[5]
    assert drawn == []


def test_a_segmentation_focus_on_a_cell_no_track_holds_changes_nothing(cells):
    from review.core import cell_focus
    from review.core.focus_state import FocusedCell

    cells.goto(4)
    cells.cell(30, 12)
    before = (cells.st.focus, cells.st.frame)
    cell_focus.set_focused_cell(cells.ctx, FocusedCell(well="A01", fov="001", tp=TP[5], nucleus_id=99))
    assert (cells.st.focus, cells.st.frame) == before


# ── the cases the mutation check found no test for ──────────────────────────────────────────────────────────


def test_drawing_the_page_on_another_view_does_not_build_the_cells_view(qtbot, tmp_path):
    """``sync`` runs on every draw of the page; on a view other than Cells it must not build the editor (a page opened on
    Traces never pays for it)."""
    from review.features.tracking import cells_view

    ctx, st, _ds = _open(qtbot, tmp_path)
    assert st.view != "cells"
    cells_view.sync(ctx)
    assert cells_view.editor(ctx) is None


def test_with_no_focus_the_field_on_show_keeps_its_frame_while_its_well_stays_selected(cells):
    """No focus, the well still selected: a redraw leaves the field and the frame a person stepped to alone, rather than
    reopening the selection's first field at its first frame."""
    from review.features.tracking import cells_view
    from review.features.tracking import controller as trc

    cells.goto(5)
    trc.clear_focus(cells.ctx)
    cells_view.sync(cells.ctx)
    cells.qtbot.wait(100)
    assert (cells.editor.well, cells.editor.fov) == ("A01", "001") and cells.editor.shown_timepoint() == TP[5]


def test_a_click_pins_its_cell_once_and_the_page_s_echo_does_not_pin_it_again(cells, monkeypatch):
    """The click focuses the track; the page then tells the view to follow that focus, which is the cell already pinned,
    so the view does nothing (no second pin, no notice redrawn)."""
    nav = cells.editor.tools().nav
    pins = []
    real = nav.pin
    monkeypatch.setattr(nav, "pin", lambda *a, **k: (pins.append(a), real(*a, **k))[1])
    cells.goto(5)
    cells.cell(30, 12)
    cells.qtbot.waitUntil(lambda: cells.editor.focus_label() == 4, timeout=5000)
    cells.qtbot.wait(100)
    assert pins == [(TP[5], 4)]


def test_the_frame_alone_asks_for_half_the_desk_s_least_frame_and_no_room_for_a_hidden_notice(cells):
    """The middle frame alone (a phone) is bare: its least size is half ``Metrics.editor_min_frame`` square, with no room
    kept for the notice or the caption, which it hides."""
    from ui import theme

    strip = cells.editor.strip()
    cells.editor.body().set_middle_only(True)
    half = theme.Metrics.editor_min_frame // 2
    assert (strip.minimumSizeHint().width(), strip.minimumSizeHint().height()) == (half, half)
    middle = strip._parts[1]
    assert middle.notice.isHidden() and middle.notice_height() == 0
    cells.editor.body().set_middle_only(False)
    assert not middle.notice.isHidden() and middle.notice_height() > 0
