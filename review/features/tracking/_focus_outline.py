"""The outline round the focused branch of the Lineage view, and the legend's swatch of it.

Pure matplotlib. The outline is placed in **points** from the strip it surrounds, so how close it stays does not depend
on the figure's size, its resolution or the number of rows: its corners are worked out from the axes' transform each
time they are asked for, which is after whatever layout, resize or export has moved the axes.
"""

from __future__ import annotations

import numpy as np
from matplotlib.artist import Artist
from matplotlib.collections import LineCollection
from matplotlib.legend_handler import HandlerBase
from matplotlib.lines import Line2D
from matplotlib.path import Path

#: The clear room in points between the branch's strip and the dark casing's inner edge.
GAP_PT = 2.0
#: How much wider than the line its dark casing is, in points.
CASING_PT = 1.6


def reach(width_pt: float, line_pt: float) -> float:
    """How far from the branch's middle, in points, the outline and its casing reach above and below it."""
    return width_pt / 2 + GAP_PT + line_pt + CASING_PT


class _Outline(LineCollection):
    """One closed box round a branch from ``x_start`` to ``x_end`` (data) at ``y``, ``width`` points high.

    Its corners are computed at draw time (:meth:`get_paths`), so ``get_segments()`` on it returns ``[]``."""

    def __init__(self, x_start: float, x_end: float, y: float, *, width: float, mark: tuple, line: float, **kw):
        self._box = (x_start, x_end, y)
        self._width, self._mark, self._line = width, mark, line
        super().__init__([], **kw)

    def get_paths(self):
        x_start, x_end, y = self._box
        to_pixels = self.axes.transData
        per_pt = self.figure.dpi / 72
        (left, middle), (right, _) = to_pixels.transform([(x_start, y), (x_end, y)])
        mark_x, mark_half = self._mark
        if mark_half:            # a leaf's end mark is wider than half a step where the frames are many
            right = max(right, to_pixels.transform((mark_x, y))[0] + mark_half * per_pt)
        side = (GAP_PT + (self._line + CASING_PT) / 2) * per_pt
        high = self._width / 2 * per_pt + side
        corners = [(left - side, middle - high), (right + side, middle - high), (right + side, middle + high),
                   (left - side, middle + high), (left - side, middle - high)]
        codes = [Path.MOVETO, Path.LINETO, Path.LINETO, Path.LINETO, Path.CLOSEPOLY]
        return [Path(to_pixels.inverted().transform(np.asarray(corners)), codes)]


class _XRoom(Artist):
    """Keeps the x limits wide enough for the outline round any branch, whatever the axes' width turns out to be.

    Drawn before the ticks and the data, when the layout has given the axes its place, so a resize with no redraw is covered
    too. It only ever replaces limits it set itself, the last ones or earlier ones (the toolbar's Home brings back those of
    another width): typed limits stay."""

    def __init__(self, limits: tuple, ends: tuple):
        super().__init__()
        self._limits, self._ends = limits, ends
        self._own: set[tuple] = set()

    def fit(self) -> None:
        ax = self.axes
        if self._own and ax.get_xlim() not in self._own:
            return
        low, high = self._limits
        first, last, marked, mark_pt, line = self._ends
        width_pt = ax.get_window_extent().width * 72 / ax.figure.dpi
        lo, hi = low, high
        for _ in range(6):                       # a point is worth more data once the limits are wider: settles fast
            per_pt = (hi - lo) / width_pt
            lo = min(low, first - _edge_pt(line) * per_pt)
            hi = max(high, last + _edge_pt(line) * per_pt)
            if marked is not None:
                hi = max(hi, marked + (mark_pt + _edge_pt(line)) * per_pt)
        ax.set_xlim(lo, hi)
        self._own.add(ax.get_xlim())

    def draw(self, renderer) -> None:
        self.fit()


def _edge_pt(line_pt: float) -> float:
    """How far past what it surrounds the outline's casing reaches sideways, with half a point to spare."""
    return GAP_PT + line_pt + CASING_PT + 0.5


def reserve_room(ax, limits: tuple, *, first: float, last: float, marked: float | None, mark_half: float,
                 line: float) -> None:
    """Set the x limits of *ax* to *limits*, widened as far as the outline needs: the strips run from *first* to *last*
    (data), and *marked* is the last frame that carries an end mark reaching *mark_half* points past it."""
    room = _XRoom(limits, (first, last, marked, mark_half, line))
    ax.add_artist(room)
    room.fit()


def add_outline(ax, box, *, half: float, width: float, mark_half: float, line: float, ink: str, casing: str,
                gid: str):
    """Put the outline round the branch ``(x0, x1, y)`` of *box*, whose strip runs *half* a step past each end and is
    *width* points high, with a leaf's end mark reaching *mark_half* points from ``x1`` (0 for none): a dark casing
    (``focus-casing``) and the line (*gid*), which is returned. Both lie **under** every strip and mark, so a neighbor
    on a crowded figure is never hidden."""
    x0, x1, y = box
    artists = [_Outline(x0 - half, x1 + half, y, width=width, mark=(x1, mark_half), line=line, colors=colour,
                        facecolors="none", linewidths=weight, joinstyle="round", zorder=z, gid=name)
               for colour, weight, z, name in ((casing, line + CASING_PT, 2.4, "focus-casing"), (ink, line, 2.5, gid))]
    for artist in artists:
        ax.add_collection(artist, autolim=False)
    return artists[1]


class _Box(HandlerBase):
    """Draws a legend's sample as a box, as one line: the theme pairing repaints a figure legend's lines, and not its
    patches, which ``set_color`` would also fill."""

    def create_artists(self, legend, orig_handle, xdescent, ydescent, width, height, fontsize, trans):
        left, low = -xdescent, -ydescent
        right, high = left + width, low + height
        box = Line2D([left, right, right, left, left], [low, low, high, high, low])
        box.update_from(orig_handle)
        return [box]


def swatch(ink: str, line: float) -> tuple[Line2D, dict]:
    """The legend's picture of the outline: the handle, and the ``handler_map`` that draws it as a box."""
    handle = Line2D([], [], color=ink, lw=line, solid_joinstyle="round")
    return handle, {handle: _Box()}
