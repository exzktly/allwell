"""The grouped-bar (or per-well) view of the Bar Plots figure, and the style pass every redraw ends with."""

from __future__ import annotations

from review.core.plot_style import apply_export_style_to_current
from review.data.metric_labels import (
    METRIC_KEY_TO_LABEL as _MLB,
    events_per_fov_title, events_total_title,
    fraction_title, timepoint_title,
)
from review.domain import fold_change_pairing as _pairing_mod
from review.domain.bar_colors import mono_bar_color
from review.features.barplot import _annotations as _rel_annotations
from review.features.barplot import renderer as _draw
from review.features.barplot._annotations import cluster_header_pad
from review.features.barplot._bar_panels import render_bar_items as _render_bar_items, threshold_words
from review.features.barplot._baseline_ratio import relative_suffix as _rel_suffix
from review.features.barplot._significance import draw_significance_brackets
from review.features.barplot.collect import collect_bar_items_for_app
from ui import theme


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
    if (str(ctx.state.plot.bar_group_mode or "well") == "well"
            and len(target_ts) > 1
            and not str(getattr(_slice, "split_notice", "") or "")):
        # Sized per panel by the style pass that ends every redraw (and runs on
        # every Properties edit), from that panel's "Group label size".
        _xtick_axes = [ax_mean, ax_frac] + ([ax_n] if ax_n is not None else [])
        _draw.annotate_cluster_footers(items, _xtick_axes,
                                  xs=list(ctx.runtime.barplot.xs or []))
    _draw.set_panel_ylabel(ax_frac, "Fraction")
    _ch = ctx.state.channel.active_channel.upper()
    from review.domain import fold_change as _fc
    _metric_label = _MLB.get(ctx.state.channel.active_metric, "Mean Intensity")
    _metric_key = ctx.state.channel.active_metric
    _thr_q = threshold_words(ctx)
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
    _draw.set_panel_title(
        ax_mean, f"{_ch} {_metric_label}{_thr_q} ± {band_lbl}{_fc_suffix}  —  {_tp_suffix}", cluster_header_pad(items))
    _draw.set_panel_ylabel(ax_mean, f"{_ch} {_metric_label}{_fc_label}")
    _draw.set_panel_title(
        ax_frac, f"{fraction_title(_metric_key)}{_fc_suffix_frac}  —  {_tp_suffix}", cluster_header_pad(items))
    if ax_n is not None:
        fov_active = ctx.state.plot.use_fov_replicates
        if fov_active:
            n_title = f"{events_per_fov_title(_metric_key, band_lbl)}{_fc_suffix_n}  —  {_tp_suffix}"
            n_ylabel = "N(above)/FOV"
        else:
            n_title = f"{events_total_title(_metric_key)}{_fc_suffix_n}  —  {_tp_suffix}"
            n_ylabel = "N(above)"
        _draw.set_panel_title(ax_n, n_title, cluster_header_pad(items))
        _draw.set_panel_ylabel(ax_n, n_ylabel)
    # Significance brackets (N7) — the helper extends the Mean panel's top to fit
    # the brackets. User y-limits (if any) are applied last by
    # ``apply_export_style_to_current`` at the end of ``redraw_bars``.
    _rel_slice = ctx.state.feature_slice("bar")
    if getattr(_rel_slice, "rel_applied", False):
        # The Statistics tab's stored comparisons test raw values; bracketing
        # ratios of ratios with them would attach a p to a number it is not
        # about. The interaction p above each bar is this figure's test.
        if ctx.state.plot.show_significance:
            _draw.say_no_significance(
                ax_mean,
                "brackets withheld — the bars are relative to a baseline, and "
                "the stored comparisons test raw values. The p above each bar "
                "is the interaction test.")
    else:
        draw_significance_brackets(ctx, items, ax_mean=ax_mean, ax_frac=ax_frac,
                                   target_ts=target_ts)
    _rel_annotations.annotate_relative_to(
        ctx, items, list(ctx.runtime.barplot.xs or []),
        ax_mean, ax_frac, ax_n)
    # Derived from the items' own outcomes rather than from the timepoint set
    # alone: with a control per member, "control missing at t=24" does not say
    # which control or how many bars it cost, and it cannot say anything at all
    # about a bar whose control was never assigned.
    _shortfall = _pairing_mod.shortfall_from_items(items, timepoints=fc_misses)
    if _shortfall:
        ctx.notify.set_status(_shortfall)
    ctx.runtime.barplot.canvas.draw_idle()


def style_bar_figure(ctx) -> None:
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
    panel's title (``renderer.ticks_reach_the_next_panel``).
    """
    fig = ctx.runtime.barplot.fig
    canvas = ctx.runtime.barplot.canvas
    if fig is not None:
        tight = _draw.multiline_ticks(fig)
        if getattr(fig, "_aw_tight_layout", False) and not tight:
            fig.set_layout_engine(None)
            fig.subplots_adjust(**_draw.BAR_FIGURE_MARGINS)
        fig._aw_tight_layout = tight
    apply_export_style_to_current(ctx, fig, canvas)
    if fig is not None and not fig._aw_tight_layout and _draw.ticks_reach_the_next_panel(fig):
        fig._aw_tight_layout = True
        apply_export_style_to_current(ctx, fig, canvas)
