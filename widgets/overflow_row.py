"""A row of action buttons that stays on one line: what does not fit goes into a ⋯ menu at its end.

A row of commands that wraps onto a second or third line on a narrow window (a phone) no longer reads as one row of
choices, and buttons stacked one under another take the screen. This keeps the row to one line at whatever width it is
given: its items are shown in order while they fit, and the rest are entries of a ⋯ menu that opens from the row's end.
An item marked ``overflow_first`` (a destructive command such as Delete) is the first to leave the row; the others
leave from the end. At a width with room for all of them, every item is shown and the ⋯ is not.

Each menu entry presses its item when chosen, so the command is the one the button always ran, and the entries are
rebuilt as the menu opens, each carrying its item's enabled state and tooltip (the reason it is greyed). An item that
is not a single button — *Expire in [14] days*, a button with its number — names its entry with ``menu_text`` and
runs ``on_menu``.

The decision is made from widths on the next turn of the event loop after a resize, never inside it: showing and
hiding children inside a resize lays the row out again, and the row reports a size of its own that does not change with
what it shows, so its host does not resize it again in answer.

No All-Well coupling — a plain reusable widget.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QLayout, QMenu, QSizePolicy, QToolButton, QWidget

from ui import theme

#: The ⋯ button's text: the sign of a menu, with no caret beside it.
MORE = "⋯"


@dataclass
class _Item:
    widget: QWidget
    overflow_first: bool
    menu_text: Callable[[], str] | None
    on_menu: Callable[[], None] | None


class OverflowRow(QWidget):
    """One line of action items, the ones that do not fit in a ⋯ menu at its end."""

    def __init__(self, parent: QWidget | None = None, spacing: int | None = None) -> None:
        super().__init__(parent)
        self._items: list[_Item] = []
        self._gap = theme.Spacing.sm if spacing is None else spacing
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(self._gap)
        # The row's own minimum is :meth:`minimumSizeHint` (its first item and the ⋯), never the sum of its items the
        # layout would otherwise impose: that sum is the width the row exists to do without.
        self._layout.setSizeConstraint(QLayout.SetNoConstraint)
        self._layout.addStretch(1)
        self.more = QToolButton(self)
        self.more.setText(MORE)
        self.more.setToolTip("More commands")
        self.more.setAccessibleName("More commands")
        self.more.setPopupMode(QToolButton.InstantPopup)
        self.more.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.more.setProperty("variant", "default")
        self.more.setProperty("menuIndicator", "none")       # the dots are the menu's sign (one arrow, never two)
        self.menu = QMenu(self.more)
        self.more.setMenu(self.menu)
        self.menu.aboutToShow.connect(self._fill_menu)
        self._layout.addWidget(self.more)
        self.more.hide()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._queued = False

    def add(self, widget: QWidget, *, overflow_first: bool = False, menu_text: Callable[[], str] | None = None,
            on_menu: Callable[[], None] | None = None) -> QWidget:
        """Add *widget* at the row's end (before the ⋯). A widget that is not a button names its menu entry with
        *menu_text* and runs *on_menu*."""
        if not isinstance(widget, QAbstractButton) and (menu_text is None or on_menu is None):
            raise ValueError("an item that is not a button needs menu_text and on_menu")
        widget.setParent(self)
        self._items.append(_Item(widget, overflow_first, menu_text, on_menu))
        self._layout.insertWidget(len(self._items) - 1, widget)
        self._queue_fit()
        return widget

    def hidden_items(self) -> list[QWidget]:
        """The items in the ⋯ menu now."""
        return [it.widget for it in self._items if it.widget.isHidden()]

    # ── sizes: what the row asks for does not change with what it shows ──
    def _natural(self, items) -> int:
        widths = [it.widget.sizeHint().width() for it in items]
        return sum(widths) + self._gap * max(0, len(widths) - 1)

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        height = max([it.widget.sizeHint().height() for it in self._items] + [self.more.sizeHint().height()])
        return QSize(self._natural(self._items), height)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        first = self._items[0].widget.sizeHint().width() if self._items else 0
        return QSize(first + self._gap + self.more.sizeHint().width(), self.sizeHint().height())

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        self._queue_fit()

    def _queue_fit(self) -> None:
        if not self._queued:
            self._queued = True
            QTimer.singleShot(0, self, self._fit)

    def fit(self) -> None:
        """Decide now which items are shown (a test, or a caller that has just set the width)."""
        self._fit()

    def _fit(self) -> None:
        self._queued = False
        width = self.width()
        shown = list(self._items)
        if self._natural(shown) > width:
            more = self.more.sizeHint().width() + self._gap
            order = [it for it in self._items if it.overflow_first] + \
                [it for it in reversed(self._items) if not it.overflow_first]
            for it in order:
                if len(shown) <= 1 or self._natural(shown) + more <= width:
                    break
                shown.remove(it)
        for it in self._items:
            want = it in shown
            if it.widget.isHidden() == want:
                it.widget.setVisible(want)
        self.more.setVisible(len(shown) < len(self._items))

    def _fill_menu(self) -> None:
        self.menu.clear()
        for it in self._items:
            if not it.widget.isHidden():
                continue
            if isinstance(it.widget, QAbstractButton) and it.menu_text is None:
                button = it.widget
                action = self.menu.addAction(button.text())
                action.setEnabled(button.isEnabled())
                action.setToolTip(button.toolTip())
                action.triggered.connect(lambda _=False, b=button: b.click())
            else:
                # A composite takes its state from the button inside it (Expire in's own button).
                source = next(iter(it.widget.findChildren(QAbstractButton)), it.widget)
                action = self.menu.addAction(it.menu_text())
                action.setEnabled(source.isEnabled() and it.widget.isEnabled())
                action.setToolTip(source.toolTip())
                action.triggered.connect(lambda _=False, run=it.on_menu: run())
        self.menu.setToolTipsVisible(True)
