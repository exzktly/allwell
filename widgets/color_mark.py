"""ColorMark — a dot, a swatch, a chip or a word painted in a colour that comes from the data.

A well's, a group's or a channel's colour is not a design token: it is chosen by the user or computed from the
plate, so no rule of the application sheet can name it. Setting it as a style sheet on each widget
(``lbl.setStyleSheet(f"background:{color}")``) made every such widget a sheet of its own, parsed and polished one
at a time and invisible to the theme. ColorMark paints the colour instead: no style sheet, the colour held as a
value that :meth:`color` reads back.

Shapes:

* ``"dot"`` — a filled circle, *size* across (with *text*, a glyph centred in it);
* ``"swatch"`` — a filled square with the small corner radius;
* ``"chip"`` — a filled rounded rectangle around *text*, padded like a tag;
* ``"text"`` — *text* alone, drawn in the colour (a name written in its group's colour).

The ink of any text defaults to the one that reads on the fill (``ink_on``, the plate's measured rule); for ``"text"``
it is the colour itself. Size follows the font unless *size* is given.

No All-Well coupling — a plain reusable widget.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QPushButton, QSizePolicy, QWidget

from ui import theme
from widgets import touch_glyph

SHAPES = ("dot", "swatch", "chip", "text")


def ink_on(fill: QColor) -> QColor:
    """The ink that reads on *fill*: the plate's own measured rule (``well_plate_selector.marker_ink``)."""
    from widgets.well_plate_selector import marker_ink

    return QColor(marker_ink(fill.name()))


class ColorMark(QWidget):
    """A shape (or a word) painted in *color*."""

    def __init__(self, color="", parent: QWidget | None = None, *, shape: str = "dot", size: int | None = None,
                 text: str = "", ink=None, bold: bool = False, point_size: float | None = None,
                 outline: bool = False, edged: bool = False) -> None:
        super().__init__(parent)
        if shape not in SHAPES:
            raise ValueError(f"shape must be one of {SHAPES}, not {shape!r}")
        self.setObjectName("ColorMark")
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._shape = shape
        self._size = int(size) if size else None
        self._color = QColor(color) if color else QColor(theme.Colors.text_secondary)
        self._text = text
        self._ink = QColor(ink) if ink else None
        #: Drawn as an empty shape edged in the strong border token rather than filled: a key for something the
        #: plate leaves uncoloured, or a glyph that is a different channel from the fills beside it.
        self._outline = bool(outline)
        #: A hairline in the subtle border token round the fill, for a swatch that must read on any background.
        self._edged = bool(edged)
        #: A ramp painted left to right instead of one colour (a colour map's swatch); empty for a flat fill.
        self._ramp: list[QColor] = []
        #: The face asked for (``bold`` / ``point_size``), kept and painted with rather than set on the widget: the
        #: application sheet's ``* { font-size }`` replaces a widget's own font when it is polished, so a set font
        #: was a size asked for and never drawn (#1385 review row D6: a 12 px glyph drew at 13, and at 22 px in a
        #: 16 px dot under a larger UI scale).
        self._glyph_font: QFont | None = None
        if bold or point_size:
            font = QFont(self.font())
            font.setBold(bool(bold))
            if point_size:
                font.setPixelSize(max(1, round(point_size)))
            self._glyph_font = font

    # ── API ──────────────────────────────────────────────────────────────
    def color(self) -> QColor:
        return QColor(self._color)

    def setColor(self, color) -> None:  # noqa: N802 — Qt naming
        self._color = QColor(color)
        self._ramp = []
        self.update()

    def ramp(self) -> list[QColor]:
        return [QColor(c) for c in self._ramp]

    def setRamp(self, colors) -> None:  # noqa: N802 — Qt naming
        """Paint *colors* as a left-to-right ramp (two or more), or the first of them flat (one)."""
        colors = [QColor(c) for c in colors]
        if len(colors) < 2:
            self.setColor(colors[0] if colors else theme.Colors.text_secondary)
            return
        self._ramp = colors
        self._color = colors[0]
        self.update()

    def text(self) -> str:
        return self._text

    def setText(self, text: str) -> None:  # noqa: N802 — Qt naming
        if text != self._text:
            self._text = text
            self.updateGeometry()
            self.update()

    def isOutline(self) -> bool:  # noqa: N802 — Qt naming
        return self._outline

    def ink(self) -> QColor:
        """The colour the text is drawn in."""
        if self._outline:
            return QColor(self._ink) if self._ink is not None else QColor(theme.Colors.text_primary)
        if self._shape == "text":
            return QColor(self._color)
        return QColor(self._ink) if self._ink is not None else ink_on(self._color)

    def setInk(self, ink) -> None:  # noqa: N802 — Qt naming
        self._ink = QColor(ink) if ink else None
        self.update()

    def shape(self) -> str:
        return self._shape

    # ── geometry ─────────────────────────────────────────────────────────
    def glyphFont(self) -> QFont:  # noqa: N802 — Qt naming
        """The font the text is drawn in: the one asked for, else the widget's."""
        return QFont(self._glyph_font) if self._glyph_font is not None else self.font()

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        fm = QFontMetrics(self.glyphFont())
        if self._shape in ("chip", "text"):
            pad = theme.Spacing.xs if self._shape == "chip" else 0
            return QSize(fm.horizontalAdvance(self._text) + 2 * pad, fm.height() + (2 if self._shape == "chip" else 0))
        d = self._size or max(theme.Spacing.sm, round(fm.height() * 0.7))
        return QSize(d, d)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        return self.sizeHint()

    # ── painting ─────────────────────────────────────────────────────────
    def paintEvent(self, _event) -> None:  # noqa: N802 — Qt naming
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect())
        if self._shape != "text":
            if self._outline:
                p.setPen(QPen(QColor(theme.Colors.border_strong), theme.Metrics.hairline))
                p.setBrush(Qt.NoBrush)
                half = theme.Metrics.hairline / 2
                rect = rect.adjusted(half, half, -half, -half)
            else:
                p.setPen(QPen(QColor(theme.Colors.border_subtle), theme.Metrics.hairline) if self._edged else Qt.NoPen)
                if self._ramp:
                    grad = QLinearGradient(rect.topLeft(), rect.topRight())
                    for i, c in enumerate(self._ramp):
                        grad.setColorAt(i / (len(self._ramp) - 1), c)
                    p.setBrush(grad)
                else:
                    p.setBrush(self._color)
            if self._shape == "dot":
                d = min(rect.width(), rect.height())
                circle = QRectF(0, 0, d, d)
                circle.moveCenter(rect.center())
                p.drawEllipse(circle)
            else:
                radius = theme.Radii.xs if self._shape == "swatch" else min(rect.height() / 2, theme.Radii.sm)
                p.drawRoundedRect(rect, radius, radius)
        if self._text:
            p.setFont(self.glyphFont())
            p.setPen(self.ink())
            align = Qt.AlignCenter if self._shape != "text" else (Qt.AlignLeft | Qt.AlignVCenter)
            p.drawText(rect, align, self._text)
        p.end()


class ColorButton(QPushButton):
    """A button that *is* a colour — a channel's or a selection's swatch that opens its picker — painted rather
    than styled: its fill is the data colour, its edge the strong border token, round (``round=True``) or with the
    small corner radius. Pressable and focusable like any button; :meth:`color` reads the fill back."""

    #: The colour a person picked for it (:meth:`pick`): what ``bindingAdapter`` watches.
    colorPicked = Signal(object)

    def __init__(self, color="", parent: QWidget | None = None, *, round: bool = False,  # noqa: A002
                 size: QSize | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ColorButton")
        touch_glyph.mark(self)
        self._color = QColor(color) if color else QColor(theme.Colors.text_secondary)
        self._round = bool(round)
        if size is not None:
            self.setFixedSize(size)

    def color(self) -> QColor:
        return QColor(self._color)

    def setColor(self, color) -> None:  # noqa: N802 — Qt naming
        self._color = QColor(color)
        self.update()

    def pick(self, color) -> None:
        """A person chose *color* (in whatever picker the button opens): show it and say so."""
        self.setColor(color)
        self.colorPicked.emit(QColor(color))

    def bindingAdapter(self):  # Qt naming
        """``(getter, setter, change_signal)`` for ``ui.controls.build.adopt``: the value is the colour as ``#rrggbb``,
        changed by :meth:`pick`. The button's own press opens its picker, which the page wires. A bare widget."""
        return (lambda: self._color.name(), self.setColor, self.colorPicked)

    def paintEvent(self, _event) -> None:  # noqa: N802 — Qt naming
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        edge = QColor(theme.Colors.accent if (self.hasFocus() or self.isDown()) else theme.Colors.border_strong)
        p.setPen(QPen(edge, theme.Metrics.hairline))
        p.setBrush(self._color if self.isEnabled() else QColor(theme.Colors.control))
        half = theme.Metrics.hairline / 2
        rect = QRectF(self.rect()).adjusted(half, half, -half, -half)
        if self._round:
            p.drawEllipse(rect)
        else:
            p.drawRoundedRect(rect, theme.Radii.xs, theme.Radii.xs)
        p.end()
