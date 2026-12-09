"""Sample Map's Replicates layer keeps every group action in one row, and its empty list names them (design tracker P19).

The actions on the groups had been in three places: *Clear all groups* and *Add* at the right above Quick Replicates,
*Make replicates from variables* alone at the right under it, and *From selection* under the list — which opened the
same blank *New replicate set* dialog as *Add*, whatever was selected. The empty list then had to say where they were:
"Use “Add” above or “From selection” below". Now they are one row above the list, *From selection* is gone, and the
empty list names the actions instead of positions.

Built through the real ``build_sample_map_subtab`` (CLAUDE.md §7.8 #3), and *Add group* is pressed.
"""
from __future__ import annotations

import re

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget

ACTIONS = ("Add group", "Make replicates from variables", "Clear all groups")


def _replicates(shell_ctx, qtbot):
    from review.features.home.sample_map.controller import set_layer
    from review.features.home.sample_map.tab_view import build_sample_map_subtab

    ctx, _window = shell_ctx
    frame = QWidget()
    QVBoxLayout(frame)
    qtbot.addWidget(frame)
    frame.setFixedSize(1400, 900)
    build_sample_map_subtab(ctx, frame)
    set_layer(ctx, "Replicates")
    frame.show()
    qtbot.waitExposed(frame)
    qtbot.wait(50)
    return ctx, frame


def _buttons(frame, text):
    return [b for b in frame.findChildren(QPushButton) if b.text() == text]


def test_every_group_action_is_in_the_one_row_above_the_list(shell_ctx, qtbot):
    from review.features.home.groups.tab_view import ACTIONS_ROW_KEY, ACTIVE_ROW_KEY

    ctx, frame = _replicates(shell_ctx, qtbot)
    row = ctx.widgets.get(ACTIONS_ROW_KEY)
    for text in ACTIONS:
        found = _buttons(frame, text)
        assert len(found) == 1, f"{text!r}: {len(found)} buttons"
        assert row.isAncestorOf(found[0]), f"{text!r} is not in the groups' action row"
    # The row sits directly over the list: nothing but the active-group banner between them.
    lst = ctx.widgets.get("_rep_list")
    banner = ctx.widgets.get(ACTIVE_ROW_KEY)
    lay = lst.parentWidget().layout()
    assert lay.indexOf(row) + 2 == lay.indexOf(lst) == lay.indexOf(banner) + 1


def test_no_button_promises_the_selection_and_opens_a_blank_dialog(shell_ctx, qtbot):
    _ctx, frame = _replicates(shell_ctx, qtbot)
    assert not _buttons(frame, "From selection")


def test_the_empty_list_names_its_actions_not_their_places(shell_ctx, qtbot):
    from widgets.saved_selections_list import SavedSelectionsList

    ctx, frame = _replicates(shell_ctx, qtbot)
    ctx.state.selection.selections = []
    lst = frame.findChild(SavedSelectionsList)
    lst.setSelections([])
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)     # the previous hint, deleted by the rebuild
    texts = [label.text() for label in lst.findChildren(QLabel) if "No groups yet" in label.text()]
    assert len(texts) == 1, texts
    text = texts[0]
    assert not re.search(r"\b(above|below|left|right)\b", text), text
    assert "Add a group" in text and "Quick replicates" in text and "from variables" in text


def test_pressing_add_group_opens_the_new_group_dialog(shell_ctx, qtbot, monkeypatch):
    from review.features.home.groups import tab_view

    opened = []
    monkeypatch.setattr(tab_view, "rep_add", lambda ctx: opened.append(ctx))
    ctx, frame = _replicates(shell_ctx, qtbot)
    _buttons(frame, "Add group")[0].click()
    assert opened == [ctx]
