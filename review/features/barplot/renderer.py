"""Bar/violin/beeswarm matplotlib drawing.

Extracted from ``ReviewApp`` so the GUI class no longer owns plot
rendering. Each function takes ``ctx`` (ReviewApp) for state access plus
the matplotlib axes to draw into.
"""

from __future__ import annotations

from review.domain.fold_change_scopes import plots_held
from review.data.metric_labels import spread_label, timepoint_title

from review.features.barplot.controller import refresh_bar_layout_btn_state
from review.features.barplot._per_cell_mode import MODE_NAMES, per_cell_mode
from review.features.barplot.collect import _bar_debug, bar_err_settings, collect_bar_items_for_app

from review.domain.plot_members import plot_replicate_sets

from review.domain.selections_model import (
    color_for_replicate_set,
    color_for_well,
    well_display_label,
)
from review.domain.bar_colors import apply_bar_color_mode, mono_bar_color
from review.core.channel_state_controller import get_all_fluor_gates, on_cutoff_for_column
from review.core.empty_state_copy import NO_DATASET_MESSAGE
from review.core.plot_orchestrator import refresh_order_lists
from review.core.weak_baseline_mark import marked_names, note_weak_baselines
from review.data.data_loading import get_rows
from review.domain.time_rescale import format_scaled as _rescale_tp
from review.domain.time_rescale import rescale_for as _time_rescale_for
from review.domain import fold_change_pairing as _pairing_mod
from review.domain import plot_members as _members
from review.data.data_loading import (
    _beeswarm_jitter,
)
from review.core.plot_style import (
    apply_ax_style,
    apply_export_style_to_current,
    figure_prefs,
    follows_theme,
    mark_time_rescale,
    tokens_for,
    y_axis_is_log,
)
from review.domain.significance import significance_label
from review.domain.stats_compute import aggregate_well
from core.safe import swallowed

import numpy as np
import pandas as pd

import logging
import math

_logger = logging.getLogger(__name__)

from ui import theme

from review.core.plot_annotations import (
    LABEL_SPAN_HEADROOM as _LABEL_HEADROOM,
    value_label_settings,
)
from domain.tp_match import tp_close
from review.features.barplot._pooled import ColumnCells, column_cells, finish_columns
from review.features.barplot._pooled import release_previous as _release_previous
from review.features.barplot._annotations import (
    _TITLE_PAD_PT,
    cluster_header_pad,
    label_bar,
    user_y_ceiling as _user_y_ceiling,
)
from review.features.barplot.controller import render_bar_items as _render_bar_items
from review.features.barplot.collect import (
    cluster_centers as _cluster_centers,
    cluster_x_for_group_keys,
    clustered_x_positions as _clustered_x_positions,
)
from review.features.barplot import _observations as _nw_bars
from review.features.barplot import _annotations as _rel_annotations
from review.features.barplot._baseline_ratio import relative_suffix as _rel_suffix
from review.core.plot_style import (
    forget_renderer_marks, mark_group_header_rows, mark_group_label, own_xtick_angle,
)
from util.timepoint import label as timepoint_label


def _annotate_group_key_headers(axes, xs, group_keys) -> int:
    """Each cluster's label centred above every panel of a per-cell figure.

    Returns the title pad the panels need to clear it (the one-header-row pad
    ``cluster_header_pad`` uses when anything was drawn, the standard 6 pt
    otherwise). Over
    every panel rather than the mean one alone, for the reason the bar figure
    does it (``controller.render_bar_items``): each panel is read on its own.
    """
    cluster_x: dict = {}
    for gk, x in zip(group_keys or [], xs or []):
        if gk:
            cluster_x.setdefault(gk, []).append(x)
    for ax in axes:
        if ax is None:
            continue
        for gk, positions in cluster_x.items():
            mark_group_label(follows_theme(ax.text(sum(positions) / len(positions), 1.02, gk,
                                                   transform=ax.get_xaxis_transform(),
                                                   ha="center", va="bottom", fontsize=theme.PlotType.small,
                                                   fontweight="bold", color=tokens_for(ax)[1])))
        mark_group_header_rows(ax, 1 if cluster_x else 0)
    return _TITLE_PAD_PT[1] if cluster_x else _TITLE_PAD_PT[0]


def _annotate_cluster_footers(items, axes, fontsize=theme.PlotType.small, xs=None) -> None:
    """Per-cluster well/rset label centred under each axis's xtick row.

    Group-by-well multi-tp shows ``t=0`` / ``t=1`` / ... as the per-bar
    ticks (mirrored on every panel via ``set_xticklabels``), so the
    cluster's identity gets a footer on EACH axis below its tick row.
    Text uses the same muted_fg the ticks themselves are drawn with.

    Each footer is marked as a group label, so the style pass sizes it from
    the panel's own Properties "Group label size" (per "Axis #") on every
    edit as well as every redraw; *fontsize* is only what it is drawn at
    before that pass runs.

    *xs* are the positions the bars were drawn at, which the caller passes from
    the renderer's stash: they depend on the Properties → Bars width and
    spacing, and a footer laid out on positions computed afresh here would sit
    off-centre under its own bars.
    """
    if not items or not axes:
        return
    from review.core.plot_style import tokens_for
    if not xs or len(xs) != len(items):
        xs = _clustered_x_positions(items)
    for ax in axes:
        _muted_fg = tokens_for(ax)[2]
        for gk, cx in _cluster_centers(items, xs):
            mark_group_label(follows_theme(
                ax.annotate(gk, xy=(cx, 0), xycoords=("data", "axes fraction"),
                            xytext=(0, -32), textcoords="offset points",
                            ha="center", va="top", fontsize=fontsize,
                            fontweight="bold", color=_muted_fg,
                            annotation_clip=False), muted=True))


def _set_frac_ylim(ctx, ax_frac, *, normalised: bool = True) -> None:
    """Clamp the OnFraction panel to [0, 1] unless it holds a fold change.

    Raw fractions are bounded so the clamp is a sensible default — without
    it matplotlib's autoscaler wastes the panel on a tiny range. Under
    fold-change the frac becomes a ratio (can exceed 1) or subtract result
    (can go negative); the clamp would silently clip the bars and hide the
    FC effect, so we let matplotlib auto-scale instead. User-entered y-lim
    overrides still apply in either case via the export-style pass
    (``apply_export_style_to_current`` at the end of ``redraw_bars``).
    """
    from review.domain import fold_change as _fc
    # *normalised* is what makes this the same question the panel's title
    # answers. The per-cell display modes plot a raw ``n_above / n_total``
    # whatever the fold-change state says — that is why their title carries no
    # fold-change suffix — so for them the clamp stays correct and skipping it
    # would waste the panel on a tiny range for no reason.
    if normalised and _fc.fold_change_state(ctx).active:
        return
    ax_frac.set_ylim(-0.05, 1.05)


def _pooled_rows(ctx, lbl: str, pool_groups: dict[str, list[str]] | None) -> pd.DataFrame | None:
    """Return cells for ``lbl``. When ``pool_groups[lbl]`` exists, concat
    the per-well DataFrames of every well in the group; otherwise just
    return ``get_rows(ctx, lbl)`` unchanged."""
    if pool_groups is not None and lbl in pool_groups:
        frames = []
        for w in pool_groups[lbl]:
            sub = get_rows(ctx, w)
            if sub is not None and not sub.empty:
                frames.append(sub)
        if not frames:
            return None
        return pd.concat(frames, ignore_index=True)
    return get_rows(ctx, lbl)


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

    bins = clamp_bins(getattr(ctx.state.bar, "hist_bins", None) if bins is None else bins)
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
                    # note beside ``_set_frac_ylim``), so it stays a real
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
                    ax_mean.scatter(np.full(vals.size, float(xi)), vals, c=color, s=20, zorder=4)
                continue
            # Every cell's median when the shape is drawn from a sample.
            median = cells.median(spec) if cells.sampled else float(np.median(vals))
            shapes.append((xi, color, np.asarray(vals, dtype=float), median))
            of.append({"group": lbl, "timepoint": col_tp, "sampled": bool(cells.sampled)})
    finally:
        finish_columns(ax_mean, columns)

    if shape == "histogram":
        label = _draw_histogram_shapes(ctx, ax_mean, shapes, bar_w, of=of, bins=bins, log=log,
                                       integer=cell_scale is None)
    else:
        _draw_violin_shapes(ax_mean, shapes, bar_w, bw)
        label = f"violin, bw={bw:.2f}"
    for xi, color, _vals, median in shapes:
        ax_mean.hlines(median, xi - bar_w * 0.6, xi + bar_w * 0.6,
                       colors="white", lw=2.0, zorder=5)
        ax_mean.hlines(median, xi - bar_w * 0.6, xi + bar_w * 0.6,
                       colors=color, lw=1.2, zorder=6)
    for i, (fv, color) in enumerate(zip(frac_vals, colors)):
        xi = xs[i] if i < len(xs) else i
        if not math.isnan(fv):
            ax_frac.scatter([xi], [fv], c=color, s=30, zorder=3, linewidths=0)
        else:
            ax_frac.scatter([xi], [0], c=theme.Colors.text_disabled, s=16,
                            marker="x", zorder=3, linewidths=1)

    if getattr(ctx.state.plot, "show_threshold_line", False):
        ax_frac.axhline(0.5, color=theme.Colors.hairline, lw=0.8, ls="--", alpha=0.5, zorder=1)
    xlim_lo = (min(xs) - 0.6) if xs else -0.6
    xlim_hi = (max(xs) + 0.6) if xs else 0.4
    for ax in (ax_mean, ax_frac):
        ax.set_xticks(xs)
        ax.set_xticklabels(marked_names(ax, xlabels, weak if ax is ax_mean else ()),
                           rotation=45 if n > 8 else 0,
                           ha="right" if n > 8 else "center",
                           fontsize=theme.PlotType.caption)
        own_xtick_angle(ax, 45 if n > 8 else 0, "right" if n > 8 else "center")
        ax.set_xlim(xlim_lo, xlim_hi)
    _hdr_pad = _annotate_group_key_headers((ax_mean, ax_frac), xs, group_keys)
    # The per-cell fraction is raw whatever the fold-change state
    # says — it is ``n_above / n_total`` off the rows — which is why
    # its title carries no fold-change suffix either.
    _set_frac_ylim(ctx, ax_frac, normalised=False)
    mark_time_rescale(ax_mean, ax_frac, rescale=_time_rescale_for(ctx.state.plot))
    ax_frac.set_ylabel("Fraction", fontsize=theme.PlotType.small, labelpad=5)
    from review.data.metric_labels import METRIC_KEY_TO_LABEL as _MLB, fraction_title
    from review.domain import fold_change as _fc
    _metric_label = _MLB.get(ctx.state.channel.active_metric, "Mean Intensity")
    _fc_suffix, _fc_label = _cell_words(ctx, used, cell_scale, fc_words)
    _tp_suffix = timepoint_title(target_ts_per_col, tp_str)
    ax_mean.set_title(
        f"{ctx.state.channel.active_channel.upper()} {_metric_label} distribution ({label}){_fc_suffix}  —  {_tp_suffix}",
        color=tokens_for(ax_mean)[1], fontsize=theme.PlotType.body, fontweight="bold", pad=_hdr_pad)
    ax_mean.set_ylabel(f"{ctx.state.channel.active_channel.upper()} {_metric_label}{_fc_label}", fontsize=theme.PlotType.small, labelpad=5)
    # The fraction panel of the per-cell display modes is NOT normalised: its
    # value is ``n_above / n_total`` off the raw rows, and only the per-cell
    # *values* on the mean panel are scaled. Giving it the mean panel's
    # fold-change suffix labelled a raw fraction as a fold change —
    # ``draw_per_well_n_bars`` already guards against exactly this for the
    # events panel beside it.
    ax_frac.set_title(
        f"{fraction_title(ctx.state.channel.active_metric)}  —  {_tp_suffix}",
        color=tokens_for(ax_frac)[1], fontsize=theme.PlotType.body, fontweight="bold", pad=_hdr_pad)


def _draw_violin_shapes(ax_mean, shapes, bar_w: float, bw: float) -> None:
    """Each column's KDE, scaled to its own peak (the violin's convention)."""
    from scipy.stats import gaussian_kde

    for xi, color, arr, _median in shapes:
        kde = gaussian_kde(arr, bw_method=bw)
        y_min, y_max = float(arr.min()), float(arr.max())
        y_pad = (y_max - y_min) * 0.05
        ys_grid = np.linspace(y_min - y_pad, y_max + y_pad, 200)
        density = kde(ys_grid)
        max_d = density.max()
        if max_d > 0:
            density = density / max_d * bar_w

        ax_mean.fill_betweenx(ys_grid, xi - density, xi + density,
                              color=color, alpha=0.55, zorder=2)
        ax_mean.plot(xi - density, ys_grid, color=color, lw=0.6, alpha=0.7, zorder=3)
        ax_mean.plot(xi + density, ys_grid, color=color, lw=0.6, alpha=0.7, zorder=3)


#: The gid of a Bar histogram's bars and of its width note, for a test (and a capture) to find them.
HISTOGRAM_GID = "bar-histogram"
HISTOGRAM_NOTE_GID = "bar-histogram-note"


def _draw_histogram_shapes(ctx, ax_mean, shapes, bar_w: float, *, of: list[dict], bins: int, log: bool, integer: bool) -> str:
    """Every column's histogram on the figure's shared edges and width scale; the title's words for it.

    *integer* (no fold change rescales the values) bins a count metric on whole numbers."""
    from review.domain.column_histogram import column_histograms, note_counts
    from review.domain.metric_registry import CUTOFF_COUNT, cutoff_kind_for_column

    count = integer and cutoff_kind_for_column(ctx.state.channel.active_val_col) == CUTOFF_COUNT
    hist = column_histograms([vals for _x, _c, vals, _m in shapes], bins, integer=count, log=log)
    for i, (xi, color, _vals, _median) in enumerate(shapes):
        bottoms, heights, lefts, widths = hist.bars(i, xi, bar_w)
        if not len(bottoms):
            continue
        bars = ax_mean.barh(bottoms, widths, height=heights, left=lefts, align="edge", color=color, alpha=0.55,
                            linewidth=0, zorder=2)
        note_counts(bars, edges=hist.edges, counts=hist.probs[i] * hist.n[i], **of[i])
        for patch in bars:
            patch.set_gid(HISTOGRAM_GID)
    note = hist.note("column")
    if note:
        text = ax_mean.text(0.99, 0.98, note, transform=ax_mean.transAxes, ha="right", va="top", fontsize=theme.PlotType.caption,
                            color=tokens_for(ax_mean)[2], gid=HISTOGRAM_NOTE_GID)
        text.set_in_layout(False)
        follows_theme(text, muted=True)
    return f"histogram, {hist.bins} bins" if hist.bins else "histogram"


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
    spacing = float(getattr(ctx.state.plot, "swarm_spacing", 0.0) or 0.0)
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
    The y values are the dots' own; only their x offsets change.
    """
    if pitch is None or not swarms:
        return
    dot_height = swarm_dot_height(ctx, ax)
    if dot_height is None:
        return
    for dots, centre in swarms:
        ys = np.asarray(dots.get_offsets())[:, 1]
        jx, _ = _beeswarm_jitter(ys.tolist(), x_center=centre, max_spread=max_spread, pitch=pitch,
                                 dot_height=dot_height)
        dots.set_offsets(np.column_stack([jx, ys]))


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
                ax_mean.scatter([xi], [0], c=theme.Colors.text_disabled, s=16,
                                marker="x", zorder=3, linewidths=1)
            elif cell_vals.size:
                jx, jy = _beeswarm_jitter(cell_vals.tolist(), x_center=float(xi),
                                           max_spread=bar_w, pitch=pitch)
                sc = ax_mean.scatter(jx, jy, c=color, s=6, alpha=0.55,
                                     zorder=3, linewidths=0)
                # v5.2.31: tag so the export-style override picks up the
                # collection and applies marker-size / open-vs-filled /
                # edge-width prefs. Pre-v5.2.31 only ``ax.lines`` artists
                # were styled, so beeswarm dots silently ignored the
                # user's Marker pref changes.
                sc._aw_marker_collection = True
                swarms.append((sc, float(xi)))
                # Every cell's mean when the points are a sample of them.
                m = cells.mean(spec) if cells.sampled else float(cell_vals.mean())
                (mean_tick,) = ax_mean.plot([xi - bar_w * 0.6, xi + bar_w * 0.6],
                                            [m, m], color=color, lw=1.5, zorder=4)
                # A mark of the mean, not a series: no line style or marker pref.
                mean_tick._aw_no_style_override = True
            else:
                ax_mean.scatter([xi], [0], c=theme.Colors.text_disabled, s=16,
                                marker="x", zorder=3, linewidths=1)

            if frac_val is not None:
                ax_frac.scatter([xi], [frac_val], c=color, s=30,
                                zorder=3, linewidths=0)
            else:
                ax_frac.scatter([xi], [0], c=theme.Colors.text_disabled, s=16,
                                marker="x", zorder=3, linewidths=1)
    finally:
        finish_columns(ax_mean, columns)
    if getattr(ctx.state.plot, "show_threshold_line", False):
        ax_frac.axhline(0.5, color=theme.Colors.hairline, lw=0.8, ls="--",
                        alpha=0.5, zorder=1)
    for ax in (ax_mean, ax_frac):
        ax.set_xticks(xs)
        ax.set_xticklabels(marked_names(ax, xlabels, weak if ax is ax_mean else ()),
                           rotation=45 if n > 8 else 0,
                           ha="right" if n > 8 else "center",
                           fontsize=theme.PlotType.caption)
        own_xtick_angle(ax, 45 if n > 8 else 0, "right" if n > 8 else "center")
        ax.set_xlim(xlim_lo, xlim_hi)
    _pack_on_page(ctx, ax_mean, swarms, pitch, bar_w)
    _hdr_pad = _annotate_group_key_headers((ax_mean, ax_frac), xs, group_keys)
    # The per-cell fraction is raw whatever the fold-change state
    # says — it is ``n_above / n_total`` off the rows — which is why
    # its title carries no fold-change suffix either.
    _set_frac_ylim(ctx, ax_frac, normalised=False)
    mark_time_rescale(ax_mean, ax_frac, rescale=_time_rescale_for(ctx.state.plot))
    ax_frac.set_ylabel("Fraction", fontsize=theme.PlotType.small, labelpad=5)
    from review.data.metric_labels import (
        METRIC_KEY_TO_LABEL as _MLB,
        fraction_title,
    )
    from review.domain import fold_change as _fc
    _metric_label = _MLB.get(ctx.state.channel.active_metric, "Mean Intensity")
    _thr_q = _threshold_words(ctx)
    _fc_suffix, _fc_label = _cell_words(ctx, used, cell_scale, fc_words)
    _tp_suffix = timepoint_title(target_ts_per_col, tp_str)
    ax_mean.set_title(
        f"{ctx.state.channel.active_channel.upper()} {_metric_label} per cell{_thr_q}{_fc_suffix}  —  {_tp_suffix}",
        color=tokens_for(ax_mean)[1], fontsize=theme.PlotType.body, fontweight="bold", pad=_hdr_pad)
    ax_mean.set_ylabel(f"{ctx.state.channel.active_channel.upper()} {_metric_label}{_fc_label}", fontsize=theme.PlotType.small, labelpad=5)
    # The fraction panel of the per-cell display modes is NOT normalised: its
    # value is ``n_above / n_total`` off the raw rows, and only the per-cell
    # *values* on the mean panel are scaled. Giving it the mean panel's
    # fold-change suffix labelled a raw fraction as a fold change —
    # ``draw_per_well_n_bars`` already guards against exactly this for the
    # events panel beside it.
    ax_frac.set_title(
        f"{fraction_title(ctx.state.channel.active_metric)}  —  {_tp_suffix}",
        color=tokens_for(ax_frac)[1], fontsize=theme.PlotType.body, fontweight="bold", pad=_hdr_pad)


#: Vertical room one value label occupies, in typographic points: the offset it
#: is drawn at plus its own cap height, rounded up. Used to lift the
#: significance brackets clear of the labels when both are on.
_LABEL_CLEARANCE_PT = 18


def _points_to_data_y(ax, points: float) -> float:
    """*points* of vertical space, expressed in *ax*'s data units.

    The labels are placed in points and the brackets in data, so one of the two
    has to be converted before they can be kept apart. Falls back to 8% of the
    current span when the figure has no usable transform yet (an axes that has
    never been drawn reports a degenerate bbox), which is the same step the
    brackets already use.
    """
    try:
        y0, y1 = ax.get_ylim()
        height_px = float(ax.get_window_extent().height)
        dpi = float(ax.figure.dpi)
        if height_px > 0 and dpi > 0:
            return abs(y1 - y0) * (points * dpi / 72.0) / height_px
    except (AttributeError, ValueError, ZeroDivisionError):
        swallowed("barplot: no usable transform for the bracket clearance")
    y0, y1 = ax.get_ylim()
    return abs(y1 - y0) * 0.08


#: Point size for the text over a bracket. The asterisk ladder is a couple of
#: glyphs and reads at the panel's own weight; a label carrying a p-value is a
#: whole expression, and on a plate of six groups there is one per bracket, so
#: it is set a step smaller to stay out of the bars' way. Both sizes are fixed
#: here for the same reason the value labels' is — the Properties sidebar's
#: font-size controls do not reach free text.
_BRACKET_STARS_PT = 8
_BRACKET_P_VALUE_PT = 7


def _significance_label_mode(ctx) -> str:
    """Which of the three bracket labels the user asked for.

    Read through ``getattr`` so a renderer driven with a hand-built state — a
    unit test calling ``draw_significance_brackets`` directly — falls back to
    the stars rather than raising. Those callers predate the setting, and the
    stars are what they have always drawn.
    """
    return str(getattr(getattr(ctx.state, "plot", None),
                       "significance_label_mode", "stars") or "stars")


def _bracket_font_pt(mode: str) -> int:
    """Point size for a bracket's text in *mode*."""
    return _BRACKET_P_VALUE_PT if mode in ("p", "both") else _BRACKET_STARS_PT


def _levels_are_far_enough_apart(ax, step: float, span: float,
                                 size_pt: float) -> bool:
    """Whether consecutive bracket levels can hold a line of *size_pt* text.

    The brackets stack at ``step`` data units apart and the axis is then set to
    exactly the span they occupy, so what a reader gets is a fixed panel divided
    into one row per comparison: ``step / span`` of the panel's height each. A
    number needs a whole line of that; an asterisk does not, which is why this
    question only arises now.

    Measured on the app's own bar figure (6.2 × 11.0 in at 100 dpi, three
    stacked panels, so the Mean panel is 249 px tall), comparing every pair of
    N groups: six groups give 10.6 px a level against a 7 pt line, and nothing
    collides; seven give 8.4 px and 17 of the 21 labels are printed through the
    line above them. The threshold below — the text's own point size in pixels
    — splits those two cases exactly, and every larger N with them.

    Returns ``True`` when it cannot measure. A figure that has never been drawn
    reports a degenerate bbox, and refusing the numbers on that basis would
    withhold what the user asked for over a missing transform rather than over
    a real shortage of room.
    """
    try:
        h_px = float(ax.get_window_extent().height)
        dpi = float(ax.figure.dpi)
        if h_px <= 0 or dpi <= 0 or span <= 0:
            return True
        return (step / span) * h_px >= size_pt * dpi / 72.0
    except (AttributeError, ValueError, ZeroDivisionError):
        swallowed("barplot: no usable transform for the bracket label fit")
        return True


#: Marks the "why there are no brackets" note, so a later pass — or a test —
#: can find it among the panel's other texts.
SIGNIFICANCE_NOTE_TAG = "_aw_significance_note"


def _val_col_label(col: str) -> str:
    """Readable name for a value column, for the no-brackets note.

    The note names the tested column and the drawn one side by side, so it has
    to read the way the channel menus do — ``GFP Mean Intensity``, not
    ``gfp_mean_intensity``. Falls back to the raw key for anything the label
    tables don't recognise, which is still more use than nothing.
    """
    col = str(col or "")
    if not col:
        return "—"
    from review.domain.ratio_models import is_ratio_key
    if is_ratio_key(col):
        return col.split(":", 1)[-1]
    from review.data.metric_labels import split_metric_col
    parts = split_metric_col(col)
    return parts[2] if parts else col


def _per_cell_mode_name(ctx) -> str:
    """Which per-cell mode is on, named as the control names it.

    The note has to point at a control the user can find. "Per-cell mode" would
    not: two separate controls reach it — the Display popover's Show selector
    (Beeswarm, Violin, Histogram) and the Properties sidebar's "Show: All points" —
    and the sidebar one is the reason this reads as a bug rather than a mode.
    """
    mode = per_cell_mode(ctx.state.bar)
    return f"Display ▾ Show: {MODE_NAMES[mode]}" if mode else "Show: All points"


def _no_significance(ctx, ax, reason: str) -> None:
    """Say on the figure why the Significance toggle produced less than was asked.

    Almost always that means no brackets at all, which is what the rest of this
    docstring is about. The one case that is not a decline is the label: when a
    run has too many comparisons for its p-values to be legible, the brackets
    are drawn with stars instead and the shortfall is reported here, because a
    panel showing a different label than the one the user picked is a silent
    substitution however many brackets it carries.

    Every way this renderer can decline to draw used to be a bare ``return``.
    Six of them, and only one said anything — so with "Show significance" on
    on the toolbar, a plot with no asterisks looked identical whether no test had
    been run, the test was run on another channel, the bars had moved to another
    timepoint, or every comparison genuinely came back drawable and simply had
    not been asked for. That is the silent-substitution failure CLAUDE.md §7
    names: degraded output indistinguishable from good output, with the software
    knowing and not saying.

    The reason goes **on the panel**, in muted type inside the top-left corner,
    where it is part of the figure and survives a copy or an export — and where
    the next redraw's ``cla()`` takes it away with every other artist.

    **It deliberately does not go to the status line.** That was the first
    design and it was wrong: ``ctx.notify.set_status`` writes the *persistent*
    status bar — the one its own docstring contrasts with the self-dismissing
    ``toast`` — so the message sat there after the condition that produced it had
    gone. Run a test and the panel note vanishes on the redraw while the status
    bar goes on insisting no comparison is stored, which is worse than saying
    nothing: it contradicts the plot above it and there is no redraw that can
    correct it, because a successful draw has no reason to write anything.

    A note that lives on the figure cannot go stale, because the thing that
    clears it is the same thing that would have replaced it.
    """
    if ax is None:
        return
    note = follows_theme(ax.text(
        0.01, 0.98, f"Significance: {reason}", transform=ax.transAxes,
        ha="left", va="top", fontsize=theme.PlotType.caption, color=tokens_for(ax)[2],
        zorder=6, clip_on=False), muted=True)
    setattr(note, SIGNIFICANCE_NOTE_TAG, True)


def draw_significance_brackets(ctx, items, *, ax_mean, ax_frac=None,
                               target_ts=None) -> None:
    """Draw the stored comparisons that belong over these bars (N7).

    Only acts when the user enabled "Significance"
    (``PlotState.show_significance``). Each run is drawn on the panel matching
    the **measure that was tested**: a "Fraction above threshold" test brackets
    the On-fraction panel (using each bar's fraction height); every other
    statistic (mean / mean-all / median) brackets the Mean panel.

    **A lookup, not a gate.** ``StatsState.runs`` is keyed by
    ``(val_col, target_t, stat)``, so this asks the store for every run whose
    context fits the bars currently drawn and draws all of them. When there was
    one stored run the same three fields could only be *compared* — draw it or
    draw nothing — and running a comparison on a second channel destroyed the
    first. Now a Mean comparison and a Fraction comparison of the same bars are
    on screen together, and switching the plot to another channel shows that
    channel's own comparison instead of showing none.

    A bracket is drawn for every compared pair whose both groups map to a bar —
    by replicate-set name, else by well membership; pairs that don't line up
    with the current bars are skipped. The BH-adjusted p drives the asterisk
    where available. No-op in per-cell mode (this is only called from the
    aggregate bar path).

    **Every way of drawing nothing reports itself** through
    :func:`_no_significance`. Declining is often right — the Statistics tab
    carries its own Channel, Property and Timepoint selectors, independent of
    the Plotting band's, so the two sides drift apart in ordinary use and a
    comparison drawn over the wrong bars would be worse than none. What was not
    deliberate is that it used to be silent: with the toggle reading "On", a
    plot without asterisks said nothing about why, so the feature read as
    unreliable rather than as conditional. Only the user switching the toggle
    off draws nothing and says nothing, because there the absence is what they
    asked for.
    """
    if not getattr(ctx.state.plot, "show_significance", False):
        return
    # ``feature_slice`` rather than attribute access: Statistics is removable,
    # this renderer is not, and ``ctx.state.stats`` *raises* when the feature is
    # absent. The old spelling was ``getattr(ctx.state.stats, "pairwise", [])``,
    # which reads as defensive and is not — ``getattr``'s default only covers a
    # missing *attribute*, and its first argument is evaluated before it is ever
    # called. A profile build without Statistics raised on every bar redraw with
    # the significance toggle on.
    stats_state = ctx.state.feature_slice("stats")
    if stats_state is None:
        _no_significance(ctx, ax_mean,
                         "the Statistics feature is not in this build.")
        return
    cur_val_col = str(getattr(ctx.state.channel, "active_val_col", "") or "")
    matching = stats_state.runs_matching(cur_val_col, target_ts)
    if not matching:
        _explain_no_matching_run(ctx, ax_mean, stats_state, cur_val_col, target_ts)
        return
    # Every run whose context fits these bars, not just one. Two runs differing
    # only in statistic are a Mean comparison and a Fraction comparison of the
    # same bars, and each belongs on its own panel — so both are drawn.
    for _records in matching:
        _draw_one_run(ctx, items, _records, ax_mean=ax_mean, ax_frac=ax_frac,
                      target_ts=target_ts)


def _explain_no_matching_run(ctx, ax_mean, stats_state, cur_val_col,
                             target_ts) -> None:
    """Say why the store held nothing drawable over these bars.

    Three different situations, and the user's next move differs in each: run a
    test, move a channel selector, or move a timepoint. Naming which one is the
    whole point of the note.
    """
    runs = getattr(stats_state, "runs", None) or {}
    if not runs:
        # "No test has been run" is the common reason and not the only one:
        # ``stats.compute_pairwise`` returns ``[]`` after a run too — under two
        # groups with wells, a group with under two replicate values, a
        # misconfigured KS test, scipy missing, or every pair erroring. In
        # several of those the Statistics tab has already printed the reason, so
        # a note denying a test happened would contradict the panel beside it.
        _no_significance(ctx, ax_mean,
                         "no comparison is stored — run a test on the "
                         "Statistics tab, or read its results panel if you "
                         "already did.")
        return
    same_col = [k for k in runs if k is not None and k[0] == cur_val_col]
    if not same_col:
        others = sorted({_val_col_label(k[0]) for k in runs if k is not None})
        _no_significance(
            ctx, ax_mean,
            f"the stored comparison{'s are' if len(others) != 1 else ' is'} on "
            f"{', '.join(others) or 'another measure'}; these bars show "
            f"{_val_col_label(cur_val_col)}.")
        return
    # Right column, wrong timepoint. Named through the Properties → Time
    # correction so the note reads in the units of the ticks beside it.
    _rs = _time_rescale_for(ctx.state.plot)
    _have = ", ".join(timepoint_label(t) for t in sorted({_rescale_tp(k[1], _rs) for k in same_col}))
    _shown = ", ".join(timepoint_label(_rescale_tp(t, _rs)) for t in (target_ts or []))
    _no_significance(
        ctx, ax_mean,
        f"the stored comparison{'s' if len(same_col) != 1 else ''} for "
        f"{_val_col_label(cur_val_col)} {'are' if len(same_col) != 1 else 'is'} "
        f"at {_have}; these bars show {_shown}.")


def _match_pairs_to_bars(ctx, items, pairwise, *, xs, rec_tp, val_attr,
                         spread_attr, has_attr):
    """Resolve one run's compared pairs onto the bars actually drawn.

    Returns ``(x_by_key, top_by_key, matched)`` — where each bar sits, how
    tall it is including its spread, and the ``(p, key_a, key_b, adjusted)``
    tuples that have a bar at both ends. ``adjusted`` says whether the ``p``
    beside it is the Benjamini-Hochberg adjusted value, which the label has to
    know: printed as a number it is quoted by name, and ``p`` and ``p_BH`` are
    different claims about the same pair.

    Extracted from the drawing so that function stays under the complexity
    ratchet after the store became keyed, and because "which compared pair
    goes over which bar" is a question with no matplotlib in it.
    """
    # ``keys``/``xs`` are parallel to ``items``. In multi-timepoint mode one key
    # appears once per timepoint, so a dict built by key alone keeps only the
    # last position — and the bracket for a test run at t=0 was drawn over the
    # bars of the last timepoint on the axis. Restrict both the positions and
    # the bar heights to the timepoint the test was actually run at, when the
    # record names one.
    def _same_tp(it) -> bool:
        if rec_tp is None:
            return True
        try:
            return tp_close(float(getattr(it, "tp", float("nan"))), float(rec_tp))
        except (TypeError, ValueError):
            return True

    tested = [(it, x) for it, x in zip(items, xs) if _same_tp(it)]
    if not tested:
        tested = list(zip(items, xs))
    x_by_key = {it.key: x for it, x in tested}
    # Positions are restricted to the tested timepoint; **bar heights are
    # not**. The y-limit below is computed from ``top_by_key``, so scanning
    # only the tested timepoint shrank the axis to that timepoint's bars and
    # clipped every other timepoint's bars off the figure — measured, a panel
    # holding bars of 10, 12, 100 and 110 came back with a limit of 30.5.
    # Heights are scanned over every item so the y-limit still covers the
    # tallest bar on the axis — but only the keys that have a *position* at the
    # tested timepoint can carry a bracket, and reading a missing one raises.
    top_by_key: dict[str, float] = {}
    for it in items:
        if it.key not in x_by_key:
            continue
        val = getattr(it, val_attr, float("nan"))
        if getattr(it, has_attr, False) and not math.isnan(val):
            sp = getattr(it, spread_attr, 0.0)
            sp = sp if (sp and sp > 0) else 0.0
            top_by_key[it.key] = max(top_by_key.get(it.key, val + sp), val + sp)

    # Map each compared group to a bar. Prefer a name match (Statistics groups
    # auto-seeded from the replicate sets share their names); fall back to a
    # WELLS match so a comparison still lands on the right bar when the
    # Statistics group and the bar's replicate set are named differently.
    wells_to_key: dict[frozenset, str] = {}
    rset_names: set[str] = set()
    for rset in plot_replicate_sets(ctx):
        fw = frozenset(getattr(rset, "wells", []) or [])
        if fw:
            wells_to_key.setdefault(fw, rset.name)
            rset_names.add(rset.name)
    # Per-well bars are keyed by the well token itself, so a Statistics group
    # holding exactly that one well has no replicate set to match through. Map
    # each such bar to its own well, skipping any key that is a replicate set's
    # name — there the key stands for whatever wells that set pools, which is
    # not necessarily the single well of the same name.
    well_paths = ctx.state.dataset.well_paths
    for key in top_by_key:
        if key in rset_names or key not in well_paths:
            continue
        wells_to_key.setdefault(frozenset({key}), key)

    def _bar_key_for(name, wells) -> str | None:
        if name in top_by_key:
            return name
        fw = frozenset(wells or [])
        if fw:
            return wells_to_key.get(fw)
        return None

    matched = []  # (p_show, key_a, key_b, adjusted)
    for r in pairwise:
        ka = _bar_key_for(r.get("a"), r.get("a_wells"))
        kb = _bar_key_for(r.get("b"), r.get("b_wells"))
        if ka and kb and ka != kb and ka in top_by_key and kb in top_by_key:
            matched.append((float(r.get("p_adj", r.get("p", 1.0))), ka, kb,
                            _p_is_adjusted(r, pairwise)))

    return x_by_key, top_by_key, matched


def _p_is_adjusted(record, pairwise) -> bool:
    """Whether *record*'s drawn p is the BH-adjusted one rather than the raw p.

    ``compute_pairwise`` stamps ``p_adj_applied`` on every record it writes, so
    the answer is stored rather than guessed for every run this app produces —
    including a restored saved plot, which re-runs ``compute_pairwise`` rather
    than persisting records. The fallback covers records built by hand, which in
    practice means test fixtures, and there the count is the answer:
    ``_bh_adjust`` adjusts nothing unless there are at least two comparisons to
    adjust across, and a run's records are exactly its comparisons that produced
    a p-value. Guessing from ``p_adj != p`` would have been the wrong test —
    a single adjusted p can equal its raw value, and one comparison's *unadjusted*
    p is stored under ``p_adj`` too.
    """
    if "p_adj_applied" in record:
        return bool(record.get("p_adj_applied"))
    return "p_adj" in record and len(pairwise) > 1


def _draw_one_run(ctx, items, pairwise, *, ax_mean, ax_frac, target_ts) -> None:
    """Draw the brackets for one stored run on the panel its statistic names."""
    rec0 = pairwise[0]
    rec_tp = rec0.get("target_t")
    # Route to the panel for the tested measure. All entries in one run share the
    # same statistic, so the first entry decides the target panel + value field.
    stat = str(rec0.get("stat", "mean"))
    if stat == "fraction":
        ax, val_attr, spread_attr, has_attr = ax_frac, "frac", "frac_spread", "has_frac"
    else:
        ax, val_attr, spread_attr, has_attr = ax_mean, "mean", "spread", "has_mean"
    if ax is None:
        # The tested measure's panel isn't on this figure. Note it on the Mean
        # panel when that is the one still present, so the message has somewhere
        # to land even though its own panel does not.
        _no_significance(
            ctx, ax_mean,
            "the panel this test belongs on is not on this figure.")
        return
    keys = list(getattr(ctx.runtime.barplot, "xs_keys", []) or [])
    xs = list(getattr(ctx.runtime.barplot, "xs", []) or [])
    if not keys or len(keys) != len(xs):
        _no_significance(ctx, ax,
                         "the bar positions for this layout aren't available.")
        return

    x_by_key, top_by_key, matched = _match_pairs_to_bars(
        ctx, items, pairwise, xs=xs, rec_tp=rec_tp, val_attr=val_attr,
        spread_attr=spread_attr, has_attr=has_attr)
    if not matched:
        # Significance is on and a test has run, but no comparison lines up with
        # the current bars (e.g. per-well bars, or groups spanning several bars).
        # The one gate that already said something; it now says it on the panel
        # too, like the rest.
        _no_significance(ctx, ax,
                         "no comparison matches the current bars — pool "
                         "replicates so each compared group is a single bar.")
        return

    # Shortest spans lowest so nested brackets stack cleanly.
    matched.sort(key=lambda m: abs(x_by_key[m[1]] - x_by_key[m[2]]))
    y0, y1 = ax.get_ylim()
    base = max(top_by_key.values())
    # The value labels, when they are on, sit at that same ``value + spread``
    # anchor — the brackets and the text would be placed on the same band, and
    # the first bracket at ``base + 8%`` of the span lands inside the label's
    # own line. Start above them instead: this is the label's offset plus its
    # cap height, converted from the points they are drawn in to the data units
    # the brackets are placed in, so the clearance holds at any panel height.
    if value_label_settings(ctx)[0]:
        base += _points_to_data_y(ax, _LABEL_CLEARANCE_PT)
    # Where the brackets are allowed to reach. Growing the axis to fit them
    # works only while nothing overrules the growth — and something does:
    # ``apply_export_style_to_current`` runs at the end of ``redraw_bars`` and
    # re-applies the user's own axis limits **last**. A limit set on this panel
    # therefore clipped the brackets straight back off the top, and because
    # ``clip_on`` is False they were not clipped so much as drawn outside the
    # panel entirely. Nothing had gone wrong by this function's own reckoning —
    # every gate passed, the artists exist — so nothing said anything, and the
    # asterisks simply were not there. That is the one shape of this bug the
    # notes above cannot describe, because it is not a decline.
    #
    # So the ceiling is read here instead, and the brackets are stacked to fit
    # under it. The user's limit wins: it is an explicit statement about the
    # panel, and quietly overriding it to make room would trade one silent
    # substitution for another.
    ceiling = _user_y_ceiling(ctx, ax)
    if ceiling is None:
        step = ((y1 - y0) or 1.0) * 0.08
        top = base + step * (len(matched) + 1)
    else:
        headroom = float(ceiling) - base
        if headroom <= 0:
            _no_significance(
                ctx, ax,
                "the y-limit set for this panel leaves no room above the bars "
                "for the brackets — raise it or clear it in Properties → Axes.")
            return
        step = headroom / (len(matched) + 1)
        top = float(ceiling)
    # What the brackets say, and whether this panel has the room to say it.
    # Resolved once for the run rather than per bracket: the mode is a single
    # setting, and the fit is a property of the stack as a whole.
    #
    # A numeric label is a whole line of text where an asterisk is a glyph, so
    # past a certain number of comparisons the rows the stack divides the panel
    # into are shorter than the text that goes in them, and the labels print
    # through each other. Falling back to the stars keeps every bracket and
    # every verdict — what is dropped is the precision, which is exactly what
    # would have been unreadable — and the panel says so, because a figure that
    # silently shows a different label than the one that was asked for is the
    # substitution CLAUDE.md §7 forbids. Widening the step cannot help: ``top``
    # is derived from it and ``set_ylim`` below rescales the growth straight
    # back out, which is measured, not assumed.
    _mode = _significance_label_mode(ctx)
    _size = _bracket_font_pt(_mode)
    if _mode in ("p", "both") and not _levels_are_far_enough_apart(
            ax, step, top - y0, _size):
        _no_significance(
            ctx, ax,
            f"{len(matched)} comparisons leave too little room to print the "
            "p-values, so the brackets show stars — compare fewer groups, or "
            "raise this panel's height, to read the numbers.")
        _mode, _size = "stars", _BRACKET_STARS_PT
    fg = tokens_for(ax)[1]
    for level, (p_show, ka, kb, p_adjusted) in enumerate(matched):
        xa, xb = x_by_key[ka], x_by_key[kb]
        if xa > xb:
            xa, xb = xb, xa
        y = base + step * (level + 1)
        h = step * 0.25
        (bracket_line,) = ax.plot(
            [xa, xa, xb, xb], [y, y + h, y + h, y],
            lw=1.0, color=fg, marker="None", linestyle="-",
            zorder=6, clip_on=False)
        # The export-style pass stamps the per-plot data marker onto every
        # Line2D in ``ax.lines``; tag this bracket so it's skipped and keeps its
        # flat solid shape (otherwise it renders as a row of circles).
        bracket_line._aw_no_style_override = True
        # ``fg`` is the *screen* ink while the card is in screen mode, and a
        # capture flips the card to publication without redrawing — so an
        # untagged bracket went onto white paper still near-white.
        follows_theme(bracket_line)
        follows_theme(ax.text(
            (xa + xb) / 2.0, y + h,
            significance_label(p_show, _mode, adjusted=p_adjusted),
            ha="center", va="bottom", fontsize=_size, color=fg,
            zorder=6, clip_on=False))
    # Grow the y-limit so the top bracket clears the panel (keeps the floor).
    # When the user set their own ceiling this is already that number, so the
    # export-style pass re-applying it a moment later is a no-op rather than a
    # clip.
    ax.set_ylim(y0, top)
    # Opt-in diagnostic (``review_bar_debug``). Every way this function can
    # decline now says so on the figure, so a report of "the toggle is on, no
    # note appeared, and the asterisks are still missing" means the brackets
    # were drawn and something downstream removed or hid them. That is a
    # different investigation, and it needs the count this line prints — how
    # many comparisons arrived, how many resolved to bars, and where they were
    # put — rather than another round of reading.
    _bar_debug(
        f"significance drew {len(matched)}/{len(pairwise)} bracket(s) on "
        f"{'frac' if stat == 'fraction' else 'mean'} at y={base:.4g}..{top:.4g} "
        f"(ceiling={'auto' if ceiling is None else ceiling}) keys="
        + repr([m[1:3] for m in matched])
    )


def draw_grouped_bar_mode(
    ctx,
    *,
    ax_mean,
    ax_frac,
    ax_n,
    active_rsets,
    target_ts: list[float],
    tp_str: str,
    threshold: float,
    band_lbl: str,
    use_sem: bool,
) -> None:
    """Render the canonical grouped-bar (or per-well) view.

    The items returned by :func:`collect_bar_items` are already in
    drag-order, already fold-change-normalized, and already carry their
    display labels and colours — this function is just the renderer
    wrapper that paints axes-decorations around the shared ``BarItem``
    draw loop. A miss sink tracks any timepoint where the vs-control
    denominator couldn't be resolved so the user gets one status
    warning instead of silently empty bars.
    """
    fc_misses: set = set()
    use_groups, items, _ = collect_bar_items_for_app(ctx, target_ts, miss_sink=fc_misses)
    # *Then relative to*: the reference conditions are 1 by construction and are
    # drawn as the dotted line instead of as bars (``annotate_relative_to``).
    items = _rel_annotations.visible_bars(ctx, items)
    _render_bar_items(
        ax_mean=ax_mean,
        ax_frac=ax_frac,
        ax_n=ax_n,
        use_groups=use_groups,
        items=items,
        threshold=threshold,
        warn_color=theme.Colors.warn,
        border_color=theme.Colors.hairline,
        placeholder_color=theme.Colors.text_disabled,
        disabled_well_color=theme.Colors.plot_undefined_ink,
        err_bar_color=theme.Colors.err_bar,
        fc_active=bool(ctx.state.plot.fold_change_active),
        bar_color=mono_bar_color(ctx.state.plot),
        ctx=ctx,
    )
    # Not when *Split by* displaced the clusters: the split has replaced each
    # cluster's well/rset identity with the variable's value and moved the
    # sample onto every tick (``_decorate._carry_displaced_band``), so a footer
    # here would only repeat the band header already drawn above the panel,
    # once per panel. Keyed on the notice the decorator records exactly when it
    # displaced a band, not on the setting: a split whose variable produced no
    # bands left the well clusters in place, and they still want their footer.
    _slice = ctx.state.feature_slice("bar")
    if (str(getattr(ctx.state.plot, "bar_group_mode", "well") or "well") == "well"
            and len(target_ts) > 1
            and not str(getattr(_slice, "split_notice", "") or "")):
        # Sized per panel by the style pass that ends every redraw (and runs on
        # every Properties edit), from that panel's "Group label size".
        _xtick_axes = [ax_mean, ax_frac] + ([ax_n] if ax_n is not None else [])
        _annotate_cluster_footers(items, _xtick_axes,
                                  xs=list(getattr(ctx.runtime.barplot, "xs", None) or []))
    ax_frac.set_ylabel("Fraction", fontsize=theme.PlotType.small, labelpad=5)
    _ch = ctx.state.channel.active_channel.upper()
    from review.data.metric_labels import (
        METRIC_KEY_TO_LABEL as _MLB,
        fraction_title,
        events_per_fov_title, events_total_title,
    )
    from review.domain import fold_change as _fc
    _metric_label = _MLB.get(ctx.state.channel.active_metric, "Mean Intensity")
    _metric_key = ctx.state.channel.active_metric
    _thr_q = _threshold_words(ctx)
    # One set of words per panel: each panel's baseline is resolved on its own.
    _fc_suffix, _fc_suffix_frac, _fc_suffix_n = (
        _fc.fold_change_suffix_for(ctx, "bar", fallback=_fc.baseline_fallbacks(ctx, _fc.bar_baselines_used(items, panel)))
        + _rel_suffix(ctx) for panel in (_fc.PANEL_MEAN, _fc.PANEL_FRAC, _fc.PANEL_EVENTS))
    _fc_label = _fc.fold_change_suffix_for(
        ctx, "bar", fallback=_fc.baseline_fallbacks(ctx, _fc.bar_baselines_used(items, _fc.PANEL_MEAN)),
        count=False) + _rel_suffix(ctx)
    _tp_suffix = timepoint_title(target_ts, tp_str)
    # Cluster headers (annotate_cluster_headers) sit at y≈1.02 over every panel;
    # when any survive normalization, push each panel's title up so it clears
    # them rather than overlapping. items were normalized in place by render_bar_items.
    # A second split level (*Then by*) stacks a second header row, so the title
    # clears both; ``cluster_header_pad`` is shared with Batch Export's figure.
    ax_mean.set_title(
        f"{_ch} {_metric_label}{_thr_q} ± {band_lbl}{_fc_suffix}  —  {_tp_suffix}",
        color=tokens_for(ax_mean)[1], fontsize=theme.PlotType.body, fontweight="bold",
        pad=cluster_header_pad(items),
    )
    ax_mean.set_ylabel(f"{_ch} {_metric_label}{_fc_label}", fontsize=theme.PlotType.small, labelpad=5)
    ax_frac.set_title(
        f"{fraction_title(_metric_key)}{_fc_suffix_frac}  —  {_tp_suffix}",
        color=tokens_for(ax_frac)[1], fontsize=theme.PlotType.body, fontweight="bold",
        pad=cluster_header_pad(items),
    )
    if ax_n is not None:
        fov_active = ctx.state.plot.use_fov_replicates
        if fov_active:
            n_title = f"{events_per_fov_title(_metric_key, band_lbl)}{_fc_suffix_n}  —  {_tp_suffix}"
            n_ylabel = "N(above)/FOV"
        else:
            n_title = f"{events_total_title(_metric_key)}{_fc_suffix_n}  —  {_tp_suffix}"
            n_ylabel = "N(above)"
        ax_n.set_title(
            n_title, color=tokens_for(ax_n)[1], fontsize=theme.PlotType.body, fontweight="bold",
            pad=cluster_header_pad(items),
        )
        ax_n.set_ylabel(n_ylabel, fontsize=theme.PlotType.small, labelpad=5)
    # Significance brackets (N7) — the helper extends the Mean panel's top to fit
    # the brackets. User y-limits (if any) are applied last by
    # ``apply_export_style_to_current`` at the end of ``redraw_bars``.
    _rel_slice = ctx.state.feature_slice("bar")
    if getattr(_rel_slice, "rel_applied", False):
        # The Statistics tab's stored comparisons test raw values; bracketing
        # ratios of ratios with them would attach a p to a number it is not
        # about. The interaction p above each bar is this figure's test.
        if getattr(ctx.state.plot, "show_significance", False):
            _no_significance(
                ctx, ax_mean,
                "brackets withheld — the bars are relative to a baseline, and "
                "the stored comparisons test raw values. The p above each bar "
                "is the interaction test.")
    else:
        draw_significance_brackets(ctx, items, ax_mean=ax_mean, ax_frac=ax_frac,
                                   target_ts=target_ts)
    _rel_annotations.annotate_relative_to(
        ctx, items, list(getattr(ctx.runtime.barplot, "xs", None) or []),
        ax_mean, ax_frac, ax_n)
    # Derived from the items' own outcomes rather than from the timepoint set
    # alone: with a control per member, "control missing at t=24" does not say
    # which control or how many bars it cost, and it cannot say anything at all
    # about a bar whose control was never assigned.
    _shortfall = _pairing_mod.shortfall_from_items(items, timepoints=fc_misses)
    if _shortfall:
        ctx.notify.set_status(_shortfall)
    ctx.runtime.barplot.canvas.draw_idle()


#: The bar figure's fixed margins: three stacked panels with room between them
#: for one line of tick labels and the next panel's title.
BAR_FIGURE_MARGINS = dict(hspace=0.65, top=0.96, bottom=0.10, left=0.15, right=0.97)


def _multiline_ticks(fig) -> bool:
    """Whether any panel's x tick labels run to more than one line."""
    return any("\n" in label.get_text() for ax in fig.axes for label in ax.get_xticklabels())


def _ticks_reach_the_next_panel(fig) -> bool:
    """Whether any panel's x tick labels, as the style pass left them, reach down to the next panel's title.

    Measured, not inferred from the text: the tick fit stands crowded one-line
    names on end and wraps others, after the renderer wrote them, so a label
    with no line break can still run through the panel below.
    """
    axes = [ax for ax in fig.axes if ax.get_visible()]
    if len(axes) < 2:
        return False
    fig.draw_without_rendering()
    canvas = fig.canvas
    renderer = canvas.get_renderer() if hasattr(canvas, "get_renderer") else fig._get_renderer()
    for upper, lower in zip(axes, axes[1:]):
        boxes = [t.get_window_extent(renderer) for t in upper.get_xticklabels()
                 if t.get_visible() and t.get_text()]
        if not boxes:
            continue
        floor = lower.title.get_window_extent(renderer).y1 if lower.title.get_text() else \
            lower.get_window_extent(renderer).y1
        if min(b.y0 for b in boxes) < floor:
            return True
    return False


def _style_bar_figure(ctx) -> None:
    """The style pass, with the layout the ticks need.

    The fixed margins leave room for one line of tick labels between a panel
    and the title of the panel below it. A tick naming its control runs to two
    lines (``A01`` / ``÷ B01``), and with both fold-change stages more, so its
    labels were drawn over the next panel's title — and when they were too wide
    to lie flat and were stood on end, down through the panel itself. A figure
    with multi-line ticks is laid out by the tight engine, which makes the room
    from the text as drawn; one without keeps the fixed margins, set again
    because switching the engine off leaves the axes where it last put them.

    The renderer's text is not the whole answer: the style pass's tick fit
    stands crowded one-line names on end, or wraps them, after this decision.
    So a figure styled with the fixed margins is measured afterwards, and
    styled once more with the tight engine when its ticks reach the next
    panel's title (:func:`_ticks_reach_the_next_panel`).
    """
    fig = ctx.runtime.barplot.fig
    canvas = getattr(ctx.runtime.barplot, "canvas", None)
    if fig is not None:
        tight = _multiline_ticks(fig)
        if getattr(fig, "_aw_tight_layout", False) and not tight:
            fig.set_layout_engine(None)
            fig.subplots_adjust(**BAR_FIGURE_MARGINS)
        fig._aw_tight_layout = tight
    apply_export_style_to_current(ctx, fig, canvas)
    if fig is not None and not fig._aw_tight_layout and _ticks_reach_the_next_panel(fig):
        fig._aw_tight_layout = True
        apply_export_style_to_current(ctx, fig, canvas)


def _threshold_words(ctx) -> str:
    """The mean panel's " (above threshold)", only while a cutoff applies to the active column."""
    from review.core.threshold_note import cut_applies
    from review.data.metric_labels import threshold_qualifier

    return threshold_qualifier(cut_applies(ctx, ctx.state.channel.active_val_col, channel=ctx.state.channel.active_channel))


def redraw_bars(ctx) -> None:
    """Top-level bar plot redraw (drives the Bar Plots tab)."""
    if plots_held(ctx):  # a load draws the visible tab once, at its end (core/plot_hold.py)
        return
    if not ctx.widgets.has("_ax_bar_mean"):
        return
    ax_mean = ctx.widgets.get_or_none("_ax_bar_mean")
    ax_frac = ctx.widgets.get_or_none("_ax_bar_frac")
    ax_n = ctx.widgets.get_or_none("_ax_bar_n")
    for _ax in (ax_mean, ax_frac, ax_n):
        if _ax is not None:
            _ax.cla()
            forget_renderer_marks(_ax)

    use_sem = ctx.state.plot.use_sem
    band_lbl = spread_label(use_sem)
    # The ON cutoff follows the value column: shapes keep every cell, spot
    # counts read ThreshCountOn, intensities read ThreshFracOn.
    threshold = on_cutoff_for_column(
        ctx, ctx.state.channel.active_val_col,
        channel=ctx.state.channel.active_channel)
    from review.core.channel_state_controller import on_cut_not_set
    from review.core.threshold_note import blank_for_unset_cut
    # A cutoff nobody set that cuts nothing draws a 1.0 / N panel for every well;
    # it is replaced by a sentence saying so, after the panels are drawn.
    cut_not_set = on_cut_not_set(ctx, ctx.state.channel.active_val_col,
                                 channel=ctx.state.channel.active_channel)

    active_rsets = plot_replicate_sets(ctx)
    # Keep the Display-popover toggles (notably "Pool Replicates", hidden until
    # replicate sets exist) in sync on every redraw — covers the case where the
    # user just created a replicate set, which otherwise never refreshed the
    # button's visibility.
    refresh_bar_layout_btn_state(ctx)
    refresh_order_lists(ctx, ctx.runtime.barplot.fig)

    _ch = ctx.state.channel.active_channel.upper()
    from review.data.metric_labels import (
        METRIC_KEY_TO_LABEL as _MLB,
        fraction_title,
        events_per_fov_title, events_total_title,
    )
    from review.domain import fold_change as _fc
    _metric_label = _MLB.get(ctx.state.channel.active_metric, "Mean Intensity")
    _metric_key = ctx.state.channel.active_metric
    _thr_q = _threshold_words(ctx)
    _fc_suffix = _fc.fold_change_suffix_for(ctx, "bar")
    apply_ax_style(ax_mean,
                   f"{_ch} {_metric_label}{_thr_q} ± {band_lbl}{_fc_suffix}",
                   f"{_ch} {_metric_label}{_fc_suffix}")
    apply_ax_style(ax_frac, f"{fraction_title(_metric_key)}{_fc_suffix}", "Fraction" + _fc_suffix)
    if ax_n is not None:
        fov_active = ctx.state.plot.use_fov_replicates
        if fov_active:
            apply_ax_style(
                ax_n,
                f"{events_per_fov_title(_metric_key, band_lbl)}{_fc_suffix}",
                "N(above)/FOV",
            )
        else:
            apply_ax_style(
                ax_n, f"{events_total_title(_metric_key)}{_fc_suffix}",
                "N(above)",
            )
    _set_frac_ylim(ctx, ax_frac)
    mark_time_rescale(ax_mean, ax_frac, ax_n,
                      rescale=_time_rescale_for(ctx.state.plot))

    if not ctx.state.dataset.well_paths:
        draw_bar_empty_state(ctx, ax_mean, ax_frac, NO_DATASET_MESSAGE, ax_n=ax_n)
        return
    from review.core.selection_controller import has_plottable_selection
    # One answer to "is there anything to draw?", in core, next to the state
    # it reads: the four renderers each spelled the condition out and could
    # therefore disagree with the placeholder drawn over them.
    if not has_plottable_selection(ctx):
        # One line, where this used to paint the same sentence onto all three
        # panels. On screen it is invisible — the tab's shared placeholder covers
        # this canvas and says it properly — but the figure is what Export,
        # Save figure, Copy and Save-to-gallery write, and those carry no
        # placeholder with them. A blank rectangle in the gallery is degraded
        # output that does not say so, which is the rule this branch is about.
        draw_bar_empty_state(ctx, ax_mean, ax_frac, EMPTY_SELECTION_EXPORT_NOTE,
                             ax_n=ax_n, message_on_first_only=True)
        return

    tp_list = resolve_bar_timepoints(ctx)
    if not tp_list:
        draw_bar_empty_state(ctx, ax_mean, ax_frac, "Select a timepoint above", ax_n=ax_n)
        return
    target_ts = [t for t, _ in tp_list]
    # The panel titles ("t = … h") are read off the same figure as the tick
    # labels, so they follow the rescale factor too — the selection keys these
    # come from stay in the hours the pipeline parsed.
    _tp_rescale = _time_rescale_for(ctx.state.plot)
    tp_strs = [_rescale_tp(t, _tp_rescale) for t in target_ts]
    tp_str_combined = ", ".join(tp_strs)

    if _nw_bars.draw(ctx, ax_mean, ax_frac, ax_n, target_ts, timepoint_title(target_ts, tp_str_combined)):
        _style_bar_figure(ctx)
        return
    if draw_per_cell_bar_mode(
        ctx,
        ax_mean=ax_mean,
        ax_frac=ax_frac,
        ax_n=ax_n,
        active_rsets=active_rsets,
        target_ts=target_ts,
        tp_str=tp_str_combined,
        threshold=threshold,
    ):
        # The seventh way the brackets go missing, and the only one
        # ``draw_significance_brackets`` cannot report on, because the per-cell
        # path returns here without ever calling it. Violin, Beeswarm and
        # Properties → Statistics → "Show: All points" all route through
        # ``draw_per_cell_bar_mode``, and none of them draws a bar: there is no
        # bar top for a bracket to sit on and no bar for a compared group to
        # resolve to. So the comparison is withheld — correctly — and, like
        # every other withheld comparison, it says so rather than leaving the
        # user to notice the asterisks are gone.
        #
        # "All points" is the one that reads as a bug rather than a mode: it is
        # a Properties-sidebar setting rather than a visible mode switch, so the
        # asterisks disappear from what still looks like the same plot.
        if getattr(ctx.state.plot, "show_significance", False):
            _no_significance(
                ctx, ax_mean,
                f"{_per_cell_mode_name(ctx)} draws each column's cells rather "
                f"than one bar, and the brackets need bars to sit on.")
        _decline_relative_for_cells(ctx, ax_mean)
        if cut_not_set:
            blank_for_unset_cut(ax_frac, ax_n)
        from review.core.observation_band import stamp_cells_footer
        stamp_cells_footer(ctx, ctx.runtime.barplot.fig)
        note_weak_baselines(ctx.runtime.barplot.fig)
        _style_bar_figure(ctx)
        return
    draw_grouped_bar_mode(
        ctx,
        ax_mean=ax_mean,
        ax_frac=ax_frac,
        ax_n=ax_n,
        active_rsets=active_rsets,
        target_ts=target_ts,
        tp_str=tp_str_combined,
        threshold=threshold,
        band_lbl=band_lbl,
        use_sem=use_sem,
    )
    if cut_not_set:
        blank_for_unset_cut(ax_frac, ax_n)
    from review.core.observation_band import stamp_cells_footer
    stamp_cells_footer(ctx, ctx.runtime.barplot.fig)
    note_weak_baselines(ctx.runtime.barplot.fig)
    _style_bar_figure(ctx)


def _decline_relative_for_cells(ctx, ax_mean) -> None:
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
    slice_.rel_notice = (f"Then relative to: not applied — {_per_cell_mode_name(ctx)} "
                         f"draws each column's cells. Switch to bars to see it.")
    _rel_annotations.annotate_relative_to(ctx, [], [], ax_mean)


#: Written onto an otherwise-empty figure so an *exported* copy states its own
#: shortfall. Never read on screen: the shared EmptyState placeholder is in front
#: of this canvas whenever it is drawn.
EMPTY_SELECTION_EXPORT_NOTE = "No wells selected — nothing to plot."


def draw_bar_empty_state(ctx, ax_mean, ax_frac, message: str, *, ax_n=None,
                         message_on_first_only: bool = False) -> None:
    # Honour Screen vs Publication mode so the placeholder doesn't render
    # as a glaring white block when the rest of the ctx is dark.
    _bg, _title_fg, _muted_fg, _grid, _spine = tokens_for(ax_mean)
    try:
        ax_mean.figure.set_facecolor(_bg)
    except Exception:
        swallowed()  # was: pass (silent except)
    axes = [ax_mean, ax_frac]
    if ax_n is not None:
        axes.append(ax_n)
    for i, ax in enumerate(axes):
        ax.set_facecolor(_bg)
        # An empty message means a caller whose words live on the tab's shared
        # placeholder instead; it still wants the themed, axis-less blank canvas
        # behind it. ``message_on_first_only`` writes the note once rather than
        # once per panel — the stutter that made this state unreadable before.
        if message and not (message_on_first_only and i):
            follows_theme(ax.text(
                0.5, 0.5, message,
                transform=ax.transAxes,
                ha="center", va="center",
                color=_muted_fg, fontsize=theme.PlotType.emph,
            ), muted=True)
        ax.set_axis_off()
    ctx.runtime.barplot.canvas.draw_idle()


def resolve_bar_timepoints(ctx) -> list[tuple]:
    """Return the list of ``(float, str)`` timepoints currently selected.

    ``BarPlotState.tp_selections`` is authoritative once populated: an
    empty selection there means "show nothing", regardless of what the
    hidden ``_bar_tp_cb`` combo still carries. We only fall back to the
    combo before the popup has been populated at all (e.g. very early
    after construction, before ``update_bar_tp_menu`` ran), so the
    legacy single-tp shape still works on a fresh ctx.
    """
    sels = ctx.state.bar.tp_selections if hasattr(ctx, "state") else None
    if isinstance(sels, dict) and sels:
        out: list[tuple] = []
        for tp_str, on in sels.items():
            if not on:
                continue
            try:
                out.append((float(tp_str), tp_str))
            except (TypeError, ValueError):
                continue
        out.sort(key=lambda p: p[0])
        return out
    # Fallback: derive from the hidden combo (popup not yet populated).
    tp_str = ctx.runtime.barplot.tp_var.currentText() if (ctx.runtime.barplot.tp_var is not None) else ""
    if tp_str in ("—", ""):
        return []
    try:
        return [(float(tp_str), tp_str)]
    except ValueError:
        return []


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
    follows_theme(ax_mean.text(0.5, 0.5, class_ratio_not_per_cell(val_col), transform=ax_mean.transAxes,
                               ha="center", va="center", wrap=True, color=tokens_for(ax_mean)[2], fontsize=theme.PlotType.body),
                  muted=True)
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
    show_mode = str(getattr(ctx.state.plot, "bar_show_mode", "mean_spread") or "mean_spread")
    mode = per_cell_mode(ctx.state.bar)
    use_per_cell = bool(mode) or show_mode == "all_pts"
    if not use_per_cell:
        return False
    if _class_ratio_has_no_cells(ctx, ax_mean):
        return True
    ordered_keys = ctx.runtime.barplot.current_keys()
    plot = ctx.state.plot
    group_mode = getattr(plot, "bar_group_mode", "well")
    pool_reps = bool(getattr(plot, "bar_pool_replicates", True))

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
    from matplotlib.ticker import MaxNLocator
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
            ax_n.bar(xi, bar_val, width=bar_w, color=color, alpha=0.85, zorder=3, linewidth=0)
            if _draw_err and err_val > 0:
                ax_n.errorbar(xi, bar_val, yerr=err_val * _ci_scale, fmt="none", ecolor=theme.Colors.err_bar, elinewidth=1.4, capsize=4, zorder=4)
            # Value labels (Properties → Overlays). This panel draws the same
            # mean-and-spread the aggregate path does, from a different
            # collector, so it labels them the same way — a rule honoured on
            # one of two functions that draw one panel is the half-sweep this
            # codebase keeps paying for.
            if _labels_on:
                label_bar(ax_n, xi, bar_val, err_val, draw_err=_draw_err,
                          ci_scale=_ci_scale, fmt=_label_fmt)
        else:
            ax_n.bar(xi, 0, width=bar_w, color=theme.Colors.text_disabled, linewidth=1, edgecolor=theme.Colors.plot_undefined_ink, linestyle="--", zorder=3)
    ax_n.set_xticks(xs)
    ax_n.set_xticklabels(xlabels, rotation=45 if n > 8 else 0, ha="right" if n > 8 else "center", fontsize=theme.PlotType.caption)
    own_xtick_angle(ax_n, 45 if n > 8 else 0, "right" if n > 8 else "center")
    xlim_lo = (min(xs) - 0.6) if xs else -0.6
    xlim_hi = (max(xs) + 0.6) if xs else 0.4
    ax_n.set_xlim(xlim_lo, xlim_hi)
    # Use float ticks when the bar shows a per-FOV mean (Aggregate FOVs
    # toggle on); otherwise the events-above value is an integer count.
    cur_lo, cur_hi = ax_n.get_ylim()
    # The labels sit above the error caps, so the panel needs the extra
    # headroom the aggregate panels get — otherwise the tallest column's label
    # is drawn over the title. The *span* multiplier, not the bar panels' one:
    # this top is a matplotlib autoscale that has already had its own margin,
    # not a raw scan of the data.
    ax_n.set_ylim(0, max(cur_hi * (_LABEL_HEADROOM if _labels_on else 1.0), 1))
    ax_n.yaxis.set_major_locator(MaxNLocator(integer=not per_fov_spread))
    setattr(ax_n, "_categorical_xaxis", True)
    from review.data.metric_labels import (
        events_per_fov_title, events_total_title,
    )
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
    ax_n.set_title(_n_title, color=tokens_for(ax_n)[1], fontsize=theme.PlotType.body,
                   fontweight="bold", pad=6)
    ax_n.set_ylabel(_n_ylabel, fontsize=theme.PlotType.small, labelpad=5)
