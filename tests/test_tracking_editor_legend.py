"""Row U24: the legend on the real editor keys the picture that is drawn (J13, field 001, driven by real keys)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

from tests.test_tracking_editor_overlays import ACCENT2, _ready
from tests.test_tracking_editor_tools import Page, clean_memo, desk, page  # noqa: F401 — fixtures
from ui import theme

pytest.importorskip("tifffile")


def words(page) -> list[str]:
    return [label.text() for label in page.editor.legend().findChildren(QLabel) if label.text() and not label.isHidden()]


def test_the_legend_follows_the_colour_mode_and_the_peek_key(page):
    _ready(page)
    link_words = ["Linked", "No parent", "No daughter", "No parent and no daughter"]
    assert words(page) == link_words
    page.key(Qt.Key_T)                                          # outlines by track: the link-state words key nothing now
    assert page.editor.legend().entries()[0].word == "Color is the track"
    assert [e.word for e in page.editor.legend().entries()] == ["Color is the track"]
    page.qtbot.keyPress(page.canvas, Qt.Key_P)                  # holding P adds the previous-frame line
    assert [e.word for e in page.editor.legend().entries()] == ["Color is the track", "Previous frame (P held)"]
    page.qtbot.keyRelease(page.canvas, Qt.Key_P)
    assert [e.word for e in page.editor.legend().entries()] == ["Color is the track"]
    page.key(Qt.Key_T)
    assert [e.word for e in page.editor.legend().entries()] == link_words


def test_the_peek_is_drawn_in_the_ink_the_legend_names_for_it(page):
    _ready(page)
    page.qtbot.keyPress(page.canvas, Qt.Key_P)
    assert page.editor.onion_outline_at(26, 10)[0] == theme.Colors.peek_outline.upper() != ACCENT2
    page.qtbot.keyRelease(page.canvas, Qt.Key_P)
