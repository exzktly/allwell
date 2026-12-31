"""The film's side views, the Qt half: the toggle, the read under way, and the figure drawn in the frame's place.

With **Side views** ticked (a whole-volume run only) the frame label shows one picture: the film's own frame (the same pixels, outline
and link ink as without) with the XZ strip under it and the YZ strip beside it, cut through the window's centre, which is the tracked
cell (``review.core.side_views_figure``, the figure Segmentation, the Playground and Batch Export share), and the film's scale bar over
the frame. The window is read off the GUI thread (:func:`._film_side.read_window`) through the shared reader
(``review.core.side_views_load.StackReader``): at most one read under way and one waiting behind it, so scrubbing across the strip
reads the frame the scrubber stops on and not every frame it passed, and a read that lands for a frame no longer on show is dropped.
The reader keeps the windows of the last :data:`WINDOW_CACHE_MAX` frames (``Z x side x side`` crops, never a field's stack); the cuts,
the mode and the layout are made from a window on this thread with nothing left to read.

The toggle and the choice are control specs (:data:`SPECS`) on the page's state (``TrackingState.film_side_views`` /
``film_side_mode``), rendered into the viewer's row by ``ui.controls.build.render_rows`` and kept by their own binder.

**Where it fits.** The label is as wide as the dock lets it be, so the figure is laid out for that width. When the XY image would
come out narrower than the film's own minimum the YZ strip is left out (the figure's phone form) and the toggle's tooltip says so; on a
phone the strip is left out always and the sheet says so (:data:`review.domain.side_views.PHONE_NOTE`).
"""

from __future__ import annotations

import logging

import numpy as np
import shiboken6
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from review.domain import side_views as sv
from review.features.tracking import _film_side, film_compute
from ui import theme
from ui.controls import spec as k
from ui.controls.build import fit_to_row
from ui.controls.spec import ControlSpec, Option
from widgets.flow_layout import FlowLayout

_logger = logging.getLogger("review")

#: The fewest characters *Side views show*'s pop-up is sized for. The caption beside it is a long one and the unfolded Duo's sheet is
#: 374 px, so the usual eight (``ui.controls.build.ROW_COMBO_CHARS``) left the pair 4 px too wide; the choice takes the rest of the row
#: whenever the row has it.
MODE_COMBO_CHARS = 5

#: How many frames' windows are kept (each about 2 MB at the film's window): the frames either side of the one on show, and some more.
WINDOW_CACHE_MAX = 16

TIP = ("Show the XZ and YZ views through the tracked cell: an XZ strip under the frame and a YZ strip beside it. "
       "They follow the cell from frame to frame.")
NARROW_TIP = "YZ needs a wider panel."

_WHITE = (255, 255, 255)


def rgb_of(image: QImage) -> np.ndarray:
    """The ``(h, w, 3)`` ``uint8`` array of a ``Format_RGB888`` image (what the film's own painter returns). Read row by row through
    ``bytesPerLine``: a ``QImage`` that owns its buffer pads every row to four bytes, and the film's window is always an odd number of
    pixels across (``film_compute.window_side``), so ``3 * width`` is never the row's length in memory."""
    w, h, line = image.width(), image.height(), image.bytesPerLine()
    rows = np.frombuffer(image.constBits(), dtype=np.uint8, count=line * h).reshape(h, line)
    return rows[:, :3 * w].reshape(h, w, 3).copy()


# ── the controls ─────────────────────────────────────────────────────────────────────────────────────────────────

class _Store:
    """The viewer's side-view settings as paths, on the Tracking page's state."""

    PATHS = ("tracking.film_side_views", "tracking.film_side_mode")

    def __init__(self, views: SideViews) -> None:
        self.views = views

    @property
    def st(self):
        return self.views.state()

    def read(self, path: str):
        if path not in self.PATHS:
            raise KeyError(path)
        st = self.st
        if path == "tracking.film_side_views":
            return bool(st.film_side_views) if st is not None else False
        return str(st.film_side_mode) if st is not None else sv.CUT

    def write(self, path: str, value) -> None:
        if path not in self.PATHS:
            raise KeyError(path)
        st = self.st
        if st is None:
            return
        if path == "tracking.film_side_views":
            st.film_side_views = bool(value)
            self.views.toggled()
        else:
            st.film_side_mode = str(value or sv.CUT)
            self.views.mode_changed()


def _offered(store: _Store) -> bool:
    return store.views.offered()


def _one_plane(store: _Store) -> str | None:
    from review.core.z_bar_view import ONE_PLANE

    return ONE_PLANE if store.views.one_plane() else None


def _tip(store: _Store) -> str:
    return TIP + (" " + NARROW_TIP if store.views.narrow else "")


def _mode_shown(store: _Store) -> bool:
    return store.views.active()


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="film_side_views", kind=k.CHECKBOX, label="Side views", place=k.card("Side views"),
                bind="tracking.film_side_views", tooltip=_tip, visible=_offered, disabled=_one_plane),
    ControlSpec(id="film_side_mode", kind=k.CHOICE, label="Side views show", place=k.card("Side views"),
                bind="tracking.film_side_mode", options=tuple(Option(key, words) for key, words in sv.MODES),
                visible=_mode_shown),
)


class _Rows:
    """The viewer's side-view row as a host ``render_rows`` fills: each row an item of one flow (a caption and its control kept
    on one line, as the viewer's other pairs are)."""

    def __init__(self, viewer, parent: QWidget, flow: FlowLayout) -> None:
        self.viewer, self.parent, self.flow = viewer, parent, flow

    def add_row(self, caption: str, *widgets: QWidget) -> QWidget:
        if caption:
            item, row = self.viewer._pair(caption, self.parent)
            # The caption wraps rather than holding the row: *Side views show* beside its choice was 340 px in DejaVu Sans, 6 px
            # wider than the unfolded Duo's sheet leaves the Detail tab, so the tab scrolled sideways
            # (tests/test_tracking_film_side_views_fit_a_phone.py)
            for label in item.findChildren(QLabel):
                label.setWordWrap(True)
        else:
            from PySide6.QtWidgets import QHBoxLayout

            item = QWidget(self.parent)
            row = QHBoxLayout(item)
            row.setContentsMargins(0, 0, 0, 0)
        for widget in widgets:
            row.addWidget(widget)
        self.flow.addWidget(item)
        return item


# ── the side views ───────────────────────────────────────────────────────────────────────────────────────────────

class SideViews:
    """One viewer's side views: its controls, the windows read, and the drawing of the figure into the viewer's frame label."""

    def __init__(self, viewer, min_xy_px: int) -> None:
        from review.core.side_views_load import StackReader

        self.viewer = viewer
        self.min_xy_px = min_xy_px
        self.reader = StackReader(keep=WINDOW_CACHE_MAX)
        self.drawn: dict | None = None
        self.narrow = False
        self.inputs = None                    # the SideInputs the figure on show was drawn from (what a test reads)
        self.shown_frame = None               # the frame the figure on show is of
        self.store = _Store(self)
        self.section = self._build(viewer)

    # ── building ────────────────────────────────────────────────────────────────────────────────────────────

    def _build(self, viewer) -> QWidget:
        from ui.controls.binding import Binder
        from ui.controls.build import render_rows

        section = QWidget(viewer)
        lay = QVBoxLayout(section)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(theme.Spacing.xs)
        row_host = QWidget(section)
        flow = FlowLayout(row_host, 0, theme.Spacing.sm, theme.Spacing.xs)
        self.binder = Binder(self.store)
        bound = render_rows(_Rows(viewer, row_host, flow), SPECS, self.binder, registry=viewer.ctx.widgets)
        self.box = bound["film_side_views"].widget
        self.combo = bound["film_side_mode"].widget
        # The choice gives way to its row (shortened with an ellipsis) rather than holding the row, and so the Detail tab of a
        # phone's Controls sheet, as wide as *Max over the shown region* and its caption together (518 px in a 374 px sheet).
        fit_to_row(self.combo)
        self.combo.setMinimumContentsLength(MODE_COMBO_CHARS)
        lay.addWidget(row_host)
        self.note = QLabel(sv.PHONE_NOTE, section)
        self.note.setWordWrap(True)
        self.note.setProperty("textRole", "help")
        self.note.hide()
        lay.addWidget(self.note)
        section.hide()
        self.binder.refresh()
        return section

    # ── state ───────────────────────────────────────────────────────────────────────────────────────────────

    def state(self):
        return self.viewer.ctx.state.feature_slice("tracking")

    @property
    def mode(self) -> str:
        st = self.state()
        return str(st.film_side_mode) if st is not None else sv.CUT

    def offered(self) -> bool:
        return bool(self.viewer._z.volume)

    def one_plane(self) -> bool:
        z = self.viewer._z
        return bool(z.volume and z.depth <= 1)

    def active(self) -> bool:
        """Whether the figure is drawn in the frame's place: the box is ticked, the run is whole volumes and a frame holds planes."""
        st = self.state()
        z = self.viewer._z
        return bool(st is not None and st.film_side_views and z.volume and z.depth > 1)

    def sync(self) -> None:
        """The run's Z facts changed (a track was set, the dataset changed): the section is offered for a whole-volume run, greyed with
        the reason when a field holds one plane."""
        self.section.setVisible(self.offered())
        self._chrome()

    def _chrome(self) -> None:
        self.binder.refresh()
        self.note.setVisible(self.active() and self.viewer._phone)

    def phone_changed(self) -> None:
        self._chrome()
        if self.active():
            self.viewer._show_frame()

    def toggled(self) -> None:
        if not self.active():
            self.reader.clear()              # the windows are not kept while nothing draws them
        self._chrome()
        self.viewer._show_frame()

    def mode_changed(self) -> None:
        self._chrome()
        if self.active():
            self.viewer._show_frame()

    def forget(self) -> None:
        """The dataset or the track changed: drop every window and let a read under way land into nothing."""
        self.reader.clear()

    # ── the data ────────────────────────────────────────────────────────────────────────────────────────────

    def _window(self, frame) -> _film_side.Windowed | str:
        """The frame's window when it is read; else the sentence that says why not."""
        v = self.viewer
        key = _film_side.window_key(v.ctx, v._well, frame, v._channel_name(), v._source_name(), v._side)
        ctx, cache, well = v.ctx, v._frame_cache, v._well
        channel, source, side = v._channel_name(), v._source_name(), v._side

        def job():
            window = _film_side.read_window(ctx, cache, well, frame, channel, source, side)
            return (window,) if window is not None else None

        def landed() -> None:
            if shiboken6.isValid(v) and self.active():
                v._show_frame()

        got = self.reader.get(key, job, landed)
        return got if isinstance(got, str) else got[0]

    # ── drawing ─────────────────────────────────────────────────────────────────────────────────────────────

    def show(self, native: QImage, loaded, caption: str, tooltip: str, short: str) -> None:
        """Draw the figure for the frame on show into the frame label. *native* is the film's own picture of the frame at the window's
        size (the same pixels, outline and ink as without side views)."""
        from review.core import side_views_figure as fig
        from review.data.dataset_dims import dataset_scale, source_planes

        v = self.viewer
        frame, z, label = loaded.frame, v._z, v._frame
        side = v._side
        centre = side // 2
        rgb = rgb_of(native)
        message = sv.uneven_planes(source_planes(v.ctx)[0])
        window = None if message else self._window(frame)
        if isinstance(window, str):
            message, window = window, None
        if window is not None and window.stack.shape[1:] != (side, side):
            window, message = None, sv.MISMATCH
        region = sv.whole(side, side)
        cuts = (sv.side_cuts(window.stack, centre, centre, region, self.mode, window.labels)
                if window is not None else None)
        um_px, um_plane = dataset_scale(v.ctx)
        aspect = sv.plane_aspect(um_px, um_plane)
        depth = window.stack.shape[0] if window is not None else max(1, z.depth)
        dpr = label.devicePixelRatioF()
        least = min(self.min_xy_px, label.least())       # smaller while it stands beside the brightness row
        width = max(least, label.width())
        phone = bool(v._phone)
        self.narrow = False
        if not phone and fig.xy_width(width, region, depth, aspect, um_plane, False, 100.0, z.numbers) < least:
            phone, self.narrow = True, True               # the XY image would be narrower than the film's own minimum: no YZ strip
        plane = z.view.plane_index if z.view.kind == "plane" else None
        window_lut = v._window() or (0.0, 1.0)
        inp = fig.SideInputs(
            rgb=rgb, cuts=cuts, depth=depth, plane=None if plane is None else max(0, min(depth - 1, int(plane))),
            plane_numbers=z.numbers, aspect=aspect, um_per_plane=um_plane, um_per_px=um_px, lut=tuple(window_lut), tint=_WHITE,
            included=None, focused=int(frame.nucleus_id), phone=phone,
            note=window.note if window is not None else "", message=message)
        px_w = int(round(width * dpr))
        px_h = fig.fitted_height(px_w, region, depth, aspect, um_plane, phone, 100.0 * dpr, z.numbers)
        self.inputs, self.shown_frame = inp, frame
        rgba, self.drawn = fig.render_rgba(inp, px_w, px_h, region, dpi=100.0 * dpr)
        h, w = rgba.shape[:2]
        image = QImage(rgba.data, w, h, 4 * w, QImage.Format_RGBA8888).copy()
        image.setDevicePixelRatio(dpr)
        left, top, xy_w, xy_h = self.drawn["layout"]["xy"]
        xy_box = QRectF(left / dpr, top / dpr, xy_w / dpr, xy_h / dpr)      # the frame's place in the figure, in label pixels
        bar = film_compute.scale_bar(v._um_per_px, side)
        label.set_figure(image, caption, tooltip, bar=None if bar is None else (bar[0], bar[1], side), xy_box=xy_box,
                         short=short)
        self._chrome()
