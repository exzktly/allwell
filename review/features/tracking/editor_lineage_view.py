"""The editor's lineage band: every lineage of the field along the bottom of the window, on the frame slider's time axis (row U37).

A painted widget between the strip and the frame bar, the full width of the window. Its time axis is the slider's: the x of
field position ``p`` is the x of the slider's handle centre at value ``p`` (``StyledSlider.value_x``), mapped into the band, so
a frame's column of the band stands over that frame's place on the slider at every window width, and the band follows the
slider whenever the slider moves or changes width (the frame readout beside it grows a digit, the window is resized). The
slider spans nearly the whole window (the frame bar keeps its jumps and switch on a row of their own under it), so the axis
does too. The band's key (:class:`LineageKey`: the count of lineages, then each end mark drawn and the edited mark with its
words) is a widget of its own at the right end of that second row, in room the jumps and the switch leave, so it costs the
band neither a line of height nor any of the axis's width.

What is drawn comes from ``editor_lineage_compute.band_layout`` over the editor's effective links, laid out again each time the
editor reads its links (a saved edit, an undo, another field): every lineage stacked, a branch per track, a connector where a
cell divided, and a leaf's end marked by its fate in the Lineage view's glyphs. A branch is inked as the pictures outline its
cells, by link state (a loose end in the ink of *no parent* or *no daughter*) or, in the header's *Track* mode, in its track's
colour. Over them: the three frames on show shaded as a window, a line at the frame being edited, the picked cell's lineage
tinted and its branch ringed in the accent, scrolled into view when the pick changes, and a dot on every cell one of this
window's edits names, at that cell's frame on its branch (``editor_lineage_compute.edited_cells``, the inspector's rule). The
editor gives the edited cells whenever its history changes (``set_edited``), which is after the save that redrew the band:
an edit is written, the editor reads its links again, and only then is the edit entered in the history.

A click on a branch steps the editor to that frame and makes that cell the focus, as a jump does (``Navigator.go_to``): the
strip and the inspector read it, and no tool acts on it. That holds with *Link* armed too: the band navigates and picks; a link
is made by clicking pictures. The wheel scrolls the lineages; the band never takes the keyboard focus, so the arrow keys keep
stepping frames. Folding it (the header's toggle) gives its height back to the strip; the choice is kept like the inspector's.
"""

from __future__ import annotations

import dataclasses
import time

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QScrollBar, QSizePolicy, QToolTip, QWidget

from core import app_settings as settings
from review.features.tracking import editor_lineage_compute as lc
from review.features.tracking import link_state_compute as states
from review.features.tracking import overlay_compute
from review.features.tracking.renderer import END_MARKS
from review.features.tracking.viewer_view import link_ink
from ui import theme

BAND_NAME = "TrackEditorLineageBand"
KEY_NAME = "TrackEditorLineageKey"
#: The preference that keeps the band open or folded (the default is open).
OPEN_KEY = "tracking/editor_lineage_open"
EDITED_WORDS = "Edited"
#: The height of one row of the band.
PITCH = theme.Spacing.md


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
        self._bar.valueChanged.connect(lambda _v: self.update())
        self._font = QFont(self.font())
        self._font.setPixelSize(theme.Typography.caption_size)
        self._slider = None
        self._layout = lc.EMPTY
        self._key: tuple | None = None
        self._timepoints: list[str] = []
        self._position = -1
        self._edited: set[tuple[str, int]] = set()
        self._picked: int | None = None
        self._by_track = False
        self._open = band_open()
        self.last_layout_ms = 0.0
        #: The key, placed by the editor in the frame bar (``FrameBar.add_trailing``).
        self.key = LineageKey(self)
        self.setFixedHeight(lc.VISIBLE_ROWS * PITCH + 2 * theme.Spacing.xs)
        self.setVisible(self._open)
        self.key.setHidden(not self._open)

    # ── what the editor sets ────────────────────────────────────────────────────────────────────────────────

    def follow_slider(self, slider) -> None:
        """Take the time axis from *slider* (a ``StyledSlider``), and repaint whenever it moves or changes width."""
        self._slider = slider
        slider.installEventFilter(self)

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
        self.key.refresh()
        self._sync_bar()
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
            self._bar.setValue(round(top * PITCH))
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
        if self.key.parentWidget() is not None:            # never shown as a window of its own before it is placed
            self.key.setVisible(on)
        else:
            self.key.setHidden(not on)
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

    def y_of(self, row: float) -> float:
        """The band's y of the middle of *row*, as scrolled now."""
        return theme.Spacing.xs + (row + 0.5) * PITCH - self._bar.value()

    def point_of(self, track: int, position: int) -> QPoint | None:
        """Where on the band *track*'s branch is drawn at *position* (a test clicks it)."""
        branch = self._layout.branches.get(track)
        x = self.x_of(position)
        return None if branch is None or x is None else QPoint(round(x), round(self.y_of(branch.row)))

    def at(self, point: QPointF) -> tuple[int, float] | None:
        """``(track, position)`` of the branch under the band point *point*, or ``None``."""
        axis = self.axis()
        if axis is None:
            return None
        position = (point.x() - axis[0]) / axis[1]
        row = (point.y() + self._bar.value() - theme.Spacing.xs) / PITCH - 0.5
        if not -0.5 <= position <= len(self._timepoints) - 0.5:
            return None
        track = self._layout.hit(position, row)
        return None if track is None else (track, position)

    def tooltip_at(self, point: QPointF) -> str:
        found = self.at(point)
        return "" if found is None else lc.hover_words(self._layout, found[0], found[1], self._timepoints)

    def ink_of(self, track: int, position: int) -> str:
        """The ``#RRGGBB`` *track*'s branch is inked in at *position*: its cell's link state, or its track colour."""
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
        width = self._bar.sizeHint().width()
        self._bar.setGeometry(self.width() - width, 0, width, self.height())
        self._sync_bar()

    def _sync_bar(self) -> None:
        view = self.height() - 2 * theme.Spacing.xs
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
        painter.setFont(self._font)
        axis = self.axis()
        if axis is not None:
            painter.save()
            right = self.width() - (self._bar.width() if self._bar.isVisible() else 0)
            painter.setClipRect(QRectF(0, theme.Spacing.xs, right, self.height() - 2 * theme.Spacing.xs))
            painter.setRenderHint(QPainter.Antialiasing, True)
            self._paint_tracks(painter, axis)
            painter.restore()
        painter.end()

    def _paint_tracks(self, painter: QPainter, axis) -> None:
        x0, step = axis
        x = lambda p: x0 + p * step                                    # noqa: E731 — the axis, read as a function
        layout, top, bottom = self._layout, theme.Spacing.xs, self.height() - theme.Spacing.xs
        picked = layout.branches.get(self._picked) if self._picked is not None else None
        if picked is not None:
            first, rows = layout.lineage(picked.root)
            painter.fillRect(QRectF(x(-0.5), self.y_of(first - 0.5), x(len(self._timepoints) - 0.5) - x(-0.5), rows * PITCH),
                             QColor(theme.Colors.selected))
        painter.setPen(_pen(theme.Colors.hairline, 1.0))
        for _root, first, _rows in layout.lineages[1:]:
            y = self.y_of(first - 0.5)
            painter.drawLine(QPointF(x(-0.5), y), QPointF(x(len(self._timepoints) - 0.5), y))
        span = lc.window_span(self._position, len(self._timepoints))
        if span is not None:
            shade = QColor(theme.Colors.text_primary)
            shade.setAlpha(28)
            painter.fillRect(QRectF(x(span[0]), top, x(span[1]) - x(span[0]), bottom - top), shade)
        painter.setPen(_pen(theme.Colors.text_secondary, 1.0))
        for cx0, cy0, cx1, cy1 in layout.connectors:
            painter.drawLine(QPointF(x(cx0), self.y_of(cy0)), QPointF(x(cx1), self.y_of(cy1)))
        visible = (self.top_row() - 1, self.top_row() + lc.VISIBLE_ROWS + 1)
        width = theme.Spacing.xs / 2.0
        if picked is not None:
            painter.setPen(_pen(theme.Colors.accent, width * 3, Qt.RoundCap))
            y = self.y_of(picked.row)
            painter.drawLine(QPointF(x(picked.first - 0.5), y), QPointF(x(picked.last + 0.5), y))
        for branch in layout.branches.values():
            if visible[0] <= branch.row <= visible[1]:
                self._paint_branch(painter, branch, x, width)
        if 0 <= self._position < len(self._timepoints):
            painter.setPen(_pen(theme.Colors.accent, width))
            painter.drawLine(QPointF(x(self._position), top), QPointF(x(self._position), bottom))

    def _paint_branch(self, painter: QPainter, branch: lc.Branch, x, width: float) -> None:
        y = self.y_of(branch.row)
        painter.setPen(_pen(self.ink_of(branch.track, -1), width))
        painter.drawLine(QPointF(x(branch.first - 0.5), y), QPointF(x(branch.last + 0.5), y))
        if not self._by_track:
            for position, state in self._layout.loose.get(branch.track, {}).items():
                painter.setPen(_pen(link_ink(state), width))
                painter.drawLine(QPointF(x(position - 0.5), y), QPointF(x(position + 0.5), y))
        for position in self._layout.edits.get(branch.track, ()):
            _paint_edit_mark(painter, QPointF(x(position), y))
        if branch.leaf and branch.fate in lc.FATE_SHAPES:
            _paint_glyph(painter, lc.FATE_SHAPES[branch.fate], QPointF(x(branch.last + 0.5), y))

    def key_entries(self) -> list[tuple[str, str]]:
        """``(shape, words)`` of the key, left to right: the count (shape ``title``), each end mark, then the edited mark."""
        fates = {b.fate for b in self._layout.branches.values() if b.leaf}
        entries = [("title", lc.count_words(len(self._layout.lineages)))]
        entries += [(lc.FATE_SHAPES[f], END_MARKS[f][1]) for f in lc.FATE_ORDER if f != "before_gap" or f in fates]
        entries.append(("edited", EDITED_WORDS))
        return entries


class LineageKey(QWidget):
    """The band's key, one line: the count of lineages, each end mark the band draws and the edited mark, each with its words.
    The editor puts it at the right end of the frame bar's second row (``FrameBar.add_trailing``); it is as wide as its
    entries and shown only while the band is."""

    def __init__(self, band: LineageBand) -> None:
        super().__init__(None)
        self.setObjectName(KEY_NAME)
        self._band = band
        self._font = QFont(band.font())
        self._font.setPixelSize(theme.Typography.caption_size)
        self._places: list[tuple[str, QRectF]] = []
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)

    def refresh(self) -> None:
        """The band laid out again: the count and the marks drawn may have changed."""
        self.updateGeometry()
        self.update()

    def places(self) -> list[tuple[str, QRectF]]:
        """``(shape, rectangle)`` of each entry as last painted, in the key's coordinates."""
        return list(self._places)

    def _widths(self) -> list[tuple[str, str, float]]:
        metrics = QFontMetricsF(self._font)
        return [(shape, words, (0 if shape == "title" else PITCH + theme.Spacing.xs) + metrics.horizontalAdvance(words))
                for shape, words in self._band.key_entries()]

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        widths = self._widths()
        total = sum(w for _s, _t, w in widths) + theme.Spacing.lg * max(len(widths) - 1, 0)
        return QSize(int(total) + 1, round(QFontMetricsF(self._font).height()))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        return self.sizeHint()

    def paintEvent(self, _event) -> None:  # noqa: N802 — Qt naming
        painter = QPainter(self)
        painter.setFont(self._font)
        painter.setRenderHint(QPainter.Antialiasing, True)
        metrics = painter.fontMetrics()
        x, y = 0.0, self.height() / 2.0
        self._places = []
        for shape, words, width in self._widths():
            glyph = 0 if shape == "title" else PITCH + theme.Spacing.xs
            centre = QPointF(x + PITCH / 2.0, y)
            self._places.append((shape, QRectF(x, y - metrics.height() / 2.0, width, metrics.height())))
            if shape == "edited":
                _paint_edit_mark(painter, centre)
            elif shape != "title":
                _paint_glyph(painter, shape, centre)
            painter.setPen(QColor(theme.Colors.text_primary if shape == "title" else theme.Colors.text_secondary))
            painter.drawText(QPointF(x + glyph, y + (metrics.ascent() - metrics.descent()) / 2.0), words)
            x += width + theme.Spacing.lg
        painter.end()


def _paint_edit_mark(painter: QPainter, at: QPointF) -> None:
    """An edited cell: a dot in the second accent, ringed in the canvas so it reads over a branch of any ink."""
    painter.setPen(_pen(theme.Colors.canvas, 1.0))
    painter.setBrush(QColor(theme.Colors.accent2))
    painter.drawEllipse(at, PITCH / 4.0, PITCH / 4.0)


def _paint_glyph(painter: QPainter, shape: str, at: QPointF) -> None:
    r = PITCH * 0.3
    ink = QColor(theme.Colors.text_primary)
    painter.setBrush(Qt.NoBrush)
    painter.setPen(_pen(theme.Colors.text_primary, 1.5))
    if shape == "triangle":
        path = QPainterPath(QPointF(at.x() - r, at.y() - r))
        path.lineTo(at.x() + r, at.y())
        path.lineTo(at.x() - r, at.y() + r)
        path.closeSubpath()
        painter.fillPath(path, ink)
    elif shape == "square":
        painter.drawRect(QRectF(at.x() - r, at.y() - r, 2 * r, 2 * r))
    elif shape == "cross":
        painter.drawLine(QPointF(at.x() - r, at.y() - r), QPointF(at.x() + r, at.y() + r))
        painter.drawLine(QPointF(at.x() - r, at.y() + r), QPointF(at.x() + r, at.y() - r))
    else:
        painter.drawLine(QPointF(at.x(), at.y() - r * 1.3), QPointF(at.x(), at.y() + r * 1.3))

