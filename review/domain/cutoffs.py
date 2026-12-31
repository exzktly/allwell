"""The gates and ON cutoffs in force, read from the typed state: which floor, which cutoff, for which column.

Every plot, statistic and export asks here, so that they cannot disagree. Nothing here writes; the handlers that
change a cutoff are in ``review.core.channel_state_controller``.
"""

from __future__ import annotations

from review.data.metric_labels import split_metric_col
from review.domain.gating_state import (
    COUNT_BANK, SPOTS3D_BANK, CutoffBank, count_bank_for_metric, default_thresh_frac_on, fluor_gate_for,
    fluor_gate_in_force, resolve_gate_key,
)
from review.domain.metric_registry import (
    CUTOFF_COUNT, CUTOFF_NONE, count_metric_of_column, cutoff_kind_for_column,
)
from review.domain.ratio_models import is_ratio_key


def get_all_fluor_gates(ctx) -> dict[str, float]:
    """The FluorGating floors **in force**, per loaded channel (``0.0`` = off).

    Returns a dict mapping channel name -> gate threshold, e.g., {"gfp": 10.0, "mcherry": 20.0}.
    Used by aggregate_with_threshold_df to apply consistent gating across all channels.

    While scatter gates define inclusion every value is off
    (``domain.gating_state.fluor_gate_in_force``): the floors are replaced in
    that mode, so an aggregate that still applied the stored one counted a
    smaller population than the Cell Gating tab reports. What the tab holds —
    for saving — is :func:`stored_fluor_gates`.

    A8 teardown: pure typed state (post-R6 the values live on
    ``ctx.state.cell_gating``), so it takes ``ctx`` — the shared render leaf every
    plot's gating reads."""
    return {
        channel: get_fluor_gate(ctx, channel)
        for channel in ctx.state.channel.fluor_channels
    }


def stored_fluor_gates(ctx) -> dict[str, float]:
    """The FluorGating floors the Cell Gating tab **holds**, whatever the inclusion mode.

    For persistence only: a block saved while scatter gates define inclusion
    must still carry the floors, or switching the mode back after a reload
    would find them gone. Nothing that filters cells reads this — that is
    :func:`get_all_fluor_gates`."""
    return {
        channel: fluor_gate_for(ctx.state.cell_gating, channel)
        for channel in ctx.state.channel.fluor_channels
    }


def seg_channel_token_of(ctx) -> str:
    """The dataset's nuclear/segmentation channel token, or ``""``.

    An empty token means "no channel is the nuclear one". The token is seeded from ``pipeline_info.json``'s
    ``nuclear_token`` by :func:`recalculate_threshold`.
    """
    channel_state = ctx.state.channel
    return str(channel_state.seg_channel_token or "")


def _gating_row_key(ctx, channel: str) -> str:
    """The Cell Gating row key *channel* is stored under (``gating_state.resolve_gate_key``)."""
    return resolve_gate_key(ctx.state.cell_gating, channel)


def get_thresh_frac_on(ctx, channel: str | None = None) -> float:
    """Get ThreshFracOn threshold. Uses active channel if not specified.

    This is the ON cutoff for the *fluorescence-intensity* metrics only; the
    integer count metrics carry their own (:func:`get_thresh_count_on`), and
    neither is reached directly by a plot path — they go through
    :func:`on_cutoff_for_column`.

    A8 teardown: pure typed state, so it takes ``ctx``. Post-R6 the per-channel
    ThreshFracOn cutoffs live on the ``CellGatingState`` slice; a channel with no
    configured cutoff falls back to its default — 50.0 for a readout channel,
    0.0 for the nuclear/segmentation channel, per
    :func:`review.domain.gating_state.default_thresh_frac_on`."""
    if channel is None:
        channel = ctx.state.channel.active_channel
    key = _gating_row_key(ctx, channel)
    tf = ctx.state.cell_gating.thresh_frac_on
    if key in tf:
        return tf[key]
    if not ctx.state.cell_gating.starting_cutoffs:
        return float("-inf")
    return default_thresh_frac_on(channel, seg_channel_token_of(ctx))


def _get_count_cutoff(ctx, bank: CutoffBank, channel: str | None = None) -> float:
    """The ON cutoff of a count *bank* for a channel (the active one by default); the one reader behind
    :func:`get_thresh_count_on` and :func:`get_thresh_spots3d_on`.

    A channel with no configured cutoff falls back to the bank's default, which sits below the minimum a tally can take so
    every cell, including the zero-spot ones, is in the ON population.

    Read defensively: this is reached from leaves whose unit tests stand the cell-gating slice up as a minimal namespace
    carrying only the map they need.
    """
    if channel is None:
        channel = ctx.state.channel.active_channel
    key = _gating_row_key(ctx, channel)
    stored = getattr(ctx.state.cell_gating, bank.values_attr, None) or {}
    if key in stored:
        return float(stored[key])
    return bank.default(channel, "")


def get_thresh_count_on(ctx, channel: str | None = None) -> float:
    """Get ThreshCountOn — the ON cutoff for the integer *count* metrics (the voxel count): a cell is "on" when its spot
    tally exceeds this. See :func:`_get_count_cutoff`."""
    return _get_count_cutoff(ctx, COUNT_BANK, channel)


def get_thresh_spots3d_on(ctx, channel: str | None = None) -> float:
    """Get ThreshSpots3DOn — the ON cutoff for the 3-D spot count (``<channel>_smfish_spots3d``), kept apart from
    :func:`get_thresh_count_on` because a cell's voxels and the spots they form are tallies of different things. See
    :func:`_get_count_cutoff`."""
    return _get_count_cutoff(ctx, SPOTS3D_BANK, channel)


def count_cutoff_for_metric(ctx, metric_key: str, channel: str | None = None) -> float:
    """The count cutoff of *metric_key* (``smfish_spots3d`` reads its own; any other count metric reads ThreshCountOn)."""
    return _get_count_cutoff(ctx, count_bank_for_metric(metric_key), channel)


def _names_a_ratio(val_col) -> bool:
    return isinstance(val_col, str) and is_ratio_key(val_col)


def on_cutoff_for_column(ctx, val_col: str, *, channel: str | None = None) -> float:
    """The ON cutoff *val_col* is measured against — the one resolver.

    Every aggregate plot path (bar, line, scatter-aggregate, heatmap, stats,
    export) reduces its values through ``value > cutoff``, and each used to pick
    that cutoff for itself. They disagreed: a spot tally was handed the channel's
    fluorescence cutoff, which starts at 50.0 and sits above the entire range a
    count can occupy, so the ON population came back empty and the plot drew
    nothing at all.

    ``cutoff_kind_for_column`` classifies the column and this turns the answer
    into a number: shape/morphology keeps every cell, counts read their own cutoff (ThreshCountOn for the voxel count,
    ThreshSpots3DOn for the 3-D spot count), intensities read ThreshFracOn. ``tests/test_on_cutoff_sweep.py`` fails when a
    path reaches for one of those accessors directly instead.

    ``channel`` defaults to the token carried by the column itself, so a caller
    holding a per-axis channel (the scatter-aggregate tab) passes it and the ones
    following the app's active channel need not.

    A ratio's key names itself: its cutoff is the one Cell Gating keeps for the
    ratio, or the starting value with none saved, whichever channel is active.
    The aggregate scatter alone handles a ratio in front of this resolver.
    """
    kind = cutoff_kind_for_column(val_col)
    if kind == CUTOFF_NONE:
        return -1.0
    if channel is None:
        parts = split_metric_col(val_col) if isinstance(val_col, str) else None
        channel = val_col if _names_a_ratio(val_col) else parts[0] if parts else ctx.state.channel.active_channel
    if kind == CUTOFF_COUNT:
        return count_cutoff_for_metric(ctx, count_metric_of_column(val_col), channel)
    return get_thresh_frac_on(ctx, channel)


def get_fluor_gate(ctx, channel: str) -> float:
    """The FluorGating floor in force for a channel (``0.0`` = off).

    A8 teardown: reads the typed ``CellGatingState`` slice (post-R6), so it takes
    ``ctx``. The slice defaults an unset channel to 0.0 (gate off) — the same
    value the old tab-not-built guard returned — independent of whether the
    lazily-built Cell Gating tab exists. Off for every channel while scatter
    gates define inclusion, like :func:`get_all_fluor_gates`."""
    return fluor_gate_in_force(ctx.state.cell_gating, channel)
