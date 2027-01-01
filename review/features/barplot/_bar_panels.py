"""The bar figure's three panels for a list of ``BarItem``: what the page's and Batch Export's settings say, handed to
``renderer``.

:func:`render_bar_items` is what Batch Export draws each group's figure with, with ``ctx=None``.
"""

from __future__ import annotations

from review.core.plot_annotations import value_label_settings
from review.core.weak_baseline_mark import marked_bar_names
from review.data.metric_labels import threshold_qualifier
from review.domain.fold_change_pairing import tick_labels as _tick_labels
from review.features.barplot import renderer as _draw
from review.features.barplot._annotations import (
    annotate_bar_values,
    annotate_decorations,
    say_which_panels_are_empty,
)
from review.features.barplot._axis_fit import fit_bar_panels
from review.features.barplot.collect import (
    BarItem,
    _bar_debug,
    bar_err_settings, bar_geometry_settings, bar_layout,
    drop_redundant_cluster_keys,
)


def threshold_words(ctx) -> str:
    """The mean panel's " (above threshold)", only while a cutoff applies to the active column."""
    from review.core.threshold_note import cut_applies

    return threshold_qualifier(cut_applies(ctx, ctx.state.channel.active_val_col, channel=ctx.state.channel.active_channel))


def _draws_headers(ctx, items, xs) -> bool:
    """Whether the band headers go on: the layout clustered the bars, or
    *Split by* banded them — a band of one bar has no gap to detect."""
    if not xs:
        return False
    if any(x != i for i, x in enumerate(xs)) or any(it.subgroup_key for it in items):
        return True
    plot = getattr(getattr(ctx, "state", None), "plot", None)
    return bool(getattr(plot, "split_by_variable", "") or "")


def render_bar_items(
    *,
    ax_mean,
    ax_frac,
    use_groups: bool,
    items: list[BarItem],
    threshold: float,
    warn_color: str,
    border_color: str,
    placeholder_color: str,
    disabled_well_color: str,
    err_bar_color: str,
    ax_n=None,
    fc_active: bool = False,
    n_axis_integer: bool | None = None,
    bar_color: str | None = None,
    value_labels: tuple[bool, str] | None = None,
    bar_geometry=None,
    fc_op: str | None = None,
    ctx=None,
) -> None:
    """Draw mean / fraction / events-above-threshold bar panels.

    Consumes ``BarItem`` records emitted by :func:`collect_bar_items`. All
    per-bar state (display label, colour, value, spread, has-flags) lives on
    the item, so the renderer doesn't second-guess what to draw. ``use_groups``
    only picks the automatic width; *bar_geometry* (Properties → Bars) overrides
    it and spaces timepoint groups — read off *ctx* unless Batch Export passes it.

    *bar_color* is the Properties → Colours mode resolved by the caller
    (``domain.bar_colors.mono_bar_color``): a colour string paints every bar
    that one ink, ``None`` keeps each item's own plate-rank colour. Passed in
    rather than read off ``ctx`` here because the Batch Export panel renders
    these panels with ``ctx=None`` on purpose — it does not want this
    function's other ctx-derived behaviour — and a mode the tab honours and
    the batch figures silently dropped is exactly the kind of divergence the
    two surfaces exist to avoid.

    *value_labels* is the ``(enabled, fmt)`` value-label state, resolved by the
    caller for the same reason and defaulting to whatever *ctx* says (nothing,
    when there is no ctx). It reaches both the annotation pass and the y-fit,
    which has to reserve the room the text needs.
    """
    n = len(items)
    # Drop cluster headers that would only duplicate a single bar's own tick
    # label (e.g. one pooled group per a single timepoint) before laying out —
    # otherwise a redundant bold label renders atop the Mean panel, overlapping
    # the figure title.
    drop_redundant_cluster_keys(items)
    # The denominators' sign (``÷`` / ``−``): the fold change's own operator, read off
    # *ctx* unless the caller (Batch Export passes ``ctx=None``) hands it over.
    if fc_op is None:
        from review.domain.fold_change import parse_fc_op_ctrl
        fc_op = parse_fc_op_ctrl(ctx) if ctx is not None else "ratio"
    xlabels = _tick_labels(items, op=fc_op)
    keys = [item.key for item in items]
    _bar_debug(
        f"render_bar_items use_groups={use_groups} n={n} keys={keys!r} xlabels={xlabels!r}"
    )

    bar_w, xs = bar_layout(items, use_groups, bar_geometry or bar_geometry_settings(ctx))
    # Stash the real positions (aligned to the key order) so the drag-reorder
    # hit-test maps clicks to the right column when clusters insert gaps.
    if ctx is not None:
        ctx.runtime.barplot.xs = list(xs)
        ctx.runtime.barplot.xs_keys = list(keys)
    # Error-bar appearance from the Properties → Statistics controls.
    err_kind, ci_scale, draw_err = bar_err_settings(ctx)
    # Opt-in diagnostic: with review_bar_debug on, dump per-item spreads so a
    # single desktop retest tells us whether the Fraction/Events panels are
    # blank because their spreads arrive zero (legitimate / data) vs a draw-gate
    # bug. ``draw_err`` is shared across all three panels — if Mean draws error
    # bars but the lower two don't, the lower spreads are zero here.
    _bar_debug(
        f"render_bar_items draw_err={draw_err} err_kind={err_kind} "
        f"ci_scale={ci_scale} spreads="
        + repr([(it.key, round(it.spread, 4), round(it.frac_spread, 4),
                 round(it.n_above_spread, 4)) for it in items])
    )
    # Headers when the layout clustered the bars — or when *Split by* banded
    # them, gaps or not: one band holding one bar (what *Then relative to*
    # leaves on a 2×2) has no gap to detect, and its headers are the only thing
    # on the figure saying which condition the bar is.
    has_clusters = _draws_headers(ctx, items, xs)
    _draw.draw_bar_columns(ax_mean, ax_frac, ax_n, items, xs, bar_w=bar_w, bar_color=bar_color,
                           placeholder_color=placeholder_color, disabled_well_color=disabled_well_color,
                           err_bar_color=err_bar_color, ci_scale=ci_scale, draw_err=draw_err)

    if ctx is not None and getattr(ctx.state.plot, "show_threshold_line", False):
        _draw.draw_half_line(ax_frac, border_color)
        # Add threshold context label to fraction axis
        _draw.draw_threshold_label(ax_frac, threshold, warn_color)

    axes_to_label = [ax_mean, ax_frac]
    if ax_n is not None:
        axes_to_label.append(ax_n)
    xlim_lo, xlim_hi = _draw.column_limits(xs)
    for panel, ax in enumerate(axes_to_label):
        _draw.set_column_ticks(ax, xs, marked_bar_names(ax, xlabels, items, panel), n)
        ax.set_xlim(xlim_lo, xlim_hi)
        # Mark categorical x-axis so downstream styling does not reset tick formatters.
        setattr(ax, "_categorical_xaxis", True)
    annotate_decorations(ctx, items, xs, ax_mean, headers=has_clusters,
                         header_axes=(ax_frac, ax_n))
    # Value labels (Properties → Overlays). Drawn before the y-fit below so the
    # fit can widen the headroom that keeps them inside the panel.
    _labels = value_labels if value_labels is not None else value_label_settings(ctx)
    annotate_bar_values(_labels, items, xs, ax_mean=ax_mean, ax_frac=ax_frac,
                        ax_n=ax_n, ci_scale=ci_scale, draw_err=draw_err, ctx=ctx)

    # ── Auto-fit y-limits ────────────────────────────────────────────────────
    # Honest 0 baseline; trim top to tallest bar + error + ~8% headroom so the
    # error caps aren't clipped. User-entered y-limits (Properties sidebar) are
    # applied last, per-panel, by ``apply_export_style_to_current`` at the end
    # of ``redraw_bars``. The arithmetic and the events-axis tick rule live in
    # ``_axis_fit``; both are decisions this codebase has got wrong by copying a
    # sibling's rule without checking it applied, and the reasoning is written
    # out there.
    fit_bar_panels(ax_mean, ax_frac, ax_n, items,
        fc_active=fc_active,
        n_axis_integer=n_axis_integer,
        value_labels=_labels[0],
        draw_err=draw_err,
        per_fov=bool(
            getattr(getattr(ctx, "state", None), "plot", None)
            and ctx.state.plot.use_fov_replicates
        ),
    )
    say_which_panels_are_empty(items, threshold, ax_mean, ax_frac, ax_n)
