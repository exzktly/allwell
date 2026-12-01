"""The Distribution view's **Details**: its footer, out of the figure and out of the space under it.

Written in the figure, the footer — the counts, what the figure leaves out or marks, how to read it — had grown to
eight lines and left the panels a sliver. ``renderer.render_distribution(footer_out=True)`` returns it as a
``renderer.Footer`` on the hit map instead. Shown as a field under the figure, the counts line and the opened list then
took the same room from below, most of a phone's screen once the status chips stacked above it; so it is a page of the
inspector, beside the figure at the desk and a sheet on a phone.

**Details** is the last item of the status line under the figure (``status_view``), on its one line with the chips. It
reads ``Details`` and, when the footer carries alerts, how many (``Details · ⚠ 2``), so what the figure leaves out is
never out of sight altogether; its tool tip is the counts line. Pressed, it opens the page: the counts line with how
many alerts and notes it holds — in the theme's warning ink when there is an alert — and then the alerts and the
notes, one each; pressed again, it closes. It is offered on the Distribution view, and on the Statistics view while
it draws the Rare responders test, whose full report it holds (``_rare_controller.footer_of``), so the figure keeps its
room for the panels; the page closes when the view stops offering it.
"""

from __future__ import annotations
from ui import text_roles

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QToolButton, QVBoxLayout, QWidget

from review.core import inspector_service as svc
from ui import buttons
from ui import theme

#: The inspector page's registry key and title.
DETAILS_PAGE = "nanowell/details"
DETAILS_TITLE = "Details"

_TIP = "The figure's footer: its counts, what it leaves out or marks, and how to read it."


def button_text(footer) -> str:
    """What the Details button reads: ``Details``, and how many alerts the footer carries when it carries any."""
    alerts = len(footer.alerts) + len(footer.warnings)
    return f"Details · ⚠ {alerts}" if alerts else "Details"


def summary(footer) -> str:
    """The header of a collapsed field: the counts, and how many alerts and notes are inside."""
    parts = [footer.counts]
    alerts = len(footer.alerts) + len(footer.warnings)
    if alerts:
        parts.append(f"⚠ {alerts} alert{'s' if alerts != 1 else ''}")
    if footer.notes:
        parts.append(f"{len(footer.notes)} note{'s' if len(footer.notes) != 1 else ''}")
    return " · ".join(p for p in parts if p)


def body(footer) -> str:
    """The open field: what the drawing left out, the alerts, then the notes, a line each."""
    return "\n".join([f"⚠ {a}" for a in [*footer.warnings, *footer.alerts]] + [f"• {n}" for n in footer.notes])


def _footer(st) -> object | None:
    """The footer the field shows: the Distribution view's, or the Statistics view's Rare responders report
    (``_rare_controller.footer_of``); ``None`` on any other view."""
    if st is None:
        return None
    if st.view == "distribution":
        return getattr(getattr(st, "hits", None), "footer", None)
    if st.view == "statistics":
        return getattr(st, "rare_footer", None)
    return None


@dataclass
class Details:
    """The button the status line ends with, the inspector page it opens, and whether the view offers it now."""

    ctx: object
    button: QToolButton
    page: QWidget
    offered: bool = False

    def toggle(self) -> None:
        """Open the page, or close it when it is on show."""
        if svc.is_showing(self.ctx, self.page):
            svc.pop(self.ctx)
            return
        self.page.setVisible(True)
        svc.push(self.ctx, DETAILS_PAGE, DETAILS_TITLE, self.page, tab="data", anchor=self.button)


def build_details(ctx, parent: QWidget, pages_holder: QWidget) -> Details:
    """The button (a child of *parent*, for the status line to take) and the page (built hidden in *pages_holder*,
    in no layout, for the inspector). Registers ``_nw_details_btn``, ``_nw_details_page``, ``_nw_details_summary``,
    ``_nw_details_body`` and ``_nw_details_refresh``."""
    button = buttons.tool_button(parent)
    button.setToolButtonStyle(Qt.ToolButtonTextOnly)
    button.setProperty("statusChip", True)
    button.setText("Details")
    button.hide()
    page = QWidget(pages_holder)
    lay = QVBoxLayout(page)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(theme.Spacing.sm)
    head = QLabel("", page)
    head.setWordWrap(True)
    head.setTextInteractionFlags(Qt.TextSelectableByMouse)
    text = QLabel("", page)
    text.setProperty("textRole", "help")
    text.setWordWrap(True)
    text.setTextInteractionFlags(Qt.TextSelectableByMouse)
    lay.addWidget(head)
    lay.addWidget(text)
    lay.addStretch(1)
    page.hide()
    details = Details(ctx, button, page)

    def offer(on: bool) -> None:
        row = button.parentWidget()
        if hasattr(row, "set_offered"):
            row.set_offered(button, on)
        else:
            button.setVisible(on)

    def refresh() -> None:
        st = ctx.state.feature_slice("nanowell")
        footer = _footer(st)
        details.offered = footer is not None
        offer(details.offered)
        if footer is None:
            if svc.is_showing(ctx, page):
                svc.pop(ctx)
        else:
            button.setText(button_text(footer))
            button.setToolTip(f"{summary(footer)}\n{_TIP}")
            head.setText(summary(footer))
            # The attention ink when the footer carries an alert or a warning (``ui/text_roles.py``).
            text_roles.set_role(head, text_roles.BODY,
                                tone=text_roles.ATTENTION if footer.alerts or footer.warnings else None)
            text.setText(body(footer))
            text.setVisible(bool(footer.alerts or footer.notes or footer.warnings))
        status = ctx.widgets.get_or_none("_nw_status_refresh")
        if callable(status):
            status()                                   # the line is shown while it has a chip or this button

    button.clicked.connect(lambda _=False: details.toggle())
    reg = ctx.widgets
    reg.register("_nw_details_btn", button)
    reg.register("_nw_details_page", page)
    reg.register("_nw_details_summary", head)
    reg.register("_nw_details_body", text)
    reg.register("_nw_details_refresh", refresh)
    return details
