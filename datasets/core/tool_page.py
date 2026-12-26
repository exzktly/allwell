"""The skeleton every Datasets tool page shares (ARCHITECTURE.md §8, *The pages*).

A tool page is a column no wider than ``theme.Metrics.tool_page_w`` (about 720 px in the mock-up), left on the
canvas: the tool's title, a line or two of help, its cards (``widgets.card.Card`` — *Folders*, *What to copy*, …), then a
foot row — the reason the primary action cannot run yet, "Add to queue", and the primary action last
(``ui.page_chrome.ActionRow``). Nine pages built their own heading, rule and blurb by hand, each slightly
differently; :func:`tool_page` is that opening, once.

What a page needs to say beyond that — the edge cases, the alternatives, what Pause and Stop do — goes in *more*,
a disclosure under the help line, closed until pressed (UX review U24): on a phone a paragraph of nine lines pushed the
page's first card below the fold, and a tooltip, which a phone never shows, would hide the detail for good.

The page scrolls, so a tall dashboard or log under the foot row never crushes what is above it (each tool's plate
map sizes its cells from the room it is given).
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from ui import buttons, text_roles, theme
from ui.page_chrome import ActionRow
from widgets.card import Card


#: The disclosure's text, closed and open. A button with no menu, so the caret in its text is its only arrow
#: (CLAUDE.md §7.12).
MORE_SHUT = "More about this page ▸"
MORE_OPEN = "More about this page ▾"


def _more(column: QWidget, text: str, rich: bool) -> tuple[QPushButton, QLabel]:
    """A toggle under the help line and the help it opens, hidden until the toggle is pressed."""
    toggle = buttons.quiet(MORE_SHUT, column)
    toggle.setObjectName("ToolPageMore")
    body = text_roles.help_text(text, column)
    if rich:
        body.setTextFormat(Qt.RichText)
    body.setVisible(False)

    def _flip() -> None:
        # A disclosure, not a setting: a press shows or hides the text, and the caret says which (no checkable push
        # button, ``tests/test_no_state_in_a_button_label.py``).
        on = body.isHidden()
        body.setVisible(on)
        toggle.setText(MORE_OPEN if on else MORE_SHUT)

    toggle.clicked.connect(_flip)
    return toggle, body


def tool_page(page: QWidget, title: str, help_line: str, *, rich: bool = False,
              help_tip: str = "", more: str = "") -> tuple[QScrollArea, QVBoxLayout]:
    """Lay *page* out as a tool page titled *title* with *help_line* under it; return its scroll area and the
    column's layout, for the caller to add its cards, foot row and status below the help. *rich* reads the help
    line as rich text (a page that names a file in ``<code>``); *help_tip* is the help line's tooltip. *more* is the
    rest of what the page has to say, behind a "More about this page" toggle (read as rich text when *rich* is)."""
    page_layout = QVBoxLayout(page)
    page_layout.setContentsMargins(0, 0, 0, 0)
    scroll = QScrollArea(page)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    page_layout.addWidget(scroll)

    content = QWidget(scroll)
    scroll.setWidget(content)
    row = QHBoxLayout(content)
    row.setContentsMargins(theme.Spacing.lg, theme.Spacing.lg, theme.Spacing.lg, theme.Spacing.lg)
    row.setSpacing(0)
    column = QWidget(content)
    column.setObjectName("ToolPageColumn")
    column.setMaximumWidth(theme.Metrics.tool_page_w)
    row.addWidget(column, 1)
    row.addStretch(0)
    outer = QVBoxLayout(column)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(theme.Spacing.md)

    head = QVBoxLayout()
    head.setSpacing(theme.Spacing.xs)
    head.addWidget(text_roles.page_title(title, column))
    help_label = text_roles.help_text(help_line, column)
    if rich:
        help_label.setTextFormat(Qt.RichText)
    if help_tip:
        help_label.setToolTip(help_tip)
    head.addWidget(help_label)
    if more:
        toggle, body = _more(column, more, rich)
        head.addWidget(toggle, 0, Qt.AlignLeft)
        head.addWidget(body)
    outer.addLayout(head)
    return scroll, outer


def foot_row(page: QWidget, primary_text: str, *, on_run, on_queue=None,
             queue_tip: str = "Add this run to the Job Queue instead of running it now.",
             before: tuple[QWidget, ...] = (), after: tuple[QWidget, ...] = ()) -> ActionRow:
    """The page's foot: the reason the primary action cannot run, "Add to queue" when *on_queue* is given, and the
    primary action last. Sets ``page._run_btn`` and ``page._queue_btn`` (``None`` without a queue), the names the
    tools' controllers and tests reach for; both start disabled, as the tools' readiness checks expect. *before* sit
    left of "Add to queue" (a setting of how the run goes, such as OME-TIFF's Workers); *after* sit between it and
    the primary (a tool's second action, such as Validate's Apply repairs)."""
    page._run_btn = buttons.primary(primary_text, page)
    page._run_btn.setEnabled(False)
    page._run_btn.clicked.connect(on_run)
    others = tuple(before)
    page._queue_btn = None
    if on_queue is not None:
        page._queue_btn = buttons.default("Add to queue", page)
        page._queue_btn.setToolTip(queue_tip)
        page._queue_btn.setEnabled(False)
        page._queue_btn.clicked.connect(on_queue)
        others += (page._queue_btn,)
    others += tuple(after)
    row = ActionRow(page._run_btn, page, others=others)
    page._run_btn.installEventFilter(_ReasonFromFields(page, row))
    return row


def _area_of(widget: QWidget) -> QScrollArea | None:
    area = widget.parentWidget()
    while area is not None and not isinstance(area, QScrollArea):
        area = area.parentWidget()
    return area


def scroll_to(widget: QWidget) -> None:
    """Scroll the area holding *widget* so that the widget's top is at the top of the view."""
    area = _area_of(widget)
    if area is not None:
        area.verticalScrollBar().setValue(widget.mapTo(area.widget(), QPoint(0, 0)).y())


def reveal(widget: QWidget, panel: QWidget | None = None) -> None:
    """Scroll *widget* into view, unless all of its height already is: a page the user can read does not move.

    *panel*, when given, is what *widget* sits in (a run dashboard around its plate): the view then starts at the
    panel's top, its headline and bar included, wherever *widget* still fits below them.
    """
    area = _area_of(widget)
    if area is None or not widget.isVisible():
        return
    room = area.viewport().height()
    top = widget.mapTo(area.viewport(), QPoint(0, 0)).y()
    if top >= 0 and top + widget.height() <= room:
        return
    fits = panel is not None and widget.mapTo(panel, QPoint(0, 0)).y() + widget.height() <= room
    scroll_to(panel if fits else widget)


class RevealOnRun(QObject):
    """:func:`reveal`, once the page has laid out and again each time its height changes in the next moment.

    A launch shows the dashboard and phone layout then restacks it over several turns of the event loop, each moving
    the plate; revealed on the first turn alone, a phone held upright ended with 36 px of Concatenate's plate in view.
    """

    #: How long the page is followed. After it a page that changes height stays where the user has it.
    SETTLE_MS = 1000

    def __init__(self, widget: QWidget, panel: QWidget | None = None) -> None:
        super().__init__(widget)
        self._widget, self._panel = widget, panel
        self._turn = QTimer(self)
        self._turn.setSingleShot(True)
        self._turn.timeout.connect(self._reveal)
        area = _area_of(widget)
        if area is not None:
            area.verticalScrollBar().rangeChanged.connect(self._on_range)
        self._turn.start(0)
        QTimer.singleShot(self.SETTLE_MS, self, self.deleteLater)

    def _on_range(self, _low: int, _high: int) -> None:
        self._turn.start(0)

    def _reveal(self) -> None:
        reveal(self._widget, self._panel)


def fields_reason(page: QWidget) -> str:
    """Why *page*'s primary action cannot run, read off its folder fields: the first shown field with no path
    ("Choose a folder for “Source dataset”."), else the first one whose path is refused, in its own words. Empty when every
    field is filled and valid — the tool's other conditions say their own reasons in place (a plate verdict, a
    well count)."""
    from widgets.path_field import PathField
    fields = [f for f in page.findChildren(PathField) if f.isVisibleTo(page) and f.isEnabled()]
    for f in fields:
        if not f.path() and not f.is_pending():
            return f"Choose a folder for “{f.title()}”."
    for f in fields:
        if not f.is_pending() and not f.is_valid() and f.message():
            return f.message()
    return ""


class _ReasonFromFields(QObject):
    """Re-reads :func:`fields_reason` whenever the primary action is enabled or disabled, so the foot row's reason
    follows the tool's own readiness check without each tool computing a second answer."""

    def __init__(self, page: QWidget, row: ActionRow) -> None:
        super().__init__(row)
        self._page, self._row = page, row
        from widgets.path_field import PathField
        # A field can change without the action's state changing (the source filled, the destination still
        # empty), so each field's own change re-reads the reason too — a Browse or a path set from code (a swap,
        # a restored job, a queued job's pending output), which ``stateChanged`` carries and ``changed`` does not.
        for field in page.findChildren(PathField):
            field.stateChanged.connect(self._refresh)
        self._refresh()

    def _refresh(self) -> None:
        self._row.setDisabledReason(fields_reason(self._page))

    def eventFilter(self, obj, ev) -> bool:  # noqa: N802 — Qt naming
        if ev.type() == QEvent.EnabledChange:
            self._refresh()
        return False


def into_card(outer: QVBoxLayout, title: str, items) -> Card:
    """Move *items* — widgets, or layouts, laid out in *outer* — into a ``widgets.card.Card`` titled *title*, put
    where the first of them was. Each widget keeps whether it was hidden: reparenting a widget hides it, and a
    page decides elsewhere which of its rows show (a hint shown only once a source is chosen)."""
    items = list(items)
    first = items[0]
    at = outer.indexOf(first)
    if at < 0:
        raise ValueError(f"{first!r} is not laid out in this column")
    card = Card(title, outer.parentWidget())
    for item in items:
        # Each keeps its stretch and alignment (a plate map laid out centred stays centred) and whether it was
        # hidden.
        index = outer.indexOf(item)
        stretch = outer.stretch(index)
        align = outer.itemAt(index).alignment()
        if isinstance(item, QWidget):
            hidden = item.isHidden()
            outer.removeWidget(item)
            card.body().addWidget(item, stretch, align)
            item.setHidden(hidden)
        else:
            outer.removeItem(item)
            card.body().addLayout(item, stretch)
    outer.insertWidget(at, card)
    watcher = _ShownWhileAnyIs(card, [w for w in items if isinstance(w, QWidget)])
    watcher.sync()
    return card


class _ShownWhileAnyIs(QObject):
    """Shows a card while any of its rows is shown, and hides it while none is: a card of rows the page reveals
    only later (OME-TIFF's channel roles, once a file is read) is otherwise an empty titled box."""

    def __init__(self, card: Card, rows: list[QWidget]) -> None:
        super().__init__(card)
        self._card, self._rows = card, rows
        for row in rows:
            row.installEventFilter(self)

    def sync(self) -> None:
        self._card.setHidden(bool(self._rows) and all(row.isHidden() for row in self._rows))

    def eventFilter(self, obj, ev) -> bool:  # noqa: N802 — Qt naming
        if ev.type() in (QEvent.ShowToParent, QEvent.HideToParent):
            self.sync()
        return False


def cards(outer: QVBoxLayout, *groups: tuple[str, object, object]) -> list[Card]:
    """Group runs of *outer*'s items into cards: each group is ``(title, first, last)``, *first* and *last* a widget
    in the column or an index into it, and everything from one to the other inclusive goes into a card titled
    *title*. The runs are read before anything moves, so indexes count the column as the page built it."""
    def at(x) -> int:
        return x if isinstance(x, int) else outer.indexOf(x)

    spans = [(title, at(first), at(last)) for title, first, last in groups]
    made = []
    for title, a, b in sorted(spans, key=lambda g: g[1], reverse=True):     # bottom first: earlier indexes hold
        if a < 0 or b < a:
            raise ValueError(f"{title!r}: no run of the column from {a} to {b}")
        items = []
        for i in range(a, b + 1):
            item = outer.itemAt(i)
            items.append(item.widget() if item.widget() is not None else item.layout())
        made.append(into_card(outer, title, [x for x in items if x is not None]))
    return made[::-1]
