"""Whose ON cutoff a figure or test uses: the dataset's, or the one All-Well starts every channel at.

A readout channel or a ratio with none saved starts at 50, the nuclear channel at 0, on every page and so in every answer.
The answer has to say which it was. The Cell Gating page writes the starting number into the live state for each channel it
lists, so being in the state does not make a cutoff the dataset's. It is the dataset's when it is another number, or when it
was set to that one (``CellGatingState.own_cutoffs``), by a person or by a request (``_cell_rules``).
"""

from __future__ import annotations

import math

from review.core.channel_state_controller import on_cutoff_for_column, seg_channel_token_of
from review.domain.gating_state import CUT_SYMBOL, count_bank_for_metric, default_thresh_frac_on, resolve_gate_key
from review.domain.metric_registry import CUTOFF_COUNT, cutoff_kind_for_column


def starting_cutoff(ctx, channel: str) -> float:
    return default_thresh_frac_on(channel, seg_channel_token_of(ctx))


def own_cutoff(ctx, channel: str) -> float | None:
    """The intensity above which a cell of *channel* is ON, when this dataset or the request being answered has one of its own;
    ``None`` when neither has, and :func:`starting_cutoff` is in force."""
    gating = ctx.state.cell_gating
    key = resolve_gate_key(gating, channel)
    held = gating.thresh_frac_on.get(key)
    if held is None or (key not in gating.own_cutoffs and math.isclose(held, starting_cutoff(ctx, channel), abs_tol=1e-9)):
        return None
    return float(held)


def none_saved(ctx, channel: str) -> str:
    """The sentence for a cutoff that is All-Well's own, or ``""`` where the dataset or the request has one."""
    if own_cutoff(ctx, channel) is not None:
        return ""
    agent = ctx.state.feature_slice("agent")
    changes = agent.asked.changes if agent is not None and agent.asked is not None else ()
    if any(c["rule"] == "on_cutoffs" and c["channel"] == channel and c["saved"] is not None for c in changes):
        return f"The saved ON cutoff for {channel} was left out of this request, so the one All-Well starts it at is in force."
    return f"This dataset has no ON cutoff saved for {channel}, so the one All-Well starts it at, {starting_cutoff(ctx, channel):g}, is in force."


def on_in_words(ctx, channel: str, metric: str) -> tuple[float | None, list[str]]:
    """``(the cutoff, what to say of it)`` for a figure of *channel*'s *metric*: ``None`` for a value no cell is ON or OFF by."""
    if channel in ctx.state.channel.fluor_channels and cutoff_kind_for_column(f"{channel}_{metric}") == CUTOFF_COUNT:
        bank = count_bank_for_metric(metric)
        cutoff = float(on_cutoff_for_column(ctx, f"{channel}_{metric}"))
        if cutoff <= bank.default(channel):
            return None, [f"No {bank.quantity} cutoff is set for {channel}, so every cell is ON."]
        return cutoff, [f"A cell is ON when its {channel} {bank.quantity} is {CUT_SYMBOL} {cutoff:g}."]
    if channel not in (*ctx.state.channel.fluor_channels, *ratio_keys(ctx)):
        return None, [f"{channel} has no ON cutoff."]
    own = own_cutoff(ctx, channel)
    cutoff = starting_cutoff(ctx, channel) if own is None else own
    return cutoff, [f"A cell is ON when its {channel} is {CUT_SYMBOL} {cutoff:g}.", *filter(None, [none_saved(ctx, channel)])]


def ratio_keys(ctx) -> list[str]:
    """The dataset's ratios as a request names them (``ratio:<name>``)."""
    return [ratio.key() for ratio in ctx.state.channel.ratio_metrics or ()]
