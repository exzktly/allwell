"""The Nanowells page's *Excluded (n)* menu, which brings excluded wells back (**Exclude** itself is a spec).

Every control writes through the controller (``set_well_excluded``, ``restore_every_well``), which keeps the list on
``NanowellState.excluded_wells`` and redraws; ``controller.page_groups`` is what leaves the wells out.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtWidgets import QMenu, QToolButton

from review.features.nanowell import controller as nwc
from ui import buttons

EXCLUDE_TIP = ("Leave this well out of every figure on this page — Distribution, Trajectories, Position, Extremes, "
                "Array and Identity — and out of Save nanowell data. Each figure then says which wells are left out.\n"
                "Only this page: the well stays in the rest of Review. Bring it back from Excluded on the band.")
EXCLUDED_TIP = "The wells left out of this page's figures. Choose one to bring it back."


@dataclass
class ExcludeControls:
    """The *Excluded* menu with its own scope (the **Exclude** command is a spec: ``_section_controls``)."""
    ctx: object
    excluded: object
    excluded_group: object = None

    def refresh(self, st) -> None:
        """*Excluded* listing the excluded wells, shown only when any is."""
        fill_excluded(self.excluded, st.excluded_wells, self.ctx)
        if self.excluded_group is not None:
            self.excluded_group.setVisible(bool(st.excluded_wells))


def build_exclude_controls(ctx) -> ExcludeControls:
    """The *Excluded* menu; the page places it on the Data page's Wells section."""
    excluded = buttons.tool_button()
    excluded.setPopupMode(QToolButton.InstantPopup)
    # The theme's one shared chevron (``hasMenu``) is this button's only arrow, so its text carries no "▾": a caret in
    # the label beside the indicator Qt draws for any button with a menu is two arrows, one large and one small.
    excluded.setProperty("hasMenu", True)
    excluded.setToolTip(EXCLUDED_TIP)
    excluded.setMenu(QMenu(excluded))
    ctx.widgets.register("_nw_excluded_wells_btn", excluded)
    return ExcludeControls(ctx, excluded)


def fill_excluded(button, wells, ctx) -> None:
    """*Excluded (n)*: one entry per excluded well that brings it back, and one that brings back all of them."""
    button.setText(f"Excluded ({len(wells)})")
    menu = button.menu()
    menu.clear()
    for well in wells:
        menu.addAction(f"Restore {well}", lambda w=well: nwc.set_well_excluded(ctx, w, False))
    if len(wells) > 1:
        menu.addSeparator()
        menu.addAction("Restore every well", lambda: nwc.restore_every_well(ctx))
