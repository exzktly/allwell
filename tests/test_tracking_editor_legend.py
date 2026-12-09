"""Rows U24 and U47: the caption-line key on the real editor keys the picture that is drawn, the ghosts included (J13, field 001,
driven by real keys)."""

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


def test_the_legend_follows_the_colour_mode_the_peek_key_and_the_ghosts(page):
    _ready(page)                                                # frame 4 shows the ghost of a cell lost from frame 3
    assert page.editor.ghost_labels()
    lost = ["Lost from the previous frame"]
    link_words = ["Linked", "No parent", "No daughter", "No parent, no daughter", "Division"]
    entries = lambda: [e.word for e in page.editor.legend().entries()]  # noqa: E731
    assert entries() == link_words + lost
    assert words(page) == (link_words + lost)[:len(words(page))]   # drawn in order, as many as the width takes
    page.key(Qt.Key_T)                                          # outlines by track: the link-state words key nothing now
    assert entries() == ["Color is the track", *lost]
    page.qtbot.keyPress(page.canvas, Qt.Key_P)                  # holding P adds the previous-frame line
    assert entries() == ["Color is the track", "Previous frame (P held)", *lost]
    page.qtbot.keyRelease(page.canvas, Qt.Key_P)
    assert entries() == ["Color is the track", *lost]
    page.key(Qt.Key_T)
    assert entries() == link_words + lost
    page.goto(0)                                                # the first frame has no previous one: no ghost to key
    assert entries() == link_words


def test_the_peek_is_drawn_in_the_ink_the_legend_names_for_it(page):
    _ready(page)
    page.qtbot.keyPress(page.canvas, Qt.Key_P)
    assert page.editor.onion_outline_at(26, 10)[0] == theme.Colors.peek_outline.upper() != ACCENT2
    page.qtbot.keyRelease(page.canvas, Qt.Key_P)
