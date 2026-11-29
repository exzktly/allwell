"""Batch Export's page-level commands as specs (``ui.controls``), shared by every mode: *Sync from app* in the page's
title, and *Clear all* and *Add group* in the Groups card's heading.

Clear all is greyed, saying why, while there is no group to clear. The commands hold no value, so
:class:`PanelStore` — the panel seen as a store — has no state paths.

What stays hand-built, and why this is not yet the whole of R25:

* **Export**, the title's one primary: ``render_actions`` leaves a primary to its own row.
* **Quick setup**, the Groups heading's menu button.
* **The Output and Plot forms.** Each control there (Folder and Browse, Format, Style preset, Also write, the Write to
  destinations, the Channel, Property and Fold change rows, the axes block, the timepoint list, and each mode's own
  rows) holds its value in its widget, which a run reads when Export is pressed (``self._out_dir_edit.text()``,
  ``self._fmt_cb.currentText()``, …) and which some two dozen tests drive by attribute. Converting them is moving each
  value onto a typed panel state first — the rest of the work, and the part that needs the batch lane run between
  steps.
"""

from __future__ import annotations

from ui.controls import spec as k
from ui.controls.spec import ControlSpec

NO_GROUPS = "There are no export groups to clear."


class PanelStore:
    """What the three commands do to the panel."""

    def __init__(self, panel) -> None:
        self.panel = panel

    def read(self, path: str):
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        raise KeyError(path)

    def has_groups(self) -> bool:
        return bool(self.panel._groups)


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="sync", kind=k.ACTION, label="Sync from app", place=k.card("Title"), button=k.QUIET,
                on_press=lambda s: s.panel._sync_from_app(),
                tooltip="Replace the export groups with the app's replicate sets."),
    ControlSpec(id="clear_all", kind=k.ACTION, label="Clear all", place=k.card("Groups"), button=k.QUIET,
                on_press=lambda s: s.panel._grp_clear_all(),
                disabled=lambda s: None if s.has_groups() else NO_GROUPS),
    ControlSpec(id="add_group", kind=k.ACTION, label="Add group", place=k.card("Groups"), button=k.DEFAULT,
                on_press=lambda s: s.panel._grp_add()),
)
