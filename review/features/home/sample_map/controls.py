"""The Sample Map's layer switch as a spec (``ui.controls``): which annotation the plate shows — Groups, Variables or
Well Labels.

The layer is typed state (``HomeState.sample_map_layer``) and :func:`controller.set_layer` is the one writer, so the spec
binds the switch to them: a press calls ``set_layer`` with the layer the control moved *to*, and the page's other code
(a restore, a test) that calls it moves the switch. The switch is the page's own ``SegmentedControl``, bound with
``ui.controls.build.adopt``.

What stays hand-built, and why: the Quick Replicates fields (Group along, Replicates per group, Order) and Apply — the
phone form (``_phone.set_replicates_phone_form``) stacks their label-and-field pairs by widget, so they cannot be
re-homed by a spec — and the Variables layer's sentence rows (``Give each [row] the next value, [n] row(s)``, a
variable's name, kind and unit, its values), which are composed with words between the fields.
"""

from __future__ import annotations

from typing import Any

from review.features.home.sample_map.controller import LAYERS, current_layer, set_layer
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

PATH = "sample_map.layer"


class SampleMapStore:
    """The Sample Map's layer as a path."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    def read(self, path: str) -> Any | None:
        if path == PATH:
            return current_layer(self.ctx)
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        if path != PATH:
            raise KeyError(path)
        set_layer(self.ctx, value)


SPEC = ControlSpec(id="layer", kind=k.SEGMENTED, label="Layer", place=k.band(), bind=PATH,
                   label_hidden="a view switch: its three segments name the layers it shows",
                   options=tuple(Option(layer, layer) for layer in LAYERS))
SPECS: tuple[ControlSpec, ...] = (SPEC,)
