"""The Array view's Layers page in a test: it exists only while its row is pressed (``make_spec_panel``), so a test that
wants one of its widgets opens the page the way a user does, once, and reads the widget the page registered."""

from __future__ import annotations

import shiboken6


def open_layers(ctx) -> None:
    """Press the Layers row unless its page is on show."""
    from review.core import inspector_panels

    button = ctx.widgets.get("_nw_layers_btn")
    panel = inspector_panels.panel_of(button)
    if not panel.shown:
        assert inspector_panels.press(button), "the Layers page did not open"


def open_layer(ctx, name: str):
    """The Layers page's widget registered as *name* (a layer's box, a colouring radio or a preset), the page open."""
    widget = ctx.widgets.get_or_none(name)
    if widget is None or not shiboken6.isValid(widget):
        open_layers(ctx)
        widget = ctx.widgets.get(name)
    return widget
