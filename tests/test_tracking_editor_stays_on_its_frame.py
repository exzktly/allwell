"""An edit saved in the track editor leaves the editor on the frame being looked at, at its zoom, with the focused track.

The page is built as ``tests/test_tracking_editor_tools.py`` builds it (the real controller, viewer and editor). A person
clicks nucleus 1 on the first frame, which focuses its track, steps on with the frame bar to ``01h30m``, zooms with the
wheel's own zoom and edits a cell there; every edit is re-measured, and when the new rows land the page's focus is found
again by its anchor cell, on the first frame. The editor must not go there. A nucleus is clicked at its corrected centre,
where the fixture's script puts it.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

from tests.test_tracking_editor import _shown, clean_memo  # noqa: F401  (clean_memo is an autouse fixture)
from tests.test_tracking_editor_tools import Page, _rect

pytest.importorskip("tifffile")

#: Frame index 3, and the centres ``(row, col)`` of the nuclei edited there.
AT = 3
SHOWN = "01h30m"
SEVEN, NINE = (19, 40), (44, 44)
#: Nucleus 8, whose parent (itself, a frame before) is another than nucleus 7's.
EIGHT = (44, 24)


def _settle(page) -> None:
    """Wait for the re-measure to land and for the frame it redraws to be read."""
    st = page.ctx.state.feature_slice("tracking")
    for _ in range(3):
        page.qtbot.waitUntil(lambda: st.bridge is None and st.refocus is None and not page.editor._in_flight
                             and page.editor.mask() is not None, timeout=20000)
        page.qtbot.wait(150)


def _on_frame_three_with_track_one_focused(qtbot, tmp_path) -> tuple[Page, float]:
    """``(page, zoom)``: nucleus 1 clicked on the first frame, then frame 3 shown, zoomed in two wheel notches."""
    page = Page(qtbot, tmp_path)
    page.cell(8, 8)
    st = page.ctx.state.feature_slice("tracking")
    assert st.focus == ("A01", 1) and st.frame == "00h00m"
    _settle(page)
    for _ in range(AT):
        qtbot.mouseClick(page.editor.frame_bar().forward_button, Qt.LeftButton)
    _shown(qtbot, page.editor, SHOWN)
    page.canvas.zoom_by(2, about_centre=True)
    return page, page.canvas.transform().m11()


def _erase(page) -> None:
    page.tool("Erase cell")
    page.cell(*SEVEN)


def _redraw(page) -> None:
    page.tool("Redraw")
    page.cell(*SEVEN)
    for x, y in _rect(37, 16, 44, 23):
        page.click(x, y)
    page.key(Qt.Key_Return)


def _draw(page) -> None:
    page.tool("Draw")
    for x, y in _rect(50, 50, 58, 54):
        page.click(x, y)
    page.key(Qt.Key_Return)


def _merge(page) -> None:
    page.tool("Merge")
    page.cell(*SEVEN)
    page.cell(*NINE)
    page.qtbot.mouseClick(page.tools.confirm_button(), Qt.LeftButton)


def _cut(page) -> None:
    page.tool("Cut")
    page.cell(*SEVEN)


def _remove(page) -> None:
    page.tool("Remove from tracks")
    page.cell(*SEVEN)


def _swap(page) -> None:
    page.tool("Swap parents")
    page.cell(*SEVEN)
    page.cell(*EIGHT)
    page.qtbot.mouseClick(page.tools.confirm_button(), Qt.LeftButton)


def _undo(page) -> None:
    _erase(page)
    _settle(page)
    page.qtbot.mouseClick(page.editor.header().undo_button, Qt.LeftButton)


def _redo(page) -> None:
    _undo(page)
    _settle(page)
    page.qtbot.mouseClick(page.editor.header().redo_button, Qt.LeftButton)


@pytest.mark.parametrize("edit", [_erase, _redraw, _draw, _merge, _cut, _remove, _swap, _undo, _redo],
                         ids=lambda f: f.__name__.strip("_"))
def test_an_edit_keeps_the_frame_the_zoom_and_the_focused_track(qtbot, tmp_path, edit):
    page, zoom = _on_frame_three_with_track_one_focused(qtbot, tmp_path)
    before = page.tools.history.done[:]
    edit(page)
    if edit not in (_undo,):
        assert page.tools.history.done != before, page.editor.message_text()      # the edit was saved
    _settle(page)
    from review.features.tracking import controller

    assert page.editor.shown_timepoint() == SHOWN
    assert page.canvas.transform().m11() == pytest.approx(zoom)
    assert page.ctx.state.feature_slice("tracking").focus is not None
    assert controller.focused_cell(page.ctx)[3] == 1


def test_a_redraw_with_the_focus_unmoved_leaves_the_frame_and_a_chosen_focus_moves_it(qtbot, tmp_path):
    from review.features.tracking import controller

    page, _zoom = _on_frame_three_with_track_one_focused(qtbot, tmp_path)
    controller.tr_redraw(page.ctx)
    _settle(page)
    assert page.editor.shown_timepoint() == SHOWN
    controller.set_focus(page.ctx, "A01", 1)                       # the row of the track already focused, chosen again
    _shown(qtbot, page.editor, "00h00m")


def test_the_page_frame_moving_still_moves_the_editor(qtbot, tmp_path):
    page, _zoom = _on_frame_three_with_track_one_focused(qtbot, tmp_path)
    viewer = page.ctx.widgets.get("_tr_viewer")
    qtbot.waitUntil(lambda: viewer.loaded_count() == 12, timeout=20000)
    qtbot.mouseClick(viewer._fwd_btn, Qt.LeftButton)              # the viewer's scrubber: one frame on from the first
    _shown(qtbot, page.editor, "00h30m")


def test_a_frame_that_is_gone_leaves_the_editor_at_the_same_place(qtbot, tmp_path, monkeypatch):
    """The field's record no longer lists the frame on show: the frame now at its place, not the first."""
    from review.features.tracking import editor_compute

    page, _zoom = _on_frame_three_with_track_one_focused(qtbot, tmp_path)
    listed = list(page.editor.timepoints())
    gone = listed[:AT] + listed[AT + 1:]
    monkeypatch.setattr(editor_compute, "field_timepoints", lambda *_a: gone)
    page.editor.refresh()
    _shown(qtbot, page.editor, "02h00m")


def test_a_frame_that_is_gone_off_the_end_leaves_the_last(qtbot, tmp_path, monkeypatch):
    from review.features.tracking import editor_compute

    page, _zoom = _on_frame_three_with_track_one_focused(qtbot, tmp_path)
    kept = list(page.editor.timepoints())[:2]
    monkeypatch.setattr(editor_compute, "field_timepoints", lambda *_a: kept)
    page.editor.refresh()
    _shown(qtbot, page.editor, "00h30m")


def test_a_link_made_from_an_earlier_frame_leaves_the_editor_on_it(qtbot, tmp_path):
    """The relink: nucleus 9 picked on ``01h30m``, its parent (nucleus 2) clicked a frame before."""
    page, zoom = _on_frame_three_with_track_one_focused(qtbot, tmp_path)
    if page.tools.nav.auto_advance:
        qtbot.mouseClick(page.tools.nav.auto_advance_button, Qt.LeftButton)
    page.tool("Link")
    page.cell(*NINE)
    qtbot.mouseClick(page.editor.frame_bar().back_button, Qt.LeftButton)
    _shown(qtbot, page.editor, "01h00m")
    page.cell(24, 12)
    assert page.tools.history.done, page.editor.message_text()
    _settle(page)
    assert page.editor.shown_timepoint() == "01h00m"
    assert page.canvas.transform().m11() == pytest.approx(zoom)


def test_an_edit_made_before_the_viewer_has_read_the_track_keeps_the_frame(qtbot, tmp_path, monkeypatch):
    """With no current cell in the viewer the focus is found again at the track's first frame, which moves the page's
    frame and must not move the editor."""
    from review.features.tracking import controller

    page, _zoom = _on_frame_three_with_track_one_focused(qtbot, tmp_path)
    controller.set_focus(page.ctx, "A01", 1, timepoint=SHOWN)          # the page's frame is not the track's first
    _settle(page)
    monkeypatch.setattr(page.ctx.widgets.get("_tr_viewer"), "current_cell", lambda: None)
    _erase(page)
    _settle(page)
    assert page.ctx.state.feature_slice("tracking").frame == "00h00m"
    assert page.editor.shown_timepoint() == SHOWN
