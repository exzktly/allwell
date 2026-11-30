"""The Image Table's **Cell** page as control specs: which cell (a row and a column of the rendered grid) and that cell's
four values (well, channel, timepoint, FOV).

The page is built for the inspector when its row is pressed and deleted when it leaves (``make_spec_panel``); the choice of
cell is a small state of its own (:class:`CellSelection`, held under ``_image_table_cell_selection`` in the page's widget
registry) and the values are the grid's: a value is read from the cell and a choice is written with
:func:`~review.features.image_browser.image_table.grid_ops.set_cell_value`, which gives that one cell the value and
renders the table again. :class:`CellStore` is the only place that knows how a path maps onto either.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QWidget

from review.core.inspector_panels import make_spec_panel
from review.features.image_browser.image_table import grid_ops
from review.features.image_browser.image_table.grid_layout import _all_dim_options
from review.features.image_browser.image_table.grid_ops import cell_at, set_cell_value
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

CELL_TITLE = "Cell"
#: What the page says while there is a grid, and while there is none (it is also why the choices are greyed).
NOTE = ("Change what one cell of the table shows. The table's shape comes from the builder above; this is for the "
        "odd cell out.")
NO_TABLE = "Build a table first: there is no cell to change yet."

# (label, dimension name, render-model cell key)
OVERRIDE_DIMS = (
    ("Well", "well", "well"),
    ("Channel", "channel", "chan"),
    ("Timepoint", "timepoint", "tp"),
    ("FOV", "fov", "fov"),
)


class CellSelection:
    """Which cell the page is on, a zero-based row and column, and the page's note while it is open."""

    def __init__(self) -> None:
        self.r = 0
        self.c = 0
        self.note = None


def cells_of(ctx) -> list:
    return getattr(ctx.runtime.image_table, "cells", None) or []


class CellStore:
    """The Cell page's state as paths: ``cell.row`` and ``cell.col`` (the one-based numbers the lists show) and
    ``cell.value.<key>`` (a value of the cell chosen)."""

    def __init__(self, ctx, selection: CellSelection) -> None:
        self.ctx, self.sel = ctx, selection

    def selected(self) -> tuple[int, int]:
        """The cell chosen, held inside the grid as it stands now."""
        cells = cells_of(self.ctx)
        r = min(max(self.sel.r, 0), max(len(cells) - 1, 0))
        width = len(cells[r]) if cells else 0
        return r, min(max(self.sel.c, 0), max(width - 1, 0))

    def cell(self) -> dict:

        return cell_at(self.ctx, *self.selected()) or {}

    def read(self, path: str) -> Any | None:
        if not cells_of(self.ctx):
            return None
        r, c = self.selected()
        if path == "cell.row":
            return str(r + 1)
        if path == "cell.col":
            return str(c + 1)
        return str(self.cell().get(path.rpartition(".")[2], "") or "")

    def write(self, path: str, value) -> None:
        if path == "cell.row":
            self.sel.r, self.sel.c = int(value) - 1, self.selected()[1]
        elif path == "cell.col":
            self.sel.c = int(value) - 1
        else:

            r, c = self.selected()
            set_cell_value(self.ctx, r, c, path.rpartition(".")[2], str(value))


def _row_options(store) -> list[Option]:
    return [Option(str(i + 1), str(i + 1)) for i in range(len(cells_of(store.ctx)))]


def _col_options(store) -> list[Option]:
    cells = cells_of(store.ctx)
    width = len(cells[store.selected()[0]]) if cells else 0
    return [Option(str(i + 1), str(i + 1)) for i in range(width)]


def _no_table(store) -> str | None:
    return None if cells_of(store.ctx) else NO_TABLE


def _value_options(dim: str, key: str):
    def options(store) -> list[Option]:
        current = str(store.cell().get(key, "") or "")
        listed = [str(v) for v in _all_dim_options(store.ctx, dim)]
        if current and current not in listed:
            listed.append(current)            # what the cell holds is always listed
        return [Option(v, v) for v in listed]
    return options


_PAGE = k.data("Cell")
ROW = ControlSpec(id="cell_row", kind=k.CHOICE, label="Row", place=_PAGE, bind="cell.row", options=_row_options,
                  disabled=_no_table, registry="_image_table_cell_row_cb")
COLUMN = ControlSpec(id="cell_col", kind=k.CHOICE, label="Column", place=_PAGE, bind="cell.col", options=_col_options,
                     disabled=_no_table, registry="_image_table_cell_col_cb")
VALUES = tuple(
    ControlSpec(id=f"cell_{key}", kind=k.CHOICE, label=label, place=_PAGE, bind=f"cell.value.{key}",
                options=_value_options(dim, key), disabled=_no_table, registry=f"_image_table_cell_{key}_cb",
                extra={"clear_unmatched": True})   # a cell with no value for a dimension shows none, never another's
    for label, dim, key in OVERRIDE_DIMS)
SPECS: tuple[ControlSpec, ...] = (ROW, COLUMN, *VALUES)


def build_cell_row(ctx, parent: QWidget) -> QWidget:
    """The action strip's **Cell** row; pressing it builds the page (``_cell_controls``: which cell, and its four values)
    for the inspector, and the page is deleted when it leaves."""
    from PySide6.QtWidgets import QLabel

    from ui.controls.binding import Binder
    from ui.controls.build import ColumnRows, render_rows

    selection = ctx.widgets.register("_image_table_cell_selection", CellSelection())
    binder = ctx.widgets.register("_image_table_cell_binder", Binder(CellStore(ctx, selection)))

    def build(panel: QWidget, layout) -> None:
        note = QLabel("", panel)
        note.setProperty("textRole", "help")
        note.setWordWrap(True)
        layout.addWidget(note)
        selection.note = note
        render_rows(ColumnRows(panel, layout), list(SPECS), binder, registry=ctx.widgets)
        binder.refresh()

    def say_note() -> None:
        import shiboken6

        if selection.note is not None and shiboken6.isValid(selection.note):
            selection.note.setText(NOTE if cells_of(ctx) else NO_TABLE)

    binder.after_refresh(say_note)
    button = make_spec_panel(grid_ops.CELL_TITLE, parent, build, ctx=ctx, tab="data")
    button.setToolTip("Change what one cell of the table shows "
                      "(right-clicking a cell opens this for that cell)")
    ctx.widgets.register("_image_table_cell_btn", button)
    return button
