"""Every band ends in one tab group: Data | Appearance | Detail | Share ▾.

The window's inspector has three tabs — **Data**, **Appearance** (the page's display options and its figure's style,
one page: ``appearance_tab``) and **Detail** — and every band ends in one connected button that chooses among them
(``widgets.page_tabs.PageTabs``), with the page's **Share ▾** menu at its end. Its value is which tab the inspector
shows, or none while it is closed: pressing a segment opens the inspector on that tab, another switches to it, the lit
one closes it. A tab the page has nothing for is greyed, never removed, so the group has one shape on every page.

A page builds what it always built — the root panel of its display options (``make_popover_button(..., root=True)``),
the Style button of its figure (``ui_helpers.make_style_button``) and its Share menu — and calls :func:`finish_band`
once. That is the one factory: it makes the band's group (one per band, shared by a band's leaves), keeps the page's
display and style buttons out of the row (they are what the Appearance tab is found by, never pressed), puts the
page's Share at the group's end (a disabled one for a page with nothing to share), and keeps the group last.

**While the inspector is open at a desk, the group sits in a cap across the inspector's top**, stretched to its
width (``inspector_service``, which lends it with ``ControlBand.lendActions`` and returns it when the inspector closes,
when the page changes and when phone layout comes on), and the rest of the band is the inspector's Data tab
(``desk_data_band``), hidden on its page meanwhile. In
phone layout the Controls sheet has its own tab row and the group is not shown (``control_band_form.TAB_ROLES``).
"""

from __future__ import annotations

import weakref

import shiboken6

from ui import buttons

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QToolButton, QWidget

from review.core import desk_data_band, inspector_service
from widgets.control_band import ControlBand, ControlBandSlot, band_of
from widgets.control_band_form import ROLE_PROPERTY
from widgets.page_tabs import PageTabs

#: The inspector's tabs, in the group's order.
TABS: tuple[tuple[str, str], ...] = (("data", "Data"), ("appearance", "Appearance"), ("detail", "Detail"))
#: The group's role on the band.
GROUP_ROLE = "tabs"
#: What a page gives its band's group: its display options' root button, its figure's Style button, its Share menu.
SOURCE_ROLES: tuple[str, ...] = ("appearance", "style", "share")

#: Property marking a Share :func:`finish_band` added for a page with nothing to share.
PLACEHOLDER_PROPERTY = "bandPlaceholder"
_NOTHING_TO_SHARE = "This page has nothing to save or copy."
_NOTHING_FOR_DETAIL = "Nothing on this page opens in Detail."

#: Every band :func:`finish_band` has ended, weakly.
_finished: weakref.WeakSet = weakref.WeakSet()


def role_of(widget: QWidget) -> str:
    role = widget.property(ROLE_PROPERTY)
    return role if isinstance(role, str) else ""


def _rank(widget: QWidget) -> int:
    return 1 if role_of(widget) == GROUP_ROLE else 0


def _owned(target) -> list[QWidget]:
    """The actions *target* — a band or one leaf's slot of a band — owns, in the row or lent above the inspector."""
    band = target.band if isinstance(target, ControlBandSlot) else target
    every = [*band.actions(), *band.lentActions()]
    if isinstance(target, ControlBandSlot):
        mine = set(map(id, target.items()))
        return [w for w in every if id(w) in mine]
    claimed: set[int] = set()
    for name in target.slot_names():
        claimed |= set(map(id, target.slot(name).items()))
    return [w for w in every if id(w) not in claimed]


def _share_placeholder(parent: QWidget) -> QToolButton:
    btn = buttons.tool_button(parent)
    btn.setText("Share")
    btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
    btn.setProperty(ROLE_PROPERTY, "share")
    btn.setProperty(PLACEHOLDER_PROPERTY, True)
    btn.setToolTip(_NOTHING_TO_SHARE)
    btn.setEnabled(False)
    return btn


def _ctx_of(widget: QWidget):
    """The window context a page's display or style button carries, or ``None``."""
    from review.core import inspector_panels

    panel = inspector_panels.panel_of(widget)
    if panel is not None and panel.ctx is not None:
        return panel.ctx
    entry = getattr(widget, "_aw_style", None)
    return entry[0] if entry else None


def group_of(band: ControlBand) -> PageTabs | None:
    """*band*'s tab group, once :func:`finish_band` has made it."""
    return getattr(band, "_aw_page_tabs", None)


def _sources(band: ControlBand) -> QWidget:
    """A hidden child of *band* that keeps the page's display and style buttons: out of the row and never painted,
    still the band's (a leaf's slot shows and hides them with its other controls, which is how the Appearance tab
    finds the current leaf's)."""
    holder = getattr(band, "_aw_tab_sources", None)
    if holder is None:
        holder = QWidget(band)
        holder.hide()
        band._aw_tab_sources = holder
    return holder


class _RefreshOnShow(QObject):
    """Refresh a group when it is shown: which tabs a page has anything for is only known once the page is built and
    on screen, which is after ``finish_band`` ran."""

    def eventFilter(self, obj, ev) -> bool:  # noqa: N802 — Qt naming
        if ev.type() == QEvent.Show:
            band = band_of(obj.parentWidget())
            ctx = getattr(band, "_aw_ctx", None) if band is not None else None
            # The inspector left open opens on a section built on this visit (U21), once the show has settled: a
            # group is shown before the page under it has built what its tabs hold.
            QTimer.singleShot(0, obj, lambda c=ctx: inspector_service.retry(c))  # dropped with the group
            refresh(ctx)
        return False


_REFRESH_ON_SHOW = _RefreshOnShow()


def _make_group(band: ControlBand) -> PageTabs:
    group = PageTabs(list(TABS), band)
    group.installEventFilter(_REFRESH_ON_SHOW)
    group.setProperty(ROLE_PROPERTY, GROUP_ROLE)
    for key, title in TABS:
        group.segment(key).setToolTip(f"Open the inspector on its {title} tab; press again to close it.")
    group.tabPressed.connect(lambda key, b=band: _press(b, key))
    band._aw_page_tabs = group
    band.add_action(group)
    return group


def finish_band(target) -> PageTabs:
    """End *target*'s row in the band's tab group, with the page's Share at its end.

    *target* is the page's :class:`~widgets.control_band.ControlBand`, or its slot of a shared one. Call it once,
    after the page has added its actions. Returns the band's group."""
    band = target.band if isinstance(target, ControlBandSlot) else target
    if not isinstance(band, ControlBand):
        raise TypeError("finish_band needs a ControlBand or one of its slots")
    group = group_of(band) or _make_group(band)
    have = {role_of(w): w for w in _owned(target) if role_of(w) in SOURCE_ROLES}
    for role in ("appearance", "style"):
        w = have.get(role)
        if w is None:
            continue
        band._aw_ctx = getattr(band, "_aw_ctx", None) or _ctx_of(w)
        band.takeAction(w)
        hidden = w.isHidden()
        w.setParent(_sources(band))
        w.setHidden(hidden)
    share = have.get("share")
    if share is None:
        share = target.add_action(_share_placeholder(band))
    band.takeAction(share)
    group.addTrailing(share)
    band.order_actions(_rank)
    _finished.add(band)
    refresh(getattr(band, "_aw_ctx", None))
    return group


# ── what pressing a segment does, and what the group shows ──────────────────

def _press(band: ControlBand, key: str) -> None:
    ctx = getattr(band, "_aw_ctx", None)
    if ctx is None:
        return
    group = group_of(band)
    if group is not None and group.current() == key:
        inspector_service.close(ctx)
    else:
        inspector_service.open_tab(ctx, key, anchor=group)
    refresh(ctx)


def _available(ctx, key: str) -> bool:
    """Whether the page on screen has something for tab *key*."""
    from review.core import appearance_tab, inspector_panels

    if key == "appearance":
        return appearance_tab.available(ctx)
    if key == "data":
        return inspector_panels.has_data_page(ctx) or inspector_service.has_data_band(ctx)
    # Detail: what is on the tab, or the pick or hint that opening the inspector puts there (it was closed meanwhile).
    leaf = inspector_service.current_leaf(ctx)
    return (inspector_service.inspector(ctx).tabWidget(key) is not None
            or inspector_service.remembered_pick(ctx, leaf) is not None
            or inspector_service.hint_for(ctx, leaf) is not None)


def refresh(ctx) -> None:
    """Show, on every group of *ctx*'s window, which tab the inspector shows (on the page it serves) and which tabs
    the page on screen has anything for."""
    if ctx is None:
        return
    serving = page_actions(ctx)
    is_open = inspector_service.is_open(ctx)
    current = inspector_service.inspector(ctx).currentTab() if is_open else None
    for band in list(_finished):
        if not shiboken6.isValid(band) or getattr(band, "_aw_ctx", None) is not ctx:
            continue
        group = group_of(band)
        if group is None or not shiboken6.isValid(group):
            continue
        group.setCurrent(current if band is serving else None)
        if band is serving:
            for key, title in TABS:
                on = _available(ctx, key) or key == current
                group.setTabEnabled(key, on)
                # A greyed tab says why (a disabled widget still shows its tooltip).
                group.segment(key).setToolTip(
                    f"Open the inspector on its {title} tab; press again to close it." if on
                    else _NOTHING_FOR_DETAIL if key == "detail" else f"This page has no {title} settings.")


def is_group(widget: QWidget) -> bool:
    """Whether *widget* is a band's tab group (what the inspector holds in its cap)."""
    return role_of(widget) == GROUP_ROLE


def page_actions(ctx) -> ControlBand | None:
    """The band of the page *ctx*'s window shows — in Split View, the focused pane's — whose group sits in the
    inspector's cap while it is open at a desk; ``None`` on a page with no band."""
    window = ctx.window
    bands = [b for b in list(_finished)
             if shiboken6.isValid(b) and window.isAncestorOf(b) and _on_screen(b, window)]
    if len(bands) > 1 and ctx.runtime.split.active:
        from review.core import split_view
        bands = [b for b in bands if split_view._resolve_focused_pane(ctx, b) == ctx.runtime.split.focused]
    return bands[0] if bands else None


def _on_screen(band: QWidget, window: QWidget) -> bool:
    """Whether *band*'s page is on screen: the band is shown, or it is hidden only because the inspector holds it as
    its Data tab (``desk_data_band``) and its page is shown."""
    if band.isVisibleTo(window):
        return True
    page = band.parentWidget()
    return desk_data_band.is_held(band) and page is not None and page.isVisibleTo(window)


inspector_service.set_page_actions(page_actions, is_group)
inspector_service.add_listener(refresh)
