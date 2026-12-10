"""The scene items the editor draws over a frame, each measured in screen pixels where its look depends on the zoom (row U23).

A label image is drawn at its own resolution and the view scales it, so anything that must keep one screen size at any zoom
cannot be a pixel of the image. Four small items do that:

* :class:`IdPill` writes a cell's id in the text ink on a dark pill whose edge is the cell's outline ink, beside the cell, at
  a fixed screen size; :func:`place_pills` places a frame's pills so none covers another or another cell (rows U73, U75). The id is the signal; the pill's edge is the colour, so a colour is never the only one.
* :class:`RingItem` marks a picked cell with a double ring a couple of screen pixels outside its edge, leaving the cell's own
  pixels untouched, so the cell that was picked is still seen; being double, it is told from a link-state outline by its shape.
* :class:`DashedOutline` draws a lost cell's ghost, or the link a waiting override would cut, with a dashed cosmetic pen: a
  dash is as long on screen at 1:1 as at 12:1 (a dash measured in label pixels was a 26 px blob when zoomed in).
* :func:`set_sampling` draws the outline images nearest-neighbour when the view magnifies them and smooth when it reduces
  them (``overlay_compute.magnified``).

The decisions about *which* cells are Qt-free elsewhere (``overlay_compute``, ``strip_compute``); this module only draws.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainterPath, QPainterPathStroker, QPen
from PySide6.QtWidgets import QGraphicsItem, QGraphicsPathItem, QGraphicsPixmapItem, QGraphicsRectItem, QGraphicsSimpleTextItem

from review.features.tracking import overlay_compute
from ui import theme

#: The z of an id pill: above the outlines, below the onion skin, the ghosts and the rings.
Z_ID = 16.0
#: The z of the picture's edge: above the picture and every outline, below the pills, the onion skin and the rings.
Z_EDGE = 15.0


def set_sampling(items: Iterable[QGraphicsPixmapItem], scale: float) -> None:
    """Draw each pixmap item nearest-neighbour when a view at *scale* magnifies it, smooth when it reduces it."""
    mode = Qt.FastTransformation if overlay_compute.magnified(scale) else Qt.SmoothTransformation
    for item in items:
        item.setTransformationMode(mode)


def region_path(mask: np.ndarray, labels: Iterable[int]) -> QPainterPath:
    """The outline of the cells *labels* of *mask* as one path, in image-pixel coordinates (a pixel's corner is its integer
    coordinate): each row's runs of those cells joined into the polygon of the region."""
    selected = np.isin(np.asarray(mask), list(labels))
    path = QPainterPath()
    for row in np.nonzero(selected.any(axis=1))[0]:
        padded = np.concatenate(([0], selected[row].astype(np.int8), [0]))
        change = np.diff(padded)
        for start, end in zip(np.nonzero(change == 1)[0], np.nonzero(change == -1)[0]):
            path.addRect(QRectF(float(start), float(row), float(end - start), 1.0))
    return path.simplified()


def _cosmetic(ink: str, style: Qt.PenStyle = Qt.SolidLine) -> QPen:
    pen = QPen(QColor(ink))
    pen.setCosmetic(True)
    pen.setWidthF(theme.Spacing.xs / 2)
    pen.setStyle(style)
    return pen


class ImageEdge(QGraphicsRectItem):
    """A one-pixel hairline around the picture (``Colors.hairline``, cosmetic: one screen pixel at any zoom) so the image has an
    edge of its own against the canvas it is shown on, whatever it holds at its borders."""

    def __init__(self) -> None:
        super().__init__()
        pen = QPen(QColor(theme.Colors.hairline))
        pen.setCosmetic(True)
        pen.setWidth(theme.Metrics.hairline)
        self.setPen(pen)
        self.setBrush(Qt.NoBrush)
        self.setZValue(Z_EDGE)

    def set_frame(self, width: float, height: float) -> None:
        """Surround a picture *width* x *height* (``0`` x ``0``: no picture, no edge)."""
        self.setRect(QRectF(0.0, 0.0, width, height))
        self.setVisible(width > 0 and height > 0)


def _pill_face(font: QFont) -> QFont:
    """*font* at the caption size: the face an IdPill paints its id in (a graphics item the text roles do not reach)."""
    face = QFont(font)
    face.setPixelSize(theme.Typography.caption_size)
    return face


class IdPill(QGraphicsRectItem):
    """A cell's id: the text ink on a dark pill edged in *ink*, a fixed size on screen, beside the cell (:func:`place_pills`)."""

    def __init__(self, text: str, ink: str, font: QFont) -> None:
        super().__init__()
        self._text, self._ink = text, ink
        self._label = QGraphicsSimpleTextItem(text, self)
        self._label.setFont(_pill_face(font))
        self._label.setBrush(QColor(theme.Colors.text_primary))
        box = self._label.boundingRect()
        pad = theme.Spacing.xs / 2
        # ``pos`` is the pill's top-left corner, in image coordinates; the pill's own size is in screen pixels.
        self.setRect(QRectF(0.0, 0.0, box.width() + 2 * pad, box.height() + 2 * pad))
        self._label.setPos(pad, pad)
        self.setBrush(QColor(theme.Colors.ink_dark))
        self.set_ink(ink)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        self.setZValue(Z_ID)

    def text(self) -> str:
        """The id as written."""
        return self._text

    def ink(self) -> str:
        """The ``#RRGGBB`` the pill's edge is drawn in: the colour of the cell's outline."""
        return QColor(self._ink).name().upper()

    def set_ink(self, ink: str) -> None:
        self._ink = ink
        self.setPen(_cosmetic(ink))

    def place(self, x: float, y: float) -> None:
        """Put the pill's top-left corner at the image point ``(x, y)``."""
        self.setPos(QPointF(x, y))


#: Screen pixels between a cell's box and its id pill.
PILL_GAP = 1


def place_pills(pills: dict, boxes: dict, frame: tuple[float, float], scale: float, first=()) -> None:
    """Place each pill of *pills* (``{label: IdPill}``) beside its cell for a view at *scale* (screen pixels per image pixel),
    from ``overlay_compute.place_tags``: inside the *frame* (its width and height), over no other pill and, unless its label is
    one of *first* (the picked and hovered cells, which always keep theirs), over no other cell; a pill with no such spot is
    hidden until a zoom or a pick gives it one (rows U73, U75)."""
    scale = scale if scale > 0 else 1.0
    sizes = {label: (pill.rect().width() / scale, pill.rect().height() / scale) for label, pill in pills.items()}
    where = overlay_compute.place_tags(boxes, sizes, frame, first, gap=PILL_GAP / scale)
    for label, pill in pills.items():
        spot = where.get(label)
        if spot is not None:
            pill.place(*spot)
        pill.setVisible(spot is not None)


class RingItem(QGraphicsPathItem):
    """A double ring around a region in *ink*: two lines of the cosmetic pen's width, the inner one :attr:`standoff` screen
    pixels outside the region's edge and the outer one :attr:`spacing` screen pixels beyond it, so a pen's width of gap
    separates them. The region's own pixels stay visible.

    The ring is double so that its *shape* alone tells it from a link-state outline, which is always one band (row U85): the
    accent of the pick is close in colour to the violet state's ink under deuteranopia, and a double line is something no
    state outline draws. ``tests/test_tracking_pick_ring_shape.py`` measures it with colour ignored."""

    def __init__(self, ink: str, z: float) -> None:
        super().__init__()
        self.setPen(_cosmetic(ink))
        self.setBrush(Qt.NoBrush)
        self.setZValue(z)
        self._region = QPainterPath()
        self._scale = 1.0
        self.standoff = theme.Spacing.xs / 2
        #: Screen pixels from the inner line's centre to the outer line's: twice the pen's width, so the gap is one width.
        self.spacing = 2 * self.pen().widthF()

    def set_region(self, region: QPainterPath | None, scale: float) -> None:
        """Ring *region* (an image-space path; ``None`` clears it) for a view at *scale*."""
        self._region = QPainterPath() if region is None else region
        self.set_scale(scale)

    def set_scale(self, scale: float) -> None:
        self._scale = scale if scale > 0 else 1.0
        if self._region.isEmpty():
            self.setPath(QPainterPath())
            return
        path = QPainterPath()
        for out in (self.standoff, self.standoff + self.spacing):
            stroker = QPainterPathStroker()
            stroker.setWidth(2 * out / self._scale)
            path.addPath(self._region.united(stroker.createStroke(self._region)))
        self.setPath(path)

    def is_empty(self) -> bool:
        return self._region.isEmpty()


class DashedOutline(QGraphicsPathItem):
    """A region's outline in *ink* with a dashed cosmetic pen: dashes and gaps are the same length on screen at every zoom."""

    def __init__(self, ink: str, z: float) -> None:
        super().__init__()
        self.setPen(_cosmetic(ink, Qt.DashLine))
        self.setBrush(Qt.NoBrush)
        self.setZValue(z)

    def set_region(self, region: QPainterPath | None) -> None:
        self.setPath(QPainterPath() if region is None else region)

    def dash_pattern(self) -> list[float]:
        """The pen's dash and gap lengths, in multiples of its width (what Qt draws: a dash and a gap that is half of it)."""
        return list(self.pen().dashPattern())

    def pen_width(self) -> float:
        return self.pen().widthF()
