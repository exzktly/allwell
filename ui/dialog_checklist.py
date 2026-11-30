"""A checklist card for a dialog whose body is a list of ticked scopes (Copy analysis, Reset analysis, Local storage).

Each entry is a checkbox spec bound to ``<prefix>.<key>`` on the dialog's :class:`ui.dialog_store.DialogState`, with
a sentence under it (``dialog_chrome.option_row``). An entry that cannot be chosen carries its reason: it is greyed
and says why, never left out. What the dialog returns is read from the state (:func:`ticked`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from PySide6.QtWidgets import QWidget

from ui import dialog_chrome
from ui.controls import spec as k
from ui.controls.spec import ControlSpec


@dataclass(frozen=True)
class Entry:
    """One scope: the *key* the dialog returns, its *title*, the sentence *detail* under it, whether it starts
    *ticked*, and the *reason* it cannot be chosen (``None`` when it can)."""

    key: str
    title: str
    detail: str
    ticked: bool = True
    reason: str | None = None


def path_of(prefix: str, key: str) -> str:
    return f"{prefix}.{key}"


def initial_values(entries: Sequence[Entry], prefix: str) -> dict[str, bool]:
    return {path_of(prefix, e.key): bool(e.ticked and e.reason is None) for e in entries}


def specs_for(entries: Sequence[Entry], prefix: str, section: str) -> list[ControlSpec]:
    """One checkbox spec per entry, in order."""
    return [ControlSpec(id=f"{prefix}_{e.key}", kind=k.CHECKBOX, label=e.title, place=k.card(section),
                        bind=path_of(prefix, e.key), disabled=(lambda _s, why=e.reason: why))
            for e in entries]


class OptionRows:
    """The rows host (``render_rows``) that puts each checkbox in an ``option_row`` with its detail under it."""

    def __init__(self, parent: QWidget, layout, details: Sequence[str]) -> None:
        self._parent = parent
        self._layout = layout
        self._details = list(details)

    def add_row(self, _caption: str, *widgets: QWidget) -> QWidget:
        row = dialog_chrome.option_row(self._parent, widgets[0], self._details.pop(0))
        self._layout.addWidget(row)
        return row


def ticked(store, entries: Sequence[Entry], prefix: str) -> list[str]:
    """The keys the user left ticked and could choose, in the entries' order."""
    return [e.key for e in entries if e.reason is None and store.read(path_of(prefix, e.key))]
