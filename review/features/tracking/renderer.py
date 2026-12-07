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
