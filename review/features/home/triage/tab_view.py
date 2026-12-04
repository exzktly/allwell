"""Home → QC Triage: every known problem with the plate, one row each.

Structure only. The rows come from :mod:`.collect` and every button's effect
from :mod:`.controller`; this module arranges them and enables each button only
when at least one selected row supports it, so a control that is offered is a
control that does something (CLAUDE.md §7.6).
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ui import theme
from widgets.overflow_row import OverflowRow

from ui.controls.binding import Binder
from ui.controls.build import render_actions

from . import collect as tc
from . import controls

#: Column headings, in order.
COLUMNS = ("Stage", "Well", "Field", "Time", "Problem", "Decision")

_STATE_WORDS = {
    tc.STATE_OPEN: "open",
    tc.STATE_ACCEPTED: "accepted",
    tc.STATE_EXCLUDED: "field excluded",
}


def _decision_text(ctx, row) -> str:
    state = tc.row_state(ctx, row)
    words = _STATE_WORDS[state]
    if state == tc.STATE_EXCLUDED:
        meta = tc.excluded_fields(ctx).get(
            tc.field_key(row.well, row.fov, row.timepoint)) or {}
        reason = str(meta.get("reason") or "")
        return f"{words} — {reason}" if reason else words
    if row.exclude_refusal and state == tc.STATE_OPEN:
        return f"{words} — cannot exclude: {row.exclude_refusal}"
    return words


def build_triage_subtab(ctx, parent: QWidget) -> None:
    layout = parent.layout() or QVBoxLayout(parent)
    layout.setSpacing(theme.Spacing.sm)

    summary = QLabel(parent)
    summary.setProperty("textRole", "help")
    summary.setWordWrap(True)
    layout.addWidget(summary)

    table = QTableWidget(0, len(COLUMNS), parent)
    table.setObjectName("TriageTable")
    table.setHorizontalHeaderLabels(list(COLUMNS))
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.ExtendedSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    table.horizontalHeader().setSectionResizeMode(
        COLUMNS.index("Problem"), QHeaderView.Stretch)
    from widgets.header_fit import keep_labels_whole
    keep_labels_whole(table.horizontalHeader())   # a phone left the stretched Problem column 50 px of a 78 px label
    # The problem is the row's content: it wraps onto as many lines as the column's width needs, and each row is as
    # tall as its text, rather than eliding to "No …" in a phone's narrow column.
    table.setWordWrap(True)
    table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    layout.addWidget(table, 1)

    # The six commands are specs (``controls.SPECS``) kept on the table's selection by one binder: each is offered
    # only when a selected finding supports it, and a greyed one says what to select. Six buttons are wider than a
    # phone: in a plain row each was squeezed until its caption read as a fragment, and wrapped they no longer read as
    # one row. They stay on one line, whole, and those that do not fit are a ⋯ menu at its end.
    store = controls.TriageStore(ctx)
    binder = ctx.widgets.register("_triage_binder", Binder(store))
    button_row = OverflowRow(parent)              # one line: what does not fit on a phone is a ⋯ menu at its end
    for btn in render_actions(controls.SPECS, binder):
        button_row.add(btn)
    layout.addWidget(button_row)

    rows_by_index: list = []

    def _selected():
        picked = sorted({i.row() for i in table.selectedIndexes()})
        return [rows_by_index[i] for i in picked if i < len(rows_by_index)]

    def refresh() -> None:
        rows = tc.triage_rows(ctx)
        rows_by_index[:] = rows
        summary.setText(tc.summary(ctx, rows))
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            cells = (row.stage, row.well, row.fov, row.timepoint, row.detail,
                     _decision_text(ctx, row))
            for j, text in enumerate(cells):
                item = QTableWidgetItem(str(text))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                if j == COLUMNS.index("Problem"):
                    item.setToolTip(str(text))
                table.setItem(i, j, item)
        binder.refresh()

    def _on_double_click(item) -> None:
        # A row an anchor can fix opens straight onto it: the action the row exists to offer.
        row = rows_by_index[item.row()] if item is not None and item.row() < len(rows_by_index) else None
        if row is not None and row.can_anchor:
            store.anchor()

    store.selected = _selected
    store.refresh_table = refresh
    table.itemSelectionChanged.connect(binder.refresh)
    table.itemDoubleClicked.connect(_on_double_click)

    ctx.widgets.register("_triage_table", table)
    ctx.runtime.triage.refresh = refresh
    refresh()
