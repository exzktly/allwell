"""The per-cell modes of the Bar Plots figure — violin, histogram, beeswarm and the events panel beside them.

Each column's cells are read here (``_pooled.column_cells``), scaled by the fold change, and handed to ``renderer``.
The tab and Batch Export both draw through these functions.
"""

from __future__ import annotations

import logging
import math

import numpy as np

from core.safe import swallowed
from domain.tp_match import tp_close
from review.domain.cutoffs import get_all_fluor_gates
from review.core.plot_annotations import (
    LABEL_SPAN_HEADROOM as _LABEL_HEADROOM,
    value_label_settings,
)
from review.core.plot_style import (
    figure_prefs,
    follows_theme,
    mark_time_rescale,
    tokens_for,
    y_axis_is_log,
)
from review.core.weak_baseline_mark import marked_names
from review.data.metric_labels import (
    METRIC_KEY_TO_LABEL as _MLB,
    events_per_fov_title, events_total_title,
    fraction_title, spread_label, timepoint_title,
)
from review.domain.bar_colors import apply_bar_color_mode, mono_bar_color
from review.domain.selections_model import (
    color_for_replicate_set,
    color_for_well,
    well_display_label,
)
from review.domain.stats_compute import aggregate_well
from review.domain.time_rescale import format_scaled as _rescale_tp
from review.domain.time_rescale import rescale_for as _time_rescale_for
from review.domain import fold_change_pairing as _pairing_mod
from review.domain import plot_members as _members
from review.features.barplot import _annotations as _rel_annotations
from review.features.barplot import renderer as _draw
from review.features.barplot._annotations import label_bar
from review.features.barplot._bar_panels import threshold_words
from review.features.barplot._per_cell_mode import MODE_NAMES, per_cell_mode
from review.features.barplot._pooled import ColumnCells, column_cells, finish_columns
from review.features.barplot._pooled import release_previous as _release_previous
from review.features.barplot.collect import bar_err_settings, cluster_x_for_group_keys
from ui import theme
from util.timepoint import label as timepoint_label

_logger = logging.getLogger(__name__)


def draw_violin(
    ctx,
    ax_mean,
    ax_frac,
    wells: list[str],
    colors: list[str],
    xlabels: list[str],
    target_t,
    tp_str: str,
    threshold: float,
    *,
    xs: list[float] | None = None,
    group_keys: list[str] | None = None,
    cell_scale: dict[str, float] | None = None,
    bw: float | None = None,
    pool_groups: dict[str, list[str]] | None = None,
    fc_words=None,
) -> None:
    """KDE-smoothed distribution per well/group.

    *cell_scale*, when supplied, maps each well to a denominator the
    pre-threshold cell values are divided by. This is how the per-cell
    view participates in fold-change normalization — each well's
    distribution shifts to live on the fold-change axis. NaN denominator
    means "this well had no resolvable baseline" and the well is left
    blank with no violin shape.

    *bw* — explicit KDE bandwidth (matches the on-tab slider value /
    100). When None, falls back to the tab's Smooth setting
    (``BarPlotState.violin_smooth``); the batch export passes its own bw so
    the figure does not depend on the live tab's state.
    """
    try:
        from scipy.stats import gaussian_kde  # noqa: F401 — the violin's one dependency, checked before any read
    except ImportError:
        follows_theme(
            ax_mean.text(0.5, 0.5, "scipy required for violin plot",
                         transform=ax_mean.transAxes, ha="center", va="center",
                         color=tokens_for(ax_mean)[2], fontsize=theme.PlotType.body), muted=True)
        return
    if bw is None:
        bw = max(0.05, float(ctx.state.bar.violin_smooth) / 100.0)
    else:
        bw = max(0.05, float(bw))
    _draw_column_shapes(ctx, ax_mean, ax_frac, wells, colors, xlabels, target_t, tp_str, threshold,
                        xs=xs, group_keys=group_keys, cell_scale=cell_scale, pool_groups=pool_groups,
                        shape="violin", bw=bw, fc_words=fc_words)


def draw_histogram(
    ctx,
    ax_mean,
    ax_frac,
    wells: list[str],
    colors: list[str],
    xlabels: list[str],
    target_t,
    tp_str: str,
    threshold: float,
    *,
    xs: list[float] | None = None,
    group_keys: list[str] | None = None,
    cell_scale: dict[str, float] | None = None,
    bins: int | None = None,
    log: bool = False,
    pool_groups: dict[str, list[str]] | None = None,
    fc_words=None,
) -> None:
    """Each well/group's cells as a vertical histogram mirrored about its column (``review.domain.column_histogram``).

    Every column's bars sum to probability 1 and every column shares one set of bin edges and one width scale, so
    widths compare across columns. *bins* is the bin count (``BarPlotState.hist_bins`` when None; Batch Export passes
    its own); *log* spaces the bins in log space for a log value axis. A count metric bins on whole numbers unless a
    fold change rescales it. *cell_scale* and *pool_groups* are as for :func:`draw_violin`.
    """
    from review.domain.column_histogram import clamp_bins

    bins = clamp_bins(ctx.state.bar.hist_bins if bins is None else bins)
    _draw_column_shapes(ctx, ax_mean, ax_frac, wells, colors, xlabels, target_t, tp_str, threshold,
                        xs=xs, group_keys=group_keys, cell_scale=cell_scale, pool_groups=pool_groups,
                        shape="histogram", bins=bins, log=log, fc_words=fc_words)


def _draw_column_shapes(ctx, ax_mean, ax_frac, wells, colors, xlabels, target_t, tp_str, threshold, *, xs,
                        group_keys, cell_scale, pool_groups, shape: str, bw: float = 1.0, bins: int = 30,
                        log: bool = False, fc_words=None) -> None:
    """The violin's and the histogram's one column pass: read each column's cells (one pool open at a time), draw a
    column too small for a shape as dots, then draw the shapes, the fraction panel and the titles.

    The cells are collected before any shape is drawn because a histogram's bin edges and width scale are the whole
    figure's; only the sample each column draws is kept (``ColumnCells.vals``), never its pool."""
    # Properties → Colours. Resolved here rather than by each caller because
    # both the tab and the Batch Export panel reach these renderers with a
    # real ``ctx``, so one line covers both surfaces.
    from review.domain.metric_registry import CUTOFF_COUNT, cutoff_kind_for_column

    colors = apply_bar_color_mode(ctx.state.plot, colors)

    n = len(wells)
    bar_w = min(0.4, 3.0 / max(n, 1))

    if xs is None:
        xs = list(range(n))
    if isinstance(target_t, (list, tuple)):
        target_ts_per_col = [float(t) for t in target_t]
    else:
        target_ts_per_col = [float(target_t)] * n
    frac_vals: list[float] = []
    shapes: list[tuple] = []        # (x, colour, values drawn, median of every cell)
    of: list[dict] = []             # what each shape is of, for ``column_histogram.note_counts``
    weak = [False] * n              # the columns whose baseline is smaller than its own SEM
    used: list[tuple] = []          # (column, its baseline's timepoint) for each column drawn under a fold change

    columns: list[ColumnCells] = []
    try:
        for i, (lbl, color) in enumerate(zip(wells, colors)):
            col_tp = target_ts_per_col[i] if i < len(target_ts_per_col) else target_ts_per_col[0]
            _release_previous(columns)
            cells = column_cells(ctx, lbl, pool_groups, col_tp, threshold)
            columns.append(cells)
            vals, n_total, n_above = cells.vals, cells.n_total, cells.n_above
            spec = None

            frac_vals.append(n_above / n_total if n_total else float("nan"))

            # Apply fold-change scaling to the per-cell values (above-threshold
            # set only). The threshold filter ran on raw values above, so we
            # scale post-filter — that keeps the "above-threshold" semantics
            # consistent across the bar / line / violin renderers. ``cell_scale``
            # is a ``scale_for(well, tp)`` resolver: it honours the per-axis
            # operator / order / baseline-tp of the bars (audit S1) at this
            # column's own timepoint (S3).
            if cell_scale is not None:
                from review.domain import fold_change as _fc
                spec = cell_scale(lbl, col_tp)
                if spec.missing:
                    # Baseline unresolved — render a blank slot instead of
                    # misleading raw values. The fraction panel below is
                    # deliberately unaffected: it is the raw ``n_above / n_total``
                    # off the rows whatever the fold-change state says (see the
                    # note beside ``renderer.clamp_fraction_axis``), so it stays a real
                    # measurement even when this column has no baseline.
                    continue
                vals = _fc.apply_cell_scale(vals, spec)
                vals = vals[np.isfinite(vals)]
                if vals.size:
                    used.append((lbl, spec.baseline_t))
                    weak[i] = spec.weak

            xi = xs[i] if i < len(xs) else i
            if vals.size < 3 or (shape != "histogram" and np.ptp(vals) == 0):
                # No shape for it — too few values for either, or a violin of values with no spread (a KDE of one
                # repeated value is singular and raised): every value as a dot, not only the first.
                if vals.size:
                    _draw.draw_column_dots(ax_mean, xi, vals, color)
                continue
            # Every cell's median when the shape is drawn from a sample.
            median = cells.median(spec) if cells.sampled else float(np.median(vals))
            shapes.append((xi, color, np.asarray(vals, dtype=float), median))
            of.append({"group": lbl, "timepoint": col_tp, "sampled": bool(cells.sampled)})
    finally:
        finish_columns(ax_mean, columns)

    if shape == "histogram":
        # A count metric bins on whole numbers unless a fold change rescales it.
        count = cell_scale is None and cutoff_kind_for_column(ctx.state.channel.active_val_col) == CUTOFF_COUNT
        label = _draw.draw_histogram_shapes(ax_mean, shapes, bar_w, of=of, bins=bins, log=log, count=count)
    else:
        _draw.draw_violin_shapes(ax_mean, shapes, bar_w, bw)
        label = f"violin, bw={bw:.2f}"
    _draw.draw_medians(ax_mean, shapes, bar_w)
    for i, (fv, color) in enumerate(zip(frac_vals, colors)):
        xi = xs[i] if i < len(xs) else i
        if not math.isnan(fv):
            _draw.draw_fraction_dot(ax_frac, xi, fv, color)
        else:
            _draw.draw_missing_mark(ax_frac, xi)

    if ctx.state.plot.show_threshold_line:
        _draw.draw_half_line(ax_frac, theme.Colors.hairline)
    xlim_lo, xlim_hi = _draw.column_limits(xs)
    for ax in (ax_mean, ax_frac):
        _draw.set_column_ticks(ax, xs, marked_names(ax, xlabels, weak if ax is ax_mean else ()), n)
        ax.set_xlim(xlim_lo, xlim_hi)
    _hdr_pad = _draw.annotate_group_key_headers((ax_mean, ax_frac), xs, group_keys)
    # The per-cell fraction is raw whatever the fold-change state
    # says — it is ``n_above / n_total`` off the rows — which is why
    # its title carries no fold-change suffix either.
    _draw.clamp_fraction_axis(ax_frac)
    mark_time_rescale(ax_mean, ax_frac, rescale=_time_rescale_for(ctx.state.plot))
    _draw.set_panel_ylabel(ax_frac, "Fraction")
    from review.domain import fold_change as _fc
    _metric_label = _MLB.get(ctx.state.channel.active_metric, "Mean Intensity")
    _fc_suffix, _fc_label = _cell_words(ctx, used, cell_scale, fc_words)
    _tp_suffix = timepoint_title(target_ts_per_col, tp_str)
    _draw.set_panel_title(
        ax_mean,
        f"{ctx.state.channel.active_channel.upper()} {_metric_label} distribution ({label}){_fc_suffix}  —  {_tp_suffix}",
        _hdr_pad)
    _draw.set_panel_ylabel(ax_mean, f"{ctx.state.channel.active_channel.upper()} {_metric_label}{_fc_label}")
    # The fraction panel of the per-cell display modes is NOT normalised: its
    # value is ``n_above / n_total`` off the raw rows, and only the per-cell
    # *values* on the mean panel are scaled. Giving it the mean panel's
    # fold-change suffix labelled a raw fraction as a fold change —
    # ``draw_per_well_n_bars`` already guards against exactly this for the
    # events panel beside it.
    _draw.set_panel_title(ax_frac, f"{fraction_title(ctx.state.channel.active_metric)}  —  {_tp_suffix}", _hdr_pad)


def swarm_pitch(ctx, ax, x_span: float) -> float | None:
    """The x distance between neighbouring beeswarm dots, in data units, or ``None`` for Auto.

    Properties → Beeswarm → Point spacing (``PlotState.swarm_spacing``) is a
    multiple of one dot's width: 1.0 draws neighbours edge to edge, less
    overlaps them, more leaves a gap. A dot is as wide as the Marker size pref,
    which the style pass applies to these dots after they are drawn, so the
    spacing is worked out from that same size and from the axes' width on the
    page over *x_span*, the x range this renderer gives the axes.
    """
    spaced = _spaced_dot_px(ctx, ax)
    if spaced is None:
        return None
    fig = ax.figure
    width_px = ax.get_position().width * fig.get_size_inches()[0] * fig.dpi
    if width_px <= 0.0 or x_span <= 0.0:
        return None
    return spaced * x_span / width_px


def swarm_dot_height(ctx, ax) -> float | None:
    """The y distance, in data units, the packing keeps between dot centres at the set Point spacing, or ``None``.

    The vertical twin of :func:`swarm_pitch`, taken over the y range the axes shows once every column is drawn: the
    packing needs a dot's height on the page as well as its width, or it measures a column's dots against that
    column's own range. ``None`` on Auto, and on an axis that is not linear, where a dot's height in data units is
    not one number.
    """
    spaced = _spaced_dot_px(ctx, ax)
    if spaced is None or ax.get_yscale() != "linear":
        return None
    fig = ax.figure
    height_px = ax.get_position().height * fig.get_size_inches()[1] * fig.dpi
    lo, hi = ax.get_ylim()
    if height_px <= 0.0 or hi == lo:
        return None
    return spaced * abs(hi - lo) / height_px


def _spaced_dot_px(ctx, ax) -> float | None:
    """Point spacing × one dot's width, in pixels, or ``None`` on Auto."""
    spacing = float(ctx.state.plot.swarm_spacing or 0.0)
    if spacing <= 0.0:
        return None
    fig = ax.figure
    try:
        dot_pt = float(figure_prefs(ctx, fig).get("marker_size", 5.0))
    except Exception:
        swallowed()  # a stub ctx with no style store draws at the default size
        dot_pt = 5.0
    return spacing * max(dot_pt, 0.5) * fig.dpi / 72.0


def _pack_on_page(ctx, ax, swarms, pitch, max_spread) -> None:
    """Pack each column's dots again with their height on the page, once every column is drawn (a set spacing only).

    A dot's height in data units depends on the y range the axes ends up showing, which only the last column
    settles, so the first packing measured each column's dots against that column's own range: a column holding a
    narrow band of the axis was packed as though spread over all of it and drawn as dots piled onto each other.
    """
    if pitch is None or not swarms:
        return
    dot_height = swarm_dot_height(ctx, ax)
    if dot_height is None:
        return
    _draw.pack_swarms(swarms, pitch, max_spread, dot_height)


def draw_beeswarm(
    ctx,
    ax_mean,
    ax_frac,
    wells: list[str],
    colors: list[str],
    xlabels: list[str],
    target_t,
    tp_str: str,
    threshold: float,
    *,
    xs: list[float] | None = None,
    group_keys: list[str] | None = None,
    cell_scale: dict[str, float] | None = None,
    pool_groups: dict[str, list[str]] | None = None,
    fc_words=None,
) -> None:
    """One column per (well, timepoint), each cell a jittered point.

    *cell_scale* — see :func:`draw_violin`. When supplied, each well's
    above-threshold cells are divided by ``cell_scale[well]`` before
    plotting. NaN factor means the well's baseline couldn't be resolved
    and the column is left blank.

    *target_t* — single ``float`` or a list of per-column floats.
    """
    # Properties → Colours. Resolved here rather than by each caller because
    # both the tab and the Batch Export panel reach these three renderers with a
    # real ``ctx``, so one line covers both surfaces.
    colors = apply_bar_color_mode(ctx.state.plot, colors)
    n = len(wells)
    if xs is None:
        xs = list(range(n))
    if isinstance(target_t, (list, tuple)):
        target_ts_per_col = [float(t) for t in target_t]
    else:
        target_ts_per_col = [float(target_t)] * n
    bar_w = min(0.35, 3.0 / max(n, 1))
    xlim_lo = (min(xs) - 0.6) if xs else -0.6
    xlim_hi = (max(xs) + 0.6) if xs else 0.4
    pitch = swarm_pitch(ctx, ax_mean, xlim_hi - xlim_lo)
    columns: list[ColumnCells] = []
    swarms: list = []          # (dots, column centre) — packed again on the page once the y range is known
    weak = [False] * n         # the columns whose baseline is smaller than its own SEM
    used: list[tuple] = []     # (column, its baseline's timepoint) for each column drawn under a fold change

    try:
        for i, (lbl, color) in enumerate(zip(wells, colors)):
            col_tp = target_ts_per_col[i] if i < len(target_ts_per_col) else target_ts_per_col[0]
            xi = xs[i] if i < len(xs) else i
            _release_previous(columns)
            cells = column_cells(ctx, lbl, pool_groups, col_tp, threshold)
            columns.append(cells)
            cell_vals = cells.vals
            frac_val: float | None = cells.n_above / cells.n_total if cells.n_total else None
            spec = None

            # Fold-change per-cell scaling — same contract as draw_violin: a
            # ``scale_for(well, tp)`` resolver honouring per-axis operator / order
            # / baseline-tp (audit S1) at this column's timepoint (S3).
            skipped_scale = False
            if cell_scale is not None:
                from review.domain import fold_change as _fc
                spec = cell_scale(lbl, col_tp)
                if spec.missing:
                    skipped_scale = True
                elif cell_vals.size:
                    cell_vals = _fc.apply_cell_scale(cell_vals, spec)
                    cell_vals = cell_vals[np.isfinite(cell_vals)]
                    if cell_vals.size:
                        used.append((lbl, spec.baseline_t))
                        weak[i] = spec.weak

            if skipped_scale:
                _draw.draw_missing_mark(ax_mean, xi)
            elif cell_vals.size:
                # The tick is every cell's mean when the points are a sample of them.
                sc = _draw.draw_swarm_column(
                    ax_mean, xi, cell_vals, color, bar_w, pitch,
                    lambda: cells.mean(spec) if cells.sampled else float(cell_vals.mean()))
                swarms.append((sc, float(xi)))
            else:
                _draw.draw_missing_mark(ax_mean, xi)

            if frac_val is not None:
                _draw.draw_fraction_dot(ax_frac, xi, frac_val, color)
            else:
                _draw.draw_missing_mark(ax_frac, xi)
    finally:
        finish_columns(ax_mean, columns)
    if ctx.state.plot.show_threshold_line:
        _draw.draw_half_line(ax_frac, theme.Colors.hairline)
    for ax in (ax_mean, ax_frac):
        _draw.set_column_ticks(ax, xs, marked_names(ax, xlabels, weak if ax is ax_mean else ()), n)
        ax.set_xlim(xlim_lo, xlim_hi)
    _pack_on_page(ctx, ax_mean, swarms, pitch, bar_w)
    _hdr_pad = _draw.annotate_group_key_headers((ax_mean, ax_frac), xs, group_keys)
    # The per-cell fraction is raw whatever the fold-change state
    # says — it is ``n_above / n_total`` off the rows — which is why
    # its title carries no fold-change suffix either.
    _draw.clamp_fraction_axis(ax_frac)
    mark_time_rescale(ax_mean, ax_frac, rescale=_time_rescale_for(ctx.state.plot))
    _draw.set_panel_ylabel(ax_frac, "Fraction")
    from review.domain import fold_change as _fc
    _metric_label = _MLB.get(ctx.state.channel.active_metric, "Mean Intensity")
    _thr_q = threshold_words(ctx)
    _fc_suffix, _fc_label = _cell_words(ctx, used, cell_scale, fc_words)
    _tp_suffix = timepoint_title(target_ts_per_col, tp_str)
    _draw.set_panel_title(
        ax_mean,
        f"{ctx.state.channel.active_channel.upper()} {_metric_label} per cell{_thr_q}{_fc_suffix}  —  {_tp_suffix}",
        _hdr_pad)
    _draw.set_panel_ylabel(ax_mean, f"{ctx.state.channel.active_channel.upper()} {_metric_label}{_fc_label}")
    # The fraction panel of the per-cell display modes is NOT normalised: its
    # value is ``n_above / n_total`` off the raw rows, and only the per-cell
    # *values* on the mean panel are scaled. Giving it the mean panel's
    # fold-change suffix labelled a raw fraction as a fold change —
    # ``draw_per_well_n_bars`` already guards against exactly this for the
    # events panel beside it.
    _draw.set_panel_title(ax_frac, f"{fraction_title(ctx.state.channel.active_metric)}  —  {_tp_suffix}", _hdr_pad)


def per_cell_mode_name(ctx) -> str:
    """Which per-cell mode is on, named as the control names it.

    The note has to point at a control the user can find. "Per-cell mode" would
    not: two separate controls reach it — the Display popover's Show selector
    (Beeswarm, Violin, Histogram) and the Properties sidebar's "Show: All points" —
    and the sidebar one is the reason this reads as a bug rather than a mode.
    """
    mode = per_cell_mode(ctx.state.bar)
    return f"Display ▾ Show: {MODE_NAMES[mode]}" if mode else "Show: All points"


def decline_relative_for_cells(ctx, ax_mean) -> None:
    """Per-cell modes draw points, not the collector's bars: say stage 2 is off.

    ``draw_per_cell_bar_mode`` scales cells by stage 1 only and never reaches
    ``collect_bar_items``, so a *Then relative to* left on would otherwise
    read as applied to a figure it did not touch.
    """
    slice_ = ctx.state.feature_slice("bar")
    is_on = getattr(slice_, "relative_to_on", None)
    if not callable(is_on) or not is_on():
        return
    slice_.rel_applied = False
    slice_.rel_notice = (f"Then relative to: not applied — {per_cell_mode_name(ctx)} "
                         f"draws each column's cells. Switch to bars to see it.")
    _rel_annotations.annotate_relative_to(ctx, [], [], ax_mean)


def _cell_words(ctx, used: list, cell_scale, fc_words) -> tuple[str, str]:
    """The fold-change clause of a per-cell panel's title, and of its axis label (no counts).

    *fc_words*, ``(fallbacks, count) -> str``, is Batch Export's: its figure is drawn under the panel's own Fold
    change and the group's own controls, not the tab's.
    """
    from review.domain import fold_change as _fc

    if not cell_scale:
        return "", ""
    counted = _fc.baseline_fallbacks(ctx, used)
    say = fc_words or (lambda fell, count: _fc.fold_change_suffix_for(ctx, "bar", fallback=fell, count=count))
    return say(counted, True), say(counted, False)


def column_scaling(ctx, columns, *, fc_state, threshold: float, member_wells, member_rsets):
    """The per-``(column, timepoint)`` fold-change resolver for a violin, beeswarm or histogram of *columns*.

    The tab and Batch Export both build it here, so an exported distribution is
    on the axis the page draws it on: the same operators, order and baseline
    timepoint as the bars, and with per-sample controls the control each
    column's bar uses (*member_wells* and *member_rsets* say what a column is).
    """
    from review.domain import fold_change as _fc

    controls = None
    if fc_state.vs_control_on and fc_state.per_member:
        pairing = _pairing_mod.build_per_member_controls(
            ctx, columns, fc_state.control_map_dict, member_wells=member_wells,
            member_rsets=member_rsets, render=fc_state.control_render)
        controls = {key: (pairing.get(key).control if pairing.get(key).resolved else None)
                    for key in columns}
    return _fc.build_cell_scaling(
        ctx, columns, fc_state=fc_state,
        control_by_member=controls,
        threshold=threshold, val_col=ctx.state.channel.active_val_col,
        use_sem=ctx.state.plot.use_sem,
        per_fov_spread=ctx.state.plot.use_fov_replicates,
        fluor_gates=get_all_fluor_gates(ctx),
        op_ctrl=_fc.parse_fc_op_ctrl(ctx),
        op_t0=_fc.parse_fc_op_t0(ctx),
        order=_fc.parse_fc_order(ctx),
        baseline_tp=_fc.parse_baseline_tp(ctx),
    )


def _drop_hidden_columns(ctx, wells, colors, short, full, pool_groups):
    """Remove the columns ``Controls: hide from plot`` takes out of the plot.

    The bar collector already drops them, but the per-cell modes build their
    own column list straight from the drag order — so without this, switching
    the tab to violin or beeswarm re-exposed the columns bar mode removed.
    """
    hidden = _hidden_per_cell_members(ctx)
    if not hidden:
        return wells, colors, short, full, pool_groups
    keep = [i for i, w in enumerate(wells) if w not in hidden]
    return (
        [wells[i] for i in keep],
        [colors[i] for i in keep],
        [short[i] for i in keep],
        [full[i] for i in keep],
        None if pool_groups is None
        else {k: v for k, v in pool_groups.items() if k not in hidden},
    )


def _hidden_per_cell_members(ctx) -> frozenset:
    """Members the ``Controls: hide from plot`` toggle removes, for this tab."""
    from review.domain import fold_change as _fc

    fc = _fc.fold_change_state(ctx)
    if not (fc.vs_control_on and fc.per_member and fc.control_render == "hidden"):
        return frozenset()
    controls = _pairing_mod.build_per_member_controls(
        ctx, _members.plotted_member_keys(ctx, "bar"), fc.control_map_dict,
        member_wells=_members.member_wells(ctx, "bar"),
        member_rsets=_members.member_replicate_sets(ctx),
        render=fc.control_render,
    )
    return frozenset(controls.hidden_members())


def _class_ratio_has_no_cells(ctx, ax_mean) -> bool:
    """For a size-class ratio channel, which is one number per set of cells: under Violin or Beeswarm say there are no
    per-cell values to draw and answer True (the per-cell mode drew its figure); under "Show: All points" answer
    False, so the bars — which carry the ratio — are drawn without the per-cell dots it cannot have."""
    from review.domain.size_classes import class_ratio_not_per_cell, is_class_ratio_column

    val_col = ctx.state.channel.active_val_col
    if not is_class_ratio_column(val_col) or not per_cell_mode(ctx.state.bar):
        return False
    _draw.draw_centred_message(ax_mean, class_ratio_not_per_cell(val_col))
    return True


def draw_per_cell_bar_mode(
    ctx,
    *,
    ax_mean,
    ax_frac,
    ax_n=None,
    active_rsets,
    target_ts: list[float],
    tp_str: str,
    threshold: float,
) -> bool:
    from core import debug_flags as _debug_flags
    from review.domain import fold_change as _fc

    # The Properties "Show: All points" option also routes here so per-cell
    # dots overlay the bars, reusing the beeswarm path.
    show_mode = str(ctx.state.plot.bar_show_mode or "mean_spread")
    mode = per_cell_mode(ctx.state.bar)
    use_per_cell = bool(mode) or show_mode == "all_pts"
    if not use_per_cell:
        return False
    if _class_ratio_has_no_cells(ctx, ax_mean):
        return True
    ordered_keys = ctx.runtime.barplot.current_keys()
    plot = ctx.state.plot
    group_mode = plot.bar_group_mode
    pool_reps = bool(plot.bar_pool_replicates)

    # Build a base (well, color, well_label, cluster_label) sequence for
    # one timepoint. When rsets are active and "Pool replicates" is on, collapse each
    # replicate set into ONE column with its cells pooled across the set's
    # wells (see ``pool_groups`` below); when off, expand wells inside each
    # rset (keeping the rset rank colour). The cluster_label is used as the
    # cluster header (well-grouped layout) so it carries the full
    # disambiguating identity (e.g. "A01 [CTRL]"), while the per-bar tick
    # label stays short.
    base_wells: list[str] = []
    base_colors: list[str] = []
    base_short: list[str] = []      # short well/rset label used per-bar
    base_full: list[str] = []       # disambiguating label used in cluster headers
    pool_groups: dict[str, list[str]] | None = None
    if active_rsets and pool_reps:
        # One column per rset; cells pooled across the rset's wells. The
        # rset *name* becomes the "well" key passed downstream — draw_violin /
        # draw_beeswarm route the row-fetch through ``pool_groups``, and
        # ``build_cell_scaling`` accepts rset names because ``member_*``
        # resolvers branch on ``_label_to_replicate_set``.
        rset_by_name = {r.name: r for r in active_rsets}
        pool_groups = {}
        for key in ordered_keys:
            rset = rset_by_name.get(key)
            if rset is None:
                continue
            valid = [w for w in rset.wells if w in ctx.state.dataset.well_paths]
            if not valid:
                continue
            base_wells.append(rset.name)
            base_colors.append(color_for_replicate_set(rset, ctx.state.selection.selections))
            base_short.append(rset.name)
            base_full.append(rset.name)
            pool_groups[rset.name] = valid
    elif active_rsets:
        seen: set = set()
        for rset in active_rsets:
            color = color_for_replicate_set(rset, ctx.state.selection.selections)
            for w in rset.wells:
                if w in seen or w not in ctx.state.dataset.well_paths:
                    continue
                seen.add(w)
                base_wells.append(w)
                base_colors.append(color)
                short = well_display_label(ctx, w)
                base_short.append(short)
                base_full.append(f"{short} [{rset.name}]")
    else:
        base_wells = [k for k in ordered_keys if k in ctx.state.dataset.well_paths]
        base_colors = [color_for_well(w) for w in base_wells]
        base_short = [well_display_label(ctx, w) for w in base_wells]
        base_full = list(base_short)

    if not base_wells:
        ctx.runtime.barplot.canvas.draw_idle()
        return True

    # Materialise (well × tp) columns in the order the active layout asks
    # for. Labels stay single-line: cluster headers carry the primary
    # identity so per-bar labels only need to carry the secondary axis
    # (the variable that changes inside the cluster).
    # ``Controls: hide from plot`` drops a member from the bar collector, so it
    # has to drop it here too — the per-cell modes build their own column list
    # straight from the drag order, and without this switching the tab to
    # violin or beeswarm re-exposed the columns bar mode had removed.
    base_wells, base_colors, base_short, base_full, pool_groups = _drop_hidden_columns(
        ctx, base_wells, base_colors, base_short, base_full, pool_groups)

    plot_wells: list[str] = []
    plot_colors: list[str] = []
    plot_labels: list[str] = []
    plot_tps: list[float] = []
    group_keys: list[str] = []
    multi_tp = len(target_ts) > 1
    if group_mode == "timepoint":
        for t in target_ts:
            tp_lbl = _rescale_tp(t, _time_rescale_for(ctx.state.plot))
            for w, c, short, full in zip(base_wells, base_colors, base_short, base_full):
                plot_wells.append(w)
                plot_colors.append(c)
                # cluster header = tp; per-bar tick = well identity
                plot_labels.append(full if multi_tp else full)
                plot_tps.append(float(t))
                group_keys.append(tp_lbl if multi_tp else "")
    else:
        for w, c, short, full in zip(base_wells, base_colors, base_short, base_full):
            for t in target_ts:
                tp_lbl = _rescale_tp(t, _time_rescale_for(ctx.state.plot))
                plot_wells.append(w)
                plot_colors.append(c)
                # cluster header = well/rset identity; per-bar tick = tp
                plot_labels.append(timepoint_label(tp_lbl) if multi_tp else full)
                plot_tps.append(float(t))
                group_keys.append(full if multi_tp else "")

    if _debug_flags.review_bar_debug_enabled():
        _logger.debug(
            "per-cell mode=%s wells=%r labels=%r tps=%r",
            mode or "beeswarm (all points)", plot_wells, plot_labels, plot_tps,
        )
    # Build the per-(well, tp) fold-change resolver ONCE and pass it through to
    # violin / beeswarm so the overlay applies the SAME operator / order /
    # baseline-tp the bars use (audit S1) and scales each column at its own
    # timepoint instead of collapsing multi-tp selections to the first (S3).
    _fc_state = _fc.fold_change_state(ctx)
    cell_scale = None
    if _fc_state.active:
        per_member = _fc_state.vs_control_on and _fc_state.per_member
        cell_scale = column_scaling(
            ctx, base_wells, fc_state=_fc_state, threshold=threshold,
            member_wells=_members.member_wells(ctx, "bar") if per_member else None,
            member_rsets=_members.member_replicate_sets(ctx) if per_member else None)

    xs = cluster_x_for_group_keys(group_keys)
    # Stash positions for the drag-reorder hit-test (aligned to the reorder
    # keys; the hit-test guards on length+identity so a per-well expansion that
    # doesn't match simply falls back to integer positions).
    ctx.runtime.barplot.xs = list(xs)
    # The **surviving** column keys, not the pre-drop drag order:
    # ``_drop_hidden_columns`` above shortened the column list, so recording
    # the full order left ``bar_drag_xs``'s length/identity guard failing and
    # drag-reorder falling back to integer positions, which is wrong as soon as
    # clusters insert gaps. A per-well or multi-tp expansion still mismatches
    # and still falls back — that case is what the guard is for.
    ctx.runtime.barplot.xs_keys = list(base_wells)
    if mode == "histogram":
        draw_histogram(
            ctx, ax_mean, ax_frac, plot_wells, plot_colors, plot_labels,
            plot_tps, tp_str, threshold,
            xs=xs, group_keys=group_keys,
            cell_scale=cell_scale,
            pool_groups=pool_groups,
            # The bins follow the value axis the style pass is about to set, asked of its own predicate.
            log=y_axis_is_log(figure_prefs(ctx, ax_mean.figure), ax_mean.figure.axes.index(ax_mean) + 1, ax_mean),
        )
    elif mode == "violin":
        draw_violin(
            ctx, ax_mean, ax_frac, plot_wells, plot_colors, plot_labels,
            plot_tps, tp_str, threshold,
            xs=xs, group_keys=group_keys,
            cell_scale=cell_scale,
            pool_groups=pool_groups,
        )
    else:
        draw_beeswarm(
            ctx, ax_mean, ax_frac,
            plot_wells, plot_colors, plot_labels,
            plot_tps, tp_str, threshold,
            xs=xs, group_keys=group_keys,
            cell_scale=cell_scale,
            pool_groups=pool_groups,
        )
    # Even in violin/beeswarm mode the user wants to see the events
    # above threshold count alongside the distribution.
    if ax_n is not None:
        draw_per_well_n_bars(
            ctx, ax_n, plot_wells, plot_colors, plot_labels,
            plot_tps, threshold, xs=xs, group_keys=group_keys,
            pool_groups=pool_groups,
        )
    ctx.runtime.barplot.canvas.draw_idle()
    return True


def draw_per_well_n_bars(
    ctx,
    ax_n,
    wells: list[str],
    colors: list[str],
    xlabels: list[str],
    target_t,
    threshold: float,
    *,
    xs: list[float] | None = None,
    group_keys: list[str] | None = None,
    pool_groups: dict[str, list[str]] | None = None,
) -> None:
    """Render the events-above-threshold panel for per-cell view modes.

    Honours the Aggregate-FOVs toggle: when active, each well's bar is the
    mean of its per-FOV above-threshold counts and an error bar spans ±
    the per-FOV SD/SEM. When the toggle is off, the bar is the well's
    total above-threshold count with no error bar.

    **Nothing here is fold-changed**, on either surface that calls it, so this
    function also writes the panel's title and ylabel — plain, with no
    fold-change suffix — overwriting whatever the caller put there. Both
    callers title all three panels before dispatching on display mode, and both
    would otherwise leave a raw count under a title reading "fold change vs
    …". ``draw_violin`` and ``draw_beeswarm`` re-title the two panels they draw
    for the same reason.
    """
    from review.domain.stats_compute import aggregate_group
    fluor_gates = get_all_fluor_gates(ctx)
    per_fov_spread = ctx.state.plot.use_fov_replicates
    use_sem = bool(ctx.state.plot.use_sem)
    # The Properties → Statistics controls govern this panel too. ``use_sem``
    # above only chooses SD versus SEM upstream; the Show mode ("Mean", bars
    # only) and the error-bar type ("None", "95 % CI") are decided here, and
    # were not consulted at all — so turning error bars off left them on in
    # per-cell view, and 95 % CI drew a bare SEM. ``bar_err_settings`` is the
    # same accessor the aggregate path uses, so the two panels cannot drift.
    _err_kind, _ci_scale, _draw_err = bar_err_settings(ctx)
    _labels_on, _label_fmt = value_label_settings(ctx)
    # Properties → Colours. Resolved here rather than by each caller because
    # both the tab and the Batch Export panel reach these three renderers with a
    # real ``ctx``, so one line covers both surfaces.
    _mono = mono_bar_color(ctx.state.plot)
    colors = apply_bar_color_mode(ctx.state.plot, colors)
    n = len(wells)
    if xs is None:
        xs = list(range(n))
    if isinstance(target_t, (list, tuple)):
        target_ts_per_col = [float(t) for t in target_t]
    else:
        target_ts_per_col = [float(target_t)] * n
    bar_w = min(0.6, 5.0 / max(n, 1))
    for i, lbl in enumerate(wells):
        col_tp = target_ts_per_col[i] if i < len(target_ts_per_col) else target_ts_per_col[0]
        xi = xs[i] if i < len(xs) else i
        if pool_groups is not None and lbl in pool_groups:
            pts = aggregate_group(ctx,
                pool_groups[lbl], threshold=threshold, use_sem=use_sem,
                val_col=ctx.state.channel.active_val_col,
                fluor_gates=fluor_gates,
                per_fov_spread=per_fov_spread,
            )
        else:
            pts = aggregate_well(ctx,
                lbl, threshold=threshold, use_sem=use_sem,
                val_col=ctx.state.channel.active_val_col,
                fluor_gates=fluor_gates,
                per_fov_spread=per_fov_spread,
            )
        matched = [pt for pt in pts if tp_close(pt[0], col_tp)]
        # The no-``colors`` fallback re-derives the plate-rank colour, so it
        # has to go back through the mode — otherwise a caller that passed no
        # colours drew this panel in plate colours beside two grey ones.
        color = (colors[i % len(colors)] if colors
                 else (_mono or color_for_well(lbl)))
        # ``bar_val > 0`` conflated two different facts, in the direction that
        # hides real data: a well the pipeline measured as having no events
        # above threshold drew the dashed "could not be computed" placeholder,
        # identical to a well with no point at this timepoint at all. Zero is a
        # measurement — it gets a real, zero-height bar. ``render_bar_items``
        # beside this one already decides it this way; the two draw the same
        # panel and must not disagree.
        known = False
        bar_val = err_val = 0.0
        if matched:
            pt = matched[0]
            if per_fov_spread:
                # AggPoint index 7 = mean per-FOV n_above; index 8 = SD/SEM.
                bar_val = float(pt[7]) if len(pt) >= 8 else float("nan")
                err_val = float(pt[8]) if len(pt) >= 9 else 0.0
            else:
                # AggPoint index 4 = total n_above for the well.
                bar_val = float(pt[4])
                err_val = 0.0
            known = math.isfinite(bar_val)
        if known:
            _draw.draw_count_bar(ax_n, xi, bar_val, color, bar_w)
            if _draw_err and err_val > 0:
                _draw.draw_count_whisker(ax_n, xi, bar_val, err_val * _ci_scale)
            # Value labels (Properties → Overlays). This panel draws the same
            # mean-and-spread the aggregate path does, from a different
            # collector, so it labels them the same way — a rule honoured on
            # one of two functions that draw one panel is the half-sweep this
            # codebase keeps paying for.
            if _labels_on:
                label_bar(ax_n, xi, bar_val, err_val, draw_err=_draw_err,
                          ci_scale=_ci_scale, fmt=_label_fmt)
        else:
            _draw.draw_count_placeholder(ax_n, xi, bar_w)
    # The labels sit above the error caps, so the panel needs the extra
    # headroom the aggregate panels get — otherwise the tallest column's label
    # is drawn over the title. The *span* multiplier, not the bar panels' one:
    # this top is a matplotlib autoscale that has already had its own margin,
    # not a raw scan of the data.
    _draw.finish_count_axis(ax_n, xs, xlabels, n, per_fov_spread=per_fov_spread,
                            headroom=_LABEL_HEADROOM if _labels_on else 1.0)
    _metric_key = ctx.state.channel.active_metric
    if per_fov_spread:
        _n_title = events_per_fov_title(_metric_key, spread_label(use_sem))
        _n_ylabel = "N(above)/FOV"
    else:
        _n_title = events_total_title(_metric_key)
        _n_ylabel = "N(above)"
    # Set directly rather than through ``apply_ax_style``: that helper also
    # calls ``tick_params(labelsize=8)``, which would undo the size-7 tick
    # labels set above. The colour token is the one it would have used.
    _draw.set_panel_title(ax_n, _n_title, 6)
    _draw.set_panel_ylabel(ax_n, _n_ylabel)
