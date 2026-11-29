"""The Nanowells page's two inspector pages, **Data** and **Display**: every control the band does not hold, in eyebrow
sections.

The band of every Nanowells view is one row — *Metric*, *Channel*, the *Timepoint* where the view draws one timepoint
(and the *Well* where it draws one well), and *Along x* where the view has one — ending in the tab group Data · Appearance · Detail · Share
(ARCHITECTURE.md §8, *The pages*); QC's band adds its one action, *Resolve*. Everything else is a section of one of two pages:

* the **Data page** (``inspector_panels.make_data_page``): what changes the numbers — *Subset* (its list and the row
  that opens its conditions), *Cohort*, *Baseline*, *Smoothing*, *Statistics* (the test and what it compares) and
  *Wells* (Exclude). At the desk it is the inspector's Data tab, with no button on the band; on a phone it is the
  Controls sheet's *Settings ›* row.
* the **Display page** (the top of the inspector's Appearance tab): how the open view draws what was
  computed — *Plot* (Show, Bins, Group by, Colour & split), the view's own section (Array, QC, Identity, Extremes),
  *Go to a nanowell* and *Pictures*.

A control keeps the registry name it had on the band and the visibility rule its view gave it: a view still shows and
hides a control's *group* (the item :meth:`PageSection.add_scope` returns, as :meth:`ControlBand.add_scope` did), and
a page shows a section's eyebrow only while one of its groups is shown (:meth:`SectionedPage.refresh`, called at the
end of the page's refresh). A builder that took the band to add its controls to is handed a section instead: a
section answers ``add_scope`` and ``add_action`` the way the band does, so no builder changed but for what it is
given.

Not a band, and not a flow: a section stacks its groups, each a label above its control, and a group of several
controls wraps inside the page's width (``widgets.button_row.ButtonRow``).
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QVBoxLayout, QWidget

from ui import text_roles, theme
from widgets.button_row import ButtonRow


class PageSection(QWidget):
    """An eyebrow and the groups under it, shown while one of the groups is."""

    def __init__(self, title: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("NanowellDisplaySection")
        self._title = title
        self._groups: list[QWidget] = []
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._column.setSpacing(theme.Spacing.sm)
        self._eyebrow = text_roles.eyebrow(title, self)
        self._column.addWidget(self._eyebrow)

    @property
    def title(self) -> str:
        return self._title

    def groups(self) -> list[QWidget]:
        return list(self._groups)

    def add_scope(self, label: str, *widgets: QWidget, trailing: bool = False) -> QWidget:
        """Add a control, with *label* above it when given, as one group. Returns the group, which a view shows and
        hides. (*trailing* is the band's, for a pinned item; a page has no end to pin to and ignores it.)"""
        if not widgets:
            raise ValueError("add_scope needs at least one widget")
        if label:
            item = QWidget(self)
            item.setObjectName("NanowellDisplayGroup")
            column = QVBoxLayout(item)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(theme.Spacing.xs)
            caption = text_roles.field_label(label, item)
            column.addWidget(caption)
            column.addWidget(widgets[0] if len(widgets) == 1 else ButtonRow(item, *widgets))
        elif len(widgets) == 1:
            item = widgets[0]
            item.setParent(self)
        else:
            item = ButtonRow(self, *widgets)
        self._column.addWidget(item, 0, Qt.AlignLeft)
        self._groups.append(item)
        return item

    def add_action(self, widget: QWidget) -> QWidget:
        """A button of the section, as :meth:`ControlBand.add_action` takes one."""
        return self.add_scope("", widget)

    def add_row(self, caption: str, *widgets: QWidget) -> QWidget:
        """One line of the section — *caption* beside its controls — as a group a view shows and hides."""
        row = ButtonRow(self)
        row.setObjectName("NanowellValuesRow")
        if caption:
            row.add(text_roles.field_label(caption, row))
        for widget in widgets:
            row.add(widget)
        self._column.addWidget(row, 0, Qt.AlignLeft)
        self._groups.append(row)
        return row

    def sync(self) -> None:
        """Show the section while one of its groups is shown."""
        self.setVisible(any(not group.isHidden() for group in self._groups))


class SectionedPage:
    """The sections of one inspector page (Data or Display), in the order they were made."""

    def __init__(self, panel: QWidget, layout: QVBoxLayout) -> None:
        self.panel = panel
        self._layout = layout
        self._sections: list[PageSection] = []

    def section(self, title: str) -> PageSection:
        section = PageSection(title, self.panel)
        self._layout.addWidget(section)
        self._sections.append(section)
        return section

    def sections(self) -> list[PageSection]:
        return list(self._sections)

    def refresh(self) -> None:
        for section in self._sections:
            section.sync()


def is_offered(ctx, widget: QWidget) -> bool:
    """Whether *widget* is offered on the page now: on screen, or on the Data or Display page with its group shown.

    A control on either page is not on screen until the inspector shows it, so "is it shown" means "does its view
    show its group": what a test of which controls a view offers has to ask."""
    for key in ("_nw_data_panel", "_nw_display_panel"):
        panel = ctx.widgets.get_or_none(key)
        if panel is not None and panel.isAncestorOf(widget):
            return widget.isVisibleTo(panel)
    return widget.isVisibleTo(ctx.window)
