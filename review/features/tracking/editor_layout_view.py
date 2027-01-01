"""The editor's three-frame strip and the right-hand column, laid out so the pictures are the shape of the image (row U26).

A box layout cannot give a picture the shape of its image: a view stretches to the room it is given and the picture is
fitted inside it, which left a gutter of the canvas color either side of every frame. :class:`StripBox` places its three
children itself from :func:`strip_compute.strip_geometry`, which is worked out with no widget: the middle frame as large as the
height allows (else the width), the two neighbours beside it, all centred in the strip's height. The strip holds nothing else:
the key to the outline colors is the cell inspector's *Cells by link state* rows, or a caption line beside the lineage band's
key while the inspector is folded (row U47). The picture area of each pane is then the image's own shape, within the few pixels ``fitInView`` leaves free. The
toolbar's View menu (*Layout*, key ``V``) switches the strip to three frames of one size and back; the choice is a preference,
``tracking/editor_equal_frames`` (``core.app_settings``), so the editor opens the way it was last left.

Captions come first: each pane's caption is one line, cut short with an ellipsis and given whole as its tooltip
(``widgets.elided_label.ElidedLabel``), and the strip asks each pane how tall its caption is at the width the first pass gave
it, measured from the text itself (:func:`caption_height`, never ``QLabel.heightForWidth``, which answers with the fixed
height the strip last set), takes the tallest, and places the panes again so every picture starts on one line. Over the middle
frame's caption is the editor's notice (:class:`MiddleFrame`, rows U45 and U67): what the armed tool wants next, or a question
waiting for its Confirm, or with nothing armed a quiet hint of what to do next, held to two lines and always shown, so its
words never move the pictures (row U69); what already happened is a toast, not a line here. The neighbours keep the same room
empty above their captions, so the three captions and the three pictures still start on one line. When *All equal* puts the
frames in two rows (previous | current over next), the notice moves to the cell under the middle frame, beside next, which
the two rows leave empty anyway, and no pane keeps room above its caption, so the two rows are as tall as the strip allows
and win whenever they draw each frame larger than a row of three, with the lineage band open or folded (rows U72, U79). The strip is never smaller
than :func:`strip_compute.minimum_strip` for a middle frame ``Metrics.editor_min_frame`` on a side (row U57), and that is the
editor window's minimum size through the body.

:class:`InspectorColumn` is the 280 px right-hand column the cell inspector is mounted in (:meth:`TrackEditor.inspector_slot`),
with the inspector's fold handle on its left edge (``editor_toolbar_view.FoldHandle``, row U65): the handle stays when the
inspector folds, so the column is then only the handle, at the window's right edge, and a press opens it again.
It is hidden while its slot is empty, so a window with no inspector shows no empty panel. The column draws nothing of its own:
the inspector in it takes the look of the app's right-hand dock (``editor_inspector_view``, row U35). It stays
``Metrics.cell_inspector_w`` wide rather than the docks' ``Metrics.dock_w``, because the wider column would take the middle frame
under the size the strip is held to on a 1440 x 900 screen (the numbers are beside the metric in ``ui.theme``).

:class:`EditorBody` places the strip, the inspector column, the lineage band and the frame bar in two columns (rows U39, U68),
from :func:`body_rects`, which is worked out with no widget. The right column is the inspector's, and it runs the body's full
height, as the app's Properties sidebar does: its jumps and the auto-advance switch are in the inspector's footer
(``FrameBar.jump_row``, which the editor mounts there while the inspector is open). The left column is the strip's: the strip,
the band under it and the frame bar under that, all three one width, so the band's time axis (the slider's) runs to the
strip's right edge. With the inspector folded the column is its fold handle alone, the strip's column takes the rest of the
width, and the jump row moves to the right end of the frame bar's own line (``FrameBar.set_jumps_inline``), so the jumps are
never out of sight.

The band folds from a handle on its own top edge (:attr:`EditorBody.band_handle`, row U65), a thin strip as wide as the band
directly above it. Folded, the band is gone and the handle stays, directly above the frame bar, where a press opens the band
again.

**The middle frame alone** (:meth:`EditorBody.set_middle_only`, the Cells view on a phone): the neighbours, the inspector
column, the band and its handle are hidden, and the middle frame takes the whole strip, so a phone's width is the picture's.
The body's least size is then the middle frame's own (``Metrics.editor_min_frame`` on a side) and the frame bar.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEvent, QRect, QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from core import app_settings as settings
from review.features.tracking import strip_compute
from review.features.tracking.editor_toolbar_view import (
    BAND_HANDLE_NAME, BAND_HANDLE_TIPS, INSPECTOR_HANDLE_NAME, INSPECTOR_HANDLE_TIPS, FoldHandle,
)
from ui import metrics, theme

STRIP_NAME = "TrackEditorStrip"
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


def caption_height(label: QLabel, width: int) -> int:
    """How tall *label* is with its own text at *width*, from the text and the font (``QFontMetrics.boundingRect`` with word
    wrap when the label wraps), never from ``QLabel.heightForWidth``: once a height is fixed, that answers with the fixed height,
    so a caption made two lines tall once was measured two lines tall for good and the middle frame never grew back (row U54)."""
    label.ensurePolished()
    font = label.fontMetrics()
    margins = label.contentsMargins()
    inner = max(width - margins.left() - margins.right() - 2 * label.margin(), 1)
    flags = Qt.TextWordWrap if label.wordWrap() else Qt.TextSingleLine
    text_h = font.boundingRect(QRect(0, 0, inner, 1 << 20), int(flags), label.text() or " ").height()
    return max(text_h, font.height()) + margins.top() + margins.bottom() + 2 * label.margin()


class MiddleFrame(QWidget):
    """The frame being edited: the editor's notice (rows U45, U67), its one-line caption, and the canvas, one under another."""

    def __init__(self, notice: QWidget, caption: QLabel, canvas: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.notice, self.caption, self.canvas = notice, caption, canvas
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(theme.Spacing.xs)
        for part in (notice, caption, canvas):
            part.setParent(self)
        lay.addWidget(notice)
        lay.addWidget(caption)
        lay.addWidget(canvas, 1)

    def set_bare(self, on: bool) -> None:
        """Hide the notice and the caption (``True``: the middle frame alone, on a phone, where the page's status line says
        what a click does and the frame bar names the frame), or show them again."""
        self.notice.setVisible(not on)
        self.caption.setVisible(not on)

    def notice_height(self) -> int:
        """The room the notice takes over the caption: its held height (the same whatever it says, and it always shows, row
        U69) and the gap under it."""
        if self.notice.isHidden():
            return 0
        return self.notice.heightForWidth(max(self.width(), 1)) + theme.Spacing.xs

    def caption_height_for(self, width: int) -> int:
        return caption_height(self.caption, width)

    def set_caption_height(self, height: int) -> None:
        self.caption.setFixedHeight(height)

    def set_top_room(self, height: int) -> None:
        """The middle frame's own notice is the room above its caption (the neighbours leave it empty)."""

    def set_notice_room(self, strip: QWidget, rect: tuple[int, int, int, int] | None) -> None:
        """Hold the notice over the caption (*rect* ``None``), or place it in *strip* at *rect*, the cell beside the next
        frame that *All equal*'s two rows leave empty (row U79). It is shown either way: it never hides (row U69)."""
        lay = self.layout()
        docked = lay.indexOf(self.notice) >= 0
        shown = not self.notice.isHidden()
        if rect is None:
            if not docked:
                lay.insertWidget(0, self.notice)
                self.notice.setVisible(shown)
            return
        if docked:
            lay.removeWidget(self.notice)
            self.notice.setParent(strip)
            self.notice.setVisible(shown)
        x, y, w, h = rect
        self.notice.setGeometry(x, y, w, max(h - theme.Spacing.xs, 0))

    def notice_floats(self) -> bool:
        """Whether the notice is in the cell beside the next frame rather than over the caption (row U79)."""
        return self.layout().indexOf(self.notice) < 0


class StripBox(QWidget):
    """previous | current | next, placed from ``strip_compute.strip_geometry`` (see the module docstring)."""

    laidOut = Signal()

    def __init__(self, previous, current, following, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(STRIP_NAME)
        self._parts = (previous, current, following)
        for part in self._parts:
            part.setParent(self)
        self._aspect = 1.0
        self._extra = 0
        self._equal = False
        self._stacked = False
        self._middle_only = False
        self._placing = False

    def set_middle_only(self, on: bool) -> None:
        """Show the middle frame alone, across the whole strip (``True``), or the three frames (``False``)."""
        if bool(on) != self._middle_only:
            self._middle_only = bool(on)
            for part in (self._parts[0], self._parts[2]):
                part.setVisible(not self._middle_only)
            self._parts[1].set_bare(self._middle_only)
            self.updateGeometry()
            self._place()

    def is_middle_only(self) -> bool:
        return self._middle_only

    def set_equal(self, on: bool) -> None:
        """Lay the three frames out one size (``True``) or the middle frame large (``False``)."""
        if bool(on) != self._equal:
            self._equal = bool(on)
            self._place()

    def is_equal(self) -> bool:
        return self._equal

    def is_stacked(self) -> bool:
        """Whether *All equal* put the frames in two rows, previous | current over next, with the notice in the cell beside
        next (rows U72, U79)."""
        return self._stacked

    def aspect(self) -> float:
        """The image's width over its height, as :meth:`set_aspect` last set it."""
        return self._aspect

    def set_aspect(self, aspect: float) -> None:
        """The image's width over its height (``1.0`` with no image): the pictures take this shape."""
        aspect = aspect if aspect > 0 else 1.0
        if abs(aspect - self._aspect) > 1e-6:
            self._aspect = aspect
            self.updateGeometry()                     # the body places a bare frame by its shape (EditorBody._place_bare)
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
        """The smallest strip whose middle frame is ``Metrics.editor_min_frame`` on a side (row U57)."""
        line = self.fontMetrics().lineSpacing()
        extra = self._parts[1].notice_height() + line + theme.Spacing.xs
        if self._middle_only:
            side = theme.Metrics.editor_min_frame // 2           # a phone: the frame alone, bare (no notice, no caption)
            return QSize(side, side)
        return QSize(*strip_compute.minimum_strip(theme.Metrics.editor_min_frame, extra, theme.Spacing.sm))

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        self._place()

    def _place(self) -> None:
        if self._placing or self.width() <= 0 or self.height() <= 0:
            return
        self._placing = True
        try:
            if self._middle_only:
                self._stacked = False
                middle = self._parts[1]
                self._extra = 0                              # bare: no notice and no caption over the frame
                middle.set_notice_room(self, None)
                middle.setGeometry(0, 0, self.width(), self.height())
                return
            gap, line = theme.Spacing.sm, self.fontMetrics().lineSpacing()
            top = self._parts[1].notice_height()            # the notice over the middle frame; the neighbours leave it empty
            layout = strip_compute.strip_geometry(self.width(), self.height(), self._aspect, top + line + theme.Spacing.xs,
                                                  gap, self._equal, top)
            rects = (layout.previous, layout.current, layout.following)
            tallest = max([line, *(part.caption_height_for(rect[2]) for part, rect in zip(self._parts, rects))])
            extra = top + tallest + theme.Spacing.xs
            layout = strip_compute.strip_geometry(self.width(), self.height(), self._aspect, extra, gap, self._equal, top)
            self._stacked = layout.stacked
            # In two rows the notice is in the cell beside the next frame, so no pane keeps room for it (row U79).
            self._extra = extra - top if layout.stacked else extra
            self._parts[1].set_notice_room(self, layout.notice)
            for part, rect in zip(self._parts, (layout.previous, layout.current, layout.following)):
                part.set_top_room(0 if layout.stacked else top)
                part.set_caption_height(tallest)
                part.setGeometry(*rect)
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
    """The right-hand column: the inspector's fold handle on its left edge and a slot a cell inspector is added to, shown when
    the slot holds something."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(INSPECTOR_COLUMN_NAME)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.handle = FoldHandle("left", INSPECTOR_HANDLE_TIPS, INSPECTOR_HANDLE_NAME, self)
        lay.addWidget(self.handle)
        self.slot = _Slot(self)
        self.slot.setObjectName(INSPECTOR_SLOT_NAME)
        slot_lay = QVBoxLayout(self.slot)
        slot_lay.setContentsMargins(0, 0, 0, 0)
        slot_lay.setSpacing(theme.Spacing.sm)
        lay.addWidget(self.slot, 1)
        self._wanted = True
        self._suppressed = False
        self.slot.changed.connect(self.refresh)
        self.refresh()

    def has_content(self) -> bool:
        return bool(self.slot.findChildren(QWidget, options=Qt.FindDirectChildrenOnly))

    def wanted(self) -> bool:
        return self._wanted

    def set_wanted(self, wanted: bool) -> None:
        """Show the column (when it holds something) or hide it: the handle's press, with no inspector in the slot."""
        self._wanted = bool(wanted)
        self.refresh()

    def set_suppressed(self, on: bool) -> None:
        """Hide the column whatever it holds (``True``: the middle frame alone), or let :meth:`refresh` decide again."""
        self._suppressed = bool(on)
        self.refresh()

    def refresh(self) -> None:
        self.setVisible(self._wanted and self.has_content() and not self._suppressed)


# ── the body: the strip's column and the inspector's (rows U39, U68) ───────────────────────────────────────────────────

Rect = tuple[int, int, int, int]


@dataclass(frozen=True)
class BodyRects:
    """``(x, y, width, height)`` of each part; ``column``, ``band`` and ``handle`` are ``None`` when not placed by the body."""

    strip: Rect
    column: Rect | None
    band: Rect | None
    bar: Rect
    handle: Rect | None = None


def body_rects(width: int, height: int, *, column_w: int, band_h: int, bar_h: int, gap_y: int, handle_h: int = 0,
               column_gap: int = 0) -> BodyRects:
    """The parts of a body *width* x *height*. *column_w* is the inspector column's width (0 when hidden), *band_h* the band's
    height (0 when folded), *bar_h* the frame bar's, *handle_h* the band's fold handle's (0: none), placed directly above the
    band, or above the bar while the band is folded. *column_gap* is the gap between the strip's column and the inspector's (0:
    the column's own fold handle is that gap). The inspector's column runs the body's full height; the strip, the band's handle,
    the band and the bar are one width, the strip's column's (see the module docstring)."""
    lower = bar_h + gap_y + band_h + handle_h if handle_h else bar_h + (band_h + gap_y if band_h else 0)
    main = max(width - column_w - (column_gap if column_w else 0), 0)
    column = (width - column_w, 0, column_w, height) if column_w else None
    strip = (0, 0, main, max(height - lower - gap_y, 0))
    band = (0, height - bar_h - gap_y - band_h, main, band_h) if band_h else None
    bar = (0, height - bar_h, main, bar_h)
    handle = (0, height - lower, main, handle_h) if handle_h else None
    return BodyRects(strip, column, band, bar, handle)


class EditorBody(QWidget):
    """The strip, the inspector column, the lineage band and the frame bar, placed from :func:`body_rects` (see the module
    docstring). It lays itself out again whenever one of them shows, hides or asks for another size: the band folding, the
    inspector folding (its column's width hint changes), the bar's readout growing a digit."""

    def __init__(self, strip: QWidget, column: InspectorColumn, band: QWidget, bar, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(BODY_NAME)
        self._strip, self._column, self._band, self._bar = strip, column, band, bar
        #: The band's fold handle, on the band's top edge (row U65).
        self.band_handle = FoldHandle("top", BAND_HANDLE_TIPS, BAND_HANDLE_NAME, self)
        for part in (strip, column, band, bar):
            part.setParent(self)
            part.installEventFilter(self)
        self._placing = False
        self._middle_only = False
        self._header: QWidget | None = None              # the editor's header, laid out here on a phone (set_header)

    def set_header(self, header: QWidget | None) -> None:
        """Lay *header* out inside the body (the middle frame alone, on a phone: :meth:`_place_bare`), or give it back
        (``None``: the editor's own layout holds it again)."""
        if header is self._header:
            return
        if self._header is not None:
            self._header.removeEventFilter(self)
        self._header = header
        if header is not None:
            header.setParent(self)
            header.installEventFilter(self)
            header.show()
        self.updateGeometry()
        self._place()

    def header(self) -> QWidget | None:
        return self._header

    def set_middle_only(self, on: bool) -> None:
        """Show the middle frame alone (see the module docstring), or everything again."""
        on = bool(on)
        if on == self._middle_only:
            return
        self._middle_only = on
        self._strip.set_middle_only(on)
        self._column.set_suppressed(on)
        self.band_handle.setVisible(not on)
        is_open = getattr(self._band, "is_open", None)
        self._band.setVisible(not on and (is_open() if callable(is_open) else True))
        self.updateGeometry()
        self._place()

    def is_middle_only(self) -> bool:
        return self._middle_only

    def is_side_by_side(self) -> bool:
        """Whether the bare form puts the frame at the left at the body's full height, with the header and the frame bar in
        a column at its right (a phone held sideways), rather than header, frame and bar one under another.

        It does where the frame's full height leaves the column its width, and also where the body is too low to stack the
        three: the frame then gives up the width the column needs, and stays larger than the stack would leave it."""
        if not (self._middle_only and self._header is not None):
            return False
        if self.width() - self.height() * self._strip.aspect() - theme.Spacing.sm >= self._bare_side_w():
            return True
        return self._side_by_side_fits() and self.height() < self._stacked_h(self._strip.minimumSizeHint().height())

    def _bare_side_w(self) -> int:
        """The least width of the bare form's column of the header and the frame bar."""
        return max(self._header.minimumSizeHint().width(), self._bar.minimumSizeHint().width())

    def _side_by_side_fits(self) -> bool:
        """Whether the body is wide enough for the least frame beside that column."""
        return self.width() >= self._strip.minimumSizeHint().width() + theme.Spacing.sm + self._bare_side_w()

    def _stacked_h(self, strip_h: int) -> int:
        """The bare form's height with the header, a frame *strip_h* tall and the bar one under another."""
        return self._header.sizeHint().height() + strip_h + self._bar.sizeHint().height() + 2 * theme.Spacing.sm

    def _place_bare(self) -> None:
        """The middle frame alone with the header and the frame bar (a phone). Sideways the frame is height-bound, so it
        takes the body's full height at the left and the header and the bar stand in a column at its right, top and
        bottom; upright they are one under another, the frame between them."""
        w, h, gap = self.width(), self.height(), theme.Spacing.sm
        header_h, bar_h = self._header.sizeHint().height(), self._bar.sizeHint().height()
        if self.is_side_by_side():
            side = self._bare_side_w()
            picture_w = min(round(h * self._strip.aspect()), w - side - gap)
            x = picture_w + gap
            self._strip.setGeometry(0, 0, picture_w, h)
            self._header.setGeometry(x, 0, w - x, header_h)
            self._bar.setGeometry(x, h - bar_h, w - x, bar_h)
            return
        self._header.setGeometry(0, 0, w, header_h)
        self._strip.setGeometry(0, header_h + gap, w, max(h - header_h - bar_h - 2 * gap, 0))
        self._bar.setGeometry(0, h - bar_h, w, bar_h)

    def _column_w(self) -> int:
        if self._column.isHidden():
            return 0
        return max(self._column.sizeHint().width(), self._column.minimumSizeHint().width())

    def _side_w(self) -> int:
        # the open column: the inspector and its fold handle (none while the middle frame is shown alone)
        return 0 if self._middle_only else theme.Metrics.cell_inspector_w + self._column.handle.width()

    def _band_h(self) -> int:
        return 0 if self._band.isHidden() else self._band.height()

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        return self._hint(self._strip.sizeHint())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        least = self._hint(self._strip.minimumSizeHint())
        if self._middle_only and self._header is not None and self._side_by_side_fits():
            # Beside each other the three need only the taller of the frame and the column.
            column = self._stacked_h(0) - theme.Spacing.sm
            return QSize(least.width(), min(least.height(), max(self._strip.minimumSizeHint().height(), column)))
        return least

    def _hint(self, strip: QSize) -> QSize:
        if self._middle_only and self._header is not None:      # the bare form's least: header, frame and bar stacked
            return QSize(max(strip.width(), self._header.minimumSizeHint().width()), self._stacked_h(strip.height()))
        gap_y = theme.Spacing.xs
        width = strip.width() + self._side_w()           # the column's fold handle is the gap beside the strip
        handle = 0 if self.band_handle.isHidden() else self.band_handle.height()
        lower = self._bar.sizeHint().height() + gap_y + self._band_h() + handle
        return QSize(width, strip.height() + gap_y + lower)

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
        if self._middle_only and event.oldSize().width() != event.size().width():
            self.updateGeometry()                        # the bare form's least height depends on its width
        self._place()

    def _place(self) -> None:
        if self._placing:
            return
        self._placing = True
        try:
            if self._middle_only and self._header is not None:
                self._place_bare()
                return
            rects = body_rects(self.width(), self.height(), column_w=self._column_w(), band_h=self._band_h(),
                               bar_h=self._bar.sizeHint().height(), gap_y=theme.Spacing.xs,
                               handle_h=0 if self.band_handle.isHidden() else self.band_handle.height())
            self._strip.setGeometry(*rects.strip)
            if rects.column is not None:
                self._column.setGeometry(*rects.column)
            if rects.band is not None:
                self._band.setGeometry(*rects.band)
            self._bar.setGeometry(*rects.bar)
            if rects.handle is not None:
                self.band_handle.setGeometry(*rects.handle)
        finally:
            self._placing = False
