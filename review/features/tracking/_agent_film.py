"""``agent.track_images``: one track's frames in one picture, made by the Tracking page's own track viewer.

:class:`_Film` is that viewer, off screen and reading its frames at once instead of a few at a time. Each panel is its frame
label as it paints itself: the cell kept in the middle of a window of one size, its outline in the ink of its links, the time and
the scale bar. **The brightness range is the viewer's**, taken over every frame of the track, so it needs them all read, unless the
request gives one.
"""

from __future__ import annotations

import base64
import math
import time

from PySide6.QtCore import QBuffer, QIODevice, QPoint, Qt
from PySide6.QtGui import QImage, QPainter

from agent.protocol import Group, Refused, TrackImages, jsonable, need
from review.data.cell_crop import popup_channels
from review.data.dataset_dims import measured_page
from review.data.volume_mask import is_volume
from review.domain.z_view import ZView

from . import _agent_page as ap
from . import _agent_values as av
from . import _film_load, link_state_compute
from ._agent_draw import rules_in_force
from ._agent_table import life
from .viewer_view import FRAME_MIN_PX, LOAD_BATCH, SOURCES, TrackViewer

MAX_PANELS = 24
MAX_PANEL_SIDE = 480
#: Seconds one request may read images for: a call has to end well inside the 180 s a client waits.
READ_SECONDS = 100.0
_GAP = 6
_ONE_IMAGE = ("This dataset's run measured one image per field, and Tracking shows that one, so there is no plane or projection to "
              "choose. Leave both out.")


class _Film(TrackViewer):
    """The page's track viewer, which reads its frames when asked for them."""

    #: Positions to read; ``None`` for all of them, which the viewer's own brightness range needs.
    wanted: set[int] | None = None
    until = math.inf

    def _load_relative_images(self) -> None:
        """The cards of the parent and daughters are not in the picture."""

    def _next_batch(self) -> None:
        todo = [i for i in self._remaining if self.wanted is None or i in self.wanted]
        self._remaining = []
        for at in range(0, len(todo), LOAD_BATCH):
            if time.monotonic() > self.until:
                raise Refused(f"Only {at} of the {len(todo)} frames of this track could be read in {READ_SECONDS:.0f} s, and the "
                              "page's brightness range is taken over all of them. Give window_low and window_high with a few "
                              "timepoints_h.")
            batch = todo[at:at + LOAD_BATCH]
            loaded = _film_load.load_frames(self.ctx, self._frame_cache, self._well, [self._frames[i] for i in batch],
                                            self._channel_name(), self._source_name(), self._side, self._z)
            self._loaded.update(zip(batch, loaded))

    def panel(self, index: int, side: int) -> QImage:
        """The frame at *index* as the viewer shows it, *side* pixels across."""
        self._frame.setFixedSize(side, side)
        self.set_position(index)
        self._show_frame()
        return self._frame.grab().toImage()


def track_images(ctx, params: TrackImages) -> dict:
    _check(params)
    need(params.track.well, sorted(ctx.state.dataset.well_paths or {}), "well of track")
    with ap.page_of(ctx, "traces", groups=[Group(name=params.track.well, wells=[params.track.well])]) as page:
        page.collect({})
        page.need_something(named=True)
        page.follow(params.track)
        _choose_z(page, params)
        film = _Film(None, page)
        try:
            return jsonable(_shown(ctx, page, film, params))
        finally:
            film.clear()
            film.forget_images()
            ap.delete_now(film)


def _check(params: TrackImages) -> None:
    if not FRAME_MIN_PX <= params.panel_px <= MAX_PANEL_SIDE:
        raise Refused(f"panel_px must be from {FRAME_MIN_PX} to {MAX_PANEL_SIDE}, not {params.panel_px}.")
    need(params.stage, [s.lower() for s in SOURCES], "stage")
    low, high = params.window_low, params.window_high
    if (low is None) != (high is None):
        raise Refused("Give both window_low and window_high, or neither.")
    if low is not None and not (math.isfinite(low) and math.isfinite(high) and low < high):
        raise Refused(f"window_low must be below window_high, not {low:g} and {high:g}.")
    if params.plane is not None and params.projection is not None:
        raise Refused("Ask for one plane or for a projection of the planes, not both.")


def _choose_z(page: ap.AskedPage, params: TrackImages) -> None:
    """The plane or projection asked for as the viewer's Z bar would choose it, on this request's own Z view."""
    if params.plane is None and params.projection is None:
        return
    if not is_volume(page):
        raise Refused(_ONE_IMAGE)
    if params.projection is not None:
        page.state.image_view.set_z_view(ZView(params.projection))
        return
    from .z_note_compute import track_z

    opened = track_z(page)
    numbers = list(opened.numbers or range(1, opened.depth + 1))
    need(params.plane, numbers, "plane")
    page.state.image_view.set_z_view(ZView("plane", measured_page(params.plane - 1, opened.depth, opened.numbers)))


def _shown(ctx, page: ap.AskedPage, film: _Film, params: TrackImages) -> dict:
    if params.channel:
        page.st.viewer_match_channel = False            # a channel asked for is shown, whatever the page's switch says
    channel = params.channel or film._channel_name()
    names = {c.lower(): c for c in popup_channels(page)}
    channel = names[need(channel.lower(), list(names), "channel")]
    film._channel.setCurrentIndex(film._channel.findData(channel))     # the list reads in capitals; its data is the name
    film._source.setCurrentText(params.stage.capitalize())
    # The frames without their images first: which there are says which to read.
    film.wanted = set()
    film.set_track(params.track.well, params.track.track_id)
    if film._missing:
        raise Refused(f"{film._missing} draw_tracks and list_tracks need no images.")
    at = _positions(film, params.timepoints_h)
    given = params.window_low is not None
    film.wanted, film.until = set(at) if given else None, time.monotonic() + READ_SECONDS
    film._start_load()
    if given:
        film._override = (params.window_low, params.window_high)
    window = film._window()
    if not any(film._loaded[i].crop is not None for i in at if i in film._loaded):
        problems = list(dict.fromkeys(v.problem for v in film._loaded.values() if v.problem))
        raise Refused(f"No image of this track could be shown. {' '.join(problems[:3])}".strip())
    film._paint_loaded(everything=True)
    panels = [film.panel(i, params.panel_px) for i in at]
    data = page.st.data[params.track.well]
    row = data.table[data.table["track_id"] == params.track.track_id].iloc[0]
    cells = data.cells[data.cells["track_id"] == params.track.track_id]
    frames = [_frame_said(film, i) for i in at]
    return {"png": base64.b64encode(_sheet(panels)).decode("ascii"), "drawn": {
        "kind": "Tracking, one track's frames", "well": params.track.well, "track_id": params.track.track_id,
        "field": str(row["fov"]), "in_words": life(data, row, cells), "channel": channel, "stage": film._source_name().lower(),
        "frames": frames, "frames_in_the_track": len(film._frames),
        **({"frames_not_shown": len(film._frames) - len(at)} if len(at) < len(film._frames) else {}),
        "brightness": {"low": av.number(window[0]), "high": av.number(window[1]), "in_words": film._brightness.sentence()},
        "outlines": "The followed cell is outlined; the color says whether it is linked to the frame before and after, as each "
                    "frame's links does in words.",
        "image_of_the_stack": film._z_note() or None, "units": av.units_said({params.track.well: data}), **rules_in_force(ctx)}}


def _positions(film: _Film, hours: list[float]) -> list[int]:
    """The frames to show: those at *hours*, else the first, the last and evenly spaced ones between."""
    n = len(film._frames)
    if not hours:
        most = min(n, MAX_PANELS // 2)
        return sorted({round(i * (n - 1) / max(1, most - 1)) for i in range(most)})
    if len(hours) > MAX_PANELS:
        raise Refused(f"At most {MAX_PANELS} timepoints fit in one picture, not {len(hours)}.")
    from util.timepoint import parse_hours

    named = {av.number(parse_hours(t)): i for i, t in enumerate(film._timepoints)}
    return [named[need(av.number(h), list(named), "timepoint of this track, in hours,")] for h in hours]


def _frame_said(film: _Film, index: int) -> dict:
    frame, loaded = film._frames[index], film._loaded.get(index)
    out = {"timepoint": film._timepoints[index], "time": film._time_text(index)}
    if frame is None:
        return {**out, "cell": None, "why_empty": "the track has no cell here"}
    state = film.state_of(frame)
    out |= {"cell": frame.nucleus_id, "links": link_state_compute.WORDS.get(state) if state is not None else None,
            "outlined": loaded.mask_crop is not None and bool((loaded.mask_crop == frame.nucleus_id).any())}
    return {**out, "problem": loaded.problem} if loaded.problem else out


def _sheet(panels: list[QImage]) -> bytes:
    """*panels* in rows, first to last, as one PNG."""
    columns = min(len(panels), max(1, math.ceil(math.sqrt(len(panels) * 1.5))))
    rows, side = math.ceil(len(panels) / columns), panels[0].width()
    sheet = QImage(columns * (side + _GAP) + _GAP, rows * (side + _GAP) + _GAP, QImage.Format.Format_RGB888)
    sheet.fill(Qt.GlobalColor.white)
    painter = QPainter(sheet)
    for i, panel in enumerate(panels):
        painter.drawImage(QPoint(_GAP + (i % columns) * (side + _GAP), _GAP + (i // columns) * (side + _GAP)), panel)
    painter.end()
    out = QBuffer()
    out.open(QIODevice.OpenModeFlag.WriteOnly)
    sheet.save(out, "PNG")
    return bytes(out.data())
