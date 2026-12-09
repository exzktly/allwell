"""RangeSlider — a two-handled slider for a display range (a low and a high limit).

An image's brightness is a window on its data: everything at or below the low
limit is black, everything at or above the high one is full brightness. Typing
the two numbers is precise and gives no sense of where the window sits in the
data; dragging two handles along the data's extent does, which is how napari's
contrast limits and IN Carta's heat-map range are set. This widget is the drag
half. The sites keep their number fields beside it for exact entry, so a value
can be dragged roughly and then typed exactly.

The widget knows nothing of images. It holds floats:

* ``setExtent(lo, hi)`` — what the track spans, normally the data's min and max.
  With no extent (``None``) the widget is disabled: there is nothing to drag
  along.
* ``setValues(lo, hi)`` — where the handles sit. A value outside the extent is
  drawn pinned to the track's end, and is not changed by being drawn there.
* A dragged value snaps to ``step()``, the largest power of ten at most a 200th
  of the extent (1 over 0–1000, 0.01 over 0–2), so a drag writes ``250`` rather
  than ``246.479`` into the field beside it.
* ``rangeChanged(lo, hi)`` is emitted while a handle moves (pointer or keys),
  ``rangeCommitted(lo, hi)`` once when it is let go, so a site may redraw live
  and save once.

Painted like ``StyledSlider``: the groove in ``border_subtle``, the window
between the handles in ``accent``, round handles with a focus halo.
"""

from __future__ import annotations

import math as _math
import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ui import theme
from widgets._support import with_alpha

#: Room beyond the handle's diameter that the cross axis keeps, so the handle is not clipped.
_HANDLE_CLEARANCE = 6
#: One arrow-key press moves the focused handle this share of the extent (PageUp/PageDown ten times as far).
_KEY_STEP = 0.01


class RangeSlider(QWidget):
    rangeChanged = Signal(float, float)
    rangeCommitted = Signal(float, float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("RangeSlider")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumHeight(self._handle_d() + _HANDLE_CLEARANCE)
        self._extent: tuple[float, float] | None = None
        self._lo = 0.0
        self._hi = 1.0
        self._active = 1          # the handle the keys move: 0 low, 1 high
        self._dragging: int | None = None
        self.setEnabled(False)

    # ── public API ──────────────────────────────────────────────────────
    def extent(self) -> tuple[float, float] | None:
        return self._extent

    def setExtent(self, lo: float | None, hi: float | None) -> None:
        """The span the track covers; ``None`` (or an empty span) disables the widget."""
        if lo is None or hi is None or not hi > lo:
            self._extent = None
            self.setEnabled(False)
        else:
            self._extent = (float(lo), float(hi))
            self.setEnabled(True)
        self.update()

    def values(self) -> tuple[float, float]:
        return self._lo, self._hi

    def setValues(self, lo: float, hi: float) -> None:
        """Place the handles. Emits nothing: this is the site telling the widget, not the user moving it."""
        self._lo, self._hi = float(min(lo, hi)), float(max(lo, hi))
        self.update()

    # ── metrics (font relative → DPI aware), matching StyledSlider ──────
    def _groove_h(self) -> int:
        return max(4, round(self.fontMetrics().height() * 0.28))

    def _handle_d(self) -> int:
        return max(14, round(self.fontMetrics().height() * 1.05))

    def sizeHint(self) -> QSize:
        return QSize(160, self._handle_d() + _HANDLE_CLEARANCE)

    def minimumSizeHint(self) -> QSize:
        hd = self._handle_d()
        return QSize(hd * 4, hd + _HANDLE_CLEARANCE)

    # ── value <-> pixel mapping ─────────────────────────────────────────
    def _track(self) -> tuple[float, float]:
        m = self._handle_d() / 2.0 + 1.0
        return m, max(m + 1.0, self.width() - m)

    def _x_of(self, value: float) -> float:
        lo, hi = self._track()
        if self._extent is None:
            return lo
        e0, e1 = self._extent
        frac = min(1.0, max(0.0, (value - e0) / (e1 - e0)))
        return lo + frac * (hi - lo)

    def step(self) -> float:
        """What a dragged value snaps to: the largest power of ten at most a 200th of the extent."""
        e0, e1 = self._extent or (0.0, 1.0)
        return 10.0 ** _math.floor(_math.log10((e1 - e0) / 200.0))

    def _value_of(self, x: float) -> float:
        lo, hi = self._track()
        e0, e1 = self._extent or (0.0, 1.0)
        frac = min(1.0, max(0.0, (x - lo) / (hi - lo)))
        step = self.step()
        snapped = round((e0 + frac * (e1 - e0)) / step) * step
        return min(e1, max(e0, round(snapped, 12)))

    # ── moving a handle ─────────────────────────────────────────────────
    def _move(self, handle: int, value: float) -> None:
        """Set one handle, never past the other, and say so."""
        if handle == 0:
            self._lo = min(value, self._hi)
        else:
            self._hi = max(value, self._lo)
        self.update()
        self.rangeChanged.emit(self._lo, self._hi)

    def _nearest(self, x: float) -> int:
        d_lo, d_hi = abs(x - self._x_of(self._lo)), abs(x - self._x_of(self._hi))
        if d_lo == d_hi:                           # handles stacked: the side of the press decides
            return 0 if x < self._x_of(self._lo) else 1
        return 0 if d_lo < d_hi else 1

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.LeftButton or self._extent is None:
            return super().mousePressEvent(event)
        x = event.position().x()
        self._dragging = self._active = self._nearest(x)
        self._move(self._dragging, self._value_of(x))
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._dragging is None:
            return super().mouseMoveEvent(event)
        self._move(self._dragging, self._value_of(event.position().x()))
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging is None:
            return super().mouseReleaseEvent(event)
        self._dragging = None
        self.rangeCommitted.emit(self._lo, self._hi)
        event.accept()

    def keyPressEvent(self, event) -> None:
        if self._extent is None:
            return super().keyPressEvent(event)
        key = event.key()
        span = self._extent[1] - self._extent[0]
        if key == Qt.Key_Tab and not event.modifiers() and self._active == 0:
            self._active = 1                        # Tab steps from the low handle to the high one, then on
            self.update()
            event.accept()
            return
        if key == Qt.Key_Backtab and self._active == 1:
            self._active = 0
            self.update()
            event.accept()
            return
        steps = {Qt.Key_Left: -1, Qt.Key_Down: -1, Qt.Key_Right: 1, Qt.Key_Up: 1,
                 Qt.Key_PageDown: -10, Qt.Key_PageUp: 10}
        if key not in steps:
            return super().keyPressEvent(event)
        current = self._lo if self._active == 0 else self._hi
        target = min(self._extent[1], max(self._extent[0], current + steps[key] * _KEY_STEP * span))
        self._move(self._active, target)
        self.rangeCommitted.emit(self._lo, self._hi)
        event.accept()

    def focusNextPrevChild(self, forward: bool) -> bool:
        # Let Tab reach keyPressEvent while it still has a handle to step to.
        if self.hasFocus() and ((forward and self._active == 0) or (not forward and self._active == 1)):
            return False
        return super().focusNextPrevChild(forward)

    # ── painting ────────────────────────────────────────────────────────
    def paintEvent(self, event) -> None:
        c = theme.Colors
        enabled = self.isEnabled()
        gh, hd = self._groove_h(), self._handle_d()
        lo, hi = self._track()
        cy = self.height() / 2.0
        x_lo, x_hi = (self._x_of(self._lo), self._x_of(self._hi)) if self._extent else (lo, hi)

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c.border_subtle))
        p.drawRoundedRect(QRectF(lo, cy - gh / 2.0, hi - lo, gh), gh / 2.0, gh / 2.0)
        if enabled and x_hi - x_lo > 0.5:
            p.setBrush(QColor(c.accent))
            p.drawRoundedRect(QRectF(x_lo, cy - gh / 2.0, x_hi - x_lo, gh), gh / 2.0, gh / 2.0)
        if enabled:
            for index, x in enumerate((x_lo, x_hi)):
                rect = QRectF(x - hd / 2.0, cy - hd / 2.0, hd, hd)
                p.setBrush(QColor(c.control))
                p.setPen(QPen(QColor(c.rail), 2.0))
                p.drawEllipse(rect)
                if self.hasFocus() and index == self._active:
                    grow = max(2.0, hd * 0.2)
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(with_alpha(c.accent, 0.45), max(1.0, hd * 0.16)))
                    p.drawEllipse(rect.adjusted(-grow, -grow, grow, grow))
        p.end()
