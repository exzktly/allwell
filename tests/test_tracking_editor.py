"""Row U1 and the editor half of C2: the in-app editor, read-only, opened through the page's real *Correct tracks* menu.

J13's tracked dataset (``tests/fixtures/tracked_dataset.py``) in field 001, twelve timepoints ``00h00m`` to ``05h30m``
(index ``i`` is ``i`` half hours). Its script, which is what every colour below is derived from, not from the code under
test: nucleus 1 lives the whole movie; nucleus 2 lives indices 0-3 and divides into 3 and 4 at index 4; nucleus 7 lives
0-5 and nucleus 8 lives 0-6, both ending before the last timepoint (so both have no daughter at their last frame);
nucleus 9 lives at index 3 (``01h30m``) alone, in the middle of the field, with no parent and no daughter. A cell's label
is its script number, drawn as a five-by-five square: label 8 is rows 42-46, columns 22-26 and label 9 rows 42-46, columns
42-46, so each one's top-left pixel is on its outline.
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QLabel

from tests.test_tracking_viewer import _focus, _open
from ui import theme

pytest.importorskip("tifffile")

ACTION = "Correct A01 · field 001 in All-Well…"
EDITOR_TIMEPOINTS = [f"{h:02d}h{m:02d}m" for h in range(6) for m in (0, 30)]


@pytest.fixture(autouse=True)
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield
    track_store.clear_memo()


@pytest.fixture
def phone():
    from core import phone_layout

    phone_layout.set_on(False)
    yield phone_layout
    phone_layout.set_on(False)


def _press_correct(ctx):
    """Open the *Correct tracks* menu as a person does and press *Correct … in All-Well…*."""
    ctx.widgets.get("_tr_roundtrip").check = None
    menu = ctx.widgets.get("_tr_correct_btn").menu()
    menu.aboutToShow.emit()
    action = {a.text(): a for a in menu.actions()}[ACTION]
    assert action.isEnabled(), action.toolTip()
    action.trigger()
    return ctx.widgets.get("_tr_editor")


def _shown(qtbot, editor, timepoint):
    qtbot.waitUntil(lambda: editor.shown_timepoint() == timepoint and editor.mask() is not None, timeout=10000)


def test_the_correct_in_all_well_action_opens_the_editor_on_the_first_frame_of_the_field(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    editor = _press_correct(ctx)
    assert editor is not None and editor.isVisible() and not editor.isModal()
    _shown(qtbot, editor, "00h00m")
    assert (editor.well, editor.fov, editor.heading_text()) == ("A01", "001", "A01 · field 001")
    assert editor.timepoints() == EDITOR_TIMEPOINTS and editor.position() == 0
    assert editor.position_text() == "00h00m · 1 / 12" == editor.header().frame_text()
    assert editor.mask().shape == (64, 64) and sorted(editor.cell_states()) == [1, 2, 7, 8]
    assert editor.has_picture()                                    # the raw frame is under the outlines
    assert editor.id_texts() == {1: "1", 2: "2", 7: "7", 8: "8"}


def test_each_cell_is_outlined_in_the_ink_of_its_link_state_and_its_id_is_written_in_the_same_ink(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    editor = _press_correct(ctx)
    _shown(qtbot, editor, "00h00m")
    # 00h00m is the field's first frame: no cell can lack a parent, and each of these has a daughter
    assert editor.outline_ink_at(6, 6) == theme.Colors.track_linked.upper()
    assert editor.outline_ink_at(8, 8) is None                    # the inside of a cell is not outlined
    assert editor.id_ink(1) == theme.Colors.track_linked.upper()
    editor.set_position(3)                                        # 01h30m: nucleus 9 alone, mid-field
    _shown(qtbot, editor, "01h30m")
    assert editor.cell_states()[9] == "no_parent_no_daughter"
    assert editor.outline_ink_at(42, 42) == theme.Colors.track_no_parent_no_daughter.upper()
    assert editor.id_ink(9) == theme.Colors.track_no_parent_no_daughter.upper()
    assert editor.outline_ink_at(42, 22) == theme.Colors.track_linked.upper()       # nucleus 8, still tracked
    editor.set_position(6)                                        # 03h00m: nucleus 8's last frame, the field goes on
    _shown(qtbot, editor, "03h00m")
    assert editor.outline_ink_at(42, 22) == theme.Colors.track_no_daughter.upper()
    assert editor.id_ink(8) == theme.Colors.track_no_daughter.upper()
    assert editor.cell_states()[1] == "linked"


def test_the_editor_keys_the_link_states_in_the_viewers_words_and_the_inspector_names_a_hovered_cell(qtbot, tmp_path):
    from review.features.tracking import link_state_compute as lsc
    from review.features.tracking.viewer_view import LEGEND_NAME

    ctx, _st, _ds = _open(qtbot, tmp_path)
    editor = _press_correct(ctx)
    _shown(qtbot, editor, "00h00m")
    words = [lab.text() for lab in editor.legend().findChildren(QLabel) if lab.text()]
    assert editor.legend().objectName() == LEGEND_NAME and words == [lsc.WORDS[s] for s in lsc.STATES]
    editor.set_position(3)
    _shown(qtbot, editor, "01h30m")
    editor._on_hover(44, 44)                                      # inside label 9: the inspector reads it, in words
    inspector = editor.cell_inspector
    qtbot.waitUntil(lambda: getattr(inspector.state(), "label", None) == 9, timeout=10000)
    chip = inspector.link_chip()
    assert inspector.state().hovering and chip.text() == lsc.WORDS[lsc.BOTH] and chip.toolTip() == lsc.MEANINGS[lsc.BOTH]
    editor._on_hover(0, 0)                                        # background: the frame's summary, which is the key
    qtbot.waitUntil(lambda: inspector.state().__class__.__name__ == "SummaryState", timeout=10000)
    assert inspector.state().cells == 5


def test_stepping_moves_one_frame_and_stops_at_the_ends(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    editor = _press_correct(ctx)
    _shown(qtbot, editor, "00h00m")
    editor.step(-1)
    assert editor.position() == 0                                 # nothing before the first
    editor.step(1)
    _shown(qtbot, editor, "00h30m")
    assert editor.position_text() == "00h30m · 2 / 12" == editor.header().frame_text()
    editor.set_position(11)
    _shown(qtbot, editor, "05h30m")
    editor.step(1)
    assert editor.position() == 11 and not editor.frame_bar().forward_button.isEnabled() and editor.frame_bar().back_button.isEnabled()


def test_a_cell_with_no_row_in_the_links_is_outlined_as_having_no_parent_and_no_daughter(qtbot, tmp_path):
    """A cell the editor's own writer saves has no row in the links; decision D4 colours it as unlinked whatever the
    cause, and the page's refresh after a write redraws the open editor (the caller's sequence, not the editor's seam)."""
    from review.features.tracking import controller

    ctx, _st, _ds = _open(qtbot, tmp_path)
    editor = _press_correct(ctx)
    editor.set_position(5)                                        # 02h30m, mid-field
    _shown(qtbot, editor, "02h30m")
    assert 30 not in editor.cell_states()
    op = {"op": "add", "fov": "001", "timepoint": "02h30m", "label": 30, "source": "all-well",
          "frames": controller.frame_stamp(ctx, "A01", "001", "02h30m"),
          "polygon": [[30, 30], [35, 30], [35, 35], [30, 35]]}
    assert controller.apply_mask_ops(ctx, "A01", [op]).applied == ("#0",)
    qtbot.waitUntil(lambda: 30 in editor.cell_states(), timeout=10000)
    assert editor.shown_timepoint() == "02h30m"                   # the refresh stays on the frame it was looking at
    assert editor.cell_states()[30] == "no_parent_no_daughter"
    assert editor.outline_ink_at(30, 30) == theme.Colors.track_no_parent_no_daughter.upper()
    assert editor.id_texts()[30] == "30"


def test_a_cell_created_in_the_first_frame_is_exempt_from_no_parent(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, _st, _ds = _open(qtbot, tmp_path)
    editor = _press_correct(ctx)
    _shown(qtbot, editor, "00h00m")
    op = {"op": "add", "fov": "001", "timepoint": "00h00m", "label": 30, "source": "all-well",
          "frames": controller.frame_stamp(ctx, "A01", "001", "00h00m"),
          "polygon": [[30, 30], [35, 30], [35, 35], [30, 35]]}
    controller.apply_mask_ops(ctx, "A01", [op])
    qtbot.waitUntil(lambda: 30 in editor.cell_states(), timeout=10000)
    assert editor.cell_states()[30] == "no_daughter"
    assert editor.outline_ink_at(30, 30) == theme.Colors.track_no_daughter.upper()


def test_the_viewers_edit_row_holds_the_entry_and_it_opens_the_editor_at_the_frame_on_show(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 1, frames=12)
    viewer.set_position(6)
    row = viewer.edit_row
    assert row.isVisibleTo(viewer)
    button = ctx.widgets.get("_tr_viewer_edit_btn")
    assert button.parent() is row and button.text() == "Correct this track…" and button.isEnabled()
    assert button.toolTip() == "Open this track's field in the Cells view with editing on, at this frame"
    button.click()
    editor = ctx.widgets.get("_tr_editor")
    _shown(qtbot, editor, "03h00m")
    assert (editor.well, editor.fov, editor.position()) == ("A01", "001", 6)
    assert ctx.state.feature_slice("tracking").view == "cells" and editor.editing()


def test_on_a_phone_the_entry_is_disabled_with_the_reason_and_the_menu_action_opens_nothing(
        qtbot, tmp_path, phone, monkeypatch):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    _focus(qtbot, ctx, "A01", 1, frames=12)
    said: list[str] = []
    monkeypatch.setattr(ctx.notify, "set_status", said.append)
    button = ctx.widgets.get("_tr_viewer_edit_btn")
    assert button.isEnabled()
    phone.set_on(True)
    assert not button.isEnabled() and button.toolTip() == "Editing needs the desk layout"
    ctx.widgets.get("_tr_roundtrip").check = None
    menu = ctx.widgets.get("_tr_correct_btn").menu()
    menu.aboutToShow.emit()
    action = {a.text(): a for a in menu.actions()}[ACTION]
    assert not action.isEnabled() and action.toolTip() == "Editing needs the desk layout"      # row U8: the menu entry too
    action.trigger()
    ctx.widgets.get("_tr_roundtrip").open_editor("A01", "001")       # the slot itself still refuses, and says why
    assert ctx.widgets.get_or_none("_tr_editor") is None
    assert said == ["Editing needs the desk layout"]
    phone.set_on(False)
    assert button.isEnabled() and button.toolTip() == "Open this track's field in the Cells view with editing on, at this frame"


def test_a_field_with_no_label_images_says_so_and_draws_nothing(qtbot, tmp_path):
    from review.features.tracking import editor_view

    ctx, _st, _ds = _open(qtbot, tmp_path)
    editor = _press_correct(ctx)
    _shown(qtbot, editor, "00h00m")
    editor._draw(editor_view.EditorFrame("00h30m", None, None))
    assert editor.note_text() == editor_view.NO_LABELS and editor.mask() is None and not editor.has_picture()
    assert editor.id_texts() == {}


def _move(canvas, point):
    """The pointer moving to the viewport *point*: the cursor is put there (Qt reads ``QCursor.pos()`` to anchor a zoom) and the
    move is delivered as the event a hover is."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QCursor, QMouseEvent
    from PySide6.QtWidgets import QApplication

    QCursor.setPos(canvas.viewport().mapToGlobal(point))
    QApplication.sendEvent(canvas.viewport(), QMouseEvent(QEvent.MouseMove, QPointF(point), QPointF(canvas.viewport().mapToGlobal(point)),
                                                          Qt.NoButton, Qt.NoButton, Qt.NoModifier))


def _wheel(canvas, point, delta):
    """A real wheel event, as the window system delivers it: *delta* eighths of a degree (120 is one notch) at the viewport *point*."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication

    event = QWheelEvent(QPointF(point), QPointF(canvas.viewport().mapToGlobal(point)), QPoint(0, 0), QPoint(0, delta),
                        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(canvas.viewport(), event)


def test_the_mouse_wheel_zooms_the_picture_about_the_pointer_and_back_out(qtbot, tmp_path):
    """The README advertises wheel zoom in the editor. Each notch forward magnifies by ``ZOOM_STEP`` and keeps the pixel under
    the pointer under the pointer; each notch back shrinks by the same factor; the picture stops following the window once zoomed."""
    from PySide6.QtCore import QPointF, Qt

    from review.features.tracking.editor_view import ZOOM_STEP

    ctx, _st, _ds = _open(qtbot, tmp_path)
    editor = _press_correct(ctx)
    _shown(qtbot, editor, "00h00m")
    canvas = editor.canvas()
    fitted = canvas.transform().m11()
    assert canvas.fitted and fitted > 0
    point = canvas.mapFromScene(QPointF(24.0, 40.0))                 # off the centre of the 64 x 64 field, so the anchor matters
    before = canvas.mapToScene(point)
    # Qt anchors a zoom under the pointer only while the view is "under the mouse" and has seen the pointer move there; the
    # offscreen platform has no pointer to enter the window, so say what a person's hover does.
    canvas.setAttribute(Qt.WA_UnderMouse, True)
    _move(canvas, point)

    _wheel(canvas, point, 3 * 120)                                   # three notches forward: zoom in
    assert canvas.transform().m11() == pytest.approx(fitted * ZOOM_STEP ** 3)
    assert not canvas.fitted
    after = canvas.mapToScene(point)
    assert (after.x(), after.y()) == pytest.approx((before.x(), before.y()), abs=0.5)    # the pixel under the pointer stayed there

    _wheel(canvas, point, -3 * 120)                                  # three notches back: out again
    assert canvas.transform().m11() == pytest.approx(fitted)
    _wheel(canvas, point, -120)                                      # one more goes below the fit
    assert canvas.transform().m11() == pytest.approx(fitted / ZOOM_STEP)
