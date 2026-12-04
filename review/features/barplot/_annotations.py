"""Text and marks drawn over the bar panels.

Three annotation passes, none of which is a bar: the per-cluster header above
the Mean panel, the ``n/a`` mark that says a bar's spread could not be
computed, and the opt-in ``mean ± spread`` value labels. They were inline in
``controller.render_bar_items``, which is under a line budget and is already
the file that decides what every bar *is*; collected here so the drawing of the
data and the labelling of it are separate things to read.

The value-label pass is deliberately a second walk over the same items rather
than a branch inside the draw loop: it needs the error-bar settings the loop
resolved, it must run after the bars so its text sits on top, and keeping it
out of the loop means the panel that draws no labels pays one boolean.
"""

from __future__ import annotations

import math

from review.core.plot_annotations import (
    _LABEL_OFFSET_OVER_MARK_PT,
    LABEL_HEADROOM,
    annotate_value,
)
from review.features.barplot._baseline_ratio import p_text
from review.features.barplot._decorate import bar_legend_entries
from review.features.barplot.collect import cluster_centers, subcluster_centers
from core.safe import swallowed
from review.core.plot_style import GROUP_ROW_GAP_PT, group_header_pad
from review.domain.numeric import is_number
from ui import theme


def user_y_ceiling(ctx, ax) -> float | None:
    """The user's own upper y-limit for *ax*, or ``None`` when they set none.

    Read through the same per-panel lookup ``apply_export_style_prefs`` uses —
    the figure's ``axis_buckets`` entry for this panel first, then the flat
    pref — so the number this function honours is the number that pass will
    apply afterwards. Reading only the flat pref would have been right for a
    single-axis figure and wrong for the Value / Fraction / Events stack, which
    is the figure this actually draws on.

    ``None`` means "no override", which is not the same as a limit of zero; a
    caller that conflated them would refuse to draw on a panel the user had
    simply left alone.

    Two annotation passes need it — the significance brackets stack under it,
    and a value label near it is turned inward — so it lives here with them
    rather than in one of the two.
    """
    fig = getattr(ax, "figure", None)
    if fig is None:
        return None
    try:
        from review.core.plot_style import axis_scoped_value, figure_prefs
        prefs = figure_prefs(ctx, fig)
        idx = list(fig.axes).index(ax) + 1
        raw = axis_scoped_value(prefs, idx, "y_lim_max", None)
        if raw in (None, ""):
            return None
        return float(raw)
    except Exception:
        swallowed("barplot: could not read the panel's user y-limit")
        return None


#: How far above the sub-band row the band row sits, in points, when a second
#: split level is on: one sub-band line (7 pt at the default Group label size)
#: plus a little air. The style pass recomputes it from the size it gives the
#: labels (``plot_style._style_group_labels``).
_BAND_ROW_LIFT_PT = 7 + GROUP_ROW_GAP_PT

#: A bar panel's title pad, in points, for none / one / two header rows at the
#: default Group label size; the style pass pads again for the size it applies.
_TITLE_PAD_PT = tuple(group_header_pad(rows) for rows in range(3))


def cluster_header_pad(items) -> int:
    """The title pad each bar panel needs to clear its cluster header rows.

    One answer for both figures that draw these headers — the Bar tab and
    Batch Export's bar panel — because Batch Export styles its title through
    ``apply_ax_style`` and never reached the renderer's own pad, so its header
    rows were printed over the panel title and, with a second split level,
    over the figure's suptitle as well. Call it on the items *after*
    ``render_bar_items`` has normalised them: that is when a redundant header
    has been dropped and the rows left are the ones actually drawn.
    """
    rows = (1 if any(getattr(it, "group_key", "") for it in items) else 0) + (
        1 if any(getattr(it, "subgroup_key", "") for it in items) else 0)
    return _TITLE_PAD_PT[rows]


def annotate_cluster_headers(items, xs: list[float], ax) -> None:
    """Per-cluster label centred above a panel — each of the bar figure's panels.

    With a second split level (*Then by*), two rows: the sub-band labels sit
    where the band labels normally do, directly over their bars, and the band
    labels move up a line above them — outer above inner, the way a nested
    table header reads.
    """
    if not items or not xs:
        return
    from review.core.plot_style import (
        follows_theme, mark_group_header_rows, mark_group_label, tokens_for,
    )
    _fg, _muted = tokens_for(ax)[1], tokens_for(ax)[2]
    subs = list(subcluster_centers(items, xs))
    lift = _BAND_ROW_LIFT_PT if subs else 0
    bands = list(cluster_centers(items, xs))
    for gk, cx in bands:
        mark_group_label(follows_theme(ax.annotate(
            gk, xy=(cx, 1.02), xycoords=ax.get_xaxis_transform(),
            xytext=(0, lift), textcoords="offset points",
            ha="center", va="bottom", fontsize=theme.PlotType.small, fontweight="bold",
            color=_fg, annotation_clip=False)), lifted=bool(subs))
    for sub, cx in subs:
        mark_group_label(follows_theme(ax.text(cx, 1.02, sub, transform=ax.get_xaxis_transform(),
                                               ha="center", va="bottom", fontsize=theme.PlotType.caption,
                                               color=_muted), muted=True), offset=-1)
    mark_group_header_rows(ax, (1 if bands else 0) + (1 if subs else 0))


def mark_undefined_spread(ax, x: float, y: float, color: str) -> None:
    """Mark a bar whose spread could not be computed, when error bars are on.

    A hollow cap and an ``n/a`` above the bar, in the error-bar colour. The
    point is only to make "not computed" visually distinct from "computed and
    small" — a bar that silently loses its whisker is indistinguishable from one
    whose error bars were turned off, and that ambiguity is how a well with
    pooled (unusable) FOV labels passed for a well with tight replicates.
    """
    if y is None or not math.isfinite(float(y)):
        return
    (cap,) = ax.plot([x], [y], marker="_", markersize=9, markeredgewidth=1.4,
                     color=color, alpha=0.7, linestyle="none", zorder=4)
    # The cap is the "not computed" mark, not a data point: the style pass
    # would otherwise stamp the data marker on it and draw a filled dot where
    # the spread is missing, indistinguishable from a measured one.
    cap._aw_no_style_override = True
    ax.annotate("n/a", (x, y), textcoords="offset points", xytext=(0, 7),
                ha="center", va="bottom", fontsize=theme.PlotType.caption, color=color, alpha=0.85,
                zorder=5, annotation_clip=False)


def say_panel_has_no_value(ax, text: str) -> None:
    """Name a panel in which no bar has a value, in place of an axis that would read as a measured zero.

    Each undefined bar is drawn as a dashed outline of no height. With nothing beside it, the panel autoscales to a
    hair either side of zero and the outlines sit on its 0.00 tick: a row of zeros, to anyone reading it. So the
    panel loses its value ticks and says, in its middle, why there is nothing to draw.
    """
    ax.set_yticks([])
    ax.text(0.5, 0.5, text, transform=ax.transAxes, ha="center", va="center", wrap=True,
            fontsize=theme.PlotType.body, color=theme.Colors.plot_undefined_ink, zorder=6)


def label_bar(ax, x: float, value, spread, *, draw_err: bool,
              ci_scale: float, fmt: str, ceiling: float | None = None) -> None:
    """One bar's value label, anchored clear of its error cap.

    *spread* is printed — and used to place the text — only when an error bar
    was actually drawn for this bar. With the Show mode on "Mean", or the
    error-bar type on "None", the whisker is absent and so is the ± half: a
    label claiming a spread the panel does not draw would be the figure
    describing a plot other than itself.

    Two things move the text off its default place. A bar whose spread is
    undefined already carries :func:`mark_undefined_spread`'s ``n/a`` at the
    same anchor and the same offset, so the value stacks above it rather than
    on top of it. And when *ceiling* names a y-limit the user pinned for this
    panel, a label that would sit near or above it is drawn on the inside of
    the bar instead: ``apply_export_style_to_current`` re-applies that limit
    after the draw, and these labels carry ``annotation_clip=False``, so an
    outside one would end up over the panel title rather than clipped.
    """
    if ax is None or value is None:
        return
    try:
        v = float(value)
        s = float(spread) if spread is not None else float("nan")
    except (TypeError, ValueError):
        return
    if not math.isfinite(v):
        return
    drawn = s * ci_scale if (draw_err and math.isfinite(s) and s > 0) else None
    anchor = (v + drawn if v >= 0 else v - drawn) if drawn is not None else v
    marked = draw_err and math.isnan(s)
    annotate_value(
        ax, x, v, drawn, fmt=fmt, anchor=anchor,
        offset_pt=_LABEL_OFFSET_OVER_MARK_PT if marked else None,
        inside=_over_ceiling(anchor, ceiling, ax),
    )


def _over_ceiling(anchor: float, ceiling: float | None, ax) -> bool:
    """Whether a label at *anchor* would be drawn at or above the user's
    *ceiling* for this panel.

    The margin is the headroom the panel would otherwise have grown by, since
    that is the room the text was sized against; a pinned ceiling is exactly
    the case where that growth does not happen.
    """
    if ceiling is None or not math.isfinite(anchor):
        return False
    lo, hi = ax.get_ylim()
    span = abs(hi - lo) or abs(ceiling) or 1.0
    return anchor > ceiling - span * (LABEL_HEADROOM - 1.0)


def annotate_bar_values(settings: tuple[bool, str], items, xs: list[float], *,
                        ax_mean, ax_frac, ax_n=None, ci_scale: float = 1.0,
                        draw_err: bool = True, ctx=None) -> None:
    """Draw ``mean ± spread`` above every drawn bar, when the overlay is on.

    *settings* is the ``(enabled, fmt)`` pair from
    :func:`~review.core.plot_annotations.value_label_settings` — passed in
    rather than read off a ``ctx`` here because the batch-export bar path
    renders these panels with ``ctx=None`` on purpose and still wants the
    overlay, so it resolves the pair from its own ctx and hands it over.

    Each panel is labelled with the statistic it draws, gated on the same
    has-flag the bar was: a placeholder column (nothing was computable) gets no
    label, because a number over a dashed placeholder would be the one bar on
    the panel whose text and shape disagree.

    *ctx*, when given, is used for one thing only: reading each panel's pinned
    upper y-limit, so a label near it is turned inward instead of being drawn
    over the title. It is read once per panel rather than once per bar.
    """
    enabled, fmt = settings
    if not enabled:
        return
    ceilings = {id(ax): user_y_ceiling(ctx, ax)
                for ax in (ax_mean, ax_frac, ax_n) if ax is not None}
    for i, item in enumerate(items):
        x = xs[i] if i < len(xs) else i
        if item.has_mean:
            label_bar(ax_mean, x, item.mean, item.spread, draw_err=draw_err,
                      ci_scale=ci_scale, fmt=fmt, ceiling=ceilings[id(ax_mean)])
        if item.has_frac:
            label_bar(ax_frac, x, item.frac, item.frac_spread, draw_err=draw_err,
                      ci_scale=ci_scale, fmt=fmt, ceiling=ceilings[id(ax_frac)])
        if ax_n is not None and is_number(item.n_above):
            label_bar(ax_n, x, item.n_above, item.n_above_spread, draw_err=draw_err,
                      ci_scale=ci_scale, fmt=fmt, ceiling=ceilings[id(ax_n)])


#: Marks the Colour-by legend and the Split-by notice, so a later pass — or a
#: test — can find them among the panel's other artists.
DECORATION_TAG = "_aw_decoration"


def annotate_decorations(ctx, items, xs, ax, *, headers: bool,
                         wells_by_key=None, header_axes=()) -> None:
    """Every annotation pass over the mean panel, in one call.

    The cluster headers also go over each of *header_axes* — the bar figure's
    Fraction and Events panels. Each panel is read on its own and its bars are
    banded the same way; with the headers on the top panel alone, the lower two
    showed the grouping as gaps between bars, with nothing naming the groups.

    The cluster headers, the Colour-by legend and the Split-by notice. Together
    because they always go together and are all about the same thing — how the
    bars are grouped and inked — and because a caller that drew the legend and
    forgot the notice would produce the figure this arrangement exists to
    prevent: bars banded by a variable, with nothing on the axes saying that
    the split replaced the layout the user had arranged.

    All three are ordinary artists, so the next redraw's ``cla()`` clears them
    — the property that keeps them from going stale, and the reason none of
    them is written to the persistent status bar.
    """
    if ax is None:
        return
    if headers:
        for _ax in (ax, *header_axes):
            if _ax is not None:
                annotate_cluster_headers(items, xs, _ax)
    setattr(ax, "_aw_bar_items", list(items or ()))
    annotate_colour_legend(ctx, ax, wells_by_key=wells_by_key)
    annotate_split_notice(ctx, ax)


def _bar_colour_mode(ctx) -> str:
    """The Bar tab's Colours setting, or ``"plate"`` when there is no ctx.

    ``"plate"`` is the default and the mode in which the decoration inks
    actually reach the bars; ``"grey"`` replaces every bar's colour with
    ``mono_bar_color``.
    """
    plot = getattr(getattr(ctx, "state", None), "plot", None)
    return str(getattr(plot, "bar_color_mode", "plate") or "plate")


def annotate_colour_legend(ctx, ax, *, wells_by_key=None) -> None:
    """A swatch-and-label legend for the *Colour by* variable, or nothing.

    Nothing in plate-colour mode, which is the default and needs no legend
    because the plate *is* the legend — that is the whole argument for it being
    the default. Once the bars are coloured by a variable instead, the plate no
    longer explains them and the figure has to.

    Drawn from the *drawn* bars, so it lists the values on screen rather than
    every value the variable defines. A legend naming six doses over a figure
    showing two is a claim about what is in front of the reader, and the reader
    counts the legend.

    **Colour is the only channel here, which is a constraint on the palette
    rather than on this legend.** A reader who cannot separate two inks cannot
    use the key either, however it is drawn — so the answer is inks a dichromat
    can separate, which is what ``variable_series.VALUE_PICKS`` is chosen and
    measured for, and not a second visual channel bolted onto the legend. A
    redundant encoding on the bars themselves (hatching, say) was not added:
    *Split by* already gives the same fact a labelled position when a reader
    wants one that does not depend on colour at all, and hatching every bar to
    duplicate a distinction the palette already carries would cost every
    figure legibility to serve a case the palette covers.
    """
    if ax is None:
        return
    from matplotlib.patches import Patch

    from review.core.plot_style import follows_theme

    # Nothing in grey mode either, and for the same reason: the bars are not
    # carrying the variable's inks. ``redraw_bars`` passes ``mono_bar_color``
    # for every bar, which discards the ``item.color`` ``decorate_bar_items``
    # just set — so a legend here would be a key to a colouring the figure does
    # not have, printed over uniformly grey bars for a reader to map onto them.
    # Worse than no legend, because it is confidently wrong.
    if _bar_colour_mode(ctx) != "plate":
        return

    items = list(getattr(ax, "_aw_bar_items", ()) or ())
    entries = bar_legend_entries(ctx, items, wells_by_key=wells_by_key)
    if not entries:
        return
    handles = [Patch(facecolor=colour, edgecolor="none", label=label)
               for label, colour in entries]
    legend = ax.legend(handles=handles, loc="upper right", fontsize=theme.PlotType.caption,
                       framealpha=0.0, handlelength=1.0, borderpad=0.2)
    setattr(legend, DECORATION_TAG, True)
    follows_theme(legend)


def annotate_split_notice(ctx, ax) -> None:
    """Say what *Split by* had to replace, when it replaced something.

    On the axes rather than on the status line, for the reason the significance
    note is: ``notify.set_status`` writes the persistent bar and a redraw with
    nothing to report has no reason to clear it, so the sentence outlives its
    condition. A note drawn here is cleared by the same redraw that resolves it.
    """
    if ax is None:
        return
    from review.core.plot_style import follows_theme, tokens_for

    reader = getattr(getattr(ctx, "state", None), "feature_slice", None)
    slice_ = reader("bar") if callable(reader) else None
    notice = str(getattr(slice_, "split_notice", "") or "")
    if not notice:
        return
    note = follows_theme(ax.text(
        0.01, 0.94, notice, transform=ax.transAxes, ha="left", va="top",
        fontsize=theme.PlotType.caption, color=tokens_for(ax)[2], zorder=6, clip_on=False,
        wrap=True),
        muted=True)
    # Out of layout: the note is drawn inside the axes, but a layout engine
    # measures every text an axes holds, and in phone layout the figure runs
    # constrained layout — which shrank the axes until the one-line sentence
    # fitted beside them (491 px to 298 px on a phone-width figure). Wrapped,
    # so it stays on the figure rather than running off its edge.
    note.set_in_layout(False)
    setattr(note, DECORATION_TAG, True)


#: Room added above the Mean panel's bars for the p labels and the note.
_RELATIVE_HEADROOM = 0.35


def annotate_relative_to(ctx, items, xs, ax_mean, ax_frac=None, ax_n=None) -> None:
    """*Then relative to*'s marks: the reference line, the p labels, the note.

    The reference conditions — a bar that is its own control or its own
    baseline — are 1 (0 for subtract) by construction and are left out of
    ``items`` by :func:`visible_bars`; this draws the dotted line they stand
    for on every panel. Each tested bar gets its BH-adjusted p above it on the
    Mean panel, which is where the test was run; ``p —`` marks a bar the note
    explains. The note is drawn whether or not the stage applied, because a
    declined rule must say so on the figure it did not change.
    """
    from review.core.plot_style import follows_theme, tokens_for

    slice_ = _bar_slice(ctx)
    notice = str(getattr(slice_, "rel_notice", "") or "")
    if ax_mean is not None:
        ax_mean._aw_fit_to_panel = None       # the axes is reused: no fit left from a last draw
    if ax_mean is None or not notice:
        return
    p_labels = []
    if getattr(slice_, "rel_applied", False):
        from review.domain.fold_change import parse_fc_op_ctrl
        reference = 0.0 if parse_fc_op_ctrl(ctx) == "subtract" else 1.0
        for ax in (ax_mean, ax_frac, ax_n):
            if ax is None:
                continue
            line = ax.axhline(reference, linestyle=":", linewidth=1.0,
                              color=tokens_for(ax)[2], zorder=2)
            setattr(line, DECORATION_TAG, True)
            follows_theme(line, muted=True)
        lo, hi = ax_mean.get_ylim()
        ax_mean.set_ylim(lo, hi + (hi - lo) * _RELATIVE_HEADROOM)
        for item, x in zip(items or (), xs or ()):
            text = p_text(item)
            if not text or not is_number(item.mean):
                continue
            # Above the error bar as drawn — its cap is at ``spread × ci_scale``,
            # which this does not know, so the cap is read off the axes — and
            # a few points above it rather than on it.
            top = max([item.mean, *_cap_heights(ax_mean, x)])
            label = follows_theme(ax_mean.annotate(
                text, (x, max(top, reference)), xytext=(0, _P_LABEL_GAP_PT),
                textcoords="offset points", ha="center", va="bottom",
                fontsize=theme.PlotType.caption, color=tokens_for(ax_mean)[1], zorder=6,
                annotation_clip=False))
            setattr(label, DECORATION_TAG, True)
            p_labels.append(label)
    note = follows_theme(ax_mean.text(
        0.01, 0.88, notice, transform=ax_mean.transAxes, ha="left", va="top",
        fontsize=theme.PlotType.caption, color=tokens_for(ax_mean)[2], zorder=6, clip_on=False,
        wrap=True), muted=True)
    note.set_in_layout(False)     # see annotate_split_notice
    setattr(note, DECORATION_TAG, True)
    ylim = ax_mean.get_ylim()
    ax_mean._aw_fit_to_panel = (
        lambda fig, ax, _note=note, _labels=tuple(p_labels), _ylim=ylim:
        fit_relative_headroom(fig, ax, _note, _labels, _ylim))


def _cap_heights(ax, x: float) -> list[float]:
    """The heights of the error-bar caps drawn at *x* (line markers ``_``)."""
    out = []
    for line in ax.lines:
        if line.get_marker() != "_":
            continue
        for lx, ly in zip(line.get_xdata(), line.get_ydata()):
            if is_number(lx) and is_number(ly) and abs(float(lx) - float(x)) < 1e-9:
                out.append(float(ly))
    return out


#: Gap between a bar's error-bar cap and its p label, in points.
_P_LABEL_GAP_PT = 3
#: Clearance kept between the highest bar, cap or p label and the note, in pixels.
_NOTE_CLEARANCE_PX = 4


def fit_relative_headroom(fig, ax, note, p_labels, drawn_ylim) -> None:
    """Raise the Mean panel's top until its bars, caps and p labels clear the note.

    The note is pinned near the top of the panel and is as many lines as it has
    to be, and the room above the bars was a fixed share of the y range: on a
    short panel, or under a long note, the note and the p labels were written
    over the bars. Measured in pixels once the panel has its final size (the
    style pass calls this as ``_aw_fit_to_panel``), starting each time from the
    limits the renderer drew, so a resize does not ratchet them up. A y range
    the user typed in Properties is theirs and is left alone.
    """
    if ax.get_ylim() != drawn_ylim and getattr(ax, "_aw_rel_fitted", None) != ax.get_ylim():
        return                                        # someone else set the range since
    ax.set_ylim(*drawn_ylim)
    renderer = fig.canvas.get_renderer()
    lo, hi = drawn_ylim
    for _ in range(4):
        floor = note.get_window_extent(renderer).y0 - _NOTE_CLEARANCE_PX
        # Bars, error bars and their caps (the caps are line markers), and the
        # p labels; not the reference line, which spans the panel at 1.
        ink = [a.get_window_extent(renderer).y1
               for a in (*ax.patches, *ax.collections, *ax.lines, *p_labels)
               if a.get_visible() and not getattr(a, DECORATION_TAG, False) or a in p_labels]
        top = max(ink, default=None)
        bottom = ax.bbox.y0
        if top is None or top <= floor or floor <= bottom:
            break
        hi = lo + (hi - lo) * (top - bottom) / (floor - bottom)
        ax.set_ylim(lo, hi)
    ax._aw_rel_fitted = ax.get_ylim()


def visible_bars(ctx, items) -> list:
    """*items* without the reference conditions, while the stage is applied."""
    slice_ = _bar_slice(ctx)
    if not getattr(slice_, "rel_applied", False):
        return list(items or ())
    from review.domain.ratio_of_ratios import REFERENCE
    return [it for it in items or () if getattr(it, "rel_outcome", "") != REFERENCE]


def _bar_slice(ctx):
    reader = getattr(getattr(ctx, "state", None), "feature_slice", None)
    return reader("bar") if callable(reader) else None


def say_which_panels_are_empty(items, threshold, ax_mean, ax_frac, ax_n) -> None:
    """A panel in which no bar has a value says so, after the y-fit (which would otherwise put its ticks back)."""
    if not items:
        return
    if not any(it.has_mean and not math.isnan(it.mean) for it in items):
        # The mean is the average intensity of the cells above the ON threshold, undefined when there are none. When
        # every well's fraction is a measured 0 that is the reason, and the reader can act on it.
        none_above = all(it.has_frac and it.frac == 0 for it in items)
        say_panel_has_no_value(ax_mean, (
            f"No cell is above the ON threshold ({threshold:g}) in any well,\nso there is no mean intensity to draw."
            if none_above else "No well has a mean intensity to draw."))
    if not any(it.has_frac and not math.isnan(it.frac) for it in items):
        say_panel_has_no_value(ax_frac, "No well has a fraction to draw.")
    if ax_n is not None and not any(is_number(it.n_above) for it in items):
        say_panel_has_no_value(ax_n, "No well has a count to draw.")
