"""The brightness row under an inspector viewer's picture: :class:`BrightnessRow`.

A sentence, a two-handled slider, the *min* and *max* boxes and *Auto*. The cell viewer and the track viewer each have
one. The row holds **no rule about which window applies**: its viewer tells it the sentence, the data's extent and the
range in force, and the row says what the person did. The one thing it decides is what a range is: two finite numbers,
the maximum above the minimum. Anything else typed puts the range in force back in the boxes and on the slider.

**Only typing counts.** Leaving a box nobody typed in says nothing. A box not typed in stands for the end of the range in
force *at that moment*, asked of the viewer (``now``), never for its own rounded or out-of-date text. Where the viewer
has no range yet (a track still being read), what was typed waits for it. A new minimum above the old maximum waits while
the other box, untouched, has the keyboard: it is judged once a value is typed there or the keyboard leaves both.

The boxes are built by the one control builder; the row keeps no page state, so they are never bound.
"""

from __future__ import annotations

import math
from collections.abc import Callable

from PySide6.QtCore import QEvent, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QVBoxLayout, QWidget

from ui import buttons, theme
from ui.controls import spec as control
from ui.controls.build import build_control
from widgets.flow_layout import FlowLayout
from widgets.range_slider import RangeSlider

_PLACE = control.card("Viewer brightness")
_LOW = control.ControlSpec(id="brightness_row.low", bind="viewer.low", kind=control.TEXT, label="Display minimum",
                           place=_PLACE)
_HIGH = control.ControlSpec(id="brightness_row.high", bind="viewer.high", kind=control.TEXT, label="Display maximum",
                            place=_PLACE)


def _is_range(lo: float, hi: float) -> bool:
    return math.isfinite(lo) and math.isfinite(hi) and hi > lo


class BrightnessRow(QWidget):
    """One viewer's brightness: the sentence, the slider, the two boxes and *Auto*, in the order Tab takes them."""

    #: A handle is moving: the range it stands for, for a live redraw.
    dragged = Signal(float, float)
    #: A range was typed, or a handle let go.
    committed = Signal(float, float)
    #: What was typed or let go is no range; the slider and the boxes show the one in force again.
    refused = Signal()
    #: *Auto* was pressed.
    auto = Signal()

    def __init__(self, parent: QWidget | None, *, decimals: int, slider_tip: str, auto_tip: str,
                 now: Callable[[], tuple[float, float] | None] | None = None) -> None:
        """*now()* answers the range in force when asked, ``None`` while there is none to give; without it the range
        last shown is in force."""
        super().__init__(parent)
        self._decimals = decimals
        self._now = now or (lambda: self._in_force)
        self._in_force: tuple[float, float] | None = None
        self._waiting = False                    # what was typed waits for the viewer to have a range
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)

        self.note = QLabel("", self)
        self.note.setProperty("textRole", "help")
        self.note.setWordWrap(True)
        # A sentence may name a file: a word with no spaces must not hold the viewer wide.
        policy = self.note.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Ignored)
        self.note.setSizePolicy(policy)
        column.addWidget(self.note)

        self.slider = RangeSlider(self)
        self.slider.setToolTip(slider_tip)
        self.slider.rangeChanged.connect(self._on_slid)
        self.slider.rangeCommitted.connect(self._on_let_go)
        column.addWidget(self.slider)

        # The two limits and Auto are a flow: where one line cannot hold them, Auto moves to a second one.
        host = QWidget(self)
        flow = FlowLayout(host, 0, theme.Spacing.sm, theme.Spacing.xs)
        self.low = self._box(host, flow, "min", _LOW)
        self.high = self._box(host, flow, "max", _HIGH)
        self.auto_button = buttons.default("Auto", host)
        self.auto_button.setToolTip(auto_tip)
        self.auto_button.clicked.connect(self._on_auto)
        flow.addWidget(self.auto_button)
        column.addWidget(host)

    def narrowest(self) -> int:
        """The least width that lays the controls out in two lines at most: *min* on one, *max* and *Auto* on the other."""
        low, high = self.low.parentWidget().sizeHint().width(), self.high.parentWidget().sizeHint().width()
        with_auto = high + theme.Spacing.sm + self.auto_button.sizeHint().width()
        return max(low, with_auto) + 1        # the flow wraps what reaches its last pixel

    def set_controls_first(self, on: bool) -> None:
        """The sentence under the controls (*on*), for a column beside the picture where they must be in sight, or over
        them."""
        column = self.layout()
        column.removeWidget(self.note)
        column.insertWidget(column.count() if on else 0, self.note)

    def _box(self, host: QWidget, flow: FlowLayout, caption: str, spec) -> QLineEdit:
        """A caption and its box, kept on one line by the flow."""
        pair = QWidget(host)
        row = QHBoxLayout(pair)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel(caption, pair))
        edit, _adapter = build_control(spec, pair)
        theme.hold_desk_ceiling(edit, theme.Metrics.num_field_w)
        edit.editingFinished.connect(self._on_typed)
        edit.installEventFilter(self)            # Qt says nothing when an untouched box is left (:meth:`eventFilter`)
        row.addWidget(edit)
        flow.addWidget(pair)
        return edit

    # ── what the viewer says ────────────────────────────────────────────────

    def say(self, text: str) -> None:
        self.note.setText(text)

    def sentence(self) -> str:
        return self.note.text()

    def set_extent(self, extent: tuple[float, float] | None) -> None:
        """The span of the data the slider's track covers; ``None`` greys the slider."""
        self.slider.setExtent(*(extent or (None, None)))

    def show_range(self, window: tuple[float, float] | None, *, keep_typing: bool = False) -> None:
        """*window* is the range in force: put it on the slider and in the boxes, but with *keep_typing* leave the box
        that has the keyboard alone. ``None``: there is none, and the boxes are left as they are."""
        self._in_force = None if window is None else (window[0], window[1])
        if window is None:
            return
        self._set_enabled(True)
        self.slider.setValues(*window)
        self._fill(keep_typing)
        if self._waiting and self._now() is not None:
            QTimer.singleShot(0, self, self._on_typed)        # not from inside the viewer's own redraw

    def forget(self) -> None:
        """What was typed and not yet taken no longer counts: it was typed against another picture, or overtaken."""
        self._waiting = False
        for edit in (self.low, self.high):
            edit.setModified(False)

    def clear(self, sentence: str) -> None:
        """Nothing to read or set: *sentence*, empty boxes, and the controls greyed."""
        self.say(sentence)
        self._in_force = None
        self.forget()
        self.low.clear()
        self.high.clear()
        self.set_extent(None)
        self._set_enabled(False)

    def _set_enabled(self, on: bool) -> None:
        for widget in (self.low, self.high, self.auto_button):
            widget.setEnabled(on)

    def _fill(self, keep_typing: bool = False) -> None:
        values = ("", "") if self._in_force is None else tuple(f"{v:.{self._decimals}f}" for v in self._in_force)
        for edit, text in zip((self.low, self.high), values):
            if not (keep_typing and edit.hasFocus() or self._waiting and edit.isModified()):
                edit.setText(text)

    # ── what the person does ────────────────────────────────────────────────

    def _on_typed(self) -> None:
        boxes = (self.low, self.high)
        if not any(edit.isModified() for edit in boxes):
            return
        typed = []
        for edit in boxes:
            try:
                typed.append(float(edit.text()) if edit.isModified() else None)
            except ValueError:
                typed.append(math.nan)
        if not all(v is None or math.isfinite(v) for v in typed):
            self._refuse()
            return
        now = self._now() if None in typed else None
        if None in typed and now is None:
            self._waiting = True
            return
        lo, hi = (now[end] if v is None else v for end, v in enumerate(typed))
        if _is_range(lo, hi):
            self.forget()
            self._in_force = (lo, hi)
            self.committed.emit(lo, hi)
        elif not any(self._holds(edit) and not edit.isModified() for edit in boxes):
            self._refuse()

    def _refuse(self) -> None:
        """No range: the slider and the boxes show the one in force again."""
        self.forget()
        self._in_force = self._now()
        if self._in_force is not None:
            self.slider.setValues(*self._in_force)
        self._fill()
        self.refused.emit()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 — Qt naming
        if event.type() == QEvent.FocusOut:
            QTimer.singleShot(0, self, self._on_left)
        return False

    def _holds(self, edit: QLineEdit) -> bool:
        """Whether *edit* has the keyboard in its window: a menu or another window taking it for a while changes nothing."""
        return self.window().focusWidget() is edit

    def _on_left(self) -> None:
        if not (self._holds(self.low) or self._holds(self.high)):
            self._on_typed()

    def _on_auto(self) -> None:
        self.forget()
        self.auto.emit()

    def _on_slid(self, lo: float, hi: float) -> None:
        self.forget()
        if _is_range(lo, hi):
            self.dragged.emit(lo, hi)

    def _on_let_go(self, lo: float, hi: float) -> None:
        if _is_range(lo, hi):
            self.forget()
            self._in_force = (lo, hi)
            self.committed.emit(lo, hi)
        else:
            self._refuse()
