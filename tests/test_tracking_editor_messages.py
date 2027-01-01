"""Rows U67 to U70 and U82: the editor's messages follow the app's two standards, and its inspector the side-panel standard.

What waits on the reader (an armed tool's next step, a Merge, a Swap or a Link override waiting for *Confirm*) is the one
``widgets.notice.Notice`` over the middle frame; with nothing armed it is a quiet hint of what to do next, and it always shows,
so the pictures never move (row U69). What already happened (an edit saved, refused or failed) is a ``widgets.toast.Toast``
of the kind the toast names for it. The inspector runs the window's height and ends with the jump row, one ``OverflowRow``
line whose auto-advance switch is the first to leave it for the ⋯, then the last jump (row U70).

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
from tests.test_tracking_editor_tools import size_editor, TP, Page, clean_memo, desk  # noqa: F401 — fixtures
from ui import theme
from widgets import notice as notices
from widgets.toast import Toast

pytest.importorskip("tifffile")


@pytest.fixture(autouse=True)
def app_sheet():
    """The notice's two lines are measured under the application's style sheet, as the app runs: without it the pending
    Merge's sentence fitted here while in the app its closing "Esc cancels." was cut to "Esc…"."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    before = app.styleSheet()
    app.setStyleSheet(theme.qss())
    yield
    app.setStyleSheet(before)


@pytest.fixture
def page(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    size_editor(page.editor, 1368, 855)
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


# ── U67 and U69: the notice always shows; idle it is a hint, armed the tool's step, pending the question ─────────────────


def _middle(page) -> tuple[QRect, QRect]:
    """The middle frame and its canvas, in the editor's coordinates."""
    return _rect(page, page.editor.middle_frame()), _rect(page, page.canvas)


def test_the_notice_keeps_its_slot_idle_armed_and_pending_so_the_pictures_never_move(page):
    """Row U69: the middle frame, its canvas and the notice are the same rectangles with nothing armed, with a tool armed and
    with a Merge waiting on Confirm, and back after Esc."""
    editor = page.editor
    notice = editor.notice()
    assert notice.isVisibleTo(editor)
    idle, idle_notice = _middle(page), _rect(page, notice)
    page.tool("Draw")
    page.qtbot.wait(50)
    assert editor.notice_text() == "Draw: click around the edge of the new cell."
    armed = _middle(page)
    page.key(Qt.Key_Escape)
    page.tool("Merge")
    page.cell(20, 12)
    page.cell(30, 12)
    page.qtbot.wait(50)
    assert editor.notice().severity() == notices.ATTENTION                 # the Merge waits
    pending, pending_notice = _middle(page), _rect(page, notice)
    assert idle == armed == pending, (idle, armed, pending)
    assert idle_notice == pending_notice and notice.height() > 0, (idle_notice, pending_notice)
    page.key(Qt.Key_Escape)
    page.key(Qt.Key_Escape)
    page.qtbot.wait(50)
    assert _middle(page) == idle


def test_idle_the_notice_is_a_quiet_hint_of_what_to_do_next(page):
    """Row U69: with no tool armed and nothing waiting the notice says what to do next, in the information tone, with no
    Confirm; Esc after a tool brings the same hint back."""
    from review.features.tracking.editor_view import IDLE_HINT

    editor = page.editor
    assert editor.notice_text() == IDLE_HINT == "Hover a cell to read it, click it to pin it, or pick a tool to edit."
    assert editor.notice().severity() == notices.INFORMATION
    assert not editor.tools().confirm_button().isVisibleTo(editor)
    page.tool("Cut")
    page.qtbot.wait(50)
    assert editor.notice_text() != IDLE_HINT
    page.key(Qt.Key_Escape)
    page.qtbot.wait(50)
    assert editor.tools().tool is None and editor.notice_text() == IDLE_HINT
    assert editor.notice().severity() == notices.INFORMATION
    # the hint is true: with no tool armed a click on a cell edits nothing and pins it (row U77), and Esc lets it go
    from review.features.tracking.editor_view import PINNED_HINT

    label = int(editor.mask()[20, 12])
    assert label
    page.cell(20, 12)
    assert page.mask_ops() == [] and page.track_ops() == [] and editor.toast() is None
    assert editor.notice_text() == PINNED_HINT.format(label=label) == f"Cell {label} is pinned. Esc or a click on empty space lets it go."
    page.key(Qt.Key_Escape)
    page.qtbot.wait(50)
    assert editor.notice_text() == IDLE_HINT and editor.isVisible()


def test_a_question_cut_short_by_a_wider_font_still_ends_with_how_to_answer_it(page):
    """The notice holds two lines, so a long question is cut with an ellipsis. Which words survive depends on how wide
    the font draws: CI's runner, without the bundled faces, cut a pending Merge's question before "Press Confirm or
    Enter; Esc cancels." A notice narrowed until the question cannot fit stands in for that font; the description is
    shortened and the instruction is drawn whole."""
    from widgets.notice import ELLIPSIS

    editor = page.editor
    page.tool("Merge")
    page.cell(20, 12)
    page.cell(30, 12)
    whole = editor.notice().toolTip() or editor.notice_text()
    notice = editor.notice()
    width = notice.width()
    shown = editor.notice_text()
    while ELLIPSIS not in shown and width > 200:     # narrow it just until the question no longer fits, in this font
        width -= 20
        notice.setFixedWidth(width)
        page.qtbot.wait(5)
        shown = editor.notice_text()
    assert ELLIPSIS in shown, shown                                   # the narrowed notice really did cut the question
    assert shown.startswith("Merging 3, 4") and shown.endswith(" " + tc.CONFIRM_WORDS), shown
    assert notice.toolTip().endswith(tc.CONFIRM_WORDS) and len(notice.toolTip()) >= len(whole)


def test_the_kept_ending_is_cut_last_and_only_when_a_sentence_ends_with_it(qtbot):
    from PySide6.QtGui import QFontMetrics
    from PySide6.QtWidgets import QLabel

    from widgets.notice import ELLIPSIS, elide_lines

    metrics = QFontMetrics(QLabel().font())
    question = "Merging 32, 33 into 32, with no parent or daughter; drops 4 links, outlined beside. " + tc.CONFIRM_WORDS
    width = metrics.horizontalAdvance(tc.CONFIRM_WORDS) + metrics.horizontalAdvance("Merging 32,") + 4
    plain = elide_lines(metrics, question, width, 2)
    kept = elide_lines(metrics, question, width, 2, tc.ANSWER_ENDINGS)
    assert not plain.endswith(tc.CONFIRM_WORDS)                        # cut without the keep, the instruction goes first
    assert kept.startswith("Merging") and kept.endswith(ELLIPSIS + " " + tc.CONFIRM_WORDS), kept
    other = "Draw: click the corners of the new cell; Enter closes the shape, Backspace removes the last corner."
    assert elide_lines(metrics, other, width, 2, tc.ANSWER_ENDINGS) == elide_lines(metrics, other, width, 2)
    assert elide_lines(metrics, question, 4000, 2, tc.ANSWER_ENDINGS) == question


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
    saved = ("Merged cells 3, 4 into 3. Cell 4 was removed. Cell 3 at 02h00m, cell 3 at 02h30m and cell 4 at 02h30m now have "
             "no parent and start tracks of their own.")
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


def _jumps_need(row, jumps) -> int:
    """The row width the three jumps and the ⋯ take on one line: their widths and the row's gaps."""
    return sum(b.sizeHint().width() for b in jumps) + row.more.sizeHint().width() + len(jumps) * row._gap


def test_the_footer_has_no_jump_to_words_and_auto_advance_is_the_first_to_leave_its_line_for_the_menu(page):
    """Row U70: no *Jump to* words (each jump's tooltip says what it does); when the line has room for the jumps and the ⋯
    but not the switch, the three jumps are on it and *Auto-advance after link* is the ⋯'s one entry, which flips the same
    switch and reads its state."""
    editor = page.editor
    bar, nav = editor.frame_bar(), page.tools.nav
    row = bar.jump_row
    assert row.parentWidget() is editor.cell_inspector.footer()
    assert not [w for w in row.findChildren(QLabel) if w.text() == "Jump to"] and row.items()[0] is bar.auto_switch
    jumps = [nav.jump_button(k) for k in ("no_parent", "no_daughter", "division")]
    for b, kind in zip(jumps, ("no parent", "no daughter", "divides")):
        assert b.toolTip().startswith("Jump to the next cell ") and kind in b.toolTip(), b.toolTip()
    row.setFixedWidth(_jumps_need(row, jumps))                              # room for the jumps, not for the switch too
    row.fit()
    assert bar.jump_buttons_shown() == jumps and all(b.isVisibleTo(editor) for b in jumps)
    assert row.hidden_items() == [bar.auto_switch] and row.more.isVisibleTo(editor)
    assert len({_rect(page, w).center().y() for w in jumps}) == 1
    row.menu.aboutToShow.emit()
    entries = row.menu.actions()
    assert [a.text() for a in entries] == ["Auto-advance after link"]
    assert entries[0].isCheckable() and not entries[0].isChecked() and not nav.auto_advance
    entries[0].trigger()
    assert bar.auto_switch.isChecked() and nav.auto_advance
    row.menu.aboutToShow.emit()
    assert [a.isChecked() for a in row.menu.actions()] == [True]             # the entry reads the switch's state
    row.menu.actions()[0].trigger()
    assert not nav.auto_advance


def test_in_the_280_px_column_all_three_jumps_fit_the_line_and_the_switch_waits_in_the_menu(page):
    """Row U70, measured: with the jumps' short words (*Orphans*, *Ends*, *Splits*, the user's choice), the 280 px column's
    footer line holds all three jumps and the ⋯; the switch is the ⋯'s only entry, and the last jump still jumps."""
    from PySide6.QtWidgets import QApplication
    from ui import theme
    app = QApplication.instance()
    before = app.styleSheet()
    app.setStyleSheet(theme.qss())   # the app's own sheet: a bare app gives every button Qt's 80 px minimum
    try:
        _all_three_jumps_fit(page)
    finally:
        app.setStyleSheet(before)


def _all_three_jumps_fit(page):
    editor = page.editor
    bar, nav = editor.frame_bar(), page.tools.nav
    row = bar.jump_row
    row.fit()
    footer = editor.cell_inspector.footer()
    assert _rect(page, footer).width() == 280
    jumps = [nav.jump_button(k) for k in ("no_parent", "no_daughter", "division")]
    assert [b.text() for b in jumps] == ["Orphans · 1", "Ends · 3", "Splits · 2"]
    assert _jumps_need(row, jumps) <= row.width()
    assert bar.jump_buttons_shown() == jumps
    for b in (*jumps, row.more):
        assert _rect(page, footer).contains(_rect(page, b)), (b.text(), _rect(page, b), _rect(page, footer))
    row.menu.aboutToShow.emit()
    assert [a.text() for a in row.menu.actions()] == ["Auto-advance after link"]
    page.qtbot.mouseClick(jumps[2], Qt.LeftButton)
    page.qtbot.waitUntil(lambda: nav.focus is not None, timeout=10000)
    assert nav.focus == (TP[7], 3)                                         # from 02h00m the next division: 3 divides at 03h30m


# ── U82: the two-cell view fits the 280 px column ─────────────────────────────────────────────────────────────────────────


def _hela_pair(mode: str, labels: tuple[int, ...]):
    """The pair the HeLa render cut off: cells 32 and 33 at 02h00m, children of 30 and 31 at 01h30m, 671 and 632 px, merged
    1303 px (a third cell, 34 of 29, for a merge of three). The sentences are ``inspector_compute.build_pair``'s."""
    from review.features.tracking import inspector_compute as ic
    from review.features.tracking import link_state_compute as states

    parents = {32: "30 @ 01h30m", 33: "31 @ 01h30m", 34: "29 @ 01h30m"}
    areas = {32: "671", 33: "632", 34: "702"}
    swap = mode == tc.SWAP
    after = {32: parents[33], 33: parents[32]}
    columns = tuple(ic.PairColumn(n, n - 2, states.NEITHER, areas[n], parents[n], after[n] if swap else "") for n in labels)
    if swap:
        return ic.PairState(mode, "02h00m", columns, "", tc.swap_prompt(("001", "02h00m", 32), ("001", "02h00m", 33),
                                                                        (("001", "01h30m", 30), ("001", "01h30m", 31))))
    merged = str(sum(int(areas[n]) for n in labels))
    names = f"{', '.join(str(n) for n in labels[:-1])} and {labels[-1]}"
    return ic.PairState(mode, "02h00m", columns, merged, f"Merging makes cells {names} one cell, {labels[0]}, of "
                                                         f"{merged}{ic.NBSP}px, with no parent and no daughter.")


def _clipped(inspector) -> list[str]:
    """Every label of the inspector's page that is cut off: past the right edge of the scroll area's viewport, narrower than
    its one line, or shorter than its wrapped lines. Empty when everything is whole."""
    from PySide6.QtWidgets import QScrollArea

    scroll = inspector.findChild(QScrollArea)
    viewport, page = scroll.viewport(), scroll.widget()
    out = []
    if page.width() > viewport.width():
        out.append(f"the page is {page.width()} px in a {viewport.width()} px column")
    for label in page.findChildren(QLabel):
        if not label.isVisibleTo(inspector) or not label.text():
            continue
        right = label.mapTo(viewport, QPoint(label.width(), 0)).x()
        if right > viewport.width():
            out.append(f"{label.text()!r} ends at {right} of {viewport.width()}")
        if label.wordWrap():
            if label.heightForWidth(label.width()) > label.height():
                out.append(f"{label.text()!r} needs {label.heightForWidth(label.width())} px, has {label.height()}")
        elif label.fontMetrics().horizontalAdvance(label.text()) > label.width():
            out.append(f"{label.text()!r} needs {label.fontMetrics().horizontalAdvance(label.text())} px, has {label.width()}")
    return out


@pytest.mark.parametrize("mode, labels", [(tc.MERGE, (32, 33)), (tc.MERGE, (32, 33, 34)), (tc.SWAP, (32, 33))])
def test_the_two_cell_view_is_whole_in_the_280_px_column(qtbot, mode, labels):
    """Under the app's style sheet, in the column's own width (``Metrics.cell_inspector_w``): every name, value and sentence
    of the view is inside the column and whole. Before, a column per cell beside the label column made the page 312 px wide,
    so Cell 33's column read 'Cell 3', 'Linke', '31 @ 01h30'."""
    from review.features.tracking import editor_inspector_view as view

    inspector = view.CellInspector(open_=True)
    qtbot.addWidget(inspector)
    inspector.resize(theme.Metrics.cell_inspector_w, 760)
    inspector.show()
    pair = _hela_pair(mode, labels)
    inspector.show_pair(pair)
    qtbot.wait(20)
    assert _clipped(inspector) == []
    for n, column in zip(labels, pair.columns):
        assert inspector.value_text(f"Parent now:{n}") == column.parent_now
        assert inspector.findChild(QLabel, view.PAIR_HEAD_PREFIX + str(n)).text() == f"Cell {n}"


def test_the_merge_sentence_never_breaks_between_the_area_and_its_unit(qtbot):
    """The sentence's area and ``px`` are joined by a no-break space: wrapped at the width where a plain space would leave
    'of 1303' over 'px', the line breaks before the number instead."""
    from PySide6.QtGui import QFontMetricsF, QTextLayout, QTextOption

    sentence = _hela_pair(tc.MERGE, (32, 33)).sentence
    font = QLabel().font()

    def lines(text: str, width: float) -> list[str]:
        layout = QTextLayout(text, font)
        option = QTextOption()
        option.setWrapMode(QTextOption.WordWrap)
        layout.setTextOption(option)
        layout.beginLayout()
        out = []
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(width)
            out.append(text[line.textStart():line.textStart() + line.textLength()].strip())
        layout.endLayout()
        return out

    width = QFontMetricsF(font).horizontalAdvance("Merging makes cells 32 and 33 one cell, 32, of 1303 ") + 1
    plain = lines(sentence.replace("\u00a0", " "), width)
    assert plain[0].endswith("of 1303")                   # the fixture is the case: a plain space breaks there
    held = lines(sentence, width)
    assert not any(line.endswith("1303") for line in held) and any("1303\u00a0px" in line for line in held), held


def test_the_real_editor_s_merge_view_is_whole_in_its_column(page):
    """The two-cell view of a real Merge (cells 3 and 4 at 02h00m), in the editor's own inspector column, themed."""
    page.tool("Merge")
    page.cell(20, 12)
    page.cell(30, 12)
    inspector = page.editor.cell_inspector
    page.qtbot.waitUntil(lambda: inspector.heading_text() == "Merge · 2 cells", timeout=5000)
    page.qtbot.wait(20)
    assert inspector.width() == theme.Metrics.cell_inspector_w
    assert _clipped(inspector) == []
