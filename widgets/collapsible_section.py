"""CollapsibleSection — a titled panel whose body expands/collapses smoothly.

Layout: a header row (chevron + title + optional "value preview" slot) above a
content area. Clicking the header toggles the body with an animation on the
body's ``maximumHeight``.

API
---
* ``addWidget(w)`` / ``addLayout(l)`` — append to the content area.
* ``setExpanded(bool)`` / ``isExpanded()`` — programmatic toggle (animated).
* ``title`` — Qt property (also ``setTitle`` / ``titleText``).
* ``setValueWidget(w)`` — put a small preview widget (swatch, label, ...) on the
  right of the header so a collapsed section still shows its state.
* ``toggled(bool)`` — emitted on expand/collapse.
* ``CollapsibleSection(title, parent, *, expanded=True, collapsible=True, animated=True, level=SECTION)`` — a
  section that is not *collapsible* is a titled card with no chevron and a header that ignores clicks; one not
  *animated* shows and hides its body at once, for a caller that reads the body's visibility straight after a
  toggle. *level* :data:`GROUP` is a fold inside a group that already has its heading (the Properties panel's
  sections under *Figure style*): its title is set at body size, so it ranks below that heading rather than above
  it; the default, :data:`SECTION`, is a card's own title, at the section-heading size.
* ``addHeaderWidget(w, stretch=0)`` — a widget in the header after the title (an info marker, the section's own
  switch, a line summarising what the fold hides); its clicks are its own and do not fold the section.
* ``takeKeyboard()`` — put the header in the Tab order: Space and Return then press it, as a click does, a ring
  shows where the focus is, and its title is its accessible name.
* ``body()`` / ``chevron()`` — the content widget and the chevron label.
* :func:`dock_grid` — the two-column label / field grid a right-dock inspector's section holds.

Styled from ``theme`` tokens; chevron and paddings are font/spacing relative.
"""

from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from PySide6.QtCore import (
    Property, QEasingCurve, QPropertyAnimation, Qt, Signal,
)
from PySide6.QtWidgets import (
    QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget,
)

from ui import theme

# Height of the colour swatch chip beside a control (its width is the
# shared theme.Metrics.swatch_w).
_SWATCH_H = 14

_QWIDGETSIZE_MAX = 16_777_215  # Qt's QWIDGETSIZE_MAX

#: A section's rank (``level``): a card's own title, or a fold inside a group that has a heading of its own.
SECTION = "section"
GROUP = "group"


class _SectionHeader(QWidget):
    clicked = Signal()

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("CollapsibleSectionHeader")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setCursor(Qt.PointingHandCursor)

        m = theme.Spacing.sm
        lay = QHBoxLayout(self)
        lay.setContentsMargins(theme.Spacing.md, m, theme.Spacing.md, m)
        lay.setSpacing(theme.Spacing.sm)

        self.chevron = QLabel(self)
        self.chevron.setObjectName("CollapsibleSectionChevron")
        self.title_label = QLabel(title, self)
        self.title_label.setObjectName("CollapsibleSectionTitle")
        self.value_host = QWidget(self)
        self.value_host.setObjectName("CollapsibleSectionValue")
        self._value_layout = QHBoxLayout(self.value_host)
        self._value_layout.setContentsMargins(0, 0, 0, 0)
        self._value_layout.setSpacing(theme.Spacing.xs)

        lay.addWidget(self.chevron)
        lay.addWidget(self.title_label)
        lay.addStretch(1)
        lay.addWidget(self.value_host)

    def set_value_widget(self, w: QWidget | None) -> None:
        while self._value_layout.count():
            item = self._value_layout.takeAt(0)
            old = item.widget()
            if old is not None:
                old.setParent(None)
                old.deleteLater()
        if w is not None:
            self._value_layout.addWidget(w)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 — Qt naming
        # Only for a header that opted in (``takeKeyboard``) and itself has the focus: a key that a control in the header
        # ignores travels up to here, and it is not the header's to fold on.
        if self.property("keyboard") and self.hasFocus() and event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            if not event.isAutoRepeat():
                self.clicked.emit()
            return                          # accepted: a host's own Space or Return is not for the header
        super().keyPressEvent(event)


class CollapsibleSection(QWidget):
    """A titled, animated, collapsible container."""

    toggled = Signal(bool)

    # Glyphs scale with the header font, so no hardcoded pixel art.
    _CHEVRON_OPEN = "▾"   # ▾
    _CHEVRON_SHUT = "▸"   # ▸
    _CHEVRON_PAGE = "›"   # the header opens a page rather than unfolding

    def __init__(self, title: str = "", parent: QWidget | None = None,
                 *, expanded: bool = True, collapsible: bool = True, animated: bool = True,
                 level: str = SECTION) -> None:
        super().__init__(parent)
        self.setObjectName("CollapsibleSection")
        self.setProperty("level", level if level in (SECTION, GROUP) else SECTION)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)

        self._collapsible = bool(collapsible)
        self._animated = bool(animated)
        self._expanded = bool(expanded) or not self._collapsible
        self._opener = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._header = _SectionHeader(title, self)
        self._header.clicked.connect(self._on_header_clicked)
        if not self._collapsible:
            self._header.chevron.hide()
            self._header.setCursor(Qt.ArrowCursor)

        self._body = QWidget(self)
        self._body.setObjectName("CollapsibleSectionBody")
        self._body.setAttribute(Qt.WA_StyledBackground, True)
        self._body_layout = QVBoxLayout(self._body)
        self._body_layout.setContentsMargins(
            theme.Spacing.md, theme.Spacing.sm, theme.Spacing.md, theme.Spacing.md,
        )
        self._body_layout.setSpacing(theme.Spacing.sm)

        root.addWidget(self._header)
        root.addWidget(self._body)
        self._header_extras = 0

        self._anim = QPropertyAnimation(self._body, b"maximumHeight", self)
        self._anim.setDuration(170)
        self._anim.setEasingCurve(QEasingCurve.InOutCubic)
        self._anim.finished.connect(self._on_anim_finished)

        self._apply_state(animate=False)

    # ── content API ──────────────────────────────────────────────────────
    def addWidget(self, widget: QWidget) -> None:
        self._body_layout.addWidget(widget)
        if self._expanded:
            self._body.setMaximumHeight(_QWIDGETSIZE_MAX)

    def addLayout(self, layout) -> None:
        self._body_layout.addLayout(layout)
        if self._expanded:
            self._body.setMaximumHeight(_QWIDGETSIZE_MAX)

    def contentLayout(self) -> QVBoxLayout:
        return self._body_layout

    def setValueWidget(self, widget: QWidget | None) -> None:
        self._header.set_value_widget(widget)

    def addHeaderWidget(self, widget: QWidget, stretch: int = 0) -> None:
        """Put *widget* in the header after the title and whatever was added before it."""
        lay = self._header.layout()
        at = lay.indexOf(self._header.title_label) + 1 + self._header_extras
        widget.setParent(self._header)
        lay.insertWidget(at, widget, stretch)
        self._header_extras += 1

    def body(self) -> QWidget:
        return self._body

    def chevron(self) -> QLabel:
        return self._header.chevron

    def header(self) -> QWidget:
        return self._header

    def takeKeyboard(self) -> None:
        """Put the header in the Tab order, pressed by Space and Return (a click takes no focus, as before)."""
        self._header.setProperty("keyboard", True)
        self._header.setFocusPolicy(Qt.TabFocus)
        self._header.setAccessibleName(self.titleText())

    # ── expand/collapse API ──────────────────────────────────────────────
    def isExpanded(self) -> bool:
        return self._expanded

    def setExpanded(self, expanded: bool) -> None:
        expanded = bool(expanded) or not self._collapsible
        if expanded == self._expanded:
            return
        self._expanded = expanded
        self._apply_state(animate=self._animated)
        self.toggled.emit(expanded)

    def toggle(self) -> None:
        self.setExpanded(not self._expanded)

    # ── a header that opens the body somewhere else ──────────────────────
    def setOpener(self, opener) -> None:
        """Make the header a **row**: a click calls ``opener(self)`` instead
        of unfolding the section in place, and the section stays folded.

        For a host that shows a section's body as a page of its own (an
        inspector): the folded header — title on the left, the section's
        value widget on the right — is already the row that names the page.
        ``None`` puts the fold back."""
        self._opener = opener
        if opener is not None and self._expanded:
            self._expanded = False
            self._anim.stop()
            self._apply_state(animate=False)
        self._apply_state(animate=False)

    def body(self) -> QWidget:
        """The widget the section's rows are in — what an opener shows."""
        return self._body

    def freeBody(self) -> QWidget:
        """The body with its folded height limit lifted, ready to be shown
        elsewhere; it is still this section's, hidden, until it is lent."""
        self._body.setMaximumHeight(_QWIDGETSIZE_MAX)
        return self._body

    # ── title property ───────────────────────────────────────────────────
    def titleText(self) -> str:
        return self._header.title_label.text()

    def setTitle(self, text: str) -> None:
        self._header.title_label.setText(text)

    title = Property(str, titleText, setTitle)

    # ── internals ────────────────────────────────────────────────────────
    def _on_header_clicked(self) -> None:
        if self._opener is not None:
            self._opener(self)
            return
        if self._collapsible:
            self.toggle()

    def _content_height(self) -> int:
        return max(0, self._body_layout.sizeHint().height())

    def _apply_state(self, *, animate: bool) -> None:
        self._header.chevron.setText(
            self._CHEVRON_PAGE if self._opener is not None
            else self._CHEVRON_OPEN if self._expanded else self._CHEVRON_SHUT
        )
        target = self._content_height() if self._expanded else 0
        if not animate:
            self._body.setVisible(self._expanded)
            self._body.setMaximumHeight(
                _QWIDGETSIZE_MAX if self._expanded else 0
            )
            return

        self._body.setVisible(True)
        start = self._body.maximumHeight()
        if start >= _QWIDGETSIZE_MAX:
            start = self._content_height()
        self._anim.stop()
        self._anim.setStartValue(int(start))
        self._anim.setEndValue(int(target))
        self._anim.start()

    def _on_anim_finished(self) -> None:
        if self._expanded:
            self._body.setMaximumHeight(_QWIDGETSIZE_MAX)
        else:
            self._body.setVisible(False)


def dock_grid(section: CollapsibleSection) -> QGridLayout:
    """Add to *section* the two-column grid a right-dock inspector's section holds, and return it.

    A fixed narrow label column (``Metrics.dock_label_w``) and an expanding field column, ``Spacing.sm`` between the
    columns and ``Spacing.xs`` between the rows. Without the fixed column the longest label dictates the width and
    pushes the fields past a panel of fixed width. The Properties panel's sections and the track editor's cell
    inspector's are built on it, so the two read as one kind of panel."""
    grid = QGridLayout()
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(theme.Spacing.sm)
    grid.setVerticalSpacing(theme.Spacing.xs)
    grid.setColumnMinimumWidth(0, theme.Metrics.dock_label_w)
    grid.setColumnStretch(0, 0)
    grid.setColumnStretch(1, 1)
    section.addLayout(grid)
    return grid



# ── standalone visual test ──────────────────────────────────────────────────
if __name__ == "__main__":
    from PySide6.QtWidgets import (
        QApplication, QCheckBox, QComboBox, QLabel, QLineEdit, QVBoxLayout,
        QWidget as _QW,
    )

    app = QApplication.instance() or QApplication(_sys.argv)
    app.setStyleSheet(theme.qss())

    root = _QW()
    root.setWindowTitle("CollapsibleSection — demo")
    outer = QVBoxLayout(root)
    pad = theme.Spacing.lg
    outer.setContentsMargins(pad, pad, pad, pad)
    outer.setSpacing(theme.Spacing.md)

    s1 = CollapsibleSection("Appearance", expanded=True)
    s1.addWidget(QLabel("Trace width"))
    s1.addWidget(QComboBox())
    chk = QCheckBox("Show grid")
    chk.setChecked(True)
    s1.addWidget(chk)
    from widgets.color_mark import ColorMark

    swatch = ColorMark(theme.Colors.trace[0], shape="swatch")
    swatch.setFixedSize(theme.Metrics.swatch_w, _SWATCH_H)
    s1.setValueWidget(swatch)

    s2 = CollapsibleSection("Threshold", expanded=False)
    s2.addWidget(QLabel("Cutoff fraction"))
    s2.addWidget(QLineEdit("0.50"))
    vlabel = QLabel("0.50")
    vlabel.setProperty("textRole", "number")
    s2.setValueWidget(vlabel)

    s3 = CollapsibleSection("Annotations", expanded=False)
    s3.addWidget(QLabel("(empty)"))

    for s in (s1, s2, s3):
        outer.addWidget(s)
    outer.addStretch(1)

    root.resize(340, 420)
    root.show()
    _sys.exit(app.exec())


def qss() -> str:
    c, t, r = theme.Colors, theme.Typography, theme.Radii
    return f"""
    #CollapsibleSection {{
        background-color: {c.card};
        border: 1px solid {c.border_subtle};
        border-radius: {r.md}px;
    }}
    #CollapsibleSectionHeader {{
        background-color: transparent;
        border: none;
        border-top-left-radius: {r.md}px;
        border-top-right-radius: {r.md}px;
    }}
    #CollapsibleSectionHeader:hover {{
        background-color: {c.hover};
    }}
    /* A header that takes the keyboard: its edge is always there, clear until it has the focus, so nothing moves. */
    #CollapsibleSectionHeader[keyboard="true"] {{
        border: 1px solid transparent;
    }}
    #CollapsibleSectionHeader[keyboard="true"]:focus {{
        border-color: {c.accent};
    }}
    #CollapsibleSectionTitle {{
        color: {c.text_primary};
        font-size: {t.h3_size}px;
        font-weight: {t.semibold};
        background: transparent;
    }}
    /* A fold inside a group with a heading of its own: body size, so the heading above outranks it. */
    #CollapsibleSection[level="group"] #CollapsibleSectionTitle {{
        font-size: {t.body_size}px;
    }}
    #CollapsibleSectionChevron {{
        color: {c.text_secondary};
        background: transparent;
    }}
    #CollapsibleSectionValue, #CollapsibleSectionBody {{
        background: transparent;
    }}
    /* The plain containers a body's rows are built from (exactly QWidget, not a subclass — a field or a
       button keeps its own fill): left to the application's QWidget rule they paint the canvas, a dark band
       across a card. */
    #CollapsibleSectionBody .QWidget, #CollapsibleSectionHeader .QWidget {{
        background: transparent;
    }}
    """
