"""Image Table — the per-cell override: the **Cell** page of the inspector.

The drag-and-drop builder shelf owns the table's structure (which dimensions vary
on the Rows / Columns axes, the nested channels, the held Fixed values). This is
the one-off tweak for an irregular cell: a new Well / Channel / Timepoint / FOV
for one cell, chosen from that dimension's available values. The choice is
written straight into the plain render-model cell dict
(``ctx.runtime.image_table.cells[r][c]``) — the same dict the renderer reads —
and the grid re-renders.

The action strip's **Cell** row opens the page: which cell (its row and
column), then one list per dimension. Right-clicking a rendered cell is a
shortcut to the same page with that cell chosen; it was once the only way in,
through the application's one context menu, which a user had to stumble on and
phone layout cannot open at all.
"""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from review.core import inspector_panels
from review.features.image_browser.image_table.controller import (
    image_table_generate,
)

#: The action strip's row, and its page's title.
CELL_TITLE = "Cell"

# (label, dimension name, render-model cell key)
_OVERRIDE_DIMS = (
    ("Well", "well", "well"),
    ("Channel", "channel", "chan"),
    ("Timepoint", "timepoint", "tp"),
    ("FOV", "fov", "fov"),
)


def _cells(ctx) -> list:
    return getattr(ctx.runtime.image_table, "cells", None) or []


def cell_at(ctx, r: int, c: int) -> dict | None:
    cells = _cells(ctx)
    if 0 <= r < len(cells) and 0 <= c < len(cells[r]):
        return cells[r][c]
    return None


def set_cell_value(ctx, r: int, c: int, cell_key: str, value: str) -> bool:
    """Give cell (*r*, *c*) *value* for *cell_key* and re-render. ``False``
    when there is no such cell or it already holds the value."""
    cell = cell_at(ctx, r, c)
    if cell is None or cell.get(cell_key, "") == value:
        return False
    cell[cell_key] = value
    image_table_generate(ctx)
    return True


def build_cell_row(ctx, parent: QWidget) -> QWidget:
    """The action strip's **Cell** row; pressing it builds the page (``cell_controls``: which cell, and its four values)
    for the inspector, and the page is deleted when it leaves."""
    from PySide6.QtWidgets import QLabel

    from review.features.image_browser.image_table import cell_controls as cc
    from ui.controls.binding import Binder
    from ui.controls.build import ColumnRows, render_rows

    selection = ctx.widgets.register("_image_table_cell_selection", cc.CellSelection())
    binder = ctx.widgets.register("_image_table_cell_binder", Binder(cc.CellStore(ctx, selection)))

    def build(panel: QWidget, layout) -> None:
        note = QLabel("", panel)
        note.setProperty("textRole", "help")
        note.setWordWrap(True)
        layout.addWidget(note)
        selection.note = note
        render_rows(ColumnRows(panel, layout), list(cc.SPECS), binder, registry=ctx.widgets)
        binder.refresh()

    def say_note() -> None:
        import shiboken6

        if selection.note is not None and shiboken6.isValid(selection.note):
            selection.note.setText(cc.NOTE if cc.cells_of(ctx) else cc.NO_TABLE)

    binder.after_refresh(say_note)
    button = inspector_panels.make_spec_panel(CELL_TITLE, parent, build, ctx=ctx, tab="data")
    button.setToolTip("Change what one cell of the table shows "
                      "(right-clicking a cell opens this for that cell)")
    ctx.widgets.register("_image_table_cell_btn", button)
    return button


def open_cell(ctx, r: int, c: int) -> None:
    """Show the Cell page on cell (*r*, *c*) — the right-click's shortcut."""
    button = ctx.widgets.get_or_none("_image_table_cell_btn")
    selection = ctx.widgets.get_or_none("_image_table_cell_selection")
    binder = ctx.widgets.get_or_none("_image_table_cell_binder")
    if button is None or selection is None or cell_at(ctx, r, c) is None:
        return
    selection.r, selection.c = r, c
    panel = inspector_panels.panel_of(button)
    if panel is None or not panel.shown:
        inspector_panels.press(button)
    binder.refresh()
