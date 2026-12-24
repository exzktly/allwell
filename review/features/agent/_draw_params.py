"""Which params each plot takes, and whether a request's are ones it can draw.

Two steps, both before anything is touched: :func:`check_shape` needs no dataset, :func:`check_names` checks every name
against the open one. A param the kind does not use is refused by name — a setting that was silently dropped comes back
as a plausible picture of something else.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from agent.protocol import DrawPlot, Refused, need
from domain.tp_match import tp_close
from util.timepoint import hours_label

#: The resolutions worth sending: below the first nothing reads, above the second one figure is tens of megabytes.
DPI_RANGE = (30, 300)
#: ``heatmap/models.PLATE_DEFAULT_NAME``: the layout Heat Map makes from the plate when it is the one named.
PLATE_LAYOUT = "Plate (default)"


def check_dpi(dpi: int) -> None:
    low, high = DPI_RANGE
    if not low <= dpi <= high:
        raise Refused(f"dpi must be from {low} to {high}, not {dpi}.")


@dataclass(frozen=True)
class KindSpec:
    """What one plot takes. A ``no_*`` sentence says why the plot does not use that param; empty means it does."""

    no_groups: str = ""
    no_timepoints: str = ""
    no_replicate_unit: str = ""
    #: It draws exactly one timepoint, so a dataset with several must have one named.
    one_timepoint: bool = False
    needs_channel_y: bool = False
    needs_variable: bool = False


KINDS: dict[str, KindSpec] = {
    "Bar Plots": KindSpec(),
    "Line Graphs": KindSpec(no_timepoints="it always draws every timepoint of the dataset"),
    "Distribution": KindSpec(one_timepoint=True, no_replicate_unit="it pools the cells of a group's wells"),
    "Scatter Plot": KindSpec(needs_channel_y=True, no_replicate_unit="it draws one point per cell"),
    "Heat Map": KindSpec(one_timepoint=True, no_groups="it draws the plate layout, one square per well"),
    "Response Curves": KindSpec(needs_variable=True),
}


@dataclass(frozen=True)
class Offered:
    """What the open dataset has, as far as a request can name it."""

    channels: list[str]
    wells: list[str]
    timepoints: list[float]
    variables: list[str]
    #: Why an hour that is none of *timepoints* is known all the same, or ``""``.
    known_hour: Callable[[float], str] = lambda _hours: ""


def _unused(kind: str, param: str, why: str) -> Refused:
    return Refused(f"{kind} does not use {param}: {why}. Leave it out.")


def check_shape(params: DrawPlot) -> KindSpec:
    """Refuse a request that no dataset could answer."""
    need(params.kind, KINDS, "kind")
    spec, kind = KINDS[params.kind], params.kind
    check_dpi(params.dpi)
    if params.groups and spec.no_groups:
        raise _unused(kind, "groups", spec.no_groups)
    if params.timepoints_h and spec.no_timepoints:
        raise _unused(kind, "timepoints_h", spec.no_timepoints)
    if params.replicate_unit is not None and spec.no_replicate_unit:
        raise _unused(kind, "replicate_unit", spec.no_replicate_unit)
    if params.channel_y is not None and not spec.needs_channel_y:
        raise _unused(kind, "channel_y", "it draws one channel")
    if params.variable is not None and not spec.needs_variable:
        raise _unused(kind, "variable", "only Response Curves has a sample variable on its x axis")
    if spec.needs_channel_y and params.channel_y is None:
        raise Refused(f"{kind} needs channel_y, the channel on its y axis.")
    if spec.needs_variable and params.variable is None:
        raise Refused(f"{kind} needs variable, the numeric sample variable on its x axis.")
    if spec.one_timepoint and len(params.timepoints_h) > 1:
        raise Refused(f"{kind} draws one timepoint; timepoints_h names {len(params.timepoints_h)}.")
    _check_groups(params.groups)
    return spec


def _check_groups(groups: Iterable) -> None:
    seen: set[str] = set()
    for i, group in enumerate(groups):
        name = group.name
        if not name.strip() or name != name.strip():
            raise Refused(f"groups[{i}] needs a name without spaces around it, not {name!r}.")
        if name in seen:
            raise Refused(f"Two groups are named {name!r}. Give each its own name.")
        seen.add(name)
        if not group.wells:
            raise Refused(f"Group {name!r} has no wells.")
        twice = sorted({w for w in group.wells if group.wells.count(w) > 1})
        if twice:
            raise Refused(f"Group {name!r} lists {', '.join(twice)} more than once.")


def check_names(params: DrawPlot, offered: Offered) -> list[float]:
    """Refuse a name the dataset does not have; the timepoints to draw, as the dataset spells them."""
    need(params.channel, offered.channels, "channel")
    if params.channel_y is not None:
        need(params.channel_y, offered.channels, "channel_y")
    for group in params.groups:
        for well in group.wells:
            need(well, offered.wells, f"well in group {group.name!r}")
    if params.variable is not None:
        need(params.variable, offered.variables, "numeric variable")
    if not offered.timepoints:
        raise Refused("This dataset has no timepoints, so there is nothing to draw.", [])
    if not params.timepoints_h:
        if KINDS[params.kind].one_timepoint and len(offered.timepoints) > 1:
            raise Refused(f"{params.kind} draws one timepoint, so timepoints_h must name one. "
                          f"Available: {', '.join(f'{t:g}' for t in offered.timepoints)}.", list(offered.timepoints))
        return list(offered.timepoints)
    return named_timepoints(params.timepoints_h, offered)


def named_timepoints(given: list[float], offered: Offered) -> list[float]:
    """*given* as the dataset spells them, in order."""
    chosen = []
    for asked in given:
        hit = next((t for t in offered.timepoints if tp_close(t, asked)), None)
        if hit is None:
            if why := offered.known_hour(asked):
                raise Refused(why, list(offered.timepoints))
            need(asked, offered.timepoints, "timepoint")
        if hit in chosen:
            raise Refused(f"timepoints_h names {hours_label(asked)} more than once.")
        chosen.append(hit)
    return sorted(chosen)
