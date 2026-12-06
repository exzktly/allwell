"""SavedSelectionsList — an editable, reorderable list of saved well selections.

Built against the ``Selection`` model implemented in
``domain.selections_format``: the widget holds a working ``list[dict]``
(each dict = one ``Selection``: ``id``,
``name``, ``color``, ``hidden``, ``wells``, ``replicates``, optional ``labels``/
``source``) and emits granular signals plus a coarse ``selectionsChanged(list)``
as the user edits.

Per row: drag handle (drag-to-reorder) · visibility eye · colour dot (opens a
``ColorSwatchRow`` recolour popover) · inline-renamable name · count chip
(``len(wells)``) · kebab → ``QMenu`` (Rename / Recolour / Duplicate / Hide /
Move up / Move down / Export / Delete). Clicking the row body activates it;
clicking the chevron expands it to the selection's well chips.

**Composition (opt-in via ``setComposable(True)``):** the expanded
row becomes editable — a single flat strip of the group's well chips (each a
click-menu: *Remove*) plus a ``Add wells…`` button that opens a ``Popover``
hosting a ``WellPlateSelector`` (multi-select). A group is one condition: its
wells are implicitly its replicate set, so there are no replicate sub-lists /
solo strips. The widget does *not* enforce cross-selection well exclusivity (a
well may live in many selections — that's how bar-plot conditions overlap).

API
---
* ``setSelections(list[dict])`` / ``selections() -> list[dict]``
* ``setCurrentId(str)`` / ``currentId() -> str``
* ``setComposable(bool)`` / ``isComposable()``; ``setEnabledWells(iter)`` /
  ``enabledWells()``; ``setWellPlateFactory(callable|None)``
* ``setSelectionWells(id, wells)`` / ``setSelectionReplicates(id, reps|None)``
  (host → widget; no signal)
* signals: ``entryActivated(str)``, ``entryRenamed(str, str)``,
  ``entryRecoloured(str, str)``, ``entryVisibilityToggled(str, bool)``,
  ``entryDuplicated(str, str)``, ``entryDeleted(str)``,
  ``entryExportRequested(str)``, ``orderChanged(list)``,
  ``addFromSelectionRequested()``,
  ``wellsChanged(str, list)``, ``replicatesChanged(str, list)``,
  ``selectionsChanged(list)``
"""

from __future__ import annotations

import logging
import os as _os
import sys as _sys
import uuid as _uuid

import shiboken6

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from PySide6.QtCore import QPoint, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QScrollArea,
    QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from widgets.color_mark import ColorButton
from ui import theme
from util.well_token import canonical_well_label
from util.aw_safe import swallowed
from widgets.plate_geometry import PLATE_ALIGNMENT, apply_plate_geometry
from widgets import menu_exec
from widgets.owned_action import owned_action
from widgets import touch_glyph

# Pixel geometry for this module's controls. Named rather than written
# inline so the number is stated once and a reader can see what it sizes
# (ARCHITECTURE §8: never hardcode a pixel size at a call site).
_LST_MIN_H = 300

_HANDLE = "⠇"   # ⠇-ish drag dots
_EYE_ON = "◉"
_EYE_OFF = "○"
_CHEV_C = "▸"
_CHEV_O = "▾"

_PLATE_ROWS = "ABCDEFGH"
_ALL_WELLS = [f"{r}{c:02d}" for r in _PLATE_ROWS for c in range(1, 13)]


def _hex6(c) -> str:
    qc = QColor(c)
    return qc.name(QColor.HexRgb).upper() if qc.isValid() else theme.Colors.selection_default


def _norm_token(w) -> str | None:
    return canonical_well_label(w) if isinstance(w, str) else None


def _well_rank(w) -> int:
    t = _norm_token(w)
    if t is None:
        return 1 << 30
    return _PLATE_ROWS.index(t[0]) * 12 + (int(t[1:]) - 1)


def _dedup(seq):
    seen, out = set(), []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def _clean_wells(seq) -> list[str]:
    if not isinstance(seq, (list, tuple)):
        return []
    return _dedup(t for t in (_norm_token(w) for w in seq) if t)


def _clean_reps(reps, *, allowed: set) -> list[list[str]] | None:
    """De-overlap + restrict to ``allowed``; ``None`` for an empty result."""
    if not reps:
        return None
    seen: set = set()
    out: list[list[str]] = []
    for sub in reps:
        if not isinstance(sub, (list, tuple)):
            continue
        kept = []
        for w in sub:
            t = _norm_token(w)
            if t is None or t in seen or t not in allowed:
                continue
            seen.add(t)
            kept.append(t)
        if kept:
            out.append(kept)
    return out or None



def window_page(title: str, widget: QWidget, anchor: QWidget | None):
    """The page opener used when the window gives the list none: *widget* in a
    small window of its own. Returns the callable that closes it."""
    from PySide6.QtWidgets import QDialog
    window = QDialog(anchor.window() if anchor is not None else None)
    window.setAttribute(Qt.WA_DeleteOnClose, True)
    window.setWindowTitle(title)
    lay = QVBoxLayout(window)
    lay.addWidget(widget)
    widget.show()
    window.show()
    return window.close


#: The colour dot's diameter: the row's swatch button.
_DOT_PX = 14

class _SelectionRow(QFrame):
    activated = Signal(str)
    visibilityToggled = Signal(str, bool)   # (id, hidden)
    recolourRequested = Signal(str, QWidget)
    renameCommitted = Signal(str, str)
    kebabRequested = Signal(str, QWidget)
    expandToggled = Signal(str, bool)
    dragMoveBy = Signal(str, int)            # (id, net ± rows) — emitted on release
    compositionEdited = Signal(str, list, object)   # (id, wells, replicates|None)

    def __init__(self, sel: dict, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("SelectionRow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._id = sel["id"]
        self._expanded = False
        self._wells: list[str] = list(sel.get("wells") or [])
        self._replicates = sel.get("replicates")
        self._composable = False
        self._compact = False  # rail mode: hide drag/eye/kebab chrome, read-only.
        self._enabled_wells: list[str] = []
        self._plate_factory = None
        #: ``opener(title, widget, anchor) -> close``: where a page of this row
        #: is shown (the window's inspector); :func:`window_page` when unset.
        self._page_opener = None
        #: The compose page on show, if any (its close callable).
        self._compose_pop = None
        # Anchors the compose popover — written, never read, and the only
        # Python reference keeping it alive. Dropping it closes the popup.
        self._compose_pop = None
        self._compose_btn: QToolButton | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        top = QWidget(self)
        row = QHBoxLayout(top)
        row.setContentsMargins(theme.Spacing.sm, theme.Spacing.xs,
                               theme.Spacing.sm, theme.Spacing.xs)
        row.setSpacing(theme.Spacing.sm)

        self._chev = touch_glyph.mark(QToolButton(top))
        self._chev.setObjectName("RowGhost")
        self._chev.setText(_CHEV_C)
        self._chev.setCursor(Qt.PointingHandCursor)
        self._chev.clicked.connect(self._toggle_expand)
        row.addWidget(self._chev)

        self._handle = QLabel(_HANDLE, top)
        self._handle.setObjectName("RowHandle")
        self._handle.setCursor(Qt.OpenHandCursor)
        self._handle.setToolTip("Drag to reorder")
        self._drag_y0: float | None = None
        self._drag_steps = 0
        self._handle.mousePressEvent = self._handle_press     # type: ignore[assignment]
        self._handle.mouseMoveEvent = self._handle_move       # type: ignore[assignment]
        self._handle.mouseReleaseEvent = self._handle_release  # type: ignore[assignment]
        row.addWidget(self._handle)

        self._eye = touch_glyph.mark(QToolButton(top))
        self._eye.setObjectName("RowGhost")
        self._eye.setCheckable(True)
        self._eye.setCursor(Qt.PointingHandCursor)
        self._eye.clicked.connect(
            lambda: self.visibilityToggled.emit(self._id, self._eye.isChecked()))
        row.addWidget(self._eye)

        # The selection's colour, painted on a round swatch button (``widgets.color_mark.ColorButton``).
        self._dot = ColorButton("", top, round=True, size=QSize(_DOT_PX, _DOT_PX))
        self._dot.setObjectName("RowDot")
        self._dot.setCursor(Qt.PointingHandCursor)
        self._dot.setToolTip("Recolor")
        self._dot.clicked.connect(
            lambda: self.recolourRequested.emit(self._id, self._dot))
        row.addWidget(self._dot)

        self._name = QLabel(top)
        self._name.setObjectName("RowName")
        self._name.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        row.addWidget(self._name, 1)

        self._editor: QLineEdit | None = None

        self._chip = QLabel(top)
        self._chip.setObjectName("RowCount")
        self._chip.setAlignment(Qt.AlignCenter)
        row.addWidget(self._chip)

        self._kebab = touch_glyph.mark(QToolButton(top))
        self._kebab.setObjectName("RowGhost")
        from widgets import icons
        self._kebab.setIcon(icons.make_icon("more-horizontal", 14))    # the drawn icon, not a "⋯" in the text
        self._kebab.setToolTip("More")
        self._kebab.setAccessibleName("More")
        self._kebab.setCursor(Qt.PointingHandCursor)
        self._kebab.clicked.connect(
            lambda: self.kebabRequested.emit(self._id, self._kebab))
        row.addWidget(self._kebab)

        outer.addWidget(top)

        self._chips_host = QWidget(self)
        ch = QHBoxLayout(self._chips_host)
        ch.setContentsMargins(theme.Spacing.xl + theme.Spacing.sm, 0,
                              theme.Spacing.sm, theme.Spacing.sm)
        self._chips_inner = ch
        self._chips_host.setVisible(False)
        outer.addWidget(self._chips_host)

        self._top = top
        top.mouseDoubleClickEvent = self._begin_rename  # type: ignore[assignment]
        top.mousePressEvent = self._on_body_press        # type: ignore[assignment]

    # ── compact rail mode ────────────────────────────────────────────────
    def setCompact(self, on: bool) -> None:
        """Compact (read-only) variant for the left-rail Saved list.

        Hides the drag handle, visibility eye, and kebab; keeps the colour
        dot but disables the recolour click; the count chip remains visible
        but reads as the meta-text strip from the mockup. The row is still
        clickable to activate the selection.
        """
        on = bool(on)
        if on == self._compact:
            return
        self._compact = on
        self._handle.setVisible(not on)
        self._eye.setVisible(not on)
        self._kebab.setVisible(not on)
        # Dot stays visible (it's the colour cue); just disable its click.
        self._dot.setEnabled(not on)
        self._dot.setCursor(Qt.ArrowCursor if on else Qt.PointingHandCursor)
        # Hide the chip when compact (mockup shows meta as plain text — we keep
        # the chip but reduce visual weight via the QSS [compact="true"] rule).
        self.setProperty("compact", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def isCompact(self) -> bool:
        return self._compact

    # ── styling ──────────────────────────────────────────────────────────

    # ── populate / refresh ───────────────────────────────────────────────
    def update_from(self, sel: dict, *, current: bool, composable: bool = False,
                    enabled_wells=None, plate_factory=None, page_opener=None) -> None:
        self._id = sel["id"]
        self._composable = bool(composable)
        if enabled_wells is not None:
            self._enabled_wells = list(enabled_wells)
        self._plate_factory = plate_factory
        self._page_opener = page_opener
        hidden = bool(sel.get("hidden"))
        self._name.setText(str(sel.get("name", "")))
        f = self._name.font(); f.setStrikeOut(hidden); self._name.setFont(f)
        self._wells = list(sel.get("wells") or [])
        self._replicates = sel.get("replicates")
        self._chip.setText(str(len(self._wells)))
        col = _hex6(sel.get("color"))
        self._dot.setColor(col)
        self._eye.blockSignals(True)
        self._eye.setChecked(hidden)
        self._eye.setText(_EYE_OFF if hidden else _EYE_ON)
        self._eye.setToolTip("Hidden — click to show" if hidden else "Visible — click to hide")
        self._eye.blockSignals(False)
        self.setProperty("current", "true" if current else "false")
        self._name.setProperty("hiddenRow", "true" if hidden else "false")
        # Hidden rows look dimmed via the RowName[hiddenRow="true"] QSS
        # selector (colour swap). Per-widget ``opacity:`` in QSS is a no-op
        # on QLabel — Qt only honours opacity via QGraphicsOpacityEffect —
        # so don't try to set it here.
        if self._expanded:
            self._fill_chips()
        self.style().unpolish(self); self.style().polish(self)

    # ── expanded body ────────────────────────────────────────────────────
    def _clear_chips(self) -> None:
        while self._chips_inner.count():
            it = self._chips_inner.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

    def _fill_chips(self) -> None:
        self._clear_chips()
        box = QWidget(self._chips_host)
        bv = QVBoxLayout(box)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(theme.Spacing.xs)
        if not self._composable:
            self._build_readonly(bv, box)
        else:
            self._build_composable(bv, box)
        self._chips_inner.addWidget(box)
        self._chips_inner.addStretch(1)

    def _build_readonly(self, bv: QVBoxLayout, parent: QWidget) -> None:
        """The wells as disabled chips, or a named placeholder when there are none.

        **No fallback around the chips**, and the absence is deliberate. This
        used to build them inside ``except Exception`` with a comma-joined
        ``QLabel`` underneath it, which had two problems and solved neither.

        Nothing it could catch was real: ``widgets/chip_group`` is first-party
        and ships in every profile and every frozen bundle — ``all_well.spec``
        filters the tree by excluded *feature* directories, never by widget —
        so the import cannot fail in a working install. What the catch did
        instead was swallow genuine faults in the loop beneath it and render a
        comma list, which looks like a deliberate compact style rather than
        like something going wrong. That is the one substitution §7 forbids:
        degraded output indistinguishable from good output. And the fallback
        could not have survived the case it looks written for either — a
        ``_wells`` holding anything but strings raises just as hard inside
        ``", ".join`` as inside ``addChip``.

        An *empty* selection is a different thing from a failed one, and now
        says so. It renders the named placeholder, which is a fact about the
        selection rather than a symptom, and the only path that reaches it.
        """
        from widgets.chip_group import ChipGroup

        if not self._wells:
            lbl = QLabel("(no wells)", parent)
            lbl.setProperty("textRole", "label")
            lbl.setWordWrap(True)
            bv.addWidget(lbl)
            return

        cg = ChipGroup(exclusive=False)
        for w in self._wells:
            cg.addChip(w, data=w)
        cg.setEnabled(False)
        bv.addWidget(cg)

    def _chip_strip(self, label: str, wells, *, parent: QWidget) -> QWidget:
        w = QWidget(parent)
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(theme.Spacing.xs)
        if label:
            lab = QLabel(label, w)
            lab.setObjectName("RepLabel")
            h.addWidget(lab)
        for tok in wells:
            h.addWidget(self._make_chip(tok, parent=w))
        h.addStretch(1)
        return w

    def _build_composable(self, bv: QVBoxLayout, parent: QWidget) -> None:
        # A group is one condition: all its wells are its replicate set, so the
        # editor is a single flat strip of well chips (each chip → Remove) plus
        # the "Add wells…" picker. No replicate sub-lists / solo strips.
        if not self._wells:
            lbl = QLabel("(no wells — use “Add wells…”)", parent)
            lbl.setProperty("textRole", "label")
            bv.addWidget(lbl)
        else:
            bv.addWidget(self._chip_strip("wells", self._wells,
                                          parent=parent))
        # + wells…
        addw = QToolButton(parent)
        addw.setObjectName("RepBtn")
        addw.setText("Add wells…")
        addw.setCursor(Qt.PointingHandCursor)
        addw.clicked.connect(self._open_compose_popover)
        self._compose_btn = addw
        roww = QWidget(parent)
        hl = QHBoxLayout(roww)
        hl.setContentsMargins(0, theme.Spacing.xs, 0, 0)
        hl.addWidget(addw)
        hl.addStretch(1)
        bv.addWidget(roww)

    def _make_chip(self, token: str, *, parent: QWidget) -> QToolButton:
        b = QToolButton(parent)
        b.setObjectName("RowChip")
        b.setText(token)
        b.setCursor(Qt.PointingHandCursor)

        def _menu():
            m = QMenu(b)
            owned_action(m, "✕ Remove").triggered.connect(
                lambda _=False, t=token: self._remove_well(t))
            menu_exec.exec_transient_menu(m, b.mapToGlobal(QPoint(0, b.height())))
        b.clicked.connect(_menu)
        return b

    # ── composition mutations (mutate _wells, then emit) ─────────────────
    def _emit_composition(self) -> None:
        # A group's wells are its implicit replicate set — no sub-partition is
        # tracked, so the replicates payload is always ``None``.
        self.compositionEdited.emit(self._id, list(self._wells), None)

    def _remove_well(self, token: str) -> None:
        self._wells = [w for w in self._wells if w != token]
        self._fill_chips()
        self._emit_composition()

    def _open_compose_popover(self) -> None:
        """Show the wells chooser as a page (the window's inspector, or a small
        window of its own): a plate, then Cancel and OK."""
        plate = None
        if callable(self._plate_factory):
            try:
                plate = self._plate_factory()
            except Exception:
                # Logged, not silent. A factory that *raises* is not the same
                # as no factory: the default plate below enables a full 96-well
                # grid, so a caller whose factory was meant to narrow the plate
                # to its own dataset gets a chooser offering wells that dataset
                # does not have — and would have had nothing anywhere saying
                # why.
                swallowed("selection-row plate factory raised; falling back to "
                          "a full-grid plate", level=logging.WARNING)
                plate = None
        if plate is None:
            from widgets.well_plate_selector import WellPlateSelector
            plate = WellPlateSelector()
        try:
            # The app-wide plate geometry (widgets/plate_geometry.py): same caps,
            # same cell scale and same centring as every other plate map in the
            # app. The "rail" role hides the built-in action row — the popover
            # has its own OK / Cancel buttons below the plate.
            apply_plate_geometry(plate, role="rail")
        except Exception:
            swallowed()
        enabled = list(self._enabled_wells) or list(_ALL_WELLS)
        plate.setEnabledWells(enabled)
        try:
            plate.setRowColumnSelectable(True)
            plate.setSingleSelectionMode(False)
            plate.setDragMode("rect")   # rubber-band rectangle, not freeform paint
        except Exception:
            swallowed()
        plate.setSelectedWellIds([w for w in self._wells if w in set(enabled)])
        state = {"ids": [w for w in self._wells if w in set(enabled)]}
        try:
            plate.selectionChanged.connect(lambda ids: state.__setitem__("ids", list(ids)))
        except Exception:
            swallowed()

        content = QWidget()
        cv = QVBoxLayout(content)
        cv.setContentsMargins(theme.Spacing.sm, theme.Spacing.sm,
                              theme.Spacing.sm, theme.Spacing.sm)
        cv.setSpacing(theme.Spacing.sm)
        cv.addWidget(QLabel("Choose wells for this selection"))
        cv.addWidget(plate, 1, PLATE_ALIGNMENT)
        from widgets.overflow_row import OverflowRow

        br = OverflowRow(content, right=True)       # the popover's foot: one line at any width, OK always on it
        cancel = QPushButton("Cancel")
        okb = QPushButton("OK")
        okb.setProperty("variant", "primary")
        br.add(cancel)
        br.add(okb, keep=True)
        cv.addWidget(br)

        content.setParent(self)
        content.hide()
        enabled_set = set(enabled)
        anchor = self._compose_btn or self._chev
        opener = self._page_opener or window_page
        close = opener("Wells", content, anchor)
        self._compose_pop = close

        def _done():
            if callable(close):
                close()
            self._compose_pop = None

        def _commit():
            picked = sorted({w for w in state["ids"] if w in enabled_set}, key=_well_rank)
            self._wells = picked
            _done()
            self._fill_chips()
            self._emit_composition()

        okb.clicked.connect(_commit)
        cancel.clicked.connect(_done)

    # ── interactions ─────────────────────────────────────────────────────
    def _on_body_press(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.activated.emit(self._id)

    def _toggle_expand(self) -> None:
        self._expanded = not self._expanded
        self._chev.setText(_CHEV_O if self._expanded else _CHEV_C)
        if self._expanded:
            self._fill_chips()
        else:
            self._clear_chips()
        self._chips_host.setVisible(self._expanded)
        self.expandToggled.emit(self._id, self._expanded)

    def _begin_rename(self, _event=None) -> None:
        if self._editor is not None:
            return
        self._editor = QLineEdit(self._name.text(), self._top)
        self._editor.setObjectName("RowEditor")
        self._editor.selectAll()
        lay = self._top.layout()
        idx = lay.indexOf(self._name)
        self._name.setVisible(False)
        lay.insertWidget(idx, self._editor, 1)
        self._editor.setFocus()
        self._editor.editingFinished.connect(self._finish_rename)

    def _finish_rename(self) -> None:
        if self._editor is None:
            return
        new = self._editor.text().strip()
        ed = self._editor
        self._editor = None
        ed.deleteLater()
        self._name.setVisible(True)
        if new and new != self._name.text():
            self.renameCommitted.emit(self._id, new)

    def trigger_rename(self) -> None:
        self._begin_rename()

    # ── drag-handle reorder ──────────────────────────────────────────────
    def _handle_press(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_y0 = event.globalPosition().y()
            self._drag_steps = 0
            self._handle.setCursor(Qt.ClosedHandCursor)

    def _handle_move(self, event) -> None:
        if self._drag_y0 is None:
            return
        h = max(1.0, float(self.height()))
        self._drag_steps = int(round((event.globalPosition().y() - self._drag_y0) / h))

    def _handle_release(self, _event) -> None:
        steps = self._drag_steps
        self._drag_y0 = None
        self._drag_steps = 0
        self._handle.setCursor(Qt.OpenHandCursor)
        if steps:
            self.dragMoveBy.emit(self._id, steps)


class SavedSelectionsList(QWidget):
    entryActivated = Signal(str)
    entryRenamed = Signal(str, str)
    entryRecoloured = Signal(str, str)
    entryVisibilityToggled = Signal(str, bool)     # (id, hidden)
    entryDuplicated = Signal(str, str)             # (new_id, src_id)
    entryDeleted = Signal(str)
    entryExportRequested = Signal(str)
    orderChanged = Signal(list)                    # [id, …] in stored order
    addFromSelectionRequested = Signal()
    wellsChanged = Signal(str, list)               # (id, wells)
    replicatesChanged = Signal(str, list)          # (id, replicates) — [] for "no structure"
    selectionsChanged = Signal(list)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("SavedSelectionsList")
        self._selections: list[dict] = []
        self._current_id: str = ""
        self._rows: dict[str, _SelectionRow] = {}
        # Same anchor role as _SelectionRow._compose_pop above.
        self._recolour_pop = None
        self._recolour_page = None
        self._page_opener = None
        self._composable = False
        self._compact = False  # rail-side compact / read-only render.
        self._enabled_wells: list[str] = list(_ALL_WELLS)
        self._well_plate_factory = None

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(theme.Spacing.sm)

        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("SavedSelScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._body = QWidget()
        self._body.setObjectName("SavedSelBody")
        self._body.setAttribute(Qt.WA_StyledBackground, True)
        self._vbox = QVBoxLayout(self._body)
        self._vbox.setContentsMargins(theme.Spacing.xs, theme.Spacing.xs,
                                      theme.Spacing.xs, theme.Spacing.xs)
        self._vbox.setSpacing(theme.Spacing.xs)
        self._vbox.addStretch(1)
        self._scroll.setWidget(self._body)
        v.addWidget(self._scroll, 1)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(theme.Spacing.sm)
        self._from_btn = QPushButton("From selection")
        self._from_btn.clicked.connect(self.addFromSelectionRequested.emit)
        footer.addWidget(self._from_btn)
        footer.addStretch(1)
        v.addLayout(footer)



    # ── model API ────────────────────────────────────────────────────────
    def setSelections(self, selections) -> None:
        self._selections = [self._sanitise(dict(s)) for s in selections]
        self._ensure_unique()
        if self._current_id not in {s["id"] for s in self._selections}:
            self._current_id = self._selections[0]["id"] if self._selections else ""
        self._rebuild()

    def updateSelections(self, selections) -> None:
        """Like ``setSelections`` but, when the id-list (and order) is unchanged,
        updates each row in place instead of rebuilding — so an expanded /
        in-progress-edit row isn't collapsed by an upstream refresh."""
        sels = [self._sanitise(dict(s)) for s in selections]
        new_ids = [s["id"] for s in sels]
        if new_ids and new_ids == [s["id"] for s in self._selections]:
            self._selections = sels
            if self._current_id not in set(new_ids):
                self._current_id = new_ids[0]
            self._refresh_rows()
        else:
            self.setSelections(sels)

    def selections(self) -> list[dict]:
        return [dict(s) for s in self._selections]

    def setCurrentId(self, sel_id: str) -> None:
        if sel_id in {s["id"] for s in self._selections} and sel_id != self._current_id:
            self._current_id = sel_id
            self._refresh_current()

    def currentId(self) -> str:
        return self._current_id

    # ── composition config ───────────────────────────────────────────────
    def setComposable(self, on: bool) -> None:
        on = bool(on)
        if on != self._composable:
            self._composable = on
            self._rebuild()

    def isComposable(self) -> bool:
        return self._composable

    def setCompact(self, on: bool) -> None:
        """Rail-side compact / read-only mode.

        Hides per-row drag handle, eye, and kebab; disables recolour and
        rename; the row still emits ``entryActivated`` on click. Use this in
        the left rail's "Saved [N]" list (mockup §2.5). Composable mode is
        forced off whenever compact mode is on.
        """
        on = bool(on)
        if on == self._compact:
            return
        self._compact = on
        if on and self._composable:
            self._composable = False
        for row in self._rows.values():
            row.setCompact(on)
        # The "From selection" footer button exists to manage the editable
        # list on Home → Groups; in the left rail's read-only mirror it's noise.
        try:
            self._from_btn.setVisible(not on)
        except Exception:
            swallowed()

    def isCompact(self) -> bool:
        return self._compact

    def setEnabledWells(self, wells) -> None:
        self._enabled_wells = _clean_wells(wells) or list(_ALL_WELLS)
        self._refresh_rows()

    def enabledWells(self) -> list[str]:
        return list(self._enabled_wells)

    def setWellPlateFactory(self, factory) -> None:
        self._well_plate_factory = factory if callable(factory) else None
        self._refresh_rows()

    def setSelectionWells(self, sel_id: str, wells) -> None:
        s = self._by_id(sel_id)
        if s is None:
            return
        s["wells"] = _clean_wells(wells)
        s["replicates"] = _clean_reps(s.get("replicates"), allowed=set(s["wells"]))
        self._refresh_rows()

    def setSelectionReplicates(self, sel_id: str, reps) -> None:
        s = self._by_id(sel_id)
        if s is None:
            return
        s["replicates"] = _clean_reps(reps, allowed=set(s.get("wells") or []))
        self._refresh_rows()

    # ── helpers ──────────────────────────────────────────────────────────
    @staticmethod
    def _sanitise(s: dict) -> dict:
        s.setdefault("id", "")
        s.setdefault("name", "Group")
        s["color"] = _hex6(s.get("color", "#5B9BF8"))
        s["hidden"] = bool(s.get("hidden"))
        s["wells"] = list(s.get("wells") or [])
        if "replicates" not in s:
            s["replicates"] = None
        s.setdefault("source", "user")
        return s

    def _mint_id(self) -> str:
        taken = {s["id"] for s in self._selections}
        while True:
            i = _uuid.uuid4().hex[:8]
            if i not in taken:
                return i

    def _ensure_unique(self) -> None:
        seen_ids: set[str] = set()
        seen_names: set[str] = set()
        for s in self._selections:
            if not s["id"] or s["id"] in seen_ids:
                s["id"] = self._mint_id_excluding(seen_ids)
            seen_ids.add(s["id"])
            s["name"] = self._unique_name(s["name"], taken=seen_names)
            seen_names.add(s["name"])

    def _mint_id_excluding(self, taken: set[str]) -> str:
        while True:
            i = _uuid.uuid4().hex[:8]
            if i not in taken and all(x["id"] != i for x in self._selections):
                return i

    def _unique_name(self, name: str, *, exclude_id: str | None = None,
                     taken: set[str] | None = None) -> str:
        name = name.strip() or "Group"
        if taken is None:
            taken = {s["name"] for s in self._selections if s["id"] != exclude_id}
        if name not in taken:
            return name
        base = f"{name}_v2"
        if base not in taken:
            return base
        i = 2
        while f"{base} {i}" in taken:
            i += 1
        return f"{base} {i}"

    def _by_id(self, sel_id: str) -> dict | None:
        for s in self._selections:
            if s["id"] == sel_id:
                return s
        return None

    def _index_of(self, sel_id: str) -> int:
        for i, s in enumerate(self._selections):
            if s["id"] == sel_id:
                return i
        return -1

    def _display_order(self) -> list[dict]:
        return ([s for s in self._selections if not s["hidden"]]
                + [s for s in self._selections if s["hidden"]])

    def _row_kwargs(self) -> dict:
        return dict(composable=self._composable, enabled_wells=self._enabled_wells,
                    plate_factory=self._well_plate_factory, page_opener=self._page_opener)

    def setPageOpener(self, opener) -> None:
        """Show this list's pages — a row's wells chooser, Recolour — through
        ``opener(title, widget, anchor)``, which returns the callable that
        closes the page. Unset, each opens in a small window of its own."""
        self._page_opener = opener
        for row in self._rows.values():
            row._page_opener = opener

    # ── view build ───────────────────────────────────────────────────────
    def _rebuild(self) -> None:
        while self._vbox.count() > 1:
            it = self._vbox.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self._rows = {}
        order = self._display_order()
        if not order:
            # Fill the empty panel with a centered hint instead of leaving a
            # large void above the marooned "From selection" / "Import" footer.
            self._vbox.insertStretch(0)
            hint = QLabel(
                "No groups yet.\nUse “Add” above or “From selection” below "
                "to create one."
            )
            hint.setProperty("textRole", "help")
            hint.setAlignment(Qt.AlignCenter)
            hint.setWordWrap(True)
            self._vbox.insertWidget(self._vbox.count() - 1, hint)
        for s in order:
            row = _SelectionRow(s, self._body)
            row.activated.connect(self._on_activated)
            row.visibilityToggled.connect(self._on_visibility)
            row.recolourRequested.connect(self._on_recolour_requested)
            row.renameCommitted.connect(self._on_renamed)
            row.kebabRequested.connect(self._on_kebab)
            row.dragMoveBy.connect(self._on_drag_move)
            row.compositionEdited.connect(self._on_composition_edited)
            row.update_from(s, current=(s["id"] == self._current_id), **self._row_kwargs())
            if self._compact:
                row.setCompact(True)
            self._vbox.insertWidget(self._vbox.count() - 1, row)
            self._rows[s["id"]] = row

    def _refresh_rows(self) -> None:
        for s in self._selections:
            row = self._rows.get(s["id"])
            if row is not None:
                row.update_from(s, current=(s["id"] == self._current_id), **self._row_kwargs())

    def _refresh_current(self) -> None:
        for sid, row in self._rows.items():
            s = self._by_id(sid)
            if s is not None:
                row.update_from(s, current=(sid == self._current_id), **self._row_kwargs())

    def _emit_changed(self) -> None:
        self.selectionsChanged.emit(self.selections())

    # ── row callbacks ────────────────────────────────────────────────────
    def _on_activated(self, sel_id: str) -> None:
        if sel_id != self._current_id:
            self._current_id = sel_id
            self._refresh_current()
        self.entryActivated.emit(sel_id)

    def _on_visibility(self, sel_id: str, hidden: bool) -> None:
        s = self._by_id(sel_id)
        if s is None:
            return
        s["hidden"] = bool(hidden)
        self._rebuild()
        self.entryVisibilityToggled.emit(sel_id, s["hidden"])
        self._emit_changed()

    def _on_renamed(self, sel_id: str, new_name: str) -> None:
        s = self._by_id(sel_id)
        if s is None:
            return
        final = self._unique_name(new_name, exclude_id=sel_id)
        if final == s["name"]:
            return
        s["name"] = final
        self._refresh_rows()
        self.entryRenamed.emit(sel_id, final)
        self._emit_changed()

    def _on_composition_edited(self, sel_id: str, wells, reps) -> None:
        s = self._by_id(sel_id)
        if s is None:
            return
        s["wells"] = list(wells)
        s["replicates"] = ([list(x) for x in reps] if isinstance(reps, (list, tuple)) and reps
                           else None)
        row = self._rows.get(sel_id)
        if row is not None:
            row.update_from(s, current=(sel_id == self._current_id), **self._row_kwargs())
        self.wellsChanged.emit(sel_id, list(s["wells"]))
        self.replicatesChanged.emit(sel_id, [list(x) for x in (s["replicates"] or [])])
        self._emit_changed()

    def _on_recolour_requested(self, sel_id: str, anchor: QWidget) -> None:
        s = self._by_id(sel_id)
        if s is None:
            return
        from widgets.colour_page import ColourPage
        recents = [x["color"] for x in self._selections if x["id"] != sel_id][:8]
        # The one colour page: the palette's swatches over the custom picker.
        old = self._recolour_page
        if old is not None and shiboken6.isValid(old) and old.isHidden():
            old.deleteLater()                         # the page of a previous Recolour, given back
        page = ColourPage(self, recents=recents)
        page.hide()
        page.setColor(s["color"])

        def _picked(c: QColor):
            s["color"] = _hex6(c)
            self._refresh_rows()
            self.entryRecoloured.emit(sel_id, s["color"])
            self._emit_changed()
        page.colorPicked.connect(_picked)
        self._recolour_page = page
        self._recolour_pop = (self._page_opener or window_page)("Recolor", page, anchor)

    def _on_kebab(self, sel_id: str, anchor: QWidget) -> None:
        s = self._by_id(sel_id)
        if s is None:
            return
        m = QMenu(self)
        a_rename = m.addAction("Rename")
        a_recolour = m.addAction("Recolor…")
        a_dup = m.addAction("Duplicate")
        a_hide = m.addAction("Show" if s["hidden"] else "Hide")
        m.addSeparator()
        idx = self._index_of(sel_id)
        a_up = m.addAction("Move up")
        a_down = m.addAction("Move down")
        a_up.setEnabled(idx > 0)
        a_down.setEnabled(0 <= idx < len(self._selections) - 1)
        m.addSeparator()
        a_export = m.addAction("Export…")
        a_delete = m.addAction("Delete")
        chosen = menu_exec.exec_transient_menu(
            m, anchor.mapToGlobal(QPoint(0, anchor.height())))
        if chosen is None:
            return
        if chosen is a_rename:
            row = self._rows.get(sel_id)
            if row is not None:
                row.trigger_rename()
        elif chosen is a_recolour:
            self._on_recolour_requested(sel_id, anchor)
        elif chosen is a_dup:
            self._duplicate(sel_id)
        elif chosen is a_hide:
            self._on_visibility(sel_id, not s["hidden"])
        elif chosen is a_up:
            self._move(sel_id, -1)
        elif chosen is a_down:
            self._move(sel_id, +1)
        elif chosen is a_export:
            self.entryExportRequested.emit(sel_id)
        elif chosen is a_delete:
            self._delete(sel_id)

    # ── mutations ────────────────────────────────────────────────────────
    def _duplicate(self, sel_id: str) -> None:
        s = self._by_id(sel_id)
        if s is None:
            return
        new = dict(s)
        new["id"] = self._mint_id()
        new["name"] = self._unique_name(f"{s['name']} copy")
        new["source"] = "user"
        idx = self._index_of(sel_id)
        self._selections.insert(idx + 1, new)
        self._rebuild()
        self.entryDuplicated.emit(new["id"], sel_id)
        self.orderChanged.emit([x["id"] for x in self._selections])
        self._emit_changed()

    def _delete(self, sel_id: str) -> None:
        idx = self._index_of(sel_id)
        if idx < 0:
            return
        self._selections.pop(idx)
        if self._current_id == sel_id:
            self._current_id = self._selections[min(idx, len(self._selections) - 1)]["id"] if self._selections else ""
        self._rebuild()
        self.entryDeleted.emit(sel_id)
        self.orderChanged.emit([x["id"] for x in self._selections])
        self._emit_changed()

    def _move(self, sel_id: str, step: int) -> None:
        idx = self._index_of(sel_id)
        if idx < 0:
            return
        new_idx = max(0, min(len(self._selections) - 1, idx + step))
        if new_idx == idx:
            return
        self._selections.insert(new_idx, self._selections.pop(idx))
        self._rebuild()
        self.orderChanged.emit([x["id"] for x in self._selections])
        self._emit_changed()

    def _on_drag_move(self, sel_id: str, steps: int) -> None:
        QTimer.singleShot(0, lambda: self._move(sel_id, steps))


# ── standalone visual test ──────────────────────────────────────────────────
if __name__ == "__main__":
    from PySide6.QtWidgets import (
        QApplication, QCheckBox, QHBoxLayout as _HB, QLabel, QVBoxLayout, QWidget as _QW,
    )

    app = QApplication.instance() or QApplication(_sys.argv)
    app.setStyleSheet(theme.qss())

    root = _QW()
    root.setWindowTitle("SavedSelectionsList — demo")
    pad = theme.Spacing.lg
    lay = QVBoxLayout(root)
    lay.setContentsMargins(pad, pad, pad, pad)
    lay.setSpacing(theme.Spacing.md)

    title = QLabel("SavedSelectionsList (editable + composable)")
    title.setProperty("textRole", "pageTitle")
    lay.addWidget(title)

    lst = SavedSelectionsList()
    lst.setEnabledWells(_ALL_WELLS)
    lst.setComposable(True)
    tr = theme.Colors.trace
    lst.setSelections([
        {"id": "aaaa1111", "name": "Control", "color": tr[0], "hidden": False,
         "wells": ["A01", "A02", "A03", "B01", "B02", "B03", "C03"],
         "replicates": [["A01", "A02", "A03"], ["B01", "B02", "B03"]], "source": "bar_group"},
        {"id": "bbbb2222", "name": "Drug A — 1µM", "color": tr[1], "hidden": False,
         "wells": ["C01", "C02", "C03"], "replicates": [["C01", "C02", "C03"]], "source": "rep_set"},
        {"id": "cccc3333", "name": "Drug A — 10µM", "color": tr[2], "hidden": False,
         "wells": ["D01", "D02", "D03"], "replicates": None, "source": "user"},
        {"id": "dddd4444", "name": "Untreated", "color": theme.Colors.text_secondary, "hidden": True,
         "wells": ["E01", "E02"], "replicates": None, "source": "import"},
    ])
    lst.setCurrentId("bbbb2222")
    lst.setMinimumHeight(_LST_MIN_H)
    lay.addWidget(lst, 1)

    row = _HB()
    cb = QCheckBox("composable")
    cb.setChecked(True)
    cb.toggled.connect(lst.setComposable)
    row.addWidget(cb)
    row.addStretch(1)
    lay.addLayout(row)

    echo = QLabel("(expand a row → edit chips / replicates / + wells…)")
    echo.setProperty("textRole", "label")
    echo.setWordWrap(True)
    lay.addWidget(echo)
    lst.entryActivated.connect(lambda i: echo.setText(f"activated → {i}"))
    lst.entryRenamed.connect(lambda i, n: echo.setText(f"renamed {i} → {n}"))
    lst.entryRecoloured.connect(lambda i, c: echo.setText(f"recolored {i} → {c}"))
    lst.entryVisibilityToggled.connect(lambda i, h: echo.setText(f"{i} hidden={h}"))
    lst.orderChanged.connect(lambda ids: echo.setText("order → " + ", ".join(ids)))
    lst.entryDeleted.connect(lambda i: echo.setText(f"deleted → {i}"))
    lst.wellsChanged.connect(lambda i, w: echo.setText(f"wells[{i}] → {w}"))
    lst.replicatesChanged.connect(lambda i, r: echo.setText(f"replicates[{i}] → {r}"))
    lst.addFromSelectionRequested.connect(lambda: echo.setText("from-selection requested"))

    root.resize(480, 480)
    root.show()
    _sys.exit(app.exec())


def _row_qss() -> str:
    c, r = theme.Colors, theme.Radii
    return f"""
    QFrame#SelectionRow {{ background: transparent; border-radius: {r.sm}px;
        border-left: 3px solid transparent; }}
    QFrame#SelectionRow[current="true"] {{
        background-color: {c.selected};
        border-left: 3px solid {c.accent};
    }}
    QFrame#SelectionRow[current="true"] QLabel#RowName {{
        color: {c.text_primary};
        font-weight: 700;
    }}
    QToolButton#RowGhost {{ border: none; background: transparent; color: {c.text_secondary};
        padding: 0 2px; }}
    QToolButton#RowGhost:hover {{ color: {c.text_primary}; }}
    QLabel#RowHandle {{ color: {c.text_disabled}; }}
    QLabel#RowName {{ color: {c.text_primary}; }}
    QLabel#RowName[hiddenRow="true"] {{ color: {c.text_secondary}; }}
    QLabel#RowCount {{ color: {c.text_secondary}; background-color: {c.control};
        border: 1px solid {c.border_subtle}; border-radius: {r.xs}px; padding: 0 6px; }}
    QLabel#RepLabel {{ color: {c.text_secondary}; font-size: {theme.Typography.caption_size}px; }}
    QToolButton#RowChip {{ color: {c.text_primary}; background-color: {c.control};
        border: 1px solid {c.border_subtle}; border-radius: {r.xs}px; padding: 1px 6px; }}
    QToolButton#RowChip:hover {{ border-color: {c.accent}; }}
    QToolButton#RepBtn {{ border: 1px solid {c.border_subtle}; border-radius: {r.xs}px;
        background: transparent; color: {c.text_secondary}; padding: 0 4px; }}
    QToolButton#RepBtn:hover {{ color: {c.text_primary}; border-color: {c.field_edge}; }}
    """


def _list_qss() -> str:
    c, r = theme.Colors, theme.Radii
    return f"""
    QScrollArea#SavedSelScroll {{ background: transparent; }}
    QWidget#SavedSelBody {{ background-color: {c.card}; border: 1px solid {c.border_subtle};
        border-radius: {r.sm}px; }}
    """


def qss() -> str:
    """The rows' and the list's rules, included by the application sheet (``ui/component_qss.py``)."""
    return _row_qss() + _list_qss()
