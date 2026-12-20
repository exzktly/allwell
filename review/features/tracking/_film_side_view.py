"""The film's side views, the Qt half: the toggle, the read under way, and the figure drawn in the frame's place.

With **Side views** ticked (a whole-volume run only) the frame label shows one picture: the film's own frame (the same pixels, outline
and link ink as without) with the XZ strip under it and the YZ strip beside it, cut through the window's centre, which is the tracked
cell (``review.core.side_views_figure``, the figure Segmentation, the Playground and Batch Export share). The window is read once per
frame, off the GUI thread (:func:`._film_side.read_window`), and the cuts, the mode and the layout are made from it on this thread with
nothing left to read: they are ``Z x side x side`` crops, never a field's stack.

**Where it fits.** The label is as wide as the dock lets it be, so the figure is laid out for that width. When the XY image would
come out narrower than the film's own minimum the YZ strip is left out (the figure's phone form) and the toggle's tooltip says so; on a
phone the strip is left out always and the sheet says so (:data:`review.domain.side_views.PHONE_NOTE`).
"""

from __future__ import annotations

import logging
from collections import OrderedDict

import numpy as np
import shiboken6
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QCheckBox, QComboBox, QLabel, QVBoxLayout, QWidget

from core.worker_bridge import run_off_thread
from review.domain import side_views as sv
from review.features.tracking import _film_side
from review.features.tracking._film_side import Windowed
from ui import theme
from widgets.flow_layout import FlowLayout

_logger = logging.getLogger("review")

#: How many frames' windows are kept (each about 2 MB at the film's window): the frames either side of the one on show, and some more.
WINDOW_CACHE_MAX = 16

TIP = ("Show the XZ and YZ views through the tracked cell: an XZ strip under the frame and a YZ strip beside it. "
       "They follow the cell from frame to frame.")
NARROW_TIP = "YZ needs a wider panel."

_WHITE = (255, 255, 255)


def rgb_of(image: QImage) -> np.ndarray:
    """The ``(h, w, 3)`` ``uint8`` array of a tightly packed ``Format_RGB888`` image (what the film's own painter returns)."""
    w, h = image.width(), image.height()
    return np.frombuffer(image.constBits(), dtype=np.uint8, count=3 * w * h).reshape(h, w, 3).copy()


class SideViews:
    """One viewer's side views: its toggle and mode, the windows read, and the drawing of the figure into the viewer's frame label."""

    def __init__(self, viewer, min_xy_px: int) -> None:
        self.viewer = viewer
        self.min_xy_px = min_xy_px
        self.mode = sv.CUT
        self.windows: OrderedDict = OrderedDict()
        self.loading: tuple | None = None
        self.failed: set = set()
        self.generation = 0
        self.drawn: dict | None = None
        self.narrow = False
        self.inputs = None                    # the SideInputs the figure on show was drawn from (what a test reads)
        self.shown_frame = None               # the frame the figure on show is of
        self.section = self._build(viewer)

    # ── building ────────────────────────────────────────────────────────────────────────────────────────────

    def _build(self, viewer) -> QWidget:
        section = QWidget(viewer)
        lay = QVBoxLayout(section)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(theme.Spacing.xs)
        row_host = QWidget(section)
        row = FlowLayout(row_host, 0, theme.Spacing.sm, theme.Spacing.xs)
        self.box = QCheckBox("Side views", row_host)
        self.box.setToolTip(TIP)
        self.box.toggled.connect(self._toggled)
        row.addWidget(self.box)
        self.mode_pair, mode_row = viewer._pair("Side views show", row_host)
        self.combo = QComboBox(self.mode_pair)
        for key, words in sv.MODES:
            self.combo.addItem(words, key)
        self.combo.currentIndexChanged.connect(self._mode_changed)
        mode_row.addWidget(self.combo)
        self.mode_pair.hide()
        row.addWidget(self.mode_pair)
        lay.addWidget(row_host)
        self.note = QLabel(sv.PHONE_NOTE, section)
        self.note.setWordWrap(True)
        self.note.setProperty("textRole", "help")
        self.note.hide()
        lay.addWidget(self.note)
        section.hide()
        return section

    # ── state ───────────────────────────────────────────────────────────────────────────────────────────────

    def active(self) -> bool:
        """Whether the figure is drawn in the frame's place: the box is ticked, the run is whole volumes and a frame holds planes."""
        z = self.viewer._z
        return bool(self.box.isChecked() and z.volume and z.depth > 1)

    def sync(self) -> None:
        """The run's Z facts changed (a track was set, the dataset changed): the section is offered for a whole-volume run, greyed with
        the reason when a field holds one plane."""
        from review.core.z_bar_view import ONE_PLANE

        z = self.viewer._z
        self.section.setVisible(bool(z.volume))
        one = bool(z.volume and z.depth <= 1)
        self.box.setEnabled(not one)
        self.box.setToolTip(ONE_PLANE if one else TIP)
        self._chrome()

    def _chrome(self) -> None:
        on = self.active()
        self.mode_pair.setVisible(on)
        self.note.setVisible(on and self.viewer._phone)

    def phone_changed(self) -> None:
        self._chrome()
        if self.active():
            self.viewer._show_frame()

    def _toggled(self, _on: bool) -> None:
        self._chrome()
        self.viewer._show_frame()

    def _mode_changed(self, _index: int) -> None:
        self.mode = str(self.combo.currentData())
        if self.active():
            self.viewer._show_frame()

    def forget(self) -> None:
        """The dataset changed: drop every window and let a read under way land into nothing."""
        self.generation += 1
        self.windows.clear()
        self.failed.clear()
        self.loading = None

    # ── the data ────────────────────────────────────────────────────────────────────────────────────────────

    def _window(self, frame) -> Windowed | str:
        """The frame's window when it is read; else the sentence that says why not. A read is started once per key."""
        v = self.viewer
        key = _film_side.window_key(v.ctx, v._well, frame, v._channel_name(), v._source_name(), v._side)
        hit = self.windows.get(key)
        if hit is not None:
            self.windows.move_to_end(key)
            return hit
        if key in self.failed:
            return sv.UNREADABLE
        if self.loading == key:
            return sv.READING
        self.loading = key
        generation = self.generation
        ctx, cache, well = v.ctx, v._frame_cache, v._well
        channel, source, side = v._channel_name(), v._source_name(), v._side

        def job():
            return _film_side.read_window(ctx, cache, well, frame, channel, source, side)

        def landed(result=None) -> None:
            if generation != self.generation or not shiboken6.isValid(v):
                return
            if self.loading == key:
                self.loading = None
            if isinstance(result, Windowed):
                self.windows[key] = result
                while len(self.windows) > WINDOW_CACHE_MAX:
                    self.windows.popitem(last=False)
            else:
                if isinstance(result, str):
                    _logger.warning("Tracking: the side views of %s could not be read: %s", frame.timepoint, result)
                self.failed.add(key)
            if self.active():
                v._show_frame()

        self._bridge = run_off_thread(job, on_done=landed, on_failed=landed)
        return sv.READING

    # ── drawing ─────────────────────────────────────────────────────────────────────────────────────────────

    def show(self, native: QImage, loaded, caption: str, tooltip: str) -> None:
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
        width = max(self.min_xy_px, label.width())
        phone = bool(v._phone)
        self.narrow = False
        if not phone and fig.xy_width(width, region, depth, aspect, um_plane, False) < self.min_xy_px:
            phone, self.narrow = True, True               # the XY image would be narrower than the film's own minimum: no YZ strip
        plane = z.view.plane_index if z.view.kind == "plane" else None
        window_lut = v._window() or (0.0, 1.0)
        inp = fig.SideInputs(
            rgb=rgb, cuts=cuts, depth=depth, plane=None if plane is None else max(0, min(depth - 1, int(plane))),
            plane_numbers=z.numbers, aspect=aspect, um_per_plane=um_plane, lut=tuple(window_lut), tint=_WHITE,
            included=None, focused=int(frame.nucleus_id), phone=phone,
            note=sv.RAW_STRIPS if window is not None and window.raw_note else "", message=message)
        px_w = int(round(width * dpr))
        px_h = fig.fitted_height(px_w, region, depth, aspect, um_plane, phone)
        self.inputs, self.shown_frame = inp, frame
        rgba, self.drawn = fig.render_rgba(inp, px_w, px_h, region, dpi=100.0 * dpr)
        h, w = rgba.shape[:2]
        image = QImage(rgba.data, w, h, 4 * w, QImage.Format_RGBA8888).copy()
        image.setDevicePixelRatio(dpr)
        self.box.setToolTip(TIP + (" " + NARROW_TIP if self.narrow else ""))
        label.set_figure(image, caption, tooltip)
        self._chrome()
