"""The one way to set a range: a minimum, a maximum, Auto and Reset.

A display range — the brightness window an image is drawn in — was set three
ways: two ``LUT ▾`` panels with their own pair of fields, and a floating
popover whose button appeared in four places. :class:`RangePage` is the one
component, shown as a page:

* **min** and **max** fields. A range applies when either is edited and both
  are numbers with the maximum above the minimum; anything else is left as
  typed and applies nothing, so a half-typed number never moves the picture.
* **Auto** clears both: the caller's own scale takes over. Both fields empty
  is Auto too.
* **Reset** puts back the range the page was opened with — the way out of an
  edit that went wrong, without having to remember the numbers.
* A **range slider** under the fields, once the caller says what the data spans
  (:meth:`setExtent`): dragging a handle writes the fields as it goes and applies
  the range once, on release, as typing does. Until then it is hidden — a page
  whose caller has no extent to give is the fields alone (design tracker P3).

:attr:`changed` carries ``(low, high)``, or ``(None, None)`` for Auto.

Qt-only, no All-Well knowledge.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from ui import theme
from widgets.range_slider import RangeSlider


def parse_number(text: str) -> float | None:
    """The number *text* reads as, or ``None`` when it is not one."""
    try:
        return float(str(text).strip())
    except ValueError:
        return None


def format_number(value) -> str:
    return "" if value is None else f"{float(value):g}"


class RangePage(QWidget):
    """min · max · Auto · Reset."""

    #: ``(low, high)`` when a valid range was entered, ``(None, None)`` for Auto.
    changed = Signal(object, object)

    def __init__(self, parent: QWidget | None = None, *, auto_tip: str = "", partial: bool = False) -> None:
        """*partial*: a range with one bound left open applies too, for a user of the page that takes one bound alone
        (the other falls back to what it falls back to): :attr:`changed` then carries ``None`` for the open side, and the
        bound value is :meth:`bounds` in place of :meth:`range`."""
        super().__init__(parent)
        self._partial = bool(partial)
        self._opened_with: tuple[float | None, float | None] = (None, None)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(theme.Spacing.sm)
        self.caption = QLabel("", self)
        self.caption.setProperty("textRole", "help")
        self.caption.setWordWrap(True)
        self.caption.hide()
        outer.addWidget(self.caption)
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        self.low_edit = QLineEdit(self)
        self.high_edit = QLineEdit(self)
        for edit in (self.low_edit, self.high_edit):
            edit.setPlaceholderText("auto")
            edit.editingFinished.connect(self._commit)
        form.addRow("Minimum", self.low_edit)
        form.addRow("Maximum", self.high_edit)
        outer.addLayout(form)
        self.slider = RangeSlider(self)
        self.slider.setToolTip("Drag either end to set the range")
        self.slider.rangeChanged.connect(lambda low, high: self._show(low, high, slider=False))
        self.slider.rangeCommitted.connect(self._dropped)
        self.slider.hide()
        outer.addWidget(self.slider)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.Spacing.sm)
        self.auto_button = QPushButton("Auto", self)
        self.reset_button = QPushButton("Reset", self)
        if auto_tip:
            self.auto_button.setToolTip(auto_tip)
        self.reset_button.setToolTip("Back to the range this page opened with.")
        for button in (self.auto_button, self.reset_button):
            button.setProperty("variant", "default")
            row.addWidget(button, 1)
        self.auto_button.clicked.connect(lambda _=False: self.setAuto())
        self.reset_button.clicked.connect(lambda _=False: self.reset())
        outer.addLayout(row)

    # ── API ──────────────────────────────────────────────────────────────
    def setCaption(self, text: str) -> None:
        """A line above the fields: which channel, in what units."""
        self.caption.setText(str(text or ""))
        self.caption.setVisible(bool(text))

    def setRange(self, low, high) -> None:
        """Show *low* and *high* (``None`` for Auto) and remember them as what
        Reset returns to. Emits nothing: filling a page is not an edit."""
        self._opened_with = (low, high)
        self._show(low, high)

    def range(self) -> tuple[float | None, float | None]:
        """The range the fields hold, or ``(None, None)`` when they hold none."""
        low, high = parse_number(self.low_edit.text()), parse_number(self.high_edit.text())
        if low is not None and high is not None and high > low:
            return low, high
        return None, None

    def bounds(self) -> tuple[float | None, float | None]:
        """Each field read alone: the number it holds, or ``None`` for blank, "auto" or text that is not one."""
        return parse_number(self.low_edit.text()), parse_number(self.high_edit.text())

    def summary(self) -> str:
        """``"auto"`` or ``"120–3400"``, for the row that opens the page."""
        low, high = self.range()
        return "auto" if low is None else f"{format_number(low)}–{format_number(high)}"

    def setExtent(self, low, high) -> None:
        """What the data spans, for the slider's track; ``None`` hides the slider."""
        self.slider.setExtent(low, high)
        self.slider.setVisible(self.slider.extent() is not None)
        self._place_handles()

    def setAuto(self) -> None:
        self._show(None, None)
        self.changed.emit(None, None)

    def reset(self) -> None:
        low, high = self._opened_with
        self._show(low, high)
        self.changed.emit(low, high)

    # ── binding (``ui.controls.build.adopt``) ────────────────────────────────
    def bindingAdapter(self):  # Qt naming
        """``(getter, setter, change_signal)``: the value is ``(low, high)``, ``(None, None)`` for Auto; setting it shows
        the range without making it what Reset returns to (that is :meth:`setRange`'s, once, when the page opens) and
        leaves alone a number being typed and not yet committed. A bare widget: it knows nothing of the app."""
        return (self.bounds if self._partial else self.range), self._bind_show, self.changed

    def _bind_show(self, value) -> None:
        if self.low_edit.isModified() or self.high_edit.isModified():
            return                                      # a half-typed number is not the state's to overwrite
        low, high = value if value is not None else (None, None)
        self._show(low, high)

    # ── internals ────────────────────────────────────────────────────────
    def _show(self, low, high, *, slider: bool = True) -> None:
        self.low_edit.setText(format_number(low))
        self.high_edit.setText(format_number(high))
        if slider:
            self._place_handles()

    def _place_handles(self) -> None:
        """The handles on the fields' range, or across the whole extent for Auto or an open bound."""
        extent = self.slider.extent()
        if extent is None:
            return
        low, high = self.bounds()
        self.slider.setValues(extent[0] if low is None else low, extent[1] if high is None else high)

    def _dropped(self, low: float, high: float) -> None:
        """A handle let go: the dragged range applies, as a typed one does."""
        self._show(low, high, slider=False)
        if high > low:
            self.low_edit.setModified(False)
            self.high_edit.setModified(False)
            self.changed.emit(low, high)

    def _commit(self) -> None:
        self.low_edit.setModified(False)                # what was typed is the page's now
        self.high_edit.setModified(False)
        if not self.low_edit.text().strip() and not self.high_edit.text().strip():
            self.changed.emit(None, None)
            return
        low, high = self.range()
        if low is not None:
            self.changed.emit(low, high)
        elif self._partial:
            low, high = self.bounds()
            if low is not None or high is not None:
                self.changed.emit(low, high)                # one bound given: the other is the caller's to fill
