"""``widgets.breaking_label`` and ``widgets.page_scroll_area``: what they hand back and what they copy."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QClipboard  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QScrollArea, QVBoxLayout, QWidget  # noqa: E402

from widgets.breaking_label import BreakingLabel  # noqa: E402
from widgets.page_scroll_area import PageScrollArea  # noqa: E402

_SAID = "No file at C:\\Users\\a_b/c d."
_DRAWN = "No file at C:\\\u200bUsers\\\u200ba_\u200bb/\u200bc d."


@pytest.fixture
def label(qtbot):
    built = BreakingLabel()
    qtbot.addWidget(built)
    built.selectable()
    built.setText(_SAID)
    built.resize(600, 40)
    built.show()
    return built


def test_a_break_point_is_drawn_and_never_handed_back(label):
    assert QLabel.text(label) == _DRAWN
    assert label.text() == _SAID
    label.setText(_DRAWN)          # text that already carries them gains none
    assert QLabel.text(label) == _DRAWN and label.text() == _SAID


def _select_all(qtbot, label) -> None:
    qtbot.mouseClick(label, Qt.LeftButton, pos=QPoint(0, 8))
    label.setSelection(0, len(_DRAWN))
    assert label.selectedText() == _DRAWN


@pytest.mark.parametrize("how", ["key", "menu"])
def test_what_is_copied_from_it_carries_no_break_point(qtbot, label, how):
    _select_all(qtbot, label)
    QApplication.clipboard().clear()
    if how == "key":
        qtbot.keyClick(label, Qt.Key_C, Qt.ControlModifier)
    else:
        assert label.contextMenuPolicy() == Qt.ActionsContextMenu
        (copy,) = label.actions()
        copy.trigger()
    assert QApplication.clipboard().text() == _SAID


def test_where_a_selection_is_a_clipboard_it_carries_no_break_point_either(qtbot, label, monkeypatch):
    put = []
    monkeypatch.setattr(QClipboard, "supportsSelection", lambda _self: True)
    monkeypatch.setattr(QClipboard, "setText", lambda _self, text, mode=QClipboard.Clipboard: put.append((text, mode)))
    label.setSelection(0, len(_DRAWN))
    qtbot.mouseRelease(label, Qt.LeftButton, pos=QPoint(0, 8))
    assert label.selectedText() == _DRAWN and put[-1] == (_SAID, QClipboard.Selection)


def test_nothing_selected_copies_nothing(qtbot, label):
    QApplication.clipboard().setText("kept")
    label.copy_selection()
    assert QApplication.clipboard().text() == "kept"


def test_an_unscrolled_area_is_as_tall_as_its_content_and_follows_it(qtbot):
    outer = QScrollArea()
    qtbot.addWidget(outer)
    outer.setWidgetResizable(True)
    body = QWidget()
    inner = PageScrollArea(body)
    QVBoxLayout(body).addWidget(inner)
    content = QWidget()
    column = QVBoxLayout(content)
    first = QWidget(content)
    first.setFixedHeight(300)
    column.addWidget(first)
    inner.setWidget(content)
    outer.setWidget(body)
    outer.resize(200, 150)
    outer.show()
    qtbot.wait(20)
    assert inner.scroller() is inner

    inner.set_unscrolled(True)
    qtbot.waitUntil(lambda: inner.verticalScrollBar().maximum() == 0 and inner.height() >= 300)
    assert inner.scroller() is outer

    later = QWidget(content)
    later.setFixedHeight(200)
    column.addWidget(later)
    later.show()
    qtbot.waitUntil(lambda: inner.height() >= 500)

    inner.set_unscrolled(False)
    assert inner.minimumHeight() == 0 and inner.scroller() is inner


def test_an_unscrolled_area_follows_a_change_of_width(qtbot):
    """Narrowed, a wrapped line takes more lines: the area takes the new height with it."""
    outer = QScrollArea()
    qtbot.addWidget(outer)
    outer.setWidgetResizable(True)
    body = QWidget()
    inner = PageScrollArea(body)
    QVBoxLayout(body).addWidget(inner)
    content = QWidget()
    said = QLabel("a few words that wrap " * 30, content)
    said.setWordWrap(True)
    QVBoxLayout(content).addWidget(said)
    inner.setWidget(content)
    outer.setWidget(body)
    outer.resize(600, 150)
    outer.show()
    inner.set_unscrolled(True)
    qtbot.wait(50)
    wide = inner.height()

    outer.resize(220, 150)
    qtbot.waitUntil(lambda: inner.height() > wide and inner.verticalScrollBar().maximum() == 0)
    narrow = inner.height()
    outer.resize(600, 150)
    qtbot.waitUntil(lambda: inner.height() < narrow)
