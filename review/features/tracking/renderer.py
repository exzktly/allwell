"""Draw the Tracking page's figures: today the Traces view.

Pure matplotlib onto a figure it is handed; every number drawn comes from :class:`traces_compute.TracesData` and is
only drawn here. Each drawn track, well mean and group mean is a line whose ``gid`` names it (``track:A01:1``,
``well:A01``, ``group:<name>``), so a test, a click and the Properties panel can read the figure back rather than the
model.

**Colours.** A group's lines are in the group's own colour, a data colour that does not change with the plot theme; the
text, the legend's samples and the caption are in the plot's ink and tagged :func:`widgets.plot_card.follows_theme`,
so a capture repaints them. The focused track is :data:`ui.theme.Colors.focused_cell` over a dark casing, the one
colour the app reserves for "the thing you clicked".

**Hits.** :func:`draw_traces` returns one :class:`Hit` per drawn track, holding its vertices in data coordinates and
the axes they were drawn in, never a pixel position: a style pass, a tick adjustment or a resize after the draw moves
every pixel, so positions become pixels at the moment of a click.
"""

from __future__ import annotations

import math
import textwrap
from dataclasses import dataclass, field

import numpy as np

from review.features.tracking import caption_compute
from ui import theme

#: Panels per row before the next row starts.
MAX_COLUMNS = 4
#: Line widths in points (DESIGN.md §3.1): a single track, a well's mean, a group's mean, the focused track.
TRACK_PT, WELL_PT, GROUP_PT, FOCUS_PT = 0.6, 1.0, 2.6, 2.2
#: A single track's opacity, and the band's.
TRACK_ALPHA, BAND_ALPHA = 0.35, 0.30


@dataclass(frozen=True)
class Hit:
    """A drawn track as a click finds it: its key ``(well, track_id)``, the axes it was drawn in, its vertices as an
    ``(n, 2)`` array in data coordinates and the timepoint token of each."""

    key: tuple
    ax: object
    xy_data: np.ndarray
    timepoints: tuple


@dataclass(frozen=True)
class TraceOptions:
    """How the Traces view draws: one panel per group or all together, and which marks."""

    panels: str = "per_group"
    show_tracks: bool = True
    show_well_means: bool = True
    show_band: bool = True


@dataclass(frozen=True)
class TraceLabels:
    """The words the Traces figure carries: the two axis labels, the caption lines (the first is a warning when
    ``warns``) and, per group, the line its panel head gains when it is drawn from some of its wells."""

    x: str
    y: str
    caption: tuple = ()
    warns: bool = False
    group_lines: dict = field(default_factory=dict)


def _ink(artist, *, muted: bool = False):
    from widgets.plot_card import follows_theme

    return follows_theme(artist, muted=muted)


def _inks(ax) -> tuple[str, str, str]:
    from review.core.plot_style import tokens_for

    bg, fg, muted, _grid, _spine = tokens_for(ax)
    return bg, fg, muted


def _theme_axes(ax) -> None:
    """Give *ax* the card's own ground, spines and tick ink: an axes added after the card was themed is matplotlib's
    white otherwise."""
    from widgets.plot_card import apply_axes_style

    apply_axes_style(ax, "publication" if str(_inks(ax)[0]).lower() == theme.CPub.bg.lower() else "screen")


def _grid(n: int) -> tuple[int, int]:
    cols = max(1, min(n, MAX_COLUMNS))
    return math.ceil(n / cols), cols


def _wrapped(fig, lines) -> list[list[str]]:
    """Each caption line broken to the figure's own width: a character is taken as 0.6 of the type size wide, which
    over-counts on purpose, so a line ends inside the figure whatever its width (a phone's is 432 px)."""
    width_pt = fig.get_figwidth() * 72 * 0.94
    chars = max(20, int(width_pt / (0.6 * theme.PlotType.caption)))
    return [textwrap.wrap(line, chars) or [""] for line in lines]


def _legend(fig, *, tracks: bool, wells: bool, band: bool, focused: bool, together: list, top: float) -> None:
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    from review.core.plot_style import tokens_for

    ink = tokens_for(fig.axes[0])[2] if fig.axes else theme.CPub.text_muted
    handles, labels = [], []

    def add(handle, text):
        handles.append(handle)
        labels.append(text)

    if together:
        for name, colour, wells_n in together:
            add(Line2D([], [], color=colour, lw=GROUP_PT), f"{name} ({caption_compute.plural(wells_n, 'well')})")
    if tracks:
        add(_ink(Line2D([], [], color=ink, lw=TRACK_PT, alpha=0.8), muted=True), "Single track")
    if wells:
        add(_ink(Line2D([], [], color=ink, lw=WELL_PT), muted=True), "Well mean")
    if not together:
        add(_ink(Line2D([], [], color=ink, lw=GROUP_PT), muted=True),
            "Group mean ± SD of wells" if band else "Group mean")
    elif band:
        add(_ink(Patch(facecolor=ink, alpha=BAND_ALPHA), muted=True), "± SD of wells")
    if focused:
        add(Line2D([], [], color=theme.Colors.focused_cell, lw=FOCUS_PT, marker="o", markersize=4),
            "Focused track (● start, ◆ end)")
    legend = fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, top), ncol=len(handles),
                        frameon=False, fontsize=theme.PlotType.small)
    for text in legend.get_texts():
        _ink(text, muted=True)


def _draw_focus(ax, key, x, y, ink: str, fg: str) -> None:
    """The focused track over everything else: a dark casing, the yellow line, a filled circle at its start, a diamond
    at its end and its name."""
    have = np.isfinite(y)
    if not have.any():
        return
    casing = theme.CPub.label_group
    ax.plot(x, y, color=casing, lw=FOCUS_PT + 1.6, solid_capstyle="round", zorder=6, gid="focus-casing")
    ax.plot(x, y, color=theme.Colors.focused_cell, lw=FOCUS_PT, solid_capstyle="round", zorder=7,
            gid=f"focus:{key[0]}:{key[1]}")
    xs, ys = x[have], y[have]
    ax.plot([xs[0]], [ys[0]], marker="o", color=theme.Colors.focused_cell, markeredgecolor=casing, markersize=5,
            zorder=8, ls="none", gid="focus-start")
    ax.plot([xs[-1]], [ys[-1]], marker="D", color=theme.Colors.focused_cell, markeredgecolor=casing, markersize=5,
            zorder=8, ls="none", gid="focus-end")
    _ink(ax.annotate(f"{key[0]} · #{key[1]}", (xs[-1], ys[-1]), xytext=(4, 4), textcoords="offset points",
                     fontsize=theme.PlotType.small, color=fg, fontweight="bold", zorder=9, gid="focus-name"))


def _draw_group(ax, name, colour, data, options, hits, focus, ink, fg) -> None:
    wells = data.group_wells.get(name, [])
    if options.show_tracks:
        for key in data.drawn:
            if key[0] not in wells:
                continue
            x, y = data.tracks[key]
            ax.plot(x, y, color=colour, lw=TRACK_PT, alpha=TRACK_ALPHA, zorder=2, gid=f"track:{key[0]}:{key[1]}")
            hits.append(Hit(key, ax, np.column_stack([x, y]), tuple(data.timepoints[key])))
    if options.show_well_means:
        for well in wells:
            x, y = data.well_means[well]
            ax.plot(x, y, color=colour, lw=WELL_PT, alpha=0.9, zorder=3, gid=f"well:{well}")
    x, mean, sd, _n = data.group_means[name]
    if options.show_band and sd is not None and len(x):
        ax.fill_between(x, mean - sd, mean + sd, color=colour, alpha=BAND_ALPHA, linewidth=0, zorder=3,
                        gid=f"band:{name}")
    ax.plot(x, mean, color=colour, lw=GROUP_PT, zorder=4, gid=f"group:{name}")
    if focus is not None and focus[0] in wells and tuple(focus) in data.tracks:
        fx, fy = data.tracks[tuple(focus)]
        _draw_focus(ax, tuple(focus), fx, fy, ink, fg)


@dataclass(frozen=True)
class DivisionsLabels:
    """The words the Divisions figure carries: the cell-cycle y label and the time axis label, the caption lines (the
    first is a warning when ``warns``) and, per group, what is written under its column in the cycle panel
    (``cycle_notes``) and in the fraction panel (``fraction_notes``), and the line its columns gain when it is drawn
    from some of its wells (``group_lines``)."""

    y_cycle: str
    x_time: str
    caption: tuple = ()
    warns: bool = False
    cycle_notes: dict = field(default_factory=dict)
    fraction_notes: dict = field(default_factory=dict)
    group_lines: dict = field(default_factory=dict)


#: Divisions: half the width of the mean's bar, the gap between a group's wells, a small point's size and its sideways
#: spread, and a large point's size.
BAR_HALF, WELL_GAP, SPECK_PT, SPECK_SPREAD, DOT_PT = 0.34, 0.2, 2.6, 0.14, 7.5
#: The characters a note under a column takes before it breaks, so "10 complete of 10 born" is two lines and a column
#: is not wider than its neighbour.
NOTE_WIDTH = {"cycle": 12, "fraction": 14}
_GOLDEN = 0.6180339887


def _well_x(position: int, k: int, n: int) -> float:
    """The x of a group's *k*-th well of *n* in the group's column, centred on the column."""
    return position + (k - (n - 1) / 2) * WELL_GAP


def _bar(ax, x: float, mean, sd, ink: str, gid: str) -> None:
    """A group's value: a bar across the column at the mean and, for more than one well, a whisker of one SD with caps."""
    if mean is None:
        return
    _ink(ax.plot([x - BAR_HALF, x + BAR_HALF], [mean, mean], color=ink, lw=2.0, zorder=3, gid=f"bar:{gid}")[0])
    if sd is None:
        return
    cap = BAR_HALF / 2
    xs = [x, x, np.nan, x - cap, x + cap, np.nan, x - cap, x + cap]
    ys = [mean - sd, mean + sd, np.nan, mean - sd, mean - sd, np.nan, mean + sd, mean + sd]
    _ink(ax.plot(xs, ys, color=ink, lw=1.4, zorder=3, gid=f"whisker:{gid}")[0])


def _column_label(name: str, note: str | None, line: str | None, width: int) -> str:
    """What is written under a group's column: its name, its note broken to *width* characters, and the line it gains
    when it is drawn from some of its wells."""
    return "\n".join(t for t in (name, *textwrap.wrap(note or "", width), line) if t)


def _dot_panel(ax, kind: str, shown, data, colours, values, group_values, notes, labels, hits, ink, fg, *,
               specks=False) -> None:
    """One value per well as a large point and each group's value as a bar, one column per drawn group.

    *kind* names the panel in each artist's ``gid`` (``cycle`` or ``fraction``). A well with no value in a cycle panel
    is the text ``no complete cycle`` at its place in the column, never a point.
    """
    for position, name in enumerate(shown):
        wells = data.group_wells[name]
        colour = colours[name]
        mean, sd, _n = group_values[name]
        _bar(ax, position, mean, sd, fg, f"{kind}:{name}")
        for k, well in enumerate(wells):
            x = _well_x(position, k, len(wells))
            value = values[well]
            if value is None:
                if specks:
                    _ink(ax.text(x, 0.03, "no complete cycle", transform=ax.get_xaxis_transform(), rotation=90,
                                 ha="center", va="bottom", fontsize=theme.PlotType.small, color=ink,
                                 gid=f"none:{well}"), muted=True)
                continue
            ax.plot([x], [value], marker="o", markersize=DOT_PT, color=colour, ls="none", zorder=5,
                    gid=f"well:{kind}:{well}")
            c = data.cycles[well] if specks else None
            if c is not None and c.lengths:
                sx = [x + ((i * _GOLDEN) % 1 - 0.5) * SPECK_SPREAD for i in range(len(c.lengths))]
                ax.plot(sx, c.lengths, marker="o", markersize=SPECK_PT, color=colour, alpha=0.5, ls="none",
                        zorder=2, gid=f"cycles:{well}")
                for i, (track, token) in enumerate(zip(c.track_ids, c.first_timepoints)):
                    hits.append(Hit((well, track), ax, np.array([[sx[i], c.lengths[i]]]), (token,)))
    ax.set_xticks(range(len(shown)))
    ax.set_xticklabels([_column_label(name, notes.get(name), labels.group_lines.get(name), NOTE_WIDTH[kind])
                        for name in shown], fontsize=theme.PlotType.caption)
    ax.set_xlim(-0.6, len(shown) - 0.4)
    ax.grid(False, axis="x")


def _steps_panel(ax, shown, data, colours, labels, fg, ink) -> None:
    """Divisions per starting cell, cumulative: a thin step line per well, a thick one per group named at its end."""
    for name in shown:
        colour = colours[name]
        for well in data.group_wells[name]:
            curve = data.well_curve[well]
            if curve is not None:
                ax.plot(curve[0], curve[1], color=colour, lw=WELL_PT, alpha=0.75, drawstyle="steps-post", zorder=2,
                        gid=f"well:steps:{well}")
        curve = data.curve[name]
        if curve is not None:
            ax.plot(curve[0], curve[1], color=colour, lw=GROUP_PT, zorder=3, gid=f"group:steps:{name}")
            ax.annotate(name, (curve[0][-1], curve[1][-1]), xytext=(5, 0), textcoords="offset points", va="center",
                        fontsize=theme.PlotType.small, color=colour, fontweight="bold", annotation_clip=False,
                        gid=f"end:{name}")
    ax.margins(x=0.0)
    low, high = ax.get_xlim()
    ax.set_xlim(low, high + 0.22 * (high - low))
    _ink(ax.text(0.98, 0.03, "Thick: group mean of wells · thin: wells", transform=ax.transAxes, ha="right",
                 fontsize=theme.PlotType.small, color=ink, gid="note:steps"), muted=True)
    _ink(ax.set_xlabel(labels.x_time, color=fg))
    _ink(ax.set_ylabel("Divisions per starting cell (cumulative)", color=fg))


def draw_divisions(fig, data, groups, *, colours: dict, labels: DivisionsLabels) -> list[Hit]:
    """Draw the Divisions view onto *fig* and return a :class:`Hit` per single-cycle point.

    Three panels side by side, each one question: the cell-cycle length, one column per group (a large point per well
    at its median, a small point per complete cycle, the group's mean ± SD of the wells' medians as a bar); the
    divisions over time; and the fraction of the cells present at the first timepoint that divided. *data* is
    :class:`divisions_compute.DivisionsData`, *groups* ``[(name, [wells])]`` and *colours* each group's colour by name.
    A group with no usable well is not drawn. The caller ends the redraw with the style pass.
    """
    fig.clear()
    shown = [name for name, _wells in groups if name in data.group_wells]
    wrapped = _wrapped(fig, labels.caption)
    block = sum(len(w) for w in wrapped)
    grid = fig.add_gridspec(1, 3, left=0.08, right=0.985, top=0.90, bottom=min(0.17 + 0.026 * block, 0.6),
                            wspace=0.42, width_ratios=(1.1, 1.1, 1.1))
    ax_cycle, ax_steps, ax_fraction = (fig.add_subplot(grid[i]) for i in range(3))
    hits: list[Hit] = []
    ink = fg = theme.CPub.text_muted
    for ax, title in ((ax_cycle, "Cell-cycle length"), (ax_steps, "Divisions over time"),
                      (ax_fraction, "Fraction divided")):
        _theme_axes(ax)
        _bg, fg, ink = _inks(ax)
        ax.grid(alpha=0.3)
        _ink(ax.set_title(title, fontsize=theme.PlotType.emph, fontweight="bold", loc="left", color=fg, pad=10))
    _dot_panel(ax_cycle, "cycle", shown, data, colours, data.median, data.cycle_value, labels.cycle_notes, labels, hits,
               ink, fg, specks=True)
    _ink(ax_cycle.set_ylabel(labels.y_cycle, color=fg))
    ax_cycle.set_ylim(bottom=0)
    _steps_panel(ax_steps, shown, data, colours, labels, fg, ink)
    ax_steps.set_ylim(bottom=0)
    _dot_panel(ax_fraction, "fraction", shown, data, colours, data.well_fraction, data.fraction_value,
               labels.fraction_notes, labels, hits, ink, fg)
    _ink(ax_fraction.set_ylabel("Fraction of starting cells that divided", color=fg))
    ax_fraction.set_ylim(0, 1.02)
    y = 0.012 + 0.026 * block
    for k, lines in enumerate(wrapped):
        warning = labels.warns and k == 0
        artist = fig.text(0.02, y, "\n".join(lines), fontsize=theme.PlotType.caption,
                          color=theme.Colors.warn if warning else ink, va="top", gid=f"caption:{k}")
        if not warning:
            _ink(artist, muted=True)
        y -= 0.026 * len(lines)
    return hits


def draw_traces(fig, data, groups, *, colours: dict, labels: TraceLabels, options: TraceOptions, focus=None,
                cursor_x: float | None = None) -> list[Hit]:
    """Draw the Traces view onto *fig* and return a :class:`Hit` per drawn track.

    *groups* is ``[(name, [wells])]`` and *colours* each group's colour by name. One panel per group sharing the y axis
    (``panels == "per_group"``), or every group in one panel. The caller ends the redraw with the style pass
    (``core.plot_style.apply_export_style_to_current``). *cursor_x* is accepted and drawn by nothing yet: the viewer's
    scrubber line is row K5's.
    """
    fig.clear()
    shown = [(name, wells) for name, wells in groups if name in data.group_means]
    together = options.panels == "together"
    n_axes = 1 if together or not shown else len(shown)
    rows, cols = _grid(n_axes)
    wrapped = _wrapped(fig, labels.caption)
    block = sum(len(w) for w in wrapped)
    bottom = 0.10 + 0.026 * block
    top = 0.80 if rows == 1 else 0.84
    fig.subplots_adjust(left=0.08, right=0.98, top=top, bottom=min(bottom, 0.5), wspace=0.08, hspace=0.55)
    axes = []
    for i in range(n_axes):
        axes.append(fig.add_subplot(rows, cols, i + 1, sharey=axes[0] if axes else None))
    hits: list[Hit] = []
    ink = fg = theme.CPub.text_muted
    for i, ax in enumerate(axes):
        _theme_axes(ax)
        _bg, fg, ink = _inks(ax)
        ax.grid(alpha=0.3)
        members = shown if together else shown[i:i + 1]
        for name, _wells in members:
            _draw_group(ax, name, colours[name], data, options, hits, focus, ink, fg)
        if not together and members:
            name = members[0][0]
            _ink(ax.set_title(name, fontsize=theme.PlotType.emph, fontweight="bold", loc="left", color=fg, pad=22))
            sub = caption_compute.panel_sub(len(data.group_wells[name]), data.group_tracks[name])
            line = labels.group_lines.get(name)
            _ink(ax.text(0.0, 1.02, f"{sub} · {line}" if line else sub, transform=ax.transAxes, va="bottom",
                         fontsize=theme.PlotType.small, color=ink, gid=f"head:{name}"), muted=True)
        if i % cols:
            ax.tick_params(labelleft=False)
        if i == 0:
            _ink(ax.set_ylabel(labels.y, color=fg))
        if i // cols == rows - 1 or i + cols >= n_axes:
            _ink(ax.set_xlabel(labels.x, color=fg))
    if together and axes:
        title = ", ".join(name for name, _w in shown)
        sub = caption_compute.panel_sub(sum(len(data.group_wells[n]) for n, _w in shown),
                                        sum(data.group_tracks[n] for n, _w in shown))
        _ink(axes[0].set_title(title, fontsize=theme.PlotType.emph, fontweight="bold", loc="left", color=fg, pad=22))
        _ink(axes[0].text(0.0, 1.02, sub, transform=axes[0].transAxes, va="bottom", fontsize=theme.PlotType.small,
                          color=ink, gid="head:together"), muted=True)
    focused = focus is not None and tuple(focus) in data.tracks and any(
        focus[0] in data.group_wells.get(n, []) for n, _w in shown)
    _legend(fig, tracks=options.show_tracks, wells=options.show_well_means,
            band=options.show_band and any(data.group_means[n][2] is not None for n, _w in shown), focused=focused,
            together=[(n, colours[n], len(data.group_wells[n])) for n, _w in shown] if together else [],
            top=0.985)
    y = 0.012 + 0.026 * block
    for k, lines in enumerate(wrapped):
        warning = labels.warns and k == 0
        artist = fig.text(0.02, y, "\n".join(lines), fontsize=theme.PlotType.caption,
                          color=theme.Colors.warn if warning else ink, va="top", gid=f"caption:{k}")
        if not warning:
            _ink(artist, muted=True)
        y -= 0.026 * len(lines)
    return hits


# --- The Lineage view ------------------------------------------------------------------------------------------

#: The figure height a lineage needs is ``max(BASE_HEIGHT_IN, CHROME_IN + PITCH_IN * leaves)`` inches: the row pitch is
#: fixed, a lineage is never compressed (decision 17), and the card grows. ``BASE_HEIGHT_IN`` is the page's own figure
#: height (``tab_view``) and ``CHROME_IN`` what is above and below the branches (legend, title, axis, caption).
BASE_HEIGHT_IN = 6.4
PITCH_IN = 0.32
CHROME_IN = 2.6
#: The map a colored branch uses: the Nanowells page's ``MAP_CMAP``, copied and not imported (a feature imports no
#: other feature).
MAP_CMAP = "viridis"
#: A branch's width in points, a connector's, and how far above and below a focused branch its rails sit (rows).
STRIP_PT, CONNECTOR_PT, RAIL_ROWS = 5.0, 1.2, 0.3
#: What the figure reserves in inches: above the branches (the title, and a row of legend), one more row of legend, the
#: extra the color bar's title takes, and, to the right of the branches, the color bar with its tick labels.
TOP_IN, LEGEND_ROW_IN, BAR_TITLE_IN, BAR_ROOM_IN = 0.95, 0.22, 0.3, 1.0
#: The color bar's gap from the branches, its width, and the characters of its title that fit on a line.
BAR_GAP_IN, BAR_WIDTH_IN, BAR_TITLE_CHARS = 0.14, 0.16, 16
#: The mark at a leaf's end by fate: the matplotlib marker and the legend's words.
END_MARKS = {"present_at_end": (">", "Present at end"), "left_field": ("s", "Left the field"), "lost": ("x", "Lost"),
             "before_gap": ("|", "Before a gap")}


@dataclass(frozen=True)
class LineageLabels:
    """The words the Lineage figure carries: its title, the x axis, the color bar's title and the caption lines."""

    title: str
    x: str
    colour: str
    caption: tuple = ()


def figure_height(leaves: int) -> float:
    """The Lineage figure's height in inches for a lineage with *leaves* leaves."""
    return max(BASE_HEIGHT_IN, CHROME_IN + PITCH_IN * leaves)


def _lineage_legend(fig, fates, *, focused: bool, total: float) -> int:
    """The legend across the top, in as few rows as keep it inside the figure; returns how many rows it took."""
    from matplotlib.lines import Line2D

    from review.core.plot_style import tokens_for

    ink = tokens_for(fig.axes[0])[1] if fig.axes else theme.CPub.text_muted
    handles, labels = [], []
    for fate in ("present_at_end", "left_field", "lost", "before_gap"):
        if fate == "before_gap" and fate not in fates:
            continue
        marker, text = END_MARKS[fate]
        handles.append(_ink(Line2D([], [], color=ink, ls="none", marker=marker, markersize=6)))
        labels.append(text)
    if focused:
        handles.append(Line2D([], [], color=theme.Colors.focused_cell, lw=FOCUS_PT))
        labels.append("Focused track")
    renderer = fig.canvas.get_renderer() if hasattr(fig.canvas, "get_renderer") else None
    for columns in range(len(handles), 0, -1):
        legend = fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, 1 - 0.05 / total),
                            ncol=columns, frameon=False, fontsize=theme.PlotType.small)
        if renderer is None or columns == 1:
            break
        box = legend.get_window_extent(renderer)
        if box.x0 >= 0 and box.x1 <= fig.bbox.width:
            break
        legend.remove()
    for text in legend.get_texts():
        _ink(text, muted=True)
    return -(-len(handles) // columns)


def _strip(ax, well, track, x, value, y, *, half, cmap, norm, grey):
    """One branch: a collection with one segment per cell, from half a step before the cell to half a step after it,
    each colored by that cell's own value (the missing-value color where the cell is not included, or grey where there
    is no scale), as one artist whose ``gid`` names it."""
    from matplotlib.collections import LineCollection

    segments = [[(xi - half, y), (xi + half, y)] for xi in x]
    strip = LineCollection(segments, linewidths=STRIP_PT, capstyle="butt", zorder=3, gid=f"branch:{well}:{track}")
    if norm is None:
        strip.set_color(grey)
    else:
        strip.set_cmap(cmap)
        strip.set_norm(norm)
        strip.set_array(np.asarray(value, dtype="float64"))
    ax.add_collection(strip, autolim=False)
    return strip


def _focus_rails(ax, well, track, box) -> None:
    """The focused branch's rails: a line above and a line below it, over a dark casing."""
    from matplotlib.collections import LineCollection

    x0, x1, y = box
    rails = [[(x0, y - RAIL_ROWS), (x1, y - RAIL_ROWS)], [(x0, y + RAIL_ROWS), (x1, y + RAIL_ROWS)]]
    ax.add_collection(LineCollection(rails, colors=theme.CPub.label_group, linewidths=FOCUS_PT + 1.6, zorder=6,
                                     capstyle="round", gid="focus-casing"), autolim=False)
    ax.add_collection(LineCollection(rails, colors=theme.Colors.focused_cell, linewidths=FOCUS_PT, zorder=7,
                                     capstyle="round", gid=f"focus:{well}:{track}"), autolim=False)


def _colour_bar(fig, ax, mappable, title: str, fg: str, ink: str) -> None:
    """The color bar to the right of the branches, in the room reserved for it, headed by what is measured."""
    width = fig.get_figwidth()
    box = ax.get_position()
    cax = fig.add_axes([box.x1 + BAR_GAP_IN / width, box.y0, BAR_WIDTH_IN / width, box.height])
    bar = fig.colorbar(mappable, cax=cax)
    setattr(cax, "_aw_colorbar", True)
    cax.set_title("\n".join(textwrap.wrap(title, BAR_TITLE_CHARS)), loc="right", fontsize=theme.PlotType.small,
                  color=fg, pad=4)
    bar.ax.tick_params(colors=ink)


def draw_lineage(fig, layout, *, well: str, values: dict, timepoints: dict, labels: LineageLabels,
                 colour=None, focus: int | None = None, height_in: float | None = None) -> list[Hit]:
    """Draw one lineage onto *fig* and return a :class:`Hit` per branch (key ``(well, track_id)``, the branch's cells).

    *layout* is ``lineage_compute.layout_lineage``'s, *values* its ``branch_values`` and *timepoints* the timepoint
    token of each cell. A branch is one ``LineCollection`` whose ``gid`` is ``branch:<well>:<track>``, one segment per
    cell colored over *colour* (``(low, high)``; ``None`` draws every branch grey and no color bar). A leaf's end is
    marked by its fate, the focused branch gets rails above and below and its name in bold, and the figure is laid out
    in inches for *height_in* (:func:`figure_height` when not given), so the row pitch is the same whatever the
    lineage's size. The legend takes more rows when one would run off the figure, and the color bar has its own room in
    inches, so neither depends on how wide the figure is. The caller ends the redraw with the style pass.
    """
    import matplotlib
    from matplotlib.collections import LineCollection
    from matplotlib.colors import Normalize

    fig.clear()
    total = height_in or figure_height(len(layout.leaf_order))
    width = fig.get_figwidth()
    wrapped = _wrapped(fig, labels.caption)
    block = sum(len(w) for w in wrapped)
    line_in = 0.026 * BASE_HEIGHT_IN                       # the other views' caption line, in inches
    bottom_in = 0.8 + line_in * block
    coloured = colour is not None
    top_in = TOP_IN + (BAR_TITLE_IN if coloured else 0.0)
    right = 1 - BAR_ROOM_IN / width if coloured else 0.98
    fig.subplots_adjust(left=0.07, right=right, top=1 - top_in / total, bottom=bottom_in / total)
    ax = fig.add_subplot(111)
    _theme_axes(ax)
    _bg, fg, ink = _inks(ax)
    ax.grid(alpha=0.3, axis="x")
    norm, cmap = None, None
    if coloured:
        low, high = colour
        norm = Normalize(low, high if high > low else low + 1.0)
        cmap = matplotlib.colormaps[MAP_CMAP].copy()
        cmap.set_bad(ink)
    hits: list[Hit] = []
    first = None
    for track, (x0, _x1, y) in layout.branches.items():
        if track not in values:
            continue
        x, value = values[track]
        strip = _strip(ax, well, track, x, value, y, half=layout.step / 2, cmap=cmap, norm=norm, grey=ink)
        if first is None and norm is not None:
            first = strip                              # the one the color bar is made from; the norm is shared
        hits.append(Hit((well, track), ax, np.column_stack([x, np.full(len(x), y)]),
                        tuple(timepoints.get(track, ()))))
        if track == focus:
            ax.annotate(f"{well} · #{track}", (x0, y), xytext=(0, 7), textcoords="offset points",
                        fontsize=theme.PlotType.small, color=theme.Colors.focused_cell, fontweight="bold",
                        gid=f"id:{well}:{track}")
        else:
            _ink(ax.annotate(f"#{track}", (x0, y), xytext=(0, 7), textcoords="offset points",
                             fontsize=theme.PlotType.small, color=fg, gid=f"id:{well}:{track}"))
    if layout.connectors:
        ax.add_collection(LineCollection(layout.connectors, colors=ink, linewidths=CONNECTOR_PT, zorder=2,
                                         capstyle="round", gid=f"connectors:{well}"), autolim=False)
    ends: dict[str, list] = {}
    for track in layout.leaf_order:
        if track in values:
            _x0, x1, y = layout.branches[track]
            ends.setdefault(layout.fates.get(track, ""), []).append((x1, y))
    for fate, spots in ends.items():
        if fate not in END_MARKS:
            continue
        xs, ys = zip(*spots)
        mark = _ink(ax.plot(xs, ys, ls="none", marker=END_MARKS[fate][0], color=fg, markersize=7,
                            markeredgewidth=1.4, zorder=5, gid=f"end:{fate}")[0])
        mark._aw_no_style_override = True                 # a glyph of the key: its shape says how the track ends
    drawn_focus = focus is not None and focus in layout.branches and focus in values
    if drawn_focus:
        _focus_rails(ax, well, focus, layout.branches[focus])
    boxes = list(layout.branches.values())
    left, right_x = min(b[0] for b in boxes) - layout.step / 2, max(b[1] for b in boxes) + layout.step / 2
    pad = max((right_x - left) * 0.03, 0.5 * layout.step)
    ax.set_xlim(left - pad, right_x + pad)
    ax.set_ylim(max(b[2] for b in boxes) + 0.7, -0.9)             # the first leaf on top, room for its id above it
    ax.set_yticks([])
    for side in ("left", "right", "top"):
        ax.spines[side].set_visible(False)
    _ink(ax.set_xlabel(labels.x, color=fg))
    _ink(ax.set_title(labels.title, fontsize=theme.PlotType.emph, fontweight="bold", loc="left", color=fg,
                      pad=18 + (22 if coloured else 0)))
    rows = _lineage_legend(fig, {layout.fates[t] for t in layout.leaf_order}, focused=drawn_focus, total=total)
    fig.subplots_adjust(top=1 - (top_in + LEGEND_ROW_IN * (rows - 1)) / total)
    if first is not None:
        _colour_bar(fig, ax, first, labels.colour, fg, ink)
    y = (0.05 + line_in * block) / total
    for k, lines in enumerate(wrapped):
        _ink(fig.text(0.02, y, "\n".join(lines), fontsize=theme.PlotType.caption, color=ink, va="top",
                      gid=f"caption:{k}"), muted=True)
        y -= line_in * len(lines) / total
    return hits
