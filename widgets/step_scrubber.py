"""StepScrubber — two step chevrons, a number readout and a slider: the parts of a "which one of N" bar.

Extracted from the Tracking editor's frame bar so that the Z bar (``review/core/z_bar_view.py``) is built from the same
parts. It knows nothing about frames, planes or the application: the caller says how many positions there are, which one
is shown and what the readout says, and hears ``stepRequested(±1)`` from the chevrons and ``positionChosen(index)`` from
the slider.

* **The ends clamp.** At position 0 the back chevron is disabled, at ``count - 1`` the forward one is, and a step that
  would leave the range is not emitted. Nothing wraps.
* **The readout does not move the slider.** Its minimum width is pinned to the widest text the bar can show
  (``set_position``'s ``widest``, digits drawn as the widest digit), so stepping from 9 to 10 leaves the slider where it was.
* **The wheel over the slider scrubs**, one step per notch, reading both delta axes (a trackpad's horizontal scroll and a
  Shift-swapped wheel deliver ``x``); :class:`WheelStepper` is the same reading, for a host that scrubs from another
  widget's wheel.
* **The slider's width is the caller's:** ``set_slider_max_width`` sets a ceiling (never a fixed width, which a phone's
  touch scaling would multiply and could not shrink). ``set_stacked(True)`` puts the slider on its own full-width row under
  the chevrons and the readout, which is what a phone held upright wants. Held sideways the bar is wide enough for the
  slider to keep the chevrons' row at the width the desk gives it (``theme.Metrics.form_column_w``), and a second row
  there costs the page the height a sideways phone has least of, so a stacked scrubber is one row again once it is
  wide enough, and two rows below that.

The chevrons are not squared here; squaring to a control height is the caller's choice.
"""

from __future__ import annotations

import re

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QGridLayout, QWidget

from ui import buttons, text_roles, theme
from widgets.styled_slider import StyledSlider

#: One wheel notch, in the eighths of a degree Qt reports.
WHEEL_NOTCH = 120

#: The Qt maximum a widget is given when it has no ceiling.
_NO_CEILING = 16777215



#: A text's advance comes back rounded down, so a label exactly that wide can clip its last pixel.
_ADVANCE_ROUNDING_PX = 1

class WheelStepper:
    """Turns wheel events into whole steps: +1 per notch forward, -1 per notch back.

    A mouse wheel delivers 120 per notch; a trackpad delivers many small deltas, so the remainder is carried until it
    adds up to a notch. Both axes are read: the vertical delta when there is one, otherwise the horizontal (Shift swaps
    a wheel's vertical delta into the horizontal one on some platforms, and a trackpad scrolls sideways).
    """

    def __init__(self) -> None:
        self._carry = 0

    def feed(self, event, *, qslider_sign: bool = False) -> int:
        """The whole steps *event* adds up to (0 when the delta has not reached a notch yet).

        With *qslider_sign* the sign follows ``QAbstractSlider``: a horizontal delta counts the other way (``-x``) and an
        inverted (natural-scrolling) event flips. Without it the vertical delta, else the horizontal, as delivered."""
        delta = event.angleDelta()
        if qslider_sign:
            d = delta.y() or -delta.x()
            if event.inverted():
                d = -d
        else:
            d = delta.y() or delta.x()
        if d == 0:
            return 0
        if self._carry and (self._carry > 0) != (d > 0):
            self._carry = 0                              # the wheel turned the other way: start again
        self._carry += d
        steps = int(self._carry / WHEEL_NOTCH)           # truncates toward zero
        self._carry -= steps * WHEEL_NOTCH
        return steps


class StepScrubber(QWidget):
    """See the module docstring."""

    stepRequested = Signal(int)
    positionChosen = Signal(int)

    def __init__(self, parent: QWidget | None = None, *, back_tip: str = "Previous", forward_tip: str = "Next",
                 wheel_steps: bool = True) -> None:
        super().__init__(parent)
        self._wheel_steps = bool(wheel_steps)
        self._count = 0
        self._index = -1
        self._stacked = False
        self._wheel = WheelStepper()
        self.back_button = buttons.icon_button("chevron-left", back_tip, self, on_click=lambda: self.step(-1))
        self.forward_button = buttons.icon_button("chevron-right", forward_tip, self, on_click=lambda: self.step(1))
        self.slider = StyledSlider(Qt.Horizontal, self)
        self.slider.setRange(0, 0)
        self.slider.valueChanged.connect(self.positionChosen)
        self.slider.installEventFilter(self)
        self.readout = text_roles.number("", self)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(theme.Spacing.sm)
        self._grid.setVerticalSpacing(theme.Spacing.xs)
        self._two_rows = False
        self._arrange()

    # ── layout ──────────────────────────────────────────────────────────────────────────────────────────────

    def _arrange(self) -> None:
        """One row (back, forward, readout, slider) or two (the slider under the others, across the whole width)."""
        grid = self._grid
        self._two_rows = self._stacked and not self._one_row_fits(self.width())
        for w in (self.back_button, self.forward_button, self.readout, self.slider):
            grid.removeWidget(w)
        for col in range(5):
            grid.setColumnStretch(col, 0)
        grid.addWidget(self.back_button, 0, 0)
        grid.addWidget(self.forward_button, 0, 1)
        grid.addWidget(self.readout, 0, 2)
        if self._two_rows:
            grid.addWidget(self.slider, 1, 0, 1, 5)
            grid.setColumnStretch(4, 1)
        else:
            grid.addWidget(self.slider, 0, 3)
            grid.setColumnStretch(3, 1)
        grid.setAlignment(self.readout, Qt.AlignVCenter)

    def _one_row_fits(self, width: int) -> bool:
        """Whether *width* holds the chevrons, the readout and a slider as wide as the desk's, side by side."""
        gap = self._grid.horizontalSpacing()
        used = (self.back_button.sizeHint().width() + self.forward_button.sizeHint().width()
                + self.readout.minimumWidth() + 3 * gap)
        return width >= used + theme.Metrics.form_column_w

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        self._rearrange_if_crossed(event.size().width())

    def _rearrange_if_crossed(self, width: int) -> None:
        """Arrange again when *width* is on the other side of what one row needs than the arrangement shows; the height the
        page asks for follows. Run on a resize and whenever what one row needs changes (the readout's width, the form)."""
        if self._stacked and self._two_rows == self._one_row_fits(width):
            self._arrange()

    def set_stacked(self, stacked: bool) -> None:
        """``True``: the slider on a row of its own under the chevrons and the readout, as wide as the scrubber."""
        stacked = bool(stacked)
        if stacked != self._stacked:
            self._stacked = stacked
            self._arrange()

    def set_slider_max_width(self, px: int | None) -> None:
        """A ceiling on the slider's width (``None``: none). The slider stretches up to it, and yields below it."""
        self.slider.setMaximumWidth(_NO_CEILING if px is None else int(px))

    # ── position ────────────────────────────────────────────────────────────────────────────────────────────

    def position(self) -> int:
        """The index shown (``-1`` when there is nothing to step through)."""
        return self._index

    def count(self) -> int:
        return self._count

    def set_position(self, index: int, count: int, text: str, *, widest: str | None = None) -> None:
        """Show position *index* (zero-based) of *count* with the readout *text*, without emitting.

        *widest* is the longest text the readout can take for this *count*; its width, with every digit drawn as the
        widest digit, is the readout's minimum width. Left out, it is *text* itself."""
        self._count, self._index = int(count), int(index)
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(count - 1, 0))
        self.slider.setValue(max(index, 0))
        self.slider.blockSignals(False)
        self.back_button.setEnabled(index > 0)
        self.forward_button.setEnabled(0 <= index < count - 1)
        self.readout.ensurePolished()
        pin = re.sub(r"\d", "8", widest if widest is not None else text)
        # Fixed, not only a minimum: the label's size hint adds its margins to the text's advance, so a label held
        # only at a minimum grew by a pixel for some numbers in some fonts (DejaVu Sans) and the slider beside it
        # moved. The width is the widest text's advance (or this text's, if wider still) plus those margins.
        metrics, margins = self.readout.fontMetrics(), self.readout.contentsMargins()
        frame = 2 * (self.readout.frameWidth() + self.readout.margin()) + margins.left() + margins.right()
        advance = max(metrics.horizontalAdvance(pin), metrics.horizontalAdvance(text))
        self.readout.setFixedWidth(advance + frame + _ADVANCE_ROUNDING_PX)
        self.readout.setText(text)
        self._rearrange_if_crossed(self.width())

    def set_slider_enabled(self, enabled: bool, reason: str = "") -> None:
        """Grey the slider alone (the chevrons keep their own state); *reason*, when greyed, is its tooltip."""
        self.slider.setEnabled(bool(enabled))
        self.slider.setToolTip("" if enabled else reason)

    def step(self, delta: int) -> None:
        """Ask for a step of *delta* from the position shown; nothing is emitted when it would leave ``0 .. count - 1``."""
        if self._count > 0 and 0 <= self._index + delta < self._count:
            self.stepRequested.emit(1 if delta > 0 else -1)

    # ── the wheel over the slider ───────────────────────────────────────────────────────────────────────────

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 — Qt naming
        if self._wheel_steps and watched is self.slider and event.type() == QEvent.Wheel:
            steps = self._wheel.feed(event, qslider_sign=True)
            for _ in range(abs(steps)):
                self.step(1 if steps > 0 else -1)
            event.accept()
            return True                                   # the slider's own three-lines-a-notch scroll is not wanted
        return False
