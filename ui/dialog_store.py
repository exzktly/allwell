"""The state of a dialog whose controls are specs (``ui.controls``).

A dialog's fields are bound to paths of a :class:`DialogState`, so what the dialog returns is read from it rather
than from the widgets, and its foot buttons are action specs whose ``on_press`` receives it: ``accept`` and
``reject`` close the dialog the state was handed to (:meth:`attach`). Qt only for the dialog it holds; nothing here
builds a widget.
"""

from __future__ import annotations

import weakref
from typing import Any

from ui.controls.binding import MappingStore


class DialogState(MappingStore):
    """A dict-backed store for one dialog's fields, plus the dialog itself for its foot buttons to close.

    The dialog is held **weakly**: the dialog holds its binder, the binder this store, and a strong reference back
    would keep the dialog's Python wrapper alive after Qt has deleted it on close. A spec's callables take the store
    and reach the dialog through :meth:`call`, or read what they need from :attr:`context`."""

    def __init__(self, values: dict[str, Any] | None = None, *, on_write=None, **context: Any) -> None:
        super().__init__(values, on_write=on_write)
        self._dialog = lambda: None
        #: What the dialog's specs read besides its fields (the roster of scopes, sizes, whether it is busy…).
        self.context = dict(context)

    @property
    def dialog(self):
        return self._dialog()

    def attach(self, dialog) -> "DialogState":
        self._dialog = weakref.ref(dialog)
        return self

    def call(self, name: str, *args: Any) -> Any:
        """Call the dialog's method *name*, if the dialog is still there."""
        dialog = self.dialog
        return getattr(dialog, name)(*args) if dialog is not None else None

    def accept(self) -> None:
        self.call("accept")

    def reject(self) -> None:
        self.call("reject")
