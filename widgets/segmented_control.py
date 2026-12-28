"""SegmentedControl — a pill-style, mutually-exclusive button group.

A flat "track" containing 2+ checkable segments where exactly one is active.
Used for scope pickers (All / Plot 1 / Plot 2), per-plot view switchers
(Line / Bar / Scatter / …), error-band modes, etc.

API
---
* ``addSegment(text, icon=None, data=None) -> int`` — append a segment, returns
  its index.
* ``setCurrentIndex(i)`` / ``currentIndex()`` — programmatic selection.
* ``currentData()`` / ``segmentText(i)`` — convenience accessors.
* ``count()`` — number of segments.
* ``currentChanged(int)`` — emitted when the active segment changes.

Token-styled; segment height/padding derive from the font, so it scales with
DPI / font scaling.
"""

from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPainter
from PySide6.QtWidgets import (
    QButtonGroup, QHBoxLayout, QSizePolicy, QStyle, QStyleOptionToolButton,
    QToolButton, QWidget,
)

from ui import theme


def segment_text_color(seg) -> str:
    """The text tone a segment paints itself in, for its current state.

    ``_Segment.paintEvent`` suppresses the style's own text rendering so it can
    centre the icon + label itself, which also means the ``color:`` declarations
    in :meth:`SegmentedControl._build_qss` never reach the drawn text — Qt
    resolves a QSS pseudo-state colour into the painter it would have used, not
    into the widget palette a custom ``paintEvent`` can read. Reading the
    palette therefore returned one near-identical tone for every state, and a
    checked segment was indistinguishable from an unchecked one.

    The tones live here so the painter and the stylesheet cannot drift:
    ``_build_qss`` declares the same four, and
    ``tests/test_segmented_control_tones.py`` fails if they stop matching.
    """
    c = theme.Colors
    if not seg.isEnabled():
        return c.text_disabled
    if seg.isChecked() or seg.underMouse():
        return c.text_primary
    return c.text_secondary


class _Segment(QToolButton):
    def __init__(self, text: str, icon: QIcon | None, parent: QWidget | None) -> None:
        super().__init__(parent)
        self.setObjectName("Segment")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        if text:
            self.setText(text)
            # QToolButton's default style is icon-only, which ``paintEvent`` reads as "no text": a segment given text
            # and no icon drew a blank button wherever no style sheet set the style for it (the inspector's tabs).
            self.setToolButtonStyle(Qt.ToolButtonTextOnly)
        if icon is not None and not icon.isNull():
            self.setIcon(icon)
            self.setToolButtonStyle(
                Qt.ToolButtonTextBesideIcon if text else Qt.ToolButtonIconOnly
            )
            ih = max(12, round(self.fontMetrics().height() * 0.95))
            self.setIconSize(QSize(ih, ih))

    def minimumSizeHint(self):
        # Force the parent layout to reserve room for the full text + icon
        # so segments never truncate. fm.horizontalAdvance includes kerning;
        # add the icon + spacing + padding the paintEvent uses.
        fm = self.fontMetrics()
        tw = fm.horizontalAdvance(self.text()) if self.text() else 0
        iw = self.iconSize().width() if self.icon() is not None and not self.icon().isNull() else 0
        spacing = 6 if (iw and tw) else 0
        pad_h = 22   # 10 left + 10 right + 2 border slack (matches QSS padding 5x10).
        # Compact (a control band's row): QSS padding 2 px top and bottom, plus the border.
        group = self.parentWidget()
        pad_v = 6 if group is not None and bool(group.property("compact")) else 14
        return QSize(tw + iw + spacing + pad_h,
                     fm.height() + pad_v)

    def paintEvent(self, _ev):
        """Paint the panel via the platform style, then draw the icon + text
        group centred horizontally in the button's content rect.

        QToolButton with ``ToolButtonTextBesideIcon`` left-anchors its content
        across styles; ``text-align: center`` in QSS only affects QPushButton.
        Drawing the content manually is the most reliable cross-platform way
        to centre Review / Analyze labels in their Expanding segments.
        """
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QColor

        p = QPainter(self)
        try:
            opt = QStyleOptionToolButton()
            self.initStyleOption(opt)
            # Suppress the style's own icon + text rendering so we can place
            # them centred ourselves.
            opt.text = ""
            opt.icon = QIcon()
            self.style().drawComplexControl(QStyle.CC_ToolButton, opt, p, self)

            cr = self.rect()
            spacing = 6
            text = self.text()
            icon = self.icon()
            isize = self.iconSize()
            has_icon = icon is not None and not icon.isNull() and \
                self.toolButtonStyle() != Qt.ToolButtonTextOnly
            has_text = bool(text) and self.toolButtonStyle() != Qt.ToolButtonIconOnly

            fm = self.fontMetrics()
            tw = fm.horizontalAdvance(text) if has_text else 0
            iw = isize.width() if has_icon else 0
            total_w = iw + (spacing if has_icon and has_text else 0) + tw
            x = cr.left() + max(0, (cr.width() - total_w) // 2)
            y_centre = cr.center().y()

            if has_icon:
                ix = x
                iy = y_centre - isize.height() // 2
                mode = QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled
                if self.isChecked():
                    mode = QIcon.Mode.Selected
                icon.paint(p, QRect(ix, iy, isize.width(), isize.height()),
                           Qt.AlignCenter, mode)
                x += iw + spacing

            if has_text:
                p.setPen(QColor(segment_text_color(self)))
                p.drawText(QRect(x, cr.top(), tw, cr.height()),
                           Qt.AlignVCenter | Qt.AlignLeft, text)
        finally:
            p.end()


class SegmentedControl(QWidget):
    """Pill-style exclusive group of segments."""

    currentChanged = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # No object name: the theme styles the control by its class (``SegmentedControl QToolButton#Segment…``), so a
        # host may name it for its own lookups (``InspectorTabs``) and it keeps its look.
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

        pad = max(2, round(theme.Spacing.xs / 2))
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(pad, pad, pad, pad)
        self._layout.setSpacing(pad)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: list[_Segment] = []
        self._data: list[object] = []
        self._current = -1

        self._group.idClicked.connect(self._on_clicked)

    # ── API ──────────────────────────────────────────────────────────────
    def setCompact(self, compact: bool) -> None:  # noqa: N802 — Qt naming
        """Draw at a control band's row height (``ControlBand.ROW_H``) rather than a form's: thinner padding and a
        one-pixel track. A band makes every segmented control it holds compact, so a band is one height on every
        page whatever it holds."""
        compact = bool(compact)
        self.setProperty("compact", compact)
        pad = 1 if compact else max(2, round(theme.Spacing.xs / 2))
        self._layout.setContentsMargins(pad, pad, pad, pad)
        self._layout.setSpacing(pad)
        for seg in self._buttons:
            seg.style().unpolish(seg)
            seg.style().polish(seg)
            seg.updateGeometry()
        self.updateGeometry()

    def addSegment(self, text: str = "", icon: QIcon | None = None,
                   data: object | None = None) -> int:
        idx = len(self._buttons)
        btn = _Segment(text, icon, self)
        self._layout.addWidget(btn, 1)
        self._group.addButton(btn, idx)
        self._buttons.append(btn)
        self._data.append(data)
        if self._current < 0:
            self.setCurrentIndex(0)
        return idx

    def count(self) -> int:
        return len(self._buttons)

    def currentIndex(self) -> int:
        return self._current

    def setCurrentIndex(self, index: int) -> None:
        if index < 0 or index >= len(self._buttons):
            return
        if index == self._current:
            # Make sure the visual state matches even on a no-op set.
            self._buttons[index].setChecked(True)
            self._sync_collapsed()
            return
        self._current = index
        self._buttons[index].setChecked(True)
        # The pop-up a collapsed control draws in the segments' place follows every setter, not only a pick or a
        # resize: a value restored or written by another page otherwise left it reading the old choice.
        self._sync_collapsed()
        self.currentChanged.emit(index)

    def currentData(self) -> object | None:
        if 0 <= self._current < len(self._data):
            return self._data[self._current]
        return None

    def setCurrentByData(self, value) -> None:
        """Select the segment whose ``data`` equals *value* (no-op if none)."""
        for i, d in enumerate(self._data):
            if d == value:
                self.setCurrentIndex(i)
                return

    def bindingAdapter(self):
        """``(getter, setter, change_signal)`` for binding-driven panels — the
        bound value is the segment ``data`` (pass ``data=`` to ``addSegment``)."""
        return (self.currentData, self.setCurrentByData, self.currentChanged)

    def segmentText(self, index: int) -> str:
        if 0 <= index < len(self._buttons):
            return self._buttons[index].text()
        return ""

    def setSegmentText(self, index: int, text: str) -> None:
        """Re-word segment *index* (a count that changes while the choices stay the same)."""
        if 0 <= index < len(self._buttons) and self._buttons[index].text() != text:
            self._buttons[index].setText(text)
            self._buttons[index].updateGeometry()
            self._sync_collapsed()

    def setSegmentToolTip(self, index: int, tip: str) -> None:
        """Name segment *index* in its tooltip — the words for a segment drawn as an icon alone."""
        if 0 <= index < len(self._buttons):
            self._buttons[index].setToolTip(tip)
            self._buttons[index].setAccessibleName(tip)
            self._sync_collapsed()          # an icon-only segment's pop-up entry reads its tooltip

    def setSegmentEnabled(self, index: int, enabled: bool) -> None:
        if 0 <= index < len(self._buttons):
            self._buttons[index].setEnabled(enabled)
            self._sync_collapsed()

    # ── collapsing into a pop-up when the row is too narrow ──────────────
    def setCollapsible(self, on: bool) -> None:  # noqa: N802 — Qt naming
        """Let the control give way to a narrow row: below the width its segments need side by side, it shows a pop-up
        choice (a ``QComboBox``) of the same segments in their place. The same choices, the same
        :attr:`currentChanged`, one widget to bind; only the drawing changes. A choice, not a menu: a menu holds
        commands only. An inspector row makes its segmented controls collapsible, so a sheet as narrow as a phone's
        never cuts one off (``tests/test_a_segmented_control_too_wide_becomes_a_choice.py``)."""
        on = bool(on)
        if on and getattr(self, "_collapsed", None) is None:
            from PySide6.QtWidgets import QComboBox

            from widgets.elided_combo import elide_text

            combo = QComboBox(self)
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(4)
            combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            # Sized to four characters, it is narrower than the choice it shows ("Acquisition time" in 118 px on the
            # unfolded Duo's sheet): it writes the entry shortened with an ellipsis, as every combo held narrow does.
            elide_text(combo)
            combo.activated.connect(self._choose)
            combo.hide()
            self._collapsed = combo
            self._layout.addWidget(combo, 1)
            # The control's minimum is its own (:meth:`minimumSizeHint`), not its layout's: under the default
            # constraint the layout sets the control's minimum size from whichever children are shown, so trading the
            # segments for the pop-up changed it, re-laid out the row and resized the control again.
            from PySide6.QtWidgets import QLayout

            self._layout.setSizeConstraint(QLayout.SetNoConstraint)
            self._sync_collapsed()
        self._collapsible = on
        self._fit()
        self.updateGeometry()

    def isCollapsible(self) -> bool:  # noqa: N802 — Qt naming
        """Whether :meth:`setCollapsible` is on."""
        return bool(getattr(self, "_collapsible", False))

    def isCollapsed(self) -> bool:  # noqa: N802 — Qt naming
        combo = getattr(self, "_collapsed", None)
        return combo is not None and not combo.isHidden()

    def _natural_width(self) -> int:
        margins = self._layout.contentsMargins()
        gaps = self._layout.spacing() * max(0, len(self._buttons) - 1)
        return sum(b.sizeHint().width() for b in self._buttons) + gaps + margins.left() + margins.right()

    def _sync_collapsed(self) -> None:
        """The pop-up's entries: the segments' words, greyed where a segment is, and the chosen one current. Every
        setter that changes one of the three calls it, so the pop-up shows what the control holds however it changed
        (``tests/test_a_collapsed_segmented_control_follows_its_setters.py``); without a pop-up it does nothing."""
        combo = getattr(self, "_collapsed", None)
        if combo is None:
            return
        texts = [seg.text() or seg.toolTip() for seg in self._buttons]
        blocked = combo.blockSignals(True)
        try:
            if [combo.itemText(i) for i in range(combo.count())] != texts:
                combo.clear()
                combo.addItems(texts)
            # Greyed through the combo's own item data (the flags a QStandardItemModel keeps at ``UserRole - 1``),
            # never through a ``model().item()`` wrapper (``ui/controls/build.py``'s choice adapter says why).
            on = int((Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled).value)
            off = int(Qt.ItemFlag.ItemIsSelectable.value)
            for i, seg in enumerate(self._buttons):
                combo.setItemData(i, on if seg.isEnabled() else off, Qt.UserRole - 1)
            if combo.currentIndex() != self._current:
                combo.setCurrentIndex(self._current)
        finally:
            combo.blockSignals(blocked)

    def _choose(self, index: int) -> None:
        """A pick from the pop-up, as a press of that segment: chosen, and :attr:`currentChanged` told."""
        if 0 <= index < len(self._buttons) and self._buttons[index].isEnabled():
            self._buttons[index].setChecked(True)
            self._on_clicked(index)
        else:
            self._sync_collapsed()

    def _fit(self) -> None:
        """Show the segments or the one button, by the width the control has now. Changes nothing unless the form
        flips, and never re-enters itself: a show or hide inside a resize lays the row out again, and that resize
        comes straight back here (it recursed until the stack ran out on a phone sheet)."""
        btn = getattr(self, "_collapsed", None)
        if btn is None or getattr(self, "_fitting", False):
            return
        self._fitting = True
        try:
            collapse = bool(getattr(self, "_collapsible", False)) and self.width() < self._natural_width()
            if collapse != (not btn.isHidden()):
                for seg in self._buttons:
                    seg.setVisible(not collapse)
                btn.setVisible(collapse)
            if collapse:
                self._sync_collapsed()
        finally:
            self._fitting = False

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        """The segments side by side, collapsed or not: the width the control asks for never depends on the form it
        is in, so collapsing cannot change the row's layout and set off another resize."""
        hint = super().sizeHint()
        if getattr(self, "_collapsible", False):
            return QSize(max(hint.width(), self._natural_width()), hint.height())
        return hint

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        btn = getattr(self, "_collapsed", None)
        if btn is not None and getattr(self, "_collapsible", False):
            margins = self._layout.contentsMargins()
            hint = btn.minimumSizeHint()
            return QSize(hint.width() + margins.left() + margins.right(), super().minimumSizeHint().height())
        return super().minimumSizeHint()

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        # Not inside the resize: showing and hiding children here lays the row out again, and that resize comes back
        # (on the unfolded Duo's sheet, through the inspector's layout, until the C stack ran out). One pass, after it.
        if getattr(self, "_collapsible", False) and not getattr(self, "_fit_queued", False):
            from PySide6.QtCore import QTimer

            self._fit_queued = True
            # With the control as the timer's context: a page deleted before the queued pass runs takes the call
            # with it, rather than leaving the timer to call into a freed widget (a segfault after the test, on the
            # next event loop pass).
            QTimer.singleShot(0, self, self._queued_fit)

    def _queued_fit(self) -> None:
        self._fit_queued = False
        self._fit()

    # ── internals ────────────────────────────────────────────────────────
    def _on_clicked(self, idx: int) -> None:
        if idx != self._current:
            self._current = idx
            self.currentChanged.emit(idx)
        self._fit()



# ── standalone visual test ──────────────────────────────────────────────────
if __name__ == "__main__":
    from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget as _QW

    app = QApplication.instance() or QApplication(_sys.argv)
    app.setStyleSheet(theme.qss())

    root = _QW()
    root.setWindowTitle("SegmentedControl — demo")
    pad = theme.Spacing.lg
    lay = QVBoxLayout(root)
    lay.setContentsMargins(pad, pad, pad, pad)
    lay.setSpacing(theme.Spacing.md)

    title = QLabel("SegmentedControl")
    title.setProperty("textRole", "pageTitle")
    lay.addWidget(title)

    scope = SegmentedControl()
    for name in ("All", "Plot 1", "Plot 2"):
        scope.addSegment(name)
    lay.addWidget(scope)

    view = SegmentedControl()
    for name in ("Line", "Bar", "Scatter", "Dist", "Heat"):
        view.addSegment(name, data=name.lower())
    view.setCurrentIndex(2)
    lay.addWidget(view)

    err = SegmentedControl()
    for name in ("SD", "SEM"):
        err.addSegment(name)
    err.setCurrentIndex(1)
    err.setSegmentEnabled(0, True)
    lay.addWidget(err)

    echo = QLabel("currentChanged → (interact above)")
    echo.setProperty("textRole", "label")
    lay.addWidget(echo)
    scope.currentChanged.connect(lambda i: echo.setText(f"scope → {i} ({scope.segmentText(i)})"))
    view.currentChanged.connect(lambda i: echo.setText(f"view → {i} (data={view.currentData()})"))
    err.currentChanged.connect(lambda i: echo.setText(f"err → {i} ({err.segmentText(i)})"))
    lay.addStretch(1)

    root.resize(420, 280)
    root.show()
    _sys.exit(app.exec())


def qss() -> str:
    """The segmented control's rules, which the application sheet carries (``ui.component_qss.WIDGET_SHEETS``).

    Selected by class, never by object name: a host that names its control (the inspector's tabs are
    ``InspectorTabs``, the plot card's theme toggle ``PlotCardThemeToggle``) keeps the look. Selected by name, those
    two matched no rule and drew their segments as separate plain buttons — the phone Controls sheet's Data ·
    Appearance · Detail among them (``tests/test_segmented_control_is_styled.py``). The chosen segment takes the
    fill the mode switch and the rail use for their selected item (``Colors.selected``), as the design language asks."""
    c, t, r = theme.Colors, theme.Typography, theme.Radii
    return f"""
    SegmentedControl {{
        background-color: {c.card};
        border: 1px solid {c.border_subtle};
        border-radius: {r.sm}px;
    }}
    SegmentedControl QToolButton#Segment {{
        background-color: transparent;
        border: 1px solid transparent;
        border-radius: {r.xs}px;
        color: {c.text_secondary};
        padding: 5px 10px;
        font-size: {t.small_size}px;
        font-weight: {t.medium};
        text-align: center;
        qproperty-toolButtonStyle: ToolButtonTextBesideIcon;
    }}
    SegmentedControl[compact="true"] QToolButton#Segment {{
        padding: 2px 10px;
    }}
    SegmentedControl QToolButton#Segment:hover {{
        color: {c.text_primary};
        background-color: transparent;
        border-color: transparent;
    }}
    SegmentedControl QToolButton#Segment:checked {{
        background-color: {c.selected};
        border-color: {c.selected};
        color: {c.text_primary};
    }}
    SegmentedControl QToolButton#Segment:disabled {{
        color: {c.text_disabled};
        background-color: transparent;
        border-color: transparent;
    }}
    """
