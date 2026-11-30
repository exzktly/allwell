"""A draw order moved and not applied survives a redraw, and is dropped only when the rows change (review row V17).

``plot_orchestrator`` asks every line figure's panel to refresh its order lists on each redraw, so a staged order that was
dropped on every refresh vanished when the person toggled X log between moving a row and pressing Apply. The refresh keeps it
while the rows are the same ones and drops it when they are not.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from tests.test_properties_hides_what_it_cannot_do import _sidebar

pytestmark = pytest.mark.qt


def _staged_panel(qtbot, monkeypatch):
    _app, sb = _sidebar(qtbot, monkeypatch, kind="_line_fig")
    app = sb._app
    app._app_state.selection.selected_wells = {"A01", "B01", "C01"}
    app._rep_sets_active = lambda: []                             # wells, not replicate sets, are listed
    app._parse_rc = lambda w: (w[0], int(w[1:]))
    sb._refresh_line_order_lists()
    order = sb._line_order_lists["wells"]
    assert [t for t, _l in order.pairs()] == ["A01", "B01", "C01"]
    order.list.setCurrentRow(0)
    order.move(+1)                                                # staged: B01, A01, C01
    assert order.staged() and [t for t, _l in order.pairs()] == ["B01", "A01", "C01"]
    return sb, order


def test_a_plain_redraw_keeps_the_order_that_was_moved(qtbot, monkeypatch):
    sb, order = _staged_panel(qtbot, monkeypatch)
    sb._refresh_line_order_lists()                                # what a redraw (an X log toggle) asks for
    assert order.staged()
    assert [t for t, _l in order.pairs()] == ["B01", "A01", "C01"]


def test_rows_that_changed_drop_it_and_show_the_state(qtbot, monkeypatch):
    sb, order = _staged_panel(qtbot, monkeypatch)
    sb._app._app_state.selection.selected_wells = {"A01", "B01"}   # C01 left the selection
    sb._refresh_line_order_lists()
    assert not order.staged()
    assert [t for t, _l in order.pairs()] == ["A01", "B01"]
