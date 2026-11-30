"""Review CSV's two commands as specs (``ui.controls``): *Refresh* and *Open in Segmentation*.

*Open in Segmentation* does what double-clicking a row does, as a button a user can see; it is greyed, saying why,
until a row of the table is selected. They hold no value, so :class:`ReviewCsvStore` has no state paths.

Hand-built: the Well label and the FOV and Timepoint pickers. The renderer offers their values from the plate and
reads them back by text (``image_browser/review_image``), as the Segmentation page's do, and the table itself.
"""

from __future__ import annotations

from collections.abc import Callable

from ui.controls import spec as k
from ui.controls.spec import ControlSpec

#: The button that does what double-clicking a row does.
OPEN_ROW_TEXT = "Open in Segmentation"
NO_ROW_SELECTED = "Select a row of the table."


class ReviewCsvStore:
    """What the two commands do, over the page's table."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx
        #: What the two commands run, set by the tab (the page's own refresh and its open-the-selected-row).
        self.on_refresh: Callable[[], None] = lambda: None
        self.on_open: Callable[[], None] = lambda: None

    @property
    def table(self):
        return self.ctx.widgets.get_or_none("_review_csv_table")

    def read(self, path: str):
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        raise KeyError(path)

    def has_selection(self) -> bool:
        table = self.table
        return table is not None and bool(table.selectedItems())

    def refresh(self) -> None:
        self.on_refresh()

    def open_selected_row(self) -> None:
        self.on_open()


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="refresh", kind=k.ACTION, label="Refresh", place=k.band(), button=k.DEFAULT,
                on_press=lambda s: s.refresh()),
    ControlSpec(id="open_row", kind=k.ACTION, label=OPEN_ROW_TEXT, place=k.band(), button=k.DEFAULT,
                on_press=lambda s: s.open_selected_row(),
                disabled=lambda s: None if s.has_selection() else NO_ROW_SELECTED,
                tooltip="Show the selected row's cell in Segmentation (double-clicking the row does the same)",
                registry="_review_csv_open_btn"),
)
