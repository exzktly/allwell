"""The settings of the six plots that no control spec describes, described as specs here so an agent gets them the same way.

A page's own specs come first: a control that has one is never repeated here. What is left is what a person sets with a
gesture or a hand-built widget: the band's *Group by*, the page of controls per sample, bars dragged into an order, a
right-click that shows or hides the key of one Line Graphs panel, and the grid the Heat Map is laid out on.
"""

from __future__ import annotations

import copy
from typing import Any

from review.core.lazy import lazy, lazy_names
from review.domain import plot_members
from review.domain.heatmap_metrics import SIDEBAR_LAYOUT_NAME
from review.features.agent._draw_params import PLATE_LAYOUT
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

_set_fold_change, _control_entries = lazy_names(
    "review.core.fold_change_controls_view", "set_fold_change_state", "_all_member_entries")
_set_group_by = lazy("review.core.group_by_controller", "set_group_by_variable")
_redraw_bars = lazy("review.features.barplot.renderer", "redraw_bars")
_active_layout, _redraw_heat = lazy_names("review.features.heatmap.controller", "active_layout", "redraw_heatmap")
_set_panel_key, _key_panels = lazy_names("review.features.lineplot.controller", "set_panel_key", "panels_with_a_key")
_plate_layout = lazy("review.features.heatmap.models", "make_plate_layout")

#: The fold-change scope of each plot that has one.
SCOPES = {"Bar Plots": "bar", "Line Graphs": "line", "Response Curves": "response"}
#: The name a setting for one member starts with; the member's own name follows.
CONTROL_OF = "fc_control_of:"
_WELLS_ROW = "hm_wells_row_"


class ExtraStore:
    """These settings on the app's state, written through the functions the gestures call."""

    def __init__(self, ctx, kind: str) -> None:
        self.ctx, self.kind = ctx, kind

    def read(self, path: str) -> Any:
        plot, (what, _, name) = self.ctx.state.plot, path.partition(":")
        if what == "group_by":
            return str(plot.group_by_variable or "")
        if what == "control_of":
            return (plot.fc_control_map or {}).get(name) if self._per_member() else None
        if what == "bar_order":
            return [(key, key) for key in self.ctx.runtime.barplot.current_keys() or []]
        if what == "panel_keys":
            return [o.value for o in self.key_panels() if plot.legend_visible.get(o.value, True)]
        raise KeyError(path)

    def write(self, path: str, value: Any) -> None:
        ctx, plot, (what, _, name) = self.ctx, self.ctx.state.plot, path.partition(":")
        if what == "group_by":
            _set_group_by(ctx, value)
        elif what == "control_of":
            held = dict(plot.fc_control_map or {}) if self._per_member() else {}
            held.pop(name, None)
            if value is not None:
                held[name] = value
            # With no member left that has a control, the page says no control rather than "each its own: none".
            _set_fold_change(ctx, vs_control_on=bool(held), control_mode="per_member" if held else "single",
                             control_map=held, initiating_scope=SCOPES[self.kind])
        elif what == "bar_order":
            plot.bar_order = [key for key, _label in value]
            _redraw_bars(ctx)
        elif what == "panel_keys":
            for option in self.key_panels():
                _set_panel_key(ctx, option.value, option.value in value)
        else:
            raise KeyError(path)

    def _per_member(self) -> bool:
        plot = self.ctx.state.plot
        return bool(plot.fc_vs_control_on) and plot.fc_control_mode == "per_member"

    def variables(self) -> list[Option]:
        from review.core.group_by_controller import NO_VARIABLE_LABEL

        vset = self.ctx.state.selection.variables
        return [Option("", NO_VARIABLE_LABEL), *[Option(v.id, v.name) for v in vset.variables]]

    def key_panels(self) -> list[Option]:
        return [Option(panel, words) for panel, words in _key_panels()]

    def controls(self) -> list[Option]:
        return [Option(None, "None of its own"), *[Option(ref, text) for text, ref in _control_entries(self.ctx)]]


def specs(store: ExtraStore) -> list[ControlSpec]:
    """The settings *store*'s plot has, which follow its members."""
    ctx, kind = store.ctx, store.kind
    out = [ControlSpec(
        id="group_by", kind=k.CHOICE, label="Group by", place=k.data("Groups"), bind="group_by",
        options=lambda s: s.variables(), disabled=lambda s: None if len(s.variables()) > 1 else
        "The dataset has no sample variable to group by.",
        tooltip="Pool the wells that share a value of this sample variable, instead of the dataset's own groups.")]
    if kind == "Bar Plots":
        out.append(ControlSpec(
            id="bar_order", kind=k.TEXT, label="Bar order", place=k.appearance("Display"), bind="bar_order",
            tooltip="The groups in the order they are drawn, as dragging a bar sets it. Name some to put them first."))
    if kind == "Line Graphs":
        out.append(ControlSpec(
            id="panel_keys", kind=k.MULTI, label="Panels with a key", place=k.appearance("Legend"), bind="panel_keys",
            options=lambda s: s.key_panels(),
            tooltip="Which panels draw a key of their own, as a right-click on a panel sets it. Show legend off hides them all."))
    if kind in SCOPES:
        out += [ControlSpec(id=f"{CONTROL_OF}{name}", kind=k.CHOICE, label=f"Control of {name}",
                            place=k.card("Fold change"), bind=f"control_of:{name}", options=lambda s: s.controls(),
                            tooltip="The group or well this one is divided by, on the per-sample control page.")
                for name in plot_members.member_wells(ctx, SCOPES[kind])]
    return out


# ── the Heat Map's grid ────────────────────────────────────────────────────

class HeatGrid:
    """The grid a figure is laid out on. The page edits one layout, its *Sidebar*; :meth:`lay_out` makes that a copy of the
    layout drawn, so a setting changes what is on the figure rather than another grid. The caller puts the list back."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self.drawn_from = ""
        self._as_found: dict | None = None
        self._layouts = {lay.name: copy.deepcopy(lay) for lay in ctx.runtime.heatmap.layouts or [] if lay.cells}

    def lay_out(self) -> None:
        drawn = _active_layout(self.ctx)
        if self._as_found is None:
            self.drawn_from, self._as_found = drawn.name, self._content(drawn)
        self._use(drawn)

    def _use(self, layout) -> None:
        mine = copy.deepcopy(layout)
        mine.name = SIDEBAR_LAYOUT_NAME
        heat = self.ctx.runtime.heatmap
        heat.layouts = [*(lay for lay in heat.layouts or [] if lay.name != SIDEBAR_LAYOUT_NAME), mine]
        self.ctx.state.heatmap.active_layout_name = SIDEBAR_LAYOUT_NAME

    def layout(self):
        """The grid as it is now, to be put back with :meth:`put`: a figure's record does not hold it."""
        return copy.deepcopy(_active_layout(self.ctx))

    def put(self, layout) -> None:
        self._use(layout)

    @staticmethod
    def _content(layout) -> dict:
        return {key: value for key, value in layout.to_dict().items() if key != "name"}

    def content(self) -> dict:
        """The grid as it is now, for the figure's record."""
        return self._content(_active_layout(self.ctx))

    def name(self) -> str:
        changed = self._as_found is not None and self.content() != self._as_found
        return f"{self.drawn_from}, changed" if changed else self.drawn_from

    # ── the store ──────────────────────────────────────────────────────────

    def read(self, path: str) -> Any:
        if path == "layout":
            return self.drawn_from
        layout, row = _active_layout(self.ctx), int(path.partition(":")[2])
        squares = ["+".join(layout.cells.get((row, c), [])) or "-" for c in range(layout.cols)]
        return ", ".join(squares)

    def write(self, path: str, value: Any) -> None:
        if path == "layout":
            chosen = self._layouts.get(value) or _plate_layout((self.ctx.state.dataset.well_paths or {}).keys())
            self.drawn_from, self._as_found = value, self._content(chosen)
            self._use(chosen)
        else:
            layout, row = _active_layout(self.ctx), int(path.partition(":")[2])
            for c, square in enumerate(_squares(value)):
                layout.assign(row, c, square)
        _redraw_heat(self.ctx)

    def options(self) -> list[Option]:
        names = dict.fromkeys([self.drawn_from, *self._layouts, PLATE_LAYOUT])
        return [Option(name, name) for name in names if name]

    def specs(self) -> list[ControlSpec]:
        rows = range(_active_layout(self.ctx).rows)
        return [
            ControlSpec(id="hm_layout", kind=k.CHOICE, label="Layout", place=k.data("Layout"), bind="layout",
                        options=lambda s: s.options(), tooltip="Which of the dataset's layouts the squares are placed by."),
            *[ControlSpec(id=f"{_WELLS_ROW}{r}", kind=k.TEXT, label=f"Wells of row {r + 1}", place=k.data("Layout"),
                          bind=f"row:{r}", from_text=_row_text, extra={"problem": self._row_problem},
                          tooltip="One entry a column, separated by commas: a well, wells joined by + to share a square, "
                                  "or - for an empty square.") for r in rows]]

    def _row_problem(self, text: str) -> str:
        squares, cols = _squares(text), _active_layout(self.ctx).cols
        if len(squares) != cols:
            return f"it names {len(squares)} squares and the grid has {cols} columns."
        there = self.ctx.state.dataset.well_paths or {}
        unknown = [w for square in squares for w in square if w not in there]
        return f"the dataset has no well {', '.join(unknown)}." if unknown else ""


def _squares(text: str) -> list[list[str]]:
    return [[] if (square := part.strip()) in ("", "-") else [w.strip() for w in square.split("+")]
            for part in text.split(",")]


def _row_text(text: str) -> str:
    return ", ".join("+".join(square) or "-" for square in _squares(text))
