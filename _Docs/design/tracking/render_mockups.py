"""Render the Tracking page mockups (``renders/*.png``) from ``fixture.npz``.

Run from the repository root::

    QT_QPA_PLATFORM=offscreen python _Docs/design/tracking/render_mockups.py

A design aid, not application code: nothing imports it and it imports nothing from ``tests/``. ``DESIGN.md``
beside it is the plan these pictures illustrate.

**What is real and what is mocked.** Each case starts the real window (``allwell.AllWellApp``) on a small
made-up dataset and adds one page to it, *Tracking*, through the feature registry, as the real page will be
added. So the title bar, the rail, the rail plate, the page tabs, the control band with its
Data / Appearance / Detail / Share group, the inspector, the plot card and its toolbar, the empty-state
placeholder, the notices and the whole phone layout (bottom bar, Controls sheet) are the application's own
widgets under its own theme. What is mocked is everything the page itself would compute or own: the figures
are drawn here from the fixture, the controls are wired to nothing, the track viewer is a plain widget built
for the picture, and the dataset's wells and sample groups are invented (see ``DESIGN.md``, *The data in the
renders*).

The desk and the phone are rendered in two child processes, each on an offscreen screen of the right size at
a device pixel ratio of 2 (``QT_QPA_PLATFORM=offscreen:configfile=…``), because a full window does not tear
down cleanly in-process and Qt places what it positions itself against the real screen.
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
OUT = HERE / "renders"
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

DESK = (1440, 900)
PHONE = (432, 936)

# ── the data in the renders ──────────────────────────────────────────────────────────────────────────────────────────

UM_PER_PX = 0.645
H_PER_FRAME = 0.5
FATES = ("divided", "present at end", "left the field", "lost")
#: Dose runs across the plate's columns and the replicates down its rows, so each group takes its colour from row A.
WELLS = ("A01", "B01", "C01", "A02", "B02", "C02", "A03", "B03", "C03")
UNTRACKED = "A04"
#: (name, wells, speed factor, cycle-length factor, intensity factor, share of divisions kept). The first group is
#: the field as measured; the other two are the same cells scaled, so the pictures have something to compare.
GROUPS = (("Vehicle", WELLS[0:3], 1.0, 1.0, 1.0, 1.0),
          ("10 nM", WELLS[3:6], 0.85, 1.12, 0.93, 0.85),
          ("100 nM", WELLS[6:9], 0.62, 1.30, 0.84, 0.55))
MEASUREMENT = "GFP mean intensity (a.u.)"
MIN_FRAMES = 4            # "Shortest track": 2 h
MIN_CYCLE_H = 4.0         # "Shortest cycle counted"
MSD_MIN_FRAMES = 10       # tracks shorter than this are left out of the displacement curve
MAX_LAG = 20
TICK_PT = 8.5             # tick labels and notes; axis labels are 9 pt and panel titles 11 pt
LINE_CAP = 300            # thin lines drawn at most, over all panels
PATH_CAP = 60             # paths drawn at most, per group


@dataclass
class Data:
    """The fixture, unpacked: one row per track (parallel arrays) and every cell's position and intensity."""

    ident: np.ndarray
    parent: np.ndarray
    root: np.ndarray
    gen: np.ndarray
    start: np.ndarray
    end: np.ndarray
    fate: np.ndarray
    well: np.ndarray            # index into WELLS
    group: np.ndarray           # index into GROUPS
    speed: np.ndarray           # µm per hour
    straight: np.ndarray
    path_um: np.ndarray
    net_um: np.ndarray
    cycle_h: np.ndarray         # NaN unless born and divided
    offset: np.ndarray          # first cell of each track in y / x / inten
    y: np.ndarray
    x: np.ndarray
    inten: np.ndarray
    frames: np.ndarray          # the focused track's crops, uint8
    outlines: np.ndarray
    window: tuple[float, float]
    kin: dict = field(default_factory=dict)      # track id -> (crop, outline)
    focus: int = 0
    n_frames: int = 0

    @property
    def n(self) -> np.ndarray:
        return self.end.astype(int) - self.start.astype(int) + 1

    def row(self, track: int) -> int:
        return int(np.nonzero(self.ident == track)[0][0])

    def cells(self, row: int) -> slice:
        return slice(int(self.offset[row]), int(self.offset[row]) + int(self.n[row]))

    def matrix(self, *, since_birth: bool = False) -> np.ndarray:
        """Intensity, one row per track and one column per frame (or per frame since the track began)."""
        out = np.full((len(self.ident), self.n_frames), np.nan)
        for r in range(len(self.ident)):
            first = 0 if since_birth else int(self.start[r])
            out[r, first:first + self.n[r]] = self.inten[self.cells(r)]
        return out


def load() -> Data:
    z = np.load(HERE / "fixture.npz")
    start, end = z["t_start"].astype(int), z["t_end"].astype(int)
    n = end - start + 1
    well = z["t_well"].astype(int)
    group = well // 3
    speed_f = np.array([g[2] for g in GROUPS])[group]
    path = z["t_path"] * UM_PER_PX * speed_f
    net = z["t_net"] * UM_PER_PX * speed_f
    with np.errstate(divide="ignore", invalid="ignore"):
        speed = np.where(n > 1, path / (np.maximum(n - 1, 1) * H_PER_FRAME), np.nan)
        straight = np.where(path > 0, net / path, np.nan)
    born = z["t_parent"] > 0
    cycle = np.where(born & (z["t_fate"] == 0), n * H_PER_FRAME * np.array([g[3] for g in GROUPS])[group], np.nan)
    inten = np.cumsum(z["d_int"].astype(float)) * np.repeat(np.array([g[4] for g in GROUPS])[group], n)
    shape = tuple(int(v) for v in z["v_shape"])
    k_shape = (len(z["k_ids"]), shape[1], shape[2])
    k_outline = np.unpackbits(z["k_outline"])[:int(np.prod(k_shape))].reshape(k_shape).astype(bool)
    return Data(
        ident=z["t_id"].astype(int), parent=z["t_parent"].astype(int), root=z["t_root"].astype(int),
        gen=z["t_gen"].astype(int), start=start, end=end, fate=z["t_fate"].astype(int), well=well, group=group,
        speed=speed, straight=straight, path_um=path, net_um=net, cycle_h=cycle,
        offset=np.concatenate([[0], np.cumsum(n)[:-1]]),
        y=np.cumsum(z["d_y"].astype(float)) / 4, x=np.cumsum(z["d_x"].astype(float)) / 4, inten=inten,
        frames=z["v_frames"], window=(float(z["v_range"][0]), float(z["v_range"][1])),
        outlines=np.unpackbits(z["v_outline"])[:int(np.prod(shape))].reshape(shape).astype(bool),
        kin={int(k): (z["k_frames"][i], k_outline[i]) for i, k in enumerate(z["k_ids"])},
        focus=int(z["meta"][3]), n_frames=int(z["meta"][0]))


def hours(frame: float) -> str:
    return f"{frame * H_PER_FRAME:.1f} h"


# ── figures ──────────────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class Ink:
    bg: str
    fg: str
    muted: str
    grid: str
    spine: str
    focus: str
    warn: str
    groups: tuple[str, ...]


def ink(group_colours: tuple[str, ...]) -> Ink:
    from ui import theme
    from widgets.plot_card import plot_tokens

    bg, fg, muted, grid, spine = plot_tokens("screen")
    return Ink(bg, fg, muted, grid, spine, theme.Colors.focused_cell, theme.Colors.warn, group_colours)


def style(ax, k: Ink, *, grid: bool = True) -> None:
    from widgets.plot_card import apply_axes_style

    apply_axes_style(ax, "screen")
    ax.grid(grid, color=k.grid, linewidth=0.6)
    ax.tick_params(length=3, labelsize=TICK_PT)


def footer(fig, k: Ink, lines: list[str], *, warnings: tuple[str, ...] = (), size: float = 8.5,
           left: float = 0.055) -> float:
    """Write the figure's counts at its foot, warnings first, and return the bottom margin they need."""
    width_in, height_in = fig.get_size_inches()
    chars = max(40, int(width_in * (1 - 2 * left) * 72 / (size * 0.44)))
    rows = [(row, True) for line in warnings for row in textwrap.wrap(line, chars)]
    rows += [(row, False) for line in lines for row in textwrap.wrap(line, chars)]
    pitch = size * 1.55 / 72 / height_in
    y = 0.018 + pitch * (len(rows) - 1)
    for text, warning in rows:
        fig.text(left, y, text, fontsize=size, color=k.warn if warning else k.muted, ha="left", va="baseline")
        y -= pitch
    return 0.018 + pitch * len(rows) + 0.1 * (5.0 / height_in)


def stroke(k: Ink, width: float = 2.0):
    from matplotlib import patheffects

    return [patheffects.withStroke(linewidth=width, foreground=k.bg)]


def group_wells(g: int) -> range:
    return range(3 * g, 3 * g + 3)


def draw_traces(fig, d: Data, k: Ink, *, since_birth: bool = False, together: bool = False, stacked: bool = False,
                focus: bool = True, cursor: float | None = None, missing: str = "") -> None:
    """Traces: one thin line per track, the wells' means, the group's mean of them with its band."""
    from matplotlib.lines import Line2D

    m = d.matrix(since_birth=since_birth)
    born = d.parent > 0
    keep = (d.n >= MIN_FRAMES) & (born if since_birth else True)
    one_frame, short = int((d.n == 1).sum()), int(((d.n > 1) & (d.n < MIN_FRAMES)).sum())
    unborn = int(((d.n >= MIN_FRAMES) & ~born).sum()) if since_birth else 0
    rng = np.random.default_rng(1)
    drawn = np.zeros(len(d.ident), bool)
    for g in range(len(GROUPS)):
        rows = np.nonzero(keep & (d.group == g))[0]
        drawn[rng.choice(rows, min(len(rows), LINE_CAP // len(GROUPS)), replace=False)] = True
    x = np.arange(d.n_frames) * H_PER_FRAME
    panels = 1 if together else len(GROUPS)
    lines = [f"{int(drawn.sum())} of {int(keep.sum())} tracks drawn: a random sample that stays the same on a "
             f"redraw. The means use all {int(keep.sum())}.",
             f"{len(d.ident) - int(keep.sum())} tracks left out: {one_frame} one frame long, {short} shorter than "
             f"{hours(MIN_FRAMES)}" + (f", {unborn} with no birth in the movie." if since_birth else "."),
             "Thick line: the mean of the group's well means (n = 3 wells). Band: ± SD across wells. "
             "Thin lines: single tracks."]
    if since_birth:
        lines.append("Time since birth starts each track at the division that made it. "
                     "A mean stops where fewer than 5 tracks of a well remain.")
    warnings = (missing,) if missing else ()
    bottom = footer(fig, k, lines, warnings=warnings, left=0.1 if stacked else 0.055)
    grid = fig.add_gridspec(panels if stacked else 1, 1 if stacked else panels, left=0.16 if stacked else 0.055,
                            right=0.97 if stacked else 0.985, top=0.87 if stacked else 0.86, bottom=bottom,
                            wspace=0.06, hspace=0.32)
    axes = [fig.add_subplot(grid[i]) for i in range(panels)]
    lo, hi = np.nanpercentile(m[keep], [0.5, 99.7])
    for g, (name, _wells, *_rest) in enumerate(GROUPS):
        ax = axes[0 if together else g]
        colour = k.groups[g]
        for r in np.nonzero(drawn & (d.group == g))[0]:
            ax.plot(x, m[r], color=colour, linewidth=0.5, alpha=0.16 if together else 0.22, zorder=1)
        means = []
        for w in group_wells(g):
            rows = m[keep & (d.well == w)]
            count = np.isfinite(rows).sum(axis=0)
            with np.errstate(invalid="ignore"):
                mean = np.where(count >= (5 if since_birth else 1), np.nansum(rows, axis=0) / np.maximum(count, 1),
                                np.nan)
            means.append(mean)
            if not together:
                ax.plot(x, mean, color=colour, linewidth=1.0, alpha=0.95, zorder=3, path_effects=stroke(k, 2.2))
        means = np.array(means)
        whole = np.isfinite(means).all(axis=0)
        centre = np.where(whole, means.mean(axis=0), np.nan)
        spread = np.where(whole, means.std(axis=0, ddof=1), np.nan)
        ax.fill_between(x, centre - spread, centre + spread, color=colour, alpha=0.28, linewidth=0, zorder=4)
        ax.plot(x, centre, color=colour, linewidth=2.6, zorder=5, path_effects=stroke(k, 4.4))
        if not together:
            ax.set_title(name, loc="left", fontsize=11, fontweight="bold", color=k.fg, pad=16)
            ax.text(0, 1.015, f"3 wells · {int((keep & (d.group == g)).sum())} tracks", transform=ax.transAxes,
                    fontsize=8.5, color=k.muted, va="bottom")
    for i, ax in enumerate(axes):
        style(ax, k)
        ax.set_ylim(lo - 0.04 * (hi - lo), hi)
        ax.set_xlim(0, (31.0 if since_birth else x[-1]))
        if stacked:
            ax.set_ylabel(MEASUREMENT if i == panels // 2 else "", fontsize=9)
            ax.tick_params(labelbottom=i == panels - 1)
        else:
            ax.tick_params(labelleft=i == 0)
        if not stacked or i == panels - 1:
            ax.set_xlabel("Time since birth (h)" if since_birth else "Time (h)", fontsize=9)
    if not stacked:
        axes[0].set_ylabel(MEASUREMENT, fontsize=9)
    if focus:
        r = d.row(d.focus)
        ax = axes[0]
        first = 0 if since_birth else d.start[r]
        fx, fy = x[first:first + d.n[r]], m[r][first:first + d.n[r]]
        ax.plot(fx, fy, color=k.focus, linewidth=2.0, zorder=8, path_effects=stroke(k, 4.0))
        ax.plot(fx[0], fy[0], marker="o", color=k.focus, markersize=6, zorder=9, markeredgecolor=k.bg)
        ax.plot(fx[-1], fy[-1], marker="D", color=k.focus, markersize=6, zorder=9, markeredgecolor=k.bg)
        ax.annotate(f"{WELLS[d.well[r]]} · #{d.focus}", (fx[-1], fy[-1]), xytext=(8, 8), textcoords="offset points",
                    color=k.focus, fontsize=9, fontweight="bold", zorder=10, path_effects=stroke(k, 3.0))
        if cursor is not None:
            at = cursor - (d.start[r] if since_birth else 0)
            ax.axvline(at * H_PER_FRAME, color=k.fg, linewidth=0.9, linestyle=(0, (4, 3)), zorder=7)
            ax.plot(at * H_PER_FRAME, m[r][int(at)], marker="o", markersize=9, markerfacecolor="none",
                    markeredgecolor=k.fg, markeredgewidth=1.4, zorder=10)
            ax.text(at * H_PER_FRAME, 1.0, f" {hours(cursor)}", transform=ax.get_xaxis_transform(), color=k.fg,
                    fontsize=8.5, va="top", ha="left", path_effects=stroke(k, 3.0))
    key = [Line2D([], [], color=k.muted, linewidth=0.6, alpha=0.7, label="Single track"),
           Line2D([], [], color=k.muted, linewidth=2.6, label="Group mean ± SD of wells")]
    if not together:
        key.insert(1, Line2D([], [], color=k.muted, linewidth=1.0, label="Well mean"))
    else:
        key = [Line2D([], [], color=k.groups[g], linewidth=2.6, label=f"{GROUPS[g][0]} (3 wells)")
               for g in range(len(GROUPS))] + key[:1]
    if focus:
        key.append(Line2D([], [], color=k.focus, linewidth=2.0, marker="D", markersize=5,
                          label="Focused track (● start, ◆ end)"))
    fig.legend(handles=key, loc="upper right", bbox_to_anchor=(0.985, 0.995), ncols=2 if stacked else len(key),
               fontsize=8.5, labelcolor=k.muted, handlelength=2.2, columnspacing=1.6)


#: How a track's end is drawn, wherever an end is drawn: a shape, never a colour alone.
FATE_MARK = {0: None, 1: (">", "Present at end"), 2: ("s", "Left the field"), 3: ("x", "Lost")}


def draw_lineage(fig, d: Data, k: Ink, *, cursor: float | None = None) -> None:
    """Lineage: time along x, one branch per track, forks at divisions, the branch coloured by the measurement."""
    from matplotlib.collections import LineCollection
    from matplotlib.lines import Line2D

    root = d.root[d.row(d.focus)]
    rows = [int(r) for r in np.nonzero(d.root == root)[0]]
    kids = {r: [c for c in rows if d.parent[c] == d.ident[r]] for r in rows}
    level: dict[int, float] = {}
    leaves = iter(range(len(rows)))

    def place(r: int) -> float:
        level[r] = float(next(leaves)) if not kids[r] else float(np.mean([place(c) for c in kids[r]]))
        return level[r]

    place(d.row(int(root)))
    n_leaves = sum(1 for r in rows if not kids[r])
    values = np.concatenate([d.inten[d.cells(r)] for r in rows])
    lo, hi = np.percentile(values, [2, 98])
    ends = {name: sum(1 for r in rows if d.fate[r] == f) for f, name in enumerate(FATES)}
    bottom = footer(fig, k, [
        f"Lineage {root} in {WELLS[d.well[rows[0]]]} · field 1: {len(rows)} tracks over "
        f"{int(d.gen[rows].max()) + 1} generations, {ends['divided']} divisions. Ends: {ends['present at end']} "
        f"present at end, {ends['lost']} lost, {ends['left the field']} left the field.",
        "A branch is one track; it forks where the cell divided. Lost means the link ends: a missed link, a missed "
        "segmentation, or death, which tracking cannot tell apart.",
        "Colour runs over the 2nd to 98th percentile of this lineage's values."])
    ax = fig.add_axes((0.055, bottom, 0.855, 0.86 - bottom))
    style(ax, k, grid=False)
    ax.grid(True, axis="x", color=k.grid, linewidth=0.6)
    for r in rows:
        t = (d.start[r] + np.arange(d.n[r])) * H_PER_FRAME
        v = d.inten[d.cells(r)]
        yy = level[r]
        if r == d.row(d.focus):
            ax.plot([t[0], t[-1] + H_PER_FRAME], [yy, yy], color=k.focus, linewidth=11, solid_capstyle="butt",
                    zorder=2)
        pts = np.column_stack([np.append(t, t[-1] + H_PER_FRAME), np.full(len(t) + 1, yy)])
        segs = LineCollection(np.stack([pts[:-1], pts[1:]], axis=1), array=v, cmap="viridis", linewidths=6,
                              capstyle="butt", zorder=3)
        segs.set_clim(lo, hi)
        ax.add_collection(segs)
        for c in kids[r]:
            ax.plot([t[-1] + H_PER_FRAME] * 2, [yy, level[c]], color=k.muted, linewidth=1.2, zorder=1)
        mark = FATE_MARK[int(d.fate[r])]
        if mark:
            ax.plot(t[-1] + H_PER_FRAME + 0.45, yy, marker=mark[0], color=k.fg, markersize=7, markeredgewidth=1.6,
                    markerfacecolor="none" if mark[0] != "x" else k.fg, zorder=4, clip_on=False)
        focused = r == d.row(d.focus)
        ax.text(t[0] + 0.35, yy - 0.2, f"#{d.ident[r]}", fontsize=9 if focused else 8, va="bottom",
                color=k.focus if focused else k.muted, fontweight="bold" if focused else "normal")
    if cursor is not None:
        ax.axvline(cursor * H_PER_FRAME, color=k.fg, linewidth=0.9, linestyle=(0, (4, 3)), zorder=5)
        ax.text(cursor * H_PER_FRAME, 1.0, f" {hours(cursor)}", transform=ax.get_xaxis_transform(), color=k.fg,
                fontsize=8.5, va="bottom", ha="left")
    ax.set_xlim(0, d.n_frames * H_PER_FRAME + 1.2)
    ax.set_ylim(n_leaves - 0.4, -0.75)
    ax.set_yticks([])
    ax.spines["left"].set_visible(False)
    ax.set_xlabel("Time (h)", fontsize=9)
    bar = fig.colorbar(segs, cax=fig.add_axes((0.93, bottom + 0.08, 0.012, 0.6 - bottom)))
    head = MEASUREMENT.replace(" mean ", " mean\n", 1) if " mean " in MEASUREMENT else MEASUREMENT
    fig.text(0.985, 0.68 + 0.02, head, fontsize=8, color=k.muted, ha="right", va="bottom", linespacing=1.15)
    bar.ax.tick_params(colors=k.muted, labelsize=8, length=3)
    bar.outline.set_edgecolor(k.spine)
    key = [Line2D([], [], color=k.fg, marker=m, markersize=7, markeredgewidth=1.6, linestyle="none",
                  markerfacecolor="none" if m != "x" else k.fg, label=label) for m, label in
           (FATE_MARK[1], FATE_MARK[2], FATE_MARK[3])]
    key.append(Line2D([], [], color=k.focus, linewidth=6, label="Focused track"))
    fig.legend(handles=key, loc="upper right", bbox_to_anchor=(0.985, 0.995), ncols=len(key), fontsize=8.5,
               labelcolor=k.muted, columnspacing=1.6, handletextpad=0.8)
    fig.text(0.055, 0.925, f"Lineage {root} · {WELLS[d.well[rows[0]]]} · field 1", fontsize=11, fontweight="bold",
             color=k.fg)


def dot_panel(ax, k: Ink, per_well: list[list[float]], specks: list[np.ndarray], notes: list[str], *,
              ylabel: str, title: str, names: list[str] | None = None) -> None:
    """One value per well as a point, the group's mean of them as a bar with ± SD, single tracks as specks."""
    rng = np.random.default_rng(3)
    for g, values in enumerate(per_well):
        colour = k.groups[g]
        if len(specks[g]):
            ax.scatter(g + rng.uniform(-0.3, 0.3, len(specks[g])), specks[g], s=7, color=colour, alpha=0.4,
                       linewidths=0, zorder=1)
        values = np.asarray(values, float)
        values = values[np.isfinite(values)]
        if len(values) > 1:
            mean, sd = values.mean(), values.std(ddof=1)
            ax.plot([g - 0.34, g + 0.34], [mean, mean], color=k.fg, linewidth=2.0, zorder=3)
            ax.errorbar(g, mean, yerr=sd, color=k.fg, linewidth=1.4, capsize=5, capthick=1.4, zorder=3)
        ax.scatter(g + np.linspace(-0.16, 0.16, len(values)) if len(values) > 1 else [g], values, s=62,
                   color=colour, edgecolors=k.bg, linewidths=1.3, zorder=4)
    style(ax, k)
    ax.grid(False, axis="x")
    ax.set_xlim(-0.6, len(per_well) - 0.4)
    ax.set_xticks(range(len(per_well)))
    ax.set_xticklabels([f"{n}\n{note}" for n, note in zip(names or [g[0] for g in GROUPS], notes)], fontsize=8.5)
    ax.set_ylabel(ylabel, fontsize=9)
    ax.set_title(title, loc="left", fontsize=11, fontweight="bold", color=k.fg, pad=10)


def draw_divisions(fig, d: Data, k: Ink, *, lost_wells: tuple[int, ...] = (), missing: str = "") -> None:
    rng = np.random.default_rng(5)
    kept = rng.uniform(size=len(d.ident)) < np.array([g[5] for g in GROUPS])[d.group]
    divided = (d.fate == 0) & kept
    alive = ~np.isin(d.well, lost_wells)
    cycle = np.where(divided & alive, d.cycle_h, np.nan)
    too_short = int((cycle < MIN_CYCLE_H).sum())
    cycle = np.where(cycle >= MIN_CYCLE_H, cycle, np.nan)
    born = (d.parent > 0) & alive
    at_start = (d.start == 0) & alive
    complete, n_born = int(np.isfinite(cycle).sum()), int(born.sum())
    share = complete / max(n_born, 1)
    lines = [f"Cell-cycle length counts only cycles seen from one division to the next: {complete} of {n_born} "
             f"cells born. " + ("Most cycles were cut off by the end of the movie, so this estimate is biased "
                               "short." if share < 0.5 else ""),
             f"{too_short} cycles shorter than {MIN_CYCLE_H:.0f} h left out (most often one division linked as "
             "two).",
             "Bar: the mean of the wells' values, ± SD across wells. Large points: wells (cycle length: each "
             "well's median). Small points: single cycles."]
    bottom = footer(fig, k, lines, warnings=(missing,) if missing else ())
    grid = fig.add_gridspec(1, 3, left=0.055, right=0.985, top=0.9, bottom=bottom + (0.06 if lost_wells else 0.035),
                            wspace=0.3,
                            width_ratios=(1, 1.25, 1))
    names = [g[0] + (f"\n{3 - sum(1 for w in group_wells(i) if w in lost_wells)} of 3 wells"
                     if any(w in lost_wells for w in group_wells(i)) else "") for i, g in enumerate(GROUPS)]
    wells = [[w for w in group_wells(g) if w not in lost_wells] for g in range(len(GROUPS))]
    dot_panel(fig.add_subplot(grid[0]), k,
              [[np.nanmedian(cycle[d.well == w]) for w in ws] for ws in wells],
              [cycle[(d.group == g) & np.isfinite(cycle)] for g in range(len(GROUPS))],
              [f"{int(np.isfinite(cycle[d.group == g]).sum())} complete\nof {int((born & (d.group == g)).sum())} born"
               for g in range(len(GROUPS))],
              ylabel="Cell-cycle length (h)", title="Cell-cycle length", names=names)
    ax = fig.add_subplot(grid[1])
    x = np.arange(d.n_frames) * H_PER_FRAME
    for g in range(len(GROUPS)):
        curves = []
        for w in wells[g]:
            when = d.end[divided & (d.well == w)] + 1
            curve = np.cumsum(np.bincount(when, minlength=d.n_frames + 1)[:d.n_frames]) / max(
                int((at_start & (d.well == w)).sum()), 1)
            curves.append(curve)
            ax.plot(x, curve, color=k.groups[g], linewidth=0.9, alpha=0.75, drawstyle="steps-post", zorder=2)
        ax.plot(x, np.mean(curves, axis=0), color=k.groups[g], linewidth=2.6, zorder=3, path_effects=stroke(k, 4.4),
                label=GROUPS[g][0])
        ax.annotate(GROUPS[g][0], (x[-1], np.mean(curves, axis=0)[-1]), xytext=(5, 0), textcoords="offset points",
                    color=k.groups[g], fontsize=8.5, va="center", fontweight="bold", annotation_clip=False)
    style(ax, k)
    ax.set_xlim(0, x[-1] + 11)
    ax.set_xlabel("Time (h)", fontsize=9)
    ax.set_ylabel("Divisions per starting cell (cumulative)", fontsize=9)
    ax.set_title("Divisions over time", loc="left", fontsize=11, fontweight="bold", color=k.fg, pad=10)
    ax.text(0.98, 0.03, "Thick: group mean of wells · thin: wells", transform=ax.transAxes, fontsize=8.5,
            color=k.muted, ha="right")
    dot_panel(fig.add_subplot(grid[2]), k,
              [[float((divided & at_start & (d.well == w)).sum()) / max(int((at_start & (d.well == w)).sum()), 1)
                for w in ws] for ws in wells], [np.array([])] * len(GROUPS),
              [f"{int((divided & at_start & (d.group == g)).sum())} of {int((at_start & (d.group == g)).sum())}\n"
               "starting cells" for g in range(len(GROUPS))],
              ylabel="Fraction of starting cells that divided", title="Fraction divided", names=names)
    fig.axes[-1].set_ylim(0, 1.02)


def msd_by_well(d: Data) -> tuple[np.ndarray, np.ndarray]:
    """Mean squared displacement per well and lag (µm²), over tracks of at least ``MSD_MIN_FRAMES`` frames."""
    track = np.repeat(np.arange(len(d.ident)), d.n)
    scale = np.array([g[2] for g in GROUPS])[d.group] ** 2 * UM_PER_PX ** 2
    long = d.n >= MSD_MIN_FRAMES
    out = np.full((len(WELLS), MAX_LAG), np.nan)
    for lag in range(1, MAX_LAG + 1):
        same = track[lag:] == track[:-lag]
        sq = ((d.y[lag:] - d.y[:-lag]) ** 2 + (d.x[lag:] - d.x[:-lag]) ** 2)[same]
        owner = track[lag:][same]
        total = np.bincount(owner, weights=sq, minlength=len(d.ident))
        count = np.bincount(owner, minlength=len(d.ident))
        with np.errstate(invalid="ignore", divide="ignore"):
            per_track = np.where((count > 0) & long, total / count * scale, np.nan)
        for w in range(len(WELLS)):
            out[w, lag - 1] = np.nanmean(per_track[d.well == w])
    return np.arange(1, MAX_LAG + 1) * H_PER_FRAME, out


def draw_motility(fig, d: Data, k: Ink, *, focus: bool = True) -> None:
    moving = d.n >= MIN_FRAMES
    long = d.n >= MSD_MIN_FRAMES
    lines = [f"Speed and straightness: {int(moving.sum())} of {len(d.ident)} tracks; "
             f"{int((~moving).sum())} shorter than {hours(MIN_FRAMES)} left out. Displacement: "
             f"{int(long.sum())} tracks; {int((~long).sum())} shorter than {hours(MSD_MIN_FRAMES)} left out.",
             f"Paths: {PATH_CAP} per group, each drawn from its own start at the cross: a random sample that "
             "stays the same on a redraw. y runs down, as in the image. Positions are drift-corrected.",
             "Bar: the mean of the wells' medians, ± SD across wells (n = 3). Large points: wells. Small points: "
             "single tracks; n is the number of tracks."]
    bottom = footer(fig, k, lines)
    outer = fig.add_gridspec(2, 1, left=0.055, right=0.985, top=0.93, bottom=bottom + 0.03, hspace=0.42,
                             height_ratios=(1, 1.08))
    top = outer[0].subgridspec(1, 3, wspace=0.34)
    for i, (values, label, title) in enumerate(((d.speed, "Speed (µm/h)", "Speed"),
                                                (d.straight, "Straightness (net ÷ path)", "Straightness"))):
        dot_panel(fig.add_subplot(top[i]), k,
                  [[np.nanmedian(values[moving & (d.well == w)]) for w in group_wells(g)]
                   for g in range(len(GROUPS))],
                  [values[moving & (d.group == g) & np.isfinite(values)] for g in range(len(GROUPS))],
                  [f"n = {int((moving & (d.group == g)).sum())}" for g in range(len(GROUPS))],
                  ylabel=label, title=title)
    fig.axes[0].set_ylim(0, np.nanpercentile(d.speed[moving], 99.5))
    fig.axes[1].set_ylim(0, 1.02)
    ax = fig.add_subplot(top[2])
    lag, msd = msd_by_well(d)
    for g in range(len(GROUPS)):
        for w in group_wells(g):
            ax.plot(lag, msd[w], color=k.groups[g], linewidth=0.9, alpha=0.75, zorder=2)
        mean = msd[list(group_wells(g))].mean(axis=0)
        ax.plot(lag, mean, color=k.groups[g], linewidth=2.6, zorder=3, path_effects=stroke(k, 4.4))
        ax.annotate(GROUPS[g][0], (lag[-1], mean[-1]), xytext=(5, 0), textcoords="offset points",
                    color=k.groups[g], fontsize=8.5, va="center", fontweight="bold", annotation_clip=False)
    style(ax, k)
    ax.set_xlim(0, lag[-1] + 2.6)
    ax.set_ylim(0, None)
    ax.set_xlabel("Lag (h)", fontsize=9)
    ax.set_ylabel("Mean squared displacement (µm²)", fontsize=9)
    ax.set_title("Displacement", loc="left", fontsize=11, fontweight="bold", color=k.fg, pad=10)
    paths = outer[1].subgridspec(1, len(GROUPS), wspace=0.1)
    rng = np.random.default_rng(11)
    reach = 62.0
    for g in range(len(GROUPS)):
        ax = fig.add_subplot(paths[g])
        rows = np.nonzero(long & (d.group == g))[0]
        chosen = list(rng.choice(rows, min(PATH_CAP, len(rows)), replace=False))
        if focus and g == d.group[d.row(d.focus)]:
            chosen = [r for r in chosen if r != d.row(d.focus)] + [d.row(d.focus)]
        for r in chosen:
            cells = d.cells(r)
            px = (d.x[cells] - d.x[cells][0]) * UM_PER_PX * GROUPS[g][2]
            py = (d.y[cells] - d.y[cells][0]) * UM_PER_PX * GROUPS[g][2]
            focused = focus and r == d.row(d.focus)
            ax.plot(px, py, color=k.focus if focused else k.groups[g], linewidth=2.0 if focused else 0.7,
                    alpha=1.0 if focused else 0.5, zorder=5 if focused else 2,
                    path_effects=stroke(k, 4.0) if focused else None)
            if focused:
                ax.plot(px[-1], py[-1], marker="D", color=k.focus, markersize=6, markeredgecolor=k.bg, zorder=6)
                ax.annotate(f"{WELLS[d.well[r]]} · #{d.focus}", (px[-1], py[-1]), xytext=(7, 7),
                            textcoords="offset points", color=k.focus, fontsize=8.5, fontweight="bold",
                            path_effects=stroke(k, 3.0), zorder=7)
        style(ax, k)
        ax.axhline(0, color=k.spine, linewidth=0.7, zorder=1)
        ax.axvline(0, color=k.spine, linewidth=0.7, zorder=1)
        ax.set_xlim(-reach, reach)
        ax.set_ylim(reach, -reach)
        ax.set_aspect("equal", adjustable="box")
        ax.set_xticks([-50, 0, 50])
        ax.set_yticks([-50, 0, 50])
        ax.tick_params(labelleft=g == 0)
        ax.set_xlabel("x from start (µm)", fontsize=9)
        if g == 0:
            ax.set_ylabel("y from start (µm)", fontsize=9)
        ax.set_title(f"Paths · {GROUPS[g][0]}", loc="left", fontsize=11, fontweight="bold", color=k.fg, pad=8)
        ax.text(0.03, 0.03, f"{len(chosen)} of {len(rows)} paths", transform=ax.transAxes, fontsize=8.5,
                color=k.muted)


# ── the made-up dataset the window opens ─────────────────────────────────────────────────────────────────────────────

def write_dataset(root: Path) -> Path:
    """A folder Review will open: ten wells of a few cells each, with three sample groups of three wells."""
    from domain.selections_format import make_selection, to_block

    folder = root / "HeLa_H2B-GFP_46h"
    folder.mkdir(parents=True)
    columns = ["well", "fov", "timepoint", "timepoint_hours", "channel", "nucleus_id", "area_px",
               "gfp_mean_intensity", "dapi_mean_intensity"]
    for well in (*WELLS, UNTRACKED):
        with (folder / f"hela_{well}.csv").open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=columns)
            writer.writeheader()
            for t in range(0, 92, 23):
                for nucleus in range(1, 4):
                    writer.writerow({"well": well, "fov": "1", "timepoint": f"T{t:02d}",
                                     "timepoint_hours": t * H_PER_FRAME, "channel": "dapi", "nucleus_id": nucleus,
                                     "area_px": 500, "gfp_mean_intensity": 600 + nucleus, "dapi_mean_intensity": 50})
    names: set = set()
    ids: set = set()
    colours: set = set()
    selections = [make_selection(name=name, wells=list(wells), replicates=[list(wells)], used_names=names,
                                 used_ids=ids, used_colors=colours, name_is_verbatim=True)
                  for name, wells, *_ in GROUPS]
    info = {"schema": "mini", "separator": "_", "fluor_tokens": ["gfp"], "nuclear_token": "dapi",
            "available_timepoints": [f"T{t:02d}" for t in range(0, 92, 23)], "fov_index": -1, "tp_index": 2,
            "sample_definitions": to_block(selections)}
    (folder / "pipeline_info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return folder


def viewer_title(d: Data) -> str:
    return f"Track · {WELLS[d.well[d.row(d.focus)]]} · field 1 · #{d.focus}"


# ── the track viewer (a widget built for the picture) ────────────────────────────────────────────────────────────────

THUMB = 38
STRIP_COLUMNS = 8
FRAME_PX = 300            # the frame on show, square; Scatter's cell viewer keeps the same minimum


def _pixmap(grey: np.ndarray, outline: np.ndarray | None, size: int):
    """A crop as a pixmap *size* logical pixels square, the cell's outline in the app's outline ink."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage, QPixmap

    from ui import theme

    rgb = np.ascontiguousarray(np.stack([grey, grey, grey], axis=-1))
    if outline is not None:
        colour = theme.Colors.cell_outline.lstrip("#")
        rgb[outline] = [int(colour[i:i + 2], 16) for i in (0, 2, 4)]
    h, w, _ = rgb.shape
    image = QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(image).scaled(size * 2, size * 2, Qt.KeepAspectRatio, Qt.SmoothTransformation)


def _hatched(size: int, *, hatch: bool = True):
    """A placeholder tile: the panel colour, hatched for a timepoint with no image, plain for one not loaded yet."""
    from PySide6.QtGui import QColor, QPainter, QPen, QPixmap

    from ui import theme

    tile = QPixmap(size * 2, size * 2)
    tile.fill(QColor(theme.Colors.hover))
    if hatch:
        painter = QPainter(tile)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(theme.Colors.text_secondary), 2))
        for offset in range(-size * 2, size * 2, 12):
            painter.drawLine(offset, size * 2, offset + size * 2, 0)
        painter.end()
    return tile


def _play_icon():
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap, QPolygonF

    from ui import theme

    art = QPixmap(32, 32)
    art.fill(QColor(0, 0, 0, 0))
    painter = QPainter(art)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor(theme.Colors.text_primary))
    painter.setPen(QColor(theme.Colors.text_primary))
    painter.drawPolygon(QPolygonF([QPointF(9, 6), QPointF(26, 16), QPointF(9, 26)]))
    painter.end()
    return QIcon(art)


def build_viewer(d: Data, *, at: int = 12, state: str = "frame", gap: int | None = None, phone: bool = False,
                 width: int = 344):
    """The track viewer's body, laid out for a column *width* pixels wide (the inspector is 280 to 640).

    *at* is the frame on show (an index into the track); *state* is ``frame``, ``loading`` or ``missing``; *gap*
    is a frame the field has no image for. At the desk the filmstrip is a contact sheet that wraps to the width;
    on a *phone* it is one row that scrolls sideways, and the frame and its scrubber come first.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QFont, QPainter, QPen
    from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QScrollArea,
                                   QToolButton, QVBoxLayout, QWidget)

    from ui import buttons, theme
    from widgets.flow_layout import FlowLayout, flow_group, sync_flow_height
    from widgets.icon_button import IconButton
    from widgets.styled_slider import StyledSlider

    c = theme.Colors
    r = d.row(d.focus)
    n = int(d.n[r])
    frame = int(d.start[r]) + at
    body = QWidget()
    lay = QVBoxLayout(body)
    lay.setContentsMargins(theme.Spacing.sm, theme.Spacing.xs, theme.Spacing.sm, theme.Spacing.sm)
    lay.setSpacing(theme.Spacing.sm)

    def note(text: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("textRole", "help")
        label.setWordWrap(True)
        return label

    def flow(*widgets: QWidget) -> QWidget:
        host = QWidget()
        row = FlowLayout(host, h_spacing=theme.Spacing.sm)
        sync_flow_height(host)
        for widget in widgets:
            row.addWidget(widget)
        return host

    heading = QLabel(viewer_title(d))
    heading.setProperty("textRole", "sectionHeading")
    facts = note(f"Born {hours(d.start[r])} from #{d.parent[r]} · divided {hours(d.end[r] + 1)} · {n} frames "
                 f"({hours(n)}) · generation {d.gen[r]}")
    channel = QComboBox()
    channel.addItems(["GFP", "DAPI"])
    source = QComboBox()
    source.addItems(["Raw", "Corrected"])
    choices = flow(flow_group(None, "Channel", channel), flow_group(None, "Source", source))

    image = QLabel()
    image.setAlignment(Qt.AlignCenter)
    image.setWordWrap(True)
    side = 190 if phone else min(FRAME_PX, width)
    image.setFixedSize(side, side)
    on_gap = gap is not None and at == gap
    if state == "missing":
        image.setText("The images for A01 were not found: A01.zip is not in …/HeLa_H2B-GFP_46h/in.\n\n"
                      "The figures still work; they need only the tables.")
    elif on_gap:
        image.setText(f"No image at T{frame:02d} ({hours(frame)}).\n\nThis field has no frame at this timepoint. "
                      "The track continues after it.")
    else:
        art = _pixmap(d.frames[at], d.outlines[at], side)
        painter = QPainter(art)
        painter.setRenderHint(QPainter.Antialiasing)
        font = QFont(body.font())
        font.setPixelSize(24)
        painter.setFont(font)
        painter.setPen(QColor(c.text_primary))
        painter.drawText(14, 34, f"T{frame:02d} · {hours(frame)}")
        bar = round(10 / UM_PER_PX * art.width() / d.frames.shape[1])
        painter.drawText(art.width() - 16 - bar, art.height() - 30, "10 µm")
        painter.setPen(QPen(QColor(c.text_primary), 5))
        painter.drawLine(art.width() - 16 - bar, art.height() - 18, art.width() - 16, art.height() - 18)
        painter.end()
        art.setDevicePixelRatio(2.0)
        image.setPixmap(art)
    if state == "missing" or on_gap:
        image.setStyleSheet(f"QLabel {{ background-color: {c.hover}; border: 1px dashed {c.border_strong}; "
                            f"border-radius: {theme.Radii.md}px; padding: {theme.Spacing.sm}px; }}")

    scrub = QWidget()
    scrub_row = QHBoxLayout(scrub)
    scrub_row.setContentsMargins(0, 0, 0, 0)
    scrub_row.setSpacing(theme.Spacing.xs)
    back = IconButton("chevron-left", tooltip="Previous frame (Left)")
    play = QToolButton()
    play.setObjectName("IconButton")
    play.setAutoRaise(True)
    play.setToolTip("Play (Space)")
    play.setIcon(_play_icon())
    play.setIconSize(back.iconSize())
    forward = IconButton("chevron-right", tooltip="Next frame (Right)")
    slider = StyledSlider(Qt.Horizontal)
    slider.setRange(0, n - 1)
    slider.setValue(at)
    for widget in (back, play, forward):
        scrub_row.addWidget(widget)
    scrub_row.addWidget(slider, 1)
    # The time is written on the frame; a narrow column keeps the slider's length for the slider.
    scrub_row.addWidget(QLabel(f"{at + 1} / {n}" if width < 320 else f"{hours(frame)} · {at + 1} of {n}"))

    thumb_px = 56 if phone else THUMB

    def tile(index: int) -> QLabel:
        label = QLabel()
        label.setFixedSize(thumb_px, thumb_px)
        loaded = state == "frame" or abs(index - at) <= 3
        if gap is not None and index == gap:
            art = _hatched(thumb_px)
        elif state == "missing" or not loaded:
            art = _hatched(thumb_px, hatch=False)
        else:
            art = _pixmap(d.frames[index], None, thumb_px)
        art.setDevicePixelRatio(2.0)
        label.setPixmap(art)
        if index == at:
            label.setStyleSheet(f"QLabel {{ border: 2px solid {c.accent}; }}")
        return label

    strip = QWidget()
    if phone:
        cells = QHBoxLayout(strip)
        cells.setContentsMargins(0, 0, 0, 0)
        cells.setSpacing(2)
        for i in range(n):
            cells.addWidget(tile(i))
        film = QScrollArea()
        film.setFrameShape(QFrame.NoFrame)
        film.setWidget(strip)
        film.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        film.setFixedHeight(thumb_px + 16)
        film.horizontalScrollBar().setValue(max(0, at * (thumb_px + 2) - width // 2))
    else:
        columns = max(4, (width - 34) // (THUMB + 2))
        cells = QGridLayout(strip)
        cells.setContentsMargins(0, 0, 0, 0)
        cells.setSpacing(2)
        for i in range(n):
            cells.addWidget(tile(i), i // columns, 1 + i % columns)
        for line in range(-(-n // columns)):
            stamp = QLabel(f"{(d.start[r] + line * columns) * H_PER_FRAME:g} h")
            stamp.setProperty("textRole", "help")
            stamp.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            cells.addWidget(stamp, line, 0)
        cells.setColumnStretch(columns + 1, 1)
        film = strip

    def relative(track: int, title: str, lit: bool) -> QWidget:
        card = QFrame()
        card.setStyleSheet(f"QFrame {{ border: {2 if lit else 1}px solid {c.accent if lit else c.border_strong}; "
                           f"border-radius: {theme.Radii.sm}px; }} QLabel {{ border: none; }}")
        inner = QHBoxLayout(card)
        inner.setContentsMargins(4, 4, 8, 4)
        inner.setSpacing(6)
        thumb = QLabel()
        thumb.setFixedSize(THUMB - 6, THUMB - 6)
        art = _hatched(THUMB - 6, hatch=False) if state == "missing" else _pixmap(*d.kin[track], THUMB - 6)
        art.setDevicePixelRatio(2.0)
        thumb.setPixmap(art)
        inner.addWidget(thumb)
        inner.addWidget(QLabel(f"{title}\n#{track}"))
        return card

    kin = flow(relative(int(d.parent[r]), "Parent", at == 0),
               *(relative(int(t), "Daughter", at == n - 1) for t in d.ident[d.parent == d.focus]))
    actions = flow(*(buttons.default(text) for text in ("Open in Segmentation", "Correct tracks…", "Pop out")))
    for button in actions.findChildren(type(buttons.default(""))):
        button.setEnabled(state != "missing" or button.text() == "Correct tracks…")

    order: list[QWidget] = [heading]
    if not phone:
        order += [facts, choices]
    order += [image, scrub, film]
    if state == "loading":
        order.append(note(f"Loading frames: 7 of {n}. The frame on show loads first, then its neighbours."))
    if gap is not None:
        order.append(note(f"Hatched: T{d.start[r] + gap:02d} has no image for this field."))
    order.append(kin)
    if at == n - 1:
        order.append(note("The cell divides after this frame. Open a daughter to follow it."))
    elif at == 0:
        order.append(note(f"The track starts here, at the division of #{d.parent[r]}."))
    if phone:
        order += [facts, choices]
    order.append(actions)
    if state != "missing":
        low = QLineEdit(f"{d.window[0]:.0f}")
        low.setFixedWidth(theme.Metrics.num_field_w)
        high = QLineEdit(f"{d.window[1]:.0f}")
        high.setFixedWidth(theme.Metrics.num_field_w)
        order += [note(f"Brightness: one range for the whole track ({d.window[0]:,.0f} to {d.window[1]:,.0f}), "
                       "so a brighter frame is a brighter cell."),
                  flow(flow_group(None, "Brightness min", low), flow_group(None, "max", high),
                       buttons.default("Auto"))]
    for widget in order:
        lay.addWidget(widget, 0, Qt.AlignHCenter if widget is image else Qt.Alignment())
    lay.addStretch(1)
    return body


# ── the page (real band, card, placeholder and inspector; mocked contents) ───────────────────────────────────────────

VIEWS = (("traces", "Traces"), ("lineage", "Lineage"), ("divisions", "Divisions"), ("motility", "Motility"),
         ("table", "Table"))
HINTS = {
    "traces": "9 wells in 3 groups · 92 timepoints, 0 to 45.5 h · 725 tracks in 259 lineages · "
              "Click a line to follow that cell",
    "lineage": "The lineage of the focused track · Click a branch to open that track",
    "divisions": "9 wells in 3 groups · 233 divisions · The well is the unit: each group's value is taken across "
                 "its wells",
    "motility": "9 wells in 3 groups · positions are drift-corrected · Click a path to follow that cell",
    "table": "725 tracks in 9 wells · 34 are one frame long · Click a row to follow that cell",
}
#: What the placeholder says when there is no figure to draw; ``None`` draws the figure.
EMPTY = {
    "none": ("This dataset has no tracks",
             "Tracks are made by a remote run with Track cells ticked on the Analyze form. Nanowell runs are not "
             "tracked."),
    "stale": ("The tracks are out of date",
              "The plate was segmented again on 2026-12-03 and these tracks were made from the earlier masks, so "
              "they no longer describe its cells. Run the plate again with Track cells ticked to draw this page."),
    "unselected": ("None of the selected wells has tracks",
                   "Tracked wells in this dataset: A01 to C03. A04 was not tracked in this run."),
}


class Page:
    """The Tracking page as the renders need it: one band, one card, one table, and what each view shows."""

    def __init__(self, ctx, parent, d: Data) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import (QComboBox, QLabel, QStackedWidget, QTabBar, QTableView, QVBoxLayout,
                                       QWidget)

        from review.core.app_shell_view import register_page_tabs
        from review.core.band_fixed_actions import finish_band
        from review.core.inspector_panels import make_popover_button
        from review.core.ui_helpers import (EmptyReason, apply_plot_card_decorators, build_plot_save_menu,
                                            make_plot_area, wrap_with_empty_state)
        from ui import buttons, theme
        from widgets.control_band import ControlBand
        from widgets.notice import Notice
        from widgets.plot_card import PlotCard
        from widgets.search_input import SearchInput
        from widgets.segmented_control import SegmentedControl
        from widgets.spin_box import DoubleSpinBox, SpinBox
        from widgets.toggle_switch import ToggleSwitch

        self.ctx, self.d = ctx, d
        self.view = "traces"
        self.empty: str | None = None

        self.tabs = QTabBar()
        self.tabs.setObjectName("PlottingSubTabs")
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        for _key, label in VIEWS:
            self.tabs.addTab(label)
        register_page_tabs(ctx.window, "Tracking", self.tabs)

        area, lay = make_plot_area(parent)
        self.band = band = ControlBand(area)

        def combo(*items: str, width: int = 0) -> QComboBox:
            box = QComboBox()
            box.addItems(items)
            if width:
                box.setMinimumWidth(width)
            return box

        def segments(*items: str) -> SegmentedControl:
            seg = SegmentedControl()
            for item in items:
                seg.addSegment(item)
            return seg

        def hours_box(value: float) -> DoubleSpinBox:
            box = DoubleSpinBox()
            box.setDecimals(1)
            box.setSingleStep(H_PER_FRAME)
            box.setSuffix(" h")
            box.setValue(value)
            return box

        measurement = ("Mean intensity", "Integrated intensity", "Area", "Eccentricity")
        slot = band.slot("traces")
        slot.add_scope("Measurement", combo(*measurement, width=150))
        slot.add_scope("Channel", combo("GFP"))
        self.time_axis = segments("Acquisition time", "Since birth")
        slot.add_scope("Time axis", self.time_axis)
        slot.add_scope("Tracks", combo("All tracks", "Whole movie only", "Born in the movie"))
        slot.add_scope("Shortest track", hours_box(MIN_FRAMES * H_PER_FRAME))
        slot = band.slot("lineage")
        slot.add_scope("Lineage", combo("Of the focused track · 44 in A01 (11 tracks)",
                                        "78 in B02 (11 tracks)", "77 in C01 (11 tracks)", width=280))
        slot.add_scope("Colour by", combo(*measurement, width=150))
        slot.add_scope("Channel", combo("GFP"))
        slot = band.slot("divisions")
        slot.add_scope("Shortest cycle counted", hours_box(MIN_CYCLE_H))
        slot = band.slot("motility")
        slot.add_scope("Shortest track", hours_box(MIN_FRAMES * H_PER_FRAME))
        slot.add_scope("Shortest track for displacement", hours_box(MSD_MIN_FRAMES * H_PER_FRAME))
        slot.add_scope("Longest lag", hours_box(MAX_LAG * H_PER_FRAME))
        slot = band.slot("table")
        slot.add_scope("Start", combo("Any start", "First frame", "Born", "After gap", "Appeared"))
        slot.add_scope("Fate", combo("Any fate", "Divided", "Present at end", "Before gap", "Left the field", "Lost"))
        slot.add_scope("Search", SearchInput(placeholder="Well, track or lineage…"))

        self.correct = correct = buttons.default("Correct tracks…", band)
        correct.setToolTip("Send one field's tracks to Motile Tracker, and bring the corrections back")
        band.add_action(correct)
        display, _panel, display_lay = make_popover_button("Display", band, ctx=ctx, root=True)
        arrange = QWidget()
        arrange_lay = QVBoxLayout(arrange)
        arrange_lay.setContentsMargins(theme.Spacing.md, theme.Spacing.sm, theme.Spacing.md, theme.Spacing.sm)
        arrange_lay.addWidget(QLabel("Panels"))
        arrange_lay.addWidget(segments("One per group", "Together"))
        arrange_lay.addWidget(QLabel("Lines drawn at most"))
        cap = SpinBox()
        cap.setRange(0, 5000)
        cap.setValue(LINE_CAP)
        arrange_lay.addWidget(cap)
        for text, on in (("Single tracks", True), ("Well means", True), ("Band: ± SD across wells", True)):
            switch = ToggleSwitch(text)
            switch.setChecked(on)
            arrange_lay.addWidget(switch)
        display_lay.addWidget(arrange)
        display_lay.addStretch(1)
        band.add_action(display)

        self.card = PlotCard(area, figsize=(9.0, 6.4), constrained=False, header=False)
        self.card.setFigureTitle("")
        ctx.widgets.register("_trk_card", self.card)
        share, _menu, _action = build_plot_save_menu(ctx, band, card_key="_trk_card",
                                                     data_label="Save track table…", data_cb=lambda: None,
                                                     cells_cb=lambda: None)
        band.add_action(share)
        finish_band(band)
        lay.addWidget(band)

        self.notice_host = QWidget(area)
        self.notice_lay = QVBoxLayout(self.notice_host)
        self.notice_lay.setContentsMargins(theme.Spacing.md, theme.Spacing.sm, theme.Spacing.md, 0)
        self.notice_host.hide()
        self._notice_type = Notice
        lay.addWidget(self.notice_host)

        self.hint = QLabel()
        self.hint.setProperty("textRole", "help")
        self.hint.setWordWrap(True)
        self.hint.setContentsMargins(theme.Spacing.md, theme.Spacing.sm, theme.Spacing.md, theme.Spacing.xs)
        lay.addWidget(self.hint)

        self.table = QTableView()
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self._fill_table()
        self.body = QStackedWidget()
        self.body.addWidget(self.card)
        self.body.addWidget(self.table)
        apply_plot_card_decorators(ctx, self.card, "Tracking")

        def reason(_ctx):
            return EmptyReason(*EMPTY[self.empty]) if self.empty else None

        lay.addWidget(wrap_with_empty_state(ctx.window, self.body, icon="waypoints", reason=reason), 1)
        self.show("traces")

    def _fill_table(self) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QStandardItem, QStandardItemModel

        d = self.d
        heads = ("Well", "Field", "Track", "Parent", "Lineage", "Gen.", "First (h)", "Last (h)", "Frames",
                 "Start", "Fate", "Cycle (h)", "Path (µm)", "Net (µm)", "Speed (µm/h)", "Straightness")
        model = QStandardItemModel(len(d.ident), len(heads))
        model.setHorizontalHeaderLabels(heads)
        order = np.lexsort((d.ident, d.well))

        def number(value: float, places: int) -> str:
            return "" if not np.isfinite(value) else f"{value:.{places}f}"

        for line, r in enumerate(order):
            begun = "born" if d.parent[r] else ("first frame" if d.start[r] == 0 else "appeared")
            values = (WELLS[d.well[r]], 1, int(d.ident[r]), int(d.parent[r]) or "", int(d.root[r]), int(d.gen[r]),
                      number(d.start[r] * H_PER_FRAME, 1), number(d.end[r] * H_PER_FRAME, 1), int(d.n[r]), begun,
                      FATES[d.fate[r]],
                      number(d.cycle_h[r], 1), number(d.path_um[r], 1), number(d.net_um[r], 1),
                      number(d.speed[r], 2), number(d.straight[r], 2))
            for column, value in enumerate(values):
                item = QStandardItem()
                item.setData(value, Qt.DisplayRole)
                item.setEditable(False)
                if not isinstance(value, str) or (value and value[0].isdigit()):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                model.setItem(line, column, item)
            if d.ident[r] == d.focus:
                self._focus_line = line
        self.table.setModel(model)
        self.table.sortByColumn(0, Qt.AscendingOrder)
        self.table.resizeColumnsToContents()

    def show(self, view: str, *, empty: str | None = None, notice: tuple | None = None, hint: str = "",
             **options) -> None:
        from PySide6.QtWidgets import QAbstractItemView

        from review.core.ui_helpers import refresh_plot_empty_states

        self.view, self.empty = view, empty
        self.tabs.setCurrentIndex([v for v, _ in VIEWS].index(view))
        self.band.show_slot(view)
        self.time_axis.setCurrentIndex(1 if options.get("since_birth") else 0)
        self.hint.setText(hint or HINTS[view])
        self.hint.setVisible(empty is None)
        self.correct.setEnabled(empty is None)
        while self.notice_lay.count():
            self.notice_lay.takeAt(0).widget().deleteLater()
        self.notice_host.setVisible(bool(notice))
        if notice:
            lead, text, severity, action = notice
            self.notice_lay.addWidget(self._notice_type(lead, text, severity=severity, action_text=action))
        self.body.setCurrentIndex(1 if view == "table" else 0)
        if view == "table":
            self.table.selectRow(self._focus_line)
            self.table.scrollTo(self.table.model().index(max(self._focus_line - 6, 0), 0), QAbstractItemView.PositionAtTop)
        else:
            self.options = options
            self.draw()
        refresh_plot_empty_states(self.ctx.window)

    def draw(self) -> None:
        from ui import theme

        # The groups' colours are the Sample Definitions colours the rail plate shows, read as a figure reads them.
        chosen = {s["name"]: self.ctx.window._sel_color(s) for s in self.ctx.state.selection.selections}
        self.ink = ink(tuple(chosen.get(g[0], theme.Colors.trace[i]) for i, g in enumerate(GROUPS)))
        fig = self.card.figure
        fig.clear()
        fig.set_facecolor(self.ink.bg)
        draw = {"traces": draw_traces, "lineage": draw_lineage, "divisions": draw_divisions,
                "motility": draw_motility}[self.view]
        draw(fig, self.d, self.ink, **self.options)
        self.card.canvas.draw_idle()

    def open_viewer(self, **options) -> None:
        from review.core import inspector_service

        # Twice: the first shows what width the inspector gives its page (280 px in a 1440 px window), the second
        # is laid out for it.
        for _ in range(2):
            slot = inspector_service.inspector(self.ctx).currentSlot()
            width = slot.viewport().width() - 20 if slot is not None and slot.isVisible() else 344
            self._viewer = build_viewer(self.d, width=width, **options)
            inspector_service.show_detail(self.ctx, self._viewer, viewer_title(self.d), anchor=self.card.canvas)
            pump(_app(), 400)

    def close_viewer(self) -> None:
        from review.core import inspector_service

        inspector_service.close(self.ctx)


# ── the cases ────────────────────────────────────────────────────────────────────────────────────────────────────────

def pump(qapp, ms: int = 300) -> None:
    from PySide6.QtCore import QCoreApplication, QEvent

    deadline = time.monotonic() + ms / 1000
    while True:
        qapp.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        if time.monotonic() >= deadline:
            return
        time.sleep(0.005)


def start(size: tuple[int, int], d: Data, work: Path):
    """The real window on the made-up dataset, with the Tracking page added to its registry."""
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QApplication

    from review.core.feature_registry import FeatureDescriptor
    from review.features import registry

    qapp = QApplication.instance() or QApplication([])
    holder: dict = {}
    shipped = registry._features

    def features() -> list:
        out = shipped()
        after = next(i for i, f in enumerate(out) if f.name == "Nanowells")
        out.insert(after + 1, FeatureDescriptor(
            name="Tracking", group="Assays", on_phone=True, icon="waypoints", rail_sections=registry._MAIN,
            build=lambda ctx, parent: holder.setdefault("page", Page(ctx, parent, d))))
        return out

    registry._features = features

    from allwell import AllWellApp, use_bundled_fonts
    from startup import mpl_rc
    from ui.palette_setting import apply_startup_palette

    mpl_rc.pin()
    use_bundled_fonts(qapp)
    apply_startup_palette()
    win = AllWellApp(None)
    win.show()
    pump(qapp, 500)
    win._review._load_path(write_dataset(work))
    pump(qapp, 2500)
    win._review._set_selected_wells({*WELLS}, commit=True)
    pump(qapp, 600)
    win.showNormal()
    win.setGeometry(QRect(0, 0, *size))
    pump(qapp, 400)
    return qapp, win, holder


def wanted(name: str) -> bool:
    """Whether *name* is to be rendered: all of them, or those ``TRACKING_MOCKUPS_ONLY=01,06`` names by prefix."""
    only = [p for p in os.environ.get("TRACKING_MOCKUPS_ONLY", "").split(",") if p]
    return not only or any(name.startswith(p) for p in only)


def save(widget, name: str) -> None:
    OUT.mkdir(exist_ok=True)
    widget.grab().save(str(OUT / name))
    print("  wrote", name, flush=True)


def desk(d: Data, work: Path) -> None:
    qapp, win, holder = start(DESK, d, work)
    win._review._section_nav.setCurrentKey("Tracking")
    pump(qapp, 1200)
    page: Page = holder["page"]

    def shot(name: str, view: str, *, viewer: dict | None = None, **options) -> None:
        if not wanted(name):
            return
        page.show(view, **options)
        pump(qapp, 300)
        if viewer is None:
            page.close_viewer()
        else:
            page.open_viewer(**viewer)
            pump(qapp, 400)
        pump(qapp, 700)
        if view != "table" and not options.get("empty"):
            page.draw()                      # the card has its final width only once the inspector has settled
            pump(qapp, 500)
        save(win, name)

    shot("01_traces_desk.png", "traces", viewer={"at": 12}, cursor=24)
    shot("02_traces_since_birth_desk.png", "traces", since_birth=True, together=True)
    shot("03_lineage_desk.png", "lineage", viewer={"at": 26}, cursor=38)
    shot("04_divisions_desk.png", "divisions")
    shot("05_motility_desk.png", "motility", viewer={"at": 12})
    shot("06_table_desk.png", "table", viewer={"at": 12})
    shot("09_empty_no_tracks.png", "traces", empty="none")
    shot("10_empty_stale.png", "traces", empty="stale")
    shot("11_partly_tracked.png", "divisions", lost_wells=(8,),
         hint="8 of 10 selected wells in 3 groups · 204 divisions · The well is the unit: each group's value is "
              "taken across its wells",
         missing="2 of 10 selected wells are not drawn: C03 (tracking failed) and A04 (not tracked). "
                 "100 nM is drawn from 2 of its 3 wells.",
         notice=("2 of 10 selected wells have no tracks.",
                 "C03: tracking failed (out of memory). A04: not tracked in this run. The figures are drawn from "
                 "the other 8, and say so.", "attention", "Show the run log"))
    shot("12_corrections_returned.png", "lineage", cursor=38,
         notice=("Corrections came back from Motile Tracker.",
                 "A01 · field 1: 9 links cut, 4 links added, 1 division set. 2 cells whose masks were changed "
                 "are listed and not imported.", "information", "Review and apply…"))
    viewer_sheets(d)
    sys.stdout.flush()
    os._exit(0)


def viewer_sheets(d: Data) -> None:
    """The track viewer on its own, in each of its states, side by side."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

    from ui import theme

    def sheet(name: str, panels: list[tuple[str, dict]]) -> None:
        host = QWidget()
        host.setObjectName("InspectorDock")
        row = QHBoxLayout(host)
        row.setContentsMargins(theme.Spacing.lg, theme.Spacing.lg, theme.Spacing.lg, theme.Spacing.lg)
        row.setSpacing(theme.Spacing.xl)
        viewers = []
        for caption, options in panels:
            column = QWidget()
            column.setFixedWidth(theme.Metrics.dock_w)
            col = QVBoxLayout(column)
            col.setContentsMargins(0, 0, 0, 0)
            what = QLabel(caption)
            what.setProperty("textRole", "help")
            what.setWordWrap(True)
            col.addWidget(what)
            viewer = build_viewer(d, **options)
            col.addWidget(viewer, 1)
            row.addWidget(column, 0, Qt.AlignTop)
            viewers.append(viewer)
        host.show()
        pump(_app(), 300)
        # Wrapped labels and flowed rows know their height only once they have a width.
        tallest = max(v.layout().totalHeightForWidth(v.width()) for v in viewers) + 44
        for column in (v.parentWidget() for v in viewers):
            column.setFixedHeight(tallest)
        host.adjustSize()
        pump(_app(), 400)
        save(host, name)
        host.close()

    sheet("07_viewer_states.png", [("A · mid-track", {"at": 12}),
                                   ("B · last frame of a track that divided", {"at": 26}),
                                   ("C · a timepoint with no image (a gap)", {"at": 7, "gap": 7})])
    sheet("08_viewer_loading_and_missing.png", [("D · first frame of a track that was born", {"at": 0}),
                                                ("E · loading", {"at": 12, "state": "loading"}),
                                                ("F · the dataset was opened without its images",
                                                 {"at": 12, "state": "missing"})])


def _app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance()


def phone(d: Data, work: Path) -> None:
    qapp, win, holder = start(DESK, d, work)
    shell = win._phone
    shell.desk_button.click()
    pump(qapp, 1500)
    from PySide6.QtCore import QRect

    win.setGeometry(QRect(0, 0, *PHONE))
    pump(qapp, 800)
    win._review._section_nav.setCurrentKey("Tracking")
    pump(qapp, 1500)
    page: Page = holder["page"]
    page.show("traces", stacked=True, cursor=24)
    pump(qapp, 800)
    page.draw()
    pump(qapp, 600)
    save(win, "13_traces_phone.png")
    shell.open_controls()
    pump(qapp, 900)
    save(win, "14_controls_sheet_phone.png")
    shell.close_controls(now=True)
    pump(qapp, 400)
    page.open_viewer(at=12, phone=True)
    pump(qapp, 1200)
    save(win, "15_viewer_phone.png")
    sys.stdout.flush()
    os._exit(0)


def main() -> int:
    if len(sys.argv) == 3:
        import faulthandler
        import traceback

        faulthandler.dump_traceback_later(400, exit=True)       # a case that hangs says where, and ends
        try:
            {"desk": desk, "phone": phone}[sys.argv[1]](load(), Path(sys.argv[2]))
        except BaseException:
            traceback.print_exc()
            sys.stderr.flush()
            os._exit(1)                      # a full window does not unwind; leave at once
        return 0
    for case, (width, height) in (("desk", DESK), ("phone", PHONE)):
        work = Path(tempfile.mkdtemp(prefix=f"tracking-mockups-{case}-"))
        screen = work / "screen.json"
        screen.write_text(json.dumps({"screens": [{"name": case, "x": 0, "y": 0, "width": width, "height": height,
                                                   "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 2}]}))
        env = dict(os.environ, QT_QPA_PLATFORM=f"offscreen:configfile={screen}", ALLWELL_DESKTOP="1",
                   ALLWELL_STATE_DIR=str(work / "state"), ALLWELL_SCRATCH_DIR=str(work / "scratch"))
        print(case, flush=True)
        done = subprocess.run([sys.executable, str(Path(__file__).resolve()), case, str(work)], cwd=REPO, env=env)
        if done.returncode:
            return done.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
