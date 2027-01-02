"""The Tracking page's Cells view: one field, one frame at a time, every cell outlined in the ink of its link state.

**The tools** (Draw, Redraw, Erase cell, Merge, Link, Cut, Remove from tracks, Swap parents, Undo, Redo) are
:class:`~review.features.tracking.editor_tools_view.EditorTools`, built in the tool row and given the canvas's clicks and keys; this
module is the picture, the stepping and the frame reads. It is not a window: it is the body of the page's **Cells** view
(``_cells_view`` puts it in the page's stack and keeps it on the page's focus), one per application, registered as
``_tr_editor``. *Correct tracks in All-Well…* (:func:`open_editor`, which ``tab_view`` hands to ``RoundTrip`` as its
``editor_opener``) and the entry :func:`add_entry` puts in the track viewer's action row open the Cells view with editing on.

**Looking and editing.** The Cells view opens with editing off (:meth:`TrackEditor.set_editing`): the tool row, Undo, Redo, the
save chip and the auto-advance switch are hidden, the tools' keys arm nothing, and a click on a cell pins it and emits
``cellChosen``, which the page turns into a focus on the track that holds the cell. The toolbar's **Edit** switch turns editing on,
and leaving the Cells view turns it off again, dropping whatever was half done.

**Why a ``QGraphicsView`` and not the viewer's painting.** :class:`viewer_view.TrackViewer` paints a fixed square window
around *one* cell into a ``QImage`` shown by a ``QLabel``: it outlines only that cell (``viewer_view._paint``), cuts the
image to the cell's window, and has no coordinate system a mouse could be asked about. The editor shows the *whole field*,
outlines *every* cell, zooms, and in the next rows must turn a click into a pixel of the label image (the polygon's
vertices are full-frame pixel coordinates, ``review.domain.mask_edits``) and pick the cell under it. A ``QGraphicsView``
gives that for free (``mapToScene`` is the pixel under the pointer at any zoom) and keeps the picture, the outlines and the
ids as separate scene items, so a tool can later add a rubber-band polygon above them without repainting a ``QImage``. What
is shared with the viewer is what must agree with it, not the painting: the inks (``viewer_view.link_ink`` through
``LINK_INKS``), the words for each state (``link_state_compute``).

**What it draws.** The raw frame in grey (the channel the page has chosen, else the first the dataset has; the frame is
read in the same worker as the mask, never on the GUI thread), over it one image of outline pixels (``editor_compute``),
and each cell's label as text at its centre in the cell's own ink, so a colour is never the only signal. A cell with no row
in the links is outlined as a cell with no parent and no daughter (``editor_compute.unlinked_state``). Hovering a cell reads
it in the cell inspector beside the strip, and clicking it with no tool armed pins it there until Esc or a click on empty space
(row U77, ``EditorTools._pin``), whose frame summary is also the key to the colors (row U47). Where the raw frames are not on this machine the outlines are drawn on an
empty field and a note says so.

**Every frame of the field is a step, a gap included** (row U62). The frame list is the record's frames for the field with its
interior gaps put back (``editor_compute.field_timepoints``): a frame whose segmentation failed is a step of its own, drawn in
whichever pane shows it as a labelled blank, ``No segmentation at 03h00m`` (``strip_compute.no_mask_words``), and marked on the
lineage band, so stepping from 02h30m never lands on 03h30m as if the two were one frame apart.

**The notice** over the middle frame (rows U45, U67, U69: ``widgets.notice.Notice`` held to two lines) says what the armed tool
wants next and every question waiting for an answer (a Merge, a Swap, a Link that would break a link), with the notice's one
*Confirm* (Enter) and the words "Esc cancels"; with nothing armed it says what to do next (:data:`IDLE_HINT`). It always shows,
so the pictures never move when a tool is armed. It is in the information tone, the attention tone while a question waits; a
sentence longer than its two lines is cut short and given whole as its tooltip. What already happened (an edit saved, refused or
failed) is a toast (:meth:`TrackEditor.report`).

**Keys** reach the editor wherever the focus is in its window (``editor_keys_view``, row U55), and Esc never closes it (row U53).

**Where the masks come from.** One call, ``controller.frame_mask``: the original label image with the frame's saved mask
operations applied, until the effective-mask function (row E3) replaces its body.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
import pandas as pd
import shiboken6
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import (
    QApplication, QGraphicsItem, QGraphicsPixmapItem, QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView, QHBoxLayout, QLabel,
    QVBoxLayout, QWidget,
)

from core.worker_bridge import run_off_thread
from domain.image_identity import normalize_fov
from review.data import track_join
from review.core.z_bar_view import build_bar, sync_measured_entry
from review.domain.z_view import NO_MEASURED_IMAGE
from review.features.tracking.z_note_compute import TRACKING_Z, TrackZ, follow_z_view, measured_z_note, track_z
from ui.dash_mask import look_only_dash_mask
from review.data.cell_crop import normalise
from review.features.tracking import _frame_masks, _viewer_phone, editor_compute, editor_lineage_compute, overlay_compute, strip_compute
from review.features.tracking import editor_items_view as items
from review.features.tracking import editor_tools_compute as tc
from review.features.tracking import controller as trc
from review.features.tracking._roundtrip_controller import pick_target
from review.features.tracking.editor_strip_view import NeighbourPane
from review.features.tracking.editor_tools_view import EditorTools
from review.features.tracking import link_state_compute as states
from review.features.tracking.editor_layout_view import (
    EditorBody,
    InspectorColumn,
    MiddleFrame,
    StripBox,
    equal_frames_chosen,
    set_equal_frames_chosen,
)
from review.features.tracking.editor_frame_bar_view import FrameBar
from review.features.tracking.editor_header_view import EditorHeader
from review.features.tracking.editor_inspector_view import attach_inspector
from review.features.tracking.editor_legend_view import EditorLegend
from review.features.tracking import editor_keys_view
from review.features.tracking.editor_keys_view import EditorKeys
from review.features.tracking.editor_lineage_view import LineageBand
from review.features.tracking import editor_header_compute as hc
from review.features.tracking.viewer_view import link_ink, popup_channels
from ui import buttons, theme
from widgets import notice as notices
from widgets.toast import Toast
from widgets.elided_label import ElidedLabel

log = logging.getLogger(__name__)


def _pixel(rgba: np.ndarray | None, row: int, col: int) -> tuple[str, int] | None:
    """``(#RRGGBB, alpha)`` of the pixel ``(row, col)`` of an RGBA image, or ``None`` outside it or where it is transparent."""
    if rgba is None or not (0 <= row < rgba.shape[0] and 0 <= col < rgba.shape[1]) or rgba[row, col, 3] == 0:
        return None
    r, g, b = (int(v) for v in rgba[row, col, :3])
    return f"#{r:02X}{g:02X}{b:02X}", int(rgba[row, col, 3])


def _pixmap(rgba: np.ndarray) -> QPixmap:
    rgba = np.ascontiguousarray(rgba)
    height, width = rgba.shape[:2]
    return QPixmap.fromImage(QImage(rgba.data, width, height, 4 * width, QImage.Format_RGBA8888).copy())

#: The room between the window's edge and the toolbar, the strip, the band and the bar: one gutter for all of them (row U49).
OUTER_GUTTER = theme.Spacing.lg
#: The widget names a test or another module finds the editor's parts by.
WINDOW_KEY = "_tr_editor"
TOOL_ROW_NAME = "TrackEditorToolRow"
NOTICE_NAME = "TrackEditorNotice"
MIDDLE_BLANK_NAME = "TrackEditorMiddleBlank"
#: The notice's lines: always this tall, whatever it says (row U45).
NOTICE_LINES = 2
#: What the notice says with no tool armed and nothing waiting (row U69): what the editor offers next. With no tool armed a
#: click on a picture does nothing and a drag pans it; hovering a cell reads it in the cell inspector, and the toolbar's tools
#: edit.
IDLE_HINT = "Hover a cell to read it, click it to pin it, or pick a tool to edit."
#: The notice while a cell is pinned with no tool armed (row U77): which cell, and how to let it go.
PINNED_HINT = "Cell {label} is pinned. Esc or a click on empty space lets it go."
#: The middle frame's caption word while editing, and with editing off.
EDITING_CAPTION, SHOWN_CAPTION = "Editing", "This frame"
#: The notice with editing off: what a click does, and where editing is.
VIEW_HINT = "Click a cell to follow its track on every view of the page. Turn on Edit to correct the field."
#: The notice with editing off while a cell is pinned.
VIEW_PINNED_HINT = "Cell {label} is selected and its track is followed. Esc or a click on empty space lets it go."
Z_BAR_KEY = "_tr_editor_z_bar"
ENTRY_KEY = "_tr_viewer_edit_btn"
ENTRY_TEXT = "Correct this track…"
ENTRY_TIP = "Open this track's field in the Cells view with editing on, at this frame"

#: The most cell labels written on the picture; a frame with more is drawn outlined, and the note says so.
MAX_ID_LABELS = 2000
#: The picture's grey range: these percentiles of the finite pixels of the frame.
GREY_PERCENTILES = (1.0, 99.9)
#: The z of the outline of the cell the strip is reading, above the picture and the outlines, below the tools' own.
_Z_FOCUS = 19.0
#: One wheel notch zooms by this factor.
ZOOM_STEP = 1.25
#: The keys of the display modes (none is a tool's key, Undo's or Redo's): hold ``PEEK_KEY`` to lay the previous frame's
#: outlines over the middle frame, press ``COLOUR_KEY`` to colour the outlines by track and back, press ``LAYOUT_KEY`` to show the
#: three frames one size and back.
PEEK_KEY, COLOUR_KEY, LAYOUT_KEY = Qt.Key_P, Qt.Key_T, Qt.Key_V
#: The z of the onion skin and of the lost cells' ghosts: above the picture and the outlines, below the focus outline.
_Z_ONION, _Z_GHOST, _Z_GHOST_HIT = 17.0, 18.0, 18.5
#: Object name of the rubber band drawn over the window.
RUBBER_NAME = "TrackEditorRubberBand"
GHOST_MARK = "?"

NO_LABELS = "This frame has no label image on this machine, so there is nothing to outline."
NO_IMAGES = "The raw images are not on this machine: the cells are outlined on an empty field."


@dataclass(frozen=True)
class EditorFrame:
    """One frame as the worker read it: the label image (``None`` when it is not on this machine) and the raw frame as 8-bit
    grey (``None`` likewise)."""

    timepoint: str
    mask: np.ndarray | None
    grey: np.ndarray | None
    #: The ``ZYX`` label stack under a projection, which each cell's own footprint is outlined from; ``None`` for a plane and for
    #: a run of one image per field.
    footprints: np.ndarray | None = None


def read_frame(ctx, cache: dict, well: str, fov: str, timepoint: str, channel: str, z: TrackZ = TRACKING_Z) -> EditorFrame:
    """Read one field-frame: its label image and its frame in *channel* scaled to 8-bit grey, as *z* shows them: the run's
    measured image for a run of one image per field (its effective label image), the plane or the projection the Z bar names
    for a whole-volume run (``_frame_masks.shown_mask`` and ``frame_image``)."""
    footprints = None
    if z.volume:
        shown = _frame_masks.shown_mask(ctx, cache, well, fov, timepoint, z)
        mask, footprints = (None, None) if shown is None else (shown.labels, shown.footprints)
    else:
        mask = trc.frame_mask(ctx, well, fov, timepoint, cache=cache)
    grey = None
    image = _frame_masks.frame_image(ctx, cache, well, channel, timepoint, fov, z) if channel else None
    if image is not None:
        image = np.asarray(image, dtype=np.float32)
        finite = image[np.isfinite(image)]
        if finite.size:
            lo, hi = np.percentile(finite, GREY_PERCENTILES)
            grey = (normalise(image, (lo, hi)) * 255.0).astype(np.uint8)
    return EditorFrame(timepoint, mask, grey, footprints)


class _Canvas(QGraphicsView):
    """The picture: wheel zoom about the pointer, and the pixel under the pointer reported as it moves."""

    hovered = Signal(int, int)               # row, column of the label image under the pointer (-1, -1 outside it)
    viewChanged = Signal()                   # the zoom, the pan or the size changed: the neighbouring panes follow
    moved = Signal(QPoint)                   # the pointer moved over the viewport (its position in the viewport)
    peek = Signal(bool)                      # PEEK_KEY went down (True) or up (False)
    colourToggled = Signal()                 # COLOUR_KEY was pressed
    layoutToggled = Signal()                 # LAYOUT_KEY was pressed
    PEEK, COLOUR, LAYOUT = PEEK_KEY, COLOUR_KEY, LAYOUT_KEY   # the display keys, for the window's key filter

    def __init__(self, scene: QGraphicsScene, parent=None) -> None:
        super().__init__(scene, parent)
        self.handler = None                  # the editor's tools (editor_tools_view.EditorTools), which take the clicks and keys
        self._down: QPoint | None = None     # where the left button went down, until it is released
        self._last: QPoint | None = None     # the pointer's last position while panning
        self._panning = False
        self.setMouseTracking(True)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(QColor(theme.Colors.canvas))     # the ground the picture is shown on, not a button's fill
        self.setFrameShape(QGraphicsView.NoFrame)
        self.setFocusPolicy(Qt.StrongFocus)
        self.fitted = True
        for bar in (self.horizontalScrollBar(), self.verticalScrollBar()):
            bar.valueChanged.connect(lambda _v: self.viewChanged.emit())
        # The labelled blank of a frame with no label image (row U62), over the empty picture.
        self.blank = QLabel("", self)
        self.blank.setObjectName(MIDDLE_BLANK_NAME)
        self.blank.setAlignment(Qt.AlignCenter)
        self.blank.setWordWrap(True)
        self.blank.setProperty("textRole", "help")
        self.blank.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.blank.hide()

    def show_blank(self, text: str) -> None:
        """Say *text* where the picture would be (``""``: the picture, no words)."""
        self.blank.setText(text)
        self.blank.setVisible(bool(text))

    def fit(self) -> None:
        self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)
        self.fitted = True
        self.viewChanged.emit()

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        self.blank.setGeometry(self.rect())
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

    def drag_threshold(self) -> int:
        """How far (pixels, in a straight line) the pointer must travel with the left button down before it is a pan and not
        a click: the platform's own ``startDragDistance`` (10 px on the common desktops), the distance the person's other
        applications already use to tell the two apart. A hand's wobble in a click is a few pixels, so a click stays a click
        (a Draw vertex lands where the button went down), and a deliberate drag is past it within a hand's width."""
        return QApplication.startDragDistance()

    def panning(self) -> bool:
        return self._panning

    def _pan(self, delta: QPoint) -> None:
        """Move the picture with the pointer: the scroll bars go the opposite way by the pointer's travel."""
        bar_x, bar_y = self.horizontalScrollBar(), self.verticalScrollBar()
        bar_x.setValue(bar_x.value() - delta.x())
        bar_y.setValue(bar_y.value() - delta.y())

    def mousePressEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if event.button() == Qt.LeftButton:
            # What the press means is decided on release: a drag pans, a click goes to the tools at the point it went down.
            self._down = self._last = event.position().toPoint()
            self._panning = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if event.button() == Qt.LeftButton and self._down is not None:
            down, panned = self._down, self._panning
            self._down = self._last = None
            self._panning = False
            self.unsetCursor()
            if not panned and self.handler is not None:
                self.handler.press(self.mapToScene(down), down)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 — Qt naming
        self._down = self._last = None
        if self.handler is not None and event.button() == Qt.LeftButton:
            if self.handler.double_click(self.mapToScene(event.position().toPoint())):
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if not editor_keys_view.modifiers_of(event) and event.key() in (PEEK_KEY, COLOUR_KEY, LAYOUT_KEY):
            if not event.isAutoRepeat():
                if event.key() == PEEK_KEY:
                    self.peek.emit(True)
                elif event.key() == LAYOUT_KEY:
                    self.layoutToggled.emit()
                else:
                    self.colourToggled.emit()
            event.accept()
            return
        if self.handler is not None and self.handler.key(event):
            event.accept()
            return
        event.ignore()                       # the window steps frames on the arrows; Esc is the tools' (row U53)

    def keyReleaseEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if event.key() == PEEK_KEY and not event.isAutoRepeat():
            self.peek.emit(False)
            event.accept()
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event) -> None:  # noqa: N802 — Qt naming
        self.peek.emit(False)                # a key held when the window lost focus is never released here
        super().focusOutEvent(event)

    def pixel_at(self, point) -> tuple[int, int]:
        """``(row, column)`` of the scene pixel under the viewport point *point*; ``(-1, -1)`` outside the picture."""
        spot = self.mapToScene(point)
        rect = self.sceneRect()
        if not rect.contains(spot):
            return -1, -1
        return int(spot.y()), int(spot.x())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 — Qt naming
        point = event.position().toPoint()
        if self._down is not None and event.buttons() & Qt.LeftButton:
            if not self._panning:
                moved = point - self._down
                if overlay_compute.is_drag(moved.x(), moved.y(), self.drag_threshold()):
                    self._panning = True
                    self._last = self._down              # the pan counts from where the button went down
                    self.setCursor(Qt.ClosedHandCursor)
            if self._panning:
                self._pan(point - self._last)
                self._last = point
        super().mouseMoveEvent(event)
        self.hovered.emit(*self.pixel_at(point))
        self.moved.emit(point)


class _RubberBand(QWidget):
    """A transparent layer over the whole strip that draws one line, the *Link* tool's rubber band, from the picked cell to
    the pointer. It takes no mouse events, so the panes under it behave as if it were not there."""

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setObjectName(RUBBER_NAME)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self._line: tuple[QPoint, QPoint] | None = None

    def line(self) -> tuple[QPoint, QPoint] | None:
        return self._line

    def set_line(self, line: tuple[QPoint, QPoint] | None) -> None:
        self._line = line
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 — Qt naming
        if self._line is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(QColor(theme.Colors.accent))
        pen.setWidthF(theme.Spacing.xs / 2)
        painter.setPen(pen)
        start, end = self._line
        painter.drawLine(start, end)
        painter.setBrush(QColor(theme.Colors.accent))
        radius = theme.Spacing.xs
        painter.drawEllipse(end, radius, radius)
        painter.end()


class TrackEditor(QWidget):
    """The Cells view of one field of one well (see the module docstring)."""

    frameShown = Signal(str)                  # the timepoint now on show, once its frame has been drawn
    inspectionChanged = Signal()              # the cell being read changed (picked, hovered, focused), the frame was drawn,
    #                                           or a mask edit of the well landed (``controller._land``): its values may have moved
    legendChanged = Signal()                  # what the key to the colors names changed (color mode, peek, ghosts)
    cellChosen = Signal(str, int)             # a person chose cell (timepoint, label) with no tool armed: the page follows it
    editingChanged = Signal(bool)             # editing was turned on or off (set_editing)

    def __init__(self, parent, ctx) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._editing = True                  # the tools are built shown; _build ends by turning editing off
        self._frame_notes: list[str] = []     # what the frame on show lacks, said over the strip
        self._edit_blocked: str | None = None  # why the Edit switch is disabled (phone layout), else None
        self.well: str | None = None
        self.fov: str | None = None
        #: The page's focused cell the view was last brought to (``controller.focused_cell``'s tuple), ``None`` before any.
        #: ``cells_view.sync`` moves the view only when the page's focus is another than this, so a redraw leaves the frame
        #: a person stepped to.
        self.page_cell: tuple | None = None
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
        self._z: TrackZ = TRACKING_Z            # the plane or projection the frames on show were read at (the shared Z view)
        self._hover_label = 0
        self._by_track = False                # outlines coloured by track rather than by link state (per window, not stored)
        self._peek = False                    # PEEK_KEY is held
        self._previous_mask: np.ndarray | None = None
        self._centres: dict[int, tuple[float, float]] = {}
        self._boxes: dict[int, tuple[int, int, int, int]] = {}
        self._ghosts: list[int] = []
        self._ghost_rgba: np.ndarray | None = None
        self._ghost_texts: list[QGraphicsSimpleTextItem] = []
        self._onion_rgba: np.ndarray | None = None
        self._rubber_target: tuple[str, int] | None = None
        self._gaps: set[str] = set()
        self._prompt = ""                     # the notice's words (row U67)
        self._said = ""                       # the last sentence said, in the notice or a toast
        self._last_report: tuple[str, str] | None = None
        self._toast: Toast | None = None
        self._build()

    # ── building ────────────────────────────────────────────────────────────────────────────────────────────

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        # One outer gutter for the toolbar, the strip, the band and the bar (row U49).
        gutter = OUTER_GUTTER
        lay.setContentsMargins(gutter, gutter, gutter, gutter)
        lay.setSpacing(theme.Spacing.xs)
        # The one toolbar row (row U65): the field and the frame, the tools' clusters (editor_tools_view, built into the tool
        # row the header holds), Undo and Redo, and the View menu at the row's end.
        self._header = EditorHeader(self)
        self._header.colorByTrackChanged.connect(self.set_colour_by_track)
        self._header.equalFramesChanged.connect(self.set_equal_frames)
        self._header.editToggled.connect(self.set_editing)
        lay.addWidget(self._header)
        # The tools' clusters (editor_tools_view), built into the tool row the one toolbar holds (row U65).
        self._tool_row = QWidget(self)
        self._tool_row.setObjectName(TOOL_ROW_NAME)
        QHBoxLayout(self._tool_row).setContentsMargins(0, 0, 0, 0)
        self._header.set_tools(self._tool_row)
        # The notice over the middle frame: what the tools want next, and the one Confirm of a question waiting (row U45).
        self._notice = notices.Notice(text="", parent=self, action_text="Confirm")
        self._notice.setObjectName(NOTICE_NAME)
        self._notice.set_line_limit(NOTICE_LINES)
        self._notice.keep_endings(*tc.ANSWER_ENDINGS)     # how to answer a question is never the words cut
        self._notice.set_action_visible(False)
        self._notice.setMessage("", IDLE_HINT)       # it always shows, so the pictures never move (row U69)
        self._note = QLabel("", self)
        self._note.setWordWrap(True)
        self._note.setProperty("textRole", "help")
        self._note.hide()
        lay.addWidget(self._note)
        self._scene = QGraphicsScene(self)
        self._picture = QGraphicsPixmapItem()
        self._outlines = QGraphicsPixmapItem()
        self._scene.addItem(self._picture)
        self._scene.addItem(self._outlines)
        self._edge = items.ImageEdge()
        self._scene.addItem(self._edge)
        self._focus_ring = items.RingItem(theme.Colors.accent, _Z_FOCUS)       # the cell the strip is reading, ringed
        self._scene.addItem(self._focus_ring)
        self._onion_item = QGraphicsPixmapItem()
        self._ghost_item = items.DashedOutline(theme.Colors.warn, _Z_GHOST)    # a lost cell, dashed in screen pixels
        self._ghost_hit = QGraphicsPixmapItem()
        for item, z in ((self._onion_item, _Z_ONION), (self._ghost_hit, _Z_GHOST_HIT)):
            item.setZValue(z)
            self._scene.addItem(item)
        self._scene.addItem(self._ghost_item)
        self._sampled = (self._picture, self._outlines, self._onion_item, self._ghost_hit)   # drawn crisp or smooth by the zoom
        self._canvas = _Canvas(self._scene, self)
        self._canvas.hovered.connect(self._on_hover)
        # The strip: the frame before | the frame being edited (the larger) | the frame after, read-only beside it.
        self._panes = {side: NeighbourPane(side, self) for side in strip_compute.SIDES}
        self._current_caption = ElidedLabel("", self)
        self._current_caption.setProperty("textRole", "help")
        self._middle = MiddleFrame(self._notice, self._current_caption, self._canvas, self)
        # The key to the colors while the inspector is folded: one caption line beside the lineage band's key (row U47).
        self._legend = EditorLegend(self)
        # previous | current | next, each picture the image's own shape, centred in the strip's height.
        self._strip = StripBox(self._panes[strip_compute.PREVIOUS], self._middle, self._panes[strip_compute.NEXT], self)
        self.set_equal_frames(equal_frames_chosen())
        self._inspector = InspectorColumn(self)
        # Every lineage of the field on the slider's time axis (editor_lineage_view): the strip gives up its height.
        self._band = LineageBand(self)
        self._band.cellChosen.connect(self._on_band_cell)
        self._canvas.viewChanged.connect(self._follow_strip)
        self._canvas.viewChanged.connect(self._sample)
        self._canvas.peek.connect(self.set_peek)
        self._canvas.colourToggled.connect(lambda: self.set_colour_by_track(not self._by_track))
        self._canvas.layoutToggled.connect(lambda: self.set_equal_frames(not self._strip.is_equal()))
        self._canvas.moved.connect(lambda point: self._rubber_pointer("current", self._canvas, point))
        for side, pane in self._panes.items():
            pane.view().resized.connect(self._follow_strip)
            pane.view().moved.connect(lambda point, where=side, view=pane.view(): self._rubber_pointer(where, view, point))
            pane.zoomRequested.connect(lambda notches: self._canvas.zoom_by(notches, about_centre=True))
        self._frame_bar = FrameBar(self)
        self._frame_bar.stepRequested.connect(self.step)
        self._frame_bar.positionChosen.connect(self.set_position)
        # The strip's column (strip, band, bar) and the inspector's (the inspector, the jumps under it): editor_layout_view.
        self._z_bar = build_bar(self.ctx, Z_BAR_KEY, self._frame_bar, page=self, margins=(0, 0, 0, theme.Spacing.xs))
        self._frame_bar.set_z_bar(self._z_bar)
        follow_z_view(self.ctx, self, TrackEditor._on_z_view)
        self._body = EditorBody(self._strip, self._inspector, self._band, self._frame_bar, self)
        lay.addWidget(self._body, 1)
        # The band folds from the handle on its top edge (row U65); the body places the handle.
        handle = self._body.band_handle
        handle.set_open(self._band.is_open())
        handle.toggled.connect(self._band.set_open)
        self._band.openChanged.connect(handle.set_open)
        self._band.follow_slider(self._frame_bar.slider)
        self._frame_bar.set_end_room(self._band.end_room())
        self._tools = EditorTools(self)
        for pane in self._panes.values():
            pane.pressed.connect(self._tools.neighbour_press)
        # The cell inspector takes the reserved right column. Open, its frame summary is the key to the colors; folded, the
        # caption line beside the band's key is.
        inspector = attach_inspector(self)
        self._inspector.slot.layout().addWidget(inspector)
        # The inspector folds from the handle on its column's left edge (row U65).
        self._inspector.handle.set_open(inspector.is_open())
        self._inspector.handle.toggled.connect(self._on_inspector_toggle)
        inspector.openChanged.connect(self._inspector.handle.set_open)
        # The key to the outline colors while the inspector is folded: on the band's head line after the band's own key, or in
        # the frame bar's row while the band is folded.
        self._home_legend(self._band.is_open())
        self._band.openChanged.connect(self._home_legend)
        self._legend.setVisible(not inspector.is_open())
        inspector.openChanged.connect(lambda shown: self._legend.setVisible(not shown))
        # The jump row: in the inspector's footer while it is open, at the frame bar's end while it is folded (row U68).
        self._home_jumps(inspector.is_open())
        inspector.openChanged.connect(self._home_jumps)
        self._rubber = _RubberBand(self)
        self._rubber.setGeometry(self.rect())
        self._rubber.raise_()
        self._keys = EditorKeys(self)                 # the editor's keys wherever the focus is in this window (row U55)
        self.inspectionChanged.connect(self._keys.order_soon)
        # The view opens with the keyboard on the picture, not on the first control Tab reaches (a focus ring on Draw read
        # as a tool half armed).
        self._canvas.setFocus(Qt.OtherFocusReason)
        self.set_editing(False)

    def showEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().showEvent(event)
        self._keys.order_soon()

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        self._rubber.setGeometry(self.rect())
        self._rubber.raise_()
        self._rubber_clear()

    # ── the interface tools and tests rely on ───────────────────────────────────────────────────────────────

    @property
    def tool_row(self) -> QWidget:
        """The row the editing tools' buttons are in."""
        return self._tool_row

    def tools(self) -> EditorTools:
        return self._tools

    def set_message(self, text: str) -> None:
        """Say what the armed tool wants next, or the question that waits, in the notice over the middle frame (``""``: the
        armed tool's own hint). What already happened is :meth:`report`'s (row U67)."""
        self._prompt = text
        self._said = text
        self._show_notice()

    def clear_prompt(self) -> None:
        """What was half done was dropped or finished: the notice goes back to the armed tool's own hint."""
        if self._prompt:
            self._prompt = ""
            self._show_notice()

    def report(self, text: str, kind: str = hc.NOTE) -> None:
        """Say what already happened, an edit saved, refused or failed, a jump's find, as a toast at the window's foot (row
        U67), of *kind* (``editor_header_compute``'s ``DONE``, ``REFUSED``, ``FAILED``, ``NOTE``)."""
        self._said = text
        self._last_report = (text, kind)
        if not text:
            return
        if self._toast is not None and shiboken6.isValid(self._toast):
            self._toast.close()
        self._toast = Toast.show_message(self, text, kind=kind, msec=hc.REPORT_MS)

    def message_text(self) -> str:
        """The last sentence the editor said, in the notice or in a toast."""
        return self._said

    def last_report(self) -> tuple[str, str] | None:
        """``(text, kind)`` of the last toast the editor showed, or ``None``."""
        return self._last_report

    def toast(self) -> Toast | None:
        """The toast on show (or last shown), or ``None``."""
        return self._toast if self._toast is not None and shiboken6.isValid(self._toast) else None

    def notice(self) -> notices.Notice:
        """The notice over the middle frame (rows U45, U67)."""
        return self._notice

    def notice_text(self) -> str:
        """What the notice says: the armed tool's step, the question that waits, or :data:`IDLE_HINT` (row U69)."""
        return self._notice.shown_text()

    def notice_waiting(self, waiting: bool) -> None:
        """A question waits for its *Confirm* (``True``) or none does: the notice offers its button and takes its tone."""
        self._notice.set_action_visible(waiting)
        self._show_notice()

    def _show_notice(self) -> None:
        """Put the notice's words and tone (rows U67, U69): a question waiting is the attention tone; an armed tool's step, or
        with nothing armed the idle hint, the information tone. The notice is always shown and always two lines tall, so its
        words never move the pictures."""
        tools = getattr(self, "_tools", None)
        armed = tools is not None and (tools.tool is not None or tools.waiting())
        waiting = armed and tools.waiting()
        severity = notices.ATTENTION if waiting else notices.INFORMATION
        if self._notice.severity() != severity:
            self._notice.setSeverity(severity)
        if not armed:
            self._prompt = ""
        pinned = 0 if armed or tools is None else tools.nav.focus_label()
        if self._editing:
            idle = PINNED_HINT.format(label=pinned) if pinned else IDLE_HINT
        else:
            idle = VIEW_PINNED_HINT.format(label=pinned) if pinned else VIEW_HINT
        self._notice.setMessage("", (self._prompt or tools._prompt()) if armed else idle)

    def merge_sentence(self) -> str:
        """What a Merge waiting for its confirmation does, from the links as they are: the cells it merges, into which, and
        every link it drops (``strip_compute.merge_words``). Said once, in the notice (row U45)."""
        tp, labels = self.shown_timepoint(), self._tools.selected_labels()
        if tp is None or self.fov is None:
            return ""
        before, after = self.neighbour_timepoints()
        found = strip_compute.highlights_of(self._links, self.fov, tp, labels, before, after)
        return strip_compute.merge_words(found, labels)

    def gaps(self) -> set[str]:
        """The field's frames whose segmentation is missing (interior gaps the record lists)."""
        return set(self._gaps)

    def middle_blank_text(self) -> str | None:
        """The words over the middle frame when it shows a labelled blank, else ``None``."""
        return self._canvas.blank.text() if self._canvas.blank.isVisibleTo(self) else None

    def inspector_slot(self) -> QWidget:
        """The widget the cell inspector is added to (its ``layout()`` takes any widget). The right-hand column, 280 px wide
        with its fold handle on its left edge, is shown while the slot holds something; with nothing in it it is hidden."""
        return self._inspector.slot

    def strip(self) -> StripBox:
        return self._strip

    def middle_frame(self) -> MiddleFrame:
        """The frame being edited: the notice, its caption and the canvas, one under another."""
        return self._middle

    def legend(self) -> EditorLegend:
        """The key to the outline colors as one caption line, shown while the cell inspector is folded (row U47)."""
        return self._legend

    def _home_legend(self, band_open: bool) -> None:
        """The caption-line key's place: the band's head line while the band is open, else the frame bar's row."""
        if band_open:
            self._frame_bar.set_trailing(None)
            self._band.mount_in_head(self._legend)
        else:
            self._band.mount_in_head(None)
            self._frame_bar.set_trailing(self._legend)
        self._legend.setVisible(self.legend_wanted())

    def _home_jumps(self, inspector_open: bool) -> None:
        """The jump row's place (row U68): the inspector's footer while the inspector is open, the frame bar's line while it
        is folded, so the jumps are always on show."""
        inspector, bar = self.cell_inspector, self._frame_bar
        if inspector_open:
            bar.set_jumps_inline(False)
            inspector.set_footer_row(bar.jump_row)
        else:
            inspector.take_footer_row()
            bar.set_jumps_inline(True)

    def legend_wanted(self) -> bool:
        """Whether the caption-line key is meant to show: while the cell inspector is folded (its summary keys the colors)."""
        inspector = getattr(self, "cell_inspector", None)
        return inspector is None or not inspector.is_open()

    def _sync_legend(self) -> None:
        """The color mode, the peek or the ghosts changed: the caption line and the inspector's key follow."""
        self._legend.set_mode(self._by_track, self._peek, bool(self._ghosts))
        self.legendChanged.emit()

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
        return None if item is None else item.ink()

    def note_text(self) -> str:
        return self._note.text()

    def heading_text(self) -> str:
        return self._header.heading_text()

    def position_text(self) -> str:
        """The frame bar's readout, ``02h00m · 5 / 12``."""
        return self._frame_bar.readout_text()

    def header(self) -> EditorHeader:
        return self._header

    def frame_bar(self) -> FrameBar:
        return self._frame_bar

    def _set_note(self, text: str) -> None:
        self._note.setText(text)
        self._note.setVisible(bool(text))

    def _on_inspector_toggle(self, shown: bool) -> None:
        """The inspector's fold handle: the inspector folds or opens (its own persisted choice), or, with no inspector in the column,
        the column is shown or hidden."""
        inspector = getattr(self, "cell_inspector", None)
        if inspector is not None:
            inspector.set_open(shown)
        else:
            self._inspector.set_wanted(shown)

    def edits_changed(self, entries) -> None:
        """The tools' history changed (an edit saved, undone or redone, or forgotten): the band marks the cells it names."""
        self._band.set_edited(editor_lineage_compute.edited_cells(entries, self.fov) if self.fov is not None else ())

    def lineage_band(self) -> LineageBand:
        return self._band

    def body(self) -> EditorBody:
        """The strip's column and the inspector's (``editor_layout_view.EditorBody``)."""
        return self._body

    # ── looking and editing ─────────────────────────────────────────────────────────────────────────────────

    def editing(self) -> bool:
        """Whether the tools are offered (the Edit switch is on)."""
        return self._editing

    def set_editing(self, on: bool) -> None:
        """Turn editing on or off. Off, whatever was half done is dropped, no tool is armed, and the tool row, Undo, Redo, the
        save chip and the auto-advance switch are hidden; the jumps, the View menu, the band and the inspector stay, since
        they only look. While the switch is blocked (:meth:`set_edit_blocked`), editing stays off."""
        on = bool(on) and self._edit_blocked is None
        tools = getattr(self, "_tools", None)
        if not on and tools is not None:
            tools.select(None)
            tools.cancel()
            tools.nav.auto_advance_button().setChecked(False)
        self._editing = on
        self._header.set_editing(on)
        self._tool_row.setVisible(on)
        for part in (self._header.undo_button, self._header.redo_button, self._header.save_chip()):
            part.setVisible(on)
        if tools is not None:
            tools.nav.auto_advance_button().setVisible(on)
        timepoint = self.shown_timepoint()
        if timepoint is not None:
            self._current_caption.setText(self._caption(timepoint))
        self._show_frame_notes()
        self._show_notice()
        self.editingChanged.emit(on)

    def _caption(self, timepoint: str) -> str:
        """The middle frame's caption: the frame being edited, or with editing off the frame on show."""
        return f"{EDITING_CAPTION if self._editing else SHOWN_CAPTION} · {timepoint}"

    def _show_frame_notes(self) -> None:
        """The note over the strip: what the frame on show lacks (its images, room for every label) and, while editing, why
        the mask tools are off."""
        notes = list(self._frame_notes)
        tools = getattr(self, "_tools", None)
        if self._editing and tools is not None and tools.mask_reason:
            notes.append(tools.mask_reason)
        self._set_note(" ".join(notes))

    def set_bare(self, on: bool) -> None:
        """The middle frame alone with the header and the frame bar around it (a phone: ``True``), or the whole editor.
        Bare, the body lays the header out itself (``EditorBody.set_header``), so a phone held sideways puts the frame at
        its full height beside the header and the bar; the header's frame chip goes, since the frame bar names the frame."""
        on = bool(on)
        lay = self.layout()
        if on and self._body.header() is None:
            lay.removeWidget(self._header)
            self._body.set_header(self._header)
        elif not on and self._body.header() is not None:
            self._body.set_header(None)
            self._header.setParent(self)
            lay.insertWidget(0, self._header)
            self._header.show()
        self._body.set_middle_only(on)
        self._header.frame_chip().setVisible(not on)

    def set_edit_blocked(self, reason: str | None) -> None:
        """Offer the Edit switch, or disable it with *reason* (phone layout); a block turns editing off."""
        self._edit_blocked = reason
        if reason is not None and self._editing:
            self.set_editing(False)
        self._header.set_edit_blocked(reason)

    def chosen(self, timepoint: str, label: int) -> None:
        """A person chose cell *label* of *timepoint* with no tool armed (a click on it, or on its row of the lineage band)."""
        self.cellChosen.emit(timepoint, int(label))

    def follow(self, well: str, fov: str, timepoint: str | None, label: int | None) -> None:
        """Show cell *label* of field *fov* of *well* at *timepoint*, pinned: the page's focus moved (a click on a figure, a
        row of the Table, the track viewer's scrubber). Opens the field only when it is not the one on show, so the frames
        already read and what a person was doing stay; nothing is emitted back."""
        if self.well != well or self.fov is None or normalize_fov(self.fov) != normalize_fov(fov):
            self.set_field(well, fov, timepoint)
        if timepoint is None or timepoint not in self._timepoints:
            return
        nav = self._tools.nav
        if label:
            if timepoint == self.shown_timepoint():
                if self.focus_label() == int(label):
                    return                        # already pinned there: the echo of this view's own click
                nav.pin(timepoint, int(label))
                self._show_notice()
            else:
                nav.arrival = (timepoint, int(label), "")
                self.set_position(self._timepoints.index(timepoint))
        elif timepoint != self.current_timepoint():
            self.set_position(self._timepoints.index(timepoint))

    def _on_band_cell(self, timepoint: str, label: int) -> None:
        """A click on a branch of the lineage band: that frame, with that cell the focus, as a jump lands on one. No tool acts
        on it, Link included."""
        if self._tools.nav.go_to(timepoint, label, f"Cell {label} at {timepoint}, from the lineages.") and self._tools.tool is None:
            self.chosen(timepoint, label)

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
        chosen = self.ctx.state.feature_slice("tracking").channel or ""
        self._channel = chosen if chosen in channels else (channels[0] if channels else "")
        self._header.set_heading(f"{well} · field {self.fov}")
        self._tools.field_changed()
        self._frame_bar.set_position(-1, len(self._timepoints))
        self._frame = None
        self._frame_notes = [] if self._timepoints else ["The tracking record lists no frames for this field."]
        self._show_frame_notes()
        start = self._timepoints.index(timepoint) if timepoint in self._timepoints else 0
        self._pos = -1
        self.set_position(start if self._timepoints else -1)

    def set_channel(self, chosen: str) -> None:
        """Draw the picture in channel *chosen* (the page's Channel; another that the dataset lacks means its first): the
        frames already read are dropped and the frame on show is read again."""
        channels = popup_channels(self.ctx)
        channel = chosen if chosen in channels else (channels[0] if channels else "")
        if channel == self._channel:
            return
        self._channel = channel
        if self.well is None or self.fov is None or self._pos < 0:
            return
        self._request += 1
        self._frames = {}
        self._wanted = self._pos
        self._start_load()

    def dataset_changed(self) -> None:
        """The dataset under the view was replaced: drop the field, the half-drawn shape, the undo history and any frame
        still being read, none of which belong to the new dataset, and turn editing off. The page opens a field of the new
        dataset when the Cells view is next shown (``_cells_view``)."""
        self._request += 1
        self._tools.discard()
        self.well = self.fov = None
        self.page_cell = None
        self._cache, self._frames = {}, {}
        self._links = pd.DataFrame()
        self._frame = None
        self._timepoints = []
        self._pos = -1
        self._wanted = None
        self.set_editing(False)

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
        self._gaps = editor_compute.interior_gaps(tracks.record, raw)
        self._band.set_links((well, raw), links, self._timepoints, self._bounds,
                             editor_lineage_compute.fates_of(tracks.table, raw))
        self._band.set_gaps([i for i, t in enumerate(self._timepoints) if t in self._gaps])

    def refresh(self) -> None:
        """Read the field's links and the frame on show again: a correction was saved."""
        if self.well is None or self.fov is None:
            return
        self._request += 1
        shown, was = self.current_timepoint(), self._pos
        self._read_links(self.well, self.fov)
        self._cache, self._frames = {}, {}
        self._tools.refresh_availability()
        self._frame = None
        self._pos = -1
        if shown in self._timepoints:
            index = self._timepoints.index(shown)
        else:                                              # the frame on show is gone: the one now at its place, else the last
            index = max(0, min(was, len(self._timepoints) - 1)) if self._timepoints else -1
        self.set_position(index)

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

    def _z_note(self) -> str:
        """Which image of a stack the frame on show is, in the viewers' Z words (empty for a 2-D dataset or no field)."""
        timepoint = self.current_timepoint()
        if self.well is None or self.fov is None or timepoint is None:
            return ""
        return measured_z_note(self.ctx, self.well, self.fov, timepoint, self._channel, self._z)

    # ── the plane on show (the shared Z view) ───────────────────────────────────────────────────────────────

    def z(self) -> TrackZ:
        """The plane or projection the frames are read at now (``TRACKING_Z`` for a run of one image per field)."""
        return self._z

    def z_bar(self):
        """The editor's Z bar (``review.core.z_bar_view.ZBar``), hidden for a run of one image per field."""
        return self._z_bar

    def projection(self) -> bool:
        """Whether a projection is on show: its outlines are footprints, drawn dashed, and the mask tools are off."""
        return self._z.projection

    def _sync_z(self) -> bool:
        """Read the shared Z view (GUI thread) and show it on the Z bar; ``True`` when the frames already read are for another
        plane (they are dropped, and the mask tools are judged again: a projection is look-only)."""
        z = track_z(self.ctx)
        volume = z.volume
        self._z_bar.sync(stacks=volume, depth=z.depth, numbers=z.numbers, total=z.total)
        sync_measured_entry(self._z_bar, None, reason=NO_MEASURED_IMAGE if volume else "", hidden=True)
        changed = (z.view, z.plane, z.volume) != (self._z.view, self._z.plane, self._z.volume)
        self._z = z
        if changed:
            self._frames = {}
            self._tools.refresh_availability()
        return changed

    def _on_z_view(self, _view=None) -> None:
        """The shared Z view changed (this bar, the film's or the Image Browser's): read the frame on show at the new plane."""
        if self.well is None or self.fov is None or not self.isVisible() or not self._sync_z():
            return
        self._request += 1
        self._wanted = self._pos
        self._start_load()               # a read already running lands first and then starts this one

    def _update_scrub(self) -> None:
        count = len(self._timepoints)
        self._frame_bar.set_position(self._pos, count, self.current_timepoint())
        self._header.set_frame(self.current_timepoint(), self._pos, count, self._z_note())
        self._band.set_position(self._pos)

    def _start_load(self) -> None:
        """Read the wanted frame off the GUI thread, one read at a time: a step made while one is running is read when it
        lands (only the last wanted frame is, so holding the key does not queue a read per press)."""
        if self._in_flight or self._wanted is None or self.well is None or self.fov is None:
            return
        index, self._wanted = self._wanted, None
        self._sync_z()
        z = self._z
        timepoint, request = self._timepoints[index], self._request
        ctx, cache, well, fov, channel = self.ctx, self._cache, self.well, self.fov, self._channel
        around = [t for t in strip_compute.neighbours(self._timepoints, index) if t is not None]
        known = dict(self._frames)

        def job() -> dict[str, EditorFrame]:
            # The frame being edited first (its failure is the window's, as before); a neighbour that cannot be read is a
            # blank pane, said in the log, never a missing middle frame.
            out = {timepoint: known.get(timepoint) or read_frame(ctx, cache, well, fov, timepoint, channel, z)}
            for other in around:
                if other in known:
                    out[other] = known[other]
                    continue
                try:
                    out[other] = read_frame(ctx, cache, well, fov, other, channel, z)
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
        self._current_caption.setText(self._caption(frame.timepoint))
        for item in self._texts.values():
            self._scene.removeItem(item)
        self._texts = {}
        self._rgba, self._cell_state, self._centres, self._boxes = None, {}, {}, {}
        mask = frame.mask
        self._canvas.show_blank("" if mask is not None else
                                strip_compute.no_mask_words(frame.timepoint, frame.timepoint in self._gaps))
        if mask is None:
            self._picture.setPixmap(QPixmap())
            self._outlines.setPixmap(QPixmap())
            self._scene.setSceneRect(QRectF())
            self._edge.set_frame(0, 0)
            self._frame_notes = [] if frame.timepoint in self._gaps else [NO_LABELS]
            self._show_frame_notes()
            self._show_neighbours(around or {})
            self.frameShown.emit(frame.timepoint)
            return
        height, width = mask.shape
        self._scene.setSceneRect(QRectF(0, 0, width, height))
        self._strip.set_aspect(width / height)
        self._edge.set_frame(width, height)
        if frame.grey is not None and frame.grey.shape == mask.shape:
            grey = np.ascontiguousarray(frame.grey)
            self._picture.setPixmap(QPixmap.fromImage(QImage(grey.data, width, height, width, QImage.Format_Grayscale8).copy()))
        else:
            self._picture.setPixmap(QPixmap())
        self._cell_state = editor_compute.cell_states(mask, self.fov, frame.timepoint, self._link_states, self._bounds)
        ink_state, ink_of = self._scheme(mask, frame.timepoint)
        self._rgba = self._outline_image(frame, ink_state, ink_of)
        self._set_outlines()
        self._write_ids(mask, ink_state, ink_of)
        notes = []
        if frame.grey is None:
            notes.append(NO_IMAGES)
        if len(self._cell_state) > MAX_ID_LABELS:
            notes.append(f"{len(self._cell_state)} cells: only the first {MAX_ID_LABELS} are numbered.")
        self._frame_notes = notes
        self._show_frame_notes()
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

    def hover_label(self) -> int:
        """The cell under the pointer on the frame shown (``0``: none)."""
        return self._hover_label

    def focus_label(self) -> int:
        """The cell the strip is reading: the tools' picked cell on this frame, else the one under the pointer (``0``: none)."""
        return self._tools.selected_label() or self._hover_label

    def focus_labels(self) -> list[int]:
        """The cells the strip is reading: both cells a *Swap* has picked, else the one :meth:`focus_label` names."""
        return self._tools.selected_labels() or ([self._hover_label] if self._hover_label else [])

    def _show_neighbours(self, around: dict[str, EditorFrame]) -> None:
        for side, tp in zip(strip_compute.SIDES, self.neighbour_timepoints()):
            pane = self._panes[side]
            frame = None if tp is None else around.get(tp)
            if tp is None:
                pane.show_blank(strip_compute.BLANKS[side])
            elif frame is None or frame.mask is None:
                pane.show_blank(strip_compute.no_mask_words(tp, tp in self._gaps), tp)
            else:
                state, ink_of = self._scheme(frame.mask, tp)
                pane.show_frame(frame, state, (), ink_of)
        before = self.neighbour_timepoints()[0]
        previous = None if before is None else around.get(before)
        self._previous_mask = None if previous is None else previous.mask
        self._show_ghosts()
        self._show_onion()
        self._sync_legend()
        self._update_strip()

    # ── how the outlines are coloured (row U15) ─────────────────────────────────────────────────────────────

    def _scheme(self, mask: np.ndarray, timepoint: str):
        """``({label: state name}, ink function)`` to outline *mask* with: each cell's link state in the link-state inks, or
        its effective track in the theme's categorical palette (``Colors.trace``) when colouring by track."""
        if self._by_track:
            tracks = overlay_compute.track_ids(self._links, self.fov)
            return (overlay_compute.track_states(mask, timepoint, tracks),
                    overlay_compute.ink_function(theme.Colors.trace, theme.Colors.cell_outline))
        return editor_compute.cell_states(mask, self.fov, timepoint, self._link_states, self._bounds), link_ink

    def equal_frames(self) -> bool:
        return self._strip.is_equal()

    def set_equal_frames(self, on: bool) -> None:
        """Show the three frames one size (``True``) or the middle frame large (``False``); the choice is kept for the next
        time the editor opens."""
        on = bool(on)
        self._header.set_equal_frames(on)
        self._strip.set_equal(on)
        set_equal_frames_chosen(on)

    def colour_by_track(self) -> bool:
        return self._by_track

    def set_colour_by_track(self, on: bool) -> None:
        """Outline every cell by its track (``True``) or by its link state (``False``), in all three panes at once."""
        on = bool(on)
        self._header.set_colour_by_track(on)
        if on == self._by_track:
            return
        self._by_track = on
        self._band.set_colour_by_track(on)
        self._sync_legend()
        mask, tp = self.mask(), self.shown_timepoint()
        if mask is not None and tp is not None:
            ink_state, ink_of = self._scheme(mask, tp)
            self._rgba = self._outline_image(self._frame, ink_state, ink_of)
            self._set_outlines()
            for label, item in self._texts.items():
                item.set_ink(ink_of(ink_state.get(label, states.NEITHER)))
        for pane in self._panes.values():
            if pane.mask() is not None and pane.timepoint() is not None:
                state, ink_of = self._scheme(pane.mask(), pane.timepoint())
                pane.set_inks(state, ink_of)

    def _outline_image(self, frame: EditorFrame, ink_state: dict[int, str], ink_of) -> np.ndarray:
        """The outlines of *frame* as an RGBA image: each cell's boundary on a plane or in a run of one image per field, each
        cell's **footprint** dashed under a projection (look-only: ``ui.dash_mask``)."""
        if frame.footprints is None:
            return editor_compute.outline_rgba(frame.mask, ink_state, ink_of)
        height, width = frame.mask.shape
        return editor_compute.footprint_rgba(frame.footprints, ink_state, ink_of, look_only_dash_mask(height, width))

    def _set_outlines(self) -> None:
        rgba = np.ascontiguousarray(self._rgba)
        height, width = rgba.shape[:2]
        self._outlines.setPixmap(QPixmap.fromImage(QImage(rgba.data, width, height, 4 * width, QImage.Format_RGBA8888).copy()))

    # ── cells the links lost (row U13) ──────────────────────────────────────────────────────────────────────

    def ghost_labels(self) -> list[int]:
        """The cells of the previous frame that no cell of this frame names as its predecessor, drawn as dashed ghosts."""
        return list(self._ghosts)

    def ghost_at(self, x: float, y: float) -> int:
        """The ghost under the scene point ``(x, y)`` of this frame: ``0`` when there is none or a real cell is there (a
        ghost never covers a cell, so no tool but *Link* ever meets one)."""
        mask = self.mask()
        if mask is None or tc.cell_at(mask, x, y):
            return 0
        return overlay_compute.ghost_at(self._previous_mask, self._ghosts, x, y)

    def ghost_outline_at(self, row: int, col: int) -> tuple[str, int] | None:
        """``(#RRGGBB, alpha)`` of the ghost outline pixel at ``(row, col)``, or ``None`` where there is none."""
        return _pixel(self._ghost_rgba, row, col)

    def ghost_texts(self) -> dict[int, str]:
        return {label: item.text() for label, item in zip(self._ghosts, self._ghost_texts)}

    def _show_ghosts(self) -> None:
        for item in self._ghost_texts:
            self._scene.removeItem(item)
        self._ghost_texts, self._ghosts, self._ghost_rgba = [], [], None
        self._ghost_item.set_region(None)
        mask, previous, tp = self.mask(), self._previous_mask, self.shown_timepoint()
        if mask is None or previous is None or previous.shape != mask.shape or tp is None or self.fov is None:
            return
        before = self.neighbour_timepoints()[0]
        self._ghosts = overlay_compute.lost_cells(self._links, self.fov, before, tp, previous)
        if not self._ghosts:
            return
        self._ghost_rgba = overlay_compute.lost_outline(previous, self._ghosts, theme.Colors.warn)
        self._ghost_item.set_region(items.region_path(previous, self._ghosts))
        centres, font = editor_compute.label_centres(previous), QFont(self.font())
        for label in self._ghosts:
            row, col = centres.get(label, (None, None))
            if row is None:
                continue
            item = QGraphicsSimpleTextItem(GHOST_MARK)
            item.setFont(font)
            item.setBrush(QColor(theme.Colors.warn))
            item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
            box = item.boundingRect()
            item.setTransform(QTransform.fromTranslate(-box.width() / 2.0, -box.height() / 2.0))
            item.setPos(QPointF(col + 0.5, row + 0.5))
            item.setZValue(_Z_GHOST)
            self._scene.addItem(item)
            self._ghost_texts.append(item)

    # ── hold to peek (row U16) ──────────────────────────────────────────────────────────────────────────────

    def peeking(self) -> bool:
        return self._peek

    def onion_outline_at(self, row: int, col: int) -> tuple[str, int] | None:
        """``(#RRGGBB, alpha)`` of the previous frame's outline laid over this one at ``(row, col)``, or ``None``."""
        return _pixel(self._onion_rgba, row, col)

    def set_peek(self, on: bool) -> None:
        """Lay the previous frame's outlines over the middle frame while *on* (``PEEK_KEY`` is held)."""
        self._peek = bool(on)
        self._sync_legend()
        self._show_onion()

    def _show_onion(self) -> None:
        mask, previous = self.mask(), self._previous_mask
        self._onion_rgba = None
        if self._peek and mask is not None and previous is not None:
            self._onion_rgba = overlay_compute.onion_outline(previous, mask.shape, theme.Colors.peek_outline)
        self._onion_item.setPixmap(QPixmap() if self._onion_rgba is None else _pixmap(self._onion_rgba))

    # ── the Link tool's rubber band (row U14) ───────────────────────────────────────────────────────────────

    def rubber_line(self) -> tuple[QPoint, QPoint] | None:
        """The rubber band in this window's coordinates (the picked cell's centre, the pointer), or ``None``."""
        return self._rubber.line()

    def rubber_target(self) -> tuple[str, int] | None:
        """``(where, label)`` of the cell a click would make the picked cell's parent (``where`` is ``"previous"``,
        ``"next"`` for its daughter, or ``"ghost"``), or ``None``."""
        return self._rubber_target

    def _rubber_child(self) -> int:
        tools = self._tools
        child = tools.link_child
        if tools.tool != tc.LINK or child is None or child[1] != self.shown_timepoint() or tools.pending_link() is not None:
            return 0                                  # (a Link waiting for its answer draws no band: the strip shows it)
        return int(child[2])

    def _rubber_clear(self) -> None:
        self._rubber.set_line(None)
        self._rubber_target = None
        self._ghost_hit.setPixmap(QPixmap())
        for pane in self._panes.values():
            pane.set_target(0)

    def _rubber_pointer(self, where: str, view: QGraphicsView, point: QPoint) -> None:
        """The pointer moved over the viewport of *view* (the middle frame, or the pane *where*): draw the line from the
        picked cell to it and outline the cell a click there would name."""
        label, mask = self._rubber_child(), self.mask()
        centre = self._centres.get(label) if label and mask is not None else None
        if centre is None:
            if self._rubber.line() is not None:
                self._rubber_clear()
            return
        end = view.viewport().mapTo(self, point)
        start = self._canvas.viewport().mapTo(self, self._canvas.mapFromScene(QPointF(centre[1] + 0.5, centre[0] + 0.5)))
        self._rubber.set_line((self._leave_cell(label, start, end), end))
        spot = view.mapToScene(point)
        target = None
        if where == "current":
            ghost = self.ghost_at(spot.x(), spot.y())
            target = ("ghost", ghost) if ghost else None
        else:
            other = self._panes[where].mask()
            found = 0 if other is None else tc.cell_at(other, spot.x(), spot.y())
            target = (where, found) if found else None
        self._rubber_target = target
        for side, pane in self._panes.items():
            pane.set_target(target[1] if target is not None and target[0] == side else 0)
        if target is not None and target[0] == "ghost":
            mine = overlay_compute.lost_outline(self._previous_mask, [target[1]], theme.Colors.success)
            self._ghost_hit.setPixmap(_pixmap(mine))
        else:
            self._ghost_hit.setPixmap(QPixmap())

    def _leave_cell(self, label: int, centre: QPoint, toward: QPoint) -> QPoint:
        """Where the line from the picked cell's centre toward *toward* leaves the cell's box, in this window's coordinates, so
        the band starts at the cell's edge and does not run through its id."""
        box = self._boxes.get(label)
        if box is None:
            return centre
        top, left, bottom, right = box
        corner = self._canvas.mapFromScene(QPointF(right, bottom)) - self._canvas.mapFromScene(QPointF(left, top))
        x, y = strip_compute.edge_point((centre.x(), centre.y()), (toward.x(), toward.y()), corner.x() / 2.0, corner.y() / 2.0)
        return QPoint(round(x), round(y))

    def _update_strip(self) -> None:
        """Outline the cell being read in the middle frame and its parent and daughters in the neighbours, from the field's
        effective links; every other cell of a neighbour is dimmed."""
        labels, tp = self.focus_labels(), self.shown_timepoint()
        mask = self.mask()
        if tp is None or self.fov is None:
            self.inspectionChanged.emit()
            return
        self._band.set_picked(tp, self._tools.selected_label())
        before, after = self.neighbour_timepoints()
        found = strip_compute.highlights_of(self._links, self.fov, tp, labels, before, after)
        goes = strip_compute.swap_destinations(self._links, self.fov, tp, labels, before) if self._tools.swap_waiting() else {}
        self._current_caption.setText(self._caption(tp))     # one line; what a Merge does is said in the notice
        pending = self._tools.pending_link()
        marks = {} if pending is None else strip_compute.pending_marks(
            pending.parent, pending.child, pending.former,
            {side: pane.timepoint() if pane.mask() is not None else None for side, pane in self._panes.items()},
            pending.divides)
        for side, pane in self._panes.items():
            pane.set_shown(found.labels(side), found.owners(side), goes if side == strip_compute.PREVIOUS else {},
                           marks.get(side), found.divided(side))
        if mask is not None and labels and np.isin(mask, labels).any():
            self._focus_ring.set_region(items.region_path(mask, labels), self._canvas.transform().m11())
        else:
            self._focus_ring.set_region(None, 1.0)
        self._place_ids()                         # the cell read keeps its id
        self._panes_follow()                      # the neighbours centre on the cell read
        self._strip.relayout()                    # a pending Link or a Swap changes the captions' words
        self._show_notice()
        self.inspectionChanged.emit()

    def selection_changed(self) -> None:
        """The tools picked or dropped a cell: the strip reads it, and the rubber band goes if there is no cell to draw it
        from (Escape, another tool, a step)."""
        self._update_strip()
        if not self._rubber_child():
            self._rubber_clear()

    def _follow_strip(self) -> None:
        self._rubber_clear()                      # a zoom, a pan or a resize moves what the band was drawn between
        self._panes_follow()

    def _panes_follow(self) -> None:
        """The neighbours take the middle frame's zoom, centred on the cells being read (row U71)."""
        labels = [v for v in self.focus_labels() if v in self._boxes]
        box = strip_compute.around_box([self._boxes[v] for v in labels])
        for pane in self._panes.values():
            pane.follow(self._canvas, box, labels)

    def _write_ids(self, mask: np.ndarray, ink_state: dict[int, str], ink_of) -> None:
        """Write each cell's id on a pill (``editor_items_view.IdPill``), placed beside its cell by :meth:`_place_ids`."""
        font = QFont(self.font())
        self._centres = editor_compute.label_centres(mask)
        self._boxes = editor_compute.label_boxes(mask)
        for label in list(self._centres)[:MAX_ID_LABELS]:
            pill = items.IdPill(str(label), ink_of(ink_state.get(label, states.NEITHER)), font)
            self._scene.addItem(pill)
            self._texts[label] = pill
        self._place_ids()

    def _place_ids(self) -> None:
        """Place the ids beside their cells at the view's zoom (rows U73, U75): none over another id or another cell, all on
        the picture; an id with no room gives way, except the picked and hovered cells', which always keep theirs."""
        mask = self.mask()
        if mask is None or not self._texts:
            return
        first = [*self._tools.selected_labels(), self._hover_label] if hasattr(self, "_tools") else []
        items.place_pills(self._texts, self._boxes, (mask.shape[1], mask.shape[0]), self._canvas.transform().m11(),
                          [v for v in first if v])

    def shown_ids(self) -> dict[int, str]:
        """The ids drawn now (``{label: text}``): every cell's but those that gave way for lack of room."""
        return {label: item.text() for label, item in self._texts.items() if item.isVisible()}

    def _sample(self) -> None:
        """The view's zoom changed: crisp nearest-neighbour pictures when it magnifies them, smooth when it reduces them, and the
        rings kept a fixed distance outside their cells."""
        scale = self._canvas.transform().m11()
        items.set_sampling(self._sampled, scale)
        self._focus_ring.set_scale(scale)
        self._place_ids()
        tools = getattr(self, "_tools", None)
        if tools is not None:
            tools.rescale(scale)

    def _on_hover(self, row: int, col: int) -> None:
        mask = self.mask()
        if mask is None or row < 0 or col < 0 or row >= mask.shape[0] or col >= mask.shape[1]:
            return
        label = int(mask[row, col])
        if label != self._hover_label:
            self._hover_label = label
            self._update_strip()

    def keyPressEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if self._tools.key(event):
            event.accept()
            return
        if event.key() in (Qt.Key_Left, Qt.Key_Right):
            self.step(-1 if event.key() == Qt.Key_Left else 1)
            event.accept()
            return
        if event.key() == Qt.Key_Escape:          # Esc is the tools' (row U53), never the page's
            event.accept()
            return
        super().keyPressEvent(event)


# ── opening it ──────────────────────────────────────────────────────────────────────────────────────────────


def open_editor(ctx, well: str, fov: str, timepoint: str | None = None) -> TrackEditor | None:
    """Show field *fov* of *well* (at *timepoint*, else its first frame) in the page's Cells view with editing on, or say why
    it cannot be edited.

    One Cells view serves the application: a second call points it at another field. In phone layout editing is refused and
    the status line gives the reason (:data:`_viewer_phone.EDITING_NEEDS_DESK`); the layout is read there and nowhere here.
    The view is reached through ``cells_view.open_for_editing``, registered by the page (``_tr_cells_open``), because
    ``cells_view`` builds this module's editor and so imports it. ``None`` when the page was never built.
    """
    reason = _viewer_phone.editing_reason()
    if reason is not None:
        ctx.notify.set_status(reason)
        return None
    opener = ctx.widgets.get_or_none("_tr_cells_open")
    return opener(well, fov, timepoint) if opener is not None else None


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
        if cell is None:                                  # a gap has no cell: the field the track is in, at that timepoint
            target = pick_target(ctx)
            if target is None:
                ctx.notify.set_status("There are no tracks to correct in the selected wells.")
                return
            open_editor(ctx, target.well, target.fov, viewer.current_timepoint())
            return
        open_editor(ctx, focused[0], cell[0], cell[1])

    button.clicked.connect(pressed)
    _viewer_phone.follow(button, lambda _on: apply())
    apply()
    ctx.widgets.register(ENTRY_KEY, button)
    return button
