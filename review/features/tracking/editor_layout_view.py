"""The editor's three-frame strip and the right-hand column, laid out so the pictures are the shape of the image (row U26).

A box layout cannot give a picture the shape of its image: a view stretches to the room it is given and the picture is
fitted inside it, which left a gutter of the canvas color either side of every frame. :class:`StripBox` places its four
children itself from :func:`strip_compute.strip_geometry`, which is worked out with no widget: the middle frame as large as the
height allows (else the width), the two neighbours beside it, all centred in the strip's height (rising only as far as the
legend needs), and the free column under the previous pane for the legend. The picture area of each pane is then the image's own shape, within the few pixels ``fitInView`` leaves free. The
header's layout control (key ``V``) switches the strip to three frames of one size and back; the choice is a preference,
``tracking/editor_equal_frames`` (``core.app_settings``), so the editor opens the way it was last left.

Captions come first: a long caption wraps, so the strip asks each pane how tall its caption is at the width the first pass gave
it, takes the tallest, and places the panes again so every picture starts on one line.

:class:`InspectorColumn` is the 280 px right-hand column the cell inspector is mounted in (:meth:`TrackEditor.inspector_slot`).
It is hidden while its slot is empty, so a window with no inspector shows no empty panel. The column draws nothing of its own:
the inspector in it takes the look of the app's right-hand dock (``editor_inspector_view``, row U35). It stays
``Metrics.cell_inspector_w`` wide rather than the docks' ``Metrics.dock_w``, because the wider column would take the middle frame
under the size the strip is held to on a 1440 x 900 screen (the numbers are beside the metric in ``ui.theme``).

:class:`EditorBody` places the strip, the inspector column, the lineage band, the frame bar and the frame bar's jumps
(``FrameBar.jump_row``) in two columns (row U39), from :func:`body_rects`, which is worked out with no widget. The left column is
the strip's: the strip, the band under it and the frame bar under that, all three one width, so the band's time axis (the
slider's) runs to the strip's right edge. The right column is the inspector's width: the inspector runs down beside the strip
and the band, and the jumps and the auto-advance switch sit under it, stacked, beside the frame bar. A body of two columns
rather than rows lets each column spend its own height: the jumps' three lines come out of the inspector's height, never the
strip's. With the inspector folded (or no inspector), the strip takes the whole width and the band and the bar stay as wide as
they were, with the jumps in the inspector's width beside them, so folding gives the strip room and changes neither the band's
axis nor the strip's height. With the band folded too there is no room beside the bar for three lines, so the jumps go on one
line at the bar's right end (``FrameBar.set_jumps_inline``): no band is on show for the shorter slider to cost, and a
second line would cost the strip its height.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from core import app_settings as settings
from review.features.tracking import strip_compute
from ui import metrics, theme

STRIP_NAME = "TrackEditorStrip"
LEGEND_PANEL_NAME = "TrackEditorLegendPanel"
INSPECTOR_COLUMN_NAME = "TrackEditorInspectorColumn"
INSPECTOR_SLOT_NAME = "TrackEditorInspectorSlot"
BODY_NAME = "TrackEditorBody"
#: The preference that keeps the strip's layout: ``True`` for three frames of one size.
EQUAL_FRAMES_KEY = "tracking/editor_equal_frames"


def equal_frames_chosen() -> bool:
    """Whether the strip was last left with its three frames one size (the default is the middle frame large)."""
    return str(settings.app_settings().value(EQUAL_FRAMES_KEY, False)).lower() in ("true", "1")


def set_equal_frames_chosen(on: bool) -> None:
    settings.app_settings().setValue(EQUAL_FRAMES_KEY, bool(on))


class MiddleFrame(QWidget):
    """The frame being edited: its caption over the canvas."""

    def __init__(self, caption: QLabel, canvas: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.caption, self.canvas = caption, canvas
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(theme.Spacing.xs)
        caption.setParent(self)
        canvas.setParent(self)
        caption.setWordWrap(True)
        lay.addWidget(caption)
        lay.addWidget(canvas, 1)

    def caption_height_for(self, width: int) -> int:
        return self.caption.heightForWidth(width)

    def set_caption_height(self, height: int) -> None:
        self.caption.setFixedHeight(height)


class LegendPanel(QWidget):
    """The legend and the line that reads the cell under the pointer, in the free column under the previous pane. Built so it
    can be taken out of the strip and mounted elsewhere (the inspector's summary), which is why it holds both."""

    def __init__(self, legend: QWidget, readout: QLabel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(LEGEND_PANEL_NAME)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(theme.Spacing.sm)
        legend.setParent(self)
        readout.setParent(self)
        lay.addWidget(legend)
        lay.addWidget(readout)
        lay.addStretch(1)


class StripBox(QWidget):
    """previous | current | next and the legend column, placed from ``strip_compute.strip_geometry`` (see the module docstring)."""

    laidOut = Signal()

    def __init__(self, previous, current, following, legend, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(STRIP_NAME)
        self._parts = (previous, current, following)
        self._legend = legend
        for part in (*self._parts, legend):
            part.setParent(self)
        self._aspect = 1.0
        self._extra = 0
        self._equal = False
        self._placing = False

    def set_equal(self, on: bool) -> None:
        """Lay the three frames out one size (``True``) or the middle frame large (``False``)."""
        if bool(on) != self._equal:
            self._equal = bool(on)
            self._place()

    def is_equal(self) -> bool:
        return self._equal

    def set_aspect(self, aspect: float) -> None:
        """The image's width over its height (``1.0`` with no image): the pictures take this shape."""
        aspect = aspect if aspect > 0 else 1.0
        if abs(aspect - self._aspect) > 1e-6:
            self._aspect = aspect
            self._place()

    def aspect(self) -> float:
        return self._aspect

    def relayout(self) -> None:
        """A caption changed (its words may take another line): place the pictures again."""
        self._place()

    def caption_extra(self) -> int:
        """The height above each picture (caption and the space under it)."""
        return self._extra

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        return QSize(metrics.chars_width(self, 90), metrics.chars_width(self, 40))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        return QSize(metrics.chars_width(self, 40), metrics.chars_width(self, 20))

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        self._place()

    def _place(self) -> None:
        if self._placing or self.width() <= 0 or self.height() <= 0:
            return
        self._placing = True
        try:
            gap, line = theme.Spacing.sm, self.fontMetrics().lineSpacing()
            layout = strip_compute.strip_geometry(self.width(), self.height(), self._aspect, line + theme.Spacing.xs, gap,
                                                  self._equal)
            rects = (layout.previous, layout.current, layout.following)
            tallest = max([line, *(part.caption_height_for(rect[2]) for part, rect in zip(self._parts, rects))])
            self._extra = tallest + theme.Spacing.xs
            legend_w = layout.previous[2]
            legend_h = (self._legend.heightForWidth(legend_w) if self._legend.hasHeightForWidth()
                        else self._legend.sizeHint().height())
            layout = strip_compute.strip_geometry(self.width(), self.height(), self._aspect, self._extra, gap, self._equal,
                                                  max(legend_h, 0))
            for part, rect in zip(self._parts, (layout.previous, layout.current, layout.following)):
                part.set_caption_height(tallest)
                part.setGeometry(*rect)
            self._legend.setGeometry(*layout.legend)
            self._legend.setVisible(layout.legend[3] > self.fontMetrics().height() and layout.legend[2] > 0)
        finally:
            self._placing = False
        self.laidOut.emit()


class _Slot(QWidget):
    """Where the inspector is added: its layout takes any widget. Tells the column when it gains or loses one."""

    changed = Signal()

    def childEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().childEvent(event)
        if event.type() in (QEvent.ChildAdded, QEvent.ChildRemoved):
            self.changed.emit()


class InspectorColumn(QFrame):
    """The right-hand column: a slot a cell inspector is added to, shown when it holds something and the header toggle is on."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(INSPECTOR_COLUMN_NAME)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.slot = _Slot(self)
        self.slot.setObjectName(INSPECTOR_SLOT_NAME)
        slot_lay = QVBoxLayout(self.slot)
        slot_lay.setContentsMargins(0, 0, 0, 0)
        slot_lay.setSpacing(theme.Spacing.sm)
        lay.addWidget(self.slot)
        self._wanted = True
        self.slot.changed.connect(self.refresh)
        self.refresh()

    def has_content(self) -> bool:
        return bool(self.slot.findChildren(QWidget, options=Qt.FindDirectChildrenOnly))

    def wanted(self) -> bool:
        return self._wanted

    def set_wanted(self, wanted: bool) -> None:
        """The header toggle: show the column (when it holds something) or hide it."""
        self._wanted = bool(wanted)
        self.refresh()

    def refresh(self) -> None:
        self.setVisible(self._wanted and self.has_content())


# ── the body: the strip's column and the inspector's (row U39) ───────────────────────────────────────────────────────────

#: Where the jumps go (:func:`jumps_place`).
UNDER_INSPECTOR, BESIDE_BAND, INLINE = "under_inspector", "beside_band", "inline"

Rect = tuple[int, int, int, int]


def jumps_place(column_w: int, side_w: int, band_open: bool) -> str:
    """Where the frame bar's jumps go: under the inspector column while it is open (*column_w*, its width now, at least the
    inspector's width *side_w*), beside the band and the bar while the inspector is folded or absent and the band is open,
    and on the bar's own row otherwise."""
    if column_w >= side_w:
        return UNDER_INSPECTOR
    return BESIDE_BAND if band_open else INLINE


@dataclass(frozen=True)
class BodyRects:
    """``(x, y, width, height)`` of each part; ``band`` and ``jumps`` are ``None`` when not placed by the body."""

    strip: Rect
    column: Rect | None
    band: Rect | None
    bar: Rect
    jumps: Rect | None


def body_rects(width: int, height: int, *, place: str, column_w: int, side_w: int, band_h: int, bar_h: int, jumps_h: int,
               gap_x: int, gap_y: int) -> BodyRects:
    """The parts of the body for a body of *width* x *height*, the jumps in *place* (:func:`jumps_place`). *column_w* is the
    inspector column's width (0 when hidden), *side_w* the inspector's open width, *band_h* the band's height (0 when folded),
    *bar_h* the frame bar's and *jumps_h* the stacked jumps'. The band and the bar are one width, the strip's column's,
    whatever the inspector does; see the module docstring."""
    lower = bar_h + (band_h + gap_y if band_h else 0)
    if place == UNDER_INSPECTOR:
        main = max(width - column_w - gap_x, 0)
        right = main + gap_x
        column = (right, 0, column_w, max(height - jumps_h - gap_y, 0))
        jumps = (right, height - jumps_h, column_w, jumps_h)
        strip = (0, 0, main, max(height - lower - gap_y, 0))
    else:
        beside = column_w + gap_x if column_w else 0
        strip = (0, 0, max(width - beside, 0), max(height - lower - gap_y, 0))
        column = (width - column_w, 0, column_w, strip[3]) if column_w else None
        if place == BESIDE_BAND:
            main = max(width - side_w - gap_x, 0)
            jumps = (main + gap_x, height - min(jumps_h, lower), side_w, min(jumps_h, lower))
        else:
            main, jumps = width, None
    band = (0, height - lower, main, band_h) if band_h else None
    bar = (0, height - bar_h, main, bar_h)
    return BodyRects(strip, column, band, bar, jumps)


class EditorBody(QWidget):
    """The strip, the inspector column, the lineage band and the frame bar with its jumps, placed from :func:`body_rects` (see
    the module docstring). It lays itself out again whenever one of them shows, hides or asks for another size: the band
    folding, the inspector folding (its column's width hint changes), the bar's readout growing a digit."""

    def __init__(self, strip: QWidget, column: InspectorColumn, band: QWidget, bar, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(BODY_NAME)
        self._strip, self._column, self._band, self._bar = strip, column, band, bar
        for part in (strip, column, band, bar):
            part.setParent(self)
            part.installEventFilter(self)
        self._place_now = UNDER_INSPECTOR
        self._placing = False

    def jumps_place(self) -> str:
        """Where the jumps are now (:data:`UNDER_INSPECTOR`, :data:`BESIDE_BAND` or :data:`INLINE`)."""
        return self._place_now

    def _column_w(self) -> int:
        if self._column.isHidden():
            return 0
        return max(self._column.sizeHint().width(), self._column.minimumSizeHint().width())

    def _side_w(self) -> int:
        return theme.Metrics.cell_inspector_w

    def _band_h(self) -> int:
        return 0 if self._band.isHidden() else self._band.height()

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        return self._hint(self._strip.sizeHint())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        return self._hint(self._strip.minimumSizeHint())

    def _hint(self, strip: QSize) -> QSize:
        gap_x, gap_y = theme.Spacing.sm, theme.Spacing.xs
        width = strip.width() + gap_x + self._side_w()
        band = self._band_h()
        return QSize(width, strip.height() + gap_y + (band + gap_y if band else 0) + self._bar.sizeHint().height())

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 — Qt naming
        if event.type() in (QEvent.Show, QEvent.Hide, QEvent.LayoutRequest):
            self._place()
        return False

    def event(self, event) -> bool:
        if event.type() == QEvent.LayoutRequest:
            self._place()
        return super().event(event)

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        self._place()

    def _place(self) -> None:
        if self._placing:
            return
        self._placing = True
        try:
            place = jumps_place(self._column_w(), self._side_w(), self._band_h() > 0)
            jump_row = self._bar.jump_row
            if place != self._place_now or (place == INLINE) != self._bar.jumps_inline():
                self._place_now = place
                self._bar.set_jumps_inline(place == INLINE)
                if place != INLINE:
                    jump_row.setParent(self)
                    jump_row.installEventFilter(self)
                    jump_row.show()
                self.updateGeometry()
            rects = body_rects(self.width(), self.height(), place=place, column_w=self._column_w(), side_w=self._side_w(),
                               band_h=self._band_h(), bar_h=self._bar.sizeHint().height(),
                               jumps_h=jump_row.sizeHint().height(), gap_x=theme.Spacing.sm, gap_y=theme.Spacing.xs)
            self._strip.setGeometry(*rects.strip)
            if rects.column is not None:
                self._column.setGeometry(*rects.column)
            if rects.band is not None:
                self._band.setGeometry(*rects.band)
            self._bar.setGeometry(*rects.bar)
            if rects.jumps is not None:
                jump_row.setGeometry(*rects.jumps)
        finally:
            self._placing = False
