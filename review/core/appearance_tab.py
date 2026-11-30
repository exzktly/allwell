"""The Appearance tab: one page holding the page's display options and its figure's style.

A page's display options (its root panel, ``inspector_panels.make_popover_button(..., root=True)``) and its figure's
export style (``ExportStyleSidebar``, the ``export_style.sidebar`` service of the feature layer, which core may not
import) were two tabs, Display and Style. They are one tab and one page now: the display options at the top of the
style panel's column (``ExportStyleSidebar.setLeading``), the figure's style sections under a *Figure style* heading,
all scrolling as one, with the style panel's footer under it. A page with display options and no figure shows its
options alone; a figure with no display options shows its style alone.

Every plot page builds its style the way it always did, with the figure it styles (``ui_helpers.make_style_button``,
which registers here). :func:`find_roots` is the inspector service's root finder for the tab: it asks which display
panel and which style belong to the page on screen, by the same rule that finds any page's panel
(``inspector_panels._is_current``), and composes them.
"""

from __future__ import annotations

import weakref

import shiboken6
from PySide6.QtWidgets import QWidget

from core.safe import swallowed
from review.core import inspector_panels, inspector_service

TAB = "appearance"

#: Every live style source, weakly; what each styles is on the widget itself (``_aw_style``), not in a module-level
#: mapping, which would hold the context — and through it the window — for the life of the process.
_buttons: weakref.WeakSet = weakref.WeakSet()


def register(button: QWidget, ctx, figure_key: str) -> None:
    button._aw_style = (ctx, figure_key)
    _buttons.add(button)


def _entry(button: QWidget) -> tuple | None:
    return getattr(button, "_aw_style", None)


def figure_key_of(button: QWidget) -> str | None:
    entry = _entry(button)
    return entry[1] if entry else None


def panel_for(ctx, figure_key: str) -> QWidget | None:
    """The style panel of *figure_key*'s figure, or ``None`` before the figure is drawn (or in a build without the
    export feature)."""
    try:
        return ctx.features.query("export_style.sidebar", ctx.window, figure_key, default=None)
    except RuntimeError:
        swallowed()  # the figure's page was torn down while it was asked
        return None


def press(button: QWidget) -> bool:
    """Open the inspector on the Appearance tab of *button*'s page, or close it when that is what it shows. Returns
    whether it is open."""
    entry = _entry(button)
    if entry is None:
        return False
    return inspector_service.toggle_tab(entry[0], TAB, anchor=button)


def _current_style(ctx) -> QWidget | None:
    """The style panel of the page on screen's figure, or ``None``."""
    for button in list(_buttons):
        entry = _entry(button)
        if entry is None or not shiboken6.isValid(button):
            continue
        owner, key = entry
        if owner is ctx and button.isEnabled() and inspector_panels._is_current(ctx, button):
            return panel_for(ctx, key)
    return None


def page_for(ctx) -> tuple[QWidget, bool, bool] | None:
    """``(page, fill, large)``: the Appearance page of the page on screen — the figure's style panel with the page's
    display options at its top (the panel scrolls itself, so it takes the tab's height, and asks for the host's full
    height: on a phone's half-height sheet its column of settings was a 96–273 px sliver between the sheet's header
    and the panel's own foot), the display options alone, or the style alone — or ``None`` when the page has
    neither."""
    root = inspector_panels.current_root(ctx, TAB)
    style = _current_style(ctx)
    if root is not None:
        inspector_panels.open_root(root[1])
    if style is not None:
        content = root[1].content if root is not None else None
        if content is not None and inspector_service.inspector(ctx).holds(content):
            # Lent on its own before the figure had a style panel: it stays the page until the tab is filled again,
            # since a lent widget is given back to the place it was lent from.
            return content, False, False
        if content is not None and hasattr(style, "setLeading"):
            style.setLeading(content)
        return style, True, True
    return (root[1].content, False, False) if root is not None else None


def available(ctx) -> bool:
    """Whether the page on screen has display options or a figure to style — without composing its page."""
    return inspector_panels.current_root(ctx, TAB) is not None or _current_style(ctx) is not None


def find_roots(ctx, _leaf: str) -> dict:
    page = page_for(ctx)
    return {TAB: page} if page is not None else {}


inspector_service.add_root_finder(find_roots)
