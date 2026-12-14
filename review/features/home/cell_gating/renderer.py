"""Cell Gating figures: the per-channel cumulative-distribution panel.

Pure matplotlib. Draws into the figure held on ``ctx.runtime.cell_gating`` and
touches no widget beyond the canvas it repaints, so a CDF can be rendered and
snapshot-tested without building the tab. The optimizer's own diff curve is a
separate window and lives in :mod:`opt_curve_view`.
"""

from __future__ import annotations

import numpy as np
from review.domain.qc_params import dataset_size_unit

from ui import theme
from core.safe import swallowed


#: The most vertices a CDF is drawn through. Above it the curve is drawn through
#: evenly spaced points of the exact empirical CDF, always including the first
#: and the last, so every vertex drawn lies on the full curve and the x range is
#: every cell's. In nanowell mode a well's first frame is the whole mosaic, and a
#: million-vertex line with a fill under it is seconds of drawing per redraw.
CDF_MAX_POINTS = 2_000

#: Tag on the thinned-curve note, so a test (and a redraw) can find it.
THINNED_NOTE_TAG = "_aw_cell_gating_thinned_note"


def cdf_points(values, max_points: int | None = None) -> tuple[np.ndarray, np.ndarray, int]:
    """``(xs, ys, n)``: the empirical CDF of *values*, through at most *max_points* of its vertices."""
    limit = CDF_MAX_POINTS if max_points is None else max_points
    xs = np.sort(np.asarray(values, dtype=float))
    n = int(xs.size)
    ys = np.arange(1, n + 1) / n if n else np.empty(0)
    if n > limit:
        keep = np.unique(np.linspace(0, n - 1, limit).round().astype(np.intp))
        xs, ys = xs[keep], ys[keep]
    return xs, ys, n


def _note_thinned(fig, counts: list[int]) -> None:
    """Say on the figure that its curves are drawn through some of their points, when they are."""
    thinned = [n for n in counts if n > CDF_MAX_POINTS]
    if fig is None or not thinned:
        return
    note = fig.text(0.01, 0.005, f"CDFs over {CDF_MAX_POINTS:,} cells are drawn through {CDF_MAX_POINTS:,} "
                    f"of their points (largest: {max(thinned):,}); every point drawn is on the full curve",
                    ha="left", va="bottom", fontsize=theme.PlotType.caption, color=theme.Colors.text_secondary)
    setattr(note, THINNED_NOTE_TAG, True)


def _focus_cdf_xaxis(ax, vals) -> None:
    """Clamp the x-axis to the data range (+ small pad) so a gate line at 0 —
    or far outside the data — doesn't stretch the axis and cram the CDF against
    one edge. Called after the gate axvline so it has the final say."""
    if len(vals) == 0:
        return
    lo = float(np.min(vals))
    hi = float(np.max(vals))
    pad = (hi - lo) * 0.04 if hi > lo else (abs(hi) * 0.05 or 1.0)
    ax.set_xlim(lo - pad, hi + pad)


def _effective_thresh_frac_on(ctx, channel: str) -> float | None:
    """The ON cutoff in force for *channel*, or ``None`` when there is none.

    Goes through ``on_cutoff_for_column``, the **one resolver**, and hands it
    the column this panel actually draws — the channel's mean-intensity column.
    Two earlier attempts reached past it: first by reading
    ``thresh_frac_on.get(channel.lower())`` here, then by delegating to the raw
    ``get_thresh_frac_on`` accessor. ``tests/test_on_cutoff_sweep.py`` refuses
    both, and it is right to: there are three ON cutoffs because there are
    three scales, and a path that picks for itself is how a spot tally came to
    be measured against a fluorescence threshold that sits above its entire
    range. The panel drawing intensities does want ThreshFracOn — but that is
    the resolver's answer to give, not this function's to assume.

    ``None`` only for a cutoff of zero, which is "no cut" — the nuclear
    channel's default, among others — and a line on the axis edge claiming to
    be a threshold is worse than no line.
    """
    from review.core.channel_state_controller import on_cutoff_for_column

    token = str(channel or "").strip().lower()
    try:
        value = float(on_cutoff_for_column(
            ctx, f"{token}_mean_intensity", channel=token))
    except (TypeError, ValueError):
        return None
    return value if value else None


def _cell_gating_plot_cdf(ctx) -> None:
    ratio_data = ctx.runtime.cell_gating.ratio_data or {}
    if (not ctx.runtime.cell_gating.cell_areas
            and not ctx.runtime.cell_gating.fluor_data
            and not ratio_data):
        # No data — paint a themed empty state instead of leaving the default
        # white matplotlib canvas (a giant white block against the dark app).
        fig = ctx.runtime.cell_gating.figure
        if fig is not None:
            fig.clf()
            fig.set_facecolor(theme.Colors.canvas)
            ax = fig.add_subplot(111, facecolor=theme.Colors.card)
            ax.set_axis_off()
            ax.text(
                0.5, 0.5,
                "No dataset loaded.\nOpen a results folder to view cell-gating "
                "distributions.",
                transform=ax.transAxes, ha="center", va="center",
                color=theme.Colors.text_secondary, fontsize=theme.PlotType.title, wrap=True,
            )
            canvas = ctx.runtime.cell_gating.canvas
            if canvas is not None:
                canvas.draw_idle()
        return

    bg_app = theme.Colors.canvas
    bg_panel = theme.Colors.card
    txt_pri = theme.Colors.text_primary
    txt_mut = theme.Colors.text_secondary
    accent = theme.Colors.accent
    warn = theme.Colors.warn

    fig = ctx.runtime.cell_gating.figure
    fig.clf()
    fig.set_facecolor(bg_app)

    n_plots = 1 + len(ctx.runtime.cell_gating.fluor_data) + len(ratio_data)
    n_cols = 1 if n_plots == 1 else 2
    n_rows = (n_plots + n_cols - 1) // n_cols
    plot_height_per_row = 3.8
    fig_height = max(5.0, n_rows * plot_height_per_row)

    axes = []
    for i in range(n_plots):
        ax = fig.add_subplot(n_rows, n_cols, i + 1, facecolor=bg_panel)
        axes.append(ax)

    drawn_counts: list[int] = []
    if ctx.runtime.cell_gating.cell_areas:
        areas, cdf, n_areas = cdf_points(ctx.runtime.cell_gating.cell_areas)
        drawn_counts.append(n_areas)
        axes[0].plot(areas, cdf, linewidth=2, color=accent, alpha=0.8)
        axes[0].fill_between(areas, cdf, alpha=0.2, color=accent)
        axes[0].set_xlabel("Cell area (pixels)", color=txt_pri, fontsize=theme.PlotType.body)
        axes[0].set_ylabel("Cumulative probability", color=txt_pri, fontsize=theme.PlotType.body)
        axes[0].set_title("Cell area distribution", color=txt_pri,
                          fontsize=theme.PlotType.emph, fontweight="bold")
        axes[0].grid(True, alpha=0.2, color=txt_mut)
        axes[0].tick_params(colors=txt_mut, labelsize=theme.PlotType.small)

        # Mark the QC layer's min-area gate (cell-area gating is QC-owned now).
        try:
            from review.features.qc.controller import get_qc_params
            _qc_min = get_qc_params(ctx).min_area
            # The curve is of footprint pixels: a bound in volume units (or one set for another unit) is not on its axis.
            if _qc_min is not None and dataset_size_unit(ctx) == "px" and get_qc_params(ctx).size_bounds_apply_in("px"):
                axes[0].axvline(x=float(_qc_min), color=warn,
                                linestyle="--", linewidth=2, alpha=0.7)
        except Exception:
            swallowed()  # was: pass (silent except)
        _focus_cdf_xaxis(axes[0], areas)
        _draw_size_classes(ctx, axes[0])                 # after the axis is focused: an open class runs to its edge

    colors = theme.WELL_COLORS_TUPLE
    next_idx = 1
    for channel, values in sorted(ctx.runtime.cell_gating.fluor_data.items()):
        if next_idx >= len(axes):
            break
        ax = axes[next_idx]
        color = colors[next_idx % len(colors)]
        next_idx += 1
        vals, cdf, n_vals = cdf_points(values)
        drawn_counts.append(n_vals)
        if vals.size == 0:
            continue  # empty channel → no CDF, but the axes slot stays reserved
                       # (audit S8; avoids 0/0) so later channels don't inherit it
        ax.plot(vals, cdf, linewidth=2, color=color, alpha=0.8)
        ax.fill_between(vals, cdf, alpha=0.2, color=color)
        ax.set_xlabel(f"{channel.upper()} Intensity", color=txt_pri, fontsize=theme.PlotType.body)
        ax.set_ylabel("Cumulative probability", color=txt_pri, fontsize=theme.PlotType.body)
        ax.set_title(f"{channel.upper()} Distribution", color=txt_pri,
                     fontsize=theme.PlotType.emph, fontweight="bold")
        ax.grid(True, alpha=0.2, color=txt_mut)
        ax.tick_params(colors=txt_mut, labelsize=theme.PlotType.small)

        # No gate for this channel means no line to draw — an ordinary branch,
        # not a suppressed failure. ``swallowed()`` here logged one anyway, with
        # ``exc_info`` and no exception in flight, so the record read as
        # something having gone wrong on a channel that is simply ungated.
        fluor_gate = ctx.state.cell_gating.fluor_gates.get(channel)
        if fluor_gate is not None:
            ax.axvline(x=float(fluor_gate), color=warn,
                       linestyle="--", linewidth=2, alpha=0.7)
        # The ON cutoff, beside the gate it is constantly confused with. These
        # CDFs are the surface for choosing it — the whole optimiser above them
        # searches for it — and it was the one line not on them: only
        # FluorGating was drawn, so a user setting ThreshFracOn had no way to
        # see where it fell on the distribution. Drawn as the *effective*
        # value, defaults included, because that is the number the fraction
        # panel everywhere else divides by.
        on_cutoff = _effective_thresh_frac_on(ctx, channel)
        if on_cutoff is not None:
            ax.axvline(x=float(on_cutoff), color=theme.Colors.accent,
                       linestyle=":", linewidth=2, alpha=0.9)
        _focus_cdf_xaxis(ax, vals)

    for ratio_label, values in sorted(ratio_data.items()):
        if next_idx >= len(axes):
            break
        ax = axes[next_idx]
        color = colors[next_idx % len(colors)]
        next_idx += 1
        vals, cdf, n_vals = cdf_points(values)
        drawn_counts.append(n_vals)
        if vals.size == 0:
            continue  # empty ratio → no CDF, but the axes slot stays reserved
                      # (audit S8; avoids 0/0) so later ratios don't inherit it
        ax.plot(vals, cdf, linewidth=2, color=color, alpha=0.8)
        ax.fill_between(vals, cdf, alpha=0.2, color=color)
        ax.set_xlabel(f"{ratio_label} ratio", color=txt_pri, fontsize=theme.PlotType.body)
        ax.set_ylabel("Cumulative probability", color=txt_pri, fontsize=theme.PlotType.body)
        ax.set_title(f"{ratio_label} Distribution", color=txt_pri,
                     fontsize=theme.PlotType.emph, fontweight="bold")
        ax.grid(True, alpha=0.2, color=txt_mut)
        ax.tick_params(colors=txt_mut, labelsize=theme.PlotType.small)
        _focus_cdf_xaxis(ax, vals)

    ctx.runtime.cell_gating.ax = axes[0]

    if not ctx.runtime.cell_gating.axes_stack:
        limits = [(ax.get_xlim(), ax.get_ylim()) for ax in axes]
        ctx.runtime.cell_gating.axes_stack.append(limits)

    fig.tight_layout(pad=1.3)
    # The page is not taken through the style pass, so its titles are fitted here: on a phone each panel is
    # narrower than its title. Laid out again for the fitted titles.
    from review.core.plot_style import fit_titles_to_axes
    fit_titles_to_axes(fig)
    # Tight layout as the figure's engine, not once: it runs again on every
    # draw, so a canvas that changes width after this — the page narrowed by
    # phone layout's Controls docking beside it on an unfolded iPhone Duo — is
    # laid out at the width it is drawn at. Laid out once at the page's full
    # width, each left-hand "Cumulative probability" hung 12 px off the figure
    # once the column took 450 px of it.
    fig.set_layout_engine("tight", pad=1.3)
    _note_thinned(fig, drawn_counts)
    ctx.runtime.cell_gating.canvas.draw_idle()

    # Constrain height only; width is driven by the scroll area's
    # setWidgetResizable(True) so the canvas fills the viewport.
    dpi = fig.get_dpi()
    fig_h_px = max(1, int(fig_height * dpi))
    ctx.runtime.cell_gating.canvas.setMinimumHeight(fig_h_px)


def _draw_size_classes(ctx, ax) -> None:
    """Shade each size class's area range on the cell-area curve, labelled with the user's name for it
    (``QCParams.size_classes``): the curve is where a bimodal size distribution shows as a knee, so it is where a
    range is checked against the cells. Nothing is drawn until the rule is complete. A class open at one end is
    shaded to the edge of the axis."""
    # The parameters in force, read from state: an unseeded state has no rule to draw.
    params = getattr(getattr(ctx.state, "qc", None), "params", None)
    rule = getattr(params, "size_classes", None)
    if rule is None or not rule.active() or rule.unit_text != "px":
        return          # the curve's axis is footprint pixels; a rule in volume units has no place on it
    inks = (theme.Colors.gate_curve_a, theme.Colors.gate_curve_b)
    for k, c in enumerate(rule.classes):
        ink = inks[k % len(inks)]
        low = c.min_area if c.min_area is not None else 0.0
        x_lo, x_hi = ax.get_xlim()
        high = c.max_area if c.max_area is not None else x_hi
        ax.axvspan(low, high, color=ink, alpha=0.15, zorder=0, gid=f"cg-size-class-{k}")
        ax.set_xlim(x_lo, x_hi)                          # a range past the cells never widens the focused axis
        # Placed inside what is shown, so a range reaching past the axis still names itself.
        seen_lo, seen_hi = max(low, x_lo), min(high, x_hi)
        if seen_lo >= seen_hi:
            continue
        ax.text((seen_lo + seen_hi) / 2, 0.98, c.label, color=ink, fontsize=theme.PlotType.small, ha="center", va="top",
                transform=ax.get_xaxis_transform(), gid=f"cg-size-class-label-{k}")
