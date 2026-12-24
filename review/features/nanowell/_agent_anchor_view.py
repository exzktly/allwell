"""``agent.nanowell_anchor_view``: a well's stitched image for finding its central square by eye, and nothing else on it.

The Array view draws it (``controller.draw_array``) with every layer off but the image, from no table at all, so neither
the picture nor the answer can hold what the run took for the square, for the array's centre or for the origin (ruling R27):
that guess is what the reader is asked to check. ``set_nanowell_anchor`` compares the two once a choice is made.

The picture opens on the middle of the stitched image, found from the image's own extent, where the square always is
(R27). From there a reader widens it or moves it.

**Names.** A reader points badly by coordinates, so a second picture can write a number beside every place a nanowell can be:
the lattice through the nanowells the run found, wherever an anchor would be taken
(``nanowell_lattice.MANUAL_REACH_PITCHES``), detected or not. They count the lattice's rows from the top left, so they say
nothing of addresses, and are the same in every picture of the same results.
"""

from __future__ import annotations

import base64
import io
import math
from pathlib import Path

import numpy as np
import pandas as pd

from agent.protocol import NanowellAnchorView, Refused, jsonable, need
from pipeline.nanowell_lattice import MANUAL_REACH_PITCHES, fit_lattice
from review.domain.time_rescale import rescale_for
from widgets.rc_lock import rc_overrides

from . import _agent_data as nd
from . import _agent_page as ap
from . import controller as nwc
from .collect import load_nanowell_data
from .image_compute import read_montage
from .state import ArrayLayers

#: What the central nanowell looks like, unlike the round ones. The run looks for a square and knows no other shape
#: (``nanowell_detect.square_score``); another would get its own line here and its own search there.
FIDUCIAL_SHAPES = {"square": "a square with four straight sides, where every other nanowell is a circle"}
FIDUCIAL_SHAPE = "square"
#: How many nanowells across the first picture is: enough to hold a square some way off the middle, few enough that its
#: corners are seen.
OPENS_ACROSS = 8.0
#: The most: beyond it a nanowell is too small in the picture to tell its shape.
MAX_ACROSS = 24.0
#: The most for which names are written: closer together they would cover the nanowells.
MAX_NAMED_ACROSS = 13.0
_SIDE_IN, _DPI = 9.0, 110
#: The table columns the Array view reads, none of them filled.
_NO_ROWS = pd.DataFrame(columns=["well", "timepoint", "state", "reason", "nw_q", "nw_r", "well_x_um", "well_y_um", "radius_um",
                                 "fused"])


class Shown:
    """One well at one timepoint as the run left it: its tables, its grid record, and the places a nanowell can be."""

    def __init__(self, ctx, well: str, hours: float | None, timepoint: str | None = None) -> None:
        nd.need_nanowell_run(ctx, "field_image")
        need(well, sorted(ctx.state.dataset.well_paths), "well")
        self.ctx, self.well = ctx, well
        try:
            self.data = load_nanowell_data(Path(ctx.state.dataset.data_dir), wells=[well])
        except ValueError as exc:
            raise Refused(f"The nanowell tables could not be read: {exc}") from exc
        if self.data is None or well not in self.data.grids:
            raise Refused(f"No nanowell table was made for {well}, so there is no stitched image of it to look at.")
        self.timepoint = timepoint if timepoint in self.data.timepoints(well) else None
        if timepoint is None:
            self.timepoint = nd.timepoint_named(self.data, hours, rescale_for(ctx.state.plot))
        self.block = need_block(self.data, well, self.timepoint)
        self.pitch = float(self.block.get("pitch_um") or self.block.get("pitch_seed_um") or 0) or None
        rows = self.data.sites
        rows = rows[(rows["well"] == well) & (rows["timepoint"] == self.timepoint)]
        self.rows = rows[rows["well_x_um"].notna() & rows["well_y_um"].notna()]
        self.places = self._places()

    def _places(self) -> dict[str, tuple[float, float]]:
        points = self.rows[["well_x_um", "well_y_um"]].to_numpy(dtype=float)
        if len(points) < 6 or not self.pitch:
            return {}
        fit = fit_lattice(points, expected_pitch=self.pitch, kind=str(self.block.get("lattice_kind") or "auto"))
        if not fit.ok:
            return {}
        basis, first = np.column_stack((fit.a1, fit.a2)), np.asarray(fit.phase_origin)
        steps = np.abs(np.linalg.inv(basis) @ (points - first).T).max()
        reach = range(-int(steps) - 3, int(steps) + 4)
        every = [(q, r) for q in reach for r in reach]
        at = first + np.array(every, dtype=float) @ basis.T
        near = np.array([np.hypot(*(points - xy).T).min() for xy in at]) <= MANUAL_REACH_PITCHES * fit.pitch
        # The rows run along a1, the lattice direction nearest to level; from the top one down, left to right.
        down = 1 if basis[1, 1] > 0 else -1
        kept = sorted((down * r, q, tuple(map(float, xy))) for (q, r), xy, on in zip(every, at, near) if on)
        return {f"n{k}": xy for k, (_row, _q, xy) in enumerate(kept, 1)}

    def nearest(self, at) -> tuple[str | None, float | None]:
        """The name of the place nearest *at*, and how far off it is."""
        if not self.places:
            return None, None
        name = min(self.places, key=lambda n: math.dist(self.places[n], at))
        return name, math.dist(self.places[name], at)


def need_block(data, well: str, timepoint: str) -> dict:
    block = (data.grids.get(well) or {}).get(timepoint)
    if not isinstance(block, dict):
        raise Refused(f"The run has no record of {well} at that timepoint.")
    return block


def nanowell_anchor_view(ctx, params: NanowellAnchorView) -> dict:
    """The picture *params* asks for as ``png`` and ``drawn``, or :class:`Refused`."""
    shown = Shown(ctx, params.well, params.timepoint_h)
    montage, why = read_montage(shown.data, shown.well, shown.timepoint)
    if montage is None:
        raise Refused(f"There is no stitched image to look at. {why}")
    left, right, bottom, top = montage.extent()
    middle, whole = ((left + right) / 2, (top + bottom) / 2), max(right - left, bottom - top)
    unit = shown.pitch or whole / OPENS_ACROSS
    across = OPENS_ACROSS if params.across is None else float(params.across)
    if not 2 <= across <= MAX_ACROSS:
        raise Refused(f"across is how many nanowells wide the picture is, from 2 to {MAX_ACROSS:g}: on a wider one a square "
                      "cannot be told from a circle. Move center_x_um and center_y_um instead.")
    if params.names and not shown.places:
        raise Refused("The run found no lattice of nanowells at this timepoint, so there are no names to write. Point with x_um "
                      "and y_um.")
    if params.names and across > MAX_NAMED_ACROSS:
        raise Refused(f"Names can be read only in a picture at most {MAX_NAMED_ACROSS:g} nanowells across.")
    centre = _centre(shown, params, middle)
    half = across * unit / 2
    if not (left < centre[0] + half and centre[0] - half < right and top < centre[1] + half and centre[1] - half < bottom):
        raise Refused(f"That is outside the stitched image, which runs from {left:.0f} to {right:.0f} um across and from "
                      f"{top:.0f} to {bottom:.0f} um down.")
    fig, drawn = _drawn(shown, params, montage, (centre[0] - half, centre[1] - half, centre[0] + half, centre[1] + half))
    names = _write_names(drawn, shown.places, (left, top, right, bottom)) if params.names else None
    x0, y0, x1, y1 = drawn.region
    return jsonable({"png": _png(fig, drawn.ax), "drawn": {
        "kind": "Nanowells, the stitched image alone", "well": shown.well, "timepoint": nd.timepoint_said(shown.data, shown.timepoint),
        "look_for": f"The one nanowell that is {FIDUCIAL_SHAPES[FIDUCIAL_SHAPE]}.",
        "shows": {"left_um": round(x0), "top_um": round(y0), "right_um": round(x1), "bottom_um": round(y1),
                  "nanowells_across": round((x1 - x0) / unit, 1)},
        "stitched_image": {"left_um": round(left), "top_um": round(top), "right_um": round(right), "bottom_um": round(bottom),
                           "nanowells_across": round(whole / unit, 1), "middle_um": [round(v) for v in middle]},
        "is_the_middle": math.dist(centre, middle) < unit / 2,
        "all_of_it_shown": bool(x0 <= left and y0 <= top and x1 >= right and y1 >= bottom),
        "names": names, "one_nanowell_to_the_next_um": None if shown.pitch is None else round(shown.pitch, 1),
        "withheld": "What the run took for the square is not in this answer, since it may be what is wrong. set_nanowell_anchor "
                    "compares your choice with it."}})


def _centre(shown: Shown, params: NanowellAnchorView, middle) -> tuple[float, float]:
    point = (params.center_x_um, params.center_y_um)
    if params.center_on is not None:
        if point != (None, None):
            raise Refused("Give center_on or center_x_um and center_y_um, not both.")
        return shown.places[need(params.center_on, list(shown.places), "name in this picture")]
    if (point[0] is None) != (point[1] is None):
        raise Refused("Give both center_x_um and center_y_um, or neither.")
    return middle if point[0] is None else (float(point[0]), float(point[1]))


def _drawn(shown: Shown, params: NanowellAnchorView, montage, region):
    """The figure and what the Array view drew of *region*: the image layer alone, over the run's montage or the raw tiles."""
    page = ap.AskedPage(shown.ctx, ap.saved_state(shown.ctx, shown.data, {shown.well: [shown.well]}, "array"), "array")
    st = page.st
    st.well, st.timepoint, st.image_channel, st.display_range = shown.well, shown.timepoint, None, None
    st.layers = ArrayLayers(image=params.picture_from, positions="measured").without_overlays()
    fig = page.takes(nd.page_figure(_SIDE_IN, _SIDE_IN))
    image, why = montage, ""
    for _again in range(4):                 # a closer look asks for finer tiles, which are then drawn
        if params.picture_from == "tiles":
            image, why = nwc._array_image(page, st, shown.well, shown.timepoint)
            if image is None:
                raise Refused(f"The microscope's own images cannot be shown: {why} Use the montage.")
        fig.clear()
        drawn = nwc.draw_array(fig, _NO_ROWS, shown.data, well=shown.well, timepoint=shown.timepoint, metric="n", channel=None,
                               layers=st.layers, image=image, region=region)
        if drawn is None:
            raise Refused(f"Nothing could be drawn. {nd.said_instead(fig)}")
        wants = set() if drawn.rendered is None else {(t, None) for t in drawn.rendered.unread} | set(drawn.rendered.wants)
        if not wants or set(image.failed) >= {tile for tile, _level in wants}:
            break
        nwc._want_tiles(page, wants)
    if drawn.rendered is not None and drawn.rendered.unread:        # drawn, these would be black, which reads as an empty place
        raise Refused(f"Not every one of the microscope's own images could be read: {st.tile_why or 'no reason is known'} "
                      "Use the montage.")
    return fig, drawn


def _write_names(drawn, places: dict[str, tuple[float, float]], image) -> dict[str, list[int]]:
    """Each name in the picture, written between its nanowell and the one below, and where it is.
    One off the stitched *image* (left, top, right, bottom) has nothing over it to look at and gets none."""
    from matplotlib.patheffects import withStroke

    from ui.theme import Colors, PlotType

    x0, y0 = max(drawn.region[0], image[0]), max(drawn.region[1], image[1])
    x1, y1 = min(drawn.region[2], image[2]), min(drawn.region[3], image[3])
    pitch = min(math.dist(a, b) for i, a in enumerate(places.values()) for b in list(places.values())[i + 1:i + 2])
    edge = 0.25 * pitch
    inside = {n: p for n, p in places.items() if x0 + edge < p[0] < x1 - edge and y0 + edge < p[1] < y1 - 0.55 * pitch}
    for name, (x, y) in inside.items():
        drawn.ax.text(x, y + 0.46 * pitch, name, ha="center", va="center", fontsize=PlotType.caption, color=Colors.warn,
                      path_effects=[withStroke(linewidth=2.5, foreground="black")], gid="nw-place-name")
    return {name: [round(x), round(y)] for name, (x, y) in inside.items()}


def _png(fig, ax) -> str:
    """The picture alone, without the figure's title and footer, which speak of the run's result."""
    from matplotlib.transforms import Bbox

    box = ax.get_window_extent().transformed(fig.dpi_scale_trans.inverted())
    out = io.BytesIO()
    with rc_overrides():        # a setting another figure's save has changed would reach this one
        fig.savefig(out, format="png", dpi=_DPI, facecolor=fig.get_facecolor(), bbox_inches=Bbox(box.get_points()))
    return base64.b64encode(out.getvalue()).decode("ascii")
