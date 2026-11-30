"""The Ratios page's two table commands as specs (``ui.controls``): *Add ratio* and *Remove selected*.

The page is an edit buffer: a table of ratio rows (each a name, four choices and an ε in cell widgets) that *Apply*
commits to the dataset. The rows are a list the user grows and shrinks, which no control kind describes, so the table
and Apply (the page's one primary, which ``render_actions`` leaves to its own row) stay hand-built. The two commands
that change the list are specs: a greyed *Remove selected* says there is nothing to remove.

:class:`RatiosStore` is the panel itself seen as a store; the commands hold no value, so it has no state paths.
"""

from __future__ import annotations

from ui.controls import spec as k
from ui.controls.spec import ControlSpec

NOTHING_TO_REMOVE = "There is no ratio to remove."


class RatiosStore:
    """What the two commands do to the panel's table."""

    def __init__(self, panel) -> None:
        self.panel = panel

    def has_rows(self) -> bool:
        return self.panel._table.rowCount() > 0

    def read(self, path: str):
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        raise KeyError(path)


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="add", kind=k.ACTION, label="Add ratio", place=k.card("Ratios"), button=k.DEFAULT,
                on_press=lambda s: s.panel._on_add()),
    ControlSpec(id="remove", kind=k.ACTION, label="Remove selected", place=k.card("Ratios"), button=k.DEFAULT,
                on_press=lambda s: s.panel._remove_selected(),
                disabled=lambda s: None if s.has_rows() else NOTHING_TO_REMOVE),
)
