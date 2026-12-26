"""The gates a person draws on the Scatter Plot, for an agent: what each one is, and adding, changing and removing them.

A gate is a box on two measured values of a cell, kept as the page keeps it (``CellGatingState.scatter_gates``) and applied by
the one predicate every page uses (``review.domain.gates``: the edges are inside). A gate belongs to the dataset it was drawn
on and is never carried to another.
"""

from __future__ import annotations

from agent.protocol import Gate, GateChange, Refused, need
from review.core.channel_state_controller import metric_options
from review.data.metric_labels import METRIC_KEY_TO_LABEL, METRIC_LABEL_TO_KEY, split_metric_col
from review.domain.gates import norm_gate
from review.domain.size_classes import is_class_ratio_column, shape_column_label

from ._stats_page import channel_entries

_AXES = ("x", "y")
_BOUNDS = ("x_min", "x_max", "y_min", "y_max")
_KEYS = dict(zip(_BOUNDS, ("x0", "x1", "y0", "y1"), strict=True))


def every_gate(ctx) -> list[dict]:
    """Each gate of the dataset, used or not, with what it does now."""
    gating = ctx.state.cell_gating
    return [{"name": name_of(g), **{axis: _value(g.get(f"{axis}_col")) for axis in _AXES}, **_bounds(g),
             "says_which_cells_count": gating.use_scatter_gates and _chosen(g, gating.gating_choices),
             "makes_a_cell_on": gating.use_scatter_thresh and _chosen(g, gating.thresh_choices)}
            for g in gating.scatter_gates]


def name_of(gate: dict) -> str:
    return str(gate.get("name") or "")


def _chosen(gate: dict, choices) -> bool:
    return choices is None or name_of(gate) in choices


def _bounds(gate: dict) -> dict[str, float]:
    box = norm_gate(gate)
    return {name: box[key] for name, key in _KEYS.items()}


def _value(column: str | None) -> dict:
    """A gate's axis as a request gives one: the channel and its property."""
    parts = split_metric_col(column or "")
    return {"channel": parts[0], "property": METRIC_KEY_TO_LABEL.get(parts[1], parts[1])} if parts else {
        "channel": column, "property": None}


def edit(ctx, *, add: list[Gate], change: list[GateChange], remove: list[str]) -> list[str]:
    """Make the edits on the dataset's gates in the app's state, or :class:`Refused`. The answer says each in a sentence."""
    gating, said = ctx.state.cell_gating, []
    there = [name_of(g) for g in gating.scatter_gates]
    named = [*(c.name for c in change), *remove]
    for name in named:
        need(name, there, "gate")
    if twice := sorted({n for n in named if named.count(n) > 1}):
        raise Refused(f"{', '.join(map(repr, twice))} is changed in two ways that cannot both be made.")
    gates = [dict(g) for g in gating.scatter_gates if name_of(g) not in remove]
    said += [f"Gate {name!r} was removed." for name in remove]
    renames = {}
    for asked in change:
        said.append(_change(next(g for g in gates if name_of(g) == asked.name), asked, renames))
    for gate in made(ctx, add):
        gates.append(gate)
        said.append(f"Gate {gate['name']!r} was added: a cell is inside it when {in_words(gate)}.")
    if any(not n for n in renames.values()):
        raise Refused("A gate needs a name.")
    _need_one_of_each(gates)
    gating.scatter_gates = gates
    for choices, switch in (("gating_choices", "use_scatter_gates"), ("thresh_choices", "use_scatter_thresh")):
        held = getattr(gating, choices)
        kept = None if held is None else {renames.get(n, n) for n in held if n not in remove}
        # With the last gate it used gone, a layer would leave out every cell, or call none ON.
        if getattr(gating, switch) and not (gates if kept is None else kept):
            setattr(gating, switch, False)
            kept = None
            said.append("No gate is left that says which cells count." if switch == "use_scatter_gates" else
                        "No gate is left that makes a cell ON.")
        setattr(gating, choices, kept)
    return said


def _change(gate: dict, asked: GateChange, renames: dict[str, str]) -> str:
    moved = {name: value for name in _BOUNDS if (value := getattr(asked, name)) is not None}
    if not moved and asked.new_name is None:
        raise Refused(f"Nothing was asked of gate {asked.name!r}: give a bound or a new_name.")
    box = {**_bounds(gate), **moved}
    _need_a_box(asked.name, box)
    gate.update({_KEYS[name]: float(value) for name, value in box.items()})
    said = []
    if asked.new_name is not None:
        renames[asked.name] = gate["name"] = asked.new_name.strip()
        said.append(f"Gate {asked.name!r} is now called {gate['name']!r}.")
    if moved:
        said.append(f"A cell is inside gate {gate['name']!r} when {in_words(gate)}.")
    return " ".join(said)


def made(ctx, asked: list[Gate]) -> list[dict]:
    """The gates of a request as the page keeps one."""
    gates = [_made(ctx, new) for new in asked]
    if any(not g["name"] for g in gates):
        raise Refused("A gate needs a name.")
    _need_one_of_each(gates)
    return gates


def _need_one_of_each(gates: list[dict]) -> None:
    names = [name_of(g) for g in gates]
    if twice := sorted({n for n in names if names.count(n) > 1}):
        raise Refused(f"There would be two gates called {', '.join(map(repr, twice))}. Give another name.")


def _made(ctx, new: Gate) -> dict:
    _need_a_box(new.name, {name: getattr(new, name) for name in _BOUNDS})
    gate = {_KEYS[name]: float(getattr(new, name)) for name in _BOUNDS}
    columns = {f"{axis}_col": _column(ctx, getattr(new, axis), getattr(new, f"{axis}_property"), axis) for axis in _AXES}
    if columns["x_col"] == columns["y_col"]:
        raise Refused(f"Gate {new.name!r} has the same value on both axes, which is a cutoff and not a gate.")
    # No wells: a gate holds in every well, and those a person had on screen say only what they saw.
    return {**gate, **columns, "name": new.name.strip(), "wells": []}


def _column(ctx, channel: str, label: str, axis: str) -> str:
    need(channel, channel_entries(ctx), f"channel on {axis}")
    if channel not in ctx.state.channel.fluor_channels:
        if is_class_ratio_column(channel):
            raise Refused(f"{shape_column_label(channel)} is one number for a well or a group and not a value of each cell, so no gate "
                          "can be on it.")
        return channel
    offered = {o.value: METRIC_LABEL_TO_KEY[o.value] for o in metric_options(
        ctx, channel_entry=channel.upper(), smfish_channel=channel) if o.enabled}
    column = f"{channel}_{offered[need(label, list(offered), f'property on {axis}')]}"
    if not any(column in s.columns for s in ctx.state.dataset.summaries.values()):
        raise Refused(f"This dataset's tables have no {label} of {channel}, so no gate can be on it.")
    return column


def _need_a_box(name: str, box: dict[str, float]) -> None:
    for axis in _AXES:
        low, high = box[f"{axis}_min"], box[f"{axis}_max"]
        if not low < high:
            raise Refused(f"{axis}_min of gate {name!r} ({low:g}) has to be below its {axis}_max ({high:g}).")


def in_words(gate: dict) -> str:
    box = norm_gate(gate)
    return " and ".join(f"its {_axis_words(gate[f'{axis}_col'])} is from {box[f'{axis}0']:g} to {box[f'{axis}1']:g}" for axis in _AXES)


def _axis_words(column: str) -> str:
    value = _value(column)
    return value["channel"] if value["property"] in (None, "Mean Intensity") else f"{value['channel']} ({value['property']})"
