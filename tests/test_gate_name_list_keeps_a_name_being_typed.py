"""The scatter's gate name fields keep a half-typed name through a refresh and put a refused one back (review row V16).

A binder refresh another control causes re-reads every adopted control; a name field that took the state's name then
erased what the person was in the middle of typing. ``QLineEdit.isModified`` is set by typing only, so it is the line between
"being typed" and "set by the page", as ``RangePage`` and the builder's text adapter use it.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from review.features.export._order_lists_view import GateNameList


@pytest.fixture
def gates(qtbot):
    widget = GateNameList()
    qtbot.addWidget(widget)
    widget.setPairs([("Gate 1", "x vs y"), ("Gate 2", "x vs y")])
    return widget


def test_a_refresh_leaves_a_name_that_is_half_typed(gates):
    first = gates._edits[0]
    QTest.keyClicks(first, "bc")                               # typed, not yet committed: "Gate 1bc"
    gates.setPairs([("Gate 1", "x vs y"), ("Gate 2", "x vs y")])
    assert first.text() == "Gate 1bc"
    assert gates._edits[1].text() == "Gate 2"


def test_a_name_the_store_refused_is_put_back_once_it_was_committed(gates):
    first = gates._edits[0]
    seen = []
    gates.renamed.connect(seen.append)
    QTest.keyClicks(first, "!")
    QTest.keyClick(first, Qt.Key_Return)                       # committed: the store gets it
    assert seen and seen[-1][0][0] == "Gate 1!"
    gates.setPairs([("Gate 1", "x vs y"), ("Gate 2", "x vs y")])   # the store kept the old name
    assert first.text() == "Gate 1"


def test_a_name_that_is_not_being_typed_follows_the_state(gates):
    gates.setPairs([("Renamed", "x vs y"), ("Gate 2", "x vs y")])
    assert gates._edits[0].text() == "Renamed"
