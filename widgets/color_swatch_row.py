"""ColorSwatchRow — a curated row of tappable colour swatches.

You pick from a small constrained set. The selected swatch gets a 2-px accent
ring drawn outside its fill. A free-form colour is picked on the colour page
(``widgets.colour_page``), which holds one of these rows over its custom picker.

``colorPicked(QColor)`` fires when a swatch is pressed.

API
---
* ``ColorSwatchRow(colors=None, parent=None)``
* ``setColors(iterable)`` / ``colors()``
* ``currentColor()`` / ``setCurrentColor(c)`` / ``currentIndex()`` / ``setCurrentIndex(i)``
* ``colorPicked(QColor)``
"""

from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ui import theme


class ColorSwatchRow(QWidget):
    colorPicked = Signal(QColor)

    def __init__(self, colors=None, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ColorSwatchRow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self._colors = [QColor(c) for c in (colors or theme.Colors.trace) if QColor(c).isValid()]
        self._current = QColor(self._colors[0]) if self._colors else QColor()
        self._hover = -1            # index into self._colors

    # ── API ──────────────────────────────────────────────────────────────
    def setColors(self, colors) -> None:
        self._colors = [QColor(c) for c in colors if QColor(c).isValid()]
        if not self._color_present(self._current) and self._colors:
            self._current = QColor(self._colors[0])
        self.updateGeometry()
        self.update()

    def colors(self) -> list[QColor]:
        return list(self._colors)

    def currentColor(self) -> QColor:
        return QColor(self._current)

    def setCurrentColor(self, color) -> None:
        c = QColor(color)
        if c.isValid() and c.rgb() != self._current.rgb():
            self._current = c
            self.update()

    def currentIndex(self) -> int:
        for i, c in enumerate(self._colors):
            if c.rgb() == self._current.rgb():
                return i
        return -1

    def setCurrentIndex(self, index: int) -> None:
        if 0 <= index < len(self._colors):
            self.setCurrentColor(self._colors[index])

    def _color_present(self, c: QColor) -> bool:
        return any(swatch.rgb() == c.rgb() for swatch in self._colors)

    # ── geometry ─────────────────────────────────────────────────────────
    def _swatch(self) -> int:
        return max(16, round(self.fontMetrics().height() * 1.25))

    def _gap(self) -> int:
        return theme.Spacing.sm

    def _ring(self) -> int:
        return max(2, round(self._swatch() * 0.12))

    def _tile_rects(self) -> list[QRectF]:
        s, g, r = self._swatch(), self._gap(), self._ring()
        y = (self.height() - s) / 2.0
        return [QRectF(float(r + i * (s + g)), y, s, s) for i in range(len(self._colors))]

    def sizeHint(self) -> QSize:
        s, r = self._swatch(), self._ring()
        rects = self._tile_rects()
        w = (rects[-1].right() + r) if rects else (2 * r)
        return QSize(round(w), s + 2 * r)

    minimumSizeHint = sizeHint

    # ── input ────────────────────────────────────────────────────────────
    def _index_at(self, x: float, y: float) -> int:
        g = self._gap()
        for i, rect in enumerate(self._tile_rects()):
            if rect.adjusted(-g / 2, 0, g / 2, 0).contains(x, y):
                return i
        return -1

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.LeftButton:
            return
        i = self._index_at(event.position().x(), event.position().y())
        if i < 0:
            return
        c = QColor(self._colors[i])
        self._current = c
        self.update()
        self.colorPicked.emit(QColor(c))

    def mouseMoveEvent(self, event) -> None:
        i = self._index_at(event.position().x(), event.position().y())
        if i != self._hover:
            self._hover = i
            self.update()

    def leaveEvent(self, _event) -> None:
        if self._hover != -1:
            self._hover = -1
            self.update()

    def paintEvent(self, _event) -> None:
        c = theme.Colors
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        radius = theme.Radii.xs
        rects = self._tile_rects()
        for i, (colour, rect) in enumerate(zip(self._colors, rects)):
            p.setPen(QPen(QColor(c.hairline), 1.0))
            p.setBrush(QColor(colour))
            p.drawRoundedRect(rect, radius, radius)
            if colour.rgb() == self._current.rgb():
                p.setBrush(Qt.NoBrush)
                ring = self._ring()
                p.setPen(QPen(QColor(c.accent), ring))
                p.drawRoundedRect(rect.adjusted(-ring, -ring, ring, ring),
                                  radius + ring, radius + ring)
            elif i == self._hover:
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(c.border_strong), max(1.0, self._ring() * 0.7)))
                p.drawRoundedRect(rect.adjusted(-1.5, -1.5, 1.5, 1.5),
                                  radius + 1.5, radius + 1.5)
        p.end()


# ── standalone visual test ──────────────────────────────────────────────────
if __name__ == "__main__":
    from PySide6.QtWidgets import QApplication, QFormLayout, QLabel, QVBoxLayout, QWidget as _QW

    app = QApplication.instance() or QApplication(_sys.argv)
    app.setStyleSheet(theme.qss())

    root = _QW()
    root.setWindowTitle("ColorSwatchRow — demo")
    pad = theme.Spacing.lg
    lay = QVBoxLayout(root)
    lay.setContentsMargins(pad, pad, pad, pad)
    lay.setSpacing(theme.Spacing.md)

    title = QLabel("ColorSwatchRow")
    title.setProperty("textRole", "pageTitle")
    lay.addWidget(title)

    form = QFormLayout()
    form.setSpacing(theme.Spacing.md)
    traces = ColorSwatchRow()
    form.addRow("Trace color:", traces)
    lay.addLayout(form)

    echo = QLabel("(pick a swatch)")
    echo.setProperty("textRole", "label")
    lay.addWidget(echo)
    traces.colorPicked.connect(lambda c: echo.setText(f"trace → {c.name()}"))
    lay.addStretch(1)

    root.resize(420, 220)
    root.show()
    _sys.exit(app.exec())
