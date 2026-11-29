"""The three buttons every band ends in: Display, Style, Share.

No kind of control had a fixed place: the panel of display options was a
``Display ▾`` on seven pages, a ``View ▾`` on one and a ``Layers`` menu on
another; figure styling was an unlabelled icon; saving was ``Save ▾`` here and
``Export ▾`` there. Now a band's action zone ends in the same three buttons on
every page, in the same order:

* **Display** — opens the inspector on its Display tab (the page's root panel
  of display options, ``inspector_panels.make_popover_button(..., root=True)``).
* **Style** — opens the inspector on its Style tab (the figure's export look,
  ``ui_helpers.make_style_button``).
* **Share** — a menu of commands: save the figure, copy it, save its data
  (``ui_helpers.build_plot_save_menu``).

A page builds the ones it has the way it always did, and then calls
:func:`finish_band` once. That is the one factory: it finds the page's three
by the role each builder declared, adds a **disabled** button for any the page
does not have — a slot a page cannot use is disabled, never removed, so the
row has one shape — and moves the three to the end of the row.

On a band shared by several leaves (the Plotting page's), each leaf finishes
its own slot, so each leaf has its own three and the band shows one leaf's at
a time.

**While the inspector is open at a desk, the three sit above it** rather than
at the end of the row: the inspector stands beside the page, they are the
buttons that open its tabs (and Share), and the row gets their width back.
:func:`page_actions` tells the inspector which band's buttons are the page's
on screen and which of them to take (``inspector_service``, which lends them
with ``ControlBand.lendActions`` and returns them when it closes, when the page
changes, and when phone layout comes on).
"""

from __future__ import annotations

import weakref

import shiboken6

from ui import buttons

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QToolButton, QWidget

from review.core import inspector_service
from widgets.control_band import ControlBand, ControlBandSlot
from widgets.control_band_form import ROLE_PROPERTY

#: The fixed buttons, in the order they end the row.
FIXED_ROLES: tuple[str, ...] = ("appearance", "style", "share")
TITLES = {"appearance": "Display", "style": "Style", "share": "Share"}

#: What a placeholder says when the pointer rests on it.
_NOTHING = {
    "appearance": "This page has no display options.",
    "style": "This page has no figure to style.",
    "share": "This page has nothing to save or copy.",
}

#: Property marking a button :func:`finish_band` added for a slot the page
#: does not use.
PLACEHOLDER_PROPERTY = "bandPlaceholder"


def role_of(widget: QWidget) -> str:
    role = widget.property(ROLE_PROPERTY)
    return role if isinstance(role, str) else ""


def _rank(widget: QWidget) -> int:
    role = role_of(widget)
    return FIXED_ROLES.index(role) + 1 if role in FIXED_ROLES else 0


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


def _placeholder(parent: QWidget, role: str) -> QToolButton:
    btn = buttons.tool_button(parent)
    btn.setText(TITLES[role])
    btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
    btn.setProperty(ROLE_PROPERTY, role)
    btn.setProperty(PLACEHOLDER_PROPERTY, True)
    btn.setToolTip(_NOTHING[role])
    btn.setEnabled(False)
    return btn


def finish_band(target) -> dict[str, QWidget]:
    """End *target*'s action row in Display · Style · Share.

    *target* is the page's :class:`~widgets.control_band.ControlBand`, or its
    slot of a shared one. Call it once, after the page has added its actions.
    Returns the three buttons by role."""
    band = target.band if isinstance(target, ControlBandSlot) else target
    if not isinstance(band, ControlBand):
        raise TypeError("finish_band needs a ControlBand or one of its slots")
    have = {role_of(w): w for w in _owned(target) if role_of(w) in FIXED_ROLES}
    for role in FIXED_ROLES:
        if role not in have:
            have[role] = target.add_action(_placeholder(band, role))
    band.order_actions(_rank)
    _finished.add(band)
    return {role: have[role] for role in FIXED_ROLES}


#: Every band :func:`finish_band` has ended, weakly: the ones whose buttons can sit above the inspector.
_finished: weakref.WeakSet = weakref.WeakSet()


def is_fixed(widget: QWidget) -> bool:
    """Whether *widget* is one of a band's three fixed buttons."""
    return role_of(widget) in FIXED_ROLES


def page_actions(ctx) -> ControlBand | None:
    """The band of the page *ctx*'s window shows — in Split View, the focused pane's — whose fixed buttons sit
    above the inspector while it is open at a desk; ``None`` on a page with no band."""
    window = ctx.window
    bands = [b for b in list(_finished)
             if shiboken6.isValid(b) and window.isAncestorOf(b) and b.isVisibleTo(window)]
    if len(bands) > 1 and ctx.runtime.split.active:
        from review.core import split_view
        bands = [b for b in bands if split_view._resolve_focused_pane(ctx, b) == ctx.runtime.split.focused]
    return bands[0] if bands else None


inspector_service.set_page_actions(page_actions, is_fixed)


def fixed_actions(target) -> list[QWidget]:
    """*target*'s three fixed buttons, in the order the row holds them."""
    return [w for w in _owned(target) if role_of(w) in FIXED_ROLES]
