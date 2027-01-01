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
import re
import textwrap
from dataclasses import dataclass, field
from types import SimpleNamespace

import matplotlib
from matplotlib.collections import LineCollection
from matplotlib.colors import Normalize
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator
import numpy as np

from review.features.tracking import _focus_outline, caption_compute
from ui import theme

#: What the first caption line begins with on the publication theme, where it is drawn in the foreground colour and not
#: the warning amber (DESIGN.md §9).
WARNING_LEAD = "Warning: "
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
    # heavy: would load PySide6
    from widgets.plot_card import follows_theme

    return follows_theme(artist, muted=muted)


def _host(host):
    """*host* (an axes or a figure) as an object ``tokens_for`` can read the figure of."""
    return SimpleNamespace(figure=host) if isinstance(host, Figure) else host


def _inks(host) -> tuple[str, str, str]:
    """``(ground, ink, secondary ink)`` of the theme the figure of *host* (an axes or a figure) is drawn on."""
    # heavy: would load PySide6
    from review.core.plot_style import tokens_for

    bg, fg, muted, _grid, _spine = tokens_for(_host(host))
    return bg, fg, muted


def _publication(host) -> bool:
    """Whether the plot card's white publication theme is the one *host* is drawn on: the one definition in this
    module, ``tokens_for(ax)[0] == CPub.bg``, which ``_theme_axes`` and every ink below read."""
    return str(_inks(host)[0]).lower() == theme.CPub.bg.lower()


def _theme_axes(ax) -> None:
    """Give *ax* the card's own ground, spines and tick ink: an axes added after the card was themed is matplotlib's
    white otherwise."""
    # heavy: would load PySide6
    from widgets.plot_card import apply_axes_style

    apply_axes_style(ax, "publication" if _publication(ax) else "screen")


def _paired(artist, host, *, screen, publication, screen_text=None, publication_text=None):
    """Mark a line, an outline or text as a screen / publication pair and give it what its own theme says now, so a capture
    that flips the theme with no redraw (``PlotCard._publication_capture``) repaints it as ``setPlotTheme`` would."""
    # heavy: would load PySide6
    from widgets.plot_card import repaint_theme_pair, theme_paired_colours

    if hasattr(artist, "get_paths"):                                     # the outline: a LineCollection
        theme_paired_colours(artist, screen=(("none",), (screen,)), publication=(("none",), (publication,)))
        colour = publication if _publication(host) else screen
        artist.set_edgecolors([colour])
        return artist
    theme_paired_colours(artist, screen=screen, publication=publication, screen_text=screen_text,
                         publication_text=publication_text)
    repaint_theme_pair(artist, "publication" if _publication(host) else "screen")
    return artist


def _focus_ink(host) -> str:
    """The colour a focused track's line is drawn in: the focus yellow on the screen theme, the plot's foreground on
    the publication theme, where the yellow has a contrast of 1.3 against white (DESIGN.md §9)."""
    return _inks(host)[1] if _publication(host) else theme.Colors.focused_cell


def _paired_focus(artist, host):
    """A focus line, outline, id label or legend swatch as a pair: the focus yellow on screen, the foreground on
    publication."""
    # heavy: would load PySide6
    from widgets.plot_card import plot_tokens

    return _paired(artist, host, screen=theme.Colors.focused_cell, publication=plot_tokens("publication")[1])


def _name_ink(ax, colour: str) -> str:
    """The colour a group's name at the end of its line is drawn in: the group's own colour, except on the publication
    theme, where the group colours fall to 3.0 to 3.4 against white, which passes for lines and not for text."""
    return _inks(ax)[1] if _publication(ax) else colour


def _paired_name(annotation, ax, colour: str):
    """A group's name at the end of its line: its colour on screen and the foreground on publication, as a pair."""
    # heavy: would load PySide6
    from widgets.plot_card import plot_tokens

    return _paired(annotation, ax, screen=colour, publication=plot_tokens("publication")[1])


def _weighted(line, pt: float):
    """Give *line* its place in DESIGN §3.1's hierarchy of widths, so the style pass multiplies it by the Line width
    preference (relative to its default) and does not flatten the hierarchy to one width."""
    # heavy: would load PySide6
    from review.core.plot_style import DEFAULT_LINE_WIDTH

    line._aw_line_weight = pt / DEFAULT_LINE_WIDTH
    return line


def _caption_text(fig, y: float, lines, k: int, *, warns: bool, ink: str):
    """Caption line *k*. The warning line is amber on screen, and on the publication theme the foreground colour with
    ``Warning: `` before it (the amber has a contrast of 1.8 on white): the one line, a pair of the two. Any other
    line is in the muted ink."""
    # heavy: would load PySide6
    from widgets.plot_card import plot_tokens

    warning = warns and k == 0
    text = "\n".join(lines)
    artist = fig.text(0.02, y, text, fontsize=theme.PlotType.caption, color=ink, va="top", gid=f"caption:{k}")
    if not warning:
        return _ink(artist, muted=True)
    return _paired(artist, fig, screen=theme.Colors.warn, publication=plot_tokens("publication")[1],
                   screen_text=text.removeprefix(WARNING_LEAD), publication_text=text)


def mark_column_names(ax) -> None:
    """Record that *ax* names its groups under its columns, which are drawn in the foreground colour on the publication
    theme (DESIGN.md §9: group colours are not text colours there) and in the muted tick ink on screen. A pair on the
    tick labels, so the style pass the Properties panel re-runs, and a capture, keep it."""
    # heavy: would load PySide6
    from widgets.plot_card import plot_tokens, theme_paired_ticklabels

    theme_paired_ticklabels(ax, axis="x", screen=plot_tokens("screen")[2], publication=plot_tokens("publication")[1])
    ax.tick_params(axis="x", labelcolor=_inks(ax)[1] if _publication(ax) else plot_tokens("screen")[2])


def _grid(n: int) -> tuple[int, int]:
    cols = max(1, min(n, MAX_COLUMNS))
    return math.ceil(n / cols), cols


def _margins(fig, **margins) -> None:
    """``fig.subplots_adjust``, and the margins recorded as the figure's own when a layout engine (the one phone layout
    gives every figure) refuses the call: the engine places the panels itself, but what it reads to keep a caption out of
    their way (``plot_style._figure_text_band``) is the margin the renderer asked for."""
    fig.subplots_adjust(**margins)
    fig.subplotpars.update(**margins)


def _wrapped(fig, lines, warns: bool = False) -> list[list[str]]:
    """Each caption line broken to the figure's own width: a character is taken as 0.6 of the type size wide, which
    over-counts on purpose, so a line ends inside the figure whatever its width (a phone's is 432 px)."""
    width_pt = fig.get_figwidth() * 72 * 0.94
    chars = max(20, int(width_pt / (0.6 * theme.PlotType.caption)))
    lines = list(lines)
    if warns and lines:                       # both themes break the line as the publication one, so they agree
        lines[0] = WARNING_LEAD + lines[0]
    return [textwrap.wrap(line, chars) or [""] for line in lines]


def _legend(fig, *, tracks: bool, wells: bool, band: bool, focused: bool, together: list, top: float,
            below: bool = False):
    """The legend across the top (the bottom edge, ``below``), in as few rows as keep it inside the figure; returns the
    legend."""
    # heavy: would load PySide6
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
        add(_paired_focus(Line2D([], [], color=_focus_ink(fig), lw=FOCUS_PT, marker="o", markersize=4), fig),
            "Focused track (● start, ◆ end)")
    renderer = fig.canvas.get_renderer() if hasattr(fig.canvas, "get_renderer") else None
    for columns in range(len(handles), 0, -1):
        legend = fig.legend(handles, labels, loc="lower center" if below else "upper center",
                            bbox_to_anchor=(0.5, top), ncol=columns, frameon=False, fontsize=theme.PlotType.small)
        if renderer is None or columns == 1:
            break
        box = legend.get_window_extent(renderer)
        if box.x0 >= 0 and box.x1 <= fig.bbox.width:
            break
        legend.remove()
    _legend_ink(legend, handles, ink)
    return legend


def _legend_ink(legend, handles, ink: str) -> None:
    """The legend's text in the plot's ink now (matplotlib's own is black, unreadable on the screen theme) and tagged to
    follow the theme, and its sample lines carrying the pair and the ink tag their handles were marked with, which the
    legend's own copies of them do not (so a capture repaints a swatch as well as a text)."""
    # heavy: would load PySide6
    from widgets.plot_card import THEME_INK_ATTR

    for text in legend.get_texts():
        text.set_color(ink)
        _ink(text, muted=True)

    for kind, copies in ((Line2D, legend.get_lines()), (Patch, legend.get_patches())):
        for copy, orig in zip(copies, [h for h in handles if isinstance(h, kind)]):
            for attr in ("_aw_theme_pair", THEME_INK_ATTR):     # matplotlib's copy of a handle carries neither
                if getattr(orig, attr, None) is not None:
                    setattr(copy, attr, getattr(orig, attr))


def _draw_focus(ax, key, x, y, ink: str, fg: str) -> None:
    """The focused track over everything else: a dark casing, the line (the focus yellow, or the foreground colour on the
    publication theme: :func:`_focus_ink`), a circle at its start and a diamond at its end filled with the yellow inside
    a dark casing on either theme, and its name."""
    have = np.isfinite(y)
    if not have.any():
        return
    casing = theme.CPub.label_group
    ax.plot(x, y, color=casing, lw=FOCUS_PT + 1.6, solid_capstyle="round", zorder=6, gid="focus-casing")[0] \
        ._aw_no_style_override = True
    # Over its casing, so neither follows Line width / Line style: a fixed 2.2 pt over 3.8 pt, as the Lineage outline is.
    _paired_focus(ax.plot(x, y, color=_focus_ink(ax), lw=FOCUS_PT, solid_capstyle="round", zorder=7,
                          gid=f"focus:{key[0]}:{key[1]}")[0], ax)._aw_no_style_override = True
    xs, ys = x[have], y[have]
    for at, marker, gid in (((xs[0], ys[0]), "o", "focus-start"), ((xs[-1], ys[-1]), "D", "focus-end")):
        ax.plot([at[0]], [at[1]], marker=marker, color=theme.Colors.focused_cell, markeredgecolor=casing, markersize=5,
                zorder=8, ls="none", gid=gid)[0]._aw_no_style_override = True    # the casing is the mark's own
    _ink(ax.annotate(f"{key[0]} · #{key[1]}", (xs[-1], ys[-1]), xytext=(4, 4), textcoords="offset points",
                     fontsize=theme.PlotType.small, color=fg, fontweight="bold", zorder=9, gid="focus-name"))


def _draw_group(ax, name, colour, data, options, hits, focus, ink, fg, cursor_x=None) -> None:
    wells = data.group_wells.get(name, [])
    if options.show_tracks:
        for key in data.drawn:
            if key[0] not in wells:
                continue
            x, y = data.tracks[key]
            _weighted(ax.plot(x, y, color=colour, lw=TRACK_PT, alpha=TRACK_ALPHA, zorder=2,
                              gid=f"track:{key[0]}:{key[1]}")[0], TRACK_PT)
            hits.append(Hit(key, ax, np.column_stack([x, y]), tuple(data.timepoints[key])))
    if options.show_well_means:
        for well in wells:
            x, y = data.well_means[well]
            _weighted(ax.plot(x, y, color=colour, lw=WELL_PT, alpha=0.9, zorder=3, gid=f"well:{well}")[0], WELL_PT)
    x, mean, sd, _n = data.group_means[name]
    if options.show_band and sd is not None and len(x):
        ax.fill_between(x, mean - sd, mean + sd, color=colour, alpha=BAND_ALPHA, linewidth=0, zorder=3,
                        gid=f"band:{name}")
    _weighted(ax.plot(x, mean, color=colour, lw=GROUP_PT, zorder=4, gid=f"group:{name}")[0], GROUP_PT)
    if focus is not None and focus[0] in wells and tuple(focus) in data.tracks:
        fx, fy = data.tracks[tuple(focus)]
        _draw_focus(ax, tuple(focus), fx, fy, ink, fg)
        if cursor_x is not None:
            _draw_cursor(ax, cursor_x, fx, fy)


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
    """What is written under a group's column: its name, its note and the line it gains when it is drawn from some of
    its wells, each broken to *width* characters, so no label is wider than the column it names."""
    parts = (*textwrap.wrap(name, width), *textwrap.wrap(note or "", width), *textwrap.wrap(line or "", width))
    return "\n".join(t for t in parts if t)


def _dot_panel(ax, kind: str, shown, data, colours, values, group_values, notes, labels, hits, ink, fg, *,
               specks=False, width: int | None = None) -> None:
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
    ax.set_xticklabels([_column_label(name, notes.get(name), labels.group_lines.get(name), width or NOTE_WIDTH[kind])
                        for name in shown], fontsize=theme.PlotType.caption)
    ax.set_xlim(-0.6, len(shown) - 0.4)
    ax.grid(False, axis="x")
    mark_column_names(ax)


def _spread_names(ax, names: list) -> None:
    """Move group names written at the ends of curves that end close together apart, so none is written over another:
    each name is lifted or dropped (in points) until the ones below it are a line of text clear."""
    if len(names) < 2:
        return
    fig = ax.figure
    ax.relim()
    ax.autoscale_view()
    low, high = ax.get_ylim()
    if high <= low:
        return
    height_px = ax.get_position().height * fig.get_figheight() * fig.dpi
    gap_pt = theme.PlotType.small * 1.35
    pt_per_px = 72.0 / fig.dpi
    placed = sorted((((y - low) / (high - low) * height_px * pt_per_px, ann) for y, ann in names), key=lambda t: t[0])
    last = None
    for natural, ann in placed:
        pos = natural if last is None or natural - last >= gap_pt else last + gap_pt
        ann.xyann = (ann.xyann[0], pos - natural)
        last = pos


def _steps_panel(ax, shown, data, colours, labels, fg, ink, *, narrow: bool = False) -> None:
    """Divisions per starting cell, cumulative: a thin step line per well, a thick one per group named at its end."""
    ends = []
    for name in shown:
        colour = colours[name]
        for well in data.group_wells[name]:
            curve = data.well_curve[well]
            if curve is not None:
                _weighted(ax.plot(curve[0], curve[1], color=colour, lw=WELL_PT, alpha=0.75, drawstyle="steps-post",
                                  zorder=2, gid=f"well:steps:{well}")[0], WELL_PT)
        curve = data.curve[name]
        if curve is not None:
            _weighted(ax.plot(curve[0], curve[1], color=colour, lw=GROUP_PT, zorder=3,
                              gid=f"group:steps:{name}")[0], GROUP_PT)
            ann = ax.annotate(name, (curve[0][-1], curve[1][-1]), xytext=(5, 0), textcoords="offset points",
                              va="center", fontsize=theme.PlotType.small, color=_name_ink(ax, colour),
                              fontweight="bold", annotation_clip=False, gid=f"end:{name}")
            _paired_name(ann, ax, colour)
            ends.append((curve[1][-1], ann))
    ax.margins(x=0.0)
    low, high = ax.get_xlim()
    ax.set_xlim(low, high + 0.22 * (high - low))
    _spread_names(ax, ends)
    note = "Thick: group mean of wells · thin: wells"
    _ink(ax.text(0.98, 0.03, "\n".join(textwrap.wrap(note, 20)) if narrow else note, transform=ax.transAxes, ha="right",
                 fontsize=theme.PlotType.small, color=ink, gid="note:steps"), muted=True)
    _ink(ax.set_xlabel(labels.x_time, color=fg))
    if not narrow:
        _ink(ax.set_ylabel("Divisions per starting cell (cumulative)", color=fg))


#: A Divisions figure narrower than ``NARROW_IN`` (a phone's) stacks its three panels in one column, as the Traces figure
#: stacks its own, laid out in inches for its own height: the room above the first panel for its title, one panel's height,
#: the gap under a panel (its column names or x label, then the next title), and the room under the last for its column
#: names. ``DIVISIONS_NARROW_CHARS`` is the characters a column's name and note are broken to there.
DIVISIONS_TOP_IN, DIVISIONS_PANEL_IN, DIVISIONS_GAP_IN, DIVISIONS_FOOT_IN = 0.7, 3.2, 1.2, 1.0
DIVISIONS_NARROW_CHARS = 9


def divisions_height(fig, caption, warns: bool = False, *, narrow: bool | None = None) -> float | None:
    """The Divisions figure's height in inches when it is narrow (three panels stacked), else ``None`` (the card's own)."""
    if not is_narrow(fig, narrow):
        return None
    block = sum(len(w) for w in _wrapped(fig, caption, warns))
    return (DIVISIONS_TOP_IN + 3 * DIVISIONS_PANEL_IN + 2 * DIVISIONS_GAP_IN + DIVISIONS_FOOT_IN
            + CAPTION_LINE_IN * block + 0.3)


def draw_divisions(fig, data, groups, *, colours: dict, labels: DivisionsLabels, height_in: float | None = None,
                   narrow: bool | None = None) -> list[Hit]:
    """Draw the Divisions view onto *fig* and return a :class:`Hit` per single-cycle point.

    Three panels side by side (one column on a figure narrower than ``NARROW_IN``), each one question: the cell-cycle
    length, one column per group (a large point per well at its median, a small point per complete cycle, the group's
    mean ± SD of the wells' medians as a bar); the divisions over time; and the fraction of the cells present at the first
    timepoint that divided. *data* is :class:`divisions_compute.DivisionsData`, *groups* ``[(name, [wells])]`` and
    *colours* each group's colour by name. A group with no usable well is not drawn. The caller ends the redraw with the
    style pass.
    """
    fig.clear()
    shown = [name for name, _wells in groups if name in data.group_wells]
    wrapped = _wrapped(fig, labels.caption, labels.warns)
    block = sum(len(w) for w in wrapped)
    stacked = is_narrow(fig, narrow)
    total = (height_in or divisions_height(fig, labels.caption, labels.warns, narrow=True)) if stacked else fig.get_figheight()
    unit = BASE_HEIGHT_IN / total if stacked else 1.0
    if stacked:
        bottom_in = DIVISIONS_FOOT_IN + 0.3 + CAPTION_LINE_IN * block
        grid = fig.add_gridspec(3, 1, left=0.2, right=0.96, top=1 - DIVISIONS_TOP_IN / total, bottom=bottom_in / total,
                                hspace=DIVISIONS_GAP_IN / DIVISIONS_PANEL_IN)
        ax_cycle, ax_steps, ax_fraction = (fig.add_subplot(grid[i]) for i in range(3))
        _margins(fig, left=0.2, right=0.96, top=1 - DIVISIONS_TOP_IN / total, bottom=bottom_in / total,
                 hspace=DIVISIONS_GAP_IN / DIVISIONS_PANEL_IN)
    else:
        grid = fig.add_gridspec(1, 3, left=0.08, right=0.985, top=0.90, bottom=min(0.17 + 0.026 * block, 0.6),
                                wspace=0.42, width_ratios=(1.1, 1.1, 1.1))
        ax_cycle, ax_steps, ax_fraction = (fig.add_subplot(grid[i]) for i in range(3))
    hits: list[Hit] = []
    ink = fg = theme.CPub.text_muted
    unit_text = re.search(r"\([^()]*\)\s*$", labels.y_cycle)
    titles = ((ax_cycle, "Cell-cycle length" + (f" {unit_text.group(0)}" if unit_text and stacked else "")),
              (ax_steps, "Divisions per starting cell" if stacked else "Divisions over time"),
              (ax_fraction, "Fraction divided"))
    for ax, title in titles:
        _theme_axes(ax)
        _bg, fg, ink = _inks(ax)
        ax.grid(alpha=0.3)
        _ink(ax.set_title(title, fontsize=theme.PlotType.emph, fontweight="bold", loc="left", color=fg, pad=10))
    _dot_panel(ax_cycle, "cycle", shown, data, colours, data.median, data.cycle_value, labels.cycle_notes, labels, hits,
               ink, fg, specks=True, width=DIVISIONS_NARROW_CHARS if stacked else None)
    if not stacked:      # on a phone the unit is in the title: a label turned on its side takes more width than the plot has
        _ink(ax_cycle.set_ylabel(labels.y_cycle, color=fg))
    ax_cycle.set_ylim(bottom=0)
    _steps_panel(ax_steps, shown, data, colours, labels, fg, ink, narrow=stacked)
    ax_steps.set_ylim(bottom=0)
    _dot_panel(ax_fraction, "fraction", shown, data, colours, data.well_fraction, data.fraction_value,
               labels.fraction_notes, labels, hits, ink, fg, width=DIVISIONS_NARROW_CHARS if stacked else None)
    if not stacked:
        _ink(ax_fraction.set_ylabel("Fraction of starting cells that divided", color=fg))
    ax_fraction.set_ylim(0, 1.02)
    y = (0.012 + 0.026 * block) * unit
    for k, lines in enumerate(wrapped):
        _caption_text(fig, y, lines, k, warns=labels.warns, ink=ink)
        y -= 0.026 * len(lines) * unit
    return hits


#: A Traces figure narrower than ``NARROW_IN`` (a phone's) stacks its panels, one group above the other (DESIGN.md
#: sections 3.1 and 7), each ``TRACES_PANEL_IN`` high with its heading in the gap above it; ``TRACES_TOP_IN`` is the room
#: above the first panel for its heading, and ``TRACES_LEGEND_IN`` what the legend, drawn under the panels, takes. The
#: stacked figure is laid out in inches, as the Lineage and Motility figures are, so a panel is the same height whatever
#: the card's.
TRACES_PANEL_IN, TRACES_TOP_IN, TRACES_LEGEND_IN = 2.0, 0.8, 0.7
#: The height of the one panel a narrow figure holds when every group is drawn together (or there is one group).
TRACES_ALONE_IN = 3.2


def traces_height(fig, n_panels: int, caption, warns: bool = False, *, narrow: bool | None = None) -> float | None:
    """The Traces figure's height in inches when it is narrow (panels stacked, one group above the other, or the one
    panel of every group together), else ``None`` (the card's own height)."""
    if not is_narrow(fig, narrow):
        return None
    block = sum(len(w) for w in _wrapped(fig, caption, warns))
    panel = TRACES_PANEL_IN if n_panels > 1 else TRACES_ALONE_IN
    gaps = (n_panels - 1) * TRACES_HSPACE
    return (TRACES_TOP_IN + panel * (n_panels + gaps) + TRACES_LEGEND_IN + 0.10 * BASE_HEIGHT_IN
            + CAPTION_LINE_IN * block)


#: The gap between stacked panels, as a fraction of a panel's height (the grid's ``hspace``).
TRACES_HSPACE = 0.55


def draw_traces(fig, data, groups, *, colours: dict, labels: TraceLabels, options: TraceOptions, focus=None,
                cursor_x: float | None = None, height_in: float | None = None, narrow: bool | None = None) -> list[Hit]:
    """Draw the Traces view onto *fig* and return a :class:`Hit` per drawn track.

    *groups* is ``[(name, [wells])]`` and *colours* each group's colour by name. One panel per group sharing the y axis
    (``panels == "per_group"``), or every group in one panel. The caller ends the redraw with the style pass
    (``core.plot_style.apply_export_style_to_current``). *cursor_x* is where the viewer's scrubber stands on the x axis
    (:func:`traces_compute.cursor_x`), or ``None``: the focused track's panel then carries the cursor
    (:func:`_draw_cursor`), and :func:`move_cursor` moves it without a redraw.
    """
    fig.clear()
    shown = [(name, wells) for name, wells in groups if name in data.group_means]
    together = options.panels == "together"
    n_axes = 1 if together or not shown else len(shown)
    stacked = is_narrow(fig, narrow)
    rows, cols = (n_axes, 1) if stacked else _grid(n_axes)
    wrapped = _wrapped(fig, labels.caption, labels.warns)
    block = sum(len(w) for w in wrapped)
    # A stacked figure is laid out in inches for its own height, so the fractions below are scaled by what the base
    # height's fractions were: ``unit`` is one base-height fraction in this figure's own.
    total = (height_in or traces_height(fig, n_axes, labels.caption, labels.warns, narrow=True)) if stacked else fig.get_figheight()
    unit = BASE_HEIGHT_IN / total if stacked else 1.0
    bottom = (0.10 + 0.026 * block) * unit
    top = 1 - TRACES_TOP_IN / total if stacked else (0.80 if rows == 1 else 0.84)
    _margins(fig, left=0.08, right=0.98, top=top, bottom=min(bottom, 0.5), wspace=0.08, hspace=TRACES_HSPACE)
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
            _draw_group(ax, name, colours[name], data, options, hits, focus, ink, fg, cursor_x)
        if not together and members:
            name = members[0][0]
            _ink(ax.set_title(name, fontsize=theme.PlotType.emph, fontweight="bold", loc="left", color=fg, pad=22))
            sub = caption_compute.panel_sub(len(data.group_wells[name]), data.group_tracks[name])
            line = labels.group_lines.get(name)
            head = ax.text(0.0, 1.02, f"{sub} · {line}" if line else sub, transform=ax.transAxes, va="bottom",
                           fontsize=theme.PlotType.small, color=ink, gid=f"head:{name}")
            head.set_in_layout(not stacked)           # a phone's engine would narrow the axes to give it room
            _ink(head, muted=True)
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
    # Stacked, on a phone, the legend goes under the panels and above the caption: a phone's layout engine places the
    # panels from their own text and not from a figure legend, and a legend of several rows across the top was drawn over
    # the first panel's heading. Its height is the room the caption is moved up by.
    legend = _legend(fig, tracks=options.show_tracks, wells=options.show_well_means,
                     band=options.show_band and any(data.group_means[n][2] is not None for n, _w in shown),
                     focused=focused, together=[(n, colours[n], len(data.group_wells[n])) for n, _w in shown]
                     if together else [], top=0.004 if stacked else 0.985, below=stacked)
    lift = 0.0
    if stacked and hasattr(fig.canvas, "get_renderer"):
        lift = legend.get_window_extent(fig.canvas.get_renderer()).height / fig.bbox.height + 0.004
        _margins(fig, bottom=min(bottom + lift, 0.6))
    y = (0.012 + 0.026 * block) * unit + lift
    for k, lines in enumerate(wrapped):
        _caption_text(fig, y, lines, k, warns=labels.warns, ink=ink)
        y -= 0.026 * len(lines) * unit
    return hits


#: The cursor's two artists: a dashed vertical line across the focused track's panel and an open ring on its line.
CURSOR_GID, RING_GID = "cursor", "cursor_ring"


def _value_at(x, y, at: float) -> float | None:
    """The finite value of the line ``(x, y)`` at the vertex whose x is *at*, else ``None`` (no vertex there, or its
    value is missing)."""
    x, y = np.asarray(x, dtype="float64"), np.asarray(y, dtype="float64")
    near = np.flatnonzero(np.isclose(x, at, rtol=0.0, atol=1e-9))
    if not len(near) or not np.isfinite(y[near[0]]):
        return None
    return float(y[near[0]])


def _draw_cursor(ax, cursor_x: float, fx, fy) -> None:
    """The scrubber's cursor in the focused track's panel: a white dashed vertical line (``gid`` ``cursor``) and an open
    ring on the focused line (``cursor_ring``), hidden where the track has no value at that step. Both are a pair, the
    plot's foreground on either theme (white on the screen's dark ground, the publication foreground on white), and
    neither takes the Properties line and marker preferences: the line is not in data coordinates and the ring is
    flagged."""
    # heavy: would load PySide6
    from widgets.plot_card import plot_tokens

    pair = dict(screen=plot_tokens("screen")[1], publication=plot_tokens("publication")[1])
    line = ax.axvline(cursor_x, color=pair["screen"], lw=1.0, ls="--", zorder=9, gid=CURSOR_GID)
    _paired(line, ax, **pair)
    at = _value_at(fx, fy, cursor_x)
    ring = ax.plot([cursor_x], [np.nan if at is None else at], marker="o", markersize=8, markerfacecolor="none",
                   markeredgewidth=1.6, ls="none", color=pair["screen"], zorder=10, gid=RING_GID)[0]
    ring._aw_no_style_override = True
    _paired(ring, ax, **pair)
    ring.set_visible(at is not None)


def move_cursor(fig, x: float) -> bool:
    """Move every cursor drawn by :func:`draw_traces` to *x* without redrawing: each line's x, and each ring to the value
    of the focused line of its own panel there (hidden where the track has none). A well in two groups is focused in
    each group's panel, so there can be several. Returns whether there was a cursor to move; a figure with no cursor (no
    focus, or a focus the view cannot draw) is left as it is."""
    moved = False
    for ax in fig.axes:
        lines = [a for a in ax.lines if a.get_gid() == CURSOR_GID]
        if not lines:
            continue
        moved = True
        for line in lines:
            line.set_xdata([x, x])
        focus = next((a for a in ax.lines if str(a.get_gid() or "").startswith("focus:")), None)
        at = _value_at(*focus.get_data(), x) if focus is not None else None
        for ring in (a for a in ax.lines if a.get_gid() == RING_GID):
            ring.set_data([x], [np.nan if at is None else at])
            ring.set_visible(at is not None)
    return moved


# --- The Lineage view ------------------------------------------------------------------------------------------

#: The figure height a lineage needs is ``max(BASE_HEIGHT_IN, CHROME_IN + PITCH_IN * leaves)`` inches: the row pitch is
#: fixed, a lineage is never compressed (decision 17), and the card grows. ``BASE_HEIGHT_IN`` is the page's own figure
#: height (``tab_view``) and ``CHROME_IN`` what is above and below the branches (legend, title, axis, caption).
BASE_HEIGHT_IN = 6.4
PITCH_IN = 0.32
#: A row's height in the *All in field* figure, where only each lineage's root is named and nothing stands between rows.
FIELD_PITCH_IN = 0.18
CHROME_IN = 2.6
#: The map a colored branch uses: the Nanowells page's ``MAP_CMAP``, copied and not imported (a feature imports no
#: other feature).
MAP_CMAP = "viridis"
#: A branch's width in points, a connector's, an end mark's size and its edge.
STRIP_PT, CONNECTOR_PT, MARK_PT, MARK_EDGE_PT = 5.0, 1.2, 7.0, 1.4
#: In *All in field*: the branch's width, the end mark's size, and the room in inches left of the branches for the
#: roots' ids.
FIELD_STRIP_PT, FIELD_MARK_PT, ROOT_ROOM_IN = 3.6, 5.0, 0.6
#: What the figure reserves in inches: above the branches (the title, and a row of legend), one more row of legend, the
#: extra the color bar's title takes, and, to the right of the branches, the color bar with its tick labels.
TOP_IN, LEGEND_ROW_IN, BAR_TITLE_IN, BAR_ROOM_IN = 0.95, 0.22, 0.3, 1.0
#: The height of the times written over the *All in field* figure, which the color bar's title stands above.
TOP_TIMES_PT = 20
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


def field_height(rows: float) -> float:
    """The *All in field* figure's height in inches for *rows* rows, the gaps between the lineages included."""
    return max(BASE_HEIGHT_IN, CHROME_IN + FIELD_PITCH_IN * rows)


def _lineage_legend(fig, fates, *, focused: str, total: float) -> int:
    """The legend across the top, in as few rows as keep it inside the figure; returns how many rows it took."""
    # heavy: would load PySide6
    from review.core.plot_style import tokens_for

    ink = tokens_for(fig.axes[0])[1] if fig.axes else theme.CPub.text_muted
    handles, labels, handlers = [], [], {}
    for fate in ("present_at_end", "left_field", "lost", "before_gap"):
        if fate == "before_gap" and fate not in fates:
            continue
        marker, text = END_MARKS[fate]
        handles.append(_ink(Line2D([], [], color=ink, ls="none", marker=marker, markersize=6)))
        labels.append(text)
    if focused:
        handle, handlers = _focus_outline.swatch(_focus_ink(fig), FOCUS_PT)
        handles.append(_paired_focus(handle, fig))
        labels.append(focused)
    renderer = fig.canvas.get_renderer() if hasattr(fig.canvas, "get_renderer") else None
    for columns in range(len(handles), 0, -1):
        legend = fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, 1 - 0.05 / total),
                            ncol=columns, frameon=False, fontsize=theme.PlotType.small, handler_map=handlers)
        if renderer is None or columns == 1:
            break
        box = legend.get_window_extent(renderer)
        if box.x0 >= 0 and box.x1 <= fig.bbox.width:
            break
        legend.remove()
    _legend_ink(legend, handles, _inks(fig)[2])
    return -(-len(handles) // columns)


def _strip(ax, well, track, x, value, y, *, half, cmap, norm, grey, width=STRIP_PT):
    """One branch: a collection with one segment per cell, from half a step before the cell to half a step after it,
    each colored by that cell's own value (the missing-value color where the cell is not included, or grey where there
    is no scale), as one artist whose ``gid`` names it."""
    segments = [[(xi - half, y), (xi + half, y)] for xi in x]
    strip = LineCollection(segments, linewidths=width, capstyle="butt", zorder=3, gid=f"branch:{well}:{track}")
    if norm is None:
        strip.set_color(grey)
    else:
        strip.set_cmap(cmap)
        strip.set_norm(norm)
        strip.set_array(np.asarray(value, dtype="float64"))
    ax.add_collection(strip, autolim=False)
    return strip


def _outline_focus(ax, layout, well: str, track: int, *, field: bool) -> None:
    """The outline round the focused branch (:mod:`_focus_outline`), with room for its end mark where it has one."""
    marked = track in layout.leaf_order and layout.fates.get(track) in END_MARKS
    mark = (FIELD_MARK_PT if field else MARK_PT) + MARK_EDGE_PT
    line = _focus_outline.add_outline(
        ax, layout.branches[track], half=layout.step / 2, width=FIELD_STRIP_PT if field else STRIP_PT,
        mark_half=mark / 2 if marked else 0, line=FOCUS_PT, ink=_focus_ink(ax), casing=theme.CPub.label_group,
        gid=f"focus:{well}:{track}")
    _paired_focus(line, ax)


def _colour_bar(fig, ax, mappable, title: str, fg: str, ink: str, *, ticks: int | None = None,
                lift_pt: float = 0) -> None:
    """The color bar to the right of the branches, in the room reserved for it, headed by what is measured. *ticks* is
    about how many values it names, for a bar so tall that only a part of it is on screen, and *lift_pt* raises its
    title over what is written along the top of the plot."""
    from mpl_toolkits.axes_grid1 import make_axes_locatable

    # Placed by a divider, in inches beside the branches: a phone's layout engine moves the branches' axes and leaves an
    # axes it does not own where it was, so a bar placed at the branches' edge as drawn ended up past the figure's edge
    # ('GFP Mean Intensity' at 261..440 of 388 px). ``margin_fit`` makes the room a divider's bar and its text need.
    cax = make_axes_locatable(ax).append_axes("right", size=BAR_WIDTH_IN, pad=BAR_GAP_IN)
    bar = fig.colorbar(mappable, cax=cax)
    setattr(cax, "_aw_colorbar", True)
    if ticks:
        bar.locator = MaxNLocator(nbins=ticks)
        bar.update_ticks()
    cax.set_title("\n".join(textwrap.wrap(title, BAR_TITLE_CHARS)), loc="right", fontsize=theme.PlotType.small,
                  color=fg, pad=4 + lift_pt)
    bar.ax.tick_params(colors=ink)


def _branch_name(ax, well, track, box, fg, *, focused: bool, half: float, beside: bool) -> None:
    """A branch's id: over its start, or *beside* it on the left (the root of a lineage of *All in field*). The focused
    track's is in bold and the focus ink, names its well where there is room, and stands clear of the outline."""
    x0, _x1, y = box
    out = _focus_outline.reach(FIELD_STRIP_PT if beside else STRIP_PT, FOCUS_PT) + 1 if focused else 0
    at = {"xy": (x0 - half, y), "xytext": (-max(4, out - FIELD_STRIP_PT / 2), 0), "ha": "right",
          "va": "center"} if beside else {"xy": (x0, y), "xytext": (0, max(7, out)),
                                          "va": "bottom" if focused else "baseline"}
    style = {"textcoords": "offset points", "fontsize": theme.PlotType.small, "gid": f"id:{well}:{track}"}
    if focused:
        _paired_focus(ax.annotate(f"#{track}" if beside else f"{well} · #{track}", **at, **style, color=_focus_ink(ax),
                                  fontweight="bold"), ax)
    else:
        _ink(ax.annotate(f"#{track}", **at, **style, color=fg))


def draw_lineage(fig, layout, *, well: str, values: dict, timepoints: dict, labels: LineageLabels,
                 colour=None, focus: int | None = None, height_in: float | None = None,
                 roots: frozenset | None = None) -> list[Hit]:
    """Draw one lineage, or with *roots* every lineage of a field, onto *fig* and return a :class:`Hit` per branch (key ``(well, track_id)``, the branch's cells).

    *layout* is ``lineage_compute.layout_lineage``'s, *values* its ``branch_values`` and *timepoints* the timepoint
    token of each cell. A branch is one ``LineCollection`` whose ``gid`` is ``branch:<well>:<track>``, one segment per
    cell colored over *colour* (``(low, high)``; ``None`` draws every branch grey and no color bar). A leaf's end is
    marked by its fate, the focused branch gets an outline round it and its name in bold, and the figure is laid out
    in inches for *height_in* (:func:`figure_height` when not given), so the row pitch is the same whatever the
    lineage's size. The legend takes more rows when one would run off the figure, and the color bar has its own room in
    inches, so neither depends on how wide the figure is. With *roots* (*All in field*: *layout* is
    ``lineage_compute.stack_layouts``') the rows are closer, so branches and marks are smaller, only the roots are named,
    beside their branches, and the legend names the focused track. The caller ends the redraw with the style pass.
    """
    fig.clear()
    total = height_in or figure_height(len(layout.leaf_order))
    width = fig.get_figwidth()
    wrapped = _wrapped(fig, labels.caption)
    block = sum(len(w) for w in wrapped)
    line_in = 0.026 * BASE_HEIGHT_IN                       # the other views' caption line, in inches
    bottom_in = 0.8 + line_in * block
    coloured = colour is not None
    times_pt = 0 if roots is None else TOP_TIMES_PT
    top_in = TOP_IN + (BAR_TITLE_IN if coloured else 0.0) + times_pt / 72
    right = 1 - (BAR_ROOM_IN - BAR_GAP_IN - BAR_WIDTH_IN) / width if coloured else 0.98
    left = 0.07 if roots is None else max(0.07, ROOT_ROOM_IN / width)
    fig.subplots_adjust(left=left, right=right, top=1 - top_in / total, bottom=bottom_in / total)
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
    for track, (x0, x1, y) in layout.branches.items():
        if track not in values:
            continue
        x, value = values[track]
        strip = _strip(ax, well, track, x, value, y, half=layout.step / 2, cmap=cmap, norm=norm, grey=ink,
                       width=STRIP_PT if roots is None else FIELD_STRIP_PT)
        if first is None and norm is not None:
            first = strip                              # the one the color bar is made from; the norm is shared
        hits.append(Hit((well, track), ax, np.column_stack([x, np.full(len(x), y)]),
                        tuple(timepoints.get(track, ()))))
        if roots is None or track in roots:
            _branch_name(ax, well, track, (x0, x1, y), fg, focused=track == focus, half=layout.step / 2,
                         beside=roots is not None)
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
        mark = _ink(ax.plot(xs, ys, ls="none", marker=END_MARKS[fate][0], color=fg,
                            markersize=MARK_PT if roots is None else FIELD_MARK_PT,
                            markeredgewidth=MARK_EDGE_PT, zorder=5, gid=f"end:{fate}")[0])
        mark._aw_no_style_override = True                 # a glyph of the key: its shape says how the track ends
    drawn_focus = focus is not None and focus in layout.branches and focus in values
    if drawn_focus:
        _outline_focus(ax, layout, well, focus, field=roots is not None)
    boxes = list(layout.branches.values())
    left, right_x = min(b[0] for b in boxes) - layout.step / 2, max(b[1] for b in boxes) + layout.step / 2
    pad = max((right_x - left) * 0.03, 0.5 * layout.step)
    mark_half = ((MARK_PT if roots is None else FIELD_MARK_PT) + MARK_EDGE_PT) / 2
    marked = [layout.branches[t][1] for t in layout.leaf_order if t in values and layout.fates.get(t) in END_MARKS]
    _focus_outline.reserve_room(ax, (left - pad, right_x + pad), first=left, last=right_x,
                                marked=max(marked, default=None), mark_half=mark_half, line=FOCUS_PT)
    ax.set_ylim(max(b[2] for b in boxes) + 0.7, -0.9)             # the first leaf on top, room for its id above it
    ax.set_yticks([])
    for side in ("left", "right", "top"):
        ax.spines[side].set_visible(False)
    if roots is not None:                        # the figure scrolls, so the times are written at its top as well
        ax.tick_params(axis="x", labeltop=True)
    _ink(ax.set_xlabel(labels.x, color=fg))
    _ink(ax.set_title(labels.title, fontsize=theme.PlotType.emph, fontweight="bold", loc="left", color=fg,
                      pad=18 + (22 if coloured else 0) + times_pt))
    named = "" if not drawn_focus else "Focused track" if roots is None else f"Focused track · #{focus}"
    rows = _lineage_legend(fig, {layout.fates[t] for t in layout.leaf_order}, focused=named, total=total)
    fig.subplots_adjust(top=1 - (top_in + LEGEND_ROW_IN * (rows - 1)) / total)
    if first is not None:
        _colour_bar(fig, ax, first, labels.colour, fg, ink, ticks=None if roots is None else max(5, round(total)),
                    lift_pt=times_pt)
    y = (0.05 + line_in * block) / total
    for k, lines in enumerate(wrapped):
        _ink(fig.text(0.02, y, "\n".join(lines), fontsize=theme.PlotType.caption, color=ink, va="top",
                      gid=f"caption:{k}"), muted=True)
        y -= line_in * len(lines) / total
    return hits


# --- The Motility view -----------------------------------------------------------------------------------------

#: The Motility figure is laid out in inches, as the Lineage figure is, so its panels are the same size whatever the
#: card's height: above the panels (the titles), one panel's height, the room under a row of column panels (the group
#: names and the notes under them, then a path panel's title), and what the caption's first line and last line take and
#: what each line adds. A path panel is as high as it is wide (its axes are equal), with ``PATH_GAP_IN`` between two
#: rows (the x label and ticks of one, the title of the next) and ``PATH_BOTTOM_IN`` under the last. A figure narrower
#: than ``NARROW_IN`` stacks its three top panels in one column and its path panels in one; a path panel takes
#: ``PATH_PANEL_IN`` of width at least. ``EDGE_IN`` is the room a figure keeps at its right for a tick label and
#: ``Y_AXIS_IN`` the room at the left of an axes for its ticks and label.
MOTILITY_TOP_IN, MOTILITY_PANEL_IN, MOTILITY_GAP_IN = 0.55, 3.0, 1.25
PATH_GAP_IN, PATH_BOTTOM_IN = 1.0, 0.65
CAPTION_BASE_IN, CAPTION_LINE_IN = 0.3, 0.026 * BASE_HEIGHT_IN
NARROW_IN, PATH_PANEL_IN = 7.5, 2.0
#: What :func:`_under_columns_in` counts besides lines of text, in points: a tick and its pad above the group labels
#: (matplotlib's 3.5 and 3.5), the pad a path panel's title keeps above its axes (``_path_panel`` sets 8), and a
#: margin so two texts never meet.
TICK_ROOM_PT, PATH_TITLE_PAD_PT, UNDER_COLUMNS_SLACK_PT = 7.0, 8.0, 6.0
#: The pad under the displacement panel's x ticks, in points (matplotlib's default is 3.5): see :func:`_msd_panel`.
MSD_X_TICK_PAD_PT = 6.0


def is_narrow(fig, narrow: bool | None = None) -> bool:
    """Whether *fig* is laid out as a phone's: its panels stacked in one column, each as tall as its text needs, on a card
    that scrolls. *narrow* is the caller's answer (the controller's: a figure under ``NARROW_IN``, or phone layout on,
    in which a figure is drawn in the same 18 point type as a desk's however wide it is, 8.6 inches held sideways, and
    side-by-side panels with their titles, wrapped labels and notes overlapped); ``None`` asks the figure's width alone,
    so a renderer reads no global state. A phone's page scrolls, so stacked panels cost a swipe, not a clip."""
    return bool(fig.get_figwidth() < NARROW_IN) if narrow is None else narrow


EDGE_IN, Y_AXIS_IN = 0.3, 0.8
#: The most a path panel's side is, so one group on a wide figure is not a square as wide as the figure.
PATH_SIDE_MAX_IN = 3.2
#: A path's width in points and opacity, and the size of the mark a lone vertex gets.
PATH_PT, PATH_ALPHA, LONE_PT = 0.9, 0.55, 3.0
#: The width of a character as a fraction of its point size (a bold sans face is the widest), and a line's height.
CHAR_EM, LINE_EM = 0.68, 1.3
#: A displacement panel's room above its highest curve, for the notes at its top left.
MSD_HEADROOM = 1.4


@dataclass(frozen=True)
class MotilityLabels:
    """The words the Motility figure carries: the y labels of the speed and displacement panels, the displacement's x
    label, the paths' two axis labels, the caption lines (the first is a warning when ``warns``) and, per group, what is
    written under its column in the speed and straightness panels and the line its columns and path panel gain when it is
    drawn from some of its wells."""

    y_speed: str
    x_lag: str
    y_msd: str
    x_path: str
    y_path: str
    caption: tuple = ()
    warns: bool = False
    speed_notes: dict = field(default_factory=dict)
    straightness_notes: dict = field(default_factory=dict)
    group_lines: dict = field(default_factory=dict)


def _top_grid(narrow: bool) -> tuple[int, int]:
    """Rows and columns of the three column panels: one row on a figure wide enough, else one column."""
    return (3, 1) if narrow else (1, 3)


def _edges(width: float, narrow: bool) -> tuple[float, float, float]:
    """``(top_left, path_left, right)`` as figure fractions: where the column panels and the path panels start and where
    every panel ends."""
    top_left = 0.17 if narrow else 0.08
    return top_left, max(0.12, Y_AXIS_IN / width), 1 - EDGE_IN / width


def _path_grid(n: int, width: float, narrow: bool) -> tuple[int, int, float]:
    """``(rows, columns, side_in)`` of *n* path panels: one column on a narrow figure, else as many as the width holds, at
    most :data:`MAX_COLUMNS`; *side_in* is the side of each panel's square in inches."""
    if n == 0:
        return 0, 0, 0.0
    _top_left, left, right = _edges(width, narrow)
    cols = 1 if narrow else max(1, min(n, MAX_COLUMNS, int(width // PATH_PANEL_IN)))
    side = min(PATH_SIDE_MAX_IN, width * (right - left) / (cols + (cols - 1) * PATH_WSPACE))
    return math.ceil(n / cols), cols, side


#: The gap between two path panels in a row, as a fraction of a panel's width.
PATH_WSPACE = 0.35


def motility_height(fig, caption, n_groups: int, warns: bool = False, *, narrow: bool | None = None) -> float:
    """The Motility figure's height in inches for *n_groups* path panels and *caption* at *fig*'s current width."""
    width = fig.get_figwidth()
    narrow = is_narrow(fig, narrow)
    top_rows, _cols = _top_grid(narrow)
    path_rows, _cols, side = _path_grid(n_groups, width, narrow)
    paths = path_rows * side + max(0, path_rows - 1) * PATH_GAP_IN + PATH_BOTTOM_IN if path_rows else 0.0
    block = sum(len(w) for w in _wrapped(fig, caption, warns))
    return (MOTILITY_TOP_IN + top_rows * (MOTILITY_PANEL_IN + MOTILITY_GAP_IN) + paths
            + CAPTION_BASE_IN + CAPTION_LINE_IN * block)


def _under_columns_in(column_axes, shown, side: float) -> float:
    """The room in inches a row of column panels needs under it before the first row of path panels: the ticks, the
    tallest group label (a name, its note and the line it gains when drawn from some of its wells, each wrapped), the
    path panel's title pad and its title. Counted in lines at ``LINE_EM`` of the type size, which is more than any face
    takes, so a label clears the title below it whichever font matplotlib draws in: matplotlib's default face is taller
    and wider than the bundled Inter, and with a fixed ``MOTILITY_GAP_IN`` a seven-line label touched the title."""
    label_lines = max((t.get_text().count("\n") + 1 for ax in column_axes for t in ax.get_xticklabels()
                       if t.get_text()), default=1)
    title_lines = max((len(textwrap.wrap(f"Paths · {name}", _chars(side + EDGE_IN, theme.PlotType.emph))) or 1
                       for name in shown), default=1)
    points = (TICK_ROOM_PT + label_lines * theme.PlotType.caption * LINE_EM + PATH_TITLE_PAD_PT
              + title_lines * theme.PlotType.emph * LINE_EM + UNDER_COLUMNS_SLACK_PT)
    return points / 72


def _axes_in(ax) -> tuple[float, float]:
    """The axes' ``(width, height)`` in inches."""
    box = ax.get_position()
    return box.width * ax.figure.get_figwidth(), box.height * ax.figure.get_figheight()


def _chars(inches: float, size: float) -> int:
    """How many characters of a bold face at *size* points fit in *inches*, at least 4."""
    return max(4, int(inches * 72 / (size * CHAR_EM)))


def _focus_point(ax, kind: str, well: str, track, x: float, v: float) -> None:
    """The focused track's small point in a column panel: the focus colour with a dark edge, over everything."""
    ax.plot([x], [v], marker="o", markersize=SPECK_PT + 2.5, color=theme.Colors.focused_cell,
            markeredgecolor=theme.CPub.label_group, ls="none", zorder=8,
            gid=f"focus:{kind}:{well}:{track}")[0]._aw_no_style_override = True


def _value_panel(ax, kind: str, shown, data, colours, medians, group_values, series, notes, labels, none_text, hits, ink,
                 fg, focus=None) -> None:
    """One value per track, per well and per group, one column per drawn group: a small point for each track (``gid``
    ``point:<WELL>:<track_id>``, a :class:`Hit` of its own), a large point at each well's median, the group's bar at the
    mean of the wells' medians with a whisker for more than one well. A well with no value is *none_text* in its place.
    The focused track's point is drawn last in the focus colour (``focus:<kind>:<WELL>:<track_id>``)."""
    focus = None if focus is None else (focus[0], int(focus[1]))
    wanted = []
    for position, name in enumerate(shown):
        wells = data.group_wells[name]
        colour = colours[name]
        mean, sd, _n = group_values[name]
        _bar(ax, position, mean, sd, fg, f"{kind}:{name}")
        for k, well in enumerate(wells):
            x = _well_x(position, k, len(wells))
            value = medians[well]
            if value is None:
                _ink(ax.text(x, 0.03, none_text, transform=ax.get_xaxis_transform(), rotation=90, ha="center",
                             va="bottom", fontsize=theme.PlotType.small, color=ink, gid=f"none:{kind}:{well}"),
                     muted=True)
                continue
            for i, (track, v) in enumerate(series[well].items()):
                sx = x + ((i * _GOLDEN) % 1 - 0.5) * SPECK_SPREAD
                if (well, int(track)) == focus:
                    wanted.append((well, track, sx, v))
                    continue
                ax.plot([sx], [v], marker="o", markersize=SPECK_PT, color=colour, alpha=0.5, ls="none", zorder=2,
                        gid=f"point:{well}:{track}")
                hits.append(Hit((well, int(track)), ax, np.array([[sx, v]]), (data.first_timepoint[well][int(track)],)))
            ax.plot([x], [value], marker="o", markersize=DOT_PT, color=colour, ls="none", zorder=5,
                    gid=f"well:{kind}:{well}")
    for well, track, sx, v in wanted:
        _focus_point(ax, kind, well, track, sx, v)
        hits.append(Hit((well, int(track)), ax, np.array([[sx, v]]), (data.first_timepoint[well][int(track)],)))
    column_in = _axes_in(ax)[0] / max(1, len(shown))
    chars = min(14, _chars(column_in, theme.PlotType.caption))
    ax.set_xticks(range(len(shown)))
    ax.set_xticklabels([_column_label(name, notes.get(name), labels.group_lines.get(name), chars) for name in shown],
                       fontsize=theme.PlotType.caption)
    ax.set_xlim(-0.6, len(shown) - 0.4)
    ax.grid(False, axis="x")
    mark_column_names(ax)


def _spread(wanted: list[float], heights: list[float], low: float, high: float) -> list[float]:
    """Centres for labels *heights* tall that want to be at *wanted* (axes fractions), none closer than the two labels'
    half heights and all inside ``[low, high]``: sorted by want, pushed up where they touch, then back down from *high*."""
    order = sorted(range(len(wanted)), key=lambda i: wanted[i])
    put = {}
    previous = None
    for i in order:
        y = max(wanted[i], low + heights[i] / 2)
        if previous is not None:
            y = max(y, put[previous] + (heights[previous] + heights[i]) / 2)
        put[i] = y
        previous = i
    following = None
    for i in reversed(order):
        y = min(put[i], high - heights[i] / 2)
        if following is not None:
            y = min(y, put[following] - (heights[following] + heights[i]) / 2)
        put[i] = y
        following = i
    return [put[i] for i in range(len(wanted))]


def _msd_panel(ax, shown, data, colours, labels, fg, ink, narrow: bool) -> None:
    """Mean squared displacement against lag: a thin line per well, a thick one per group named at its end.

    The names are wrapped and sit inside the axes, to the right of the curves, apart from each other and from the notes
    at the top left; a group drawn from fewer wells than it has says how many. A well with no curve is named in a note.
    """
    size = theme.PlotType.small
    width_in, height_in = _axes_in(ax)
    top = 0.0
    ends, missing = [], []
    for name in shown:
        colour = colours[name]
        for well in data.group_wells[name]:
            curve = data.msd[well]
            if curve is None:
                missing.append(well)
                continue
            _weighted(ax.plot(curve[0], curve[1], color=colour, lw=WELL_PT, alpha=0.75, zorder=2,
                              gid=f"well:msd:{well}")[0], WELL_PT)
            top = max(top, float(np.nanmax(curve[1])))
        curve = data.msd_curve[name]
        if curve is not None:
            _weighted(ax.plot(curve[0], curve[1], color=colour, lw=GROUP_PT, zorder=3,
                              gid=f"group:msd:{name}")[0], GROUP_PT)
            top = max(top, float(np.nanmax(curve[1])))
            made = sum(1 for well in data.group_wells[name] if data.msd[well] is not None)
            ends.append((name, colour, curve[0][-1], curve[1][-1], made, len(data.group_wells[name])))
    ax.margins(x=0.0)
    ax.set_ylim(0, top * MSD_HEADROOM if top > 0 else 1.0)
    low, high = ax.get_xlim()
    texts = []
    for name, _colour, _x, _y, made, total in ends:
        lines = textwrap.wrap(name, _chars(width_in * 0.3, size)) or [name]
        if made < total:
            lines.append(f"mean of {made} of {caption_compute.plural(total, 'well')}")
        texts.append(lines)
    if texts:
        room = (max(len(line) for lines in texts for line in lines) * CHAR_EM * size / 72 + 0.1) / width_in
        room = min(room, 0.5)
        ax.set_xlim(low, high + (high - low) * room / (1 - room))
    heights = [len(lines) * size * LINE_EM / 72 / height_in for lines in texts]
    wanted = [e[3] / (top * MSD_HEADROOM) if top > 0 else 0.5 for e in ends]
    for (name, colour, x, _y, _made, _total), lines, y in zip(ends, texts, _spread(wanted, heights, 0.0, 0.84)
                                                              if ends else []):
        _paired_name(ax.annotate("\n".join(lines), (x, y), xycoords=ax.get_xaxis_transform(), xytext=(5, 0),
                                 textcoords="offset points", va="center", fontsize=size,
                                 color=_name_ink(ax, colour), fontweight="bold", annotation_clip=False,
                                 gid=f"end:msd:{name}"), ax, colour)
    chars = _chars(width_in, size) - 2
    note = textwrap.wrap("Thick: group mean of wells · thin: wells", chars)
    line = size * LINE_EM / 72 / height_in
    _ink(ax.text(0.02, 0.97, "\n".join(note), transform=ax.transAxes, va="top", fontsize=size, color=ink,
                 gid="note:msd"), muted=True)
    if missing:
        named = ", ".join(missing[:4]) + (f" and {len(missing) - 4} more" if len(missing) > 4 else "")
        _ink(ax.text(0.02, 0.97 - line * len(note) - 0.01, "\n".join(textwrap.wrap(f"{named}: no displacement", chars)),
                     transform=ax.transAxes, va="top", fontsize=size, color=ink, gid="none:msd"), muted=True)
    _ink(ax.set_xlabel(labels.x_lag, color=fg))
    # The first lag sits on the left spine (``margins(x=0)``), so its tick label is under the y axis's 0, which is
    # centred on the bottom spine and reaches half its height below it: with matplotlib's 3.5 point pad the two met.
    ax.tick_params(axis="x", pad=MSD_X_TICK_PAD_PT)
    if not narrow:
        _ink(ax.set_ylabel(labels.y_msd, color=fg))


def _path_panel(ax, name, colour, lines, kept, limit, labels, focus, hits, ink, fg, narrow: bool) -> None:
    """One group's paths: each from the cross at its own start, y running down as in the image, the same limits and
    scale in every panel, the focused path last in the focus colour with its name. A vertex with no neighbour (a track
    of one cell, or a piece of a broken path) gets a mark, or nothing of it would be drawn."""
    _ink(ax.plot([0], [0], marker="+", markersize=9, color=ink, ls="none", zorder=4, gid=f"cross:{name}")[0],
         muted=True)
    focused = None
    for line in lines:
        if focus is not None and line.key == tuple(focus):
            focused = line
            continue
        ax.plot(line.x, line.y, color=colour, lw=PATH_PT, alpha=PATH_ALPHA, zorder=2,
                gid=f"path:{line.key[0]}:{line.key[1]}")
        finite = np.isfinite(line.x)
        lone = finite & ~np.r_[False, finite[:-1]] & ~np.r_[finite[1:], False]
        if lone.any():
            ax.plot(line.x[lone], line.y[lone], marker="o", markersize=LONE_PT, color=colour, alpha=PATH_ALPHA + 0.2,
                    ls="none", zorder=2, gid=f"lone:{line.key[0]}:{line.key[1]}")
    for line in lines:
        finite = np.isfinite(line.x)
        hits.append(Hit(line.key, ax, np.column_stack([line.x, line.y])[finite], line.timepoints))
    if focused is not None:
        _draw_focus(ax, focused.key, focused.x, focused.y, ink, fg)
    ax.set_xlim(-limit, limit)
    ax.set_ylim(limit, -limit)
    ax.set_aspect("equal", adjustable="box")
    width_in = _axes_in(ax)[0]
    title = "\n".join(textwrap.wrap(f"Paths · {name}", _chars(width_in + EDGE_IN, theme.PlotType.emph)))
    _ink(ax.set_title(title, fontsize=theme.PlotType.emph, fontweight="bold", loc="left", color=fg, pad=PATH_TITLE_PAD_PT))
    partial = labels.group_lines.get(name)
    corner = f"{len(lines)} of {caption_compute.plural(kept, 'path')}" + (f" · {partial}" if partial else "")
    _ink(ax.text(0.98, 0.98, "\n".join(textwrap.wrap(corner, _chars(width_in, theme.PlotType.small) - 2)),
                 transform=ax.transAxes, ha="right", va="top", multialignment="right", fontsize=theme.PlotType.small,
                 color=ink, gid=f"corner:{name}"), muted=True)
    _ink(ax.set_xlabel(labels.x_path.replace(" from start", "") if narrow else labels.x_path, color=fg))
    if not narrow:
        _ink(ax.set_ylabel(labels.y_path, color=fg))


def _path_limit(data, shown) -> float:
    """The half-width every path panel is drawn to: the furthest any drawn path goes from its start, with a margin."""
    reach = [np.nanmax(np.abs(np.r_[line.x, line.y])) for name in shown for line in data.paths.get(name, [])
             if np.isfinite(line.x).any()]
    top = max(reach, default=0.0)
    return (top if top > 0 else 1.0) * 1.08


def draw_motility(fig, data, groups, *, colours: dict, labels: MotilityLabels, focus=None,
                  height_in: float | None = None, narrow: bool | None = None) -> list[Hit]:
    """Draw the Motility view onto *fig* and return a :class:`Hit` per small point and per path.

    *data* is :class:`motility_compute.MotilityData`, *groups* ``[(name, [wells])]`` and *colours* each group's colour by
    name. Above, the speed and straightness of each track as column plots and the mean squared displacement against lag
    (one column on a figure narrower than ``NARROW_IN``); below, one panel of paths per group (one column there too). A
    group with no usable well is not drawn. The focused track is drawn last in every panel it has a mark in. The figure is
    laid out in inches for *height_in* (:func:`motility_height` when not given). The caller ends the redraw with the
    style pass.
    """
    fig.clear()
    # Two grids, one over the other, laid out in inches: the phone's layout engine solves them apart and draws one over the
    # other (``plot_style.OWN_LAYOUT``).
    # heavy: would load PySide6
    from review.core.plot_style import OWN_LAYOUT

    narrow = is_narrow(fig, narrow)
    setattr(fig, OWN_LAYOUT, narrow)
    shown = [name for name, _wells in groups if name in data.group_wells]
    width = fig.get_figwidth()
    total = height_in or motility_height(fig, labels.caption, len(shown), labels.warns, narrow=narrow)
    wrapped = _wrapped(fig, labels.caption, labels.warns)
    block = sum(len(w) for w in wrapped)
    top_rows, top_cols = _top_grid(narrow)
    path_rows, path_cols, side = _path_grid(len(shown), width, narrow)
    top_left, path_left, right = _edges(width, narrow)
    head = MOTILITY_TOP_IN + top_rows * MOTILITY_PANEL_IN + (top_rows - 1) * MOTILITY_GAP_IN
    top_grid = fig.add_gridspec(top_rows, top_cols, left=top_left, right=right, top=1 - MOTILITY_TOP_IN / total,
                                bottom=1 - head / total, wspace=0.42, hspace=MOTILITY_GAP_IN / MOTILITY_PANEL_IN)
    axes = [fig.add_subplot(top_grid[i]) for i in range(3)]
    ax_speed, ax_straight, ax_msd = axes
    hits: list[Hit] = []
    ink = fg = theme.CPub.text_muted
    # On a phone a label turned on its side takes the width a panel has: the unit is written in the panel's title instead.
    titles = ((labels.y_speed, "Straightness (net ÷ path)", f"Displacement · {labels.y_msd}") if narrow
              else ("Speed", "Straightness", "Displacement"))
    for ax, title in zip(axes, titles):
        _theme_axes(ax)
        _bg, fg, ink = _inks(ax)
        ax.grid(alpha=0.3)
        _ink(ax.set_title(title, fontsize=theme.PlotType.emph, fontweight="bold", loc="left", color=fg, pad=10))
    _value_panel(ax_speed, "speed", shown, data, colours, data.speed_median, data.speed_value, data.speed,
                 labels.speed_notes, labels, "no speed", hits, ink, fg, focus)
    if not narrow:
        _ink(ax_speed.set_ylabel(labels.y_speed, color=fg))
    ax_speed.set_ylim(bottom=0)
    _value_panel(ax_straight, "straightness", shown, data, colours, data.straightness_median, data.straightness_value,
                 data.straightness, labels.straightness_notes, labels, "no straightness", hits, ink, fg, focus)
    if not narrow:
        _ink(ax_straight.set_ylabel("Straightness (net ÷ path)", color=fg))
    ax_straight.set_ylim(0, 1.02)
    _msd_panel(ax_msd, shown, data, colours, labels, fg, ink, narrow)
    if shown:
        limit = _path_limit(data, shown)
        bottom_in = CAPTION_BASE_IN + CAPTION_LINE_IN * block + PATH_BOTTOM_IN
        path_right = path_left + (path_cols + (path_cols - 1) * PATH_WSPACE) * side / width
        # On a desk the row above the paths is the two column panels, whose group names can run to many lines; on a
        # narrow figure it is the displacement panel, whose ticks and label are two.
        gap = MOTILITY_GAP_IN if narrow else max(MOTILITY_GAP_IN, _under_columns_in((ax_speed, ax_straight), shown, side))
        path_grid = fig.add_gridspec(path_rows, path_cols, left=path_left, right=path_right,
                                     top=1 - (head + gap) / total, bottom=bottom_in / total,
                                     wspace=PATH_WSPACE, hspace=PATH_GAP_IN / side)
        for i, name in enumerate(shown):
            ax = fig.add_subplot(path_grid[i])
            _theme_axes(ax)
            _bg, fg, ink = _inks(ax)
            ax.grid(alpha=0.3)
            _path_panel(ax, name, colours[name], data.paths[name], data.path_kept[name], limit, labels, focus, hits,
                        ink, fg, narrow)
    y = (CAPTION_BASE_IN * 0.25 + CAPTION_LINE_IN * block) / total
    for k, lines in enumerate(wrapped):
        _caption_text(fig, y, lines, k, warns=labels.warns, ink=ink)
        y -= CAPTION_LINE_IN * len(lines) / total
    return hits
