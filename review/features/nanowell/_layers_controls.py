"""The Array view's *Layers* page as control specs: a check box for each switchable layer, the nanowells' colouring as one
segmented choice of two, and a button for each preset.

The page is built when the band's *Layers* row is pressed and deleted when it leaves; every control on it is a spec, rendered
into it on the page's one binder, which keeps each layer and the colouring on
``NanowellState.layers`` through :class:`~review.features.nanowell.controls.NanowellStore` (``nanowell.layer.<key>``).
The page draws the layers as one list of check rows under *All* / *None* (``ui.controls.build.render_check_list``: each
its label on the left and a small box on the right) and each preset as a two-line row — its name, then what it shows in
small secondary text, the whole row pressed (``widgets.list_row.make_two_line_row``) — so a spec here says what a
control is and does, and the page says how it is drawn.
A layer the lattice frame cannot draw (the tiles, the anchor) is greyed on it and says so in its own label, as it always
has; the tables the labels, tips and presets come from are the page's (``tab_view._LAYERS`` / ``_PRESETS``)."""

from __future__ import annotations

from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option
from review.features.nanowell import controller as nwc

#: The layers the lattice frame cannot draw: the raw tiles and the hand anchor need the well frame.
WELL_FRAME_ONLY = ("tiles", "anchor")
LATTICE_SUFFIX = " (measured positions only)"


def layer_path(key: str) -> str:
    return f"nanowell.layer.{key}"


def _lattice(store) -> bool:
    return store.st is not None and store.st.layers.lattice()


def layer_spec(key: str, label: str, tip: str) -> ControlSpec:
    """The check box of layer *key*: its label says what the lattice frame leaves out, and it is greyed there."""
    frame_only = key in WELL_FRAME_ONLY
    return ControlSpec(
        id=f"layer_{key}", kind=k.CHECKBOX, place=k.data("Layers"), bind=layer_path(key), tooltip=tip,
        label=lambda store: label + (LATTICE_SUFFIX if frame_only and _lattice(store) else ""),
        disabled=lambda store: "" if frame_only and _lattice(store) else None,
        registry=f"_nw_layer_{key}")


#: How the nanowells are coloured on the Array view: filled by the metric, or outlined by their state.
COLOUR_OPTIONS = (Option("metric", "Fill by metric"), Option("state", "Outline by state"))


def colour_spec() -> ControlSpec:
    """The colouring of the nanowells, a choice of two (``NanowellState.layers.colour``). Both entries wait while the
    nanowells are off, with no reason beside them (the Nanowells box above says it)."""
    return ControlSpec(
        id="layer_colour", kind=k.SEGMENTED, label="Nanowells", place=k.data("Layers"), bind="nanowell.layers_colour",
        options=COLOUR_OPTIONS, label_hidden="the caption above it, Nanowells, names it",
        disabled=lambda store: None if store.st is not None and store.st.layers.nanowells else "",
        registry="_nw_colour")


def preset_spec(key: str, label: str) -> ControlSpec:
    """The button of preset *key*: its name as its text (the first line of its row) and the whole label as its
    tooltip."""

    name = label.partition(" — ")[0]
    return ControlSpec(
        id=f"preset_{key}", kind=k.ACTION, label=name, button=k.DEFAULT, place=k.data("Layers"), tooltip=label,
        on_press=lambda store: nwc.apply_array_preset(store.ctx, key), registry=f"_nw_preset_{key}")
