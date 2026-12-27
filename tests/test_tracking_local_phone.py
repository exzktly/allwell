"""The *Track cells* card and the *Local tracking* dialog on a phone, and the gap between the dialog's commands
(geometry, so a UI-lane file that runs locally and never in CI).

The card is the real ``AnalyzeTab`` held at a phone's width; the dialog is opened through a real ``PhoneShell``, which
gives it the phone form ``ui/phone_window`` gives every dialog. Both are measured in the states that hold the most text:
a fact with a path of 200 characters, written with backslashes, which Qt does not break a line at by itself.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
import shiboken6  # noqa: E402
from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget  # noqa: E402

from analyze import tracking_local  # noqa: E402
from analyze.tracking_env_dialog import LocalTrackingDialog  # noqa: E402
from core import phone_layout  # noqa: E402
from services.tracking_env import LocalTracking, Problem, install_commands  # noqa: E402
from tests._analyze_tab import tab  # noqa: E402, F401
from tests.test_phone_windows import SIDEWAYS, UPRIGHT, _on_screen, _open, _shell, phone  # noqa: E402, F401
from tests.test_tracking_local_card import _pump, _ready, check  # noqa: E402, F401
from ui import theme  # noqa: E402

PHONE_WIDTH = 432
CARD = "Track cells"
#: A Windows path of 200 characters, with no character in it that Qt breaks a line after.
LONG_PATH = ("C:\\Users\\a_person_with_a_long_name\\" + "a_long_folder_name\\" * 10)[:189] + "\\python.exe"
_BREAK = "\u200b"


def _turn(n: int = 8) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _cut_labels(parent: QWidget, viewport: QWidget) -> list[str]:
    """Labels of *parent* that are narrower or shorter than their text needs, or run past *viewport*'s right edge."""
    problems = []
    for label in parent.findChildren(QLabel):
        if not label.isVisibleTo(parent) or not label.text():
            continue
        # ``mapTo`` a widget that is not an ancestor crashes: the foot's reason is outside what scrolls.
        inside = viewport if viewport.isAncestorOf(label) else label.window()
        right = label.mapTo(inside, label.rect().topRight()).x()
        if right > inside.width():
            problems.append(f"{label.text()[:40]!r} ends at {right} of {viewport.width()}")
        if label.width() < label.minimumSizeHint().width():
            problems.append(f"{label.text()[:40]!r} is {label.width()} px of {label.minimumSizeHint().width()}")
        if label.wordWrap() and label.height() < label.heightForWidth(label.width()):
            problems.append(f"{label.text()[:40]!r} is {label.height()} px tall of "
                            f"{label.heightForWidth(label.width())}")
    return problems


# ── the card ──────────────────────────────────────────────────────────────


@pytest.fixture
def phone_tab(qtbot, tab, monkeypatch):  # noqa: F811
    monkeypatch.setattr(tracking_local, "saved_python", lambda: "")
    tab.resize(PHONE_WIDTH, 900)
    tab.show()
    qtbot.waitExposed(tab)
    phone_layout.set_on(True)
    tab._left_sidebar.setFixedWidth(PHONE_WIDTH)        # what the phone shell does to the form
    _turn()
    yield tab
    phone_layout.set_on(False)


def _card_problems(tab) -> list[str]:  # noqa: F811
    card = tab._section_widgets[CARD]
    viewport = tab._left_sidebar.viewport()
    assert viewport.width() <= PHONE_WIDTH, "the form is not held at the phone's width"
    problems = _cut_labels(card, viewport)
    if card.minimumSizeHint().width() > viewport.width() or card.width() > viewport.width():
        problems.append(f"the card asks for {card.minimumSizeHint().width()} px and is {card.width()} of "
                        f"{viewport.width()}")
    if tab._left_sidebar.horizontalScrollBar().maximum() > 0:
        problems.append("the form scrolls sideways")
    return problems


_STATES = {
    "unset": LocalTracking("", Problem("unset")),
    "missing": LocalTracking(LONG_PATH, Problem("missing_file", {"path": LONG_PATH})),
    "import": LocalTracking(LONG_PATH, Problem("import_failed", {
        "package": "torch", "reason": "OSError: cannot load " + LONG_PATH})),
    "ready": _ready("python"),
    "untested": _ready("python", self_test="missing"),
    "intel": LocalTracking("", Problem("unsupported")),
}


def test_the_card_fits_a_phone_in_every_state(phone_tab):
    assert len(LONG_PATH) == 200
    for name, result in _STATES.items():
        phone_tab._show_local_tracking(result)
        _turn()
        assert not phone_tab._track_local_status.isHidden(), name
        assert _card_problems(phone_tab) == [], name


def test_the_card_s_long_path_is_broken_for_display_only(phone_tab):
    phone_tab._show_local_tracking(_STATES["missing"])
    _turn()
    label = phone_tab._track_local_status
    assert label.text() == f"There is no file at {LONG_PATH}."
    drawn = QLabel.text(label)
    assert _BREAK in drawn and drawn.replace(_BREAK, "") == label.text()


def test_a_ticked_choice_problem_fits_a_phone(phone_tab):
    phone_tab._track_on_cb.setEnabled(True)
    phone_tab._show_local_tracking(_ready("python", missing=("motile",)))
    phone_tab._track_on_cb.setChecked(True)
    phone_tab._track_mode_combo.setCurrentIndex(phone_tab._track_mode_combo.findData("ilp"))
    _turn()
    assert "motile" in phone_tab._track_local_status.text() or "ILP" in phone_tab._track_local_status.text()
    assert _card_problems(phone_tab) == []


# ── the dialog ────────────────────────────────────────────────────────────


@pytest.fixture
def open_dialog(qapp, qtbot, check, monkeypatch, tmp_path):  # noqa: F811
    """The dialog, opened the way the app opens it in phone layout over a saved Python whose check has failed with a
    long path in its reason."""
    path = tmp_path / ("a_long_folder_name_" * 4) / "python"
    path.parent.mkdir()
    path.write_text("")
    monkeypatch.setattr(tracking_local, "saved_python", lambda: str(path))
    monkeypatch.setattr(tracking_local, "save_python", lambda _path: None)
    opened = []

    def build(win, shell):
        dialog = LocalTrackingDialog(win)
        opened.append(dialog)
        _open(qapp, shell, dialog)
        check.answer(len(check.calls) - 1, LocalTracking(str(path), Problem("import_failed", {
            "package": "torch", "reason": "OSError: cannot load " + LONG_PATH})))
        qtbot.waitUntil(lambda: not dialog._state.checking, timeout=5000)
        _pump(qtbot)
        return dialog

    yield build
    for dialog in opened:
        if shiboken6.isValid(dialog):
            dialog.close()


def _outer(dialog) -> QWidget:
    return dialog.findChild(QWidget, "PhoneWindowScroll")


def _dialog_problems(dialog, screen: QRect) -> list[str]:
    outer, inner = _outer(dialog), dialog._scroll
    assert outer is not None, "the dialog has no phone form"
    body = outer.widget()
    problems = _cut_labels(dialog, outer.viewport())
    if body.width() > outer.viewport().width() or outer.horizontalScrollBar().maximum() > 0:
        problems.append(f"the body is {body.width()} px in a {outer.viewport().width()} px viewport")
    if inner.verticalScrollBar().maximum() > 0 or inner.scroller() is not outer:
        problems.append(f"the area inside the window scrolls too, by {inner.verticalScrollBar().maximum()} px")
    foot = dialog.findChild(QWidget, "PhoneWindowFoot")
    if foot.height() < foot.minimumSizeHint().height():
        problems.append(f"the foot is {foot.height()} px of {foot.minimumSizeHint().height()}")
    feet = [b for b in foot.findChildren(QPushButton) if b.isVisible()]
    assert [b.text() for b in feet] == ["Close", "Download and test"]
    problems += [f"{b.text()} is off the screen or cut" for b in feet if not _on_screen(b, screen)]
    for button in (dialog._copy_btn, dialog._browse_btn):
        outer.ensureWidgetVisible(button)
        _turn()
        if not _on_screen(button, screen):
            problems.append(f"{button.text()} cannot be reached")
    commands = dialog._commands
    if commands.verticalScrollBar().maximum() > 0 or commands.height() < commands.document().size().height():
        problems.append("the commands box is shorter than its text")
    return problems


@pytest.mark.parametrize("screen", [UPRIGHT, SIDEWAYS], ids=["upright", "sideways"])
def test_the_dialog_fits_a_phone(qapp, phone, open_dialog, screen):  # noqa: F811
    phone(screen)
    win, shell = _shell(qapp)
    dialog = open_dialog(win, shell)

    assert "cannot load" in dialog._status_lbl.text()
    assert dialog.frameGeometry() == screen
    assert _dialog_problems(dialog, screen) == []


def test_a_turned_phone_still_has_one_scroll_area(qapp, qtbot, phone, open_dialog):  # noqa: F811
    phone(UPRIGHT)
    win, shell = _shell(qapp)
    dialog = open_dialog(win, shell)
    phone(SIDEWAYS)
    shell._refit_windows()
    _pump(qtbot)

    assert dialog.frameGeometry() == SIDEWAYS
    assert _dialog_problems(dialog, SIDEWAYS) == []


def test_a_download_is_brought_into_view_by_the_scroll_area_around_it(qapp, qtbot, phone, open_dialog):  # noqa: F811
    phone(SIDEWAYS)
    win, shell = _shell(qapp)
    dialog = open_dialog(win, shell)
    outer = _outer(dialog)
    outer.verticalScrollBar().setValue(0)

    dialog._enter_stage("download")
    dialog._binder.refresh()
    for n in range(20):
        dialog._on_said(f"line:downloading part {n}")
    qtbot.wait(200)
    _pump(qtbot)

    status = dialog._status_lbl
    seen = outer.viewport().rect()
    top = status.mapTo(outer.viewport(), status.rect().topLeft())
    assert outer.verticalScrollBar().value() > 0 and seen.contains(QRect(top, status.size())), (top, seen)
    assert _dialog_problems_after_growth(dialog) == []


def _dialog_problems_after_growth(dialog) -> list[str]:
    """What the log's appearing must not break: the inner area took the new height and the box is not squeezed."""
    inner, log = dialog._scroll, dialog._log
    problems = []
    if inner.verticalScrollBar().maximum() > 0:
        problems.append("the area inside the window scrolls")
    if log.height() < log.minimumHeight():
        problems.append("the log is squeezed")
    return problems


def test_back_at_the_desk_the_dialog_s_own_area_scrolls_again(qapp, qtbot, phone, open_dialog):  # noqa: F811
    phone(SIDEWAYS)
    win, shell = _shell(qapp)
    dialog = open_dialog(win, shell)
    inner = dialog._scroll
    assert inner.minimumHeight() > SIDEWAYS.height()

    shell.set_on(False)
    _pump(qtbot)

    assert inner.minimumHeight() == 0 and inner.scroller() is inner
    assert inner.verticalScrollBarPolicy() == Qt.ScrollBarAsNeeded
    assert dialog.height() <= SIDEWAYS.height()


# ── the commands ──────────────────────────────────────────────────────────


def _block_rows(box) -> list[tuple[float, float, int]]:
    """Each command's ``(top, bottom, lines)`` as laid out: its drawn lines, not its margin."""
    rows, block = [], box.document().begin()
    while block.isValid():
        layout = block.layout()
        lines = [layout.lineAt(i) for i in range(layout.lineCount())]
        top = box.document().documentLayout().blockBoundingRect(block).top()
        first, last = lines[0].rect(), lines[-1].rect()
        rows.append((top + first.top(), top + last.bottom(), len(lines)))
        block = block.next()
    return rows


@pytest.mark.parametrize("width", [380, 640], ids=["phone", "desk"])
def test_a_gap_parts_the_commands_and_not_the_lines_of_one(qtbot, qapp, check, width):  # noqa: F811
    before = qapp.styleSheet()
    qapp.setStyleSheet(theme.qss())
    try:
        parent = QWidget()
        qtbot.addWidget(parent)
        dialog = LocalTrackingDialog(parent)
        dialog.resize(width, 700)
        dialog.show()
        _pump(qtbot)
        box = dialog._commands
        rows = _block_rows(box)

        assert len(rows) == len(install_commands()) == 3
        assert max(lines for _top, _bottom, lines in rows) > 1, "no command wraps here, so the gap tells nothing apart"
        for (_t, bottom, _n), (top, _b, _m) in zip(rows, rows[1:]):
            assert top - bottom >= theme.Spacing.md - 1, rows
        for _t, _b, lines in rows:          # inside one command the lines stay together
            assert _b - _t < lines * box.fontMetrics().lineSpacing() + theme.Spacing.md, rows
        assert box.verticalScrollBar().maximum() == 0
        assert box.height() - box.document().size().height() < theme.Spacing.xl + theme.Spacing.md
    finally:
        qapp.setStyleSheet(before)


def test_the_box_follows_a_change_of_type_size(qtbot, check):  # noqa: F811
    """The text size can change while the window is open, with the box's width unchanged."""
    parent = QWidget()
    qtbot.addWidget(parent)
    dialog = LocalTrackingDialog(parent)
    dialog.show()
    # The window's one-second clock refreshes it, and where that grows the window (it does or not, depending on how
    # the commands' path wraps) the resize fits the box as a side effect. Stopped, so that only the box's own fitting
    # is measured, wherever the repository is.
    dialog._clock.stop()
    _pump(qtbot)
    box = dialog._commands
    was = box.height()

    font = box.document().defaultFont()
    font.setPointSizeF(font.pointSizeF() * 2 if font.pointSizeF() > 0 else 24)
    box.document().setDefaultFont(font)

    qtbot.waitUntil(lambda: box.height() > was and box.verticalScrollBar().maximum() == 0, timeout=2000)
    tall = box.height()

    font.setPointSizeF(font.pointSizeF() / 2)
    box.document().setDefaultFont(font)

    # Back to the height it had: no empty space is left under the smaller type. A box that only ever grew kept the
    # tall height, and "shorter than tall" was met only where the clock's refresh happened to resize the window.
    qtbot.waitUntil(lambda: box.height() == was, timeout=2000)
    assert box.height() < tall
