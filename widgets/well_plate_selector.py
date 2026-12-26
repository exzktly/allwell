"""WellPlateSelector — the 8×12 microplate selector.

Composes a custom-painted plate grid (clickable A–H row letters and 1–12 column
numbers act as whole-row / whole-column controls) with an optional action row
(``All 96`` / ``Invert`` / ``Clear``). Selected/decorated wells render as "lit
chips": a radial gradient + a faint top sheen.

Beyond the basic flat selection set, the widget supports the decoration /
interaction surface an embedding app needs:

* **Per-well enabled state** — ``setEnabledWells`` / ``setWellEnabled``. Disabled
  wells recede visually and are ignored by clicks, drags and hover.
* **Per-well colour overrides** — ``setWellColors`` / ``setWellColor`` /
  ``setWellState`` so the host can paint app-defined states (selected = accent,
  replicate-set membership, …) regardless of the widget's own selection set.
* **Drag-to-select** — press and drag across wells to toggle a run in one
  gesture (``setDragSelectEnabled``); ``selectionDragFinished`` fires once at the
  end so consumers can do a single refresh.
* **Selection mode** — ``"select"`` (the widget owns a selection set) or
  ``"passive"`` (clicks/headers only *emit* signals; the host owns state).
* **Row/column header signals** — ``rowHeaderActivated(str)`` /
  ``columnHeaderActivated(str)`` (row letter ``"A"``…, zero-padded column
  ``"01"``…), plus ``setRowColumnSelectable`` to disable header interaction.
* **Single-selection mode** — ``setSingleSelectionMode`` keeps at most one well
  selected.
* **Tooltips** — the hovered well's ID, or a custom ``setWellTooltipProvider``.

API (selection)
---------------
* ``selectedWells`` — Qt property: list of well IDs like ``"A01"`` (sorted).
  Also ``selectedWellIds()`` / ``setSelectedWellIds(iterable)``.
* ``selectAll()`` / ``clearSelection()`` / ``invertSelection()`` (operate on
  enabled wells).
* ``selectionChanged(list)`` — emitted with the new sorted well-ID list.

All metrics derive from the widget font / available size — no hardcoded device
pixels — so the plate is DPI / font-scaling aware. Styled from ``theme`` tokens.
"""

from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from PySide6.QtCore import (
    Property, QEvent, QMimeData, QPoint, QPointF, QRectF, QSize, Qt, Signal,
)
from PySide6.QtGui import (
    QBrush, QColor, QDrag, QFont, QFontMetricsF, QLinearGradient, QPainter, QPen, QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QPushButton, QSizePolicy, QToolTip,
    QVBoxLayout, QWidget,
)

from ui import theme
from widgets import form_registry
from widgets._support import with_alpha

_ROW_LETTERS = "ABCDEFGH"

#: The smallest the column numbers and row letters are drawn when the plate is
#: shrunk, and the share of a column's width "12" may fill.
_HEADER_FONT_FLOOR_PX = 6
_HEADER_FILL = 0.95
_N_ROWS = 8
_N_COLS = 12


def _well_id(row: int, col: int) -> str:
    return f"{_ROW_LETTERS[row]}{col + 1:02d}"


def _row_letter(row: int) -> str:
    return _ROW_LETTERS[row]


def _col_label(col: int) -> str:
    return f"{col + 1:02d}"


def _parse_well_id(well_id) -> tuple[int, int] | None:
    if isinstance(well_id, tuple) and len(well_id) == 2:
        r, c = well_id
        if isinstance(r, int) and isinstance(c, int) and 0 <= r < _N_ROWS and 0 <= c < _N_COLS:
            return r, c
        return None
    wid = str(well_id).strip().upper()
    if len(wid) < 2 or wid[0] not in _ROW_LETTERS:
        return None
    try:
        col = int(wid[1:]) - 1
    except ValueError:
        return None
    row = _ROW_LETTERS.index(wid[0])
    if 0 <= row < _N_ROWS and 0 <= col < _N_COLS:
        return row, col
    return None


def _to_qcolor(value) -> QColor | None:
    if value is None:
        return None
    c = QColor(value)
    return c if c.isValid() else None


#: How a marker glyph is drawn on a well.
#:
#: Measured off a render rather than chosen: at 0.62 of a 17 px well the glyph
#: came out ~10 px with a **1 px stem**, one bright column and one half-lit
#: one, with a 2 px half-filled gap between stem and dot. At 1x it read as a
#: tick or a smear rather than as the character it is, and a 1 px stroke picks
#: up heavy red/cyan subpixel fringing that looks like a rendering fault. The
#: plate is the surface where a mark has to be *found*, on one of ninety-six
#: wells, so it is drawn heavily.
_MARKER_HEIGHT_FRAC = 0.78
_MARKER_MIN_PX = 9
_MARKER_BOLD = True


def marker_ink(fill: str | None) -> str:
    """The ink a marker takes on a well filled with *fill*.

    The previous rule was ``ink_dark if group_color is not None else
    text_primary`` — a *proxy* for "the fill is bright", and wrong for one of
    the colours this plate can paint. Against a mid grey such as
    #5F6B7C, the muted ink the plate once filled neutral wells with, a dark ink gives a contrast ratio of 3.88:1:
    below AA for normal text and hopeless for a stroke this thin.

    So the fill is measured instead of guessed at. Relative luminance by the
    WCAG definition, which is the same arithmetic the theme's own contrast
    notes use; ``None`` means an unfilled well, where the panel background is
    dark and the light ink is right.
    """
    if not fill:
        return theme.Colors.text_primary
    try:
        col = QColor(fill)
        parts = [c / 255.0 for c in (col.red(), col.green(), col.blue())]
    except Exception:
        return theme.Colors.text_primary
    lin = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
           for v in parts]
    lum = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    # 0.1791 is the luminance at which black and white are equally legible
    # ((1.05/x) == ((x+0.05)/0.05)); above it black wins, below it white does.
    return theme.Colors.ink_dark if lum > 0.1791 else theme.Colors.text_primary


class _PlateGrid(QWidget):
    """The painted grid + headers. Decoration / interaction state lives here."""

    selectionChanged = Signal()
    selectionDragFinished = Signal()
    rowHeaderActivated = Signal(str)       # row letter, e.g. "A"
    columnHeaderActivated = Signal(str)    # zero-padded column, e.g. "01"
    wellActivated = Signal(str)            # well id, e.g. "A07" (passive mode)
    wellDropped = Signal(str, str)         # (well id under cursor, payload token)
    cornerToggled = Signal(bool)           # corner all/none in passive mode (True=all)
    pathChanged = Signal(list)             # ordered well ids, "path" selection model
    # "paint" selection model: the grid owns no membership of its own, it just
    # reports the gesture. The host latches its own add/remove polarity on the
    # press and applies both signals to whatever collection it is editing.
    wellPaintPressed = Signal(str)         # left-press landed on this well
    wellPaintDragged = Signal(str)         # drag entered this well (once each)
    paintDragFinished = Signal()           # button released, gesture over

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PlateGrid")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.PointingHandCursor)

        # Selection set: (row, col) -> trace index (recomputed on change).
        self._selected: dict[tuple[int, int], int] = {}
        # Decoration overrides.
        self._enabled: set[tuple[int, int]] | None = None   # None ⇒ all enabled
        self._colors: dict[tuple[int, int], QColor] = {}
        # Per-well degree of completion, 0..1. Empty for every plate that does
        # not opt in (see ``set_well_fraction``).
        self._fractions: dict[tuple[int, int], float] = {}
        # Wells drawn with an extra accent ring on top of whatever else they
        # are wearing — a third state orthogonal to colour and selection, for a
        # host that must say "these wells belong to the thing you are editing
        # right now" without disturbing the colour that says which group they
        # are in. Empty for every plate that does not opt in.
        self._rings: set[tuple[int, int]] = set()
        # The acquisition path: an ordered list of (row, col), used only when
        # ``_selection_model`` is "path". Element i is the well visited at
        # stage position i. Kept separate from ``_selected`` on purpose — that
        # dict's insertion order is destroyed by ``_recolor``/``selected_ids``,
        # which sort so a well's rank colour is stable wherever it appears.
        self._path: list[tuple[int, int]] = []
        self._selection_model = "set"          # "set" | "path" | "paint"
        # Interaction config.
        self._mode = "select"                  # "select" | "passive"
        self._drag_select = True
        self._rc_selectable = True
        self._single_select = False
        self._tooltip_provider = None          # Callable[[str], str] | None
        self._markers: dict[tuple[int, int], str] = {}  # per-well glyph overlay
        self._marker_inks: dict[tuple[int, int], str] = {}  # a glyph's own ink, when the host names one
        self._colored_wells_lit = False        # paint colour-override wells raised/lit
        # Draw a rim on every selected well, on top of whatever the fill says.
        # Off by default: on a plate whose fill is free, selection already shows
        # as the difference between lit and recessed, and a second mark saying
        # the same thing is noise. A host that spends the fill on data has no
        # such difference to offer and turns this on — see ``_paint_selection_rim``.
        self._selection_rim = False
        # Drag-source / drop-sink config (heatmap-layout DnD).
        self._drag_mime: str | None = None     # when set, a press starts a QDrag
        self._accept_mime: str | None = None   # when set, the grid accepts drops
        self._drag_press_pos: QPoint | None = None
        self._drag_press_cell: tuple[int, int] | None = None
        # Transient hover / drag-select state.
        self._hover_cell: tuple[int, int] | None = None
        self._hover_row: int | None = None
        self._hover_col: int | None = None
        self._hover_corner = False
        #: A plate that only *reports* — a run dashboard's status map. It keeps
        #: hover tooltips (the per-well counts live nowhere else) and loses the
        #: corner select-all and the pointing-hand cursor, both of which
        #: advertise a control that has nothing to do. "passive" selection mode
        #: is not enough on its own: the corner is deliberately live there, for
        #: the group plates whose host wires ``cornerToggled`` to show/hide all.
        self._report_only = False
        #: Disabled to be read, not dimmed (``WellPlateSelector.setLocked``): the plate is showing a run.
        self._locked = False
        form_registry.declare_drag_owner(self)   # a drag on the grid selects wells (``set_report_only``)
        self._drag_active = False
        self._drag_adding = True
        self._drag_visited: set[tuple[int, int]] = set()
        # Rectangle ("rubber-band") drag-select state (when _drag_mode == "rect").
        self._drag_mode = "paint"              # "paint" | "rect"
        self._rect_start: tuple[int, int] | None = None
        self._rect_cur: tuple[int, int] | None = None
        self._rect_base: dict[tuple[int, int], int] = {}
        self._rect_polarity = "add"            # "add" | "remove"

    # ── geometry (all font / size relative) ──────────────────────────────
    def _label_extent(self) -> float:
        return self.fontMetrics().height() * 1.7

    def _header_font(self, cell: float) -> QFont:
        """The font the column numbers and row letters are drawn in: the
        widget's own, shrunk until "12" fits one column's width and a letter
        fits one row's height.

        The labels sit in a band sized from the widget's font, but each is
        centred in one well's pitch. When the plate is shrunk (Analyze's
        phone Progress view fits it to a short page) the pitch falls below
        the font's size, and at full size "10", "11" and "12" ran into one
        another and the row letters were stacked on top of each other."""
        font = QFont(self.font())
        size = font.pixelSize()
        by_pixel = size > 0
        if not by_pixel:
            size = font.pointSizeF()
        if size <= 0:
            return font
        floor = _HEADER_FONT_FLOOR_PX if by_pixel else _HEADER_FONT_FLOOR_PX * 0.75
        for _ in range(24):
            fm = QFontMetricsF(font)
            if (fm.horizontalAdvance("12") <= cell * _HEADER_FILL
                    and fm.height() <= cell) or size <= floor:
                break
            size = max(floor, size - 0.5)
            if by_pixel:
                font.setPixelSize(max(1, round(size)))
            else:
                font.setPointSizeF(size)
        return font

    def _metrics(self) -> tuple[float, float, float, float]:
        lab = self._label_extent()
        avail_w = max(1.0, self.width() - lab - 2.0)
        avail_h = max(1.0, self.height() - lab - 2.0)
        cell = max(1.0, min(avail_w / _N_COLS, avail_h / _N_ROWS))
        total_w = lab + cell * _N_COLS
        total_h = lab + cell * _N_ROWS
        ox = (self.width() - total_w) / 2.0 + lab
        oy = (self.height() - total_h) / 2.0 + lab
        return lab, cell, ox, oy

    def _cell_rect(self, row: int, col: int) -> QRectF:
        _lab, cell, ox, oy = self._metrics()
        return QRectF(ox + col * cell, oy + row * cell, cell, cell)

    def _well_rect(self, row: int, col: int) -> QRectF:
        cr = self._cell_rect(row, col)
        d = cr.width() * 0.80
        return QRectF(cr.center().x() - d / 2.0, cr.center().y() - d / 2.0, d, d)

    def _corner_rect(self) -> QRectF:
        """Small circle in the top-left header intersection. Acts as the
        select-all / select-none toggle (multi-select plates only)."""
        lab, _cell, ox, oy = self._metrics()
        # Square sub-region of the corner header cell. Size is a bit smaller
        # than the row-label box so the circle reads as a discrete control.
        d = lab * 0.55
        cx = max(0.0, ox - lab) + lab / 2.0
        cy = max(0.0, oy - lab) + lab / 2.0
        return QRectF(cx - d / 2.0, cy - d / 2.0, d, d)

    def _corner_active(self) -> bool:
        # Shown in multi-select ("select") mode, and also in "passive" mode
        # (replicate-set / group plotting) where it emits ``cornerToggled`` for
        # the host to show/hide all groups — so the all/none toggle stays
        # available even when per-well plate selection is disabled.
        #
        # Never outside the "set" model. The corner toggles the selection set,
        # and neither of the other models has one: "select all" has no meaning
        # for a route (in what order?), and a "paint" plate's membership lives
        # in the host, which this control cannot reach.
        if self._selection_model != "set" or self._report_only:
            return False
        return self._mode in ("select", "passive") and not self._single_select

    def _enabled_keys(self) -> set[tuple[int, int]]:
        if self._enabled is None:
            return {(r, c) for r in range(_N_ROWS) for c in range(_N_COLS)}
        return set(self._enabled)

    def _corner_all_selected(self) -> bool:
        keys = self._enabled_keys()
        if not keys:
            return False
        return keys.issubset(set(self._selected))

    def sizeHint(self) -> QSize:
        u = max(20, round(self.fontMetrics().height() * 1.7))
        lab = round(self._label_extent())
        return QSize(lab + u * _N_COLS, lab + u * _N_ROWS)

    def minimumSizeHint(self) -> QSize:
        # A small floor so the plate can shrink to fit a narrow container (e.g.
        # the ~300px review rail) instead of forcing horizontal overflow. The
        # grid paints fully responsively — ``_metrics`` scales the cell size to
        # whatever width/height it is given — so the minimum only needs to keep
        # the 12x8 grid minimally legible, NOT reserve the preferred size.
        # ``sizeHint`` carries the (larger) preferred size and the Expanding
        # size policy fills the available width when there is room; this floor
        # is what the layout squeezes toward when space is tight. The cell edge
        # is a fixed 12px (not font-scaled) so the minimum stays well under the
        # rail width on HiDPI too, where a font-derived floor would balloon.
        u = 12
        lab = round(self.fontMetrics().height() * 1.2)
        return QSize(lab + u * _N_COLS, lab + u * _N_ROWS)

    # Lock the plate's aspect ratio: at any given width the layout knows the
    # minimum height that keeps the wells circular and the row/column labels
    # legible. Prevents the Groups tab's stacked plate + groups
    # from crushing the plate when the centre column is short.
    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, w: int) -> int:
        lab = self._label_extent()
        # Cell size that fits the offered width (label column + 12 cells).
        cell = max(1.0, (max(1.0, float(w)) - lab) / _N_COLS)
        return int(round(lab + cell * _N_ROWS))

    # ── enabled / colour decoration ──────────────────────────────────────
    def _is_enabled(self, key: tuple[int, int]) -> bool:
        return self._enabled is None or key in self._enabled

    def set_enabled_wells(self, ids) -> None:
        if ids is None:
            new = None
        else:
            new = set()
            for w in ids:
                parsed = _parse_well_id(w)
                if parsed is not None:
                    new.add(parsed)
        if new == self._enabled:
            return
        self._enabled = new
        sel_before = dict(self._selected)
        path_before = list(self._path)
        # Drop selection / colours / hover for now-disabled wells.
        if new is not None:
            self._selected = {k: v for k, v in self._selected.items() if k in new}
            self._colors = {k: v for k, v in self._colors.items() if k in new}
            self._fractions = {k: v for k, v in self._fractions.items() if k in new}
            # Rings too: a disabled well paints as an empty socket, and an
            # accent ring around a socket says the host is marking a well that
            # is not there.
            self._rings = {k for k in self._rings if k in new}
            self._path = [k for k in self._path if k in new]
            if self._hover_cell is not None and self._hover_cell not in new:
                self._hover_cell = None
        self._recolor()
        self.update()
        if self._selected != sel_before:
            # Disabling a well dropped it from the selection — tell consumers.
            self.selectionChanged.emit()
        if self._path != path_before:
            # And from the acquisition route, which is a second model with its
            # own signal. Every other place ``_path`` is mutated emits this;
            # these two setters truncated it silently, so the order editor kept
            # showing a route through wells the plate no longer has.
            self.pathChanged.emit(self.path_ids())

    def set_well_enabled(self, well_id, enabled: bool) -> None:
        parsed = _parse_well_id(well_id)
        if parsed is None:
            return
        if self._enabled is None:
            self._enabled = {(r, c) for r in range(_N_ROWS) for c in range(_N_COLS)}
        sel_before = dict(self._selected)
        path_before = list(self._path)
        if enabled:
            self._enabled.add(parsed)
        else:
            self._enabled.discard(parsed)
            self._selected.pop(parsed, None)
            self._colors.pop(parsed, None)
            self._fractions.pop(parsed, None)
            self._rings.discard(parsed)
            if parsed in self._path:
                self._path.remove(parsed)
        self._recolor()
        self.update()
        if self._selected != sel_before:
            # Same rule as ``set_enabled_wells`` above: disabling a well drops
            # it from the selection, and a selection that changed without
            # saying so leaves the plate disagreeing with the app-wide well set
            # that every plot reads. The two setters answer one question and
            # only one of them was answering it.
            self.selectionChanged.emit()
        if self._path != path_before:
            self.pathChanged.emit(self.path_ids())

    def set_well_colors(self, mapping) -> None:
        for w, col in (mapping or {}).items():
            self.set_well_color(w, col, _defer=True)
        self.update()

    def set_well_fraction(self, well_id, fraction) -> None:
        """Degree of completion for one well, or ``None`` to drop the wedge.

        Opt-in and off by default: every other user of this plate — Review's
        rail, the heat-map drag source, the replicate pickers — never sets a
        fraction and paints exactly as before.
        """
        key = _parse_well_id(well_id)
        if key is None:
            return
        if fraction is None:
            self._fractions.pop(key, None)
        else:
            self._fractions[key] = max(0.0, min(1.0, float(fraction)))
        self.update()

    def set_well_ring(self, well_id, on: bool = True) -> None:
        """Draw (or drop) an accent ring around one well.

        A decoration layer of its own, deliberately not folded into colour or
        selection: a host may need to mark a subset of already-coloured wells
        as the ones it is currently editing, and both of those channels are
        already saying something else.
        """
        key = _parse_well_id(well_id)
        if key is None:
            return
        if on:
            self._rings.add(key)
        else:
            self._rings.discard(key)
        self.update()

    def set_well_rings(self, ids) -> None:
        """Replace the whole ring set in one repaint."""
        new = {k for k in (_parse_well_id(w) for w in (ids or ())) if k is not None}
        if new == self._rings:
            return
        self._rings = new
        self.update()

    def clear_well_rings(self) -> None:
        if self._rings:
            self._rings.clear()
            self.update()

    # ── ordered-path model ("path" selection model only) ─────────────────
    def set_selection_model(self, model: str) -> None:
        """How this plate's gesture maps to a model.

        ``"set"``    the default: the grid owns an unordered selection set.
        ``"path"``   the grid owns an ordered acquisition route; a click
                     appends an off-path well or removes an on-path one.
        ``"paint"``  the grid owns *nothing*. It reports the press/drag/release
                     gesture (``wellPaintPressed`` / ``wellPaintDragged`` /
                     ``paintDragFinished``) and the host applies it to whatever
                     it is editing — used where plate membership is not a plain
                     set of clicked wells (Batch Export, where dropping one
                     well can add the replicate set it belongs to, and where
                     several groups overlap on the same plate).
        """
        if model not in ("set", "path", "paint"):
            raise ValueError(
                f"unknown selection model {model!r}; "
                "expected 'set', 'path' or 'paint'"
            )
        self._selection_model = model

    def selection_model(self) -> str:
        return self._selection_model

    def path_ids(self) -> list[str]:
        """The path as canonical well ids, in visit order."""
        return [_well_id(r, c) for (r, c) in self._path]

    def set_path_ids(self, ids, *, emit: bool = False) -> bool:
        """Replace the path. Returns whether it actually changed.

        Unparseable and duplicate tokens are dropped rather than raising — the
        callers are file-name parsers and restored job specs, where a token
        that means nothing must not take the widget down with it.
        """
        new: list[tuple[int, int]] = []
        seen: set[tuple[int, int]] = set()
        for w in ids or ():
            parsed = _parse_well_id(w)
            if parsed is not None and parsed not in seen:
                seen.add(parsed)
                new.append(parsed)
        if new == self._path:
            return False
        self._path = new
        self.update()
        if emit:
            self.pathChanged.emit(self.path_ids())
        return True

    def set_well_color(self, well_id, color, *, _defer: bool = False) -> None:
        parsed = _parse_well_id(well_id)
        if parsed is None:
            return
        qc = _to_qcolor(color)
        if qc is None:
            self._colors.pop(parsed, None)
        else:
            self._colors[parsed] = qc
        if not _defer:
            self.update()

    def clear_well_colors(self) -> None:
        if self._colors:
            self._colors.clear()
            self.update()

    def set_well_state(self, well_id, state: str) -> None:
        """Convenience: ``"selected"`` / ``"neutral"`` / ``"disabled"`` /
        ``"color:#hex"`` / ``"muted:#hex"`` mapped to the enabled/colour
        primitives. (The host can always use those primitives directly.)"""
        parsed = _parse_well_id(well_id)
        if parsed is None:
            return
        s = str(state)
        if s == "disabled":
            self.set_well_enabled(well_id, False)
            return
        self.set_well_enabled(well_id, True)
        if s == "selected":
            self.set_well_color(well_id, theme.Colors.accent)
        elif s == "neutral":
            self.set_well_color(well_id, None)
        elif s.startswith("color:"):
            self.set_well_color(well_id, s[len("color:"):])
        elif s.startswith("muted:"):
            base = _to_qcolor(s[len("muted:"):])
            self.set_well_color(well_id, base.darker(220) if base else None)

    # ── interaction config ───────────────────────────────────────────────
    def set_mode(self, mode: str) -> None:
        if mode in ("select", "passive"):
            self._mode = mode

    def mode(self) -> str:
        return self._mode

    def set_drag_select_enabled(self, on: bool) -> None:
        self._drag_select = bool(on)

    def set_drag_mode(self, mode: str) -> None:
        """``"paint"`` (toggle each cell the cursor crosses — the default) or
        ``"rect"`` (rubber-band: drag a rectangle, all enclosed enabled cells
        are added — or removed, if the press cell was already selected)."""
        if mode in ("paint", "rect"):
            self._drag_mode = mode

    def drag_mode(self) -> str:
        return self._drag_mode

    def set_locked(self, on: bool) -> None:
        """Whether a disabled plate is drawn at full strength; see ``WellPlateSelector.setLocked``."""
        self._locked = bool(on)
        self.update()

    def set_report_only(self, on: bool) -> None:
        """Make this plate a read-out rather than a control.

        Drops the corner select-all and the pointing-hand cursor. Hover
        tooltips stay: a dashboard's per-well detail (``FOV 7/12``,
        ``downloading 42%``) is readable nowhere else, which is why the plate
        cannot simply be made transparent to the mouse.
        """
        self._report_only = bool(on)
        self.setCursor(Qt.ArrowCursor if on else Qt.PointingHandCursor)
        form_registry.declare_drag_owner(self, not self._report_only)
        self.update()

    def is_report_only(self) -> bool:
        return self._report_only

    def set_row_column_selectable(self, on: bool) -> None:
        self._rc_selectable = bool(on)
        if not on and (self._hover_row is not None or self._hover_col is not None):
            self._hover_row = self._hover_col = None
            self.update()

    def set_single_selection_mode(self, on: bool) -> None:
        self._single_select = bool(on)
        if on and len(self._selected) > 1:
            keep = next(iter(sorted(self._selected)))
            self._selected = {keep: 0}
            self._changed()

    def set_tooltip_provider(self, provider) -> None:
        self._tooltip_provider = provider

    def set_well_marker(self, well_id, glyph, ink: str | None = None) -> None:
        """Overlay a short glyph (e.g. a status icon) centred on a well, or
        clear it with ``glyph=None``. *ink* is the glyph's own colour; without
        one it takes the ink :func:`marker_ink` picks for the well's fill. A
        host names one when the glyph's colour says something, as the run
        plate's red ✕ on a white "problem" well does."""
        parsed = _parse_well_id(well_id)
        if parsed is None:
            return
        if glyph:
            self._markers[parsed] = str(glyph)
            if ink:
                self._marker_inks[parsed] = str(ink)
            else:
                self._marker_inks.pop(parsed, None)
        else:
            self._markers.pop(parsed, None)
            self._marker_inks.pop(parsed, None)
        self.update()

    def clear_well_fractions(self) -> None:
        if self._fractions:
            self._fractions.clear()
            self.update()

    def clear_well_markers(self) -> None:
        if self._markers:
            self._markers.clear()
            self._marker_inks.clear()
            self.update()

    def selection_rim(self) -> bool:
        return self._selection_rim

    def set_selection_rim(self, on: bool) -> None:
        """Whether a selected well wears a rim over its fill.

        For a host that has spent the fill on data of its own. See
        :meth:`_paint_selection_rim`.
        """
        on = bool(on)
        if on != self._selection_rim:
            self._selection_rim = on
            self.update()

    def set_colored_wells_lit(self, on: bool) -> None:
        on = bool(on)
        if on != self._colored_wells_lit:
            self._colored_wells_lit = on
            self.update()

    def set_drag_mime(self, mime: str | None) -> None:
        """When *mime* is set, pressing a well and dragging past the platform
        drag distance starts a ``QDrag`` carrying that well's id under *mime*.

        Clicking still selects: the press only arms the drag, and a release that
        never reached the drag distance applies the ordinary click behaviour
        (toggle in ``select`` mode, ``wellActivated`` in ``passive`` mode).
        Press-and-drag paint/rubber-band selection is the one gesture the drag
        source takes over, since it is the same gesture as dragging a well out.
        """
        self._drag_mime = mime or None
        if not self._drag_mime:
            self._drag_press_pos = None
            self._drag_press_cell = None

    def set_accept_drop_mime(self, mime: str | None) -> None:
        """When *mime* is set, the grid accepts drops carrying *mime* and emits
        ``wellDropped(well_id_under_cursor, payload)`` on drop."""
        self._accept_mime = mime or None
        self.setAcceptDrops(bool(self._accept_mime))

    # ── selection helpers ────────────────────────────────────────────────
    def _recolor(self) -> None:
        palette_n = len(theme.Colors.trace)
        for i, key in enumerate(sorted(self._selected)):
            self._selected[key] = i % palette_n

    def _changed(self) -> None:
        self._recolor()
        self.updateGeometry()
        self.update()
        self.selectionChanged.emit()

    def selected_ids(self) -> list[str]:
        return [_well_id(r, c) for (r, c) in sorted(self._selected)]

    def set_ids(self, ids) -> None:
        new: dict[tuple[int, int], int] = {}
        for w in ids or ():
            parsed = _parse_well_id(w)
            if parsed is not None and self._is_enabled(parsed):
                new[parsed] = 0
        if self._single_select and len(new) > 1:
            new = {next(iter(sorted(new))): 0}
        if new == self._selected:
            return
        self._selected = new
        self._changed()

    def _add(self, key: tuple[int, int]) -> None:
        if self._single_select:
            self._selected = {key: 0}
        else:
            self._selected[key] = 0

    def toggle_well(self, row: int, col: int, *, force=None) -> None:
        key = (row, col)
        if not self._is_enabled(key):
            return
        present = key in self._selected
        want = (not present) if force is None else bool(force)
        if want == present:
            return
        if want:
            self._add(key)
        else:
            self._selected.pop(key, None)
        self._changed()

    def _toggle_keys(self, keys) -> None:
        """Toggle a whole line of cells: clear it when every enabled cell is
        already selected, otherwise select them all. In single-select mode
        "select them all" collapses to the first cell, since the widget may
        only ever hold one."""
        if not keys:
            return
        if all(k in self._selected for k in keys):
            for k in keys:
                self._selected.pop(k, None)
        elif self._single_select:
            self._selected = {keys[0]: 0}
        else:
            for k in keys:
                self._selected[k] = 0
        self._changed()

    def toggle_row(self, row: int) -> None:
        self._toggle_keys([(row, c) for c in range(_N_COLS)
                           if self._is_enabled((row, c))])

    def toggle_col(self, col: int) -> None:
        self._toggle_keys([(r, col) for r in range(_N_ROWS)
                           if self._is_enabled((r, col))])

    def set_all(self, on: bool) -> None:
        if on:
            new = {(r, c): 0 for r in range(_N_ROWS) for c in range(_N_COLS)
                   if self._is_enabled((r, c))}
            if self._single_select and len(new) > 1:
                new = {next(iter(sorted(new))): 0}
        else:
            new = {}
        if new == self._selected:
            return
        self._selected = new
        self._changed()

    def invert(self) -> None:
        new = {(r, c): 0
               for r in range(_N_ROWS) for c in range(_N_COLS)
               if self._is_enabled((r, c)) and (r, c) not in self._selected}
        if self._single_select and len(new) > 1:
            new = {next(iter(sorted(new))): 0}
        self._selected = new
        self._changed()

    # ── input ────────────────────────────────────────────────────────────
    def _hit(self, x: float, y: float) -> tuple | None:
        """('corner',) | ('well', r, c) | ('row', r) | ('col', c) | None."""
        _lab, cell, ox, oy = self._metrics()
        if self._corner_active() and self._corner_rect().contains(x, y):
            return ("corner",)
        col = int((x - ox) // cell) if x >= ox else -1
        row = int((y - oy) // cell) if y >= oy else -1
        in_cols = 0 <= col < _N_COLS
        in_rows = 0 <= row < _N_ROWS
        if y < oy and in_cols:
            return ("col", col)
        if x < ox and in_rows:
            return ("row", row)
        if in_rows and in_cols:
            return ("well", row, col)
        return None

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        hit = self._hit(event.position().x(), event.position().y())
        if hit is None:
            return
        kind = hit[0]
        if kind == "corner":
            target = not self._corner_all_selected()
            if self._mode == "select":
                self.set_all(target)
                # Mirror the redraw-trigger semantics of a click-finish drag so
                # downstream consumers re-render immediately.
                self.selectionDragFinished.emit()
            elif self._mode == "passive":
                # Group mode: the plate is passive, so let the host toggle group
                # visibility (it decides all-vs-none from the actual groups).
                self.cornerToggled.emit(target)
            return
        if kind == "row":
            if not self._rc_selectable:
                return
            if self._mode == "select":
                self.toggle_row(hit[1])              # emits selectionChanged first
            self.rowHeaderActivated.emit(_row_letter(hit[1]))
            return
        if kind == "col":
            if not self._rc_selectable:
                return
            if self._mode == "select":
                self.toggle_col(hit[1])             # emits selectionChanged first
            self.columnHeaderActivated.emit(_col_label(hit[1]))
            return
        # well
        r, c = hit[1], hit[2]
        if not self._is_enabled((r, c)):
            return
        if self._drag_mime:
            # Drag-source mode: capture the press and arm a possible QDrag, but
            # defer the selection action to the release. A press that never
            # travels past the platform drag distance is an ordinary click, so
            # the plate keeps working as a well picker while it doubles as a
            # drag source.
            self._drag_press_pos = event.position().toPoint()
            self._drag_press_cell = (r, c)
            event.accept()
            return
        self._press_well(r, c)

    def _press_well(self, r: int, c: int) -> None:
        """Apply the selection behaviour of a left-press on well ``(r, c)``.

        Split out of :meth:`mousePressEvent` because drag-source mode replays it
        from :meth:`mouseReleaseEvent`, once the gesture is known to be a click
        rather than the start of a QDrag.
        """
        if not self._is_enabled((r, c)):
            return
        if self._selection_model == "paint":
            self._drag_active = True
            self._drag_visited = {(r, c)}
            self.wellPaintPressed.emit(_well_id(r, c))
            return
        if self._selection_model == "path":
            # Clicking an off-path well appends it as the next stop; clicking
            # one already on the path removes it, and the rest renumber for
            # free because the numbers are positions in this list.
            if (r, c) in self._path:
                self._path.remove((r, c))
            else:
                self._path.append((r, c))
            self.update()
            self.pathChanged.emit(self.path_ids())
            return
        if self._mode == "passive":
            self.wellActivated.emit(_well_id(r, c))
            return
        # select mode
        if self._drag_select and not self._single_select:
            if self._drag_mode == "rect":
                self._drag_active = True
                self._rect_polarity = "remove" if (r, c) in self._selected else "add"
                self._rect_base = dict(self._selected)
                self._rect_start = (r, c)
                self._rect_cur = (r, c)
                self._apply_rect()
                self.update()
            else:
                self._drag_active = True
                self._drag_adding = (r, c) not in self._selected
                self._drag_visited = {(r, c)}
                self.toggle_well(r, c, force=self._drag_adding)
        else:
            self.toggle_well(r, c)

    def mouseMoveEvent(self, event) -> None:
        if (self._drag_mime and self._drag_press_pos is not None
                and (event.buttons() & Qt.LeftButton)):
            moved = (event.position().toPoint() - self._drag_press_pos).manhattanLength()
            if moved >= QApplication.startDragDistance():
                cell = self._drag_press_cell
                self._drag_press_pos = None
                self._drag_press_cell = None
                if cell is not None:
                    wid = _well_id(cell[0], cell[1])
                    mime = QMimeData()
                    mime.setData(self._drag_mime, wid.encode("utf-8"))
                    drag = QDrag(self)
                    drag.setMimeData(mime)
                    drag.exec(Qt.MoveAction | Qt.CopyAction)
                event.accept()
                return

        pos = event.position()
        hit = self._hit(pos.x(), pos.y())
        cell = row = col = None
        corner = False
        if hit is not None:
            if hit[0] == "corner":
                corner = True
            elif hit[0] == "well" and self._is_enabled((hit[1], hit[2])):
                cell = (hit[1], hit[2])
            elif hit[0] == "row" and self._rc_selectable:
                row = hit[1]
            elif hit[0] == "col" and self._rc_selectable:
                col = hit[1]
        if (cell, row, col, corner) != (
            self._hover_cell, self._hover_row, self._hover_col, self._hover_corner,
        ):
            self._hover_cell, self._hover_row, self._hover_col = cell, row, col
            self._hover_corner = corner
            self.update()

        if self._drag_active and (event.buttons() & Qt.LeftButton):
            if self._selection_model == "paint":
                if cell is not None and cell not in self._drag_visited:
                    self._drag_visited.add(cell)
                    self.wellPaintDragged.emit(_well_id(cell[0], cell[1]))
                return
            if self._drag_mode == "rect":
                if cell is not None and cell != self._rect_cur:
                    self._rect_cur = cell
                    self._apply_rect()
                    self.update()
            elif cell is not None and cell not in self._drag_visited:
                self._drag_visited.add(cell)
                self.toggle_well(cell[0], cell[1], force=self._drag_adding)

    def mouseReleaseEvent(self, event) -> None:
        # A drag-source press defers its selection action until the gesture is
        # resolved: ``mouseMoveEvent`` clears the armed cell the moment it
        # starts a QDrag, so a cell still armed here belongs to a plain click
        # and gets the press behaviour now. ``_press_well`` may set
        # ``_drag_active``, which the block below then finishes exactly as it
        # would for a press-driven selection.
        pending = self._drag_press_cell
        self._drag_press_pos = None
        self._drag_press_cell = None
        if pending is not None:
            self._press_well(pending[0], pending[1])
        if self._drag_active:
            painting = self._selection_model == "paint"
            self._drag_active = False
            self._drag_visited = set()
            self._rect_start = None
            self._rect_cur = None
            self._rect_base = {}
            self.update()
            # A paint gesture changed nothing in this widget's own selection,
            # so ``selectionDragFinished`` would be a lie to anything listening
            # for "the selection settled". Its own end-of-gesture signal says
            # what actually happened.
            if painting:
                self.paintDragFinished.emit()
            else:
                self.selectionDragFinished.emit()
        super().mouseReleaseEvent(event)

    def _apply_rect(self) -> None:
        """Recompute ``_selected`` for the current rubber-band rectangle."""
        if self._rect_start is None or self._rect_cur is None:
            return
        r0, c0 = self._rect_start
        r1, c1 = self._rect_cur
        box = {(r, c)
               for r in range(min(r0, r1), max(r0, r1) + 1)
               for c in range(min(c0, c1), max(c0, c1) + 1)
               if self._is_enabled((r, c))}
        base = dict(self._rect_base)
        if self._rect_polarity == "add":
            for k in box:
                base.setdefault(k, 0)
        else:
            for k in box:
                base.pop(k, None)
        if base != self._selected:
            self._selected = base
            self._changed()

    # ── drop sink (heatmap-layout DnD) ───────────────────────────────────
    def dragEnterEvent(self, event) -> None:
        if self._accept_mime and event.mimeData().hasFormat(self._accept_mime):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if self._accept_mime and event.mimeData().hasFormat(self._accept_mime):
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        if not (self._accept_mime and event.mimeData().hasFormat(self._accept_mime)):
            super().dropEvent(event)
            return
        try:
            pt = event.position().toPoint()
        except AttributeError:  # very old Qt fallback
            pt = event.pos()
        hit = self._hit(pt.x(), pt.y())
        well_id = _well_id(hit[1], hit[2]) if (hit is not None and hit[0] == "well") else ""
        token = bytes(event.mimeData().data(self._accept_mime)).decode("utf-8", "ignore").strip()
        if token:
            self.wellDropped.emit(well_id, token)
        event.acceptProposedAction()

    def leaveEvent(self, _event) -> None:
        if (self._hover_cell, self._hover_row, self._hover_col, self._hover_corner) != (
            None, None, None, False,
        ):
            self._hover_cell = self._hover_row = self._hover_col = None
            self._hover_corner = False
            self.update()

    def event(self, ev) -> bool:
        if ev.type() == QEvent.ToolTip:
            # A ToolTip can be delivered while a *modal* dialog (e.g. the
            # Open-directory picker) owns the event loop. Driving QToolTip from a
            # widget whose window isn't the active one then crashes with a native
            # access violation on Windows. Only handle the tooltip when this
            # plate's window is the active window; otherwise defer to the base
            # handler (which shows nothing).
            if not self.isVisible() or self.window() is not QApplication.activeWindow():
                return super().event(ev)
            pos = ev.pos()
            hit = self._hit(pos.x(), pos.y())
            if hit is not None and hit[0] == "well":
                wid = _well_id(hit[1], hit[2])
                text = wid
                if self._tooltip_provider is not None:
                    try:
                        text = str(self._tooltip_provider(wid)) or wid
                    except Exception:
                        text = wid
                QToolTip.showText(ev.globalPos(), text, self)
            elif hit is not None and hit[0] == "corner":
                text = "Clear selection" if self._corner_all_selected() else "Select all wells"
                QToolTip.showText(ev.globalPos(), text, self)
            else:
                QToolTip.hideText()
            ev.accept()
            return True
        return super().event(ev)

    # ── painting ─────────────────────────────────────────────────────────
    def _paint_fraction(self, p: QPainter, wr: QRectF, base: QColor,
                        fraction: float, hovered: bool) -> None:
        """Paint the well *as* a two-tone pie of its own state colour.

        A solid well says which stage it reached; it cannot say how far through
        that stage it is, so a well on its first FOV-group and one on its last
        look identical for however long the well takes — which on a timelapse
        plate is most of the run. Here the whole well is the dial: the dark
        tone is what is done, the light tone what is left, both of them the
        state's own colour, so the well still reads as that state at a glance
        and resolves into a proportion when looked at.

        The done wedge is the state's own colour, undarkened — the same orange a
        solid processing well has always been — and the remainder is a lighter
        tint of it, via :meth:`_lighten` rather than ``QColor.lighter``. That
        distinction is the whole point of the tone: Qt's ``lighter`` desaturates
        once value saturates, and at these tokens' value it returns pure white,
        so an empty dial on an uploaded well used to be a white disc with no hue
        left to say which stage it was in. A dial and a solid well of the same
        state read as the same colour, which is what the dial is for: it adds a
        proportion to the state, it does not restate it in a different hue. The earlier form had
        this the other way round, filling from bright toward a darker spent
        tone, which made a mostly-finished well a muddy brown that matched
        neither the legend swatch nor an unstarted well beside it.

        Full-diameter deliberately. An inset ring inside the well body left
        about fifteen pixels to work with at the dashboard's real size, and a
        one-twelfth wedge in fifteen pixels is a few pixels of nothing. Taking
        the whole area gives the boundary the well's full width to travel.

        Clockwise from twelve o'clock, which is how a dial is read. Qt measures
        counter-clockwise sixteenths of a degree from three o'clock, hence the
        90° offset and the negative span.
        """
        base = QColor(base)
        relief = self._DIAL_RELIEF
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(self._sphere_gradient(
            wr, self._remaining_tone(base), relief)))
        p.drawEllipse(wr)
        span = max(0.0, min(1.0, fraction))
        if span > 0.0:
            angle = -int(round(span * 360.0 * 16))
            p.setBrush(QBrush(self._sphere_gradient(wr, base, relief)))
            p.drawPie(wr, 90 * 16, angle)
            # Stroke the wedge — its two radii and its arc — so the division
            # reads even where the two fills are closest. Tone alone cannot
            # carry it for every state: green's halves stay within 33 luminance
            # of each other under the highlight even at the damped relief, and a
            # 96-well plate draws each of these about twelve pixels across.
            # Skipped at a full dial, where the "boundary" is the rim the well
            # already has and stroking it again only thickens that line.
            if span < 1.0:
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(base.darker(170), max(1.0, wr.width() * 0.03)))
                p.drawPie(wr, 90 * 16, angle)
        # Exactly the rim and specular highlight a plain well gets, at the same
        # widths, so a dial is the same object as every other well and not a
        # flat disc that appeared where a sphere used to be. A well that starts
        # progressing should gain a boundary inside itself, not change what
        # kind of thing it is.
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(theme.Colors.text_primary) if hovered
                      else base.darker(170), max(1.0, wr.width() * 0.04)))
        p.drawEllipse(wr)
        self._paint_specular(p, wr)

    #: How much of a plain well's relief a *dial* keeps.
    #:
    #: A dial draws two tones in the same pixels, and the sphere's highlight
    #: blends toward white — which compresses two tones *together*, because the
    #: nearer both are to white the smaller the gap between them. At full
    #: relief the done and remaining halves of a green well came within 25
    #: luminance of each other under the highlight, against 39 at the centre,
    #: and the done wedge was itself 35% of the way to white: reported as "the
    #: completed portion is too light, I can't see the difference".
    #:
    #: 0.43 puts the highlight at 15% toward white and the shadow at
    #: ``darker(115)``, which lifts that worst case to 33. A plain well keeps
    #: the full relief (see :meth:`_paint_lit`): it has no internal boundary for
    #: the highlight to compress, so its shading costs nothing. Only the dial
    #: carries a second signal in the same pixels, so only the dial pays.
    _DIAL_RELIEF = 0.43

    @classmethod
    def _remaining_tone(cls, base: QColor) -> QColor:
        """The unfinished half of a dial: the state's colour, paler."""
        return cls._lighten(QColor(base), 0.55)

    @classmethod
    def _sphere_stops(cls, tone: QColor, relief: float = 1.0):
        """The three gradient stops for *tone*, scaled by *relief*.

        Separated from :meth:`_sphere_gradient` so the tones can be measured
        without painting — the guard that the two halves of a dial stay apart
        is arithmetic over exactly these values.

        The highlight blends toward white rather than calling
        ``tone.lighter(150)``: at these tokens' value that call desaturates to
        pure white, so the sphere's upper-left blew out to a colourless patch on
        every lit well. ``darker`` needs no such treatment — lowering value
        never touches saturation.
        """
        relief = max(0.0, min(1.0, float(relief)))
        return (cls._lighten(tone, 0.35 * relief),
                QColor(tone),
                tone.darker(int(round(100 + 35 * relief))))

    @classmethod
    def _sphere_gradient(cls, wr: QRectF, tone: QColor,
                         relief: float = 1.0) -> QRadialGradient:
        """The shading that makes a well read as a sphere, in *tone*.

        Shared by the plain well and by each half of a progress dial, so a well
        that starts progressing keeps its form and only gains a boundary inside
        itself. Two separate flat-fill and gradient-fill paths had the dial
        rendering as a flat disc beside spherical neighbours, which read as a
        different kind of object rather than the same well further along.

        *relief* scales the shading. A dial passes :attr:`_DIAL_RELIEF`, for the
        reason recorded there.
        """
        grad = QRadialGradient(
            wr.center().x() - wr.width() * 0.15,
            wr.center().y() - wr.height() * 0.20,
            wr.width() * 0.75,
        )
        hi, mid, lo = cls._sphere_stops(tone, relief)
        grad.setColorAt(0.0, hi)
        grad.setColorAt(0.55, mid)
        grad.setColorAt(1.0, lo)
        return grad

    @staticmethod
    def _paint_specular(p: QPainter, wr: QRectF) -> None:
        """The highlight arc across the well's upper face."""
        hl = QRectF(wr).adjusted(
            wr.width() * 0.16, wr.height() * 0.10,
            -wr.width() * 0.16, -wr.height() * 0.46,
        )
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(with_alpha(theme.Colors.ink_light, 0.30), max(1.0, wr.width() * 0.06)))
        p.drawArc(hl, 20 * 16, 140 * 16)

    def _paint_well(self, p: QPainter, key, wr: QRectF, ri: int, ci: int,
                    traces, path_seq) -> None:
        """One enabled well: its body, then the marks laid over it.

        Lifted out of ``paintEvent`` because that method was carrying the
        headers, the well grid, the rubber band, the path and the disabled
        scrim, and a well is the one part of it with a decision tree of its own.
        The four layers here are independent by design — the body says what the
        well *is*, and the rim, the ring and the glyph each say something a host
        wants said *about* it, at their own radius.
        """
        c = theme.Colors
        hovered = (
            self._hover_cell == key
            or (self._rc_selectable and (self._hover_row == ri or self._hover_col == ci))
        )
        group_color = self._colors.get(key)
        in_selection = key in self._selected
        # Two visual states for wells with data:
        #   • selected → raised ``_paint_lit`` (group colour if set, else the
        #     rank-cycled trace colour).
        #   • unselected → recessed ``_paint_depressed`` with a muted tint
        #     (group colour if set, else the app's accent) so the well always
        #     reads as a faint hue rather than a dark recess.
        # A well showing progress is drawn AS the dial — the pie is the well
        # body, not something laid over one. Falls through to the marker glyph
        # below like any other well.
        frac = self._fractions.get(key)
        # A well on the acquisition path is lit like a selected one — the path
        # *is* this plate's selection when the model is ordered, and it carries
        # its visit number below.
        on_path = self._selection_model == "path" and key in path_seq
        # With the rim on, selection is said by the rim alone and never by the
        # fill. Lighting an uncoloured selected well hands it ``traces[rank]`` —
        # whose first entries ARE the palette a host inks its values from,
        # ``#6AB2FB`` in both — so selecting an unannotated well painted it the
        # exact colour of a value it had not been given. Left recessed it goes
        # on reading "no value", which is the true thing about it, and wears the
        # rim to say it is picked.
        lit = ((in_selection and not self._selection_rim) or on_path
               or (self._colored_wells_lit and group_color is not None))
        if frac is not None:
            self._paint_fraction(
                p, wr,
                group_color if group_color is not None else QColor(c.accent),
                frac, hovered)
        elif lit:
            self._paint_lit(p, wr, self._lit_base(key, group_color, on_path,
                                                  traces), hovered)
        else:
            # An uncoloured well is tinted with the accent where it can be picked — the accent says "actionable" —
            # and left a neutral recess on a read-out plate (``set_report_only``), where nothing can be picked. A
            # run plate's idle wells took the accent's faint blue and read as nearly *Processed* beside its legend
            # (tracker row P8, ``_Docs/Markdowns/DESIGN_CRITIQUE_TRACKER.md``).
            tint = (group_color if group_color is not None
                    else None if self._report_only else QColor(c.accent))
            self._paint_depressed(p, wr, hovered, tint=tint)

        # After both painters, so a recessed well can wear it too.
        if self._selection_rim and in_selection:
            self._paint_selection_rim(p, wr)
        if key in self._rings:
            self._paint_ring(p, wr)

        glyph = self._markers.get(key)
        if on_path and not glyph:
            # The visit number is derived from the path's own order, so a host
            # never has to keep a parallel marker map in sync with it. An
            # explicit marker still wins — a host that has something else to say
            # about the well said it deliberately.
            self._paint_visit_number(p, wr, str(path_seq[key]))
        elif glyph:
            f = QFont(self.font())
            f.setPixelSize(max(_MARKER_MIN_PX, int(wr.height() * _MARKER_HEIGHT_FRAC)))
            f.setBold(_MARKER_BOLD)
            p.setFont(f)
            # Ink chosen from the fill it will sit on, not from whether the
            # well happens to carry a group colour — see ``marker_ink``.
            p.setPen(QColor(self._marker_inks.get(key) or marker_ink(
                group_color.name() if group_color is not None else None)))
            p.drawText(wr, int(Qt.AlignCenter), glyph)
            p.setFont(self.font())

    def _lit_base(self, key, group_color, on_path: bool, traces) -> QColor:
        """The ink a lit well takes, in priority order."""
        if group_color is not None:
            return group_color
        if on_path:
            # One hue for the whole path: a visit order is a route, not eight
            # unrelated series, so the rank-cycled trace palette would say
            # something the data doesn't.
            return QColor(theme.Colors.accent)
        return QColor(traces[self._selected[key] % len(traces)])

    def _paint_lit(self, p: QPainter, wr: QRectF, base: QColor,
                   hovered: bool) -> None:
        c = theme.Colors
        base = QColor(base)
        p.setBrush(QBrush(self._sphere_gradient(wr, base)))
        p.setPen(QPen(QColor(c.text_primary) if hovered else base.darker(170),
                      max(1.0, wr.width() * 0.04)))
        p.drawEllipse(wr)
        self._paint_specular(p, wr)

    @staticmethod
    def _paint_selection_rim(p: QPainter, wr: QRectF) -> None:
        """"This one is in your selection", said without touching the fill.

        A host that colours its wells has already spent the fill on data, so it
        has nothing left to say selection with: ``_paint_lit`` takes the colour
        override as its ``base`` whether or not the well is selected, which
        renders a selected assigned well and an unselected one identically. On
        a plate whose whole job is "select these wells, then give them a value"
        that is the interaction breaking, not a cosmetic shortfall.

        Inset rather than outside the body, because outside is taken:
        :meth:`_paint_ring` annotates a well from 7% beyond its edge, and this
        plate's hosts need both marks on one well at once — a well can be
        unassigned *and* selected, which is the commonest well there is on a
        plate someone is halfway through filling.

        ``text_primary`` rather than ``accent``: the accent is the ring's, and a
        near-white rim is the one ink in the palette that no value can take, so
        it cannot be read as one more category. Two marks, two inks, two radii.

        Turning this on also stops selection *lighting* an uncoloured well, in
        the paint loop above. Colour on such a plate means "this is the value the
        well holds", and the rank-cycled trace palette a lit selection would
        reach for opens with the same ``#6AB2FB`` a host's first value does — so
        picking an unannotated well used to paint it the exact colour of a value
        nobody had given it.
        """
        r = QRectF(wr).adjusted(wr.width() * 0.05, wr.height() * 0.05,
                                -wr.width() * 0.05, -wr.height() * 0.05)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(theme.Colors.text_primary), max(1.5, wr.width() * 0.10)))
        p.drawEllipse(r)

    @staticmethod
    def _paint_ring(p: QPainter, wr: QRectF) -> None:
        """An accent ring just outside the well body.

        Drawn outside rather than on the rim so it reads as an annotation *of*
        the well rather than a change to what the well itself is: the fill
        underneath keeps saying whatever it said (group colour, dial, disabled
        grey) and the ring adds "and this one is in the thing being edited".
        """
        r = QRectF(wr).adjusted(-wr.width() * 0.07, -wr.height() * 0.07,
                                wr.width() * 0.07, wr.height() * 0.07)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(theme.Colors.accent), max(1.5, wr.width() * 0.09)))
        p.drawEllipse(r)

    def _paint_path(self, p: QPainter, cell: float) -> None:
        """Trace the visit order across the plate, over the wells.

        A quiet alpha-blended guide rather than a bold overlay: the numbers in
        the wells are what state the order, and this says how it travels.
        """
        if len(self._path) < 2:
            return
        accent = with_alpha(QColor(theme.Colors.accent), 0.55)
        width = max(1.2, cell * 0.05)
        p.setBrush(QBrush(accent))
        inset = cell * 0.40   # stop just outside each well circle
        for (r0, c0), (r1, c1) in zip(self._path, self._path[1:]):
            a = self._well_rect(r0, c0).center()
            b = self._well_rect(r1, c1).center()
            seg = QPointF(b.x() - a.x(), b.y() - a.y())
            length = (seg.x() ** 2 + seg.y() ** 2) ** 0.5
            if length <= 1e-6:
                continue
            ux, uy = seg.x() / length, seg.y() / length
            start = QPointF(a.x() + ux * inset, a.y() + uy * inset)
            end = QPointF(b.x() - ux * inset, b.y() - uy * inset)
            p.setPen(QPen(accent, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawLine(start, end)
            self._draw_arrowhead(p, end, ux, uy, cell)

    @staticmethod
    def _draw_arrowhead(p: QPainter, tip: QPointF, ux: float, uy: float,
                        cell: float) -> None:
        head = cell * 0.16
        # Base corners: back off along the segment, then step out perpendicular.
        bx, by = tip.x() - ux * head, tip.y() - uy * head
        px, py = -uy, ux
        left = QPointF(bx + px * head * 0.6, by + py * head * 0.6)
        right = QPointF(bx - px * head * 0.6, by - py * head * 0.6)
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF([tip, left, right]))

    @staticmethod
    def _blend(base: QColor, toward: QColor, t: float) -> QColor:
        """Linear RGB blend from *base* toward *toward*, ``t`` in 0..1.

        The one lerp in this file. Channel-wise in RGB rather than through
        HSV, which matters for :meth:`_lighten` — see its docstring.
        """
        try:
            br, bg, bb, _ = base.getRgb()
        except Exception:
            return QColor(toward)
        tr, tg, tb, _ = toward.getRgb()
        t = max(0.0, min(1.0, float(t)))
        return QColor(
            int(round(br * (1 - t) + tr * t)),
            int(round(bg * (1 - t) + tg * t)),
            int(round(bb * (1 - t) + tb * t)),
        )

    @classmethod
    def _lighten(cls, color: QColor, t: float) -> QColor:
        """A paler *color* that is still recognisably that colour.

        **Not** ``QColor.lighter()``. Qt's version raises the HSV *value*, and
        once value is already at the ceiling it starts dropping *saturation* —
        it lightens toward white rather than toward a pale version of the hue.
        Every state colour in this app sits at value 245–253, so
        ``accent2 #B98CF7`` came back as literally ``#ffffff``, and a well
        wearing it lost the hue that says which stage it is in. Blending toward
        white in RGB keeps the hue: the same token comes back ``#e0cbfb`` at
        ``t = 0.55``, still lilac.
        """
        return cls._blend(QColor(color), QColor(theme.Colors.ink_light), t)

    @classmethod
    def _mix_with_rail(cls, tint: QColor, t: float = 0.30) -> QColor:
        """Blend *tint* with the ``rail`` token at ``t`` (0..1).

        ``t = 0`` returns pure rail (= the plain depressed look),
        ``t = 1`` returns the pure group colour. We use a low value so
        the recessed look stays dominant and the colour reads as a
        muted hint of the group rather than the full saturation.
        """
        return cls._blend(QColor(tint), QColor(theme.Colors.rail), 1.0 - t)

    def _paint_depressed(self, p: QPainter, wr: QRectF, hovered: bool,
                         tint: QColor | None = None) -> None:
        """Paint an unselected well so it reads as a *recessed* circle.

        Uses the classic CSS ``inset`` box-shadow look:
        the fill is a vertical *linear* gradient — dark at the top
        (rim shadows the upper inside of the well) and lighter at the
        bottom (light from above reaches the floor of the recess) —
        and an inner shadow arc reinforces the dark band at the top.
        Selected / coloured wells still go through ``_paint_lit`` for the
        raised sphere look.

        When ``tint`` is supplied (the well belongs to a group but isn't
        the active selection), the recessed fill is rebased on a muted
        blend of the group colour with ``rail`` so the well still hints
        at its group membership.
        """
        c = theme.Colors
        # Wells sit on the ``control`` plate surface; the recessed
        # fill needs to be visibly darker so the eye reads it as below
        # that surface. Default base is the app's deepest token
        # (``rail``); when a group ``tint`` is provided we blend it with
        # rail so the recess keeps its sunken feel but reads as
        # group-coloured.
        if tint is None:
            base = QColor(c.rail)
        else:
            base = self._mix_with_rail(QColor(tint), 0.30)
        grad = QLinearGradient(wr.topLeft(), wr.bottomLeft())
        grad.setColorAt(0.0, base.darker(165))
        grad.setColorAt(0.55, base.darker(115))
        grad.setColorAt(1.0, base.lighter(112))
        p.setBrush(QBrush(grad))
        p.setPen(QPen(QColor(c.border_strong if hovered else c.border_subtle),
                      max(1.0, wr.width() * 0.05)))
        p.drawEllipse(wr)
        # Top inner-shadow: a dark arc just inside the rim across the top
        # half of the well — this is the cue the eye reads as "shadow cast
        # by the well's lip into the recess".
        inner = QRectF(wr).adjusted(
            wr.width() * 0.06, wr.height() * 0.06,
            -wr.width() * 0.06, -wr.height() * 0.06,
        )
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(with_alpha(theme.Colors.ink_dark, 0.55),
                      max(1.0, wr.width() * 0.10)))
        # Qt arc angles are sixteenths of a degree, 0° at +x, CCW positive;
        # 30°→150° draws the upper half of the ellipse (the rim's shaded
        # underside).
        p.drawArc(inner, 30 * 16, 120 * 16)
        # Faint bright arc on the bottom to mirror the lit floor.
        p.setPen(QPen(with_alpha(theme.Colors.ink_light, 0.10),
                      max(1.0, wr.width() * 0.06)))
        p.drawArc(inner, 210 * 16, 120 * 16)

    def paintEvent(self, _event) -> None:
        c = theme.Colors
        traces = theme.Colors.trace
        lab, cell, ox, oy = self._metrics()

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setFont(self.font())
        header_font = self._header_font(cell)

        # Top-left corner select-all / select-none toggle. Drawn only when
        # the plate accepts multi-select interaction; otherwise the corner
        # is left blank.
        if self._corner_active():
            cr = self._corner_rect()
            all_sel = self._corner_all_selected()
            if all_sel:
                fill = QColor(c.accent)
                pen_col = QColor(c.accent)
            else:
                fill = QColor(c.card)
                pen_col = QColor(c.border_subtle)
            if self._hover_corner:
                pen_col = QColor(c.accent)
            p.setPen(QPen(pen_col, max(1.0, cr.width() * 0.10)))
            p.setBrush(fill)
            p.drawEllipse(cr)
            if all_sel:
                # Small inner dot to read as "filled / checked".
                inner = QRectF(cr).adjusted(
                    cr.width() * 0.32, cr.height() * 0.32,
                    -cr.width() * 0.32, -cr.height() * 0.32,
                )
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(c.card))
                p.drawEllipse(inner)

        # Column numbers (1–12) along the top.
        p.setFont(header_font)
        for ci in range(_N_COLS):
            rect = QRectF(ox + ci * cell, oy - lab, cell, lab)
            hot = self._rc_selectable and self._hover_col == ci
            p.setPen(QColor(c.text_primary if hot else c.text_secondary))
            p.drawText(rect, int(Qt.AlignCenter), str(ci + 1))

        # Row letters (A–H) down the left.
        for ri in range(_N_ROWS):
            rect = QRectF(ox - lab, oy + ri * cell, lab, cell)
            hot = self._rc_selectable and self._hover_row == ri
            p.setPen(QColor(c.text_primary if hot else c.text_secondary))
            p.drawText(rect, int(Qt.AlignCenter), _ROW_LETTERS[ri])
        p.setFont(self.font())

        # Visit number of each well on the acquisition path, by position.
        path_seq = {rc: i + 1 for i, rc in enumerate(self._path)}

        # Wells.
        for ri in range(_N_ROWS):
            for ci in range(_N_COLS):
                key = (ri, ci)
                wr = self._well_rect(ri, ci)
                if not self._is_enabled(key):
                    p.setBrush(QColor(c.card))
                    p.setPen(QPen(QColor(c.border_subtle), max(1.0, wr.width() * 0.04)))
                    p.drawEllipse(wr)
                    if key in self._rings:
                        self._paint_ring(p, wr)
                    continue
                self._paint_well(p, key, wr, ri, ci, traces, path_seq)

        # Rubber-band rectangle while a "rect" drag-select is in progress.
        if (self._drag_mode == "rect" and self._rect_start is not None
                and self._rect_cur is not None):
            r0, c0 = self._rect_start
            r1, c1 = self._rect_cur
            tl = self._cell_rect(min(r0, r1), min(c0, c1)).topLeft()
            br = self._cell_rect(max(r0, r1), max(c0, c1)).bottomRight()
            p.setBrush(with_alpha(QColor(c.accent), 0.14))
            p.setPen(QPen(QColor(c.accent), 1.4, Qt.DashLine))
            p.drawRect(QRectF(tl, br))

        # The ordering arrow, over the wells. Last, so it reads as a guide
        # laid across the plate rather than something a well is wearing.
        if self._selection_model == "path":
            self._paint_path(p, cell)

        # Disabled: a scrim over the finished plate rather than a disabled
        # variant of each fill. Every state this widget paints — lit, recessed,
        # dial, ring, marker, path — is carried by *colour*, so draining the
        # colour is what reads as "not active here", and one veil does that
        # uniformly where ten paired palettes would drift apart.
        #
        # It has to be painted, not left to the style: nothing in this class
        # consulted ``isEnabled()`` before, so ``setEnabled(False)`` rendered
        # pixel-identically — the plate looked as live on a tab that ignores its
        # clicks as on the one that reads them. ``setEnabledWells([])`` is not
        # the same thing and must not be used for it: an empty socket already
        # means "this well is not in the dataset".
        # A locked plate (``setLocked``) refuses input too and takes no veil: it is a run's progress display.
        if not self.isEnabled() and not self._locked:
            p.setPen(Qt.NoPen)
            p.setBrush(with_alpha(QColor(c.rail), 0.62))
            p.drawRect(self.rect())
        p.end()

    def _paint_visit_number(self, p: QPainter, wr: QRectF, text: str) -> None:
        f = QFont(self.font())
        f.setBold(True)
        f.setPixelSize(max(7, int(wr.height() * 0.52)))
        p.setFont(f)
        p.setPen(QColor(theme.Colors.ink_dark))
        p.drawText(wr, int(Qt.AlignCenter), text)
        p.setFont(self.font())


class WellPlateSelector(QWidget):
    """8×12 plate selector with header controls and All / Invert / Clear actions."""

    selectionChanged = Signal(list)
    selectionDragFinished = Signal()
    rowHeaderActivated = Signal(str)
    columnHeaderActivated = Signal(str)
    wellActivated = Signal(str)
    wellDropped = Signal(str, str)         # (well id under cursor, payload token)
    cornerToggled = Signal(bool)           # corner all/none in passive mode (True=all)
    pathChanged = Signal(list)             # ordered well ids, "path" selection model
    wellPaintPressed = Signal(str)         # "paint" selection model — see _PlateGrid
    wellPaintDragged = Signal(str)
    paintDragFinished = Signal()

    def _aw_rescale(self) -> None:
        """Re-apply the size caps of the plate's role after a UI scale (phone
        layout's rescale pass). The caps are read off the scale when they are
        set, so a plate built while phone layout was on kept its phone-sized
        caps after leaving it — 781×497 instead of 330×210 — and one built at
        the desk kept the desk's in phone layout, where its labels grow."""
        from widgets.plate_geometry import apply_plate_caps, plate_role
        role = plate_role(self)
        if role is not None:
            apply_plate_caps(self, role)

    #: Chrome around the grid — the layout's own margins, its spacing, and the
    #: action row when one is shown. Measured rather than assumed so the aspect
    #: lock below tracks the real button metrics at the current font and DPI.
    def _chrome_height(self) -> int:
        layout = self.layout()
        if layout is None:
            return 0
        margins = layout.contentsMargins()
        total = margins.top() + margins.bottom()
        for i in range(layout.count()):
            item = layout.itemAt(i)
            widget = item.widget()
            if widget is self._grid:
                continue
            if widget is not None and widget.isHidden():
                continue
            hint = item.sizeHint().height()
            if hint:
                total += layout.spacing() + hint
        return total

    def hasHeightForWidth(self) -> bool:
        """Forward the grid's aspect lock, which this wrapper is what carries.

        ``plate_geometry`` sets ``QSizePolicy.setHeightForWidth(True)`` on *this*
        widget, and this widget did not implement it — so ``QWidget``'s default
        answered -1 and the flag did nothing at all. The aspect lock existed on
        ``_PlateGrid``, one layout down, where no host's layout ever asked. The
        visible cost: a plate crushed by whatever else shared its column, most
        recently in the blank-pairing editor, where a status line **below** it
        wrapping to a second line took the plate from 210px to 168px on a window
        whose own size never changed.
        """
        return True

    def heightForWidth(self, w: int) -> int:
        margins = self.layout().contentsMargins() if self.layout() else None
        inset = (margins.left() + margins.right()) if margins else 0
        return self._grid.heightForWidth(max(1, w - inset)) + self._chrome_height()

    def resizeEvent(self, ev) -> None:
        """Hold the floor at the aspect-locked height for the current width.

        A box layout treats ``heightForWidth`` as a hint rather than a floor, so
        forwarding it is necessary but not sufficient: the layout will still take
        the plate's height to give to a sibling that grew. A plate is the surface
        the user works on, and a sentence growing underneath it is not a reason
        to make it smaller.

        Clamped to ``maximumHeight`` so a capped plate cannot ask for more than
        its role allows, which would leave Qt reconciling a minimum above a
        maximum.

        **Not while the floor is being applied.** ``setMinimumHeight`` relayouts
        synchronously, and inside a resizable ``QScrollArea`` (the rail's) a
        taller plate brings in the vertical scroll bar, which narrows the plate,
        which lowers the floor, which takes the scroll bar away again. There are
        widths at which neither state is stable — the plate needs the bar
        without it and fits without it with it — and the re-entry never ended:
        the stack overflowed and the process died (a rail 254 px wide and 240 px
        tall, and the Review window when the label size moved to 12 px). A
        resize that arrives while the floor is being set is the consequence of
        that floor, not a new width to answer, so it is left alone; the plate
        then keeps the floor of the width it was offered, a few pixels taller
        than the narrower width needs, and the next real resize recomputes it.
        ``tests/test_plate_floor_settles_in_a_scroll_area.py`` holds it.
        """
        super().resizeEvent(ev)
        if self._applying_floor:
            return
        floor = self.heightForWidth(self.width())
        ceiling = self.maximumHeight()
        if ceiling:
            floor = min(floor, ceiling)
        # Only when it moves: setMinimumHeight relayouts, and a relayout that
        # resizes us re-enters here.
        if floor != self.minimumHeight():
            self._applying_floor = True
            try:
                self.setMinimumHeight(floor)
            finally:
                self._applying_floor = False

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._applying_floor = False   # see resizeEvent
        self.setObjectName("WellPlateSelector")
        self.setAttribute(Qt.WA_StyledBackground, True)

        m = theme.Spacing.sm
        root = QVBoxLayout(self)
        root.setContentsMargins(m, m, m, m)
        root.setSpacing(theme.Spacing.sm)

        self._grid = _PlateGrid(self)
        form_registry.declare_drag_owner(self)   # as its grid does (``setReportOnly``)
        self._grid.selectionChanged.connect(self._on_grid_changed)
        self._grid.selectionDragFinished.connect(self.selectionDragFinished)
        self._grid.rowHeaderActivated.connect(self.rowHeaderActivated)
        self._grid.columnHeaderActivated.connect(self.columnHeaderActivated)
        self._grid.wellActivated.connect(self.wellActivated)
        self._grid.wellDropped.connect(self.wellDropped)
        self._grid.cornerToggled.connect(self.cornerToggled)
        self._grid.pathChanged.connect(self.pathChanged)
        self._grid.wellPaintPressed.connect(self.wellPaintPressed)
        self._grid.wellPaintDragged.connect(self.wellPaintDragged)
        self._grid.paintDragFinished.connect(self.paintDragFinished)
        root.addWidget(self._grid, 1)

        # One line at any width (``widgets.overflow_row``): stacked one under another on a phone they took three lines.
        from widgets.overflow_row import OverflowRow
        self._actions_host = OverflowRow(self)
        self._btn_all = QPushButton("All 96")
        self._btn_all.setToolTip("Select all loaded wells")
        self._btn_invert = QPushButton("Invert")
        self._btn_invert.setToolTip("Invert the current selection")
        self._btn_clear = QPushButton("Clear")
        # Quiet: clearing a selection loses nothing that cannot be selected again (ui/buttons.py's kinds).
        self._btn_clear.setProperty("variant", "quiet")
        self._btn_clear.setToolTip("Clear the selection")
        for b in (self._btn_all, self._btn_invert, self._btn_clear):
            b.setCursor(Qt.PointingHandCursor)
            self._actions_host.add(b)
        root.addWidget(self._actions_host)

        self._btn_all.clicked.connect(self.selectAll)
        self._btn_invert.clicked.connect(self.invertSelection)
        self._btn_clear.clicked.connect(self.clearSelection)


    # ── selection API (enabled-aware) ────────────────────────────────────
    def selectAll(self) -> None:
        self._grid.set_all(True)

    def clearSelection(self) -> None:
        self._grid.set_all(False)

    def invertSelection(self) -> None:
        self._grid.invert()

    def selectedWellIds(self) -> list[str]:
        return self._grid.selected_ids()

    def setSelectedWellIds(self, ids) -> None:
        self._grid.set_ids(ids)

    def _get_selected(self) -> list:
        return self._grid.selected_ids()

    def _set_selected(self, ids) -> None:
        self._grid.set_ids(ids)

    selectedWells = Property(list, _get_selected, _set_selected)

    # ── decoration API ───────────────────────────────────────────────────
    def setEnabledWells(self, ids) -> None:
        """Set the full set of usable wells (``None`` ⇒ all 96 enabled)."""
        self._grid.set_enabled_wells(ids)

    def setWellEnabled(self, well_id, enabled: bool = True) -> None:
        self._grid.set_well_enabled(well_id, enabled)

    def setWellColors(self, mapping) -> None:
        """``{well_id: color|None}`` — explicit per-well fill overrides."""
        self._grid.set_well_colors(mapping)

    def setWellColor(self, well_id, color) -> None:
        self._grid.set_well_color(well_id, color)

    def setWellFraction(self, well_id, fraction) -> None:
        """Degree of completion for one well (0..1), or ``None`` for no dial."""
        self._grid.set_well_fraction(well_id, fraction)

    def clearWellFractions(self) -> None:
        self._grid.clear_well_fractions()

    def cellRect(self, row: int, col: int) -> QRectF:
        """The rect of well ``(row, col)`` **in this widget's own coordinates**.

        Public because a companion view drawn beside a plate has to share its
        scale exactly, and deriving it from the widget's width fails: the grid
        reserves room for the row and column headers first, so the same width
        gives a different cell size. Translated out of the inner grid child, so
        a sibling widget of the same width and alignment can use the x values
        directly.
        """
        rect = self._grid._cell_rect(int(row), int(col))
        return rect.translated(self._grid.x(), self._grid.y())

    def setWellRing(self, well_id, on: bool = True) -> None:
        """Ring one well in accent, on top of whatever it already shows."""
        self._grid.set_well_ring(well_id, on)

    def setWellRings(self, ids) -> None:
        self._grid.set_well_rings(ids)

    def clearWellRings(self) -> None:
        self._grid.clear_well_rings()

    # ── ordered-path model ───────────────────────────────────────────────
    def setSelectionModel(self, model: str) -> None:
        """``"set"`` (default), ``"path"`` or ``"paint"`` — see ``_PlateGrid``.

        An unrecognised name is rejected loudly rather than silently leaving
        the plate in ``"set"``: a host that asked for an ordered route and
        quietly got an unordered selection would look like it worked.
        """
        self._grid.set_selection_model(model)

    def selectionModel(self) -> str:
        return self._grid.selection_model()

    def pathWellIds(self) -> list[str]:
        return self._grid.path_ids()

    def setPathWellIds(self, ids, *, emit: bool = False) -> bool:
        return self._grid.set_path_ids(ids, emit=emit)

    def clearWellColors(self) -> None:
        self._grid.clear_well_colors()

    def setWellState(self, well_id, state: str) -> None:
        self._grid.set_well_state(well_id, state)

    def setWellMarker(self, well_id, glyph, ink: str | None = None) -> None:
        """Overlay a glyph (e.g. a status icon) on a well; ``None`` clears it.
        *ink* gives the glyph its own colour (see ``set_well_marker``)."""
        self._grid.set_well_marker(well_id, glyph, ink)

    def clearWellMarkers(self) -> None:
        self._grid.clear_well_markers()

    def setSelectionRim(self, on: bool) -> None:
        """See ``_PlateGrid.set_selection_rim``."""
        self._grid.set_selection_rim(on)

    def selectionRim(self) -> bool:
        return self._grid.selection_rim()

    def setColoredWellsLit(self, on: bool) -> None:
        """Paint wells that have an explicit colour override in the raised/lit
        style (instead of the dim recessed tint) — for status maps where the
        colour is the signal, not a faint membership hint."""
        self._grid.set_colored_wells_lit(on)

    # ── interaction config ───────────────────────────────────────────────
    def setSelectionMode(self, mode: str) -> None:
        """``"select"`` (widget owns the selection) or ``"passive"`` (clicks /
        headers only emit signals)."""
        self._grid.set_mode(mode)

    def selectionMode(self) -> str:
        return self._grid.mode()

    def isSelecting(self) -> bool:
        """True between the press and the release of a select gesture (a click or a drag).

        ``selectionChanged`` fires for every well a drag enters, each from its
        own mouse event; a host that redraws on it would redraw once per well.
        While this is true the gesture is still going, and
        ``selectionDragFinished`` will follow it exactly once.
        """
        return bool(self._grid._drag_active)

    def setDragSelectEnabled(self, on: bool) -> None:
        self._grid.set_drag_select_enabled(on)

    def setDragMode(self, mode: str) -> None:
        """``"paint"`` (default — toggle each cell crossed) or ``"rect"``
        (rubber-band: drag a rectangle; enclosed enabled cells are added, or
        removed if the press cell was already selected)."""
        self._grid.set_drag_mode(mode)

    def dragMode(self) -> str:
        return self._grid.drag_mode()

    def setLocked(self, on: bool) -> None:
        """Refuse every press, on the wells and on All / Invert / Clear, while the wells stay at full strength.

        For a picker that becomes its run's progress display. ``setEnabled(False)`` alone also lays a veil over the
        grid, which says "not active here" and hides the dials the run is drawing. A locked plate selects nothing, so
        in phone layout a drag that starts on it scrolls the page.
        """
        self._grid.set_locked(on)
        self.setEnabled(not on)
        owns = not on and not self._grid.is_report_only()
        for widget in (self, self._grid):
            form_registry.declare_drag_owner(widget, owns)

    def setReportOnly(self, on: bool) -> None:
        """See ``_PlateGrid.set_report_only``."""
        self._grid.set_report_only(on)
        form_registry.declare_drag_owner(self, not self._grid.is_report_only())

    def isReportOnly(self) -> bool:
        """True for a read-out plate (``setReportOnly``): a press on it selects
        nothing, so a drag across it has no work to do there."""
        return self._grid.is_report_only()

    def setRowColumnSelectable(self, on: bool) -> None:
        self._grid.set_row_column_selectable(on)

    def setSingleSelectionMode(self, on: bool) -> None:
        self._grid.set_single_selection_mode(on)

    def setWellTooltipProvider(self, provider) -> None:
        self._grid.set_tooltip_provider(provider)

    def setDragMime(self, mime: str | None) -> None:
        """Make wells drag *sources*: a press+drag exports the well id under
        *mime* (and clicks stop toggling selection). Pass ``None`` to disable."""
        self._grid.set_drag_mime(mime)

    def setAcceptDropMime(self, mime: str | None) -> None:
        """Accept drops carrying *mime*; emit ``wellDropped(well_id, payload)``
        on drop. Pass ``None`` to disable."""
        self._grid.set_accept_drop_mime(mime)

    def setActionsVisible(self, visible: bool) -> None:
        """Show/hide the built-in All / Invert / Clear button row (a host with
        its own action buttons can hide it)."""
        self._actions_host.setVisible(bool(visible))

    # ── internals ────────────────────────────────────────────────────────
    def _on_grid_changed(self) -> None:
        self.selectionChanged.emit(self._grid.selected_ids())



# ── standalone visual test ──────────────────────────────────────────────────
if __name__ == "__main__":
    from PySide6.QtWidgets import (
        QApplication, QCheckBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget as _QW,
    )

    app = QApplication.instance() or QApplication(_sys.argv)
    app.setStyleSheet(theme.qss())

    root = _QW()
    root.setWindowTitle("WellPlateSelector — demo")
    pad = theme.Spacing.lg
    lay = QVBoxLayout(root)
    lay.setContentsMargins(pad, pad, pad, pad)
    lay.setSpacing(theme.Spacing.md)

    title = QLabel("WellPlateSelector")
    title.setProperty("textRole", "pageTitle")
    lay.addWidget(title)

    plate = WellPlateSelector()
    # Only some wells "have data".
    enabled = [f"{r}{c:02d}" for r in "ABCDEF" for c in range(1, 11)]
    plate.setEnabledWells(enabled)
    plate.setSelectedWellIds(["A01", "A02", "B01", "C03", "C04", "D06"])
    # Tag a couple of wells with explicit colours (e.g. replicate-set membership).
    plate.setWellColors({"E07": theme.Colors.trace[3], "E08": theme.Colors.trace[3],
                         "F09": theme.Colors.trace[1]})
    plate.setWellState("F10", "muted:" + theme.Colors.trace[1])
    plate.setWellTooltipProvider(lambda wid: f"Well {wid} — example tooltip")
    lay.addWidget(plate, 1)

    opts = QHBoxLayout()
    drag_cb = QCheckBox("drag-select")
    drag_cb.setChecked(True)
    drag_cb.toggled.connect(plate.setDragSelectEnabled)
    single_cb = QCheckBox("single-select")
    single_cb.toggled.connect(plate.setSingleSelectionMode)
    rc_cb = QCheckBox("row/col selectable")
    rc_cb.setChecked(True)
    rc_cb.toggled.connect(plate.setRowColumnSelectable)
    rect_cb = QCheckBox("rubber-band drag (rect)")
    rect_cb.toggled.connect(lambda on: plate.setDragMode("rect" if on else "paint"))
    opts.addWidget(drag_cb)
    opts.addWidget(single_cb)
    opts.addWidget(rc_cb)
    opts.addWidget(rect_cb)
    opts.addStretch(1)
    lay.addLayout(opts)

    echo = QLabel()
    echo.setProperty("textRole", "label")
    echo.setWordWrap(True)

    def _show(ids):
        echo.setText(f"{len(ids)} selected: {', '.join(ids) if ids else '(none)'}")

    plate.selectionChanged.connect(_show)
    plate.selectionDragFinished.connect(lambda: echo.setText(echo.text() + "  [drag finished]"))
    plate.rowHeaderActivated.connect(lambda r: echo.setText(f"row header → {r}"))
    plate.columnHeaderActivated.connect(lambda c: echo.setText(f"column header → {c}"))
    _show(plate.selectedWellIds())
    lay.addWidget(echo)

    root.resize(640, 520)
    root.show()
    _sys.exit(app.exec())


def qss() -> str:
    c, r = theme.Colors, theme.Radii
    return f"""
    #WellPlateSelector {{
        background-color: {c.card};
        border: 1px solid {c.border_subtle};
        border-radius: {r.md}px;
    }}
    #PlateGrid {{ background: transparent; }}
    """
