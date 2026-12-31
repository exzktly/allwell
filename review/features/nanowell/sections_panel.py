"""The Nanowells page's two inspector pages, **Data** and **Display**: every control the band does not hold, in eyebrow
sections.

The band of every Nanowells view is one row — *Metric*, *Channel*, the *Timepoint* where the view draws one timepoint
(and the *Well* where it draws one well), and *Along x* where the view has one — ending in the tab group Data · Appearance · Detail · Share
(ARCHITECTURE.md §8, *The pages*); QC's band adds its one action, *Resolve*. Everything else is a section of one of two pages:

* the **Data page** (``inspector_panels.make_data_page``): what changes the numbers — *Subset* (its list and the row
  that opens its conditions), *Cohort*, *Baseline*, *Smoothing*, *Statistics* (the test and what it compares) and
  *Wells* (Exclude). At the desk it is the inspector's Data tab, with no button on the band; on a phone it is the
  Controls sheet's *Subset, baseline & more ›* row.
* the **Display page** (the top of the inspector's Appearance tab): how the open view draws what was
  computed — *Plot* (Show, Bins, Group by, Colour & split), the view's own section (Array, QC, Identity, Extremes),
  *Go to a nanowell* and *Pictures*.

A control keeps the registry name it had on the band and the visibility rule its view gave it: a view still shows and
hides a control's *group* (the item :meth:`PageSection.add_scope` returns, as :meth:`ControlBand.add_scope` did), and
a page shows a section's eyebrow only while one of its groups is shown (:meth:`SectionedPage.refresh`, called at the
end of the page's refresh). A builder that took the band to add its controls to is handed a section instead: a
section answers ``add_scope`` and ``add_action`` the way the band does, so no builder changed but for what it is
given.

Not a band, and not a flow: a section's groups are the design's inspector rows, made as
:class:`ui.controls.build.ColumnRows` makes them (``inspector=True``) — the caption on the left, on one line and cut
short rather than wrapped, the control on the right and never wider than its row, a hairline between rows. So a single
on/off setting is a switch at the right of its caption and a group of check boxes a list of check rows
(``render_rows`` reads the section's ``inspector``), and a row that opens a page (*Conditions*, *Layers*,
*Colour & split*) is a list row: its title, its value and ›. A group of more than two controls (Extremes' *Largest &
smallest*, Identity's two choices and Reset) keeps its caption on the left and wraps its controls inside the right of
the row (``widgets.button_row.ButtonRow``). A number that belongs to a setting sits on that setting's row: the *Rim
focus* percentage beside its switch, the *Smoothing* window beside the kind of average.

A caption that only repeats the section's eyebrow is left out where the section holds one setting — *Subset*'s list
is its section's one setting (the *Conditions* row beside it is a page, not a setting), so the eyebrow names it;
*Baseline* holds two (the baseline and *Average over*), so its row keeps its caption.

A group's visibility is its view's, as before: :meth:`PageSection.add_scope` returns the row for a captioned group and
the widget itself for a single uncaptioned one — which a view (or a builder such as *Colour & split*) shows and hides
directly — and the row then follows that widget, so a hidden control never leaves an empty row and a hairline behind.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget

from ui import text_roles, theme
from ui.controls.build import ColumnRows
from widgets.button_row import ButtonRow

#: The most controls a row holds on one line; a group of more wraps its controls inside the row's right part.
ONE_LINE = 2


class _RowFollows(QObject):
    """Keeps a row shown exactly while the one widget it holds is: a view shows and hides that widget, not the row."""

    def __init__(self, row: QWidget, widget: QWidget) -> None:
        super().__init__(widget)
        self._row = row
        row.setVisible(not widget.isHidden())

    def eventFilter(self, obj, ev) -> bool:  # noqa: N802 - Qt naming
        if ev.type() in (QEvent.ShowToParent, QEvent.HideToParent):
            self._row.setVisible(not obj.isHidden())
        return False


def _as_list_row(widget: QWidget) -> None:
    """A button that opens a page of the inspector, drawn as the design's list row (its title, its value, ›); the row
    round it draws the hairline. A tab's root button and any other control are left as they are."""
    from review.core import inspector_panels
    from widgets.list_row import LIST_ROW_PROPERTY, make_list_row

    panel = inspector_panels.panel_of(widget)
    if (panel is not None and not panel.root) or widget.property(LIST_ROW_PROPERTY):
        widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        widget.setProperty("inspectorRow", True)
        make_list_row(widget, hairline=False)


class PageSection(QWidget):
    """An eyebrow and the rows under it, shown while one of its groups is."""

    #: An inspector page: ``render_rows`` builds the design's switches and check lists in it.
    inspector = True

    def __init__(self, title: str, parent: QWidget) -> None:
        super().__init__(parent)
        self._title = title
        self._groups: list[QWidget] = []
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._column.setSpacing(0)
        self._eyebrow = text_roles.eyebrow(title, self)
        self._column.addWidget(self._eyebrow)
        self._column.addSpacing(theme.Spacing.xs)
        self._rows = ColumnRows(self, self._column, inspector=True)

    @property
    def title(self) -> str:
        return self._title

    def groups(self) -> list[QWidget]:
        return list(self._groups)

    def _row(self, caption: str, widgets) -> QWidget:
        """One inspector row of *widgets* captioned *caption*: on one line, or wrapping inside the row's right part
        when there are more than :data:`ONE_LINE` of them."""
        for widget in widgets:
            if 0 < widget.minimumWidth() == widget.maximumWidth():
                # A control of a fixed width (the Nanowell box) takes no more of the row, and with none taking more the
                # controls sit at the row's right edge rather than the one beside it taking what the box leaves.
                widget.setSizePolicy(QSizePolicy.Fixed, widget.sizePolicy().verticalPolicy())
        if len(widgets) <= ONE_LINE:
            return self._rows.add_row(caption, *widgets)
        flow = ButtonRow(None)
        flow.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        row = self._rows.add_row(caption, flow)
        for widget in widgets:          # after the row is made: a flow sizes each control to its own content
            flow.add(widget)
            _cap_pop_ups(widget)
        return row

    def add_scope(self, label: str, *widgets: QWidget, trailing: bool = False) -> QWidget:
        """Add a control as one row, captioned *label* when given. Returns what a view shows and hides: the row, or a
        single uncaptioned widget itself, which the row then follows. (*trailing* is the band's, for a pinned item; a
        page has no end to pin to and ignores it.)"""
        if not widgets:
            raise ValueError("add_scope needs at least one widget")
        if label or len(widgets) > 1:
            item = self._row(label, widgets)
        else:
            item = widgets[0]
            _as_list_row(item)
            row = self._rows.add_row("", item)
            item.installEventFilter(_RowFollows(row, item))
        self._groups.append(item)
        return item

    def add_action(self, widget: QWidget) -> QWidget:
        """A button of the section, as :meth:`ControlBand.add_action` takes one."""
        return self.add_scope("", widget)

    def add_row(self, caption: str, *widgets: QWidget) -> QWidget:
        """One row of the section — *caption* beside its controls — as a group a view shows and hides (``render_rows``
        hides it with its controls)."""
        row = self._row(caption, widgets)
        self._groups.append(row)
        return row

    def sync(self) -> None:
        """Show the section while one of its groups is shown."""
        self.setVisible(any(not group.isHidden() for group in self._groups))


#: The widest a pop-up in a wrapping row grows, in characters of its own font.
FLOW_COMBO_CHARS = 20


def _cap_pop_ups(widget: QWidget) -> None:
    """Give each pop-up in *widget* a ceiling of :data:`FLOW_COMBO_CHARS` characters. A flow never packs a control below
    what it asks for, so a pop-up sized to its longest entry set the whole row's minimum: Statistics' *Test* asked for
    287 px under a wider fallback font and cut the row's caption *Compare* to 44 px of its 54. A ceiling rather than a
    pinned width, so a short pop-up keeps its own width and phone layout's scaling can still give way (CLAUDE.md
    §7.10 #3); a long entry elides in the closed box and is whole in its list."""
    from PySide6.QtWidgets import QComboBox

    combos = [widget] if isinstance(widget, QComboBox) else widget.findChildren(QComboBox)
    for combo in combos:
        probe = QComboBox()
        probe.setFont(combo.font())
        probe.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        probe.setMinimumContentsLength(FLOW_COMBO_CHARS)
        combo.setMaximumWidth(probe.sizeHint().width())
        combo.setMinimumWidth(0)
        probe.deleteLater()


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
    """Whether *widget* is offered on the page now: on screen, on the Data or Display page with its group shown, or
    on the band while the band is laid out as a form (the inspector's Data tab at the desk, the Controls sheet on a
    phone) with its row shown.

    A control on either page, or on the band as a form, is not on screen until the inspector shows it, so "is it
    shown" means "does its view show its group": what a test of which controls a view offers has to ask."""
    for key in ("_nw_data_panel", "_nw_display_panel"):
        panel = ctx.widgets.get_or_none(key)
        if panel is not None and panel.isAncestorOf(widget):
            return widget.isVisibleTo(panel)
    form = widget.parentWidget()
    while form is not None and form.objectName() != "ControlBandForm":
        form = form.parentWidget()
    if form is not None:
        return widget.isVisibleTo(form)
    return widget.isVisibleTo(ctx.window)
