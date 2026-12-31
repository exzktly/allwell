"""Bar/violin/histogram/beeswarm matplotlib drawing: data and axes in, artists out.

Nothing here reads the application: every function takes the axes it draws on and the values it draws. What to draw is
decided by ``controller.redraw_bars`` and the modules it dispatches to (``_bar_panels`` / ``_grouped_bars`` for the bar
figure, ``_per_cell_draw`` for the per-cell modes, ``_significance`` for the brackets), which Batch Export calls too.
"""

from __future__ import annotations

import math

import numpy as np

from core.safe import swallowed
from review.core.plot_style import (
    follows_theme,
    mark_group_header_rows,
    mark_group_label,
    own_xtick_angle,
    tokens_for,
)
from review.data.data_loading import _beeswarm_jitter
from review.domain.numeric import is_number
from review.domain.significance import significance_label
from review.features.barplot._annotations import _TITLE_PAD_PT, mark_undefined_spread as _mark_undefined_spread
from review.features.barplot.collect import (
    cluster_centers as _cluster_centers,
    clustered_x_positions as _clustered_x_positions,
)
from ui import theme

#: The bar figure's fixed margins: three stacked panels with room between them
#: for one line of tick labels and the next panel's title.
BAR_FIGURE_MARGINS = dict(hspace=0.65, top=0.96, bottom=0.10, left=0.15, right=0.97)

#: The gid of a Bar histogram's bars and of its width note, for a test (and a capture) to find them.
HISTOGRAM_GID = "bar-histogram"
HISTOGRAM_NOTE_GID = "bar-histogram-note"

#: Vertical room one value label occupies, in typographic points: the offset it
#: is drawn at plus its own cap height, rounded up. Used to lift the
#: significance brackets clear of the labels when both are on.
LABEL_CLEARANCE_PT = 18

#: Point size for the text over a bracket. The asterisk ladder is a couple of
#: glyphs and reads at the panel's own weight; a label carrying a p-value is a
#: whole expression, and on a plate of six groups there is one per bracket, so
#: it is set a step smaller to stay out of the bars' way. Both sizes are fixed
#: here for the same reason the value labels' is — the Properties sidebar's
#: font-size controls do not reach free text.
_BRACKET_STARS_PT = 8
_BRACKET_P_VALUE_PT = 7

#: Marks the "why there are no brackets" note, so a later pass — or a test —
#: can find it among the panel's other texts.
SIGNIFICANCE_NOTE_TAG = "_aw_significance_note"


# ── axes furniture shared by the modes ──────────────────────────────────────

def set_column_ticks(ax, xs, xlabels, n: int) -> None:
    """One tick per column, turned to 45° once the figure holds more than eight."""
    rot = 45 if n > 8 else 0
    ha = "right" if n > 8 else "center"
    ax.set_xticks(xs)
    ax.set_xticklabels(xlabels, rotation=rot, ha=ha, fontsize=theme.PlotType.caption)
    own_xtick_angle(ax, rot, ha)


def column_limits(xs) -> tuple[float, float]:
    """The x limits that give the outermost columns 0.6 of room."""
    xlim_lo = (min(xs) - 0.6) if xs else -0.6
    xlim_hi = (max(xs) + 0.6) if xs else 0.4
    return xlim_lo, xlim_hi


def set_panel_title(ax, title: str, pad) -> None:
    """A panel's bold title in the ink of the axes' theme."""
    ax.set_title(title, color=tokens_for(ax)[1], fontsize=theme.PlotType.body, fontweight="bold", pad=pad)


def set_panel_ylabel(ax, label: str) -> None:
    ax.set_ylabel(label, fontsize=theme.PlotType.small, labelpad=5)


def clamp_fraction_axis(ax_frac) -> None:
    """Hold a raw On-fraction panel to [0, 1].

    Raw fractions are bounded so the clamp is a sensible default — without
    it matplotlib's autoscaler wastes the panel on a tiny range. A panel
    holding a fold change is not clamped (its caller's decision): the ratio can
    exceed 1 and a subtraction can go negative, and the clamp would silently
    clip the bars and hide the effect. User-entered y-lim overrides apply in
    either case, through the export-style pass at the end of a redraw.
    """
    ax_frac.set_ylim(-0.05, 1.05)


def draw_half_line(ax_frac, color: str) -> None:
    """The dashed 0.5 reference on the On-fraction panel."""
    ax_frac.axhline(0.5, color=color, lw=0.8, ls="--", alpha=0.5, zorder=1)


def draw_threshold_label(ax_frac, threshold: float, color: str) -> None:
    """The threshold, written in the corner of the On-fraction panel."""
    ax_frac.text(0.02, 0.98, f"threshold={threshold:.2f}", transform=ax_frac.transAxes,
                 fontsize=theme.PlotType.small, va="top", ha="left", color=color, alpha=0.7)


def draw_centred_message(ax, text: str) -> None:
    """*text*, wrapped, in the middle of an axes that has nothing to plot."""
    follows_theme(ax.text(0.5, 0.5, text, transform=ax.transAxes,
                          ha="center", va="center", wrap=True, color=tokens_for(ax)[2], fontsize=theme.PlotType.body),
                  muted=True)


def draw_empty_state(ax_mean, ax_frac, message: str, *, ax_n=None,
                     message_on_first_only: bool = False) -> None:
    """Blank, axis-less panels in the figure's theme, holding *message*."""
    # Honour Screen vs Publication mode so the placeholder doesn't render
    # as a glaring white block when the rest of the window is dark.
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


# ── the bar figure ──────────────────────────────────────────────────────────

def draw_bar_columns(ax_mean, ax_frac, ax_n, items, xs, *, bar_w: float, bar_color: str | None,
                     placeholder_color: str, disabled_well_color: str, err_bar_color: str,
                     ci_scale: float, draw_err: bool) -> None:
    """Each item's bar, with its whisker, on the mean, fraction and (when given) events panels."""
    for i, item in enumerate(items):
        x = xs[i] if i < len(xs) else i
        # The placeholder / undefined-spread marks below deliberately keep
        # their own colours: the mode restyles the data ink, not the marks
        # that say a value is missing.
        color = bar_color if bar_color is not None else item.color
        # Mean panel.
        if item.has_mean and not math.isnan(item.mean):
            ax_mean.bar(x, item.mean, width=bar_w, color=color, alpha=0.85,
                        zorder=3, linewidth=0)
            if draw_err and item.spread > 0:
                ax_mean.errorbar(x, item.mean, yerr=item.spread * ci_scale,
                                 fmt="none", ecolor=err_bar_color, elinewidth=1.4,
                                 capsize=4, zorder=4)
            elif draw_err and math.isnan(item.spread):
                # The spread was never computed (one replicate, or FOV labels
                # that don't identify the fields). Drawing nothing here is what
                # made a bar with no computable error look exactly like a bar
                # whose error bars were switched off — the reader has no way to
                # tell "n=1" from "the replicates agreed".
                _mark_undefined_spread(ax_mean, x, item.mean, err_bar_color)
        else:
            ax_mean.bar(x, 0, width=bar_w, color=placeholder_color,
                        linewidth=1, edgecolor=disabled_well_color,
                        linestyle="--", zorder=3)
        # Fraction panel.
        if item.has_frac and not math.isnan(item.frac):
            ax_frac.bar(x, item.frac, width=bar_w, color=color, alpha=0.85,
                        zorder=3, linewidth=0)
            if draw_err and item.frac_spread > 0:
                ax_frac.errorbar(x, item.frac, yerr=item.frac_spread * ci_scale,
                                 fmt="none", ecolor=err_bar_color,
                                 elinewidth=1.4, capsize=4, zorder=4)
            elif draw_err and math.isnan(item.frac_spread):
                _mark_undefined_spread(ax_frac, x, item.frac, err_bar_color)
        else:
            ax_frac.bar(x, 0, width=bar_w, color=placeholder_color,
                        linewidth=1, edgecolor=disabled_well_color,
                        linestyle="--", zorder=3)
        # Events-above-threshold panel (optional).
        if ax_n is not None:
            # ``n_above > 0`` conflated two different facts: a set that
            # genuinely counted zero events above threshold, and one whose
            # count could not be computed. Both drew the dashed placeholder.
            # Zero is a measurement — it gets a real (zero-height) bar, and the
            # placeholder is kept for the undefined case.
            #
            # **Not gated on ``has_mean``**, which was the same conflation one
            # step removed: ``_aggregate_arrays`` sets ``mean = nan`` exactly
            # when nothing passed the threshold, so requiring a mean here threw
            # the placeholder over the commonest measured zero there is. The
            # count answers its own question — the mean is the average intensity
            # *of the cells above threshold*, undefined when there are none,
            # while the count of those cells is 0 and known. This is the same
            # separation ``has_frac`` needed in the collector.
            _n_above_known = is_number(item.n_above)
            if _n_above_known:
                ax_n.bar(x, item.n_above, width=bar_w, color=color,
                         alpha=0.85, zorder=3, linewidth=0)
                if draw_err and item.n_above_spread > 0:
                    ax_n.errorbar(x, item.n_above, yerr=item.n_above_spread * ci_scale,
                                  fmt="none", ecolor=err_bar_color,
                                  elinewidth=1.4, capsize=4, zorder=4)
                elif draw_err and math.isnan(item.n_above_spread):
                    _mark_undefined_spread(ax_n, x, item.n_above, err_bar_color)
            else:
                ax_n.bar(x, 0, width=bar_w, color=placeholder_color,
                         linewidth=1, edgecolor=disabled_well_color,
                         linestyle="--", zorder=3)


def annotate_group_key_headers(axes, xs, group_keys) -> int:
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


def annotate_cluster_footers(items, axes, fontsize=theme.PlotType.small, xs=None) -> None:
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


# ── the per-cell modes ──────────────────────────────────────────────────────

def draw_column_dots(ax_mean, x, vals, color) -> None:
    """A column too small for a shape: every value as a dot."""
    ax_mean.scatter(np.full(vals.size, float(x)), vals, c=color, s=20, zorder=4)


def draw_medians(ax_mean, shapes, bar_w: float) -> None:
    """Each shape's median, a coloured line on a white one."""
    for xi, color, _vals, median in shapes:
        ax_mean.hlines(median, xi - bar_w * 0.6, xi + bar_w * 0.6,
                       colors="white", lw=2.0, zorder=5)
        ax_mean.hlines(median, xi - bar_w * 0.6, xi + bar_w * 0.6,
                       colors=color, lw=1.2, zorder=6)


def draw_missing_mark(ax, x) -> None:
    """The cross that stands where a column has no value."""
    ax.scatter([x], [0], c=theme.Colors.text_disabled, s=16,
               marker="x", zorder=3, linewidths=1)


def draw_fraction_dot(ax_frac, x, value: float, color) -> None:
    ax_frac.scatter([x], [value], c=color, s=30, zorder=3, linewidths=0)


def draw_violin_shapes(ax_mean, shapes, bar_w: float, bw: float) -> None:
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


def draw_histogram_shapes(ax_mean, shapes, bar_w: float, *, of: list[dict], bins: int, log: bool, count: bool) -> str:
    """Every column's histogram on the figure's shared edges and width scale; the title's words for it.

    *count* bins a count metric on whole numbers."""
    from review.domain.column_histogram import column_histograms, note_counts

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


def draw_swarm_column(ax_mean, x: float, vals, color, bar_w: float, pitch: float | None, mean):
    """One column's cells as jittered dots under a mean tick; returns the dots, for :func:`pack_swarms`.

    *mean* is called for the tick's height after the dots are drawn."""
    jx, jy = _beeswarm_jitter(vals.tolist(), x_center=float(x),
                              max_spread=bar_w, pitch=pitch)
    sc = ax_mean.scatter(jx, jy, c=color, s=6, alpha=0.55,
                         zorder=3, linewidths=0)
    # v5.2.31: tag so the export-style override picks up the
    # collection and applies marker-size / open-vs-filled /
    # edge-width prefs. Pre-v5.2.31 only ``ax.lines`` artists
    # were styled, so beeswarm dots silently ignored the
    # user's Marker pref changes.
    sc._aw_marker_collection = True
    m = mean()
    (mean_tick,) = ax_mean.plot([x - bar_w * 0.6, x + bar_w * 0.6],
                                [m, m], color=color, lw=1.5, zorder=4)
    # A mark of the mean, not a series: no line style or marker pref.
    mean_tick._aw_no_style_override = True
    return sc


def pack_swarms(swarms, pitch: float, max_spread: float, dot_height: float) -> None:
    """Pack each column's dots again with their height on the page. The y values are the dots' own; only their x
    offsets change."""
    for dots, centre in swarms:
        ys = np.asarray(dots.get_offsets())[:, 1]
        jx, _ = _beeswarm_jitter(ys.tolist(), x_center=centre, max_spread=max_spread, pitch=pitch,
                                 dot_height=dot_height)
        dots.set_offsets(np.column_stack([jx, ys]))


def draw_count_bar(ax_n, x, value: float, color, bar_w: float) -> None:
    ax_n.bar(x, value, width=bar_w, color=color, alpha=0.85, zorder=3, linewidth=0)


def draw_count_whisker(ax_n, x, value: float, error: float) -> None:
    ax_n.errorbar(x, value, yerr=error, fmt="none", ecolor=theme.Colors.err_bar, elinewidth=1.4, capsize=4, zorder=4)


def draw_count_placeholder(ax_n, x, bar_w: float) -> None:
    """The dashed stub of a column whose count could not be computed."""
    ax_n.bar(x, 0, width=bar_w, color=theme.Colors.text_disabled, linewidth=1, edgecolor=theme.Colors.plot_undefined_ink, linestyle="--", zorder=3)


def finish_count_axis(ax_n, xs, xlabels, n: int, *, per_fov_spread: bool, headroom: float) -> None:
    """The per-cell modes' events panel: column ticks, a 0 baseline with *headroom* times the autoscaled top, and
    integer ticks unless the bars are per-FOV means."""
    from matplotlib.ticker import MaxNLocator

    set_column_ticks(ax_n, xs, xlabels, n)
    xlim_lo, xlim_hi = column_limits(xs)
    ax_n.set_xlim(xlim_lo, xlim_hi)
    # Use float ticks when the bar shows a per-FOV mean (Aggregate FOVs
    # toggle on); otherwise the events-above value is an integer count.
    cur_lo, cur_hi = ax_n.get_ylim()
    ax_n.set_ylim(0, max(cur_hi * headroom, 1))
    ax_n.yaxis.set_major_locator(MaxNLocator(integer=not per_fov_spread))
    setattr(ax_n, "_categorical_xaxis", True)


# ── significance ────────────────────────────────────────────────────────────

def points_to_data_y(ax, points: float) -> float:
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


def bracket_font_pt(mode: str) -> int:
    """Point size for a bracket's text in *mode*."""
    return _BRACKET_P_VALUE_PT if mode in ("p", "both") else _BRACKET_STARS_PT


def levels_are_far_enough_apart(ax, step: float, span: float,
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


def say_no_significance(ax, reason: str) -> None:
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
    design and it was wrong: ``notify.set_status`` writes the *persistent*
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


def draw_brackets(ax, matched, x_by_key, *, base: float, step: float, mode: str, size: int) -> None:
    """One bracket per matched ``(p, key_a, key_b, adjusted)``, stacked *step* apart above *base*."""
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
            significance_label(p_show, mode, adjusted=p_adjusted),
            ha="center", va="bottom", fontsize=size, color=fg,
            zorder=6, clip_on=False))


# ── the figure's layout ─────────────────────────────────────────────────────

def multiline_ticks(fig) -> bool:
    """Whether any panel's x tick labels run to more than one line."""
    return any("\n" in label.get_text() for ax in fig.axes for label in ax.get_xticklabels())


def ticks_reach_the_next_panel(fig) -> bool:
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
