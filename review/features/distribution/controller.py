"""Distribution tab rendering.

Histograms / KDE / violin plots of the active value column at a chosen
timepoint, grouped per replicate set or per well. The active column is
ratio-aware (handled transparently by ``data_loading.resolve_value_series``).
"""

from __future__ import annotations

from review.domain.column_histogram import note_counts
from review.domain.fold_change_scopes import plots_held

import math
from collections.abc import Iterable, Sequence

import numpy as np

from review.data.data_loading import _all_fluor_values_filtered, get_all_timepoints, iter_plot_groups
from review.features.distribution._pooled import collect_distribution, exact_range, pool_replicates, sampled_note
from core.safe import swallowed
from review.core.plot_style import (
    apply_export_style_to_current, figure_prefs, relayout, style_legend,
)
from review.core.channel_state_controller import (
    active_channel_label, get_all_fluor_gates, on_cutoff_for_column,
)
from review.core.observation_band import stamp_cells_footer
from review.features.distribution import _observations as _nw_dist
from review.features.distribution._key_room import keep_room_for_key
from review.core.plot_style import forget_renderer_marks, mark_position_axes, own_xtick_angle
from ui import theme


# Reached when the selection *is* non-empty and still produced no values — a
# timepoint nothing matched, gating that excluded every cell, wells whose CSVs
# hold no rows for this metric. The "no wells selected" half of what this used to
# say is the tab's shared empty-state placeholder now, so naming it here too
# would be one message covering two causes the user can act on differently.
NO_DATA_MSG = (
    "No values to plot.\n"
    "Try another channel, metric, or timepoint — or check the cell gating."
)


# ── Log-scale single source of truth ────────────────────────────────────────
# The Distribution tab has two controls for each axis' log scale: the on-plot
# "log x"/"log y" checkboxes and the Properties-sidebar "X log"/"Y log" toggles.
# The sidebar writes the per-figure axis pref (``x_log``/``y_log``) and the
# export-style pass applies it *last*, so it used to silently override whatever
# the on-plot checkbox / renderer set — the button looked dead / inverted. These
# helpers make that per-figure pref the single source of truth: both controls
# read and write it, and it drives both the calculation (bin edges / KDE grid)
# and the axis scale. ``ctx.state.distribution.log_*`` is kept mirrored so the
# existing view-state persistence is unchanged.

def get_distribution_axis_log(ctx, axis: str) -> bool:
    """Read the unified log flag for ``axis`` ("x"/"y") from the figure pref,
    falling back to the mirrored feature-state field (first load / migration)."""
    key = "x_log" if axis == "x" else "y_log"
    state_attr = "log_x" if axis == "x" else "log_y"
    fig = ctx.widgets.get_or_none("_distribution_fig")
    if fig is not None:
        prefs = figure_prefs(ctx, fig)
        # An explicitly-set pref wins; when unset, seed it from the mirrored
        # state so a persisted button choice survives the first redraw.
        if key in prefs._axis:  # type: ignore[attr-defined]
            return bool(prefs[key])
    return bool(getattr(ctx.state.distribution, state_attr, False))


def set_distribution_axis_log(ctx, axis: str, on: bool) -> None:
    """Write the unified log flag for ``axis`` to the figure pref and mirror it
    into the feature-state field (for view-state persistence)."""
    key = "x_log" if axis == "x" else "y_log"
    state_attr = "log_x" if axis == "x" else "log_y"
    setattr(ctx.state.distribution, state_attr, bool(on))
    fig = ctx.widgets.get_or_none("_distribution_fig")
    if fig is not None:
        figure_prefs(ctx, fig)[key] = bool(on)


def _gaussian_kde(values: Sequence[float], grid: np.ndarray) -> np.ndarray:
    """Silverman's-rule Gaussian KDE evaluated on *grid*.

    Hand-rolled fallback so the distribution tab works without scipy. Returns
    an array of the same shape as *grid*.
    """
    arr = np.asarray(values, dtype=float)
    arr = arr[np.isfinite(arr)]
    n = arr.size
    if n < 2:
        return np.zeros_like(grid)
    sd = float(np.std(arr, ddof=1))
    if sd <= 0.0:
        return np.zeros_like(grid)
    iqr = float(np.subtract(*np.percentile(arr, [75, 25])))
    sigma = min(sd, iqr / 1.34) if iqr > 0 else sd
    h = 0.9 * sigma * (n ** (-1.0 / 5.0))
    if h <= 0.0:
        return np.zeros_like(grid)
    # Summed over the values a block at a time. The whole ``grid x values``
    # matrix at once costs ``8 * grid.size * n`` bytes per temporary, and the
    # expression makes four of them: at the 200,000-value sample cap that is
    # about 1.3 GB on the GUI thread for one curve, and a selection under an
    # uncapped build reached tens of GB and took the process down. The block
    # bounds it at ``8 * _KDE_BLOCK_CELLS`` bytes per temporary; the arithmetic
    # per value is unchanged, so the curve is the same to rounding.
    grid = np.asarray(grid, dtype=float)
    flat = grid.reshape(-1)
    block = max(1, _KDE_BLOCK_CELLS // max(1, flat.size))
    total = np.zeros(flat.shape, dtype=float)
    for start in range(0, n, block):
        diff = (flat[:, None] - arr[None, start:start + block]) / h
        total += np.exp(-0.5 * diff * diff).sum(axis=1)
    return (total / (math.sqrt(2.0 * math.pi) * n * h)).reshape(grid.shape)


#: Grid points x values evaluated at once by :func:`_gaussian_kde` — 2M float64
#: cells, 16 MB per temporary, whatever the number of values.
_KDE_BLOCK_CELLS = 2_000_000


def _axis_span(values_lists: Iterable[Sequence[float]], log_x: bool,
               value_range: tuple[float, float] | None) -> tuple[float, float, bool] | None:
    """``(lo, hi, log_spaced)`` for the value axis, or ``None`` with nothing finite to span.

    The one rule the bin edges and the KDE grid share. On a logarithmic axis
    the span is the **positive** values', log-spaced: a value at or below zero
    has no place on that axis, and spacing the edges linearly from a negative
    minimum (which is what a background-subtracted intensity gives) drew bars
    of wildly unequal width across it. ``_non_positive_note`` states how many
    values that leaves off. With no positive value at all there is nothing a
    log axis can show, and the span is the linear one.

    *value_range* is every value's range when the drawn values are a sample;
    its lower end is used when it is positive, and otherwise the smallest
    positive value drawn.
    """
    chunks = [np.asarray(vs, dtype=float) for vs in values_lists]
    pooled = np.concatenate(chunks) if chunks else np.empty(0)
    pooled = pooled[np.isfinite(pooled)]
    if value_range is not None:
        lo, hi = value_range
    elif pooled.size:
        lo, hi = float(pooled.min()), float(pooled.max())
    else:
        return None
    log_spaced = False
    if log_x and hi > 0:
        if lo <= 0:
            positive = pooled[pooled > 0]
            lo = float(positive.min()) if positive.size else lo
        log_spaced = lo > 0
    if hi <= lo:
        hi = lo * 10.0 if log_spaced else lo + 1.0
    return lo, hi, log_spaced


def _spaced(span, n: int) -> np.ndarray:
    if span is None:
        return np.linspace(0.0, 1.0, n)
    lo, hi, log_spaced = span
    if log_spaced:
        return np.logspace(math.log10(lo), math.log10(hi), n)
    return np.linspace(lo, hi, n)


def _grid_for(values_lists: Iterable[Sequence[float]], n_pts: int = 200, log_x: bool = False,
              value_range: tuple[float, float] | None = None) -> np.ndarray:
    """Build an x-axis grid spanning all per-group min/max (*value_range* when given)."""
    return _spaced(_axis_span(values_lists, log_x, value_range), n_pts)


def _empty_msg(ax, message: str = "") -> None:
    # Preserve the facecolor that the caller already applied via
    # apply_axes_style; matplotlib's ax.clear() resets it otherwise.
    fc = ax.get_facecolor()
    ax.clear()
    forget_renderer_marks(ax)
    ax.set_facecolor(fc)
    fig = ax.figure
    if fig is not None:
        fig.set_facecolor(fc)
    # Themed muted token, not a hard-coded "gray": this message has to stay
    # legible in Screen and Publication mode alike, and every other on-axes
    # message in Review already reads its colour from the theme.
    from review.core.plot_style import follows_theme, tokens_for
    _bg, _title_fg, _muted_fg, _grid, _spine = tokens_for(ax)
    follows_theme(ax.text(
        0.5, 0.5, message or NO_DATA_MSG,
        ha="center", va="center", transform=ax.transAxes,
        fontsize=theme.PlotType.emph, color=_muted_fg,
    ), muted=True)
    ax.set_axis_off()


def _apply_export_style(ctx) -> None:
    """Push the user's Export Style prefs (font sizes, grid, limits, …) onto
    the distribution figure. Called at the end of each redraw so toggling
    grid/log/etc. in the sidebar configurator sticks across re-renders.
    """
    fig = ctx.widgets.get_or_none("_distribution_fig")
    canvas = ctx.widgets.get_or_none("_distribution_canvas")
    if fig is None:
        return
    try:
        apply_export_style_to_current(ctx, fig, canvas)
    except Exception:
        swallowed()  # was: pass (silent except)


def _apply_card_style(ctx, ax) -> None:
    """Re-apply the active card's plot theme to *ax* after ``ax.clear()``.

    The other plot tabs route through ``review.plot_style.apply_ax_style``
    which already does this; the distribution renderer didn't, so on initial
    load the dark Screen-mode tokens never reached the axes (the user saw
    matplotlib's default white background instead).
    """
    from widgets.plot_card import apply_axes_style
    card = ctx.widgets.get_or_none("_distribution_card")
    mode = getattr(card, "_plot_theme", "screen") if card is not None else "screen"
    apply_axes_style(ax, mode)


def _shared_bin_edges(
    values_lists: Iterable[Sequence[float]], bins: int, log_x: bool,
    value_range: tuple[float, float] | None = None,
) -> np.ndarray:
    """Compute a single set of bin edges spanning every group's data.

    Histograms previously called ``ax.hist(vals, bins=N)`` per group;
    matplotlib then picked edges from each group's own min/max, so the
    bars across groups didn't line up and comparison was meaningless.
    Pool every group's values once, derive ``bins + 1`` edges from the
    combined range, then pass the edge array to every per-group hist
    call so the same x-axis bins are shared across groups.
    """
    return _spaced(_axis_span(values_lists, log_x, value_range), max(2, int(bins)) + 1)


#: Tag on the note that counts the values a logarithmic axis cannot show.
NON_POSITIVE_NOTE_TAG = "_aw_distribution_non_positive_note"


def non_positive_count(groups, exact) -> tuple[int, int]:
    """``(values at or below zero, values)`` over the groups — every value's, when the groups are a sample."""
    below = total = 0
    for i, (_name, _color, vals) in enumerate(groups):
        e = exact[i] if exact else None
        if e is None:
            arr = np.asarray(vals, dtype=float)
            arr = arr[np.isfinite(arr)]
            below += int((arr <= 0).sum())
            total += int(arr.size)
            continue
        total += int(e.n)
        if e.lo <= 0:
            # Every value from the minimum up to zero, counted over the whole pool.
            below += int(e.hist(np.array([e.lo, np.nextafter(0.0, 1.0)]))[0])
    return below, total


def non_positive_note(groups, exact, log_x: bool) -> str:
    """The sentence a log-x figure carries when some of its values are at or below zero, else ``""``."""
    if not log_x:
        return ""
    below, total = non_positive_count(groups, exact)
    if below == 0:
        return ""
    share = 100.0 * below / total
    return (f"{below:,} of {total:,} values ({share:.1f}%) are at or below zero "
            "and are not on the logarithmic axis")


def _has_on_cutoff(ctx) -> bool:
    """True when a threshold line would mark anything on this histogram.

    The line marks where the ON population starts, so it is drawn only when
    there is a cut to see. Two cases have none:

    * shape/morphology, which is measured against no cutoff at all;
    * a count metric sitting at its sub-minimum default, which admits every
      cell. Drawing that one is worse than omitting it — matplotlib expands the
      x-limits to reach a line at -1, so a histogram whose data starts at 0 gets
      a dead left margin and an orange marker hanging in negative-spot space,
      which is exactly the artifact this test exists to prevent for shapes.
    """
    from review.core.channel_state_controller import on_cutoff_for_column
    from review.domain.metric_registry import (
        CUTOFF_COUNT, CUTOFF_NONE, cutoff_kind_for_column,
    )
    val_col = ctx.state.channel.active_val_col
    kind = cutoff_kind_for_column(val_col)
    if kind == CUTOFF_NONE:
        return False
    if kind == CUTOFF_COUNT:
        from review.domain.gating_state import DEFAULT_THRESH_COUNT_ON
        cutoff = on_cutoff_for_column(
            ctx, val_col, channel=ctx.state.channel.active_channel)
        return cutoff > DEFAULT_THRESH_COUNT_ON
    return True


def _setup_axes(ctx, n_axes: int):
    """Reconfigure the distribution figure to host *n_axes* stacked subplots.

    Reuses the existing axes when the count already matches (avoids the
    expensive ``fig.clear()`` + figure-canvas resize on every redraw);
    otherwise wipes the figure and lays out ``n_axes`` stacked subplots
    with ``hspace=0.02`` so the faceted layout reads as one connected
    chart instead of a list of separate panels. The first axis is
    aliased back onto ``app._distribution_ax`` for back-compat with
    older code paths that pluck the single axis directly.
    """
    from review.core.plot_style import reconfigure_stacked_axes

    def _build(fig):
        if n_axes == 1:
            axes = [fig.add_subplot(1, 1, 1)]
            fig.subplots_adjust(top=0.93, bottom=0.12, left=LEFT_MARGIN, right=0.97)
        else:
            axes = list(fig.subplots(n_axes, 1, sharex=True))
            # Minimal vertical padding so the stacked histograms read as
            # one chart rather than ``n`` disconnected panels; the
            # outer margins leave enough room for a suptitle + x-label.
            fig.subplots_adjust(
                top=0.93, bottom=0.10, left=LEFT_MARGIN, right=0.97, hspace=0.02,
            )
        return axes

    axes = reconfigure_stacked_axes(ctx.widgets.get("_distribution_fig"), n_axes, _build)
    for ax in axes:
        _apply_card_style(ctx, ax)
        ax._aw_fit_to_panel = None            # the axes is reused: no fit left from a last draw (``_key_room``)
    # First axis aliased back onto the registry for older single-axis readers.
    ctx.widgets.register("_distribution_ax", axes[0])
    ctx.widgets.register("_distribution_axes", axes)
    return axes


def shown_timepoint(ctx) -> float | None:
    """The timepoint the page draws: the loaded timepoint nearest the shared focus timepoint (N5), or the first when
    none is set — what its Timepoint control shows (``controls.DistributionStore``), the export writes and the cell
    export scopes. ``None`` with no timepoint loaded. Offered from ``tp_options`` (``refresh_timepoints``)."""
    from review.core.timepoint_sync import current_focus_tp, nearest_index

    tps = list(ctx.state.distribution.tp_options or ())
    if not tps:
        return None
    i = nearest_index(tps, current_focus_tp(ctx))
    return tps[i if i is not None else 0]


def set_timepoint(ctx, tp) -> None:
    """The page's Timepoint chosen: publish it as the shared focus timepoint (N5). In Split View the other pane redraws
    live from the signal; otherwise the value is set silently, this page redraws, and the other tabs pick it up on
    their next show."""
    from review.core.timepoint_sync import set_focus_tp

    if ctx.runtime.split.active:
        set_focus_tp(ctx, tp)
    else:
        set_focus_tp(ctx, tp, emit=False)
        redraw_distribution(ctx)


def refresh_timepoints(ctx) -> None:
    """Read the plate's timepoints into the state the Timepoint control offers (``DistributionState.tp_options``):
    on show and on a channel change, never per redraw, because the read touches every well."""
    try:
        ctx.state.distribution.tp_options = [float(t) for t in get_all_timepoints(ctx)]
    except (KeyError, AttributeError, TypeError, ValueError):
        ctx.state.distribution.tp_options = []
    refresh_controls(ctx)


def refresh_controls(ctx) -> None:
    """Re-read every control of the page from the state (``ui.controls.binding.Binder``)."""
    binder = ctx.widgets.get_or_none("_distribution_binder")
    if binder is not None:
        binder.refresh()


def redraw_distribution(ctx) -> None:
    """Redraw the Distribution tab. A8 teardown: takes ``ctx`` — widgets via
    ``ctx.widgets``, state via ``ctx.state``, and every shared render leaf
    (get_all_fluor_gates / iter_plot_groups / the label + threshold + export-style
    leaves) is now ctx-native, so the renderer names no god-object."""
    if plots_held(ctx):  # a load draws the visible tab once, at its end (core/plot_hold.py)
        return
    canvas = ctx.widgets.get_or_none("_distribution_canvas")
    fig = ctx.widgets.get_or_none("_distribution_fig")
    if canvas is None or fig is None:
        return

    val_col = ctx.state.channel.active_val_col
    fluor_gates = get_all_fluor_gates(ctx)
    ratios = ctx.state.channel.ratio_index

    shown = shown_timepoint(ctx)
    tp_h: float = float("nan") if shown is None else shown
    mode = ctx.state.distribution.mode or "Histogram + KDE"
    bins = int(ctx.state.distribution.bins or 40)
    # Read the unified log flags from the per-figure axis pref (single source of
    # truth shared with the Properties sidebar), then reflect them back onto the
    # on-plot checkboxes so a sidebar toggle keeps the checkbox in lockstep. The
    # same values drive the calculation (bin edges / KDE grid) and the axis, so
    # bins are never computed in a different scale than the axis is drawn in.
    log_x = get_distribution_axis_log(ctx, "x")
    log_y = get_distribution_axis_log(ctx, "y")
    # Seed the figure pref + mirror the feature-state field from the resolved
    # value, so the authoritative export-style pass reads exactly what the
    # renderer draws (covers the migration case where an old session persisted
    # only ``state.log_*`` and the pref was still unset — otherwise the export
    # pass would force the axis linear against the button).
    set_distribution_axis_log(ctx, "x", log_x)
    set_distribution_axis_log(ctx, "y", log_y)
    # The controls follow what is about to be drawn: the log axes a Properties-sidebar toggle changed, the pool switch
    # greyed while no replicate set is on the plate, the timepoint the focus moved to.
    refresh_controls(ctx)
    layout_choice = ctx.state.distribution.layout or "Overlay"

    tp_filter = tp_h if math.isfinite(tp_h) else None
    nanowell = _nw_dist.nanowell_groups(ctx, tp_filter)
    from review.domain.size_classes import is_class_ratio_column, class_ratio_not_per_cell

    if nanowell is None and is_class_ratio_column(val_col):
        # A size-class ratio has no value per cell to draw a distribution of: say so, rather than drawing its 1s
        # and 0s as if they were one.
        _empty_msg(_setup_axes(ctx, 1)[0], class_ratio_not_per_cell(val_col))
        canvas.draw_idle()
        return
    if nanowell is not None:
        nw_groups, nw_label, nw_footer = nanowell
        _draw_distribution(ctx, canvas, nw_groups, mode, bins, log_x, log_y, tp_h, layout_choice, None)
        _nw_dist.label_and_footer(fig, nw_label, nw_footer)
        relayout(ctx, fig)        # the footer was written after the layout was set
        canvas.draw_idle()
        return
    def compute():
        return _collect_cells(ctx, val_col, fluor_gates, ratios, tp_filter)

    def draw(collected) -> None:
        groups, exact, pool = collected
        try:
            _draw_distribution(ctx, canvas, groups, mode, bins, log_x, log_y, tp_h, layout_choice, exact)
            stamp_cells_footer(ctx, fig)
        finally:
            if pool is not None:
                pool.close()

    # Wells the row cache does not hold are read from disk, which from a network
    # share or a slow drive takes long enough to freeze the window: that read
    # goes to a worker and the plot says what it is waiting for. A selection
    # held in memory draws here, synchronously, as it always did.
    from review.core import background_read
    to_read = background_read.wells_not_held(ctx, _member_wells(ctx))
    if to_read and background_read.start(ctx, READ_KEY, compute, on_done=draw, discard=_release,
                                         on_failed=lambda message: _say_read_failed(ctx, canvas, message),
                                         title="Distribution"):
        _say_reading(ctx, canvas, len(to_read))
        return
    background_read.cancel(ctx, READ_KEY)
    draw(compute())


#: The Distribution tab's key in ``review.core.background_read``.
READ_KEY = "distribution"


def _member_wells(ctx) -> list[str]:
    """Every well the cells figure draws from: each plotted member's wells."""
    from review.data.data_loading import plot_group_well_lists

    return [w for _name, wells, _rset in plot_group_well_lists(ctx, False, pool=pool_replicates(ctx)) for w in wells]


def _collect_cells(ctx, val_col, fluor_gates, ratios, tp_filter) -> tuple:
    """``(groups, exact, pool)``: the cells figure's arrays, from wells and state alone — no widget.

    Safe on a worker (``review.core.background_read``). *pool* is ``None`` when
    the selection fits under the sampling cap and every value is drawn; the
    caller closes it otherwise, once the figure is drawn.
    """
    pooled = collect_distribution(ctx, val_col=val_col, fluor_gates=fluor_gates, ratios=ratios,
                                  tp_filter=tp_filter, display_label=_display_label_for)
    if pooled is not None:
        return pooled
    groups: list[tuple[str, str, np.ndarray]] = []
    for name, color, df in iter_plot_groups(ctx, fallback_to_all=False, pool=pool_replicates(ctx)):
        vals = _all_fluor_values_filtered(
            df, val_col=val_col,
            fluor_gates=fluor_gates,
            ratios=ratios,
            tp_filter=tp_filter,
        )
        if vals.size:
            # Legend / violin / facet labels use the sample-definition display
            # label when one is defined (the raw name stays the CSV identity in
            # iter_plot_groups, which the export path keys on).
            groups.append((_display_label_for(ctx, name), color, vals))
    return groups, None, None


def _release(collected) -> None:
    """Close a superseded result's spilled pool, if it has one."""
    if collected and collected[2] is not None:
        collected[2].close()


def _say_reading(ctx, canvas, n_wells: int) -> None:
    """Put the waiting sentence on the plot while its wells are read off the window's thread."""
    axes = _setup_axes(ctx, 1)
    _empty_msg(axes[0], f"Reading {n_wells} well{'s' if n_wells != 1 else ''} from disk…")
    canvas.draw_idle()


def _say_read_failed(ctx, canvas, message: str) -> None:
    axes = _setup_axes(ctx, 1)
    _empty_msg(axes[0], f"Could not read the wells: {message}")
    canvas.draw_idle()


def _draw_distribution(ctx, canvas, groups, mode, bins, log_x, log_y, tp_h, layout_choice, exact) -> None:
    """Draw *groups*; *exact* (see ``distribution/_pooled.py``) when they are a sample."""

    if not groups:
        axes = _setup_axes(ctx, 1)
        _empty_msg(axes[0])
        _apply_export_style(ctx)
        canvas.draw_idle()
        return

    # Faceted layout only makes sense for histogram modes — KDE-only
    # curves are thin and read fine overlaid, CDF curves are monotone
    # so overlap isn't an issue, and Violin already groups visually by
    # its own design. Other modes silently ignore the layout combo.
    is_faceted = (
        layout_choice.startswith("Faceted")
        and mode in ("Histogram", "Histogram + KDE")
        and len(groups) > 1
    )

    if is_faceted:
        _render_faceted_histograms(ctx, groups, mode, bins, log_x, tp_h, log_y=log_y, exact=exact)
    else:
        axes = _setup_axes(ctx, 1)
        ax = axes[0]
        ax.set_axis_on()
        _render_overlay(ctx, ax, groups, mode, bins, log_x, tp_h, log_y=log_y, exact=exact)
    _note_sampled(ctx, groups, exact)
    if mode not in PER_GROUP_MODES:                      # those put the value on y; Log X does not apply
        _note_non_positive(ctx, groups, exact, log_x)

    # Re-apply theme text colours after the renderers set titles/labels.
    # `apply_axes_style` is called inside `_setup_axes` *before* the title
    # exists; matplotlib then created the title text object at its
    # default dark-grey colour, which read as low-contrast against the
    # dark plot bg (and broke entirely after the H20 palette reconcile).
    _retint_axes_text(ctx)
    _apply_export_style(ctx)
    canvas.draw_idle()


def _display_label_for(ctx, name: str) -> str:
    """Resolve the legend display label for an ``iter_plot_groups`` name.

    ``iter_plot_groups`` yields the raw identity — a well token (when no
    replicate sets are active) or a replicate-set name. A user-defined
    sample-definition label, when present, should show in the legend instead:
    a well token resolves through ``well_display_label``; a replicate-set name
    resolves through ``replicate_display_label`` (group name, with a well-label
    fallback for generic names). This mirrors what the Line / Bar plots already
    do. The raw ``name`` is left untouched in ``iter_plot_groups`` because the
    CSV export path keys its columns on it.

    A8 teardown: pure ctx — the display-label leaves all take ``ctx`` now.
    """
    from review.domain.plot_members import plot_replicate_sets
    from review.domain.selections_model import (
        replicate_display_label,
        well_display_label,
    )
    try:
        if name in (ctx.state.dataset.well_paths or {}):
            return well_display_label(ctx, name)
        for rset in plot_replicate_sets(ctx):
            if getattr(rset, "name", None) == name:
                return replicate_display_label(ctx, rset)
    except Exception:
        swallowed()  # was: pass (silent except)
    return name


def _retint_axes_text(ctx) -> None:
    """Recolour the title + axis labels of every axis on the distribution
    figure using the active card's plot theme. Run after the renderers
    so titles set via ``ax.set_title(...)`` pick up the right ink.
    """
    fig = ctx.widgets.get_or_none("_distribution_fig")
    if fig is None:
        return
    from widgets.plot_card import plot_tokens
    card = ctx.widgets.get_or_none("_distribution_card")
    mode = getattr(card, "_plot_theme", "screen") if card is not None else "screen"
    _bg, fg, _muted, _grid, _spine = plot_tokens(mode)
    from ui import theme as _theme
    sec = fg if mode == "publication" else _theme.Colors.text_secondary
    for ax in fig.axes:
        try:
            if ax.get_title():
                ax.title.set_color(fg)
            ax.xaxis.label.set_color(sec)
            ax.yaxis.label.set_color(sec)
        except Exception:
            swallowed()  # was: pass (silent except)
    # Faceted-mode uses a figure-level suptitle, not per-axis titles —
    # without this it kept matplotlib's default black ink and disappeared
    # into the dark screen-mode background.
    suptitle = getattr(fig, "_suptitle", None)
    if suptitle is not None:
        try:
            suptitle.set_color(fg)
        except Exception:
            swallowed()  # was: pass (silent except)


def _n_of(exact, i: int, vals) -> int:
    """How many values group *i* has: every one when it was sampled (*exact*), else its drawn count."""
    e = exact[i] if exact else None
    return e.n if e is not None else int(np.asarray(vals).size)


def _hist(ax, exact, i: int, vals, edges, *, name: str, **kw) -> None:
    """``ax.hist`` of group *i* — counted over every value when it was sampled.

    A sampled group's bars are its whole histogram, drawn as weights on the bin
    left edges, which matplotlib turns into the same density as ``hist`` of the
    values themselves.
    """
    e = exact[i] if exact else None
    if e is None:
        bars, counts = ax.hist(vals, bins=edges, **kw)[2], np.histogram(vals, edges)[0]
    else:
        counts = e.hist(edges)
        bars = ax.hist(edges[:-1], bins=edges, weights=counts.astype(float), **kw)[2]
    note_counts(bars, group=name, timepoint=None, edges=edges, counts=counts)


def _state_every_value(parts, exact) -> None:
    """Redraw a sampled violin's marks from every value: the median line, the
    extrema caps and the bar between them. Only the body stays the sample's."""
    def _move(name, ys):
        coll = parts.get(name)
        if coll is None:
            return
        segs = coll.get_segments()
        for i, e in enumerate(exact):
            if e is None:
                continue
            (x0, _a), (x1, _b) = segs[i]
            y0, y1 = ys(e)
            segs[i] = [[x0, y0], [x1, y1]]
        coll.set_segments(segs)

    _move("cmedians", lambda e: (e.median, e.median))
    _move("cmins", lambda e: (e.lo, e.lo))
    _move("cmaxes", lambda e: (e.hi, e.hi))
    # The bar is vertical: same x at both ends, from every value's min to max.
    _move("cbars", lambda e: (e.lo, e.hi))
    # ``set_segments`` leaves the axes' data limits at the sample's range, so a
    # heavy tail's true maximum would be drawn above the top of the figure.
    ax = next((c.axes for c in parts.values() if hasattr(c, "axes") and c.axes is not None), None)
    if ax is not None:
        ax.update_datalim([(i + 1, y) for i, e in enumerate(exact) if e is not None for y in (e.lo, e.hi)])
        ax.autoscale_view()


#: The mode that draws each group's values as a vertical histogram beside the others (``review.domain.column_histogram``).
HISTOGRAM_PER_GROUP = "Histogram (per group)"
#: The modes with one column per group and the value on y — no threshold line on x, no faceting.
PER_GROUP_MODES = ("Violin (per group)", HISTOGRAM_PER_GROUP)
#: The gid of the per-group histogram's bars and of its note.
HISTOGRAM_GID, HISTOGRAM_NOTE_GID = "distribution-histogram", "distribution-histogram-note"
#: The gid of a group's dots, drawn in place of a histogram for a group of too few values.
HISTOGRAM_DOTS_GID = "distribution-histogram-dots"


def _column_edges(finite, bins: int, log_y: bool, rng) -> np.ndarray:
    """The column histograms' shared edges: ``_shared_bin_edges`` over every group, and under *log_y* over the
    positive values only, so a value ≤ 0 is left off the log axis (and counted by the caller) rather than turning the
    whole figure's bins linear — the rule ``review.domain.column_histogram.shared_edges`` applies on the other
    surfaces. With no positive value at all there is nothing to place on a log axis, and the edges stay linear.

    A sampled selection's range (*rng*) is over every value; when its low end is ≤ 0 the lowest edge is the sample's
    smallest positive value, the nearest bound known without another pass over the pool, so a positive value below
    it in the unsampled rest is not placed."""
    if not log_y:
        return _shared_bin_edges(finite, bins, False, value_range=rng)
    positive = [arr[arr > 0] for arr in finite]
    pooled = np.concatenate(positive) if positive else np.empty(0)
    if pooled.size == 0:
        return _shared_bin_edges(finite, bins, False, value_range=rng)
    lo = float(rng[0]) if rng is not None and rng[0] > 0 else float(pooled.min())
    hi = float(rng[1]) if rng is not None else float(pooled.max())
    return _shared_bin_edges(positive, bins, True, value_range=(lo, max(hi, lo)))


def _render_column_histograms(ax, groups, bins: int, log_y: bool, exact, rng) -> None:
    """Each group's values as a vertical histogram mirrored about its column, beside the others, as the violin is
    laid out: one set of bin edges for every group (the tab's own, ``_shared_bin_edges``, log-spaced under Y log),
    every group's bars summing to 1, and one width scale, so widths compare across groups. A sampled group is counted
    over every value (*exact*), as the tab's other histograms are; its median tick is every value's."""
    from review.domain.column_histogram import histograms_from_counts

    finite = [np.asarray(vals, dtype=float)[np.isfinite(np.asarray(vals, dtype=float))] for _, _, vals in groups]
    edges = _column_edges(finite, bins, log_y, rng)
    log = bool(log_y) and edges.size > 1 and edges[0] > 0     # ``_shared_bin_edges`` spaces logarithmically then
    counts, ns, offs = [], [], []
    for i, arr in enumerate(finite):
        e = exact[i] if exact else None
        if e is not None:
            counts.append(e.hist(edges))
            ns.append(int(e.n))
            # Every value ≤ 0 of the group, counted over all of them: [-inf, 0) and [0, the smallest positive float].
            offs.append(int(e.hist(np.array([-np.inf, 0.0, np.nextafter(0.0, 1.0)])).sum()) if log else 0)
        else:
            counts.append(np.histogram(arr[arr > 0] if log else arr, edges)[0])
            ns.append(int(arr.size))
            offs.append(int(np.count_nonzero(arr <= 0)) if log else 0)
    hist = histograms_from_counts(edges, counts, ns, off_axis=offs, log=log)
    half = 0.4
    for i, (name, color, _vals) in enumerate(groups):
        bottoms, heights, lefts, widths = hist.bars(i, i + 1, half)
        if len(bottoms):
            bars = ax.barh(bottoms, widths, height=heights, left=lefts, align="edge", color=color, alpha=0.55, linewidth=0)
            note_counts(bars, group=name, timepoint=None, edges=edges, counts=counts[i])
            for patch in bars:
                patch.set_gid(HISTOGRAM_GID)
        elif hist.as_dots(i) and finite[i].size:
            # Too few values for a histogram: its values as dots, as every histogram renderer draws them, and the
            # note counts the group — a median tick alone looked like a column with nothing to show.
            ax.scatter(np.full(finite[i].size, i + 1.0), finite[i], color=color, s=16, zorder=3, gid=HISTOGRAM_DOTS_GID)
        if ns[i]:
            e = exact[i] if exact else None
            median = e.median if e is not None else float(np.median(finite[i]))
            ax.hlines(median, i + 1 - half * 0.6, i + 1 + half * 0.6, colors=color, lw=1.4, zorder=4)
    labels = [name for name, _, _ in groups]
    ax.set_xticks(range(1, len(labels) + 1))
    ax.set_xticklabels(labels, rotation=30, ha="right", fontsize=theme.PlotType.small)
    own_xtick_angle(ax, 30, "right")
    ax.set_xlim(0.4, len(labels) + 0.6)
    mark_position_axes(ax, y=False)                      # columns 1…n, one per group: no X log
    if log:
        ax.set_yscale("log")
    ax.set_ylabel("Value")
    note = hist.note("group")
    if note:
        from review.core.plot_style import follows_theme, tokens_for

        text = ax.text(0.99, 0.98, note, transform=ax.transAxes, ha="right", va="top", fontsize=theme.PlotType.caption,
                       color=tokens_for(ax)[2], gid=HISTOGRAM_NOTE_GID)
        text.set_in_layout(False)
        follows_theme(text, muted=True)


def _render_overlay(ctx, ax, groups, mode, bins, log_x, tp_h, *, log_y=False, exact=None) -> None:
    """Single-axis renderer covering every mode (Hist / Hist+KDE / KDE / CDF / Violin / Histogram per group).

    *exact*, when given, is aligned with *groups* (``distribution/_pooled.py``):
    their values are then a sample, and the counts, ranges, bars and medians
    drawn come from it instead.
    """
    rng = exact_range(exact)
    if mode == HISTOGRAM_PER_GROUP:
        _render_column_histograms(ax, groups, bins, log_y, exact, rng)
    elif mode == "Violin (per group)":
        data = [vals for _, _, vals in groups]
        labels = [name for name, _, _ in groups]
        parts = ax.violinplot(data, showmeans=False, showmedians=True)
        if exact:
            _state_every_value(parts, exact)
        for i, body in enumerate(parts.get("bodies", [])):
            body.set_facecolor(groups[i][1])
            body.set_edgecolor(groups[i][1])
            body.set_alpha(0.55)
        ax.set_xticks(range(1, len(labels) + 1))
        ax.set_xticklabels(labels, rotation=30, ha="right", fontsize=theme.PlotType.small)
        own_xtick_angle(ax, 30, "right")
        mark_position_axes(ax, y=False)                  # violin positions 1…n, one per group: no X log
        ax.set_ylabel("Value")
    elif mode == "CDF":
        for i, (name, color, vals) in enumerate(groups):
            arr = np.asarray(vals, dtype=float)
            arr = arr[np.isfinite(arr)]
            n = arr.size
            if n == 0:
                continue
            xs = np.sort(arr)
            ys = np.arange(1, n + 1, dtype=float) / float(n)
            ax.step(
                xs, ys, where="post", color=color, lw=1.6,
                label=f"{name} (n={_n_of(exact, i, arr):,})",
            )
        if log_x:
            try:
                ax.set_xscale("log")
            except Exception:
                swallowed()  # was: pass (silent except)
        ax.set_xlabel(_xlabel_for(ctx))
        ax.set_ylabel("Cumulative fraction")
        if log_y:
            # A log y-axis can't include the 0/negative padding the linear CDF
            # uses; let matplotlib autoscale the positive cumulative fractions.
            try:
                ax.set_yscale("log")
            except Exception:
                swallowed()
        else:
            ax.set_ylim(-0.02, 1.05)
        if any(name for name, _, _ in groups):
            try:
                style_legend(ax.legend(fontsize=theme.PlotType.caption, loc="best", framealpha=0.0, facecolor="none"), ax)
            except Exception:
                swallowed()  # was: pass (silent except)
    else:
        # Histogram / Histogram + KDE / KDE only — shared bin edges so
        # every group's bars line up on the same x-grid.
        edges = _shared_bin_edges((vs for _, _, vs in groups), bins, log_x, value_range=rng)
        grid = _grid_for((vs for _, _, vs in groups), log_x=log_x, value_range=rng)
        for i, (name, color, vals) in enumerate(groups):
            if mode in ("Histogram", "Histogram + KDE"):
                # Pass ``log=log_y`` into hist so matplotlib computes proper
                # log-scaled bars/limits. Calling ``set_yscale("log")`` after
                # drawing density bars from a 0 baseline (log(0) undefined) made
                # the bar heights render wrong — this is the correct entry point.
                _hist(ax, exact, i, vals, edges, name=name, density=True, alpha=0.45, log=log_y,
                      color=color, label=f"{name} (n={_n_of(exact, i, vals)})")
            if mode in ("KDE only", "Histogram + KDE"):
                kde = _gaussian_kde(vals, grid)
                if np.any(kde > 0):
                    ax.plot(grid, kde, color=color, lw=1.6,
                            label=None if mode == "Histogram + KDE" else f"{name} (n={_n_of(exact, i, vals)})")
        if log_x:
            try:
                ax.set_xscale("log")
            except Exception:
                swallowed()  # was: pass (silent except)
        if log_y:
            # Redundant for the histogram modes (``hist(log=True)`` already set
            # it) but needed for KDE-only, and idempotent otherwise.
            try:
                ax.set_yscale("log")
            except Exception:
                swallowed()
        ax.set_xlabel(_xlabel_for(ctx))
        ax.set_ylabel("Density")
        if any(name for name, _, _ in groups):
            try:
                style_legend(ax.legend(fontsize=theme.PlotType.caption, loc="best", framealpha=0.0, facecolor="none"), ax)
            except Exception:
                swallowed()  # was: pass (silent except)
            if not log_y:
                # Bars to the top of the axis leave "best" no clear place: the axis is raised for the key instead.
                keep_room_for_key(ax)

    # Threshold marker for non-violin modes. Drawn for whichever cutoff the
    # metric is measured against; shape/morphology has none, and its resolved
    # -1.0 would otherwise draw a line off the left edge of every histogram.
    _show_thr = bool(getattr(getattr(ctx.state, "plot", None),
                             "show_threshold_line", False))
    if (mode not in PER_GROUP_MODES and _show_thr
            and _has_on_cutoff(ctx)):
        try:
            threshold = on_cutoff_for_column(
                ctx, ctx.state.channel.active_val_col,
                channel=ctx.state.channel.active_channel)
            if math.isfinite(threshold):
                ax.axvline(threshold, color="orange", linestyle="--", linewidth=1.0, alpha=0.8)
        except Exception:
            swallowed()  # was: pass (silent except)

    title = _title_for(ctx, tp_h, sum(_n_of(exact, i, vs) for i, (_, _, vs) in enumerate(groups)), len(groups))
    ax.set_title(title, fontsize=theme.PlotType.body)


def _render_faceted_histograms(ctx, groups, mode, bins, log_x, tp_h, *, log_y=False, exact=None) -> None:
    """One axis per group, stacked vertically with minimal padding.

    Shared x-axis (``sharex=True`` via ``_setup_axes``) + shared bin
    edges means every panel reads on the same grid; the user can scan
    vertically to compare distributions without per-axis re-binning
    differences swamping the comparison.
    """
    axes = _setup_axes(ctx, len(groups))
    rng = exact_range(exact)
    edges = _shared_bin_edges((vs for _, _, vs in groups), bins, log_x, value_range=rng)
    grid = _grid_for((vs for _, _, vs in groups), log_x=log_x, value_range=rng)

    # Metrics with no ON cutoff draw no line — see ``_has_on_cutoff``.
    if not _has_on_cutoff(ctx):
        threshold = float("nan")
    else:
        try:
            threshold = on_cutoff_for_column(
                ctx, ctx.state.channel.active_val_col,
                channel=ctx.state.channel.active_channel)
        except Exception:
            threshold = float("nan")
    show_threshold = math.isfinite(threshold) and bool(getattr(
        getattr(ctx.state, "plot", None), "show_threshold_line", False))

    last_idx = len(groups) - 1
    for i, ((name, color, vals), ax) in enumerate(zip(groups, axes)):
        ax.set_axis_on()
        if mode in ("Histogram", "Histogram + KDE"):
            # ``log=log_y`` — see the overlay renderer note: drawing density bars
            # from a 0 baseline then setting log-Y afterward renders wrong heights.
            _hist(ax, exact, i, vals, edges, name=name, density=True, alpha=0.55, log=log_y, color=color)
        if mode == "Histogram + KDE":
            kde = _gaussian_kde(vals, grid)
            if np.any(kde > 0):
                ax.plot(grid, kde, color=color, lw=1.4)
        if show_threshold:
            ax.axvline(threshold, color="orange", linestyle="--", linewidth=1.0, alpha=0.8)
        if log_x:
            try:
                ax.set_xscale("log")
            except Exception:
                swallowed()  # was: pass (silent except)
        if log_y:
            try:
                ax.set_yscale("log")
            except Exception:
                swallowed()
        # Annotate group name on the right edge of each panel so the
        # vertical stack reads top-to-bottom without consuming a slot
        # in a legend or stretching the layout horizontally.
        ax.text(
            0.99, 0.92, f"{name} (n={_n_of(exact, i, vals):,})",
            transform=ax.transAxes,
            ha="right", va="top", fontsize=theme.PlotType.small, color=color,
            fontweight="bold",
        )
        # Trim per-axis chrome — hspace=0.02 means consecutive axes touch,
        # so the top axes shouldn't show x-tick labels (handled by
        # ``sharex=True``) and intermediate y-tick labels can stay since
        # density values differ per group.
        if i != last_idx:
            ax.tick_params(axis="x", labelbottom=False)
    # Shared x-label on the bottom axis only.
    axes[last_idx].set_xlabel(_xlabel_for(ctx))
    # Single shared y-label across the middle axis; "Density" is the
    # same unit for every panel because each hist uses density=True.
    axes[len(axes) // 2].set_ylabel("Density")
    # Use a figure-level suptitle so the title isn't duplicated per axis.
    fig = ctx.widgets.get("_distribution_fig")
    title = _title_for(
        ctx, tp_h, sum(_n_of(exact, i, vs) for i, (_, _, vs) in enumerate(groups)), len(groups),
    )
    fig.suptitle(title, fontsize=theme.PlotType.body)


#: The figure's left margin, as a fraction of its width: room for the density tick labels and the "Density" label
#: beside them. At 0.10 the label ran 21 px off the figure's left edge on a desk window, which the every-page render
#: test's figure check reported. The tab's first axis is laid out with it too (``tab_view``), since a redraw keeps
#: an axis it already has.
LEFT_MARGIN = 0.13


#: Tag on the sampled-figure note, so a test (and a redraw) can find it.
SAMPLED_NOTE_TAG = "_aw_distribution_sampled_note"


def _note_sampled(ctx, groups, exact) -> None:
    """Say on the figure that its curves are drawn from a sample, when they are."""
    text = sampled_note(groups, exact)
    fig = ctx.widgets.get_or_none("_distribution_fig")
    if not text or fig is None or not fig.axes:
        return
    from review.core.plot_style import follows_theme, tokens_for
    ax = fig.axes[-1]
    note = follows_theme(ax.text(0.01, 0.01, text, transform=ax.transAxes, ha="left", va="bottom",
                                 fontsize=theme.PlotType.caption, color=tokens_for(ax)[2], zorder=6, clip_on=False,
                                 wrap=True), muted=True)
    # Out of layout, like the bar Split-by notice: under phone layout's
    # constrained layout an in-layout note shrinks the axes to fit it.
    note.set_in_layout(False)
    setattr(note, SAMPLED_NOTE_TAG, True)


def _note_non_positive(ctx, groups, exact, log_x: bool) -> None:
    """Say on the figure how many values a logarithmic x axis leaves off, when it leaves any."""
    text = non_positive_note(groups, exact, log_x)
    fig = ctx.widgets.get_or_none("_distribution_fig")
    if not text or fig is None or not fig.axes:
        return
    from review.core.plot_style import follows_theme, tokens_for
    ax = fig.axes[-1]
    # Above the sampled-figure note when the figure carries both.
    y = 0.06 if sampled_note(groups, exact) else 0.01
    note = follows_theme(ax.text(0.01, y, text, transform=ax.transAxes, ha="left", va="bottom",
                                 fontsize=theme.PlotType.caption, color=tokens_for(ax)[2], zorder=6, clip_on=False,
                                 wrap=True), muted=True)
    note.set_in_layout(False)
    setattr(note, NON_POSITIVE_NOTE_TAG, True)


def _xlabel_for(ctx) -> str:
    label = active_channel_label(ctx)
    metric = ctx.state.channel.active_metric
    if metric and not str(ctx.state.channel.active_val_col).startswith("ratio:"):
        return f"{label} {metric.replace('_', ' ')}"
    return label


def _title_for(ctx, tp_h: float, n_cells: int, n_groups: int) -> str:
    """The figure title, naming the timepoint the rest of the app names.

    The hour goes through the app-wide time correction (Properties → Time) via
    ``figure_timepoint_label`` — the helper for a figure with no time axis to
    hang the marker on, so the correction is stated in the title or nowhere.
    Drawing the raw filename hour left this tab naming a different hour from
    the Bar, Line, Spatial and batch-export figures of the same plate, with
    nothing on either figure to say which. The marker rides along, so a
    corrected title cannot be read as hours the run recorded.
    """
    from review.domain.time_rescale import (
        figure_timepoint_label as _tp_label,
        rescale_for as _rescale_for,
    )

    label = active_channel_label(ctx)
    if math.isfinite(tp_h):
        tp_str = _tp_label(tp_h, _rescale_for(ctx.state.plot))
    else:
        tp_str = "all timepoints"
    return f"{label} distribution — {tp_str} ({n_cells} cells, {n_groups} groups)"
