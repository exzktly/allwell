"""The one inspector of a Review window, and the only way features reach it.

There is **one inspector per Review window**, not one per page: that is what
makes "one surface, in one place" true. It is a
:class:`widgets.inspector.Inspector` with three tabs — **Data**, **Appearance**
(``review/core/appearance_tab.py``), **Detail** — and it is hosted in one of two places:

* **At the desk**, a column at the right of the splitter Review's pages sit in
  (:class:`widgets.docked_panel.DockedPanel`). It stays open while the user
  works, its width is the user's and is remembered, and the page is laid out
  beside it rather than under it.
* **In phone layout**, the Controls sheet. The application shell owns that
  sheet (``ui/phone_shell.py``) and registers itself here as the *phone host*
  (:func:`set_phone_host`), because ``ui/`` may not import a pane and this
  module may not import the shell.

Features call the functions below and nothing else: :func:`push` to show a
sub-option as a page, :func:`open_tab` / :func:`toggle_tab` for the band's
tab group, :func:`show_detail` for the thing that was picked,
:func:`clear_detail` / :func:`forget_detail` when it is picked no longer,
:func:`set_detail_hint` / :func:`sync_hint` for what an empty Detail tab says,
:func:`close`. None of them asks which layout is on.

**The inspector serves one page at a time.** :func:`sync` is called on every
tab change (``tab_controller.on_tab_change``): when the page on screen is no
longer the one the inspector was filled from, everything lent goes back to that
page and the inspector is filled again from the new one through the registered
*root finders* — callables that return the new page's first-page widget for a
tab (the page's Display panel, the Style panel). In Split View the page served
is the focused pane's, and pressing a control in the other pane focuses that
pane first (:func:`serve_widget`), so the inspector never shows one pane's
options under the other pane's name.

**A pick stays with its page.** A page change empties the tabs, so the host remembers, per page, the widget last given to
:func:`show_detail` (held weakly) and lends it back whenever that page is served and its Detail tab holds no pick: after a page
change, and after the inspector (the phone's sheet) was closed. A widget belongs to one page, the last it was given for; one
whose ``pick_is_current()`` says no is remembered but not lent. :func:`clear_detail` forgets the entry of the page on screen,
:func:`forget_page` a named page's, :func:`forget_detail` a widget's, and opening another dataset forgets them all and empties
the tab.

**An empty Detail tab says how to fill it**, on a page that declared a hint (:func:`set_detail_hint`): the service puts a
line of text there. The hint is not a pick (:func:`picked_detail` answers ``None`` for it): a live pick replaces it, it never
opens or keeps open an inspector, and a user on the Detail tab when the pick is cleared or the page changes is taken off it.

**Only a click on a page opens the inspector, changes its tab or moves Split View's focus.** An owner that follows a change
made elsewhere (its page shown again, a collection landing) calls :func:`show_detail` with ``reveal=False``, or
:func:`file_detail` when its page is off screen, and neither does any of the three. Two things a user did count as the click:
asking for a track or a nanowell whose well is still being read, when it lands with its page on show, and closing the track
viewer's window with Tracking on show.

The window's host object is registered in Review's widget registry under
:data:`KEY`, the way the phone's rail drawer is, so nothing here is an
attribute on the window.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import weakref

import shiboken6
from PySide6.QtCore import QObject, QPoint, QTimer
from PySide6.QtWidgets import QLabel, QWidget

from core import phone_layout
from core import app_settings as _settings
from core.safe import swallowed
from core.weak_slot import weak_ctx_slot
from review.core import desk_data_band
from ui import theme
from widgets.control_band import ControlBand
from widgets.docked_panel import DockedPanel
from widgets.inspector import Inspector

#: The widget-registry key of a window's :class:`InspectorHost`.
KEY = "_inspector_host"

#: The tabs, in order. Every window has all four on every page; one a page
#: cannot fill is disabled, never removed.
TABS: tuple[tuple[str, str], ...] = (
    ("data", "Data"), ("appearance", "Appearance"), ("detail", "Detail"),
)


#: What the Data tab's first page, and the Detail tab's with something picked, say above what they hold (at a desk only).
DATA_NOTE = "What this page shows, and what changes its numbers."
DETAIL_NOTE = "Only what you clicked."
#: Said after :data:`DETAIL_NOTE` where no control of the picture changes the figure.
FIGURE_UNCHANGED_NOTE = "Changing the picture here does not change the figure."
#: A Detail widget's property for where its line differs from :data:`DETAIL_NOTE`: unset, it does not; :data:`NO_LINE`,
#: it holds no one thing and has no line; a page's name, the picture there leaves the figure as it is.
DETAIL_NOTE_PROPERTY = "detailNote"
NO_LINE = "none"


#: The settings key the desk column's width is remembered under.
WIDTH_SETTING = "review/inspector_width"

#: The desk column's narrowest and widest, in pixels.
MIN_WIDTH, MAX_WIDTH = 280, 640

#: ``fn(ctx, leaf) -> {tab: widget}``: a page's first-page widget for each tab
#: it has one for. Registered once, at import, by the module that knows how to
#: find them (:func:`add_root_finder`).
RootFinder = Callable[[Any, str], dict]
_root_finders: list[RootFinder] = []


#: ``{page: (text, when)}``: what a page's empty Detail tab says, and ``when(ctx)`` for whether a click on the page as it
#: stands would fill the tab (``None``: always). Declared by the module that builds the page (:func:`set_detail_hint`).
_detail_hints: dict[str, tuple[str | Callable[[Any], str], Callable[[Any], bool] | None]] = {}

#: The dynamic property that marks the hint's label.
_HINT_PROPERTY = "detailHint"


def set_detail_hint(leaf: str, text: str | Callable[[Any], str], *, when: Callable[[Any], bool] | None = None) -> None:
    """Page *leaf* (the name :func:`current_leaf` returns) says *text* on its Detail tab while nothing is picked there.
    *text* may be ``text(ctx)``, for a page whose way of filling the tab differs between datasets. *when* withholds it
    while a click on the page would not fill the tab: the page then has no Detail tab to offer. A page whose answer
    changes calls :func:`sync_hint`."""
    _detail_hints[leaf] = (text, when)


def hint_for(ctx, leaf: str) -> str | None:
    """What page *leaf*'s empty Detail tab says now; ``None`` when it has nothing to say."""
    text, when = _detail_hints.get(leaf, (None, None))
    if text is None or not (when is None or when(ctx)):
        return None
    return text(ctx) if callable(text) else text


def _is_hint(widget: QWidget | None) -> bool:
    return widget is not None and bool(widget.property(_HINT_PROPERTY))


def add_root_finder(fn: RootFinder) -> None:
    if fn not in _root_finders:
        _root_finders.append(fn)


#: ``fn(ctx) -> band | None``: the band of the page on screen whose fixed buttons sit above the inspector while it is
#: open at a desk, and the predicate naming those buttons (``band_fixed_actions`` registers both at import).
_page_actions: tuple[Callable[[Any], Any], Callable[[QWidget], bool]] | None = None


def set_page_actions(find: Callable[[Any], Any], lend: Callable[[QWidget], bool]) -> None:
    global _page_actions
    _page_actions = (find, lend)


#: ``fn(ctx)``, called whenever what the inspector shows may have changed — opened, closed, another tab, another
#: page (``band_fixed_actions`` registers the tab groups' refresh).
_listeners: list[Callable[[Any], None]] = []


def add_listener(fn: Callable[[Any], None]) -> None:
    if fn not in _listeners:
        _listeners.append(fn)


def _notify(ctx) -> None:
    for fn in list(_listeners):
        try:
            fn(ctx)
        except RuntimeError:
            swallowed()  # a group torn down with its page meanwhile


class InspectorHost(QObject):
    """A window's inspector, the desk column it docks in, and which page it
    is serving."""

    def __init__(self, ctx) -> None:
        super().__init__(ctx.window)
        self._ctx = ctx
        self.inspector = Inspector()
        self.inspector.setTabs(list(TABS))
        # The inspector is a widget no parent owns, so its connections outlive the window unless they name the context weakly.
        self.inspector.closeRequested.connect(weak_ctx_slot(ctx, close))
        self.inspector.tabChanged.connect(weak_ctx_slot(ctx, lambda live, _key: _notify(live)))
        self.inspector.tabWidgetChanged.connect(weak_ctx_slot(ctx, lambda live, _key: _settle_notes(host(live))))
        #: The leaf the inspector was last filled from.
        self.leaf = ""
        #: Whether the user wants the desk column open: it closes itself on a
        #: page with nothing to show and returns on the next page that has. A
        #: window starts with it wanted, so the column opens on the first page
        #: that has anything for it, on its Data tab (:func:`sync`); closing it
        #: keeps it closed until one of its tabs is opened again.
        self.wanted = True
        self.dock = None
        #: The phone's Controls sheet, as the shell registered it.
        self.phone = None
        #: The band whose fixed buttons the inspector holds above itself (``_sync_page_actions``), or ``None``.
        self.lent_band = None
        #: Re-levels the cap with the lent band whenever the band is resized (``_sync_page_actions``).
        self.relevel = None
        #: The label an empty Detail tab shows its page's hint in (``_settle_hint``), made on first use.
        self.hint: QLabel | None = None
        #: ``{page: (weakref of the widget on its Detail tab, fill)}``: what :func:`show_detail` was last given there.
        self.picks: dict[str, tuple[weakref.ref, bool]] = {}
        ctx.bus.dataset_loaded.connect(self._forget_picks)
        ctx.bus.focused_cell_changed.connect(self._focus_moved)   # a pick may be current no more, or again
        self._listener = self._on_layout
        phone_layout.add_listener(self._listener)
        self.destroyed.connect(lambda *_: phone_layout.remove_listener(self._listener))

    def _forget_picks(self, *_args) -> None:
        """Another dataset: nothing picked in the last one is kept, on show or not."""
        self.picks.clear()
        self.inspector.setTabWidget("detail", None)
        _settle_hint(self._ctx, self)
        _notify(self._ctx)

    def _focus_moved(self, *_args) -> None:
        _follow_pick(self)
        _notify(self._ctx)

    def _on_layout(self, _on: bool) -> None:
        """The layout switched: everything lent goes home before the rescale
        pass walks the widgets, and the desk column leaves the splitter."""
        try:
            _return_page_actions(self)
            self.inspector.giveBackAll()
            self.leaf = ""
            if self.dock is not None and self.dock.isOpen():
                self.dock.closeNow()
        except RuntimeError:
            phone_layout.remove_listener(self._listener)   # the window went first

    # ── the desk column ──────────────────────────────────────────────────
    def desk_dock(self) -> DockedPanel | None:
        if self.dock is not None and shiboken6.isValid(self.dock):
            return self.dock
        split = getattr(self._ctx.window, "_h_pane", None)
        if split is None:
            return None
        self.dock = DockedPanel(split, self._desk_width, side="right", resizable=True,
                                min_width=MIN_WIDTH, max_width=MAX_WIDTH)
        # Its look is the window's (``ui/shell_frame``): in window style W1 the inspector is a panel of its own.
        self.dock.setObjectName("InspectorDock")
        self.dock.widthChanged.connect(self._remember_width)
        return self.dock

    def _desk_width(self) -> int:
        try:
            saved = int(_settings.app_settings().value(WIDTH_SETTING, 0) or 0)
        except (TypeError, ValueError):
            saved = 0
        return max(MIN_WIDTH, min(MAX_WIDTH, saved or theme.Metrics.dock_w))

    def _remember_width(self, width: int) -> None:
        _settings.app_settings().setValue(WIDTH_SETTING, int(width))


def host(ctx) -> InspectorHost:
    """The window's inspector host, built on first use."""
    if ctx.widgets.has(KEY):
        return ctx.widgets.get(KEY)
    return ctx.widgets.register(KEY, InspectorHost(ctx))


def inspector(ctx) -> Inspector:
    return host(ctx).inspector


def set_phone_host(ctx, phone) -> None:
    """Register the phone's Controls sheet: an object with ``open_inspector()``,
    ``close_inspector()`` and ``inspector_is_open()``. The shell calls this."""
    host(ctx).phone = phone


def _on_phone(h: InspectorHost) -> bool:
    return h.phone is not None and phone_layout.is_on()


def is_open(ctx) -> bool:
    if not ctx.widgets.has(KEY):
        return False
    h = host(ctx)
    if _on_phone(h):
        return bool(h.phone.inspector_is_open())
    return h.dock is not None and shiboken6.isValid(h.dock) and h.dock.isOpen()


# ── which page ───────────────────────────────────────────────────────────────

def current_leaf(ctx) -> str:
    from review.core.tab_controller import current_centre_tab
    return current_centre_tab(ctx)


def serve_widget(ctx, widget: QWidget | None) -> None:
    """Make the page *widget* belongs to the one the inspector serves.

    Outside Split View there is one page and nothing to do. In Split View a
    press on a button does not move the focus (a button is not pane content),
    so the pane the pressed control sits in is focused here, before its page is
    pushed."""
    if widget is None or not ctx.runtime.split.active:
        return
    from review.core import split_view
    top = split_view._resolve_focused_pane(ctx, widget)
    if top:
        split_view.focus_split(ctx, top)


def _page_of(ctx, anchor: QWidget | None) -> str | None:
    """The page *anchor* is on: the page on screen, or in Split View its pane's; ``None`` when it is not on screen."""
    if anchor is None:
        return current_leaf(ctx)
    if not anchor.isVisible():
        return None
    if ctx.runtime.split.active:
        from review.core import split_view, tab_controller
        top = split_view._resolve_focused_pane(ctx, anchor)
        if top:
            return tab_controller._resolve_leaf(ctx, top)
    return current_leaf(ctx)


def serves(ctx, anchor: QWidget | None) -> bool:
    """Whether *anchor* is on screen, on the page the inspector serves (not the unfocused pane's of Split View)."""
    return _page_of(ctx, anchor) == current_leaf(ctx)


def pick_beside(ctx, anchor: QWidget | None) -> QWidget | None:
    """The pick remembered for the page *anchor* is on; ``None`` when that page has none or is not on screen."""
    page = _page_of(ctx, anchor)
    return remembered_pick(ctx, page) if page is not None else None


def _fill_roots(ctx, h: InspectorHost) -> None:
    """Give the inspector the first pages of the page on screen."""
    leaf = current_leaf(ctx)
    insp = h.inspector
    if leaf != h.leaf:
        if not _on_phone(h):
            _return_page_actions(h)       # the last page's band, as the Data tab, goes home before the tabs are emptied
        insp.popToRoot()
        for key, _t in TABS:
            if key != "data" or not _on_phone(h):
                insp.setTabWidget(key, None)
        h.leaf = leaf
    if picked_detail(ctx) is None:          # a hint counts as empty
        _lend_pick(h, leaf)               # also on the same page, once the inspector was closed and gave everything back
    insp.setTitle(leaf)
    for finder in list(_root_finders):
        try:
            found = finder(ctx, leaf) or {}
        except RuntimeError:
            swallowed()  # a page torn down while it was asked
            continue
        for key, page in found.items():
            # A finder gives a widget, or ``(widget, fill)`` for one that scrolls itself and takes the tab's height, or
            # ``(widget, fill, large)`` for one that also asks the host for its full height (a long column of settings).
            widget, fill, large = (*page, False)[:3] if isinstance(page, tuple) else (page, False, False)
            if widget is not None and insp.tabWidget(key) is None:
                insp.setTabWidget(key, widget, fill=fill, large=large)
    _settle_hint(ctx, h)


def picked_detail(ctx) -> QWidget | None:
    """What the Detail tab holds that was picked: ``None`` when it is empty or shows its page's hint."""
    if not ctx.widgets.has(KEY):
        return None
    widget = inspector(ctx).tabWidget("detail")
    return None if _is_hint(widget) else widget


def _is_current(widget: QWidget) -> bool:
    """Whether *widget* still shows what its page marks (``pick_is_current()``, which a widget may define)."""
    current = getattr(widget, "pick_is_current", None)
    return current is None or bool(current())


def _settle_notes(h: InspectorHost) -> None:
    """The lines above the Data and Detail tabs' first pages. A phone's sheet has no room for them."""
    at_desk = not _on_phone(h)
    h.inspector.setTabNote("data", DATA_NOTE if at_desk else "")
    picked = picked_detail(h._ctx)
    says = picked.property(DETAIL_NOTE_PROPERTY) if picked is not None else NO_LINE
    line = DETAIL_NOTE if says != h.leaf else f"{DETAIL_NOTE} {FIGURE_UNCHANGED_NOTE}"
    h.inspector.setTabNote("detail", line if at_desk and says != NO_LINE else "")


def _settle_hint(ctx, h: InspectorHost) -> None:
    """Put the served page's hint on an empty Detail tab, and take off one that no longer applies. On a page that declared
    a hint, a pick its page marks no more counts as empty (it is still remembered)."""
    shown = h.inspector.tabWidget("detail")
    if shown is not None and not _is_hint(shown) and (h.leaf not in _detail_hints or _is_current(shown)):
        return
    text = hint_for(ctx, h.leaf)          # "" while the inspector is filled from no page: no hint
    if text is None:
        h.inspector.setTabWidget("detail", None)
        return
    if h.hint is None or not shiboken6.isValid(h.hint):
        h.hint = QLabel(ctx.window)
        h.hint.hide()
        h.hint.setWordWrap(True)
        h.hint.setProperty("textRole", "help")
        h.hint.setProperty(_HINT_PROPERTY, True)
    h.hint.setText(text)
    h.inspector.setTabWidget("detail", h.hint)


def _follow_pick(h: InspectorHost) -> None:
    """What the served page marks may have changed: a pick marked no more gives way to the hint, and the page's pick that
    is current again replaces it."""
    _settle_hint(h._ctx, h)
    if h.leaf and picked_detail(h._ctx) is None and (is_open(h._ctx) or _is_hint(h.inspector.tabWidget("detail"))):
        _lend_pick(h, h.leaf)


def _usable(insp: Inspector, key: str | None) -> bool:
    """Whether tab *key* has something of the page's own: a Detail tab holding only the hint has not."""
    return bool(key) and insp.isTabEnabled(key) and not (key == "detail" and _is_hint(insp.tabWidget(key)))


def sync_hint(ctx) -> None:
    """A page's answer to :func:`set_detail_hint`'s *when* may have changed, what it marks may have, or it declared its
    hint only now: bring the Detail tab and the tab groups up to date."""
    has = getattr(getattr(ctx, "widgets", None), "has", None)
    if has is None:
        return      # no window's widgets, so no inspector: a page's handler driven on its own
    if has(KEY):
        _follow_pick(host(ctx))
    _notify(ctx)


def _picked(h: InspectorHost, leaf: str) -> tuple[QWidget | None, bool]:
    """``(widget, fill)`` remembered for page *leaf*; no widget when there is none, it no longer exists, or it says that what
    it shows is not what its page marks (``pick_is_current()``, which a widget may define)."""
    ref, filled = h.picks.get(leaf, (None, False))
    widget = ref() if ref is not None else None
    if widget is None or not shiboken6.isValid(widget):
        return None, filled
    return (widget if _is_current(widget) else None), filled


def _lend_pick(h: InspectorHost, leaf: str) -> None:
    """Put what was picked on page *leaf* back on the Detail tab, if its widget still exists."""
    widget, filled = _picked(h, leaf)
    if widget is not None:
        h.inspector.setTabWidget("detail", widget, fill=filled)


def _drop_picks_of(h: InspectorHost, widget: QWidget) -> None:
    for leaf in [leaf for leaf, (ref, _fill) in h.picks.items() if ref() is widget]:
        del h.picks[leaf]


def _record_pick(h: InspectorHost, leaf: str, widget: QWidget, fill: bool) -> None:
    """*widget* is page *leaf*'s pick, and no other page's: one widget shows one thing (the Cell Inspector's card is one
    for the window, so a page that had it would get back another page's cell)."""
    _drop_picks_of(h, widget)
    h.picks[leaf] = (weakref.ref(widget), fill)


def remembered_pick(ctx, leaf: str) -> QWidget | None:
    """The widget page *leaf* gets back on its Detail tab, or ``None``."""
    return _picked(host(ctx), leaf)[0] if ctx.widgets.has(KEY) else None


def file_detail(ctx, leaf: str, widget: QWidget) -> None:
    """Make *widget* page *leaf*'s pick, for an owner whose page is off screen. It goes on the Detail tab now only when the
    inspector is still filled from *leaf* (the whole Review pane is hidden, and no page change will follow its return)."""
    h = host(ctx)
    _record_pick(h, leaf, widget, False)
    if h.leaf == leaf:
        h.inspector.setTabWidget("detail", widget)
    _notify(ctx)


def forget_page(ctx, leaf: str) -> None:
    """Page *leaf* keeps no pick: what it held is out of date (:func:`clear_detail` is about the page on screen)."""
    if ctx.widgets.has(KEY):
        host(ctx).picks.pop(leaf, None)


def fill(ctx) -> None:
    """Fill the inspector from the page on screen. The phone's Controls sheet
    calls this as it opens, after lending the page's band as the Data tab."""
    _fill_roots(ctx, host(ctx))


def sync(ctx) -> None:
    """Follow a page change: give the last page its widgets back, and — while
    the inspector is open, or wanted at the desk — fill it from the new one."""
    if not ctx.widgets.has(KEY) and phone_layout.is_on():
        _notify(ctx)                      # no inspector yet: the page's group still learns what its page has
        return
    h = host(ctx)                         # at the desk a window's inspector starts wanted, so it is made here
    leaf = current_leaf(ctx)
    if leaf == h.leaf:
        _notify(ctx)                      # its Detail may have been filled while no page was on screen (``file_detail``)
        return
    if _on_phone(h):
        # The shell lends the band and closes its sheet on a page change; the
        # pages and roots pushed here go back before it does.
        h.inspector.popToRoot()
        for key, _t in TABS:
            if key != "data":
                h.inspector.setTabWidget(key, None)
        h.leaf = ""
        if is_open(ctx):
            # The sheet stays up (a docked column does): the shell fills it only when it opens it, and it does not open it
            # again for a page that shares the last one's band (the Plotting pages).
            _fill_roots(ctx, h)
        return
    # The tab the user was on, read before the last page's band (the Data tab) goes home and takes the tab with it.
    was_on = h.inspector.currentTab() if is_open(ctx) else None
    # The last page's buttons go home first: lent, they sit in the inspector, where they read as the page on screen's
    # to every finder that asks whether a button is current — the Appearance tab filled from the last page's style.
    _return_page_actions(h)
    if not (is_open(ctx) or h.wanted):
        h.inspector.giveBackAll()
        h.leaf = ""
        return
    _fill_roots(ctx, h)
    _sync_page_actions(h)
    if _first_usable(h.inspector) is None and not _has_data_band(h):
        _close_desk(h)                    # nothing to show here; ``wanted`` holds
        # Not yet, perhaps: a section built on its first visit has no band when this runs, so the page is not marked
        # as served, and its band asks again once it is on screen (``retry``).
        h.leaf = ""
    elif h.wanted and not is_open(ctx):
        _open_desk(h)                     # which lends the page's band as the Data tab, the first tab
        h.inspector.showTab(_first_usable(h.inspector))
    elif _usable(h.inspector, was_on):
        h.inspector.showTab(was_on)
    elif not _usable(h.inspector, h.inspector.currentTab()) and _first_usable(h.inspector):
        h.inspector.showTab(_first_usable(h.inspector))
    _notify(ctx)


def retry(ctx) -> None:
    """Fill and open the inspector the user left open, for a page whose band has only now come on screen.

    ``sync`` runs as the page changes, which on a section's first visit is before the section is built: it finds no
    tab, closes the inspector and leaves ``wanted`` set. The band's tab group calls this when it is shown, so the
    inspector the user left open opens on this page too, as it does on a page already built."""
    if ctx is None or (not ctx.widgets.has(KEY) and phone_layout.is_on()):
        return
    sync_hint(ctx)                          # a page built on this visit has declared its hint only now
    h = host(ctx)
    if _on_phone(h) or not h.wanted or is_open(ctx):
        return
    sync(ctx)


#: The control that pushed each page (``push``'s *anchor*), so a mode change can tell the modes' pages apart.
#: Both ends are weak. A page is the key and its anchor the value, and the anchor's own panel reaches the page it
#: opens (and the window's context behind it); a strong value would hold its key for ever, so every page ever pushed
#: kept its context, event bus and widget wrappers alive for the whole session.
_pushed_by: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def page_mode_changed(ctx) -> None:
    """The page on screen changed mode without changing page — Scatter between one point per cell and one per
    well, each with its own controls and figure. Refill the inspector as a page change would: kept, it held the
    other mode's pages, and its Appearance tab edited a figure not on screen (#1385 review row C1)."""
    if not ctx.widgets.has(KEY):
        _notify(ctx)
        return
    h = host(ctx)
    insp = h.inspector
    h.picks.pop(current_leaf(ctx), None)          # the pick was the other mode's
    was_on = insp.currentTab() if is_open(ctx) else None
    # Appearance is the figure's own and Detail the thing picked on it, so both are the mode's and are replaced.
    # The Data tab stays where the user is: the mode is chosen on it (Points), from a row the modes share.
    if not _on_phone(h):
        _return_page_actions(h)
    for key in ("appearance", "detail"):
        insp.popToRoot(key)
        insp.setTabWidget(key, None)
    # A Data page pushed by the other mode's control goes too, wherever it is in the stack (#1385 review row G1: Back
    # from Points landed on the Cells Timepoints page in One-per-well mode, editing a plot not on screen). A page
    # pushed from a control the modes share — Points itself — stays.
    from review.core import inspector_panels

    def _other_mode_s(widget) -> bool:
        ref = _pushed_by.get(widget)
        anchor = ref() if ref is not None else None
        return anchor is not None and shiboken6.isValid(anchor) and not inspector_panels._is_current(
            ctx, anchor, hidden_ok=True)
    insp.dropPages("data", _other_mode_s)
    _fill_roots(ctx, h)
    if not _on_phone(h):
        _sync_page_actions(h)
        if was_on == "data" and insp.isTabEnabled("data"):
            insp.showTab("data")          # sending the band home and lending it again moved the user off it
        elif is_open(ctx) and insp.depth() == 0 and not _usable(insp, insp.currentTab()):
            first = _first_usable(insp)
            if first is None:
                _close_desk(h)
            else:
                insp.showTab(first)
    _notify(ctx)


def _first_usable(insp: Inspector) -> str | None:
    """The first tab with something of the page's own, or ``None``."""
    return next((k for k, _t in insp.tabs() if _usable(insp, k)), None)


def _data_band(h: InspectorHost) -> ControlBand | None:
    """The page on screen's band, when it can be the Data tab at the desk (``desk_data_band``); else ``None``."""
    if _page_actions is None or _on_phone(h):
        return None
    band = h.lent_band if desk_data_band.is_held(h.lent_band) else _page_actions[0](h._ctx)
    return band if desk_data_band.is_held(band) or desk_data_band.can_hold(band) else None


def _has_data_band(h: InspectorHost) -> bool:
    return _data_band(h) is not None


def has_data_band(ctx) -> bool:
    """Whether the page on screen's controls band is, or opening the inspector at the desk makes it, the Data tab."""
    return ctx is not None and ctx.widgets.has(KEY) and _has_data_band(host(ctx))


# ── opening and closing ──────────────────────────────────────────────────────

def _open_desk(h: InspectorHost) -> bool:
    dock = h.desk_dock()
    if dock is None:
        return False
    if h.inspector.parentWidget() is not dock:
        dock.setContentWidget(h.inspector)     # first use, or back from the phone's sheet
    h.inspector.show()
    dock.open()
    _sync_page_actions(h)
    _notify(h._ctx)
    return True


def _close_desk(h: InspectorHost) -> None:
    _return_page_actions(h)
    if h.dock is not None and shiboken6.isValid(h.dock) and h.dock.isOpen():
        h.dock.close()
    _notify(h._ctx)


# ── the page's fixed buttons, above the inspector ───────────────────────────

def _return_page_actions(h: InspectorHost) -> None:
    """Give the band whose buttons the inspector holds its buttons back."""
    band, h.lent_band = h.lent_band, None
    relevel, h.relevel = h.relevel, None
    if relevel is not None and band is not None and shiboken6.isValid(band):
        try:
            band.resized.disconnect(relevel)
        except (RuntimeError, TypeError):
            pass  # the band never said it was resized: nothing to undo
    if band is not None and shiboken6.isValid(band):
        desk_data_band.release(h.inspector, band, phone=_on_phone(h))   # its controls back in the row, before its buttons
    held = h.inspector.takeHeaderActions()
    if band is not None and shiboken6.isValid(band):
        band.reclaimActions()
    elif held:
        for w in held:                        # their band went with its page: they go with it
            w.setParent(None)
            w.deleteLater()


def _sync_page_actions(h: InspectorHost) -> None:
    """While the inspector is open at a desk, hold the page on screen's tab group (Data · Appearance · Detail · Share) above it: it
    stands beside the page, they are the buttons that open it, and the page's row gets their width. Anywhere else —
    closed, in phone layout, on a page with no band — they are in their row."""
    if _page_actions is None:
        return
    find, lend = _page_actions
    open_at_desk = (not _on_phone(h) and h.dock is not None and shiboken6.isValid(h.dock) and h.dock.isOpen())
    band = find(h._ctx) if open_at_desk else None
    if band is h.lent_band:
        return
    _return_page_actions(h)
    if band is not None:
        # Level with the controls beside them: where the first of them stood in the row, measured before it leaves.
        anchor = next((w for w in band.actions() if lend(w) and not w.isHidden()), None)
        band.lendActions(lend, h.inspector.setHeaderActions)
        h.lent_band = band
        # And the rest of the band is the Data tab: its controls read down as a form, the row hidden meanwhile.
        desk_data_band.hold(h.inspector, band)
        if anchor is not None:
            _level_page_actions(h, anchor)
            QTimer.singleShot(0, lambda: _level_page_actions(h, anchor))   # once the column has its geometry
            # And whenever the band changes height: it wraps to more rows as the page narrows, and a cap fixed at
            # the height it opened with stopped short of the band's foot (#1385 review row C3).
            resized = getattr(band, "resized", None)
            if resized is not None:
                h.relevel = lambda: _level_page_actions(h, anchor)
                resized.connect(h.relevel)


def _level_page_actions(h: InspectorHost, anchor: QWidget) -> None:
    """Line the inspector's header and cap up with the page: the header as tall as the space above the band, the
    cap as tall as the band, the group as far down it as the band's controls."""
    band = h.lent_band
    if band is None or not (shiboken6.isValid(band) and shiboken6.isValid(h.inspector)):
        return
    win = h.inspector.window()
    band_top = band.mapTo(win, QPoint(0, 0)).y()
    header = band_top - h.inspector.mapTo(win, QPoint(0, 0)).y()
    if desk_data_band.is_held(band):
        # The band is the Data tab and hidden on its page, so there is no row to stand level with: the cap holds the
        # group alone, as tall as one row of the band without its caption line. The band's height would be the
        # height it had wrapped to before it left — two or three rows of empty cap above the Data tab.
        pad = theme.Spacing.sm
        h.inspector.setCapGeometry(header, ControlBand.ROW_H + 2 * pad, pad)
        return
    h.inspector.setCapGeometry(header, band.height(), band.actionsTop())


def _open_host(ctx, h: InspectorHost) -> bool:
    if _on_phone(h):
        return bool(h.phone.open_inspector())
    return _open_desk(h)


def open_tab(ctx, tab: str | None = None, *, anchor: QWidget | None = None) -> bool:
    """Open the inspector on *tab*'s first page (the first tab it can show
    when ``None``). ``False`` when the page has nothing for that tab."""
    serve_widget(ctx, anchor)
    h = host(ctx)
    _fill_roots(ctx, h)
    insp = h.inspector
    band_is_data = _has_data_band(h)      # opening at the desk lends it as the Data tab
    tab = tab or (insp.currentTab() if insp.isTabEnabled(insp.currentTab() or "") else None) \
        or ("data" if band_is_data else _first_usable(insp))
    if tab is None or not (insp.isTabEnabled(tab) or (tab == "data" and band_is_data)):
        return False
    if not _open_host(ctx, h):
        return False
    h.wanted = True
    insp.popToRoot(tab)
    insp.showTab(tab)
    return True


def open_tab_with(ctx, tab: str, widget: QWidget, *, fill: bool = False,
                  anchor: QWidget | None = None, large: bool = False) -> bool:
    """Open the inspector on *tab* with *widget* as that tab's first page —
    for a tab whose content is built on demand (the Style panel of the figure
    whose button was pressed). *large* asks the host for its full height
    (``Inspector.setTabWidget``)."""
    serve_widget(ctx, anchor)
    h = host(ctx)
    _fill_roots(ctx, h)
    insp = h.inspector
    if insp.tabWidget(tab) is not widget:
        insp.setTabWidget(tab, None)
        insp.setTabWidget(tab, widget, fill=fill, large=large)
    if not _open_host(ctx, h):
        return False
    h.wanted = True
    insp.popToRoot(tab)
    insp.showTab(tab)
    return True


def shows_root(ctx, tab: str, widget: QWidget) -> bool:
    """Whether the inspector is open on *tab*'s first page and it is *widget*."""
    if not is_open(ctx):
        return False
    insp = inspector(ctx)
    return insp.currentTab() == tab and insp.depth() == 0 and insp.tabWidget(tab) is widget


def toggle_tab(ctx, tab: str, *, anchor: QWidget | None = None) -> bool:
    """A segment of the band's tab group: open on *tab*, or close when the
    inspector already shows that tab's first page. Returns whether it is open."""
    if is_open(ctx):
        insp = inspector(ctx)
        if insp.currentTab() == tab and insp.depth() == 0 and host(ctx).leaf == current_leaf(ctx):
            close(ctx)
            return False
    return open_tab(ctx, tab, anchor=anchor)


def push(ctx, key: str, title: str, widget: QWidget, *, tab: str = "appearance",
         large: bool = False, anchor: QWidget | None = None, owned: bool = False) -> bool:
    """Show *widget* as a page of the inspector, opening it if it is closed.

    *anchor* is the control that was pressed; in Split View its pane becomes
    the one served. Pushing the page already on show closes it again when it
    is the only thing the inspector was opened for, so a band's value button
    works as a toggle. *owned*: *widget* was built for the inspector, which
    deletes it when it leaves (``Inspector.pushPage``)."""
    serve_widget(ctx, anchor)
    h = host(ctx)
    _fill_roots(ctx, h)
    insp = h.inspector
    if not _open_host(ctx, h):
        return False
    h.wanted = True
    insp.pushPage(key, title, widget, tab=tab, large=large, owned=owned)
    if anchor is not None:
        _pushed_by[widget] = weakref.ref(anchor)
    return True


def is_showing(ctx, widget: QWidget) -> bool:
    """Whether *widget* is the page on show in an open inspector."""
    return is_open(ctx) and inspector(ctx).currentWidget() is widget


def pop(ctx) -> None:
    if ctx.widgets.has(KEY):
        inspector(ctx).popPage()


def close(ctx) -> None:
    """Close the inspector and give back everything it was lent."""
    if not ctx.widgets.has(KEY):
        return
    h = host(ctx)
    h.wanted = False
    if _on_phone(h):
        h.phone.close_inspector()
        return
    # The band, as the Data tab, goes home before the page it is laid out in is deleted. ``_close_desk`` below would
    # release it too, and in time, because the inspector deletes an owned page with ``deleteLater``; this keeps the
    # order from resting on that.
    _return_page_actions(h)
    h.inspector.giveBackAll()
    h.leaf = ""
    _close_desk(h)


def show_detail(ctx, widget: QWidget, title: str, *, anchor: QWidget | None = None,
                fill: bool = False, reveal: bool = True) -> bool:
    """Show *widget* on the Detail tab — the one thing just picked. Picking
    another calls this again with the same widget, updated by its owner.

    *fill* gives the widget the tab's whole height (a figure, which has no
    height of its own to ask for). With *reveal* false the widget becomes the
    Detail tab's without the inspector being opened or brought to that tab:
    for an owner redrawing the thing already picked, which must not re-open an
    inspector the user closed."""
    if not reveal and not serves(ctx, anchor):
        # A redraw of a page no longer on screen — a worker's crops arriving after the user moved on — leaves the
        # Detail tab to the page that is (#1385 review row A3: it took over another page's Detail). One of Split View's
        # other pane is kept for that pane, whose turn comes when the user focuses it.
        page = _page_of(ctx, anchor)
        if page is not None:
            _record_pick(host(ctx), page, widget, fill)
        return False
    serve_widget(ctx, anchor)             # not revealing, the pane is the focused one already
    h = host(ctx)
    _fill_roots(ctx, h)
    insp = h.inspector
    insp.setTabWidget("detail", widget, fill=fill)
    _record_pick(h, h.leaf, widget, fill)
    _notify(ctx)                          # the Detail tab has something now
    if not reveal:
        return insp.tabWidget("detail") is widget
    if not _open_host(ctx, h):
        return False
    h.wanted = True
    insp.popToRoot("detail")
    insp.showTab("detail")
    return True


def clear_detail(ctx) -> None:
    """Nothing is picked any more: the Detail tab empties (to its page's hint, or disabled), and the page on screen
    keeps no pick."""
    if not ctx.widgets.has(KEY):
        return
    host(ctx).picks.pop(current_leaf(ctx), None)
    if _is_hint(inspector(ctx).tabWidget("detail")):
        return                              # nothing was on the tab to clear
    _empty_detail(ctx)


def _empty_detail(ctx) -> None:
    insp = inspector(ctx)
    was_on = insp.currentTab() == "detail"
    insp.setTabWidget("detail", None)      # the inspector moves a user on it to another tab
    if was_on and is_open(ctx) and _first_usable(insp) is None:
        close(ctx)
    else:
        _settle_hint(ctx, host(ctx))
    _notify(ctx)


def forget_detail(ctx, widget: QWidget) -> None:
    """*widget* holds no pick any more: no page gets it back, and the Detail tab empties if it is showing it. For a pick
    dropped while its page may be off screen (:func:`clear_detail` is about the page on screen only)."""
    if not ctx.widgets.has(KEY):
        return
    h = host(ctx)
    _drop_picks_of(h, widget)
    if h.inspector.tabWidget("detail") is widget:
        _empty_detail(ctx)


def sync_soon(ctx) -> None:
    """:func:`sync` once the tab change that called this has finished."""
    QTimer.singleShot(0, lambda: _sync_if_alive(ctx))


def _sync_if_alive(ctx) -> None:
    try:
        if shiboken6.isValid(ctx.window):
            sync(ctx)
    except RuntimeError:
        swallowed()  # the window went before the queued sync ran
