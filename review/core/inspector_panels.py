"""A page's panels of live options, shown as pages of the inspector.

A page used to keep its less-used options in a *popover*: a button that dropped
a floating panel over the plot. A popover covers what it adjusts, closes when
anything else is clicked, and — in phone layout, where the button already sat
inside the Controls sheet — opened one surface on top of another.

:func:`make_popover_button` keeps the shape every page builds against — it
returns ``(button, content, content_layout)`` and the page fills
``content_layout`` with live controls — and changes what the button *does*:
pressing it shows ``content`` in the window's one inspector
(``review.core.inspector_service``). A panel is one of three kinds:

* **the root of a tab** (``root=True``): the page's one panel of display
  options, the top of the inspector's Appearance tab (``appearance_tab`` puts
  it above the figure's style, one page). Its button is no button of the
  band's row: the band's tab group opens the tab (``band_fixed_actions``), and
  the button is kept out of sight as the handle the tab is found by.
* **a Data panel** (``tab="data"``): a sub-option of what is plotted — Fold
  change, Fit, Colour & split. Its button stays in the band and reads its
  current value, ``Fold change: vs DMSO ›``; pressing it shows the panel as a
  page, and pressing it again leaves the page. On the desk band it is a band
  button; in the phone's Controls sheet, whose Data tab is the band laid out as
  a form (``widgets.control_band_form``), it is the design's list row — its
  title in the label column, its value on the right in the secondary ink, then
  ›, no button face, and the whole row pressable.
* **an Appearance panel** that is not the root (``tab="appearance"``): a row on the
  Appearance tab — Brightness, Colours — which the page adds to its root panel's
  layout rather than to the band, shaped by :func:`as_display_row` as a list row
  (``widgets.list_row``): title, value, ›, a hairline under it.
* **a Data page** (:func:`make_data_page`): a page's settings that change its
  numbers, kept off a band that holds only what is plotted. At the desk the
  page *is* the inspector's Data tab, with no button on the band; on a phone,
  where the Controls sheet's Data tab is the band itself, it is a row of the
  band that the phone alone shows (Nanowells' reads ``Subset, baseline & more ›``), opening the page.

``content`` is built hidden, parented to its button and in no layout; the
inspector borrows it and gives it back there.

What a panel knows about itself is on the button as Qt properties
(``widgets.control_band_form.PANEL_PROPERTY``), so the band's form can lay a
panel out as a row without importing this module; everything else is in a
weakly-keyed record here.
"""

from __future__ import annotations

from ui import buttons
from ui import theme

import weakref
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget

from core.safe import swallowed
from review.core import inspector_service
from widgets.control_band import band_of
from widgets.list_row import literal_ampersands
from widgets import summary_button
from widgets.control_band_form import PANEL_PROPERTY, PANEL_ROOT, PANEL_ROW, ROLE_PROPERTY

#: What ends a button that opens a page. Not a menu arrow: the button has no
#: menu, and Qt draws no indicator on it (CLAUDE.md §7.12).
CHEVRON = "›"


@dataclass
class Panel:
    """One panel: its button, its content, and where it goes."""

    content: QWidget
    tab: str
    root: bool
    title: str
    summary: Callable[[], str] | None
    large: bool
    ctx: Any
    #: Called just before the panel is shown, in order: a panel whose options
    #: depend on what was defined since it was built refreshes itself here.
    on_open: list[Callable[[], None]] = field(default_factory=list)
    #: Called when the panel stops being shown — its page was left, the
    #: inspector closed or the page changed: a panel that puts off an
    #: expensive update while it is being edited runs it here.
    on_close: list[Callable[[], None]] = field(default_factory=list)
    shown: bool = False
    #: A Data page (:func:`make_data_page`): the Data tab's root at the desk, a
    #: row of the band on a phone, whose button the desk never shows.
    desk_root: bool = False
    #: A spec panel (:func:`make_spec_panel`): fills a fresh content widget each time the panel is shown, which the
    #: inspector owns and deletes on leave. ``content`` is then the one on show, or the last one built.
    build: Callable[[QWidget, QVBoxLayout], None] | None = None


#: Every live panel button. A set of weak references and nothing else: a
#: panel's record names its context, and the context reaches its buttons
#: through the widget registry, so a module-level *mapping* from button to
#: record is a chain from this module to the window that no closed window ever
#: breaks (measured: three ``test_a_closed_review_app_is_freed`` failures,
#: about 31 MB a window). The record lives on the button instead, where it is
#: an ordinary cycle the collector frees with the window.
_buttons: weakref.WeakSet = weakref.WeakSet()
#: Windows whose inspector already re-reads the panels' values on a page change.
_watched: weakref.WeakSet = weakref.WeakSet()

#: The attribute a button carries its :class:`Panel` in.
_RECORD = "_aw_inspector_panel"

#: ``{page title: (ctx) -> mode}`` for a page whose band has a slot per mode (``"<title>/<mode>"``): the mode the
#: page is in, read from its state. Which mode's controls are current cannot be read off the band, because the
#: inspector is filled before the band shows the page's slot and, on Scatter, while neither mode's is shown
#: (#1385 review row C2: Scatter in One-per-well mode showed the Cells page's Appearance).
_page_modes: dict[str, Callable[[Any], str | None]] = {}


def set_page_mode(title: str, mode_of: Callable[[Any], str | None]) -> None:
    """Declare how page *title* says which of its mode slots is current."""
    _page_modes[title] = mode_of


def _items() -> list:
    """``(button, panel)`` for every live panel button."""
    out = []
    for button in list(_buttons):
        if shiboken6.isValid(button):
            panel = getattr(button, _RECORD, None)
            if panel is not None:
                out.append((button, panel))
    return out


def clean_title(text: str) -> str:
    """``"Fold change"`` for the ``"Fold change ▾"`` a call site still writes."""
    return str(text).replace("▾", "").replace(CHEVRON, "").strip()


def short(text: str, limit: int = 16) -> str:
    """*text* cut to *limit* characters with an ellipsis, for a row's summary: the row on the band is a reminder,
    its page the detail."""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def make_popover_button(text: str, parent: QWidget, *, ctx=None, tab: str = "appearance",
                        root: bool = False, summary: Callable[[], str] | None = None,
                        large: bool = False):
    """A band button whose panel is a page of the inspector.

    Returns ``(button, content_widget, content_layout)`` — add controls to
    ``content_layout``. *tab* is the inspector tab the panel belongs to;
    *root* makes it that tab's first page; *summary* returns the panel's
    current value, which the button shows; *large* asks for the inspector's
    full height (an editor)."""
    title = clean_title(text)
    btn = buttons.tool_button(parent)
    btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
    btn.setProperty(PANEL_PROPERTY, PANEL_ROOT if root else PANEL_ROW)
    btn.setProperty(ROLE_PROPERTY, tab if root else "panel")
    content = QWidget(btn)
    content.hide()
    content_layout = QVBoxLayout(content)
    content_layout.setContentsMargins(0, 0, 0, 0)
    content_layout.setSpacing(theme.Spacing.sm)
    setattr(btn, _RECORD, Panel(content, tab, bool(root), title, summary, bool(large), ctx))
    _buttons.add(btn)
    refresh(btn)
    btn.clicked.connect(lambda _=False, b=btn: press(b))
    return btn, content, content_layout


def make_spec_panel(text: str, parent: QWidget, build: Callable[[QWidget, QVBoxLayout], None], *, ctx=None,
                    tab: str = "data", summary: Callable[[], str] | None = None, large: bool = False):
    """A band button whose panel is built for the inspector each time it is shown, from *build*, and deleted when it
    leaves — for a panel made of control specs only, whose every value lives on the page's store
    (``ui.controls``). ``build(content, layout)`` renders the specs into *layout* on the page's own binder, which
    keeps one record per home a spec is rendered in and drops the deleted ones. A panel with hand-built content uses
    :func:`make_popover_button`, whose content is kept and lent (ARCHITECTURE.md lists the pages that stay lent and why).
    Returns the button."""
    btn, content, _layout = make_popover_button(text, parent, ctx=ctx, tab=tab, summary=summary, large=large)
    panel = panel_of(btn)
    panel.build = build
    content.deleteLater()           # the placeholder: every content is built when the panel is shown
    return btn


def _fresh_content(panel: Panel) -> QWidget:
    """A spec panel's content, built now for the inspector to own."""
    content = QWidget()
    lay = QVBoxLayout(content)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(theme.Spacing.sm)
    panel.build(content, lay)
    lay.addStretch(1)
    panel.content = content
    return content


def make_data_page(text: str, band: QWidget, *, ctx=None):
    """A page's **Data page**: ``(button, content, content_layout)`` as
    :func:`make_popover_button` returns them. At the desk *content* is the
    inspector's Data tab while the page is on screen, and *button* is hidden —
    the band keeps no row for it; in phone layout *button* is a row of the band
    (the sheet's Data tab), reading ``{text} ›``, that opens *content* as a
    page. *button* is added to *band* here, at the position the band has
    reached: a page that wants it first on a phone makes it before its other
    controls."""
    from core import phone_layout
    from widgets import form_registry

    btn, content, content_layout = make_popover_button(text, band, ctx=ctx, tab="data")
    panel_of(btn).desk_root = True
    # The page hangs off the band, not off its button: the button is one of the band's controls, and the page's
    # controls are not.
    content.setParent(band)
    content.hide()
    band.add_scope("", btn)
    # Shown in phone layout only, set after the band re-parents it (which hides a widget) and by the form when the
    # layout changes: a page built while phone layout is on is adapted as its widgets are first shown, and a button
    # hidden from the start would never be.
    btn.setVisible(phone_layout.is_on())
    form_registry.register(btn, btn.setVisible)
    return btn, content, content_layout


def panel_of(button: QWidget) -> Panel | None:
    return getattr(button, _RECORD, None)


def on_open(button: QWidget, fn: Callable[[], None]) -> None:
    """Call *fn* each time *button*'s panel is about to be shown."""
    panel = panel_of(button)
    if panel is not None:
        panel.on_open.append(fn)


def on_close(button: QWidget, fn: Callable[[], None]) -> None:
    """Call *fn* each time *button*'s panel stops being shown."""
    panel = panel_of(button)
    if panel is not None:
        panel.on_close.append(fn)


def set_summary(button: QWidget, summary: Callable[[], str] | None) -> None:
    """Give *button* the callable its value is read from, after it was built
    (the state it reads often does not exist until the panel is filled)."""
    panel = panel_of(button)
    if panel is not None:
        panel.summary = summary
        refresh(button)


def as_display_row(button: QWidget) -> QWidget:
    """Shape *button* as a row of an Appearance page, the design's list row: it fills the page's width, its title on
    the left, its value on the right in the secondary ink, then ›, a hairline under it and no button face
    (``widgets.list_row``). The page adds it to its root panel's layout."""
    from widgets.list_row import make_list_row

    button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    button.setProperty("inspectorRow", True)
    make_list_row(button)
    return button


def panel_summary(panel: Panel) -> tuple[str, str]:
    """``(title, value)`` a panel's button summarises: its title and its current value (``""`` when it has none)."""
    value = ""
    if panel.summary is not None:
        try:
            value = str(panel.summary() or "")
        except (RuntimeError, KeyError, AttributeError):
            swallowed()  # the state it reads is not built yet, or is being torn down
    return panel.title, value


def button_text(panel: Panel) -> str:
    """What a panel's button reads: ``Display`` for a tab's root, and for a
    page ``Title: value ›`` — or ``Title ›`` when it has no one value."""
    if panel.root:
        return panel.title
    return summary_button.summary_text(*panel_summary(panel))


def refresh(button: QWidget) -> None:
    """Re-read *button*'s value: a tab's root reads its title, a page its title and value as the button's summary
    (``widgets.summary_button``), which the band, the inspector and the phone's sheet each draw in their own form."""
    panel = panel_of(button)
    if panel is None or not shiboken6.isValid(button):
        return
    if panel.root:
        # "&" doubled: a button reads a lone "&" as the mark of its shortcut letter, so "Colour & split" was drawn as
        # "Colour _split" — the ampersand dropped and the space underlined.
        text = literal_ampersands(panel.title)
        if button.text() != text:
            button.setText(text)
        return
    summary_button.set_summary(button, *panel_summary(panel))


def refresh_all(ctx=None) -> None:
    """Re-read every live panel button's value (those of *ctx* when given)."""
    for button, panel in _items():
        if ctx is None or _ctx_of(button, panel) is ctx:
            refresh(button)


def _ctx_of(button: QWidget, panel: Panel) -> Any | None:
    if panel.ctx is not None:
        return panel.ctx
    # Built without a context (a reusable builder): the window that holds the
    # button knows its own.
    node = button
    while node is not None:
        ctx = getattr(node, "_ctx", None)
        if ctx is not None:
            panel.ctx = ctx
            return ctx
        node = node.parentWidget()
    return None


def _watch(ctx) -> None:
    """Once per window: a page left is a value possibly changed, so every
    panel button re-reads its value when the inspector's page changes."""
    win = ctx.window
    if win in _watched:
        return
    _watched.add(win)
    inspector_service.inspector(ctx).pageChanged.connect(lambda _key: _on_page_changed(ctx))


def _on_page_changed(ctx) -> None:
    insp = inspector_service.inspector(ctx)
    for button, panel in _items():
        if panel.shown and not insp.holds(panel.content):
            panel.shown = False
            for fn in list(panel.on_close):
                try:
                    fn()
                except RuntimeError:
                    swallowed()  # what it would have updated went with its page
    refresh_all(ctx)


def press(button: QWidget) -> bool:
    """What pressing a panel's button does. Returns whether its panel is on
    show afterwards."""
    panel = panel_of(button)
    if panel is None:
        return False
    ctx = _ctx_of(button, panel)
    if ctx is None:
        return False
    _watch(ctx)
    if panel.root:
        _run_on_open(panel)
        return inspector_service.toggle_tab(ctx, panel.tab, anchor=button)
    if inspector_service.is_showing(ctx, panel.content):
        inspector_service.pop(ctx)                  # the button is a toggle
        return False
    _run_on_open(panel)
    owned = panel.build is not None
    content = _fresh_content(panel) if owned else panel.content
    panel.shown = inspector_service.push(ctx, panel.title, panel.title, content,
                                         tab=panel.tab, large=panel.large, anchor=button, owned=owned)
    return panel.shown


def _run_on_open(panel: Panel) -> None:
    for fn in list(panel.on_open):
        try:
            fn()
        except RuntimeError:
            swallowed()  # the row it refreshes went with its page


# ── which page's panel is the root of a tab ──────────────────────────────────

def _band_of(button: QWidget) -> QWidget | None:
    """The band *button* belongs to, counting the phone sheet's form page as its band's (``widgets.control_band.band_of``)."""
    return band_of(button.parentWidget())


def _is_current(ctx, button: QWidget, *, hidden_ok: bool = False) -> bool:
    """Whether *button* belongs to the page on screen: not hidden by its page
    (a band shared by several leaves hides the other leaves' controls), and in
    a band — or, with no band, a place — that is showing, or that the
    inspector is holding as the Data tab. *hidden_ok* is for a Data page's
    button, which the desk never shows: only its band is asked."""
    if not shiboken6.isValid(button):
        return False
    band = _band_of(button)
    slot = band.slotNameOf(button) if band is not None else None
    # A leaf's control of a shared band belongs to that leaf's page (``"<title>"`` or ``"<title>/<mode>"``), whatever
    # the band shows: on a page change the inspector is filled before the band shows the new leaf's slot, and asked
    # by visibility alone the last leaf's controls answered for the new page (Line Graphs showed Bar Plots' style)
    # while the new leaf's own were still hidden. A leaf with two slots (Scatter's modes) is told apart by which is
    # shown, which changes on the page itself, not with it.
    leaf = inspector_service.current_leaf(ctx) if slot is not None else ""
    if slot is not None and any(name.split("/", 1)[0] == leaf for name in band.slot_names()):
        if slot.split("/", 1)[0] != leaf:
            return False
        mode_of = _page_modes.get(leaf) if "/" in slot else None
        mode = mode_of(ctx) if mode_of is not None else None
        if mode:
            if slot != f"{leaf}/{mode}":
                return False
        elif "/" in slot and button.isHidden() and not hidden_ok and _another_mode_shown(band, slot):
            return False
    elif button.isHidden() and not hidden_ok:
        return False
    host = band or button.parentWidget()
    if host is None:
        return False
    if ctx.runtime.split.active:
        from review.core import split_view
        pane = split_view._resolve_focused_pane(ctx, host)
        if pane and pane != ctx.runtime.split.focused:
            return False
    if host.isVisibleTo(ctx.window):
        return True
    insp = inspector_service.inspector(ctx)
    # On a phone the band stays, hidden, on its page while the Controls sheet holds its form page as the Data tab.
    form = band.form() if band is not None and hasattr(band, "form") else None
    return insp.holds(host) or (form is not None and insp.holds(form.host))


def current_root(ctx, tab: str) -> tuple[QWidget, Panel] | None:
    """``(button, panel)`` of the page on screen's root panel for *tab*, or ``None``."""
    for button, panel in _items():
        if not panel.root or panel.tab != tab:
            continue
        if _ctx_of(button, panel) is ctx and _is_current(ctx, button):
            return button, panel
    return None


def has_data_page(ctx) -> bool:
    """Whether the page on screen has a Data page (``make_data_page``) — the Data tab's first page at the desk."""
    for button, panel in _items():
        if panel.desk_root and _ctx_of(button, panel) is ctx and _is_current(ctx, button, hidden_ok=True):
            return True
    return False


def data_page_buttons(band: QWidget) -> list[QWidget]:
    """The buttons of *band*'s Data pages (``make_data_page``): hidden at the desk while the band is a row, a row of
    the form while the band is the inspector's Data tab (``desk_data_band``)."""
    return [button for button, panel in _items() if panel.desk_root and _band_of(button) is band]


def open_root(panel: Panel) -> None:
    """Run *panel*'s refreshes as it is about to be shown, and mark it shown."""
    _run_on_open(panel)
    panel.shown = True


def _another_mode_shown(band, slot: str) -> bool:
    """Whether another mode's slot of *slot*'s page (``"<title>/<mode>"``) is the one the band shows now."""
    title = slot.split("/", 1)[0]
    return any(name != slot and name.split("/", 1)[0] == title
               and any(not item.isHidden() for item in band.slot(name).items())
               for name in band.slot_names())


def find_roots(ctx, _leaf: str) -> dict:
    """``{tab: content}`` for the root panels of the page on screen — every tab's but Appearance's, whose one page
    is made of the page's display options and its figure's style (``appearance_tab``)."""
    found: dict = {}
    for button, panel in _items():
        if not (panel.root or panel.desk_root) or panel.tab in found or panel.tab == "appearance":
            continue
        if _ctx_of(button, panel) is not ctx or not _is_current(ctx, button, hidden_ok=panel.desk_root):
            continue
        _run_on_open(panel)
        panel.shown = True
        found[panel.tab] = panel.content
    return found


inspector_service.add_root_finder(find_roots)

# The Appearance tab's finder (a page's display options and its figure's style, one page) registers with the
# service on import; a page whose band has display options and no figure still needs it.
from review.core import appearance_tab  # noqa: E402,F401  (registers its root finder)
