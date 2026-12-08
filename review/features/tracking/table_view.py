"""The Table view's widget: a ``QTableWidget`` built as Review CSV builds its table, filled from a ``TrackTable``.

Qt only; nothing here computes a number or knows the page's state. A row's first cell remembers the track it is
(``KEY_ROLE``), a numeric cell sorts by its number (``SORT_ROLE``) while showing its formatted text, and the view
reports a row the *user* selected through a callback, never one the page selected (:func:`sync_selection` blocks the
table's signals), so focusing a track elsewhere cannot loop back into a second focus.

The app has no ``QTableView`` in ``review/`` or ``widgets/``, so none is introduced. On a phone this is the same
widget: it keeps its own width and scrolls sideways inside itself, the one surface of the page that may.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem, QWidget

from review.features.tracking import table_compute

#: What each cell holds besides its text: the number a numeric cell sorts by, and (on a row's first cell) the track.
SORT_ROLE = Qt.UserRole
KEY_ROLE = Qt.UserRole + 1


class _NumberItem(QTableWidgetItem):
    """A cell that shows its formatted text and sorts by the number under ``SORT_ROLE``."""

    def __lt__(self, other) -> bool:
        mine, theirs = self.data(SORT_ROLE), other.data(SORT_ROLE) if isinstance(other, QTableWidgetItem) else None
        if mine is None or theirs is None:
            return self.text() < (other.text() if isinstance(other, QTableWidgetItem) else "")
        return mine < theirs


def build_table(parent: QWidget, on_pick: Callable[[str, int], None]) -> QTableWidget:
    """An empty table: whole rows are selected, nothing is edited, a click on a header sorts, and a row the user selects
    calls ``on_pick(well, track_id)``."""
    table = QTableWidget(0, 0, parent)
    # Fourteen columns are wider than a phone: the table scrolls sideways inside itself and keeps its header
    # (``tests._layout_checks.SCROLLS_SIDEWAYS``), as a table of that width must.
    table.setProperty("scrollsSideways", True)
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.Interactive)
    header.setHighlightSections(False)
    header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    table.verticalHeader().setVisible(False)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
    header.setSortIndicator(-1, Qt.AscendingOrder)           # no column sorts until the user chooses one
    table.setSortingEnabled(True)

    def picked() -> None:
        key = selected_key(table)
        if key is not None:
            on_pick(*key)

    table.itemSelectionChanged.connect(picked)
    return table


def selected_key(table: QTableWidget) -> tuple[str, int] | None:
    """The ``(well, track_id)`` of the selected row, or ``None`` when no row is selected."""
    rows = table.selectionModel().selectedRows() if table.selectionModel() is not None else []
    if not rows:
        return None
    item = table.item(rows[0].row(), 0)
    key = item.data(KEY_ROLE) if item is not None else None
    return (str(key[0]), int(key[1])) if key else None


def fit_headers(table: QTableWidget) -> None:
    """Every column at least as wide as its own header (the text, its padding, the heavier weight the theme draws headings
    in, and the sort arrow): ``resizeColumnsToContents`` sizes a column for its cells and a short cell under a long
    heading cut the heading ("Net displacement (px)" in 161 px)."""
    header = table.horizontalHeader()
    for i in range(table.columnCount()):
        if header.sectionSize(i) < header.sectionSizeHint(i):
            header.resizeSection(i, header.sectionSizeHint(i))


def fill_table(table: QTableWidget, data: table_compute.TrackTable | None) -> None:
    """Show *data*'s header and rows (nothing, with ``None``), keeping the column the user sorted by."""
    header = table.horizontalHeader()
    section, order = header.sortIndicatorSection(), header.sortIndicatorOrder()
    blocked = table.blockSignals(True)
    try:
        table.setSortingEnabled(False)
        table.clearContents()
        table.setRowCount(0)
        table.setColumnCount(len(data.header) if data else 0)
        table.setHorizontalHeaderLabels(list(data.header) if data else [])
        if data:
            table.setRowCount(len(data.rows))
            for r, (row, key) in enumerate(zip(data.rows, data.keys)):
                for c, text in enumerate(row):
                    item = _NumberItem(text) if data.numeric[c] else QTableWidgetItem(text)
                    if data.numeric[c]:
                        item.setData(SORT_ROLE, table_compute.sort_key(text))
                    if c == 0:
                        item.setData(KEY_ROLE, [key[0], key[1]])
                    table.setItem(r, c, item)
            table.resizeColumnsToContents()
        if 0 <= section < table.columnCount():
            table.sortItems(section, order)
        else:
            header.setSortIndicator(-1, Qt.AscendingOrder)
        table.setSortingEnabled(True)
        fit_headers(table)
    finally:
        table.blockSignals(blocked)


def sync_selection(table: QTableWidget, key: tuple[str, int] | None) -> None:
    """Select (and scroll to) the row of *key*, or select nothing when it is ``None`` or not listed. Emits no signal."""
    blocked = table.blockSignals(True)
    try:
        table.clearSelection()
        if key is None:
            return
        for r in range(table.rowCount()):
            item = table.item(r, 0)
            held = item.data(KEY_ROLE) if item is not None else None
            if held and (str(held[0]), int(held[1])) == tuple(key):
                table.selectRow(r)
                table.scrollToItem(item, QAbstractItemView.EnsureVisible)
                return
    finally:
        table.blockSignals(blocked)
