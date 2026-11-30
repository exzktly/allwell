"""The two list controls of the Properties sidebar, as widgets a binder can adopt (``ui.controls.build.adopt``).

* :class:`OrderedList` — a heading, a list whose rows are moved up and down, and **Apply**. Its value is the rows as
  ``(token, label)`` pairs in their order. Moving a row *stages* the order and writes nothing; **Apply** is the one thing
  that writes, so the signal the adapter watches is :attr:`OrderedList.applied`. A refresh the binder makes while a
  staged order is waiting leaves it alone, as a range page leaves a number being typed; :meth:`OrderedList.discard`
  drops it (the sidebar does when the selection or the replicate sets change, which is when the list is rebuilt).
* :class:`GateNameList` — one editable name for each gate drawn on the scatter, each with a caption naming the metric pair
  it was drawn on. Its value is ``(name, caption)`` pairs; a name committed by the person (Enter or leaving the field)
  is the change the adapter watches.

Both are plain widgets; what the rows are and what a write does is the store's (``controls.StyleStore``).
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget,
)

from ui import buttons, theme

#: The tallest a list grows before it scrolls.
LIST_MAX_H = 140


class OrderedList(QWidget):
    """Rows to put in order, then **Apply**."""

    #: The order was applied: ``[(token, label), …]`` as the rows stand.
    applied = Signal(object)

    def __init__(self, heading: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        sp = theme.Spacing
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, sp.xs, 0, 0)
        lay.setSpacing(sp.xs)
        lay.addWidget(QLabel(heading))
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setMaximumHeight(LIST_MAX_H)
        lay.addWidget(self.list)
        row = QWidget(self)
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(sp.xs)
        rl.addWidget(buttons.icon_button("chevron-up", "Move up", on_click=lambda: self.move(-1)))
        rl.addWidget(buttons.icon_button("chevron-down", "Move down", on_click=lambda: self.move(+1)))
        apply_button = buttons.default("Apply")
        apply_button.clicked.connect(lambda _=False: self._apply())
        self.apply_button = apply_button
        rl.addWidget(apply_button)
        rl.addStretch(1)
        lay.addWidget(row)
        self._staged = False

    def pairs(self) -> list[tuple[str, str]]:
        out = []
        for i in range(self.list.count()):
            item = self.list.item(i)
            token = item.data(Qt.UserRole)
            out.append((str(token) if token else item.text(), item.text()))
        return out

    def move(self, delta: int) -> None:
        """Shift the selected row up (-1) or down (+1); the new order is staged until Apply."""
        row = self.list.currentRow()
        new_row = row + int(delta)
        if row < 0 or not (0 <= new_row < self.list.count()):
            return
        item = self.list.takeItem(row)
        self.list.insertItem(new_row, item)
        self.list.setCurrentRow(new_row)
        self._staged = True

    def _apply(self) -> None:
        self._staged = False                  # what is applied is the state's now
        self.applied.emit(self.pairs())

    def staged(self) -> bool:
        return self._staged

    def discard(self) -> None:
        """Forget a staged order: the next refresh shows the state's."""
        self._staged = False

    def setPairs(self, pairs) -> None:  # noqa: N802 — Qt naming
        """Show *pairs* in order (what the state holds), unless an order is staged and not yet applied."""
        if self._staged:
            return
        self.list.blockSignals(True)
        self.list.clear()
        for token, label in pairs:
            item = QListWidgetItem(str(label))
            item.setData(Qt.UserRole, token)
            self.list.addItem(item)
        self.list.blockSignals(False)

    def bindingAdapter(self):  # noqa: N802 — Qt naming
        return (self.pairs, self.setPairs, self.applied)


class GateNameList(QWidget):
    """An editable name for each gate, with the metrics it was drawn on beneath."""

    #: A name was committed: ``[(name, caption), …]`` with that name changed.
    renamed = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(theme.Spacing.xs)
        self._edits: list[QLineEdit] = []
        self._captions: list[str] = []

    def pairs(self) -> list[tuple[str, str]]:
        return [(edit.text(), caption) for edit, caption in zip(self._edits, self._captions)]

    def setPairs(self, pairs) -> None:  # noqa: N802 — Qt naming
        """Show a field for each gate. The fields are rebuilt only when the gates are not the ones shown; a field
        holding what the person typed (a name the store refused) is put back to the state's name."""
        pairs = [(str(n), str(c)) for n, c in pairs]
        if [c for _n, c in pairs] == self._captions and len(pairs) == len(self._edits):
            for edit, (name, _c) in zip(self._edits, pairs):
                # A name being typed and not committed is the person's: a refresh another control caused must not erase it
                # (Qt sets ``isModified`` on typing only; a commit clears it, so a refused name is put back).
                if edit.text() != name and not edit.isModified():
                    edit.setText(name)
            return
        while self._lay.count():
            item = self._lay.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._edits, self._captions = [], []
        for name, caption in pairs:
            edit = QLineEdit(name)
            edit.setToolTip("Rename this gate (used by the Cell Gating filter).")
            # editingFinished can fire twice (focus-out + Enter): the store commits once, and the field shows what the
            # store kept.
            edit.editingFinished.connect(lambda e=edit: self._commit(e))
            self._lay.addWidget(edit)
            self._edits.append(edit)
            self._captions.append(caption)
            if caption:
                label = QLabel(caption)
                label.setProperty("textRole", "help")
                label.setWordWrap(True)
                label.setToolTip("The x and y metrics this gate was drawn on. It filters "
                                 "cells by those columns whatever the plot currently shows.")
                self._lay.addWidget(label)

    def _commit(self, edit: QLineEdit) -> None:
        edit.setModified(False)                # what was typed is the store's to keep or refuse now
        self.renamed.emit(self.pairs())

    def bindingAdapter(self):  # noqa: N802 — Qt naming
        return (self.pairs, self.setPairs, self.renamed)
