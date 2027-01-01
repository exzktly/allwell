"""Row U8 (decision D12): the in-app editor is for the desk, and the page says so on a phone. Row U84: so is correcting
a field in Motile Tracker, with the same reason.

Built through the Tracking page's real builder at phone size (``tests/test_tracking_fits_a_phone.py``'s ``_phone``), because
the *Correct in All-Well...* action, the button's tooltip and the page's note are made when the page is built and again
when phone layout turns on or off (CLAUDE.md section 7.10 #1 and #2). The track viewer's own *Correct this track...* button is
held by ``tests/test_tracking_editor.py``; the mask tools without raw images (decision D11) by
``tests/test_tracking_editor_tools.py::test_without_the_raw_images_...``.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("tifffile")

from tests._screens import pump  # noqa: E402
from ui import theme  # noqa: E402
from tests.test_tracking_fits_a_phone import _phone, clean_memo, phone_layout_on  # noqa: E402,F401

ACTION = "Correct A01 · field 001 in All-Well…"
MOTILE_ACTION = "Correct A01 · field 001 in Motile Tracker"
REASON = "Editing needs the desk layout"


def _menu_actions(ctx) -> dict:
    ctx.widgets.get("_tr_roundtrip").check = None
    menu = ctx.widgets.get("_tr_correct_btn").menu()
    menu.aboutToShow.emit()
    return {a.text(): a for a in menu.actions()}


def test_on_a_phone_the_editor_action_is_disabled_and_the_page_says_why_and_the_desk_gives_it_back(
        qtbot, qapp, tmp_path, phone_layout_on, monkeypatch):
    from core import phone_layout

    with _phone(qtbot, qapp, tmp_path, "upright", wells=("A01",)) as phone:
        ctx = phone.ctx
        button = ctx.widgets.get("_tr_correct_btn")
        status = ctx.widgets.get("_tr_status")
        said: list[str] = []
        monkeypatch.setattr(ctx.notify, "set_status", said.append)

        action = _menu_actions(ctx)[ACTION]
        assert not action.isEnabled() and action.toolTip() == REASON
        assert button.toolTip() == REASON                         # the editor leads, so its reason is the button's tooltip
        assert REASON in status.text()
        action.trigger()                                          # a disabled action does nothing
        ctx.widgets.get("_tr_roundtrip").open_editor("A01", "001")   # and the slot, called directly, says why and opens nothing
        assert ctx.widgets.get_or_none("_tr_editor") is None
        assert said == [REASON]

        phone_layout.set_on(False)                                # leaving phone layout while the page is open
        pump(qapp, 5, 50)
        action = {a.text(): a for a in button.menu().actions()}[ACTION]
        assert action.isEnabled() and action.toolTip() != REASON
        assert button.toolTip() != REASON and REASON not in status.text()
        action.trigger()
        editor = ctx.widgets.get_or_none("_tr_editor")
        assert editor is not None and editor.editing()            # the Cells view, with editing on

        phone_layout.set_on(True)                                 # and entering it again: the view stays, editing goes
        pump(qapp, 5, 50)
        assert not editor.editing() and not editor.header().edit_button().isEnabled()
        pump(qapp, 5, 50)
        action = {a.text(): a for a in button.menu().actions()}[ACTION]
        assert not action.isEnabled() and button.toolTip() == REASON and REASON in status.text()


def test_on_a_phone_the_motile_tracker_action_is_disabled_with_the_editor_s_reason_and_the_desk_gives_it_back(
        qtbot, qapp, tmp_path, phone_layout_on, monkeypatch):
    """Row U84 (the user's answer to the question U8 left open): Motile Tracker is an editor too, so on a phone its action
    is disabled with the in-app editor's own sentence, a press of its slot says that sentence and starts nothing, and the
    action follows phone layout turning off and on with the page open. The check of Motile Tracker's Python is held at
    a good result, so at the desk nothing else disables the action and the test can tell the reasons apart."""
    from core import phone_layout
    from review.features.tracking import _roundtrip_controller as rtc
    from review.features.tracking._motile_env import MotileCheck

    monkeypatch.setattr(rtc, "editor_preference", lambda: rtc.MOTILE)     # Motile Tracker leads the button
    with _phone(qtbot, qapp, tmp_path, "upright", wells=("A01",)) as phone:
        ctx = phone.ctx
        button = ctx.widgets.get("_tr_correct_btn")
        round_trip = ctx.widgets.get("_tr_roundtrip")
        round_trip.check, round_trip._key = MotileCheck(True, "Motile Tracker found."), None
        started: list = []
        round_trip.process_factory = lambda *a: started.append(a)          # never reached on a phone

        def motile_action():
            button.menu().aboutToShow.emit()
            return {a.text(): a for a in button.menu().actions()}[MOTILE_ACTION]

        action = motile_action()
        assert not action.isEnabled() and action.toolTip() == REASON
        assert button.toolTip() == REASON                         # Motile Tracker leads, so its reason is the button's
        round_trip.send_field("A01", "001")                       # the slot, called directly, says why and starts nothing
        assert round_trip.state == "idle" and round_trip.status_text() == REASON and started == []

        phone_layout.set_on(False)                                # leaving phone layout while the page is open
        pump(qapp, 5, 50)
        action = {a.text(): a for a in button.menu().actions()}[MOTILE_ACTION]
        assert action.isEnabled() and action.toolTip() != REASON   # Qt shows an action's text when its tooltip is empty
        assert button.toolTip() == rtc.BUTTON_TIP

        phone_layout.set_on(True)                                 # and entering it again, without reopening the menu
        pump(qapp, 5, 50)
        action = {a.text(): a for a in button.menu().actions()}[MOTILE_ACTION]
        assert not action.isEnabled() and action.toolTip() == REASON and button.toolTip() == REASON


def test_on_a_phone_the_cells_view_is_for_looking_at_the_middle_frame_alone_and_the_desk_gives_back_the_strip_and_edit(
        qtbot, qapp, tmp_path, phone_layout_on):
    """Ruling 7 of the Cells tab: the view is kept on a phone, for looking only. The Edit switch is disabled with the
    editor's reason, the strip shows the middle frame alone (no neighbours, no lineage band, no inspector column) and a
    click still follows the cell's track. Leaving phone layout with the view open gives back the whole strip and Edit."""
    from PySide6.QtCore import QPointF, Qt

    from core import phone_layout
    from review.features.tracking import strip_compute as sc
    from review.features.tracking.state import VIEWS
    from ui import theme

    with _phone(qtbot, qapp, tmp_path, "upright", wells=("A01",)) as phone:
        ctx = phone.ctx
        ctx.widgets.get("_tr_view_bar").setCurrentIndex(VIEWS.index("cells"))
        editor = ctx.widgets.get("_tr_editor")
        qtbot.waitUntil(lambda: editor.mask() is not None, timeout=10000)
        edit = editor.header().edit_button()
        assert not edit.isEnabled() and edit.toolTip() == REASON and not editor.editing()
        body = editor.body()
        assert body.is_middle_only()
        assert not editor.pane(sc.PREVIOUS).isVisible() and not editor.pane(sc.NEXT).isVisible()
        assert not editor.lineage_band().isVisible()
        assert not editor.notice().isVisible() and not editor.header().frame_chip().isVisible()   # the status line and the
        # frame bar say those on a phone, and they took the picture's height sideways
        floor = round(phone_layout.TOUCH_MIN_PT * theme.touch_unit()) - 1
        frame_bar = editor.frame_bar()
        assert all(b.width() >= floor for b in (frame_bar.back_button, frame_bar.forward_button)), (
            floor, [(b.width(), b.minimumWidth(), b.maximumWidth(), b.isVisible()) for b in (frame_bar.back_button, frame_bar.forward_button)])
        assert editor.canvas().isVisible() and editor.canvas().width() > 0
        assert editor.width() <= phone.window.width()             # nothing wider than the phone
        editor.set_editing(True)                                  # nor can a call turn editing on
        assert not editor.editing()

        canvas = editor.canvas()
        qtbot.mouseClick(canvas.viewport(), Qt.LeftButton, pos=canvas.mapFromScene(QPointF(12.5, 24.5)))   # nucleus 2
        assert phone.state.focus is not None and phone.state.focus[0] == "A01"

        phone_layout.set_on(False)
        pump(qapp, 5, 50)
        assert edit.isEnabled() and not body.is_middle_only()
        assert editor.notice().isVisible() and editor.header().frame_chip().isVisible()
        qtbot.waitUntil(lambda: editor.pane(sc.NEXT).isVisible(), timeout=5000)


def test_on_a_phone_held_sideways_the_frame_takes_the_view_s_full_height_beside_the_header_and_the_frame_bar(
        qtbot, qapp, tmp_path, phone_layout_on):
    """The user's ask: the picture bigger on a phone held sideways. The frame is height-bound there, so it stands at the
    left at the body's full height and the header (the field, Edit, View) and the frame bar stand in a column at its right;
    held upright, they are above and below it again. Leaving phone layout gives the header back to the editor's own row."""
    from core import phone_layout
    from review.features.tracking.state import VIEWS

    def rect_in(widget, editor):
        from PySide6.QtCore import QRect
        return QRect(widget.mapTo(editor, widget.rect().topLeft()), widget.size())

    with _phone(qtbot, qapp, tmp_path, "sideways", wells=("A01",)) as phone:
        ctx = phone.ctx
        ctx.widgets.get("_tr_view_bar").setCurrentIndex(VIEWS.index("cells"))
        editor = ctx.widgets.get("_tr_editor")
        qtbot.waitUntil(lambda: editor.mask() is not None, timeout=10000)
        body, canvas = editor.body(), editor.canvas()
        # The view's height on a real phone held sideways (the tour's: about 250 px of the 432 below the title bar, the
        # page's band and the bottom bar); this harness lets the page scroll, so the body is given that size here.
        body.resize(phone.window.width() - 2 * theme.Spacing.md, 250)
        assert body.is_side_by_side()
        picture, header, bar = (rect_in(w, editor) for w in (canvas, editor.header(), editor.frame_bar()))
        assert header.left() > picture.right() and bar.left() > picture.right()     # the column at the frame's right
        assert header.bottom() < bar.top()
        body_h = body.height()
        assert canvas.height() >= body_h - 4 * theme.Spacing.sm, (canvas.height(), body_h)   # about the body's full height
        body.resize(400, 600)                                     # upright: header, frame and bar one under another
        assert not body.is_side_by_side()
        picture, header, bar = (rect_in(w, editor) for w in (canvas, editor.header(), editor.frame_bar()))
        assert header.bottom() < picture.top() and picture.bottom() < bar.top()
        assert canvas.width() <= phone.window.width() and editor.width() <= phone.window.width()

        phone_layout.set_on(False)                                # the desk: the header is the editor's own top row again
        pump(qapp, 5, 50)
        assert editor.header().parent() is editor and not body.is_side_by_side()
        assert rect_in(editor.header(), editor).bottom() < rect_in(body, editor).top()


def test_on_a_phone_held_sideways_the_view_needs_only_the_taller_of_the_frame_and_the_column(
        qtbot, qapp, tmp_path, phone_layout_on):
    """It asked for the height of the header, the frame and the bar one under another though it stands them side by side, so
    a whole volume's view, whose bar is taller, was taller than the phone."""
    from review.features.tracking.state import VIEWS

    with _phone(qtbot, qapp, tmp_path, "sideways", wells=("A01",)) as phone:
        ctx = phone.ctx
        ctx.widgets.get("_tr_view_bar").setCurrentIndex(VIEWS.index("cells"))
        editor = ctx.widgets.get("_tr_editor")
        qtbot.waitUntil(lambda: editor.mask() is not None, timeout=10000)
        body, header, bar = editor.body(), editor.header(), editor.frame_bar()
        frame_h = body._strip.minimumSizeHint().height()
        column = header.sizeHint().height() + theme.Spacing.sm + bar.sizeHint().height()
        body.resize(900, 600)
        least = body.minimumSizeHint().height()
        assert least == max(frame_h, column)
        # A frame so wide that its full height leaves the column too little: at the least height they still stand beside
        # each other, the frame giving up the width, and nothing overlaps or is cut.
        body._strip.aspect = lambda: 5.0
        body.resize(900, least)
        assert body.is_side_by_side()
        assert body._strip.geometry().right() < header.x() == bar.x()
        assert header.geometry().bottom() < bar.y() and bar.geometry().bottom() < least
        assert header.width() >= header.minimumSizeHint().width() and body._strip.width() >= frame_h
        body.resize(320, 600)                                     # too narrow for both: the three stacked, and their height
        assert not body.is_side_by_side()
        assert body.minimumSizeHint().height() == column + theme.Spacing.sm + frame_h
