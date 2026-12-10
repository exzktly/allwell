"""The Sample Map's layer switch as a spec (``ui.controls``): which annotation the plate shows — Groups, Variables or
Well Labels.

The layer is typed state (``HomeState.sample_map_layer``) and :func:`controller.set_layer` is the one writer, so the spec
binds the switch to them: a press calls ``set_layer`` with the layer the control moved *to*, and the page's other code
(a restore, a test) that calls it moves the switch. The layers are views of one page, so the switch is a row of tabs
(``widgets.view_tabs.ViewTabs``, kind ``TABS``), never a segmented control, built by the page and bound with
``ui.controls.build.adopt``.

The layer pages themselves are built by their own packages, and their controls are specs there, not copies of this
module's: the **Replicates** layer's Quick Replicates (*Group along*, *Replicates per group*, *Order* and *Apply quick
replicates*) are ``home/groups/controls.SPECS``, rendered by ``home/groups/tab_view`` and the very widgets the phone form
(``groups.tab_view.set_replicates_phone_form``) stacks — the Sample Map builds that page, it keeps no second set — and the
**Variables** layer's definition rail (Name, Type, Unit, Add variable and the value commands) is
``home/variables/controls.SPECS`` on the selected variable.

What stays hand-built, and why: the **Well Labels** grid — a plate-shaped table of labelled wells, one editable cell per
well, whose rows and columns are the plate's and not a list of settings, so there is no row of specs to render it from —
and the Variables layer's sentence rows (``Give each [row] the next value, [n] row(s)``), which are composed with words
between the fields, its rail of variable rows (each painted with its coverage and its own ×) and its value list.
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


SPEC = ControlSpec(id="layer", kind=k.TABS, label="Layer", place=k.band(), bind=PATH,
                   label_hidden="a row of view tabs: its three tabs name the layers they show",
                   options=tuple(Option(layer, layer) for layer in LAYERS))
SPECS: tuple[ControlSpec, ...] = (SPEC,)
