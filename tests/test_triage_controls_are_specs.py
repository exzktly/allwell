"""Home › QC Triage's six commands are rendered from specs (``review/features/home/triage/controls.py``), driven through
the real tab builder in the minimal shell (CLAUDE.md §7.8 rule 3): each is offered only when a selected finding supports
it, a greyed one says what to select, and pressing one does what it says to the findings selected.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")


def _row(well, fov, *, can_exclude=True, can_anchor=False):
    return SimpleNamespace(stage="Focus", well=well, fov=fov, timepoint="24h", detail="out of focus",
                           can_exclude=can_exclude, can_anchor=can_anchor, exclude_refusal="", kind="focus")


@pytest.fixture
def tab(qtbot, monkeypatch):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.features.home.triage import collect as tc
    from review.features.home.triage import controller as tcc
    from review.features.home.triage.tab_view import build_triage_subtab
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    rows = [_row("A01", "1"), _row("B02", "2", can_exclude=False, can_anchor=True)]
    states: dict[int, str] = {}
    monkeypatch.setattr(tc, "triage_rows", lambda c: rows)
    monkeypatch.setattr(tc, "summary", lambda c, r: f"{len(r)} findings")
    monkeypatch.setattr(tc, "row_state", lambda c, r: states.get(id(r), tc.STATE_OPEN))
    monkeypatch.setattr(tc, "rerun_wells", lambda *a: sorted({r.well for r in a[-1]}))
    frame = QWidget()
    QVBoxLayout(frame)
    window.setCentralWidget(frame)
    calls: list = []
    monkeypatch.setattr(tcc, "accept", lambda c, sel: (calls.append(("accept", [r.well for r in sel])), len(sel))[1])
    monkeypatch.setattr(tcc, "reopen", lambda c, sel: (calls.append(("reopen", [r.well for r in sel])), len(sel))[1])
    build_triage_subtab(ctx, frame)
    return ctx, rows, states, calls, frame, window


def _button(ctx, text):
    from PySide6.QtWidgets import QPushButton

    table = ctx.widgets.get("_triage_table")
    host = table.parentWidget()
    return next(b for b in host.findChildren(QPushButton) if b.text() == text)


def _select(ctx, *indexes):
    table = ctx.widgets.get("_triage_table")
    table.clearSelection()
    from PySide6.QtCore import QItemSelectionModel as Sel

    flags = Sel.SelectionFlag.Select | Sel.SelectionFlag.Rows
    for i in indexes:                                  # ``selectRow`` replaces the selection; this adds to it
        table.selectionModel().select(table.model().index(i, 0), flags)


def test_with_nothing_selected_every_command_is_greyed_and_says_what_to_select(tab):
    from review.features.home.triage import controls as c

    ctx, *_rest = tab
    for text, reason in (("Open in Segmentation", c.NEEDS_ONE_WELL), ("Exclude field…", c.NEEDS_EXCLUDABLE),
                         ("Accept", c.NEEDS_OPEN), ("Reopen", c.NEEDS_DECIDED), ("Re-run wells…", c.NEEDS_RERUN),
                         ("Set anchor…", c.NEEDS_ANCHOR)):
        button = _button(ctx, text)
        assert not button.isEnabled() and button.toolTip().endswith(reason), text


def test_a_selection_offers_exactly_the_commands_it_supports(tab):
    ctx, *_rest = tab
    _select(ctx, 0)                                   # a field that can be excluded, no anchor
    offered = {t: _button(ctx, t).isEnabled() for t in ("Open in Segmentation", "Exclude field…", "Accept", "Reopen",
                                                       "Re-run wells…", "Set anchor…")}
    assert offered == {"Open in Segmentation": True, "Exclude field…": True, "Accept": True, "Reopen": False,
                       "Re-run wells…": True, "Set anchor…": False}
    _select(ctx, 1)                                   # one that only an anchor can fix
    assert _button(ctx, "Set anchor…").isEnabled() and not _button(ctx, "Exclude field…").isEnabled()
    _select(ctx, 0, 1)
    assert not _button(ctx, "Open in Segmentation").isEnabled(), "Open takes exactly one finding"


def test_accept_acts_on_the_selected_findings_and_reopen_follows_the_decision(tab):
    ctx, rows, states, calls, _frame, _window = tab
    _select(ctx, 1)
    _button(ctx, "Accept").click()
    assert calls == [("accept", ["B02"])]
    from review.features.home.triage import collect as tc

    states[id(rows[1])] = tc.STATE_ACCEPTED
    ctx.runtime.triage.refresh()
    _select(ctx, 1)
    assert _button(ctx, "Reopen").isEnabled() and not _button(ctx, "Accept").isEnabled()
