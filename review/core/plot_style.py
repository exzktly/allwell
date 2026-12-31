"""Shared matplotlib axis styling.

Extracted from ``review.runtime_app`` so plot controllers and export
panels can apply the canonical axis look without importing the GUI monolith.

When the axes belongs to a figure inside a ``widgets.PlotCard``, the styling
honours the card's active ``plotTheme()`` — ``"publication"`` (white bg,
``theme.CPub`` ink — the canonical / exported state) or ``"screen"`` (the dark
token set, a per-card live preview). When the axes is on a bare figure (no
card), falls back directly to ``theme.CPub`` (publication-style).
"""

from __future__ import annotations

import math
import re

import logging
from collections.abc import MutableMapping

from matplotlib.ticker import FixedLocator, LogFormatterSciNotation, LogLocator

from ui import theme
from core.safe import swallow, swallowed
from review.core import figure_fit, margin_fit

_logger = logging.getLogger("review")

#: The share of the room a colour bar's label may fill on one line: text does
#: not scale exactly with its size, and a label that just fits is cut by a pixel.
_LABEL_FILL = 0.9

_PLOT_FONT_REGISTERED = False  # matplotlib font-manager registration runs once

#: Set (to ``True``) on an axes that :func:`apply_export_style_prefs` must leave whole: a figure laid out around its own
#: measured text and made of images (the side views, ``review.core.side_views_figure``), which the pass's type sizes,
#: grid, limits and ticks would only break.
OWN_STYLE_ATTR = "_aw_own_style"


def plot_font_family() -> str:
    """Font family for matplotlib text — the **shared** UI font token
    (``theme.Typography.family``, i.e. the bundled Inter), so plots always match
    the Qt chrome from a single source of truth. The bundled ``.ttf`` is
    registered with matplotlib's font manager on first use (keeps matplotlib out
    of the startup path). Falls back to the legacy ``"Helvetica"`` request
    (→ matplotlib's own default) when no token/font is available.
    """
    global _PLOT_FONT_REGISTERED
    if not _PLOT_FONT_REGISTERED:
        _PLOT_FONT_REGISTERED = True
        try:
            from startup.app_fonts import register_mpl_ui_font
            register_mpl_ui_font()  # make matplotlib aware of the bundled .ttf
        except Exception:
            swallowed()
    try:
        from ui import theme as _theme
        return _theme.Typography.family or "Helvetica"
    except Exception:
        return "Helvetica"


#: The face matplotlib ships with, so it is always there: it has the arrows, triangles and box-drawing characters the
#: bundled Inter lacks.
PLOT_FALLBACK_FAMILY = "DejaVu Sans"


def plot_font_stack() -> list[str]:
    """The families a figure's text is drawn in, in order: the UI font (:func:`plot_font_family`), then a face that
    has what it lacks. matplotlib draws each character in the first family of the list that has it, so with the UI
    font alone a character Inter does not have — the "▸" of the per-cell Scatter's "Nanowell ▸ Cell count" — was
    drawn as a missing-glyph box."""
    first = plot_font_family()
    return [first] if first == PLOT_FALLBACK_FAMILY else [first, PLOT_FALLBACK_FAMILY]


#: The share of the Properties sizes a figure's title, axis labels and ticks are drawn at on screen (Screen mode).
#: The Properties defaults, 18 pt, are sized for the exported figure; drawn on a card at 100 dpi they were 25 px,
#: twice the page's own type, beside notes and counts at 7 pt in the same figure. 0.62 is the share the Nanowells
#: page's single plot already draws at (``nanowell.renderer.SINGLE_TYPE_SCALE``), so every page's figures read in one
#: style: about 11 pt at the defaults. Publication mode, and so every export, keeps the Properties sizes, and a
#: size raised in Properties is raised on screen by the same share. A panel that asks a smaller share of its own
#: (``_aw_type_scale``) keeps it.
SCREEN_TYPE_SHARE = 0.62


def plot_mode(ax) -> str:
    """``"screen"`` or ``"publication"``: the theme *ax*'s card is drawn in (see :func:`tokens_for`)."""
    fig = getattr(ax, "figure", None)
    if fig is None:
        return "publication"
    card = getattr(fig, "_plot_card", None)
    if card is not None:
        try:
            return "publication" if str(card.plotTheme()).startswith("pub") else "screen"
        except Exception:
            swallowed()
    # Infer from the figure facecolor (set by PlotCard.setPlotTheme before
    # plotThemeChanged fires, so it tracks the user's most recent toggle).
    try:
        brightness = sum(float(c) for c in fig.get_facecolor()[:3])
    except Exception:
        swallowed()
        return "publication"
    return "publication" if brightness > 1.5 else "screen"


def tokens_for(ax) -> tuple:
    """Return ``(bg, title_fg, muted_fg, grid, spine)`` for *ax*'s figure.

    Resolution order:
      1. the active ``PlotCard.plotTheme()`` via ``ax.figure._plot_card`` (the
         back-ref ``PlotCard.__init__`` sets);
      2. a fallback that infers ``"screen"`` vs ``"publication"`` from the
         figure's *current* facecolor (``setPlotTheme`` sets it to the right
         value before emitting, so this works even if the back-ref is missing);
      3. the legacy ``ui.theme`` constants (publication-style) for bare figures.
    """
    fig = getattr(ax, "figure", None)
    if fig is None:
        return theme.CPub.bg, theme.Colors.text_primary, theme.CPub.text, theme.CPub.grid, theme.CPub.spine

    mode = plot_mode(ax)
    try:
        from widgets.plot_card import plot_tokens
        return plot_tokens(mode)
    except Exception:
        return theme.CPub.bg, theme.Colors.text_primary, theme.CPub.text, theme.CPub.grid, theme.CPub.spine


#: The Properties ▸ Line width preference's default, in points; a renderer's ``_aw_line_weight`` is relative to it.
DEFAULT_LINE_WIDTH = 1.8

# Re-exported so a renderer takes its ink and its "this is ink" marker from one
# import. ``follows_theme`` lives in ``widgets`` because the repaint that honours
# it is ``PlotCard.setPlotTheme``'s, and ``widgets`` carries no app coupling.
# The module's one declared re-export (``tests/test_plotting_facades_are_frozen.py``).
from widgets.plot_card import MODE_TYPE_ATTR, follows_theme  # noqa: E402, F401


# Internal alias (was the original name).
_tokens_for = tokens_for


#: What a renderer records on an axes for the style pass (``own_xtick_angle``, ``keep_grid_off``,
#: ``mark_position_axes``). ``ax.clear()`` keeps Python attributes, so an axes reused for the next draw would carry
#: the last draw's claims — a violin's position axis would refuse X log in the histogram drawn on it next.
_RENDERER_MARKS = ("_aw_own_xtick_angle", "_aw_no_grid", "_categorical_xaxis", "_categorical_yaxis")


def forget_renderer_marks(ax) -> None:
    """Drop what the last draw recorded on *ax* for the style pass, for an axes cleared to be drawn again."""
    for name in _RENDERER_MARKS:
        if name in vars(ax):
            delattr(ax, name)


def reconfigure_stacked_axes(fig, n_axes: int, build):
    """Reuse *fig*'s existing axes when their count matches *n_axes* (clearing
    them in place — avoids the costly ``fig.clear()`` + canvas resize on every
    redraw); otherwise preserve the ``_plot_card`` back-ref across ``fig.clear``
    and rebuild via ``build(fig)``. Returns the axes list.

    Extracted from the scatter (`_setup_scatter_axes`) and distribution
    (`_setup_axes`) tabs, which both hand-rolled this reuse/clear/preserve prefix
    (audit A16); the per-tab subplot layout stays in each ``build`` closure.
    """
    existing = list(fig.axes)
    if len(existing) == n_axes:
        for ax in existing:
            ax.clear()
            forget_renderer_marks(ax)
        return existing
    # ``fig.clear()`` resets figure-level attributes, which can wipe the
    # ``_plot_card`` back-ref that ``tokens_for`` consults — re-attach it after
    # rebuilding so the next card-style read gets the right palette.
    card = getattr(fig, "_plot_card", None)
    fig.clear()
    if card is not None:
        try:
            fig._plot_card = card
        except Exception:
            swallowed()
    return build(fig)


def apply_ax_style(ax, title: str, ylabel: str) -> None:
    """Apply the standard plot style to *ax*."""
    bg, title_fg, muted_fg, grid, spine = tokens_for(ax)
    ax.set_facecolor(bg)
    fig = getattr(ax, "figure", None)
    if fig is not None:
        fig.set_facecolor(bg)
    for sp in ax.spines.values():
        sp.set_color(spine)
        sp.set_linewidth(0.8)
    ax.tick_params(colors=muted_fg, labelsize=theme.PlotType.small)
    ax.xaxis.label.set_color(muted_fg)
    ax.yaxis.label.set_color(muted_fg)
    ax.set_title(title, color=title_fg, fontsize=theme.PlotType.body, fontweight="bold", pad=6)
    ax.set_ylabel(ylabel, fontsize=theme.PlotType.small, labelpad=5, color=muted_fg)
    ax.grid(True, color=grid, linewidth=0.7, linestyle="-")


#: Visual properties a legend's swatch copies from the trace it stands for.
#: Width, dash, marker shape and size, and both marker colours — everything the
#: Properties sidebar's Line and Marker rows can change. Colour is deliberately
#: absent: the swatch already carries the trace's colour from when the legend
#: was built, and re-copying it would be the one property that a *theme* flip,
#: rather than a pref, is entitled to move.
_LEGEND_COPIED_PROPS = (
    "linewidth", "linestyle", "marker", "markersize",
    "markerfacecolor", "markeredgecolor", "markeredgewidth",
)


def sync_legend_handles(ax) -> None:
    """Make each legend swatch look like the trace it names.

    matplotlib builds a legend from *copies* of the artists, taken when the
    legend is created. Everything the export-style pass then does to the data
    lines — width, dash, marker shape, size, fill — lands on the originals and
    on nothing else, so raising the line width to 6 drew six-point traces
    beside a legend still showing the two-point ones it was born with. Measured
    on all four: width, style, marker and marker size were each dropped.

    The swatch is **copied from its own trace** rather than restyled from the
    prefs a second time. That is what makes it right in both colour modes
    without knowing about either: in plate mode the trace carries the pref, so
    the swatch gets the pref; in grey mode the trace carries the dash and
    marker that identify it, so the swatch gets those — and a legend that
    re-derived from the prefs would show twelve identical swatches beside
    twelve distinguishable traces, which is worse than the bug being fixed.

    Paired by **label**, not by position: ``_capped_legend`` truncates a long
    legend and appends a "+N more" entry that names no trace, so an index-wise
    pairing would shift every swatch by one the moment a plate-wide selection
    overflowed. An entry with no matching line is left exactly as it is.
    """
    leg = ax.get_legend()
    if leg is None:
        return
    sources = {}
    for line in ax.lines:
        label = str(line.get_label())
        if label and not label.startswith("_") and label not in sources:
            sources[label] = line
    handles = getattr(leg, "legend_handles", None)
    if handles is None:  # matplotlib < 3.7 spelling
        handles = getattr(leg, "legendHandles", [])
    for handle, text in zip(handles, leg.get_texts()):
        source = sources.get(str(text.get_text()))
        if source is None:
            continue
        for prop in _LEGEND_COPIED_PROPS:
            getter = getattr(source, f"get_{prop}", None)
            setter = getattr(handle, f"set_{prop}", None)
            if getter is None or setter is None:
                continue
            try:
                setter(getter())
            except (TypeError, ValueError):
                swallowed("plot_style: a legend swatch refused a trace property")


#: Set on a legend whose own panel keeps it off (a Line Graphs panel's, by a right-click): *Show legend* decides for a
#: whole figure, and turning it on does not bring this one back.
KEY_OFF_HERE = "_aw_key_off_here"


def show_panel_key(leg, on: bool) -> None:
    """Show or hide *leg* for its panel alone, in a way the style pass that ends every draw keeps."""
    setattr(leg, KEY_OFF_HERE, not on)
    leg.set_visible(bool(on))


def legends_on(ax) -> list:
    """Every legend drawn on *ax*, in the order matplotlib holds them.

    Two kinds, and only one of them is reachable through ``ax.get_legend()``:
    the legend ``ax.legend()`` builds, which is stored as ``ax.legend_``, and
    any number of standalone ``Legend`` artists a caller made itself and passed
    to ``ax.add_artist``. The second kind exists here for a reason —
    ``scatter/_annotations.draw_scatter_agg_legends`` draws a wells key and a
    timepoint key side by side, and keeping them off ``ax.legend_`` is what
    stops the style pass repositioning both to ``legend_loc`` and stacking one
    on the other — but the consequence nobody wrote down is that everything
    else the style pass does to a legend skipped them too.

    Read off ``get_children``, which holds both kinds, rather than from
    ``ax.legend_`` plus ``ax.artists``: the second spelling is a second roster,
    and a legend added by some future route that lands in neither list is
    exactly the silent omission this function exists to end. Returns a list so
    a caller can ask whether there are any without walking the children twice.
    """
    from matplotlib.legend import Legend

    return [child for child in ax.get_children() if isinstance(child, Legend)]


def style_legend(leg, ax) -> None:
    """Recolour a legend's entry + title text to the axes' primary foreground.

    matplotlib legends default their label colour to ``text.color`` (black),
    which is illegible on the dark *screen* theme (black text over a dark, often
    transparent-framed legend reads as grey-on-grey). Setting the label + title
    colour to the theme's primary foreground — recomputed per draw via
    :func:`tokens_for` — keeps legends legible on both the dark screen and the
    light publication background. No-op for a missing legend.
    """
    if leg is None:
        return
    _bg, title_fg, _muted, _grid, _spine = tokens_for(ax)
    for txt in leg.get_texts():
        txt.set_color(title_fg)
    title = leg.get_title()
    if title is not None and title.get_text():
        title.set_color(title_fg)
    # Transparent background everywhere — the legend floats over the plot instead
    # of masking it with an opaque panel (belt-and-suspenders with the rcParam
    # default, so a legend created with an explicit opaque framealpha is fixed
    # up here too).
    frame = leg.get_frame()
    frame.set_alpha(0.0)
    frame.set_facecolor("none")


# ── export-style prefs → figure application ──────────────────────────────────
# Neutral matplotlib figure styling — applying a prefs dict to a figure's axes —
# shared by every plot controller (line / bar / scatter / distribution / heatmap)
# plus the export panel. Living here (core, foundational) lets each feature import
# it *downward* instead of reaching sideways into the export feature, which had
# created a scatter↔export import cycle. Profiles and the export editor stay in
# ``features/export/style.py``; callers import these names from here.

DEFAULT_EXPORT_STYLE_PREFS = {
    "axis_label_size": 18,
    "tick_label_size": 18,
    "title_size": 18,
    "x_tick_angle": 0,
    "format": "png",
    "axis_target": "All",
    "legend_show": True,
    "legend_font_size": 12,
    "legend_loc": "best",
    "group_label_size": 8,
    "line_width": DEFAULT_LINE_WIDTH,
    "line_style": "-",
    "marker_size": 5.0,
    "marker_style": "o",
    "marker_edge_width": 0.8,
    "grid_show": True,
    "grid_alpha": 0.25,
    "grid_style": "--",
    "x_lim_min": "",
    "x_lim_max": "",
    "y_lim_min": "",
    "y_lim_max": "",
    # The colour range of every colour-mapped plot on the figure that carries a colour bar (the Array view's
    # nanowells, the Spatial and Multivariate maps), like MATLAB's ``clim``: blank keeps the plot's own end.
    "c_lim_min": "",
    "c_lim_max": "",
    "x_log": False,
    "y_log": False,
    # The base a log axis is drawn in, as the user typed it: "10", "2", "e", or
    # any number above 1. Stored as text rather than a float so "e" survives a
    # round trip through the panel and through ``persistence.json`` as the
    # symbol the user picked, instead of coming back as 2.718281828459045.
    "x_log_base": "10",
    "y_log_base": "10",
    "tick_major": True,
    "tick_minor": False,
    "tick_length": 4.0,
    "tick_direction": "out",
    "layout_tight": False,
    "layout_constrained": False,
    "export_profile": "Custom",
    # Per-cell scatter: color points by local 2D density (FACS-style) instead
    # of solid per-well colors.
    "scatter_density": False,
    # Heat Map: printf-style format for the number drawn in each grid cell
    # (e.g. "%.2f", "%.1e", "%d"). Empty picks a format per metric and
    # magnitude — counts as integers, fractions to two places, and so on.
    "heatmap_value_format": "",
    # Per-cell scatter defaults to log/log (fluorescence spans decades). These
    # are scatter-specific so other plot types' linear default can't reset them.
    "scatter_x_log": True,
    "scatter_y_log": True,
}


def _to_float_or_none(value: str) -> float | None:
    s = str(value).strip()
    if not s:
        return None
    return float(s)


def apply_time_rescale(ax, rescale) -> None:
    """Print a time axis's ticks under *rescale*, leaving the data alone.

    Used by the plots whose x-axis is elapsed time (the Line tab's three panels).
    The tick *positions* stay at the values the pipeline parsed out of the
    filenames, so nothing that reads the axis — limits, picks, exports — sees a
    different number; only the text changes.

    *rescale* is a ``domain.time_rescale.TimeRescale``, carrying both the
    multiplier and the offset, so an axis cannot end up printing half of the
    user's correction. A bare number is still read as a factor with no offset,
    which is what the stamp below replays.

    The rescale is stamped on the axes as ``_aw_time_rescale`` because
    :func:`apply_export_style_prefs` runs after the renderer and calls
    ``set_xscale``, which resets an axis's locator and formatter. That pass reads
    the stamp back and re-installs, the same way ``_aw_log_plus1`` and
    ``_categorical_xaxis`` let an axes carry its own requirements through the
    shared restyle.

    An inactive rescale installs nothing: every redraw rebuilds its axes, so an
    unstamped axis is already showing the default formatter.
    """
    from review.domain.time_rescale import (
        format_scaled, is_active, as_rescale,
    )

    rs = as_rescale(rescale)
    ax._aw_time_rescale = rs
    if not is_active(rs):
        return
    from matplotlib.ticker import FuncFormatter
    ax.xaxis.set_major_formatter(
        FuncFormatter(lambda v, _pos, _r=rs: format_scaled(v, _r)))


def mark_time_rescale(*axes, rescale) -> None:
    """Name the rescale correction under a stack of categorical time panels.

    The companion to :func:`apply_time_rescale`, for the figures whose x-axis is
    *categorical* — the Bar tab and its batch-export twin, where the timepoint is
    the tick text rather than a position, so there is no formatter to carry the
    marker and no x-label in the ordinary case.

    The label goes on the bottom-most panel only: the panels are stacked over one
    shared x reading, and three copies of the same sentence is noise. Nothing is
    written while the rescale is off, so an unrescaled figure draws exactly as it
    did before this existed.

    **Called more than once per figure, it still marks exactly one panel.** The
    Bar tab's per-cell modes (violin / beeswarm / all points) reach two callers:
    ``redraw_bars`` marks the three-panel stack, then ``draw_violin`` marks the
    two panels it drew — which put a second copy on the middle panel and left the
    first on the bottom one. So each marked axes is tagged, and every call clears
    the tags it finds on the same figure before writing to whichever candidate
    sits lowest. The bottom is decided by axes position rather than by argument
    order, because the caller that knows the rescale is not always the one that
    knows how many panels the figure ended up with.

    Without it a bar reading ``t=16`` sits under a Timepoint menu reading 4 and
    beside an exported CSV reading 4, with nothing on the figure saying why.

    Lives here rather than in the bar renderer because the batch-export panel
    builds its own figure and needs it too — reaching across from
    ``features/batch_export`` into ``features/barplot`` for it would be a feature
    importing a feature.
    """
    from review.domain.time_rescale import describe

    marker = describe(rescale)
    present = [ax for ax in axes if ax is not None]
    if not marker or not present:
        return
    # Candidates: the panels this call was handed, plus any this figure already
    # carries a marker on. Clearing the old ones is what keeps a second call
    # from leaving a stale copy on a panel that is no longer the lowest.
    candidates = list(present)
    fig = getattr(present[-1], "figure", None)
    for ax in getattr(fig, "axes", ()) or ():
        if getattr(ax, "_aw_time_marker", False):
            ax.set_xlabel("")
            ax._aw_time_marker = False
            if ax not in candidates:
                candidates.append(ax)

    def _bottom(ax):
        try:
            return float(ax.get_position().y0)
        except Exception:
            return 0.0

    target = min(candidates, key=_bottom)
    target.set_xlabel(marker, fontsize=theme.PlotType.small, labelpad=4)
    target._aw_time_marker = True


#: What the Properties panel offers in its log-base field. Editable, so a base
#: this list does not name is still accepted — these are the ones worth a click.
#: In the order they are reached for rather than sorted: 10 is the default and
#: almost always the answer, 2 and 3 are the doubling and tripling series a
#: dilution plate is laid out in, and *e* is the one that is a symbol rather
#: than a number.
LOG_BASE_CHOICES = ("10", "2", "3", "e")

#: The base a log axis takes when nothing has said otherwise.
DEFAULT_LOG_BASE = 10.0


def log_base_value(text) -> float:
    """The numeric base *text* names — ``"e"``, ``"10"``, ``"2"``, ``"1.5"``.

    Falls back to :data:`DEFAULT_LOG_BASE` for anything matplotlib would refuse,
    which is every base at or below 1: ``log_1(x)`` is undefined and a negative
    base has no real logarithm, so a typo in an editable field would otherwise
    take the axis down rather than the value with it.
    """
    import math

    if isinstance(text, (int, float)) and not isinstance(text, bool):
        base = float(text)
    else:
        cleaned = str(text or "").strip().lower()
        if cleaned in ("e", "ln", "euler"):
            return math.e
        try:
            base = float(cleaned)
        except (TypeError, ValueError):
            return DEFAULT_LOG_BASE
    if not math.isfinite(base) or base <= 1.0:
        return DEFAULT_LOG_BASE
    return base


def axis_log_base(ax, which: str) -> float | None:
    """The base *ax*'s log axis is actually drawn in, or ``None`` if it is not.

    Read off the axis's own transform — ``Axis.get_transform()`` is public and a
    ``LogTransform`` carries its ``base`` — rather than off a value this module
    remembers writing. The difference matters because this module is not the
    only writer: the Distribution tab sets its scales in its renderer and
    ``ax.hist(log=True)`` sets one inside matplotlib. A remembered base goes
    stale the moment one of those runs, and a stale "the axis is already base 2"
    is the one answer that makes :func:`_already_scaled` skip the call that
    would have corrected it.
    """
    axis = ax.xaxis if which == "x" else ax.yaxis
    return getattr(axis.get_transform(), "base", None)


def _already_scaled(ax, which: str, name: str, base: float | None) -> bool:
    """Whether *ax* is already drawn in exactly the scale about to be set.

    ``set_xscale`` is not idempotent: re-setting the scale an axis already has
    still rebuilds it, and rebuilding it **replaces the locator and formatter**.
    That is why the Response tab's dose ticks — one tick per concentration the
    experimenter actually gave — came back as matplotlib's decades on the next
    restyle, and every restyle runs on every Properties edit and every theme
    flip. The renderer's ``_aw_force_xlog`` pin was written to prevent exactly
    that and could not: it decides *whether* the axis is log, and the reset
    happens inside the call that sets it either way.

    So an axis that is already in the requested scale is left alone, and a tab
    that ticked its own axis keeps its ticks.

    The base comes from :func:`axis_log_base`, which asks the axis rather than
    this module's memory; an axis whose transform carries no base is treated as
    not matching, so it is rebuilt rather than assumed.
    """
    current_name = (ax.get_xscale if which == "x" else ax.get_yscale)()
    if current_name != name:
        return False
    if base is None:
        return True
    current = axis_log_base(ax, which)
    return current is not None and abs(float(current) - float(base)) < 1e-9


def log_minor_subs(base: float) -> tuple[float, ...]:
    """Where the minor ticks go between two major ones on a log axis in *base*.

    The **standard subdivisions**: the whole multiples strictly between 1 and
    the base, which for base 10 is the familiar 2, 3, … 9 that makes a decade
    readable between its two labels. Without them a log axis is a pair of
    labelled powers with an unmarked gap, and a reader cannot tell 2 from 5.

    A base too small to have a whole multiple inside it gets its **log-space
    midpoint** instead (√base), the one subdivision evenly placed in the space
    the axis is actually drawn in. Of the bases the panel offers that is base 2
    alone: *e* looks like the same case and is not, since 2 lies strictly inside
    it and so subdivides it like any other base. Returning nothing for base 2
    would leave the base most in need of a mark between its labels with none,
    an axis that labels every doubling being the emptiest of the lot.
    """
    import math

    base = float(base)
    if not math.isfinite(base) or base <= 1.0:
        base = DEFAULT_LOG_BASE
    whole = tuple(float(n) for n in range(2, math.ceil(base)))
    return whole or (math.sqrt(base),)


def apply_log_minor_ticks(ax, which: str, base: float) -> None:
    """Put the standard subdivisions on *ax*'s log axis, unlabelled.

    Unlabelled because the subdivision is a *ruler*, not a reading: nine numbers
    per decade would crowd the axis past legibility, which is why matplotlib
    labels none of them either. What it does not do is place them for every
    base — ``minorticks_on`` finds nothing at all between powers of two — and it
    only places any when the Properties *Minor ticks* row is on, which is off by
    default. On a log axis those ticks are not decoration, so they are installed
    here, where the scale is set, rather than left to a preference about linear
    axes.

    Called on every :func:`apply_axis_log_scale`, including the calls whose
    scale-setting is skipped as a no-op: the restyle that follows every redraw
    can have cleared the locator (``minorticks_off`` installs a ``NullLocator``)
    since the last time the scale itself changed.

    **Only where the majors are the powers.** A subdivision is defined against
    the power it sits under, not against whatever tick happens to be drawn to
    its left, so on an axis whose major ticks are something else the two do not
    line up and the count between one pair of labels differs from the count
    between the next. That is a real axis: the Response tab ticks one dose per
    concentration the experimenter gave, and this function put matplotlib's
    decade subdivisions back between them after every redraw — a 0.1 / 0.3 / 1
    / 3 / 10 series read 1, 6, 1, 6 marks between its labels, and on the
    break-and-column axis those marks read as data. So an axis whose major
    locator is not a :class:`~matplotlib.ticker.LogLocator` has chosen its own
    ticks and keeps them.

    Declining is not enough on its own, because the locator installed by the
    *previous* call outlives the redraw that pinned new majors — so a
    subdivision set left over from this function is taken away again. Only that
    one: a minor locator this function did not install belongs to whoever did,
    and is left where it is.
    """
    from matplotlib.ticker import LogLocator, NullFormatter, NullLocator

    axis = ax.xaxis if which == "x" else ax.yaxis
    if not isinstance(axis.get_major_locator(), LogLocator):
        if isinstance(axis.get_minor_locator(), LogLocator):
            axis.set_minor_locator(NullLocator())
        return
    axis.set_minor_locator(LogLocator(base=float(base),
                                      subs=log_minor_subs(base)))
    axis.set_minor_formatter(NullFormatter())


def apply_axis_log_scale(ax, which: str, on: bool,
                         base: float = DEFAULT_LOG_BASE) -> None:
    """Set an axis to log scale in *base*, honouring a scatter ``_aw_log_plus1``.

    Plain ``log`` can't show 0 (it drops it). Axes tagged ``_aw_log_plus1`` (the
    per-cell scatter) instead use a ``log10(x+1)`` *display* transform via
    matplotlib ``FuncScale``: the data stays in raw units — so gates, clicks and
    exports are unaffected ("display-only, not saved") — while zeros land at the
    left edge. Ticks sit at 0 and at the powers of *base* (1, 10, 100… in the
    default base 10; 1, 2, 4, 8… in base 2), positioned by the transform, so it
    reads like a log axis in the base the user chose.

    Setting an axis to the scale it already has is a no-op rather than a rebuild
    — see :func:`_already_scaled` for what the rebuild costs. The *minor* ticks
    are re-installed either way (:func:`apply_log_minor_ticks`), because the
    restyle can have cleared them since the scale last changed.
    """
    set_scale = ax.set_xscale if which == "x" else ax.set_yscale
    if not on:
        if not _already_scaled(ax, which, "linear", None):
            set_scale("linear")
        return
    if not bool(getattr(ax, "_aw_log_plus1", False)):
        if not _already_scaled(ax, which, "log", base):
            set_scale("log", base=base)
        axis = ax.xaxis if which == "x" else ax.yaxis
        if type(axis.get_major_locator()) is LogLocator:        # the scale's own, never a renderer's chosen ticks
            axis.set_major_locator(NarrowLogLocator(base=float(base)))
            axis.set_major_formatter(NarrowLogFormatter(base=float(base)))
        apply_log_minor_ticks(ax, which, base)
        return
    import math

    import numpy as _np

    log_base = math.log(base)

    def _fwd(v):
        return _np.log1p(_np.clip(_np.asarray(v, dtype=float), 0.0, None)) / log_base

    def _inv(u):
        return _np.expm1(_np.asarray(u, dtype=float) * log_base)

    set_scale("function", functions=(_fwd, _inv))
    from matplotlib.ticker import FuncFormatter
    mpl_axis = ax.xaxis if which == "x" else ax.yaxis
    # 0, then the powers of the base up to ten million — the reach the decade
    # ticks always had; matplotlib draws only the ones inside the view. A base
    # just above 1 has thousands of powers in that reach (1,621 at 1.01), each
    # a tick the draw lays out — seconds per redraw, and unreadable — so every
    # stride-th power is kept, at most _LOG1P_MAX_POWERS of them.
    steps = int(math.floor(math.log(10_000_000) / log_base + 1e-9))
    stride = max(1, math.ceil((steps + 1) / _LOG1P_MAX_POWERS))
    powers = [0.0] + [base ** k for k in range(0, steps + 1, stride)]
    mpl_axis.set_major_locator(Log1pLocator(powers))
    mpl_axis.set_major_formatter(FuncFormatter(_log_tick_text))


def _round_ticks_across(vmin, vmax) -> list[float]:
    """Round numbers across a view too narrow to hold two powers of its log axis's base (above zero)."""
    from matplotlib.ticker import MaxNLocator

    lo, hi = sorted((float(vmin), float(vmax)))
    return [v for v in MaxNLocator(nbins=4).tick_values(lo, hi) if v > 0.0]


class NarrowLogLocator(LogLocator):
    """A log axis's ticks at the powers of its base — or, when fewer than two of them lie in the view, round
    numbers across it (``fell_back``), as :class:`Log1pLocator` does for a log(x+1) axis. Still a ``LogLocator``,
    so the subdivisions between powers (:func:`apply_log_minor_ticks`) are drawn as before."""

    fell_back = False

    def tick_values(self, vmin, vmax):
        ticks = super().tick_values(vmin, vmax)
        lo, hi = sorted((float(vmin), float(vmax)))
        self.fell_back = lo > 0.0 and sum(lo <= t <= hi for t in ticks) < 2
        return _round_ticks_across(lo, hi) if self.fell_back else ticks


class NarrowLogFormatter(LogFormatterSciNotation):
    """Powers written as matplotlib writes them; the round numbers of a :class:`NarrowLogLocator` that fell back
    written as plain numbers ("110"), since "1.1 × 10²" on every tick of a narrow axis is a sum to do per tick."""

    def __call__(self, x, pos=None):
        locator = self.axis.get_major_locator() if self.axis is not None else None
        if isinstance(locator, NarrowLogLocator) and locator.fell_back:
            return f"{x:g}"
        return super().__call__(x, pos)


class Log1pLocator(FixedLocator):
    """A log(x+1) axis's ticks: 0 and the powers of the base (``locs``) — or, when fewer than two of them lie in the
    view, round numbers across it.

    A range inside one power drew one tick: the per-cell Scatter of cells at 100–135 read "100" on each axis and
    nothing else, so no point on it could be read off. Across so narrow a range the log(x+1) transform is close to
    linear, so ticks a linear axis would choose read evenly spaced and say what the values are."""

    def tick_values(self, vmin, vmax):
        lo, hi = sorted((float(vmin), float(vmax)))
        if sum(lo <= p <= hi for p in self.locs) >= 2:
            return super().tick_values(vmin, vmax)
        return _round_ticks_across(lo, hi)

    def __call__(self):
        vmin, vmax = self.axis.get_view_interval()
        return self.tick_values(vmin, vmax)


#: The most powers of the base a log(x+1) axis is ticked at between 1 and ten
#: million (:func:`apply_axis_log_scale`). Decades give 8, base 2 gives 24.
_LOG1P_MAX_POWERS = 24


def _log_tick_text(value, _pos=None) -> str:
    """A log(x+1) axis tick: whole numbers as they are, a power of *e* to three figures."""
    v = float(value)
    return f"{v:g}" if v.is_integer() else f"{v:.3g}"


def _ensure_export_style_prefs(ctx) -> dict:
    # A8 teardown: backed by the typed ExportPrefsState slice; seeded lazily on
    # first access (None → defaults) exactly as the old loose attr was. Takes ctx.
    ep = ctx.state.export_prefs
    if ep.style_prefs is None:
        ep.style_prefs = dict(DEFAULT_EXPORT_STYLE_PREFS)
    else:
        # Backfill any missing default keys. ``view_state`` persists only the
        # non-default diff, so a restored dict (or one built from a partial saved
        # blob) can be missing default-valued keys. Every sidebar/redraw read
        # routes through here (via ``figure_prefs``), and the Properties panel
        # reads keys like ``axis_label_size`` with bracket access — a missing key
        # would raise ``KeyError`` and stop the panel from opening.
        for _k, _v in DEFAULT_EXPORT_STYLE_PREFS.items():
            ep.style_prefs.setdefault(_k, _v)
    return ep.style_prefs


# Prefs that describe a single plot's *view* (axis limits, log scaling, and the
# per-axis bucket/target bookkeeping) rather than the global publication style
# (fonts, line/marker, grid, legend …). These are inherently per-figure: a bar
# chart's y-limit or a distribution's log-y has no meaning on the scatter tab.
# They were historically kept in the one app-wide ``_export_style_prefs`` dict,
# so editing them on one tab leaked onto every other tab. They now live in a
# per-figure store (``app._export_axis_prefs[fig_key]``) overlaid on the global
# style via :class:`_FigurePrefs`.
# The subset of the axis keys that carry a *value in the plate's own units*.
# These are the ones a dataset switch has to drop (``ExportPrefsState.
# reset_for_new_dataset``): a limit typed for one plate re-applies itself on
# every redraw of the next one. A log scale and the bucket/target settings
# beside them are preferences about how to read a figure, not measurements
# from it, so they follow the user across plates.
AXIS_LIMIT_PREF_KEYS = frozenset({
    "x_lim_min", "x_lim_max", "y_lim_min", "y_lim_max",
    "c_lim_min", "c_lim_max",
})

AXIS_SCOPED_PREF_KEYS = AXIS_LIMIT_PREF_KEYS | frozenset({
    "x_log", "y_log", "x_log_base", "y_log_base",
    "axis_buckets", "axis_target",
})


def drop_bucket_limits(buckets) -> None:
    """Remove every axis limit from a mapping of per-panel buckets, in place.

    Split out from :func:`drop_axis_limits` because one caller holds the
    buckets without the entry around them: the Properties sidebar keeps
    ``self._axis_buckets`` in memory for the life of the panel and writes it
    back on the next persist, so its *Auto scale* button has to clear the
    per-panel copies there rather than in the stored preferences. Sharing the
    key list is the whole point — a second copy of it is how a panel comes to
    clear three limits out of four.
    """
    if not isinstance(buckets, dict):
        return
    for bucket in buckets.values():
        if isinstance(bucket, dict):
            for key in AXIS_LIMIT_PREF_KEYS:
                bucket.pop(key, None)


def drop_axis_limits(fig_prefs) -> None:
    """Remove every axis limit from one figure's export-axis entry, in place.

    A limit lives in two places at once. The flat keys on the entry hold the
    value for the axis the Properties sidebar is currently targeting, and
    ``axis_buckets[str(index)]`` holds one copy per panel so a multi-panel
    figure keeps a separate limit per subplot. ``apply_export_style_prefs``
    reads the bucket *first* and only falls back to the flat key, so clearing
    the flat keys alone leaves the drawn limit exactly where it was.

    Every caller that means "forget the limits the user typed" — a dataset
    switch, a fold-change change that moves the values onto another scale —
    has to clear both, which is why they share this one function rather than
    each carrying its own copy of the key list.
    """
    if not isinstance(fig_prefs, dict):
        return
    for key in AXIS_LIMIT_PREF_KEYS:
        fig_prefs.pop(key, None)
    drop_bucket_limits(fig_prefs.get("axis_buckets"))

# Mark styling is per-figure too, for the same reason but a different argument:
# the right mark size is a property of what the plot *draws*, not of the
# publication. Five aggregate points want an 8pt marker; a per-cell cloud of
# 50,000 cells wants 2pt. Sharing one value meant styling the Scatter tab's
# aggregate sub-tab restyled its per-cell sub-tab (and the line and bar plots)
# into illegibility. Every other preference is per figure now as well
# (:data:`FIGURE_SCOPED_PREF_KEYS`); the mark keys keep their own name because
# callers still ask which keys are marks.
#
# Unlike the axis keys, an unset mark key — like every non-axis key — falls back
# to the *app-wide* value before the neutral default (see :class:`_FigurePrefs`).
# That keeps a style saved before the split applying everywhere it used to, until
# the user edits a figure and gives that figure its own value.
MARK_SCOPED_PREF_KEYS = frozenset({
    "line_width", "line_style",
    "marker_size", "marker_style", "marker_edge_width",
})

#: Every preference the Properties bar sets is stored per figure: an edit restyles the plot it was made on and no
#: other. Typography, grid, legend, ticks, layout, the export profile and format were once one app-wide dict "so one
#: setting gives a whole figure set a consistent look", and that is exactly what made raising a font on one plot raise
#: it on every plot. The app-wide dict survives only as what an untouched figure reads for a key it has never been
#: given (the value saved before this change), and nothing writes it any more but a restored settings file.
FIGURE_SCOPED_PREF_KEYS = frozenset(DEFAULT_EXPORT_STYLE_PREFS) | AXIS_SCOPED_PREF_KEYS | MARK_SCOPED_PREF_KEYS

# Stable per-figure keys (survive figure recreation across sessions, unlike
# ``id(fig)``) so the per-figure axis prefs can persist. Every figure the
# registry holds under a ``_*_fig`` name belongs here —
# ``tests/test_figure_pref_keys.py`` fails on one that does not.
_FIG_PREF_KEY_MAP = (
    ("_line_fig", "line"),
    ("_bar_fig", "bar"),
    ("_scatter_fig", "scatter_cells"),
    ("_scatter_agg_fig", "scatter_agg"),
    ("_heatmap_fig", "heatmap"),
    ("_distribution_fig", "distribution"),
    ("_sp_fig", "spatial"),
    ("_nw_fig", "nanowell"),
    ("_tr_fig", "tracking"),
    ("_nw_detail_fig", "nanowell_detail"),
    ("_nw_strip_fig", "nanowell_crops"),
    ("_nw_popout_fig", "nanowell_crops_popout"),
    ("_mv_fig", "multivariate"),
    ("_stats_fig", "stats"),
    ("_response_fig", "response"),
)


def figure_pref_key(ctx, fig) -> str:
    """The store key *fig*'s prefs are kept under now: its stable key (:func:`_base_pref_key`), and the view it shows
    when it shows several (``_aw_pref_scope``, see :class:`_FigurePrefs`)."""
    return _with_scope(_base_pref_key(ctx, fig), fig)


def _base_pref_key(ctx, fig) -> str:
    """A stable identifier for *fig* used to scope its prefs.

    A8 teardown: resolves the fig through the WidgetRegistry (``ctx.widgets``),
    so it takes ``ctx``.

    The fallback is a diagnostic, not a working key. ``id(fig)`` is a memory
    address: it is stable within a session and different in the next one, so
    prefs stored under it are written to ``persistence.json`` and never match
    again — the styling silently does not come back, and the dead entry stays
    in the file for ever because nothing prunes it. Three registered figures
    (Spatial, Multivariate, Statistics) were reaching this line, and the export
    editor opens two of them, so it was the ordinary path for those tabs rather
    than an edge case. It says so now instead of returning quietly.
    """
    if fig is None:
        # ``None is None`` matches the first *unregistered* name in the map, so
        # a missing figure was handed the key belonging to whichever tab had not
        # been built yet — and returned it without tripping the warning below,
        # because the loop had "found" a match. Callers do pass None: a tab
        # whose lazy body has not been built has no ``_<name>_fig`` in the
        # registry, and ``plot_orchestrator.redraw_app`` reads the line figure
        # straight out of it. The prefs of one tab were then read and written
        # under another tab's key.
        return "fig:none"
    for attr, key in _FIG_PREF_KEY_MAP:
        if ctx.widgets.get_or_none(attr) is fig:
            return key
    _logger.warning(
        "figure_pref_key: no stable key for %r — its axis and mark prefs will "
        "not survive a reload. Add its registry name to _FIG_PREF_KEY_MAP.",
        getattr(fig, "get_label", lambda: fig)() or fig,
    )
    return f"fig:{id(fig)}"


def _ensure_axis_prefs_store(ctx) -> dict:
    # A8 teardown: backed by the typed ExportPrefsState slice (per-figure store).
    return ctx.state.export_prefs.axis_prefs


class _FigurePrefs(MutableMapping):
    """Read/write view over one figure's prefs.

    **Every key is the figure's own** (:data:`FIGURE_SCOPED_PREF_KEYS`): a write goes to the figure's entry in the
    per-figure store and never to the app-wide dict, so styling one plot cannot restyle another. What an *unset* key
    reads as differs by family:

    * axis keys (limits / log / bucket bookkeeping) fall back to the neutral default and never consult the app-wide
      dict — a limit typed on one figure is meaningless on another, so it must not be visible there;
    * every other key falls back to the app-wide value first. Nothing writes that dict any more but a restored
      settings file, so it is the style saved before preferences became per plot: it keeps applying to every figure
      the user has not restyled since, instead of silently reverting to the stock defaults.

    **A figure that shows several views keys its prefs per view.** The Nanowells page draws five views on one
    figure; a range typed on its Distribution applied to its Array map. A figure carrying ``_aw_pref_scope`` is
    stored under ``<key>:<scope>`` for each scope, resolved on every access from the figure itself, so the Properties
    panel — built once per figure and cached — follows the view on screen.

    Behaves like a plain ``dict`` for every existing call site (``[]``/``get``/``in``/``dict(...)``).

    **The dicts are looked up per access, never captured.** A view can outlive the dicts it reads: the Properties
    sidebar is built once per figure and cached for the life of the process, while loading a dataset replaces both
    stores wholesale — ``view_state.restore`` rebuilds ``axis_prefs`` as ``{str(k): dict(v)}``, and
    ``ExportPrefsState.reset_for_new_dataset`` rebuilds it without the entries that emptied. A view holding the *old*
    entry would write every edit into a dict nothing reads, and report success.

    The figure's base key is resolved once, since it is a property of the figure's place in the widget registry rather
    than of the store, and re-deriving it per access would re-scan the registry (and re-log its diagnostic) on every
    read.
    """

    __slots__ = ("_ctx", "_key", "_fig")

    def __init__(self, ctx, key: str, fig=None) -> None:
        self._ctx = ctx
        self._key = key
        self._fig = fig

    @property
    def key(self) -> str:
        """The store key this view reads and writes now: the figure's, and its view's when it shows several."""
        return _with_scope(self._key, self._fig)

    @property
    def _global(self) -> dict:
        return _ensure_export_style_prefs(self._ctx)

    @property
    def _axis(self) -> dict:
        return _ensure_axis_prefs_store(self._ctx).setdefault(self.key, {})

    def __getitem__(self, key):
        own = self._axis
        if key in own:
            return own[key]
        if key in AXIS_SCOPED_PREF_KEYS:
            return DEFAULT_EXPORT_STYLE_PREFS.get(key)
        legacy = self._global
        if key in legacy:
            return legacy[key]
        if key in DEFAULT_EXPORT_STYLE_PREFS:
            return DEFAULT_EXPORT_STYLE_PREFS[key]
        raise KeyError(key)

    def __setitem__(self, key, value) -> None:
        self._axis[key] = value

    def __delitem__(self, key) -> None:
        self._axis.pop(key, None)

    def __iter__(self):
        seen: set = set()
        for source in (DEFAULT_EXPORT_STYLE_PREFS, self._global, self._axis, AXIS_SCOPED_PREF_KEYS):
            for k in source:
                if k not in seen:
                    seen.add(k)
                    yield k

    def __len__(self) -> int:
        return sum(1 for _ in self)


def plot_style_of(ctx, key: str) -> dict:
    """The Properties style of the plot stored under *key* (``"bar"``, ``"scatter_agg"``, …), for a figure of that
    plot drawn somewhere else — a Batch Export run — as a plain dict: every preference as that plot reads it, less its
    axis ranges, log scales and per-axis buckets, which describe the plot on screen and which a batch run sets for
    itself. Styling a plot in Properties styles its batch figures; it styles no other plot's."""
    _ensure_export_style_prefs(ctx)
    view = _FigurePrefs(ctx, key)
    return {k: view[k] for k in view if k not in AXIS_SCOPED_PREF_KEYS}


def set_pref_scope(ctx, fig, scope: str) -> None:
    """Key *fig*'s Properties preferences to the view it shows now, *scope* (``""`` for its first view, which keeps
    the figure's own key and so the settings saved under it).

    For a figure that draws several views (the Nanowells page's five): each view keeps its own ranges, fonts and
    marks. When the scope changes, an open Properties panel on the figure re-reads its fields, so what it shows — and
    what its next edit writes — is the view on screen, not the one before."""
    if fig is None:
        return
    scope = scope or ""
    if getattr(fig, "_aw_pref_scope", "") == scope:
        return
    fig._aw_pref_scope = scope
    from core.safe import swallow

    for panel in list((ctx.widgets.get_or_none("_export_style_sidebars") or {}).values()):
        if getattr(panel, "_fig", None) is fig and hasattr(panel, "_resync_pref_fields"):
            with swallow("re-read the Properties panel for the view now shown"):
                panel._resync_pref_fields()


def mark_style_view(ctx, fig, view: str) -> None:
    """Stamp on *fig* the view it shows now, *view*, for the Properties controls offered on it.

    A figure that draws several views on one canvas declares which Properties facets each view lacks
    (``review/domain/style_facets.FigureFacets.views``). Its renderer calls this whenever it draws, and an open
    Properties panel on the figure re-gates when the view changes: the controls of a facet the new view does not draw
    are hidden — kept, with their values, for when a view that draws it returns.

    Separate from :func:`set_pref_scope`, which keys the settings to the view: "which settings this view keeps" and
    "which controls this view offers" are different claims, and a figure may make one without the other."""
    if fig is None:
        return
    view = view or ""
    if getattr(fig, "_aw_style_view", "") == view:
        return
    fig._aw_style_view = view
    regate_properties(ctx, fig)


def regate_properties(ctx, fig) -> None:
    """Have every Properties panel bound to *fig* re-decide which of its controls the figure, as drawn now, can use.

    Called when the view changes (:func:`mark_style_view`) and at the end of
    every restyle (:func:`apply_export_style_to_current`), because some of what
    decides it is only known once the figure is drawn — whether it carries a
    legend at all, which panels it has to target. Visibility only, and cheap.
    """
    from core.safe import swallow

    # getattr: written for a caller that passes no context, or a partial one.
    widgets = getattr(ctx, "widgets", None)
    if widgets is None:
        return
    for panel in list((widgets.get_or_none("_export_style_sidebars") or {}).values()):
        if getattr(panel, "_fig", None) is fig and hasattr(panel, "_apply_facets"):
            with swallow("show the Properties controls the figure can use"):
                panel._apply_facets()


def _with_scope(key: str, fig) -> str:
    """*key* for the view *fig* shows now: ``<key>:<scope>`` when the figure carries a non-empty ``_aw_pref_scope``."""
    scope = getattr(fig, "_aw_pref_scope", "") if fig is not None else ""
    return f"{key}:{scope}" if isinstance(scope, str) and scope else key


def figure_prefs(ctx, fig):
    """A :class:`_FigurePrefs` view for *fig*: every Properties preference of that figure (and of the view it shows,
    for a figure that shows several), an unset one reading the app-wide value saved before preferences became per
    plot. A8 teardown: takes ``ctx``."""
    # Seed both stores now — a caller that only ever reads must still find the
    # global defaults filled in — but hand the view the *key*, not the dicts it
    # currently resolves to. See :class:`_FigurePrefs` for what capturing them
    # costs a panel that outlives a dataset load.
    _ensure_export_style_prefs(ctx)
    key = _base_pref_key(ctx, fig)
    _ensure_axis_prefs_store(ctx).setdefault(_with_scope(key, fig), {})
    return _FigurePrefs(ctx, key, fig)


def figure_pref_is_set(ctx, fig, key: str) -> bool:
    """Whether *key* has actually been chosen for *fig*, rather than defaulted.

    :func:`figure_prefs` deliberately reads an unset axis key as its neutral
    default, which is right for drawing — but it makes "the user turned this
    off" and "the user never touched it" identical, and a caller whose default
    is *not* the neutral one cannot tell them apart. §7's rule about undefined
    versus computed, applied to a preference.

    The Response tab is the caller: its x axis defaults to logarithmic when the
    doses span two decades, so it has to ask the data on an untouched toggle and
    obey the user on a set one. Reading ``False`` for both would mean the toggle
    could never be honoured in the off position.
    """
    store = _ensure_axis_prefs_store(ctx)
    return key in (store.get(figure_pref_key(ctx, fig)) or {})


def axis_scoped_value(prefs, idx, key, default=None):
    """Per-axis value for a Properties "Axis #" style key, for callers *outside*
    :func:`apply_export_style_prefs` (the bar plot's y-limit read).

    *prefs* is a :func:`figure_prefs` view — it carries the per-figure
    ``axis_buckets`` — so the panel's own bucket entry (axis ``idx``, 1-based)
    wins, else the shared global value. Same rule the function uses internally."""
    buckets = prefs.get("axis_buckets") or {}
    v = (buckets.get(str(idx)) or {}).get(key)
    if v in (None, ""):
        v = prefs.get(key, default)
    return v


def limits_a_log_axis_can_take(scale: str, lo, hi):
    """*(lo, hi, dropped)* — a typed range with the bounds a log axis refuses.

    ``log(0)`` is ``-inf`` and a negative number has no logarithm, so a
    non-positive bound is not a limit a log axis can be given. matplotlib says
    so **only when the axis is already logarithmic**, and that asymmetry is the
    whole defect: ``ax.clear()`` leaves the axis linear at the top of every
    redraw, so the pass sets the limit first (accepted, no warning) and the
    scale second, and the ``0`` survives into an axis it means nothing on. The
    figure then spans ``-inf``, every real point collapses into the top sliver,
    and it reads as "the traces are crushed to the top". Re-typing the identical
    numbers fixes it because *that* path meets an axis that is already log,
    where matplotlib refuses the bound and autoscales a usable floor — which is
    exactly the shape of a bug that looks like the control not working.

    A **fraction** axis makes it the obvious thing to type: the quantity is
    bounded 0 to 1, so ``0`` is the honest floor, and it is precisely the one
    number a log axis cannot show.

    *dropped* names the bounds that were refused, so the caller can say so.
    Silently substituting a floor would be the substitution §7 forbids: the
    number stays in the Properties field, the plot is drawn to a different
    range, and nothing distinguishes that from the setting having worked.
    """
    if scale != "log":
        return lo, hi, ()
    dropped = tuple(name for name, v in (("min", lo), ("max", hi))
                    if v is not None and float(v) <= 0.0)
    return (None if lo is not None and float(lo) <= 0.0 else lo,
            None if hi is not None and float(hi) <= 0.0 else hi,
            dropped)


def _apply_limits_for_scale(ax, which: str, lo, hi) -> None:
    """Apply *lo*/*hi* to one axis, minus whatever its scale cannot take."""
    scale = ax.get_xscale() if which == "x" else ax.get_yscale()
    lo, hi, dropped = limits_a_log_axis_can_take(scale, lo, hi)
    if dropped:
        _logger.warning(
            "export style: the %s %s typed for this figure %s not a limit a "
            "logarithmic axis can take — log(0) is undefined and a negative "
            "number has no logarithm — so that bound is left to autoscale. "
            "Set a small positive floor, or turn the %s log scale off.",
            which, " and ".join(dropped),
            "are" if len(dropped) > 1 else "is", which)
    if lo is None and hi is None:
        return
    current = ax.get_xlim() if which == "x" else ax.get_ylim()
    _apply_axis_limits(lo if lo is not None else current[0],
                       hi if hi is not None else current[1],
                       setter=ax.set_xlim if which == "x" else ax.set_ylim)


def _hold_typed_limits(ax, xlo, xhi, ylo, yhi) -> None:
    """Re-assert a limit the user typed, and say so when it had been lost.

    **A typed limit is the last word about the view.** It is applied early in
    the pass because the steps after it want a settled range to lay ticks and a
    legend out against — but every one of those steps is a chance to lose it,
    and matplotlib re-autoscales on a good many of them (a scale change, an
    artist added, an axes cleared under a stale reference). The failure is
    silent by construction: the number the user typed is still in the field and
    still in the store, and the plot is simply drawn somewhere else, which reads
    as the setting not working rather than as the setting being discarded.

    So the limit is applied again at the end of the pass, and a mismatch is
    **logged rather than quietly corrected**. §7 of ``CLAUDE.md``: degraded
    output must not be indistinguishable from good output — if something in
    between is undoing a user's axis limits, that is a defect with a cause, and
    a silent re-application would hide it for the next person as effectively as
    it hides it now. The log line names the axis and both numbers, so a report
    of "my limits keep coming back wrong" has something to read.
    """
    for which, raw_lo, raw_hi in (("x", xlo, xhi), ("y", ylo, yhi)):
        scale = ax.get_xscale() if which == "x" else ax.get_yscale()
        # Silently here: the bound was already reported when it was applied,
        # and this runs on every redraw.
        lo, hi, _dropped = limits_a_log_axis_can_take(scale, raw_lo, raw_hi)
        if lo is None and hi is None:
            continue
        current = ax.get_xlim() if which == "x" else ax.get_ylim()
        want = (lo if lo is not None else current[0],
                hi if hi is not None else current[1])
        if all(abs(float(a) - float(b)) <= abs(float(b)) * 1e-9
               for a, b in zip(current, want)):
            continue
        _logger.warning(
            "export style: the %s limits set on this figure were %s after the "
            "style pass but the user asked for %s — re-applying. Something "
            "between the two is autoscaling over a typed limit.",
            which, tuple(round(v, 6) for v in current),
            tuple(round(v, 6) for v in want))
        _apply_axis_limits(want[0], want[1],
                           setter=ax.set_xlim if which == "x" else ax.set_ylim)


def _apply_axis_limits(lo, hi, *, setter) -> None:
    """Apply a user-entered axis-limit override, nudging apart an equal
    lo/hi so matplotlib doesn't emit "identical low and high ylims" and
    silently expand on its own terms. A typed override that matches on both
    fields is a normal thing to do (e.g. locking an axis to a single value)
    so expand around it symmetrically rather than let matplotlib's own
    asymmetric auto-expansion decide.
    """
    if lo is not None and hi is not None and lo == hi:
        eps = abs(lo) * 1e-3 or 1e-3
        lo, hi = lo - eps, hi + eps
    setter(lo, hi)


class _AxisPrefs:
    """How one figure's prefs resolve for each of its axes.

    Per-axis font sizes: an "Axis #" selection scopes tick / axis-label / title
    sizes to that one panel (stored in that panel's ``axis_buckets`` entry by
    the properties editor), falling back to the shared global size for panels
    with no override. This is why editing a size no longer changes every panel
    of a multi-panel figure (multivariate / spatial). Callers that pass a plain
    dict without ``axis_buckets`` just get the global size everywhere.
    """

    def __init__(self, prefs: dict) -> None:
        self.prefs = prefs
        self.buckets = prefs.get("axis_buckets") or {}
        axis_target = str(prefs.get("axis_target", "All"))
        self.target_idx = None if axis_target == "All" else int(axis_target)

    def targets(self, idx: int) -> bool:
        """Whether the flat (un-bucketed) axis prefs apply to panel *idx*."""
        return self.target_idx is None or idx == self.target_idx

    def style(self, idx: int, key: str, default):
        # Per-axis value for a control grouped under the Properties "Axis #"
        # selector (tick rotation / tick length / direction / visibility / group
        # label size): the panel's own bucket entry wins, else the shared global
        # value. So an "Axis #" edit scopes these to one panel — the same
        # global-baseline-plus-bucket model the font sizes use — instead of the
        # old flat read that pushed one value onto every axis.
        v = (self.buckets.get(str(idx)) or {}).get(key)
        if v in (None, ""):
            v = self.prefs.get(key, default)
        return v

    def font_size(self, idx: int, key: str, default) -> int:
        return int(float(self.style(idx, key, default)))

    def limit(self, idx: int, key: str) -> float | None:
        # Per-axis limit: a panel's own bucket entry wins so every subplot of a
        # multi-panel figure (e.g. the bar Value/Fraction/Events stack) keeps its
        # own x/y limits set via the "Axis #" picker. Fall back to the flat pref
        # only for the targeted axis (or an "All"/single-panel target, and the
        # plain-dict batch-export callers with no buckets), which preserves the
        # prior single-axis behaviour when no bucket entry exists.
        raw = (self.buckets.get(str(idx)) or {}).get(key)
        if raw not in (None, ""):
            return _to_float_or_none(raw)
        if self.targets(idx):
            return _to_float_or_none(self.prefs.get(key, ""))
        return None


class _MarkPrefs:
    """The line and marker preferences.

    The numeric ones are read when an artist needs them rather than up front,
    so a figure with nothing to restyle never parses them. That is how the line
    loop has always read them; the marker-collection pass used to parse
    ``marker_size`` and ``marker_edge_width`` once per axis before its loop, so
    an unparsable value there raised even on an axis with no collection to
    restyle, and now it does not.
    """

    def __init__(self, prefs: dict) -> None:
        self._prefs = prefs
        self.line_style = str(prefs.get("line_style", "-"))
        marker_style = str(prefs.get("marker_style", "o"))
        # Open / hollow markers piggyback on the existing matplotlib token
        # via an ``_open`` suffix so the combo stays a single dropdown.
        self.marker_open = marker_style.endswith("_open")
        if self.marker_open:
            marker_style = marker_style[: -len("_open")] or "o"
        self.marker_style = marker_style

    @property
    def line_width(self) -> float:
        return float(self._prefs.get("line_width", DEFAULT_LINE_WIDTH))

    @property
    def marker_size(self) -> float:
        return float(self._prefs.get("marker_size", 5.0))

    @property
    def marker_edge_width(self) -> float:
        return float(self._prefs.get("marker_edge_width", 0.8))

    @property
    def restyles_markers(self) -> bool:
        return bool(self.marker_style) and self.marker_style != "keep"


def apply_export_style_prefs(fig, prefs: dict) -> None:
    """Apply the Properties sidebar's prefs to every axes of *fig*.

    The coordinator: each pass below owns one family of preferences and runs in
    the order the families depend on each other — typography first (a colour
    bar takes that and nothing else), then marks, grid, scale before limits,
    ticks after the scale, legends after the marks they copy, and the typed
    limits re-asserted last.
    """
    # The pin is the renderer's placement, never a fit's: a margin ``figure_fit`` widened for the size the figure was
    # last drawn at is given back first. The Heat Map's hidden canvas was drawn once at Qt's unlaid 74 x 244 px, its
    # left margin widened to 0.48 for the row letters, and the first style pass pinned the grid there — so on every
    # phone the 8 x 12 plate was drawn 71 px wide, whatever the figure's size became. Given back on every pass, not
    # only the first: the pin puts the axes back but not the subplot parameters, and the next draw widened from the
    # widened value, so a card whose labels needed room crept right by that much on every redraw.
    figure_fit.give_back_margins(fig)
    for ax in fig.axes:
        if not hasattr(ax, "_fixed_axes_position"):
            ax._fixed_axes_position = ax.get_position().frozen()

    fig.patch.set_alpha(1.0)
    axis_prefs = _AxisPrefs(prefs)
    marks = _MarkPrefs(prefs)

    for idx, ax in enumerate(fig.axes, start=1):
        # A figure laid out around its own measured text, and made of images (the side views, :data:`OWN_STYLE_ATTR`): the pass
        # leaves it whole. Its tick labels sized from the Properties type grew past the margin measured for them, and the grid
        # pass drew dashed lines across every strip of every Batch Export file.
        if bool(getattr(ax, OWN_STYLE_ATTR, False)):
            continue
        title_fg = _style_axis_typography(ax, idx, axis_prefs)

        # A colour bar is a legend for the plot's norm, not a plot axis of its
        # own: its scale, limits, ticks and the mesh that fills it all belong to
        # the mappable that created it. ``fig.axes`` includes it all the same, so
        # everything below here has to leave it alone — the axis pass reset a
        # LogNorm colour bar to a linear scale, discarding the log locator and
        # formatter matplotlib had installed, and the grid and mark-styling passes
        # drew gridlines and marker edges over the bar. Typography and colours are
        # applied above, so the colour bar still tracks the plot theme.
        if bool(getattr(ax, "_aw_colorbar", False)):
            continue
        # An image panel (``_aw_image_panel``) is the same case for a different
        # reason: its limits are the image's own extent, and a range, log scale,
        # grid or tick choice typed for the figure's plot means nothing on it. The
        # Nanowells page draws its enlarged crops on the page's own figure, so
        # the card's typed y range (0 to 10 on a count plot) cut every crop to a
        # ten-row strip until these were left alone.
        if bool(getattr(ax, "_aw_image_panel", False)):
            continue

        _style_x_tick_angle(ax, int(axis_prefs.style(idx, "x_tick_angle", 0)))
        _style_lines(ax, marks)
        _style_marker_collections(ax, marks)
        _apply_grid(ax, prefs)
        typed_limits = _apply_scales_and_limits(ax, idx, axis_prefs)
        _apply_tick_prefs(ax, idx, axis_prefs)
        _apply_legend_prefs(ax, prefs, title_fg)

        fixed_pos = getattr(ax, "_fixed_axes_position", None)
        if fixed_pos is not None:
            ax.set_position(fixed_pos)

        _hold_typed_limits(ax, *typed_limits)

    _apply_figure_legend_prefs(fig, prefs)
    _apply_colour_limits(fig, prefs)
    _apply_layout_engine(fig, prefs)
    _fit_ticks(fig)


def figure_draws_a_legend(fig) -> bool:
    """Whether *fig* carries any legend — on an axes, added as an artist, or on the figure — shown or not.

    "Shown or not" is the point: Show legend off hides the legend but leaves the
    artist, so the Legend controls stay reachable to turn it back on.
    """
    if list(getattr(fig, "legends", ()) or ()):
        return True
    return any(legends_on(ax) for ax in getattr(fig, "axes", ()))


def _apply_figure_legend_prefs(fig, prefs: dict) -> None:
    """Show legend and Font size for the keys drawn on the figure itself (``fig.legend``), as for an axes legend.

    The Nanowells page draws its Distribution, QC and composite keys that way,
    and ``legends_on`` reads an axes' children only, so the Legend controls did
    nothing to them. Position and colour stay the renderer's: a figure key is
    placed against the whole page, and its ink follows the card theme.

    The size is *relative to the renderer's own*. A figure key is drawn at the
    size its page laid its panels out around (the Nanowells keys at 7 pt, the
    room above the panels reserved for that many rows), and it has no axes whose
    ``_type_scale`` could shrink the preference to fit, so setting the
    preference's 12 pt outright made a 16-entry key half again wider than its
    figure. Each text's size is remembered the first time this pass meets it
    (``_aw_base_pt``) and scaled by the preference over its default: the
    default leaves the key as drawn, and raising the preference raises the key,
    title and entries together.
    """
    show_leg = bool(prefs.get("legend_show", True))
    default = float(DEFAULT_EXPORT_STYLE_PREFS["legend_font_size"])
    factor = float(prefs.get("legend_font_size", default)) / default
    for leg in list(getattr(fig, "legends", ()) or ()):
        leg.set_visible(show_leg)
        title = leg.get_title()
        texts = [*leg.get_texts(), *([title] if title is not None and title.get_text() else [])]
        for txt in texts:
            base = getattr(txt, "_aw_base_pt", None)
            if base is None:
                base = txt._aw_base_pt = float(txt.get_fontsize())
            txt.set_fontsize(base * factor)


def colour_mapped(fig) -> list:
    """Every artist of *fig* whose colours come from a colour scale the reader is shown — an image or a collection
    with a colour bar — and whose range its renderer has not claimed (``_aw_owns_clim``: the Heat Map, whose
    Display ▾ sets its own)."""
    out = []
    for ax in fig.axes:
        if getattr(ax, "_aw_colorbar", False):
            continue
        for artist in (*getattr(ax, "images", ()), *getattr(ax, "collections", ())):
            if getattr(artist, "colorbar", None) is None or getattr(artist, "_aw_owns_clim", False):
                continue
            if artist.get_array() is None:
                continue
            out.append(artist)
    return out


def _apply_colour_limits(fig, prefs) -> None:
    """Properties → Limits & scale → Colour limits: the range of every colour-mapped plot on *fig*
    (:func:`colour_mapped`), like MATLAB's ``clim``. A blank end keeps the range the plot chose itself, remembered
    on the artist the first time this pass meets it so that blanking a typed end gives the plot's own back without
    a redraw. A pair that is no range (low at or above high), or a non-positive low on a log colour scale, is left
    as the plot drew it. Its colour bar follows the mappable."""
    from matplotlib.colors import LogNorm

    def typed(key: str) -> float | None:
        try:
            value = _to_float_or_none(prefs.get(key, ""))
        except ValueError:
            return None                          # half-typed text ("1e", "-") is no limit yet
        return value if value is not None and math.isfinite(value) else None

    lo, hi = typed("c_lim_min"), typed("c_lim_max")
    for artist in colour_mapped(fig):
        auto = getattr(artist, "_aw_auto_clim", None)
        if auto is None:
            auto = artist.get_clim()
            artist._aw_auto_clim = auto
        want_lo = auto[0] if lo is None else lo
        want_hi = auto[1] if hi is None else hi
        if want_lo is None or want_hi is None or not want_lo < want_hi:
            want_lo, want_hi = auto
        if isinstance(artist.norm, LogNorm) and want_lo is not None and want_lo <= 0:
            want_lo = auto[0]
        if (want_lo, want_hi) != tuple(artist.get_clim()):
            artist.set_clim(want_lo, want_hi)


def _type_scale(ax) -> float:
    """The factor *ax* asks its Properties font sizes to be drawn at (``_aw_type_scale``), 1 when it asks none."""
    try:
        scale = float(getattr(ax, "_aw_type_scale", 1.0))
    except (TypeError, ValueError):
        return 1.0
    return scale if math.isfinite(scale) and scale > 0 else 1.0


#: Attribute a group label carries (:func:`mark_group_label`): its size relative
#: to the Properties "Group label size", in points.
GROUP_LABEL_ATTR = "_aw_group_label_offset"
#: Attribute an axes carries when group-label rows sit above it (:func:`mark_group_header_rows`).
GROUP_HEADER_ROWS_ATTR = "_aw_group_header_rows"
#: Attribute a header label carries when it sits a row above another (:func:`mark_group_label`).
GROUP_LABEL_LIFT_ATTR = "_aw_group_label_lifted"
#: The air under each row of group labels, in points: a row is its text's size plus this.
GROUP_ROW_GAP_PT = 4
#: A title's pad with nothing between it and its axes (``apply_ax_style``'s).
_PLAIN_TITLE_PAD_PT = 6


def mark_group_label(text, *, offset: float = 0.0, lifted: bool = False):
    """Have the style pass size *text* as a group label: Group label size plus *offset* points.

    The bar plot's group labels — the sample under each block of timepoint
    bars, the bands and sub-bands above each panel — were sized once by their
    renderer (or not read the setting at all), and a Properties edit only
    re-runs the style pass, so changing Group label size changed nothing on
    screen. Marked, they are sized wherever the pass runs: on every edit, at
    the end of every redraw, and on export. *lifted* says the label sits one
    sub-band row above its panel's other headers, so its offset follows that
    row's height.
    """
    setattr(text, GROUP_LABEL_ATTR, float(offset))
    if lifted:
        setattr(text, GROUP_LABEL_LIFT_ATTR, True)
    return text


def mark_group_header_rows(ax, rows: int) -> None:
    """Record that *rows* rows of group labels sit between *ax* and its title,
    so the style pass pads the title by their height at the size it gives them."""
    setattr(ax, GROUP_HEADER_ROWS_ATTR, int(rows))


def group_header_pad(rows: int, size: float = 8.0) -> float:
    """A panel title's pad, in points, clearing *rows* rows of group labels at *size*."""
    return _PLAIN_TITLE_PAD_PT + int(rows) * (float(size) + GROUP_ROW_GAP_PT) if rows else _PLAIN_TITLE_PAD_PT


def _style_group_labels(ax, idx: int, axis_prefs: _AxisPrefs, scale: float) -> None:
    """Size *ax*'s marked group labels from its Group label size, and clear their rows."""
    marked = [t for t in getattr(ax, "texts", ()) if getattr(t, GROUP_LABEL_ATTR, None) is not None]
    rows = int(getattr(ax, GROUP_HEADER_ROWS_ATTR, 0) or 0)
    if not marked and not rows:
        return
    size = float(axis_prefs.style(idx, "group_label_size", 8)) * scale
    sub_row = None
    for text in marked:
        drawn = max(1.0, size + getattr(text, GROUP_LABEL_ATTR))
        text.set_fontsize(drawn)
        if not getattr(text, GROUP_LABEL_LIFT_ATTR, False):
            sub_row = drawn if sub_row is None else max(sub_row, drawn)
    for text in marked:
        if getattr(text, GROUP_LABEL_LIFT_ATTR, False) and sub_row is not None:
            text.xyann = (text.xyann[0], sub_row + GROUP_ROW_GAP_PT)
    if rows:
        ax._set_title_offset_trans(group_header_pad(rows, size))


def _style_axis_typography(ax, idx: int, axis_prefs: _AxisPrefs) -> str:
    """Sizes, colours and font family of the axis text; returns the title ink,
    which the legend pass uses for its own text."""
    # ``_aw_type_scale`` scales the chosen sizes for one axes: the defaults are sized for one plot filling its
    # card, and a panel of a small-multiples figure (the Nanowells page's grid of wells, its colour bar, its crop
    # captions) drew its 18 pt ticks larger than the panel's own title and ran them into each other. Scaling
    # rather than replacing keeps the Properties sizes working there: raising one raises every panel with it.
    # On screen the sizes are drawn at :data:`SCREEN_TYPE_SHARE` of themselves, or the panel's own share if smaller;
    # both sets are recorded so a switch of theme with no redraw (a capture) moves between them.
    scale = _type_scale(ax)
    chosen = (axis_prefs.font_size(idx, "title_size", 14), axis_prefs.font_size(idx, "axis_label_size", 12),
              axis_prefs.font_size(idx, "tick_label_size", 10))
    by_mode = {"publication": tuple(size * scale for size in chosen),
               "screen": tuple(size * min(scale, SCREEN_TYPE_SHARE) for size in chosen)}
    setattr(ax, MODE_TYPE_ATTR, by_mode)
    title_sz, label_sz, tick_sz = by_mode[plot_mode(ax)]
    # Theme-aware chrome: this function used to hardcode "black" everywhere
    # (publication-ink), which was correct on export but overrode the
    # PlotCard's screen-theme styling whenever it was called from a redraw.
    _bg, title_fg, muted_fg, _grid, _spine = tokens_for(ax)
    ax.patch.set_alpha(1.0)
    ax.xaxis.label.set_color(muted_fg)
    ax.yaxis.label.set_color(muted_fg)
    ax.xaxis.label.set_fontsize(label_sz)
    ax.yaxis.label.set_fontsize(label_sz)
    ax.tick_params(axis="x", labelsize=tick_sz, colors=muted_fg)
    ax.tick_params(axis="y", labelsize=tick_sz, colors=muted_fg)
    ax.title.set_fontsize(title_sz)
    ax.title.set_color(title_fg)

    fam = plot_font_stack()
    for tick in [*ax.get_xticklabels(), *ax.get_yticklabels()]:
        tick.set_color(muted_fg)
        tick.set_fontfamily(fam)
        tick.set_fontsize(tick_sz)
    # Tick labels a renderer gave a colour of their own for each theme (a group's name under its column) keep it.
    from widgets.plot_card import paired_ticklabel_colours

    for axis, colour in paired_ticklabel_colours(
            ax, "publication" if str(_bg).lower() == theme.CPub.bg.lower() else "screen").items():
        ax.tick_params(axis=axis, labelcolor=colour)

    ax.xaxis.label.set_fontfamily(fam)
    ax.yaxis.label.set_fontfamily(fam)
    ax.title.set_fontfamily(fam)
    _style_group_labels(ax, idx, axis_prefs, scale)
    return title_fg


def own_xtick_angle(ax, rotation: float, ha: str = "right", rotation_mode: str = "default") -> None:
    """Record on *ax* the x tick-label angle its renderer chose, so the style pass keeps it while X tick angle is 0.

    A renderer that angles its labels for a reason — the bar plot past eight
    bars, the heat map's column labels above the grid, a violin's long group
    names, a correlation matrix — calls this beside ``set_xticklabels``, on
    every draw, with what it drew. The style pass's X tick angle then means
    "the plot's own angle" at its default of 0 and the typed angle otherwise;
    without the record, the default flattened every one of them on every
    redraw, and the heat map's labels were re-anchored into the cells.
    """
    ax._aw_own_xtick_angle = (float(rotation), str(ha), str(rotation_mode))


def _style_x_tick_angle(ax, angle: int) -> None:
    # Keep horizontal alignment in step with the applied angle: a
    # horizontal label (0°) reads centered under its bar/tick, while an
    # angled label anchors its right edge at the tick (the conventional
    # slanted look). Without this the bar renderer's ``ha="right"`` (drawn
    # alongside its own 45° rotation) survives even after this pass flattens
    # the rotation back to 0°, leaving labels right-aligned under their bar.
    # Labels drawn *above* the axes (the heat map's columns) slant the other
    # way: their left edge is anchored at the tick, so a right-anchored slant
    # would run down into the plot it labels.
    own = getattr(ax, "_aw_own_xtick_angle", None)
    # A typed angle is the user's: ``tick_fit`` may shrink labels that collide
    # at it, but must not stand them on end, which overrode every typed angle
    # on a crowded axis with 90°. A typed 0° cannot be told from the default
    # here: ``x_tick_angle`` is a global preference whose missing value is
    # filled with 0, and 0 also means "the plot's own angle". Keeping typed
    # flat labels flat needs an explicit "Auto" setting on the Properties
    # stepper and a migration of saved zeros, so it is left as a known gap
    # (declined in the review of the PRs merged 2026-11-07 – 11-14).
    ax.xaxis._aw_angle_typed = angle != 0
    if angle == 0 and own is not None:
        rotation, ha, mode = own
    else:
        on_top = angle != 0 and ax.xaxis.get_ticks_position() == "top"
        rotation = angle
        ha = "center" if angle == 0 else ("left" if on_top else "right")
        mode = "default" if angle == 0 else "anchor" if on_top else "default"
    for tick in ax.get_xticklabels():
        tick.set_rotation(rotation)
        tick.set_horizontalalignment(ha)
        tick.set_rotation_mode(mode)


def _error_bar_cap_ids(ax) -> set:
    # Error-bar caps live in ``ax.lines`` too — overriding their marker /
    # linestyle replaces the tick at the top / bottom of each bar with
    # the user's data-marker pick, which looks like the error bar is
    # broken. Collect their ids so the line pass skips them.
    cap_ids: set = set()
    for container in getattr(ax, "containers", []) or []:
        cap_lines = getattr(container, "caplines", None)
        if cap_lines is None:
            children = getattr(container, "lines", None)
            if isinstance(children, tuple) and len(children) >= 2:
                cap_lines = children[1]
        for cap in (cap_lines or ()):
            cap_ids.add(id(cap))
    return cap_ids


def is_annotation_line(ax, ln) -> bool:
    """Whether *ln* is drawn on *ax* as an annotation rather than as data.

    Two kinds. A line the renderer tagged ``_aw_no_style_override`` — a
    significance bracket, a mean tick, the bar plot's "not computed" cap. And
    any line not drawn in data coordinates: ``axhline`` / ``axvline`` and
    lines placed in axes coordinates are reference marks by construction (a
    threshold, a no-change level, a band divider, an axis break), and the
    transform says so without a tag, so a reference line added later is
    covered by being drawn the way reference lines are drawn. Neither takes
    the Lines & markers prefs: a dashed threshold restyled solid with a dot at
    each end reads as a data series, and Line style "None" erased them all.
    """
    if getattr(ln, "_aw_no_style_override", False):
        return True
    return ln.get_transform() is not ax.transData


def _style_lines(ax, marks: _MarkPrefs) -> None:
    cap_ids = _error_bar_cap_ids(ax)
    for ln in ax.lines:
        if is_annotation_line(ax, ln):
            continue
        if id(ln) in cap_ids:
            # Error-bar cap markers have their own intrinsic capsize-
            # based sizing + a default "_" / "|" marker that signals
            # the cap. Touching their markersize / markeredgewidth /
            # marker / linestyle either makes the caps look like
            # data points or stamps the user's data-marker onto the
            # caps — both read as "error bars suddenly appeared".
            continue
        _style_one_line(ln, marks)


def _drawn_without_marker(ln) -> bool:
    """Whether the renderer drew *ln* with no marker — read once, the first time the style pass meets the line.

    A curve drawn without markers (a KDE over 200 grid points, a CDF step over
    every cell, a fitted dose-response, a violin outline) is a curve: stamping
    the Marker style on it put a dot on every point and turned it into a bead
    chain. Recorded on the line rather than re-read each pass, because the pass
    itself changes the marker: after Marker style "None" every line reads as
    marker-less, and re-reading would leave a later "Circle" unable to bring the
    markers of a real series back without a redraw.
    """
    seen = getattr(ln, "_aw_drawn_without_marker", None)
    if seen is None:
        seen = ln.get_marker() in (None, "None", "none", "", " ")
        ln._aw_drawn_without_marker = seen
    return bool(seen)


def _style_one_line(ln, marks: _MarkPrefs) -> None:
    curve = _drawn_without_marker(ln)
    # ``_aw_line_weight``: a line of a hierarchy of widths (a single track, a well's mean, a group's mean) is given
    # the preference in proportion to its weight, ``1.0`` being the width the preference has by default, so
    # Line width scales the hierarchy and does not flatten it into one width.
    ln.set_linewidth(marks.line_width * getattr(ln, "_aw_line_weight", 1.0))
    ln.set_markersize(marks.marker_size)
    ln.set_markeredgewidth(marks.marker_edge_width)
    # ``"keep"`` lets a tab opt out of overriding the renderer's own
    # marker / linestyle pick (e.g. distinct markers per replicate).
    # Lines the renderer drew as markers-only (linestyle='None' +
    # a marker — the scatter / aggregate pattern) keep their no-
    # connecting-line behaviour; overriding it to "-" stamped
    # diagonal lines that read as spurious error bars.
    cur_ls = ln.get_linestyle()
    cur_mk = ln.get_marker()
    scatter_only = (
        getattr(ln, "_scatter_only_artist", False)
        or (
            cur_ls in ("None", "none", "", " ") and
            cur_mk not in ("None", "none", "", None)
        )
    )
    # ``_aw_linestyle_is_data``: the Line tab's grey mode encodes a
    # trace in its dash pattern, alongside the marker shape and face
    # below. Stamping one pref pattern over every trace collapses that
    # third cue on every redraw while the legend goes on showing four
    # different dashes.
    line_style = marks.line_style
    if (line_style and line_style != "keep" and not scatter_only
            and not getattr(ln, "_aw_linestyle_is_data", False)):
        ln.set_linestyle(line_style if line_style != "none" else "None")
    if not marks.restyles_markers or curve:
        return
    # ``_aw_marker_is_data``: renderers that encode a variable in the
    # marker *shape* opt out of the shape override while still
    # honouring size / open-vs-filled. The aggregate scatter gives
    # each well its own shape and draws a legend keyed on those
    # shapes — stamping one pref shape over every point collapsed
    # them all onto the first well's marker while the legend went on
    # advertising five different ones.
    if not getattr(ln, "_aw_marker_is_data", False):
        marker_style = marks.marker_style
        ln.set_marker(marker_style if marker_style != "none" else "None")
    # Force both edge and face explicitly. Some renderers
    # (e.g. scatter cells) construct the line with
    # ``markeredgecolor='none'`` for a clean filled-only
    # look — that meant "open circle" set face='none' but
    # the existing edge was 'none' too, producing a fully
    # invisible marker. Pin the edge to the line colour in
    # both modes so the ring is always visible.
    #
    # ``_aw_marker_face_is_data`` is the face's twin of the shape
    # opt-out above, and it is a separate flag because the two are
    # separate claims: the aggregate scatter encodes a well in the
    # *shape* and is happy for the user to make every point hollow,
    # while the Line tab's grey mode encodes a trace in the shape
    # **and** the fill — half its cycle is the same six shapes
    # open. Re-pinning the face here turned every open marker
    # filled on the next redraw, which is every redraw, so six of
    # the twelve traces stopped being distinguishable while the
    # legend went on advertising them.
    if getattr(ln, "_aw_marker_face_is_data", False):
        return
    ln_colour = ln.get_color()
    if marks.marker_open:
        ln.set_markerfacecolor("none")
        ln.set_markeredgecolor(ln_colour)
    else:
        ln.set_markerfacecolor(ln_colour)
        ln.set_markeredgecolor(ln_colour)


def _style_marker_collections(ax, marks: _MarkPrefs) -> None:
    # ``ax.scatter`` produces a ``PathCollection`` rather than a ``Line2D``,
    # so the line pass misses every scatter-based artist (notably the
    # beeswarm dots). Renderers that want scatter artists controlled by the
    # export-style panel tag their PathCollection with
    # ``_aw_marker_collection = True``. Other PathCollections (contour,
    # hexbin, errorbar caps, single-point placeholders) stay untouched.
    for coll in ax.collections:
        is_density = getattr(coll, "_aw_density_collection", False)
        if not (getattr(coll, "_aw_marker_collection", False) or is_density):
            continue
        # PathCollection ``sizes`` are in points^2 (area), unlike
        # Line2D ``markersize`` which is points (diameter). Square
        # the diameter so the visual size matches between the
        # line- and scatter-based artists on the same plot.
        try:
            coll.set_sizes([marks.marker_size * marks.marker_size])
        except Exception:
            swallowed()  # was: pass (silent except)
        try:
            coll.set_linewidths([marks.marker_edge_width])
        except Exception:
            swallowed()  # was: pass (silent except)
        if not marks.restyles_markers:
            continue
        if is_density:
            _style_density_collection(coll, marks)
        else:
            _style_point_collection(coll, marks)
        if marks.marker_style.lower() != "none":
            _set_collection_marker_shape(coll, marks.marker_style)


def _style_density_collection(coll, marks: _MarkPrefs) -> None:
    # Density collections carry a per-point colormap (the whole point of
    # the mode). The single-colour override would collapse the gradient,
    # so density gets its own handling: honour the open/filled
    # (hollow-circle) choice while keeping the per-point colours —
    # recomputed from the scalar array each time so repeated restyles never
    # lose the gradient or get stuck "open".
    try:
        arr = coll.get_array()
    except Exception:
        arr = None
    if arr is None:
        return
    try:
        coll.norm.autoscale_None(arr)
        rgba = coll.cmap(coll.norm(arr))
        if marks.marker_open:
            coll.set_facecolors("none")
            coll.set_edgecolors(rgba)
        else:
            coll.set_facecolors(rgba)
            coll.set_edgecolors("none")
    except Exception:
        swallowed()  # leave the gradient untouched on error


def _style_point_collection(coll, marks: _MarkPrefs) -> None:
    # Per-point face/edge: read the FIRST currently-set
    # face colour so we preserve the renderer's per-well
    # colour assignment. Open vs filled is a function of
    # the user's pref, not the renderer's choice.
    try:
        faces = coll.get_facecolors()
        cur_colour = faces[0] if len(faces) else None
    except Exception:
        cur_colour = None
    if cur_colour is None:
        try:
            edges = coll.get_edgecolors()
            cur_colour = edges[0] if len(edges) else None
        except Exception:
            cur_colour = None
    if cur_colour is None:
        return
    try:
        coll.set_facecolor("none" if marks.marker_open else cur_colour)
        coll.set_edgecolor(cur_colour)
    except Exception:
        swallowed()  # was: pass (silent except)


def _set_collection_marker_shape(coll, marker_style: str) -> None:
    # Marker shape: swap the path in the PathCollection
    # to the requested marker's path. Each point in the
    # collection draws the same path, scaled by size.
    try:
        from matplotlib.markers import MarkerStyle
        ms = MarkerStyle(marker_style)
        coll.set_paths([ms.get_path().transformed(ms.get_transform())])
    except Exception:
        swallowed()  # was: pass (silent except)


def keep_grid_off(ax) -> None:
    """Turn *ax*'s grid off and keep the style pass's Show grid from turning it back on.

    For an axes whose cells are the data — a correlation or loading matrix, a
    cluster profile — where a grid drawn through the cell centres reads as a
    second, finer set of cells. Show grid on (the default) re-enabled every one
    of them on each redraw, against the renderer's own ``grid(False)``.
    """
    ax.grid(False)
    ax._aw_no_grid = True


def mark_position_axes(ax, *, x: bool = True, y: bool = True) -> None:
    """Mark *ax*'s x and / or y axis as carrying positions (rows, columns, groups), not values.

    The log-scale pass skips such an axis, as it skips the heat map's and the
    bar plot's: X log on a matrix put its row and column indices on a log scale.
    """
    if x:
        ax._categorical_xaxis = True
    if y:
        ax._categorical_yaxis = True


def _apply_grid(ax, prefs: dict) -> None:
    if getattr(ax, "_aw_no_grid", False):
        ax.grid(False)
        return
    # **Off means off.** ``ax.grid(False, alpha=…, linestyle=…)`` does not
    # hide the grid: matplotlib reads line properties beside a false first
    # argument as "style the grid", turns it back **on**, and says so in a
    # ``UserWarning`` — so Properties → Grid → Show grid did nothing on any
    # plot in the app, whichever way it was moved. The styling kwargs only
    # go in when the grid is actually being drawn.
    if bool(prefs.get("grid_show", True)):
        ax.grid(True,
                alpha=float(prefs.get("grid_alpha", 0.25)),
                linestyle=str(prefs.get("grid_style", "--")))
    else:
        ax.grid(False)


def y_axis_is_log(prefs, idx: int, ax=None) -> bool:
    """Whether the style pass makes panel *idx*'s y axis logarithmic (*idx* counts ``fig.axes`` from 1, as the pass
    does): on the targeted panel only (the others are left as drawn, which after a redraw is linear), the axes' own
    ``_aw_force_ylog`` pin when *ax* carries one, else the figure's ``y_log``.

    The pass's own answer, so a renderer that must know before drawing — a histogram spaces its bins in log space on
    a log axis — asks the same question and cannot disagree with it. It cannot ask the axes: a redraw's ``cla()``
    has put the scale back to linear by then."""
    if not _AxisPrefs(prefs).targets(idx):
        return False
    if ax is not None and getattr(ax, "_categorical_yaxis", False):
        return False
    forced = getattr(ax, "_aw_force_ylog", None) if ax is not None else None
    if forced is not None:
        return bool(forced)
    return bool(prefs.get("y_log", False))


def _apply_scales_and_limits(ax, idx: int, axis_prefs: _AxisPrefs) -> tuple:
    """Log scale (targeted axis only), then this panel's typed limits.

    Returns the typed limits, which the coordinator re-asserts at the very end
    of the pass (:func:`_hold_typed_limits`): whatever else the pass does to
    the axes, a limit the user typed is the last word.
    """
    prefs = axis_prefs.prefs
    # Axis limits are applied per-panel (each axis reads its own bucketed
    # limit), not just to the targeted axis — so a limit set on any panel of a
    # multi-panel figure sticks and renders on every redraw. (Log scaling
    # below stays scoped to the targeted axis.)
    xlo = axis_prefs.limit(idx, "x_lim_min")
    xhi = axis_prefs.limit(idx, "x_lim_max")
    ylo = axis_prefs.limit(idx, "y_lim_min")
    yhi = axis_prefs.limit(idx, "y_lim_max")

    if axis_prefs.targets(idx):
        # ``_aw_force_xlog``/``_aw_force_ylog`` let an axis pin its own log
        # state (the scatter plot defaults to log/log via a scatter-specific
        # pref) so the shared x_log/y_log — which other plot types reset —
        # can't clobber it on a later restyle.
        #
        # The *base* is the user's either way. An axis that pins whether it
        # is logarithmic has not thereby chosen what it is logarithmic in,
        # and the Response tab — the one figure that pins — reads the same
        # pref when it draws, so the two agree.
        if not getattr(ax, "_categorical_xaxis", False):
            _fx = getattr(ax, "_aw_force_xlog", None)
            _xlog = bool(prefs.get("x_log", False)) if _fx is None else bool(_fx)
            apply_axis_log_scale(ax, "x", _xlog,
                                 log_base_value(prefs.get("x_log_base", "10")))
        if not getattr(ax, "_categorical_yaxis", False):
            apply_axis_log_scale(ax, "y", y_axis_is_log(prefs, idx, ax),
                                 log_base_value(prefs.get("y_log_base", "10")))
        # ``set_xscale`` above resets the axis's locator and formatter, so a
        # time axis that asked to have its ticks rescaled has to say so
        # again. The renderer stamped the whole correction; re-install from
        # it — re-installing a factor alone would drop the offset here and
        # nowhere else, which is the worst place for the two to disagree.
        _ts = getattr(ax, "_aw_time_rescale", None)
        if _ts is not None:
            apply_time_rescale(ax, _ts)

    # **After the scale, never before.** A limit can only be validated
    # against the scale the axis will actually be drawn in, and on every
    # redraw ``ax.clear()`` has left this axis linear until the block above
    # ran: applied first, a non-positive bound on a log axis is accepted in
    # silence — matplotlib refuses one only when the axis is *already*
    # logarithmic — and survives into an axis where it means ``-inf``. That
    # is the whole of the "my y limits keep coming back wrong" report: a
    # fraction axis typed as 0 to 1 drew every point in the top thousandth
    # of the figure, and re-typing the same two numbers fixed it because
    # that path met an axis that was already log and had the bound refused.
    if getattr(ax, "_aw_no_typed_limits", False):
        # An axis of positions (the Heat Map's rows and columns): a typed limit would only crop it, and Properties
        # offers none there. One typed before that row was hidden is not applied, or held, either.
        return (None, None, None, None)
    _apply_limits_for_scale(ax, "x", xlo, xhi)
    _apply_limits_for_scale(ax, "y", ylo, yhi)
    return (xlo, xhi, ylo, yhi)


def _apply_tick_prefs(ax, idx: int, axis_prefs: _AxisPrefs) -> None:
    # ``minorticks_off`` installs a ``NullLocator`` on *both* axes, which on
    # a log axis would take away the subdivisions that make it readable
    # between its two labelled powers — those are a property of the scale,
    # not a preference about tick density, so a log axis keeps them whatever
    # this row says and the row goes on governing the linear axes beside it.
    from matplotlib.ticker import NullLocator as _NullLocator

    tick_minor = bool(axis_prefs.style(idx, "tick_minor", False))
    log_axes = [w for w in ("x", "y")
                if (ax.get_xscale() if w == "x" else ax.get_yscale()) == "log"]
    if tick_minor:
        ax.minorticks_on()
    elif not log_axes:
        ax.minorticks_off()
    else:
        for w in ("x", "y"):
            if w not in log_axes:
                (ax.xaxis if w == "x" else ax.yaxis).set_minor_locator(
                    _NullLocator())
    for w in log_axes:
        apply_log_minor_ticks(
            ax, w,
            log_base_value(axis_prefs.prefs.get(f"{w}_log_base", "10")))
    length = float(axis_prefs.style(idx, "tick_length", 4.0))
    direction = str(axis_prefs.style(idx, "tick_direction", "out"))
    if bool(axis_prefs.style(idx, "tick_major", True)):
        ax.tick_params(which="major", length=length, direction=direction)
    else:
        ax.tick_params(which="major", length=0)
    if tick_minor or log_axes:
        ax.tick_params(which="minor", length=max(1.0, length * 0.6), direction=direction)


def _apply_legend_prefs(ax, prefs: dict, title_fg: str) -> None:
    # **Every legend on the axes, not only the one ``ax.legend()`` made.**
    # A legend added with ``add_artist`` is not ``ax.legend_``, so
    # ``get_legend()`` never returns it and this pass used to walk straight
    # past it — the aggregate scatter's two keys are built that way on
    # purpose, and they were the one place in the app where Properties →
    # Legend → Font size did nothing at all.
    legends = legends_on(ax)
    show_leg = bool(prefs.get("legend_show", True))
    for leg in legends:
        leg.set_visible(show_leg and not getattr(leg, KEY_OFF_HERE, False))
    # **Position is the primary legend's alone.** The standalone keys pin
    # their own corners precisely so this pass cannot move them: relocating
    # both to ``legend_loc`` would drop one on top of the other, which is
    # the reason they are off ``ax.legend_`` in the first place.
    primary = ax.get_legend()
    if primary is not None and show_leg:
        _place_legend(primary, str(prefs.get("legend_loc", "best")))
    for leg in legends:
        font_size = float(prefs.get("legend_font_size", 9)) * _type_scale(ax)
        for txt in leg.get_texts():
            txt.set_fontsize(font_size)
            txt.set_color(title_fg)
            txt.set_fontfamily(plot_font_stack())
        # The title is legend text too. Left out, a key headed "Well /
        # group" or "Timepoint" kept whatever size it was created at while
        # its own entries resized underneath it, so raising the size made
        # the heading the smaller of the two.
        title = leg.get_title()
        if title is not None and title.get_text():
            title.set_fontsize(font_size)
            title.set_color(title_fg)
            title.set_fontfamily(plot_font_stack())
    if primary is not None:
        # Last, so the swatches copy the traces *after* this pass has
        # finished restyling them. Run earlier and the legend would faithfully
        # reproduce the widths the lines had a moment ago.
        sync_legend_handles(ax)


def _place_legend(legend, loc_name: str) -> None:
    try:
        legend.set_loc(loc_name)
    except Exception:
        try:
            from matplotlib.legend import Legend as _Legend
            legend._loc = _Legend.codes.get(loc_name, 0)
        except Exception:
            swallowed()  # was: pass (silent except)


def _break_to_fit(text: str, measured_px: float, room_px: float) -> str:
    """*text*, one line, broken at spaces into as many lines as it needs to fit *room_px*,
    given it measured *measured_px* on one line."""
    import textwrap
    if "\n" in text or measured_px <= room_px or room_px <= 0 or not text:
        return text
    # As many characters as the room holds at this text's average width:
    # full lines, so a title that overflows by a word takes two lines, not three.
    per_char = measured_px / len(text)
    width = max(8, int(room_px / per_char))
    return textwrap.fill(text, width=width, break_long_words=False)


#: On a title: the ``(text, size)`` its renderer gave it, and the ``(text,
#: size)`` the last phone fit wrote. A title still carrying the second was not
#: touched since, so the next fit starts again from the first — every fit
#: measures the title as the renderer wrote it, never a previous fit's breaks.
_UNBROKEN = "_aw_unbroken"
_FITTED = "_aw_fitted"


def _title_source(title) -> tuple[str, float]:
    """The title as its renderer last wrote it."""
    current = (title.get_text(), float(title.get_fontsize()))
    if getattr(title, _FITTED, None) == current:
        return getattr(title, _UNBROKEN, current)
    return current


def _two_lines(text: str, width_of) -> list[str]:
    """*text* as two lines: at its " — " clause (the timepoint, a scope) when it
    has one, so "— t = 0 h" stays together; otherwise at the space that makes
    the wider of the two lines narrowest."""
    pieces = re.split(r"\s+—\s+", text, maxsplit=1)
    if len(pieces) == 2:
        return [pieces[0], f"— {pieces[1]}"]
    words = text.split(" ")
    if len(words) < 2:
        return [text]
    splits = ([" ".join(words[:i]), " ".join(words[i:])] for i in range(1, len(words)))
    return min(splits, key=lambda lines: max(width_of(line) for line in lines))


def _fit_title(title, room: float, renderer, *, shrink: bool = True) -> None:
    """Fit *title* into *room* pixels: one line if it fits, else two lines,
    and if two lines still do not fit, the two lines at the size that does.
    With ``shrink=False`` the title keeps its size and only breaks.

    Never clipped, never more than two lines: a title broken onto five short
    lines took the height its plot needed, and one cut at the figure's edge
    lost the words that said what was plotted.
    """
    text, size = _title_source(title)
    if not text or room <= 0:
        return
    prop = title.get_fontproperties()

    def width_of(line: str, at: float = size) -> float:
        p = prop.copy()
        p.set_size(at)
        return renderer.get_text_width_height_descent(line, p, ismath=False)[0]

    given = text.split("\n")
    if all(width_of(line) <= room for line in given):
        # As the renderer wrote it — one line, or the lines it chose — when
        # every line fits. A renderer's own break that does not fit is
        # undone, and the title fitted like any other.
        lines, fitted = given, size
    else:
        lines = _two_lines(" ".join(line.strip() for line in given), width_of)
        widest = max(width_of(line) for line in lines)
        fitted = size if widest <= room or not shrink else size * room / widest
        # Text does not scale exactly with its size — hinting rounds glyph
        # advances, by different amounts on different FreeType builds — so
        # the proportional size can still overrun by a pixel or two (CI's
        # did, where this machine's did not). Measure again and step down.
        for _ in range(12 if shrink else 0):
            if max(width_of(line, fitted) for line in lines) <= room:
                break
            fitted *= 0.97
    title.set_text("\n".join(lines))
    title.set_fontsize(fitted)
    setattr(title, _UNBROKEN, (text, size))
    setattr(title, _FITTED, (title.get_text(), float(title.get_fontsize())))


def _fit_axis_label(label, room: float, measure) -> None:
    """Break *label* onto more lines if its one line is wider than *room* pixels.

    A label is centred on its axes, so one wider than the axes runs past the
    figure's edge on the side nearer it: the Scatter page's x-label was cut off
    on a phone. Only the break is changed, never the size — the same rule the
    y-label follows. The text is measured as its renderer wrote it, so a fit
    never starts from an earlier fit's breaks (:func:`_title_source`).
    """
    text, size = _title_source(label)
    if not text or room <= 0:
        return
    # Line by line: a label its renderer already wrote on two lines ("GFP mean\n(above threshold)") was measured as
    # one string, newline and all — matplotlib's measure of a single line, which has no glyph for "\n" — and then
    # left as it was however wide its lines were.
    broken = "\n".join(_break_to_fit(line, measure(label, line), room) for line in text.split("\n"))
    label.set_text(broken)
    setattr(label, _UNBROKEN, (text, size))
    setattr(label, _FITTED, (label.get_text(), float(label.get_fontsize())))


def _unfit_titles(fig) -> None:
    """Give every title and axis label back the text its renderer wrote — leaving
    phone layout, the desk's width needs none of the phone's breaks."""
    margin_fit.restore(fig)
    fig._aw_margin_fitted = False
    for ax in fig.axes:
        for text_artist in (ax.title, ax.xaxis.label, ax.yaxis.label):
            if getattr(text_artist, _FITTED, None) == (
                    text_artist.get_text(), float(text_artist.get_fontsize())):
                text, size = getattr(text_artist, _UNBROKEN)
                text_artist.set_text(text)
                text_artist.set_fontsize(size)
            setattr(text_artist, _FITTED, None)


def fit_titles_to_axes(fig) -> None:
    """Fit each axes' title of *fig* into its axes' width (:func:`_fit_title`), whatever the layout.

    For a figure that is not taken through the style pass, which is where the phone fits every other plot's
    titles: Home's Cell Gating draws a 2 x 2 grid of CDFs as wide as the page, and on a phone upright each panel is
    about 116 px under a 10 pt title of 150-170 px, so the right-hand column's titles hung off the figure. A title
    that already fits is left exactly as written, so at the desk nothing changes.
    """
    renderer = _renderer_of(fig)
    for ax in fig.axes:
        if ax.get_visible() and ax.title.get_text():
            _fit_title(ax.title, ax.bbox.width, renderer)


def fit_clipped_titles(fig) -> None:
    """At the desk, fit each title that would run past the figure's edge (:func:`_fit_title`).

    A title is centred over its axes, and one wider than the room the figure
    leaves either side of that centre is cut off at the edge: the per-cell
    Scatter's "Scatter: GFP Mean Intensity vs MCHERRY Mean Intensity (t=0h–24h,
    2 tps) · highlighting …" lost its end — the timepoints, then the set it
    names. Only such a title is changed, and only broken onto two lines: its
    size is the user's (Properties' title size) and is kept, and the layout
    engine is not run for it, so the axes stay where the desk's layout puts
    them. A title that reaches the figure's edge without crossing it, or is
    wider than its own axes but inside the figure, is left exactly as its
    renderer wrote it.

    Breaking is not always enough, and a fit that leaves the title clipped has
    not fitted it: the second line grows the title *upward* past a figure
    whose top margin was set for one line (the Bar figure's, at a 6 in
    canvas, put its first line 12 px above the figure), and a single word can
    be wider than the room. Such a title is shrunk as well, only as far as it
    must be — to the room's width when a line is still too wide, then step by
    step until its top is inside the figure — which is the one case where the
    user's title size gives way, because the alternative is losing the words
    that say what was plotted.
    """
    renderer = _renderer_of(fig)
    width = fig.bbox.width
    for ax in fig.axes:
        title = ax.title
        if not ax.get_visible() or not title.get_text():
            continue
        text, size = _title_source(title)
        if getattr(title, _FITTED, None) == (title.get_text(), float(title.get_fontsize())):
            title.set_text(text)          # measure the renderer's text, not an earlier fit
            title.set_fontsize(size)
            setattr(title, _FITTED, None)
        centre = (ax.bbox.x0 + ax.bbox.x1) / 2
        room = 2 * min(centre, width - centre)
        lines = title.get_text().split("\n")
        measured = max(renderer.get_text_width_height_descent(
            line, title.get_fontproperties(), ismath=False)[0] for line in lines)
        if measured > room:
            _fit_title(title, room * _LABEL_FILL, renderer, shrink=False)
            if _title_too_wide(title, room, renderer):
                _fit_title(title, room * _LABEL_FILL, renderer, shrink=True)
            _lower_title_into(title, renderer)


def _title_too_wide(title, room: float, renderer) -> bool:
    """Whether a broken *title* still has a line wider than *room*."""
    return max(renderer.get_text_width_height_descent(line, title.get_fontproperties(), ismath=False)[0]
               for line in title.get_text().split("\n")) > room


def _lower_title_into(title, renderer) -> None:
    """Shrink *title* until its top is inside its figure (at most twelve 5 % steps), re-stamping the fit.

    A title already inside is left at its size, so only as much is taken off
    as the figure's height demands."""
    for _ in range(12):
        if title.get_window_extent(renderer).y1 <= title.figure.bbox.height:
            break
        title.set_fontsize(title.get_fontsize() * 0.95)
    setattr(title, _FITTED, (title.get_text(), float(title.get_fontsize())))


def _fit_labels_to_phone(fig) -> None:
    """Fit each title into its axes' width (:func:`_fit_title`), and break a
    y-label taller than its axes onto more lines — at phone sizes a plot's own
    title is often longer than a phone is wide. Real line breaks rather than
    matplotlib's ``wrap``, which constrained layout measures before wrapping,
    so a wrapped title still ran off the top of the figure."""
    renderer = fig.canvas.get_renderer()
    for ax in fig.axes:
        # The axes' own width: constrained layout moves the axes after this
        # runs (it widens the left margin for larger tick labels), so the room
        # the title will have is the axes', not the figure's.
        _fit_title(ax.title, ax.bbox.width, renderer)
        def along(label, text):
            # The text's own length: a rotated label's extent is its height.
            return renderer.get_text_width_height_descent(
                text, label.get_fontproperties(), ismath=False)[0]

        room = ax.bbox.height
        if getattr(ax, "_aw_colorbar", False):
            # A colour bar is short and its label is not bound to it: it is
            # centred on the bar and may run as far as the figure does on the
            # nearer side. Breaking it to the bar's length gave a five-line
            # label, which is five lines of width the figure's right-hand
            # margin does not have.
            centre = (ax.bbox.y0 + ax.bbox.y1) / 2
            room = max(room, 2 * min(centre, fig.bbox.height - centre)) * _LABEL_FILL
        _fit_axis_label(ax.yaxis.label, room, along)
        _fit_axis_label(ax.xaxis.label, ax.bbox.width, along)


def _refit_on_resize(ctx, fig, canvas) -> None:
    """Re-fit *fig*'s titles and layout whenever its canvas changes size.

    A title is fitted to the width its axes had when the figure was styled. A
    plot drawn at the desk and then shown in phone layout — or one on a phone
    that turned, or a page that resized — kept the old fit: switching into
    phone layout raised its DPI and cut its titles off at both edges until
    something redrew it. The canvas's ``resize_event`` is what all three have
    in common (phone layout's DPI change sends one too,
    ``ui/phone_shell.scale_canvas``). At the desk with nothing fitted it does
    nothing; leaving phone layout it gives the titles their own text back.
    """
    if getattr(canvas, "_aw_refit_cid", None) is not None:
        return

    def _on_resize(_event) -> None:
        from core import phone_layout
        on = phone_layout.is_on()
        if not on and not getattr(fig, "_aw_phone_fitted", False):
            # At the desk only a title the figure cannot hold is fitted, and a
            # resize changes which those are (a dock opening beside the plot).
            with swallow("re-fit a resized desk plot's clipped titles"):
                fit_clipped_titles(fig)
                canvas.draw_idle()
            return
        try:
            if not on:
                _unfit_titles(fig)
            fig._aw_phone_fitted = on
            _apply_layout_engine(fig, figure_prefs(ctx, fig))
            _fit_ticks(fig)
            canvas.draw_idle()
        except Exception:
            swallowed("re-fit a plot's titles to its new size")

    canvas._aw_refit_cid = canvas.mpl_connect("resize_event", _on_resize)


def _renderer_of(fig):
    """A renderer to measure *fig*'s text with, whatever its canvas.

    Batch Export draws its figures on a bare ``FigureCanvasBase``, which has no ``get_renderer``; matplotlib's
    ``Figure._get_renderer`` makes one for any canvas (an Agg renderer at the figure's size and dpi)."""
    canvas = getattr(fig, "canvas", None)
    if canvas is not None and hasattr(canvas, "get_renderer"):
        return canvas.get_renderer()
    return fig._get_renderer()


def _figure_text_band(fig) -> tuple | None:
    """``(left, bottom, width, height)`` of the figure left to the panels by its own text, or ``None`` for all of it.

    Constrained layout places the axes from their own labels and ignores text written on the figure itself — a
    footer under the panels, a note above them. A renderer reserves that room with ``subplots_adjust``, and phone
    layout's switch to constrained layout threw the reservation away: the Nanowells page's Distribution footer
    (eight lines on a narrow plate) was drawn across its lowest dots. So the band each figure text occupies below the
    renderer's bottom margin, or above its top one, is kept out of the layout. Measured as drawn, from the text's own
    extent; a figure with no such text is laid out whole, as before.
    """
    texts = [t for t in fig.texts if t.get_visible() and t.get_text()]
    if not texts:
        return None
    pars = fig.subplotpars
    height = fig.bbox.height
    if height <= 0:
        return None
    renderer = _renderer_of(fig)
    bottom, top = 0.0, 1.0
    for text in texts:
        y = text.get_position()[1]
        if text.get_transform() != fig.transFigure:
            continue
        extent = text.get_window_extent(renderer)
        if y < pars.bottom or str(text.get_gid() or "").endswith("footer"):
            # A footer is named as one: a renderer's ``subplots_adjust`` margin is not what ``pars.bottom`` still says
            # once an engine has laid the figure out, and the lines above it were counted as panel text.
            bottom = max(bottom, extent.y1 / height)
        elif y > pars.top:
            top = min(top, extent.y0 / height)
    if bottom <= 0.0 and top >= 1.0:
        return None
    pad = 4 / height
    bottom = min(bottom + pad, 0.6)
    top = max(top - pad, bottom + 0.2)
    return (0.0, bottom, 1.0, top - bottom)


def _fit_ticks(fig) -> None:
    """Keep neighbouring tick labels clear of each other (``tick_fit``), once the
    layout has settled; a figure that cannot be measured keeps its labels."""
    from review.core.tick_fit import fit_tick_labels

    def fit_panels() -> None:
        # What a renderer decided from its panel's size, which was not yet the
        # size it ended up (``_aw_fit_to_panel(fig, ax)``).
        for ax in fig.axes:
            fit = getattr(ax, "_aw_fit_to_panel", None)
            if fit is not None:
                with swallow("fit a plot's cells to its panel"):
                    fit(fig, ax)

    fit_panels()
    with swallow("fit a plot's tick labels to its panels"):
        # Twice, laying the figure out in between: a label that wraps or
        # shrinks changes the margins the engine gives the axes, and so the
        # room the labels were measured against.
        for _ in range(2):
            fit_tick_labels(fig)
            engine = fig.get_layout_engine()
            if engine is not None:
                engine.execute(fig)
    # The tick fit changes the text the margins were measured against, and a
    # divider-placed figure (``margin_fit``) has no engine to measure it again.
    if getattr(fig, "_aw_margin_fitted", False):
        with swallow("keep a divider-placed plot's text inside its figure"):
            margin_fit.inset_for_overhang(fig)
        # The inset narrows the panels the labels were just fitted to: on a phone the Heat Map's twelve column
        # numbers were fitted to the grid's width before it, and "9 10 11 12" then ran into each other.
        with swallow("fit a plot's tick labels to its inset panels"):
            fit_tick_labels(fig)
    fit_panels()


#: The most of the panels' own height they give up to text written on the figure itself.
_TEXT_BAND_MAX = 0.5


def keep_panels_clear_of_footer(fig) -> None:
    """Move *fig*'s panels up far enough that their ink clears its observations footer (and the figure's other text).

    Only a figure carrying an observations footer (``observation_band.FOOTER_GID``) is touched — the pages that
    lay out their own figure text, the Nanowells page's renderers among them, keep the places they chose. Such a
    figure's other bottom text is cleared too, since the band is measured over all of it.

    A footer written with ``fig.text`` is outside every axes, so nothing that lays the panels out sees it: a
    renderer's fixed bottom margin had room for the x-axis label and none for the footer, and the footer's first
    line was drawn across the label — more so once it wrapped onto more lines. Under a layout engine (constrained
    or tight, at the desk by the user's choice or on a phone) the band the figure text occupies is kept out of the
    engine's rectangle (:func:`_figure_text_band`). With no engine the panels are squeezed upward together — each
    one's position mapped from the span they occupy onto that span less the overlap — until the lowest panel ink
    (tick labels, the axis label) sits above the footer's top. Positions are moved rather than ``subplots_adjust``
    re-run, because a renderer places some panels by hand and the export-style pass pins every panel to the place
    it first saw (``_fixed_axes_position``); re-running the grid would snap those back to it.

    Each panel's own placement is kept and taken back whenever the footer shrinks or goes: a panel whose position
    is no longer the one this left was placed again by its renderer, and that place becomes the one to squeeze
    from, so repeated redraws do not ratchet the panels upward. Run again whenever the canvas is resized, because
    the footer keeps its size in pixels while the figure's changes.
    """
    if fig is None or fig.bbox.height <= 0:
        return
    from review.core.observation_band import FOOTER_GID

    has_footer = any(t.get_gid() == FOOTER_GID and t.get_visible() and t.get_text() for t in fig.texts)
    if has_footer:
        _refit_footer_room_on_resize(fig)
    engine = fig.get_layout_engine()
    if engine is not None:
        if not has_footer:
            return          # the engine's rectangle is its own caller's (phone layout sets it)
        band = _figure_text_band(fig)
        with swallow("keep a plot's panels clear of its figure text"):
            engine.set(rect=band if band is not None else (0.0, 0.0, 1.0, 1.0))
        return
    visible = [ax for ax in fig.axes if ax.get_visible()]
    placed = [ax for ax in visible if _places_itself(ax)]
    for ax in placed:
        left = getattr(ax, "_aw_text_band_pos", None)
        if left is not None and _same_box(ax.get_position(original=True), left):
            ax.set_position(ax._aw_text_band_orig, which="original")
        else:
            ax._aw_text_band_orig = ax.get_position(original=True).frozen()
        ax._aw_text_band_pos = None
    band = _figure_text_band(fig) if has_footer else None
    if band is None or band[1] <= 0.0 or not placed:
        return
    renderer = _renderer_of(fig)
    boxes = [ax.get_tightbbox(renderer) for ax in visible]
    lowest = min(b.y0 for b in boxes if b is not None) / fig.bbox.height
    lo = min(ax.get_position(original=True).y0 for ax in placed)
    hi = max(ax.get_position(original=True).y1 for ax in placed)
    if hi <= lo:
        return
    need = min(band[1] - lowest, (hi - lo) * _TEXT_BAND_MAX)
    if need <= 0.0:
        return
    scale = (hi - lo - need) / (hi - lo)
    for ax in placed:
        x0, y0, w, h = ax.get_position(original=True).bounds
        ax.set_position([x0, lo + need + (y0 - lo) * scale, w, h * scale], which="original")
        ax._aw_text_band_pos = ax.get_position(original=True).frozen()


def _places_itself(ax) -> bool:
    """Whether moving *ax*'s own position moves it: true unless another axes' divider places it.

    A colour bar appended with ``make_axes_locatable`` is positioned by its parent's divider, which reads the
    parent's original position; moving the parent moves both, and the bar's own position is never read.
    """
    locator = ax.get_axes_locator()
    if locator is None:
        return True
    divider = getattr(locator, "_axes_divider", None)
    return getattr(divider, "_axes", None) is ax


def _same_box(a, b) -> bool:
    return all(math.isclose(p, q, abs_tol=1e-9) for p, q in zip(a.bounds, b.bounds))


def _refit_footer_room_on_resize(fig) -> None:
    """Re-run :func:`keep_panels_clear_of_footer` when *fig*'s canvas changes size (once per canvas)."""
    canvas = getattr(fig, "canvas", None)
    if canvas is None or not hasattr(canvas, "mpl_connect") or getattr(canvas, "_aw_text_band_cid", None) is not None:
        return

    def _on_resize(_event) -> None:
        with swallow("keep a resized plot's panels clear of its figure text"):
            keep_panels_clear_of_footer(fig)

    canvas._aw_text_band_cid = canvas.mpl_connect("resize_event", _on_resize)


def layout_engine_is_the_phone_s() -> bool:
    """Whether the Properties Layout prefs are set aside because phone layout fits every plot itself.

    :func:`_apply_layout_engine` answers this before it reads ``layout_tight`` /
    ``layout_constrained``; the Properties panel asks the same question to say so
    beside the two switches rather than offer controls that move nothing.
    """
    from core import phone_layout

    return bool(phone_layout.is_on())


#: A figure attribute a renderer sets when it lays its panels out itself, in inches, across more than one grid (the
#: Tracking page's Motility figure: a row of column panels over a grid of path panels): the phone's constrained layout
#: solves each grid on its own and put one over the other, so such a figure keeps its places and ``margin_fit`` makes the
#: room its text hangs out of, as it does for a divider's.
OWN_LAYOUT = "_aw_own_layout"


def _apply_layout_engine(fig, prefs: dict) -> None:
    if layout_engine_is_the_phone_s():
        # Phone layout draws plot text at true phone sizes (a larger DPI,
        # ``ui/phone_shell.scale_canvas``), which the renderers' fixed margins
        # cannot hold: titles ran off the figure and y-labels into the ticks.
        # Constrained layout sizes the margins from the text, and a title too
        # long for a phone's width wraps rather than being cut. The user's own
        # layout choice is left untouched in their prefs and applies again at
        # the desk.
        # ``Axes.set_position`` — which renderers call to place their panels —
        # takes an axes out of layout, and constrained layout then leaves it
        # exactly where it was. Grid axes go back in; the renderer places them
        # again on the next desk redraw. Axes outside a grid (a colorbar
        # placed by hand) keep their place.
        for ax in fig.axes:
            if ax.get_subplotspec() is not None:
                ax.set_in_layout(True)
        try:
            _fit_labels_to_phone(fig)
        except Exception:
            swallowed()  # an unmeasurable label keeps its one line
        if margin_fit.divider_placed(fig) or getattr(fig, OWN_LAYOUT, False):
            # A divider places these axes and ignores the engine, so constrained
            # layout would only move the ones it can reach; ``margin_fit`` makes
            # the room the divider's colour bar needs instead.
            with swallow("keep a divider-placed plot's text inside its figure"):
                fig.set_layout_engine(None)
                margin_fit.inset_for_overhang(fig)
            fig._aw_margin_fitted = True
            return
        fig._aw_margin_fitted = False
        reserved = None
        with swallow("measure the text written on a phone plot's figure"):
            reserved = _figure_text_band(fig)
        try:
            fig.set_layout_engine("constrained")
        except Exception:
            swallowed()  # a figure that refuses an engine keeps its margins
            return
        if reserved is not None:
            with swallow("keep a phone plot's panels clear of its footer"):
                fig.get_layout_engine().set(rect=reserved)
        # Once more against the axes the engine settled on: it widens the
        # left margin for phone-sized tick labels, so a title fitted to the
        # axes' earlier width overran the figure's edge by a few pixels.
        try:
            fig.get_layout_engine().execute(fig)
            _fit_labels_to_phone(fig)
        except Exception:
            swallowed("re-fit the titles to the laid-out axes")
        return
    use_constrained = bool(prefs.get("layout_constrained", False))
    # A figure may declare that it needs tight layout (``_aw_tight_layout``, set
    # by a renderer whose panels share a grid): a one-shot layout from the
    # renderer's own text sizes is stale by the time this pass has restyled them.
    use_tight = bool(prefs.get("layout_tight", False)) or bool(
        getattr(fig, "_aw_tight_layout", False))
    try:
        if use_constrained:
            fig.set_layout_engine("constrained")
        elif use_tight:
            fig.set_layout_engine("tight")
        else:
            fig.set_layout_engine(None)
    except Exception:
        fig.set_constrained_layout(use_constrained)
        if use_tight and not use_constrained:
            try:
                fig.tight_layout()
            except Exception:
                swallowed()  # was: pass (silent except)
    # A divider-placed figure (the Heat Map's grid and colour bar) keeps the
    # renderer's fixed margins at the desk, and those hold its colour bar's
    # label only while the figure is wide. A right dock open beside it — the
    # Layout or Properties panel — takes ``Metrics.dock_w`` from the figure,
    # and the label then ran off its right edge. So the figure is inset from
    # whatever text hangs off it, as phone layout does, and again whenever the
    # canvas changes size, since opening a dock resizes it without a restyle.
    fitted = False
    if not use_constrained and not use_tight:
        with swallow("ask whether a divider places a plot's axes"):
            fitted = margin_fit.divider_placed(fig)
    fig._aw_margin_fitted = fitted
    if fitted:
        with swallow("keep a divider-placed plot's text inside its figure"):
            margin_fit.inset_for_overhang(fig)
        _refit_margins_on_resize(fig)
    with swallow("keep a plot's panels clear of its figure text"):
        keep_panels_clear_of_footer(fig)
    with swallow("fit a desk plot's titles that run past its figure"):
        fit_clipped_titles(fig)


def _refit_margins_on_resize(fig) -> None:
    """Inset a margin-fitted figure again when its canvas changes size (once per canvas)."""
    canvas = getattr(fig, "canvas", None)
    if canvas is None or not hasattr(canvas, "mpl_connect") or getattr(canvas, "_aw_margin_fit_cid", None) is not None:
        return

    def _on_resize(_event) -> None:
        if not getattr(fig, "_aw_margin_fitted", False) or layout_engine_is_the_phone_s():
            return
        with swallow("keep a resized divider-placed plot's text inside its figure"):
            margin_fit.inset_for_overhang(fig)
            canvas.draw_idle()

    canvas._aw_margin_fit_cid = canvas.mpl_connect("resize_event", _on_resize)


def relayout(ctx, fig) -> None:
    """Lay *fig* out again, for text written on it after its style pass.

    A footer is stamped once the plot is drawn, which is after
    :func:`apply_export_style_to_current` has set the layout: the phone layout's
    reservation for figure text (:func:`_figure_text_band`) never saw it, and the
    footer was drawn across the x-label above it.
    """
    if fig is None:
        return
    _apply_layout_engine(fig, figure_prefs(ctx, fig))
    _fit_ticks(fig)


def apply_export_style_to_current(ctx, fig, canvas=None) -> None:
    # Per-figure view (shared publication style + *this* figure's axis limits,
    # log scaling and mark styling) so neither leaks across tabs. A8 teardown:
    # takes ``ctx``.
    if fig is None:
        # Nothing to style, and asking for a key would allocate a prefs bucket
        # for a figure that does not exist. Callers reach here with None
        # whenever a tab's lazy body has not been built yet.
        return
    prefs = figure_prefs(ctx, fig)
    apply_export_style_prefs(fig, prefs)
    _apply_grouping_notice(ctx, fig)
    regate_properties(ctx, fig)
    from core import phone_layout
    fig._aw_phone_fitted = phone_layout.is_on()
    target = canvas if canvas is not None else getattr(fig, "canvas", None)
    if target is not None and hasattr(target, "mpl_connect"):
        _refit_on_resize(ctx, fig, target)
    if canvas is not None:
        canvas.draw_idle()


#: Marks the figure-level text this module owns, so a redraw replaces its own
#: notice rather than stacking a second one under the first.
_NOTICE_TAG = "_aw_grouping_notice"


def _apply_grouping_notice(ctx, fig) -> None:
    """Say on the figure what the Group-by setting did to its members.

    **Here, because here is the one place every plot passes through.** Grouping
    by a sample variable substitutes the member set for every view at once —
    bars, lines, statistics, the heat map, scatter, the exports — and it drops
    every well with no value for the variable. That is §7's cardinal case: the
    numbers move, the *n* moves, and a figure that silently lost eight wells
    looks exactly like a figure of a plate that had eighty-eight.

    The sentence had a home on exactly one tab. Reaching the other eight would
    have meant editing eight renderers and hoping the ninth never arrives, which
    is the half-swept shape §7.5 #5 is about. Every renderer already ends at
    ``apply_export_style_to_current`` — thirty-nine call sites, and a guard that
    keeps it that way — so a notice drawn from here cannot miss a tab, and a tab
    added tomorrow gets it without knowing it exists.

    Drawn on the **figure** rather than an axes so it survives a multi-panel
    layout, and re-applied rather than appended: the previous notice is removed
    first, so filling in the missing wells clears it on the next redraw instead
    of leaving a sentence that outlived its condition — the defect that moved
    this off the status bar in the first place.
    """
    from review.core.group_by_controller import group_by_shortfall
    from core.safe import swallow

    with swallow("draw the Group-by notice on a figure"):
        for text in list(getattr(fig, "texts", []) or []):
            if getattr(text, _NOTICE_TAG, False):
                text.remove()
        from review.data.mask_source import edit_notice

        # The Group-by sentence, then what the saved track-editor mask edits did to the cells (tracker row M3).
        message = "\n".join(m for m in (group_by_shortfall(ctx), edit_notice(ctx)) if m)
        if not message:
            return
        artist = fig.text(
            0.01, 0.005, message,
            fontsize=theme.PlotType.caption, ha="left", va="bottom",
            color=theme.Colors.text_secondary, wrap=True,
        )
        setattr(artist, _NOTICE_TAG, True)
