"""The editor's lineage band: every lineage of the field under the strip, on the frame slider's time axis (rows U37, U38).

A painted widget between the strip and the frame bar, as wide as the strip's column (``editor_layout_view.EditorBody``). Its
time axis is the slider's: the x of field position ``p`` is the x of the slider's handle centre at value ``p``
(``StyledSlider.value_x``), mapped into the band, so a frame's column of the band stands over that frame's place on the slider
at every window width, and the band follows the slider whenever the slider moves or changes width. The slider runs to the
strip's right edge, so the axis does too; what lies left of it (the bar's step buttons and readout) is the band's **gutter**,
where each row's track id is written in the number role.

**The head line**, one line across the top, is the key: from the gutter's left edge the count of lineages in the body size,
then each end mark drawn and the edited mark with its words, in the caption size. The rest of the line can hold one widget
(:meth:`LineageBand.mount_in_head`): the editor puts its key to the outline colors there while the cell inspector is folded.
**The time axis** is at the band's foot,
directly over the slider, so its times label the band and the slider at once: a line under the rows, three to five ticks
(``editor_lineage_compute.time_ticks``), each with its frame's time centred under it, and a small mark under the previous and
the next frame on show (``window_ticks``). Both are painted by the band itself, so a band folded takes them away.

What is drawn between them comes from ``editor_lineage_compute.band_layout`` over the editor's effective links, laid out
again each time the editor reads its links (a saved edit, an undo, another field): every lineage stacked one row per leaf
(a row is 14 px), a 1.5 px branch per track, a connector where a cell divided, a leaf's end marked by its fate in the Lineage
view's glyphs, and a guide line between lineages in the card ink (lighter than the canvas in every palette; ``border_subtle``
is darker than the canvas in grey, the palette the app starts in, and would read as a groove). A branch is inked as the
pictures outline its cells, by link state (a loose end in the ink of *no parent* or *no daughter*) or, in the header's
*Track* mode, in its track's colour, and its end mark and edited rings are drawn in that same ink, so a mark always belongs to
its line. The accent means only the pick: the picked cell's branch is drawn whole in the accent at 2.5 px over the others,
its id in the gutter sits on a ``selected`` chip, and its lineage is scrolled into view when the pick changes. The frame being
edited is a 1 px playhead in the primary text ink, from the rows' top to the axis. Every cell one of this window's edits
names is a ring with the canvas inside it, a bead on its line, at that cell's frame on the branch that holds it now
(``editor_lineage_compute.edited_cells``, the inspector's rule). The editor gives the edited cells whenever its history
changes (``set_edited``), which is after the save that redrew the band: an edit is written, the editor reads its links
again, and only then is the edit entered in the history.

A frame of the field with no segmentation (a gap the record lists, which the editor shows as a labelled blank) is a hatched
column across the rows, with *No segmentation* in the key and its time in the hover text, so a branch that stops before it and
one that starts after it read as cut by a missing frame and not as one cell's ends (row U62). The rows scroll a whole row at a
time, so the bottom row on show is never cut by the rows' edge with its marks half drawn (row U66). The picked track's id sits on
a ``selected`` chip in the gutter at its own row; a track that divided has no row of its own in the gutter (it sits between its
daughters' rows), so its chip is drawn on its branch instead, mid-span, and every daughter's id in the gutter stays readable
(row U66).

A click on a branch steps the editor to that frame and makes that cell the focus, as a jump does (``Navigator.go_to``): the
strip and the inspector read it, and no tool acts on it. That holds with *Link* armed too: the band navigates and picks; a link
is made by clicking pictures. The wheel scrolls the lineages; the band never takes the keyboard focus, so the arrow keys keep
stepping frames. Folding it (the header's toggle) gives its height back to the strip; the choice is kept like the inspector's.
"""

from __future__ import annotations

import dataclasses
import math
import time

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QScrollBar, QToolTip, QWidget

from core import app_settings as settings
from review.features.tracking import editor_lineage_compute as lc
from review.features.tracking import link_state_compute as states
from review.features.tracking import overlay_compute
from review.features.tracking.renderer import END_MARKS
from review.features.tracking.viewer_view import link_ink
from ui import theme

BAND_NAME = "TrackEditorLineageBand"
#: The preference that keeps the band open or folded (the default is open).
OPEN_KEY = "tracking/editor_lineage_open"
EDITED_WORDS = "Edited"
#: The key's words for a frame with no segmentation (a gap), drawn hatched across the rows.
GAP_WORDS = "No segmentation"
#: The height of one row of the band: 14 px (the user's choice for a quieter band: room between the lines).
PITCH = theme.Spacing.md + theme.Spacing.xs // 2
#: The height of the time axis's ticks, under its line at the band's foot.
TICK = theme.Spacing.xs
#: A branch's line, and the picked branch's (the user's choice: 1.5 and 2.5 px); the end marks' and the edited ring's pen.
LINE = 1.5
PICKED_LINE = 2.5
MARK_PEN = 1.5


def band_open() -> bool:
    """Whether the band was left open (the default is open)."""
    return str(settings.app_settings().value(OPEN_KEY, True)).lower() not in ("false", "0")


def set_band_open(on: bool) -> None:
    settings.app_settings().setValue(OPEN_KEY, bool(on))


def _pen(ink: str, width: float, cap=Qt.FlatCap) -> QPen:
    pen = QPen(QColor(ink))
    pen.setWidthF(width)
    pen.setCapStyle(cap)
    return pen


class LineageBand(QFrame):
    """See the module docstring."""

    cellChosen = Signal(str, int)          # (timepoint, label) of the cell a click on a branch names
    openChanged = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(BAND_NAME)
        self.setFocusPolicy(Qt.NoFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self._bar = QScrollBar(Qt.Vertical, self)
        self._bar.setFocusPolicy(Qt.NoFocus)
        self._bar.valueChanged.connect(self._whole_rows)
        self._font, self._title_font, self._id_font = self._painter_fonts()
        self._key_places: list[tuple[str, QRectF]] = []
        self._head: float | None = None
        self._foot: float | None = None
        self._id_places: dict[int, QRectF] = {}
        self._chip: QRectF | None = None
        self._tick_places: list[tuple[int, QRectF]] = []
        self._head_widget: QWidget | None = None
        self._slider = None
        self._layout = lc.EMPTY
        self._key: tuple | None = None
        self._timepoints: list[str] = []
        self._position = -1
        self._edited: set[tuple[str, int]] = set()
        self._gaps: tuple[int, ...] = ()
        self._picked: int | None = None
        self._by_track = False
        self._open = band_open()
        self.last_layout_ms = 0.0
        self.setFixedHeight(round(self.head_height() + lc.VISIBLE_ROWS * PITCH + self.foot_height()))
        self.setVisible(self._open)

    # ── what the editor sets ────────────────────────────────────────────────────────────────────────────────

    def _painter_fonts(self) -> tuple[QFont, QFont, QFont]:
        """``(key, title, track id)`` faces the band paints its own text in, at the type scale's caption, body and small
        sizes; the ids in the mono face. No label is built: the text roles do not reach a painter."""
        key = QFont(self.font())
        key.setPixelSize(theme.Typography.caption_size)
        title = QFont(self.font())
        title.setPixelSize(theme.Typography.body_size)
        ids = QFont(theme.Typography.family_mono)
        ids.setStyleHint(QFont.Monospace)
        ids.setPixelSize(theme.Typography.small_size)
        return key, title, ids

    def follow_slider(self, slider) -> None:
        """Take the time axis from *slider* (a ``StyledSlider``), and repaint whenever it moves or changes width."""
        self._slider = slider
        slider.installEventFilter(self)

    def mount_in_head(self, widget: QWidget | None) -> None:
        """Put *widget* on the head line after the band's own key, in the rest of the line's width (the editor's key to the
        outline colors while the inspector is folded); ``None`` takes the one there out. Whether it shows stays the caller's."""
        if self._head_widget is not None and self._head_widget is not widget and self._head_widget.parent() is self:
            self._head_widget.setParent(None)
        self._head_widget = widget
        if widget is not None:
            widget.setParent(self)
            self._place_head_widget()

    def head_widget_rect(self) -> QRect:
        """Where a widget on the head line goes: from :data:`theme.Spacing.lg` past the key's end to the band's border on the
        right (the editor's color key, whose own right margin keeps its last word off the border)."""
        left = math.ceil(self.key_end() + theme.Spacing.lg)
        return QRect(left, 1, max(self.width() - 1 - left, 0), round(self.head_height()) - 1)     # inside the 1 px border

    def _place_head_widget(self) -> None:
        if self._head_widget is not None:
            self._head_widget.setGeometry(self.head_widget_rect())

    def set_links(self, key: tuple, links, timepoints, bounds, fates) -> None:
        """Lay the field's lineages out again from its effective *links*, with the edited cells last given
        (:meth:`set_edited`) marked on the tracks that hold them now. *key* names the field: the scroll is kept while it is the
        same field and goes back to the top for another."""
        started = time.perf_counter()
        self._timepoints = list(timepoints)
        self._layout = lc.band_layout(links, self._timepoints, bounds, fates, self._edited)
        if key != self._key:
            self._key, self._picked = key, None
            self._bar.setValue(0)
        self.last_layout_ms = (time.perf_counter() - started) * 1000.0
        self._sync_bar()
        self._place_head_widget()                                       # the key's entries follow the fates drawn
        self.update()

    def set_gaps(self, positions) -> None:
        """The field positions with no segmentation (the editor's gap frames): each is drawn hatched across the rows."""
        positions = tuple(sorted(int(p) for p in positions))
        if positions != self._gaps:
            self._gaps = positions
            self._place_head_widget()                                   # the key gains or loses its gap entry
            self.update()

    def gaps(self) -> tuple[int, ...]:
        return self._gaps

    def _whole_rows(self, value: int) -> None:
        """Keep the rows' scroll on a whole row (a drag of the scroll bar included), so no row on show is cut by the edge."""
        snapped = round(value / PITCH) * PITCH
        if snapped != value and snapped <= self._bar.maximum():
            self._bar.setValue(snapped)
            return
        self.update()

    def set_edited(self, cells) -> None:
        """The cells this window's saved edits name (``editor_lineage_compute.edited_cells``), given whenever the editor's
        history changes (a save, an undo, a redo, a new field): each is marked at its frame on the branch that holds it."""
        cells = set(cells)
        if cells == self._edited:
            return
        self._edited = cells
        self._layout = dataclasses.replace(self._layout, edits=lc.place_edits(self._layout.track_of, self._timepoints, cells))
        self.update()

    def set_position(self, position: int) -> None:
        if position != self._position:
            self._position = position
            self.update()

    def set_picked(self, timepoint: str | None, label: int) -> None:
        """The cell the editor has picked (or focused) on the frame shown: its branch is ringed and its lineage tinted and
        scrolled into view."""
        position = self._timepoints.index(timepoint) if timepoint in self._timepoints else -1
        track = self._layout.track_of.get((position, int(label))) if label else None
        if track == self._picked:
            return
        self._picked = track
        if track is not None:
            top = lc.scroll_to_show(self._layout, track, self.top_row(), lc.VISIBLE_ROWS)
            self._bar.setValue(int(math.floor(top)) * PITCH)          # a whole row: the bottom row is never cut
        self.update()

    def set_colour_by_track(self, on: bool) -> None:
        if bool(on) != self._by_track:
            self._by_track = bool(on)
            self.update()

    def is_open(self) -> bool:
        return self._open

    def set_open(self, on: bool) -> None:
        """Show or fold the band, and keep the choice."""
        on = bool(on)
        if on == self._open:
            return
        self._open = on
        set_band_open(on)
        self.setVisible(on)
        self.openChanged.emit(on)

    # ── what tests and the editor read ──────────────────────────────────────────────────────────────────────

    def band_layout(self) -> lc.BandLayout:
        return self._layout

    def picked_track(self) -> int | None:
        return self._picked

    def top_row(self) -> float:
        return self._bar.value() / PITCH

    def scroll_bar(self) -> QScrollBar:
        return self._bar

    def axis(self) -> tuple[float, float] | None:
        """``(x of position 0, width of one position)`` in the band's coordinates, from the slider; ``None`` with no slider or
        no frames."""
        slider = self._slider
        if slider is None or not self._timepoints:
            return None
        window = self.window()
        origin = self.mapFrom(window, slider.mapTo(window, QPoint(0, 0))).x()
        x0 = origin + slider.value_x(0)
        return x0, max(slider.value_x(1) - slider.value_x(0), 1.0)

    def x_of(self, position: float) -> float | None:
        """The band's x of field position *position* (the slider handle's centre for a whole position)."""
        axis = self.axis()
        return None if axis is None else axis[0] + position * axis[1]

    def head_height(self) -> float:
        """The height of the head line, the key's."""
        if self._head is None:
            lines = max(QFontMetricsF(self._title_font).height(), QFontMetricsF(self._font).height())
            self._head = float(round(lines)) + theme.Spacing.xs // 2
        return self._head

    def foot_height(self) -> float:
        """The height of the time axis at the band's foot: its line, its ticks and the times under them."""
        if self._foot is None:
            self._foot = 1.0 + TICK + float(round(QFontMetricsF(self._font).height()))
        return self._foot

    def axis_y(self) -> float:
        """The y of the time axis's line: the rows' foot, in the middle of a pixel row so the line is one pixel."""
        return self.head_height() + lc.VISIBLE_ROWS * PITCH + 0.5

    def y_of(self, row: float) -> float:
        """The band's y of the middle of *row*, as scrolled now: the middle of a pixel row, so a line there is crisp."""
        return self.head_height() + (row + 0.5) * PITCH + 0.5 - self._bar.value()

    def gutter_right(self) -> float | None:
        """The x where the gutter ends and the rows begin: half a frame before the axis's first frame."""
        return self.x_of(-0.5)

    def end_room(self) -> int:
        """The room the band needs past the last frame's half-cell: a fate glyph's half width and the scroll bar, so the frame
        bar keeps it free right of its slider (``FrameBar.set_end_room``)."""
        return int(math.ceil(PITCH * 0.3 + MARK_PEN)) + self._bar.sizeHint().width() + theme.Spacing.xs

    def key_places(self) -> list[tuple[str, QRectF]]:
        """``(shape, rectangle)`` of each key entry as last painted, left to right, in the band's coordinates."""
        return list(self._key_places)

    def tick_places(self) -> list[tuple[int, QRectF]]:
        """``(position, rectangle)`` of each time label as last painted under the axis, in the band's coordinates."""
        return list(self._tick_places)

    def point_of(self, track: int, position: int) -> QPoint | None:
        """Where on the band *track*'s branch is drawn at *position* (a test clicks it)."""
        branch = self._layout.branches.get(track)
        x = self.x_of(position)
        return None if branch is None or x is None else QPoint(round(x), int(self.y_of(branch.row)))      # the line's pixel row

    def at(self, point: QPointF) -> tuple[int, float] | None:
        """``(track, position)`` of the branch under the band point *point*, or ``None``."""
        axis = self.axis()
        if axis is None:
            return None
        position = (point.x() - axis[0]) / axis[1]
        if not self.head_height() <= point.y() <= self.axis_y():
            return None
        row = (point.y() - 0.5 + self._bar.value() - self.head_height()) / PITCH - 0.5
        if not -0.5 <= position <= len(self._timepoints) - 0.5:
            return None
        track = self._layout.hit(position, row)
        return None if track is None else (track, position)

    def tooltip_at(self, point: QPointF) -> str:
        found = self.at(point)
        if found is None:
            gap = self.gap_at(point)
            return "" if gap is None else f"No segmentation at {self._timepoints[gap]}"
        return lc.hover_words(self._layout, found[0], found[1], self._timepoints)

    def gap_at(self, point: QPointF) -> int | None:
        """The gap position whose hatched column is under the band point *point* (within the rows), or ``None``."""
        axis = self.axis()
        if axis is None or not self.head_height() <= point.y() <= self.axis_y():
            return None
        position = round((point.x() - axis[0]) / axis[1])
        return position if position in self._gaps else None

    def ink_of(self, track: int, position: int) -> str:
        """The ``#RRGGBB`` *track*'s branch is inked in at *position*: its cell's link state, or its track colour; the accent
        for the picked track's whole branch."""
        if track == self._picked:
            return theme.Colors.accent.upper()
        if self._by_track:
            return overlay_compute.track_ink(f"{overlay_compute.TRACK_PREFIX}{track}", theme.Colors.trace,
                                             theme.Colors.cell_outline).upper()
        return link_ink(self._layout.loose.get(track, {}).get(position, states.NEITHER)).upper()

    # ── events ──────────────────────────────────────────────────────────────────────────────────────────────

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        return QSize(super().sizeHint().width(), self.height())

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 — Qt naming
        if watched is self._slider and event.type() in (QEvent.Resize, QEvent.Move, QEvent.Show):
            self.update()
        return False

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        width, head = self._bar.sizeHint().width(), round(self.head_height())
        self._bar.setGeometry(self.width() - width, head, width, round(self._rows_height()))
        self._sync_bar()
        self._place_head_widget()

    def _rows_height(self) -> float:
        return lc.VISIBLE_ROWS * PITCH

    def _sync_bar(self) -> None:
        view = round(self._rows_height())
        extent = max(0, round(self._layout.rows * PITCH) - view)
        self._bar.setRange(0, extent)
        self._bar.setPageStep(max(view, 1))
        self._bar.setSingleStep(PITCH)
        self._bar.setVisible(extent > 0)

    def wheelEvent(self, event) -> None:  # noqa: N802 — Qt naming
        notches = event.angleDelta().y() / 120.0
        self._bar.setValue(self._bar.value() - round(notches * 3 * PITCH))
        event.accept()

    def mousePressEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if event.button() != Qt.LeftButton:
            super().mousePressEvent(event)
            return
        found = self.at(event.position())
        near = None if found is None else self._layout.cell_near(found[0], found[1])
        if near is not None:
            self.cellChosen.emit(self._timepoints[near[0]], near[1])
        event.accept()

    def event(self, event) -> bool:
        if event.type() == QEvent.ToolTip:
            words = self.tooltip_at(QPointF(event.pos()))
            if words:
                QToolTip.showText(event.globalPos(), words, self)
            else:
                QToolTip.hideText()
                event.ignore()
            return True
        return super().event(event)

    # ── painting ────────────────────────────────────────────────────────────────────────────────────────────

    def paintEvent(self, _event) -> None:  # noqa: N802 — Qt naming
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.Colors.canvas))
        painter.setPen(_pen(theme.Colors.hairline, 1.0))
        painter.drawRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5))
        painter.setRenderHint(QPainter.Antialiasing, True)
        self._paint_key(painter)
        axis = self.axis()
        if axis is not None:
            painter.save()
            right = self.width() - (self._bar.width() if self._bar.isVisible() else 0)
            painter.setClipRect(QRectF(0, self.head_height(), right, self._rows_height()))
            self._paint_tracks(painter, axis)
            painter.restore()
            self._paint_axis(painter, axis)
            self._paint_playhead(painter, axis)
        painter.end()

    def _key_items(self) -> list[tuple[str, str, QFont, float, QRectF]]:
        """``(shape, words, font, glyph width, rectangle)`` of each key entry on the head line, from the gutter's left edge."""
        x, y = float(theme.Spacing.sm), self.head_height() / 2.0
        items = []
        for shape, words in self.key_entries():
            font = self._title_font if shape == "title" else self._font
            metrics = QFontMetricsF(font)
            glyph = 0.0 if shape == "title" else PITCH + theme.Spacing.xs
            width = glyph + metrics.horizontalAdvance(words)
            items.append((shape, words, font, glyph, QRectF(x, y - metrics.height() / 2.0, width, metrics.height())))
            x += width + theme.Spacing.md
        return items

    def key_end(self) -> float:
        """The x where the band's own key ends on the head line."""
        items = self._key_items()
        return items[-1][4].right() if items else float(theme.Spacing.sm)

    def _paint_key(self, painter: QPainter) -> None:
        """The head line's key, from the gutter's left edge."""
        self._key_places = []
        for shape, words, font, glyph, rect in self._key_items():
            painter.setFont(font)
            metrics = QFontMetricsF(font)
            self._key_places.append((shape, rect))
            y = rect.center().y()
            centre = QPointF(rect.left() + PITCH / 2.0, y)
            if shape == "edited":
                _paint_edit_mark(painter, centre, theme.Colors.text_secondary)
            elif shape == "gap":
                r = PITCH * 0.35
                painter.fillRect(QRectF(centre.x() - r, centre.y() - r, 2 * r, 2 * r),
                                 QBrush(QColor(theme.Colors.text_disabled), Qt.BDiagPattern))
            elif shape != "title":
                _paint_glyph(painter, shape, centre, theme.Colors.text_secondary)
            painter.setPen(QColor(theme.Colors.text_primary if shape == "title" else theme.Colors.text_secondary))
            painter.drawText(QPointF(rect.left() + glyph, y + (metrics.ascent() - metrics.descent()) / 2.0), words)

    def _paint_axis(self, painter: QPainter, axis) -> None:
        """The time axis at the band's foot, right over the slider: its line under the rows, three to five times each under a
        tick at its frame, and a small mark under the previous and the next frame on show."""
        x0, step = axis
        count = len(self._timepoints)
        line_y = self.axis_y()
        painter.setPen(_pen(theme.Colors.hairline, 1.0))
        painter.drawLine(QPointF(x0 - step / 2.0, line_y), QPointF(x0 + (count - 0.5) * step, line_y))
        painter.setFont(self._font)
        metrics = QFontMetricsF(self._font)
        baseline = line_y + TICK + metrics.ascent()
        self._tick_places = []
        right_end, previous_right = self.width() - theme.Spacing.xs, float("-inf")
        for position in lc.time_ticks(count):
            x = _crisp(x0 + position * step)
            words = self._timepoints[position]
            width = metrics.horizontalAdvance(words)
            rect = QRectF(x - width / 2.0, baseline - metrics.ascent(), width, metrics.height())
            if rect.left() < max(previous_right + theme.Spacing.sm, 1.0) or rect.right() > right_end:
                continue
            painter.setPen(_pen(theme.Colors.text_disabled, 1.0))
            painter.drawLine(QPointF(x, line_y), QPointF(x, line_y + TICK))
            painter.setPen(QColor(theme.Colors.text_secondary))
            painter.drawText(QPointF(rect.left(), baseline), words)
            self._tick_places.append((position, rect))
            previous_right = rect.right()
        for position in lc.window_ticks(self._position, count):
            x = x0 + position * step
            path = QPainterPath(QPointF(x, line_y))
            path.lineTo(x + TICK, line_y + TICK)
            path.lineTo(x - TICK, line_y + TICK)
            path.closeSubpath()
            painter.fillPath(path, QColor(theme.Colors.text_secondary))

    def _paint_playhead(self, painter: QPainter, axis) -> None:
        """The frame being edited: a 1 px line in the primary text ink from the rows' top down to the axis."""
        if 0 <= self._position < len(self._timepoints):
            x = _crisp(axis[0] + self._position * axis[1])
            painter.setPen(_pen(theme.Colors.text_primary, 1.0))
            painter.drawLine(QPointF(x, self.head_height()), QPointF(x, self.axis_y()))

    def _paint_tracks(self, painter: QPainter, axis) -> None:
        x0, step = axis
        x = lambda p: x0 + p * step                                    # noqa: E731 — the axis, read as a function
        layout = self._layout
        end = x(len(self._timepoints) - 0.5)
        picked = layout.branches.get(self._picked) if self._picked is not None else None
        gutter = x(-0.5)
        painter.setPen(_pen(theme.Colors.card, 1.0))                     # a light seam on the canvas in every palette
        for _root, first, _rows in layout.lineages[1:]:
            y = _crisp(self.y_of(first - 0.5))
            painter.drawLine(QPointF(gutter, y), QPointF(end, y))
        self._paint_ids(painter, gutter, picked)
        painter.setPen(_pen(theme.Colors.text_secondary, 1.0))
        for cx0, cy0, cx1, cy1 in layout.connectors:
            painter.drawLine(QPointF(x(cx0), self.y_of(cy0)), QPointF(x(cx1), self.y_of(cy1)))
        self._paint_gaps(painter, x)
        visible = (self.top_row() - 1, self.top_row() + lc.VISIBLE_ROWS + 1)
        for branch in layout.branches.values():
            if visible[0] <= branch.row <= visible[1] and branch is not picked:
                self._paint_branch(painter, branch, x)
        if picked is not None:                                          # on top of every other line
            self._paint_branch(painter, picked, x)
            if self._chip is not None and not picked.leaf:              # a divided track's chip sits on its own branch
                self._paint_chip(painter, self._chip, picked.track)

    def _paint_gaps(self, painter: QPainter, x) -> None:
        """Each frame with no segmentation, hatched across the rows from half a frame before it to half a frame after."""
        if not self._gaps:
            return
        top, bottom = self.head_height(), self.head_height() + self._rows_height()
        brush = QBrush(QColor(theme.Colors.text_disabled), Qt.BDiagPattern)
        for position in self._gaps:
            painter.fillRect(QRectF(x(position - 0.5), top, x(position + 0.5) - x(position - 0.5), bottom - top), brush)

    def _paint_ids(self, painter: QPainter, gutter: float, picked: lc.Branch | None) -> None:
        """Each row's track id, right-aligned at the gutter's edge in the number role. The picked track's id sits on a
        ``selected`` chip at its own row (a track that divided sits between two rows, and its chip then covers the ids it
        would overlap)."""
        painter.setFont(self._id_font)
        metrics = QFontMetricsF(self._id_font)
        right, top = gutter - theme.Spacing.xs, self.top_row()
        self._id_places = {}
        chip = None
        if picked is not None:
            words = str(picked.track)
            pad = theme.Spacing.xs
            width = metrics.horizontalAdvance(words) + 2 * pad
            if picked.leaf:                                             # its own row in the gutter
                chip = QRectF(right + pad - width, self.y_of(picked.row) - PITCH / 2.0, width, PITCH)
            else:                                                       # between its daughters' rows: on its branch
                axis = self.axis()
                mid = axis[0] + (picked.first + picked.last) / 2.0 * axis[1]
                low, high = axis[0] + (picked.first - 0.5) * axis[1], axis[0] + (picked.last + 0.5) * axis[1]
                left = min(max(mid - width / 2.0, low), max(high - width, low))
                chip = QRectF(left, self.y_of(picked.row) - PITCH / 2.0, width, PITCH)
        for row, track in lc.row_ids(self._layout).items():
            if not top - 1 <= row <= top + lc.VISIBLE_ROWS or (picked is not None and track == picked.track):
                continue
            words = str(track)
            rect = QRectF(right - metrics.horizontalAdvance(words), self.y_of(row) - PITCH / 2.0,
                          metrics.horizontalAdvance(words), PITCH)
            if chip is not None and picked.leaf and rect.intersects(chip):
                continue
            painter.setPen(QColor(theme.Colors.text_secondary))
            painter.drawText(QPointF(rect.left(), self.y_of(row) + (metrics.ascent() - metrics.descent()) / 2.0), words)
            self._id_places[track] = rect
        if chip is not None and picked.leaf:
            self._paint_chip(painter, chip, picked.track)
        if chip is not None:
            self._id_places[picked.track] = chip
        self._chip = chip

    def _paint_chip(self, painter: QPainter, chip: QRectF, track: int) -> None:
        """The picked track's id on its ``selected`` chip."""
        painter.save()
        painter.setFont(self._id_font)
        metrics = QFontMetricsF(self._id_font)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(theme.Colors.selected))
        painter.drawRoundedRect(chip, theme.Radii.sm, theme.Radii.sm)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QColor(theme.Colors.selected_fg))
        words = str(track)
        painter.drawText(QPointF(chip.right() - theme.Spacing.xs - metrics.horizontalAdvance(words),
                                 chip.center().y() + (metrics.ascent() - metrics.descent()) / 2.0), words)
        painter.restore()

    def _paint_branch(self, painter: QPainter, branch: lc.Branch, x) -> None:
        y = self.y_of(branch.row)
        picked = branch.track == self._picked
        width = PICKED_LINE if picked else LINE
        painter.setPen(_pen(self.ink_of(branch.track, -1), width))
        painter.drawLine(QPointF(x(branch.first - 0.5), y), QPointF(x(branch.last + 0.5), y))
        if not self._by_track and not picked:
            for position, state in self._layout.loose.get(branch.track, {}).items():
                painter.setPen(_pen(link_ink(state), width))
                painter.drawLine(QPointF(x(position - 0.5), y), QPointF(x(position + 0.5), y))
        for position in self._layout.edits.get(branch.track, ()):
            _paint_edit_mark(painter, QPointF(x(position), y), self.ink_of(branch.track, position))
        if branch.leaf and branch.fate in lc.FATE_SHAPES:
            _paint_glyph(painter, lc.FATE_SHAPES[branch.fate], QPointF(x(branch.last + 0.5), y),
                         self.ink_of(branch.track, branch.last))

    def id_places(self) -> dict[int, QRectF]:
        """``{track: rectangle}`` of each id the gutter shows as last painted; the picked track's is its chip."""
        return dict(self._id_places)

    def chip(self) -> QRectF | None:
        """The picked track's chip in the gutter as last painted, or ``None``."""
        return self._chip

    def key_entries(self) -> list[tuple[str, str]]:
        """``(shape, words)`` of the key, left to right: the count (shape ``title``), each end mark, then the edited mark."""
        fates = {b.fate for b in self._layout.branches.values() if b.leaf}
        entries = [("title", lc.count_words(len(self._layout.lineages)))]
        entries += [(lc.FATE_SHAPES[f], END_MARKS[f][1]) for f in lc.FATE_ORDER if f != "before_gap" or f in fates]
        if self._gaps:
            entries.append(("gap", GAP_WORDS))
        entries.append(("edited", EDITED_WORDS))
        return entries


def _crisp(v: float) -> float:
    """The middle of the pixel *v* falls in, where a 1 px line is drawn whole rather than shared by two pixels."""
    return float(int(v // 1)) + 0.5


def _paint_edit_mark(painter: QPainter, at: QPointF, ink: str) -> None:
    """An edited cell: a ring in its line's own ink, hollow (the canvas inside), so it reads as a bead on the line."""
    painter.setPen(_pen(ink, MARK_PEN))
    painter.setBrush(QColor(theme.Colors.canvas))
    painter.drawEllipse(at, PITCH / 4.0, PITCH / 4.0)
    painter.setBrush(Qt.NoBrush)


def _paint_glyph(painter: QPainter, shape: str, at: QPointF, ink: str) -> None:
    """A branch's end mark (the Lineage view's: ``>``, ``s``, ``x``, ``|``) in *ink*, its line's own."""
    r = PITCH * 0.3
    painter.setBrush(Qt.NoBrush)
    painter.setPen(_pen(ink, MARK_PEN))
    if shape == "triangle":
        path = QPainterPath(QPointF(at.x() - r, at.y() - r))
        path.lineTo(at.x() + r, at.y())
        path.lineTo(at.x() - r, at.y() + r)
        path.closeSubpath()
        painter.fillPath(path, QColor(ink))
    elif shape == "square":
        painter.drawRect(QRectF(at.x() - r, at.y() - r, 2 * r, 2 * r))
    elif shape == "cross":
        painter.drawLine(QPointF(at.x() - r, at.y() - r), QPointF(at.x() + r, at.y() + r))
        painter.drawLine(QPointF(at.x() - r, at.y() + r), QPointF(at.x() + r, at.y() - r))
    else:
        painter.drawLine(QPointF(at.x(), at.y() - r * 1.3), QPointF(at.x(), at.y() + r * 1.3))

