"""The editor's neighbouring panes: the frame before and the frame after the one being edited, read-only.

A :class:`NeighbourPane` is a caption over a stack of two pages: a small ``QGraphicsView`` of the frame (its raw picture with
the cells that are not the lineage veiled, every cell outlined in its own state's ink at full hue, the cells of the lineage
ringed as the middle frame rings its picked cell) and a labelled blank for where the field has no frame
on that side (``strip_compute.BLANKS``, under a caption that names only the side, so the words are said once) or a frame with
no label image (``No segmentation at 03h00m`` for a gap, ``strip_compute.no_mask_words``). The caption is one line, cut short
with an ellipsis and given whole as its tooltip; above it the pane keeps empty the room the middle frame's notice takes, so
the three captions and pictures start on one line. The decisions (which cells, which words, the zoom) are
:mod:`.strip_compute`; the frames are read by the editor's own worker with the middle frame's, so nothing here reads a file.

**Same zoom and pan.** The middle frame's canvas reports every change of its view (:attr:`editor_view._Canvas.viewChanged`) and
:meth:`NeighbourPane.follow` applies it: the pane draws its frame at the middle frame's own scale (``strip_compute.pane_scale``,
never below the pane's own fit), so a cell is the same size on screen in all three frames (row U71). A neighbour beside a large
middle frame then shows a region of the field: centred on the cells read in the middle frame and their relatives in the pane,
else on the point the middle frame is centred on, and its caption ends with what it is centred on (``around cell 3``).

**Dimmed in the picture, never in the ink.** Every cell that is not part of the lineage being read is darkened in the raw
frame itself by a black veil (:func:`overlay_compute.dim_veil`) that leaves :data:`overlay_compute.DIM_BRIGHTNESS` of its
brightness, so the parent and the daughters are the brightest cells of the pane. Its outline keeps its state's full hue
(``strip_compute.neighbour_outline``): an outline faded toward the dark ground turned the link inks into other colours, so a
neighbour's cells no longer matched the legend's swatches.

**The lineage is ringed.** The parent (or the daughters) keep their own outline and are ringed in the accent a couple of
screen pixels outside it, by the same ``editor_items_view.RingItem`` the middle frame rings its picked cell with, at this
pane's own scale (:meth:`NeighbourPane.follow` re-scales it). A relative read alone carries no id pill, its id is in the
caption; when several cells are read, a pill in the accent says which picked cell each relative belongs to
(``strip_compute.pill_text``).

**A Link waiting for confirmation, and several cells read at once.** :meth:`NeighbourPane.set_shown` also takes the pane's
*marks* (``strip_compute.PaneMarks``): the cell a waiting Link would make the parent (or the daughter) outlined solid in the
success ink, the cell whose link it would cut outlined dashed in the warning ink, both over the picture and out of the dimming,
and the caption naming both ("parent 2 → 1 (pending)"). When two cells are read together (a swap's two picks) each relative's id
names its cell (``2 (of 5)``) and, with the swap waiting, the cell it would take (``2 (of 5) → 4``).

**Read-only.** A press in a pane is reported (:attr:`NeighbourCanvas.pressed`) to the editor's tools, which refuse it for
every tool but *Link* (``editor_tools_view.EditorTools.neighbour_press``); the wheel zooms the middle frame.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QLabel, QStackedWidget,
    QVBoxLayout, QWidget,
)

from review.features.tracking import editor_compute, overlay_compute, strip_compute
from review.features.tracking import editor_items_view as items
from review.features.tracking.editor_layout_view import caption_height
from review.features.tracking.viewer_view import link_ink
from ui import theme
from widgets.elided_label import ElidedLabel

PANE_NAME_PREFIX = "TrackEditorPane_"
BLANK_NAME_PREFIX = "TrackEditorPaneBlank_"
CAPTION_NAME_PREFIX = "TrackEditorPaneCaption_"
#: The z of the ring round the lineage's cells: above the outlines, the proposal and the pills, as the middle frame's pick ring.
_Z_RING = 17.0


class PaneCaption(ElidedLabel):
    """A neighbour's caption: given less room than its words, it draws the longest of its shortened forms that fits
    (``strip_compute.caption_variants``: whole words dropped, never a name cut in two), and only the shortest is cut with an
    ellipsis; ``text()`` and the tooltip are always the whole caption (row U75)."""

    def __init__(self, parent=None) -> None:
        super().__init__("", parent)
        self._variants: list[str] = [""]

    def set_parts(self, parts) -> None:
        self._variants = strip_compute.caption_variants(parts)
        self.setText(self._variants[0])
        self.update()

    def shown_text(self) -> str:
        """The words drawn at the label's width now (an ellipsis at the end when even the shortest form is cut)."""
        metrics, width = self.fontMetrics(), self.contentsRect().width()
        for text in self._variants:
            if metrics.horizontalAdvance(text) <= width:
                return text
        return metrics.elidedText(self._variants[-1], Qt.ElideRight, width)

    def is_elided(self) -> bool:
        return self.shown_text() != self.text()

    def paintEvent(self, event) -> None:  # noqa: N802 — Qt naming
        shown = self.shown_text()
        if shown == self.text():
            super().paintEvent(event)
            return
        painter = QPainter(self)
        self.style().drawItemText(painter, self.contentsRect(), int(self.alignment() | Qt.AlignVCenter), self.palette(),
                                  self.isEnabled(), shown, self.foregroundRole())
        painter.end()


class NeighbourCanvas(QGraphicsView):
    """A frame that is only read: it reports where it was pressed and asks for the middle frame to zoom."""

    pressed = Signal(QPointF)                # the scene point (pixel-edge units of the label image)
    zoomRequested = Signal(float)            # wheel notches
    resized = Signal()
    moved = Signal(QPoint)                   # the pointer moved over the viewport (its position in the viewport)

    def __init__(self, scene: QGraphicsScene, parent=None) -> None:
        super().__init__(scene, parent)
        self.setBackgroundBrush(QColor(theme.Colors.canvas))
        self.setFrameShape(QGraphicsView.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QGraphicsView.NoAnchor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setMouseTracking(True)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 — Qt naming
        self.moved.emit(event.position().toPoint())
        event.accept()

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
        self._veil: np.ndarray | None = None
        self._state: dict[int, str] = {}
        self._ink_of = link_ink
        self._target: int = 0
        self._target_rgba: np.ndarray | None = None
        self._owners: dict[int, int | tuple[int, ...]] = {}
        self._goes_to: dict[int, int] = {}
        self._marks = strip_compute.PaneMarks()
        self._divided = False                             # the cells shown are across a division (the caption's word)
        self._proposal_rgba: np.ndarray | None = None
        self._centres: dict[int, tuple[float, float]] = {}
        self._boxes: dict[int, tuple[int, int, int, int]] = {}
        self._texts: dict[int, items.IdPill] = {}
        self._around = ""                                 # what the pane centres on when it shows a region (row U71)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(theme.Spacing.xs)
        self._lay = lay
        self._caption = PaneCaption(self)
        self._caption.setObjectName(CAPTION_NAME_PREFIX + side)
        self._caption.setProperty("textRole", "help")
        lay.addWidget(self._caption)
        self._stack = QStackedWidget(self)
        lay.addWidget(self._stack, 1)
        self._scene = QGraphicsScene(self)
        self._picture = QGraphicsPixmapItem()
        self._dim = QGraphicsPixmapItem()
        self._outlines = QGraphicsPixmapItem()
        self._pointed = QGraphicsPixmapItem()
        self._proposal = QGraphicsPixmapItem()
        for z, item in enumerate((self._picture, self._dim, self._outlines, self._proposal, self._pointed)):
            item.setZValue(z)
            self._scene.addItem(item)
        self._edge = items.ImageEdge()
        self._scene.addItem(self._edge)
        self._cut = items.DashedOutline(theme.Colors.warn, 3.5)          # the link a waiting override would cut, dashed on screen
        self._scene.addItem(self._cut)
        self._ring = items.RingItem(theme.Colors.accent, _Z_RING)        # the lineage's cells, ringed as the middle frame's pick
        self._scene.addItem(self._ring)
        self._sampled = (self._picture, self._dim, self._outlines, self._proposal, self._pointed)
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

    def caption_height_for(self, width: int) -> int:
        """How tall the caption is at *width*, measured from its text (``editor_layout_view.caption_height``), for the strip's
        layout."""
        return caption_height(self._caption, width)

    def set_top_room(self, height: int) -> None:
        """Leave *height* pixels empty above the caption: the room the middle frame's notice takes."""
        if self._lay.contentsMargins().top() != height:
            self._lay.setContentsMargins(0, height, 0, 0)

    def set_caption_height(self, height: int) -> None:
        """Make the caption this tall, so every picture of the strip starts on one line."""
        self._caption.setFixedHeight(height)

    def view(self) -> NeighbourCanvas:
        return self._view

    def caption_text(self) -> str:
        """The whole caption (its tooltip); :meth:`caption_shown` is what is drawn at the pane's width."""
        return self._caption.text()

    def caption_shown(self) -> str:
        return self._caption.shown_text()

    def around(self) -> str:
        """What the pane is centred on when it shows less than the whole field (``strip_compute.around_words``), else ``""``."""
        return self._around

    def blank_text(self) -> str | None:
        """The words of the blank when the pane is showing one, else ``None``."""
        return self._blank.text() if self._stack.currentWidget() is self._blank else None

    def timepoint(self) -> str | None:
        return self._timepoint

    def mask(self) -> np.ndarray | None:
        return self._mask

    def shown_labels(self) -> tuple[int, ...]:
        """The labels ringed in the accent ink: the lineage's cells in this pane."""
        return self._shown

    def ring(self) -> items.RingItem:
        """The ring round the lineage's cells (empty when none is shown)."""
        return self._ring

    def id_texts(self) -> dict[int, str]:
        return {label: item.text() for label, item in self._texts.items()}

    def veil_at(self, row: int, col: int) -> int:
        """The opacity (0 to 255) of the black veil over the picture at ``(row, col)``: 0 on the background and on the cells
        of the lineage, :func:`overlay_compute.veil_alpha` on every other cell."""
        veil = self._veil
        if veil is None or not (0 <= row < veil.shape[0] and 0 <= col < veil.shape[1]):
            return 0
        return int(veil[row, col, 3])

    def target_outline_at(self, row: int, col: int) -> tuple[str, int] | None:
        """``(#RRGGBB, alpha)`` of the outline of the target cell at ``(row, col)``, or ``None`` where there is none."""
        rgba = self._target_rgba
        if rgba is None or not (0 <= row < rgba.shape[0] and 0 <= col < rgba.shape[1]) or rgba[row, col, 3] == 0:
            return None
        r, g, b = (int(v) for v in rgba[row, col, :3])
        return f"#{r:02X}{g:02X}{b:02X}", int(rgba[row, col, 3])

    def marks(self) -> strip_compute.PaneMarks:
        """What a Link waiting for confirmation marks in this pane (empty when none waits)."""
        return self._marks

    def proposal_outline_at(self, row: int, col: int) -> tuple[str, int] | None:
        """``(#RRGGBB, alpha)`` of the pixel at ``(row, col)`` of the waiting Link's marks, or ``None`` where there is none."""
        rgba = self._proposal_rgba
        if rgba is None or not (0 <= row < rgba.shape[0] and 0 <= col < rgba.shape[1]) or rgba[row, col, 3] == 0:
            return None
        r, g, b = (int(v) for v in rgba[row, col, :3])
        return f"#{r:02X}{g:02X}{b:02X}", int(rgba[row, col, 3])

    def target_label(self) -> int:
        """The cell outlined as the one a click would make the parent (or daughter) of the picked cell, or ``0``."""
        return self._target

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
        self._mask, self._rgba, self._base, self._veil, self._shown, self._state, self._target = None, None, None, None, (), {}, 0
        self._target_rgba = None
        self._owners, self._goes_to, self._marks, self._proposal_rgba = {}, {}, strip_compute.PaneMarks(), None
        self._divided = False
        self._proposal.setPixmap(QPixmap())
        self._cut.set_region(None)
        self._ring.set_region(None, 1.0)
        self._edge.set_frame(0, 0)
        self._picture.setPixmap(QPixmap())
        self._dim.setPixmap(QPixmap())
        self._outlines.setPixmap(QPixmap())
        self._pointed.setPixmap(QPixmap())

    def show_blank(self, text: str, timepoint: str | None = None) -> None:
        """Show *text* where the frame would be."""
        self._clear()
        self._timepoint = timepoint
        self._caption.set_parts(strip_compute.caption_parts(self.side, timepoint, ()))     # the side alone (row U59)
        self._blank.setText(text)
        self._stack.setCurrentWidget(self._blank)

    def show_frame(self, frame, cell_state: dict[int, str], shown: tuple[int, ...], ink_of=link_ink) -> None:
        """Draw *frame* (an ``EditorFrame`` with a label image) with the cells *shown* ringed and every other cell veiled. Each
        cell is outlined in the ink *ink_of* gives its state in *cell_state* (the link-state inks, or the track colours)."""
        self._clear()
        self._state, self._ink_of = dict(cell_state), ink_of
        mask = frame.mask
        self._timepoint, self._mask, self._shown = frame.timepoint, mask, tuple(shown)
        height, width = mask.shape
        self._scene.setSceneRect(QRectF(0, 0, width, height))
        self._edge.set_frame(width, height)
        if frame.grey is not None and frame.grey.shape == mask.shape:
            grey = np.ascontiguousarray(frame.grey)
            self._picture.setPixmap(QPixmap.fromImage(QImage(grey.data, width, height, width, QImage.Format_Grayscale8).copy()))
        self._base = strip_compute.neighbour_outline(mask, cell_state, ink_of)
        self._centres = editor_compute.label_centres(mask)
        self._boxes = editor_compute.label_boxes(mask)
        self.set_shown(shown)
        self._write_caption()
        self._stack.setCurrentWidget(self._view)

    def set_inks(self, cell_state: dict[int, str], ink_of) -> None:
        """Outline the cells in the inks *ink_of* gives their states in *cell_state*; the cells shown stay as they are."""
        if self._mask is None:
            return
        self._state, self._ink_of = dict(cell_state), ink_of
        self._base = strip_compute.neighbour_outline(self._mask, self._state, ink_of)
        self.set_shown(self._shown, self._owners, self._goes_to, self._marks, self._divided)

    def set_target(self, label: int) -> None:
        """Outline the cell *label* in the success ink, over everything else in the pane (``0``: none)."""
        label = int(label)
        if self._mask is None or label == self._target:
            return
        self._target = label
        if not label or not (self._mask == label).any():
            self._target, self._target_rgba = 0, None
            self._pointed.setPixmap(QPixmap())
            return
        edge = editor_compute.boundary(np.where(self._mask == label, self._mask, 0))
        rgba = np.zeros((*self._mask.shape, 4), dtype=np.uint8)
        rgba[edge, :3] = editor_compute._rgb(theme.Colors.success)
        rgba[edge, 3] = 255
        self._target_rgba = rgba = np.ascontiguousarray(rgba)
        height, width = self._mask.shape
        self._pointed.setPixmap(QPixmap.fromImage(QImage(rgba.data, width, height, 4 * width, QImage.Format_RGBA8888).copy()))

    def set_shown(self, shown, owners: dict[int, int | tuple[int, ...]] | None = None, goes_to: dict[int, int] | None = None,
                  marks: strip_compute.PaneMarks | None = None, divided: bool = False) -> None:
        """Ring the cells *shown* in the accent ink and veil every other cell; the picture and every outline stay.

        *owners* names, for each relative, the cell it belongs to (given when several cells are read), *goes_to* the cell a
        waiting swap would give each parent to, and *marks* what a waiting Link outlines (the target solid in the success
        ink, the cell it would cut dashed in the warning ink); a marked cell is drawn as marked, never as a relative.
        *divided* says the cells shown are across a division, which the caption then calls parents or daughters."""
        if self._base is None or self._mask is None:
            return
        for item in self._texts.values():
            self._scene.removeItem(item)
        self._texts = {}
        self._owners, self._goes_to = dict(owners or {}), dict(goes_to or {})
        self._marks = marks or strip_compute.PaneMarks()
        self._divided = bool(divided)
        marked = {*self._marks.target, *self._marks.cut}
        self._shown = tuple(int(v) for v in shown if int(v) not in marked)
        height, width = self._mask.shape
        self._rgba = self._base
        self._ring.set_region(items.region_path(self._mask, self._shown) if self._shown else None, self._view.transform().m11())
        self._veil = np.ascontiguousarray(overlay_compute.dim_veil(self._mask, (*self._shown, *marked), theme.Colors.ink_dark))
        self._dim.setPixmap(QPixmap.fromImage(QImage(self._veil.data, width, height, 4 * width, QImage.Format_RGBA8888).copy()))
        rgba = np.ascontiguousarray(self._rgba)
        self._outlines.setPixmap(QPixmap.fromImage(QImage(rgba.data, width, height, 4 * width, QImage.Format_RGBA8888).copy()))
        if marked:
            self._proposal_rgba = np.ascontiguousarray(strip_compute.proposal_outline(
                self._mask, self._marks.target, self._marks.cut, theme.Colors.success, theme.Colors.warn))
            shown_target = np.ascontiguousarray(strip_compute.proposal_outline(
                self._mask, self._marks.target, (), theme.Colors.success, theme.Colors.warn))
            self._proposal.setPixmap(QPixmap.fromImage(
                QImage(shown_target.data, width, height, 4 * width, QImage.Format_RGBA8888).copy()))
            self._cut.set_region(items.region_path(self._mask, self._marks.cut) if self._marks.cut else None)
        else:
            self._proposal_rgba = None
            self._proposal.setPixmap(QPixmap())
            self._cut.set_region(None)
        for label in self._shown:
            words = strip_compute.pill_text(label, self._owners.get(label), self._goes_to.get(label))
            if words:
                self._write_id(label, words, theme.Colors.accent)
        for label in self._marks.target:
            self._write_id(label, str(label), theme.Colors.success)
        for label in self._marks.cut:
            self._write_id(label, str(label), theme.Colors.warn)
        self._place_ids()
        self._write_caption()

    def _write_caption(self) -> None:
        self._caption.set_parts(strip_compute.caption_parts(self.side, self._timepoint, self._shown, self._owners, self._goes_to,
                                                            self._marks.words, self._around, self._divided))

    def _write_id(self, label: int, text: str, ink: str) -> None:
        """Write *text* on a pill edged in *ink*, above the veil and every outline, beside the cell *label*
        (:meth:`_place_ids`)."""
        if label not in self._boxes:
            return
        pill = items.IdPill(text, ink, QFont(self.font()))
        self._scene.addItem(pill)
        self._texts[label] = pill

    def _place_ids(self) -> None:
        """Place the pills beside their cells at the pane's zoom, on the picture and over no other pill (rows U73, U75). The
        pane writes few, and each is one it means to show, so every one is kept."""
        if self._mask is None or not self._texts:
            return
        items.place_pills(self._texts, self._boxes, (self._mask.shape[1], self._mask.shape[0]), self._view.transform().m11(),
                          list(self._texts))

    # ── zoom and pan ────────────────────────────────────────────────────────────────────────────────────────

    def follow(self, current: QGraphicsView, box=None, labels=()) -> None:
        """Take the middle frame's zoom (row U71): drawn at its scale (``strip_compute.pane_scale``, never less than this pane's
        fit, where it shows the whole field) and centred on *box*, the cells read in the middle frame (*labels*), together
        with their relatives in this pane; with no cell read, on the point the middle frame is centred on. The caption says
        what the pane is centred on whenever it shows less than the whole field."""
        if self._scene.sceneRect().isEmpty() or self._stack.currentWidget() is not self._view:
            return
        self._view.fitInView(self._scene.sceneRect(), Qt.KeepAspectRatio)
        fit = self._view.transform().m11()
        scale = strip_compute.pane_scale(current.transform().m11(), fit)
        around = ""
        if scale > fit * (1 + 1e-6):
            self._view.scale(scale / fit, scale / fit)
            own = [self._boxes.get(v) for v in (*self._shown, *self._marks.target, *self._marks.cut)]
            region = strip_compute.around_box([box, *own] if box is not None else [])
            if region is None:
                self._view.centerOn(current.mapToScene(current.viewport().rect().center()))
                labels = ()
            else:
                self._view.centerOn(QPointF((region[1] + region[3]) / 2.0, (region[0] + region[2]) / 2.0))
            around = strip_compute.around_words(labels)
        if around != self._around:
            self._around = around
            self._write_caption()
        self._sample()

    def _sample(self) -> None:
        """Pictures drawn nearest-neighbour when the pane magnifies them and smooth when it reduces them; the ring kept its
        screen-pixel standoff at the pane's new scale."""
        items.set_sampling(self._sampled, self._view.transform().m11())
        self._ring.set_scale(self._view.transform().m11())
        self._place_ids()

