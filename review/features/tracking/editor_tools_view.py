"""The editor's tools: what a click, a key or a button does to the field on show (rows U2 to U6).

:class:`EditorTools` is attached to a :class:`~review.features.tracking.editor_view.TrackEditor`. It fills the editor's tool
row with one checkable button per tool, receives the canvas's mouse and key events, draws what is in progress above the
picture, and saves through the controller's two writers. The rules (coordinates, the polygon, the operations, the sentences,
the undo history) are in :mod:`.editor_tools_compute`; this module is only the Qt that carries them.

**The tools** (one active at a time, each with its key inside its button, in two joined clusters of the toolbar row, *Mask* and
*Links*: ``editor_toolbar_view.ToolCluster``): *Draw* places the vertices of a new cell; *Redraw*
picks a cell and then draws its new edge; *Erase cell* removes a cell's pixels (a mask ``delete``); *Merge* picks two or
more cells and waits for a confirmation in the window; *Link* picks a cell, lets the person step to an earlier frame, and
picks its parent; *Cut* cuts a cell's link to its parent; *Remove from tracks* is the track ``delete``; *Swap parents* picks
two cells of the frame and exchanges their parents. Nothing relinks
anything by itself (decision D3): a cell that is drawn, redrawn or merged keeps the links the store gives it, and a link is
made only by the *Link* tool.

**Every operation is previewed before it is saved** (row U5). :meth:`EditorTools._commit` is the one place an operation
leaves this module: it asks the controller what the operation would do (``preview_mask_ops`` / ``preview_track_ops``), and
if the preview does not apply it, shows the reason in a toast and writes nothing; only an applied preview
goes on to ``apply_mask_ops`` / ``apply_track_ops``. While a polygon is being drawn it is previewed in the picture too, with
the pixels it would take and the cells it would empty (decision D2).

**A Link that would break a link asks first** (row U17). If the child already has a different parent, the Link is not saved: the
notice says exactly what it would cut, and a second click on the same cell, the notice's *Confirm* or Enter saves a ``cut`` of
the child and the ``link`` as one edit, one batch, one history entry, so one Undo takes both back. Esc, any other key, any other
click or a step to another frame cancels it and nothing was written. A Merge with two or more cells picked and a Swap with two
wait the same way, for the same one *Confirm* button (Enter), and Esc cancels each (row U45).

**Esc never closes the window** (row U53): it cancels what is pending or half drawn, else disarms the armed tool, else does
nothing; :meth:`EditorTools.key` takes it in every case, so it never reaches ``QDialog``'s own Esc, which would close. A Link that would give its parent a third daughter is refused, naming the
two it has, and a second click does not confirm it. **Swap parents** (row U18) saves what four hand steps save (``cut a``,
``cut b``, ``link`` each to the other's parent), as one edit. **Auto-advance** (row U19) is the toggle :class:`.editor_nav_view.Navigator`
holds; after a saved Link, :meth:`EditorTools._advance` steps on and picks the one cell linked to it there as the next child.

**Undo and redo** (row U6) withdraw an edit's operations by id (``withdraw_mask_ops`` / ``withdraw_track_ops``) and write
them again; the history is this window's, per field, and starts empty.

**The raw images** (decision D11): without ``in/<WELL>.zip`` the four mask tools are disabled, the reason their tooltip
and, when one is asked for by its key, a toast; the track tools still work.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QGraphicsEllipseItem, QGraphicsItem, QGraphicsPathItem, QGraphicsPixmapItem, QHBoxLayout,
                               QWidget)

from review.features.tracking import _edit_notes, _frame_masks, _remeasure_reads, editor_compute, strip_compute
from review.features.tracking.z_note_compute import PROJECTION_EDIT
from review.features.tracking import editor_items_view as items
from review.features.tracking import controller as trc
from review.features.tracking import editor_tools_compute as tc
from review.features.tracking.editor_keys_view import held_words, letter_of, modifiers_of
from review.features.tracking.editor_nav_view import Navigator
from review.persistence.mask_edits import mint_label
from review.persistence.track_edits import EditsFormatTooNew, EditsUnreadable, read_edits
from review.features.tracking import editor_header_compute as hc
from review.features.tracking.editor_toolbar_view import CLUSTER_TITLE, ToolCluster
from ui import text_roles, theme
from widgets.outcome import Outcome

log = logging.getLogger(__name__)

#: Object names a test or another module finds the parts by.
TOOL_BUTTON_PREFIX = "TrackEditorTool_"
CONFIRM_NAME = "TrackEditorConfirm"

#: The opacity of the preview of the pixels a polygon would take (the colours are the theme's).
PREVIEW_ALPHA = 110

_Z_PREVIEW, _Z_PICK, _Z_SKETCH = 20.0, 21.0, 22.0
_MODIFIER_KEYS = (Qt.Key_Shift, Qt.Key_Control, Qt.Key_Alt, Qt.Key_Meta, Qt.Key_AltGr, Qt.Key_CapsLock)

#: Each tool's key letter, the other way round.
_TOOL_OF_LETTER = {letter: tool for tool, letter in tc.SHORTCUTS.items()}

#: Ctrl + a letter that means an edit everywhere, which a tool's letter under Ctrl must not report on.
_STANDARD_EDITS = (QKeySequence.Copy, QKeySequence.Cut, QKeySequence.Paste, QKeySequence.Save, QKeySequence.SelectAll)


@dataclass(frozen=True)
class _Pending:
    """A Link that would break a link, waiting for its confirmation: the cells, the cell clicked to name it (a second click
    on that same cell confirms), and the frame it was clicked on (stepping away drops it)."""

    parent: tuple[str, str, int]
    child: tuple[str, str, int]
    target: tuple[str, str, int]
    frame: str | None
    former: tuple[str, str, int] | None = None
    divides: bool = False                         # the parent would have divided once the link is made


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
        self._pending: _Pending | None = None
        self.history = tc.History()
        #: Per well, the cells saved mask edits reshaped or merged that wait to be re-measured, and the line that reported the last edit.
        self._reshaped: dict[str, tuple[str, list]] = {}
        #: The last sentence these tools reported (the redraw after an edit clears the editor's own record of it).
        self._reported = ""
        self.mask_reason: str | None = None
        self._refused = False                                    # the last attempt to save was refused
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
        row.setSpacing(theme.Spacing.sm)
        for group, tools_of_group in ((tc.MASK_GROUP, tc.MASK_TOOLS), (tc.LINK_GROUP, tc.LINK_TOOLS)):
            if row.count():
                row.addSpacing(theme.Spacing.md)
            # A group of its own holds the title and its cluster, so a title the narrow row drops takes exactly its own width
            # and one gap with it (a title beside the row's spacer would leave the spacing rules to decide).
            holder = QWidget(editor.tool_row)
            pair = QHBoxLayout(holder)
            pair.setContentsMargins(0, 0, 0, 0)
            pair.setSpacing(theme.Spacing.sm)
            title = text_roles.eyebrow(group, holder)
            title.setProperty(CLUSTER_TITLE, True)            # the toolbar drops the titles when the row is narrow
            pair.addWidget(title, 0, Qt.AlignVCenter)
            cluster = ToolCluster(group, holder)
            for tool in tools_of_group:
                button = cluster.add(tool, tc.SHORTCUTS[tool])
                button.setObjectName(TOOL_BUTTON_PREFIX + tool)
                button.setToolTip(f"{tc.HINTS[tool]} Key: {tc.SHORTCUTS[tool]}.")
                button.toggled.connect(lambda on, t=tool: self._toggled(t, on))
                self._buttons[tool] = button
            pair.addWidget(cluster, 0, Qt.AlignVCenter)
            row.addWidget(holder, 0, Qt.AlignVCenter)
        self._undo, self._redo = editor.header().undo_button, editor.header().redo_button
        self._undo.clicked.connect(lambda _c=False: self.undo())
        self._redo.clicked.connect(lambda _c=False: self.redo())
        # The notice's one button confirms whatever waits: a Merge, a Swap or a Link that would break a link (row U45).
        self._confirm = editor.notice().action_button()
        self._confirm.setObjectName(CONFIRM_NAME)
        self._confirm.setToolTip("Confirm what the notice asks. Key: Enter.")
        self._confirm.clicked.connect(lambda _c=False: self._confirm_waiting())
        editor.tool_row.show()
        scene = editor._scene
        self._take_item = QGraphicsPixmapItem()
        self._pick_ring = items.RingItem(theme.Colors.accent, _Z_PICK)     # picked cells, ringed outside their own edge
        scene.addItem(self._pick_ring)
        self._path_item = QGraphicsPathItem()
        pen = QPen(QColor(theme.Colors.accent))
        pen.setCosmetic(True)
        self._path_item.setPen(pen)
        self._dots: list[QGraphicsEllipseItem] = []
        for item, z in ((self._take_item, _Z_PREVIEW), (self._path_item, _Z_SKETCH)):
            item.setZValue(z)
            scene.addItem(item)
        self.nav = Navigator(self)
        editor.canvas().handler = self
        editor.frameShown.connect(self._on_frame)
        self._sync_buttons()

    # ── what tests and the editor read ──────────────────────────────────────────────────────────────────────

    def button(self, name: str):
        """The toolbar button of tool *name* (or ``"Undo"`` / ``"Redo"``)."""
        return {"Undo": self._undo, "Redo": self._redo}.get(name) or self._buttons[name]

    def confirm_button(self):
        """The notice's *Confirm*: shown and enabled only while a Merge, a Swap or a Link override waits."""
        return self._confirm

    def waiting(self) -> bool:
        """Whether a question waits for its confirmation: a Merge of two or more cells, a Swap of two, a Link override."""
        return self._pending is not None or self.merge_waiting() or self.swap_waiting()

    def _sync_confirm(self) -> None:
        """Offer the notice's *Confirm* exactly while something waits for it; the notice takes its attention tone then."""
        waiting = self.waiting()
        self._confirm.setEnabled(waiting)
        self._editor.notice_waiting(waiting)

    def _confirm_waiting(self) -> None:
        """The notice's *Confirm* (or Enter): save what waits."""
        if self._pending is not None:
            self._confirm_pending()
        elif self.swap_waiting():
            self._swap()
        elif self.merge_waiting():
            self._merge()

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
        self._refused = False
        self.cancel()
        self.nav.reset()
        self._data_dir = self._current_dir()
        self.refresh_availability()

    def discard(self) -> None:
        """The dataset under the editor was replaced: drop a half-drawn shape and the undo history, which name the old
        dataset's cells and files, and forget which dataset the edits were for."""
        self.history.forget()
        self._refused = False
        self.cancel()
        self.nav.reset()
        self._reshaped.clear()
        self._reported = ""
        self._data_dir = None
        self._sync_buttons()

    def _current_dir(self) -> Path | None:
        data_dir = self._editor.ctx.state.dataset.data_dir
        return Path(data_dir) if data_dir else None

    def _dataset_moved(self) -> bool:
        """Whether the dataset now loaded is not the one this field was opened on. Said in a toast; nothing is
        written. The window is closed by the dataset load itself, so this is the second line of defence."""
        if self._current_dir() == self._data_dir:
            return False
        self._report(Outcome(False, "Not saved: the dataset changed since this field was opened. Open the field again."),
                     hc.REFUSED)
        return True

    def refresh_availability(self) -> None:
        editor = self._editor
        dataset = editor.ctx.state.dataset
        out_dir = getattr(dataset, "data_dir", None)
        if editor.well and out_dir:
            refusal = _remeasure_reads.refusal_for(Path(out_dir), getattr(dataset, "in_dir", None), editor.well)
        else:
            refusal = "" if not editor.well else "this dataset has no output folder"
        # A projection is look-only: its outlines are footprints, which no tool can edit (the plane is where a cell is drawn).
        self.mask_reason = tc.mask_tools_reason(refusal) or (PROJECTION_EDIT if editor.projection() else None)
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
        self._editor.header().set_save_state(len(self.history.done), self._refused)
        self._editor.edits_changed(self.history.done)

    # ── choosing a tool ─────────────────────────────────────────────────────────────────────────────────────

    def select(self, tool: str | None) -> None:
        """Arm *tool* (``None``: none). Only one is armed at a time, and none while editing is off."""
        if tool is not None and not self._editor.editing():
            return
        if tool is not None and not self._buttons[tool].isEnabled():
            self._report(self._buttons[tool].toolTip(), hc.REFUSED)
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
            tc.SWAP: "Swap parents: click two cells of this frame that have different parents.",
        }.get(self.tool or "", "")

    def _say(self, text: str) -> None:
        """The armed tool's next step, or the question that waits: the notice over the middle frame (row U67)."""
        self._editor.set_message(text)

    def _report(self, said: str | Outcome, kind: str = hc.NOTE) -> None:
        """What already happened: a toast of *kind* (row U67). An :class:`Outcome` that is not ``ok`` is an edit that was
        not written, and marks the save chip; a sentence alone never does, whatever it says."""
        if isinstance(said, Outcome):
            if not said.ok:
                self._refused = True
                self._sync_buttons()
            said = said.message
        self._reported = said
        self._editor.report(said, kind)

    # ── the canvas's events ─────────────────────────────────────────────────────────────────────────────────

    def press(self, scene: QPointF, viewport) -> bool:
        """A left press on the picture at scene point *scene* (viewport point *viewport*). ``True`` when a tool took it."""
        if self.tool is None:
            return self._pin(scene)
        mask = self._editor.mask()
        if mask is None or self._editor.shown_timepoint() is None:
            self._report("There is no frame to edit here.", hc.REFUSED)
            return True
        self.nav.clear_focus()
        if self._pending is not None and self._answers_pending(self._cell(self._editor.shown_timepoint(), tc.cell_at(mask, scene.x(), scene.y()))):
            return True
        if self._drawing():
            if self.sketch.closable() and self._on_first_vertex(viewport):
                self._close()
                return True
            vertex = tc.snap_vertex(scene.x(), scene.y(), *mask.shape)
            if vertex is None:
                self._report("That point is off the picture.", hc.REFUSED)
            else:
                self._add_vertex(vertex)
            return True
        label = tc.cell_at(mask, scene.x(), scene.y())
        if not label:
            ghost = self._editor.ghost_at(scene.x(), scene.y()) if self.tool == tc.LINK else 0
            if ghost:
                self._ghost_press(ghost)
                return True
            self._report("There is no cell there.", hc.REFUSED)
            return True
        self._picked(label)
        return True

    def _pin(self, scene: QPointF) -> bool:
        """A click with no tool armed (row U77): a cell is pinned, read in the inspector and the strip until Esc or a click on
        empty space, so moving the pointer off it does not lose it; a click on empty space lets a pinned cell go. It is the
        navigator's focus, the one a jump sets, so it edits nothing and goes when another frame is shown."""
        mask, tp = self._editor.mask(), self._editor.shown_timepoint()
        if mask is None or tp is None:
            return False
        label = tc.cell_at(mask, scene.x(), scene.y())
        if label:
            self.nav.pin(tp, label)
            self._editor.chosen(tp, label)               # the page follows the cell's track (the Cells view)
        else:
            self.nav.clear_focus()
        return True

    def _ghost_press(self, ghost: int) -> None:
        """*Link* clicked a ghost, a cell of the previous frame that nothing continues: with a cell picked in this frame, the
        ghost's cell becomes its parent (the operation a click in the previous pane writes)."""
        picked, previous = self.link_child, self._editor.neighbour_timepoints()[0]
        if picked is None or picked[1] != self._editor.shown_timepoint() or previous is None:
            self._report("Link: click a cell in this frame first, then the dashed outline of the cell it came from.", hc.REFUSED)
            return
        parent, child = strip_compute.link_cells(strip_compute.PREVIOUS, picked, self._cell(previous, ghost))
        self._link_commit(parent, child, parent)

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
            self._report("A cell needs at least three points.", hc.REFUSED)
        return True

    def key(self, event) -> bool:
        """A key: ``True`` when it was this module's (a tool's key, a drawing key, undo, redo). With editing off only Esc (which
        lets a pinned cell go) and the jump keys are."""
        key, mods = event.key(), modifiers_of(event)
        if not self._editor.editing():
            if key == Qt.Key_Escape:
                self.nav.clear_focus()
                return True
            return self.nav.key(event)
        if self._pending is not None and key not in _MODIFIER_KEYS:
            if key in (Qt.Key_Return, Qt.Key_Enter):
                self._confirm_pending()
                return True
            if key != Qt.Key_Escape:
                self._drop_pending()                     # anything but Enter or Esc answers "no"; the key then does its own work
        if mods & Qt.ControlModifier:
            if key == Qt.Key_Y or (key == Qt.Key_Z and mods & Qt.ShiftModifier) or event.matches(QKeySequence.Redo):
                self.redo()
                return True
            if key == Qt.Key_Z or event.matches(QKeySequence.Undo):
                self.undo()
                return True
            self._say_held(event, mods)
            return False
        if key == Qt.Key_Escape:
            # Esc is always this module's, so it never reaches QDialog, whose own Esc closes the window (row U53): it cancels
            # what is pending or half done, else disarms the armed tool, else lets a pinned cell go (row U77), else does
            # nothing.
            if self._in_progress():
                was_pending = self._pending is not None
                self.cancel()
                if was_pending:
                    self._report("Link cancelled: nothing was written.")
            elif self.tool is not None:
                self.select(None)
                self._say("")
            elif self.nav.focus is not None:
                self.nav.clear_focus()
            return True
        if key in (Qt.Key_Return, Qt.Key_Enter):
            if self._drawing():
                if self.sketch.closable():
                    self._close()
                else:
                    self._report("A cell needs at least three points.", hc.REFUSED)
                return True
            if self.tool == tc.MERGE and self.picks:
                self._merge()
                return True
            if self.tool == tc.SWAP and len(self.picks) == 2:
                self._swap()
                return True
            return False
        if key == Qt.Key_Backspace and self._drawing():
            self.sketch.backspace()
            self._show_sketch()
            return True
        if self.nav.key(event):
            return True
        tool = _TOOL_OF_LETTER.get(letter_of(event))
        if tool is not None and not mods:
            self.select(tool if self.tool != tool else None)
            return True
        self._say_held(event, mods)
        return False

    def _say_held(self, event, mods) -> None:
        """A tool's letter pressed with Ctrl, Alt or Meta held arms nothing; say so, naming what Qt read as held, so a key
        stuck down (a remote-desktop session can hold one the person let go) is not a silent dead key. Ctrl's standard
        edits (copy, cut, paste, save, select all) are left to say nothing."""
        tool = _TOOL_OF_LETTER.get(letter_of(event))
        if tool is None or not mods & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier) or event.isAutoRepeat():
            return
        if any(event.matches(k) for k in _STANDARD_EDITS):
            return
        self._report(f"{tc.SHORTCUTS[tool]} was read with {held_words(mods)} held, so {tool} was not armed: its key is the "
                     f"bare letter. If you are not holding {held_words(mods)}, press and release it once.")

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
        self._set_pending(None)
        self._frame_tp = None
        self._covered = None
        self._sync_confirm()
        self._show_sketch()
        self._show_picks()
        self._editor.clear_prompt()

    def _on_frame(self, timepoint: str) -> None:
        """A frame was drawn: what was half done on another frame is dropped (labels and vertices belong to one frame);
        a chosen child of a *Link* survives, which is how its parent is found on an earlier frame."""
        self.refresh_availability()
        note = None
        if self._pending is not None and self._pending.frame != timepoint:
            self._drop_pending()
            note = self._editor.message_text()
        if self.tool in (tc.DRAW, tc.REDRAW, tc.MERGE, tc.SWAP) and self._in_progress() and self._frame_tp not in (None, timepoint):
            self.cancel()
            note = "Stepping to another frame cancelled what was half done."
        self.nav.on_frame(timepoint, note)
        self._show_picks()
        self._show_sketch()

    def pending_link(self) -> _Pending | None:
        """The Link waiting for its confirmation (its parent, child, the cell whose link it would cut), or ``None``."""
        return self._pending

    def _set_pending(self, pending: _Pending | None) -> None:
        """Wait for (or stop waiting for) a Link's confirmation; the strip redraws what it proposes."""
        self._pending = pending
        self._sync_confirm()
        self._editor.selection_changed()

    def selected_labels(self) -> list[int]:
        """The cells the strip reads: every cell picked for a *Swap* or a *Merge* (so each lineage is outlined and each
        relative says whose it is), else the one :meth:`selected_label` names."""
        if self.tool in (tc.SWAP, tc.MERGE) and self.picks:
            return list(self.picks)
        label = self.selected_label()
        return [label] if label else []

    def merge_waiting(self) -> bool:
        """Two or more cells are picked for a *Merge* that has not been confirmed."""
        return self.tool == tc.MERGE and len(self.picks) >= 2

    def swap_waiting(self) -> bool:
        """Two cells are picked for a *Swap* that has not been confirmed."""
        return self.tool == tc.SWAP and len(self.picks) == 2

    def selected_label(self) -> int:
        """The label of the cell picked on the frame shown (a *Link*'s child, else the first cell a tool picked), or ``0``.
        The editor's strip reads how it is linked."""
        if self.link_child is not None and self.link_child[1] == self._editor.shown_timepoint():
            return self.link_child[2]
        return self.picks[0] if self.picks else self.nav.focus_label()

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
        scale = self._editor.canvas().transform().m11()
        if mask is None or not labels:
            self._pick_ring.set_region(None, scale)
        else:
            self._pick_ring.set_region(items.region_path(mask, labels), scale)
        self._editor.selection_changed()

    def rescale(self, scale: float) -> None:
        """The view's zoom changed: the pick ring stays the same distance outside its cells on screen."""
        self._pick_ring.set_scale(scale)

    def picked_ring_is_empty(self) -> bool:
        """Whether no cell is ringed as picked (a test reads what the person would see)."""
        return self._pick_ring.is_empty()

    # ── picking ─────────────────────────────────────────────────────────────────────────────────────────────

    def _picked(self, label: int) -> None:
        tool = self.tool
        tp = self._begin()
        if tool == tc.REDRAW:
            self.picks = [label]
            self._show_picks()
            self._say(f"Cell {label} picked. Click around its new edge.")
        elif tool == tc.ERASE:
            editor = self._editor
            note = _frame_masks.delete_note(editor.ctx, editor._cache, editor.well, editor.fov, tp, label)   # read before the cell is gone
            self._commit(tc.MASK, [self._mask_op("delete", tp, label=label)], f"Erased cell {label}.", said=note)
        elif tool == tc.MERGE:
            self.picks = [v for v in self.picks if v != label] if label in self.picks else [*self.picks, label]
            self._show_picks()
            self._sync_confirm()
            self._say(self._merge_prompt())
        elif tool == tc.LINK:
            self._link_pick(label, tp)
        elif tool == tc.SWAP:
            self._swap_pick(label, tp)
        elif tool in (tc.CUT, tc.REMOVE):
            cell = self._cell(tp, label)
            kind = "cut" if tool == tc.CUT else "delete"
            words = f"Cut the link of cell {label}." if tool == tc.CUT else f"Removed cell {label} from the tracks."
            self._commit(tc.TRACK, [self._track_op(kind, [tp], cell=list(cell))], words)

    def _merge_prompt(self) -> str:
        names = ", ".join(str(v) for v in self.picks)
        if len(self.picks) < 2:
            return f"Cell {names} picked. Click at least one more cell, or click it again to drop it."
        return f"{self._editor.merge_sentence()}. {tc.CONFIRM_WORDS}"     # what the merge drops, said once (row U45)

    def _link_pick(self, label: int, tp: str) -> None:
        if self.link_child is None:
            self.link_child = self._cell(tp, label)
            self._show_picks()
            self._say(self._child_prompt(label, tp))
            return
        clicked = self._cell(tp, label)
        self._link_commit(clicked, self.link_child, clicked)

    @staticmethod
    def _child_prompt(label: int, tp: str) -> str:
        """The notice while a *Link* has its child picked: what to click next."""
        return (f"Cell {label} at {tp} is picked. Click its parent in the previous frame or its daughter in the next, "
                "or step to an earlier frame and click its parent there.")

    def neighbour_press(self, side: str, scene: QPointF) -> None:
        """A press in the neighbouring pane *side* (a frame that is only read). With no tool armed the clicked cell's frame is
        shown with that cell chosen, as a click on it there would choose it. Every tool but *Link* is refused and says why; *Link* with a cell picked in the middle frame links the clicked cell to it: its parent in the previous pane, its
        daughter in the next (``strip_compute.link_cells``), the same operation the step-back flow writes."""
        pane = self._editor.pane(side)
        if self.tool is None:
            # No tool armed: the clicked cell of that frame is the one to look at next (a parent before, a daughter after).
            mask, timepoint = pane.mask(), pane.timepoint()
            label = 0 if mask is None or timepoint is None else tc.cell_at(mask, scene.x(), scene.y())
            if label and self.nav.go_to(timepoint, label):
                self._editor.chosen(timepoint, label)
            return
        if self.tool != tc.LINK:
            self._report(strip_compute.refusal(side, self.tool), hc.REFUSED)
            return
        picked = self.link_child
        if picked is None or picked[1] != self._editor.shown_timepoint():
            self._report("Link: click a cell in the middle frame first, then its parent in the previous frame or its daughter in the next.", hc.REFUSED)
            return
        mask = pane.mask()
        label = 0 if mask is None else tc.cell_at(mask, scene.x(), scene.y())
        if not label:
            self._drop_pending()
            self._report("There is no cell there.", hc.REFUSED)
            return
        clicked = self._cell(pane.timepoint(), label)
        if self._pending is not None and self._answers_pending(clicked):
            return
        parent, child = strip_compute.link_cells(side, picked, clicked)
        self._link_commit(parent, child, clicked)

    # ── a Link that breaks a link waits for a second click (row U17) ────────────────────────────────────────

    def _link_ops(self, parent, child, cuts, batch: str) -> list[dict]:
        """The operations of a Link: a ``cut`` of every link it breaks, then the ``link``, all of one *batch*. Undo withdraws
        them together because the history entry holds them together (``tc.Entry``)."""
        ops = [tc.track_op("cut", self._stamp([cell[1]]), batch, cell=list(cell)) for cell in cuts]
        ops.append(tc.track_op("link", self._stamp([child[1], parent[1]]), batch, parent=list(parent), child=list(child)))
        return ops

    def _link_commit(self, parent, child, clicked, confirmed: bool = False) -> bool:
        """Save the Link of *child* to *parent* (*clicked* is the cell the person clicked to name it). A Link that would break
        the child's existing link is not saved but waits for the same cell to be clicked again or Enter; one that would give the
        parent a third daughter is refused with its reason. Returns whether it was saved."""
        if self._dataset_moved():
            return False
        plan = tc.plan_link(self._editor._links, parent, child)
        ops = self._link_ops(parent, child, plan.cuts, tc.new_id())
        refused = tc.refusal_text(self._preview(tc.TRACK, ops), [op["id"] for op in ops])
        if refused is not None or plan.third:
            why = tc.third_daughter_refusal(parent, child, plan.third) if plan.third else refused
            self._report(Outcome(False, why), hc.REFUSED)
            return False
        if plan.cuts and not confirmed:
            self._set_pending(_Pending(parent, child, clicked, self._editor.shown_timepoint(), plan.former, plan.divides))
            self._say(tc.override_prompt(parent, child, plan.former))
            return False
        if not self._commit(tc.TRACK, ops, tc.link_words(parent, child, plan.former, plan.divides)):
            return False
        self.link_child = None
        self._show_picks()
        if self.nav.auto_advance:
            self._advance(child)
        return True

    def _answers_pending(self, clicked) -> bool:
        """A click while an override waits: on the cell that named it, it confirms (``True``: the click is spent); on anything
        else it cancels, and the click is then handled as an ordinary one (``False``)."""
        if clicked == self._pending.target:
            self._confirm_pending()
            return True
        self._drop_pending()
        return False

    def _confirm_pending(self) -> None:
        pending = self._pending
        self._set_pending(None)
        if pending is not None:
            self._link_commit(pending.parent, pending.child, pending.target, confirmed=True)

    def _drop_pending(self) -> None:
        if self._pending is not None:
            self._set_pending(None)
            self._report("Link not made: nothing was written.")

    # ── auto-advance after a Link (row U19) ─────────────────────────────────────────────────────────────────

    def _advance(self, child: tuple[str, str, int]) -> None:
        """Step to the frame after the linked *child* and pick the cell linked to it there as the next child, when it has
        exactly one. Otherwise stay and say why; the Link tool stays armed either way."""
        editor = self._editor
        timepoints = editor.timepoints()
        saved = f"Linked cell {child[2]} at {child[1]}."
        if child[1] not in timepoints or timepoints.index(child[1]) + 1 >= len(timepoints):
            self._report(f"{saved} Auto-advance stopped: {child[1]} is the last frame of this field.", hc.DONE)
            return
        following = timepoints[timepoints.index(child[1]) + 1]
        daughters = [n for t, n in strip_compute.daughters_of(editor._links, child[0], child[1], child[2]) if t == following]
        if len(daughters) != 1:
            why = (f"cell {child[2]} is linked to no cell at {following}" if not daughters else
                   f"cell {child[2]} divides at {following} into {' and '.join(str(n) for n in daughters)}, so there is no one next child")
            self._report(f"{saved} Auto-advance stopped: {why}.", hc.DONE)
            return
        self.link_child = self._cell(following, daughters[0])
        self._say(self._child_prompt(daughters[0], following))
        is_daughter = ", its daughter," if strip_compute.divides(editor._links, child[0], child[1], child[2]) else ""
        self.nav.arrival = (following, None, f"{saved} Auto-advanced to {following}: cell {daughters[0]}{is_daughter} is "
                            "picked as the next child. Click its parent in the previous frame, or press Esc to stop.")
        editor.set_position(timepoints.index(following))

    # ── swapping two cells' parents (row U18) ───────────────────────────────────────────────────────────────

    def _swap_pick(self, label: int, tp: str) -> None:
        """Pick *label* for a swap: a cell with no parent, or one sharing the first cell's parent, is refused at once; a
        picked cell clicked again is dropped; two picked wait for Swap or Enter."""
        if label in self.picks:
            self.picks.remove(label)
        elif len(self.picks) >= 2:
            self._report("Swap exchanges two cells' parents: click one of the two picked cells to drop it first.", hc.REFUSED)
            return
        else:
            refusal = tc.swap_pick_refusal(self._editor._links, [self._cell(tp, v) for v in self.picks], self._cell(tp, label))
            if refusal:
                self._report(refusal, hc.REFUSED)
                return
            self.picks.append(label)
        self._show_picks()
        self._sync_confirm()
        if len(self.picks) == 2:
            a, b = (self._cell(tp, v) for v in self.picks)
            plan = tc.plan_swap(self._editor._links, a, b)
            self._say(tc.swap_prompt(a, b, plan.parents))
        else:
            self._say("Swap parents: click a second cell of this frame." if self.picks else tc.SWAP + ": click two cells.")

    def _swap(self) -> None:
        """Exchange the parents of the two picked cells as four operations, exactly what cutting both and linking each to the
        other's parent by hand saves: ``cut a``, ``cut b``, ``link parent-of-b -> a``, ``link parent-of-a -> b``."""
        tp = self._editor.shown_timepoint()
        if len(self.picks) != 2 or tp is None:
            self._report("A swap needs two cells.", hc.REFUSED)
            return
        a, b = (self._cell(tp, v) for v in self.picks)
        plan = tc.plan_swap(self._editor._links, a, b)
        if plan.refusal:
            self._report(plan.refusal, hc.REFUSED)
            return
        parent_a, parent_b = plan.parents
        batch = tc.new_id()
        ops = [tc.track_op("cut", self._stamp([a[1]]), batch, cell=list(a)),
               tc.track_op("cut", self._stamp([b[1]]), batch, cell=list(b))]
        for parent, child in ((parent_b, a), (parent_a, b)):
            ops.append(tc.track_op("link", self._stamp([child[1], parent[1]]), batch, parent=list(parent), child=list(child)))
        self._commit(tc.TRACK, ops, f"Swapped the parents of cells {a[2]} and {b[2]}.")

    def _merge(self) -> None:
        if len(self.picks) < 2:
            self._report("A merge needs two or more cells.", hc.REFUSED)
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
            frame = _frame_masks.original_stack(self._editor.ctx, self._editor._cache, self._editor.well, self._editor.fov, tp)
            if frame is None:
                self._report("There is no frame to edit here.", hc.REFUSED)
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
        """A mask operation of this frame. In a whole-volume run a drawn shape (``add``, ``redraw``) is of the plane on show,
        and says so (``plane_index``, the acquisition index the Z bar names), which is what V5's engine places it by; an erase
        or a merge acts on the whole cell and names no plane."""
        z = self._editor.z()
        if z.volume and kind in tc.PLANE_OPS:
            keys = {**keys, "plane_index": z.plane}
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

    def _commit(self, kind: str, ops: list[dict], words: str, *, said: str = "") -> bool:
        """Preview *ops*, and save them only when the preview applies every one (row U5). A refusal is shown with its reason
        and nothing is written. *said* follows *words* in what is shown (not in the history's words, which Undo repeats). Returns whether they were
        saved."""
        if self._dataset_moved():
            return False
        report = self._preview(kind, ops)
        refused = tc.refusal_text(report, [op["id"] for op in ops])
        if refused is not None:
            self._report(Outcome(False, refused), hc.REFUSED)
            return False
        before = self._report_before(kind)
        try:
            self._write(kind, ops)
        except (EditsFormatTooNew, EditsUnreadable, OSError, ValueError) as err:
            log.warning("Tracking editor: %s could not be saved: %s", kind, err)
            self._report(Outcome(False, f"Not saved: {err}."), hc.FAILED)
            return False
        self.history.saved(tc.Entry(kind, tuple(ops), words))
        self._refused = False
        line = words + said
        if kind == tc.MASK:
            erased = all(op["op"] == "delete" for op in ops)           # whose own words already name the cell removed
            line += ("" if erased else tc.removed_words(report)) + _edit_notes.removed(self._editor.ctx, self._editor.well, before)
            self._await_measure(line, ops, report)
        self._finished(line)
        return True

    def _report_before(self, kind: str):
        """The well's tracks before a *kind* of edit is saved, ``None`` for an edit of the tracks."""
        return _edit_notes.tracks(self._editor.ctx, self._editor.well) if kind == tc.MASK else None

    def _await_measure(self, line: str, ops: list[dict], report) -> None:
        """Keep what the edit reshaped or merged until it has been re-measured (:meth:`landed`)."""
        well = self._editor.well
        cells = self._reshaped.get(well, ("", []))[1]
        self._reshaped[well] = (line, cells + _edit_notes.reshaped(ops, report, volume=self._editor.z().volume))

    def landed(self, well: str) -> None:
        """The saved mask edits of *well* have been re-measured: say which drawn or merged cells of a volume now have new
        values."""
        line, cells = self._reshaped.pop(well, ("", []))
        editor = self._editor
        if editor.well != well:
            return
        said = _edit_notes.measured(editor.ctx, well, cells)
        if said:
            kept = [line] if self._reported == line else []                 # the edit's own words stay beside it
            self._report(" ".join([*kept, *said]), hc.DONE)

    def _finished(self, words: str) -> None:
        """An edit was saved: what was in progress is done, and the redraw the writer started will show it."""
        self.cancel()
        self._sync_buttons()
        self._report(words, hc.DONE)

    # ── undo and redo ───────────────────────────────────────────────────────────────────────────────────────

    def undo(self) -> bool:
        """Withdraw the last saved edit's operations by id."""
        if not self.history.can_undo():
            self._report("There is nothing to undo.")
            return False
        return self.undo_entry(self.history.done[-1])

    def undo_entry(self, entry: tc.Entry) -> bool:
        """Withdraw one saved *entry*'s operations by id: the newest is Undo, an older one is the inspector's *Undo* link
        beside an edit to a cell. A later edit that rested on this one is judged by the store as it reads the file, and
        what it declines is said by its own preview, never silently."""
        if entry not in self.history.done:
            self._report("That edit is not among this window's saved edits.", hc.REFUSED)
            return False
        if self._dataset_moved():
            return False
        editor = self._editor
        try:
            if entry.kind == tc.MASK:
                count = trc.withdraw_mask_ops(editor.ctx, editor.well, entry.ids)
            else:
                saved = {op.get("id") for op in read_edits(self._out_dir(), editor.well)}
                count = len(saved & set(entry.ids))
                trc.withdraw_track_ops(editor.ctx, editor.well, entry.ids)
        except (EditsFormatTooNew, EditsUnreadable, OSError) as err:
            self._report(f"Not undone: {err}.", hc.FAILED)
            return False
        if editor.well in self._reshaped:                          # a withdrawn edit is not one to announce
            line, cells = self._reshaped[editor.well]
            self._reshaped[editor.well] = (line, [c for c in cells if c[0] not in entry.ids])
        self.history.withdraw(entry)
        self._sync_buttons()
        self._report(f"Undone: {entry.words[:1].lower()}{entry.words[1:]}" if count else
                     "Those operations are no longer saved, so there was nothing to withdraw.", hc.DONE if count else hc.NOTE)
        return True

    def redo(self) -> bool:
        """Write the operations of the edit just undone, as they were."""
        if not self.history.can_redo():
            self._report("There is nothing to redo.")
            return False
        if self._dataset_moved():
            return False
        entry = self.history.undone[-1]
        ops = list(entry.ops)
        report = self._preview(entry.kind, ops)
        refused = tc.refusal_text(report, entry.ids)
        if refused is not None:
            self._report(refused.replace("Not saved", "Not redone", 1), hc.REFUSED)
            return False
        before = self._report_before(entry.kind)
        try:
            self._write(entry.kind, ops)
        except (EditsFormatTooNew, EditsUnreadable, OSError, ValueError) as err:
            self._report(f"Not redone: {err}.", hc.FAILED)
            return False
        self.history.redo()
        self._refused = False
        self._sync_buttons()
        line = f"Redone: {entry.words[:1].lower()}{entry.words[1:]}"
        if entry.kind == tc.MASK:
            line += _edit_notes.removed(self._editor.ctx, self._editor.well, before)
            self._await_measure(line, ops, report)
        self._report(line, hc.DONE)
        return True
