"""The editor's neighbouring panes: the frame before and the frame after the one being edited, read-only.

A :class:`NeighbourPane` is a caption over a stack of two pages: a small ``QGraphicsView`` of the frame (its raw picture, its
cells dimmed, the cells of the lineage in the accent ink with their ids) and a labelled blank for where the field has no frame
on that side (``strip_compute.BLANKS``). The decisions (which cells, which words, the zoom) are
:mod:`.strip_compute`; the frames are read by the editor's own worker with the middle frame's, so nothing here reads a file.

**Same zoom and pan.** The middle frame's canvas reports every change of its view (:attr:`editor_view._Canvas.viewChanged`) and
:meth:`NeighbourPane.follow` applies it: the pane fits its own frame to its own size, then applies the middle frame's zoom
*relative to its fit* (``strip_compute.relative_zoom``) and centres on the scene point the middle frame is centred on. A pane
is narrower than the middle frame, so it is the same share of the field at the same relative zoom rather than the same number
of screen pixels per image pixel.

**Read-only.** A press in a pane is reported (:attr:`NeighbourCanvas.pressed`) to the editor's tools, which refuse it for
every tool but *Link* (``editor_tools_view.EditorTools.neighbour_press``); the wheel zooms the middle frame.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPixmap, QTransform
from PySide6.QtWidgets import (
    QGraphicsItem, QGraphicsPixmapItem, QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView, QLabel, QStackedWidget,
    QVBoxLayout, QWidget,
)

from review.features.tracking import editor_compute, strip_compute
from review.features.tracking.viewer_view import link_ink
from ui import theme

PANE_NAME_PREFIX = "TrackEditorPane_"
BLANK_NAME_PREFIX = "TrackEditorPaneBlank_"
CAPTION_NAME_PREFIX = "TrackEditorPaneCaption_"


class NeighbourCanvas(QGraphicsView):
    """A frame that is only read: it reports where it was pressed and asks for the middle frame to zoom."""

    pressed = Signal(QPointF)                # the scene point (pixel-edge units of the label image)
    zoomRequested = Signal(float)            # wheel notches
    resized = Signal()

    def __init__(self, scene: QGraphicsScene, parent=None) -> None:
        super().__init__(scene, parent)
        self.setBackgroundBrush(QColor(theme.Colors.control))
        self.setFrameShape(QGraphicsView.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QGraphicsView.NoAnchor)
        self.setFocusPolicy(Qt.NoFocus)

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        self.resized.emit()

    def wheelEvent(self, event) -> None:  # noqa: N802 — Qt naming
        notches = event.angleDelta().y() / 120.0
        if notches:
            self.zoomRequested.emit(notches)
        event.accept()

    def mousePressEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if event.button() == Qt.LeftButton:
            self.pressed.emit(self.mapToScene(event.position().toPoint()))
        event.accept()


class NeighbourPane(QWidget):
    """One side of the strip: ``previous`` or ``next``."""

    pressed = Signal(str, QPointF)           # side, scene point
    zoomRequested = Signal(float)

    def __init__(self, side: str, parent=None) -> None:
        super().__init__(parent)
        self.side = side
        self.setObjectName(PANE_NAME_PREFIX + side)
        self._timepoint: str | None = None
        self._shown: tuple[int, ...] = ()
        self._mask: np.ndarray | None = None
        self._rgba: np.ndarray | None = None
        self._base: np.ndarray | None = None
        self._centres: dict[int, tuple[float, float]] = {}
        self._texts: dict[int, QGraphicsSimpleTextItem] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(theme.Spacing.xs)
        self._caption = QLabel("", self)
        self._caption.setObjectName(CAPTION_NAME_PREFIX + side)
        self._caption.setProperty("textRole", "help")
        self._caption.setWordWrap(True)
        lay.addWidget(self._caption)
        self._stack = QStackedWidget(self)
        lay.addWidget(self._stack, 1)
        self._scene = QGraphicsScene(self)
        self._picture = QGraphicsPixmapItem()
        self._outlines = QGraphicsPixmapItem()
        self._outlines.setTransformationMode(Qt.SmoothTransformation)
        self._scene.addItem(self._picture)
        self._scene.addItem(self._outlines)
        self._view = NeighbourCanvas(self._scene, self)
        self._view.pressed.connect(lambda point: self.pressed.emit(self.side, point))
        self._view.zoomRequested.connect(self.zoomRequested)
        self._blank = QLabel("", self)
        self._blank.setObjectName(BLANK_NAME_PREFIX + side)
        self._blank.setAlignment(Qt.AlignCenter)
        self._blank.setWordWrap(True)
        self._blank.setProperty("textRole", "help")
        self._stack.addWidget(self._view)
        self._stack.addWidget(self._blank)

    # ── what tests and the editor read ──────────────────────────────────────────────────────────────────────

    def view(self) -> NeighbourCanvas:
        return self._view

    def caption_text(self) -> str:
        return self._caption.text()

    def blank_text(self) -> str | None:
        """The words of the blank when the pane is showing one, else ``None``."""
        return self._blank.text() if self._stack.currentWidget() is self._blank else None

    def timepoint(self) -> str | None:
        return self._timepoint

    def mask(self) -> np.ndarray | None:
        return self._mask

    def shown_labels(self) -> tuple[int, ...]:
        """The labels outlined in the accent ink."""
        return self._shown

    def id_texts(self) -> dict[int, str]:
        return {label: item.text() for label, item in self._texts.items()}

    def outline_at(self, row: int, col: int) -> tuple[str, int] | None:
        """``(#RRGGBB, alpha)`` of the outline pixel at ``(row, col)``, or ``None`` where there is none."""
        rgba = self._rgba
        if rgba is None or not (0 <= row < rgba.shape[0] and 0 <= col < rgba.shape[1]) or rgba[row, col, 3] == 0:
            return None
        r, g, b = (int(v) for v in rgba[row, col, :3])
        return f"#{r:02X}{g:02X}{b:02X}", int(rgba[row, col, 3])

    # ── showing ─────────────────────────────────────────────────────────────────────────────────────────────

    def _clear(self) -> None:
        for item in self._texts.values():
            self._scene.removeItem(item)
        self._texts = {}
        self._mask, self._rgba, self._base, self._shown = None, None, None, ()
        self._picture.setPixmap(QPixmap())
        self._outlines.setPixmap(QPixmap())

    def show_blank(self, text: str, timepoint: str | None = None) -> None:
        """Show *text* where the frame would be."""
        self._clear()
        self._timepoint = timepoint
        self._caption.setText(strip_compute.caption(self.side, timepoint, ()) if timepoint else text)
        self._blank.setText(text)
        self._stack.setCurrentWidget(self._blank)

    def show_frame(self, frame, cell_state: dict[int, str], shown: tuple[int, ...]) -> None:
        """Draw *frame* (an ``EditorFrame`` with a label image) dimmed, with the cells *shown* outlined in the accent."""
        self._clear()
        mask = frame.mask
        self._timepoint, self._mask, self._shown = frame.timepoint, mask, tuple(shown)
        height, width = mask.shape
        self._scene.setSceneRect(QRectF(0, 0, width, height))
        if frame.grey is not None and frame.grey.shape == mask.shape:
            grey = np.ascontiguousarray(frame.grey)
            self._picture.setPixmap(QPixmap.fromImage(QImage(grey.data, width, height, width, QImage.Format_Grayscale8).copy()))
        self._base = strip_compute.dimmed_outline(mask, cell_state, link_ink)
        self._centres = editor_compute.label_centres(mask)
        self.set_shown(shown)
        self._caption.setText(strip_compute.caption(self.side, frame.timepoint, shown))
        self._stack.setCurrentWidget(self._view)

    def set_shown(self, shown) -> None:
        """Outline the cells *shown* in the accent ink (with their ids) and dim every other cell; the picture stays."""
        if self._base is None or self._mask is None:
            return
        for item in self._texts.values():
            self._scene.removeItem(item)
        self._texts = {}
        self._shown = tuple(int(v) for v in shown)
        height, width = self._mask.shape
        self._rgba = strip_compute.highlighted(self._base, self._mask, self._shown, theme.Colors.accent)
        rgba = np.ascontiguousarray(self._rgba)
        self._outlines.setPixmap(QPixmap.fromImage(QImage(rgba.data, width, height, 4 * width, QImage.Format_RGBA8888).copy()))
        centres = self._centres
        font = QFont(self.font())
        for label in self._shown:
            if label not in centres:
                continue
            row, col = centres[label]
            item = QGraphicsSimpleTextItem(str(label))
            item.setFont(font)
            item.setBrush(QColor(theme.Colors.accent))
            item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
            box = item.boundingRect()
            item.setTransform(QTransform.fromTranslate(-box.width() / 2.0, -box.height() / 2.0))
            item.setPos(QPointF(col + 0.5, row + 0.5))
            self._scene.addItem(item)
            self._texts[label] = item
        self._caption.setText(strip_compute.caption(self.side, self._timepoint, self._shown))

    # ── zoom and pan ────────────────────────────────────────────────────────────────────────────────────────

    def follow(self, current: QGraphicsView, fitted: bool) -> None:
        """Take the middle frame's view: fitted when it is, else the same zoom past the fit, centred on the same point."""
        if self._scene.sceneRect().isEmpty() or self._stack.currentWidget() is not self._view:
            return
        self._view.fitInView(self._scene.sceneRect(), Qt.KeepAspectRatio)
        if fitted:
            return
        size, rect = current.viewport().size(), current.sceneRect()
        current_fit = strip_compute.fit_scale(size.width(), size.height(), int(rect.width()), int(rect.height()))
        zoom = strip_compute.relative_zoom(current.transform().m11(), current_fit)
        self._view.scale(zoom, zoom)
        self._view.centerOn(current.mapToScene(current.viewport().rect().center()))

