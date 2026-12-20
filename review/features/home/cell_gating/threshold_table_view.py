"""The Cell Gating tab's per-channel cutoff table: a column per cutoff on the desk, a block per channel on a phone.

A cutoff column's header names its layer and the measurement it is cut against (``(ThreshSpots3DOn, 3-D spot count)``),
and the code names in it are single words that no wrap can narrow: ``(ThreshSpots3DOn,`` alone is 141 px. A
whole-volume dataset has three such columns beside the channel's name and each column's edit, 511 px at a phone's type
size, in a 414 px viewport that may not scroll sideways. The table therefore takes a second form in phone layout: each
channel's name on a row of its own, and under it one row per cutoff, the header at the left and its edit at the right,
which needs one header and one edit side by side, however many cutoffs the dataset has.

A table with only the include column and one cutoff (a 2-D dataset) fits a phone as it is and keeps its columns.

The cells are the ones the controller built; this places them. Qt only, no pane state.
"""

from __future__ import annotations

from PySide6.QtWidgets import QGridLayout, QLabel, QWidget

from ui import theme
from widgets import form_registry

#: The columns a table holds beside the channel's name, from which it no longer fits a phone as columns.
_COLUMNS_THAT_STACK = 3


class ThresholdTable(QWidget):
    """A grid of the controller's cells, ``addWidget(widget, row, column)`` as a ``QGridLayout`` takes them; row 0 holds
    the column headers (labels), column 0 the channels' names."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(theme.Spacing.lg)
        self._grid.setVerticalSpacing(theme.Spacing.xs)
        self._cells: dict[tuple[int, int], QWidget] = {}
        self._copies: list[QLabel] = []
        #: Which cells were hidden by their owner when the table went stacked, which hides some of its own; the desk form
        #: puts each cell back as it was, as ``widgets.form_grid.FormGrid._arrange`` does for its entries.
        self._hidden_before_stacking: dict[tuple[int, int], bool] = {}
        self._stacked = False
        form_registry.register(self, self._apply_phone)

    def setColumnStretch(self, column: int, stretch: int) -> None:  # noqa: N802 — QGridLayout's name
        self._grid.setColumnStretch(column, stretch)

    def addWidget(self, widget: QWidget, row: int, column: int) -> None:  # noqa: N802 — QGridLayout's name
        """Take a cell into its column. The stacked form is put on by the form registry, once the table is shown."""
        self._cells[(row, column)] = widget
        if self._stacked:
            self._arrange()
        else:
            self._grid.addWidget(widget, row, column)

    def is_stacked(self) -> bool:
        return self._stacked

    def _columns(self) -> int:
        return max((column for _row, column in self._cells), default=0)

    def _wants_stacked(self, phone: bool) -> bool:
        return bool(phone) and self._columns() >= _COLUMNS_THAT_STACK

    def _apply_phone(self, phone: bool) -> None:
        stacked = self._wants_stacked(phone)
        if stacked != self._stacked:
            if stacked:
                self._hidden_before_stacking = {key: w.isHidden() for key, w in self._cells.items()}
            self._stacked = stacked
            self._arrange()

    def _arrange(self) -> None:
        grid = self._grid
        for widget in self._cells.values():
            grid.removeWidget(widget)
        for copy in self._copies:
            grid.removeWidget(copy)
            copy.hide()                 # deleteLater is deferred: until then the old copy would still be on screen
            copy.deleteLater()
        self._copies = []
        if not self._stacked:
            for (row, column), widget in self._cells.items():
                grid.addWidget(widget, row, column)
                widget.setHidden(self._hidden_before_stacking.get((row, column), False))
            self._hidden_before_stacking = {}
            return
        heads = {column: widget for (row, column), widget in self._cells.items() if row == 0 and column > 0}
        for widget in list(self._cells.values()):
            if widget in heads.values() or self._cells.get((0, 0)) is widget:
                widget.hide()
        line = 0
        for row in sorted({row for row, _column in self._cells if row > 0}):
            name = self._cells.get((row, 0))
            if name is not None:
                grid.addWidget(name, line, 0, 1, 2)
                name.setHidden(self._hidden_before_stacking.get((row, 0), False))
                line += 1
            for column in sorted(heads):
                cell = self._cells.get((row, column))
                if cell is None:
                    continue
                caption = self._caption_for(heads[column])
                grid.addWidget(caption, line, 0)
                grid.addWidget(cell, line, 1)
                cell.setHidden(self._hidden_before_stacking.get((row, column), False))
                line += 1

    def _caption_for(self, head: QWidget) -> QLabel:
        """A copy of column header *head* for one channel's row of the stacked form."""
        source = head if isinstance(head, QLabel) else QLabel(self)
        caption = QLabel(source.text(), self)
        caption.setProperty("textRole", source.property("textRole"))
        caption.setToolTip(source.toolTip())
        caption.setWordWrap(True)
        caption.show()
        self._copies.append(caption)
        return caption
