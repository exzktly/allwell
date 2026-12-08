"""Row U8 (decision D12): the in-app editor is for the desk, and the page says so on a phone.

Built through the Tracking page's real builder at phone size (``tests/test_tracking_fits_a_phone.py``'s ``_phone``), because
the *Correct in All-Well...* action, the button's tooltip and the page's note are made when the page is built and again
when phone layout turns on or off (CLAUDE.md section 7.10 #1 and #2). The track viewer's own *Edit in All-Well...* button is
held by ``tests/test_tracking_editor.py``; the mask tools without raw images (decision D11) by
``tests/test_tracking_editor_tools.py::test_without_the_raw_images_...``.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("tifffile")

from tests._screens import pump  # noqa: E402
from tests.test_tracking_fits_a_phone import _phone, clean_memo, phone_layout_on  # noqa: E402,F401

ACTION = "Correct A01 · field 001 in All-Well…"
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
        assert ctx.widgets.get_or_none("_tr_editor") is not None

        ctx.widgets.get("_tr_editor").close()
        phone_layout.set_on(True)                                 # and entering it again
        pump(qapp, 5, 50)
        action = {a.text(): a for a in button.menu().actions()}[ACTION]
        assert not action.isEnabled() and button.toolTip() == REASON and REASON in status.text()
