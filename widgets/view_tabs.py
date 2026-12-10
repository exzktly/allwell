"""ViewTabs — the views of one page, drawn as the page tabs the rest of the application draws.

The design language's rule: views of a page are tabs, never a segmented control (ARCHITECTURE.md §8, *The design
language*). A segmented control chooses a value that changes what the page computes; a tab row chooses which part of
the page is on screen. This is a ``QTabBar`` carrying the ``ViewTabs`` object name, which the application sheet styles
with the nested page-tab bars (Home's, Image Browser's, Plotting's), so a page's own views look like the tabs one level
up.

Each tab carries a value (``addView(label, data)``), and :meth:`bindingAdapter` binds that value the way a segmented
control's is bound, so a spec of kind ``tabs`` (``ui.controls.spec.TABS``) drives it through a binder.

No All-Well coupling — a plain reusable widget.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTabBar, QWidget


class ViewTabs(QTabBar):
    """A tab row whose tabs carry values."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ViewTabs")
        self.setExpanding(False)
        self.setElideMode(Qt.ElideNone)
        self.setUsesScrollButtons(True)
        self.setDrawBase(False)
        self.setDocumentMode(True)

    def addView(self, label: str, data: Any = None) -> int:  # noqa: N802 — Qt naming
        """Add a tab reading *label* that stands for *data* (the label itself when *data* is ``None``)."""
        i = self.addTab(label)
        self.setTabData(i, label if data is None else data)
        return i

    def currentData(self) -> Any:  # noqa: N802 — Qt naming
        i = self.currentIndex()
        return self.tabData(i) if i >= 0 else None

    def setCurrentData(self, data: Any) -> bool:  # noqa: N802 — Qt naming
        """Show the tab standing for *data*; ``False`` (and nothing moved) when no tab does."""
        for i in range(self.count()):
            if self.tabData(i) == data:
                self.setCurrentIndex(i)
                return True
        return False

    def bindingSetOptions(self, options) -> None:  # noqa: N802 — Qt naming
        """Replace the tabs with *options* (each with ``.value`` and ``.label``), keeping the current value if it is
        still offered."""
        keep = self.currentData()
        blocked = self.blockSignals(True)
        try:
            while self.count():
                self.removeTab(0)
            for o in options:
                i = self.addView(o.label, o.value)
                self.setTabEnabled(i, getattr(o, "enabled", True))
                if getattr(o, "tip", ""):
                    self.setTabToolTip(i, o.tip)
            if keep is not None:
                self.setCurrentData(keep)
        finally:
            self.blockSignals(blocked)

    def bindingAdapter(self):  # noqa: N802 — Qt naming
        """``(getter, setter, change_signal)``: the bound value is the current tab's data."""
        return (self.currentData, self.setCurrentData, self.currentChanged)
