"""The state of a dialog whose controls are specs (``ui.controls``).

A dialog's fields are bound to paths of a :class:`DialogState`, so what the dialog returns is read from it rather
than from the widgets, and its foot buttons are action specs whose ``on_press`` receives it: ``accept`` and
``reject`` close the dialog the state was handed to (:meth:`attach`). Qt only for the dialog it holds; nothing here
builds a widget.
"""

from __future__ import annotations

from typing import Any

from ui.controls.binding import MappingStore


class DialogState(MappingStore):
    """A dict-backed store for one dialog's fields, plus the dialog itself for its foot buttons to close."""

    def __init__(self, values: dict[str, Any] | None = None, **context: Any) -> None:
        super().__init__(values)
        self.dialog = None
        #: What the dialog's specs read besides its fields (the roster of scopes, the ctx…), by name.
        self.context = dict(context)

    def attach(self, dialog) -> "DialogState":
        self.dialog = dialog
        return self

    def accept(self) -> None:
        if self.dialog is not None:
            self.dialog.accept()

    def reject(self) -> None:
        if self.dialog is not None:
            self.dialog.reject()
