"""The Detail tab's page for a Distribution window held in the Subset (``gate_compute``).

Shown on the inspector's **Detail** tab while the Subset holds a window condition and no nanowell is selected —
opened unasked by *Use as subset*, as the Window page was opened by drawing the box. It reads the condition's name,
how many nanowells it keeps and from which wells, where its box was drawn, and then:

* **Remove from subset** — takes the condition out of the Subset and draws its box again as it was
  (``_window_controller.remove_window_gate``): the undo of *Use as subset*, on the page a person is looking at, at a
  desk and in phone layout alike. The Subset chip under the figure, the other way to it, is the first thing a narrow
  status line moves into its ⋯ menu, and on a phone it always is.
* the nanowells it keeps, one row each; tapping one selects it, which puts that nanowell's site detail on the tab,
  and its **Clear selection** comes back here.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from review.features.nanowell import gate_compute as gc
from ui import buttons
from ui import theme

#: The Detail tab's title while it shows this page.
GATE_TITLE = "Window in the Subset"

_REMOVE_TIP = ("Take this window out of the Subset, so the nanowells outside it come back, and draw its box on the "
               "Distribution again as it was.")


def build_gate_page(ctx, pages_holder: QWidget) -> QWidget:
    """The page, built hidden in *pages_holder* and in no layout, for the inspector's Detail tab. Registers
    ``_nw_gate_page``, ``_nw_gate_heading``, ``_nw_gate_text``, ``_nw_gate_remove_btn``, ``_nw_gate_list`` and
    ``_nw_gate_refresh`` (which returns whether the page has a window condition to show)."""
    from review.features.nanowell import _window_controller as wnc
    from review.features.nanowell import controller as nwc

    page = QWidget(pages_holder)
    lay = QVBoxLayout(page)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(theme.Spacing.sm)
    heading = QLabel("", page)
    heading.setProperty("textRole", "label")
    heading.setWordWrap(True)
    text = QLabel("", page)
    text.setProperty("textRole", "help")
    text.setWordWrap(True)
    text.setTextInteractionFlags(Qt.TextSelectableByMouse)
    remove = buttons.default("Remove from subset", page)
    remove.setToolTip(_REMOVE_TIP)
    members = QListWidget(page)
    members.setToolTip("The nanowells this window keeps. Tap one to see its detail.")
    for widget in (heading, text, remove):
        lay.addWidget(widget)
    lay.addWidget(members, 1)
    page.hide()

    def refresh() -> bool:
        st = ctx.state.feature_slice("nanowell")
        summary = gc.summarise(st.subset, st.gate_windows) if st is not None else None
        if summary is None:
            return False
        heading.setText(summary.heading)
        text.setText("\n".join(summary.lines))
        listed = tuple(tuple(members.item(i).data(Qt.UserRole)) for i in range(members.count()))
        if listed != summary.sites:
            members.clear()
            for site in summary.sites:
                item = QListWidgetItem(gc.site_text(site))
                item.setData(Qt.UserRole, site)
                members.addItem(item)
        return True

    remove.clicked.connect(lambda _=False: wnc.remove_window_gate(ctx))
    members.itemClicked.connect(lambda item: nwc._select(ctx, tuple(item.data(Qt.UserRole))))
    reg = ctx.widgets
    reg.register("_nw_gate_page", page)
    reg.register("_nw_gate_heading", heading)
    reg.register("_nw_gate_text", text)
    reg.register("_nw_gate_remove_btn", remove)
    reg.register("_nw_gate_list", members)
    reg.register("_nw_gate_refresh", refresh)
    return page
