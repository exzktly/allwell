"""The in-app editor's window: one field, one frame at a time, every cell outlined in the ink of its link state.

**The tools** (Draw, Redraw, Erase cell, Merge, Link, Cut, Remove from tracks, Swap parents, Undo, Redo) are
:class:`~review.features.tracking.editor_tools_view.EditorTools`, built in the tool row and given the canvas's clicks and keys; this
module is the picture, the stepping and the frame reads. It is opened by *Correct tracks in All-Well…* (:func:`open_editor`, which
``tab_view`` hands to ``RoundTrip`` as its ``editor_opener``) and by the entry :func:`add_entry` puts in the track viewer's action
row. It is a non-modal window, one per application, registered as ``_tr_editor``.

**Why a ``QGraphicsView`` and not the viewer's painting.** :class:`viewer_view.TrackViewer` paints a fixed square window
around *one* cell into a ``QImage`` shown by a ``QLabel``: it outlines only that cell (``viewer_view._paint``), cuts the
image to the cell's window, and has no coordinate system a mouse could be asked about. The editor shows the *whole field*,
outlines *every* cell, zooms, and in the next rows must turn a click into a pixel of the label image (the polygon's
vertices are full-frame pixel coordinates, ``review.domain.mask_edits``) and pick the cell under it. A ``QGraphicsView``
gives that for free (``mapToScene`` is the pixel under the pointer at any zoom) and keeps the picture, the outlines and the
ids as separate scene items, so a tool can later add a rubber-band polygon above them without repainting a ``QImage``. What
is shared with the viewer is what must agree with it, not the painting: the inks (``viewer_view.link_ink`` through
``LINK_INKS``), the legend (:func:`viewer_view.make_legend`), the words for each state (``link_state_compute``).

**What it draws.** The raw frame in grey (the channel the page has chosen, else the first the dataset has; the frame is
read in the same worker as the mask, never on the GUI thread), over it one image of outline pixels (``editor_compute``),
and each cell's label as text at its centre in the cell's own ink, so a colour is never the only signal. A cell with no row
in the links is outlined as a cell with no parent and no daughter (``editor_compute.unlinked_state``). Hovering a cell reads
its label and state in words under the picture. Where the raw frames are not on this machine the outlines are drawn on an
empty field and a note says so.

**Where the masks come from.** One call, ``controller.frame_mask``: the original label image with the frame's saved mask
operations applied, until the effective-mask function (row E3) replaces its body.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
import pandas as pd
import shiboken6
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPixmap, QTransform
from PySide6.QtWidgets import (
    QDialog, QGraphicsItem, QGraphicsPixmapItem, QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView, QHBoxLayout, QLabel, QSlider,
    QVBoxLayout, QWidget,
)

from core.worker_bridge import run_off_thread
from domain.image_identity import normalize_fov
from review.data import frame_load, track_join
from review.data.cell_crop import normalise
from review.features.tracking import _viewer_phone, editor_compute, strip_compute
from review.features.tracking import controller as trc
from review.features.tracking._roundtrip_controller import pick_target
from review.features.tracking.editor_strip_view import NeighbourPane
from review.features.tracking.editor_tools_view import EditorTools
from review.features.tracking import link_state_compute as states
from review.features.tracking.viewer_view import link_ink, make_legend, popup_channels
from ui import buttons, theme

log = logging.getLogger(__name__)

#: The widget names a test or another module finds the editor's parts by.
WINDOW_KEY = "_tr_editor"
TOOL_ROW_NAME = "TrackEditorToolRow"
MESSAGE_NAME = "TrackEditorMessage"
ENTRY_KEY = "_tr_viewer_edit_btn"
ENTRY_TEXT = "Edit in All-Well…"
ENTRY_TIP = "Open this field in the editor, at this frame"

#: The most cell labels written on the picture; a frame with more is drawn outlined, and the note says so.
MAX_ID_LABELS = 2000
#: The picture's grey range: these percentiles of the finite pixels of the frame.
GREY_PERCENTILES = (1.0, 99.9)
#: The z of the outline of the cell the strip is reading, above the picture and the outlines, below the tools' own.
_Z_FOCUS = 19.0
#: One wheel notch zooms by this factor.
ZOOM_STEP = 1.25

NO_LABELS = "This frame has no label image on this machine, so there is nothing to outline."
NO_IMAGES = "The raw images are not on this machine: the cells are outlined on an empty field."


@dataclass(frozen=True)
class EditorFrame:
    """One frame as the worker read it: the label image (``None`` when it is not on this machine) and the raw frame as 8-bit
    grey (``None`` likewise)."""

    timepoint: str
    mask: np.ndarray | None
    grey: np.ndarray | None


def read_frame(ctx, cache: dict, well: str, fov: str, timepoint: str, channel: str) -> EditorFrame:
    """Read one field-frame: its effective label image and its raw frame in *channel* scaled to 8-bit grey."""
    mask = trc.frame_mask(ctx, well, fov, timepoint, cache=cache)
    grey = None
    image = (frame_load.load_frame_array(ctx, cache, well, channel.upper(), timepoint, fov, use_tophat=False)
             if channel else None)
    if image is not None:
        image = np.asarray(image, dtype=np.float32)
        finite = image[np.isfinite(image)]
        if finite.size:
            lo, hi = np.percentile(finite, GREY_PERCENTILES)
            grey = (normalise(image, (lo, hi)) * 255.0).astype(np.uint8)
    return EditorFrame(timepoint, mask, grey)


class _Canvas(QGraphicsView):
    """The picture: wheel zoom about the pointer, and the pixel under the pointer reported as it moves."""

    hovered = Signal(int, int)               # row, column of the label image under the pointer (-1, -1 outside it)
    viewChanged = Signal()                   # the zoom, the pan or the size changed: the neighbouring panes follow

    def __init__(self, scene: QGraphicsScene, parent=None) -> None:
        super().__init__(scene, parent)
        self.handler = None                  # the editor's tools (editor_tools_view.EditorTools), which take the clicks and keys
        self.setMouseTracking(True)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(QColor(theme.Colors.control))
        self.setFrameShape(QGraphicsView.NoFrame)
        self.setFocusPolicy(Qt.StrongFocus)
        self.fitted = True
        for bar in (self.horizontalScrollBar(), self.verticalScrollBar()):
            bar.valueChanged.connect(lambda _v: self.viewChanged.emit())

    def fit(self) -> None:
        self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)
        self.fitted = True
        self.viewChanged.emit()

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        if self.fitted and not self.sceneRect().isEmpty():
            self.fit()
        else:
            self.viewChanged.emit()

    def zoom_by(self, notches: float, about_centre: bool = False) -> None:
        """Zoom by *notches* wheel notches: about the pointer, or (``about_centre``, a wheel turned over a neighbouring
        pane) about the point the view is centred on."""
        factor = ZOOM_STEP ** notches
        if about_centre:
            centre = self.mapToScene(self.viewport().rect().center())
            self.setTransformationAnchor(QGraphicsView.NoAnchor)
            self.scale(factor, factor)
            self.centerOn(centre)
            self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        else:
            self.scale(factor, factor)
        self.fitted = False
        self.viewChanged.emit()

    def wheelEvent(self, event) -> None:  # noqa: N802 — Qt naming
        notches = event.angleDelta().y() / 120.0
        if notches:
            self.zoom_by(notches)
        event.accept()

    def mousePressEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if self.handler is not None and event.button() == Qt.LeftButton:
            point = event.position().toPoint()
            if self.handler.press(self.mapToScene(point), point):
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if self.handler is not None and event.button() == Qt.LeftButton:
            if self.handler.double_click(self.mapToScene(event.position().toPoint())):
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if self.handler is not None and self.handler.key(event):
            event.accept()
            return
        event.ignore()                       # the window steps frames on the arrows and closes on Esc

    def pixel_at(self, point) -> tuple[int, int]:
        """``(row, column)`` of the scene pixel under the viewport point *point*; ``(-1, -1)`` outside the picture."""
        spot = self.mapToScene(point)
        rect = self.sceneRect()
        if not rect.contains(spot):
            return -1, -1
        return int(spot.y()), int(spot.x())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().mouseMoveEvent(event)
        self.hovered.emit(*self.pixel_at(event.position().toPoint()))


class TrackEditor(QDialog):
    """The editor window for one field of one well (see the module docstring)."""

    frameShown = Signal(str)                  # the timepoint now on show, once its frame has been drawn

    def __init__(self, parent, ctx) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setModal(False)
        self.setWindowTitle("Correct tracks")
        self.well: str | None = None
        self.fov: str | None = None
        self._timepoints: list[str] = []
        self._pos = -1
        self._channel = ""
        self._cache: dict = {}
        self._link_states: dict[tuple[str, str, int], str] = {}
        self._bounds: dict[str, tuple[str, str]] = {}
        self._request = 0
        self._bridge = None
        self._in_flight = False
        self._wanted: int | None = None
        self._frame: EditorFrame | None = None
        self._cell_state: dict[int, str] = {}
        self._rgba: np.ndarray | None = None
        self._texts: dict[int, QGraphicsSimpleTextItem] = {}
        self._links = pd.DataFrame()
        self._frames: dict[str, EditorFrame] = {}
        self._hover_label = 0
        self._build()
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.resize(*strip_compute.window_size(area.width(), area.height()))

    # ── building ────────────────────────────────────────────────────────────────────────────────────────────

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(theme.Spacing.sm, theme.Spacing.sm, theme.Spacing.sm, theme.Spacing.sm)
        lay.setSpacing(theme.Spacing.xs)
        self._heading = QLabel("", self)
        lay.addWidget(self._heading)
        # The tools' buttons (editor_tools_view), and under them the line that says what the active tool wants next.
        self._tool_row = QWidget(self)
        self._tool_row.setObjectName(TOOL_ROW_NAME)
        QHBoxLayout(self._tool_row).setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._tool_row)
        self._message = QLabel("", self)
        self._message.setObjectName(MESSAGE_NAME)
        self._message.setWordWrap(True)
        self._message.setProperty("textRole", "help")
        lay.addWidget(self._message)
        self._scene = QGraphicsScene(self)
        self._picture = QGraphicsPixmapItem()
        self._outlines = QGraphicsPixmapItem()
        self._outlines.setTransformationMode(Qt.SmoothTransformation)   # a thin line survives being zoomed out
        self._scene.addItem(self._picture)
        self._scene.addItem(self._outlines)
        self._focus_item = QGraphicsPixmapItem()
        self._focus_item.setZValue(_Z_FOCUS)
        self._scene.addItem(self._focus_item)
        self._canvas = _Canvas(self._scene, self)
        self._canvas.hovered.connect(self._on_hover)
        # The strip: the frame before | the frame being edited (the larger) | the frame after, read-only beside it.
        self._panes = {side: NeighbourPane(side, self) for side in strip_compute.SIDES}
        self._current_caption = QLabel("", self)
        self._current_caption.setProperty("textRole", "help")
        middle = QWidget(self)
        mid_lay = QVBoxLayout(middle)
        mid_lay.setContentsMargins(0, 0, 0, 0)
        mid_lay.setSpacing(theme.Spacing.xs)
        mid_lay.addWidget(self._current_caption)
        mid_lay.addWidget(self._canvas, 1)
        strip = QHBoxLayout()
        strip.setSpacing(theme.Spacing.sm)
        strip.addWidget(self._panes[strip_compute.PREVIOUS], strip_compute.STRETCH[strip_compute.PREVIOUS])
        strip.addWidget(middle, strip_compute.STRETCH["current"])
        strip.addWidget(self._panes[strip_compute.NEXT], strip_compute.STRETCH[strip_compute.NEXT])
        lay.addLayout(strip, 1)
        self._canvas.viewChanged.connect(self._follow_strip)
        for pane in self._panes.values():
            pane.view().resized.connect(self._follow_strip)
            pane.zoomRequested.connect(lambda notches: self._canvas.zoom_by(notches, about_centre=True))
        self._readout = QLabel("", self)
        self._readout.setWordWrap(True)
        self._readout.setProperty("textRole", "help")
        lay.addWidget(self._readout)
        self._legend = make_legend(self)
        lay.addWidget(self._legend)
        scrub = QWidget(self)
        row = QHBoxLayout(scrub)
        row.setContentsMargins(0, 0, 0, 0)
        self._back = buttons.icon_button("chevron-left", "Previous frame", scrub, on_click=lambda: self.step(-1))
        self._fwd = buttons.icon_button("chevron-right", "Next frame", scrub, on_click=lambda: self.step(1))
        self._slider = QSlider(Qt.Horizontal, scrub)
        self._slider.setRange(0, 0)
        self._slider.valueChanged.connect(self.set_position)
        self._position = QLabel("", scrub)
        self._position.setProperty("textRole", "help")
        for widget in (self._back, self._fwd):
            row.addWidget(widget)
        row.addWidget(self._slider, 1)
        row.addWidget(self._position)
        lay.addWidget(scrub)
        self._note = QLabel("", self)
        self._note.setWordWrap(True)
        self._note.setProperty("textRole", "help")
        lay.addWidget(self._note)
        self._tools = EditorTools(self)
        for pane in self._panes.values():
            pane.pressed.connect(self._tools.neighbour_press)

    # ── the interface tools and tests rely on ───────────────────────────────────────────────────────────────

    @property
    def tool_row(self) -> QWidget:
        """The row the editing tools' buttons are in."""
        return self._tool_row

    def tools(self) -> EditorTools:
        return self._tools

    def set_message(self, text: str) -> None:
        """Say what the tools want next, or why an edit was not saved."""
        self._message.setText(text)

    def message_text(self) -> str:
        return self._message.text()

    def legend(self) -> QWidget:
        """The legend of the outline colours, the viewer's."""
        return self._legend

    def canvas(self) -> QGraphicsView:
        return self._canvas

    def timepoints(self) -> list[str]:
        return list(self._timepoints)

    def position(self) -> int:
        return self._pos

    def current_timepoint(self) -> str | None:
        return self._timepoints[self._pos] if 0 <= self._pos < len(self._timepoints) else None

    def shown_timepoint(self) -> str | None:
        """The timepoint whose frame is drawn now (it trails :meth:`current_timepoint` while a frame loads)."""
        return None if self._frame is None else self._frame.timepoint

    def mask(self) -> np.ndarray | None:
        """The label image on show, or ``None``."""
        return None if self._frame is None else self._frame.mask

    def cell_states(self) -> dict[int, str]:
        """``{label: link state}`` of the cells on show."""
        return dict(self._cell_state)

    def outline_ink_at(self, row: int, col: int) -> str | None:
        """The ``#RRGGBB`` ink of the outline pixel at ``(row, col)`` of the label image, or ``None`` where there is none."""
        rgba = self._rgba
        if rgba is None or not (0 <= row < rgba.shape[0] and 0 <= col < rgba.shape[1]) or rgba[row, col, 3] == 0:
            return None
        r, g, b = (int(v) for v in rgba[row, col, :3])
        return f"#{r:02X}{g:02X}{b:02X}"

    def id_texts(self) -> dict[int, str]:
        """``{label: the text written on its cell}``."""
        return {label: item.text() for label, item in self._texts.items()}

    def id_ink(self, label: int) -> str | None:
        """The ``#RRGGBB`` its id is written in."""
        item = self._texts.get(label)
        return None if item is None else item.brush().color().name().upper()

    def readout_text(self) -> str:
        return self._readout.text()

    def note_text(self) -> str:
        return self._note.text()

    def heading_text(self) -> str:
        return self._heading.text()

    def position_text(self) -> str:
        return self._position.text()

    def has_picture(self) -> bool:
        """Whether a raw frame is drawn under the outlines."""
        return not self._picture.pixmap().isNull()

    # ── which field ─────────────────────────────────────────────────────────────────────────────────────────

    def set_field(self, well: str, fov: str, timepoint: str | None = None) -> None:
        """Show field *fov* of *well*, at *timepoint* (else its first frame). *fov* is matched to the record's own spelling
        of the field (``1`` is ``001``), which is what the archives and the operations name."""
        self._request += 1
        self.well = well
        self._cache, self._frames = {}, {}
        self._read_links(well, fov)
        channels = popup_channels(self.ctx)
        chosen = getattr(self.ctx.state.feature_slice("tracking"), "channel", "") or ""
        self._channel = chosen if chosen in channels else (channels[0] if channels else "")
        self._heading.setText(f"{well} · field {self.fov}")
        self._tools.field_changed()
        self._slider.blockSignals(True)
        self._slider.setRange(0, max(len(self._timepoints) - 1, 0))
        self._slider.blockSignals(False)
        self._frame = None
        self._note.setText("" if self._timepoints else "The tracking record lists no frames for this field.")
        start = self._timepoints.index(timepoint) if timepoint in self._timepoints else 0
        self._pos = -1
        self.set_position(start if self._timepoints else -1)

    def dataset_changed(self) -> None:
        """The dataset under the window was replaced: close it, and drop the field, the half-drawn shape, the undo history
        and any frame still being read, none of which belong to the new dataset. It opens again from the new dataset's page."""
        self._request += 1
        self._tools.discard()
        self.well = self.fov = None
        self._cache, self._frames = {}, {}
        self._links = pd.DataFrame()
        self._frame = None
        self._timepoints = []
        self._pos = -1
        self._wanted = None
        self.hide()

    def _read_links(self, well: str, fov: str) -> None:
        """The field's raw token, its timepoints and the link state of every tracked cell, from the well's effective
        links (the viewer's rule: bounds from the record, never from the frames on screen)."""
        tracks = track_join.load_for(self.ctx, well)
        fields = (tracks.record or {}).get("fields") or {}
        raw = next((str(k) for k in fields if normalize_fov(k) == normalize_fov(fov)), str(fov))
        links = tracks.links
        links = links[links["fov"].astype(str) == raw] if len(links) else links
        self.fov = raw
        self._links = links
        self._bounds = states.field_bounds(tracks.record, links)
        self._link_states = states.states_by_cell(links, self._bounds)
        self._timepoints = editor_compute.field_timepoints(
            tracks.record, raw, links["timepoint"].astype(str).tolist() if len(links) else [])

    def refresh(self) -> None:
        """Read the field's links and the frame on show again: a correction was saved."""
        if self.well is None or self.fov is None:
            return
        self._request += 1
        self._read_links(self.well, self.fov)
        self._cache, self._frames = {}, {}
        self._tools.refresh_availability()
        shown = self.current_timepoint()
        self._frame = None
        self._pos = -1
        self.set_position(self._timepoints.index(shown) if shown in self._timepoints else (0 if self._timepoints else -1))

    # ── stepping and loading ────────────────────────────────────────────────────────────────────────────────

    def step(self, delta: int) -> None:
        self.set_position(editor_compute.stepped(self._pos, delta, len(self._timepoints)))

    def set_position(self, index: int) -> None:
        count = len(self._timepoints)
        if count == 0 or not 0 <= index < count or index == self._pos and self._frame is not None:
            self._update_scrub()
            return
        self._pos = index
        self._update_scrub()
        self._wanted = index
        self._start_load()

    def _update_scrub(self) -> None:
        count = len(self._timepoints)
        self._slider.blockSignals(True)
        self._slider.setValue(max(self._pos, 0))
        self._slider.blockSignals(False)
        self._back.setEnabled(self._pos > 0)
        self._fwd.setEnabled(0 <= self._pos < count - 1)
        tp = self.current_timepoint()
        self._position.setText("" if tp is None else f"{tp} · frame {self._pos + 1} of {count}")

    def _start_load(self) -> None:
        """Read the wanted frame off the GUI thread, one read at a time: a step made while one is running is read when it
        lands (only the last wanted frame is, so holding the key does not queue a read per press)."""
        if self._in_flight or self._wanted is None or self.well is None or self.fov is None:
            return
        index, self._wanted = self._wanted, None
        timepoint, request = self._timepoints[index], self._request
        ctx, cache, well, fov, channel = self.ctx, self._cache, self.well, self.fov, self._channel
        around = [t for t in strip_compute.neighbours(self._timepoints, index) if t is not None]
        known = dict(self._frames)

        def job() -> dict[str, EditorFrame]:
            # The frame being edited first (its failure is the window's, as before); a neighbour that cannot be read is a
            # blank pane, said in the log, never a missing middle frame.
            out = {timepoint: known.get(timepoint) or read_frame(ctx, cache, well, fov, timepoint, channel)}
            for other in around:
                if other in known:
                    out[other] = known[other]
                    continue
                try:
                    out[other] = read_frame(ctx, cache, well, fov, other, channel)
                except Exception as err:  # noqa: BLE001 - a neighbour is for reading; its failure must not lose the middle frame
                    log.warning("Tracking editor: neighbouring frame %s of %s could not be read: %s", other, well, err)
                    out[other] = EditorFrame(other, None, None)
            return out

        def done(frames: dict[str, EditorFrame]) -> None:
            self._landed(request, index, frames)

        def failed(message: str) -> None:
            log.error("Tracking editor: frame %s of %s could not be read: %s", timepoint, well, message)
            self._landed(request, index, {timepoint: EditorFrame(timepoint, None, None)})

        self._in_flight = True
        self._bridge = run_off_thread(job, on_done=done, on_failed=failed)

    def _landed(self, request: int, index: int, frames: dict[str, EditorFrame]) -> None:
        if not shiboken6.isValid(self):
            return
        self._in_flight = False
        if request == self._request:
            self._frames = {t: f for t, f in frames.items() if f.mask is not None}
            if index == self._pos:
                self._draw(frames[self._timepoints[index]], frames)
        self._start_load()                       # the step made while this one was reading, if any

    # ── drawing ─────────────────────────────────────────────────────────────────────────────────────────────

    def _draw(self, frame: EditorFrame, around: dict[str, EditorFrame] | None = None) -> None:
        """Draw *frame* as the middle frame and the neighbours found in *around* (``{timepoint: frame}``) beside it."""
        self._frame = frame
        self._hover_label = 0
        self._current_caption.setText(f"Editing · {frame.timepoint}")
        for item in self._texts.values():
            self._scene.removeItem(item)
        self._texts = {}
        self._rgba, self._cell_state = None, {}
        mask = frame.mask
        if mask is None:
            self._picture.setPixmap(QPixmap())
            self._outlines.setPixmap(QPixmap())
            self._scene.setSceneRect(QRectF())
            self._readout.setText("")
            self._note.setText(NO_LABELS)
            self._show_neighbours(around or {})
            self.frameShown.emit(frame.timepoint)
            return
        height, width = mask.shape
        self._scene.setSceneRect(QRectF(0, 0, width, height))
        if frame.grey is not None and frame.grey.shape == mask.shape:
            grey = np.ascontiguousarray(frame.grey)
            self._picture.setPixmap(QPixmap.fromImage(QImage(grey.data, width, height, width, QImage.Format_Grayscale8).copy()))
        else:
            self._picture.setPixmap(QPixmap())
        self._cell_state = editor_compute.cell_states(mask, self.fov, frame.timepoint, self._link_states, self._bounds)
        self._rgba = editor_compute.outline_rgba(mask, self._cell_state, link_ink)
        rgba = np.ascontiguousarray(self._rgba)
        self._outlines.setPixmap(QPixmap.fromImage(QImage(rgba.data, width, height, 4 * width, QImage.Format_RGBA8888).copy()))
        self._write_ids(mask)
        notes = []
        if frame.grey is None:
            notes.append(NO_IMAGES)
        if len(self._cell_state) > MAX_ID_LABELS:
            notes.append(f"{len(self._cell_state)} cells: only the first {MAX_ID_LABELS} are numbered.")
        if self._tools.mask_reason:
            notes.append(self._tools.mask_reason)
        self._note.setText(" ".join(notes))
        self._readout.setText(f"{len(self._cell_state)} cells in this frame. Hover a cell to read its state.")
        self._show_neighbours(around or {})
        if self._canvas.fitted:
            self._canvas.fit()
        self._follow_strip()
        self.frameShown.emit(frame.timepoint)

    # ── the strip: the frames beside the one being edited ───────────────────────────────────────────────────

    def pane(self, side: str) -> NeighbourPane:
        """The neighbouring pane on *side* (``strip_compute.PREVIOUS`` or ``NEXT``)."""
        return self._panes[side]

    def frame_known(self, timepoint: str) -> EditorFrame | None:
        """A frame already read for this field (the one on show and its neighbours), or ``None``."""
        return self._frames.get(timepoint)

    def neighbour_timepoints(self) -> tuple[str | None, str | None]:
        """The timepoints of the previous and next panes, from the middle frame's position (``None``: no such frame)."""
        return strip_compute.neighbours(self._timepoints, self._pos)

    def focus_label(self) -> int:
        """The cell the strip is reading: the tools' picked cell on this frame, else the one under the pointer (``0``: none)."""
        return self._tools.selected_label() or self._hover_label

    def _show_neighbours(self, around: dict[str, EditorFrame]) -> None:
        for side, tp in zip(strip_compute.SIDES, self.neighbour_timepoints()):
            pane = self._panes[side]
            frame = None if tp is None else around.get(tp)
            if tp is None:
                pane.show_blank(strip_compute.BLANKS[side])
            elif frame is None or frame.mask is None:
                pane.show_blank(strip_compute.NO_MASK, tp)
            else:
                state = editor_compute.cell_states(frame.mask, self.fov, tp, self._link_states, self._bounds)
                pane.show_frame(frame, state, ())
        self._update_strip()

    def _update_strip(self) -> None:
        """Outline the cell being read in the middle frame and its parent and daughters in the neighbours, from the field's
        effective links; every other cell of a neighbour is dimmed."""
        label, tp = self.focus_label(), self.shown_timepoint()
        mask = self.mask()
        if tp is None or self.fov is None:
            return
        before, after = self.neighbour_timepoints()
        found = strip_compute.highlights(self._links, self.fov, tp, label, before, after)
        for side, pane in self._panes.items():
            pane.set_shown(found.for_side(side))
        if mask is not None and label and (mask == label).any():
            edge = editor_compute.boundary(np.where(mask == label, mask, 0))
            out = np.zeros((*mask.shape, 4), dtype=np.uint8)
            out[edge, :3] = editor_compute._rgb(theme.Colors.accent)
            out[edge, 3] = 255
            self._focus_item.setPixmap(QPixmap.fromImage(
                QImage(np.ascontiguousarray(out).data, mask.shape[1], mask.shape[0], 4 * mask.shape[1], QImage.Format_RGBA8888).copy()))
        else:
            self._focus_item.setPixmap(QPixmap())

    def selection_changed(self) -> None:
        """The tools picked or dropped a cell: the strip reads it."""
        self._update_strip()

    def _follow_strip(self) -> None:
        for pane in self._panes.values():
            pane.follow(self._canvas, self._canvas.fitted)

    def _write_ids(self, mask: np.ndarray) -> None:
        font = QFont(self.font())
        for label, (row, col) in list(editor_compute.label_centres(mask).items())[:MAX_ID_LABELS]:
            item = QGraphicsSimpleTextItem(str(label))
            item.setFont(font)
            item.setBrush(QColor(link_ink(self._cell_state.get(label, states.NEITHER))))
            item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
            box = item.boundingRect()
            item.setTransform(QTransform.fromTranslate(-box.width() / 2.0, -box.height() / 2.0))
            item.setPos(QPointF(col + 0.5, row + 0.5))
            self._scene.addItem(item)
            self._texts[label] = item

    def _on_hover(self, row: int, col: int) -> None:
        mask = self.mask()
        if mask is None or row < 0 or col < 0 or row >= mask.shape[0] or col >= mask.shape[1]:
            return
        label = int(mask[row, col])
        if label != self._hover_label:
            self._hover_label = label
            self._update_strip()
        if label == 0:
            self._readout.setText(f"{len(self._cell_state)} cells in this frame. Hover a cell to read its state.")
            return
        state = self._cell_state.get(label, states.NEITHER)
        self._readout.setText(f"Cell {label} · {states.WORDS[state]}. {states.MEANINGS[state]}")

    def keyPressEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if self._tools.key(event):
            event.accept()
            return
        if event.key() in (Qt.Key_Left, Qt.Key_Right):
            self.step(-1 if event.key() == Qt.Key_Left else 1)
            event.accept()
            return
        super().keyPressEvent(event)


# ── opening it ──────────────────────────────────────────────────────────────────────────────────────────────


def open_editor(ctx, well: str, fov: str, timepoint: str | None = None) -> TrackEditor | None:
    """Open the editor on field *fov* of *well* (at *timepoint*, else its first frame), or say why it cannot be opened.

    One window serves the application: a second call points it at another field. In phone layout nothing opens and the
    status line gives the reason (:data:`_viewer_phone.EDITING_NEEDS_DESK`); the layout is read there and nowhere here.
    """
    reason = _viewer_phone.editing_reason()
    if reason is not None:
        ctx.notify.set_status(reason)
        return None
    editor = ctx.widgets.get_or_none(WINDOW_KEY)
    if editor is None or not shiboken6.isValid(editor):
        editor = TrackEditor(ctx.window, ctx)
        ctx.widgets.register(WINDOW_KEY, editor)
    editor.set_field(well, fov, timepoint)
    editor.show()
    editor.raise_()
    editor.activateWindow()
    return editor


def add_entry(ctx, viewer) -> QWidget:
    """Put the editor's entry in the track viewer's action row and show the row. The button opens the editor on the field
    and frame the viewer shows; in phone layout it is disabled with the reason as its tooltip (decision D12)."""
    button = buttons.default(ENTRY_TEXT, viewer.edit_row)
    viewer.edit_row.layout().addWidget(button)
    viewer.edit_row.show()

    def apply() -> None:
        reason = _viewer_phone.editing_reason()
        button.setEnabled(reason is None)
        button.setToolTip(reason or ENTRY_TIP)

    def pressed() -> None:
        focused, cell = viewer.focused_track(), viewer.current_cell()
        if focused is None:
            return
        if cell is None:                                  # a gap has no cell: the field the track is in, from its first frame
            target = pick_target(ctx)
            if target is None:
                ctx.notify.set_status("There are no tracks to correct in the selected wells.")
                return
            open_editor(ctx, target.well, target.fov)
            return
        open_editor(ctx, focused[0], cell[0], cell[1])

    button.clicked.connect(pressed)
    _viewer_phone.follow(button, lambda _on: apply())
    apply()
    ctx.widgets.register(ENTRY_KEY, button)
    return button
