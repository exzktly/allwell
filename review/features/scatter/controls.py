"""The Scatter Plot page's controls as specs (``ui.controls``): the per-cell scatter's *Cells* (all of them, or only
those inside the gate boxes) on the band, and its Layout and Color by time on its Appearance page.

The page has two modes — one point per cell, one point per well — which share the page and the band, each with its
own slot. A control's mode is a predicate of the store (:meth:`ScatterStore.in_mode`), so a mode change is a state
change like any other and the binder re-reads which controls the page offers (``tab_view._set_mode``).

The page's other controls — the X and Y channel and property pickers, filled from the dataset's columns and swapped
for nanowell metrics under Observations: Nanowells; the timepoint pickers; *Highlight saved cells* —
are still built by hand (``_Docs/Markdowns/CONTROL_SPEC_TRACKER.md``, row R3b).
"""

from __future__ import annotations

from typing import Any

from review.features.scatter.controller import redraw_scatter_orchestrate
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

CELLS = "cells"
AGGREGATE = "aggregate"
#: The per-cell scatter's Layout: every group on one axis (interactive), or one group per axis stacked below the
#: other (a view-only comparison) — the Distribution page's Overlay / Faceted choice.
LAYOUTS = ("Overlay", "Separate axes")

GATED_TIP = ("All: the full cloud, with the gate boxes drawn over it, so you can see and resize what you selected.\n"
             "In gates: plot only the cells inside the gate boxes shown on this plot; the plot's title says "
             "\"gate-filtered\".\n"
             "This filters the view only — it does not change which cells any other tab counts. That is the Cell "
             "Gating tab's job.")
COLOR_BY_TIME_TIP = "Color each point by its timepoint. With multiple wells selected, wells are shown as stacked panels."


class ScatterStore:
    """The Scatter page's state as paths."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    @property
    def st(self):
        return self.ctx.state.scatter

    def in_mode(self, mode: str) -> bool:
        return (self.st.mode or CELLS) == mode

    def read(self, path: str) -> Any | None:
        if path == "scatter.layout":
            return self.st.layout
        if path == "scatter.color_by_tp":
            return bool(self.st.color_by_tp)
        if path == "scatter.apply_gates_to_points":
            return bool(self.st.apply_gates_to_points)
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        setattr(self.st, path.split(".", 1)[1], value)
        redraw_scatter_orchestrate(self.ctx)


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="gated", kind=k.SEGMENTED, label="Cells", place=k.band(), bind="scatter.apply_gates_to_points",
                options=(Option(False, "All"), Option(True, "In gates")), visible=lambda s: s.in_mode(CELLS),
                tooltip=GATED_TIP, registry="_scatter_apply_gates_btn"),
    ControlSpec(id="layout", kind=k.CHOICE, label="Layout", place=k.appearance("Display"), bind="scatter.layout",
                options=tuple(Option(v, v) for v in LAYOUTS), visible=lambda s: s.in_mode(CELLS),
                registry="_scatter_layout_cb"),
    # A switch, acting at once, named for what is true when on (ARCHITECTURE.md §8, *Choosing a control*). With more
    # than one well selected the view stacks one panel per well: overlaid time-coloured clouds are unreadable.
    ControlSpec(id="color_by_tp", kind=k.SWITCH, label="Color by time", place=k.appearance("Display"),
                bind="scatter.color_by_tp", visible=lambda s: s.in_mode(CELLS), tooltip=COLOR_BY_TIME_TIP,
                registry="_scatter_color_by_tp_btn"),
)
