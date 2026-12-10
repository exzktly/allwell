"""A status chip: a small neutral pill that names a state, with a dot of the state's colour.

The design language's chips report a state in a word and a dot — *Idle*, *Running*, *Done*, *2 alerts* — on a
neutral pill. Colour follows meaning (ARCHITECTURE.md §8, *Seven rules* rule 3) and is never the only signal, which is why the word is always
there:

- ``neutral`` — the secondary ink: idle, not checked, a plain count.
- ``running`` — the accent: in progress. Never amber; amber means something needs attention.
- ``done`` — green.
- ``attention`` — amber.
- ``failure`` — red.
- ``settled`` — the disabled ink: a state that was news a moment ago and is now only a record (the track editor's
  saved chip settles to it a moment after a save, so a green dot does not stay lit for an edit made an hour ago).

The pill is painted here rather than by the style sheet: Qt draws a style-sheet ``border-radius`` larger than half the
widget's height as a square corner, so ``Radii.pill`` gave square chips. :meth:`StatusChip.radius` is the pill radius
clamped to half the chip's height, which draws its two ends round at any height.

A chip that only reports is not pressable; the colours are written by :func:`qss`, which the application
stylesheet includes (``ui.theme.qss``), keyed on the ``tone`` property, so nothing here caches a token.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from ui import theme

TONES = ("neutral", "running", "done", "attention", "failure", "settled")
#: The dot's diameter.
DOT = 8


class StatusChip(QWidget):
    """A pill: an optional dot in the tone's colour, and the state in words."""

    def __init__(self, text: str = "", parent: QWidget | None = None, *, tone: str = "neutral",
                 dot: bool = True) -> None:
        super().__init__(parent)
        self.setProperty("statusChip", True)
        # The pill is painted by :meth:`paintEvent`, with its radius clamped (module docstring); the sheet gives this class a
        # transparent background, so the square ``Radii.pill`` rule other chip-like widgets carry is not drawn under it.
        lay = QHBoxLayout(self)
        half = theme.Spacing.xs // 2
        lay.setContentsMargins(theme.Spacing.sm, half, theme.Spacing.sm, half)
        lay.setSpacing(theme.Spacing.xs)
        self._dot = QLabel(self)
        self._dot.setProperty("statusDot", True)
        self._dot.setFixedSize(DOT, DOT)
        self._dot.setVisible(dot)
        self._label = QLabel(text, self)
        lay.addWidget(self._dot, 0, Qt.AlignVCenter)
        lay.addWidget(self._label, 0, Qt.AlignVCenter)
        self._tone = ""
        self.setTone(tone)

    def radius(self) -> float:
        """The pill's corner radius: ``Radii.pill`` clamped to half the chip's height."""
        return min(float(theme.Radii.pill), self.height() / 2.0)

    def paintEvent(self, _event) -> None:  # noqa: N802 — Qt naming
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(theme.Colors.control))
        radius = self.radius()
        painter.drawRoundedRect(QRectF(self.rect()), radius, radius)
        painter.end()

    def setText(self, text: str) -> None:  # noqa: N802 — Qt naming
        self._label.setText(text)

    def text(self) -> str:
        return self._label.text()

    def tone(self) -> str:
        return self._tone

    def setTone(self, tone: str) -> None:  # noqa: N802 — Qt naming
        if tone not in TONES:
            raise ValueError(f"{tone!r} is not a tone; the tones are {TONES}")
        self._tone = tone
        for w in (self, self._dot):
            w.setProperty("tone", tone)
            w.style().unpolish(w)
            w.style().polish(w)
        self.update()


def qss(c, t, r) -> str:
    """The chip's rules, from the token classes *c* (``Colors``), *t* (``Typography``) and *r* (``Radii``).
    Included by ``ui.theme.qss``."""
    ink = {"neutral": c.text_secondary, "running": c.accent, "done": c.success, "attention": c.warn,
           "failure": c.danger, "settled": c.text_disabled}
    rules = [f"""
QWidget[statusChip="true"] {{
    background-color: {c.control}; border-radius: {r.pill}px;
}}
StatusChip[statusChip="true"] {{ background-color: transparent; }}
QWidget[statusChip="true"] QLabel {{ background: transparent; color: {c.text_primary}; font-size: {t.small_size}px; }}
QLabel[statusDot="true"] {{ border-radius: {DOT // 2}px; }}
"""]
    for tone, colour in ink.items():
        rules.append(f'QLabel[statusDot="true"][tone="{tone}"] {{ background-color: {colour}; }}\n')
    return "".join(rules)
