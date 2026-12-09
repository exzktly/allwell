"""StyledSlider — a fully custom-painted QSlider.

QSS sub-control styling of ``QSlider`` (groove / handle / sub-page) is
notoriously platform-flaky — depending on the active ``QStyle`` the handle can
fall back to the native look or get squished. So this subclass paints the groove
(:func:`groove_color`), the filled portion (token ``accent``) and a circular
handle (:func:`handle_color`) itself, with an accent halo on keyboard focus, and drives the value from
the pointer x-position so the hit area matches the painting.

Behaves like ``QSlider`` (same API / signals). Optimised for horizontal use;
vertical sliders fall back to the default rendering.
"""

from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QSlider

from ui import theme
from widgets._support import with_alpha


#: Room beyond the handle's diameter that the slider's cross axis keeps, so the handle is not clipped.
_HANDLE_CLEARANCE = 6


def handle_color(enabled: bool = True) -> str:
    """The handle's fill. The handle is the slider's value, so it is drawn in an ink rather than a surface: the
    secondary text ink reaches 7.4 : 1 on the canvas in every palette, where the control fill it once took measured
    1.37 : 1 in grey. Disabled, the disabled ink (4.6 : 1 and above), so a greyed-out slider still says its value."""
    return theme.Colors.text_secondary if enabled else theme.Colors.text_disabled


def groove_color(enabled: bool = True) -> str:
    """The groove's colour where the accent fill does not cover it: a field's edge, the palettes' one edge that is
    3 : 1 on the canvas and on a card (3.6 and 3.3 in blue), so the track the handle can move along is seen. The
    ``border_subtle`` it once took measured 1.03 : 1 in grey. Disabled, the hairline, quieter but still a track."""
    return theme.Colors.field_edge if enabled else theme.Colors.hairline


class StyledSlider(QSlider):
    def __init__(self, orientation: Qt.Orientation = Qt.Horizontal, parent=None) -> None:
        super().__init__(orientation, parent)
        self.setObjectName("StyledSlider")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        # Strip any inherited QSS sub-control rules; we paint everything.
        if orientation == Qt.Horizontal:
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self.setMinimumHeight(self._handle_d() + _HANDLE_CLEARANCE)
        else:
            self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
            self.setMinimumWidth(self._handle_d() + _HANDLE_CLEARANCE)

    def bindingAdapter(self):
        """``(getter, setter, change_signal)`` for binding-driven panels."""
        return (self.value, self.setValue, self.valueChanged)

    # ── metrics (font relative → DPI aware) ──────────────────────────────
    def _groove_h(self) -> int:
        return max(4, round(self.fontMetrics().height() * 0.28))

    def _handle_d(self) -> int:
        return max(14, round(self.fontMetrics().height() * 1.05))

    def _margin(self) -> float:
        return self._handle_d() / 2.0 + 1.0

    def sizeHint(self) -> QSize:
        hd = self._handle_d()
        if self.orientation() == Qt.Horizontal:
            return QSize(max(120, super().sizeHint().width()), hd + 6)
        return QSize(hd + 6, max(120, super().sizeHint().height()))

    def minimumSizeHint(self) -> QSize:
        hd = self._handle_d()
        if self.orientation() == Qt.Horizontal:
            return QSize(hd * 3, hd + 6)
        return QSize(hd + 6, hd * 3)

    # ── value <-> pixel mapping ──────────────────────────────────────────
    def _track_bounds(self) -> tuple[float, float]:
        m = self._margin()
        lo = m
        hi = max(m + 1.0, self.width() - m)
        return lo, hi

    def value_x(self, value: float) -> float:
        """The x, in the slider's own coordinates, of the handle's centre at *value*: where the handle is painted and where a
        press picks *value*. Linear in *value* and not clamped to the range, so a widget lining a time axis up with the slider
        can ask for the edges half a step outside it."""
        lo, hi = self._track_bounds()
        span = (self.maximum() - self.minimum()) or 1
        frac = (value - self.minimum()) / span
        if self.invertedAppearance():
            frac = 1.0 - frac
        return lo + frac * (hi - lo)

    def _value_from_x(self, x: float) -> int:
        lo, hi = self._track_bounds()
        frac = (x - lo) / (hi - lo) if hi > lo else 0.0
        frac = min(1.0, max(0.0, frac))
        if self.invertedAppearance():
            frac = 1.0 - frac
        return round(self.minimum() + frac * (self.maximum() - self.minimum()))

    # ── input ────────────────────────────────────────────────────────────
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self.orientation() == Qt.Horizontal:
            self.setSliderDown(True)
            self.setValue(self._value_from_x(event.position().x()))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (event.buttons() & Qt.LeftButton) and self.orientation() == Qt.Horizontal:
            self.setValue(self._value_from_x(event.position().x()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self.isSliderDown():
            self.setSliderDown(False)
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event) -> None:
        # Default QSlider wheel handling is fine; keep it.
        super().wheelEvent(event)

    # ── painting ─────────────────────────────────────────────────────────
    def paintEvent(self, event) -> None:
        if self.orientation() != Qt.Horizontal:
            return super().paintEvent(event)

        c = theme.Colors
        enabled = self.isEnabled()
        gh = self._groove_h()
        hd = self._handle_d()
        lo, hi = self._track_bounds()
        cy = self.height() / 2.0
        handle_cx = self.value_x(min(max(self.value(), self.minimum()), self.maximum()))

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)

        # groove (full extent; what the fill does not cover is the part past the handle)
        p.setBrush(QColor(groove_color(enabled)))
        p.drawRoundedRect(QRectF(lo, cy - gh / 2.0, hi - lo, gh), gh / 2.0, gh / 2.0)

        # filled portion up to the handle
        fill_w = handle_cx - lo
        if fill_w > 0.5:
            p.setBrush(QColor(c.accent if enabled else c.selected))
            p.drawRoundedRect(QRectF(lo, cy - gh / 2.0, fill_w, gh), gh / 2.0, gh / 2.0)

        # handle
        handle_rect = QRectF(handle_cx - hd / 2.0, cy - hd / 2.0, hd, hd)
        p.setBrush(QColor(handle_color(enabled)))
        p.setPen(QPen(QColor(c.rail if enabled else c.border_subtle), 2.0))
        p.drawEllipse(handle_rect)

        if enabled and self.hasFocus():
            grow = max(2.0, hd * 0.2)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(with_alpha(c.accent, 0.45), max(1.0, hd * 0.16)))
            p.drawEllipse(handle_rect.adjusted(-grow, -grow, grow, grow))
        p.end()


# ── standalone visual test ──────────────────────────────────────────────────
if __name__ == "__main__":
    from PySide6.QtWidgets import (
        QApplication, QFormLayout, QHBoxLayout, QLabel, QVBoxLayout,
        QWidget as _QW,
    )

    app = QApplication.instance() or QApplication(_sys.argv)
    app.setStyleSheet(theme.qss())

    root = _QW()
    root.setWindowTitle("StyledSlider — demo")
    pad = theme.Spacing.lg
    outer = QVBoxLayout(root)
    outer.setContentsMargins(pad, pad, pad, pad)
    outer.setSpacing(theme.Spacing.md)

    title = QLabel("StyledSlider")
    title.setProperty("textRole", "pageTitle")
    outer.addWidget(title)

    form = QFormLayout()
    form.setSpacing(theme.Spacing.md)

    s1 = StyledSlider()
    s1.setRange(0, 100)
    s1.setValue(40)
    s2 = StyledSlider()
    s2.setRange(0, 100)
    s2.setValue(72)
    s3 = StyledSlider()
    s3.setRange(0, 100)
    s3.setValue(20)
    s3.setEnabled(False)

    val_lbl = QLabel("40")
    val_lbl.setProperty("textRole", "number")
    row = QHBoxLayout()
    row.addWidget(s1, 1)
    row.addWidget(val_lbl)
    form.addRow("Threshold:", row)
    form.addRow("Opacity:", s2)
    form.addRow("Disabled:", s3)
    outer.addLayout(form)

    s1.valueChanged.connect(lambda v: val_lbl.setText(str(v)))
    outer.addStretch(1)

    root.resize(400, 240)
    root.show()
    _sys.exit(app.exec())
