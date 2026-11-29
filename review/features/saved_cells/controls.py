"""The Saved Cells page's row commands as specs (``ui.controls``): what to do with the selected saved set (View in Cell
Browser, Highlight on scatter, Exclude from analysis, a rename field, Delete), the selected gate (View in Cell Browser,
Manage on Cell Gating) and the selected nanowell subset (Use on Nanowells page).

Each acts on the row selected in its table, so each is offered only while one is, and a greyed one says what to select.
The two toggles (a set is highlighted, a set is excluded) read the selected row's own state — one set at a time can be
either — and press through the same toggles the controller always had. :class:`SavedCellsStore` is the page seen as a
store; its paths are ``saved_cells.highlight``, ``saved_cells.exclude`` and ``saved_cells.rename``.

Highlight and Exclude are checkboxes rather than switches: a switch is only for an inspector row, and these sit in a
page's button rows. They were checkable buttons, which the design language does not allow a toggle to be.
"""

from __future__ import annotations

from typing import Any

from review.features.saved_cells import collect
from review.features.saved_cells import controller as ctl
from ui.controls import spec as k
from ui.controls.spec import ControlSpec

NO_SET = "Select a saved set."
NO_GATE = "Select a gate."
NO_SUBSET = "Select a saved subset."


def _selected(table) -> str | None:
    items = table.selectedItems()
    return items[0].data(256) if items else None


class SavedCellsStore:
    """The page's selection and what each command does to it."""

    def __init__(self, page) -> None:
        self.page = page
        self.ctx = page.ctx

    # ── the selected rows ───────────────────────────────────────────────────
    def set_name(self) -> str | None:
        return _selected(self.page.sets)

    def set_row(self):
        name = self.set_name()
        return next((r for r in self.page._set_rows if r.name == name), None)

    def gate_name(self) -> str | None:
        return _selected(self.page.gates)

    def subset_name(self) -> str | None:
        return _selected(self.page.subsets)

    # ── paths ───────────────────────────────────────────────────────────────
    def read(self, path: str) -> Any | None:
        row = self.set_row()
        if path == "saved_cells.highlight":
            return bool(row and row.highlighted)
        if path == "saved_cells.exclude":
            return bool(row and row.excluded)
        if path == "saved_cells.rename":
            return row.name if row else ""
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        row = self.set_row()
        if path == "saved_cells.highlight":
            if row is not None and bool(value) != bool(row.highlighted):
                ctl.toggle_highlight(self.ctx, row.name)
                self.page.refresh()
        elif path == "saved_cells.exclude":
            if row is not None and bool(value) != bool(row.excluded):
                ctl.toggle_exclude(self.ctx, row.name)
                self.page.refresh()
        elif path == "saved_cells.rename":
            new = str(value or "").strip()
            if row is not None and new and new != row.name and ctl.rename(self.ctx, row.name, new):
                self.page._keep_set = new
                self.page.refresh()
        else:
            raise KeyError(path)

    # ── commands ────────────────────────────────────────────────────────────
    def view_set(self) -> None:
        if (name := self.set_name()):
            ctl.view_set(self.ctx, name)

    def delete_set(self) -> None:
        if (name := self.set_name()):
            ctl.delete(self.ctx, name)
            self.page.refresh()

    def view_gate(self) -> None:
        if (name := self.gate_name()):
            ctl.view_gate(self.ctx, name)

    def manage(self) -> None:
        ctl.open_cell_gating(self.ctx)

    def use_subset(self) -> None:
        if (name := self.subset_name()):
            ctl.use_subset(self.ctx, name)


def _needs(which: str, reason: str):
    return lambda s: None if getattr(s, which)() is not None else reason


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="view_set", kind=k.ACTION, label="View in Cell Browser", place=k.card("Sets"), button=k.DEFAULT,
                on_press=lambda s: s.view_set(), disabled=_needs("set_name", NO_SET),
                tooltip="Open Image Browser → Cell Browser showing this set's cells."),
    ControlSpec(id="highlight", kind=k.CHECKBOX, label="Highlight on scatter", place=k.card("Sets"),
                bind="saved_cells.highlight", disabled=_needs("set_name", NO_SET),
                tooltip="Draw this set's cells solid over a faded cloud on the per-cell Scatter. "
                        "Changes no number. Untick to stop."),
    ControlSpec(id="exclude", kind=k.CHECKBOX, label="Exclude from analysis", place=k.card("Sets"),
                bind="saved_cells.exclude", disabled=_needs("set_name", NO_SET),
                tooltip="Leave this set's cells out of every plot, statistic and export. One set at a time; "
                        "untick to bring them back."),
    ControlSpec(id="rename", kind=k.TEXT, label="Rename", place=k.card("Sets", "edit"), bind="saved_cells.rename",
                placeholder="Rename the selected set", disabled=_needs("set_name", NO_SET),
                label_hidden="a field in the row of the set's commands, named by its placeholder as it always was",
                extra={"sample": "Renamed set"}),
    ControlSpec(id="delete", kind=k.ACTION, label="Delete", place=k.card("Sets", "edit"), button=k.DEFAULT,
                on_press=lambda s: s.delete_set(), disabled=_needs("set_name", NO_SET),
                tooltip="Delete the selected set. Its cells are not changed."),
    ControlSpec(id="view_gate", kind=k.ACTION, label="View in Cell Browser", place=k.card("Gates"),
                button=k.DEFAULT, on_press=lambda s: s.view_gate(), disabled=_needs("gate_name", NO_GATE),
                tooltip="Open Image Browser → Cell Browser showing the cells inside this gate alone."),
    ControlSpec(id="manage", kind=k.ACTION, label="Manage on Cell Gating", place=k.card("Gates"),
                button=k.DEFAULT, on_press=lambda s: s.manage(),
                tooltip="Go to Home → Cell Gating, where gates are applied to the Included or ON cells."),
    ControlSpec(id="use_subset", kind=k.ACTION, label="Use on Nanowells page", place=k.card("Subsets"),
                button=k.DEFAULT, on_press=lambda s: s.use_subset(), disabled=_needs("subset_name", NO_SUBSET),
                visible=lambda s: collect.subset_rows(s.page.ctx) is not None,
                tooltip="Make this the Nanowells page's Subset and go to that page."),
)
