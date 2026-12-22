"""The Cell Browser's strip and side-view tiles as widgets (Qt): painted from what ``tiles_compute`` composed.

A **strip tile** (*Tiles show: Planes strip*) is a header line over a row of squares, one for each plane of
``tiles_compute.StripTile``, drawn by the tile's own ``paintEvent``: the plane's picture, its number bottom-left, the centre
plane framed 2 px in the accent, a flanking plane (one either side of the cell's planes) with its number in the disabled ink, and
a plane the cell skips with ``no mask`` and a dashed hairline frame, so the gap is shape and words, never a colour alone. The tile
is as wide as its squares need and no wider than the room it is given (:meth:`StripTile.fit_width`): on a phone the squares wrap
onto a second row rather than the tile running off the screen.

A **side tile** is the XY crop over the XZ cut, each scaled by one factor, with the Z stretch printed in the cut's corner.

A click anywhere on either tile focuses the cell (``controller.on_cell_clicked``); a square is not a separate target.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QToolTip, QWidget

from review.features.image_browser.cell_browser.tiles_compute import FLANK, OCCUPIED, SKIPPED, SideTile, StripTile
from ui import theme
from widgets.flow_layout import FlowLayout, sync_flow_height

#: The words printed on a plane the cell skips, and in its tooltip.
NO_MASK = "no mask"
SKIPPED_TIP = "this cell has no mask here"


def rgb_to_pixmap(rgb) -> QPixmap:
    """Convert an HxWx3 uint8 array to a QPixmap (copies the buffer)."""
    a = np.ascontiguousarray(rgb, dtype=np.uint8)
    h, w = a.shape[:2]
    img = QImage(a.data, w, h, 3 * w, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(img)


def square_tip(number: int, total: int | None, kind: str) -> str:
    """``Plane 5 of 11`` (``Plane 5`` when the acquisition's depth is not recorded), ``· this cell has no mask here`` on a skipped plane."""
    text = f"Plane {number} of {total}" if total else f"Plane {number}"
    return f"{text} · {SKIPPED_TIP}" if kind == SKIPPED else text


#: How opaque the dark ground under a tile's painted words is (of 255): enough for a number to read over a bright picture, while
#: the picture still shows through.
CHIP_ALPHA = 210


def paint_chip(painter: QPainter, chip: QRect, text: str, ink: str) -> None:
    """*text* in *ink*, centred on a dark chip filling *chip*: the canvas colour at :data:`CHIP_ALPHA`. Every word a tile paints
    over its picture (a square's plane number and ``no mask``, a side view's ``×N``) is drawn by this."""
    ground = QColor(theme.Colors.canvas)
    ground.setAlpha(CHIP_ALPHA)
    painter.fillRect(chip, ground)
    painter.setPen(QColor(ink))
    painter.drawText(chip, Qt.AlignCenter, text)


def paint_focus_ring(painter: QPainter, rect: QRect) -> None:
    """Paint the focused cell's ring inside *rect*, in the theme's accent and as wide as the style sheet's ring
    (``theme.Metrics.focus_ring``), over whatever was painted there. For a tile whose pictures fill it edge to edge (the *Side view*
    tile), where the style sheet's border is drawn first and then covered."""
    ink = QColor(theme.Colors.accent)
    w = theme.Metrics.focus_ring
    painter.fillRect(QRect(rect.left(), rect.top(), rect.width(), w), ink)
    painter.fillRect(QRect(rect.left(), rect.bottom() - w + 1, rect.width(), w), ink)
    painter.fillRect(QRect(rect.left(), rect.top(), w, rect.height()), ink)
    painter.fillRect(QRect(rect.right() - w + 1, rect.top(), w, rect.height()), ink)


class _Tile(QWidget):
    """A tile that focuses its cell when pressed, with an optional caption (the spot count) under its picture."""

    #: What a press does (the controller sets it to focus the cell: this module imports no controller).
    on_click = None

    def __init__(self, ctx, desc, identity: str = "", parent=None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._desc = desc
        #: Which cell the tile is (``controller.cell_tooltip``): the tile's tooltip, and the first lines of a square's.
        self.identity = identity
        self._caption = QLabel("", self)
        self._caption.setProperty("textRole", "help")
        self._caption.setAlignment(Qt.AlignCenter)
        self._caption.hide()
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("CellThumb")

    @property
    def desc(self):
        """The cell the tile shows (what the controller rings when it is the app's focused cell)."""
        return self._desc

    def set_caption(self, text: str) -> None:
        self._caption.setText(text)
        self._caption.setVisible(bool(text))
        self.fit_width(self.width() or self.natural_width())

    def mousePressEvent(self, ev) -> None:  # Qt override
        if self.on_click is not None:
            self.on_click()
        super().mousePressEvent(ev)

    def natural_width(self) -> int:
        raise NotImplementedError

    def fit_width(self, available: int) -> None:
        raise NotImplementedError

    def _caption_height(self, width: int) -> int:
        return self._caption.sizeHint().height() if self._caption.isVisible() else 0


#: What changes the font a strip tile's header wraps in: the style sheet reaching it (the ``help`` text role), the style being
#: switched, and the font being set (touch scaling).
_HEADER_RESIZING_EVENTS = (QEvent.Polish, QEvent.StyleChange, QEvent.FontChange)


class StripTileWidget(_Tile):
    """The *Planes strip* tile of one cell (this module's docstring)."""

    #: True while :meth:`fit_width` runs from the header's own event, which the fit itself (``setFixedWidth``) must not re-enter.
    _fitting = False

    def __init__(self, ctx, desc, tile: StripTile, identity: str = "", parent=None) -> None:
        super().__init__(ctx, desc, identity, parent)
        self.tile = tile
        self.setToolTip(identity)
        self._square = theme.Metrics.cell_square
        self._pad = theme.Spacing.xs
        self._gap = theme.Spacing.xs
        self._header = QLabel(tile.header, self)
        self._header.setProperty("textRole", "help")
        self._header.setWordWrap(True)
        # The header's font arrives with its style sheet, and a phone's touch scaling changes it again, both after this tile
        # has sized itself on the font it had then: the height its wrapped text needs is asked again whenever either happens.
        self._header.installEventFilter(self)
        self._pixmaps = [rgb_to_pixmap(sq.rgb).scaled(self._square, self._square, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                         for sq in tile.squares]
        self._rects: list[QRect] = []
        self.fit_width(self.natural_width())

    # -- geometry --------------------------------------------------------------------------------------------------
    def natural_width(self) -> int:
        n = len(self.tile.squares)
        return 2 * self._pad + n * self._square + (n - 1) * self._gap

    def fit_width(self, available: int) -> None:
        """Be as wide as the squares need, or *available* if that is less, wrapping the squares onto more rows."""
        width = max(2 * self._pad + self._square, min(self.natural_width(), int(available)))
        room = width - 2 * self._pad
        per_row = max(1, (room + self._gap) // (self._square + self._gap))
        self._header.setFixedWidth(room)
        header_h = self._header.heightForWidth(room) if self._header.hasHeightForWidth() else self._header.sizeHint().height()
        self._header.setFixedHeight(header_h)
        self._header.move(self._pad, self._pad)
        top = self._pad + header_h + self._gap
        self._rects = [QRect(self._pad + (k % per_row) * (self._square + self._gap), top + (k // per_row) * (self._square + self._gap),
                             self._square, self._square) for k in range(len(self.tile.squares))]
        rows = (len(self.tile.squares) + per_row - 1) // per_row
        bottom = top + rows * (self._square + self._gap) - self._gap
        caption_h = self._caption_height(width)
        if caption_h:
            self._caption.setFixedWidth(room)
            self._caption.move(self._pad, bottom + self._gap)
            bottom += self._gap + caption_h
        self.setFixedSize(width, bottom + self._pad)

    def square_rects(self) -> list[QRect]:
        return list(self._rects)

    def square_labels(self, index: int) -> list[tuple[str, bool]]:
        """The words :meth:`paintEvent` draws on square *index*, each with whether it is centred: ``no mask`` across the middle of
        a skipped plane, then the plane number bottom-left."""
        sq = self.tile.squares[index]
        return ([(NO_MASK, True)] if sq.kind == SKIPPED else []) + [(str(sq.number), False)]

    def square_tip(self, index: int) -> str:
        """The tooltip of square *index*: which cell (the tile's identity), then which plane."""
        sq = self.tile.squares[index]
        plane = square_tip(sq.number, sq.total, sq.kind)
        return f"{self.identity}\n{plane}" if self.identity else plane

    def label_font(self) -> QFont:
        """The font a square's words (its plane number, ``no mask``) are painted in by :meth:`paintEvent`: the type scale's caption
        size. No label is built for them, so the text roles cannot reach them."""
        small = QFont(self.font())
        small.setPixelSize(theme.Typography.caption_size)
        return small

    # -- painting --------------------------------------------------------------------------------------------------
    def paintEvent(self, ev) -> None:  # Qt override
        super().paintEvent(ev)
        painter = QPainter(self)
        painter.setFont(self.label_font())
        for k, (sq, pix, rect) in enumerate(zip(self.tile.squares, self._pixmaps, self._rects)):
            painter.fillRect(rect, QColor(theme.Colors.canvas))
            painter.drawPixmap(rect.x() + (rect.width() - pix.width()) // 2, rect.y() + (rect.height() - pix.height()) // 2, pix)
            ink = {OCCUPIED: theme.Colors.text_primary, FLANK: theme.Colors.text_disabled, SKIPPED: theme.Colors.plot_undefined_ink}[sq.kind]
            if sq.kind == SKIPPED:
                pen = QPen(QColor(theme.Colors.hairline), 1, Qt.DashLine)
                painter.setPen(pen)
                painter.drawRect(rect.adjusted(0, 0, -1, -1))
            if sq.centre:
                painter.setPen(QPen(QColor(theme.Colors.accent), 2))
                painter.drawRect(rect.adjusted(1, 1, -1, -1))
            for text, centred in self.square_labels(k):
                self._label(painter, rect, text, ink, centred)
        painter.end()

    @staticmethod
    def chip_rect(font: QFont, rect: QRect, text: str, centred: bool) -> QRect:
        """Where *text*'s chip sits in square *rect*: centred, or 2 px in from the bottom-left corner."""
        fm = QFontMetrics(font)
        chip = QRect(0, 0, fm.horizontalAdvance(text) + 4, fm.height())
        if centred:
            chip.moveCenter(rect.center())
        else:
            chip.moveBottomLeft(QPoint(rect.left() + 2, rect.bottom() - 2))
        return chip

    @classmethod
    def _label(cls, painter: QPainter, rect: QRect, text: str, ink: str, centred: bool) -> None:
        """*text* in *ink* on a dark chip inside *rect* (so a number reads over any picture)."""
        paint_chip(painter, cls.chip_rect(painter.font(), rect, text, centred), text, ink)

    def eventFilter(self, obj, ev) -> bool:  # Qt override
        if obj is self._header and ev.type() in _HEADER_RESIZING_EVENTS and not self._fitting:
            self._fitting = True
            try:
                self.fit_width(self.width() or self.natural_width())
            finally:
                self._fitting = False
        return super().eventFilter(obj, ev)

    def event(self, ev) -> bool:  # Qt override
        if ev.type() == QEvent.ToolTip:
            pos = ev.pos()
            for k, rect in enumerate(self._rects):
                if rect.contains(pos):
                    QToolTip.showText(ev.globalPos(), self.square_tip(k), self)
                    return True
            QToolTip.hideText()
            return super().event(ev)
        return super().event(ev)


class SideTileWidget(_Tile):
    """The *Side view* tile of one cell: its XY crop over the XZ cut, one scale for both, ``×N`` in the cut's corner."""

    def __init__(self, ctx, desc, tile: SideTile, fit_px: int, identity: str = "", parent=None) -> None:
        super().__init__(ctx, desc, identity, parent)
        self.tile = tile
        self._fit = fit_px
        h, w = tile.xy.shape[:2]
        scale = fit_px / max(h, w)
        size = lambda a: (max(1, round(a.shape[1] * scale)), max(1, round(a.shape[0] * scale)))  # noqa: E731
        self._xy = rgb_to_pixmap(tile.xy).scaled(*size(tile.xy), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        self._xz = rgb_to_pixmap(tile.xz).scaled(*size(tile.xz), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        self._gap = theme.Spacing.xs
        self.setToolTip("\n".join(([identity] if identity else []) + list(tile.lines)))
        self.fit_width(self.natural_width())

    def corner_text(self) -> str:
        """``×3``: the whole-number stretch of Z, printed in the cut's corner (``×1`` at true scale)."""
        return f"×{self.tile.plan.factor}"

    def natural_width(self) -> int:
        return max(self._xy.width(), self._xz.width())

    def fit_width(self, available: int) -> None:
        width = self.natural_width()
        bottom = self._xy.height() + self._gap + self._xz.height()
        caption_h = self._caption_height(width)
        if caption_h:
            self._caption.setFixedWidth(width)
            self._caption.move(0, bottom + self._gap)
            bottom += self._gap + caption_h
        self.setFixedSize(width, bottom)

    def paintEvent(self, ev) -> None:  # Qt override
        super().paintEvent(ev)
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._xy)
        top = self._xy.height() + self._gap
        painter.drawPixmap(0, top, self._xz)
        text = self.corner_text()
        fm = QFontMetrics(painter.font())
        chip = QRect(self.width() - fm.horizontalAdvance(text) - 6, top + 1, fm.horizontalAdvance(text) + 4, fm.height())
        paint_chip(painter, chip, text, theme.Colors.text_primary)
        if self.property("focused"):
            paint_focus_ring(painter, self.rect())
        painter.end()


# ── the gallery the tiles flow in ───────────────────────────────────────────────────────────────────────────────────

class _WidthWatcher(QObject):
    """Calls *on_width* each time its host's width changes. Only the width: the gallery grows taller with every row of tiles
    that lands, and refitting every tile then would cost each new row a walk of the whole gallery (a new tile is fitted where it
    is placed, ``controller.place_tile``)."""

    def __init__(self, host: QWidget, on_width) -> None:
        super().__init__(host)
        self._on_width = on_width

    def eventFilter(self, _obj, event) -> bool:  # Qt naming
        if event.type() == QEvent.Resize and event.size().width() != event.oldSize().width():
            self._on_width()
        return False


def build_gallery(on_width) -> tuple[QWidget, FlowLayout]:
    """The widget the Cell Browser's tiles are placed in and its flow: a flow, not a fixed number of columns, because a strip tile
    is as wide as its squares, so how many fit in a row follows the viewport and the tiles (a phone gets one strip per row, its
    squares wrapped onto a second line). The host reserves the height its rows need (``sync_flow_height``) and calls *on_width*
    each time its width changes, which refits the strips to it. The tiles are a gallery, not a row of controls, which is why the
    flow is built here and not through the page's control band."""
    host = QWidget()
    flow = FlowLayout(host, margin=theme.Spacing.sm, h_spacing=theme.Spacing.xs, v_spacing=theme.Spacing.xs)
    sync_flow_height(host)
    watcher = _WidthWatcher(host, on_width)
    host.installEventFilter(watcher)
    host._width_watcher = watcher          # the filter's Python half must outlive this function
    return host, flow
