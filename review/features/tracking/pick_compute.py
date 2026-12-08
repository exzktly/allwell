"""Which drawn track a click on the Tracking figure means: pure pixel geometry, no Qt and no matplotlib.

The page listens to ``button_press_event`` rather than to matplotlib's pick events because a pick event is delivered to
every artist under the cursor and cannot prefer one, and where tracks cross and overlap the preference is the point:
the focused track wins, so a second click on the track the user is following does not jump to a neighbour that happens
to cross it.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

#: How near, in pixels, a click must be to a track's nearest vertex to pick it.
PICK_RADIUS_PX = 6.0


def _nearest_vertex(points, x: float, y: float) -> tuple[float, int] | None:
    """The distance in pixels from ``(x, y)`` to the nearest finite vertex of *points*, and that vertex's index; ``None``
    when there is no finite vertex. The first of equally near vertices wins."""
    best: tuple[float, int] | None = None
    for i, (px, py) in enumerate(points):
        d = math.hypot(float(px) - x, float(py) - y)
        if math.isfinite(d) and (best is None or d < best[0]):
            best = (d, i)
    return best


def nearest_track(candidates: Sequence[tuple], x: float, y: float, *, focus: tuple | None = None,
                  radius: float = PICK_RADIUS_PX) -> tuple[tuple, str] | None:
    """The track a click at pixel ``(x, y)`` picks, as ``(key, timepoint)``, or ``None`` when no track is within *radius*.

    *candidates* are ``(key, pixel_vertices, timepoints)`` per drawn track (the vertices already in the canvas's pixels,
    as drawn now). A candidate is a track whose nearest vertex is within *radius* (inclusive); the focused track wins
    when it is a candidate, else the nearest, ties going to the smaller key. The timepoint is that of the winner's
    nearest vertex.
    """
    found = []
    for key, points, timepoints in candidates:
        near = _nearest_vertex(points, x, y)
        if near is not None and near[0] <= radius and near[1] < len(timepoints):
            found.append((near[0], key, timepoints[near[1]]))
    if not found:
        return None
    if focus is not None:
        for _d, key, timepoint in found:
            if key == focus:
                return key, timepoint
    _d, key, timepoint = min(found, key=lambda f: (f[0], f[1]))
    return key, timepoint
