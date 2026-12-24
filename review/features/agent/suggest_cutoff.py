"""``agent.suggest_cutoff``: the ON cutoff that best separates a positive from a negative control well.

It asks Cell Gating's optimizer (``home/cell_gating/optimize_compute``, which the page's window runs too) and answers what
the window shows. The window applies its answer to the dataset; here nothing is changed, and ``save_cell_rules`` saves the
number as a request of its own.
"""

from __future__ import annotations

from importlib import import_module

from agent.protocol import Refused, SuggestCutoff, need
from domain.tp_match import tp_close
from review.core.lazy import lazy_names
from review.domain.gating_state import CUT_SYMBOL
from util.timepoint import label as timepoint_label

from ._cutoffs import own_cutoff
from .compare import timepoint_of

_OPTIMIZER = "review.features.home.cell_gating.optimize_compute"
_channels, _refusal, _fitted, _scan, _cutoff_of, _timepoints = lazy_names(
    _OPTIMIZER, "channels", "refusal", "fitted_range", "scan", "cutoff_of", "timepoints_of")
_in_words = lazy_names("review.features.home.cell_gating.gating_compute", "format_optimizer_result")[0]
_members = lazy_names("review.core.fold_change_controls_view", "_all_member_labels")[0]


def suggest_cutoff(ctx, params: SuggestCutoff) -> dict:
    """The optimizer's answer for *params*, or :class:`Refused` in its own words."""
    channel, wells = params.channel, (params.positive_well, params.negative_well)
    need(channel, [key for key, _label in _channels(ctx)], "channel")
    for well in wells:
        need(well, sorted(ctx.state.dataset.well_paths), "well")
    if said := _refusal(channel, *wells, steps=params.max_points, weight=params.specificity_weight):
        raise Refused(_plain(said, wells))
    timepoint = None if params.timepoint_h is None else _token(ctx, wells, timepoint_of(ctx, params.timepoint_h))
    low, high = _range(ctx, params, wells, timepoint)
    fold_change = _fold_change(ctx, params, wells)
    try:
        result, inputs, note = _scan(ctx, channel, *wells, lo=low, hi=high, steps=params.max_points,
                                     weight=params.specificity_weight, timepoint=timepoint, fold_change=fold_change)
    except ValueError as exc:
        raise Refused(f"No cutoff of {channel} from {low:g} to {high:g} can be suggested: {_plain(str(exc), wells)}") from exc
    if params.control is not None and "ctrl_values" not in inputs:
        raise Refused(f"{params.control} has no cell measured in {channel} there, so nothing can be normalized to it.")
    cutoff, normalized = _cutoff_of(result), result.k_a is None
    return {
        "channel": channel, "suggested_cutoff": cutoff,
        "positive_well": _arm(wells[0], result.k_a, result.n_a, result.frac_a, normalized),
        "negative_well": _arm(wells[1], result.k_b, result.n_b, result.frac_b, normalized),
        "separation": {"value": result.difference, "is": (
            "the difference of the two normalized shares, over the larger of them" if normalized else
            "the least difference between the two wells' shares ON that these cells support, at 95% confidence")},
        "cutoffs_that_do_as_well": {"number": result.tie_count, "from_lowest_to_highest": result.tie_span},
        "computed_from": {
            "timepoint_h": params.timepoint_h if timepoint is None else timepoint_of(ctx, params.timepoint_h),
            "tried_from": low, "tried_to": high, "specificity_weight": params.specificity_weight,
            "max_points": params.max_points, "normalized": note.strip(" ()") or None},
        "in_words": [f"A cell would be ON when its {channel} is {CUT_SYMBOL} {cutoff:g}.",
                     _in_words(result, *wells, taken="suggested")],
        "notes": [*_swapped(result, wells), *_notes(ctx, params)],
    }


def _swapped(result, wells) -> list[str]:
    """The optimizer refuses wells given the wrong way round, but not once their shares are normalized."""
    return [] if result.frac_a > result.frac_b else [
        f"At this cutoff {wells[0]}, the positive well, has the smaller share ON, so the two wells may be the wrong way round."]


def _notes(ctx, params: SuggestCutoff) -> list[str]:
    channel, own = params.channel, own_cutoff(ctx, params.channel)
    saved = (f"The dataset's saved ON cutoff for {channel} is {own:g}, and it is unchanged." if own is not None else
             f"The dataset has no ON cutoff saved for {channel}, and none was saved now.")
    out = [saved, "The cells of the two wells are counted whether or not a gate or floor of the dataset leaves them out. Those "
                  "that its quality filters or its choice of fields leave out are not counted."]
    if params.timepoint_h is None:
        out.append("All timepoints were taken together.")
    if channel not in ctx.state.channel.fluor_channels:
        out.append("A ratio's cutoff can be saved only by the person, on Cell Gating.")
    return out


def _arm(well: str, above: int | None, cells: int, share: float, normalized: bool) -> dict:
    return {"well": well, "cells": cells, **({"normalized_share_on": share} if normalized else {"cells_on": above, "share_on": share})}


def _range(ctx, params: SuggestCutoff, wells, timepoint) -> tuple[float, float]:
    fitted = _fitted(ctx, params.channel, *wells, timepoint) or (0.0, 1.0)       # with no value at all, the scan says so
    return tuple(own if asked is None else float(asked) for own, asked in zip(fitted, (params.value_min, params.value_max), strict=True))


def _token(ctx, wells, hours: float):
    """The timepoint as the optimizer names it; one that neither well has goes in as asked, for the scan to say so."""
    return next((t for t in _timepoints(ctx, list(wells)) if t[0] == "hours" and tp_close(t[1], hours)), ("hours", hours))


def _fold_change(ctx, params: SuggestCutoff, wells) -> dict:
    if params.baseline_first and params.baseline_h is not None:
        raise Refused("Give either baseline_h or baseline_first, not both.")
    baseline = params.baseline_first or params.baseline_h is not None
    for name, needs, there in (("control_operator", "a control", params.control is not None),
                               ("baseline_operator", "a baseline", baseline),
                               ("order", "a control and a baseline", params.control is not None and baseline)):
        if not there and getattr(params, name) != getattr(SuggestCutoff, name):
            raise Refused(f"{name} changes nothing without {needs}.")
    if params.control is not None:
        need(params.control, list(_members(ctx)), "control")
    first = import_module(_OPTIMIZER).FIRST_TIMEPOINT
    at = first if params.baseline_first else None if params.baseline_h is None else (
        _token(ctx, wells, timepoint_of(ctx, params.baseline_h)))
    if at is not None and params.timepoint_h is not None and at != first and tp_close(at[1], params.timepoint_h):
        raise Refused(f"The baseline and the timepoint are both {timepoint_label(at[1])}, so every share would be compared with itself.")
    return {"ctrl_label": params.control or "", "baseline": at, "op_ctrl": params.control_operator,
            "op_t0": params.baseline_operator, "order": params.order}


def _plain(said: str, wells) -> str:
    """The optimizer's reason with the wells by name and the arguments as the request has them."""
    for page, here in (("Well A", wells[0]), ("well A", wells[0]), ("Well B", wells[1]), ("well B", wells[1]),
                       (f"“{wells[1]}”", wells[1]), (f"“{wells[0]}”", wells[0]), ("“Max points”", "max_points"),
                       ("“Spec. weight”", "specificity_weight"), ("Min/Max", "value_min and value_max")):
        said = said.replace(page, here)
    return said[:1].upper() + said[1:] if said.startswith("choose") else said
