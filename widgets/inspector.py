"""One panel for everything that changes what a page shows.

An :class:`Inspector` holds a row of **tabs**, and under each tab a **stack of
pages**. A tab's first page is the tab's own widget; a sub-option is a page
pushed on top of it, reached with one press and left with the back arrow. The
header is the same on every page: a back chevron (hidden on a tab's first page),
a one-line breadcrumb above the page's title, and a ✕ that closes it. Neither
symbol draws a button face (``tests/test_inspector_header_is_flat.py``).

The inspector builds none of what it shows. Every widget in it is **lent**: its
parent, its place in that parent's layout, its width limits and whether it was
hidden are read before it moves, and it goes back exactly there when its page is
popped, when its tab is given another widget, when :meth:`giveBackAll` is called
and when the inspector is destroyed. So the widget a page built — with every
connection it made, and every later ``setText`` / ``setVisible`` it does — is the
widget on screen, and nothing has to be rebuilt or copied.

Two things about lending are easy to get wrong, and both are handled here:

* **A place is an index among the widgets that were there**, not among the ones
  that happen to be there when the widget returns. Two widgets lent from one
  layout may come back in either order, so each record keeps the index the
  widget had *with every other lent sibling counted in*, and the insert position
  is that index less the siblings still out.
* **A lent widget may be destroyed by its owner** — a page that rebuilds its
  controls on a data change deletes them. The inspector pops a page whose widget
  is destroyed rather than keep a dead wrapper on its stack. **So may the widget
  it was lent from**: a widget's home would have deleted it with itself, and
  lent, it is the inspector's child instead, so the inspector deletes it when its
  home goes — otherwise it stayed on show editing something gone, and went back
  to no home as a window of its own.

The inspector never closes itself. **Close** emits :attr:`closeRequested` and
its host — a column beside the page, a sheet over it — decides what closing is.
A host that can keep it beside the page rather than over it offers **Pin**
(:meth:`setPinOffered`), a checkable pin left of Close; pressed, it emits
:attr:`pinToggled` and the host decides what pinning is. Hidden unless offered.
A page pushed with ``large=True`` asks the host for its full height through
:attr:`sizeWanted`, and so does a tab's first page lent with ``large=True`` (a
panel that scrolls its own long column of settings, whose size says nothing of
how much it holds: on a phone's half-height sheet its column was left a sliver
under its header and foot).

A host may also hand it **a page's own buttons** to hold under the header while it is open
(:meth:`setHeaderActions`): at a desk the inspector stands beside the page, and the buttons that open it —
the page's tab group, Data · Appearance · Detail · Share — sit over it rather than in the page's row, which gets their width.
They are not lent like a page: the host takes them back with :meth:`takeHeaderActions` and returns them
itself. Each keeps the visibility its page gives it meanwhile.

Qt-only, no All-Well knowledge. It declares itself to
:mod:`widgets.form_registry` as kind ``"inspector"`` so a shell can find it
without recognising its class.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import shiboken6
from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QBoxLayout, QHBoxLayout, QLabel, QLayout, QScrollArea, QSizePolicy,
    QToolButton, QVBoxLayout, QWidget,
)

from ui import theme
from widgets import form_registry, touch_glyph
from widgets.segmented_control import SegmentedControl
from widgets.page_stack import LeastOfCurrentPageStack

#: Qt's QWIDGETSIZE_MAX — what lifts a width pin.
_QWIDGETSIZE_MAX = 16_777_215

#: The form kind an inspector declares (``widgets.form_registry``).
FORM_KIND = "inspector"

#: What the breadcrumb's parts are joined with.
CRUMB_SEPARATOR = " › "


#: What the ✕ at a panel's top right says in its tooltip and accessible name.
CLOSE_NAME = "Close"
#: What Pin is called while the inspector is not pinned, and while it is.
PIN_NAME = "Pin beside the page"
UNPIN_NAME = "Unpin"
#: ✕ while pinned: it hides the column and leaves the pin in, which a bare "Close" read as Unpin (design review D7).
HIDE_PINNED_NAME = "Hide (stays pinned)"


@dataclass
class _Loan:
    """Where a lent widget came from, and what it looked like there."""

    widget: QWidget
    home: QWidget | None
    layout: QLayout | None
    #: The widget's index in ``layout`` with every other widget this inspector
    #: holds from the same layout counted as still present.
    index: int
    widths: tuple[int, int]
    hidden: bool
    children: list[tuple[QWidget, tuple[int, int]]] = field(default_factory=list)
    #: The box a widget lent with ``fill`` sits in (:class:`_FillBox`).
    box: QWidget | None = None
    #: The inspector's own page, built for it and for no one else: deleted on leave, never given back.
    owned: bool = False


@dataclass
class _Page:
    key: str
    title: str
    widget: QWidget
    slot: QWidget
    large: bool


def _alive(obj) -> bool:
    return obj is not None and shiboken6.isValid(obj)


def _place_in(home: QWidget | None, widget: QWidget) -> tuple[QLayout | None, int]:
    """The box layout of *home* that holds *widget*, and its index there — the top layout or one nested in it.

    Only the top layout was asked, so a widget in a row of its home's layout was recorded as having no place and
    came back hidden and outside any layout (#1385 review row A5). Nested layouts are found with ``findChildren``, never
    by wrapping ``itemAt``'s items (CLAUDE.md §7.10 #7)."""
    if home is None or home.layout() is None:
        return None, -1
    top = home.layout()
    for layout in (top, *top.findChildren(QLayout)):
        # Any layout that can put the widget back where it was: a box layout, or one of the app's own that offers
        # the same insert (``FlowLayout``). A grid or a form places by cell, which an index does not say.
        if isinstance(layout, QBoxLayout) or callable(getattr(layout, "insertWidget", None)):
            index = layout.indexOf(widget)
            if index >= 0:
                return layout, index
    return top, -1


class _Slot(QScrollArea):
    """A tab's or page's scroll area, whose least height is never more than its content's.

    A scroll area counts its vertical scroll bar in its least height, and phone layout's touch-sized bar asks for 107
    px. A Controls sheet stands as tall as its content when that fits, so a page of 35 px held the sheet's least at
    188 px while the sheet stood at 164, and the bar that asked for the room could not show there: content that fits
    is never scrolled. Below the bar's least the content's own least is the slot's."""

    def minimumSizeHint(self) -> QSize:  # Qt naming
        least = super().minimumSizeHint()
        content = self.widget()
        if content is None:
            return least
        m = self.contentsMargins()
        need = content.minimumSizeHint().height() + m.top() + m.bottom()
        return QSize(least.width(), min(least.height(), max(0, need)))

    def focusNextPrevChild(self, forward: bool) -> bool:  # Qt naming
        # A lent widget keeps its old place in the window's tab order, so Tab from the page itself (where
        # ``Inspector._show_top`` leaves the focus) would go wherever follows the slot there, outside the page.
        if forward and self.hasFocus():
            w = self.nextInFocusChain()
            while w is not self:
                if (self.isAncestorOf(w) and w.focusPolicy() & Qt.TabFocus and w.focusProxy() is None
                        and w.isVisible() and w.isEnabled()):
                    w.setFocus(Qt.TabFocusReason)
                    self.ensureWidgetVisible(w)
                    return True
                w = w.nextInFocusChain()
        return super().focusNextPrevChild(forward)


class _FillBox(QWidget):
    """Holds one lent widget at exactly the box's own size.

    A widget lent with ``fill`` takes its tab's whole height. Put straight into
    the slot's layout it does not, when anything inside it wraps (a flow of
    controls): the layout then has a height for its width, and a scroll area
    sizes such content to that height — the sum of everything's *preferred*
    height, a figure's included — and scrolls it (measured: a 1,547 px panel
    in an 820 px tab). The box has no layout and asks only for its widget's
    minimum, so the slot gives it the viewport and it gives that to the
    widget."""

    def __init__(self, widget: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._widget = widget
        widget.setParent(self)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def _need(self) -> QSize:
        w = self._widget
        return w.minimumSizeHint() if _alive(w) and w.parentWidget() is self else QSize(0, 0)

    def sizeHint(self) -> QSize:  # Qt override
        return self._need()

    def minimumSizeHint(self) -> QSize:  # Qt override
        return self._need()

    def event(self, event) -> bool:  # Qt naming
        # The widget is a child, not a layout item, so a change of its least size (a figure pinning its rows once it
        # is drawn) reaches the box as a LayoutRequest and went no further: the slot kept the box at the least size
        # it had when lent, laid the widget out under its own, and Nanowells' site detail drew 902 px of figures in
        # 146. Passed up, the slot's layout reads the new least size and the
        # tab scrolls.
        if event.type() == QEvent.LayoutRequest:
            self.updateGeometry()
        return super().event(event)

    def resizeEvent(self, event) -> None:  # Qt naming
        super().resizeEvent(event)
        w = self._widget
        if _alive(w) and w.parentWidget() is self:
            w.setGeometry(self.rect())


class _BodyLayout(QVBoxLayout):
    """A page holder's layout, which says when it lays its page out again.

    The inspector used to install itself as an event filter on every page
    holder to see a ``LayoutRequest`` or ``Resize``, so Python ran for every
    event a holder received, including those of a holder being deleted after
    its page was dropped. In the app on Windows 365 (an iPhone Duo), pressing
    **Analyze** from the Nanowells page crashed with an access violation on the
    filter's first line. A layout is given its geometry exactly when either of
    those two events is handled, so the holder's own layout reports it, and no
    event of the holder reaches Python."""

    laidOut = Signal()

    def setGeometry(self, rect) -> None:  # Qt override
        super().setGeometry(rect)
        self.laidOut.emit()


def _widths(w: QWidget) -> tuple[int, int]:
    return w.minimumWidth(), w.maximumWidth()


class Inspector(QWidget):
    """Tabs, a stack of pages per tab, a header, and the lending of widgets."""

    #: **Close** was pressed. The host closes; the inspector does not.
    closeRequested = Signal()
    #: The page on show changed: the key of the page now on top, or the tab's
    #: key when the tab shows its first page.
    pageChanged = Signal(str)
    #: The tab on show changed (also emitted with ``pageChanged``).
    tabChanged = Signal(str)
    #: ``"full"`` when the page on show was pushed ``large``, else ``"half"``.
    sizeWanted = Signal(str)
    #: What the page on show holds laid out again (a control in it grew, a row
    #: was shown): a host that sizes itself to its content measures again.
    contentResized = Signal()
    #: A tab was given a first page, or had it taken away, by :meth:`setTabWidget`: the tab's key.
    tabWidgetChanged = Signal(str)
    #: Pin was pressed: whether it is now pinned. The host docks or undocks the inspector (``setPinOffered``).
    pinToggled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Inspector")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._tabs: list[tuple[str, str]] = []
        self._tab_widgets: dict[str, QWidget] = {}
        #: The tabs whose first page asked for the host's full height (``setTabWidget(..., large=True)``).
        self._tab_large: set[str] = set()
        self._tab_slots: dict[str, QWidget] = {}
        #: The line above each tab's first page (:meth:`setTabNote`).
        self._notes: dict[str, QLabel] = {}
        self._tab_enabled: dict[str, bool] = {}
        self._pages: dict[str, list[_Page]] = {}
        self._loans: list[_Loan] = []
        self._current: str | None = None
        self._title = ""
        self._size = "half"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        s = theme.Spacing
        # The page's own buttons, held under the header while a host lends them (``setHeaderActions``); hidden
        # while it holds none.
        self._actions_row = QWidget(self)
        self._actions_row.setObjectName("InspectorCap")
        self._actions_row.setAttribute(Qt.WA_StyledBackground, True)
        self._actions_lay = QHBoxLayout(self._actions_row)
        self._actions_lay.setContentsMargins(s.sm, s.sm, s.sm, 0)
        self._actions_lay.setSpacing(0)
        self._actions_lay.setAlignment(Qt.AlignTop)
        self._actions_row.hide()

        head = QWidget(self)
        row = QHBoxLayout(head)
        row.setContentsMargins(s.sm, s.sm, s.sm, s.sm)
        row.setSpacing(s.sm)
        self.back_button = QToolButton(head)
        self.back_button.setObjectName("InspectorBack")
        touch_glyph.mark(self.back_button)
        self.back_button.setText("‹")
        self.back_button.setToolTip("Back")
        self.back_button.setAccessibleName("Back")
        self.back_button.setAutoRaise(True)
        # Connected to the bound method, not a lambda: a lambda closing over ``self`` is held by Qt on a child's signal, which
        # gc cannot see through, so a closed window's parentless inspector would outlive it for the process.
        self.back_button.clicked.connect(self.popPage)
        row.addWidget(self.back_button)
        titles = QVBoxLayout()
        titles.setContentsMargins(0, 0, 0, 0)
        titles.setSpacing(0)
        # The crumb is the tab and any pages above this one, in the help role's smaller secondary ink, so it reads as
        # where the title sits rather than as the title's first line. Both labels had carried a ``role`` property no
        # stylesheet rule read, so "Data" over "Layout" drew as one heading wrapped onto two lines (design tracker P24).
        self.crumb_label = QLabel(head)
        self.crumb_label.setProperty("textRole", "help")
        self.title_label = QLabel(head)
        self.title_label.setProperty("textRole", "sectionHeading")
        for lab in (self.crumb_label, self.title_label):
            # A long title gives way rather than holding the panel wide.
            lab.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            lab.setTextFormat(Qt.PlainText)
            titles.addWidget(lab)
        row.addLayout(titles, 1)
        # Close is the ✕ symbol at the top right (ARCHITECTURE.md §8, *Revised against the published guidance*), named in its tooltip and accessible name.
        from widgets.icon_button import IconButton
        # Not renamed: an IconButton is flat by the rules that select its own name, and renamed it matched none and
        # drew as a boxed button.
        # Pin, left of Close, offered by a host that can keep the inspector beside the page (``setPinOffered``).
        self.pin_button = IconButton("pin", head, tooltip=PIN_NAME, checkable=True)
        self.pin_button.setAccessibleName(PIN_NAME)
        self.pin_button.toggled.connect(self.pinToggled.emit)
        self.pin_button.hide()
        row.addWidget(self.pin_button)
        self.close_button = IconButton("x", head, tooltip=CLOSE_NAME)
        self.close_button.setProperty("inspectorClose", True)
        self.close_button.setAccessibleName(CLOSE_NAME)
        self.close_button.clicked.connect(self.closeRequested)   # signal to signal: no closure over ``self``
        row.addWidget(self.close_button)
        outer.addWidget(head)
        self._head = head
        outer.addWidget(self._actions_row)

        self._tab_row = QWidget(self)
        tab_lay = QHBoxLayout(self._tab_row)
        tab_lay.setContentsMargins(s.sm, 0, s.sm, s.sm)
        self._tab_bar: SegmentedControl | None = None
        outer.addWidget(self._tab_row)

        self._stack = LeastOfCurrentPageStack(self)
        self._empty = QWidget(self._stack)
        self._stack.addWidget(self._empty)
        outer.addWidget(self._stack, 1)

        self._sync_header()
        form_registry.declare(self, FORM_KIND)

    # ── tabs ─────────────────────────────────────────────────────────────
    def setTabs(self, tabs: list[tuple[str, str]]) -> None:
        """Name the tabs, ``[(key, title)]``, in the order they are shown.

        Every tab starts with no widget, and so disabled: a tab with nothing in
        it keeps its place, so the inspector has one shape on every page."""
        self.giveBackAll()
        for slot in self._tab_slots.values():
            self._stack.removeWidget(slot)
            slot.deleteLater()
        self._tabs = [(str(k), str(t)) for k, t in tabs]
        self._tab_widgets = {}
        self._tab_large = set()
        self._tab_slots = {}
        self._notes = {}
        self._tab_enabled = {k: True for k, _t in self._tabs}
        self._pages = {k: [] for k, _t in self._tabs}
        if self._tab_bar is not None:
            self._tab_row.layout().removeWidget(self._tab_bar)
            self._tab_bar.deleteLater()
        bar = SegmentedControl(self._tab_row)
        bar.setObjectName("InspectorTabs")
        for key, title in self._tabs:
            bar.addSegment(title, data=key)
        bar.currentChanged.connect(self._on_tab_picked)
        self._tab_row.layout().addWidget(bar)
        self._tab_bar = bar
        for key, _t in self._tabs:
            slot = self._new_slot()
            self._tab_slots[key] = slot
            self._stack.addWidget(slot)
            self._notes[key] = self._new_note(slot)
        self._current = self._tabs[0][0] if self._tabs else None
        self._sync_tab_bar()
        self._show_top()

    def tabs(self) -> list[tuple[str, str]]:
        return list(self._tabs)

    def tabTitle(self, key: str) -> str:
        return dict(self._tabs).get(key, "")

    def setTabWidget(self, key: str, widget: QWidget | None, *,
                     free_children: bool = False, fill: bool = False, owned: bool = False,
                     large: bool = False) -> None:
        """Lend *widget* to tab *key* as its first page; ``None`` gives the
        tab's widget back and leaves the tab disabled. *fill* gives the widget
        the tab's whole height (a panel that scrolls its own content) rather
        than the height it asks for. *owned* hands the inspector a page built
        for it: it is deleted when it leaves, never given back. *large* asks
        the host for its full height while the page is on show, as a page
        pushed ``large`` does."""
        if key not in self._tab_slots:
            raise KeyError(key)
        old = self._tab_widgets.get(key)
        if old is widget:
            return
        if old is not None:
            del self._tab_widgets[key]
            self._give_back(old)
        if widget is not None:
            self._lend(widget, self._tab_slots[key], free_children=free_children, fill=fill, owned=owned)
            self._tab_widgets[key] = widget
        if widget is not None and large:
            self._tab_large.add(key)
        else:
            self._tab_large.discard(key)
        self._sync_tab_bar()
        self._sync_size()
        if key == self._current and not self._tab_usable(key) and not self._pages[key]:
            self._current = self._first_usable() or key
            self._show_top()
        self.tabWidgetChanged.emit(key)

    def setTabNote(self, key: str, text: str) -> None:
        """A line of *text* above tab *key*'s first page, scrolling with it; ``""`` for none. It shows while the tab has a
        widget, and on no page pushed over it."""
        self._notes[key].setText(str(text or ""))
        self._sync_notes()

    def tabWidget(self, key: str) -> QWidget | None:
        return self._tab_widgets.get(key)

    def tabFilled(self, key: str) -> bool:
        """Whether tab *key*'s widget was lent with ``fill`` (``False`` for a tab with none), so a caller that takes the tab
        over can give it back the way it came."""
        widget = self._tab_widgets.get(key)
        return any(loan.widget is widget and loan.box is not None for loan in self._loans) if widget is not None else False

    def setTabEnabled(self, key: str, enabled: bool) -> None:
        if key not in self._tab_enabled:
            raise KeyError(key)
        self._tab_enabled[key] = bool(enabled)
        self._sync_tab_bar()

    def isTabEnabled(self, key: str) -> bool:
        return self._tab_usable(key)

    def showTab(self, key: str) -> bool:
        """Show tab *key* at the page it was left on. ``False``, and nothing
        changes, for a tab that is disabled or has no widget."""
        if not self._tab_usable(key) and not self._pages.get(key):
            return False
        changed = key != self._current
        self._current = key
        self._show_top()
        if changed:
            self.tabChanged.emit(key)
        return True

    def currentTab(self) -> str | None:
        return self._current

    # ── pages ────────────────────────────────────────────────────────────
    def pushPage(self, key: str, title: str, widget: QWidget, *,
                 tab: str | None = None, large: bool = False,
                 free_children: bool = False, owned: bool = False) -> None:
        """Lend *widget* and show it as a page on top of *tab* (the tab on show
        when ``None``). Pushing a key that is already on that tab's stack pops
        back to it instead of stacking a second copy — and when the key's page
        is now a different widget (its owner rebuilt it), the old page and
        everything above it are given back and the new one takes its place.
        *owned*: the page was built for the inspector, which deletes it on leave."""
        tab = tab or self._current
        if tab is None or tab not in self._pages:
            raise KeyError(tab)
        stack = self._pages[tab]
        for i, page in enumerate(stack):
            if page.key != key:
                continue
            if page.widget is widget:
                for extra in reversed(stack[i + 1:]):
                    self._drop(tab, extra)
                self._current = tab
                self._show_top()
                return
            for extra in reversed(stack[i:]):
                self._drop(tab, extra)
            break
        slot = self._new_slot()
        self._stack.addWidget(slot)
        self._lend(widget, slot, free_children=free_children, owned=owned)
        stack.append(_Page(str(key), str(title), widget, slot, bool(large)))
        changed = tab != self._current
        self._current = tab
        self._show_top()
        if changed:
            self.tabChanged.emit(tab)

    def setPinOffered(self, offered: bool) -> None:
        """Show **Pin** in the header, or hide it (a host that cannot dock the inspector offers none)."""
        self.pin_button.setVisible(bool(offered))

    def isPinOffered(self) -> bool:
        return not self.pin_button.isHidden()

    def setPinned(self, pinned: bool) -> None:
        """Press Pin in, or let it out, without emitting :attr:`pinToggled`: the host saying what it did."""
        was = self.pin_button.blockSignals(True)
        try:
            self.pin_button.setChecked(bool(pinned))
        finally:
            self.pin_button.blockSignals(was)
        self.pin_button.setToolTip(UNPIN_NAME if pinned else PIN_NAME)
        self.pin_button.setAccessibleName(UNPIN_NAME if pinned else PIN_NAME)
        close = HIDE_PINNED_NAME if pinned else CLOSE_NAME
        self.close_button.setToolTip(close)
        self.close_button.setAccessibleName(close)

    def isPinned(self) -> bool:
        return self.pin_button.isChecked()

    def popPage(self) -> bool:
        """Leave the page on show for the one under it. ``False`` on a tab's
        first page, which has nothing under it."""
        stack = self._pages.get(self._current or "", [])
        if not stack:
            return False
        self._drop(self._current, stack[-1])
        if not stack and not self._tab_usable(self._current or ""):
            # A page pushed on a tab that has no first page of its own (the
            # desk's Data tab, whose first page is the band above the plot):
            # there is nothing under it, so the inspector falls back to a tab
            # it can show, and with none asks its host to close.
            fallback = self._first_usable()
            if fallback is None:
                self._show_top()
                self.closeRequested.emit()
                return True
            self._current = fallback
            self._show_top()
            self.tabChanged.emit(fallback)
            return True
        self._show_top()
        return True

    def popToRoot(self, tab: str | None = None) -> None:
        """Give back every page pushed on *tab* (every tab when ``None``)."""
        for key in ([tab] if tab else list(self._pages)):
            for page in reversed(list(self._pages.get(key, []))):
                self._drop(key, page)
        self._show_top()

    def dropPages(self, tab: str, drop) -> None:  # noqa: N802 — Qt naming
        """Give back every page pushed on *tab* whose widget *drop* answers true for, wherever it is in the stack."""
        for page in [p for p in self._pages.get(tab, []) if drop(p.widget)]:
            self._drop(tab, page)
        self._show_top()

    def pushedWidgets(self, tab: str) -> list[QWidget]:  # noqa: N802 — Qt naming
        """The widgets pushed on *tab*, bottom first."""
        return [p.widget for p in self._pages.get(tab, [])]

    def depth(self) -> int:
        """How many pages are pushed on the tab on show: 0 on its first page."""
        return len(self._pages.get(self._current or "", []))

    def currentKey(self) -> str:
        """The key of the page on show, or the tab's key on its first page."""
        stack = self._pages.get(self._current or "", [])
        return stack[-1].key if stack else (self._current or "")

    def currentWidget(self) -> QWidget | None:
        stack = self._pages.get(self._current or "", [])
        return stack[-1].widget if stack else self._tab_widgets.get(self._current or "")

    def holds(self, widget: QWidget) -> bool:
        """Whether *widget* is lent to this inspector now."""
        return any(loan.widget is widget for loan in self._loans)

    def pageKeys(self, tab: str | None = None) -> list[str]:
        return [p.key for p in self._pages.get(tab or self._current or "", [])]

    def setTitle(self, text: str) -> None:
        """What the header reads on a tab's first page: the page the inspector
        serves ("Bar Plots")."""
        self._title = str(text or "")
        self._sync_header()

    def title(self) -> str:
        return self._title

    def wantedSize(self) -> str:
        return self._size

    # ── a page's own buttons, in a cap under the header ─────────────────
    def setHeaderActions(self, widgets: list[QWidget]) -> None:
        """Hold *widgets* — a page's own buttons, as one group — in a cap under the header, stretched to the
        inspector's width, replacing any held before (take those back first with :meth:`takeHeaderActions`). While
        it holds them the inspector's own tab row is hidden: the group is what chooses the tab. Each keeps whether it
        was hidden."""
        for w in widgets:
            hidden = w.isHidden()
            self._actions_lay.addWidget(w, 1)
            w.setHidden(hidden)
            if hasattr(w, "setStretched"):
                w.setStretched(True)          # a group that can stretch takes the inspector's width
        self._actions_row.setVisible(bool(self.headerActions()))
        self._sync_header()

    def setCapGeometry(self, header: int, cap: int, top: int) -> None:
        """Line the header and the cap up with the page beside the inspector: the header *header* pixels tall (the
        page's row of tabs), the cap *cap* pixels tall (the page's band), its buttons *top* pixels down it (level with
        the band's controls)."""
        s = theme.Spacing
        self._head.layout().setContentsMargins(s.sm, 0, s.sm, 0)       # the row of tabs it lines up with is short
        self._head.setFixedHeight(max(0, int(header)))
        self._actions_row.setFixedHeight(max(0, int(cap)))
        self._actions_lay.setContentsMargins(s.sm, max(0, int(top)), s.sm, 0)

    def headerActions(self) -> list[QWidget]:
        """The widgets held in the cap, in order."""
        lay = self._actions_lay
        return [lay.itemAt(i).widget() for i in range(lay.count()) if lay.itemAt(i).widget() is not None]

    def takeHeaderActions(self) -> list[QWidget]:
        """Let go of the widgets held in the cap and return them, in order, for their owner to put back; the header
        and the tab row return to their own size and place."""
        held = self.headerActions()
        for w in held:
            self._actions_lay.removeWidget(w)
            if hasattr(w, "setStretched"):
                w.setStretched(False)
        self._actions_row.hide()
        s = theme.Spacing
        self._head.layout().setContentsMargins(s.sm, s.sm, s.sm, s.sm)
        self._head.setMinimumHeight(0)
        self._head.setMaximumHeight(_QWIDGETSIZE_MAX)
        self._sync_header()
        return held

    # ── giving back ──────────────────────────────────────────────────────
    def giveBackAll(self) -> None:
        """Every lent widget — every page of every tab, and each tab's own —
        goes back to where it came from."""
        for key in list(self._pages):
            for page in reversed(list(self._pages[key])):
                self._drop(key, page)
        for key in list(self._tab_widgets):
            widget = self._tab_widgets.pop(key)
            self._give_back(widget)
        self._sync_tab_bar()
        self._show_top()

    def event(self, ev) -> bool:  # Qt naming
        # Deleted with widgets still lent: they would be destroyed with their
        # slots. ``DeferredDelete`` is the last moment the wrapper is whole.
        if ev.type() == QEvent.DeferredDelete:
            self.giveBackAll()
        return super().event(ev)

    # ── internals ────────────────────────────────────────────────────────
    def _new_slot(self) -> QWidget:
        """A scrolling holder for one lent widget, which sits at its top."""
        scroll = _Slot(self._stack)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget()
        lay = _BodyLayout(holder)
        lay.laidOut.connect(self.contentResized)
        s = theme.Spacing
        lay.setContentsMargins(s.sm, s.sm, s.sm, s.sm)
        lay.addStretch(1)
        scroll.setWidget(holder)
        return scroll

    def _new_note(self, slot: QScrollArea) -> QLabel:
        """The label :meth:`setTabNote` writes in, at the top of a tab's *slot*."""
        note = QLabel(slot.widget())
        note.setWordWrap(True)
        note.setTextFormat(Qt.PlainText)
        note.setProperty("textRole", "help")
        slot.widget().layout().insertWidget(0, note)
        return note

    def _sync_notes(self) -> None:
        for key, note in self._notes.items():
            note.setVisible(bool(note.text()) and key in self._tab_widgets)

    def tabSlot(self, key: str) -> QScrollArea | None:
        """The scroll area tab *key*'s own widget sits in."""
        return self._tab_slots.get(key)

    def currentSlot(self) -> QScrollArea | None:
        stack = self._pages.get(self._current or "", [])
        return stack[-1].slot if stack else self._tab_slots.get(self._current or "")

    def contentHeight(self, width: int) -> int:
        """How tall the inspector is with the page on show at its full height,
        *width* pixels wide: the header, the tab row while it shows, and what
        the page holds."""
        total = self._head.sizeHint().height()
        if not self._tab_row.isHidden():
            total += self._tab_row.sizeHint().height()
        slot = self.currentSlot()
        holder = slot.widget() if slot is not None and _alive(slot) else None
        lay = holder.layout() if holder is not None else None
        if lay is not None:
            total += (lay.totalHeightForWidth(width) if lay.hasHeightForWidth()
                      else lay.totalSizeHint().height())
        return total

    def slotOf(self, widget: QWidget) -> QScrollArea | None:
        """The scroll area a lent widget sits in (a host fits its content)."""
        for slot in (*self._tab_slots.values(),
                     *(p.slot for st in self._pages.values() for p in st)):
            if not _alive(slot) or slot.widget() is None:
                continue
            parent = widget.parentWidget()
            if isinstance(parent, _FillBox):
                parent = parent.parentWidget()
            if parent is slot.widget():
                return slot
        return None

    def _lend(self, widget: QWidget, slot: QScrollArea, *, free_children: bool,
              fill: bool = False, owned: bool = False) -> None:
        home = widget.parentWidget()
        layout, index = _place_in(home, widget)
        if index >= 0:
            # Counted as if every sibling this inspector already holds from the
            # same layout were still in it.
            for other in sorted((o for o in self._loans if o.layout is layout and o.index >= 0),
                                key=lambda o: o.index):
                if other.index <= index:
                    index += 1
        else:
            layout = None
        children = ([(c, _widths(c)) for c in widget.findChildren(QWidget)
                     if c.parentWidget() is widget] if free_children else [])
        loan = _Loan(widget, home, layout, index, _widths(widget), widget.isHidden(), children, owned=owned)
        self._loans.append(loan)
        # Under the tab's note, on a slot that has one.
        lay = slot.widget().layout()
        at = sum(lay.indexOf(note) >= 0 for note in self._notes.values())
        if fill:
            loan.box = _FillBox(widget, slot.widget())
            lay.insertWidget(at, loan.box, 100)
            loan.box.show()
        else:
            lay.insertWidget(at, widget, 0)
        for w in (widget, *(c for c, _ in children)):
            w.setMinimumWidth(0)
            w.setMaximumWidth(_QWIDGETSIZE_MAX)
        widget.show()
        widget.destroyed.connect(self._on_lent_destroyed)
        if home is not None and not any(o.home is home for o in self._loans[:-1]):
            home.destroyed.connect(self._on_home_destroyed)     # once per home, however many loans it has out

    def _give_back(self, widget: QWidget) -> None:
        loan = next((o for o in self._loans if o.widget is widget), None)
        if loan is None:
            return
        self._loans.remove(loan)
        if not _alive(widget):
            return
        try:
            widget.destroyed.disconnect(self._on_lent_destroyed)
        except (RuntimeError, TypeError):
            pass  # never connected, or already gone: nothing to undo
        if _alive(loan.home) and not any(o.home is loan.home for o in self._loans):
            try:
                loan.home.destroyed.disconnect(self._on_home_destroyed)
            except (RuntimeError, TypeError):
                pass  # never connected: nothing to undo
        if loan.owned:
            # Built for this inspector and for nothing else: nowhere to go back to, so it goes. Its controls' records
            # leave the page's binder on its next refresh (``Binder`` drops a deleted widget's record).
            widget.hide()
            widget.deleteLater()
            if loan.box is not None and _alive(loan.box):
                loan.box.hide()
                loan.box.deleteLater()
            return
        try:
            lo, hi = loan.widths
            widget.setMinimumWidth(lo)
            widget.setMaximumWidth(hi)
            for child, (clo, chi) in loan.children:
                if _alive(child):
                    child.setMinimumWidth(clo)
                    child.setMaximumWidth(chi)
            if _alive(loan.layout) and _alive(loan.home):
                still_out = sum(1 for o in self._loans
                                if o.layout is loan.layout and 0 <= o.index < loan.index)
                loan.layout.insertWidget(max(0, loan.index - still_out), widget)
            elif _alive(loan.home):
                widget.setParent(loan.home)
            elif loan.home is not None:
                widget.deleteLater()          # its home was deleted: never a window of its own
                return
            else:
                widget.setParent(None)        # lent with no home: its owner holds it, and may lend it again
            widget.setVisible(not loan.hidden and loan.layout is not None)
        except RuntimeError:
            pass  # the owner went while its widget was out
        if loan.box is not None and _alive(loan.box):
            loan.box.hide()
            loan.box.deleteLater()      # empty now: the widget went home above

    def _drop(self, tab: str, page: _Page) -> None:
        stack = self._pages.get(tab, [])
        if page in stack:
            stack.remove(page)
        self._give_back(page.widget)
        if _alive(page.slot):
            self._stack.removeWidget(page.slot)
            page.slot.deleteLater()

    def _on_home_destroyed(self, obj=None) -> None:
        """The widget a page was lent from was deleted: the page goes with it, as it would have as its child."""
        for loan in [o for o in self._loans if o.home is not None and (o.home is obj or not _alive(o.home))]:
            if _alive(loan.widget):
                loan.widget.deleteLater()     # its ``destroyed`` drops the page (``_on_lent_destroyed``)

    def _on_lent_destroyed(self, obj=None) -> None:
        """A lent widget's owner deleted it: forget it, and leave its page."""
        dead = [o for o in self._loans if not _alive(o.widget) or o.widget is obj]
        if not dead:
            return
        gone = {id(o.widget) for o in dead}
        self._loans = [o for o in self._loans if o not in dead]
        for o in dead:
            if o.box is not None and _alive(o.box):
                o.box.deleteLater()          # an emptied fill box would keep its stretch in the tab
        for key in [k for k, w in self._tab_widgets.items() if id(w) in gone]:
            del self._tab_widgets[key]
        for tab, stack in self._pages.items():
            for page in [p for p in stack if id(p.widget) in gone]:
                stack.remove(page)
                if _alive(page.slot):
                    self._stack.removeWidget(page.slot)
                    page.slot.deleteLater()
        if _alive(self):
            self._sync_tab_bar()
            self._show_top()

    def _tab_usable(self, key: str) -> bool:
        return bool(self._tab_enabled.get(key)) and key in self._tab_widgets

    def _first_usable(self) -> str | None:
        return next((k for k, _t in self._tabs if self._tab_usable(k)), None)

    def _on_tab_picked(self, index: int) -> None:
        if not (0 <= index < len(self._tabs)):
            return
        key = self._tabs[index][0]
        if key != self._current and not self.showTab(key):
            self._sync_tab_bar()       # a disabled tab: put the highlight back

    def _sync_tab_bar(self) -> None:
        self._sync_notes()                 # every change of what the tabs hold comes through here
        bar = self._tab_bar
        if bar is None or not _alive(bar):
            return
        for i, (key, _t) in enumerate(self._tabs):
            bar.setSegmentEnabled(i, self._tab_usable(key))
        if self._current is not None:
            was = bar.blockSignals(True)
            bar.setCurrentByData(self._current)
            bar.blockSignals(was)

    def _show_top(self) -> None:
        tab = self._current
        stack = self._pages.get(tab or "", [])
        left, focus = self._stack.currentWidget(), QApplication.focusWidget()
        held = left is not None and focus is not None and left.isAncestorOf(focus)
        if stack:
            self._stack.setCurrentWidget(stack[-1].slot)
        elif tab in self._tab_slots:
            self._stack.setCurrentWidget(self._tab_slots[tab])
        else:
            self._stack.setCurrentWidget(self._empty)
        # Hiding the page that holds the focus makes Qt hand it to the next control along, which then shows its ring
        # after a mouse click. The page now on show takes it instead, and the next Tab goes to its first control.
        if held and self._stack.currentWidget() is not left:
            self._stack.currentWidget().setFocus(Qt.OtherFocusReason)
        self._sync_tab_bar()
        self._sync_header()
        self._size = self._wanted()
        self.sizeWanted.emit(self._size)
        self.pageChanged.emit(self.currentKey())

    def _wanted(self) -> str:
        """``"full"`` when the page on show asked for the host's full height — pushed ``large``, or a tab's first
        page lent ``large`` — else ``"half"``."""
        stack = self._pages.get(self._current or "", [])
        if stack:
            return "full" if stack[-1].large else "half"
        return "full" if self._current in self._tab_large else "half"

    def _sync_size(self) -> None:
        """Tell the host when the size the page on show asks for changed without the page changing (a tab's first
        page lent, or given back, while it is on show)."""
        size = self._wanted()
        if size != self._size:
            self._size = size
            self.sizeWanted.emit(size)

    def _sync_header(self) -> None:
        stack = self._pages.get(self._current or "", [])
        on_page = bool(stack)
        self.back_button.setVisible(on_page)
        # The tab row gives way while a host's group in the cap chooses the tab (``setHeaderActions``).
        self._tab_row.setVisible(not on_page and bool(self._tabs) and not self.headerActions())
        if on_page:
            parts = [self.tabTitle(self._current or ""), *(p.title for p in stack[:-1])]
            self.crumb_label.setText(CRUMB_SEPARATOR.join(p for p in parts if p))
            self.title_label.setText(stack[-1].title)
        else:
            self.crumb_label.setText("")
            self.title_label.setText(self._title)
        self.crumb_label.setVisible(bool(self.crumb_label.text()))

