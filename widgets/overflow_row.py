"""A row of action buttons that stays on one line: what does not fit goes into a ⋯ menu at its end.

A row of commands that wraps onto a second or third line on a narrow window (a phone) no longer reads as one row of
choices, and buttons stacked one under another take the screen. This keeps the row to one line at whatever width it is
given: its items are shown in order while they fit, and the rest are entries of a ⋯ menu that opens from the row's end.
An item marked ``overflow_first`` (a destructive command such as Delete) is the first to leave the row; the others
leave from the end. An item added ``with_item=`` another leaves the row with it and comes back with it — a readout that
modifies a tool (Segmentation's *Crop scope* beside *Crop cells*) is never on the row without its tool, nor its tool
without it. An item added ``hold=True`` is the last to leave, after the kept ones of a row that may empty: a status that
changes what the whole page shows outranks a button that only annotates it. Given ``short_text`` it first reads that
shorter text (the row sets it, and gives the item its own text back when there is room), so it stays on a row too
narrow for its whole sentence. At a width with room for all of them, every item is shown and the ⋯ is not.

Each menu entry presses its item when chosen, so the command is the one the button always ran, and the entries are
rebuilt as the menu opens, each carrying its item's enabled state and tooltip (the reason it is greyed), and a
checkable item's check (an armed mode tool reads as ticked). A button's own menu is told it is about to show
(``aboutToShow``) before its actions are copied, so an entry whose text it sets then reads as it would on the button. An item that
is not a single button — *Expire in [14] days*, a button with its number — names its entry with ``menu_text`` and
runs ``on_menu``.

An item the row moved to the ⋯ is hidden by the row without Qt's explicit-hide mark, so a page that then hides it
itself (``setVisible(False)``, a spec's ``visible`` rule) still reaches it: the row reads that as withdrawn, takes it out
of the ⋯, and leaves it hidden when the row widens.

The decision is made from widths on the next turn of the event loop after a resize, never inside it: showing and
hiding children inside a resize lays the row out again, and the row reports a size of its own that does not change with
what it shows, so its host does not resize it again in answer.

No All-Well coupling — a plain reusable widget.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractButton, QHBoxLayout, QLabel, QLayout, QMenu, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from ui import theme
from widgets.owned_action import owned_action
from widgets import touch_glyph

#: The ⋯ button's icon (``widgets/icons.py``): the sign of a menu, with no caret beside it.
MORE_ICON = "more-horizontal"

#: Set on the row so phone layout's fitting (``ui/phone_fit``) never stacks it: before it has fitted, every item is
#: shown and its layout's minimum is their whole width, which read as a row too wide for the phone. Any widget whose
#: row is one control (``widgets.stepper.Stepper``) sets it too.
ONE_LINE = "_awOneLine"


@dataclass
class _Item:
    widget: QWidget
    overflow_first: bool
    keep: bool
    menu_text: Callable[[], str] | None
    on_menu: Callable[[], None] | None
    #: Whether its page wants it on the row: a page hides an item it does not offer (a spec's ``visible`` rule, a
    #: mode's own controls), and the row neither shows that item nor lists it in the ⋯ menu.
    wanted: bool = True
    #: The items that leave the row together share one unit (``with_item``); an item alone is a unit of its own.
    unit: int = 0
    #: The last to leave the row (``hold``), and the shorter text it reads before it does (``short_text``).
    hold: bool = False
    short: Callable[[], str] | None = None
    #: The short text this row put on the item and the item's own text it replaced, while it reads short.
    shown_short: str | None = None
    own_text: str = ""


def _capped_height(w: QWidget) -> int:
    """*w*'s preferred height, no more than the height it may take."""
    return min(w.sizeHint().height(), w.maximumHeight())


class OverflowRow(QWidget):
    """One line of action items, the ones that do not fit in a ⋯ menu at its end."""

    def __init__(self, parent: QWidget | None = None, spacing: int | None = None, *, right: bool = False,
                 may_empty: bool = False) -> None:
        """*right*: the items sit at the row's right end, as a page's foot does (the ⋯ after them either way).
        *may_empty*: when even the kept items do not fit, they go into the ⋯ too, last, and the row can be its ⋯ alone
        — a status line lent to a phone's bottom strip beside the strip's own slots, which must not give way to it."""
        super().__init__(parent)
        self._items: list[_Item] = []
        self._may_empty = may_empty
        self._right = right
        self._gap = theme.Spacing.sm if spacing is None else spacing
        # The line of items, inside a column whose first slot holds a leading widget when it does not fit beside them.
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._column.setSpacing(theme.Spacing.xs)
        self._column.setSizeConstraint(QLayout.SetNoConstraint)
        self._layout = QHBoxLayout()
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(self._gap)
        self._column.addLayout(self._layout)
        self._lead_above = False
        # The row's own minimum is :meth:`minimumSizeHint` (its first item and the ⋯), never the sum of its items the
        # layout would otherwise impose: that sum is the width the row exists to do without.
        self._layout.setSizeConstraint(QLayout.SetNoConstraint)
        self._layout.addStretch(1)
        from widgets.icons import make_icon

        self.setProperty(ONE_LINE, True)
        self.more = touch_glyph.mark(QToolButton(self))
        self.more.setIcon(make_icon(MORE_ICON))
        self.more.setToolTip("More commands")
        self.more.setAccessibleName("More commands")
        self.more.setPopupMode(QToolButton.InstantPopup)
        self.more.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.more.setProperty("variant", "default")
        self.more.setProperty("menuIndicator", "none")       # the dots are the menu's sign (one arrow, never two)
        self.menu = QMenu(self.more)
        self.more.setMenu(self.menu)
        self.menu.aboutToShow.connect(self._fill_menu)
        self._layout.addWidget(self.more)
        self.more.hide()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._queued = False
        self._toggling = False
        self._leading: QWidget | None = None
        #: The kept item that may take a line of its own under the row (``own_line``), whether it has, and where it
        #: sat in the row's layout.
        self._below: QWidget | None = None
        self._below_now = False
        #: ``id`` of each item this row hid (the ones in the ⋯ menu now).
        self._hid: set[int] = set()

    def add(self, widget: QWidget, *, overflow_first: bool = False, keep: bool = False,
            menu_text: Callable[[], str] | None = None, on_menu: Callable[[], None] | None = None,
            with_item: QWidget | None = None, own_line: bool = False, hold: bool = False,
            short_text: Callable[[], str] | None = None) -> QWidget:
        """Add *widget* at the row's end (before the ⋯). *keep*: it never leaves the row (a primary action, or a
        group such as a zoom control that means nothing as a menu entry). A widget that is neither kept nor a button
        names its menu entry with *menu_text* and runs *on_menu*; a button with a menu of its own (*Edit ▾*) is a
        submenu of the ⋯. *with_item*: an item already on the row that *widget* belongs to — the two leave the row
        together and come back together (a tool and the scope readout that modifies it). *own_line* (a kept item, one
        per row): when the kept items do not fit on one line, this one takes a line of its own under the row rather
        than squeezing the others — the Image Table's zoom group, which beside Generate and the ⋯ was wider than a
        phone's sheet at touch size. *hold*: the last item to leave (above); *short_text*, for a held button: the shorter
        text it reads before it leaves."""
        if (hold and keep) or (short_text is not None and not (hold and isinstance(widget, QAbstractButton))):
            raise ValueError("hold is for an item that may leave, and short_text for a held button")
        if own_line and (not keep or self._below is not None):
            raise ValueError("own_line is for one kept item of the row")
        if not keep and not isinstance(widget, QAbstractButton) and (menu_text is None or on_menu is None):
            raise ValueError("an item that is not a button needs menu_text and on_menu, or keep=True")
        unit = id(widget)
        if with_item is not None:
            anchor = next((it for it in self._items if it.widget is with_item), None)
            if anchor is None or anchor.keep or keep:
                raise ValueError("with_item names an item of this row that may leave it, and the item may leave too")
            unit = anchor.unit
        widget.setParent(self)
        self._items.append(_Item(widget, overflow_first, keep, menu_text, on_menu, unit=unit, hold=hold,
                                 short=short_text))
        widget.installEventFilter(self)
        # [leading?, items, stretch, ⋯] — or, at the right, [leading?, stretch, items, ⋯]: placed by the ⋯'s index, so a
        # leading widget added first or after does not shift it.
        more_at = self._layout.indexOf(self.more)
        self._layout.insertWidget(more_at if self._right else more_at - 1, widget)
        if own_line:
            self._below = widget
        self._queue_fit()
        return widget

    def insert_before(self, anchor: QWidget, widget: QWidget, **options) -> QWidget:
        """Add *widget* just before the item *anchor*, with :meth:`add`'s *options*."""
        self.add(widget, **options)
        item = self._items.pop()
        at = next(i for i, it in enumerate(self._items) if it.widget is anchor)
        self._items.insert(at, item)
        self._layout.removeWidget(widget)
        self._layout.insertWidget(self._layout.indexOf(anchor), widget)
        return widget

    def set_leading(self, widget: QWidget, stretch: int = 1) -> None:
        """*widget* at the row's start, not an item: never in the ⋯ menu (a page foot's reason for a greyed primary
        action). Beside the items while it fits there whole; on a line of its own above them when it does not, rather
        than squeezed beside them (a foot's reason drawn 64 px wide on a phone, a word to a line)."""
        widget.setParent(self)
        self._leading = widget
        self._lead_stretch = stretch
        self._lead_min_height = widget.minimumHeight()
        self._layout.insertWidget(0, widget, stretch)
        widget.installEventFilter(self)

    def set_offered(self, widget: QWidget, offered: bool) -> None:
        """Whether the page offers the item *widget* now — the way to show or withdraw one without undoing this row's
        own choice: an item offered while it sits in the ⋯ menu stays there, rather than being shown on a line with
        no room for it (a status chip refreshed on every redraw)."""
        if not offered:
            self._hid.discard(id(widget))     # hidden by the page now, not by the row
            widget.hide()
            self._queue_fit()
            return
        if widget.isHidden() and id(widget) not in self._hid:
            widget.show()                     # withdrawn by the page: offered again, and the row decides again

    def items(self) -> list[QWidget]:
        """The row's items in order — not its ⋯ button, nor a leading widget — whether shown or in the menu."""
        return [it.widget for it in self._items]

    def own_text(self, widget: QAbstractButton) -> str:
        """The text *widget*'s page gave it, whether it reads that now or the short text this row put on it."""
        it = next((it for it in self._items if it.widget is widget), None)
        if it is not None and it.shown_short is not None and widget.text() == it.shown_short:
            return it.own_text
        return widget.text()

    def hidden_items(self) -> list[QWidget]:
        """The items in the ⋯ menu now (an item its page does not offer is in neither)."""
        return [it.widget for it in self._wanted() if it.widget.isHidden()]      # read now, not at the last fit

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 — Qt naming
        """An item shown or hidden by its page, not by this row: what the page wants, and fit again."""
        from PySide6.QtCore import QEvent

        if not self._toggling and event.type() in (QEvent.ShowToParent, QEvent.HideToParent):
            if event.type() == QEvent.HideToParent:
                # Hidden by the page, not by the row — including an item the row had already moved to the ⋯, which the
                # row hid without Qt's explicit mark so that the page's own hide still arrives here.
                self._hid.discard(id(obj))
            self._queue_fit()                 # the page showed or hid something: decide again
        return super().eventFilter(obj, event)

    def _wanted(self) -> list:
        """The items the page offers: all but one the page itself hid. Read from the widgets each time, never from
        events — Qt hides and re-shows a widget whose window is rebuilt (a dialog taking its phone form), and an item
        read as withdrawn then never came back. An item counts as hidden by the page when it is hidden on purpose
        (``WA_WState_ExplicitShowHide``) and this row did not hide it."""
        for it in self._items:
            w = it.widget
            it.wanted = not (w.isHidden() and w.testAttribute(Qt.WA_WState_ExplicitShowHide)
                             and id(w) not in self._hid)
        return [it for it in self._items if it.wanted]

    # ── sizes: what the row asks for does not change with what it shows ──
    @staticmethod
    def _span(widget: QWidget) -> int:
        """The width the layout gives *widget* at its natural size: its size hint held between its minimum and
        maximum widths, as a box layout does. A fixed width is what it takes, whatever its text would ask for."""
        return max(widget.minimumWidth(), min(widget.sizeHint().width(), widget.maximumWidth()))

    def _natural(self, items, short_now: set[int] = frozenset()) -> int:
        widths = [self._item_span(it, id(it) in short_now) for it in items]
        return sum(widths) + self._gap * max(0, len(widths) - 1)

    def _item_span(self, it: _Item, short: bool) -> int:
        """*it*'s width reading its own text, or its short text when *short*: measured from the text it reads now, so
        the row never sets a text only to learn its width (each set would lay it out, and fit it, again)."""
        span = self._span(it.widget)
        if it.short is None:
            return span
        now = it.widget.text()
        want = it.short() if short else (it.own_text if it.shown_short is not None else now)
        fm = it.widget.fontMetrics()
        return span + fm.horizontalAdvance(want) - fm.horizontalAdvance(now)

    @staticmethod
    def _own_texts(items) -> None:
        """Forget a short text its page has since replaced: the page's new text is the item's own."""
        for it in items:
            if it.shown_short is not None and it.widget.text() != it.shown_short:
                it.shown_short = None

    @staticmethod
    def _set_short(it: _Item, short: bool) -> None:
        if it.short is None:
            return
        if short:
            text = it.short()
            if it.shown_short is None:
                it.own_text = it.widget.text()
            if it.widget.text() != text:
                it.widget.setText(text)
            it.shown_short = text
        elif it.shown_short is not None:
            it.widget.setText(it.own_text)
            it.shown_short = None

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        # Each at the height it may take: a host that pins the row's buttons (phone layout's bottom strip pins them to
        # its slots' touch height) caps them below their hint, and the hint alone held the strip's row at 59 px in
        # 44.
        # The ⋯ only while it shows: hidden, its 64 px hint held a phone's 61 px row of buttons 3 px taller than it is.
        more = [] if self.more.isHidden() else [_capped_height(self.more)]
        height = max([_capped_height(it.widget) for it in self._items] + more or [0])
        lead = self._leading
        if lead is not None and not lead.isHidden() and self._lead_above:
            # Its own line above the items: as tall as its text needs at the row's width.
            height += max(lead.minimumHeight(), self._lead_height(lead)) + self._column.spacing()
        if self._below_now:
            height += self._below.sizeHint().height() + self._column.spacing()
        # The row's own contents margins come on top: a caller that pads the row (as a page's box row was padded) would
        # otherwise have them taken out of its items' height, every button squeezed by the padding.
        m = self.contentsMargins()
        return QSize(self._natural(self._wanted()) + m.left() + m.right(), height + m.top() + m.bottom())

    def _lead_height(self, lead: QWidget) -> int:
        """The leading widget's height on its own line: at the row's width once the row has one, since a wrapping
        label's size hint is its height at a width of its own choosing. A one-line reason under a 382 px phone row read
        as two lines there, and the row claimed 106 px while it needed 84."""
        m = self.contentsMargins()
        width = self.width() - m.left() - m.right()
        if width > 0 and lead.hasHeightForWidth():
            return lead.heightForWidth(width)
        return lead.sizeHint().height()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        # What the row can never do without: the items kept on it (or its first item) and the ⋯.
        # Each at its own least width (a field gives way), not the width it would like.
        kept = [] if self._may_empty else [it for it in self._wanted() if it.keep] or self._wanted()[:1]
        # The item that may take a line of its own adds nothing to the line's least width, only its own.
        own = [it for it in kept if it.widget is self._below]
        kept = [it for it in kept if it.widget is not self._below]
        least = sum(it.widget.minimumSizeHint().width() for it in kept) + self._gap * max(0, len(kept) - 1)

        # The leading widget can go above the items, so it adds nothing to the least width.
        m = self.contentsMargins()
        # A gap only between a kept item and the ⋯: a row that may empty keeps none, and with the gap its ⋯ took 16 px
        # more of the phone's bottom strip than it draws, squeezing the slots beside it.
        gap = self._gap if kept else 0
        line = least + gap + self._span(self.more)
        if own:
            line = max(line, own[0].widget.minimumSizeHint().width())
        return QSize(line + m.left() + m.right(), self.sizeHint().height())

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        self._queue_fit()

    def event(self, event) -> bool:  # noqa: D102 — a child asked for a new size: its text changed (a reason
        from PySide6.QtCore import QEvent  # rewritten), so whether it fits beside the items is to decide again

        # A held item with a short text is decided from its own text too: a new one may now fit, or no longer.
        if event.type() == QEvent.LayoutRequest and not self._toggling and (
                self._leading is not None or any(it.short is not None for it in self._items)):
            self._queue_fit()
        return super().event(event)

    def showEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().showEvent(event)
        self._queue_fit()

    def _queue_fit(self) -> None:
        if not self._queued:
            self._queued = True
            QTimer.singleShot(0, self, self._fit)

    def fit(self) -> None:
        """Decide now which items are shown (a test, or a caller that has just set the width)."""
        self._fit()

    def _lay_out_if_hidden(self) -> None:
        """Lay the items out after a fit that changed what the row shows while the row is hidden. Qt lays nothing out for
        a hidden row, so an item that fit showed would keep the place and width it had when the row last hid it.

        Only after such a change: laying out here posts the row a ``LayoutRequest``, which :meth:`event` answers with
        another fit for a row with a leading widget or a short text. That fit finds nothing to change and ends there;
        laying out after every fit, the row would fit itself without end until it was shown."""
        if not self.isVisible():
            self._column.invalidate()
            self._column.activate()

    def _fit(self) -> None:
        self._queued = False
        width = self.contentsRect().width()
        lead = self._leading
        wanted = self._wanted()
        if lead is not None and not lead.isHidden():
            kept = [it for it in wanted if it.keep] or wanted[:1]
            above = self.isVisible() and self._lead_width() + self._gap + self._natural(kept) \
                + self._gap + self._span(self.more) > width
            self._place_leading(above)
            self._hold_leading_height(width if above else None)
            if not above:
                width -= self._lead_width() + self._gap
        below = next((it for it in wanted if it.widget is self._below), None)
        if below is not None:
            kept = [it for it in wanted if it.keep]
            self._place_below(self.isVisible() and self._natural(kept) + self._gap + self._span(self.more)
                              > width)
            if self._below_now:
                wanted = [it for it in wanted if it is not below]
        elif self._below_now:
            self._place_below(False)
        self._own_texts(wanted)
        short_now: set[int] = set()
        shown = list(wanted)
        # Not on screen yet, a row has no width of its own to decide by (a widget never laid out reads ~100 px): it
        # shows every item until it is, and decides then.
        if self.isVisible() and self._natural(shown, short_now) > width:
            more = self._span(self.more) + self._gap
            free = [it for it in wanted if not it.keep and not it.hold]
            order = [it for it in free if it.overflow_first] + [it for it in reversed(free) if not it.overflow_first]
            held = [it for it in reversed(wanted) if it.hold]
            order += [("short", it) for it in held if it.short is not None]   # a held item reads short before
            if self._may_empty:
                order += [it for it in reversed(wanted) if it.keep]       # the kept ones last, and only when they must
            order += held
            least = 0 if self._may_empty else 1
            for it in order:
                # The ⋯ is on the row once something has left it; a held item reading short may make room without it.
                if len(shown) <= least or \
                        self._natural(shown, short_now) + (more if len(shown) < len(wanted) else 0) <= width:
                    break
                if isinstance(it, tuple):
                    if it[1] in shown:
                        short_now.add(id(it[1]))
                    continue
                if it not in shown:
                    continue                  # left already, with the rest of its unit
                unit = [other for other in shown if other.unit == it.unit]
                if len(shown) - len(unit) < least:
                    break
                for other in unit:
                    shown.remove(other)
        self._show_only(wanted, shown, short_now)

    def _show_only(self, wanted: list, shown: list, short_now: set[int]) -> None:
        """Put a fit's decision on the row: the items *shown*, those in *short_now* reading short, the rest in the ⋯."""
        before = [(it.widget.isHidden(), it.shown_short) for it in wanted]
        self._toggling = True
        try:
            for it in wanted:
                self._set_short(it, id(it) in short_now and it in shown)
                want = it in shown
                if it.widget.isHidden() == want:
                    it.widget.setVisible(want)
                if want:
                    self._hid.discard(id(it.widget))
                else:
                    self._hid.add(id(it.widget))
                    # Hidden by the row, not on purpose: without the explicit mark a page's own ``setVisible(False)``
                    # is not a no-op on an already-hidden widget, and reaches :meth:`eventFilter` as a withdrawal.
                    it.widget.setAttribute(Qt.WA_WState_ExplicitShowHide, False)
        finally:
            self._toggling = False
        self.more.setVisible(len(shown) < len(wanted))
        if before != [(it.widget.isHidden(), it.shown_short) for it in wanted]:
            self._lay_out_if_hidden()

    def _lead_width(self) -> int:
        """The width the leading widget needs on one line. A word-wrapping label's size hint is narrower than its
        text — Qt sizes it to wrap — and judged by that, a foot's reason was found to fit beside the buttons and
        drawn there a word to a line; it goes beside them only when it fits on one line."""
        lead = self._leading
        if isinstance(lead, QLabel) and lead.wordWrap() and lead.text():
            m = lead.contentsMargins()
            return lead.fontMetrics().horizontalAdvance(lead.text()) + m.left() + m.right() + 2 * lead.margin() \
                + max(0, lead.indent())
        return lead.sizeHint().width()

    def _hold_leading_height(self, width: int | None) -> None:
        """Above the items, the reason is as tall as its text wraps to at the row's *width* — held as its minimum
        height, because the row asks its parent for a height before the label is laid out at that width, and a
        label measured at another width reported one line fewer than it drew. ``None``: beside the items, unheld."""
        lead = self._leading
        if width is None:
            height = self._lead_min_height
        else:
            height = lead.heightForWidth(width) if lead.hasHeightForWidth() else lead.sizeHint().height()
            height = max(height, self._lead_min_height)
        if lead.minimumHeight() != height:
            lead.setMinimumHeight(height)
            self.updateGeometry()

    def _place_leading(self, above: bool) -> None:
        if above == self._lead_above:
            return
        self._lead_above = above
        lead = self._leading
        self._toggling = True
        try:
            self._layout.removeWidget(lead)
            self._column.removeWidget(lead)
            if above:
                self._column.insertWidget(0, lead)
            else:
                self._layout.insertWidget(0, lead, self._lead_stretch)
        finally:
            self._toggling = False
        self.updateGeometry()                   # one line or two: the row's height changed

    def _place_below(self, below: bool) -> None:
        """The ``own_line`` item on a line of its own under the row, or back in its place on it."""
        if below == self._below_now:
            return
        w = self._below
        self._toggling = True
        try:
            if below:
                self._layout.removeWidget(w)
                self._column.addWidget(w, 0, Qt.AlignLeft)
                w.setVisible(True)              # the row's fit shows and hides its line's items, not this one
            else:
                # Back before the next of the row's own items still on the line, not at the index it left: the
                # leading widget may have come back to the line in the meantime, which moves every index by one.
                # Its visibility stays the page's: a page that hid it while it was below keeps it hidden.
                self._column.removeWidget(w)
                self._layout.insertWidget(self._index_after(w), w)
            self._below_now = below
        finally:
            self._toggling = False
        self.updateGeometry()                   # one line or two: the row's height changed

    def _index_after(self, w: QWidget) -> int:
        """Where *w* goes back on the line: before the first item added after it that is on the line, else before
        the last of them, where :meth:`add` puts a new item."""
        order = [it.widget for it in self._items]
        for later in order[order.index(w) + 1:]:
            at = self._layout.indexOf(later)
            if at >= 0:
                return at
        more_at = self._layout.indexOf(self.more)
        return more_at if self._right else more_at - 1

    def _fill_menu(self) -> None:
        self.menu.clear()
        for it in self._items:
            if not it.wanted or not it.widget.isHidden():
                continue
            own_menu = it.widget.menu() if isinstance(it.widget, (QToolButton, QPushButton)) else None
            if own_menu is not None and it.menu_text is None:
                # A section headed by the button's caption, its commands beneath: a ⋯ menu holds
                # commands only, never a submenu (tests/test_a_menu_holds_commands_only.py).
                title = it.widget.text().replace("▾", "").strip()
                # Opened from the ⋯, the button's own menu never shows, so whatever it sets as it opens (an entry that
                # reads "Stop cropping" while cropping) is set now, before its actions are copied.
                own_menu.aboutToShow.emit()
                if it.widget.isEnabled():
                    self.menu.addSection(title)
                    for action in own_menu.actions():
                        self.menu.addAction(action)
                else:
                    owned_action(self.menu, title).setEnabled(False)
            elif isinstance(it.widget, QAbstractButton) and it.menu_text is None:
                button = it.widget
                action = owned_action(self.menu, button.text())
                # A mode tool pressed in reads as ticked: the entry is how a narrow row shows the mode is armed.
                action.setCheckable(button.isCheckable())
                action.setChecked(button.isChecked())
                action.setEnabled(button.isEnabled())
                action.setToolTip(button.toolTip())
                action.triggered.connect(lambda _=False, b=button: b.click())
            else:
                # A composite takes its state from the button inside it (Expire in's own button).
                source = next(iter(it.widget.findChildren(QAbstractButton)), it.widget)
                action = owned_action(self.menu, it.menu_text())
                action.setEnabled(source.isEnabled() and it.widget.isEnabled())
                action.setToolTip(source.toolTip())
                action.triggered.connect(lambda _=False, run=it.on_menu: run())
        self.menu.setToolTipsVisible(True)
