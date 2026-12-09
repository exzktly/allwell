"""Rows U67 and U68: the editor's messages follow the app's two standards, and its inspector the side-panel standard.

What waits on the reader (an armed tool's next step, a Merge, a Swap or a Link override waiting for *Confirm*) is the one
``widgets.notice.Notice`` over the middle frame, shown only while a tool is armed or something waits, so the pictures give up
its height only then. What already happened (an edit saved, refused or failed) is a ``widgets.toast.Toast`` of the kind the
toast names for it. The inspector runs the window's height and ends with the *Jump to* row, one ``OverflowRow`` line whose
jumps that do not fit are entries of its ⋯.

Everything is driven through the real editor (``Page`` opens it through the page's *Correct tracks* menu) on J13's tracked
field: at ``02h00m`` (index 4) cells 3 and 4 are the daughters of cell 2, cell 3 sits at pixel ``(20, 12)`` and cell 4 at
``(30, 12)``, and ``(2, 2)`` is background (``tests/test_tracking_editor_tools.py`` has the script).
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QLabel

from review.features.tracking import controller as trc
from review.features.tracking import editor_header_compute as hc
from review.features.tracking import editor_tools_compute as tc
from tests.test_tracking_editor_overlays import _ready
from tests.test_tracking_editor_tools import TP, Page, clean_memo, desk  # noqa: F401 — fixtures
from ui import theme
from widgets import notice as notices
from widgets.toast import Toast

pytest.importorskip("tifffile")


@pytest.fixture
def page(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    page.editor.resize(1368, 855)
    _ready(page)
    page.qtbot.wait(50)
    return page


def _rect(page, widget) -> QRect:
    return QRect(widget.mapTo(page.editor, QPoint(0, 0)), widget.size())


def _toast(page) -> tuple[str, str]:
    """``(words, dot color)`` of the toast on show: what a person reads at the window's foot."""
    toast = page.editor.toast()
    assert isinstance(toast, Toast) and toast.isVisible()
    return toast.findChild(QLabel, "ToastLabel").text(), toast._dot.color().name()


def _ink(kind: str) -> str:
    return QColor(getattr(theme.Colors, {"success": "success", "warn": "warn", "danger": "danger",
                                         "neutral": "text_secondary"}[kind])).name()


# ── U67: the notice shows only while a tool is armed or something waits ──────────────────────────────────────────────────


def test_idle_there_is_no_notice_and_the_pictures_take_its_height_an_armed_tool_shows_it_esc_takes_it_away(page):
    editor, canvas = page.editor, page.canvas
    assert editor.notice_text() is None and not editor.notice().isVisibleTo(editor)
    idle = _rect(page, canvas)
    page.tool("Draw")
    page.qtbot.wait(50)
    assert editor.notice_text() == "Draw: click around the edge of the new cell."
    assert editor.notice().severity() == notices.INFORMATION and not editor.tools().confirm_button().isVisibleTo(editor)
    armed = _rect(page, canvas)
    room = editor.notice().height() + theme.Spacing.xs                    # the notice and the gap under it
    assert armed.height() < idle.height() and armed.top() - idle.top() >= room // 2, (idle, armed, room)
    assert idle.height() - armed.height() <= room, (idle, armed, room)  # the pictures gave up at most its height
    page.key(Qt.Key_Escape)
    page.qtbot.wait(50)
    assert editor.notice_text() is None and _rect(page, canvas) == idle


def test_a_pending_merge_is_the_notice_with_confirm_and_the_saved_merge_is_a_success_toast(page):
    editor = page.editor
    page.tool("Merge")
    page.cell(20, 12)
    page.cell(30, 12)
    words = editor.notice_text()
    assert words.startswith("Merging 3, 4 into 3") and words.endswith(tc.CONFIRM_WORDS)
    assert editor.notice().severity() == notices.ATTENTION
    confirm = page.tools.confirm_button()
    assert confirm.isVisibleTo(editor) and confirm.isEnabled()
    assert editor.toast() is None                                          # nothing has happened yet
    page.qtbot.mouseClick(confirm, Qt.LeftButton)
    assert len(page.mask_ops()) == 1
    saved = "Merged cells 3, 4 into 3. Cell 4 was removed."
    assert _toast(page) == (saved, _ink("success"))
    assert editor.last_report() == (saved, hc.DONE)
    # the merge is done; Merge stays armed, so the notice goes back to its first step and offers no Confirm
    assert editor.notice_text() == "Merge: click two or more cells." and not confirm.isVisibleTo(editor)
    assert editor.notice().severity() == notices.INFORMATION


def test_a_refused_click_is_a_warning_toast_and_the_notice_keeps_the_step(page):
    editor = page.editor
    page.tool("Cut")
    page.cell(2, 2)                                                        # background: no cell there
    assert _toast(page) == ("There is no cell there.", _ink("warn"))
    assert editor.notice_text() == "Cut: click the cell whose link to its parent is to be cut."
    assert editor.message_text() == "There is no cell there."


def test_a_refused_save_is_a_warning_toast_and_marks_the_save_chip(page):
    editor = page.editor
    page.tool("Link")
    page.cell(20, 12)                                                      # cell 3 at 02h00m: the child
    child_step = editor.notice_text()
    assert child_step.startswith(f"Cell 3 at {TP[4]} is picked.")
    page.tools._link_commit(("001", TP[3], 2), ("001", TP[4], 3), ("001", TP[3], 2))   # its link is already there
    assert _toast(page) == ("Not saved: The link is already there.", _ink("warn"))
    assert editor.header().save_tone() == "failure" and page.track_ops() == []
    assert editor.notice_text() == child_step                               # the step it waits on is unchanged


def test_a_failed_write_is_a_danger_toast(page, monkeypatch):
    def refuse(*_a, **_k):
        raise OSError("the disk is full")

    monkeypatch.setattr(trc, "apply_track_ops", refuse)
    page.tool("Cut")
    page.cell(20, 12)
    assert _toast(page) == ("Not saved: the disk is full.", _ink("danger"))
    assert page.editor.last_report() == ("Not saved: the disk is full.", hc.FAILED)


def test_a_new_report_replaces_the_toast_on_show(page):
    page.tool("Cut")
    page.cell(2, 2)
    first = page.editor.toast()
    page.cell(20, 12)
    assert not first.isVisible() and _toast(page) == ("Cut the link of cell 3.", _ink("success"))


# ── U68: the inspector's footer ───────────────────────────────────────────────────────────────────────────────────────────


def test_the_inspector_footer_is_one_overflow_line_whose_hidden_jumps_are_menu_entries_that_jump(page):
    editor = page.editor
    bar, nav = editor.frame_bar(), page.tools.nav
    row = bar.jump_row
    row.fit()
    footer = editor.cell_inspector.footer()
    assert row.parentWidget() is footer and _rect(page, footer).width() == 280
    tops = {_rect(page, w).center().y() for w in [bar.auto_switch, *bar.jump_buttons_shown()]}
    assert len(tops) == 1 and row.height() == row.sizeHint().height()      # one line
    jumps = [nav.jump_button(k) for k in ("no_parent", "no_daughter", "division")]
    hidden = [b for b in jumps if b in row.hidden_items()]
    assert hidden and hidden == jumps[len(jumps) - len(hidden):]           # the last leave first
    assert row.more.isVisibleTo(editor)
    assert _rect(page, row.more).right() <= _rect(page, footer).right()   # nothing runs past the column
    row.menu.aboutToShow.emit()
    entries = {a.text(): a for a in row.menu.actions()}
    assert set(entries) == {b.text() for b in hidden}
    division = nav.jump_button("division")
    assert division in hidden                                              # Division is last: the first to leave the line
    entries[division.text()].trigger()                                     # the ⋯ entry presses the same jump
    page.qtbot.waitUntil(lambda: nav.focus is not None, timeout=10000)
    assert nav.focus == (TP[7], 3)                                         # from 02h00m the next division: 3 divides at 03h30m
