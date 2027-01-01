"""What the Bar tab is drawing, as a :class:`CellScope`.

Bar is the tab with three row-set producers — per-well, grouped, and FOV-pooled
(``collect.py``) — and they do not agree: on a missing gate-channel column the
aggregation drops the whole well while the FOV-pooled collector keeps it and
skips that gate. Under the export's rule that divergence needs no resolution.
The rows are the tab's cell population either way; the disagreement shows up as
``plot_in_population = 0`` for that well, and the scope block records that a
gate channel was missing.

The violin and beeswarm overlays are the reason the exported set is wider than
the aggregation's. They draw from the inclusion mask, a timepoint match and a
finite value — **no ``area_px`` check and no per-channel cutoffs**
(``_pooled.column_cells``) — which is exactly the population this module
exports. So the file holds what the overlay draws, and ``plot_in_population``
marks the narrower set the bars were computed from.

This module is a ``_compute`` leaf rather than ``collect.py`` because
``barplot/collect.py`` already exists and owns the drawing-side collection; the
same name is used in every feature package that contributes a scope.
"""

from __future__ import annotations

from review.domain.cutoffs import on_cutoff_for_column
from review.features.barplot._per_cell_mode import per_cell_mode
from review.features.barplot.collect import resolve_bar_timepoints
from review.domain.stats_compute import _thresh_on_col
from review.features.export.cell_scope_compute import CellScope, scope_from_ctx


def cell_scope(ctx, *, val_col: str | None = None,
               timepoints: tuple[float, ...] | None = None, per_cell_overlay: bool | None = None) -> CellScope:
    """
    *val_col*, *timepoints* and *per_cell_overlay* (whether the figure draws the cells themselves) override what
    this tab would read off its own
    controls. They exist for Batch Export, which draws the same figure from its
    **own** column and its own ticked timepoints: reading the tab's there wrote
    a per-cell file describing the plot on screen, filed beside — and named
    for — a figure of something else. Both default to the tab's own answer, so
    the tab's call is unchanged.
    """

    val_col = val_col or ctx.state.channel.active_val_col
    if timepoints is None:
        try:
            timepoints = tuple(float(t)
                               for t, _label in resolve_bar_timepoints(ctx))
        except (TypeError, ValueError):
            timepoints = ()
    else:
        timepoints = tuple(float(t) for t in timepoints)

    overlay_on = bool(per_cell_mode(ctx.state.bar)) if per_cell_overlay is None else per_cell_overlay
    drawn = (
        "every exported row (the beeswarm/violin/histogram overlay is drawing them)"
        if overlay_on else "plot_in_population=1"
    )
    return scope_from_ctx(
        ctx,
        plot="bar",
        val_col=val_col,
        threshold=float(on_cutoff_for_column(ctx, val_col)),
        timepoints=timepoints,
        include_gate=True,
        tp_fallback=True,
        on_col=_thresh_on_col(ctx),
        notes=(
            ("drawn statistic",
             "bar height is the mean of the value column over "
             "plot_above_threshold=1 within plot_in_population=1"),
            ("overlay", drawn),
            ("replicate sets",
             "a set's bar is the mean of its wells' means with a cross-well SD "
             "(ddof=1); group by well_label to reproduce it"),
        ),
    )
