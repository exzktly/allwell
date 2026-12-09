"""PageTabs — one connected button that opens a side panel on one of its tabs, with commands at its end.

A row of segments, one per tab of the panel beside the page (``[(key, title), ...]``), drawn as one button: square
inner corners, one shared edge between neighbours. Its value is *which tab the panel shows, or none*, and "none" is
the panel being closed — so no segment is lit while it is closed, which is not an unset choice but a state. Pressing a
segment emits :attr:`tabPressed` with its key; the owner opens, switches or closes the panel and tells the control
what is showing with :meth:`setCurrent`. Commands that act on the page (a *Share ▾* menu) follow the group
(:meth:`addTrailing`), set apart from it by a gap and drawn as buttons of their own: they are never lit, carry their
own caret, and are not views, so they are not joined to the views' button (design tracker P14).

It is one widget, so a host can move it whole — the window's inspector holds it in a strip across its top while it
is open, and it then stretches to the inspector's width (:meth:`setStretched`).

No All-Well coupling — a plain reusable widget; its rules are in :func:`qss`, carried by the application sheet.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QToolButton, QWidget

from ui import theme


class PageTabs(QWidget):
    """Segments for a panel's tabs, and commands after them, as one button."""

    #: A segment was pressed: its key.
    tabPressed = Signal(str)

    def __init__(self, tabs: list[tuple[str, str]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PageTabs")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(0)
        self._segments: dict[str, QToolButton] = {}
        for key, title in tabs:
            seg = QToolButton(self)
            seg.setObjectName("PageTab")
            seg.setText(title)
            seg.setToolButtonStyle(Qt.ToolButtonTextOnly)
            seg.setCursor(Qt.PointingHandCursor)
            seg.setFocusPolicy(Qt.TabFocus)
            seg.clicked.connect(lambda _=False, k=key: self.tabPressed.emit(k))
            self._segments[key] = seg
            self._lay.addWidget(seg)
        self._current: str | None = None
        self.setStretched(False)
        self._restyle()

    # ── state ─────────────────────────────────────────────────────────────
    def keys(self) -> list[str]:
        return list(self._segments)

    def segment(self, key: str) -> QToolButton:
        return self._segments[key]

    def current(self) -> str | None:
        """The tab lit — the one the panel shows — or ``None`` while it is closed."""
        return self._current

    def setCurrent(self, key: str | None) -> None:  # noqa: N802 — Qt naming
        key = key if key in self._segments else None
        if key != self._current:
            self._current = key
            self._restyle()

    def setTabEnabled(self, key: str, enabled: bool) -> None:  # noqa: N802 — Qt naming
        """A tab the page has nothing for is greyed, never removed: the group keeps one shape on every page."""
        self._segments[key].setEnabled(bool(enabled))

    def addTrailing(self, widget: QWidget) -> None:  # noqa: N802 — Qt naming
        """Add a command after the group (a *Share ▾*), a gap away from the views, keeping the visibility it has."""
        hidden = widget.isHidden()
        if not self.trailing():
            self._lay.addSpacing(theme.Spacing.sm)
        self._lay.addWidget(widget)
        widget.setHidden(hidden)
        widget.installEventFilter(self)
        self._restyle()

    def trailing(self) -> list[QWidget]:
        out = []
        for i in range(self._lay.count()):
            w = self._lay.itemAt(i).widget()
            if w is not None and w not in self._segments.values():
                out.append(w)
        return out

    def setStretched(self, on: bool) -> None:  # noqa: N802 — Qt naming
        """Stretch to the width given (held across the inspector) or keep the width the labels need (in the band)."""
        policy = QSizePolicy.Expanding if on else QSizePolicy.Maximum
        self.setSizePolicy(policy, QSizePolicy.Fixed)
        for w in self._parts():
            w.setSizePolicy(policy, QSizePolicy.Fixed)

    # ── drawing ───────────────────────────────────────────────────────────
    def _parts(self) -> list[QWidget]:
        return [*self._segments.values(), *self.trailing()]

    def _restyle(self) -> None:
        """Each shown part's place in the group (``segment``: only / first / middle / last) rounds its outer corners;
        the current tab's segment is lit (``segmentSelected``)."""
        # The views are joined into one button; a command after them stands alone (its corners all rounded).
        commands = self.trailing()
        shown = [w for w in self._segments.values() if not w.isHidden()]
        for w in self._parts():
            if w in commands:
                place = "" if w.isHidden() else "only"
            elif w in shown:
                i, n = shown.index(w), len(shown)
                place = "only" if n == 1 else "first" if i == 0 else "last" if i == n - 1 else "middle"
            else:
                place = ""
            lit = w is self._segments.get(self._current or "")
            for name, value in (("segment", place), ("segmentSelected", lit)):
                if w.property(name) != value:
                    w.setProperty(name, value)
                    w.style().unpolish(w)
                    w.style().polish(w)

    def eventFilter(self, obj, ev) -> bool:  # noqa: N802 — Qt naming
        from PySide6.QtCore import QEvent

        if ev.type() in (QEvent.Show, QEvent.Hide):
            self._restyle()                 # a page showed or hid one of its commands: the group joins up again
        return False


def qss() -> str:
    """One connected button: square inner corners and one shared edge between neighbours, the lit segment in the
    selected pair. Carried in the application sheet (``ui.component_qss.WIDGET_SHEETS``)."""
    c, r = theme.Colors, theme.Radii
    g = "QWidget#PageTabs"
    return (
        f"{g} {{ background: transparent; }}"
        f"{g} QToolButton[segment=\"first\"], {g} QToolButton[segment=\"middle\"] {{"
        f" border-top-right-radius: 0px; border-bottom-right-radius: 0px; border-right-width: 0px; }}"
        f"{g} QToolButton[segment=\"middle\"], {g} QToolButton[segment=\"last\"] {{"
        f" border-top-left-radius: 0px; border-bottom-left-radius: 0px; }}"
        f"{g} QToolButton[segment=\"first\"] {{ border-top-left-radius: {r.sm}px;"
        f" border-bottom-left-radius: {r.sm}px; }}"
        f"{g} QToolButton[segment=\"last\"] {{ border-top-right-radius: {r.sm}px;"
        f" border-bottom-right-radius: {r.sm}px; }}"
        f"{g} QToolButton[segmentSelected=\"true\"] {{ background-color: {c.selected}; color: {c.selected_fg}; }}"
    )
