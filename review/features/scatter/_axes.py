"""What the Scatter page's eight axis pickers offer and show, as functions of the state.

The per-cell page and the per-well aggregate page each pick a Channel and a Property for X and for Y. The choices are
``ScatterState`` fields (``ch_x``, ``metric_x``, ``ch_y``, ``metric_y`` and their ``agg_`` twins), the lists are
``ui.controls.spec.Option`` lists built here from the dataset, and every reader — the redraws, the cell scope, the
export, the saved view — asks these functions for the value in force rather than a widget:

* a Channel is the stored one while it is on offer, else the page's default for the axis (X the first, Y the second);
* a Property is the stored one while it is on offer, else the active metric's (``channel_state_controller.metric_choice``).

Qt-free.
"""

from __future__ import annotations

from review.core import channel_state_controller as csc
from review.core.channel_state_controller import HEADER_PREFIX, ratio_label_for
from review.data.metric_labels import METRIC_LABEL_TO_KEY, SYNTHETIC_METRIC_LABEL_TO_KEY
from review.domain.size_classes import is_class_ratio_column, shape_column_label
from review.features.scatter import _observations
from ui.controls.spec import Option

SHAPE_HEADER = "Shape Features"


def _state_field(axis: str, kind: str, agg: bool) -> str:
    """``ScatterState``'s field for *axis* (``"x"`` / ``"y"``): ``ch_x`` / ``metric_x``, ``agg_`` for the aggregate."""
    return f"{'agg_' if agg else ''}{kind}_{axis}"


def _header(label: str) -> Option:
    return Option(HEADER_PREFIX + label, f"— {label} —", enabled=False)


def channel_options(ctx, agg: bool) -> list[Option]:
    """The Channel list of the page: the fluorescence channels and the ratios inline (upper-case, as the rest of the
    app shows them). The per-cell page adds the shape-feature virtual channels under a header — each point is a cell,
    so morphology is a natural axis — and, on a nanowell plate, each cell's own nanowell's metrics under another; the
    aggregate keeps fluorescence and ratios only (its stat-string aggregation has no shape-feature path)."""
    channels = list(ctx.state.channel.fluor_channels) if ctx.state.channel.fluor_channels else ["gfp"]
    inline = [str(c).upper() for c in channels] + [ratio_label_for(ctx, r) for r in ctx.state.channel.ratio_metrics]
    out = [Option(label, label) for label in inline]
    if agg:
        return out
    shapes = [shape_column_label(c) for c in (ctx.state.channel.shape_features or []) if not is_class_ratio_column(c)]
    if shapes:
        out.append(_header(SHAPE_HEADER))
        out += [Option(label, label) for label in shapes]
    nanowell = list(_observations.cell_nanowell_entries(ctx))
    if nanowell:
        out.append(_header(_observations.CELL_NANOWELL_SECTION))
        out += [Option(label, label) for label in nanowell]
    return out


def _selectable(options: list[Option]) -> list[str]:
    return [o.value for o in options if o.enabled]


def axis_channel(ctx, axis: str, agg: bool = False) -> str:
    """The Channel entry in force for *axis*: the stored one while it is on offer, else the page's default (X the
    first entry, Y the second when there is one)."""
    selectable = _selectable(channel_options(ctx, agg))
    value = str(getattr(ctx.state.scatter, _state_field(axis, "ch", agg)) or "")
    if value in selectable:
        return value
    if not selectable:
        return ""
    return selectable[0 if axis == "x" or len(selectable) == 1 else 1]


def metric_options(ctx, axis: str, agg: bool = False) -> list[Option]:
    """The Property list for *axis*'s channel: a calculated value's single entry, or every metric (the aggregate
    adds the fraction and the events count), with ``smFISH Count`` greyed — and saying why — where the channel has no
    count column."""
    channel = axis_channel(ctx, axis, agg)
    return csc.metric_options(ctx, channel_entry=channel, smfish_channel=channel, include_fraction=agg)


def axis_metric_label(ctx, axis: str, agg: bool = False) -> str:
    """The Property label in force for *axis*."""
    stored = str(getattr(ctx.state.scatter, _state_field(axis, "metric", agg)) or "")
    return csc.metric_choice(ctx, stored, metric_options(ctx, axis, agg))


def axis_metric_key(ctx, axis: str, agg: bool = False) -> str:
    """The metric key of *axis*'s Property (``mean_intensity``, or the aggregate's synthetic fraction / events)."""
    label = axis_metric_label(ctx, axis, agg)
    if agg and label in SYNTHETIC_METRIC_LABEL_TO_KEY:
        return SYNTHETIC_METRIC_LABEL_TO_KEY[label]
    return METRIC_LABEL_TO_KEY.get(label, "mean_intensity")


def reconcile(ctx, agg: bool) -> None:
    """Write the channels in force into the state, so a list that changed under a stored pick leaves the state saying
    what is shown (the stored Property is kept: it is read through :func:`axis_metric_label`)."""
    for axis in ("x", "y"):
        setattr(ctx.state.scatter, _state_field(axis, "ch", agg), axis_channel(ctx, axis, agg))
