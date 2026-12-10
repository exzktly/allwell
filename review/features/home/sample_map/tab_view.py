"""Home — **Sample Map**: one plate, and a switch saying what it is showing.

The three ways of annotating a well — grouping them, giving them a variable's
value, naming them — were three sibling tabs. This is one tab with three
layers. ``sample_map/controller.py`` holds the switching rule and the reason the
selection travels between two of the three and not the third.

The bodies are the unchanged builders from ``home/groups``, ``home/variables``
and ``home/labels``, each built into its own page of the stack. Nothing about
what a layer *does* moved; what moved is that only one of them is on screen.
"""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout, QWidget

from ui import theme
from ui.controls.binding import Binder
from ui.controls.build import adopt
from review.features.home.sample_map import controls
from review.features.home.import_view import build_import_button
from review.features.home.sample_map._phone import (
    BODY_KEY, LayerPage, install as install_phone_form, on_layer_shown,
)
from review.features.home.sample_map.controller import (
    LAYER_BUILDERS, LAYER_PLATES, LAYERS, SHARED_SELECTION_LAYERS, STACK_KEY,
    STRIP_KEY, SWITCH_KEY, on_layer_selection_changed, set_layer,
)


#: The switch row's host, so its inset can follow the layout (:func:`inset_above_the_layers`).
HEAD_KEY = "_sample_map_head"


def inset_above_the_layers(ctx, on_phone: bool) -> None:
    """At the desk, the switch row, the role sentence and the pooling note start where the layer under them does:
    each layer insets its own content by ``Metrics.page_inset`` (Replicates' plate, Variables' list, Well Labels'
    grid), and the three above started at the frame's edge, 12 px to the left of everything under them (UX review
    U20). On a phone the body carries a gutter instead, and the layers drop their own."""
    inset = 0 if on_phone else theme.Metrics.page_inset
    head = ctx.widgets.get_or_none(HEAD_KEY)
    if head is not None and head.layout() is not None:
        head.layout().setContentsMargins(inset, 0, 0, 0)
    strip = ctx.widgets.get_or_none(STRIP_KEY)
    if strip is not None and strip.layout() is not None:
        strip.layout().setContentsMargins(inset, 0, 0, 0)
    note = ctx.widgets.get_or_none("_sample_map_grouping_note")
    if note is not None:
        note.setContentsMargins(inset, 0, 0, 0)


def build_sample_map_subtab(ctx, frame: QWidget) -> None:
    """Build the tab body into *frame*. Registered lazily, like every sub-tab."""
    import importlib

    from widgets.view_tabs import ViewTabs

    reg = ctx.widgets
    outer = frame.layout() or QVBoxLayout(frame)
    # The frame's margins are zeroed, which undoes ``subtab_inset``'s on this tab: the
    # rows above the layers and each layer inset their own content (``inset_above_the_layers``).
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(theme.Spacing.sm)

    # The layers are views of this page, so they are tabs — never a segmented control, which the design language keeps
    # for a value that changes what a page computes (design tracker P13).
    switch = reg.register(SWITCH_KEY, ViewTabs(frame))
    for layer in LAYERS:
        switch.addView(layer, layer)
    # Import (groups from a JSON file) beside the switch, quiet: the one command Home's band held, and the groups
    # it brings in are this tab's (``home.import_view``).
    head_host = reg.register(HEAD_KEY, QWidget(frame))
    head = QHBoxLayout(head_host)
    head.setContentsMargins(0, 0, 0, 0)
    head.setSpacing(theme.Spacing.sm)
    switch.setParent(head_host)
    head.addWidget(switch, 1)
    head.addWidget(build_import_button(ctx, head_host))
    outer.addWidget(head_host)

    # The role strip is rebuilt per layer rather than three strips being
    # stacked and hidden: the sentence is about what the plate below it means
    # right now, and a hidden sibling is a second answer waiting to be shown by
    # a bug.
    # Everything under the switch is one widget, because in phone layout it is
    # the part that scrolls (``_phone``): the switch stays in reach above it.
    # At the desk it is a plain column in the switch's place in the layout.
    body = reg.register(BODY_KEY, QWidget(frame))
    column = QVBoxLayout(body)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(theme.Spacing.sm)
    outer.addWidget(body, 1)

    strip_host = reg.register(STRIP_KEY, QWidget(body))
    strip_column = QVBoxLayout(strip_host)
    strip_column.setContentsMargins(0, 0, 0, 0)
    strip_column.setSpacing(0)
    column.addWidget(strip_host)

    # What the plots are currently pooling by, on the page where the pooling is
    # declared. The choice is made on the plotting band and the groups are made
    # here, so a user painting a fifth group has no way of knowing from this tab
    # that a variable has been grouping the plots all along.
    note = reg.register("_sample_map_grouping_note", QLabel("", body))
    note.setProperty("textRole", "help")
    note.setWordWrap(True)
    note.setVisible(False)
    column.addWidget(note)

    inset_above_the_layers(ctx, False)     # the desk's form; ``install_phone_form`` re-applies it in phone layout

    stack = reg.register(STACK_KEY, QStackedWidget(body))
    column.addWidget(stack, 1)
    for layer in LAYERS:
        page = LayerPage(stack)
        QVBoxLayout(page).setContentsMargins(0, 0, 0, 0)
        stack.addWidget(page)
        module, builder = LAYER_BUILDERS[layer]
        getattr(importlib.import_module(module), builder)(ctx, page)

    # The switch is a spec (``controls.SPEC``) bound to the layer on typed state: a press calls ``set_layer`` with the
    # layer moved to, and one binder keeps the switch on it.
    binder = reg.register("_sample_map_binder", Binder(controls.SampleMapStore(ctx)))
    adopt(controls.SPEC, switch, binder)
    # In phone layout only the layer on screen may size the stack, and it is
    # fitted to the phone's width as it arrives (``_phone.on_layer_shown``).
    stack.currentChanged.connect(lambda _i: on_layer_shown(ctx))
    _wire_selection_publishers(ctx)
    set_layer(ctx, LAYERS[0])
    # Last, so the phone form starts from the finished desk form.
    install_phone_form(ctx, frame, body)


def _wire_selection_publishers(ctx) -> None:
    """Let a click on a layer's own control reach the app-wide selection.

    The two layers whose plate means "the wells I am about to act on" publish
    it; Groups does not, because its plate means a group's membership. Wired
    here rather than inside each body, because it is a fact about the tab —
    those bodies were built for three separate tabs and must not grow a
    dependency on this one.
    """
    for layer in SHARED_SELECTION_LAYERS:
        widget = ctx.widgets.get_or_none(LAYER_PLATES.get(layer, ""))
        signal = getattr(widget, "selectionChanged", None)
        if signal is not None:
            signal.connect(
                lambda *_a, name=layer: on_layer_selection_changed(ctx, name))
