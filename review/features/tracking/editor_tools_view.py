"""The editor's tools: what a click, a key or a button does to the field on show (rows U2 to U6).

:class:`EditorTools` is attached to a :class:`~review.features.tracking.editor_view.TrackEditor`. It fills the editor's tool
row with one checkable button per tool, receives the canvas's mouse and key events, draws what is in progress above the
picture, and saves through the controller's two writers. The rules (coordinates, the polygon, the operations, the sentences,
the undo history) are in :mod:`.editor_tools_compute`; this module is only the Qt that carries them.

**The tools** (one active at a time, each with its key in the toolbar): *Draw* places the vertices of a new cell; *Redraw*
picks a cell and then draws its new edge; *Erase cell* removes a cell's pixels (a mask ``delete``); *Merge* picks two or
more cells and waits for a confirmation in the window; *Link* picks a cell, lets the person step to an earlier frame, and
picks its parent; *Cut* cuts a cell's link to its parent; *Remove from tracks* is the track ``delete``. Nothing relinks
anything by itself (decision D3): a cell that is drawn, redrawn or merged keeps the links the store gives it, and a link is
made only by the *Link* tool.

**Every operation is previewed before it is saved** (row U5). :meth:`EditorTools._commit` is the one place an operation
leaves this module: it asks the controller what the operation would do (``preview_mask_ops`` / ``preview_track_ops``), and
if the preview does not apply it, shows the reason in the editor's message line and writes nothing; only an applied preview
goes on to ``apply_mask_ops`` / ``apply_track_ops``. While a polygon is being drawn it is previewed in the picture too, with
the pixels it would take and the cells it would empty (decision D2).

**Undo and redo** (row U6) withdraw an edit's operations by id (``withdraw_mask_ops`` / ``withdraw_track_ops``) and write
them again; the history is this window's, per field, and starts empty.

**The raw images** (decision D11): without ``in/<WELL>.zip`` the four mask tools are disabled, the reason their tooltip
and the editor's note; the track tools still work.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QGraphicsEllipseItem, QGraphicsItem, QGraphicsPathItem, QGraphicsPixmapItem

from review.features.tracking import _frame_masks, _remeasure_reads, editor_compute, strip_compute
from review.features.tracking import controller as trc
from review.features.tracking import editor_tools_compute as tc
from review.persistence.mask_edits import mint_label
from review.persistence.track_edits import EditsFormatTooNew, EditsUnreadable, read_edits
from ui import buttons, theme

log = logging.getLogger(__name__)

#: Object names a test or another module finds the parts by.
TOOL_BUTTON_PREFIX = "TrackEditorTool_"
UNDO_NAME, REDO_NAME = "TrackEditorUndo", "TrackEditorRedo"
CONFIRM_NAME, CANCEL_NAME = "TrackEditorConfirm", "TrackEditorCancel"

#: The opacity of the preview of the pixels a polygon would take (the colours are the theme's).
PREVIEW_ALPHA = 110

_Z_PREVIEW, _Z_PICK, _Z_SKETCH = 20.0, 21.0, 22.0


def _rgba(mask: np.ndarray, ink: str, alpha: int) -> np.ndarray:
    out = np.zeros((*mask.shape, 4), dtype=np.uint8)
    out[mask, :3] = editor_compute._rgb(ink)
    out[mask, 3] = alpha
    return out


def _pixmap(rgba: np.ndarray) -> QPixmap:
    rgba = np.ascontiguousarray(rgba)
    height, width = rgba.shape[:2]
    return QPixmap.fromImage(QImage(rgba.data, width, height, 4 * width, QImage.Format_RGBA8888).copy())


class EditorTools:
    """The tools of one editor window (see the module docstring)."""

    def __init__(self, editor) -> None:
        self._editor = editor
        self.tool: str | None = None
        self.sketch = tc.Sketch()
        self.picks: list[int] = []
        self.link_child: tuple[str, str, int] | None = None
        self.history = tc.History()
        self.mask_reason: str | None = None
        self._data_dir: Path | None = None
        self._frame_tp: str | None = None
        self._covered: np.ndarray | None = None
        self._building = True
        self._buttons: dict[str, object] = {}
        self._build()
        self._building = False

    # ── building ────────────────────────────────────────────────────────────────────────────────────────────

    def _build(self) -> None:
        editor = self._editor
        row = editor.tool_row.layout()
        for tool in tc.TOOLS:
            button = buttons.mode_tool(tc.tool_text(tool), editor.tool_row)
            button.setObjectName(TOOL_BUTTON_PREFIX + tool)
            button.setAccessibleName(tool)
            button.setToolTip(f"{tc.HINTS[tool]} Key: {tc.SHORTCUTS[tool]}.")
            button.toggled.connect(lambda on, t=tool: self._toggled(t, on))
            row.addWidget(button)
            self._buttons[tool] = button
        self._undo = buttons.default("Undo", editor.tool_row)
        self._undo.setObjectName(UNDO_NAME)
        self._undo.setToolTip("Withdraw the last edit saved in this window. Key: Ctrl+Z.")
        self._undo.clicked.connect(lambda _c=False: self.undo())
        self._redo = buttons.default("Redo", editor.tool_row)
        self._redo.setObjectName(REDO_NAME)
        self._redo.setToolTip("Write back the edit that was just undone. Key: Ctrl+Shift+Z or Ctrl+Y.")
        self._redo.clicked.connect(lambda _c=False: self.redo())
        self._confirm = buttons.primary("Merge", editor.tool_row)
        self._confirm.setObjectName(CONFIRM_NAME)
        self._confirm.clicked.connect(lambda _c=False: self._merge())
        self._cancel = buttons.quiet("Cancel", editor.tool_row)
        self._cancel.setObjectName(CANCEL_NAME)
        self._cancel.clicked.connect(lambda _c=False: self.cancel())
        for widget in (self._undo, self._redo, self._confirm, self._cancel):
            row.addWidget(widget)
        row.addStretch(1)
        self._confirm.hide()
        self._cancel.hide()
        editor.tool_row.show()
        scene = editor._scene
        self._take_item = QGraphicsPixmapItem()
        self._pick_item = QGraphicsPixmapItem()
        self._path_item = QGraphicsPathItem()
        pen = QPen(QColor(theme.Colors.accent))
        pen.setCosmetic(True)
        self._path_item.setPen(pen)
        self._dots: list[QGraphicsEllipseItem] = []
        for item, z in ((self._take_item, _Z_PREVIEW), (self._pick_item, _Z_PICK), (self._path_item, _Z_SKETCH)):
            item.setZValue(z)
            scene.addItem(item)
        editor.canvas().handler = self
        editor.frameShown.connect(self._on_frame)
        self._sync_buttons()

    # ── what tests and the editor read ──────────────────────────────────────────────────────────────────────

    def button(self, name: str):
        """The toolbar button of tool *name* (or ``"Undo"`` / ``"Redo"``)."""
        return {"Undo": self._undo, "Redo": self._redo}.get(name) or self._buttons[name]

    def confirm_button(self):
        return self._confirm

    def vertices(self) -> list[list[int]]:
        return [list(v) for v in self.sketch.vertices]

    def preview_pixels(self) -> np.ndarray | None:
        """The boolean image of the pixels the polygon in progress would cover, or ``None`` before it has three vertices."""
        return None if self._covered is None else self._covered.copy()

    def picked(self) -> list[int]:
        return list(self.picks)

    # ── availability (decision D11) ─────────────────────────────────────────────────────────────────────────

    def field_changed(self) -> None:
        """A field was opened: forget the edits of the last one and re-read whether the raw images are here."""
        self.history.forget()
        self.cancel()
        self._data_dir = self._current_dir()
        self.refresh_availability()

    def discard(self) -> None:
        """The dataset under the editor was replaced: drop a half-drawn shape and the undo history, which name the old
        dataset's cells and files, and forget which dataset the edits were for."""
        self.history.forget()
        self.cancel()
        self._data_dir = None
        self._sync_buttons()

    def _current_dir(self) -> Path | None:
        data_dir = self._editor.ctx.state.dataset.data_dir
        return Path(data_dir) if data_dir else None

    def _dataset_moved(self) -> bool:
        """Whether the dataset now loaded is not the one this field was opened on. Said in the message line; nothing is
        written. The window is closed by the dataset load itself, so this is the second line of defence."""
        if self._current_dir() == self._data_dir:
            return False
        self._say("Not saved: the dataset changed since this field was opened. Open the field again.")
        return True

    def refresh_availability(self) -> None:
        editor = self._editor
        dataset = editor.ctx.state.dataset
        out_dir = getattr(dataset, "data_dir", None)
        if editor.well and out_dir:
            refusal = _remeasure_reads.refusal_for(Path(out_dir), getattr(dataset, "in_dir", None), editor.well)
        else:
            refusal = "" if not editor.well else "this dataset has no output folder"
        self.mask_reason = tc.mask_tools_reason(refusal)
        self._sync_buttons()
        if self.mask_reason and self.tool in tc.MASK_TOOLS:
            self._buttons[self.tool].setChecked(False)

    def _sync_buttons(self) -> None:
        for tool in tc.TOOLS:
            button = self._buttons[tool]
            blocked = self.mask_reason if tool in tc.MASK_TOOLS else None
            button.setEnabled(blocked is None)
            button.setToolTip(blocked or f"{tc.HINTS[tool]} Key: {tc.SHORTCUTS[tool]}.")
        self._undo.setEnabled(self.history.can_undo())
        self._redo.setEnabled(self.history.can_redo())

    # ── choosing a tool ─────────────────────────────────────────────────────────────────────────────────────

    def select(self, tool: str | None) -> None:
        """Arm *tool* (``None``: none). Only one is armed at a time."""
        if tool is not None and not self._buttons[tool].isEnabled():
            self._say(self._buttons[tool].toolTip())
            return
        if tool is None:
            if self.tool is not None:
                self._buttons[self.tool].setChecked(False)
            return
        self._buttons[tool].setChecked(True)

    def _toggled(self, tool: str, on: bool) -> None:
        if self._building:
            return
        if not on:
            if self.tool == tool:
                self.tool = None
                self.cancel()
            return
        previous = self.tool
        self.tool = tool
        if previous is not None and previous != tool:
            self._buttons[previous].blockSignals(True)
            self._buttons[previous].setChecked(False)
            self._buttons[previous].blockSignals(False)
        self.cancel()
        self._say(self._prompt())

    def _prompt(self) -> str:
        return {
            tc.DRAW: "Draw: click around the edge of the new cell.",
            tc.REDRAW: "Redraw: click the cell to redraw.",
            tc.ERASE: "Erase cell: click the cell to erase.",
            tc.MERGE: "Merge: click two or more cells.",
            tc.LINK: "Link: click a cell, then its parent in the previous frame or its daughter in the next (or step to an earlier frame and click the parent).",
            tc.CUT: "Cut: click the cell whose link to its parent is to be cut.",
            tc.REMOVE: "Remove from tracks: click the cell to take out of the tracks.",
        }.get(self.tool or "", "")

    def _say(self, text: str) -> None:
        self._editor.set_message(text)

    # ── the canvas's events ─────────────────────────────────────────────────────────────────────────────────

    def press(self, scene: QPointF, viewport) -> bool:
        """A left press on the picture at scene point *scene* (viewport point *viewport*). ``True`` when a tool took it."""
        if self.tool is None:
            return False
        mask = self._editor.mask()
        if mask is None or self._editor.shown_timepoint() is None:
            self._say("There is no frame to edit here.")
            return True
        if self._drawing():
            if self.sketch.closable() and self._on_first_vertex(viewport):
                self._close()
                return True
            vertex = tc.snap_vertex(scene.x(), scene.y(), *mask.shape)
            if vertex is None:
                self._say("That point is off the picture.")
            else:
                self._add_vertex(vertex)
            return True
        label = tc.cell_at(mask, scene.x(), scene.y())
        if not label:
            ghost = self._editor.ghost_at(scene.x(), scene.y()) if self.tool == tc.LINK else 0
            if ghost:
                self._ghost_press(ghost)
                return True
            self._say("There is no cell there.")
            return True
        self._picked(label)
        return True

    def _ghost_press(self, ghost: int) -> None:
        """*Link* clicked a ghost, a cell of the previous frame that nothing continues: with a cell picked in this frame, the
        ghost's cell becomes its parent (the operation a click in the previous pane writes)."""
        picked, previous = self.link_child, self._editor.neighbour_timepoints()[0]
        if picked is None or picked[1] != self._editor.shown_timepoint() or previous is None:
            self._say("Link: click a cell in this frame first, then the dashed outline of the cell it came from.")
            return
        parent, child = strip_compute.link_cells(strip_compute.PREVIOUS, picked, self._cell(previous, ghost))
        self._link_commit(parent, child)

    def double_click(self, scene: QPointF) -> bool:
        """A double-click: closes the polygon in progress (its first click already placed the last vertex)."""
        if self.tool is None:
            return False
        if not self._drawing():
            return self.press(scene, None)               # the second click of a pair arrives as this, not as a press
        mask = self._editor.mask()
        vertex = None if mask is None else tc.snap_vertex(scene.x(), scene.y(), *mask.shape)
        if vertex is not None:
            self._add_vertex(vertex)                     # a point the press before it already placed is not placed twice
        if self.sketch.closable():
            self._close()
        else:
            self._say("A cell needs at least three points.")
        return True

    def key(self, event) -> bool:
        """A key: ``True`` when it was this module's (a tool's key, a drawing key, undo, redo)."""
        key, mods = event.key(), event.modifiers()
        if mods & Qt.ControlModifier:
            if key == Qt.Key_Y or (key == Qt.Key_Z and mods & Qt.ShiftModifier) or event.matches(QKeySequence.Redo):
                self.redo()
                return True
            if key == Qt.Key_Z or event.matches(QKeySequence.Undo):
                self.undo()
                return True
            return False
        if key == Qt.Key_Escape:
            if self._in_progress():
                self.cancel()
                self._say(self._prompt())
                return True
            return False
        if key in (Qt.Key_Return, Qt.Key_Enter):
            if self._drawing():
                if self.sketch.closable():
                    self._close()
                else:
                    self._say("A cell needs at least three points.")
                return True
            if self.tool == tc.MERGE and self.picks:
                self._merge()
                return True
            return False
        if key == Qt.Key_Backspace and self._drawing():
            self.sketch.backspace()
            self._show_sketch()
            return True
        for tool, letter in tc.SHORTCUTS.items():
            if not mods and key == getattr(Qt, f"Key_{letter}"):
                self.select(tool if self.tool != tool else None)
                return True
        return False

    # ── in-progress state ───────────────────────────────────────────────────────────────────────────────────

    def _drawing(self) -> bool:
        return self.tool == tc.DRAW or (self.tool == tc.REDRAW and bool(self.picks))

    def _in_progress(self) -> bool:
        return bool(self.sketch.vertices or self.picks or self.link_child)

    def cancel(self) -> None:
        """Drop whatever is half done: vertices, picked cells, a chosen child, a merge waiting for its confirmation."""
        self.sketch.clear()
        self.picks = []
        self.link_child = None
        self._frame_tp = None
        self._covered = None
        self._confirm.hide()
        self._cancel.hide()
        self._show_sketch()
        self._show_picks()

    def _on_frame(self, timepoint: str) -> None:
        """A frame was drawn: what was half done on another frame is dropped (labels and vertices belong to one frame);
        a chosen child of a *Link* survives, which is how its parent is found on an earlier frame."""
        self.refresh_availability()
        if self.tool in (tc.DRAW, tc.REDRAW, tc.MERGE) and self._in_progress() and self._frame_tp not in (None, timepoint):
            self.cancel()
            self._say("Stepping to another frame cancelled what was half done.")
        self._show_picks()
        self._show_sketch()

    def selected_label(self) -> int:
        """The label of the cell picked on the frame shown (a *Link*'s child, else the first cell a tool picked), or ``0``.
        The editor's strip reads how it is linked."""
        if self.link_child is not None and self.link_child[1] == self._editor.shown_timepoint():
            return self.link_child[2]
        return self.picks[0] if self.picks else 0

    def _begin(self) -> str | None:
        """The frame an action starts on: the one drawn now."""
        tp = self._editor.shown_timepoint()
        if self._frame_tp is None:
            self._frame_tp = tp
        return tp

    def _on_first_vertex(self, viewport) -> bool:
        if viewport is None:
            return False
        first = self._editor.canvas().mapFromScene(QPointF(*self.sketch.vertices[0]))
        return (first - viewport).manhattanLength() <= theme.Spacing.md

    # ── drawing ─────────────────────────────────────────────────────────────────────────────────────────────

    def _add_vertex(self, vertex: list[int]) -> None:
        self._begin()
        self.sketch.add(vertex)
        self._show_sketch()

    def _show_sketch(self) -> None:
        mask = self._editor.mask()
        path = QPainterPath()
        for dot in self._dots:
            self._editor._scene.removeItem(dot)
        self._dots = []
        verts = self.sketch.vertices
        self._covered = None
        self._take_item.setPixmap(QPixmap())
        if verts:
            path.moveTo(QPointF(*verts[0]))
            for vertex in verts[1:]:
                path.lineTo(QPointF(*vertex))
            if len(verts) >= tc.MIN_VERTICES:
                path.closeSubpath()
            radius = theme.Spacing.xs
            for vertex in verts:
                dot = QGraphicsEllipseItem(QRectF(-radius, -radius, 2 * radius, 2 * radius))
                dot.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
                dot.setBrush(QColor(theme.Colors.accent))
                dot.setPen(QPen(Qt.NoPen))
                dot.setPos(QPointF(*vertex))
                dot.setZValue(_Z_SKETCH)
                self._editor._scene.addItem(dot)
                self._dots.append(dot)
        self._path_item.setPath(path)
        if mask is not None and len(verts) >= tc.MIN_VERTICES:
            own = self.picks[0] if self.tool == tc.REDRAW and self.picks else 0
            covered, taken, emptied = tc.pixels_taken(mask, verts, own)
            self._covered = covered
            over_cell = covered & (mask != 0) & (mask != own)
            image = _rgba(covered & ~over_cell, theme.Colors.accent, PREVIEW_ALPHA)
            image[over_cell] = _rgba(over_cell, theme.Colors.warn, PREVIEW_ALPHA)[over_cell]
            self._take_item.setPixmap(_pixmap(image))
            self._say(tc.take_words(int(covered.sum()), taken, emptied) + " Enter closes it.")
        elif verts:
            self._say(f"{len(verts)} point{'s' if len(verts) != 1 else ''} placed. A cell needs at least three.")

    def _show_picks(self) -> None:
        """Outline the picked cells (and a *Link*'s child, on its own frame) in the accent."""
        mask = self._editor.mask()
        shown = self._editor.shown_timepoint()
        labels = list(self.picks)
        if self.link_child is not None and self.link_child[1] == shown:
            labels.append(self.link_child[2])
        if mask is None or not labels:
            self._pick_item.setPixmap(QPixmap())
            self._editor.selection_changed()
            return
        picked = np.isin(mask, labels)
        edge = editor_compute.boundary(np.where(picked, mask, 0))
        self._pick_item.setPixmap(_pixmap(_rgba(edge, theme.Colors.accent, 255)))
        self._editor.selection_changed()

    # ── picking ─────────────────────────────────────────────────────────────────────────────────────────────

    def _picked(self, label: int) -> None:
        tool = self.tool
        tp = self._begin()
        if tool == tc.REDRAW:
            self.picks = [label]
            self._show_picks()
            self._say(f"Cell {label} picked. Click around its new edge.")
        elif tool == tc.ERASE:
            self._commit(tc.MASK, [self._mask_op("delete", tp, label=label)], f"Erased cell {label}.")
        elif tool == tc.MERGE:
            self.picks = [v for v in self.picks if v != label] if label in self.picks else [*self.picks, label]
            self._show_picks()
            self._confirm.setVisible(bool(self.picks))
            self._cancel.setVisible(bool(self.picks))
            self._confirm.setEnabled(len(self.picks) >= 2)
            self._say(self._merge_prompt())
        elif tool == tc.LINK:
            self._link_pick(label, tp)
        elif tool in (tc.CUT, tc.REMOVE):
            cell = self._cell(tp, label)
            kind = "cut" if tool == tc.CUT else "delete"
            words = f"Cut the link of cell {label}." if tool == tc.CUT else f"Removed cell {label} from the tracks."
            self._commit(tc.TRACK, [self._track_op(kind, [tp], cell=list(cell))], words)

    def _merge_prompt(self) -> str:
        names = ", ".join(str(v) for v in self.picks)
        if len(self.picks) < 2:
            return f"Cell {names} picked. Click at least one more cell, or click it again to drop it."
        return f"Cells {names} picked. Merge makes them one cell, {self.picks[0]}, which starts with no parent and no daughter. Press Merge or Enter."

    def _link_pick(self, label: int, tp: str) -> None:
        if self.link_child is None:
            self.link_child = self._cell(tp, label)
            self._show_picks()
            self._say(f"Cell {label} at {tp} is picked. Click its parent in the previous frame or its daughter in the next, "
                      "or step to an earlier frame and click its parent there.")
            return
        self._link_commit(self._cell(tp, label), self.link_child)

    def neighbour_press(self, side: str, scene: QPointF) -> None:
        """A press in the neighbouring pane *side* (a frame that is only read). Every tool but *Link* is refused and says
        why; *Link* with a cell picked in the middle frame links the clicked cell to it: its parent in the previous pane, its
        daughter in the next (``strip_compute.link_cells``), the same operation the step-back flow writes."""
        pane = self._editor.pane(side)
        if self.tool != tc.LINK:
            self._say(strip_compute.refusal(side, self.tool))
            return
        picked = self.link_child
        if picked is None or picked[1] != self._editor.shown_timepoint():
            self._say("Link: click a cell in the middle frame first, then its parent in the previous frame or its daughter in the next.")
            return
        mask = pane.mask()
        label = 0 if mask is None else tc.cell_at(mask, scene.x(), scene.y())
        if not label:
            self._say("There is no cell there.")
            return
        parent, child = strip_compute.link_cells(side, picked, self._cell(pane.timepoint(), label))
        self._link_commit(parent, child)

    def _link_commit(self, parent: tuple[str, str, int], child: tuple[str, str, int]) -> None:
        stamps = [child[1], parent[1]]
        words = f"Linked cell {parent[2]} at {parent[1]} to its daughter {child[2]} at {child[1]}."
        if self._commit(tc.TRACK, [self._track_op("link", stamps, parent=list(parent), child=list(child))], words):
            self.link_child = None
            self._show_picks()

    def _merge(self) -> None:
        if len(self.picks) < 2:
            self._say("A merge needs two or more cells.")
            return
        labels, tp = list(self.picks), self._begin()
        words = f"Merged cells {', '.join(str(v) for v in labels)} into {labels[0]}."
        self._commit(tc.MASK, [self._mask_op("merge", tp, labels=labels, into=labels[0])], words)

    def _close(self) -> None:
        tp = self._begin()
        polygon = self.vertices()
        if self.tool == tc.REDRAW:
            label = self.picks[0]
            op = self._mask_op("redraw", tp, label=label, polygon=polygon)
            words = f"Redrew cell {label}."
        else:
            frame = _frame_masks.original_mask(self._editor.ctx, self._editor._cache, self._editor.well, self._editor.fov, tp)
            if frame is None:
                self._say("There is no frame to edit here.")
                return
            label = mint_label(self._out_dir(), self._editor.well, self._editor.fov, tp, frame)
            op = self._mask_op("add", tp, label=label, polygon=polygon)
            words = f"Added cell {label}."
        self._commit(tc.MASK, [op], words)

    # ── operations ──────────────────────────────────────────────────────────────────────────────────────────

    def _out_dir(self) -> Path:
        return Path(self._editor.ctx.state.dataset.data_dir)

    def _cell(self, timepoint: str, label: int) -> tuple[str, str, int]:
        return (self._editor.fov, timepoint, int(label))

    def _stamp(self, timepoints) -> dict[str, str]:
        editor, out = self._editor, {}
        for tp in dict.fromkeys(timepoints):
            out.update(trc.frame_stamp(editor.ctx, editor.well, editor.fov, tp))
        return out

    def _mask_op(self, kind: str, timepoint: str, **keys: object) -> dict:
        return tc.mask_op(kind, self._editor.fov, timepoint, self._stamp([timepoint]), tc.new_id(), **keys)

    def _track_op(self, kind: str, timepoints, **cells: object) -> dict:
        return tc.track_op(kind, self._stamp(timepoints), tc.new_id(), **cells)

    def _preview(self, kind: str, ops: list[dict]):
        editor = self._editor
        if kind == tc.MASK:
            return trc.preview_mask_ops(editor.ctx, editor.well, ops, cache=editor._cache)
        return trc.preview_track_ops(editor.ctx, editor.well, ops)

    def _write(self, kind: str, ops: list[dict]) -> None:
        editor = self._editor
        if kind == tc.MASK:
            trc.apply_mask_ops(editor.ctx, editor.well, ops, cache=editor._cache)
        else:
            trc.apply_track_ops(editor.ctx, editor.well, ops)

    def _commit(self, kind: str, ops: list[dict], words: str) -> bool:
        """Preview *ops*, and save them only when the preview applies every one (row U5). A refusal is shown with its reason
        and nothing is written. Returns whether they were saved."""
        if self._dataset_moved():
            return False
        report = self._preview(kind, ops)
        refused = tc.refusal_text(report, [op["id"] for op in ops])
        if refused is not None:
            self._say(refused)
            return False
        try:
            self._write(kind, ops)
        except (EditsFormatTooNew, EditsUnreadable, OSError, ValueError) as err:
            log.warning("Tracking editor: %s could not be saved: %s", kind, err)
            self._say(f"Not saved: {err}.")
            return False
        self.history.saved(tc.Entry(kind, tuple(ops), words))
        self._finished(words + (tc.removed_words(report) if kind == tc.MASK else ""))
        return True

    def _finished(self, words: str) -> None:
        """An edit was saved: what was in progress is done, and the redraw the writer started will show it."""
        self.cancel()
        self._sync_buttons()
        self._say(words)

    # ── undo and redo ───────────────────────────────────────────────────────────────────────────────────────

    def undo(self) -> bool:
        """Withdraw the last saved edit's operations by id."""
        if not self.history.can_undo():
            self._say("There is nothing to undo.")
            return False
        if self._dataset_moved():
            return False
        entry = self.history.done[-1]
        editor = self._editor
        try:
            if entry.kind == tc.MASK:
                count = trc.withdraw_mask_ops(editor.ctx, editor.well, entry.ids)
            else:
                saved = {op.get("id") for op in read_edits(self._out_dir(), editor.well)}
                count = len(saved & set(entry.ids))
                trc.withdraw_track_ops(editor.ctx, editor.well, entry.ids)
        except (EditsFormatTooNew, EditsUnreadable, OSError) as err:
            self._say(f"Not undone: {err}.")
            return False
        self.history.undo()
        self._sync_buttons()
        self._say(f"Undone: {entry.words[:1].lower()}{entry.words[1:]}" if count else
                  "Those operations are no longer saved, so there was nothing to withdraw.")
        return True

    def redo(self) -> bool:
        """Write the operations of the edit just undone, as they were."""
        if not self.history.can_redo():
            self._say("There is nothing to redo.")
            return False
        if self._dataset_moved():
            return False
        entry = self.history.undone[-1]
        ops = list(entry.ops)
        refused = tc.refusal_text(self._preview(entry.kind, ops), entry.ids)
        if refused is not None:
            self._say(refused.replace("Not saved", "Not redone", 1))
            return False
        try:
            self._write(entry.kind, ops)
        except (EditsFormatTooNew, EditsUnreadable, OSError, ValueError) as err:
            self._say(f"Not redone: {err}.")
            return False
        self.history.redo()
        self._sync_buttons()
        self._say(f"Redone: {entry.words[:1].lower()}{entry.words[1:]}")
        return True
