"""ToggleSwitch — an animated on/off switch that is a drop-in for QCheckBox.

Subclasses ``QCheckBox`` (so ``isChecked()`` / ``setChecked()`` /
``toggled(bool)`` / ``stateChanged(int)`` / keyboard handling all behave exactly
like a checkbox) but suppresses the native indicator and paints a sliding switch
— plus the optional text label — itself. Clicking anywhere on the widget
toggles it.

Sizes derive from the widget font, so it scales with DPI / font scaling.
Colours come from ``theme`` tokens.

A switch is drawn one of two ways. By default the track comes first and its text
after it, the way a checkbox reads. A *trailing* switch (``trailing=True``) is an
inspector row's: its text is the row's caption on the left, cut short with an
ellipsis when the row is narrow, and the track sits at the right edge of a widget
that fills the row, so the whole row takes the press (the design language:
"a switch in an inspector row").
"""

from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from PySide6.QtCore import (
    Property, QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt,
)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QCheckBox, QSizePolicy, QWidget

from ui import theme
from widgets._support import lerp_color, with_alpha


class ToggleSwitch(QCheckBox):
    """A sliding boolean toggle. ``toggled(bool)`` semantics match ``QCheckBox``."""

    def __init__(self, text: str = "", parent: QWidget | None = None,
                 *, checked: bool = False, trailing: bool = False) -> None:
        super().__init__(text, parent)
        self.setObjectName("ToggleSwitch")
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self._trailing = False
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setTrailing(trailing)
        # The stock indicator and spacing are neutralised by this module's rules in the application sheet (``qss``);
        # everything is custom-painted.
        self.setChecked(bool(checked))
        self._pos = 1.0 if self.isChecked() else 0.0

        self._anim = QPropertyAnimation(self, b"knobPosition", self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.InOutCubic)
        self.toggled.connect(self._on_toggled)

    def setTrailing(self, trailing: bool) -> None:  # noqa: N802 - Qt naming
        """Draw the text on the left and the track at the right edge, filling the row's width (an inspector row's
        switch), or — ``False`` — the track first and the text after it, at the switch's own width."""
        self._trailing = bool(trailing)
        self.setSizePolicy(QSizePolicy.Expanding if self._trailing else QSizePolicy.Fixed, QSizePolicy.Fixed)
        if self._trailing and not self.toolTip():
            self.setToolTip(self.text())
        self.updateGeometry()
        self.update()

    def isTrailing(self) -> bool:  # noqa: N802 - Qt naming
        return self._trailing

    def trackRect(self) -> QRectF:  # noqa: N802 - Qt naming
        """Where the track is drawn, in the switch's own coordinates."""
        tw, th = self._track_w(), self._track_h()
        x0 = float(self.width() - self._pad() - tw) if self._trailing else float(self._pad())
        return QRectF(x0, (self.height() - th) / 2.0, tw, th)

    # ── animated property ────────────────────────────────────────────────
    def _get_knob_position(self) -> float:
        return self._pos

    def _set_knob_position(self, value: float) -> None:
        self._pos = float(value)
        self.update()

    knobPosition = Property(float, _get_knob_position, _set_knob_position)

    def checkStateSet(self) -> None:  # noqa: N802 - Qt's virtual
        """Qt calls this on every ``setChecked``. With the signals blocked no ``toggled`` follows to slide the knob,
        so put it where the state is now; otherwise the switch paints the opposite of its state (#1385 review row F1: a
        controller syncing a switch to a state changed elsewhere blocks its signals to do it)."""
        super().checkStateSet()
        if self.signalsBlocked() and hasattr(self, "_anim"):
            self._anim.stop()
            self._set_knob_position(1.0 if self.isChecked() else 0.0)

    def _on_toggled(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def bindingAdapter(self):
        """``(getter, setter, change_signal)`` for binding-driven panels — the
        bound value is the boolean checked state."""
        return (self.isChecked, lambda v: self.setChecked(bool(v)), self.toggled)

    # ── geometry (font-relative → DPI aware) ─────────────────────────────
    def _track_h(self) -> int:
        return max(16, self.fontMetrics().height())

    def _track_w(self) -> int:
        return round(self._track_h() * 1.85)

    def _text_gap(self) -> int:
        return theme.Spacing.sm if self.text() else 0

    def _pad(self) -> int:
        # leave room so the focus ring isn't clipped
        return max(2, round(self._track_h() * 0.16))

    def sizeHint(self) -> QSize:
        th = self._track_h()
        pad = self._pad()
        w = pad + self._track_w() + self._text_gap()
        if self.text():
            w += self.fontMetrics().horizontalAdvance(self.text())
        w += pad
        h = max(th, self.fontMetrics().height()) + 2 * pad
        return QSize(w, h)

    def minimumSizeHint(self) -> QSize:
        if not (self._trailing and self.text()):
            return self.sizeHint()
        # A trailing switch's text gives way (it is cut short with an ellipsis), so a long caption never holds its
        # row wider than the row has room for.
        full = self.sizeHint()
        text = self.fontMetrics().horizontalAdvance(self.text())
        least = self.fontMetrics().horizontalAdvance(self.text()[:3] + "…")
        return QSize(full.width() - text + min(text, least), full.height())

    # ── input ────────────────────────────────────────────────────────────
    def hitButton(self, pos) -> bool:
        # Toggle when clicking anywhere on the widget, not just the (zero-size)
        # indicator / label rect.
        return self.rect().contains(pos)

    # ── painting ─────────────────────────────────────────────────────────
    def paintEvent(self, _event) -> None:
        c = theme.Colors
        track_rect = self.trackRect()
        tw, th = self._track_w(), self._track_h()
        x0, y0 = track_rect.x(), track_rect.y()
        radius = th / 2.0

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        enabled = self.isEnabled()
        off_fill = QColor(c.card if not enabled else c.control)
        # On is *selected*, not *the action*: the selected fill with an accent edge. An accent fill is the page's
        # one primary button (design rules 3 and 4), and three accent switches beside Generate gave it rivals.
        on_fill = QColor(c.card if not enabled else c.selected)
        track_fill = lerp_color(off_fill, on_fill, self._pos)
        track_border = lerp_color(
            QColor(c.field_edge), QColor(c.accent if enabled else c.border_strong), self._pos
        )

        p.setPen(QPen(track_border, 1.0))
        p.setBrush(track_fill)
        p.drawRoundedRect(track_rect, radius, radius)

        margin = max(1.5, th * 0.14)
        knob_d = th - 2.0 * margin
        knob_x = x0 + margin + (tw - 2.0 * margin - knob_d) * self._pos
        knob_y = y0 + margin
        if not enabled:
            knob_color = QColor(c.text_disabled)
        else:
            knob_color = lerp_color(QColor(c.text_secondary), QColor(c.selected_fg), self._pos)
        p.setPen(Qt.NoPen)
        p.setBrush(knob_color)
        p.drawEllipse(QRectF(knob_x, knob_y, knob_d, knob_d))

        if enabled and self.hasFocus():
            grow = max(1.0, th * 0.13)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(with_alpha(c.accent, 0.5), max(1.0, grow * 0.8)))
            p.drawRoundedRect(
                track_rect.adjusted(-grow, -grow, grow, grow),
                radius + grow, radius + grow,
            )

        if self.text():
            p.setPen(QColor(c.text_primary if enabled else c.text_disabled))
            p.setFont(self.font())
            if self._trailing:
                tx = 0.0                    # the caption starts where the row's other captions do
                room = max(0.0, x0 - self._text_gap() - tx)
            else:
                tx = x0 + tw + self._text_gap()
                room = max(0.0, self.width() - tx)
            shown = self.fontMetrics().elidedText(self.text(), Qt.ElideRight, int(room))
            p.drawText(QRectF(tx, 0.0, room, float(self.height())), int(Qt.AlignVCenter | Qt.AlignLeft), shown)
        p.end()


# ── standalone visual test ──────────────────────────────────────────────────
if __name__ == "__main__":
    from PySide6.QtWidgets import (
        QApplication, QFormLayout, QLabel, QVBoxLayout, QWidget as _QW,
    )

    app = QApplication.instance() or QApplication(_sys.argv)
    app.setStyleSheet(theme.qss())

    root = _QW()
    root.setWindowTitle("ToggleSwitch — demo")
    outer = QVBoxLayout(root)
    outer.setContentsMargins(theme.Spacing.lg, theme.Spacing.lg,
                             theme.Spacing.lg, theme.Spacing.lg)
    title = QLabel("ToggleSwitch")
    title.setProperty("textRole", "pageTitle")
    outer.addWidget(title)

    form = QFormLayout()
    form.setSpacing(theme.Spacing.md)
    on = ToggleSwitch(checked=True)
    off = ToggleSwitch()
    labelled = ToggleSwitch("Show grid", checked=True)
    disabled_on = ToggleSwitch(checked=True)
    disabled_on.setEnabled(False)
    disabled_off = ToggleSwitch()
    disabled_off.setEnabled(False)
    form.addRow("On by default:", on)
    form.addRow("Off by default:", off)
    form.addRow("With label:", labelled)
    form.addRow("Disabled (on):", disabled_on)
    form.addRow("Disabled (off):", disabled_off)
    outer.addLayout(form)

    echo = QLabel("toggled → (interact above)")
    echo.setProperty("textRole", "label")
    outer.addWidget(echo)
    on.toggled.connect(lambda v: echo.setText(f"'On by default' toggled → {v}"))
    off.toggled.connect(lambda v: echo.setText(f"'Off by default' toggled → {v}"))
    labelled.toggled.connect(lambda v: echo.setText(f"'Show grid' toggled → {v}"))
    outer.addStretch(1)

    root.resize(360, 320)
    root.show()
    _sys.exit(app.exec())


def qss() -> str:
    """The switch's rules, carried in the application sheet (``ui.component_qss.WIDGET_SHEETS``): the stock
    checkbox indicator and its spacing neutralised, since the switch paints itself. The border and margin are reset
    as well as the size — the app sheet styles every ``QCheckBox::indicator``, and a rule overrides only the
    properties it names, so a zero-size indicator alone still reserved a slot for one."""
    return ("QCheckBox#ToggleSwitch { spacing: 0px; background: transparent; }"
            "QCheckBox#ToggleSwitch::indicator { width: 0px; height: 0px; border: none; margin: 0px; }")
