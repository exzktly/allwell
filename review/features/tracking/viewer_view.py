"""The track viewer: one tracked cell's own images over time, in the inspector's Detail tab.

``TrackViewer`` shows the cells of one track frame by frame: a scrubber with play and step, the current frame cut to one
square window with the nucleus outlined, and a filmstrip of every frame of the track. It answers one question, *is this
track really one cell?*, and it has no editing tools. It is built so that an editor can be added without changing it
(tracker section 5.12 point 5): it knows the cell under the scrubber (:meth:`TrackViewer.current_cell`) and which track
is on show (:meth:`TrackViewer.focused_track`), and it holds an empty, hidden row (``TrackViewerEditRow``) in its
*Go to* section for an editor's buttons.

The filmstrip, the relatives and the ways out to other places are three folding sections, *Frames*, *Relatives* and *Go
to* (:mod:`_viewer_sections`).

**One window, one range.** Every frame of a track is cut to the same square, centred on the cell's own centroid in
image coordinates, so the cell stays still and its surroundings move; a window sized per frame would make the cell
appear to grow and shrink. The display range is one pair of numbers for the whole track (the 1st to 99.9th percentile of
every valid pixel of every loaded frame), so a cell that gets brighter looks brighter. While frames are still arriving
the range is that of the frames loaded so far and the thumbnails are drawn with it as they come; when the last frame
lands the range is final and every thumbnail is drawn again with it, once. A cell longer than twice its equivalent
diameter is cut by the window, which is the price of a window that does not change size (:mod:`film_compute`).

**Loading** is off the GUI thread, in batches that start at the frame on show and go outward from it
(:func:`film_compute.load_order`), into a bounded least-recently-used cache. Every batch carries the request number it
was started with and a result whose number is no longer the viewer's is dropped, so a second click abandons the first
load and an abandoned load never paints. Stepping is never blocked by loading.

**What this module does not show.** A timepoint a track has no cell in (a gap) is drawn as a named placeholder and never
as a black square or the previous frame, with a line under the filmstrip that names it.

**Relatives.** A track that has a parent or daughters in the table shows one card for each in the *Relatives* section
(``_relatives_box``): the parent's last frame and each daughter's first, with the text ``Parent #<id>`` and
``Daughter #<id>``. A card is lit (a 2 px accent border, the ``lit`` property) when it is the next thing to look at: the
parent's at the track's first frame, the daughters' at its last. Pressing one emits :attr:`TrackViewer.relativeRequested`
and the controller focuses that track at the frame the card shows; the viewer never focuses a track itself. A card's
picture is read off the GUI thread with the same request number as the track's own frames, so an abandoned load never
paints it.
"""

from __future__ import annotations

import dataclasses
import logging
import re
from collections import OrderedDict
from pathlib import Path

import numpy as np
import pandas as pd
import shiboken6
from PySide6.QtCore import QEvent, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QSlider, QToolButton, QVBoxLayout,
    QWidget,
)

from core.worker_bridge import run_off_thread
from review.core.brightness_row import BrightnessRow
from review.core.brightness_row_phone import SidewaysPair
from review.core.image_channel_combo import IMAGE_CHANNEL_TIP, fill_image_channels, image_channel
from review.core.z_bar_view import ZBar, build_bar, sync_measured_entry, sync_phone_show
from review.data.cell_crop import normalise, outline
from review.data.volume_mask import is_volume
from review.domain.z_view import NO_MEASURED_IMAGE, ZView
from review.features.tracking import _film_load, _film_side_view, _viewer_phone, _viewer_sections, film_compute, link_state_compute
from review.features.tracking._film_load import DASHED, FAINT, SOLID, Loaded
from review.features.tracking._page_reads import chosen
from review.features.tracking._frame_masks import popup_channels
from review.features.tracking.z_note_compute import TRACKING_Z, TrackZ, follow_z_view, measured_z_note, track_z
from ui import buttons, theme
from ui.controls import reason_tap
from ui.controls.binding import REASON_PROPERTY
from ui.dash_mask import look_only_dash_mask
from ui.controls import spec as control
from ui.controls.build import build_control
from widgets.flow_layout import FlowLayout
from widgets.overflow_row import OverflowRow
from widgets.control_band_form import HEADING_PROPERTY

log = logging.getLogger(__name__)

#: How many frames one background read takes, and how many loaded crops are kept (least recently used leave first).
LOAD_BATCH = 8
FRAME_CACHE_MAX = 512
#: The frame's side at the default dock width, and the least it is ever given.
FRAME_PX = 300
FRAME_MIN_PX = 240
#: The play timer's interval in milliseconds.
PLAY_MS = 250
#: Under this width the position reads ``<k> / <n>`` instead of ``<t> · <k> of <n>``.
NARROW_PX = 320
#: How many rows of thumbnails the filmstrip shows before it scrolls.
STRIP_ROWS = 6
#: The *Open in Segmentation* button's label at the desk, and the shorter one a phone's sheet has room for.
OPEN_TEXT = "Open in Segmentation"
OPEN_TEXT_PHONE = "In Segmentation"
_STRIP_GAP = theme.Spacing.xs
_STRIP_EDGES = 2 * _STRIP_GAP

EDIT_ROW_NAME = "TrackViewerEditRow"
#: The film's Z bar (shown for a whole-volume run only).
Z_BAR_KEY = "_tr_viewer_z_bar"
#: The page's control band (registered by ``tab_view``), where the film's Z bar's *Show* choice goes on a phone, and that item's key.
BAND_KEY = "_tr_control_band"
PHONE_SHOW_KEY = "_tr_viewer_phone_show"
CARD_NAME = "TrackRelativeCard"
LEGEND_NAME = "TrackLinkLegend"
#: The 3-D view's entry here: the track viewer may not import the 3-D view (a removable feature, reached only through its
#: services), so these words are written here and ``tests/test_view_3d_window.py`` holds that they say what the service does.
OPEN_3D_BUTTON = "Open in 3-D view"
OPEN_3D_TIP = "Switch Segmentation to this frame's field, then open it in a window you can turn, in this channel"

_PLACE = control.card("Track viewer")
# The viewer's own inputs are built by the one control builder (``build_control``); it keeps no page state, so they
# are never bound (``bind`` is only the spec's required name) and the viewer reads and writes them directly.
_CHANNEL = control.ControlSpec(id="tracking.viewer.channel", bind="viewer.channel", kind=control.CHOICE, label="Image channel", place=_PLACE, options=[])
_SOURCE = control.ControlSpec(id="tracking.viewer.source", bind="viewer.source", kind=control.CHOICE, label="Image source", place=_PLACE, options=[])
# A setting (``TrackingState.viewer_match_channel``), which the viewer reads and writes itself, as it does the two lists.
# A CHECKBOX built as an inspector row is the sliding switch, caption on its left (a SWITCH spec must be placed in one).
_MATCH = control.ControlSpec(id="tracking.viewer.match", bind="viewer.match", kind=control.CHECKBOX, label="Match figure", place=_PLACE)
SOURCES = ("Raw", "Corrected")

#: The *Image channel* list's tooltip while *Match figure* is on: the figure's channel has an image, or has none.
MATCH_TIP = "Follows the Data tab's channel. Turn off Match figure to choose."
NO_IMAGE_TIP = "The figure's channel has no image. Turn off Match figure to choose."

_GAP_SENTENCE = "This field has no frame at this timepoint. The track continues after it."
_TABLES_ONLY = "The figures still work; they need only the tables."


#: The theme token each link state outlines the cell in (:mod:`link_state_compute`): ``track_linked``, a quiet grey, for a
#: cell linked both ways (the healthy majority), so the three problem states' saturated inks stand out against it, and
#: ``track_division`` for a mother where she divides and her daughters where they appear. Not
#: ``cell_outline``: that is the app-wide boundary ink and stays red outside tracking (``ui.theme``'s comment has why).
LINK_INKS = {
    link_state_compute.NEITHER: "track_linked",
    link_state_compute.NO_PARENT: "track_no_parent",
    link_state_compute.NO_DAUGHTER: "track_no_daughter",
    link_state_compute.BOTH: "track_no_parent_no_daughter",
    link_state_compute.DIVISION: "track_division",
}


def link_ink(state: str) -> str:
    """The ``#RRGGBB`` outline of a cell in link *state*, read from the theme when asked."""
    return getattr(theme.Colors, LINK_INKS[state])


def faint_dot_mask(h: int, w: int, band: int = 2) -> np.ndarray:
    """Where the off-plane mark's outline is painted: the pixels on every other diagonal band *band* display pixels wide (the one
    number to change), so an outline of any direction is broken into dots, and along a line it is *band* pixels of ink and *band*
    of gap. That is far finer than the look-only dash (``ui.dash_mask``, a twenty-fifth of the picture), so the two read apart, and
    it puts less ink on the picture than a link state's solid outline in a brighter colour."""
    yy, xx = np.indices((h, w))
    return ((yy + xx) // band) % 2 == 0


def _compose(frame, crop, mask_crop, window, state: str = link_state_compute.NEITHER, size: int | None = None,
             style: str = SOLID) -> QImage:
    """One frame of the track on show as a picture: *crop* in grey against *window*, with the nucleus outlined in the ink
    of its link *state* (``track_linked`` for a linked cell) over a dark halo when the mask is there, drawn *size* pixels
    a side (:func:`film_compute.draw_size`; the window's own size when not given). The only place a frame of the track on show becomes pixels, so a
    test can watch what is drawn (a relative's card is made by :func:`_paint` directly)."""
    return _paint(frame, crop, mask_crop, window, state, size, style)


def _rgb(ink: str) -> list[int]:
    ink = ink.lstrip("#")
    return [int(ink[i:i + 2], 16) for i in (0, 2, 4)]


def _paint(frame, crop, mask_crop, window, state: str = link_state_compute.NEITHER, size: int | None = None,
           style: str = SOLID) -> QImage:
    """*crop* in grey against *window*, enlarged to *size* pixels a side with the screen's own smoothing, with the nucleus outlined
    in the ink of *state* when the mask is there. Every outline sits on a dark halo (``ink_dark``) one picture pixel
    wider on each side (:func:`film_compute.outline_and_halo`): the grey Linked ink is close to a bright cell's own
    grey, and the halo keeps it apart from the cell. The outline and halo are drawn at the size the picture is shown, so
    the halo is one display pixel and is never smoothed into the cell by the screen. A projection's footprint (``DASHED``) is
    look-only and is drawn on every other diagonal band, as every look-only outline in Review is (``ui.dash_mask``). A *FAINT*
    outline is the tracked cell's footprint on a plane its object does not occupy (the mark of where it is): the
    theme's ``track_off_plane`` ink in place of the link state's, dotted (:func:`faint_dot_mask`), on the same unbroken halo."""
    k = int(size) if size else int(np.shape(crop)[0])
    grey = (film_compute.enlarge(normalise(crop, window), k) * 255.0).astype(np.uint8)
    rgb = np.stack([grey, grey, grey], axis=-1)
    if mask_crop is not None and np.shape(mask_crop) == np.shape(crop):
        line, halo = film_compute.outline_and_halo(outline(mask_crop, frame.nucleus_id), k)
        if style == DASHED:
            dash = look_only_dash_mask(k, k)
            line, halo = line & dash, halo & dash
        if style == FAINT:
            line = line & faint_dot_mask(k, k)                  # the halo stays whole: the dots sit on a dark band they can be read on
        ink = theme.Colors.track_off_plane if style == FAINT else link_ink(state)
        rgb[halo] = _rgb(theme.Colors.ink_dark)
        rgb[line] = _rgb(ink)
    rgb = np.ascontiguousarray(rgb)
    h, w, _ = rgb.shape
    return QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()


def _swatch(ink: str, px: int = 12) -> QPixmap:
    """A legend swatch: a square outlined in *ink*, as the cell is, with nothing inside."""
    pm = QPixmap(px, px)
    pm.fill(QColor(theme.Colors.control))
    p = QPainter(pm)
    p.setPen(QPen(QColor(ink), 2))
    p.drawRect(1, 1, px - 3, px - 3)
    p.end()
    return pm


def make_legend(parent: QWidget) -> QWidget:
    """The legend of the outline colours: one swatch (outlined in the state's ink) and one name for each link state, in a
    flow, each with what it means as its tooltip. The viewer and the editor both show it, so the colours are named once."""
    legend = QWidget(parent)
    legend.setObjectName(LEGEND_NAME)
    flow = FlowLayout(legend, 0, theme.Spacing.sm, theme.Spacing.xs)
    for state in link_state_compute.STATES:
        entry = QWidget(legend)
        row = QHBoxLayout(entry)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.Spacing.xs)
        swatch = QLabel(entry)
        swatch.setPixmap(_swatch(link_ink(state)))
        row.addWidget(swatch)
        word = QLabel(link_state_compute.WORDS[state], entry)
        word.setProperty("textRole", "help")
        row.addWidget(word)
        entry.setToolTip(link_state_compute.MEANINGS[state])
        flow.addWidget(entry)
    return legend


def _tile(px: int, *, hatched: bool = False) -> QPixmap:
    """A thumbnail with nothing in it yet (plain) or for a timepoint with no image (hatched)."""
    pm = QPixmap(px, px)
    pm.fill(QColor(theme.Colors.control))
    if hatched:
        p = QPainter(pm)
        p.setPen(QPen(QColor(theme.Colors.field_edge), 1))
        for k in range(-px, px, 6):
            p.drawLine(k, px, k + px, 0)
        p.end()
    return pm


@dataclasses.dataclass
class _Card:
    """One relative's card: its button, the track it opens, the frame it shows (``None`` when the relative has no cell),
    the window side that frame is cut at (the relative's own) and the sentence that says why it has no picture."""

    button: QToolButton
    track_id: int
    frame: film_compute.Frame | None
    side: int
    problem: str = ""


#: A word longer than this many characters may break after a separator inside it (:func:`_breakable`).
LONG_WORD_CHARS = 20


def _breakable(text: str) -> str:
    """*text* with a zero-width space (which draws nothing) after each ``/``, ``\\``, ``_``, ``-`` and ``.`` inside a word
    longer than :data:`LONG_WORD_CHARS`: a label breaks at spaces only, and a folder's path has none."""
    return re.sub(r"\S+", lambda m: re.sub(r"([/\\_.\-])(?=\w)", "\\1\u200b", m.group(0))
                  if len(m.group(0)) > LONG_WORD_CHARS else m.group(0), text)


class _FrameLabel(QLabel):
    """The frame on show: the composed picture with its timepoint at the top left and a scale bar at the bottom right, or
    a sentence in its place (the frame is loading, has no image, or its images are not there)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._image: QImage | None = None
        self._caption = ""
        self._short = ""                        # the caption where the whole one does not fit
        self._bar: tuple[int, float, int] | None = None     # (micrometres, length in window pixels, window side)
        self._dashed = False
        self._message = ""
        self._least = FRAME_MIN_PX               # less while it stands beside the brightness row (:meth:`hold`)
        self._figure = False                     # the image is the side-views figure, drawn over the whole label
        self._xy_box: QRectF | None = None       # where the frame lies in that figure (the caption and scale bar go over it)
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.setMinimumSize(FRAME_MIN_PX, FRAME_MIN_PX)
        policy = QSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        return QSize(FRAME_PX, FRAME_PX)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 — Qt naming
        return True

    def heightForWidth(self, w: int) -> int:  # noqa: N802 — Qt naming
        if self._figure and self._image is not None:
            ratio = self._image.height() / max(1, self._image.width())
            return max(self._least, int(round(w * ratio)))
        return max(self._least, w)

    def least(self) -> int:
        """The least side the frame takes now."""
        return self._least

    def hold(self, side: int | None) -> int:
        """Take *side* px of width (``None``: at least :data:`FRAME_MIN_PX`, as ever); the height it takes at it."""
        least = FRAME_MIN_PX if side is None else side
        if least != self._least:
            self._least = least
            self.setMinimumSize(least, least)
        if side is None:
            return 0
        height = self.heightForWidth(side)
        if self._image is None:                  # a sentence in the picture's place takes the lines it needs
            height = max(height, QLabel.heightForWidth(self, side))
        return height

    def set_image(self, image: QImage, caption: str, bar, tooltip: str = "", *, short: str = "") -> None:
        self._image, self._caption, self._bar, self._dashed = image, caption, bar, False
        self._short = short
        self._message = ""
        self._set_figure(False)
        self.setText("")
        self.setToolTip(tooltip)
        self.update()

    def _set_figure(self, on: bool) -> None:
        if on != self._figure:
            self._figure = on
            self.updateGeometry()

    def set_figure(self, image: QImage, caption: str, tooltip: str = "", *, bar=None, xy_box: QRectF | None = None,
                   short: str = "") -> None:
        """Show the side-views figure (the frame, its XZ strip under it and its YZ strip beside it) over the whole label. *image*
        carries the pixel ratio it was drawn at, so it is shown one device pixel to one. *xy_box* is where the frame lies in the
        figure, in label pixels: the caption and the scale bar (*bar*, as :meth:`set_image` takes it) are drawn over it, as they
        are over the frame alone."""
        self._image, self._caption, self._bar, self._dashed = image, caption, bar, False
        self._xy_box = xy_box
        self._short = short
        self._message = ""
        self.setText("")
        self.setToolTip(tooltip)
        self._set_figure(True)
        self.updateGeometry()
        self.update()

    def figure_width(self) -> int:
        """The width, in label pixels, the figure on show was drawn for (0 when the label shows no figure)."""
        if not self._figure or self._image is None:
            return 0
        return int(round(self._image.width() / self._image.devicePixelRatio()))

    def set_message(self, text: str, *, dashed: bool = False) -> None:
        """Show *text* in the frame's place. A label breaks its text at spaces only, and a folder's path has none, so the
        shown text may break inside a long word (:func:`_breakable`); :meth:`message` is the text as given, and the
        tooltip carries it whole."""
        self._image, self._caption, self._bar, self._dashed = None, "", None, dashed
        self._set_figure(False)
        self._message = text
        self.setText(_breakable(text))
        self.setToolTip(text)
        self.update()

    def message(self) -> str:
        """The sentence set in the frame's place, as given."""
        return self._message

    def has_image(self) -> bool:
        return self._image is not None

    def display_px(self) -> float:
        """How many device pixels across the picture is shown: the label's shorter side (at least its minimum) times
        the screen's pixel ratio. The picture is drawn at about this size (:func:`film_compute.draw_scale`)."""
        return max(self._least, min(self.width(), self.height())) * self.devicePixelRatioF()

    def picture_box(self) -> QRectF:
        """The square the picture is drawn into, centred on whole pixels so a picture drawn at :meth:`display_px` lands
        one pixel to one pixel and the smoothing leaves it as drawn."""
        side = min(self.width(), self.height())
        return QRectF((self.width() - side) // 2, (self.height() - side) // 2, side, side)

    def shown_caption(self, metrics, side: float) -> str:
        """The caption as a picture *side* px wide holds it: the whole, else its short form, elided if still too long."""
        room = int(side) - 22                    # 6 px from the picture's edge and 5 px inside the shade, on both sides
        if metrics.horizontalAdvance(self._caption) <= room:
            return self._caption
        return metrics.elidedText(self._short or self._caption, Qt.ElideRight, room)

    def paintEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if self._image is None:
            super().paintEvent(event)
            if self._dashed:
                p = QPainter(self)
                pen = QPen(QColor(theme.Colors.field_edge), 1, Qt.DashLine)
                p.setPen(pen)
                p.drawRect(self.rect().adjusted(1, 1, -2, -2))
                p.end()
            return
        p = QPainter(self)
        box = QRectF(self.rect()) if self._figure else self.picture_box()
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawImage(box, self._image)
        if self._figure and self._xy_box is not None:
            box = QRectF(self._xy_box)               # the caption and the scale bar go over the frame, not the strips
        side = box.width()
        font = QFont(self.font())
        p.setFont(font)
        ink = QColor(theme.Colors.text_primary)
        shade = QColor(theme.Colors.card)
        shade.setAlpha(170)
        if self._caption:
            metrics = p.fontMetrics()
            caption = self.shown_caption(metrics, side)
            rect = QRectF(box.left() + 6, box.top() + 6, metrics.horizontalAdvance(caption) + 10,
                          metrics.height() + 4)
            p.fillRect(rect, shade)
            p.setPen(ink)
            p.drawText(rect, Qt.AlignCenter, caption)
        if self._bar is not None:
            um, length, window_side = self._bar
            scaled = length * side / max(window_side, 1)
            label = f"{um} µm"
            metrics = p.fontMetrics()
            width = max(scaled, metrics.horizontalAdvance(label)) + 10
            rect = QRectF(box.right() - width - 6, box.bottom() - metrics.height() - 16, width, metrics.height() + 10)
            p.fillRect(rect, shade)
            p.setPen(QPen(ink, 2))
            y = rect.bottom() - 4
            p.drawLine(int(rect.right() - 5 - scaled), int(y), int(rect.right() - 5), int(y))
            p.setPen(ink)
            p.drawText(QRectF(rect.left(), rect.top(), rect.width(), metrics.height() + 2), Qt.AlignCenter, label)
        p.end()


def _stops_in(part: QWidget):
    """The controls of *part* that Tab reaches, in the order they were built. A control's own children (a combo's popup,
    a button's menu) are not looked into."""
    if part.focusPolicy() & Qt.TabFocus:
        yield part
        return
    for child in part.children():
        if isinstance(child, QWidget):
            yield from _stops_in(child)


class _Thumb(QToolButton):
    """One thumbnail of the filmstrip; the current one is bordered in the accent colour."""

    def __init__(self, index: int, parent=None) -> None:
        super().__init__(parent)
        self.index = index
        self._current = False
        self.setAutoRaise(True)
        self.setProperty("current", False)

    def set_current(self, on: bool) -> None:
        if on != self._current:
            self._current = on
            self.setProperty("current", on)
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().paintEvent(event)
        if self._current:
            p = QPainter(self)
            p.setPen(QPen(QColor(theme.Colors.accent), 2))
            p.drawRect(self.rect().adjusted(1, 1, -2, -2))
            p.end()


class TrackViewer(QWidget):
    """One track's frames, a scrubber and a filmstrip (see the module docstring)."""

    positionChanged = Signal(str)
    #: A relative's card was pressed: the track's id and the timepoint token of the frame the card shows. The controller,
    #: which owns the focus, focuses that track there.
    relativeRequested = Signal(int, str)
    #: The Clear focus button was pressed; the controller, which owns the focus, forgets it.
    clearRequested = Signal()

    def __init__(self, parent, ctx) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setFocusPolicy(Qt.StrongFocus)
        # The track on show.
        self._well: str | None = None
        self._track_id: int | None = None
        self._frames: list = []
        self._timepoints: list[str] = []
        self._hours = None
        self._first_index = 0
        self._um_per_px: float | None = None
        self._hours_per_frame: float | None = None
        self._side = film_compute.window_side(0)
        self._pos = -1
        # Loading.
        self._request = 0
        self._bridge = None
        self._in_flight = False
        self._remaining: list[int] = []
        self._loaded: dict[int, Loaded] = {}
        self._lru: OrderedDict = OrderedDict()
        self._frame_cache: dict = {}
        self._missing = ""
        self._override: tuple[float, float] | None = None
        self._thumbs: list[_Thumb] = []
        self._popout = None
        self._relatives = film_compute.Relatives(None, ())
        self._cards: list[_Card] = []
        self._card_bridge = None
        #: ``(fov, timepoint, nucleus_id)`` to a link state, for the field on show (:meth:`_read_link_states`).
        self._link_states: dict[tuple[str, str, int], str] = {}
        #: Which image of its stack the frames are: the run's own, or for a whole volume the plane or projection of the shared Z
        #: view (:func:`z_note_compute.track_z`, resolved on this thread when a load starts).
        self._z: TrackZ = TRACKING_Z
        self._phone = _viewer_phone.is_phone()
        self._timer = QTimer(self)
        self._timer.setInterval(PLAY_MS)
        self._timer.timeout.connect(self._tick)
        self._build()
        self._pair_up: SidewaysPair | None = None
        self._arrange(self._phone)
        self._pair_up = SidewaysPair(self, self._frame, self._brightness, least=FRAME_MIN_PX // 2,
                                     changed=self._on_paired)
        _viewer_phone.follow(self, self._on_phone)
        self._refresh_channels()
        self._show_empty()

    # ── building ────────────────────────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _pair(label: str, parent: QWidget) -> tuple[QWidget, QHBoxLayout]:
        """A caption and the room for the control that follows it, as one widget a flow keeps on one line."""
        host = QWidget(parent)
        row = QHBoxLayout(host)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel(label, host))
        return host, row

    def _build(self) -> None:
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(theme.Spacing.sm, theme.Spacing.xs, theme.Spacing.sm, theme.Spacing.sm)
        self._lay.setSpacing(theme.Spacing.sm)
        self._sections: dict[str, QWidget] = {}

        heading = QWidget(self)
        row = QHBoxLayout(heading)
        row.setContentsMargins(0, 0, 0, 0)
        self._title = QLabel("Track", heading)
        self._title.setProperty("textRole", "sectionHeading")
        self._title.setWordWrap(True)         # a long heading wraps beside Clear focus rather than widening the sheet
        row.addWidget(self._title, 1)
        self._clear_btn = buttons.default("Clear focus", heading)
        self._clear_btn.setToolTip("Stop following this track: its highlight and this viewer go")
        self._clear_btn.clicked.connect(lambda: self.clearRequested.emit())
        row.addWidget(self._clear_btn)
        self._sections["heading"] = heading

        self._facts = QLabel("", self)
        self._facts.setWordWrap(True)
        self._facts.setProperty("textRole", "help")
        self._sections["facts"] = self._facts

        # Image channel and Image source are two pairs in a flow, so that a sheet narrower than both (the unfolded Duo's, 374 px)
        # puts the second pair on a second line instead of scrolling the whole sheet sideways.
        combos = QWidget(self)
        crow = FlowLayout(combos, 0, theme.Spacing.sm, theme.Spacing.xs)
        channel_pair, channel_row = self._pair("Image channel", combos)
        self._channel, _ = build_control(_CHANNEL, channel_pair)
        self._channel.setToolTip(IMAGE_CHANNEL_TIP)
        self._channel.currentIndexChanged.connect(self._on_choice)
        channel_row.addWidget(self._channel)
        crow.addWidget(channel_pair)
        self._match, _ = build_control(_MATCH, combos, inspector_row=True)
        self._match.clicked.connect(self._on_match)      # a press, never the viewer setting what the state says
        crow.addWidget(self._match)
        source_pair, source_row = self._pair("Image source", combos)
        self._source, _ = build_control(_SOURCE, source_pair)
        for name in SOURCES:
            self._source.addItem(name, name)
        self._source.setToolTip("Raw: the unprocessed input frame.\n"
                                "Corrected: the pipeline's top-hat output (raw where a field was not corrected).")
        self._source.currentIndexChanged.connect(self._on_choice)
        source_row.addWidget(self._source)
        crow.addWidget(source_pair)
        self._sections["combos"] = combos

        self._frame = _FrameLabel(self)
        self._sections["frame"] = self._frame

        self._legend = make_legend(self)
        self._sections["legend"] = self._legend

        scrub = QWidget(self)
        self._scrub_lay = QVBoxLayout(scrub)
        self._scrub_lay.setContentsMargins(0, 0, 0, 0)
        self._scrub_lay.setSpacing(theme.Spacing.xs)
        controls = QWidget(scrub)
        self._scrub_row = srow = QHBoxLayout(controls)
        srow.setContentsMargins(0, 0, 0, 0)
        self._scrub_lay.addWidget(controls)
        self._back_btn = buttons.icon_button("chevron-left", "Step back one frame", controls)
        self._back_btn.clicked.connect(lambda: self.set_position(self._pos - 1))
        self._play_btn = buttons.icon_button("play", "Play the track, one frame every quarter of a second", controls)
        self._play_btn.clicked.connect(self.toggle_play)
        self._fwd_btn = buttons.icon_button("chevron-right", "Step forward one frame", controls)
        self._fwd_btn.clicked.connect(lambda: self.set_position(self._pos + 1))
        for b in (self._back_btn, self._play_btn, self._fwd_btn):
            srow.addWidget(b)
        self._slider = QSlider(Qt.Horizontal, controls)
        self._slider.setRange(0, 0)
        self._slider.valueChanged.connect(self.set_position)
        srow.addWidget(self._slider, 1)
        self._position = QLabel("", scrub)
        self._position.setProperty("textRole", "help")
        srow.addWidget(self._position)          # beside the slider at a desk, under it on a phone (_arrange)
        self._sections["scrub"] = scrub
        # Side views (an XZ strip under the frame, a YZ strip beside it, through the tracked cell): a whole-volume run's, off by default.
        self._sv = _film_side_view.SideViews(self, FRAME_MIN_PX)
        self._sections["side"] = self._sv.section
        # The Z bar, for a whole-volume run only: the plane or projection the frames are, which the viewer reads with.
        self._z_bar: ZBar = build_bar(self.ctx, Z_BAR_KEY, scrub, page=self, layout=self._scrub_lay,
                                      band=self.ctx.widgets.get_or_none(BAND_KEY), phone_key=PHONE_SHOW_KEY,
                                      stack_when_narrow=True)     # the inspector's 350 px column holds Show and a one-row slider 337 px wide
        if (show := self.ctx.widgets.get_or_none(PHONE_SHOW_KEY)) is not None:       # its heading in the band's form
            show.setProperty(HEADING_PROPERTY, "Track film")
        self._syncing_z = False
        follow_z_view(self.ctx, self, TrackViewer._on_z_view)

        frames = _viewer_sections.build(self, _viewer_sections.FRAMES)
        self._scroll = QScrollArea(frames.body())
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.NoFrame)
        self._scroll.setFocusPolicy(Qt.NoFocus)              # not a Tab stop of its own: its thumbnails are
        body = QWidget()
        bvert = QVBoxLayout(body)
        bvert.setContentsMargins(0, 0, 0, 0)
        self._flow_host, self._row_host = QWidget(body), QWidget(body)
        self._flow = FlowLayout(self._flow_host, 0, _STRIP_GAP, _STRIP_GAP)
        self._row = QHBoxLayout(self._row_host)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(_STRIP_GAP)
        bvert.addWidget(self._flow_host)
        bvert.addWidget(self._row_host)
        self._scroll.setWidget(body)
        # A strip whose scrollable range changes (it narrowed, or was laid out on opening) keeps the frame on show in it.
        for bar in (self._scroll.horizontalScrollBar(), self._scroll.verticalScrollBar()):
            bar.rangeChanged.connect(lambda *_: QTimer.singleShot(0, self, self._show_current_thumb))
        self._frame.installEventFilter(self)                 # the picture is drawn at the size it is shown
        self._scroll.viewport().installEventFilter(self)     # the strip is as tall as its rows need once it has a width
        frames.addWidget(self._scroll)
        self._note = QLabel("", frames.body())
        self._note.setWordWrap(True)
        self._note.setProperty("textRole", "help")
        frames.addWidget(self._note)
        self._sections["frames"] = frames

        goto = _viewer_sections.build(self, _viewer_sections.GO_TO)
        # The place an editor's buttons will go: empty, hidden, and a flow so they wrap (tracker section 5.12 point 5).
        self._edit_row = QWidget(goto.body())
        self._edit_row.setObjectName(EDIT_ROW_NAME)
        FlowLayout(self._edit_row)
        self._edit_row.hide()
        goto.addWidget(self._edit_row)

        # The relatives: one card for each, then the sentence about the track's ends. No section without relatives.
        self._relatives_box = _viewer_sections.build(self, _viewer_sections.RELATIVES)
        self._cards_host = QWidget(self._relatives_box.body())
        self._cards_flow = FlowLayout(self._cards_host, 0, _STRIP_GAP, _STRIP_GAP)
        self._relatives_box.addWidget(self._cards_host)
        self._relatives_note = QLabel("", self._relatives_box.body())
        self._relatives_note.setWordWrap(True)
        self._relatives_note.setProperty("textRole", "help")
        self._relatives_box.addWidget(self._relatives_note)
        self._relatives_box.hide()
        self._sections["relatives"] = self._relatives_box

        # One line at any width, what does not fit in a ⋯ menu (``widgets.overflow_row``): a row of actions that wraps no
        # longer reads as one row of choices, and the unfolded Duo's sheet is narrower than the two together.
        actions = OverflowRow(goto.body(), theme.Spacing.xs)
        # Out to the field (row K3): built only in a build that has the Segmentation page's service.
        self._open_btn = None
        if self.ctx.features.service("image_browser.show_cell") is not None:
            self._open_btn = buttons.default(OPEN_TEXT, actions)
            self._open_btn.clicked.connect(self.open_in_segmentation)
            actions.add(self._open_btn, keep=True)
        # The frame in three dimensions (tracker row R18): in a build that has both the Segmentation page's service and the
        # 3-D view, which opens on the field Segmentation shows, so the button goes there first. Desk only.
        self._open_3d_btn = None
        self._actions = actions
        if self._open_btn is not None and self.ctx.features.service("view_3d.open") is not None:
            self._open_3d_btn = buttons.default(OPEN_3D_BUTTON, actions)
            self._open_3d_btn.setToolTip(OPEN_3D_TIP)
            self._open_3d_btn.clicked.connect(self.open_in_3d)
            actions.add(self._open_3d_btn)
        self._pop_btn = buttons.default("Pop out", actions)
        self._pop_btn.setToolTip("Show this viewer in a window of its own")
        self._pop_btn.clicked.connect(self.pop_out)
        actions.add(self._pop_btn)
        goto.addWidget(actions)
        self._sections["goto"] = goto

        # A sentence, the range as two handles along the track's own pixels and two boxes: a drag redraws the thumbnails as
        # it goes; the boxes take an exact number (design tracker P3).
        self._brightness = BrightnessRow(self, decimals=0, now=self._window_when_read,
                                         slider_tip="Drag either end to set the brightness range for the whole track",
                                         auto_tip="Go back to one range for the whole track")
        self._brightness.dragged.connect(self._on_dragged)
        self._brightness.committed.connect(self._on_committed)
        self._brightness.auto.connect(self._auto_range)
        self._sections["brightness"] = self._brightness

        self._pad = QWidget(self)
        self._pad.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)

    def _arrange(self, phone: bool) -> None:
        """Lay the parts out in the order a desk or a phone reads them, and the filmstrip as a wrapping sheet or one row."""
        if self._pair_up is not None:
            self._pair_up.release()
        for w in (*self._sections.values(), self._pad):
            self._lay.removeWidget(w)
        for name in _viewer_phone.order(phone):
            self._lay.addWidget(self._sections[name])
        self._lay.addWidget(self._pad)
        self._phone = phone
        # The kept button reads *In Segmentation* on a phone: *Open in Segmentation* at touch size and in DejaVu Sans is 274 px
        # least, which with the ⋯ is 13 px more than the unfolded Duo's viewport, so the whole Detail tab scrolled sideways.
        # Its tooltip, which names the field it opens, is unchanged.
        if self._open_btn is not None:
            self._open_btn.setText(OPEN_TEXT_PHONE if phone else OPEN_TEXT)
        # On a phone the inspector's slot already pads its page by a margin on each side, and a second one here is 12 px of
        # the unfolded Duo's 350 px viewport that the Open in Segmentation button and its ⋯ need.
        sm = 0 if phone else theme.Spacing.sm
        self._lay.setContentsMargins(sm, theme.Spacing.xs, sm, theme.Spacing.sm)
        # The position text beside the slider takes the room a touch-sized slider needs on a narrow sheet (the unfolded
        # Duo's left the slider 15 px wide), so on a phone it goes on a line of its own under the controls.
        self._scrub_row.removeWidget(self._position)
        self._scrub_lay.removeWidget(self._position)
        (self._scrub_lay if phone else self._scrub_row).addWidget(self._position)
        self._flow_host.setVisible(not phone)
        self._row_host.setVisible(phone)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded if phone else Qt.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff if phone else Qt.ScrollBarAsNeeded)
        if self._frames:                       # a thumbnail is made for one form: they are made again, never moved
            self._rebuild_thumbs()
            px = _viewer_phone.thumb_px(phone)
            for card in self._cards:                # a card is made once: it is resized, and its tile follows
                card.button.setIconSize(QSize(px, px))
            self._chain_tab_order()
            self._paint_loaded(everything=True)
        else:
            self._fit_strip()

    def _on_paired(self) -> None:
        """The frame and the brightness joined or parted: Tab follows what is seen."""
        if self._frames:
            self._chain_tab_order()

    def _on_phone(self, on: bool) -> None:
        if on != self._phone:
            self._arrange(on)
            self._sv.phone_changed()
            self._update_open_button()        # *Open in 3-D view* is desk only, so it is offered or withdrawn at the switch

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 — Qt naming
        if obj is self._scroll.viewport() and event.type() == QEvent.Resize:
            self._fit_strip()
        elif obj is self._frame and event.type() == QEvent.Resize and self._frame.has_image():
            if self._frame.figure_width():
                if self._frame.figure_width() != self._frame.width():                  # the figure is laid out for a width: lay it out again
                    self._show_frame()
            elif self._frame._image.width() != self._frame_size():                 # drawn for another size: draw again
                self._show_frame()
        return super().eventFilter(obj, event)

    def _fit_strip(self) -> None:
        px = _viewer_phone.thumb_px(self._phone)
        if self._phone:
            # The row is as tall as its thumbnails are drawn, which is more than *px* where the touch sizes put a floor
            # under a button taller than the side the viewer asked for (82 px for a 66 px thumbnail on the unfolded
            # Duo): a strip made *px* tall scrolled down by the difference.
            row = max(px, self._row_host.minimumSizeHint().height()) if self._thumbs else px
            self._scroll.setFixedHeight(row + _STRIP_EDGES + self._scroll.horizontalScrollBar().sizeHint().height())
            return
        width = max(self._scroll.viewport().width(), px)
        rows = max(1, (self._flow.heightForWidth(width) + _STRIP_GAP) // (px + _STRIP_GAP)) if self._thumbs else 1
        height = min(rows, STRIP_ROWS) * (px + _STRIP_GAP) + _STRIP_GAP
        if self._scroll.height() != height:
            self._scroll.setFixedHeight(height)

    def _show_current_thumb(self) -> None:
        if 0 <= self._pos < len(self._thumbs):
            self._scroll.ensureWidgetVisible(self._thumbs[self._pos])

    def _per_row(self) -> int:
        """How many thumbnails a row of the strip holds (on a phone, how many its one row shows), from the width of the
        *Frames* section: the strip itself keeps the width it last had open while the section is folded."""
        step = _viewer_phone.thumb_px(self._phone) + _STRIP_GAP
        frames = self._sections["frames"]
        margins = frames.contentLayout().contentsMargins()
        width = frames.width() - margins.left() - margins.right()
        if not self._phone and len(self._thumbs) > STRIP_ROWS * (width // step):     # the sheet scrolls: its bar takes room
            width -= self._scroll.verticalScrollBar().sizeHint().width()
        return max(1, width // step)

    # ── the interface other rows rely on ────────────────────────────────────────────────────────────────────

    @property
    def edit_row(self) -> QWidget:
        """The empty, hidden row an editor's buttons go in."""
        return self._edit_row

    def focused_track(self) -> tuple[str, int] | None:
        """The ``(well, track_id)`` on show, or ``None``."""
        if self._well is None or self._track_id is None or not self._frames:
            return None
        return self._well, self._track_id

    def current_timepoint(self) -> str | None:
        """The timepoint token under the scrubber, a gap's included."""
        if not self._frames or not 0 <= self._pos < len(self._frames):
            return None
        return self._timepoints[self._pos]

    def current_cell(self) -> tuple[str, str, int] | None:
        """``(fov, timepoint, nucleus_id)`` of the cell under the scrubber: ``None`` when no track is on show and at a
        gap, which has no cell."""
        if not self._frames or not 0 <= self._pos < len(self._frames):
            return None
        frame = self._frames[self._pos]
        if frame is None:
            return None
        return frame.fov, frame.timepoint, frame.nucleus_id

    def state_of(self, frame) -> str | None:
        """The link state of *frame*'s cell (:mod:`link_state_compute`), or ``None`` when the links were not read for it."""
        return None if frame is None else self._link_states.get((frame.fov, frame.timepoint, frame.nucleus_id))

    def current_state(self) -> str | None:
        """The link state of the cell under the scrubber; ``None`` at a gap, with no track on show, or when unread."""
        if not self._frames or not 0 <= self._pos < len(self._frames):
            return None
        return self.state_of(self._frames[self._pos])

    def state_text(self, frame) -> str:
        """The state of *frame*'s cell in words, with what it means: what the cell card and tooltips say beside the
        colour. A cell whose links were not read says so, and is drawn in the ordinary outline."""
        state = self.state_of(frame)
        if state is None:
            return "Links not read for this cell."
        return f"{link_state_compute.WORDS[state]}. {link_state_compute.MEANINGS[state]}"

    def legend(self) -> QWidget:
        """The legend of the outline colours (one swatch and one name per link state)."""
        return self._legend

    def position(self) -> int:
        return self._pos

    def relatives_text(self) -> str:
        """The sentence under the relatives row, or an empty string."""
        return self._relatives_note.text()

    def relative_cards(self) -> list[QToolButton]:
        """The relatives' cards in order: the parent's, then the daughters'."""
        return [card.button for card in self._cards]

    def loaded_count(self) -> int:
        """How many of the track's frames have been read (a frame that could not be is counted: it was answered)."""
        return len(self._loaded)

    def frame_text(self) -> str:
        """The sentence in the frame's place, or an empty string while the frame shows a picture."""
        return "" if self._frame.has_image() else self._frame.message()

    def note_text(self) -> str:
        return self._note.text()

    def display_range(self) -> tuple[float, float] | None:
        """The display range in force: the typed one, else the track's. Not ``window``: that is ``QWidget.window()``."""
        return self._window()

    def popped_out(self) -> bool:
        return self._popout is not None

    def set_track(self, well: str, track_id: int, timepoint: str | None = None, *, reload: bool = False) -> None:
        """Show track *track_id* of *well*, at *timepoint* when it has a frame there, else at its first.

        For a track that is not on show this adds one to the request number, rebuilds the frames from the collected data
        and loads them. For the track already on show with ``reload=False`` it only moves the position and leaves the
        request number and the loaded frames alone. With ``reload=True`` it adds one to the request number, drops the
        track's entries from the frame cache, rebuilds the frames and loads them again, whichever track is on show: the
        refresh after an edit.
        """
        well, track_id = str(well), int(track_id)
        if self.focused_track() != (well, track_id):
            self._override = None                    # a typed range was for the track it was typed on
            self._brightness.forget()
        if self.focused_track() == (well, track_id) and not reload:
            if timepoint is not None:
                self._move_to_timepoint(timepoint)
            return
        keep = self.current_timepoint() if reload and self.focused_track() is not None else None
        if reload:
            self._drop_cached(self._frames)
        self._bump()
        if not self._rebuild(well, track_id):
            return
        if reload:
            self._drop_cached(self._frames)
        wanted = timepoint if timepoint is not None else keep
        self._pos = -1
        index = self._timepoints.index(wanted) if wanted in self._timepoints else 0
        self._refresh_channels()
        self._go(index)
        self._start_load()

    def clear(self) -> None:
        """Nothing is on show: abandon any load, stop playing and empty every part."""
        self._bump()
        self._stop_play()
        self._well = self._track_id = None
        self._frames, self._timepoints = [], []
        self._clear_thumbs()
        self._clear_cards()
        self._pos = -1
        self._loaded.clear()
        self._missing = ""
        self._slider_sync()
        self._update_open_button()
        self._show_empty()
        if self._popout is not None:
            self._popout.close()

    def forget_images(self) -> None:
        """Empty what was read from the images: the cache has no dataset in its key, so a dataset load empties it."""
        self._lru.clear()
        self._sv.forget()
        self._frame_cache = {}

    def set_position(self, index: int) -> None:
        """Move the scrubber to frame *index* of the track (clamped to its ends)."""
        self._go(int(index))

    # ── building a track ────────────────────────────────────────────────────────────────────────────────────

    def _bump(self) -> None:
        """Abandon whatever is loading: a batch carries the number it was started with, so a changed number drops it."""
        self._request += 1
        self._in_flight = False
        self._remaining = []
        self._bridge = None
        self._frame_cache = {}

    def _data(self, well: str):
        st = self.ctx.state.feature_slice("tracking")
        return (st.data or {}).get(well) if st is not None else None

    def _rebuild(self, well: str, track_id: int) -> bool:
        data = self._data(well)
        cells = getattr(data, "cells", None)
        frames = film_compute.track_frames(cells, track_id, data.timepoints) if cells is not None else []
        raw = self._raw_fields(well) if frames else {}
        frames = [f if f is None else dataclasses.replace(f, fov=raw.get(f.fov, f.fov)) for f in frames]
        if not frames:
            self.clear()
            return False
        self._stop_play()
        self._well, self._track_id, self._frames = well, track_id, frames
        first = next(f.index for f in frames if f is not None)
        self._timepoints = [str(data.timepoints[first + i]) for i in range(len(frames))]
        self._first_index = first
        self._hours = data.hours
        units = data.units
        self._um_per_px = getattr(units, "um_per_px", None)
        self._hours_per_frame = getattr(units, "hours_per_frame", None)
        areas = [f.area_px for f in frames if f is not None]
        self._side = film_compute.window_side(float(np.nanmax(areas)) if areas and not np.all(np.isnan(areas)) else 0.0)
        self._loaded = {}
        self._read_link_states(well)
        self._rebuild_thumbs()
        self._header(data, cells, track_id, first)
        self._fill_relatives(data, cells, track_id, raw)
        self._chain_tab_order()
        self._slider_sync()
        return True

    def _read_link_states(self, well: str) -> None:
        """The link state of every cell of the field on show, from the well's effective links (``WellTracks.links``) and
        the field's first and last timepoint in the tracks record: never from the frames on screen."""
        from review.data import track_join

        shown = next((f for f in self._frames if f is not None), None)
        self._link_states = {}
        if shown is None:
            return
        tracks = track_join.load_for(self.ctx, well)
        links = tracks.links
        links = links[links["fov"].astype(str) == shown.fov]
        bounds = link_state_compute.field_bounds(tracks.record, links)
        self._link_states = link_state_compute.states_by_cell(links, bounds)

    def _raw_fields(self, well: str) -> dict[str, str]:
        """The field tokens as the archives and the edits file write them (``001``), by the normalised token the per-cell
        table carries (``1``): a cell's address is the raw token, and so is what the viewer reads images with."""
        from domain.image_identity import normalize_fov

        from review.data import track_join

        fields = (track_join.load_for(self.ctx, well).record or {}).get("fields") or {}
        return {normalize_fov(k): str(k) for k in fields}

    def _header(self, data, cells, track_id: int, first: int) -> None:
        row = data.table[data.table["track_id"] == track_id]
        shown = next(f for f in self._frames if f is not None)
        self._title.setText(f"Track #{track_id} · {self._well} · field {shown.fov}")
        if not len(row):
            self._facts.setText("")
            return
        r = row.iloc[0]
        edited = bool(cells[cells["track_id"] == track_id]["track_edited"].any())
        parent = r["parent_track_id"]
        last = next(f.index for f in reversed(self._frames) if f is not None)
        self._facts.setText(film_compute.facts_text(
            start=str(r["start"]), fate=str(r["fate"]), first_index=first, last_index=last,
            parent_id=None if pd.isna(parent) else parent, n_frames=len(self._frames),
            hours_per_frame=self._hours_per_frame, generation=r["generation"], hours=self._hours,
            n_timepoints=len(data.timepoints), corrected=edited))

    # ── relatives ───────────────────────────────────────────────────────────────────────────────────────────

    def _clear_cards(self) -> None:
        for card in self._cards:
            card.button.setParent(None)
            card.button.deleteLater()
        self._cards = []
        self._relatives = film_compute.Relatives(None, ())
        self._relatives_note.setText("")
        self._relatives_note.hide()
        self._relatives_box.hide()

    def _relative_frame(self, data, cells, rel_id: int, raw: dict, *, last: bool) -> tuple[film_compute.Frame | None, int]:
        """``(frame, side)`` of a card: the relative's last frame (a parent) or first (a daughter), its field mapped to the
        raw token, and the window side cut from the *relative's own* largest cell (the window the relative's own track
        would be cut to), not from the track on show; ``(None, 0)`` when the relative has no cell."""
        frames = [f for f in film_compute.track_frames(cells, rel_id, data.timepoints) if f is not None]
        if not frames:
            return None, 0
        frame = frames[-1] if last else frames[0]
        areas = [f.area_px for f in frames]
        side = film_compute.window_side(float(np.nanmax(areas)) if not np.all(np.isnan(areas)) else 0.0)
        return dataclasses.replace(frame, fov=raw.get(frame.fov, frame.fov)), side

    def _fill_relatives(self, data, cells, track_id: int, raw: dict) -> None:
        """One card per relative the table names, always, whatever the images are doing. Nothing is built, and the row is
        hidden, for a track with neither a parent nor daughters."""
        self._clear_cards()
        rel = film_compute.relatives(data.table, track_id)
        self._relatives = rel
        if not rel:
            return
        px = _viewer_phone.thumb_px(self._phone)
        wanted = ([] if rel.parent is None else [("Parent", rel.parent, True)]) + [("Daughter", d, False) for d in rel.daughters]
        for label, rel_id, last in wanted:
            button = buttons.tool_button(self._cards_host)
            button.setObjectName(CARD_NAME)
            button.setProperty("galleryCard", True)      # a picture card in a gallery that wraps, not a command in a row
            button.setText(f"{label} #{rel_id}")
            button.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            button.setIcon(QIcon(_tile(px)))
            button.setIconSize(QSize(px, px))
            button.setProperty("lit", False)
            frame, side = self._relative_frame(data, cells, rel_id, raw, last=last)
            card = _Card(button, rel_id, frame, side)
            button.setEnabled(frame is not None)
            button.clicked.connect(lambda _c=False, k=rel_id, f=frame: f is not None and self.relativeRequested.emit(k, f.timepoint))
            self._cards.append(card)
            if frame is None:
                self._mark_cards([card], f"Track #{rel_id} has no cell to show.")
            else:
                button.setToolTip(f"Open track #{rel_id} at {frame.timepoint}\n{self.state_text(frame)}")
            self._cards_flow.addWidget(button)
        self._relatives_box.show()
        self._light_relatives()

    def _chain_tab_order(self) -> None:
        """Tab order is the order the parts are seen in, which a desk and a phone each have their own of
        (:func:`_viewer_phone.order`); inside a part it is the order its controls were built in (:func:`_stops_in`). Two
        parts name their controls, after their section's header: *Frames* is its thumbnails, which are made again per form,
        and *Go to* is the editor's row and then the actions, which end with their ⋯, built first. Made again whenever the
        thumbnails are made again."""
        frames, goto = self._sections["frames"], self._sections["goto"]
        named = {"frames": [frames.header(), *self._thumbs],
                 "goto": [goto.header(), *_stops_in(self._edit_row),
                          *(b for b in (self._open_btn, self._open_3d_btn, self._pop_btn, self._actions.more) if b)]}
        chain = []
        order = _viewer_phone.order(self._phone)
        if self._pair_up is not None and self._pair_up.paired():       # the brightness stands beside the frame
            order = sorted(order, key=lambda n: order.index("frame") + 0.5 if n == "brightness" else order.index(n))
        for name in order:
            chain += named[name] if name in named else _stops_in(self._sections[name])
        for a, b in zip(chain, chain[1:]):
            QWidget.setTabOrder(a, b)

    def _light_relatives(self) -> None:
        """Light the card that is the next thing to look at and say what the track's end means: the parent's card at the
        track's first frame, the daughters' at its last. Re-polished, or the border does not change."""
        if not self._cards:
            return
        rel, n = self._relatives, len(self._frames)
        at_first, at_last = self._pos == 0, n > 0 and self._pos == n - 1
        for card in self._cards:
            lit = at_first if card.track_id == rel.parent else at_last
            if bool(card.button.property("lit")) != lit:
                card.button.setProperty("lit", lit)
                card.button.style().unpolish(card.button)
                card.button.style().polish(card.button)
        lines = []
        if at_first and rel.parent is not None:
            lines.append(f"The track starts here, at the division of #{rel.parent}.")
        if at_last and rel.daughters:
            lines.append("The cell divides after this frame. Open a daughter to follow it.")
        self._relatives_note.setText("\n".join(lines))
        self._relatives_note.setVisible(bool(lines))

    def _mark_cards(self, cards, problem: str) -> None:
        """Say in the tile (hatched, as a filmstrip tile with no image is) and in the tooltip why a card has no picture, so
        a card that cannot be drawn never looks like one that is still loading."""
        px = _viewer_phone.thumb_px(self._phone)
        for card in cards:
            card.problem = problem
            card.button.setIcon(QIcon(_tile(px, hatched=True)))
            where = "" if card.frame is None else f" at {card.frame.timepoint}"
            card.button.setToolTip(f"Open track #{card.track_id}{where}\n{problem}")

    def _load_relative_images(self) -> None:
        """Show the cards' frames: those already read come from the cache, and the rest are read in one job off the GUI
        thread, dropped when the request is no longer the viewer's. Each card is cut at its relative's own window."""
        cards = [c for c in self._cards if c.frame is not None]
        if not cards:
            return
        if self._missing:
            self._mark_cards(cards, self._missing)
            return
        channel = self._channel_name()
        if not channel:
            self._mark_cards(cards, "No channel is chosen.")
            return
        known: list[Loaded] = []
        need: dict = {}
        for card in cards:
            key = self._key(card.frame, card.side)
            hit = self._lru.get(key)
            if hit is None:
                need[card.frame] = card.side
            else:
                self._lru.move_to_end(key)
                known.append(hit)
        if not need:
            self._paint_cards(known)
            return
        request, ctx, well, source, z = self._request, self.ctx, self._well, self._source_name(), self._z
        pending = [c for c in cards if c.frame in need]

        def job():
            cache: dict = {}                              # one dictionary for the job: a frame's mask finds what its frame left
            out: list[Loaded] = []
            for frame, side in need.items():
                out += _film_load.load_frames(ctx, cache, well, [frame], channel, source, side, z)
            return out

        def done(results) -> None:
            if request != self._request or not shiboken6.isValid(self):
                return
            for loaded in results:
                self._remember(loaded, need.get(loaded.frame))
            self._paint_cards(known + list(results))

        def failed(message: str) -> None:
            log.error("Tracking: the relatives' frames of track %s of %s could not be read: %s", self._track_id, well, message)
            if request == self._request and shiboken6.isValid(self):
                self._mark_cards(pending, f"The frame could not be read ({message}).")

        self._card_bridge = run_off_thread(job, on_done=done, on_failed=failed)

    def _paint_cards(self, results) -> None:
        """Draw the cards from *results*, in a display range of the cards' own frames (one range over all of them)."""
        got = [r for r in results if r.crop is not None]
        window = film_compute.track_window([r.crop for r in got], [r.valid for r in got])
        by_frame = {r.frame: r for r in results}
        for card in self._cards:
            hit = by_frame.get(card.frame) if card.frame is not None else None
            if hit is None:
                continue
            if hit.crop is None:
                self._mark_cards([card], hit.problem)
            elif window is not None:
                card.problem = ""
                card.button.setIcon(QIcon(QPixmap.fromImage(_paint(hit.frame, hit.crop, hit.mask_crop, window,
                                                            self.state_of(card.frame) or link_state_compute.NEITHER,
                                                            self._icon_size(card.button, hit.crop), hit.style))))
                card.button.setToolTip(f"Open track #{card.track_id} at {card.frame.timepoint}\n{self.state_text(card.frame)}")

    def _remember(self, loaded: Loaded, side: int | None = None) -> None:
        """Keep a read frame in the bounded cache, least recently used leaving first. A card's frame is kept under the
        window it was cut at (*side*), the track's own under the track's."""
        if not loaded.final:
            return
        key = self._key(loaded.frame, side)
        self._lru[key] = loaded
        self._lru.move_to_end(key)
        while len(self._lru) > FRAME_CACHE_MAX:
            self._lru.popitem(last=False)

    def _drop_cached(self, frames) -> None:
        wanted = {(self._well, f.fov, f.timepoint, f.nucleus_id) for f in frames if f is not None}
        for key in [k for k in self._lru if k[:4] in wanted]:
            del self._lru[key]

    def _clear_thumbs(self) -> None:
        for t in self._thumbs:
            t.setParent(None)
            t.deleteLater()
        self._thumbs = []

    def _rebuild_thumbs(self) -> None:
        """One thumbnail per entry, in the strip's wrapping sheet (desk) or its one sideways row (phone). A thumbnail is
        made for one form and never moved to the other: a flow layout cannot give a widget up."""
        self._clear_thumbs()
        px = _viewer_phone.thumb_px(self._phone)
        host = self._row_host if self._phone else self._flow_host
        layout = self._row if self._phone else self._flow
        for i, frame in enumerate(self._frames):
            t = _Thumb(i, host)
            t.setFixedSize(px, px)
            t.setIconSize(QSize(px - 6, px - 6))
            t.setToolTip(f"{self._timepoints[i]} · {self._time_text(i)}"
                         + ("" if frame is None else f"\n{self.state_text(frame)}"))
            t.setIcon(QIcon(_tile(px, hatched=frame is None)))
            t.set_current(i == self._pos)
            t.clicked.connect(lambda _c=False, k=i: self.set_position(k))
            layout.addWidget(t)
            self._thumbs.append(t)
        self._fit_strip()

    def _time_text(self, i: int) -> str:
        """Entry *i* of the track's time: hours with a decimal, or its frame number in the well."""
        return film_compute.time_text(self._first_index + i, self._hours)

    # ── position ────────────────────────────────────────────────────────────────────────────────────────────

    def _move_to_timepoint(self, timepoint: str) -> None:
        if timepoint in self._timepoints:
            self._go(self._timepoints.index(timepoint))

    def _go(self, index: int) -> None:
        """Every way of moving ends here: clamp, repaint the frame and the border, and say so."""
        n = len(self._frames)
        if not n:
            return
        index = max(0, min(n - 1, index))
        changed = index != self._pos
        self._pos = index
        self._slider_sync()
        for t in self._thumbs:
            t.set_current(t.index == index)
        self._show_current_thumb()
        if index in self._remaining:                     # a frame stepped to that is not loaded yet goes first
            self._remaining.remove(index)
            self._remaining.insert(0, index)
        self._update_position_label()
        self._light_relatives()
        self._update_open_button()
        self._show_frame()
        if changed:
            self.positionChanged.emit(self._timepoints[index])

    def _slider_sync(self) -> None:
        blocked = self._slider.blockSignals(True)
        try:
            self._slider.setRange(0, max(len(self._frames) - 1, 0))
            self._slider.setValue(max(self._pos, 0))
        finally:
            self._slider.blockSignals(blocked)
        for b in (self._back_btn, self._play_btn, self._fwd_btn, self._slider):
            b.setEnabled(bool(self._frames))

    def _update_position_label(self) -> None:
        n = len(self._frames)
        if not n or self._pos < 0:
            self._position.setText("")
            return
        k = self._pos + 1
        if self.width() < NARROW_PX:
            self._position.setText(f"{k} / {n}")
        else:
            self._position.setText(f"{self._time_text(self._pos)} · {k} of {n}")

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        self._update_position_label()
        self._fit_strip()

    def keyPressEvent(self, event) -> None:  # noqa: N802 — Qt naming
        key = event.key()
        step = {Qt.Key_Left: -1, Qt.Key_Right: 1, Qt.Key_PageUp: -self._per_row(),
                Qt.Key_PageDown: self._per_row()}.get(key)
        if step is not None:
            self._go(self._pos + step)
        elif key == Qt.Key_Home:
            self._go(0)
        elif key == Qt.Key_End:
            self._go(len(self._frames) - 1)
        elif key == Qt.Key_Space:
            self.toggle_play()
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    # ── play ────────────────────────────────────────────────────────────────────────────────────────────────

    def toggle_play(self) -> None:
        if self._timer.isActive():
            self._stop_play()
        elif self._frames and self._pos < len(self._frames) - 1:
            self._timer.start()
            buttons.set_icon(self._play_btn, "pause")
            self._play_btn.setToolTip("Pause")

    def _stop_play(self) -> None:
        self._timer.stop()
        buttons.set_icon(self._play_btn, "play")
        self._play_btn.setToolTip("Play the track, one frame every quarter of a second")

    def _tick(self) -> None:
        if self._pos >= len(self._frames) - 1:
            self._stop_play()
            return
        self._go(self._pos + 1)
        if self._pos >= len(self._frames) - 1:
            self._stop_play()

    # ── channel, source and brightness ──────────────────────────────────────────────────────────────────────

    def _refresh_channels(self) -> None:
        """The *Image channel* list. With *Match figure* on it is on the page's Channel where that has an image. Otherwise
        it keeps the choice made here when it is still offered, and else takes the page's own."""
        offered = popup_channels(self.ctx)
        keep = image_channel(self._channel)
        figure = chosen(self.ctx).channel.lower()
        figure = next((c for c in offered if c.lower() == figure), "")
        match = self._matching()
        self._show_match(match, figure)
        listed = [self._channel.itemData(i) for i in range(self._channel.count())] == offered
        if listed and keep and not (match and figure):
            return
        want = figure if (match and figure) or keep not in offered else keep
        fill_image_channels(self._channel, offered, want)

    def _matching(self) -> bool:
        return self.ctx.state.feature_slice("tracking").viewer_match_channel

    def _show_match(self, match: bool, figure: str) -> None:
        """The switch as the state has it, and the list disabled while it is on, saying why on hover and, on a phone, on
        a tap (``ui/controls/reason_tap``)."""
        self._match.setChecked(match)
        self._channel.setEnabled(not match)
        reason = "" if not match else MATCH_TIP if figure else NO_IMAGE_TIP
        self._channel.setProperty(REASON_PROPERTY, reason)
        self._channel.setToolTip(reason or IMAGE_CHANNEL_TIP)
        if match:
            reason_tap.watch(self._channel)

    def follow_figure(self) -> None:
        """The page's Channel, the dataset's channels or the switch may have changed. A picture that moves to another
        channel is read again, once; one that stays is left alone."""
        before = self._channel_name()
        self._refresh_channels()
        if self._channel_name() != before:
            self._on_choice()

    def _on_match(self, on: bool) -> None:
        self.ctx.state.feature_slice("tracking").viewer_match_channel = on
        self.follow_figure()

    def _on_choice(self, *_args) -> None:
        """Image channel or Image source changed: what was loading is abandoned and the track's frames are read again."""
        if not self._frames:
            return
        self._bump()
        self._override = None                        # a typed range was for the pixels it was typed against
        self._brightness.forget()
        self._loaded = {}
        self._rebuild_thumb_icons_plain()
        self._start_load()
        self._show_frame()

    def _rebuild_thumb_icons_plain(self) -> None:
        px = _viewer_phone.thumb_px(self._phone)
        for t, frame in zip(self._thumbs, self._frames):
            t.setIcon(QIcon(_tile(px, hatched=frame is None)))

    def _window(self) -> tuple[float, float] | None:
        if self._override is not None:
            return self._override
        loaded = [v for v in self._loaded.values() if v.crop is not None]
        return film_compute.track_window([v.crop for v in loaded], [v.valid for v in loaded])

    def _on_dragged(self, lo: float, hi: float) -> None:
        self._override = (lo, hi)
        self._paint_loaded(everything=True)

    def _on_committed(self, lo: float, hi: float) -> None:
        """A range typed, or a handle let go: a drag has drawn that one already."""
        if self._override != (lo, hi):
            self._on_dragged(lo, hi)
        else:
            self._brightness.show_range(self._override)      # a box may spell it another way

    def _window_when_read(self) -> tuple[float, float] | None:
        """The range in force: the one set, else the track's once every frame is read. Until then there is none to give
        a box nobody typed in (the frames read so far, or another source's, would pin its end)."""
        return self._window() if self._override is not None or self._complete() else None

    def _auto_range(self) -> None:
        self._override = None
        self._paint_loaded(everything=True)

    def _brightness_text(self) -> None:
        window = self._window()
        loaded = [v for v in self._loaded.values() if v.crop is not None]
        self._brightness.set_extent(film_compute.track_extent([v.crop for v in loaded], [v.valid for v in loaded]))
        self._brightness.show_range(window, keep_typing=True)
        if window is None:
            if self._missing or self._complete():
                self._brightness.say("Brightness: no frames to read.")
            else:
                self._brightness.say("Brightness: reading the track…")
            return
        lo, hi = f"{round(window[0]):,}", f"{round(window[1]):,}"
        if self._override is not None:
            self._brightness.say(f"Brightness: the range you set ({lo} to {hi}) for the whole track.")
        elif self._complete():
            self._brightness.say(f"Brightness: one range for the whole track ({lo} to {hi}), "
                                     f"so a brighter frame is a brighter cell.")
        else:
            self._brightness.say("Brightness: reading the track…")

    # ── loading ─────────────────────────────────────────────────────────────────────────────────────────────

    def _channel_name(self) -> str:
        return image_channel(self._channel)

    def _source_name(self) -> str:
        return str(self._source.currentData() or "Raw")

    def _images_message(self) -> str:
        """The sentence for a Raw source whose archive is not there, or an empty string."""
        if self._source_name() != "Raw" or self._well is None:
            return ""
        in_dir = self.ctx.state.dataset.in_dir
        if in_dir is None:
            return f"The images for {self._well} were not found: this dataset was opened without its images."
        if not (Path(in_dir) / f"{self._well}.zip").exists():
            return f"The images for {self._well} were not found: {self._well}.zip is not in {in_dir}."
        return ""

    def _key(self, frame, side: int | None = None) -> tuple:
        return (self._well, frame.fov, frame.timepoint, frame.nucleus_id, self._channel_name(), self._source_name(),
                self._side if side is None else side, self._z.view, self._z.plane)

    def _gaps(self) -> list[int]:
        return [i for i, f in enumerate(self._frames) if f is None]

    def _complete(self) -> bool:
        return all(f is None or i in self._loaded for i, f in enumerate(self._frames))

    def _start_load(self) -> None:
        self._loaded = {}
        self._remaining = []
        self._in_flight = False
        self._sync_z()
        self._missing = self._images_message()
        self._pop_btn.setEnabled(not self._missing or self._popout is not None)
        self._update_open_button()
        self._load_relative_images()
        if not self._frames or self._missing or not self._channel_name():
            self._update_note()
            self._brightness_text()
            self._show_frame()
            return
        for i, frame in enumerate(self._frames):
            if frame is None:
                continue
            hit = self._lru.get(self._key(frame))
            if hit is not None:
                self._lru.move_to_end(self._key(frame))
                self._loaded[i] = hit
        skip = set(self._gaps()) | set(self._loaded)
        self._remaining = film_compute.load_order(len(self._frames), max(self._pos, 0), skip)
        if self._loaded:
            self._paint_loaded(everything=True)
        else:
            self._update_note()
            self._brightness_text()
        self._next_batch()

    def _next_batch(self) -> None:
        if self._in_flight or not self._remaining:
            return
        batch = self._remaining[:LOAD_BATCH]
        del self._remaining[:LOAD_BATCH]
        frames = [self._frames[i] for i in batch]
        request = self._request
        ctx, cache, well = self.ctx, self._frame_cache, self._well
        channel, source, side, z = self._channel_name(), self._source_name(), self._side, self._z

        def job():
            return _film_load.load_frames(ctx, cache, well, frames, channel, source, side, z)

        def done(result) -> None:
            self._on_batch(request, batch, result)

        def failed(message: str) -> None:
            log.error("Tracking: frames of track %s of %s could not be read: %s", self._track_id, well, message)
            self._on_batch(request, batch, [
                Loaded(f, None, None, None, f"The frame could not be read ({message}).", final=False) for f in frames])

        self._in_flight = True
        self._bridge = run_off_thread(job, on_done=done, on_failed=failed)

    def _on_batch(self, request: int, batch: list[int], results) -> None:
        """Paint a batch that has landed. A result that is not ``final`` (a frame that raised, a scan that failed or was
        cut short, an image that would not decode) is shown with its sentence but not kept in the cache: it says nothing
        about whether the next read will fail, and a kept one would answer every return to the track until the dataset was
        loaded again. ``on_failed`` is reached only when the job itself raises outside a frame, which ``load_frames``
        no longer lets one bad frame do; it fails the whole batch."""
        if request != self._request or not shiboken6.isValid(self):
            return                                        # abandoned: a later request owns the viewer now
        self._in_flight = False
        for i, loaded in zip(batch, results):
            self._loaded[i] = loaded
            self._remember(loaded)
        self._paint_loaded(new=set(batch))
        self._next_batch()

    # ── painting ────────────────────────────────────────────────────────────────────────────────────────────

    def _paint_loaded(self, *, new=(), everything: bool = False) -> None:
        """Draw what has loaded. While frames are still arriving each new thumbnail is drawn with the range so far; once
        the last has landed the range is final and every thumbnail is drawn again with it, once."""
        window = self._window()
        done = self._complete()
        if window is not None:
            for i in (self._loaded if everything or done else new):
                loaded = self._loaded.get(i)
                if loaded is not None and loaded.crop is not None and i < len(self._thumbs):
                    image = _compose(loaded.frame, loaded.crop, loaded.mask_crop, window,
                                     self.state_of(loaded.frame) or link_state_compute.NEITHER,
                                     self._icon_size(self._thumbs[i], loaded.crop), loaded.style)
                    self._thumbs[i].setIcon(QIcon(QPixmap.fromImage(image)))
        self._update_note()
        self._brightness_text()
        self._show_frame()

    def _frame_size(self) -> int:
        """The side the frame on show is drawn at: the size its label shows it."""
        return film_compute.draw_size(self._side, self._frame.display_px())

    @staticmethod
    def _icon_size(button: QToolButton, crop) -> int:
        """The side a thumbnail's or a card's picture is drawn at: the size its icon is shown."""
        return film_compute.draw_size(np.shape(crop)[0], button.iconSize().width() * button.devicePixelRatioF())

    def _sync_z(self) -> None:
        """Resolve which image of its stack the frames are now (:func:`z_note_compute.track_z`) and put the Z bar in the state
        that allows: shown for a whole-volume run only, holding the planes the files hold, with no *As measured* entry (a
        volume has no single measured image)."""
        self._syncing_z = True                      # opening on the middle plane sets the shared view, which this hears
        try:
            self._z = track_z(self.ctx)
        finally:
            self._syncing_z = False
        volume = self._z.volume
        self._z_bar.sync(stacks=volume, depth=self._z.depth if volume else 0, numbers=self._z.numbers, total=self._z.total)
        sync_measured_entry(self._z_bar, None, reason=NO_MEASURED_IMAGE if volume else "", hidden=True)
        sync_phone_show(self.ctx.widgets.get_or_none(PHONE_SHOW_KEY), self._z_bar)      # *Show* in the phone's Controls sheet
        self._sv.sync()

    def z_bar(self) -> ZBar:
        """The Z bar (hidden unless the run measured whole volumes)."""
        return self._z_bar

    def _on_z_view(self, view: ZView) -> None:
        """The shared Z view changed (a bar chose a plane or projection): read the track's frames again at it (the cache is
        keyed on it, so stepping back is not a read)."""
        if not self._syncing_z and is_volume(self.ctx) and self._frames and view != self._z.view:
            self._bump()
            self._start_load()

    def _z_note(self) -> str:
        """Which image of a stack the track's frames are (the run's, ``As measured · max of 11 planes``); empty for a 2-D
        dataset. Said from the frame on show, or the track's first, for the field the track lives in."""
        on_show = self._frames[self._pos] if 0 <= self._pos < len(self._frames) else None
        shown = on_show if on_show is not None else next((f for f in self._frames if f is not None), None)
        if shown is None or self._well is None or not self._channel_name():
            return ""
        return measured_z_note(self.ctx, self._well, shown.fov, shown.timepoint, self._channel_name(), self._z)

    def _update_note(self) -> None:
        lines = []
        if self._frames and not self._missing:
            total = sum(f is not None for f in self._frames)
            loaded = sum(1 for i in self._loaded if self._frames[i] is not None)
            if loaded < total:
                lines.append(f"Loading frames: {loaded} of {total}. The frame on show loads first, then its neighbours.")
        shown = self._loaded.get(self._pos)
        if shown is not None and shown.crop is not None and shown.problem:   # an image whose outline would not decode
            lines.append(shown.problem)
        z_note = self._z_note()
        if z_note:                                   # once for the page, not once per film
            lines.append(z_note)
        gaps = [self._timepoints[i] for i in self._gaps()]
        if gaps:
            joined = ", ".join(gaps)
            lines.append(f"Hatched: {joined} has no image for this field." if len(gaps) == 1
                         else f"Hatched: {joined} have no image for this field.")
        self._note.setText("\n".join(lines))

    def _show_empty(self) -> None:
        self._title.setText("Track")
        self._facts.setText("")
        self._note.setText("")
        self._position.setText("")
        self._brightness.say("")
        self._frame.set_message("")

    def _show_frame(self) -> None:
        """The frame under the scrubber: its picture, or the sentence that stands in for it."""
        self._update_note()                               # the note names a problem of the frame now on show
        if not self._frames or not 0 <= self._pos < len(self._frames):
            return
        tp, frame = self._timepoints[self._pos], self._frames[self._pos]
        if frame is None:
            self._frame.set_message(f"No image at {tp} ({self._time_text(self._pos)}).\n{_GAP_SENTENCE}", dashed=True)
            return
        if self._missing:
            self._frame.set_message(f"{self._missing}\n{_TABLES_ONLY}")
            return
        loaded = self._loaded.get(self._pos)
        window = self._window()
        if loaded is None or window is None and loaded.crop is not None:
            self._frame.set_message("Loading…")
            return
        if loaded.crop is None:
            self._frame.set_message(loaded.problem)
            return
        state = self.state_of(loaded.frame)
        caption, short = f"{tp} · {self._time_text(self._pos)}", str(tp)
        if state is not None and state != link_state_compute.NEITHER:
            word = f" · {link_state_compute.WORDS[state]}"          # the colour is never the only signal
            caption, short = caption + word, short + word
        if self._sv.active():
            native = _compose(loaded.frame, loaded.crop, loaded.mask_crop, window, state or link_state_compute.NEITHER,
                              self._side, loaded.style)
            self._sv.show(native, loaded, caption, self.state_text(loaded.frame), short)
            return
        image = _compose(loaded.frame, loaded.crop, loaded.mask_crop, window, state or link_state_compute.NEITHER,
                         self._frame_size(), loaded.style)
        bar = film_compute.scale_bar(self._um_per_px, self._side)
        self._frame.set_image(image, caption, None if bar is None else (bar[0], bar[1], self._side),
                              self.state_text(loaded.frame), short=short)

    # ── actions ─────────────────────────────────────────────────────────────────────────────────────────────

    def _update_open_button(self) -> None:
        """*Open in Segmentation* is for a cell under the scrubber, whose images are there: at a gap, with no track on show
        and with the images missing it is disabled, and its tooltip says which. *Open in 3-D view* follows it, and is not
        offered in phone layout."""
        btn = self._open_btn
        if btn is None:
            return
        cell = self.current_cell()
        btn.setEnabled(cell is not None and not self._missing)
        if self._open_3d_btn is not None:
            desk = bool(self.ctx.features.query("view_3d.can_open", self.ctx, default=False))
            self._actions.set_offered(self._open_3d_btn, desk)
            self._open_3d_btn.setEnabled(cell is not None and not self._missing)
        if cell is None:
            tip = "There is no cell at this frame to open."
        elif self._missing:
            tip = "The images are not available, so there is no field to open."
        else:
            tip = "Open this timepoint's whole field in Image Browser → Segmentation, with the cell outlined"
        btn.setToolTip(tip)

    def open_in_segmentation(self) -> None:
        """Open the cell under the scrubber in Image Browser → Segmentation (the ``image_browser.show_cell`` service),
        at the scrubber's timepoint. The service reports its own error; this adds the one sentence that the cell was not
        opened."""
        cell = self.current_cell()
        if cell is None or self._well is None:
            return
        fov, timepoint, nucleus_id = cell
        shown = self.ctx.features.query("image_browser.show_cell", self.ctx, self._well, fov, timepoint, str(nucleus_id), default=False)
        if not shown:
            self.ctx.notify.set_status("The cell could not be opened in Segmentation.")

    def open_in_3d(self) -> None:
        """Open the frame on show in the 3-D view: Segmentation is put on the field with the cell focused (the
        ``image_browser.show_cell`` service), and the 3-D view opens on what Segmentation shows (``view_3d.open``), in the film's
        channel."""
        cell = self.current_cell()
        if cell is None or self._well is None:
            return
        fov, timepoint, nucleus_id = cell
        shown = self.ctx.features.query("image_browser.show_cell", self.ctx, self._well, fov, timepoint, str(nucleus_id), default=False)
        opened = shown and self.ctx.features.query("view_3d.open", self.ctx, self._channel_name(), default=False)
        if not opened:
            self.ctx.notify.set_status("The cell could not be opened in the 3-D view.")

    def pop_out(self) -> None:
        """Move the viewer into a non-modal window of its own; closing the window puts it back in the Detail tab."""
        if self._popout is not None or not self._frames:
            return
        from review.core import inspector_service

        inspector_service.forget_detail(self.ctx, self)      # no page takes it out of its window
        self._popout = TrackViewerWindow(self.ctx.window, self)
        self._popout.show()
        inspector_service.sync_hint(self.ctx)                # "No track selected" would be untrue of the tab now

    def _popped_back(self) -> None:
        """The pop-out window closed: the viewer goes back to the Detail tab, if a track is still on show."""
        self._popout = None
        self.setParent(self.ctx.window)
        self.hide()
        from review.core import inspector_service

        if self.focused_track() is None:
            inspector_service.sync_hint(self.ctx)             # nothing to put back: the Detail tab says how to pick
            return
        page = self.ctx.widgets.get_or_none("_tr_page")
        if inspector_service.serves(self.ctx, page):
            inspector_service.show_detail(self.ctx, self, "Track", anchor=page)
        else:                                             # the Detail tab on screen is another page's
            inspector_service.file_detail(self.ctx, "Tracking", self)


class TrackViewerWindow(QDialog):
    """The pop-out: a non-modal ``QDialog`` owned by the app's window, as the Nanowells page's pop-out is (a plain
    ``QWidget`` with the ``Qt.Window`` flag dropped behind the app on Windows). It is shown, never ``exec()``-ed."""

    def __init__(self, parent, viewer: TrackViewer) -> None:
        super().__init__(parent)
        self.setModal(False)
        self.setWindowFlags(self.windowFlags() | Qt.WindowMinMaxButtonsHint)
        self.setWindowTitle(viewer._title.text())
        self._viewer = viewer
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(viewer)
        viewer.show()
        self.resize(420, 640)
        self.setAttribute(Qt.WA_DeleteOnClose, True)

    def _release(self) -> None:
        viewer, self._viewer = self._viewer, None
        if viewer is not None and shiboken6.isValid(viewer):
            self.layout().removeWidget(viewer)
            viewer._popped_back()

    def done(self, result) -> None:  # noqa: N802 — Qt naming
        self._release()
        super().done(result)

    def closeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        self._release()
        super().closeEvent(event)
